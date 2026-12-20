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
        data, out = tmp_path / str(len(list(tmp_path.iterdir()))), tmp_path / "out"
        report = run.run_fetch(data, out, COMMIT, broken.get, lambda: TICKS)
        assert report["status"] == "UNAVAILABLE"
        assert "BTCUSDT-1h-2026-12.zip" in report["problems"][0]
        with pytest.raises(st.TargetsError, match="UNAVAILABLE"):
            run.run_counts(data, out, COMMIT)


def test_a_gap_an_impossible_candle_or_a_changed_file_is_unavailable(
    small, tmp_path, published
) -> None:
    bars = market()["1h"]
    low_above_high = replace(bars[50], low=D(200))
    for name, changed in (
        ("gap", bars[:300] + bars[301:]),
        ("impossible", [*bars[:50], low_above_high, *bars[51:]]),
        ("short", bars[:-1]),
    ):
        body = zipped("BTCUSDT", "1h", "2026-12", changed)
        url = next(u for u in published if u.endswith("-1h-2026-12.zip"))
        served = {
            **published,
            url: body,
            url + ".CHECKSUM": hashlib.sha256(body).hexdigest().encode(),
        }
        data, out = tmp_path / name, tmp_path / f"{name}-out"
        report = run.run_fetch(data, out, COMMIT, served.get, lambda: TICKS)
        assert report["status"] == "UNAVAILABLE", name
        assert report["problems"] and "BTCUSDT-1h-2026-12.zip" in report["problems"][0]
        assert "UNAVAILABLE" in (out / "signal-targets-data.md").read_text("utf-8")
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
                kept, Source(market()), clock=lambda now=now: now, coins=("BTCUSDT",)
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
    words = (out / "signal-targets-development.md").read_text("utf-8")
    assert words.index("## In plain words") < words.index("| rule |")
    assert "This is not a verdict" in words and "in past data" in words
    assert "too few (n=" in words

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
    assert run.run_freeze(data, out, COMMIT)[1] == posted  # the same record again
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
    words = (out / "signal-targets-sealed.md").read_text("utf-8")
    assert words.index("## In plain words") < words.index("## Verdict per rule")
    assert "too few to judge" in words and "Practice — not validated" in words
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
