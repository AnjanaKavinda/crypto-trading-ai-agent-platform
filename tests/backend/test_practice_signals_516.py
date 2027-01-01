"""Practice signals v1: rules, tracking, storage, API and no change elsewhere (#516).

Every candle, price, signal, decision and outcome here is SYNTHETIC and no
network call is made: nothing is market data or a real result.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import text as sql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_lineage_postgresql import database_url as database_url
from test_signal_engine import FakeSpot
from test_signal_record import signal
from test_signals_api import ORIGIN, FakeSignalStore, fixtures
from test_spot_research_api import client_for
from trading_platform_api import practice_signals_api as api
from trading_platform_api.docker_local import (
    ORIGINLESS_GET_PATHS,
    ORIGINLESS_GET_PATTERNS,
)
from trading_platform_api.practice_signals import document, engine, rules, store
from trading_platform_api.practice_signals.rules import Bar, Event, Plan, Track
from trading_platform_api.practice_signals.track_record import row, track_record
from trading_platform_api.recorder.symbols import ROW_FRACTION
from trading_platform_api.research.event_calendar import load_calendar

D = Decimal
REPO = Path(__file__).resolve().parents[2]
URL = api.PREFIX
NOON = datetime(2026, 12, 16, 12, tzinfo=UTC)  # a Wednesday
H = timedelta(hours=1)
M = timedelta(minutes=1)


def bar(
    o: Any,
    h: Any,
    low: Any,
    c: Any,
    volume: Any = 100,
    share: Any = 0,
    at: datetime = NOON,
) -> Bar:
    """``share``: the delta share (-1 all selling, +1 all buying)."""
    size = D(str(volume))
    buys = size * (1 + D(str(share))) / 2
    return Bar(at, *(D(str(x)) for x in (o, h, low, c)), size, buys)


def series(*last: Bar, step: timedelta = H, end: datetime = NOON) -> list[Bar]:
    """Flat history (range 2, so ATR 2; volume 100) and then ``last``."""
    bars = [bar(105, 106, 104, 105) for _ in range(200 - len(last))] + list(last)
    return [
        replace(b, open_time=end - (len(bars) - i) * step) for i, b in enumerate(bars)
    ]


LEVELS = {
    "prior_day_high": D(120),
    "prior_day_low": D(100),
    "prior_day_poc": D(90),
    "prior_day_vah": D(115),
    "prior_day_val": D(80),
    "hours48_high": D(121),
    "hours48_low": D(99),
    "prior_week_high": D(130),
    "prior_week_low": D(70),
    "prior_week_poc": D(60),
    "prior_week_vah": D(125),
    "prior_week_val": D(65),
}
A_BAR = bar(104, 104, 100, 101, 150, "-0.2")  # touches 100: the limits exactly
B_BAR = bar(101, 103, 100, "102.5", 100, "0.01")


# ---- the written rules ------------------------------------------------------------


def test_the_rules_document_and_the_code_hold_the_same_numbers() -> None:
    text = (REPO / "docs/research/practice-signals-v1.md").read_text("utf-8")
    table = text.split("## 14.")[1]
    written = dict(re.findall(r"^\| ([a-z0-9_]+) \| (.+?) \|$", table, re.M))
    assert written == rules.RULES
    assert D(rules.RULES["row_fraction"]) == ROW_FRACTION
    assert rules.TIMEFRAMES == ("15m", "1h", "4h") and len(rules.COINS) == 10


# ---- levels --------------------------------------------------------------------------


def test_volume_profile_on_a_hand_built_day() -> None:
    # Last close 100 -> rows of 0.02. Volumes by row: 100.00: 10, 100.02: 50,
    # 100.04: 30, 100.06: 10. POC is the 100.02 row; 70 of 100 needs one more.
    bars = [
        bar("100.00", "100.01", "100.00", "100.00", 10),
        bar("100.02", "100.03", "100.02", "100.02", 50),
        bar("100.04", "100.05", "100.04", "100.04", 30),
        bar("100.06", "100.07", "100.06", "100", 10),
    ]
    profile = rules.volume_profile(bars)
    assert profile.poc == D("100.03")
    assert (profile.val, profile.vah) == (D("100.02"), D("100.06"))
    assert (profile.low, profile.high) == (D("100.00"), D("100.07"))


def test_a_candle_spreads_its_volume_over_the_rows_it_touches() -> None:
    wide = bar("100.00", "100.03", "100.00", "100.00", 40)  # two rows, 20 each
    thin = bar("100.02", "100.02", "100.02", "100.02", 1)
    assert rules.volume_profile([wide, thin]).poc == D("100.03")
    # A tie takes the lower row.
    assert rules.volume_profile([wide]).poc == D("100.01")


def test_prior_day_and_week_are_utc() -> None:
    monday = datetime(2026, 12, 14, 0, 15, tzinfo=UTC)
    assert rules.prior_day(monday) == datetime(2026, 12, 13, tzinfo=UTC)
    assert rules.prior_week(monday) == datetime(2026, 12, 7, tzinfo=UTC)
    sunday = datetime(2026, 12, 13, 23, 59, tzinfo=UTC)
    assert rules.prior_week(sunday) == datetime(2026, 11, 30, tzinfo=UTC)


# ---- setups at their edges --------------------------------------------------------------


def find(setup: str, *last: Bar, levels: dict[str, Decimal] = LEVELS) -> Any:
    return rules.find(setup, series(*last), levels)


def test_s1_fits_exactly_at_its_limits() -> None:
    found = find("S1", A_BAR, B_BAR)
    assert found is not None and found.level_name == "prior_day_low"
    assert (found.atr, found.base_volume) == (2, 100)
    assert (found.high, found.low) == (104, 100)


@pytest.mark.parametrize(
    "a, b",
    [
        (bar(104, 104, 100, 101, 149, "-0.2"), B_BAR),  # too little volume
        (bar(104, 104, 100, 101, 150, "-0.199"), B_BAR),  # not one-sided enough
        (bar(104, 104, "100.21", 101, 150, "-0.2"), B_BAR),  # never at the level
        (bar(104, 104, "98.9", 101, 150, "-0.2"), B_BAR),  # 0.55 ATR through it
        (A_BAR, bar(101, 103, "99.9", "102.5", 100, "0.01")),  # went lower
        (A_BAR, bar(101, 103, 100, 102, 100, "0.01")),  # not above the middle
        (A_BAR, bar(101, 103, 100, "102.5", 100, 0)),  # buyers did not take over
    ],
)
def test_s1_does_not_fit_just_outside_a_limit(a: Bar, b: Bar) -> None:
    assert find("S1", a, b) is None


def test_s1_needs_price_to_arrive_from_above() -> None:
    bars = series(A_BAR, B_BAR)
    bars[-3] = replace(bars[-3], close=D(100), low=D(100))
    assert rules.find("S1", bars, LEVELS) is None


def test_s2_sweeps_and_reclaims() -> None:
    found = find("S2", bar(105, 105, 98, "100.5"))  # exactly 1 ATR below 100
    assert found is not None
    assert found.level_name == "hours48_low"  # 99 is closer to the low than 100
    assert find("S2", bar(105, 105, 100, "100.5")) is None  # touched, not swept
    assert find("S2", bar(105, 105, "96.9", "100.5")) is None  # too deep for both
    assert find("S2", bar(105, 105, 98, 99)) is None  # closed on 99, under 100
    only_day = {**LEVELS, "hours48_low": D(50)}
    assert find("S2", bar(105, 105, 98, 100), levels=only_day) is None
    assert find("S2", bar(105, 105, 98, "100.01"), levels=only_day) is not None


def test_s3_absorbs_in_a_small_candle() -> None:
    good = bar("101.5", "101.5", 100, 100, 200, "-0.1")  # range 1.5 = 0.75 ATR
    assert find("S3", good) is not None
    for bad in (
        bar("101.6", "101.6", 100, 100, 200, "-0.1"),  # range over the limit
        bar("101.5", "101.5", 100, 100, 199, "-0.1"),
        bar("101.5", "101.5", 100, 100, 200, "-0.099"),
        bar("101.4", "101.4", "99.9", "99.95", 200, "-0.1"),  # lost the level
    ):
        assert find("S3", bad) is None, bad


def mirror_price(b: Bar) -> Bar:
    """The same story upside down around 200, in real prices."""
    return Bar(
        b.open_time,
        200 - b.open,
        200 - b.low,
        200 - b.high,
        200 - b.close,
        b.volume,
        b.volume - b.taker_buy,
    )


def test_a_short_is_the_exact_mirror_of_a_long() -> None:
    bars = [mirror_price(b) for b in series(A_BAR, B_BAR)]
    real = {
        rules.real_name(name, "SHORT"): 200 - price for name, price in LEVELS.items()
    }
    view = rules.mirror_levels(real)
    flipped = [b.mirrored() for b in bars]
    found = rules.find("S1", flipped, view)
    assert found is not None
    assert rules.real_name(found.level_name, "SHORT") == "prior_day_high"
    assert rules.find("S1", bars, real) is None  # and it is no long
    up = rules.make_plan("BTCUSDT", "LONG", find("S1", A_BAR, B_BAR), LEVELS, D("0.1"))
    down = rules.make_plan("BTCUSDT", "SHORT", found, view, D("0.1"))
    assert isinstance(up, Plan) and isinstance(down, Plan)
    assert (down.entry, down.stop, down.target, down.cancel_price) == (
        200 - up.entry,
        200 - up.stop,
        200 - up.target,
        200 - up.cancel_price,
    )
    assert down.reward_to_risk == up.reward_to_risk


def test_too_little_or_broken_history_is_refused() -> None:
    with pytest.raises(rules.PracticeDataError):
        rules.find("S2", series(A_BAR)[-21:], LEVELS)
    bars = series(A_BAR)
    with pytest.raises(rules.PracticeDataError, match="gap"):
        rules.check_bars(bars[:5] + bars[6:], "1h")
    with pytest.raises(rules.PracticeDataError, match="not possible"):
        rules.check_bars([bar(100, 99, 98, 99)], "1h")


# ---- plan and cost rule -------------------------------------------------------------------


def found_with(low: Any, high: Any = 100, atr: Any = 0) -> Any:
    base = find("S1", A_BAR, B_BAR)
    return replace(base, high=D(str(high)), low=D(str(low)), atr=D(str(atr)))


def plan_for(coin: str, low: Any, **levels: Any) -> Any:
    named = {name: D(1) for name in LEVELS} | {
        name: D(str(price)) for name, price in levels.items()
    }
    return rules.make_plan(coin, "LONG", found_with(low), named, D("0.01"))


@pytest.mark.parametrize(
    "coin, low, allowed",
    [
        ("BTCUSDT", "98.40", True),  # 0.16% on a 1.6% stop: exactly 10%
        ("BTCUSDT", "98.41", False),
        ("SOLUSDT", "98.00", True),  # 0.20% on a 2.0% stop
        ("SOLUSDT", "98.01", False),
        ("XAUUSDT", "98.40", False),
    ],
)
def test_the_cost_rule_at_its_limit(coin: str, low: str, allowed: bool) -> None:
    plan = plan_for(coin, low, prior_day_high=105)
    if allowed:
        assert isinstance(plan, Plan) and plan.cost_share == D("0.1")
    else:
        assert plan == "COST_OVER_LIMIT"


def test_the_target_is_the_next_level_worth_the_risk() -> None:
    plan = plan_for(
        "BTCUSDT", 98, prior_day_poc=101, prior_day_vah=103, prior_day_high=106
    )
    assert plan.target == 103 and plan.reward_to_risk == D("1.5")
    assert plan.in_the_way == (("prior_day_poc", D(101)),)
    assert plan_for("BTCUSDT", 98, prior_day_vah="102.99") == "NO_TARGET_LEVEL"
    assert plan_for("BTCUSDT", 98, prior_day_vah=110).target == 110  # 5R
    assert plan_for("BTCUSDT", 98, prior_day_vah="110.01") == "NO_TARGET_LEVEL"


def test_stop_and_cancel_price_use_the_buffer_and_the_tick() -> None:
    found = found_with("97.55", atr=2)  # level 100
    near = {**LEVELS, "prior_day_vah": D(105)}
    plan = rules.make_plan("BTCUSDT", "LONG", found, near, D("0.1"))
    assert isinstance(plan, Plan)
    assert plan.stop == D("97.3")  # 97.35 to the tick, away from entry
    assert plan.cancel_price == D("99.8")


def test_card_numbers_come_from_the_study_costs() -> None:
    """A 1.6% stop costs 10% of the risk here, not the design example's 4.4%."""
    levels = {"prior_day_high": 105}
    for coin, low, trip in (("BTCUSDT", "98.40", "0.16"), ("XRPUSDT", "98", "0.2")):
        plan = plan_for(coin, low, **levels)
        parts = dict.fromkeys(rules.MAX_POINTS, {"points": 0, "max": 1, "reason": "x"})
        item = document.build(
            coin=coin,
            timeframe="1h",
            closed_at=NOON,
            created_at=NOON,
            found=found_with(low),
            plan=plan,
            parts=parts,
            bars=[A_BAR, B_BAR],
            levels=LEVELS,
            trends={},
            tick=D("0.01"),
            sources={},
        )
        assert item["costs"]["round_trip_percent"] == trip
        assert item["costs"]["share_of_risk_percent"] == "10"


