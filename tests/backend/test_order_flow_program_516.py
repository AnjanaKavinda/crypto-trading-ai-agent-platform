"""The live order-flow program as a whole, with the real rule code (#516).

A made-up exchange in made-up time: SYNTHETIC prices, no network, no real market."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from order_flow_exchange import MINUTE, Exchange, QuickLoop, Shape
from trading_platform_api import order_flow_paper_api as api
from trading_platform_api.order_flow_live import rule_code
from trading_platform_api.order_flow_live.__main__ import serve
from trading_platform_api.order_flow_live.clock import ExchangeClock
from trading_platform_api.order_flow_live.desk import IN_TIME
from trading_platform_api.order_flow_live.feed import PublicRequests, RequestFailed
from trading_platform_api.order_flow_live.log import LiveLog
from trading_platform_api.order_flow_live.pages import Levels, page
from trading_platform_api.order_flow_live.program import CoinLoop, read_run
from trading_platform_api.practice_signals.rules import LEVEL_NAMES
from trading_platform_api.research import flow_paper_day, flow_paper_engine
from trading_platform_api.research.daily_check import order_flow_check
from trading_platform_api.research.flow_paper_events import OrderRules

BTC = "BTCUSDT"
START = {
    "mode": "RECORD",
    "from": "2027-02-10",
    "until": "2027-03-10",
    "approval": "synthetic",
    "rules_sha256": rule_code.RULES_SHA256,
    "of3": True,
}


def at(day: str, clock: str = "00:00") -> int:
    moment = datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=UTC)
    return int(moment.timestamp() * 1000)


def failed_break(m: int) -> dict[int, Shape]:
    """OF1, buy: yesterday's low is 89,990. Down through it on heavy selling that does
    not go further, back up, and later all the way to the target."""
    return {
        m: Shape(90_000, 89_960, 89_970),
        m + MINUTE: Shape(89_985, 89_962, 89_980, sold="60"),
        m + 2 * MINUTE: Shape(90_004, 89_979, 90_002),
        m + 60 * MINUTE: Shape(91_600, 90_000, 91_600),
        m + 90 * MINUTE: Shape(93_200, 91_600, 93_200),
    }


def write_start(root: Path, **more: Any) -> None:
    root.mkdir(exist_ok=True)
    (root / "start.json").write_text(json.dumps(START | more))


def play(
    root: Path, exchange: Exchange, until: int, *, enabled: bool = True
) -> list[dict[str, Any]]:
    """The program from the exchange's start until ``until``, then stopped as a
    computer that is switched off. Returns the whole log."""

    async def go() -> None:
        task = asyncio.create_task(
            serve(
                root,
                rule_code.RuleCode(),
                enabled=lambda: enabled,
                make_requests=lambda: PublicRequests(
                    httpx.MockTransport(exchange.answer)
                ),
                connect=exchange.connect,
                now=exchange.computer,
                running=exchange.computer,
            )
        )
        ended, _ = await asyncio.wait({task}, timeout=(until - exchange.start) / 1000)
        assert not ended, task.result()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    with asyncio.Runner(loop_factory=QuickLoop) as runner:
        runner.run(go())
    return log_of(root)


def log_of(root: Path) -> list[dict[str, Any]]:
    paths = sorted((root / "live").glob("*.jsonl"))
    return [json.loads(raw) for path in paths for raw in path.read_text().splitlines()]


def kind(log: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    return [line for line in log if line["kind"] == name]


def quiet(log: list[dict[str, Any]]) -> None:
    for name in ("failed", "request_failed", "state_unreadable", "fill_failed"):
        assert kind(log, name) == [], kind(log, name)[:2]


BREAK = at("2027-02-10", "06:00")
D = BREAK + 3 * MINUTE


def test_nothing_is_asked_before_the_switch_and_the_owners_start(tmp_path) -> None:
    begin = at("2027-02-10", "05:00")

    def wait(root: Path, enabled: bool = True) -> str:
        exchange = Exchange(begin, {})
        assert play(root, exchange, begin + 5 * MINUTE, enabled=enabled) == []
        assert exchange.asked == []
        body = json.loads((root / "live" / "health.json").read_text())
        assert body["state"] == "WAITING"
        return body["waiting_for"]

    assert wait(tmp_path / "a") == "the owner's recorded start"
    write_start(tmp_path / "b")
    assert wait(tmp_path / "b", enabled=False) == "the switch in the settings"
    write_start(tmp_path / "c", rules_sha256="0" * 64)
    assert "rules that were approved" in wait(tmp_path / "c")
    write_start(tmp_path / "d", approval=" ")
    assert wait(tmp_path / "d") == "a start file that reads"
    write_start(tmp_path / "e", **{"from": "2027-02-13"})
    assert wait(tmp_path / "e") == "the start on 2027-02-13"


@pytest.mark.parametrize(
    ("first", "until", "free"),
    [
        ("2026-12-26", "2027-01-04", True),
        ("2026-12-25", "2027-01-04", False),  # lead-in from 23 December
        ("2026-12-28", "2027-01-05", False),
        ("2027-01-12", "2027-01-26", False),  # lead-in from 10 January
        ("2027-01-13", "2027-01-27", True),
    ],
)
def test_days_the_text_never_uses_refuse_a_start(tmp_path, first, until, free) -> None:
    write_start(tmp_path, **{"from": first, "until": until})
    run, reason = read_run(tmp_path, rule_code.RULES_SHA256, at(first))
    assert (run is not None) == free
    assert free or "free to use" in reason


def test_a_signal_from_the_first_break_to_the_target(tmp_path) -> None:
    write_start(tmp_path)
    exchange = Exchange(at("2027-02-10", "05:00"), failed_break(BREAK))
    log = play(tmp_path, exchange, BREAK + 95 * MINUTE)
    quiet(log)
    (signal,) = kind(log, "signal")
    assert signal["id"] == "OF1-BTCUSDT-buy-20270210T0603Z"
    assert signal["d"] == D and signal["flag"] == "yes"
    # The two days before the start were there as candles, not as minutes without trade.
    (heavy,) = signal["parts"]
    assert heavy["known"] == 1440 and Decimal(heavy["limit"]) > 1
    (said,) = kind(log, "published")
    assert said["id"] == signal["id"] and said["fact"]["id"] == signal["id"]
    assert 0 < said["published_at"] - D < 5_000 and not said["not_alerted"]
    entries = {e["delay"]: e for e in kind(log, "entry")}
    assert set(entries) == {2, 30, 60, 120}
    assert all(e["state"] == "entered" for e in entries.values())
    ends = [e for e in kind(log, "exit") if e["limit"] == "plain"]
    assert {(e["delay"], e["stop_kind"], e["reason"]) for e in ends} == {
        (delay, stop, "target") for delay in entries for stop in ("close", "wide")
    }
    # The desk reads the same log: live figures, nothing final before the daily check.
    body = api.answer(tmp_path, None, exchange.start + 155 * MINUTE)
    assert body["status"] == "RUNNING" and body["broken_log_lines"] == 0
    (row,) = body["signals"]
    assert row["group"] == "WITH_ORDER_FLOW" and row["alert"] == IN_TIME
    assert row["in_his_hours"] and row["marks"] == ["provisional"]
    assert len(row["trades"]) == 8 and not row["final"] and row["outcome"] is None
    for trade in row["trades"]:
        assert trade["state"] == "ENDED" and trade["final"] is None
        assert trade["about"]["reason"] == "target"
        assert Decimal(trade["about"]["result_1_5x_usdt"]) > 0
    # What is asked is public market data, nothing else.
    paths = {one.split("?")[0] for one in exchange.asked}
    assert paths == {
        "wss://fstream.binance.com/market/stream",
        "wss://fstream.binance.com/public/stream",
        *(f"/fapi/v1/{name}" for name in ("time", "exchangeInfo", "klines", "depth")),
        *(f"/fapi/v1/funding{name}" for name in ("Rate", "Info")),
    }


def test_lost_messages_are_filled_and_the_alert_stays_provisional(tmp_path) -> None:
    write_start(tmp_path)
    exchange = Exchange(at("2027-02-10", "05:00"), failed_break(BREAK))
    first = exchange.trades(BTC, BREAK - 20 * MINUTE)[0]["a"]
    exchange.lost = {(BTC, first + k) for k in range(2, 9)}
    log = play(tmp_path, exchange, BREAK + 10 * MINUTE)
    quiet(log)
    gaps = [f for f in kind(log, "filled") if f["since"] == BREAK - 20 * MINUTE]
    assert [(f["coin"], f["candles"]) for f in gaps] == [(BTC, 2)]
    (signal,) = kind(log, "signal")
    assert signal["d"] == D and signal["provisional"]


def test_a_broken_connection_in_the_pattern_gives_a_late_alert(tmp_path) -> None:
    """Down over the decisive minute's end. The minutes come from the public candles;
    the signal is found, but it was not alerted in time and says so."""
    write_start(tmp_path)
    exchange = Exchange(at("2027-02-10", "05:00"), failed_break(BREAK))
    exchange.down = [(BREAK + 90_000, BREAK + 7 * MINUTE)]
    log = play(tmp_path, exchange, BREAK + 15 * MINUTE)
    (signal,) = kind(log, "signal")
    (said,) = kind(log, "published")
    assert signal["d"] == D and signal["provisional"]
    assert said["not_alerted"] and said["published_at"] is None
    assert signal["written_at"] > BREAK + 7 * MINUTE


@pytest.mark.parametrize(
    ("asleep_from", "alert"), [(-20_000, "late"), (500, "time not known")]
)
def test_a_computer_that_slept_never_makes_a_late_signal_timely(
    tmp_path, asleep_from, alert
) -> None:
    """The program and its clocks stand still for 45 seconds around D. Asleep before D:
    a message proves the clock wrong, it is asked again, and the signal has its true
    time. Asleep after D: the signal goes out before that proof, so its time goes."""
    write_start(tmp_path)
    exchange = Exchange(at("2027-02-10", "05:00"), failed_break(BREAK))
    exchange.sleeps = (D + asleep_from, 45_000)
    log = play(tmp_path, exchange, D + 5 * MINUTE)
    (said,) = kind(log, "published")
    (wrong,) = kind(log, "clock_wrong")
    withdrawn = said["clock_checked_at"] == wrong["clock_checked_at"]
    assert withdrawn == (alert == "time not known")
    assert withdrawn or said["published_at"] > D + 30_000
    (row,) = api.answer(tmp_path, None, D + 5 * MINUTE)["signals"]
    assert row["alert"] == alert and row["group"] == "COULD_NOT_HAVE_TAKEN"
    assert (row["times"]["published"] is None) == withdrawn
    assert not row["can_be_seen"]
    assert kind(log, "clock")[-1]["difference_ms"] == 45_000


def test_a_buy_and_a_sell_of_one_minute_both_count_in_a_rehearsal(tmp_path) -> None:
    fact = {"kind": "signal", "coin": BTC, "d": D, "flag": "yes", "id": "OF1-x"}
    facts = [fact | {"event": "OF1"}, fact | {"event": "OF1"}]

    class Two:
        fresh = False

        def take(self, event: Any) -> list[dict[str, Any]]:
            return facts

    async def ask() -> int:
        return D + 100

    clock = ExchangeClock(ask, wall=lambda: D + 100, steady=lambda: 0)
    log = LiveLog(tmp_path, clock.now)
    known: set[Any] = set()
    for _ in range(2):  # and once more, as after a crash
        loop = CoinLoop(BTC, Two(), log, clock, None, None, None, 0, known)  # type: ignore[arg-type]
        loop.take(None)
    names = [line["id"] for line in kind(log_of(tmp_path), "signal")]
    assert names == ["OF1-x", "OF1-x-2"]


def test_a_restart_in_the_middle_of_a_pattern(tmp_path) -> None:
    """Off for a moment after the first minute of the break, then on again: the same
    signal once. A later stop with trades open leaves them without a live result."""
    write_start(tmp_path)
    shapes = failed_break(BREAK)
    play(tmp_path, Exchange(at("2027-02-10", "05:00"), shapes), BREAK + MINUTE + 10_000)
    assert kind(log_of(tmp_path), "signal") == []
    log = play(tmp_path, Exchange(BREAK + MINUTE + 20_000, shapes), D + 10 * MINUTE)
    (signal,) = kind(log, "signal")
    assert signal["d"] == D and len(kind(log, "started")) == 2
    assert len(kind(log, "entry")) == 4
    log = play(tmp_path, Exchange(D + 12 * MINUTE, shapes), BREAK + 95 * MINUTE)
    quiet(log)
    assert len(kind(log, "signal")) == len(kind(log, "published")) == 1
    assert len(kind(log, "entry")) == 4
    # Open while the program was off: no live result, the daily check settles it.
    assert kind(log, "exit") == []
    opened = {
        (entry["delay"], stop)
        for entry in kind(log, "entry")
        for stop, one in entry["stops"].items()
        if one["state"] == "open"
    }
    assert len(opened) == 7  # one wide stop has costs above the cap: not taken
    left = {(u["delay"], u["stop_kind"]) for u in kind(log, "unresolved")}
    assert left == opened


def test_facts_that_come_again_after_a_crash_stand_once(tmp_path) -> None:
    """The state on the disk is older than the log: the same facts are found again."""
    write_start(tmp_path)
    shapes = failed_break(BREAK)
    play(tmp_path, Exchange(at("2027-02-10", "05:00"), shapes), BREAK + 2 * MINUTE)
    states = {p: p.read_bytes() for p in (tmp_path / "live").glob("state-*.json")}
    assert len(states) == 2
    play(tmp_path, Exchange(BREAK + 2 * MINUTE + 5_000, shapes), D + 5 * MINUTE)
    before = len(kind(log_of(tmp_path), "entry"))
    for path, body in states.items():
        path.write_bytes(body)
    log = play(tmp_path, Exchange(D + 6 * MINUTE, shapes), D + 12 * MINUTE)
    quiet(log)
    assert len(kind(log, "signal")) == len(kind(log, "published")) == 1
    assert before == len(kind(log, "entry")) == 4


def test_midnight(tmp_path) -> None:
    """The pattern on the new day against the level of the day that has just ended;
    order rules, day file and log file of the new day."""
    write_start(tmp_path)
    broken = at("2027-02-12", "00:20")
    exchange = Exchange(at("2027-02-11", "23:00"), failed_break(broken))
    log = play(tmp_path, exchange, broken + 95 * MINUTE)
    quiet(log)
    (signal,) = kind(log, "signal")
    assert signal["id"] == "OF1-BTCUSDT-buy-20270212T0023Z"
    assert not kind(log, "published")[0]["not_alerted"]
    assert len(kind(log, "order_rules")) == 2
    names = sorted(p.name for p in (tmp_path / "live").glob("*.jsonl"))
    assert names == ["2027-02-11.jsonl", "2027-02-12.jsonl"]
    days = [one["day"] for one in kind(log, "exchange_day_saved")]
    assert days == ["2027-02-08", "2027-02-09", "2027-02-10", "2027-02-11"]
    body = json.loads((tmp_path / "exchange" / "2027-02-11.json").read_text())
    assert body["day"] == "2027-02-11"


def test_the_first_day_of_a_month_gives_no_signal(tmp_path) -> None:
    """The same pattern; the program goes on over the month's start all the same."""
    write_start(tmp_path)
    broken = at("2027-03-01", "00:20")
    exchange = Exchange(at("2027-02-28", "23:30"), failed_break(broken))
    log = play(tmp_path, exchange, broken + 15 * MINUTE)
    quiet(log)
    assert kind(log, "signal") == kind(log, "entry") == []
    assert (tmp_path / "live" / "2027-03-01.jsonl").is_file()
    assert "2027-02-28" in [one["day"] for one in kind(log, "exchange_day_saved")]


