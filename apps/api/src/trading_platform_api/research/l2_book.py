"""The level-by-level book of ``l2-free-pilot-v1`` stage 1 (#516): reading a day's
two files, keeping the book, and its typical level size.

Prices and sizes are whole numbers of 1e-8, so every comparison is exact. The bid
side is held as a mirror: its keys are negative prices, so on both sides the best
level is the smallest key and one rule serves both.

One update is every book row that shares an exchange time; a time that goes back
is held at the latest time seen (clarification 2, Q2).
"""

from __future__ import annotations

import gzip
import io
import os
import zlib
from bisect import bisect_left, bisect_right, insort
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from trading_platform_api.research.l2_pilot0 import (
    COLUMNS,
    EXCHANGE,
)
from trading_platform_api.research.read_only_report import ReadOnlyError

UNIT = 10**8
ASK, BID = 0, 1
SIDE_NAMES = ("ask", "bid")
SNAPSHOT_LEVELS = 1000

# A near-book entry is (size << SHIFT) + key + OFFSET: sorted by size, one per level.
SHIFT = 60
OFFSET = 1 << 59
FAR = 1 << 100  # beyond every price
BATCH = 1 << 18  # bytes of lines taken at a time
MASK = (1 << SHIFT) - 1

Row = tuple[int, int]  # key, size
Trade = tuple[int, int, int, int]  # exchange time, the side it hits, key, size
UNKNOWN_SIDE = 2


class StageStop(ReadOnlyError):
    """One of the automatic stops of clarification 2, section 7."""

    def __init__(self, check: str, where: str, value: str) -> None:
        super().__init__(f"STOP {check} on {where}: {value}")


class Scaled(dict[bytes, int]):
    """A decimal text as a whole number of 1e-8, remembered: the same few texts
    come back millions of times. Anything that is not exact is an error."""

    LIMIT = 500_000  # about 80 MB; then it starts again

    def __missing__(self, text: bytes) -> int:
        try:
            value = Decimal(text.decode("ascii")) * UNIT
            whole = int(value)
        except (InvalidOperation, ValueError, OverflowError):
            raise ValueError("not a number") from None
        if whole != value or whole < 0 or whole >= OFFSET * 1000:
            raise ValueError("negative, too fine or too large")
        if len(self) >= self.LIMIT:
            self.clear()
        self[text] = whole
        return whole


# ---- reading ------------------------------------------------------------------------


@dataclass
class Counts:
    """Facts about one file, filled while it is read."""

    lines: int = 0  # data lines seen in the file
    rows: int = 0  # rows read and used or knowingly skipped
    early: int = 0  # book rows before the first snapshot
    backward: int = 0  # rows with an exchange time before the latest seen
    size: int = 0  # uncompressed bytes


@dataclass
class Source:
    """One day file, already checked against the vendor's checksum."""

    path: Path
    kind: str
    coin: str
    day: date
    counts: Counts = field(default_factory=Counts)
    position: int = 0  # compressed bytes read so far

    @property
    def where(self) -> str:
        return f"{self.coin} {self.day.isoformat()}"

    def stop(self, value: str) -> StageStop:
        return StageStop("1 files", self.where, f"{self.kind}: {value}")

    def batches(self) -> Iterator[list[bytes]]:
        """The data lines, many at a time. The reader counts them."""
        counts = self.counts
        try:
            with (
                self.path.open("rb") as raw,
                gzip.GzipFile(fileobj=raw, mode="rb") as unpacked,
                io.BufferedReader(unpacked, BATCH) as handle,
            ):
                header = handle.readline()
                counts.size = len(header)
                if (
                    header.rstrip(b"\r\n").decode("utf-8", "replace")
                    != COLUMNS[self.kind]
                ):
                    raise self.stop("other columns than documented")
                while batch := handle.readlines(BATCH):
                    counts.size += sum(map(len, batch))
                    self.position = raw.tell()
                    yield batch
        except (OSError, EOFError, zlib.error):
            raise self.stop("not a readable gzip file") from None

    @property
    def start(self) -> bytes:
        return f"{EXCHANGE},{self.coin},".encode()

    @property
    def share_read(self) -> float:
        return self.position / max(os.path.getsize(self.path), 1)

    def cells(self, line: bytes) -> list[bytes]:
        cells = line.rstrip(b"\r\n").split(b",")
        if len(cells) != 8 or not line.startswith(self.start):
            raise self.stop(f"line {self.counts.lines + 1} cannot be read")
        return cells

    def lines(self) -> Iterator[list[bytes]]:
        for batch in self.batches():
            for line in batch:
                self.counts.lines += 1
                yield self.cells(line)

    def unreadable(self) -> StageStop:
        return StageStop(
            "8 things that cannot happen",
            self.where,
            f"{self.kind} line {self.counts.lines + 1}: a time, price or size cannot"
            " be read",
        )

    def finish(self) -> None:
        """Checks 1 and 9, once the whole file has been read."""
        counts = self.counts
        if counts.rows != counts.lines:
            raise self.stop(f"{counts.rows} rows read of {counts.lines}")
        if counts.backward * 100 > counts.rows:
            raise StageStop(
                "9 time",
                self.where,
                f"{self.kind}: {counts.backward} of {counts.rows} rows go back",
            )


