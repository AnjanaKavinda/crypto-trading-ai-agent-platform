"""The stage 1 report of ``l2-free-pilot-v1`` (#516): counts, labels and file facts,
built once every coin-day is done. No price move, no ranking, no conclusion about
trading."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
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
ALL = "all coins"

CoinDayResult = tuple[str, date, Mapping[str, Any], Mapping[str, Any] | None]


def percent(part: int, whole: int) -> str:
    return f"{Decimal(100 * part) / whole:.2f}%" if whole else "n/a"


# ---- labels (section 4 of the text; clarification 2, section 4) -------------------------


def label(
    detector: str,
    runs: tuple[int, int, int],
    good: tuple[Decimal, Decimal],
    gap: int | None,
) -> tuple[str, list[str]]:
    """The rule's label and the words beside it. ``runs``: main, +100, -100 ms."""
    main, *shifted = runs
    if main:
        timing = all(abs(n - main) <= MAX_CHANGE * main for n in shifted)
    else:
        timing = not any(shifted)
    resolution = detector == "A" or (gap is not None and gap <= MAX_GAP_US)
    words = []
    if not any(runs):
        words.append("no events")
    if main < FEW:
        words.append("few events")
    if min(good) < MIN_SHARE:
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
    trades = total(days, "integrity", "trades")
    good = (
        Decimal(total(days, "integrity", "seconds_good")) / seconds,
        Decimal(total(days, "integrity", "trades_good")) / max(trades, 1),
    )
    gaps: Counter[int] = Counter()
    for day in days:
        gaps.update({int(gap): n for gap, n in day["update_gaps_us"].items()})
    gap = nearest_rank(gaps, 50)
    seen = {
        k: total(days, "coverage", k) for k in ("covered", "not_covered", "unknown")
    }
    known = sum(seen.values())  # seconds whose book is known at their start
    incomplete = not known or Decimal(seen["covered"]) / known < MIN_SHARE
    reasons = days[0]["seconds_not_known"]
    found: dict[str, Any] = {
        "coin_days": len(days),
        "good_seconds": percent(total(days, "integrity", "seconds_good"), seconds),
        "good_trades": percent(total(days, "integrity", "trades_good"), trades),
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
        name, words = label(detector, runs, good, gap)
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
    return found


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
                "Good trades",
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
                    f["good_trades"],
                    f["median_update_gap_ms"] or "none",
                    f"{f['snapshots_after_the_first']:,}",
                    " / ".join(f"{n:,}" for n in f["seconds_not_known"].values()),
                    f"{f['snapshots_under_1000_levels']:,}",
                    f["fewest_levels_in_a_snapshot"],
                )
                for coin, year, f in years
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