def test_a_rehearsal_shows_no_direction_no_price_and_no_result(tmp_path) -> None:
    write_start(tmp_path, mode="REHEARSAL")
    exchange = Exchange(at("2027-02-10", "05:00"), failed_break(BREAK))
    log = play(tmp_path, exchange, BREAK + 95 * MINUTE)
    quiet(log)
    (signal,) = kind(log, "signal")
    assert signal["strategy"] == "OF1"
    raw = json.dumps([*kind(log, "signal"), *kind(log, "published")])
    for word in ("buy", "sell", '"side"', "first_stop", "level", "target"):
        assert word not in raw, word
    assert kind(log, "entry") == kind(log, "exit") == []
    health = json.loads((tmp_path / "live" / "health.json").read_text())
    assert health["open_trades"] == []
    body = api.answer(tmp_path, None, exchange.start + 155 * MINUTE)
    assert body["signals"] == [] and body["counts"] is None
    assert [one["count"] for one in body["rehearsal"]["live_signals"]] == [1]
    assert body["rehearsal"]["published_after_ms"]["within_30_seconds"] == 1


def test_a_run_ends_after_its_last_day(tmp_path) -> None:
    write_start(tmp_path, until="2027-02-11")
    exchange = Exchange(at("2027-02-11", "23:30"), {})
    log = play(tmp_path, exchange, at("2027-02-12", "00:30"))
    quiet(log)
    assert log[-1]["kind"] == "stopped"
    assert log[-1]["written_at"] < at("2027-02-12", "00:25")
    health = json.loads((tmp_path / "live" / "health.json").read_text())
    assert health["state"] == "WAITING"
    assert health["waiting_for"] == "nothing: this run has ended"


