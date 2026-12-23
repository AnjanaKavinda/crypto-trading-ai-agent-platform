"""futures-orderflow-full-v1, step 1: reduce and counts (issue #516).

Built from the ten-point list of ``claude-review:full-orderflow-step0-final``
(issuecomment-7978267092) and the approved text (sections 4, 5, 6, 9, 10, 12
and 14; Clarifications 1, 3 and 4). Source A only, the seven usable coins.

Two stages:

* ``reduce``: one raw day at a time (download, checksum, reduce, manifest
  line, delete) over the calibration and development windows only. Each day
  gets the day-total check and step 0's own sanity checks, and is reduced to
  96 quarter-hour bins of what the scores need.
* ``counts``: reads the reduced days only. Bar scores ``A1``, ``A2`` and
  ``TFI``, calibration figures, development signal counts for the 12 cells,
  the cost-rule counts, the trading cells and ``k``.

**No outcome exists here.** There is no next-bar return, regression, trade or
equity, and nothing after a signal is read: the scores and ATR use bars up to
the signal bar's close. No sealed-window day is downloaded. No threshold is an
option: each is a pinned constant, and a change fails closed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

from trading_platform_api.research import orderflow0 as step0
from trading_platform_api.research import orderflow0_jobs as jobs
from trading_platform_api.research import orderflow0_rules as rules
from trading_platform_api.research.orderflow0_rules import Step0Error, T
from trading_platform_api.research.orderflow0_sources import (
    Http,
    data_dir,
    write_json,
    zip_rows,
)
from trading_platform_api.research.provenance import (
    ProvenanceError,
    code_commit,
    run_git,
)

GO_SOURCE = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7978267092"
)
# Clarification 4 (2026-12-23): ``claude-question:full-orderflow-clarification-4``
# (issuecomment-7981141688), approved as written in
# ``owner-answer:full-orderflow-clarification-4`` (issuecomment-7981224880) and
# appended to the committed text. A bar is valid with at least 80% of its
# expected snapshots, at least 99.5% of those present passing both step 0
# checks, and not on an invalid day; failing snapshots are left out of its scores.
C4_SOURCE = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7981141688"
)
SOURCE = "S1"  # the folder of the reduced days: results/S1/<coin>/<day>.json
REDUCE_VERSION = 2  # 2: Clarification 4 (sums over the passing snapshots only)

# Every number below is the approved text's (section in the comment). They are
# pinned: ``check`` refuses to run when one differs.
STEP1_CONSTANTS: dict[str, str] = {
    # the seven coins usable for source A after step 0 (the reviewed report)
    "coins": "BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT,XRPUSDT,DOGEUSDT,XAUUSDT",
    "step0_report_sha256": (
        "77fdf1b81bac63558706048fa61a4a8717663528ee2db584603641db8345541d"  # pragma: allowlist secret
    ),
    "timeframes": "15m,1h,4h,1d",  # 3
    "band_percent": "1",  # 5: Bid1 and Ask1
    "snapshot_spacing_seconds": "30",  # 5, as measured in step 0
    "bar_snapshots_min": "0.8",  # 5: presence
    # Clarification 4: the share step 0 already applies to a day (section 11 a
    # and Clarification 1b); no new number
    "bar_passing_snapshots_min": "0.995",
    "single_long_percentile": "90",  # 6: A1, A2
    "single_short_percentile": "10",
    "joint_long_percentile": "80",  # 6: A3 (A1 and TFI)
    "joint_short_percentile": "20",
    "atr_period": "14",  # 8
    "stop_atr_multiple": "2",  # 8: that distance is R
    "risk_min_btc_eth": "0.016",  # 9
    "risk_min_others": "0.020",  # 9
    "cell_signals_min": "200",  # 9
    "cell_dates_min": "60",  # 9
    "n_base": "50",  # 10
    "test_level": "0.05",  # 10: 5% / (50 + k)
}
STEP1_SHA256 = "f898e03b25660d481b29a574cf5c68a71ccef263ecd6b2284da02a4ada7d9096"  # pragma: allowlist secret
S1 = STEP1_CONSTANTS
COINS: tuple[str, ...] = tuple(S1["coins"].split(","))
STEP0_REPORT_SHA256 = S1["step0_report_sha256"]
BIN_SECONDS = 900
BINS = 96
TIMEFRAMES: dict[str, int] = {"15m": 1, "1h": 4, "4h": 16, "1d": 96}  # bins a bar
FAMILIES = ("A1", "A2", "A3")
CELLS = tuple(f"{family} {name}" for family in FAMILIES for name in TIMEFRAMES)
SCORES = ("A1", "A2", "TFI")
WINDOWS = ("calibration", "development")  # never "sealed"
WIDE_COINS = ("BTCUSDT", "ETHUSDT")  # 9: R at least 1.6%; the others 2.0%
# Four workers, for workload only (BTC and ETH apart). No rule reads this.
WORKERS: tuple[tuple[str, ...], ...] = (
    ("BTCUSDT", "XAUUSDT"),
    ("ETHUSDT", "DOGEUSDT"),
    ("SOLUSDT", "XRPUSDT"),
    ("BNBUSDT",),
)
PRECISION = 34

# Why a bar is not valid, in the order they are tested.
DAY_INVALID = "the day is invalid"
TOO_FEW = "fewer than 80% of the expected snapshots"  # the presence rule
QUALITY = "fewer than 99.5% of its snapshots pass both step 0 checks"
BAR_REASONS = (DAY_INVALID, TOO_FEW, QUALITY)

READINGS = (
    "Days. Calibration and development only (the coin's own windows). A day of"
    " the sealed window is refused before any request.",
    "Invalid days. A day is invalid when it is excluded by rule (2025-04-19 to"
    " 2025-05-19), when the reviewed step 0 report lists it invalid for source"
    " A, or when this pass finds a file missing, a backward file, the size or"
    " implied-price check below 99.5% of the day's snapshots, or the day totals"
    " outside 0.1%. On a rule-excluded day only the klines are read (prices for"
    " ATR); its day totals are not run.",
    "Valid bar (Clarification 4). The day is valid; the bar holds at least 80%"
    " of the snapshots expected at 30 seconds (presence); and at least 99.5% of"
    " the snapshots present pass both of step 0's per-snapshot checks: sizes"
    " (positive, each band at least the one inside it) and the implied price of"
    " Clarification 1b (quality). The rules are tested in that order: day,"
    " presence, quality; a bar is counted under the first it misses. For a bar"
    " lost to quality the report also says whether the size check alone, the"
    " implied-price check alone, or only the two together fall below 99.5%.",
    "Scores. Bid1 and Ask1 are bookDepth's -1% and +1% rows. A snapshot that"
    " fails either check is left out: A1 and the bar averages of Bid1 and Ask1"
    " are over the passing snapshots, and A2 uses the bar's first and last"
    " passing snapshot (Clarification 4). A1 uses notional (quote value), A2"
    " depth (coin units) with the bar's aggressive sell volume added back to"
    " bids and buy volume to asks. TFI is (buy - sell) / total; a bar without a"
    " trade has no TFI and gives no A3 signal.",
    "Calibration. Mean, standard deviation (sample, n - 1) and nearest-rank"
    " percentiles (rank = ceil(p x n / 100)) over the coin's valid calibration"
    " bars, per timeframe and score.",
    "Signals. At the close of each valid development bar. A1, A2: at or above"
    " the 90th percentile (short: at or below the 10th). A3: A1 and TFI both at"
    " or above their 80th (short: both at or below their 20th).",
    "Cost rule. R = 2 x ATR14 of the cell's timeframe, as a share of the signal"
    " bar's close: at least 1.6% (BTC, ETH) or 2.0% (others). ATR14 is Wilder's"
    " (the repository's indicators.atr_wilder arithmetic) over the coin's bars"
    " built from 1m klines, from its first calibration day; a bar with a minute"
    " missing restarts it. Prices are used on invalid days too (they are not"
    " book data). As Clarification 4 records, the skip decision uses 2 x ATR14"
    " (through the signal bar) over the signal bar's close, here and in the"
    " trading test; a signal with no ATR yet does not pass and is counted.",
    "Dates. A signal's date is the UTC day containing its bar's open"
    " (Clarification 4). A cell's signals and"
    " dates are pooled over the coins, XAUUSDT on its own window's dates.",
    "Trading cells. At least 200 development signals passing the cost check on"
    " at least 60 distinct dates. k is their number; the test level is"
    " 5% / (50 + k).",
)


def constants_sha256() -> str:
    return rules.thresholds_sha256(STEP1_CONSTANTS)


def check() -> None:
    """Fail closed when the approved text or a pinned number is not the one
    this code was written for."""
    rules.check_rules()
    if (
        constants_sha256() != STEP1_SHA256
        or tuple(S1["timeframes"].split(",")) != tuple(TIMEFRAMES)
        # Clarification 4 adds no number: the bar's share is step 0's day share.
        or Decimal(S1["bar_passing_snapshots_min"]) != T["bookdepth_sane_snapshots_min"]
        or Decimal(S1["bar_passing_snapshots_min"])
        != rules.C1["implied_price_snapshots_min"]
        or any(coin not in rules.COINS for coin in COINS)
        or rules.sources_for_step(1) != ("A",)
        or sorted(c for pair in WORKERS for c in pair) != sorted(COINS)
    ):
        raise Step0Error("STEP1_RULES_CHANGED: not the approved numbers")


# ---- days ----------------------------------------------------------------------------


def window_of(coin: str, day: date) -> str | None:
    """The coin's window the day lies in, the sealed one included."""
    for name, (first, last) in rules.windows("A", coin).items():
        if first <= day <= last:
            return name
    return None


