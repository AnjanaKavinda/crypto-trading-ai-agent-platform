"""Validated Spot candle intervals (TF1, #605): one shared definition.

Every interval here has a fixed length. Most align to the Unix epoch
(``open_time % seconds == 0``); two do not, and their anchor is recorded as
Binance serves them (checked against public klines on 2026-12-05):

- ``3d``: opens 1 day after an epoch-aligned 3-day boundary (anchor
  1970-01-02 00:00 UTC; e.g. 2026-12-04 00:00, BTCUSDT and PAXGUSDT);
- ``1w``: opens Monday 00:00 UTC (anchor 1970-01-05).

``1M`` (calendar months, variable length) is not served yet (TF1 part 3).
"""

from __future__ import annotations

from datetime import UTC, datetime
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
        "3d": 259200,
        "1w": 604800,
    }
)
SPOT_TIMEFRAMES = tuple(SPOT_TIMEFRAME_SECONDS)
# Seconds after the Unix epoch at which the interval grid starts.
SPOT_TIMEFRAME_ANCHOR_SECONDS = MappingProxyType({"3d": 86400, "1w": 4 * 86400})
NOT_YET_SERVED = ("1M",)
_SECONDS_PER_YEAR = 365 * 86400


def anchor_seconds(timeframe: str) -> int:
    return SPOT_TIMEFRAME_ANCHOR_SECONDS.get(timeframe, 0)


def is_aligned(timeframe: str, moment: datetime | float | int) -> bool:
    """Whether ``moment`` (aware datetime or Unix seconds) opens a candle."""
    if isinstance(moment, datetime):
        moment = moment.astimezone(UTC).timestamp()
    return (moment - anchor_seconds(timeframe)) % SPOT_TIMEFRAME_SECONDS[timeframe] == 0


def floor_open(timeframe: str, unix_seconds: int) -> int:
    """Open time (Unix seconds) of the candle containing ``unix_seconds``."""
    seconds = SPOT_TIMEFRAME_SECONDS[timeframe]
    anchor = anchor_seconds(timeframe)
    return (unix_seconds - anchor) // seconds * seconds + anchor


def periods_per_year(timeframe: str) -> int:
    """Candles per 365-day year (volatility annualisation)."""
    return max(1, _SECONDS_PER_YEAR // SPOT_TIMEFRAME_SECONDS[timeframe])
