"""futures-orderflow-full-v1 step 0: the approved windows, thresholds and labels.

Section 11 of the approved pre-registration (#516, issuecomment-7828959113,
``owner-answer:full-orderflow-prereg``), committed as
``docs/research/data/orderflow-full-v1-prereg.md``. Every threshold is a
constant, never an option. ``check_rules`` refuses to run when a threshold or
the committed text differs from the approved ones.

**Validation only.** No return, score, signal or outcome exists in step 0.

Where the text gives no outcome for a result, the label is ``STOP`` (stop and
report to the reviewer); nothing is chosen here. ``READINGS`` lists how the
text was read where it can be read in more than one way, and ``CANNOT_RUN``
what cannot be run as written. Both are printed in every report.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

STUDY_ID = "futures-orderflow-full-v1"
PREREG_PATH = Path("docs/research/data/orderflow-full-v1-prereg.md")
PREREG_SHA256 = "c05bf2422acd9b0178f57c45056750f9e26da7f300d6a6370cd0b21dba923f46"  # pragma: allowlist secret
THRESHOLDS_SHA256 = "0a4bd31be4851effec7e09680844bc534217ac6f9692d54291f1163596ef2ef2"  # pragma: allowlist secret

THRESHOLDS: dict[str, str] = {
    "checksum_redownloads": "1",
    "files_in_time_order_min": "1",
    "bookdepth_sane_snapshots_min": "0.995",
    "crossed_seconds_max": "0.001",
    "duplicate_rows_max": "0.01",
    "valid_days_pass_min": "0.95",
    "valid_days_limited_min": "0.80",
    "b_volume_tolerance": "0.005",
    "b_volume_minutes_pass_min": "0.99",
    "b_volume_minutes_limited_above": "0.95",
    "price_inside_kline_minutes_min": "0.999",
    "agg_kline_tolerance": "0.001",
    "agg_kline_minutes_min": "0.999",
    "size_median_max": "0.02",
    "size_within": "0.10",
    "size_within_share_min": "0.95",
    "a_invalid_sample_days_max": "0.20",
    "bbo_pass_min": "0.99",
    "bbo_limited_min": "0.95",
    "bbo_fail_coins_drop_source": "2",
    "recorder_days_min": "3",
    "usable_coins_min": "6",
    "step_days_max": "30",
}
T = {name: Decimal(value) for name, value in THRESHOLDS.items()}

XAU = "XAUUSDT"
COINS = (
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "DOGEUSDT",
    "ADAUSDT",
    "LINKUSDT",
    "AVAXUSDT",
    XAU,
)
PAIRS = tuple(COINS[i : i + 2] for i in range(0, 10, 2))  # the five workers
RECORDER_COINS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT")
RECORDER_FROM = date(2026, 12, 10)
VENDOR_START = date(2025, 6, 28)  # source B's stated first futures day

Window = tuple[date, date]
_XAU_WINDOWS: dict[str, Window] = {
    "calibration": (date(2026, 1, 5), date(2026, 3, 31)),
    "development": (date(2026, 4, 1), date(2026, 7, 31)),
    "sealed": (date(2026, 8, 1), date(2026, 11, 30)),
}
_WINDOWS: dict[str, dict[str, Window]] = {
    "A": {
        "calibration": (date(2024, 4, 1), date(2024, 6, 30)),
        "development": (date(2024, 7, 1), date(2025, 6, 30)),
        "sealed": (date(2025, 7, 1), date(2026, 11, 30)),
    },
    "B": {
        "calibration": (date(2025, 7, 1), date(2025, 9, 30)),
        "development": (date(2025, 10, 1), date(2026, 3, 31)),
        "sealed": (date(2026, 4, 1), date(2026, 11, 30)),
    },
}

# bookDepth days of 2025 reported anomalous (prices implied by notional / depth
# far from the mark price): binance/binance-public-data issue 431 (BTCUSDT).
ANOMALY_SOURCE = "https://github.com/binance/binance-public-data/issues/431"
ANOMALY_DAYS = (
    date(2025, 4, 19),
    *(date(2025, 4, 21) + timedelta(days=i) for i in range(29)),
)

# Hours (UTC, inclusive) the vendor lists as missing order books for some
# symbols: https://www.cryptohftdata.com/docs/data-gaps-and-corrections
VENDOR_OUTAGES = (
    ("2026-03-30T15", "2026-04-01T09"),
    ("2026-04-02T16", "2026-04-05T19"),
    ("2026-04-05T23", "2026-04-08T07"),
    ("2026-04-08T14", "2026-04-09T14"),
)

PASS, LIMITED, FAIL = "PASS", "LIMITED", "FAIL"
STOP = "STOP"  # the text gives no outcome, or the check could not be run
INCOMPLETE = "INCOMPLETE"  # days still to be processed
_ORDER = {PASS: 0, LIMITED: 1, STOP: 2, INCOMPLETE: 3, FAIL: 4}

CANNOT_RUN = (
    "Section 11 c) on the 2025 bookDepth anomaly: the reported days"
    f" (2025-04-19 to 2025-05-19, {ANOMALY_SOURCE}) are before source B's first"
    " day (2025-06-28), so B cannot be compared with bookDepth on any of them."
    " They lie in source A's development window, and the sizes-only sanity check"
    " of a) does not test the reported fault (implied prices).",
    "Section 11 c), the +-1% band: the vendor states its book snapshots hold 500"
    " levels a side (100 when many books reset), and levels outside a snapshot"
    " are unknown until they change. B can therefore be low within +-1% because"
    " B is incomplete, while the text then makes the day invalid for source A"
    " and can fail A. The rule is applied as written; judge it with the measured"
    " snapshot depth and the 'B lower' counts beside it.",
)
READINGS = (
    "a) A day is missing when any of its files is missing: for B, any of the 24"
    " hourly order-book files. Sequence gaps alone do not make a day invalid (the"
    " text sets no limit); the share of seconds with a known book is reported.",
    "a) Order for 'timestamps never go backwards': bookDepth in file order;"
    " aggTrades by aggregate id; klines by open time; B in published order, on the"
    " event time of update messages. A backward file makes its day invalid"
    " (Clarification 3; before it, the coin got STOP).",
    "a) B crossed seconds are counted on whole seconds, out of 86,400 a day. Each"
    " B day starts without a book until its first checkpoint or snapshot.",
    "a) Gap causes: 'vendor_listed' overlaps an outage hour the vendor lists;"
    " 're_snapshot' was ended by a new exchange snapshot; the rest 'unexplained'.",
    "b) Minute shares pool all sampled days of a coin; a minute needs both buy and"
    " sell within 0.5%. A missing B hour counts as minutes not matched. Exactly"
    " 95% is not 'above 95%', so it is FAIL.",
    "b) A miss of B's price-inside-kline check alone, or of the trade-count check,"
    " has no outcome in the text: STOP.",
    "c) B's book is read at the whole second of each bookDepth timestamp, summed"
    " outward from B's mid. A far band (2-5%) missed with B higher has no outcome"
    " in the text: information only (Clarification 3; before it, STOP). One day with B lower in a far band gives B LIMITED.",
    "d) 'The recorder passes its own quality check (#706)' is read as: the day's"
    " summary verifies and its USD-M book for the coin has no GAP snapshot."
    " Fewer than 3 such days: STOP.",
    "d) A miss on top-10 size or band totals has no outcome in the text: STOP."
    " A FAIL on best bid and ask for one coin is the worst label and so applies"
    " to B for all coins.",
    "Medians are nearest-rank. Differences are kept in 0.01% steps rounded up,"
    " which leaves every threshold comparison exact.",
)


class Step0Error(RuntimeError):
    """Refused or stopped (fail closed). Never holds a key or a link."""


def thresholds_sha256(values: Mapping[str, str]) -> str:
    text = json.dumps(dict(values), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def check_rules(path: Path = PREREG_PATH) -> None:
    """Refuse when a threshold or the approved text is not the approved one."""
    if thresholds_sha256(THRESHOLDS) != THRESHOLDS_SHA256 or any(
        T.get(name) != Decimal(value) for name, value in THRESHOLDS.items()
    ):
        raise Step0Error("THRESHOLDS_CHANGED: not the approved values")
    if thresholds_sha256(C1_THRESHOLDS) != C1_THRESHOLDS_SHA256 or any(
        C1.get(name) != Decimal(value) for name, value in C1_THRESHOLDS.items()
    ):
        raise Step0Error("THRESHOLDS_CHANGED: not Clarification 1's approved values")
    if (
        thresholds_sha256(C2_CONSTANTS) != C2_SHA256
        or B_SAMPLE_FIRST.isoformat() != C2_CONSTANTS["b_sample_first_day"]
        or str(B_SAMPLE_EVERY) != C2_CONSTANTS["b_sample_every_days"]
    ):
        raise Step0Error("SAMPLE_RULE_CHANGED: not Clarification 2's approved rule")
    if (
        thresholds_sha256(C3_CONSTANTS) != C3_SHA256
        or DAY_TOTALS_TOLERANCE != T["agg_kline_tolerance"]
        or D_MATCHED_BY != "update_id"
        or STUDY_SOURCES != ("A",)
    ):
        raise Step0Error("CLARIFICATION_3_CHANGED: not the approved rules")
    try:
        text = path.read_bytes().replace(b"\r\n", b"\n")
    except OSError:
        raise Step0Error(f"the approved text {path} cannot be read") from None
    if hashlib.sha256(text).hexdigest() != PREREG_SHA256:
        raise Step0Error("PREREG_CHANGED: the committed text is not the approved one")


def days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def windows(source: str, coin: str) -> dict[str, Window]:
    return _XAU_WINDOWS if coin == XAU else _WINDOWS[source]


def window_days(source: str, coin: str) -> list[date]:
    return [d for window in windows(source, coin).values() for d in days(*window)]


def sample_days(coin: str) -> list[date]:
    """The 1st and 15th of each month in source B's windows."""
    return [day for day in window_days("B", coin) if day.day in (1, 15)]


