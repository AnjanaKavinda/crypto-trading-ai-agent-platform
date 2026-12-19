"""Keeps the desk's 15m and 1h Spot research data current (E2, #516).

``owner-answer:e2-spot-refresh`` and ``owner-answer:e2-spot-storage``. Shortly
after each 15m and 1h close the candle-close scheduler asks this module to
refresh the five approved Spot pairs. It only makes stored data current: no
engine runs, no signal is created and no notification is sent.

- **Same validation.** Every refresh goes through ``SpotResearchService.refresh``
  (the path the desk, the daily check and the 4h/1d refresh use): the whole
  501-candle window is assessed and only a VALID snapshot is stored.
- **Only new candles.** A stored snapshot is append-only, and storing all 501
  candles again every 15 minutes would add about 1 GB a day. ``NewCandles`` asks
  Binance only for the last stored candle and the ones after it, and joins them
  to the stored candles, which are read back through the store's complete
  verification. If the last stored candle differs from what Binance now says, or
  the stored window cannot be continued, the whole window is fetched instead.
- **Fail closed.** A failed download or check stores nothing: the last valid
  snapshot stays, with its own times, and the status says it is stale and why.
- **Polite, and never in the way.** One pair at a time, only while its latest
  closed candle is missing; failures back off from 1 to 15 minutes; a
  rate-limit answer stops everything for at least 10 minutes. Nothing starts
  within two minutes of the scheduler's next 4h/1d close.

Public candle data only: no key, no account, no order path.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from trading_platform_api.lineage.policy import PERSONAL_SPOT_INSTRUMENTS
from trading_platform_api.market_data.providers import (
    MarketDataProvider,
    MarketDataRequest,
    ProviderBatch,
    ProviderDescriptor,
)
from trading_platform_api.spot_research import RefreshRequest, SpotResearchError
from trading_platform_api.spot_research_store import (
    MAX_READ_CANDLES,
    SpotResearchStoreError,
)
from trading_platform_api.timeframes import SPOT_TIMEFRAME_SECONDS

LOGGER = logging.getLogger(__name__)

ENABLE_ENV = "TRADING_PLATFORM_SPOT_DATA_REFRESH"
TIMEFRAMES = ("15m", "1h")
CLOSE_DELAY = timedelta(seconds=30)
# Data this much later than its close plus the delay is called stale.
STALE_AFTER = timedelta(minutes=5)
# One refresh is bounded well below this (provider, storage and analysis
# deadlines), so a 4h/1d close is never late because of it.
ENGINE_GUARD = timedelta(minutes=2)
PAUSE_SECONDS = 1.5  # the refresh path refuses starts under one second apart
BUSY_RETRY = timedelta(seconds=30)
FIRST_RETRY = timedelta(minutes=1)
LONGEST_RETRY = timedelta(minutes=15)
RATE_LIMIT_PAUSE = timedelta(minutes=10)
ALREADY_CURRENT = "SPOT_DATA_ALREADY_CURRENT"
_BUSY = {"REFRESH_ALREADY_RUNNING", "REFRESH_RATE_LIMITED"}
# The joined window was refused: the next attempt fetches the whole window.
_REFUSED = ("DATA_QUALITY_", "OHLCV_", "PROVIDER_BATCH_REJECTED")


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def latest_close(timeframe: str, at: datetime) -> datetime:
    seconds = SPOT_TIMEFRAME_SECONDS[timeframe]
    return datetime.fromtimestamp(int(at.timestamp()) // seconds * seconds, UTC)


def refresh_window(timeframe: str, close: datetime) -> RefreshRequest:
    """The 501 closed candles that end at ``close``, as the 4h/1d refresh."""
    step = timedelta(seconds=SPOT_TIMEFRAME_SECONDS[timeframe])
    return RefreshRequest(
        timeframe=timeframe,  # type: ignore[arg-type]
        coverage_start=close - step * MAX_READ_CANDLES,
        coverage_end=close,
        limit=MAX_READ_CANDLES,
    )


class NewCandles:
    """A provider that completes the stored window with the new candles only."""

    def __init__(
        self,
        inner: MarketDataProvider,
        repository: Any,
        timeframe: str,
        stored_close: Callable[[datetime], None],
    ) -> None:
        self.inner, self.repository = inner, repository
        self.timeframe, self.stored_close = timeframe, stored_close

    @property
    def descriptor(self) -> ProviderDescriptor:
        return self.inner.descriptor

    async def fetch(self, request: MarketDataRequest) -> ProviderBatch:
        start, end = request.range_start, request.range_end
        assert start is not None and end is not None
        step = timedelta(seconds=SPOT_TIMEFRAME_SECONDS[self.timeframe])
        try:
            stored = await self.repository.read_latest(
                instrument_id=request.instrument_id,
                timeframe=self.timeframe,
                as_of=None,
                maximum_candles=MAX_READ_CANDLES,
            )
        except SpotResearchStoreError:  # none yet, or it does not verify
            return await self.inner.fetch(request)
        held = stored.observations
        last = held[-1].event_time
        self.stored_close(last + step)
        if last + step >= end:
            raise SpotResearchError(
                status=409,
                code=ALREADY_CURRENT,
                title="Nothing to refresh",
                detail="The stored snapshot already ends at this close.",
            )
        # The last stored candle is asked for again, to compare it.
        if held[0].event_time > start or last < start:
            return await self.inner.fetch(request)
        fresh = await self.inner.fetch(replace(request, range_start=last))
        sources = {item.source_record_id: item for item in stored.sources}
        kept = tuple(item for item in held if item.event_time >= start)
        kept_sources = tuple(sources[item.source_record_id] for item in kept)
        if (
            fresh.status.value != "COMPLETE"
            or fresh.warnings
            or len(fresh.snapshots) != 1
            or len(fresh.market_data) != len(fresh.source_records)
            or fresh.market_data[0].event_time != last
            or fresh.market_data[0].metrics != held[-1].metrics
            or any(
                (item.provider_id, item.provider_version)
                != (fresh.provider_id, fresh.provider_version)
                for item in kept_sources
            )
        ):
            return await self.inner.fetch(request)
        observations = kept + fresh.market_data[1:]
        new_source = fresh.market_data[0].source_record_id
        records = kept_sources + tuple(
            item for item in fresh.source_records if item.source_record_id != new_source
        )
        snapshot = replace(
            fresh.snapshots[0],
            market_data_ids=tuple(item.market_data_id for item in observations),
            source_record_ids=tuple(item.source_record_id for item in records),
        )
        return replace(
            fresh,
            market_data=observations,
            source_records=records,
            snapshots=(snapshot,),
        )


@dataclass
class Pair:
    """What is known about one pair and timeframe since the API started."""

    close: datetime | None = None  # close of the last stored candle
    refreshed_at: datetime | None = None
    problem: str | None = None
    failures: int = 0
    retry_at: datetime | None = None


async def _connected() -> bool:
    return False


class SpotDataRefresher:
    def __init__(
        self,
        spot: Any,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.spot, self.clock, self.sleep = spot, clock, sleep
        self.pairs = {
            (timeframe, instrument): Pair()
            for timeframe in TIMEFRAMES
            for instrument in sorted(PERSONAL_SPOT_INSTRUMENTS)
        }
        self.stopped_until: datetime | None = None

    async def step(self, engine_due: datetime) -> None:
        """Refresh every pair whose latest closed candle is missing.

        ``engine_due`` is when the scheduler's next 4h/1d run starts. Judged by
        the candles themselves, so a restart or a sleep catches up.
        """
        for (timeframe, instrument), pair in self.pairs.items():
            now = self.clock()
            if engine_due - now < ENGINE_GUARD:
                return
            if self.stopped_until is not None and now < self.stopped_until:
                return
            close = latest_close(timeframe, now - CLOSE_DELAY)
            if pair.close is not None and pair.close >= close:
                continue
            if pair.retry_at is not None and now < pair.retry_at:
                continue
            await self._refresh(timeframe, instrument, pair, close)
            await self.sleep(PAUSE_SECONDS)

    async def _refresh(
        self, timeframe: str, instrument: str, pair: Pair, close: datetime
    ) -> None:
        def stored_close(at: datetime) -> None:
            pair.close = at

        whole = pair.problem is not None and pair.problem.startswith(_REFUSED)

        def provider(settings: Any) -> MarketDataProvider:
            inner: MarketDataProvider = self.spot.provider_factory(settings)
            if whole:
                return inner
            return NewCandles(inner, self.spot.repository, timeframe, stored_close)

        try:
            served = await self.spot.refresh(
                instrument_id=instrument,
                body=refresh_window(timeframe, close),
                correlation_id=str(uuid4()),
                is_disconnected=_connected,
                provider_factory=provider,
            )
            if served["persisted"] is not True:
                status = served["data_quality"]["report_status"]
                raise SpotResearchError(
                    status=422,
                    code=f"DATA_QUALITY_{status}",
                    title="Not stored",
                    detail="The refreshed window did not validate.",
                )
        except SpotResearchError as exc:
            if exc.code != ALREADY_CURRENT:
                self._failed(timeframe, instrument, pair, exc.code)
                return
        except Exception as exc:  # noqa: BLE001 - recorded, never hidden
            self._failed(timeframe, instrument, pair, type(exc).__name__)
            return
        pair.close, pair.refreshed_at = close, self.clock()
        pair.problem, pair.failures, pair.retry_at = None, 0, None

    def _failed(self, timeframe: str, instrument: str, pair: Pair, code: str) -> None:
        now = self.clock()
        pair.problem = code
        if code in _BUSY:  # another refresh is running here; not a failure
            pair.retry_at = now + BUSY_RETRY
            return
        pair.failures += 1
        wait = min(FIRST_RETRY * 2 ** min(pair.failures - 1, 10), LONGEST_RETRY)
        pair.retry_at = now + wait
        if code == "PROVIDER_RATE_LIMITED":
            self.stopped_until = now + RATE_LIMIT_PAUSE
        LOGGER.warning("spot_data_refresh_failed %s %s %s", instrument, timeframe, code)

    def status(self) -> dict[str, Any]:
        """Per pair: the data's own time, and why it is stale when it is."""
        now = self.clock()
        items = []
        for (timeframe, instrument), pair in self.pairs.items():
            expected = latest_close(timeframe, now - CLOSE_DELAY - STALE_AFTER)
            stale = pair.close is None or pair.close < expected
            reason = None
            if stale:
                reason = (
                    "NOT_REFRESHED_SINCE_API_START"
                    if pair.close is None
                    else f"OUT_OF_DATE: the {timeframe} candles end at"
                    f" {_iso(pair.close)}."
                )
                if pair.problem is not None:
                    reason += f" Last refresh failed: {pair.problem}."
            items.append(
                {
                    "instrument_id": instrument,
                    "timeframe": timeframe,
                    "as_of": None if pair.close is None else _iso(pair.close),
                    "stale": stale,
                    "stale_reason": reason,
                    "refreshed_at": None
                    if pair.refreshed_at is None
                    else _iso(pair.refreshed_at),
                    "failures": pair.failures,
                    "retry_at": None if pair.retry_at is None else _iso(pair.retry_at),
                }
            )
        stopped = self.stopped_until
        return {
            "timeframes": list(TIMEFRAMES),
            "close_delay_seconds": int(CLOSE_DELAY.total_seconds()),
            "signals": "NONE (data only; the signal engine does not run for these)",
            "paused_until": _iso(stopped)
            if stopped is not None and now < stopped
            else None,
            "items": items,
        }
