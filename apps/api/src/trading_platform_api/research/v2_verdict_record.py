"""C-109 schema 4: a V2 study verdict (#662; V2 design 4A, #659).

The verdict of a study run on the V2 framework (first user: F-XS,
``futures-xs-trend-v1``). Beyond schema 2 it records the run's exact
``code_commit`` (a clean tree), the trial ledger's sha256 and N, the
deflated-Sharpe trial count, and the V2 statuses ``PASS_TO_FORWARD`` /
``FAIL`` / ``UNDERPOWERED``. Schemas 1-3 and every stored verdict are
unchanged and stay valid.

The import fails closed on any mismatch: a missing or malformed provenance
block (``provenance.check_report_provenance``), a protocol or strategy digest
that is not the approved one, a report whose own digest does not match, a
holdout that was not run, or a status outside the V2 set. No verdict is
actionable; only a pre-registered forward pass can make signals actionable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, fields
from datetime import UTC, datetime
from importlib import import_module
from typing import Any
from uuid import UUID, uuid5

from trading_platform_api.contracts.serialization import canonical_sha256
from trading_platform_api.research.carry import digest
from trading_platform_api.research.protocol_verdict import CandidateVerdict, StudyFile
from trading_platform_api.research.provenance import (
    ProvenanceError,
    check_report_provenance,
)

V2_VERDICT_NAMESPACE = UUID("6d1f9c3a-2e4b-5a87-9c60-4f2b8e1d7a35")
FUTURES_XS_TREND = "FUTURES_XS_TREND"
# #679: F-VT (futures-vt-trend v1) on the same V2 record.
FUTURES_VT_TREND = "FUTURES_VT_TREND"
V2_REPORT_KINDS = frozenset({FUTURES_XS_TREND, FUTURES_VT_TREND})
# UNAVAILABLE: no verdict, required data missing (owner-answer:fxs-mark-gaps).
V2_STATUSES = frozenset({"PASS_TO_FORWARD", "FAIL", "UNDERPOWERED", "UNAVAILABLE"})
_DIGEST = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Times must be timezone-aware.")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class V2StudyVerdictRecord:
    report_sha256: str
    report_self_sha256: str
    report_kind: str
    protocol_id: str
    protocol_version: str
    protocol_sha256: str
    code_commit: str
    ledger_sha256: str
    ledger_n: int
    deflated_sharpe_trials: int
    candidates: tuple[CandidateVerdict, ...]
    files: tuple[StudyFile, ...]
    recorded_at: datetime
    verdict_id: UUID = field(init=False)
    content_sha256: str = field(init=False)
    contract_id: str = field(default="C-109", init=False)
    schema_version: str = field(default="4", init=False)
    profile: str = field(default="PERSONAL_RESEARCH", init=False)
    operating_mode: str = field(default="RESEARCH", init=False)
    origin: str = field(default="LOCAL_OWNER_IMPORT", init=False)
    dirty: bool = field(default=False, init=False)
    actionable: bool = field(default=False, init=False)
    qualification_authorized: bool = field(default=False, init=False)
    approval_authorized: bool = field(default=False, init=False)
    execution_authorized: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        for name in (
            "report_sha256",
            "report_self_sha256",
            "protocol_sha256",
            "ledger_sha256",
        ):
            if not _DIGEST.fullmatch(str(getattr(self, name))):
                raise ValueError(f"{name} must be a sha256.")
        if not _COMMIT.fullmatch(str(self.code_commit)):
            raise ValueError("code_commit must be a full 40-hex git SHA.")
        if self.report_kind not in V2_REPORT_KINDS:
            raise ValueError("Unknown V2 study report kind.")
        for name in ("ledger_n", "deflated_sharpe_trials"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer.")
        if self.deflated_sharpe_trials < self.ledger_n:
            raise ValueError("The trial count cannot be below the ledger N.")
        if not self.protocol_id or not self.protocol_version:
            raise ValueError("The protocol id and version are required.")
        candidates = self.candidates
        if (
            type(candidates) is not tuple
            or not 1 <= len(candidates) <= 20
            or any(type(item) is not CandidateVerdict for item in candidates)
        ):
            raise ValueError("Between 1 and 20 candidate verdicts are required.")
        if len({item.candidate_id for item in candidates}) != len(candidates):
            raise ValueError("Candidate ids must be unique.")
        for item in candidates:
            if item.status not in V2_STATUSES:
                raise ValueError(f"Unknown V2 verdict status {item.status!r}.")
        if (
            type(self.files) is not tuple
            or not 1 <= len(self.files) <= 128
            or any(type(item) is not StudyFile for item in self.files)
        ):
            raise ValueError("Between 1 and 128 bound input files are required.")
        object.__setattr__(self, "recorded_at", _utc(self.recorded_at))
        object.__setattr__(
            self,
            "verdict_id",
            uuid5(V2_VERDICT_NAMESPACE, "C-109:4:" + self.report_sha256),
        )
        material = {
            f.name: getattr(self, f.name)
            for f in fields(self)
            if f.name not in {"verdict_id", "content_sha256"}
        }
        object.__setattr__(self, "content_sha256", canonical_sha256(material))


def is_v2_report(report: dict[str, Any]) -> bool:
    return report.get("report_type") in V2_REPORT_KINDS


def v2_verdict_from_report(
    report: dict[str, Any], *, report_sha256: str, recorded_at: datetime
) -> V2StudyVerdictRecord:
    """Build the C-109v4 record of an F-XS or F-VT report; fails closed."""
    kind = report.get("report_type")
    if kind not in V2_REPORT_KINDS:
        raise ValueError("Not a V2 study report.")
    module = "vt_trend" if kind == FUTURES_VT_TREND else "xs_trend"
    study: Any = import_module(f"trading_platform_api.research.{module}")
    CANDIDATES, PROTOCOL = study.CANDIDATES, study.PROTOCOL
    strategy_digests = study.strategy_digests

    try:
        check_report_provenance(report)
    except ProvenanceError as exc:
        raise ValueError(str(exc)) from exc
    block = report["provenance"]
    if (
        report.get("protocol_sha256") != PROTOCOL.content_sha256
        or digest(report.get("protocol")) != PROTOCOL.content_sha256
        or block["protocol_sha256"] != PROTOCOL.content_sha256
    ):
        raise ValueError(
            f"The report's protocol digest is not {PROTOCOL.protocol_id} v1."
        )
    strategies = strategy_digests()
    if (
        report.get("strategy_sha256") != strategies
        or block["strategy_sha256"] != strategies
    ):
        raise ValueError("The report's strategy digests are not the approved ones.")
    claimed = report.get("report_sha256")
    body = {key: value for key, value in report.items() if key != "report_sha256"}
    if type(claimed) is not str or claimed != digest(body):
        raise ValueError("The report's own report_sha256 does not match its content.")
    holdout = report.get("holdout")
    # F-VT's conditional holdout: when no base qualifies, the development
    # verdicts are final and H stays unseen (NOT_ALLOWED).
    final_without_holdout = (
        kind == FUTURES_VT_TREND
        and type(holdout) is dict
        and holdout.get("status") == "NOT_ALLOWED"
    )
    if type(holdout) is not dict or (
        "candidates" not in holdout and not final_without_holdout
    ):
        raise ValueError("The holdout was not run: no verdict to record.")
    verdicts = report.get("verdicts")
    if type(verdicts) is not dict:
        raise ValueError("The report has no verdicts.")
    candidates = []
    for item in CANDIDATES:
        verdict = verdicts.get(item.candidate_id)
        if type(verdict) is not dict:
            raise ValueError(f"No verdict for {item.candidate_id}.")
        if verdict.get("actionable") is not False:
            raise ValueError("A V2 verdict is never actionable.")
        candidates.append(
            CandidateVerdict(
                candidate_id=item.candidate_id,
                strategy_id=item.strategy_id,
                strategy_version=str(item.version),
                strategy_sha256=strategies[item.candidate_id],
                status=str(verdict.get("status")),
                reasons=(str(verdict.get("reason")),),
            )
        )
    files = tuple(
        StudyFile(
            "inputs",
            name.split("/", 1)[0] if "/" in name else "ALL",
            name.split("/", 1)[1] if "/" in name else name,
            value,
        )
        for name, value in sorted(block["inputs"].items())
    )
    return V2StudyVerdictRecord(
        report_sha256=report_sha256,
        report_self_sha256=claimed,
        report_kind=kind,
        protocol_id=str(report["protocol"]["protocol_id"]),
        protocol_version=str(report["protocol"]["version"]),
        protocol_sha256=PROTOCOL.content_sha256,
        code_commit=block["code_commit"],
        ledger_sha256=block["ledger_sha256"],
        ledger_n=block["ledger_n"],
        deflated_sharpe_trials=int(report["deflated_sharpe_trials"]),
        candidates=tuple(candidates),
        files=files,
        recorded_at=recorded_at,
    )
