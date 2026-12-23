"""futures-orderflow-full-v1, steps 2 and 3: the freeze and the development run.

Built from ``claude-note:full-orderflow-steps-2-3-build`` (#516,
issuecomment-7993308847) under ``owner-answer:full-orderflow-freeze``
(issuecomment-7993308391). The governing text is the pre-registration with
Clarifications 1 to 4 and the fixed freeze note (issuecomment-7992636817);
where the list and they differ, they win. Source A only, the seven coins.

Stages:

* ``freeze`` (step 2): writes the freeze record and prints its sha256. It
  refuses a modified source tree or a different text hash. No outcome.
* ``development`` and ``report`` (step 3) refuse without the freeze record and
  its sha256, when the code or the text changed since the freeze, and for any
  day outside the coin's development window.

  - ``development`` (a worker, by coin pair): first the coin's prices, one
    development day at a time (download, checksum, reduce, manifest line,
    delete): 1m klines, the 1h mark, open interest. Then the coin's signals,
    trades and regression sums for the 12 cells, and its own tables.
  - ``report``: only when all seven coins are in: the book, the gate per
    trading cell, the predictive part and the report.

No sealed-window day is read here, and nothing is a verdict: a trading cell
leaves this step with its development gate passed or missed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from pathlib import Path
from typing import Any

from trading_platform_api.research import orderflow0 as step0
from trading_platform_api.research import orderflow0_jobs as jobs
from trading_platform_api.research import orderflow0_rules as rules
from trading_platform_api.research import orderflow1 as s1
from trading_platform_api.research.orderflow0_rules import Step0Error
from trading_platform_api.research.orderflow0_sources import (
    ARCHIVE,
    MISSING_CHECKSUM,
    MISSING_FILE,
    Downloaded,
    Http,
    append_manifest,
    data_dir,
    file_sha256,
    write_json,
    zip_rows,
)
from trading_platform_api.research.provenance import (
    ProvenanceError,
    code_commit,
    run_git,
)

BUILD_LIST = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7993308847"
)
FREEZE_NOTE = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7992636817"
)
OWNER_ANSWER = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7993308391"
)
MONTHLY = "https://data.binance.vision/data/futures/um/monthly"
PRICES = "S3"  # results/S3/<coin>/<day>.json: one development day's prices
COIN_FOLDER = "S3-coins"  # results/S3-coins/<coin>.json: one coin's step 3

# Every number is the approved text's or the freeze note's (the section is in
# the comment). They are pinned: ``check`` refuses to run when one differs.
STEP23_CONSTANTS: dict[str, str] = {
    "text_sha256": (
        "c05bf2422acd9b0178f57c45056750f9e26da7f300d6a6370cd0b21dba923f46"  # pragma: allowlist secret
    ),
    "step1_report_sha256": (
        "7a9a91b580e0af2c93e8b932ef03a644b7421b92b57fbd706fb1d208320426cf"  # pragma: allowlist secret
    ),
    "trading_cells": (
        "A1 15m,A1 1h,A1 4h,A1 1d,A2 15m,A2 1h,A2 4h,A2 1d,A3 15m,A3 1h,A3 4h"
    ),
    "information_cell": "A3 1d",  # predictive only; its trading figures: information
    "k": "11",
    "seed": "20261218",
    "resamples": "122000",
    "predictive_quantile": "0.05",  # 7: one-sided 5% lower bound
    "mean_block_days": "3",  # 7
    "mean_block_days_1d": "10",  # 7
    "target_r": "2",  # 8
    "bars_held": "8",  # 8: out at the open of the 9th bar, the entry bar being the 1st
    "capital": "1000",  # 8
    "equity_share": "0.1",  # 8: one tenth of equity per coin
    "taker_fee": "0.0005",  # 8: 5 bps a side
    "slippage_btc_eth": "0.0003",  # 8
    "slippage_others": "0.0005",  # 8
    "cost_stress": "1.5",  # 8
    "maintenance_rate": "0.025",  # liquidation on the 1h mark: see READINGS
    "gate_trades_min": "100",  # 12
    "valid_bars_min": "0.6",  # 14
}
STEP23_SHA256 = "23428f942bf19d4c512e2758fac0c58108ea3b0809dd7f99d093c1b4b9d45f71"  # pragma: allowlist secret
S23 = STEP23_CONSTANTS
STEP1_REPORT_SHA256 = S23["step1_report_sha256"]
TRADING_CELLS: tuple[str, ...] = tuple(S23["trading_cells"].split(","))
INFORMATION_CELL = S23["information_cell"]
MAINTENANCE_STATUS = (
    "assumption (text gives no rate; cautious vs Binance's lower small-position rate)"
)
INFORMATION_HEADING = (
    "information only — no verdict, not counted in k, cannot be promoted"
)
K = int(S23["k"])
SEED = int(S23["seed"])
RESAMPLES = int(S23["resamples"])
COST_RUNS: dict[str, Decimal] = {"x1": Decimal(1), "x1_5": Decimal(S23["cost_stress"])}
# Section 14's coin pairs, without the coins step 0 dropped.
WORKERS: tuple[tuple[str, ...], ...] = (
    ("BTCUSDT", "ETHUSDT"),
    ("SOLUSDT", "BNBUSDT"),
    ("XRPUSDT", "DOGEUSDT"),
    ("XAUUSDT",),
)
SIDES = ("long", "short")
MINUTE_MS = 60_000
HOUR_MS = 3_600_000
DAY_MINUTES = 1440
FIX = 10**9  # z-scores and returns enter the regression sums at 1e-9
WIDTH = 10  # n, x1, x2, x1x1, x1x2, x2x2, x1y, x2y, y, yy
PRECISION = 34

GATE_PASSED = "DEVELOPMENT_GATE_PASSED"
GATE_MISSED = "FAIL_ON_DEVELOPMENT"
UNAVAILABLE = "UNAVAILABLE"

# Owner's addition 2: the text of the freeze note's section 3, point 9.
COVERAGE = (
    "**Tested in this study (source A, Binance public archive):** resting-size"
    " imbalance within ±1% of price (A1); liquidity added or withdrawn within"
    " ±1%, net of aggressive trades (A2); band imbalance combined with"
    " aggressive trade flow (A3). Timeframes 15m, 1h, 4h, 1d. Seven coins: BTC,"
    " ETH, SOL, BNB, XRP, DOGE, XAU.",
    "**How trade flow enters:** aggressive trade flow (delta) is tested in"
    " combination with the book (A3) and as a correction inside A2. It is not a"
    " cell on its own in this study.",
    "**Not testable from history here:** the full level-by-level book, and so"
    " absorption at a price, icebergs and spoofing; source B was dropped because"
    " its history holds no book before April 2026. ADA, LINK and AVAX were"
    " dropped by step 0.",
    "**Where those are taken up:** the forward OF5 recorder study (draft about"
    " 2027-03-15) and the free Tardis L2 pilot (`owner-answer:l2-free-pilot`).",
)

READINGS = (
    "Signals and the skip decision are step 1's own code on the same reduced"
    " days; a coin whose signal and cost-rule counts differ from the frozen"
    " step 1 report is refused. Calibration figures are recomputed from the"
    " reduced calibration days and must equal the frozen table.",
    "Entry: the open of the first 1m kline of the bar after the signal. A"
    " signal passing the cost rule is not traded when the cell already holds a"
    " position in that coin, when that kline is missing, or when the next bar"
    " lies after the development window; each is counted. One bar giving a long"
    " and a short signal gives no trade.",
    "Stop: 2 x ATR14 (through the signal bar) from the entry; target 2R. On 1m"
    " klines from the entry minute on: a minute opening beyond the stop exits at"
    " that open; a minute touching the stop exits at the stop, also when it"
    " touches the target; a minute touching only the target exits at the"
    " target.",
    "Time exit: the open of the 9th bar counting the entry bar as the 1st, so a"
    " position is held 8 bars at most. My reading of 'the open of the 9th bar"
    " after entry', from section 3's 'one position per coin held 8 days' for a"
    " 1d cell.",
    "End of the window: a position still open when the coin's development window"
    " ends is closed at the window's last 1m close and labelled END_OF_WINDOW. No"
    " price after the window is read. The same rule applies, unchanged, at the"
    " end of the sealed window in step 4: closed at that window's last 1m close,"
    " nothing later read.",
    "Costs per USDT of notional, as the earlier futures studies: taker 5 bps a"
    " side and slippage 3 bps (BTC, ETH) or 5 bps (others) a side, both times"
    " 1.5 in the second run; funding as settled (rate x 1h mark open at each"
    " settlement after the entry and up to the exit), not multiplied.",
    "Liquidation: on each 1h mark bar held, at the bar's worst mark, 1x isolated."
    " The maintenance margin is 2.5% of the position's value for every coin: an"
    " assumption (the text gives no rate; cautious against Binance's lower"
    " small-position rate). A liquidated trade loses its margin and the entry"
    " fee.",
    "Book: each trading cell starts with 1,000 USDT. A trade's notional is one"
    " tenth of the cell's equity at its entry, equity being the capital plus the"
    " net of the trades already closed by then, over all seven coins. XAUUSDT's"
    " trades follow in 2026 on the same equity.",
    "Gate: at least 100 trades over the seven coins, and the pooled net per trade"
    " (net USDT divided by trades) above zero at 1x and at 1.5x costs. Beside it"
    " the report gives the plain mean net return per trade in percent (each"
    " trade's net return on its own notional, averaged): information only, not"
    " in the gate. A cell is"
    " UNAVAILABLE first when a 1h mark is missing while a position is held, or"
    " when fewer than 60% of development bars are valid for more than half the"
    " coins.",
    "Predictive part: y is the next bar's close-to-close return in bps; zR the"
    " current bar's close-to-close return, standardised with the coin's and"
    " timeframe's calibration mean and sample standard deviation of bar returns."
    " Those are computed at the freeze from the reduced calibration days and are"
    " in the freeze record (my reading: the frozen step 1 table holds the scores"
    " only). zScore uses the frozen calibration mean and standard deviation; for"
    " A3 it is the average of zA1 and zTFI. A coin intercept; every valid"
    " development bar whose previous and next bars are priced.",
    "Bootstrap of the predictive part: whole UTC days, stationary, mean block 3"
    " days (10 for 1d), seed 20261218, 122,000 resamples, the one-sided 5% lower"
    " bound of the score's coefficient. The days are the six crypto coins' 365"
    " followed by XAUUSDT's 122, each day holding the coins that have it.",
    "Open interest (information): the change of the archive's `metrics` open"
    " interest from the signal bar's open to its close, at every signal.",
    "A month is the UTC month of the entry.",
)


def constants_sha256() -> str:
    return rules.thresholds_sha256(STEP23_CONSTANTS)


def check() -> None:
    """Fail closed when the text or a pinned number is not the one this code
    was written for."""
    s1.check()  # includes the committed text's hash
    if (
        constants_sha256() != STEP23_SHA256
        or rules.PREREG_SHA256 != S23["text_sha256"]
        or sorted([*TRADING_CELLS, INFORMATION_CELL]) != sorted(s1.CELLS)
        or len(TRADING_CELLS) != K
        or sorted(c for pair in WORKERS for c in pair) != sorted(s1.COINS)
        or Decimal(S23["gate_trades_min"]) != 100
    ):
        raise Step0Error("STEP23_RULES_CHANGED: not the frozen numbers")


# ---- days: the development window only -----------------------------------------------


def development_days(coin: str) -> list[date]:
    return rules.days(*rules.windows("A", coin)["development"])


def refuse_outside_development(coin: str, day: date) -> None:
    """Before any request: steps 2 and 3 read development days only."""
    if coin not in s1.COINS:
        raise Step0Error(f"NOT_A_STUDY_COIN: {coin} is not usable for source A")
    first, last = rules.windows("A", coin)["development"]
    if not first <= day <= last:
        raise Step0Error(
            f"OUTSIDE_DEVELOPMENT: {coin} {day} is not a development day; steps 2"
            " and 3 read no other day"
        )


# ---- step 2: the freeze --------------------------------------------------------------


def load_step1(root: Path) -> dict[str, Any]:
    """The reviewed step 1 report, found by its sha256."""
    path = root / "report" / f"step1-{STEP1_REPORT_SHA256[:16]}.json"
    try:
        data = path.read_bytes()
    except OSError:
        raise Step0Error(
            f"STEP1_REPORT_MISSING: report/{path.name} is not in the data folder"
        ) from None
    if hashlib.sha256(data).hexdigest() != STEP1_REPORT_SHA256:
        raise Step0Error("STEP1_REPORT_CHANGED: not the reviewed step 1 report")
    try:
        report: dict[str, Any] = json.loads(data)
        cells = list(report["trading_cells"])
        coins, k = list(report["coins"]), int(report["k"])
    except (ValueError, KeyError, TypeError) as exc:
        raise Step0Error(f"the step 1 report cannot be read: {exc}") from None
    if cells != list(TRADING_CELLS) or k != K or coins != list(s1.COINS):
        raise Step0Error("STEP1_REPORT_DIFFERS: its trading cells, k or coins")
    return report


def calibration_table(report: Mapping[str, Any]) -> dict[str, Any]:
    """Every mean, standard deviation and percentile of the step 1 report."""
    return {
        coin: {
            frame: report["by_coin"][coin]["timeframes"][frame]["calibration"]
            for frame in s1.TIMEFRAMES
        }
        for coin in s1.COINS
    }


def table_sha256(table: Mapping[str, Any]) -> str:
    text = json.dumps(table, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass
class CoinBars:
    """One coin's bars on calibration and development, per timeframe, with
    step 1's ATR and calibration figures. Nothing after development."""

    coin: str
    days: list[date]
    bars: dict[str, list[s1.Bar]]
    atr: dict[str, list[Decimal | None]]
    figures: dict[str, dict[str, Any]]