def share(count: int, total: int) -> Decimal:
    return Decimal(count) / Decimal(total) if total else Decimal(0)


def worst(labels: Iterable[str]) -> str:
    return max(labels, key=_ORDER.__getitem__, default=STOP)


def valid_days_label(valid: int, total: int) -> str:
    part = share(valid, total)
    if part >= T["valid_days_pass_min"]:
        return PASS
    return LIMITED if part >= T["valid_days_limited_min"] else FAIL


def b_volume_label(within: int, minutes: int) -> str:
    part = share(within, minutes)
    if part >= T["b_volume_minutes_pass_min"]:
        return PASS
    return LIMITED if part > T["b_volume_minutes_limited_above"] else FAIL


def bbo_label(equal: int, seconds: int) -> str:
    part = share(equal, seconds)
    if part >= T["bbo_pass_min"]:
        return PASS
    return LIMITED if part >= T["bbo_limited_min"] else FAIL


# ---- size differences, kept as counts per 0.01 % step (rounded up) ---------------

Histogram = dict[int, int]
STEP = 10_000  # 0.01 %
CAP = 10 * STEP  # 1000 %; also "the official size is zero but B's is not"


def difference(value: int, reference: int) -> int:
    """|value - reference| / reference in 0.01 % steps, rounded up, capped."""
    if reference <= 0:
        return 0 if value == reference else CAP
    return min(CAP, -(-abs(value - reference) * STEP // reference))


def add(histogram: Histogram, step: int) -> None:
    histogram[step] = histogram.get(step, 0) + 1


def merge(parts: Iterable[Mapping[int | str, int]]) -> Histogram:
    total: Histogram = {}
    for part in parts:
        for step, count in part.items():
            total[int(step)] = total.get(int(step), 0) + count
    return total


def quantile(histogram: Mapping[int, int], fraction: Decimal) -> int | None:
    """Nearest rank."""
    n = sum(histogram.values())
    if n == 0:
        return None
    rank = max(1, int((fraction * n).to_integral_value(rounding="ROUND_CEILING")))
    seen = 0
    for step in sorted(histogram):
        seen += histogram[step]
        if seen >= rank:
            return step
    return None


def sizes_agree(histogram: Mapping[int, int]) -> bool:
    n = sum(histogram.values())
    median = quantile(histogram, Decimal("0.5"))
    if median is None:
        return False
    near = sum(c for step, c in histogram.items() if step <= T["size_within"] * STEP)
    return (
        median <= T["size_median_max"] * STEP
        and share(near, n) >= T["size_within_share_min"]
    )


def describe(histogram: Mapping[int, int]) -> dict[str, str | int | bool | None]:
    n = sum(histogram.values())
    median = quantile(histogram, Decimal("0.5"))
    near = sum(c for step, c in histogram.items() if step <= T["size_within"] * STEP)
    return {
        "n": n,
        "median_difference": None if median is None else str(Decimal(median) / STEP),
        "share_within_10pct": str(round(share(near, n), 6)) if n else None,
        "agrees": sizes_agree(histogram),
    }


def within(value: int, reference: int, tolerance: Decimal) -> bool:
    return abs(value - reference) <= tolerance * reference


def scaled(text: str) -> int:
    """An exact integer of 1e-8 units; anything finer or odd is refused."""
    whole, _, part = text.partition(".")
    part = part.rstrip("0")
    negative = whole.startswith("-")
    digits = whole[1:] if negative else whole
    if not digits.isdigit() or len(part) > 8 or not (part.isdigit() or not part):
        try:  # for example 1e-05
            value = Decimal(text) * 10**8
            exact = int(value)
        except (ArithmeticError, ValueError):
            raise Step0Error(f"not a price or size: {text[:40]!r}") from None
        if value != exact:
            raise Step0Error(f"more than 8 decimals: {text[:40]!r}")
        return exact
    number = int(digits + part.ljust(8, "0"))
    return -number if negative else number


def coins_of(text: str | None) -> Sequence[str]:
    if not text:
        return COINS
    chosen = [c.strip().upper() for c in text.split(",") if c.strip()]
    unknown = [c for c in chosen if c not in COINS]
    if unknown or not chosen:
        raise Step0Error(f"not a study coin: {', '.join(unknown) or '(none)'}")
    return chosen


# ---- Clarification 1 (2026-12-18) ------------------------------------------------
#
# ``claude-note:full-orderflow-clarification-1`` (#516, issuecomment-7831800237),
# approved with part 2g in ``owner-answer:full-orderflow-clarification-1``
# (issuecomment-7831844262) and appended to the committed text. Constants only;
# the agreement thresholds of section 11 c) (median difference at most 2 %, at
# least 95 % within 10 %) and the 20 % rule are the approved ones above.

C1_SOURCE = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7831800237"
)
C1_THRESHOLDS: dict[str, str] = {
    "implied_price_snapshots_min": "0.995",  # 1b
    "day_comparable_timestamps_min": "0.50",  # 2c
    "coin_comparable_days_min": "0.20",  # 2e
    "b2_reach_both_sides": "0.0005",  # 0.05 % of the mid, both sides
    "recorder_day_comparable_timestamps_min": "0.50",  # 2g
    "recorder_counted_days_min": "3",  # 2g
    "recorder_disagree_days_max": "0.20",  # 2g
}
C1_THRESHOLDS_SHA256 = "d74ef369e4a8edd28617091964159eefb3c205e3d11f70b0969a67dcab5c6eb7"  # pragma: allowlist secret
C1 = {name: Decimal(value) for name, value in C1_THRESHOLDS.items()}

# 1a. Source A: every bar of these 31 days is invalid, for all coins.
A_EXCLUDED: Window = (date(2025, 4, 19), date(2025, 5, 19))
A_EXCLUDED_REASON = "excluded by rule (Clarification 1: 2025-04-19 to 2025-05-19)"

NOT_COMPARABLE = "NOT_COMPARABLE"  # 2e: check c) can neither fail nor corroborate A
COMPARABLE = "COMPARABLE"
CORROBORATED, FAILS, CANNOT_RUN_2G = "CORROBORATED", "FAILS", "CANNOT_RUN"  # 2g
LIMITATION = "band depth not cross-checked against a second source"
# Source B's own c) label when no band is comparable on any sampled day
# (owner answer "pr761 reading 3: LIMITED", claude-note:pr761-readings).
B_LIMITATION = "near-price only; far book not cross-checked"
NEAR_BAND_TENTHS = 2  # the 0.2 % band: its implied price is reported, never judged
RECORDER_NOTE = (
    "The recorder's days are in December 2026, after every study window: a pass"
    " shows the archive's band depth is built correctly now, and says nothing"
    " about the 2024-2026 files."
)
C1_ANSWERS = (
    "Both points above are answered by Clarification 1 (2026-12-18): the 2025"
    " days are excluded for source A by rule and the implied price is checked on"
    " every other day; check c) compares only the bands source B's snapshots"
    " cover. See the Clarification 1 section."
)
C1_READINGS = (
    "1a) The excluded days are still read, so the cluster's implied-price share"
    " can be reported; they are in no window's day count for source A and are"
    " listed as invalid.",
    "1b) Checked on the +-1 % to +-5 % bands (the 0.2 % band is not used by the"
    " study). A snapshot passes when all ten bands are present and inside their"
    " band; the minute is the 1m kline that holds the snapshot's time, and a"
    " snapshot without that kline does not pass. Where a 0.2 % band is present"
    " its pass share is reported for information; it changes no label.",
    "2a) A snapshot is a checkpoint or an exchange snapshot; its reach is taken"
    " from its own mid to its farthest level on each side.",
    "2c) A +-1 % timestamp is comparable when both its -1 % and its +1 % band"
    " are. The share is taken over all of the day's bookDepth timestamps, so one"
    " where B's book is not known is not comparable.",
    "2e) Source B's own label for c): with no band comparable on any sampled"
    " day it is LIMITED (near-price only; far book not cross-checked), by the"
    " owner's answer on PR #761's reading 3. Check c) never fails source B.",
    "2g) The recorder's reach is the price range of its last exchange snapshot"
    " (every level inside it is known). Days: recorder days that pass their own"
    " check, in date order (check d)'s days first), until 3 count. The recorder"
    " is the reference; a day agrees when both +-1 % sides meet the thresholds"
    " on their comparable timestamps. It is run for the four recorder coins and"
    " used only where source B is NOT COMPARABLE.",
    "B2) Step 0 computes no score; it reports the share of seconds with a known"
    " book whose latest snapshot reached 0.05 % on both sides.",
)


def a_excluded(day: date) -> bool:
    """1a: the day is invalid for source A by rule."""
    return A_EXCLUDED[0] <= day <= A_EXCLUDED[1]


def implied_price_inside(
    band: int, size: int, notional: int, low: int, high: int
) -> bool:
    """1b: ``notional / size`` lies inside band ``band`` (signed, in percent),
    with the minute's range allowed for. Bid band -k: between low x (1 - k %)
    and high. Ask band +k: between low and high x (1 + k %). Scaled integers."""
    return implied_price_inside_tenths(10 * band, size, notional, low, high)


def implied_price_inside_tenths(
    band: int, size: int, notional: int, low: int, high: int
) -> bool:
    """The same test with the band in tenths of a percent (2 is the 0.2 % band)."""
    if size <= 0 or notional <= 0:
        return False
    price = notional * 10**8  # compared as price x size
    if band < 0:
        return low * (1000 + band) * size <= price * 1000 and price <= high * size
    return low * size <= price and price * 1000 <= high * (1000 + band) * size


def implied_price_passes(passed: int, snapshots: int) -> bool:
    return share(passed, snapshots) >= C1["implied_price_snapshots_min"]


def reach_covers(far: int, twice_mid: int, sign: int, fraction: Decimal) -> bool:
    """2a/2b: the farthest level of a snapshot is at least ``fraction`` of the
    mid away, on the bid (sign -1) or ask (+1) side."""
    if sign < 0:
        return 2 * far <= twice_mid * (1 - fraction)
    return 2 * far >= twice_mid * (1 + fraction)


def reach_steps(far: int, twice_mid: int) -> int:
    """The reach in 0.01 % of the mid, rounded down."""
    return abs(2 * far - twice_mid) * STEP // twice_mid if twice_mid > 0 else 0


def day_counts(comparable: int, timestamps: int) -> bool:
    """2c (and 2g): at least 50 % of the day's +-1 % timestamps are comparable."""
    return timestamps > 0 and (
        share(comparable, timestamps) >= C1["day_comparable_timestamps_min"]
    )


def coin_comparable(counted_days: int, sampled_days: int) -> bool:
    """2e: NOT COMPARABLE with fewer than 20 % of the sampled days comparable."""
    return share(counted_days, sampled_days) >= C1["coin_comparable_days_min"]


def recorder_state(counted_days: int, disagreeing: int) -> str:
    """2g: runs with at least 3 counted days; more than 20 % disagreeing fails."""
    if counted_days < C1["recorder_counted_days_min"]:
        return CANNOT_RUN_2G
    bad = share(disagreeing, counted_days) > C1["recorder_disagree_days_max"]
    return FAILS if bad else CORROBORATED


# ---- Clarification 2 (2026-12-18) ------------------------------------------------
#
# ``claude-note:full-orderflow-clarification-2`` (#516, issuecomment-7836525574),
# approved in ``owner-answer:full-orderflow-clarification-2``
# (issuecomment-7836809598) and appended to the committed text. Source B only:
# step 0 runs check a) on a dated sample; step 1 runs it on every day. Source A,
# every threshold and checks b), c) and d) are unchanged.

C2_SOURCE = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7836525574"
)
C2_CONSTANTS: dict[str, str] = {
    "b_sample_first_day": "2025-07-01",  # 1a: counted from this UTC day
    "b_sample_every_days": "5",  # 1a: every 5th day (each weekday in turn)
}
C2_SHA256 = "b8ecb3a4b82d417b91e83b7904aa1d98f0855ad0ce7990ea957dcf5c15e19875"  # pragma: allowlist secret
B_SAMPLE_FIRST = date(2025, 7, 1)
B_SAMPLE_EVERY = 5
PROVISIONAL = "provisional (sample)"  # 1d: how the report marks PASS and LIMITED
C2_NOTE = (
    "Source B's check a) ran on every 5th UTC day from 2025-07-01. A FAIL is"
    " final. PASS and LIMITED are provisional: step 1 applies the same check and"
    " thresholds to every calibration and development day and writes the final"
    " label before any outcome exists and before the freeze."
)
C2_READINGS = (
    "1a) The sample is the date grid inside each coin's own source B windows"
    " (XAUUSDT: the same dates, in its later windows).",
    "1c) The 1st and 15th of each month are read as well, for checks b) and c)"
    " only: one that is not a sample day does not count towards the label of a).",
    "1d) Source B's outcome is marked provisional whenever it is PASS or LIMITED,"
    " since it rests on the sampled check a). FAIL, STOP and INCOMPLETE are not.",
    "Resume) A source B day finished before the restart is kept: it counts if it"
    " is a sample day or a 1st / 15th, and is otherwise reported as a count only"
    " and used for nothing.",
)


