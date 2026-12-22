"""futures-orderflow-full-v1 step 0: four read-only diagnostic checks.

Approved in ``owner-answer:step0-diagnostic-checks`` on #516, from the review of
the step 0 report (``claude-review:full-orderflow-step0``). They are **data
validation only**: no return, score, signal or outcome is computed, no step 0
threshold, label, result or report is read for anything but choosing days, and
none is changed. Each check looks at a few days of one or two coins.

1. **Source A, aggTrades against klines.** Per minute: the kline's trade count
   and taker-buy and taker-sell volume against what the aggTrades rows of that
   minute cover (each row's first to last trade id), with the timestamp unit
   and the minute alignment checked explicitly.
2. **Source B, backward files.** Every place an hourly file's event time steps
   back: date, hour file, row, the times before and after, the size of the
   step, and the message types involved.
3. **Source B, when the book is known.** For every hourly file: when its
   checkpoints and exchange snapshots occur, whether the step 0 reader loses
   the book at the file boundary, and what "book known" would be if the book
   carried across it.
4. **Source B against our recorder at the same exchange update id** (not the
   same second): the best 10 levels a side and the band totals.

Each check writes one ``.json`` and one ``.md`` under ``report/diagnostics/`` in
the step 0 data folder. Raw files are downloaded into a temporary folder of
their own and deleted as soon as they are read, as in step 0. Step 0's
``results/``, manifests and reports are never written.
"""

from __future__ import annotations

import argparse
import heapq
import json
import shutil
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.recorder import summaries
from trading_platform_api.recorder.archive import archive_dir
from trading_platform_api.research import orderflow0_book as book
from trading_platform_api.research import orderflow0_jobs as jobs
from trading_platform_api.research import orderflow0_rules as rules
from trading_platform_api.research.orderflow0_rules import Step0Error, T, scaled
from trading_platform_api.research.orderflow0_sources import (
    FLOOR_BYTES,
    Http,
    Vendor,
    check_space,
    data_dir,
    fetch_archive,
    open_vendor,
    write_json,
    zip_rows,
)
from trading_platform_api.research.provenance import (
    ProvenanceError,
    code_commit,
    run_git,
)

STUDY = "futures-orderflow-full-v1"
KIND = "step 0 diagnostic: read-only data validation; no outcome, score or signal"
APPROVAL = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7922247636"
)
FOLDER = Path("report") / "diagnostics"
COINS = ("BTCUSDT", "ETHUSDT")
NAMES = {
    1: "aggtrades-vs-klines",
    2: "backward-files",
    3: "book-known",
    4: "recorder-same-update-id",
}
DEFAULT_DAYS = {1: 2, 2: 5, 3: 2, 4: 3}
LISTED = 60  # rows shown in a .md table; every row is in the .json
MINUTES, MINUTE_MS, HOUR_MS = jobs.MINUTES, jobs.MINUTE_MS, book.HOUR_MS


def stamp(ms: int) -> str:
    """UTC, to the millisecond."""
    moment = datetime.fromtimestamp(ms / 1000, UTC)
    return moment.strftime("%Y-%m-%d %H:%M:%S.") + f"{ms % 1000:03d}"


def percent(part: int, whole: int) -> str:
    if not whole:
        return "n/a"
    return f"{Decimal(100 * part) / whole:.2f}%"


def plain(found: Mapping[str, Any]) -> str:
    return ", ".join(f"{name} {value:,}" for name, value in found.items()) or "none"


def as_percent(share: str | None) -> str:
    """A share kept as step 0 keeps it ("0.2") shown as a percentage."""
    return "n/a" if share is None else f"{(Decimal(share) * 100).normalize() + 0:f}%"


def amount(units: int) -> str:
    """An exact size or volume (held in 1e-8 units) as plain text."""
    return format((Decimal(units) / 10**8).normalize() + 0, "f")


@contextmanager
def scratch(root: Path, name: str, floor: int) -> Iterator[Path]:
    """A temporary folder of this tool's own, removed afterwards; a raw file
    must never stay behind unnoticed."""
    check_space(root, floor)
    tmp = root / "tmp" / f"diagnostic-{name}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        yield tmp
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if tmp.exists():
            raise Step0Error(f"TEMP_NOT_DELETED: {tmp.name} still holds a raw file")


# ---- which days ----------------------------------------------------------------------


def step0_results(root: Path, source: str, coin: str) -> dict[date, dict[str, Any]]:
    """Step 0's stored day results, read only (to choose days, nothing else)."""
    found: dict[date, dict[str, Any]] = {}
    for path in sorted((root / "results" / source / coin).glob("*.json")):
        found[date.fromisoformat(path.stem)] = json.loads(path.read_text("utf-8"))
    return found


def affected_days(check: int, root: Path, coin: str) -> list[date]:
    """The days step 0's own results point to for this check."""
    if check == 1:  # sampled days where aggTrades against klines did not pass
        return [
            day
            for day, r in step0_results(root, "A", coin).items()
            if r.get("agg_kline") and not r["agg_kline"].get("passes")
        ]
    b = step0_results(root, "B", coin)
    if check == 2:  # days with a backward file
        return [day for day, r in b.items() if r.get("backward_files")]
    if check == 3:  # days with every hourly file and the book not known all day
        return [
            day
            for day, r in b.items()
            if not r.get("missing_files") and r.get("known_seconds", 0) < book.SECONDS
        ]
    return sorted(step0_results(root, "D", coin))  # the recorder days step 0 used


def choose_days(
    check: int, root: Path, coin: str, given: Sequence[date], limit: int
) -> tuple[list[date], str]:
    if given:
        return list(given), "given with --days"
    found = affected_days(check, root, coin)
    if not found:
        raise Step0Error(
            f"NO_AFFECTED_DAY: step 0's results name no day for check {check} on"
            f" {coin}; give the days with --days"
        )
    note = f"the first {min(limit, len(found))} of {len(found)} days step 0 points to"
    return found[:limit], note


# ---- check 1: aggTrades against klines -----------------------------------------------

UNITS = ((10**11, "s"), (10**14, "ms"), (10**17, "us"), (10**20, "ns"))
TO_MS = {
    "s": Decimal(1000),
    "ms": Decimal(1),
    "us": Decimal("0.001"),
    "ns": Decimal("0.000001"),
}


def time_unit(value: int) -> str:
    """Seconds, milliseconds, microseconds or nanoseconds, by magnitude."""
    return next((name for limit, name in UNITS if value < limit), "unknown")


def to_ms(value: int, unit: str) -> int:
    if unit not in TO_MS:
        raise Step0Error("UNEXPECTED_LAYOUT: a timestamp of unknown unit")
    return int(value * TO_MS[unit])  # floor: the millisecond the instant is in


@dataclass
class AggDay:
    """What the aggTrades rows cover, per minute, after the unit is known."""

    rows: list[int] = field(default_factory=lambda: [0] * MINUTES)
    trades: list[int] = field(default_factory=lambda: [0] * MINUTES)
    buy: list[int] = field(default_factory=lambda: [0] * MINUTES)
    sell: list[int] = field(default_factory=lambda: [0] * MINUTES)
    missing_ids: list[int] = field(default_factory=lambda: [0] * MINUTES)
    units: dict[str, int] = field(default_factory=dict)
    total_rows: int = 0
    outside_day: int = 0
    time_backward: int = 0
    id_backward: int = 0
    overlapping_ids: int = 0
    on_the_minute: int = 0
    in_last_ms: int = 0
    ids: tuple[int, int] | None = None