# ---- strength ----------------------------------------------------------------------------


def test_the_level_part() -> None:
    found = find("S1", A_BAR, B_BAR)
    assert rules.level_part(found, "LONG", LEVELS)["points"] == 1
    for price, points in (("100.5", 2), ("100.51", 1), ("100", 1)):  # 0.25 ATR
        near = {**LEVELS, "prior_week_val": D(price)}
        assert rules.level_part(found, "LONG", near)["points"] == points, price


@pytest.mark.parametrize(
    "setup, last, points",
    [
        ("S1", (A_BAR, B_BAR), 0),
        ("S1", (bar(104, 104, 100, 101, 200, "-0.3"), B_BAR), 1),
        ("S1", (A_BAR, bar(101, 103, 100, "102.5", 100, "0.1")), 1),
        ("S2", (bar(105, 105, 98, "100.5", 150, "0.05"),), 2),
        ("S2", (bar(105, 105, 98, "100.5", 149, "0.049"),), 0),
        ("S3", (bar("101.5", "101.5", 100, 100, 300, "-0.2"),), 2),
        ("S3", (bar("101.5", "101.5", 100, 100, 299, "-0.199"),), 0),
    ],
)
def test_the_order_flow_part(setup: str, last: tuple[Bar, ...], points: int) -> None:
    assert rules.flow_part(find(setup, *last))["points"] == points


def test_the_trend_part() -> None:
    assert rules.trend_part("LONG", "UP", "UP")["points"] == 1
    assert rules.trend_part("LONG", "UP", "FLAT")["points"] == 1
    assert rules.trend_part("LONG", "UP", "DOWN")["points"] == 0
    assert rules.trend_part("LONG", "FLAT", "UP")["points"] == 0
    assert rules.trend_part("SHORT", "DOWN", "FLAT")["points"] == 1
    against = rules.trend_part("LONG", "DOWN", "DOWN")
    assert against["points"] == 0 and "trading against it" in against["reason"]
    assert rules.trend_part("LONG", "UP", "UNKNOWN")["points"] == 0
    rising = [bar(i, i, i, i) for i in range(1, 80)]
    assert rules.trend(rising) == "UP" and rules.trend(rising[::-1]) == "DOWN"
    assert rules.trend(rising[:49]) == "UNKNOWN"
    assert rules.trend([bar(5, 5, 5, 5)] * 60) == "FLAT"


