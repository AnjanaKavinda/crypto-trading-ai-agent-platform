"""Validated Spot candle intervals (TF1, #605): one shared definition.

Fixed-length Binance kline intervals that align to UTC midnight (every one
divides a day), so ``open_time % seconds == 0`` is the alignment rule used by
the fetch, quality, refresh and read paths. The calendar- or listing-aligned
intervals 3d, 1w and 1M need their own boundary rules and are not served yet
(TF1 part 2).
"""

from __future__ import annotations

from types import MappingProxyType

SPOT_TIMEFRAME_SECONDS = MappingProxyType(
    {
        "1m": 60,
        "3m": 180,
        "5m": 300,
        "15m": 900,
        "30m": 1800,
        "1h": 3600,
        "2h": 7200,
        "4h": 14400,
        "6h": 21600,
        "8h": 28800,
        "12h": 43200,
        "1d": 86400,
    }
)
SPOT_TIMEFRAMES = tuple(SPOT_TIMEFRAME_SECONDS)
NOT_YET_SERVED = ("3d", "1w", "1M")
_SECONDS_PER_YEAR = 365 * 86400


def periods_per_year(timeframe: str) -> int:
    """Candles per 365-day year (volatility annualisation)."""
    return _SECONDS_PER_YEAR // SPOT_TIMEFRAME_SECONDS[timeframe]