def read_agg(path: Path, day: date) -> AggDay:
    found, start = AggDay(), jobs.day_start_ms(day)
    last_time = last_agg = last_raw = None
    first_raw = 0
    for row in zip_rows(path, "agg_trade_id"):
        if len(row) != 7:
            raise Step0Error(f"{path.name}: expected 7 columns, got {len(row)}")
        agg, first, last, raw_time = (int(row[i]) for i in (0, 3, 4, 5))
        unit = time_unit(raw_time)
        found.units[unit] = found.units.get(unit, 0) + 1
        moment = to_ms(raw_time, unit)
        found.total_rows += 1
        if last_time is not None and moment < last_time:
            found.time_backward += 1
        if last_agg is not None and agg <= last_agg:
            found.id_backward += 1
        gap = 0 if last_raw is None else first - last_raw - 1
        if last_raw is None:
            first_raw = first
        last_time, last_agg, last_raw = moment, agg, last
        offset = moment - start
        if not 0 <= offset < book.DAY_MS:
            found.outside_day += 1
            continue
        minute = offset // MINUTE_MS
        found.rows[minute] += 1
        found.trades[minute] += last - first + 1
        size = scaled(row[2])
        seller = row[6].strip().lower() == "true"  # the buyer was the maker
        (found.sell if seller else found.buy)[minute] += size
        if gap > 0:
            found.missing_ids[minute] += gap
        elif gap < 0:
            found.overlapping_ids += 1
        found.on_the_minute += offset % MINUTE_MS == 0
        found.in_last_ms += offset % MINUTE_MS == MINUTE_MS - 1
    if last_raw is not None:
        found.ids = (first_raw, last_raw)
    return found


@dataclass
class KlineDay:
    count: dict[int, int] = field(default_factory=dict)
    volume: dict[int, int] = field(default_factory=dict)
    taker_buy: dict[int, int] = field(default_factory=dict)
    units: dict[str, int] = field(default_factory=dict)
    off_the_minute: int = 0
    outside_day: int = 0
    rows: int = 0


def read_kline(path: Path, day: date) -> KlineDay:
    found, start = KlineDay(), jobs.day_start_ms(day)
    for row in zip_rows(path, "open_time"):
        if len(row) < 11:
            raise Step0Error(f"{path.name}: expected 12 columns, got {len(row)}")
        raw = int(row[0])
        unit = time_unit(raw)
        found.units[unit] = found.units.get(unit, 0) + 1
        found.rows += 1
        minute, odd = divmod(to_ms(raw, unit) - start, MINUTE_MS)
        found.off_the_minute += bool(odd)
        if not 0 <= minute < MINUTES:
            found.outside_day += 1
            continue
        found.count[minute] = int(row[8])
        found.volume[minute] = scaled(row[5])
        found.taker_buy[minute] = scaled(row[9])
    return found


PATTERNS = {
    "NO_KLINE": "the klines file has no row for the minute",
    "MISSING_IDS": "the kline has exactly as many more trades as the trade ids "
    "the aggTrades rows skip in that minute",
    "EDGE_OF_MINUTE": "the difference is cancelled exactly by the minute beside "
    "it: trades counted on the other side of the minute's edge",
    "TAKER_SIDE_ONLY": "same trade count and volume; only the taker-buy part differs",
    "VOLUME_ONLY": "same trade count; the volume differs",
    "KLINE_HAS_MORE_TRADES": "the kline counts more trades than the rows cover",
    "AGGTRADES_HAS_MORE_TRADES": "the rows cover more trades than the kline counts",
}


def compare_minutes(agg: AggDay, kline: KlineDay) -> dict[str, Any]:
    """Exact comparison, minute by minute, and the pattern of each mismatch."""
    deltas: list[tuple[int, int, int] | None] = []
    for minute in range(MINUTES):
        if minute not in kline.count:
            deltas.append(None)
            continue
        total = agg.buy[minute] + agg.sell[minute]
        deltas.append(
            (
                agg.trades[minute] - kline.count[minute],
                total - kline.volume[minute],
                agg.buy[minute] - kline.taker_buy[minute],
            )
        )
    zero = (0, 0, 0)

    def cancels(minute: int, other: int) -> bool:
        a, b = deltas[minute], deltas[other] if 0 <= other < MINUTES else None
        return (
            a is not None and b is not None and a != zero and a == tuple(-x for x in b)
        )

    patterns: dict[str, int] = {}
    listed = []
    exact = 0
    for minute, delta in enumerate(deltas):
        if delta == zero:
            exact += 1
            continue
        if delta is None:
            pattern = "NO_KLINE"
        elif agg.missing_ids[minute] and -delta[0] == agg.missing_ids[minute]:
            pattern = "MISSING_IDS"
        elif cancels(minute, minute + 1) or cancels(minute, minute - 1):
            pattern = "EDGE_OF_MINUTE"
        elif delta[0] == 0 and delta[1] == 0:
            pattern = "TAKER_SIDE_ONLY"
        elif delta[0] == 0:
            pattern = "VOLUME_ONLY"
        else:
            pattern = (
                "KLINE_HAS_MORE_TRADES" if delta[0] < 0 else "AGGTRADES_HAS_MORE_TRADES"
            )
        patterns[pattern] = patterns.get(pattern, 0) + 1
        total = agg.buy[minute] + agg.sell[minute]
        listed.append(
            {
                "minute": f"{minute // 60:02d}:{minute % 60:02d}",
                "pattern": pattern,
                "kline_trades": kline.count.get(minute),
                "covered_trades": agg.trades[minute],
                "skipped_trade_ids": agg.missing_ids[minute],
                "kline_volume": amount(kline.volume[minute]) if delta else None,
                "covered_volume": amount(total),
                "kline_taker_buy": amount(kline.taker_buy[minute]) if delta else None,
                "covered_taker_buy": amount(agg.buy[minute]),
                "kline_taker_sell": amount(
                    kline.volume[minute] - kline.taker_buy[minute]
                )
                if delta
                else None,
                "covered_taker_sell": amount(agg.sell[minute]),
            }
        )
    known = [d for d in deltas if d is not None]
    return {
        "minutes": MINUTES,
        "exact": exact,
        "exact_share": percent(exact, MINUTES),
        "patterns": dict(sorted(patterns.items())),
        "kline_volume_never_smaller": all(d[1] <= 0 for d in known),
        "day_totals": {
            "kline_trades": sum(kline.count.values()),
            "covered_trades": sum(agg.trades),
            "kline_volume": amount(sum(kline.volume.values())),
            "covered_volume": amount(sum(agg.buy) + sum(agg.sell)),
            "kline_taker_buy": amount(sum(kline.taker_buy.values())),
            "covered_taker_buy": amount(sum(agg.buy)),
            "equal": sum(d[0] for d in known) == 0
            and sum(d[1] for d in known) == 0
            and sum(d[2] for d in known) == 0
            and len(known) == MINUTES,
        },
        "mismatches": listed,
    }


