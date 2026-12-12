"""C-107: immutable local declarations, never factual trades or authority (v1 source, v2 Spot snapshot, v3 Futures research data with direction)."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid5

from trading_platform_api.contracts.serialization import canonical_sha256
from trading_platform_api.strategy.contracts import VersionReference
from trading_platform_api.timeframes import SPOT_TIMEFRAMES

JOURNAL_NAMESPACE = UUID("f137c4ec-dab8-5bdd-a1f7-c46721f9b7db")
SOURCE_SCHEMAS = {"C-026": "2", "C-023": "1", "C-070": "2"}


def utc(value: datetime) -> datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Journal timestamps must be timezone-aware.")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class LifecyclePin:
    event_id: UUID
    content_sha256: str
    snapshot_version: str = field(default="1", init=False)

    def __post_init__(self) -> None:
        VersionReference(
            "lifecycle-event-snapshot", self.event_id, "1", self.content_sha256
        )


@dataclass(frozen=True, slots=True)
class SourceObservation:
    projection_state: str | None
    reasons: tuple[str, ...]
    occurred_at: datetime
    expires_at: datetime | None
    lifecycle_pin: LifecyclePin | None

    def __post_init__(self) -> None:
        if self.projection_state is not None and (
            type(self.projection_state) is not str
            or not 1 <= len(self.projection_state) <= 32
        ):
            raise ValueError("Invalid recorded projection.")
        if (
            type(self.reasons) is not tuple
            or len(self.reasons) > 32
            or any(type(v) is not str or not 1 <= len(v) <= 256 for v in self.reasons)
        ):
            raise ValueError("Invalid recorded reasons.")
        object.__setattr__(self, "occurred_at", utc(self.occurred_at))
        if self.expires_at is not None:
            object.__setattr__(self, "expires_at", utc(self.expires_at))
            if self.expires_at < self.occurred_at:
                raise ValueError("Source expiry precedes occurrence.")
        if (
            self.lifecycle_pin is not None
            and type(self.lifecycle_pin) is not LifecyclePin
        ):
            raise ValueError("Invalid lifecycle pin.")


@dataclass(frozen=True, slots=True)
class ResearchDecisionJournalEntry:
    request_id: UUID
    request_sha256: str
    source: VersionReference
    market_context: VersionReference
    source_observation: SourceObservation
    declared_action: str
    declared_at: datetime
    recorded_at: datetime
    note: str = ""
    supersedes: VersionReference | None = None
    correction_reason: str | None = None
    entry_id: UUID = field(init=False)
    content_sha256: str = field(init=False)
    contract_id: str = field(default="C-107", init=False)
    schema_version: str = field(default="1", init=False)
    profile: str = field(default="PERSONAL_SPOT_RESEARCH", init=False)
    operating_mode: str = field(default="RESEARCH", init=False)
    origin: str = field(default="LOCAL_USER_DECLARATION", init=False)
    identity_assurance: str = field(default="LOCAL_SESSION_UNAUTHENTICATED", init=False)
    qualification_authorized: bool = field(default=False, init=False)
    approval_authorized: bool = field(default=False, init=False)
    execution_authorized: bool = field(default=False, init=False)
    trade_facts_verified: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        VersionReference("request", self.request_id, "1", self.request_sha256)
        if (
            type(self.source) is not VersionReference
            or SOURCE_SCHEMAS.get(self.source.artifact_type) != self.source.version
        ):
            raise ValueError("Unsupported journal source.")
        if type(self.market_context) is not VersionReference or (
            self.market_context.artifact_type,
            self.market_context.version,
        ) != ("C-006", "5"):
            raise ValueError("Exact C-006v5 context required.")
        if type(self.source_observation) is not SourceObservation:
            raise ValueError("Invalid source observation.")
        if self.declared_action not in ("ABSTAIN", "EXTERNAL_TRADE_INTENT"):
            raise ValueError("Unsupported declaration action.")
        for name in ("declared_at", "recorded_at"):
            object.__setattr__(self, name, utc(getattr(self, name)))
        if (
            max(self.declared_at, self.source_observation.occurred_at)
            > self.recorded_at
        ):
            raise ValueError("Future declaration/source or reversed server clock.")
        if type(self.note) is not str or len(self.note) > 2000:
            raise ValueError("Note must be plain text of at most 2000 characters.")
        if (self.supersedes is None) != (self.correction_reason is None):
            raise ValueError("Correction reference and reason must both be supplied.")
        if self.supersedes is not None:
            if type(self.supersedes) is not VersionReference or (
                self.supersedes.artifact_type,
                self.supersedes.version,
            ) != ("C-107", "1"):
                raise ValueError("Invalid correction parent.")
            if (
                type(self.correction_reason) is not str
                or not self.correction_reason.strip()
                or len(self.correction_reason) > 2000
            ):
                raise ValueError("Correction reason is required and bounded.")
        material = {
            f.name: getattr(self, f.name)
            for f in fields(self)
            if f.name not in {"entry_id", "content_sha256"}
        }
        digest = canonical_sha256(material)
        object.__setattr__(self, "content_sha256", digest)
        object.__setattr__(
            self, "entry_id", uuid5(JOURNAL_NAMESPACE, "C-107:1:" + digest)
        )


SNAPSHOT_TIMEFRAMES = SPOT_TIMEFRAMES


@dataclass(frozen=True, slots=True)
class SnapshotObservation:
    """Server-resolved facts of the quality-VALID snapshot the owner viewed."""

    instrument_id: str
    timeframe: str
    as_of: datetime
    last_candle_open_time: datetime
    candle_count: int
    fresh_until: datetime
    quality_status: str = field(default="VALID", init=False)

    def __post_init__(self) -> None:
        if (
            type(self.instrument_id) is not str
            or not 1 <= len(self.instrument_id) <= 64
            or self.timeframe not in SNAPSHOT_TIMEFRAMES
            or type(self.candle_count) is not int
            or self.candle_count < 2
        ):
            raise ValueError("Invalid snapshot observation.")
        for name in ("as_of", "last_candle_open_time", "fresh_until"):
            object.__setattr__(self, name, utc(getattr(self, name)))
        # fresh_until = last candle close + the approved policy freshness window,
        # the same rule the served snapshot uses to report STALE.
        if not self.last_candle_open_time <= self.as_of or not (
            self.last_candle_open_time < self.fresh_until
        ):
            raise ValueError("Snapshot observation times are out of order.")


@dataclass(frozen=True, slots=True)
class SnapshotDecisionJournalEntry:
    """C-107v2: a declaration against the exact persisted snapshot on screen.

    Owner-approved amendment to ADR-0031 (E2c2, 2026-11-26). Same append-only,
    correction and idempotency rules as C-107v1; no qualification, approval or
    execution authority.
    """

    request_id: UUID
    request_sha256: str
    source: VersionReference
    quality_report: VersionReference
    snapshot_observation: SnapshotObservation
    declared_action: str
    declared_at: datetime
    recorded_at: datetime
    note: str = ""
    supersedes: VersionReference | None = None
    correction_reason: str | None = None
    entry_id: UUID = field(init=False)
    content_sha256: str = field(init=False)
    contract_id: str = field(default="C-107", init=False)
    schema_version: str = field(default="2", init=False)
    profile: str = field(default="PERSONAL_SPOT_RESEARCH", init=False)
    operating_mode: str = field(default="RESEARCH", init=False)
    origin: str = field(default="LOCAL_USER_DECLARATION", init=False)
    identity_assurance: str = field(default="LOCAL_SESSION_UNAUTHENTICATED", init=False)
    qualification_authorized: bool = field(default=False, init=False)
    approval_authorized: bool = field(default=False, init=False)
    execution_authorized: bool = field(default=False, init=False)
    trade_facts_verified: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        VersionReference("request", self.request_id, "1", self.request_sha256)
        if type(self.source) is not VersionReference or (
            self.source.artifact_type,
            self.source.version,
        ) != ("C-002", "1"):
            raise ValueError("Exact C-002v1 snapshot source required.")
        if type(self.quality_report) is not VersionReference or (
            self.quality_report.artifact_type,
            self.quality_report.version,
        ) != ("C-003", "1"):
            raise ValueError("Exact C-003v1 quality report required.")
        if type(self.snapshot_observation) is not SnapshotObservation:
            raise ValueError("Invalid snapshot observation.")
        if self.declared_action not in ("ABSTAIN", "EXTERNAL_TRADE_INTENT"):
            raise ValueError("Unsupported declaration action.")
        for name in ("declared_at", "recorded_at"):
            object.__setattr__(self, name, utc(getattr(self, name)))
        observed = self.snapshot_observation
        if max(self.declared_at, observed.as_of) > self.recorded_at:
            raise ValueError("Future declaration/snapshot or reversed server clock.")
        if self.recorded_at > observed.fresh_until:
            raise ValueError("Snapshot was stale when the declaration was recorded.")
        if type(self.note) is not str or len(self.note) > 2000:
            raise ValueError("Note must be plain text of at most 2000 characters.")
        if (self.supersedes is None) != (self.correction_reason is None):
            raise ValueError("Correction reference and reason must both be supplied.")
        if self.supersedes is not None:
            if type(self.supersedes) is not VersionReference or (
                self.supersedes.artifact_type,
                self.supersedes.version,
            ) != ("C-107", "2"):
                raise ValueError("Invalid correction parent.")
            if (
                type(self.correction_reason) is not str
                or not self.correction_reason.strip()
                or len(self.correction_reason) > 2000
            ):
                raise ValueError("Correction reason is required and bounded.")
        material = {
            f.name: getattr(self, f.name)
            for f in fields(self)
            if f.name not in {"entry_id", "content_sha256"}
        }
        digest = canonical_sha256(material)
        object.__setattr__(self, "content_sha256", digest)
        object.__setattr__(
            self, "entry_id", uuid5(JOURNAL_NAMESPACE, "C-107:2:" + digest)
        )


# C-107v3 (#673, owner-answer:futures-decisions on #516): a declaration on the
# Futures research data with its direction. A1/A2: refused when the research
# data's last closed candle is more than 26 hours old at recording.
FUTURES_MAX_AGE_SECONDS = 26 * 3600
FUTURES_DATASETS = ("klines", "premium", "funding", "mark")
DIRECTIONS = ("LONG", "SHORT")
_HEX = frozenset("0123456789abcdef")


@dataclass(frozen=True, slots=True)
class FuturesFile:
    """One validated research file as it was when the decision was recorded."""

    dataset: str
    interval: str
    file_sha256: str
    fetched_at: datetime
    first_time: datetime
    last_time: datetime
    rows: int

    def __post_init__(self) -> None:
        if (
            self.dataset not in FUTURES_DATASETS
            or type(self.interval) is not str
            or not 2 <= len(self.interval) <= 4
            or type(self.file_sha256) is not str
            or len(self.file_sha256) != 64
            or not set(self.file_sha256) <= _HEX
            or type(self.rows) is not int
            or self.rows < 1
        ):
            raise ValueError("Invalid Futures research file facts.")
        for name in ("fetched_at", "first_time", "last_time"):
            object.__setattr__(self, name, utc(getattr(self, name)))
        if self.last_time < self.first_time:
            raise ValueError("Futures file times are out of order.")


@dataclass(frozen=True, slots=True)
class FuturesObservation:
    """Server-resolved facts of the Futures research view the owner decided on.

    Digests and references only, never a copy of the files. Live candles drawn
    after the research data are never part of it (owner-answer b).
    """

    symbol: str
    interval: str
    window_first_open: datetime
    window_last_close: datetime
    candle_count: int
    files: tuple[FuturesFile, ...]
    mark_status: str
    fresh_until: datetime
    market: str = field(default="usdm", init=False)
    quality_status: str = field(default="VALID", init=False)

    def __post_init__(self) -> None:
        if (
            type(self.symbol) is not str
            or not 1 <= len(self.symbol) <= 32
            or type(self.interval) is not str
            or not 2 <= len(self.interval) <= 4
            or type(self.candle_count) is not int
            or self.candle_count < 2
            or type(self.files) is not tuple
            or not all(type(item) is FuturesFile for item in self.files)
            or self.mark_status not in ("INCLUDED", "MARK_FILE_NOT_FETCHED")
        ):
            raise ValueError("Invalid Futures observation.")
        names = [item.dataset for item in self.files]
        required = ["klines", "premium", "funding"] + (
            ["mark"] if self.mark_status == "INCLUDED" else []
        )
        if sorted(names) != sorted(required):
            raise ValueError("Futures observation files are incomplete.")
        for name in ("window_first_open", "window_last_close", "fresh_until"):
            object.__setattr__(self, name, utc(getattr(self, name)))
        if not self.window_first_open < self.window_last_close or (
            self.fresh_until
            != self.window_last_close + timedelta(seconds=FUTURES_MAX_AGE_SECONDS)
        ):
            raise ValueError("Futures observation times are out of order.")


@dataclass(frozen=True, slots=True)
class FuturesDecisionJournalEntry:
    """C-107v3: a declaration on the exact Futures research data on screen.

    Owner-approved (#673, owner-answer:futures-decisions): the data facts are
    embedded (no new contract), a trade intent carries its direction (LONG or
    SHORT; ABSTAIN carries none), and the entry is refused when the research
    data is more than 26 hours old. Same append-only, correction and
    idempotency rules as C-107v1/v2; no qualification, approval or execution
    authority.
    """

    request_id: UUID
    request_sha256: str
    futures_observation: FuturesObservation
    declared_action: str
    direction: str | None
    declared_at: datetime
    recorded_at: datetime
    note: str = ""
    supersedes: VersionReference | None = None
    correction_reason: str | None = None
    entry_id: UUID = field(init=False)
    content_sha256: str = field(init=False)
    contract_id: str = field(default="C-107", init=False)
    schema_version: str = field(default="3", init=False)
    profile: str = field(default="PERSONAL_RESEARCH", init=False)
    operating_mode: str = field(default="RESEARCH", init=False)
    origin: str = field(default="LOCAL_USER_DECLARATION", init=False)
    identity_assurance: str = field(default="LOCAL_SESSION_UNAUTHENTICATED", init=False)
    qualification_authorized: bool = field(default=False, init=False)
    approval_authorized: bool = field(default=False, init=False)
    execution_authorized: bool = field(default=False, init=False)
    trade_facts_verified: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        VersionReference("request", self.request_id, "1", self.request_sha256)
        if type(self.futures_observation) is not FuturesObservation:
            raise ValueError("Invalid Futures observation.")
        if self.declared_action not in ("ABSTAIN", "EXTERNAL_TRADE_INTENT"):
            raise ValueError("Unsupported declaration action.")
        if (self.declared_action == "ABSTAIN") != (self.direction is None) or (
            self.direction is not None and self.direction not in DIRECTIONS
        ):
            raise ValueError("A trade intent needs LONG or SHORT; ABSTAIN has none.")
        for name in ("declared_at", "recorded_at"):
            object.__setattr__(self, name, utc(getattr(self, name)))
        observed = self.futures_observation
        if max(self.declared_at, observed.window_last_close) > self.recorded_at:
            raise ValueError("Future declaration/data or reversed server clock.")
        if self.recorded_at > observed.fresh_until:
            raise ValueError("Research data was over 26 hours old when recorded.")
        if type(self.note) is not str or len(self.note) > 2000:
            raise ValueError("Note must be plain text of at most 2000 characters.")
        if (self.supersedes is None) != (self.correction_reason is None):
            raise ValueError("Correction reference and reason must both be supplied.")
        if self.supersedes is not None:
            if type(self.supersedes) is not VersionReference or (
                self.supersedes.artifact_type,
                self.supersedes.version,
            ) != ("C-107", "3"):
                raise ValueError("Invalid correction parent.")
            if (
                type(self.correction_reason) is not str
                or not self.correction_reason.strip()
                or len(self.correction_reason) > 2000
            ):
                raise ValueError("Correction reason is required and bounded.")
        material = {
            f.name: getattr(self, f.name)
            for f in fields(self)
            if f.name not in {"entry_id", "content_sha256"}
        }
        digest = canonical_sha256(material)
        object.__setattr__(self, "content_sha256", digest)
        object.__setattr__(
            self, "entry_id", uuid5(JOURNAL_NAMESPACE, "C-107:3:" + digest)
        )
