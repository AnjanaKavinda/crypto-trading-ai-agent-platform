"""Detectors A, B and C of ``l2-free-pilot-v1`` (#516), section 3 of the approved
text with clarifications 1, 2 and 3.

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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import NamedTuple

from trading_platform_api.research.l2_book import FAR, MASK, OFFSET, SHIFT, Side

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

Mark = tuple[int, int]  # the last update's time, and how many trades have passed


class Clock:
    """Where one run stands: shared by its detectors, moved on by the day's loop."""

    __slots__ = ("trades", "update")

    def __init__(self) -> None:
        self.update = self.trades = 0

    @property
    def mark(self) -> Mark:
        return self.update, self.trades


class Event(NamedTuple):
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
        self._open(key, time, self.clock.mark)  # evidence is used once (P1)
        return event

    def update(self, time: int, snapshot: bool) -> None:
        """After an update. A snapshot ends the window, and one may start there (P5)."""
        best = self.side.best
        if self.key is not None and self.key == best and not snapshot:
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
                self._start(time)  # evidence is used once (P1)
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
    number: int  # in the order they were placed


class Past:
    """The last second of updates of one side: when, the typical size after it, and
    what the changed levels held before it."""

    __slots__ = ("rose", "steps")

    def __init__(self) -> None:
        self.rose: dict[int, bool] = {}  # asked since the last update, by level
        self.steps: deque[tuple[int, int | None, Mapping[int, int]]] = deque()

    def add(
        self, time: int, snapshot: bool, typical: int | None, before: Mapping[int, int]
    ) -> None:
        self.rose.clear()
        if snapshot:  # a reset is not a rise: nothing before it counts
            self.steps.clear()
        self.steps.append((time, typical, before))
        # Keep one step from before the second: its state held into it.
        while len(self.steps) > 2 and self.steps[1][0] < time - SECOND:
            self.steps.popleft()

    def has_risen(self, key: int, size: int, time: int) -> bool:
        """Was there a moment in the second before now at which the size then in
        force was below twice the typical size then in force, and smaller than now?
        Both hold from one update until the next (clarification 3, P3)."""
        found = self.rose.get(key)
        if found is None:
            found = self.rose[key] = self._look_back(key, size, time)
        return found

    def _look_back(self, key: int, size: int, time: int) -> bool:
        earlier = size
        later: tuple[int, int | None, Mapping[int, int]] | None = None
        for step in reversed(self.steps):
            if later is not None:
                until, _, before = later
                if time - until >= SECOND:  # replaced before that second began
                    return False
                earlier = before.get(key, earlier)
                typical = step[1]
                if typical is not None and earlier < typical and earlier < size:
                    return True
            later = step
        return False


class Walls:
    """Walls of one side for one large-level multiple, on either view.

    Hundreds can stand at once. An update looks only at those it can end: the ones
    whose level changed, whose minute is over, that the best price has reached, or
    that lie below their peak when the typical size has come above them."""

    __slots__ = ("clocks", "count", "dented", "lowest", "multiple", "nearest", "order",
                 "past", "quiet", "side", "typical", "walls")  # fmt: skip

    def __init__(
        self,
        side: Side,
        past: Past,
        clocks: list[Clock],
        multiple: int = LARGE,
        quiet: Sequence[TenMinutes] | None = None,
    ) -> None:
        self.side, self.past, self.clocks = side, past, clocks
        # What each run has kept: an event that it would drop is not made.
        self.quiet = quiet or [TenMinutes() for _ in clocks]
        self.multiple = multiple
        self.typical: int | None = None  # twice the typical size at the last update
        self.count = 0
        self.clear()

    def clear(self) -> None:
        self.walls: dict[int, Wall] = {}
        self.order: deque[tuple[int, int]] = deque()  # start and key, oldest first
        self.dented: dict[int, int] = {}  # walls below their peak: the size now
        # At or below every wall's price, and every dented size: nothing can have
        # been reached, or have fallen, while the best or the typical size is not
        # beyond it.
        self.nearest = self.lowest = FAR

    def drop(self, key: int) -> None:
        del self.walls[key]
        self.dented.pop(key, None)

    def trade(self, key: int, size: int, run: int) -> None:
        wall = self.walls.get(key)
        if wall is not None:
            wall.traded[run] += size

    def _end(
        self, time: int, typical: int | None, before: Mapping[int, int]
    ) -> list[tuple[int, Event]]:
        """The walls that this update ends; those that fell are the events."""
        walls, dented, order = self.walls, self.dented, self.order
        best, sizes = self.side.best, self.side.sizes
        if best is None:
            self.clear()
            return []
        for key in [key for key in before if key in walls]:
            size, wall = sizes.get(key, 0), walls[key]
            if size >= wall.peak:
                wall.peak = size
                dented.pop(key, None)
            else:
                dented[key] = size
                if size < self.lowest:
                    self.lowest = size
        while order and time > order[0][0] + WINDOW:
            start, key = order.popleft()
            old = walls.get(key)
            if old is not None and old.start == start:
                self.drop(key)
        if best >= self.nearest:
            for key in [key for key in walls if key <= best]:
                self.drop(key)
            self.nearest = min(walls, default=FAR)
        if typical is None or self.lowest >= typical:
            return []
        found: list[tuple[int, Event]] = []
        fallen = [key for key, size in dented.items() if size < typical]
        for key in sorted(fallen, key=lambda key: walls[key].number):
            wall = walls[key]
            for run, quiet in enumerate(self.quiet):
                kept = quiet.last.get(key)
                if kept is not None and time - kept < QUIET:
                    continue
                if PULLED_TRADED * wall.traded[run] > wall.peak:
                    continue
                mark = self.clocks[run].mark
                event = Event("C", key, wall.start, time, wall.since[run], mark)
                found.append((run, event))
            self.drop(key)
        self.lowest = min(dented.values(), default=FAR)
        return found

    def update(
        self,
        time: int,
        snapshot: bool,
        typical: int | None,
        risen: list[tuple[int, int]],
        before: Mapping[int, int],
    ) -> list[tuple[int, Event]]:
        """After an update; ``past`` already holds it. ``risen``: changed near levels
        that may be large. Returns the events, wall by wall, each with its run. There
        is none where too much was traded at the price, or within the ten minutes."""
        side = self.side
        found: list[tuple[int, Event]] = []
        if snapshot:
            self.clear()
        elif self.walls:
            found = self._end(time, typical, before)
        previous, self.typical = self.typical, typical
        if typical is None or snapshot:
            return found
        multiple, walls = self.multiple, self.walls
        # Large: at least this size now; it was large before from that size on.
        now, then = (
            multiple * typical,
            None if previous is None else multiple * previous,
        )
        for key, size in risen:
            if 2 * size >= now and (then is None or 2 * before[key] < then):
                if key not in walls:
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
                if key not in before and key not in walls:
                    self._place(key, entry >> SHIFT, time)
        return found

    def _place(self, key: int, size: int, time: int) -> None:
        """The level has just become large: is it a wall?"""
        side = self.side
        if not side.low <= key <= side.high:
            return
        prices = side.prices
        if len(prices) < LEVELS_BEHIND or prices[LEVELS_BEHIND - 1] >= key:
            return
        if self.past.has_risen(key, size, time):
            marks = [clock.mark for clock in self.clocks]
            self.count += 1
            self.walls[key] = Wall(time, size, marks, [0] * len(marks), self.count)
            self.order.append((time, key))
            if key < self.nearest:
                self.nearest = key
