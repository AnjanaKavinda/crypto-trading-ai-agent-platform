"""``hand-paper-record-v1`` (#516). ALL DATA SYNTHETIC: no result about any market."""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from test_signal_engine import FakeSpot
from test_spot_research_api import client_for
from trading_platform_api import futures_api
from trading_platform_api import hand_paper_record_api as api
from trading_platform_api.research import daily_check
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.broad_data import DAY_MS, QUARTER
from trading_platform_api.research.broad_table import Bench
from trading_platform_api.research.broad_trades import (
    STRESS,
    Minimums,
    Said,
    Trade,
    cell,
    hold,
)
from trading_platform_api.research.futures_data import (
    HOUR_MS,
    LISTED_SYMBOLS,
    format_dataset,
)
from trading_platform_api.research.report import StudyError

D = Decimal
DOCS = Path(__file__).resolve().parents[2] / "docs" / "research" / "data"
WRITTEN = datetime(2027, 2, 27, 9, 0, tzinfo=UTC)  # the freeze record is written then
START = datetime(2027, 2, 28, tzinfo=UTC)  # so the start is the next 00:00 UTC
START_MS = int(START.timestamp() * 1000)
DAYS = 40  # synthetic days after the start


def at_day(n: int, minutes: int = 0) -> datetime:
    return START + timedelta(days=n, minutes=minutes)


def ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def spec(column: Any) -> dict[str, Any]:
    return rec._spec(column)


def own_columns(code: str, timeframe: str) -> list[Any]:
    bench = Bench(None, rec.signal(code), timeframe, Said())  # type: ignore[arg-type]
    return [column for column in bench.columns if column.own]


def own_column(code: str, timeframe: str) -> Any:
    return own_columns(code, timeframe)[0]


HOLDS = {  # SYNTHETIC: the freeze command works T5's out on the data before 2025
    "final_holds": {"T5 4h": {"rare": False, "column": spec(own_column("T5", "4h"))}},
    "member_holds": {
        "t1-4h": spec(next(c for c in own_columns("T1", "4h") if c.own_stop)),
        "r2-1h": spec(hold(24)),
        "t3-4h": spec(hold(48)),
    },
}
CHECKS = {"t1-4h": D("0.1"), "r2-1h": D("0.2"), "t3-4h": D("0.3")}  # SYNTHETIC
MINIMUMS = {coin: Minimums(D(5), D("0.001"), D("0.001")) for coin in rec.COINS}


def freeze_raw(checks: dict[str, Decimal] = CHECKS) -> bytes:
    facts = rec.freeze_facts(
        HOLDS,
        checks,
        MINIMUMS,
        "2026-12-27",
        now=WRITTEN,
        commit="synthetic",
        files_sha256="0" * 64,
        rules_sha256="1" * 64,
    )
    return rec.freeze_bytes(facts)


FROZEN = rec.read_freeze(freeze_raw())


def make_rows(end: datetime, seed: int = 7) -> dict[str, dict[str, list[list[str]]]]:
    """SYNTHETIC coins that share most of their moves, from the warm-up to ``end``."""
    first, last = FROZEN.warm_up_from, ms(end)
    common = random.Random(seed)
    shared = [common.gauss(0, 60) for _ in range(first, last, QUARTER)]
    found = {}
    for k, coin in enumerate(rec.COINS):
        rng, price, quarters = random.Random(f"{seed}-{k}"), 40_000, []
        for i, at in enumerate(range(first, last, QUARTER)):
            opened = price
            price = max(5_000, price + int(shared[i] + rng.gauss(0, 50)))
            high, low = max(opened, price) + 15, min(opened, price) - 15
            volume = str(5 + rng.randrange(20))
            quarters.append([str(at), *map(str, (opened, high, low, price)), volume])
        hours = []
        for i in range(0, len(quarters) - len(quarters) % 4, 4):
            four = quarters[i : i + 4]
            hours.append(
                [
                    four[0][0],
                    four[0][1],
                    str(max(int(r[2]) for r in four)),
                    str(min(int(r[3]) for r in four)),
                    four[-1][4],
                    str(sum(int(r[5]) for r in four)),
                ]
            )
        funding = [[str(at), "0.0001"] for at in range(first, last, 8 * HOUR_MS)]
        found[coin] = {"15m": quarters, "1h": hours, "funding": funding}
    return found


