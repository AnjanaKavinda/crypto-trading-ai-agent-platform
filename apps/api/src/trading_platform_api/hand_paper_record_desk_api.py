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
and after the note cards show their reasons; ``by_channel``: from the page and from the
phone, by the time of the decision). ``rule_sentences_on_old_years``: the fixed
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
from copy import copy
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


def before_notes(now: datetime, checker: Any, off: str | None) -> dict[str, Any]:
    """The desk's answer before the owner's notes are laid beside it. Never served."""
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
    return {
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


def desk_answer(
    now: datetime,
    checker: Any,
    off: str | None,
    phone: Mapping[str, Any] = notes.NEVER_ON,
    night: Any = None,
) -> dict[str, Any]:
    """``night``: the second check, for the hours at which ``checker`` stands still."""
    # As they stand now: a check that ends while this is worked out is for the next one.
    checker, night = copy(checker), copy(night)
    last = None if checker is None else checker.last
    answer = before_notes(now, checker, off)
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


async def save_note(note: MarkRequest, checker: Any) -> JSONResponse:
    done = await notes.decide(
        note.signal_id, note.seen_in_time, note.would_take, checker
    )
    if done.saved:
        content = {
            "label": record.LABEL,
            "signal_id": note.signal_id,
            "mark": notes.shown(done.mark),
        }
        return JSONResponse(content, status_code=done.status, headers=_HEADERS)
    more: dict[str, Any] = {}
    if done.mark is not None:
        more = {"signal_id": done.mark["signal_id"], "mark": notes.shown(done.mark)}
    if done.code == "NOT_CHECKED":
        more["reason"] = done.reason
    if done.older is not None:
        more["signal_id_to_mark"] = done.older
    return _said(done.status, done.code, done.detail, **more)


def create_hand_paper_record_desk_router() -> APIRouter:
    router = APIRouter(prefix="/api/research", tags=["hand-paper-record"])

    @router.get("/hand-paper-record/desk")
    async def read(request: Request) -> JSONResponse:
        state = request.app.state
        outside = _outside(request)
        if outside is not None:
            return outside
        now = datetime.now(UTC)
        # In a thread: the other answers do not wait while the trades are worked out.
        content = await asyncio.to_thread(
            desk_answer,
            now,
            state.hand_signal_checker,
            state.hand_signal_check_disabled_reason,
            await phone_since(state),
            state.night_signal_checker,
        )
        # Beside the protected coins: the screen follows the newest of two answers.
        content["answered_at"] = notes.iso(now)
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
