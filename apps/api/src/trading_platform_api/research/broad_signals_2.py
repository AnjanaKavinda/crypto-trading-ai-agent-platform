"""`broad-signal-study-v1`: signal library, version 1, part 2: 31 signals.

Written from the approved library text, section D (issuecomment-8112688179). Where a
signal builds on another one, it uses that one's code.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal, localcontext
from statistics import median

from trading_platform_api.research.broad_data import (
    DAY_MS,
    QUARTER,
    STEP,
    TAKER,
    Candle,
)
from trading_platform_api.research.broad_library import (
    FIXED,
    FUNDING,
    LONG,
    OWN,
    SHORT,
    Enter,
    ManyCoins,
    OneCoin,
    OwnExit,
    Say,
    Signal,
)
from trading_platform_api.research.broad_signals import (
    ALL,
    B1,
    R1,
    Closes,
    DailyAtr,
    Groups,
    Rates,
    WithAtr,
    at_hour,
    known,
    monday,
)
from trading_platform_api.research.broad_times import UTC_TIME, local
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.intraday_futures import Ema, PriorExtreme, WilderRsi

D = Decimal
SIDES = (LONG, SHORT)


# ---- indicators, candle by candle, with the arithmetic of ``indicators`` ---------------


class Bands:
    """``indicators.bollinger``: middle, upper, lower."""

    def __init__(self, period: int = 20) -> None:
        self.window: deque[Decimal] = deque(maxlen=period)

    def update(self, close: Decimal) -> tuple[Decimal, Decimal, Decimal] | None:
        window = self.window
        window.append(close)
        if len(window) < (window.maxlen or 0):
            return None
        with localcontext() as context:
            context.prec = 34
            size = D(len(window))
            middle = sum(window, D(0)) / size
            wide = 2 * (sum(((v - middle) ** 2 for v in window), D(0)) / size).sqrt()
            return middle, middle + wide, middle - wide


class Adx:
    """``indicators.adx_wilder``, with +DI minus -DI beside it."""

    def __init__(self, period: int = 14) -> None:
        self.period = period
        self.before: Candle | None = None
        self.count = 0
        self.sums = [D(0), D(0), D(0)]  # true range, +DM, -DM: totals, then smoothed
        self.total = D(0)
        self.value: Decimal | None = None
        self.lean = D(0)

    def update(self, c: Candle) -> Decimal | None:
        before, self.before = self.before, c
        if before is None:
            return None
        n = D(self.period)
        with localcontext() as context:
            context.prec = 34
            up, down = c.high - before.high, before.low - c.low
            moves = (
                max(
                    c.high - c.low,
                    abs(c.high - before.close),
                    abs(c.low - before.close),
                ),
                up if up > down and up > 0 else D(0),
                down if down > up and down > 0 else D(0),
            )
            self.count += 1
            if self.count <= self.period:
                self.sums = [a + b for a, b in zip(self.sums, moves, strict=True)]
                if self.count < self.period:
                    return None
                self.sums = [a / n for a in self.sums]
            else:
                pairs = zip(self.sums, moves, strict=True)
                self.sums = [(a * (n - 1) + b) / n for a, b in pairs]
            wide, plus, minus = self.sums
            plus = 100 * plus / wide if wide else D(0)
            minus = 100 * minus / wide if wide else D(0)
            self.lean = plus - minus
            both = plus + minus
            dx = 100 * abs(plus - minus) / both if both else D(0)
            done = self.count - self.period + 1  # how many DX values there are
            if done <= self.period:
                self.total += dx
                if done == self.period:
                    self.value = self.total / n
            elif self.value is not None:
                self.value = (self.value * (n - 1) + dx) / n
        return self.value


class DailyTrend:
    """EMA20 and EMA50 of the daily closes, and the last finished day's close."""

    def __init__(self) -> None:
        self.fast, self.slow = Ema(20), Ema(50)
        self.close = D(0)

    def add(self, c: Candle) -> None:
        self.close = c.close
        self.fast.update(c.close)
        self.slow.update(c.close)

    @property
    def side(self) -> int:
        """LONG when EMA20 is above EMA50, SHORT below, 0 when not known or equal."""
        if self.fast.value is None or self.slow.value is None:
            return 0
        gap = self.fast.value - self.slow.value
        return LONG if gap > 0 else SHORT if gap < 0 else 0


