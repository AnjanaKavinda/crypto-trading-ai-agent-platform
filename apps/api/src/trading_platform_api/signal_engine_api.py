"""Local-only signal-engine run (SE2, #580; registry SE2c, #592).

``POST /api/research/signal-engine/run`` evaluates every entry of the engine
registry (``research/engine_registry.py``: the protocol v2 forward candidates,
the tournament v1 shadow candidates and C2 on PAXGUSDT) on its pairs at
the latest closed candle of its persisted snapshot and appends one C-110
signal record per (strategy, version, market, symbol, timeframe, candle).
The daily check and ``python -m trading_platform_api.research signal-engine``
call it. A repeat run for the same candle returns the stored record; a repeat
whose strategy digest, side or dataset digest differs is reported as
``CONFLICT`` and nothing is overwritten. A pair whose snapshot cannot be read
is reported as ``UNAVAILABLE`` and nothing is recorded for it.

Research evidence only: SIMULATED levels, no order path, no exchange keys and
no qualification/approval/execution authority.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Collection
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from trading_platform_api.forward_api import (
    ForwardService,
    research_candles,
    stitched_history,
)
from trading_platform_api.lineage.codec import LineageError
from trading_platform_api.lineage.policy import PERSONAL_SPOT_INSTRUMENTS
from trading_platform_api.notifications import disabled_status
from trading_platform_api.research.backtest import CostAssumptions
from trading_platform_api.research.candles import (
    TIMEFRAME_SECONDS,
    Candle,
    CandleSeries,
)
from trading_platform_api.research.engine_registry import (
    ENGINE_REGISTRY,
    PAXG_FORWARD_E2V,
    PAXG_FORWARD_EVIDENCE,
    PAXG_INSTRUMENT,
    TOURNAMENT_V1_EVIDENCE,
    TOURNAMENT_V1_REASON,
    TOURNAMENT_V1_SHADOW,
    TOURNAMENT_V1_VERDICT,
    XAU_FORWARD_EVIDENCE,
    XAU_FORWARD_R1,
    XAU_INSTRUMENT,
    EngineEntry,
)
from trading_platform_api.research.evaluation import WalkForwardProtocol
from trading_platform_api.research.fetch import SOURCE_ID
from trading_platform_api.research.forward import (
    FORWARD_STRATEGIES,
    PAXG_HISTORY_START,
    ForwardStrategy,
    _day,
    forward_record,
    forward_stage,
    history_start,
    paxg_forward_record,
)
from trading_platform_api.research.signal_engine import (
    FRESHNESS_RULE,
    evaluate_latest,
)
from trading_platform_api.research.walk_forward import V2_STRATEGIES
from trading_platform_api.signal_store import SignalConflictError, SignalStore
from trading_platform_api.spot_research import SpotResearchError
from trading_platform_api.spot_research_store import MAX_READ_CANDLES
from trading_platform_api.strategy_api import StrategySignalApiError

LABEL = "SIMULATED RESEARCH EVIDENCE - NOT AN ORDER"
# R1 on the XAUUSDT perpetual (#633): the folder the daily check writes inside
# the Futures research root, and the margin file it copies there.
XAU_FOLDER = "xau-forward"
XAU_MARGIN_FILE = "xau-margin-tiers.json"
PERP_COSTS = CostAssumptions(
    fee_bps_per_side=Decimal(5),
    slippage_bps_per_side=Decimal(5),
    basis="R1 XAUUSDT perpetual: 5 bps taker fee plus 5 bps slippage (EX3)",
)


def error(status: int, code: str) -> StrategySignalApiError:
    return StrategySignalApiError(
        status=status,
        code=code,
        title="Signal engine request rejected",
        detail="The signal engine did not run; nothing was recorded.",
    )


async def strategy_stage(
    spot: Any,
    forward: ForwardService,
    strategy: ForwardStrategy,
    *,
    now: datetime,
    correlation_id: str | None,
) -> tuple[str, str]:
    """The strategy's validation stage from the verdict store and forward tracker.

    Fails closed to NOT_VALIDATED when the forward replay cannot be verified.
    """
    verdict = await forward.latest_verdict(strategy.content_sha256)
    historical = None if verdict is None else verdict.historical()
    start = _day(WalkForwardProtocol().prospective_start)
    if historical is None or historical.status != "HISTORICAL_PASS":
        result = forward_stage(
            strategy, historical, [], as_of=now, prospective_start=start
        )
        return str(result["stage"]), str(result["reason"])
    timeframe = V2_STRATEGIES[strategy.strategy_id][0]
    step = timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
    series: dict[str, tuple[Candle, ...]] = {}
    try:
        for instrument in sorted(PERSONAL_SPOT_INSTRUMENTS):
            symbol, candles = await stitched_history(
                spot,
                instrument,
                timeframe,
                start=history_start(strategy),
                step=step,
                correlation_id=correlation_id,
            )
            series[symbol] = candles
        record = forward_record(strategy, series, historical=historical, as_of=now)
    except (StrategySignalApiError, ValueError):
        return "NOT_VALIDATED", "FORWARD_STAGE_UNVERIFIED"
    return str(record["stage"]), str(record["reason"])


def _candles_sha256(candles: tuple[Candle, ...]) -> str:
    """SHA-256 of the stitched persisted candles, one CSV line per candle."""
    text = "\n".join(
        f"{c.open_time.isoformat()},{c.open},{c.high},{c.low},{c.close},{c.volume}"
        for c in candles
    )
    return sha256(text.encode("utf-8")).hexdigest()


async def paxg_stage(
    spot: Any, *, now: datetime, correlation_id: str | None
) -> tuple[str, str]:
    """C2/PAXG stage from the E2v forward tracker on persisted 1d snapshots (SE-G1).

    Fails closed to NOT_VALIDATED when the history from the fixed warm-up
    through the latest closed day cannot be read or verified.
    """
    try:
        record = await paxg_record(spot, now=now, correlation_id=correlation_id)
    except (StrategySignalApiError, ValueError):
        return "NOT_VALIDATED", "FORWARD_STAGE_UNVERIFIED"
    return str(record["stage"]), str(record["reason"])


async def paxg_record(
    spot: Any, *, now: datetime, correlation_id: str | None
) -> dict[str, Any]:
    """The E2v C2/PAXG record on the persisted PAXG 1d snapshots (raises)."""
    symbol, candles = await stitched_history(
        spot,
        PAXG_INSTRUMENT,
        "1d",
        start=PAXG_HISTORY_START,
        step=timedelta(days=1),
        correlation_id=correlation_id,
    )
    return paxg_forward_record(
        CandleSeries(
            source=SOURCE_ID,
            venue="BINANCE-SPOT",
            symbol=symbol,
            timeframe="1d",
            fetched_at=now.astimezone(UTC),
            candles=candles,
            content_sha256=_candles_sha256(candles),
        )
    )


def _costs(costs: CostAssumptions) -> dict[str, str]:
    return {
        "fee_bps_per_side": str(costs.fee_bps_per_side),
        "slippage_bps_per_side": str(costs.slippage_bps_per_side),
        "basis": costs.basis,
    }


def xau_root() -> Path | None:
    """``<Futures research root>/xau-forward``, or None when not configured."""
    from trading_platform_api.futures_api import ROOT_ENV

    raw = os.environ.get(ROOT_ENV)
    return None if not raw else Path(raw) / XAU_FOLDER


def _xau_unavailable(detail: str) -> SpotResearchError:
    return SpotResearchError(
        status=503,
        code="XAU_FORWARD_DATA_UNAVAILABLE",
        title="XAUUSDT forward data unavailable",
        detail=detail,
    )


def xau_series() -> tuple[str, tuple[Candle, ...], str, str]:
    """(symbol, candles, quality, snapshot id) from the validated 1d file.

    The OF2 loader re-validates the whole file on every read, so a readable
    file is VALID; anything else raises (fail closed, nothing recorded).
    """
    from trading_platform_api.futures_api import load_dataset
    from trading_platform_api.research.xau_forward import candles_from

    root = xau_root()
    if root is None:
        raise _xau_unavailable("The Futures research root is not configured.")
    try:
        dataset = load_dataset(root, XAU_INSTRUMENT, "klines", "1d")
    except (OSError, ValueError, KeyError, IndexError) as exc:
        raise _xau_unavailable(f"{type(exc).__name__}") from exc
    return (
        XAU_INSTRUMENT,
        candles_from(dataset),
        "VALID",
        f"usdm-file-sha256:{dataset.sha256}",
    )


class XauForwardUnavailable(Exception):
    """The XAUUSDT forward files are missing, stale or invalid."""


def xau_record(*, now: datetime) -> dict[str, Any]:
    """The R1 XAUUSDT record from the daily check's files (raises)."""
    from trading_platform_api.futures_api import load_dataset
    from trading_platform_api.research.carry_inputs import load_margin_schedule
    from trading_platform_api.research.report import StudyError
    from trading_platform_api.research.xau_forward import (
        XAU_START,
        xau_forward_record,
    )

    root = xau_root()
    if root is None:
        raise XauForwardUnavailable("XAU_FORWARD_DATA_NOT_CONFIGURED")
    try:
        margin_path = root / XAU_MARGIN_FILE
        margins = (
            load_margin_schedule(margin_path, (XAU_INSTRUMENT,))
            if margin_path.is_file()
            else None
        )
        return xau_forward_record(
            load_dataset(root, XAU_INSTRUMENT, "klines", "1d"),
            load_dataset(root, XAU_INSTRUMENT, "mark", "1h"),
            load_dataset(root, XAU_INSTRUMENT, "funding"),
            start=XAU_START,
            as_of=now,
            margins=margins,
        )
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        ArithmeticError,
        StudyError,
    ) as exc:
        raise XauForwardUnavailable("FORWARD_STAGE_UNVERIFIED") from exc


