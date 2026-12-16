"""``futures-sweep-reclaim-v1`` step 1: 1m klines and the counts-only event counter.

Pre-registration ``claude-question:sweep-reclaim-prereg`` (comment 7764391935
on #516), approved as written with ideas A, B and C in
``owner-answer:sweep-reclaim-prereg`` (comment 7764520408). Step 1 only:
**counts, no returns, no outcomes**. Nothing else is built until the counts
are posted. Research only; there is no order path.

**Data (fetch).** BTCUSDT and ETHUSDT USD-M perpetual 1m klines from the
public monthly archive (``<SYM>-1m-<YYYY-MM>.zip`` with its ``.CHECKSUM``),
2020-12 (warm-up) to 2023-12. Each zip's sha256 must match its checksum and
is recorded in ``manifest.jsonl``. A month fails closed on a missing or
duplicate minute, a row outside the month, a close time that is not open +
59,999 ms, or a high/low that does not bound open and close. No month from
2024-01 on is fetched, and any 2024+ row is refused.

**Event (long; shorts mirror with highs).** For each development minute
(2021-01-01 to 2023-12-31) of hour H:

- L is the lowest low of the 48 completed 1h bars before H. Each 1h low is
  the lowest 1m low of its 60 minutes (the exchange's 1h low is that minimum).
- A minute **runs through** when its low is <= L x (1 - 0.0005).
- The **reclaim** is the first minute from the run-through minute t0 through
  t0 + 29 (within 30 minutes; t0 itself included) whose close is > L.
- An event (one per coin, direction and clock hour of t0) enters at the open
  of the minute after the reclaim. After an event the scan resumes at the
  next hour. When there is no reclaim, the scan resumes at the first minute
  after the 30-minute window (those minutes belong to the same run).

**Ideas.** A: every event. B: A with at least one sweep on the run's side
(``sell`` sweeps for a low run, ``buy`` for a high run) in a Track A
footprint minute from t0 through the reclaim minute; a GAP minute in that
window makes the event unknown for B (counted apart, never as an event). C:
A with a resting limit at L for the 30 minutes after the reclaim (the entry
minute through entry + 29). It fills in the first minute with volume in a
footprint row wholly beyond L (row + row size <= L for a long; row > L for a
short), i.e. a trade printed strictly through L. A GAP minute before any fill
makes the fill unknown.

**"No event while that coin has an open position"** needs exits, and exits
are outcomes, so the counter reports two bounds with no outcome:

- ``events`` (upper): no position exclusion;
- ``events_min`` (lower): every position is held for the full 12-hour time
  exit (the longest it can stay open), both directions blocked, per idea.
  For C the block starts at the fill; an unfilled event blocks nothing.

Events are attributed to the year of their entry (fill, for C fills).
Attempts whose window or entry reaches 2024 are counted as ``truncated``.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import os
import time
import zipfile
from array import array
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from trading_platform_api.research import orderflow_reduce as of

STUDY_ID = "futures-sweep-reclaim-v1"
STEP = "count-check (step 1): counts only, no returns, no outcomes"
COINS = ("BTCUSDT", "ETHUSDT")
FIRST_MONTH = "2020-12"  # warm-up for the 48 1h bars
LAST_MONTH = "2023-12"
DEV_START = "2021-01-01"
SEALED_FROM = date(2024, 1, 1)
ARCHIVE = "https://data.binance.vision/data/futures/um/monthly/klines"
LEVEL_HOURS = 48
RUN_BPS = 5  # 0.05 % through L, in basis points
RECLAIM_MINUTES = 30
LIMIT_MINUTES = 30
HOLD_MINUTES = 12 * 60  # the time exit: the longest a position stays open
MIN_EVENTS_A_YEAR = 100  # the pre-registered count check (reported, not applied)
SCALE = 10**8  # prices as integer units of 1e-8
MINUTE_MS = 60_000
HOUR_MS = 3_600_000
LABEL = "RESEARCH - event counts only (step 1); no returns, no outcomes"
SIDE_OF_RUN = {"long": "sell", "short": "buy"}  # aggressors that make the run


class SweepError(RuntimeError):
    """Data or inputs fail a check: nothing is written or counted."""


# ---- months and the archive ----------------------------------------------------


def months(first: str = FIRST_MONTH, last: str = LAST_MONTH) -> list[str]:
    year, month = map(int, first.split("-"))
    out = []
    while f"{year:04d}-{month:02d}" <= last:
        out.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def _month_bounds(month: str) -> tuple[int, int]:
    year, number = map(int, month.split("-"))
    start = datetime(year, number, 1, tzinfo=UTC)
    end = datetime(year + (number == 12), number % 12 + 1, 1, tzinfo=UTC)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


def _refuse_sealed_month(month: str) -> None:
    if _month_bounds(month)[1] > int(
        datetime(2024, 1, 1, tzinfo=UTC).timestamp() * 1000
    ):
        raise SweepError(
            f"{month} is in the holdout (2024-01-01 on): it is not fetched or read"
        )


def _scaled(text: str, what: str) -> int:
    try:
        value = Decimal(text) * SCALE
    except InvalidOperation:
        raise SweepError(f"{what} is not a number") from None
    if not value.is_finite() or value <= 0 or value != value.to_integral_value():
        raise SweepError(f"{what} is not a positive price with at most 8 decimals")
    return int(value)


@dataclass
class Minutes:
    """Contiguous 1m candles as scaled integers (open time, low, high, close)."""

    start: int
    low: array  # type: ignore[type-arg]
    high: array  # type: ignore[type-arg]
    close: array  # type: ignore[type-arg]

    def __len__(self) -> int:
        return len(self.low)

    def time(self, index: int) -> int:
        return self.start + index * MINUTE_MS


def parse_month(lines: Iterator[str], symbol: str, month: str) -> Minutes:
    """One month's validated 1m candles; every check fails closed."""
    _refuse_sealed_month(month)
    first, end = _month_bounds(month)
    expected = first
    low, high, close = array("q"), array("q"), array("q")
    for number, row in enumerate(csv.reader(lines), start=1):
        if not row:
            continue
        if number == 1 and row[0].strip() == "open_time":
            continue  # the archive's later files carry a header line
        try:
            opened, closed = int(row[0]), int(row[6])
        except (IndexError, ValueError):
            raise SweepError(
                f"{symbol} {month} line {number}: not a kline row"
            ) from None
        where = f"{symbol} {datetime.fromtimestamp(opened / 1000, UTC):%Y-%m-%d %H:%M}"
        if opened >= int(datetime(2024, 1, 1, tzinfo=UTC).timestamp() * 1000):
            raise SweepError(f"{where}: a 2024+ row (holdout) is refused")
        if not first <= opened < end:
            raise SweepError(f"{where}: outside {month}")
        if opened < expected:
            raise SweepError(f"{where}: duplicate or out of order")
        if opened > expected:
            missing = (opened - expected) // MINUTE_MS
            raise SweepError(
                f"{where}: GAP, {missing} minute(s) missing before it; nothing is"
                " counted (fail closed)"
            )
        if closed != opened + MINUTE_MS - 1:
            raise SweepError(f"{where}: close time is not open + 59,999 ms")
        o, h, lo, c = (_scaled(row[i], f"{where} column {i}") for i in (1, 2, 3, 4))
        if not (lo <= min(o, c) and max(o, c) <= h):
            raise SweepError(f"{where}: high/low do not bound open and close")
        low.append(lo)
        high.append(h)
        close.append(c)
        expected += MINUTE_MS
    if expected != end:
        missing = (end - expected) // MINUTE_MS
        raise SweepError(f"{symbol} {month}: GAP, the last {missing} minute(s) missing")
    return Minutes(first, low, high, close)


