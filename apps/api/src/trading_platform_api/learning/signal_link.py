"""C-112v1: an owner decision linked to the engine signal it considered (LM1c).

``owner-answer:LM1c`` on #516 (2026-12-11): a separate append-only link
record, so C-107 journal entries and their digests are never touched. One link
names one C-107 entry (schema 1 or 2) and one C-110 signal, and carries the
classification fixed by the owner's table:

========================  ==============  ========================
signal side               ABSTAIN         EXTERNAL_TRADE_INTENT
========================  ==============  ========================
BUY                       SKIPPED         FOLLOWED
NO_TRADE / EXIT           FOLLOWED        ACTED_AGAINST
SELL (Futures short)      SKIPPED         DIRECTION_NOT_RECORDED
========================  ==============  ========================

C-107 records no trade direction, so an intent against a SELL signal is
counted but never compared with the outcome. A link cannot name a signal that
was created after the decision was recorded (no hindsight links). A correction
is a new link that supersedes the old one; nothing is edited. A link is a
declaration for learning only: no qualification, approval or execution
authority, and it never makes a signal actionable.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import UTC, datetime
from uuid import UUID, uuid5

from trading_platform_api.contracts.serialization import canonical_sha256
from trading_platform_api.strategy.contracts import VersionReference

LINK_NAMESPACE = UUID("8c2f6d41-0b7e-5a93-9d14-3e5f7a2c6b80")
ACTIONS = ("ABSTAIN", "EXTERNAL_TRADE_INTENT")
CLASSIFICATIONS = (
    "FOLLOWED",
    "SKIPPED",
    "ACTED_AGAINST",
    "DIRECTION_NOT_RECORDED",
)
_TABLE = {
    ("BUY", "ABSTAIN"): "SKIPPED",
    ("BUY", "EXTERNAL_TRADE_INTENT"): "FOLLOWED",
    ("NO_TRADE", "ABSTAIN"): "FOLLOWED",
    ("NO_TRADE", "EXTERNAL_TRADE_INTENT"): "ACTED_AGAINST",
    ("EXIT", "ABSTAIN"): "FOLLOWED",
    ("EXIT", "EXTERNAL_TRADE_INTENT"): "ACTED_AGAINST",
    ("SELL", "ABSTAIN"): "SKIPPED",
    ("SELL", "EXTERNAL_TRADE_INTENT"): "DIRECTION_NOT_RECORDED",
}


def classify(signal_side: str, declared_action: str) -> str:
    """The owner-approved classification of a decision against a signal."""
    try:
        return _TABLE[(signal_side, declared_action)]
    except KeyError:
        raise ValueError("Unsupported signal side or declared action.") from None


def _utc(name: str, value: object) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware datetime.")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class DecisionSignalLink:
    decision: VersionReference
    signal: VersionReference
    declared_action: str
    signal_side: str
    decision_recorded_at: datetime
    signal_created_at: datetime
    recorded_at: datetime
    note: str = ""
    supersedes: VersionReference | None = None
    correction_reason: str | None = None
    classification: str = field(init=False)
    link_id: UUID = field(init=False)
    content_sha256: str = field(init=False)
    contract_id: str = field(default="C-112", init=False)
    schema_version: str = field(default="1", init=False)
    profile: str = field(default="PERSONAL_RESEARCH", init=False)
    operating_mode: str = field(default="RESEARCH", init=False)
    origin: str = field(default="LOCAL_USER_DECLARATION", init=False)
    evidence_label: str = field(default="RESEARCH_NOT_PROVEN", init=False)
    qualification_authorized: bool = field(default=False, init=False)
    approval_authorized: bool = field(default=False, init=False)
    execution_authorized: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        if type(self.decision) is not VersionReference or (
            self.decision.artifact_type,
            self.decision.version,
        ) not in {("C-107", "1"), ("C-107", "2")}:
            raise ValueError("Exact C-107v1 or C-107v2 decision required.")
        if type(self.signal) is not VersionReference or (
            self.signal.artifact_type,
            self.signal.version,
        ) != ("C-110", "1"):
            raise ValueError("Exact C-110v1 signal required.")
        object.__setattr__(
            self, "classification", classify(self.signal_side, self.declared_action)
        )
        for name in ("decision_recorded_at", "signal_created_at", "recorded_at"):
            object.__setattr__(self, name, _utc(name, getattr(self, name)))
        if self.signal_created_at > self.decision_recorded_at:
            raise ValueError("The signal was created after the decision was recorded.")
        if self.decision_recorded_at > self.recorded_at:
            raise ValueError("Future decision or reversed server clock.")
        if type(self.note) is not str or len(self.note) > 2000:
            raise ValueError("Note must be plain text of at most 2000 characters.")
        if (self.supersedes is None) != (self.correction_reason is None):
            raise ValueError("Correction reference and reason must both be supplied.")
        if self.supersedes is not None:
            if type(self.supersedes) is not VersionReference or (
                self.supersedes.artifact_type,
                self.supersedes.version,
            ) != ("C-112", "1"):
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
            if f.name not in {"link_id", "content_sha256"}
        }
        digest = canonical_sha256(material)
        object.__setattr__(self, "content_sha256", digest)
        object.__setattr__(self, "link_id", uuid5(LINK_NAMESPACE, "C-112:1:" + digest))
