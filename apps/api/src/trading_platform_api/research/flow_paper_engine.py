"""Order-flow paper record: the engine for one coin.

``take`` is given one event at a time, in order, and answers with facts: plain
data, ready for JSON. It never sees a later event, reads no clock and no file, so
the live program and the daily check get the same facts from the same events. An
event out of order is refused, not repaired.

``save`` and ``load`` carry everything over a restart or a day's end, also in the
middle of a pattern. The live program has no accounts; they belong to the daily check.
"""

from __future__ import annotations

import dataclasses
import json
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from trading_platform_api.research import flow_paper_rules as rules
from trading_platform_api.research import flow_paper_trades as trades
from trading_platform_api.research.flow_paper_book import ASKS, BIDS, LiveBook, View
from trading_platform_api.research.flow_paper_events import (
    BOOK,
    COINS,
    DAY,
    FOUR_HOURS,
    MINUTE,
    SECOND,
    TRADES,
    BtcClose,
    Candle4h,
    Change,
    Clock,
    Event,
    FilledMinute,
    Funding,
    Gap,
    OrderRules,
    Picture,
    Trade,
)
from trading_platform_api.research.flow_paper_rules import text
from trading_platform_api.research.intraday_futures import Ema

D = Decimal
FORMAT = "order-flow-paper-v1-engine-1"
LEAD_CANDLES = 900  # 150 days
BTC_CLOSES = 29

Fact = dict[str, Any]
Look = Callable[[int, str, "View | str"], None]


class OrderError(ValueError):
    """The events were not given in the agreed order, or something is missing."""


@dataclass(frozen=True, slots=True)
class Settings:
    """``start`` and ``end`` of the record (UTC midnights, end not included) and
    the days, by their first moment, on which no pattern may stand besides the
    first of each month. ``rehearsal``: counts only, no side, no price, no trade.
    ``with_of3``: false if the band check failed; then OF3 and its twin do not start.
    The end is a midnight too, unless the owner stops the record earlier."""

    start: int
    end: int
    closed: tuple[int, ...] = ()
    rehearsal: bool = False
    with_of3: bool = True

    def __post_init__(self) -> None:
        if any(at % DAY for at in (self.start, *self.closed)):
            raise ValueError("start and closed days are UTC midnights")
        if self.start >= self.end:
            raise ValueError("the end is not after the start")


