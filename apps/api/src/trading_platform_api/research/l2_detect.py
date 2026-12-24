"""Detectors A, B and C of ``l2-free-pilot-v1`` (#516), section 3 of the approved
text with clarifications 1 and 2.

Everything is written for the ask side; the bid side is the same code on mirrored
keys (see ``l2_book``). A detector is told of each trade and of each whole update,
in order; a trade with an update's exchange time comes before it. Each one hands
over candidates; ``TenMinutes`` keeps at most one per price in any ten minutes.

"Iceberg-like" and "spoof-like" describe a pattern in the totals at a price. They
say nothing about anyone's intent.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import deque
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from trading_platform_api.research.l2_book import MASK, OFFSET, SHIFT, Side

SECOND = 1_000_000  # microseconds
WINDOW = 60 * SECOND
QUIET = 600 * SECOND  # one event per price in any ten minutes
GRID = 100_000

LARGE = 10  # times the typical size
ABSORB_TRADES = 20
ABSORB_SHARE = 2  # traded at least 1/2 of S0
REFILL_TIMES = 2  # traded at least 2x the largest size shown
REFILLS = 3
LEVELS_BEHIND = 3
PULLED_TRADED = 20  # traded at most 1/20 of the peak

# Asked on #516 (issuecomment-8033049282) and not answered yet. The code follows the
# defaults given there, each marked with its number; the run refuses to start while
# this is not empty.
OPEN_POINTS = ("P1", "P2", "P3", "P4", "P5")
# P3: False - a small size counts from the update that showed it, as confirmed in Q6;
# True - it counts until the update that changes it, as at grid times.
SMALL_UNTIL_CHANGED = False


Mark = tuple[int, int]  # the last update's time, and how many trades have passed


class Clock:
    """Where one run stands: shared by its detectors, moved on by the day's loop."""

    __slots__ = ("trades", "update")

    def __init__(self) -> None:
        self.update = self.trades = 0

    @property
    def mark(self) -> Mark:
        return self.update, self.trades


@dataclass(frozen=True, slots=True)
class Event:
    """One detected event. ``start`` is A's t0, the start of B's evidence or the
    moment C's wall became large. The marks say which updates and trades lie
    between the two, so that the event can be worked out again."""

    detector: str
    key: int
    start: int
    time: int
    since: Mark
    until: Mark


class TenMinutes:
    """At most one event per price in any ten minutes, counted from the last kept."""

    __slots__ = ("last",)

    def __init__(self) -> None:
        self.last: dict[int, int] = {}

    def keep(self, event: Event) -> bool:
        last = self.last.get(event.key)
        if last is not None and event.time - last < QUIET:
            return False
        self.last[event.key] = event.time
        return True


def is_large(size: int, twice_typical: int | None, multiple: int) -> bool:
    return twice_typical is not None and 2 * size >= multiple * twice_typical


# ---- A: large resting size holds against repeated aggressive trades --------------------


class Absorption:
    """A window opens when a price becomes both the best and a large level, lasts at
    most 60 seconds, and ends early only when the price stops being the best."""

    __slots__ = ("clock", "count", "key", "multiple", "side", "since", "size",
                 "start", "volume")  # fmt: skip

    def __init__(self, side: Side, clock: Clock, multiple: int = LARGE) -> None:
        self.side, self.clock, self.multiple = side, clock, multiple
        self.since = clock.mark
        self.key: int | None = None
        self.size = self.start = self.count = self.volume = 0

    def _open(self, key: int, time: int, mark: Mark) -> None:
        """Open a window at ``time`` if the price, the best one, is large there."""
        size = self.side.sizes[key]
        if is_large(size, self.side.twice_typical, self.multiple):
            self.key, self.size, self.start = key, size, time
            self.count = self.volume = 0
            self.since = mark
        else:
            self.key = None

    def pass_time(self, time: int, coming: int = 0) -> None:
        """Before anything at ``time``: windows whose 60 seconds have passed. The
        book has not changed since, so the next window starts from it. ``coming``: 1 when the clock has
        already counted the trade that is about to be looked at."""
        while self.key is not None and time > self.start + WINDOW:
            update, trades = self.clock.mark
            self._open(self.key, self.start + WINDOW, (update, trades - coming))

    def trade(self, time: int, key: int, size: int) -> Event | None:
        if self.key != key:
            return None
        self.pass_time(time, 1)
        if self.key is None:
            return None
        self.count += 1
        self.volume += size
        if self.count < ABSORB_TRADES or self.volume * ABSORB_SHARE < self.size:
            return None
        event = Event("A", key, self.start, time, self.since, self.clock.mark)
        self._open(key, time, self.clock.mark)  # P1: evidence is used once
        return event

    def update(self, time: int, snapshot: bool) -> None:
        """After an update. P5: a snapshot ends the window only by its best price."""
        best = self.side.best
        if self.key is not None and self.key == best:
            return
        self.key = None
        if best is not None:
            self._open(best, time, self.clock.mark)


