"""Candle-close scheduler for the signal engine (SE2b, #587).

``claude-correction:se2-review-followups`` on #516: the engine ran only from
the daily check, so strategies on shorter timeframes were DATA_STALE most of
the day. This local scheduler runs inside the API service and, at each close
of every timeframe the registered strategies use (plus a fixed delay for the
exchange to publish the candle):

1. refreshes the snapshot of each instrument the registry entries of that
   timeframe use (the approved Spot pairs, plus PAXGUSDT at 1d since SE-G1)
   through the existing validated refresh path (``SpotResearchService.refresh``), with
   retries and backoff;
2. runs the signal engine (SE2) for exactly the (timeframe, pair) targets that
   refreshed; a pair whose refresh still failed is recorded as a gap and is not
   evaluated.

A close that the scheduler wakes up for later than ``LATE_TOLERANCE`` (for
example after the computer slept) is recorded as a ``MISSED_CLOSE`` gap and is
never run late or back-filled as if it had run on time. Closes before the
scheduler started are not gaps. After such a wake the scheduler refreshes the
latest closed candle of each engine timeframe once (``CATCH_UP_REFRESH`` in the
run log) so stored data is current again; that refresh creates no signal.

SCH1 (``claude-correction:sch1-scheduler-sleep``): the event loop's monotonic
clock does not advance while the host sleeps, so one long sleep until the next
close could wait for days. The scheduler sleeps in chunks of at most
``SLEEP_CHUNK_SECONDS`` and re-checks the wall clock each time; the status
reports ``STALLED`` when the next due close is overdue by more than the late
tolerance. The engine's append-only store is idempotent
per candle, so a scheduler run and the daily check never duplicate a record.

The run log and gap report are kept in memory (bounded, newest first) and are
served by ``GET /api/research/signal-engine/schedule``; they reset when the API
restarts. The scheduler starts only when ``TRADING_PLATFORM_SIGNAL_SCHEDULER``
is ``enabled`` in local research mode. Research evidence only: SIMULATED
signals, public candle data, no order path, no exchange keys, no authority.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable, Collection
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from trading_platform_api.research.candles import TIMEFRAME_SECONDS
from trading_platform_api.research.engine_registry import ENGINE_REGISTRY
from trading_platform_api.signal_engine_api import LABEL, run_signal_engine
from trading_platform_api.spot_research import RefreshRequest, SpotResearchError
from trading_platform_api.spot_research_store import MAX_READ_CANDLES

LOGGER = logging.getLogger(__name__)

ENABLE_ENV = "TRADING_PLATFORM_SIGNAL_SCHEDULER"
CLOSE_DELAY = timedelta(seconds=30)
LATE_TOLERANCE = timedelta(minutes=15)
# Longest single sleep; the wall clock is re-checked after each one (SCH1).
SLEEP_CHUNK_SECONDS = 30.0
# Waits before the 2nd and 3rd refresh attempt of one pair.
RETRY_DELAYS_SECONDS = (30.0, 120.0)
# The refresh path refuses refreshes started less than one second apart.
REFRESH_PAUSE_SECONDS = 1.5
# Below 1d one refresh is bounded to 90 days as well as to the candle limit.
MAX_REFRESH_SPAN = timedelta(days=90)
RUN_LOG_SIZE = 50
GAP_LOG_SIZE = 200
# Refresh failures worth retrying: busy/rate limited and server-side failures.
_RETRYABLE_STATUS = {409, 429}

Engine = Callable[..., Awaitable[dict[str, Any]]]


def engine_timeframes() -> tuple[str, ...]:
    """Timeframes of the engine registry entries (SE2c), shortest first."""
    return tuple(
        sorted(
            {entry.timeframe for entry in ENGINE_REGISTRY},
            key=TIMEFRAME_SECONDS.__getitem__,
        )
    )


def engine_instruments() -> dict[str, tuple[str, ...]]:
    """Per timeframe, every Spot instrument a registry entry of it evaluates.

    Only Spot snapshots are refreshed here; the R1 XAUUSDT perpetual entry is
    evaluated from the daily check's validated files (#633).
    """
    result: dict[str, set[str]] = {}
    for entry in ENGINE_REGISTRY:
        if entry.market == "spot":
            result.setdefault(entry.timeframe, set()).update(entry.instruments)
    return {timeframe: tuple(sorted(items)) for timeframe, items in result.items()}


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def closes_between(timeframe: str, after: datetime, until: datetime) -> list[datetime]:
    """Candle closes of ``timeframe`` in the interval ``(after, until]``."""
    seconds = TIMEFRAME_SECONDS[timeframe]
    first = int(after.astimezone(UTC).timestamp()) // seconds * seconds + seconds
    last = int(until.astimezone(UTC).timestamp())
    return [
        datetime.fromtimestamp(moment, UTC)
        for moment in range(first, last + 1, seconds)
    ]


def next_close(timeframes: Collection[str], after: datetime) -> datetime:
    """The first close of any of ``timeframes`` strictly after ``after``."""
    stamp = int(after.astimezone(UTC).timestamp())
    return datetime.fromtimestamp(
        min(
            stamp // TIMEFRAME_SECONDS[tf] * TIMEFRAME_SECONDS[tf]
            + TIMEFRAME_SECONDS[tf]
            for tf in timeframes
        ),
        UTC,
    )


def latest_close(timeframe: str, at: datetime) -> datetime:
    """The latest close of ``timeframe`` at or before ``at``."""
    seconds = TIMEFRAME_SECONDS[timeframe]
    return datetime.fromtimestamp(
        int(at.astimezone(UTC).timestamp()) // seconds * seconds, UTC
    )


def refresh_request(timeframe: str, close: datetime) -> RefreshRequest:
    """The bounded refresh window that ends at ``close`` (as the daily check)."""
    step = timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
    limit = MAX_READ_CANDLES
    if timeframe != "1d":
        limit = min(limit, int(MAX_REFRESH_SPAN / step))
    return RefreshRequest(
        timeframe=timeframe,  # type: ignore[arg-type]
        coverage_start=close - step * limit,
        coverage_end=close,
        limit=limit,
    )


async def _never_disconnected() -> bool:
    return False


class CandleCloseScheduler:
    def __init__(
        self,
        spot: Any,
        forward: Any,
        store: Any,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        engine: Engine = run_signal_engine,
        timeframes: tuple[str, ...] | None = None,
    ) -> None:
        self.spot = spot
        self.forward = forward
        self.store = store
        self.clock = clock
        self.sleep = sleep
        self.engine = engine
        self.timeframes = timeframes or engine_timeframes()
        self.instruments = engine_instruments()
        self.started_at: datetime | None = None
        self.next_due_close: datetime | None = None
        self.last_wake_check_at: datetime | None = None
        self.in_tick = False
        self.runs: deque[dict[str, Any]] = deque(maxlen=RUN_LOG_SIZE)
        self.gaps: deque[dict[str, Any]] = deque(maxlen=GAP_LOG_SIZE)
        # #690: optional one-way notifier, told after each tick; it works in
        # the background and can never fail or delay a run.
        self.notifier: Any = None
        # E2 (#516): 15m/1h Spot data, refreshed between the closes above;
        # data only, with its own log, never an engine run or a notification.
        self.data_refresh: Any = None

    def _gap(
        self,
        close: datetime,
        timeframe: str,
        reason: str,
        *,
        instrument_id: str | None = None,
        detail: str | None = None,
    ) -> None:
        gap = {
            "candle_close_time": _iso(close),
            "timeframe": timeframe,
            "instrument_id": instrument_id,
            "reason": reason,
            "detail": detail,
            "recorded_at": _iso(self.clock()),
        }
        self.gaps.appendleft(gap)
        LOGGER.warning("signal_scheduler_gap", extra={"gap": gap})

    async def _refresh(
        self, instrument_id: str, timeframe: str, close: datetime
    ) -> tuple[bool, int, str | None]:
        """(refreshed, attempts, last failure code) for one pair."""
        body = refresh_request(timeframe, close)
        code: str | None = None
        attempts = 0
        for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
            if attempt:
                await self.sleep(RETRY_DELAYS_SECONDS[attempt - 1])
            attempts += 1
            try:
                await self.spot.refresh(
                    instrument_id=instrument_id,
                    body=body,
                    correlation_id=str(uuid4()),
                    is_disconnected=_never_disconnected,
                )
            except SpotResearchError as exc:
                code = exc.code
                if exc.status < 500 and exc.status not in _RETRYABLE_STATUS:
                    break
            except Exception as exc:  # noqa: BLE001 - recorded, never hidden
                code = type(exc).__name__
            else:
                return True, attempts, None
            finally:
                await self.sleep(REFRESH_PAUSE_SECONDS)
        return False, attempts, code

    async def _refresh_all(
        self, closes: dict[str, datetime]
    ) -> tuple[set[tuple[str, str]], list[dict[str, Any]]]:
        """Refresh every pair for each timeframe up to its close."""
        targets: set[tuple[str, str]] = set()
        failed: list[dict[str, Any]] = []
        for timeframe in sorted(closes, key=TIMEFRAME_SECONDS.__getitem__):
            close = closes[timeframe]
            for instrument in self.instruments.get(timeframe, ()):
                ok, attempts, code = await self._refresh(instrument, timeframe, close)
                if ok:
                    targets.add((timeframe, instrument))
                    continue
                failed.append(
                    {
                        "timeframe": timeframe,
                        "instrument_id": instrument,
                        "attempts": attempts,
                        "code": code,
                    }
                )
                self._gap(
                    close,
                    timeframe,
                    "REFRESH_FAILED",
                    instrument_id=instrument,
                    detail=f"{code} after {attempts} attempt(s)",
                )
        return targets, failed

    async def catch_up_refresh(self, closes: dict[str, datetime]) -> None:
        """After a late wake, refresh the latest closed candles once (SCH1).

        Data only: the engine is not run, so no late signal is created.
        """
        started = self.clock()
        targets, failed = await self._refresh_all(closes)
        if not targets:
            status = "FAILED"
        elif failed:
            status = "PARTIAL"
        else:
            status = "OK"
        self.runs.appendleft(
            {
                "kind": "CATCH_UP_REFRESH",
                "candle_close_times": {
                    tf: _iso(close)
                    for tf, close in sorted(
                        closes.items(), key=lambda item: TIMEFRAME_SECONDS[item[0]]
                    )
                },
                "timeframes": sorted(closes, key=TIMEFRAME_SECONDS.__getitem__),
                "started_at": _iso(started),
                "refreshed": len(targets),
                "refresh_failed": failed,
                "engine": None,
                "status": status,
                "finished_at": _iso(self.clock()),
            }
        )

    async def run_close(self, close: datetime, timeframes: Collection[str]) -> None:
        """Refresh, then evaluate, every pair of ``timeframes`` at ``close``."""
        started = self.clock()
        targets, failed = await self._refresh_all({tf: close for tf in timeframes})
        run: dict[str, Any] = {
            "kind": "CLOSE",
            "candle_close_time": _iso(close),
            "timeframes": sorted(timeframes, key=TIMEFRAME_SECONDS.__getitem__),
            "started_at": _iso(started),
            "refreshed": len(targets),
            "refresh_failed": failed,
            "engine": None,
        }
        if targets:
            try:
                result = await self.engine(
                    self.spot,
                    self.forward,
                    self.store,
                    now=self.clock(),
                    correlation_id=str(uuid4()),
                    targets=frozenset(targets),
                )
                counts: dict[str, int] = {}
                for item in result["items"]:
                    counts[str(item["status"])] = counts.get(str(item["status"]), 0) + 1
                run["engine"] = {
                    "items": len(result["items"]),
                    "statuses": counts,
                    # #690: evaluated on data that was not fresh (NO_TRADE).
                    "stale": sum(
                        1 for item in result["items"] if item.get("data_fresh") is False
                    ),
                }
            except Exception as exc:  # noqa: BLE001 - recorded, never hidden
                run["engine"] = {"error": type(exc).__name__}
                for timeframe in run["timeframes"]:
                    self._gap(
                        close, timeframe, "ENGINE_FAILED", detail=type(exc).__name__
                    )
        engine = run["engine"] or {}
        clean = set((engine.get("statuses") or {}).keys()) <= {
            "STORED",
            "ALREADY_RECORDED",
        }
        if not targets or "error" in engine:
            run["status"] = "FAILED"
        elif failed or not clean:
            run["status"] = "PARTIAL"
        else:
            run["status"] = "OK"
        run["finished_at"] = _iso(self.clock())
        self.runs.appendleft(run)

    async def tick(self, cursor: datetime) -> datetime:
        """Handle every close in ``(cursor, now - delay]``; return the new cursor.

        On-time closes run in order; late ones become ``MISSED_CLOSE`` gaps.
        If any close was missed, the latest closed candle of every engine
        timeframe not run on time is then refreshed once (no signal).
        """
        now = self.clock()
        horizon = now - CLOSE_DELAY
        due: dict[datetime, list[str]] = {}
        missed = False
        newest_before = self.runs[0] if self.runs else None
        missed_gaps: list[dict[str, Any]] = []
        for timeframe in self.timeframes:
            for close in closes_between(timeframe, cursor, horizon):
                if now - (close + CLOSE_DELAY) > LATE_TOLERANCE:
                    missed = True
                    self._gap(
                        close,
                        timeframe,
                        "MISSED_CLOSE",
                        detail="scheduler woke after the late tolerance; not run late",
                    )
                    missed_gaps.append(self.gaps[0])
                else:
                    due.setdefault(close, []).append(timeframe)
        for close in sorted(due):
            await self.run_close(close, due[close])
        if missed:
            ran = {timeframe for timeframes in due.values() for timeframe in timeframes}
            stale = {
                timeframe: latest_close(timeframe, horizon)
                for timeframe in self.timeframes
                if timeframe not in ran
            }
            if stale:
                await self.catch_up_refresh(stale)
        new_runs: list[dict[str, Any]] = []
        for run in self.runs:  # newest first, so stop at the previous newest
            if run is newest_before:
                break
            new_runs.append(run)
        self._notify(new_runs, missed_gaps)
        return max(cursor, horizon)

    def _notify(self, runs: list[dict[str, Any]], missed: list[dict[str, Any]]) -> None:
        if self.notifier is None or not (runs or missed):
            return
        try:
            self.notifier.after_tick(runs, missed)
        except Exception:  # noqa: BLE001 - a notifier never fails a run
            LOGGER.exception("signal_scheduler_notify_failed")

    async def run_forever(self) -> None:
        self.started_at = self.clock()
        cursor = self.started_at - CLOSE_DELAY
        while True:
            try:
                self.next_due_close = next_close(self.timeframes, cursor)
                if self.data_refresh is not None:
                    await self.data_refresh.step(self.next_due_close + CLOSE_DELAY)
                now = self.clock()
                self.last_wake_check_at = now
                wait = (self.next_due_close + CLOSE_DELAY - now).total_seconds()
                if wait > 0:
                    # Short chunks, so a host suspend (which pauses the loop's
                    # monotonic clock) delays the run by at most one chunk.
                    await self.sleep(min(wait, SLEEP_CHUNK_SECONDS))
                    continue
                self.in_tick = True
                try:
                    cursor = await self.tick(cursor)
                finally:
                    self.in_tick = False
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep the scheduler alive
                LOGGER.exception("signal_scheduler_iteration_failed")
                await self.sleep(60)

    def health(self) -> tuple[str, str | None]:
        """(status, reason): STALLED when the next due close is long overdue."""
        if self.started_at is None or self.next_due_close is None:
            return "NOT_STARTED", None
        overdue = self.clock() - (self.next_due_close + CLOSE_DELAY)
        if overdue > LATE_TOLERANCE and not self.in_tick:
            return "STALLED", (
                f"next due close {_iso(self.next_due_close)} is overdue by "
                f"{int(overdue.total_seconds())}s (more than the late tolerance); "
                "the scheduler loop has not checked the clock since"
            )
        return "RUNNING", None

    def status(self) -> dict[str, Any]:
        health, reason = self.health()
        return {
            "label": LABEL,
            "enabled": True,
            "status": health,
            "status_reason": reason,
            "sleep_chunk_seconds": int(SLEEP_CHUNK_SECONDS),
            "timeframes": list(self.timeframes),
            "close_delay_seconds": int(CLOSE_DELAY.total_seconds()),
            "late_tolerance_seconds": int(LATE_TOLERANCE.total_seconds()),
            "retry_delays_seconds": list(RETRY_DELAYS_SECONDS),
            "started_at": None if self.started_at is None else _iso(self.started_at),
            "next_due_close": None
            if self.next_due_close is None
            else _iso(self.next_due_close),
            "last_wake_check_at": None
            if self.last_wake_check_at is None
            else _iso(self.last_wake_check_at),
            "last_run": self.runs[0] if self.runs else None,
            "runs": list(self.runs),
            "gaps": list(self.gaps),
            "log_scope": "IN_MEMORY_SINCE_API_START",
            "spot_data_refresh": None
            if self.data_refresh is None
            else self.data_refresh.status(),
        }