class Engine:
    def __init__(self, coin: str, settings: Settings) -> None:
        if coin not in COINS:
            raise ValueError(f"{coin} is not in this record")
        self.coin, self.settings = coin, settings
        self.rules = rules.Rules(
            coin, settings.start, settings.end, settings.closed, settings.with_of3
        )
        self.book = LiveBook()
        self.order_rules: OrderRules | None = None
        self.clock: int | None = None
        self.last_trade: Trade | None = None
        self.change_id: int | None = None
        self.now = rules.Minute(-1, rules.QUIET)  # the one being built
        self.fill: FilledMinute | None = None
        self.bad_until = -1
        self.waiting: list[trades.Entry] = []
        self.positions: list[trades.Position] = []
        self.look: Look | None = None  # shown each book state used; not saved

    # ---- input -------------------------------------------------------------

    def take(self, event: Event) -> list[Fact]:
        match event:
            case Trade():
                return self._trade(event)
            case Change():
                self.book.change(event)
                self.change_id = event.final
            case Picture():
                self.book.picture(event)
            case Gap():
                return self._gap(event)
            case Clock():
                return self._clock(event.at)
            case FilledMinute():
                self.fill = event
            case OrderRules():
                self.order_rules = event
            case Candle4h():
                self._public_candle(event)
            case BtcClose():
                self.rules.btc_close(event.day, event.close)
            case Funding():
                return self._funding(event)
        return []

    def _public_candle(self, event: Candle4h) -> None:
        """One whose end is still to come here waits for it, so that no minute
        before its end sees it; it counts only if our own is not whole."""
        candle = rules.Candle(
            event.start, event.high, event.low, event.close, public=True
        )
        if self.clock is not None and event.start + FOUR_HOURS > self.clock:
            self.rules.spare[event.start] = candle
        else:
            self.rules.candles.offer(candle)

    def _trade(self, trade: Trade) -> list[Fact]:
        last, clock = self.last_trade, self.clock
        if last is not None and (trade.id <= last.id or trade.at < last.at):
            raise OrderError(f"trade {trade.id} stands behind {last.id}")
        if clock is not None and not clock <= trade.at < clock + MINUTE:
            raise OrderError(f"trade {trade.id} is not in the minute of {clock}")
        self.last_trade = trade
        self._count(trade)
        for position in self.positions:
            for hole in position.holes:
                if hole.before is None:
                    hole.before = trade.id
        found = self._ends(trade) if self.positions else []
        return found + (self._entries(trade) if self.waiting else [])

    def _count(self, trade: Trade) -> None:
        now, price = self.now, trade.price
        if now.high is None or now.low is None:
            now.high = now.low = price
            now.buying = now.selling = D(0)
            now.state = rules.TRADED
        else:
            now.high, now.low = max(now.high, price), min(now.low, price)
        now.close = price
        assert now.buying is not None and now.selling is not None
        if trade.buyer_rested:
            now.selling += trade.quantity
        else:
            now.buying += trade.quantity

    def _gap(self, gap: Gap) -> list[Fact]:
        if gap.stream == BOOK:
            self.book.broken()
            return []
        if gap.stream != TRADES:
            raise OrderError(f"unknown stream {gap.stream}")
        self.bad_until = max(self.bad_until, gap.until)
        found: list[Fact] = []
        for entry in self.waiting:
            entry.state = trades.MISSING
            found.append(self._entry_fact(entry, gap.since))
        self.waiting.clear()
        after = -1 if self.last_trade is None else self.last_trade.id
        for position in self.positions:
            position.holes.append(trades.Hole(gap.since, gap.until, after, None))
            found.append(
                self._fact("unresolved", gap.since, position)
                | {"since": gap.since, "until": gap.until, "after": after}
            )
        return found

    def _clock(self, at: int) -> list[Fact]:
        if at % MINUTE or (self.clock is not None and at != self.clock + MINUTE):
            raise OrderError(f"the clock goes from {self.clock} to {at}")
        if self.order_rules is None:
            raise OrderError("no order rules were given before the first minute")
        minute = self._finished(at - MINUTE, self.clock is None)
        self.clock = at
        self.now, self.fill = rules.Minute(at, rules.QUIET), None
        view = self.book.before(at)
        if isinstance(view, View):
            minute.bids, minute.asks = view.band(BIDS), view.band(ASKS)
            if minute.bids is None or minute.asks is None:
                minute.book = "BAND_BEYOND_THE_KNOWN_RANGE"
        else:
            minute.book = view
        found: list[Fact] = []
        for one in self.rules.minute(minute, self.order_rules.tick):
            if isinstance(one, rules.Lost):
                found.append(self._lost_fact(one))
                continue
            found += self._signal(one, view)
        return found

    def _finished(self, start: int, first: bool) -> rules.Minute:
        minute = self.now
        minute.start = start
        if first or start <= self.bad_until:
            fill = self.fill
            if fill is None or fill.start != start:
                return rules.Minute(start, rules.LOST)
            if fill.quantity > 0:
                selling = fill.quantity - fill.taker_buy
                return rules.Minute(
                    start,
                    rules.TRADED,
                    fill.high,
                    fill.low,
                    fill.close,
                    fill.taker_buy,
                    selling,
                    filled=True,
                )
            minute = rules.Minute(start, rules.QUIET, filled=True)
        elif (
            minute.state == rules.QUIET
            and self.fill is not None
            and self.fill.start == start
            and self.fill.quantity > 0
        ):
            raise OrderError(f"the minute {start} had trades and no gap was given")
        if minute.state == rules.QUIET:
            minute.buying = minute.selling = D(0)
            minute.close = self.rules.last_close()
        return minute

    # ---- signals and entries -----------------------------------------------

    def _signal(self, signal: rules.Signal, view: View | str) -> list[Fact]:
        name = f"{signal.strategy}-{self.coin}-{signal.side}-"
        name += rules.minute_name(signal.d)
        fact = self._signal_fact(signal, name)
        if self.settings.rehearsal:
            return [_without_direction(fact, signal.side)]
        if self.look is not None:
            self.look(signal.d, name, view)
        found = [fact]
        for delay in trades.DELAYS:
            entry = trades.Entry(
                name,
                signal.side,
                signal.d,
                delay,
                signal.d + delay * SECOND,
                signal.first_stop,
                signal.beyond,
            )
            shut = self._shut(entry.due)
            if not shut and self.bad_until >= signal.d:
                shut = trades.MISSING  # trades were lost across D
            if shut:
                entry.state = shut
                found.append(self._entry_fact(entry, signal.d))
            else:
                self.waiting.append(entry)
        return found

    def _shut(self, at: int) -> str:
        if at >= self.settings.end:
            return trades.AFTER_END
        return trades.CLOSED_DAY if self.rules.is_closed(at) else ""

    def _entries(self, trade: Trade) -> list[Fact]:
        assert self.order_rules is not None
        found: list[Fact] = []
        shut = self._shut(trade.at)
        view = self.book.before(trade.at)
        for entry in list(self.waiting):
            if shut:
                entry.state = shut
            elif not trades.step_entry(entry, trade, view, self.order_rules):
                continue
            self.waiting.remove(entry)
            self.positions += trades.positions_of(entry)
            found.append(self._entry_fact(entry, trade.at))
            if self.look is not None:
                self.look(trade.at, f"{entry.signal} entry {entry.delay}", view)
        return found

    # ---- ends and payments ---------------------------------------------------

    def _ends(self, trade: Trade) -> list[Fact]:
        found, kept = [], []
        view: View | str | None = None
        for position in self.positions:
            end = trades.ends(position, trade)
            if end is None:
                kept.append(position)
                continue
            if view is None:
                view = self.book.before(trade.at)
                if self.look is not None:
                    self.look(trade.at, f"{position.signal} end", view)
            result = trades.result(position, *end, trade, view)
            fact = self._fact(
                "exit_if_repaired" if position.holes else "exit", trade.at, position
            )
            fact |= trades.shown(result, position)
            if position.holes:
                fact["holes"] = [dataclasses.asdict(hole) for hole in position.holes]
            found.append(fact)
        self.positions = kept
        return found

    def _funding(self, funding: Funding) -> list[Fact]:
        """Given at its time, before any trade at or after it."""
        found = []
        for position in self.positions:
            amount = trades.pay(position, funding)
            if amount is not None:
                fact = self._fact("payment", funding.at, position)
                found.append(fact | {"amount": text(-amount)})
        return found

    # ---- what comes out --------------------------------------------------------

    def _fact(self, kind: str, at: int, position: trades.Position) -> Fact:
        return {
            "kind": kind,
            "coin": self.coin,
            "at": at,
            "id": position.signal,
            "delay": position.delay,
            "stop_kind": position.kind,
            "limit": position.limit,
        }

    def _lost_fact(self, lost: rules.Lost) -> Fact:
        fact: Fact = {
            "kind": "lost",
            "coin": self.coin,
            "at": lost.d,
            "strategy": lost.strategy,
            "side": lost.side,
            "event": lost.event,
            "reason": lost.reason,
        }
        if self.settings.rehearsal:
            fact["event"] = fact["event"].replace(f"-{lost.side}-", "-")
            del fact["side"]
        return fact

    def _signal_fact(self, signal: rules.Signal, name: str) -> Fact:
        return {
            "kind": "signal",
            "coin": self.coin,
            "at": signal.d,
            "id": name,
            "event": signal.event,
            "strategy": signal.strategy,
            "side": signal.side,
            "d": signal.d,
            "flag": signal.flag,
            "parts": [
                {
                    "name": part.name,
                    "state": part.state,
                    "value": text(part.value),
                    "limit": text(part.limit),
                    "known": part.known,
                    "needed": part.needed,
                    "reason": part.reason,
                }
                for part in signal.parts
            ],
            "first_stop": text(signal.first_stop),
            "pattern": signal.pattern,
            "volume": [
                {
                    "minute": one.minute,
                    "total": text(one.total),
                    "share_at_or_below": None
                    if one.share_at_or_below is None
                    else str(round(one.share_at_or_below, 4)),
                }
                for one in signal.volume
            ],
            "trend_4h": signal.trend_4h,
            "btc_28d": signal.btc_28d,
            "his_hours": trades.in_his_hours(signal.d),
            "provisional": signal.provisional,
        }

    def _entry_fact(self, entry: trades.Entry, at: int) -> Fact:
        return {
            "kind": "entry",
            "coin": self.coin,
            "at": at,
            "id": entry.signal,
            "delay": entry.delay,
            "due": entry.due,
            "state": entry.state,
            "price": text(entry.price),
            "entered_at": entry.at,
            "trade_id": entry.trade_id,
            "his_hours": entry.his_hours,
            "same_trade": entry.same_trade,
            "order_rules_of": entry.rules_day,
            "stops": {
                leg.kind: {
                    "state": leg.state,
                    "stop": text(leg.stop),
                    "target": text(leg.target),
                    "size": text(leg.size),
                    "limit_at": entry.limit_at,
                    "slippage_in": text(leg.rate_in),
                    "slippage_out_estimate": text(leg.rate_out),
                    "cost_ratio": text(leg.cost_ratio),
                    "planned_loss": text(leg.planned_loss),
                }
                for leg in entry.legs
            },
        }

    def open_trades(self) -> list[Fact]:
        """Live values, all "about". No price as a figure. Changes nothing."""
        found: list[Fact] = [
            {
                "id": entry.signal,
                "delay": entry.delay,
                "state": trades.WAITING,
                "due": entry.due,
            }
            for entry in self.waiting
        ]
        last = self.last_trade
        if last is None:
            return found
        now = max(last.at, self.book.at or 0) + 1
        view = self.book.before(now) if self.positions else ""
        for position in self.positions:
            if position.limit != trades.PLAIN:
                continue
            row: Fact = {
                "id": position.signal,
                "delay": position.delay,
                "stop_kind": position.kind,
                "state": trades.UNRESOLVED if position.holes else trades.OPEN,
                "price_at": last.at,
                "stop": text(position.stop),
                "target": text(position.target),
                "limit_at": position.limit_at,
                "about_1x": None,
                "about_1_5x": None,
                "place": None,  # between the stop, 0, and the target, 1
            }
            if not position.holes:
                gross, fees, slippage, _ = trades.value(position, last.price, view)
                costs = fees + slippage
                row["about_1x"] = text(gross - costs - position.paid)
                stressed = gross - trades.STRESS * costs - position.paid
                row["about_1_5x"] = text(stressed)
                way = (last.price - position.stop) / (position.target - position.stop)
                row["place"] = str(round(min(max(way, D(0)), D(1)), 2))
            found.append(row)
        return found

    def wanted(self, now: int) -> dict[str, Any]:
        """What must be filled in after a start at ``now``, from public candles."""
        since = min(now - now % DAY - DAY, now - now % MINUTE - rules.KEPT * MINUTE)
        since -= since % FOUR_HOURS  # so that every 4h candle after it is whole
        if self.clock is not None:
            since = max(since, self.clock)
        candles = self.rules.candles
        four = since - since % FOUR_HOURS
        if candles.next is None:
            starts = [four - k * FOUR_HOURS for k in range(LEAD_CANDLES, 0, -1)]
        else:
            starts = candles.missing(since)
        days = [now - now % DAY - k * DAY for k in range(BTC_CLOSES, 0, -1)]
        names = [rules.day_name(day) for day in days]
        return {
            "minutes_from": since,
            "minutes_to": now - now % MINUTE,
            "candles_4h": starts,
            "btc_closes": [name for name in names if name not in self.rules.btc],
        }

    def resume(self) -> dict[str, int | None]:
        """For ``Feed``: where the streams stood."""
        last = self.last_trade
        return {
            "trade_id": None if last is None else last.id,
            "trade_at": None if last is None else last.at,
            "change_id": self.change_id,
            "change_at": self.book.at,
            "clock": self.clock,
        }

    # ---- saving --------------------------------------------------------------

    def save(self) -> str:
        r = self.rules
        body = {
            "format": FORMAT,
            "coin": self.coin,
            "settings": _pack(self.settings),
            "book": self.book.save(),
            "engine": {name: _pack(getattr(self, name)) for name in _ENGINE},
            "rules": {name: _pack(getattr(r, name)) for name in _RULES},
        }
        return json.dumps(body, separators=(",", ":"), sort_keys=True)

    @classmethod
    def load(cls, saved: str) -> Engine:
        body = json.loads(saved)
        if body.get("format") != FORMAT:
            raise ValueError("this is not a saved state of this engine")
        engine = cls(body["coin"], _unpack(body["settings"]))
        engine.book = LiveBook.load(body["book"])
        for name in _ENGINE:
            setattr(engine, name, _unpack(body["engine"][name]))
        for name in _RULES:
            setattr(engine.rules, name, _unpack(body["rules"][name]))
        engine.rules.minutes = deque(engine.rules.minutes, maxlen=rules.KEPT)
        candles = engine.rules.candles
        candles.last = deque(candles.last, maxlen=rules.SWING)
        return engine


