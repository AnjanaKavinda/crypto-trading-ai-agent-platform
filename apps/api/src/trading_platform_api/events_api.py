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

``GET /api/research/events/announcements`` (PR 2) serves recent Binance
announcements from the undocumented binance.com list, labelled best-effort and
tagged with the owner's markets (``research/announcements.py``). It is read
live, cached in memory for a few minutes, and always answers 200: a failure is
``status: UNAVAILABLE`` with the reason, so it never blocks anything else.
``TRADING_PLATFORM_ANNOUNCEMENTS=disabled`` turns the outbound read off.

``GET /api/research/events/fear-greed`` serves today's Crypto Fear & Greed
Index value and label (alternative.me, keyless; ``owner-answer:fear-greed``),
read live and cached like the announcements. It always answers 200:
``AVAILABLE`` with today's value, or ``STALE`` / ``UNAVAILABLE`` with the
reason and no value. Information only, not a signal. ``own_record`` gives the
length of the daily record the API keeps for the study (``fear_greed_record``).
``recent`` lists the vendor's last 7 daily values from the same request, marked
"vendor history — display only": the record and the study never use it.
``TRADING_PLATFORM_FEAR_GREED=disabled`` turns the outbound read off.

``GET /api/research/events/reactions`` (PR 3) summarises the forward
event-reaction log the daily check writes under ``<research root>/events``
(``research/event_reactions.py``): per event type and market, n, the average
+1h range, the median of the per-event baselines and "too few to conclude
(need N)" below the owner's minimums. Averages always come with n; there is no
verdict. Read-only; a log line that does not validate fails closed (422).
"""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from trading_platform_api import fear_greed_record
from trading_platform_api.futures_api import ROOT_ENV
from trading_platform_api.research import (
    announcements,
    event_calendar,
    event_reactions,
    fear_greed_today,
)
from trading_platform_api.research.announcements import (
    Announcement,
    AnnouncementsUnavailable,
)
from trading_platform_api.research.event_calendar import (
    TIME_BASIS_LABELS,
    CalendarEvent,
    EventCalendar,
    EventCalendarError,
)
from trading_platform_api.research.fear_greed_today import (
    FearGreedUnavailable,
    Reading,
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


ANNOUNCEMENTS_ENV = "TRADING_PLATFORM_ANNOUNCEMENTS"
ANNOUNCEMENTS_TTL_SECONDS = 600.0
ANNOUNCEMENTS_FAILURE_TTL_SECONDS = 120.0
DEFAULT_ANNOUNCEMENTS = 50
# (expires at, monotonic clock) -> the last read: items or the failure.
_ANNOUNCEMENTS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

FEAR_GREED_ENV = "TRADING_PLATFORM_FEAR_GREED"
FEAR_GREED_TTL_SECONDS = 600.0
FEAR_GREED_FAILURE_TTL_SECONDS = 120.0
FEAR_GREED_LABEL = "Information only — not a signal; no proven edge"
FEAR_GREED_RECENT_DAYS = 7
FEAR_GREED_RECENT_LABEL = "vendor history — display only"
# (expires, fetched_at, readings newest first, or the reason and detail)
_FEAR_GREED_CACHE: dict[str, tuple[float, str, list[Reading] | tuple[str, str]]] = {}


EVENTS_FOLDER = "events"
# owner-answer:event-calendar-defaults (b): minimum n before any summary is
# more than "too few to conclude".
REACTION_MINIMUMS = {
    "cpi": 12,
    "nfp": 12,
    "ppi": 12,
    "fomc_decision": 8,
    "fomc_press": 8,
    **{f"binance_{category}": 12 for category in announcements.CATALOGS.values()},
}
REACTION_WINDOW = "+1h"
DEFAULT_REACTION_EVENTS = 20


def announcement_client() -> httpx.AsyncClient:
    """Plain client: no auth, no cookies kept between reads, no redirects."""
    return httpx.AsyncClient(
        timeout=announcements.TIMEOUT_SECONDS, follow_redirects=False
    )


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


def _announcement(item: Announcement) -> dict[str, Any]:
    return {
        "id": item.code,
        "title": item.title,
        "published_utc": _iso(item.published),
        "category": item.category,
        "catalog_id": item.catalog_id,
        "catalog_name": item.catalog_name,
        "link": announcements.ARTICLE_URL.format(code=item.code),
        "affects": list(item.affects),
        "tag": item.tag,
        "tag_label": (
            ", ".join(item.affects) if item.affects else announcements.NONE_OF_YOURS
        ),
    }


def _announcements_base() -> dict[str, Any]:
    return {
        "label": LABEL,
        "best_effort": True,
        "source": {
            "name": announcements.SOURCE_LABEL,
            "endpoint": announcements.BASE_URL + announcements.LIST_PATH,
            "catalogs": {
                str(key): value for key, value in announcements.CATALOGS.items()
            },
            "documented": False,
            "keyless": True,
        },
        "tag_rule_version": announcements.TAG_RULE_VERSION,
        "markets": list(announcements.MARKETS),
        "authority": _AUTHORITY,
    }


def _unavailable(reason: str, detail: str) -> dict[str, Any]:
    return {
        "status": "UNAVAILABLE",
        "reason": reason,
        "detail": f"Announcements unavailable — {detail}",
        "items": [],
    }


async def read_announcements() -> dict[str, Any]:
    """The last read, or a new one when the cached one has expired."""
    now = time.monotonic()
    cached = _ANNOUNCEMENTS_CACHE.get("latest")
    if cached is not None and cached[0] > now:
        return cached[1]
    fetched_at = _iso(datetime.now(UTC))
    try:
        async with announcement_client() as client:
            items = await announcements.fetch_announcements(client)
    except AnnouncementsUnavailable as exc:
        result = {**_unavailable(exc.reason, exc.detail), "fetched_at": fetched_at}
        ttl = ANNOUNCEMENTS_FAILURE_TTL_SECONDS
    else:
        result = {
            "status": "AVAILABLE",
            "reason": None,
            "detail": None,
            "items": [_announcement(item) for item in items],
            "fetched_at": fetched_at,
        }
        ttl = ANNOUNCEMENTS_TTL_SECONDS
    _ANNOUNCEMENTS_CACHE["latest"] = (now + ttl, result)
    return result


def fear_greed_client() -> httpx.AsyncClient:
    """Plain client: no auth, no cookies kept between reads, no redirects."""
    return httpx.AsyncClient(
        timeout=fear_greed_today.TIMEOUT_SECONDS, follow_redirects=False
    )


async def _fear_greed_read() -> tuple[str, list[Reading] | tuple[str, str]]:
    """The last read, or a new one when the cached one has expired."""
    now = time.monotonic()
    cached = _FEAR_GREED_CACHE.get("latest")
    if cached is not None and cached[0] > now:
        return cached[1], cached[2]
    moment = datetime.now(UTC)
    found: list[Reading] | tuple[str, str]
    try:
        async with fear_greed_client() as client:
            found = await fear_greed_today.fetch_readings(
                client, moment, FEAR_GREED_RECENT_DAYS
            )
        ttl = FEAR_GREED_TTL_SECONDS
    except FearGreedUnavailable as exc:
        found = (exc.reason, exc.detail)
        ttl = FEAR_GREED_FAILURE_TTL_SECONDS
    _FEAR_GREED_CACHE["latest"] = (now + ttl, _iso(moment), found)
    return _iso(moment), found


def _reading(reading: Reading) -> dict[str, Any]:
    return {
        "value": reading.value,
        "label": reading.label,
        "day": reading.day.isoformat(),
        "stamped_at": _iso(reading.stamped_at),
    }


def fear_greed_view(
    fetched_at: str | None, found: list[Reading] | tuple[str, str], now: datetime
) -> dict[str, Any]:
    """Today's value, or no value and the reason (stale, failed or disabled)."""
    base = {
        "label": FEAR_GREED_LABEL,
        "source": {
            "name": fear_greed_today.SOURCE_LABEL,
            "endpoint": fear_greed_today.BASE_URL + fear_greed_today.PATH,
            "keyless": True,
        },
        "stale_after_hours": int(fear_greed_today.STALE_AFTER.total_seconds() // 3600),
        "fetched_at": fetched_at,
        "as_of": _iso(now),
        "authority": _AUTHORITY,
    }
    recent: dict[str, Any] = {"label": FEAR_GREED_RECENT_LABEL, "items": []}
    empty = {"today": None, "previous": None, "recent": recent}
    if isinstance(found, tuple):
        reason, detail = found
        return {
            **base,
            **empty,
            "status": "UNAVAILABLE",
            "reason": reason,
            "detail": f"Fear & Greed unavailable — {detail}",
        }
    latest = found[0]
    stale = fear_greed_today.stale_reason(latest, now)
    if stale is not None:
        return {
            **base,
            **empty,
            "status": "STALE",
            "reason": "FEAR_GREED_STALE",
            "detail": f"Fear & Greed not shown — {stale}",
        }
    return {
        **base,
        "status": "AVAILABLE",
        "reason": None,
        "detail": None,
        "today": _reading(latest),
        "previous": _reading(found[1]) if len(found) > 1 else None,
        "recent": {
            **recent,
            "items": [_reading(r) for r in found[:FEAR_GREED_RECENT_DAYS]],
        },
    }


def _reaction_error(detail: str) -> StrategySignalApiError:
    return StrategySignalApiError(
        status=422,
        code="EVENT_REACTIONS_INVALID",
        title="Event reactions unavailable",
        detail=f"The event-reaction log failed validation; nothing is served ({detail}).",
    )


def _number(value: Any, where: str) -> Decimal:
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise _reaction_error(f"{where}: not a number") from exc
    if not number.is_finite():
        raise _reaction_error(f"{where}: not a number")
    return number


def reactions_view(
    records: list[dict[str, Any]],
    last_run: dict[str, Any] | None,
    limit: int,
    event_type: str | None,
) -> dict[str, Any]:
    groups: dict[tuple[str, str], dict[str, list[Decimal]]] = {}
    for record in records:
        if record.get("record_version") != event_reactions.RECORD_VERSION:
            raise _reaction_error("unknown record_version")
        kind, event_id, markets = (
            record.get("event_type"),
            record.get("event_id"),
            record.get("markets"),
        )
        if not isinstance(kind, str) or not isinstance(event_id, str):
            raise _reaction_error("a record without event_type or event_id")
        if not isinstance(markets, dict):
            raise _reaction_error(f"{event_id}: no markets")
        for market, data in markets.items():
            if market not in announcements.MARKETS or not isinstance(data, dict):
                raise _reaction_error(f"{event_id}: unknown market {market!r}")
            window = (data.get("windows") or {}).get(REACTION_WINDOW) or {}
            if window.get("status") != "COMPLETE":
                continue
            group = groups.setdefault((kind, market), {"ranges": [], "baselines": []})
            group["ranges"].append(_number(window.get("range"), f"{event_id} {market}"))
            baseline = data.get("baseline") or {}
            if baseline.get("status") == "AVAILABLE":
                group["baselines"].append(
                    _number(baseline.get("median_1h_range"), f"{event_id} {market}")
                )
    summary = []
    for (kind, market), group in sorted(groups.items()):
        n = len(group["ranges"])
        minimum = REACTION_MINIMUMS.get(kind)
        enough = minimum is not None and n >= minimum
        summary.append(
            {
                "event_type": kind,
                "market": market,
                "window": REACTION_WINDOW,
                "n": n,
                "minimum": minimum,
                "average_1h_range": event_reactions.decimal_text(
                    sum(group["ranges"], Decimal(0)) / n
                ),
                "baseline_median": None
                if not group["baselines"]
                else event_reactions.decimal_text(
                    event_reactions.median(group["baselines"])
                ),
                "baseline_n": len(group["baselines"]),
                "status": f"descriptive, n = {n} (minimum {minimum})"
                if enough
                else f"too few to conclude (need {minimum})",
            }
        )
    chosen = [r for r in records if event_type is None or r["event_type"] == event_type]
    if event_type is not None:
        summary = [g for g in summary if g["event_type"] == event_type]
    recent = sorted(chosen, key=lambda r: str(r.get("event_time_utc")), reverse=True)
    return {
        "label": LABEL,
        "descriptive_only": True,
        "note": "Averages are shown with n only; no verdict, no trading rule, "
        "nothing feeds the signal engine.",
        "time_note": event_reactions.TIME_NOTE,
        "windows": ["-60m"] + [name for name, _ in event_reactions.WINDOWS],
        "minimums": REACTION_MINIMUMS,
        "records_total": len(records),
        "status": "RECORDED" if records else "NO_RECORDS_YET",
        "last_announcement_run": last_run,
        "summary": summary,
        "events": recent[:limit],
        "authority": _AUTHORITY,
    }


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

    @router.get("/announcements")
    async def announcements_view(
        request: Request,
        limit: int = Query(default=DEFAULT_ANNOUNCEMENTS, ge=1, le=MAX_LIMIT),
    ) -> JSONResponse:
        _local_only(request)
        base = _announcements_base()
        if os.environ.get(ANNOUNCEMENTS_ENV, "enabled").strip().lower() == "disabled":
            content = {
                **base,
                **_unavailable(
                    "ANNOUNCEMENTS_DISABLED",
                    f"{ANNOUNCEMENTS_ENV} is disabled; nothing was read.",
                ),
                "fetched_at": None,
            }
        else:
            result = await read_announcements()
            content = {**base, **result, "items": result["items"][:limit]}
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    @router.get("/fear-greed")
    async def fear_greed(request: Request) -> JSONResponse:
        _local_only(request)
        if os.environ.get(FEAR_GREED_ENV, "enabled").strip().lower() == "disabled":
            found: list[Reading] | tuple[str, str] = (
                "FEAR_GREED_DISABLED",
                f"{FEAR_GREED_ENV} is disabled; nothing was read.",
            )
            content = fear_greed_view(None, found, datetime.now(UTC))
        else:
            fetched_at, found = await _fear_greed_read()
            content = fear_greed_view(fetched_at, found, datetime.now(UTC))
        content["own_record"] = fear_greed_record.summary(
            fear_greed_record.folder(),
            getattr(request.app.state, "fear_greed_record_disabled_reason", None),
        )
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    @router.get("/reactions")
    async def reactions(
        request: Request,
        limit: int = Query(default=DEFAULT_REACTION_EVENTS, ge=0, le=MAX_LIMIT),
        event_type: str | None = Query(default=None, max_length=40),
    ) -> JSONResponse:
        _local_only(request)
        raw_root = os.environ.get(ROOT_ENV)
        if not raw_root:
            raise StrategySignalApiError(
                status=503,
                code="EVENT_REACTIONS_NOT_CONFIGURED",
                title="Event reactions unavailable",
                detail=f"Set {ROOT_ENV} to the research data folder.",
            )
        folder = Path(raw_root) / EVENTS_FOLDER
        try:
            records = event_reactions.read_jsonl(
                folder / event_reactions.REACTIONS_FILE
            )
            runs = event_reactions.read_jsonl(
                folder / event_reactions.ANNOUNCEMENT_RUNS_FILE
            )
        except (OSError, ValueError) as exc:
            raise _reaction_error(str(exc)) from exc
        content = reactions_view(records, runs[-1] if runs else None, limit, event_type)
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
