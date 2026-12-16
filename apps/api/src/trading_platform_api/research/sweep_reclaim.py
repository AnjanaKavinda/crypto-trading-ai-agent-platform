"""``futures-sweep-reclaim-v1``: step 1 (1m klines, counts-only event counter) and
step 2 (the development run of A, B and C, at the end of this module).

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
    """Contiguous 1m candles as scaled integers (open time, low, high, close;
    ``open`` too when read from the files, used by step 2)."""

    start: int
    low: array  # type: ignore[type-arg]
    high: array  # type: ignore[type-arg]
    close: array  # type: ignore[type-arg]
    open: array | None = None  # type: ignore[type-arg]

    def __len__(self) -> int:
        return len(self.low)

    def time(self, index: int) -> int:
        return self.start + index * MINUTE_MS


def parse_month(lines: Iterator[str], symbol: str, month: str) -> Minutes:
    """One month's validated 1m candles; every check fails closed."""
    _refuse_sealed_month(month)
    first, end = _month_bounds(month)
    expected = first
    low, high, close, opens = array("q"), array("q"), array("q"), array("q")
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
        opens.append(o)
        low.append(lo)
        high.append(h)
        close.append(c)
        expected += MINUTE_MS
    if expected != end:
        missing = (end - expected) // MINUTE_MS
        raise SweepError(f"{symbol} {month}: GAP, the last {missing} minute(s) missing")
    return Minutes(first, low, high, close, opens)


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
    joined = Minutes(parts[0].start, array("q"), array("q"), array("q"), array("q"))
    for part in parts:
        if part.start != joined.time(len(joined)):
            raise SweepError(f"{symbol}: months do not join at {part.start}")
        assert joined.open is not None and part.open is not None
        joined.open.extend(part.open)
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


# =====================================================================================
# Step 2: the development run (2021-01-01 -> 2023-12-31), ideas A, B and C.
#
# Pre-registration sections 3-4 and 8 with the reporting list of
# ``claude-note:step1-count-checks`` (comment 7770140317 on #516). One run,
# development data only: no 2024+ row is requested or opened, no holdout test,
# no freeze record and no trial-ledger change. The only verdict is the gate.
#
# Trade (long; shorts mirror):
# - entry: market at the open of the minute after the reclaim (A, B); for C a
#   resting buy at L from that minute for 30 minutes, filled at L in the first
#   minute with a trade strictly through L (Track A footprints);
# - stop: min(lowest low of the run - 0.1 x ATR14(1h), entry - 0.5 x ATR14);
#   R = entry - stop; target entry + 2R. ATR14 is Wilder's on the 1h bars made
#   from the 1m klines, as of the last hour completed at the entry minute (the
#   fill minute for C). Levels are set from the raw entry price (the open, or L);
# - exits: stop, target or the open 12 hours after the entry minute. A bar that
#   opens beyond the stop exits at its open; a bar touching both stop and target
#   takes the stop (counted); a bar opening beyond the target exits at the
#   target. For C, a stop touched in the fill minute is a loss at the stop
#   (counted); the target is not taken in the fill minute;
# - one position per coin; an event is skipped while the coin has an open
#   position (or, for C, a resting order).
# Costs: taker fee 5 bps and slippage 3 bps per side (0.16 % round trip; x1.5
# in the stressed run); C enters as a maker at 2 bps (3 bps stressed) with no
# entry slippage. Funding is settled from the cut 8h funding file on the 1h
# mark open while a position is open (entry < settlement <= exit). Book: 1,000
# USDT, 50 % of equity per coin at entry (capped by free margin), 1x isolated,
# Decimal; the maintenance-tier liquidation check on each 1h mark bar held.
# =====================================================================================

import heapq  # noqa: E402
from dataclasses import field  # noqa: E402
from decimal import localcontext  # noqa: E402

