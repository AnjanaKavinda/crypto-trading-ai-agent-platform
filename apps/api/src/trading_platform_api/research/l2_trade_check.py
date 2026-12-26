"""``l2-free-pilot-v1`` (#516): how well trades and best prices agree, at 15 shifts.

This is the measuring code of the trade-check diagnostic (issuecomment-8096960906).
Stage 1 uses it on a timed coin-day that fails only the exact match (change 2, section
2). It works the used orders out by itself, apart from ``l2_day``.

The diagnostic was approved for one run and ran on 2026-12-26 at commit 94be1b9f
(issuecomment-8099427163). Its command only says so and refuses.
"""

from __future__ import annotations

import contextlib
import math
import sys
from collections import Counter
from collections.abc import Callable, Generator, Iterator, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import tee
from typing import Any

from trading_platform_api.research.l2_book import (
    ASK,
    BID,
    Book,
    Source,
    Trade,
    read_trades,
    read_updates,
)
from trading_platform_api.research.l2_day import END, STOP_EVERY, Integrity

MILLISECOND = 1000
SHIFTS: tuple[int, ...] = (  # ms
    *(-2000, -1000, -500, -200, -100, -50, -20),
    0,
    *(20, 50, 100, 200, 500, 1000, 2000),
)
NONE = SHIFTS.index(0)
SOON = 5 * MILLISECOND  # T7
MORE = 21

Share = tuple[int, int]  # how many, of how many


# ---- the measurement ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Order:
    """Consecutive raw rows with one exchange time and one side."""

    time: int
    side: int
    first: int  # the key of the first row's price
    keys: tuple[int, ...]  # every row's


def orders(trades: Iterator[Trade]) -> Iterator[Order]:
    held: list[int] = []
    at = (-1, -1)
    for time_, side, key, _ in trades:
        if held and at == (time_, side):
            held.append(key)
            continue
        if held:
            yield Order(*at, held[0], tuple(held))
        held, at = [key], (time_, side)
    if held:
        yield Order(*at, held[0], tuple(held))


@dataclass
class TradeFile(Source):
    ids_back: int = 0  # rows whose id is not after the one before

    def lines(self) -> Iterator[list[bytes]]:
        seen = -1
        for cells in super().lines():
            try:
                number = int(cells[4])
            except ValueError:
                raise self.unreadable() from None
            self.ids_back += number <= seen
            seen = number
            yield cells


@dataclass
class Tally:
    """One shift's orders: the used ones, or all of them. Known book only."""

    orders: int = 0
    matched: int = 0
    ticks: Counter[int] = field(default_factory=Counter)  # MORE and beyond as one

    @property
    def match(self) -> Share:
        return self.matched, self.orders


@dataclass
class Figures:
    """Everything the tables are made of. Counts only."""

    rows: int = 0
    orders: int = 0
    updates: int = 0
    ids_back: int = 0
    first_rows: int = 0
    prices: Counter[int] = field(default_factory=Counter)  # orders by prices
    per_update: Counter[int] = field(default_factory=Counter)
    rule: dict[str, Share] = field(default_factory=dict)
    used: list[Tally] = field(default_factory=lambda: [Tally() for _ in SHIFTS])
    every: list[Tally] = field(default_factory=lambda: [Tally() for _ in SHIFTS])
    other_used: int = 0
    other_every: int = 0
    outside: int = 0  # rows at moments when the book is not known
    nearest: Counter[int] = field(default_factory=Counter)  # microseconds
    soon: Tally = field(default_factory=Tally)


RULES = ("all", "first", "later", "used")


@contextlib.contextmanager
def closed(*generators: Iterator[Any]) -> Iterator[None]:
    try:
        yield
    finally:
        for one in generators:
            if isinstance(one, Generator):
                one.close()


