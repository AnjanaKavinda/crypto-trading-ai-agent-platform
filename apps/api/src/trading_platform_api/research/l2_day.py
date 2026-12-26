"""One coin-day of ``l2-free-pilot-v1`` stage 1 (#516): both files read once, side by
side, with every run of every detector fed from the same book.

- the main run of A, B and C; B, A and C again with the trades 100 ms later and
  100 ms earlier; A and C with the large level at 5x and 20x;
- B and C on the recorder-like view (clarification 1, part A);
- book integrity, near-book coverage, snapshots, update gaps;
- the mids that stage 2 will need. They go into their own file and nowhere else: no
  difference between two mids is ever taken here (clarification 2, section 1).
"""

from __future__ import annotations

import gc
import hashlib
import io
import json
from array import array
from collections import Counter, deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from itertools import tee
from typing import Any

from trading_platform_api.research.l2_book import (
    ASK,
    BID,
    SIDE_NAMES,
    UNIT,
    Book,
    Side,
    Source,
    StageStop,
    Trade,
    Update,
    merged,
    plain,
    reach,
    read_trades,
    read_updates,
)
from trading_platform_api.research.l2_detect import (
    GRID,
    LARGE,
    SECOND,
    Absorption,
    Clock,
    Event,
    GridRefill,
    Past,
    Refill,
    TenMinutes,
    Walls,
)
from trading_platform_api.research.l2_pilot0 import BOOK, TRADES
from trading_platform_api.research.l2_plain import Tape, Trades, holds

FORMAT = 1
SEED = 20261223
SECONDS = 86_400
SPANS = (10, 60, 300, 900)  # seconds after an event or a comparison second
SHIFTS = (0, 100_000, -100_000)  # the main run and the two shifted repeats
RUNS = ("main", "plus_100ms", "minus_100ms")
OTHER_SIZES = {5: "large_5x", 20: "large_20x"}  # the one sensitivity table
SMALLEST_MULTIPLE = min(OTHER_SIZES)
VIEWS = ("recorder_certain", "recorder_possible")
TOGETHER = 60 * SECOND  # an A and a B event of one price (Q8)
MATCH = 600 * SECOND  # the two views (clarification 1, A5)
PARTNER = SECOND  # a B event in a shifted repeat (change 2, section 3)
FAR = (100_000, 1_000_000)  # F: this far from every update
STRETCH = 60 * SECOND  # stop check 10
MAX_TRIES = 1000
CHECK_EVERY = 100_000
END = 1 << 62  # after every time in a file
STOP_EVERY = 2_000  # updates between two looks at the stop request


@dataclass
class DayResult:
    counts: dict[str, Any]
    mids_file: bytes  # one line of JSON per saved event
    facts: dict[str, Any]

    @property
    def mids(self) -> list[str]:
        return self.mids_file.decode().splitlines()


UNSEEN = -1  # in place of twice a mid


class Kept:
    """Keys and times of one run's kept events, by side: what the tables of matches
    and overlaps need. Millions can come in a day, so they are plain numbers."""

    def __init__(self) -> None:
        self.sides = ((array("q"), array("q")), (array("q"), array("q")))

    def add(self, which: int, event: Event) -> None:
        keys, times = self.sides[which]
        keys.append(event.key)
        times.append(event.time)

    def each(self) -> Iterator[tuple[int, int, int]]:
        """Side, key and time, each side in time order."""
        for which, (keys, times) in enumerate(self.sides):
            for key, time in sorted(
                zip(keys, times, strict=True), key=lambda one: one[1]
            ):
                yield which, key, time

    def times(self) -> dict[tuple[int, int], list[int]]:
        found: dict[tuple[int, int], list[int]] = {}
        for which, key, time in self.each():
            found.setdefault((which, key), []).append(time)
        return found


