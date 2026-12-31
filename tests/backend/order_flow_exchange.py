"""A made-up exchange for the live order-flow tests (#516). SYNTHETIC data only.

Every price, trade and book here is invented by a seeded generator; nothing was ever
read from a real market.
"""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

T0 = 1_800_000_000_000  # a made-up minute start, ms
TICK = Decimal("0.10")


@dataclass
class Sent:
    kind: str  # trade | change
    at: int  # exchange time
    data: dict[str, Any]


class MadeUp:
    """One coin's true history: trades, book changes and the book after each."""

    def __init__(self, seed: int, start: int = T0, seconds: int = 120) -> None:
        self.rng = random.Random(seed)
        self.sent: list[Sent] = []
        self.books: dict[int, tuple[dict[str, str], dict[str, str]]] = {}
        self.times: dict[int, int] = {}
        bids = {str(Decimal(9000) - TICK * i): "1.5" for i in range(1, 40)}
        asks = {str(Decimal(9000) + TICK * i): "1.5" for i in range(1, 40)}
        update, agg = 1000, 500
        self.keep(update, start, bids, asks)
        for step in range(seconds * 10):
            at = start + step * 100
            for _ in range(self.rng.choice((0, 0, 1, 2))):
                agg += 1
                self.sent.append(
                    Sent(
                        "trade",
                        at + 10,
                        {
                            "e": "aggTrade",
                            "a": agg,
                            "f": agg * 2,
                            "l": agg * 2 + 1,
                            "p": str(Decimal(9000) + self.rng.randint(-9, 9) * TICK),
                            "q": str(Decimal(self.rng.randint(1, 900)) / 1000),
                            "T": at + 10,
                            "m": self.rng.random() < 0.5,
                        },
                    )
                )
            previous, first = update, update + 1
            update += self.rng.randint(1, 5)
            rows: dict[str, list[list[str]]] = {"b": [], "a": []}
            for name, side, sign in (("b", bids, -1), ("a", asks, 1)):
                for _ in range(self.rng.randint(0, 2)):
                    price = str(Decimal(9000) + sign * TICK * self.rng.randint(1, 39))
                    amount = self.rng.choice(("0", "0.7", "2.25", "8"))
                    side[price] = amount
                    rows[name].append([price, amount])
                    if amount == "0":
                        del side[price]
            self.sent.append(
                Sent(
                    "change",
                    at + 20,
                    {
                        "e": "depthUpdate",
                        "U": first,
                        "u": update,
                        "pu": previous,
                        "T": at + 20,
                        **rows,
                    },
                )
            )
            self.keep(update, at + 20, bids, asks)

    def keep(
        self, update: int, at: int, bids: dict[str, str], asks: dict[str, str]
    ) -> None:
        self.books[update] = (dict(bids), dict(asks))
        self.times[update] = at

    def picture(self, at: int) -> dict[str, Any]:
        """The book as the exchange would answer it at ``at``."""
        at = max(at, min(self.times.values()))
        update = max(u for u, t in self.times.items() if t <= at)
        bids, asks = self.books[update]
        return {
            "lastUpdateId": update,
            "bids": [list(row) for row in bids.items()],
            "asks": [list(row) for row in asks.items()],
        }

    def trades(self) -> list[Sent]:
        return [one for one in self.sent if one.kind == "trade"]


# ---- a whole made-up market for the live program, in made-up time ------------------


class QuickLoop(asyncio.SelectorEventLoop):
    """Time jumps to the next thing that is due, so hours pass in seconds."""

    def __init__(self) -> None:
        super().__init__()
        self.passed = 0.0
        select = self._selector.select  # type: ignore[attr-defined]

        def jump(timeout: float | None = None) -> Any:
            if timeout is None:
                raise RuntimeError("nothing is due any more")
            self.passed += timeout
            return select(0)

        self._selector.select = jump  # type: ignore[attr-defined]

    def time(self) -> float:
        return self.passed


