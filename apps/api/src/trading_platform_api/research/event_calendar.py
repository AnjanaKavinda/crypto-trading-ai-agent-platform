"""Versioned economic event calendar (#516, ``owner-answer:event-calendar-defaults``).

``research/data/event-calendar-v1.jsonl`` holds one header line and then one
event per line, committed and changed only by PR:

* BLS releases (CPI, Employment Situation/NFP, PPI) at the times on the BLS
  release schedule pages (08:30 ET), ``time_basis: official_schedule``;
* FOMC policy decisions (14:00 ET) and press conferences (14:30 ET) on the
  second day of each meeting on the Federal Reserve's calendar. The Fed
  publishes dates only, so these times are ``time_basis: fed_practice``
  ("Fed practice, not official schedule").

Every event carries its UTC time explicitly (``scheduled_utc``), so US
daylight-saving changes live in the data, not in code. The loader only checks
that ``scheduled_utc`` equals ``scheduled_local`` in US Eastern time; it never
derives a time. Events are never deleted: a moved or cancelled event keeps its
line with ``status: cancelled`` (and ``superseded_by`` when it moved), so a
decision's event context can be derived later from its recorded time and the
calendar version (no change to the C-107 record).

Any file that does not validate fails closed (``EventCalendarError``).
Descriptive context only ("News — not evidence"): no rule, signal or order
uses it.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

CALENDAR_PATH = Path(__file__).with_name("data") / "event-calendar-v1.jsonl"
CALENDAR_VERSION = "event-calendar-v1"
# Every calendar that was ever in use, oldest first, with the UTC day it counts from.
# A look back at a past moment uses the one that counted then, so a new file never
# changes what an old signal showed. A new file: keep the old one beside it under a
# name with its day, point its line here to it, and add the new file with a day on
# which the program will already run with it.
IN_USE: tuple[tuple[str, Path], ...] = (("2026-12-16", CALENDAR_PATH),)

EVENT_TYPES = frozenset({"cpi", "nfp", "ppi", "fomc_decision", "fomc_press"})
IMPACTS = frozenset({"high", "medium"})
STATUSES = frozenset({"scheduled", "cancelled"})
TIME_BASIS_LABELS = {
    "official_schedule": "Official schedule",
    "fed_practice": "Fed practice, not official schedule",
}
SOURCES_BY_TYPE = {
    "cpi": "https://www.bls.gov/",
    "nfp": "https://www.bls.gov/",
    "ppi": "https://www.bls.gov/",
    "fomc_decision": "https://www.federalreserve.gov/",
    "fomc_press": "https://www.federalreserve.gov/",
}
BASIS_BY_TYPE = {
    "cpi": "official_schedule",
    "nfp": "official_schedule",
    "ppi": "official_schedule",
    "fomc_decision": "fed_practice",
    "fomc_press": "fed_practice",
}
EVENT_FIELDS = frozenset(
    {
        "id",
        "name",
        "type",
        "impact",
        "scheduled_utc",
        "scheduled_local",
        "time_zone",
        "time_basis",
        "source_url",
        "status",
        "reference_period",
        "superseded_by",
    }
)
REQUIRED_EVENT_FIELDS = EVENT_FIELDS - {"reference_period", "superseded_by"}
HEADER_FIELDS = frozenset(
    {
        "record",
        "calendar_version",
        "coverage_start",
        "coverage_end",
        "retrieved_at",
        "owner_answer",
        "notes",
    }
)
_ID = re.compile(r"^[a-z][a-z0-9-]{2,63}$")
_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_LOCAL = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
_PERIOD = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class EventCalendarError(ValueError):
    """The calendar file does not validate; nothing is served from it."""


@dataclass(frozen=True)
class CalendarEvent:
    id: str
    name: str
    type: str
    impact: str
    scheduled_utc: datetime
    scheduled_local: str
    time_zone: str
    time_basis: str
    source_url: str
    status: str
    reference_period: str | None
    superseded_by: str | None

    @property
    def active(self) -> bool:
        return self.status == "scheduled"


@dataclass(frozen=True)
class EventCalendar:
    version: str
    sha256: str
    coverage_start: datetime
    coverage_end: datetime  # exclusive
    retrieved_at: str
    notes: str
    events: tuple[CalendarEvent, ...]

    def covers(self, moment: datetime) -> bool:
        return self.coverage_start <= moment < self.coverage_end

    def upcoming(self, moment: datetime) -> list[CalendarEvent]:
        """Active events at or after ``moment``, in time order."""
        return [e for e in self.events if e.active and e.scheduled_utc >= moment]

    def high_impact_within(
        self, moment: datetime, window: timedelta
    ) -> list[CalendarEvent]:
        """Active high-impact events in ``[moment, moment + window)``."""
        end = moment + window
        return [
            e
            for e in self.events
            if e.active and e.impact == "high" and moment <= e.scheduled_utc < end
        ]


def _parse_utc(value: Any, where: str) -> datetime:
    if not isinstance(value, str) or not _UTC.match(value):
        raise EventCalendarError(f"{where}: need a UTC time like 2027-01-13T13:30:00Z")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))


def us_eastern_offset(local: datetime) -> timedelta:
    """UTC offset of a US Eastern wall-clock time (current US rule, 2007+).

    Used only to check that a line's explicit UTC time matches its local
    time; the UTC time itself always comes from the data.
    """
    start = datetime.combine(_nth_sunday(local.year, 3, 2), datetime.min.time())
    end = datetime.combine(_nth_sunday(local.year, 11, 1), datetime.min.time())
    in_dst = start + timedelta(hours=2) <= local < end + timedelta(hours=2)
    return timedelta(hours=-4 if in_dst else -5)


def _event(raw: Any, line: int) -> CalendarEvent:
    where = f"event-calendar line {line}"
    if not isinstance(raw, dict):
        raise EventCalendarError(f"{where}: not a JSON object")
    keys = set(raw)
    if missing := REQUIRED_EVENT_FIELDS - keys:
        raise EventCalendarError(f"{where}: missing {sorted(missing)}")
    if extra := keys - EVENT_FIELDS:
        raise EventCalendarError(f"{where}: unknown fields {sorted(extra)}")
    event_id = raw["id"]
    if not isinstance(event_id, str) or not _ID.match(event_id):
        raise EventCalendarError(f"{where}: bad id {event_id!r}")
    where = f"{where} ({event_id})"
    kind = raw["type"]
    if kind not in EVENT_TYPES:
        raise EventCalendarError(f"{where}: unknown type {kind!r}")
    if raw["impact"] not in IMPACTS:
        raise EventCalendarError(f"{where}: unknown impact {raw['impact']!r}")
    if raw["status"] not in STATUSES:
        raise EventCalendarError(f"{where}: unknown status {raw['status']!r}")
    if raw["time_basis"] != BASIS_BY_TYPE[kind]:
        raise EventCalendarError(
            f"{where}: {kind} needs time_basis {BASIS_BY_TYPE[kind]}"
        )
    if raw["time_zone"] != "America/New_York":
        raise EventCalendarError(f"{where}: time_zone must be America/New_York")
    name = raw["name"]
    if not isinstance(name, str) or not name.strip():
        raise EventCalendarError(f"{where}: empty name")
    source = raw["source_url"]
    if not isinstance(source, str) or not source.startswith(SOURCES_BY_TYPE[kind]):
        raise EventCalendarError(
            f"{where}: source_url must be on {SOURCES_BY_TYPE[kind]}"
        )
    scheduled = _parse_utc(raw["scheduled_utc"], where)
    local = raw["scheduled_local"]
    if not isinstance(local, str) or not _LOCAL.match(local):
        raise EventCalendarError(f"{where}: scheduled_local like 2027-01-13T08:30")
    wall = datetime.strptime(local, "%Y-%m-%dT%H:%M")
    if wall - us_eastern_offset(wall) != scheduled.replace(tzinfo=None):
        raise EventCalendarError(
            f"{where}: scheduled_utc {raw['scheduled_utc']} is not {local} US Eastern"
        )
    period = raw.get("reference_period")
    if period is not None and (
        not isinstance(period, str) or not _PERIOD.match(period)
    ):
        raise EventCalendarError(f"{where}: reference_period like 2026-12")
    superseded = raw.get("superseded_by")
    if superseded is not None:
        if raw["status"] != "cancelled" or not isinstance(superseded, str):
            raise EventCalendarError(
                f"{where}: superseded_by is only for a cancelled event"
            )
    return CalendarEvent(
        id=event_id,
        name=name,
        type=kind,
        impact=raw["impact"],
        scheduled_utc=scheduled,
        scheduled_local=local,
        time_zone=raw["time_zone"],
        time_basis=raw["time_basis"],
        source_url=source,
        status=raw["status"],
        reference_period=period,
        superseded_by=superseded,
    )


def parse_calendar(content: bytes) -> EventCalendar:
    """Validate a whole calendar file; any problem refuses all of it."""
    try:
        lines = content.decode("utf-8").splitlines()
        records = [json.loads(text) for text in lines if text.strip()]
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EventCalendarError(f"event-calendar: not JSON lines ({exc})") from exc
    if not records or not isinstance(records[0], dict):
        raise EventCalendarError("event-calendar: empty file")
    header = records[0]
    if header.get("record") != "header" or set(header) != HEADER_FIELDS:
        raise EventCalendarError(
            f"event-calendar: first line must be the header with {sorted(HEADER_FIELDS)}"
        )
    if header["calendar_version"] != CALENDAR_VERSION:
        raise EventCalendarError(
            f"event-calendar: version {header['calendar_version']!r} is not "
            f"{CALENDAR_VERSION}"
        )
    start = _parse_utc(header["coverage_start"], "event-calendar header")
    end = _parse_utc(header["coverage_end"], "event-calendar header")
    if end <= start:
        raise EventCalendarError(
            "event-calendar: coverage_end must follow coverage_start"
        )
    events = tuple(_event(raw, n) for n, raw in enumerate(records[1:], start=2))
    ids = [e.id for e in events]
    if len(set(ids)) != len(ids):
        raise EventCalendarError("event-calendar: duplicate event id")
    order = [(e.scheduled_utc, e.id) for e in events]
    if order != sorted(order):
        raise EventCalendarError("event-calendar: events must be in time order")
    known = set(ids)
    for event in events:
        if not start <= event.scheduled_utc < end:
            raise EventCalendarError(f"event-calendar: {event.id} is outside coverage")
        if event.superseded_by is not None and event.superseded_by not in known:
            raise EventCalendarError(
                f"event-calendar: {event.id} is superseded by an unknown id"
            )
    return EventCalendar(
        version=header["calendar_version"],
        sha256=hashlib.sha256(content).hexdigest(),
        coverage_start=start,
        coverage_end=end,
        retrieved_at=str(header["retrieved_at"]),
        notes=str(header["notes"]),
        events=events,
    )


def load_calendar(path: Path = CALENDAR_PATH) -> EventCalendar:
    return parse_calendar(path.read_bytes())


Calendars = tuple[tuple[datetime, EventCalendar], ...]


def calendars_in_use() -> Calendars:
    """``IN_USE``, read. Empty if one of them cannot be read: then a look back says "not
    known", and never takes another file's answer."""
    try:
        return tuple(
            (datetime.fromisoformat(day).replace(tzinfo=UTC), load_calendar(path))
            for day, path in IN_USE
        )
    except (OSError, EventCalendarError):
        return ()


def calendar_at(calendars: Calendars, moment: datetime) -> EventCalendar | None:
    """The calendar that counted at ``moment``. None: there was none yet."""
    return next((one for since, one in reversed(calendars) if since <= moment), None)


def calendar_or_none() -> EventCalendar | None:
    """For a view that says "not known" when the calendar cannot be read."""
    try:
        return load_calendar()
    except (OSError, EventCalendarError):
        return None