def _without_direction(fact: Fact, side: str) -> Fact:
    """The rehearsal shows counts only: how often, never which way."""
    kept = {
        name: fact[name]
        for name in ("kind", "coin", "at", "strategy", "d", "flag", "his_hours")
    }
    kept["id"] = fact["id"].replace(f"-{side}-", "-")
    kept["event"] = fact["event"].replace(f"-{side}-", "-")
    kept["provisional"] = fact["provisional"]
    kept["parts"] = [
        {name: part[name] for name in ("name", "state", "reason")}
        for part in fact["parts"]
    ]
    return kept


_ENGINE = (
    "order_rules",
    "clock",
    "last_trade",
    "change_id",
    "now",
    "fill",
    "bad_until",
    "waiting",
    "positions",
)
_RULES = (
    "minutes",
    "today",
    "yesterday",
    "breached",
    "hidden",
    "breaks",
    "tests",
    "rest_until",
    "candles",
    "candle",
    "candle_minutes",
    "spare",
    "btc",
    "last_filled",
)
_KNOWN: dict[str, Any] = {
    one.__name__: one
    for one in (
        Settings,
        OrderRules,
        Trade,
        FilledMinute,
        rules.Minute,
        rules.Break,
        rules.Test,
        rules.Part,
        rules.Volume,
        rules.Candle,
        rules.Candles,
        rules.DayRange,
        trades.Entry,
        trades.Leg,
        trades.Position,
        trades.Hole,
    )
}


