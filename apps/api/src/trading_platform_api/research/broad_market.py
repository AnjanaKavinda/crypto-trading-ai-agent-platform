"""`broad-signal-study-v1`, addendum 2: what simply being in the market earned.

**"Above the market"** is a row's result before costs less what the market gave for the
same time, by one method for every row (issuecomment-8121600598): the coin's average
move per hour in each hour's own calendar year, on the trade's side, times the hours the
trade was open. For a hedged trade it is the coin's move less BTC's, half the trade on
each leg. Price alone, without funding, as "before costs" is.

**X0, "any time",** is a signal at every 15m close, sent through the engine like every
other one: all holds, with and without the stop, long and short, one open trade per
coin. It is a visible control and is never picked.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from decimal import Decimal

from trading_platform_api.research.broad_data import QUARTER, Market
from trading_platform_api.research.broad_files import ms
from trading_platform_api.research.broad_library import HOLDS, Enter, OneCoin, Signal
from trading_platform_api.research.broad_times import year
from trading_platform_api.research.broad_trades import (
    ENTRY_DELAY,
    HALF,
    SCREEN_START,
    Tools,
    Trade,
    counts_from,
    hold,
    in_owner_hours,
    make_trade,
)
from trading_platform_api.research.futures_data import HOUR_MS

D = Decimal
ANY_TIME = "any time"
X0_HOLDS = tuple(sorted({hours for holds in HOLDS.values() for hours in holds}))


# Not heard like a formula: ``AnyTime`` steps through its trades.
X0 = Signal("X0", ANY_TIME, ("15m",), OneCoin, control=True, part=0)


class AnyTime:
    """X0's trades. A trade follows the one before at once, because there is a signal
    at every close; so the signals in between need not be made one by one."""

    def __init__(self, tools: Tools) -> None:
        self.tools = tools
        self.first = counts_from(tools.market, X0, "15m")

    def closes(self, coin: str) -> Iterator[int]:
        tape = self.tools.market.tape(coin, "15m")
        for index in range(len(tape)):
            now = tape.time(index) + QUARTER
            if now >= self.first[coin] and tape.held(index):
                yield now

    def trades(
        self, side: int, hours: int, *, stopped: bool, owner_hours: bool = False
    ) -> Iterator[Trade | str]:
        """In order for each coin: a trade, or why a signal gave none."""
        column = hold(hours)
        for coin in self.tools.market.coins:
            tape, enter = self.tools.market.tape(coin, "15m"), Enter(coin, side)
            now, end = self.first[coin], tape.time(len(tape))
            now += -now % QUARTER
            while now <= end:
                heard = tape.held(tape.index(now - QUARTER))
                if not heard or (owner_hours and not in_owner_hours(now)):
                    now += QUARTER
                    continue
                made = make_trade(self.tools, now, enter, column, stopped=stopped)
                yield made
                now = (
                    now + QUARTER if isinstance(made, str) else made.free - ENTRY_DELAY
                )


class Baseline:
    """What the market gave, for any trade."""

    def __init__(self, market: Market) -> None:
        self.per_hour = {coin: _hourly(market, coin) for coin in market.coins}

    def move(self, coin: str, trade: Trade) -> Decimal:
        """The coin's average move over the hours that the trade was open, each hour
        at the average of its own calendar year. A trade that a stop or a target ended
        is open to the end of that 15m candle."""
        average, found = self.per_hour[coin], D(0)
        for y in range(year(trade.entry), year(trade.free - 1) + 1):
            first = max(trade.entry, ms(f"{y}-01-01"))
            last = min(trade.free, ms(f"{y + 1}-01-01"))
            found += average.get(y, D(0)) * (last - first) / HOUR_MS
        return found

    def of(self, trade: Trade, hedge: str | None = None) -> Decimal:
        if hedge is None:
            return trade.side * self.move(trade.coin, trade)
        pair = self.move(trade.coin, trade) - self.move(hedge, trade)
        return trade.side * HALF * pair


def _hourly(market: Market, coin: str) -> dict[int, Decimal]:
    """The mean move of a 1h candle from open to close, by calendar year."""
    tape = market.tape(coin, "1h")
    total: dict[int, Decimal] = defaultdict(Decimal)
    count: dict[int, int] = defaultdict(int)
    for index in range(len(tape)):
        at = tape.time(index)
        if at >= SCREEN_START and tape.held(index):
            total[year(at)] += D(tape.close[index]) / tape.open[index] - 1
            count[year(at)] += 1
    return {y: value / count[y] for y, value in total.items()}
