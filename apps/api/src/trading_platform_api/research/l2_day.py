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

import hashlib
import json
from collections import Counter, deque
from collections.abc import Callable, Iterator, Mapping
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
TOGETHER = 60 * SECOND  # an A and a B event of one price (Q8)
MATCH = 600 * SECOND  # the two views (clarification 1, A5)
MAX_TRIES = 1000
CHECK_EVERY = 100_000
END = 1 << 62  # after every time in a file
STOP_EVERY = 2_000  # updates between two looks at the stop request


@dataclass
class DayResult:
    counts: dict[str, Any]
    mids: list[str]
    facts: dict[str, Any]


@dataclass
class Saved:
    """One main event and its five mids, filled as the day goes on."""

    side: int
    event: Event
    mids: list[int | None]  # twice the mid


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
    integrity: Integrity, coin: str, day: str, detector: str, side: str, event: Event
) -> int | None:
    """Clarification 2, section 1: chosen by a hash, without looking at a price."""
    price = plain(abs(event.key))
    for n in range(MAX_TRIES):
        text = f"{SEED}|{coin}|{day}|{detector}|{side}|{price}|{event.time}|{n}"
        second = int.from_bytes(hashlib.sha256(text.encode()).digest()) % SECONDS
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
            for wall in self.walls[which].update(
                due, self.snapshot, typical, risen, changed
            ):
                if wall is not None:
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
            walls.walls.clear()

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
    book_file: Source, trade_file: Source, check_stop: Callable[[], None]
) -> DayResult:
    return Day(book_file, trade_file, check_stop).run()