@pytest.mark.parametrize(
    "coin, low, points",
    [
        ("BTCUSDT", "96.80", 1),  # 0.16% on a 3.2% stop: exactly 5% of the risk
        ("BTCUSDT", "96.81", 0),
        ("BTCUSDT", "98.40", 0),  # exactly 10%: still a signal, no point
        ("SOLUSDT", "96.00", 1),  # 0.20% on a 4.0% stop
        ("SOLUSDT", "96.01", 0),
    ],
)
def test_the_costs_part_is_graded(coin: str, low: str, points: int) -> None:
    plan = plan_for(coin, low, prior_day_high=100 + 2 * (100 - D(low)))
    assert isinstance(plan, Plan)
    assert rules.cost_part(plan)["points"] == points


def test_the_event_part() -> None:
    calendar = load_calendar()
    release = datetime(2027, 1, 13, 13, 30, tzinfo=UTC)  # CPI in the calendar
    part = rules.event_part(calendar, release - timedelta(hours=11, minutes=59))
    assert part["points"] == 0 and "CPI" in part["reason"].upper()
    assert rules.event_part(calendar, release - 12 * H)["points"] == 1
    late = calendar.coverage_end - 11 * H
    assert rules.event_part(calendar, late)["points"] == 0
    assert rules.event_part(None, NOON)["points"] == 0


def test_points_become_stars() -> None:
    assert [rules.stars(p) for p in range(1, 8)] == [1, 1, 1, 2, 3, 4, 5]
    parts = {
        name: {"points": most, "max": most, "reason": "x"}
        for name, most in rules.MAX_POINTS.items()
    }
    assert rules.strength(parts)["stars"] == 5
    parts["trend"] = {"points": 0, "max": 1, "reason": "against"}
    strength = rules.strength(parts)  # the design's card: 6 of 7 points
    assert (strength["stars"], strength["points"], strength["max_points"]) == (4, 6, 7)


# ---- tracking ------------------------------------------------------------------------------

LONG = Track("LONG", "1h", NOON, NOON, D(100), D(98), D(104), D(99), D("0.0016"))


def minutes(*rows: Sequence[Any], start: datetime = NOON) -> list[Bar]:
    """(open, high, low, close) a minute; None is a minute never published."""
    return [bar(*r, at=start + i * M) for i, r in enumerate(rows) if r is not None]


def flat(count: int, price: Any = "99.5") -> list[Sequence[Any]]:
    return [(price, price, price, price)] * count


def run(*rows: Sequence[Any], plan: Track = LONG) -> list[Event]:
    return rules.track(plan, minutes(*rows))


ENTER = ("99.5", "100", "99.5", "99.9")


def test_an_active_signal_changes_nothing_until_price_reaches_entry() -> None:
    assert run(*flat(30)) == []
    (event,) = run(*flat(3), ENTER)
    assert (event.state, event.at, event.price) == ("TRIGGERED", NOON + 3 * M, 100)


def test_target_and_stop_in_r_after_costs() -> None:
    target = run(ENTER, ("103", "104", "103", "104"))[-1]
    assert (target.state, target.reason, target.gross_r) == ("CLOSED", "TARGET", 2)
    # Half of 0.16% on 100 and on 104 is 0.1632, on a risk of 2.
    assert target.net_r == D(2) - D("0.0816")
    stop = run(ENTER, ("99", "99", "98", "98.5"))[-1]
    assert (stop.reason, stop.gross_r) == ("STOP", -1)
    assert stop.net_r == D(-1) - D("0.0792")


def test_the_worse_case_is_assumed() -> None:
    both = run(ENTER, ("100", "104", "98", "100"))[-1]
    assert both.reason == "STOP"
    same_minute = run(("99.5", "104", "98", "100"))
    assert [e.state for e in same_minute] == ["TRIGGERED", "CLOSED"]
    assert same_minute[-1].reason == "STOP"
    entry_minute = run(("99.5", "104", "99.5", "103"))
    assert [e.state for e in entry_minute] == ["TRIGGERED"]  # no target yet
    gap = run(ENTER, ("97", "97", "96", "96"))[-1]
    assert gap.price == 97 and gap.gross_r == D("-1.5")
    late_fill = run(("101", "101.5", "101", "101"))[0]
    assert late_fill.price == 101


def test_every_way_a_signal_is_cancelled() -> None:
    hour = flat(59)
    (through,) = run(*hour, ("98.9", "98.9", "98.9", "98.9"))
    assert (through.state, through.reason) == ("CANCELLED", "CLOSED_THROUGH_LEVEL")
    assert through.at == NOON + H
    assert run(*hour, ("99", "99", "99", "99")) == []  # at the line, not through
    assert run(*hour[:-1], ("98.9", "98.9", "98.9", "98.9")) == []  # not at a close
    (unpublished,) = run(*hour[:-1], ("98.9",) * 4, None, ("99.5",) * 4)
    assert unpublished.reason == "CLOSED_THROUGH_LEVEL"
    (expired,) = run(*flat(241))
    assert (expired.reason, expired.at) == ("NOT_ENTERED_IN_TIME", NOON + 4 * H)
    assert run(*flat(240)) == []
    (stopped,) = run(("99.5", "99.5", "98", "99"))
    assert stopped.reason == "STOP_TOUCHED_FIRST"
    (beyond,) = run(("104", "105", "104", "105"))
    assert beyond.reason == "OPENED_BEYOND_TARGET"


def test_time_exit_and_missing_minutes() -> None:
    held = flat(24 * 60 - 1, "101")
    assert [e.state for e in run(ENTER, *held)] == ["TRIGGERED"]
    last = run(ENTER, *held, ("101", "104", "98", "101"))[-1]
    assert (last.reason, last.at, last.price) == ("TIME_EXIT", NOON + 24 * H, 101)
    skipped = run(ENTER, None, None, ("99", "99", "98", "98"))[-1]
    assert skipped.missing_minutes == 2


def test_a_short_is_tracked_as_the_mirror() -> None:
    short = Track("SHORT", "1h", NOON, NOON, D(100), D(102), D(96), D(101), D("0.0016"))
    won = run(("100.5", "100.5", "100", "100"), ("97", "97", "96", "96"), plan=short)
    assert (won[-1].reason, won[-1].price, won[-1].gross_r) == ("TARGET", 96, 2)
    assert won[-1].net_r == D(2) - D("0.0784")
    lost = run(
        ("100.5", "100.5", "100", "100"), ("101", "102", "101", "102"), plan=short
    )
    assert lost[-1].reason == "STOP" and lost[-1].gross_r == -1
    (cancelled,) = run(*flat(59, "100.5"), ("101.1",) * 4, plan=short)
    assert cancelled.reason == "CLOSED_THROUGH_LEVEL"


def test_minutes_before_tracking_starts_do_not_count() -> None:
    later = replace(LONG, track_from=NOON + M)
    assert rules.track(later, minutes(ENTER, *flat(5))) == []


# ---- a stored document ------------------------------------------------------------------------


