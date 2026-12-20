"""Loopback-first, request-triggered Binance Spot research reads and refreshes."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, fields, is_dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import Enum
from typing import Any, Literal, Protocol, TypeVar, cast
from uuid import UUID, uuid4, uuid5

from fastapi import APIRouter, FastAPI, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from trading_platform_api.analysis.indicator_registry import (
    SPOT_RESEARCH_INDICATORS,
    IndicatorMetadata,
    IndicatorPhase,
)
from trading_platform_api.analysis.momentum import (
    calculate_cci,
    calculate_macd,
    calculate_rsi,
    calculate_stochastic,
)
from trading_platform_api.analysis.moving_averages import (
    MovingAverageKind,
    calculate_moving_average,
)
from trading_platform_api.analysis.price_action import calculate_spot_price_action
from trading_platform_api.analysis.spot_market_regime import (
    SpotMarketRegimeWarmup,
    calculate_spot_market_regime,
)
from trading_platform_api.analysis.volatility import (
    calculate_atr14,
    calculate_bollinger_bands,
    calculate_realized_volatility,
)
from trading_platform_api.analysis.vwap_volume_profile import (
    VolumeConfirmationPointReason,
    VolumeProfileStatus,
    VWAPStatus,
    calculate_volume_confirmation,
    calculate_volume_profile,
    calculate_vwap,
)
from trading_platform_api.market_data.binance_spot import (
    BinanceSpotProvider,
    BinanceSpotSettings,
)
from trading_platform_api.market_data.contracts import (
    DataQualityReport,
    DataQualityReportV2,
    DataQualityStatus,
    DataSourceRecord,
    MarketData,
    MarketSnapshot,
)
from trading_platform_api.market_data.providers import (
    MarketDataProvider,
    MarketDataRequest,
    ProviderBatch,
    ProviderDataKind,
    ProviderError,
)
from trading_platform_api.market_data.quality import (
    DataQualityAssessmentError,
    DataQualityPolicy,
    MetricBound,
    assess_approved_spot_ohlcv_v2,
    assess_complete_binance_spot_batch,
    assess_data_quality,
)
from trading_platform_api.orchestration.spot_agent_producer import (
    CompletedSpotAgentHandoff,
    ProducerReservation,
    SpotProducerRuntime,
    SpotProducerUnavailable,
    produce_spot_agent_handoff,
)
from trading_platform_api.orchestration.spot_request_handoff import (
    SpotRequestAnalysisHandoff,
    SpotRequestAnalysisUnavailable,
    run_spot_analysis_request_handoff,
)
from trading_platform_api.research.candles import Candle as ResearchCandle
from trading_platform_api.research.markers import (
    MarkerStrategy,
    build_strategy_markers,
    registered_marker_strategy,
)
from trading_platform_api.spot_research_store import (
    MAX_READ_CANDLES,
    SpotResearchSnapshotNotFound,
    SpotResearchStoreError,
    StoredSpotAnalysis,
    StoredSpotSnapshot,
    policy_digest,
    policy_document,
    validate_approved_quality_policy,
)
from trading_platform_api.spot_symbols import BY_INSTRUMENT, SPOT_SYMBOLS
from trading_platform_api.structured_logging import (
    CorrelationContext,
    build_structured_log_entry,
)
from trading_platform_api.timeframes import SPOT_TIMEFRAME_SECONDS, is_aligned

MAX_REFRESH_CANDLES = MAX_READ_CANDLES
_TIMEFRAME_SECONDS = dict(SPOT_TIMEFRAME_SECONDS)
# E14 (#516): refreshes that store a candle again only when it is new or changed.
# The scheduled 15m and 1h refresh does this itself (``spot_data_refresh``).
REUSED_TIMEFRAMES = frozenset({"4h", "1d"})
_REQUIRED_METRICS = frozenset({"open", "high", "low", "close", "volume"})
_CORRELATION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
# The five APPROVED pairs: decisions and outcomes are recorded only for these.
ApprovedInstrument = Literal[
    "BTC-USDT-SPOT",
    "ETH-USDT-SPOT",
    "BNB-USDT-SPOT",
    "SOL-USDT-SPOT",
    "XRP-USDT-SPOT",
]
# EX1 (#606): approved pairs and research symbols (spot_symbols.py).
Instrument = Literal[
    "BTC-USDT-SPOT",
    "ETH-USDT-SPOT",
    "BNB-USDT-SPOT",
    "SOL-USDT-SPOT",
    "XRP-USDT-SPOT",
    "ADA-USDT-SPOT",
    "DOGE-USDT-SPOT",
    "LTC-USDT-SPOT",
    "LINK-USDT-SPOT",
    "AVAX-USDT-SPOT",
    "DOT-USDT-SPOT",
    "TRX-USDT-SPOT",
    "BCH-USDT-SPOT",
    "PAXG-USDT-SPOT",
]
Timeframe = Literal[
    "1m",
    "3m",
    "5m",
    "15m",
    "30m",
    "1h",
    "2h",
    "4h",
    "6h",
    "8h",
    "12h",
    "1d",
    "3d",
    "1w",
]
_SYMBOLS: dict[Instrument, str] = {
    cast(Instrument, item.instrument_id): item.symbol for item in SPOT_SYMBOLS
}
_Result = TypeVar("_Result")
_LOG = logging.getLogger(__name__)
_DETACHED_TIMEOUT_TASKS: set[asyncio.Task[Any]] = set()


def _retain_timeout_task(task: asyncio.Task[Any]) -> None:
    """Keep timed-out cleanup alive and consume its eventual exception."""

    _DETACHED_TIMEOUT_TASKS.add(task)

    def discard(completed: asyncio.Task[Any]) -> None:
        _DETACHED_TIMEOUT_TASKS.discard(completed)
        if not completed.cancelled():
            completed.exception()

    task.add_done_callback(discard)


async def _await_cancellable(
    task: asyncio.Task[_Result],
    *,
    is_disconnected: Callable[[], Awaitable[bool]],
    timeout_seconds: float,
    timeout_code: str,
    timeout_title: str,
    timeout_detail: str,
    timeout_status: int,
) -> _Result:
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while True:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            if not task.done():
                task.cancel()
            _retain_timeout_task(task)
            raise SpotResearchError(
                status=timeout_status,
                code=timeout_code,
                title=timeout_title,
                detail=timeout_detail,
            )
        try:
            done, _ = await asyncio.wait((task,), timeout=min(0.1, remaining))
            if done:
                return task.result()
            if await is_disconnected():
                raise asyncio.CancelledError
        except BaseException:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise


def _log_refresh_lifecycle(
    *,
    event: str,
    correlation_id: str,
    instrument_id: str,
    timeframe: str,
    limit: int,
    status: str,
    duration_ms: float | None = None,
    error_code: str | None = None,
) -> None:
    _LOG.info(
        build_structured_log_entry(
            level="INFO",
            service="trading-platform-api",
            component="spot-research",
            event=event,
            context=CorrelationContext(correlation_id, correlation_id),
            status=status,
            duration_ms=duration_ms,
            error_code=error_code,
            details={
                "instrument_id": instrument_id,
                "timeframe": timeframe,
                "limit": limit,
            },
        )
    )


class SpotSymbolView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    instrument_id: Instrument
    symbol: str
    venue_id: Literal["BINANCE-SPOT"]
    eligibility: Literal["CHECKED_ON_EACH_REFRESH"]
    status: Literal["APPROVED", "RESEARCH"]


class SpotSymbolsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    instruments: tuple[SpotSymbolView, ...]
    provider: Literal["binance-spot-public"]
    redistribution: Literal["NOT_AUTHORIZED"]


class SpotMetricView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    value: str
    unit: str


class SpotCandleView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    market_data_id: str
    source_record_id: str
    open_time: datetime
    close_time: datetime
    finalization: Literal["FINAL"]
    metrics: dict[str, SpotMetricView]


class SpotQualityView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    report_id: str
    status: Literal[
        "VALID", "DEGRADED", "STALE", "INCOMPLETE", "INVALID", "UNAVAILABLE"
    ]
    report_status: Literal[
        "VALID", "DEGRADED", "STALE", "INCOMPLETE", "INVALID", "UNAVAILABLE"
    ]
    policy_version: str
    policy_sha256: str
    comparison_assessment: Literal["NOT_ASSESSED_SINGLE_SOURCE"]
    policy: dict[str, Any]
    report: dict[str, Any]


class SpotLineageView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_record_ids: tuple[str, ...]
    market_data_ids: tuple[str, ...]
    adapter_version: str
    sources: tuple[dict[str, Any], ...]


class SpotIndicatorView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["AVAILABLE", "WARMUP", "UNAVAILABLE"]
    reason_code: str | None
    result: dict[str, Any] | None


class SpotAnalysisView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["AVAILABLE", "PARTIAL", "WARMUP", "UNAVAILABLE"]
    reason_code: str | None
    result: dict[str, Any] | None


class SpotOrderFlowView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["UNAVAILABLE"]
    reason_code: Literal["REQUIRED_TRADE_AND_BOOK_INPUTS_NOT_AVAILABLE"]
    result: None


class SpotServedWindowView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    requested_limit: int
    stored_candle_count: int
    served_candle_count: int
    first_open_time: datetime
    last_open_time: datetime
    indicator_scope: Literal["WHOLE_SNAPSHOT_SLICED_TO_WINDOW"]
    analysis_scope: Literal["WHOLE_SNAPSHOT"]


class SpotResearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    instrument_id: Instrument
    symbol: str
    venue_id: Literal["BINANCE-SPOT"]
    timeframe: Timeframe
    as_of: datetime
    freshness_cutoff: datetime
    temporal_context: Literal["CURRENT", "HISTORICAL"]
    request_started_at: datetime | None = None
    requested_as_of: datetime | None = None
    snapshot_id: str
    data_quality: SpotQualityView
    lineage: SpotLineageView
    persisted: bool
    candles: tuple[SpotCandleView, ...]
    indicators: dict[str, SpotIndicatorView]
    spot_analysis: dict[str, SpotAnalysisView]
    analysis_fanout: dict[str, Any]
    order_flow: SpotOrderFlowView
    served_window: SpotServedWindowView | None = None


class SpotResearchError(RuntimeError):
    def __init__(self, *, status: int, code: str, title: str, detail: str) -> None:
        self.status = status
        self.code = code
        self.title = title
        self.detail = detail
        super().__init__(detail)


class SpotResearchRepository(Protocol):
    async def persist(
        self,
        *,
        batch: ProviderBatch,
        quality: DataQualityReport,
        policy: DataQualityPolicy,
        timeframe: str,
    ) -> None: ...

    async def persist_analysis(
        self,
        *,
        snapshot_id: str,
        handoff: SpotRequestAnalysisHandoff,
        producer_handoff: CompletedSpotAgentHandoff,
        request_sha256: str,
        request_document: str,
    ) -> None: ...

    async def reserve_producer_request(
        self,
        *,
        request_sha256: str,
        request_document: str,
        snapshot_id: str,
    ) -> ProducerReservation: ...

    async def fail_producer_request(self, *, request_sha256: str) -> None: ...

    async def read_latest(
        self,
        *,
        instrument_id: str,
        timeframe: str,
        as_of: datetime | None,
        maximum_candles: int,
    ) -> StoredSpotSnapshot: ...


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timeframe: Timeframe
    coverage_start: datetime
    coverage_end: datetime
    limit: int = Field(ge=2, le=MAX_REFRESH_CANDLES, strict=True)

    @model_validator(mode="after")
    def validate_coverage(self) -> RefreshRequest:
        start, end = self.coverage_start, self.coverage_end
        if (
            start.tzinfo is None
            or start.utcoffset() is None
            or end.tzinfo is None
            or end.utcoffset() is None
        ):
            raise ValueError("Coverage boundaries must be timezone-aware.")
        seconds = _TIMEFRAME_SECONDS[self.timeframe]
        start = start.astimezone(UTC)
        end = end.astimezone(UTC)
        duration = (end - start).total_seconds()
        if (
            duration <= 0
            or duration % seconds
            or not is_aligned(self.timeframe, start)
            or not is_aligned(self.timeframe, end)
            or duration / seconds > self.limit
        ):
            raise ValueError("Coverage must be aligned and fit the bounded limit.")
        object.__setattr__(self, "coverage_start", start)
        object.__setattr__(self, "coverage_end", end)
        return self


@dataclass(frozen=True, slots=True)
class QualityPolicyTemplate:
    """Immutable explicit OHLCV rules resolved to one request window."""

    policy_version: str
    maximum_missing_intervals: int
    required_metrics: tuple[str, ...]
    metric_bounds: tuple[MetricBound, ...]
    require_independent_comparison: bool

    def __post_init__(self) -> None:
        self._validate()

    def _validate(self) -> None:
        if (
            type(self.policy_version) is not str
            or not self.policy_version
            or self.policy_version != self.policy_version.strip()
            or len(self.policy_version) > 128
            or type(self.maximum_missing_intervals) is not int
            or self.maximum_missing_intervals < 0
            or type(self.require_independent_comparison) is not bool
            or type(self.required_metrics) is not tuple
            or not _REQUIRED_METRICS.issubset(self.required_metrics)
            or len(set(self.required_metrics)) != len(self.required_metrics)
            or type(self.metric_bounds) is not tuple
            or not all(type(item) is MetricBound for item in self.metric_bounds)
            or {item.name for item in self.metric_bounds} != set(self.required_metrics)
        ):
            raise ValueError("Invalid explicit OHLCV quality-policy configuration.")

    def for_request(
        self,
        *,
        instrument_id: str,
        timeframe: str,
        cutoff: datetime,
        coverage_start: datetime,
        coverage_end: datetime,
    ) -> DataQualityPolicy:
        return DataQualityPolicy(
            policy_version=self.policy_version,
            data_kind=ProviderDataKind.OHLCV,
            instrument_id=instrument_id,
            venue_id="BINANCE-SPOT",
            required_data_cutoff=cutoff,
            coverage_start=coverage_start,
            coverage_end=coverage_end,
            interval_seconds=_TIMEFRAME_SECONDS[timeframe],
            freshness_seconds=_TIMEFRAME_SECONDS[timeframe],
            maximum_missing_intervals=self.maximum_missing_intervals,
            required_metrics=self.required_metrics,
            metric_bounds=self.metric_bounds,
            require_independent_comparison=self.require_independent_comparison,
        )


def approved_quality_policy_template() -> QualityPolicyTemplate:
    """Return the owner-approved immutable single-source Spot C-003 v1 profile."""
    return QualityPolicyTemplate(
        policy_version="personal-binance-spot-ohlcv-v1",
        maximum_missing_intervals=0,
        required_metrics=("open", "high", "low", "close", "volume"),
        metric_bounds=(
            MetricBound("open", Decimal("1e-18"), Decimal("1e18")),
            MetricBound("high", Decimal("1e-18"), Decimal("1e18")),
            MetricBound("low", Decimal("1e-18"), Decimal("1e18")),
            MetricBound("close", Decimal("1e-18"), Decimal("1e18")),
            MetricBound("volume", Decimal("0"), Decimal("1e18")),
        ),
        require_independent_comparison=False,
    )


def load_binance_spot_settings(
    environment: Mapping[str, str] | None = None,
) -> BinanceSpotSettings:
    source = os.environ if environment is None else environment
    raw_enabled = source.get("TRADING_PLATFORM_BINANCE_SPOT_ENABLED", "false")
    if raw_enabled not in {"true", "false"}:
        raise ValueError("TRADING_PLATFORM_BINANCE_SPOT_ENABLED must be true or false.")
    return BinanceSpotSettings(
        enabled=raw_enabled == "true",
        terms_review_reference=source.get(
            "TRADING_PLATFORM_BINANCE_SPOT_TERMS_REVIEW_REFERENCE", ""
        ),
        region_review_reference=source.get(
            "TRADING_PLATFORM_BINANCE_SPOT_REGION_REVIEW_REFERENCE", ""
        ),
        integration_evidence_reference=source.get(
            "TRADING_PLATFORM_BINANCE_SPOT_INTEGRATION_REFERENCE", ""
        ),
    )


def validate_loopback_host(host: str) -> str:
    if type(host) is not str:
        raise ValueError("The API bind address must be a loopback IP literal.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ValueError("The API bind address must be a loopback IP literal.") from exc
    if not address.is_loopback:
        raise ValueError("The API refuses non-loopback bind addresses.")
    return str(address)


def validate_local_origin(origin: str | None) -> str | None:
    if origin is None:
        return None
    if type(origin) is not str or origin == "*" or origin != origin.strip():
        raise ValueError("The frontend origin must be one exact local origin.")
    from urllib.parse import urlsplit

    parsed = urlsplit(origin)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("The frontend origin must be one exact local origin.")
    host = parsed.hostname
    if host is None or not _is_loopback_name(host):
        raise ValueError(
            "The frontend origin must be one exact local origin on a loopback host."
        )
    return origin


def _is_loopback_name(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _json_value(value: object) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="auto").replace("+00:00", "Z")
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value):
        return {
            field.name: _json_value(getattr(value, field.name))
            for field in fields(value)
        }
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    return value


def _indicator_envelope(value: object) -> dict[str, Any]:
    serialized = _json_value(value)
    points = getattr(value, "points", ())

    def is_available(item: object) -> bool:
        if item is None:
            return False
        if isinstance(item, Decimal):
            return True
        if hasattr(item, "value"):
            return is_available(getattr(item, "value"))
        return any(
            is_available(getattr(item, name, None))
            for name in (
                "middle",
                "upper",
                "lower",
                "bandwidth",
                "line",
                "signal",
                "histogram",
                "k",
                "d",
            )
        )

    available = any(
        is_available(getattr(point, "value"))
        if hasattr(point, "value")
        else is_available(point)
        for point in points
    )
    undefined = any(_has_undefined_value(point) for point in points)
    return {
        "status": (
            "AVAILABLE" if available else "UNAVAILABLE" if undefined else "WARMUP"
        ),
        "reason_code": (
            None
            if available
            else "INDICATOR_VALUE_UNDEFINED"
            if undefined
            else "INSUFFICIENT_WARMUP"
        ),
        "result": serialized,
    }


def _has_undefined_value(value: object) -> bool:
    status = getattr(value, "status", None)
    if getattr(status, "value", status) == "UNDEFINED":
        return True
    for name in (
        "value",
        "middle",
        "upper",
        "lower",
        "bandwidth",
        "line",
        "signal",
        "histogram",
        "k",
        "d",
    ):
        child = getattr(value, name, None)
        if child is not None and _has_undefined_value(child):
            return True
    return False


def _registered_metadata(indicator_id: str) -> IndicatorMetadata:
    metadata = SPOT_RESEARCH_INDICATORS.get(indicator_id, "1")
    if metadata.phase is not IndicatorPhase.VALIDATED:
        raise ValueError("The exact analysis method is not validated.")
    return metadata


def _unavailable_analysis(reason_code: str) -> dict[str, Any]:
    return {
        "status": "UNAVAILABLE",
        "reason_code": reason_code,
        "result": None,
    }


def _vwap_envelope(result: Any) -> dict[str, Any]:
    ready = any(point.value.status is VWAPStatus.READY for point in result.points)
    undefined = any(
        point.value.status is VWAPStatus.UNDEFINED for point in result.points
    )
    if ready and undefined:
        # Keep the calculator's point states intact; the wrapper is partial.
        status = "PARTIAL"
        reason_code = "ZERO_CUMULATIVE_VOLUME"
    elif ready:
        status = "AVAILABLE"
        reason_code = None
    else:
        reasons = tuple(
            point.value.reason.value
            for point in result.points
            if point.value.reason is not None
        )
        status = "UNAVAILABLE" if reasons else "WARMUP"
        reason_code = reasons[0] if reasons else "INSUFFICIENT_WARMUP"
    return {
        "status": status,
        "reason_code": reason_code,
        "result": _json_value(result),
    }


def _volume_profile_envelope(result: Any) -> dict[str, Any]:
    if result.status is VolumeProfileStatus.READY:
        status = "AVAILABLE"
        reason_code = None
    else:
        status = "UNAVAILABLE"
        reason_code = result.reason.value if result.reason is not None else "UNDEFINED"
    return {
        "status": status,
        "reason_code": reason_code,
        "result": _json_value(result),
    }


def _volume_confirmation_envelope(result: Any) -> dict[str, Any]:
    points = result.points
    all_insufficient_history = bool(points) and all(
        point.reason is VolumeConfirmationPointReason.INSUFFICIENT_PRIOR_CANDLES
        for point in points
    )
    if all_insufficient_history:
        status = "WARMUP"
        reason_code = "INSUFFICIENT_WARMUP"
    else:
        # Even when trailing volume points are ready, the contextual assessment
        # and comparison remain unavailable without caller-owned context.
        status = "PARTIAL"
        reason_code = (
            "ZERO_PRIOR_VOLUME_BASELINE"
            if any(
                point.reason is VolumeConfirmationPointReason.ZERO_PRIOR_VOLUME_BASELINE
                for point in points
            )
            else "CONTEXTUAL_ASSESSMENTS_NOT_CONFIGURED"
        )
    return {
        "status": status,
        "reason_code": reason_code,
        "result": _json_value(result),
    }


def _calculate_ohlcv_analysis(
    *,
    snapshot: MarketSnapshot,
    observations: tuple[MarketData, ...],
    sources: tuple[DataSourceRecord, ...],
    quality: DataQualityReport,
    regime_quality: DataQualityReportV2 | None,
    timeframe: str,
    stale: bool = False,
) -> dict[str, dict[str, Any]]:
    if quality.status is not DataQualityStatus.VALID or stale:
        reason = "STALE_FOR_SERVING_CUTOFF" if stale else "QUALITY_NOT_VALID"
        return {
            name: _unavailable_analysis(reason)
            for name in (
                "vwap",
                "volume-profile",
                "volume-confirmation",
                "price-action-support-resistance",
                "spot-market-structure",
                "market-regime",
            )
        }

    outputs: dict[str, dict[str, Any]] = {}
    try:
        metadata = _registered_metadata("vwap")
        vwap_result = calculate_vwap(
            snapshot=snapshot,
            observations=observations,
            quality=quality,
            timeframe=timeframe,
            metadata_version=metadata.metadata_version,
        )
        outputs["vwap"] = _vwap_envelope(vwap_result)
    except (ArithmeticError, ValueError):
        outputs["vwap"] = _unavailable_analysis("DETERMINISTIC_CALCULATION_FAILED")

    try:
        metadata = _registered_metadata("volume-profile")
        parameters = {item.name: item.default for item in metadata.parameters}
        if set(parameters) != {"bin-count", "value-area-percent"}:
            raise ValueError("Exact volume-profile parameters are unavailable.")
        volume_profile_result = calculate_volume_profile(
            snapshot=snapshot,
            observations=observations,
            quality=quality,
            bin_count=parameters["bin-count"],
            value_area_percent=parameters["value-area-percent"],
            timeframe=timeframe,
            metadata_version=metadata.metadata_version,
        )
        outputs["volume-profile"] = _volume_profile_envelope(volume_profile_result)
    except (ArithmeticError, ValueError):
        outputs["volume-profile"] = _unavailable_analysis(
            "DETERMINISTIC_CALCULATION_FAILED"
        )

    try:
        metadata = _registered_metadata("volume-confirmation")
        parameters = {item.name: item.default for item in metadata.parameters}
        if set(parameters) != {"lookback"}:
            raise ValueError("Exact volume-confirmation parameters are unavailable.")
        volume_confirmation_result = calculate_volume_confirmation(
            snapshot=snapshot,
            observations=observations,
            quality=quality,
            lookback=parameters["lookback"],
            timeframe=timeframe,
            metadata_version=metadata.metadata_version,
            candidate_event=None,
            policy=None,
            comparison_context=None,
        )
        outputs["volume-confirmation"] = _volume_confirmation_envelope(
            volume_confirmation_result
        )
    except (ArithmeticError, ValueError):
        outputs["volume-confirmation"] = _unavailable_analysis(
            "DETERMINISTIC_CALCULATION_FAILED"
        )

    try:
        metadata = _registered_metadata("price-action-support-resistance")
        price_action_result = calculate_spot_price_action(
            snapshot=snapshot,
            observations=observations,
            quality=quality,
            timeframe=timeframe,
            range_baseline_policy=None,
            pattern_policy=None,
            support_resistance_policy=None,
            metadata_version=metadata.metadata_version,
        )
        warmup = len(observations) < metadata.minimum_warmup_candles
        outputs["price-action-support-resistance"] = {
            "status": "WARMUP" if warmup else "PARTIAL",
            "reason_code": (
                "INSUFFICIENT_WARMUP" if warmup else "CALLER_POLICIES_NOT_SUPPLIED"
            ),
            "result": _json_value(price_action_result),
        }
    except (ArithmeticError, ValueError):
        outputs["price-action-support-resistance"] = _unavailable_analysis(
            "DETERMINISTIC_CALCULATION_FAILED"
        )

    outputs["spot-market-structure"] = _unavailable_analysis(
        "CALLER_PIVOT_AND_BREAK_POLICIES_NOT_SUPPLIED"
    )
    try:
        if regime_quality is None:
            raise DataQualityAssessmentError(
                "The bound C-003 schema 2 OHLCV assessment is unavailable."
            )
        regime_result = calculate_spot_market_regime(
            snapshot=snapshot,
            observations=observations,
            quality=regime_quality,
            timeframe=timeframe,
            sources=sources,
        )
        outputs["market-regime"] = {
            "status": "AVAILABLE",
            "reason_code": None,
            "result": _json_value(regime_result),
        }
    except SpotMarketRegimeWarmup:
        outputs["market-regime"] = _unavailable_analysis("INSUFFICIENT_WARMUP")
        outputs["market-regime"]["status"] = "WARMUP"
    except (ArithmeticError, ValueError):
        outputs["market-regime"] = _unavailable_analysis(
            "C003_V2_QUALITY_UNAVAILABLE"
            if regime_quality is None
            else "DETERMINISTIC_CALCULATION_FAILED"
        )
    return outputs


def _calculate_indicators(
    *,
    snapshot: MarketSnapshot,
    observations: tuple[MarketData, ...],
    quality: DataQualityReport,
    timeframe: str,
    stale: bool = False,
) -> dict[str, dict[str, Any]]:
    if quality.status is not DataQualityStatus.VALID or stale:
        reason = "STALE_FOR_SERVING_CUTOFF" if stale else "QUALITY_NOT_VALID"
        return {
            name: {
                "status": "UNAVAILABLE",
                "reason_code": reason,
                "result": None,
            }
            for name in (
                "ema-20",
                "ema-50",
                "ema-500",
                "atr-14",
                "bollinger-bands-20",
                "realized-volatility-20",
                "rsi-14",
                "macd-12-26-9",
                "stochastic-14-3",
                "cci-20",
            )
        }
    calculators = (
        (
            "ema-20",
            lambda: calculate_moving_average(
                snapshot=snapshot,
                observations=observations,
                quality=quality,
                kind=MovingAverageKind.EMA,
                period=20,
                timeframe=timeframe,
            ),
        ),
        (
            "ema-50",
            lambda: calculate_moving_average(
                snapshot=snapshot,
                observations=observations,
                quality=quality,
                kind=MovingAverageKind.EMA,
                period=50,
                timeframe=timeframe,
            ),
        ),
        (
            "ema-500",
            lambda: calculate_moving_average(
                snapshot=snapshot,
                observations=observations,
                quality=quality,
                kind=MovingAverageKind.EMA,
                period=500,
                timeframe=timeframe,
            ),
        ),
        (
            "atr-14",
            lambda: calculate_atr14(
                snapshot=snapshot,
                observations=observations,
                quality=quality,
                timeframe=timeframe,
            ),
        ),
        (
            "bollinger-bands-20",
            lambda: calculate_bollinger_bands(
                snapshot=snapshot,
                observations=observations,
                quality=quality,
                period=20,
                timeframe=timeframe,
            ),
        ),
        (
            "realized-volatility-20",
            lambda: calculate_realized_volatility(
                snapshot=snapshot,
                observations=observations,
                quality=quality,
                period=20,
                timeframe=timeframe,
            ),
        ),
        (
            "rsi-14",
            lambda: calculate_rsi(
                snapshot=snapshot,
                observations=observations,
                quality=quality,
                period=14,
                timeframe=timeframe,
            ),
        ),
        (
            "macd-12-26-9",
            lambda: calculate_macd(
                snapshot=snapshot,
                observations=observations,
                quality=quality,
                fast_period=12,
                slow_period=26,
                signal_period=9,
                timeframe=timeframe,
            ),
        ),
        (
            "stochastic-14-3",
            lambda: calculate_stochastic(
                snapshot=snapshot,
                observations=observations,
                quality=quality,
                k_period=14,
                d_period=3,
                timeframe=timeframe,
            ),
        ),
        (
            "cci-20",
            lambda: calculate_cci(
                snapshot=snapshot,
                observations=observations,
                quality=quality,
                period=20,
                timeframe=timeframe,
            ),
        ),
    )
    outputs: dict[str, dict[str, Any]] = {}
    for name, calculate in calculators:
        try:
            outputs[name] = _indicator_envelope(calculate())
        except (ArithmeticError, ValueError):
            outputs[name] = {
                "status": "UNAVAILABLE",
                "reason_code": "DETERMINISTIC_CALCULATION_FAILED",
                "result": None,
            }
    return outputs


def past_freshness(cutoff: datetime, last_close: datetime, seconds: int) -> bool:
    """Whether a VALID snapshot is served as STALE at ``cutoff``."""
    return cutoff - last_close > timedelta(seconds=seconds)


async def _response(**kwargs: Any) -> dict[str, Any]:
    """#669: building a response is pure CPU work (lineage, quality,
    regime and indicators over up to 501 candles: seconds). It runs in a worker
    thread so the event loop keeps serving other requests (a concurrent
    persistence used to stall behind it until its deadline). The result is
    the same dict: the builder is unchanged and the decimal context is
    carried over (``to_thread`` copies the caller's context)."""
    return await asyncio.to_thread(_build_response, **kwargs)


def _build_response(
    *,
    snapshot: MarketSnapshot,
    quality: DataQualityReport,
    observations: tuple[MarketData, ...],
    sources: tuple[DataSourceRecord, ...],
    finalized_market_data_ids: tuple[UUID, ...],
    policy: DataQualityPolicy,
    policy_sha256: str,
    timeframe: str,
    adapter_version: str,
    persisted: bool,
    freshness_cutoff: datetime,
    temporal_context: str,
    analysis_correlation_id: UUID,
    analysis_handoff: SpotRequestAnalysisHandoff | None = None,
    stored_analysis: StoredSpotAnalysis | None = None,
    analysis_unavailable_reason: str | None = None,
) -> dict[str, Any]:
    source_ids = {item.source_record_id for item in sources}
    symbol = _SYMBOLS.get(cast(Instrument, snapshot.instrument_id))
    if symbol is None or (
        not source_ids.issuperset(snapshot.source_record_ids)
        or any(item.source_record_id not in source_ids for item in observations)
    ):
        raise SpotResearchError(
            status=503,
            code="LINEAGE_UNAVAILABLE",
            title="Research evidence unavailable",
            detail="The exact source lineage could not be verified.",
        )
    candles = []
    for item in observations:
        metrics = {
            metric.metric_name: {
                "value": str(metric.value),
                "unit": metric.unit,
            }
            for metric in item.metrics
        }
        candles.append(
            {
                "market_data_id": str(item.market_data_id),
                "source_record_id": str(item.source_record_id),
                "open_time": _json_value(item.event_time),
                "close_time": _json_value(
                    item.event_time + timedelta(seconds=_TIMEFRAME_SECONDS[timeframe])
                ),
                "finalization": "FINAL",
                "metrics": metrics,
            }
        )
    last_candle_close = observations[-1].event_time + timedelta(
        seconds=_TIMEFRAME_SECONDS[timeframe]
    )
    stale = quality.status is DataQualityStatus.VALID and past_freshness(
        freshness_cutoff, last_candle_close, policy.freshness_seconds
    )
    served_status = "STALE" if stale else quality.status.value
    regime_quality: DataQualityReportV2 | None = None
    if quality.status is DataQualityStatus.VALID and not stale:
        try:
            regime_quality = assess_approved_spot_ohlcv_v2(
                snapshot,
                observations,
                sources,
                policy,
                timeframe=timeframe,
                assessed_at=quality.assessed_at,
                finalized_market_data_ids=finalized_market_data_ids,
            )
        except DataQualityAssessmentError:
            # C-003 v1 remains the public contract; C-005 fails closed if its
            # separate in-memory v2 assessment cannot be reconstructed.
            regime_quality = None
    if quality.status is not DataQualityStatus.VALID:
        analysis_fanout: dict[str, Any] = {
            "status": "UNAVAILABLE",
            "reason_code": "QUALITY_NOT_VALID",
            "correlation_id": str(analysis_correlation_id),
            "manifest": None,
            "quality_report": None,
            "evidence": (),
            "outcomes": (),
            "independence_report": None,
        }
    elif stale:
        analysis_fanout = {
            "status": "UNAVAILABLE",
            "reason_code": "STALE_FOR_SERVING_CUTOFF",
            "correlation_id": str(analysis_correlation_id),
            "manifest": None,
            "quality_report": None,
            "evidence": (),
            "outcomes": (),
            "independence_report": None,
        }
    elif analysis_handoff is not None:
        analysis_fanout = _analysis_fanout_projection(
            manifest=analysis_handoff.manifest,
            quality_report=analysis_handoff.quality_report,
            evidence=analysis_handoff.evidence,
            outcomes=_json_value(analysis_handoff.assessment.fanout.outcomes),
            independence_report=analysis_handoff.assessment.independence_report,
            correlation_id=str(analysis_handoff.assessment.fanout.correlation_id),
            partial=analysis_handoff.assessment.fanout.is_partial,
        )
    elif stored_analysis is not None:
        analysis_fanout = _analysis_fanout_projection(
            manifest=stored_analysis.manifest,
            quality_report=stored_analysis.quality_report,
            evidence=stored_analysis.evidence,
            outcomes=stored_analysis.outcomes,
            independence_report=stored_analysis.independence_report,
            correlation_id=stored_analysis.correlation_id,
            partial=any(
                item.get("status") != "COMPLETE" for item in stored_analysis.outcomes
            ),
        )
    else:
        analysis_fanout = {
            "status": "UNAVAILABLE",
            "reason_code": analysis_unavailable_reason
            or "ANALYSIS_LINEAGE_NOT_PERSISTED",
            "correlation_id": str(analysis_correlation_id),
            "manifest": None,
            "quality_report": None,
            "evidence": (),
            "outcomes": (),
            "independence_report": None,
        }
    return {
        "instrument_id": snapshot.instrument_id,
        "symbol": symbol,
        "venue_id": snapshot.venue_id,
        "timeframe": timeframe,
        "as_of": _json_value(snapshot.as_of),
        "freshness_cutoff": _json_value(freshness_cutoff),
        "temporal_context": temporal_context,
        "snapshot_id": str(snapshot.snapshot_id),
        "data_quality": {
            "report_id": str(quality.report_id),
            "status": served_status,
            "report_status": quality.status.value,
            "policy_version": policy.policy_version,
            "policy_sha256": policy_sha256,
            "comparison_assessment": "NOT_ASSESSED_SINGLE_SOURCE",
            "policy": policy_document(policy),
            "report": _json_value(quality),
        },
        "lineage": {
            "source_record_ids": [str(item) for item in snapshot.source_record_ids],
            "market_data_ids": [str(item) for item in snapshot.market_data_ids],
            "adapter_version": adapter_version,
            "sources": _json_value(sources),
        },
        "persisted": persisted,
        "candles": candles,
        "indicators": _calculate_indicators(
            snapshot=snapshot,
            observations=observations,
            quality=quality,
            timeframe=timeframe,
            stale=stale,
        ),
        "spot_analysis": _calculate_ohlcv_analysis(
            snapshot=snapshot,
            observations=observations,
            sources=sources,
            quality=quality,
            regime_quality=regime_quality,
            timeframe=timeframe,
            stale=stale,
        ),
        "analysis_fanout": analysis_fanout,
        "order_flow": {
            "status": "UNAVAILABLE",
            "reason_code": "REQUIRED_TRADE_AND_BOOK_INPUTS_NOT_AVAILABLE",
            "result": None,
        },
    }


def _analysis_fanout_projection(
    *,
    manifest: Any,
    quality_report: Any,
    evidence: Any,
    outcomes: Any,
    independence_report: Any,
    correlation_id: str,
    partial: bool,
) -> dict[str, Any]:
    ordered_evidence = tuple(sorted(evidence, key=lambda item: str(item.evidence_id)))
    return {
        "status": "PARTIAL" if partial else "AVAILABLE",
        "reason_code": None,
        "correlation_id": correlation_id,
        "manifest": {
            "contract_id": manifest.contract_id,
            "schema_version": manifest.schema_version,
            "snapshot_id": str(manifest.snapshot_id),
            "content_sha256": manifest.content_sha256,
            "record": _json_value(manifest),
        },
        "quality_report": _json_value(quality_report),
        # C-007 stores evidence references in identity order. Project both the
        # refresh handoff and durable readback in that same canonical order.
        "evidence": _json_value(ordered_evidence),
        "outcomes": _json_value(outcomes),
        "independence_report": _json_value(independence_report),
    }


def reuse_stored_candles(
    batch: ProviderBatch, stored: StoredSpotSnapshot
) -> ProviderBatch:
    """``batch`` with the stored record of every candle that did not change.

    The whole window was fetched, so a candle the exchange has corrected differs
    from its stored record and stays new. What a candle says never changes here;
    only which record says it does: its ids, and when and from which response it
    was first received.
    """
    stored_sources = {item.source_record_id: item for item in stored.sources}
    held = {item.event_time: item for item in stored.observations}
    fresh_sources = {item.source_record_id: item for item in batch.source_records}
    observations, sources = [], []
    for item in batch.market_data:
        source = fresh_sources[item.source_record_id]
        known = held.get(item.event_time)
        if known is not None:
            known_source = stored_sources[known.source_record_id]
            if (
                replace(
                    known,
                    market_data_id=item.market_data_id,
                    source_record_id=item.source_record_id,
                    ingestion_time=item.ingestion_time,
                    availability_time=item.availability_time,
                )
                == item
                and replace(
                    known_source,
                    source_record_id=source.source_record_id,
                    retrieval_time=source.retrieval_time,
                    availability_time=source.availability_time,
                    content_sha256=source.content_sha256,
                )
                == source
            ):
                # Storage writes 7.50 as 7.5. This refresh's own answer still gives
                # the numbers as received; what is stored is the same either way.
                item, source = replace(known, metrics=item.metrics), known_source
        observations.append(item)
        sources.append(source)
    return replace(
        batch,
        market_data=tuple(observations),
        source_records=tuple(sources),
        snapshots=(
            replace(
                batch.snapshots[0],
                market_data_ids=tuple(item.market_data_id for item in observations),
                source_record_ids=tuple(item.source_record_id for item in sources),
            ),
        ),
    )


def _same_quality(expected: DataQualityReport, actual: DataQualityReport) -> bool:
    return _json_value(replace(actual, report_id=expected.report_id)) == _json_value(
        expected
    )


class SpotResearchService:
    def __init__(
        self,
        *,
        provider_settings: BinanceSpotSettings | None,
        quality_policy: QualityPolicyTemplate | None,
        repository: SpotResearchRepository | None,
        spot_agent_runtime: SpotProducerRuntime | None = None,
        provider_factory: Callable[[BinanceSpotSettings], MarketDataProvider]
        | None = None,
        clock: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] | None = None,
        provider_deadline_seconds: float = 35,
        persistence_deadline_seconds: float = 15,
    ) -> None:
        self.provider_settings = provider_settings
        self.quality_policy = quality_policy
        self.repository = repository
        self.spot_agent_runtime = spot_agent_runtime
        self.provider_factory = provider_factory or BinanceSpotProvider
        self.clock = clock or (lambda: datetime.now(UTC))
        self.monotonic = monotonic or time.monotonic
        self.provider_deadline_seconds = provider_deadline_seconds
        self.persistence_deadline_seconds = persistence_deadline_seconds
        self._refresh_lock = asyncio.Lock()
        self._last_refresh_started: float | None = None

    async def refresh(
        self,
        *,
        instrument_id: str,
        body: RefreshRequest,
        correlation_id: str,
        is_disconnected: Callable[[], Awaitable[bool]],
        provider_factory: Callable[[BinanceSpotSettings], MarketDataProvider]
        | None = None,
    ) -> dict[str, Any]:
        if not _CORRELATION_ID.fullmatch(correlation_id):
            correlation_id = str(uuid4())
        repository = self.repository
        if self.provider_settings is None or repository is None:
            raise SpotResearchError(
                status=503,
                code="RESEARCH_SERVICE_UNAVAILABLE",
                title="Research service unavailable",
                detail="Local research persistence or provider configuration is unavailable.",
            )
        if self.quality_policy is None:
            raise SpotResearchError(
                status=503,
                code="OHLCV_POLICY_NOT_CONFIGURED",
                title="OHLCV quality policy unavailable",
                detail="No explicit approved OHLCV quality policy is configured.",
            )
        try:
            self.provider_settings.require_enabled()
        except ProviderError as exc:
            raise SpotResearchError(
                status=403,
                code="COLLECTION_NOT_ENABLED",
                title="Public collection is disabled",
                detail="Explicit local opt-in and terms, region, and integration reviews are required.",
            ) from exc

        slots = int(
            (body.coverage_end - body.coverage_start).total_seconds()
            / _TIMEFRAME_SECONDS[body.timeframe]
        )
        now = self.clock().astimezone(UTC)
        if (
            slots < 2
            or slots > body.limit
            or body.coverage_end > now
            or (
                # Daily and longer candles are bounded by candle count (``limit``), so
                # one refresh can hold enough history for SMA200 and EMA500.
                _TIMEFRAME_SECONDS[body.timeframe] < 86400
                and body.coverage_end - body.coverage_start > timedelta(days=90)
            )
            or body.limit > MAX_REFRESH_CANDLES
        ):
            raise SpotResearchError(
                status=422,
                code="REFRESH_RANGE_INVALID",
                title="Refresh range is invalid",
                detail="The requested closed-candle window exceeds its explicit limit.",
            )
        if self._refresh_lock.locked():
            raise SpotResearchError(
                status=429,
                code="REFRESH_ALREADY_RUNNING",
                title="Refresh is rate limited",
                detail="Only one public-data refresh may run at a time.",
            )
        async with self._refresh_lock:
            started = self.monotonic()
            if (
                self._last_refresh_started is not None
                and started - self._last_refresh_started < 1.0
            ):
                raise SpotResearchError(
                    status=429,
                    code="REFRESH_RATE_LIMITED",
                    title="Refresh is rate limited",
                    detail="Wait before requesting another public-data refresh.",
                )
            self._last_refresh_started = started
            settings = self.provider_settings
            request_settings = BinanceSpotSettings(
                enabled=settings.enabled,
                terms_review_reference=settings.terms_review_reference,
                region_review_reference=settings.region_review_reference,
                integration_evidence_reference=settings.integration_evidence_reference,
                timeframe=body.timeframe,
                rest_origin=settings.rest_origin,
                stream_origin=settings.stream_origin,
                maximum_pages=settings.maximum_pages,
                page_size=max(settings.page_size, body.limit),
                timeout_seconds=settings.timeout_seconds,
                idle_timeout_seconds=settings.idle_timeout_seconds,
            )
            request = MarketDataRequest(
                request_id=uuid4(),
                correlation_id=correlation_id,
                data_kind=ProviderDataKind.OHLCV,
                instrument_id=instrument_id,
                venue_id="BINANCE-SPOT",
                requested_at=now,
                as_of=now,
                maximum_records=body.limit,
                range_start=body.coverage_start,
                range_end=body.coverage_end,
            )
            provider = (provider_factory or self.provider_factory)(request_settings)
            _log_refresh_lifecycle(
                event="provider_fetch_started",
                correlation_id=correlation_id,
                instrument_id=instrument_id,
                timeframe=body.timeframe,
                limit=body.limit,
                status="STARTED",
            )
            provider_started = time.monotonic()
            try:
                batch = await self._fetch_cancellable(
                    provider, request, is_disconnected=is_disconnected
                )
            except asyncio.CancelledError:
                _log_refresh_lifecycle(
                    event="provider_fetch_terminal",
                    correlation_id=correlation_id,
                    instrument_id=instrument_id,
                    timeframe=body.timeframe,
                    limit=body.limit,
                    status="CANCELLED",
                    duration_ms=round((time.monotonic() - provider_started) * 1000, 2),
                    error_code="REQUEST_CANCELLED",
                )
                raise
            except SpotResearchError as exc:
                if exc.code == "PROVIDER_REQUEST_TIMEOUT":
                    _log_refresh_lifecycle(
                        event="provider_fetch_terminal",
                        correlation_id=correlation_id,
                        instrument_id=instrument_id,
                        timeframe=body.timeframe,
                        limit=body.limit,
                        status="TIMED_OUT",
                        duration_ms=round(
                            (time.monotonic() - provider_started) * 1000, 2
                        ),
                        error_code=exc.code,
                    )
                raise
            if (
                batch.request_id != request.request_id
                or batch.status.value != "COMPLETE"
                or batch.warnings
                or len(batch.snapshots) != 1
                or batch.snapshots[0].instrument_id != instrument_id
                or batch.snapshots[0].venue_id != "BINANCE-SPOT"
                or len(batch.market_data) > body.limit
            ):
                raise SpotResearchError(
                    status=502,
                    code="PROVIDER_BATCH_REJECTED",
                    title="Provider response rejected",
                    detail="The complete, bounded Spot response did not meet the accepted adapter contract.",
                )
            if provider_factory is None and body.timeframe in REUSED_TIMEFRAMES:
                batch = await self._with_stored_candles(batch, body.timeframe)
            snapshot = batch.snapshots[0]
            policy = self.quality_policy.for_request(
                instrument_id=instrument_id,
                timeframe=body.timeframe,
                cutoff=snapshot.as_of,
                coverage_start=body.coverage_start,
                coverage_end=body.coverage_end,
            )
            try:
                validate_approved_quality_policy(policy, timeframe=body.timeframe)
            except SpotResearchStoreError as exc:
                raise SpotResearchError(
                    status=503,
                    code="OHLCV_POLICY_INVALID",
                    title="OHLCV quality policy unavailable",
                    detail="The resolved quality policy does not match the approved immutable profile.",
                ) from exc
            try:
                quality = assess_complete_binance_spot_batch(
                    batch,
                    policy,
                    assessed_at=max(self.clock().astimezone(UTC), snapshot.as_of),
                )
            except DataQualityAssessmentError as exc:
                raise SpotResearchError(
                    status=422,
                    code="OHLCV_QUALITY_UNAVAILABLE",
                    title="OHLCV quality is unavailable",
                    detail="The response does not support a complete, measurable quality assessment.",
                ) from exc
            digest = policy_digest(policy_document(policy))
            persisted = quality.status is DataQualityStatus.VALID
            if persisted:
                try:
                    persistence_started = time.monotonic()
                    _log_refresh_lifecycle(
                        event="persistence_started",
                        correlation_id=correlation_id,
                        instrument_id=instrument_id,
                        timeframe=body.timeframe,
                        limit=body.limit,
                        status="STARTED",
                    )
                    await _await_cancellable(
                        asyncio.create_task(
                            repository.persist(
                                batch=batch,
                                quality=quality,
                                policy=policy,
                                timeframe=body.timeframe,
                            )
                        ),
                        is_disconnected=is_disconnected,
                        timeout_seconds=self.persistence_deadline_seconds,
                        timeout_status=503,
                        timeout_code="RESEARCH_PERSISTENCE_TIMEOUT",
                        timeout_title="Research persistence timed out",
                        timeout_detail="The accepted snapshot could not be persisted before its deadline.",
                    )
                except asyncio.CancelledError:
                    _log_refresh_lifecycle(
                        event="persistence_terminal",
                        correlation_id=correlation_id,
                        instrument_id=instrument_id,
                        timeframe=body.timeframe,
                        limit=body.limit,
                        status="CANCELLED",
                        duration_ms=round(
                            (time.monotonic() - persistence_started) * 1000, 2
                        ),
                        error_code="REQUEST_CANCELLED",
                    )
                    raise
                except SpotResearchError as exc:
                    _log_refresh_lifecycle(
                        event="persistence_terminal",
                        correlation_id=correlation_id,
                        instrument_id=instrument_id,
                        timeframe=body.timeframe,
                        limit=body.limit,
                        status="FAILED",
                        duration_ms=round(
                            (time.monotonic() - persistence_started) * 1000, 2
                        ),
                        error_code=exc.code,
                    )
                    raise
                except Exception as exc:
                    _log_refresh_lifecycle(
                        event="persistence_terminal",
                        correlation_id=correlation_id,
                        instrument_id=instrument_id,
                        timeframe=body.timeframe,
                        limit=body.limit,
                        status="FAILED",
                        duration_ms=round(
                            (time.monotonic() - persistence_started) * 1000, 2
                        ),
                        error_code="RESEARCH_PERSISTENCE_FAILED",
                    )
                    raise SpotResearchError(
                        status=503,
                        code="RESEARCH_PERSISTENCE_FAILED",
                        title="Research snapshot was not persisted",
                        detail="The accepted market snapshot could not be durably stored.",
                    ) from exc
                else:
                    _log_refresh_lifecycle(
                        event="persistence_terminal",
                        correlation_id=correlation_id,
                        instrument_id=instrument_id,
                        timeframe=body.timeframe,
                        limit=body.limit,
                        status="SUCCEEDED",
                        duration_ms=round(
                            (time.monotonic() - persistence_started) * 1000, 2
                        ),
                    )
            analysis_correlation_id = uuid5(
                UUID("8e306d9a-6c92-589c-b025-35a8cc7ce39f"), correlation_id
            )
            analysis_handoff: SpotRequestAnalysisHandoff | None = None
            analysis_unavailable_reason: str | None = None
            if persisted:
                handoff = await run_spot_analysis_request_handoff(
                    snapshot=snapshot,
                    quality_v1=quality,
                    observations=batch.market_data,
                    sources=batch.source_records,
                    policy=policy,
                    timeframe=body.timeframe,
                    now=self.clock().astimezone(UTC),
                    correlation_id=analysis_correlation_id,
                )
                if isinstance(handoff, SpotRequestAnalysisUnavailable):
                    analysis_unavailable_reason = handoff.reason_code
                else:
                    trace_id = uuid5(
                        UUID("8e306d9a-6c92-589c-b025-35a8cc7ce39f"),
                        f"trace:{analysis_correlation_id}",
                    )
                    try:
                        runtime_deadline = (
                            self.spot_agent_runtime.provider_deadline_seconds + 2
                            if self.spot_agent_runtime is not None
                            else 1
                        )
                        produced = await _await_cancellable(
                            asyncio.create_task(
                                produce_spot_agent_handoff(
                                    handoff=handoff,
                                    snapshot=snapshot,
                                    quality_report=handoff.quality_report,
                                    observations=batch.market_data,
                                    sources=batch.source_records,
                                    correlation_id=analysis_correlation_id,
                                    trace_id=trace_id,
                                    now=self.clock().astimezone(UTC),
                                    runtime=self.spot_agent_runtime,
                                    reserve_request=lambda request_sha256, request_document, request_snapshot_id: (
                                        repository.reserve_producer_request(
                                            request_sha256=request_sha256,
                                            request_document=request_document,
                                            snapshot_id=request_snapshot_id,
                                        )
                                    ),
                                    fail_request=lambda request_sha256: (
                                        repository.fail_producer_request(
                                            request_sha256=request_sha256
                                        )
                                    ),
                                )
                            ),
                            is_disconnected=is_disconnected,
                            timeout_seconds=min(60, runtime_deadline),
                            timeout_status=504,
                            timeout_code="ANALYSIS_PROVIDER_TIMEOUT",
                            timeout_title="Spot analysis provider timed out",
                            timeout_detail="The bounded analysis provider did not finish before its deadline.",
                        )
                    except asyncio.CancelledError:
                        raise
                    except SpotResearchError as exc:
                        if exc.code == "ANALYSIS_PROVIDER_TIMEOUT":
                            analysis_unavailable_reason = exc.code
                        else:
                            raise
                    except Exception:
                        analysis_unavailable_reason = "ANALYSIS_HANDOFF_UNAVAILABLE"
                    else:
                        if isinstance(produced, SpotProducerUnavailable):
                            analysis_unavailable_reason = produced.reason_code
                        elif produced.is_replay:
                            analysis_handoff = handoff
                        else:
                            try:
                                await _await_cancellable(
                                    asyncio.create_task(
                                        repository.persist_analysis(
                                            snapshot_id=str(snapshot.snapshot_id),
                                            handoff=handoff,
                                            producer_handoff=produced,
                                            request_sha256=produced.request_sha256,
                                            request_document=produced.request_document,
                                        )
                                    ),
                                    is_disconnected=is_disconnected,
                                    timeout_seconds=self.persistence_deadline_seconds,
                                    timeout_status=503,
                                    timeout_code="ANALYSIS_PERSISTENCE_TIMEOUT",
                                    timeout_title="Analysis persistence timed out",
                                    timeout_detail="The complete validated handoff missed its persistence deadline.",
                                )
                            except asyncio.CancelledError:
                                raise
                            except SpotResearchError as exc:
                                if exc.code == "ANALYSIS_PERSISTENCE_TIMEOUT":
                                    analysis_unavailable_reason = exc.code
                                else:
                                    try:
                                        await repository.fail_producer_request(
                                            request_sha256=produced.request_sha256
                                        )
                                    except Exception:
                                        pass
                                    analysis_unavailable_reason = (
                                        "ANALYSIS_PERSISTENCE_UNAVAILABLE"
                                    )
                            except Exception:
                                try:
                                    await repository.fail_producer_request(
                                        request_sha256=produced.request_sha256
                                    )
                                except Exception:
                                    pass
                                analysis_unavailable_reason = (
                                    "ANALYSIS_PERSISTENCE_UNAVAILABLE"
                                )
                            else:
                                analysis_handoff = handoff
            response = await _response(
                # Request correlation text is normalized into a UUID for C-093
                # without changing the existing HTTP correlation contract.
                snapshot=snapshot,
                quality=quality,
                observations=batch.market_data,
                sources=batch.source_records,
                finalized_market_data_ids=tuple(
                    item.market_data_id for item in batch.market_data
                ),
                policy=policy,
                policy_sha256=digest,
                timeframe=body.timeframe,
                adapter_version="binance-spot-adapter-v1",
                persisted=persisted,
                freshness_cutoff=self.clock().astimezone(UTC),
                temporal_context="CURRENT",
                analysis_correlation_id=analysis_correlation_id,
                analysis_handoff=analysis_handoff,
                analysis_unavailable_reason=analysis_unavailable_reason,
            )
            response["request_started_at"] = _json_value(now)
            return response

    async def _with_stored_candles(
        self, batch: ProviderBatch, timeframe: str
    ) -> ProviderBatch:
        """E14 (#516): store only the candles the latest snapshot does not hold.

        Saves space only. Without a stored snapshot that verifies in time, the
        complete fetched batch is stored, as before.
        """
        assert self.repository is not None
        try:
            stored = await asyncio.wait_for(
                self.repository.read_latest(
                    instrument_id=batch.snapshots[0].instrument_id,
                    timeframe=timeframe,
                    as_of=None,
                    maximum_candles=MAX_READ_CANDLES,
                ),
                self.persistence_deadline_seconds,
            )
            return reuse_stored_candles(batch, stored)
        except SpotResearchSnapshotNotFound:
            return batch
        except Exception as exc:  # noqa: BLE001 - the fetched batch is complete
            _LOG.warning(
                "stored_candles_not_reused %s %s %s",
                batch.snapshots[0].instrument_id,
                timeframe,
                type(exc).__name__,
            )
            return batch

    async def _fetch_cancellable(
        self,
        provider: MarketDataProvider,
        request: MarketDataRequest,
        *,
        is_disconnected: Callable[[], Awaitable[bool]],
    ) -> ProviderBatch:
        fetch = asyncio.create_task(provider.fetch(request))
        try:
            return await _await_cancellable(
                fetch,
                is_disconnected=is_disconnected,
                timeout_seconds=self.provider_deadline_seconds,
                timeout_status=504,
                timeout_code="PROVIDER_REQUEST_TIMEOUT",
                timeout_title="Provider request timed out",
                timeout_detail="The bounded public-data refresh exceeded its request deadline.",
            )
        except ProviderError as exc:
            status = (
                429
                if exc.code.value == "RATE_LIMITED"
                else 403
                if exc.code.value == "LICENSING_RESTRICTED"
                else 422
                if exc.code.value == "INVALID_REQUEST"
                else 502
            )
            raise SpotResearchError(
                status=status,
                code=f"PROVIDER_{exc.code.value}",
                title="Public market-data request failed",
                detail=exc.detail,
            ) from exc
        except Exception as exc:
            if isinstance(exc, (SpotResearchError, asyncio.CancelledError)):
                raise
            raise SpotResearchError(
                status=502,
                code="PROVIDER_REQUEST_FAILED",
                title="Public market-data request failed",
                detail="The bounded public-data refresh could not be completed.",
            ) from exc

    async def read(
        self,
        *,
        instrument_id: str,
        timeframe: str,
        as_of: datetime | None,
        limit: int,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        if as_of is not None and (as_of.tzinfo is None or as_of.utcoffset() is None):
            raise SpotResearchError(
                status=422,
                code="SPOT_SELECTOR_INVALID",
                title="Snapshot selector is invalid",
                detail="The as_of cutoff must include an explicit timezone.",
            )
        now = self.clock().astimezone(UTC)
        freshness_cutoff = as_of.astimezone(UTC) if as_of is not None else now
        if freshness_cutoff > now:
            raise SpotResearchError(
                status=422,
                code="SPOT_SELECTOR_INVALID",
                title="Snapshot selector is invalid",
                detail="The as_of cutoff cannot be in the future.",
            )
        if self.repository is None:
            raise SpotResearchError(
                status=503,
                code="RESEARCH_PERSISTENCE_UNAVAILABLE",
                title="Research persistence unavailable",
                detail="Local Spot research storage is not configured.",
            )
        try:
            stored = await self.repository.read_latest(
                instrument_id=instrument_id,
                timeframe=timeframe,
                as_of=as_of,
                # Load the whole selected snapshot (bounded by MAX_READ_CANDLES)
                # so its lineage and indicators are verified in full; the
                # response is then trimmed to the most recent ``limit`` candles.
                maximum_candles=MAX_READ_CANDLES,
            )
        except SpotResearchSnapshotNotFound as exc:
            raise SpotResearchError(
                status=404,
                code="SPOT_SNAPSHOT_NOT_FOUND",
                title="Spot snapshot not found",
                detail="No accepted snapshot matches the requested symbol, timeframe, and cutoff.",
            ) from exc
        except SpotResearchStoreError as exc:
            code = (
                "SPOT_CANDLE_LIMIT_EXCEEDED"
                if "limit" in str(exc).lower()
                else "SPOT_SNAPSHOT_UNAVAILABLE"
            )
            raise SpotResearchError(
                status=422 if code.endswith("LIMIT_EXCEEDED") else 503,
                code=code,
                title="Spot snapshot unavailable",
                detail=str(exc),
            ) from exc
        self._verify_stored(stored, instrument_id, timeframe)
        response = await _response(
            snapshot=stored.snapshot,
            quality=stored.quality,
            observations=stored.observations,
            sources=stored.sources,
            finalized_market_data_ids=tuple(
                item.market_data_id for item in stored.observations
            ),
            policy=stored.policy,
            policy_sha256=stored.policy_sha256,
            timeframe=stored.timeframe,
            adapter_version=stored.adapter_version,
            persisted=True,
            freshness_cutoff=freshness_cutoff,
            temporal_context=(
                "HISTORICAL"
                if as_of is not None and freshness_cutoff < now
                else "CURRENT"
            ),
            analysis_correlation_id=uuid5(
                UUID("8e306d9a-6c92-589c-b025-35a8cc7ce39f"),
                correlation_id or str(uuid4()),
            ),
            stored_analysis=stored.analysis,
            analysis_unavailable_reason=(
                None
                if stored.analysis is not None
                else stored.analysis_unavailable_reason
                or "ANALYSIS_LINEAGE_NOT_PERSISTED"
            ),
        )
        response["requested_as_of"] = _json_value(as_of) if as_of is not None else None
        return served_window(response, limit)

    @staticmethod
    def _verify_stored(
        stored: StoredSpotSnapshot, instrument_id: str, timeframe: str
    ) -> None:
        if (
            stored.snapshot.instrument_id != instrument_id
            or stored.timeframe != timeframe
            or stored.policy.interval_seconds != _TIMEFRAME_SECONDS[timeframe]
            or stored.policy.instrument_id != instrument_id
            or stored.policy.venue_id != stored.snapshot.venue_id
            or stored.policy.required_data_cutoff != stored.snapshot.as_of
            or not validate_approved_quality_policy(
                stored.policy, timeframe=timeframe, raise_on_error=False
            )
            or stored.quality.status is not DataQualityStatus.VALID
            or stored.quality.snapshot_id != stored.snapshot.snapshot_id
            or stored.quality.required_data_cutoff != stored.snapshot.as_of
            or stored.adapter_version != "binance-spot-adapter-v1"
            or tuple(item.market_data_id for item in stored.observations)
            != stored.snapshot.market_data_ids
            or tuple(item.source_record_id for item in stored.sources)
            != stored.snapshot.source_record_ids
            or any(
                source.provider_id != "binance-spot-public"
                or source.adapter_version != stored.adapter_version
                for source in stored.sources
            )
        ):
            raise SpotResearchError(
                status=503,
                code="SPOT_SNAPSHOT_PROVENANCE_INVALID",
                title="Spot snapshot provenance unavailable",
                detail="Stored snapshot metadata does not match its exact canonical lineage.",
            )
        try:
            recalculated = assess_data_quality(
                stored.snapshot,
                stored.observations,
                stored.sources,
                stored.policy,
                assessed_at=stored.quality.assessed_at,
                finalized_market_data_ids=tuple(
                    item.market_data_id for item in stored.observations
                ),
            )
        except DataQualityAssessmentError as exc:
            raise SpotResearchError(
                status=503,
                code="SPOT_QUALITY_REVALIDATION_FAILED",
                title="Stored data quality could not be verified",
                detail="The stored policy and evidence cannot reproduce the quality report.",
            ) from exc
        if not _same_quality(stored.quality, recalculated):
            raise SpotResearchError(
                status=503,
                code="SPOT_QUALITY_REVALIDATION_FAILED",
                title="Stored data quality could not be verified",
                detail="The stored report differs from deterministic policy revalidation.",
            )


def create_research_router() -> APIRouter:
    router = APIRouter(prefix="/api/research/spot", tags=["spot-research"])

    @router.get("/symbols", response_model=SpotSymbolsResponse)
    async def get_symbols(
        include: Literal["approved", "all"] = Query(default="approved"),
    ) -> SpotSymbolsResponse:
        # EX1: the default stays the five APPROVED pairs, so existing desk
        # pickers never show a research coin without its status badge;
        # ``include=all`` adds the RESEARCH symbols with ``status``.
        return SpotSymbolsResponse(
            instruments=tuple(
                SpotSymbolView(
                    instrument_id=instrument,
                    symbol=symbol,
                    venue_id="BINANCE-SPOT",
                    eligibility="CHECKED_ON_EACH_REFRESH",
                    status=BY_INSTRUMENT[instrument].status,
                )
                for instrument, symbol in _SYMBOLS.items()
                if include == "all" or BY_INSTRUMENT[instrument].status == "APPROVED"
            ),
            provider="binance-spot-public",
            redistribution="NOT_AUTHORIZED",
        )

    @router.post("/{instrument_id}/refresh", response_model=SpotResearchResponse)
    async def refresh(
        instrument_id: Instrument,
        body: RefreshRequest,
        request: Request,
    ) -> dict[str, Any]:
        service: SpotResearchService = request.app.state.spot_research_service
        correlation_id = request.state.correlation_id
        started = time.monotonic()
        _log_refresh_lifecycle(
            event="refresh_request_received",
            correlation_id=correlation_id,
            instrument_id=instrument_id,
            timeframe=body.timeframe,
            limit=body.limit,
            status="STARTED",
        )
        try:
            response = await service.refresh(
                instrument_id=instrument_id,
                body=body,
                correlation_id=correlation_id,
                is_disconnected=request.is_disconnected,
            )
        except SpotResearchError as exc:
            _log_refresh_lifecycle(
                event="refresh_request_terminal",
                correlation_id=correlation_id,
                instrument_id=instrument_id,
                timeframe=body.timeframe,
                limit=body.limit,
                status="FAILED",
                duration_ms=round((time.monotonic() - started) * 1000, 2),
                error_code=exc.code,
            )
            raise
        except asyncio.CancelledError:
            _log_refresh_lifecycle(
                event="refresh_request_terminal",
                correlation_id=correlation_id,
                instrument_id=instrument_id,
                timeframe=body.timeframe,
                limit=body.limit,
                status="CANCELLED",
                duration_ms=round((time.monotonic() - started) * 1000, 2),
                error_code="REQUEST_CANCELLED",
            )
            raise
        _log_refresh_lifecycle(
            event="refresh_request_terminal",
            correlation_id=correlation_id,
            instrument_id=instrument_id,
            timeframe=body.timeframe,
            limit=body.limit,
            status="SUCCEEDED",
            duration_ms=round((time.monotonic() - started) * 1000, 2),
        )
        return response

    @router.get("/{instrument_id}/candles", response_model=SpotResearchResponse)
    async def read_candles(
        instrument_id: Instrument,
        request: Request,
        timeframe: Timeframe,
        limit: int = Query(ge=2, le=MAX_READ_CANDLES),
        as_of: datetime | None = None,
    ) -> dict[str, Any]:
        service: SpotResearchService = request.app.state.spot_research_service
        return await service.read(
            instrument_id=instrument_id,
            timeframe=timeframe,
            as_of=as_of,
            limit=limit,
            correlation_id=request.state.correlation_id,
        )

    @router.get("/{instrument_id}/strategy-markers")
    async def read_strategy_markers(
        instrument_id: Instrument,
        request: Request,
        timeframe: Timeframe,
        limit: int = Query(ge=2, le=MAX_READ_CANDLES),
        as_of: datetime | None = None,
        account_size: Decimal | None = Query(default=None, gt=0),
        risk_pct: Decimal | None = Query(default=None, gt=0, le=100),
        strategy: str | None = Query(default=None, max_length=64),
        version: int | None = Query(default=None, ge=1),
    ) -> dict[str, Any]:
        if strategy is None or version is None:
            raise SpotResearchError(
                status=422,
                code="STRATEGY_REQUIRED",
                title="Strategy markers unavailable",
                detail="Name the strategy and version (strategy=...&version=...); "
                "markers never fall back to a default strategy.",
            )
        try:
            registered = registered_marker_strategy(strategy, version)
        except ValueError as exc:
            raise SpotResearchError(
                status=422,
                code="STRATEGY_NOT_REGISTERED",
                title="Strategy markers unavailable",
                detail=str(exc),
            ) from exc
        service: SpotResearchService = request.app.state.spot_research_service
        # Replay over the whole snapshot so the indicator parity check compares
        # like with like, then keep the markers inside the requested window.
        served = await service.read(
            instrument_id=instrument_id,
            timeframe=timeframe,
            as_of=as_of,
            limit=MAX_READ_CANDLES,
            correlation_id=request.state.correlation_id,
        )
        response = strategy_markers_response(
            served,
            account_size=account_size,
            risk_pct=risk_pct,
            registered=registered,
        )
        window = served_window({"candles": served["candles"], "indicators": {}}, limit)[
            "served_window"
        ]
        start = _parse_utc(window["first_open_time"])
        response["markers"] = [
            item
            for item in response["markers"]
            if _parse_utc(item["time"]["value"]) >= start
        ]
        response["served_window"] = {
            **window,
            "indicator_scope": "WHOLE_SNAPSHOT",
            "analysis_scope": "WHOLE_SNAPSHOT",
        }
        response["study_verdict"] = await recorded_study_verdict(
            getattr(request.app.state, "forward_service", None), registered[0]
        )
        return response

    return router


async def recorded_study_verdict(
    forward: Any, strategy: MarkerStrategy
) -> dict[str, Any]:
    """The latest imported study verdict for this exact strategy version.

    Matched by the strategy's content digest, so a verdict never carries over
    to another version. ``NO_RESULT_RECORDED`` when no report was imported;
    ``UNAVAILABLE`` (with reason) when the verdict store cannot be read.
    """
    if forward is None:
        return {
            "status": "UNAVAILABLE",
            "reason": "The study verdict store is not configured for this API.",
        }
    try:
        record = await forward.latest_verdict(strategy.content_sha256)
    except Exception:
        return {
            "status": "UNAVAILABLE",
            "reason": "The study verdict store could not be read.",
        }
    if (
        record is None
        or record.strategy_id != strategy.strategy_id
        or record.strategy_version != str(strategy.version)
    ):
        return {
            "status": "NO_RESULT_RECORDED",
            "reason": "No study report has been imported for this exact "
            "strategy version.",
        }
    return {
        "status": record.verdict_status,
        "reasons": list(record.verdict_reasons),
        "verdict_id": str(record.verdict_id),
        "strategy_sha256": record.strategy_sha256,
        "protocol_id": record.protocol_id,
        "protocol_version": record.protocol_version,
        "report_sha256": record.report_sha256,
        "report_created_at": record.report_created_at.isoformat().replace(
            "+00:00", "Z"
        ),
        "recorded_at": record.recorded_at.isoformat().replace("+00:00", "Z"),
    }


def strategy_markers_response(
    served: Mapping[str, Any],
    *,
    account_size: Decimal | None,
    risk_pct: Decimal | None,
    registered: tuple[MarkerStrategy, str | None],
) -> dict[str, Any]:
    """Replay a registered strategy over one served, verified snapshot."""
    strategy, required_timeframe = registered
    candles = tuple(
        ResearchCandle(
            open_time=datetime.fromisoformat(item["open_time"].replace("Z", "+00:00")),
            open=Decimal(item["metrics"]["open"]["value"]),
            high=Decimal(item["metrics"]["high"]["value"]),
            low=Decimal(item["metrics"]["low"]["value"]),
            close=Decimal(item["metrics"]["close"]["value"]),
            volume=Decimal(item["metrics"]["volume"]["value"]),
        )
        for item in served["candles"]
    )
    try:
        markers = build_strategy_markers(
            candles=candles,
            data_quality_status=served["data_quality"]["status"],
            indicators=served["indicators"],
            account_size=account_size,
            risk_pct=risk_pct,
            strategy=strategy,
            timeframe=served["timeframe"],
            required_timeframe=required_timeframe,
        )
    except (ArithmeticError, ValueError) as exc:
        raise SpotResearchError(
            status=422,
            code="STRATEGY_MARKERS_INVALID_INPUT",
            title="Strategy markers unavailable",
            detail=str(exc),
        ) from exc
    return {
        "instrument_id": served["instrument_id"],
        "symbol": served["symbol"],
        "timeframe": served["timeframe"],
        "as_of": served["as_of"],
        "snapshot_id": served["snapshot_id"],
        "data_quality_status": served["data_quality"]["status"],
        "quality_report_id": served["data_quality"]["report_id"],
        **markers,
    }


def _parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def served_window(response: dict[str, Any], limit: int) -> dict[str, Any]:
    """Trim a served snapshot to its most recent ``limit`` closed candles.

    The snapshot id, quality report and lineage stay those of the whole stored
    snapshot. Indicators are calculated over the whole snapshot (the registered
    calculators require its exact candle set) and their per-candle points are
    sliced to the same window, so each served point keeps its full-history
    warm-up. Snapshot-level analysis (VWAP, volume profile, price action,
    regime) still covers the whole snapshot, as ``served_window`` states.
    """
    candles = response["candles"]
    stored = len(candles)
    served = min(limit, stored)
    if served < stored:
        response["candles"] = candles[stored - served :]
        for envelope in response["indicators"].values():
            result = envelope.get("result")
            points = result.get("points") if isinstance(result, dict) else None
            if isinstance(points, list):
                if len(points) != stored:
                    raise SpotResearchError(
                        status=503,
                        code="SPOT_INDICATOR_ALIGNMENT_UNAVAILABLE",
                        title="Spot snapshot unavailable",
                        detail="Indicator points do not align with the snapshot.",
                    )
                result["points"] = points[stored - served :]
    response["served_window"] = {
        "requested_limit": limit,
        "stored_candle_count": stored,
        "served_candle_count": served,
        "first_open_time": response["candles"][0]["open_time"],
        "last_open_time": response["candles"][-1]["open_time"],
        "indicator_scope": "WHOLE_SNAPSHOT_SLICED_TO_WINDOW",
        "analysis_scope": "WHOLE_SNAPSHOT",
    }
    return response


def install_research_routes(app: FastAPI) -> None:
    app.include_router(create_research_router())