def crossed(before: Decimal | None, now: Decimal | None, line: Decimal) -> int:
    """LONG when it moves from at or below the line to above it, SHORT the other way."""
    if before is None or now is None:
        return 0
    if before <= line < now:
        return LONG
    return SHORT if before >= line > now else 0


def enters(says: Iterable[Say] | None) -> Iterable[Enter]:
    """The entries of another signal, without its own exit."""
    for say in says or ():
        if isinstance(say, Enter):
            yield Enter(say.coin, say.side)


# ---- trend -----------------------------------------------------------------------------


class T2(OneCoin):
    """28-candle momentum."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.closes: deque[Decimal] = deque(maxlen=29)
        self.before: Decimal | None = None

    def candle(self, c: Candle) -> Iterable[Say]:
        self.closes.append(c.close)
        if len(self.closes) < 29:
            return
        change, before = c.close / self.closes[0] - 1, self.before
        self.before = change
        if change <= 0:
            yield self.leave(LONG)
        if change >= 0:
            yield self.leave(SHORT)
        if side := crossed(before, change, D(0)):
            yield self.enter(side)


class T3(OneCoin):
    """ADX with direction."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.adx = Adx()

    def candle(self, c: Candle) -> Iterable[Say]:
        before = self.adx.value
        now = self.adx.update(c)
        if crossed(before, now, D(25)) == LONG and self.adx.lean:
            yield self.enter(LONG if self.adx.lean > 0 else SHORT)


HIGHER = {"15m": ("1h", "4h"), "1h": ("4h", "1d"), "4h": ("1d",)}


class T4(OneCoin):
    """Three timeframes agree."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.own = Ema(50)
        self.higher = {name: Ema(50) for name in HIGHER[timeframe]}
        self.before: int | None = None

    def also(self, timeframe: str, candle: Candle) -> None:
        if timeframe in self.higher:
            self.higher[timeframe].update(candle.close)

    def candle(self, c: Candle) -> Iterable[Say]:
        lines = [self.own.update(c.close), *(e.value for e in self.higher.values())]
        ready = [line for line in lines if line is not None]
        if len(ready) < len(lines):
            return
        above = all(c.close > line for line in ready)
        below = all(c.close < line for line in ready)
        side = LONG if above else SHORT if below else 0
        before, self.before = self.before, side
        if side and before is not None and side != before:
            yield self.enter(side)


class T5(OneCoin):
    """RSI momentum."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.rsi = WilderRsi(14)
        self.before: Decimal | None = None

    def candle(self, c: Candle) -> Iterable[Say]:
        now, before = self.rsi.update(c.close), self.before
        self.before = now
        if now is None:
            return
        if now < 50:
            yield self.leave(LONG)
        if now > 50:
            yield self.leave(SHORT)
        if crossed(before, now, D(70)) == LONG:
            yield self.enter(LONG)
        if crossed(before, now, D(30)) == SHORT:
            yield self.enter(SHORT)


# ---- breakout and volatility ----------------------------------------------------------------


class B2(OneCoin):
    """Squeeze break."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.bands = Bands()
        self.widths: deque[Decimal] = deque(maxlen=120)

    def candle(self, c: Candle) -> Iterable[Say]:
        band = self.bands.update(c.close)
        if band is None:
            return
        middle, upper, lower = band
        if len(self.widths) == 120 and (c.close > upper or c.close < lower):
            # The 20th percentile of 120 values: the 24th smallest.
            if self.widths[-1] <= sorted(self.widths)[23]:
                yield self.enter(LONG if c.close > upper else SHORT)
        self.widths.append((upper - lower) / middle)


class B3(WithAtr):
    """Wide-range candle."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.before: Candle | None = None

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        before, self.before = self.before, c
        if before is None or self.atr_before is None:
            return
        wide = c.high - c.low
        if not wide or wide < 2 * self.atr_before:
            return
        if c.close >= c.high - wide / 4 and c.close > before.high:
            yield self.enter(LONG)
        elif c.close <= c.low + wide / 4 and c.close < before.low:
            yield self.enter(SHORT)


