"""C-109v2: an owner-imported verdict of a pre-registered non-v2 study (RV1, #621).

``claude-correction:rv1-study-verdict-import`` on #516: the carry study
(``funding-carry-8h`` v1, protocol ``futures-carry-holdout`` v1) and the gold
study (``gold-study`` v1) write reports that C-109v1 (protocol v2 walk-forward
studies only) refuses. Schema 2 stores, per imported report: the exact report
bytes digest, its kind, protocol id/version/digest, the verdict of every
candidate with its strategy digest, every bound data file digest and the
report date. Each kind is checked against its own frozen definitions; anything
else fails closed with a specific reason.

``intraday-futures-v1`` (IF1) has no runner or report format yet; its importer
is added with its runner, so an IF1 report is refused here as unknown.

Research evidence only: it grants no qualification, approval or execution
authority and never feeds the forward stage of a protocol v2 candidate.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Any
from uuid import UUID, uuid5

from trading_platform_api.contracts.serialization import canonical_sha256
from trading_platform_api.research.study_verdict import _digest, _text, utc

PROTOCOL_VERDICT_NAMESPACE = UUID("3e9b6a52-71c4-5d0f-a8e3-2b5c9d1f7e64")
MAX_FILES = 64
MAX_CANDIDATES = 20
FUTURES_CARRY = "FUTURES_CARRY"
GOLD_STUDY = "GOLD_STUDY"
# FW1 item 5 (claude-correction:fw1-additions, #638): the Spot candidate
# tournament v1 report. One entry per candidate (overall verdict, with each
# set's hurdle result as a reason) plus one per candidate for the S5 gold check.
TOURNAMENT = "SPOT_CANDIDATE_TOURNAMENT"
# Each tournament row's role has its own statuses (Codex review on #640).
TOURNAMENT_OVERALL = frozenset(
    {"TOURNAMENT_PASS", "PROVISIONAL_PASS", "FAIL", "INCONCLUSIVE"}
)
TOURNAMENT_GOLD = frozenset(
    {"GOLD_PASS", "GOLD_FAIL", "GOLD_INCONCLUSIVE", "UNAVAILABLE"}
)
# FW1 item 8 (claude-correction:fw1-spot-trend-holdout, #516): the protocol
# v1 ``spot-trend-holdout`` report of ``ema-trend-atr-stop`` v1. The digests
# are the frozen definitions the operator recomputed at f29ca2d; the report
# records no code commit, and the record says so instead of inferring one.
SPOT_TREND_HOLDOUT = "SPOT_TREND_HOLDOUT"
SPOT_TREND_PROTOCOL_SHA256 = "4ab04210f174187f2a1aa2cafcd98182099ece64f0e6601161a36352c5a6bac5"  # pragma: allowlist secret
SPOT_TREND_STRATEGY_SHA256 = "534253499a2fd5e5dc605b7c7c0f5dcac4a59c1a14ac11f75ac85bc169b05e9a"  # pragma: allowlist secret
CODE_COMMIT_NOT_RECORDED = "code_commit: not recorded in report"
CANDIDATE_STATUSES = {
    FUTURES_CARRY: frozenset({"PASS", "FAIL", "INCONCLUSIVE", "UNAVAILABLE"}),
    GOLD_STUDY: frozenset({"GOLD_HIST_PASS", "FAIL", "INCONCLUSIVE"}),
    SPOT_TREND_HOLDOUT: frozenset({"PASS", "FAIL", "INCONCLUSIVE"}),
    TOURNAMENT: frozenset(
        {
            "TOURNAMENT_PASS",
            "PROVISIONAL_PASS",
            "FAIL",
            "INCONCLUSIVE",
            "GOLD_PASS",
            "GOLD_FAIL",
            "GOLD_INCONCLUSIVE",
            "UNAVAILABLE",
        }
    ),
}


@dataclass(frozen=True, slots=True)
class StudyFile:
    """One data file the report binds, by its SHA-256."""

    data_set: str
    symbol: str
    dataset: str
    content_sha256: str

    def __post_init__(self) -> None:
        _text("data_set", self.data_set, 32)
        _text("symbol", self.symbol, 32)
        _text("dataset", self.dataset, 64)
        _digest("file content_sha256", self.content_sha256)


@dataclass(frozen=True, slots=True)
class CandidateVerdict:
    candidate_id: str
    strategy_id: str
    strategy_version: str
    strategy_sha256: str
    status: str
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        for name in ("candidate_id", "strategy_id", "strategy_version", "status"):
            _text(name, getattr(self, name))
        _digest("strategy_sha256", self.strategy_sha256)
        if type(self.reasons) is not tuple or len(self.reasons) > 50:
            raise ValueError("Candidate reasons must be a bounded tuple.")
        for reason in self.reasons:
            _text("candidate reason", reason, 500)


@dataclass(frozen=True, slots=True)
class ProtocolStudyVerdictRecord:
    report_sha256: str
    report_kind: str
    report_created_at: datetime | None
    report_self_sha256: str | None
    protocol_id: str
    protocol_version: str
    protocol_sha256: str
    candidates: tuple[CandidateVerdict, ...]
    files: tuple[StudyFile, ...]
    recorded_at: datetime
    verdict_id: UUID = field(init=False)
    content_sha256: str = field(init=False)
    contract_id: str = field(default="C-109", init=False)
    schema_version: str = field(default="2", init=False)
    profile: str = field(default="PERSONAL_SPOT_RESEARCH", init=False)
    operating_mode: str = field(default="RESEARCH", init=False)
    origin: str = field(default="LOCAL_OWNER_IMPORT", init=False)
    qualification_authorized: bool = field(default=False, init=False)
    approval_authorized: bool = field(default=False, init=False)
    execution_authorized: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        _digest("report_sha256", self.report_sha256)
        _digest("protocol_sha256", self.protocol_sha256)
        if self.report_self_sha256 is not None:
            _digest("report_self_sha256", self.report_self_sha256)
        if self.report_kind not in CANDIDATE_STATUSES:
            raise ValueError("Unknown study report kind.")
        object.__setattr__(self, "recorded_at", utc(self.recorded_at))
        if self.report_created_at is not None:
            object.__setattr__(self, "report_created_at", utc(self.report_created_at))
        _text("protocol_id", self.protocol_id)
        _text("protocol_version", self.protocol_version)
        candidates = self.candidates
        if (
            type(candidates) is not tuple
            or not 1 <= len(candidates) <= MAX_CANDIDATES
            or any(type(item) is not CandidateVerdict for item in candidates)
        ):
            raise ValueError("Between 1 and 20 candidate verdicts are required.")
        if len({item.candidate_id for item in candidates}) != len(candidates):
            raise ValueError("Candidate ids must be unique.")
        allowed = CANDIDATE_STATUSES[self.report_kind]
        for item in candidates:
            if self.report_kind == TOURNAMENT:
                allowed = (
                    TOURNAMENT_GOLD
                    if item.candidate_id.endswith("-S5")
                    else TOURNAMENT_OVERALL
                )
            if item.status not in allowed:
                raise ValueError(
                    f"Unknown {self.report_kind} verdict status {item.status!r}."
                )
        files = self.files
        if (
            type(files) is not tuple
            or not 1 <= len(files) <= MAX_FILES
            or any(type(item) is not StudyFile for item in files)
        ):
            raise ValueError("Between 1 and 64 bound data files are required.")
        object.__setattr__(
            self,
            "verdict_id",
            uuid5(PROTOCOL_VERDICT_NAMESPACE, "C-109:2:" + self.report_sha256),
        )
        material = {
            f.name: getattr(self, f.name)
            for f in fields(self)
            if f.name not in {"verdict_id", "content_sha256"}
        }
        object.__setattr__(self, "content_sha256", canonical_sha256(material))


def _reasons(value: object) -> tuple[str, ...]:
    if type(value) is not list or any(type(item) is not str for item in value):
        raise ValueError("Verdict reasons must be a list of text.")
    return tuple(value)


def _carry(
    report: dict[str, Any], report_sha256: str, recorded_at: datetime
) -> ProtocolStudyVerdictRecord:
    from trading_platform_api.research.carry import PROTOCOL, STRATEGY, digest

    strategy_sha256, protocol_sha256 = digest(STRATEGY), digest(PROTOCOL)
    binding = report.get("binding")
    if type(binding) is not dict:
        raise ValueError("The carry report lacks its binding.")
    if (
        binding.get("strategy_sha256") != strategy_sha256
        or digest(report.get("strategy")) != strategy_sha256
    ):
        raise ValueError("The carry report's strategy digest does not match v1.")
    if (
        binding.get("protocol_sha256") != protocol_sha256
        or digest(report.get("protocol")) != protocol_sha256
    ):
        raise ValueError("The carry report's protocol digest does not match v1.")
    claimed = report.get("report_sha256")
    body = {key: value for key, value in report.items() if key != "report_sha256"}
    if claimed != digest(body):
        raise ValueError(
            "The carry report's own report_sha256 does not match its content."
        )
    verdict = report.get("verdict")
    if type(verdict) is not dict:
        raise ValueError("The carry report has no verdict.")
    files: list[StudyFile] = []
    for name in ("development", "holdout", "unseen"):
        summary = report.get(name)
        if type(summary) is not dict or "status" not in summary:
            raise ValueError(f"The carry report lacks its {name} set.")
        if summary["status"] != "AVAILABLE":
            continue
        datasets = summary.get("datasets")
        if type(datasets) is not dict or not datasets:
            raise ValueError(f"The carry {name} set lists no data files.")
        for symbol, digests in sorted(datasets.items()):
            if type(digests) is not dict or not digests:
                raise ValueError(f"The carry {name} {symbol} files are missing.")
            files.extend(
                StudyFile(name, symbol, kind, value)
                for kind, value in sorted(digests.items())
            )
    if binding.get("margin_sha256") is not None:
        files.append(
            StudyFile("binding", "ALL", "margin-tiers", binding["margin_sha256"])
        )
    protocol = report["protocol"]
    return ProtocolStudyVerdictRecord(
        report_sha256=report_sha256,
        report_kind=FUTURES_CARRY,
        report_created_at=None,  # the carry report records no creation time
        report_self_sha256=claimed,
        protocol_id=str(protocol["protocol_id"]),
        protocol_version=str(protocol["version"]),
        protocol_sha256=protocol_sha256,
        candidates=(
            CandidateVerdict(
                candidate_id=str(STRATEGY["strategy_id"]),
                strategy_id=str(STRATEGY["strategy_id"]),
                strategy_version=str(STRATEGY["version"]),
                strategy_sha256=strategy_sha256,
                status=str(verdict.get("status")),
                reasons=_reasons(verdict.get("reasons")),
            ),
        ),
        files=tuple(files),
        recorded_at=recorded_at,
    )


def _gold(
    report: dict[str, Any], report_sha256: str, recorded_at: datetime
) -> ProtocolStudyVerdictRecord:
    from trading_platform_api.research.gold_study import (
        GOLD_CANDIDATES,
        GoldStudyProtocol,
    )
    from trading_platform_api.research.report import _jsonable

    protocol = GoldStudyProtocol()
    described = report.get("protocol")
    if (
        type(described) is not dict
        or described.get("protocol_id") != protocol.protocol_id
        or described.get("version") != protocol.version
        or described.get("content_sha256") != protocol.content_sha256
    ):
        raise ValueError("The gold report's protocol digest does not match v1.")
    expected = {cid: strategy for cid, strategy in GOLD_CANDIDATES}
    rows = report.get("candidates")
    if type(rows) is not list:
        raise ValueError("The gold report lists no candidates.")
    candidates: list[CandidateVerdict] = []
    for row in rows:
        cid = row["candidate_id"]
        strategy = expected.get(cid)
        if strategy is None:
            raise ValueError(f"Gold candidate {cid!r} is not the pre-registered rule.")
        # The full description must equal the frozen rule, not only its digest.
        frozen = _jsonable(
            {
                **strategy.describe(),
                "timeframe": protocol.timeframe,
                "content_sha256": strategy.content_sha256,
            }
        )
        if row["strategy"] != frozen:
            raise ValueError(f"Gold candidate {cid!r} is not the pre-registered rule.")
        candidates.append(
            CandidateVerdict(
                candidate_id=cid,
                strategy_id=strategy.strategy_id,
                strategy_version=str(frozen["version"]),
                strategy_sha256=strategy.content_sha256,
                status=str(row["verdict"]["status"]),
                reasons=_reasons(row["verdict"]["reasons"]),
            )
        )
    if sorted(item.candidate_id for item in candidates) != sorted(expected):
        raise ValueError("The gold report must list G1, G2 and G3 exactly once.")
    dataset = report.get("dataset")
    if type(dataset) is not dict:
        raise ValueError("The gold report lacks its dataset.")
    if (dataset.get("symbol"), dataset.get("timeframe")) != (
        protocol.symbol,
        protocol.timeframe,
    ):
        raise ValueError("The gold report's dataset is not PAXGUSDT 4h.")
    files = [
        StudyFile(
            "GU+GD", protocol.symbol, "spot_4h", str(dataset.get("content_sha256"))
        )
    ]
    gi = report.get("GI_informational")
    if type(gi) is dict and gi.get("status") == "INFORMATIONAL_NEVER_JUDGED":
        for kind, key in (
            ("perp_klines_1h", "perp_klines_sha256"),
            ("funding", "funding_sha256"),
        ):
            files.append(StudyFile("GI", protocol.gi_symbol, kind, gi["files"][key]))
        files.append(
            StudyFile("GI", protocol.symbol, "spot_1h", gi["files"]["paxg_1h_sha256"])
        )
    created = report.get("created_at")
    if type(created) is not str:
        raise ValueError("The gold report lacks its creation time.")
    return ProtocolStudyVerdictRecord(
        report_sha256=report_sha256,
        report_kind=GOLD_STUDY,
        report_created_at=datetime.fromisoformat(created.replace("Z", "+00:00")),
        report_self_sha256=None,
        protocol_id=protocol.protocol_id,
        protocol_version=str(protocol.version),
        protocol_sha256=protocol.content_sha256,
        candidates=tuple(candidates),
        files=tuple(files),
        recorded_at=recorded_at,
    )


def _tournament(
    report: dict[str, Any], report_sha256: str, recorded_at: datetime
) -> ProtocolStudyVerdictRecord:
    from trading_platform_api.research.report import _jsonable
    from trading_platform_api.research.strategy import TOURNAMENT_CANDIDATES
    from trading_platform_api.research.tournament import TournamentProtocol

    protocol = TournamentProtocol()
    frozen_protocol = _jsonable(
        {**protocol.describe(), "content_sha256": protocol.content_sha256}
    )
    if report.get("protocol") != frozen_protocol:
        raise ValueError(
            "The tournament report's protocol is not the pre-registered v1 "
            "(description or digest differs)."
        )
    expected = dict(TOURNAMENT_CANDIDATES)
    rows = report.get("candidates")
    if type(rows) is not list:
        raise ValueError("The tournament report lists no candidates.")
    candidates: list[CandidateVerdict] = []
    for row in rows:
        cid = row["candidate_id"]
        strategy = expected.get(cid)
        frozen = (
            None
            if strategy is None
            else _jsonable(
                {**strategy.describe(), "content_sha256": strategy.content_sha256}
            )
        )
        if strategy is None or row["strategy"] != frozen:
            raise ValueError(
                f"Tournament candidate {cid!r} is not the pre-registered rule."
            )
        reasons = list(_reasons(row["verdict"]["reasons"]))
        for name, label in (("S1", "H1"), ("S2", "H2"), ("S3", "H3")):
            item = row["sets"].get(name)
            hurdle = None if type(item) is not dict else item.get("hurdle")
            if type(hurdle) is dict:
                met = "PASS" if hurdle.get("met") is True else "FAIL"
                detail = ", ".join(_reasons(hurdle.get("reasons")))
                reasons.append(f"{name} {label} {met}: {detail}")
            elif type(item) is dict:
                reasons.append(f"{name} {item.get('status', 'UNAVAILABLE')}")
        common = {
            "strategy_id": strategy.strategy_id,
            "strategy_version": str(strategy.version),
            "strategy_sha256": strategy.content_sha256,
        }
        candidates.append(
            CandidateVerdict(
                candidate_id=cid,
                status=str(row["verdict"]["status"]),
                reasons=tuple(reasons),
                **common,
            )
        )
        gold = row["gold_verdict"]
        candidates.append(
            CandidateVerdict(
                candidate_id=f"{cid}-S5",
                status=str(gold["status"]),
                reasons=_reasons(gold["reasons"]),
                **common,
            )
        )
    if sorted(
        item.candidate_id for item in candidates if "-" not in item.candidate_id
    ) != sorted(expected):
        raise ValueError("The tournament report must list C1 to C9 exactly once.")
    data = report.get("datasets")
    if type(data) is not dict:
        raise ValueError("The tournament report lacks its datasets.")
    included = {
        "S1": data["S1"],
        "S2": data["S2"]["included"],
        "S3": data["S3"]["included"],
        "S5": data["S5"]["included"],
    }
    files = [
        StudyFile(
            name,
            str(item["symbol"]),
            f"spot_{item['timeframe']}",
            str(item["content_sha256"]),
        )
        for name, items in included.items()
        for item in items
    ]
    created = report.get("created_at")
    if type(created) is not str:
        raise ValueError("The tournament report lacks its creation time.")
    return ProtocolStudyVerdictRecord(
        report_sha256=report_sha256,
        report_kind=TOURNAMENT,
        report_created_at=datetime.fromisoformat(created.replace("Z", "+00:00")),
        report_self_sha256=None,
        protocol_id=protocol.protocol_id,
        protocol_version=str(protocol.version),
        protocol_sha256=protocol.content_sha256,
        candidates=tuple(candidates),
        files=tuple(files),
        recorded_at=recorded_at,
    )


def _spot_trend(
    report: dict[str, Any], report_sha256: str, recorded_at: datetime
) -> ProtocolStudyVerdictRecord:
    """``spot-trend-holdout`` v1 / ``ema-trend-atr-stop`` v1 (``report.run_study``)."""
    from trading_platform_api.research.evaluation import EvaluationProtocol
    from trading_platform_api.research.report import METHOD_VERSION
    from trading_platform_api.research.strategy import EmaTrendAtrStop

    protocol, strategy = EvaluationProtocol(), EmaTrendAtrStop()
    # Both frozen digests must still be what the operator verified at f29ca2d.
    if (
        protocol.content_sha256 != SPOT_TREND_PROTOCOL_SHA256
        or strategy.content_sha256 != SPOT_TREND_STRATEGY_SHA256
    ):
        raise ValueError("The frozen spot-trend-holdout v1 definitions changed.")
    if report.get("method_version") != METHOD_VERSION:
        raise ValueError(f"The report's method is not {METHOD_VERSION}.")
    if report.get("protocol") != {
        **protocol.describe(),
        "content_sha256": SPOT_TREND_PROTOCOL_SHA256,
    }:
        raise ValueError(
            "The report's protocol is not the frozen spot-trend-holdout v1."
        )
    if report.get("strategy") != {
        **strategy.describe(),
        "content_sha256": SPOT_TREND_STRATEGY_SHA256,
    }:
        raise ValueError(
            "The report's strategy is not the frozen ema-trend-atr-stop v1."
        )
    verdict = report["verdict"]
    status = verdict["status"]
    if status not in CANDIDATE_STATUSES[SPOT_TREND_HOLDOUT]:
        raise ValueError(f"Unknown spot-trend-holdout verdict status {status!r}.")
    datasets = report["datasets"]
    if type(datasets) is not list or not datasets:
        raise ValueError("The report lists no datasets.")
    intervals = {str(item["timeframe"]) for item in datasets}
    if len(intervals) != 1:
        raise ValueError("The report's datasets are not all one timeframe.")
    files = [
        StudyFile(
            "development+holdout",
            str(item["symbol"]),
            f"spot_{item['timeframe']}",
            str(item["content_sha256"]),
        )
        for item in datasets
    ]
    created = report.get("created_at")
    if type(created) is not str:
        raise ValueError("The report lacks its creation time.")
    return ProtocolStudyVerdictRecord(
        report_sha256=report_sha256,
        report_kind=SPOT_TREND_HOLDOUT,
        report_created_at=datetime.fromisoformat(created.replace("Z", "+00:00")),
        report_self_sha256=None,
        protocol_id=protocol.protocol_id,
        protocol_version=str(protocol.version),
        protocol_sha256=SPOT_TREND_PROTOCOL_SHA256,
        candidates=(
            CandidateVerdict(
                candidate_id=strategy.strategy_id,
                strategy_id=strategy.strategy_id,
                strategy_version=str(strategy.version),
                strategy_sha256=SPOT_TREND_STRATEGY_SHA256,
                status=status,
                reasons=_reasons(verdict["reasons"]) + (CODE_COMMIT_NOT_RECORDED,),
            ),
        ),
        files=tuple(files),
        recorded_at=recorded_at,
    )


# The judged data sets of each kind (informational sets such as gold's GI and
# the carry margin binding are not instruments of the verdict).
_JUDGED_SETS = {
    FUTURES_CARRY: ("development", "holdout", "unseen"),
    GOLD_STUDY: ("GU+GD",),
    TOURNAMENT: ("S1", "S2", "S3", "S5"),
    SPOT_TREND_HOLDOUT: ("development+holdout",),
}


def served_scope(record: ProtocolStudyVerdictRecord) -> dict[str, Any]:
    """FW1 item 6 (claude-correction:fw1-additions): the verdict's timeframe
    and the real symbols of each judged set, as stored; never "ALL"."""
    sets = _JUDGED_SETS[record.report_kind]
    by_set: dict[str, list[str]] = {}
    for item in record.files:
        if item.data_set in sets and item.symbol != "ALL":
            symbols = by_set.setdefault(item.data_set, [])
            if item.symbol not in symbols:
                symbols.append(item.symbol)
    if record.report_kind == FUTURES_CARRY:
        # Carry trades on 1h data; decisions at the 00/08/16 UTC settlements.
        timeframe: str | None = "1h"
    else:
        intervals = {
            item.dataset.removeprefix("spot_")
            for item in record.files
            if item.data_set in sets and item.dataset.startswith("spot_")
        }
        timeframe = intervals.pop() if len(intervals) == 1 else None
    instruments: list[str] = []
    for symbols in by_set.values():
        instruments.extend(s for s in symbols if s not in instruments)
    return {
        "timeframe": timeframe,
        "instruments": instruments,
        "instruments_by_set": by_set,
    }


def report_kind(report: dict[str, Any]) -> str | None:
    """FUTURES_CARRY, GOLD_STUDY, TOURNAMENT, SPOT_TREND_HOLDOUT or None."""
    if report.get("report_type") == "LEAN_SPOT_STRATEGY_STUDY":
        return SPOT_TREND_HOLDOUT
    if report.get("report_type") == GOLD_STUDY:
        return GOLD_STUDY
    if report.get("report_type") == TOURNAMENT:
        return TOURNAMENT
    strategy = report.get("strategy")
    if (
        "report_type" not in report
        and type(strategy) is dict
        and strategy.get("strategy_id") == "funding-carry-8h"
        and "binding" in report
    ):
        return FUTURES_CARRY
    return None


def protocol_verdict_from_report(
    report: dict[str, Any], *, report_sha256: str, recorded_at: datetime
) -> ProtocolStudyVerdictRecord:
    """Build a C-109v2 record; fails closed on any mismatch or malformed part."""
    kind = report_kind(report)
    try:
        if kind == FUTURES_CARRY:
            return _carry(report, report_sha256, recorded_at)
        if kind == GOLD_STUDY:
            return _gold(report, report_sha256, recorded_at)
        if kind == TOURNAMENT:
            return _tournament(report, report_sha256, recorded_at)
        if kind == SPOT_TREND_HOLDOUT:
            return _spot_trend(report, report_sha256, recorded_at)
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError(f"The {kind} report is incomplete or malformed.") from exc
    raise ValueError("Not a recognised study report.")