def check1_day(http: Http, tmp: Path, coin: str, day: date) -> dict[str, Any]:
    result: dict[str, Any] = {"coin": coin, "day": day.isoformat()}
    parsed: dict[str, Any] = {}
    step0: dict[str, Any] = {}
    for kind, reader, theirs in (
        ("aggTrades", read_agg, jobs.read_agg_trades),
        ("klines", read_kline, jobs.read_klines),
    ):
        file = fetch_archive(http, tmp, kind, coin, day)
        if file.path is None:
            return result | {"status": f"{file.status} {kind}"}
        try:
            parsed[kind] = reader(file.path, day)
            try:  # step 0's own reader on the same file, for comparison
                step0[kind] = theirs(file.path, day)
            except Step0Error as exc:
                step0[kind] = str(exc)
        finally:
            file.path.unlink(missing_ok=True)
    agg, kline = parsed["aggTrades"], parsed["klines"]
    ours, theirs_k = step0["aggTrades"], step0["klines"]
    if isinstance(ours, str) or isinstance(theirs_k, str):
        reading: dict[str, Any] = {
            "stopped": ours if isinstance(ours, str) else theirs_k
        }
    else:
        found = jobs.agg_against_klines(ours, theirs_k)
        reading = {
            "minutes_within_tolerance": found["volume_agrees"],
            "tolerance": str(T["agg_kline_tolerance"]),
            "rows_outside_the_day": ours.minutes.outside_day,
        }
    return result | {
        "status": "OK",
        "timestamp_units": {"aggTrades": agg.units, "klines": kline.units},
        "aggtrades": {
            "rows": agg.total_rows,
            "first_and_last_trade_id": agg.ids,
            "rows_outside_the_day": agg.outside_day,
            "rows_with_time_before_the_row_above": agg.time_backward,
            "rows_with_id_not_above_the_row_above": agg.id_backward,
            "rows_overlapping_earlier_trade_ids": agg.overlapping_ids,
            "skipped_trade_ids": sum(agg.missing_ids),
            "rows_exactly_on_a_minute": agg.on_the_minute,
            "rows_in_a_minutes_last_millisecond": agg.in_last_ms,
        },
        "klines": {
            "rows": kline.rows,
            "rows_not_on_a_whole_minute": kline.off_the_minute,
            "rows_outside_the_day": kline.outside_day,
        },
        "step0_reading": reading,
        **compare_minutes(agg, kline),
    }


def check1_words(days: Sequence[Mapping[str, Any]]) -> list[str]:
    done = [d for d in days if d["status"] == "OK"]
    if not done:
        return ["- No day could be read (files missing): nothing is concluded."]
    minutes = sum(d["minutes"] for d in done)
    exact = sum(d["exact"] for d in done)
    patterns: dict[str, int] = {}
    for d in done:
        for name, count in d["patterns"].items():
            patterns[name] = patterns.get(name, 0) + count
    units = {u for d in done for kind in d["timestamp_units"].values() for u in kind}
    lines = [
        f"- **{exact:,} of {minutes:,} minutes ({percent(exact, minutes)}) match "
        "exactly**: the kline's trade count, volume and taker-buy volume equal what "
        "the aggTrades rows of that minute cover.",
    ]
    if units == {"ms"}:
        lines.append(
            "- Every timestamp in both files is in milliseconds; none in "
            "microseconds. The unit is not the cause."
        )
    else:
        lines.append(
            f"- **Timestamp units found: {', '.join(sorted(units))}.** Step 0 "
            "reads milliseconds, so a file in another unit is misread there. "
            "Here every time was converted before comparing."
        )
    if not patterns:
        lines.append("- No minute differs on these days.")
    for name, count in sorted(patterns.items(), key=lambda item: -item[1]):
        lines.append(f"- {count:,} mismatching minutes: {PATTERNS[name]}.")
    totals = [d["day_totals"]["equal"] for d in done]
    lines.append(
        f"- Whole-day totals equal on {sum(totals)} of {len(done)} days. The kline "
        "volume is never the smaller one on "
        f"{sum(d['kline_volume_never_smaller'] for d in done)} of {len(done)} days."
    )
    lines.append(
        "- No outcome, score or signal is computed. Step 0's results and "
        "labels are unchanged."
    )
    return lines


# ---- source B: the hourly files, read as step 0 reads them ---------------------------


@dataclass
class HourFile:
    hour: int
    name: str
    status: str
    rows: int = 0
    duplicate_rows: int = 0


def kind_of(message: book.Message) -> str:
    if not message.snapshot:
        return "update"
    return "checkpoint snapshot" if book.is_checkpoint(message) else "exchange snapshot"


def hour_messages(
    vendor: Vendor, tmp: Path, coin: str, day: date, hour: int
) -> tuple[HourFile, Iterator[tuple[int, book.Message]]]:
    """One hourly order-book file as step 0 reads it (same reader, same removal
    of exact duplicate rows), each message with the row it starts at. The raw
    file is deleted as soon as it is in memory."""
    file = vendor.fetch(tmp, "orderbook", coin, day, hour)
    if file.path is None:
        return HourFile(hour, file.name, file.status), iter(())
    try:
        table, _ = book.read_table(file.path, book.BOOK_COLUMNS)
    finally:
        file.path.unlink(missing_ok=True)
    duplicates, rows = book.unique_rows(table)
    seen = [0]

    def counted() -> Iterator[tuple[Any, ...]]:
        for row in rows:
            seen[0] += 1
            yield row

    def positioned() -> Iterator[tuple[int, book.Message]]:
        start = 0
        for message in book.messages(counted(), coin):
            yield start, message
            start = seen[0] - 1  # the next message's first row is already read

    return HourFile(hour, file.name, "OK", table.num_rows, duplicates), positioned()


# ---- check 2: backward files ---------------------------------------------------------