def coin_bars(root: Path, coin: str, carried: Mapping[date, str]) -> CoinBars:
    results = s1.load_reduced(root, coin)
    days = s1.step1_days(coin)
    invalid = s1.day_reasons(coin, days, results, carried)
    found = CoinBars(coin, days, {}, {}, {})
    for frame, bins in s1.TIMEFRAMES.items():
        bars = s1.build_bars(days, results, invalid, bins)
        found.bars[frame] = bars
        found.atr[frame] = s1.wilder_atr(bars)
        found.figures[frame] = {
            name: s1.calibrate(
                [
                    value
                    for bar in bars
                    if bar.valid and s1.window_of(coin, bar.day) == "calibration"
                    for value in [s1.score(bar, name)]
                    if value is not None
                ]
            )
            for name in s1.SCORES
        }
    return found


def figures_text(figures: Mapping[str, Any]) -> dict[str, Any]:
    """Calibration figures as the step 1 report writes them."""
    return {
        name: None
        if found is None
        else {
            "n": found["n"],
            "mean": s1._text(found["mean"]),
            "sd": s1._text(found["sd"]),
            "percentiles": {
                str(p): s1._text(v) for p, v in found["percentiles"].items()
            },
        }
        for name, found in figures.items()
    }


def check_calibration(found: CoinBars, table: Mapping[str, Any]) -> None:
    for frame in s1.TIMEFRAMES:
        if figures_text(found.figures[frame]) != table[found.coin][frame]:
            raise Step0Error(
                f"CALIBRATION_DIFFERS: {found.coin} {frame} is not the frozen table;"
                " the reduced days are not those of the reviewed step 1 report"
            )


def bar_return(bars: Sequence[s1.Bar], at: int) -> Decimal | None:
    """Close-to-close return of bar ``at``; None without both prices."""
    if at < 1:
        return None
    now, before = bars[at].ohlc, bars[at - 1].ohlc
    if now is None or before is None:
        return None
    return Decimal(now[3]) / Decimal(before[3]) - 1


def return_scale(found: CoinBars, frame: str) -> dict[str, str] | None:
    """Calibration mean and sample standard deviation of the bar return: the
    scale of zR. Calibration bars only; no development price."""
    bars = found.bars[frame]
    with localcontext() as context:
        context.prec = PRECISION
        values = [
            value
            for at, bar in enumerate(bars)
            if at >= 1
            and s1.window_of(found.coin, bar.day) == "calibration"
            and s1.window_of(found.coin, bars[at - 1].day) == "calibration"
            for value in [bar_return(bars, at)]
            if value is not None
        ]
        if len(values) < 2:
            return None
        mean = sum(values, Decimal(0)) / len(values)
        spread = sum(((v - mean) ** 2 for v in values), Decimal(0)) / (len(values) - 1)
        deviation = spread.sqrt()
    if deviation == 0:
        return None
    return {"n": str(len(values)), "mean": str(mean), "sd": str(deviation)}


