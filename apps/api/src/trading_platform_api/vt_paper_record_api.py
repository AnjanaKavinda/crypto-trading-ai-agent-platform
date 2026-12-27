"""Read-only ``vt-ema-paper-record-v1`` answer for the app (#516).

``GET /api/research/vt-ema-paper-record`` computes the record from the files
the daily check stores under ``<root>/vt-ema-paper-record/`` (``<root>`` is
``TRADING_PLATFORM_FUTURES_RESEARCH_ROOT``, ``./research-data`` in the Docker
stack): ``um-futures/`` (BTCUSDT and ETHUSDT 1d klines, 1h klines, 1h marks,
funding), ``vt-margin-tiers.json`` and ``first-run.json``. Every file is
re-validated on read (the OF2 loader). Missing or unreadable inputs give the
answer status ``DATA_MISSING``; nothing is fetched, repaired or written here.

Every answer, an error too, carries "Paper record — not proven". No order
path, no keys, no account data, no verdict change.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from trading_platform_api.research import vt_paper_record as record
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.report import StudyError

# Answers keyed by the input files (path, size, mtime) and the day.
_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}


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


def record_answer(now: datetime) -> dict[str, Any]:
    folder = _root()
    if folder is None:
        return record.paper_record(
            None,
            None,
            as_of=now,
            first_run=None,
            problem="The Futures research root is not configured.",
        )
    day = now.date().isoformat()
    key = (_files_key(folder), day)
    cached = _CACHE.get(key)
    if cached is not None:
        return cached | {"as_of": now.isoformat().replace("+00:00", "Z")}
    problem: str | None = None
    coins: dict[str, record.CoinData] | None = None
    margins = None
    first_run: datetime | None = None
    try:
        first_run = record.read_first_run(folder)
        coins, margins = record.load_inputs(folder)
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        ArithmeticError,
        CandleDataError,
        StudyError,
    ) as exc:
        detail = f": {exc}" if isinstance(exc, StudyError) else ""
        problem = (
            f"The record's files are missing or invalid ({type(exc).__name__}{detail})."
        )
    answer = record.paper_record(
        coins, margins, as_of=now, first_run=first_run, problem=problem
    )
    _CACHE.clear()
    _CACHE[key] = answer
    return answer


def create_vt_paper_record_router() -> APIRouter:
    router = APIRouter(prefix="/api/research", tags=["vt-paper-record"])

    @router.get("/vt-ema-paper-record")
    async def read(request: Request) -> JSONResponse:
        settings = request.app.state.settings
        if settings.mode.value != "research" or settings.environment.value not in {
            "dev",
            "test",
        }:
            return JSONResponse(
                {
                    "label": record.LABEL,
                    "code": "VT_PAPER_RECORD_LOCAL_RESEARCH_REQUIRED",
                    "detail": "The paper record is served in local research mode only.",
                },
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        content = record_answer(datetime.now(UTC))
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    return router
