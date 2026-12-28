"""The hand view of `all-weather-plan-v2`, step 1: what a person could really trade.

Any signal of the library, or several as one group, on any ``Market``, by these rules
(issuecomment-8140887302, step 1; the answers in issuecomment-8141490245):

- **Hours:** 03:00 to 17:00 UTC (08:30 to 22:30 in Colombo). The signal's candle closes
  and the entry falls inside them. A signal of 00:00 UTC on daily candles is entered at
  03:15. A stop works at any hour; any other exit waits for the first 15m open inside.
- **Size:** a stop-out costs 0.5% of the starting book of 1,000 USDT, costs on top.
  Rounded down to the coin's step; under the exchange's minimum it is skipped.
- **Limits:** open buys risk at most 2% of the book together, and so do sells; all open
  positions are worth at most 100% of it at entry. A signal beyond either is skipped.
- **Booking:** day by day at the day's last price.

How to call it::

    tools = Tools(market, minimums)            # from broad_trades; minimums are needed
    view = HandView(tools, Baseline(market))
    said = listen(market, [signal], "4h")["T1"]
    one = Member("T1 4h", signal, "4h", column_of(signal, "4h", own_exit=True), said)
    found = view.run([one, two, three])        # one group with one book
    found.trades, found.skipped, found.days(D("1.5")), found.largest_position

``open_at_end=True`` keeps a trade whose hold passes the last candle, valued at the last
price: that is for a record on new days. ``allow`` leaves signals out before every rule.
``b_marks`` gives the mark B ("with trend and volume") of any candle.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from statistics import median
from typing import cast

from trading_platform_api.research.broad_confirm import TrendAndVolume
from trading_platform_api.research.broad_data import (
    DAY_MS,
    PRICE_DIGITS,
    QUARTER,
    STEP,
    Candle,
    Market,
    Tape,
)
from trading_platform_api.research.broad_library import (
    FIXED,
    HOLDS,
    LONG,
    SHORT,
    Enter,
    Signal,
    clock,
)
from trading_platform_api.research.broad_market import Baseline
from trading_platform_api.research.broad_trades import (
    ENTRY_DELAY,
    OWNER_FROM,
    STRESS,
    Column,
    Minimums,
    Said,
    Tools,
    Trade,
    _by_price,
    _closes,
    _distance,
    _Leg,
    cost_a_side,
    hold,
    in_owner_hours,
    last_close,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
ZERO = D(0)
BOOK = D(1000)  # USDT, the starting book; nothing is compounded
RISK, SIDE_RISK = D("0.005") * BOOK, D("0.02") * BOOK  # a trade; one side together

SIGNAL_OUTSIDE = "the signal is outside his hours"
ENTRY_OUTSIDE = "the entry is outside his hours"
NO_CANDLE = "no candle at the entry"
NO_ATR = "no ATR yet"
TOO_LATE = "too late for this hold"
OPEN_ALREADY = "a trade was open"
TOO_SMALL = "under the exchange's minimum"
OVER_RISK = "over 2% at risk on this side"
OVER_BOOK = "over 100% of the book in open positions"
TRADED, LEFT_OUT = "trade", "left out by the form"


# ---- the mark B -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BMark:
    """Trend and volume at one candle's close, for one side."""

    trend: bool  # the close is beyond EMA200 on this side; no before EMA200 is ready
    volume: bool  # at least 1.5x the median of the 48 candles before

    @property
    def b(self) -> bool:
        return self.trend and self.volume


class _Halves(TrendAndVolume):
    """The confirmation study's own B, with its two halves shown."""

    def halves(self, c: Candle) -> dict[int, BMark]:
        before = median(self.volumes) if len(self.volumes) == 48 else None
        busy = before is not None and c.volume > 0 and c.volume >= D("1.5") * before
        whole, slow = self.candle(c), self.slow.value
        found = {
            side: BMark(slow is not None and side * (c.close - slow) > 0, busy)
            for side in (LONG, SHORT)
        }
        if any(found[side].b is not (whole[side] is True) for side in found):
            raise ReadOnlyError("B_DIFFERS: the halves do not make B")
        return found


def b_marks(market: Market, timeframe: str) -> dict[tuple[str, int, int], BMark]:
    """(coin, when its candle closed, side) -> the mark, for every candle of 1h, 4h or
    1D. The mark of a signal is that of its own candle."""
    if timeframe not in STEP:
        raise ReadOnlyError(f"NO_CANDLE_OF_ITS_OWN: {timeframe}")
    coins = {coin: _Halves() for coin in market.coins}
    return {
        (coin, now, side): mark
        for now, candles in _closes(market, timeframe)
        for coin, c in candles.items()
        for side, mark in coins[coin].halves(c).items()
    }


