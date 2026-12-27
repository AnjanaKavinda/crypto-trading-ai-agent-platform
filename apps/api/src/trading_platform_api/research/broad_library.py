"""`broad-signal-study-v1`: how a signal is written.

**To add a signal: write one class and one ``Signal`` line in ``broad_signals``, and its
test.** The class sees each candle once, when it is complete, in order. It has no way to ask for a later
one, so it cannot look ahead.

    class Break(OneCoin):
        def __init__(self, coin, timeframe):
            super().__init__(coin, timeframe)
            self.high = PriorExtreme(48, highest=True)

        def candle(self, c):
            high = self.high.update(c.high)
            if high is not None and c.close > high:
                yield self.enter(LONG)

    Signal("B9", "48-candle break", ("15m", "1h"), Break)

Ready-made indicators with the platform's own arithmetic: ``Ema``, ``WilderAtr``,
``WilderRsi`` and ``PriorExtreme`` in ``intraday_futures``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from trading_platform_api.research.broad_data import STEP, Candle
from trading_platform_api.research.read_only_report import ReadOnlyError

LONG, SHORT = 1, -1
FIXED = "fixed time"  # decided at one time of the day or week, on 1h candles
OWN, FUNDING = "own", "funding"
TIMEFRAMES = ("15m", "1h", "4h", "1d", FIXED)
# Library, section A: rules 5 and 6. In hours.
HOLDS = {
    "15m": (2, 4, 8, 24, 48),
    "1h": (4, 8, 24, 48, 120),
    "4h": (8, 24, 48, 120, 240),
    "1d": (24, 48, 120, 240),
    FIXED: (24, 48, 120, 240),
}
LONG_TREND, LONG_TREND_STOP = 90 * 24, 10 * 24  # addendum 1, section C
DEFAULT_HOLD = {"15m": 8, "1h": 24, "4h": 48, "1d": 120, FIXED: 120}


def clock(timeframe: str) -> str:
    """The candles at whose close the signal is judged."""
    return "1h" if timeframe == FIXED else timeframe


@dataclass(frozen=True, slots=True)
class Enter:
    """A signal. Everything after ``hedge`` belongs to the signal's own exit alone.

    ``stop`` and ``target`` are prices; ``stop_distance`` is the same stop as a
    distance from the entry price; ``pair_stop`` is that of a hedged trade: how far,
    as a share, the coin may move against its hedge. ``until``: the time at which the
    own exit ends the trade in any case."""

    coin: str
    side: int
    hedge: str | None = None
    stop: Decimal | None = None
    stop_distance: Decimal | None = None
    pair_stop: Decimal | None = None
    target: Decimal | None = None
    until: int | None = None


@dataclass(frozen=True, slots=True)
class Leave:
    """The own exit of trades of this coin and side: its condition is met now."""

    coin: str
    side: int


Say = Enter | Leave


class ManyCoins:
    """A signal that looks at several coins together."""

    def __init__(self, coins: tuple[str, ...], timeframe: str) -> None:
        self.coins, self.timeframe = coins, timeframe

    def also(self, timeframe: str, candles: Mapping[str, Candle]) -> None:
        """Complete candles of the signal's other timeframes (``Signal.also``)."""

    def funding(self, at: int, rates: Mapping[str, Decimal]) -> None:
        """Funding rates just settled."""

    def moment(self, now: int, candles: Mapping[str, Candle]) -> Iterable[Say] | None:
        """The candles that are complete at ``now``. What to do, if anything."""
        raise NotImplementedError


class OneCoin:
    """A signal that looks at one coin. One object per coin."""

    def __init__(self, coin: str, timeframe: str) -> None:
        self.coin, self.timeframe = coin, timeframe

    def also(self, timeframe: str, candle: Candle) -> None:
        """A complete candle of another timeframe, before ``candle`` is called."""

    def funding(self, at: int, rate: Decimal) -> None:
        """A funding rate just settled."""

    def candle(self, c: Candle) -> Iterable[Say] | None:
        raise NotImplementedError

    def enter(
        self,
        side: int,
        *,
        stop: Decimal | None = None,
        stop_distance: Decimal | None = None,
        target: Decimal | None = None,
        until: int | None = None,
    ) -> Enter:
        return Enter(
            self.coin,
            side,
            stop=stop,
            stop_distance=stop_distance,
            target=target,
            until=until,
        )

    def leave(self, side: int) -> Leave:
        return Leave(self.coin, side)