def coin_rows(raw: dict[str, dict[str, list[list[str]]]]) -> dict[str, rec.CoinRows]:
    return {
        coin: rec.CoinRows(
            [tuple(r) for r in one["15m"]],
            [tuple(r) for r in one["1h"]],
            [(int(at), D(rate)) for at, rate in one["funding"]],
            "2027-04-09T00:00:00Z",
        )
        for coin, one in raw.items()
    }


@pytest.fixture(scope="module")
def raw() -> dict[str, dict[str, list[list[str]]]]:
    return make_rows(at_day(DAYS, 60))


@pytest.fixture(scope="module")
def rows(raw: dict[str, dict[str, list[list[str]]]]) -> dict[str, rec.CoinRows]:
    return coin_rows(raw)


def answer(rows: dict[str, rec.CoinRows], day: int, **more: Any) -> dict[str, Any]:
    return rec.paper_record(rows, FROZEN, as_of=at_day(day, 40), **more)


# ---- the text and the freeze record -----------------------------------------------------


def test_the_approved_texts_are_pinned_as_the_owner_approved_them() -> None:
    for name, (comment, sha) in rec.TEXTS.items():
        assert hashlib.sha256((DOCS / name).read_bytes()).hexdigest() == sha, name
        assert comment.startswith(rec.ISSUE + "#issuecomment-")
    assert (
        b"hand-paper-record-v1"
        in (DOCS / "broad-signal-all-weather-plan-v2.md").read_bytes()
    )
    assert rec.LABEL == "Lead — followed on paper, nothing passed"


def test_three_members_and_the_shown_lines() -> None:
    members = [
        (b.key, b.legs[0].code, b.legs[0].timeframe, b.legs[0].hold)
        for b in rec.MEMBERS
    ]
    assert members == [
        ("t1-4h", "T1", "4h", "own exit"),
        ("r2-1h", "R2", "1h", "24h"),
        ("t3-4h", "T3", "4h", "48h"),
    ]
    # T1's own exit is the column with its own stop, not the long trend.
    t1 = next(c for c in own_columns("T1", "4h") if c.name == "own exit")
    assert t1.own_stop and not t1.long_trend
    assert [b.key for b in rec.LINES] == [
        "t5-4h",
        "group-btc-not-falling",
        "t1-4h-sells",
        "r2-1h-sells",
        "t3-4h-sells",
    ]
    assert rec.LINES[0].legs[0].hold == "final"  # reading 1
    assert all(leg.side == -1 for b in rec.LINES[2:] for leg in b.legs)  # reading 2
    assert [b.key for b in rec.LINES if b.waits_for] == ["group-btc-not-falling"]
    assert {"M6", "T5"} & {leg.code for b in rec.MEMBERS for leg in b.legs} == set()


def test_the_freeze_record_names_the_start_the_check_and_the_readings() -> None:
    facts = json.loads(freeze_raw())
    assert facts["start"] == "2027-02-28T00:00:00Z"  # the next 00:00 UTC
    assert facts["warm_up_from"] == "2026-10-01T00:00:00Z"  # 150 days before
    assert facts["judgement"] == "2029-02-28T00:00:00Z"
    assert facts["label"] == rec.LABEL
    assert facts["owner_readings"] == list(rec.OWNER_READINGS)
    assert facts["readings"].endswith("8141463938")
    assert facts["member_check"]["started"] == ["t1-4h", "r2-1h", "t3-4h"]
    assert FROZEN.sha256 == hashlib.sha256(freeze_raw()).hexdigest()
    with pytest.raises(StudyError):
        rec.read_freeze(json.dumps(facts | {"text_sha256": "0" * 64}).encode())
    with pytest.raises(StudyError):
        rec.read_freeze(
            json.dumps(facts | {"warm_up_from": "2027-01-01T00:00:00Z"}).encode()
        )


def test_a_member_at_or_below_zero_does_not_start_and_is_not_replaced() -> None:
    frozen = rec.read_freeze(freeze_raw(CHECKS | {"r2-1h": D(0)}))
    assert frozen.started == ("t1-4h", "t3-4h")
    members, lines = rec.books_of(frozen)
    assert [b.key for b in members] == ["t1-4h", "t3-4h"]
    assert [b.key for b in lines] == ["t5-4h", "t1-4h-sells", "t3-4h-sells"]
    group = next(b for b in rec.lines_of(frozen) if b.key == "group-btc-not-falling")
    assert [(leg.code, leg.share) for leg in group.legs] == [
        ("T1", D("0.5")),
        ("T3", D("0.5")),
    ]
    assert json.loads(freeze_raw())["line_reading"] == rec.LINE_READING
    alone = rec.read_freeze(freeze_raw(dict.fromkeys(CHECKS, D(0)) | {"t3-4h": D(1)}))
    assert [b.key for b in rec.lines_of(alone)] == [
        "t5-4h",
        "group-btc-not-falling",
        "t3-4h-sells",
    ]
    with pytest.raises(rec.ReadOnlyError, match="NO_MEMBER_STARTS"):
        freeze_raw(dict.fromkeys(CHECKS, D("-0.1")))
    with pytest.raises(rec.ReadOnlyError, match="CHECK_MISSING"):
        freeze_raw({"t1-4h": D(1)})


