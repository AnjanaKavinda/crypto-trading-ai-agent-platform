"""One coin's messages, each once and in the exchange's own number order.

The live program opens a new connection before the old one goes, so messages come twice
and a little out of step. Here they are put together: repeats are dropped, and a message
that does not follow the last one waits up to ``SETTLE_MS`` for the missing one. After
that it is handed on as it is. Nothing is filled in and nothing is judged here: the rule
code's own feed, the same one the daily check uses, finds and names every hole.

The book's sequence is followed with the recorder's ``DepthSequencer`` only to know when
a new picture has to be asked for.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from trading_platform_api.recorder.sequencer import AWAITING_SNAPSHOT, DepthSequencer

SETTLE_MS = 1_000
TRADES, BOOK = "trades", "book"
# The recorder's names for where a message came from.
CONN = {TRADES: "usdm-market", BOOK: "usdm-public"}
PICTURE = "rest-snapshot"

Message = tuple[str, dict[str, Any]]


class Merger:
    def __init__(self, coin: str) -> None:
        self.coin = coin
        self.sequence = DepthSequencer("usdm")
        self.known_range: tuple[Decimal, Decimal] | None = None
        self.last_price: Decimal | None = None
        self.unreadable = 0
        self._last: dict[str, int | None] = {TRADES: None, BOOK: None}
        self._held: dict[str, dict[int, tuple[int, dict[str, Any]]]] = {
            TRADES: {},
            BOOK: {},
        }

    @property
    def needs_picture(self) -> bool:
        return self.sequence.status == AWAITING_SNAPSHOT

    def message(self, stream: str, msg: dict[str, Any], received: int) -> list[Message]:
        """What can be handed on now."""
        data = msg["data"]
        try:
            number = self._number(stream, data)
        except (KeyError, TypeError, ValueError, InvalidOperation):
            self.unreadable += 1  # its number is missing now, so the hole is seen
            return []
        if number is None:
            return []
        last = self._last[stream]
        if last is not None and number <= last:
            return []  # the same again
        self._held[stream].setdefault(number, (received, msg))
        return self._follow(stream)

    @staticmethod
    def _number(stream: str, data: dict[str, Any]) -> int | None:
        if stream == TRADES and data.get("e") == "aggTrade":
            price, quantity = Decimal(str(data["p"])), Decimal(str(data["q"]))
            if not (price.is_finite() and quantity.is_finite()):
                raise ValueError("not a number")
            if price <= 0 or quantity <= 0 or type(data["m"]) is not bool:
                raise ValueError("not a trade")
            int(data["T"]), int(data["f"]), int(data["l"])
            return int(data["a"])
        if stream == BOOK and data.get("e") == "depthUpdate":
            int(data["U"]), int(data["pu"]), int(data["T"])
            for price_text, quantity_text in (*data["b"], *data["a"]):
                price, quantity = Decimal(price_text), Decimal(quantity_text)
                if not (price.is_finite() and quantity.is_finite()) or quantity < 0:
                    raise ValueError("not a level")
            return int(data["u"])
        return None

    def _follow(self, stream: str, give_up: bool = False) -> list[Message]:
        held, found = self._held[stream], []
        while held:
            number = min(held)
            data = held[number][1]["data"]
            before = number - 1 if stream == TRADES else int(data["pu"])
            last = self._last[stream]
            if last is not None and before != last and not give_up:
                break
            give_up = False  # one hole at a time
            _, msg = held.pop(number)
            self._last[stream] = number
            found.append((CONN[stream], msg))
            if stream == TRADES:
                self.last_price = Decimal(str(data["p"]))
            else:
                self.sequence.on_event(int(data["U"]), number, int(data["pu"]))
        return found

    def poll(self, now: int) -> list[Message]:
        """Hands on what has waited long enough for a missing one before it."""
        found: list[Message] = []
        for stream, held in self._held.items():
            while held and held[min(held)][0] <= now - SETTLE_MS:
                found += self._follow(stream, give_up=True)
        return found

    def disconnected(self, stream: str) -> None:
        if stream == BOOK:
            self.sequence.reset()

    def picture(self, body: dict[str, Any]) -> list[Message]:
        """A start picture as the exchange gave it. A running book keeps running."""
        number = int(body["lastUpdateId"])
        low = Decimal(str(body["bids"][-1][0]))
        high = Decimal(str(body["asks"][-1][0]))
        if not (low.is_finite() and high.is_finite() and 0 < low < high):
            raise ValueError("not a book")
        if self.needs_picture:
            self.sequence.apply_snapshot(number)
        if not self.needs_picture:
            self.known_range = (low, high)
        stream = f"{self.coin.lower()}@depthSnapshot"
        return [(PICTURE, {"stream": stream, "data": body})]
