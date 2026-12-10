"""Gold study ``gold-study`` v1 (EX3, #611): the owner-approved pre-registration.

Pre-registration: ``claude-question:EX3`` on #516 (comment 7433621787),
approved as written in ``owner-answer:EX3`` (comment 7433656770). Implemented
exactly; no tuning and no extra candidates.

- Candidates (k = 3, 4h, long-only; signal at 4h close t, fill at the next 4h
  open; no stop): G1 ``ema-cross-4h`` (EMA20/EMA50 cross, SMA-seeded), G2
  ``donchian-4h-120-60`` (close > prior 120-bar high; exit close < prior
  60-bar low), G3 ``tsmom-4h-180`` (long while close / close(t-180) - 1 > 0).
- Spot costs: 10 bps fee + 5 bps slippage per side (tournament costs).
- GU, unseen and judged: PAXGUSDT 4h, 2020-08-28 12:00 to the candle opening
  2021-09-29 20:00. Bars before a candidate's indicators exist are not judged.
- GD, development (seen): PAXGUSDT 4h, 2021-09-30 00:00 to the candle opening
  2026-11-26 20:00. Sanity check only. Each set warms up from its own first
  candle (as the tournament's sets do).
- GI, informational: XAUUSDT 1h klines, funding, and basis vs PAXGUSDT from
  the first available candle. Descriptive only, never judged.
- Hurdles on GU: expectancy after costs > 0 with a bootstrap lower bound > 0 at
  the one-sided Bonferroni level 5%/3 (20,000 resamples, seed 20261205);
  return/max DD >= PAXG buy-and-hold over GU; max DD <= 15%; >= 20 trades.
  On GD: expectancy after costs > 0 and max DD <= 20%.
- Verdicts: GOLD_HIST_PASS (both sets met), INCONCLUSIVE (fewer than 20 GU
  trades), FAIL otherwise. If GU fails data checks it is UNAVAILABLE and no
  candidate gets a historical pass; no date is moved and nothing is substituted.

Research evidence only: SIMULATED, no order path, no trading authority.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from statistics import median
from typing import Any

from trading_platform_api.research.backtest import CostAssumptions, run_segment
from trading_platform_api.research.candles import (
    CandleDataError,
    CandleSeries,
    parse_candle_csv,
)
from trading_platform_api.research.report import (
    LIMITATIONS,
    METHOD_VERSION,
    StudyError,
    _jsonable,
    _pct,
)
from trading_platform_api.research.strategy import (
    Donchian2010,
    EmaCross1d,
    TimeSeriesMomentum,
)
from trading_platform_api.research.tournament import (
    _beats_buy_and_hold,
    _evidence,
    _split_weekend,
)

BAR = timedelta(hours=4)
HOUR = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class GoldStudyProtocol:
    protocol_id: str = "gold-study"
    version: int = 1
    symbol: str = "PAXGUSDT"
    timeframe: str = "4h"
    gu_start: str = "2020-08-28T12:00:00+00:00"
    gu_last_open: str = "2021-09-29T20:00:00+00:00"
    gd_start: str = "2021-09-30T00:00:00+00:00"
    gd_last_open: str = "2026-11-26T20:00:00+00:00"
    gi_symbol: str = "XAUUSDT"
    candidates_k: int = 3
    min_gu_trades: int = 20
    max_gu_drawdown: Decimal = Decimal("0.15")
    max_gd_drawdown: Decimal = Decimal("0.20")
    family_alpha: Decimal = Decimal("0.05")
    bootstrap_resamples: int = 20_000
    bootstrap_seed: int = 20261205
    pre_registration: str = (
        "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
        "issues/516#issuecomment-7433621787"
    )
    approval: str = (
        "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
        "issues/516#issuecomment-7433656770"
    )

    @property
    def bootstrap_lower_quantile(self) -> Decimal:
        return self.family_alpha / Decimal(self.candidates_k)

    def describe(self) -> dict[str, object]:
        payload = asdict(self)
        for key, value in payload.items():
            if isinstance(value, Decimal):
                payload[key] = str(value)
        payload["bootstrap_lower_quantile"] = str(self.bootstrap_lower_quantile)
        return payload

    @property
    def content_sha256(self) -> str:
        document = json.dumps(self.describe(), sort_keys=True, separators=(",", ":"))
        return sha256(document.encode("utf-8")).hexdigest()


GoldCandidate = EmaCross1d | Donchian2010 | TimeSeriesMomentum

GOLD_CANDIDATES: tuple[tuple[str, GoldCandidate], ...] = (
    ("G1", EmaCross1d(strategy_id="ema-cross-4h", candidate_id="G1")),
    (
        "G2",
        Donchian2010(
            strategy_id="donchian-4h-120-60",
            candidate_id="G2",
            entry_period=120,
            exit_period=60,
        ),
    ),
    (
        "G3",
        TimeSeriesMomentum(strategy_id="tsmom-4h-180", candidate_id="G3", lookback=180),
    ),
)


def _at(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


def load_paxg(path: Path, protocol: GoldStudyProtocol) -> CandleSeries:
    """The PAXGUSDT 4h file; any data failure raises (fail closed).

    Gold Amendment 1: a candle the exchange closed early is accepted unchanged
    if it opens on schedule and the next candle opens on the next boundary;
    the report lists each one under ``exchange_events``.
    """
    try:
        series = parse_candle_csv(
            path.read_text("utf-8"), research_only=True, allow_exchange_short=True
        )
    except OSError as exc:
        raise StudyError(f"{path.name}: file not readable") from exc
    except CandleDataError as exc:
        raise StudyError(f"{path.name}: data check failed: {exc}") from exc
    if series.symbol != protocol.symbol or series.timeframe != protocol.timeframe:
        raise StudyError(f"{path.name}: need {protocol.symbol} {protocol.timeframe}")
    return series


def _window(
    series: CandleSeries, first: datetime, last: datetime
) -> tuple[tuple[Any, ...], str | None]:
    candles = tuple(c for c in series.candles if first <= c.open_time <= last)
    expected = int((last - first) / BAR) + 1
    if series.first_open > first:
        return (), f"data starts {series.first_open.isoformat()}, after {first}"
    if series.last_open < last:
        return (), f"data ends {series.last_open.isoformat()}, before {last}"
    if len(candles) != expected:
        return (), f"{len(candles)} candles in the window, need {expected}"
    return candles, None


def _run(candles: tuple[Any, ...], strategy: GoldCandidate, costs: CostAssumptions):
    signals = strategy.signals(candles)
    start = signals.first_tradable_index
    if start >= len(candles):
        raise StudyError("The set is shorter than the candidate's warm-up.")
    return run_segment(candles, signals, costs, start=start, end=len(candles))


def gu_hurdle(evidence: dict[str, Any], p: GoldStudyProtocol) -> dict[str, Any]:
    stats = evidence["pooled"]
    failures: list[str] = []
    if stats.trades < p.min_gu_trades:
        failures.append(f"INSUFFICIENT_SAMPLE: {stats.trades} GU trades < 20")
    if stats.expectancy is None or stats.expectancy <= 0:
        failures.append("NON_POSITIVE_EXPECTANCY_AFTER_COSTS")
    lower = evidence["bootstrap_lower_bound_mean_return"]
    if lower is None or lower <= 0:
        failures.append("BONFERRONI_BOOTSTRAP_LOWER_BOUND_NOT_ABOVE_ZERO")
    if not _beats_buy_and_hold(
        evidence["portfolio"], evidence["buy_and_hold_portfolio"]
    ):
        failures.append("DOES_NOT_BEAT_PAXG_BUY_AND_HOLD_RISK_ADJUSTED")
    if evidence["portfolio"].max_drawdown > p.max_gu_drawdown:
        failures.append("GU_DRAWDOWN_ABOVE_15_PERCENT")
    return {"met": not failures, "reasons": failures or ["MET"]}


def gd_hurdle(evidence: dict[str, Any], p: GoldStudyProtocol) -> dict[str, Any]:
    stats = evidence["pooled"]
    failures: list[str] = []
    if stats.expectancy is None or stats.expectancy <= 0:
        failures.append("NON_POSITIVE_EXPECTANCY_AFTER_COSTS")
    if evidence["portfolio"].max_drawdown > p.max_gd_drawdown:
        failures.append("GD_DRAWDOWN_ABOVE_20_PERCENT")
    return {"met": not failures, "reasons": failures or ["MET"]}


def gold_hist_verdict(
    gu: dict[str, Any] | None, gd: dict[str, Any] | None, gu_trades: int | None
) -> dict[str, Any]:
    if gu is None or gu_trades is None:
        return {"status": "FAIL", "reasons": ["GU_UNAVAILABLE_NO_HISTORICAL_PASS"]}
    if gu_trades < 20:
        return {
            "status": "INCONCLUSIVE",
            "reasons": [f"INSUFFICIENT_SAMPLE: {gu_trades} GU trades < 20"],
        }
    if gu["met"] and gd is not None and gd["met"]:
        return {"status": "GOLD_HIST_PASS", "reasons": ["GU_AND_GD_MET"]}
    reasons = [f"GU: {r}" for r in gu["reasons"] if not gu["met"]]
    if gd is None:
        reasons.append("GD_UNAVAILABLE")
    elif not gd["met"]:
        reasons += [f"GD: {r}" for r in gd["reasons"]]
    return {"status": "FAIL", "reasons": reasons}


# ---- GI: XAUUSDT informational (descriptive only, never judged) ----------


def _stats(values: Sequence[Decimal]) -> dict[str, Any] | None:
    if not values:
        return None
    return {
        "count": len(values),
        "mean": sum(values, Decimal(0)) / Decimal(len(values)),
        "median": median(values),
        "min": min(values),
        "max": max(values),
    }


def gold_informational(
    futures_root: Path | None, paxg_1h: Path | None, p: GoldStudyProtocol
) -> dict[str, Any]:
    """XAUUSDT funding, basis vs PAXGUSDT and weekend behaviour (descriptive)."""
    if futures_root is None or paxg_1h is None:
        return {"status": "UNAVAILABLE", "reason": "GI files not supplied"}
    from trading_platform_api.futures_api import load_dataset

    try:
        perp = load_dataset(futures_root, p.gi_symbol, "klines")
        funding = load_dataset(futures_root, p.gi_symbol, "funding")
        spot = parse_candle_csv(
            paxg_1h.read_text("utf-8"), research_only=True, allow_exchange_short=True
        )
    except (OSError, ValueError, KeyError, IndexError) as exc:
        return {"status": "UNAVAILABLE", "reason": f"{type(exc).__name__}: {exc}"}
    if spot.symbol != p.symbol or spot.timeframe != "1h":
        return {"status": "UNAVAILABLE", "reason": "need PAXGUSDT 1h"}
    paxg = {c.open_time: c.close for c in spot.candles}
    basis: list[tuple[datetime, Decimal]] = []
    moves: list[tuple[datetime, Decimal]] = []
    for row in perp.rows:
        at = datetime.fromtimestamp(int(row[0]) / 1000, UTC)
        opening, close = Decimal(row[1]), Decimal(row[4])
        moves.append((at, abs(close / opening - 1)))
        if at in paxg:
            basis.append((at, close / paxg[at] - 1))
    rates = [Decimal(row[1]) for row in funding.rows]
    hours = int(funding.interval.removesuffix("h"))
    # XAUUSDT funding-gap rule (#629): a missing settlement means no funding
    # at that time, so the annualised mean counts it as a zero slot.
    missing = sum("missing funding settlement" in e for e in funding.events)
    weekend = lambda at: at.weekday() >= 5  # noqa: E731
    return {
        "status": "INFORMATIONAL_NEVER_JUDGED",
        "symbol": p.gi_symbol,
        "first_candle": datetime.fromtimestamp(int(perp.rows[0][0]) / 1000, UTC),
        "listing": dict(funding.meta),
        "funding_interval": funding.interval,
        "funding_rate": _stats(rates),
        "funding_share_positive": (
            Decimal(sum(r > 0 for r in rates)) / Decimal(len(rates)) if rates else None
        ),
        "funding_mean_annualised": (
            sum(rates, Decimal(0))
            / Decimal(len(rates) + missing)
            * Decimal(365 * 24 // hours)
            if rates
            else None
        ),
        "funding_events": list(funding.events),
        "basis_vs_paxg_close": _stats([b for _, b in basis]),
        "basis_weekend": _stats([b for at, b in basis if weekend(at)]),
        "basis_weekday": _stats([b for at, b in basis if not weekend(at)]),
        "abs_hourly_move_weekend": _stats([m for at, m in moves if weekend(at)]),
        "abs_hourly_move_weekday": _stats([m for at, m in moves if not weekend(at)]),
        "exchange_events": exchange_events(spot),
        "files": {
            "perp_klines_sha256": perp.sha256,
            "funding_sha256": funding.sha256,
            "paxg_1h_sha256": spot.content_sha256,
        },
    }


def exchange_events(series: CandleSeries) -> list[str]:
    """Gold Amendment 1: every exchange-shortened candle, used as published."""
    return [
        f"{series.symbol} {series.timeframe} candle {at.isoformat()} closed early "
        "(exchange-shortened); OHLCV used as published"
        for at in series.short_candles
    ]


GOLD_LIMITATIONS = (
    *LIMITATIONS,
    "Amendment 1: exchange-shortened PAXGUSDT candles (opening on schedule, "
    "closing early, followed by an on-time candle) are accepted unchanged and "
    "listed under exchange_events; any other data problem still fails closed.",
    "PAXGUSDT 2021-09-30 to 2026-11-26 (GD) was seen in the tournament; it is a "
    "sanity check only. Only GU (2020-08-28 to 2021-09-29) is unseen.",
    "GU is about 13 months of one instrument; a pass only qualifies a candidate "
    "for forward paper tracking, never for real money.",
    "PAXG tracks gold but trades 24/7 on Binance; gold's own market closes at "
    "weekends (see the weekend/weekday split).",
    "GI (XAUUSDT) is descriptive only and never judged; its history lies inside "
    "the seen period.",
    "A gold result never transfers to any other symbol.",
)


def run_gold_study(
    paxg: CandleSeries,
    *,
    informational: dict[str, Any] | None = None,
    protocol: GoldStudyProtocol | None = None,
    created_at: datetime | None = None,
) -> dict[str, Any]:
    p = protocol or GoldStudyProtocol()
    costs = CostAssumptions()
    gu_candles, gu_problem = _window(paxg, _at(p.gu_start), _at(p.gu_last_open))
    gd_candles, gd_problem = _window(paxg, _at(p.gd_start), _at(p.gd_last_open))
    rows: list[dict[str, Any]] = []
    for candidate_id, strategy in GOLD_CANDIDATES:
        sets: dict[str, Any] = {}
        gu = gd = None
        gu_trades: int | None = None
        if gu_problem is None:
            segment = _run(gu_candles, strategy, costs)
            evidence = _evidence([segment], [p.symbol], "GU", bootstrap=p)  # type: ignore[arg-type]
            gu = gu_hurdle(evidence, p)
            gu_trades = evidence["pooled"].trades
            sets["GU"] = {
                **evidence,
                "weekend_split": _split_weekend([segment]),
                "hurdle": gu,
            }
        else:
            sets["GU"] = {"status": "UNAVAILABLE", "reason": gu_problem}
        if gd_problem is None:
            segment = _run(gd_candles, strategy, costs)
            evidence = _evidence([segment], [p.symbol], "GD")
            gd = gd_hurdle(evidence, p)
            sets["GD"] = {
                **evidence,
                "weekend_split": _split_weekend([segment]),
                "hurdle": gd,
            }
        else:
            sets["GD"] = {"status": "UNAVAILABLE", "reason": gd_problem}
        rows.append(
            {
                "candidate_id": candidate_id,
                "strategy": {
                    **strategy.describe(),
                    "timeframe": p.timeframe,
                    "content_sha256": strategy.content_sha256,
                },
                "verdict": gold_hist_verdict(gu, gd, gu_trades),
                "sets": sets,
            }
        )
    passing = [
        r["candidate_id"] for r in rows if r["verdict"]["status"] == "GOLD_HIST_PASS"
    ]
    report = {
        "report_type": "GOLD_STUDY",
        "label": "RESEARCH EVIDENCE ONLY - NO TRADING AUTHORITY",
        "method_version": METHOD_VERSION,
        "created_at": created_at or datetime.now(UTC),
        "protocol": {**p.describe(), "content_sha256": p.content_sha256},
        "costs": costs,
        "dataset": {
            "symbol": paxg.symbol,
            "timeframe": paxg.timeframe,
            "source": paxg.source,
            "fetched_at": paxg.fetched_at,
            "first_open": paxg.first_open,
            "last_open": paxg.last_open,
            "candles": len(paxg.candles),
            "content_sha256": paxg.content_sha256,
            "exchange_events": exchange_events(paxg),
            "GU": {"status": "UNAVAILABLE", "reason": gu_problem}
            if gu_problem
            else {"status": "AVAILABLE", "candles": len(gu_candles)},
            "GD": {"status": "UNAVAILABLE", "reason": gd_problem}
            if gd_problem
            else {"status": "AVAILABLE", "candles": len(gd_candles)},
        },
        "candidates": rows,
        "reference": {
            "R1": "C2 ema-cross-1d (GOLD_PASS in the tournament); not part of k. "
            "Forward tracking on PAXGUSDT (E2v) is unchanged; XAUUSDT forward "
            "tracking is added by the forward-stage item."
        },
        "GI_informational": informational
        or {"status": "UNAVAILABLE", "reason": "not supplied"},
        "summary": {
            "passing_candidates": passing,
            "conclusion": (
                "Passing candidates and R1 go to forward paper tracking on "
                "PAXGUSDT and XAUUSDT (6 months AND >= 10 trades per record)."
                if passing
                else "No candidate passed: these rules show no defensible gold "
                "edge on Binance data after costs. No candidates are added to v1."
            ),
        },
        "limitations": GOLD_LIMITATIONS,
        "authority": {
            "qualification_authorized": False,
            "approval_authorized": False,
            "execution_authorized": False,
        },
    }
    return _jsonable(report)


def to_markdown_gold(report: dict[str, Any]) -> str:
    p = report["protocol"]
    lines = [
        "# gold-study v1 - RESEARCH SIMULATION",
        "",
        f"**{report['label']}**. Protocol sha256 `{p['content_sha256']}`.",
        f"Pre-registration: {p['pre_registration']} (approved: {p['approval']}).",
        "",
        f"Data: {report['dataset']['symbol']} {report['dataset']['timeframe']}, "
        f"sha256 `{report['dataset']['content_sha256']}`; GU "
        f"{report['dataset']['GU']['status']}, GD {report['dataset']['GD']['status']}.",
        "",
        "| ID | Strategy | Verdict | GU trades / exp / LB | GU return / DD | "
        "GU B&H return / DD | GD exp / DD |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in report["candidates"]:
        gu, gd = row["sets"]["GU"], row["sets"]["GD"]

        if gu.get("status") == "UNAVAILABLE":
            gu_a = gu_b = gu_c = "UNAVAILABLE"
        else:
            gu_a = (
                f"{gu['pooled']['trades']} / {_pct(gu['pooled']['expectancy'])} / "
                f"{_pct(gu['bootstrap_lower_bound_mean_return'])}"
            )
            gu_b = (
                f"{_pct(gu['portfolio']['total_return'])} / "
                f"{_pct(gu['portfolio']['max_drawdown'])}"
            )
            gu_c = (
                f"{_pct(gu['buy_and_hold_portfolio']['total_return'])} / "
                f"{_pct(gu['buy_and_hold_portfolio']['max_drawdown'])}"
            )
        gd_a = (
            "UNAVAILABLE"
            if gd.get("status") == "UNAVAILABLE"
            else f"{_pct(gd['pooled']['expectancy'])} / "
            f"{_pct(gd['portfolio']['max_drawdown'])}"
        )
        lines.append(
            f"| {row['candidate_id']} | {row['strategy']['strategy_id']} | "
            f"**{row['verdict']['status']}** | {gu_a} | {gu_b} | {gu_c} | {gd_a} |"
        )
    events = report["dataset"].get("exchange_events") or []
    lines += ["", "## exchange_events (Amendment 1)", ""]
    lines += [f"- {e}" for e in events] if events else ["- none"]
    lines += ["", "## Verdict reasons", ""]
    for row in report["candidates"]:
        lines.append(f"- {row['candidate_id']}: {'; '.join(row['verdict']['reasons'])}")
    gi = report["GI_informational"]
    lines += ["", "## GI (XAUUSDT, informational, never judged)", ""]
    if gi.get("status") != "INFORMATIONAL_NEVER_JUDGED":
        lines.append(f"UNAVAILABLE: {gi.get('reason')}")
    else:
        funding = gi["funding_rate"] or {}
        basis = gi["basis_vs_paxg_close"] or {}
        lines += [
            f"- First candle {gi['first_candle']}; funding interval "
            f"{gi['funding_interval']} (as Binance reports it).",
            f"- Funding: {funding.get('count')} settlements, mean "
            f"{_pct(funding.get('mean'))}, share positive "
            f"{_pct(gi['funding_share_positive'])}, annualised mean "
            f"{_pct(gi['funding_mean_annualised'])}.",
            f"- Basis vs PAXG close: mean {_pct(basis.get('mean'))}, min "
            f"{_pct(basis.get('min'))}, max {_pct(basis.get('max'))}.",
        ]
        funding_events = gi.get("funding_events") or []
        lines.append(
            "- XAUUSDT funding exchange events (accepted; a missing settlement"
            " means no funding at that time): "
            + ("; ".join(funding_events) if funding_events else "none")
            + "."
        )
        gi_events = gi.get("exchange_events") or []
        lines.append(
            "- PAXGUSDT 1h exchange_events (Amendment 1): "
            + ("; ".join(gi_events) if gi_events else "none")
            + "."
        )
    lines += ["", "## Summary", "", report["summary"]["conclusion"], ""]
    lines += ["## Limitations", ""] + [f"- {x}" for x in report["limitations"]]
    return "\n".join(lines) + "\n"
