"""``practice-signal-targets-v1`` (#516, Lane R).

Every candle, price, signal and outcome in this file is SYNTHETIC: built by
hand or from a seeded generator. No real market data is read, and nothing
here says anything about any strategy.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import random
import shutil
import zipfile
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.practice_signals import engine, rules
from trading_platform_api.practice_signals.rules import Bar
from trading_platform_api.research import signal_targets as st
from trading_platform_api.research import signal_targets_run as run

D = Decimal
REPO = Path(__file__).resolve().parents[2]
M = timedelta(minutes=1)
H = timedelta(hours=1)
T0 = datetime(2026, 12, 16, 12, tzinfo=UTC)  # a Wednesday; the setup candle's close
COMMIT = "a" * 40


# ---- SYNTHETIC building blocks --------------------------------------------------------


def bar(o: Any, h: Any, low: Any, c: Any, at: datetime, volume: Any = 100) -> Bar:
    size = D(str(volume))
    return Bar(at, *(D(str(x)) for x in (o, h, low, c)), size, size / 2)


def minutes(*rows: Sequence[Any], start: datetime = T0 + M) -> list[Bar]:
    """SYNTHETIC 1m candles ``(open, high, low, close)``, one after another."""
    return [bar(*row, at=start + i * M) for i, row in enumerate(rows)]


def sig(side: str = "LONG", **change: Any) -> st.Signal:
    """A SYNTHETIC triggered signal: entry 101, stop 99 (risk 2), target 105,
    costs 0.20 % round trip, filled at the entry in the first minute. A short
    is its mirror around 100."""
    sign = 1 if side == "LONG" else -1

    def price(value: str) -> Decimal:
        return 100 + sign * (D(value) - 100)

    made = st.Signal(
        kind="v1",
        coin="SOLUSDT",
        timeframe="15m",
        setup="S1",
        side=side,
        closed_at=T0,
        level_name="prior_day_low",
        atr=D(2),
        entry=price("101"),
        stop=price("99"),
        target=price("105"),
        target_name="prior_day_high",
        in_the_way=(),
        cancel_price=price("98.5"),
        round_trip=D("0.002"),
        window="development",
        state="TRIGGERED",
        reason="ENTRY_REACHED",
        entry_at=T0 + M,
        fill=price("101"),
    )
    return replace(made, **change)


ENTRY = (101, 101.5, 100.5, 101)  # the entry minute: nothing but the stop can happen


def flip(rows: Sequence[Sequence[Any]]) -> list[tuple[Decimal, ...]]:
    """The mirror of SYNTHETIC rows around 100 (high and low change places)."""
    return [tuple(200 - D(str(x)) for x in (o, low, h, c)) for o, h, low, c in rows]


# ---- the pinned protocol ----------------------------------------------------------------


def test_the_approved_text_is_pinned_and_the_numbers_are_its_numbers(tmp_path) -> None:
    st.check_protocol(REPO)
    text = (REPO / st.PROTOCOL_PATH).read_text("utf-8")
    assert "<!-- claude-question:signal-targets-prereg -->" in text
    for words in (
        "at least 0.5†R from entry, or at 1R†",
        "from 1.0, 1.5, 2.0, 2.5, 3.0†",
        "30th, 40th, 50th, 60th, 70th†",
        "fewer than 100† development signals",
        "from 2021-11-01†",
        "2022-01-01 → 2024-12-31†",
        "2025-01-01 → 2026-11-30†",
        "at least 300† triggered signals in development and at least 300†",
        "at least 100† triggered sealed signals",
        "seed 20261220†",
        "**5% / 65**",
        "above −0.10†R at 5% / 3",
        "no more than 1.25†× v1's",
        "fewer than 30† signals",
    ):
        assert words in text, words
    assert (st.A_FLOOR_R, st.A_FALLBACK_R) == (D("0.5"), D(1))
    assert [str(k) for k in st.B_OPTIONS] == ["1.0", "1.5", "2.0", "2.5", "3.0"]
    assert st.C_OPTIONS == (30, 40, 50, 60, 70)
    assert (st.C_CELL_MIN, st.MIN_TRIGGERED, st.SETUP_MIN, st.REACH_MIN) == (
        100,
        300,
        100,
        30,
    )
    assert (st.SEED, st.BETTER_TRIALS, st.NOT_WORSE_TRIALS) == (20261220, 65, 3)
    assert (st.NOT_WORSE_MARGIN, st.DRAWDOWN_TIMES) == (D("-0.10"), D("1.25"))
    assert st.WARM_UP == date(2021, 11, 1) and st.XAU_WARM_UP == date(2026, 1, 5)
    assert st.DEVELOPMENT == (date(2022, 1, 1), date(2024, 12, 31))
    assert st.SEALED == (date(2025, 1, 1), date(2026, 11, 30))
    assert st.COINS == rules.COINS and len(st.COINS) == 10
    # A changed text is refused.
    copy = tmp_path / st.PROTOCOL_PATH
    copy.parent.mkdir(parents=True)
    copy.write_text(text.replace("300†", "200†"), encoding="utf-8")
    with pytest.raises(st.TargetsError, match="PROTOCOL_CHANGED"):
        st.check_protocol(tmp_path)


# ---- the exit walker is v1's tracker when the target is v1's ----------------------------


def random_minutes(seed: int, count: int = 420) -> list[Bar]:
    """SYNTHETIC random walk around 100."""
    generator = random.Random(seed)
    price, rows = D(100), []
    for _ in range(count):
        close = price + D(generator.randrange(-40, 41)) / 100
        high = max(price, close) + D(generator.randrange(0, 30)) / 100
        low = min(price, close) - D(generator.randrange(0, 30)) / 100
        rows.append((price, high, low, close))
        price = close
    return minutes(*rows)


def test_the_walker_reproduces_v1s_own_outcome_on_every_path() -> None:
    reasons: set[tuple[str, str]] = set()
    for seed in range(400):
        path = random_minutes(seed)
        for side in ("LONG", "SHORT"):
            width = D(1 + seed % 3)
            sign = 1 if side == "LONG" else -1
            plan = sig(
                side,
                state="OPEN",
                fill=None,
                entry_at=None,
                entry=100 + sign * D("0.6"),
                stop=100 - sign * width,
                target=100 + sign * (1 + width),
                cancel_price=100 - sign * (width + D("0.2")),
            )
            signal = st.tracked(plan, rules.track(plan.track_plan(), path))
            if signal.state != "TRIGGERED":
                continue
            final = st.v1_outcome(signal, path)  # raises if the walker differs
            mine = st.walk(signal, path, signal.target)
            assert mine.r_after_costs(signal) == final.net_r
            reasons.add((side, final.reason))
    assert reasons == {
        (side, reason)
        for side in ("LONG", "SHORT")
        for reason in ("TARGET", "STOP", "TIME_EXIT")
    }


def test_a_walker_that_disagrees_with_v1_stops_the_run() -> None:
    signal = sig()
    path = minutes(ENTRY, (101, 106, 100.5, 105))
    assert st.v1_outcome(signal, path).reason == "TARGET"
    with pytest.raises(st.TargetsError, match="disagrees"):
        st.v1_outcome(replace(signal, fill=D("101.5")), path)
    with pytest.raises(st.TargetsError, match="end before the exit"):
        st.walk(signal, minutes(ENTRY, (101, 102, 100.5, 101)), signal.target)


# ---- rule A ---------------------------------------------------------------------------

HALF = (D("0.5"), D(102))


def a_walk(*rows: Sequence[Any], side: str = "LONG") -> tuple[st.Signal, st.Walk]:
    signal = sig(side)
    shown = [ENTRY, *rows] if side == "LONG" else flip([ENTRY, *rows])
    first = D(102) if side == "LONG" else D(98)
    return signal, st.walk(signal, minutes(*shown), signal.target, first)


def test_rule_a_closes_half_then_runs_to_the_v1_target() -> None:
    signal, done = a_walk((101.5, 102, 101.5, 102), (102, 105, 101.5, 105))
    assert done.parts == (HALF, (D("0.5"), D(105)))
    assert (done.reason, done.half_closed) == ("TARGET", True)
    # gross 0.5 x 1 + 0.5 x 4; costs 0.1 % of (101 + 51 + 52.5); risk 2
    assert done.r_after_costs(signal) == (D("2.5") - D("0.2045")) / 2
    assert done.r_after_costs(signal, D("1.5")) == (D("2.5") - D("0.30675")) / 2
    assert done.minutes_in_trade(signal) == 2


def test_rule_a_first_target_and_the_original_stop_in_one_minute_is_a_full_stop() -> (
    None
):
    signal, done = a_walk((101, 102, 99, 100))
    assert done.parts == ((D(1), D(99)),)
    assert (done.reason, done.half_closed) == ("STOP", False)
    assert done.r_after_costs(signal) == (D(-2) - D("0.2")) / 2


def test_rule_a_in_the_half_close_minute_the_rest_can_only_stop_at_the_entry() -> None:
    # Low exactly at the entry in the minute the half is closed: stopped there.
    signal, done = a_walk((101.5, 102, 101, 101.5))
    assert done.parts == (HALF, (D("0.5"), D(101)))
    assert done.exit_at == T0 + 2 * M
    assert done.r_after_costs(signal) == (D("0.5") - D("0.2025")) / 2
    # The same minute also touches the v1 target: it still cannot be reached.
    _, done = a_walk((101.5, 105, 101, 105))
    assert done.parts == (HALF, (D("0.5"), D(101)))
    # One tick above the entry: the half stays open, and not at the target.
    _, done = a_walk((101.5, 105, 101.01, 105), (104, 105, 103, 104))
    assert done.parts == (HALF, (D("0.5"), D(105)))
    assert done.exit_at == T0 + 3 * M


def test_rule_a_after_the_half_the_entry_stop_comes_before_the_target() -> None:
    _, done = a_walk((101.5, 102, 101.5, 102), (102, 105, 101, 103))
    assert done.parts == (HALF, (D("0.5"), D(101)))
    assert done.reason == "STOP"
    # A minute that opens beyond the moved stop is filled at its open.
    _, done = a_walk((101.5, 102, 101.5, 102), (100.4, 100.6, 100.2, 100.5))
    assert done.parts == (HALF, (D("0.5"), D("100.4")))


def test_rule_a_time_exit_and_the_short_mirror() -> None:
    calm = [(101.5, 101.8, 101.2, 101.5)] * (24 * 15 - 2)
    signal, done = a_walk((101.5, 102, 101.5, 102), *calm, (101.7, 101.9, 101.6, 101.8))
    assert done.parts == (HALF, (D("0.5"), D("101.7")))
    assert (done.reason, done.exit_at) == ("TIME_EXIT", signal.entry_at + 24 * 15 * M)
    long, up = a_walk((101.5, 102, 101.5, 102), (102, 105, 101.5, 105))
    short, down = a_walk((101.5, 102, 101.5, 102), (102, 105, 101.5, 105), side="SHORT")
    assert down.parts == ((D("0.5"), D(98)), (D("0.5"), D(95)))
    # Same gross; costs differ only because the prices are lower.
    assert (
        down.r_after_costs(short) == (D("2.5") - D("0.001") * (99 + 49 + D("47.5"))) / 2
    )
    assert up.r_after_costs(long) < down.r_after_costs(short)


def test_rule_a_first_target_has_a_floor_and_a_fallback() -> None:
    tick = D("0.01")
    way = lambda *prices: tuple((f"level{i}", D(p)) for i, p in enumerate(prices))  # noqa: E731
    # 0.5R is 1.00 here: a level at 101.99 is too near, 102 is exactly enough.
    assert st.first_target(sig(in_the_way=way("101.99", "103")), tick) == D(103)
    assert st.first_target(sig(in_the_way=way("103", "102")), tick) == D(102)
    # No level, or none far enough: entry + 1R.
    assert st.first_target(sig(), tick) == D(103)
    assert st.first_target(sig(in_the_way=way("101.2")), tick) == D(103)
    # Rounded to the tick towards the entry; the floor is judged after rounding.
    assert st.first_target(sig(in_the_way=way("102.04")), D("0.05")) == D(102)
    assert st.first_target(sig(in_the_way=way("102.04")), D("0.5")) == D(102)
    assert st.first_target(
        sig(in_the_way=way("102.4"), entry=D("101.2")), D("0.5")
    ) == D("103")
    short = sig("SHORT", in_the_way=way("98.01", "97"))
    assert st.first_target(short, tick) == D(97)
    assert st.first_target(sig("SHORT", in_the_way=way("97.96")), D("0.05")) == D(98)


# ---- rules B and C -------------------------------------------------------------------


def test_rule_b_is_the_v1_target_but_no_farther_than_k_atr() -> None:
    tick = D("0.01")
    signal = sig()  # entry 101, ATR 2, v1 target 105
    assert [st.b_target(signal, k, tick) for k in st.B_OPTIONS] == [
        D(103),
        D(104),
        D(105),
        D(105),
        D(105),
    ]
    short = sig("SHORT")
    assert st.b_target(short, D("1.5"), tick) == D(96)
    assert st.b_target(short, D("3.0"), tick) == D(95)
    assert st.b_target(replace(signal, atr=D("1.333")), D("1.0"), tick) == D("102.33")
    assert st.b_target(replace(short, atr=D("1.333")), D("1.0"), tick) == D("97.67")
    # A setup v1 skipped has no v1 target: the cap alone.
    assert st.b_target(replace(signal, target=None), D("3.0"), tick) == D(107)


def test_rule_c_is_entry_plus_d_r_and_an_entry_past_the_target_is_a_loss() -> None:
    signal = sig()
    assert st.c_target(signal, D("1.25"), D("0.01")) == D("103.5")
    assert st.c_target(sig("SHORT"), D("1.25"), D("0.01")) == D("96.5")
    # Filled at 103 (a gap), target 102: filled at the target, never better.
    gapped = replace(signal, fill=D(103))
    done = st.walk(gapped, minutes(ENTRY, (103, 103.5, 102.5, 103)), D(102))
    assert done.parts == ((D(1), D(102)),)
    assert done.r_after_costs(gapped) < 0


def test_the_favourable_move_is_measured_with_no_target_in_place() -> None:
    signal = sig()
    # The entry minute's high does not count; the stop minute's does not either.
    path = minutes((101, 109, 100.5, 101), (101, 104, 100.5, 103), (103, 108, 99, 100))
    free = st.walk(signal, path, None)
    assert (free.reason, free.best) == ("STOP", D(104))
    assert st.favourable_move(signal, free) == D("1.5")
    assert (
        st.favourable_move(
            signal,
            st.walk(
                signal, path[:1] + minutes((101, 108, 99, 100), start=T0 + 2 * M), None
            ),
        )
        == 0
    )
    under = st.walk(
        signal, minutes(ENTRY, (100.5, 100.8, 100, 100.5), (100, 100.5, 98, 99)), None
    )
    assert st.favourable_move(signal, under) == 0  # never below zero
    short = sig("SHORT")
    free = st.walk(
        short,
        minutes(*flip([ENTRY, (101, 104, 100.5, 103), (103, 108, 99, 100)])),
        None,
    )
    assert st.favourable_move(short, free) == D("1.5")


def test_percentile_is_nearest_rank() -> None:
    values = [D(v) for v in (5, 1, 4, 2, 3)]
    assert [st.percentile(values, p) for p in (30, 40, 50, 60, 70)] == [2, 2, 3, 3, 4]
    assert st.percentile([D(7)], 30) == 7
    with pytest.raises(st.TargetsError):
        st.percentile([], 50)


def test_rule_c_uses_the_cells_own_moves_then_the_setups_then_all() -> None:
    moves = {
        ("S1", "15m"): [D(1)] * 100,  # exactly 100: its own
        ("S1", "1h"): [D(3)] * 99,  # 99: the setup's (199 values)
        ("S2", "4h"): [D(5)] * 40,  # the setup has 40: all signals'
    }
    table = st.distances(moves, 50)
    assert table["S1 15m"] == {"signals": 100, "from": "own", "d": "1"}
    assert table["S1 1h"] == {"signals": 99, "from": "setup", "d": "1"}
    assert table["S1 4h"] == {"signals": 0, "from": "setup", "d": "1"}
    assert table["S2 4h"] == {"signals": 40, "from": "all", "d": "3"}
    assert table["S3 15m"] == {"signals": 0, "from": "all", "d": "3"}
    assert st.distances(moves, 70)["S1 1h"]["d"] == "3"


def test_the_recipe_takes_the_best_average_and_a_tie_goes_to_the_nearer_target() -> (
    None
):
    assert (
        run.choose([("k=1.0", D("0.1")), ("k=1.5", D("0.3")), ("k=2.0", D("0.2"))])
        == "k=1.5"
    )
    assert (
        run.choose([("p30", D("0.2")), ("p40", D("0.2")), ("p50", D("0.1"))]) == "p30"
    )
    assert (
        run.choose([("p30", D("-0.3")), ("p40", D("-0.2")), ("p50", D("-0.2"))])
        == "p40"
    )


# ---- measures and verdicts --------------------------------------------------------------


def test_run_down_losing_run_and_the_plain_range() -> None:
    values = [D(v) for v in ("1", "-0.5", "-1", "0", "2", "-0.2")]
    assert st.run_down(values) == D("1.5")
    assert st.run_down([D(1), D(2)]) == 0
    assert st.losing_run(values) == 3  # a result of exactly zero is a loss
    low, high = st.plain_range([D(1), D(3)]) or (None, None)
    assert low is not None and high is not None
    assert round(low, 4) == D("0.0400") and round(high, 4) == D("3.9600")
    assert st.plain_range([D(1)]) is None


def verdict(**change: Any) -> str:
    base = {
        "lower_better": D("0.01"),
        "lower_not_worse": D("0.02"),
        "mean_d_dearer": D("0.01"),
        "run_down_rule": D("12.5"),
        "run_down_v1": D(10),
    }
    return st.verdict(**(base | change))["verdict"]


def test_the_verdict_table_at_its_limits() -> None:
    assert verdict() == "BETTER"  # the run-down may be exactly 1.25 x v1's
    assert verdict(run_down_rule=D("12.51")) == "NOT_WORSE"
    assert verdict(lower_better=D(0)) == "NOT_WORSE"  # must be above zero
    assert verdict(mean_d_dearer=D(0)) == "NOT_WORSE"
    assert verdict(lower_better=D("-0.5"), lower_not_worse=D("-0.0999")) == "NOT_WORSE"
    assert verdict(lower_better=D("-0.5"), lower_not_worse=D("-0.10")) == "NOT_SHOWN"
    assert verdict(lower_better=D("-0.5"), mean_d_dearer=D("-0.10")) == "NOT_SHOWN"
    assert verdict(lower_better=D("-0.5"), mean_d_dearer=D("-0.0999")) == "NOT_WORSE"


def test_the_bootstrap_resamples_whole_weeks_with_the_fixed_seed() -> None:
    weeks = {(2025, w): [D(w % 5) / 10 - D("0.1")] * (1 + w % 3) for w in range(1, 41)}
    q65, q3 = D("0.05") / 65, D("0.05") / 3
    low65, low3 = st.week_lower_bound(weeks, q65), st.week_lower_bound(weeks, q3)
    assert low65 == st.week_lower_bound(weeks, q65)  # the same every run
    total = sum(sum(v) for v in weeks.values()) / sum(len(v) for v in weeks.values())
    assert low65 < low3 < total  # the 5 % / 65 bound is the stricter one
    # Weeks stay together: with one week, every resample is that week.
    assert st.week_lower_bound({(2025, 1): [D(1), D(-3)]}, q65) == D(-1)
    # Signals in a week are not drawn one by one: two weeks give three averages.
    two = {(2025, 1): [D(1)] * 3, (2025, 2): [D(-1)]}
    assert st.week_lower_bound(two, q3) == D(-1)
    assert st.week_of(datetime(2025, 12, 29, tzinfo=UTC)) == (2026, 1)


# ---- windows --------------------------------------------------------------------------


def test_a_signal_belongs_to_a_window_only_if_it_must_end_inside_it() -> None:
    def window(closed: datetime, timeframe: str = "4h", coin: str = "BTCUSDT") -> str:
        plan = sig(closed_at=closed, timeframe=timeframe, coin=coin)
        return st.window_of(closed, plan.latest_exit(), coin)

    day = lambda *a: datetime(*a, tzinfo=UTC)  # noqa: E731
    assert window(day(2022, 1, 1)) == "development"
    assert window(day(2021, 12, 31, 20)) == ""  # the warm-up makes no signal
    # 4h: 28 candles and a minute is 4 days 16 h 1 min.
    assert window(day(2024, 12, 27, 4)) == "development"
    assert window(day(2024, 12, 27, 8)) == ""  # could still be open in 2025
    assert window(day(2024, 12, 31, 20)) == ""
    assert window(day(2025, 1, 1)) == "sealed"
    assert window(day(2026, 11, 30, 16, 45), "15m") == "sealed"
    assert window(day(2026, 11, 30, 17), "15m") == ""
    assert window(day(2023, 6, 1), coin="XAUUSDT") == ""  # gold: sealed only
    assert window(day(2026, 3, 2), coin="XAUUSDT") == "sealed"
    assert st.months("XAUUSDT")[0] == "2026-01" and st.months("BTCUSDT")[0] == "2021-11"
    assert st.months("BTCUSDT")[-1] == "2026-11" and len(st.months("BTCUSDT")) == 61


# ---- a small SYNTHETIC archive --------------------------------------------------------

START, END = datetime(2026, 12, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)
SWEEPS = (T0, T0 + timedelta(days=7))  # one in "development", one in "sealed"


def steady(
    timeframe: str, start: datetime, end: datetime, low: Any, high: Any
) -> list[Bar]:
    step = rules.STEP[timeframe]
    return [
        bar(105, high, low, 105, start + i * step, 10)
        for i in range((end - start) // step)
    ]


@cache
def market() -> dict[str, list[Bar]]:
    """SYNTHETIC. Flat candles, and twice a 1h candle that sweeps yesterday's
    low (100) and closes back above it: v1's S2, long (the same shape as the
    v1 engine's own test market)."""
    hourly = [
        replace(b, volume=D(100), taker_buy=D(50))
        for b in steady("1h", START, END, 104, 106)
    ]
    quarter = steady("15m", START, END, 100, 111)
    for noon in SWEEPS:
        at = (noon - H - START) // H
        hourly[at] = Bar(noon - H, D(101), D(101), D(98), D("100.5"), D(200), D(120))
        first = (noon.replace(hour=0) - START) // rules.STEP["15m"]
        for i in range(first, first + 48):
            quarter[i] = replace(quarter[i], low=D(99))
    return {
        "1h": hourly,
        "15m": quarter,
        "1m": steady("1m", START, END, 100, 111),
        "4h": steady("4h", START, END, 100, 110),
        "1d": steady("1d", START - timedelta(days=100), END, 100, 110),
    }


