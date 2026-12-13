"""C-109v3: the hurdle rows an imported study report states (FW1 item 3, #638).

Owner decision on #638 ("C-109 schema 3 + re-import"): each imported verdict
gets a structured list of hurdles (name, value, comparator, threshold, met),
taken from the imported report and never recomputed:

- ``value`` is the figure in the report's evidence section, as written;
- ``threshold`` is the report's own protocol field, or the fixed constant of
  the pre-registered rule where the rule has no protocol field (``0`` for
  "> 0" checks, ``3`` for the carry windows rule), or the report's buy-and-hold
  / naive-carry figure for the risk-adjusted comparison;
- ``met`` is whether that hurdle's failure code is absent from the report's
  own reasons for that set; it is null when the report did not evaluate or
  does not attribute that hurdle (for example a verdict that stopped at the
  sample check, or an unavailable set).

A value the report does not contain is null. The record links the C-109v1 or
v2 verdict of the same report bytes; identity is UUIDv5 of the report digest.
Research evidence only: no qualification, approval or execution authority.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, fields
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid5

from trading_platform_api.contracts.serialization import canonical_sha256
from trading_platform_api.research.protocol_verdict import (
    FUTURES_CARRY,
    GOLD_STUDY,
    INTRADAY_FUTURES,
    PROTOCOL_VERDICT_NAMESPACE,
    SPOT_TREND_HOLDOUT,
    TOURNAMENT,
    ProtocolStudyVerdictRecord,
    report_kind,
)
from trading_platform_api.research.study_verdict import (
    VERDICT_NAMESPACE,
    StudyVerdictRecord,
    _digest,
    _text,
    utc,
)
from trading_platform_api.research.v2_verdict_record import (
    FUTURES_VT_TREND,
    FUTURES_XS_TREND,
    V2_VERDICT_NAMESPACE,
    V2StudyVerdictRecord,
)

HURDLES_NAMESPACE = UUID("5d7a3c18-9e42-5b6f-8c31-4f0b2e9a6d57")
UNAVAILABLE_TEXT = "Unavailable: re-import for hurdles"
MAX_ROWS = 400
COMPARATORS = frozenset({">", ">=", "<="})
_VERDICT_NAMESPACES = {
    "1": VERDICT_NAMESPACE,
    "2": PROTOCOL_VERDICT_NAMESPACE,
    "4": V2_VERDICT_NAMESPACE,  # #662: V2 study verdicts (F-XS)
}


def _decimal_text(name: str, value: object) -> None:
    if value is None:
        return
    if type(value) is not str or not value or len(value) > 64:
        raise ValueError(f"Hurdle {name} must be bounded decimal text or null.")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"Hurdle {name} must be a decimal.") from exc
    if not number.is_finite():
        raise ValueError(f"Hurdle {name} must be finite.")


@dataclass(frozen=True, slots=True)
class HurdleRow:
    candidate_id: str
    data_set: str
    hurdle: str
    value: str | None
    comparator: str
    threshold: str | None
    met: bool | None

    def __post_init__(self) -> None:
        _text("candidate_id", self.candidate_id)
        _text("data_set", self.data_set, 32)
        _text("hurdle", self.hurdle, 96)
        _decimal_text("value", self.value)
        _decimal_text("threshold", self.threshold)
        if self.comparator not in COMPARATORS:
            raise ValueError("Unknown hurdle comparator.")
        if self.met is not None and type(self.met) is not bool:
            raise ValueError("Hurdle met must be true, false or null.")


@dataclass(frozen=True, slots=True)
class VerdictHurdlesRecord:
    report_sha256: str
    verdict_schema_version: str
    verdict_id: UUID
    rows: tuple[HurdleRow, ...]
    recorded_at: datetime
    hurdles_id: UUID = field(init=False)
    content_sha256: str = field(init=False)
    contract_id: str = field(default="C-109", init=False)
    schema_version: str = field(default="3", init=False)
    profile: str = field(default="PERSONAL_SPOT_RESEARCH", init=False)
    operating_mode: str = field(default="RESEARCH", init=False)
    origin: str = field(default="LOCAL_OWNER_IMPORT", init=False)
    qualification_authorized: bool = field(default=False, init=False)
    approval_authorized: bool = field(default=False, init=False)
    execution_authorized: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        _digest("report_sha256", self.report_sha256)
        namespace = _VERDICT_NAMESPACES.get(self.verdict_schema_version)
        if namespace is None:
            raise ValueError("Hurdles link a C-109 schema 1, 2 or 4 verdict only.")
        expected = uuid5(
            namespace, f"C-109:{self.verdict_schema_version}:{self.report_sha256}"
        )
        if type(self.verdict_id) is not UUID or self.verdict_id != expected:
            raise ValueError("The hurdles do not link the verdict of the same report.")
        rows = self.rows
        if (
            type(rows) is not tuple
            or not 1 <= len(rows) <= MAX_ROWS
            or any(type(item) is not HurdleRow for item in rows)
        ):
            raise ValueError(f"Between 1 and {MAX_ROWS} hurdle rows are required.")
        keys = [(item.candidate_id, item.data_set, item.hurdle) for item in rows]
        if len(set(keys)) != len(keys):
            raise ValueError("Hurdle rows must be unique per candidate and set.")
        object.__setattr__(self, "recorded_at", utc(self.recorded_at))
        object.__setattr__(
            self,
            "hurdles_id",
            uuid5(HURDLES_NAMESPACE, "C-109:3:" + self.report_sha256),
        )
        material = {
            f.name: getattr(self, f.name)
            for f in fields(self)
            if f.name not in {"hurdles_id", "content_sha256"}
        }
        object.__setattr__(self, "content_sha256", canonical_sha256(material))


# ---- reading the report (never computing) ----------------------------------


def _at(source: object, *path: str) -> object:
    """The value at ``path``, or None when the report does not contain it."""
    for key in path:
        if type(source) is not dict:
            return None
        source = source.get(key)
    return source


def _figure(value: object) -> str | None:
    """A report figure as written (Decimal text or integer); null if absent."""
    if value is None:
        return None
    if type(value) is int:
        return str(value)
    if type(value) is str:
        _decimal_text("value", value)
        return value
    raise ValueError("A hurdle figure in the report is not a number.")


Met = Callable[[str], bool | None]


def _absent(reasons: Iterable[str], evaluated: bool) -> Met:
    """met = the hurdle's failure code is absent from the set's own reasons."""
    listed = tuple(reasons)

    def met(code: str) -> bool | None:
        if not evaluated:
            return None
        return not any(
            item == code or item.startswith((code + ":", code + " ")) for item in listed
        )

    return met


def _never(code: str) -> bool | None:
    return None


def _reasons(value: object) -> tuple[str, ...]:
    if type(value) is not list or any(type(item) is not str for item in value):
        raise ValueError("The report's reasons must be a list of text.")
    return tuple(value)


class _Rows:
    def __init__(self) -> None:
        self.rows: list[HurdleRow] = []

    def add(
        self,
        candidate: str,
        data_set: str,
        hurdle: str,
        value: object,
        comparator: str,
        threshold: object,
        met: bool | None,
    ) -> None:
        self.rows.append(
            HurdleRow(
                candidate_id=candidate,
                data_set=data_set,
                hurdle=hurdle,
                value=_figure(value),
                comparator=comparator,
                threshold=_figure(threshold),
                met=met,
            )
        )


def _common(
    rows: _Rows,
    cid: str,
    name: str,
    evidence: object,
    minimum: object,
    met: Met,
    *,
    trades_met: bool | None,
    benchmark: str = "BUY_AND_HOLD",
    benchmark_key: str = "buy_and_hold_portfolio",
    benchmark_code: str = "DOES_NOT_BEAT_BUY_AND_HOLD_RISK_ADJUSTED",
) -> None:
    """Trades, expectancy and return/drawdown vs buy-and-hold rows."""
    rows.add(
        cid,
        name,
        "MIN_TRADES",
        _at(evidence, "pooled", "trades"),
        ">=",
        minimum,
        trades_met,
    )
    rows.add(
        cid,
        name,
        "EXPECTANCY_AFTER_COSTS",
        _at(evidence, "pooled", "expectancy"),
        ">",
        "0",
        met("NON_POSITIVE_EXPECTANCY_AFTER_COSTS"),
    )
    rows.add(
        cid,
        name,
        f"RETURN_TO_DRAWDOWN_VS_{benchmark}",
        _at(evidence, "portfolio", "return_to_drawdown"),
        ">=",
        _at(evidence, benchmark_key, "return_to_drawdown"),
        met(benchmark_code),
    )


def _walk_forward(report: dict[str, Any], rows: _Rows) -> None:
    """Protocol v2 historical verdict (``walk_forward.historical_verdict``)."""
    cid = str(report["strategy"]["strategy_id"])
    protocol = report["protocol"]
    status = report["verdict"]["status"]
    reasons = _reasons(report["verdict"]["reasons"])
    evidence = report.get("development_era_evidence")
    short = any(item.startswith("INSUFFICIENT_SAMPLE") for item in reasons)
    base = _absent(reasons, not short)
    # Profit factor and the bootstrap bound are only reported when no other
    # criterion failed: met on HISTORICAL_PASS, listed on INCONCLUSIVE, unknown
    # on FAIL (the report does not state them).
    weak = (
        _absent(reasons, True)
        if status == "HISTORICAL_PASS" or status == "INCONCLUSIVE" and not short
        else _never
    )
    name = "development_era"
    rows.add(
        cid,
        name,
        "MIN_TRADES",
        _at(evidence, "pooled", "trades"),
        ">=",
        protocol.get("min_holdout_trades"),
        not short,
    )
    rows.add(
        cid,
        name,
        "EXPECTANCY_AFTER_COSTS",
        _at(evidence, "pooled", "expectancy"),
        ">",
        "0",
        base("NON_POSITIVE_EXPECTANCY_AFTER_COSTS"),
    )
    rows.add(
        cid,
        name,
        "BEATS_CASH",
        _at(evidence, "portfolio", "total_return"),
        ">",
        "0",
        base("DOES_NOT_BEAT_CASH"),
    )
    rows.add(
        cid,
        name,
        "PORTFOLIO_MAX_DRAWDOWN",
        _at(evidence, "portfolio", "max_drawdown"),
        "<=",
        protocol.get("max_portfolio_drawdown"),
        base("PORTFOLIO_DRAWDOWN_LIMIT_EXCEEDED"),
    )
    for item in report.get("datasets") or ():
        symbol = str(item["symbol"])
        rows.add(
            cid,
            name,
            f"SYMBOL_MAX_DRAWDOWN {symbol}",
            _at(
                report,
                "per_symbol",
                symbol,
                "development_era",
                "strategy_curve",
                "max_drawdown",
            ),
            "<=",
            protocol.get("max_symbol_drawdown"),
            base(f"SYMBOL_DRAWDOWN_LIMIT_EXCEEDED: {symbol}"),
        )
    rows.add(
        cid,
        name,
        "RETURN_TO_DRAWDOWN_VS_BUY_AND_HOLD",
        _at(evidence, "portfolio", "return_to_drawdown"),
        ">=",
        _at(evidence, "buy_and_hold_portfolio", "return_to_drawdown"),
        base("DOES_NOT_BEAT_BUY_AND_HOLD_RISK_ADJUSTED"),
    )
    rows.add(
        cid,
        name,
        "POSITIVE_WINDOWS",
        report.get("positive_windows"),
        ">=",
        protocol.get("min_positive_windows"),
        base("TOO_FEW_POSITIVE_WINDOWS"),
    )
    rows.add(
        cid,
        name,
        "PROFIT_FACTOR",
        _at(evidence, "pooled", "profit_factor"),
        ">=",
        protocol.get("min_profit_factor"),
        weak("PROFIT_FACTOR_BELOW_THRESHOLD"),
    )
    rows.add(
        cid,
        name,
        "BOOTSTRAP_LOWER_BOUND",
        _at(evidence, "bootstrap_lower_bound_mean_return"),
        ">",
        "0",
        weak("EXPECTANCY_NOT_DISTINGUISHABLE_FROM_ZERO"),
    )


def _spot_trend(report: dict[str, Any], rows: _Rows) -> None:
    """Protocol v1 ``spot-trend-holdout`` (``evaluation.decide`` on the holdout)."""
    cid = str(report["strategy"]["strategy_id"])
    protocol = report["protocol"]
    status = report["verdict"]["status"]
    reasons = _reasons(report["verdict"]["reasons"])
    evidence = report.get("holdout_evidence")
    short = any(item.startswith("INSUFFICIENT_SAMPLE") for item in reasons)
    base = _absent(reasons, not short)
    # As in v2: profit factor and the bootstrap bound are judged only when no
    # hard criterion failed (met on PASS, listed on INCONCLUSIVE, unknown on FAIL).
    weak = (
        _absent(reasons, True)
        if status == "PASS" or status == "INCONCLUSIVE" and not short
        else _never
    )
    name = "holdout"
    rows.add(
        cid,
        name,
        "MIN_TRADES",
        _at(evidence, "pooled", "trades"),
        ">=",
        protocol.get("min_holdout_trades"),
        not short,
    )
    rows.add(
        cid,
        name,
        "EXPECTANCY_AFTER_COSTS",
        _at(evidence, "pooled", "expectancy"),
        ">",
        "0",
        base("NON_POSITIVE_EXPECTANCY_AFTER_COSTS"),
    )
    rows.add(
        cid,
        name,
        "BEATS_CASH",
        _at(evidence, "portfolio", "total_return"),
        ">",
        "0",
        base("DOES_NOT_BEAT_CASH"),
    )
    rows.add(
        cid,
        name,
        "PORTFOLIO_MAX_DRAWDOWN",
        _at(evidence, "portfolio", "max_drawdown"),
        "<=",
        protocol.get("max_portfolio_drawdown"),
        base("PORTFOLIO_DRAWDOWN_LIMIT_EXCEEDED"),
    )
    for item in report.get("datasets") or ():
        symbol = str(item["symbol"])
        rows.add(
            cid,
            name,
            f"SYMBOL_MAX_DRAWDOWN {symbol}",
            _at(
                report,
                "per_symbol",
                symbol,
                "holdout",
                "strategy_curve",
                "max_drawdown",
            ),
            "<=",
            protocol.get("max_symbol_drawdown"),
            base(f"SYMBOL_DRAWDOWN_LIMIT_EXCEEDED: {symbol}"),
        )
    rows.add(
        cid,
        name,
        "RETURN_TO_DRAWDOWN_VS_BUY_AND_HOLD",
        _at(evidence, "portfolio", "return_to_drawdown"),
        ">=",
        _at(evidence, "buy_and_hold_portfolio", "return_to_drawdown"),
        base("DOES_NOT_BEAT_BUY_AND_HOLD_RISK_ADJUSTED"),
    )
    rows.add(
        cid,
        name,
        "PROFIT_FACTOR",
        _at(evidence, "pooled", "profit_factor"),
        ">=",
        protocol.get("min_profit_factor"),
        weak("PROFIT_FACTOR_BELOW_THRESHOLD"),
    )
    rows.add(
        cid,
        name,
        "BOOTSTRAP_LOWER_BOUND",
        _at(evidence, "bootstrap_lower_bound_mean_return"),
        ">",
        "0",
        weak("EXPECTANCY_NOT_DISTINGUISHABLE_FROM_ZERO"),
    )


def _gold(report: dict[str, Any], rows: _Rows) -> None:
    """``gold_study.gu_hurdle`` / ``gd_hurdle``: every check is always listed."""
    protocol = report["protocol"]
    for row in report["candidates"]:
        cid = str(row["candidate_id"])
        for name in ("GU", "GD"):
            evidence = _at(row, "sets", name)
            hurdle = _at(evidence, "hurdle")
            met = (
                _absent(_reasons(_at(hurdle, "reasons")), True)
                if type(hurdle) is dict
                else _never
            )
            if name == "GU":
                _common(
                    rows,
                    cid,
                    name,
                    evidence,
                    protocol.get("min_gu_trades"),
                    met,
                    trades_met=met("INSUFFICIENT_SAMPLE"),
                    benchmark="PAXG_BUY_AND_HOLD",
                    benchmark_code="DOES_NOT_BEAT_PAXG_BUY_AND_HOLD_RISK_ADJUSTED",
                )
                rows.add(
                    cid,
                    name,
                    "BONFERRONI_BOOTSTRAP_LOWER_BOUND",
                    _at(evidence, "bootstrap_lower_bound_mean_return"),
                    ">",
                    "0",
                    met("BONFERRONI_BOOTSTRAP_LOWER_BOUND_NOT_ABOVE_ZERO"),
                )
                limit, code = "max_gu_drawdown", "GU_DRAWDOWN_ABOVE_15_PERCENT"
            else:
                rows.add(
                    cid,
                    name,
                    "EXPECTANCY_AFTER_COSTS",
                    _at(evidence, "pooled", "expectancy"),
                    ">",
                    "0",
                    met("NON_POSITIVE_EXPECTANCY_AFTER_COSTS"),
                )
                limit, code = "max_gd_drawdown", "GD_DRAWDOWN_ABOVE_20_PERCENT"
            rows.add(
                cid,
                name,
                "MAX_DRAWDOWN",
                _at(evidence, "portfolio", "max_drawdown"),
                "<=",
                protocol.get(limit),
                met(code),
            )


def _tournament(report: dict[str, Any], rows: _Rows) -> None:
    """``tournament.hurdle_h1/h2/h3`` and ``gold_verdict`` (S5)."""
    protocol = report["protocol"]
    for row in report["candidates"]:
        cid = str(row["candidate_id"])
        sets = row["sets"]
        for name, minimum in (
            ("S1", "min_trades"),
            ("S2", "min_trades"),
            ("S3", "min_early_trades"),
        ):
            evidence = sets.get(name)
            hurdle = _at(evidence, "hurdle")
            # An UNAVAILABLE set judged nothing: its hurdles are not evaluated.
            met = (
                _absent(_reasons(_at(hurdle, "reasons")), True)
                if type(hurdle) is dict and _at(evidence, "status") != "UNAVAILABLE"
                else _never
            )
            _common(
                rows,
                cid,
                name,
                evidence,
                protocol.get(minimum),
                met,
                trades_met=met("INSUFFICIENT_SAMPLE"),
            )
            if name == "S1":
                rows.add(
                    cid,
                    name,
                    "POSITIVE_WINDOWS",
                    _at(hurdle, "positive_windows"),
                    ">=",
                    protocol.get("min_positive_windows"),
                    met("TOO_FEW_POSITIVE_WINDOWS"),
                )
            if name == "S2":
                rows.add(
                    cid,
                    name,
                    "BONFERRONI_BOOTSTRAP_LOWER_BOUND",
                    _at(evidence, "bootstrap_lower_bound_mean_return"),
                    ">",
                    "0",
                    met("BONFERRONI_BOOTSTRAP_LOWER_BOUND_NOT_ABOVE_ZERO"),
                )
            if name in ("S1", "S2"):
                rows.add(
                    cid,
                    name,
                    "PORTFOLIO_MAX_DRAWDOWN",
                    _at(evidence, "portfolio", "max_drawdown"),
                    "<=",
                    protocol.get("max_portfolio_drawdown"),
                    met("PORTFOLIO_DRAWDOWN_LIMIT_EXCEEDED"),
                )
            if name == "S1":
                per_symbol = _at(evidence, "per_symbol")
                for symbol in per_symbol if type(per_symbol) is dict else ():
                    rows.add(
                        cid,
                        name,
                        f"SYMBOL_MAX_DRAWDOWN {symbol}",
                        _at(per_symbol, symbol, "strategy_curve", "max_drawdown"),
                        "<=",
                        protocol.get("max_symbol_drawdown"),
                        met(f"SYMBOL_DRAWDOWN_LIMIT_EXCEEDED: {symbol}"),
                    )
        gold = row["gold_verdict"]
        status = gold.get("status")
        reasons = _reasons(gold.get("reasons"))
        short = status == "GOLD_INCONCLUSIVE"
        met = _absent(reasons, status in ("GOLD_PASS", "GOLD_FAIL"))
        _common(
            rows,
            f"{cid}-S5",
            "S5",
            sets.get("S5"),
            protocol.get("min_gold_trades"),
            met,
            trades_met=False if short else met("INSUFFICIENT_SAMPLE"),
        )


def _carry(report: dict[str, Any], rows: _Rows) -> None:
    """``carry.verdict``: thresholds from the report's protocol block."""
    protocol = report["protocol"]
    status = _at(report, "verdict", "status")
    reasons = _reasons(_at(report, "verdict", "reasons"))
    judged = status in ("PASS", "FAIL")
    # INSUFFICIENT_PREREGISTERED_SAMPLE names no single sample check, so the
    # sample rows are null then; they are met whenever the verdict went on.
    sample: bool | None = True if judged else None
    met = _absent(reasons, judged)
    cid = str(_at(report, "strategy", "strategy_id"))
    for name in ("development", "holdout", "unseen"):
        summary = report.get(name)
        if name != "unseen":
            rows.add(
                cid,
                name,
                "MIN_EPISODES",
                _at(summary, "episode_count"),
                ">=",
                protocol.get(f"{name}_min_episodes"),
                sample,
            )
        if name == "development":
            rows.add(
                cid,
                name,
                "MIN_DAYS_IN_POSITION",
                _at(summary, "days_in_position"),
                ">=",
                protocol.get("development_min_days"),
                sample,
            )
        rows.add(
            cid,
            name,
            "NET_RETURN",
            _at(summary, "portfolio", "total_return"),
            ">",
            "0",
            met(f"{name}:NONPOSITIVE_NET"),
        )
        if name == "unseen":
            continue
        rows.add(
            cid,
            name,
            "MAX_DRAWDOWN",
            _at(summary, "portfolio", "max_drawdown"),
            "<=",
            protocol.get("max_drawdown"),
            met(f"{name}:DRAWDOWN_EXCEEDS_10_PERCENT"),
        )
        rows.add(
            cid,
            name,
            "RETURN_TO_DRAWDOWN_VS_NAIVE_CARRY",
            _at(summary, "portfolio", "return_to_drawdown"),
            ">=",
            _at(summary, "naive_carry", "return_to_drawdown"),
            met(f"{name}:RETURN_DD_BELOW_NAIVE"),
        )
        if name == "development":
            rows.add(
                cid,
                name,
                "BOOTSTRAP_LOWER_BOUND",
                _at(summary, "bootstrap_lower_bound"),
                ">",
                "0",
                met("development:BOOTSTRAP_LOWER_BOUND_NOT_POSITIVE"),
            )
            rows.add(
                cid,
                name,
                "POSITIVE_WINDOWS",
                _at(summary, "positive_windows"),
                ">=",
                "3",  # the carry rule's fixed count; no protocol field holds it
                met("development:FEWER_THAN_THREE_POSITIVE_WINDOWS"),
            )


