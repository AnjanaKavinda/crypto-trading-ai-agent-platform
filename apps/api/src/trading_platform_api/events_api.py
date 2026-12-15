"""Read-only economic event calendar for the desk (#516 event calendar, PR 1).

``owner-answer:event-calendar-defaults`` on #516.
``GET /api/research/events/upcoming`` serves the committed, versioned
calendar (``research/data/event-calendar-v1.jsonl``) with its sha256:

* the upcoming events from ``as_of``, with the time left to each;
* the next high-impact event (the header countdown);
* the high-impact events in the next 24 hours and in the next 60 minutes (the
  "Record my decision" warning, amber and red; never blocking).

``at`` (an ISO time with a UTC offset) moves ``as_of`` to a past or future
moment. The desk derives a decision's event context from the decision's
recorded time this way, so the C-107 record does not change.

Fails closed: a calendar that does not validate is 503, and a moment outside
the calendar's coverage is 422 ``EVENT_CALENDAR_NOT_COVERED`` instead of an
empty list. News — not evidence: nothing here is a signal, rule or order.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from trading_platform_api.research import event_calendar
from trading_platform_api.research.event_calendar import (
    TIME_BASIS_LABELS,
    CalendarEvent,
    EventCalendar,
    EventCalendarError,
)
from trading_platform_api.strategy_api import StrategySignalApiError

LABEL = "RESEARCH — News, not evidence"
DEFAULT_LIMIT = 20
MAX_LIMIT = 200
WARNING_WINDOW = timedelta(hours=24)
URGENT_WINDOW = timedelta(minutes=60)
_AUTHORITY = {
    "qualification_authorized": False,
    "approval_authorized": False,
    "execution_authorized": False,
}


def error(status: int, code: str, detail: str) -> StrategySignalApiError:
    return StrategySignalApiError(
        status=status, code=code, title="Event calendar unavailable", detail=detail
    )


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _event(event: CalendarEvent, as_of: datetime) -> dict[str, Any]:
    return {
        "id": event.id,
        "name": event.name,
        "type": event.type,
        "impact": event.impact,
        "scheduled_utc": _iso(event.scheduled_utc),
        "scheduled_local": event.scheduled_local,
        "time_zone": event.time_zone,
        "time_basis": event.time_basis,
        "time_basis_label": TIME_BASIS_LABELS[event.time_basis],
        "reference_period": event.reference_period,
        "source_url": event.source_url,
        "seconds_to_event": int((event.scheduled_utc - as_of).total_seconds()),
    }


def upcoming_view(
    calendar: EventCalendar, as_of: datetime, limit: int, reference: str
) -> dict[str, Any]:
    if not calendar.covers(as_of):
        raise error(
            422,
            "EVENT_CALENDAR_NOT_COVERED",
            f"{_iso(as_of)} is outside the calendar's coverage "
            f"({_iso(calendar.coverage_start)} to {_iso(calendar.coverage_end)}); "
            "events there are unknown, not absent.",
        )
    upcoming = calendar.upcoming(as_of)
    high = [e for e in upcoming if e.impact == "high"]
    within_24h = calendar.high_impact_within(as_of, WARNING_WINDOW)
    within_60m = calendar.high_impact_within(as_of, URGENT_WINDOW)
    warning = "RED" if within_60m else "AMBER" if within_24h else "NONE"
    return {
        "label": LABEL,
        "as_of": _iso(as_of),
        "as_of_reference": reference,
        "calendar": {
            "version": calendar.version,
            "file": f"research/data/{event_calendar.CALENDAR_PATH.name}",
            "sha256": calendar.sha256,
            "coverage_start": _iso(calendar.coverage_start),
            "coverage_end": _iso(calendar.coverage_end),
            "retrieved_at": calendar.retrieved_at,
            "notes": calendar.notes,
            "events_total": len(calendar.events),
        },
        "next_high_impact": _event(high[0], as_of) if high else None,
        "decision_warning": {
            "level": warning,
            "blocking": False,
            "within_24h": [_event(e, as_of) for e in within_24h],
            "within_60m": [_event(e, as_of) for e in within_60m],
            # A window that runs past coverage cannot say "no event" there.
            "window_beyond_coverage": as_of + WARNING_WINDOW > calendar.coverage_end,
        },
        "events": [_event(e, as_of) for e in upcoming[:limit]],
        "events_beyond_coverage_unknown": True,
        "authority": _AUTHORITY,
    }


def _parse_at(value: str) -> datetime:
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise error(
            422, "EVENT_AT_INVALID", "at must be an ISO time, e.g. 2027-01-13T12:00:00Z"
        ) from exc
    if moment.tzinfo is None:
        raise error(422, "EVENT_AT_INVALID", "at needs a UTC offset (Z or +00:00).")
    return moment.astimezone(UTC)


def create_events_router() -> APIRouter:
    router = APIRouter(prefix="/api/research/events", tags=["events"])

    @router.get("/upcoming")
    async def upcoming(
        request: Request,
        at: str | None = Query(default=None, max_length=40),
        limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    ) -> JSONResponse:
        _local_only(request)
        as_of = _parse_at(at) if at is not None else datetime.now(UTC)
        try:
            calendar = event_calendar.load_calendar()
        except (OSError, EventCalendarError) as exc:
            raise error(
                503,
                "EVENT_CALENDAR_INVALID",
                f"The committed event calendar failed validation; nothing is served ({exc}).",
            ) from exc
        content = upcoming_view(
            calendar, as_of, limit, "at" if at is not None else "now"
        )
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    return router


def _local_only(request: Request) -> None:
    settings = request.app.state.settings
    if settings.mode.value != "research" or settings.environment.value not in {
        "dev",
        "test",
    }:
        raise error(
            403,
            "EVENTS_LOCAL_RESEARCH_REQUIRED",
            "The event calendar is served in local research mode only.",
        )