def made(
    n: int = 0, *, stars: int | None = None, setup: str = "S1", **change: Any
) -> dict[str, Any]:
    """A SYNTHETIC BTC 1h long: entry 100, stop 98, target 104, from a real build."""
    closed = NOON + n * H
    found = replace(
        find("S1", A_BAR, B_BAR), setup=setup, flow=((True, "a"), (True, "b"))
    )
    plan = Plan(
        "LONG",
        D(100),
        D(98),
        D(104),
        "prior_day_vah",
        (),
        D(99),
        D(2),
        D("0.02"),
        D("0.0016"),
        D("0.08"),
    )
    parts = {
        "level": rules.level_part(found, "LONG", LEVELS),
        "order_flow": rules.flow_part(found),
        "trend": rules.trend_part("LONG", "DOWN", "UP"),
        "costs": rules.cost_part(plan),
        "event_risk": rules.event_part(load_calendar(), closed),
    }
    result = document.build(
        coin=change.get("coin", "BTCUSDT"),
        timeframe=change.get("timeframe", "1h"),
        closed_at=closed,
        created_at=closed + timedelta(seconds=40),
        found=found,
        plan=plan,
        parts=parts,
        bars=[A_BAR, B_BAR],
        levels=LEVELS,
        trends={"4h": "DOWN", "1d": "UP"},
        tick=D("0.1"),
        sources={"history_sha256": "0" * 64},
    )
    if stars is not None:
        result["strength"]["stars"] = stars
    return result


def test_the_document_says_everything_in_plain_words() -> None:
    item = made()
    assert item["label"] == "Practice — not validated"
    assert item["track_from"] == "2026-12-16T12:01:00Z"
    assert item["expires_at"] == "2026-12-16T16:00:00Z"
    words = item["words"]
    assert "yesterday's low" in words["what_is_happening"]
    assert "Sellers pushed hard" in words["what_is_happening"]
    assert "4 hours pass without entry" in words["cancelled_if"]
    assert "1h candle closes below 99" in words["cancelled_if"]
    assert "1 day" in words["time_exit"]
    assert any("trading against it" in reason for reason in words["not_full_marks"])
    assert item["inputs"]["levels"]["prior_day_low"] == "100"
    assert item["inputs"]["candles"][0]["delta_share"] == "-0.2"
    track = document.track_plan(item)
    assert (track.entry, track.stop, track.round_trip) == (100, 98, D("0.0016"))
    assert json.loads(json.dumps(item)) == item  # plain JSON, exact text numbers


def test_sizing_includes_costs() -> None:
    sizing = document.sizing(made(), D(1000), D(1))
    # 10 / (2% + 0.16%) = 462.96; stopped: exactly the 10 at risk.
    assert sizing["position_size_usdt"] == "462.96"
    assert sizing["loss_if_stopped"] == "-10"
    assert sizing["win_if_target"] == "17.78"


# ---- the engine on synthetic public data -----------------------------------------------------------


class FakeSource:
    """SYNTHETIC candles for one coin; records what was asked."""

    def __init__(self, bars: dict[str, list[Bar]]) -> None:
        self.data = bars
        self.asked: list[tuple[str, str]] = []
        self.fail: Exception | None = None

    async def bars(
        self, coin: str, timeframe: str, start: datetime, end: datetime
    ) -> list[Bar]:
        self.asked.append((coin, timeframe))
        if self.fail:
            raise self.fail
        return [b for b in self.data[timeframe] if start <= b.open_time < end]

    async def tick(self, coin: str) -> Decimal:
        return D("0.01")


def steady(
    timeframe: str, start: datetime, end: datetime, low: Any = 100, high: Any = 110
) -> list[Bar]:
    """Every candle the same wide range, so each level is easy to know."""
    step = rules.STEP[timeframe]
    count = (end - start) // step
    return [bar(105, high, low, 105, 10, at=start + i * step) for i in range(count)]


def market() -> dict[str, list[Bar]]:
    """A 1h sweep of yesterday's low (100) that closes back above it at noon."""
    day = NOON.replace(hour=0)
    sweep = bar(101, 101, "98", "100.5", 200, "0.2")
    hourly = [bar(105, 106, 104, 105) for _ in range(199)] + [sweep]
    hourly = [replace(b, open_time=NOON - (200 - i) * H) for i, b in enumerate(hourly)]
    quarter = steady("15m", rules.prior_week(NOON), day, 100, 112)
    quarter += steady("15m", day, NOON, 99, 112)
    return {
        "1h": hourly,
        "15m": quarter,
        "1m": steady("1m", day - timedelta(days=1), day, 100, 111),
        "4h": steady("4h", NOON - 100 * 4 * H, NOON),
        "1d": steady("1d", day - timedelta(days=100), day),
    }


class FakeStore:
    """In-memory stand-in with the store's rules."""

    def __init__(self) -> None:
        self.items: dict[str, store.Stored] = {}

    async def add_signal(self, item: dict[str, Any]) -> str:
        names = ("coin", "timeframe", "side")  # across rules versions
        same = [
            s
            for s in self.items.values()
            if s.ended is None and all(s.document[n] == item[n] for n in names)
        ]
        if item["signal_id"] in self.items:
            return store.ALREADY_STORED
        if same:
            return store.ALREADY_OPEN
        self.items[item["signal_id"]] = store.Stored(item)
        return store.STORED

    async def add_events(
        self, signal_id: str, found: Sequence[Event], now: datetime
    ) -> int:
        item, count = self.items[signal_id], 0
        for event in found:
            if item.ended or event.state in {e["state"] for e in item.events}:
                continue
            item.events.append(
                {
                    "state": event.state,
                    "occurred_at": event.at,
                    "recorded_at": now,
                    **store.event_detail(event),
                }
            )
            count += 1
        return count

    async def add_decision(
        self, signal_id: str, choice: str, reason: str, now: datetime
    ) -> dict[str, Any]:
        item = self.items[signal_id]
        if item.ended:
            raise store.OutcomeKnown(signal_id)
        entry = {
            "decision_id": f"d{len(item.decisions)}",
            "choice": choice,
            "reason": reason,
            "state": item.status,
            "decided_at": now,
        }
        item.decisions.append(entry)
        return entry

    async def get(self, signal_id: str) -> store.Stored | None:
        return self.items.get(signal_id)

    async def unfinished(self) -> list[store.Stored]:
        return [item for item in self.items.values() if item.ended is None]

    async def newest(self, limit: int | None, **wanted: Any) -> list[store.Stored]:
        least = wanted.pop("min_stars", None) or 0
        return [
            item
            for item in self.items.values()
            if item.document["strength"]["stars"] >= least
            and all(item.document[k] == v for k, v in wanted.items() if v is not None)
        ][:limit]


def practice(
    source: Any,
    now: datetime,
    kept: Any = None,
    coins: Sequence[str] = ("BTCUSDT",),
    rules_version: str = engine.CURRENT,
) -> tuple[engine.PracticeEngine, list[datetime]]:
    clock = [now]

    async def sleep(seconds: float) -> None:
        clock[0] += timedelta(seconds=seconds)

    made_engine = engine.PracticeEngine(
        kept or FakeStore(),
        source,
        clock=lambda: clock[0],
        sleep=sleep,
        coins=coins,
        rules_version=rules_version,
    )
    return made_engine, clock


def test_the_engine_records_a_signal_with_its_inputs() -> None:
    kept = FakeStore()
    worker, _ = practice(FakeSource(market()), NOON + timedelta(seconds=25), kept)
    assert asyncio.run(worker.evaluate("BTCUSDT", "1h", NOON)) == {"STORED": 1}
    (item,) = kept.items.values()
    plan = item.document["plan"]
    assert (item.document["setup"], item.document["side"]) == ("S2", "LONG")
    assert item.document["level"] == {"name": "hours48_low", "price": "99"}
    assert (plan["entry"], plan["stop"]) == ("101", "97.8")
    assert item.document["strength"]["parts"]["order_flow"]["points"] == 2
    assert len(item.document["inputs"]["prior_day_sha256"]) == 64
    # Evaluated again: the same signal is not stored twice.
    assert asyncio.run(worker.evaluate("BTCUSDT", "1h", NOON)) == {"ALREADY_STORED": 1}


