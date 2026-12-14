"""Read-only Futures research data API (OF2, #600).

``claude-correction:order-flow-desk-plan`` on #516: perpetual 1h candles,
settled funding, premium index (the exchange's basis measure) and mark price
from the validated E11a research files, with provenance and digests.

The files are the ones ``python -m trading_platform_api.research fetch
--market um-futures`` writes under ``<root>/um-futures/``; the root is
``TRADING_PLATFORM_FUTURES_RESEARCH_ROOT``. Every read re-validates each file
completely (recorded SHA-256, provenance header, the 1h / 8h grid and the
E11b amendment rules) through the same loader as the carry study, and fails
closed: an unconfigured root is 503, a missing file 404, a file that does not
validate 422. Nothing is repaired, filled or fetched here.

#713: XAUUSDT is read from ``<root>/xau-forward/um-futures/`` (the files the
XAU forward daily check validates and stores) when that folder holds them, at
1h and 1d only, and any other interval is refused; otherwise from
``<root>/um-futures`` like the other perpetuals. Every response says whether order flow is recorded for
the symbol (the OF5 recorder covers BTCUSDT and ETHUSDT only).

This is RESEARCH DATA as of each file's ``fetched_at``, not current market
data; symbols are the E11a research symbols only. No order path, no keys, no
account data.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.carry_inputs import _futures_rows
from trading_platform_api.research.futures_data import (
    DATA_SYMBOLS,
    FUTURES_INTERVALS,
    HOUR_MS,
    interval_ms,
    validate_rows,
)
from trading_platform_api.research.report import StudyError
from trading_platform_api.strategy_api import StrategySignalApiError

ROOT_ENV = "TRADING_PLATFORM_FUTURES_RESEARCH_ROOT"
LABEL = "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER"
DEFAULT_LIMIT = 500
MAX_LIMIT = 1000
CANDLE_DATASETS = ("klines", "premium", "mark")
REQUIRED = ("klines", "premium", "funding")
# #713: XAUUSDT is read from the R1 forward folder the daily check validates
# and stores (``<root>/xau-forward/um-futures``), at the intervals it stores.
XAU_SYMBOL = "XAUUSDT"
XAU_FOLDER = "xau-forward"
XAU_INTERVALS = ("1h", "1d")


def order_flow(symbol: str) -> dict[str, Any]:
    """Whether the OF5 recorder can record order flow for ``symbol`` (#713):
    BTCUSDT, ETHUSDT and the symbols in recorder-symbol-ticks.json (#516)."""
    from trading_platform_api.recorder.symbols import allowed

    covered = allowed()
    if symbol in covered:
        return {"recorded": True, "reason": None}
    return {
        "recorded": False,
        "reason": "ORDER_FLOW_NOT_RECORDED (the recorder covers "
        + " and ".join(covered)
        + " only)",
    }


def xau_forward_root(root: Path, symbol: str) -> Path | None:
    """``<root>/xau-forward`` when it holds the forward check's XAUUSDT files.

    The forward folder is refreshed daily, so it is preferred; without it
    XAUUSDT is read from ``<root>/um-futures`` like every other perpetual
    (a ``research fetch --market um-futures`` folder).
    """
    forward = root / XAU_FOLDER
    if symbol == XAU_SYMBOL and any(
        (forward / "um-futures").glob(f"{XAU_SYMBOL}_klines_*.csv")
    ):
        return forward
    return None


def error(status: int, code: str, detail: str) -> StrategySignalApiError:
    return StrategySignalApiError(
        status=status,
        code=code,
        title="Futures research data unavailable",
        detail=detail,
    )


def _iso(milliseconds: int) -> str:
    return (
        datetime.fromtimestamp(milliseconds / 1000, UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


@dataclass(frozen=True)
class Dataset:
    rows: tuple[tuple[str, ...], ...]
    sha256: str
    fetched_at: str
    events: tuple[str, ...]
    interval: str
    meta: tuple[tuple[str, str], ...] = ()


# Validated files keyed by (path, size, mtime): a changed file is re-validated.
_CACHE: dict[tuple[str, int, int], Dataset] = {}


def _header(path: Path) -> dict[str, str]:
    with path.open("r", encoding="utf-8") as handle:
        header = handle.readline()
    return dict(
        part.split("=", 1) for part in header.removeprefix("# ").split() if "=" in part
    )


def _path(root: Path, symbol: str, dataset: str, interval: str = "1h") -> Path:
    folder = root / "um-futures"
    if dataset != "funding":
        return folder / f"{symbol}_{dataset}_{interval}.csv"
    # EX2: the funding interval is the one Binance reported (e.g. 8h or 4h);
    # exactly one funding file per symbol, else fail closed.
    found = sorted(folder.glob(f"{symbol}_funding_*h.csv"))
    if not found:
        raise FileNotFoundError(f"{symbol} funding file")
    if len(found) > 1:
        raise StudyError(f"{symbol}: more than one funding file")
    return found[0]


def load_dataset(
    root: Path, symbol: str, dataset: str, kline_interval: str = "1h"
) -> Dataset:
    path = _path(root, symbol, dataset, kline_interval)
    interval = path.stem.rsplit("_", 1)[1]
    stat = path.stat()  # FileNotFoundError -> 404 by the caller
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    funding = interval if dataset == "funding" else "8h"
    rows, digest = _futures_rows(
        path, symbol, dataset, funding_interval=funding, kline_interval=kline_interval
    )
    start_ms = int(rows[0][0])
    end_ms = int(rows[-1][0]) + (
        1 if dataset == "funding" else interval_ms(kline_interval)
    )
    events = validate_rows(
        rows,
        symbol=symbol,
        dataset=dataset,
        start_ms=start_ms,
        end_ms=end_ms,
        funding_ms=int(funding.removesuffix("h")) * HOUR_MS,
        interval=kline_interval,
    )
    header = _header(path)
    loaded = Dataset(
        rows=tuple(tuple(row) for row in rows),
        sha256=digest,
        fetched_at=header["fetched_at"],
        events=tuple(events),
        interval=interval,
        meta=tuple(
            (key, header[key])
            for key in ("listed_at", "first_candle", "funding_interval_source")
            if key in header
        ),
    )
    for old in [k for k in _CACHE if k[0] == key[0]]:
        del _CACHE[old]
    _CACHE[key] = loaded
    return loaded


def _candle(row: tuple[str, ...], step_ms: int = HOUR_MS) -> dict[str, str]:
    return {
        "open_time": _iso(int(row[0])),
        "close_time": _iso(int(row[0]) + step_ms),
        "open": row[1],
        "high": row[2],
        "low": row[3],
        "close": row[4],
        "volume": row[5],
    }


def _provenance(dataset: str, loaded: Dataset) -> dict[str, Any]:
    return {
        "dataset": dataset,
        "interval": loaded.interval,
        "venue": "BINANCE-USDM",
        "file_sha256": loaded.sha256,
        "fetched_at": loaded.fetched_at,
        "first": _iso(int(loaded.rows[0][0])),
        "last": _iso(int(loaded.rows[-1][0])),
        "rows": len(loaded.rows),
        "accepted_exchange_events": list(loaded.events),
        **dict(loaded.meta),
    }


def futures_view(
    root: Path,
    symbol: str,
    limit: int,
    interval: str = "1h",
    *,
    xau_forward: bool = False,
) -> dict[str, Any]:
    step = interval_ms(interval)
    loaded = {name: load_dataset(root, symbol, name, interval) for name in REQUIRED}
    try:
        loaded["mark"] = load_dataset(root, symbol, "mark", interval)
        mark_reason = None
    except FileNotFoundError:
        mark_reason = (
            "MARK_NOT_STORED_AT_1D (the XAU forward check stores mark at 1h only)"
            if xau_forward
            else "MARK_FILE_NOT_FETCHED (fetch with --include-mark)"
        )
    perp = loaded["klines"].rows[-limit:]
    first_ms = int(perp[0][0])
    end_ms = int(perp[-1][0]) + step
    in_window = [
        row for row in loaded["premium"].rows if first_ms <= int(row[0]) < end_ms
    ]
    funding = [
        {"funding_time": _iso(int(row[0])), "funding_rate": row[1]}
        for row in loaded["funding"].rows
        if first_ms <= int(row[0]) < end_ms
    ]
    body: dict[str, Any] = {
        "label": LABEL,
        "symbol": symbol,
        "market": "usdm",
        "research_only": True,
        "temporal_context": "RESEARCH_SNAPSHOT",
        "interval": interval,
        "window": {"start": _iso(first_ms), "end": _iso(end_ms), "limit": limit},
        "perp_candles": [_candle(row, step) for row in perp],
        "premium_index": [_candle(row, step) for row in in_window],
        "funding": funding,
        "funding_interval_ms": int(loaded["funding"].interval.removesuffix("h"))
        * HOUR_MS,
        "mark_candles": (
            None
            if mark_reason
            else [
                _candle(row, step)
                for row in loaded["mark"].rows
                if first_ms <= int(row[0]) < end_ms
            ]
        ),
        "mark_unavailable_reason": mark_reason,
        "provenance": [_provenance(name, item) for name, item in loaded.items()],
        "order_flow": order_flow(symbol),
        "data_folder": f"{XAU_FOLDER}/um-futures" if xau_forward else "um-futures",
        "authority": {
            "qualification_authorized": False,
            "approval_authorized": False,
            "execution_authorized": False,
        },
    }
    return body


def create_futures_router() -> APIRouter:
    router = APIRouter(prefix="/api/research/futures", tags=["futures"])

    @router.get("/symbols")
    async def symbols(request: Request) -> JSONResponse:
        _local_only(request)
        return JSONResponse(
            {
                "label": LABEL,
                "symbols": list(DATA_SYMBOLS),
                "intervals": list(FUTURES_INTERVALS),
                "symbol_intervals": {XAU_SYMBOL: list(XAU_INTERVALS)},
                "research_only": True,
            },
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/{symbol}")
    async def read(
        request: Request,
        symbol: str,
        limit: int = Query(default=DEFAULT_LIMIT, ge=2, le=MAX_LIMIT),
        interval: str = Query(default="1h", max_length=4),
    ) -> JSONResponse:
        _local_only(request)
        if interval not in FUTURES_INTERVALS:
            raise error(
                422,
                "FUTURES_INTERVAL_UNSUPPORTED",
                f"Supported intervals: {', '.join(FUTURES_INTERVALS)}.",
            )
        if symbol not in DATA_SYMBOLS:
            raise error(
                404,
                "FUTURES_SYMBOL_NOT_RESEARCH",
                "Only the E11a research symbols are served.",
            )
        raw_root = os.environ.get(ROOT_ENV)
        if not raw_root:
            raise error(
                503,
                "FUTURES_DATA_NOT_CONFIGURED",
                f"Set {ROOT_ENV} to the research data folder.",
            )
        forward = xau_forward_root(Path(raw_root), symbol)
        if forward is not None and interval not in XAU_INTERVALS:
            raise error(
                422,
                "FUTURES_INTERVAL_NOT_VALIDATED",
                f"XAUUSDT is validated at {', '.join(XAU_INTERVALS)} only "
                "(the files the XAU forward check stores).",
            )
        try:
            content = futures_view(
                forward or Path(raw_root),
                symbol,
                limit,
                interval,
                xau_forward=forward is not None,
            )
        except FileNotFoundError as exc:
            raise error(
                404,
                "FUTURES_DATA_NOT_FOUND",
                "A required E11a research file is missing; nothing is served.",
            ) from exc
        except (StudyError, CandleDataError, ValueError, IndexError) as exc:
            raise error(
                422,
                "FUTURES_DATA_INVALID",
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
            "FUTURES_LOCAL_RESEARCH_REQUIRED",
            "Futures research data is served in local research mode only.",
        )
