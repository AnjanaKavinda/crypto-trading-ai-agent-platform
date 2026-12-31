"""Order-flow paper record: entries, both stops, size, costs and ends.

``order-flow-paper-v1``, third issue, section 3 ("Entry, stop, target, time
limit"). Every signal is followed at four fixed delays with a close and a wide
stop. It is a model: no order exists, and the entry trade is a stand-in for a fill.

Nothing later than the entry trade is used for the entry, the stops or the size.
Money is exact; ``result_1_5x`` counts fees and slippage 1.5 times, funding once.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Any

from trading_platform_api.research.flow_paper_book import ASKS, BIDS, View
from trading_platform_api.research.flow_paper_events import (
    MINUTE,
    SECOND,
    Funding,
    OrderRules,
    Trade,
)
from trading_platform_api.research.flow_paper_rules import BUY, day_of, text

D = Decimal
DELAYS = (2, 30, 60, 120)
BY_HAND = 120
LONGEST_WAIT = 10 * SECOND
CLOSE, WIDE = "close", "wide"
FLOORS: Mapping[str, Decimal] = {CLOSE: D("0.008"), WIDE: D("0.016")}
FARTHEST = D("0.02")
TARGET = 2
HOLD = 12 * 60 * MINUTE
FEE = D("0.0005")
SLIPPAGE_FLOOR = D("0.0003")
STRESS = D("1.5")
BUDGET = D("5")
CAP = D("0.10")
HOUR = 60 * MINUTE
HIS_FIRST, HIS_LAST = 3 * HOUR, 17 * HOUR  # 08:30 to 22:30 in Colombo

# an entry's state
WAITING = "waiting"
ENTERED = "entered"
NO_PRICE = "no price"
MISSING = "missing data"
TOUCHED = "stop touched"
BEYOND = "back beyond the level"
TOO_FAR = "stop too far"
CLOSED_DAY = "closed day"
AFTER_END = "after the end"
# a stop's state
OPEN = "open"
OVER_CAP = "over the cap"
NOT_PRICED = "not priced"
TOO_SMALL = "too small"
UNRESOLVED = "unresolved"

PLAIN, MOVED = "plain", "moved"
STOP, TARGET_HIT, TIME = "stop", "target", "time"


def in_his_hours(at: int) -> bool:
    return HIS_FIRST <= at - day_of(at) < HIS_LAST


def moved_limit(limit: int) -> int:
    """His time limit: one outside his hours goes to the next 03:00 UTC."""
    if in_his_hours(limit):
        return limit
    morning = day_of(limit) + HIS_FIRST
    return morning if limit < morning else morning + 24 * HOUR


def outward(price: Decimal, tick: Decimal, down: bool) -> Decimal:
    rounding = ROUND_FLOOR if down else ROUND_CEILING
    return (price / tick).to_integral_value(rounding) * tick


def slippage_rate(
    view: View, side: str, size: Decimal, price: Decimal, taking: str
) -> Decimal | None:
    """What taking the whole size costs against ``price``, at least 3 bps; ``None``
    if the known book does not hold the size. ``side`` is that of the taker."""
    average = view.average_price(taking, size)
    if average is None:
        return None
    worse = average - price if side == BUY else price - average
    return max(SLIPPAGE_FLOOR, worse / price)


@dataclass(slots=True)
class Leg:
    """One stop of one entry. ``limits``: its time limits, the plain one and, for
    his hours only, the moved one."""

    kind: str
    state: str
    stop: Decimal
    target: Decimal
    size: Decimal = D(0)
    rate_in: Decimal | None = None
    rate_out: Decimal | None = None  # estimated from the book at the entry
    cost_ratio: Decimal | None = None
    planned_loss: Decimal | None = None


@dataclass(slots=True)
class Entry:
    signal: str
    side: str
    d: int
    delay: int
    due: int
    first_stop: Decimal
    beyond: Decimal | None
    state: str = WAITING
    price: Decimal | None = None
    at: int | None = None
    trade_id: int | None = None
    his_hours: bool = False
    same_trade: bool = False
    limit_at: int | None = None
    rules_day: str = ""
    legs: list[Leg] = field(default_factory=list)


@dataclass(slots=True)
class Hole:
    """Trades lost while a position was open: numbers after ``after`` and before
    ``before`` (``None``: not known yet)."""

    since: int
    until: int
    after: int
    before: int | None


@dataclass(slots=True)
class Position:
    signal: str
    side: str
    delay: int
    kind: str
    limit: str
    limit_at: int
    entry: Decimal
    entered_at: int
    entry_id: int
    stop: Decimal
    target: Decimal
    size: Decimal
    rate_in: Decimal
    rate_out: Decimal
    planned_loss: Decimal
    paid: Decimal = D(0)  # funding, positive when it was paid
    holes: list[Hole] = field(default_factory=list)


@dataclass(slots=True)
class Result:
    reason: str
    price: Decimal
    at: int
    trade_id: int
    assumed: bool
    gross: Decimal
    fees: Decimal
    slippage: Decimal
    funding: Decimal
    result_1x: Decimal
    result_1_5x: Decimal


# ---- the entry ---------------------------------------------------------------


def step_entry(entry: Entry, trade: Trade, view: View | str, rules: OrderRules) -> bool:
    """One trade at or after D for a waiting entry. True when it is decided."""
    if trade.at > entry.due + LONGEST_WAIT:
        entry.state = NO_PRICE
        return True
    buy = entry.side == BUY
    touches = (
        trade.price <= entry.first_stop if buy else trade.price >= entry.first_stop
    )
    if touches:
        entry.state = TOUCHED
        return True
    level = entry.beyond
    if level is not None and (trade.price < level if buy else trade.price > level):
        entry.state = BEYOND
        return True
    if trade.at < entry.due:
        return False
    _enter(entry, trade, view, rules)
    return True


def _enter(entry: Entry, trade: Trade, view: View | str, rules: OrderRules) -> None:
    price, buy = trade.price, entry.side == BUY
    entry.price, entry.at, entry.trade_id = price, trade.at, trade.id
    entry.limit_at = trade.at + HOLD
    entry.rules_day = rules.day
    entry.his_hours = (
        in_his_hours(entry.d)
        and in_his_hours(trade.at)
        and day_of(entry.d) == day_of(trade.at)
    )
    own = abs(price - entry.first_stop)
    if own > FARTHEST * price:
        entry.state = TOO_FAR
        return
    entry.state = ENTERED
    entry.same_trade = own >= FLOORS[WIDE] * price
    for kind, floor in FLOORS.items():
        away = price * (1 - floor if buy else 1 + floor)
        stop = min(entry.first_stop, away) if buy else max(entry.first_stop, away)
        stop = outward(stop, rules.tick, down=buy)
        distance = abs(price - stop)
        target = price + TARGET * distance * (1 if buy else -1)
        leg = Leg(kind, OPEN, stop, target)
        entry.legs.append(leg)
        if distance > FARTHEST * price:  # only by the rounding to a tick
            leg.state = TOO_FAR
        elif isinstance(view, str):
            leg.state = NOT_PRICED
        else:
            _size(leg, entry.side, price, view, rules)


def _size(leg: Leg, side: str, price: Decimal, view: View, rules: OrderRules) -> None:
    """The largest lot whose loss at the stop, with both fees and both slippages at
    1.5 times, fits the budget."""
    buy, distance = side == BUY, abs(price - leg.stop)
    into, out = (ASKS, BIDS) if buy else (BIDS, ASKS)
    other = "sell" if buy else BUY

    def rates(size: Decimal) -> tuple[Decimal, Decimal] | None:
        first = slippage_rate(view, side, size, price, into)
        last = slippage_rate(view, other, size, price, out)
        return None if first is None or last is None else (first, last)

    def loss(size: Decimal, rate: tuple[Decimal, Decimal]) -> Decimal:
        costs = price * (FEE + rate[0]) + leg.stop * (FEE + rate[1])
        return size * (distance + STRESS * costs)

    floor = SLIPPAGE_FLOOR, SLIPPAGE_FLOOR
    lots = int(BUDGET / loss(D(1), floor) / rules.lot)
    if lots * rules.lot < rules.smallest_quantity or lots == 0:
        leg.state = TOO_SMALL
        return
    if rates(lots * rules.lot) is None:
        leg.state = NOT_PRICED
        return
    low, high = 0, lots  # the loss grows with the size
    while low < high:
        half = (low + high + 1) // 2
        size = half * rules.lot
        rate = rates(size)
        if rate is not None and loss(size, rate) <= BUDGET:
            low = half
        else:
            high = half - 1
    size = low * rules.lot
    rate = rates(size) if low else None
    if rate is None or size < rules.smallest_quantity:
        leg.state = TOO_SMALL
        return
    leg.size, (leg.rate_in, leg.rate_out) = size, rate
    leg.planned_loss = loss(size, rate)
    leg.cost_ratio = (2 * FEE + rate[0] + rate[1]) / (distance / price)
    if size * price < rules.smallest_order:
        leg.state = TOO_SMALL
    elif leg.kind == WIDE and leg.cost_ratio > CAP:
        leg.state = OVER_CAP


def positions_of(entry: Entry) -> list[Position]:
    """The open legs. In his hours, at his delay, a time limit that falls in the
    night is followed a second time with the moved limit, for his accounts."""
    found = []
    for leg in entry.legs:
        if leg.state != OPEN:
            continue
        assert entry.price is not None and entry.at is not None
        assert entry.trade_id is not None and entry.limit_at is not None
        assert leg.rate_in is not None and leg.rate_out is not None
        assert leg.planned_loss is not None
        limits = {PLAIN: entry.limit_at}
        later = moved_limit(entry.limit_at)
        if entry.his_hours and entry.delay == BY_HAND and later != entry.limit_at:
            limits[MOVED] = later
        for name, limit_at in limits.items():
            found.append(
                Position(
                    entry.signal,
                    entry.side,
                    entry.delay,
                    leg.kind,
                    name,
                    limit_at,
                    entry.price,
                    entry.at,
                    entry.trade_id,
                    leg.stop,
                    leg.target,
                    leg.size,
                    leg.rate_in,
                    leg.rate_out,
                    leg.planned_loss,
                )
            )
    return found


# ---- the way to the end --------------------------------------------------------


def pay(position: Position, funding: Funding) -> Decimal | None:
    """A payment falls on what was held just before its time: a long pays a
    positive rate, a short receives it."""
    if position.entered_at >= funding.at:
        return None
    amount = position.size * funding.mark * funding.rate
    amount = amount if position.side == BUY else -amount
    position.paid += amount
    return amount


def ends(position: Position, trade: Trade) -> tuple[str, Decimal] | None:
    """The first trade at or through a level: a stop fills at that worse price, a
    target at the target. Both stand before the time limit on a tie."""
    price, buy = trade.price, position.side == BUY
    if price <= position.stop if buy else price >= position.stop:
        return STOP, price
    if price >= position.target if buy else price <= position.target:
        return TARGET_HIT, position.target
    if trade.at >= position.limit_at:
        return TIME, price
    return None


def value(
    position: Position,
    price: Decimal,
    view: View | str,
) -> tuple[Decimal, Decimal, Decimal, bool]:
    """Gross, fees, slippage at 1 time for an end at ``price``, and whether the
    end's slippage is assumed because no book was known."""
    buy = position.side == BUY
    gross = position.size * (price - position.entry) * (1 if buy else -1)
    rate = None
    if not isinstance(view, str):
        rate = slippage_rate(
            view,
            "sell" if buy else BUY,
            position.size,
            price,
            BIDS if buy else ASKS,
        )
    assumed = rate is None
    if rate is None:
        rate = max(position.rate_out, SLIPPAGE_FLOOR)
    fees = FEE * position.size * (position.entry + price)
    slippage = position.size * (position.entry * position.rate_in + price * rate)
    return gross, fees, slippage, assumed


def result(
    position: Position, reason: str, price: Decimal, trade: Trade, view: View | str
) -> Result:
    gross, fees, slippage, assumed = value(position, price, view)
    funding = -position.paid
    return Result(
        reason,
        price,
        trade.at,
        trade.id,
        assumed,
        gross,
        fees,
        slippage,
        funding,
        gross - fees - slippage + funding,
        gross - STRESS * (fees + slippage) + funding,
    )


def shown(result: Result, position: Position) -> dict[str, Any]:
    """An end as its fact gives it."""
    return {
        "reason": result.reason,
        "price": text(result.price),
        "trade_id": result.trade_id,
        "exit_cost_assumed": result.assumed,
        "gross": text(result.gross),
        "fees": text(result.fees),
        "slippage": text(result.slippage),
        "funding": text(result.funding),
        "result_1x": text(result.result_1x),
        "result_1_5x": text(result.result_1_5x),
        "planned_multiple": text(result.result_1_5x / position.planned_loss),
    }