def zipped(coin: str, interval: str, month: str, bars: Sequence[Bar]) -> bytes:
    text = "open_time,open,high,low,close,volume,close_time,quote_volume,count,taker_buy_volume,taker_buy_quote_volume,ignore\n"
    for b in bars:
        ms = int(b.open_time.timestamp()) * 1000
        text += f"{ms},{b.open},{b.high},{b.low},{b.close},{b.volume},0,0,1,{b.taker_buy},0,0\n"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(zipfile.ZipInfo(f"{coin}-{interval}-{month}.csv"), text)
    return buffer.getvalue()


@pytest.fixture(scope="module")
def published() -> dict[str, bytes]:
    """SYNTHETIC: what the public archive would serve, by URL."""
    served: dict[str, bytes] = {}
    bars = market()
    for interval in st.INTERVALS:
        body = zipped("BTCUSDT", interval, "2026-12", bars[interval])
        url = f"{st.ARCHIVE}/BTCUSDT/{interval}/BTCUSDT-{interval}-2026-12.zip"
        served[url] = body
        served[url + ".CHECKSUM"] = (
            f"{hashlib.sha256(body).hexdigest()}  x.zip\n".encode()
        )
    return served


def shrink(monkeypatch: pytest.MonkeyPatch) -> None:
    """One coin and one SYNTHETIC month, so the stages run in seconds. The
    rules are untouched; only the calendar and the sample minimum shrink."""
    monkeypatch.setattr(st, "COINS", ("BTCUSDT",))
    monkeypatch.setattr(st, "WARM_UP", date(2026, 12, 1))
    monkeypatch.setattr(st, "DEVELOPMENT", (date(2026, 12, 2), date(2026, 12, 20)))
    monkeypatch.setattr(st, "SEALED", (date(2026, 12, 21), date(2026, 12, 31)))
    monkeypatch.setattr(st, "LAST_DAY", date(2026, 12, 31))
    monkeypatch.setitem(st.WINDOWS, "development", st.DEVELOPMENT)
    monkeypatch.setitem(st.WINDOWS, "sealed", st.SEALED)
    monkeypatch.setattr(st, "MIN_TRIGGERED", 1)


TICKS = {"BTCUSDT": D("0.01")}


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch) -> None:
    shrink(monkeypatch)


@pytest.fixture(scope="module")
def prepared(tmp_path_factory: pytest.TempPathFactory, published) -> Path:
    """The SYNTHETIC archive downloaded and counted once; a test that writes
    works on its own copy (``copied``)."""
    root = tmp_path_factory.mktemp("prepared")
    with pytest.MonkeyPatch.context() as patch:
        shrink(patch)
        run.run_fetch(root / "data", root / "out", COMMIT, published.get, lambda: TICKS)
        run.run_counts(root / "data", root / "out", COMMIT)
    return root


def with_bands(data: Path, out: Path) -> dict[str, Any]:
    """Addendum 1's bands stage, on a test's own copy."""
    return run.run_bands(data, out, COMMIT)


def copied(prepared: Path, tmp_path: Path) -> tuple[Path, Path]:
    shutil.copytree(prepared, tmp_path / "copy")
    return tmp_path / "copy" / "data", tmp_path / "copy" / "out"


def counted(prepared: Path) -> tuple[Path, list[st.Signal], dict[str, int]]:
    out = prepared / "out"
    counts = json.loads((out / "signal-targets-counts.json").read_text("utf-8"))
    return (
        prepared / "data",
        run.load_signals(out, counts, "BTCUSDT"),
        counts["not_made"]["BTCUSDT"],
    )