def _xs_trend(report: dict[str, Any], rows: _Rows) -> None:
    """F-XS (#662): the report's own structured hurdles, as written."""
    for cid, verdict in sorted(report["verdicts"].items()):
        for item in verdict["hurdles"]:
            name = str(item["hurdle"])
            data_set = "development" if name.startswith("D_") else "holdout"
            rows.add(
                cid,
                data_set,
                name,
                item["value"],
                str(item["comparator"]),
                item["threshold"],
                item["met"],
            )


def _intraday(report: dict[str, Any], rows: _Rows) -> None:
    """IF1 (#674): each test's D and H hurdles, as the report states them."""
    for cid, verdict in sorted(report["verdicts"].items()):
        for item in verdict["hurdles"]:
            stage = str(item["data_set"])
            rows.add(
                cid,
                {"D": "development", "H": "holdout"}[stage],
                f"{stage}_{item['hurdle']}",
                item["value"],
                str(item["comparator"]),
                item["threshold"],
                item["met"],
            )


def hurdle_rows(report: dict[str, Any]) -> tuple[HurdleRow, ...]:
    """The hurdle rows the report states; fails closed on a malformed part."""
    rows = _Rows()
    kind = report_kind(report)
    if report.get("report_type") in (FUTURES_XS_TREND, FUTURES_VT_TREND):
        kind = FUTURES_XS_TREND  # #679: F-VT states its hurdles the same way
    try:
        if kind == FUTURES_XS_TREND:
            _xs_trend(report, rows)
        elif kind == FUTURES_CARRY:
            _carry(report, rows)
        elif kind == INTRADAY_FUTURES:
            _intraday(report, rows)
        elif kind == GOLD_STUDY:
            _gold(report, rows)
        elif kind == TOURNAMENT:
            _tournament(report, rows)
        elif kind == SPOT_TREND_HOLDOUT:
            _spot_trend(report, rows)
        elif report.get("report_type") == "LEAN_SPOT_WALK_FORWARD_STUDY":
            _walk_forward(report, rows)
        else:
            raise ValueError("Not a recognised study report.")
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError("The report's hurdles are incomplete or malformed.") from exc
    return tuple(rows.rows)


def hurdles_record(
    report: dict[str, Any],
    verdict: StudyVerdictRecord | ProtocolStudyVerdictRecord | V2StudyVerdictRecord,
    *,
    recorded_at: datetime,
) -> VerdictHurdlesRecord:
    return VerdictHurdlesRecord(
        report_sha256=verdict.report_sha256,
        verdict_schema_version=verdict.schema_version,
        verdict_id=verdict.verdict_id,
        rows=hurdle_rows(report),
        recorded_at=recorded_at,
    )