def build_freeze(root: Path, commit: str) -> dict[str, Any]:
    """The freeze record. It holds no outcome: calibration figures and the
    list of what will be run."""
    report = load_step1(root)
    carried = s1.load_step0(root)
    table = calibration_table(report)
    scales: dict[str, Any] = {}
    for coin in s1.COINS:
        found = coin_bars(root, coin, carried[coin])
        check_calibration(found, table)
        scales[coin] = {frame: return_scale(found, frame) for frame in s1.TIMEFRAMES}
    level = s1.level_for(K)
    return {
        "study": rules.STUDY_ID,
        "source": "A only",
        "approved_text_sha256": rules.PREREG_SHA256,
        "code_commit": commit,
        "step1_report_sha256": STEP1_REPORT_SHA256,
        "step0_report_sha256": s1.STEP0_REPORT_SHA256,
        "usable_coins": list(s1.COINS),
        "calibration_table_sha256": table_sha256(table),
        "return_scales": scales,
        "return_scales_sha256": table_sha256(scales),
        "trading_cells": list(TRADING_CELLS),
        "predictive_only": [INFORMATION_CELL],
        "a3_1d_information": "Its trading-test figures are also computed on"
        " development, same rules, at 1x and 1.5x costs, labelled"
        f' "{INFORMATION_HEADING}". It stays NOT_TRADABLE_BY_COST; k stays'
        f" {K}. It has no gate and is never run on the sealed window.",
        "coverage_section": list(COVERAGE),
        "k": K,
        "test_level": f"0.05 / {int(s1.S1['n_base']) + K}",
        "test_level_value": format(level, "f"),
        "bootstrap": {"seed": SEED, "resamples": RESAMPLES},
        "maintenance_margin": {
            "rate": S23["maintenance_rate"],
            "of": "the position's value at the 1h mark, every coin",
            "status": MAINTENANCE_STATUS,
        },
        "sealed_window": "not read; refused by the code",
        "constants": {"step1": s1.STEP1_CONSTANTS, "steps_2_3": STEP23_CONSTANTS},
        "constants_sha256": {"step1": s1.STEP1_SHA256, "steps_2_3": STEP23_SHA256},
        "readings": list(READINGS),
        "governed_by": {
            "freeze_note": FREEZE_NOTE,
            "owner_answer": OWNER_ANSWER,
            "build_list": BUILD_LIST,
        },
        "outcome_computed": False,
    }


def write_freeze(root: Path, commit: str) -> tuple[Path, str]:
    record = build_freeze(root, commit)
    folder = root / "report"
    digest = write_json(folder / "freeze.json", record)
    path = folder / f"freeze-{digest[:16]}.json"
    (folder / "freeze.json").replace(path)
    return path, digest


def load_freeze(root: Path, posted: str | None, commit: str) -> dict[str, Any]:
    """Step 3's first act: the freeze record named by its posted sha256, made
    by this very code and text. Anything else stops the run."""
    if not posted:
        raise Step0Error(
            "FREEZE_SHA256_NOT_GIVEN: step 3 needs --freeze-sha256, the value"
            " posted on #516"
        )
    path = root / "report" / f"freeze-{posted[:16]}.json"
    try:
        data = path.read_bytes()
    except OSError:
        raise Step0Error("FREEZE_RECORD_MISSING: run --stage freeze first") from None
    if len(posted) != 64 or hashlib.sha256(data).hexdigest() != posted:
        raise Step0Error("FREEZE_SHA256_DIFFERS: not the freeze record's sha256")
    record: dict[str, Any] = json.loads(data)
    if record.get("code_commit") != commit:
        raise Step0Error("CODE_CHANGED_SINCE_FREEZE: not the frozen commit")
    if record.get("approved_text_sha256") != rules.PREREG_SHA256:
        raise Step0Error("TEXT_CHANGED_SINCE_FREEZE: not the frozen text")
    if record.get("constants_sha256") != {
        "step1": s1.STEP1_SHA256,
        "steps_2_3": STEP23_SHA256,
    }:
        raise Step0Error("RULES_CHANGED_SINCE_FREEZE: not the frozen numbers")
    return record


# ---- step 3, prices: one development day ---------------------------------------------


def fetch_named(http: Http, tmp: Path, url: str, name: str) -> Downloaded:
    """One verified zip (``fetch_archive``'s rule: one re-download on a
    mismatch, then missing), for the files that helper has no address for."""
    target, started = tmp / name, time.monotonic()
    result = Downloaded(name, None, MISSING_FILE)
    for _attempt in range(2):
        check_sum = http.get(f"{url}.CHECKSUM", f"{name}.CHECKSUM")
        if check_sum is None or http.get(url, name, target) is None:
            result.status = MISSING_FILE
            break
        words = check_sum.decode("utf-8", "replace").split()
        result.bytes, result.sha256 = target.stat().st_size, file_sha256(target)
        if words and words[0].lower() == result.sha256:
            result.status, result.path = "OK", target
            break
        target.unlink()
        result.checksum_failures += 1
        result.status = MISSING_CHECKSUM
    result.seconds = time.monotonic() - started
    return result


@dataclass
class Rows:
    rows: int = 0
    backward: bool = False


@dataclass
class Marks(Rows):
    at: dict[int, list[int]] | None = None  # hour of the day: open, high, low, close


def read_marks(path: Path, day: date) -> Marks:
    found = Marks(at={})
    assert found.at is not None
    start = jobs.day_start_ms(day)
    for row in zip_rows(path, "open_time"):
        hour, odd = divmod(int(row[0]) - start, HOUR_MS)
        if odd or not 0 <= hour < 24:
            raise Step0Error(f"{path.name}: an hour outside the day")
        found.rows += 1
        found.at[hour] = [rules.scaled(row[i]) for i in (1, 2, 3, 4)]
    return found


@dataclass
class OpenInterest(Rows):
    at: dict[int, int] | None = None  # time in ms: open interest, coin units


def read_metrics(path: Path, day: date) -> OpenInterest:
    """The archive's 5-minute open interest. Only rows of the day itself and
    its closing midnight are kept."""
    found = OpenInterest(at={})
    assert found.at is not None
    start = jobs.day_start_ms(day)
    for row in zip_rows(path, "create_time"):
        stamp = datetime.strptime(row[0].strip()[:19], "%Y-%m-%d %H:%M:%S")
        moment = int(stamp.replace(tzinfo=UTC).timestamp()) * 1000
        found.rows += 1
        if start <= moment <= start + 24 * HOUR_MS:
            found.at[moment] = rules.scaled(row[2])
    return found


def mark_file(coin: str, day: date) -> tuple[str, str]:
    name = f"{coin}-1h-{day.isoformat()}.zip"
    return f"{ARCHIVE}/markPriceKlines/{coin}/1h/{name}", name


def price_day(context: jobs.Context, tmp: Path, coin: str, day: date) -> dict[str, Any]:
    """One development day's 1m klines, 1h mark and open interest."""
    refuse_outside_development(coin, day)  # before any request
    binance = jobs._Binance(context, tmp, coin, day)
    prices: s1.Prices | None = binance.read("klines", s1.read_prices)
    interest: OpenInterest | None = binance.read("metrics", read_metrics)
    url, name = mark_file(coin, day)
    file = fetch_named(context.http, tmp, url, name)
    marks: Marks | None = None
    if file.path is not None:
        try:
            marks = read_marks(file.path, day)
        finally:
            file.path.unlink(missing_ok=True)
        file.rows = marks.rows
    files = [*binance.files.items(), ("markPriceKlines", file)]
    jobs._finish(context, PRICES, coin, day, files, [])
    ohlc = {} if prices is None else prices.ohlc
    return {
        "missing": [kind for kind, found in files if found.path is None],
        "minutes": [
            " ".join(map(str, ohlc[m])) if m in ohlc else "" for m in range(DAY_MINUTES)
        ],
        "marks": {}
        if marks is None
        else {str(h): v for h, v in (marks.at or {}).items()},
        "open_interest": {}
        if interest is None
        else {str(at): v for at, v in (interest.at or {}).items()},
        "download_seconds": sum(found.seconds for _, found in files),
        "bytes": sum(found.bytes for _, found in files),
    }


# Step 0's day runner (free-space floor, one temporary folder, resume, the
# Windows guard) runs this job under its own name.
jobs.JOBS[PRICES] = price_day


def funding_months(coin: str) -> list[str]:
    days = development_days(coin)
    return sorted({f"{day:%Y-%m}" for day in days})