def test_t5s_hold_is_the_engines_final_hold_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Unit:
        rare = False
        final = type("Final", (), {"name": "120h"})()

    monkeypatch.setattr(rec, "unit", lambda bench: Unit())
    monkeypatch.setattr(
        rec, "listen", lambda market, signals, tf: {signals[0].code: Said()}
    )
    monkeypatch.setattr(rec, "Tools", lambda market: None)
    found = rec.frozen_holds(None)  # type: ignore[arg-type]
    assert {k: v["column"]["name"] for k, v in found["final_holds"].items()} == {
        "T5 4h": "120h"
    }
    assert found["member_holds"] == HOLDS["member_holds"]
    Unit.final = type("Final", (), {"name": None})()
    with pytest.raises(rec.ReadOnlyError, match="NO_FINAL_HOLD"):
        rec.frozen_holds(None)  # type: ignore[arg-type]


# ---- the record trades exactly what the engine trades ----------------------------------


def engine_trades(
    rows: dict[str, rec.CoinRows], end: int
) -> dict[tuple[str, bool], list]:
    """broad_trades.cell on a market with much more data after ``end``."""
    run = rec.replay(rows, FROZEN, end)  # for the market and its tools only
    found = {}
    for book in (*run.members, *run.lines):
        for leg in book.legs:
            said = rec.listen(run.market, [rec.signal(leg.code)], leg.timeframe)[
                leg.code
            ]
            bench = Bench(
                run.tools, rec.signal(leg.code), leg.timeframe, said, run.baseline
            )
            column = rec._column(bench, leg, FROZEN)
            trades, _, _ = cell(said, bench.maker(column, True), side=leg.side)
            found[book.key, leg.code, leg.timeframe] = trades
    return found


def test_closed_and_open_trades_are_the_engines_own(
    rows: dict[str, rec.CoinRows],
) -> None:
    middle = START_MS + 20 * DAY_MS
    record = rec.replay(rows, FROZEN, middle)
    later = engine_trades(rows, START_MS + (DAYS - 1) * DAY_MS)
    count = opened = 0
    for book in (*record.members, *record.lines):
        for leg in book.legs:
            mine = [h for h in record.trades[book.key, False] if h.leg == leg]
            theirs = {
                (t.coin, t.now): t
                for t in later[book.key, leg.code, leg.timeframe]
                if t.now < middle
            }
            assert {(h.trade.coin, h.trade.now) for h in mine} == set(theirs)
            for held in mine:
                real = theirs[held.trade.coin, held.trade.now]
                count += 1
                assert held.trade.entry >= START_MS  # the group starts flat
                if rec.is_open_at(held, middle):
                    opened += 1
                    assert real.out >= middle
                    assert held.trade.marks == real.marks[: len(held.trade.marks)]
                else:
                    # Every field; ``market`` follows the year to date (limitations), and
                    # ``small`` is at the record's own size (section 6).
                    assert held.trade == replace(real, small=held.trade.small)
    assert count > 20 and opened > 0  # SYNTHETIC data with signals on every member


def test_each_trade_is_a_seventh_of_its_members_share(
    rows: dict[str, rec.CoinRows],
) -> None:
    run = rec.replay(rows, FROZEN, START_MS + 30 * DAY_MS)
    weights = {
        (h.book, h.leg.code): h.weight for helds in run.trades.values() for h in helds
    }
    assert weights[("t1-4h", "T1")] == D(1) / 7
    assert weights[("t3-4h-sells", "T3")] == D(1) / 7
    assert weights[("t5-4h", "T5")] == D(1) / 7
    sells = [
        h for key in ("t1-4h-sells", "r2-1h-sells") for h in run.trades[key, False]
    ]
    assert sells and all(h.trade.side == -1 for h in sells)