# ---- the owner's stop, the lead-in file, the signal's page -------------------------


def test_the_run_takes_from_the_start_file_whether_of3_starts(tmp_path) -> None:
    for of3 in (True, False):
        write_start(tmp_path, of3=of3)
        run, _ = read_run(tmp_path, rule_code.RULES_SHA256, D)
        assert run is not None
        coin = rule_code.OneCoin(BTC, run, None)
        assert coin.engine.settings.with_of3 is coin.engine.rules.with_of3 is of3
    write_start(tmp_path, of3=None)
    assert read_run(tmp_path, rule_code.RULES_SHA256, D)[0] is None


def test_after_the_owners_stop_no_signal(tmp_path) -> None:
    write_start(tmp_path)
    (tmp_path / "stop.json").write_text(json.dumps({"at_ms": D}))
    exchange = Exchange(at("2027-02-10", "05:00"), failed_break(BREAK))
    log = play(tmp_path, exchange, D + 5 * MINUTE)
    quiet(log)
    assert [one["at"] for one in kind(log, "stop_read")] == [D]
    assert kind(log, "signal") == kind(log, "entry") == []
    body = api.answer(tmp_path, None, D + 5 * MINUTE)
    assert body["status"] == "ENDED" and body["stopped_at"] == D


def test_a_stop_during_the_run_leaves_open_trades_to_their_end(tmp_path) -> None:
    """Off a moment, then on with the stop there: 2, 30 and 60 seconds have entered,
    120 has not. The three go on; and the stop holds after one more restart too."""
    write_start(tmp_path)
    exchange = Exchange(at("2027-02-10", "05:00"), failed_break(BREAK))
    stop = D + 90_000

    async def later() -> None:
        while exchange.now() < stop - 5_000:
            await asyncio.sleep(1)
        (tmp_path / "stop.json").write_text(json.dumps({"at_ms": stop}))

    ask, tasks = exchange.connect, []

    def connect(url: str) -> Any:
        if not tasks:
            tasks.append(asyncio.create_task(later()))
        return ask(url)

    exchange.connect = connect  # type: ignore[method-assign]
    log = play(tmp_path, exchange, BREAK + 95 * MINUTE)
    quiet(log)
    entries = {e["delay"]: e["state"] for e in kind(log, "entry")}
    assert {entries[delay] for delay in (2, 30, 60)} == {"entered"}
    assert entries[120] == "after the end"
    ends = {(e["delay"], e["stop_kind"]) for e in kind(log, "exit")}
    assert {delay for delay, _ in ends} == {2, 30, 60}