def _zip_lines(path: Path) -> Iterator[str]:
    with zipfile.ZipFile(path) as archive:
        members = [m for m in archive.namelist() if m.endswith(".csv")]
        if len(members) != 1:
            raise SweepError(f"{path.name}: expected one CSV member, got {members}")
        with archive.open(members[0]) as raw:
            yield from io.TextIOWrapper(raw, encoding="utf-8")


def file_name(symbol: str, month: str) -> str:
    return f"{symbol}-1m-{month}.zip"


def manifest(root: Path) -> dict[tuple[str, str], dict[str, Any]]:
    path = root / "manifest.jsonl"
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text("utf-8").splitlines():
        if line.strip():
            entry = json.loads(line)
            out[(entry["symbol"], entry["month"])] = entry
    return out


def fetch_month(
    root: Path,
    symbol: str,
    month: str,
    *,
    fetch: of.Fetch = of.http_fetch,
    sleep: Callable[[float], None] = time.sleep,
    code_commit: str | None = None,
) -> dict[str, Any]:
    """Fetch, verify (sha256 against ``.CHECKSUM``), validate and record one
    month; a refused month leaves no file and no manifest line."""
    if symbol not in COINS:
        raise SweepError(f"{symbol} is not a study coin")
    _refuse_sealed_month(month)
    name = file_name(symbol, month)
    target = root / symbol / name
    done = manifest(root).get((symbol, month))
    if (
        done is not None
        and target.is_file()
        and of._file_sha256(target) == done["zip_sha256"]
    ):
        return {**done, "status": "ALREADY_FETCHED"}
    target.parent.mkdir(parents=True, exist_ok=True)
    url = f"{ARCHIVE}/{symbol}/1m/{name}"
    work, check = target.with_suffix(".part"), target.with_suffix(".zip.CHECKSUM")
    try:
        of.fetch_with_retry(fetch, f"{url}.CHECKSUM", check, sleep)
        of.fetch_with_retry(fetch, url, work, sleep)
        expected = check.read_text("utf-8").split()[0].strip().lower()
        actual = of._file_sha256(work)
        if actual != expected:
            raise SweepError(f"{name}: sha256 {actual} does not match its .CHECKSUM")
        minutes = parse_month(_zip_lines(work), symbol, month)
        os.replace(work, target)
    finally:
        work.unlink(missing_ok=True)
        check.unlink(missing_ok=True)
    entry = {
        "label": "RESEARCH - Binance public 1m klines, validated, not evidence by itself",
        "study": STUDY_ID,
        "code_commit": code_commit,
        "symbol": symbol,
        "month": month,
        "url": url,
        "file": f"{symbol}/{name}",
        "zip_sha256": actual,
        "rows": len(minutes),
        "first_open_ms": minutes.start,
        "last_open_ms": minutes.time(len(minutes) - 1),
    }
    with (root / "manifest.jsonl").open("a", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(entry, sort_keys=True) + "\n")
    return {**entry, "status": "FETCHED"}