class Day:
    def __init__(
        self, book_file: Source, trade_file: Source, check_stop: Callable[[], None]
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
        self.walls = [
            Walls(side, past, clocks)
            for side, past in zip(sides, self.past, strict=True)
        ]
        self.walls_other = {
            multiple: [
                Walls(side, past, clocks[:1], multiple)
                for side, past in zip(sides, self.past, strict=True)
            ]
            for multiple in OTHER_SIZES
        }
        self.quiet: dict[tuple[str, str, int], TenMinutes] = {}
        self.kept: dict[tuple[str, str], list[tuple[int, Event]]] = {}
        self.saved: list[Saved] = []
        self.moments: list[deque[tuple[int, Saved]]] = [deque() for _ in SPANS]
        self.gaps: Counter[int] = Counter()
        self.snapshots: list[dict[str, Any]] = []
        self.typical_checks = self.events = self.next_second = 0
        self.unknown: dict[str, int] = {}  # seconds without a known book, by reason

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
        name = (event.detector, run)
        if not self.quiet.setdefault((*name, which), TenMinutes()).keep(event):
            return
        if not holds(event, which, self.tape, trades, multiple, lag, grid):
            raise StageStop(
                "7 every event, re-derived",
                self.where,
                f"a detector {event.detector} event is not found again ({run})",
            )
        self.events += 1
        self.kept.setdefault(name, []).append((which, event))
        if run == RUNS[0]:
            saved = Saved(
                which, event, [self.book.good_twice_mid, *[None] * len(SPANS)]
            )
            self.saved.append(saved)
            for span, waiting in zip(SPANS, self.moments, strict=True):
                waiting.append((event.time + span * SECOND, saved))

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

    def pass_trades(self, time: int) -> None:
        """Every run's trades at or before ``time``: before the update at it."""
        for run, stream in enumerate(self.streams):
            held = self.held_trades[run]
            absorb, refill = self.absorb[run], self.refill[run]
            others = self.absorb_other if run == 0 else {}
            for trade in stream.until(time):
                at, which, key, size = trade
                held.add(trade)
                if run == 0:
                    self.integrity.trade(at, abs(key))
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
        for run, stream in enumerate(self.streams):
            for trade in stream.until(time):
                self.held_trades[run].add(trade)
                if run == 0:
                    self.integrity.trade(trade[0], abs(trade[2]))

    def pass_moments(
        self, time: int, seen: int | None = None, last: bool = False
    ) -> None:
        """Saved moments and seconds before ``time``: the book has not changed since
        the update before it. After ``seen``, if given, it was not known."""
        for at, waiting in enumerate(self.moments, 1):
            while waiting and (waiting[0][0] < time or last and waiting[0][0] == time):
                moment, saved = waiting.popleft()
                if seen is None or moment <= seen:
                    saved.mids[at] = self.book.good_twice_mid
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
            for number, wall in enumerate(walls):
                if wall is not None:
                    run = number % len(RUNS)
                    self.take(RUNS[run], which, wall, self.held_trades[run])
            for multiple, others in self.walls_other.items():
                for wall in others[which].update(
                    time, snapshot, typical, risen, changed
                ):
                    if wall is not None:
                        self.take(
                            OTHER_SIZES[multiple],
                            which,
                            wall,
                            self.held_trades[0],
                            multiple,
                        )

    def note_snapshot(self, time: int) -> None:
        ask, bid = self.book.sides
        reaches = (reach(ask.prices), reach(bid.prices))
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
                "levels": [len(ask.prices), len(bid.prices)],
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
                self.pass_trades(time)
                self.pass_moments(time)
            if last is None:
                before_first = self.next_second
            for absorption in self.every_absorption:
                absorption.pass_time(time)
            before = self.book.apply(update)
            self.tape.add(update, self.book)
            self.integrity.quote(time, self.book)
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
        found = Counter(which for which, _ in self.kept.get((detector, run), ()))
        return {name: found[which] for which, name in enumerate(SIDE_NAMES)}

    def overlap(self) -> dict[str, int]:
        a, b = (self.kept.get((d, RUNS[0]), []) for d in ("A", "B"))

        def with_one(
            events: list[tuple[int, Event]], others: list[tuple[int, Event]]
        ) -> int:
            times: dict[tuple[int, int], list[int]] = {}
            for which, event in others:
                times.setdefault((which, event.key), []).append(event.time)
            return sum(
                any(
                    abs(event.time - time) <= TOGETHER
                    for time in times.get((which, event.key), ())
                )
                for which, event in events
            )

        return {
            "A_events_with_a_B_event": with_one(a, b),
            "B_events_with_an_A_event": with_one(b, a),
        }

    def matches(self, detector: str) -> dict[str, Any]:
        """Clarification 1, A5: one to one, in time order, the nearest within ten
        minutes; a tie goes to the earlier one."""
        free: dict[tuple[int, int], list[int]] = {}
        for which, event in self.kept.get((detector, "recorder_certain"), ()):
            free.setdefault((which, event.key), []).append(event.time)
        apart = []
        for which, event in sorted(
            self.kept.get((detector, RUNS[0]), ()), key=lambda item: item[1].time
        ):
            times = free.get((which, event.key), [])
            near = [t for t in times if abs(t - event.time) <= MATCH]
            if near:
                chosen = min(near, key=lambda t: (abs(t - event.time), t))
                times.remove(chosen)
                apart.append(abs(chosen - event.time))
        return {"pairs": len(apart), "apart_us": sorted(apart)}

    def saved_lines(self) -> tuple[list[str], int]:
        lines, without = [], 0
        day = self.day.isoformat()
        for saved in self.saved:
            event, side = saved.event, SIDE_NAMES[saved.side]
            second = comparison_second(
                self.integrity, self.coin, day, event.detector, side, event
            )
            without += second is None
            mids = self.integrity.twice_mids
            others = [
                None
                if second is None or second + span >= SECONDS
                else mids[second + span]
                for span in (0, *SPANS)
            ]
            lines.append(
                json.dumps(
                    {
                        "coin": self.coin,
                        "day": day,
                        "detector": event.detector,
                        "side": side,
                        "price": plain(abs(event.key)),
                        "time_us": event.time,
                        "mids": [mid_text(mid) for mid in saved.mids],
                        "second": second,
                        "second_mids": [mid_text(mid) for mid in others],
                    }
                )
            )
        return lines, without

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
            "overlap": self.overlap(),
            "saved_mids": {
                "events": len(lines),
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
