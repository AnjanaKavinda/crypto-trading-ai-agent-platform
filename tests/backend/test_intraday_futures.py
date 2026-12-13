"""Focused tests for the IF1 ``intraday-futures-v1`` study build.

All candles, marks, funding and margin tiers here are labelled SYNTHETIC test
fixtures written to a temporary directory; nothing is real market data and no
result here is an IF1 result. The real protocol's dates are replaced by a
short SYNTHETIC calendar so the full pipeline runs in seconds.
"""

from __future__ import annotations

import json
import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research.candles import Candle
from trading_platform_api.research.carry_inputs import load_margin_schedule
from trading_platform_api.research.futures_data import HOUR_MS, format_dataset
from trading_platform_api.research.indicators import (
    atr_wilder,
    ema,
    prior_highest_high,
    prior_lowest_low,
    rsi_wilder,
)
from trading_platform_api.research.report import StudyError

D = Decimal
SYMBOLS = ("BTCUSDT", "DOGEUSDT")  # one carry symbol, one listed research perp
FIRST = datetime(2025, 12, 1, tzinfo=UTC)
FETCHED = datetime(2026, 2, 1, tzinfo=UTC)
PROTOCOL = replace(
    if1.PROTOCOL,
    symbols=SYMBOLS,
    warmup_start="2025-12-01",
    development_start="2025-12-15",
    development_end_exclusive="2026-01-15",
    holdout_start="2026-01-15",
    holdout_end_exclusive="2026-01-22",
    bootstrap_resamples=500,
)
LAST = datetime(2026, 1, 24, tzinfo=UTC)


def synthetic_candles(seed: int, count: int) -> list[Candle]:
    """SYNTHETIC deterministic random-walk candles (no real prices)."""
    rng = random.Random(seed)
    price = D("100")
    out = []
    for index in range(count):
        drift = D(rng.randint(-60, 60)) / D(10000)
        opening = price
        close = (opening * (1 + drift)).quantize(D("0.0001"))
        high = max(opening, close) * (1 + D(rng.randint(0, 20)) / D(10000))
        low = min(opening, close) * (1 - D(rng.randint(0, 20)) / D(10000))
        out.append(
            Candle(
                FIRST + timedelta(minutes=15 * index),
                opening,
                high.quantize(D("0.0001")),
                low.quantize(D("0.0001")),
                close,
                D(rng.randint(1, 500)),
            )
        )
        price = close
    return out


def _rows(candles: list[Candle], step: int) -> list[list[str]]:
    return [
        [
            str(int(c.open_time.timestamp() * 1000)),
            str(c.open),
            str(c.high),
            str(c.low),
            str(c.close),
            str(c.volume),
            str(int(c.open_time.timestamp() * 1000) + step - 1),
        ]
        for c in candles
    ]


def _hourly(candles: list[Candle]) -> list[Candle]:
    out = []
    for k in range(0, len(candles) - 3, 4):
        part = candles[k : k + 4]
        out.append(
            Candle(
                part[0].open_time,
                part[0].open,
                max(c.high for c in part),
                min(c.low for c in part),
                part[-1].close,
                sum((c.volume for c in part), D(0)),
            )
        )
    return out