def test_a_stop_that_does_not_read_decides_nothing(tmp_path) -> None:
    write_start(tmp_path)
    (tmp_path / "stop.json").write_text("{")
    exchange = Exchange(at("2027-02-10", "05:00"), failed_break(BREAK))
    log = play(tmp_path, exchange, D + 5 * MINUTE)
    assert kind(log, "signal") == [] and kind(log, "failed")


def test_the_lead_in_file_for_the_daily_check(tmp_path) -> None:
    write_start(tmp_path)
    log = play(
        tmp_path, Exchange(at("2027-02-10", "05:00"), {}), at("2027-02-10", "05:15")
    )
    assert len(kind(log, "lead_in_saved")) == 1
    body = json.loads((tmp_path / "exchange" / "lead-in-2027-02-10.json").read_text())
    ends = at("2027-02-09")
    for coin in ("BTCUSDT", "ETHUSDT"):
        rows = body["candles_4h"][coin]
        assert [row["start"] for row in rows] == [
            ends - k * 240 * MINUTE for k in range(900, 0, -1)
        ]
        assert {"high", "low", "close"} <= set(rows[0])
    names = [row["day"] for row in body["btc_closes"]]
    assert len(names) == 40 and (names[0], names[-1]) == ("2026-12-31", "2027-02-08")
    # Lane R's own reader takes it, with the order rules of the lead-in day.
    settings = flow_paper_engine.Settings(at("2027-02-10"), at("2027-03-10"))
    given = {
        coin: [(ends, OrderRules("2027-02-09", *map(Decimal, ("0.1", "1", "1", "5"))))]
        for coin in ("BTCUSDT", "ETHUSDT")
    }
    carried = flow_paper_day.fresh(settings, body, SimpleNamespace(rules=given))  # type: ignore[arg-type]
    wanted = carried.engines[BTC].wanted(ends)
    assert not [one for one in wanted["candles_4h"] if one < ends]