# ---- B: more traded at the best price than was ever shown there ------------------------


class Refill:
    """The stretch of time for which one price has been the best, and what was
    traded and shown in it. Any part of it of up to 60 seconds, ending now, may
    hold an event."""

    __slots__ = ("clock", "key", "lag", "next_trade", "rises", "shown", "side",
                 "since", "size", "start", "times", "volume")  # fmt: skip

    def __init__(self, side: Side, clock: Clock) -> None:
        self.side, self.clock = side, clock
        self.key: int | None = None
        self.size = 0  # shown at the price now, as this view last saw it
        self._start(0)

    def _start(self, time: int) -> None:
        self.start, self.since = time, self.clock.mark
        self.times: list[int] = []  # trades at the price
        self.volume = [0]  # traded before each trade, and in all
        self.next_trade = 0  # the first trade that may support the next rise
        self.rises: list[int] = []  # the supporting trade of each counted rise
        # Shown sizes, largest first: (first trade after, since, size), where size is
        # the largest shown from there on up to the next entry.
        self.shown: list[tuple[int, int, int]] = [(0, time, self.size)]

    def _show(self, time: int, size: int) -> None:
        first, since = len(self.times), time
        while self.shown and self.shown[-1][2] <= size:
            first, since, _ = self.shown.pop()
        self.shown.append((first, since, size))

    def support(self, time: int) -> int | None:
        """The latest trade that a rise at ``time`` may answer: at most 1 second
        before it, and after the previous counted rise. By its position."""
        at = len(self.times) - 1
        if at >= self.next_trade and time - self.times[at] <= SECOND:
            return at
        return None

    def counted(self, time: int) -> None:
        self.next_trade = len(self.times)

    def trade(self, time: int, key: int, size: int) -> Event | None:
        if self.key != key:
            return None
        self.times.append(time)
        self.volume.append(self.volume[-1] + size)
        return self._check(time)

    def update(
        self, time: int, snapshot: bool, before: Mapping[int, int]
    ) -> Event | None:
        best = self.side.best
        if snapshot or best != self.key:
            self.key = best
            self.size = 0 if best is None else self.side.sizes[best]
            self._start(time)
            return None
        if best is None or best not in before:
            return None
        size, old = self.side.sizes[best], self.size
        if size == old:
            return None
        self.size = size
        if size > old:
            support = self.support(time)
            if support is not None:
                self.rises.append(support)
                self.counted(time)
        self._show(time, size)
        return self._check(time)

    def _check(self, time: int) -> Event | None:
        """Is there a stretch of at most 60 seconds, ending now, with three counted
        rises and their trades, and twice the largest size shown in it traded?"""
        if len(self.rises) < REFILLS:
            return None
        latest_start = self.rises[-REFILLS]  # the stretch must hold this trade
        since = time - WINDOW
        if self.times[latest_start] < since:
            return None
        shown = self.shown
        while len(shown) > 1 and shown[1][1] <= since:
            del shown[0]  # no stretch from now on reaches it
        earliest = bisect_left(self.times, since)
        total = self.volume[-1]
        for first, _, size in shown:
            first = max(first, earliest)
            if first > latest_start:
                break
            if total - self.volume[first] >= REFILL_TIMES * size:
                key = self.key
                assert key is not None
                event = Event("B", key, self.start, time, self.since, self.clock.mark)
                self._start(time)  # P1: evidence is used once
                return event
        return None


class GridRefill(Refill):
    """Detector B on the recorder-like view. A trade's own 100 ms window decides
    whether it comes before a rise seen at that window's end: no under the main
    rule ("certain"), yes under the second ("possible"). Clarification 1, A3."""

    __slots__ = ()

    def __init__(self, side: Side, clock: Clock, certain: bool) -> None:
        self.lag = GRID if certain else 0
        super().__init__(side, clock)

    def support(self, time: int) -> int | None:
        at = bisect_left(self.times, time - self.lag) - 1
        if at >= self.next_trade and time - self.times[at] <= SECOND:
            return at
        return None

    def counted(self, time: int) -> None:
        # Under the main rule a trade of the step's own window comes after the step.
        self.next_trade = bisect_left(self.times, time - self.lag)


# ---- C: large size placed behind the best, then pulled ---------------------------------


@dataclass(slots=True)
class Wall:
    start: int
    peak: int
    since: list[Mark]  # one mark and one figure per run: main, +100 ms, -100 ms
    traded: list[int]


