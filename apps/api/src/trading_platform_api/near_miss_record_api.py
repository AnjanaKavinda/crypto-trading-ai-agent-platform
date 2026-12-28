"""Read-only ``near-miss-paper-record-v1`` answer for the app (#516).

``GET /api/research/near-miss-paper-record`` computes the record from the files under
``<root>/near-miss-paper-record/`` (``<root>`` is ``TRADING_PLATFORM_FUTURES_RESEARCH_ROOT``,
``./research-data`` in the Docker stack): ``freeze.json`` (written once by
``near-miss-freeze``), ``um-futures/`` (the seven design coins' 15m and 1h klines and
funding, stored by the daily check) and ``runs.jsonl``. Every file is re-validated on
read. Missing or unreadable inputs give the status ``DATA_MISSING`` (or ``NOT_FROZEN``);
nothing is fetched, repaired or written here.

Every answer, an error too, carries "Near miss — followed on paper, nothing passed". No
order path, no keys, no account data, no verdict.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from trading_platform_api.research import near_miss_record as record
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.read_only_report import ReadOnlyError
from trading_platform_api.research.report import StudyError

# Answers keyed by the input files (path, size, mtime) and the day.
_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
_PROBLEMS = (
    OSError,
    ValueError,
    KeyError,
    IndexError,
    TypeError,
    ArithmeticError,
    CandleDataError,
    StudyError,
    ReadOnlyError,
)


def _root() -> Path | None:
    from trading_platform_api.futures_api import ROOT_ENV

    raw = os.environ.get(ROOT_ENV)
    return None if not raw else Path(raw) / record.FOLDER


def _files_key(folder: Path) -> tuple[Any, ...]:
    if not folder.is_dir():
        return ()
    return tuple(
        (str(p), p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    )


def _problem(exc: BaseException) -> str:
    # Only this record's own messages are shown: an engine message may name a candle.
    detail = f": {exc}" if isinstance(exc, StudyError) else ""
    return f"The record's files are missing or invalid ({type(exc).__name__}{detail})."


def record_answer(now: datetime) -> dict[str, Any]:
    folder = _root()
    if folder is None:
        return record.paper_record(
            None,
            None,
            as_of=now,
            problem="The Futures research root is not configured.",
        )
    key = (_files_key(folder), now.date().isoformat())
    cached = _CACHE.get(key)
    if cached is not None:
        return cached | {"as_of": now.isoformat().replace("+00:00", "Z")}
    path = folder / record.FREEZE_FILE
    try:
        frozen = record.read_freeze(path.read_bytes()) if path.is_file() else None
    except _PROBLEMS as exc:
        return record.paper_record(None, None, as_of=now, problem=_problem(exc))
    problem: str | None = None
    rows = None
    runs: list[datetime] = []
    if frozen is not None:
        try:
            runs = record.read_runs(folder)
            rows = record.load_inputs(folder)
        except _PROBLEMS as exc:
            problem = _problem(exc)
    try:
        answer = record.paper_record(
            rows, frozen, as_of=now, runs=runs, problem=problem
        )
    except _PROBLEMS as exc:
        answer = record.paper_record(None, frozen, as_of=now, problem=_problem(exc))
    _CACHE.clear()
    _CACHE[key] = answer
    return answer


def create_near_miss_record_router() -> APIRouter:
    router = APIRouter(prefix="/api/research", tags=["near-miss-paper-record"])

    @router.get("/near-miss-paper-record")
    async def read(request: Request) -> JSONResponse:
        settings = request.app.state.settings
        if settings.mode.value != "research" or settings.environment.value not in {
            "dev",
            "test",
        }:
            return JSONResponse(
                {
                    "label": record.LABEL,
                    "code": "NEAR_MISS_RECORD_LOCAL_RESEARCH_REQUIRED",
                    "detail": "The paper record is served in local research mode only.",
                },
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        content = record_answer(datetime.now(UTC))
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    return router