def write_data(root: Path, *, holdout_shift: D = D(0), seed: int = 11) -> None:
    """SYNTHETIC research-data/futures layout for the two test symbols."""
    folder = root / "um-futures"
    folder.mkdir(parents=True, exist_ok=True)
    count = int((LAST - FIRST).total_seconds() // 900)
    holdout_ms = if1._ms(PROTOCOL.holdout_start)
    for offset, symbol in enumerate(SYMBOLS):
        m15 = synthetic_candles(seed + offset, count)
        if holdout_shift:
            m15 = [
                replace(
                    c,
                    open=c.open + holdout_shift,
                    high=c.high + holdout_shift,
                    low=c.low + holdout_shift,
                    close=c.close + holdout_shift,
                )
                if int(c.open_time.timestamp() * 1000) >= holdout_ms
                else c
                for c in m15
            ]
        h1 = _hourly(m15)
        extra = (
            {
                "listed_at": "2025-11-30T10:00:00Z",
                "first_candle": "2025-12-01T00:00:00Z",
                "funding_interval_source": "binance-fundingInfo",
            }
            if symbol == "DOGEUSDT"
            else None
        )
        sets = {
            ("klines", "15m"): _rows(m15, 900_000),
            ("mark", "15m"): _rows(m15, 900_000),
            ("klines", "1h"): _rows(h1, HOUR_MS),
            ("mark", "1h"): _rows(h1, HOUR_MS),
        }
        for (dataset, interval), rows in sets.items():
            document = format_dataset(
                rows,
                symbol=symbol,
                dataset=dataset,
                fetched_at=FETCHED,
                extra=extra,
                interval=interval,
            )
            (folder / f"{symbol}_{dataset}_{interval}.csv").write_text(
                document, encoding="utf-8", newline="\n"
            )
        start = int(FIRST.timestamp() * 1000)
        end = int(LAST.timestamp() * 1000)
        funding = [[str(at), "0.0001"] for at in range(start, end, 8 * HOUR_MS)]
        document = format_dataset(
            funding,
            symbol=symbol,
            dataset="funding",
            fetched_at=FETCHED,
            snapped=(0, 0),
            extra=extra,
        )
        (folder / f"{symbol}_funding_8h.csv").write_text(
            document, encoding="utf-8", newline="\n"
        )


def write_margins(path: Path, cap: str = "50000") -> Path:
    """SYNTHETIC Amendment-1-style tier file (not Binance's values)."""
    path.write_text(
        json.dumps(
            {
                "source": "https://example.invalid/synthetic-margin-tiers",
                "retrieved_at": "2026-01-30T00:00:00Z",
                "tiers": [
                    {
                        "symbol": symbol,
                        "effective_from": "2025-01-01T00:00:00Z",
                        "effective_until": "2027-01-01T00:00:00Z",
                        "notional_floor": "0",
                        "notional_cap": cap,
                        "maintenance_rate": "0.01",
                        "maintenance_amount": "0",
                    }
                    for symbol in SYMBOLS
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


# ------------------------------------------------------------------ indicators


def test_incremental_indicators_equal_the_platform_formulas() -> None:
    candles = synthetic_candles(3, 600)
    closes = [c.close for c in candles]
    expected = {
        "ema200": ema(closes, 200),
        "ema10": ema(closes, 10),
        "rsi2": rsi_wilder(closes, 2),
        "atr14": atr_wilder(candles, 14),
        "hh48": prior_highest_high(candles, 48),
        "ll24": prior_lowest_low(candles, 24),
    }
    makers = {
        "ema200": if1.Ema(200),
        "ema10": if1.Ema(10),
        "rsi2": if1.WilderRsi(2),
        "atr14": if1.WilderAtr(14),
        "hh48": if1.PriorExtreme(48, highest=True),
        "ll24": if1.PriorExtreme(24, highest=False),
    }
    got: dict[str, list[Decimal | None]] = {name: [] for name in makers}
    for c in candles:
        got["ema200"].append(makers["ema200"].update(c.close))  # type: ignore[attr-defined]
        got["ema10"].append(makers["ema10"].update(c.close))  # type: ignore[attr-defined]
        got["rsi2"].append(makers["rsi2"].update(c.close))  # type: ignore[attr-defined]
        got["atr14"].append(makers["atr14"].update(c.high, c.low, c.close))  # type: ignore[attr-defined]
        got["hh48"].append(makers["hh48"].update(c.high))  # type: ignore[attr-defined]
        got["ll24"].append(makers["ll24"].update(c.low))  # type: ignore[attr-defined]
    assert got == expected


# ------------------------------------------------------------- trade arithmetic


def _book(cap: str = "50000", tmp: Path | None = None) -> if1.Book:
    assert tmp is not None
    margins = load_margin_schedule(write_margins(tmp / "m.json", cap), symbols=SYMBOLS)
    return if1.Book("I1", D(1), PROTOCOL, margins, D("1300"))


def _bar(at: int, o: str, h: str, low: str, c: str) -> if1.Bar:
    return if1.Bar(at, D(o), D(h), D(low), D(c), D(1))


START = int(datetime(2026, 1, 5, tzinfo=UTC).timestamp() * 1000)


def test_long_trade_pays_fees_slippage_and_settled_funding(tmp_path: Path) -> None:
    book = _book(tmp=tmp_path)
    book.enter("DOGEUSDT", _bar(START, "100", "100", "100", "100"), 1, D("10"))
    position = book.positions["DOGEUSDT"]
    assert position.notional == D("100")  # 1300 / 13
    assert position.fill == D("100.05")  # 5 bps slippage (not a major)
    book.settle("DOGEUSDT", START, D("0.001"), D("100"))  # at the entry open: none
    book.settle("DOGEUSDT", START + HOUR_MS, D("0.001"), D("100"))
    book.close("DOGEUSDT", D("110"), START + 2 * HOUR_MS, "SIGNAL_EXIT")
    trade = book.trades[0]
    units = D(1) / D("100.05")
    proceeds = units * D("110") * (1 - D("0.0005"))
    funding = -D("0.001") * units * D("100")
    expected = proceeds - 1 - D("0.0005") - D("0.0005") * proceeds + funding
    assert abs(trade.net_return - expected) < D("1e-24")
    assert book.equity == D("1300") + D("100") * trade.net_return


def test_stops_gap_and_touch_and_short_liquidation(tmp_path: Path) -> None:
    book = _book(tmp=tmp_path)
    book.enter("BTCUSDT", _bar(START, "100", "100", "100", "100"), 1, D("2"))
    stop = book.positions["BTCUSDT"].stop
    assert stop == D("100.03") - 2  # majors: 3 bps
    book.intrabar("BTCUSDT", _bar(START, "97", "97", "90", "95"), None, 900_000)
    assert book.trades[-1].reason == "STOP_GAP"
    book.enter("BTCUSDT", _bar(START, "100", "100", "100", "100"), 1, D("2"))
    book.intrabar("BTCUSDT", _bar(START, "100", "101", "99", "100"), None, 900_000)
    assert book.unchecked_bars == 1 and "BTCUSDT" in book.positions
    book.positions.clear()
    book.enter("BTCUSDT", _bar(START, "100", "100", "100", "100"), 1, D("2"))
    book.intrabar(
        "BTCUSDT",
        _bar(START, "100", "101", "97", "99"),
        _bar(START, "100", "101", "97", "99"),
        900_000,
    )
    assert book.trades[-1].reason == "STOP"
    # A short at 1x is liquidated when the mark nearly doubles (rate 1%).
    book.enter("BTCUSDT", _bar(START, "100", "100", "100", "100"), -1, D("500"))
    book.intrabar(
        "BTCUSDT",
        _bar(START, "100", "199", "100", "150"),
        _bar(START, "100", "199", "100", "150"),
        900_000,
    )
    assert book.trades[-1].reason == "LIQUIDATION"
    assert book.trades[-1].net_return == -(1 + D("0.0005"))
    assert book.liquidations == 1


def test_verdict_rules() -> None:
    def h(name: str, met: bool) -> dict[str, object]:
        return {"hurdle": name, "met": met}

    assert (
        if1.verdict_for([h("trades", True), h("expectancy", True)]) == "PASS_TO_FORWARD"
    )
    assert if1.verdict_for([h("trades", True), h("expectancy", False)]) == "FAIL"
    assert (
        if1.verdict_for([h("trades", False), h("expectancy", False)]) == "INCONCLUSIVE"
    )


def test_bootstrap_is_deterministic_and_uses_the_bonferroni_index() -> None:
    returns = [D("0.01"), D("-0.02"), D("0.005"), D("0.03")] * 10
    lower = if1.bootstrap_lower_bound(returns, PROTOCOL)
    assert lower == if1.bootstrap_lower_bound(returns, PROTOCOL)
    assert lower is not None and lower < sum(returns) / len(returns)
    assert int(if1.PROTOCOL.bootstrap_lower_quantile * 20000) == 166


def test_first_full_month() -> None:
    assert if1.first_full_month(int(FIRST.timestamp() * 1000)) == int(
        FIRST.timestamp() * 1000
    )
    mid = int(datetime(2020, 9, 14, 3, tzinfo=UTC).timestamp() * 1000)
    assert if1.first_full_month(mid) == int(
        datetime(2020, 10, 1, tzinfo=UTC).timestamp() * 1000
    )


def test_gap_through_the_stop_exits_at_the_open_before_liquidation(
    tmp_path: Path,
) -> None:
    book = _book(tmp=tmp_path)
    book.enter("BTCUSDT", _bar(START, "100", "100", "100", "100"), -1, D("2"))
    gapped = _bar(START, "150", "199", "150", "160")
    book.intrabar("BTCUSDT", gapped, gapped, 900_000)
    assert book.trades[-1].reason == "STOP_GAP" and book.liquidations == 0


def test_an_entry_without_free_margin_is_skipped_and_counted(tmp_path: Path) -> None:
    book = _book(tmp=tmp_path)
    book.equity = D("-1")  # SYNTHETIC: margin already lost
    book.enter("BTCUSDT", _bar(START, "100", "100", "100", "100"), 1, D("2"))
    assert not book.positions and book.skipped_no_margin == 1


# ------------------------------------------------------------------ whole study


def _both(data: Path, out: Path, margins: Path) -> dict[str, object]:
    first = if1.run_intraday_study(data, out, margins, PROTOCOL, stage="development")
    assert first["holdout"]["status"] == "NOT_RUN" and first["verdicts"] == {}
    assert not (data / if1.CLAIM_NAME).exists()
    return if1.run_intraday_study(data, out, margins, PROTOCOL, stage="holdout")


def test_run_writes_development_then_claims_the_holdout_once(tmp_path: Path) -> None:
    data, out = tmp_path / "data", tmp_path / "out"
    write_data(data)
    margins = write_margins(tmp_path / "tiers.json")
    report: dict[str, Any] = _both(data, out, margins)
    assert report["preflight_problems"] == []
    assert set(report["verdicts"]) == {
        f"{r}-{t}" for r in if1.RULES for t in if1.TIMEFRAMES
    }
    for test in report["development"]["tests"].values():
        summary = test["costs_1x"]
        assert summary["trades"] == sum(
            s["trades"] for s in summary["by_symbol"].values()
        )
        assert len(summary["windows"]) == 4
        assert "bootstrap_lower_bound" in summary
        assert test["costs_1.5x"]["trades"] > 0 or summary["trades"] == 0
    assert any(t["costs_1x"]["trades"] for t in report["development"]["tests"].values())
    for item in report["verdicts"].values():
        assert item["verdict"] in {"PASS_TO_FORWARD", "FAIL", "INCONCLUSIVE"}
        assert {h["data_set"] for h in item["hurdles"]} == {"D", "H"}
    assert (data / if1.CLAIM_NAME).exists()
    assert (out / "intraday-futures-v1.md").exists()
    with pytest.raises(StudyError):
        if1.run_intraday_study(data, out, margins, PROTOCOL, stage="holdout")
    with pytest.raises(StudyError, match="written once"):
        if1.run_intraday_study(data, out, margins, PROTOCOL, stage="development")


def test_development_never_reads_the_holdout(tmp_path: Path) -> None:
    """Changing only holdout-period candles leaves the development result as is."""
    margins = write_margins(tmp_path / "tiers.json")
    results = []
    for name, shift in (("a", D(0)), ("b", D("7"))):
        data = tmp_path / name
        write_data(data, holdout_shift=shift)
        results.append(_both(data, tmp_path / f"out-{name}", margins))
    assert results[0]["development"] == results[1]["development"]
    assert results[0]["holdout"] != results[1]["holdout"]
    assert results[0]["binding"]["data_sha256"] != results[1]["binding"]["data_sha256"]


def test_preflight_fails_closed_before_any_evaluation(tmp_path: Path) -> None:
    data = tmp_path / "data"
    write_data(data)
    (data / "um-futures" / "DOGEUSDT_mark_1h.csv").unlink()
    report = if1.run_intraday_study(
        data, tmp_path / "out", write_margins(tmp_path / "t.json"), PROTOCOL
    )
    assert report["development"]["status"] == "UNAVAILABLE"
    assert any("DOGEUSDT" in item for item in report["preflight_problems"])
    assert not (data / if1.CLAIM_NAME).exists()


def test_a_changed_file_after_validation_fails_closed(tmp_path: Path) -> None:
    data = tmp_path / "data"
    write_data(data)
    path = data / "um-futures" / "BTCUSDT_klines_15m.csv"
    with pytest.raises(StudyError, match="changed after validation"):
        list(if1.stream_rows(path, "0" * 64, 2**62))


def test_holdout_refuses_changed_inputs_without_claiming(tmp_path: Path) -> None:
    data, out = tmp_path / "data", tmp_path / "out"
    write_data(data)
    margins = write_margins(tmp_path / "tiers.json")
    if1.run_intraday_study(data, out, margins, PROTOCOL, stage="development")
    write_data(data, holdout_shift=D("3"))  # SYNTHETIC: files changed afterwards
    with pytest.raises(StudyError, match="Nothing was claimed"):
        if1.run_intraday_study(data, out, margins, PROTOCOL, stage="holdout")
    assert not (data / if1.CLAIM_NAME).exists()


def _drop_rows(path: Path, times: set[int]) -> None:
    """Rewrite a SYNTHETIC file without some rows (new digest, still valid)."""
    lines = path.read_text("utf-8").splitlines()
    header = lines[0].rsplit(" content_sha256=", 1)[0]
    body = [lines[1]] + [x for x in lines[2:] if int(x.split(",")[0]) not in times]
    document = header + "\n" + "\n".join(body) + "\n"
    from hashlib import sha256

    digest = sha256(document.encode()).hexdigest()
    path.write_text(
        header + f" content_sha256={digest}\n" + "\n".join(body) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def test_preflight_rejects_a_halt_at_a_settlement_and_short_funding(
    tmp_path: Path,
) -> None:
    data = tmp_path / "data"
    write_data(data)
    settlement = if1._ms("2026-01-16T08:00:00")
    # A 2-candle 15m halt (accepted by E11b) covering a funding settlement.
    _drop_rows(
        data / "um-futures" / "DOGEUSDT_klines_15m.csv",
        {settlement, settlement + 900_000},
    )
    funding = data / "um-futures" / "BTCUSDT_funding_8h.csv"
    _drop_rows(
        funding,
        {
            int(x.split(",")[0])
            for x in funding.read_text("utf-8").splitlines()[2:]
            if int(x.split(",")[0]) >= if1._ms(PROTOCOL.holdout_start)
        },
    )
    report = if1.run_intraday_study(
        data, tmp_path / "out", write_margins(tmp_path / "t.json"), PROTOCOL
    )
    problems = " | ".join(report["preflight_problems"])
    assert "DOGEUSDT klines 15m: no bar at funding settlement" in problems
    assert "BTCUSDT funding: ends" in problems
    assert report["development"]["status"] == "UNAVAILABLE"


def test_preflight_requires_margin_tiers_to_four_times_capital(tmp_path: Path) -> None:
    data = tmp_path / "data"
    write_data(data)
    report = if1.run_intraday_study(
        data, tmp_path / "out", write_margins(tmp_path / "t.json", cap="3999"), PROTOCOL
    )
    assert any("margin tiers do not cover" in p for p in report["preflight_problems"])


# ---------------------------------------------------------- IF1 margin file

OWNER_PERP_TIERS = Path("docs/research/data/if1-research-perp-tier1.json")


def write_carry_tiers(path: Path, rate: str = "0.005", cap: str = "50000") -> Path:
    """SYNTHETIC stand-in for the owner's carry margin file (not his values)."""
    path.write_text(
        json.dumps(
            {
                "source": "https://example.invalid/synthetic-carry-tiers",
                "retrieved_at": "2026-11-26T00:00:00Z",
                "tiers": [
                    {
                        "symbol": symbol,
                        "effective_from": "2021-09-30T00:00:00Z",
                        "effective_until": "2026-11-25T00:00:00Z",
                        "notional_floor": "0",
                        "notional_cap": cap,
                        "maintenance_rate": rate,
                        "maintenance_amount": "0",
                    }
                    for symbol in (
                        "BTCUSDT",
                        "ETHUSDT",
                        "BNBUSDT",
                        "SOLUSDT",
                        "XRPUSDT",
                    )
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


def test_owner_tier_file_holds_the_eight_research_perpetuals() -> None:
    body = json.loads(OWNER_PERP_TIERS.read_text("utf-8"))
    values = {
        row["symbol"]: (row["maintenance_rate"], row["notional_cap"])
        for row in body["tier_1"]
    }
    assert values == {
        "DOGEUSDT": ("0.0065", "80000"),
        "ADAUSDT": ("0.005", "10000"),
        "AVAXUSDT": ("0.005", "25000"),
        "LINKUSDT": ("0.005", "10000"),
        "LTCUSDT": ("0.005", "10000"),
        "DOTUSDT": ("0.0065", "10000"),
        "TRXUSDT": ("0.0065", "10000"),
        "BCHUSDT": ("0.005", "10000"),
    }
    assert body["retrieved_at"] == "2026-12-10T00:00:00Z"


def test_margin_file_applies_the_highest_rate_and_smallest_cap(tmp_path: Path) -> None:
    out = tmp_path / "if1-margin-tiers.json"
    document = if1.build_margin_tiers(
        write_carry_tiers(tmp_path / "carry.json"), OWNER_PERP_TIERS, out
    )
    assert document["provenance"]["combined"] == {
        "maintenance_rate": "0.0065",
        "notional_cap": "10000",
    }
    schedule = load_margin_schedule(out, symbols=if1.SYMBOLS)
    assert {t.symbol for t in schedule.tiers} == set(if1.SYMBOLS)
    assert all(t.rate == D("0.0065") and t.cap == D("10000") for t in schedule.tiers)
    # A carry symbol with a higher rate or a smaller cap wins (SYNTHETIC).
    harder = if1.build_margin_tiers(
        write_carry_tiers(tmp_path / "c2.json", rate="0.01", cap="5000"),
        OWNER_PERP_TIERS,
        tmp_path / "o2.json",
    )
    assert harder["provenance"]["combined"] == {
        "maintenance_rate": "0.01",
        "notional_cap": "5000",
    }


def test_margin_file_effective_from_only_widens_earlier(tmp_path: Path) -> None:
    """owner-answer:fvt-margin-dates on #516: same values, earlier start only."""
    carry = write_carry_tiers(tmp_path / "carry.json")
    plain = if1.build_margin_tiers(carry, OWNER_PERP_TIERS, tmp_path / "a.json")
    assert "effective_from_widened" not in plain["provenance"]
    wide = if1.build_margin_tiers(
        carry, OWNER_PERP_TIERS, tmp_path / "b.json", effective_from="2019-12-01"
    )
    assert {t["effective_from"] for t in wide["tiers"]} == {"2019-12-01T00:00:00Z"}
    assert [
        {k: v for k, v in t.items() if k != "effective_from"} for t in wide["tiers"]
    ] == [{k: v for k, v in t.items() if k != "effective_from"} for t in plain["tiers"]]
    assert wide["provenance"]["combined"] == plain["provenance"]["combined"]
    assert wide["provenance"]["effective_from_widened"]["to"] == "2019-12-01T00:00:00Z"
    schedule = load_margin_schedule(tmp_path / "b.json", symbols=if1.SYMBOLS)
    assert {t.symbol for t in schedule.tiers} == set(if1.SYMBOLS)
    for bad in ("2020-07-01", "2019-13-01", "20191201"):
        out = tmp_path / f"bad-{bad}.json"
        with pytest.raises(StudyError):
            if1.build_margin_tiers(carry, OWNER_PERP_TIERS, out, effective_from=bad)
        assert not out.exists()


def test_margin_file_fails_closed_below_four_times_capital(tmp_path: Path) -> None:
    out = tmp_path / "o.json"
    with pytest.raises(StudyError, match="below 4 x capital"):
        if1.build_margin_tiers(
            write_carry_tiers(tmp_path / "c.json", cap="3000"), OWNER_PERP_TIERS, out
        )
    assert not out.exists()


def test_preflight_rejects_a_file_truncated_after_the_warm_up_start(
    tmp_path: Path,
) -> None:
    """Codex on #649: a later start needs a reason (listing or a warmed D)."""
    data = tmp_path / "data"
    write_data(data)
    path = data / "um-futures" / "BTCUSDT_klines_15m.csv"
    cut = if1._ms("2025-12-10")  # SYNTHETIC: after the warm-up start
    _drop_rows(
        path,
        {
            int(x.split(",")[0])
            for x in path.read_text("utf-8").splitlines()[2:]
            if int(x.split(",")[0]) < cut
        },
    )
    report = if1.run_intraday_study(
        data, tmp_path / "out", write_margins(tmp_path / "t.json"), PROTOCOL
    )
    assert any(
        "BTCUSDT klines_15m: data starts" in p and "truncated input" in p
        for p in report["preflight_problems"]
    )
    assert report["development"]["status"] == "UNAVAILABLE"