def fetched(tmp_path: Path, published: dict[str, bytes]) -> tuple[Path, Path, dict]:
    data, out = tmp_path / "data", tmp_path / "out"
    report = run.run_fetch(data, out, COMMIT, published.get, lambda: TICKS)
    return data, out, report


# ---- the archive: fail closed ---------------------------------------------------------


def test_the_download_is_checked_and_not_repeated(small, tmp_path, published) -> None:
    asked: list[str] = []

    def fetch(url: str) -> bytes | None:
        asked.append(url)
        return published.get(url)

    data, out = tmp_path / "data", tmp_path / "out"
    report = run.run_fetch(data, out, COMMIT, fetch, lambda: TICKS)
    assert report["status"] == "OK" and report["files"] == 4
    assert report["candles_checked"] == 31 * (1440 + 96 + 24 + 6)
    assert all("/1d/" not in url and "data.binance.vision" in url for url in asked)
    assert len(asked) == 8
    again = run.run_fetch(data, out, COMMIT, fetch, lambda: TICKS)
    assert len(asked) == 8 and again["manifest_sha256"] == report["manifest_sha256"]
    assert "no candle is missing" in (out / "signal-targets-data.md").read_text("utf-8")


def test_a_missing_file_or_a_wrong_checksum_is_unavailable(
    small, tmp_path, published
) -> None:
    url = next(u for u in published if u.endswith("-1h-2026-12.zip"))
    for broken in (
        {**published, url: None},
        {**published, url + ".CHECKSUM": b"0" * 64 + b"  x.zip\n"},
    ):
        asked: list[str] = []
        data, out = tmp_path / str(len(list(tmp_path.iterdir()))), tmp_path / "out"
        report = run.run_fetch(
            data, out, COMMIT, lambda u: asked.append(u) or broken.get(u), lambda: TICKS
        )
        assert report["status"] == "UNAVAILABLE"
        assert "BTCUSDT-1h-2026-12.zip" in report["problems"][0]
        assert asked.count(url) == 2  # downloaded once more before giving up
        with pytest.raises(st.TargetsError, match="UNAVAILABLE"):
            run.run_counts(data, out, COMMIT)


def test_a_fault_that_a_second_download_fixes_is_not_a_fault(
    small, tmp_path, published
) -> None:
    url = next(u for u in published if u.endswith("-1h-2026-12.zip"))
    tries: list[str] = []

    def fetch(asked: str) -> bytes | None:
        tries.append(asked)
        if asked == url and tries.count(url) == 1:
            return published[url][:-20]  # SYNTHETIC: cut short the first time
        return published.get(asked)

    report = run.run_fetch(tmp_path / "d", tmp_path / "o", COMMIT, fetch, lambda: TICKS)
    assert report["status"] == "OK" and tries.count(url) == 2
    assert report["missing_candles"] == 0


def served_with(
    published: dict[str, bytes], interval: str, bars: Sequence[Bar]
) -> dict:
    """SYNTHETIC: the archive with one interval's month file replaced."""
    body = zipped("BTCUSDT", interval, "2026-12", bars)
    url = next(u for u in published if u.endswith(f"-{interval}-2026-12.zip"))
    return {
        **published,
        url: body,
        url + ".CHECKSUM": hashlib.sha256(body).hexdigest().encode(),
    }


def test_a_missing_candle_is_a_gap_and_is_reported_not_a_stop(
    small, tmp_path, published
) -> None:
    bars = market()["1h"]
    # SYNTHETIC gaps: one candle, then three in a row, then the month's last two.
    holed = bars[:300] + bars[301:400] + bars[403:-2]
    data, out = tmp_path / "gap", tmp_path / "gap-out"
    report = run.run_fetch(
        data, out, COMMIT, served_with(published, "1h", holed).get, lambda: TICKS
    )
    assert report["status"] == "OK" and report["problems"] == []
    assert report["missing_candles"] == 6
    assert report["candles_checked"] == 31 * (1440 + 96 + 24 + 6) - 6
    found = report["gaps"]["BTCUSDT"]
    assert [found[i]["missing"] for i in st.INTERVALS] == [0, 0, 6, 0]
    assert found["1h"]["spans"] == [
        [(START + 300 * H).isoformat(), (START + 301 * H).isoformat(), 1],
        [(START + 400 * H).isoformat(), (START + 403 * H).isoformat(), 3],
        [(END - 2 * H).isoformat(), END.isoformat(), 2],
    ]
    words = (out / "signal-targets-data.md").read_text("utf-8")
    assert "**6 candles were not published by the exchange**" in words
    assert "| BTCUSDT | 0 | 0 | 6 | 0 |" in words
    assert (
        "- BTCUSDT 1h: 2026-12-13T12:00:00+00:00 to 2026-12-13T13:00:00+00:00 (1)"
        in words
    )
    assert "No outcome has been read" in words and "UNAVAILABLE" not in words
    # The series is handed out with its holes, in order.
    series = st.Archive(data, "BTCUSDT").series("1h")
    assert len(series) == 31 * 24 - 6 and series[300].open_time == START + 301 * H


def test_a_row_that_is_not_a_possible_candle_or_is_out_of_place_is_unavailable(
    small, tmp_path, published
) -> None:
    bars = market()["1h"]
    low_above_high = replace(bars[50], low=D(200))
    off_grid = replace(bars[50], open_time=bars[50].open_time + M)
    other_month = replace(bars[-1], open_time=END)
    for name, changed in (
        ("impossible", [*bars[:50], low_above_high, *bars[51:]]),
        ("repeated", [*bars[:51], bars[50], *bars[51:]]),
        ("out of order", [*bars[:50], bars[51], bars[50], *bars[52:]]),
        ("off the grid", [*bars[:50], off_grid, *bars[51:]]),
        ("another month", [*bars, other_month]),
        ("empty", []),
    ):
        data, out = tmp_path / name, tmp_path / f"{name}-out"
        report = run.run_fetch(
            data, out, COMMIT, served_with(published, "1h", changed).get, lambda: TICKS
        )
        assert report["status"] == "UNAVAILABLE", name
        assert report["problems"] and "BTCUSDT-1h-2026-12.zip" in report["problems"][0]
        assert "UNAVAILABLE" in (out / "signal-targets-data.md").read_text("utf-8")
        with pytest.raises(st.TargetsError, match="UNAVAILABLE"):
            run.run_counts(data, out, COMMIT)
    url = next(u for u in published if u.endswith("-1h-2026-12.zip"))
    # A coin's first month may begin at its listing: that is not a gap.
    body = zipped("BTCUSDT", "1h", "2026-12", bars[100:])
    served = {
        **published,
        url: body,
        url + ".CHECKSUM": hashlib.sha256(body).hexdigest().encode(),
    }
    listed = run.run_fetch(
        tmp_path / "listed", tmp_path / "listed-out", COMMIT, served.get, lambda: TICKS
    )
    assert (
        listed["status"] == "OK"
        and listed["candles_checked"] == 31 * (1440 + 96 + 24 + 6) - 100
    )
    late = st.Archive(tmp_path / "listed", "BTCUSDT")
    assert next(late.minutes_from(START, END)).open_time == START
    assert late.series("1h")[0].open_time == START + 100 * H
    # A file changed after the download is not read.
    data, _, _ = fetched(tmp_path, published)
    (data / "BTCUSDT-1m-2026-12.zip").write_bytes(b"other")
    with pytest.raises(st.Unavailable, match="not the file that was downloaded"):
        st.Archive(data, "BTCUSDT").month("1m", "2026-12")


def test_a_stage_cannot_open_a_month_past_its_limit(small, prepared) -> None:
    data = prepared / "data"
    archive = st.Archive(data, "BTCUSDT", last=datetime(2026, 12, 1, tzinfo=UTC))
    with pytest.raises(st.TargetsError, match="may not read that month"):
        archive.month("1m", "2026-12")
    assert list(archive.minutes_from(START, END)) == [] and archive.series("1h") == []
    # Inside an open month, no candle at or after the limit is handed out.
    limit = datetime(2026, 12, 21, tzinfo=UTC)
    seen = list(st.Archive(data, "BTCUSDT", last=limit).minutes_from(limit - H, END))
    assert len(seen) == 60 and seen[-1].open_time == limit - M


# ---- the signal list is v1's ----------------------------------------------------------


class Source:
    """SYNTHETIC candles for the live v1 engine."""

    def __init__(self, bars: dict[str, list[Bar]]) -> None:
        self.data = bars

    async def bars(
        self, coin: str, timeframe: str, start: datetime, end: datetime
    ) -> list[Bar]:
        return [b for b in self.data[timeframe] if start <= b.open_time < end]

    async def tick(self, coin: str) -> Decimal:
        return TICKS[coin]