def xau_stage(*, now: datetime) -> tuple[str, str]:
    """R1 stage from the tracker on the daily check's files; fails closed."""
    try:
        record = xau_record(now=now)
    except XauForwardUnavailable as exc:
        return "NOT_VALIDATED", str(exc)
    return str(record["stage"]), str(record["reason"])


async def entry_stage(
    entry: EngineEntry,
    spot: Any,
    forward: ForwardService | None,
    *,
    now: datetime,
    correlation_id: str | None,
) -> tuple[str, str]:
    """(stage, reason) for one registry entry from its stage source.

    Fails closed to NOT_VALIDATED when the service it needs is missing.
    """
    if entry.stage_source == TOURNAMENT_V1_SHADOW:
        return TOURNAMENT_V1_VERDICT, TOURNAMENT_V1_REASON
    if entry.stage_source == XAU_FORWARD_R1:
        return xau_stage(now=now)
    if spot is None or (entry.stage_source != PAXG_FORWARD_E2V and forward is None):
        return "NOT_VALIDATED", "FORWARD_STAGE_UNVERIFIED"
    if entry.stage_source == PAXG_FORWARD_E2V:
        return await paxg_stage(spot, now=now, correlation_id=correlation_id)
    assert forward is not None
    return await strategy_stage(
        spot,
        forward,
        FORWARD_STRATEGIES[entry.strategy.strategy_id],
        now=now,
        correlation_id=correlation_id,
    )


