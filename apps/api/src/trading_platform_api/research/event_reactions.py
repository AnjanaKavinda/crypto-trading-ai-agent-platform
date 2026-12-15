"""Forward event-reaction log, run by the daily check (#516 event calendar, PR 3).

``owner-answer:event-impact-analysis`` and ``owner-answer:event-calendar-defaults``
on #516. Descriptive only: no trial-ledger entry, no trading rule, nothing
feeds the signal engine. News — not evidence.

Each daily-check run, under ``research-data/events/``:

1. **Announcement capture.** Every announcement the best-effort reader returns
   is appended once (by code) to ``announcements.jsonl`` with its tags and tag
   rule version, so items that scroll off Binance's newest-20 lists stay
   logged. Each run appends one line to ``announcement-runs.jsonl``
   (AVAILABLE with counts, or UNAVAILABLE with the reason); no item is ever
   invented.
2. **Reactions.** Every event whose time + 24 h + ``BUFFER`` has passed and that
   has no record yet gets one line in ``reactions.jsonl``:
   - calendar events (``event-calendar-v1``, active only);
   - captured announcements tagged ``markets``, ``all_usdm`` or
     ``usdm_unnamed``. The event time is the **publish time**; v1 does not read
     maintenance windows out of titles.

For each of the 7 markets, public Binance USDⓈ-M klines (no key) are fetched,
stored as the raw response (gzip, ``mtime`` 0) with the sha256 of the raw
bytes, and measured in ``Decimal``:

- 1m candles from T − 60 m to T + 24 h (1,500 candles, one request). T is the
  event time floored to the minute; the anchor is the open of the candle at T.
- ``-60m``: return anchor / open(T − 60 m) − 1, and the high-low range over
  [T − 60 m, T) divided by the anchor.
- ``+5m``, ``+15m``, ``+1h``, ``+4h``, ``+24h``: return close(T + k − 1 m) /
  anchor − 1, and the high-low range over [T, T + k) divided by the anchor.
- A window with any missing candle is ``INCOMPLETE`` with the reason; nothing
  is filled or estimated. Without the anchor candle every window is
  ``INCOMPLETE``.
- Baseline ("normal hour"): the median of (high − low) / open of the 1h candles
  at the same weekday and UTC hour in each of the previous 8 weeks, leaving out
  any hour within ± 2 h of a calendar event. Hours before the calendar's
  coverage cannot be checked for events; they are used and counted as
  ``hours_unchecked``.

Idempotent: an event with a record is never measured again. A fetch failure
writes nothing for that event (it is retried next run) and never stops the
others. At most ``MAX_EVENTS_PER_RUN`` events are measured per run; the rest
stay pending and are caught up on later runs.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api.research.announcements import (
    MARKETS,
    TAG_RULE_VERSION,
    Announcement,
    AnnouncementsUnavailable,
)
from trading_platform_api.research.event_calendar import EventCalendar

RECORD_VERSION = "event-reaction-v1"
KLINES_URL = "https://fapi.binance.com/fapi/v1/klines"
MINUTE = timedelta(minutes=1)
HOUR = timedelta(hours=1)
WEEK = timedelta(days=7)
BUFFER = timedelta(minutes=15)
PRE = timedelta(minutes=60)
POST = timedelta(hours=24)
WINDOWS: tuple[tuple[str, timedelta], ...] = (
    ("+5m", timedelta(minutes=5)),
    ("+15m", timedelta(minutes=15)),
    ("+1h", timedelta(hours=1)),
    ("+4h", timedelta(hours=4)),
    ("+24h", timedelta(hours=24)),
)
BASELINE_WEEKS = 8
EVENT_EXCLUSION = timedelta(hours=2)
MAX_EVENTS_PER_RUN = 25
REACTION_TAGS = frozenset({"markets", "all_usdm", "usdm_unnamed"})
PLACES = Decimal("0.000000000001")
TIME_NOTE = (
    "Binance announcements use the publish time as the event time; "
    "maintenance windows in titles are not read (v1)."
)

ANNOUNCEMENTS_FILE = "announcements.jsonl"
ANNOUNCEMENT_RUNS_FILE = "announcement-runs.jsonl"
REACTIONS_FILE = "reactions.jsonl"
RAW_FOLDER = "raw"

# (url, params) -> raw response bytes; raises httpx.HTTPError on failure.
Fetch = Callable[[str, dict[str, str | int]], bytes]


class KlineError(ValueError):
    """A klines response is not in the documented form."""


@dataclass(frozen=True)
class Candle:
    open_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


@dataclass(frozen=True)
class Event:
    event_id: str
    source: str  # calendar | binance
    event_type: str
    name: str
    time: datetime
    detail: dict[str, Any]


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def _floor(moment: datetime, step: timedelta) -> datetime:
    seconds = int(step.total_seconds())
    return datetime.fromtimestamp(int(moment.timestamp()) // seconds * seconds, tz=UTC)


def decimal_text(value: Decimal) -> str:
    """Fixed-point text at 12 places (deterministic, no exponent form)."""
    return format(value.quantize(PLACES), "f")


def _decimal(value: Any) -> Decimal:
    if not isinstance(value, str):
        raise KlineError("a price is not a string")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise KlineError(f"bad price {value!r}") from exc
    if not number.is_finite() or number <= 0:
        raise KlineError(f"bad price {value!r}")
    return number


def parse_klines(
    raw: bytes, step: timedelta, start: datetime, end: datetime
) -> dict[int, Candle]:
    """Validate a klines response for [start, end); keyed by open time (ms)."""
    try:
        rows = json.loads(raw)
    except ValueError as exc:
        raise KlineError("not JSON") from exc
    if not isinstance(rows, list):
        raise KlineError("not a list of candles")
    step_ms = int(step.total_seconds() * 1000)
    candles: dict[int, Candle] = {}
    last = None
    for row in rows:
        if not isinstance(row, list) or len(row) < 7:
            raise KlineError("a candle is not a list of at least 7 fields")
        opened, closed = row[0], row[6]
        if not isinstance(opened, int) or isinstance(opened, bool):
            raise KlineError("bad open time")
        if closed != opened + step_ms - 1:
            raise KlineError(f"candle {opened}: close time does not match")
        if opened % step_ms or not _ms(start) <= opened < _ms(end):
            raise KlineError(f"candle {opened}: outside the requested window")
        if last is not None and opened <= last:
            raise KlineError(f"candle {opened}: not in time order")
        last = opened
        o, h, low, c = (_decimal(row[i]) for i in (1, 2, 3, 4))
        if h < max(o, c, low) or low > min(o, c):
            raise KlineError(f"candle {opened}: high/low inconsistent")
        candles[opened] = Candle(opened, o, h, low, c)
    return candles


def _span(
    candles: dict[int, Candle], start: datetime, end: datetime
) -> tuple[list[Candle], list[int]]:
    wanted = range(_ms(start), _ms(end), int(MINUTE.total_seconds() * 1000))
    present = [candles[t] for t in wanted if t in candles]
    missing = [t for t in wanted if t not in candles]
    return present, missing


def _incomplete(reason: str, expected: int, got: int) -> dict[str, Any]:
    return {
        "status": "INCOMPLETE",
        "reason": reason,
        "candles": got,
        "expected": expected,
    }


def measure_windows(
    candles: dict[int, Candle], anchor_time: datetime
) -> dict[str, Any]:
    """Return and range per window; INCOMPLETE on any missing candle."""
    windows: dict[str, Any] = {}
    anchor = candles.get(_ms(anchor_time))
    spans = [("-60m", anchor_time - PRE, anchor_time)] + [
        (name, anchor_time, anchor_time + length) for name, length in WINDOWS
    ]
    for name, start, end in spans:
        present, missing = _span(candles, start, end)
        expected = len(present) + len(missing)
        if anchor is None:
            windows[name] = _incomplete(
                "no candle at the event minute (no anchor)", expected, len(present)
            )
            continue
        if missing:
            first = datetime.fromtimestamp(missing[0] / 1000, tz=UTC)
            windows[name] = _incomplete(
                f"{len(missing)} missing 1m candle(s), first at {_iso(first)}",
                expected,
                len(present),
            )
            continue
        high = max(c.high for c in present)
        low = min(c.low for c in present)
        if name == "-60m":
            ret = anchor.open / present[0].open - 1
        else:
            ret = present[-1].close / anchor.open - 1
        windows[name] = {
            "status": "COMPLETE",
            "return": decimal_text(ret),
            "range": decimal_text((high - low) / anchor.open),
            "candles": len(present),
            "expected": expected,
        }
    return windows


def median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def baseline_hours(event_hour: datetime) -> list[datetime]:
    return [event_hour - WEEK * week for week in range(1, BASELINE_WEEKS + 1)]


def measure_baseline(
    candles: dict[int, Candle], event_hour: datetime, calendar: EventCalendar
) -> dict[str, Any]:
    used: list[Decimal] = []
    excluded = missing = unchecked = 0
    times = [e.scheduled_utc for e in calendar.events if e.active]
    for hour in baseline_hours(event_hour):
        if any(
            hour - EVENT_EXCLUSION <= t < hour + HOUR + EVENT_EXCLUSION for t in times
        ):
            excluded += 1
            continue
        candle = candles.get(_ms(hour))
        if candle is None:
            missing += 1
            continue
        if not calendar.covers(hour):
            unchecked += 1
        used.append((candle.high - candle.low) / candle.open)
    base = {
        "hours_used": len(used),
        "hours_excluded_event": excluded,
        "hours_missing": missing,
        "hours_unchecked": unchecked,
    }
    if not used:
        return {**base, "status": "UNAVAILABLE", "median_1h_range": None}
    return {
        **base,
        "status": "AVAILABLE",
        "median_1h_range": decimal_text(median(used)),
    }


# --- storage --------------------------------------------------------------------


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    records = []
    for number, line in enumerate(path.read_text("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict):
            raise ValueError(f"{path.name} line {number}: not an object")
        records.append(record)
    return records


def append_jsonl(path: Path, records: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")
            handle.flush()


def _store_raw(root: Path, event_id: str, name: str, raw: bytes) -> dict[str, Any]:
    folder = root / RAW_FOLDER / event_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.json.gz"
    path.write_bytes(gzip.compress(raw, mtime=0))
    return {
        "file": path.relative_to(root).as_posix(),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
    }


def capture_announcements(
    root: Path,
    read: Callable[[], list[Announcement]],
    now: datetime,
) -> dict[str, Any]:
    """Append new announcements by code; one run line either way."""
    path = root / ANNOUNCEMENTS_FILE
    try:
        items = read()
    except AnnouncementsUnavailable as exc:
        run: dict[str, Any] = {
            "run_at": _iso(now),
            "status": "UNAVAILABLE",
            "reason": exc.reason,
            "detail": exc.detail,
        }
        append_jsonl(root / ANNOUNCEMENT_RUNS_FILE, [run])
        return run
    known = {r.get("code") for r in read_jsonl(path)}
    new = [
        {
            "code": item.code,
            "title": item.title,
            "published_utc": _iso(item.published),
            "catalog_id": item.catalog_id,
            "catalog_name": item.catalog_name,
            "category": item.category,
            "affects": list(item.affects),
            "tag": item.tag,
            "tag_rule_version": TAG_RULE_VERSION,
            "first_seen_utc": _iso(now),
        }
        for item in sorted(items, key=lambda a: (a.published, a.code))
        if item.code not in known
    ]
    append_jsonl(path, new)
    run = {
        "run_at": _iso(now),
        "status": "AVAILABLE",
        "read": len(items),
        "new": len(new),
    }
    append_jsonl(root / ANNOUNCEMENT_RUNS_FILE, [run])
    return run


def due_events(root: Path, calendar: EventCalendar) -> list[Event]:
    """Calendar events and tagged captured announcements, in time order."""
    events = [
        Event(
            event_id=e.id,
            source="calendar",
            event_type=e.type,
            name=e.name,
            time=e.scheduled_utc,
            detail={
                "impact": e.impact,
                "time_basis": e.time_basis,
                "calendar_version": calendar.version,
                "calendar_sha256": calendar.sha256,
            },
        )
        for e in calendar.events
        if e.active
    ]
    for item in read_jsonl(root / ANNOUNCEMENTS_FILE):
        if item.get("tag") not in REACTION_TAGS:
            continue
        events.append(
            Event(
                event_id=f"binance-{item['code']}",
                source="binance",
                event_type=f"binance_{item['category']}",
                name=str(item["title"]),
                time=datetime.fromisoformat(
                    str(item["published_utc"]).replace("Z", "+00:00")
                ),
                detail={
                    "tag": item["tag"],
                    "affects": item["affects"],
                    "tag_rule_version": item["tag_rule_version"],
                    "time_note": TIME_NOTE,
                },
            )
        )
    return sorted(events, key=lambda e: (e.time, e.event_id))


def _fetch_klines(
    fetch: Fetch, symbol: str, interval: str, start: datetime, end: datetime
) -> bytes:
    return fetch(
        KLINES_URL,
        {
            "symbol": symbol,
            "interval": interval,
            "startTime": _ms(start),
            "endTime": _ms(end) - 1,
            "limit": 1500,
        },
    )


def measure_event(
    root: Path, event: Event, calendar: EventCalendar, fetch: Fetch, now: datetime
) -> dict[str, Any]:
    """Fetch, store and measure one event for every market (raises on a fetch error)."""
    anchor = _floor(event.time, MINUTE)
    hour = _floor(event.time, HOUR)
    minute_span = (anchor - PRE, anchor + POST)
    hour_span = (hour - WEEK * BASELINE_WEEKS, hour - WEEK + HOUR)
    # Every market is fetched and validated before anything is stored.
    fetched = []
    for symbol in MARKETS:
        minute_raw = _fetch_klines(fetch, symbol, "1m", *minute_span)
        hour_raw = _fetch_klines(fetch, symbol, "1h", *hour_span)
        fetched.append(
            (
                symbol,
                minute_raw,
                parse_klines(minute_raw, MINUTE, *minute_span),
                hour_raw,
                parse_klines(hour_raw, HOUR, *hour_span),
            )
        )
    markets: dict[str, Any] = {}
    for symbol, minute_raw, minutes, hour_raw, hours in fetched:
        windows = measure_windows(minutes, anchor)
        complete = all(w["status"] == "COMPLETE" for w in windows.values())
        anchor_candle = minutes.get(_ms(anchor))
        markets[symbol] = {
            "status": "COMPLETE" if complete else "INCOMPLETE",
            "anchor_open": None if anchor_candle is None else str(anchor_candle.open),
            "windows": windows,
            "baseline": measure_baseline(hours, hour, calendar),
            "raw_1m": _store_raw(root, event.event_id, f"{symbol}_1m", minute_raw),
            "raw_1h": _store_raw(root, event.event_id, f"{symbol}_1h", hour_raw),
        }
    return {
        "record_version": RECORD_VERSION,
        "event_id": event.event_id,
        "source": event.source,
        "event_type": event.event_type,
        "name": event.name,
        "event_time_utc": _iso(event.time),
        "anchor_minute_utc": _iso(anchor),
        "recorded_at": _iso(now),
        **event.detail,
        "markets": markets,
    }


def run_reactions(
    root: Path,
    calendar: EventCalendar,
    fetch: Fetch,
    now: datetime,
    limit: int = MAX_EVENTS_PER_RUN,
) -> dict[str, Any]:
    """Measure due events without a record; counts for the daily check."""
    done_ids = {r.get("event_id") for r in read_jsonl(root / REACTIONS_FILE)}
    events = due_events(root, calendar)
    due = [e for e in events if e.time + POST + BUFFER <= now]
    pending = [e for e in events if e.time + POST + BUFFER > now]
    todo = [e for e in due if e.event_id not in done_ids]
    measured: list[str] = []
    incomplete: list[str] = []
    failed: list[str] = []
    for event in todo[:limit]:
        try:
            record = measure_event(root, event, calendar, fetch, now)
        except (httpx.HTTPError, KlineError, OSError) as exc:
            failed.append(f"{event.event_id} ({type(exc).__name__}: {exc})")
            continue
        append_jsonl(root / REACTIONS_FILE, [record])
        measured.append(event.event_id)
        if any(m["status"] != "COMPLETE" for m in record["markets"].values()):
            incomplete.append(event.event_id)
    return {
        "done_total": len(done_ids) + len(measured),
        "measured": measured,
        "incomplete": incomplete,
        "failed": failed,
        "pending": len(pending),
        "deferred": max(0, len(todo) - limit),
    }


def httpx_fetch(
    client: httpx.Client,
    pause: Callable[[float], None] | None = None,
    seconds: float = 0.5,
) -> Fetch:
    """Public, keyless GETs, paced; a non-200 answer raises."""

    def fetch(url: str, params: dict[str, str | int]) -> bytes:
        if pause is not None:
            pause(seconds)
        response = client.get(
            url, params=params, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        return response.content

    return fetch