class Saved:
    """The main events and the mids at and after each, filled as the day goes on."""

    def __init__(self) -> None:
        self.detectors, self.sides = array("b"), array("b")
        self.keys, self.times = array("q"), array("q")
        self.twice_mids = [array("q") for _ in (0, *SPANS)]

    def __len__(self) -> int:
        return len(self.keys)

    def add(self, which: int, event: Event, twice_mid: int | None) -> int:
        self.detectors.append(ord(event.detector))
        self.sides.append(which)
        self.keys.append(event.key)
        self.times.append(event.time)
        for column in self.twice_mids:
            column.append(UNSEEN)
        self.see(len(self) - 1, 0, twice_mid)
        return len(self) - 1

    def see(self, number: int, column: int, twice_mid: int | None) -> None:
        if twice_mid is not None:
            self.twice_mids[column][number] = twice_mid


class Integrity:
    """Good seconds, good trades and coverage (clarification 2, sections 4 and 5).

    The book is known from a snapshot up to the last book row before the next one,
    or before the end of the file (clarification 3, section 2)."""

    def __init__(self) -> None:
        self.seconds_good = self.trades_good = self.trades = 0
        self.covered = self.not_covered = self.reach_unknown = 0
        self.lost_seconds = 0  # between a last book row and the snapshot after it
        self.twice_mids: list[int | None] = [None] * SECONDS
        self.reach: tuple[int | None, int | None] = (None, None)
        self.ask = self.bid = 0
        self.known = False
        self.past: deque[tuple[int, int, int]] = deque()  # until, ask, bid
        self.waiting: list[tuple[int, int]] = []

    def second(self, number: int, book: Book) -> None:
        twice_mid = book.good_twice_mid
        if twice_mid is not None:
            self.seconds_good += 1
            self.twice_mids[number] = twice_mid
        ask, bid = self.reach
        if ask is not None and bid is not None and book.twice_mid is not None:
            if book.sides[ASK].high <= ask and book.sides[BID].high <= bid:
                self.covered += 1
            else:
                self.not_covered += 1
        else:
            self.reach_unknown += 1

    def lost(self, time: int) -> None:
        """The book was last seen at ``time``; nothing is known from then on."""
        if self.known:
            self.past.append((time, self.ask, self.bid))
            self.known = False

    def trade(self, time: int, price: int) -> None:
        self.trades += 1
        if self.known and self.bid <= price <= self.ask:
            self.trades_good += 1
            return
        for until, ask, bid in reversed(self.past):
            if until < time - SECOND:
                break
            if bid <= price <= ask:
                self.trades_good += 1
                return
        self.waiting.append((time, price))

    def quote(self, time: int, book: Book) -> None:
        """After an update."""
        ask, bid = book.sides[ASK].best, book.sides[BID].best
        known = ask is not None and bid is not None
        new = (ask or 0, -(bid or 0)) if known else (0, 0)
        if known == self.known and new == (self.ask, self.bid):
            return
        if self.known:
            self.past.append((time, self.ask, self.bid))
            while self.past[0][0] < time - 2 * SECOND:
                self.past.popleft()
        self.known, (self.ask, self.bid) = known, new
        if self.waiting:
            still = []
            for at, price in self.waiting:
                if time > at + SECOND:
                    continue
                if known and new[1] <= price <= new[0]:
                    self.trades_good += 1
                else:
                    still.append((at, price))
            self.waiting = still


