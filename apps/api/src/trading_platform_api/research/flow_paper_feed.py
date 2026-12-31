"""Order-flow paper record: two raw streams of one coin become one ordered list.

The live program and the daily check both use this, so that a difference between
them can only come from different messages. It takes the messages as the recorder
saves them (``conn`` and ``msg``) and gives the events of ``flow_paper_events``:

- in the order of the exchange's own time T; at the same T a trade stands before
  a change of the book;
- repeats dropped; a jump in the trade numbers or in the book's chain is a
  ``Gap``. Lost trades count from the last good trade on, so nobody decides across
  them unwarned; a broken book from the first change that shows it, because its last
  valid state counts for 5 seconds, as it does live;
- ``Clock`` at every whole minute, once nothing before it can still come.

An event is held back until the other stream has passed it. The live program does
not wait for ever: after ``patience_ms`` of the trades' time the book is given up
for that moment (it is then too old to count anyway). The daily check has the
whole file and waits without a limit.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Iterator, Mapping
from decimal import Decimal
from typing import Any

from trading_platform_api.research.flow_paper_events import (
    BOOK,
    MINUTE,
    TRADES,
    Change,
    Clock,
    Event,
    FilledMinute,
    Gap,
    Picture,
    Trade,
)

FIRST_TRADE = "NO_EARLIER_TRADE"
TRADE_JUMP = "TRADE_NUMBER_JUMP"
BOOK_JUMP = "BOOK_CHAIN_BROKEN"
BAD_MESSAGE = "MALFORMED_MESSAGE"
SILENT = 5_000


def _levels(rows: Any) -> tuple[tuple[str, str], ...]:
    return tuple((str(price), str(quantity)) for price, quantity in rows or ())


class Feed:
    def __init__(
        self,
        coin: str,
        *,
        patience_ms: int | None,
        resume: Mapping[str, int | None] | None = None,
    ) -> None:
        """``resume``: ``Engine.resume()``, so that what was lost in between is
        seen as a gap."""
        before = resume or {}
        self.coin = coin
        self.patience = patience_ms
        self.trade_id = before.get("trade_id")
        self.trade_at = before.get("trade_at")
        self.change_id = before.get("change_id")
        self.change_at = before.get("change_at")
        clock = before.get("clock")
        self.next_clock = None if clock is None else clock + MINUTE
        self.trades: deque[Trade | Gap] = deque()
        self.book: deque[Change | Picture | Gap] = deque()
        self.backwards = 0  # times that went back; the later time is used

    # ---- input -------------------------------------------------------------

    def message(self, conn: str, msg: Mapping[str, Any]) -> list[Event]:
        data = msg.get("data") if isinstance(msg, Mapping) else None
        if not isinstance(data, Mapping):
            return []
        try:
            if conn == "rest-snapshot":
                name = str(msg.get("stream", "")).split("@")[0].upper()
                if name == self.coin and "lastUpdateId" in data:
                    self._picture(data)
            elif data.get("s") != self.coin:
                return []
            elif conn == "usdm-market" and data.get("e") == "aggTrade":
                self._trade(data)
            elif conn == "usdm-public" and data.get("e") == "depthUpdate":
                self._change(data)
        except (KeyError, TypeError, ValueError, ArithmeticError):
            return []  # the next number shows the hole
        return list(self._ready(self._safe()))

    def _trade(self, data: Mapping[str, Any]) -> None:
        number, at = int(data["a"]), int(data["T"])
        trade_first, trade_last = int(data["f"]), int(data["l"])
        price, quantity = Decimal(str(data["p"])), Decimal(str(data["q"]))
        if not (price > 0 and quantity >= 0 and isinstance(data["m"], bool)):
            raise ValueError(BAD_MESSAGE)
        if self.trade_id is not None and number <= self.trade_id:
            return
        if self.trade_at is not None and at < self.trade_at:
            self.backwards += 1
            at = self.trade_at
        if self.trade_id is None or self.trade_at is None:
            self.trades.append(Gap(TRADES, at, at, FIRST_TRADE))
        elif number != self.trade_id + 1:
            self.trades.append(Gap(TRADES, self.trade_at, at, TRADE_JUMP))
        self.trades.append(
            Trade(number, trade_first, trade_last, price, quantity, at, data["m"])
        )
        self.trade_id, self.trade_at = number, at

    def _change(self, data: Mapping[str, Any]) -> None:
        final, at = int(data["u"]), int(data["T"])
        previous = int(data["pu"])
        change = Change(
            int(data["U"]), final, previous, at, _levels(data["b"]), _levels(data["a"])
        )
        if self.change_id is not None and final <= self.change_id:
            return
        if self.change_at is not None and at < self.change_at:
            self.backwards += 1
            change = Change(
                change.first,
                final,
                previous,
                self.change_at,
                change.bids,
                change.asks,
            )
        if (
            self.change_id is not None
            and self.change_at is not None
            and previous != self.change_id
        ):
            self.book.append(Gap(BOOK, self.change_at, change.at, BOOK_JUMP))
        self.book.append(change)
        self.change_id, self.change_at = final, change.at

    def _picture(self, data: Mapping[str, Any]) -> None:
        at = self.change_at
        if at is None:
            at = 0 if self.trade_at is None else self.trade_at
        self.book.append(
            Picture(
                int(data["lastUpdateId"]),
                at,
                _levels(data["bids"]),
                _levels(data["asks"]),
            )
        )

    # ---- output ------------------------------------------------------------

    def _safe(self) -> int | None:
        """Every event before this moment has been received (or given up)."""
        if self.trade_at is None:
            return None
        if self.patience is None:
            return (
                None if self.change_at is None else min(self.trade_at, self.change_at)
            )
        waited = self.trade_at - self.patience
        if self.change_at is None:
            return waited
        return min(self.trade_at, max(self.change_at, waited))

    def _ready(self, safe: int | None) -> Iterator[Event]:
        while safe is not None:
            queue = self._next()
            at = None if queue is None else _time(queue[0])
            if self.next_clock is None and at is not None and at > 0:
                self.next_clock = at - at % MINUTE + MINUTE
            clock = self.next_clock
            if clock is not None and clock <= safe and (at is None or at >= clock):
                yield Clock(clock)
                self.next_clock = clock + MINUTE
            elif queue is not None and at is not None and at < safe:
                yield queue.popleft()
            else:
                return

    def _next(self) -> deque[Any] | None:
        if not self.trades:
            return self.book or None
        if not self.book:
            return self.trades
        trade_first = _time(self.trades[0]) <= _time(self.book[0])
        return self.trades if trade_first else self.book

    def finish(self) -> list[Event]:
        """The files are at their end. A book that fell silent earlier no longer
        holds the trades back; what is not proven yet stays out and comes again
        with the next file."""
        if self.trade_at is None:
            return []
        self.patience = SILENT
        return list(self._ready(self._safe()))


def with_candles(
    events: Iterable[Event], candles: Mapping[int, FilledMinute]
) -> Iterator[Event]:
    """Held events with the exchange's 1-minute candles (by their start) put in
    front of the end of their minute. The engine takes a candle only for a minute
    it has lost, in place of the trades that did arrive in it, so nothing counts
    twice, and no change of the book is dropped. Live only."""
    for event in events:
        if isinstance(event, Clock) and event.at - MINUTE in candles:
            yield candles[event.at - MINUTE]
        yield event


def _time(event: Trade | Change | Picture | Gap) -> int:
    return event.at
