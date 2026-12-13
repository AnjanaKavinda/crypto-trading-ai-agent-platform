"""F-VT study (#679): the ``validate`` stage (check (a)).

``futures-vt-trend-v1`` as approved (``claude-note:F-VT-final`` on #516, with
``owner-answer:F-VT``, ``owner-answer:F-VT-risk`` and
``owner-answer:F-VT-holdout-data``). The holdout (2020-03-01 -> 2020-12-31)
locks only once this check passes and the operator posts the outcome on #516.

``validate`` computes no return and reads no strategy code. For BTCUSDT and
ETHUSDT it confirms, from two separate folders (#671: each has its own
funding file):

- ``daily`` (1d klines from 2019-12-01; signals and warm-up): the file passes
  the E11b validation, its first candle opens on or before 2019-12-07 (85
  daily closes before 2020-03-01, as an 84-day return needs), and it covers
  every day of the holdout. Its funding file is not used.
- ``hourly`` (1h klines, 1h mark and funding from 2019-12-24): every file
  passes the E11b validation and covers 2020-03-01 -> 2020-12-31, and the 1h
  mark has **no gap** in that range, whether or not a coin would be held.

Any failure stops with every reason found (fail closed) and writes nothing.
On success it writes ``futures-vt-trend-v1-validate.json``, bound to the code
commit (clean tree, V2 4A) and the SHA256 of every file it checked. The
holdout stage (built next) refuses to claim H unless that record passed for
the same file digests.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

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
    code_commit,
    file_sha256,
    run_git,
)
from trading_platform_api.research.report import StudyError

PROTOCOL_ID = "futures-vt-trend-v1"
VALIDATE_NAME = f"{PROTOCOL_ID}-validate.json"
SYMBOLS = ("BTCUSDT", "ETHUSDT")
DAY_MS = 24 * HOUR_MS
# Check (a) as approved: the warm-up and the holdout range.
WARMUP_FIRST_CANDLE_LATEST = "2019-12-07"
HOLDOUT_START = "2020-03-01"
HOLDOUT_END_EXCLUSIVE = "2021-01-01"
D = Decimal
LABEL = "RESEARCH_VALIDATION_ONLY - NO RESULT COMPUTED - NO TRADING AUTHORITY"


def ms(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


def iso(milliseconds: int) -> str:
    return (
        datetime.fromtimestamp(milliseconds / 1000, UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


def input_paths(daily: Path, hourly: Path, symbol: str) -> dict[str, Path]:
    """Every file F-VT reads for one coin; the ``daily`` funding is not one."""
    return {
        f"daily/{symbol}/klines_1d": kline_path(daily, symbol, "klines", "1d"),
        f"hourly/{symbol}/klines_1h": kline_path(hourly, symbol, "klines", "1h"),
        f"hourly/{symbol}/mark_1h": kline_path(hourly, symbol, "mark", "1h"),
        f"hourly/{symbol}/funding": funding_path(hourly, symbol),
    }


def _mark_gaps(path: Path, check: FileCheck, start: int, end: int) -> list[int]:
    """Every missing 1h mark open in [start, end)."""
    present = {
        int(row[0])
        for row in stream_rows(path, check.sha256, end)
        if int(row[0]) >= start
    }
    return [at for at in range(start, end, HOUR_MS) if at not in present]


def _coin(
    daily: Path, hourly: Path, symbol: str
) -> tuple[dict[str, FileCheck], list[str]]:
    problems: list[str] = []
    try:
        paths = input_paths(daily, hourly, symbol)
    except StudyError as exc:  # no or several hourly funding files
        return {}, [f"{symbol} hourly: {exc}"]
    hours = paths[f"hourly/{symbol}/funding"].stem.rsplit("_", 1)[1]
    checks: dict[str, FileCheck] = {}
    for name, path in paths.items():
        dataset, _, interval = name.rsplit("/", 1)[1].partition("_")
        try:
            checks[name] = check_file(path, symbol, dataset, interval or "1h", hours)
        except (StudyError, ValueError, OSError, IndexError) as exc:
            problems.append(f"{name}: {exc}")
    start, end = ms(HOLDOUT_START), ms(HOLDOUT_END_EXCLUSIVE)
    one_d = checks.get(f"daily/{symbol}/klines_1d")
    if one_d is not None:
        if one_d.first_ms > ms(WARMUP_FIRST_CANDLE_LATEST):
            problems.append(
                f"daily/{symbol}/klines_1d: first candle {iso(one_d.first_ms)} is "
                f"after {WARMUP_FIRST_CANDLE_LATEST} (the warm-up needs 85 daily "
                f"closes before {HOLDOUT_START})"
            )
        if one_d.last_ms < end - DAY_MS:
            problems.append(
                f"daily/{symbol}/klines_1d: ends {iso(one_d.last_ms)}, before the "
                "last holdout day"
            )
    step = int(hours.removesuffix("h")) * HOUR_MS
    for name, last_needed in (
        ("klines_1h", end - HOUR_MS),
        ("mark_1h", end - HOUR_MS),
        ("funding", end - step),
    ):
        check = checks.get(f"hourly/{symbol}/{name}")
        if check is None:
            continue
        if check.first_ms > start or check.last_ms < last_needed:
            problems.append(
                f"hourly/{symbol}/{name}: covers {iso(check.first_ms)} to "
                f"{iso(check.last_ms)}, not {HOLDOUT_START} to the end of "
                "2020-12-31"
            )
    mark = checks.get(f"hourly/{symbol}/mark_1h")
    if mark is not None:
        gaps = _mark_gaps(paths[f"hourly/{symbol}/mark_1h"], mark, start, end)
        if gaps:
            problems.append(
                f"hourly/{symbol}/mark_1h: {len(gaps)} missing 1h mark candle(s) "
                f"in the holdout, first {iso(gaps[0])} (no mark gap is allowed)"
            )
    return checks, problems


def _repo(repo: Path) -> Path:
    """The check must run this checkout's code, not an installed copy."""
    here = Path(__file__).resolve()
    root = repo.resolve()
    if root not in here.parents:
        raise ProvenanceError(
            "The study module is not running from the given repository checkout;"
            " run it from an editable install of that checkout."
        )
    return root