def test_a_second_setup_on_the_same_event_is_not_a_second_signal() -> None:
    kept = FakeStore()
    earlier = made(-1, setup="S3")  # still open: same coin, timeframe, direction
    asyncio.run(kept.add_signal(earlier))
    worker, _ = practice(FakeSource(market()), NOON + timedelta(seconds=25), kept)
    assert asyncio.run(worker.evaluate("BTCUSDT", "1h", NOON)) == {"ALREADY_OPEN": 1}
    assert list(kept.items) == [earlier["signal_id"]]
    close(kept, earlier, "-1", NOON)
    assert asyncio.run(worker.evaluate("BTCUSDT", "1h", NOON)) == {"STORED": 1}


def test_a_level_that_cannot_be_computed_is_left_out_and_named() -> None:
    data = market()
    del data["1m"][-5]  # the prior day is one minute short
    kept = FakeStore()
    worker, _ = practice(FakeSource(data), NOON + timedelta(seconds=25), kept)
    # The 48-hour low still triggers, but yesterday's value area was the target.
    counts = asyncio.run(worker.evaluate("BTCUSDT", "1h", NOON))
    assert counts == {"STORED": 1}
    (item,) = kept.items.values()
    missing = item.document["levels_not_available"]
    assert sorted(missing) == sorted(rules.DAY_LEVELS)
    assert not item.document["plan"]["target_level"].startswith("prior_day")
    assert not set(missing) & set(item.document["inputs"]["levels"])
    said = item.document["words"]["levels_not_available"]
    assert len(said) == 5 and "could not be computed" in said[0]
    assert item.document["inputs"]["prior_day_sha256"] == ""
    assert api.summary(item)["levels_not_available"] == missing
    none = rules.levels_from(None, None, None)
    assert none == {} and rules.find("S1", series(A_BAR, B_BAR), none) is None


def test_a_failed_download_is_not_a_missing_level() -> None:
    class NoDay(FakeSource):
        async def bars(self, coin: str, timeframe: str, *rest: Any) -> list[Bar]:
            if timeframe == "1m":
                raise engine.SourceError("HTTP 503")
            return await super().bars(coin, timeframe, *rest)

    worker, _ = practice(NoDay(market()), NOON + timedelta(seconds=25))
    with pytest.raises(engine.SourceError):
        asyncio.run(worker.evaluate("BTCUSDT", "1h", NOON))


def test_incomplete_history_or_a_late_close_gives_no_signal() -> None:
    data = market()
    del data["1h"][-3]
    worker, _ = practice(FakeSource(data), NOON + timedelta(seconds=25))
    with pytest.raises(rules.PracticeDataError):
        asyncio.run(worker.evaluate("BTCUSDT", "1h", NOON))
    data = market()
    data["1h"].pop()  # the closing candle is not published yet
    worker, clock = practice(FakeSource(data), NOON + timedelta(seconds=25))
    with pytest.raises(rules.PracticeDataError, match="not published"):
        asyncio.run(worker.evaluate("BTCUSDT", "1h", NOON))
    worker, _ = practice(FakeSource(market()), NOON + timedelta(minutes=10, seconds=1))
    with pytest.raises(rules.PracticeDataError, match="too late"):
        asyncio.run(worker.evaluate("BTCUSDT", "1h", NOON))


def test_missed_closes_are_recorded_and_never_run_late() -> None:
    kept = FakeStore()
    worker, _ = practice(FakeSource(market()), NOON + timedelta(minutes=11), kept)
    asyncio.run(worker.run(NOON - 2 * H - M))
    assert kept.items == {} and worker.last_run["evaluated"] == []
    missed = {gap["timeframe"]: gap["count"] for gap in worker.gaps}
    assert missed == {"15m": 9, "1h": 3, "4h": 1}


def test_a_run_tracks_first_and_evaluates_only_due_timeframes() -> None:
    kept = FakeStore()
    worker, _ = practice(FakeSource(market()), NOON + timedelta(seconds=25), kept)
    until = asyncio.run(worker.run(NOON - M))
    assert until == NOON + timedelta(seconds=5)
    done = {item["timeframe"]: item for item in worker.last_run["evaluated"]}
    assert set(done) == {"15m", "1h", "4h"}
    assert done["1h"]["counts"] == {"STORED": 1}
    worker.clock = lambda: NOON + timedelta(minutes=5, seconds=20)
    asyncio.run(worker.run(until))
    assert worker.last_run["evaluated"] == []
    assert worker.last_run["tracking"]["open"] >= 1


def test_one_failing_coin_does_not_stop_the_others_but_throttling_does() -> None:
    class Half(FakeSource):
        async def bars(self, coin: str, *rest: Any) -> list[Bar]:
            if coin == "ETHUSDT":
                raise engine.SourceError("HTTP 400")
            return await super().bars(coin, *rest)

    kept = FakeStore()
    worker, _ = practice(
        Half(market()), NOON + timedelta(seconds=25), kept, ("ETHUSDT", "BTCUSDT")
    )
    asyncio.run(worker.run(NOON - M))
    assert kept.items and worker.last_run["evaluated"][0]["failed"] == ["ETHUSDT"]
    source = FakeSource(market())
    source.fail = engine.Throttled("HTTP 429")
    worker, _ = practice(source, NOON + timedelta(seconds=25))
    asyncio.run(worker.run(NOON - M))
    assert len(source.asked) == 1 and "fewer requests" in worker.last_run["stopped"]


def test_the_source_only_gets_public_market_data() -> None:
    seen: list[httpx.Request] = []
    opened = int(NOON.timestamp()) * 1000

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("exchangeInfo"):
            rule = {"filterType": "PRICE_FILTER", "tickSize": "0.10"}
            return httpx.Response(
                200, json={"symbols": [{"symbol": "BTCUSDT", "filters": [rule]}]}
            )
        first = int(request.url.params["startTime"])
        count = 1500 if first == opened else 2
        rows = [
            [first + i * 60_000, "1", "2", "0.5", "1", "10", 0, "0", 1, "4", "0", "0"]
            for i in range(count)
        ]
        return httpx.Response(200, json=rows)

    source = engine.BinanceKlines(httpx.MockTransport(answer))

    async def read() -> None:
        bars = await source.bars("BTCUSDT", "1m", NOON, NOON + 1502 * M)
        assert len(bars) == 1502 and bars[0].delta == -2
        assert await source.tick("BTCUSDT") == D("0.1")
        assert await source.tick("BTCUSDT") == D("0.1")
        with pytest.raises(engine.SourceError):
            await source.tick("ETHUSDT")

    asyncio.run(read())
    assert {r.method for r in seen} == {"GET"}
    assert {r.url.host for r in seen} == {"fapi.binance.com"}
    assert {r.url.path for r in seen} == {"/fapi/v1/klines", "/fapi/v1/exchangeInfo"}
    assert all("x-mbx-apikey" not in r.headers for r in seen)
    assert all("signature" not in str(r.url) for r in seen)


# ---- the API ----------------------------------------------------------------------------------------


def serve(kept: FakeStore, source: FakeSource | None = None, now: datetime = NOON):
    client = client_for(FakeSpot(), allowed_origin=ORIGIN)  # type: ignore[arg-type]
    worker, clock = practice(source or FakeSource({"1m": []}), now, kept)
    client.app.state.practice_engine = worker  # type: ignore[attr-defined]
    return client, clock


def post(client: Any, signal_id: str, body: Any) -> httpx.Response:
    return client.post(
        f"{URL}/{signal_id}/decisions", json=body, headers={"Origin": ORIGIN}
    )


def filled(*items: dict[str, Any]) -> FakeStore:
    kept = FakeStore()
    for item in items:
        kept.items[item["signal_id"]] = store.Stored(item)
    return kept


