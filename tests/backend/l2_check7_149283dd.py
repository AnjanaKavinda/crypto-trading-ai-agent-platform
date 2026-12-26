"""Check 7 of ``l2-free-pilot-v1`` stage 1 as it was at commit 149283dd: slow, and
the yardstick for the fast one (#516). Kept for ``test_l2_stage1_speed_516.py`` only.

The one change: an update's rows now come split by side, so ``Tape.add`` puts them
back into one list.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from trading_platform_api.research.l2_book import (
    Book,
    Trade,
    Update,
    band,
    plain_twice_typical,
)
from trading_platform_api.research.l2_detect import (
    ABSORB_SHARE,
    ABSORB_TRADES,
    GRID,
    LARGE,
    LEVELS_BEHIND,
    PULLED_TRADED,
    REFILL_TIMES,
    REFILLS,
    SECOND,
    WINDOW,
    Event,
)

KEEP = WINDOW + 3 * SECOND  # what is held: a window, the second before it, and room
COPY_EVERY = 2 * SECOND


@dataclass(frozen=True, slots=True)
class OldUpdate:
    time: int
    snapshot: bool
    rows: list[tuple[int, int, int]]  # side, key, size


@dataclass(frozen=True, slots=True)
class State:
    """The book after an update, or at a grid time, as one price sees it. Do not
    keep it: the replay goes on changing the same levels."""

    time: int
    snapshot: bool
    sizes: tuple[dict[int, int], dict[int, int]]
    side: int
    size: int  # at the price
    better: int  # occupied levels better than the price

    @property
    def limits(self) -> tuple[int, int] | None:
        ask, bid = self.sizes
        return band(self.side, min(ask) - min(bid)) if ask and bid else None

    @property
    def typical(self) -> int | None:
        limits = self.limits
        if limits is None:
            return None
        return plain_twice_typical(self.sizes[self.side], *limits)


class Tape:
    """The last minute of raw updates and trades, and full copies of the book."""

    def __init__(self) -> None:
        self.updates: deque[OldUpdate] = deque()
        self.copies: deque[tuple[int, dict[int, int], dict[int, int]]] = deque()
        self.walls: dict[tuple[int, int, int, int, bool], WallFacts | None] = {}

    def add(self, update: Update, book: Book) -> None:
        """After ``book`` has taken ``update``."""
        time = update.time
        rows = [(side, *row) for side in (0, 1) for row in update.rows[side]]
        self.updates.append(OldUpdate(time, update.snapshot, rows))
        if not self.copies or time - self.copies[-1][0] >= COPY_EVERY:
            ask, bid = book.sides
            self.copies.append((time, dict(ask.sizes), dict(bid.sizes)))
            while len(self.copies) > 1 and self.copies[1][0] < time - KEEP:
                self.copies.popleft()
            oldest = self.copies[0][0]
            while self.updates[0].time <= oldest and len(self.updates) > 1:
                self.updates.popleft()

    def states(
        self, start: int, end: int, side: int, key: int, grid: bool = False
    ) -> Iterator[State]:
        """The state in force at ``start``, then every later one up to ``end``. On the
        grid a state's time is the first grid time after its rows."""

        def stamp(time: int) -> int:
            return time // GRID * GRID + GRID if grid else time

        copy = next(
            (c for c in reversed(self.copies) if stamp(c[0]) <= start), self.copies[0]
        )
        steps: list[tuple[int, list[OldUpdate]]] = [(stamp(copy[0]), [])]
        for update in self.updates:
            if update.time <= copy[0]:
                continue
            time = stamp(update.time)
            if time > end:
                break
            if time == steps[-1][0]:
                steps[-1][1].append(update)
            else:
                steps.append((time, [update]))
        first = max((n for n, step in enumerate(steps) if step[0] <= start), default=0)
        sizes = (dict(copy[1]), dict(copy[2]))
        own = sizes[side]
        better = {other for other in own if other < key}
        for number, (time, updates) in enumerate(steps):
            snapshot = False
            for update in updates:
                if update.snapshot:
                    snapshot = True
                    for levels in sizes:
                        levels.clear()
                    better.clear()
                for which, level, size in update.rows:
                    if size:
                        sizes[which][level] = size
                    else:
                        sizes[which].pop(level, None)
                    if which == side and level < key:
                        if size:
                            better.add(level)
                        else:
                            better.discard(level)
            if number >= first:
                yield State(time, snapshot, sizes, side, own.get(key, 0), len(better))


class Trades:
    """The last minute of one run's trades, numbered, at that run's times."""

    def __init__(self) -> None:
        self.held: deque[tuple[int, Trade]] = deque()
        self.count = 0

    def add(self, trade: Trade) -> None:
        self.count += 1
        self.held.append((self.count, trade))
        while self.held[0][1][0] < trade[0] - KEEP:
            self.held.popleft()

    def between(self, side: int, event: Event) -> list[tuple[int, int]]:
        """(time, size) of the trades at the event's price after its first mark and
        up to its second."""
        after, last = event.since[1], event.until[1]
        return [
            (trade[0], trade[3])
            for number, trade in self.held
            if after < number <= last and trade[1] == side and trade[2] == event.key
        ]


def holds(
    event: Event,
    side: int,
    tape: Tape,
    trades: Trades,
    multiple: int = LARGE,
    lag: int = 0,
    grid: bool = False,
) -> bool:
    """The event stands when it is worked out again."""
    if event.detector == "A":
        return absorption(event, side, tape, trades, multiple)
    if event.detector == "B":
        return refill(event, side, tape, trades, lag, grid)
    return wall(event, side, tape, trades, multiple, grid)