def fetch_funding(context: jobs.Context, coin: str) -> list[tuple[int, Decimal]]:
    """The coin's settlements in its development months (time, rate), in
    order. A month that is not wholly inside development is refused."""
    days = set(development_days(coin))
    tmp = context.root / "tmp" / f"funding-{coin}"
    tmp.mkdir(parents=True, exist_ok=True)
    found: list[tuple[int, Decimal]] = []
    try:
        for month in funding_months(coin):
            first = date(int(month[:4]), int(month[5:]), 1)
            other = first
            while other.month == first.month:
                refuse_outside_development(coin, other)
                other += timedelta(days=1)
            name = f"{coin}-fundingRate-{month}.zip"
            url = f"{MONTHLY}/fundingRate/{coin}/{name}"
            file = fetch_named(context.http, tmp, url, name)
            if file.path is None:
                raise Step0Error(f"FUNDING_MISSING: {name} ({file.status})")
            rows = 0
            try:
                for row in zip_rows(file.path, "calc_time"):
                    moment = int(row[0])
                    nearest = (moment + HOUR_MS // 2) // HOUR_MS * HOUR_MS
                    if abs(moment - nearest) <= 1000:
                        moment = nearest  # settled at the hour
                    when = datetime.fromtimestamp(moment / 1000, UTC).date()
                    if when not in days:
                        raise Step0Error(f"{name}: a row outside development")
                    found.append((moment, Decimal(row[2])))
                    rows += 1
            finally:
                file.path.unlink(missing_ok=True)
            file.rows = rows
            entry = {"job": "S3-funding", "coin": coin, "month": month, "source": "A"}
            append_manifest(
                context.root, coin, {**entry, "type": "fundingRate", **file.entry()}
            )
    finally:
        for left in tmp.glob("*"):
            left.unlink()
        tmp.rmdir()
    if found != sorted(found):
        raise Step0Error(f"{coin}: funding settlements out of order")
    return found


# ---- step 3: one trade ---------------------------------------------------------------


@dataclass
class Market:
    """One coin's development prices. Minute ``i`` starts at start + i x 60 s."""

    coin: str
    start: int  # ms of the first development minute
    minutes: list[tuple[int, int, int, int] | None]  # open, high, low, close
    marks: dict[int, list[int]]  # hour in ms: open, high, low, close
    funding: list[tuple[int, Decimal]]
    interest: dict[int, int]

    def ms(self, minute: int) -> int:
        return self.start + minute * MINUTE_MS


def load_market(root: Path, coin: str, funding: list[tuple[int, Decimal]]) -> Market:
    days = development_days(coin)
    found = step0.load_results(root, PRICES, coin)
    missing = [day for day in days if day not in found]
    if missing:
        raise Step0Error(
            f"INCOMPLETE: {coin} has {len(missing)} development days without"
            f" prices (first {missing[0]}); run --stage development again"
        )
    market = Market(coin, jobs.day_start_ms(days[0]), [], {}, funding, {})
    for day in days:
        start = jobs.day_start_ms(day)
        for text in found[day]["minutes"]:
            row = text.split()
            market.minutes.append(
                (int(row[0]), int(row[1]), int(row[2]), int(row[3])) if row else None
            )
        for hour, values in found[day]["marks"].items():
            market.marks[start + int(hour) * HOUR_MS] = values
        for at, value in found[day]["open_interest"].items():
            market.interest[int(at)] = value
    return market


@dataclass(frozen=True)
class Exit:
    minute: int  # the minute the position left in
    time: int  # ms: when it is out
    price: Decimal  # before slippage, in 1e-8 units
    reason: str
    both_touched: bool = False


def walk(
    market: Market,
    side: int,
    entry_minute: int,
    stop: Decimal,
    target: Decimal,
    exit_minute: int,
) -> Exit:
    """Section 8 on 1m klines, from the entry minute. The worse outcome is
    assumed: a minute opening beyond the stop exits at the open; a minute
    touching stop and target is a stop. Out at the open of ``exit_minute``,
    or at the window's last close when the window ends first."""
    last_close = None
    for minute in range(entry_minute, min(exit_minute, len(market.minutes))):
        bar = market.minutes[minute]
        if bar is None:
            continue  # a missing 1m kline: nothing can be seen in it
        opened, high, low, close = bar
        if minute > entry_minute and (opened - stop) * side <= 0:
            return Exit(minute, market.ms(minute), Decimal(opened), "STOP_GAP")
        if side > 0:
            stop_hit, target_hit = low <= stop, high >= target
        else:
            stop_hit, target_hit = high >= stop, low <= target
        if stop_hit:
            return Exit(minute, market.ms(minute + 1), stop, "STOP", target_hit)
        if target_hit:
            return Exit(minute, market.ms(minute + 1), target, "TARGET")
        last_close = close
    if exit_minute >= len(market.minutes):  # the development window ends first
        end = len(market.minutes)
        assert last_close is not None
        return Exit(end - 1, market.ms(end), Decimal(last_close), "END_OF_WINDOW")
    bar = market.minutes[exit_minute]
    if bar is None:  # no kline at the exit minute: the last price seen
        assert last_close is not None
        return Exit(exit_minute, market.ms(exit_minute), Decimal(last_close), "TIME")
    return Exit(exit_minute, market.ms(exit_minute), Decimal(bar[0]), "TIME")


def slippage(coin: str) -> Decimal:
    name = "slippage_btc_eth" if coin in s1.WIDE_COINS else "slippage_others"
    return Decimal(S23[name])


def value(
    market: Market,
    side: int,
    entry_time: int,
    entry: Decimal,
    out: Exit,
    multiplier: Decimal,
) -> dict[str, Any]:
    """Per USDT of notional at a cost multiplier (the earlier futures
    studies' formula): fills, fees, funding as settled, and the liquidation
    check on each 1h mark bar held, 1x isolated."""
    fee = Decimal(S23["taker_fee"]) * multiplier
    slip = slippage(market.coin) * multiplier
    maintenance = Decimal(S23["maintenance_rate"])
    with localcontext() as context:
        context.prec = PRECISION
        units = 1 / (entry * (1 + side * slip))
        funding = Decimal(0)
        mark_gaps = 0
        exit_time, exit_price, reason = out.time, out.price, out.reason
        liquidated = False
        # Settlements after the entry and up to the exit: entry < T <= exit.
        settlements = [
            (at, rate) for at, rate in market.funding if entry_time < at <= out.time
        ]
        index = 0

        def settle(until: int) -> None:
            nonlocal funding, mark_gaps, index
            while index < len(settlements) and settlements[index][0] <= until:
                at, rate = settlements[index]
                mark = market.marks.get(at - at % HOUR_MS)
                if mark is None:
                    mark_gaps += 1
                    price = entry  # no mark at the settlement: the entry price
                else:
                    price = Decimal(mark[0])
                funding -= side * rate * units * price
                index += 1

        hour = entry_time - entry_time % HOUR_MS
        while hour < exit_time:
            settle(hour)
            mark = market.marks.get(hour)
            if mark is None:
                mark_gaps += 1
            else:
                worst = Decimal(mark[2] if side > 0 else mark[1])
                balance = 1 + funding + side * (units * worst - 1)
                if balance <= maintenance * units * worst:
                    liquidated, reason = True, "LIQUIDATION"
                    exit_time, exit_price = max(hour, entry_time), worst
                    break
            hour += HOUR_MS
        if not liquidated:
            settle(exit_time)
        if liquidated:
            net = -(1 + fee)
        else:
            proceeds = units * exit_price * (1 - side * slip)
            net = side * (proceeds - 1) - fee - fee * proceeds + funding
        gross = side * (exit_price / entry - 1)
    return {
        "net": net,
        "gross": gross,
        "funding": funding,
        "reason": reason,
        "exit_time": exit_time,
        "exit_price": exit_price,
        "liquidated": liquidated,
        "mark_gaps": mark_gaps,
    }


# ---- step 3: one coin ----------------------------------------------------------------


def month_of(moment: int) -> str:
    return f"{datetime.fromtimestamp(moment / 1000, UTC):%Y-%m}"


def interest_change(market: Market, opened: int, closed: int) -> Decimal | None:
    before, after = market.interest.get(opened), market.interest.get(closed)
    if not before or after is None:
        return None
    return Decimal(after) / Decimal(before) - 1


SKIPS = (
    "no_atr",
    "below_cost",
    "position_open",
    "both_sides",
    "no_entry_price",
    "after_window",
)


def trade_cell(
    found: CoinBars, market: Market, family: str, frame: str
) -> dict[str, Any]:
    """One cell of one coin on development: every signal, the skip decision
    of the counts step, and the trades. One position at a time."""
    coin, bins = found.coin, s1.TIMEFRAMES[frame]
    bars, atr = found.bars[frame], found.atr[frame]
    figures = found.figures[frame]
    bar_minutes = bins * 15
    first_day = development_days(coin)[0]
    counts = {
        side: {"signals": 0, "pass_cost": 0, **{n: 0 for n in SKIPS}, "trades": 0}
        for side in SIDES
    }
    trades: list[dict[str, Any]] = []
    changes: dict[str, list[str]] = {side: [] for side in SIDES}
    free_from = 0  # ms: the position, if any, is out by then
    for at, bar in enumerate(bars):
        if not bar.valid or s1.window_of(coin, bar.day) != "development":
            continue
        sides = s1.signal_sides(family, bar, figures)
        if not sides:
            continue
        opened = (bar.day - first_day).days * DAY_MINUTES + bar.index * bar_minutes
        entry_minute = opened + bar_minutes  # the open of the next bar
        change = interest_change(market, market.ms(opened), market.ms(entry_minute))
        passing = []
        for side in sides:
            entry = counts[side]
            entry["signals"] += 1
            if change is not None:
                changes[side].append(str(change))
            ok = None
            if bar.ohlc is not None:
                ok = s1.passes_cost(coin, atr[at], bar.ohlc[3])
            if ok is None:
                entry["no_atr"] += 1
            elif not ok:
                entry["below_cost"] += 1  # skipped by the cost rule, counted
            else:
                entry["pass_cost"] += 1
                passing.append(side)
        if not passing:
            continue
        if len(passing) == 2:
            for side in passing:
                counts[side]["both_sides"] += 1
            continue
        side_name = passing[0]
        entry = counts[side_name]
        if entry_minute >= len(market.minutes):
            entry["after_window"] += 1
            continue
        entry_time = market.ms(entry_minute)
        if entry_time < free_from:
            entry["position_open"] += 1
            continue
        first = market.minutes[entry_minute]
        if first is None:
            entry["no_entry_price"] += 1
            continue
        sign = 1 if side_name == "long" else -1
        size = atr[at]
        assert size is not None
        with localcontext() as context:
            context.prec = PRECISION
            price = Decimal(first[0])
            risk = Decimal(s1.S1["stop_atr_multiple"]) * size  # R, from the entry
            stop = price - sign * risk
            target = price + sign * Decimal(S23["target_r"]) * risk
        out = walk(
            market,
            sign,
            entry_minute,
            stop,
            target,
            entry_minute + int(S23["bars_held"]) * bar_minutes,
        )
        runs = {
            name: value(market, sign, entry_time, price, out, multiplier)
            for name, multiplier in COST_RUNS.items()
        }
        base = runs["x1"]
        free_from = max(run["exit_time"] for run in runs.values())
        entry["trades"] += 1
        trades.append(
            {
                "coin": coin,
                "side": side_name,
                "signal_bar": f"{bar.day.isoformat()} #{bar.index}",
                "entry_time": entry_time,
                "month": month_of(entry_time),
                "entry": str(price),
                "stop": str(stop),
                "target": str(target),
                "r_share": str(risk / price),
                "exit_time": base["exit_time"],
                "exit_price": str(base["exit_price"]),
                "reason": base["reason"],
                "both_touched": out.both_touched,
                "gross": str(base["gross"]),
                "funding": str(base["funding"]),
                "net": {name: str(run["net"]) for name, run in runs.items()},
                "exit_time_by_run": {n: run["exit_time"] for n, run in runs.items()},
                "liquidated": {n: run["liquidated"] for n, run in runs.items()},
                "mark_gaps": base["mark_gaps"],
            }
        )
    return {"counts": counts, "trades": trades, "open_interest_changes": changes}


def z_fixed(value: Decimal, mean: Decimal, deviation: Decimal) -> Decimal:
    return (value - mean) / deviation


def to_fix(value: Decimal) -> int:
    return int((value * FIX).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def point_sums(x1: int, x2: int, y: int) -> list[int]:
    return [1, x1, x2, x1 * x1, x1 * x2, x2 * x2, x1 * y, x2 * y, y, y * y]


def predictive_sums(
    found: CoinBars, family: str, frame: str, scale: Mapping[str, str] | None
) -> dict[str, list[int]]:
    """Section 7's regression sums per development day (the bar's own day):
    y the next bar's return in bps, zR the bar's return, zScore the cell's."""
    coin, bars, figures = found.coin, found.bars[frame], found.figures[frame]
    names = ("A1", "TFI") if family == "A3" else (family,)
    out: dict[str, list[int]] = {}
    if scale is None or any(figures[name] is None for name in names):
        return out
    mean_r, sd_r = Decimal(scale["mean"]), Decimal(scale["sd"])
    with localcontext() as context:
        context.prec = PRECISION
        for at in range(1, len(bars) - 1):
            bar, following = bars[at], bars[at + 1]
            if not bar.valid or s1.window_of(coin, bar.day) != "development":
                continue
            if s1.window_of(coin, following.day) != "development":
                continue
            now, ahead = bar_return(bars, at), bar_return(bars, at + 1)
            scores = [
                v for name in names for v in [s1.score(bar, name)] if v is not None
            ]
            if now is None or ahead is None or len(scores) != len(names):
                continue
            if any(figures[name]["sd"] == 0 for name in names):
                continue
            z = [
                z_fixed(v, figures[name]["mean"], figures[name]["sd"])
                for v, name in zip(scores, names, strict=True)
            ]
            row = point_sums(
                to_fix(z_fixed(now, mean_r, sd_r)),
                to_fix(sum(z, Decimal(0)) / len(z)),
                to_fix(ahead * 10_000),
            )
            day = bar.day.isoformat()
            held = out.get(day)
            out[day] = (
                row if held is None else [a + b for a, b in zip(held, row, strict=True)]
            )
    return out


def check_counts(
    coin: str, cell: str, counts: Mapping[str, Any], report: Mapping[str, Any]
) -> None:
    """The signals and the skip decision must be the frozen step 1 report's."""
    frozen = report["by_coin"][coin]["cells"][cell]
    for side in SIDES:
        for name in ("signals", "pass_cost", "below_cost", "no_atr"):
            if counts[side][name] != frozen[side][name]:
                raise Step0Error(
                    f"COUNTS_DIFFER: {coin} {cell} {side} {name} is"
                    f" {counts[side][name]}, the frozen step 1 report has"
                    f" {frozen[side][name]}"
                )


def develop_coin(
    root: Path,
    coin: str,
    freeze: Mapping[str, Any],
    digest: str,
    funding: list[tuple[int, Decimal]],
    commit: str,
) -> dict[str, Any]:
    """Step 3 for one coin: all 12 cells. Reads the reduced days and the
    development prices; no day outside calibration and development."""
    report = load_step1(root)
    found = coin_bars(root, coin, s1.load_step0(root)[coin])
    check_calibration(found, calibration_table(report))
    market = load_market(root, coin, funding)
    cells: dict[str, Any] = {}
    for family in s1.FAMILIES:
        for frame in s1.TIMEFRAMES:
            cell = f"{family} {frame}"
            traded = trade_cell(found, market, family, frame)
            check_counts(coin, cell, traded["counts"], report)
            traded["predictive_sums"] = predictive_sums(
                found, family, frame, freeze["return_scales"][coin][frame]
            )
            cells[cell] = traded
    shares = {}
    for frame in s1.TIMEFRAMES:
        inside = [
            bar
            for bar in found.bars[frame]
            if s1.window_of(coin, bar.day) == "development"
        ]
        shares[frame] = {"bars": len(inside), "valid": sum(b.valid for b in inside)}
    return {
        "coin": coin,
        "freeze_sha256": digest,
        "code_commit": commit,
        "development": [d.isoformat() for d in rules.windows("A", coin)["development"]],
        "development_bars": shares,
        "missing_price_files": sum(
            bool(day["missing"])
            for day in step0.load_results(root, PRICES, coin).values()
        ),
        "cells": cells,
    }


# ---- step 3: figures -----------------------------------------------------------------


def _bps(value: Decimal | None) -> str | None:
    return (
        None
        if value is None
        else format((value * 10_000).quantize(Decimal("0.01")), "f")
    )


def _percent(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format((value * 100).quantize(Decimal("0.0001")), "f")


def _money(value: Decimal | None) -> str | None:
    return None if value is None else format(value.quantize(Decimal("0.0001")), "f")


def return_figures(trades: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Figures per USDT of notional: no book, so one coin's table stands alone."""
    out: dict[str, Any] = {"trades": len(trades)}
    with localcontext() as context:
        context.prec = PRECISION
        for name in COST_RUNS:
            nets = [Decimal(t["net"][name]) for t in trades]
            mean = sum(nets, Decimal(0)) / len(nets) if nets else None
            out[f"mean_net_bps_{name}"] = _bps(mean)
            # Each trade's net return on its own notional, averaged. Information:
            # the gate uses the book's net USDT per trade.
            out[f"plain_mean_net_return_percent_{name}"] = _percent(mean)
            out[f"wins_{name}"] = sum(net > 0 for net in nets)
    out["exits"] = {
        reason: sum(t["reason"] == reason for t in trades)
        for reason in sorted({t["reason"] for t in trades})
    }
    return out


def split(
    trades: Sequence[Mapping[str, Any]], key: str
) -> dict[str, list[Mapping[str, Any]]]:
    found: dict[str, list[Mapping[str, Any]]] = {}
    for trade in trades:
        found.setdefault(str(trade[key]), []).append(trade)
    return dict(sorted(found.items()))


def run_book(trades: Sequence[Mapping[str, Any]], run: str) -> list[Decimal]:
    """The cell's 1,000 USDT book at one cost run: each trade's net in USDT, in
    the order given. Notional = one tenth of equity at the entry, equity being
    the capital plus the net of trades already closed by then."""
    order = sorted(
        range(len(trades)), key=lambda i: (trades[i]["entry_time"], trades[i]["coin"])
    )
    equity = Decimal(S23["capital"])
    share = Decimal(S23["equity_share"])
    held: list[tuple[int, Decimal]] = []  # (exit time, net USDT) not yet booked
    net = [Decimal(0)] * len(trades)
    with localcontext() as context:
        context.prec = PRECISION
        for i in order:
            trade = trades[i]
            due = sorted(item for item in held if item[0] <= trade["entry_time"])
            held = [item for item in held if item[0] > trade["entry_time"]]
            equity += sum((amount for _, amount in due), Decimal(0))
            net[i] = equity * share * Decimal(trade["net"][run])
            held.append((trade["exit_time_by_run"][run], net[i]))
    return net


def book_figures(
    trades: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], dict[str, list[Decimal]]]:
    """A cell's pooled figures in USDT at both cost runs."""
    nets = {run: run_book(trades, run) for run in COST_RUNS}
    out: dict[str, Any] = {"trades": len(trades)}
    for run, values in nets.items():
        total = sum(values, Decimal(0))
        out[f"net_usdt_{run}"] = _money(total)
        out[f"net_per_trade_usdt_{run}"] = (
            _money(total / len(values)) if values else None
        )
    return out, nets


def group_figures(
    trades: Sequence[Mapping[str, Any]], nets: Mapping[str, Sequence[Decimal]], key: str
) -> dict[str, Any]:
    """The cell's figures by coin, side or month: the trades' own book net."""
    groups: dict[str, list[int]] = {}
    for i, trade in enumerate(trades):
        groups.setdefault(str(trade[key]), []).append(i)
    out: dict[str, Any] = {}
    for name, members in sorted(groups.items()):
        entry: dict[str, Any] = return_figures([trades[i] for i in members])
        for run, values in nets.items():
            total = sum((values[i] for i in members), Decimal(0))
            entry[f"net_usdt_{run}"] = _money(total)
            entry[f"net_per_trade_usdt_{run}"] = _money(total / len(members))
        out[name] = entry
    return out


def gate(
    trades: int,
    per_trade: Mapping[str, Decimal | None],
    mark_gaps: int,
    thin_coins: int,
    coins: int,
) -> tuple[str, list[str]]:
    """Section 12's development gate for a trading cell; section 14's
    UNAVAILABLE comes first."""
    reasons = []
    if mark_gaps:
        reasons.append(f"a 1h mark is missing while a position is held ({mark_gaps})")
    if 2 * thin_coins > coins:
        reasons.append(
            f"fewer than 60% of bars valid for {thin_coins} of {coins} coins"
        )
    if reasons:
        return UNAVAILABLE, reasons
    if trades < int(S23["gate_trades_min"]):
        reasons.append(f"{trades} trades, {S23['gate_trades_min']} needed")
    for run, value_ in per_trade.items():
        if value_ is None or value_ <= 0:
            reasons.append(f"pooled net per trade at {run} is not above zero")
    return (GATE_MISSED if reasons else GATE_PASSED), reasons


def cell_figures(cell: str, coins: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """One cell over the seven coins: the book, the gate inputs, and every
    figure by coin, side and month."""
    frame = cell.split()[1]
    trades = [t for coin in s1.COINS for t in coins[coin]["cells"][cell]["trades"]]
    pooled, nets = book_figures(trades)
    counts = {
        side: {
            name: sum(coins[c]["cells"][cell]["counts"][side][name] for c in s1.COINS)
            for name in ("signals", "pass_cost", *SKIPS, "trades")
        }
        for side in SIDES
    }
    thin = sum(
        Decimal(coins[c]["development_bars"][frame]["valid"])
        < Decimal(S23["valid_bars_min"]) * coins[c]["development_bars"][frame]["bars"]
        for c in s1.COINS
    )
    per_trade = {
        run: (sum(values, Decimal(0)) / len(values)) if values else None
        for run, values in nets.items()
    }
    return {
        "pooled": {**return_figures(trades), **pooled},
        "per_trade": per_trade,
        "mark_gaps": sum(t["mark_gaps"] for t in trades),
        "coins_under_60_percent_valid": thin,
        "signals": counts,
        "by_coin": group_figures(trades, nets, "coin"),
        "by_side": group_figures(trades, nets, "side"),
        "by_month": group_figures(trades, nets, "month"),
        "both_touched": sum(t["both_touched"] for t in trades),
        "liquidations": sum(t["liquidated"]["x1"] for t in trades),
    }


# ---- step 3: the predictive part -----------------------------------------------------


def fit(totals: Sequence[Sequence[int]]) -> tuple[Decimal, Decimal, Decimal] | None:
    """OLS of y on zR and zScore with an intercept per coin (within-coin
    centring): (b0, bS, explained share). None when it cannot be solved."""
    with localcontext() as context:
        context.prec = 60
        a11 = a12 = a22 = c1 = c2 = sst = Decimal(0)
        for s in totals:
            if not s[0]:
                continue
            n = Decimal(s[0])
            x1, x2, y = Decimal(s[1]), Decimal(s[2]), Decimal(s[8])
            a11 += s[3] - x1 * x1 / n
            a12 += s[4] - x1 * x2 / n
            a22 += s[5] - x2 * x2 / n
            c1 += s[6] - x1 * y / n
            c2 += s[7] - x2 * y / n
            sst += s[9] - y * y / n
        det = a11 * a22 - a12 * a12
        if det == 0:
            return None
        b0 = (a22 * c1 - a12 * c2) / det
        bs = (a11 * c2 - a12 * c1) / det
        share = (b0 * c1 + bs * c2) / sst if sst else Decimal(0)
        places = Decimal("1E-12")
        return b0.quantize(places), bs.quantize(places), share.quantize(places)


def day_slots() -> list[tuple[str, tuple[str, ...]]]:
    """The UTC days of the pooled sample, in order: each development date with
    the coins that have it (XAUUSDT's dates follow the crypto coins')."""
    held: dict[str, list[str]] = {}
    for coin in s1.COINS:
        for day in development_days(coin):
            held.setdefault(day.isoformat(), []).append(coin)
    return [(day, tuple(coins)) for day, coins in sorted(held.items())]


def bootstrap_bs(
    days: Sequence[Sequence[int]], *, mean_block: int, resamples: int, seed: int
) -> list[Decimal]:
    """The score coefficient over stationary-bootstrap resamples of whole days
    (the draw scheme of ``statistics_v2``), sorted. ``days``: one flat vector
    a day, the coins' sums side by side. Each resample is fitted exactly."""
    size, width = len(days), len(days[0])
    prefix = [[0] * width]
    for day in days:
        prefix.append([a + b for a, b in zip(prefix[-1], day, strict=True)])
    whole = prefix[size]
    rng = random.Random(seed)
    out = []
    for _ in range(resamples):
        acc = [0] * width
        start = index = rng.randrange(size)
        length = 1
        runs = []
        for _ in range(size - 1):
            if rng.randrange(mean_block) == 0:
                runs.append((start, length))
                start = index = rng.randrange(size)
                length = 1
            else:
                index = (index + 1) % size
                length += 1
        runs.append((start, length))
        for a, length in runs:
            b = a + length
            if b <= size:
                acc = [
                    t + q - r for t, q, r in zip(acc, prefix[b], prefix[a], strict=True)
                ]
            else:
                acc = [
                    t + w - r + q
                    for t, w, r, q in zip(
                        acc, whole, prefix[a], prefix[b - size], strict=True
                    )
                ]
        fitted = fit([acc[i : i + WIDTH] for i in range(0, width, WIDTH)])
        if fitted is None:
            raise Step0Error("a bootstrap resample of the regression is singular")
        out.append(fitted[1])
    return sorted(out)


def predictive(
    cell: str, coins: Mapping[str, Mapping[str, Any]], resamples: int = RESAMPLES
) -> dict[str, Any]:
    """Section 7 for one cell: information only, no verdict."""
    frame = cell.split()[1]
    sums = {coin: coins[coin]["cells"][cell]["predictive_sums"] for coin in s1.COINS}
    zero = [0] * WIDTH
    slots = day_slots()
    vectors = [
        [v for coin in s1.COINS for v in sums[coin].get(day, zero)] for day, _ in slots
    ]
    totals = {
        coin: [
            sum(col)
            for col in zip(
                *(sums[coin].get(day, zero) for day, _ in slots), strict=True
            )
        ]
        for coin in s1.COINS
    }
    block = int(S23["mean_block_days_1d" if frame == "1d" else "mean_block_days"])
    quantile = Decimal(S23["predictive_quantile"])
    out: dict[str, Any] = {
        "bars": sum(t[0] for t in totals.values()),
        "b0_zR": None,
        "bS_zScore": None,
        "explained_share": None,
        "per_coin_bS": {},
        "per_month_bS": {},
        "bootstrap": None,
    }
    full = fit(list(totals.values()))
    if full is None:
        return out
    out.update(b0_zR=str(full[0]), bS_zScore=str(full[1]), explained_share=str(full[2]))
    for coin, total in totals.items():
        alone = fit([total])
        out["per_coin_bS"][coin] = None if alone is None else str(alone[1])
    months: dict[str, dict[str, list[int]]] = {}
    for day, _ in slots:
        held = months.setdefault(day[:7], {c: list(zero) for c in s1.COINS})
        for coin in s1.COINS:
            row = sums[coin].get(day)
            if row is not None:
                held[coin] = [a + b for a, b in zip(held[coin], row, strict=True)]
    for month, held in months.items():
        fitted = fit(list(held.values()))
        out["per_month_bS"][month] = None if fitted is None else str(fitted[1])
    draws = bootstrap_bs(vectors, mean_block=block, resamples=resamples, seed=SEED)
    index = int(quantile * resamples)
    out["bootstrap"] = {
        "days": len(slots),
        "mean_block_days": block,
        "seed": SEED,
        "resamples": resamples,
        "quantile": str(quantile),
        "bound_index_0_based": index,
        "bS_lower_bound": str(draws[index]),
    }
    return out


def interest_figures(
    cell: str, coins: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for side in SIDES:
        values = sorted(
            Decimal(v)
            for coin in s1.COINS
            for v in coins[coin]["cells"][cell]["open_interest_changes"][side]
        )
        out[side] = {
            "signals_with_open_interest": len(values),
            "mean_change_bps": _bps(sum(values, Decimal(0)) / len(values))
            if values
            else None,
            "median_change_bps": _bps(values[(len(values) - 1) // 2])
            if values
            else None,
        }
    return out


# ---- step 3: the reports -------------------------------------------------------------


def coin_path(root: Path, coin: str) -> Path:
    return root / "results" / COIN_FOLDER / f"{coin}.json"


def load_coins(root: Path, digest: str, commit: str) -> dict[str, dict[str, Any]]:
    """All seven coins of this freeze, or nothing: no pooled figure before."""
    found: dict[str, dict[str, Any]] = {}
    missing = []
    for coin in s1.COINS:
        path = coin_path(root, coin)
        if not path.is_file():
            missing.append(coin)
            continue
        result = json.loads(path.read_text("utf-8"))
        if result["freeze_sha256"] != digest or result["code_commit"] != commit:
            raise Step0Error(f"OTHER_FREEZE: {coin} was run under another freeze")
        found[coin] = result
    if missing:
        raise Step0Error(
            f"INCOMPLETE: {', '.join(missing)} not in yet; the pooled gate is"
            " computed only when all seven coins are in"
        )
    return found


def build_report(
    root: Path,
    freeze: Mapping[str, Any],
    digest: str,
    commit: str,
    resamples: int = RESAMPLES,
) -> dict[str, Any]:
    coins = load_coins(root, digest, commit)
    cells = {cell: cell_figures(cell, coins) for cell in s1.CELLS}
    gates: dict[str, Any] = {}
    for cell in TRADING_CELLS:  # A3 1d has no gate line
        found = cells[cell]
        status, reasons = gate(
            found["pooled"]["trades"],
            found["per_trade"],
            found["mark_gaps"],
            found["coins_under_60_percent_valid"],
            len(s1.COINS),
        )
        gates[cell] = {
            "result": status,
            "reasons": reasons,
            "trades": found["pooled"]["trades"],
            **{
                f"net_per_trade_usdt_{run}": _money(found["per_trade"][run])
                for run in COST_RUNS
            },
            # Information only: it does not enter the gate.
            **{
                f"plain_mean_net_return_percent_{run}": found["pooled"][
                    f"plain_mean_net_return_percent_{run}"
                ]
                for run in COST_RUNS
            },
        }
    for found in cells.values():
        del found["per_trade"]
    return {
        "study": rules.STUDY_ID,
        "step": 3,
        "source": "A",
        "window": "development only; no sealed-window day was read",
        "coverage": list(COVERAGE),
        "gate": gates,
        "trading_cells": {cell: cells[cell] for cell in TRADING_CELLS},
        "predictive": {cell: predictive(cell, coins, resamples) for cell in s1.CELLS},
        "open_interest_at_signals": {
            cell: interest_figures(cell, coins) for cell in s1.CELLS
        },
        "a3_1d_information": {
            "heading": INFORMATION_HEADING,
            "cell": INFORMATION_CELL,
            "figures": cells[INFORMATION_CELL],
        },
        "missing_price_files": {c: coins[c]["missing_price_files"] for c in s1.COINS},
        "readings": list(READINGS),
        "note": "A gate result is not a verdict. A cell that misses its gate is"
        " finished (FAIL on development); a cell that passes goes to the sealed"
        " window, read once. Every other figure is information.",
        "provenance": {
            "code_commit": commit,
            "freeze_sha256": digest,
            "approved_text_sha256": freeze["approved_text_sha256"],
            "step1_report_sha256": STEP1_REPORT_SHA256,
            "step0_report_sha256": s1.STEP0_REPORT_SHA256,
            "k": K,
            "test_level": freeze["test_level"],
            "build_list": BUILD_LIST,
        },
    }


def _table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += [
        "| " + " | ".join("" if v is None else str(v) for v in row) + " |"
        for row in rows
    ]
    return [*lines, ""]


FIGURE_HEAD = (
    "Trades",
    "Net USDT 1x",
    "Net per trade 1x",
    "Net USDT 1.5x",
    "Net per trade 1.5x",
    "Plain mean net return per trade (%) 1x",
    "Plain mean net return per trade (%) 1.5x",
    "Mean net bps 1x",
    "Mean net bps 1.5x",
    "Wins 1x",
    "Exits",
)


def _figure_row(entry: Mapping[str, Any]) -> list[Any]:
    return [
        entry["trades"],
        entry.get("net_usdt_x1"),
        entry.get("net_per_trade_usdt_x1"),
        entry.get("net_usdt_x1_5"),
        entry.get("net_per_trade_usdt_x1_5"),
        entry["plain_mean_net_return_percent_x1"],
        entry["plain_mean_net_return_percent_x1_5"],
        entry["mean_net_bps_x1"],
        entry["mean_net_bps_x1_5"],
        entry["wins_x1"],
        ", ".join(f"{name} {n}" for name, n in entry["exits"].items()),
    ]


def coverage_lines() -> list[str]:
    return [
        "## Coverage: what this study tested and what it could not",
        "",
        *[f"- {line}" for line in COVERAGE],
        "",
    ]


def cell_tables(cell: str, found: Mapping[str, Any]) -> list[str]:
    lines = _table(
        ["Group", *FIGURE_HEAD],
        [
            ["all", *_figure_row(found["pooled"])],
            *(
                [f"{kind} {name}", *_figure_row(entry)]
                for kind, key in (
                    ("coin", "by_coin"),
                    ("side", "by_side"),
                    ("month", "by_month"),
                )
                for name, entry in found[key].items()
            ),
        ],
    )
    lines += _table(
        [
            "Side",
            "Signals",
            "No ATR",
            "Skipped by the cost rule",
            "Pass",
            "Position open",
            "Both sides",
            "No entry price",
            "After the window",
            "Trades",
        ],
        (
            [
                side,
                c["signals"],
                c["no_atr"],
                c["below_cost"],
                c["pass_cost"],
                c["position_open"],
                c["both_sides"],
                c["no_entry_price"],
                c["after_window"],
                c["trades"],
            ]
            for side, c in found["signals"].items()
        ),
    )
    lines += [
        f"Minutes touching stop and target (taken as stops): {found['both_touched']}."
        f" Liquidations: {found['liquidations']}. 1h marks missing while held:"
        f" {found['mark_gaps']}.",
        "",
    ]
    return lines


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    proof = report["provenance"]
    lines = [
        "# futures-orderflow-full-v1, step 3: development (source A)",
        "",
        *coverage_lines(),
        f"Report sha256 `{digest}`. Code commit `{proof['code_commit']}`. Freeze"
        f" sha256 `{proof['freeze_sha256']}`.",
        "",
        f"**{report['window']}.** {report['note']}",
        "",
        f"## Development gate per trading cell (k = {proof['k']}; level"
        f" {proof['test_level']})",
        "",
    ]
    lines += _table(
        [
            "Cell",
            "Trades",
            "Net per trade 1x (USDT)",
            "Net per trade 1.5x (USDT)",
            "Plain mean net return per trade (%) 1x, information",
            "Plain mean net return per trade (%) 1.5x, information",
            "Gate",
            "Why",
        ],
        (
            [
                cell,
                g["trades"],
                g["net_per_trade_usdt_x1"],
                g["net_per_trade_usdt_x1_5"],
                g["plain_mean_net_return_percent_x1"],
                g["plain_mean_net_return_percent_x1_5"],
                g["result"],
                "; ".join(g["reasons"]),
            ]
            for cell, g in report["gate"].items()
        ),
    )
    lines += ["## Every figure by coin, side and month, and the signals skipped", ""]
    for cell, found in report["trading_cells"].items():
        lines += [f"### {cell}", "", *cell_tables(cell, found)]
    lines += ["## Predictive part (all 12 cells; information only, no verdict)", ""]
    lines += _table(
        [
            "Cell",
            "Bars",
            "b0 (zR)",
            "bS (zScore), bps per unit",
            "Explained share",
            "bS one-sided 5% lower bound",
            "Resamples",
            "Mean block (days)",
        ],
        (
            [
                cell,
                p["bars"],
                p["b0_zR"],
                p["bS_zScore"],
                p["explained_share"],
                None if p["bootstrap"] is None else p["bootstrap"]["bS_lower_bound"],
                None if p["bootstrap"] is None else p["bootstrap"]["resamples"],
                None if p["bootstrap"] is None else p["bootstrap"]["mean_block_days"],
            ]
            for cell, p in report["predictive"].items()
        ),
    )
    lines += _table(
        ["Cell", *s1.COINS],
        (
            [cell, *(p["per_coin_bS"].get(c) for c in s1.COINS)]
            for cell, p in report["predictive"].items()
        ),
    )
    lines += ["## Open-interest change over the signal bar (information)", ""]
    lines += _table(
        [
            "Cell",
            "Side",
            "Signals with open interest",
            "Mean change (bps)",
            "Median change (bps)",
        ],
        (
            [
                cell,
                side,
                e["signals_with_open_interest"],
                e["mean_change_bps"],
                e["median_change_bps"],
            ]
            for cell, found in report["open_interest_at_signals"].items()
            for side, e in found.items()
        ),
    )
    info = report["a3_1d_information"]
    lines += [
        f"## {info['heading']}",
        "",
        f"{info['cell']} trading-test figures on development, same rules, at 1x"
        " and 1.5x costs. It has no gate line and is in no pooled figure.",
        "",
        *cell_tables(info["cell"], info["figures"]),
    ]
    lines += [
        "## How the text was read",
        "",
        *[f"- {t}" for t in report["readings"]],
        "",
    ]
    lines += [
        "## Provenance",
        "",
        f"- Code commit `{proof['code_commit']}`; freeze sha256"
        f" `{proof['freeze_sha256']}`; report sha256 `{digest}`",
        f"- Approved text sha256 `{proof['approved_text_sha256']}`; step 1 report"
        f" sha256 `{proof['step1_report_sha256']}`",
        "",
    ]
    return "\n".join(lines)


def coin_markdown(result: Mapping[str, Any]) -> str:
    """One coin's tables, per USDT of notional. Not a verdict, and no pooled
    figure: the book needs all seven coins."""
    lines = [
        f"# futures-orderflow-full-v1, step 3: {result['coin']} (development)",
        "",
        *coverage_lines(),
        "**One coin's tables are not a verdict.** Figures are per USDT of notional;"
        " the pooled gate is computed only when all seven coins are in. Code commit"
        f" `{result['code_commit']}`; freeze sha256 `{result['freeze_sha256']}`.",
        "",
    ]
    rows = []
    for cell, found in result["cells"].items():
        label = cell if cell != INFORMATION_CELL else f"{cell} ({INFORMATION_HEADING})"
        for name, trades in (
            ("all", found["trades"]),
            *split(found["trades"], "side").items(),
        ):
            figures = return_figures(trades)
            rows.append(
                [
                    label,
                    name,
                    figures["trades"],
                    figures["mean_net_bps_x1"],
                    figures["mean_net_bps_x1_5"],
                    figures["wins_x1"],
                    ", ".join(f"{k} {v}" for k, v in figures["exits"].items()),
                ]
            )
    lines += _table(
        [
            "Cell",
            "Side",
            "Trades",
            "Mean net bps 1x",
            "Mean net bps 1.5x",
            "Wins 1x",
            "Exits",
        ],
        rows,
    )
    lines += _table(
        [
            "Cell",
            "Side",
            "Signals",
            "No ATR",
            "Skipped by the cost rule",
            "Position open",
            "No entry",
            "Trades",
        ],
        (
            [
                cell,
                side,
                c["signals"],
                c["no_atr"],
                c["below_cost"],
                c["position_open"],
                c["no_entry_price"] + c["after_window"] + c["both_sides"],
                c["trades"],
            ]
            for cell, found in result["cells"].items()
            for side, c in found["counts"].items()
        ),
    )
    return "\n".join(lines)


# ---- command line --------------------------------------------------------------------


def add_command(commands: Any) -> None:
    step = commands.add_parser(
        "orderflow-step23",
        help="futures-orderflow-full-v1 steps 2 and 3: the freeze, then the"
        " development run (source A; development days only).",
    )
    step.add_argument(
        "--stage", required=True, choices=("freeze", "development", "report")
    )
    step.add_argument(
        "--data", type=Path, help="Full path of the data folder (as step 1)"
    )
    step.add_argument("--env-file", type=Path, default=Path(".env"))
    step.add_argument(
        "--freeze-sha256", help="the freeze record's sha256, as posted on #516"
    )
    chosen = step.add_mutually_exclusive_group()
    chosen.add_argument(
        "--worker",
        type=int,
        choices=range(1, len(WORKERS) + 1),
        help="development: 1 BTC+ETH, 2 SOL+BNB, 3 XRP+DOGE, 4 XAU",
    )
    chosen.add_argument("--coins", help="development: comma-separated coins instead")
    step.add_argument(
        "--max-days",
        type=int,
        help="development: download this many new days a coin, then stop (to measure)",
    )


def _coins(args: argparse.Namespace) -> Sequence[str]:
    if args.worker:
        return WORKERS[args.worker - 1]
    if not args.coins:
        raise Step0Error(f"--stage {args.stage} needs --worker or --coins")
    coins = rules.coins_of(args.coins)
    for coin in coins:
        if coin not in s1.COINS:
            raise Step0Error(f"NOT_A_STUDY_COIN: {coin} is not usable for source A")
    return coins


def run_stage(args: argparse.Namespace, root: Path, commit: str) -> int:
    if args.stage == "freeze":
        path, digest = write_freeze(root, commit)
        print(f"wrote report/{path.name} in the data folder")
        print(f"freeze sha256 {digest}")
        print("post this sha256 on #516 before any step 3 stage is run")
        return 0
    freeze = load_freeze(root, args.freeze_sha256, commit)
    digest = args.freeze_sha256
    if args.stage == "report":
        report = build_report(root, freeze, digest, commit)
        folder = root / "report"
        sha = write_json(folder / "step3.json", report)
        path = folder / f"step3-{sha[:16]}.json"
        (folder / "step3.json").replace(path)
        path.with_suffix(".md").write_text(
            to_markdown(report, sha), "utf-8", newline="\n"
        )
        for cell, found in report["gate"].items():
            print(f"{cell}: {found['trades']} trades: {found['result']}")
        print(f"wrote report/{path.name} and .md in the data folder; sha256 {sha}")
        return 0
    coins = _coins(args)
    context = jobs.Context(root, Http(), commit)
    if args.max_days is not None and args.max_days < 1:
        raise Step0Error("--max-days must be at least 1")
    for coin in coins:
        days = development_days(coin)
        for day, result in jobs.run_days(context, PRICES, coin, days, args.max_days):
            note = f" missing {result['missing']}" if result["missing"] else ""
            print(
                f"{PRICES} {coin} {day}: {result['bytes']} bytes,"
                f" {result['total_seconds']} s{note}",
                flush=True,
            )
        left = sum(not jobs.result_path(root, PRICES, coin, d).exists() for d in days)
        print(f"{PRICES} {coin}: prices for {len(days) - left} of {len(days)} days")
        if left:
            continue  # a measuring run: no trade is computed on part of a window
        result = develop_coin(
            root, coin, freeze, digest, fetch_funding(context, coin), commit
        )
        write_json(coin_path(root, coin), result)
        table = root / "report" / f"step3-{coin}.md"
        table.parent.mkdir(parents=True, exist_ok=True)
        table.write_text(coin_markdown(result), "utf-8", newline="\n")
        print(f"{coin}: wrote report/{table.name} (one coin's tables; not a verdict)")
    return 0


def run_command(args: argparse.Namespace) -> int:
    try:
        check()
        commit = code_commit(run_git(Path(__file__).resolve().parent))
        root = data_dir(args.data, args.env_file)
        return run_stage(args, root, commit)
    except (Step0Error, ProvenanceError) as exc:
        print(f"stopped (fail closed): {exc}", file=sys.stderr)
        return 2