class TradeCheck:
    """The figures W, M, F and N of the trade check (changes 1 and 2), no shift.

    An order is a run of rows, in file order, with one side and one exchange time.
    The used order is the first one between two updates while the book is known."""

    def __init__(self) -> None:
        self.window = Integrity()  # W: the approved rule, on the rows it counts
        self.rows = self.orders = self.used = self.matched = self.matched_before = 0
        self.far = dict.fromkeys(FAR, 0)
        self.last: int | None = None  # the update before
        self.order = (-1, -1)  # time and side of the order in hand
        self.first = 0  # its first price, as a key
        self.counts = False  # is it a used one?
        self.free = False  # no order yet since the update before
        self.open: tuple[int, int] | None = None  # to be seen right after

    def trade(self, trade: Trade, now: int, known: bool, book: Book) -> None:
        """A raw row between the update before and the one at ``now``, which the book
        does not hold yet. ``known``: the book is known between the two."""
        at, which, key, _ = trade
        self.rows += 1
        away = now - at if self.last is None else min(at - self.last, now - at)
        for limit in FAR:
            if away > limit:
                self.far[limit] += 1
        if (at, which) != self.order:
            self.order, self.first = (at, which), key
            self.orders += 1
            self.counts = known and self.free
            if self.counts:
                self.free = False
                self.used += 1
                if which <= BID:
                    if book.sides[which].best == key:
                        self.matched_before += 1
                        self.matched += 1
                    else:
                        self.open = which, key
        if self.counts and key == self.first:
            self.window.trade(at, abs(key))

    def update(self, time: int, book: Book) -> None:
        """After an update."""
        if self.open is not None:
            which, key = self.open
            self.matched += book.sides[which].best == key
            self.open = None
        self.last, self.free = time, True
        self.window.quote(time, book)

    def result(self) -> dict[str, int]:
        return {
            "rows": self.rows,
            "orders": self.orders,
            "used_orders": self.used,
            "matched": self.matched,
            "matched_before": self.matched_before,
            "window_rows": self.window.trades,
            "window_good": self.window.trades_good,
            **{f"far_{limit // 1000}ms": n for limit, n in self.far.items()},
        }


class SizeLog:
    """What the main reader made of a snapshot and the 60 seconds after it, for the
    comparison with the simple reader (stop check 10). Whole units of 1e-8."""

    def __init__(self) -> None:
        # The end of each stretch, its updates (time, best ask, size, best bid, size;
        # a bid's price is negative), and the traded quantity by side and price.
        self.stretches: list[
            tuple[int, list[tuple[int | None, ...]], Counter[tuple[int, int]]]
        ] = []

    def update(self, time: int, snapshot: bool, book: Book) -> None:
        if snapshot:
            self.stretches.append((time + STRETCH, [], Counter()))
        end, updates, _ = self.stretches[-1]
        if time <= end:
            seen: list[int | None] = [time]
            for side in book.sides:
                seen += [side.best, side.sizes.get(side.best or 0)]
            updates.append(tuple(seen))

    def trade(self, trade: Trade) -> None:
        at, which, key, size = trade
        if self.stretches and at <= self.stretches[-1][0]:
            self.stretches[-1][2][(which, abs(key))] += size


class Stream:
    """One run's trades, shifted, with the next one in view."""

    __slots__ = ("clock", "head", "shift", "trades")

    def __init__(self, trades: Iterator[Trade], shift: int) -> None:
        self.trades, self.shift = trades, shift
        self.clock = Clock()
        self.head = next(trades, None)

    def until(self, time: int) -> Iterator[Trade]:
        """The trades at or before ``time``, each with its shifted time."""
        while self.head is not None and self.head[0] + self.shift <= time:
            _, side, key, size = self.head
            self.clock.trades += 1
            shifted = (self.head[0] + self.shift, side, key, size)
            self.head = next(self.trades, None)
            yield shifted


def comparison_second(
    integrity: Integrity,
    coin: str,
    day: str,
    detector: str,
    side: str,
    key: int,
    time: int,
) -> int | None:
    """Clarification 2, section 1: chosen by a hash, without looking at a price."""
    price = plain(abs(key))
    text = f"{SEED}|{coin}|{day}|{detector}|{side}|{price}|{time}|"
    start = hashlib.sha256(text.encode())  # each try only adds its number
    for n in range(MAX_TRIES):
        digest = start.copy()
        digest.update(str(n).encode())
        second = int.from_bytes(digest.digest()) % SECONDS
        if integrity.twice_mids[second] is not None:
            return second
    return None


def mid_text(twice_mid: int | None) -> str:
    if twice_mid is None:
        return "unknown"
    return format((Decimal(twice_mid) / (2 * UNIT)).normalize(), "f")