MINUTE = 60_000
DAY = 1_440 * MINUTE
A_MINUTE = 6  # trades in every minute
CHANGE_MS = 2_000


@dataclass(frozen=True)
class Shape:
    """One made-up minute: highest, lowest and last price, sold and bought."""

    high: int
    low: int
    close: int
    sold: str = "1"
    bought: str = "1"


class Exchange:
    """Two coins, each minute made by a rule, so any part can be asked for again."""

    MIDS = {"BTCUSDT": 90_000, "ETHUSDT": 3_000}
    base = 20_700 * DAY  # early September 2026: every number counts from here

    def __init__(self, start: int, shapes: dict[int, Shape]) -> None:
        self.start, self.shapes = start, shapes  # BTC only; by the minute's start
        self.down: list[tuple[int, int]] = []  # no connection from, to
        self.lost: set[tuple[str, int]] = set()  # (coin, trade number) never sent
        self.asked: list[str] = []
        self.refuse: dict[str, int] = {}  # path: how often it still fails
        self.paid_every: dict[str, int] = {}  # coins in the list of intervals
        self.sleeps: tuple[int, int] | None = None  # the computer: from, how long

    def now(self) -> int:
        now = self.computer()
        slept = self.sleeps is not None and now >= self.sleeps[0]
        return now + (self.sleeps[1] if self.sleeps and slept else 0)

    def computer(self) -> int:
        """The computer's clock. While it sleeps, the program and all its clocks stand
        still; the exchange goes on."""
        return self.start + int(asyncio.get_running_loop().time() * 1000)

    def shape(self, coin: str, minute: int) -> Shape:
        if coin == "BTCUSDT" and minute in self.shapes:
            return self.shapes[minute]
        mid = self.MIDS[coin]
        level = self._level(coin, minute)
        wide = mid // 9000 or 1
        amount = str(Decimal(1) + Decimal(minute // MINUTE % 10) / 10)
        more = str(Decimal(amount) + Decimal(minute // MINUTE % 7 - 3) / 10)
        return Shape(level + wide, level - wide, level, amount, more)

    def _level(self, coin: str, minute: int) -> int:
        """Where the last made shape left the price."""
        if coin == "BTCUSDT":
            before = [at for at in self.shapes if at < minute]
            if before:
                return self.shapes[max(before)].close
        return self.MIDS[coin]

    def trades(self, coin: str, minute: int) -> list[dict[str, Any]]:
        one = self.shape(coin, minute)
        rows = (
            (1_000, one.close, "0.001", False),
            (5_000, one.high, one.bought, False),
            (15_000, one.low, one.sold, True),
            (30_000, one.low, "0.001", False),
            (45_000, one.close, "0.001", False),
            (59_500, one.close, "0.001", False),
        )
        number = (minute - self.base) // MINUTE * A_MINUTE
        return [
            {
                "e": "aggTrade",
                "s": coin,
                "a": number + k,
                "f": number + k,
                "l": number + k,
                "p": str(price),
                "q": quantity,
                "T": minute + second,
                "m": sold,
            }
            for k, (second, price, quantity, sold) in enumerate(rows)
        ]

    def change(self, coin: str, at: int) -> dict[str, Any]:
        number = (at - self.base) // CHANGE_MS * 10
        return {
            "e": "depthUpdate",
            "s": coin,
            "U": number - 9,
            "u": number,
            "pu": number - 10,
            "T": at,
            "b": [],
            "a": [],
        }

    def book(self, coin: str, at: int) -> dict[str, Any]:
        price = self._level(coin, at - at % MINUTE + MINUTE)
        step = Decimal(self.MIDS[coin]) / 180_000
        return {
            "lastUpdateId": (at - self.base) // CHANGE_MS * 10,
            "bids": [[str(price - step * k), "5"] for k in range(1, 1001)],
            "asks": [[str(price + step * k), "5"] for k in range(1, 1001)],
        }

    # the exchange's side of a connection and of a request ---------------------------

    def is_down(self, at: int) -> bool:
        return any(since <= at < until for since, until in self.down)

    @asynccontextmanager
    async def connect(self, url: str) -> AsyncIterator[Any]:
        self.asked.append(url)
        if self.is_down(self.now()):
            raise OSError("no connection")
        await asyncio.sleep(0.05)
        yield self._messages("depth" in url)

    async def _messages(self, book: bool) -> AsyncIterator[str]:
        since = self.now()
        minute = since - since % MINUTE
        while True:
            rows = []
            for coin in self.MIDS:
                if book:
                    rows += [
                        self.change(coin, at)
                        for at in range(minute, minute + MINUTE, CHANGE_MS)
                    ]
                else:
                    rows += self.trades(coin, minute)
            for row in sorted(rows, key=lambda row: row["T"]):
                if row["T"] < since or (not book and (row["s"], row["a"]) in self.lost):
                    continue
                wait = (row["T"] + 30 - self.now()) / 1000
                if wait > 0:
                    await asyncio.sleep(wait)
                if self.is_down(self.now()):
                    raise OSError("the connection broke")
                yield json.dumps({"stream": "made-up", "data": row})
            minute += MINUTE

    def answer(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and "X-MBX-APIKEY" not in request.headers
        path, asked = request.url.path, request.url.params
        self.asked.append(path)
        if self.is_down(self.now()):
            raise httpx.ConnectError("no connection")
        if self.refuse.get(path, 0) > 0:
            self.refuse[path] -= 1
            return httpx.Response(500)
        return httpx.Response(200, json=self._body(path, asked))

    def _body(self, path: str, asked: Any) -> Any:
        if path == "/fapi/v1/time":
            return {"serverTime": self.now()}
        if path == "/fapi/v1/exchangeInfo":
            rules = [
                {"filterType": "PRICE_FILTER", "tickSize": "0.10"},
                {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001"},
                {
                    "filterType": "MARKET_LOT_SIZE",
                    "stepSize": "0.001",
                    "minQty": "0.001",
                },
                {"filterType": "MIN_NOTIONAL", "notional": "50"},
            ]
            return {"symbols": [{"symbol": c, "filters": rules} for c in self.MIDS]}
        if path == "/fapi/v1/fundingInfo":
            return [
                {"symbol": coin, "fundingIntervalHours": hours}
                for coin, hours in {"MADEUPUSDT": 4, **self.paid_every}.items()
            ]
        coin = asked["symbol"]
        if path == "/fapi/v1/depth":
            return self.book(coin, self.now())
        since, until = int(asked["startTime"]), int(asked["endTime"])
        if path == "/fapi/v1/fundingRate":
            return [
                {
                    "symbol": coin,
                    "fundingTime": at,
                    "fundingRate": "0.0001",
                    "markPrice": str(self.MIDS[coin]),
                }
                for at in range(self.base, min(until, self.now()) + 1, 8 * 60 * MINUTE)
                if since <= at
            ]
        assert path == "/fapi/v1/klines"
        step = {"1m": MINUTE, "15m": 15 * MINUTE, "4h": 240 * MINUTE, "1d": DAY}[
            asked["interval"]
        ]
        first = -(-since // step) * step
        starts = range(first, until + 1, step)[: int(asked["limit"])]
        return [self.candle(coin, at, step) for at in starts if at <= self.now()]

    def candle(self, coin: str, start: int, step: int) -> list[Any]:
        if step == MINUTE:
            rows = self.trades(coin, start)
        else:  # long ones: the calm level is enough here
            rows = self.trades(coin, start) + self.trades(coin, start + step - MINUTE)
        prices = [Decimal(row["p"]) for row in rows]
        total = sum(Decimal(row["q"]) for row in rows)
        bought = sum(Decimal(row["q"]) for row in rows if not row["m"])
        return [
            start,
            str(prices[0]),
            str(max(prices)),
            str(min(prices)),
            str(prices[-1]),
            str(total),
            start + step - 1,
            "0",
            len(rows),
            str(bought),
            "0",
            "0",
        ]