def close(kept: FakeStore, item: dict[str, Any], net: str, at: datetime) -> None:
    event = Event("CLOSED", at, "TARGET", D(104), D(net), D(net))
    asyncio.run(kept.add_events(item["signal_id"], [event], at))


def test_the_list_filters_and_labels() -> None:
    items = [
        made(0, stars=4),
        made(1, stars=2, coin="ETHUSDT", timeframe="4h"),
        made(2, stars=5, setup="S3"),
    ]
    kept = filled(*items)
    close(kept, items[2], "1.5", NOON + 3 * H)
    client, _ = serve(kept)
    with client:
        body = client.get(URL).json()
        assert [i["candle_close_time"] for i in body["items"]] == [
            items[n]["candle_close_time"] for n in (2, 1, 0)
        ]
        assert {i["label"] for i in body["items"]} == {"Practice — not validated"}
        assert set(body["authority"].values()) == {False}
        assert "not proven" in body["notice"] and body["complete"] is True
        assert body["engine"]["disabled_reason"] == "STORAGE_UNAVAILABLE"
        assert "inputs" not in body["items"][0]
        assert body["items"][0]["outcome"]["r_after_costs"] == "1.5000"

        def ids(query: str) -> list[str]:
            found = client.get(f"{URL}?{query}").json()["items"]
            return [i["signal_id"] for i in found]

        assert ids("coin=ETHUSDT") == ids("timeframe=4h") == [items[1]["signal_id"]]
        assert ids("min_stars=5") == ids("setup=S3") == [items[2]["signal_id"]]
        assert ids("status=CLOSED") == [items[2]["signal_id"]]
        assert len(ids("status=ACTIVE")) == 2
        for bad in ("coin=PEPE", "timeframe=1m", "setup=S9", "status=x", "min_stars=6"):
            assert client.get(f"{URL}?{bad}").status_code == 422, bad


def test_one_signal_has_its_strength_words_and_sizing() -> None:
    item = made()
    client, _ = serve(filled(item))
    with client:
        path = f"{URL}/{item['signal_id']}"
        one = client.get(f"{path}?account_size=2000&risk_percent=0.5").json()["signal"]
        assert set(one["strength"]["parts"]) == set(rules.MAX_POINTS)
        assert all(part["reason"] for part in one["strength"]["parts"].values())
        assert one["sizing"]["risk_amount"] == "10" and one["words"]["cancelled_if"]
        assert one["inputs"]["levels"] and one["status"] == "ACTIVE"
        for bad in ("account_size=0", "account_size=NaN", "risk_percent=101"):
            assert client.get(f"{path}?{bad}").status_code == 422
        assert client.get(f"{URL}/not-an-id").status_code == 422
        missing = client.get(f"{URL}/{'0' * 8}-0000-0000-0000-{'0' * 12}")
        assert missing.status_code == 404


def test_decisions_are_accepted_only_before_the_outcome_is_known() -> None:
    item = made()
    start = document.parse(item["track_from"])
    quiet = minutes(*flat(5), start=start)
    source = FakeSource({"1m": quiet})
    kept = filled(item)
    client, clock = serve(kept, source, start + 4 * M)
    with client:
        sent = post(client, item["signal_id"], {"choice": "SKIP", "reason": "trend"})
        assert sent.status_code == 201, sent.text
        assert post(client, item["signal_id"], {"choice": "FOLLOW"}).status_code == 201
        one = client.get(f"{URL}/{item['signal_id']}").json()["signal"]
        assert one["decision"]["choice"] == "FOLLOW" and len(one["decisions"]) == 2
        # The stop is hit, but the five-minute run has not recorded it yet.
        source.data["1m"] += minutes(
            ENTER, ("99", "99", "97", "98"), start=start + 5 * M
        )
        clock[0] = start + 8 * M
        late = post(client, item["signal_id"], {"choice": "SKIP"})
        assert late.status_code == 409
        assert late.json()["code"] == "PRACTICE_OUTCOME_KNOWN"
        assert len(kept.items[item["signal_id"]].decisions) == 2
        assert kept.items[item["signal_id"]].status == "CLOSED"


def test_a_decision_is_refused_when_the_outcome_cannot_be_checked() -> None:
    item = made()
    source = FakeSource({"1m": []})
    source.fail = engine.SourceError("HTTP 503")
    kept = filled(item)
    client, _ = serve(kept, source, NOON + H)
    with client:
        answer = post(client, item["signal_id"], {"choice": "FOLLOW"})
        assert answer.status_code == 503
        assert answer.json()["code"] == "PRACTICE_OUTCOME_UNCONFIRMED"
        for body in ({"choice": "BUY"}, {"choice": "SKIP", "size": 1}, [], {}):
            assert post(client, item["signal_id"], body).status_code == 422
        assert kept.items[item["signal_id"]].decisions == []


def test_a_decision_inside_the_deciding_minute_is_marked_and_not_counted() -> None:
    item = made()
    kept = filled(item)
    at = NOON + H
    asyncio.run(kept.add_decision(item["signal_id"], "SKIP", "", at - M))
    asyncio.run(
        kept.add_decision(item["signal_id"], "FOLLOW", "", at + timedelta(seconds=30))
    )
    close(kept, item, "2", at)
    shown = api.summary(kept.items[item["signal_id"]])
    assert shown["decision"]["choice"] == "SKIP"
    marks = [d["before_outcome"] for d in api._decisions(kept.items[item["signal_id"]])]
    assert marks == [True, False]


def test_the_track_record_needs_thirty() -> None:
    assert row([D(1)] * 29) == {
        "n": 29,
        "wins": 29,
        "losses": 0,
        "zeros": 0,
        "needed": 30,
        "judgement": "too few to judge",
        "win_percent": None,
        "win_percent_range": None,
        "average_r_after_costs": None,
    }
    enough = row([D(2)] * 12 + [D("-1.1")] * 17 + [D(0)])
    assert enough["judgement"] == "judgeable"
    assert (enough["win_percent"], enough["average_r_after_costs"]) == ("40", "0.18")
    assert enough["win_percent_range"] == ["24.6", "57.7"]
    assert row([D(1)] * 30)["win_percent_range"] == ["88.6", "100"]
    assert row([D(-1)] * 30)["win_percent_range"] == ["0", "11.4"]


def ended_with(*results: str | None) -> FakeStore:
    """SYNTHETIC S2 signals with these results after costs; None: cancelled."""
    items = [made(n, setup="S2", stars=3) for n in range(len(results))]
    kept = filled(*items)
    for n, (item, net) in enumerate(zip(items, results, strict=True), start=1):
        if net is not None:
            close(kept, item, net, NOON + n * H)
            continue
        over = Event("CANCELLED", NOON + n * H, "NOT_ENTERED_IN_TIME")
        asyncio.run(kept.add_events(item["signal_id"], [over], NOON))
    return kept


@pytest.mark.parametrize(
    ("wins", "losses", "zeros", "cancelled"),
    [
        (10, 11, 0, 11),  # the board's S2 counts: v1, then v2
        (19, 4, 0, 14),
        (15, 13, 1, 2),  # 29 closed
        (15, 14, 1, 2),  # 30 closed
    ],
)
def test_wins_losses_and_zeros_are_counted_also_below_thirty(
    wins: int, losses: int, zeros: int, cancelled: int
) -> None:
    results = ["0.001"] * wins + ["-0.001"] * losses + ["0"] * zeros
    kept = ended_with(*results, *[None] * cancelled)
    client, _ = serve(kept)
    with client:
        body = client.get(
            f"{URL}/track-record?rules_version={rules.RULES_VERSION}"
        ).json()
        items = client.get(f"{URL}?limit=500").json()["items"]
    rows = [body["by_setup"][1], body["by_stars"][2]]
    assert rows[0]["setup"] == "S2" and rows[1]["stars"] == 3
    closed = wins + losses + zeros
    for one in rows:
        assert (one["wins"], one["losses"], one["zeros"]) == (wins, losses, zeros)
        assert (one["n"], one["cancelled"], one["open"]) == (closed, cancelled, 0)
        assert one["signals"] == closed + cancelled
        shown = [
            one[name]
            for name in ("win_percent", "win_percent_range", "average_r_after_costs")
        ]
        assert (shown == [None] * 3) is (closed < 30)
        assert None not in shown or closed < 30
    # The same counts as from the list's own rows.
    net = [D(i["outcome"]["r_after_costs"]) for i in items if i["status"] == "CLOSED"]
    assert (sum(r > 0 for r in net), sum(r < 0 for r in net)) == (wins, losses)
    empty = body["by_setup"][0]
    assert [empty[k] for k in ("n", "wins", "losses", "zeros")] == [0] * 4