class B4(OneCoin):
    """Narrowest of seven, then a break."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.window: deque[Candle] = deque(maxlen=7)

    def candle(self, c: Candle) -> Iterable[Say]:
        if len(self.window) == 7:
            last = self.window[-1]
            if last.high - last.low <= min(b.high - b.low for b in self.window):
                if c.close > last.high:
                    yield self.enter(LONG)
                elif c.close < last.low:
                    yield self.enter(SHORT)
        self.window.append(c)


# ---- pullback ----------------------------------------------------------------------------


class P2(OneCoin):
    """Return to EMA20 in a strong trend."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.emas = Ema(20), Ema(50), Ema(200)
        self.adx = Adx()
        # Of the five candles before: did the low reach down to EMA20, the high up?
        self.reached: deque[tuple[bool, bool]] = deque(maxlen=5)

    def candle(self, c: Candle) -> Iterable[Say]:
        e20, e50, e200 = (ema.update(c.close) for ema in self.emas)
        adx = self.adx.update(c)
        if e20 is None:
            return
        whole = len(self.reached) == 5
        above = whole and not any(down for down, _ in self.reached)
        below = whole and not any(up for _, up in self.reached)
        self.reached.append((c.low <= e20, c.high >= e20))
        if e50 is None or e200 is None or adx is None or adx < 25:
            return
        if e20 > e50 > e200 and above and c.low <= e20 < c.close and c.close > c.open:
            yield self.enter(LONG)
        elif (
            e20 < e50 < e200 and below and c.high >= e20 > c.close and c.close < c.open
        ):
            yield self.enter(SHORT)


class P3(OneCoin):
    """Turn with the daily trend."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.day = DailyTrend()
        self.ema, self.rsi = Ema(20), WilderRsi(14)
        self.values: deque[Decimal] = deque(maxlen=12)
        self.gap: Decimal | None = None

    def also(self, timeframe: str, candle: Candle) -> None:
        self.day.add(candle)

    def candle(self, c: Candle) -> Iterable[Say]:
        line, rsi = self.ema.update(c.close), self.rsi.update(c.close)
        before, self.gap = self.gap, None if line is None else c.close - line
        turn = crossed(before, self.gap, D(0))
        slow = self.day.slow.value
        if turn and turn == self.day.side and len(self.values) == 12 and slow:
            if turn == LONG and self.day.close > slow and min(self.values) < 40:
                yield self.enter(LONG)
            if turn == SHORT and self.day.close < slow and max(self.values) > 60:
                yield self.enter(SHORT)
        if rsi is not None:
            self.values.append(rsi)


# ---- reversal ----------------------------------------------------------------------------


class R3(WithAtr):
    """Band extreme in a flat market: the entry of ``range-reversion-4h``."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.bands, self.rsi, self.adx = Bands(), WilderRsi(14), Adx()

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        band = self.bands.update(c.close)
        rsi, adx = self.rsi.update(c.close), self.adx.update(c)
        if band is None:
            return
        middle, upper, lower = band
        if c.close >= middle:
            yield self.leave(LONG)
        if c.close <= middle:
            yield self.leave(SHORT)
        if rsi is None or adx is None or adx >= 20 or not self.atr:
            return
        if c.close < lower and rsi < 30:
            yield self.enter(LONG, stop_distance=D("1.5") * self.atr)
        elif c.close > upper and rsi > 70:
            yield self.enter(SHORT, stop_distance=D("1.5") * self.atr)


class R5(OneCoin):
    """Five candles one way."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.rsi = WilderRsi(14)
        self.before: Decimal | None = None
        self.run = 0  # closes one way in a row: up is positive

    def candle(self, c: Candle) -> Iterable[Say]:
        rsi, before = self.rsi.update(c.close), self.before
        self.before = c.close
        if before is None:
            return
        if c.close > before:
            self.run = max(self.run, 0) + 1
        elif c.close < before:
            self.run = min(self.run, 0) - 1
        else:
            self.run = 0
        if rsi is None:
            return
        if self.run <= -5 and rsi < 25:
            yield self.enter(LONG)
        elif self.run >= 5 and rsi > 75:
            yield self.enter(SHORT)


class R6(WithAtr):
    """Capitulation day. Long only."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.window: deque[Candle] = deque(maxlen=20)

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        before = self.window[-1] if self.window else None
        self.window.append(c)
        if before is None or self.atr_before is None or len(self.window) < 20:
            return
        if (
            before.close - c.close >= 2 * self.atr_before
            and c.volume >= max(day.volume for day in self.window)
            and c.close >= c.low + (c.high - c.low) / 4
        ):
            yield self.enter(LONG)


# ---- volume ------------------------------------------------------------------------------


