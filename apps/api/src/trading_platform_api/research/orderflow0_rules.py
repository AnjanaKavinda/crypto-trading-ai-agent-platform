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
PREREG_SHA256 = "12465a6a7281463cf10e44a3e1bb9871c2cab9091ed40689615044529ce7d839"  # pragma: allowlist secret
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
    " event time of update messages. Any backward file gives the coin STOP.",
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
    " in the text: STOP. One day with B lower in a far band gives B LIMITED.",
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