def step1_days(coin: str) -> list[date]:
    """Calibration then development; never a sealed-window day."""
    windows = rules.windows("A", coin)
    return [day for name in WINDOWS for day in rules.days(*windows[name])]


def refuse_other_days(coin: str, day: date) -> None:
    if coin not in COINS:
        raise Step0Error(f"NOT_A_STEP1_COIN: {coin} is not usable for source A")
    if window_of(coin, day) not in WINDOWS:
        raise Step0Error(
            f"SEALED_OR_OUTSIDE: {coin} {day} is not a calibration or development"
            " day; step 1 reads no other day"
        )


# ---- the reviewed step 0 report -----------------------------------------------------


def load_step0(root: Path) -> dict[str, dict[date, str]]:
    """Per coin, the days the reviewed step 0 report lists invalid for source
    A. The report is the one named in the go note, checked by its sha256."""
    path = root / "report" / f"step0-{STEP0_REPORT_SHA256[:16]}.json"
    try:
        data = path.read_bytes()
    except OSError:
        raise Step0Error(
            f"STEP0_REPORT_MISSING: report/{path.name} is not in the data folder"
        ) from None
    if hashlib.sha256(data).hexdigest() != STEP0_REPORT_SHA256:
        raise Step0Error("STEP0_REPORT_CHANGED: not the reviewed step 0 report")
    try:
        report = json.loads(data)
        usable = report["clarification_3"]["usable_coins_source_a"]
        carried = {
            coin: {
                date.fromisoformat(day): str(reason)
                for day, reason in report["sources"]["A"][coin]["invalid_days"].items()
            }
            for coin in COINS
        }
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Step0Error(f"the step 0 report cannot be read: {exc}") from None
    if sorted(usable) != sorted(COINS):
        raise Step0Error("STEP0_COINS_DIFFER: the report's usable coins are not ours")
    return carried