def check2_day(vendor: Vendor, tmp: Path, coin: str, day: date) -> dict[str, Any]:
    """Every backward step of event time inside an hourly file. Step 0 counts a
    file as backward when an update is earlier than the update before it; steps
    that involve a snapshot are listed too, marked as not counted there."""
    files, steps = [], []
    for hour in range(24):
        file, stream = hour_messages(vendor, tmp, coin, day, hour)
        previous: book.Message | None = None  # the message before, of any type
        update: book.Message | None = None  # the update before
        counted = other = widest = 0
        for number, (row, message) in enumerate(stream):
            entry = None
            if (
                not message.snapshot
                and update is not None
                and message.time_ms < update.time_ms
            ):
                entry, before, by_step0 = "update", update, True
                counted += 1
            elif previous is not None and message.time_ms < previous.time_ms:
                entry, before, by_step0 = kind_of(message), previous, False
                other += 1
            if entry is not None:
                back = before.time_ms - message.time_ms
                widest = max(widest, back)
                ids: dict[str, Any] = {}
                if not message.snapshot and update is not None:
                    chained = message.previous == update.final
                    ids = {
                        "update_before_final_id": update.final,
                        "first_id": message.first,
                        "final_id": message.final,
                        "previous_final_id": message.previous,
                        "ids_in_order": bool(
                            message.final is not None
                            and update.final is not None
                            and message.final > update.final
                        ),
                        "chains_to_the_update_before": chained,
                    }
                steps.append(
                    {
                        "coin": coin,
                        "day": day.isoformat(),
                        "hour": hour,
                        "file": file.name,
                        "message_number": number,
                        "row": row,
                        "rows_in_file": file.rows - file.duplicate_rows,
                        "message_type": kind_of(message),
                        "type_before": kind_of(before),
                        "event_time_before": stamp(before.time_ms),
                        "event_time_after": stamp(message.time_ms),
                        "step_back_ms": back,
                        "counted_by_step0": by_step0,
                        **ids,
                    }
                )
            if not message.snapshot:
                update = message
            previous = message
        files.append(
            {
                "hour": hour,
                "file": file.name,
                "status": file.status,
                "backward_by_step0_rule": counted > 0,
                "backward_steps_between_updates": counted,
                "backward_steps_involving_a_snapshot": other,
                "largest_step_back_ms": widest,
            }
        )
    return {
        "coin": coin,
        "day": day.isoformat(),
        "backward_files": sum(f["backward_by_step0_rule"] for f in files),
        "files": files,
        "steps": steps,
    }


def check2_words(days: Sequence[Mapping[str, Any]]) -> list[str]:
    files = sum(d["backward_files"] for d in days)
    steps = [s for d in days for s in d["steps"] if s["counted_by_step0"]]
    lines = [
        f"- **{files} hourly files are backward by step 0's rule** (an update "
        f"earlier than the update before it), on {sum(bool(d['backward_files']) for d in days)} "
        f"of the {len(days)} coin-days looked at; {len(steps):,} backward steps in all."
    ]
    by_day: dict[str, int] = {}
    for d in days:
        if d["backward_files"]:
            by_day[d["day"]] = by_day.get(d["day"], 0) + d["backward_files"]
    if by_day:
        lines.append(
            "- By date: "
            + ", ".join(f"{day} ({n} files)" for day, n in sorted(by_day.items()))
            + "."
        )
    if steps:
        backs = sorted(s["step_back_ms"] for s in steps)
        ordered = sum(s["ids_in_order"] for s in steps)
        chained = sum(s["chains_to_the_update_before"] for s in steps)
        lines += [
            f"- Size of the step back: smallest {backs[0]:,} ms, middle "
            f"{backs[len(backs) // 2]:,} ms, largest {backs[-1]:,} ms.",
            f"- In {ordered:,} of {len(steps):,} steps the update ids are still in "
            f"order, and in {chained:,} the update still follows directly from the "
            "one before it. A book is rebuilt from update ids, not from event time.",
        ]
    other = sum(1 for d in days for s in d["steps"] if not s["counted_by_step0"])
    lines.append(
        f"- {other:,} more backward steps involve a snapshot; step 0 does "
        "not count those."
    )
    lines.append(
        "- No outcome, score or signal is computed. Step 0's results and "
        "labels are unchanged."
    )
    return lines


# ---- check 3: when the book is known -------------------------------------------------


class Carried(book.Rebuilder):
    """Step 0's reader with one change: while the book is known, an hourly
    checkpoint is not loaded, so the book carries across the file boundary and
    stays proven by the chain of update ids alone."""

    def _snapshot(self, message: book.Message) -> None:
        if self.known and book.is_checkpoint(message):
            return
        super()._snapshot(message)


@dataclass
class HourBook:
    known: list[int] = field(default_factory=lambda: [0] * 24)
    first: list[int | None] = field(default_factory=lambda: [None] * 24)

    def second(self, index: int, bids: Any, asks: Any) -> None:
        if bids and asks:
            hour = index // 3600
            self.known[hour] += 1
            if self.first[hour] is None:
                self.first[hour] = index % 3600


def relation(message: book.Message, last: int) -> str:
    """How the first update after a snapshot stands to the snapshot's id."""
    if message.previous == last:
        return "CHAINS"  # it names the snapshot's id as the update before it
    if message.first is not None and message.first <= last:
        return "BRIDGES"  # it spans the snapshot's id
    return "GAP"


def check3_day(vendor: Vendor, tmp: Path, coin: str, day: date) -> dict[str, Any]:
    start = jobs.day_start_ms(day)
    as_step0, carried = HourBook(), HourBook()
    reader = book.Rebuilder(start, as_step0.second)
    other = Carried(start, carried.second)
    hours = []
    last_final: int | None = None  # the final id of the last update of the file before
    for hour in range(24):
        file, stream = hour_messages(vendor, tmp, coin, day, hour)
        at_hour = start + hour * HOUR_MS
        entry: dict[str, Any] = {
            "hour": hour,
            "file": file.name,
            "status": file.status,
            "book_known_before_the_file": reader.known,
            "snapshots": [],
            "losses": [],
            "first_update_follows_the_file_before": None,
        }
        if file.status != "OK":
            for each in (reader, other):
                each.lose("MISSING_HOUR", at_hour)
            hours.append(entry)
            last_final = None
            continue
        awaiting: dict[str, Any] | None = None  # the snapshot whose next update is due
        first_update = True
        for _, message in stream:
            known, last, gaps = reader.known, reader.last_id, len(reader.gaps)
            reader.feed(message)
            other.feed(message)
            offset = (message.time_ms - at_hour) / 1000
            if message.snapshot:
                awaiting = {
                    "kind": kind_of(message),
                    "at": stamp(message.time_ms),
                    "second_of_hour": round(offset, 3),
                    "bid_levels": sum(
                        s == "bid" and q > 0 for s, _, q in message.levels
                    ),
                    "ask_levels": sum(
                        s == "ask" and q > 0 for s, _, q in message.levels
                    ),
                    "book_known_before": known,
                    "continues_the_book": bool(known and message.last == last),
                    "id_minus_the_books_id": (
                        message.last - last
                        if known and last is not None and message.last is not None
                        else None
                    ),
                    "next_update": None,
                    "book_known_after_next_update": None,
                }
                entry["snapshots"].append(awaiting)
            else:
                if first_update:
                    first_update = False
                    if last_final is not None:
                        entry["first_update_follows_the_file_before"] = (
                            message.previous == last_final
                        )
                if (
                    awaiting is not None
                    and last is not None
                    and message.final is not None
                    and message.final > last
                ):
                    awaiting["next_update"] = relation(message, last)
                    awaiting["book_known_after_next_update"] = reader.known
                    awaiting = None
                last_final = message.final
            if len(reader.gaps) > gaps:
                lost = reader.gaps[-1]
                entry["losses"].append(
                    {
                        "at": stamp(message.time_ms),
                        "second_of_hour": round(offset, 3),
                        "reason": lost.reason,
                        "message_type": kind_of(message),
                    }
                )
        hours.append(entry)
    reader.finish()
    other.finish()
    for hour, entry in enumerate(hours):
        first = entry["snapshots"][0] if entry["snapshots"] else None
        entry["known_seconds_step0"] = as_step0.known[hour]
        entry["first_known_second_step0"] = as_step0.first[hour]
        entry["known_seconds_if_carried"] = carried.known[hour]
        entry["first_known_second_if_carried"] = carried.first[hour]
        # The first snapshot replaced a known book (the reader let go of the
        # book it had and loaded the snapshot), and whether the book was then
        # lost at the first update after that snapshot.
        entry["first_snapshot_replaced_a_known_book"] = bool(
            first is not None
            and first["book_known_before"]
            and not first["continues_the_book"]
        )
        entry["dropped_at_the_file_boundary"] = bool(
            entry["book_known_before_the_file"]
            and first is not None
            and first["book_known_after_next_update"] is False
        )
    return {
        "coin": coin,
        "day": day.isoformat(),
        "known_seconds_step0": sum(as_step0.known),
        "known_seconds_if_carried": sum(carried.known),
        "seconds": book.SECONDS,
        "gaps_step0": [
            {"from": stamp(g.start_ms), "reason": g.reason, "cause": g.cause}
            for g in reader.gaps
        ],
        "hours": hours,
    }


