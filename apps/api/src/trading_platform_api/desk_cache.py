"""Fast repeat reads for the desk: Signals, Evidence, Research results (E3, #516).

``owner-answer:e2-spot-refresh``. The answers are computed exactly as before;
only the slow, unchanging part is kept in memory: reading an append-only record
back from storage and verifying it.

- **Records** (signals, study verdicts): on every read PostgreSQL hashes the
  stored documents again. A record is reused only while that hash and both
  stored digests equal those it was verified with; otherwise it is read and
  verified again, which fails closed as before.
- **Spot snapshots** (the candles behind the forward records): every read asks
  the database which snapshot is the current one. A snapshot's candles are
  reused by its id (the tables refuse updates and deletes); whether it is fresh
  is judged again at each read.

Nothing is invalidated by a timer or an event that could be missed: a new
signal, verdict or snapshot is a new id, so the next read includes it.
``DeskWarmer`` reads new ones in the background, so the desk does not wait.

Reads only. The signal engine, the daily check and the decision journal keep
their own uncached reads.
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trading_platform_api.lineage.tables import records
from trading_platform_api.spot_research import past_freshness

LOGGER = logging.getLogger(__name__)

MAX_RECORDS = 6000  # the signals list scans 5000
MAX_SNAPSHOTS = 400  # about 60 hold today's forward histories
WARM_SECONDS = 10.0


class VerifiedRecords[T]:
    """Verified records of one contract version, by id."""

    def __init__(self, contract_id: str, version: str) -> None:
        self.contract_id, self.version = contract_id, version
        self.held: OrderedDict[str, tuple[tuple[str, str, str], T]] = OrderedDict()

    async def read(
        self,
        session: AsyncSession,
        ids: Sequence[str],
        load: Callable[[str], Awaitable[T]],
    ) -> list[T]:
        """The records of ``ids`` in order; ``load`` reads and verifies one."""
        stored: dict[str, tuple[str, str, str]] = {}
        for start in range(0, len(ids), 1000):
            for row in await session.execute(
                select(
                    records.c.record_id,
                    records.c.document_sha256,
                    records.c.evidence_sha256,
                    func.encode(
                        func.sha256(func.convert_to(records.c.document, "UTF8")), "hex"
                    ),
                ).where(
                    records.c.contract_id == self.contract_id,
                    records.c.version == self.version,
                    records.c.record_id.in_(ids[start : start + 1000]),
                )
            ):
                stored[row[0]] = (row[1], row[2], row[3])
        result = []
        for record_id in ids:
            digests = stored.get(record_id)
            known = self.held.get(record_id)
            if known is not None and digests is not None and known[0] == digests:
                self.held.move_to_end(record_id)
                result.append(known[1])
                continue
            record = await load(record_id)
            # ``load`` proved that the document hashes to document_sha256.
            if digests is not None and digests[0] == digests[2]:
                self.held[record_id] = (digests, record)
            result.append(record)
        while len(self.held) > max(MAX_RECORDS, len(ids)):
            self.held.popitem(last=False)
        return result


@dataclass(frozen=True)
class _Window:
    """The parts of a verified snapshot read that the forward records use."""

    symbol: str
    candles: list[dict[str, Any]]
    last_close: datetime
    freshness_seconds: int


class CachedSpotReads:
    """``SpotResearchService`` reads for ``forward_api.stitched_history``."""

    def __init__(self, spot: Any) -> None:
        self.spot = spot
        self.held: OrderedDict[str, _Window] = OrderedDict()
        self.locks: dict[str, asyncio.Lock] = {}

    @property
    def repository(self) -> Any:
        return getattr(self.spot, "repository", None)

    async def read(
        self,
        *,
        instrument_id: str,
        timeframe: str,
        as_of: datetime | None,
        limit: int,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        async def direct() -> dict[str, Any]:
            served: dict[str, Any] = await self.spot.read(
                instrument_id=instrument_id,
                timeframe=timeframe,
                as_of=as_of,
                limit=limit,
                correlation_id=correlation_id,
            )
            return served

        find = getattr(self.repository, "selected_snapshot_id", None)
        if find is None:
            return await direct()
        snapshot_id = await find(
            instrument_id=instrument_id, timeframe=timeframe, as_of=as_of
        )
        if snapshot_id is None:
            return await direct()  # answers "not found" as before
        lock = self.locks.setdefault(snapshot_id, asyncio.Lock())
        try:
            async with lock:  # two readers never verify the same one twice
                window = self.held.get(snapshot_id)
                if window is None:
                    served = await direct()
                    self._hold(served)
                    return served
                self.held.move_to_end(snapshot_id)
        finally:
            if not lock.locked():
                self.locks.pop(snapshot_id, None)
        cutoff = self.spot.clock() if as_of is None else as_of
        stale = past_freshness(cutoff, window.last_close, window.freshness_seconds)
        return {
            "symbol": window.symbol,
            "candles": window.candles[-limit:],
            "data_quality": {"status": "STALE" if stale else "VALID"},
        }

    def _hold(self, served: dict[str, Any]) -> None:
        quality = served["data_quality"]
        count = served["served_window"]["stored_candle_count"]
        if quality["report_status"] != "VALID" or len(served["candles"]) != count:
            return
        last = served["candles"][-1]["close_time"].replace("Z", "+00:00")
        self.held[served["snapshot_id"]] = _Window(
            served["symbol"],
            [
                {"open_time": item["open_time"], "metrics": item["metrics"]}
                for item in served["candles"]
            ],
            datetime.fromisoformat(last),
            int(quality["policy"]["freshness_seconds"]),
        )
        while len(self.held) > MAX_SNAPSHOTS:
            self.held.popitem(last=False)


def cached_spot(state: Any) -> Any:
    """The cached reads of the app's Spot service (None when there is none)."""
    spot = state.spot_research_service
    if spot is None:
        return None
    cached = getattr(state, "desk_spot_reads", None)
    if cached is None or cached.spot is not spot:
        cached = state.desk_spot_reads = CachedSpotReads(spot)
    return cached