def load_minutes(root: Path, symbol: str) -> Minutes:
    """Every month of ``symbol`` from the manifest, sha256-checked, re-validated
    and joined; a missing or changed month fails closed."""
    listed = manifest(root)
    parts = []
    for month in months():
        entry = listed.get((symbol, month))
        if entry is None:
            raise SweepError(f"{symbol} {month} is not fetched; run sweep-fetch first")
        path = root / entry["file"]
        if not path.is_file() or of._file_sha256(path) != entry["zip_sha256"]:
            raise SweepError(f"{entry['file']} is missing or does not match its sha256")
        parts.append(parse_month(_zip_lines(path), symbol, month))
    joined = Minutes(parts[0].start, array("q"), array("q"), array("q"))
    for part in parts:
        if part.start != joined.time(len(joined)):
            raise SweepError(f"{symbol}: months do not join at {part.start}")
        joined.low.extend(part.low)
        joined.high.extend(part.high)
        joined.close.extend(part.close)
    return joined


# ---- events ---------------------------------------------------------------------


@dataclass(frozen=True)
class Event:
    symbol: str
    direction: str  # "long" (a low was run) | "short" (a high was run)
    level: int  # scaled L
    run_start: int  # ms, first run-through minute
    reclaim: int  # ms, the reclaim minute
    entry: int  # ms, the next minute's open


def _hourly(minutes: Minutes, pick: Callable[[array], int], values: array) -> list[int]:  # type: ignore[type-arg]
    return [pick(values[i : i + 60]) for i in range(0, len(minutes), 60)]


def find_events(
    minutes: Minutes, symbol: str, dev_start: int, end: int
) -> tuple[list[Event], int]:
    """Events per the pre-registered rule, both directions, and the number of
    attempts truncated by the end of the development data."""
    if minutes.start % HOUR_MS:
        raise SweepError("the 1m data must start on an hour")
    hour_low = _hourly(minutes, min, minutes.low)
    hour_high = _hourly(minutes, max, minutes.high)
    count = len(minutes)
    if (dev_start - minutes.start) // HOUR_MS < LEVEL_HOURS:
        raise SweepError("fewer than 48 warm-up hours before the first minute")
    # L per hour: the lowest low (highest high) of the 48 completed hours before
    levels = {
        "long": [0] * LEVEL_HOURS
        + [
            min(hour_low[h - LEVEL_HOURS : h])
            for h in range(LEVEL_HOURS, len(hour_low))
        ],
        "short": [0] * LEVEL_HOURS
        + [
            max(hour_high[h - LEVEL_HOURS : h])
            for h in range(LEVEL_HOURS, len(hour_high))
        ],
    }
    events: list[Event] = []
    truncated = 0
    for direction in ("long", "short"):
        i = (dev_start - minutes.start) // MINUTE_MS
        while i < count:
            hour = i // 60
            level = levels[direction][hour]
            if direction == "long":
                through = minutes.low[i] * 10_000 <= level * (10_000 - RUN_BPS)
            else:
                through = minutes.high[i] * 10_000 >= level * (10_000 + RUN_BPS)
            if not through:
                i += 1
                continue
            last = i + RECLAIM_MINUTES - 1
            reclaim = None
            for j in range(i, min(last, count - 1) + 1):
                close = minutes.close[j]
                if (close > level) if direction == "long" else (close < level):
                    reclaim = j
                    break
            if reclaim is None:
                if last > count - 1:
                    truncated += 1  # the window reaches the end of the data
                i = last + 1
                continue
            entry = minutes.time(reclaim + 1)
            if entry >= end:
                truncated += 1
            else:
                events.append(
                    Event(
                        symbol,
                        direction,
                        level,
                        minutes.time(i),
                        minutes.time(reclaim),
                        entry,
                    )
                )
            i = max(reclaim + 1, (hour + 1) * 60)
    events.sort(key=lambda e: (e.entry, e.direction))
    return events, truncated