@dataclass(slots=True)
class Update:
    """Every book row of one exchange time, by side. After a snapshot the rows
    start from an empty book."""

    time: int
    snapshot: bool
    rows: tuple[list[Row], list[Row]]


def read_updates(source: Source) -> Iterator[Update]:
    """The day's updates in file order, from the first snapshot on."""
    counts, scaled = source.counts, Scaled()
    sides = {b"ask": ASK, b"bid": BID}
    clock = raw_seen = -1
    raw_text: bytes | None = None  # not even an empty text has been seen
    back = known = False  # known: a snapshot has been seen
    in_snapshot = b""  # the receive time of the snapshot being read
    held: Update | None = None
    # Rows come in runs that differ only in side, price and size. ``same`` is what
    # the row before began with; a row that begins so too joins the same update.
    same = b""
    skip = 0
    nowhere: list[Row] = []
    asks = bids = nowhere.append
    joined = 0  # rows of the present run that are not in the counts yet

    def note() -> None:
        nonlocal joined
        counts.rows += joined
        counts.backward += joined if back else 0
        joined = 0

    for batch in source.batches():
        for number, line in enumerate(batch, counts.lines + 1):
            if same and line.startswith(same):
                cells = line[skip:].split(b",")
                if len(cells) == 3:
                    side_text, price, amount = cells
                    try:
                        if side_text == b"ask":
                            asks((scaled[price], scaled[amount]))
                        elif side_text == b"bid":
                            bids((-scaled[price], scaled[amount]))
                        else:
                            raise ValueError("another side")
                    except ValueError:
                        counts.lines = number
                        raise source.unreadable() from None
                    joined += 1
                    continue
            counts.lines = number
            cells = source.cells(line)
            note()
            same = b""
            text = cells[2]
            try:
                if text != raw_text:
                    raw, raw_text = int(text), text
                    back = raw < raw_seen
                    if not back:
                        raw_seen = raw
                    clock = raw_seen
                side = sides[cells[5]]
                key = scaled[cells[6]]
                size = scaled[cells[7]]
            except (KeyError, ValueError):
                raise source.unreadable() from None
            counts.rows += 1
            counts.backward += back
            if side:
                key = -key
            kind = cells[4]
            if kind == b"true":
                if cells[3] != in_snapshot:  # a new snapshot: the book starts again
                    in_snapshot, known = cells[3], True
                    if held is not None and held.time != clock:
                        yield held
                    held = Update(clock, True, ([], []))
                assert held is not None
                held.time = clock  # one snapshot is one update, whatever its times
            elif kind != b"false":
                raise source.stop(f"line {counts.lines + 1}: is_snapshot is not a flag")
            else:
                in_snapshot = b""
                if not known:
                    counts.early += 1
                    continue
                if held is None or held.time != clock:
                    if held is not None:
                        yield held
                    held = Update(clock, False, ([], []))
            held.rows[side].append((key, size))
            same = b",".join(cells[:5]) + b","
            skip = len(same)
            asks, bids = held.rows[ASK].append, held.rows[BID].append
        counts.lines = number
    note()
    if held is not None:
        yield held
    source.finish()


