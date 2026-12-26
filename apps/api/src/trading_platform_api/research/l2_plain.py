"""Check 7 of ``l2-free-pilot-v1`` stage 1 (#516): every event worked out a second
time, from the rows of its own window, before it is written.

Nothing here is shared with the detectors' running state. The raw rows are replayed
once more into a book of their own, and one replay serves every event: it remembers
for the last minute, update by update, the best and third best price, the sizes of
the near levels, and every row by its price. An event is then answered from its own
updates, every one of them; each typical size is a fresh sort of the sizes held for
that update, made when an event first needs it.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right, insort
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import compress, repeat
from operator import itemgetter

from trading_platform_api.research.l2_book import Trade, Update, band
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
TRIM_EVERY = 10 * SECOND
ARRANGE_EVERY = 16  # updates
FAR = 1 << 100  # beyond every price: "there is no such level"
EXACT = 1 << 53  # every whole number up to here is a float without any loss

Row = tuple[int, int]


class Levels:
    """One side of the second book, and what is remembered of each update.

    As many levels may lie far away as the feed likes: only those up to ``edge`` are
    kept sorted, and nothing is copied for a level that does not change."""

    __slots__ = ("before", "best", "edge", "high", "low", "near", "near_sizes",
                 "nth", "prices", "sizes", "sorts")  # fmt: skip

    def __init__(self) -> None:
        self.sizes: dict[int, int] = {}
        self.prices: list[int] = []  # up to ``edge``, best first
        self.edge = FAR
        self.near: dict[int, float] = {}  # the levels with low <= key <= high
        self.low, self.high = 0, -1
        self.sorts = 0  # typical sizes asked for since ``near`` was arranged
        # One entry per update held:
        self.before: list[dict[int, int]] = []  # what each level with a row held
        self.best: list[int] = []
        self.nth: list[int] = []  # the best price but two (LEVELS_BEHIND), if sorted
        # The near sizes, or twice the typical size once it was asked for.
        self.near_sizes: list[list[float] | int | None] = []

    def apply(self, snapshot: bool, rows: Sequence[Row]) -> None:
        sizes, prices, near = self.sizes, self.prices, self.near
        if snapshot:  # every level is gone until its own row says otherwise
            before = {key: 0 for key, _ in rows} | sizes
            sizes.clear()
            sizes.update(rows)
            for key in [key for key, size in sizes.items() if not size]:
                del sizes[key]
            near.clear()
            self.low, self.high = 0, -1
            self.sort_to(FAR)
        else:
            before = {}
            low, high, edge = self.low, self.high, self.edge
            for key, size in rows:
                old = sizes.get(key, 0)
                if key not in before:
                    before[key] = old
                if size == old:
                    continue
                if size:
                    sizes[key] = size
                    if not old and key <= edge:
                        insort(prices, key)
                    if low <= key <= high:
                        near[key] = float(size) if size <= EXACT else size
                else:
                    del sizes[key]
                    if key <= edge:
                        del prices[bisect_left(prices, key)]
                    if low <= key <= high:
                        del near[key]
            if not prices and sizes:  # only far levels are left
                self.sort_to(FAR)
        self.before.append(before)

    def sort_to(self, edge: int) -> None:
        """Sort the levels up to ``edge``, and the best one wherever it lies."""
        self.edge = edge = max(edge, min(self.sizes, default=edge))
        self.prices[:] = sorted(key for key in self.sizes if key <= edge)

    def between(self, low: int, high: int) -> list[int]:
        prices = self.prices
        return prices[bisect_left(prices, low) : bisect_right(prices, high)]

    def move(self, low: int, high: int) -> None:
        """The near book is now low to high."""
        if low == self.low and high == self.high:
            return
        near, sizes = self.near, self.sizes
        width = (high - low) // 4
        far = max(high + 4 * width, self.prices[0] if self.prices else high)
        if low <= high and not high <= self.edge <= far:
            self.sort_to(high + width)  # rare: every level is looked at again
            near.clear()
            self.low, self.high = 0, -1
        for key in self.between(self.low, min(low - 1, self.high)):
            near.pop(key, None)
        for key in self.between(max(high + 1, self.low), self.high):
            near.pop(key, None)
        for key in self.between(low, min(self.low - 1, high)):
            size = sizes[key]
            near[key] = float(size) if size <= EXACT else size
        for key in self.between(max(self.high + 1, low), high):
            size = sizes[key]
            near[key] = float(size) if size <= EXACT else size
        self.low, self.high = low, high

    def remember(self) -> None:
        prices = self.prices
        if self.sorts and len(self.best) % ARRANGE_EVERY == 0:
            # Only the order in memory: sizes that lie nearly in order are sorted
            # several times faster. Every one of them is still sorted each time.
            self.near = dict(sorted(self.near.items(), key=itemgetter(1)))
            self.sorts = 0
        self.best.append(prices[0] if prices else FAR)
        behind = len(prices) >= LEVELS_BEHIND
        self.nth.append(prices[LEVELS_BEHIND - 1] if behind else FAR)
        self.near_sizes.append(list(self.near.values()))

    def forget(self, count: int) -> None:
        """Drop the oldest ``count`` updates."""
        del self.best[:count], self.nth[:count]
        del self.near_sizes[:count], self.before[:count]

    def history(self, key: int, first: int, last: int) -> list[Row]:
        """The size of a level after the held update ``first``, then after each one
        up to ``last`` that has a row for it. Read from the rows: a size stands
        until the next row, which says what it replaced."""
        rows = self.before[first + 1 :]
        has = map(dict.__contains__, rows, repeat(key))
        changed = list(compress(range(first + 1, len(self.before)), has))
        starts = [first, *changed]
        sizes = [self.before[at][key] for at in changed]
        sizes.append(self.sizes.get(key, 0))
        return [
            (at, size) for at, size in zip(starts, sizes, strict=True) if at <= last
        ]


def size_at(history: Sequence[Row], at: int) -> int:
    return history[bisect_right(history, (at, FAR)) - 1][1]


class Tape:
    """The second replay: the raw rows and nothing else. Updates are numbered."""

    def __init__(self) -> None:
        self.sides = (Levels(), Levels())
        self.first = self.count = 0  # the oldest update held, and how many so far
        self.times: list[int] = []
        self.resets: list[int] = []  # the numbers of the snapshots
        # On the grid: a grid time, and the last update it shows.
        self.grid_times: list[int] = []
        self.grid_last: list[int] = []
        self.trimmed = 0
        self.walls: dict[tuple[int, int, int, int, bool], WallFacts | None] = {}

    def add(self, update: Update) -> None:
        number, time = self.count, update.time
        self.count += 1
        ask, bid = sides = self.sides
        if update.snapshot:
            self.resets.append(number)
        for levels, rows in zip(sides, update.rows, strict=True):
            levels.apply(update.snapshot, rows)
        if ask.prices and bid.prices:
            twice_mid = ask.prices[0] - bid.prices[0]  # a bid's key is negative
            for which, levels in enumerate(sides):
                levels.move(*band(which, twice_mid))
        else:
            for levels in sides:
                levels.move(0, -1)
        for levels in sides:
            levels.remember()
        self.times.append(time)
        shown = time // GRID * GRID + GRID
        if self.grid_times and self.grid_times[-1] == shown:
            self.grid_last[-1] = number
        else:
            self.grid_times.append(shown)
            self.grid_last.append(number)
        if time - self.trimmed >= TRIM_EVERY:
            self.trimmed = time
            self._trim(time - KEEP)

    def _trim(self, oldest: int) -> None:
        """Keep the update in force at ``oldest`` and every later one."""
        count = bisect_right(self.times, oldest) - 1
        if count <= 0:
            return
        del self.times[:count]
        self.first += count
        for levels in self.sides:
            levels.forget(count)
        del self.resets[: bisect_left(self.resets, self.first)]
        gone = bisect_left(self.grid_last, self.first)
        del self.grid_times[:gone], self.grid_last[:gone]

    def span(self, start: int, end: int, grid: bool) -> tuple[int, int]:
        """The positions of the state in force at ``start``, or the oldest held, and
        of the last one up to ``end``. On the grid a state's time is the first grid
        time after its rows."""
        times = self.grid_times if grid else self.times
        return max(bisect_right(times, start) - 1, 0), bisect_right(times, end) - 1

    def reset_after(self, number: int, last: int) -> bool:
        """Was there a snapshot after update ``number`` and up to ``last``?"""
        at = bisect_right(self.resets, number)
        return at < len(self.resets) and self.resets[at] <= last

    def typical(self, side: int, number: int) -> int | None:
        """Twice the typical size after an update: a fresh sort, made once."""
        levels = self.sides[side]
        held = levels.near_sizes
        found = held[number - self.first]
        if isinstance(found, list):
            levels.sorts += 1
            found.sort()  # exact: see ``EXACT``; floats only because they sort fast
            middle = len(found) // 2
            if not found:
                found = None
            elif len(found) % 2:
                found = 2 * int(found[middle])
            else:
                found = int(found[middle - 1]) + int(found[middle])
            held[number - self.first] = found
        return found


class Trades:
    """The last minute of one run's trades, numbered, at that run's times."""

    def __init__(self) -> None:
        self.held: deque[tuple[int, int]] = deque()  # number, time
        self.count = 0
        # By side and price: the numbers, and (time, size).
        self.prices: dict[tuple[int, int], tuple[list[int], list[Row]]] = {}
        self.trimmed = 0

    def add(self, trade: Trade) -> None:
        time, side, key, size = trade
        self.count += 1
        held = self.held
        held.append((self.count, time))
        while held[0][1] < time - KEEP:
            held.popleft()
        found = self.prices.get((side, key))
        if found is None:
            found = self.prices[(side, key)] = ([], [])
        found[0].append(self.count)
        found[1].append((time, size))
        if time - self.trimmed >= TRIM_EVERY:
            self.trimmed = time
            for name, (numbers, rows) in list(self.prices.items()):
                gone = bisect_left(numbers, held[0][0])
                if gone == len(numbers):
                    del self.prices[name]
                else:
                    del numbers[:gone], rows[:gone]

    def between(self, side: int, event: Event) -> list[Row]:
        """(time, size) of the trades at the event's price after its first mark and
        up to its second, of those held."""
        found = self.prices.get((side, event.key))
        if found is None:
            return []
        numbers, rows = found
        after = max(event.since[1], self.held[0][0] - 1)
        return rows[
            bisect_right(numbers, after) : bisect_right(numbers, event.until[1])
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
    levels, first = tape.sides[side], tape.first
    begin, end = tape.span(event.since[0], event.until[0], False)
    if end < begin or tape.reset_after(first + begin, first + end):
        return False
    best = levels.best[begin : end + 1]
    if min(best) != event.key or max(best) != event.key:  # the best throughout
        return False
    shown = levels.history(event.key, begin, begin)[0][1]
    typical = tape.typical(side, first + begin)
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
    levels = tape.sides[side]
    begin, end = tape.span(start, event.until[0], grid)
    if end < begin:
        return False
    # The update each state shows, and its time.
    if grid:
        numbers: Sequence[int] = tape.grid_last[begin : end + 1]
        times = tape.grid_times[begin : end + 1]
    else:
        numbers = range(tape.first + begin, tape.first + end + 1)
        times = tape.times[begin : end + 1]
    first, last = numbers[0], numbers[-1]
    if tape.reset_after(first, last):
        return False
    best = [levels.best[number - tape.first] for number in numbers]
    if min(best) != event.key or max(best) != event.key:  # the best throughout
        return False
    # The states with rows at the price. Between them the size stands still; the
    # first and the last two are kept because the stretch may begin or end there.
    history = levels.history(event.key, first - tape.first, last - tape.first)
    seen = {0, len(numbers) - 1, max(len(numbers) - 2, 0)}
    seen |= {bisect_left(numbers, tape.first + at) for at, _ in history[1:]}
    line: list[Item] = [
        (times[at], SHOWN, size_at(history, numbers[at] - tape.first))
        for at in sorted(seen)
    ]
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
    earlier = 0  # how many of them come before a rise seen now
    for at, (time, kind, size) in enumerate(line):
        standing.append(shown)
        if kind != SHOWN:
            hits.append((at, time))
            continue
        if at and size > shown:
            if lag:
                while earlier < len(hits) and hits[earlier][1] < time - lag:
                    earlier += 1
            else:
                earlier = len(hits)
            # The latest of them, if no rise has used it: at most 1 second before.
            if earlier > used and time - hits[earlier - 1][1] <= SECOND:
                supports.add(hits[earlier - 1][0])
                used = earlier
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
    levels, first, key = tape.sides[side], tape.first, event.key
    begin, end = tape.span(event.start - SECOND, event.until[0], grid)
    times = tape.grid_times if grid else tape.times
    placed = bisect_left(times, event.start)
    if placed == begin or placed > end or times[placed] != event.start:
        return None
    # The updates that the states show, by their place among those held.
    if grid:
        shown: Sequence[int] = [at - first for at in tape.grid_last[begin : end + 1]]
    else:
        shown = range(begin, end + 1)
    now, placed = shown[placed - begin], placed - begin
    # No snapshot in the state in which it became large, nor later.
    if tape.reset_after(first + shown[placed - 1], first + shown[-1]):
        return None
    # That state: large, near, and behind enough occupied levels.
    history = levels.history(key, shown[0], shown[-1])
    size = size_at(history, now)
    if not size or levels.nth[now] >= key:
        return None
    ask, bid = (one.best[now] for one in tape.sides)
    low, high = band(side, ask - bid)
    # Its life: never the best price or beyond it.
    if grid:
        life = [levels.best[at] for at in shown[placed + 1 :]]
    else:
        life = levels.best[now + 1 : end + 1]
    if not low <= key <= high or max(life, default=-FAR) >= key:
        return None
    typical = tape.typical(side, first + now)
    if typical is None or not was_small(history, shown[:placed], size, side, tape):
        return None
    # Every state in which its size changed, and the last one: fallen there only.
    peak = previous = size
    changed = {bisect_left(shown, at) for at, _ in history if at > now}
    if len(shown) - 1 > placed:
        changed.add(len(shown) - 1)
    for place in sorted(changed):
        held = size_at(history, shown[place])
        ends = times[begin + place] == event.until[0]
        if ends or held != previous:
            peak = max(peak, held)
            fallen = held < peak
            if fallen:
                then = tape.typical(side, first + shown[place])
                fallen = then is not None and held < then
            if fallen != ends:
                return None
        previous = held
    return WallFacts(size, typical, peak)


def was_small(
    history: Sequence[Row], shown: Sequence[int], size: int, side: int, tape: Tape
) -> bool:
    """Was the level, in one of these states and since the last snapshot, smaller
    than ``size`` and below twice the typical size of that state?"""
    first = tape.first
    reset = bisect_right(tape.resets, first + shown[-1]) - 1
    since = tape.resets[reset] - first if reset >= 0 else 0
    smaller = [
        (at, held)
        for at in shown
        if at >= since and (held := size_at(history, at)) < size
    ]
    # One such state is enough: those whose typical size is known come first.
    known = tape.sides[side].near_sizes
    smaller.sort(key=lambda state: isinstance(known[state[0]], list))
    for at, held in smaller:
        typical = tape.typical(side, first + at)
        if typical is not None and held < typical:
            return True
    return False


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