def in_b_sample(day: date) -> bool:
    """1a: every 5th UTC day counted from 2025-07-01."""
    return day >= B_SAMPLE_FIRST and (day - B_SAMPLE_FIRST).days % B_SAMPLE_EVERY == 0


def b_sample_days(coin: str) -> list[date]:
    """The days of source B's windows on which step 0 runs check a)."""
    return [day for day in window_days("B", coin) if in_b_sample(day)]


def b_run_days(coin: str) -> list[date]:
    """Every source B day step 0 reads: the sample for a), and the 1st and
    15th of each month for b) and c) (1c)."""
    return sorted({*b_sample_days(coin), *sample_days(coin)})


def is_provisional(label: str) -> bool:
    """1d: PASS and LIMITED from the sample are provisional; FAIL is final."""
    return label in (PASS, LIMITED)


# ---- Clarification 3 (2026-12-22) ---------------------------------------------------
#
# ``claude-question:full-orderflow-clarification-3`` (#516, issuecomment-7952853426),
# approved as written, with source B option 1, in
# ``owner-answer:full-orderflow-clarification-3`` (issuecomment-7959285689) and
# appended to the committed text. Written after step 0's validation data was
# seen; it says so. No threshold that was missed is changed.

C3_SOURCE = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7952853426"
)
C3_CONSTANTS: dict[str, str] = {
    "day_totals_tolerance": "0.001",  # 2: the already approved 0.1 %
    "d_matched_by": "update_id",  # 3: the same exchange update id, not the second
    "study_sources": "A",  # 6: source B is dropped from this study
}
C3_SHA256 = "5e016db5e90cfb124826e562bd2b8caec2b81e50d4041dcefe367512d7b7e599"  # pragma: allowlist secret
DAY_TOTALS_TOLERANCE = Decimal(C3_CONSTANTS["day_totals_tolerance"])
D_MATCHED_BY = C3_CONSTANTS["d_matched_by"]
STUDY_SOURCES: tuple[str, ...] = tuple(C3_CONSTANTS["study_sources"])
NOT_CHECKED = "NOT_CHECKED"  # 3: a coin with no qualifying recorder day
BACKWARD_DAY = "a) a backward file (Clarification 3: the day is invalid)"
DAY_TOTALS_DAY = "b) day totals of aggTrades against klines (Clarification 3)"
C3_NOTE = (
    "Clarification 3 (2026-12-22, written after step 0's validation data was"
    " seen): a backward file makes its day invalid for that coin and source;"
    " check b)'s minute-level test is withdrawn and replaced by day totals at"
    " 0.1%, run on every day in step 1 before any outcome; check d) matches the"
    " two books at the same exchange update id; check c)'s 1% results stand;"
    " source B is dropped from this study and stays the reference of step 0."
)
C3_READINGS = (
    "1) A day with a backward file is invalid for that coin and source. This"
    " replaces the earlier reading that any backward file gives the coin STOP.",
    "2) The minute-level check of aggTrades against klines sets no label and"
    " makes no day invalid any more; its counts are still shown. A sampled day it"
    " had marked invalid is valid again unless the day-total check fails it. Day"
    " totals: the aggTrades volume against the summed 1m kline volume, and the"
    " same for taker-buy volume, each within 0.1%. Step 0's stored results hold"
    " no day totals, so the check first applies in step 1, on every day of source"
    " A's windows; a day checked by the current code carries it already.",
    "3) Check d) is judged only on comparisons made at the same exchange update"
    " id: day results of that kind, or else diagnostic check 4's (the same"
    " comparison), judged day by day where only each day's summary was kept."
    " Comparisons matched by the second are shown for information. A size"
    " threshold missed gives LIMITED, with the measure named. A coin with no such"
    " day is not checked and sets no label; fewer than 3 days is still STOP. If"
    " no coin is checked, d) has not run and source B is at best LIMITED.",
    "5) A far band (2% to 5%) missed with source B the higher one is recorded for"
    " information and sets no label. The 1% results stand as computed.",
    "6) Source B is dropped from this study: its nine cells are not run in steps"
    " 1 to 4, and its open labels no longer hold the report back. Its use as the"
    " reference of checks c) and d) stands.",
)


