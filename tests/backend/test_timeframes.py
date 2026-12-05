"""TF1 part 2 (#605): interval grids as Binance serves them.

The anchors were checked against Binance public klines on 2026-12-05
(BTCUSDT and PAXGUSDT 3d open 2026-12-04 00:00 UTC; 1w opens Monday)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from trading_platform_api.market_data.ohlcv import _TIMEFRAMES as NORMALIZER
from trading_platform_api.timeframes import (
    SPOT_TIMEFRAMES,
    floor_open,
    is_aligned,
    periods_per_year,
)


def at(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)


def test_binance_three_day_and_weekly_grids() -> None:
    assert is_aligned("3d", at(2026, 12, 4))
    assert is_aligned("3d", at(2026, 11, 28))
    assert not is_aligned("3d", at(2026, 12, 3))
    assert is_aligned("1w", at(2026, 10, 26))  # a Monday
    assert not is_aligned("1w", at(2026, 10, 29))
    now = int(at(2026, 12, 5, 13, 7).timestamp())
    assert floor_open("3d", now) == int(at(2026, 12, 4).timestamp())
    assert floor_open("1w", now) == int(at(2026, 11, 30).timestamp())
    assert floor_open("4h", now) == int(at(2026, 12, 5, 12).timestamp())


@pytest.mark.parametrize("timeframe", SPOT_TIMEFRAMES)
def test_every_served_interval_is_known_to_the_normalizer(timeframe: str) -> None:
    # The real Binance adapter normalizes candles through market_data.ohlcv.
    assert timeframe in NORMALIZER
    assert periods_per_year(timeframe) >= 1