# ---- the parts ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Member:
    """One rule with one way to end. ``said`` is what ``listen`` heard."""

    name: str
    signal: Signal
    timeframe: str
    column: Column
    said: Said


def column_of(signal: Signal, timeframe: str, *, own_exit: bool = False) -> Column:
    """The default hold, or the signal's own exit as the broad study shows it."""
    default = signal.default_hold(timeframe)
    own = signal.own_exit
    if not own_exit:
        return hold(default)
    if own is None:
        raise ReadOnlyError(f"NO_OWN_EXIT: {signal.code}")
    longest = default if own.at_default else HOLDS[timeframe][-1]
    if own.candles is not None:
        longest = min(longest, own.candles * STEP[clock(timeframe)] // HOUR_MS)
    return Column(longest, own.stop_hours or default, True, own.own_stop)


def entry_time(now: int, timeframe: str) -> int:
    """15 minutes after the signal; for a daily one at 00:00 UTC at 03:15."""
    if now % DAY_MS == 0 and timeframe in ("1d", FIXED):
        return now + OWNER_FROM + ENTRY_DELAY
    return now + ENTRY_DELAY


def first_inside(at: int) -> int:
    """The first 15m open at or after ``at`` that is inside his hours."""
    if in_owner_hours(at):
        return at
    start = at - at % DAY_MS + OWNER_FROM
    return start if at < start else start + DAY_MS


@dataclass(frozen=True, slots=True)
class HandLeg:
    coin: str
    side: int
    quantity: Decimal
    price_in: Decimal
    price_out: Decimal  # the last price if it is still open

    @property
    def size(self) -> Decimal:
        return self.quantity * self.price_in


@dataclass(frozen=True, slots=True)
class HandTrade:
    """In USDT, on the starting book of 1,000."""

    member: str
    coin: str
    side: int
    now: int
    entry: int
    due: int  # when the exit was due, before it was moved into his hours
    out: int
    free: int  # from here the coin may be traded again
    why: str
    is_open: bool
    legs: tuple[HandLeg, ...]
    size: Decimal  # entry value of all legs
    risk: Decimal  # what the stop-out costs, without costs
    gross: Decimal
    funding: Decimal
    cost_in: Decimal  # at 1x
    cost_out: Decimal
    market: Decimal  # what the market gave in its place
    marks: tuple[tuple[int, Decimal], ...]  # day, price result and funding at its end

    def net(self, stress: Decimal = STRESS) -> Decimal:
        return self.gross + self.funding - stress * (self.cost_in + self.cost_out)

    def booked(self, stress: Decimal = STRESS) -> Iterator[tuple[int, Decimal]]:
        """What each UTC day adds. The sum is ``net``."""
        yield self.entry // DAY_MS, -stress * self.cost_in
        before = ZERO
        for day, value in self.marks:
            yield day, value - before
            before = value
        last = (self.out - 1 if self.is_open else self.out) // DAY_MS
        rest = self.gross + self.funding - before - stress * self.cost_out
        yield last, rest


@dataclass(frozen=True, slots=True)
class Outcome:
    """What became of one signal: ``TRADED`` or the reason why there is no trade."""

    member: str
    now: int
    enter: Enter
    what: str


@dataclass
class Found:
    trades: list[HandTrade] = field(default_factory=list)
    outcomes: list[Outcome] = field(default_factory=list)
    largest_position: Decimal = ZERO
    largest_side_risk: Decimal = ZERO

    @property
    def skipped(self) -> list[Outcome]:
        return [one for one in self.outcomes if one.what not in (TRADED, LEFT_OUT)]

    @property
    def heard(self) -> list[Outcome]:
        """The signals that count for "days with a signal": inside his hours, skipped
        ones too."""
        outside = (SIGNAL_OUTSIDE, ENTRY_OUTSIDE, LEFT_OUT)
        return [one for one in self.outcomes if one.what not in outside]

    def days(self, stress: Decimal = STRESS) -> dict[int, Decimal]:
        found: dict[int, Decimal] = defaultdict(Decimal)
        for trade in self.trades:
            for day, value in trade.booked(stress):
                found[day] += value
        return dict(found)


# ---- one trade ----------------------------------------------------------------------------------


class HandView:
    """The rules above on one market. A trade is worked out once and kept until
    ``forget``; the forms and groups that share it get the same one."""

    def __init__(
        self,
        tools: Tools,
        baseline: Baseline | None = None,
        *,
        open_at_end: bool = False,
    ) -> None:
        if tools.minimums is None:
            raise ReadOnlyError("NEEDS_MINIMUMS: the hand view skips what is too small")
        self.tools, self.baseline, self.open_at_end = tools, baseline, open_at_end
        self.minimums: Mapping[str, Minimums] = tools.minimums
        self.kept: dict[tuple[str, Column, int, Enter], HandTrade | str] = {}

    def forget(self) -> None:
        self.kept.clear()

    def trade(self, member: Member, now: int, enter: Enter) -> HandTrade | str:
        """The trade of one signal by itself, or why there can be none."""
        key = (member.name, member.column, now, enter)
        if key not in self.kept:
            self.kept[key] = self._make(member, now, enter)
        return self.kept[key]

    def _make(self, member: Member, now: int, enter: Enter) -> HandTrade | str:
        entry = entry_time(now, member.timeframe)
        if entry == now + ENTRY_DELAY and not in_owner_hours(now):
            return SIGNAL_OUTSIDE
        if not in_owner_hours(entry):
            return ENTRY_OUTSIDE
        tools, column = self.tools, member.column
        names = [(enter.coin, enter.side)]
        if enter.hedge is not None:
            names.append((enter.hedge, -enter.side))
        tapes = [tools.market.tape(coin, "15m") for coin, _ in names]
        if entry >= tools.end or not all(t.held(t.index(entry)) for t in tapes):
            return NO_CANDLE
        atr = tools.hourly_atr(enter.coin, now)
        if not atr:
            return NO_ATR
        legs = [_Leg(tools, coin, side, entry) for coin, side in names]
        distance = _distance(enter, column, legs[0], atr)
        if distance <= 0:
            return "own level already passed"
        leaves = member.said.leaves.get((enter.coin, enter.side), ())
        due, out, why = self._planned(tapes, now, entry, enter, column, leaves)
        is_open = out is None
        if is_open and not self.open_at_end:
            return TOO_LATE
        last = tools.end if out is None else out
        if len(legs) == 1:
            end = _by_price(legs[0], entry, last, distance, None)
        else:
            end = self._pair_stop(legs, entry, last, distance / legs[0].price)
        if end is not None:
            out, free, prices, why = end
            due, is_open = out, False
        elif is_open:
            out = free = last
            prices, why = [D(last_close(tape, last)) for tape in tapes], "open"
        else:
            out = free = last
            prices = [D(tape.open[tape.index(last)]) for tape in tapes]
        return self._sized(
            member.name, enter, now, entry, due, out, free, why, is_open,
            legs, prices, distance / legs[0].price,
        )  # fmt: skip

    def _planned(
        self,
        tapes: Sequence[Tape],
        now: int,
        entry: int,
        enter: Enter,
        column: Column,
        leaves: Sequence[int],
    ) -> tuple[int, int | None, str]:
        """When the exit is due, and when he can do it; None: after the last candle."""
        end = self.tools.end

        def done(at: int) -> int | None:
            at = first_inside(at)
            while at < end and not all(tape.held(tape.index(at)) for tape in tapes):
                at = first_inside(at + QUARTER)
            return at if at < end else None

        due, why = entry + column.hours * HOUR_MS, "time"
        if column.own and enter.until is not None and enter.until < due:
            due, why = max(enter.until, entry), "own exit"
        out = done(due)
        place = bisect_right(leaves, now) if column.own else len(leaves)
        if place < len(leaves):
            asked = max(leaves[place] + ENTRY_DELAY, entry)
            left = done(asked)
            if left is not None and (out is None or left < out):
                due, out, why = asked, left, "own exit"
        return due, out, why

    def _pair_stop(
        self, legs: Sequence[_Leg], entry: int, last: int, limit: Decimal
    ) -> tuple[int, int, list[Decimal], str] | None:
        """No single price can rest at the exchange for a pair. Its loss is read when a
        15m candle is complete in both coins; once it is reached, both legs end at the
        first open inside his hours."""
        one, two = legs
        for at in range(entry + QUARTER, last, QUARTER):
            x, y = (leg.tape.close[leg.tape.index(at - QUARTER)] for leg in legs)
            if not x or not y:
                continue
            if one.side * (D(x) / one.price - D(y) / two.price) > -limit:
                continue
            done = first_inside(at)
            while done < last and not all(
                leg.tape.held(leg.tape.index(done)) for leg in legs
            ):
                done = first_inside(done + QUARTER)
            if done >= last:
                return None  # its planned exit comes no later
            prices = [D(leg.tape.open[leg.tape.index(done)]) for leg in legs]
            return done, done, prices, "stop"
        return None

    def _sized(
        self,
        name: str,
        enter: Enter,
        now: int,
        entry: int,
        due: int,
        out: int,
        free: int,
        why: str,
        is_open: bool,
        legs: Sequence[_Leg],
        prices: Sequence[Decimal],
        distance: Decimal,
    ) -> HandTrade | str:
        # A pair loses half of its move on the whole, so each leg has the size that a
        # single trade with this stop would have.
        made = []
        for leg, price in zip(legs, prices, strict=True):
            rules = self.minimums[leg.tape.coin]
            paid = leg.price.scaleb(-PRICE_DIGITS)
            quantity = RISK / distance / paid // rules.step * rules.step
            if quantity * paid < rules.notional or quantity < rules.quantity:
                return TOO_SMALL
            made.append(
                HandLeg(
                    leg.tape.coin, leg.side, quantity, paid, price.scaleb(-PRICE_DIGITS)
                )
            )
        sizes = [leg.size for leg in made]
        pairs = list(zip(legs, made, strict=True))
        parts = len(legs)
        size = sum(sizes, ZERO)

        def value(at: int) -> Decimal:
            return sum(
                (
                    one.size
                    * leg.value(D(last_close(leg.tape, at)), at, settled_at=False)
                    for leg, one in pairs
                ),
                ZERO,
            )

        marks = tuple(
            (day // DAY_MS - 1, value(day))
            for day in range(entry - entry % DAY_MS + DAY_MS, out + 1, DAY_MS)
        )
        costs = [cost_a_side(one.coin) * one.size for one in made]
        trade = HandTrade(
            member=name,
            coin=enter.coin,
            side=enter.side,
            now=now,
            entry=entry,
            due=due,
            out=out,
            free=free,
            why=why,
            is_open=is_open,
            legs=tuple(made),
            size=size,
            risk=(size / parts * distance).quantize(D("1e-12")),
            gross=sum(
                (
                    one.side * one.size * (one.price_out / one.price_in - 1)
                    for one in made
                ),
                ZERO,
            ),
            funding=sum(
                (one.size * leg.paid(out, not is_open) for leg, one in pairs), ZERO
            ),
            cost_in=sum(costs, ZERO),
            cost_out=ZERO
            if is_open
            else sum(
                (
                    cost * one.price_out / one.price_in
                    for cost, one in zip(costs, made, strict=True)
                ),
                ZERO,
            ),
            market=ZERO,
            marks=marks,
        )
        if self.baseline is not None:
            gave = sum(
                (one.side * one.size * self._move(one.coin, trade) for one in made),
                ZERO,
            )
            object.__setattr__(trade, "market", gave)
        return trade

    def _move(self, coin: str, trade: HandTrade) -> Decimal:
        assert self.baseline is not None
        # It asks a trade for its entry and its end alone.
        return self.baseline.move(coin, cast(Trade, trade))

    # ---- a group with one book -------------------------------------------------------------------

    def run(
        self,
        members: Sequence[Member],
        allow: Callable[[Member, int, Enter], bool] = lambda member, now, enter: True,
    ) -> Found:
        """One member, or several with one book and one set of limits. Signals of one
        moment go by the order of the members, then of the market's coins."""
        if len({member.name for member in members}) != len(members):
            raise ReadOnlyError("TWICE: two members share a name")
        coins = {coin: place for place, coin in enumerate(self.tools.market.coins)}
        queue = sorted(
            (
                (entry_time(now, member.timeframe), k, coins[enter.coin], now, place)
                for k, member in enumerate(members)
                for place, (now, enter) in enumerate(member.said.enters)
            ),
        )
        found = Found()
        free: dict[tuple[int, str], int] = {}
        still: list[HandTrade] = []
        for entry, k, _, now, place in queue:
            member = members[k]
            enter = member.said.enters[place][1]
            made: HandTrade | str = LEFT_OUT
            if allow(member, now, enter):
                blocked = entry < free.get((k, enter.coin), 0)
                hours = entry != now + ENTRY_DELAY or in_owner_hours(now)
                if blocked and hours and in_owner_hours(entry):
                    made = OPEN_ALREADY  # no need to work the trade out
                else:
                    made = self.trade(member, now, enter)
            if isinstance(made, HandTrade):
                still = [one for one in still if one.free > entry]
                risk = made.risk + sum(
                    (one.risk for one in still if one.side == made.side), ZERO
                )
                position = made.size + sum((one.size for one in still), ZERO)
                if risk > SIDE_RISK:
                    made = OVER_RISK
                elif position > BOOK:
                    made = OVER_BOOK
                else:
                    still.append(made)
                    found.trades.append(made)
                    free[k, enter.coin] = made.free
                    found.largest_position = max(found.largest_position, position)
                    found.largest_side_risk = max(found.largest_side_risk, risk)
            what = made if isinstance(made, str) else TRADED
            found.outcomes.append(Outcome(member.name, now, enter, what))
        return found