D = Decimal
DEV_END_MS = int(datetime(2024, 1, 1, tzinfo=UTC).timestamp() * 1000)
DEV_START_MS = int(datetime(2021, 1, 1, tzinfo=UTC).timestamp() * 1000)
YEARS = ("2021", "2022", "2023")
TAKER_FEE = D("0.0005")
SLIPPAGE = D("0.0003")
MAKER_FEE = D("0.0002")
STRESS = D("1.5")
ATR_PERIOD = 14
STOP_BUFFER_ATR = D("0.1")
MIN_STOP_ATR = D("0.5")
TARGET_R = D(2)
CAPITAL = D(1000)
SLOTS = 2
GATE_MIN_TRADES = 300
GATE_MAX_DRAWDOWN = D("0.25")
COUNTS_SHA256 = "2223fd10a260f1a0c3508c0ce0f2b7dbdf441737408572acfd01222b70a03a7e"  # pragma: allowlist secret
IDEAS = ("A", "B", "C")
DEV_LABEL = (
    "RESEARCH - futures-sweep-reclaim-v1 development run; simulated, not evidence by"
    " itself; the only verdict is the development gate"
)


def hourly_atr(minutes: Minutes) -> list[Decimal | None]:
    """ATR14 (Wilder) after each 1h bar made from the 1m klines (index = hour)."""
    from trading_platform_api.research.intraday_futures import WilderAtr

    atr = WilderAtr(ATR_PERIOD)
    out: list[Decimal | None] = []
    for i in range(0, len(minutes), 60):
        high = max(minutes.high[i : i + 60])
        low = min(minutes.low[i : i + 60])
        close = minutes.close[i + 59]
        out.append(atr.update(D(high) / SCALE, D(low) / SCALE, D(close) / SCALE))
    return out


def atr_at(
    atrs: Sequence[Decimal | None], minutes: Minutes, moment: int
) -> Decimal | None:
    """ATR as of the last 1h bar completed at ``moment`` (never a later bar)."""
    index = (moment - minutes.start) // HOUR_MS - 1
    return atrs[index] if index >= 0 else None


# ---- the 1h mark and the funding file (cut copies: no 2024 row) ---------------------


@dataclass
class Market:
    funding: dict[int, Decimal]
    marks: dict[int, tuple[Decimal, Decimal, Decimal]]  # open, high, low
    files: dict[str, str]  # name -> sha256


def _refuse_late_rows(path: Path) -> None:
    """Refuse a file that holds a row at or after 2024-01-01: the cut copies
    are used, so no 2024 row is parsed into anything."""
    with path.open("r", encoding="utf-8") as handle:
        for index, line in enumerate(handle):
            if index < 2 or not line.strip():
                continue
            if int(line.split(",", 1)[0]) >= DEV_END_MS:
                raise SweepError(
                    f"{path.name} holds rows from 2024-01-01 on; give the cut copies"
                    " (research-output/orderflow-a/sandbox-inputs)"
                )


def load_market(inputs: Path, symbol: str) -> Market:
    from trading_platform_api.research import intraday_futures as if1

    mark_path = if1.kline_path(inputs, symbol, "mark", "1h")
    funding_file = if1.funding_path(inputs, symbol)
    for path in (mark_path, funding_file):
        if not path.is_file():
            raise SweepError(f"{path} is missing")
        _refuse_late_rows(path)
    hours = funding_file.stem.rsplit("_", 1)[1]
    mark_check = if1.check_file(mark_path, symbol, "mark", "1h")
    funding_check = if1.check_file(funding_file, symbol, "funding", "1h", hours)
    marks = {
        int(r[0]): (D(r[1]), D(r[2]), D(r[3]))
        for r in if1.stream_rows(mark_path, mark_check.sha256, DEV_END_MS)
    }
    funding = {
        int(r[0]): D(r[1])
        for r in if1.stream_rows(funding_file, funding_check.sha256, DEV_END_MS)
    }
    return Market(
        funding,
        marks,
        {mark_path.name: mark_check.sha256, funding_file.name: funding_check.sha256},
    )


# ---- one trade's path and value -------------------------------------------------------


@dataclass
class Path_:
    """The exit of one trade on raw prices (the same at every cost level)."""

    entry_index: int
    entry: Decimal  # raw entry price (open, or L for C)
    stop: Decimal
    target: Decimal
    exit_index: int  # the bar of the exit (or the time-exit bar)
    exit_time: int
    exit_price: Decimal
    reason: str
    both_touch: bool
    stop_in_fill: bool


def _price(value: int) -> Decimal:
    return D(value) / SCALE