def day_totals_agree(
    agg_volume: int, kline_volume: int, agg_taker_buy: int, kline_taker_buy: int
) -> bool:
    """Clarification 3, 2: both day totals within the approved 0.1 %."""
    return within(agg_volume, kline_volume, DAY_TOTALS_TOLERANCE) and within(
        agg_taker_buy, kline_taker_buy, DAY_TOTALS_TOLERANCE
    )


def sources_for_step(step: int) -> tuple[str, ...]:
    """Step 0 validates both sources. From step 1 on only the study's sources
    run: source B's nine cells are not run (Clarification 3, 6)."""
    return ("A", "B") if step == 0 else STUDY_SOURCES


def d_coin_label(days: int, best: str, sizes_missed: Sequence[str]) -> str:
    """Clarification 3, 3: one coin's label for check d)."""
    if days == 0:
        return NOT_CHECKED
    if days < T["recorder_days_min"]:
        return STOP
    return worst([best, LIMITED]) if sizes_missed else best


def d_label(coin_labels: Iterable[str]) -> str:
    """The label of d) for source B: the worst among the coins checked; with
    no coin checked, d) has not run and the label is LIMITED."""
    checked = [label for label in coin_labels if label != NOT_CHECKED]
    return worst(checked) if checked else LIMITED


