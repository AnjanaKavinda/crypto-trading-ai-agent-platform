"""SYNTHETIC market for the order-flow paper tests (#516). Every price, trade and
book here is invented; nothing was read from a real market."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from functools import cache
from typing import Any

from trading_platform_api.research.flow_paper_engine import Engine, Settings
from trading_platform_api.research.flow_paper_events import (
    DAY,
    FOUR_HOURS,
    MINUTE,
    BtcClose,
    Candle4h,
    Change,
    Clock,
    Event,
    Gap,
    OrderRules,
    Picture,
    Trade,
)

D = Decimal


def at(day: str, clock: str = "00:00") -> int:
    moment = datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=UTC)
    return int(moment.timestamp() * 1000)


START, END = at("2027-02-10"), at("2028-02-10")
LEAD = START - DAY
MID = D(90000)
RULES = OrderRules("2027-02-09", D("0.1"), D("0.001"), D("0.001"), D("100"))
LOW, HIGH = D(89900), D(90100)  # the lead-in day's extremes


def levels(best: Decimal, down: bool, quantity: str = "1") -> Any:
    """1,000 made-up levels, 0.5 USDT apart: 500 USDT, about 0.55%, a side."""
    step = D("-0.5") if down else D("0.5")
    return tuple((str(best + step * k), quantity) for k in range(1000))


class Market:
    """Gives one engine events in order and keeps every fact."""

    def __init__(self, engine: Engine, now: int, trade: int = 0, change: int = 0):
        self.engine, self.now = engine, now  # the start of the minute being built
        self.number, self.change_id = trade, change
        self.facts: list[dict[str, Any]] = []
        self.events: list[Event] = []

    def give(self, event: Event) -> None:
        self.events.append(event)
        self.facts += self.engine.take(event)

    def book(self, moment: int, mid: Decimal = MID, quantity: str = "1") -> None:
        """A whole new picture, joined at once."""
        first = self.change_id + 1
        self.change_id = first
        rows = ((str(mid - D("0.1")), quantity),)
        self.give(Change(first, first, first - 1, moment, rows, ()))
        bids, asks = (
            levels(mid - D("0.1"), True, quantity),
            levels(mid, False, quantity),
        )
        self.give(Picture(first, moment, bids, asks))

    def fresh(self, moment: int) -> None:
        """An empty change: the book is known to be the same at this moment."""
        self.change_id += 1
        self.give(
            Change(self.change_id, self.change_id, self.change_id - 1, moment, (), ())
        )

    def trade(
        self, second: float, price: Any, size: Any = "0.001", sell: bool = False
    ) -> None:
        self.number += 1
        n = self.number
        moment = self.now + int(second * 1000)
        self.give(Trade(n, n, n, D(price), D(size), moment, sell))

    def end(self) -> None:
        self.now += MINUTE
        self.give(Clock(self.now))

    def bar(
        self,
        high: Any,
        low: Any,
        close: Any,
        sell: Any = "1",
        buy: Any = "1",
        low_first: bool = False,
    ) -> None:
        """One minute: its high (bought), its low (sold), its close."""
        first, second = (5, 3) if low_first else (3, 5)
        for second_of in sorted((first, second)):
            if second_of == first:
                self.trade(first, high, buy)
            else:
                self.trade(second, low, sell, sell=True)
        self.trade(50, close, "0")
        self.fresh(self.now + 59_900)
        self.end()

    def calm(self, minutes: int, mid: Decimal = MID) -> None:
        for _ in range(minutes):
            volume = D(1) + D(self.now // MINUTE % 10) / 10
            self.bar(mid + 10, mid - 10, mid, volume, volume)

    def kind(self, kind: str) -> list[dict[str, Any]]:
        return [fact for fact in self.facts if fact["kind"] == kind]


@cache
def _lead(up: bool, coin: str) -> tuple[str, int, int]:
    engine = Engine(coin, Settings(START, END))
    market = Market(engine, LEAD - MINUTE)
    market.give(RULES)
    count = 900
    for k in range(count):
        # level for long, then 10% up (down) at once, ten candles before the lead-in
        early = D("0.90") if up else D("1.10")
        price = MID * (early if k < count - 10 else 1)
        market.give(
            Candle4h(LEAD - (count - k) * FOUR_HOURS, price + 5, price - 5, price)
        )
    for k in range(40, 0, -1):
        day = datetime.fromtimestamp((LEAD - k * DAY) / 1000, UTC).strftime("%Y-%m-%d")
        market.give(BtcClose(day, MID - k if up else MID + k))
    market.give(Gap("trades", LEAD - MINUTE, LEAD - MINUTE, "NO_EARLIER_TRADE"))
    market.book(LEAD - MINUTE)
    market.calm(601)
    market.bar(HIGH, LOW, MID)
    market.calm(839)
    assert market.now == START and not market.facts
    return engine.save(), market.number, market.change_id


def market(up: bool = True, coin: str = "BTCUSDT") -> Market:
    """At the record's first midnight, with one whole lead-in day behind it."""
    saved, number, change = _lead(up, coin)
    found = Market(Engine.load(saved), START, number, change)
    found.give(BtcClose("2027-02-09", MID))
    return found


# ---- a made-up recorder ------------------------------------------------------------


def raw(event: Any, coin: str = "BTCUSDT") -> tuple[str, dict[str, Any]]:
    """An event as the recorder saves it."""
    low = coin.lower()
    if isinstance(event, Trade):
        data: dict[str, Any] = {
            "e": "aggTrade",
            "s": coin,
            "a": event.id,
            "f": event.first,
            "l": event.last,
            "p": str(event.price),
            "q": str(event.quantity),
            "T": event.at,
            "m": event.buyer_rested,
        }
        return "usdm-market", {"stream": f"{low}@aggTrade", "data": data}
    if isinstance(event, Change):
        data = {
            "e": "depthUpdate",
            "s": coin,
            "U": event.first,
            "u": event.final,
            "pu": event.previous,
            "T": event.at,
            "E": event.at + 3,
            "b": [list(row) for row in event.bids],
            "a": [list(row) for row in event.asks],
        }
        return "usdm-public", {"stream": f"{low}@depth@100ms", "data": data}
    data = {
        "lastUpdateId": event.last_id,
        "bids": [list(row) for row in event.bids],
        "asks": [list(row) for row in event.asks],
    }
    return "rest-snapshot", {"stream": f"{low}@depthSnapshot", "data": data}