class Kept:
    """Keeps every document the live engine would store."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    async def add_signal(self, item: dict[str, Any]) -> str:
        self.items.append(item)
        return "STORED"


def test_the_signal_list_is_the_live_v1_engines(small, prepared) -> None:
    _, found, not_made = counted(prepared)
    mine = [s for s in found if s.kind == "v1" and s.timeframe == "1h"]
    # The live engine, on the same SYNTHETIC candles, at the 1h closes of the
    # three hours either side of each sweep.
    kept = Kept()
    for sweep in SWEEPS:
        for hour in range(-3, 4):
            at = sweep + hour * H
            now = at + timedelta(seconds=25)
            live = engine.PracticeEngine(
                kept,
                Source(market()),
                clock=lambda now=now: now,
                coins=("BTCUSDT",),
                rules_version=rules.RULES_VERSION,  # the study replays v1
            )
            asyncio.run(live.evaluate("BTCUSDT", "1h", at))
    assert len(kept.items) == 2
    for signal, document in zip(mine, kept.items, strict=True):
        plan = document["plan"]
        assert document["candle_close_time"] == signal.closed_at.isoformat().replace(
            "+00:00", "Z"
        )
        assert (document["setup"], document["side"]) == (signal.setup, signal.side)
        assert document["level"]["name"] == signal.level_name
        assert [D(plan[k]) for k in ("entry", "stop", "target")] == [
            signal.entry,
            signal.stop,
            signal.target,
        ]
    first, second = mine
    assert (first.setup, first.side, first.closed_at) == ("S2", "LONG", T0)
    assert (first.entry, first.stop, first.target) == (D(101), D("97.8"), D("107.72"))
    assert (first.window, second.window) == ("development", "sealed")
    # Entered at the open of the first minute after the close: v1's fill.
    assert (first.state, first.entry_at, first.fill) == ("TRIGGERED", T0 + M, D(105))
    assert first.round_trip == D("0.0016")
    assert "ALREADY_OPEN" not in not_made


def test_one_open_signal_per_side_is_decided_by_v1s_tracker(small, prepared) -> None:
    data = prepared / "data"
    archive = st.Archive(data, "BTCUSDT")
    # SYNTHETIC minutes are all 105 / 111 / 100: an entry at 120 is never reached.
    waiting = sig(
        coin="BTCUSDT",
        timeframe="1h",
        entry=D(120),
        stop=D(99),
        target=D(130),
        cancel_price=D(90),
    )
    events = rules.track(
        waiting.track_plan(), archive.minutes_from(T0 + M, waiting.latest_exit())
    )
    assert [e.reason for e in events] == ["NOT_ENTERED_IN_TIME"]
    # It expires 4 candles after the close, proven by the first minute after.
    assert st.still_open(waiting, events, T0 + 4 * H, archive)
    assert st.still_open(waiting, events, T0 + 4 * H + M, archive) is False
    assert st.still_open(waiting, events, T0 + 6 * H, archive) is False
    assert st.still_open(waiting, [], T0 + H, archive)  # nothing proven yet
    # An entered signal that ends in its second minute.
    entered = sig(
        coin="BTCUSDT",
        timeframe="1h",
        entry=D(104),
        stop=D(99),
        target=D(110),
        cancel_price=D(90),
    )
    events = rules.track(
        entered.track_plan(), archive.minutes_from(T0 + M, entered.latest_exit())
    )
    assert [e.reason for e in events] == ["ENTRY_REACHED", "TARGET"]
    assert st.still_open(entered, events, T0 + 2 * M, archive)
    assert st.still_open(entered, events, T0 + 3 * M, archive) is False


# ---- gaps follow v1's own rules ---------------------------------------------------------


class Minutes:
    """SYNTHETIC 1m candles standing in for the archive reader."""

    def __init__(self, bars: Sequence[Bar], last: datetime = END) -> None:
        self.bars, self.last = list(bars), last

    def minutes_from(self, start: datetime, end: datetime):
        return (b for b in self.bars if start <= b.open_time < min(end, self.last))


CALM = (101.5, 101.8, 101.2, 101.5)


def without(path: Sequence[Bar], *missing: int) -> list[Bar]:
    """SYNTHETIC: the path with the minutes ``T0 + n`` not published."""
    gone = {T0 + n * M for n in missing}
    return [b for b in path if b.open_time not in gone]


def test_a_missing_minute_is_skipped_and_counted_as_in_v1() -> None:
    signal = sig()
    full = minutes(ENTRY, CALM, CALM, CALM, (102, 106, 101.5, 105))
    path = without(full, 3, 4)
    final = st.v1_outcome(signal, path)  # the walker and v1's tracker agree
    done = st.walk(signal, path, signal.target)
    assert (done.reason, done.exit_at, done.missing) == ("TARGET", T0 + 5 * M, 2)
    assert final.missing_minutes == 2 and st.skipped_before_entry(signal, path) == 0
    assert st.walk(signal, full, signal.target).missing == 0
    # A minute missing before the entry: entered a minute later, counted too.
    plan = sig(state="OPEN", fill=None, entry_at=None)
    late = st.tracked(plan, rules.track(plan.track_plan(), without(full, 1, 3)))
    assert (late.state, late.entry_at) == ("TRIGGERED", T0 + 2 * M)
    final = st.v1_outcome(late, without(full, 1, 3))
    assert st.skipped_before_entry(late, without(full, 1, 3)) == 1
    assert final.missing_minutes == 2
    # The time exit is at the first published minute at or after its time.
    hold = 24 * 15
    rows = [ENTRY, *[CALM] * (hold + 9)]
    rows[hold + 5] = (101.7, 101.9, 101.6, 101.8)
    path = without(minutes(*rows), *range(hold + 1, hold + 6))
    final = st.v1_outcome(signal, path)
    done = st.walk(signal, path, signal.target)
    assert (final.reason, final.at, final.price) == (
        "TIME_EXIT",
        T0 + (hold + 6) * M,
        D("101.7"),
    )
    assert (done.exit_at, done.missing) == (final.at, 5)
    # Rule A is walked over the same published minutes.
    half = st.walk(
        signal,
        without(
            minutes(
                ENTRY, CALM, (101.5, 102, 101.5, 102), CALM, (102, 105, 101.5, 105)
            ),
            2,
            4,
        ),
        signal.target,
        D(102),
    )
    assert half.parts == (HALF, (D("0.5"), D(105))) and half.missing == 2


def test_an_exit_pushed_past_the_latest_time_by_a_gap_is_still_found() -> None:
    signal = sig()
    bound = 28 * 15 + 1  # latest_exit, in minutes after the close
    rows = [ENTRY, *[CALM] * (bound + 20)]
    gone = range(24 * 15 + 1, bound + 10)  # the exit time and the usual latest
    archive = Minutes(without(minutes(*rows), *gone))
    row = run.row_for(
        archive, signal, {"v1": (signal.target, None), "B": (D(104), None)}
    )
    assert row.walks["v1"].reason == row.walks["B"].reason == "TIME_EXIT"
    assert row.walks["v1"].exit_at == T0 + (bound + 10) * M
    assert row.skipped == len(gone)
    # Such a signal is in a window only if that later exit is inside it too.
    closed = datetime(2025, 1, 1, tzinfo=UTC) - bound * M
    plan = sig(coin="BTCUSDT", closed_at=closed, state="OPEN", fill=None, entry_at=None)
    shifted = [replace(b, open_time=b.open_time - T0 + closed) for b in minutes(*rows)]
    whole = st.tracked(plan, rules.track(plan.track_plan(), shifted))
    holed = [b for b in shifted if (b.open_time - closed) // M not in gone]
    pushed = st.tracked(plan, rules.track(plan.track_plan(), holed))
    assert (whole.state, whole.window) == ("TRIGGERED", "development")
    assert (pushed.state, pushed.window) == ("TRIGGERED", "")


def test_an_end_only_a_missing_minute_would_show_is_not_yet_known() -> None:
    waiting = sig(entry=D(120), target=D(130))  # 15m: expires an hour after the close
    full = minutes(*[CALM] * 90)
    archive = Minutes(without(full, *range(60, 70)))
    events = rules.track(waiting.track_plan(), archive.bars)
    assert [e.reason for e in events] == ["NOT_ENTERED_IN_TIME"]
    assert st.still_open(waiting, events, T0 + 60 * M, archive)
    assert st.still_open(waiting, events, T0 + 70 * M, archive)  # nothing seen since
    assert st.still_open(waiting, events, T0 + 71 * M, archive) is False
    # With every minute published it is known at once.
    assert st.still_open(waiting, events, T0 + 61 * M, Minutes(full)) is False


def test_entries_already_past_a_rules_target_are_counted_per_rule() -> None:
    gapped = sig(fill=D(103))  # SYNTHETIC: the entry minute opened at 103
    path = minutes(
        (103, 103.5, 102.5, 103), (103, 106, 102.5, 105), (105, 106, 104, 105)
    )
    targets = {
        "v1": (D(105), None),
        "A": (D(105), D(103)),  # first target exactly at the fill
        "B": (D(102), None),
        "C": (D("103.01"), None),  # one tick beyond the fill: not past
    }
    row = run.row_for(Minutes(path), gapped, targets)
    assert row.past == {"A", "B"} and row.skipped == 0
    assert row.walks["B"].parts == ((D(1), D(102)),) and row.r("B") < 0
    plain = run.row_for(
        Minutes(minutes(ENTRY, (101, 106, 101.5, 105), (105, 106, 104, 105))),
        sig(),
        targets,
    )
    assert plain.past == frozenset()
    notes = run.side_notes([row, plain], ["v1", "A", "B", "C"])
    assert set(notes["entry_past_target"]) == {"A", "B", "C"}
    assert [notes["entry_past_target"][r]["signals"] for r in "ABC"] == [1, 1, 0]
    assert notes["entry_past_target"]["B"]["without_them"] == run.brief([plain], "B")
    assert notes["entry_past_target"]["C"]["without_them"]["n"] == 2
    assert notes["signals_with_skipped_minutes"] == 0
    assert run.measures([row, plain], "B")["n"] == 2  # the verdict keeps every signal
    words = "\n".join(run.notes_markdown(notes))
    assert (
        "| v1 | 2 |" in words and "| 1 | B | 1 |" in words and "| 0 | C | 2 |" in words
    )
    short = sig("SHORT", fill=D(97))
    assert st.beyond_target(short, D(97)) and not st.beyond_target(short, D("96.99"))
    assert not st.beyond_target(short, None)


GAP_HOUR = T0 + 24 * H  # SYNTHETIC: a 1h candle not published, between the sweeps
GAP_QUARTER = datetime(2026, 12, 19, 10, tzinfo=UTC)
GAP_MINUTE = datetime(2026, 12, 20, 5, tzinfo=UTC)


@cache
def gapped_market() -> dict[str, list[Bar]]:
    """SYNTHETIC ``market()`` with candles the exchange "did not publish":
    three minutes just after the first signal's entry and one on 20 December,
    a 15m candle on 19 December, and a 1h candle a day after the first sweep."""
    bars = dict(market())
    tracking = {T0 + n * M for n in (2, 3, 4)}
    bars["1m"] = [b for b in bars["1m"] if b.open_time not in tracking | {GAP_MINUTE}]
    bars["15m"] = [b for b in bars["15m"] if b.open_time != GAP_QUARTER]
    bars["1h"] = [b for b in bars["1h"] if b.open_time != GAP_HOUR]
    return bars


@pytest.fixture(scope="module")
def gapped(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict, dict]:
    """The SYNTHETIC archive with gaps, downloaded and counted once."""
    root = tmp_path_factory.mktemp("gapped")
    served: dict[str, bytes] = {}
    for interval in st.INTERVALS:
        body = zipped("BTCUSDT", interval, "2026-12", gapped_market()[interval])
        url = f"{st.ARCHIVE}/BTCUSDT/{interval}/BTCUSDT-{interval}-2026-12.zip"
        served[url] = body
        served[url + ".CHECKSUM"] = hashlib.sha256(body).hexdigest().encode()
    with pytest.MonkeyPatch.context() as patch:
        shrink(patch)
        patch.setattr(st, "MIN_TRIGGERED", 0)
        data, out = root / "data", root / "out"
        report = run.run_fetch(data, out, COMMIT, served.get, lambda: TICKS)
        counts = run.run_counts(data, out, COMMIT)
    return root, report, counts


def test_fetch_reports_every_gap_before_any_outcome_is_read(small, gapped) -> None:
    root, report, _ = gapped
    assert report["status"] == "OK" and report["missing_candles"] == 6
    found = report["gaps"]["BTCUSDT"]
    assert [found[i]["missing"] for i in st.INTERVALS] == [4, 1, 1, 0]
    assert found["1m"]["spans"] == [
        [(T0 + 2 * M).isoformat(), (T0 + 5 * M).isoformat(), 3],
        [GAP_MINUTE.isoformat(), (GAP_MINUTE + M).isoformat(), 1],
    ]
    assert found["1h"]["spans"] == [
        [GAP_HOUR.isoformat(), (GAP_HOUR + H).isoformat(), 1]
    ]
    words = (root / "out" / "signal-targets-data.md").read_text("utf-8")
    assert "| BTCUSDT | 4 | 1 | 1 | 0 |" in words
    assert (
        not (root / "out" / "signals").exists() or "No outcome has been read" in words
    )


def test_a_setup_with_a_gap_in_its_history_is_not_evaluated_as_in_v1(
    small, gapped
) -> None:
    root, _, counts = gapped
    found = run.load_signals(root / "out", counts, "BTCUSDT")
    mine = [s for s in found if s.kind == "v1" and s.timeframe == "1h"]
    # The first sweep is before the gap; the second has it in its 200 candles.
    assert [s.closed_at for s in mine] == [T0]
    not_made = counts["not_made"]["BTCUSDT"]
    # One 15m and one 1h candle missing. Each spoils the next 198 closes: after
    # that it is the oldest of the 200 asked for, which only makes them 199.
    assert (not_made["CANDLE_MISSING"], not_made["GAP_IN_HISTORY"]) == (2, 396)
    assert counts["closes_not_evaluated_for_gaps"] == {"BTCUSDT": 398}
    words = (root / "out" / "signal-targets-counts.md").read_text("utf-8")
    assert "398 candle closes were not evaluated because a candle was missing" in words
    # The live v1 engine on the same SYNTHETIC candles does the same.
    kept = Kept()

    def live_at(at: datetime) -> None:
        now = at + timedelta(seconds=25)
        live = engine.PracticeEngine(
            kept, Source(gapped_market()), clock=lambda: now, coins=("BTCUSDT",)
        )
        asyncio.run(live.evaluate("BTCUSDT", "1h", at))

    live_at(SWEEPS[0])
    assert len(kept.items) == 1
    for at in (SWEEPS[1], GAP_HOUR + 2 * H, GAP_HOUR + 199 * H):
        with pytest.raises(rules.PracticeDataError):
            live_at(at)
    live_at(GAP_HOUR + 200 * H)  # the gap is the oldest of the 200: evaluated again
    assert len(kept.items) == 1
    # The first close after the gap that the backtest evaluates is that one too.
    archive = st.Archive(root / "data", "BTCUSDT")
    series = archive.series("1h")
    assert GAP_HOUR not in {b.open_time for b in series} and len(series) == 31 * 24 - 1


def test_an_incomplete_day_week_or_48_hours_gives_no_level_of_that_kind(
    small, gapped
) -> None:
    root, _, _ = gapped
    archive = st.Archive(root / "data", "BTCUSDT")
    levels = st.Levels(archive, archive.series("15m"))
    live = engine.PracticeEngine(
        Kept(), Source(gapped_market()), clock=lambda: END, coins=("BTCUSDT",)
    )

    def kinds(opened: datetime) -> set[str]:
        found = levels.at(opened)
        assert found == asyncio.run(live._levels("BTCUSDT", opened))[0]  # as v1
        return {name.rsplit("_", 1)[0] for name in found}

    day = lambda d, h=12: datetime(2026, 12, d, h, tzinfo=UTC)  # noqa: E731
    assert kinds(day(15)) == {"prior_day", "prior_week", "hours48"}
    # 19 December 10:00 (15m) is missing: no 48-hour level while it is in the span.
    assert kinds(day(20)) == {"prior_day", "prior_week"}
    assert kinds(day(21, 11)) == {"hours48"}  # no day (20 Dec 1m), no week (15m)
    # 16 December lacks three minutes: no prior-day level on the 17th.
    assert kinds(day(17)) == {"prior_week", "hours48"}
    assert kinds(day(22)) == {"prior_day", "hours48"}  # the week of the 14th is short
    assert kinds(day(28)) == {"prior_day", "prior_week", "hours48"}


def test_a_signal_tracked_over_a_gap_is_counted_and_shown_without(
    small, gapped
) -> None:
    root, _, counts = gapped
    signal = next(
        s
        for s in run.load_signals(root / "out", counts, "BTCUSDT")
        if s.kind == "v1" and s.timeframe == "1h"
    )
    archive = st.Archive(root / "data", "BTCUSDT")
    assert (signal.entry_at, signal.fill) == (T0 + M, D(105))
    row = run.row_for(
        archive, signal, {"v1": (signal.target, None), "B": (D(107), None)}
    )
    # Minutes 2 to 4 after the close were not published: the exit is at minute 5.
    assert (row.walks["v1"].reason, row.walks["v1"].exit_at) == ("TARGET", T0 + 5 * M)
    assert row.skipped == 3 and row.walks["B"].missing == 3
    notes = run.side_notes([row], ["v1", "B"])
    assert notes["signals_with_skipped_minutes"] == 1
    assert notes["without_skipped_minutes"] == {"v1": {"n": 0}, "B": {"n": 0}}
    assert "skipped minutes (not published by the exchange): **1**" in "\n".join(
        run.notes_markdown(notes)
    )


MAIN_FIGURES = {  # section 5: what is reported for every rule and v1
    "n",
    "average_r",
    "average_r_range",
    "win",
    "ended_by",
    "half_closed_percent",
    "median_minutes",
    "deepest_run_down_r",
    "longest_losing_run",
}


def test_every_main_figure_is_given_again_without_the_gap_affected_signals() -> None:
    targets = {"v1": (D(105), None), "A": (D(105), D(102)), "B": (D(104), None)}
    win = minutes(ENTRY, (101.5, 102, 101.5, 102), CALM, CALM, (102, 106, 101.5, 105))
    loss = minutes(ENTRY, CALM, CALM, (101, 101.5, 98, 99))
    rows = []
    for i in range(6):  # SYNTHETIC: four clean signals, two tracked over a gap
        signal = sig(closed_at=T0 + i * H, entry_at=T0 + i * H + M)
        path = [
            replace(b, open_time=b.open_time + i * H) for b in (win if i % 2 else loss)
        ]
        if i >= 4:
            path = [b for b in path if b.open_time != T0 + i * H + 3 * M]
        rows.append(run.row_for(Minutes(path), signal, targets))
    assert [row.skipped for row in rows] == [0, 0, 0, 0, 1, 1]
    notes = run.side_notes(rows, ["v1", "A", "B"])
    assert notes["signals_with_skipped_minutes"] == 2
    clean = notes["without_skipped_minutes"]
    for name in ("v1", "A", "B"):
        assert set(clean[name]) >= MAIN_FIGURES, name
        assert clean[name] == run.brief(rows[:4], name)
        assert clean[name]["n"] == 4 and clean[name]["win"]["percent"] == "50.0"
        assert set(clean[name]["ended_by"]) == {"target", "stop", "time_exit"}
        assert clean[name]["longest_losing_run"] == 1
    assert clean["v1"]["ended_by"] == {
        "target": "50.0",
        "stop": "50.0",
        "time_exit": "0.0",
    }
    assert (
        clean["v1"]["median_minutes"] == 3
        and clean["v1"]["average_r_range"] is not None
    )
    assert "average_d" not in clean["v1"]
    assert clean["B"]["average_d"] == run.num(
        st.mean([row.r("B") - row.r("v1") for row in rows[:4]])
    )
    assert len(clean["B"]["average_d_range"]) == 2
    # The same full set for the entries-past-target exclusion.
    for name in ("A", "B"):
        assert set(notes["entry_past_target"][name]["without_them"]) >= MAIN_FIGURES
    words = "\n".join(run.notes_markdown(notes))
    assert (
        "### Every main figure again, without the signals with skipped minutes" in words
    )
    for column in ("wins", "by target", "by stop", "by time", "median time in trade"):
        assert column in words
    assert "deepest run-down" in words and "longest losing run" in words


# ---- a 1m row that fails the candle check (clarification of 2026-12-22) -------------

FAILED_AT = T0 + 2 * M  # SYNTHETIC: the minute after the first signal's entry


def failed_market(
    minutes_failing: Sequence[datetime] = (FAILED_AT,),
) -> dict[str, list[Bar]]:
    """SYNTHETIC ``market()`` in which some 1m rows are published with more
    taker-buy volume than volume. Every 15m, 1h and 4h row is itself fine."""
    bars = dict(market())
    bad = set(minutes_failing)
    bars["1m"] = [
        replace(b, taker_buy=b.volume + 1) if b.open_time in bad else b
        for b in bars["1m"]
    ]
    return bars


def served_market(bars: dict[str, list[Bar]]) -> dict[str, bytes]:
    served: dict[str, bytes] = {}
    for interval in st.INTERVALS:
        body = zipped("BTCUSDT", interval, "2026-12", bars[interval])
        url = f"{st.ARCHIVE}/BTCUSDT/{interval}/BTCUSDT-{interval}-2026-12.zip"
        served[url] = body
        served[url + ".CHECKSUM"] = hashlib.sha256(body).hexdigest().encode()
    return served


@pytest.fixture(scope="module")
def failed_row(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict, dict]:
    """The SYNTHETIC archive with one failed 1m row, fetched and counted once."""
    root = tmp_path_factory.mktemp("failed-row")
    with pytest.MonkeyPatch.context() as patch:
        shrink(patch)
        patch.setattr(st, "MIN_TRIGGERED", 0)
        data, out = root / "data", root / "out"
        report = run.run_fetch(
            data, out, COMMIT, served_market(failed_market()).get, lambda: TICKS
        )
        counts = run.run_counts(data, out, COMMIT)
    return root, report, counts


def test_a_failed_1m_row_is_listed_and_does_not_stop_the_study(
    small, failed_row
) -> None:
    root, report, _ = failed_row
    assert report["status"] == "OK" and report["problems"] == []
    assert report["failed_rows"] == {
        "BTCUSDT": [
            {
                "at": FAILED_AT.isoformat(),
                "file": "BTCUSDT-1m-2026-12.zip",
                "check": "taker-buy volume is above the volume",
                "open": "105",
                "high": "111",
                "low": "100",
                "close": "105",
                "volume": "10",
                "taker_buy_volume": "11",
            }
        ]
    }
    assert report["failed_row_shares"]["BTCUSDT"] == {
        "failed": 1,
        "rows_1m": 44_640,
        "over_the_cap": False,
    }
    # The 15m, 1h and 4h candles that hold the minute are treated as missing.
    assert report["candles_treated_as_missing_for_a_failed_row"] == {
        "BTCUSDT": {"15m": 1, "1h": 1, "4h": 1}
    }
    assert report["candles_checked"] == 31 * (1440 + 96 + 24 + 6) - 4
    assert report["missing_candles"] == 0  # not an exchange gap: listed apart
    assert json.loads((root / "data" / "failed-rows.json").read_text("utf-8")) == {
        "BTCUSDT": [FAILED_AT.isoformat()]
    }
    words = (root / "out" / "signal-targets-data.md").read_text("utf-8")
    assert "**Status: OK.**" in words and "UNAVAILABLE" not in words
    assert (
        "## 1m rows that fail the candle check (treated as missing; never repaired)"
        in words
    )
    assert (
        "| BTCUSDT | 2026-12-16 12:02 | BTCUSDT-1m-2026-12.zip | taker-buy volume is "
        "above the volume | 105 | 111 | 100 | 105 | 10 | 11 |"
    ) in words
    assert "| BTCUSDT | 1 | 44,640 | 1, 1, 1 |" in words
    assert st.FAILED_ROW_CAP == D("0.0001")
    text = (REPO / st.PROTOCOL_PATH).read_text("utf-8")
    assert "## Clarification, 2026-12-22: a 1m row that fails candle sanity" in text
    assert (
        "if more than 0.01†% of a coin's 1m rows fail, the study is UNAVAILABLE" in text
    )


def test_the_failed_minute_is_missing_in_every_timeframe_whatever_the_row_says(
    small, failed_row
) -> None:
    root, _, counts = failed_row
    archive = st.Archive(root / "data", "BTCUSDT")
    assert archive.failed == [FAILED_AT]
    minutes = archive.month("1m", "2026-12")
    assert len(minutes) == 44_639 and FAILED_AT not in {b.open_time for b in minutes}
    # The published 1h row for 12:00 is itself a possible candle, and is left out.
    published = {b.open_time: b for b in market()["1h"]}
    rules.check_bars([published[T0]], "1h")
    for interval, opened in (("15m", T0), ("1h", T0), ("4h", T0)):
        series = archive.series(interval)
        assert opened not in {b.open_time for b in series}, interval
        assert archive.removed[interval] == [opened]
        assert len(series) == len(market()[interval]) - 1
    # Closes not evaluated because of it, counted apart from exchange gaps.
    not_made = counts["not_made"]["BTCUSDT"]
    assert "CANDLE_MISSING" not in not_made and "GAP_IN_HISTORY" not in not_made
    assert not_made["FAILED_ROW_CANDLE"] == 3  # one close in each timeframe
    # Then the next 198 closes of each timeframe, as far as the month goes:
    # 198 on 15m, 198 on 1h, and all 92 that remain on 4h.
    assert not_made["FAILED_ROW_IN_HISTORY"] == 198 + 198 + 92
    assert counts["closes_not_evaluated_for_failed_rows"] == {
        "BTCUSDT": {"FAILED_ROW_CANDLE": 3, "FAILED_ROW_IN_HISTORY": 488}
    }
    assert counts["closes_not_evaluated_for_gaps"] == {"BTCUSDT": 0}
    assert counts["failed_rows"]["BTCUSDT"][0]["at"] == FAILED_AT.isoformat()
    # The first sweep closed before the failed minute and is a signal; the
    # second, 168 hours later, has the missing candle in its history.
    found = run.load_signals(root / "out", counts, "BTCUSDT")
    assert [s.closed_at for s in found if s.kind == "v1" and s.timeframe == "1h"] == [
        T0
    ]
    words = (root / "out" / "signal-targets-counts.md").read_text("utf-8")
    assert (
        "1 1m row(s) fail the candle check and are treated as missing; 491 candle closes"
        in words
    )
    assert (
        "BTCUSDT 2026-12-16 12:02 UTC (taker-buy volume is above the volume)" in words
    )
    assert "| FAILED_ROW_IN_HISTORY | 488 |" in words


def test_a_span_holding_the_failed_minute_gives_no_level_of_that_kind(
    small, failed_row
) -> None:
    root, _, _ = failed_row
    archive = st.Archive(root / "data", "BTCUSDT")
    levels = st.Levels(archive, archive.series("15m"))

    def kinds(*when: int) -> set[str]:
        opened = datetime(2026, 12, *when, tzinfo=UTC)
        return {name.rsplit("_", 1)[0] for name in levels.at(opened)}

    every = {"prior_day", "prior_week", "hours48"}
    assert kinds(16, 12) == every  # before the minute: nothing is touched
    # The 48 hours before hold the 12:00 15m candle from 12:15 on the 16th...
    assert kinds(16, 12, 15) == {"prior_day", "prior_week"}
    assert kinds(18, 12) == {"prior_day", "prior_week"}  # ...up to 12:00 on the 18th
    assert kinds(18, 12, 15) == every
    # The 16th is the prior day on the 17th: no prior-day level.
    assert kinds(17, 12) == {"prior_week"}
    assert kinds(19, 12) == every
    # The week of the 14th is the prior week from the 21st to the 27th.
    assert kinds(22, 12) == {"prior_day", "hours48"}
    assert kinds(28, 12) == every


def test_a_failed_minute_in_tracking_is_skipped_and_counted_on_the_outcome(
    small, failed_row
) -> None:
    root, _, counts = failed_row
    signal = next(
        s
        for s in run.load_signals(root / "out", counts, "BTCUSDT")
        if s.kind == "v1" and s.timeframe == "1h"
    )
    archive = st.Archive(root / "data", "BTCUSDT")
    path = list(archive.minutes_from(signal.closed_at + M, signal.latest_exit()))
    final = rules.track(signal.track_plan(), path)[-1]
    # Entered at 12:01; 12:02 is the failed row; the exit is found at 12:03.
    assert (final.reason, final.at, final.missing_minutes) == ("TARGET", T0 + 3 * M, 1)
    row = run.row_for(
        archive, signal, {"v1": (signal.target, None), "B": (D(107), None)}
    )
    assert (row.skipped, row.failed) == (1, 1)
    assert row.walks["v1"].exit_at == T0 + 3 * M and row.walks["B"].missing == 1
    notes = run.side_notes([row], ["v1", "B"])
    assert notes["signals_with_skipped_minutes"] == 1
    assert notes["signals_with_a_failed_row_minute"] == 1
    assert notes["without_skipped_minutes"]["B"] == {"n": 0}
    words = "\n".join(run.notes_markdown(notes))
    assert "include a 1m row that fails the candle check: **1**" in words
    # A signal tracked over an exchange gap only is not counted as a failed row.
    plain = run.row_for(
        Minutes(without(minutes(ENTRY, CALM, CALM, (102, 106, 101.5, 105)), 3)),
        sig(),
        {"v1": (D(105), None)},
    )
    assert (plain.skipped, plain.failed) == (1, 0)


def test_more_than_one_in_ten_thousand_failed_rows_stops_the_study(
    small, tmp_path
) -> None:
    # SYNTHETIC: 44,640 rows in the month; 0.01 % of them is 4.464.
    def fetch(count: int, name: str) -> dict[str, Any]:
        failing = [START + (1000 + 3000 * n) * M for n in range(count)]
        return run.run_fetch(
            tmp_path / name,
            tmp_path / f"{name}-out",
            COMMIT,
            served_market(failed_market(failing)).get,
            lambda: TICKS,
        )

    four = fetch(4, "four")
    assert (
        four["status"] == "OK" and four["failed_row_shares"]["BTCUSDT"]["failed"] == 4
    )
    five = fetch(5, "five")
    assert five["status"] == "UNAVAILABLE"
    assert five["problems"] == [
        "BTCUSDT: 5 of 44,640 1m rows fail the candle check, more than 0.01%"
    ]
    assert len(five["failed_rows"]["BTCUSDT"]) == 5  # still listed, every one
    with pytest.raises(st.TargetsError, match="UNAVAILABLE"):
        run.run_counts(tmp_path / "five", tmp_path / "five-out", COMMIT)
    # Each kind of failure is named.
    b = market()["1m"][0]
    assert (
        st.failed_check(replace(b, low=D(0)))
        == "low is not positive or is above the open or the close"
    )
    assert (
        st.failed_check(replace(b, low=b.open + 1))
        == "low is not positive or is above the open or the close"
    )
    assert (
        st.failed_check(replace(b, high=b.close - 1))
        == "high is below the open or the close"
    )
    assert st.failed_check(replace(b, taker_buy=D(-1))) == "a volume is negative"
    for broken in (
        replace(b, low=D(0)),
        replace(b, high=b.close - 1),
        replace(b, taker_buy=D(-1)),
    ):
        with pytest.raises(rules.PracticeDataError):
            rules.check_bars(
                [broken], "1m"
            )  # v1's own check decides; the name only describes


def test_what_still_stops_the_study_and_a_list_that_does_not_match(
    small, tmp_path, failed_row
) -> None:
    # A 15m row that fails the check itself is not covered by the rule.
    bars = failed_market()
    bars["15m"] = [
        replace(b, taker_buy=b.volume + 1) if b.open_time == T0 + H else b
        for b in bars["15m"]
    ]
    report = run.run_fetch(
        tmp_path / "q",
        tmp_path / "q-out",
        COMMIT,
        served_market(bars).get,
        lambda: TICKS,
    )
    assert report["status"] == "UNAVAILABLE"
    assert report["problems"] == [
        "BTCUSDT-15m-2026-12.zip: a 15m candle is not possible"
    ]
    # A later stage reads the fetch stage's list, and stops if the file shows otherwise.
    root, _, _ = failed_row
    data = tmp_path / "copy"
    shutil.copytree(root / "data", data)
    (data / "failed-rows.json").write_text(
        json.dumps({"BTCUSDT": []}), encoding="utf-8"
    )
    with pytest.raises(st.Unavailable, match="not the ones the fetch stage listed"):
        st.Archive(data, "BTCUSDT").month("1m", "2026-12")
    (data / "failed-rows.json").unlink()
    with pytest.raises(st.Unavailable, match="run the fetch stage again"):
        st.Archive(data, "BTCUSDT")
    # A data report from before this rule has no list: the counts stage asks for a new fetch.
    out = tmp_path / "out"
    shutil.copytree(root / "out", out)
    stored = json.loads((out / "signal-targets-data.json").read_text("utf-8"))
    del stored["failed_rows"]
    (out / "signal-targets-data.json").write_text(json.dumps(stored), encoding="utf-8")
    with pytest.raises(st.TargetsError, match="run fetch again"):
        run.run_counts(root / "data", out, COMMIT)


# ---- addendum 1: limit orders and cost bands (information only) -----------------------

TICK = D("0.01")
WAIT = (101.5, 101.8, 101.2, 101.5)  # SYNTHETIC: above the limit, below the target


def limit_entry(
    *rows: Sequence[Any], side: str = "LONG", **change: Any
) -> tuple[str, Any]:
    """SYNTHETIC minutes after v1's trigger minute (entry 101, stop 99, target 105)."""
    shown = [ENTRY, *rows] if side == "LONG" else flip([ENTRY, *rows])
    return st.maker_entry(sig(side, **change), minutes(*shown), TICK)


