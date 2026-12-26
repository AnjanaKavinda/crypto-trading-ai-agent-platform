"""The stage 1 report of ``l2-free-pilot-v1`` (#516): counts, labels and file facts,
built once every coin-day is done. No price move, no ranking, no conclusion about
trading."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from statistics import median
from typing import Any

from trading_platform_api.research.execution_counts import table
from trading_platform_api.research.l2_pilot0 import nearest_rank

LABEL = (
    "PILOT, information only: no verdict, no ledger row, no price move computed;"
    " counts and labels about measurement, not about trading"
)
DETECTORS = ("A", "B", "C")
NAMES = {
    "A": "A absorption",
    "B": "B iceberg-like refill",
    "C": "C spoof-like wall",
}
SIDES = ("ask", "bid")
MIN_SHARE = Decimal("0.95")  # integrity, and the words "near book incomplete"
MAX_CHANGE = Decimal("0.20")  # the timing check
MAX_GAP_US = 250_000
FEW = 30  # clarifications 1 (A7) and 2 (section 4)
SECOND_US = 1_000_000
# Changes 1 and 2: the trade check. Limits are tested on unrounded values.
MIN_MATCH = Decimal("0.90")  # M
MAX_FAR = Decimal("0.05")  # F
MIN_USED = 1_000  # used orders of a day or a coin-year
MATCH_GAP_US = 50_000  # a slower coin-year's exact match is not judged
FLAG_COINS = ("BTCUSDT", "ETHUSDT")  # change 2, section 4
FLAG_YEARS = (2025, 2026)
SLOW = "slow book: exact match not judged"
SLOW_WINDOW = "slow book: the check itself may be the cause"
FEW_ORDERS = "too few orders to check the book"
UNTESTED = "timing untested"
UNVERIFIED = "exact alignment unverified"
ALL = "all coins"

CoinDayResult = tuple[str, date, Mapping[str, Any], Mapping[str, Any] | None]


def percent(part: int, whole: int) -> str:
    return f"{Decimal(100 * part) / whole:.2f}%" if whole else "n/a"


# ---- the trade check (changes 1 and 2) --------------------------------------------------


@dataclass(frozen=True)
class Share:
    """How many, of how many that could be counted."""

    part: int
    whole: int

    def at_least(self, limit: Decimal) -> bool:
        """Not met when there is nothing to count."""
        return self.whole > 0 and self.part >= limit * self.whole

    def at_most(self, limit: Decimal) -> bool:
        return self.whole > 0 and self.part <= limit * self.whole

    def __str__(self) -> str:
        return percent(self.part, self.whole) if self.whole else "not available"


@dataclass(frozen=True)
class TradeFigures:
    """W, M, F and N of one day or of several days added up."""

    window: Share  # W
    match: Share  # M
    match_before: Share  # M against the quote before the order alone, information
    far_100ms: Share  # F
    far_1000ms: Share
    used: Share  # N: used orders, of all orders
    all_rows: Share  # the old figure, information

    def judged(self, gap: int | None) -> bool:
        return gap is not None and gap <= MATCH_GAP_US

    def met(self, gap: int | None) -> bool:
        """The label's trade part (change 1, section 2)."""
        return (
            self.window.at_least(MIN_SHARE)
            and self.far_1000ms.at_most(MAX_FAR)
            and self.used.part >= MIN_USED
            and (self.match.at_least(MIN_MATCH) or not self.judged(gap))
        )

    def words(self, gap: int | None) -> list[str]:
        slow = gap is not None and gap > MATCH_GAP_US
        return [
            words
            for words, apply in (
                (SLOW, slow),
                (SLOW_WINDOW, slow and not self.window.at_least(MIN_SHARE)),
                (FEW_ORDERS, self.used.part < MIN_USED),
            )
            if apply
        ]

    def as_dict(self) -> dict[str, Any]:
        return {
            "W": str(self.window),
            "M": str(self.match),
            "M_against_the_quote_before": str(self.match_before),
            "F_100ms": str(self.far_100ms),
            "F_1000ms": str(self.far_1000ms),
            "used_orders": self.used.part,
            "used_orders_of_all": str(self.used),
            "all_rows_for_information": str(self.all_rows),
        }