def attach_desk_warmer(app: Any) -> None:
    """Sets ``app.state.desk_warmer`` in local research mode with storage."""
    from trading_platform_api.forward_api import (
        C2_STRATEGY_ID,
        c2_records,
        strategy_record,
        verdict_lists,
    )
    from trading_platform_api.research.engine_registry import ENGINE_REGISTRY
    from trading_platform_api.research.forward import FORWARD_STRATEGIES
    from trading_platform_api.signals_api import SCAN_LIMIT

    state = app.state
    state.desk_warmer = None
    settings, signals = state.settings, state.signal_store
    forward, spot = state.forward_service, cached_spot(state)
    if (
        settings.mode.value != "research"
        or settings.environment.value != "dev"
        or signals is None
        or forward is None
        or spot is None
        or spot.repository is None
    ):
        return
    pairs = sorted(
        {
            (instrument, entry.timeframe)
            for entry in ENGINE_REGISTRY
            if entry.market == "spot"
            and entry.strategy.strategy_id in {*FORWARD_STRATEGIES, C2_STRATEGY_ID}
            for instrument in entry.instruments
        }
    )

    async def sources() -> object:
        async with signals.sessions() as session:
            counts = await session.execute(
                select(records.c.contract_id, func.count())
                .where(records.c.contract_id.in_(("C-109", "C-110")))
                .group_by(records.c.contract_id)
                .order_by(records.c.contract_id)
            )
            stored = [tuple(row) for row in counts]
        return stored, [
            await spot.repository.selected_snapshot_id(
                instrument_id=instrument, timeframe=timeframe, as_of=None
            )
            for instrument, timeframe in pairs
        ]

    def record_of(strategy: Any) -> Callable[[], Awaitable[object]]:
        return lambda: strategy_record(strategy, spot, forward, correlation_id=None)

    state.desk_warmer = DeskWarmer(
        sources,
        [
            lambda: signals.recent(SCAN_LIMIT),
            lambda: verdict_lists(forward),
            *(record_of(strategy) for strategy in FORWARD_STRATEGIES.values()),
            lambda: c2_records(spot, now=spot.spot.clock(), correlation_id=None),
        ],
    )


class DeskWarmer:
    """Reads new signals, verdicts and snapshots before the desk asks."""

    def __init__(
        self,
        sources: Callable[[], Awaitable[object]],
        reads: Sequence[Callable[[], Awaitable[object]]],
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.sources, self.reads, self.sleep = sources, reads, sleep
        self.seen: object = None

    async def run_once(self) -> bool:
        """Read everything again if a source changed; True when it did."""
        now = await self.sources()
        if now == self.seen:
            return False
        for read in self.reads:
            try:
                await read()
            except Exception as exc:  # noqa: BLE001 - the desk's own read reports it
                LOGGER.info("desk_warm_read_unavailable %s", type(exc).__name__)
        self.seen = now
        return True

    async def run_forever(self) -> None:
        while True:
            try:
                await self.run_once()
            except Exception:  # noqa: BLE001 - logged; the API keeps running
                LOGGER.exception("desk_warm_failed")
            await self.sleep(WARM_SECONDS)