def test_the_addendum_is_pinned_and_its_numbers_are_its_numbers() -> None:
    text = (REPO / st.PROTOCOL_PATH).read_text("utf-8")
    assert st.addendum_sha256(text) == st.ADDENDUM_1_SHA256
    begin, end = st.ADDENDUM_1_MARKS
    block = text.split(begin)[1].split(end)[0]
    assert block.startswith("<!-- claude-question:signal-targets-addendum-1 -->")
    for words in (
        "at or below `E` − 1† tick",
        "inside the same 4-candle† window",
        "beyond the target by at least 1† tick",
        "| Maker (entry, targets) | 0.02†% fee, no slippage, every coin |",
        "**above 10% and up to 20%†**, and **above 20% and up to 30%†**",
        "at least 30† signals",
        "**No counted trial and no ledger row.**",
    ):
        assert words in block, words
    assert (st.MAKER_FEE, st.THROUGH_TICKS, st.BAND_CELL_MIN) == (D("0.0002"), 1, 30)
    assert st.BANDS == (
        ("10-20", D("0.10"), D("0.20")),
        ("20-30", D("0.20"), D("0.30")),
    )
    # A changed addendum is refused even if the file's own hash were re-pinned.
    with pytest.raises(st.TargetsError, match="addendum 1 is not in the protocol file"):
        st.addendum_sha256(text.replace(begin, ""))
    assert st.addendum_sha256(text.replace("0.02†%", "0.01†%")) != st.ADDENDUM_1_SHA256


