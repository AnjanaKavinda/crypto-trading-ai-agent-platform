"""`broad-signal-study-v1`: the candles and funding that the screen may see.

Prices are kept as whole numbers (price x 10^8) in compact arrays, about 60 MB for
seven coins, and handed out as exact ``Decimal`` candles one at a time.

**Guards.** Files are opened only after the library file is approved and pinned
(``broad_library.require``); a check coin is refused; and only the bytes before
2025-01-01 are read, checked against the hash of the file check. ``Tape`` itself
refuses a row from 2025 on, so no other way in exists either. The one exception is
the sealed read (``broad_sealed``), which brings its own ``Limits``.
"""

from __future__ import annotations

import hashlib
import json
from array import array
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research.broad_files import (
    DESIGN_COINS,
    SCREEN_END,
    STUDY,
    ms,
    stamp,
    too_few,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
MINUTE_MS = 60_000
DAY_MS = 24 * HOUR_MS
STEP = {
    "15m": 15 * MINUTE_MS,
    "1h": HOUR_MS,
    "4h": 4 * HOUR_MS,
    "1d": DAY_MS,
}
QUARTER = STEP["15m"]
PRICE_DIGITS, VOLUME_DIGITS = 8, 6
SCREEN_START = ms("2020-07-01")  # the first entry of the screen


@dataclass(frozen=True)
class Limits:
    """Which coins a market may hold, and the times of its entries and rows."""

    coins: tuple[str, ...]
    start: int  # no entry before it
    end: int  # no row from here on


SCREEN = Limits(DESIGN_COINS, SCREEN_START, SCREEN_END)
TAKER, SPOT = "taker-buy volume", "spot candles"
NO_LOW = 2**62  # a missing candle: never the lowest low, never the highest high


@dataclass(frozen=True, slots=True)
class Candle:
    open_ms: int
    close_ms: int  # the moment it is complete: the next candle's open
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    taker_buy: Decimal | None
    # Taker-buy share of the same coin's spot candle at the same time.
    spot_share: Decimal | None = None


def _whole(text: str, digits: int) -> int:
    value = D(text).scaleb(digits)
    number = int(value)
    if number != value or not 0 <= number < NO_LOW:
        raise ReadOnlyError(f"BAD_NUMBER: more than {digits} decimals, or too large")
    return number


def _outside(limits: Limits) -> str:
    return "FROM_2025" if limits.end == SCREEN_END else "AFTER_THE_WINDOW"


class Tape:
    """One coin's candles of one length, without holes in the index: a missing
    candle is a place that ``held`` says is empty."""

    def __init__(self, coin: str, timeframe: str, limits: Limits = SCREEN) -> None:
        if coin not in limits.coins:
            raise ReadOnlyError(f"CHECK_COIN: {coin} is not a coin of this read")
        self.limits = limits
        self.coin, self.timeframe, self.step = coin, timeframe, STEP[timeframe]
        self.first = -1
        self.open, self.high = array("q"), array("q")
        self.low, self.close = array("q"), array("q")
        self.volume, self.taker = array("q"), array("q")  # taker -1: not in the file
        self.spot: Tape | None = None

    def __len__(self) -> int:
        return len(self.open)

    def add(self, at: int, values: tuple[int, int, int, int, int, int]) -> None:
        if at >= self.limits.end:
            raise ReadOnlyError(f"{_outside(self.limits)}: {self.coin} {stamp(at)}")
        if at % self.step or (self.first >= 0 and at < self.time(len(self))):
            raise ReadOnlyError(f"BAD_ORDER: {self.coin} {stamp(at)}")
        if self.first < 0:
            self.first = at
        while self.time(len(self)) < at:
            self._put((0, 0, NO_LOW, 0, 0, -1))
        opened, high, low, close = values[:4]
        if not 0 < low <= min(opened, close) <= max(opened, close) <= high:
            raise ReadOnlyError(f"BAD_CANDLE: {self.coin} {stamp(at)}")
        self._put(values)

    def _put(self, values: tuple[int, int, int, int, int, int]) -> None:
        columns = (self.open, self.high, self.low, self.close, self.volume, self.taker)
        for column, value in zip(columns, values, strict=True):
            column.append(value)

    def time(self, index: int) -> int:
        return self.first + index * self.step

    def index(self, at: int) -> int:
        """The place of the candle that is open at ``at`` (may be outside)."""
        return (at - self.first) // self.step

    def held(self, index: int) -> bool:
        return 0 <= index < len(self.open) and self.open[index] > 0

    def candle(self, index: int) -> Candle:
        at, taker = self.time(index), self.taker[index]
        prices = (self.open, self.high, self.low, self.close)
        opened, high, low, close = (D(p[index]).scaleb(-PRICE_DIGITS) for p in prices)
        return Candle(
            at,
            at + self.step,
            opened,
            high,
            low,
            close,
            D(self.volume[index]).scaleb(-VOLUME_DIGITS),
            None if taker < 0 else D(taker).scaleb(-VOLUME_DIGITS),
            self._spot_share(at),
        )

    def _spot_share(self, at: int) -> Decimal | None:
        if self.spot is None:
            return None
        index = self.spot.index(at)
        if not self.spot.held(index) or not self.spot.volume[index]:
            return None
        return D(self.spot.taker[index]) / self.spot.volume[index]


def built_from_hours(hours: Tape, timeframe: str) -> Tape:
    """4h and 1D candles. One that lacks an hour is left out, never patched."""
    tape = Tape(hours.coin, timeframe, hours.limits)
    size = tape.step // HOUR_MS
    at = hours.first + (-hours.first) % tape.step
    while at + tape.step <= hours.time(len(hours)):
        a = hours.index(at)
        b = a + size
        if all(hours.open[a:b]):
            taker = hours.taker[a:b]
            tape.add(
                at,
                (
                    hours.open[a],
                    max(hours.high[a:b]),
                    min(hours.low[a:b]),
                    hours.close[b - 1],
                    sum(hours.volume[a:b]),
                    -1 if min(taker) < 0 else sum(taker),
                ),
            )
        at += tape.step
    return tape


@dataclass(frozen=True)
class CoinData:
    tapes: Mapping[str, Tape]
    funding: tuple[tuple[int, Decimal], ...]


@dataclass(frozen=True)
class Market:
    """``synthetic`` is true only for made-up data; real data needs the library."""

    coins: Mapping[str, CoinData]
    synthetic: bool
    files: Mapping[str, str]
    # Data beyond the candles and funding: TAKER, SPOT. Otherwise why it is missing.
    has: frozenset[str] = frozenset()
    missing: Mapping[str, str] = field(default_factory=dict)
    limits: Limits = SCREEN

    def tape(self, coin: str, timeframe: str) -> Tape:
        return self.coins[coin].tapes[timeframe]


@dataclass(frozen=True)
class Extra:
    """One coin's data from the two downloads: taker-buy volume by candle and time,
    and 1h spot candles, all as whole numbers."""

    taker: Mapping[str, Mapping[int, int]] = field(default_factory=dict)
    spot: Tape | None = None


def coin_data(
    coin: str,
    quarters: Iterable[list[str]],
    hours: Iterable[list[str]],
    funding: Iterable[tuple[int, Decimal]],
    extra: Extra | None = None,
    limits: Limits = SCREEN,
) -> CoinData:
    """From rows as they stand in the files."""
    tapes = {name: Tape(coin, name, limits) for name in ("15m", "1h")}
    for tape, rows in ((tapes["15m"], quarters), (tapes["1h"], hours)):
        for row in rows:
            opened, high, low, close = (_whole(text, PRICE_DIGITS) for text in row[1:5])
            volume = _whole(row[5], VOLUME_DIGITS)
            taker = _whole(row[7], VOLUME_DIGITS) if len(row) > 7 else -1
            tape.add(int(row[0]), (opened, high, low, close, volume, taker))
        if not len(tape):
            raise ReadOnlyError(f"EMPTY: {coin} has no {tape.timeframe} candle")
        if extra and tape.timeframe in extra.taker:
            known = extra.taker[tape.timeframe]
            for index in range(len(tape)):
                tape.taker[index] = known.get(tape.time(index), -1)
    for timeframe in ("4h", "1d"):
        tapes[timeframe] = built_from_hours(tapes["1h"], timeframe)
    if extra and extra.spot is not None and len(extra.spot):
        tapes["1h"].spot = extra.spot
        for timeframe in ("4h", "1d"):
            tapes[timeframe].spot = built_from_hours(extra.spot, timeframe)
    settled = tuple(funding)
    if any(at >= limits.end for at, _ in settled):
        raise ReadOnlyError(f"{_outside(limits)}: {coin} funding")
    if any(a[0] >= b[0] for a, b in zip(settled, settled[1:], strict=False)):
        raise ReadOnlyError(f"BAD_ORDER: {coin} funding")
    return CoinData(tapes, settled)


def rows_before_2025(path: Path, facts: Mapping[str, Any]) -> Iterator[list[str]]:
    """Exactly the bytes the file check hashed, and no byte after them."""
    with path.open("rb") as handle:
        handle.readline()  # who made the file and when: changes at every refresh
        part = handle.read(int(facts["bytes_before_2025"]))
    if hashlib.sha256(part).hexdigest() != facts["sha256_rows_before_2025"]:
        raise ReadOnlyError(f"CHANGED: {path.name} is not the file that was checked")
    start = part.index(b"\n") + 1
    while start < len(part):
        end = part.index(b"\n", start)
        yield part[start:end].decode().split(",")
        start = end + 1


Own = Callable[[str], Iterator[list[str]]]  # the study's own rows by timeframe


def load(
    data: Path,
    files: Path,
    files_sha256: str,
    more: Callable[[str, Own], Extra] | None = None,
) -> Market:
    """The seven design coins, as the file check (``files``) found them. The caller
    has passed ``broad_approved.require``. ``more`` adds a coin's downloaded data."""
    raw = files.read_bytes()
    if hashlib.sha256(raw).hexdigest() != files_sha256:
        raise ReadOnlyError("WRONG_FILE_CHECK: not the report whose sha256 was given")
    report = json.loads(raw)
    if report.get("study") != STUDY or not report.get("part_1_files_ready"):
        raise ReadOnlyError("FILES_NOT_READY: the file check names missing files")
    coins, hashes = {}, {}
    for coin in DESIGN_COINS:
        held = report["coins"][coin]["files"]
        paths = {}
        for kind, facts in held.items():
            name = facts["name"]
            if not name.startswith(f"{coin}_") or Path(name).name != name:
                raise ReadOnlyError("WRONG_FILE_CHECK: a file name of another coin")
            paths[kind] = (data / "um-futures" / name, facts)
            hashes[name] = facts["sha256_rows_before_2025"]

        def rows(kind: str, paths: Mapping[str, Any] = paths) -> Iterator[list[str]]:
            return rows_before_2025(*paths[kind])

        extra = more(coin, lambda frame: rows(f"candles_{frame}")) if more else None
        made = coin_data(
            coin,
            rows("candles_15m"),
            rows("candles_1h"),
            ((int(at), D(rate)) for at, rate in rows("funding")),
            extra,
        )
        # Asked again here: an older file check only noted it.
        for tape in (made.tapes["15m"], made.tapes["1h"]):
            count = sum(price > 0 for price in tape.open)
            if few := too_few(tape.first, count, tape.step):
                raise ReadOnlyError(f"{coin} {tape.timeframe}: {few}")
        if few := too_few(
            made.funding[0][0] if made.funding else 0, len(made.funding), 8 * HOUR_MS
        ):
            raise ReadOnlyError(f"{coin} funding: {few}")
        coins[coin] = made
    return Market(coins, False, hashes)
