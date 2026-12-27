"""`broad-signal-study-v1`: addendum 1 to signal library version 1: 13 entries.

Written from the approved text (issuecomment-8113909952), section A. Times that name a
city are that city's local time, summer and winter.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping
from decimal import Decimal

from trading_platform_api.research.broad_data import (
    DAY_MS,
    QUARTER,
    SPOT,
    TAKER,
    Candle,
)
from trading_platform_api.research.broad_library import (
    FIXED,
    LONG,
    OWN,
    SHORT,
    OneCoin,
    OwnExit,
    Say,
    Signal,
)
from trading_platform_api.research.broad_signals import (
    BTC,
    R4,
    Closes,
    DailyAtr,
    Groups,
    WithAtr,
    at_hour,
    known,
    monday,
)
from trading_platform_api.research.broad_signals_2 import (
    DAY,
    SLOW,
    UP_TO_4H,
    DailyTrend,
    QuietHour,
    enters,
)
from trading_platform_api.research.broad_times import (
    LONDON,
    NEW_YORK,
    UTC_TIME,
    local,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.intraday_futures import Ema

D = Decimal
QUARTERS_AN_HOUR = HOUR_MS // QUARTER


class T7(OneCoin):
    """Plain 14-day direction. Mondays at 14:00."""

    LEAST = 0  # of the 14 daily changes, how many must go the same way

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.days: deque[tuple[int, Decimal]] = deque(maxlen=15)
        self.holds = 0

    def also(self, timeframe: str, candle: Candle) -> None:
        self.days.append((candle.open_ms, candle.close))

    def candle(self, c: Candle) -> Iterable[Say]:
        if not (monday(c.close_ms) and at_hour(c.close_ms, 14)):
            return
        today = c.close_ms - c.close_ms % DAY_MS
        if len(self.days) < 15 or self.days[0][0] != today - 15 * DAY_MS:
            return  # a day is missing
        closes = [close for _, close in self.days]
        changes = [b - a for a, b in zip(closes, closes[1:], strict=False)]
        side = 0
        if closes[-1] > closes[0] and sum(x > 0 for x in changes) >= self.LEAST:
            side = LONG
        if closes[-1] < closes[0] and sum(x < 0 for x in changes) >= self.LEAST:
            side = SHORT
        if self.holds and side != self.holds:
            yield self.leave(self.holds)
        if side and side != self.holds:
            yield self.enter(side)
        self.holds = side


class T6(T7):
    """Steady path."""

    LEAST = 10


class T8(OneCoin):
    """Two-speed trend."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.emas = Ema(20), Ema(50), Ema(40), Ema(100)
        self.holds = 0

    def candle(self, c: Candle) -> Iterable[Say]:
        e20, e50, e40, e100 = (ema.update(c.close) for ema in self.emas)
        if e20 is None or e50 is None or e40 is None or e100 is None:
            return
        side = 0
        if e20 > e50 and e40 > e100:
            side = LONG
        elif e20 < e50 and e40 < e100:
            side = SHORT
        if self.holds and side != self.holds:
            yield self.leave(self.holds)
        if side and side != self.holds:
            yield self.enter(side)
        self.holds = side


class U5(WithAtr):
    """Spot-led move."""

    def spot_agrees(self, side: int, share: Decimal) -> bool:
        return share >= D("0.55") if side == LONG else share <= D("0.45")

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        if self.atr_before is None or c.taker_buy is None or not c.volume:
            return
        body, share = c.close - c.open, c.taker_buy / c.volume
        if not body or abs(body) < self.atr_before or c.spot_share is None:
            return
        side = LONG if body > 0 else SHORT
        with_it = share >= D("0.55") if side == LONG else share <= D("0.45")
        if with_it and self.spot_agrees(side, c.spot_share):
            yield self.enter(side)


class U5c(U5):
    """The same rise, weak spot."""

    def spot_agrees(self, side: int, share: Decimal) -> bool:
        return share < D("0.50") if side == LONG else share > D("0.50")