def test_the_limit_fills_only_on_a_trade_through_after_the_trigger_minute() -> None:
    # One tick through the entry price: filled, in that minute.
    assert limit_entry((101.5, 101.8, 100.99, 101.5)) == ("FILLED", T0 + 2 * M)
    assert limit_entry(WAIT, WAIT, (101.5, 101.8, 100.5, 101.2)) == (
        "FILLED",
        T0 + 4 * M,
    )
    # A touch of the entry price alone does not fill.
    touches = [(101.5, 101.8, 101, 101.5)] * 70
    assert limit_entry(*touches) == ("EXPIRED", None)
    # The trigger minute itself never fills, even though it trades through.
    assert st.maker_entry(
        sig(), minutes((101, 101.5, 100.5, 101), *[WAIT] * 70), TICK
    ) == ("EXPIRED", None)
    # The short mirror.
    assert limit_entry((101.5, 101.8, 100.99, 101.5), side="SHORT") == (
        "FILLED",
        T0 + 2 * M,
    )
    assert limit_entry(*touches, side="SHORT") == ("EXPIRED", None)


def test_the_limit_must_fill_inside_v1s_four_candle_window() -> None:
    # 15m: the window closes an hour after the signal; the trigger minute is T0 + 1.
    through = (101.5, 101.8, 100.9, 101.5)
    assert limit_entry(*[WAIT] * 57, through) == ("FILLED", T0 + 59 * M)
    assert limit_entry(*[WAIT] * 58, through) == ("EXPIRED", None)
    # A minute that was not published is skipped; the window is by the clock.
    path = without(minutes(ENTRY, *[WAIT] * 57, through, through), 59)
    assert st.maker_entry(sig(), path, TICK) == ("EXPIRED", None)
    with pytest.raises(st.TargetsError, match="only a triggered signal"):
        st.maker_entry(sig(state="CANCELLED", entry_at=None, fill=None), [], TICK)


def test_price_at_the_target_before_the_fill_ran_without_us() -> None:
    # The minute opens at or beyond the v1 target: the open is known to come first.
    assert limit_entry((105, 106, 100.5, 105)) == ("RAN_WITHOUT_US", None)
    # It reaches the target without trading through the limit.
    assert limit_entry(WAIT, (101.5, 105, 101.2, 104)) == ("RAN_WITHOUT_US", None)
    # It opens below the target and trades through the limit: the fill (the
    # target reached in that minute earns nothing: only the stop can be hit).
    assert limit_entry((101.5, 106, 100.9, 105)) == ("FILLED", T0 + 2 * M)
    # In the trigger minute: the target reached, or the stop touched.
    ran = st.maker_entry(
        sig(), minutes((101, 105, 100.5, 104), (104, 104, 100, 101)), TICK
    )
    assert ran == ("RAN_WITHOUT_US", None)
    stopped = st.maker_entry(
        sig(), minutes((101, 101.5, 99, 100), (100, 101, 99.5, 100.5)), TICK
    )
    assert stopped == ("CANCELLED", None)
    # A timeframe candle closed through the level before the fill: cancelled.
    # SYNTHETIC: a cancel level just above the limit, so no trade-through comes first.
    low_close = (100.998, 101.5, 100.995, 100.996)
    rows = [WAIT] * 12 + [low_close] + [WAIT] * 5
    assert limit_entry(*rows, cancel_price=D("100.997")) == ("CANCELLED", None)
    assert limit_entry(*rows) == (
        "EXPIRED",
        None,
    )  # v1's level (98.5) was not closed through


def test_limit_targets_fill_only_on_a_trade_through_and_pay_the_maker_fee() -> None:
    signal = sig()  # filled at 101, risk 2, taker side 0.10 %
    touch = minutes(ENTRY, (101.5, 105, 101.5, 104), (104, 105.01, 103, 105))
    # Market-order model: the touch at 105 is the exit.
    taker = st.walk(signal, touch, D(105))
    assert (taker.exit_at, taker.parts) == (T0 + 2 * M, ((D(1), D(105)),))
    # Limit model: the touch does not fill; one tick through does, at the target.
    maker = st.walk(signal, touch, D(105), None, TICK)
    assert (maker.exit_at, maker.parts, maker.reason) == (
        T0 + 3 * M,
        ((D(1), D(105)),),
        "TARGET",
    )
    # Costs: 0.02 % on the entry and on the target fill; no slippage.
    assert maker.cost_share(signal, maker=True) == D("0.0002") * (101 + 105) / 2
    assert maker.r_maker(signal) == (4 - D("0.0002") * 206) / 2
    assert taker.cost_share(signal) == D("0.001") * 206 / 2
    assert taker.r_after_costs(signal) == 2 - taker.cost_share(signal)
    assert maker.r_maker(signal) - taker.r_after_costs(signal) == D("0.0008") * 206 / 2
    # A stop is a market order with v1's slippage, in both models.
    stopped = st.walk(
        signal, minutes(ENTRY, (101, 101.5, 98.5, 99)), D(105), None, TICK
    )
    assert (
        stopped.cost_share(signal, maker=True)
        == (D("0.0002") * 101 + D("0.001") * 99) / 2
    )
    assert stopped.r_maker(signal) == -1 - stopped.cost_share(signal, maker=True)
    # Rule A: the first target is a limit too; the stop moved to entry is a market order.
    path = minutes(
        ENTRY,
        (101.5, 102, 101.5, 102),
        (102, 102.01, 101.5, 102),
        (102, 102.5, 101, 101.5),
    )
    half = st.walk(signal, path, D(105), D(102), TICK)
    assert half.parts == (HALF, (D("0.5"), D(101))) and half.exit_at == T0 + 4 * M
    assert (
        half.cost_share(signal, maker=True)
        == (D("0.0002") * 101 + D("0.0002") * 51 + D("0.001") * D("50.5")) / 2
    )
    assert st.walk(signal, path, D(105), D(102)).exit_at == T0 + 4 * M
    assert st.walk(signal, path[:3] + path[3:], D(105), D(102)).half_closed
    # A time exit is a market order.
    calm = [(101.5, 101.8, 101.2, 101.5)] * (24 * 15 - 1)
    timed = st.walk(
        signal, minutes(ENTRY, *calm, (101.7, 101.9, 101.6, 101.8)), D(105), None, TICK
    )
    assert timed.reason == "TIME_EXIT"
    assert (
        timed.cost_share(signal, maker=True)
        == (D("0.0002") * 101 + D("0.001") * D("101.7")) / 2
    )