# ---- Track A footprints (B and C) -------------------------------------------------


class Footprints:
    """Track A per-minute footprints, read per day and sha256-checked against
    the reducer's manifest; any missing or changed day fails closed."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.listed = of.reduced(root)
        self.days: dict[tuple[str, str], tuple[Decimal, dict[int, dict[str, Any]]]] = {}

    def day(
        self, symbol: str, moment: int
    ) -> tuple[Decimal, dict[int, dict[str, Any]]]:
        day = datetime.fromtimestamp(moment / 1000, UTC).date()
        if day >= SEALED_FROM:
            raise SweepError(f"{day} is in the holdout: no footprint is read")
        key = (symbol, day.isoformat())
        if key not in self.days:
            entry = self.listed.get(key)
            if entry is None:
                raise SweepError(f"no Track A footprint for {symbol} {day}")
            path = self.root / entry["output"]
            if not path.is_file() or of._file_sha256(path) != entry["output_sha256"]:
                raise SweepError(
                    f"{entry['output']} is missing or does not match its sha256"
                )
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                lines = {int(line["t"]): line for line in map(json.loads, handle)}
            if len(self.days) >= 3:  # a window spans at most two days
                self.days.pop(next(iter(self.days)))
            self.days[key] = (Decimal(entry["row"]), lines)
        return self.days[key]

    def minute(self, symbol: str, moment: int) -> tuple[Decimal, dict[str, Any]]:
        row, lines = self.day(symbol, moment)
        line = lines.get(moment)
        if line is None:
            raise SweepError(f"{symbol} footprint has no line for minute {moment}")
        return row, line


def b_status(event: Event, prints: Footprints) -> str:
    """``SWEEP`` / ``NO_SWEEP`` / ``GAP`` over the run-through to reclaim minutes."""
    side = SIDE_OF_RUN[event.direction]
    found = False
    for moment in range(event.run_start, event.reclaim + 1, MINUTE_MS):
        _row, line = prints.minute(event.symbol, moment)
        if line["status"] != "OK":
            return "GAP"
        if int(line[side]["sweeps"]) > 0:
            found = True
    return "SWEEP" if found else "NO_SWEEP"


def c_fill(event: Event, prints: Footprints, end: int) -> tuple[str, int | None]:
    """``FILLED`` (with the fill minute) / ``UNFILLED`` / ``GAP`` / ``TRUNCATED``."""
    level = Decimal(event.level) / SCALE
    for k in range(LIMIT_MINUTES):
        moment = event.entry + k * MINUTE_MS
        if moment >= end:
            return "TRUNCATED", None
        row, line = prints.minute(event.symbol, moment)
        if line["status"] != "OK":
            return "GAP", None
        for price, buy, sell, *_rest in line["rows"]:
            start = Decimal(price)
            beyond = (
                start + row <= level if event.direction == "long" else start > level
            )
            if beyond and Decimal(buy) + Decimal(sell) > 0:
                return "FILLED", moment
    return "UNFILLED", None


def _lower_bound(opened: Sequence[tuple[int, int]]) -> list[int]:
    """Greedy, per coin: an event (decision time, position start) is taken
    when no earlier taken position is still open, every position held for
    the full 12-hour time exit. Returns the position start times taken."""
    taken: list[int] = []
    free_at = -1
    for decided, start in sorted(opened):
        if decided >= free_at:
            taken.append(start)
            free_at = start + HOLD_MINUTES * MINUTE_MS
    return taken


def _year(moment: int) -> str:
    return str(datetime.fromtimestamp(moment / 1000, UTC).year)


def count(minutes: dict[str, Minutes], prints: Footprints) -> dict[str, Any]:
    """Counts per coin and year for A, B and C (upper and lower bounds)."""
    dev_start = int(datetime(2021, 1, 1, tzinfo=UTC).timestamp() * 1000)
    end = int(datetime(2024, 1, 1, tzinfo=UTC).timestamp() * 1000)
    years = ("2021", "2022", "2023")
    keys = (
        "a_events",
        "a_events_min",
        "b_events",
        "b_events_min",
        "b_unknown_gap",
        "c_fills",
        "c_fills_min",
        "c_unknown_gap",
        "c_truncated",
    )
    table = {s: {y: dict.fromkeys(keys, 0) for y in years} for s in minutes}
    truncated: dict[str, int] = {}
    for symbol, data in minutes.items():
        events, truncated[symbol] = find_events(data, symbol, dev_start, end)
        b_taken, c_taken = [], []
        for event in events:
            cell = table[symbol][_year(event.entry)]
            cell["a_events"] += 1
            status = b_status(event, prints)
            if status == "SWEEP":
                cell["b_events"] += 1
                b_taken.append((event.entry, event.entry))
            elif status == "GAP":
                cell["b_unknown_gap"] += 1
            fill, at = c_fill(event, prints, end)
            if fill == "FILLED" and at is not None:
                table[symbol][_year(at)]["c_fills"] += 1
                c_taken.append((event.entry, at))
            elif fill == "GAP":
                cell["c_unknown_gap"] += 1
            elif fill == "TRUNCATED":
                cell["c_truncated"] += 1
        for start in _lower_bound([(e.entry, e.entry) for e in events]):
            table[symbol][_year(start)]["a_events_min"] += 1
        for start in _lower_bound(b_taken):
            table[symbol][_year(start)]["b_events_min"] += 1
        for start in _lower_bound(c_taken):
            table[symbol][_year(start)]["c_fills_min"] += 1
    both = {y: {k: sum(table[s][y][k] for s in table) for k in keys} for y in years}
    return {"per_coin": table, "both_coins": both, "truncated_attempts": truncated}


def write_counts(
    out: Path,
    counts: dict[str, Any],
    *,
    code_commit: str,
    klines_manifest_sha256: str,
    footprint_manifest_sha256: str,
) -> tuple[Path, str]:
    document = {
        "label": LABEL,
        "study": STUDY_ID,
        "step": STEP,
        "evidence": False,
        "code_commit": code_commit,
        "inputs": {
            "klines_manifest_sha256": klines_manifest_sha256,
            "footprint_manifest_sha256": footprint_manifest_sha256,
        },
        "parameters": {
            "level_hours": LEVEL_HOURS,
            "run_through_fraction": "0.0005",
            "reclaim_minutes": RECLAIM_MINUTES,
            "limit_minutes": LIMIT_MINUTES,
            "lower_bound_hold_minutes": HOLD_MINUTES,
            "count_check_events_a_year": MIN_EVENTS_A_YEAR,
        },
        "counts": counts,
    }
    text = json.dumps(document, indent=2, sort_keys=True) + "\n"
    digest = hashlib.sha256(text.encode()).hexdigest()
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"counts-{digest[:16]}.json"
    path.write_text(text, encoding="utf-8", newline="\n")
    rows = [
        "| Coin | Year | A | A min | B | B min | B unknown (GAP) | C fills | C fills min | C unknown (GAP) | C truncated |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for label, block in (
        *((s, counts["per_coin"][s]) for s in counts["per_coin"]),
        ("both", counts["both_coins"]),
    ):
        for year, c in block.items():
            rows.append(
                f"| {label} | {year} | {c['a_events']} | {c['a_events_min']} |"
                f" {c['b_events']} | {c['b_events_min']} | {c['b_unknown_gap']} |"
                f" {c['c_fills']} | {c['c_fills_min']} | {c['c_unknown_gap']} |"
                f" {c['c_truncated']} |"
            )
    markdown = "\n".join(
        [
            f"# {STUDY_ID}: {STEP}",
            "",
            f"{LABEL}. JSON sha256 `{digest}`, code commit `{code_commit}`.",
            "",
            "`min` = lower bound: every position held for the full 12-hour time"
            " exit (no outcome used). The count check is at least"
            f" {MIN_EVENTS_A_YEAR} events a year; it is not applied here.",
            "",
            *rows,
            "",
            f"Truncated attempts at the end of 2023: {counts['truncated_attempts']}.",
            "",
        ]
    )
    path.with_suffix(".md").write_text(markdown, encoding="utf-8", newline="\n")
    return path, digest