def test_the_levels_at_the_signal_come_after_the_alert_and_stay(tmp_path) -> None:
    write_start(tmp_path)
    shapes = failed_break(BREAK)
    shapes[at("2027-02-09", "12:00")] = Shape(90_700, 89_300, 90_000)
    # On the same quarter of an hour as the signal, and after it: not known at it.
    shapes[D + 5 * MINUTE] = Shape(99_000, 80_000, 90_002)
    shapes[BREAK] = Shape(90_000, 89_280, 89_290)
    shapes[BREAK + MINUTE] = Shape(89_300, 89_285, 89_290, sold="60")
    shapes[BREAK + 2 * MINUTE] = Shape(89_330, 89_290, 89_320)
    log = play(tmp_path, Exchange(at("2027-02-10", "05:00"), shapes), D + 20 * MINUTE)
    quiet(log)
    (signal,) = kind(log, "signal")
    (saved,) = kind(log, "page")
    assert saved["id"] == signal["id"] and saved["d"] == signal["d"] == D
    assert saved["written_at"] >= kind(log, "published")[0]["published_at"]
    levels = saved["page"]["levels"]
    assert set(levels["values"]) == set(LEVEL_NAMES) and levels["not_known"] == {}
    assert levels["values"]["prior_day_high"] == "90700"
    assert levels["values"]["prior_day_low"] == "89300"
    assert Decimal(levels["values"]["hours48_low"]) > 89_280  # not the break itself
    assert Decimal(levels["values"]["hours48_high"]) < 99_000
    (row,) = api.answer(tmp_path, None, D + 20 * MINUTE)["signals"]
    assert row["page"] == saved["page"]
    assert set(row["page"]["event_risk"]) == {
        "status",
        "high_impact_ahead",
        "hours",
        "event",
        "reason",
    }