def trade_path(
    m: Minutes,
    event: Event,
    entry_index: int,
    entry: Decimal,
    atr: Decimal,
    *,
    limit: bool,
) -> Path_:
    side = 1 if event.direction == "long" else -1
    run = range(
        (event.run_start - m.start) // MINUTE_MS,
        (event.reclaim - m.start) // MINUTE_MS + 1,
    )
    with localcontext() as ctx:
        ctx.prec = 34
        if side > 0:
            extreme = _price(min(m.low[i] for i in run))
            stop = min(extreme - STOP_BUFFER_ATR * atr, entry - MIN_STOP_ATR * atr)
        else:
            extreme = _price(max(m.high[i] for i in run))
            stop = max(extreme + STOP_BUFFER_ATR * atr, entry + MIN_STOP_ATR * atr)
        target = entry + side * TARGET_R * abs(entry - stop)
    assert m.open is not None
    stop_s, target_s = stop * SCALE, target * SCALE
    count = len(m)
    first = entry_index
    if limit:  # the fill minute: only the stop can be taken
        hit = (
            m.low[entry_index] <= stop_s if side > 0 else m.high[entry_index] >= stop_s
        )
        if hit:
            return Path_(
                entry_index,
                entry,
                stop,
                target,
                entry_index,
                m.time(entry_index) + MINUTE_MS,
                stop,
                "STOP",
                False,
                True,
            )
        first = entry_index + 1
    end_index = entry_index + HOLD_MINUTES
    for j in range(first, end_index):
        if j >= count:
            last = count - 1
            return Path_(
                entry_index,
                entry,
                stop,
                target,
                last,
                m.time(last) + MINUTE_MS,
                _price(m.close[last]),
                "END_OF_DATA",
                False,
                False,
            )
        opened = m.open[j]
        if (opened - stop_s) * side <= 0:
            return Path_(
                entry_index,
                entry,
                stop,
                target,
                j,
                m.time(j),
                _price(opened),
                "STOP_GAP",
                False,
                False,
            )
        if side > 0:
            stop_hit, target_hit = m.low[j] <= stop_s, m.high[j] >= target_s
        else:
            stop_hit, target_hit = m.high[j] >= stop_s, m.low[j] <= target_s
        if stop_hit:
            return Path_(
                entry_index,
                entry,
                stop,
                target,
                j,
                m.time(j) + MINUTE_MS,
                stop,
                "STOP",
                target_hit,
                False,
            )
        if target_hit:
            return Path_(
                entry_index,
                entry,
                stop,
                target,
                j,
                m.time(j) + MINUTE_MS,
                target,
                "TARGET",
                False,
                False,
            )
    if end_index >= count:
        last = count - 1
        return Path_(
            entry_index,
            entry,
            stop,
            target,
            last,
            m.time(last) + MINUTE_MS,
            _price(m.close[last]),
            "END_OF_DATA",
            False,
            False,
        )
    return Path_(
        entry_index,
        entry,
        stop,
        target,
        end_index,
        m.time(end_index),
        _price(m.open[end_index]),
        "TIME",
        False,
        False,
    )


