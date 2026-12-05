"""One registry of Spot symbols and their status (EX1, #606).

``claude-correction:symbol-expansion-plan`` on #516: the five approved pairs
plus research symbols. Every new symbol starts as RESEARCH: its candles go
through exactly the same fetch, quality and read checks, but signals for it
are research-labelled until that symbol has its own FORWARD_PASS, and a
strategy's result on one coin never transfers to another. Decisions,
outcomes, the forward tracker and the signal engine's default pairs stay on
the APPROVED pairs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

APPROVED = "APPROVED"
RESEARCH = "RESEARCH"


@dataclass(frozen=True, slots=True)
class SpotSymbol:
    symbol: str
    base: str
    status: Literal["APPROVED", "RESEARCH"]

    @property
    def instrument_id(self) -> str:
        return f"{self.base}-USDT-SPOT"


SPOT_SYMBOLS: tuple[SpotSymbol, ...] = (
    SpotSymbol("BTCUSDT", "BTC", "APPROVED"),
    SpotSymbol("ETHUSDT", "ETH", "APPROVED"),
    SpotSymbol("BNBUSDT", "BNB", "APPROVED"),
    SpotSymbol("SOLUSDT", "SOL", "APPROVED"),
    SpotSymbol("XRPUSDT", "XRP", "APPROVED"),
    SpotSymbol("ADAUSDT", "ADA", "RESEARCH"),
    SpotSymbol("DOGEUSDT", "DOGE", "RESEARCH"),
    SpotSymbol("LTCUSDT", "LTC", "RESEARCH"),
    SpotSymbol("LINKUSDT", "LINK", "RESEARCH"),
    SpotSymbol("AVAXUSDT", "AVAX", "RESEARCH"),
    SpotSymbol("DOTUSDT", "DOT", "RESEARCH"),
    SpotSymbol("TRXUSDT", "TRX", "RESEARCH"),
    SpotSymbol("BCHUSDT", "BCH", "RESEARCH"),
    SpotSymbol("PAXGUSDT", "PAXG", "RESEARCH"),
)
BY_INSTRUMENT = {item.instrument_id: item for item in SPOT_SYMBOLS}
BY_SYMBOL = {item.symbol: item for item in SPOT_SYMBOLS}
APPROVED_INSTRUMENTS = frozenset(
    item.instrument_id for item in SPOT_SYMBOLS if item.status == APPROVED
)
ALL_INSTRUMENTS = frozenset(BY_INSTRUMENT)


def sql_instrument_list() -> str:
    """The instrument ids as a SQL IN-list body (check constraints)."""
    return ",".join(f"'{item.instrument_id}'" for item in SPOT_SYMBOLS)