def run_validate(
    daily: Path,
    hourly: Path,
    out: Path,
    *,
    repo: Path,
    git: Git | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Check (a): validate every F-VT input; write the record or raise."""
    commit = code_commit(git or run_git(_repo(repo)))
    problems: list[str] = []
    for name, folder in (("daily", daily), ("hourly", hourly)):
        if not (folder / "um-futures").is_dir():
            problems.append(f"the {name} folder {folder / 'um-futures'} is missing")
    if problems:
        raise StudyError(
            "F-VT validate failed (nothing written): " + "; ".join(problems)
        )
    checks: dict[str, FileCheck] = {}
    for symbol in SYMBOLS:
        found, issues = _coin(daily, hourly, symbol)
        checks |= found
        problems += issues
    if problems:
        raise StudyError(
            "F-VT validate failed (nothing written): " + "; ".join(problems)
        )
    inputs: dict[str, str] = {}
    for symbol in SYMBOLS:
        for name, path in input_paths(daily, hourly, symbol).items():
            sha = file_sha256(path)
            if sha != checks[name].sha256:
                raise StudyError(f"{name}: changed during validation")
            inputs[name] = sha
    record = {
        "label": LABEL,
        "report_type": "FUTURES_VT_VALIDATE",
        "protocol_id": PROTOCOL_ID,
        "status": "PASS",
        "check": "claude-note:F-VT-final check (a)",
        "code_commit": commit,
        "validated_at": (now or datetime.now(UTC)).astimezone(UTC).isoformat(),
        "warmup_first_candle_latest": WARMUP_FIRST_CANDLE_LATEST,
        "holdout": {"start": HOLDOUT_START, "end_exclusive": HOLDOUT_END_EXCLUSIVE},
        "inputs": dict(sorted(inputs.items())),
        "files": {
            name: {
                "file": check.path,
                "first": iso(check.first_ms),
                "last": iso(check.last_ms),
                "rows": check.rows,
                "accepted_events": list(check.events),
            }
            for name, check in sorted(checks.items())
        },
        "returns_computed": False,
    }
    out.mkdir(parents=True, exist_ok=True)
    path = out / VALIDATE_NAME
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, sort_keys=True, indent=2) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return record


def require_validated(out: Path, daily: Path, hourly: Path) -> Mapping[str, Any]:
    """For the holdout: a passing validate record for exactly these files."""
    path = out / VALIDATE_NAME
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise StudyError(
            f"No F-VT validate record at {path}: run --stage validate first "
            "(check (a)); the holdout is not claimed."
        ) from None
    except ValueError:
        raise StudyError(f"{path} is unreadable; the holdout is not claimed.") from None
    if (
        not isinstance(record, dict)
        or record.get("status") != "PASS"
        or record.get("protocol_id") != PROTOCOL_ID
        or not isinstance(record.get("inputs"), dict)
    ):
        raise StudyError(f"{path} is not a passing F-VT validate record.")
    current = {
        name: file_sha256(item)
        for symbol in SYMBOLS
        for name, item in input_paths(daily, hourly, symbol).items()
    }
    changed = sorted(
        name
        for name in current.keys() | record["inputs"].keys()
        if current.get(name) != record["inputs"].get(name)
    )
    if changed:
        raise StudyError(
            "Input files changed after the passing validate record ("
            + ", ".join(changed)
            + "); run --stage validate again. The holdout is not claimed."
        )
    return record


# ==========================================================================
# Development and holdout (#679 part 2).

REPORT_NAME = PROTOCOL_ID
# The margin file may be the 13-perpetual file F-XS and IF1 use
# (if1-margin-tiers); F-VT needs its BTCUSDT and ETHUSDT tiers only.
MARGIN_FILE_SYMBOLS = (
    "BTCUSDT",
    "ETHUSDT",
    "BNBUSDT",
    "SOLUSDT",
    "XRPUSDT",
    "DOGEUSDT",
    "ADAUSDT",
    "AVAXUSDT",
    "LINKUSDT",
    "LTCUSDT",
    "DOTUSDT",
    "TRXUSDT",
    "BCHUSDT",
)
CLAIM_NAME = f".{PROTOCOL_ID}-holdout.claim.json"
STAGES = ("validate", "development", "holdout")
RESEARCH_LABEL = "RESEARCH_SIMULATION_ONLY - NO TRADING AUTHORITY"
UNAVAILABLE = "UNAVAILABLE"
MARK_GAP_WHILE_HELD = "MARK_GAP_WHILE_HELD"
LIMITATIONS = (
    "Simulation only: no qualification, trading, promotion or live authority.",
    "Development prices were seen, and the long-only Spot versions of both "
    "rules ran on most of them in the tournament (pre-registration caveat).",
    "The holdout lies before development, is short (306 days), and 2020 is "
    "known in general terms to have trended up (pre-registration caveat).",
    "Margin tiers are owner-supplied current published values applied to the "
    "whole period; not a historical tier record.",
    "OHLC bars do not reveal intrabar order; liquidation uses each 1h bar's "
    "mark extreme.",
    "At 1,000 USDT and a 0.10 target, positions and especially the Monday "
    "reset trades (a few USDT) may be below the exchange's minimum order size; "
    "the simulation is scale-free, but a live account this size could not copy "
    "every reset. Binance's current minimums were not verified.",
    "Counting strategy versions as independent trials is conservative.",
)


def _vt():  # imported lazily: validate reads no strategy code
    from trading_platform_api.research import vt_trend

    return vt_trend


def _set_checks(
    daily: Path, hourly: Path, start: int, end: int, p: Any
) -> tuple[dict[str, FileCheck], list[str]]:
    """Every input valid and covering [start, end), with the warm-up before."""
    checks: dict[str, FileCheck] = {}
    problems: list[str] = []
    warmup = start - (max(p.return_days, p.ema_slow, p.vol_days) + 1) * DAY_MS
    for symbol in p.symbols:
        try:
            paths = input_paths(daily, hourly, symbol)
        except StudyError as exc:
            problems.append(f"{symbol} hourly: {exc}")
            continue
        hours = paths[f"hourly/{symbol}/funding"].stem.rsplit("_", 1)[1]
        for name, path in paths.items():
            dataset, _, interval = name.rsplit("/", 1)[1].partition("_")
            try:
                checks[name] = check_file(
                    path, symbol, dataset, interval or "1h", hours
                )
            except (StudyError, ValueError, OSError, IndexError) as exc:
                problems.append(f"{name}: {exc}")
                continue
            check = checks[name]
            step = (
                DAY_MS
                if interval == "1d"
                else int(hours.removesuffix("h")) * HOUR_MS
                if dataset == "funding"
                else HOUR_MS
            )
            first_needed = warmup if interval == "1d" else start
            if check.first_ms > first_needed or check.last_ms < end - step:
                problems.append(
                    f"{name}: covers {iso(check.first_ms)} to {iso(check.last_ms)}, "
                    f"not {iso(first_needed)} to {iso(end - step)}"
                )
    return checks, problems


def _feeds(
    daily: Path,
    hourly: Path,
    checks: Mapping[str, FileCheck],
    start: int,
    end: int,
    p: Any = None,
) -> dict[str, Any]:
    """Each coin's inputs for [start, end); no row at or after ``end`` is parsed."""
    vt = _vt()
    out = {}
    for symbol in (p or vt.PROTOCOL).symbols:
        paths = input_paths(daily, hourly, symbol)

        def bars(name: str, symbol: str = symbol, paths: Any = paths) -> Any:
            key = f"hourly/{symbol}/{name}"
            for row in stream_rows(paths[key], checks[key].sha256, end):
                if int(row[0]) >= start:
                    yield vt.Bar(
                        int(row[0]), D(row[1]), D(row[2]), D(row[3]), D(row[4])
                    )

        key_1d = f"daily/{symbol}/klines_1d"
        key_f = f"hourly/{symbol}/funding"
        out[symbol] = vt.Feed(
            {
                int(row[0]): D(row[4])
                for row in stream_rows(paths[key_1d], checks[key_1d].sha256, end)
                if int(row[0]) + DAY_MS <= end
            },
            bars("klines_1h"),
            bars("mark_1h"),
            {
                int(row[0]): D(row[1])
                for row in stream_rows(paths[key_f], checks[key_f].sha256, end)
                if int(row[0]) >= start
            },
        )
    return out


def _yearly(daily: Sequence[tuple[int, Decimal]]) -> dict[str, Decimal]:
    """Build detail 6: each calendar year in the set, edge to edge."""
    out: dict[str, Decimal] = {}
    by_year: dict[int, list[Decimal]] = {}
    for at, equity in daily:
        moment = datetime.fromtimestamp(at / 1000, UTC)
        # A 00:00 Jan 1 value closes the previous year and opens the next.
        if (moment.month, moment.day) == (1, 1) and by_year.get(moment.year - 1):
            by_year[moment.year - 1].append(equity)
        by_year.setdefault(moment.year, []).append(equity)
    for year, values in sorted(by_year.items()):
        if len(values) >= 2:
            out[str(year)] = values[-1] / values[0] - 1
    return out


def _max_drawdown(daily: Sequence[tuple[int, Decimal]]) -> Decimal:
    peak, worst = D(0), D(0)
    for _, equity in daily:
        peak = max(peak, equity)
        if peak > 0:
            worst = max(worst, (peak - equity) / peak)
    return worst


def _regime(
    btc: Mapping[int, Decimal], daily: Sequence[tuple[int, Decimal]]
) -> dict[str, Any]:
    """Information only: mean daily net return with BTC above or below its
    200-day average on the last daily close before each day."""
    split: dict[str, list[Decimal]] = {"ABOVE_200D": [], "BELOW_200D": []}
    unavailable = 0
    for (start, before), (_, after) in zip(daily, daily[1:]):
        closes = [btc.get(start - (i + 1) * DAY_MS) for i in range(200)]
        known = [c for c in closes if c is not None]
        if len(known) < 200:
            unavailable += 1
            continue
        average = sum(known, D(0)) / D(200)
        split["ABOVE_200D" if known[0] > average else "BELOW_200D"].append(
            after / before - 1
        )
    return {
        tag: {
            "days": len(values),
            "mean_daily_net_return": sum(values, D(0)) / D(len(values))
            if values
            else None,
        }
        for tag, values in split.items()
    } | {"days_unavailable": unavailable}


def _returns(result: Any) -> list[Decimal]:
    from trading_platform_api.research import statistics_v2 as v2

    return v2.daily_net_returns([equity for _, equity in result.daily_equity])


def summarise(
    result: Any,
    btc: Mapping[int, Decimal],
    *,
    benchmark: Sequence[Decimal] | None,
    trials: int,
    p: Any,
) -> dict[str, Any]:
    from trading_platform_api.research import statistics_v2 as v2

    daily = result.daily_equity
    returns = _returns(result)
    stats = v2.moments(returns)
    summary: dict[str, Any] = {
        "days": len(returns),
        "final_equity": daily[-1][1],
        "net_return": daily[-1][1] / daily[0][1] - 1,
        "mean_daily_net_return": stats.mean,
        "annualised_sharpe": stats.annualised_sharpe,
        "max_drawdown": _max_drawdown(daily),
        "max_drawdown_1h_mark_information_only": result.max_drawdown_1h_mark,
        "yearly_net_return": _yearly(daily),
        "liquidations": result.liquidations,
        "liquidation_unchecked_bars": result.unchecked_bars,
        "direction_periods": result.direction_periods,
        "resets": result.resets,
        "contributions": {
            "by_symbol": dict(sorted(result.ledger.pnl.items())),
            "funding_total": sum(result.ledger.funding.values(), D(0)),
            "fees_total": sum(result.ledger.fees.values(), D(0)),
            "traded_notional": result.ledger.traded_notional,
        },
        "btc_regime": _regime(btc, daily),
        "coin_weeks": result.coin_weeks,
        "daily_equity": [[iso(t), e] for t, e in daily],
    }
    if benchmark is not None:
        quantile = p.family_alpha / D(trials)
        resamples = v2.resample_count(quantile)
        excess = v2.excess_returns(returns, benchmark)
        summary["edge"] = {
            "mean_daily_excess_over_benchmark": sum(excess, D(0)) / D(len(excess)),
            "lower_bound": v2.bootstrap_lower_bound(
                excess,
                mean_block=p.mean_block_days,
                resamples=resamples,
                seed=p.bootstrap_seed,
                quantile=quantile,
            ),
            "quantile": quantile,
            "resamples": resamples,
        }
        summary["deflated_sharpe_information_only"] = v2.deflated_sharpe(
            returns, trials
        )
    return summary


def _h(name: str, kind: str, value: Any, comparator: str, threshold: Any) -> dict:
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


def development_hurdles(
    dev: Mapping[str, Any], stressed: Mapping[str, Any], p: Any
) -> list[dict]:
    positive = sum(1 for value in dev["yearly_net_return"].values() if D(value) > 0)
    return [
        _h("D_DAYS", "SAMPLE", int(dev["days"]), ">=", p.min_development_days),
        _h(
            "D_DIRECTION_PERIODS",
            "SAMPLE",
            int(dev["direction_periods"]),
            ">=",
            p.min_direction_periods,
        ),
        _h("D_EDGE_LOWER_BOUND", "EDGE", D(dev["edge"]["lower_bound"]), ">", D(0)),
        _h(
            "D_MEAN_DAILY_NET_RETURN",
            "RETURN",
            D(dev["mean_daily_net_return"]),
            ">",
            D(0),
        ),
        _h(
            "D_MEAN_AT_1_5X_COSTS",
            "RETURN",
            D(stressed["mean_daily_net_return"]),
            ">",
            D(0),
        ),
        _h(
            "D_ANNUALISED_SHARPE",
            "OTHER",
            D(dev["annualised_sharpe"]),
            ">=",
            p.development_min_sharpe,
        ),
        _h(
            "D_MAX_DRAWDOWN",
            "RISK",
            D(dev["max_drawdown"]),
            "<=",
            p.development_max_drawdown,
        ),
        _h("D_POSITIVE_YEARS", "OTHER", positive, ">=", p.development_positive_years),
        _h("D_LIQUIDATIONS", "RISK", int(dev["liquidations"]), "<=", 0),
    ]


def holdout_hurdles(hold: Mapping[str, Any], p: Any) -> list[dict]:
    return [
        _h("H_DAYS", "SAMPLE", int(hold["days"]), ">=", p.min_holdout_days),
        _h("H_NET_RETURN", "RETURN", D(hold["net_return"]), ">", D(0)),
        _h(
            "H_ANNUALISED_SHARPE",
            "OTHER",
            D(hold["annualised_sharpe"]),
            ">=",
            p.holdout_min_sharpe,
        ),
        _h(
            "H_MAX_DRAWDOWN",
            "RISK",
            D(hold["max_drawdown"]),
            "<=",
            p.holdout_max_drawdown,
        ),
    ]


def development_status(
    d_hurdles: Sequence[Mapping[str, Any]],
    dev: Mapping[str, Any],
    stressed: Mapping[str, Any],
    *,
    runs: Sequence[Mapping[str, Any]],
    design_mds80: Decimal,
    p: Any,
) -> Any:
    """Steps 1-5 on development alone (for the conditional holdout rule)."""
    from trading_platform_api.research import statistics_v2 as v2

    if any(int(run["liquidation_unchecked_bars"]) > 0 for run in runs):
        return v2.Verdict(UNAVAILABLE, MARK_GAP_WHILE_HELD)
    return v2.v2_verdict(
        [v2.Hurdle(h["hurdle"], h["kind"], h["met"]) for h in d_hurdles],
        mean_net=D(dev["mean_daily_net_return"]),
        mean_net_stressed=D(stressed["mean_daily_net_return"]),
        design_mds80=design_mds80,
        target_sharpe=p.target_sharpe,
        step5=True,
    )


def qualifies(status: Any) -> bool:
    """Conditional holdout: all D hurdles met, or step-5 UNDERPOWERED."""
    from trading_platform_api.research import statistics_v2 as v2

    return status.status == v2.PASS_TO_FORWARD or (
        status.status == v2.UNDERPOWERED
        and status.reason == v2.EDGE_GATE_NOT_MET_DESIGN_UNDERPOWERED
    )


def final_verdict(
    d_hurdles: Sequence[Mapping[str, Any]],
    h_hurdles: Sequence[Mapping[str, Any]],
    dev_status: Any,
    *,
    runs: Sequence[Mapping[str, Any]],
    filter_result: Mapping[str, Any] | None = None,
) -> Any:
    """The pre-registered order, with H (and, for a filter, its tests)."""
    from trading_platform_api.research import statistics_v2 as v2

    if any(int(run["liquidation_unchecked_bars"]) > 0 for run in runs):
        return v2.Verdict(UNAVAILABLE, MARK_GAP_WHILE_HELD)
    if any(not h["met"] for h in [*d_hurdles, *h_hurdles] if h["kind"] == "SAMPLE"):
        return v2.Verdict(v2.UNDERPOWERED, v2.SAMPLE_MINIMUM_NOT_MET)
    if all(h["met"] for h in [*d_hurdles, *h_hurdles]):
        if filter_result is None or filter_result["status"] == "PASS":
            return v2.Verdict(v2.PASS_TO_FORWARD, "ALL_HURDLES_MET")
        if filter_result["status"] == "INCONCLUSIVE":
            return v2.Verdict(v2.UNDERPOWERED, "TIER_TEST_INCONCLUSIVE")
        return v2.Verdict(v2.FAIL, "FILTER_NOT_PASSED")
    if dev_status.status == v2.FAIL:
        return dev_status
    # Step 4 / 5 over D and H together (Codex #697): step 5 holds only when the
    # edge test is the only miss, so any missed H hurdle is a FAIL.
    missed_h = [h for h in h_hurdles if not h["met"]]
    if missed_h:
        if any(h["kind"] == "RISK" for h in missed_h):
            return v2.Verdict(v2.FAIL, "RISK_HURDLE_NOT_MET")
        return v2.Verdict(v2.FAIL, "H_HURDLE_NOT_MET")
    return dev_status


@dataclass(frozen=True)
class Binding:
    provenance: dict[str, Any]
    margin_sha256: str
    trials: int


def bind(
    daily: Path,
    hourly: Path,
    repo: Path,
    margin_path: Path,
    *,
    git: Git | None = None,
    ledger_path: Path | None = None,
    fxs_report: Path | None = None,
    p: Any = None,
) -> Binding:
    """V2 provenance and the ledger gate, before any computation (fails closed)."""
    from trading_platform_api.research import trial_ledger
    from trading_platform_api.research.carry_inputs import load_margin_schedule
    from trading_platform_api.research.provenance import provenance

    vt = _vt()
    p = p or vt.PROTOCOL
    path = ledger_path or trial_ledger.LEDGER_PATH
    ledger = trial_ledger.require(path, p.ledger_minimum_n)
    rows, _ = trial_ledger.load(path)
    for study, needed in p.required_ledger_studies:
        versions = {
            row.version_key
            for row in rows
            if row.counts_toward_n and row.protocol_id == study
        }
        if len(versions) < needed:
            raise trial_ledger.LedgerError(
                f"{study} is not recorded in the trial ledger ({len(versions)} of its"
                f" {needed} strategy versions); F-VT is not run until it is."
            )
    own = {(c.strategy_id, str(c.version)) for c in vt.CANDIDATES}
    counted = {row.version_key for row in rows if row.counts_toward_n}
    inputs: dict[str, Path] = {
        name: item
        for symbol in p.symbols
        for name, item in input_paths(daily, hourly, symbol).items()
    }
    inputs["margin_tiers"] = margin_path
    if fxs_report is not None:
        inputs["fxs_report"] = fxs_report
    block = provenance(
        git=git or run_git(_repo(repo)),
        protocol_sha256=p.content_sha256,
        strategy_sha256=vt.strategy_digests(),
        inputs=inputs,
        ledger_sha256=ledger["ledger_sha256"],
        ledger_n=ledger["ledger_n"],
    )
    margins = load_margin_schedule(margin_path, symbols=MARGIN_FILE_SYMBOLS)
    return Binding(block, margins.content_sha256, len(counted | own))


def _write(path: Path, value: Any, *, exclusive: bool = False) -> None:
    from trading_platform_api.research.report import _jsonable

    with path.open("x" if exclusive else "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(_jsonable(value), sort_keys=True, indent=2) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _header(binding: Binding, margins: Any, p: Any = None) -> dict[str, Any]:
    from trading_platform_api.research import statistics_v2 as v2

    vt = _vt()
    p = p or vt.PROTOCOL
    days = (ms(p.development_end_exclusive) - ms(p.development_start)) // DAY_MS
    z_gate = v2.bonferroni_z_gate(binding.trials, p.family_alpha)
    return {
        "label": RESEARCH_LABEL,
        "report_type": "FUTURES_VT_TREND",
        "protocol": p.describe(),
        "protocol_sha256": p.content_sha256,
        "strategy_sha256": vt.strategy_digests(),
        "provenance": binding.provenance,
        "margin_sha256": binding.margin_sha256,
        "margin_source": margins.source,
        "margin_retrieved_at": margins.retrieved_at,
        "deflated_sharpe_trials": binding.trials,
        "design": {
            "T": days,
            "N": binding.trials,
            "edge_quantile": p.family_alpha / D(binding.trials),
            "z_gate": z_gate,
            "mds80": v2.mds80(z_gate, days),
            "target_sharpe": p.target_sharpe,
        },
        "build_details": list(vt.BUILD_DETAILS),
        "limitations": list(LIMITATIONS),
    }


def _tagged(weeks: Sequence[Mapping[str, Any]], cut: Any) -> list[dict[str, Any]]:
    vt = _vt()
    return [dict(w) | {"tier": vt.tier(w["score"], cut)} for w in weeks]


def _run_development(
    daily: Path,
    hourly: Path,
    checks: Mapping[str, FileCheck],
    margins: Any,
    binding: Binding,
    p: Any = None,
) -> dict[str, Any]:
    from trading_platform_api.research import selectivity
    from trading_platform_api.research.report import _jsonable

    vt = _vt()
    p = p or vt.PROTOCOL
    start, end = ms(p.development_start), ms(p.development_end_exclusive)
    trials = binding.trials
    design_mds80 = D(str(_jsonable(_header(binding, margins, p))["design"]["mds80"]))

    def run(rule: Any, multiplier: Decimal = D(1), cut: Any = None) -> Any:
        return vt.run_set(
            _feeds(daily, hourly, checks, start, end, p),
            margins,
            start,
            end,
            rule=rule,
            multiplier=multiplier,
            cut=cut,
            p=p,
        )

    btc = _feeds(daily, hourly, checks, start, end, p)["BTCUSDT"].daily_closes
    sigs = {
        s: vt.signals(f.daily_closes, p)
        for s, f in _feeds(daily, hourly, checks, start, end, p).items()
    }
    bench = run(None)
    bench_returns = _returns(bench)
    out: dict[str, Any] = {
        "start": iso(start),
        "end_exclusive": iso(end),
        "benchmark_vol_matched": summarise(
            bench, btc, benchmark=None, trials=trials, p=p
        ),
        "cash": {"net_return": D(0), "note": "cash at 0% (conservative)"},
        "tiers": {},
        "candidates": {},
        "status": {},
    }
    returns: dict[str, list[Decimal]] = {}
    for rule in vt.CANDIDATES:
        cut = None
        if rule.filtered:
            base = vt.rule(rule.base_id)
            if not qualifies_positive(out["status"][base.candidate_id]):
                out["candidates"][rule.candidate_id] = {
                    "tested": False,
                    "reason": "NOT_TESTED_BASE_NOT_POSITIVE",
                }
                out["status"][rule.candidate_id] = {
                    "status": "FAIL",
                    "reason": "NOT_TESTED_BASE_NOT_POSITIVE",
                }
                continue
            cut = out["tiers"][base.candidate_id]["cut"]
        else:
            scores = vt.monday_scores(sigs, rule, start, end, p)
            out["tiers"][rule.candidate_id] = {
                "cut": vt.tier_cutpoints(scores),
                "scores": len(scores),
            }
        result, stressed = run(rule, D(1), cut), run(rule, p.cost_stress, cut)
        returns[rule.candidate_id] = _returns(result)
        dev = summarise(result, btc, benchmark=bench_returns, trials=trials, p=p)
        hard = summarise(stressed, btc, benchmark=None, trials=trials, p=p)
        d_h = development_hurdles(dev, hard, p)
        status = development_status(
            d_h, dev, hard, runs=(dev, hard), design_mds80=design_mds80, p=p
        )
        item: dict[str, Any] = {
            "tested": True,
            "costs_1x": dev,
            "costs_1.5x": hard,
            "development_hurdles": d_h,
        }
        if rule.filtered:
            base = vt.rule(rule.base_id)
            base_weeks = _tagged(
                out["candidates"][base.candidate_id]["costs_1x"]["coin_weeks"], cut
            )
            kept = [w["tier"] != "weak" for w in base_weeks]
            item["selectivity"] = {
                "paired_edge_test": selectivity.paired_edge_test(
                    returns[rule.candidate_id],
                    returns[base.candidate_id],
                    mean_block=p.mean_block_days,
                    quantile=p.family_alpha / D(trials),
                    seed=p.bootstrap_seed,
                ),
                "random_filter_control": selectivity.random_filter_control(
                    [D(w["pnl"]) for w in base_weeks],
                    kept,
                    draws=p.random_filters,
                    seed=p.bootstrap_seed,
                    beat_share=p.random_filter_beat_share,
                ),
                "kept_and_avoided": selectivity.kept_and_avoided(base_weeks, kept),
                "side_by_side": {
                    "base": selectivity.trade_figures(base_weeks)
                    | _risk(out["candidates"][base.candidate_id]),
                    "filtered": selectivity.trade_figures(dev["coin_weeks"])
                    | _risk(item),
                },
                "improves": D(dev["net_return"])
                > D(out["candidates"][base.candidate_id]["costs_1x"]["net_return"])
                and D(dev["annualised_sharpe"])
                > D(
                    out["candidates"][base.candidate_id]["costs_1x"][
                        "annualised_sharpe"
                    ]
                ),
            }
        out["candidates"][rule.candidate_id] = item
        out["status"][rule.candidate_id] = {
            "status": status.status,
            "reason": status.reason,
        }
    if len(returns) > 1:
        out["correlation_between_candidates"] = {
            f"{a}|{b}": _correlation(returns[a], returns[b])
            for a in sorted(returns)
            for b in sorted(returns)
            if a < b
        }
    return out


def _risk(item: Mapping[str, Any]) -> dict[str, Any]:
    run = item["costs_1x"]
    return {
        "max_drawdown": run["max_drawdown"],
        "annualised_sharpe": run["annualised_sharpe"],
        "btc_regime": run["btc_regime"],
        "net_return_at_1_5x_costs": item["costs_1.5x"]["net_return"],
    }


def qualifies_positive(status: Mapping[str, Any]) -> bool:
    """A filter is tested only when its base is positive after costs (PASS
    on D or UNDERPOWERED), as the design's failed-base rule."""
    return status["status"] in ("PASS_TO_FORWARD", "UNDERPOWERED")


def _correlation(a: Sequence[Decimal], b: Sequence[Decimal]) -> Decimal | None:
    if len(a) != len(b) or len(a) < 3:
        return None
    mean_a, mean_b = sum(a, D(0)) / len(a), sum(b, D(0)) / len(b)
    cov = sum(((x - mean_a) * (y - mean_b) for x, y in zip(a, b)), D(0))
    var_a = sum(((x - mean_a) ** 2 for x in a), D(0))
    var_b = sum(((y - mean_b) ** 2 for y in b), D(0))
    if var_a == 0 or var_b == 0:
        return None
    return cov / (var_a * var_b).sqrt()


def _fxs_correlation(
    fxs_report: Path | None, development: Mapping[str, Any], p: Any = None
) -> dict[str, Any]:
    """Information only: each F-VT candidate's daily net return against each
    F-XS candidate's over 2021-01-01 -> 2024-12-31 (F-XS development days)."""
    vt = _vt()
    p = p or vt.PROTOCOL
    if fxs_report is None:
        return {
            "status": "UNAVAILABLE",
            "reason": "no F-XS report given (--fxs-report)",
        }
    try:
        report = json.loads(fxs_report.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"status": "UNAVAILABLE", "reason": f"F-XS report unreadable: {exc}"}
    start, end = p.correlation_start, p.correlation_end_exclusive

    def series(daily: Sequence[Sequence[Any]]) -> dict[str, Decimal]:
        points = [(str(t), D(str(e))) for t, e in daily]
        return {
            t1: e1 / e0 - 1
            for (t0, e0), (t1, e1) in zip(points, points[1:])
            if start < t1[:10] <= end
        }

    try:
        fxs = {
            cid: series(item["costs_1x"]["daily_equity"])
            for cid, item in report["development"]["candidates"].items()
        }
    except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
        return {
            "status": "UNAVAILABLE",
            "reason": "the F-XS report lacks its development daily equity",
        }
    table: dict[str, Any] = {}
    for cid, item in development["candidates"].items():
        if not item.get("tested"):
            continue
        mine = series(item["costs_1x"]["daily_equity"])
        for other, theirs in fxs.items():
            days = sorted(mine.keys() & theirs.keys())
            table[f"{cid}|{other}"] = {
                "days": len(days),
                "correlation": _correlation(
                    [mine[d] for d in days], [theirs[d] for d in days]
                ),
            }
    return {"status": "AVAILABLE", "range": [start, end], "pairs": table}


def run_vt_study(
    daily: Path,
    hourly: Path,
    out: Path,
    margin_path: Path,
    *,
    repo: Path,
    stage: str,
    git: Git | None = None,
    ledger_path: Path | None = None,
    fxs_report: Path | None = None,
    p: Any = None,
) -> dict[str, Any]:
    from decimal import localcontext

    from trading_platform_api.research.carry import _check_margin_coverage
    from trading_platform_api.research.carry_inputs import load_margin_schedule

    if stage not in STAGES:
        raise StudyError(f"Unknown F-VT stage {stage!r}.")
    if stage == "validate":
        return run_validate(daily, hourly, out, repo=repo, git=git)
    vt = _vt()
    p = p or vt.PROTOCOL
    with localcontext() as context:
        context.prec = 40
        margins = load_margin_schedule(margin_path, symbols=MARGIN_FILE_SYMBOLS)
        start, end = (
            (ms(p.development_start), ms(p.development_end_exclusive))
            if stage == "development"
            else (ms(p.holdout_start), ms(p.holdout_end_exclusive))
        )
        checks, problems = _set_checks(daily, hourly, start, end, p)
        for symbol in p.symbols:
            try:
                _check_margin_coverage(
                    margins,
                    symbol,
                    datetime.fromtimestamp(start / 1000, UTC),
                    datetime.fromtimestamp(end / 1000, UTC),
                    p.capital_usdt,
                )
            except StudyError as exc:
                problems.append(str(exc))
        if problems:
            raise StudyError(
                "Input preflight failed (nothing evaluated): " + "; ".join(problems)
            )
        binding = bind(
            daily,
            hourly,
            repo,
            margin_path,
            git=git,
            ledger_path=ledger_path,
            fxs_report=fxs_report,
            p=p,
        )
        path = out / f"{REPORT_NAME}.json"
        if stage == "development":
            return _development(daily, hourly, path, checks, margins, binding, p)
        return _holdout(
            daily, hourly, out, path, checks, margins, binding, fxs_report, p
        )


def _development(
    daily: Path,
    hourly: Path,
    path: Path,
    checks: Mapping[str, FileCheck],
    margins: Any,
    binding: Binding,
    p: Any = None,
) -> dict[str, Any]:
    from trading_platform_api.research.carry import digest
    from trading_platform_api.research.report import _jsonable

    if path.exists():
        raise StudyError(f"{path} exists; development is written once.")
    p = p or _vt().PROTOCOL
    report = _header(binding, margins, p)
    development = _jsonable(
        _run_development(daily, hourly, checks, margins, binding, p)
    )
    report["development"] = development
    report["development_sha256"] = digest(development)
    vt = _vt()
    allowed = any(
        qualifies(_status(development["status"][rule.candidate_id]))
        for rule in vt.BASES
    )
    if allowed:
        report["holdout"] = {
            "status": "NOT_RUN",
            "reason": "A base candidate qualifies: run --stage validate, post check "
            "(a) on #516, then --stage holdout once.",
        }
        report["verdicts"] = {}
    else:
        # Conditional holdout: no base qualifies, so H stays unseen and the
        # development statuses are final.
        report["holdout"] = {
            "status": "NOT_ALLOWED",
            "reason": "No base candidate met every D hurdle or was step-5 "
            "UNDERPOWERED; the holdout stays unseen (pre-registration).",
        }
        report["verdicts"] = _jsonable(
            {
                rule.candidate_id: {
                    "strategy_id": rule.strategy_id,
                    "strategy_version": rule.version,
                    "status": development["status"][rule.candidate_id]["status"],
                    "reason": development["status"][rule.candidate_id]["reason"],
                    "actionable": False,
                    "hurdles": development["candidates"][rule.candidate_id].get(
                        "development_hurdles", []
                    ),
                }
                for rule in vt.CANDIDATES
            }
        )
        report["report_sha256"] = digest(report)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write(path, report, exclusive=True)
    path.with_suffix(".md").write_text(
        to_markdown(report), encoding="utf-8", newline="\n"
    )
    return report


def _status(item: Mapping[str, Any]) -> Any:
    from trading_platform_api.research import statistics_v2 as v2

    return v2.Verdict(str(item["status"]), str(item["reason"]))


def _holdout(
    daily: Path,
    hourly: Path,
    out: Path,
    path: Path,
    checks: Mapping[str, FileCheck],
    margins: Any,
    binding: Binding,
    fxs_report: Path | None,
    p: Any = None,
) -> dict[str, Any]:
    from trading_platform_api.research import selectivity
    from trading_platform_api.research.carry import digest
    from trading_platform_api.research.report import _jsonable

    vt = _vt()
    p = p or vt.PROTOCOL
    validated = require_validated(out, daily, hourly)
    try:
        report = json.loads(path.read_text("utf-8"))
    except FileNotFoundError as exc:
        raise StudyError("Run --stage development first.") from exc
    expected = _jsonable(_header(binding, margins, p))
    frozen = {key: report.get(key) for key in expected}
    development = report.get("development")
    if (
        frozen != expected
        or not isinstance(development, dict)
        or report.get("development_sha256") != digest(development)
    ):
        raise StudyError(
            "Holdout refused: the commit, ledger, protocol, margin file, inputs or"
            " development result differ from the frozen development run."
            " Nothing was claimed."
        )
    if report.get("holdout", {}).get("status") != "NOT_RUN":
        raise StudyError(
            "Holdout refused: no base candidate qualifies (conditional holdout), or "
            "it already ran. Nothing was claimed."
        )
    # Information only, from development data: computed before the one-time
    # claim so an unusable optional F-XS report can never strand it (Codex #697).
    correlation = _fxs_correlation(fxs_report, development, p)
    claim = hourly / CLAIM_NAME
    try:
        _write(
            claim,
            {
                "provenance": binding.provenance,
                "development_sha256": report["development_sha256"],
                "validate_record": validated["inputs"],
            },
            exclusive=True,
        )
    except FileExistsError as exc:
        raise StudyError("F-VT holdout already claimed; no repeat evaluation.") from exc
    start, end = ms(p.holdout_start), ms(p.holdout_end_exclusive)
    trials = binding.trials

    def run(rule: Any, multiplier: Decimal = D(1), cut: Any = None) -> Any:
        return vt.run_set(
            _feeds(daily, hourly, checks, start, end, p),
            margins,
            start,
            end,
            rule=rule,
            multiplier=multiplier,
            cut=cut,
            p=p,
        )

    btc = _feeds(daily, hourly, checks, start, end, p)["BTCUSDT"].daily_closes
    bench = run(None)
    bench_returns = _returns(bench)
    bench_summary = summarise(bench, btc, benchmark=None, trials=trials, p=p)
    holdout: dict[str, Any] = {
        "start": iso(start),
        "end_exclusive": iso(end),
        "benchmark_vol_matched": bench_summary,
        "cash": {"net_return": D(0), "note": "cash at 0% (conservative)"},
        "candidates": {},
        "check_b_information_only": {},
        "selectivity": {},
    }
    verdicts: dict[str, Any] = {}
    for rule in vt.CANDIDATES:
        dev_item = development["candidates"][rule.candidate_id]
        dev_status = _status(development["status"][rule.candidate_id])
        if not dev_item.get("tested"):
            verdicts[rule.candidate_id] = {
                "strategy_id": rule.strategy_id,
                "strategy_version": rule.version,
                "status": dev_status.status,
                "reason": dev_status.reason,
                "actionable": False,
                "hurdles": [],
            }
            continue
        cut = None
        if rule.filtered:
            cut = tuple(D(x) for x in development["tiers"][rule.base_id]["cut"])
        result, stressed = run(rule, D(1), cut), run(rule, p.cost_stress, cut)
        hold = summarise(result, btc, benchmark=bench_returns, trials=trials, p=p)
        hard = summarise(stressed, btc, benchmark=None, trials=trials, p=p)
        holdout["candidates"][rule.candidate_id] = {
            "costs_1x": hold,
            "costs_1.5x": hard,
        }
        holdout["check_b_information_only"][rule.candidate_id] = {
            "candidate": {
                k: hold[k] for k in ("net_return", "annualised_sharpe", "max_drawdown")
            },
            "benchmark": {
                k: bench_summary[k]
                for k in ("net_return", "annualised_sharpe", "max_drawdown")
            },
            "mean_daily_difference": hold["edge"]["mean_daily_excess_over_benchmark"],
            "lower_bound": hold["edge"]["lower_bound"],
        }
        filter_result = None
        if rule.filtered:
            base_hold = holdout["candidates"][rule.base_id]["costs_1x"]
            tier = selectivity.tier_test(
                _tagged(base_hold["coin_weeks"], cut),
                minimum=p.tier_min_trades,
                quantile=p.family_alpha / D(trials),
                seed=p.bootstrap_seed,
            )
            tests = dev_item["selectivity"]
            passed = (
                tier["status"] == "PASS"
                and tests["paired_edge_test"]["status"] == "PASS"
                and tests["random_filter_control"]["status"] == "PASS"
                and tests["improves"]
            )
            filter_result = {
                "status": "INCONCLUSIVE"
                if tier["status"] == "INCONCLUSIVE"
                else "PASS"
                if passed
                else "FAIL",
                "tier_test": tier,
            }
            holdout["selectivity"][rule.candidate_id] = filter_result
        d_h = [
            dict(h) | {"value": h["value"], "threshold": h["threshold"]}
            for h in dev_item["development_hurdles"]
        ]
        h_h = holdout_hurdles(hold, p)
        dev_runs = (dev_item["costs_1x"], dev_item["costs_1.5x"])
        result_verdict = final_verdict(
            d_h,
            h_h,
            dev_status,
            runs=(*dev_runs, hold, hard),
            filter_result=filter_result,
        )
        verdicts[rule.candidate_id] = {
            "strategy_id": rule.strategy_id,
            "strategy_version": rule.version,
            "status": result_verdict.status,
            "reason": result_verdict.reason,
            "actionable": False,
            "hurdles": d_h + h_h,
        }
    holdout["fxs_correlation_information_only"] = correlation
    report["holdout"] = _jsonable(holdout)
    report["verdicts"] = _jsonable(verdicts)
    report.pop("report_sha256", None)
    report["report_sha256"] = digest(report)
    _write(path, report)
    path.with_suffix(".md").write_text(
        to_markdown(report), encoding="utf-8", newline="\n"
    )
    return report


def to_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        f"# {REPORT_NAME} (F-VT)",
        "",
        f"**{report['label']}**",
        "",
        f"- Code commit: `{report['provenance']['code_commit']}` (clean tree)",
        f"- Protocol sha256: `{report['protocol_sha256']}`",
        f"- Trial ledger: N = {report['provenance']['ledger_n']}; trials used "
        f"{report['deflated_sharpe_trials']}",
        f"- Design: T = {report['design']['T']}, z_gate = {report['design']['z_gate']},"
        f" MDS80 = {report['design']['mds80']} (target Sharpe "
        f"{report['design']['target_sharpe']})",
        "",
        "| Set | Candidate | Net return | Sharpe (ann.) | Max DD | Edge LB | Liquidations |",
        "|---|---|---|---|---|---|---|",
    ]
    for name in ("development", "holdout"):
        block = report.get(name) or {}
        for cid, item in (block.get("candidates") or {}).items():
            if not item.get("costs_1x"):
                lines.append(f"| {name} | {cid} | not tested | | | | |")
                continue
            s = item["costs_1x"]
            lines.append(
                f"| {name} | {cid} | {s['net_return']} | {s['annualised_sharpe']} |"
                f" {s['max_drawdown']} | {(s.get('edge') or {}).get('lower_bound', '-')} |"
                f" {s['liquidations']} |"
            )
    lines += [
        "",
        f"Holdout: {report['holdout'].get('status', 'RUN')}",
        "",
        "## Verdicts",
        "",
    ]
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