def _pack(value: Any) -> Any:
    if isinstance(value, Decimal):
        return {"d": str(value)}
    if isinstance(value, Ema):
        parts = [value.period, value.count, value.total, value.value]
        return {"ema": [_pack(one) for one in parts]}
    if dataclasses.is_dataclass(value):
        fields = [_pack(getattr(value, f.name)) for f in dataclasses.fields(value)]
        return {"c": type(value).__name__, "f": fields}
    if isinstance(value, Mapping):
        return {"m": [[_pack(k), _pack(v)] for k, v in value.items()]}
    if isinstance(value, list | tuple | deque):
        return [_pack(one) for one in value]
    return value


def _unpack(value: Any) -> Any:
    if isinstance(value, list):
        return [_unpack(one) for one in value]
    if not isinstance(value, dict):
        return value
    if "d" in value:
        return D(value["d"])
    if "m" in value:
        return {_unpack(k): _unpack(v) for k, v in value["m"]}
    if "ema" in value:
        period, count, total, last = (_unpack(one) for one in value["ema"])
        ema = Ema(period)
        ema.count, ema.total, ema.value = count, total, last
        return ema
    fields = [_unpack(one) for one in value["f"]]
    if value["c"] == "Settings":
        fields[2] = tuple(fields[2])
    return _KNOWN[value["c"]](*fields)
