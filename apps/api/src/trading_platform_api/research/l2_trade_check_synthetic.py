"""SYNTHETIC books and trades whose truth is known, for the trade-check diagnostic's
self-check and tests (#516). Nothing here is, or is made from, real data."""

from __future__ import annotations

import gzip
import random
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from trading_platform_api.research.l2_pilot0 import BOOK, COLUMNS, EXCHANGE, TRADES

START = int(datetime(2026, 10, 1, tzinfo=UTC).timestamp()) * 1_000_000
EVERY = 26_000  # microseconds between two book updates
WIDTH = 400  # levels a side in the snapshot, one tick apart
MIDDLE = 500_000  # ticks of 0.1; an invented price


@dataclass(frozen=True)
class Made:
    """One made-up market: a spread of one tick, and orders that fill at the true
    best price of their own moment."""

    updates: int = 4000
    orders: float = 1.5  # mean between two updates
    sweeps: float = 0.0  # share of orders through 30 more prices, which all come back
    moves: float = 0  # times the quote moves between two updates, by up to 2 ticks
    steps: tuple[int, ...] = (-2, -1, 1, 2)  # by how much, in ticks
    late_ms: int = 0  # the book's rows carry times this much too late
    swapped: bool = False  # buys written as sells and sells as buys
    ticks_off: int = 0  # every book price is this many ticks too high
    frozen: bool = False  # half of the time the best prices stand still in the book
    holes: int = 0  # so many updates in a row are missing, then as many are there
    seed: int = 1


def make(made: Made, folder: Path) -> dict[str, Path]:
    chance = random.Random(made.seed)
    late, off = made.late_ms * 1000, made.ticks_off

    def price(ticks: int) -> str:
        return f"{ticks // 10}.{ticks % 10}"

    book, trades = [COLUMNS[BOOK]], [COLUMNS[TRADES]]

    def level(at: int, flag: str, side: str, ticks: int, size: int) -> None:
        time = at + late
        book.append(
            f"{EXCHANGE},BTCUSDT,{time},{time + 5},{flag},{side},{price(ticks + off)},{size}"
        )

    at, ask = START + 1000, MIDDLE  # the best bid is one tick below
    shown = ask  # what the book's rows say
    for n in range(WIDTH):
        level(at, "true", "ask", ask + n, 5)
        level(at, "true", "bid", ask - 1 - n, 5)
    for number in range(made.updates):
        moments = sorted(
            (at + chance.randint(1, EVERY - 1), what)
            for what, count in (
                ("order", sum(chance.random() < made.orders / 10 for _ in range(10))),
                ("move", int(made.moves + chance.random())),
            )
            for _ in range(count)
        )
        for time, what in moments:
            if what == "move":
                ask += chance.choice(made.steps)
                continue
            buy = chance.random() < 0.5
            step, first = (1, ask) if buy else (-1, ask - 1)
            deep = 30 if chance.random() < made.sweeps else 0
            word = "buy" if buy != made.swapped else "sell"
            for n in range(deep + 1):
                trades.append(
                    f"{EXCHANGE},BTCUSDT,{time},{time + 5},{len(trades)},{word},"
                    f"{price(first + n * step)},1"
                )
        at += EVERY
        ask += chance.choice((-1, 0, 0, 1))
        if made.holes and number // made.holes % 2:
            continue
        if made.frozen and number // 400 % 2:
            level(at, "false", "ask", shown + 50, 5 + number % 2)  # only a far level
            continue
        for ticks in range(min(shown, ask), max(shown, ask)):
            up = ask > shown  # these prices change from ask to bid, or back
            level(at, "false", "ask", ticks, 0 if up else 5)
            level(at, "false", "bid", ticks, 5 if up else 0)
        level(at, "false", "bid", ask - 60, 5 + number % 2)
        shown = ask
    paths = {}
    for kind, lines in ((BOOK, book), (TRADES, trades)):
        paths[kind] = folder / f"synthetic-{kind}.csv.gz"
        text = "\n".join(lines) + "\n"
        paths[kind].write_bytes(gzip.compress(text.encode(), 1, mtime=0))
    return paths