def test_the_owners_hours_hold_signals_from_03_to_17_utc(rows) -> None:
    run = rec.replay(rows, FROZEN, START_MS + 30 * DAY_MS)
    for book in rec.MEMBERS:
        for held in run.trades[book.key, True]:
            assert 3 * HOUR_MS <= held.trade.now % DAY_MS <= 17 * HOUR_MS


# ---- values, the stop and the answer ----------------------------------------------------


def trade(**more: Any) -> Trade:
    base = dict(
        coin="BTCUSDT",
        side=1,
        now=START_MS,
        entry=START_MS + QUARTER,
        out=START_MS + 3 * DAY_MS,
        free=START_MS + 3 * DAY_MS + QUARTER,
        why="time",
        gross=D("0.05"),
        cost_in=D("0.0008"),
        cost_out=D("0.0008"),
        funding=D("-0.001"),
        risk=D("0.02"),
        marks=(D("0.01"), D("-0.02"), D("0.03")),
    )
    return Trade(**(base | more))


def test_an_open_trade_carries_its_entry_cost_only() -> None:
    held = rec.Held(trade(), D(1) / 7, "t1-4h", rec.MEMBERS[0].legs[0], True)
    end = START_MS + 3 * DAY_MS
    found = rec.values(rec.changes([held], STRESS, end), START_MS, end)
    paid = STRESS * D("0.0008")
    expected = [1 + (m - paid) / 7 for m in held.trade.marks]
    assert [round(v, 20) for _, v in found] == [round(v, 20) for v in expected]
    closed = rec.Held(trade(), D(1) / 7, "t1-4h", rec.MEMBERS[0].legs[0], False)
    later = rec.values(
        rec.changes([closed], STRESS, end + DAY_MS), START_MS, end + DAY_MS
    )
    net = D("0.05") - D("0.001") - STRESS * D("0.0016")
    assert round(later[-1][1], 20) == round(1 + net / 7, 20)


def test_the_stop_at_75_percent_of_the_highest_day() -> None:
    series = [(1, D("1.10")), (2, D("0.90")), (3, D("0.83")), (4, D("0.825"))]
    assert rec.stop_day(series) == 4  # 0.75 x 1.10
    assert rec.stop_day([(1, D("0.76"))]) is None
    assert rec.stop_day([(1, D("0.75"))]) == 1  # the start counts as the highest
    assert rec.largest_fall(series) == D("0.275")


def test_a_running_record_shows_the_label_positions_and_review(rows) -> None:
    body = answer(rows, 20)
    assert body["label"] == "Lead — followed on paper, nothing passed"
    assert body["status"] == "RECORDING"
    # The main result is Lane R's hand view, connected once that is merged.
    assert body["main_result"]["status"] == "NOT_CONNECTED"
    mark = body["main_result"]["trend_and_volume_mark"]
    assert mark["members"] == ["t1-4h", "t3-4h"]  # R2 gets no such mark
    assert [w["key"] for w in body["lines_waiting"]] == ["group-btc-not-falling"]
    assert [line["key"] for line in body["lines"]] == [
        "t5-4h",
        "t1-4h-sells",
        "r2-1h-sells",
        "t3-4h-sells",
    ]
    assert body["computed_through"] == "2027-03-20T00:00:00Z"
    assert body["authority"]["order_path"] is False
    assert body["authority"]["size_advice"] is False
    assert body["review"]["next_review_date"] == "2028-02-28"
    assert body["review"]["judged"] is False
    assert body["days"][0]["date"] == "2027-02-28"
    assert len(body["days"]) == 20
    assert {m["key"] for m in body["members"]} == {b.key for b in rec.MEMBERS}
    assert all(line["for_information_only"] for line in body["lines"])
    shown = [p for m in body["members"] for p in m["present_positions"]]
    assert shown and all(p["entry_at"] >= "2027-02-28T00:15:00Z" for p in shown)
    group = D(body["group"]["result_after_costs_1_5x_pct"])
    mean = sum(D(m["result_after_costs_1_5x_pct"]) for m in body["members"]) / 3
    assert abs(group - mean) <= D("0.01")
    last = D(body["days"][-1]["group_value_1_5x"]) * 100 - 100
    assert abs(last - group) <= D("0.01")
    assert body["faults"]["missing_prices"] == {}
    assert body["days"][0]["source"].startswith("not running")
    ran = answer(rows, 20, runs=[at_day(1, 90)])
    assert ran["days"][0]["source"] == "recorded by the daily run"


