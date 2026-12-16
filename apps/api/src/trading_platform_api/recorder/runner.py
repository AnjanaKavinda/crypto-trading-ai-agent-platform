"""The recorder's connections, snapshots and heartbeat (asyncio).

Each connection reconnects with backoff (1 s doubling to 60 s). A disconnect
is a ``DISCONNECTED`` gap; every book on that connection is reset and
re-synced from a new REST snapshot. A sequence break is a ``SEQUENCE_GAP`` (or
``SNAPSHOT_NOT_BRIDGED``) and triggers a re-sync. Every hour each book also
gets a fresh REST snapshot, so each hourly file can be rebuilt on its own.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from trading_platform_api.recorder.sequencer import DepthSequencer
from trading_platform_api.recorder.storage import RecorderStore

LOGGER = logging.getLogger(__name__)

SYMBOLS = ("BTCUSDT", "ETHUSDT")
HEARTBEAT_SECONDS = 10
SNAPSHOT_LIMIT = 1000
MAX_BACKOFF_SECONDS = 60
# #706: an extra recorded REST snapshot when the last trade price comes within
# EDGE_FRACTION of the half-range from an edge of the last snapshot's price
# range (or leaves it), at most once per ADAPTIVE_MIN_SECONDS per book. It only
# refreshes the range a summary can list; live sequencing is unchanged.
EDGE_FRACTION = Decimal("0.25")
ADAPTIVE_MIN_SECONDS = 60


@dataclass(frozen=True)
class Connection:
    name: str
    market: str  # "spot" | "usdm"
    url: str
    depth: bool  # carries the order-book diff stream


def _streams(symbols: tuple[str, ...], suffixes: tuple[str, ...]) -> str:
    return "/".join(f"{s.lower()}@{suffix}" for s in symbols for suffix in suffixes)


def connections(
    symbols: tuple[str, ...] = SYMBOLS, spot_symbols: tuple[str, ...] | None = None
) -> tuple[Connection, ...]:
    """Public stream URLs. USDⓈ-M serves trades, mark price and forced orders
    on ``/market`` and the order book on ``/public``. ``symbols`` are the
    perpetual symbols; Spot records ``spot_symbols`` (default: the same). An
    empty ``spot_symbols`` opens no Spot connection (USD-M only)."""
    spot = symbols if spot_symbols is None else spot_symbols
    if not symbols:
        raise ValueError("the recorder needs at least one USD-M symbol")
    spot_connection = (
        Connection(
            "spot",
            "spot",
            "wss://stream.binance.com:9443/stream?streams="
            + _streams(spot, ("aggTrade", "depth@100ms")),
            True,
        ),
    )
    return (
        *(spot_connection if spot else ()),
        Connection(
            "usdm-market",
            "usdm",
            "wss://fstream.binance.com/market/stream?streams="
            + _streams(symbols, ("aggTrade", "markPrice@1s", "forceOrder")),
            False,
        ),
        Connection(
            "usdm-public",
            "usdm",
            "wss://fstream.binance.com/public/stream?streams="
            + _streams(symbols, ("depth@100ms",)),
            True,
        ),
    )


SNAPSHOT_URLS = {
    "spot": "https://api.binance.com/api/v3/depth",
    "usdm": "https://fapi.binance.com/fapi/v1/depth",
}

# (market, symbol) -> REST depth snapshot JSON text
SnapshotFetcher = Callable[[str, str], Awaitable[str]]


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class Recorder:
    def __init__(
        self,
        store: RecorderStore,
        fetch_snapshot: SnapshotFetcher,
        *,
        symbols: tuple[str, ...] = SYMBOLS,
        spot_symbols: tuple[str, ...] | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.store = store
        self.fetch_snapshot = fetch_snapshot
        self.symbols = symbols
        self.market_symbols = {
            "spot": symbols if spot_symbols is None else spot_symbols,
            "usdm": symbols,
        }
        self.clock = clock
        self.connections = connections(symbols, spot_symbols)
        self.books = {
            (market, symbol): DepthSequencer(market)
            for market, chosen in self.market_symbols.items()
            for symbol in chosen
        }
        self.conn_status = {c.name: "CONNECTING" for c in self.connections}
        self.last_message: dict[str, str] = {}
        self.counts: dict[str, int] = {c.name: 0 for c in self.connections}
        self.gaps_total = 0
        self.recent_gaps: list[dict[str, Any]] = []
        self.started_at = _iso(clock())
        self._resyncing: set[tuple[str, str]] = set()
        self._tasks: set[asyncio.Task[None]] = set()
        self._snapshot_hour: str | None = None
        self._coverage: dict[tuple[str, str], tuple[Decimal, Decimal]] = {}
        self._adaptive_at: dict[tuple[str, str], float] = {}
        self.adaptive_snapshots = 0
        self._adaptive_inflight: set[tuple[str, str]] = set()

    # ---- message handling (pure enough to test without sockets) ----------

    def handle(self, conn: Connection, raw: str) -> None:
        recv = self.clock()
        recv_ms = int(recv.timestamp() * 1000)
        self.store.write(conn.market, conn.name, raw, recv_ms)
        self.counts[conn.name] += 1
        self.last_message[conn.name] = _iso(recv)
        try:
            data = json.loads(raw).get("data") or {}
        except (ValueError, AttributeError):
            self._gap(conn.market, None, "UNPARSEABLE_MESSAGE", conn.name)
            return
        if data.get("e") == "aggTrade":
            self._near_edge(conn.market, str(data.get("s", "")), data.get("p"), recv)
            return
        if data.get("e") != "depthUpdate":
            return
        symbol = str(data.get("s", ""))
        book = self.books.get((conn.market, symbol))
        if book is None:
            return
        try:
            reason = book.on_event(
                int(data["U"]),
                int(data["u"]),
                int(data["pu"]) if "pu" in data else None,
            )
        except (KeyError, TypeError, ValueError):
            reason = "MALFORMED_DEPTH_EVENT"
            book.reset()
        if reason is not None:
            self._gap(conn.market, symbol, reason, conn.name)
            self.resync(conn.market, symbol)

    def _gap(
        self, market: str, symbol: str | None, kind: str, conn: str | None = None
    ) -> None:
        entry = self.store.gap(market=market, symbol=symbol, kind=kind, conn=conn)
        self.gaps_total += 1
        self.recent_gaps = [entry, *self.recent_gaps][:20]
        LOGGER.warning("recorder_gap %s", entry)

    def disconnected(self, conn: Connection, reason: str) -> None:
        self.conn_status[conn.name] = "DISCONNECTED"
        self._gap(conn.market, None, f"DISCONNECTED {reason}"[:200], conn.name)
        if conn.depth:
            for symbol in self.market_symbols[conn.market]:
                self.books[(conn.market, symbol)].reset()

    def connected(self, conn: Connection) -> None:
        self.conn_status[conn.name] = "CONNECTED"
        if conn.depth:
            for symbol in self.market_symbols[conn.market]:
                self.resync(conn.market, symbol)

    # ---- snapshots --------------------------------------------------------

    def _near_edge(self, market: str, symbol: str, price: Any, recv: datetime) -> None:
        """#706: request one extra recorded snapshot when the price nears the
        edge of the last snapshot's range (never more often than the minimum
        interval per book; nothing is applied to the live sequence check)."""
        key = (market, symbol)
        coverage = self._coverage.get(key)
        if coverage is None or key in self._resyncing or key in self._adaptive_inflight:
            return  # one adaptive request (with its retries) per book at a time
        try:
            last = Decimal(str(price))
        except (InvalidOperation, ValueError):
            return
        low, high = coverage
        half = (high - low) / 2
        if half <= 0 or abs(last - (low + half)) < half * (1 - EDGE_FRACTION):
            return
        moment = recv.timestamp()
        if moment - self._adaptive_at.get(key, float("-inf")) < ADAPTIVE_MIN_SECONDS:
            return
        self._adaptive_at[key] = moment
        self.adaptive_snapshots += 1
        self._adaptive_inflight.add(key)
        task = asyncio.get_running_loop().create_task(
            self._snapshot(market, symbol, apply=False)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(lambda _: self._adaptive_inflight.discard(key))

    def _remember_coverage(self, market: str, symbol: str, body: Any) -> None:
        try:
            low = Decimal(str(body["bids"][-1][0]))
            high = Decimal(str(body["asks"][-1][0]))
        except (KeyError, IndexError, TypeError, InvalidOperation):
            return
        self._coverage[(market, symbol)] = (low, high)

    def resync(self, market: str, symbol: str) -> None:
        if (market, symbol) in self._resyncing:
            return
        self._resyncing.add((market, symbol))
        task = asyncio.get_running_loop().create_task(self._snapshot(market, symbol))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _snapshot(self, market: str, symbol: str, *, apply: bool = True) -> None:
        delay = 1.0
        again = False
        try:
            while True:
                try:
                    text = await self.fetch_snapshot(market, symbol)
                    body = json.loads(text)
                    last_id = int(body["lastUpdateId"])
                    break
                except Exception as exc:  # noqa: BLE001 - recorded as a gap
                    self._gap(market, symbol, f"SNAPSHOT_FAILED {type(exc).__name__}")
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, MAX_BACKOFF_SECONDS)
            recv_ms = int(self.clock().timestamp() * 1000)
            wrapper = (
                f'{{"stream":{json.dumps(symbol.lower() + "@depthSnapshot")},'
                f'"data":{text}}}'
            )
            self.store.write(market, "rest-snapshot", wrapper, recv_ms)
            self._remember_coverage(market, symbol, body)
            if apply:
                reason = self.books[(market, symbol)].apply_snapshot(last_id)
                if reason is not None:
                    self._gap(market, symbol, reason)
                    again = True
        finally:
            if apply:
                self._resyncing.discard((market, symbol))
        if again:
            self.resync(market, symbol)

    # ---- heartbeat --------------------------------------------------------

    def health_body(self) -> dict[str, Any]:
        return {
            "updated_at": _iso(self.clock()),
            "started_at": self.started_at,
            "connections": dict(self.conn_status),
            "last_message_at": dict(self.last_message),
            "messages_since_start": dict(self.counts),
            "books": {f"{m}:{s}": book.status for (m, s), book in self.books.items()},
            "gaps_total": self.gaps_total,
            "adaptive_snapshots_since_start": self.adaptive_snapshots,
            "recent_gaps": self.recent_gaps,
            "note": "Public market data only; not evidence until validated.",
            **self._storage_health(),
        }

    def _storage_health(self) -> dict[str, Any]:
        """Free disk and the last maintenance result (#699). Never raises: a
        health extra must not stop the recorder."""
        from trading_platform_api.recorder.retention import disk_status, storage_status

        extra: dict[str, Any] = {}
        try:
            extra["disk"] = disk_status(self.store.root)
        except OSError as exc:
            extra["disk"] = {"warning": f"DISK_CHECK_FAILED {type(exc).__name__}"}
        extra["storage"] = storage_status(self.store.root)
        return extra

    async def heartbeat(self) -> None:
        while True:
            hour = self.clock().astimezone(UTC).strftime("%Y%m%dT%H")
            self.store.rotate()
            if hour != self._snapshot_hour:
                # One recorded snapshot per book per hour (re-sync points);
                # the live sequence check continues unchanged.
                self._snapshot_hour = hour
                for market, symbol in self.books:
                    task = asyncio.get_running_loop().create_task(
                        self._snapshot(market, symbol, apply=False)
                    )
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
            self.store.health(self.health_body())
            await asyncio.sleep(HEARTBEAT_SECONDS)

    # ---- sockets ------------------------------------------------------------

    async def run_connection(self, conn: Connection) -> None:
        from websockets.asyncio.client import connect

        delay = 1.0
        while True:
            try:
                async with connect(
                    conn.url, ping_interval=20, max_size=2**23, open_timeout=20
                ) as socket:
                    self.connected(conn)
                    delay = 1.0
                    async for message in socket:
                        text = (
                            message
                            if isinstance(message, str)
                            else message.decode("utf-8")
                        )
                        self.handle(conn, text)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - recorded as a gap
                self.disconnected(conn, type(exc).__name__)
            else:
                self.disconnected(conn, "closed by server")
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_BACKOFF_SECONDS)

    # ---- restarts (claude-note:recorder-rebuild-dc7dbdb) -------------------

    def record_started(self) -> None:
        """One ``STARTED`` gap per recorded market: the hole since the previous
        run's last closed record (a crash included) is never silently recorded.
        A market with no symbols (Spot set to ``none``) gets no gap lines."""
        for market in self._recorded_markets():
            entry = self.store.gap(
                market=market,
                symbol=None,
                conn=None,
                kind="STARTED",
                since=self.store.last_record_iso(market),
            )
            self.recent_gaps = [entry, *self.recent_gaps][:20]
            self.gaps_total += 1

    def _recorded_markets(self) -> tuple[str, ...]:
        return tuple(m for m in ("spot", "usdm") if self.market_symbols[m])

    def record_stopped(self) -> None:
        for market in self._recorded_markets():
            self.store.gap(market=market, symbol=None, conn=None, kind="STOPPED")

    async def run(self) -> None:
        self.record_started()
        try:
            await asyncio.gather(
                self.heartbeat(), *(self.run_connection(c) for c in self.connections)
            )
        finally:
            self.record_stopped()
            self.store.close_all()


def httpx_snapshot_fetcher() -> SnapshotFetcher:
    import httpx

    client = httpx.AsyncClient(timeout=20.0)

    async def fetch(market: str, symbol: str) -> str:
        response = await client.get(
            SNAPSHOT_URLS[market], params={"symbol": symbol, "limit": SNAPSHOT_LIMIT}
        )
        response.raise_for_status()
        return response.text

    return fetch