def test_golds_row_counts_its_returns_in_percent() -> None:
    def item(status: str, percent: str | None) -> dict[str, Any]:
        return {"status": status, "outcome": {"net_return_percent": percent}}

    found = api.s4_record(
        "AVAILABLE",
        [item("CLOSED", p) for p in ("1.5", "-0.2", "-3", "0", None)]
        + [{"status": "TRIGGERED", "outcome": None}],
    )
    assert (found["wins"], found["losses"], found["zeros"]) == (1, 2, 1)
    # An end whose return is not known is none of the three, and not in n.
    assert (found["n"], found["signals"], found["open"]) == (4, 6, 1)
    assert found["win_percent"] is found["average_net_return_percent"] is None


def test_the_track_record_groups_by_setup_and_stars() -> None:
    items = [made(n, stars=4 if n else 3) for n in range(32)]
    kept = filled(*items)
    for n, item in enumerate(items[:30]):
        close(kept, item, "1", NOON + (n + 1) * H)
    cancelled = Event("CANCELLED", NOON + 99 * H, "NOT_ENTERED_IN_TIME")
    asyncio.run(kept.add_events(items[30]["signal_id"], [cancelled], NOON))
    record = track_record(kept.items.values())
    s1 = record["by_setup"][0]
    assert (s1["n"], s1["signals"], s1["cancelled"], s1["open"]) == (30, 32, 1, 1)
    assert s1["win_percent"] == "100" and s1["label"] == rules.LABEL
    assert [r["stars"] for r in record["by_stars"]] == [5, 4, 3, 2, 1]
    assert record["by_stars"][1]["judgement"] == "too few to judge"  # 29 of them
    assert s1["win_percent_range"] == ["88.6", "100"]
    assert any("not its evidence" in note for note in record["notes"])
    assert record["by_setup"][2]["setup_name"] == "Absorption (from candle volume)"
    client, _ = serve(kept)
    with client:
        body = client.get(f"{URL}/track-record").json()
        assert [r["setup"] for r in body["by_setup"]] == ["S1", "S2", "S3", "S4"]
        none = client.get(f"{URL}/track-record?coin=XAUUSDT").json()
        assert none["by_setup"][0]["n"] == 0


# ---- the watching list ---------------------------------------------------------------------------------


def test_watched_levels_at_the_distance_limit() -> None:
    levels = {
        "prior_day_high": D(102),  # exactly 1.0 ATR away
        "prior_day_vah": D("102.01"),
        "prior_day_low": D(99),
        "hours48_low": D("98.5"),
        "prior_week_poc": D(100),  # never watched
    }
    near = rules.near_levels(D(100), D(2), levels)
    assert [w.level_name for w in near] == [
        "prior_day_low",
        "hours48_low",
        "prior_day_high",
    ]
    assert len(rules.WATCHED_LEVELS) == 7
    assert not any(name.startswith("prior_week") for name in rules.WATCHED_LEVELS)


def test_the_watching_list_is_display_only() -> None:
    data = market()
    # Yesterday's levels are 100 to 111; the last 15m close is put at 101.
    data["15m"][-1] = bar(101, 112, 99, 101, 10, at=NOON - 15 * M)
    kept = FakeStore()
    source = FakeSource(data)
    client, clock = serve(kept, source, NOON + timedelta(seconds=25))
    worker = client.app.state.practice_engine
    with client:
        empty = client.get(f"{URL}/watching").json()
        assert (empty["items"], empty["as_of"], empty["stale"]) == ([], None, True)
        asyncio.run(worker.watch(NOON))
        body = client.get(f"{URL}/watching").json()
        assert body["label"] == "Watching: no trigger yet. Not a signal."
        assert "because of the cost rule" in body["note"] and body["stale"] is False
        assert len(body["items"]) == 2  # the nearest two of those in reach
        first = body["items"][0]
        assert set(first) == {
            "coin",
            "level_name",
            "level_text",
            "level_price",
            "price",
            "distance_percent",
            "distance_atr_1h",
            "price_is",
            "could_set_up",
        }  # no stars, no plan, no id to decide on
        assert (first["price"], first["price_is"]) == ("101", "ABOVE")
        assert first["could_set_up"] == "LONG"
        distances = [D(item["distance_atr_1h"]) for item in body["items"]]
        assert distances == sorted(distances) and distances[-1] <= 1
        # Nothing was stored, listed or counted.
        assert kept.items == {} and client.get(URL).json()["items"] == []
        record = client.get(f"{URL}/track-record").json()
        assert all(r["signals"] == 0 for r in record["by_setup"])
        # A level that already has an open signal is left out.
        item = made()
        item["level"]["price"] = first["level_price"]
        kept.items[item["signal_id"]] = store.Stored(item)
        left = client.get(f"{URL}/watching").json()["items"]
        assert first["level_price"] not in {i["level_price"] for i in left}
        clock[0] = NOON + timedelta(minutes=31)
        assert client.get(f"{URL}/watching").json()["stale"] is True


def test_the_watching_list_follows_each_15m_close() -> None:
    worker, _ = practice(FakeSource(market()), NOON + timedelta(seconds=25))
    asyncio.run(worker.run(NOON - M))
    assert worker.watching is not None and worker.watching["as_of"] == NOON
    broken = market()
    broken["1h"].pop()
    worker, _ = practice(FakeSource(broken), NOON + timedelta(seconds=25))
    asyncio.run(worker.watch(NOON))
    assert worker.watching["near"] == {} and "BTCUSDT" in worker.watching["failed"]


# ---- S4: shown alongside, never changed ---------------------------------------------------------------


class NoOutcomes:
    async def find(self, signal_id: str) -> None:
        return None


def gold(**change: Any) -> Any:
    return signal(
        **{
            "strategy_id": "ema-cross-1d",
            "symbol": "XAUUSDT",
            "market": "usdm",
            "timeframe": "1d",
            "side": "BUY",
            "validation_stage": "FORWARD_TESTING",
            "reason_codes": ("RESEARCH_ONLY_STAGE_FORWARD_TESTING",),
            **change,
        }
    )


def gold_evaluated(at: datetime, **change: Any) -> Any:
    """A SYNTHETIC gold NO_TRADE evaluation for the daily close ``at``."""
    return gold(
        **{
            "side": "NO_TRADE",
            "simulated_entry": None,
            "simulated_stop": None,
            "simulated_target": None,
            "simulated_size_fraction": None,
            "candle_close_time": at,
            "created_at": at + timedelta(hours=6),
            **change,
        }
    )


