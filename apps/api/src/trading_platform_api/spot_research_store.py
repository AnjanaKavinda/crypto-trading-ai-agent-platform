"""Local Spot-research read-model metadata and exact lineage resolution."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from typing import Any, cast
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    String,
    Table,
    Text,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession

from trading_platform_api.analysis.contracts import (
    AnalyticalUncertainty,
    AssessmentStatus,
    MarketRegime,
    TechnicalAssessment,
)
from trading_platform_api.analysis.spot_meta_analysis import AgentIndependenceReport
from trading_platform_api.analysis.versioned_contracts import EvidenceItemV2
from trading_platform_api.analysis.versioned_contracts_v4 import (
    AnalysisSnapshotV4,
    ConflictAssessmentV3,
    ConfluenceAssessmentV3,
)
from trading_platform_api.analysis.versioned_contracts_v5 import MarketContextV5
from trading_platform_api.contracts.serialization import (
    canonical_json_dumps,
    canonical_sha256,
)
from trading_platform_api.lineage.archive_storage import ImmutableObjectStore
from trading_platform_api.lineage.codec import LineageError, LineageKey, decode_value
from trading_platform_api.lineage.store import (
    SqlAlchemyLineageStore,
    append_validated_market_snapshot,
)
from trading_platform_api.lineage.tables import (
    metadata,
    records,
    spot_producer_request_reservations,
)
from trading_platform_api.market_data.contracts import (
    DataQualityReport,
    DataQualityReportV2,
    DataQualityStatus,
    DataSourceRecord,
    MarketData,
    MarketSnapshot,
)
from trading_platform_api.market_data.providers import ProviderBatch, ProviderDataKind
from trading_platform_api.market_data.quality import DataQualityPolicy, MetricBound
from trading_platform_api.orchestration.spot_agent_producer import (
    CompletedSpotAgentHandoff,
    ProducerReservation,
)
from trading_platform_api.orchestration.spot_analysis_fanout import (
    SUPPORTED_SPOT_FINDING_DOMAINS,
    SpotAnalysisFanoutAssessment,
    SpotAnalysisFanoutResult,
    SpotAnalysisTaskOutcome,
    SpotAnalysisTaskReason,
    SpotAnalysisTaskStatus,
)
from trading_platform_api.orchestration.spot_request_handoff import (
    SpotRequestAnalysisHandoff,
)
from trading_platform_api.persistence.session import transactional_session
from trading_platform_api.spot_symbols import ALL_INSTRUMENTS, sql_instrument_list
from trading_platform_api.timeframes import SPOT_TIMEFRAME_SECONDS, SPOT_TIMEFRAMES

MAX_READ_CANDLES = 501
MAX_SNAPSHOT_WINDOWS = 5000
APPROVED_POLICY_VERSION = "personal-binance-spot-ohlcv-v1"
SUPPORTED_INSTRUMENTS = ALL_INSTRUMENTS
SUPPORTED_TIMEFRAMES = frozenset(SPOT_TIMEFRAMES)


def _freeze_json_sequences(value: object) -> object:
    """Restore canonical tuple sequences after parsing persisted JSON arrays."""
    if type(value) is list:
        return tuple(_freeze_json_sequences(item) for item in value)
    if type(value) is dict:
        return {key: _freeze_json_sequences(item) for key, item in value.items()}
    return value


spot_research_snapshots = Table(
    "spot_research_snapshots",
    metadata,
    Column("snapshot_id", String(36), primary_key=True),
    Column("snapshot_contract_id", String(5), nullable=False),
    Column("snapshot_version", String(512), nullable=False),
    Column("report_id", String(36), nullable=False, unique=True),
    Column("report_contract_id", String(5), nullable=False),
    Column("report_version", String(512), nullable=False),
    Column("instrument_id", String(64), nullable=False),
    Column("venue_id", String(64), nullable=False),
    Column("timeframe", String(8), nullable=False),
    Column("as_of", DateTime(timezone=True), nullable=False),
    Column("candle_count", Integer, nullable=False),
    Column("adapter_version", String(128), nullable=False),
    Column("provider_batch_status", String(16), nullable=False),
    Column("warning_count", Integer, nullable=False),
    Column("policy_version", String(128), nullable=False),
    Column("policy_sha256", String(64), nullable=False),
    Column("policy_document", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint(
        f"instrument_id IN ({sql_instrument_list()})",
        name="ck_spot_research_instrument",
    ),
    CheckConstraint(
        "venue_id = 'BINANCE-SPOT'",
        name="ck_spot_research_venue",
    ),
    CheckConstraint(
        "timeframe IN ('1m','3m','5m','15m','30m','1h','2h','4h','6h','8h','12h',"
        "'1d','3d','1w')",
        name="ck_spot_research_timeframe",
    ),
    CheckConstraint(
        f"candle_count >= 2 AND candle_count <= {MAX_READ_CANDLES}",
        name="ck_spot_research_candle_count",
    ),
    CheckConstraint(
        "adapter_version = 'binance-spot-adapter-v1'",
        name="ck_spot_research_adapter",
    ),
    CheckConstraint(
        "snapshot_contract_id = 'C-002' AND snapshot_version = '1' "
        "AND report_contract_id = 'C-003' AND report_version = '1'",
        name="ck_spot_research_contract_versions",
    ),
    CheckConstraint(
        "provider_batch_status = 'COMPLETE' AND warning_count = 0",
        name="ck_spot_research_complete_batch",
    ),
    CheckConstraint(
        "policy_version = 'personal-binance-spot-ohlcv-v1' "
        "AND policy_sha256 ~ '^[0-9a-f]{64}$'",
        name="ck_spot_research_policy_identity",
    ),
    ForeignKeyConstraint(
        ["snapshot_contract_id", "snapshot_id", "snapshot_version"],
        [records.c.contract_id, records.c.record_id, records.c.version],
        name="fk_spot_research_snapshot_lineage",
        ondelete="RESTRICT",
    ),
    ForeignKeyConstraint(
        ["report_contract_id", "report_id", "report_version"],
        [records.c.contract_id, records.c.record_id, records.c.version],
        name="fk_spot_research_report_lineage",
        ondelete="RESTRICT",
    ),
)

spot_research_analysis = Table(
    "spot_research_analysis",
    metadata,
    Column("snapshot_id", String(36), primary_key=True),
    Column("quality_contract_id", String(5), nullable=False),
    Column("quality_report_id", String(512), nullable=False),
    Column("quality_version", String(512), nullable=False),
    Column("regime_contract_id", String(5), nullable=False),
    Column("regime_id", String(512), nullable=False),
    Column("regime_version", String(512), nullable=False),
    Column("manifest_contract_id", String(5), nullable=False),
    Column("manifest_id", String(512), nullable=False),
    Column("manifest_version", String(512), nullable=False),
    Column("independence_contract_id", String(5), nullable=False),
    Column("independence_report_id", String(512), nullable=False),
    Column("independence_version", String(512), nullable=False),
    Column("correlation_id", String(36), nullable=False),
    Column("fanout_document", Text, nullable=False),
    Column("fanout_sha256", String(64), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint(
        "quality_contract_id = 'C-003' AND quality_version = '2'",
        name="ck_spot_analysis_quality_version",
    ),
    CheckConstraint(
        "regime_contract_id = 'C-005' AND regime_version = '1'",
        name="ck_spot_analysis_regime_version",
    ),
    CheckConstraint(
        "manifest_contract_id = 'C-007' AND manifest_version = '4'",
        name="ck_spot_analysis_manifest_version",
    ),
    CheckConstraint(
        "independence_contract_id = 'C-093' AND independence_version = '1'",
        name="ck_spot_analysis_independence_version",
    ),
    CheckConstraint(
        "octet_length(fanout_document) <= 1000000",
        name="ck_spot_analysis_fanout_size",
    ),
    CheckConstraint(
        "fanout_sha256 ~ '^[0-9a-f]{64}$'",
        name="ck_spot_analysis_fanout_digest",
    ),
    ForeignKeyConstraint(
        ["snapshot_id"],
        ["spot_research_snapshots.snapshot_id"],
        name="fk_spot_analysis_snapshot",
        ondelete="RESTRICT",
    ),
    ForeignKeyConstraint(
        ["quality_contract_id", "quality_report_id", "quality_version"],
        [records.c.contract_id, records.c.record_id, records.c.version],
        name="fk_spot_analysis_quality_lineage",
        ondelete="RESTRICT",
    ),
    ForeignKeyConstraint(
        ["regime_contract_id", "regime_id", "regime_version"],
        [records.c.contract_id, records.c.record_id, records.c.version],
        name="fk_spot_analysis_regime_lineage",
        ondelete="RESTRICT",
    ),
    ForeignKeyConstraint(
        ["manifest_contract_id", "manifest_id", "manifest_version"],
        [records.c.contract_id, records.c.record_id, records.c.version],
        name="fk_spot_analysis_manifest_lineage",
        ondelete="RESTRICT",
    ),
    ForeignKeyConstraint(
        ["independence_contract_id", "independence_report_id", "independence_version"],
        [records.c.contract_id, records.c.record_id, records.c.version],
        name="fk_spot_analysis_independence_lineage",
        ondelete="RESTRICT",
    ),
)

_TIMEFRAME_SECONDS = dict(SPOT_TIMEFRAME_SECONDS)
_APPROVED_POLICY_BOUNDS = {
    "open": (Decimal("1e-18"), Decimal("1e18")),
    "high": (Decimal("1e-18"), Decimal("1e18")),
    "low": (Decimal("1e-18"), Decimal("1e18")),
    "close": (Decimal("1e-18"), Decimal("1e18")),
    "volume": (Decimal("0"), Decimal("1e18")),
}


def validate_approved_quality_policy(
    policy: DataQualityPolicy,
    *,
    timeframe: str,
    raise_on_error: bool = True,
) -> bool:
    if type(policy) is not DataQualityPolicy or timeframe not in _TIMEFRAME_SECONDS:
        valid = False
    else:
        bounds = {
            item.name: (item.minimum, item.maximum) for item in policy.metric_bounds
        }
        valid = (
            policy.policy_version == APPROVED_POLICY_VERSION
            and policy.data_kind is ProviderDataKind.OHLCV
            and policy.interval_seconds == _TIMEFRAME_SECONDS[timeframe]
            and policy.freshness_seconds == _TIMEFRAME_SECONDS[timeframe]
            and policy.maximum_missing_intervals == 0
            and policy.required_metrics == ("open", "high", "low", "close", "volume")
            and bounds == _APPROVED_POLICY_BOUNDS
            and policy.require_independent_comparison is False
        )
    if not valid and raise_on_error:
        raise SpotResearchStoreError(
            "Quality policy differs from the approved immutable Spot profile."
        )
    return valid


class SpotResearchStoreError(RuntimeError):
    """Sanitized local read-model or lineage failure."""


class SpotResearchSnapshotNotFound(SpotResearchStoreError):
    """No matching persisted Spot snapshot is available."""


@dataclass(frozen=True, slots=True)
class StoredSpotSnapshot:
    snapshot: MarketSnapshot
    quality: DataQualityReport
    observations: tuple[MarketData, ...]
    sources: tuple[DataSourceRecord, ...]
    policy: DataQualityPolicy
    policy_sha256: str
    timeframe: str
    adapter_version: str
    analysis: StoredSpotAnalysis | None = None
    analysis_unavailable_reason: str | None = None


@dataclass(frozen=True, slots=True)
class StoredSpotAnalysis:
    quality_report: DataQualityReportV2
    regime: MarketRegime
    manifest: AnalysisSnapshotV4
    evidence: tuple[EvidenceItemV2, ...]
    independence_report: AgentIndependenceReport
    outcomes: tuple[dict[str, Any], ...]
    correlation_id: str
    fanout: SpotAnalysisFanoutResult | None = None


def policy_document(policy: DataQualityPolicy) -> dict[str, Any]:
    return {
        "policy_version": policy.policy_version,
        "data_kind": policy.data_kind.value,
        "instrument_id": policy.instrument_id,
        "venue_id": policy.venue_id,
        "required_data_cutoff": policy.required_data_cutoff.isoformat(),
        "coverage_start": policy.coverage_start.isoformat(),
        "coverage_end": policy.coverage_end.isoformat(),
        "interval_seconds": policy.interval_seconds,
        "freshness_seconds": policy.freshness_seconds,
        "maximum_missing_intervals": policy.maximum_missing_intervals,
        "required_metrics": list(policy.required_metrics),
        "metric_bounds": [
            {
                "name": bound.name,
                "minimum": str(bound.minimum),
                "maximum": str(bound.maximum),
            }
            for bound in policy.metric_bounds
        ],
        "require_independent_comparison": policy.require_independent_comparison,
    }


def policy_digest(document: dict[str, Any]) -> str:
    encoded = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def decode_policy(document: object) -> DataQualityPolicy:
    try:
        if type(document) is not dict or set(document) != {
            "policy_version",
            "data_kind",
            "instrument_id",
            "venue_id",
            "required_data_cutoff",
            "coverage_start",
            "coverage_end",
            "interval_seconds",
            "freshness_seconds",
            "maximum_missing_intervals",
            "required_metrics",
            "metric_bounds",
            "require_independent_comparison",
        }:
            raise ValueError
        from trading_platform_api.market_data.providers import ProviderDataKind

        bounds = document["metric_bounds"]
        if type(bounds) is not list:
            raise ValueError
        return DataQualityPolicy(
            policy_version=document["policy_version"],
            data_kind=ProviderDataKind(document["data_kind"]),
            instrument_id=document["instrument_id"],
            venue_id=document["venue_id"],
            required_data_cutoff=datetime.fromisoformat(
                document["required_data_cutoff"]
            ),
            coverage_start=datetime.fromisoformat(document["coverage_start"]),
            coverage_end=datetime.fromisoformat(document["coverage_end"]),
            interval_seconds=document["interval_seconds"],
            freshness_seconds=document["freshness_seconds"],
            maximum_missing_intervals=document["maximum_missing_intervals"],
            required_metrics=tuple(document["required_metrics"]),
            metric_bounds=tuple(
                MetricBound(
                    name=item["name"],
                    minimum=Decimal(item["minimum"]),
                    maximum=Decimal(item["maximum"]),
                )
                for item in bounds
                if type(item) is dict and set(item) == {"name", "minimum", "maximum"}
            ),
            require_independent_comparison=document["require_independent_comparison"],
        )
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise SpotResearchStoreError(
            "Persisted OHLCV quality-policy metadata is invalid."
        ) from exc


class SqlAlchemySpotResearchStore:
    """Persist and resolve accepted snapshots using caller-owned sessions."""

    def __init__(
        self,
        session_factory,
        *,
        archive_store: ImmutableObjectStore | None = None,
    ):
        self._session_factory = session_factory
        self._archive_store = archive_store

    async def persist(
        self,
        *,
        batch: ProviderBatch,
        quality: DataQualityReport,
        policy: DataQualityPolicy,
        timeframe: str,
    ) -> None:
        if (
            type(batch) is not ProviderBatch
            or type(quality) is not DataQualityReport
            or quality.status is not DataQualityStatus.VALID
            or len(batch.snapshots) != 1
            or not batch.market_data
            or not batch.source_records
            or batch.provider_id != "binance-spot-public"
            or batch.provider_version != "spot-api-2026-09"
            or batch.data_kind.value != "OHLCV"
            or len(batch.market_data) > MAX_READ_CANDLES
            or timeframe not in SUPPORTED_TIMEFRAMES
            or policy.interval_seconds != _TIMEFRAME_SECONDS[timeframe]
            or policy.instrument_id != batch.snapshots[0].instrument_id
            or policy.venue_id != batch.snapshots[0].venue_id
            or policy.required_data_cutoff != batch.snapshots[0].as_of
            or batch.status.value != "COMPLETE"
            or batch.warnings
            or any(
                source.adapter_version != "binance-spot-adapter-v1"
                or source.provider_id != batch.provider_id
                or source.provider_version != batch.provider_version
                for source in batch.source_records
            )
        ):
            raise SpotResearchStoreError("Snapshot failed persistence eligibility.")
        validate_approved_quality_policy(policy, timeframe=timeframe)

        policy_data = policy_document(policy)
        digest = policy_digest(policy_data)
        snapshot = batch.snapshots[0]
        async with transactional_session(self._session_factory) as session:
            if not isinstance(session, AsyncSession):
                raise SpotResearchStoreError("A PostgreSQL async session is required.")
            lineage = SqlAlchemyLineageStore(session, archive_store=self._archive_store)
            await append_validated_market_snapshot(
                lineage,
                sources=batch.source_records,
                observations=batch.market_data,
                snapshot=snapshot,
                quality=quality,
                reuse_stored=True,
            )
            await session.execute(
                insert(spot_research_snapshots).values(
                    snapshot_id=str(snapshot.snapshot_id),
                    snapshot_contract_id="C-002",
                    snapshot_version="1",
                    report_id=str(quality.report_id),
                    report_contract_id="C-003",
                    report_version="1",
                    instrument_id=snapshot.instrument_id,
                    venue_id=snapshot.venue_id,
                    timeframe=timeframe,
                    as_of=snapshot.as_of,
                    candle_count=len(batch.market_data),
                    adapter_version="binance-spot-adapter-v1",
                    provider_batch_status=batch.status.value,
                    warning_count=len(batch.warnings),
                    policy_version=policy.policy_version,
                    policy_sha256=digest,
                    policy_document=policy_data,
                    created_at=datetime.now(UTC),
                )
            )

    async def persist_analysis(
        self,
        *,
        snapshot_id: str,
        handoff: SpotRequestAnalysisHandoff,
        producer_handoff: CompletedSpotAgentHandoff,
        request_sha256: str,
        request_document: str,
    ) -> None:
        """Append the exact analysis closure for an already stored Spot snapshot."""
        if (
            type(snapshot_id) is not str
            or not snapshot_id
            or type(handoff) is not SpotRequestAnalysisHandoff
            or type(handoff.manifest) is not AnalysisSnapshotV4
            or type(handoff.quality_report) is not DataQualityReportV2
            or type(handoff.regime) is not MarketRegime
            or type(handoff.assessment) is not SpotAnalysisFanoutAssessment
            or type(handoff.assessment.fanout) is not SpotAnalysisFanoutResult
            or type(handoff.assessment.fanout.outcomes) is not tuple
            or type(handoff.assessment.fanout.correlation_id) is not UUID
            or type(handoff.assessment.independence_report)
            is not AgentIndependenceReport
            or type(handoff.confluence) is not ConfluenceAssessmentV3
            or type(handoff.conflicts) is not tuple
            or any(type(item) is not ConflictAssessmentV3 for item in handoff.conflicts)
            or type(handoff.unavailable_technical.assessment) is not TechnicalAssessment
            or handoff.unavailable_technical.assessment.status
            is not AssessmentStatus.UNAVAILABLE
            or type(handoff.unavailable_technical.uncertainty)
            is not AnalyticalUncertainty
            or not 1 <= len(handoff.assessment.fanout.outcomes) <= 13
            or not all(
                type(outcome) is SpotAnalysisTaskOutcome
                and outcome.correlation_id == handoff.assessment.fanout.correlation_id
                and outcome.domain in SUPPORTED_SPOT_FINDING_DOMAINS
                for outcome in handoff.assessment.fanout.outcomes
            )
            or len({outcome.task_id for outcome in handoff.assessment.fanout.outcomes})
            != len(handoff.assessment.fanout.outcomes)
        ):
            raise SpotResearchStoreError("Invalid bounded analysis lineage input.")
        manifest = handoff.manifest
        assessment = handoff.assessment
        if (
            str(manifest.bindings[0].market_snapshot.record_id) != snapshot_id
            or str(handoff.quality_report.snapshot_id)
            != manifest.bindings[0].market_snapshot.record_id
            or assessment.independence_report.manifest_id != manifest.snapshot_id
            or str(assessment.independence_report.snapshot_id)
            != manifest.bindings[0].market_snapshot.record_id
            or assessment.independence_report.quality_report_id
            != handoff.quality_report.report_id
            or manifest.assessment_ids
            != (handoff.unavailable_technical.assessment.assessment_id,)
        ):
            raise SpotResearchStoreError(
                "Analysis lineage does not match the persisted Spot snapshot."
            )
        if (
            type(producer_handoff) is not CompletedSpotAgentHandoff
            or type(request_sha256) is not str
            or len(request_sha256) != 64
            or type(request_document) is not str
            or producer_handoff.request_sha256 != request_sha256
            or producer_handoff.request_document != request_document
            or producer_handoff.context.analysis_snapshot.snapshot_id
            != manifest.snapshot_id
            or producer_handoff.context.analysis_snapshot.content_sha256
            != manifest.content_sha256
            or producer_handoff.context.context_id != producer_handoff.result.context_id
            or producer_handoff.result.output != producer_handoff.context
            or producer_handoff.correlation_id != assessment.fanout.correlation_id
        ):
            raise SpotResearchStoreError(
                "Producer handoff does not bind the exact Spot request."
            )
        regime_ref = manifest.bindings[0].regime
        if regime_ref.contract_id != "C-005" or regime_ref.schema_version != "1":
            raise SpotResearchStoreError("Unsupported C-005 lineage reference.")
        regime_id = str(regime_ref.record_id)
        try:
            fanout_document = canonical_json_dumps(assessment.fanout.outcomes)
        except (TypeError, ValueError, RecursionError) as exc:
            raise SpotResearchStoreError(
                "Spot fan-out outcomes are not canonically serializable."
            ) from exc
        fanout_bytes = fanout_document.encode("utf-8")
        if len(fanout_bytes) > 1_000_000:
            raise SpotResearchStoreError(
                "Spot fan-out outcomes exceed the storage bound."
            )
        fanout_sha256 = sha256(fanout_bytes).hexdigest()
        report = assessment.independence_report
        row_data = {
            "snapshot_id": snapshot_id,
            "quality_contract_id": "C-003",
            "quality_report_id": str(handoff.quality_report.report_id),
            "quality_version": "2",
            "regime_contract_id": "C-005",
            "regime_id": regime_id,
            "regime_version": "1",
            "manifest_contract_id": "C-007",
            "manifest_id": str(manifest.snapshot_id),
            "manifest_version": "4",
            "independence_contract_id": "C-093",
            "independence_report_id": str(report.report_id),
            "independence_version": "1",
            "correlation_id": str(assessment.fanout.correlation_id),
            "fanout_document": fanout_document,
            "fanout_sha256": fanout_sha256,
            "created_at": datetime.now(UTC),
        }
        async with transactional_session(self._session_factory) as session:
            if not isinstance(session, AsyncSession):
                raise SpotResearchStoreError("A PostgreSQL async session is required.")
            lineage = SqlAlchemyLineageStore(session, archive_store=self._archive_store)
            try:
                await lineage.append_personal_spot_analysis_record(
                    handoff.quality_report
                )
                for evidence in handoff.evidence:
                    await lineage.append_personal_spot_analysis_record(evidence)
                await lineage.append_personal_spot_analysis_record(handoff.regime)
                await lineage.append_personal_spot_analysis_record(handoff.confluence)
                for conflict in handoff.conflicts:
                    await lineage.append_personal_spot_analysis_record(conflict)
                await lineage.append_personal_spot_analysis_record(
                    handoff.unavailable_technical.uncertainty
                )
                await lineage.append_personal_spot_analysis_record(
                    handoff.unavailable_technical.assessment
                )
                await lineage.append_personal_spot_analysis_record(manifest)
                await lineage.append_personal_spot_analysis_record(report)
                await lineage.append_personal_spot_analysis_record(
                    producer_handoff.context.adversarial
                )
            except LineageError as exc:
                raise SpotResearchStoreError(
                    "Spot analysis lineage failed exact reference validation."
                ) from exc
            try:
                await lineage.append_spot_agent_handoff(
                    context=producer_handoff.context,
                    result=producer_handoff.result,
                    evaluation=producer_handoff.evaluation,
                    correlation_id=producer_handoff.correlation_id,
                    trace_id=producer_handoff.trace_id,
                    created_at=datetime.now(UTC),
                )
            except LineageError as exc:
                raise SpotResearchStoreError(
                    "Spot producer handoff failed exact lineage validation."
                ) from exc
            statement = (
                insert(spot_research_analysis)
                .values(**row_data)
                .on_conflict_do_nothing()
                .returning(spot_research_analysis.c.snapshot_id)
            )
            inserted = (await session.execute(statement)).scalar_one_or_none()
            if inserted is None:
                existing = (
                    (
                        await session.execute(
                            select(spot_research_analysis).where(
                                spot_research_analysis.c.snapshot_id == snapshot_id
                            )
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
                if existing is None or any(
                    existing[name] != value
                    for name, value in row_data.items()
                    if name != "created_at"
                ):
                    raise SpotResearchStoreError(
                        "Snapshot already has a different immutable analysis closure."
                    )
            completed_at = datetime.now(UTC)
            updated = await session.execute(
                update(spot_producer_request_reservations)
                .where(
                    spot_producer_request_reservations.c.profile
                    == "PERSONAL_SPOT_RESEARCH",
                    spot_producer_request_reservations.c.request_sha256
                    == request_sha256,
                    spot_producer_request_reservations.c.request_document
                    == request_document,
                    spot_producer_request_reservations.c.snapshot_id == snapshot_id,
                    spot_producer_request_reservations.c.status == "IN_PROGRESS",
                )
                .values(
                    status="COMPLETED",
                    context_contract_id="C-006",
                    context_record_id=str(producer_handoff.context.context_id),
                    context_version="5",
                    context_sha256=canonical_sha256(producer_handoff.context),
                    completed_at=completed_at,
                )
                .returning(spot_producer_request_reservations.c.request_sha256)
            )
            if updated.scalar_one_or_none() != request_sha256:
                existing = (
                    (
                        await session.execute(
                            select(spot_producer_request_reservations).where(
                                spot_producer_request_reservations.c.profile
                                == "PERSONAL_SPOT_RESEARCH",
                                spot_producer_request_reservations.c.request_sha256
                                == request_sha256,
                            )
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
                if (
                    existing is None
                    or existing["request_document"] != request_document
                    or existing["snapshot_id"] != snapshot_id
                    or existing["status"] != "COMPLETED"
                    or existing["context_contract_id"] != "C-006"
                    or existing["context_record_id"]
                    != str(producer_handoff.context.context_id)
                    or existing["context_version"] != "5"
                    or existing["context_sha256"]
                    != canonical_sha256(producer_handoff.context)
                ):
                    raise SpotResearchStoreError(
                        "Producer reservation was not exclusively completable."
                    )

    async def reserve_producer_request(
        self,
        *,
        request_sha256: str,
        request_document: str,
        snapshot_id: str,
    ) -> ProducerReservation:
        """Reserve one exact model invocation or return its immutable prior state."""
        try:
            identity = _freeze_json_sequences(json.loads(request_document))
            if (
                type(identity) is not dict
                or canonical_json_dumps(identity) != request_document
                or canonical_sha256(identity) != request_sha256
                or len(request_document.encode("utf-8")) > 1_000_000
                or str(UUID(snapshot_id)) != snapshot_id
            ):
                raise ValueError
        except (TypeError, ValueError, json.JSONDecodeError):
            raise SpotResearchStoreError(
                "Producer request identity is invalid."
            ) from None
        async with transactional_session(self._session_factory) as session:
            if not isinstance(session, AsyncSession):
                raise SpotResearchStoreError("A PostgreSQL async session is required.")
            inserted = await session.execute(
                insert(spot_producer_request_reservations)
                .values(
                    profile="PERSONAL_SPOT_RESEARCH",
                    request_sha256=request_sha256,
                    request_document=request_document,
                    snapshot_id=snapshot_id,
                    status="IN_PROGRESS",
                    created_at=datetime.now(UTC),
                )
                .on_conflict_do_nothing()
                .returning(spot_producer_request_reservations.c.request_sha256)
            )
            if inserted.scalar_one_or_none() is not None:
                return ProducerReservation("RESERVED")
            row = (
                (
                    await session.execute(
                        select(spot_producer_request_reservations).where(
                            spot_producer_request_reservations.c.profile
                            == "PERSONAL_SPOT_RESEARCH",
                            spot_producer_request_reservations.c.request_sha256
                            == request_sha256,
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            if (
                row is None
                or row["request_document"] != request_document
                or row["snapshot_id"] != snapshot_id
            ):
                raise SpotResearchStoreError(
                    "Producer reservation identity collision detected."
                )
            if row["status"] == "IN_PROGRESS":
                return ProducerReservation("IN_PROGRESS")
            if row["status"] == "FAILED":
                return ProducerReservation("FAILED")
            if row["status"] != "COMPLETED":
                raise SpotResearchStoreError(
                    "Producer reservation has an unknown status."
                )
            key = LineageKey(
                row["context_contract_id"],
                row["context_record_id"],
                row["context_version"],
            )
            lineage = SqlAlchemyLineageStore(session, archive_store=self._archive_store)
            try:
                context = await lineage.get(key)
                stored = await lineage.get_spot_agent_handoff(key)
            except LineageError as exc:
                raise SpotResearchStoreError(
                    "Completed producer handoff could not be resolved."
                ) from exc
            if (
                type(context) is not MarketContextV5
                or stored is None
                or canonical_sha256(context) != row["context_sha256"]
            ):
                raise SpotResearchStoreError(
                    "Completed producer handoff digest verification failed."
                )
            result, evaluation, correlation_id, trace_id = stored
            completed = CompletedSpotAgentHandoff(
                context=context,
                result=result,
                evaluation=evaluation,
                correlation_id=correlation_id,
                trace_id=trace_id,
                request_sha256=request_sha256,
                request_document=request_document,
                is_replay=True,
            )
            return ProducerReservation("COMPLETED", completed)

    async def fail_producer_request(self, *, request_sha256: str) -> None:
        """Mark a known terminal producer failure; leave interrupted calls reserved."""
        if type(request_sha256) is not str or len(request_sha256) != 64:
            raise SpotResearchStoreError("Producer request digest is invalid.")
        async with transactional_session(self._session_factory) as session:
            if not isinstance(session, AsyncSession):
                raise SpotResearchStoreError("A PostgreSQL async session is required.")
            result = await session.execute(
                update(spot_producer_request_reservations)
                .where(
                    spot_producer_request_reservations.c.profile
                    == "PERSONAL_SPOT_RESEARCH",
                    spot_producer_request_reservations.c.request_sha256
                    == request_sha256,
                    spot_producer_request_reservations.c.status == "IN_PROGRESS",
                )
                .values(status="FAILED")
                .returning(spot_producer_request_reservations.c.status)
            )
            if result.scalar_one_or_none() != "FAILED":
                raise SpotResearchStoreError(
                    "Producer request was not in a fail-able reserved state."
                )

    async def snapshot_windows(
        self, *, instrument_id: str, timeframe: str, since: datetime
    ) -> tuple[tuple[datetime, int], ...]:
        """(as_of, candle_count) of accepted snapshots with as_of >= ``since``.

        Newest first, bounded; used to stitch a long forward history from
        several persisted snapshots (each holds at most 501 candles).
        """
        if (
            instrument_id not in SUPPORTED_INSTRUMENTS
            or timeframe not in SUPPORTED_TIMEFRAMES
            or since.tzinfo is None
            or since.utcoffset() is None
        ):
            raise SpotResearchStoreError("Invalid bounded Spot research selector.")
        async with transactional_session(self._session_factory) as session:
            if not isinstance(session, AsyncSession):
                raise SpotResearchStoreError("A PostgreSQL async session is required.")
            rows = (
                await session.execute(
                    select(
                        spot_research_snapshots.c.as_of,
                        spot_research_snapshots.c.candle_count,
                    )
                    .where(
                        spot_research_snapshots.c.instrument_id == instrument_id,
                        spot_research_snapshots.c.timeframe == timeframe,
                        spot_research_snapshots.c.as_of >= since,
                    )
                    .order_by(spot_research_snapshots.c.as_of.desc())
                    .limit(MAX_SNAPSHOT_WINDOWS)
                )
            ).all()
        return tuple((row[0].astimezone(UTC), int(row[1])) for row in rows)

    async def selected_snapshot_id(
        self, *, instrument_id: str, timeframe: str, as_of: datetime | None
    ) -> str | None:
        """The id of the snapshot ``read_latest`` selects; nothing else is read."""
        query = (
            select(spot_research_snapshots.c.snapshot_id)
            .where(
                spot_research_snapshots.c.instrument_id == instrument_id,
                spot_research_snapshots.c.timeframe == timeframe,
            )
            .order_by(
                spot_research_snapshots.c.as_of.desc(),
                spot_research_snapshots.c.snapshot_id.desc(),
            )
            .limit(1)
        )
        if as_of is not None:
            query = query.where(spot_research_snapshots.c.as_of <= as_of)
        async with transactional_session(self._session_factory) as session:
            if not isinstance(session, AsyncSession):
                raise SpotResearchStoreError("A PostgreSQL async session is required.")
            found: str | None = (await session.execute(query)).scalar_one_or_none()
        return found

    async def read_latest(
        self,
        *,
        instrument_id: str,
        timeframe: str,
        as_of: datetime | None,
        maximum_candles: int,
    ) -> StoredSpotSnapshot:
        if (
            instrument_id not in SUPPORTED_INSTRUMENTS
            or timeframe not in SUPPORTED_TIMEFRAMES
            or type(maximum_candles) is not int
            or not 2 <= maximum_candles <= MAX_READ_CANDLES
            or (
                as_of is not None
                and (as_of.tzinfo is None or as_of.utcoffset() is None)
            )
        ):
            raise SpotResearchStoreError("Invalid bounded Spot research selector.")

        async with transactional_session(self._session_factory) as session:
            if not isinstance(session, AsyncSession):
                raise SpotResearchStoreError("A PostgreSQL async session is required.")
            query = (
                select(spot_research_snapshots)
                .where(
                    spot_research_snapshots.c.instrument_id == instrument_id,
                    spot_research_snapshots.c.timeframe == timeframe,
                )
                .order_by(
                    spot_research_snapshots.c.as_of.desc(),
                    spot_research_snapshots.c.snapshot_id.desc(),
                )
                .limit(1)
            )
            if as_of is not None:
                query = query.where(spot_research_snapshots.c.as_of <= as_of)
            row = (await session.execute(query)).mappings().one_or_none()
            if row is None:
                raise SpotResearchSnapshotNotFound(
                    "No matching accepted Spot snapshot is available."
                )
            count = row["candle_count"]
            if type(count) is not int or count > maximum_candles:
                raise SpotResearchStoreError(
                    "The selected snapshot exceeds the requested candle limit."
                )
            policy = decode_policy(row["policy_document"])
            document = policy_document(policy)
            digest = policy_digest(document)
            if (
                digest != row["policy_sha256"]
                or policy.policy_version != row["policy_version"]
                or not validate_approved_quality_policy(
                    policy, timeframe=timeframe, raise_on_error=False
                )
                or policy.interval_seconds != _TIMEFRAME_SECONDS[timeframe]
                or policy.instrument_id != instrument_id
                or policy.venue_id != row["venue_id"]
                or row["adapter_version"] != "binance-spot-adapter-v1"
                or row["provider_batch_status"] != "COMPLETE"
                or row["warning_count"] != 0
            ):
                raise SpotResearchStoreError(
                    "Persisted Spot snapshot metadata failed verification."
                )
            lineage = SqlAlchemyLineageStore(session, archive_store=self._archive_store)
            keys = (
                LineageKey("C-002", row["snapshot_id"]),
                LineageKey("C-003", row["report_id"]),
            )
            resolved = await lineage.resolve(
                keys, maximum_records=2 * maximum_candles + 2
            )
            snapshot = resolved[keys[0]]
            quality = resolved[keys[1]]
            if (
                type(snapshot) is not MarketSnapshot
                or type(quality) is not DataQualityReport
                or quality.status is not DataQualityStatus.VALID
                or snapshot.instrument_id != instrument_id
                or snapshot.venue_id != row["venue_id"]
                or snapshot.as_of != row["as_of"]
                or quality.snapshot_id != snapshot.snapshot_id
                or quality.required_data_cutoff != snapshot.as_of
                or len(snapshot.market_data_ids) != count
            ):
                raise SpotResearchStoreError(
                    "Persisted Spot snapshot lineage does not match its read model."
                )
            raw_observations = tuple(
                resolved[LineageKey("C-001", str(item_id))]
                for item_id in snapshot.market_data_ids
            )
            raw_sources = tuple(
                resolved[LineageKey("C-091", str(source_id))]
                for source_id in snapshot.source_record_ids
            )
            if not all(
                type(item) is MarketData for item in raw_observations
            ) or not all(type(item) is DataSourceRecord for item in raw_sources):
                raise SpotResearchStoreError(
                    "Persisted Spot snapshot contains unsupported lineage records."
                )
            observations = cast(tuple[MarketData, ...], raw_observations)
            sources = cast(tuple[DataSourceRecord, ...], raw_sources)
            analysis_row = (
                (
                    await session.execute(
                        select(spot_research_analysis).where(
                            spot_research_analysis.c.snapshot_id == row["snapshot_id"]
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            analysis = None
            analysis_unavailable_reason = None
            if analysis_row is not None:
                try:
                    analysis = await self._read_analysis(
                        lineage, analysis_row, snapshot_id=row["snapshot_id"]
                    )
                except SpotResearchStoreError:
                    analysis_unavailable_reason = "ANALYSIS_LINEAGE_UNVERIFIABLE"
            return StoredSpotSnapshot(
                snapshot=snapshot,
                quality=quality,
                observations=observations,
                sources=sources,
                policy=policy,
                policy_sha256=digest,
                timeframe=timeframe,
                adapter_version=row["adapter_version"],
                analysis=analysis,
                analysis_unavailable_reason=analysis_unavailable_reason,
            )

    @staticmethod
    async def _read_analysis(
        lineage: SqlAlchemyLineageStore,
        row: Any,
        *,
        snapshot_id: str,
    ) -> StoredSpotAnalysis:
        quality_key = LineageKey(
            row["quality_contract_id"], row["quality_report_id"], row["quality_version"]
        )
        regime_key = LineageKey(
            row["regime_contract_id"], row["regime_id"], row["regime_version"]
        )
        manifest_key = LineageKey(
            row["manifest_contract_id"], row["manifest_id"], row["manifest_version"]
        )
        independence_key = LineageKey(
            row["independence_contract_id"],
            row["independence_report_id"],
            row["independence_version"],
        )
        try:
            resolved = await lineage.resolve(
                (manifest_key, independence_key), maximum_records=2_000
            )
            quality = resolved[quality_key]
            regime = resolved[regime_key]
            manifest = resolved[manifest_key]
            independence = resolved[independence_key]
            if (
                type(quality) is not DataQualityReportV2
                or type(regime) is not MarketRegime
                or type(manifest) is not AnalysisSnapshotV4
                or type(independence) is not AgentIndependenceReport
                or str(manifest.bindings[0].market_snapshot.record_id) != snapshot_id
                or manifest.snapshot_id != UUID(row["manifest_id"])
                or independence.report_id != UUID(row["independence_report_id"])
                or independence.manifest_id != manifest.snapshot_id
                or independence.regime_id != regime.regime_id
                or independence.quality_report_id != quality.report_id
                or quality.snapshot_id != UUID(snapshot_id)
            ):
                raise LineageError("Stored analysis closure identity mismatch.")
            evidence = tuple(
                resolved[
                    LineageKey(
                        "C-008", str(reference.record_id), reference.lineage_version
                    )
                ]
                for reference in manifest.bindings[0].evidence
            )
            if not all(type(item) is EvidenceItemV2 for item in evidence):
                raise LineageError("Stored C-008 evidence has an unsupported version.")
            document = row["fanout_document"]
            if (
                type(document) is not str
                or sha256(document.encode("utf-8")).hexdigest() != row["fanout_sha256"]
            ):
                raise LineageError("Stored fan-out outcome digest mismatch.")
            outcomes = json.loads(document)
            expected_fields = {
                "correlation_id",
                "task_id",
                "domain",
                "status",
                "finding",
                "reason_code",
            }
            if (
                type(outcomes) is not list
                or not 1 <= len(outcomes) <= 13
                or any(
                    type(item) is not dict or set(item) != expected_fields
                    for item in outcomes
                )
                or any(
                    item["correlation_id"] != row["correlation_id"] for item in outcomes
                )
                or len({item["task_id"] for item in outcomes}) != len(outcomes)
                or any(
                    type(item["task_id"]) is not str
                    or type(item["domain"]) is not str
                    or item["domain"] not in SUPPORTED_SPOT_FINDING_DOMAINS
                    or type(item["status"]) is not str
                    or item["status"]
                    not in {status.value for status in SpotAnalysisTaskStatus}
                    or (
                        item["status"] == SpotAnalysisTaskStatus.COMPLETE.value
                        and (
                            item["reason_code"] is not None
                            or type(item["finding"]) is not dict
                            or item["finding"].get("domain") != item["domain"]
                        )
                    )
                    or (
                        item["status"] != SpotAnalysisTaskStatus.COMPLETE.value
                        and (
                            item["finding"] is not None
                            or type(item["reason_code"]) is not str
                            or item["reason_code"]
                            not in {reason.value for reason in SpotAnalysisTaskReason}
                        )
                    )
                    for item in outcomes
                )
            ):
                raise LineageError("Stored fan-out outcomes are malformed.")
            UUID(row["correlation_id"])
            typed_outcomes = tuple(
                decode_value(SpotAnalysisTaskOutcome, item) for item in outcomes
            )
            fanout_correlation_id = UUID(row["correlation_id"])
            fanout = SpotAnalysisFanoutResult(
                correlation_id=fanout_correlation_id,
                outcomes=typed_outcomes,
            )
            return StoredSpotAnalysis(
                quality_report=quality,
                regime=regime,
                manifest=manifest,
                evidence=cast(tuple[EvidenceItemV2, ...], evidence),
                independence_report=independence,
                outcomes=tuple(outcomes),
                correlation_id=row["correlation_id"],
                fanout=fanout,
            )
        except (KeyError, IndexError, ValueError, TypeError, LineageError) as exc:
            raise SpotResearchStoreError(
                "Persisted Spot analysis lineage failed exact verification."
            ) from exc
