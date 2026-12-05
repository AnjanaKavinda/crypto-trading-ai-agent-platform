"""Bounded data eligibility for the approved personal cold archive.

``PERSONAL_SPOT_INSTRUMENTS`` are the five APPROVED pairs (decisions,
outcomes, forward tracker, signal-engine defaults). OHLCV for the EX1 research
symbols (#606) is stored through the same checks, so the market-data
eligibility uses ``ALL_INSTRUMENTS``.
"""

from trading_platform_api.market_data.contracts import MarketData
from trading_platform_api.spot_symbols import ALL_INSTRUMENTS, APPROVED_INSTRUMENTS

PERSONAL_SPOT_INSTRUMENTS = APPROVED_INSTRUMENTS
PERSONAL_SPOT_VENUE = "BINANCE-SPOT"


def is_personal_spot_ohlcv(record: object) -> bool:
    if type(record) is not MarketData:
        return False
    return (
        record.venue_id == PERSONAL_SPOT_VENUE
        and record.instrument_id in ALL_INSTRUMENTS
        and record.observation_type == "OHLCV"
    )