def check3_words(days: Sequence[Mapping[str, Any]]) -> list[str]:
    seconds = sum(d["seconds"] for d in days)
    known = sum(d["known_seconds_step0"] for d in days)
    carried = sum(d["known_seconds_if_carried"] for d in days)
    hours = [h for d in days for h in d["hours"] if h["status"] == "OK"]
    was_known = [h for h in hours if h["book_known_before_the_file"]]
    dropped = [h for h in was_known if h["dropped_at_the_file_boundary"]]
    firsts = [h["snapshots"][0] for h in hours if h["snapshots"]]
    continuing = sum(s["continues_the_book"] for s in firsts)
    follows = [h["first_update_follows_the_file_before"] for h in hours]
    starts = sorted(
        h["first_known_second_step0"]
        for h in hours
        if h["first_known_second_step0"] is not None
    )
    lines = [
        f"- **Step 0's reader knows the book for {percent(known, seconds)} of the "
        f"time on these days. If the book carried across the hourly file boundary "
        f"it would be {percent(carried, seconds)}.**",
        f"- Of {len(was_known)} hourly files that began with the book known, the "
        f"reader **lost the book at the file boundary in {len(dropped)}** (it was "
        "no longer known after the first update that followed the file's first "
        f"snapshot). In {sum(h['first_snapshot_replaced_a_known_book'] for h in hours)} "
        "files the first snapshot replaced a book that was known.",
        f"- The first snapshot of a file carries the book's own update id in "
        f"{continuing} of {len(firsts)} files. The first update of a file follows "
        f"directly from the last update of the file before in "
        f"{sum(f is True for f in follows)} of {sum(f is not None for f in follows)} files.",
    ]
    if starts:
        lines.append(
            "- Within an hour the book first becomes known (step 0's reading) at "
            f"second {starts[0]} at the earliest, {starts[len(starts) // 2]} in the "
            f"middle and {starts[-1]} at the latest; in {24 * len(days) - len(starts)} "
            "hours it never does."
        )
    kinds: dict[str, int] = {}
    for h in hours:
        for s in h["snapshots"]:
            kinds[s["kind"]] = kinds.get(s["kind"], 0) + 1
    lines.append(
        "- Snapshots seen: "
        + (", ".join(f"{n} {k}s" for k, n in sorted(kinds.items())) or "none")
        + "."
    )
    lines.append(
        '- This check changes no rule: which event makes a book "known" '
        "is for the clarification. No outcome, score or signal is computed."
    )
    return lines


# ---- check 4: source B against our recorder at the same update id --------------------

State = tuple[int, int, Any]  # update id, event time (ms), the live book


class IdBook(jobs.SecondBook):
    """The recorder's own book replay; nothing is read at whole seconds and
    nothing is written."""

    def _read(self) -> None:
        return None


def recorder_states(archive: Path, coin: str, day: date) -> Iterator[State]:
    """Our raw files, opened for reading only and checked against their
    manifest (as step 0's check d does): the book after each depth event."""
    name, start = day.isoformat(), jobs.day_start_ms(day)
    entries = summaries._market_entries(
        summaries.manifest_entries(archive, name), "usdm"
    )
    try:
        summaries._verified(archive, entries, required=True)
    except summaries.SummaryError as exc:
        raise Step0Error(f"RECORDER_ARCHIVE: {exc}") from None
    gaps = summaries.recorder_gaps(archive, name)
    slots = summaries._forced_slots(gaps, "usdm", coin, start, 1000, "depth")
    replay = IdBook(coin, start, slots)
    last = None
    for entry in entries:
        for record in summaries._records(archive / entry["file"]):
            summaries._dispatch(record, {}, {coin: replay})
            current = replay.current
            if current is None or not current.live or current.seq.last_u == last:
                continue
            last = current.seq.last_u
            data = record.get("msg", {}).get("data", {})
            moment = data.get("E")
            if last is None or not isinstance(moment, int):
                continue
            if not 0 <= moment - start < book.DAY_MS:
                continue  # an event of the day before or after
            if (moment - start) // 1000 in slots:
                continue  # a recorder gap: our own book is not trusted there
            yield last, moment, current


def vendor_states(vendor: Vendor, tmp: Path, coin: str, day: date) -> Iterator[State]:
    """Source B's book, by step 0's reader, after each message that leaves it
    known."""
    start = jobs.day_start_ms(day)
    reader = book.Rebuilder(start, lambda *_: None)
    last = None
    for hour in range(24):
        file, stream = hour_messages(vendor, tmp, coin, day, hour)
        if file.status != "OK":
            reader.lose("MISSING_HOUR", start + hour * HOUR_MS)
            continue
        for _, message in stream:
            reader.feed(message)
            if reader.known and reader.last_id is not None and reader.last_id != last:
                last = reader.last_id
                yield last, message.time_ms, reader


def compare_books(
    ours: Any, theirs: book.Rebuilder, size: Callable[[str], int]
) -> dict[str, Any]:
    """The two books at one update id. ``ours`` is the recorder's (levels
    inside its snapshot's range only); ``theirs`` is source B's."""
    found: dict[str, Any] = {}
    if not ours.bids or not ours.asks or not theirs.bids or not theirs.asks:
        return found
    bid, ask = max(ours.bids), min(ours.asks)
    found["best"] = (bid, ask) == (max(theirs.bids), min(theirs.asks))
    sides = (
        ("bid", ours.bids, theirs.bids, heapq.nlargest),
        ("ask", ours.asks, theirs.asks, heapq.nsmallest),
    )
    for name, mine, other, pick in sides:
        if len(mine) < 10:
            continue  # fewer than 10 levels inside the recorder's range
        a = [(p, size(mine[p])) for p in pick(10, mine)]
        b = [(p, other[p]) for p in pick(10, other)]
        found[f"top10 {name}"] = a == b
        found[f"top10 {name} sum"] = (sum(q for _, q in b), sum(q for _, q in a))
        if a != b:
            at = next(i for i in range(10) if i >= len(b) or a[i] != b[i])
            x = a[at]
            y = b[at] if at < len(b) else None
            found[f"top10 {name} first difference"] = {
                "level": at + 1,
                "recorder": [summaries._price(x[0]), amount(x[1])],
                "source_b": None
                if y is None
                else [summaries._price(y[0]), amount(y[1])],
                "kind": "same price, other size"
                if y is not None and x[0] == y[0]
                else "other price",
            }
    half = summaries.BOOK_BAND
    low = max(ours.lo, int(Decimal(bid + ask) / 2 * (1 - half)))
    high = min(ours.hi, int(Decimal(bid + ask) / 2 * (1 + half)))
    found["band bid sum"] = (
        sum(q for p, q in theirs.bids.items() if p >= low),
        sum(size(q) for p, q in ours.bids.items() if p >= low),
    )
    found["band ask sum"] = (
        sum(q for p, q in theirs.asks.items() if p <= high),
        sum(size(q) for p, q in ours.asks.items() if p <= high),
    )
    return found