def test_the_days_before_the_start_are_never_shown(rows) -> None:
    body = answer(rows, 3)
    text = json.dumps(body)
    for day in range(1, 151):
        assert (START - timedelta(days=day)).date().isoformat() not in text.replace(
            FROZEN.facts["warm_up_from"], ""
        )


def test_waiting_missing_and_not_frozen(rows) -> None:
    assert rec.paper_record(rows, FROZEN, as_of=START)["status"] == (
        "WAITING_FOR_FIRST_DAY"
    )
    short = dict(rows)
    btc = rows["BTCUSDT"]
    cut = START_MS + 5 * DAY_MS + QUARTER  # the 15m candle at D + 15 min is missing
    short["BTCUSDT"] = rec.CoinRows(
        [r for r in btc.quarters if int(r[0]) < cut], btc.hours, btc.funding
    )
    body = answer(short, 10)
    assert body["status"] == "DATA_MISSING"
    assert body["computed_through"] == "2027-03-04T00:00:00Z"
    none = rec.paper_record(None, None, as_of=at_day(3))
    assert (none["status"], none["label"]) == ("NOT_FROZEN", rec.LABEL)


def test_ending_closes_every_open_trade_at_the_next_15m_open(
    rows, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_before = answer(rows, 12)
    assert any(m["present_positions"] for m in open_before["members"])
    monkeypatch.setattr(rec, "DISCONTINUED", (("2027-03-12", "synthetic"),))
    body = answer(rows, 20)
    assert body["status"] == "STOPPED" and body["stop"]["final"] is True
    assert body["computed_through"] == "2027-03-12T00:00:00Z"
    assert all(m["present_positions"] == [] for m in body["members"])
    assert all(m["trades_open"] == 0 for m in body["members"])
    assert body["review"]["next_review_date"] is None
    end = START_MS + 12 * DAY_MS
    run = rec.ended(rec.replay(rows, FROZEN, START_MS + 20 * DAY_MS), end, "x")
    closing = [h for helds in run.trades.values() for h in helds if h.trade.why == "x"]
    assert closing
    for held in closing:
        tape = run.market.tape(held.trade.coin, "15m")
        price = D(tape.open[tape.index(end)])
        entry = D(tape.open[tape.index(held.trade.entry)])
        assert held.trade.out == end
        assert held.trade.gross == held.trade.side * (price / entry - 1)
    assert all(h.trade.entry < end for helds in run.trades.values() for h in helds)


# ---- the daily check and the API --------------------------------------------------------


def documents(raw, symbol: str, fetched: datetime) -> dict[str, dict[str, str]]:
    def klines(rows, step):
        return [[*r[:6], str(int(r[0]) + step - 1)] for r in rows]

    extra = {"premium": "skipped"}  # as a perpetual-only fetch writes it
    if symbol in LISTED_SYMBOLS:  # and the listing facts of a research perpetual
        extra |= {
            "listed_at": "2019-01-01T00:00:00Z",
            "first_candle": "2019-01-01T00:00:00Z",
            "funding_interval_source": "binance-fundingInfo",
        }

    def make(rows, dataset, interval):
        return format_dataset(
            rows,
            symbol=symbol,
            dataset=dataset,
            fetched_at=fetched,
            interval=interval,
            extra=extra,
        )

    one = raw[symbol]
    return {
        "15m": {"klines": make(klines(one["15m"], QUARTER), "klines", "15m")},
        "1h": {
            "klines": make(klines(one["1h"], HOUR_MS), "klines", "1h"),
            "funding": make(one["funding"], "funding", "1h"),
        },
    }


def test_daily_check_stores_the_files_and_the_api_reads_them(
    raw, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    futures_api._CACHE.clear()
    api._CACHE.clear()
    now = at_day(3, 90)
    cut = ms(at_day(3, 60))
    short = {
        coin: {name: [r for r in rows if int(r[0]) < cut] for name, rows in one.items()}
        for coin, one in raw.items()
    }
    calls = []

    def fake_fetch(
        *, symbol, start, now, include_mark, interval, perp_only, no_premium
    ):
        calls.append((symbol, interval, start, include_mark, perp_only, no_premium))
        return documents(short, symbol, now)[interval]

    folder = tmp_path / rec.FOLDER
    folder.mkdir()
    (folder / rec.FREEZE_FILE).write_bytes(freeze_raw())
    result = daily_check.hand_record_check(now, folder, fake_fetch)
    assert result.ready, result.detail
    warm = datetime(2026, 10, 1, tzinfo=UTC)
    assert ("DOGEUSDT", "15m", warm, False, True, True) in calls
    assert (folder / "um-futures" / "ADAUSDT_klines_15m.csv").is_file()
    assert len((folder / rec.RUNS_FILE).read_text().splitlines()) == 1
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    body = api.record_answer(now)
    assert body["label"] == rec.LABEL
    assert body["status"] == "RECORDING"
    assert body["computed_through"] == "2027-03-03T00:00:00Z"
    assert body["days"][-1]["source"] == "recorded by the daily run"
    assert body == result.evidence | {"as_of": body["as_of"]}


def test_the_check_waits_for_the_start(tmp_path: Path) -> None:
    def no_fetch(**_: Any) -> dict[str, str]:
        raise AssertionError("nothing is fetched")

    (tmp_path / rec.FREEZE_FILE).write_bytes(freeze_raw())
    waiting = daily_check.hand_record_check(START, tmp_path, no_fetch)
    assert waiting.ready and "waiting for the start" in waiting.detail


def test_the_route_is_read_only_and_labelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api._CACHE.clear()
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        response = client.get("/api/research/hand-paper-record")
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["label"] == rec.LABEL
        assert response.json()["status"] == "NOT_FROZEN"
        assert client.post("/api/research/hand-paper-record").status_code == 405


def test_the_fall_to_75_percent_ends_the_record_for_good(
    rows, monkeypatch: pytest.MonkeyPatch
) -> None:
    # SYNTHETIC: a level just under the start makes the first falling day the stop.
    monkeypatch.setattr(rec, "STOP_LEVEL", D("0.999999"))
    body = answer(rows, 30)
    assert body["status"] == "STOPPED"
    assert body["stop"]["reason"] == "STOPPED_75_PERCENT"
    stopped_at = body["stop"]["at"]
    assert body["computed_through"] == stopped_at
    assert all(m["present_positions"] == [] for m in body["members"])
    later = answer(rows, 35)
    assert later["stop"] == body["stop"]  # final: later days change nothing
    assert later["group"] == body["group"]


def test_the_freeze_command_waits_for_the_hand_view_then_writes_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from trading_platform_api.research import __main__ as cli
    from trading_platform_api.research import (
        broad_data,
        broad_extra,
        long_run,
        provenance,
    )

    loaded = []
    monkeypatch.setattr(provenance, "code_commit", lambda git: "a" * 40)
    monkeypatch.setattr(long_run, "low_priority", lambda: "")
    monkeypatch.setattr(
        broad_extra, "read_rules", lambda path, sha: (MINIMUMS, "2026-12-27")
    )
    monkeypatch.setattr(
        broad_data, "load", lambda *args: loaded.append(args) or "screen"
    )
    monkeypatch.setattr(
        rec, "frozen_holds", lambda market: HOLDS if market == "screen" else {}
    )
    out = tmp_path / rec.FOLDER

    def run(approval: str = rec.APPROVAL) -> int:
        return cli.main(
            [
                "hand-record-freeze",
                "--approval",
                approval,
                "--files-sha256",
                "f" * 64,
                "--rules-sha256",
                "r" * 64,
                "--texts",
                str(DOCS),
                "--out",
                str(out),
            ]
        )

    assert run(rec.ISSUE + "#issuecomment-1") == 2 and not loaded
    # Until Lane R's hand view is connected nothing is opened or written.
    assert run() == 2 and not loaded and not out.exists()
    assert "HAND_VIEW_NOT_CONNECTED" in capsys.readouterr().err
    # SYNTHETIC: how it runs once connected.
    monkeypatch.setattr(rec, "HAND_VIEW_CONNECTED", True)
    monkeypatch.setattr(
        rec, "member_checks", lambda market: CHECKS if market == "screen" else {}
    )
    assert run() == 0
    said = capsys.readouterr().out
    raw = (out / rec.FREEZE_FILE).read_bytes()
    frozen = rec.read_freeze(raw)
    assert frozen.sha256 in said and frozen.facts["code_commit"] == "a" * 40
    assert frozen.start % DAY_MS == 0
    assert frozen.start - ms(datetime.now(UTC)) <= DAY_MS
    assert frozen.facts["file_check_sha256"] == "f" * 64
    assert run() == 2  # once only
    assert (out / rec.FREEZE_FILE).read_bytes() == raw