def read_trades(source: Source) -> Iterator[Trade]:
    """The day's trades in file order. A buy hits the ask side, a sell the bid."""
    counts, scaled = source.counts, Scaled()
    sides = {b"buy": ASK, b"sell": BID, b"unknown": UNKNOWN_SIDE}
    seen = -1
    for cells in source.lines():
        try:
            raw = int(cells[2])
            side = sides[cells[5]]
            key, size = scaled[cells[6]], scaled[cells[7]]
        except (KeyError, ValueError):
            raise source.unreadable() from None
        counts.rows += 1
        if raw < seen:
            counts.backward += 1
        else:
            seen = raw
        yield seen, side, -key if side == BID else key, size
    source.finish()


def merged(trades: Iterator[Trade]) -> Iterator[Trade]:
    """Clarification 1, A2: consecutive rows with the same time, side and price
    are one trade of their summed size."""
    held: Trade | None = None
    for trade in trades:
        if held is not None and held[:3] == trade[:3]:
            held = (*trade[:3], held[3] + trade[3])
            continue
        if held is not None:
            yield held
        held = trade
    if held is not None:
        yield held


# ---- the book -----------------------------------------------------------------------


class Side:
    """One side: every occupied level, and the near ones sorted by size.

    Far levels stay in the feed's book for as long as they do not change, so there
    can be tens of thousands. Only the levels up to ``edge``, a little beyond the
    near band, are kept sorted by price; the others are in ``sizes`` alone."""

    __slots__ = ("edge", "high", "low", "near", "prices", "sizes")

    def __init__(self) -> None:
        self.sizes: dict[int, int] = {}
        self.prices: list[int] = []  # keys up to ``edge``, best first
        self.edge = FAR
        self.near: list[int] = []  # packed (size, key) of the near levels
        self.low, self.high = 0, -1  # the near band, in keys; empty at first

    @property
    def best(self) -> int | None:
        return self.prices[0] if self.prices else None

    def clear(self) -> None:
        self.sizes.clear()
        self.prices.clear()
        self.near.clear()
        self.low, self.high, self.edge = 0, -1, FAR

    def apply(self, rows: Sequence[Row]) -> dict[int, int]:
        """Set the levels; returns the size each changed level had before."""
        sizes, prices, near = self.sizes, self.prices, self.near
        low, high, edge = self.low, self.high, self.edge
        before: dict[int, int] = {}
        for key, new in rows:
            old = sizes.get(key, 0)
            if old == new:
                continue
            if key not in before:
                before[key] = old
            if new:
                sizes[key] = new
                if not old and key <= edge:
                    insort(prices, key)
            else:
                del sizes[key]
                if key <= edge:
                    del prices[bisect_left(prices, key)]
            if low <= key <= high:
                place = key + OFFSET
                if old:
                    del near[bisect_left(near, (old << SHIFT) + place)]
                if new:
                    insort(near, (new << SHIFT) + place)
        if not prices and sizes:  # only far levels are left: one of them is the best
            self.edge = FAR
            prices[:] = sorted(sizes)
        return before

    def widen(self, high: int, room: int) -> None:
        """Sort the prices up to ``high`` and a little beyond, if they are not yet:
        only then is every far level looked at."""
        if high > self.edge:
            edge, self.edge = self.edge, high + room
            self.prices += sorted(k for k in self.sizes if edge < k <= self.edge)

    def narrow(self, high: int, room: int) -> None:
        """Let go of prices that have become far, but never of the best one: with a
        wide spread it lies beyond the band itself."""
        if self.edge > high + 4 * room and self.prices:
            self.edge = max(high + room, self.prices[0])
            del self.prices[bisect_right(self.prices, self.edge) :]

    def move_band(self, low: int, high: int) -> None:
        """Keep exactly the levels with low <= key <= high in ``near``."""
        if low == self.low and high == self.high:
            return
        room = (high - low) // 4
        if low <= high:
            self.widen(high, room)
        self._change_band(low, high)
        if low <= high:
            self.narrow(high, room)  # last: levels that left the band were still sorted

    def _change_band(self, low: int, high: int) -> None:
        old_low, old_high = self.low, self.high
        self.low, self.high = low, high
        sizes, prices, near = self.sizes, self.prices, self.near
        if low > old_high or high < old_low:
            near[:] = sorted(
                (sizes[key] << SHIFT) + key + OFFSET
                for key in prices[bisect_left(prices, low) : bisect_right(prices, high)]
            )
            return
        for first, last, enters in (
            (old_low, low - 1, False),
            (high + 1, old_high, False),
            (low, old_low - 1, True),
            (old_high + 1, high, True),
        ):
            if first > last:
                continue
            for key in prices[bisect_left(prices, first) : bisect_right(prices, last)]:
                entry = (sizes[key] << SHIFT) + key + OFFSET
                if enters:
                    insort(near, entry)
                else:
                    del near[bisect_left(near, entry)]

    @property
    def twice_typical(self) -> int | None:
        """Twice the median size of the near levels: a whole number also when it
        is the mean of the two middle sizes."""
        near = self.near
        count = len(near)
        if not count:
            return None
        if count % 2:
            return (near[count // 2] >> SHIFT) * 2
        return (near[count // 2 - 1] >> SHIFT) + (near[count // 2] >> SHIFT)

    def plain_twice_typical(self) -> int | None:
        """The same value the plain way: every level, sorted anew."""
        return plain_twice_typical(self.sizes, self.low, self.high)


def plain_twice_typical(sizes: dict[int, int], low: int, high: int) -> int | None:
    found = sorted(size for key, size in sizes.items() if low <= key <= high)
    if not found:
        return None
    middle = len(found) // 2
    return 2 * found[middle] if len(found) % 2 else found[middle - 1] + found[middle]


def band(side: int, twice_mid: int) -> tuple[int, int]:
    """The keys within 0.25% of the mid: |price - mid| <= mid / 400."""
    low = -(-twice_mid * 399 // 800)
    high = twice_mid * 401 // 800
    return (low, high) if side == ASK else (-high, -low)


class Book:
    """Both sides, after the latest update."""

    __slots__ = ("known", "sides", "twice_mid")

    def __init__(self) -> None:
        self.sides = (Side(), Side())
        self.known = False
        self.twice_mid: int | None = None

    @property
    def crossed(self) -> bool:
        """True when a side is empty too: there is no uncrossed book to use."""
        ask, bid = self.sides[ASK].best, self.sides[BID].best
        return ask is None or bid is None or ask <= -bid

    @property
    def good_twice_mid(self) -> int | None:
        """Twice the mid of a known, uncrossed book; otherwise None."""
        return self.twice_mid if self.known and not self.crossed else None

    def apply(self, update: Update) -> tuple[dict[int, int], dict[int, int]]:
        """One whole update; returns per side what the changed levels held."""
        if update.snapshot:
            self.known = True
            for side in self.sides:
                side.clear()
        rows = update.rows
        before = (self.sides[ASK].apply(rows[ASK]), self.sides[BID].apply(rows[BID]))
        ask, bid = self.sides[ASK].best, self.sides[BID].best
        if ask is None or bid is None:
            self.twice_mid = None
            for side in self.sides:
                side.move_band(0, -1)
        else:
            self.twice_mid = ask - bid  # the bid's key is its price, negative
            for which, side in enumerate(self.sides):
                side.move_band(*band(which, self.twice_mid))
        return before


def reach(keys: Collection[int]) -> int | None:
    """The furthest key known from a snapshot: that of the 1,000th nearest level.
    None when there are fewer (clarification 2, section 5)."""
    return sorted(keys)[SNAPSHOT_LEVELS - 1] if len(keys) >= SNAPSHOT_LEVELS else None


def plain(value: int) -> str:
    """A whole number of 1e-8 as a plain decimal without trailing zeros."""
    return format((Decimal(value) / UNIT).normalize(), "f")