class WithVolume(WithAtr):
    """Keeps the median volume of the 48 candles before."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.volumes: deque[Decimal] = deque(maxlen=48)
        self.usual: Decimal | None = None

    def step(self, c: Candle) -> None:
        super().step(c)
        self.usual = median(self.volumes) if len(self.volumes) == 48 else None
        self.volumes.append(c.volume)


class U1(WithVolume):
    """Volume spike, with the candle."""

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        if self.usual is None or self.atr_before is None:
            return
        body, wide = c.close - c.open, c.high - c.low
        if c.volume < 3 * self.usual or not c.volume or not body:
            return
        if not self.atr_before <= abs(body) < 3 * self.atr_before:
            return
        if body > 0 and c.close >= c.high - wide / 4:
            yield self.enter(LONG)
        elif body < 0 and c.close <= c.low + wide / 4:
            yield self.enter(SHORT)


class U2(OneCoin):
    """Price high without a volume high."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.closes: deque[Decimal] = deque(maxlen=20)
        self.obvs: deque[Decimal] = deque(maxlen=20)

    def candle(self, c: Candle) -> Iterable[Say]:
        obv = self.obvs[-1] if self.obvs else D(0)
        if self.closes and c.close != self.closes[-1]:
            obv += c.volume if c.close > self.closes[-1] else -c.volume
        self.closes.append(c.close)
        self.obvs.append(obv)
        if len(self.closes) < 20:
            return
        if c.close >= max(self.closes) and obv < max(self.obvs):
            yield self.enter(SHORT)
        elif c.close <= min(self.closes) and obv > min(self.obvs):
            yield self.enter(LONG)


class U3(WithVolume):
    """Taker-buy share extreme."""

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        if self.usual is None or c.taker_buy is None or not c.volume:
            return
        if c.volume < D("1.5") * self.usual:
            return
        share = c.taker_buy / c.volume
        if share >= D("0.60"):
            yield self.enter(LONG)
        elif share <= D("0.40"):
            yield self.enter(SHORT)


# ---- levels ------------------------------------------------------------------------------