async def run_signal_engine(
    spot: Any,
    forward: ForwardService,
    store: SignalStore,
    *,
    now: datetime,
    correlation_id: str | None = None,
    targets: Collection[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Evaluate every registry entry (SE2c) and pair, or only ``targets``.

    ``targets`` holds (timeframe, instrument) pairs; the candle-close scheduler
    (SE2b) passes the pairs it has just refreshed so nothing else is evaluated.
    Each snapshot is read once per run and shared by the entries that use it.
    """
    costs = CostAssumptions()
    items: list[dict[str, Any]] = []
    snapshots: dict[
        tuple[str, str],
        tuple[str, tuple[Candle, ...], str, str] | SpotResearchError,
    ] = {}
    for entry in ENGINE_REGISTRY:
        strategy = entry.strategy
        strategy_id = strategy.strategy_id
        timeframe = entry.timeframe
        instruments = [
            instrument
            for instrument in entry.instruments
            if targets is None or (timeframe, instrument) in targets
        ]
        if not instruments:
            continue
        stage, stage_reason = await entry_stage(
            entry, spot, forward, now=now, correlation_id=correlation_id
        )
        for instrument in instruments:
            item: dict[str, Any] = {
                "strategy_id": strategy_id,
                "version": strategy.version,
                "candidate_id": entry.candidate_id,
                "stage_source": entry.stage_source,
                "market": entry.market,
                "instrument_id": instrument,
                "timeframe": timeframe,
                "costs": _costs(PERP_COSTS if entry.market == "usdm" else costs),
            }
            items.append(item)
            try:
                cached = snapshots.get((instrument, timeframe))
                if cached is None:
                    try:
                        if entry.market == "usdm":
                            cached = xau_series()
                        else:
                            served = await spot.read(
                                instrument_id=instrument,
                                timeframe=timeframe,
                                as_of=None,
                                limit=MAX_READ_CANDLES,
                                correlation_id=correlation_id,
                            )
                            cached = (
                                str(served["symbol"]),
                                research_candles(served),
                                str(served["data_quality"]["status"]),
                                str(served["snapshot_id"]),
                            )
                    except SpotResearchError as exc:
                        cached = exc
                    snapshots[(instrument, timeframe)] = cached
                if isinstance(cached, SpotResearchError):
                    raise cached
                symbol, candles, quality, snapshot_id = cached
                record = evaluate_latest(
                    strategy,
                    market=entry.market,
                    symbol=symbol,
                    timeframe=timeframe,
                    candles=candles,
                    data_quality_status=quality,
                    snapshot_id=snapshot_id,
                    stage=stage,
                    stage_reason=stage_reason,
                    costs=PERP_COSTS if entry.market == "usdm" else costs,
                    now=now,
                )
            except SpotResearchError as exc:
                item.update(status="UNAVAILABLE", reason_codes=[exc.code])
                continue
            except (KeyError, TypeError, ValueError, ArithmeticError):
                item.update(status="UNAVAILABLE", reason_codes=["SNAPSHOT_UNUSABLE"])
                continue
            try:
                stored, created = await store.append(record)
            except SignalConflictError:
                item.update(
                    status="CONFLICT",
                    signal_id=str(record.signal_id),
                    reason_codes=["SIGNAL_EVIDENCE_CHANGED_FOR_SAME_CANDLE"],
                )
                continue
            item.update(
                status="STORED" if created else "ALREADY_RECORDED",
                signal_id=str(stored.signal_id),
                symbol=stored.symbol,
                candle_close_time=stored.candle_close_time.isoformat(),
                side=stored.side,
                validation_stage=stored.validation_stage,
                data_quality_status=stored.data_quality_status,
                data_fresh=stored.data_fresh,
                actionable=stored.actionable,
                reason_codes=list(stored.reason_codes),
            )
    return {
        "label": LABEL,
        "evaluated_at": now.astimezone(UTC).isoformat(),
        "freshness_rule": FRESHNESS_RULE,
        # Spot costs (kept for existing readers); each item states its own.
        "costs": {**_costs(costs), "market": "spot"},
        "costs_by_market": {"spot": _costs(costs), "usdm": _costs(PERP_COSTS)},
        "items": items,
        "authority": {
            "qualification_authorized": False,
            "approval_authorized": False,
            "execution_authorized": False,
        },
    }


def create_signal_engine_router(
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> APIRouter:
    router = APIRouter(prefix="/api/research/signal-engine", tags=["signal-engine"])

    @router.post("/run")
    async def run(request: Request) -> JSONResponse:
        settings = request.app.state.settings
        if settings.mode.value != "research" or settings.environment.value not in {
            "dev",
            "test",
        }:
            raise error(403, "SIGNAL_ENGINE_LOCAL_RESEARCH_REQUIRED")
        allowed = request.app.state.allowed_origin
        if allowed is None or request.headers.get("origin") != allowed:
            raise error(403, "SIGNAL_ENGINE_ORIGIN_REQUIRED")
        spot = getattr(request.app.state, "spot_research_service", None)
        forward = getattr(request.app.state, "forward_service", None)
        store = getattr(request.app.state, "signal_store", None)
        if spot is None or forward is None or store is None:
            raise error(503, "SIGNAL_ENGINE_STORAGE_UNAVAILABLE")
        try:
            content = await run_signal_engine(
                spot,
                forward,
                store,
                now=clock(),
                correlation_id=request.state.correlation_id,
            )
        except StrategySignalApiError:
            raise
        except (LineageError, ValueError, TypeError, ArithmeticError) as exc:
            raise error(422, "SIGNAL_ENGINE_EVIDENCE_INVALID") from exc
        except Exception as exc:
            raise error(503, "SIGNAL_ENGINE_STORAGE_UNCONFIRMED") from exc
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    @router.get("/registry")
    async def registry(request: Request) -> JSONResponse:
        """What the engine evaluates (SE2c), with each entry's current stage."""
        settings = request.app.state.settings
        if settings.mode.value != "research" or settings.environment.value not in {
            "dev",
            "test",
        }:
            raise error(403, "SIGNAL_ENGINE_LOCAL_RESEARCH_REQUIRED")
        spot = getattr(request.app.state, "spot_research_service", None)
        forward = getattr(request.app.state, "forward_service", None)
        entries = []
        for entry in ENGINE_REGISTRY:
            described = entry.describe()
            if entry.stage_source == TOURNAMENT_V1_SHADOW:
                described["stage_evidence"] = TOURNAMENT_V1_EVIDENCE
            elif entry.stage_source == PAXG_FORWARD_E2V:
                described["stage_evidence"] = PAXG_FORWARD_EVIDENCE
            elif entry.stage_source == XAU_FORWARD_R1:
                described["stage_evidence"] = XAU_FORWARD_EVIDENCE
            try:
                stage, reason = await entry_stage(
                    entry,
                    spot,
                    forward,
                    now=clock(),
                    correlation_id=request.state.correlation_id,
                )
            except Exception:  # noqa: BLE001 - fail closed, never guess
                stage, reason = "NOT_VALIDATED", "FORWARD_STAGE_UNVERIFIED"
            described.update(
                validation_stage=stage,
                stage_reason=reason,
                actionable_possible=stage == "FORWARD_PASS",
            )
            entries.append(described)
        return JSONResponse(
            {"label": LABEL, "entries": entries},
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/schedule")
    async def schedule(request: Request) -> JSONResponse:
        """Candle-close scheduler (SE2b) status, run log and gap report."""
        settings = request.app.state.settings
        if settings.mode.value != "research" or settings.environment.value not in {
            "dev",
            "test",
        }:
            raise error(403, "SIGNAL_ENGINE_LOCAL_RESEARCH_REQUIRED")
        scheduler = getattr(request.app.state, "signal_scheduler", None)
        content = (
            scheduler.status()
            if scheduler is not None
            else {
                "label": LABEL,
                "enabled": False,
                "reason": getattr(
                    request.app.state,
                    "signal_scheduler_disabled_reason",
                    "SCHEDULER_NOT_ENABLED",
                ),
                "runs": [],
                "gaps": [],
            }
        )
        notifier = getattr(request.app.state, "notifier", None)
        content["notifications"] = (
            notifier.status()
            if notifier is not None
            else disabled_status(
                getattr(
                    request.app.state,
                    "notifications_disabled_reason",
                    None,
                )
                or "NOTIFICATIONS_NOT_ENABLED"
            )
        )
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    return router