class R7(R4):
    """Reclaim in an uptrend."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.trend = DailyTrend()

    def also(self, timeframe: str, candle: Candle) -> None:
        super().also(timeframe, candle)
        self.trend.add(candle)

    def candle(self, c: Candle) -> Iterable[Say]:
        for say in enters(super().candle(c)):
            if say.side == self.trend.side:
                yield say


class D4c(QuietHour):
    """Quiet opening hour, true New York open."""

    CITY, START = NEW_YORK, 9 * 4 + 2


class Drive(OneCoin):
    """The move over the first candles after an opening, on weekdays, traded with it."""

    CITY, START, CANDLES = LONDON, 8 * QUARTERS_AN_HOUR, 2

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.day = DailyAtr()
        self.opened: tuple[int, Decimal] | None = None

    def also(self, timeframe: str, candle: Candle) -> None:
        self.day.add(candle)

    def candle(self, c: Candle) -> Iterable[Say]:
        _, weekday, clock = local(c.open_ms, self.CITY)
        if clock == self.START * QUARTER and weekday < 5:
            self.opened = (c.open_ms, c.open)
        if self.opened is None or self.day.value is None:
            return
        begin, price = self.opened
        if c.close_ms != begin + self.CANDLES * QUARTER:
            return
        move = c.close / price - 1
        if move and abs(move) >= D("0.25") * self.day.value / c.close:
            yield self.enter(LONG if move > 0 else SHORT)


class D5(Drive):
    """London open drive: 08:00 to 08:30."""


class D6(Drive):
    """New York open drive: 09:30 to 10:00."""

    CITY, START = NEW_YORK, 9 * QUARTERS_AN_HOUR + 2


class D7(Drive):
    """US data minute: the candle that starts at 08:30 New York."""

    CITY, START, CANDLES = NEW_YORK, 8 * QUARTERS_AN_HOUR + 2, 1


class D8(OneCoin):
    """BTC options expiry: from 07:30 to 08:00 UTC on Fridays, against the move."""

    WEEKDAY = 4

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.opened: tuple[int, Decimal] | None = None

    def candle(self, c: Candle) -> Iterable[Say]:
        _, weekday, clock = local(c.open_ms, UTC_TIME)
        if weekday == self.WEEKDAY and clock == 7 * HOUR_MS + 2 * QUARTER:
            self.opened = (c.open_ms, c.open)
        if self.opened is None or c.close_ms != self.opened[0] + 2 * QUARTER:
            return
        move = c.close / self.opened[1] - 1
        if abs(move) >= D("0.002"):
            entry = c.close_ms + QUARTER
            yield self.enter(LONG if move < 0 else SHORT, until=entry + HOUR_MS)


class D8c(D8):
    """The same on Thursdays."""

    WEEKDAY = 3


def ranks(values: Mapping[str, Decimal]) -> dict[str, Decimal]:
    """1 for the lowest. Equal values share the mean of their places."""
    order = sorted(values.values())
    return {
        coin: D(2 * order.index(value) + order.count(value) + 1) / 2
        for coin, value in values.items()
    }


class M7(Groups):
    """Trend score from price and volume. Mondays at 14:00."""

    def __init__(self, coins: tuple[str, ...], timeframe: str) -> None:
        super().__init__(coins, timeframe)
        self.closes = {coin: {d: Closes(d) for d in (7, 14, 28)} for coin in coins}
        self.volumes: dict[str, deque[tuple[int, Decimal]]] = {
            coin: deque(maxlen=28 * 24) for coin in coins
        }
        self.days: dict[str, deque[tuple[int, Decimal]]] = {
            coin: deque(maxlen=50) for coin in coins
        }

    def also(self, timeframe: str, candles: Mapping[str, Candle]) -> None:
        for coin, c in candles.items():
            self.days[coin].append((c.open_ms, c.close))

    def moment(self, now: int, candles: Mapping[str, Candle]) -> Iterable[Say]:
        for coin, c in candles.items():
            self.volumes[coin].append((c.open_ms, c.volume))
            for closes in self.closes[coin].values():
                closes.add(c)
        if not (monday(now) and at_hour(now, 14)):
            return
        found = {
            coin: self._measures(coin, c.close, now) for coin, c in candles.items()
        }
        whole = {coin: values for coin, values in found.items() if values is not None}
        if not whole:
            return
        places = [
            ranks({coin: values[k] for coin, values in whole.items()}) for k in range(6)
        ]
        yield from self.regroup(
            {coin: sum((p[coin] for p in places), D(0)) / 6 for coin in whole}
        )

    def _measures(self, coin: str, close: Decimal, now: int) -> list[Decimal] | None:
        """The six measures, or None if an input is missing."""
        changes = known(
            {str(d): one.change(now) for d, one in self.closes[coin].items()}
        )
        days, volumes = self.days[coin], self.volumes[coin]
        today = now - now % DAY_MS
        if (
            len(changes) < 3
            or len(days) < 50
            or days[0][0] != today - 50 * DAY_MS
            or len(volumes) < 28 * 24
            or volumes[0][0] != now - 28 * DAY_MS
        ):
            return None
        daily = [price for _, price in days]
        hourly = [volume for _, volume in volumes]
        month = sum(hourly, D(0)) / 28
        if not month:
            return None
        return [
            *changes.values(),
            close / (sum(daily[-20:], D(0)) / 20) - 1,
            close / (sum(daily, D(0)) / 50) - 1,
            sum(hourly[-7 * 24 :], D(0)) / 7 / month,
        ]


# In at 08:15, out at 09:15: the standard stop of a one-hour hold.
ONE_HOUR = OwnExit(own_stop=False, stop_hours=1, is_default=True)
DRIVE_WARM_UP = {OWN: 2, "1d": 15}

ADDENDUM_1: tuple[Signal, ...] = (
    Signal(
        "T6",
        "Steady path, Mondays 14:00",
        (FIXED,),
        T6,
        also=DAY,
        own_exit=OwnExit(own_stop=False),
        long_trend=True,
        seen="Related: the count removes most signals of the plain rule",
        related_to="T7",
        warm_up={"1d": 15},
        part=3,
    ),
    Signal(
        "T7",
        "Plain 14-day direction, Mondays 14:00",
        (FIXED,),
        T7,
        also=DAY,
        own_exit=OwnExit(own_stop=False),
        long_trend=True,
        control=True,
        seen="Control. Near twin of the 28-day rule",
        warm_up={"1d": 15},
        part=3,
    ),
    Signal(
        "T8",
        "Two-speed trend",
        DAY,
        T8,
        own_exit=OwnExit(own_stop=False),
        long_trend=True,
        comparison=DAY,
        seen="Near twin of the daily EMA20/50 rule: F-VT on BTC and ETH; tournament",
        warm_up={OWN: 100},
        part=3,
    ),
    Signal(
        "U5",
        "Spot-led move",
        SLOW,
        U5,
        needs=(TAKER, SPOT),
        warm_up={OWN: 16},
        part=3,
    ),
    Signal(
        "U5c",
        "The same rise, weak spot",
        SLOW,
        U5c,
        needs=(TAKER, SPOT),
        control=True,
        warm_up={OWN: 16},
        part=3,
    ),
    Signal(
        "R7",
        "Reclaim in an uptrend",
        UP_TO_4H,
        R7,
        also=DAY,
        comparison=UP_TO_4H,
        seen="Near twin of R4: practice signals v1, nine coins",
        warm_up={OWN: 16, "1d": 50},
        part=3,
    ),
    Signal(
        "D4c",
        "Quiet opening hour, true New York open",
        ("15m",),
        D4c,
        own_exit=OwnExit(own_stop=True),
        warm_up={OWN: 20 * 96 + 5},
        part=3,
    ),
    Signal(
        "D5",
        "London open drive",
        ("15m",),
        D5,
        also=DAY,
        warm_up=DRIVE_WARM_UP,
        part=3,
    ),
    Signal(
        "D6",
        "New York open drive",
        ("15m",),
        D6,
        also=DAY,
        warm_up=DRIVE_WARM_UP,
        part=3,
    ),
    Signal(
        "D7",
        "US data minute, 08:30 New York",
        ("15m",),
        D7,
        also=DAY,
        warm_up=DRIVE_WARM_UP,
        part=3,
    ),
    Signal(
        "D8",
        "BTC options expiry, Fridays 08:00 UTC",
        ("15m",),
        D8,
        own_exit=ONE_HOUR,
        coin=BTC,
        warm_up={OWN: 2},
        part=3,
    ),
    Signal(
        "D8c",
        "The same on Thursdays",
        ("15m",),
        D8c,
        own_exit=ONE_HOUR,
        coin=BTC,
        control=True,
        seen="Control for D8",
        warm_up={OWN: 2},
        part=3,
    ),
    Signal(
        "M7",
        "Trend score from price and volume, Mondays 14:00",
        (FIXED,),
        M7,
        also=DAY,
        own_exit=OwnExit(own_stop=False),
        long_trend=True,
        warm_up={OWN: 28 * 24, "1d": 50},
        part=3,
    ),
)