# ---- reduce: one raw day -------------------------------------------------------------


@dataclass
class Prices:
    """The 1m klines twice: step 0's reading (for its checks) and each minute's
    open, high, low and close (for the bars ATR is built on)."""

    klines: jobs.Klines
    ohlc: dict[int, tuple[int, int, int, int]]

    @property
    def rows(self) -> int:
        return self.klines.rows

    @property
    def backward(self) -> bool:
        return self.klines.backward


def read_prices(path: Path, day: date) -> Prices:
    klines = jobs.read_klines(path, day)  # checks the layout and the minutes
    start = jobs.day_start_ms(day)
    ohlc = {
        (int(row[0]) - start) // jobs.MINUTE_MS: (
            rules.scaled(row[1]),
            rules.scaled(row[2]),
            rules.scaled(row[3]),
            rules.scaled(row[4]),
        )
        for row in zip_rows(path, "open_time")
    }
    return Prices(klines, ohlc)


def snapshot_checks(
    bands: Mapping[int, tuple[int, int]], kline: jobs.Kline | None
) -> tuple[bool, bool]:
    """Step 0's two per-snapshot checks: (sizes, implied price). The same
    rules as ``read_depth`` and ``implied_prices`` apply to a whole day."""
    signed = [sign * band for band in jobs.BANDS for sign in (-1, 1)]
    full = all(band in bands for band in signed)
    sizes = (
        full
        and all(bands[band][0] > 0 for band in signed)
        and all(
            bands[sign * band][0] <= bands[sign * (band + 1)][0]
            for band in jobs.BANDS[:-1]
            for sign in (-1, 1)
        )
    )
    price = (
        full
        and kline is not None
        and all(
            rules.implied_price_inside(band, *bands[band], kline.low, kline.high)
            for band in signed
        )
    )
    return sizes, price


def empty_bin() -> dict[str, Any]:
    return {
        "n": 0,  # snapshots present
        "bad": 0,  # of them, failing the size or the implied-price check
        "bad_size": 0,
        "bad_price": 0,
        # Clarification 4: everything below is over the passing snapshots only
        "a1": "0",  # sum of (Bid1 - Ask1) / (Bid1 + Ask1), notional
        "first": None,  # [Bid1, Ask1] in coin units at the first passing snapshot
        "last": None,
        "bid": 0,  # sum of Bid1, coin units
        "ask": 0,
        "buy": 0,  # aggressive buy volume, coin units
        "sell": 0,
        "ohlc": None,  # [open, high, low, close, minutes] from the 1m klines
    }