# ---- worker -> coin assignment ----------------------------------------------------
#
# Which coins a worker reads. It splits the workload and nothing else: every
# result is stored per source, coin and day, and no rule, threshold, day list or
# label reads the assignment. Two workers must never run the same source and
# coin at once; an assignment that names each coin exactly once prevents that.

STEP0_PAIRS = PAIRS  # step 0 keeps the pairs its running pass started on
BALANCED_PAIRS: tuple[tuple[str, ...], ...] = (
    ("BTCUSDT", "AVAXUSDT"),
    ("ETHUSDT", XAU),
    ("SOLUSDT", "DOGEUSDT"),
    ("BNBUSDT", "ADAUSDT"),
    ("XRPUSDT", "LINKUSDT"),
)  # no worker holds both BTC and ETH, the two largest
ASSIGNMENTS = {"step0": STEP0_PAIRS, "balanced": BALANCED_PAIRS}
WORKERS = 5


def default_pairs(step: int) -> tuple[Sequence[str], ...]:
    """Step 0: the pairs its pass runs on. Step 1 onward: the balanced pairs."""
    return STEP0_PAIRS if step == 0 else BALANCED_PAIRS


def worker_pairs(text: str | None, step: int = 0) -> tuple[Sequence[str], ...]:
    """The assignment to use: the step's default, a named one (``step0``,
    ``balanced``) or a custom one such as
    ``BTCUSDT+AVAXUSDT,ETHUSDT+XAUUSDT,SOLUSDT+DOGEUSDT,BNBUSDT+ADAUSDT,XRPUSDT+LINKUSDT``:
    five workers, every study coin exactly once."""
    if not text:
        return default_pairs(step)
    if text.strip().lower() in ASSIGNMENTS:
        return ASSIGNMENTS[text.strip().lower()]
    groups = tuple(
        tuple(coin.strip().upper() for coin in group.split("+") if coin.strip())
        for group in text.split(",")
    )
    named = [coin for group in groups for coin in group]
    if (
        len(groups) != WORKERS
        or any(not group for group in groups)
        or sorted(named) != sorted(COINS)
    ):
        raise Step0Error(
            "--pairs needs five workers that name every study coin exactly once"
            " (or 'step0' or 'balanced')"
        )
    return groups
