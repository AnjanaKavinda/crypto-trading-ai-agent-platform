"""Read-only PAXGUSDT research candles for the desk's Gold tab (#713).

``owner-answer:xau-desk`` on #516. The only PAXGUSDT candles the platform
validates *and persists* are the gold-study files under
``<root>/gold/PAXGUSDT_{1h,4h}.csv``, where ``<root>`` is
``TRADING_PLATFORM_FUTURES_RESEARCH_ROOT`` (``./research-data`` in the Docker
stack). Every read re-validates the whole file with the gold study's reader
(``parse_candle_csv(research_only=True, allow_exchange_short=True)``, Gold
Amendment 1) and fails closed: an unconfigured root is 503, a missing file
404, a file that does not validate 422. Nothing is repaired, filled or
fetched here.

The candles are RESEARCH DATA as of each file's ``fetched_at``; the files are
not refreshed daily, so the series ends there. No order path, no keys, no
account data.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from trading_platform_api.futures_api import (
    DEFAULT_LIMIT,
    LABEL,
    MAX_LIMIT,
    ROOT_ENV,
    order_flow,
)
from trading_platform_api.research.candles import (
    CandleDataError,
    CandleSeries,
    parse_candle_csv,
)
from trading_platform_api.strategy_api import StrategySignalApiError

GOLD_FOLDER = "gold"
PAXG_SYMBOL = "PAXGUSDT"
PAXG_INTERVALS = {"1h": timedelta(hours=1), "4h": timedelta(hours=4)}

# Validated files keyed by (path, size, mtime): a changed file is re-validated.
_CACHE: dict[tuple[str, int, int], CandleSeries] = {}


def error(status: int, code: str, detail: str) -> StrategySignalApiError:
    return StrategySignalApiError(
        status=status,
        code=code,
        title="Gold research data unavailable",
        detail=detail,
    )


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def load_paxg(root: Path, interval: str) -> tuple[Path, CandleSeries]:
    path = root / GOLD_FOLDER / f"{PAXG_SYMBOL}_{interval}.csv"
    stat = path.stat()  # FileNotFoundError -> 404 by the caller
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    cached = _CACHE.get(key)
    if cached is not None:
        return path, cached
    series = parse_candle_csv(
        path.read_text("utf-8"), research_only=True, allow_exchange_short=True
    )
    if series.symbol != PAXG_SYMBOL or series.timeframe != interval:
        raise CandleDataError(f"{path.name}: need {PAXG_SYMBOL} {interval}")
    for old in [k for k in _CACHE if k[0] == key[0]]:
        del _CACHE[old]
    _CACHE[key] = series
    return path, series


def paxg_view(root: Path, interval: str, limit: int) -> dict[str, Any]:
    path, series = load_paxg(root, interval)
    step = PAXG_INTERVALS[interval]
    served = series.candles[-limit:]
    first = served[0].open_time
    end = served[-1].open_time + step
    return {
        "label": LABEL,
        "symbol": PAXG_SYMBOL,
        "instrument_id": "PAXG-USDT-SPOT",
        "market": "spot",
        "research_only": True,
        "temporal_context": "RESEARCH_SNAPSHOT",
        "interval": interval,
        "window": {"start": _iso(first), "end": _iso(end), "limit": limit},
        "candles": [
            {
                "open_time": _iso(c.open_time),
                "close_time": _iso(c.open_time + step),
                "open": str(c.open),
                "high": str(c.high),
                "low": str(c.low),
                "close": str(c.close),
                "volume": str(c.volume),
            }
            for c in served
        ],
        "provenance": {
            "file": f"{GOLD_FOLDER}/{path.name}",
            "source": series.source,
            "venue": series.venue,
            "file_sha256": series.content_sha256,
            "fetched_at": _iso(series.fetched_at),
            "first": _iso(series.candles[0].open_time),
            "last": _iso(series.candles[-1].open_time),
            "rows": len(series.candles),
            "accepted_exchange_events": [
                f"SHORT_CANDLE {_iso(moment)}" for moment in series.short_candles
            ],
        },
        "order_flow": order_flow(PAXG_SYMBOL),
        "authority": {
            "qualification_authorized": False,
            "approval_authorized": False,
            "execution_authorized": False,
        },
    }


def create_gold_router() -> APIRouter:
    router = APIRouter(prefix="/api/research/gold", tags=["gold"])

    @router.get("/{symbol}")
    async def read(
        request: Request,
        symbol: str,
        limit: int = Query(default=DEFAULT_LIMIT, ge=2, le=MAX_LIMIT),
        interval: str = Query(default="4h", max_length=4),
    ) -> JSONResponse:
        _local_only(request)
        if symbol != PAXG_SYMBOL:
            raise error(
                404, "GOLD_SYMBOL_NOT_RESEARCH", "Only PAXGUSDT is served here."
            )
        if interval not in PAXG_INTERVALS:
            raise error(
                422,
                "GOLD_INTERVAL_NOT_VALIDATED",
                f"PAXGUSDT is validated at {', '.join(PAXG_INTERVALS)} only "
                "(the gold-study files).",
            )
        raw_root = os.environ.get(ROOT_ENV)
        if not raw_root:
            raise error(
                503,
                "GOLD_DATA_NOT_CONFIGURED",
                f"Set {ROOT_ENV} to the research data folder.",
            )
        try:
            content = paxg_view(Path(raw_root), interval, limit)
        except FileNotFoundError as exc:
            raise error(
                404,
                "GOLD_DATA_NOT_FOUND",
                f"{GOLD_FOLDER}/{PAXG_SYMBOL}_{interval}.csv is missing; "
                "nothing is served.",
            ) from exc
        except (CandleDataError, ValueError, IndexError, UnicodeDecodeError) as exc:
            raise error(
                422,
                "GOLD_DATA_INVALID",
                f"The research file failed validation; nothing is served ({exc}).",
            ) from exc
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
            "GOLD_LOCAL_RESEARCH_REQUIRED",
            "Gold research data is served in local research mode only.",
        )
