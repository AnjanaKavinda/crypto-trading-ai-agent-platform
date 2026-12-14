"""Local-only read API for C-110 signal-engine records (SE3, #583).

- ``GET /api/signals`` returns the latest stored signal per strategy version,
  market, symbol and timeframe (by candle close), optionally filtered by
  ``market``, ``symbol``, ``timeframe``, ``stage`` and ``actionable``. The
  latest-per-key view is computed over the ``SCAN_LIMIT`` most recently
  created records; the response says how many were scanned and sets
  ``complete: false`` when the scan limit was reached (SE2d, #595).
- ``GET /api/signals/{signal_id}`` returns one record with its full evidence.
- ``GET /api/signals/{signal_id}/position`` returns the signal's simulated
  position, strategy facts and tested expectations, computed on read
  (``signal_position.py``; #516 ``owner-answer:signal-boxes-api``).

Every item carries a ``label``: only a record that C-110 derives as
actionable (FORWARD_PASS, VALID and fresh data, not NO_TRADE) is labelled
``ACTIONABLE_SIMULATED``; everything else is ``RESEARCH_NOT_ACTIONABLE``.
Read-only research evidence: SIMULATED levels, no order path, no exchange
keys and no qualification/approval/execution authority.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from trading_platform_api.contracts.serialization import canonical_json_dumps
from trading_platform_api.lineage.codec import LineageError
from trading_platform_api.research.signal_record import (
    MARKETS,
    STAGES,
    TIMEFRAMES,
    SignalRecord,
)
from trading_platform_api.signal_store import SignalStore
from trading_platform_api.strategy_api import StrategySignalApiError

SCAN_LIMIT = 5000
LABEL = "SIMULATED RESEARCH EVIDENCE - NOT AN ORDER"
_SYMBOL = re.compile(r"[A-Z0-9]{2,20}")


def error(status: int, code: str, detail: str | None = None) -> StrategySignalApiError:
    return StrategySignalApiError(
        status=status,
        code=code,
        title="Signals request rejected",
        detail=detail or "The signal evidence could not be verified; nothing is shown.",
    )


def view(record: SignalRecord) -> dict[str, Any]:
    item: dict[str, Any] = json.loads(canonical_json_dumps(record))
    item["label"] = (
        "ACTIONABLE_SIMULATED" if record.actionable else "RESEARCH_NOT_ACTIONABLE"
    )
    return item


def summary(record: SignalRecord) -> dict[str, Any]:
    """List view: everything except the full indicator evidence."""
    item = view(record)
    item.pop("indicator_values", None)
    return item


def latest_per_key(records: list[SignalRecord]) -> list[SignalRecord]:
    latest: dict[tuple[str, ...], SignalRecord] = {}
    for record in records:
        key = (
            record.strategy_id,
            record.strategy_version,
            record.market,
            record.symbol,
            record.timeframe,
        )
        held = latest.get(key)
        if held is None or record.candle_close_time > held.candle_close_time:
            latest[key] = record
    return [latest[key] for key in sorted(latest)]


def create_signals_router(
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> APIRouter:
    router = APIRouter(prefix="/api/signals", tags=["signals"])

    def store(request: Request) -> SignalStore:
        settings = request.app.state.settings
        if settings.mode.value != "research" or settings.environment.value not in {
            "dev",
            "test",
        }:
            raise error(403, "SIGNALS_LOCAL_RESEARCH_REQUIRED")
        result = getattr(request.app.state, "signal_store", None)
        if result is None:
            raise error(503, "SIGNALS_STORAGE_UNAVAILABLE")
        return result

    async def respond(operation: Any) -> JSONResponse:
        try:
            content = await operation
        except StrategySignalApiError:
            raise
        except (LineageError, ValueError, TypeError, ArithmeticError) as exc:
            raise error(422, "SIGNALS_EVIDENCE_INVALID") from exc
        except Exception as exc:
            raise error(503, "SIGNALS_STORAGE_UNCONFIRMED") from exc
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    @router.get("")
    async def list_signals(
        request: Request,
        market: str | None = Query(default=None),
        symbol: str | None = Query(default=None),
        timeframe: str | None = Query(default=None),
        stage: str | None = Query(default=None),
        actionable: bool | None = Query(default=None),
    ) -> JSONResponse:
        if (
            (market is not None and market not in MARKETS)
            or (symbol is not None and not _SYMBOL.fullmatch(symbol))
            or (timeframe is not None and timeframe not in TIMEFRAMES)
            or (stage is not None and stage not in STAGES)
        ):
            raise error(422, "SIGNALS_FILTER_INVALID", "Unknown signal filter value.")
        signals = store(request)

        async def run() -> dict[str, Any]:
            scanned = await signals.recent(SCAN_LIMIT)
            items = [
                record
                for record in latest_per_key(scanned)
                if (market is None or record.market == market)
                and (symbol is None or record.symbol == symbol)
                and (timeframe is None or record.timeframe == timeframe)
                and (stage is None or record.validation_stage == stage)
                and (actionable is None or record.actionable == actionable)
            ]
            return {
                "label": LABEL,
                "view": "LATEST_PER_STRATEGY_MARKET_SYMBOL_TIMEFRAME",
                "scanned": len(scanned),
                "scan_limit": SCAN_LIMIT,
                # Reaching the limit means older records were not scanned, so a
                # key whose latest signal is older may be missing: fail closed.
                "complete": len(scanned) < SCAN_LIMIT,
                "items": [summary(record) for record in items],
            }

        return await respond(run())

    @router.get("/{signal_id}")
    async def read_signal(signal_id: str, request: Request) -> JSONResponse:
        try:
            canonical = str(UUID(signal_id))
        except ValueError as exc:
            raise error(422, "SIGNAL_ID_INVALID") from exc
        if canonical != signal_id:
            raise error(422, "SIGNAL_ID_INVALID")
        signals = store(request)

        async def run() -> dict[str, Any]:
            record = await signals.find(canonical)
            if record is None:
                raise error(
                    404, "SIGNAL_NOT_FOUND", "No signal is recorded with this id."
                )
            return {"label": LABEL, "signal": view(record)}

        return await respond(run())

    @router.get("/{signal_id}/position")
    async def read_position(signal_id: str, request: Request) -> JSONResponse:
        try:
            canonical = str(UUID(signal_id))
        except ValueError as exc:
            raise error(422, "SIGNAL_ID_INVALID") from exc
        if canonical != signal_id:
            raise error(422, "SIGNAL_ID_INVALID")
        signals = store(request)

        async def run() -> dict[str, Any]:
            from trading_platform_api.signal_position import signal_position

            record = await signals.find(canonical)
            if record is None:
                raise error(
                    404, "SIGNAL_NOT_FOUND", "No signal is recorded with this id."
                )
            return {
                "label": LABEL,
                **await signal_position(
                    record,
                    spot=getattr(request.app.state, "spot_research_service", None),
                    outcomes=getattr(request.app.state, "signal_outcome_store", None),
                    now=clock(),
                    correlation_id=getattr(request.state, "correlation_id", None),
                ),
            }

        return await respond(run())

    return router
