"""Read-only ``vt-ema-paper-record-v1`` answer for the app (#516).

``GET /api/research/vt-ema-paper-record`` computes the record from the files
the daily check stores under ``<root>/vt-ema-paper-record/`` (``<root>`` is
``TRADING_PLATFORM_FUTURES_RESEARCH_ROOT``, ``./research-data`` in the Docker
stack): ``um-futures/`` (BTCUSDT and ETHUSDT 1d klines, 1h klines, 1h marks,
funding), ``vt-margin-tiers.json`` and ``first-run.json``. Every file is
re-validated on read (the OF2 loader). Missing or unreadable inputs give the
answer status ``DATA_MISSING``; nothing is fetched, repaired or written here.

``page`` on each coin is what the full signal page needs beside the record
(``research/signal_page_fields.py``). It changes no figure of the record. While a paper
trade in the coin waits for the owner's note, the position's running result is kept back
(``hidden_coins.py``).

Every answer, an error too, carries "Paper record — not proven". No order
path, no keys, no account data, no verdict change.
"""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from trading_platform_api.research import signal_page_fields as fields
from trading_platform_api.research import vt_paper_record as record
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.carry_inputs import MarginSchedule
from trading_platform_api.research.event_calendar import calendar_or_none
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


def _page(
    symbol: str,
    coins: dict[str, record.CoinData] | None,
    finished: dict[str, list[dict[str, Any]]] | None,
    now: datetime,
) -> dict[str, Any]:
    """One coin's newest daily close by the study's own ``signals``."""
    p = record.vt.PROTOCOL
    at = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    close_at = record._floor_day(int(at.timestamp() * 1000))
    page: dict[str, Any] = {
        "problem": None,
        **fields.NO_AVERAGES,
        "yearly_volatility_percent": None,
        "part_of_account_percent": None,
        "next_reset_at": (at + timedelta(days=7 - at.weekday())).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "costs": fields.costs_a_side(p.taker_fee + p.slippage_majors),
        "finished_positions": None if finished is None else finished[symbol],
        "strength": fields.NOT_SCORED,
    }
    try:
        closes = {} if coins is None else coins[symbol].daily_closes
        close = closes.get(close_at - record.DAY_MS)
        if close is None:
            raise StudyError("The newest daily close is not in yet.")
        one = record.vt.signals({t: c for t, c in closes.items() if t < close_at})
        signal = one[close_at]
        if None in (signal.ema_fast, signal.ema_slow, signal.vol_daily):
            raise StudyError("There are too few daily closes for the averages.")
        assert signal.ema_fast is not None and signal.ema_slow is not None
        assert signal.vol_daily is not None
        yearly = signal.vol_daily * Decimal(p.days_per_year).sqrt()
        return page | {
            **fields.averages(
                at, close, signal.ema_fast, signal.ema_slow, (p.ema_fast, p.ema_slow)
            ),
            "yearly_volatility_percent": fields.rounded(yearly * 100, 2),
            "part_of_account_percent": fields.rounded(signal.fraction(p) * 100, 2),
        }
    except StudyError as exc:
        return page | {"problem": str(exc)}


def _with_pages(
    answer: dict[str, Any],
    coins: dict[str, record.CoinData] | None,
    margins: MarginSchedule | None,
    now: datetime,
) -> dict[str, Any]:
    finished: dict[str, list[dict[str, Any]]] | None = None
    if coins is not None and margins is not None and answer["computed_through"]:
        end = datetime.fromisoformat(answer["computed_through"])
        try:
            finished = fields.finished_positions(
                coins,
                margins,
                int(end.timestamp() * 1000),
                answer["stops"]["stopped"] is not None,
            )
        except StudyError:
            finished = None
    rows = [
        one | {"page": _page(one["symbol"], coins, finished, now)}
        for one in answer["coins"]
    ]
    return answer | {"coins": rows}


def _now(answer: dict[str, Any], now: datetime) -> dict[str, Any]:
    """The parts that change within a day."""
    risk = fields.event_risk(calendar_or_none(), now)
    return answer | {
        "as_of": now.isoformat().replace("+00:00", "Z"),
        "coins": [
            one | {"page": one["page"] | {"event_risk": risk}}
            for one in answer["coins"]
        ],
    }


def record_answer(now: datetime) -> dict[str, Any]:
    folder = _root()
    if folder is None:
        answer = record.paper_record(
            None,
            None,
            as_of=now,
            first_run=None,
            problem="The Futures research root is not configured.",
        )
        return _now(_with_pages(answer, None, None, now), now)
    day = now.date().isoformat()
    key = (_files_key(folder), day)
    cached = _CACHE.get(key)
    if cached is not None:
        return _now(cached, now)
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
    answer = _with_pages(answer, coins, margins, now)
    _CACHE.clear()
    _CACHE[key] = answer
    return _now(answer, now)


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
        # Here, because the phone's messages need this module first.
        from trading_platform_api import hidden_coins

        def served() -> dict[str, Any]:
            body = record_answer(datetime.now(UTC))
            if not any(one["at_last_daily_close"] for one in body["coins"]):
                return hidden_coins.vt_closed(body, {})
            return hidden_coins.vt_closed(
                body, hidden_coins.waits_now(request.app.state)
            )

        content = await asyncio.to_thread(served)
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    return router
