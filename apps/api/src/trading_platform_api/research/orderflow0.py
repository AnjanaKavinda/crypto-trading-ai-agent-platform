"""futures-orderflow-full-v1 step 0: coverage, run and report (#516).

``research orderflow-step0 --stage coverage|run|report``. Data validation only,
per ``claude-note:full-orderflow-step0-build``: no return, score, signal or
outcome. Rules in ``orderflow0_rules``, jobs in ``orderflow0_jobs``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.recorder.archive import archive_dir
from trading_platform_api.recorder.pull import default_dest
from trading_platform_api.research import orderflow0_jobs as jobs
from trading_platform_api.research import orderflow0_rules as rules
from trading_platform_api.research.orderflow0_rules import (
    FAIL,
    INCOMPLETE,
    LIMITED,
    PASS,
    STOP,
    Step0Error,
    T,
    share,
)
from trading_platform_api.research.orderflow0_sources import (
    Http,
    Vendor,
    archive_listing,
    check_space,
    data_dir,
    file_sha256,
    open_vendor,
    write_json,
)
from trading_platform_api.research.provenance import (
    ProvenanceError,
    code_commit,
    run_git,
)

DROPPED = "NOT_COVERED"
Results = dict[date, dict[str, Any]]


# ---- coverage ----------------------------------------------------------------------


def first_vendor_day(vendor: Vendor, coin: str) -> str | None:
    """The first day with a noon order-book file, asked day by day."""
    for day in rules.days(rules.VENDOR_START, rules.windows("B", coin)["sealed"][1]):
        if vendor.has("orderbook", coin, day, 12):
            return day.isoformat()
    return None


def run_coverage(
    root: Path, http: Http, vendor: Vendor, licence: str, now: datetime
) -> dict[str, Any]:
    listed = set(vendor.symbols())
    coins: dict[str, Any] = {}
    for coin in rules.COINS:
        coins[coin] = {
            "bookDepth": archive_listing(http, "bookDepth", coin),
            "metrics": archive_listing(http, "metrics", coin),
            "b_listed": coin in listed,
            "b_first_day": first_vendor_day(vendor, coin) if coin in listed else None,
        }
    document = {
        "study": rules.STUDY_ID,
        "asked_at": now.isoformat(timespec="seconds"),
        "source_b_licence": licence,
        "coins": coins,
    }
    write_json(root / "coverage.json", document)
    return document


def read_coverage(root: Path) -> dict[str, Any]:
    try:
        document: dict[str, Any] = json.loads(
            (root / "coverage.json").read_text("utf-8")
        )
        covered = {coin: document["coins"][coin] for coin in rules.COINS}
    except (OSError, ValueError, KeyError, TypeError):
        raise Step0Error("NO_COVERAGE: run --stage coverage first") from None
    document["coins"] = covered
    return document


def covers(coverage: Mapping[str, Any], source: str, coin: str) -> bool:
    entry = coverage["coins"][coin]
    if source == "A":
        return entry["bookDepth"]["first"] is not None
    return entry["b_first_day"] is not None


# ---- labels -------------------------------------------------------------------------


def load_results(root: Path, source: str, coin: str) -> Results:
    folder = root / "results" / source / coin
    found: Results = {}
    for path in sorted(folder.glob("*.json")):
        found[date.fromisoformat(path.stem)] = json.loads(path.read_text("utf-8"))
    return found


def _total(results: Iterable[Mapping[str, Any]], name: str) -> int:
    return sum(int(result[name]) for result in results)


def _counts(parts: Iterable[Mapping[str, int]]) -> dict[str, int]:
    total: dict[str, int] = {}
    for part in parts:
        for name, count in part.items():
            total[name] = total.get(name, 0) + count
    return total


def invalid_days(a: Results, b: Results) -> tuple[dict[date, str], dict[date, str]]:
    """Days invalid for A and for B, with the first reason, over checks a) to c).

    Clarification 3: a day with a backward file is invalid for that coin and
    source. The minute-level check of aggTrades against klines makes no day
    invalid any more; a day whose result carries day totals is invalid when
    they are outside 0.1 % (step 0's stored results carry none: step 1 applies
    the day totals to every day)."""
    for_a = {d: "a) " + ", ".join(r["reasons"]) for d, r in a.items() if not r["valid"]}
    for_b = {d: "a) " + ", ".join(r["reasons"]) for d, r in b.items() if not r["valid"]}
    for found, invalid in ((a, for_a), (b, for_b)):
        for day, result in found.items():
            if result["backward_files"]:
                invalid.setdefault(day, rules.BACKWARD_DAY)
    for day, result in a.items():
        totals = (result["agg_kline"] or {}).get("day_totals")
        if totals is not None and not totals["passes"]:
            for_a.setdefault(day, rules.DAY_TOTALS_DAY)
    for day, result in b.items():
        # Clarification 1, 2d: only on a comparable day, and only when B passed a).
        bands = result.get("bands_c1")
        if (
            bands
            and bands["day_counts"]
            and not bands["one_percent_agrees"]
            and result["valid"]
        ):
            for_a.setdefault(day, "c) the 1% band disagrees on a comparable day")
    return for_a, for_b


def window_table(
    source: str, coin: str, results: Results, invalid: Mapping[date, str]
) -> tuple[dict[str, Any], str]:
    table, labels = {}, []
    for name, (first, last) in rules.windows(source, coin).items():
        days = rules.days(first, last)
        excluded = sum(rules.a_excluded(day) for day in days) if source == "A" else 0
        if excluded:  # Clarification 1a
            days = [day for day in days if not rules.a_excluded(day)]
        window = len(days)
        if source == "B":  # Clarification 2, 1a and 1d: the sample days only
            days = [day for day in days if rules.in_b_sample(day)]
        done = [day for day in days if day in results]
        valid = sum(day not in invalid for day in done)
        complete = len(done) == len(days)
        label = rules.valid_days_label(valid, len(days)) if complete else INCOMPLETE
        labels.append(label)
        table[name] = {
            "days": len(days),
            "processed": len(done),
            "valid": valid,
            "label": label,
            "excluded_by_rule": excluded,
        }
        if source == "B":
            table[name] |= {
                "window_days": window,
                "provisional": rules.is_provisional(label),
            }
    return table, rules.worst(labels)


def cross_source(coin: str, b: Results) -> dict[str, Any]:
    """Section 11 c) for one coin: what it means for A and for B."""
    sampled = rules.sample_days(coin)
    found = {d: b[d]["bands"] for d in sampled if d in b and b[d]["bands"]}
    compared = {d: bands for d, bands in found.items() if bands["compared"]}
    disagree = [d for d, bands in compared.items() if not bands["one_percent_agrees"]]
    for_a = [d for d in disagree if b[d]["valid"]]
    incomplete = any(day not in b for day in sampled)
    if incomplete:
        label_a = label_b = INCOMPLETE
    elif not compared:
        label_a = label_b = STOP
    else:
        bad = share(len(for_a), len(compared)) > T["a_invalid_sample_days_max"]
        label_a = FAIL if bad else PASS
        label_b = PASS
        if any(bands["far_missed_b_lower"] for bands in compared.values()):
            label_b = LIMITED
        if any(bands["far_missed_other"] for bands in compared.values()):
            label_b = STOP
    bands_table = {}
    for band in (f"{sign}{size}" for size in jobs.BANDS for sign in ("-", "")):
        merged = rules.merge(
            bands["differences"].get(band, {}) for bands in compared.values()
        )
        bands_table[f"{band}%"] = {
            **rules.describe(merged),
            "b_lower": sum(x["b_lower"].get(band, 0) for x in compared.values()),
        }
    return {
        "sampled_days": len(sampled),
        "compared_days": len(compared),
        "not_compared": [
            d.isoformat() for d in sampled if d in b and d not in compared
        ],
        "one_percent_disagrees": [d.isoformat() for d in disagree],
        "one_percent_disagrees_b_lower": sum(
            bool(compared[d]["one_percent_missed_b_lower"]) for d in disagree
        ),
        "invalid_for_a": [d.isoformat() for d in for_a],
        "bands": bands_table,
        "label_a": label_a,
        "label_b": label_b,
    }


def official_trades(coin: str, b: Results) -> dict[str, Any]:
    """Section 11 b) for source B."""
    sampled = rules.sample_days(coin)
    found = [b[d]["trades"] for d in sampled if d in b and b[d]["trades"]]
    minutes = _total(found, "minutes")
    both, inside = _total(found, "both_agree"), _total(found, "price_inside")
    streams = sorted({trades["stream"] for trades in found})
    counted = [trades for trades in found if trades["count_agrees"] is not None]
    counts = _total(counted, "count_agrees")
    reasons = []
    if any(day not in b for day in sampled):
        label = INCOMPLETE
    elif not found:
        label = STOP
        reasons.append("no sampled day could be compared")
    else:
        label = rules.b_volume_label(both, minutes)
        if share(inside, minutes) < T["price_inside_kline_minutes_min"]:
            label = rules.worst([label, STOP])
            reasons.append("B trade prices outside the kline range")
        if counted and (
            share(counts, _total(counted, "minutes")) < T["b_volume_minutes_pass_min"]
        ):
            label = rules.worst([label, STOP])
            reasons.append("trade counts differ")
        if "unknown" in streams:
            label = rules.worst([label, STOP])
            reasons.append("the trade stream's type could not be told")
    return {
        "sampled_days": len(sampled),
        "compared_days": len(found),
        "minutes": minutes,
        "buy_agrees": _total(found, "buy_agrees"),
        "sell_agrees": _total(found, "sell_agrees"),
        "both_agree": both,
        "price_inside": inside,
        "stream": streams,
        "count_agrees": counts if counted else None,
        "hours_missing": _total(found, "missing_files"),
        "duplicate_rows": _total(found, "duplicate_rows"),
        "label": label,
        "reasons": reasons,
    }


D_SIZES = ("top10 bid", "top10 ask", "band bid", "band ask")
CHECK_4 = Path("report") / "diagnostics" / "check4-recorder-same-update-id.json"


def same_id_days(root: Path, coin: str) -> tuple[list[dict[str, Any]], str, int]:
    """Clarification 3, 3: the coin's comparisons made at the same exchange
    update id, one entry a day. Day results of that kind come first; without
    any, diagnostic check 4's days (the same comparison, on the days it read).
    Also: where they came from, and how many day results were matched by the
    second (the withdrawn way; shown, never judged)."""
    results = load_results(root, "D", coin)
    by_id = {
        day: r
        for day, r in results.items()
        if r.get("matched_by") == rules.D_MATCHED_BY
    }
    by_second = len(results) - len(by_id)
    if by_id:
        days = [
            {
                "day": day.isoformat(),
                "best_equal": r["best_equal"],
                "best_compared": r["best_compared"],
                "histograms": {n: r["differences"].get(n, {}) for n in D_SIZES},
            }
            for day, r in sorted(by_id.items())
        ]
        return days, "step 0 day results", by_second
    path = root / CHECK_4
    if not path.is_file():
        return [], "none", by_second
    try:
        found = json.loads(path.read_text("utf-8"))["days"]
        days = []
        for entry in found:
            if entry["coin"] != coin or not entry["compared"]:
                continue
            best = entry["identical"]["best"]
            day: dict[str, Any] = {
                "day": entry["day"],
                "best_equal": best["equal"],
                "best_compared": best["compared"],
            }
            if "histograms" in entry:
                day["histograms"] = {
                    n: entry["histograms"].get(f"{n} sum", {}) for n in D_SIZES
                }
            else:  # an earlier check 4 kept each day's summary only
                day["agrees"] = {
                    n: bool(entry["size_differences"][f"{n} sum"]["agrees"])
                    for n in D_SIZES
                }
                day["summary"] = {
                    n: entry["size_differences"][f"{n} sum"] for n in D_SIZES
                }
            days.append(day)
    except (ValueError, KeyError, TypeError) as exc:
        raise Step0Error(f"diagnostic check 4's result cannot be read: {exc}") from None
    return days, "diagnostic check 4", by_second


def ground_truth(root: Path) -> dict[str, Any]:
    """Section 11 d) as Clarification 3 sets it: per coin, at the same
    exchange update id, and the label that applies to B for all coins."""
    coins: dict[str, Any] = {}
    for coin in rules.RECORDER_COINS:
        days, origin, by_second = same_id_days(root, coin)
        compared = sum(day["best_compared"] for day in days)
        equal = sum(day["best_equal"] for day in days)
        pooled = all("histograms" in day for day in days)
        if pooled:
            merged = {
                n: rules.merge(day["histograms"][n] for day in days) for n in D_SIZES
            }
            missed = [n for n, h in merged.items() if not rules.sizes_agree(h)]
            sizes: dict[str, Any] = {n: rules.describe(h) for n, h in merged.items()}
        else:  # judged day by day: every day must meet the size thresholds
            missed = [
                n
                for n in D_SIZES
                if not all(
                    day["agrees"][n]
                    if "agrees" in day
                    else rules.sizes_agree(rules.merge([day["histograms"][n]]))
                    for day in days
                )
            ]
            sizes = {
                n: {
                    "by_day": {
                        day["day"]: day["summary"][n]
                        if "summary" in day
                        else rules.describe(rules.merge([day["histograms"][n]]))
                        for day in days
                    },
                    "agrees": n not in missed,
                }
                for n in D_SIZES
            }
        best = rules.bbo_label(equal, compared) if compared else STOP
        label = rules.d_coin_label(len(days), best, missed)
        reasons = []
        if label == rules.NOT_CHECKED:
            reasons.append("no recorder day compared at the same update id")
        elif len(days) < T["recorder_days_min"]:
            reasons.append(f"{len(days)} recorder days, 3 needed")
        elif missed:
            reasons.append("sizes differ (LIMITED): " + ", ".join(missed))
        coins[coin] = {
            "days": [day["day"] for day in days],
            "matched_by": rules.D_MATCHED_BY,
            "from": origin,
            "compared": compared,
            "best_equal": equal,
            "best_label": best if days else rules.NOT_CHECKED,
            "sizes": sizes,
            "sizes_pooled_over_days": pooled,
            "days_matched_by_the_second_not_judged": by_second,
            "label": label,
            "reasons": reasons,
        }
    failed = sum(entry["best_label"] == FAIL for entry in coins.values())
    checked = [c for c, entry in coins.items() if entry["label"] != rules.NOT_CHECKED]
    return {
        "coins": coins,
        "checked_coins": checked,
        "has_run": bool(checked),
        "drops_source_b": failed >= T["bbo_fail_coins_drop_source"],
        "label": rules.d_label(entry["label"] for entry in coins.values()),
    }


# ---- Clarification 1 (2026-12-18) -----------------------------------------------------


def _reach(histogram: Mapping[int, int]) -> dict[str, Any]:
    """The reach in percent of the mid: 5th percentile and median (2f)."""
    if not histogram:
        return {"n": 0, "p5_percent": None, "median_percent": None}
    percent = Decimal(1) / (rules.STEP // 100)
    return {
        "n": sum(histogram.values()),
        "p5_percent": str((rules.quantile(histogram, Decimal("0.05")) or 0) * percent),
        "median_percent": str(
            (rules.quantile(histogram, Decimal("0.5")) or 0) * percent
        ),
    }


def implied_prices(coin: str, a: Results) -> dict[str, Any]:
    """1b: the pass share per month, and separately for the excluded cluster."""
    months: dict[str, list[int]] = {}
    for day, result in sorted(a.items()):
        found = result.get("implied_price")
        if found is None:
            continue
        name = (
            "excluded 2025-04-19 to 2025-05-19"
            if rules.a_excluded(day)
            else f"{day:%Y-%m}"
        )
        row = months.setdefault(name, [0, 0, 0, 0, 0, 0])
        row[0] += 1
        row[1] += not rules.implied_price_passes(found["passed"], found["snapshots"])
        row[2] += found["snapshots"]
        row[3] += found["passed"]
        near = result.get("implied_price_near") or {"snapshots": 0, "passed": 0}
        row[4] += near["snapshots"]
        row[5] += near["passed"]
    return {
        name: {
            "days": days,
            "days_failed": failed,
            "snapshots": snapshots,
            "passed": passed,
            "pass_share": str(round(share(passed, snapshots), 6)),
            # the 0.2 % band where present: information only, no label effect
            "near_band_snapshots": near_n,
            "near_band_pass_share": str(round(share(near_ok, near_n), 6))
            if near_n
            else None,
        }
        for name, (days, failed, snapshots, passed, near_n, near_ok) in months.items()
    }


def recorder_second_source(root: Path) -> dict[str, Any]:
    """2g, per recorder coin: can the recorder corroborate or fail source A?"""
    coins: dict[str, Any] = {}
    for coin in rules.RECORDER_COINS:
        results = load_results(root, "R", coin)
        found = {d: r for d, r in results.items() if not r["missing"]}
        counted = {d: r for d, r in found.items() if r["day_counts"]}
        disagree = [d for d, r in counted.items() if not r["agrees"]]
        snapshots = _total(found.values(), "snapshots")
        merged = {
            band: rules.merge(r["differences"].get(band, {}) for r in counted.values())
            for band in ("-1", "1")
        }
        coins[coin] = {
            "state": rules.recorder_state(len(counted), len(disagree)),
            "days_read": [day.isoformat() for day in results],
            "days_counted": [day.isoformat() for day in counted],
            "days_disagree": [day.isoformat() for day in disagree],
            "timestamps": snapshots,
            "timestamps_comparable_share": str(
                round(
                    share(_total(found.values(), "one_percent_comparable"), snapshots),
                    6,
                )
            ),
            "reach": {
                side: _reach(
                    rules.merge(
                        r["recorder_reach"].get(side, {}) for r in found.values()
                    )
                )
                for side in jobs.SIDES
            },
            "bands": {f"{band}%": rules.describe(h) for band, h in merged.items()},
            "a_lower": {
                f"{band}%": sum(r["a_lower"].get(band, 0) for r in counted.values())
                for band in ("-1", "1")
            },
            "note": rules.RECORDER_NOTE,
        }
    return coins


def cross_source_c1(
    coin: str, b: Results, recorder: Mapping[str, Any]
) -> dict[str, Any]:
    """Section 11 c) as restated by Clarification 1 (2a to 2g), for one coin."""
    sampled = rules.sample_days(coin)
    done = [d for d in sampled if d in b]
    old = [d for d in done if "bands_c1" not in b[d]]
    found = {d: b[d]["bands_c1"] for d in done if b[d].get("bands_c1")}
    counted = {d: bands for d, bands in found.items() if bands["day_counts"]}
    disagree = [d for d, bands in counted.items() if not bands["one_percent_agrees"]]
    for_a = [d for d in disagree if b[d]["valid"]]
    judged = {d: x for d, x in found.items() if any(x["comparable"].values())}
    status, second, limitation = rules.COMPARABLE, "B", None
    limitation_b: str | None = None
    if len(done) < len(sampled):
        label_a = label_b = INCOMPLETE
    elif old:
        label_a = label_b = STOP  # results from before Clarification 1: run again
    else:
        label_b = PASS
        if not judged:  # no band comparable on any sampled day: never a failure
            label_b, limitation_b = LIMITED, rules.B_LIMITATION
        if any(x["far_missed_b_lower"] for x in judged.values()):
            label_b = LIMITED
        # Clarification 3, 5: a far band missed with B the higher one is
        # recorded for information and sets no label.
        if rules.coin_comparable(len(counted), len(sampled)):
            bad = share(len(for_a), len(counted)) > T["a_invalid_sample_days_max"]
            label_a = FAIL if bad else PASS
        else:
            status = rules.NOT_COMPARABLE
            state = recorder.get(coin, {}).get("state", rules.CANNOT_RUN_2G)
            if state == rules.FAILS:
                label_a, second = FAIL, "recorder"
            elif state == rules.CORROBORATED:
                label_a, second = PASS, "recorder"
            else:
                label_a, second, limitation = LIMITED, "none", rules.LIMITATION
    snapshots = _total(found.values(), "snapshots")
    one = ("-1", "1")
    compared = sum(x["comparable"].get(band, 0) for x in found.values() for band in one)
    lower = sum(x["b_lower"].get(band, 0) for x in found.values() for band in one)
    return {
        "status": status,
        "second_source": second,
        "limitation": limitation,
        "limitation_b": limitation_b,
        "recorder_note": rules.RECORDER_NOTE if second == "recorder" else None,
        "results_before_clarification_1": [d.isoformat() for d in old],
        "far_band_missed_b_higher_days": sorted(
            d.isoformat() for d, x in judged.items() if x["far_missed_other"]
        ),
        "sampled_days": len(sampled),
        "comparable_days": len(counted),
        "comparable_days_share": str(round(share(len(counted), len(sampled)), 6)),
        "timestamps": snapshots,
        "timestamps_comparable_share": str(
            round(share(_total(found.values(), "one_percent_comparable"), snapshots), 6)
        ),
        "one_percent_b_lower_share": str(round(share(lower, compared), 6)),
        "one_percent_disagrees": [d.isoformat() for d in disagree],
        "invalid_for_a": [d.isoformat() for d in for_a],
        "reach": {
            side: _reach(
                rules.merge(r.get("reach_mid", {}).get(side, {}) for r in b.values())
            )
            for side in jobs.SIDES
        },
        "b2_valid_seconds_share": str(
            round(
                share(
                    sum(r.get("b2_valid_seconds", 0) for r in b.values()),
                    _total(b.values(), "known_seconds"),
                ),
                6,
            )
        ),
        "label_a": label_a,
        "label_b": label_b,
    }


# ---- measured facts -------------------------------------------------------------------


def _spread(histogram: Mapping[int, int], unit: Decimal = Decimal(1)) -> dict[str, Any]:
    if not histogram:
        return {"n": 0}
    return {
        "n": sum(histogram.values()),
        "min": str(min(histogram) * unit),
        "median": str((rules.quantile(histogram, Decimal("0.5")) or 0) * unit),
        "p99": str((rules.quantile(histogram, Decimal("0.99")) or 0) * unit),
        "max": str(max(histogram) * unit),
    }


def depth_facts(a: Results) -> dict[str, Any]:
    """bookDepth snapshot spacing per year, and whether sizes are cumulative."""
    years: dict[str, Any] = {}
    for year in sorted({day.year for day in a}):
        depths = [r["depth"] for d, r in a.items() if d.year == year and r["depth"]]
        snapshots = _total(depths, "snapshots")
        years[str(year)] = {
            "spacing_seconds": _spread(rules.merge(d["spacing"] for d in depths)),
            "snapshots": snapshots,
            "cumulative_share": str(
                round(share(_total(depths, "cumulative"), snapshots), 6)
            ),
        }
    return years


def book_facts(b: Results) -> dict[str, Any]:
    """How deep B's snapshots go, and its file layout."""
    kinds = sorted({kind for r in b.values() for kind in r["snapshot_levels"]})
    layouts = {json.dumps(r["layout"], sort_keys=True) for r in b.values()}
    percent = Decimal(1) / (rules.STEP // 100)
    return {
        "levels": {
            k: _spread(rules.merge(r["snapshot_levels"].get(k, {}) for r in b.values()))
            for k in kinds
        },
        "reach_percent": {
            k: _spread(
                rules.merge(r["snapshot_reach"].get(k, {}) for r in b.values()), percent
            )
            for k in kinds
        },
        "layouts": [json.loads(text) for text in sorted(layouts)],
    }


def _mean(results: Sequence[Mapping[str, Any]], name: str) -> Decimal:
    total = sum((Decimal(str(result[name])) for result in results), Decimal(0))
    return total / len(results)


def projection(root: Path, coverage: Mapping[str, Any]) -> dict[str, Any]:
    """Measured time and volume per coin-day, and what they imply."""
    measured: dict[str, dict[str, Any]] = {}
    seconds: dict[tuple[str, str], Decimal] = {}
    for source in ("A", "B"):
        every: list[dict[str, Any]] = []
        for coin in rules.COINS:
            found = list(load_results(root, source, coin).values())
            every += found
            if found:
                mean = _mean(found, "total_seconds")
                seconds[source, coin] = mean
                measured[f"{source} {coin}"] = {
                    "coin_days": len(found),
                    "seconds_per_day": str(round(mean, 1)),
                    "download_seconds_per_day": str(
                        round(_mean(found, "download_seconds"), 1)
                    ),
                    "bytes_per_day": sum(r["bytes"] for r in found) // len(found),
                }
        if every:
            average = _mean(every, "total_seconds")
            for coin in rules.COINS:
                seconds.setdefault((source, coin), average)

    def wall(remaining_only: bool) -> str | None:
        """Days for the slowest of the five workers; None when not measured.
        Step 0 on its own pairs; steps 1 to 4 on their default, the balanced pairs."""
        slowest = Decimal(0)
        for pair in rules.default_pairs(0 if remaining_only else 1):
            total = Decimal(0)
            for coin in pair:
                for source in ("A", "B"):
                    if not covers(coverage, source, coin):
                        continue
                    if (source, coin) not in seconds:
                        return None
                    days = len(rules.window_days(source, coin))
                    if remaining_only and source == "B":  # Clarification 2
                        run = set(rules.b_run_days(coin))
                        done = load_results(root, source, coin)
                        days = len(run) - sum(day in run for day in done)
                    elif remaining_only:
                        days -= len(load_results(root, source, coin))
                    total += days * seconds[source, coin]
            slowest = max(slowest, total)
        return str(round(slowest / 86_400, 2))

    later = wall(remaining_only=False)
    return {
        "per_coin_day": measured,
        "step0_remaining_days": wall(remaining_only=True),
        "steps_1_to_4_days": later,
        "limit_days": str(T["step_days_max"]),
        "over_limit": None if later is None else Decimal(later) > T["step_days_max"],
        "workers": {
            "step_0": [list(pair) for pair in rules.default_pairs(0)],
            "steps_1_to_4": [list(pair) for pair in rules.default_pairs(1)],
        },
        "note": "Five workers of two coins (step 0 on the pairs its pass started on;"
        " steps 1 to 4 on the balanced pairs, so no worker holds both BTC and"
        " ETH). The assignment changes workload only, never a rule or a label."
        " Steps 1 to 4 read every window day once,"
        " so step 0's measured time per coin-day is used; their own computing,"
        " mark prices and funding are not included. Coins not measured yet use"
        " their source's average.",
    }


# ---- report ------------------------------------------------------------------------


def build_report(root: Path, commit: str) -> dict[str, Any]:
    coverage = read_coverage(root)
    truth = ground_truth(root)
    recorder = recorder_second_source(root)  # Clarification 1, 2g
    sources: dict[str, dict[str, Any]] = {"A": {}, "B": {}}
    commits = set()
    by_source: dict[str, set[str]] = {name: set() for name in ("A", "B", "D", "R")}
    for coin in rules.COINS:
        a, every_b = load_results(root, "A", coin), load_results(root, "B", coin)
        for name, found in (("A", a), ("B", every_b)):
            by_source[name] |= {r["code_commit"] for r in found.values()}
        for name in ("D", "R"):
            found = load_results(root, name, coin)
            by_source[name] |= {r["code_commit"] for r in found.values()}
        commits = set().union(*by_source.values())
        # Clarification 2: a source B day that is neither a sample day nor a
        # 1st / 15th (finished before the restart) is counted and used for nothing.
        run = set(rules.b_run_days(coin))
        b = {day: result for day, result in every_b.items() if day in run}
        other_b = sorted(day for day in every_b if day not in run)
        bad_a, bad_b = invalid_days(a, b)
        for day in rules.window_days("A", coin):  # Clarification 1a
            if rules.a_excluded(day):
                bad_a[day] = rules.A_EXCLUDED_REASON
        cross = cross_source(coin, b)
        restated = cross_source_c1(coin, b, recorder)
        if covers(coverage, "A", coin):
            table, label = window_table("A", coin, a, bad_a)
            backward = _total(a.values(), "backward_files")
            labels = {"a": label}  # Clarification 3: a backward file costs its day
            before_c1 = [
                d.isoformat() for d, r in a.items() if "implied_price" not in r
            ]
            if before_c1:  # no implied-price check was run on these days: run again
                labels["a"] = rules.worst([labels["a"], STOP])
            labels["c"] = restated["label_a"] if covers(coverage, "B", coin) else STOP
            checked = [r["agg_kline"] for r in a.values() if r["agg_kline"]]
            depths = [r["depth"] for r in a.values() if r["depth"]]
            sources["A"][coin] = {
                "outcome": rules.worst(labels.values()),
                "labels": labels,
                "windows": table,
                "first": min(a).isoformat() if a else None,
                "last": max(a).isoformat() if a else None,
                "days_missing": sum(r["missing"] for r in a.values()),
                "checksum_failures": _total(a.values(), "checksum_failures"),
                "backward_files": backward,
                "snapshots": _total(depths, "snapshots"),
                "snapshots_not_sane": _total(depths, "snapshots")
                - _total(depths, "sane"),
                "agg_kline": {
                    "days": len(checked),
                    "days_failed": sum(not c["passes"] for c in checked),
                    "minute_check_withdrawn": True,  # Clarification 3, 2
                    "days_with_day_totals": sum("day_totals" in c for c in checked),
                    "days_failing_day_totals": sum(
                        not c["day_totals"]["passes"]
                        for c in checked
                        if "day_totals" in c
                    ),
                    "minutes": _total(checked, "minutes"),
                    "volume_agrees": _total(checked, "volume_agrees"),
                    "price_inside": _total(checked, "price_inside"),
                },
                "invalid_days": {
                    d.isoformat(): why for d, why in sorted(bad_a.items())
                },
                "bookdepth_facts": depth_facts(a),
                "implied_price": implied_prices(coin, a),
                "results_before_clarification_1": before_c1,
                "limitation": restated["limitation"]
                if covers(coverage, "B", coin)
                else None,
            }
        else:
            sources["A"][coin] = {"outcome": DROPPED}
        if covers(coverage, "B", coin):
            table, label = window_table("B", coin, b, bad_b)
            backward = _total(b.values(), "backward_files")
            trades = official_trades(coin, b)
            labels = {
                "a": label,  # Clarification 3: a backward file costs its day
                "b": trades["label"],
                "c": restated["label_b"],
                "d": FAIL if truth["drops_source_b"] else truth["label"],
            }
            known = _total(b.values(), "known_seconds")
            outcome = rules.worst(labels.values())
            sources["B"][coin] = {
                "outcome": outcome,
                "provisional": rules.is_provisional(outcome),  # Clarification 2, 1d
                "sample_days": len(rules.b_sample_days(coin)),
                "other_days_done": len(other_b),
                "other_days_done_range": [
                    d.isoformat() for d in (other_b[:1] + other_b[-1:])
                ],
                "labels": labels,
                "windows": table,
                "first": min(b).isoformat() if b else None,
                "last": max(b).isoformat() if b else None,
                "days_with_missing_files": sum(
                    r["missing_files"] > 0 for r in b.values()
                ),
                "hours_missing": _total(b.values(), "missing_files"),
                "backward_files": backward,
                "rows": _total(b.values(), "rows"),
                "duplicate_rows": _total(b.values(), "duplicate_rows"),
                "crossed_seconds": _total(b.values(), "crossed_seconds"),
                "known_seconds_share": str(
                    round(share(known, len(b) * jobs.SECONDS), 6)
                ),
                "days_starting_without_book": sum(
                    not r["starts_known"] for r in b.values()
                ),
                "gaps": _counts(r["gaps"] for r in b.values()),
                "trades": trades,
                "cross_source": cross,
                "cross_source_c1": restated,
                "invalid_days": {
                    d.isoformat(): why for d, why in sorted(bad_b.items())
                },
                "book_facts": book_facts(b),
            }
        else:
            sources["B"][coin] = {"outcome": DROPPED}
    usable = {
        source: sum(entry["outcome"] in (PASS, LIMITED) for entry in coins.values())
        for source, coins in sources.items()
    }
    # Clarification 3, 6: source B is dropped from the study, so only source
    # A's open labels hold the report back; source B's are listed beside them.
    every_open = [
        (source, f"{source} {coin}")
        for source, coins in sources.items()
        for coin, entry in coins.items()
        if entry["outcome"] in (STOP, INCOMPLETE)
    ]
    open_coins = [name for source, name in every_open if source in rules.STUDY_SOURCES]
    reference_open = [
        n for source, n in every_open if source not in rules.STUDY_SOURCES
    ]

    def days_with(source: str, reason: str) -> dict[str, list[str]]:
        found = {
            coin: sorted(
                d for d, why in entry.get("invalid_days", {}).items() if why == reason
            )
            for coin, entry in sources[source].items()
        }
        return {coin: days for coin, days in found.items() if days}

    final = {coin: entry["outcome"] for coin, entry in sources["A"].items()}
    manifests = {
        path.stem: file_sha256(path)
        for path in sorted((root / "manifest").glob("*.jsonl"))
    }
    return {
        "study": rules.STUDY_ID,
        "step": 0,
        "label": "data validation only; no return, score, signal or outcome",
        "complete": not open_coins,
        "needs_review": open_coins,
        "outcomes": {
            source: {coin: entry["outcome"] for coin, entry in coins.items()}
            for source, coins in sources.items()
        },
        "usable_coins": usable,
        "keeps_six_usable_coins": None
        if open_coins
        else {s: n >= T["usable_coins_min"] for s, n in usable.items()},
        "cannot_run_as_written": list(rules.CANNOT_RUN),
        "clarification_1": {
            "source": rules.C1_SOURCE,
            "answers": rules.C1_ANSWERS,
            "a_excluded": [day.isoformat() for day in rules.A_EXCLUDED],
            "a_excluded_days": len(rules.days(*rules.A_EXCLUDED)),
            "thresholds": rules.C1_THRESHOLDS,
            "thresholds_sha256": rules.C1_THRESHOLDS_SHA256,
            "readings": list(rules.C1_READINGS),
            "recorder": recorder,
            "recorder_note": rules.RECORDER_NOTE,
        },
        "clarification_3": {
            "source": rules.C3_SOURCE,
            "note": rules.C3_NOTE,
            "constants": rules.C3_CONSTANTS,
            "constants_sha256": rules.C3_SHA256,
            "readings": list(rules.C3_READINGS),
            "study_sources": list(rules.STUDY_SOURCES),
            "source_b": "dropped from this study: its nine cells are not run in"
            " steps 1 to 4; it stays the reference of step 0's checks c) and d)",
            "source_b_open_labels_not_holding_the_report": reference_open,
            "final_labels_source_a": final,
            "usable_coins_source_a": sorted(
                coin for coin, label in final.items() if label in (PASS, LIMITED)
            ),
            "dropped_coins_source_a": sorted(
                coin for coin, label in final.items() if label in (FAIL, DROPPED)
            ),
            "days_invalid_for_a_backward_file": {
                source: days_with(source, rules.BACKWARD_DAY) for source in sources
            },
            "days_invalid_for_day_totals": days_with("A", rules.DAY_TOTALS_DAY),
            "sampled_days_the_minute_check_had_failed": {
                coin: entry["agg_kline"]["days_failed"]
                for coin, entry in sources["A"].items()
                if "agg_kline" in entry and entry["agg_kline"]["days_failed"]
            },
            "day_totals_in_step_1": "run on every day of source A's windows,"
            " before any outcome (orderflow0_jobs.step1_day_check)",
        },
        "clarification_2": {
            "source": rules.C2_SOURCE,
            "note": rules.C2_NOTE,
            "constants": rules.C2_CONSTANTS,
            "constants_sha256": rules.C2_SHA256,
            "provisional_mark": rules.PROVISIONAL,
            "readings": list(rules.C2_READINGS),
        },
        "readings": list(rules.READINGS),
        "coverage": coverage,
        "sources": sources,
        "ground_truth": truth,
        "anomaly_days": {
            "source": rules.ANOMALY_SOURCE,
            "days": [day.isoformat() for day in rules.ANOMALY_DAYS],
            "status": "NOT_COMPARABLE: before source B's first day",
        },
        "projection": projection(root, coverage),
        "provenance": {
            "code_commit": commit,
            "result_commits": sorted(commits),
            "one_commit": commits <= {commit},
            "commits_by_source": {
                name: sorted(found) for name, found in by_source.items()
            },
            "prereg_sha256": rules.PREREG_SHA256,
            "thresholds_sha256": rules.THRESHOLDS_SHA256,
            "thresholds": rules.THRESHOLDS,
            "manifest_sha256": hashlib.sha256(
                json.dumps(manifests, sort_keys=True).encode()
            ).hexdigest(),
            "manifests": manifests,
        },
    }


def _percent(count: int, total: int) -> str:
    return f"{share(count, total) * 100:.3f}%" if total else "n/a"


def _ranges(days: Sequence[str]) -> str:
    """ "2025-07-03 to 2025-07-05, 2025-07-09" from sorted ISO days."""
    runs: list[list[date]] = []
    for day in map(date.fromisoformat, days):
        if runs and (day - runs[-1][1]).days == 1:
            runs[-1][1] = day
        else:
            runs.append([day, day])
    return ", ".join(str(a) if a == b else f"{a} to {b}" for a, b in runs)


def _excluded(
    entries: Mapping[str, Mapping[str, Any]], source: str
) -> Iterable[Sequence[Any]]:
    """Every invalid day, grouped by its reason."""
    for coin, entry in entries.items():
        by_reason: dict[str, list[str]] = {}
        for day, reason in sorted(entry["invalid_days"].items()):
            by_reason.setdefault(reason, []).append(day)
        for reason, days in by_reason.items():
            yield [f"{source} {coin}", len(days), _ranges(days), reason]


def _table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return [*lines, ""]


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    a = {c: e for c, e in report["sources"]["A"].items() if "labels" in e}
    b = {c: e for c, e in report["sources"]["B"].items() if "labels" in e}
    lines = [
        f"# {rules.STUDY_ID}: step 0, data validation",
        "",
        f"Data validation only: no return, score, signal or outcome. JSON sha256"
        f" `{digest}`.",
        "",
    ]
    if report["needs_review"]:
        lines += [
            "**Not final.** STOP or INCOMPLETE: " + ", ".join(report["needs_review"])
        ]
        lines += [""]
    lines += ["## Outcome", ""]
    lines += _table(
        ["Coin", "A", "A labels", "B", "B labels"],
        (
            [
                coin,
                report["outcomes"]["A"][coin],
                " ".join(
                    f"{k}:{v}" for k, v in a.get(coin, {"labels": {}})["labels"].items()
                ),
                report["outcomes"]["B"][coin]
                + (
                    f", {rules.PROVISIONAL}"
                    if b.get(coin, {}).get("provisional")
                    else ""
                ),
                " ".join(
                    f"{k}:{v}" for k, v in b.get(coin, {"labels": {}})["labels"].items()
                ),
            ]
            for coin in rules.COINS
        ),
    )
    lines += [f"Source B: {report['clarification_2']['note']}", ""]
    lines += clarification_3_markdown(report)
    lines += [
        f"Usable coins: {report['usable_coins']} (at least 6 needed a source).",
        "",
    ]
    for coin, entry in b.items():  # Clarification 1: what stands beside A's label
        x = entry["cross_source_c1"]
        if x["status"] == rules.NOT_COMPARABLE and coin in a:
            why = x["limitation"] or (
                f"second source: the recorder. {x['recorder_note']}"
            )
            lines += [f"- A {coin}, check c) {a[coin]['labels']['c']}: {why}"]
        if x["limitation_b"]:
            lines += [f"- B {coin}, check c) {x['label_b']}: {x['limitation_b']}"]
    lines += ["", "## Cannot run as written", ""]
    lines += [f"- {text}" for text in report["cannot_run_as_written"]]
    lines += ["", report["clarification_1"]["answers"]]
    lines += ["", "## 1. Coverage", ""]
    lines += _table(
        ["Coin", "bookDepth first", "last", "metrics first", "B first day"],
        (
            [
                coin,
                entry["bookDepth"]["first"],
                entry["bookDepth"]["last"],
                entry["metrics"]["first"],
                entry["b_first_day"] or "not covered",
            ]
            for coin, entry in report["coverage"]["coins"].items()
        ),
    )
    lines += ["## 2. a) Integrity", ""]
    lines += _table(
        ["Source, coin", "Window", "Days", "Processed", "Valid", "Label"],
        (
            [
                f"{source} {coin}",
                name,
                f"{w['days']} sampled of {w['window_days']}"
                if "window_days" in w
                else w["days"],
                w["processed"],
                w["valid"],
                f"{w['label']}, {rules.PROVISIONAL}"
                if w.get("provisional")
                else w["label"],
            ]
            for source, entries in (("A", a), ("B", b))
            for coin, entry in entries.items()
            for name, w in entry["windows"].items()
        ),
    )
    lines += _table(
        ["A coin", "Days missing", "Checksum failures", "Backward files", "Not sane"],
        (
            [
                coin,
                e["days_missing"],
                e["checksum_failures"],
                e["backward_files"],
                f"{e['snapshots_not_sane']} of {e['snapshots']}",
            ]
            for coin, e in a.items()
        ),
    )
    lines += _table(
        [
            "B coin",
            "Hours missing",
            "Backward files",
            "Duplicate rows",
            "Crossed s",
            "Book known",
            "Gaps by cause",
        ],
        (
            [
                coin,
                e["hours_missing"],
                e["backward_files"],
                f"{e['duplicate_rows']} of {e['rows']}",
                e["crossed_seconds"],
                e["known_seconds_share"],
                e["gaps"] or "none",
            ]
            for coin, e in b.items()
        ),
    )
    lines += ["Days excluded as invalid, over checks a) to c):", ""]
    lines += _table(
        ["Source, coin", "Days", "Which", "Reason"],
        [*_excluded(a, "A"), *_excluded(b, "B")] or [["none", 0, "", ""]],
    )
    lines += ["## 3. b) Official cross-checks", ""]
    lines += _table(
        ["Coin", "Buy within 0.5%", "Sell", "Both", "Price inside", "Stream", "Label"],
        (
            [
                coin,
                _percent(t["buy_agrees"], t["minutes"]),
                _percent(t["sell_agrees"], t["minutes"]),
                _percent(t["both_agree"], t["minutes"]),
                _percent(t["price_inside"], t["minutes"]),
                ", ".join(t["stream"]),
                "; ".join([t["label"], *t["reasons"]]),
            ]
            for coin, t in ((c, e["trades"]) for c, e in b.items())
        ),
    )
    lines += _table(
        ["Coin", "aggTrades within 0.1% of klines", "Price inside", "Days invalid"],
        (
            [
                coin,
                _percent(k["volume_agrees"], k["minutes"]),
                _percent(k["price_inside"], k["minutes"]),
                f"{k['days_failed']} of {k['days']}",
            ]
            for coin, k in ((c, e["agg_kline"]) for c, e in a.items())
        ),
    )
    lines += ["## 4. c) Source B against bookDepth", ""]
    lines += _table(
        ["Coin", "Band", "n", "Median difference", "Within 10%", "B lower", "Agrees"],
        (
            [
                coin,
                band,
                v["n"],
                v["median_difference"],
                v["share_within_10pct"],
                v["b_lower"],
                v["agrees"],
            ]
            for coin, e in b.items()
            for band, v in e["cross_source"]["bands"].items()
        ),
    )
    lines += _table(
        [
            "Coin",
            "Days compared",
            "1% band disagrees",
            "of those B lower",
            "A days invalid",
        ],
        (
            [
                coin,
                f"{c['compared_days']} of {c['sampled_days']}",
                len(c["one_percent_disagrees"]),
                c["one_percent_disagrees_b_lower"],
                len(c["invalid_for_a"]),
            ]
            for coin, c in ((c, e["cross_source"]) for c, e in b.items())
        ),
    )
    anomaly = report["anomaly_days"]
    lines += [
        f"2025 anomaly days ({anomaly['source']}): {len(anomaly['days'])} days,"
        f" {anomaly['days'][0]} to {anomaly['days'][-1]}. {anomaly['status']}.",
        "",
        "## 5. d) Ground truth (our recorder)",
        "",
    ]
    lines += _table(
        [
            "Coin",
            "Days (matched at the same update id)",
            "From",
            "Best bid and ask equal",
            "Top 10 and band sizes",
            "Days matched by the second (not judged)",
            "Label",
        ],
        (
            [
                coin,
                ", ".join(e["days"]) or "none",
                e["from"],
                _percent(e["best_equal"], e["compared"]) if e["compared"] else "",
                "; ".join(
                    f"{n}: median {s['median_difference']}, within 10%"
                    f" {s['share_within_10pct']}"
                    if e["sizes_pooled_over_days"]
                    else f"{n}: "
                    + ("meets" if s["agrees"] else "misses")
                    + " the thresholds on every day"
                    for n, s in e["sizes"].items()
                )
                if e["days"]
                else "",
                e["days_matched_by_the_second_not_judged"],
                "; ".join([e["label"], *e["reasons"]]),
            ]
            for coin, e in report["ground_truth"]["coins"].items()
        ),
    )
    lines += ["## 6. Measured facts", "", "bookDepth spacing and cumulative sizes:", ""]
    lines += _table(
        ["Coin", "Year", "Median s", "p99 s", "Sizes cumulative (share)"],
        (
            [
                coin,
                year,
                f["spacing_seconds"].get("median"),
                f["spacing_seconds"].get("p99"),
                f["cumulative_share"],
            ]
            for coin, e in a.items()
            for year, f in e["bookdepth_facts"].items()
        ),
    )
    lines += ["Source B snapshot depth:", ""]
    lines += _table(
        ["Coin", "Snapshot", "Levels min / median / max", "Reach % min / median / max"],
        (
            [
                coin,
                kind,
                f"{v.get('min')} / {v.get('median')} / {v.get('max')}",
                " / ".join(
                    str(e["book_facts"]["reach_percent"].get(kind, {}).get(k))
                    for k in ("min", "median", "max")
                ),
            ]
            for coin, e in b.items()
            for kind, v in e["book_facts"]["levels"].items()
        ),
    )
    layouts = {
        ", ".join(f"{name} {kind}" for name, kind in layout.items())
        for entry in b.values()
        for layout in entry["book_facts"]["layouts"]
    }
    lines += ["Source B order-book file layout (column and type):", ""]
    lines += [*(f"- {text}" for text in sorted(layouts) or ["not measured"]), ""]
    plan = report["projection"]
    lines += ["## 7. Projection", ""]
    lines += _table(
        ["Source, coin", "Coin-days", "s a day", "of which download", "Bytes a day"],
        (
            [
                name,
                m["coin_days"],
                m["seconds_per_day"],
                m["download_seconds_per_day"],
                m["bytes_per_day"],
            ]
            for name, m in plan["per_coin_day"].items()
        ),
    )
    lines += [
        f"Step 0 remaining: {plan['step0_remaining_days']} days. Steps 1 to 4:"
        f" {plan['steps_1_to_4_days']} days (limit {plan['limit_days']}, over:"
        f" {plan['over_limit']}). {plan['note']}",
        "",
        "## 8. How the text was read",
        "",
        *[f"- {text}" for text in report["readings"]],
        "",
        "## 9. Provenance",
        "",
    ]
    proof = report["provenance"]
    lines += [
        f"- Code commit `{proof['code_commit']}`; every result from it:"
        f" {proof['one_commit']}",
        f"- Approved text sha256 `{proof['prereg_sha256']}`; thresholds sha256"
        f" `{proof['thresholds_sha256']}`; Clarification 1 thresholds sha256"
        f" `{report['clarification_1']['thresholds_sha256']}`",
        f"- Manifest sha256 `{proof['manifest_sha256']}`",
        "- Code commit of the results, by source: "
        + "; ".join(
            f"{name} {', '.join(f'`{c}`' for c in found) or 'none'}"
            for name, found in proof["commits_by_source"].items()
        ),
        "",
    ]
    lines += clarification_markdown(report, a, b)
    lines += clarification_2_markdown(report, b)
    return "\n".join(lines)


def clarification_3_markdown(report: Mapping[str, Any]) -> list[str]:
    c3 = report["clarification_3"]
    final = c3["final_labels_source_a"]
    a = report["sources"]["A"]
    lines = [
        "## Final labels after Clarification 3 (source A; source B is dropped"
        " from this study)",
        "",
        c3["note"],
        "",
    ]
    lines += _table(
        ["Coin", "Source A", "Labels", "What stands beside it"],
        (
            [
                coin,
                label,
                " ".join(f"{k}:{v}" for k, v in a[coin].get("labels", {}).items()),
                a[coin].get("limitation") or "",
            ]
            for coin, label in final.items()
        ),
    )
    usable = c3["usable_coins_source_a"]
    lines += [
        f"- **Usable coins: {len(usable)}** ({', '.join(usable) or 'none'}); at"
        " least 6 are needed. Dropped: "
        f"{', '.join(c3['dropped_coins_source_a']) or 'none'}.",
        "- Days invalid for a backward file: "
        + (
            "; ".join(
                f"{source} {coin} {_ranges(days)}"
                for source, coins in c3["days_invalid_for_a_backward_file"].items()
                for coin, days in coins.items()
            )
            or "none"
        )
        + ".",
        "- Check b): the minute-level check is withdrawn. Sampled days it had"
        " failed, valid again unless the day totals fail them: "
        + (
            ", ".join(
                f"{coin} {n}"
                for coin, n in c3["sampled_days_the_minute_check_had_failed"].items()
            )
            or "none"
        )
        + ". Day totals: "
        + c3["day_totals_in_step_1"]
        + ". Days failing them among days already carrying them: "
        + (
            "; ".join(
                f"{coin} {_ranges(days)}"
                for coin, days in c3["days_invalid_for_day_totals"].items()
            )
            or "none"
        )
        + ".",
        "- Check d): matched at the same exchange update id. Coins checked: "
        f"{', '.join(report['ground_truth']['checked_coins']) or 'none'}; label"
        f" {report['ground_truth']['label']}"
        + ("" if report["ground_truth"]["has_run"] else " (d) has not run)")
        + ".",
        f"- Source B: {c3['source_b']}. Its labels still open, which no longer"
        " hold the report back: "
        f"{', '.join(c3['source_b_open_labels_not_holding_the_report']) or 'none'}.",
        "",
        *[f"- {text}" for text in c3["readings"]],
        "",
    ]
    return lines


def clarification_2_markdown(
    report: Mapping[str, Any], b: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """Section 11 of the posted text: source B's sample and what is provisional."""
    c2 = report["clarification_2"]
    names = ("calibration", "development", "sealed")
    lines = [
        "## 11. Clarification 2 (2026-12-18)",
        "",
        f"Approved text: {c2['source']}. {c2['note']}",
        "",
        "Source B, check a): sample days valid / read / in the sample, per window:",
        "",
    ]
    lines += _table(
        [
            "B coin",
            *names,
            "Sample days",
            "Label a)",
            "Outcome",
            "Other days done (not used)",
        ],
        (
            [
                coin,
                *(
                    "{valid} / {processed} / {days}".format(**entry["windows"][name])
                    for name in names
                ),
                entry["sample_days"],
                entry["labels"]["a"]
                + (
                    f", {c2['provisional_mark']}"
                    if rules.is_provisional(entry["labels"]["a"])
                    else ""
                ),
                entry["outcome"]
                + (f", {c2['provisional_mark']}" if entry["provisional"] else ""),
                f"{entry['other_days_done']}"
                + (
                    f" ({' to '.join(entry['other_days_done_range'])})"
                    if entry["other_days_done"]
                    else ""
                ),
            ]
            for coin, entry in b.items()
        ),
    )
    lines += ["How Clarification 2 was read:", ""]
    lines += [*(f"- {text}" for text in c2["readings"]), ""]
    return lines


def clarification_markdown(
    report: Mapping[str, Any],
    a: Mapping[str, Mapping[str, Any]],
    b: Mapping[str, Mapping[str, Any]],
) -> list[str]:
    """Section 10 of the posted text: what Clarification 1 added."""
    c1 = report["clarification_1"]
    first, last = c1["a_excluded"]
    lines = [
        "## 10. Clarification 1 (2026-12-18)",
        "",
        f"Approved text: {c1['source']}. Labels c) above follow it.",
        "",
        f"**Source A, excluded by rule:** {first} to {last} ({c1['a_excluded_days']}"
        " days), all coins. These days are in no window's day count and are"
        " listed as invalid.",
        "",
        "Implied price (`notional / depth` inside its band), share of snapshots"
        " passing; a day needs at least 99.5%:",
        "",
    ]
    lines += _table(
        [
            "A coin",
            "Month",
            "Days",
            "Days failed",
            "Snapshots",
            "Pass share",
            "0.2% band: snapshots / pass share (information only)",
        ],
        (
            [
                coin,
                month,
                m["days"],
                m["days_failed"],
                m["snapshots"],
                m["pass_share"],
                f"{m['near_band_snapshots']} / {m['near_band_pass_share'] or 'n/a'}",
            ]
            for coin, entry in a.items()
            for month, m in entry["implied_price"].items()
        ),
    )
    lines += ["Source B's reach and what could be compared with bookDepth:", ""]
    lines += _table(
        [
            "Coin",
            "Bid reach % (p5 / median)",
            "Ask reach % (p5 / median)",
            "Timestamps comparable",
            "Days comparable",
            "B lower at 1%",
            "B2 valid seconds",
            "Check c)",
            "Second source",
            "A label c)",
            "B label c)",
        ],
        (
            [
                coin,
                f"{x['reach']['bid']['p5_percent']} / {x['reach']['bid']['median_percent']}",
                f"{x['reach']['ask']['p5_percent']} / {x['reach']['ask']['median_percent']}",
                x["timestamps_comparable_share"],
                f"{x['comparable_days']} of {x['sampled_days']}",
                x["one_percent_b_lower_share"],
                x["b2_valid_seconds_share"],
                x["status"],
                x["second_source"],
                "; ".join(
                    text
                    for text in (x["label_a"], x["limitation"], x["recorder_note"])
                    if text
                ),
                "; ".join(text for text in (x["label_b"], x["limitation_b"]) if text),
            ]
            for coin, x in ((c, e["cross_source_c1"]) for c, e in b.items())
        ),
    )
    lines += [
        "The recorder as second source (2g), used only where check c) is"
        f" NOT_COMPARABLE. **{c1['recorder_note']}**",
        "",
    ]
    lines += _table(
        [
            "Coin",
            "State",
            "Days counted (of read)",
            "Days disagree",
            "Recorder reach % bid (p5 / median)",
            "ask (p5 / median)",
            "Timestamps comparable",
            "-1% median diff / within 10%",
            "+1% median diff / within 10%",
        ],
        (
            [
                coin,
                r["state"],
                f"{len(r['days_counted'])} of {len(r['days_read'])}:"
                f" {', '.join(r['days_counted']) or 'none'} (December 2026)",
                len(r["days_disagree"]),
                f"{r['reach']['bid']['p5_percent']} / {r['reach']['bid']['median_percent']}"
                if r["days_read"]
                else "not measured",
                f"{r['reach']['ask']['p5_percent']} / {r['reach']['ask']['median_percent']}"
                if r["days_read"]
                else "not measured",
                r["timestamps_comparable_share"] if r["days_read"] else "n/a",
                f"{r['bands']['-1%']['median_difference']} /"
                f" {r['bands']['-1%']['share_within_10pct']}"
                if r["days_counted"]
                else "n/a",
                f"{r['bands']['1%']['median_difference']} /"
                f" {r['bands']['1%']['share_within_10pct']}"
                if r["days_counted"]
                else "n/a",
            ]
            for coin, r in c1["recorder"].items()
        ),
    )
    lines += ["How Clarification 1 was read:", ""]
    lines += [*(f"- {text}" for text in c1["readings"]), ""]
    return lines


def write_report(root: Path, commit: str) -> tuple[dict[str, Any], Path, str]:
    report = build_report(root, commit)
    folder = root / "report"
    digest = write_json(folder / "step0.json", report)
    path = folder / f"step0-{digest[:16]}.json"
    (folder / "step0.json").replace(path)
    path.with_suffix(".md").write_text(
        to_markdown(report, digest), "utf-8", newline="\n"
    )
    return report, path, digest


# ---- command line --------------------------------------------------------------------


def add_command(commands: Any) -> None:
    step = commands.add_parser(
        "orderflow-step0",
        help="futures-orderflow-full-v1 step 0: validate the two free order-book"
        " sources (data checks only; no return, signal or outcome).",
    )
    step.add_argument("--stage", required=True, choices=("coverage", "run", "report"))
    step.add_argument(
        "--data",
        type=Path,
        help="Full path of the data folder (default:"
        " TRADING_PLATFORM_ORDERFLOW_DATA_DIR, environment or .env; no other default)",
    )
    step.add_argument("--env-file", type=Path, default=Path(".env"))
    step.add_argument(
        "--licence-read",
        help="coverage: one line saying what source B's terms allow, after reading"
        " https://www.cryptohftdata.com/terms",
    )
    step.add_argument(
        "--source",
        choices=("A", "B", "D", "R"),
        help="run: which job (R: bookDepth against the recorder, Clarification 1)",
    )
    chosen = step.add_mutually_exclusive_group()
    chosen.add_argument("--worker", type=int, choices=range(1, 6), help="run: a pair")
    step.add_argument(
        "--pairs",
        help="run, with --worker: which coins each worker reads. 'step0' (the"
        " default here), 'balanced', or five '+'-joined groups separated by"
        " commas. Workload only: it changes no rule, day or label",
    )
    chosen.add_argument("--coins", help="run: comma-separated coins")
    step.add_argument(
        "--max-days", type=int, help="run: new days a coin, then stop (to measure)"
    )
    step.add_argument(
        "--recorder-archive",
        type=Path,
        help="run D: the raw recorder archive (default: RECORDER_RAW_ARCHIVE_DIR)",
    )
    step.add_argument(
        "--recorder-summaries",
        type=Path,
        help="run D: pulled recorder summaries (default: the recorder-pull folder)",
    )


def _separate(root: Path, other: Path) -> None:
    mine, theirs = root.resolve(), other.resolve()
    if mine == theirs or mine in theirs.parents or theirs in mine.parents:
        raise Step0Error("the data folder and the recorder archive must be separate")


def run_stage(args: argparse.Namespace, root: Path, commit: str) -> int:
    if args.pairs and not args.worker:
        raise Step0Error("--pairs is only used with --worker")
    pairs = rules.worker_pairs(args.pairs)  # step 0's default: its running pairs
    coins = pairs[args.worker - 1] if args.worker else rules.coins_of(args.coins)
    if args.source is None:
        raise Step0Error("--stage run needs --source A, B, D or R")
    if args.max_days is not None and args.max_days < 1:
        raise Step0Error("--max-days must be at least 1")
    coverage = read_coverage(root)
    context = jobs.Context(root, Http(), commit)
    if args.source in ("B", "D"):
        context.vendor = open_vendor(Http(), args.env_file)
    summary_root = args.recorder_summaries or default_dest(args.env_file)
    if args.source in ("D", "R"):
        context.archive = archive_dir(args.recorder_archive, args.env_file)
        if context.archive is None or not context.archive.is_dir():
            raise Step0Error("the recorder's raw archive is not set or not there")
        _separate(root, context.archive)
    for coin in coins:
        if args.source == "R":  # Clarification 1, 2g
            if coin in rules.RECORDER_COINS:
                assert context.archive is not None
                run_recorder_bands(context, summary_root, coin)
            continue
        if args.source == "D":
            if coin not in rules.RECORDER_COINS:
                continue
            assert context.archive is not None
            days, refused = jobs.recorder_days(context.archive, summary_root, coin)
            for name, reason in refused.items():
                print(f"D {coin} {name}: recorder day not used ({reason})")
            if len(days) < T["recorder_days_min"]:
                print(f"D {coin}: only {len(days)} usable recorder days, 3 needed")
        elif not covers(coverage, args.source, coin):
            print(f"{args.source} {coin}: not covered, skipped")
            continue
        elif args.source == "B":  # Clarification 2: the sample, and the 1st and 15th
            days = rules.b_run_days(coin)
        else:
            days = rules.window_days(args.source, coin)
        for day, result in jobs.run_days(
            context, args.source, coin, days, args.max_days
        ):
            state = "" if result.get("valid", True) else f" {result['reasons']}"
            print(
                f"{args.source} {coin} {day}: {result['bytes']} bytes,"
                f" {result['total_seconds']} s{state}",
                flush=True,
            )
    return 0


def run_recorder_bands(context: jobs.Context, summary_root: Path, coin: str) -> int:
    """2g: recorder days that pass their own check, in date order, until 3
    count. Returns the days counted. The archive is only read."""
    assert context.archive is not None
    days, refused = jobs.recorder_days_c1(context.archive, summary_root, coin)
    for name, reason in refused.items():
        print(f"R {coin} {name}: recorder day not used ({reason})")
    counted = 0
    for day in days:
        if counted >= rules.C1["recorder_counted_days_min"]:
            break
        for _, result in jobs.run_days(context, "R", coin, [day]):
            print(
                f"R {coin} {day}: {result['bytes']} bytes, {result['total_seconds']} s,"
                f" counts: {result['day_counts']}",
                flush=True,
            )
        path = jobs.result_path(context.root, "R", coin, day)
        counted += bool(json.loads(path.read_text("utf-8"))["day_counts"])
    if counted < rules.C1["recorder_counted_days_min"]:
        print(f"R {coin}: {counted} recorder days count, 3 needed")
    return counted


def run_command(args: argparse.Namespace) -> int:
    try:
        rules.check_rules()
        commit = code_commit(run_git(Path(__file__).resolve().parent))
        root = data_dir(args.data, args.env_file)
        if args.stage == "coverage":
            if not (args.licence_read or "").strip():
                raise Step0Error(
                    "read https://www.cryptohftdata.com/terms first, then pass"
                    ' --licence-read "<what it allows, in one line>"'
                )
            check_space(root)
            document = run_coverage(
                root,
                Http(),
                open_vendor(Http(), args.env_file),
                args.licence_read.strip(),
                datetime.now(UTC),
            )
            for coin, entry in document["coins"].items():
                print(
                    f"{coin}: bookDepth {entry['bookDepth']['first']} to"
                    f" {entry['bookDepth']['last']}, metrics"
                    f" {entry['metrics']['first']}, source B"
                    f" {entry['b_first_day'] or 'not covered'}"
                )
            print("wrote coverage.json in the data folder: post these lines on #516")
            return 0
        if args.stage == "run":
            return run_stage(args, root, commit)
        report, path, digest = write_report(root, commit)
    except (Step0Error, ProvenanceError) as exc:
        print(f"stopped (fail closed): {exc}", file=sys.stderr)
        return 2
    for source, outcomes in report["outcomes"].items():
        print(f"{source}: " + ", ".join(f"{c} {o}" for c, o in outcomes.items()))
    print(f"needs review: {', '.join(report['needs_review']) or 'nothing'}")
    c3 = report["clarification_3"]
    usable = c3["usable_coins_source_a"]
    print(
        "final labels after Clarification 3 (source A; source B is dropped from"
        " the study): "
        + ", ".join(f"{c} {o}" for c, o in c3["final_labels_source_a"].items())
    )
    print(f"usable coins: {len(usable)} ({', '.join(usable) or 'none'}); 6 needed")
    print(f"wrote report/{path.name} and .md in the data folder; sha256 {digest}")
    return 0
