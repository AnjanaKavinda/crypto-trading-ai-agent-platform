"""The paper record screen: its answer, and saving the owner's notes (#516).

``GET /api/research/hand-paper-record/desk``: under ``record`` the whole answer of
``GET /api/research/hand-paper-record`` (see "The older note first"); beside it a ``reason_code``, the
record's finished and open trades one by one, ``signals_not_taken`` with the reason of
each, the safety stop in USDT, and ``today``: the signals since the record's last day end
(``hand_signal_check``). ``differences`` names every trade on which the last check and
the record do not agree; the record counts.

``mark`` on a trade or signal is the owner's own note (``hand_paper_marks``), and
``marks`` the finished trades by note (``phone_messages`` and ``with_reasons``: the same
apart for signals before and after the phone messages were first switched on, and before
and after the note cards show their reasons). ``rule_sentences_on_old_years``: the fixed
sentence on each rule's old result, word for word. ``page`` on a trade or signal is what its full page
needs (``research/signal_page_fields.py``).

The older note first (``hand_paper_marks.closed``): while an open trade has no note, every
later signal in its coin has ``page`` AFTER_YOUR_NOTE, no figure in any row, also under
``record``, and no note can be saved on it; an open trade that has its note, beside one
without, has no running figure (``running_after_note_on``). Sums stay.

For the live result that the screen works out itself: ``funding_so_far_usdt`` on an open
trade once its note is saved, and ``protected_coins`` for every list
(``hand_paper_marks.protected``).

``POST /api/research/hand-paper-record/marks`` saves one note: ``signal_id``,
``seen_in_time``, ``would_take``. The server sets the time and first checks that the
trade has not ended. A second note, an unknown signal and an ended trade are refused,
and one that an older trade's note has to come before (``OLDER_NOTE_FIRST``).

The record is never changed. No order path, no size advice.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import hand_paper_record_api as own
from trading_platform_api.all_hours_desk_api import newest, read_notes
from trading_platform_api.hand_signal_check import OFF
from trading_platform_api.paper_messages import first_switch_on
from trading_platform_api.research import hand_paper_record as record
from trading_platform_api.research import hand_record_desk as desk
from trading_platform_api.research.all_hours_record import SENTENCES
from trading_platform_api.research.event_calendar import calendars_in_use

# The last additions, for one state of the files and one day covered.
_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
_HEADERS = {"Cache-Control": "no-store"}
PHONE_LIMIT_SECONDS = 2.0
RULES = ("T1", "R2", "T3")  # the record's own three
_LONGEST = 1024  # bytes of a note's request


class MarkRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    signal_id: str = Field(strict=True, min_length=1, max_length=100)
    seen_in_time: StrictBool
    would_take: StrictBool


def _additions(body: dict[str, Any]) -> dict[str, Any]:
    folder = own._root()
    if folder is None or body["computed_through"] is None:
        return desk.additions(None, None, body)
    stop = (body["stop"] or {}).get("at")
    key = (own._files_key(folder), body["computed_through"], stop)
    found = _CACHE.get(key)
    if found is None:
        frozen = record.read_freeze((folder / record.FREEZE_FILE).read_bytes())
        found = desk.additions(
            record.load_inputs(folder), frozen, body, calendars_in_use()
        )
        _CACHE.clear()
        _CACHE[key] = found
    return found


async def phone_since(state: Any) -> dict[str, Any]:
    """When the phone messages of the paper record were first switched on."""
    store = getattr(state, "dispatch_store", None)
    if store is None:
        return dict(notes.NEVER_ON)
    try:
        # The page needs no database for anything else, so it does not wait for one.
        at = await asyncio.wait_for(first_switch_on(store), PHONE_LIMIT_SECONDS)
    except Exception:  # noqa: BLE001 - said in the answer; the page is still served
        return dict(notes.NOT_KNOWN)
    if at is None:
        return dict(notes.NEVER_ON)
    return {"status": "ON_SINCE", "since": notes.iso(at)}


def desk_answer(
    now: datetime,
    checker: Any,
    off: str | None,
    phone: Mapping[str, Any] = notes.NEVER_ON,
    night: Any = None,
) -> dict[str, Any]:
    """``night``: the second check, for the hours at which ``checker`` stands still."""
    body = own.record_answer(now)
    folder = own._root()
    files_there = folder is not None and (folder / "um-futures").is_dir()
    code = desk.reason_code(body, files_there=files_there)
    problem = None
    try:
        more = _additions(body)
    except own._PROBLEMS as exc:
        more = desk.additions(None, None, body | {"computed_through": None})
        problem = own._problem(exc)
    last = None if checker is None else checker.last
    compared = last is not None and more["finished_trades"] is not None
    trades = [
        *(more["open_trades"] or []),
        *(more["finished_trades"] or {"trades": []})["trades"],
    ]
    answer = {
        "label": record.LABEL,
        "record": body,
        "reason_code": code,
        "rule_sentences_on_old_years": {rule: SENTENCES[rule] for rule in RULES},
        **more,
        "trades_problem": problem,
        "today": OFF | {"reason": off} if checker is None else checker.answer(now),
        "differences": desk.differences(last, trades, body["computed_through"])
        if compared and last is not None
        else None,
    }
    place = notes.folder()
    return notes.beside(answer, last, place, phone, now) | notes.protected(
        newest((checker, night)), read_notes(place), now
    )


def _said(status: int, code: str, detail: str, **more: Any) -> JSONResponse:
    content = {"label": record.LABEL, "code": code, "detail": detail, **more}
    return JSONResponse(content, status_code=status, headers=_HEADERS)


def _outside(request: Request) -> JSONResponse | None:
    settings = request.app.state.settings
    if settings.mode.value == "research" and (
        settings.environment.value in {"dev", "test"}
    ):
        return None
    return _said(
        403,
        "HAND_PAPER_RECORD_LOCAL_RESEARCH_REQUIRED",
        "The paper record is served in local research mode only.",
    )


async def _note(request: Request) -> MarkRequest | JSONResponse:
    """The request's note, from the app's own page only."""
    allowed = request.app.state.allowed_origin
    if allowed is None or request.headers.get("origin") != allowed:
        return _said(403, "ORIGIN_REQUIRED", "Notes are saved from the app only.")
    kind = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if kind != "application/json":
        return _said(415, "JSON_REQUIRED", "A note is sent as JSON.")
    body = bytearray()
    async for part in request.stream():
        body.extend(part)
        if len(body) > _LONGEST:
            return _said(413, "NOTE_TOO_LARGE", "The request is too large.")
    try:
        return MarkRequest.model_validate(json.loads(bytes(body)))
    except (ValidationError, ValueError):
        return _said(422, "NOTE_INVALID", "Both questions need a yes or a no.")


def _already(mark: dict[str, Any]) -> JSONResponse:
    return _said(
        409,
        "ALREADY_MARKED",
        "This signal has a note. It cannot be changed.",
        signal_id=mark["signal_id"],
        mark=notes.shown(mark),
    )


async def save_note(note: MarkRequest, checker: Any) -> JSONResponse:
    place = notes.folder()
    if checker is None or place is None or not place.is_dir():
        return _said(503, "NOTES_OFF", "Not saved. Saving notes is not set up here.")
    try:
        saved = await asyncio.to_thread(notes.read_marks, place)
        held = saved.get(note.signal_id)
        if held is not None:
            return _already(held)
        found, problem = await checker.fresh()
        if found is None:
            return _said(
                503,
                "NOT_CHECKED",
                "Not saved. It is not known now whether this trade is still open.",
                reason=problem,
            )
        refused, one = notes.find(found, note.signal_id)
        if refused is not None:
            status = 404 if refused == "UNKNOWN_SIGNAL" else 409
            return _said(status, refused, notes.REFUSED[refused])
        # ``saved`` again: a note on the older trade may have come in meanwhile.
        saved = await asyncio.to_thread(notes.read_marks, place)
        older = notes.older_first(found, note.signal_id, saved)
        if older is not None:
            code = "OLDER_NOTE_FIRST"
            return _said(409, code, notes.REFUSED[code], signal_id_to_mark=older)
        mark = notes.mark_line(
            one,
            seen_in_time=note.seen_in_time,
            would_take=note.would_take,
            marked_at=notes.iso(checker.clock()),
            candles_to=found["candles_to"],
        )
        await asyncio.to_thread(notes.save, place, mark)
    except notes.AlreadyMarked as exc:
        return _already(exc.mark)
    except notes.MarksUnreadable:
        return _said(
            503, "NOTES_UNREADABLE", "Not saved. The file with the notes is damaged."
        )
    except OSError:
        return _said(503, "NOT_SAVED", "Not saved. The note could not be written.")
    content = {
        "label": record.LABEL,
        "signal_id": note.signal_id,
        "mark": notes.shown(mark),
    }
    return JSONResponse(content, status_code=201, headers=_HEADERS)


def create_hand_paper_record_desk_router() -> APIRouter:
    router = APIRouter(prefix="/api/research", tags=["hand-paper-record"])

    @router.get("/hand-paper-record/desk")
    async def read(request: Request) -> JSONResponse:
        state = request.app.state
        outside = _outside(request)
        if outside is not None:
            return outside
        # In a thread: the other answers do not wait while the trades are worked out.
        content = await asyncio.to_thread(
            desk_answer,
            datetime.now(UTC),
            state.hand_signal_checker,
            state.hand_signal_check_disabled_reason,
            await phone_since(state),
            state.night_signal_checker,
        )
        return JSONResponse(content, headers=_HEADERS)

    @router.post("/hand-paper-record/marks")
    async def mark(request: Request) -> JSONResponse:
        outside = _outside(request)
        if outside is not None:
            return outside
        note = await _note(request)
        if isinstance(note, JSONResponse):
            return note
        return await save_note(note, request.app.state.hand_signal_checker)

    return router
