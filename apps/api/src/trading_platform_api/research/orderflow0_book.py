"""futures-orderflow-full-v1 step 0: rebuild source B's order book.

Source B publishes one Parquet file per coin and hour: one row per price level,
``snapshot`` rows (a full book: an hour-start checkpoint, or the exchange's own
snapshot after a connect or a gap) and ``update`` rows (the new size at a price; 0
removes it), in replay order. Each update names the previous update's final id
(``prev_final_update_id``); any other value is a sequence gap.

The book is *known* at a whole second only when it is proven: the next message
must continue the sequence. A gap ends validity, back to the last good message,
until the next snapshot. Nothing is filled in.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from importlib import import_module
from pathlib import Path
from typing import Any

from trading_platform_api.research.orderflow0_rules import (
    VENDOR_OUTAGES,
    Step0Error,
    scaled,
)

DAY_MS = 86_400_000
HOUR_MS = 3_600_000
SECONDS = 86_400
BOOK_COLUMNS = (
    "received_time",
    "event_time",
    "transaction_time",
    "symbol",
    "event_type",
    "first_update_id",
    "final_update_id",
    "prev_final_update_id",
    "last_update_id",
    "side",
    "price",
    "quantity",
    "order_count",
)
Level = tuple[str, int, int]  # side ("bid" or "ask"), price, size
Levels = dict[int, int]
OUTAGES = tuple(
    (
        int(datetime.fromisoformat(f"{first}:00:00+00:00").timestamp()) * 1000,
        int(datetime.fromisoformat(f"{last}:00:00+00:00").timestamp()) * 1000 + HOUR_MS,
    )
    for first, last in VENDOR_OUTAGES
)


@dataclass(frozen=True)
class Message:
    """One snapshot or one update: consecutive rows with the same ids and times."""

    snapshot: bool
    time_ms: int
    received_ns: int
    transacted: bool
    first: int | None
    final: int | None
    previous: int | None
    last: int | None
    levels: tuple[Level, ...]


@dataclass
class Gap:
    start_ms: int
    reason: str
    end_ms: int | None = None
    cause: str = "unexplained"


@dataclass
class Rebuilder:
    """One coin and UTC day. ``on_second(s, bids, asks)`` runs for each whole
    second, with None for both sides when the book is not known then."""

    start_ms: int
    on_second: Callable[[int, Levels | None, Levels | None], None]
    bids: Levels = field(default_factory=dict)
    asks: Levels = field(default_factory=dict)
    known: bool = False
    bridging: bool = False  # a snapshot is loaded, its first update is awaited
    last_id: int | None = None
    last_ms: int = 0
    next_second: int = 0
    gaps: list[Gap] = field(default_factory=list)
    open_gap: Gap | None = None
    stale: int = 0

    def _emit(self, until_ms: int, known: bool) -> None:
        """Every whole second strictly before ``until_ms``."""
        while (
            self.next_second < SECONDS
            and self.start_ms + self.next_second * 1000 < until_ms
        ):
            if known and self.bids and self.asks:
                self.on_second(self.next_second, self.bids, self.asks)
            else:
                self.on_second(self.next_second, None, None)
            self.next_second += 1

    def lose(self, reason: str, now_ms: int) -> None:
        """The book is no longer known, from the last proven message on."""
        self._emit(now_ms, False)
        if self.known:
            self.open_gap = Gap(self.last_ms, reason)
            self.gaps.append(self.open_gap)
        self.known = self.bridging = False
        self.last_id = None

    def _close_gap(self, now_ms: int, exchange_snapshot: bool) -> None:
        gap, self.open_gap = self.open_gap, None
        if gap is not None:
            gap.end_ms = now_ms
            gap.cause = cause(gap.start_ms, now_ms, exchange_snapshot)

    def feed(self, message: Message) -> None:
        if message.snapshot:
            self._snapshot(message)
        else:
            self._update(message)

    def _snapshot(self, message: Message) -> None:
        # A checkpoint repeats the book at the hour; anything else is the
        # exchange's own snapshot.
        if not (self.known and message.last == self.last_id):
            if self.known:
                self.lose("SNAPSHOT_NOT_CONTINUOUS", message.time_ms)
            self._emit(message.time_ms, False)
            self._close_gap(message.time_ms, not is_checkpoint(message))
        if message.last is None:
            raise Step0Error("UNEXPECTED_LAYOUT: a snapshot without its update id")
        self.bids = {p: q for side, p, q in message.levels if side == "bid" and q}
        self.asks = {p: q for side, p, q in message.levels if side == "ask" and q}
        self.known = self.bridging = True
        self.last_id = message.last
        self.last_ms = message.time_ms

    def _update(self, message: Message) -> None:
        if not self.known:
            self._emit(message.time_ms, False)
            return
        first, final, last = message.first, message.final, self.last_id
        if first is None or final is None or last is None:
            raise Step0Error("UNEXPECTED_LAYOUT: an update without its ids")
        if final <= last:
            self.stale += 1  # already in the book
            return
        continuous = message.previous == last
        if self.bridging and first <= last:
            continuous = True
        if not continuous:
            self.lose("SEQUENCE_GAP", message.time_ms)
            return
        self._emit(message.time_ms, True)
        for side, price, quantity in message.levels:
            book = self.bids if side == "bid" else self.asks
            if quantity:
                book[price] = quantity
            else:
                book.pop(price, None)
        self.bridging = False
        self.last_id = final
        self.last_ms = message.time_ms

    def finish(self) -> None:
        self._emit(self.start_ms + DAY_MS, False)  # no later message proves it
        if self.open_gap is not None:
            self._close_gap(self.start_ms + DAY_MS, False)


def is_checkpoint(message: Message) -> bool:
    """Written by the vendor at the exact hour, without a transaction time."""
    return message.received_ns % (HOUR_MS * 10**6) == 0 and not message.transacted


def cause(start_ms: int, end_ms: int, exchange_snapshot: bool) -> str:
    if any(start_ms < stop and end_ms > begin for begin, stop in OUTAGES):
        return "vendor_listed"
    return "re_snapshot" if exchange_snapshot else "unexplained"


# ---- files ------------------------------------------------------------------------


def _arrow() -> Any:
    """Optional dependency (the ``orderflow`` extra), imported when needed."""
    try:
        pyarrow = import_module("pyarrow")
        import_module("pyarrow.parquet")
    except ImportError:
        raise Step0Error(
            "PYARROW_MISSING: run  .venv\\Scripts\\python -m pip install pyarrow"
        ) from None
    return pyarrow


def read_table(path: Path, columns: Sequence[str]) -> tuple[Any, dict[str, str]]:
    """The hour file and its column types; also accepts zstd-wrapped Parquet.

    Every byte is read through a handle this function opens and closes itself,
    so no file is still open when it is deleted (here or by the caller).
    pyarrow can keep a file it opened by path for a moment after its read
    returns, and Windows refuses to delete an open file (WinError 32).
    """
    pa = _arrow()
    plain = path
    try:
        with path.open("rb") as handle:
            wrapped = handle.read(4) == b"\x28\xb5\x2f\xfd"
            if wrapped:
                handle.seek(0)
                plain = path.with_suffix(".plain")
                with (
                    pa.CompressedInputStream(handle, "zstd") as packed,
                    plain.open("wb") as out,
                ):
                    while block := packed.read(1 << 20):
                        out.write(block)
        with plain.open("rb") as handle:
            parquet = pa.parquet.ParquetFile(handle)
            try:
                schema = parquet.schema_arrow
                layout = {name: str(schema.field(name).type) for name in schema.names}
                absent = [name for name in columns if name not in layout]
                if absent:
                    raise Step0Error(f"UNEXPECTED_LAYOUT: {path.name} lacks {absent}")
                return parquet.read(columns=list(columns)), layout
            finally:
                parquet.close()
    except (pa.ArrowException, OSError) as exc:
        raise Step0Error(f"{path.name}: unreadable ({type(exc).__name__})") from None
    finally:
        if plain != path:  # after both handles above are closed
            plain.unlink(missing_ok=True)


def _rows(table: Any) -> Iterator[tuple[Any, ...]]:
    for batch in table.to_batches(max_chunksize=1 << 16):
        yield from zip(*(column.to_pylist() for column in batch.columns), strict=True)


def unique_rows(table: Any) -> tuple[int, Iterator[tuple[Any, ...]]]:
    """(exact duplicate rows, the rows in order with later copies removed)."""
    names = table.column_names
    counted = table.group_by(names, use_threads=False).aggregate([([], "count_all")])
    duplicates = table.num_rows - counted.num_rows
    if not duplicates:
        return 0, _rows(table)
    pa = _arrow()
    pc = import_module("pyarrow.compute")
    repeated = counted.filter(pc.greater(counted["count_all"], pa.scalar(1)))
    watch = set(_rows(repeated.select(names)))

    def kept() -> Iterator[tuple[Any, ...]]:
        seen: set[tuple[Any, ...]] = set()
        for row in _rows(table):
            if row in watch:
                if row in seen:
                    continue
                seen.add(row)
            yield row

    return duplicates, kept()


def messages(rows: Iterator[tuple[Any, ...]], coin: str) -> Iterator[Message]:
    """Consecutive rows with one key are one message (``BOOK_COLUMNS`` order)."""
    cache: dict[str, int] = {}
    key: tuple[Any, ...] | None = None
    levels: list[Level] = []

    def number(text: str) -> int:
        value = cache.get(text)
        if value is None:
            if len(cache) > 1 << 20:
                cache.clear()
            value = cache[text] = scaled(text)
        return value

    def build() -> Message:
        assert key is not None
        received, event, transaction, kind, first, final, previous, last = key
        if kind not in ("snapshot", "update") or event is None or received is None:
            raise Step0Error(f"UNEXPECTED_LAYOUT: event {str(kind)[:20]!r}")
        return Message(
            kind == "snapshot",
            int(event),
            int(received),
            transaction is not None,
            first,
            final,
            previous,
            last,
            tuple(levels),
        )

    for row in rows:
        if row[3] != coin:
            raise Step0Error("UNEXPECTED_LAYOUT: a row of another symbol")
        here = (row[0], row[1], row[2], row[4], row[5], row[6], row[7], row[8])
        if here != key:
            if key is not None:
                yield build()
            key, levels = here, []
        if row[9] in ("bid", "ask"):  # anything else is a "no change" row
            levels.append((row[9], number(row[10]), number(row[11])))
    if key is not None:
        yield build()