def test_s4_is_shown_with_its_own_label_and_no_stars() -> None:
    record = gold()
    client, _ = serve(filled(made(stars=5)))
    with client:
        state = client.app.state  # type: ignore[attr-defined]
        # Gold evaluated at the last daily close: S4 is up to date.
        today = datetime(2026, 12, 16, tzinfo=UTC)
        evaluated = gold_evaluated(today)
        state.signal_store = FakeSignalStore(
            [record, gold(symbol="BTCUSDT"), gold(validation_stage="FAIL"), evaluated]
        )
        state.signal_outcome_store = NoOutcomes()
        before = client.get("/api/signals").json()
        body = client.get(f"{URL}?min_stars=5").json()
        (item,) = [i for i in body["items"] if i["setup"] == "S4"]
        assert item["label"] == "Forward testing" and item["stars"] is None
        assert item["signal_id"] == str(record.signal_id)
        assert item["plan"]["target_text"] == "exit by rule"
        one = client.get(f"{URL}/{item['signal_id']}").json()["signal"]
        assert one == item
        refused = post(client, item["signal_id"], {"choice": "FOLLOW"})
        assert refused.status_code == 409
        assert refused.json()["code"] == "USE_RECORD_MY_DECISION"
        s4 = client.get(f"{URL}/track-record").json()["by_setup"][-1]
        assert (s4["label"], s4["n"], s4["open"]) == ("Forward testing", 0, 1)
        assert (
            s4["freshness"]["status"] == "CURRENT" and body["s4_status"] == "AVAILABLE"
        )
        assert client.get("/api/signals").json() == before


# ---- nothing else changes ----------------------------------------------------------------------------------


def without_digests(value: Any) -> Any:
    """Everything except the record's own checksum of these same fields."""
    if isinstance(value, dict):
        return {
            k: without_digests(v) for k, v in value.items() if k != "content_sha256"
        }
    return [without_digests(v) for v in value] if isinstance(value, list) else value


def test_existing_signal_endpoints_answer_exactly_as_before() -> None:
    """The file was made from ``dev`` before this change (SYNTHETIC fixtures).

    The checksum values are left out of the file: the repository's secrets check
    reads them as possible keys."""
    path = Path(__file__).with_name("practice_signals_existing_api.json")
    existing = json.loads(path.read_text("utf-8"))
    with client_for(FakeSpot(), allowed_origin=ORIGIN) as client:  # type: ignore[arg-type]
        client.app.state.signal_store = FakeSignalStore(fixtures())  # type: ignore[attr-defined]
        listed = client.get("/api/signals").json()
        assert without_digests(listed) == existing["list"]
        assert all(len(i["content_sha256"]) == 64 for i in listed["items"])
        first = listed["items"][0]["signal_id"]
        one = client.get(f"/api/signals/{first}").json()
        assert without_digests(one) == existing["one"]
        paths = client.app.openapi()["paths"]  # type: ignore[attr-defined]
        now = {f"{m.upper()} {p}" for p, v in paths.items() for m in v}
        assert set(existing["routes"]) <= now
        new = {r for r in now if URL in r}
        assert len(new) == 6 and not new & set(existing["routes"])


def test_without_storage_or_the_setting_nothing_runs(monkeypatch: Any) -> None:
    with client_for(FakeSpot(), allowed_origin=ORIGIN) as client:  # type: ignore[arg-type]
        assert client.get(URL).status_code == 503
    app = type("App", (), {})()
    app.state = type("State", (), {})()
    app.state.settings = type("Settings", (), {})()
    app.state.settings.mode = type("Mode", (), {"value": "research"})
    app.state.settings.environment = type("Env", (), {"value": "dev"})
    monkeypatch.delenv(engine.ENABLE_ENV, raising=False)
    api.attach_practice_signals(app, lambda: None)  # type: ignore[arg-type, return-value]
    assert app.state.practice_loop is None and app.state.practice_engine is not None
    monkeypatch.setenv(engine.ENABLE_ENV, "enabled")
    api.attach_practice_signals(app, lambda: None)  # type: ignore[arg-type, return-value]
    assert app.state.practice_loop is app.state.practice_engine
    app.state.settings.mode = type("Mode", (), {"value": "paper"})
    api.attach_practice_signals(app, lambda: None)  # type: ignore[arg-type, return-value]
    assert app.state.practice_loop is None


def test_the_web_app_may_read_but_not_post_without_an_origin() -> None:
    item = f"{URL}/{made()['signal_id']}"
    reads = {URL, f"{URL}/track-record", f"{URL}/watching"}
    assert reads <= ORIGINLESS_GET_PATHS
    assert any(p.fullmatch(item) for p in ORIGINLESS_GET_PATTERNS)
    assert not any(p.fullmatch(f"{item}/decisions") for p in ORIGINLESS_GET_PATTERNS)


def test_no_order_path_key_or_ledger_in_the_practice_code() -> None:
    package = Path(rules.__file__).parent
    for path in (*package.glob("*.py"), Path(api.__file__)):
        source = path.read_text("utf-8").lower()
        for word in (
            "/order",
            "apikey",
            "api_key",
            "secret",
            "leverage",
            "trial_ledger",
        ):
            assert word not in source, (path.name, word)
        assert "signal_store.append" not in source


# ---- real PostgreSQL -------------------------------------------------------------------------------------------


def test_postgresql_store_is_append_only_and_keeps_the_rules(database_url) -> None:
    async def check() -> None:
        db = create_async_engine(database_url)
        kept = store.PracticeStore(async_sessionmaker(db, expire_on_commit=False))
        # Its own days, so a reused test database does not matter.
        offset = int(datetime.now(UTC).timestamp()) // 60 % 10_000_000
        first, second = made(offset), made(offset + 1, setup="S2")
        try:
            assert await kept.add_signal(first) == store.STORED
            assert await kept.add_signal(first) == store.ALREADY_STORED
            # One open at a time across the setups.
            assert await kept.add_signal(second) == store.ALREADY_OPEN
            at = document.parse(first["created_at"])
            entered = Event("TRIGGERED", at + M, "ENTRY_REACHED", D(100))
            assert await kept.add_events(first["signal_id"], [entered], at + 2 * M) == 1
            assert await kept.add_events(first["signal_id"], [entered], at + 3 * M) == 0
            made_one = await kept.add_decision(
                first["signal_id"], "FOLLOW", "why", at + 3 * M
            )
            assert made_one["state"] == "TRIGGERED"
            ended = Event("CLOSED", at + 4 * M, "TARGET", D(104), D(2), D("1.9184"), 1)
            assert (
                await kept.add_events(first["signal_id"], [entered, ended], at + 5 * M)
                == 1
            )
            with pytest.raises(store.OutcomeKnown):
                await kept.add_decision(first["signal_id"], "SKIP", "", at + 6 * M)
            cancelled = Event("CANCELLED", at + 7 * M, "X")
            assert await kept.add_events(first["signal_id"], [cancelled], at) == 0
            found = await kept.get(first["signal_id"])
            assert found is not None and found.document == first
            assert found.status == "CLOSED" and found.ended is not None
            assert found.ended["net_r"] == "1.9184"
            assert [d["choice"] for d in found.decisions] == ["FOLLOW"]
            assert await kept.add_signal(second) == store.STORED  # the first ended
            listed = await kept.newest(2, coin="BTCUSDT", min_stars=1)
            assert [i.document["signal_id"] for i in listed] == [
                second["signal_id"],
                first["signal_id"],
            ]
            assert second["signal_id"] in {
                i.document["signal_id"] for i in await kept.unfinished()
            }
            await kept.add_events(second["signal_id"], [cancelled], at)
            for table in (
                "practice_signals",
                "practice_signal_events",
                "practice_signal_decisions",
            ):
                for statement in (f"DELETE FROM {table}", f"TRUNCATE {table} CASCADE"):
                    with pytest.raises(DBAPIError):
                        async with db.begin() as connection:
                            await connection.execute(sql(statement))
            with pytest.raises(DBAPIError):
                async with db.begin() as connection:
                    await connection.execute(sql("UPDATE practice_signals SET stars=5"))
        finally:
            await db.dispose()

    asyncio.run(check())
