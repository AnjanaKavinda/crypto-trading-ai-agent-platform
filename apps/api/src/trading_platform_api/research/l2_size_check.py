"""Stop check 10 of ``l2-free-pilot-v1`` stage 1: sizes, read a second time (#516).

A second, simple reader. It shares no code with the main one: it takes the CSV text
apart by itself, turns it into decimals and keeps a plain map of price to size. For the
opening snapshot and the 60 seconds after it, and the same after every later snapshot,
it compares with the main reader's log

- the best ask and bid and their sizes after every update (all rows of one exchange
  time), and
- the traded quantity by price and side.

The answer is "pass", or the first failing file, row and field. Never a value. It finds
errors in our software. It cannot find an error of the vendor, whose file both readers
read, nor one that builds up over hours between two snapshots.
"""

from __future__ import annotations

import gzip
from collections.abc import Iterator, Mapping, Sequence
from decimal import Decimal
from pathlib import Path

SIXTY_SECONDS = 60_000_000
SCALE = Decimal(10) ** 8  # the main reader's whole units
BUYS_AND_SELLS = {0: "buy", 1: "sell"}  # the main reader's sides; else unknown

# One stretch of the main reader: its end, its updates (time, ask, size, bid, size) and
# the traded quantity by side and price.
Stretch = tuple[int, Sequence[tuple[int | None, ...]], Mapping[tuple[int, int], int]]


class Different(Exception):
    """Where the two readers first differ: file, row and field."""


def rows_of(path: Path) -> Iterator[tuple[int, list[str]]]:
    """Row number and cells. The header is row 1."""
    with gzip.open(path, "rt", encoding="ascii", newline="\n") as handle:
        for number, line in enumerate(handle, 1):
            if number > 1:
                yield number, line.rstrip("\r\n").split(",")


def exact(value: int | None) -> Decimal | None:
    return None if value is None else abs(Decimal(value)) / SCALE


class SimpleBook:
    """Price to size and the row that last set it, for both sides."""

    def __init__(self) -> None:
        self.levels: dict[str, dict[Decimal, tuple[Decimal, int]]] = {
            "ask": {},
            "bid": {},
        }

    def put(self, side: str, price: str, amount: str, row: int) -> None:
        size = Decimal(amount)
        if size == 0:
            self.levels[side].pop(Decimal(price), None)
        else:
            self.levels[side][Decimal(price)] = size, row

    def best(self, side: str) -> tuple[Decimal | None, Decimal | None, int | None]:
        levels = self.levels[side]
        if not levels:
            return None, None, None
        price = min(levels) if side == "ask" else max(levels)
        return price, *levels[price]


def compare_books(path: Path, stretches: Sequence[Stretch]) -> list[int]:
    """Returns the times of the snapshots, as this reader sees them."""
    name = "book file"
    book = SimpleBook()
    starts: list[int] = []
    seen = 0  # updates compared in the present stretch
    latest = -1  # a row that goes back in time counts at the latest time seen
    snapshot_id = ""  # the receive time of the snapshot in hand
    time, is_snapshot = -1, False  # the update in hand
    until = -1  # the end of the present stretch
    row = 1

    def close() -> None:
        """The update in hand is complete."""
        nonlocal seen, until
        if is_snapshot:
            starts.append(time)
            until, seen = time + SIXTY_SECONDS, 0
            if len(stretches) < len(starts):
                raise Different(f"{name}, row {row}, field is_snapshot")
        if time < 0 or time > until:
            return
        updates = stretches[len(starts) - 1][1]
        if len(updates) <= seen or updates[seen][0] != time:
            raise Different(f"{name}, row {row}, field timestamp")
        main = updates[seen]
        for side, price_at in (("ask", 1), ("bid", 3)):
            price, size, set_by = book.best(side)
            if exact(main[price_at]) != price:
                raise Different(f"{name}, row {row}, field price")
            if exact(main[price_at + 1]) != size:
                raise Different(f"{name}, row {set_by or row}, field amount")
        seen += 1

    def ended(at: int) -> None:
        if starts and seen != len(stretches[len(starts) - 1][1]):
            raise Different(f"{name}, row {at}, field timestamp")

    for number, cells in rows_of(path):
        latest = max(latest, int(cells[2]))
        if cells[4] == "true":
            if cells[3] != snapshot_id:  # a new snapshot: the book starts empty
                # Rows of the same exchange time just before it belong to it.
                if time != latest:
                    close()
                ended(row)
                book, snapshot_id = SimpleBook(), cells[3]
            time, is_snapshot = latest, True
        else:
            snapshot_id = ""
            if time < 0:
                row = number
                continue  # before the first snapshot
            if time != latest:
                close()
                time, is_snapshot = latest, False
        row = number
        # Beyond the 60 seconds nothing is compared, so nothing is kept up to date.
        if is_snapshot or time <= until:
            book.put(cells[5], cells[6], cells[7], number)
    close()
    ended(row)
    if len(stretches) != len(starts):
        raise Different(f"{name}, row {row}, field is_snapshot")
    return starts


def compare_trades(
    path: Path, starts: Sequence[int], stretches: Sequence[Stretch]
) -> None:
    """A trade belongs to a stretch when it comes after the snapshot, at most 60
    seconds, and not after the next one."""
    name = "trade file"
    sums: list[dict[tuple[str, Decimal], Decimal]] = [{} for _ in starts]
    rows: list[dict[tuple[str, Decimal], int]] = [{} for _ in starts]
    at, latest, row = -1, -1, 1
    for row, cells in rows_of(path):
        latest = max(latest, int(cells[2]))
        while at + 1 < len(starts) and starts[at + 1] < latest:
            at += 1
        if at < 0 or latest > starts[at] + SIXTY_SECONDS:
            continue
        side = cells[5] if cells[5] in ("buy", "sell") else "unknown"
        key = side, Decimal(cells[6])
        sums[at][key] = sums[at].get(key, Decimal(0)) + Decimal(cells[7])
        rows[at].setdefault(key, row)
    for number, (_, _, traded) in enumerate(stretches):
        main = {
            (BUYS_AND_SELLS.get(side, "unknown"), exact(price)): exact(size)
            for (side, price), size in traded.items()
        }
        for key, first in sorted(rows[number].items(), key=lambda one: one[1]):
            if key not in main:
                same_price = any(price == key[1] for _, price in main)
                field = "side" if same_price else "price"
                raise Different(f"{name}, row {first}, field {field}")
            if main.pop(key) != sums[number][key]:
                raise Different(f"{name}, row {first}, field amount")
        if main:  # the main reader has a trade that is not in the file's stretch
            last = max(rows[number].values(), default=row)
            raise Different(f"{name}, row {last}, field timestamp")


def compare(book: Path, trades: Path, stretches: Sequence[Stretch]) -> str:
    """ "pass", or the first failing file, row and field."""
    try:
        compare_trades(trades, compare_books(book, stretches), stretches)
    except Different as exc:
        return str(exc)
    return "pass"