def trade_figures(days: Sequence[Mapping[str, Any]]) -> TradeFigures:
    def of(name: str) -> int:
        return total(days, "trade_check", name)

    used = of("used_orders")
    return TradeFigures(
        window=Share(of("window_good"), of("window_rows")),
        match=Share(of("matched"), used),
        match_before=Share(of("matched_before"), used),
        far_100ms=Share(of("far_100ms"), of("rows")),
        far_1000ms=Share(of("far_1000ms"), of("rows")),
        used=Share(used, of("orders")),
        all_rows=Share(
            total(days, "integrity", "trades_good"), total(days, "integrity", "trades")
        ),
    )


# ---- labels (section 4 of the text; clarification 2, section 4) -------------------------


def label(
    detector: str,
    runs: tuple[int, int, int],
    book_met: bool,
    gap: int | None,
) -> tuple[str, list[str]]:
    """The rule's label and the words beside it. ``runs``: main, +100, -100 ms.
    ``book_met``: good seconds and the trade check, as changed."""
    main, *shifted = runs
    if main:
        timing = all(abs(n - main) <= MAX_CHANGE * main for n in shifted)
    else:
        timing = not any(shifted)
    resolution = detector == "A" or (gap is not None and gap <= MAX_GAP_US)
    words = []
    if not any(runs):
        words += ["no events", UNTESTED]
    if main < FEW:
        words.append("few events")
    if not book_met:
        return "NOT_DETECTABLE", words
    return ("RELIABLE" if timing and resolution else "FRAGILE"), words


# ---- adding days up ---------------------------------------------------------------------


def total(days: Iterable[Mapping[str, Any]], *path: str) -> int:
    found = 0
    for day in days:
        value: Any = day
        for name in path:
            value = value[name]
        found += value if isinstance(value, int) else sum(value.values())
    return found


def compare(days: Sequence[Mapping[str, Any]], detector: str) -> dict[str, Any]:
    """Clarification 1, A6 and A7: the full view beside the recorder-like one."""
    full = total(days, "events", detector, "main")
    certain = total(days, "recorder_like", detector, "certain")
    pairs = total(days, "matches", detector, "pairs")
    apart = [us for day in days for us in day["matches"][detector]["apart_us"]]

    def part(count: int, of: int) -> str:
        if not of:
            return "none"
        if of < FEW:
            return "too few to compare"
        return f"{Decimal(count) / of:.3f}"

    return {
        "full": full,
        "recorder_like_certain": certain,
        "recorder_like_possible": total(days, "recorder_like", detector, "possible"),
        "ratio_certain_to_full": part(certain, full),
        "matched_pairs": pairs,
        "share_of_full_matched": part(pairs, full),
        "share_of_recorder_like_matched": part(pairs, certain),
        "pairs_within_1_second": sum(us <= SECOND_US for us in apart),
        "median_seconds_apart": f"{Decimal(median(apart)) / SECOND_US:.3f}"
        if apart
        else "none",
    }


