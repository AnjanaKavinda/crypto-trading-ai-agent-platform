"""Order-flow paper record: the order book, as far as it is known for certain.

The recorder's own ``Replay`` rebuilds it: a picture of 1,000 levels a side and the
changes after it, joined by Binance's documented numbers. Outside the prices of the
last picture nothing is known, and nothing is guessed. A picture that arrives later
never repairs an earlier decision: the caller asks before it gives the picture.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from trading_platform_api.recorder.summaries import SCALE, Depth, Replay
from trading_platform_api.research.flow_paper_events import SECOND, Change, Picture

D = Decimal
BAND = D("0.0010")  # both ends included
FRESH_MS = 5 * SECOND
RECENT = 200  # changes kept to join a new picture to a running book

BIDS = "bids"
ASKS = "asks"

NO_BOOK = "NO_BOOK"
OLD_BOOK = "BOOK_OLDER_THAN_5_SECONDS"
EMPTY_SIDE = "SIDE_OUTSIDE_THE_KNOWN_RANGE"
CROSSED = "CROSSED_BOOK"
BAND_UNKNOWN = "BAND_BEYOND_THE_KNOWN_RANGE"


def _depth(change: Change) -> Depth:
    return Depth(
        change.first,
        change.final,
        change.previous,
        change.at,
        [list(row) for row in change.bids],
        [list(row) for row in change.asks],
    )


@dataclass(frozen=True, slots=True)
class View:
    """The last valid state before a moment. Only read, never kept."""

    replay: Replay
    at: int
    best_bid: int
    best_ask: int

    def best(self, side: str) -> Decimal:
        return D(self.best_bid if side == BIDS else self.best_ask) / SCALE

    def _reach(self, side: str) -> Decimal:
        """The far edge of the band, in the book's own ticks."""
        if side == BIDS:
            return D(self.best_bid) * (1 - BAND)
        return D(self.best_ask) * (1 + BAND)

    def band_known(self, side: str) -> bool:
        edge = self._reach(side)
        return self.replay.lo <= edge if side == BIDS else edge <= self.replay.hi

    def band(self, side: str) -> Decimal | None:
        """The quantity from the best price to 0.10% beyond it."""
        if not self.band_known(side):
            return None
        edge = self._reach(side)
        levels = self.replay.bids if side == BIDS else self.replay.asks
        inside = (
            q for p, q in levels.items() if (p >= edge if side == BIDS else p <= edge)
        )
        return sum((D(q) for q in inside), D(0))

    def average_price(self, side: str, size: Decimal) -> Decimal | None:
        """The average price of taking ``size`` from ``side``, best price first;
        ``None`` if the known book does not hold that much."""
        levels = self.replay.bids if side == BIDS else self.replay.asks
        left, paid = size, D(0)
        for price in sorted(levels, reverse=side == BIDS):
            part = min(left, D(levels[price]))
            paid += part * price
            left -= part
            if left == 0:
                return paid / size / SCALE
        return None

    def levels(self, side: str) -> list[list[str]]:
        """The band's levels as text, best first (kept as evidence)."""
        held = self.replay.bids if side == BIDS else self.replay.asks
        edge = self._reach(side)
        chosen = [p for p in held if (p >= edge if side == BIDS else p <= edge)]
        return [
            [format((D(p) / SCALE).normalize(), "f"), held[p]]
            for p in sorted(chosen, reverse=side == BIDS)
        ]


class LiveBook:
    def __init__(self) -> None:
        self.current: Replay | None = None
        self.pending: Replay | None = None
        self.at: int | None = None  # of the last change
        self.recent: deque[Change] = deque(maxlen=RECENT)

    def broken(self) -> None:
        """The chain is cut: only a new picture and what follows count."""
        self.current = self.pending = None
        self.recent.clear()

    @property
    def needs_picture(self) -> bool:
        return self.pending is None and (self.current is None or not self.current.live)

    def change(self, change: Change) -> None:
        self.recent.append(change)
        self.at = change.at
        depth = _depth(change)
        if self.current is not None:
            self.current.feed(depth)
            if self.current.failed is not None:
                self.current = None
        if self.pending is not None:
            self.pending.feed(depth)
            self._settle()

    def picture(self, picture: Picture) -> None:
        """Takes over at once if it joins the changes so far, else as soon as it
        has caught up. The running book goes on until then, without a hole. One that
        is not newer (the daily check reads a file twice) changes nothing."""
        for held in (self.pending, self.current):
            if held is not None and picture.last_id <= (held.seq.snapshot_id or 0):
                return
        candidate = Replay(
            "usdm",
            {
                "lastUpdateId": picture.last_id,
                "bids": picture.bids,
                "asks": picture.asks,
            },
        )
        for change in self.recent:
            candidate.feed(_depth(change))
            if candidate.failed is not None:
                return
        self.pending = candidate
        self._settle()

    def _settle(self) -> None:
        pending = self.pending
        if pending is None:
            return
        if pending.failed is not None:
            self.pending = None
        elif pending.live:
            self.current, self.pending = pending, None

    def before(self, moment: int) -> View | str:
        """The last valid state strictly before ``moment``, or why there is none.
        The caller has given every event before it and none at or after it."""
        book = self.current
        if book is None or not book.live or self.at is None or self.at >= moment:
            return NO_BOOK
        if moment - self.at > FRESH_MS:
            return OLD_BOOK
        if not book.bids or not book.asks:
            return EMPTY_SIDE
        bid, ask = max(book.bids), min(book.asks)
        return CROSSED if bid >= ask else View(book, self.at, bid, ask)

    # ---- saving --------------------------------------------------------------

    def save(self) -> dict[str, Any]:
        return {
            "at": self.at,
            "current": _saved(self.current),
            "pending": _saved(self.pending),
            "recent": [
                [c.first, c.final, c.previous, c.at, c.bids, c.asks]
                for c in self.recent
            ],
        }

    @classmethod
    def load(cls, saved: Mapping[str, Any]) -> LiveBook:
        book = cls()
        book.at = saved["at"]
        book.current = _loaded(saved["current"])
        book.pending = _loaded(saved["pending"])
        for first, final, previous, at, bids, asks in saved["recent"]:
            book.recent.append(
                Change(first, final, previous, at, _rows(bids), _rows(asks))
            )
        return book


def _rows(rows: Any) -> tuple[tuple[str, str], ...]:
    return tuple((price, quantity) for price, quantity in rows)


def _saved(book: Replay | None) -> dict[str, Any] | None:
    if book is None:
        return None
    return {
        "lo": book.lo,
        "hi": book.hi,
        "status": book.seq.status,
        "snapshot_id": book.seq.snapshot_id,
        "last_u": book.seq.last_u,
        BIDS: sorted(book.bids.items()),
        ASKS: sorted(book.asks.items()),
    }


def _loaded(saved: Mapping[str, Any] | None) -> Replay | None:
    if saved is None:
        return None
    book = Replay("usdm", {"lastUpdateId": 0, BIDS: [], ASKS: []})
    book.lo, book.hi = saved["lo"], saved["hi"]
    book.seq.status = saved["status"]
    book.seq.snapshot_id, book.seq.last_u = saved["snapshot_id"], saved["last_u"]
    book.bids = {price: quantity for price, quantity in saved[BIDS]}
    book.asks = {price: quantity for price, quantity in saved[ASKS]}
    return book
