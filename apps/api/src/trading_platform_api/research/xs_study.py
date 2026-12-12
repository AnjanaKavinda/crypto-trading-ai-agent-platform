"""F-XS study runner (#662): preflight, V2 statistics, verdicts and stages.

``futures-xs-trend-v1`` as approved (``owner-answer:F-XS``) with Amendment 1
(``owner-answer:fxs-amendment-1``) on the V2 framework (#659). Two stages, as
IF1:

- ``development`` checks provenance (a clean tree at a full commit, V2 4A),
  the trial ledger (chain intact, N >= 15) and every input file, **before any
  computation**; then evaluates D (2021-01-01 -> 2024-12-31) reading no candle
  at or after 2025-01-01, and writes ``futures-xs-trend-v1.json`` once.
- ``holdout`` re-checks the same commit, ledger, protocol, margin file and
  input digests against that frozen result (any difference: refused, nothing
  claimed), creates the exclusive claim file in the data directory, and only
  then evaluates H (2025-01-01 -> 2026-12-04), once. A second run is refused;
  an interrupted one consumes the claim.

Verdicts (Amendment 1 order): UNDERPOWERED if the power check fails;
PASS_TO_FORWARD if every D and H hurdle is met; UNDERPOWERED
(``EDGE_GATE_NOT_MET_DESIGN_UNDERPOWERED``) if, on D, only the edge test is
missed, the mean daily net return is > 0 at 1x and 1.5x costs, every other D
hurdle is met, there was no liquidation and MDS80 > the target Sharpe; else
FAIL. No verdict is actionable; only a later forward pass can be.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

from trading_platform_api.research import statistics_v2 as v2
from trading_platform_api.research import trial_ledger
from trading_platform_api.research.carry import _check_margin_coverage, digest
from trading_platform_api.research.carry_inputs import (
    MarginSchedule,
    load_margin_schedule,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.intraday_futures import (
    FileCheck,
    check_file,
    funding_path,
    kline_path,
    stream_rows,
)
from trading_platform_api.research.provenance import (
    Git,
    ProvenanceError,
    provenance,
    run_git,
)
from trading_platform_api.research.report import StudyError, _jsonable
from trading_platform_api.research.xs_trend import (
    BUILD_DETAILS,
    CANDIDATES,
    DAY_MS,
    PROTOCOL,
    Bar,
    Candidate,
    Feed,
    SetResult,
    XsProtocol,
    iso,
    mondays,
    ms,
    run_set,
    strategy_digests,
)

D = Decimal
REPORT_NAME = "futures-xs-trend-v1"
CLAIM_NAME = ".futures-xs-trend-v1-holdout.claim.json"
STAGES = ("development", "holdout")
# owner-answer:fxs-build-details (b): F-XS is not run until IF1's result has
# been recorded in the trial ledger by a merged pull request.
# The value is the number of distinct strategy versions the study must have
# in the ledger: IF1's 6 tests (Codex on #664: a partial append must not pass).
REQUIRED_LEDGER_STUDIES = {"intraday-futures-v1": 6}
DATASETS = ("klines_1d", "klines_1h", "mark_1h", "funding")
LABEL = "RESEARCH_SIMULATION_ONLY - NO TRADING AUTHORITY"
LIMITATIONS = (
    "Simulation only: no qualification, trading, promotion or live authority.",
    "Today's surviving perpetuals only (no delisted symbols).",
    "Margin tiers are owner-supplied current published values applied to the "
    "whole period (carry Amendment 1); not a historical tier record.",
    "Daily prices in the holdout years were seen in other studies; no "
    "cross-sectional ranking result on them was computed (pre-registration).",
    "OHLC bars do not reveal intrabar order; liquidation uses each 1h bar's "
    "mark extreme.",
    "Counting strategy versions as independent trials is conservative.",
)


# --------------------------------------------------------------------------
# Inputs.


def _files(root: Path, symbol: str) -> dict[str, Path]:
    return {
        "klines_1d": kline_path(root, symbol, "klines", "1d"),
        "klines_1h": kline_path(root, symbol, "klines", "1h"),
        "mark_1h": kline_path(root, symbol, "mark", "1h"),
        "funding": funding_path(root, symbol),
    }


def earliest_read_ms(p: XsProtocol) -> int:
    """The earliest timestamp the study reads for any symbol (#685).

    The 1h klines, marks and funding are read from the development start.
    The daily closes go further back: the first rebalance (the first Monday
    00:00 on or after the development start) scores each coin on the daily
    closes of the ``lookback_days`` days ending at the day before the skipped
    day, ``rebalance - 2 days - lookback days`` at the earliest (the
    volatility-scaled score uses the same closes).
    """
    first = mondays(ms(p.development_start), ms(p.development_end_exclusive))[0]
    longest = max(item.lookback_days for item in CANDIDATES)
    return min(first - (2 + longest) * DAY_MS, ms(p.development_start))


def _start_problem(
    path: Path, first_ms: int, symbol: str, name: str, p: XsProtocol
) -> str | None:
    """From the warm-up start, from the perpetual's recorded listing, or from
    the symbol's recorded late start (amendment 2) when that start is no later
    than the earliest timestamp the study reads."""
    if first_ms <= ms(p.warmup_start):
        return None
    late = dict(p.late_starts).get(symbol)
    if late is not None and first_ms == ms(late):
        needed = earliest_read_ms(p)
        if first_ms <= needed:
            return None
        return (
            f"{symbol} {name}: starts {iso(first_ms)} (its recorded late start),"
            f" after {iso(needed)}, the earliest timestamp the study reads"
        )
    with path.open("r", encoding="utf-8") as handle:
        header = handle.readline()
    meta = dict(
        part.split("=", 1) for part in header.removeprefix("# ").split() if "=" in part
    )
    listed = meta.get("first_candle")
    if listed is not None and ms(listed.replace("Z", "")[:19]) == first_ms:
        return None
    return (
        f"{symbol} {name}: starts {iso(first_ms)}, after the"
        f" {p.warmup_start} warm-up start and not at its listing"
    )


def late_start_provenance(p: XsProtocol) -> list[dict[str, str]]:
    """Amendment 2 as the report states it: each recorded late start and the
    earliest timestamp it had to precede (#685)."""
    needed = iso(earliest_read_ms(p))
    return [
        {
            "symbol": symbol,
            "start": iso(ms(start)),
            "earliest_read": needed,
            "amendment": p.amendment_2,
        }
        for symbol, start in p.late_starts
    ]


def preflight(
    root: Path, margins: MarginSchedule, p: XsProtocol = PROTOCOL
) -> tuple[dict[str, dict[str, FileCheck]], list[str]]:
    """Validate every input before any evaluation or holdout claim."""
    checks: dict[str, dict[str, FileCheck]] = {}
    problems: list[str] = []
    end = ms(p.holdout_end_exclusive)
    for symbol in p.symbols:
        try:
            paths = _files(root, symbol)
            hours = paths["funding"].stem.rsplit("_", 1)[1]
            files = {
                "klines_1d": check_file(paths["klines_1d"], symbol, "klines", "1d"),
                "klines_1h": check_file(paths["klines_1h"], symbol, "klines", "1h"),
                "mark_1h": check_file(paths["mark_1h"], symbol, "mark", "1h"),
                "funding": check_file(paths["funding"], symbol, "funding", "1h", hours),
            }
        except (StudyError, ValueError, OSError, IndexError) as exc:
            problems.append(f"{symbol}: {exc}")
            continue
        checks[symbol] = files
        for name in ("klines_1d", "klines_1h", "mark_1h"):
            step = DAY_MS if name == "klines_1d" else HOUR_MS
            if files[name].last_ms < end - step:
                problems.append(f"{symbol} {name}: ends {iso(files[name].last_ms)}")
            problem = _start_problem(paths[name], files[name].first_ms, symbol, name, p)
            if problem is not None:
                problems.append(problem)
        step = int(hours.removesuffix("h")) * HOUR_MS
        if files["funding"].last_ms < end - step:
            problems.append(f"{symbol} funding: ends {iso(files['funding'].last_ms)}")
        problems += _settlement_problems(paths, files, end)
        try:
            _check_margin_coverage(
                margins,
                symbol,
                datetime.fromtimestamp(ms(p.warmup_start) / 1000, UTC),
                datetime.fromtimestamp(end / 1000, UTC),
                p.capital_usdt * 4,  # carry Amendment 1: capital <= cap / 4
            )
        except StudyError as exc:
            problems.append(str(exc))
    return checks, problems


def _settlement_problems(
    paths: Mapping[str, Path], files: Mapping[str, FileCheck], end_ms: int
) -> list[str]:
    """E11b: every settlement after the candles start needs a 1h bar and a mark."""
    settlements = {
        int(row[0])
        for row in stream_rows(paths["funding"], files["funding"].sha256, end_ms)
    }
    found = []
    for name in ("klines_1h", "mark_1h"):
        present = {
            int(row[0])
            for row in stream_rows(paths[name], files[name].sha256, end_ms)
            if int(row[0]) in settlements
        }
        missing = sorted(
            t for t in settlements if t >= files[name].first_ms and t not in present
        )
        if missing:
            found.append(
                f"{paths[name].name}: no bar at funding settlement {iso(missing[0])}"
                f" ({len(missing)} in all)"
            )
    return found


def _bars(path: Path, sha: str, start_ms: int, end_ms: int) -> Iterator[Bar]:
    for row in stream_rows(path, sha, end_ms):
        if int(row[0]) >= start_ms:
            yield Bar(int(row[0]), D(row[1]), D(row[2]), D(row[3]), D(row[4]))


def feeds(
    root: Path,
    checks: Mapping[str, Mapping[str, FileCheck]],
    start_ms: int,
    end_ms: int,
) -> dict[str, Feed]:
    """Each symbol's inputs for [start, end); no row at or after ``end`` is
    parsed (the development run computes nothing on the holdout)."""
    out = {}
    for symbol, files in checks.items():
        paths = _files(root, symbol)
        daily = {
            int(row[0]): D(row[4])
            for row in stream_rows(
                paths["klines_1d"], files["klines_1d"].sha256, end_ms
            )
            if int(row[0]) + DAY_MS <= end_ms
        }
        funding = {
            int(row[0]): D(row[1])
            for row in stream_rows(paths["funding"], files["funding"].sha256, end_ms)
            if int(row[0]) >= start_ms
        }
        out[symbol] = Feed(
            daily,
            _bars(paths["klines_1h"], files["klines_1h"].sha256, start_ms, end_ms),
            _bars(paths["mark_1h"], files["mark_1h"].sha256, start_ms, end_ms),
            funding,
        )
    return out


# --------------------------------------------------------------------------
# Statistics of one run.


def _yearly(daily: Sequence[tuple[int, Decimal]]) -> dict[str, Decimal]:
    """Net return per calendar year from the 00:00 equity at its edges."""
    by_time = dict(daily)
    years: dict[str, Decimal] = {}
    first = datetime.fromtimestamp(daily[0][0] / 1000, UTC).year
    last = datetime.fromtimestamp(daily[-1][0] / 1000, UTC).year
    for year in range(first, last + 1):
        start, end = ms(f"{year}-01-01"), ms(f"{year + 1}-01-01")
        if start in by_time and end in by_time:
            years[str(year)] = by_time[end] / by_time[start] - 1
    return years


def _max_drawdown(daily: Sequence[tuple[int, Decimal]]) -> Decimal:
    peak, worst = D(0), D(0)
    for _, equity in daily:
        peak = max(peak, equity)
        if peak > 0:
            worst = max(worst, (peak - equity) / peak)
    return worst


def _btc_regime(
    btc: Mapping[int, Decimal], daily: Sequence[tuple[int, Decimal]]
) -> dict[str, Any]:
    """Information only: mean daily net return with BTC above or below its
    200-day average on the last daily close before each day."""
    split: dict[str, list[Decimal]] = {"ABOVE_200D": [], "BELOW_200D": []}
    unavailable = 0
    for (start, before), (_, after) in zip(daily, daily[1:]):
        closes = [btc.get(start - (i + 1) * DAY_MS) for i in range(200)]
        if any(c is None for c in closes):
            unavailable += 1
            continue
        known = [c for c in closes if c is not None]
        average = sum(known, D(0)) / D(200)
        split["ABOVE_200D" if known[0] > average else "BELOW_200D"].append(
            after / before - 1
        )
    return {
        tag: {"days": len(values), "mean_daily_net_return": _mean(values)}
        for tag, values in split.items()
    } | {"days_unavailable": unavailable}


def _mean(values: Sequence[Decimal]) -> Decimal | None:
    return sum(values, D(0)) / D(len(values)) if values else None


def summarise(
    result: SetResult,
    btc_closes: Mapping[int, Decimal],
    *,
    trials: int,
    p: XsProtocol = PROTOCOL,
    edge: bool,
) -> dict[str, Any]:
    daily = result.daily_equity
    returns = v2.daily_net_returns([equity for _, equity in daily])
    stats = v2.moments(returns)
    years = len(returns) / D(365)
    average_equity = sum((e for _, e in daily), D(0)) / D(len(daily))
    summary: dict[str, Any] = {
        "days": len(returns),
        "rebalances": result.rebalances,
        "final_equity": daily[-1][1],
        "net_return": daily[-1][1] / daily[0][1] - 1,
        "mean_daily_net_return": stats.mean,
        "annualised_sharpe": stats.annualised_sharpe,
        "max_drawdown": _max_drawdown(daily),
        # owner-answer:fxs-build-details (a): information only, never a hurdle.
        "max_drawdown_1h_mark_information_only": result.max_drawdown_1h_mark,
        "yearly_net_return": _yearly(daily),
        "liquidations": result.liquidations,
        "liquidation_unchecked_bars": result.unchecked_bars,
        "contributions": {
            "by_leg": dict(result.ledger.legs),
            "by_symbol": dict(sorted(result.ledger.pnl.items())),
            "funding_total": sum(result.ledger.funding.values(), D(0)),
            "funding_by_symbol": dict(sorted(result.ledger.funding.items())),
            "fees_total": sum(result.ledger.fees.values(), D(0)),
        },
        "turnover": {
            "traded_notional": result.ledger.traded_notional,
            "per_year_of_average_equity": result.ledger.traded_notional
            / average_equity
            / years,
        },
        "btc_regime": _btc_regime(btc_closes, daily),
        "daily_equity": [[iso(t), e] for t, e in daily],
    }
    if edge:
        summary["bootstrap_lower_bound"] = v2.bootstrap_lower_bound(
            returns,
            mean_block=p.mean_block_days,
            resamples=p.bootstrap_resamples,
            seed=p.bootstrap_seed,
            quantile=p.bootstrap_quantile,
        )
        summary["deflated_sharpe"] = v2.deflated_sharpe(returns, trials)
    return summary


# --------------------------------------------------------------------------
# Hurdles and verdicts.


def development_hurdles(
    dev: Mapping[str, Any], stressed: Mapping[str, Any], p: XsProtocol = PROTOCOL
) -> list[dict[str, Any]]:
    positive_years = sum(1 for value in dev["yearly_net_return"].values() if value > 0)
    return [
        _h("D_DAYS", "SAMPLE", dev["days"], ">=", p.min_development_days),
        _h(
            "D_REBALANCES",
            "SAMPLE",
            dev["rebalances"],
            ">=",
            p.min_development_rebalances,
        ),
        _h("D_BOOTSTRAP_LOWER_BOUND", "EDGE", dev["bootstrap_lower_bound"], ">", D(0)),
        _h(
            "D_DEFLATED_SHARPE",
            "EDGE",
            dev["deflated_sharpe"],
            ">=",
            p.deflated_sharpe_minimum,
        ),
        _h(
            "D_ANNUALISED_SHARPE",
            "OTHER",
            dev["annualised_sharpe"],
            ">=",
            p.development_min_sharpe,
        ),
        _h(
            "D_MAX_DRAWDOWN",
            "RISK",
            dev["max_drawdown"],
            "<=",
            p.development_max_drawdown,
        ),
        _h(
            "D_POSITIVE_YEARS",
            "OTHER",
            positive_years,
            ">=",
            p.development_positive_years,
        ),
        _h(
            "D_MEAN_AT_1_5X_COSTS",
            "RETURN",
            stressed["mean_daily_net_return"],
            ">",
            D(0),
        ),
    ]


def holdout_hurdles(
    hold: Mapping[str, Any], p: XsProtocol = PROTOCOL
) -> list[dict[str, Any]]:
    return [
        _h("H_NET_RETURN", "RETURN", hold["net_return"], ">", D(0)),
        _h(
            "H_ANNUALISED_SHARPE",
            "OTHER",
            hold["annualised_sharpe"],
            ">=",
            p.holdout_min_sharpe,
        ),
        _h(
            "H_MAX_DRAWDOWN", "RISK", hold["max_drawdown"], "<=", p.holdout_max_drawdown
        ),
    ]


def _h(
    name: str, kind: str, value: Any, comparator: str, threshold: Any
) -> dict[str, Any]:
    met = {
        ">=": value >= threshold,
        ">": value > threshold,
        "<=": value <= threshold,
    }[comparator]
    return {
        "hurdle": name,
        "kind": kind,
        "value": value,
        "comparator": comparator,
        "threshold": threshold,
        "met": bool(met),
    }


UNAVAILABLE = "UNAVAILABLE"
MARK_GAP_WHILE_HELD = "MARK_GAP_WHILE_HELD"


def candidate_verdict(
    d_hurdles: Sequence[Mapping[str, Any]],
    h_hurdles: Sequence[Mapping[str, Any]],
    *,
    runs: Sequence[Mapping[str, Any]],
    dev: Mapping[str, Any],
    stressed: Mapping[str, Any],
    design_mds80: Decimal,
    p: XsProtocol = PROTOCOL,
) -> v2.Verdict:
    """owner-answer:fxs-mark-gaps: a candidate with any held hour without a
    mark (in any of its D / H runs, 1x or 1.5x) gets no verdict: UNAVAILABLE,
    MARK_GAP_WHILE_HELD (V2 step 1, required data missing; not evidence
    against the rule). It can never pass; the gaps stay reported. Every other
    candidate is judged by ``verdict``."""
    if any(int(run["liquidation_unchecked_bars"]) > 0 for run in runs):
        return v2.Verdict(UNAVAILABLE, MARK_GAP_WHILE_HELD)
    return verdict(
        d_hurdles, h_hurdles, dev=dev, stressed=stressed, design_mds80=design_mds80, p=p
    )


def verdict(
    d_hurdles: Sequence[Mapping[str, Any]],
    h_hurdles: Sequence[Mapping[str, Any]],
    *,
    dev: Mapping[str, Any],
    stressed: Mapping[str, Any],
    design_mds80: Decimal,
    p: XsProtocol = PROTOCOL,
) -> v2.Verdict:
    """Amendment 1's order. Step 3 looks at D only, as written."""
    as_v2 = [v2.Hurdle(h["hurdle"], h["kind"], h["met"]) for h in d_hurdles]
    if any(not h.met for h in as_v2 if h.kind == "SAMPLE"):
        return v2.Verdict(v2.UNDERPOWERED, v2.SAMPLE_MINIMUM_NOT_MET)
    if all(h["met"] for h in [*d_hurdles, *h_hurdles]):
        return v2.Verdict(v2.PASS_TO_FORWARD, "ALL_HURDLES_MET")
    step3 = v2.v2_verdict(
        as_v2,
        mean_net=dev["mean_daily_net_return"],
        mean_net_stressed=stressed["mean_daily_net_return"],
        design_mds80=design_mds80,
        target_sharpe=p.target_sharpe,
        step5=dev["liquidations"] == 0,  # Amendment 1: "no liquidation"
    )
    if step3.status == v2.UNDERPOWERED:
        return step3
    return v2.Verdict(
        v2.FAIL, step3.reason if step3.status == v2.FAIL else "H_HURDLE_NOT_MET"
    )


# --------------------------------------------------------------------------
# Stages.


@dataclass(frozen=True)
class Binding:
    provenance: dict[str, Any]
    margin_sha256: str
    trials: int


def _repo(repo: Path) -> Path:
    """The run must execute this checkout's code, not an installed copy."""
    here = Path(__file__).resolve()
    root = repo.resolve()
    if root not in here.parents:
        raise ProvenanceError(
            "The study module is not running from the given repository checkout;"
            " run it from an editable install of that checkout."
        )
    return root


def bind(
    root: Path,
    repo: Path,
    margin_path: Path,
    checks: Mapping[str, Mapping[str, FileCheck]],
    *,
    git: Git | None = None,
    ledger_path: Path = trial_ledger.LEDGER_PATH,
    p: XsProtocol = PROTOCOL,
) -> Binding:
    """V2 provenance and ledger, before any computation (fails closed)."""
    ledger = trial_ledger.require(ledger_path, p.ledger_minimum_n)
    rows, _ = trial_ledger.load(ledger_path)
    for study, needed in REQUIRED_LEDGER_STUDIES.items():
        versions = {
            row.version_key
            for row in rows
            if row.counts_toward_n and row.protocol_id == study
        }
        if len(versions) < needed:
            raise trial_ledger.LedgerError(
                f"{study} is not recorded in the trial ledger ({len(versions)} of"
                f" its {needed} strategy versions); F-XS is not run until a merged"
                " pull request adds them all (owner-answer:fxs-build-details)."
            )
    own = {(c.strategy_id, str(c.version)) for c in CANDIDATES}
    counted = {row.version_key for row in rows if row.counts_toward_n}
    inputs = {
        f"{symbol}/{name}": _files(root, symbol)[name]
        for symbol in sorted(checks)
        for name in DATASETS
    }
    inputs["margin_tiers"] = margin_path
    block = provenance(
        git=git or run_git(_repo(repo)),
        protocol_sha256=p.content_sha256,
        strategy_sha256=strategy_digests(),
        inputs=inputs,
        ledger_sha256=ledger["ledger_sha256"],
        ledger_n=ledger["ledger_n"],
    )
    for symbol, files in checks.items():
        for name in DATASETS:
            if block["inputs"][f"{symbol}/{name}"] != files[name].sha256:
                raise StudyError(f"{symbol} {name}: changed during preflight")
    return Binding(block, margins_sha256(margin_path, p), len(counted | own))


def margins_sha256(margin_path: Path, p: XsProtocol = PROTOCOL) -> str:
    return load_margin_schedule(margin_path, symbols=p.symbols).content_sha256


def _write(path: Path, value: Any, *, exclusive: bool = False) -> None:
    with path.open("x" if exclusive else "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(_jsonable(value), sort_keys=True, indent=2) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _set_results(
    root: Path,
    checks: Mapping[str, Mapping[str, FileCheck]],
    margins: MarginSchedule,
    start: int,
    end: int,
    *,
    trials: int,
    edge: bool,
    p: XsProtocol,
) -> dict[str, Any]:
    def run(item: Candidate | None, multiplier: Decimal) -> SetResult:
        return run_set(
            feeds(root, checks, start, end),
            margins,
            start,
            end,
            candidate=item,
            multiplier=multiplier,
            p=p,
        )

    btc = feeds(root, {"BTCUSDT": checks["BTCUSDT"]}, start, end)[
        "BTCUSDT"
    ].daily_closes
    out: dict[str, Any] = {
        "start": iso(start),
        "end_exclusive": iso(end),
        "candidates": {},
    }
    for item in CANDIDATES:
        base = run(item, D(1))
        stressed = run(item, p.cost_stress)
        out["candidates"][item.candidate_id] = {
            "costs_1x": summarise(base, btc, trials=trials, p=p, edge=edge)
            | {"selections": base.selections},
            "costs_1.5x": summarise(stressed, btc, trials=trials, p=p, edge=False),
        }
    basket = run(None, D(1))
    out["equal_weight_basket"] = summarise(basket, btc, trials=trials, p=p, edge=False)
    out["cash"] = {"net_return": D(0), "note": "cash at 0% (conservative)"}
    return out


def _header(p: XsProtocol, binding: Binding, margins: MarginSchedule) -> dict[str, Any]:
    trials = binding.trials
    days = (ms(p.development_end_exclusive) - ms(p.development_start)) // DAY_MS
    z_gate = v2.deflated_sharpe_z_gate(trials, p.deflated_sharpe_minimum)
    return {
        "label": LABEL,
        "report_type": "FUTURES_XS_TREND",
        "protocol": p.describe(),
        "protocol_sha256": p.content_sha256,
        "strategy_sha256": strategy_digests(),
        "provenance": binding.provenance,
        # owner-answer:fxs-sol-start (#685): the recorded late starts.
        "input_late_starts": late_start_provenance(p),
        "margin_sha256": binding.margin_sha256,
        "margin_source": margins.source,
        "margin_retrieved_at": margins.retrieved_at,
        "deflated_sharpe_trials": trials,
        "design": {
            "T": days,
            "N": trials,
            "z_gate": z_gate,
            "mds80": v2.mds80(z_gate, days),
            "target_sharpe": p.target_sharpe,
        },
        "build_details": list(BUILD_DETAILS),
        "limitations": list(LIMITATIONS),
    }


def run_xs_study(
    root: Path,
    out: Path,
    margin_path: Path,
    *,
    repo: Path,
    stage: str = "development",
    git: Git | None = None,
    ledger_path: Path = trial_ledger.LEDGER_PATH,
    p: XsProtocol = PROTOCOL,
) -> dict[str, Any]:
    if stage not in STAGES:
        raise StudyError(f"Unknown F-XS stage {stage!r}.")
    with localcontext() as context:
        context.prec = 40
        margins = load_margin_schedule(margin_path, symbols=p.symbols)
        checks, problems = preflight(root, margins, p)
        if problems:
            raise StudyError(
                "Input preflight failed (nothing evaluated): " + "; ".join(problems)
            )
        binding = bind(
            root, repo, margin_path, checks, git=git, ledger_path=ledger_path, p=p
        )
        path = out / f"{REPORT_NAME}.json"
        if stage == "development":
            return _development(root, path, checks, margins, binding, p)
        return _holdout(root, path, checks, margins, binding, p)


def _development(
    root: Path,
    path: Path,
    checks: Mapping[str, Mapping[str, FileCheck]],
    margins: MarginSchedule,
    binding: Binding,
    p: XsProtocol,
) -> dict[str, Any]:
    if path.exists():
        raise StudyError(f"{path} exists; development is written once.")
    report = _header(p, binding, margins)
    development = _jsonable(
        _set_results(
            root,
            checks,
            margins,
            ms(p.development_start),
            ms(p.development_end_exclusive),
            trials=binding.trials,
            edge=True,
            p=p,
        )
    )
    report["development"] = development
    report["development_sha256"] = digest(development)
    report["holdout"] = {
        "status": "NOT_RUN",
        "reason": "Run --stage holdout once to claim H.",
    }
    report["verdicts"] = {}
    path.parent.mkdir(parents=True, exist_ok=True)
    _write(path, report, exclusive=True)
    path.with_suffix(".md").write_text(
        to_markdown(report), encoding="utf-8", newline="\n"
    )
    return report


def _holdout(
    root: Path,
    path: Path,
    checks: Mapping[str, Mapping[str, FileCheck]],
    margins: MarginSchedule,
    binding: Binding,
    p: XsProtocol,
) -> dict[str, Any]:
    try:
        report = json.loads(path.read_text("utf-8"))
    except FileNotFoundError as exc:
        raise StudyError("Run --stage development first.") from exc
    expected = _jsonable(_header(p, binding, margins))
    frozen = {key: report.get(key) for key in expected}
    development = report.get("development")
    if (
        frozen != expected
        or not isinstance(development, dict)
        or report.get("development_sha256") != digest(development)
        or report.get("holdout", {}).get("status") != "NOT_RUN"
    ):
        raise StudyError(
            "Holdout refused: the commit, ledger, protocol, margin file, inputs or"
            " development result differ from the frozen development run."
            " Nothing was claimed."
        )
    claim = root / CLAIM_NAME
    try:
        _write(
            claim,
            {
                "provenance": binding.provenance,
                "development_sha256": report["development_sha256"],
            },
            exclusive=True,
        )
    except FileExistsError as exc:
        raise StudyError("F-XS holdout already claimed; no repeat evaluation.") from exc
    holdout = _jsonable(
        _set_results(
            root,
            checks,
            margins,
            ms(p.holdout_start),
            ms(p.holdout_end_exclusive),
            trials=binding.trials,
            edge=False,
            p=p,
        )
    )
    report["holdout"] = holdout
    design_mds80 = D(report["design"]["mds80"])
    verdicts = {}
    for item in CANDIDATES:
        dev = _decimals(development["candidates"][item.candidate_id]["costs_1x"])
        stressed = _decimals(development["candidates"][item.candidate_id]["costs_1.5x"])
        hold = _decimals(holdout["candidates"][item.candidate_id]["costs_1x"])
        hold_stressed = _decimals(
            holdout["candidates"][item.candidate_id]["costs_1.5x"]
        )
        d_h = development_hurdles(dev, stressed, p)
        h_h = holdout_hurdles(hold, p)
        result = candidate_verdict(
            d_h,
            h_h,
            runs=(dev, stressed, hold, hold_stressed),
            dev=dev,
            stressed=stressed,
            design_mds80=design_mds80,
            p=p,
        )
        verdicts[item.candidate_id] = {
            "strategy_id": item.strategy_id,
            "strategy_version": item.version,
            "status": result.status,
            "reason": result.reason,
            "actionable": False,
            "hurdles": d_h + h_h,
        }
    report["verdicts"] = _jsonable(verdicts)
    report.pop("report_sha256", None)
    report["report_sha256"] = digest(report)
    _write(path, report)
    path.with_suffix(".md").write_text(
        to_markdown(report), encoding="utf-8", newline="\n"
    )
    return report


def _decimals(summary: Mapping[str, Any]) -> dict[str, Any]:
    """The judged figures back from the JSON (strings) as Decimal."""
    return {
        "days": int(summary["days"]),
        "rebalances": int(summary["rebalances"]),
        "net_return": D(summary["net_return"]),
        "mean_daily_net_return": D(summary["mean_daily_net_return"]),
        "annualised_sharpe": D(summary["annualised_sharpe"]),
        "max_drawdown": D(summary["max_drawdown"]),
        "yearly_net_return": {k: D(v) for k, v in summary["yearly_net_return"].items()},
        "liquidations": int(summary["liquidations"]),
        "liquidation_unchecked_bars": int(summary["liquidation_unchecked_bars"]),
        "bootstrap_lower_bound": D(summary["bootstrap_lower_bound"])
        if "bootstrap_lower_bound" in summary
        else None,
        "deflated_sharpe": D(summary["deflated_sharpe"])
        if "deflated_sharpe" in summary
        else None,
    }


def to_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        f"# {REPORT_NAME} (F-XS)",
        "",
        f"**{report['label']}**",
        "",
        f"- Code commit: `{report['provenance']['code_commit']}` (clean tree)",
        f"- Protocol sha256: `{report['protocol_sha256']}`",
        *(
            f"- Late start (amendment 2): {item['symbol']} from {item['start']},"
            f" before the earliest timestamp read, {item['earliest_read']}"
            for item in report.get("input_late_starts", [])
        ),
        f"- Trial ledger: N = {report['provenance']['ledger_n']}, sha256 `{report['provenance']['ledger_sha256']}`; deflated-Sharpe trials {report['deflated_sharpe_trials']}",
        f"- Design: T = {report['design']['T']}, z_gate = {report['design']['z_gate']}, MDS80 = {report['design']['mds80']} (target Sharpe {report['design']['target_sharpe']})",
        "",
        "| Set | Candidate | Net return | Sharpe (ann.) | Max DD | Bootstrap LB | Deflated Sharpe | Rebalances | Liquidations |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name in ("development", "holdout"):
        block = report.get(name, {})
        for cid, item in block.get("candidates", {}).items():
            s = item["costs_1x"]
            lines.append(
                f"| {name} | {cid} | {s['net_return']} | {s['annualised_sharpe']} | {s['max_drawdown']}"
                f" | {s.get('bootstrap_lower_bound', '-')} | {s.get('deflated_sharpe', '-')}"
                f" | {s['rebalances']} | {s['liquidations']} |"
            )
    lines += ["", "## Verdicts", ""]
    verdicts = report.get("verdicts") or {}
    if not verdicts:
        lines.append("Holdout not run yet: no verdict.")
    for cid, item in verdicts.items():
        lines.append(
            f"- **{cid}**: {item['status']} ({item['reason']}); never actionable."
        )
    lines += ["", "## Build details", ""] + [f"- {d}" for d in report["build_details"]]
    lines += ["", "## Limitations", ""] + [f"- {d}" for d in report["limitations"]]
    return "\n".join(lines) + "\n"