MEASURES = ("top10 bid", "top10 ask")
SUMS = ("top10 bid sum", "top10 ask sum", "band bid sum", "band ask sum")


def check4_day(
    vendor: Vendor, archive: Path, tmp: Path, coin: str, day: date, every_ms: int
) -> dict[str, Any]:
    """Walk both books in update-id order and compare them where the ids are
    equal, at most once per ``every_ms`` of event time."""
    cache: dict[str, int] = {}

    def size(text: str) -> int:
        value = cache.get(text)
        if value is None:
            if len(cache) > 1 << 20:
                cache.clear()
            value = cache[text] = scaled(text)
        return value

    counts = {
        "recorder_states": 0,
        "source_b_states": 0,
        "same_update_id": 0,
        "compared": 0,
    }
    equal: dict[str, list[int]] = {name: [0, 0] for name in ("best", *MEASURES, *SUMS)}
    histograms: dict[str, rules.Histogram] = {name: {} for name in SUMS}
    examples: list[dict[str, Any]] = []
    mine, theirs = (
        recorder_states(archive, coin, day),
        vendor_states(vendor, tmp, coin, day),
    )

    def step(states: Iterator[State], name: str) -> State | None:
        state = next(states, None)
        counts[name] += state is not None
        return state

    a, b = step(mine, "recorder_states"), step(theirs, "source_b_states")
    due = -1
    while a is not None and b is not None:
        if a[0] < b[0]:
            a = step(mine, "recorder_states")
            continue
        if b[0] < a[0]:
            b = step(theirs, "source_b_states")
            continue
        counts["same_update_id"] += 1
        if a[1] >= due:
            due = a[1] - a[1] % every_ms + every_ms
            found = compare_books(a[2], b[2], size)
            if found:
                counts["compared"] += 1
                for name in ("best", *MEASURES):
                    if name in found:
                        equal[name][0] += found[name]
                        equal[name][1] += 1
                for name in SUMS:
                    if name in found:
                        theirs_sum, ours_sum = found[name]
                        equal[name][0] += theirs_sum == ours_sum
                        equal[name][1] += 1
                        rules.add(
                            histograms[name], rules.difference(theirs_sum, ours_sum)
                        )
                different = [n for n in MEASURES if found.get(n) is False]
                if (different or found["best"] is False) and len(examples) < 20:
                    examples.append(
                        {
                            "update_id": a[0],
                            "recorder_event_time": stamp(a[1]),
                            "source_b_event_time": stamp(b[1]),
                            "best_equal": found["best"],
                            **{n: found[f"{n} first difference"] for n in different},
                        }
                    )
        a, b = step(mine, "recorder_states"), step(theirs, "source_b_states")
    for states, name in ((mine, "recorder_states"), (theirs, "source_b_states")):
        for _ in states:  # the rest of the day: counted, and B's files deleted
            counts[name] += 1
    return {
        "coin": coin,
        "day": day.isoformat(),
        **counts,
        "identical": {
            name: {"equal": n, "compared": total, "share": percent(n, total)}
            for name, (n, total) in equal.items()
        },
        "size_differences": {name: rules.describe(h) for name, h in histograms.items()},
        # The counts behind them, so that days can be pooled (Clarification 3, d).
        "histograms": {
            name: {str(step): n for step, n in sorted(h.items())}
            for name, h in histograms.items()
        },
        "examples": examples,
    }


def check4_words(days: Sequence[Mapping[str, Any]], every_ms: int) -> list[str]:
    compared = sum(d["compared"] for d in days)
    same = sum(d["same_update_id"] for d in days)
    if not compared:
        return [
            "- **The two books never stood at the same exchange update id** on "
            f"these days ({sum(d['recorder_states'] for d in days):,} recorder "
            f"states, {sum(d['source_b_states'] for d in days):,} source B states, "
            f"{same:,} equal ids). They cannot be compared this way; nothing is "
            "concluded about source B's book.",
            "- No outcome, score or signal is computed.",
        ]

    def total(name: str) -> tuple[int, int]:
        return (
            sum(d["identical"][name]["equal"] for d in days),
            sum(d["identical"][name]["compared"] for d in days),
        )

    lines = [
        f"- The two books stood at the same exchange update id {same:,} times; "
        f"{compared:,} of those were compared (at most one every {every_ms:,} ms).",
    ]
    for name, words in (
        ("best", "best bid and ask identical"),
        ("top10 bid", "best 10 bid levels identical (every price and size)"),
        ("top10 ask", "best 10 ask levels identical (every price and size)"),
        ("band bid sum", "bid total within the recorder's ±0.5% band identical"),
        ("band ask sum", "ask total within the recorder's ±0.5% band identical"),
    ):
        n, of = total(name)
        lines.append(f"- **{words}: {n:,} of {of:,} ({percent(n, of)}).**")
    lines.append(
        "- Identical at the same update id means the earlier differences "
        "came from comparing a moment apart; different means the two books "
        "really disagree. This is a diagnostic, not a label: step 0's check "
        "d) and its result are unchanged. No outcome is computed."
    )
    return lines


# ---- reports -------------------------------------------------------------------------


def table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    def text(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, bool):
            return "yes" if value else "no"
        return str(value)

    lines = ["| " + " | ".join(head) + " |", "|---" * len(head) + "|"]
    lines += ["| " + " | ".join(text(v) for v in row) + " |" for row in rows]
    return [*lines, ""]


def shown(rows: Sequence[Any]) -> tuple[Sequence[Any], list[str]]:
    if len(rows) <= LISTED:
        return rows, []
    return rows[:LISTED], [
        f"The first {LISTED} of {len(rows):,} rows; all are in the .json.",
        "",
    ]


