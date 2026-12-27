"""`broad-signal-study-v1`: signal library, version 1. Part 1 of 2, 12 signals.

Written from the approved library texts (``TEXTS``), section C, and from nowhere else.
The short entry is the mirror of the long one, so each formula is written once and
turned round with ``side``. Signals of part 2 are added in the same way after the
owner's yes to its run.

To add one: a class here, a line in ``LIBRARY``, a test. See ``broad_library``.
"""

from __future__ import annotations

import hashlib
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from statistics import median

from trading_platform_api.research.broad_data import DAY_MS, STEP, Candle, Market
from trading_platform_api.research.broad_library import (
    FIXED,
    FUNDING,
    LONG,
    OWN,
    SHORT,
    Enter,
    Leave,
    ManyCoins,
    OneCoin,
    OwnExit,
    Say,
    Signal,
    clock,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.intraday_futures import (
    Ema,
    PriorExtreme,
    WilderAtr,
    WilderRsi,
)
from trading_platform_api.research.read_only_report import ReadOnlyError
from trading_platform_api.research.xs_trend import CANDIDATES, score

D = Decimal
BTC = "BTCUSDT"


def monday(at: int) -> bool:
    """1970-01-01 was a Thursday."""
    return (at // DAY_MS + 3) % 7 == 0


def at_hour(at: int, hour: int) -> bool:
    return at % DAY_MS == hour * HOUR_MS


class WithAtr(OneCoin):
    """Keeps the ATR(14) of the signal's candles: now, and one candle before."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self._atr = WilderAtr(14)
        self.atr: Decimal | None = None
        self.atr_before: Decimal | None = None

    def step(self, c: Candle) -> None:
        self.atr_before = self.atr
        self.atr = self._atr.update(c.high, c.low, c.close)


class DailyAtr:
    """ATR(1D) of the last finished day."""

    def __init__(self) -> None:
        self._atr = WilderAtr(14)
        self.value: Decimal | None = None

    def add(self, c: Candle) -> None:
        self.value = self._atr.update(c.high, c.low, c.close)


class Closes:
    """The closes of the last days on 1h candles, by the time of the close."""

    def __init__(self, days: int) -> None:
        self.span = days * DAY_MS
        self.found: dict[int, Decimal] = {}

    def add(self, c: Candle) -> None:
        self.found[c.close_ms] = c.close
        self.found.pop(c.close_ms - self.span - HOUR_MS, None)

    def change(self, now: int) -> Decimal | None:
        """The close now ÷ the close ``days`` earlier − 1."""
        new, old = self.found.get(now), self.found.get(now - self.span)
        return None if new is None or old is None else new / old - 1


class R1(WithAtr):
    """Shock fade."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.volumes: deque[Decimal] = deque(maxlen=48)

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        if self.atr_before is not None and len(self.volumes) == 48:
            fall = c.open - c.close
            if (
                abs(fall) >= 3 * self.atr_before
                and fall
                and c.volume >= 3 * median(self.volumes)
            ):
                yield self.enter(LONG if fall > 0 else SHORT)
        self.volumes.append(c.volume)


class D1(OneCoin):
    """US-window follow-through. On 1h candles, at 15:00."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.day = DailyAtr()
        self.noon: tuple[int, Decimal] | None = None

    def also(self, timeframe: str, candle: Candle) -> None:
        self.day.add(candle)

    def candle(self, c: Candle) -> Iterable[Say]:
        if at_hour(c.open_ms, 12):
            self.noon = (c.open_ms, c.open)
        if not at_hour(c.close_ms, 15) or self.day.value is None:
            return
        if self.noon is None or self.noon[0] != c.close_ms - 3 * HOUR_MS:
            return
        move = c.close / self.noon[1] - 1
        if move and abs(move) >= D("0.5") * self.day.value / c.close:
            yield self.enter(
                LONG if move > 0 else SHORT, until=c.close_ms + 12 * HOUR_MS
            )


class M1(ManyCoins):
    """Laggard catch-up: the two coins furthest behind BTC, against BTC."""

    LEAST = {"15m": D("0.005"), "1h": D("0.01"), "4h": D("0.02")}

    def moment(self, now: int, candles: Mapping[str, Candle]) -> Iterable[Say]:
        if BTC not in candles:
            return
        moves = {coin: c.close / c.open - 1 for coin, c in candles.items()}
        b = moves.pop(BTC)
        if abs(b) < self.LEAST[self.timeframe]:
            return
        side = LONG if b > 0 else SHORT
        behind = [coin for coin in moves if side * moves[coin] <= abs(b) / 4]
        for coin in sorted(behind, key=lambda coin: (side * moves[coin], coin))[:2]:
            yield Enter(coin, side, hedge=BTC, pair_stop=abs(b))


class F1(OneCoin):
    """Crowding fade. Daily at 14:00."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.rates: deque[tuple[int, Decimal]] = deque(maxlen=3)

    def funding(self, at: int, rate: Decimal) -> None:
        self.rates.append((at, rate))

    def candle(self, c: Candle) -> Iterable[Say]:
        if not at_hour(c.close_ms, 14) or len(self.rates) < 3:
            return
        if self.rates[0][0] <= c.close_ms - DAY_MS:
            return  # a settlement is missing: these are not the last three
        mean = sum((rate for _, rate in self.rates), D(0)) / 3
        if abs(mean) >= D("0.0004"):
            yield self.enter(LONG if mean < 0 else SHORT)


class U4(OneCoin):
    """Trend with volume. Mondays at 14:00."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.day, self.closes = DailyAtr(), Closes(28)
        self.volumes: deque[tuple[int, Decimal]] = deque(maxlen=28 * 24)
        self.holds = 0  # the side that held on the last Monday

    def also(self, timeframe: str, candle: Candle) -> None:
        self.day.add(candle)

    def candle(self, c: Candle) -> Iterable[Say]:
        self.closes.add(c)
        self.volumes.append((c.open_ms, c.volume))
        if not (monday(c.close_ms) and at_hour(c.close_ms, 14)):
            return
        change = self.closes.change(c.close_ms)
        whole = self.volumes[0][0] == c.close_ms - 28 * DAY_MS
        if change is None or not whole or self.day.value is None:
            return  # an input is missing: nothing is said this Monday
        volumes = [volume for _, volume in self.volumes]
        growing = sum(volumes[-7 * 24 :], D(0)) / 7 >= sum(volumes, D(0)) / 28
        side = 0 if not change or not growing else LONG if change > 0 else SHORT
        if self.holds and side != self.holds:
            yield self.leave(self.holds)
        if side and side != self.holds:
            yield self.enter(side, stop_distance=3 * self.day.value)
        self.holds = side


class M2(ManyCoins):
    """Relative overreaction against BTC. Daily at 14:00."""

    def __init__(self, coins: tuple[str, ...], timeframe: str) -> None:
        super().__init__(coins, timeframe)
        self.closes = {coin: Closes(1) for coin in coins}

    def moment(self, now: int, candles: Mapping[str, Candle]) -> Iterable[Say]:
        for coin, c in candles.items():
            self.closes[coin].add(c)
        if not at_hour(now, 14):
            return
        moves = {coin: self.closes[coin].change(now) for coin in self.coins}
        b = moves.pop(BTC, None)
        if b is None:
            return
        for coin, move in moves.items():
            if move is not None and abs(b - move) >= D("0.08"):
                side = LONG if move < b else SHORT
                yield Enter(coin, side, hedge=BTC, pair_stop=abs(b - move) / 2)


class B1(WithAtr):
    """48-candle break: IF1's rule I1."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.high48 = PriorExtreme(48, highest=True)
        self.low48 = PriorExtreme(48, highest=False)
        self.high24 = PriorExtreme(24, highest=True)
        self.low24 = PriorExtreme(24, highest=False)

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        high48, low48 = self.high48.update(c.high), self.low48.update(c.low)
        high24, low24 = self.high24.update(c.high), self.low24.update(c.low)
        if low24 is not None and c.close < low24:
            yield self.leave(LONG)
        if high24 is not None and c.close > high24:
            yield self.leave(SHORT)
        if high48 is None or low48 is None or self.atr is None:
            return
        if c.close > high48:
            yield self.enter(LONG, stop_distance=2 * self.atr)
        elif c.close < low48:
            yield self.enter(SHORT, stop_distance=2 * self.atr)


class P1(WithAtr):
    """RSI(2) dip in a trend: IF1's rule I2."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.ema200, self.ema10, self.rsi2 = Ema(200), Ema(10), WilderRsi(2)
        self.before: tuple[Decimal, Decimal | None] | None = None

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        slow, fast = self.ema200.update(c.close), self.ema10.update(c.close)
        rsi, before = self.rsi2.update(c.close), self.before
        self.before = (c.close, fast)
        if before is not None and before[1] is not None and fast is not None:
            if before[0] <= before[1] and c.close > fast:
                yield self.leave(LONG)
            if before[0] >= before[1] and c.close < fast:
                yield self.leave(SHORT)
        if slow is None or rsi is None or self.atr is None:
            return
        if c.close > slow and rsi < 10:
            yield self.enter(LONG, stop_distance=2 * self.atr)
        elif c.close < slow and rsi > 90:
            yield self.enter(SHORT, stop_distance=2 * self.atr)


class R2(WithAtr):
    """VWAP band: IF1's rule I3."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.ema200 = Ema(200)  # on 1h candles
        self.level: Decimal | None = None
        self.slope: Decimal | None = None
        self.day, self.value, self.volume = -1, D(0), D(0)

    def also(self, timeframe: str, candle: Candle) -> None:
        level, before = self.ema200.update(candle.close), self.level
        self.slope = None if level is None or before is None else level - before
        self.level = level

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        day = c.open_ms // DAY_MS
        if day != self.day:
            self.day, self.value, self.volume = day, D(0), D(0)
        self.value += (c.high + c.low + c.close) / 3 * c.volume
        self.volume += c.volume
        if not self.volume:
            return
        vwap = self.value / self.volume
        if c.close >= vwap:
            yield self.leave(LONG)
        if c.close <= vwap:
            yield self.leave(SHORT)
        # IF1 takes no signal from the day's last candle.
        if self.atr is None or self.slope is None or c.close_ms % DAY_MS == 0:
            return
        until = (day + 1) * DAY_MS
        distance = D("1.5") * self.atr
        if c.close < vwap - 2 * self.atr and self.slope >= 0:
            yield self.enter(LONG, stop_distance=distance, until=until)
        elif c.close > vwap + 2 * self.atr and self.slope <= 0:
            yield self.enter(SHORT, stop_distance=distance, until=until)


class R4(WithAtr):
    """Sweep and reclaim: the candle pattern of practice setup S2."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.size = STEP[clock(timeframe)]
        self.window: deque[Candle] = deque(maxlen=2 * DAY_MS // self.size)
        self.days: dict[int, Candle] = {}

    def also(self, timeframe: str, candle: Candle) -> None:
        # At a day's last close the day itself is finished too: keep both.
        self.days[candle.open_ms] = candle
        self.days.pop(candle.open_ms - 2 * DAY_MS, None)

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        window, room = self.window, self.atr_before
        if window and room is not None and window[-1].close_ms == c.open_ms:
            yesterday = self.days.get(c.open_ms - c.open_ms % DAY_MS - DAY_MS)
            whole = window[0].open_ms == c.open_ms - 2 * DAY_MS
            lows = [yesterday.low] if yesterday else []
            highs = [yesterday.high] if yesterday else []
            if whole:
                lows.append(min(bar.low for bar in window))
                highs.append(max(bar.high for bar in window))
            before = window[-1].close
            if any(
                before > low and c.low < low < c.close and low - c.low <= room
                for low in lows
            ):
                yield self.enter(LONG)
            if any(
                before < high and c.high > high > c.close and c.high - high <= room
                for high in highs
            ):
                yield self.enter(SHORT)
        window.append(c)


class T1(WithAtr):
    """EMA20 crosses EMA50: the earlier trend rule in ``strategy``."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.fast, self.slow = Ema(20), Ema(50)
        self.gap: Decimal | None = None

    def candle(self, c: Candle) -> Iterable[Say]:
        self.step(c)
        fast, slow = self.fast.update(c.close), self.slow.update(c.close)
        before = self.gap
        self.gap = None if fast is None or slow is None else fast - slow
        if before is None or self.gap is None:
            return
        side = 0
        if before <= 0 < self.gap:
            side = LONG
        elif before >= 0 > self.gap:
            side = SHORT
        if side:
            yield self.leave(-side)
            if self.atr:
                yield self.enter(side, stop_distance=2 * self.atr)


class M3(ManyCoins):
    """28-day strongest and weakest, with XS-28's own score. Mondays at 00:00."""

    XS28 = next(one for one in CANDIDATES if one.candidate_id == "XS-28")
    EACH = 2

    def __init__(self, coins: tuple[str, ...], timeframe: str) -> None:
        super().__init__(coins, timeframe)
        self.days: dict[str, dict[int, Decimal]] = {coin: {} for coin in coins}
        self.group: dict[str, int] = {}

    def also(self, timeframe: str, candles: Mapping[str, Candle]) -> None:
        for coin, c in candles.items():
            self.days[coin][c.open_ms] = c.close
            self.days[coin].pop(c.open_ms - 40 * DAY_MS, None)

    def moment(self, now: int, candles: Mapping[str, Candle]) -> Iterable[Say]:
        if not (monday(now) and at_hour(now, 0)):
            return
        scores = {}
        for coin in sorted(self.coins):
            found = score(self.days[coin], now, self.XS28)
            if found is not None:
                scores[coin] = found
        if len(scores) < 2 * self.EACH:
            return
        # As in XS-28, a tie goes to the first name for a long, the last for a short.
        strong = sorted(scores, key=lambda coin: -scores[coin])[: self.EACH]
        weak = sorted(reversed(list(scores)), key=lambda coin: scores[coin])[
            : self.EACH
        ]
        group = dict.fromkeys(strong, LONG) | dict.fromkeys(weak, SHORT)
        for coin, side in self.group.items():
            if group.get(coin) != side:
                yield Leave(coin, side)
        for coin, side in group.items():
            if self.group.get(coin) != side:
                yield Enter(coin, side)
        self.group = group


ALL = ("15m", "1h", "4h", "1d")
IF1 = "IF1, rows 19-24: 15m and 1h, the whole window, 13 perpetuals"

LIBRARY: tuple[Signal, ...] = (
    Signal("R1", "Shock fade", ALL, R1, warm_up={OWN: 49}),
    Signal(
        "D1",
        "US-window follow-through, 15:00",
        (FIXED,),
        D1,
        warm_up={"1d": 15},
        also=("1d",),
        own_exit=OwnExit(own_stop=False),
        defaults={FIXED: 8},
    ),
    Signal(
        "M1",
        "Laggard catch-up against BTC",
        ("15m", "1h", "4h"),
        M1,
        own_exit=OwnExit(own_stop=True, at_default=True),
        defaults={"15m": 4, "1h": 4, "4h": 8},
    ),
    Signal(
        "F1",
        "Crowding fade, daily 14:00",
        (FIXED,),
        F1,
        defaults={FIXED: 48},
        warm_up={FUNDING: 3},
    ),
    Signal(
        "U4",
        "Trend with volume, Mondays 14:00",
        (FIXED,),
        U4,
        warm_up={OWN: 28 * 24 + 1, "1d": 15},
        also=("1d",),
        own_exit=OwnExit(own_stop=True),
        comparison=(FIXED,),
        seen="Near twin of the tournament's 28-day momentum: 13 spot coins to"
        " 2025-05-11, five to 2026-11-25",
    ),
    Signal(
        "M2",
        "Relative overreaction against BTC, daily 14:00",
        (FIXED,),
        M2,
        warm_up={OWN: 25},
        own_exit=OwnExit(own_stop=True, at_default=True),
        defaults={FIXED: 48},
    ),
    Signal(
        "B1",
        "48-candle break",
        ALL,
        B1,
        warm_up={OWN: 49},
        own_exit=OwnExit(own_stop=True),
        comparison=("15m", "1h", "1d"),
        seen=f"{IF1}; 1D: near twin of the tournament's 20-day break, 13 spot coins",
    ),
    Signal(
        "P1",
        "RSI(2) dip in a trend",
        ALL,
        P1,
        warm_up={OWN: 200},
        own_exit=OwnExit(own_stop=True, candles=24),
        comparison=("15m", "1h", "1d"),
        seen=f"{IF1}; 1D: near twin of the tournament's RSI(2) rule, 13 spot coins",
    ),
    Signal(
        "R2",
        "VWAP band",
        ("15m", "1h"),
        R2,
        warm_up={OWN: 15, "1h": 201},
        also=("1h",),
        own_exit=OwnExit(own_stop=True),
        comparison=("15m", "1h"),
        seen=IF1,
    ),
    Signal(
        "R4",
        "Sweep and reclaim",
        ("15m", "1h", "4h"),
        R4,
        warm_up={OWN: 16, "1d": 1},
        also=("1d",),
        comparison=("15m", "1h", "4h"),
        seen="Practice signals v1, rows 54-56 and 68: the whole window, nine coins,"
        " AVAX and LINK among them",
    ),
    Signal(
        "T1",
        "EMA20 crosses EMA50",
        ALL,
        T1,
        warm_up={OWN: 51},
        own_exit=OwnExit(own_stop=True),
        comparison=("4h", "1d"),
        seen="4h: row 1, five spot coins; 1D: F-VT (BTC, ETH perpetuals to 2026-12-04)"
        " and the spot tournament",
    ),
    Signal(
        "M3",
        "28-day strongest and weakest, Mondays 00:00",
        (FIXED,),
        M3,
        warm_up={"1d": 30},
        also=("1d",),
        own_exit=OwnExit(own_stop=False),
        seen="Not read in the window. Its result on 2021-2024 is known (rows 25-27,"
        " failed)",
    ),
)

APPROVAL = "issuecomment-8112758100"
TEXTS = {
    "broad-signal-study-v1-prereg.md": (
        "issuecomment-8112502059",
        "0a0028e3ede8234c889eb24b7d774871e820b6c944a5bce2bb718d17f4e9b877",  # pragma: allowlist secret
    ),
    "broad-signal-library-v1-part-1.md": (
        "issuecomment-8112656566",
        "075fddd023eb752b2e6f6fb5815c2d46ced47080d5050c1183cca003647949e3",  # pragma: allowlist secret
    ),
    "broad-signal-library-v1-part-2.md": (
        "issuecomment-8112688179",
        "15c3785d983dbe6a3bcea67299349f1bdd2e2077eb8636c0dd97a78e82f15e5c",  # pragma: allowlist secret
    ),
    "broad-signal-library-v1-approval.md": (
        APPROVAL,
        "c654559cf2da331b1025660cf775d05b50b42a36d27b9edc6a3f0768fafa47b4",  # pragma: allowlist secret
    ),
}
TEXTS_FOLDER = Path("docs/research/data")


def require(folder: Path) -> None:
    """Before any real file is opened and any real result exists: the study text and
    both parts of the library are there, exactly as the owner approved them."""
    for name, (_, sha) in TEXTS.items():
        path = folder / name
        if not path.is_file():
            raise ReadOnlyError(f"LIBRARY_NOT_APPROVED: {name} is not here")
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ReadOnlyError(f"WRONG_LIBRARY: {name} is not the approved text")


def require_for(market: Market, signals: Sequence[Signal], folder: Path) -> None:
    """The same guard inside the engine, whoever calls it."""
    if market.synthetic:
        return
    require(folder)
    if any(signal not in LIBRARY for signal in signals):
        raise ReadOnlyError("NOT_IN_LIBRARY: a signal outside the approved library")