def test_levels_missed_before_a_crash_are_asked_for_later(tmp_path) -> None:
    write_start(tmp_path)
    shapes = failed_break(BREAK)
    play(tmp_path, Exchange(at("2027-02-10", "05:00"), shapes), D + 1_500)
    log = log_of(tmp_path)
    assert len(kind(log, "signal")) == 1 and kind(log, "page") == []
    (row,) = api.answer(tmp_path, None, D + 1_500)["signals"]
    assert row["page"]["levels"]["values"] == {}
    assert set(row["page"]["levels"]["not_known"].values()) == {"CANDLES_MISSING"}
    log = play(tmp_path, Exchange(D + 30 * MINUTE, shapes), D + 32 * MINUTE)
    (saved,) = kind(log, "page")
    assert saved["page"]["levels"]["not_known"] == {}


def test_levels_whose_candles_never_come_are_named_and_not_guessed(tmp_path) -> None:
    class Refused:
        async def get(self, path: str, params: Any) -> Any:
            if params["interval"] == "1m":
                raise RequestFailed("synthetic")
            step = 900_000
            starts = range(params["startTime"], params["endTime"], step)
            return [[s, "10", "12", "9", "11", "5", 0, 0, 0, "2"] for s in starts][
                :1000
            ]

    found, whole = asyncio.run(Levels(Refused()).at(BTC, D))  # type: ignore[arg-type]
    assert not whole
    levels = page(found, D)["levels"]
    assert set(levels["not_known"]) == {
        f"prior_day_{part}" for part in ("high", "low", "poc", "vah", "val")
    }
    assert levels["values"]["hours48_high"] == "12"