def markdown(report: Mapping[str, Any], words: Sequence[str]) -> str:
    check, days = report["check"], report["days"]
    lines = [
        f"# {STUDY} step 0, diagnostic check {check}: {report['title']}",
        "",
        f"_{KIND}._",
        "",
        "## In plain words",
        "",
        *words,
        "",
        "Days looked at: "
        + "; ".join(
            f"{coin}: {', '.join(found)} ({note})"
            for coin, (found, note) in report["chosen"].items()
        )
        + ".",
        "",
    ]
    if check == 1:
        for d in days:
            lines += [f"## {d['coin']} {d['day']}", ""]
            if d["status"] != "OK":
                lines += [f"Not read: {d['status']}.", ""]
                continue
            t = d["day_totals"]
            lines += table(
                ("", "klines", "aggTrades rows cover"),
                (
                    (
                        "trades in the day",
                        f"{t['kline_trades']:,}",
                        f"{t['covered_trades']:,}",
                    ),
                    ("volume", t["kline_volume"], t["covered_volume"]),
                    ("taker-buy volume", t["kline_taker_buy"], t["covered_taker_buy"]),
                ),
            )
            a, k = d["aggtrades"], d["klines"]
            lines += [
                f"- Minutes matching exactly: {d['exact']:,} of {d['minutes']:,} ({d['exact_share']}).",
                f"- Timestamp units (rows): aggTrades {plain(d['timestamp_units']['aggTrades'])}; "
                f"klines {plain(d['timestamp_units']['klines'])}.",
                f"- Minute alignment: {k['rows_not_on_a_whole_minute']} kline rows not on a whole minute; "
                f"{a['rows_exactly_on_a_minute']:,} aggTrades rows exactly on a minute and "
                f"{a['rows_in_a_minutes_last_millisecond']:,} in a minute's last millisecond; "
                f"{a['rows_outside_the_day']:,} aggTrades rows outside the day.",
                f"- Trade ids: {a['skipped_trade_ids']:,} skipped between rows; "
                f"{a['rows_overlapping_earlier_trade_ids']:,} rows overlap earlier ids; "
                f"{a['rows_with_time_before_the_row_above']:,} rows earlier than the row above.",
                "- Step 0's own reading of the same files: "
                + (
                    f"stopped ({d['step0_reading']['stopped']})"
                    if "stopped" in d["step0_reading"]
                    else f"{d['step0_reading']['minutes_within_tolerance']:,} minutes "
                    f"within its tolerance; {d['step0_reading']['rows_outside_the_day']:,} "
                    "rows read as outside the day"
                )
                + ".",
                f"- Mismatch patterns: {plain(d['patterns'])}.",
                "",
            ]
            rows, note = shown(d["mismatches"])
            if rows:
                lines += (
                    table(
                        (
                            "minute (UTC)",
                            "pattern",
                            "kline trades",
                            "covered trades",
                            "skipped ids",
                            "kline volume",
                            "covered volume",
                            "kline taker buy",
                            "covered taker buy",
                            "kline taker sell",
                            "covered taker sell",
                        ),
                        (
                            (
                                m["minute"],
                                m["pattern"],
                                m["kline_trades"],
                                m["covered_trades"],
                                m["skipped_trade_ids"],
                                m["kline_volume"],
                                m["covered_volume"],
                                m["kline_taker_buy"],
                                m["covered_taker_buy"],
                                m["kline_taker_sell"],
                                m["covered_taker_sell"],
                            )
                            for m in rows
                        ),
                    )
                    + note
                )
        lines += [
            "## What each pattern means",
            "",
            *[f"- `{k}`: {v}." for k, v in PATTERNS.items()],
            "",
        ]
    elif check == 2:
        steps = [s for d in days for s in d["steps"]]
        rows, note = shown(steps)
        lines += ["## Every backward step", ""]
        lines += (
            table(
                (
                    "coin-day",
                    "hour file",
                    "row",
                    "of rows",
                    "message",
                    "message before",
                    "event time before",
                    "event time after",
                    "step back (ms)",
                    "counted by step 0",
                    "ids in order",
                    "follows the update before",
                ),
                (
                    (
                        f"{s['coin']} {s['day']}",
                        f"{s['hour']:02d}",
                        f"{s['row']:,}",
                        f"{s['rows_in_file']:,}",
                        s["message_type"],
                        s["type_before"],
                        s["event_time_before"],
                        s["event_time_after"],
                        f"{s['step_back_ms']:,}",
                        s["counted_by_step0"],
                        s.get("ids_in_order"),
                        s.get("chains_to_the_update_before"),
                    )
                    for s in rows
                ),
            )
            + note
        )
        lines += ["## Files", ""]
        lines += table(
            (
                "coin",
                "day",
                "backward files (step 0's rule)",
                "hours",
                "largest step back (ms)",
            ),
            (
                (
                    d["coin"],
                    d["day"],
                    d["backward_files"],
                    ", ".join(
                        f"{f['hour']:02d}"
                        for f in d["files"]
                        if f["backward_by_step0_rule"]
                    )
                    or "none",
                    f"{max((f['largest_step_back_ms'] for f in d['files']), default=0):,}",
                )
                for d in days
            ),
        )
    elif check == 3:
        for d in days:
            lines += [
                f"## {d['coin']} {d['day']}",
                "",
                f"Book known: {percent(d['known_seconds_step0'], d['seconds'])} by step 0's reader; "
                f"{percent(d['known_seconds_if_carried'], d['seconds'])} if the book carried across files.",
                "",
            ]
            lines += table(
                (
                    "hour file",
                    "known before the file",
                    "snapshots (second of the hour: kind, levels bid/ask)",
                    "first snapshot carries the book's id",
                    "first update follows the file before",
                    "dropped at the boundary",
                    "lost at (second: reason)",
                    "first known second (step 0)",
                    "known seconds (step 0)",
                    "known seconds (if carried)",
                ),
                (
                    (
                        f"{h['hour']:02d}"
                        + ("" if h["status"] == "OK" else f" ({h['status']})"),
                        h["book_known_before_the_file"],
                        "; ".join(
                            f"{s['second_of_hour']}: {s['kind']}, {s['bid_levels']}/{s['ask_levels']}"
                            + (
                                f", next update {s['next_update']}"
                                if s["next_update"]
                                else ""
                            )
                            for s in h["snapshots"][:6]
                        )
                        + (
                            f"; and {len(h['snapshots']) - 6} more"
                            if len(h["snapshots"]) > 6
                            else ""
                        ),
                        h["snapshots"][0]["continues_the_book"]
                        if h["snapshots"]
                        else None,
                        h["first_update_follows_the_file_before"],
                        h.get("dropped_at_the_file_boundary"),
                        "; ".join(
                            f"{x['second_of_hour']}: {x['reason']}"
                            for x in h["losses"][:4]
                        )
                        + (
                            f"; and {len(h['losses']) - 4} more"
                            if len(h["losses"]) > 4
                            else ""
                        ),
                        h.get("first_known_second_step0"),
                        h.get("known_seconds_step0"),
                        h.get("known_seconds_if_carried"),
                    )
                    for h in d["hours"]
                ),
            )
        lines += [
            "`next update`: how the first update after a snapshot stands to the snapshot's id. "
            "`CHAINS`: it names that id as the update before it. `BRIDGES`: it spans that id. `GAP`: neither.",
            "",
        ]
    else:
        lines += ["## Per coin and day", ""]
        lines += table(
            (
                "coin",
                "day",
                "recorder states",
                "source B states",
                "same update id",
                "compared",
                "best equal",
                "top-10 bids identical",
                "top-10 asks identical",
                "band bid total identical",
                "band ask total identical",
            ),
            (
                (
                    d["coin"],
                    d["day"],
                    f"{d['recorder_states']:,}",
                    f"{d['source_b_states']:,}",
                    f"{d['same_update_id']:,}",
                    f"{d['compared']:,}",
                    *(
                        d["identical"][n]["share"]
                        for n in (
                            "best",
                            "top10 bid",
                            "top10 ask",
                            "band bid sum",
                            "band ask sum",
                        )
                    ),
                )
                for d in days
            ),
        )
        lines += [
            "## Size differences where the ids are equal (step 0's measure, for comparison)",
            "",
        ]
        lines += table(
            (
                "coin",
                "day",
                "measure",
                "compared",
                "median difference",
                "share within 10%",
            ),
            (
                (
                    d["coin"],
                    d["day"],
                    name,
                    found["n"],
                    as_percent(found["median_difference"]),
                    as_percent(found["share_within_10pct"]),
                )
                for d in days
                for name, found in d["size_differences"].items()
            ),
        )
        examples = [(d, e) for d in days for e in d["examples"]]
        if examples:
            lines += ["## First differences found", ""]
            for d, e in examples[:LISTED]:
                lines.append(
                    f"- {d['coin']} update id {e['update_id']} ({e['recorder_event_time']}): "
                    + "; ".join(
                        f"{k}: {v}"
                        for k, v in e.items()
                        if k not in ("update_id", "recorder_event_time")
                    )
                )
            lines.append("")
    lines += [
        f"Approved: {APPROVAL}. Code `{report['code_commit']}`. Nothing in step 0's "
        "results, labels or reports was changed.",
        "",
    ]
    return "\n".join(lines)