def test_one_signal_under_both_models_and_the_missed_trades() -> None:
    targets = run.rule_targets(sig(), D("1.0"), D("1.5"), TICK)  # B: 103, C: 104
    assert targets == {
        "v1": (D(105), None),
        "A": (D(105), D(103)),
        "B": (D(103), None),
        "C": (D(104), None),
    }
    # SYNTHETIC: price comes back through the entry, then runs through 105.
    back = minutes(
        ENTRY,
        WAIT,
        (101.5, 101.8, 100.9, 101.2),
        (101.2, 104.5, 101.1, 104),
        (104, 106, 103.5, 105.5),
    )
    filled = run.row_for(Minutes(back), sig(), targets, TICK)
    assert (
        filled.maker.status == "FILLED" and filled.maker.signal.entry_at == T0 + 3 * M
    )
    assert filled.maker.signal.fill == D(101)
    assert filled.maker.walks["B"].exit_at == T0 + 4 * M  # 104.5 trades through 103
    assert filled.maker.walks["C"].exit_at == T0 + 4 * M
    assert filled.maker.walks["v1"].exit_at == T0 + 5 * M  # 106 trades through 105
    assert filled.maker.r("v1") == (4 - D("0.0002") * 206) / 2
    assert filled.walks["v1"].exit_at == T0 + 5 * M and filled.maker.r("v1") > filled.r(
        "v1"
    )
    # SYNTHETIC: price runs straight to the target and never comes back.
    away = minutes(ENTRY, (101.5, 103.5, 101.4, 103), (103, 105.5, 102.8, 105))
    missed = run.row_for(Minutes(away), sig(), targets, TICK)
    assert (missed.maker.status, missed.maker.walks) == ("RAN_WITHOUT_US", None)
    assert missed.walks["v1"].reason == "TARGET"  # the market-order trade won
    # Without a tick the limit model is not run, and the figures say so.
    assert run.row_for(Minutes(back), sig(), targets).maker is None
    with pytest.raises(st.TargetsError, match="limit-order model was not run"):
        run.model_figures([run.row_for(Minutes(back), sig(), targets)])
    figures = run.model_figures([filled, missed], created=4)
    assert (figures["signals"], figures["triggered_percent"], figures["triggered"]) == (
        4,
        "50.0",
        2,
    )
    assert (figures["filled"], figures["not_filled_percent"]) == (1, "50.0")
    assert figures["not_filled"] == {
        "ran_without_us": "50.0",
        "cancelled": "0.0",
        "expired": "0.0",
    }
    v1 = figures["rules"]["v1"]
    assert v1["maker"]["n"] == 1 and v1["maker"]["average_r"] == run.num(
        filled.maker.r("v1")
    )
    assert v1["maker"]["average_r_per_signal_unfilled_as_zero"] == run.num(
        filled.maker.r("v1") / 2
    )
    assert v1["taker"]["n"] == 2 and v1["taker"]["win_percent"] == "100.0"
    assert (
        v1["taker"]["average_cost_percent_of_risk"] == "10.3"
    )  # 0.10 % x (101 + 105) / 2
    assert v1["maker"]["average_cost_percent_of_risk"] == "2.1"
    # The missed trade beside the filled one, under market orders.
    assert v1["missed_under_taker"]["average_r"] == run.num(missed.r("v1"))
    assert v1["filled_under_taker"]["average_r"] == run.num(filled.r("v1"))
    assert figures["reached_v1_target_under_taker_percent"] == {
        "missed": "100.0",
        "filled": "100.0",
    }
    assert set(figures["rules"]) == {"v1", "A", "B", "C"}
    assert run.model_figures([], created=0)["rules"]["v1"]["maker"] == {
        "n": 0,
        "average_r_per_signal_unfilled_as_zero": None,
        "average_cost_percent_of_risk": None,
    }
    words = "\n".join(
        run.addendum_markdown(
            {
                "note": run.ADDENDUM_NOTE,
                "trade_through_ticks": 1,
                "maker_fee_percent_per_side": "0.02",
                "study_list": figures,
                "bands": {},
            }
        )
    )
    assert (
        "Not filled: 50.0% (ran without us 50.0%, cancelled 0.0%, expired 0.0%)"
        in words
    )


def test_cost_bands_at_their_limits_and_v1s_cap_is_always_put_back() -> None:
    assert [
        st.band_of(D(x)) for x in ("0.10", "0.1001", "0.20", "0.2001", "0.30", "0.3001")
    ] == [
        None,
        "10-20",
        "10-20",
        "20-30",
        "20-30",
        None,
    ]
    assert rules.T["cost_share_max"] == D("0.10")
    with st.wider_cost_cap():
        assert rules.T["cost_share_max"] == D("0.30")
    assert rules.T["cost_share_max"] == D("0.10")
    with pytest.raises(RuntimeError), st.wider_cost_cap():
        raise RuntimeError("SYNTHETIC")
    assert rules.T["cost_share_max"] == D("0.10")


