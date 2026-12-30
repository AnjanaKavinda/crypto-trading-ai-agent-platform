"""Public market data of the exchange for the live order-flow list.

Two public streams (the trades; the order book) and a few
public ``GET`` requests. No key, no account and no order: there is no code here that
could send one.

- A connection lasts at most 24 hours at the exchange, so it is renewed after 22: the
  new one is there before the old one goes, and what both bring is counted once.
- After a loss the program waits 1, 2, 4 ... 60 seconds before it tries again; the wait
  starts over only after a connection that held for a minute.
- If the exchange asks for fewer requests, every request waits as long as it says.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, suppress
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from trading_platform_api.order_flow_live.merge import BOOK, TRADES, Merger, Message
from trading_platform_api.recorder.runner import (
    ADAPTIVE_MIN_SECONDS,
    EDGE_FRACTION,
    SNAPSHOT_LIMIT,
)

LOGGER = logging.getLogger(__name__)

REST = "https://fapi.binance.com"
SOCKETS = {
    TRADES: ("wss://fstream.binance.com/market/stream", ("aggTrade",)),
    BOOK: ("wss://fstream.binance.com/public/stream", ("depth@100ms",)),
}
RENEW_SECONDS = 22 * 3600
RENEW_AGAIN_SECONDS = 600
OVERLAP_SECONDS = 5
HELD_SECONDS = 60
QUIET_SECONDS = 30  # a connection that says nothing is given up
MAX_WAIT = 60.0
LIMITED_WAIT = 120.0

Messages = AbstractAsyncContextManager[AsyncIterator[str | bytes]]
Connect = Callable[[str], Messages]


class RequestFailed(RuntimeError):
    """A public request gave no usable answer. The reason holds no address."""


def address(stream: str, coins: Sequence[str]) -> str:
    base, names = SOCKETS[stream]
    return f"{base}?streams=" + "/".join(
        f"{coin.lower()}@{name}" for coin in coins for name in names
    )


def public_socket(url: str) -> Any:
    from websockets.asyncio.client import connect

    return connect(url, ping_interval=20, max_size=2**23, open_timeout=20)


class PublicRequests:
    """Keyless ``GET`` requests, one at a time, that obey the exchange's limits."""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.client = httpx.AsyncClient(
            base_url=REST, transport=transport, timeout=20.0
        )
        self.sleep = sleep
        self.lock = asyncio.Lock()
        self.hold = 0.0

    async def get(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        async with self.lock:
            if self.hold:
                await self.sleep(self.hold)
                self.hold = 0.0
            try:
                answer = await self.client.get(path, params=dict(params or {}))
            except httpx.HTTPError as exc:
                raise RequestFailed(type(exc).__name__) from None
            if answer.status_code in (418, 429):
                self.hold = max(LIMITED_WAIT, _seconds(answer))
            if answer.status_code != 200:
                raise RequestFailed(f"HTTP {answer.status_code}")
            try:
                return answer.json()
            except ValueError:
                raise RequestFailed("unreadable answer") from None

    async def server_time(self) -> int:
        try:
            return int((await self.get("/fapi/v1/time"))["serverTime"])
        except (KeyError, TypeError, ValueError):
            raise RequestFailed("unexpected answer") from None

    async def picture(self, coin: str) -> dict[str, Any]:
        body = await self.get(
            "/fapi/v1/depth", {"symbol": coin, "limit": SNAPSHOT_LIMIT}
        )
        if not isinstance(body, dict):
            raise RequestFailed("unexpected answer")
        return body

    async def order_rules(self, coins: Sequence[str]) -> dict[str, dict[str, str]]:
        """Tick, lot, smallest quantity and smallest order of today, as given."""
        body = await self.get("/fapi/v1/exchangeInfo")
        try:
            found = {}
            for one in body["symbols"]:
                if one["symbol"] not in coins:
                    continue
                filters = {f["filterType"]: f for f in one["filters"]}
                market = filters["MARKET_LOT_SIZE"]
                found[one["symbol"]] = {
                    "tick": _positive(filters["PRICE_FILTER"]["tickSize"]),
                    "lot": _positive(filters["LOT_SIZE"]["stepSize"]),
                    "smallest_quantity": _positive(filters["LOT_SIZE"]["minQty"]),
                    "market_lot": _positive(market["stepSize"]),
                    "market_smallest_quantity": _positive(market["minQty"]),
                    "smallest_order_usdt": _positive(
                        filters["MIN_NOTIONAL"]["notional"]
                    ),
                }
        except (KeyError, TypeError, ValueError):
            raise RequestFailed("unexpected answer") from None
        if set(found) != set(coins):
            raise RequestFailed("a coin is missing")
        return found


def _seconds(answer: httpx.Response) -> float:
    try:
        return min(max(float(answer.headers.get("Retry-After", "0")), 0.0), 86_400.0)
    except ValueError:
        return 0.0


def _positive(value: Any) -> str:
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("not a number") from None
    if not number.is_finite() or number <= 0:
        raise ValueError("not positive")
    return str(value)


class Feed:
    """Keeps the two streams and the pictures going, and hands every message on."""

    def __init__(
        self,
        mergers: Mapping[str, Merger],
        requests: PublicRequests,
        now: Callable[[], int],
        give: Callable[[str, list[Message]], None],
        *,
        connect: Connect = public_socket,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        note: Callable[..., Any] = lambda *_, **__: None,
    ) -> None:
        self.mergers, self.requests, self.now = mergers, requests, now
        self.give = give  # (coin, messages in order)
        self.connect, self.sleep, self.note = connect, sleep, note
        self.up = {TRADES: False, BOOK: False}
        self.last_message: dict[str, int | None] = {TRADES: None, BOOK: None}
        self.unreadable = 0

    # ---- messages ----------------------------------------------------------------

    def message(self, stream: str, raw: str | bytes) -> None:
        received = self.now()
        self.last_message[stream] = received
        try:
            msg = json.loads(raw)
            merger = self.mergers.get(msg["data"]["s"])
        except (ValueError, KeyError, TypeError):
            self.unreadable += 1
            return
        if merger is not None:
            self.give(merger.coin, merger.message(stream, msg, received))

    def poll(self) -> None:
        """Every fraction of a second: what has waited long enough goes on."""
        now = self.now()
        for coin, merger in self.mergers.items():
            self.give(coin, merger.poll(now))

    # ---- connections -------------------------------------------------------------

    async def _session(self, stream: str, first: asyncio.Event) -> str:
        """One connection, from its start to its end. Returns why it ended."""
        try:
            async with (
                asyncio.timeout(QUIET_SECONDS) as quiet,
                self.connect(address(stream, tuple(self.mergers))) as messages,
            ):
                async for raw in messages:
                    quiet.reschedule(asyncio.get_running_loop().time() + QUIET_SECONDS)
                    first.set()
                    self.up[stream] = True
                    self.message(stream, raw)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - named in the log, then tried again
            return type(exc).__name__
        return "closed by the exchange"

    async def keep(self, stream: str) -> None:
        """This stream, for ever."""
        wait = 1.0
        current: asyncio.Task[str] | None = None
        try:
            while True:
                began = self.now()
                current = asyncio.create_task(self._session(stream, asyncio.Event()))
                renew: float = RENEW_SECONDS
                while True:
                    ended, _ = await asyncio.wait({current}, timeout=renew)
                    if ended:
                        break
                    current, renewed = await self._renew(stream, current)
                    renew = RENEW_SECONDS if renewed else RENEW_AGAIN_SECONDS
                reason = current.result()
                self.up[stream] = False
                for merger in self.mergers.values():
                    merger.disconnected(stream)
                self.note("disconnected", stream=stream, reason=reason)
                if self.now() - began >= HELD_SECONDS * 1000:
                    wait = 1.0
                await self.sleep(wait)
                wait = min(wait * 2, MAX_WAIT)
        finally:
            if current is not None:
                await _stop(current)

    async def _renew(
        self, stream: str, old: asyncio.Task[str]
    ) -> tuple[asyncio.Task[str], bool]:
        """The next connection beside the old one, then the old one goes."""
        first = asyncio.Event()
        new = asyncio.create_task(self._session(stream, first))
        waiting = asyncio.create_task(first.wait())
        try:
            await asyncio.wait(
                {new, waiting}, timeout=60, return_when=asyncio.FIRST_COMPLETED
            )
            if not first.is_set() or new.done():
                await _stop(new)
                self.note("renewal_failed", stream=stream)
                return old, False
            await asyncio.wait({new}, timeout=OVERLAP_SECONDS)
            if new.done():
                return old, False
        except asyncio.CancelledError:
            await _stop(new)
            raise
        finally:
            await _stop(waiting)
        await _stop(old)
        self.note("renewed", stream=stream)
        return new, True

    # ---- pictures ----------------------------------------------------------------

    def near_edge(self, merger: Merger) -> bool:
        """The recorder's rule: the last price is close to the end of what is known."""
        known, price = merger.known_range, merger.last_price
        if known is None or price is None:
            return False
        low, high = known
        half = (high - low) / 2
        return half > 0 and abs(price - low - half) >= half * (1 - EDGE_FRACTION)

    async def pictures(self, coin: str) -> None:
        """A picture whenever this coin's book needs one, with growing waits."""
        merger, wait, asked = self.mergers[coin], 1.0, -(10**15)
        while True:
            await self.sleep(0.25)
            if not self.up[BOOK]:
                continue
            moment = self.now()
            if not merger.needs_picture:
                if moment - asked > 5_000:
                    wait = 1.0  # the last one joined
                soon = moment - asked < ADAPTIVE_MIN_SECONDS * 1000
                if soon or not self.near_edge(merger):
                    continue
            elif asked > 0:
                await self.sleep(wait)
                wait = min(wait * 2, MAX_WAIT)
            asked = self.now()
            try:
                self.give(coin, merger.picture(await self.requests.picture(coin)))
            except (
                RequestFailed,
                LookupError,
                TypeError,
                ValueError,
                InvalidOperation,
            ) as exc:
                self.note("picture_failed", coin=coin, reason=type(exc).__name__)

    async def run(self) -> None:
        async with asyncio.TaskGroup() as group:
            for stream in (TRADES, BOOK):
                group.create_task(self.keep(stream))
            for coin in self.mergers:
                group.create_task(self.pictures(coin))


async def _stop(task: asyncio.Task[Any]) -> None:
    task.cancel()
    with suppress(asyncio.CancelledError, Exception):
        await task