TITLES = {
    1: "source A, kline trade counts and taker volume against what aggTrades rows cover",
    2: "source B, every backward hourly file",
    3: "source B, snapshots in each hourly file and when the book is known",
    4: "source B against our recorder at the same exchange update id",
}


def run_check(
    check: int,
    root: Path,
    commit: str,
    *,
    http: Http | None = None,
    vendor: Vendor | None = None,
    archive: Path | None = None,
    coins: Sequence[str] = COINS,
    days: Sequence[date] = (),
    max_days: int | None = None,
    every_ms: int = 1000,
    floor: int = FLOOR_BYTES,
    say: Callable[[str], None] = lambda _: None,
) -> dict[str, Any]:
    """Run one check and write its ``.json`` and ``.md``. Reads step 0's
    results only to choose days; writes only under ``report/diagnostics``."""
    limit = DEFAULT_DAYS[check] if max_days is None else max_days
    chosen: dict[str, tuple[list[str], str]] = {}
    found: list[dict[str, Any]] = []
    for coin in coins:
        picked, note = choose_days(check, root, coin, days, limit)
        chosen[coin] = ([d.isoformat() for d in picked], note)
        for day in picked:
            say(f"check {check}: {coin} {day}")
            with scratch(root, f"{check}-{coin}", floor) as tmp:
                try:
                    if check == 1:
                        assert http is not None
                        found.append(check1_day(http, tmp, coin, day))
                    elif check == 2:
                        assert vendor is not None
                        found.append(check2_day(vendor, tmp, coin, day))
                    elif check == 3:
                        assert vendor is not None
                        found.append(check3_day(vendor, tmp, coin, day))
                    else:
                        assert vendor is not None and archive is not None
                        found.append(
                            check4_day(vendor, archive, tmp, coin, day, every_ms)
                        )
                except (ValueError, TypeError, IndexError, ArithmeticError) as exc:
                    raise Step0Error(
                        f"UNEXPECTED_LAYOUT on check {check} {coin} {day}:"
                        f" {type(exc).__name__}"
                    ) from exc
    words = {
        1: check1_words,
        2: check2_words,
        3: check3_words,
        4: lambda d: check4_words(d, every_ms),
    }[check](found)
    report = {
        "study": STUDY,
        "kind": KIND,
        "check": check,
        "title": TITLES[check],
        "approved": APPROVAL,
        "code_commit": commit,
        "chosen": chosen,
        "plain_words": list(words),
        "days": found,
    }
    folder = root / FOLDER
    write_json(folder / f"check{check}-{NAMES[check]}.json", report)
    (folder / f"check{check}-{NAMES[check]}.md").write_text(
        markdown(report, words), "utf-8", newline="\n"
    )
    return report


# ---- command line --------------------------------------------------------------------


def add_command(commands: Any) -> None:
    step = commands.add_parser(
        "orderflow-step0-diagnostics",
        help="futures-orderflow-full-v1 step 0: four read-only diagnostic checks"
        " (data validation only; no outcome, and no step 0 result is changed).",
    )
    step.add_argument("--check", required=True, type=int, choices=(1, 2, 3, 4))
    step.add_argument("--data", type=Path, help="The step 0 data folder (as step 0)")
    step.add_argument("--env-file", type=Path, default=Path(".env"))
    step.add_argument("--coins", default=",".join(COINS), help="comma-separated coins")
    step.add_argument(
        "--days",
        help="comma-separated UTC days (YYYY-MM-DD); default: the days step 0's"
        " own results point to for this check",
    )
    step.add_argument(
        "--max-days", type=int, help="days a coin when --days is not given"
    )
    step.add_argument(
        "--every-ms",
        type=int,
        default=1000,
        help="check 4: compare at most once per this many milliseconds",
    )
    step.add_argument(
        "--recorder-archive",
        type=Path,
        help="check 4: the raw recorder archive (default: RECORDER_RAW_ARCHIVE_DIR)",
    )


def run_command(args: argparse.Namespace) -> int:
    try:
        rules.check_rules()  # step 0's pinned rules are the approved ones, untouched
        commit = code_commit(run_git(Path(__file__).resolve().parent))
        root = data_dir(args.data, args.env_file)
        coins = rules.coins_of(args.coins)
        try:
            days = [
                date.fromisoformat(d.strip())
                for d in (args.days or "").split(",")
                if d.strip()
            ]
        except ValueError:
            raise Step0Error("--days: use YYYY-MM-DD, comma-separated") from None
        if (args.max_days is not None and args.max_days < 1) or args.every_ms < 1:
            raise Step0Error("--max-days and --every-ms must be at least 1")
        archive = None
        if args.check == 4:
            archive = archive_dir(args.recorder_archive, args.env_file)
            if archive is None or not archive.is_dir():
                raise Step0Error("the recorder's raw archive is not set or not there")
            mine, theirs = root.resolve(), archive.resolve()
            if mine == theirs or mine in theirs.parents or theirs in mine.parents:
                raise Step0Error(
                    "the data folder and the recorder archive must be separate"
                )
        report = run_check(
            args.check,
            root,
            commit,
            http=Http(),
            vendor=None if args.check == 1 else open_vendor(Http(), args.env_file),
            archive=archive,
            coins=coins,
            days=days,
            max_days=args.max_days,
            every_ms=args.every_ms,
            say=lambda text: print(text, flush=True),
        )
    except (Step0Error, ProvenanceError) as exc:
        print(f"stopped (fail closed): {exc}", file=sys.stderr)
        return 2
    for line in report["plain_words"]:
        print(line)
    name = f"check{args.check}-{NAMES[args.check]}"
    print(
        f"wrote {FOLDER.as_posix()}/{name}.md and .json in the data folder: post the .md on #516"
    )
    return 0
