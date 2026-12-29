"""Read-only answer for the paper record screen (#516).

``GET /api/research/hand-paper-record/desk``: under ``record`` the whole answer of
``GET /api/research/hand-paper-record``, unchanged; beside it a ``reason_code``, the
record's finished and open trades one by one, the safety stop in USDT, and ``today``: the
signals since the record's last day end (``hand_signal_check``). ``differences`` names
every trade on which the last check and the record do not agree; the record counts.

Nothing is fetched, written or decided here. No order path, no size advice.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from trading_platform_api import hand_paper_record_api as own
from trading_platform_api.hand_signal_check import OFF
from trading_platform_api.research import hand_paper_record as record
from trading_platform_api.research import hand_record_desk as desk

# The last additions, for one state of the files and one day covered.
_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}


def _additions(body: dict[str, Any]) -> dict[str, Any]:
    folder = own._root()
    if folder is None or body["computed_through"] is None:
        return desk.additions(None, None, body)
    stop = (body["stop"] or {}).get("at")
    key = (own._files_key(folder), body["computed_through"], stop)
    found = _CACHE.get(key)
    if found is None:
        frozen = record.read_freeze((folder / record.FREEZE_FILE).read_bytes())
        found = desk.additions(record.load_inputs(folder), frozen, body)
        _CACHE.clear()
        _CACHE[key] = found
    return found


def desk_answer(now: datetime, checker: Any, off: str | None) -> dict[str, Any]:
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
        **more,
        "trades_problem": problem,
        "today": OFF | {"reason": off} if checker is None else checker.answer(now),
        "differences": desk.differences(last, trades, body["computed_through"])
        if compared and last is not None
        else None,
    }


def create_hand_paper_record_desk_router() -> APIRouter:
    router = APIRouter(prefix="/api/research", tags=["hand-paper-record"])

    @router.get("/hand-paper-record/desk")
    async def read(request: Request) -> JSONResponse:
        state = request.app.state
        headers = {"Cache-Control": "no-store"}
        if state.settings.mode.value != "research" or (
            state.settings.environment.value not in {"dev", "test"}
        ):
            return JSONResponse(
                {
                    "label": record.LABEL,
                    "code": "HAND_PAPER_RECORD_LOCAL_RESEARCH_REQUIRED",
                    "detail": "The paper record is served in local research mode only.",
                },
                status_code=403,
                headers=headers,
            )
        # In a thread: the other answers do not wait while the trades are worked out.
        content = await asyncio.to_thread(
            desk_answer,
            datetime.now(UTC),
            state.hand_signal_checker,
            state.hand_signal_check_disabled_reason,
        )
        return JSONResponse(content, headers=headers)

    return router