class EachCoin(ManyCoins):
    """Runs a ``OneCoin`` signal for every coin."""

    def __init__(
        self, coins: tuple[str, ...], timeframe: str, make: type[OneCoin]
    ) -> None:
        super().__init__(coins, timeframe)
        self.each = {coin: make(coin, timeframe) for coin in coins}

    def also(self, timeframe: str, candles: Mapping[str, Candle]) -> None:
        for coin, candle in candles.items():
            if coin in self.each:
                self.each[coin].also(timeframe, candle)

    def funding(self, at: int, rates: Mapping[str, Decimal]) -> None:
        for coin, rate in rates.items():
            if coin in self.each:
                self.each[coin].funding(at, rate)

    def moment(self, now: int, candles: Mapping[str, Candle]) -> Iterable[Say]:
        for coin, candle in candles.items():
            if coin in self.each:
                yield from self.each[coin].candle(candle) or ()


@dataclass(frozen=True)
class OwnExit:
    """The signal's own exit, one more column beside the holds (section A, rule 7).

    The trade ends at the own exit, at the own stop (or else the standard stop for the
    default hold), after ``candles`` candles if given, or at the longest hold shown.
    ``at_default``: it has a stop of its own and no other own exit, so it ends at its
    default hold instead (issuecomment-8114727313, point 3)."""

    own_stop: bool
    candles: int | None = None
    at_default: bool = False
    stop_hours: int | None = None  # the standard stop for this hold, not the default's
    is_default: bool = (
        False  # a rare unit uses this column (D8, issuecomment-8121600598)
    )


@dataclass(frozen=True)
class Signal:
    code: str
    name: str
    timeframes: tuple[str, ...]
    formula: type[OneCoin] | type[ManyCoins]
    also: tuple[str, ...] = ()  # other timeframes it reads
    own_exit: OwnExit | None = None
    comparison: tuple[str, ...] = ()  # on these timeframes: shown, never picked
    seen: str = ""  # where it, or a near twin, was read on the unseen window
    defaults: Mapping[str, int] = field(default_factory=dict)  # not the standard ones
    # How much it needs before its first word: candles by timeframe, OWN for its own,
    # FUNDING for settlements. A coin counts only from then on.
    warm_up: Mapping[str, int] = field(default_factory=lambda: {OWN: 1})
    part: int = 1  # 1 and 2 of the library, 3 for addendum 1
    control: bool = False  # shows what a condition adds: never picked
    coin: str | None = None  # bound to this coin alone
    long_trend: bool = False  # one more column: its own exit, 90 days at most
    needs: tuple[str, ...] = ()  # data beyond candles and funding
    # Related to a signal of this library: the share of its candles that coincide is
    # reported, without any outcome.
    related_to: str | None = None

    def __post_init__(self) -> None:
        named = {*self.timeframes, *self.comparison, *self.defaults}
        if named != set(self.timeframes) or not named <= set(TIMEFRAMES):
            raise ReadOnlyError(f"LIBRARY: {self.code}: a wrong timeframe")
        if not {*self.also, *self.warm_up} <= {*STEP, OWN, FUNDING}:
            raise ReadOnlyError(f"LIBRARY: {self.code}: a wrong timeframe to read")
        if self.long_trend and self.own_exit is None:
            raise ReadOnlyError(f"LIBRARY: {self.code}: a long trend needs an own exit")

    def default_hold(self, timeframe: str) -> int:
        return self.defaults.get(timeframe, DEFAULT_HOLD[timeframe])

    def start(self, coins: tuple[str, ...], timeframe: str) -> ManyCoins:
        if self.coin is not None:
            coins = tuple(coin for coin in coins if coin == self.coin)
        if issubclass(self.formula, OneCoin):
            return EachCoin(coins, timeframe, self.formula)
        return self.formula(coins, timeframe)