def trade_costs(limit: bool, multiplier: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """(entry fee, entry slippage, exit fee+slippage split later) per side."""
    entry_fee = (MAKER_FEE if limit else TAKER_FEE) * multiplier
    entry_slip = D(0) if limit else SLIPPAGE * multiplier
    return entry_fee, entry_slip, TAKER_FEE * multiplier


def value_trade(
    path: Path_,
    side: int,
    *,
    limit: bool,
    multiplier: Decimal,
    notional: Decimal,
    symbol: str,
    m: Minutes,
    market: Market,
    margins: Any,
    entry_time: int,
) -> dict[str, Any]:
    """Fills, costs, funding, the liquidation check and the net return per USDT
    of notional (IF1's formula), plus the open value at each day end held."""
    entry_fee, entry_slip, exit_fee = trade_costs(limit, multiplier)
    exit_slip = SLIPPAGE * multiplier
    with localcontext() as ctx:
        ctx.prec = 34
        fill_in = path.entry * (1 + side * entry_slip)
        units = 1 / fill_in
        funding = D(0)
        exit_time, exit_price, reason = path.exit_time, path.exit_price, path.reason
        liquidated = False
        day_marks: list[tuple[int, Decimal]] = []

        def value(price: Decimal) -> Decimal:
            proceeds = units * price * (1 - side * exit_slip)
            return side * (proceeds - 1) - entry_fee - exit_fee * proceeds + funding

        hour = entry_time - entry_time % HOUR_MS
        while hour <= exit_time:
            if entry_time < hour and hour in market.funding:  # entry < T <= exit
                settle = market.marks.get(hour)
                if settle is None:
                    raise SweepError(
                        f"{symbol} {hour}: funding settlement without a 1h mark"
                    )
                funding -= side * market.funding[hour] * units * settle[0]
            if hour >= exit_time:
                break
            mark = market.marks.get(hour)
            if mark is None:
                raise SweepError(
                    f"{symbol} {hour}: no 1h mark while a position is held"
                    " (UNAVAILABLE)"
                )
            worst = mark[2] if side > 0 else mark[1]
            at = datetime.fromtimestamp(hour / 1000, UTC)
            maintenance = margins.maintenance(symbol, at, notional * units * worst)
            balance = notional * (1 + funding + side * (units * worst - 1))
            if balance <= maintenance:
                liquidated, reason = True, "LIQUIDATION"
                exit_time, exit_price = max(hour, entry_time), worst
                break
            day_end = hour + HOUR_MS
            if day_end % 86_400_000 == 0 and entry_time < day_end < exit_time:
                index = (day_end - m.start) // MINUTE_MS - 1
                day_marks.append((day_end, value(_price(m.close[index]))))
            hour += HOUR_MS
        if liquidated:
            net = -(1 + entry_fee)
        else:
            net = value(exit_price)
        gross = side * (exit_price / path.entry - 1)
        r_frac = abs(path.entry - path.stop) / path.entry
    return {
        "net": net,
        "gross": gross,
        "funding": funding,
        "costs": gross + funding - net,
        "reason": reason,
        "exit_time": exit_time,
        "exit_price": exit_price,
        "liquidated": liquidated,
        "r_frac": r_frac,
        "day_marks": day_marks,
    }


# ---- the book ------------------------------------------------------------------------


@dataclass
class Candidate:
    symbol: str
    event: Event
    b_status: str  # SWEEP / NO_SWEEP / GAP
    c_fill: tuple[str, int | None]  # FILLED + minute / UNFILLED / GAP / TRUNCATED


@dataclass
class BookResult:
    idea: str
    multiplier: Decimal
    trades: list[dict[str, Any]] = field(default_factory=list)
    skipped_busy: int = 0
    skipped_no_atr: int = 0
    skipped_no_margin: int = 0
    excluded_gap: int = 0
    unfilled: int = 0
    truncated: int = 0
    equity: Decimal = CAPITAL


def _ms_iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat().replace("+00:00", "Z")


def run_book(
    idea: str,
    multiplier: Decimal,
    candidates: Sequence[Candidate],
    minutes: dict[str, Minutes],
    atrs: dict[str, list[Decimal | None]],
    markets: dict[str, Market],
    margins: Any,
) -> BookResult:
    """One idea at one cost level, both coins in one 1,000 USDT book."""
    book = BookResult(idea, multiplier)
    busy_until = {s: -1 for s in minutes}
    open_notional: dict[str, Decimal] = {}
    exits: list[tuple[int, str, Decimal]] = []  # (exit time, symbol, pnl)

    def settle_until(moment: int) -> None:
        while exits and exits[0][0] <= moment:
            _at, symbol, pnl = heapq.heappop(exits)
            book.equity += pnl
            open_notional.pop(symbol, None)

    for cand in sorted(
        candidates, key=lambda c: (c.event.entry, c.symbol, c.event.direction)
    ):
        event, symbol = cand.event, cand.symbol
        if idea == "B" and cand.b_status != "SWEEP":
            if cand.b_status == "GAP":
                book.excluded_gap += 1
            continue
        decided = event.entry
        settle_until(decided)
        if decided < busy_until[symbol]:
            book.skipped_busy += 1
            continue
        m = minutes[symbol]
        limit = idea == "C"
        entry_time = event.entry
        if limit:
            status, fill = cand.c_fill
            if status != "FILLED" or fill is None:
                if status == "GAP":
                    book.excluded_gap += 1
                elif status == "TRUNCATED":
                    book.truncated += 1
                else:
                    book.unfilled += 1
                    busy_until[symbol] = event.entry + LIMIT_MINUTES * MINUTE_MS
                continue
            entry_time = fill
        atr = atr_at(atrs[symbol], m, entry_time)
        if atr is None or atr <= 0:
            book.skipped_no_atr += 1
            continue
        index = (entry_time - m.start) // MINUTE_MS
        assert m.open is not None
        entry = D(event.level) / SCALE if limit else _price(m.open[index])
        committed = sum(open_notional.values(), D(0))
        notional = min(book.equity / SLOTS, book.equity - committed)
        if notional <= 0:
            book.skipped_no_margin += 1
            continue
        side = 1 if event.direction == "long" else -1
        path = trade_path(m, event, index, entry, atr, limit=limit)
        valued = value_trade(
            path,
            side,
            limit=limit,
            multiplier=multiplier,
            notional=notional,
            symbol=symbol,
            m=m,
            market=markets[symbol],
            margins=margins,
            entry_time=entry_time,
        )
        pnl = notional * valued["net"]
        busy_until[symbol] = valued["exit_time"]
        open_notional[symbol] = notional
        heapq.heappush(exits, (valued["exit_time"], symbol, pnl))
        book.trades.append(
            {
                "coin": symbol,
                "side": event.direction,
                "b_status": cand.b_status,
                "event_time": _ms_iso(event.reclaim),
                "run_start": _ms_iso(event.run_start),
                "level": str(D(event.level) / SCALE),
                "entry_time": _ms_iso(entry_time),
                "entry_ms": entry_time,
                "entry_price": str(entry),
                "stop": str(path.stop),
                "target": str(path.target),
                "atr14_1h": str(atr),
                "r_pct": valued["r_frac"] * 100,
                "exit_time": _ms_iso(valued["exit_time"]),
                "exit_ms": valued["exit_time"],
                "exit_price": str(valued["exit_price"]),
                "exit_type": valued["reason"],
                "both_touch": path.both_touch,
                "stop_in_fill_minute": path.stop_in_fill,
                "gross": valued["gross"],
                "costs": valued["costs"],
                "funding": valued["funding"],
                "net": valued["net"],
                "notional": notional,
                "pnl": pnl,
                "liquidated": valued["liquidated"],
                "day_marks": valued["day_marks"],
            }
        )
    settle_until(DEV_END_MS + 1)
    return book


def daily_equity(book: BookResult) -> list[tuple[str, Decimal]]:
    """Equity at each UTC day end (open positions at that day's last close)."""
    open_value: dict[int, Decimal] = {}
    for t in book.trades:
        for day_end, value in t["day_marks"]:
            if t["entry_ms"] < day_end < t["exit_ms"]:
                open_value[day_end] = (
                    open_value.get(day_end, D(0)) + t["notional"] * value
                )
    closed = sorted(book.trades, key=lambda t: t["exit_ms"])
    out = []
    realised = CAPITAL
    k = 0
    day = DEV_START_MS + 86_400_000
    while day <= DEV_END_MS:
        while k < len(closed) and closed[k]["exit_ms"] <= day:
            realised += closed[k]["pnl"]
            k += 1
        out.append(
            (_ms_iso(day - 86_400_000)[:10], realised + open_value.get(day, D(0)))
        )
        day += 86_400_000
    return out


def max_drawdown(values: Sequence[Decimal]) -> Decimal:
    peak, worst = None, D(0)
    for v in values:
        if peak is None or v > peak:
            peak = v
        elif peak > 0:
            worst = max(worst, (peak - v) / peak)
    return worst


# ---- tables, the gate and the report -------------------------------------------------


def _mean(values: Sequence[Decimal]) -> Decimal | None:
    return None if not values else sum(values, D(0)) / len(values)


def _q(value: Decimal | None, places: str = "1E-8") -> str | None:
    return None if value is None else str(value.quantize(D(places)))


def metrics(
    trades: Sequence[dict[str, Any]], stressed: dict[int, Decimal]
) -> dict[str, Any]:
    nets = [t["net"] for t in trades]
    wins = [n for n in nets if n > 0]
    losses = [n for n in nets if n < 0]
    exits: dict[str, int] = {}
    for t in trades:
        exits[t["exit_type"]] = exits.get(t["exit_type"], 0) + 1
    with localcontext() as ctx:
        ctx.prec = 34
        r = [t["r_pct"] / 100 for t in trades]
        return {
            "trades": len(trades),
            "win_rate": _q(D(len(wins)) / len(nets) if nets else None, "1E-4"),
            "net_per_trade_1x": _q(_mean(nets)),
            "net_per_trade_1_5x": _q(_mean([stressed[id(t)] for t in trades])),
            "expectancy_r": _q(
                _mean([n / rr for n, rr in zip(nets, r, strict=True)]), "1E-4"
            ),
            "average_r_pct": _q(_mean([t["r_pct"] for t in trades]), "1E-4"),
            "cost_share_of_r": _q(
                _mean([t["costs"] / rr for t, rr in zip(trades, r, strict=True)]),
                "1E-4",
            ),
            "profit_factor": _q(
                sum(wins, D(0)) / -sum(losses, D(0)) if losses else None, "1E-4"
            ),
            "exits": dict(sorted(exits.items())),
            "both_touch_bars": sum(1 for t in trades if t["both_touch"]),
        }


def gate(
    trades: Sequence[dict[str, Any]],
    stressed: dict[int, Decimal],
    drawdown: Decimal,
    liquidations: int,
) -> dict[str, Any]:
    """Pre-registration section 8, in order; the first failed condition decides."""
    by_year = {y: [t["net"] for t in trades if t["entry_time"][:4] == y] for y in YEARS}
    mean_2022, mean_2023 = _mean(by_year["2022"]), _mean(by_year["2023"])
    pooled_stressed = _mean([stressed[id(t)] for t in trades])
    conditions = [
        ("at least 300 trades", len(trades) >= GATE_MIN_TRADES, len(trades)),
        (
            "net per trade at 1x above zero in 2022",
            mean_2022 is not None and mean_2022 > 0,
            _q(mean_2022),
        ),
        (
            "net per trade at 1x above zero in 2023",
            mean_2023 is not None and mean_2023 > 0,
            _q(mean_2023),
        ),
        (
            "pooled net per trade at 1.5x above zero",
            pooled_stressed is not None and pooled_stressed > 0,
            _q(pooled_stressed),
        ),
        (
            "max drawdown on daily equity <= 25%",
            drawdown <= GATE_MAX_DRAWDOWN,
            _q(drawdown, "1E-6"),
        ),
        ("no liquidation", liquidations == 0, liquidations),
    ]
    failed = [name for name, ok, _v in conditions if not ok]
    return {
        "result": "PASS_DEVELOPMENT_GATE" if not failed else "FAIL",
        "deciding_condition": "all conditions met" if not failed else failed[0],
        "conditions": [
            {"condition": n, "met": ok, "value": v} for n, ok, v in conditions
        ],
        "note": "PASS means only that the holdout may be read once, after the idea's freeze record is posted.",
    }


def _json_trade(
    t: dict[str, Any], stressed: Decimal, stressed_costs: Decimal
) -> dict[str, Any]:
    out = {k: v for k, v in t.items() if k not in ("day_marks", "entry_ms", "exit_ms")}
    for key in ("r_pct", "gross", "costs", "funding", "net", "notional", "pnl"):
        out[key] = _q(t[key])
    out["net_1_5x"] = _q(stressed)
    out["costs_1_5x"] = _q(stressed_costs)
    return out


def idea_report(
    idea: str, base: BookResult, stress: BookResult
) -> tuple[dict[str, Any], dict[int, Decimal]]:
    keyed = {(t["coin"], t["entry_ms"]): t for t in stress.trades}
    stressed: dict[int, Decimal] = {}
    stressed_costs: dict[int, Decimal] = {}
    for t in base.trades:
        twin = keyed.get((t["coin"], t["entry_ms"]))
        if twin is None:
            raise SweepError(
                f"{idea}: the 1.5x book has no trade at {t['entry_time']} {t['coin']}"
            )
        stressed[id(t)] = twin["net"]
        stressed_costs[id(t)] = twin["costs"]
    equity = daily_equity(base)
    equity_stress = daily_equity(stress)
    drawdown = max_drawdown([v for _d, v in equity])
    liquidations = sum(1 for t in base.trades if t["liquidated"])
    tables: dict[str, Any] = {"by_year": {}, "by_coin": {}, "by_side": {}}
    for y in YEARS:
        chosen = [t for t in base.trades if t["entry_time"][:4] == y]
        row = metrics(chosen, stressed)
        row["max_drawdown"] = _q(
            max_drawdown([v for d, v in equity if d[:4] == y]), "1E-6"
        )
        tables["by_year"][y] = row
    for coin in COINS:
        tables["by_coin"][coin] = metrics(
            [t for t in base.trades if t["coin"] == coin], stressed
        )
    for side in ("long", "short"):
        tables["by_side"][side] = metrics(
            [t for t in base.trades if t["side"] == side], stressed
        )
    with localcontext() as ctx:
        ctx.prec = 34
        returns = [
            b / a - 1
            for (_x, a), (_y, b) in zip(
                [("start", CAPITAL), *equity[:-1]], equity, strict=True
            )
        ]
        mean = _mean(returns) or D(0)
        sd = (
            sum(((r - mean) ** 2 for r in returns), D(0)) / max(len(returns) - 1, 1)
        ).sqrt()
        sharpe = None if sd == 0 else mean / sd * D(365).sqrt()
    report: dict[str, Any] = {
        "trades": len(base.trades),
        "net_per_trade_1x": _q(_mean([t["net"] for t in base.trades])),
        "net_per_trade_1_5x": _q(_mean(list(stressed.values()))),
        "final_equity_1x": _q(equity[-1][1] if equity else CAPITAL, "1E-4"),
        "final_equity_1_5x": _q(
            equity_stress[-1][1] if equity_stress else CAPITAL, "1E-4"
        ),
        "max_drawdown_daily_1x": _q(drawdown, "1E-6"),
        "liquidations": liquidations,
        "sharpe_indicative": _q(sharpe, "1E-4"),
        "skipped": {
            "position_open": base.skipped_busy,
            "no_atr": base.skipped_no_atr,
            "no_free_margin": base.skipped_no_margin,
            "excluded_for_gaps": base.excluded_gap,
        },
        "gate": gate(base.trades, stressed, drawdown, liquidations),
        "tables": tables,
        "both_touch_bars": sum(1 for t in base.trades if t["both_touch"]),
        "daily_equity_1x": [[d, _q(v, "1E-6")] for d, v in equity],
        "daily_equity_1_5x": [[d, _q(v, "1E-6")] for d, v in equity_stress],
        "trade_list": [
            _json_trade(t, stressed[id(t)], stressed_costs[id(t)]) for t in base.trades
        ],
    }
    if idea == "C":
        report["c"] = {
            "fills": len(base.trades),
            "unfilled_events": base.unfilled,
            "unknown_gap": base.excluded_gap,
            "truncated": base.truncated,
            "stop_in_fill_minute": sum(
                1 for t in base.trades if t["stop_in_fill_minute"]
            ),
        }
    return report, stressed


def dropped_by_b(
    a_trades: Sequence[dict[str, Any]], stressed: dict[int, Decimal]
) -> dict[str, Any]:
    """A's trades whose event has no sweep (B's whole content), and A's
    events excluded from B for gaps."""
    out: dict[str, Any] = {}
    for y in (*YEARS, "all"):
        chosen = [
            t
            for t in a_trades
            if t["b_status"] == "NO_SWEEP" and (y == "all" or t["entry_time"][:4] == y)
        ]
        out[y] = {
            "trades": len(chosen),
            "net_per_trade_1x": _q(_mean([t["net"] for t in chosen])),
            "net_per_trade_1_5x": _q(_mean([stressed[id(t)] for t in chosen])),
        }
    out["gap_excluded_in_a"] = sum(1 for t in a_trades if t["b_status"] == "GAP")
    return out


def development_run(
    klines: Path,
    prints: Footprints,
    inputs: Path,
    margins_path: Path,
    counts_path: Path,
    out: Path,
    *,
    code_commit: str,
) -> tuple[Path, str, dict[str, Any]]:
    """The one development run of A, B and C (2021-01-01 -> 2023-12-31)."""
    from trading_platform_api.research import provenance, trial_ledger
    from trading_platform_api.research.short_term import load_margins

    done = out / "development-run.json"
    if done.exists():
        raise SweepError(
            "the development run already ran (development-run.json); refused"
        )
    counts_sha = provenance.file_sha256(counts_path)
    if counts_sha != COUNTS_SHA256:
        raise SweepError(
            "the step-1 counts file does not match the posted sha256; refused"
        )
    ledger_rows, ledger_sha = trial_ledger.load()
    margins = load_margins(margins_path)
    minutes = {s: load_minutes(klines, s) for s in COINS}
    atrs = {s: hourly_atr(minutes[s]) for s in COINS}
    markets = {s: load_market(inputs, s) for s in COINS}
    candidates: list[Candidate] = []
    for s in COINS:
        events, _truncated = find_events(minutes[s], s, DEV_START_MS, DEV_END_MS)
        for e in events:
            candidates.append(
                Candidate(s, e, b_status(e, prints), c_fill(e, prints, DEV_END_MS))
            )
    ideas: dict[str, Any] = {}
    stressed_a: dict[int, Decimal] = {}
    a_base: BookResult | None = None
    for idea in IDEAS:
        base = run_book(idea, D(1), candidates, minutes, atrs, markets, margins)
        stress = run_book(idea, STRESS, candidates, minutes, atrs, markets, margins)
        report, stressed = idea_report(idea, base, stress)
        ideas[idea] = report
        if idea == "A":
            a_base, stressed_a = base, stressed
    assert a_base is not None
    ideas["B"]["dropped_by_b"] = dropped_by_b(a_base.trades, stressed_a)
    inputs_sha = {
        "klines_manifest": provenance.file_sha256(klines / "manifest.jsonl"),
        "footprint_manifest": provenance.file_sha256(of.manifest_path(prints.root)),
        "margin_tiers": provenance.file_sha256(margins_path),
        "step1_counts": counts_sha,
    }
    for s in COINS:
        inputs_sha.update(markets[s].files)
    document = {
        "label": DEV_LABEL,
        "study": STUDY_ID,
        "stage": "development",
        "evidence": False,
        "provenance": {
            "code_commit": code_commit,
            "dirty": False,
            "inputs_sha256": inputs_sha,
            "ledger_sha256": ledger_sha,
            "ledger_n": trial_ledger.trial_count(ledger_rows),
        },
        "window": ["2021-01-01", "2023-12-31"],
        "costs": {
            "taker_fee": str(TAKER_FEE),
            "slippage": str(SLIPPAGE),
            "maker_fee_c_entry": str(MAKER_FEE),
            "stress_multiplier": str(STRESS),
        },
        "ideas": ideas,
        "not_computed": "edge bootstrap, random-filter control and paired test (holdout tests)",
    }
    text = json.dumps(document, indent=2, sort_keys=True, default=str) + "\n"
    digest = hashlib.sha256(text.encode()).hexdigest()
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"development-{digest[:16]}.json"
    path.write_text(text, encoding="utf-8", newline="\n")
    path.with_suffix(".md").write_text(
        development_markdown(document, digest), encoding="utf-8", newline="\n"
    )
    done.write_text(
        json.dumps({"report": path.name, "sha256": digest}) + "\n", encoding="utf-8"
    )
    return path, digest, document


def development_markdown(document: dict[str, Any], digest: str) -> str:
    lines = [
        f"# {STUDY_ID}: development run (2021-01-01 → 2023-12-31)",
        "",
        f"{DEV_LABEL}. JSON sha256 `{digest}`, code commit `{document['provenance']['code_commit']}`.",
        "",
    ]
    head = "| | Trades | Win rate | Net/trade 1x | Net/trade 1.5x | Exp. R | Avg R % | Cost/R | PF | Max DD | Exits | Both-touch |"
    rule = "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|"
    for idea, r in document["ideas"].items():
        lines += [
            f"## Idea {idea}: gate {r['gate']['result']} ({r['gate']['deciding_condition']})",
            "",
            f"Trades {r['trades']}; net per trade {r['net_per_trade_1x']} (1x) / {r['net_per_trade_1_5x']} (1.5x);"
            f" final equity {r['final_equity_1x']} / {r['final_equity_1_5x']} USDT; max daily drawdown"
            f" {r['max_drawdown_daily_1x']}; liquidations {r['liquidations']}; Sharpe (indicative only)"
            f" {r['sharpe_indicative']}; skipped {r['skipped']}.",
            "",
            head,
            rule,
        ]
        for group in ("by_year", "by_coin", "by_side"):
            for key, m in r["tables"][group].items():
                lines.append(
                    f"| {key} | {m['trades']} | {m['win_rate']} | {m['net_per_trade_1x']} | {m['net_per_trade_1_5x']} |"
                    f" {m['expectancy_r']} | {m['average_r_pct']} | {m['cost_share_of_r']} | {m['profit_factor']} |"
                    f" {m.get('max_drawdown', '')} | {m['exits']} | {m['both_touch_bars']} |"
                )
        lines.append("")
        if "dropped_by_b" in r:
            lines += [
                f"Events in A but not in B (B's whole content): {r['dropped_by_b']}",
                "",
            ]
        if "c" in r:
            lines += [f"C fills: {r['c']}", ""]
    lines += [f"Not computed on development: {document['not_computed']}.", ""]
    return "\n".join(lines)