def absorption(
    event: Event, side: int, tape: Tape, trades: Trades, multiple: int
) -> bool:
    shown = 0
    states = tape.states(event.since[0], event.until[0], side, event.key)
    for number, state in enumerate(states):
        if state.better or not state.size or (number and state.snapshot):
            return False
        if number == 0:
            shown, typical = state.size, state.typical
            if typical is None or 2 * shown < multiple * typical:
                return False
    hits = trades.between(side, event)
    if not hits or hits[-1][0] != event.time or event.time - event.start > WINDOW:
        return False

    def met(count: int) -> bool:
        volume = sum(size for _, size in hits[:count])
        return count >= ABSORB_TRADES and ABSORB_SHARE * volume >= shown

    return met(len(hits)) and not met(len(hits) - 1)


Item = tuple[int, int, int]  # time, what it is, size
TRADE, SHOWN, GRID_TRADE = 0, 1, 2  # in the order they take at one moment


def refill(
    event: Event, side: int, tape: Tape, trades: Trades, lag: int, grid: bool
) -> bool:
    start = max(event.since[0], event.until[0] - WINDOW - 2 * SECOND)
    line: list[Item] = []
    for state in tape.states(start, event.until[0], side, event.key, grid):
        if state.better or not state.size or (line and state.snapshot):
            return False
        line.append((state.time, SHOWN, state.size))
    begins = line[0][0]
    kind = GRID_TRADE if grid else TRADE
    hits = [(time, kind, size) for time, size in trades.between(side, event)]
    # Trades after the evidence began come after the state it began in.
    rest = [hit for hit in hits if hit[0] >= begins] + line[1:]
    line = [line[0], *sorted(rest, key=lambda item: item[:2])]
    return refilled(line, lag) and not refilled(line[:-1], lag)


def refilled(line: Sequence[Item], lag: int) -> bool:
    """Is there a stretch of at most 60 seconds, ending with the last item, that
    meets both conditions? Forward: which rises count, and on which trade.
    Backward: every possible start."""
    supports: set[int] = set()
    standing: list[int] = []  # the size shown just before each item
    hits: list[tuple[int, int]] = []  # position and time of the trades so far
    used = shown = 0
    for at, (time, kind, size) in enumerate(line):
        standing.append(shown)
        if kind != SHOWN:
            hits.append((at, time))
            continue
        if at and size > shown:
            earlier = [hit for hit in hits if hit[1] < time - lag] if lag else hits
            free = [hit for hit in earlier[used:] if time - hit[1] <= SECOND]
            if free:
                supports.add(free[-1][0])
                used = len(earlier)
        shown = size
    end = line[-1][0]
    volume = largest = counted = 0
    for at in range(len(line) - 1, 0, -1):
        time, kind, size = line[at]
        if time < end - WINDOW:
            break
        if kind == SHOWN:
            largest = max(largest, size)
            continue
        volume += size
        counted += at in supports
        if counted >= REFILLS and volume >= REFILL_TIMES * max(largest, standing[at]):
            return True
    return False


@dataclass(frozen=True, slots=True)
class WallFacts:
    """What the book alone says about a wall's life; the same for every run."""

    size: int  # when it became large
    typical: int  # twice the typical size then
    peak: int


def wall_facts(event: Event, side: int, tape: Tape, grid: bool) -> WallFacts | None:
    """Placed after a rise, near and behind the best, never reached, and fallen at
    the event and not before. None when any of it is not so."""
    small: int | None = None  # the smallest size that was small within the second
    before: int | None = None  # that of the state before, whose end is not known yet
    size = typical = peak = previous = 0
    start = event.start - SECOND
    for state in tape.states(start, event.until[0], side, event.key, grid):
        if not size and before is not None:
            if event.start - state.time < SECOND:  # in force until this state
                small = before if small is None else min(small, before)
            before = None
        if state.time < event.start:
            if state.snapshot:
                small = None
            if small is None or state.size < small:
                now = state.typical
                before = state.size if now is not None and state.size < now else None
            continue
        if not size:
            now, limits = state.typical, state.limits
            if state.time != event.start or now is None or limits is None:
                return None
            if (
                small is None
                or small >= state.size
                or state.snapshot
                or not limits[0] <= event.key <= limits[1]
                or state.better < LEVELS_BEHIND
            ):
                return None
            size = peak = previous = state.size
            typical = now
            continue
        # The best price reached the wall when no occupied level is better.
        if state.snapshot or not state.better:
            return None
        peak = max(peak, state.size)
        last = state.time == event.until[0]
        if last or state.size != previous:
            now = state.typical
            fallen = now is not None and state.size < now and state.size < peak
            if fallen != last:
                return None
        previous = state.size
    return WallFacts(size, typical, peak) if size else None


def wall(
    event: Event, side: int, tape: Tape, trades: Trades, multiple: int, grid: bool
) -> bool:
    name = (side, event.key, event.start, event.time, grid)
    if name not in tape.walls:  # the runs share a wall: one replay serves them all
        if len(tape.walls) > 1000:
            tape.walls.clear()
        tape.walls[name] = wall_facts(event, side, tape, grid)
    facts = tape.walls[name]
    traded = sum(size for _, size in trades.between(side, event))
    return (
        facts is not None
        and 2 * facts.size >= multiple * facts.typical
        and event.time - event.start <= WINDOW
        and PULLED_TRADED * traded <= facts.peak
    )