class Past:
    """The last second of updates of one side: when, the typical size after it, and
    what the changed levels held before it."""

    __slots__ = ("steps",)

    def __init__(self) -> None:
        self.steps: deque[tuple[int, int | None, Mapping[int, int]]] = deque()

    def add(
        self, time: int, snapshot: bool, typical: int | None, before: Mapping[int, int]
    ) -> None:
        if snapshot:  # a reset is not a rise: nothing before it counts
            self.steps.clear()
        self.steps.append((time, typical, before))
        # Keep one step from before the second: its state held into it.
        while len(self.steps) > 2 and self.steps[1][0] < time - SECOND:
            self.steps.popleft()

    def states(self, key: int, size: int) -> Iterator[tuple[int, int, int, int | None]]:
        """Earlier states of a level, latest first: from when, until when, its size,
        and twice the typical size then."""
        steps = self.steps
        for at in range(len(steps) - 1, 0, -1):
            until, _, before = steps[at]
            size = before.get(key, size)
            yield steps[at - 1][0], until, size, steps[at - 1][1]


class Walls:
    """Walls of one side for one large-level multiple. ``grid`` is 100 ms on the
    recorder-like view, where a state is seen at grid times only."""

    __slots__ = ("clocks", "grid", "multiple", "past", "side", "typical", "walls")

    def __init__(
        self,
        side: Side,
        past: Past,
        clocks: list[Clock],
        multiple: int = LARGE,
        grid: int = 0,
    ) -> None:
        self.side, self.past, self.clocks = side, past, clocks
        self.multiple, self.grid = multiple, grid
        self.walls: dict[int, Wall] = {}
        self.typical: int | None = None  # twice the typical size at the last update

    def trade(self, key: int, size: int, run: int) -> None:
        wall = self.walls.get(key)
        if wall is not None:
            wall.traded[run] += size

    def _rose(self, key: int, size: int, time: int) -> bool:
        """Was the level, at most a second ago, below twice the typical size and
        smaller than now?"""
        for since, until, earlier, typical in self.past.states(key, size):
            holds = self.grid or SMALL_UNTIL_CHANGED
            seen = until - self.grid if holds else since
            if time - seen > SECOND:
                return False
            if typical is not None and earlier < typical and earlier < size:
                return True
        return False

    def update(
        self,
        time: int,
        snapshot: bool,
        typical: int | None,
        risen: list[tuple[int, int]],
        before: Mapping[int, int],
    ) -> list[Event | None]:
        """After an update; ``past`` already holds it. ``risen``: changed near levels
        that may be large. Returns, wall by wall, one entry per run: the event, or
        None where too much was traded at the price."""
        side, walls = self.side, self.walls
        found: list[Event | None] = []
        if snapshot:
            walls.clear()
        elif walls:
            best, sizes = side.best, side.sizes
            ended = []
            for key, wall in walls.items():
                size = sizes.get(key, 0)
                if size > wall.peak:
                    wall.peak = size
                if best is None or best >= key or time > wall.start + WINDOW:
                    ended.append(key)
                elif typical is not None and size < typical and size < wall.peak:  # P2
                    ended.append(key)
                    found += [
                        Event("C", key, wall.start, time, since, clock.mark)
                        if PULLED_TRADED * traded <= wall.peak
                        else None
                        for clock, since, traded in zip(
                            self.clocks, wall.since, wall.traded, strict=True
                        )
                    ]
            for key in ended:
                del walls[key]
        previous, self.typical = self.typical, typical
        if typical is None or snapshot:
            return found
        multiple = self.multiple
        for key, size in risen:
            if 2 * size >= multiple * typical and not is_large(
                before[key], previous, multiple
            ):
                self._place(key, size, time)
        if previous is not None and typical < previous:
            # Levels that became large because the typical size fell.
            near = side.near
            lowest = -(-multiple * typical // 2)
            highest = -(-multiple * previous // 2)
            for entry in near[
                bisect_left(near, lowest << SHIFT) : bisect_left(near, highest << SHIFT)
            ]:
                key = (entry & MASK) - OFFSET
                if key not in before:
                    self._place(key, entry >> SHIFT, time)
        return found

    def _place(self, key: int, size: int, time: int) -> None:
        """The level has just become large: is it a wall?"""
        side = self.side
        if key in self.walls or not side.low <= key <= side.high:
            return
        if bisect_left(side.prices, key) < LEVELS_BEHIND:
            return
        if self._rose(key, size, time):
            marks = [clock.mark for clock in self.clocks]
            self.walls[key] = Wall(time, size, marks, [0] * len(marks))
