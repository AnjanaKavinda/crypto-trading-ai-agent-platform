"""l2-free-pilot-v1, stage 1 (#516): the detectors, the views, the checks and the run.

Every book, trade and size here is SYNTHETIC and the vendor is a function: nothing
reaches Tardis.dev and no figure is real.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import random
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from trading_platform_api.research import l2_book as lb
from trading_platform_api.research import l2_day as ld
from trading_platform_api.research import l2_detect as de
from trading_platform_api.research import l2_pilot0 as stage0
from trading_platform_api.research import l2_pilot1 as l1
from trading_platform_api.research import l2_plain as lp
from trading_platform_api.research import l2_report as lr
from trading_platform_api.research import long_run
from trading_platform_api.research.read_only_report import ReadOnlyError

REPO = Path(__file__).resolve().parents[2]
COMMIT = "e" * 40
DAY = date(2026, 10, 1)
COIN = "BTCUSDT"
ZERO = int(datetime(2026, 10, 1, tzinfo=UTC).timestamp()) * 10**6

# ---- a SYNTHETIC day, written for the ask side and mirrored for the bid side -----------
# Mid 10,000 and one level at every whole price: 25 levels a side lie within 0.25 %.

Rows = list[tuple[str, float, float]]  # "ask" or "bid", price, size
Step = tuple[float, Rows]  # milliseconds, rows; the first is the snapshot
Trades = list[tuple[float, str, float, float]]  # milliseconds, taker side, price, size


def opening(ask: dict[int, float] | None = None, levels: int = 40) -> Rows:
    """Every level holds 1, except those given."""
    held = {10001 + n: 1.0 for n in range(levels)} | (ask or {})
    return [
        *(("ask", price, size) for price, size in held.items()),
        *(("bid", 9999 - n, 1.0) for n in range(levels)),
    ]


def mirrored(steps: list[Step], trades: Trades) -> tuple[list[Step], Trades]:
    other = {"ask": "bid", "bid": "ask", "buy": "sell", "sell": "buy"}
    return (
        [(ms, [(other[s], 20000 - p, q) for s, p, q in rows]) for ms, rows in steps],
        [(ms, other[side], 20000 - p, q) for ms, side, p, q in trades],
    )


def write_files(
    folder: Path, steps: list[Step], trades: Trades, snapshots: tuple[int, ...] = (0,)
) -> dict[str, Path]:
    lines = [stage0.COLUMNS[stage0.BOOK]]
    for number, (ms, rows) in enumerate(steps):
        at, flag = ZERO + round(ms * 1000), "true" if number in snapshots else "false"
        lines += [
            f"binance-futures,{COIN},{at},{at + 5},{flag},{side},{price},{size}"
            for side, price, size in rows
        ]
    more = [stage0.COLUMNS[stage0.TRADES]]
    for number, (ms, side, price, size) in enumerate(trades):
        at = ZERO + round(ms * 1000)
        more.append(
            f"binance-futures,{COIN},{at},{at + 5},{number},{side},{price},{size}"
        )
    folder.mkdir(parents=True, exist_ok=True)
    files = {kind: folder / f"{kind}.csv.gz" for kind in stage0.KINDS}
    for kind, text in zip(stage0.KINDS, (lines, more), strict=True):
        files[kind].write_bytes(
            gzip.compress(("\n".join(text) + "\n").encode(), mtime=0)
        )
    return files


def process(files: dict[str, Path]) -> ld.DayResult:
    book, trades = (lb.Source(files[k], k, COIN, DAY) for k in stage0.KINDS)
    return ld.process(book, trades, lambda: None)


@pytest.fixture(params=["ask", "bid"])
def day(request: Any, tmp_path: Path) -> Callable[..., ld.DayResult]:
    def make(
        steps: list[Step], trades: Trades, snapshots: tuple[int, ...] = (0,)
    ) -> ld.DayResult:
        # Something after the last step, so that the book is known a while longer.
        steps = [*steps, (steps[-1][0] + 5000, [("bid", 9970, 2.0)])]
        if request.param == "bid":
            steps, trades = mirrored(steps, trades)
        found = process(write_files(tmp_path, steps, trades, snapshots))
        for run in found.counts["events"].values():
            for sides in run.values():
                other = "bid" if request.param == "ask" else "ask"
                assert sides[other] == 0  # never on the other side
        return found

    return make


def events(found: ld.DayResult, detector: str, run: str = "main") -> int:
    return sum(found.counts["events"][detector][run].values())


# ---- detector A -------------------------------------------------------------------------


def absorbed(
    count: int = 20, size: float = 0.25, last: float = 30_000, shown: float = 10.0
) -> tuple[list[Step], Trades]:
    """The best ask shows ``shown`` (the typical size is 1) from 1 second on."""
    steps: list[Step] = [(0, opening()), (1000, [("ask", 10001, shown)])]
    times = [2000 + 100 * n for n in range(count - 1)] + [last]
    return [*steps, (70_000, [("bid", 9980, 2.0)])], [
        (ms, "buy", 10001, size) for ms in times
    ]


def test_absorption_fires_once(day: Any) -> None:
    found = day(*absorbed())
    assert events(found, "A") == 1
    assert events(found, "A", "plus_100ms") == events(found, "A", "minus_100ms") == 1
    assert (events(found, "A", "large_5x"), events(found, "A", "large_20x")) == (1, 0)
    assert events(found, "B") == events(found, "C") == 0


@pytest.mark.parametrize(
    "change",
    [
        {"count": 19, "size": 0.5},  # one trade short
        {"size": 0.249},  # 4.98 traded of the 5 needed
        {"last": 61_000.001},  # the twentieth comes 60.000001 s after t0
        {"shown": 9.99},  # not large
    ],
)
def test_absorption_near_misses(day: Any, change: dict[str, Any]) -> None:
    assert events(day(*absorbed(**change)), "A") == 0


def test_absorption_counts_to_the_last_microsecond_of_its_window(day: Any) -> None:
    assert events(day(*absorbed(last=61_000)), "A") == 1


def test_absorption_ends_when_the_price_stops_being_the_best(day: Any) -> None:
    steps, trades = absorbed()
    better: Step = (10_000, [("ask", 10000.5, 1.0)])
    gone: Step = (10_050, [("ask", 10000.5, 0)])
    # A new window opens at 10.05 s, with one trade left in it.
    assert events(day([*steps[:2], better, gone, steps[2]], trades), "A") == 0


def test_a_new_window_starts_after_sixty_quiet_seconds(day: Any) -> None:
    steps, trades = absorbed()
    later = [(ms + 60_000, *rest) for ms, *rest in trades]
    assert events(day([*steps[:2], (130_000, steps[2][1])], later), "A") == 1


# ---- detector B -------------------------------------------------------------------------


def refilled(
    rises: int = 3, traded: float = 1.0, wait: float = 500, gap: float = 1000
) -> tuple[list[Step], Trades]:
    """The best ask shows 1; each trade takes from it and it comes back to 1."""
    steps: list[Step] = [(0, opening())]
    trades: Trades = []
    for n in range(rises):
        at = 2000 + n * (gap + wait)
        trades.append((at, "buy", 10001, traded))
        steps += [
            (at + 1, [("ask", 10001, 0.1)]),
            (at + wait, [("ask", 10001, 1.0)]),
        ]
    return steps, trades


def test_refill_fires_once(day: Any) -> None:
    found = day(*refilled())
    assert events(found, "B") == 1
    assert events(found, "A") == events(found, "C") == 0
    assert "large_5x" not in found.counts["events"]["B"]


@pytest.mark.parametrize(
    "change",
    [
        {"rises": 2, "traded": 5.0},
        {"traded": 0.666},  # 1.998 traded, twice the largest shown is 2
        {"wait": 1000.001},  # each rise comes 1.000001 s after its trade
        {"gap": 31_000, "wait": 100},  # the first trade is 62.2 s before the third rise
    ],
)
def test_refill_near_misses(day: Any, change: dict[str, Any]) -> None:
    assert events(day(*refilled(**change)), "B") == 0


def test_one_trade_supports_one_refill(day: Any) -> None:
    steps: list[Step] = [(0, opening())]
    steps += [(2100 + 50 * n, [("ask", 10001, 1.0 + 0.1 * n)]) for n in range(1, 6)]
    assert events(day(steps, [(2000, "buy", 10001, 9.0)]), "B") == 0


def test_any_stretch_counts_not_only_the_whole_time(day: Any) -> None:
    # The price showed 50 at first: over the whole time 100 would have to trade.
    steps, trades = refilled()
    first: Step = (0, opening({10001: 50.0}))
    assert (
        events(day([first, (1000, [("ask", 10001, 1.0)]), *steps[1:]], trades), "B")
        == 1
    )


# ---- detector C -------------------------------------------------------------------------


def wall(
    price: float = 10004,
    size: float = 10.0,
    ways: tuple[float, ...] = (),
    pulled: float = 20_000,
    left: float = 1.0,
) -> list[Step]:
    """The level goes from 1 to ``size`` at 10 s, through ``ways`` 1.2 s apart."""
    steps: list[Step] = [(0, opening()), (9990, [("bid", 9980, 1.5)])]
    for n, way in enumerate(ways):
        steps.append((8000 + 1200 * n, [("ask", price, way)]))
    steps += [(10_000, [("ask", price, size)]), (pulled, [("ask", price, left)])]
    return sorted(steps, key=lambda step: step[0])


def test_wall_fires_once(day: Any) -> None:
    found = day(wall(), [])
    assert [events(found, "C", run) for run in ld.RUNS] == [1, 1, 1]
    assert (events(found, "C", "large_5x"), events(found, "C", "large_20x")) == (1, 0)
    assert events(found, "A") == events(found, "B") == 0


@pytest.mark.parametrize(
    "steps",
    [
        wall(price=10003),  # only the second occupied level behind the best
        wall(price=10026),  # outside 0.25 % of the mid
        wall(size=9.99),
        wall(left=2.0),  # not below twice the typical size
        wall(pulled=70_000.001),  # 60.000001 s after it became large
        wall(ways=(3.0,)),  # small 2 s before, not within 1 second
    ],
)
def test_wall_near_misses(day: Any, steps: list[Step]) -> None:
    assert events(day(steps, []), "C") == 0


def test_a_wall_that_was_traded_or_reached_does_not_count(day: Any) -> None:
    assert events(day(wall(), [(15_000, "buy", 10004, 0.5)]), "C") == 1  # exactly 5 %
    assert events(day(wall(), [(15_000, "buy", 10004, 0.501)]), "C") == 0
    better = [("ask", price, 0) for price in (10001, 10002, 10003)]
    steps = sorted([*wall(), (15_000, better)], key=lambda step: step[0])
    assert events(day(steps, []), "C") == 0


def test_a_change_of_the_typical_size_alone_is_no_rise(day: Any) -> None:
    # The level holds 3 throughout; the others fall from 2 to 0.25 around it.
    held = {10001 + n: 2.0 for n in range(40)} | {10004: 3.0}
    steps: list[Step] = [
        (0, opening(held)),
        (5000, [("ask", p, 0.25) for p in held if p != 10004]),
        (6000, [("ask", 10004, 0.1)]),
    ]
    assert events(day(steps, []), "C") == 0


# ---- nothing is missed: every moment of a random book, the plain way ----------------------


class Naive:
    """The fixed texts read word by word over whole histories. No running state."""

    def __init__(self) -> None:
        self.states: list[tuple[int, bool, dict[int, int], int | None]] = []
        self.trades: list[
            tuple[int, int, int, int]
        ] = []  # time, updates so far, key, size

    def small(self, size: int, typical: int | None) -> bool:
        return typical is not None and size < typical

    def large(self, size: int, typical: int | None) -> bool:
        return typical is not None and 2 * size >= 10 * typical

    def absorbed(self) -> list[tuple[int, int, int]]:
        """(key, t0, time) of every absorption. One line of trades and updates in
        order; a trade carries the number of updates before it."""
        line: list[tuple[int, int, int, int]] = []  # time, updates so far, key, size
        trades = list(self.trades)
        for n, (time, *_) in enumerate(self.states):
            while trades and trades[0][1] <= n:
                line.append(trades.pop(0))
            line.append((time, n + 1, 0, 0))  # an update
        line += trades

        def both(updates: int) -> int | None:
            """The best price after so many updates, if it is a large level."""
            if not updates:
                return None
            _, _, sizes, typical = self.states[updates - 1]
            best = min(sizes, default=0)
            return best if sizes and self.large(sizes[best], typical) else None

        found = []
        at = 0  # where to look for the next moment a price is both
        while at < len(line):
            time, updates, key, _ = line[at]
            if key or both(updates) is None:
                at += 1
                continue
            opened: tuple[int, int, int] | None = (time, updates, at + 1)
            while opened is not None:  # a window, and those that follow without a gap
                start, seen, first = opened
                price = both(seen)
                assert price is not None
                shown = self.states[seen - 1][2][price]
                count = volume = 0
                opened, at = None, len(line)
                for n in range(first, len(line)):
                    time, updates, key, size = line[n]
                    if time > start + de.WINDOW:  # 60 quiet seconds
                        now = updates if key else updates - 1
                        if both(now) == price:
                            opened = (start + de.WINDOW, now, n)
                        at = n
                        break
                    _, reset, sizes, _ = self.states[updates - 1]
                    if not key and (reset or min(sizes, default=0) != price):  # P5
                        at = n  # perhaps the best is large there
                        break
                    if key == price:
                        count, volume = count + 1, volume + size
                        if count >= 20 and 2 * volume >= shown:
                            found.append((price, start, time))
                            if both(updates) == price:  # P1
                                opened = (time, updates, n + 1)
                            at = n + 1
                            break
        return found

    def walls(self) -> list[tuple[int, int, int]]:
        """(key, start, time) of every pulled wall."""
        found = []
        states = self.states
        for key in sorted({k for _, _, sizes, _ in states for k in sizes}):
            free_from = 0
            for n in range(1, len(states)):
                time, reset, sizes, typical = states[n]
                size = sizes.get(key, 0)
                was = states[n - 1][2].get(key, 0)
                if n < free_from or reset or not self.large(size, typical):
                    continue
                if self.large(was, states[n - 1][3]):
                    continue
                if sum(k < key for k in sizes) < 3 or not NEAR[0] <= key <= NEAR[1]:
                    continue
                rose = False
                for m in range(n - 1, -1, -1):
                    if time - states[m + 1][0] >= de.SECOND:
                        break
                    small = states[m][2].get(key, 0)
                    if self.small(small, states[m][3]) and small < size:
                        rose = True
                    if states[m][1]:
                        break
                if not rose:
                    continue
                peak = size
                end = len(states)
                for m in range(n + 1, len(states)):
                    at, reset, now, typical = states[m]
                    held = now.get(key, 0)
                    peak = max(peak, held)
                    if reset or not now or min(now) >= key or at - time > de.WINDOW:
                        end = m
                        break
                    if self.small(held, typical) and held < peak:
                        end = m
                        traded = sum(
                            t[3] for t in self.trades if t[2] == key and n < t[1] <= m
                        )
                        if 20 * traded <= peak:
                            found.append((key, time, at))
                        break
                free_from = end
        return sorted(found, key=lambda one: (one[2], one[0]))


NEAR = (0, 60)


def test_random_books_have_no_missed_absorption() -> None:
    chance = random.Random(516)
    found = quiet = resets = 0
    for _ in range(400):
        side, clock = lb.Side(), de.Clock()
        absorb, naive = de.Absorption(side, clock), Naive()
        got = []
        time = 0
        for step in range(60):
            time += chance.choice([1, 200_000, 2_000_000, 25_000_000, 60_000_000])
            for _ in range(chance.choice([0, 3, 12, 25])):
                key = side.best or 1
                if chance.random() < 0.1:
                    key = chance.randint(1, 12)
                size = chance.choice([1, 2, 5])
                at = time - chance.choice(
                    [0, 0, 1]
                )  # ties with the update, and just before
                if naive.trades:
                    at = max(at, naive.trades[-1][0])
                if naive.states:
                    at = max(at, naive.states[-1][0] + 1)
                if at > time:
                    continue
                clock.trades += 1
                naive.trades.append((at, len(naive.states), key, size))
                event = absorb.trade(at, key, size)
                if event:
                    got.append((event.key, event.start, event.time))
            absorb.pass_time(time)
            reset = step == 0 or chance.random() < 0.05
            rows = [
                (chance.randint(1, 5), chance.choice([0, 2, 3, 40, 60, 90]))
                for _ in range(chance.choice([0, 1, 1, 2]))
            ]
            if reset:
                side.clear()
                rows = [(key, chance.choice([3, 4, 60])) for key in range(1, 13)] + rows
                resets += 1
            side.apply(rows)
            side.move_band(*NEAR)
            clock.update = time
            naive.states.append((time, reset, dict(side.sizes), side.twice_typical))
            absorb.update(time, reset)
        assert got == naive.absorbed()
        found += len(got)
        quiet += sum(start % 100_000 == 0 for _, start, _ in got)
    assert found > 500 and quiet and resets > 400


def test_random_books_have_no_missed_wall_and_no_missed_refill() -> None:
    chance = random.Random(20261224)
    walls_found = refills_found = 0
    for _ in range(300):
        side, clock, past = lb.Side(), de.Clock(), de.Past()
        walls = de.Walls(side, past, [clock])
        refill = de.Refill(side, clock)
        naive = Naive()
        got_walls: list[tuple[int, int, int]] = []
        got_refills: list[int] = []
        line: list[tuple[int, int, int]] = []  # the best price's own history, plainly
        want_refills: list[int] = []
        time, best = 0, None
        for step in range(150):
            time += chance.choice([1, 50_000, 300_000, 700_000, 1_200_000, 9_000_000])
            for _ in range(chance.choice([0, 1, 1, 2])):
                key = side.best or 1
                if chance.random() < 0.2:
                    key = chance.randint(1, 12)
                size = chance.choice([1, 4, 12, 30])
                clock.trades += 1
                naive.trades.append((time, len(naive.states), key, size))
                walls.trade(key, size, 0)
                event = refill.trade(time, key, size)
                if event:
                    got_refills.append(event.time)
                if key == best:
                    line.append((time, lp.TRADE, size))
                    if lp.refilled(line, 0):
                        want_refills.append(time)
                        line = [(time, lp.SHOWN, side.sizes[key])]
            reset = step == 0 or chance.random() < 0.02
            rows = [
                (chance.randint(1, 12), chance.choice([0, 2, 3, 4, 5, 40, 60]))
                for _ in range(chance.randint(1, 3))
            ]
            if reset:
                side.clear()
                rows = [(key, chance.choice([3, 4, 5])) for key in range(1, 13)] + rows
            before = side.apply(rows)
            side.move_band(*NEAR)
            typical = side.twice_typical
            clock.update = time
            naive.states.append((time, reset, dict(side.sizes), typical))
            event = refill.update(time, reset, before)
            if event:
                got_refills.append(event.time)
            past.add(time, reset, typical, before)
            risen = ld.near_and_large(side, before, typical, 5)
            got_walls += [
                (e.key, e.start, e.time)
                for _, e in walls.update(time, reset, typical, risen, before)
            ]
            if reset or side.best != best:
                best = side.best
                line = [(time, lp.SHOWN, side.sizes[best])] if best else []
            elif best is not None and side.sizes[best] != next(
                size for _, kind, size in reversed(line) if kind == lp.SHOWN
            ):
                line.append((time, lp.SHOWN, side.sizes[best]))
                if lp.refilled(line, 0):
                    want_refills.append(time)
                    line = [(time, lp.SHOWN, side.sizes[best])]
        assert got_refills == want_refills
        assert sorted(got_walls, key=lambda one: (one[2], one[0])) == naive.walls()
        walls_found += len(got_walls)
        refills_found += len(got_refills)
    assert min(walls_found, refills_found) > 100  # the comparison is not empty


# ---- the ten-minute rule, the shifted repeats and the reset -----------------------------


def test_one_event_a_price_in_any_ten_minutes(day: Any) -> None:
    again = [(ms + 599_999, rows) for ms, rows in wall()[1:]]
    after = [(ms + 600_000, rows) for ms, rows in wall()[1:]]
    assert events(day([*wall(), *again], []), "C") == 1
    assert events(day([*wall(), *after], []), "C") == 2


def test_the_shifted_repeats_move_the_trades_only(day: Any) -> None:
    # The last trade comes 50 ms before the window ends: 100 ms later it is too late.
    found = day(*absorbed(last=60_950))
    assert [events(found, "A", run) for run in ld.RUNS] == [1, 0, 1]


def test_a_snapshot_is_neither_a_rise_nor_a_fall(day: Any) -> None:
    placed, pulled = wall()[2], wall()[3]
    reset: Step = (15_000, opening({10004: 10.0}))
    steps = [*wall()[:2], placed, reset, pulled]
    assert events(day(steps, [], (0, 3)), "C") == 0  # the wall ended at the reset
    first_seen: list[Step] = [(0, opening()), reset, pulled]
    assert events(day(first_seen, [], (0, 1)), "C") == 0
    steps, trades = refilled()
    middle: Step = (3700, opening())
    line = sorted([*steps, middle], key=lambda step: step[0])
    assert events(day(line, trades, (0, line.index(middle))), "B") == 0


def test_on_a_tie_the_trade_comes_before_the_update(day: Any) -> None:
    # Each trade has the time of the rise it supports, and of no earlier one.
    steps, trades = refilled()
    tied = [(ms + 500, *rest) for ms, *rest in trades]
    assert events(day(steps, tied), "B") == 1
    # One more trade at the time of the first counted rise does not support the next:
    # it was ordered before that rise.
    steps, trades = refilled(rises=2, traded=2.0)
    steps.append((4100, [("ask", 10001, 1.5)]))
    extra = (4000, "buy", 10001, 2.0)  # tied with the second rise
    assert events(day(steps, [*trades, extra]), "B") == 0
    assert events(day(steps, [*trades, (4000.001, *extra[1:])]), "B") == 1


def test_a_wall_after_a_silence_counts_as_a_rise(day: Any) -> None:
    # No update for 9 s, then the wall in one step: small until that moment (P3).
    steps: list[Step] = [
        (1000, opening()),
        (10_000, [("ask", 10004, 10.0)]),
        (20_000, [("ask", 10004, 1.0)]),
    ]
    found = day(steps, [])
    assert events(found, "C") == 1 and seen(found, "C") == (1, 1)


def test_small_until_a_second_ago_is_too_long_ago(day: Any) -> None:
    def steps(middle: float) -> list[Step]:
        return [
            (0, opening()),
            (middle, [("ask", 10004, 3.0)]),  # small until here
            (10_000, [("ask", 10004, 10.0)]),
            (20_000, [("ask", 10004, 1.0)]),
        ]

    assert events(day(steps(9000.001), []), "C") == 1
    assert events(day(steps(9000), []), "C") == 0


def test_a_wall_that_grew_has_fallen_below_its_peak(day: Any) -> None:
    # Large at 10, grown to 30, back to 12 while the others grow around it (P2).
    others = [("ask", 10005 + n, 7.0) for n in range(30)]
    steps: list[Step] = [
        *wall()[:3],
        (12_000, [("ask", 10004, 30.0)]),
        (15_000, [("ask", 10004, 12.0)]),
        (18_000, others),
    ]
    assert events(day(steps, []), "C") == 1


# ---- when the book is known (clarification 3) ---------------------------------------------


def test_a_snapshot_ends_an_absorption_window_and_may_start_one(day: Any) -> None:
    steps, trades = absorbed()  # large from 1 s, twenty trades from 2 to 30 s
    again: Step = (3950, opening({10001: 10.0}))
    line = [*steps[:2], again, steps[2]]
    # All twenty before and after it: the window ended, one trade is missing after.
    assert events(day(line, trades, (0, 2)), "A") == 0
    more: Trades = [(31_000 + n, "buy", 10001, 0.25) for n in range(20)]
    assert events(day(line, [*trades[:5], *more], (0, 2)), "A") == 1


def test_no_event_while_the_book_is_lost(day: Any) -> None:
    steps, trades = absorbed()
    near: Step = (29_990, [("bid", 9980, 2.0)])  # a last row just before
    reset: Step = (40_000, opening())
    # The twentieth trade comes at 30 s: after the last row before a snapshot, void.
    lost = day([*steps[:2], near, reset], trades, (0, 3))
    assert events(lost, "A") == 0
    seen_later: Step = (30_000.001, [("bid", 9980, 3.0)])
    kept = day([*steps[:2], near, seen_later, reset], trades, (0, 4))
    assert events(kept, "A") == 1
    assert kept.counts["seconds_not_known"]["before_a_later_snapshot"] == 9
    assert kept.counts["snapshots"]["count"] == 2


def test_no_event_after_the_last_row(tmp_path: Path) -> None:
    steps, trades = absorbed()
    ends = [*steps[:2], (29_990.0, [("bid", 9980, 2.0)])]
    found = process(write_files(tmp_path, ends, trades))
    assert events(found, "A") == 0 and found.mids == []
    assert found.counts["seconds_not_known"]["after_the_last_row"] == 86_400 - 30


def test_a_lost_book_is_lost_in_both_views_and_for_every_check(tmp_path: Path) -> None:
    steps, trades = refilled()  # complete at 5.5 s
    steps = [*steps, (5600, [("bid", 9980, 2.0)]), (9000, opening())]
    late: Trades = [(7000, "buy", 10001, 1.0), (8500, "buy", 10001, 1.0)]
    found = process(write_files(tmp_path, steps, [*trades, *late], (0, len(steps) - 1)))
    assert events(found, "B") == 1 and seen(found, "B") == (1, 1)
    # 7.0 s lies more than a second from both known stretches; 8.5 s does not.
    assert found.counts["integrity"]["trades_good"] == 4
    assert found.counts["seconds_not_known"]["before_a_later_snapshot"] == 3  # 6, 7, 8
    assert found.counts["integrity"]["seconds_good"] == 7  # 0 to 5, and 9
    # The mids 10 s and later lie after the file; none is filled.
    saved = json.loads(found.mids[0])
    assert saved["mids"] == ["10000", *["unknown"] * 4]


def test_a_grid_time_while_the_book_is_lost_makes_no_event(tmp_path: Path) -> None:
    # The last rise is the last row before a snapshot: the full view sees it at
    # 5.5 s, the recorder-like one would at 5.6 s, when the book is not known.
    steps, trades = refilled()
    line = [*steps, (9000, opening())]
    found = process(write_files(tmp_path, line, trades, (0, len(steps))))
    assert events(found, "B") == 1 and seen(found, "B") == (0, 0)


# ---- the recorder-like view -------------------------------------------------------------


def seen(found: ld.DayResult, detector: str) -> tuple[int, int]:
    part = found.counts["recorder_like"][detector]
    return tuple(sum(part[name].values()) for name in ("certain", "possible"))  # type: ignore[return-value]


def test_a_slow_refill_and_a_wall_are_found_in_both_views(day: Any) -> None:
    found = day(*refilled())
    assert seen(found, "B") == (1, 1)
    assert found.counts["matches"]["B"]["pairs"] == 1
    assert found.counts["matches"]["B"]["apart_us"][0] <= 100_000
    found = day(wall(), [])
    assert seen(found, "C") == (1, 1)
    assert found.counts["matches"]["C"] == {"pairs": 1, "apart_us": [100_000]}


def test_a_refill_inside_one_window_disappears(day: Any) -> None:
    # Down and up again within 100 ms: the net change at the grid time is nothing.
    steps: list[Step] = [(0, opening())]
    trades: Trades = []
    for n in range(4):
        at = 2010 + n * 1000
        trades.append((at, "buy", 10001, 1.0))
        steps += [(at + 10, [("ask", 10001, 0.1)]), (at + 40, [("ask", 10001, 1.0)])]
    found = day(steps, trades)
    assert events(found, "B") == 1 and seen(found, "B") == (0, 0)


def test_a_rise_at_the_end_of_the_trades_own_window(day: Any) -> None:
    # Certain: it does not follow the trade. Possible: it does.
    steps: list[Step] = [(0, opening())]
    trades: Trades = []
    for n in range(4):
        at = 2010 + n * 3000
        trades.append((at, "buy", 10001, 4.0))
        steps += [
            (at + 20, [("ask", 10001, 1.0 + 0.5 * (n + 1))]),
            (at + 2000, [("ask", 10001, 1.0 + 0.5 * n + 0.1)]),
        ]
    assert seen(day(steps, trades), "B") == (0, 1)


def match(full: list[int], recorder: list[int], price: int = 5) -> dict[str, Any]:
    """Seconds of full-view events at price 5, and of recorder-like ones."""
    held = ld.Day.__new__(ld.Day)

    def of(times: list[int], key: int) -> ld.Kept:
        kept, marks = ld.Kept(), ((0, 0), (0, 0))
        for time in times:
            kept.add(0, de.Event("B", key, 0, time * de.SECOND, *marks))
        return kept

    held.kept = {
        ("B", "main"): of(full, 5),
        ("B", "recorder_certain"): of(recorder, price),
    }
    found = held.matches("B")
    return found | {"apart_us": [us // de.SECOND for us in found["apart_us"]]}


def test_matching_uses_time_apart_one_to_one_and_the_earlier_on_a_tie() -> None:
    # Either side of a ten-minute slot boundary, 2 s apart.
    assert match([599], [601]) == {"pairs": 1, "apart_us": [2]}
    assert match([0], [600]) == {"pairs": 1, "apart_us": [600]}
    assert match([0], [601]) == {"pairs": 0, "apart_us": []}
    assert match([0], [0], price=6)["pairs"] == 0
    # One to one: the second full-view event finds the only partner taken.
    assert match([100, 101], [100])["pairs"] == 1
    # Each takes the nearest one still free, in time order.
    assert match([100, 700], [150, 690]) == {"pairs": 2, "apart_us": [10, 50]}
    # A tie goes to the earlier one, which leaves 1000 + 300 for the next event.
    assert match([1000, 1890], [700, 1300]) == {"pairs": 2, "apart_us": [300, 590]}


def test_zero_and_few_events_give_words_and_no_ratio() -> None:
    def result(full: int, certain: int, pairs: int) -> dict[str, Any]:
        return {
            "events": {"B": {"main": {"ask": full, "bid": 0}}},
            "recorder_like": {
                "B": {
                    "certain": {"ask": certain, "bid": 0},
                    "possible": {"ask": certain},
                }
            },
            "matches": {"B": {"pairs": pairs, "apart_us": [0] * pairs}},
        }

    none = lr.compare([result(0, 0, 0)], "B")
    assert none["full"] == 0 and none["ratio_certain_to_full"] == "none"
    assert none["median_seconds_apart"] == "none"
    few = lr.compare([result(29, 30, 15)], "B")
    assert few["share_of_full_matched"] == "too few to compare"
    assert few["share_of_recorder_like_matched"] == "0.500"
    enough = lr.compare([result(20, 5, 5), result(10, 10, 4)], "B")
    assert enough["ratio_certain_to_full"] == "0.500"


def test_consecutive_equal_trades_are_merged() -> None:
    trades = [(1, 0, 5, 2), (1, 0, 5, 3), (1, 0, 6, 1), (1, 0, 5, 1), (2, 0, 5, 1)]
    assert list(lb.merged(iter(trades))) == [
        (1, 0, 5, 5),
        (1, 0, 6, 1),
        (1, 0, 5, 1),
        (2, 0, 5, 1),
    ]


# ---- the book and the typical size --------------------------------------------------------


def test_the_fast_typical_size_equals_the_plain_one_at_every_step() -> None:
    chance = random.Random(516)
    book, unit = lb.Book(), lb.UNIT
    middle = 10_000
    rows = (
        [((middle + n) * unit, unit * n) for n in range(1, 60)],
        [((n - middle) * unit, unit * n) for n in range(1, 60)],
    )
    book.apply(lb.Update(0, True, rows))
    crossed = hidden = 0
    for step in range(3000):
        rows = ([], [])
        if step % 500 == 499:  # a jump: far levels become near, near ones far
            middle += chance.choice([-90, 90])
        for _ in range(chance.randint(1, 8)):
            side = chance.randint(0, 1)
            wide = 60 if chance.random() < 0.9 else 400
            price = middle + chance.randint(-wide, wide) + step // 100
            size = chance.choice([0, 0, chance.randint(1, 9) * unit // 4])
            key = price if side == lb.ASK else -price
            rows[side].append((key * unit, size))
        book.apply(lb.Update(step + 1, False, rows))
        crossed += book.crossed
        for held in book.sides:
            sorted_part = sorted(key for key in held.sizes if key <= held.edge)
            assert held.prices == sorted_part and held.best == min(held.sizes)
            hidden += len(sorted_part) < len(held.sizes)
            assert held.twice_typical == held.plain_twice_typical()
    assert 0 < crossed < 3000  # both kinds of book were tried
    assert hidden > 1000  # and books with far levels out of sight


def test_an_even_number_of_levels_takes_the_mean_of_the_two_middle_sizes() -> None:
    side = lb.Side()
    side.apply([(1, 3), (2, 4), (3, 9), (4, 1)])
    side.move_band(1, 4)
    assert side.twice_typical == 7
    side.move_band(1, 3)
    assert side.twice_typical == 8


def test_rows_of_one_time_are_one_update_and_time_does_not_go_back(
    tmp_path: Path,
) -> None:
    steps: list[Step] = [
        (0, opening(levels=2)),
        (10, [("ask", 10001, 2.0)]),
        (10, [("ask", 10002, 2.0)]),
        *((20 + n, [("ask", 10001, 3.0)]) for n in range(200)),
        (15, [("ask", 10001, 4.0)]),
    ]
    source = lb.Source(
        write_files(tmp_path, steps, [])[stage0.BOOK], stage0.BOOK, COIN, DAY
    )
    updates = list(lb.read_updates(source))
    assert len(updates) == 2 + 200 and len(updates[1].rows) == 2
    assert updates[-1].time == ZERO + 219_000 and len(updates[-1].rows) == 2
    assert source.counts.backward == 1


# ---- integrity, coverage and the saved mids ------------------------------------------------


def test_seconds_trades_and_coverage(tmp_path: Path) -> None:
    wide = opening(levels=1000)
    steps: list[Step] = [
        (1500, wide),
        (4500, [("bid", 10001, 1.0)]),  # crossed
        (6500, [("bid", 10001, 0)]),
        (9000, [("bid", 9000, 2.0)]),
    ]
    trades: Trades = [
        (400, "buy", 10001, 1),  # more than a second before the book
        (600, "buy", 10001, 1),  # 0.9 s before it
        (2000, "buy", 10001, 1),
        (2000, "buy", 10001.5, 1),  # never inside the quote
        (9900, "sell", 9999, 1),
        (10_100, "sell", 9999, 1),  # more than a second after the last row
    ]
    counts = process(write_files(tmp_path, steps, trades)).counts
    # Good: 2, 3, 4, 7, 8 and 9 s. Crossed: 5 and 6. Unknown: before and after.
    assert counts["integrity"] == {
        "seconds": 86_400,
        "seconds_good": 6,
        "trades": 6,
        "trades_good": 3,
    }
    assert counts["coverage"] == {"covered": 8, "not_covered": 0, "unknown": 0}
    assert counts["seconds_not_known"] == {
        "before_the_first_snapshot": 2,
        "before_a_later_snapshot": 0,
        "after_the_last_row": 86_390,
    }
    assert counts["snapshots"]["under_1000"] == 0
    few = process(
        write_files(tmp_path / "few", [(0, opening()), *steps[1:]], [])
    ).counts
    assert few["coverage"] == {"covered": 0, "not_covered": 0, "unknown": 10}
    assert few["snapshots"]["fewest_levels"] == 40


def test_the_saved_mids_and_the_comparison_second(tmp_path: Path) -> None:
    steps = [*wall(), (25_000, [("ask", 10001, 0)]), (90_000, [("bid", 9970, 2.0)])]
    found = process(write_files(tmp_path, steps, []))
    (line,) = found.mids
    saved = json.loads(line)
    assert (saved["detector"], saved["side"], saved["price"]) == ("C", "ask", "10004")
    # At the event, after 10 s (one ask level gone), after 60 s, and after the file.
    assert saved["mids"] == ["10000", "10000.5", "10000.5", "unknown", "unknown"]
    text = f"20261223|{COIN}|2026-10-01|C|ask|10004|{saved['time_us']}|"
    tries = (
        int.from_bytes(hashlib.sha256(f"{text}{n}".encode()).digest(), "big") % 86_400
        for n in range(1000)
    )
    assert saved["second"] == next((s for s in tries if s <= 90), None)
    assert "mids" not in json.dumps(found.counts).replace("saved_mids", "")


# ---- the automatic stops ----------------------------------------------------------------


def test_every_event_is_worked_out_again(tmp_path: Path, monkeypatch: Any) -> None:
    files = write_files(tmp_path, [*wall(), (30_000, [("bid", 9970, 2.0)])], [])
    assert process(files).counts["checks"]["events"] > 0
    monkeypatch.setattr(ld, "holds", lambda *_, **__: False)
    with pytest.raises(lb.StageStop, match="STOP 7 every event") as stop:
        process(files)
    assert "BTCUSDT 2026-10-01" in str(stop.value)


def test_the_plain_derivation_refuses_a_wrong_event() -> None:
    tape, trades = lp.Tape(), lp.Trades()
    tape.add(lb.Update(ZERO, True, ([(11, 10), (12, 10)], [(-9, 10)])))
    for detector in "ABC":
        event = de.Event(detector, 11, ZERO, ZERO, (ZERO, 0), (ZERO, 0))
        assert not lp.holds(event, lb.ASK, tape, trades)


def test_a_wrong_typical_size_stops_the_run(tmp_path: Path, monkeypatch: Any) -> None:
    files = write_files(tmp_path, [(0, opening()), (10, [("ask", 10001, 2.0)])], [])
    monkeypatch.setattr(lb.Side, "plain_twice_typical", lambda self: -1)
    with pytest.raises(lb.StageStop, match="STOP 6"):
        process(files)


@pytest.mark.parametrize(
    ("kind", "change", "check"),
    [
        ("book", lambda t: t.replace("is_snapshot", "flag"), "STOP 1"),
        ("book", lambda t: t + "a,b\n", "STOP 1"),
        ("book", lambda t: t.replace(",1.0\n", ",-1.0\n", 1), "STOP 8"),
        ("trades", lambda t: t.replace(",1\n", ",x\n", 1), "STOP 8"),
        ("trades", lambda t: t.replace("BTCUSDT", "ETHUSDT"), "STOP 1"),
        ("book", lambda t: t.replace(f",{ZERO},", ",,", 1), "STOP 8"),
        ("book", lambda t: t.replace(",ask,", ",asks,"), "STOP 8"),
        ("book", lambda t: t.replace(",1.0\n", ",1.0,2\n"), "STOP 1"),
    ],
)
def test_a_bad_file_stops_the_run(
    tmp_path: Path, kind: str, change: Callable[[str], str], check: str
) -> None:
    files = write_files(tmp_path, [(0, opening())], [(5, "buy", 10001, 1)])
    path = files[stage0.BOOK if kind == "book" else stage0.TRADES]
    path.write_bytes(
        gzip.compress(change(gzip.decompress(path.read_bytes()).decode()).encode())
    )
    with pytest.raises(lb.StageStop, match=check):
        process(files)


def test_rows_that_were_not_read_stop_the_run(tmp_path: Path) -> None:
    source = lb.Source(tmp_path / "x", stage0.BOOK, COIN, DAY)
    source.counts.lines, source.counts.rows = 10, 9
    with pytest.raises(lb.StageStop, match="STOP 1 .* 9 rows read of 10"):
        source.finish()


def test_a_wrong_checksum_stops_the_run(world: Any, tmp_path: Path) -> None:
    run, _ = a_run(world, tmp_path / "data")
    world.md5 = "0" * 32
    with pytest.raises(lb.StageStop, match="STOP 1 files on BTCUSDT-2026-10-01"):
        l1.run_stage1(run, CHOICE)


def test_impossible_numbers_of_events_stop_the_run(tmp_path: Path) -> None:
    # One B event on two trades: more than a third of them.
    steps, trades = refilled()
    files = write_files(tmp_path, steps, trades)
    held = ld.Day(
        *(lb.Source(files[k], k, COIN, DAY) for k in stage0.KINDS), lambda: None
    )
    assert held.run().counts["events"]["B"]["main"]["ask"] == 1  # one of three is fine
    held.files[stage0.TRADES].counts.rows = 2
    with pytest.raises(lb.StageStop, match="STOP 8 .*detector B events than 1/3"):
        held.result()


def test_too_many_rows_going_back_stop_the_run(tmp_path: Path) -> None:
    steps: list[Step] = [
        (100, opening()),
        *((50, [("ask", 10001, 2.0)]) for _ in range(5)),
    ]
    with pytest.raises(lb.StageStop, match="STOP 9"):
        process(write_files(tmp_path, steps, []))


# ---- the run ------------------------------------------------------------------------------


class World:
    """A SYNTHETIC vendor: two days a coin, the same small files for each, and no
    file for the day after them."""

    def __init__(self, tmp_path: Path) -> None:
        steps = [*wall(), *((1000.0 * n, [("bid", 9970, n)]) for n in range(30, 60))]
        self.bodies = {}
        for coin in stage0.COINS:
            files = write_files(tmp_path / coin, steps, [(15_000, "buy", 10001, 0.1)])
            for kind, path in files.items():
                text = gzip.decompress(path.read_bytes()).replace(
                    b"BTCUSDT", coin.encode()
                )
                self.bodies[(kind, coin)] = gzip.compress(text, mtime=0)
        self.gets: list[str] = []
        self.down = 0
        self.md5: str | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        kind = next(k for k in stage0.KINDS if f"/{k}/" in url)
        coin = url.rsplit("/", 1)[1].split(".")[0]
        body = self.bodies[(kind, coin)]
        wanted = ("/2026/10/01/", "/2026/11/01/")
        if not any(part in url for part in wanted):
            return httpx.Response(404)
        if request.method == "HEAD":
            return httpx.Response(200, headers={"content-length": str(len(body))})
        if self.down:
            self.down -= 1
            return httpx.Response(503)
        self.gets.append(url)
        headers = {"x-md5": self.md5} if self.md5 else {}
        return httpx.Response(200, headers=headers, stream=httpx.ByteStream(body))


@pytest.fixture
def world(tmp_path: Path, monkeypatch: Any) -> Any:
    monkeypatch.setattr(l1, "check_space", lambda root, floor: None)
    monkeypatch.setattr(l1, "ANY_DAY", Decimal(0))
    monkeypatch.setattr(l1, "GOOD_DAY", Decimal(0))
    # These small days hold one trade: the limits have their own tests.
    monkeypatch.setattr(l1, "KNOWN", {})
    monkeypatch.setattr(l1, "MAX_FAR", Decimal(1))
    monkeypatch.setattr(l1, "BEST_USED", 0)
    return World(tmp_path / "vendor")


def a_run(world: World, root: Path, step: float = 1.0) -> tuple[l1.Run, list[str]]:
    clock = iter(range(10**7))
    said: list[str] = []
    vendor = stage0.Vendor(
        httpx.MockTransport(world),
        lambda _: None,
        lambda: next(clock) * step,
        lambda: datetime(2027, 1, 20, tzinfo=UTC),  # after the vendor's block
    )
    return l1.Run(root, COMMIT, vendor, said.append), said


CHOICE = l1.Choice("all", f"{stage0.ISSUE}#issuecomment-1234567890", None)


def test_the_whole_run_and_what_it_says(
    world: World, tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(l1, "MAX_DAYS", Decimal(10**9))
    run, said = a_run(world, tmp_path / "data")
    report = l1.run_stage1(run, CHOICE)
    assert report is not None and report["coin_days_done"] == 14
    assert [m["day"] for m in report["missing"]] == ["2026-12-01"] * 7
    # The order: BTC and ETH on 2026-10-01, BTC, ETH, then the other coins.
    order = [url.split("/binance-futures/")[1] for url in world.gets if "trades" in url]
    assert [o[7:].replace(".csv.gz", "") for o in order[:5]] == [
        "2026/10/01/BTCUSDT",
        "2026/10/01/ETHUSDT",
        "2026/11/01/BTCUSDT",
        "2026/11/01/ETHUSDT",
        "2026/10/01/SOLUSDT",
    ]
    # Progress only: no word about events, labels or detectors.
    text = "\n".join(said).lower()
    for word in ("event", "detector", "reliable", "fragile", "absor", "wall", "refill"):
        assert word not in text
    assert "11 left, about" in text
    # No raw file is left, and the mids are on disk but in no table.
    assert not list((tmp_path / "data").rglob("*.gz"))
    assert report["saved_mids"]["files"] == 14
    markdown = lr.to_markdown(report, "0" * 64)
    assert "10004" not in markdown and "mids_sha256" not in json.dumps(report)
    assert "FRAGILE" in markdown or "NOT_DETECTABLE" in markdown
    assert "too few to compare" in markdown and "near book incomplete" in markdown
    for name, sha in report["texts_sha256"].items():
        assert name in markdown and sha in markdown

    gets = len(world.gets)
    again, said = a_run(world, tmp_path / "data")
    assert l1.run_stage1(again, CHOICE) == report  # nothing is done twice
    assert len(world.gets) == gets


def test_over_ten_days_stops_after_the_timed_days(world: World, tmp_path: Path) -> None:
    run, said = a_run(world, tmp_path, 1e6)
    assert l1.run_stage1(run, CHOICE) is None
    assert len(world.gets) == 4 and "projection for 21 coin-days" in said[-1]
    chosen = l1.Choice("all", CHOICE.run_approval, CHOICE.run_approval)
    assert l1.run_stage1(run, chosen) is not None


def test_a_stop_costs_the_coin_day_in_work_only(
    world: World, tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(l1, "MAX_DAYS", Decimal(10**9))
    run, _ = a_run(world, tmp_path)
    original, calls = l1.process, []

    def interrupted(*given: Any) -> Any:
        calls.append(1)
        if len(calls) == 5:
            run.stop_file.write_text("stop")
            run.check_stop()
        return original(*given)

    monkeypatch.setattr(l1, "process", interrupted)
    with pytest.raises(l1.StopRequested):
        l1.run_stage1(run, CHOICE)
    assert not (tmp_path / "tmp" / "stage1").exists()
    run.stop_file.unlink()
    done = len(list((run.folder / "timing").iterdir()))
    assert done == 4  # three processed, and one day after the first has no file
    assert l1.run_stage1(run, CHOICE) is not None
    assert len(calls) == 5 + 14 - 3


def test_a_half_written_coin_day_is_done_again(
    world: World, tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(l1, "MAX_DAYS", Decimal(10**9))
    run, _ = a_run(world, tmp_path)
    assert l1.run_stage1(run, CHOICE) is not None
    item = ("SOLUSDT", DAY)
    run.path(item, "timing").unlink()  # as after a power cut
    run.path(item, "counts").write_text("{")
    before = len(world.gets)
    assert l1.run_stage1(run, CHOICE) is not None and len(world.gets) == before + 2
    run.path(item, "counts").write_text("{}")
    with pytest.raises(ReadOnlyError, match="RESULT_CHANGED"):
        l1.run_stage1(run, CHOICE)


def test_an_outage_is_waited_out(
    world: World, tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(l1, "MAX_DAYS", Decimal(10**9))
    world.down = 9
    run, said = a_run(world, tmp_path)
    assert l1.run_stage1(run, CHOICE) is not None
    assert sum("trying again in 10 min" in line for line in said) == 2


def test_two_different_passes_stop_the_run(
    world: World, tmp_path: Path, monkeypatch: Any
) -> None:
    original, calls = l1.process, []

    def drifting(*given: Any) -> Any:
        found = original(*given)
        calls.append(1)
        found.counts["drift"] = len(calls)
        return found

    monkeypatch.setattr(l1, "process", drifting)
    run, _ = a_run(world, tmp_path)
    with pytest.raises(lb.StageStop, match="STOP 2 the same answer twice"):
        l1.run_stage1(run, CHOICE)
    assert not (run.folder / "counts").exists()


def quality(**change: int) -> dict[str, Any]:
    """A day's figures, SYNTHETIC: all good, then changed."""
    seconds = {"seconds": 10, "seconds_good": 10, "trades": 9, "trades_good": 4}
    trades = {
        "rows": 20_000,
        "orders": 10_000,
        "used_orders": 5_000,
        "matched": 5_000,
        "matched_before": 4_000,
        "window_rows": 10_000,
        "window_good": 10_000,
        "far_100ms": 0,
        "far_1000ms": 0,
    }
    for name, value in change.items():
        (seconds if name in seconds else trades)[name] = value
    return {"integrity": seconds, "trade_check": trades}