class RecorderView:
    """B and C on the book as it stands at each 100 ms, and on merged trades."""

    def __init__(self, book: Book, trades: Iterator[Trade], tape: Tape) -> None:
        self.book, self.tape = book, tape
        self.stream = Stream(merged(trades), 0)
        self.trades = Trades()
        clock = self.stream.clock
        self.refills = [
            (name, [GridRefill(side, clock, name == "certain") for side in book.sides])
            for name in ("certain", "possible")
        ]
        self.past = [Past(), Past()]
        self.walls = [
            Walls(side, past, [clock])
            for side, past in zip(book.sides, self.past, strict=True)
        ]
        self.before: tuple[dict[int, int], dict[int, int]] = ({}, {})
        self.snapshot = False
        self.due: int | None = None  # the grid time at which the book is next seen

    def note(
        self, update: Update, before: tuple[dict[int, int], dict[int, int]]
    ) -> None:
        """After an update: what the levels held at the last grid time."""
        if update.snapshot:
            self.snapshot = True
        for held, new in zip(self.before, before, strict=True):
            for key, size in new.items():
                held.setdefault(key, size)
        self.due = update.time // GRID * GRID + GRID

    def advance(self, time: int) -> Iterator[tuple[str, int, Event]]:
        """Before anything of the full view at ``time``: the grid times passed."""
        if self.due is None or time < self.due:
            return
        yield from self.pass_trades(self.due - 1)
        due, self.due = self.due, None
        self.stream.clock.update = due
        for which, side in enumerate(self.book.sides):
            changed, typical = self.before[which], side.twice_typical
            for name, refills in self.refills:
                event = refills[which].update(due, self.snapshot, changed)
                if event is not None:
                    yield name, which, event
            self.past[which].add(due, self.snapshot, typical, changed)
            risen = near_and_large(side, changed, typical, LARGE)
            for _, wall in self.walls[which].update(
                due, self.snapshot, typical, risen, changed
            ):
                yield "certain", which, wall
        self.before, self.snapshot = ({}, {}), False

    def lose(self, time: int) -> None:
        """The book was lost until the snapshot at ``time``: whatever is open ends,
        and neither a grid time nor a trade in between can make an event."""
        self.due = None
        for trade in self.stream.until(time):
            self.trades.add(trade)
        for _, refills in self.refills:
            for refill in refills:
                refill.key = None
        for walls in self.walls:
            walls.clear()

    def pass_trades(self, time: int) -> Iterator[tuple[str, int, Event]]:
        for trade in self.stream.until(time):
            self.trades.add(trade)
            at, which, key, size = trade
            if which > BID:
                continue
            self.walls[which].trade(key, size, 0)
            for name, refills in self.refills:
                event = refills[which].trade(at, key, size)
                if event is not None:
                    yield name, which, event