def reduce_bins(
    depth: jobs.Depth | None, trades: jobs.Trades | None, prices: Prices | None
) -> tuple[list[dict[str, Any]], int]:
    """The day's 96 quarter-hour bins, and the snapshots stamped outside it."""
    bins = [empty_bin() for _ in range(BINS)]
    sums = [Decimal(0)] * BINS
    outside = 0
    with localcontext() as context:
        context.prec = PRECISION
        for second, bands in depth.prices if depth is not None else ():
            if not 0 <= second < BINS * BIN_SECONDS:
                outside += 1
                continue
            kline = None if prices is None else prices.klines.at.get(second // 60)
            sizes, price = snapshot_checks(bands, kline)
            index = second // BIN_SECONDS
            entry = bins[index]
            entry["n"] += 1
            entry["bad_size"] += not sizes
            entry["bad_price"] += not price
            if not (sizes and price):
                entry["bad"] += 1
                continue  # Clarification 4: left out of the bar's scores
            # Both checks passed, so both notionals are positive.
            (bid, bid_value), (ask, ask_value) = bands[-1], bands[1]
            sums[index] += Decimal(bid_value - ask_value) / Decimal(
                bid_value + ask_value
            )
            if entry["first"] is None:
                entry["first"] = [bid, ask]
            entry["last"] = [bid, ask]
            entry["bid"] += bid
            entry["ask"] += ask
    for index, entry in enumerate(bins):
        entry["a1"] = str(sums[index])
        minutes = range(index * 15, index * 15 + 15)
        if trades is not None:
            entry["buy"] = sum(trades.minutes.buy[m] for m in minutes)
            entry["sell"] = sum(trades.minutes.sell[m] for m in minutes)
        found = [prices.ohlc[m] for m in minutes if m in prices.ohlc] if prices else []
        if found:
            entry["ohlc"] = [
                found[0][0],
                max(k[1] for k in found),
                min(k[2] for k in found),
                found[-1][3],
                len(found),
            ]
    return bins, outside


def reduce_day(
    context: jobs.Context, tmp: Path, coin: str, day: date
) -> dict[str, Any]:
    """Download, check and reduce one day; the raw files are deleted as read."""
    refuse_other_days(coin, day)  # before any request
    binance = jobs._Binance(context, tmp, coin, day)
    excluded = rules.a_excluded(day)
    depth: jobs.Depth | None = None
    trades: jobs.Trades | None = None
    if not excluded:
        depth = binance.read("bookDepth", jobs.read_depth)
        trades = binance.read("aggTrades", jobs.read_agg_trades)
    prices: Prices | None = binance.read("klines", read_prices)
    klines = None if prices is None else prices.klines
    reasons = [
        f"{file.status} {kind}"
        for kind, file in binance.files.items()
        if file.path is None
    ]
    backward = sum(
        parsed is not None and parsed.backward for parsed in (depth, trades, prices)
    )
    implied = None if depth is None else jobs.implied_prices(depth, klines)
    totals = None
    if excluded:
        reasons.append(rules.A_EXCLUDED_REASON)  # Clarification 1a
    else:
        if depth is not None and (
            rules.share(depth.sane, depth.snapshots) < T["bookdepth_sane_snapshots_min"]
        ):
            reasons.append("BOOKDEPTH_SANITY")
        if implied is not None and not rules.implied_price_passes(
            implied["passed"], implied["snapshots"]
        ):
            reasons.append("IMPLIED_PRICE")  # Clarification 1b
        if trades is not None and klines is not None:
            # Clarification 3: a backward file, and the day totals at 0.1 %.
            reasons += jobs.step1_day_check(trades, klines, backward)
            totals = jobs.day_totals(trades, klines)
        elif backward:
            reasons.append(rules.BACKWARD_DAY)
    bins, outside = reduce_bins(depth, trades, prices)
    jobs._finish(context, SOURCE, coin, day, list(binance.files.items()), [])
    return {
        "reduce_version": REDUCE_VERSION,
        "valid": not reasons,
        "reasons": reasons,
        "excluded_by_rule": excluded,
        "backward_files": backward,
        "day_totals": totals,
        "depth": None
        if depth is None
        else {
            "snapshots": depth.snapshots,
            "sane": depth.sane,
            "outside_day": outside,
        },
        "implied_price": implied,
        "bins": bins,
        "download_seconds": sum(f.seconds for f in binance.files.values()),
        "bytes": sum(f.bytes for f in binance.files.values()),
    }


# Step 0's day runner (free-space floor, one temporary folder, resume, the
# Windows guard) runs this job under its own name.
jobs.JOBS[SOURCE] = reduce_day


# ---- counts: bars and scores ---------------------------------------------------------


@dataclass(frozen=True)
class Bar:
    day: date
    index: int  # the bar's number within its day
    why: str | None  # None: valid; otherwise the first reason it is not
    a1: Decimal | None = None
    a2: Decimal | None = None
    tfi: Decimal | None = None
    ohlc: tuple[int, int, int, int] | None = None  # None: a minute is missing
    left_out: int = 0  # a valid bar's snapshots left out of its scores
    size_alone: bool = False  # lost to quality: the size check alone is below
    price_alone: bool = False  # lost to quality: the implied price alone is below

    @property
    def valid(self) -> bool:
        return self.why is None


def expected_snapshots(bins: int) -> int:
    return bins * BIN_SECONDS // int(S1["snapshot_spacing_seconds"])


def enough_snapshots(found: int, bins: int) -> bool:
    """Section 5: at least 80% of the snapshots expected at the spacing."""
    return Decimal(found) >= Decimal(S1["bar_snapshots_min"]) * expected_snapshots(bins)


def enough_pass(passing: int, present: int) -> bool:
    """Clarification 4: at least 99.5% of the snapshots present pass."""
    return Decimal(passing) >= Decimal(S1["bar_passing_snapshots_min"]) * present


def make_bar(
    day: date, index: int, parts: Sequence[Mapping[str, Any]], ok: bool
) -> Bar:
    """One bar from its quarter-hour bins. ``ok``: the day is valid."""
    priced = [part["ohlc"] for part in parts]
    ohlc = None
    if all(p is not None and p[4] == 15 for p in priced):
        ohlc = (
            priced[0][0],
            max(p[1] for p in priced),
            min(p[2] for p in priced),
            priced[-1][3],
        )
    present = sum(part["n"] for part in parts)
    left_out = sum(part["bad"] for part in parts)
    found = present - left_out  # the passing snapshots: the scores use only these
    if not ok:
        return Bar(day, index, DAY_INVALID, ohlc=ohlc)
    if not enough_snapshots(present, len(parts)):
        return Bar(day, index, TOO_FEW, ohlc=ohlc)
    if not enough_pass(found, present):
        return Bar(
            day,
            index,
            QUALITY,
            ohlc=ohlc,
            size_alone=not enough_pass(
                present - sum(part["bad_size"] for part in parts), present
            ),
            price_alone=not enough_pass(
                present - sum(part["bad_price"] for part in parts), present
            ),
        )
    held = [part for part in parts if part["first"] is not None]
    buy = sum(part["buy"] for part in parts)
    sell = sum(part["sell"] for part in parts)
    bid, ask = sum(p["bid"] for p in parts), sum(p["ask"] for p in parts)
    first, last = held[0]["first"], held[-1]["last"]
    with localcontext() as context:
        context.prec = PRECISION
        a1 = sum((Decimal(part["a1"]) for part in parts), Decimal(0)) / found
        # NetAddBid - NetAddAsk over (bar average of Bid1 + bar average of Ask1)
        net = (last[0] - first[0] + sell) - (last[1] - first[1] + buy)
        a2 = Decimal(net) * found / Decimal(bid + ask)
        tfi = Decimal(buy - sell) / Decimal(buy + sell) if buy + sell else None
    return Bar(day, index, None, a1, a2, tfi, ohlc, left_out)


def build_bars(
    days: Sequence[date],
    results: Mapping[date, Mapping[str, Any]],
    invalid: Mapping[date, str],
    bins: int,
) -> list[Bar]:
    bars = []
    for day in days:
        if results[day].get("reduce_version") != REDUCE_VERSION:
            raise Step0Error(
                f"REDUCED_BEFORE_CLARIFICATION_4: {day} was reduced by earlier code;"
                " remove the results/S1 folder and reduce again"
            )
        parts = results[day]["bins"]
        if len(parts) != BINS:
            raise Step0Error(f"a reduced day does not hold {BINS} bins: {day}")
        for index in range(BINS // bins):
            chunk = parts[index * bins : (index + 1) * bins]
            bars.append(make_bar(day, index, chunk, day not in invalid))
    return bars


def score(bar: Bar, name: str) -> Decimal | None:
    return {"A1": bar.a1, "A2": bar.a2, "TFI": bar.tfi}[name]


# ---- counts: calibration -------------------------------------------------------------


def nearest_rank(ordered: Sequence[Decimal], percent: int) -> Decimal:
    """Nearest-rank percentile: the value at rank ceil(percent x n / 100)."""
    rank = max(1, (percent * len(ordered) + 99) // 100)
    return ordered[rank - 1]


PERCENTILES = tuple(
    sorted(
        {
            int(S1[f"{kind}_{side}_percentile"])
            for kind in ("single", "joint")
            for side in ("long", "short")
        }
    )
)


def calibrate(values: Sequence[Decimal]) -> dict[str, Any] | None:
    """Mean, standard deviation (sample) and the nearest-rank percentiles; None
    with fewer than two values (no signal can then be defined)."""
    if len(values) < 2:
        return None
    ordered = sorted(values)
    with localcontext() as context:
        context.prec = PRECISION
        mean = sum(ordered, Decimal(0)) / len(ordered)
        spread = sum(((v - mean) ** 2 for v in ordered), Decimal(0)) / (
            len(ordered) - 1
        )
        deviation = spread.sqrt()
    return {
        "n": len(ordered),
        "mean": mean,
        "sd": deviation,
        "percentiles": {p: nearest_rank(ordered, p) for p in PERCENTILES},
    }


# ---- counts: signals and the cost rule -----------------------------------------------


def signal_sides(family: str, bar: Bar, found: Mapping[str, Any]) -> list[str]:
    """Section 6, at the close of a valid bar: 'long', 'short', both or none."""
    high, low = int(S1["single_long_percentile"]), int(S1["single_short_percentile"])
    names: tuple[str, ...] = (family,)
    if family == "A3":
        names = ("A1", "TFI")
        high, low = int(S1["joint_long_percentile"]), int(S1["joint_short_percentile"])
    pairs: list[tuple[Decimal, Mapping[int, Decimal]]] = []
    for name in names:
        value, figures = score(bar, name), found.get(name)
        if value is None or figures is None:
            return []  # no score on this bar, or no calibration for it
        pairs.append((value, figures["percentiles"]))
    sides = []
    if all(value >= cut[high] for value, cut in pairs):
        sides.append("long")
    if all(value <= cut[low] for value, cut in pairs):
        sides.append("short")
    return sides


def wilder_atr(bars: Sequence[Bar]) -> list[Decimal | None]:
    """ATR14 at each bar's close, from bars up to it. Wilder's, with
    ``indicators.atr_wilder``'s arithmetic; a bar without prices restarts it."""
    period = int(S1["atr_period"])
    out: list[Decimal | None] = [None] * len(bars)
    close: int | None = None
    seed: list[int] = []
    value: Decimal | None = None
    with localcontext() as context:
        context.prec = PRECISION
        for at, bar in enumerate(bars):
            if bar.ohlc is None:
                close, seed, value = None, [], None
                continue
            _open, high, low, last = bar.ohlc
            if close is not None:
                true_range = max(high - low, abs(high - close), abs(low - close))
                if value is not None:
                    value = (value * (period - 1) + true_range) / Decimal(period)
                else:
                    seed.append(true_range)
                    if len(seed) == period:
                        value = Decimal(sum(seed)) / Decimal(period)
                out[at] = value
            close = last
    return out


def risk_min(coin: str) -> Decimal:
    return Decimal(S1["risk_min_btc_eth" if coin in WIDE_COINS else "risk_min_others"])


def passes_cost(coin: str, atr: Decimal | None, close: int) -> bool | None:
    """Section 9: R = 2 x ATR14 as a share of the signal bar's close is at
    least the coin's minimum. None: no ATR yet, so the check cannot be made."""
    if atr is None:
        return None
    return Decimal(S1["stop_atr_multiple"]) * atr >= risk_min(coin) * close


def is_trading_cell(passing: int, dates: int) -> bool:
    return passing >= int(S1["cell_signals_min"]) and dates >= int(S1["cell_dates_min"])


def level_for(k: int) -> Decimal:
    """Section 10: every counted test is judged at 5% / (50 + k)."""
    with localcontext() as context:
        context.prec = PRECISION
        return Decimal(S1["test_level"]) / (int(S1["n_base"]) + k)


# ---- counts: the report --------------------------------------------------------------


def day_reasons(
    coin: str,
    days: Sequence[date],
    results: Mapping[date, Mapping[str, Any]],
    carried: Mapping[date, str],
) -> dict[date, str]:
    """Each invalid day with its first reason: the rule, step 0, then this pass."""
    invalid = {}
    for day in days:
        if rules.a_excluded(day):
            invalid[day] = rules.A_EXCLUDED_REASON
        elif day in carried:
            invalid[day] = f"step 0: {carried[day]}"
        elif not results[day]["valid"]:
            invalid[day] = "step 1: " + ", ".join(results[day]["reasons"])
    return invalid


def _text(value: Decimal | None) -> str | None:
    """A figure for the report: 12 decimals, deterministic."""
    if value is None:
        return None
    return format(value.quantize(Decimal(1).scaleb(-12)), "f")


def coin_counts(
    coin: str, results: Mapping[date, Mapping[str, Any]], carried: Mapping[date, str]
) -> dict[str, Any]:
    """Everything step 1 reports for one coin. Nothing after a signal is read."""
    days = step1_days(coin)
    invalid = day_reasons(coin, days, results, carried)
    windows: dict[str, Any] = {}
    for name in WINDOWS:
        inside = [day for day in days if window_of(coin, day) == name]
        bad = [day for day in inside if day in invalid]
        windows[name] = {
            "days": len(inside),
            "valid": len(inside) - len(bad),
            "invalid": len(bad),
            "excluded_by_rule": sum(rules.a_excluded(day) for day in inside),
            "invalid_from_step_0": sum(invalid[d].startswith("step 0") for d in bad),
            "invalid_from_step_1": sum(invalid[d].startswith("step 1") for d in bad),
        }
    failed_totals = sorted(
        day.isoformat()
        for day in days
        if rules.DAY_TOTALS_DAY in results[day]["reasons"]
    )
    frames: dict[str, Any] = {}
    cells: dict[str, Any] = {}
    for frame, bins in TIMEFRAMES.items():
        bars = build_bars(days, results, invalid, bins)
        atr = wilder_atr(bars)
        by_window = {
            name: [b for b in bars if window_of(coin, b.day) == name]
            for name in WINDOWS
        }
        figures = {
            name: calibrate(
                [
                    v
                    for b in by_window["calibration"]
                    if b.valid
                    for v in [score(b, name)]
                    if v is not None
                ]
            )
            for name in SCORES
        }
        frames[frame] = {
            "bars": {
                name: {
                    "bars": len(found),
                    "valid": sum(b.valid for b in found),
                    # Clarification 4, section 4
                    "lost_to_invalid_days": sum(b.why == DAY_INVALID for b in found),
                    "lost_to_presence": sum(b.why == TOO_FEW for b in found),
                    "lost_to_quality": {
                        "bars": sum(b.why == QUALITY for b in found),
                        "size_check_alone_below": sum(b.size_alone for b in found),
                        "implied_price_alone_below": sum(b.price_alone for b in found),
                        "only_the_two_together": sum(
                            b.why == QUALITY and not (b.size_alone or b.price_alone)
                            for b in found
                        ),
                    },
                    "valid_with_snapshots_left_out": sum(
                        b.valid and b.left_out > 0 for b in found
                    ),
                    "snapshots_left_out_of_valid_bars": sum(
                        b.left_out for b in found if b.valid
                    ),
                    "valid_without_a_trade": sum(
                        b.valid and b.tfi is None for b in found
                    ),
                    "without_prices": sum(b.ohlc is None for b in found),
                }
                for name, found in by_window.items()
            },
            "calibration": {
                name: None
                if found is None
                else {
                    "n": found["n"],
                    "mean": _text(found["mean"]),
                    "sd": _text(found["sd"]),
                    "percentiles": {
                        str(p): _text(v) for p, v in found["percentiles"].items()
                    },
                }
                for name, found in figures.items()
            },
        }
        for family in FAMILIES:
            sides: dict[str, Any] = {
                side: {"signals": 0, "pass_cost": 0, "below_cost": 0, "no_atr": 0}
                for side in ("long", "short")
            }
            dates: set[str] = set()
            passing: set[str] = set()
            for at, bar in enumerate(bars):
                if not bar.valid or window_of(coin, bar.day) != "development":
                    continue
                for side in signal_sides(family, bar, figures):
                    entry = sides[side]
                    entry["signals"] += 1
                    dates.add(bar.day.isoformat())
                    # A valid bar need not be priced: a 1m kline may be missing.
                    ok = None
                    if bar.ohlc is not None:
                        ok = passes_cost(coin, atr[at], bar.ohlc[3])
                    if ok is None:
                        entry["no_atr"] += 1
                    elif ok:
                        entry["pass_cost"] += 1
                        passing.add(bar.day.isoformat())
                    else:
                        entry["below_cost"] += 1
            cells[f"{family} {frame}"] = {
                **sides,
                "signal_dates": sorted(dates),
                "pass_cost_dates": sorted(passing),
            }
    return {
        "windows": windows,
        "invalid_days": {day.isoformat(): why for day, why in invalid.items()},
        "days_failed_by_day_totals": failed_totals,
        "timeframes": frames,
        "cells": cells,
    }


def load_reduced(root: Path, coin: str) -> dict[date, dict[str, Any]]:
    """The coin's reduced days; every calibration and development day must be
    there, or nothing is counted."""
    found = step0.load_results(root, SOURCE, coin)
    missing = [day for day in step1_days(coin) if day not in found]
    if missing:
        raise Step0Error(
            f"INCOMPLETE: {coin} has {len(missing)} days not reduced yet"
            f" (first {missing[0]}); nothing was counted"
        )
    return found


def manifest_sha256(root: Path) -> str:
    lines = {}
    for coin in COINS:
        path = root / "manifest" / f"{coin}.jsonl"
        lines[coin] = (
            hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        )
    return hashlib.sha256(json.dumps(lines, sort_keys=True).encode()).hexdigest()


def build_report(root: Path, commit: str) -> dict[str, Any]:
    carried = load_step0(root)
    coins: dict[str, Any] = {}
    commits: set[str] = set()
    for coin in COINS:
        results = load_reduced(root, coin)
        commits |= {str(r["code_commit"]) for d, r in results.items()}
        coins[coin] = coin_counts(coin, results, carried[coin])
    cells: dict[str, Any] = {}
    for cell in CELLS:
        per_coin = {coin: coins[coin]["cells"][cell] for coin in COINS}
        signals = sum(
            entry[side]["signals"]
            for entry in per_coin.values()
            for side in ("long", "short")
        )
        passing = sum(
            entry[side]["pass_cost"]
            for entry in per_coin.values()
            for side in ("long", "short")
        )
        dates = {d for entry in per_coin.values() for d in entry["pass_cost_dates"]}
        trading = is_trading_cell(passing, len(dates))
        cells[cell] = {
            "signals": signals,
            "pass_cost": passing,
            "pass_cost_dates": len(dates),
            "trading_cell": trading,
            "status": "TRADING_CELL" if trading else "NOT_TRADABLE_BY_COST",
        }
    for entry in coins.values():  # the date lists stay out of the report
        for cell in entry["cells"].values():
            cell["signal_dates"] = len(cell["signal_dates"])
            cell["pass_cost_dates"] = len(cell["pass_cost_dates"])
    trading_cells = [cell for cell, entry in cells.items() if entry["trading_cell"]]
    k = len(trading_cells)
    return {
        "study": rules.STUDY_ID,
        "step": 1,
        "source": "A",
        "coins": list(COINS),
        "outcome_computed": False,
        "statement": "Counts only. No return, regression, trade or equity; nothing"
        " after a signal was read. No sealed-window day was read.",
        "cells": cells,
        "trading_cells": trading_cells,
        "k": k,
        "n": int(S1["n_base"]) + k,
        "test_level": f"{S1['test_level']} / ({S1['n_base']} + {k})",
        "test_level_value": format(level_for(k), "f"),
        "by_coin": coins,
        "readings": list(READINGS),
        "provenance": {
            "go_note": GO_SOURCE,
            "clarification_4": C4_SOURCE,
            "reduce_version": REDUCE_VERSION,
            "code_commit": commit,
            "reduced_by_commits": sorted(commits),
            "one_commit": commits <= {commit},
            "prereg_sha256": rules.PREREG_SHA256,
            "thresholds_sha256": rules.THRESHOLDS_SHA256,
            "clarification_1_sha256": rules.C1_THRESHOLDS_SHA256,
            "clarification_3_sha256": rules.C3_SHA256,
            "step1_constants": STEP1_CONSTANTS,
            "step1_constants_sha256": STEP1_SHA256,
            "step0_report_sha256": STEP0_REPORT_SHA256,
            "manifest_sha256": manifest_sha256(root),
        },
    }


def _table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(str(v) for v in row) + " |" for row in rows]
    return [*lines, ""]


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    coins = report["by_coin"]
    proof = report["provenance"]
    lines = [
        "# futures-orderflow-full-v1, step 1: reduce and counts (source A)",
        "",
        f"Report sha256 `{digest}`. Code commit `{proof['code_commit']}`.",
        "",
        f"**{report['statement']}**",
        "",
        "## Trading cells and k",
        "",
        f"- Trading cells ({report['k']}): "
        f"{', '.join(report['trading_cells']) or 'none'}.",
        f"- k = {report['k']}; N = {report['n']}; test level {report['test_level']}"
        f" = {report['test_level_value']}.",
        "",
    ]
    lines += _table(
        ["Cell", "Signals", "Pass the cost check", "On dates", "Status"],
        (
            [cell, e["signals"], e["pass_cost"], e["pass_cost_dates"], e["status"]]
            for cell, e in report["cells"].items()
        ),
    )
    lines += ["## Valid days per coin and window", ""]
    lines += _table(
        [
            "Coin",
            "Window",
            "Days",
            "Valid",
            "Excluded by rule",
            "Invalid from step 0",
            "Invalid from step 1",
        ],
        (
            [
                coin,
                name,
                w["days"],
                w["valid"],
                w["excluded_by_rule"],
                w["invalid_from_step_0"],
                w["invalid_from_step_1"],
            ]
            for coin, entry in coins.items()
            for name, w in entry["windows"].items()
        ),
    )
    lines += ["## Days failed by the day totals (0.1%)", ""]
    lines += [
        f"- {coin}: {len(entry['days_failed_by_day_totals'])}"
        + (
            f" ({', '.join(entry['days_failed_by_day_totals'])})"
            if entry["days_failed_by_day_totals"]
            else ""
        )
        for coin, entry in coins.items()
    ]
    lines += ["", "## Bars", ""]
    lines += _table(
        [
            "Coin",
            "Timeframe",
            "Window",
            "Bars",
            "Valid",
            "Lost to invalid days",
            "Lost to presence (80%)",
            "Lost to quality (99.5%)",
            "of which size alone / implied price alone / only together",
            "Valid bars with snapshots left out",
            "Snapshots left out",
            "No trade",
        ],
        (
            [
                coin,
                frame,
                name,
                b["bars"],
                b["valid"],
                b["lost_to_invalid_days"],
                b["lost_to_presence"],
                b["lost_to_quality"]["bars"],
                f"{b['lost_to_quality']['size_check_alone_below']} /"
                f" {b['lost_to_quality']['implied_price_alone_below']} /"
                f" {b['lost_to_quality']['only_the_two_together']}",
                b["valid_with_snapshots_left_out"],
                b["snapshots_left_out_of_valid_bars"],
                b["valid_without_a_trade"],
            ]
            for coin, entry in coins.items()
            for frame, found in entry["timeframes"].items()
            for name, b in found["bars"].items()
        ),
    )
    lines += ["## Calibration figures", ""]
    lines += _table(
        ["Coin", "Timeframe", "Score", "n", "Mean", "SD", "p10", "p20", "p80", "p90"],
        (
            [coin, frame, name, "none", "", "", "", "", "", ""]
            if c is None
            else [
                coin,
                frame,
                name,
                c["n"],
                c["mean"],
                c["sd"],
                *(c["percentiles"][str(p)] for p in PERCENTILES),
            ]
            for coin, entry in coins.items()
            for frame, found in entry["timeframes"].items()
            for name, c in found["calibration"].items()
        ),
    )
    lines += ["## Development signals by cell, coin and side", ""]
    lines += _table(
        ["Cell", "Coin", "Side", "Signals", "Pass cost", "Below cost", "No ATR"],
        (
            [
                cell,
                coin,
                side,
                e[side]["signals"],
                e[side]["pass_cost"],
                e[side]["below_cost"],
                e[side]["no_atr"],
            ]
            for cell in report["cells"]
            for coin, entry in coins.items()
            for e in [entry["cells"][cell]]
            for side in ("long", "short")
        ),
    )
    lines += ["## How the text was read", "", *[f"- {t}" for t in report["readings"]]]
    lines += [
        "",
        "## Provenance",
        "",
        f"- Go note: {proof['go_note']}",
        f"- Reduced by commits: {', '.join(proof['reduced_by_commits'])}; every day"
        f" from this commit: {proof['one_commit']}",
        f"- Approved text sha256 `{proof['prereg_sha256']}`; step 1 constants sha256"
        f" `{proof['step1_constants_sha256']}`",
        f"- Step 0 report sha256 `{proof['step0_report_sha256']}`; manifest sha256"
        f" `{proof['manifest_sha256']}`",
        "",
    ]
    return "\n".join(lines)


def write_report(root: Path, commit: str) -> tuple[dict[str, Any], Path, str]:
    report = build_report(root, commit)
    folder = root / "report"
    digest = write_json(folder / "step1.json", report)
    path = folder / f"step1-{digest[:16]}.json"
    (folder / "step1.json").replace(path)
    path.with_suffix(".md").write_text(
        to_markdown(report, digest), "utf-8", newline="\n"
    )
    return report, path, digest


# ---- command line --------------------------------------------------------------------


def add_command(commands: Any) -> None:
    step = commands.add_parser(
        "orderflow-step1",
        help="futures-orderflow-full-v1 step 1: reduce calibration and development"
        " days and count signals (source A; no return, trade or outcome).",
    )
    step.add_argument("--stage", required=True, choices=("reduce", "counts"))
    step.add_argument(
        "--data",
        type=Path,
        help="Full path of the data folder (default:"
        " TRADING_PLATFORM_ORDERFLOW_DATA_DIR, environment or .env): step 0's",
    )
    step.add_argument("--env-file", type=Path, default=Path(".env"))
    chosen = step.add_mutually_exclusive_group()
    chosen.add_argument(
        "--worker",
        type=int,
        choices=range(1, len(WORKERS) + 1),
        help="reduce: 1 BTC+XAU, 2 ETH+DOGE, 3 SOL+XRP, 4 BNB (workload only)",
    )
    chosen.add_argument("--coins", help="reduce: comma-separated coins instead")
    step.add_argument(
        "--max-days", type=int, help="reduce: new days a coin, then stop (to measure)"
    )


def run_reduce(args: argparse.Namespace, root: Path, commit: str) -> int:
    if args.worker:
        coins: Sequence[str] = WORKERS[args.worker - 1]
    elif args.coins:
        coins = rules.coins_of(args.coins)
    else:
        raise Step0Error("--stage reduce needs --worker or --coins")
    if args.max_days is not None and args.max_days < 1:
        raise Step0Error("--max-days must be at least 1")
    for coin in coins:
        if coin not in COINS:
            raise Step0Error(f"NOT_A_STEP1_COIN: {coin} is not usable for source A")
    load_step0(root)  # the reviewed report must be there before any download
    for coin in coins:  # a day reduced by earlier code would be skipped as done
        for day, found in step0.load_results(root, SOURCE, coin).items():
            if found.get("reduce_version") != REDUCE_VERSION:
                raise Step0Error(
                    f"REDUCED_BEFORE_CLARIFICATION_4: {coin} {day} was reduced by"
                    " earlier code; remove the results/S1 folder and reduce again"
                )
    context = jobs.Context(root, Http(), commit)
    for coin in coins:
        days = step1_days(coin)
        for day, result in jobs.run_days(context, SOURCE, coin, days, args.max_days):
            state = "" if result["valid"] else f" {result['reasons']}"
            print(
                f"{SOURCE} {coin} {day}: {result['bytes']} bytes,"
                f" {result['total_seconds']} s{state}",
                flush=True,
            )
        left = sum(
            not jobs.result_path(root, SOURCE, coin, day).exists() for day in days
        )
        print(f"{SOURCE} {coin}: {len(days) - left} of {len(days)} days reduced")
    return 0


def run_command(args: argparse.Namespace) -> int:
    try:
        check()
        commit = code_commit(run_git(Path(__file__).resolve().parent))
        root = data_dir(args.data, args.env_file)
        if args.stage == "reduce":
            return run_reduce(args, root, commit)
        report, path, digest = write_report(root, commit)
    except (Step0Error, ProvenanceError) as exc:
        print(f"stopped (fail closed): {exc}", file=sys.stderr)
        return 2
    for cell, entry in report["cells"].items():
        print(
            f"{cell}: {entry['pass_cost']} signals pass the cost check on"
            f" {entry['pass_cost_dates']} dates: {entry['status']}"
        )
    print(
        f"trading cells: {', '.join(report['trading_cells']) or 'none'};"
        f" k = {report['k']}; test level {report['test_level']}"
    )
    print(f"wrote report/{path.name} and .md in the data folder; sha256 {digest}")
    return 0