def test_a_poor_day_stops_before_anything_is_written(
    world: World, tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(l1, "GOOD_DAY", Decimal("0.95"))
    run, _ = a_run(world, tmp_path)
    with pytest.raises(lb.StageStop, match="STOP 3 the best days") as stop:
        l1.run_stage1(run, CHOICE)
    assert "good seconds 0.07%" in str(stop.value)
    poor = quality(seconds_good=4)
    day = ("SOLUSDT", date(2021, 5, 1))
    monkeypatch.setattr(l1, "ANY_DAY", Decimal("0.5"))
    with pytest.raises(lb.StageStop, match="STOP 4"):
        l1.check_quality(run, day, poor)
    outside = quality(window_good=4999)
    with pytest.raises(lb.StageStop, match="STOP 5 .* W 49.99%"):
        l1.check_quality(run, day, outside)
    l1.check_quality(run, day, quality(window_good=5000))
    # Under 1,000 used orders check 5 does not judge; M and F never stop such a day.
    l1.check_quality(run, day, quality(window_good=0, used_orders=999))
    l1.check_quality(run, day, quality(matched=0, far_100ms=20_000, far_1000ms=20_000))
    accepted = l1.Run(
        tmp_path, COMMIT, run.vendor, print, frozenset({"SOLUSDT-2021-05-01"})
    )
    l1.check_quality(accepted, day, poor)
    l1.check_quality(accepted, day, outside)


def test_the_projection_uses_the_slower_figures() -> None:
    listing = {
        coin: {
            kind: {d.isoformat(): [200, 10**9] for d in stage0.DAYS}
            for kind in stage0.KINDS
        }
        for coin in stage0.COINS
    }
    base = {"compressed_bytes": 10**9, "bytes": {k: 5 * 10**8 for k in stage0.KINDS}}
    timings = [
        base
        | {
            "uncompressed_bytes": 10 * 10**9,
            "processing_seconds": 100,
            "download_seconds": 50,
        },
        base
        | {
            "uncompressed_bytes": 12 * 10**9,
            "processing_seconds": 60,
            "download_seconds": 80,
        },
    ]
    found = l1.project(listing, "all", timings)
    # 586 coin-days of 2 GB: x 12 x 10 s a GB, and 80 s a GB to fetch; plus 290 s.
    assert found["total_days"] == f"{(1172 * (120 + 80) + 290) / 86400:.2f}"
    assert found["coin_days"] == 588 and not found["over_10_days"]
    assert l1.project(listing, "quarterly", timings)["coin_days"] == 196


def test_a_plan_over_the_limit_shows_during_the_first_file() -> None:
    listing = {
        coin: {
            kind: {d.isoformat(): [200, 10**9] for d in stage0.DAYS}
            for kind in stage0.KINDS
        }
        for coin in stage0.COINS
    }
    run = l1.Run(Path(), COMMIT, stage0.Vendor(), print, listing=listing)
    fetched = {
        "download_seconds": 0,
        "bytes": dict.fromkeys(stage0.KINDS, 10**9),
        "compressed_bytes": 2 * 10**9,
    }
    # 587 coin-days of the same size: 10 days are 1,472 s for each.
    assert l1.too_slow(run, fetched, 1460, 0.99) == ""
    assert l1.too_slow(run, fetched, 1480, 0.001) == "at least 10.06 days"
    # A pace of more than 20 days counts from 5% of the file on, not before.
    assert l1.too_slow(run, fetched, 200, 0.049) == ""
    assert l1.too_slow(run, fetched, 200, 0.05) == "about 27 days at this pace"
    assert l1.too_slow(run, fetched, 100, 0.05) == ""  # 13.6 days: not clear yet
    run.plan = "quarterly"
    assert l1.too_slow(run, fetched, 200, 0.05) == ""


def test_the_first_timed_day_ends_a_run_that_is_far_too_slow(
    world: World, tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(ld, "STOP_EVERY", 1)
    run, said = a_run(world, tmp_path, 1e6)
    assert l1.run_stage1(run, CHOICE) is None
    assert len(world.gets) == 2  # the first coin-day's two files and no other
    assert "BTCUSDT-2026-10-01: " in said[-1] and "of the book file read in" in said[-1]
    assert "The whole plan would take at least" in said[-1]
    assert not (tmp_path / "tmp" / "stage1").exists()
    assert [path.name for path in run.folder.rglob("*")] == ["sizes.json"]
    # The owner's choice after a stop holds: the same run goes on.
    chosen = l1.Choice("all", CHOICE.run_approval, CHOICE.run_approval)
    assert l1.run_stage1(run, chosen) is not None


def test_the_note_for_progress_holds_timings_only(
    world: World, tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(ld, "STOP_EVERY", 1)
    monkeypatch.setattr(l1, "MAX_DAYS", Decimal(10**9))
    monkeypatch.setattr(l1, "PACE_LIMIT", Decimal(10**9))
    notes: list[dict[str, Any]] = []
    original = l1.Run.note

    def note(run: l1.Run, found: dict[str, Any]) -> None:
        original(run, found)
        notes.append(json.loads(run.now_file.read_text()))

    monkeypatch.setattr(l1.Run, "note", note)
    run, _ = a_run(world, tmp_path, 4.0)
    assert l1.run_stage1(run, CHOICE) is not None
    first = [n for n in notes if n["coin_day"] == "BTCUSDT-2026-10-01"]
    assert {n["pass"] for n in first} == {1, 2} and first[0]["passes"] == 2
    assert {tuple(n) for n in notes} == {
        ("coin_day", "pass", "passes", "share_read", "seconds")
    }
    seconds = [n["seconds"] for n in first if n["pass"] == 1]
    assert min(b - a for a, b in zip(seconds, seconds[1:], strict=False)) >= 10
    assert 0 < first[-1]["share_read"] <= 1
    assert not run.now_file.exists()  # none is left when a file is done


# ---- the labels -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("detector", "runs", "book_met", "gap", "wanted"),
    [
        ("B", (100, 120, 80), True, 250_000, ("RELIABLE", [])),
        ("B", (100, 121, 100), True, 26_000, ("FRAGILE", [])),
        ("B", (100, 100, 100), True, 250_001, ("FRAGILE", [])),
        ("A", (100, 100, 100), True, 250_001, ("RELIABLE", [])),
        ("C", (100, 100, 100), False, 26_000, ("NOT_DETECTABLE", [])),
        (
            "A",
            (0, 0, 0),
            True,
            26_000,
            ("RELIABLE", ["no events", "timing untested", "few events"]),
        ),
        ("A", (0, 1, 0), True, 26_000, ("FRAGILE", ["few events"])),
        ("A", (29, 29, 29), True, 26_000, ("RELIABLE", ["few events"])),
    ],
)
def test_the_label_rule(
    detector: str, runs: Any, book_met: bool, gap: int, wanted: tuple[str, list[str]]
) -> None:
    assert lr.label(detector, runs, book_met, gap) == wanted


# ---- the right code, once at a time -------------------------------------------------------


def test_the_texts_are_pinned(monkeypatch: Any) -> None:
    l1.check_texts(REPO)
    assert len(l1.TEXTS) == 13
    monkeypatch.setitem(l1.TEXTS, stage0.PREREG_PATH, "0" * 64)
    with pytest.raises(ReadOnlyError, match="PROTOCOL_CHANGED"):
        l1.check_texts(REPO)


def test_code_from_another_folder_is_refused(tmp_path: Path, monkeypatch: Any) -> None:
    package = Path(l1.__file__).resolve().parents[1]
    assert long_run.imported_from() == {package}
    with pytest.raises(ReadOnlyError, match="another folder"):
        long_run.check_code(tmp_path, COMMIT)
    with pytest.raises(ReadOnlyError, match="40-character"):
        long_run.check_code(tmp_path, "main")
    monkeypatch.setattr(long_run, "SOURCE", package)  # an absolute path wins
    monkeypatch.setattr(
        long_run, "run_git", lambda repo: lambda arguments: f"{tmp_path}\n"
    )
    monkeypatch.setattr(long_run, "code_commit", lambda git: "f" * 40)
    with pytest.raises(ReadOnlyError, match="not " + COMMIT):
        long_run.check_code(tmp_path, COMMIT)
    monkeypatch.setattr(long_run, "code_commit", lambda git: COMMIT)
    assert long_run.check_code(tmp_path, COMMIT) == COMMIT


def test_a_second_run_is_refused_and_a_killed_one_frees_the_lock(
    tmp_path: Path,
) -> None:
    lock = tmp_path / "stage1.lock"
    source = Path(l1.__file__).resolve().parents[2]
    code = (
        "import sys, os, pathlib\n"
        f"sys.path.insert(0, {str(source)!r})\n"
        "from trading_platform_api.research.long_run import only_one\n"
        f"with only_one(pathlib.Path({str(lock)!r})):\n"
        "    print('held', flush=True)\n"
        "    sys.stdin.read()\n"
    )
    held = subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert held.stdout is not None and held.stdout.readline().strip() == "held"
    with pytest.raises(ReadOnlyError, match="ALREADY_RUNNING"), long_run.only_one(lock):
        pass
    held.kill()  # as a crash would
    held.wait()
    with long_run.only_one(lock):
        pass


def command(tmp_path: Path, **change: Any) -> SimpleNamespace:
    given: dict[str, Any] = {
        "checkout": tmp_path,
        "commit": COMMIT,
        "run_approval": CHOICE.run_approval,
        "plan": "all",
        "owner_choice": CHOICE.run_approval,
        "vendor_permission": None,
        "raw_files": None,
        "download_again": None,
        "accept_day": [],
        "continue_alignment": [],
        "alignment_choice": None,
        "data": tmp_path / "data",
        "env_file": tmp_path / ".env",
        "out": tmp_path / "out",
        "stop": False,
        "self_check": False,
        "progress": False,
    }
    return SimpleNamespace(**(given | change))


def test_nothing_starts_without_the_owners_yes(
    world: World, tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    monkeypatch.setattr(l1, "check_code", lambda checkout, commit: commit)
    monkeypatch.setattr(l1, "check_texts", lambda repo: None)
    monkeypatch.setattr(l1, "low_priority", lambda: "unchanged")
    monkeypatch.setattr(l1, "CLOSED_PLANS", ())  # its report is what is tested here
    vendor = a_run(world, tmp_path / "data")[0].vendor
    assert l1.run_command(command(tmp_path, run_approval=None), vendor) == 2
    assert l1.run_command(command(tmp_path, owner_choice=None), vendor) == 2
    assert world.gets == [] and "NOT_APPROVED" in capsys.readouterr().err
    monkeypatch.setattr(l1, "MAX_DAYS", Decimal(10**9))
    assert l1.run_command(command(tmp_path), vendor) == 0
    shown = capsys.readouterr()
    assert str(tmp_path) not in shown.out + shown.err
    assert (tmp_path / "out" / f"{l1.REPORT}.md").is_file()


def test_the_stop_command_only_leaves_a_request(tmp_path: Path, capsys: Any) -> None:
    (tmp_path / "data").mkdir()
    assert l1.run_command(command(tmp_path, stop=True, checkout=None)) == 0
    assert (tmp_path / "data" / "stage1.stop").is_file()
    assert "stop requested" in capsys.readouterr().out


def test_the_self_check_needs_no_yes_and_touches_nothing(
    tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    calls = []
    monkeypatch.setattr(l1, "check_code", lambda *given: calls.append("code"))
    monkeypatch.setattr(l1, "check_texts", lambda repo: calls.append("texts"))
    monkeypatch.setattr(l1, "low_priority", lambda: "below normal")
    monkeypatch.setattr(l1, "Vendor", lambda: pytest.fail("the vendor is not used"))
    given = command(tmp_path, self_check=True, run_approval=None, data=None)
    assert l1.run_command(given) == 0
    shown = capsys.readouterr().out
    assert calls == ["code", "texts"] and not (tmp_path / "data").exists()
    assert "refused to a second holder, released" in shown
    assert "priority: below normal" in shown and "self-check passed" in shown
    assert shown.count("SYNTHETIC, sizes: ") == 8 and "1 of 5 and 1 of 2" in shown
    monkeypatch.setattr(l1, "is_running", lambda lock: False)
    assert l1.run_command(given) == 2
    assert "LOCK_FAILED" in capsys.readouterr().err


def test_progress_shows_how_far_and_no_count(
    world: World, tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    given = command(tmp_path, progress=True, checkout=None, run_approval=None)
    (tmp_path / "data").mkdir()
    assert l1.run_command(given) == 0
    assert capsys.readouterr().out == "not running; no coin-day done yet\n"
    run, _ = a_run(world, tmp_path / "data", 1e6)
    assert l1.run_stage1(run, CHOICE) is None
    run.note(
        {
            "coin_day": "BTCUSDT-2026-11-01",
            "pass": 1,
            "passes": 1,
            "share_read": 0.375,
            "seconds": 754,
        }
    )
    with long_run.only_one(tmp_path / "data" / "stage1.lock"):
        assert l1.run_command(given) == 0
    shown = capsys.readouterr().out
    assert (
        "\nnow: BTCUSDT-2026-11-01, pass 1 of 1: 37.5% of the book file read in"
        " 00:12:34 (noted at "
    ) in shown
    assert l1.run_command(given) == 0  # a run that ended has no present file
    assert "now:" not in capsys.readouterr().out
    assert shown.startswith("running; 2 of 21 coin-days done\nlast finished: ")
    assert "event" not in shown and str(tmp_path) not in shown


@pytest.mark.skipif(sys.platform == "win32", reason="the system's own nice value")
def test_the_priority_is_lowered_in_a_process_of_its_own() -> None:
    source = Path(l1.__file__).resolve().parents[2]
    code = (
        f"import sys, os; sys.path.insert(0, {str(source)!r})\n"
        "from trading_platform_api.research.long_run import low_priority\n"
        "before = os.nice(0); print(low_priority(), os.nice(0) - before)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.stdout.startswith("nice ") and done.stdout.split()[-1] != "0"