def band_market() -> dict[str, list[Bar]]:
    """SYNTHETIC ``market()`` whose two sweeps have small stops, so v1 skips
    both for cost: the first has costs of 11.5 % of risk, the second (with a
    nearer prior-day high, and a retest after its trigger) 21.2 %."""
    bars = dict(market())
    hourly = list(bars["1h"])
    first, second = ((noon - H - START) // H for noon in SWEEPS)
    hourly[first] = replace(hourly[first], low=D("99.8"))
    hourly[second] = replace(
        hourly[second],
        open=D("100.5"),
        high=D("100.5"),
        low=D("99.95"),
        close=D("100.4"),
    )
    bars["1h"] = hourly
    day = SWEEPS[1].replace(hour=0) - timedelta(days=1)
    special = {
        SWEEPS[1] + M: bar(
            100.4, 100.6, 100.3, 100.45, SWEEPS[1] + M, 10
        ),  # v1's trigger
        SWEEPS[1] + 2 * M: bar(
            100.45, 100.6, 100.2, 100.5, SWEEPS[1] + 2 * M, 10
        ),  # the retest
    }
    bars["1m"] = [
        special.get(b.open_time)
        or (
            replace(b, open=D(102), high=D("103.5"), close=D(102))
            if day <= b.open_time < day + timedelta(days=1)
            else b
        )
        for b in bars["1m"]
    ]
    return bars


@pytest.fixture(scope="module")
def banded(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict, dict]:
    """The SYNTHETIC band market fetched, counted and its band signals built once."""
    root = tmp_path_factory.mktemp("banded")
    with pytest.MonkeyPatch.context() as patch:
        shrink(patch)
        patch.setattr(st, "MIN_TRIGGERED", 0)
        data, out = root / "data", root / "out"
        run.run_fetch(
            data, out, COMMIT, served_market(band_market()).get, lambda: TICKS
        )
        counts = run.run_counts(data, out, COMMIT)
        bands = run.run_bands(data, out, COMMIT)
    return root, counts, bands


def test_band_signals_are_v1_plans_kept_apart_from_the_studys_list(
    small, banded
) -> None:
    root, counts, bands = banded
    # v1 skips both sweeps for cost: neither is in the study's list.
    assert counts["not_made"]["BTCUSDT"]["COST_OVER_LIMIT"] == 2
    main = run.load_signals(root / "out", counts, "BTCUSDT")
    assert not [s for s in main if s.timeframe == "1h" and s.kind == "v1"]
    assert not [s for s in main if s.kind.startswith("band")]
    first = run.band_signals(root / "out", "BTCUSDT", "development")
    second = run.band_signals(root / "out", "BTCUSDT", "sealed")
    (a,), (b,) = first, second
    assert (a.kind, a.setup, a.side, a.closed_at) == ("band 10-20", "S2", "LONG", T0)
    assert (a.entry, a.stop, a.target) == (D(101), D("99.6"), D("107.72"))
    assert D("0.10") < a.round_trip / (a.risk / a.entry) <= D("0.20")
    assert (b.kind, b.closed_at, b.state) == ("band 20-30", SWEEPS[1], "TRIGGERED")
    assert (b.entry, b.stop, b.target) == (D("100.5"), D("99.74"), D("102.48"))
    assert D("0.20") < b.round_trip / (b.risk / b.entry) <= D("0.30")
    # Every other v1 rule held: the target is between 1.5R and 5R.
    for s in (a, b):
        assert D("1.5") <= (s.target - s.entry) / s.risk <= 5
    assert rules.T["cost_share_max"] == D("0.10")
    # The report: counts only, no result of any trade.
    assert bands["bands"]["10-20"]["windows"]["development"]["created"] == 1
    assert bands["bands"]["10-20"]["windows"]["sealed"]["created"] == 0
    assert bands["bands"]["20-30"]["windows"]["sealed"] == {
        "created": 1,
        "triggered": 1,
        "by": {
            "setup": {"S2": {"created": 1, "triggered": 1}},
            "timeframe": {"1h": {"created": 1, "triggered": 1}},
            "coin": {"BTCUSDT": {"created": 1, "triggered": 1}},
            "year": {"2026": {"created": 1, "triggered": 1}},
        },
    }
    stored = (root / "out" / "signals" / "bands" / "BTCUSDT.json").read_text("utf-8")
    words = (root / "out" / "signal-targets-bands.md").read_text("utf-8")
    for word in ("net_r", "gross_r", '"TARGET"', "TIME_EXIT", "average"):
        assert word not in stored + words, word
    assert "**Costs above 20% and up to 30% of risk:**" in words
    assert "kept apart from the study's" in words


def test_a_band_signal_is_tracked_under_both_models(small, banded) -> None:
    root, _, _ = banded
    archive = st.Archive(root / "data", "BTCUSDT")
    (wide,) = run.band_signals(root / "out", "BTCUSDT", "development")
    (tight,) = run.band_signals(root / "out", "BTCUSDT", "sealed")
    d = {f"{s} {t}": "1.5" for s in rules.SETUPS for t in rules.TIMEFRAMES}

    def both(signal: st.Signal) -> run.Row:
        targets = run.rule_targets(
            signal, D("2.0"), D(d[f"{signal.setup} {signal.timeframe}"]), TICK
        )
        return run.row_for(
            archive, signal, targets, TICK
        )  # v1's tracker is checked inside

    one, two = both(wide), both(tight)
    # The first: the trigger minute itself runs to the target; the limit never rests.
    assert one.maker.status == "RAN_WITHOUT_US" and one.walks["v1"].reason == "TARGET"
    # The second: triggered at 12:01, the limit filled at 12:02 at the entry price.
    assert (tight.entry_at, tight.fill) == (SWEEPS[1] + M, D("100.5"))
    assert (two.maker.status, two.maker.signal.entry_at) == (
        "FILLED",
        SWEEPS[1] + 2 * M,
    )
    assert two.maker.walks["v1"].parts == ((D(1), D("102.48")),)
    # Same prices in both models here; only the costs differ.
    assert two.walks["v1"].parts == two.maker.walks["v1"].parts
    assert (
        two.walks["v1"].cost_share(tight)
        == D("0.0008") * (D("100.5") + D("102.48")) / tight.risk
    )
    assert (
        two.maker.walks["v1"].cost_share(tight, maker=True)
        == D("0.0002") * (D("100.5") + D("102.48")) / tight.risk
    )
    assert round(two.maker.r("v1") - two.r("v1"), 20) == round(
        D("0.0006") * (D("100.5") + D("102.48")) / tight.risk, 20
    )
    figures = run.band_figures([two], [tight])
    assert (figures["signals"], figures["triggered"], figures["filled"]) == (1, 1, 1)
    assert figures["rules"]["v1"]["taker"]["average_cost_percent_of_risk"] == "21.4"
    assert figures["rules"]["v1"]["maker"]["average_cost_percent_of_risk"] == "5.3"
    # A cell with fewer than 30 signals reads "too few".
    assert figures["by_setup_and_timeframe"]["S2 1h"] == {"n": 1, "too_few": True}
    many = run.band_figures([two] * 30, [tight] * 30)
    assert many["by_setup_and_timeframe"]["S2 1h"]["rules"]["v1"]["maker"]["n"] == 30
    assert many["by_setup_and_timeframe"]["S1 15m"] == {"n": 0, "too_few": True}
    words = "\n".join(
        run.addendum_markdown(
            {
                "note": run.ADDENDUM_NOTE,
                "trade_through_ticks": 1,
                "maker_fee_percent_per_side": "0.02",
                "study_list": run.model_figures([], 0),
                "bands": {"20-30": figures},
            }
        )
    )
    assert (
        "#### Costs 20-30% of risk" in words
        and "| S2 1h | all | too few (n=1) |" in words
    )


# ---- the stages -----------------------------------------------------------------------


def test_the_stages_run_in_order_and_the_sealed_test_is_read_once(
    small, tmp_path, published, prepared
) -> None:
    data, out, _ = fetched(tmp_path, published)
    with pytest.raises(st.TargetsError, match="counts report"):
        run.run_development(data, out, COMMIT)
    data, out = copied(prepared, tmp_path)

    # Step 1: counts. No outcome is computed or kept.
    counts = run.run_counts(data, out, COMMIT)
    assert counts["status"] == "OK"
    for window in ("development", "sealed"):
        assert counts["windows"][window]["by"]["timeframe"]["1h"] == {
            "created": 1,
            "triggered": 1,
        }
        assert counts["windows"][window]["by"]["setup"]["S2"]["triggered"] >= 1
    stored = json.loads((out / "signals" / "BTCUSDT.json").read_text("utf-8"))
    assert set(stored["signals"][0]) == set(sig().to_json())
    text = (
        json.dumps(stored)
        + json.dumps(counts)
        + (out / "signal-targets-counts.md").read_text("utf-8")
    )
    for word in (
        "net_r",
        "gross_r",
        "exit",
        '"TARGET"',
        "TIME_EXIT",
        'STOP"',
        "average",
    ):
        assert word not in text, word
    assert "the study goes on" in (out / "signal-targets-counts.md").read_text("utf-8")
    # Run again: the stored list is reused, byte for byte.
    assert run.run_counts(data, out, COMMIT)["signal_files"] == counts["signal_files"]

    # Addendum 1: the band signals come first; development refuses without them.
    with pytest.raises(st.TargetsError, match="bands report"):
        run.run_development(data, out, COMMIT)
    before = {p.name: p.read_bytes() for p in (out / "signals").glob("*.json")}
    bands = with_bands(data, out)
    assert (
        bands["status"] == "OK" and bands["addendum_1_sha256"] == st.ADDENDUM_1_SHA256
    )
    assert set(bands["bands"]) == {"10-20", "20-30"}
    # The study's own signal files and counts report are not touched by it.
    assert {p.name: p.read_bytes() for p in (out / "signals").glob("*.json")} == before
    assert run.run_counts(data, out, COMMIT)["signal_files"] == counts["signal_files"]
    assert (out / "signals" / "bands" / "BTCUSDT.json").is_file()

    # Step 2: development, with no candle of the sealed window.
    read: list[datetime] = []
    real = st.Archive.minutes_from

    def watched(self: st.Archive, start: datetime, end: datetime):
        for candle in real(self, start, end):
            read.append(candle.open_time)
            yield candle

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(st.Archive, "minutes_from", watched)
        development = run.run_development(data, out, COMMIT)
    assert read and max(read) < datetime(2026, 12, 21, tzinfo=UTC)
    n = development["signals"]
    assert n == counts["windows"]["development"]["triggered"]
    assert set(development["rules"]) == {
        "v1",
        "A",
        *map(run.b_name, st.B_OPTIONS),
        *map(run.c_name, st.C_OPTIONS),
    }
    assert all(m["n"] == n for m in development["rules"].values())
    # Every C option gives the same result here: the tie goes to the nearest.
    assert (
        len(
            {
                m["average_r"]
                for name, m in development["rules"].items()
                if name.startswith("C")
            }
        )
        == 1
    )
    assert development["chosen"]["percentile"] == 30
    best = max(
        st.B_OPTIONS, key=lambda k: D(development["rules"][run.b_name(k)]["average_r"])
    )
    assert development["chosen"]["k"] == str(best)
    assert all(cell["from"] == "all" for cell in development["chosen"]["d"].values())
    notes = development["gaps_and_entries_past_target"]
    assert notes["signals_with_skipped_minutes"] == 0
    # SYNTHETIC: filled at 105, past A's first target (104.2) and B's at k = 1.0 (103).
    assert notes["entry_past_target"]["A"]["signals"] == n
    assert notes["entry_past_target"][run.b_name(st.B_OPTIONS[0])]["without_them"] == {
        "n": 0
    }
    assert notes["entry_past_target"][run.b_name(st.B_OPTIONS[-1])]["signals"] == 0
    assert "v1" not in notes["entry_past_target"]
    words = (out / "signal-targets-development.md").read_text("utf-8")
    assert "## Gaps and entries past a target" in words
    assert words.index("## In plain words") < words.index("| rule |")
    assert "This is not a verdict" in words and "in past data" in words
    assert "too few (n=" in words

    # Addendum 1 is in the report, after the choice and with no part in it.
    extra = development["addendum_1"]
    assert extra["sha256"] == st.ADDENDUM_1_SHA256 and extra["k"] == str(best)
    assert (extra["maker_fee_percent_per_side"], extra["trade_through_ticks"]) == (
        "0.02",
        1,
    )
    study = extra["study_list"]
    assert study["triggered"] == n and set(study["rules"]) == {"v1", "A", "B", "C"}
    # The market-order figures in it are the study's own.
    assert (
        study["rules"]["v1"]["taker"]["average_r"]
        == development["rules"]["v1"]["average_r"]
    )
    assert (
        study["rules"]["B"]["taker"]["average_r"]
        == (development["rules"][run.b_name(best)]["average_r"])
    )
    assert study["filled"] + round(D(study["not_filled_percent"]) * n / 100) == n
    assert set(extra["bands"]) == {"10-20", "20-30"}
    assert (
        "## Addendum 1: limit orders and wider cost bands (information only)" in words
    )
    assert "Were the missed trades the winners?" in words

    # Step 3: freeze. Step 4 needs it, the posted sha256 and the same commit.
    with pytest.raises(st.TargetsError, match="freeze"):
        run.run_sealed(data, out, COMMIT, "0" * 64)
    record, posted = run.run_freeze(data, out, COMMIT)
    assert (
        posted
        == hashlib.sha256((out / "signal-targets-freeze.json").read_bytes()).hexdigest()
    )
    assert (record["k"], record["percentile"]) == (str(best), 30)
    assert (
        record["code_commit"] == COMMIT
        and record["protocol_sha256"] == st.PROTOCOL_SHA256
    )
    assert set(record["d"]) == {
        f"{s} {t}" for s in rules.SETUPS for t in rules.TIMEFRAMES
    }
    assert record["addendum_1_sha256"] == st.ADDENDUM_1_SHA256  # carried in the freeze
    assert run.run_freeze(data, out, COMMIT)[1] == posted  # the same record again
    # A freeze record without the addendum's hash is refused by the sealed stage.
    frozen = (out / "signal-targets-freeze.json").read_bytes()
    older = {k: v for k, v in record.items() if k != "addendum_1_sha256"}
    older_sha = run.write_json(out / "signal-targets-freeze.json", older)
    with pytest.raises(st.TargetsError, match="does not carry addendum 1's hash"):
        run.run_sealed(data, out, COMMIT, older_sha)
    (out / "signal-targets-freeze.json").write_bytes(frozen)
    with pytest.raises(st.TargetsError, match="different freeze record"):
        run.run_freeze(data, out, "b" * 40)
    with pytest.raises(st.TargetsError, match="not the one whose sha256 was posted"):
        run.run_sealed(data, out, COMMIT, "0" * 64)
    with pytest.raises(st.TargetsError, match="not the commit that was frozen"):
        run.run_sealed(data, out, "b" * 40, posted)
    assert not (out / run.MARKER).exists()  # a refusal reads nothing

    # Step 4: once.
    sealed = run.run_sealed(data, out, COMMIT, posted)
    assert sealed["signals"] == counts["windows"]["sealed"]["triggered"]
    assert set(sealed["verdicts"]) == {"A", "B", "C"}
    for rule, found in sealed["verdicts"].items():
        assert found["verdict"] in ("BETTER", "NOT_WORSE", "NOT_SHOWN"), rule
        assert found["signals"] == sealed["signals"]
    assert "Not changed by this run" in sealed["ledger_note"]
    # Addendum 1 in the same single read; the verdicts do not use it.
    more = sealed["addendum_1"]
    assert more["study_list"]["triggered"] == sealed["signals"]
    assert (
        more["study_list"]["rules"]["v1"]["taker"]["average_r"]
        == sealed["rules"]["v1"]["average_r"]
    )
    assert set(more["bands"]) == {"10-20", "20-30"} and more["k"] == sealed["k"]
    assert "addendum" not in json.dumps(sealed["verdicts"]).lower()
    assert set(sealed["gaps_and_entries_past_target"]["entry_past_target"]) == {
        "A",
        "B",
        "C",
    }
    assert (
        sealed["gaps_and_entries_past_target"]["without_skipped_minutes"]["A"]["n"]
        == sealed["signals"]
    )
    # Every main figure, per rule and v1, without the gap-affected signals:
    # in the sealed report and in the development report.
    for report, names in (
        (sealed, ["v1", "A", "B", "C"]),
        (development, list(development["rules"])),
    ):
        again = report["gaps_and_entries_past_target"]["without_skipped_minutes"]
        assert list(again) == names
        for name in names:
            assert set(again[name]) >= MAIN_FIGURES, name
            assert ("average_d" in again[name]) == (name != "v1")
            # No signal here has a skipped minute, so they are the main table's.
            assert {k: again[name][k] for k in MAIN_FIGURES} == report["rules"][name]
    sealed_words = (out / "signal-targets-sealed.md").read_text("utf-8")
    assert (
        "### Every main figure again, without the signals with skipped minutes"
        in sealed_words
    )
    words = (out / "signal-targets-sealed.md").read_text("utf-8")
    assert words.index("## In plain words") < words.index("## Verdict per rule")
    assert "too few to judge" in words and "Practice — not validated" in words
    # Each stage also writes every signal's v1 result, for studies that reuse it.
    for report, stage in ((development, "development"), (sealed, "sealed")):
        kept = out / f"signal-targets-v1-outcomes-{stage}.json"
        assert (
            report["v1_outcomes_sha256"]
            == hashlib.sha256(kept.read_bytes()).hexdigest()
        )
        stored_rows = json.loads(kept.read_text("utf-8"))
        assert stored_rows["window"] == stage and stored_rows["code_commit"] == COMMIT
        assert len(stored_rows["signals"]) == report["signals"]
        one = next(r for r in stored_rows["signals"] if r["timeframe"] == "1h")
        assert set(one) == {
            "coin",
            "timeframe",
            "setup",
            "side",
            "closed_at",
            "entry_at",
            "r",
            "r_1_5x",
            "skipped_minutes",
        }
        assert D(one["r"]) > D(one["r_1_5x"]) and one["skipped_minutes"] == 0
        assert (
            run.num(st.mean([D(r["r"]) for r in stored_rows["signals"]]))
            == (report["rules"]["v1"]["average_r"])
        )
    with pytest.raises(st.TargetsError, match="read once"):
        run.run_sealed(data, out, COMMIT, posted)
    with pytest.raises(st.TargetsError, match="already been started"):
        run.run_freeze(data, out, COMMIT)


def test_the_outcome_numbers_are_v1s_tracker_and_the_rule_arithmetic(
    small, prepared
) -> None:
    data, found, _ = counted(prepared)
    signal = next(s for s in found if s.kind == "v1" and s.timeframe == "1h")
    assert (signal.entry, signal.stop, signal.target) == (
        D(101),
        D("97.8"),
        D("107.72"),
    )
    archive = st.Archive(data, "BTCUSDT")
    path = list(archive.minutes_from(signal.closed_at + M, signal.latest_exit()))
    v1 = rules.track(signal.track_plan(), path)[-1]
    # SYNTHETIC: filled at 105, and the next minute's high (111) meets any target.
    assert (v1.reason, v1.price) == ("TARGET", D("107.72"))
    assert v1.net_r == (D("2.72") - D("0.0008") * (105 + D("107.72"))) / D("3.2")
    walks = run.walks_for(
        archive, signal, {"v1": (signal.target, None), "B": (D(107), None)}
    )
    row = run.Row(signal, walks)
    assert row.r("v1") == v1.net_r
    assert row.r("B") == (D(2) - D("0.0008") * 212) / D("3.2")
    assert row.r("v1", D("1.5")) == (D("2.72") - D("0.0012") * (105 + D("107.72"))) / D(
        "3.2"
    )
    # Section 5's measures for this one SYNTHETIC trade.
    found_measures = run.measures([row], "B")
    assert found_measures["n"] == 1 and found_measures["win"]["percent"] == "100.0"
    assert found_measures["ended_by"] == {
        "target": "100.0",
        "stop": "0.0",
        "time_exit": "0.0",
    }
    assert (found_measures["median_minutes"], found_measures["longest_losing_run"]) == (
        1,
        0,
    )
    assert (
        found_measures["average_r"] == "0.5720"
        and found_measures["average_r_range"] is None
    )


def test_too_few_signals_stops_the_study_as_underpowered(
    small, tmp_path, prepared, monkeypatch
) -> None:
    data, out = copied(prepared, tmp_path)
    monkeypatch.setattr(st, "MIN_TRIGGERED", 300)
    counts = run.run_counts(data, out, COMMIT)
    assert counts["status"] == "UNDERPOWERED"
    assert "stops here as UNDERPOWERED" in (out / "signal-targets-counts.md").read_text(
        "utf-8"
    )
    with pytest.raises(st.TargetsError, match="UNDERPOWERED"):
        run.run_development(data, out, COMMIT)
    with pytest.raises(st.TargetsError):
        run.run_freeze(data, out, COMMIT)


def test_the_reach_table_counts_levels_reached_before_the_stop() -> None:
    way = (("prior_day_poc", D("101.5")), ("prior_day_vah", D(104)))
    rows = []
    for i in range(30):  # SYNTHETIC: 20 paths reach 103 and stop, 10 reach 105
        signal = sig(in_the_way=way, closed_at=T0 + i * H, entry_at=T0 + i * H + M)
        high = 103 if i < 20 else 105
        path = minutes(
            ENTRY, (101, high, 100.5, 101), (101, 101, 98, 99), start=signal.entry_at
        )
        rows.append(run.Row(signal, {"free": st.walk(signal, path, None)}))
    table = run.reach_table(rows)["S1 15m"]
    assert table["prior_day_poc (in the way)"]["all"]["percent"] == "100.0"
    assert table["prior_day_poc (in the way)"]["0-0.5R"]["n"] == 30
    assert table["prior_day_vah (in the way)"]["1.5-2R"]["percent"] == "33.3"
    assert table["prior_day_high (v1 target)"]["2-3R"]["percent"] == "33.3"
    assert set(table["prior_day_high (v1 target)"]) == {"all", "2-3R"}
    assert run.reach_table(rows[:29])["S1 15m"]["prior_day_vah (in the way)"][
        "all"
    ] == {"n": 29, "too_few": True}
    assert [run.bucket(D(x)) for x in ("0", "0.5", "1.49", "3", "5", "5.01")] == [
        "0-0.5R",
        "0.5-1R",
        "1-1.5R",
        "3-5R",
        "3-5R",
        None,
    ]


def test_no_order_path_key_or_ledger_write_in_the_study() -> None:
    for name in ("signal_targets.py", "signal_targets_run.py"):
        text = (REPO / "apps/api/src/trading_platform_api/research" / name).read_text(
            "utf-8"
        )
        for word in (
            "api_key",
            "apiKey",
            "secret",
            "X-MBX",
            "/order",
            "trial_ledger",
            "trial-ledger",
        ):
            assert word.lower() not in text.lower().replace("allowlist secret", ""), (
                name,
                word,
            )