class FirstBreak(OneCoin):
    """The first close of the period above the high, or below the low, of the period
    before. The period is a UTC day or a week that starts on Monday."""

    DAYS = 1

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.days: dict[int, Candle] = {}
        self.period = -1
        self.done: set[int] = set()

    def also(self, timeframe: str, candle: Candle) -> None:
        self.days[candle.open_ms // DAY_MS] = candle
        self.days.pop(candle.open_ms // DAY_MS - 2 * self.DAYS - 1, None)

    def _start(self, day: int) -> int:
        return day if self.DAYS == 1 else day - (day + 3) % 7

    def candle(self, c: Candle) -> Iterable[Say]:
        start = self._start(c.open_ms // DAY_MS)
        if start != self.period:
            self.period, self.done = start, set()
        last = [self.days.get(day) for day in range(start - self.DAYS, start)]
        whole = [day for day in last if day is not None]
        if len(whole) < self.DAYS:
            return
        above = c.close > max(day.high for day in whole)
        below = c.close < min(day.low for day in whole)
        side = LONG if above else SHORT if below else 0
        if side and side not in self.done:
            self.done.add(side)
            yield self.enter(side)


class L1(FirstBreak):
    """Break of yesterday's high or low."""


class L3(FirstBreak):
    """Break of last week's high or low."""

    DAYS = 7


class L4(WithAtr):
    """Break and retest."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.high, self.low = (
            PriorExtreme(48, highest=True),
            PriorExtreme(48, highest=False),
        )
        self.waiting: list[tuple[int, Decimal, int]] = []  # side, level, candles since

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        high, low = self.high.update(c.high), self.low.update(c.low)
        still, fired = [], set()
        for side, level, age in self.waiting:
            if side * (c.close - level) < 0:
                continue  # it closed back through the level
            reach = c.low if side > 0 else c.high
            near = self.atr is not None and (
                side * (reach - level) <= D("0.25") * self.atr
            )
            if near and side * (c.close - level) > 0 and side * (c.close - c.open) > 0:
                fired.add(side)
            elif age < 11:
                still.append((side, level, age + 1))
        self.waiting = still
        for side in SIDES:
            if side in fired:
                yield self.enter(side)
        if high is not None and c.close > high:
            self.waiting.append((LONG, high, 0))
        if low is not None and c.close < low:
            self.waiting.append((SHORT, low, 0))


def value_area(quarters: Sequence[Candle]) -> tuple[Decimal, Decimal]:
    """VAL and VAH of a day, as library row L5 says. The same way of growing the area
    as ``practice_signals.rules.volume_profile``; the row height is 0.02% of the day's
    first open."""
    row = quarters[0].open * D("0.0002")
    volumes: dict[int, Decimal] = {}
    for c in quarters:
        first, last = int(c.low // row), int(c.high // row)
        part = c.volume / (last - first + 1)
        for index in range(first, last + 1):
            volumes[index] = volumes.get(index, D(0)) + part
    wanted = D("0.70") * sum(volumes.values(), D(0))
    top = bottom = min(volumes, key=lambda index: (-volumes[index], index))
    held, lowest, highest = volumes[top], min(volumes), max(volumes)
    while held < wanted and (bottom > lowest or top < highest):
        below = volumes.get(bottom - 1, D(0)) if bottom > lowest else None
        above = volumes.get(top + 1, D(0)) if top < highest else None
        if below is None or (above is not None and above >= below):
            top += 1
            held += above or D(0)
        else:
            bottom -= 1
            held += below
    return bottom * row, (top + 1) * row


class L5(OneCoin):
    """Value-area re-entry."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.quarters: dict[int, list[Candle]] = {}
        self.day_atr = DailyAtr()
        self.day = -1
        self.area: tuple[Decimal, Decimal] | None = None
        self.side = 0  # where today opened: below the area is LONG
        self.inside = 0
        self.done = False

    def also(self, timeframe: str, candle: Candle) -> None:
        if timeframe == "1d":
            self.day_atr.add(candle)
        elif timeframe == "15m":
            day = candle.open_ms // DAY_MS
            self.quarters.setdefault(day, []).append(candle)
            self.quarters.pop(day - 2, None)

    def _open(self, c: Candle, day: int) -> None:
        self.day, self.area, self.side = day, None, 0
        self.inside, self.done = 0, False
        yesterday = self.quarters.get(day - 1, [])
        if c.open_ms % DAY_MS or len(yesterday) < DAY_MS // QUARTER:
            return
        if not any(q.volume for q in yesterday):
            return
        self.area = val, vah = value_area(yesterday)
        self.side = LONG if c.open < val else SHORT if c.open > vah else 0

    def candle(self, c: Candle) -> Iterable[Say]:
        day = c.open_ms // DAY_MS
        if day != self.day:
            self._open(c, day)
        if self.area is None or not self.side or self.done:
            return
        val, vah = self.area
        self.inside = self.inside + 1 if val <= c.close <= vah else 0
        if self.inside < 2:
            return
        self.done = True
        wide = self.day_atr.value
        near, far = (val, vah) if self.side > 0 else (vah, val)
        if wide is None or self.side * (far / c.close - 1) < D("0.015"):
            return
        stop = near - self.side * wide / 4
        yield self.enter(self.side, stop=stop, target=far)


# ---- time of day and week ------------------------------------------------------------------


class D2(OneCoin):
    """Asia range broken in Europe."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.day, self.count = -1, 0
        self.high = self.low = D(0)

    def candle(self, c: Candle) -> Iterable[Say]:
        day, clock = divmod(c.open_ms, DAY_MS)
        if day != self.day:
            self.day, self.count = day, 0
        if clock < 7 * HOUR_MS:
            self.high = max(self.high, c.high) if self.count else c.high
            self.low = min(self.low, c.low) if self.count else c.low
            self.count += 1
        elif clock < 12 * HOUR_MS and self.count == 7 * HOUR_MS // QUARTER:
            if not self.low <= c.close <= self.high:
                self.count = 0  # once a day
                yield self.enter(LONG if c.close > self.high else SHORT)


class D3(OneCoin):
    """Weekend move faded on Monday. At Monday 03:00."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.day = DailyAtr()
        self.friday: tuple[int, Decimal] | None = None

    def also(self, timeframe: str, candle: Candle) -> None:
        self.day.add(candle)

    def candle(self, c: Candle) -> Iterable[Say]:
        now = c.close_ms
        if monday(now + 3 * DAY_MS) and at_hour(now, 21):
            self.friday = (now, c.close)
        if not (monday(now) and at_hour(now, 3)) or self.friday is None:
            return
        at, close = self.friday
        if at != now - 54 * HOUR_MS or self.day.value is None:
            return
        move = c.close / close - 1
        if move and abs(move) >= self.day.value / c.close:
            yield self.enter(LONG if move < 0 else SHORT)


class QuietHour(OneCoin):
    """Quiet opening hour: D4a. The others name another hour."""

    CITY, START = UTC_TIME, 0  # in 15m candles from the city's midnight

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.ranges: dict[int, Decimal] = {}  # by the city's day
        self.begin, self.today, self.count = -1, -1, 0
        self.high = self.low = D(0)
        self.live = False

    def candle(self, c: Candle) -> Iterable[Say]:
        day, _, clock = local(c.open_ms, self.CITY)
        if clock == self.START * QUARTER:
            self.begin, self.today, self.count = c.open_ms, day, 0
            self.live = False
        if self.begin < 0:
            return
        hour_end = self.begin + HOUR_MS
        if c.close_ms <= hour_end:
            self.high = max(self.high, c.high) if self.count else c.high
            self.low = min(self.low, c.low) if self.count else c.low
            self.count += 1
            if self.count == 4 and c.close_ms == hour_end:
                self._close_hour()
            return
        if not self.live or c.close_ms > hour_end + 12 * HOUR_MS:
            return
        if self.low <= c.close <= self.high:
            return
        self.live = False  # the first close outside decides
        side = LONG if c.close > self.high else SHORT
        edge, other = (self.high, self.low) if side > 0 else (self.low, self.high)
        yield self.enter(
            side,
            stop=other,
            target=edge + side * (self.high - self.low),
            until=hour_end + 12 * HOUR_MS,
        )

    def _close_hour(self) -> None:
        wide = self.high - self.low
        before = [self.ranges.get(self.today - k) for k in range(1, 21)]
        usual = [value for value in before if value is not None]
        self.live = len(usual) == 20 and wide <= median(usual) / 2
        self.ranges[self.today] = wide
        self.ranges.pop(self.today - 21, None)


class D4b(QuietHour):
    """The fixed 13:30 UTC window."""

    START = 13 * 4 + 2


# ---- funding, several coins, combinations ------------------------------------------------------


class F2(OneCoin):
    """Trend with funding on your side. Daily at 14:00."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.closes, self.rates = Closes(28), Rates()
        self.holds = 0

    def funding(self, at: int, rate: Decimal) -> None:
        self.rates.add(at, rate)

    def conditions(self, now: int) -> tuple[int, bool]:
        """The side of the 28-day return, and whether the funding condition of that
        side holds. No side when an input is missing."""
        change, mean = self.closes.change(now), self.rates.mean(now)
        if not change or mean is None:
            return 0, False
        if change > 0:
            return LONG, mean <= 0
        return SHORT, mean >= D("0.0003")

    def decide(self, now: int) -> int:
        """The side to enter now, or 0."""
        if self.closes.change(now) is None or self.rates.mean(now) is None:
            return 0  # nothing is said, and what held before is kept
        side, funded = self.conditions(now)
        before, self.holds = self.holds, side if funded else 0
        return self.holds if self.holds != before else 0

    def candle(self, c: Candle) -> Iterable[Say]:
        self.closes.add(c)
        if at_hour(c.close_ms, 14) and (side := self.decide(c.close_ms)):
            yield self.enter(side)


class HourlyCloses(Groups):
    """Groups ranked by the return over some days, on 1h closes."""

    DAYS = 7

    def __init__(self, coins: tuple[str, ...], timeframe: str) -> None:
        super().__init__(coins, timeframe)
        self.closes = {coin: Closes(self.DAYS) for coin in coins}

    def add(self, candles: Mapping[str, Candle]) -> None:
        for coin, c in candles.items():
            self.closes[coin].add(c)

    def changes(self, now: int) -> dict[str, Decimal]:
        return known({coin: self.closes[coin].change(now) for coin in self.coins})


class M4(HourlyCloses):
    """7-day strongest against weakest. Mondays at 14:00."""

    def moment(self, now: int, candles: Mapping[str, Candle]) -> Iterable[Say]:
        self.add(candles)
        if monday(now) and at_hour(now, 14):
            yield from self.regroup(self.changes(now))


class M5(HourlyCloses):
    """1-day losers against winners. Daily at 14:00."""

    DAYS = 1

    def moment(self, now: int, candles: Mapping[str, Candle]) -> Iterable[Say]:
        self.add(candles)
        if at_hour(now, 14):
            for coin, side in self.pick(self.changes(now)).items():
                yield Enter(coin, -side)


class M6(ManyCoins):
    """Break with company."""

    def __init__(self, coins: tuple[str, ...], timeframe: str) -> None:
        super().__init__(coins, timeframe)
        self.breaks = {coin: B1(coin, timeframe) for coin in coins}
        self.last: dict[tuple[str, int], int] = {}  # when it last broke, by side

    def moment(self, now: int, candles: Mapping[str, Candle]) -> Iterable[Say]:
        broke = []
        for coin, c in candles.items():
            for say in enters(self.breaks[coin].candle(c)):
                self.last[coin, say.side] = now
                broke.append(say)
        since = now - 5 * STEP[self.timeframe]
        for say in broke:
            company = sum(
                self.last.get((coin, say.side), -1) >= since
                for coin in self.coins
                if coin != say.coin
            )
            if company >= 4:
                yield say


class C1(B1):
    """Break with trend and volume."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.slow = Ema(200)
        self.volumes: deque[Decimal] = deque(maxlen=48)

    def candle(self, c: Candle) -> Iterable[Say]:
        slow = self.slow.update(c.close)
        usual = median(self.volumes) if len(self.volumes) == 48 else None
        self.volumes.append(c.volume)
        for say in enters(super().candle(c)):
            if slow is None or usual is None or c.volume < D("1.5") * usual:
                continue
            if c.volume and say.side * (c.close - slow) > 0:
                yield say


class C2(P2):
    """Pullback when funding is not crowded."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.rates = Rates()

    def funding(self, at: int, rate: Decimal) -> None:
        self.rates.add(at, rate)

    def candle(self, c: Candle) -> Iterable[Say]:
        mean = self.rates.mean(c.close_ms)
        for say in enters(super().candle(c)):
            if mean is None:
                continue
            if mean <= D("0.0002") if say.side == LONG else mean >= 0:
                yield say


class C3(R1):
    """Shock against the daily trend."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.day = DailyTrend()

    def also(self, timeframe: str, candle: Candle) -> None:
        self.day.add(candle)

    def candle(self, c: Candle) -> Iterable[Say]:
        for say in enters(super().candle(c)):
            if say.side == self.day.side:
                yield say


class C4(B2):
    """Squeeze break with the higher timeframe."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.name, self.higher = HIGHER[timeframe][0], Ema(50)

    def also(self, timeframe: str, candle: Candle) -> None:
        if timeframe == self.name:
            self.higher.update(candle.close)

    def candle(self, c: Candle) -> Iterable[Say]:
        line = self.higher.value
        for say in enters(super().candle(c)):
            if line is not None and say.side * (c.close - line) > 0:
                yield say


UP_TO_4H = ("15m", "1h", "4h")
FAST = ("15m", "1h")
SLOW = ("1h", "4h")
DAY = ("1d",)

PART_2: tuple[Signal, ...] = (
    Signal(
        "T2",
        "28-candle momentum",
        ALL,
        T2,
        own_exit=OwnExit(own_stop=False),
        long_trend=True,
        comparison=DAY,
        seen="1D: the tournament's 28-day momentum, 13 spot coins",
        warm_up={OWN: 30},
        part=2,
    ),
    Signal("T3", "ADX with direction", ALL, T3, warm_up={OWN: 29}, part=2),
    Signal(
        "T4",
        "Three timeframes agree",
        FAST,
        T4,
        also=("1h", "4h", "1d"),
        warm_up={OWN: 51, "4h": 50},
        part=2,
    ),
    Signal(
        "T5",
        "RSI momentum",
        ALL,
        T5,
        own_exit=OwnExit(own_stop=False),
        warm_up={OWN: 16},
        part=2,
    ),
    Signal("B2", "Squeeze break", ALL, B2, warm_up={OWN: 140}, part=2),
    Signal("B3", "Wide-range candle", ALL, B3, warm_up={OWN: 16}, part=2),
    Signal("B4", "Narrowest of seven, then a break", ALL, B4, warm_up={OWN: 8}, part=2),
    Signal(
        "P2",
        "Return to EMA20 in a strong trend",
        ALL,
        P2,
        warm_up={OWN: 200},
        part=2,
    ),
    Signal(
        "P3",
        "Turn with the daily trend",
        FAST,
        P3,
        also=DAY,
        warm_up={OWN: 27, "1d": 50},
        part=2,
    ),
    Signal(
        "R3",
        "Band extreme in a flat market",
        ALL,
        R3,
        own_exit=OwnExit(own_stop=True),
        comparison=("4h", "1d"),
        seen="4h: row 3, five spot coins; 1D: near twin of the tournament's band rule",
        warm_up={OWN: 28},
        part=2,
    ),
    Signal("R5", "Five candles one way", ALL, R5, warm_up={OWN: 15}, part=2),
    Signal("R6", "Capitulation day, long only", DAY, R6, warm_up={OWN: 20}, part=2),
    Signal("U1", "Volume spike, with the candle", ALL, U1, warm_up={OWN: 49}, part=2),
    Signal(
        "U2",
        "Price high without a volume high",
        ("1h", "4h", "1d"),
        U2,
        warm_up={OWN: 20},
        part=2,
    ),
    Signal(
        "U3",
        "Taker-buy share extreme",
        UP_TO_4H,
        U3,
        needs=(TAKER,),
        seen="Related: practice v1 uses this share at levels",
        warm_up={OWN: 49},
        part=2,
    ),
    Signal(
        "L1",
        "Break of yesterday's high or low",
        FAST,
        L1,
        also=DAY,
        warm_up={OWN: 1, "1d": 1},
        part=2,
    ),
    Signal(
        "L3",
        "Break of last week's high or low",
        SLOW,
        L3,
        also=DAY,
        defaults={"1h": 48, "4h": 48},
        warm_up={OWN: 1, "1d": 7},
        part=2,
    ),
    Signal(
        "L4",
        "Break and retest",
        UP_TO_4H,
        L4,
        seen="Related: IF1's break, on other candles",
        related_to="B1",
        warm_up={OWN: 50},
        part=2,
    ),
    Signal(
        "L5",
        "Value-area re-entry",
        FAST,
        L5,
        also=("15m", "1d"),
        own_exit=OwnExit(own_stop=True),
        seen="Related: practice v1 uses VAL and VAH for other patterns",
        warm_up={OWN: 1, "1d": 15},
        part=2,
    ),
    Signal(
        "D2",
        "Asia range broken in Europe",
        ("15m",),
        D2,
        warm_up={OWN: 29},
        part=2,
    ),
    Signal(
        "D3",
        "Weekend move faded, Monday 03:00",
        (FIXED,),
        D3,
        also=DAY,
        defaults={FIXED: 24},
        warm_up={OWN: 55, "1d": 15},
        part=2,
    ),
    Signal(
        "D4a",
        "Quiet opening hour, 00:00 UTC",
        ("15m",),
        QuietHour,
        own_exit=OwnExit(own_stop=True),
        warm_up={OWN: 20 * 96 + 5},
        part=2,
    ),
    Signal(
        "D4b",
        "Quiet opening hour, fixed 13:30 UTC window",
        ("15m",),
        D4b,
        own_exit=OwnExit(own_stop=True),
        warm_up={OWN: 20 * 96 + 5},
        part=2,
    ),
    Signal(
        "F2",
        "Trend with funding on your side, daily 14:00",
        (FIXED,),
        F2,
        seen="Related: the 28-day rule was read",
        warm_up={OWN: 28 * 24 + 1, FUNDING: 3},
        part=2,
    ),
    Signal(
        "M4",
        "7-day strongest and weakest, Mondays 14:00",
        (FIXED,),
        M4,
        own_exit=OwnExit(own_stop=False),
        long_trend=True,
        warm_up={OWN: 7 * 24 + 1},
        part=2,
    ),
    Signal(
        "M5",
        "1-day losers against winners, daily 14:00",
        (FIXED,),
        M5,
        defaults={FIXED: 24},
        warm_up={OWN: 25},
        part=2,
    ),
    Signal(
        "M6",
        "Break with company",
        SLOW,
        M6,
        seen="Related on 1h: IF1's break",
        related_to="B1",
        warm_up={OWN: 49},
        part=2,
    ),
    Signal(
        "C1",
        "Break with trend and volume",
        UP_TO_4H,
        C1,
        comparison=FAST,
        seen="15m and 1h: near twin of IF1's break, 13 perpetuals",
        warm_up={OWN: 200},
        part=2,
    ),
    Signal(
        "C2",
        "Pullback when funding is not crowded",
        SLOW,
        C2,
        warm_up={OWN: 200, FUNDING: 3},
        part=2,
    ),
    Signal(
        "C3",
        "Shock against the daily trend",
        UP_TO_4H,
        C3,
        also=DAY,
        warm_up={OWN: 49, "1d": 50},
        part=2,
    ),
    Signal(
        "C4",
        "Squeeze break with the higher timeframe",
        UP_TO_4H,
        C4,
        also=("1h", "4h", "1d"),
        warm_up={OWN: 140},
        part=2,
    ),
)
