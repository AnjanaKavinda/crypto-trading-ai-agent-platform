"""Data-readiness API for the Order-flow desk (OF1, #597).

``claude-correction:order-flow-desk-plan`` on #516: per tool and market, one
status from LIVE / CANDLE_PROXY / RESEARCH_DATA / NEEDS_TRADES / NEEDS_BOOK /
NEEDS_LIQUIDATIONS / TO_BUILD, the data the tool needs and the issue that
tracks it. This module is the single source of truth for the desk's badges.

Statuses describe what the backend SERVES as validated data today:

- ``LIVE``: computed from validated data the API serves (Spot candles).
- ``CANDLE_PROXY``: an approximation from validated candles; the exact tool
  needs trades.
- ``RESEARCH_DATA``: validated historical research data (the E11a Futures
  files, served read-only by OF2 ``GET /api/research/futures/{symbol}``), not
  current market data.
- ``NEEDS_TRADES`` / ``NEEDS_BOOK`` / ``NEEDS_LIQUIDATIONS``: the data is not
  collected yet.
- ``TO_BUILD``: not planned in any approved item yet.

The browser's public live view (LV1) is display only, "not evidence", and
never makes a tool LIVE here. Read-only; no order path, no keys.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, get_args

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from trading_platform_api.spot_research import Timeframe
from trading_platform_api.spot_symbols import SPOT_SYMBOLS
from trading_platform_api.strategy_api import StrategySignalApiError

STATUSES = (
    "LIVE",
    "CANDLE_PROXY",
    "RESEARCH_DATA",
    "NEEDS_TRADES",
    "NEEDS_BOOK",
    "NEEDS_LIQUIDATIONS",
    "TO_BUILD",
)
MARKETS = ("spot", "futures")
PLAN = "#516"

_TRADES = (
    "Public Binance aggTrades, validated and stored (OF3, storage decision #355)",
    "#355",
)
_BOOK = (
    "Order-book data: a point-in-time REST depth snapshot (OF4); a heatmap "
    "needs a 24/7 book recorder (OF5)",
    PLAN,
)
_PERP_CANDLES = (
    "Validated E11a perpetual 1h research candles (historical files, as of "
    "their fetch time), served by GET /api/research/futures/{symbol}",
    "#600",
)


@dataclass(frozen=True, slots=True)
class Readiness:
    status: str
    needs: str
    issue: str

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"Unknown readiness status {self.status}.")


@dataclass(frozen=True, slots=True)
class Tool:
    id: str
    name: str
    spot: Readiness | None
    futures: Readiness | None


def _r(status: str, needs: tuple[str, str] | str, issue: str = PLAN) -> Readiness:
    if isinstance(needs, tuple):
        return Readiness(status, needs[0], needs[1])
    return Readiness(status, needs, issue)


_TRADE_TOOLS = (
    ("cvd", "CVD"),
    ("footprint", "Footprint"),
    ("bubbles", "Order-flow bubbles"),
    ("tape", "Tape"),
    ("imbalance", "Imbalance"),
    ("absorption", "Absorption / exhaustion"),
    ("delta-profile", "Delta profile"),
    ("unfinished-auction", "Unfinished auction"),
    ("bar-delta", "Bar delta"),
)

TOOLS: tuple[Tool, ...] = (
    Tool(
        "vwap",
        "VWAP",
        _r(
            "CANDLE_PROXY",
            "Validated Spot candles (typical price × volume); exact VWAP needs "
            "trades (OF3)",
        ),
        _r("RESEARCH_DATA", _PERP_CANDLES),
    ),
    Tool(
        "volume-profile",
        "Volume Profile",
        _r(
            "CANDLE_PROXY",
            "Validated Spot candles (volume at typical price); exact profile "
            "needs trades (OF3)",
        ),
        _r("RESEARCH_DATA", _PERP_CANDLES),
    ),
    Tool(
        "bar-stats",
        "Bar statistics",
        _r("LIVE", "Validated Spot candle volume"),
        _r("RESEARCH_DATA", _PERP_CANDLES),
    ),
    *(
        Tool(tool_id, name, _r("NEEDS_TRADES", _TRADES), _r("NEEDS_TRADES", _TRADES))
        for tool_id, name in _TRADE_TOOLS
    ),
    Tool(
        "book-heatmap",
        "Book heatmap",
        _r("NEEDS_BOOK", _BOOK),
        _r("NEEDS_BOOK", _BOOK),
    ),
    Tool("dom-ladder", "DOM ladder", _r("NEEDS_BOOK", _BOOK), _r("NEEDS_BOOK", _BOOK)),
    Tool("spread", "Spread", _r("NEEDS_BOOK", _BOOK), _r("NEEDS_BOOK", _BOOK)),
    Tool(
        "funding-basis",
        "Funding & basis",
        None,
        _r(
            "RESEARCH_DATA",
            "Validated E11a settled funding, premium index and mark (historical "
            "files), served by GET /api/research/futures/{symbol}",
            "#600",
        ),
    ),
    Tool(
        "open-interest",
        "Open interest",
        None,
        _r("TO_BUILD", "Open-interest history is not collected"),
    ),
    Tool(
        "liquidation-map",
        "Liquidation map",
        None,
        _r(
            "NEEDS_LIQUIDATIONS",
            "A recorded forced-order stream (OF5 recorder); the map itself is a "
            "model estimate",
        ),
    ),
)

# Validated candle intervals the API serves per market (TF1 extends Spot;
# Futures: the E11a 1h research files via OF2).
SERVED_INTERVALS: dict[str, tuple[str, ...]] = {
    "spot": tuple(get_args(Timeframe)),
    "futures": ("1h",),
}


def readiness(market: str | None = None) -> dict[str, Any]:
    markets = MARKETS if market is None else (market,)
    tools = []
    for tool in TOOLS:
        for name in markets:
            entry = tool.spot if name == "spot" else tool.futures
            if entry is None:
                continue
            tools.append(
                {
                    "id": tool.id,
                    "name": tool.name,
                    "market": name,
                    "status": entry.status,
                    "usable": entry.status in {"LIVE", "CANDLE_PROXY"},
                    "needs": entry.needs,
                    "issue": entry.issue,
                }
            )
    return {
        "statuses": list(STATUSES),
        "served_intervals": {name: list(SERVED_INTERVALS[name]) for name in markets},
        "tools": tools,
        # EX1 (#606): RESEARCH symbols use the same data checks; their signals
        # stay research-labelled until that symbol's own FORWARD_PASS.
        "spot_symbols": [
            {
                "symbol": item.symbol,
                "instrument_id": item.instrument_id,
                "status": item.status,
            }
            for item in SPOT_SYMBOLS
        ],
        "live_view_note": (
            "The browser live view is display only (not evidence) and never "
            "changes a status here."
        ),
    }


def create_readiness_router() -> APIRouter:
    router = APIRouter(prefix="/api/research", tags=["readiness"])

    async def database_size(request: Request) -> dict[str, Any]:
        """``owner-answer:e2-spot-storage``: how big the database is now."""
        signals = getattr(request.app.state, "signal_store", None)
        sessions = getattr(signals, "sessions", None)
        size, reason = None, "STORAGE_NOT_CONFIGURED"
        if sessions is not None:
            try:
                async with sessions() as session:
                    size = int(
                        await session.scalar(
                            select(func.pg_database_size(func.current_database()))
                        )
                    )
            except Exception:  # noqa: BLE001 - said in the answer, never guessed
                reason = "STORAGE_UNAVAILABLE"
        return {
            "size_bytes": size,
            "size": None if size is None else f"{Decimal(size) / 10**6:.1f} MB",
            "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "unavailable_reason": reason if size is None else None,
        }

    @router.get("/readiness")
    async def read(
        request: Request, market: str | None = Query(default=None)
    ) -> JSONResponse:
        settings = request.app.state.settings
        if settings.mode.value != "research" or settings.environment.value not in {
            "dev",
            "test",
        }:
            raise StrategySignalApiError(
                status=403,
                code="READINESS_LOCAL_RESEARCH_REQUIRED",
                title="Readiness request rejected",
                detail="Data readiness is served in local research mode only.",
            )
        if market is not None and market not in MARKETS:
            raise StrategySignalApiError(
                status=422,
                code="READINESS_MARKET_INVALID",
                title="Readiness request rejected",
                detail="market must be spot or futures.",
            )
        return JSONResponse(
            {**readiness(market), "database": await database_size(request)},
            headers={"Cache-Control": "no-store"},
        )

    return router
