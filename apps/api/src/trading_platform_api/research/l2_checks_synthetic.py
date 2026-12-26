"""SYNTHETIC cases with known answers for the checks of changes 1 and 2 (#516): the
size check and the counting of W. Used by the self-check and the tests. Nothing here
is, or is made from, real data."""

from __future__ import annotations

import gzip
from collections.abc import Iterator, Sequence
from datetime import date
from pathlib import Path

from trading_platform_api.research.l2_book import Source
from trading_platform_api.research.l2_day import SizeLog, process
from trading_platform_api.research.l2_pilot0 import BOOK, COLUMNS, EXCHANGE, TRADES
from trading_platform_api.research.l2_report import trade_figures
from trading_platform_api.research.l2_size_check import compare
from trading_platform_api.research.l2_trade_check_synthetic import START
from trading_platform_api.research.read_only_report import ReadOnlyError

DAY = date(2026, 10, 1)
UNIT = 10**8

BookRow = tuple[int, int, bool, str, str, str]  # ms, receive ms, snapshot, side, ...
TradeRow = tuple[int, str, str, str]  # ms, side, price, amount

OPENING: list[BookRow] = [
    (0, 1, True, side, str(price), "5")
    for side, prices in (("ask", (101, 102, 103)), ("bid", (100, 99, 98)))
    for price in prices
]


def write(
    folder: Path, name: str, book: Sequence[BookRow], trades: Sequence[TradeRow]
) -> tuple[Path, Path]:
    lines = {
        BOOK: [
            f"{START + at * 1000},{START + seen * 1000},{str(flag).lower()},"
            f"{side},{price},{amount}"
            for at, seen, flag, side, price, amount in book
        ],
        TRADES: [
            f"{START + at * 1000},{START + at * 1000 + 5},{number},{side},{price},{amount}"
            for number, (at, side, price, amount) in enumerate(trades)
        ],
    }
    paths = []
    for kind, rows in lines.items():
        paths.append(folder / f"{name}-{kind}.csv.gz")
        text = [COLUMNS[kind], *(f"{EXCHANGE},BTCUSDT,{row}" for row in rows)]
        paths[-1].write_bytes(gzip.compress(("\n".join(text) + "\n").encode(), 1))
    return paths[0], paths[1]


def sources(paths: tuple[Path, Path]) -> tuple[Source, Source]:
    book, trades = paths
    return Source(book, BOOK, "BTCUSDT", DAY), Source(trades, TRADES, "BTCUSDT", DAY)


def main_reader(paths: tuple[Path, Path]) -> SizeLog:
    log = SizeLog()
    process(*sources(paths), lambda: None, log)
    return log


# What it is, the rows after the opening, the trades, and what must be the best ask,
# its size, the best bid, its size, and the traded quantity of buys and sells at last.
Case = tuple[
    str, list[BookRow], list[TradeRow], tuple[int, int, int, int], tuple[int, int]
]
CASES: tuple[Case, ...] = (
    (
        "a size is replaced, not added",
        [(100, 101, False, "ask", "101", "7")],
        [],
        (101, 7, 100, 5),
        (0, 0),
    ),
    (
        "a level is removed by zero",
        [(100, 101, False, "bid", "100", "0")],
        [],
        (101, 5, 99, 5),
        (0, 0),
    ),
    (
        "a snapshot resets the book",
        [
            (100, 101, True, "ask", "105", "2"),
            (100, 101, True, "bid", "104", "3"),
        ],
        [(50, "buy", "101", "1"), (150, "buy", "105", "4")],
        (105, 2, 104, 3),
        (4, 0),
    ),
    (
        "repeated rows",
        [(100, 101, False, "ask", "101", "6")] * 3,
        [],
        (101, 6, 100, 5),
        (0, 0),
    ),
    (
        "two messages with one exchange time",
        [
            (100, 101, False, "ask", "101", "0"),
            (100, 103, False, "ask", "101", "9"),
        ],
        [],
        (101, 9, 100, 5),
        (0, 0),
    ),
    (
        "tied trades",
        [(100, 101, False, "ask", "101", "8")],
        [
            (100, "buy", "101", "1"),
            (100, "buy", "101", "1"),
            (100, "sell", "100", "2"),
        ],
        (101, 8, 100, 5),
        (2, 2),
    ),
)


def fail(what: str, seen: object) -> ReadOnlyError:
    return ReadOnlyError(f"SELF_CHECK_FAILED: {what}: {seen}")


def check_the_checks(folder: Path) -> Iterator[str]:
    """Each case as it passes; a refusal at the first that does not."""
    for number, (what, rows, trades, best, traded) in enumerate(CASES):
        paths = write(folder, str(number), [*OPENING, *rows], trades)
        log = main_reader(paths)
        _, updates, sums = log.stretches[-1]
        seen = tuple(abs(value or 0) // UNIT for value in updates[-1][1:])
        by_side = tuple(
            sum(size for (side, _), size in sums.items() if side == which) // UNIT
            for which in (0, 1)
        )
        answer = compare(*paths, log.stretches)
        if (seen, by_side, answer) != (best, traded, "pass"):
            raise fail(what, answer)
        yield f"sizes: {what}: {answer}"

    right: list[BookRow] = [*OPENING, (100, 101, False, "ask", "101", "7")]
    wrong = [*right[:-1], (100, 101, False, "ask", "101", "70")]
    deal: TradeRow = (50, "buy", "101", "3")
    good = write(folder, "right", right, [deal])
    for what, paths, wanted in (
        (
            "a book size wrong by ten times",
            write(folder, "book", wrong, [deal]),
            "book file, row 8, field amount",
        ),
        (
            "a traded size wrong by ten times",
            write(folder, "trades", right, [(50, "buy", "101", "30")]),
            "trade file, row 2, field amount",
        ),
    ):
        answer = compare(*good, main_reader(paths).stretches)
        if answer != wanted:
            raise fail(what, answer)
        yield f"sizes: {what} is caught: {answer}"

    # Two used orders. The first has one row at its first price, which the book shows;
    # the second has four, which it never shows. W counts rows, so it is 1 of 5; a W
    # that counted each order once would be 1 of 2, as M is.
    unequal: list[TradeRow] = [(50, "buy", "101", "1"), *[(150, "buy", "150", "1")] * 4]
    later: list[BookRow] = [
        *OPENING,
        (100, 101, False, "bid", "98", "6"),
        (200, 201, False, "bid", "98", "7"),
    ]
    result = process(*sources(write(folder, "w", later, unequal)), lambda: None)
    found = trade_figures([result.counts])
    if (found.window, found.match) != (
        type(found.window)(1, 5),
        type(found.match)(1, 2),
    ):
        raise fail("W counted by rows", found.window)
    yield "W counts rows and M counts orders: 1 of 5 and 1 of 2"