def near_and_large(
    side: Side, changed: Mapping[int, int], typical: int | None, multiple: int
) -> list[tuple[int, int]]:
    """The changed near levels that are large for ``multiple``."""
    if typical is None:
        return []
    least = -(-multiple * typical // 2)
    sizes, low, high = side.sizes, side.low, side.high
    return [
        (key, size)
        for key in changed
        if low <= key <= high and (size := sizes.get(key, 0)) >= least
    ]


def process(
    book_file: Source,
    trade_file: Source,
    check_stop: Callable[[], None],
    log: SizeLog | None = None,
) -> DayResult:
    # Millions of small objects come and go and none of them forms a cycle: Python's
    # search for cycles would only look at the held minute again and again.
    searching = gc.isenabled()
    gc.disable()
    try:
        return Day(book_file, trade_file, check_stop, log).run()
    finally:
        if searching:
            gc.enable()


class Day:
    def __init__(
        self,
        book_file: Source,
        trade_file: Source,
        check_stop: Callable[[], None],
        log: SizeLog | None = None,
    ) -> None:
        self.files = {BOOK: book_file, TRADES: trade_file}
        self.check_stop = check_stop
        self.where, self.coin = book_file.where, book_file.coin
        self.day = book_file.day
        start = datetime(self.day.year, self.day.month, self.day.day, tzinfo=UTC)
        self.start = int(start.timestamp()) * SECOND
        self.book = Book()
        self.tape = Tape()
        self.integrity = Integrity()
        self.trade_check, self.log = TradeCheck(), log
        copies = tee(read_trades(trade_file), len(SHIFTS) + 1)
        self.streams = [
            Stream(copy, shift) for copy, shift in zip(copies, SHIFTS, strict=False)
        ]
        self.held_trades = [Trades() for _ in SHIFTS]
        self.recorder = RecorderView(self.book, copies[-1], self.tape)
        clocks = [stream.clock for stream in self.streams]
        sides = self.book.sides
        self.absorb = [[Absorption(side, clock) for side in sides] for clock in clocks]
        self.absorb_other = {
            multiple: [Absorption(side, clocks[0], multiple) for side in sides]
            for multiple in OTHER_SIZES
        }
        self.every_absorption = [
            *(one for pair in self.absorb for one in pair),
            *(one for pair in self.absorb_other.values() for one in pair),
        ]
        self.refill = [[Refill(side, clock) for side in sides] for clock in clocks]
        self.past = [Past(), Past()]
        self.quiet = {
            (detector, run, which): TenMinutes()
            for detector in "ABC"
            for run in (*RUNS, *OTHER_SIZES.values(), *VIEWS)
            for which in (ASK, BID)
        }
        self.walls = [
            Walls(side, past, clocks, LARGE, self.quiet_of(RUNS, which))
            for which, (side, past) in enumerate(zip(sides, self.past, strict=True))
        ]
        self.walls_other = {
            multiple: [
                Walls(side, past, clocks[:1], multiple, self.quiet_of([run], which))
                for which, (side, past) in enumerate(zip(sides, self.past, strict=True))
            ]
            for multiple, run in OTHER_SIZES.items()
        }
        self.numbers: Counter[tuple[str, str, int]] = Counter()
        self.kept = {
            (detector, run): Kept() for detector in "ABC" for run in (RUNS[0], VIEWS[0])
        } | {("B", run): Kept() for run in RUNS[1:]}
        self.saved = Saved()
        # When a mid is due, and for which saved event.
        self.moments: list[deque[tuple[int, int]]] = [deque() for _ in SPANS]
        self.gaps: Counter[int] = Counter()
        self.snapshots: list[dict[str, Any]] = []
        self.typical_checks = self.events = self.next_second = 0
        self.unknown: dict[str, int] = {}  # seconds without a known book, by reason

    def quiet_of(self, runs: Iterable[str], which: int) -> list[TenMinutes]:
        return [self.quiet[("C", run, which)] for run in runs]

    # ---- events ---------------------------------------------------------------------

    def take(
        self,
        run: str,
        which: int,
        event: Event,
        trades: Trades,
        multiple: int = LARGE,
        lag: int = 0,
        grid: bool = False,
    ) -> None:
        """The ten-minute rule, then check 7, and only then is the event written."""
        if not self.quiet[(event.detector, run, which)].keep(event):
            return
        if not holds(event, which, self.tape, trades, multiple, lag, grid):
            raise StageStop(
                "7 every event, re-derived",
                self.where,
                f"a detector {event.detector} event is not found again ({run})",
            )
        self.events += 1
        self.numbers[(event.detector, run, which)] += 1
        kept = self.kept.get((event.detector, run))
        if kept is not None:
            kept.add(which, event)
        if run == RUNS[0]:
            number = self.saved.add(which, event, self.book.good_twice_mid)
            for span, waiting in zip(SPANS, self.moments, strict=True):
                waiting.append((event.time + span * SECOND, number))

    def take_recorder(self, found: Iterator[tuple[str, int, Event]]) -> None:
        for name, which, event in found:
            self.take(
                f"recorder_{name}",
                which,
                event,
                self.recorder.trades,
                lag=GRID if name == "certain" else 0,
                grid=True,
            )

    # ---- the day's loop -------------------------------------------------------------

    def check_trade(self, trade: Trade, now: int, known: bool) -> None:
        """The checks on the raw rows of the main run. No detector looks at them."""
        self.integrity.trade(trade[0], abs(trade[2]))
        self.trade_check.trade(trade, now, known, self.book)
        if self.log is not None:
            self.log.trade(trade)

    def pass_trades(self, time: int, known: bool = True) -> None:
        """Every run's trades at or before ``time``: before the update at it."""
        for run, stream in enumerate(self.streams):
            held = self.held_trades[run]
            absorb, refill = self.absorb[run], self.refill[run]
            others = self.absorb_other if run == 0 else {}
            for trade in stream.until(time):
                at, which, key, size = trade
                held.add(trade)
                if run == 0:
                    self.check_trade(trade, time, known)
                if which > BID:
                    continue
                self.walls[which].trade(key, size, run)
                found = absorb[which].trade(at, key, size)
                if found is not None:
                    self.take(RUNS[run], which, found, held)
                found = refill[which].trade(at, key, size)
                if found is not None:
                    self.take(RUNS[run], which, found, held)
                for multiple, pair in others.items():
                    self.walls_other[multiple][which].trade(key, size, 0)
                    found = pair[which].trade(at, key, size)
                    if found is not None:
                        self.take(OTHER_SIZES[multiple], which, found, held, multiple)

    def pass_lost(self, seen: int, time: int) -> None:
        """The trades after ``seen``, the last known moment, and up to ``time``. They
        count for the trade check only: no event can have its time there."""
        self.integrity.lost(seen)
        self.trade_check.window.lost(seen)
        for run, stream in enumerate(self.streams):
            for trade in stream.until(time):
                self.held_trades[run].add(trade)
                if run == 0:
                    self.check_trade(trade, time, known=False)

    def pass_moments(
        self, time: int, seen: int | None = None, last: bool = False
    ) -> None:
        """Saved moments and seconds before ``time``: the book has not changed since
        the update before it. After ``seen``, if given, it was not known."""
        for at, waiting in enumerate(self.moments, 1):
            while waiting and (waiting[0][0] < time or last and waiting[0][0] == time):
                moment, saved = waiting.popleft()
                if seen is None or moment <= seen:
                    self.saved.see(saved, at, self.book.good_twice_mid)
        if not self.book.known:
            self.next_second = max(self.next_second, -(-(time - self.start) // SECOND))
            return
        while self.next_second < SECONDS:
            begins = self.start + self.next_second * SECOND
            if begins > time or (begins == time and not last):
                break
            if seen is None or begins <= seen:
                self.integrity.second(self.next_second, self.book)
            else:
                self.integrity.lost_seconds += 1
            self.next_second += 1

    def after_update(
        self, update: Update, before: tuple[dict[int, int], dict[int, int]]
    ) -> None:
        time, snapshot = update.time, update.snapshot
        for stream in self.streams:
            stream.clock.update = time
        for absorption in self.every_absorption:
            absorption.update(time, snapshot)
        for which, side in enumerate(self.book.sides):
            changed, typical = before[which], side.twice_typical
            for run, pair in enumerate(self.refill):
                found = pair[which].update(time, snapshot, changed)
                if found is not None:
                    self.take(RUNS[run], which, found, self.held_trades[run])
            self.past[which].add(time, snapshot, typical, changed)
            risen = near_and_large(side, changed, typical, SMALLEST_MULTIPLE)
            walls = self.walls[which].update(time, snapshot, typical, risen, changed)
            for run, wall in walls:
                self.take(RUNS[run], which, wall, self.held_trades[run])
            for multiple, others in self.walls_other.items():
                for _, wall in others[which].update(
                    time, snapshot, typical, risen, changed
                ):
                    self.take(
                        OTHER_SIZES[multiple],
                        which,
                        wall,
                        self.held_trades[0],
                        multiple,
                    )

    def note_snapshot(self, time: int) -> None:
        ask, bid = self.book.sides
        reaches = (reach(ask.sizes), reach(bid.sizes))
        self.integrity.reach = reaches
        twice_mid = self.book.twice_mid
        shown = [
            None
            if key is None or twice_mid is None
            else format(
                round(abs(Decimal(2 * abs(key) - twice_mid)) / twice_mid * 100, 4), "f"
            )
            for key in reaches
        ]
        self.snapshots.append(
            {
                "second": (time - self.start) // SECOND,
                "levels": [len(ask.sizes), len(bid.sizes)],
                "reach_of_nearest_1000_percent": shown,
            }
        )

    def check_typical(self) -> None:
        self.typical_checks += 1
        for side in self.book.sides:
            fast, slow = side.twice_typical, side.plain_twice_typical()
            if fast != slow:
                raise StageStop(
                    "6 the typical level size", self.where, "fast and plain differ"
                )

    def run(self) -> DayResult:
        last: int | None = None
        before_first = 0
        previous: int | None = None  # the update before, for the gaps
        for number, update in enumerate(read_updates(self.files[BOOK]), 1):
            time = update.time
            if number % STOP_EVERY == 0:
                self.check_stop()
            if update.snapshot and last is not None:
                # The connection was lost at some time after the last row.
                self.take_recorder(self.recorder.pass_trades(last))
                self.recorder.lose(time)
                self.pass_trades(last)
                self.pass_lost(last, time)
                self.pass_moments(time, last)
            else:
                self.take_recorder(self.recorder.advance(time))
                self.pass_trades(time, known=last is not None)
                self.pass_moments(time)
            if last is None:
                before_first = self.next_second
            for absorption in self.every_absorption:
                absorption.pass_time(time)
            before = self.book.apply(update)
            self.tape.add(update)
            self.integrity.quote(time, self.book)
            self.trade_check.update(time, self.book)
            if self.log is not None:
                self.log.update(time, update.snapshot, self.book)
            if update.snapshot:
                self.note_snapshot(time)
            else:
                if previous is not None:
                    self.gaps[time - previous] += 1
                previous = time
            self.recorder.note(update, before)
            self.after_update(update, before)
            if number % CHECK_EVERY == 0:
                self.check_typical()
            last = time
        if last is None:
            raise self.files[BOOK].stop("no snapshot in the file")
        self.take_recorder(self.recorder.pass_trades(last))
        self.pass_moments(last, last=True)
        self.unknown = {
            "before_the_first_snapshot": before_first,
            "before_a_later_snapshot": self.integrity.lost_seconds,
            "after_the_last_row": SECONDS - self.next_second,
        }
        self.pass_lost(last, END)
        self.recorder.lose(END)
        self.check_typical()
        return self.result()

    # ---- the result -----------------------------------------------------------------

    def by_side(self, detector: str, run: str) -> dict[str, int]:
        return {
            name: self.numbers[(detector, run, which)]
            for which, name in enumerate(SIDE_NAMES)
        }

    def overlap(self) -> dict[str, int]:
        a, b = (self.kept[(detector, RUNS[0])] for detector in ("A", "B"))

        def with_one(events: Kept, others: Kept) -> int:
            times = others.times()
            return sum(
                any(
                    abs(time - other) <= TOGETHER
                    for other in times.get((which, key), ())
                )
                for which, key, time in events.each()
            )

        return {
            "A_events_with_a_B_event": with_one(a, b),
            "B_events_with_an_A_event": with_one(b, a),
        }

    def matches(
        self, detector: str, run: str = VIEWS[0], limit: int = MATCH
    ) -> dict[str, Any]:
        """Clarification 1, A5: one to one, in time order, the nearest within ten
        minutes; a tie goes to the earlier one. Change 2, section 3, asks the same
        of a shifted repeat, within one second."""
        free = self.kept[(detector, run)].times()
        apart = []
        for which, key, time in self.kept[(detector, RUNS[0])].each():
            times = free.get((which, key), [])
            near = [t for t in times if abs(t - time) <= limit]
            if near:
                chosen = min(near, key=lambda t: (abs(t - time), t))
                times.remove(chosen)
                apart.append(abs(chosen - time))
        return {"pairs": len(apart), "apart_us": sorted(apart)}

    def saved_lines(self) -> tuple[bytes, int]:
        """The mids' file, written piece by piece so that it is held only once, and
        how many events have no comparison second."""
        lines, without = io.BytesIO(), 0
        day, saved = self.day.isoformat(), self.saved
        known = self.integrity.twice_mids
        for number, (key, time) in enumerate(zip(saved.keys, saved.times, strict=True)):
            side = SIDE_NAMES[saved.sides[number]]
            detector = chr(saved.detectors[number])
            second = comparison_second(
                self.integrity, self.coin, day, detector, side, key, time
            )
            without += second is None
            others = [
                None
                if second is None or second + span >= SECONDS
                else known[second + span]
                for span in (0, *SPANS)
            ]
            mids = (column[number] for column in saved.twice_mids)
            lines.write(
                json.dumps(
                    {
                        "coin": self.coin,
                        "day": day,
                        "detector": detector,
                        "side": side,
                        "price": plain(abs(key)),
                        "time_us": time,
                        "mids": [mid_text(None if m == UNSEEN else m) for m in mids],
                        "second": second,
                        "second_mids": [mid_text(mid) for mid in others],
                    }
                ).encode()
                + b"\n"
            )
        return lines.getvalue(), without

    def result(self) -> DayResult:
        book, trades = self.files[BOOK].counts, self.files[TRADES].counts
        events = {
            detector: {
                run: self.by_side(detector, run)
                for run in (*RUNS, *(() if detector == "B" else OTHER_SIZES.values()))
            }
            for detector in ("A", "B", "C")
        }
        for detector, part in (("A", 20), ("B", 3)):  # check 8
            found = sum(events[detector][RUNS[0]].values())
            if found * part > trades.rows:
                raise StageStop(
                    "8 things that cannot happen",
                    self.where,
                    f"more detector {detector} events than 1/{part} of the trades",
                )
        lines, without = self.saved_lines()
        integrity = self.integrity
        fewest = [min(s["levels"]) for s in self.snapshots]
        counts = {
            "format": FORMAT,
            "coin": self.coin,
            "day": self.day.isoformat(),
            "rows": {BOOK: book.rows, TRADES: trades.rows},
            "rows_before_the_first_snapshot": book.early,
            "rows_going_back": {BOOK: book.backward, TRADES: trades.backward},
            "integrity": {
                "seconds": SECONDS,
                "seconds_good": integrity.seconds_good,
                "trades": integrity.trades,
                "trades_good": integrity.trades_good,
            },
            "trade_check": self.trade_check.result(),
            "coverage": {
                "covered": integrity.covered,
                "not_covered": integrity.not_covered,
                "unknown": integrity.reach_unknown,
            },
            "seconds_not_known": self.unknown,
            "snapshots": {
                "count": len(self.snapshots),
                "under_1000": sum(levels < 1000 for levels in fewest),
                "fewest_levels": min(fewest, default=None),
                "each": self.snapshots,
            },
            "update_gaps_us": {str(gap): n for gap, n in sorted(self.gaps.items())},
            "events": events,
            "recorder_like": {
                "B": {
                    name: self.by_side("B", f"recorder_{name}")
                    for name in ("certain", "possible")
                },
                # The second rule is about refills only: C is the same under both.
                "C": {
                    name: self.by_side("C", "recorder_certain")
                    for name in ("certain", "possible")
                },
            },
            "matches": {detector: self.matches(detector) for detector in ("B", "C")},
            "shifted_pairs": {
                run: self.matches("B", run, PARTNER)["pairs"] for run in RUNS[1:]
            },
            "overlap": self.overlap(),
            "saved_mids": {
                "events": len(self.saved),
                "without_a_comparison_second": without,
            },
            "checks": {"typical_size": self.typical_checks, "events": self.events},
        }
        return DayResult(
            counts,
            lines,
            {
                "rows": {BOOK: book.rows, TRADES: trades.rows},
                "uncompressed_bytes": book.size + trades.size,
            },
        )