@pytest.mark.parametrize("since_call", [1, 2])
def test_a_missing_lead_in_candle_is_named(tmp_path, since_call) -> None:
    """Asked for by the program itself first: then it waits and decides nothing. Not
    there for the daily check's file only: the program and its day files go on."""
    write_start(tmp_path)
    exchange = Exchange(at("2027-02-10", "05:00"), failed_break(BREAK))
    lost, calls = at("2026-12-01", "08:00"), []

    def body(path: str, asked: Any) -> Any:
        rows = Exchange._body(exchange, path, asked)
        if path.endswith("klines") and (asked["symbol"], asked["interval"]) == (
            BTC,
            "4h",
        ):
            if any(row[0] == lost for row in rows):
                calls.append(path)
                if len(calls) >= since_call:
                    return [row for row in rows if row[0] != lost]
        return rows

    exchange._body = body  # type: ignore[method-assign]
    log = play(tmp_path, exchange, D + 5 * MINUTE)
    said = "the 4h candle of BTCUSDT at 2026-12-01 08:00 UTC is missing"
    health = json.loads((tmp_path / "live" / "health.json").read_text())
    now = datetime.fromtimestamp(D / 1000 + 300, UTC)
    assert f"still missing: {said}" in order_flow_check(now, tmp_path).detail
    if since_call == 1:
        assert [one["reason"] for one in kind(log, "request_failed")] == [said]
        assert (health["state"], health["waiting_for"]) == ("WAITING", said)
        assert kind(log, "signal") == [] and not (tmp_path / "exchange").exists()
        return
    assert {one["reason"] for one in kind(log, "lead_in_failed")} == {said}
    assert (health["state"], health["lead_in_problem"]) == ("RUNNING", said)
    assert len(kind(log, "signal")) == 1
    names = {path.name for path in (tmp_path / "exchange").iterdir()}
    assert names == {"2027-02-08.json", "2027-02-09.json"}


@pytest.mark.parametrize("part", ["levels", "event risk"])
def test_an_error_in_the_page_never_stops_the_alerts(
    tmp_path, monkeypatch, part
) -> None:
    def broken(*args: Any) -> Any:
        raise KeyError("synthetic")

    if part == "levels":
        monkeypatch.setattr(Levels, "at", broken)
    else:
        monkeypatch.setattr("trading_platform_api.order_flow_live.pages.risk", broken)
    write_start(tmp_path)
    exchange = Exchange(at("2027-02-10", "05:00"), failed_break(BREAK))
    log = play(tmp_path, exchange, BREAK + 95 * MINUTE)
    quiet(log)
    assert len(kind(log, "started")) == len(kind(log, "signal")) == 1
    assert kind(log, "published")[0]["published_at"] and len(kind(log, "entry")) == 4
    assert kind(log, "exit") and kind(log, "page") == []
    failed = kind(log, "page_failed")
    assert {one["reason"] for one in failed} == {"KeyError"}
    assert 2 < len(failed) < 10  # further and further apart
