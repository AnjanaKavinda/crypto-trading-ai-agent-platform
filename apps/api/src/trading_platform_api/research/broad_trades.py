"""`broad-signal-study-v1`, section 3: from candles to signals to trades.

One method for every signal. The readings of the text are in ``READINGS``
(``broad_study``). Money is ``Decimal``; a trade's results are shares of its own
size. Prices inside this module are whole numbers of 10^-8, so no price is rounded.
"""

from __future__ import annotations

import heapq
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from trading_platform_api.research.broad_data import (
    DAY_MS,
    PRICE_DIGITS,
    QUARTER,
    Candle,
    Market,
    Tape,
)
from trading_platform_api.research.broad_files import SCREEN_END, ms
from trading_platform_api.research.broad_library import (
    FUNDING,
    OWN,
    Enter,
    Leave,
    ManyCoins,
    Signal,
    clock,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.intraday_futures import MAJORS, WilderAtr
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
SCREEN_START = ms("2020-07-01")
ENTRY_DELAY = QUARTER  # 15 minutes after the candle that gave the signal
FEE = D("0.0005")
SLIPPAGE_MAJORS, SLIPPAGE_OTHERS = D("0.0003"), D("0.0005")
STRESS = D("1.5")  # on fee and slippage; funding is what it was
STOP_ATR, ATR_PERIOD = D("1.5"), 14
HALF = D("0.5")
OWNER_FROM, OWNER_TO = 3 * HOUR_MS, 17 * HOUR_MS  # 08:30 to 22:30 Colombo, in UTC


def cost_a_side(coin: str) -> Decimal:
    return FEE + (SLIPPAGE_MAJORS if coin in MAJORS else SLIPPAGE_OTHERS)


def in_owner_hours(now: int) -> bool:
    return OWNER_FROM <= now % DAY_MS <= OWNER_TO


# ---- signals ------------------------------------------------------------------------


@dataclass
class Said:
    """What one signal said on one timeframe, in order of time."""

    enters: list[tuple[int, Enter]] = field(default_factory=list)
    leaves: dict[tuple[str, int], list[int]] = field(
        default_factory=lambda: defaultdict(list)
    )


def _closes(
    market: Market, timeframe: str
) -> Iterator[tuple[int, Mapping[str, Candle]]]:
    """Every moment at which a candle becomes complete, with the coins that have it."""
    tapes = [data.tapes[timeframe] for data in market.coins.values()]
    tapes = [tape for tape in tapes if len(tape)]
    if not tapes:
        return
    step = tapes[0].step
    first = min(tape.first for tape in tapes)
    for at in range(first, max(tape.time(len(tape)) for tape in tapes), step):
        found = {}
        for tape in tapes:
            index = tape.index(at)
            if tape.held(index):
                found[tape.coin] = tape.candle(index)
        if found:
            yield at + step, found


def counts_from(market: Market, signal: Signal, timeframe: str) -> dict[str, int]:
    """From when each coin counts for a signal: its files have begun, every input of
    the formula is warm, and the 1h ATR of the standard stop exists."""
    found = {}
    for coin, data in market.coins.items():
        times = [SCREEN_START - ENTRY_DELAY]
        needs = [("1h", ATR_PERIOD + 1), *signal.warm_up.items()]
        for name, count in needs:
            if name == FUNDING:
                settled = data.funding[count - 1 : count]
                times.append(settled[0][0] if settled else SCREEN_END)
                continue
            tape = data.tapes[clock(timeframe) if name == OWN else name]
            times.append(tape.first + count * tape.step if len(tape) else SCREEN_END)
        found[coin] = max(times)
    return found


def _settlements(market: Market) -> list[tuple[int, dict[str, Decimal]]]:
    found: dict[int, dict[str, Decimal]] = defaultdict(dict)
    for coin, data in market.coins.items():
        for at, rate in data.funding:
            found[at][coin] = rate
    return sorted(found.items())


def listen(
    market: Market, signals: Sequence[Signal], timeframe: str
) -> dict[str, Said]:
    """Run the signals of one timeframe through the candles, once, in order.

    A formula is handed a candle only when it is complete, and hears of its other
    timeframes and of funding up to that moment first."""
    coins, ticks = tuple(market.coins), clock(timeframe)
    chosen = [signal for signal in signals if timeframe in signal.timeframes]
    counts = {one.code: counts_from(market, one, timeframe) for one in chosen}
    running: list[tuple[Signal, ManyCoins, Said]] = [
        (signal, signal.start(coins, timeframe), Said()) for signal in chosen
    ]
    others = sorted({name for signal in chosen for name in signal.also})
    streams = {name: _closes(market, name) for name in others}
    waiting = {name: next(stream, None) for name, stream in streams.items()}
    settled, place = _settlements(market), 0
    for now, candles in _closes(market, ticks):
        while place < len(settled) and settled[place][0] <= now:
            for _, formula, _ in running:
                formula.funding(*settled[place])
            place += 1
        while due := [
            (item[0], name) for name, item in waiting.items() if item and item[0] <= now
        ]:
            _, name = min(due)
            item = waiting[name]
            assert item is not None
            for signal, formula, _ in running:
                if name in signal.also:
                    formula.also(name, item[1])
            waiting[name] = next(streams[name], None)
        for signal, formula, said in running:
            for say in formula.moment(now, candles) or ():
                if say.coin not in market.coins or say.side not in (1, -1):
                    raise ReadOnlyError(f"BAD_SIGNAL: {signal.code} {say}")
                if isinstance(say, Leave):
                    said.leaves[say.coin, say.side].append(now)
                elif say.hedge is not None and (
                    say.hedge not in market.coins or say.hedge == say.coin
                ):
                    raise ReadOnlyError(f"BAD_SIGNAL: {signal.code} {say}")
                elif now >= counts[signal.code][say.coin]:
                    said.enters.append((now, say))
    return {signal.code: said for signal, _, said in running}


# ---- trades -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Trade:
    coin: str
    side: int
    now: int  # when the signal's candle was complete
    entry: int
    out: int  # the open of the candle in which it ended
    free: int  # from here the coin may be traded again
    why: str
    gross: Decimal  # price result, before any cost
    cost_in: Decimal  # at 1x, fee and slippage
    cost_out: Decimal
    funding: Decimal  # minus: paid
    risk: Decimal  # the distance to the stop
    # Price result and funding at each day's end while it was open.
    marks: tuple[Decimal, ...]
    small: bool | None = None  # too small for a small account; None: not known
    # What the market gave in its place (``broad_market``); set once, by ``Bench``.
    market: Decimal = field(default=D(0), compare=False)
    # Asked for many times, so reckoned once.
    net_1x: Decimal = field(init=False)
    net_stress: Decimal = field(init=False)
    cost_share: Decimal = field(init=False)

    def __post_init__(self) -> None:
        costs = self.cost_in + self.cost_out
        won = self.gross + self.funding
        object.__setattr__(self, "net_1x", won - costs)
        object.__setattr__(self, "net_stress", won - STRESS * costs)
        # Of the risk, at 1x: the platform's own cost cap is reckoned so.
        object.__setattr__(self, "cost_share", costs / self.risk)

    def net(self, stress: Decimal) -> Decimal:
        if stress is STRESS:
            return self.net_stress
        return self.gross + self.funding - stress * (self.cost_in + self.cost_out)


@dataclass(frozen=True)
class Minimums:
    """Binance's published rules for one coin, as read once on a stated day."""

    notional: Decimal
    step: Decimal
    quantity: Decimal


ACCOUNT = D(1000)  # USDT, addendum 1, section D
MOST_ROUNDING = D("0.10")


def too_small(size: Decimal, price: Decimal, rules: Minimums) -> bool:
    """An order of ``size`` USDT at ``price``. The quantity is rounded down to the
    coin's step, since rounding up would pass the size."""
    wanted = size / price
    quantity = wanted // rules.step * rules.step
    return (
        size < rules.notional
        or quantity < rules.quantity
        or (wanted - quantity) > MOST_ROUNDING * wanted
    )


@dataclass(frozen=True, slots=True)
class Column:
    """How a trade ends: after ``hours`` at the latest, and before that by the
    standard stop for ``stop_hours`` or by the signal's own exit."""

    hours: int
    stop_hours: int
    own: bool = False
    own_stop: bool = False
    long_trend: bool = False

    @property
    def name(self) -> str:
        if self.long_trend:
            return "long trend"
        return "own exit" if self.own else f"{self.hours}h"


def hold(hours: int) -> Column:
    return Column(hours, hours)


class _Leg:
    """One coin's side of a trade."""

    def __init__(self, tools: Tools, coin: str, side: int, entry: int) -> None:
        self.tape = tools.market.tape(coin, "15m")
        self.funds = tools.funding[coin]
        self.side, self.entry = side, entry
        self.price = D(self.tape.open[self.tape.index(entry)])

    def value(self, price: Decimal, at: int, *, settled_at: bool) -> Decimal:
        """Price result and funding. A settlement at the moment of entry is not
        charged; one at the moment of the exit is."""
        return self.side * (price / self.price - 1) + self.paid(at, settled_at)

    def paid(self, at: int, settled_at: bool) -> Decimal:
        times, total = self.funds
        until = (bisect_right if settled_at else bisect_left)(times, at)
        return (
            self.side
            * (total[bisect_right(times, self.entry)] - total[until])
            / (self.price)
        )


def last_close(tape: Tape, before: int) -> int:
    """The last price known at ``before``."""
    index = min(tape.index(before - tape.step), len(tape) - 1)
    while index >= 0 and not tape.held(index):
        index -= 1
    if index < 0:
        raise ReadOnlyError(f"NO_PRICE: {tape.coin}")
    return tape.close[index]


def slots(market: Market) -> int:
    """Each trade is one seventh of the book on the design coins and on the check
    coins, one thirteenth on all 13 (addendum 1, section C)."""
    return 13 if len(market.coins) > 7 else 7


def check_book(trades: Sequence[Trade], places: int) -> None:
    """The book never holds more than 100% of itself. With one trade per coin it
    cannot; the program stops if it ever does."""
    ends: list[int] = []
    for trade in sorted(trades, key=lambda trade: trade.entry):
        while ends and ends[0] <= trade.entry:
            heapq.heappop(ends)
        heapq.heappush(ends, trade.free)
        if len(ends) > places:
            raise ReadOnlyError(f"OVER_100_PERCENT: {len(ends)} trades of 1/{places}")


class Tools:
    """What every trade needs, reckoned once per market."""

    def __init__(
        self, market: Market, minimums: Mapping[str, Minimums] | None = None
    ) -> None:
        self.market, self.minimums = market, minimums
        self.slots = slots(market)
        self.members = 1  # of a family book, each with an equal share of it
        # The day's end that a trade may not pass: no row from 2025 on exists.
        self.end = max(
            data.tapes["15m"].time(len(data.tapes["15m"]))
            for data in market.coins.values()
        )
        if self.end > SCREEN_END:
            raise ReadOnlyError("FROM_2025: the candles reach into the unseen window")
        self.atr: dict[str, tuple[list[int], list[Decimal]]] = {}
        self.funding: dict[str, tuple[list[int], list[Decimal]]] = {}
        for coin, data in market.coins.items():
            hours, atr = data.tapes["1h"], WilderAtr(ATR_PERIOD)
            times, values = [], []
            for index in range(len(hours)):
                if hours.held(index):
                    prices = (hours.high, hours.low, hours.close)
                    value = atr.update(*(D(p[index]) for p in prices))
                    if value is not None:
                        times.append(hours.time(index) + HOUR_MS)
                        values.append(+value)
            self.atr[coin] = (times, values)
            tape = data.tapes["15m"]
            settled, total = [], [D(0)]
            for at, rate in data.funding:
                index = tape.index(at)
                if index <= 0:
                    continue  # before the first candle: no trade can hold it
                price = tape.open[index] if tape.held(index) else last_close(tape, at)
                settled.append(at)
                total.append(total[-1] + rate * price)
            self.funding[coin] = (settled, total)

    def hourly_atr(self, coin: str, now: int) -> Decimal | None:
        times, values = self.atr[coin]
        place = bisect_right(times, now)
        return values[place - 1] if place else None


def make_trade(
    tools: Tools,
    now: int,
    enter: Enter,
    column: Column,
    *,
    stopped: bool,
    leaves: Sequence[int] = (),
) -> Trade | str:
    """One trade from one signal, or the reason why there is none."""
    entry = now + ENTRY_DELAY
    names = (enter.coin,) if enter.hedge is None else (enter.coin, enter.hedge)
    tapes = [tools.market.tape(name, "15m") for name in names]
    if not all(tape.held(tape.index(entry)) for tape in tapes):
        return "no candle at the entry"
    atr = tools.hourly_atr(enter.coin, now)
    if not atr:
        return "no ATR yet"
    first = _Leg(tools, enter.coin, enter.side, entry)
    legs = [first]
    if enter.hedge is not None:
        legs.append(_Leg(tools, enter.hedge, -enter.side, entry))

    own = column.own
    distance = _distance(enter, column, first, atr)
    if distance <= 0:
        return "own level already passed"
    target = None
    if own and enter.target is not None:
        target = enter.target.scaleb(PRICE_DIGITS)
        if enter.side * (target - first.price) <= 0:
            return "own level already passed"

    if own and enter.until is not None and enter.until <= entry:
        return "own exit already passed"
    planned = _planned(tools, tapes, entry, enter, column, leaves, now)
    if planned is None:
        return "too late for this hold"
    out, why = planned
    if enter.hedge is None:
        end = _by_price(first, entry, out, distance if stopped else None, target)
    else:
        end = _by_pair(legs, entry, out, distance / first.price if stopped else None)
    if end is not None:
        out, free, prices, why = end
    else:
        free, prices = out, [D(tape.open[tape.index(out)]) for tape in tapes]

    share = D(1) if len(legs) == 1 else HALF
    costs = [cost_a_side(name) for name in names]
    pairs = list(zip(legs, prices, strict=True))
    marks = tuple(
        share
        * sum(
            (
                leg.value(D(last_close(leg.tape, d)), d, settled_at=False)
                for leg in legs
            ),
            D(0),
        )
        for d in range(entry - entry % DAY_MS + DAY_MS, out + 1, DAY_MS)
    )
    return Trade(
        coin=enter.coin,
        side=enter.side,
        now=now,
        entry=entry,
        out=out,
        free=free,
        why=why,
        gross=share * sum((leg.side * (p / leg.price - 1) for leg, p in pairs), D(0)),
        cost_in=share * sum(costs, D(0)),
        cost_out=share
        * sum(
            (c * p / leg.price for c, (leg, p) in zip(costs, pairs, strict=True)), D(0)
        ),
        funding=share * sum((leg.paid(out, True) for leg in legs), D(0)),
        risk=share * distance / first.price,
        marks=marks,
        small=_small(tools, names, legs, share),
    )


def _small(
    tools: Tools, names: Sequence[str], legs: Sequence[_Leg], share: Decimal
) -> bool | None:
    if tools.minimums is None:
        return None
    size = ACCOUNT / tools.slots / tools.members * share
    return any(
        too_small(size, leg.price.scaleb(-PRICE_DIGITS), tools.minimums[name])
        for name, leg in zip(names, legs, strict=True)
    )


def _distance(enter: Enter, column: Column, leg: _Leg, atr: Decimal) -> Decimal:
    """From the entry price to the stop."""
    if not column.own_stop:
        return STOP_ATR * atr * D(column.stop_hours).sqrt()
    if enter.hedge is not None and enter.pair_stop is not None:
        return enter.pair_stop * leg.price
    if enter.hedge is None and enter.stop_distance is not None:
        return enter.stop_distance.scaleb(PRICE_DIGITS)
    if enter.hedge is None and enter.stop is not None:
        return enter.side * (leg.price - enter.stop.scaleb(PRICE_DIGITS))
    raise ReadOnlyError("BAD_SIGNAL: an own stop was promised and not given")


def _planned(
    tools: Tools,
    tapes: Sequence[Tape],
    entry: int,
    enter: Enter,
    column: Column,
    leaves: Sequence[int],
    now: int,
) -> tuple[int, str] | None:
    """When it ends if no price ends it: the hold, or the own exit's time or
    condition. A condition is acted on 15 minutes after the candle that shows it."""

    def traded(at: int) -> int | None:
        while at < tools.end and not all(tape.held(tape.index(at)) for tape in tapes):
            at += QUARTER
        return at if at < tools.end else None

    last, why = entry + column.hours * HOUR_MS, "time"
    if column.own and enter.until is not None and enter.until < last:
        last, why = enter.until, "own exit"
    out = traded(last)
    if out is None:
        return None
    place = bisect_right(leaves, now) if column.own else len(leaves)
    if place < len(leaves):
        left = traded(leaves[place] + ENTRY_DELAY)
        if left is not None and left < out:
            out, why = left, "own exit"
    return out, why


End = tuple[int, int, list[Decimal], str]


def _by_price(
    leg: _Leg, entry: int, out: int, distance: Decimal | None, target: Decimal | None
) -> End | None:
    """The first candle that reaches the stop or the target. Both in one candle: the
    stop. A stop that the open has passed is filled at the open; a target never
    better than its own price. A missing candle holds values that no price reaches."""
    tape, side = leg.tape, leg.side
    a, b = tape.index(entry), tape.index(out)
    against, towards = (tape.low, tape.high) if side > 0 else (tape.high, tape.low)
    worst, best = (min, max) if side > 0 else (max, min)
    held = tape.open
    stop = None if distance is None else leg.price - side * distance
    ends: list[tuple[int, int, Decimal, str]] = []
    if stop is not None and side * (worst(against[a:b]) - stop) <= 0:
        k = next(k for k in range(a, b) if held[k] and side * (against[k] - stop) <= 0)
        opened = D(held[k])
        ends.append((k, 0, opened if side * (opened - stop) < 0 else stop, "stop"))
    if target is not None:
        if side * (best(towards[a:b]) - target) >= 0:
            k = next(
                k for k in range(a, b) if held[k] and side * (towards[k] - target) >= 0
            )
            ends.append((k, 1, target, "target"))
    if not ends:
        return None
    k, _, price, why = min(ends)
    return tape.time(k), tape.time(k + 1), [price], why


def _by_pair(
    legs: Sequence[_Leg], entry: int, out: int, distance: Decimal | None
) -> End | None:
    """A hedged trade has no single price to rest a stop at. Its loss is read when a
    15m candle is complete in both coins, and both legs end at the next open."""
    if distance is None:
        return None
    one, two = legs
    a, b = one.tape.index(entry), two.tape.index(entry)
    # side x (x/p - y/q) <= -distance, in whole numbers as far as possible
    p, q = int(one.price), int(two.price)
    limit = -distance * p * q
    ones, twos, side = one.tape.close, two.tape.close, one.side
    size = (out - entry) // QUARTER
    for k in range(size - 1):  # the last candle ends at ``out`` anyway
        x, y = ones[a + k], twos[b + k]
        if x and y and side * (x * q - y * p) <= limit:
            n = k + 1
            while not (one.tape.held(a + n) and two.tape.held(b + n)):
                n += 1
            at = entry + n * QUARTER
            if at >= out:
                return None
            prices = [D(one.tape.open[a + n]), D(two.tape.open[b + n])]
            return at, at, prices, "stop"
    return None


# ---- one cell: one open trade per coin ------------------------------------------------

Maker = Callable[[int], Trade | str]


def cell(
    said: Said,
    make: Maker,
    *,
    side: int | None = None,
    owner_hours: bool = False,
) -> tuple[list[Trade], dict[str, int], list[tuple[int, Enter]]]:
    """The trades of one row of the table, why signals gave none, and its signals.
    ``make`` turns the signal's place in the list into a trade."""
    trades: list[Trade] = []
    not_traded: dict[str, int] = defaultdict(int)
    signals = []
    free: dict[str, int] = {}
    for place, (now, enter) in enumerate(said.enters):
        if side is not None and enter.side != side:
            continue
        if owner_hours and not in_owner_hours(now):
            continue
        signals.append((now, enter))
        if now + ENTRY_DELAY < free.get(enter.coin, 0):
            not_traded["a trade was open"] += 1
            continue
        made = make(place)
        if isinstance(made, str):
            not_traded[made] += 1
            continue
        trades.append(made)
        free[enter.coin] = made.free
    return trades, dict(not_traded), signals