def coin_year(days: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    seconds = total(days, "integrity", "seconds")
    good_seconds = Share(total(days, "integrity", "seconds_good"), seconds)
    trades = trade_figures(days)
    gaps: Counter[int] = Counter()
    for day in days:
        gaps.update({int(gap): n for gap, n in day["update_gaps_us"].items()})
    gap = nearest_rank(gaps, 50)
    seen = {
        k: total(days, "coverage", k) for k in ("covered", "not_covered", "unknown")
    }
    book_met = good_seconds.at_least(MIN_SHARE) and trades.met(gap)
    known = sum(seen.values())  # seconds whose book is known at their start
    incomplete = not known or Decimal(seen["covered"]) / known < MIN_SHARE
    reasons = days[0]["seconds_not_known"]
    found: dict[str, Any] = {
        "coin_days": len(days),
        "good_seconds": str(good_seconds),
        "trade_check": trades.as_dict(),
        "median_update_gap_ms": None if gap is None else f"{Decimal(gap) / 1000:.3f}",
        "coverage": {k: percent(n, known) for k, n in seen.items()},
        "near_book_incomplete": incomplete,
        "seconds_not_known": {k: total(days, "seconds_not_known", k) for k in reasons},
        "snapshots": total(days, "snapshots", "count"),
        "snapshots_after_the_first": total(days, "snapshots", "count") - len(days),
        "snapshots_under_1000_levels": total(days, "snapshots", "under_1000"),
        "fewest_levels_in_a_snapshot": min(
            (
                day["snapshots"]["fewest_levels"]
                for day in days
                if day["snapshots"]["fewest_levels"] is not None
            ),
            default=None,
        ),
        "detectors": {},
    }
    for detector in DETECTORS:
        runs = (
            total(days, "events", detector, "main"),
            total(days, "events", detector, "plus_100ms"),
            total(days, "events", detector, "minus_100ms"),
        )
        name, words = label(detector, runs, book_met, gap)
        words += trades.words(gap)
        if incomplete and detector != "B":
            words.append("near book incomplete")
        per_day = {
            side: [day["events"][detector]["main"][side] for day in days]
            for side in SIDES
        }
        found["detectors"][detector] = {
            "main": runs[0],
            "plus_100ms": runs[1],
            "minus_100ms": runs[2],
            "label": name,
            "words": words,
            "per_coin_day": {
                side: {
                    "median": f"{Decimal(median(counts)):.1f}",
                    "smallest": min(counts),
                    "largest": max(counts),
                }
                for side, counts in per_day.items()
            },
        }
        if detector != "B":  # detector B has no large level to vary
            found["detectors"][detector]["at_5x"] = total(
                days, "events", detector, "large_5x"
            )
            found["detectors"][detector]["at_20x"] = total(
                days, "events", detector, "large_20x"
            )
    found["overlap"] = {
        name: total(days, "overlap", name)
        for name in ("A_events_with_a_B_event", "B_events_with_an_A_event")
    }
    found["recorder_like"] = {d: compare(days, d) for d in ("B", "C")}
    main = total(days, "events", "B", "main")
    found["detector_b_shifted"] = {}
    for run in ("plus_100ms", "minus_100ms"):
        pairs = total(days, "shifted_pairs", run)
        found["detector_b_shifted"][run] = {
            "share_of_main_with_a_partner": str(Share(pairs, main)),
            "share_of_shifted_with_a_partner": str(
                Share(pairs, total(days, "events", "B", run))
            ),
        }
    return found


def flags(done: Sequence[CoinDayResult], years: Mapping[str, Any]) -> dict[str, Any]:
    """Change 2, section 4. They change no figure, no label and no choice of days."""
    days, slow = [], []
    for coin, day, _, counts in done:
        if coin in FLAG_COINS and day.year in FLAG_YEARS and counts is not None:
            far = trade_figures([counts]).far_100ms
            if not far.at_most(MAX_FAR):  # also when there is nothing to count
                days.append({"coin": coin, "day": day.isoformat(), "F_100ms": str(far)})
    for coin in FLAG_COINS:
        for year in FLAG_YEARS:
            found = years.get(coin, {}).get(str(year))
            gap = found and found["median_update_gap_ms"]
            if gap is not None and Decimal(gap) * 1000 > MATCH_GAP_US:
                slow.append({"coin": coin, "year": year, "words": UNVERIFIED})
    return {"days": days, "coin_years": slow}


def size_and_time(timings: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    days = len(timings)
    sums = {
        name: sum(Decimal(str(t[name])) for t in timings)
        for name in (
            "compressed_bytes",
            "uncompressed_bytes",
            "download_seconds",
            "processing_seconds",
        )
    }
    return {
        "coin_days": days,
        "compressed_gb": f"{sums['compressed_bytes'] / 10**9:.2f}",
        "uncompressed_gb": f"{sums['uncompressed_bytes'] / 10**9:.2f}",
        "rows": sum(sum(t["rows"].values()) for t in timings),
        "download_hours": f"{sums['download_seconds'] / 3600:.2f}",
        "processing_hours": f"{sums['processing_seconds'] / 3600:.2f}",
        "peak_memory_mb": max(
            (t["process_peak_memory_bytes"] or 0) // 10**6 for t in timings
        ),
        # Section 7: what a full year of every day would need, at this year's average.
        "full_year": {
            "compressed_gb": f"{sums['compressed_bytes'] / days * 365 / 10**9:.0f}",
            "days_of_work": f"{(sums['download_seconds'] + sums['processing_seconds']) / days * 365 / 86_400:.1f}",
        },
    }


def build_report(
    results: Sequence[CoinDayResult],
    plans: Mapping[str, Any],
    projection: Mapping[str, Any],
    facts: Mapping[str, Any],
) -> dict[str, Any]:
    done = [(c, d, t, n) for c, d, t, n in results if n is not None]
    coins = [coin for coin in plans if any(c == coin for c, *_ in done)]
    years: dict[str, dict[str, Any]] = {}
    size: dict[str, dict[str, Any]] = {}
    for coin in coins:
        years[coin], size[coin] = {}, {}
        for year in sorted({d.year for c, d, *_ in done if c == coin}):
            chosen = [r for r in done if r[0] == coin and r[1].year == year]
            years[coin][str(year)] = coin_year([r[3] for r in chosen])
            size[coin][str(year)] = size_and_time([r[2] for r in chosen])
    all_years = sorted({d.year for _, d, *_ in done})
    together = {
        str(year): [n for _, d, _, n in done if d.year == year] for year in all_years
    } | {"all years": [n for *_, n in done]}
    mids = sorted(f"{c}-{d.isoformat()} {t['mids_sha256']}" for c, d, t, _ in done)
    return {
        **facts,
        "label": LABEL,
        "projection": dict(projection),
        "coin_days_done": len(done),
        "missing": [
            {"coin": c, "day": d.isoformat(), "status": t["missing"]}
            for c, d, t, n in results
            if n is None
        ],
        "offered": {
            coin: {
                "first_day": plan.first_day.isoformat() if plan.first_day else None,
                "not_offered": [
                    {"day": day.isoformat(), "status": status}
                    for day, status in plan.not_offered
                ],
            }
            for coin, plan in plans.items()
        },
        "coins": years,
        "flags": flags(done, years),
        "recorder_like_all_coins": {
            year: {d: compare(days, d) for d in ("B", "C")}
            for year, days in together.items()
        },
        "size_and_time": size,
        "saved_mids": {
            "files": len(mids),
            "sha256_of_their_hashes": hashlib.sha256(
                "\n".join(mids).encode()
            ).hexdigest(),
            "events_without_a_comparison_second": total(
                [n for *_, n in done], "saved_mids", "without_a_comparison_second"
            ),
        },
        "typical_size_checks": total([n for *_, n in done], "checks", "typical_size"),
        "events_derived_twice": total([n for *_, n in done], "checks", "events"),
    }


# ---- markdown ---------------------------------------------------------------------------


def rows_of(report: Mapping[str, Any]) -> list[tuple[str, str, Mapping[str, Any]]]:
    return [
        (coin, year, found)
        for coin, years in report["coins"].items()
        for year, found in years.items()
    ]


def comparison_rows(name: str, year: str, found: Mapping[str, Any]) -> list[list[Any]]:
    return [
        [
            NAMES[detector],
            name,
            year,
            f"{c['full']:,}",
            f"{c['recorder_like_certain']:,}",
            f"{c['recorder_like_possible']:,}" if detector == "B" else "same rule",
            c["ratio_certain_to_full"],
            f"{c['matched_pairs']:,}",
            c["share_of_full_matched"],
            c["share_of_recorder_like_matched"],
            f"{c['pairs_within_1_second']:,}",
            c["median_seconds_apart"],
        ]
        for detector, c in found.items()
    ]


def beside(found: Mapping[str, Any]) -> str:
    t = found["trade_check"]
    return " / ".join(
        (
            t["W"],
            t["M"],
            t["F_1000ms"],
            t["F_100ms"],
            f"{t['used_orders']:,} ({t['used_orders_of_all']})",
            found["median_update_gap_ms"] or "none",
        )
    )


def flag_lines(found: Mapping[str, Any]) -> list[str]:
    lines = [
        f"- {f['coin']} {f['day']}: F at 100 ms is {f['F_100ms']}"
        for f in found["days"]
    ] + [f"- {f['coin']} {f['year']}: {f['words']}" for f in found["coin_years"]]
    return lines or ["- None."]


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    years = rows_of(report)
    mids = report["saved_mids"]
    lines = [
        f"# {report['study']}: stage 1",
        "",
        f"_{report['label']}_",
        "",
        f"{report['coin_days_done']:,} coin-days done, {len(report['missing'])} "
        f"missing. Plan: {report['plan']}. Owner's yes to the run: "
        f"{report['run_approval']}.",
        "",
        '"Iceberg-like" and "spoof-like" describe a pattern in the totals at a price; '
        "they say nothing about anyone's intent.",
        "",
        "## Question 1: can they be detected? Labels per detector, coin and year",
        "",
        *table(
            (
                "Detector",
                "Coin",
                "Year",
                "Days",
                "Main",
                "+100 ms",
                "-100 ms",
                "Label",
                "Words",
                "Trade check: W / M / F 1,000 ms / F 100 ms / used orders (of all)"
                " / median gap ms",
                "Near book covered / not / unknown",
            ),
            [
                (
                    NAMES[detector],
                    coin,
                    year,
                    found["coin_days"],
                    f"{d['main']:,}",
                    f"{d['plus_100ms']:,}",
                    f"{d['minus_100ms']:,}",
                    d["label"],
                    "; ".join(d["words"]) or "-",
                    beside(found),
                    "-" if detector == "B" else " / ".join(found["coverage"].values()),
                )
                for detector in DETECTORS
                for coin, year, found in years
                for d in (found["detectors"][detector],)
            ],
        ),
        "Near-book shares are over the seconds whose book is known at their start. "
        "Detector B looks at every stretch of up to 60 seconds, which is the more "
        "generous reading of its text.",
        "",
        "### What the labels rest on",
        "",
        *table(
            (
                "Coin",
                "Year",
                "Good seconds",
                "M against the quote before, for information",
                "Old share on all raw rows, for information",
                "Median update gap ms",
                "Snapshots after the first",
                "Seconds not known: before the first / before a later one / after the end",
                "Snapshots under 1,000 levels",
                "Fewest levels",
            ),
            [
                (
                    coin,
                    year,
                    f["good_seconds"],
                    f["trade_check"]["M_against_the_quote_before"],
                    f["trade_check"]["all_rows_for_information"],
                    f["median_update_gap_ms"] or "none",
                    f"{f['snapshots_after_the_first']:,}",
                    " / ".join(f"{n:,}" for n in f["seconds_not_known"].values()),
                    f"{f['snapshots_under_1000_levels']:,}",
                    f["fewest_levels_in_a_snapshot"],
                )
                for coin, year, f in years
            ],
        ),
        "### Flags on BTCUSDT and ETHUSDT in 2025 and 2026",
        "",
        "A flagged day stays in every figure. No positive decision until each flag is "
        "explained (change 2, section 4).",
        "",
        *flag_lines(report["flags"]),
        "",
        "### Detector B with the trades shifted, event by event",
        "",
        "Same coin, day, side and price, at most 1 second apart, one to one. "
        "Descriptive only: no label uses it.",
        "",
        *table(
            (
                "Coin",
                "Year",
                "+100 ms: main with a partner",
                "+100 ms: shifted with a partner",
                "-100 ms: main with a partner",
                "-100 ms: shifted with a partner",
            ),
            [
                (
                    coin,
                    year,
                    *(
                        share
                        for run in found["detector_b_shifted"].values()
                        for share in run.values()
                    ),
                )
                for coin, year, found in years
            ],
        ),
        "## Question 2: how often, per coin-day",
        "",
        *table(
            (
                "Detector",
                "Coin",
                "Year",
                "Ask: median (smallest to largest)",
                "Bid: median (smallest to largest)",
            ),
            [
                (
                    NAMES[detector],
                    coin,
                    year,
                    *(
                        f"{s['median']} ({s['smallest']:,} to {s['largest']:,})"
                        for s in found["detectors"][detector]["per_coin_day"].values()
                    ),
                )
                for detector in DETECTORS
                for coin, year, found in years
            ],
        ),
        "### The large-level multiple: counts only",
        "",
        *table(
            ("Detector", "Coin", "Year", "5x", "10x (main)", "20x"),
            [
                (
                    NAMES[detector],
                    coin,
                    year,
                    f"{d['at_5x']:,}",
                    f"{d['main']:,}",
                    f"{d['at_20x']:,}",
                )
                for detector in ("A", "C")
                for coin, year, found in years
                for d in (found["detectors"][detector],)
            ],
        ),
        "### Events of A and B together",
        "",
        "Same coin, side and price, at most 60 seconds apart.",
        "",
        *table(
            (
                "Coin",
                "Year",
                "A events with such a B event",
                "B events with such an A event",
            ),
            [
                (coin, year, *(f"{n:,}" for n in found["overlap"].values()))
                for coin, year, found in years
            ],
        ),
        "## As our recorder would see them: counts only",
        "",
        *table(
            (
                "Detector",
                "Coin",
                "Year",
                "Full view",
                "Recorder-like, certain",
                "Recorder-like, possible",
                "Certain to full",
                "Matched",
                "Share of full matched",
                "Share of recorder-like matched",
                "Within 1 s",
                "Median s apart",
            ),
            [
                *(
                    row
                    for coin, year, found in years
                    for row in comparison_rows(coin, year, found["recorder_like"])
                ),
                *(
                    row
                    for year, found in report["recorder_like_all_coins"].items()
                    for row in comparison_rows(ALL, year, found)
                ),
            ],
        ),
        "No label, threshold or guide uses this table.",
        "",
        "## Question 4: size and time",
        "",
        *table(
            (
                "Coin",
                "Year",
                "Days",
                "Compressed GB",
                "Uncompressed GB",
                "Rows",
                "Download h",
                "Processing h",
                "Peak memory MB",
                "Every day of a year: GB",
                "Every day of a year: days of work",
            ),
            [
                (
                    coin,
                    year,
                    s["coin_days"],
                    s["compressed_gb"],
                    s["uncompressed_gb"],
                    f"{s['rows']:,}",
                    s["download_hours"],
                    s["processing_hours"],
                    f"{s['peak_memory_mb']:,}",
                    s["full_year"]["compressed_gb"],
                    s["full_year"]["days_of_work"],
                )
                for coin, found in report["size_and_time"].items()
                for year, s in found.items()
            ],
        ),
        "## Days",
        "",
        *table(
            ("Coin", "First day", "Not offered before it"),
            [
                (coin, o["first_day"] or "none", len(o["not_offered"]))
                for coin, o in report["offered"].items()
            ],
        ),
        *(
            f"- Missing: {m['coin']} {m['day']}, status {m['status']}"
            for m in report["missing"]
        ),
        *(f"- Looked at and accepted: {day}" for day in report["accepted_days"]),
        "",
        "## Saved for stage 2, not read",
        "",
        f"{mids['files']:,} files of mids exist on the PC. sha256 over the list of "
        f"their hashes: `{mids['sha256_of_their_hashes']}`. "
        f"{mids['events_without_a_comparison_second']:,} events have no comparison "
        "second. Nobody opens these files before the owner's yes to stage 2.",
        "",
        "## Checks",
        "",
        f"- Every event was worked out twice: {report['events_derived_twice']:,}. The "
        f"typical size was checked the plain way {report['typical_size_checks']:,} "
        "times. No difference (a difference stops the run).",
        "- BTCUSDT 2026-10-01 was processed twice with the same files as a result.",
        "- Sizes were read a second time by a simple reader on both timed coin-days: "
        "pass.",
        *(
            f"- Price alignment unresolved on {a['coin_day']} (M under 90%); continued "
            f"by the owner's choice: {a['choice']}. The value stays in the figures."
            for a in report["alignment_accepted"]
        ),
        *(
            f"- Text `{name}`: sha256 `{sha}`"
            for name, sha in report["texts_sha256"].items()
        ),
        f"- Code commit: `{report['code_commit']}`",
        f"- Report json sha256: `{digest}`",
        "",
        "Data: Tardis.dev, free first-of-month files.",
        "",
    ]
    return "\n".join(lines)
