"""Focused tests for ``vt-ema-paper-record-v1`` (#516).

Every price, rate and margin tier here is SYNTHETIC (made-up paths, not
Binance data); no figure is a real result.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest
from test_signal_engine import FakeSpot
from test_spot_research_api import client_for
from trading_platform_api import futures_api
from trading_platform_api import vt_paper_record_api as api
from trading_platform_api.research import daily_check
from trading_platform_api.research import vt_paper_record as rec
from trading_platform_api.research import vt_study as study
from trading_platform_api.research import vt_trend as vt
from trading_platform_api.research.carry_inputs import MarginSchedule, MarginTier
from trading_platform_api.research.futures_data import HOUR_MS, format_dataset
from trading_platform_api.research.xs_trend import Bar

D = Decimal
DAY = 24 * HOUR_MS
START = rec.START_MS
HISTORY = vt.ms("2026-08-01")
SYMBOLS = ("BTCUSDT", "ETHUSDT")


def margins(rate: str = "0.0065") -> MarginSchedule:
    """SYNTHETIC tier table (not Binance's)."""
    start, end = datetime(2019, 1, 1, tzinfo=UTC), datetime(2030, 1, 1, tzinfo=UTC)
    tiers = tuple(
        MarginTier(s, start, end, D(0), D(10**9), D(rate), D(0)) for s in SYMBOLS
    )
    return MarginSchedule("https://example.invalid/synthetic", start, tiers, "0" * 64)


def path(end: int, segments: list[tuple[int, str]], wiggle: str = "0.0005"):
    """SYNTHETIC hourly prices from HISTORY to ``end``: piecewise hourly growth
    ``(until, rate)`` and a small alternating daily wiggle (non-zero volatility).
    """
    prices: dict[str, dict[int, Decimal]] = {}
    for symbol, base in (("BTCUSDT", D(90000)), ("ETHUSDT", D(3000))):
        level, out = base, {}
        for at in range(HISTORY, end + HOUR_MS, HOUR_MS):
            rate = next(r for until, r in segments if at < until)
            sign = 1 if ((at - HISTORY) // DAY) % 2 else -1
            out[at] = (level * (1 + sign * D(wiggle))).quantize(D("0.0001"))
            level *= 1 + D(rate)
        prices[symbol] = out
    return prices


def coins(
    end: int,
    segments: list[tuple[int, str]],
    *,
    rate: str = "0.0001",
    drop_hours: tuple[int, ...] = (),
) -> dict[str, rec.CoinData]:
    prices = path(end, segments)
    out = {}
    for symbol in SYMBOLS:
        p = prices[symbol]
        daily = {d: p[d + DAY] for d in range(HISTORY, end, DAY)}
        bars = [
            Bar(
                t,
                p[t],
                max(p[t], p[t + HOUR_MS]),
                min(p[t], p[t + HOUR_MS]),
                p[t + HOUR_MS],
            )
            for t in range(START, end, HOUR_MS)
            if not (symbol == "BTCUSDT" and t in drop_hours)
        ]
        funding = {t: D(rate) for t in range(START, end, 8 * HOUR_MS)}
        out[symbol] = rec.CoinData(daily, bars, list(bars), funding, 8, "synthetic")
    return out


UP = [(10**15, "0.0002")]


def at_day(n: int) -> datetime:
    return rec.START + timedelta(days=n, hours=1)


def answer(data, n_days: int, **kwargs):
    return rec.paper_record(
        data,
        kwargs.pop("m", margins()),
        as_of=at_day(n_days),
        first_run=kwargs.pop("first_run", rec.START),
        **kwargs,
    )


def test_rule_is_the_tested_one_and_the_label_is_everywhere() -> None:
    assert rec.RULE.content_sha256 == rec.APPROVED_RULE_SHA256  # ledger row 28
    assert vt.PROTOCOL.content_sha256 == rec.APPROVED_PROTOCOL_SHA256
    end = START + 10 * DAY
    body = answer(coins(end, UP), 10)
    assert body["label"] == "Paper record — not proven"
    assert body["strategy"]["verdict"] == "UNDERPOWERED"
    assert body["authority"]["order_path"] is False
    waiting = rec.paper_record(None, None, as_of=rec.START, first_run=None)
    assert waiting["label"] == rec.LABEL
    assert waiting["status"] == "WAITING_FOR_FIRST_DAY"


def test_long_in_an_uptrend_with_the_study_size() -> None:
    end = START + 10 * DAY
    body = answer(coins(end, UP), 10)
    assert body["status"] == "RECORDING"
    assert body["computed_through"] == "2027-01-07T00:00:00Z"
    for coin in body["coins"]:
        present = coin["at_last_daily_close"]
        assert present["close_at"] == body["computed_through"]
        assert present["position"] == "long"
        assert present["entry_date"] == "2026-12-28T00:00:00Z"  # the start
        # Low synthetic volatility: the cap of 50% of the book per coin.
        assert D("0.45") < D(present["share_of_book"]) <= D("0.56")
    assert body["review"]["next_review_date"] == "2027-12-28"


def test_short_in_a_downtrend() -> None:
    end = START + 10 * DAY
    body = answer(coins(end, [(10**15, "-0.0002")]), 10)
    present = [c["at_last_daily_close"]["position"] for c in body["coins"]]
    assert present == ["short", "short"]
    assert D(body["book"]["total_return_after_costs_pct"]) > 0


def test_a_change_of_direction() -> None:
    flip = START + 5 * DAY
    end = START + 40 * DAY
    body = answer(coins(end, [(flip, "0.0003"), (10**15, "-0.0006")]), 40)
    assert body["book"]["direction_changes"] >= 2  # both coins long -> short
    for coin in body["coins"]:
        assert coin["at_last_daily_close"]["position"] == "short"
        assert coin["at_last_daily_close"]["entry_date"] > "2027-01-02"


def test_the_monday_reset_resizes_the_same_direction() -> None:
    end = START + 14 * DAY
    data = coins(end, [(START + 3 * DAY, "0.0002"), (10**15, "0.003")])
    monday = vt.ms("2027-01-04")
    before = rec.replay(data, margins(), monday)
    after = rec.replay(data, margins(), monday + DAY)
    for symbol in SYMBOLS:
        a, b = before.open_positions[symbol], after.open_positions[symbol]
        assert a.qty > 0 and b.qty > 0 and a.qty != b.qty  # resized
        assert a.opened_ms == b.opened_ms == START  # same direction entry


def test_costs_and_funding_by_hand() -> None:
    end = START + DAY
    data = coins(end, UP, rate="0.0001")
    result = rec.replay(data, margins(), end)
    # Fees: 5 bps on every traded notional (opening and the end close).
    fees = sum(result.ledger.fees.values())
    assert abs(fees + result.ledger.traded_notional * D("0.0005")) < D("1e-20")
    for symbol in SYMBOLS:
        pos = result.open_positions[symbol]
        marks = {b.open_ms: b.open for b in data[symbol].marks}
        # Settlements at 08:00 and 16:00 (not at the opening hour itself).
        expected = -sum(
            pos.qty * marks[START + h * HOUR_MS] * D("0.0001") for h in (8, 16)
        )
        assert result.ledger.funding[symbol] == expected
        bar = data[symbol].klines[0]
        assert pos.entry == bar.open * (1 + D("0.0003"))  # 3 bps slippage
    no_funding = rec.replay(coins(end, UP, rate="0"), margins(), end)
    assert no_funding.daily_equity[-1][1] > result.daily_equity[-1][1]


def test_a_missing_day_is_data_missing_never_guessed() -> None:
    end = START + 10 * DAY
    late = tuple(range(end - DAY, end, HOUR_MS))  # BTC's last day not in yet
    body = answer(coins(end, UP, drop_hours=late), 10)
    assert body["status"] == "DATA_MISSING"
    assert body["computed_through"] == "2027-01-06T00:00:00Z"
    assert body["days"][-1] == {
        "date": "2027-01-06",
        "close_at": "2027-01-07T00:00:00Z",
        "equity_usdt": None,
        "benchmark_equity_usdt": None,
        "source": "data missing",
    }
    assert body["days"][-2]["equity_usdt"] is not None


def test_a_gap_inside_the_record_is_a_fault_up_to_the_day_before() -> None:
    end = START + 10 * DAY
    data = coins(end, UP)
    btc = data["BTCUSDT"]
    marks = [b for b in btc.marks if b.open_ms != START + 4 * DAY + 5 * HOUR_MS]
    data["BTCUSDT"] = rec.CoinData(
        btc.daily_closes, btc.klines, marks, btc.funding, 8, "synthetic"
    )
    body = answer(data, 10)
    assert body["status"] == "DATA_FAULT"
    assert body["computed_through"] == "2027-01-01T00:00:00Z"
    assert "without a mark" in body["stops"]["fault"]


def test_the_25_percent_fall_stops_the_record() -> None:
    crash = START + 4 * DAY
    end = START + 12 * DAY
    segments = [(crash, "0.0002"), (crash + DAY, "-0.03"), (10**15, "0.0002")]
    body = answer(coins(end, segments), 12)
    assert body["status"] == "STOPPED"
    assert body["stops"]["stopped"]["reason"] == "FALL_25_PERCENT"
    assert body["stops"]["stopped"]["final"] is True
    present = [c["at_last_daily_close"]["position"] for c in body["coins"]]
    assert present == ["flat", "flat"]
    assert all(c["direction_now"]["followed"] is False for c in body["coins"])
    assert body["review"]["word_now"] == "STOPPED"
    assert body["review"]["next_review_date"] is None
    assert body["days"][-1]["source"] == "after the stop"
    assert D(body["book"]["largest_fall_pct"]) >= D(25)


def test_a_liquidation_stops_the_record() -> None:
    end = START + 6 * DAY
    data = coins(end, [(START + 2 * DAY, "0.0002"), (10**15, "-0.002")])
    body = answer(data, 6, m=margins("1.5"))  # SYNTHETIC: liquidates at once
    assert body["status"] == "STOPPED"
    assert body["stops"]["stopped"]["reason"] == "LIQUIDATION"
    assert body["stops"]["stopped"]["at"] == "2026-12-29T00:00:00Z"
    assert body["book"]["liquidations"] >= 1


def test_the_start_date_and_days_computed_later() -> None:
    assert rec.START == datetime(2026, 12, 28, tzinfo=UTC)
    end = START + 6 * DAY
    data = coins(end, UP)
    early = rec.paper_record(
        data, margins(), as_of=datetime(2026, 12, 28, 23, tzinfo=UTC), first_run=None
    )
    assert early["status"] == "WAITING_FOR_FIRST_DAY"
    first_run = datetime(2026, 12, 31, 10, tzinfo=UTC)
    body = answer(data, 6, first_run=first_run)
    assert body["days"][0]["date"] == "2026-12-28"  # nothing before the start
    sources = [(d["close_at"][:10], d["source"]) for d in body["days"]]
    assert sources[:3] == [
        ("2026-12-29", rec.COMPUTED_LATER),
        ("2026-12-30", rec.COMPUTED_LATER),
        ("2026-12-31", rec.RECORDED),
    ]


def test_the_same_result_as_the_study_code_on_the_same_candles() -> None:
    end = START + 20 * DAY
    data = coins(end, [(START + 6 * DAY, "0.0003"), (10**15, "-0.0005")])
    body = answer(data, 20)
    feeds = {
        s: vt.Feed(
            {t: c for t, c in data[s].daily_closes.items() if t + DAY <= end},
            iter(data[s].klines),
            iter(data[s].marks),
            dict(data[s].funding),
        )
        for s in SYMBOLS
    }
    study = vt.run_set(feeds, margins(), START, end, rule=vt.rule("VT-EMA"))
    total = (study.daily_equity[-1][1] / D(1000) - 1) * 100
    assert body["book"]["total_return_after_costs_pct"] == str(
        total.quantize(D("0.01"))
    )
    feeds_b = {
        s: vt.Feed(f.daily_closes, iter(data[s].klines), iter(data[s].marks), f.funding)
        for s, f in feeds.items()
    }
    bench = vt.run_set(feeds_b, margins(), START, end, rule=None)
    bench_total = (bench.daily_equity[-1][1] / D(1000) - 1) * 100
    assert body["benchmark"]["total_return_after_costs_pct"] == str(
        bench_total.quantize(D("0.01"))
    )


# --------------------------------------------------------------------------
# Files: the daily check stores them, the API reads them (SYNTHETIC rows).


def _documents(symbol: str, data: rec.CoinData, fetched: datetime) -> dict:
    def kline_rows(bars, step):
        return [
            [
                str(b.open_ms),
                str(b.open),
                str(b.high),
                str(b.low),
                str(b.close),
                "1",
                str(b.open_ms + step - 1),
            ]
            for b in bars
        ]

    daily = [Bar(t, c, c, c, c) for t, c in sorted(data.daily_closes.items())]
    make = lambda rows, name, interval: format_dataset(  # noqa: E731
        rows, symbol=symbol, dataset=name, fetched_at=fetched, interval=interval
    )
    return {
        "1d": {"klines": make(kline_rows(daily, DAY), "klines", "1d")},
        "1h": {
            "klines": make(kline_rows(data.klines, HOUR_MS), "klines", "1h"),
            "mark": make(kline_rows(data.marks, HOUR_MS), "mark", "1h"),
            "funding": make(
                [[str(t), str(r)] for t, r in sorted(data.funding.items())],
                "funding",
                "1h",
            ),
        },
    }


def _tiers(path: Path, symbols=None) -> Path:
    """SYNTHETIC tier values in the shape of the real if1-margin-tiers.json:
    13 symbols, one tier-1 row each, ending 2026-12-05 (its holdout end)."""
    body = {
        "source": "https://example.invalid/synthetic",
        "retrieved_at": "2026-12-10T00:00:00Z",
        "provenance": {"rule": "SYNTHETIC test file"},
        "tiers": [
            {
                "symbol": s,
                "effective_from": "2019-12-01T00:00:00Z",
                "effective_until": "2026-12-05T00:00:00Z",
                "notional_floor": "0",
                "notional_cap": "50000",
                "maintenance_rate": "0.005",
                "maintenance_amount": "0",
            }
            for s in (symbols or study.MARGIN_FILE_SYMBOLS)
        ],
    }
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def test_daily_check_stores_the_files_and_the_api_reads_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    futures_api._CACHE.clear()
    api._CACHE.clear()
    end = START + 5 * DAY
    data = coins(end, UP)
    now = datetime(2027, 1, 2, 0, 30, tzinfo=UTC)
    calls = []

    def fake_fetch(
        *, symbol, start, now, include_mark, interval, perp_only, no_premium
    ):
        calls.append((symbol, interval, start, perp_only, no_premium))
        return _documents(symbol, data[symbol], now)[interval]

    folder = tmp_path / rec.FOLDER
    result = daily_check.vt_record_check(
        now, folder, _tiers(tmp_path / "tiers.json"), fake_fetch
    )
    assert result.ready, result.detail
    assert ("BTCUSDT", "1d", rec.HISTORY_START, True, True) in calls
    assert ("ETHUSDT", "1h", rec.START, True, True) in calls
    assert (folder / "um-futures" / "BTCUSDT_funding_8h.csv").is_file()
    assert json.loads((folder / rec.FIRST_RUN_FILE).read_text())["first_run_at"]
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    body = api.record_answer(now)
    assert body["label"] == rec.LABEL
    assert body["status"] == "RECORDING"
    assert body["computed_through"] == "2027-01-02T00:00:00Z"
    # ``page`` is beside the record: without it the answer is the daily check's.
    assert all(one["page"]["ema20"] for one in body["coins"])
    alone = [{k: v for k, v in c.items() if k != "page"} for c in body["coins"]]
    assert body | {"coins": alone} == result.evidence | {"as_of": body["as_of"]}


def test_api_without_files_answers_data_missing_with_the_label(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api._CACHE.clear()
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    body = api.record_answer(datetime(2027, 1, 2, tzinfo=UTC))
    assert body["label"] == rec.LABEL
    assert body["status"] == "DATA_MISSING"
    monkeypatch.delenv(futures_api.ROOT_ENV)
    api._CACHE.clear()
    assert api.record_answer(datetime(2027, 1, 2, tzinfo=UTC))["status"] == (
        "DATA_MISSING"
    )


def test_the_route_is_read_only_and_labelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api._CACHE.clear()
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        response = client.get("/api/research/vt-ema-paper-record")
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["label"] == "Paper record — not proven"
        assert client.post("/api/research/vt-ema-paper-record").status_code == 405


# --------------------------------------------------------------------------
# The direction in force since the last 00:00 UTC (review of 25550c05).


def test_the_first_morning_gives_the_direction() -> None:
    data = coins(START + DAY, UP)  # SYNTHETIC; daily closes to 2026-12-27
    body = rec.paper_record(
        data, None, as_of=datetime(2026, 12, 28, 1, tzinfo=UTC), first_run=None
    )
    assert body["status"] == "WAITING_FOR_FIRST_DAY"
    for coin in body["coins"]:
        now = coin["direction_now"]
        assert now["status"] == "AVAILABLE"
        assert now["signal_at"] == now["applies_from"] == "2026-12-28T00:00:00Z"
        assert now["direction"] == "long"
        assert now["differs_from_figures"] is None  # no figures yet
        assert D("0.45") < D(now["target_share_of_book"]) <= D("0.5")
    before = rec.paper_record(
        data, None, as_of=datetime(2026, 12, 27, 23, tzinfo=UTC), first_run=None
    )
    assert [c["direction_now"] for c in before["coins"]] == [None, None]


def test_the_morning_of_a_direction_change() -> None:
    flip = START + 5 * DAY
    end = START + 40 * DAY
    data = coins(end, [(flip, "0.0003"), (10**15, "-0.0006")])
    # The day the rule turns short: find the first 00:00 where it does.
    turn = next(
        n
        for n in range(1, 40)
        if answer(data, n)["coins"][0]["direction_now"]["direction"] == "short"
    )
    body = answer(data, turn)
    btc = body["coins"][0]
    assert btc["at_last_daily_close"]["position"] == "long"
    now = btc["direction_now"]
    assert now["direction"] == "short"
    assert now["applies_from"] == now["signal_at"] == body["computed_through"]
    assert now["differs_from_figures"] is True
    assert body["status"] == "RECORDING"
    assert "turned BTCUSDT short" in body["status_reason"]
    assert body["status_reason"] != "Up to date."
    # The next morning the figures follow: no difference any more.
    nxt = answer(data, turn + 1)["coins"][0]
    assert nxt["at_last_daily_close"]["position"] == "short"
    assert nxt["direction_now"]["differs_from_figures"] is False
    assert nxt["direction_now"]["applies_from"] == now["applies_from"]


def test_an_ordinary_day_agrees_with_the_figures() -> None:
    end = START + 10 * DAY
    body = answer(coins(end, UP), 10)
    assert body["status_reason"] == "Up to date."
    for coin in body["coins"]:
        now = coin["direction_now"]
        assert now["direction"] == coin["at_last_daily_close"]["position"] == "long"
        assert now["differs_from_figures"] is False
        assert now["applies_from"] == "2026-12-28T00:00:00Z"
        assert now["signal_at"] == "2027-01-07T00:00:00Z"
        # Set at the Monday reset (2027-01-04) and kept until the next one.
        assert D(now["target_share_of_book"]) > 0


def test_a_missing_last_daily_close_is_data_missing() -> None:
    end = START + 10 * DAY
    data = coins(end, UP)
    btc = data["BTCUSDT"]
    closes = {t: c for t, c in btc.daily_closes.items() if t < end - DAY}
    data["BTCUSDT"] = rec.CoinData(
        closes, btc.klines, btc.marks, btc.funding, 8, "synthetic"
    )
    body = answer(data, 10)
    now = body["coins"][0]["direction_now"]
    assert now["status"] == "data missing"
    assert now["direction"] is None and now["target_share_of_book"] is None
    assert body["status"] == "DATA_MISSING"  # the figures stop a day earlier too
    assert body["coins"][1]["direction_now"]["direction"] == "long"


# --------------------------------------------------------------------------
# The record's own margin file (owner-answer:vt-record-margin-dates).


def _fetch(data):
    def fake_fetch(*, symbol, start, now, include_mark, interval, **_):
        return _documents(symbol, data[symbol], now)[interval]

    return fake_fetch


def test_a_source_ending_2026_12_05_gives_a_record_on_the_first_day(
    tmp_path: Path,
) -> None:
    futures_api._CACHE.clear()
    end = START + DAY
    data = coins(end, UP)
    source = _tiers(tmp_path / "if1-margin-tiers.json")
    before = source.read_bytes()
    # The source as it is: no tier covers 2026-12-28 (the fault the review found).
    from trading_platform_api.research.carry_inputs import load_margin_schedule

    raw_tiers = load_margin_schedule(source, study.MARGIN_FILE_SYMBOLS)
    first = datetime(2026, 12, 29, 0, 30, tzinfo=UTC)
    as_is = rec.paper_record(data, raw_tiers, as_of=first, first_run=first)
    assert as_is["status"] == "DATA_FAULT"
    assert "margin tier unavailable" in as_is["stops"]["fault"]
    # Through the daily check: the record's own copy, the first day recorded.
    folder = tmp_path / rec.FOLDER
    result = daily_check.vt_record_check(first, folder, source, _fetch(data))
    assert result.ready, result.detail
    assert result.evidence["status"] == "RECORDING"
    assert result.evidence["computed_through"] == "2026-12-29T00:00:00Z"
    assert result.evidence["stops"]["fault"] is None
    assert source.read_bytes() == before  # the source file is unchanged
    copy = json.loads((folder / rec.MARGIN_FILE).read_text("utf-8"))
    assert [t["symbol"] for t in copy["tiers"]] == ["BTCUSDT", "ETHUSDT"]
    for tier in copy["tiers"]:
        assert tier["effective_from"] == "2026-12-28T00:00:00Z"
        assert tier["effective_until"] == "2028-01-01T00:00:00Z"
        assert (tier["maintenance_rate"], tier["notional_cap"]) == ("0.005", "50000")
    assert copy["provenance"]["source_file"] == "if1-margin-tiers.json"
    assert copy["provenance"]["source_file_sha256"] == sha256(before).hexdigest()
    assert "8114694998" in copy["provenance"]["recorded_in"]
    assert copy["provenance"]["source_tier_1_dates"]["BTCUSDT"] == {
        "effective_from": "2019-12-01T00:00:00Z",
        "effective_until": "2026-12-05T00:00:00Z",
    }


def test_the_daily_line_says_no_result_yet_until_the_first_day_closes(
    tmp_path: Path,
) -> None:
    futures_api._CACHE.clear()
    source = _tiers(tmp_path / "if1-margin-tiers.json")
    folder = tmp_path / rec.FOLDER
    data = coins(START + DAY, UP)  # SYNTHETIC prices
    # 02:10 on 2026-12-28: two closed hours, the day itself is still open.
    morning = {
        symbol: rec.CoinData(
            {t: c for t, c in coin.daily_closes.items() if t < START},
            coin.klines[:2],
            coin.marks[:2],
            {START: coin.funding[START]},
            8,
            "synthetic",
        )
        for symbol, coin in data.items()
    }
    waiting = daily_check.vt_record_check(
        datetime(2026, 12, 28, 2, 10, tzinfo=UTC),
        folder,
        source,
        _fetch(morning),
    )
    assert waiting.ready, waiting.detail
    assert waiting.detail == (
        "WAITING_FOR_FIRST_DAY: No result yet (Paper record — not proven)"
    )
    # The day has closed: the record's own figure, worded as before.
    futures_api._CACHE.clear()
    closed = daily_check.vt_record_check(
        datetime(2026, 12, 29, 2, 10, tzinfo=UTC),
        folder,
        source,
        _fetch(data),
    )
    assert closed.ready, closed.detail
    total = closed.evidence["book"]["total_return_after_costs_pct"]
    assert D(total) != 0
    assert closed.detail == (
        f"RECORDING through 2026-12-29T00:00:00Z: total {total}% after costs "
        "(Paper record — not proven)"
    )


@pytest.mark.parametrize("case", ["DATA_MISSING", "DATA_FAULT"])
def test_the_daily_line_names_a_first_day_without_a_result_as_a_problem(
    tmp_path: Path, case: str
) -> None:
    futures_api._CACHE.clear()
    data = coins(START + DAY, UP)  # SYNTHETIC prices
    btc = data["BTCUSDT"]
    marks = list(btc.marks)
    # The last hour is not in yet, or an hour inside the day has no mark.
    del marks[-1 if case == "DATA_MISSING" else 5]
    data["BTCUSDT"] = rec.CoinData(
        btc.daily_closes, btc.klines, marks, btc.funding, 8, "synthetic"
    )
    result = daily_check.vt_record_check(
        datetime(2026, 12, 29, 2, 10, tzinfo=UTC),
        tmp_path / rec.FOLDER,
        _tiers(tmp_path / "if1-margin-tiers.json"),
        _fetch(data),
    )
    assert not result.ready
    assert result.evidence["status"] == case
    assert result.detail == (
        f"{case}: no result, because no day could be worked out. "
        f"{result.evidence['status_reason']} (Paper record — not proven)"
    )
    assert "None" not in result.detail and "No result yet" not in result.detail


def test_the_margin_fault_returns_from_2028_01_01(tmp_path: Path) -> None:
    from trading_platform_api.research.carry_inputs import load_margin_schedule

    path = tmp_path / rec.MARGIN_FILE
    path.write_text(
        rec.record_margin_document(_tiers(tmp_path / "if1-margin-tiers.json")),
        encoding="utf-8",
    )
    tiers = load_margin_schedule(path, rec.SYMBOLS)
    end = vt.ms("2028-01-03")
    body = rec.paper_record(
        coins(end, UP),
        tiers,
        as_of=datetime(2028, 1, 3, 1, tzinfo=UTC),
        first_run=rec.START,
    )
    assert body["status"] == "DATA_FAULT"
    assert body["computed_through"] == "2028-01-01T00:00:00Z"
    assert "margin tier unavailable" in body["stops"]["fault"]


@pytest.mark.parametrize("case", ["missing", "no-eth"])
def test_a_missing_source_or_coin_is_said_plainly(tmp_path: Path, case) -> None:
    source = tmp_path / "if1-margin-tiers.json"
    if case == "no-eth":
        _tiers(source, [s for s in study.MARGIN_FILE_SYMBOLS if s != "ETHUSDT"])
    data = coins(START + DAY, UP)
    folder = tmp_path / rec.FOLDER
    first = datetime(2026, 12, 29, 0, 30, tzinfo=UTC)
    result = daily_check.vt_record_check(first, folder, source, _fetch(data))
    assert not result.ready
    expected = "is missing" if case == "missing" else "no tier-1 row for ETHUSDT"
    assert expected in result.detail and "nothing is guessed" in result.detail
    assert not folder.exists()  # nothing written