class Measure:
    def __init__(self, book_file: Source, trade_file: TradeFile) -> None:
        self.files = book_file, trade_file
        self.book = Book()
        self.found = Figures()
        self.rule = {name: Integrity() for name in RULES}
        self.tick = 1

    def _rows(self, order: Order, used: bool, last: int | None, next_: int) -> None:
        """What is counted by raw row, at no shift: the rule, T1 and T5."""
        found, at = self.found, order.time
        found.orders += 1
        found.rows += len(order.keys)
        found.prices[len(set(order.keys))] += 1
        away = next_ - at if last is None else min(at - last, next_ - at)
        found.nearest[away] += len(order.keys)
        for key in order.keys:
            price = abs(key)
            self.rule["all"].trade(at, price)
            if key != order.first:
                self.rule["later"].trade(at, price)
                continue
            found.first_rows += 1
            self.rule["first"].trade(at, price)
            if used:
                self.rule["used"].trade(at, price)

    def _known(
        self, shift: int, waiting: Sequence[Order], last: int, before: Sequence[Any]
    ) -> None:
        """The orders between two updates, against the book as the first of them left
        it (``before``) and as the second one has just left it."""
        found = self.found
        after = [side.best for side in self.book.sides]
        for number, order in enumerate(waiting):
            side, first = order.side, order.first
            best = before[side] if side in (ASK, BID) else None
            match = side in (ASK, BID) and first in (best, after[side])
            ticks = MORE if best is None else -(-abs(first - best) // self.tick)
            ticks = min(ticks, MORE)
            for tally in (found.every[shift], found.used[shift])[: 2 - bool(number)]:
                tally.orders += 1
                tally.matched += match
                tally.ticks[ticks] += 1
            if shift == NONE:
                other = before[1 - side] if side in (ASK, BID) else None
                at_other = other is not None and first == -other
                found.other_every += at_other
                if number == 0:
                    found.other_used += at_other
                    if order.time - last <= SOON:
                        found.soon.orders += 1
                        found.soon.matched += match

    def run(self, look: Callable[[], None]) -> Figures:
        book_file, trade_file = self.files
        trades = read_trades(trade_file)
        updates = read_updates(book_file)
        # Closed in every case: Windows cannot delete a file that is still open.
        with closed(trades, updates):
            streams = tee(orders(trades), len(SHIFTS))
            heads = [next(stream, None) for stream in streams]
            moved = [shift * MILLISECOND for shift in SHIFTS]
            due = [END if h is None else h.time + m for h, m in zip(heads, moved)]
            last: int | None = None
            for number, update in enumerate(updates, 1):
                now = update.time
                if number % STOP_EVERY == 0:
                    look()
                # Known from a snapshot up to the last row before the next one.
                known = last is not None and not update.snapshot
                if last is not None and update.snapshot:
                    for rule in self.rule.values():
                        rule.lost(last)
                before = [side.best for side in self.book.sides]
                taken: list[tuple[int, list[Order]]] = []
                here: list[Order] = []  # the orders of this interval at no shift
                for at, when in enumerate(due):
                    if when > now:
                        continue
                    waiting, head = [], heads[at]
                    while head is not None and head.time + moved[at] <= now:
                        waiting.append(head)
                        head = next(streams[at], None)
                    heads[at] = head
                    due[at] = END if head is None else head.time + moved[at]
                    taken.append((at, waiting))
                    if at == NONE:
                        here = waiting
                for place, order in enumerate(here):
                    self._rows(order, known and place == 0, last, now)
                    if not known:
                        self.found.outside += len(order.keys)
                if known:
                    self.found.per_update[len(here)] += 1
                self.book.apply(update)
                if last is None:
                    prices = [k for side in self.book.sides for k in side.sizes]
                    self.tick = math.gcd(*prices) or 1
                for rule in self.rule.values():
                    rule.quote(now, self.book)
                if known and last is not None:
                    for at, waiting in taken:
                        self._known(at, waiting, last, before)
                last = now
                self.found.updates = number
            if last is None:
                raise book_file.stop("no snapshot in the file")
            for rule in self.rule.values():
                rule.lost(last)
            rest = heads[NONE]
            while rest is not None:  # after the last book row
                self._rows(rest, False, last, END)
                self.found.outside += len(rest.keys)
                rest = next(streams[NONE], None)
        self.found.rule = {
            name: (rule.trades_good, rule.trades) for name, rule in self.rule.items()
        }
        self.found.ids_back = trade_file.ids_back
        return self.found


def percent(share: Share) -> str:
    """Two decimals, rounded as in the stopped run's message."""
    part, whole = share
    return f"{Decimal(part) / whole * 100:.2f}" if whole else "none"


# ---- the retired command ---------------------------------------------------------------


def add_command(commands: Any) -> None:
    commands.add_parser(
        "l2-pilot-trade-check",
        help="Retired: the one approved run is done (#516). It refuses.",
    )


def run_command(args: Any) -> int:
    print(
        "refused (fail closed): RETIRED: the trade-check diagnostic was approved for"
        " one run, and that run is done (#516, issuecomment-8099427163)",
        file=sys.stderr,
    )
    return 2
