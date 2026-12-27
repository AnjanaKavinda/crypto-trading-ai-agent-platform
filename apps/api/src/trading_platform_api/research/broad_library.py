"""`broad-signal-study-v1`: how a signal is written, and the library of them.

**To add a signal: write one class and one ``Signal`` line, and its test.** The class
sees each candle once, when it is complete, in order. It has no way to ask for a later
one, so it cannot look ahead.

    class Break(OneCoin):
        def __init__(self, coin):
            super().__init__(coin)
            self.high = PriorExtreme(48, highest=True)

        def candle(self, c):
            high = self.high.update(c.high)
            if high is not None and c.close > high:
                yield self.enter(LONG)

    Signal("B9", "48-candle break", ("15m", "1h"), Break, {"15m": 8, "1h": 24})

Ready-made indicators with the platform's own arithmetic: ``Ema``, ``WilderAtr``,
``WilderRsi`` and ``PriorExtreme`` in ``intraday_futures``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from trading_platform_api.research.broad_data import STEP, Candle, Market
from trading_platform_api.research.read_only_report import ReadOnlyError

LONG, SHORT = 1, -1
HOLDS = {  # hours. The approved text fixes 15m; the others only from and to
    "15m": (2, 4, 8, 24, 48),
    "1h": (4, 8, 24, 48, 120),
    "4h": (8, 24, 48, 120, 240),
    "1d": (24, 48, 72, 120, 240),
}


@dataclass(frozen=True, slots=True)
class Enter:
    """A signal. ``stop`` and ``target`` are prices of the signal's own exit;
    ``pair_stop`` is the same for a hedged trade: the move of the coin against the
    hedge, as a share, at which it ends."""

    coin: str
    side: int
    hedge: str | None = None
    stop: Decimal | None = None
    target: Decimal | None = None
    pair_stop: Decimal | None = None


@dataclass(frozen=True, slots=True)
class Leave:
    """The own exit of trades of this coin and side: its condition is met now."""

    coin: str
    side: int


Say = Enter | Leave


class ManyCoins:
    """A signal that looks at several coins together."""

    def __init__(self, coins: tuple[str, ...]) -> None:
        self.coins = coins

    def also(self, timeframe: str, candles: Mapping[str, Candle]) -> None:
        """Complete candles of the signal's other timeframes (``Signal.also``)."""

    def funding(self, at: int, rates: Mapping[str, Decimal]) -> None:
        """Funding rates just settled."""

    def moment(self, now: int, candles: Mapping[str, Candle]) -> Iterable[Say] | None:
        """The candles that are complete at ``now``. What to do, if anything."""
        raise NotImplementedError


class OneCoin:
    """A signal that looks at one coin. One object per coin."""

    def __init__(self, coin: str) -> None:
        self.coin = coin

    def also(self, timeframe: str, candle: Candle) -> None:
        """A complete candle of another timeframe, before ``candle`` is called."""

    def funding(self, at: int, rate: Decimal) -> None:
        """A funding rate just settled."""

    def candle(self, c: Candle) -> Iterable[Say] | None:
        raise NotImplementedError

    def enter(
        self, side: int, stop: Decimal | None = None, target: Decimal | None = None
    ) -> Enter:
        return Enter(self.coin, side, None, stop, target)

    def leave(self, side: int) -> Leave:
        return Leave(self.coin, side)


class EachCoin(ManyCoins):
    """Runs a ``OneCoin`` signal for every coin."""

    def __init__(self, coins: tuple[str, ...], make: Callable[[str], OneCoin]) -> None:
        super().__init__(coins)
        self.each = {coin: make(coin) for coin in coins}

    def also(self, timeframe: str, candles: Mapping[str, Candle]) -> None:
        for coin, candle in candles.items():
            self.each[coin].also(timeframe, candle)

    def funding(self, at: int, rates: Mapping[str, Decimal]) -> None:
        for coin, rate in rates.items():
            self.each[coin].funding(at, rate)

    def moment(self, now: int, candles: Mapping[str, Candle]) -> Iterable[Say]:
        for coin, candle in candles.items():
            yield from self.each[coin].candle(candle) or ()


@dataclass(frozen=True)
class OwnExit:
    """The signal's own exit, one more column beside the holds.

    ``limit``: the longest hold in hours. Without a stop of its own the standard stop
    applies, reckoned for this hold. ``None`` needs a stop of its own."""

    limit: int | None
    own_stop: bool = False

    def __post_init__(self) -> None:
        if self.limit is None and not self.own_stop:
            raise ReadOnlyError("LIBRARY: an own exit needs a limit or its own stop")


@dataclass(frozen=True)
class Signal:
    code: str
    name: str
    timeframes: tuple[str, ...]
    formula: type[OneCoin] | type[ManyCoins]
    default_hold: Mapping[str, int]  # used for a rare unit (section 7)
    also: tuple[str, ...] = ()  # other timeframes it reads
    own_exit: OwnExit | None = None
    comparison: bool = False  # shown, never picked
    seen: str = ""  # where it, or a near twin, was read on the unseen window
    part: int = 1
    holds: Mapping[str, tuple[int, ...]] = field(default_factory=lambda: HOLDS)

    def __post_init__(self) -> None:
        for timeframe in self.timeframes:
            if self.default_hold.get(timeframe) not in self.holds[timeframe]:
                raise ReadOnlyError(
                    f"LIBRARY: {self.code} needs a default hold on {timeframe}, one"
                    " of the holds"
                )
        if unknown := {*self.timeframes, *self.also} - set(STEP):
            raise ReadOnlyError(f"LIBRARY: {self.code}: unknown {sorted(unknown)}")

    def start(self, coins: tuple[str, ...]) -> ManyCoins:
        if issubclass(self.formula, OneCoin):
            return EachCoin(coins, self.formula)
        return self.formula(coins)


# The library, version 1. Empty until the library file is approved: the formulas of
# part 1 come from that file and from nowhere else.
LIBRARY: tuple[Signal, ...] = ()
LIBRARY_FILE = Path("docs/research/data/broad-signal-library-v1.md")
LIBRARY_SHA256: str | None = None
LIBRARY_APPROVAL: str | None = None  # the address of the owner's yes


def require(library: Path) -> str:
    """Before any real file is opened and any real result exists."""
    if LIBRARY_SHA256 is None or LIBRARY_APPROVAL is None or not LIBRARY:
        raise ReadOnlyError(
            "LIBRARY_NOT_APPROVED: no real result before the owner has approved the"
            " library file and its hash is pinned"
        )
    if hashlib.sha256(library.read_bytes()).hexdigest() != LIBRARY_SHA256:
        raise ReadOnlyError("WRONG_LIBRARY: not the approved library file")
    return LIBRARY_SHA256


def require_for(market: Market, signals: Iterable[Signal], library: Path) -> None:
    """The same guard inside the engine, whoever calls it."""
    if market.synthetic:
        return
    require(library)
    if any(signal not in LIBRARY for signal in signals):
        raise ReadOnlyError("NOT_IN_LIBRARY: a signal outside the approved library")
