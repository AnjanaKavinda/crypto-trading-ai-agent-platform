"""Order-flow paper record: what one coin's engine is given, one event at a time.

``order-flow-paper-v1`` (#516, issuecomment-8229277993, third issue). Prices and
quantities are exact decimals made from the exchange's own text; times are the
exchange's, in UTC milliseconds. Nothing here reads a clock, a file or a network.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

COINS = ("BTCUSDT", "ETHUSDT")
SECOND = 1_000
MINUTE = 60_000
FOUR_HOURS = 240 * MINUTE
DAY = 1_440 * MINUTE

TRADES = "trades"
BOOK = "book"


@dataclass(frozen=True, slots=True)
class Trade:
    id: int  # the aggregate trade's number
    first: int
    last: int
    price: Decimal
    quantity: Decimal
    at: int
    buyer_rested: bool  # the seller was the aggressor


@dataclass(frozen=True, slots=True)
class Change:
    """One change of the book; ``previous`` names the change before it."""

    first: int
    final: int
    previous: int | None
    at: int
    bids: tuple[tuple[str, str], ...]
    asks: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class Picture:
    """A whole book of 1,000 levels a side, placed after the last change
    that was received before it."""

    last_id: int
    at: int
    bids: tuple[tuple[str, str], ...]
    asks: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class Gap:
    """Something of ``stream`` was lost between two moments, both included."""

    stream: str
    since: int
    until: int
    reason: str

    @property
    def at(self) -> int:
        """Its place in the order. Trades count as lost from the last good one on; the
        book's last valid state still counts for its 5 seconds, so a broken book
        stands where it shows."""
        return self.until if self.stream == BOOK else self.since


@dataclass(frozen=True, slots=True)
class Clock:
    """Every event before ``at`` has been given. A decision is made only here."""

    at: int


@dataclass(frozen=True, slots=True)
class OrderRules:
    day: str
    tick: Decimal
    lot: Decimal
    smallest_quantity: Decimal
    smallest_order: Decimal


@dataclass(frozen=True, slots=True)
class Candle4h:
    """The exchange's own candle: the lead-in, and one that our trades lost."""

    start: int
    high: Decimal
    low: Decimal
    close: Decimal


@dataclass(frozen=True, slots=True)
class BtcClose:
    day: str
    close: Decimal


@dataclass(frozen=True, slots=True)
class FilledMinute:
    """The exchange's own 1-minute candle, for a lost minute, live only. What
    comes from it stays provisional for good."""

    start: int
    high: Decimal
    low: Decimal
    close: Decimal
    quantity: Decimal
    taker_buy: Decimal


@dataclass(frozen=True, slots=True)
class Funding:
    at: int
    rate: Decimal
    mark: Decimal


Event = (
    Trade
    | Change
    | Picture
    | Gap
    | Clock
    | OrderRules
    | Candle4h
    | BtcClose
    | FilledMinute
    | Funding
)
