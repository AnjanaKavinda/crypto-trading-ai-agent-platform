"""IF1 ``intraday-futures-v1``: the owner-approved pre-registration, simulation only.

Pre-registration: #516 ``claude-question:intraday-futures-v1`` (comment
7441185088), approved in ``owner-answer:IF1``. Three rules x two timeframes
(15m, 1h) on 13 USD-M perpetuals, long and short, 1x isolated, with taker
fees, slippage, funding as settled and a maintenance-tier liquidation check
(the carry Amendment 1 margin-file rule). Research only: no trading, promotion
or live authority.

The holdout is locked: the development run reads no candle at or after the
holdout start, and the holdout runs once, after the development result is
durably written, through an exclusive claim file in the data directory.

Memory: every file is validated once (whole-file digest and E11b rules), then
streamed again bar by bar; indicators are incremental and match the platform
formulas in ``indicators`` exactly. All 13 symbols are replayed together in
time order, so the portfolio is sized on its real equity.
"""

from __future__ import annotations

import heapq
import json
import os
import random
import re
from collections import deque
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path
from typing import Any

from trading_platform_api.research.carry import _check_margin_coverage, digest
from trading_platform_api.research.carry_inputs import (
    MarginSchedule,
    _futures_rows,
    load_margin_schedule,
)
from trading_platform_api.research.futures_data import (
    HOUR_MS,
    RESEARCH_PERP_SYMBOLS,
    interval_ms,
    validate_rows,
)
from trading_platform_api.research.futures_data import SYMBOLS as CARRY_SYMBOLS
from trading_platform_api.research.report import StudyError, _jsonable

D = Decimal
DAY_MS = 24 * HOUR_MS
SYMBOLS = (
    "BTCUSDT",
    "ETHUSDT",
    "BNBUSDT",
    "SOLUSDT",
    "XRPUSDT",
    "DOGEUSDT",
    "ADAUSDT",
    "AVAXUSDT",
    "LINKUSDT",
    "LTCUSDT",
    "DOTUSDT",
    "TRXUSDT",
    "BCHUSDT",
)
MAJORS = ("BTCUSDT", "ETHUSDT")
RULES = ("I1", "I2", "I3")
TIMEFRAMES = ("15m", "1h")
RULE_NAMES = {
    "I1": "breakout-atr",
    "I2": "trend-pullback",
    "I3": "session-vwap-reversion",
}
CLAIM_NAME = ".intraday-futures-v1-holdout.claim.json"


def _ms(value: str) -> int:
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp() * 1000)


@dataclass(frozen=True)
class IntradayProtocol:
    protocol_id: str = "intraday-futures-v1"
    preregistration: str = (
        "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
        "issues/516#issuecomment-7441185088"
    )
    symbols: tuple[str, ...] = SYMBOLS
    rules: tuple[str, ...] = RULES
    timeframes: tuple[str, ...] = TIMEFRAMES
    tests: int = 6
    # claude-correction:if1-fetch-start: fixed indicator warm-up start.
    warmup_start: str = "2020-06-01"
    development_start: str = "2021-01-01"
    development_end_exclusive: str = "2026-06-05"
    holdout_start: str = "2026-06-05"
    holdout_end_exclusive: str = "2026-12-05"
    capital_usdt: Decimal = D("1000")
    slots: int = 13
    taker_fee: Decimal = D("0.0005")
    slippage_majors: Decimal = D("0.0003")
    slippage_others: Decimal = D("0.0005")
    cost_stress: Decimal = D("1.5")
    breakout_bars: int = 48
    breakout_exit_bars: int = 24
    atr_period: int = 14
    breakout_stop_atr: Decimal = D("2")
    trend_ema: int = 200
    pullback_rsi: int = 2
    pullback_long_below: Decimal = D("10")
    pullback_short_above: Decimal = D("90")
    pullback_exit_ema: int = 10
    pullback_stop_atr: Decimal = D("2")
    pullback_max_bars: int = 24
    vwap_band_atr: Decimal = D("2")
    vwap_stop_atr: Decimal = D("1.5")
    vwap_slope_ema: int = 200
    development_min_trades: int = 300
    holdout_min_trades: int = 50
    max_drawdown: Decimal = D("0.20")
    development_windows: int = 4
    windows_positive: int = 3
    bootstrap_resamples: int = 20_000
    bootstrap_seed: int = 20261205
    # One-sided 5% split over the 6 tests (Bonferroni).
    bootstrap_lower_quantile: Decimal = D("0.05") / D(6)


PROTOCOL = IntradayProtocol()

# Interpretations fixed in code before any IF1 result exists; the report
# lists them so the owner can see every choice the text left open.
ASSUMPTIONS = (
    "Signals use the bar close t; fills at the open of the next available bar.",
    "Prior-window extremes exclude the signal bar (Donchian, as tournament C3).",
    "I1 exits on a close below the prior 24-bar low (long) or above the prior "
    "24-bar high (short), at the next open.",
    "I2 trend: close > EMA200 is an uptrend, close < EMA200 a downtrend. The "
    "EMA10 exit is a cross in the trade's favour: a long exits when the close "
    "moves from at or below EMA10 to above it; a short when it moves from at or "
    "above EMA10 to below it.",
    "An opposite entry signal while a position is open does not reverse it; "
    "only the rule's own exits close it, and a new entry needs a signal at a "
    "later close while flat.",
    "I2 time exit: at the open after 24 bars held (the entry bar counts as 1).",
    "I3 VWAP: cumulative typical price (H+L+C)/3 x volume since the first bar "
    "of the UTC day; the 1h EMA200 slope is EMA200 minus its previous value on "
    "the last 1h bar closed by the signal close.",
    "I3 exits when a close reaches VWAP, at the next open; a position still "
    "open exits at the first open of a later UTC day than its entry (also after "
    "a halt). A signal whose fill would fall on a later UTC day (a signal on "
    "the day's last bar, or before a halt) is dropped.",
    "Stops sit 2 x ATR14 (I3: 1.5 x) from the entry fill, with ATR14 of the "
    "signal bar. A gap through the stop exits at the open; otherwise at the "
    "stop. Fills and stops pay slippage against the trade.",
    "A gap through the stop at the open exits there first; otherwise the "
    "liquidation check comes before the intrabar stop touch.",
    "Liquidation (1x isolated, maintenance tiers from the margin file) is "
    "checked on each bar's mark low (long) or high (short); it loses the slot's "
    "margin and entry fee. A bar with no mark (an accepted mark gap) is counted "
    "as liquidation_unchecked_bars.",
    "Funding is settled at each settlement after the entry open, up to and "
    "including the exit open, on the mark open; a settlement at the entry open "
    "precedes the entry.",
    "Notional = realised equity / 13 at the entry open (after exits at that "
    "open), capped by free margin; each capped entry is counted, and an entry "
    "with no free margin left is skipped and counted (skipped_no_margin).",
    "Expectancy and the bootstrap use each trade's net return on its notional "
    "(fees, slippage and funding included); max drawdown uses the marked-to-"
    "market portfolio equity at every bar close (close price, exit costs).",
    "Development windows: four equal time windows of D; a trade belongs to the "
    "window of its entry; a window is positive when its net PnL is > 0.",
    "Bootstrap: returns scaled to integers of 1e-18; each resample sums "
    "random.Random(seed).choices(returns, k=n); the lower bound is the sorted "
    "mean at index floor(20000 x 0.05/6) = 166.",
    "Verdict: INCONCLUSIVE if any trade minimum is missed, else PASS_TO_FORWARD "
    "if every D and H hurdle is met, else FAIL.",
    "Positions still open at a set's end are closed at the last close before it.",
    "A trading halt (missing kline bar) is not filled: indicators run on the "
    "bars that exist and pending actions wait for the next bar.",
    "A symbol's set starts at the later of the set start and the first full "
    "UTC month of its data (pre-registration).",
    "Two stages: development is computed and written first; the holdout stage "
    "re-validates the same files, protocol and margin file against that "
    "frozen result, then claims H once.",
)
LIMITATIONS = (
    "Simulation only: no qualification, trading, promotion or live authority.",
    "OHLC bars do not reveal intrabar order; liquidation is checked before the "
    "stop in the same bar.",
    "Margin tiers are owner-supplied current published values applied to the "
    "whole period (carry Amendment 1); not a historical tier record.",
    "Bootstrap assumes independent trades; 13 correlated coins reduce the "
    "effective evidence.",
    "Today's surviving perpetuals only (no delisted symbols).",
    "The holdout months' daily prices were seen in other work; no 15m/1h rule "
    "result on them was (pre-registration caveat).",
)


# --------------------------------------------------------------------------
# Incremental indicators: the same arithmetic as ``indicators`` (tested).


class Ema:
    """``indicators.ema``: SMA seed of the first ``period`` values, alpha 2/(N+1)."""

    def __init__(self, period: int) -> None:
        self.period = period
        self.alpha = D(2) / D(period + 1)
        self.count = 0
        self.total = D(0)
        self.value: Decimal | None = None

    def update(self, value: Decimal) -> Decimal | None:
        self.count += 1
        if self.value is not None:
            self.value = self.alpha * value + (D(1) - self.alpha) * self.value
        elif self.count == self.period:
            self.total += value
            self.value = self.total / D(self.period)
        else:
            self.total += value
        return self.value


class WilderAtr:
    """``indicators.atr_wilder``: first value at candle index ``period``."""

    def __init__(self, period: int) -> None:
        self.period = period
        self.index = -1
        self.previous_close: Decimal | None = None
        self.total = D(0)
        self.value: Decimal | None = None

    def update(self, high: Decimal, low: Decimal, close: Decimal) -> Decimal | None:
        self.index += 1
        previous = self.previous_close
        self.previous_close = close
        if previous is None:
            return None
        true_range = max(high - low, abs(high - previous), abs(low - previous))
        with localcontext() as context:
            context.prec = 34
            if self.value is not None:
                self.value = (self.value * D(self.period - 1) + true_range) / D(
                    self.period
                )
            else:
                self.total += true_range
                if self.index == self.period:
                    self.value = self.total / D(self.period)
        return self.value


class WilderRsi:
    """``indicators.rsi_wilder``: first value at index ``period``."""

    def __init__(self, period: int) -> None:
        self.period = period
        self.index = -1
        self.previous: Decimal | None = None
        self.gain = D(0)
        self.loss = D(0)
        self.ready = False

    def update(self, value: Decimal) -> Decimal | None:
        self.index += 1
        previous = self.previous
        self.previous = value
        if previous is None:
            return None
        period = self.period
        with localcontext() as context:
            context.prec = 34
            change = value - previous
            gain = max(change, D(0))
            loss = max(-change, D(0))
            if self.ready:
                self.gain = (self.gain * D(period - 1) + gain) / D(period)
                self.loss = (self.loss * D(period - 1) + loss) / D(period)
            else:
                self.gain += gain
                self.loss += loss
                if self.index < period:
                    return None
                self.gain /= D(period)
                self.loss /= D(period)
                self.ready = True
            if self.gain == 0 and self.loss == 0:
                return D(50)
            if self.loss == 0:
                return D(100)
            if self.gain == 0:
                return D(0)
            return D(100) - D(100) / (D(1) + self.gain / self.loss)


class PriorExtreme:
    """Highest (or lowest) of the ``period`` values before the current one."""

    def __init__(self, period: int, *, highest: bool) -> None:
        self.period = period
        self.highest = highest
        self.index = -1
        self.window: deque[tuple[int, Decimal]] = deque()

    def update(self, value: Decimal) -> Decimal | None:
        self.index += 1
        window = self.window
        while window and window[0][0] < self.index - self.period:
            window.popleft()
        result = window[0][1] if self.index >= self.period else None
        if self.highest:
            while window and window[-1][1] <= value:
                window.pop()
        else:
            while window and window[-1][1] >= value:
                window.pop()
        window.append((self.index, value))
        return result


# --------------------------------------------------------------------------
# Data: validate once, then stream.


@dataclass(frozen=True, slots=True)
class Bar:
    open_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass(frozen=True)
class FileCheck:
    path: str
    sha256: str
    first_ms: int
    last_ms: int
    rows: int
    events: tuple[str, ...]


def _folder(root: Path) -> Path:
    return root / "um-futures"


def kline_path(root: Path, symbol: str, dataset: str, interval: str) -> Path:
    return _folder(root) / f"{symbol}_{dataset}_{interval}.csv"


def funding_path(root: Path, symbol: str) -> Path:
    found = sorted(_folder(root).glob(f"{symbol}_funding_*h.csv"))
    if len(found) != 1:
        raise StudyError(f"{symbol}: need exactly one funding file, found {len(found)}")
    return found[0]


def check_file(
    path: Path, symbol: str, dataset: str, interval: str, funding: str = "8h"
) -> FileCheck:
    """The E11b reader's full validation; the rows are dropped afterwards."""
    try:
        rows, file_sha = _futures_rows(
            path,
            symbol,
            dataset,
            funding_interval=funding if dataset == "funding" else "8h",
            kline_interval=interval,
        )
    except FileNotFoundError as exc:
        raise StudyError(f"{path.name}: missing ({exc})") from exc
    first, last = int(rows[0][0]), int(rows[-1][0])
    step = 1 if dataset == "funding" else interval_ms(interval)
    events = validate_rows(
        rows,
        symbol=symbol,
        dataset=dataset,
        start_ms=first,
        end_ms=last + step,
        funding_ms=int(funding.removesuffix("h")) * HOUR_MS,
        interval=interval,
    )
    return FileCheck(str(path.name), file_sha, first, last, len(rows), tuple(events))


def stream_rows(path: Path, expected_sha: str, end_ms: int) -> Iterator[list[str]]:
    """Rows with open time before ``end_ms``; the whole file must hash as checked.

    Rows at or after ``end_ms`` are hashed but never parsed into a result, so
    the development run computes nothing on the holdout.
    """
    digest_ = sha256()
    with path.open("rb") as handle:
        for index, raw in enumerate(handle):
            digest_.update(raw)
            if index < 2:
                continue
            line = raw.decode("utf-8").rstrip("\n")
            row = line.split(",")
            if int(row[0]) >= end_ms:
                for rest in handle:
                    digest_.update(rest)
                break
            yield row
    if digest_.hexdigest() != expected_sha:
        raise StudyError(f"{path.name}: changed after validation (SHA256 mismatch)")


def bars(path: Path, expected_sha: str, end_ms: int) -> Iterator[Bar]:
    for row in stream_rows(path, expected_sha, end_ms):
        yield Bar(int(row[0]), D(row[1]), D(row[2]), D(row[3]), D(row[4]), D(row[5]))


def first_full_month(first_ms: int) -> int:
    at = datetime.fromtimestamp(first_ms / 1000, UTC)
    month = at.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if month != at:
        month = (
            month.replace(year=month.year + 1, month=1)
            if month.month == 12
            else month.replace(month=month.month + 1)
        )
    return int(month.timestamp() * 1000)


# --------------------------------------------------------------------------
# Signals per symbol and bar.


@dataclass(slots=True)
class Signal:
    """What each rule says at one bar close (entries are +1 long / -1 short)."""

    entry: dict[str, int]
    exit_long: dict[str, bool]
    exit_short: dict[str, bool]
    stop_distance: dict[str, Decimal | None]


class SymbolSignals:
    """Incremental indicators for one symbol and timeframe."""

    def __init__(self, protocol: IntradayProtocol, interval: str) -> None:
        p = protocol
        self.p = p
        self.step = interval_ms(interval)
        self.atr = WilderAtr(p.atr_period)
        self.hh48 = PriorExtreme(p.breakout_bars, highest=True)
        self.ll48 = PriorExtreme(p.breakout_bars, highest=False)
        self.hh24 = PriorExtreme(p.breakout_exit_bars, highest=True)
        self.ll24 = PriorExtreme(p.breakout_exit_bars, highest=False)
        self.ema200 = Ema(p.trend_ema)
        self.ema10 = Ema(p.pullback_exit_ema)
        self.rsi2 = WilderRsi(p.pullback_rsi)
        self.previous_close: Decimal | None = None
        self.previous_ema10: Decimal | None = None
        self.previous_ema200: Decimal | None = None
        self.day = -1
        self.pv = D(0)
        self.volume = D(0)

    def update(self, bar: Bar, hour_slope: Decimal | None, *, own: bool) -> Signal:
        """``own``: the timeframe is 1h, so the slope is this EMA200's own."""
        p = self.p
        close = bar.close
        atr = self.atr.update(bar.high, bar.low, close)
        hh48 = self.hh48.update(bar.high)
        ll48 = self.ll48.update(bar.low)
        hh24 = self.hh24.update(bar.high)
        ll24 = self.ll24.update(bar.low)
        ema200 = self.ema200.update(close)
        ema10 = self.ema10.update(close)
        rsi2 = self.rsi2.update(close)
        day = bar.open_ms // DAY_MS
        if day != self.day:
            self.day, self.pv, self.volume = day, D(0), D(0)
        self.pv += (bar.high + bar.low + close) / D(3) * bar.volume
        self.volume += bar.volume
        vwap = self.pv / self.volume if self.volume > 0 else None
        previous_close, previous_ema10 = self.previous_close, self.previous_ema10
        self.previous_close, self.previous_ema10 = close, ema10
        slope = hour_slope
        if own:
            slope = (
                None
                if ema200 is None or self.previous_ema200 is None
                else ema200 - self.previous_ema200
            )
        self.previous_ema200 = ema200

        entry = {"I1": 0, "I2": 0, "I3": 0}
        if hh48 is not None and ll48 is not None and close > hh48:
            entry["I1"] = 1
        elif ll48 is not None and close < ll48:
            entry["I1"] = -1
        if ema200 is not None and rsi2 is not None:
            if close > ema200 and rsi2 < p.pullback_long_below:
                entry["I2"] = 1
            elif close < ema200 and rsi2 > p.pullback_short_above:
                entry["I2"] = -1
        last_of_day = (bar.open_ms + self.step) % DAY_MS == 0
        if (
            vwap is not None
            and atr is not None
            and slope is not None
            and not last_of_day
        ):
            if close < vwap - p.vwap_band_atr * atr and slope >= 0:
                entry["I3"] = 1
            elif close > vwap + p.vwap_band_atr * atr and slope <= 0:
                entry["I3"] = -1
        crossed = previous_close is not None and previous_ema10 is not None
        return Signal(
            entry=entry,
            exit_long={
                "I1": ll24 is not None and close < ll24,
                "I2": crossed
                and ema10 is not None
                and previous_close <= previous_ema10  # type: ignore[operator]
                and close > ema10,
                "I3": vwap is not None and close >= vwap,
            },
            exit_short={
                "I1": hh24 is not None and close > hh24,
                "I2": crossed
                and ema10 is not None
                and previous_close >= previous_ema10  # type: ignore[operator]
                and close < ema10,
                "I3": vwap is not None and close <= vwap,
            },
            stop_distance={
                "I1": None if atr is None else p.breakout_stop_atr * atr,
                "I2": None if atr is None else p.pullback_stop_atr * atr,
                "I3": None if atr is None else p.vwap_stop_atr * atr,
            },
        )


class HourSlope:
    """EMA200 slope on 1h bars, read at a lower timeframe's bar close."""

    def __init__(self, protocol: IntradayProtocol, hours: Iterator[Bar]) -> None:
        self.ema = Ema(protocol.vwap_slope_ema)
        self.hours = hours
        self.pending: Bar | None = next(hours, None)
        self.previous: Decimal | None = None
        self.slope: Decimal | None = None

    def at(self, close_ms: int) -> Decimal | None:
        while self.pending is not None and self.pending.open_ms + HOUR_MS <= close_ms:
            value = self.ema.update(self.pending.close)
            self.slope = (
                None
                if value is None or self.previous is None
                else value - self.previous
            )
            self.previous = value
            self.pending = next(self.hours, None)
        return self.slope


# --------------------------------------------------------------------------
# Portfolio replay: one book per (rule, cost level).


def costs(
    p: IntradayProtocol, symbol: str, multiplier: Decimal = D(1)
) -> tuple[Decimal, Decimal]:
    """(taker fee, slippage) per side for ``symbol`` at a cost multiplier."""
    slip = p.slippage_majors if symbol in MAJORS else p.slippage_others
    return p.taker_fee * multiplier, slip * multiplier


def _tagged(index: int, items: Iterator[Bar]) -> Iterator[tuple[int, int, Bar]]:
    for bar in items:
        yield bar.open_ms, index, bar


@dataclass(slots=True)
class Position:
    side: int
    notional: Decimal
    units: Decimal  # per USDT of notional
    fill: Decimal
    stop: Decimal
    entry_ms: int
    fee: Decimal
    slippage: Decimal
    funding: Decimal = D(0)  # per USDT of notional; negative = paid
    bars: int = 0
    mtm: Decimal = D(0)  # net return per USDT of notional at the last close


@dataclass(frozen=True, slots=True)
class TradeRecord:
    symbol: str
    side: int
    entry_ms: int
    exit_ms: int
    reason: str
    net_return: Decimal
    pnl: Decimal
    notional: Decimal


@dataclass
class Book:
    rule: str
    multiplier: Decimal
    protocol: IntradayProtocol
    margins: MarginSchedule
    equity: Decimal
    positions: dict[str, Position] = field(default_factory=dict)
    # symbol -> (side, stop distance, UTC day of the signal bar)
    pending_entry: dict[str, tuple[int, Decimal, int]] = field(default_factory=dict)
    pending_exit: dict[str, str] = field(default_factory=dict)
    trades: list[TradeRecord] = field(default_factory=list)
    peak: Decimal = D(0)
    max_drawdown: Decimal = D(0)
    capped_entries: int = 0
    skipped_no_margin: int = 0
    liquidations: int = 0
    unchecked_bars: int = 0

    def costs(self, symbol: str) -> tuple[Decimal, Decimal]:
        return costs(self.protocol, symbol, self.multiplier)

    @staticmethod
    def value(position: Position, price: Decimal) -> Decimal:
        """Net return per USDT of notional if closed at ``price`` now."""
        side, units, fee = position.side, position.units, position.fee
        fill = price * (1 - side * position.slippage)
        proceeds = units * fill
        return side * (proceeds - 1) - fee - fee * proceeds + position.funding

    def settle(self, symbol: str, at: int, rate: Decimal, mark_open: Decimal) -> None:
        position = self.positions.get(symbol)
        if position is not None and position.entry_ms < at:
            position.funding -= position.side * rate * position.units * mark_open

    def close(self, symbol: str, price: Decimal, at: int, reason: str) -> None:
        position = self.positions.pop(symbol)
        if reason == "LIQUIDATION":
            net = -(1 + position.fee)
        else:
            net = self.value(position, price)
        pnl = position.notional * net
        self.equity += pnl
        self.trades.append(
            TradeRecord(
                symbol,
                position.side,
                position.entry_ms,
                at,
                reason,
                net,
                pnl,
                position.notional,
            )
        )

    def enter(self, symbol: str, bar: Bar, side: int, distance: Decimal) -> None:
        fee, slip = self.costs(symbol)
        committed = sum((p.notional for p in self.positions.values()), D(0))
        notional = self.equity / D(self.protocol.slots)
        free = self.equity - committed
        if notional > free:
            notional = free
            self.capped_entries += 1
        if notional <= 0:
            # A liquidation or a gap loss beyond the margin can leave no free
            # margin: the entry is skipped and counted, never forced.
            self.skipped_no_margin += 1
            return
        fill = bar.open * (1 + side * slip)
        self.positions[symbol] = Position(
            side=side,
            notional=notional,
            units=D(1) / fill,
            fill=fill,
            stop=fill - side * distance,
            entry_ms=bar.open_ms,
            fee=fee,
            slippage=slip,
        )

    def intrabar(self, symbol: str, bar: Bar, mark: Bar | None, step: int) -> None:
        position = self.positions.get(symbol)
        if position is None:
            return
        side, close_ms = position.side, bar.open_ms + step
        stop = position.stop
        if side * (bar.open - stop) <= 0:
            # Gapped through the stop: out at the open, before any extreme.
            self.close(symbol, bar.open, close_ms, "STOP_GAP")
            return
        if mark is None:
            self.unchecked_bars += 1
        else:
            worst = mark.low if side > 0 else mark.high
            at = datetime.fromtimestamp(bar.open_ms / 1000, UTC)
            exposure = position.notional * position.units * worst
            maintenance = self.margins.maintenance(symbol, at, exposure)
            balance = position.notional * (
                1 + position.funding + side * (position.units * worst - 1)
            )
            if balance <= maintenance:
                self.liquidations += 1
                self.close(symbol, worst, close_ms, "LIQUIDATION")
                return
        if (side > 0 and bar.low <= stop) or (side < 0 and bar.high >= stop):
            self.close(symbol, stop, close_ms, "STOP")

    def sample(self) -> None:
        marked = self.equity + sum(
            (p.notional * p.mtm for p in self.positions.values()), D(0)
        )
        if marked > self.peak:
            self.peak = marked
        elif self.peak > 0:
            drawdown = (self.peak - marked) / self.peak
            if drawdown > self.max_drawdown:
                self.max_drawdown = drawdown


@dataclass(frozen=True)
class SetWindow:
    name: str
    start_ms: int
    end_ms: int


@dataclass
class SymbolFeed:
    symbol: str
    starts_ms: int
    klines: Iterator[Bar]
    marks: Iterator[Bar]
    funding: dict[int, Decimal]
    signals: SymbolSignals
    slope: HourSlope | None
    next_mark: Bar | None = None
    last_close: Decimal | None = None
    last_close_ms: int = 0
    hold_units: Decimal | None = None
    hold_funding: Decimal = D(0)
    hold_value: Decimal = D(0)
    hold_unsettled: int = 0


def replay(
    root: Path,
    checks: dict[str, dict[str, FileCheck]],
    starts: dict[str, int],
    window: SetWindow,
    interval: str,
    margins: MarginSchedule,
    protocol: IntradayProtocol = PROTOCOL,
) -> dict[str, Any]:
    """Replay the 3 rules at 1x and 1.5x costs on all 13 symbols for one set."""
    step = interval_ms(interval)
    books = {
        (rule, multiplier): Book(
            rule, multiplier, protocol, margins, protocol.capital_usdt
        )
        for rule in protocol.rules
        for multiplier in (D(1), protocol.cost_stress)
    }
    for book in books.values():
        book.peak = book.equity
    feeds: dict[str, SymbolFeed] = {}
    for symbol in protocol.symbols:
        files = checks[symbol]
        funding = {
            int(row[0]): D(row[1])
            for row in stream_rows(
                root / "um-futures" / files["funding"].path,
                files["funding"].sha256,
                window.end_ms,
            )
        }
        slope = None
        if interval != "1h":
            slope = HourSlope(
                protocol,
                bars(
                    kline_path(root, symbol, "klines", "1h"),
                    files["klines_1h"].sha256,
                    window.end_ms,
                ),
            )
        feeds[symbol] = SymbolFeed(
            symbol,
            starts[symbol],
            bars(
                kline_path(root, symbol, "klines", interval),
                files[f"klines_{interval}"].sha256,
                window.end_ms,
            ),
            bars(
                kline_path(root, symbol, "mark", interval),
                files[f"mark_{interval}"].sha256,
                window.end_ms,
            ),
            funding,
            SymbolSignals(protocol, interval),
            slope,
        )
    # Buy-and-hold reference: equal weight across the universe.
    capital_per_symbol = protocol.capital_usdt / D(len(protocol.symbols))
    for feed in feeds.values():
        feed.next_mark = next(feed.marks, None)
    merged = heapq.merge(
        *(_tagged(index, feed.klines) for index, feed in enumerate(feeds.values()))
    )
    names = list(feeds)
    group: list[tuple[SymbolFeed, Bar]] = []
    current = -1

    def mark_for(feed: SymbolFeed, at: int) -> Bar | None:
        while feed.next_mark is not None and feed.next_mark.open_ms < at:
            feed.next_mark = next(feed.marks, None)
        if feed.next_mark is not None and feed.next_mark.open_ms == at:
            return feed.next_mark
        return None

    def process(at: int, items: list[tuple[SymbolFeed, Bar]]) -> None:
        marks = {feed.symbol: mark_for(feed, at) for feed, _bar in items}
        # Funding settled at this open, before any action at it.
        for feed in feeds.values():
            rate = feed.funding.get(at)
            if rate is None:
                continue
            mark = marks.get(feed.symbol) or mark_for(feed, at)
            holders = [b for b in books.values() if feed.symbol in b.positions]
            if holders and mark is None:
                raise StudyError(
                    f"{feed.symbol} {_iso(at)}: funding settlement without a mark"
                    " price while a position is open"
                )
            if mark is None:
                feed.hold_unsettled += feed.hold_units is not None
                continue
            for book in holders:
                book.settle(feed.symbol, at, rate, mark.open)
            if feed.hold_units is not None:
                feed.hold_funding -= rate * feed.hold_units * mark.open
        for book in books.values():
            day = at // DAY_MS
            for feed, bar in items:
                reason = book.pending_exit.pop(feed.symbol, None)
                held = book.positions.get(feed.symbol)
                if (
                    held is not None
                    and book.rule == "I3"
                    and held.entry_ms // DAY_MS < day
                ):
                    # I3 never holds past its entry's UTC day (also after a halt).
                    reason = "DAY_END"
                if reason is not None and held is not None:
                    book.close(feed.symbol, bar.open, bar.open_ms, reason)
            for feed, bar in items:
                order = book.pending_entry.pop(feed.symbol, None)
                if order is None or feed.symbol in book.positions:
                    continue
                if book.rule == "I3" and order[2] != day:
                    continue  # the fill would fall on a later UTC day
                book.enter(feed.symbol, bar, order[0], order[1])
            for feed, bar in items:
                book.intrabar(feed.symbol, bar, marks[feed.symbol], step)
        for feed, bar in items:
            close_ms = bar.open_ms + step
            fee, slip = costs(protocol, feed.symbol)
            if feed.hold_units is None and bar.open_ms >= feed.starts_ms:
                feed.hold_units = capital_per_symbol / (bar.open * (1 + slip))
                feed.hold_funding = -fee * capital_per_symbol
            if feed.hold_units is not None:
                proceeds = feed.hold_units * bar.close * (1 - slip)
                feed.hold_value = proceeds - fee * proceeds + feed.hold_funding
            hour_slope = None if feed.slope is None else feed.slope.at(close_ms)
            signal = feed.signals.update(bar, hour_slope, own=feed.slope is None)
            feed.last_close, feed.last_close_ms = bar.close, close_ms
            tradable = bar.open_ms >= feed.starts_ms
            for (rule, _m), book in books.items():
                position = book.positions.get(feed.symbol)
                if position is not None:
                    position.bars += 1
                    position.mtm = book.value(position, bar.close)
                    exits = signal.exit_long if position.side > 0 else signal.exit_short
                    if exits[rule]:
                        book.pending_exit[feed.symbol] = "SIGNAL_EXIT"
                    elif rule == "I2" and position.bars >= protocol.pullback_max_bars:
                        book.pending_exit[feed.symbol] = "TIME_EXIT"
                    continue
                side = signal.entry[rule]
                distance = signal.stop_distance[rule]
                if tradable and side and distance is not None:
                    book.pending_entry[feed.symbol] = (
                        side,
                        distance,
                        bar.open_ms // DAY_MS,
                    )
        for book in books.values():
            book.sample()

    for at, index, bar in merged:
        if at != current and group:
            process(current, group)
            group = []
        current = at
        group.append((feeds[names[index]], bar))
    if group:
        process(current, group)
    for book in books.values():
        for symbol in list(book.positions):
            feed = feeds[symbol]
            assert feed.last_close is not None
            book.close(symbol, feed.last_close, feed.last_close_ms, "END_OF_SET")
        book.pending_entry.clear()
        book.pending_exit.clear()
        book.sample()
    hold_total = sum(
        (
            feed.hold_value if feed.hold_units is not None else capital_per_symbol
            for feed in feeds.values()
        ),
        D(0),
    )
    return {
        "books": books,
        "buy_and_hold_return": hold_total / protocol.capital_usdt - 1,
        "buy_and_hold_settlements_without_mark": sum(
            feed.hold_unsettled for feed in feeds.values()
        ),
    }


# --------------------------------------------------------------------------
# Statistics, hurdles and verdicts.

SCALE = 10**18


def bootstrap_lower_bound(
    returns: Sequence[Decimal], protocol: IntradayProtocol = PROTOCOL
) -> Decimal | None:
    if len(returns) < 2:
        return None
    scaled = [int((value * SCALE).to_integral_value()) for value in returns]
    size = len(scaled)
    rng = random.Random(protocol.bootstrap_seed)
    sums = sorted(
        sum(rng.choices(scaled, k=size)) for _ in range(protocol.bootstrap_resamples)
    )
    position = int(protocol.bootstrap_lower_quantile * protocol.bootstrap_resamples)
    return D(sums[position]) / D(size) / D(SCALE)


def _mean(values: Sequence[Decimal]) -> Decimal | None:
    return sum(values, D(0)) / D(len(values)) if values else None


def _split(trades: Sequence[TradeRecord]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in sorted({t.symbol for t in trades}):
        chosen = [t for t in trades if t.symbol == key]
        out[key] = {
            "trades": len(chosen),
            "expectancy": _mean([t.net_return for t in chosen]),
            "pnl_usdt": sum((t.pnl for t in chosen), D(0)),
        }
    return out


def summarise(
    book: Book,
    window: SetWindow,
    *,
    bootstrap: bool,
    windows: int = 0,
) -> dict[str, Any]:
    p = book.protocol
    trades = book.trades
    returns = [t.net_return for t in trades]
    summary: dict[str, Any] = {
        "trades": len(trades),
        "expectancy": _mean(returns),
        "net_return": book.equity / p.capital_usdt - 1,
        "final_equity_usdt": book.equity,
        "max_drawdown": book.max_drawdown,
        "wins": sum(1 for value in returns if value > 0),
        "liquidations": book.liquidations,
        "liquidation_unchecked_bars": book.unchecked_bars,
        "capped_entries": book.capped_entries,
        "skipped_no_margin": book.skipped_no_margin,
        "exit_reasons": {
            reason: sum(1 for t in trades if t.reason == reason)
            for reason in sorted({t.reason for t in trades})
        },
        "by_side": {
            name: {
                "trades": sum(1 for t in trades if t.side == side),
                "expectancy": _mean([t.net_return for t in trades if t.side == side]),
                "pnl_usdt": sum((t.pnl for t in trades if t.side == side), D(0)),
            }
            for name, side in (("long", 1), ("short", -1))
        },
        "by_symbol": _split(trades),
    }
    if bootstrap:
        summary["bootstrap_lower_bound"] = bootstrap_lower_bound(returns, p)
    if windows:
        span = (window.end_ms - window.start_ms) // windows
        edges = [window.start_ms + k * span for k in range(windows)] + [window.end_ms]
        summary["windows"] = [
            {
                "start": _iso(edges[k]),
                "end_exclusive": _iso(edges[k + 1]),
                "pnl_usdt": sum(
                    (t.pnl for t in trades if edges[k] <= t.entry_ms < edges[k + 1]),
                    D(0),
                ),
            }
            for k in range(windows)
        ]
    return summary


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat().replace("+00:00", "Z")


def development_hurdles(
    base: dict[str, Any], stressed: dict[str, Any], p: IntradayProtocol = PROTOCOL
) -> list[dict[str, Any]]:
    lower = base.get("bootstrap_lower_bound")
    positive = sum(1 for item in base.get("windows", []) if item["pnl_usdt"] > 0)
    expectancy = base["expectancy"]
    stressed_expectancy = stressed["expectancy"]
    return [
        _hurdle("D", "trades", base["trades"], ">=", p.development_min_trades),
        _hurdle("D", "expectancy", expectancy, ">", 0),
        _hurdle("D", "bootstrap_lower_bound", lower, ">", 0),
        _hurdle("D", "max_drawdown", base["max_drawdown"], "<=", p.max_drawdown),
        _hurdle("D", "positive_windows", positive, ">=", p.windows_positive),
        _hurdle("D", "expectancy_at_1.5x_costs", stressed_expectancy, ">", 0),
    ]


def holdout_hurdles(
    base: dict[str, Any], p: IntradayProtocol = PROTOCOL
) -> list[dict[str, Any]]:
    return [
        _hurdle("H", "trades", base["trades"], ">=", p.holdout_min_trades),
        _hurdle("H", "net_return", base["net_return"], ">", 0),
        _hurdle("H", "expectancy", base["expectancy"], ">", 0),
        _hurdle("H", "max_drawdown", base["max_drawdown"], "<=", p.max_drawdown),
    ]


def _hurdle(
    data_set: str, name: str, value: Any, comparator: str, threshold: Any
) -> dict[str, Any]:
    if value is None:
        met = False
    elif comparator == ">=":
        met = value >= threshold
    elif comparator == ">":
        met = value > threshold
    else:
        met = value <= threshold
    return {
        "data_set": data_set,
        "hurdle": name,
        "value": value,
        "comparator": comparator,
        "threshold": threshold,
        "met": met,
    }


def verdict_for(hurdles: Sequence[dict[str, Any]]) -> str:
    if any(h["hurdle"] == "trades" and not h["met"] for h in hurdles):
        return "INCONCLUSIVE"
    return "PASS_TO_FORWARD" if all(h["met"] for h in hurdles) else "FAIL"


# --------------------------------------------------------------------------
# Inputs, sets and the run.


def settlement_problems(
    root: Path,
    symbol: str,
    files: dict[str, FileCheck],
    start_ms: int,
    end_ms: int,
    p: IntradayProtocol,
) -> list[str]:
    """E11b: every settlement needs a traded perpetual bar and a mark there.

    Checked before any evaluation so a halt at a settlement can never stop a
    run after the holdout claim. A missing mark elsewhere is an accepted event
    (the liquidation check reports it as unchecked).
    """
    settlements = {
        int(row[0])
        for row in stream_rows(
            root / "um-futures" / files["funding"].path,
            files["funding"].sha256,
            end_ms,
        )
        if int(row[0]) >= start_ms
    }
    found: list[str] = []
    for dataset in ("klines", "mark"):
        for interval in p.timeframes:
            check = files[f"{dataset}_{interval}"]
            present = {
                int(row[0])
                for row in stream_rows(
                    kline_path(root, symbol, dataset, interval), check.sha256, end_ms
                )
                if int(row[0]) in settlements
            }
            missing = sorted(t for t in settlements if t >= check.first_ms)
            missing = [t for t in missing if t not in present]
            if missing:
                found.append(
                    f"{symbol} {dataset} {interval}: no bar at funding settlement"
                    f" {_iso(missing[0])} ({len(missing)} in all)"
                )
    return found


WARMED_BEFORE_DEVELOPMENT_MS = 30 * DAY_MS


def start_check(path: Path, first_ms: int, p: IntradayProtocol) -> str | None:
    """A file may start later than the fixed warm-up start only for a reason.

    Accepted (Codex on #649): data from the 2020-06-01 warm-up start or
    earlier; data from the perpetual's listing (the file records
    ``first_candle``, and its first row is that candle; the pre-registered
    later-start exception); or, for a carry symbol fetched from a later
    ``--start`` (SOLUSDT, listed after the warm-up start), data that begins at
    least 30 days before the development start, so D is fully covered and
    warmed. Anything else is a truncated file and fails closed.
    """
    if first_ms <= _ms(p.warmup_start):
        return None
    with path.open("r", encoding="utf-8") as handle:
        header = handle.readline()
    meta = dict(
        part.split("=", 1) for part in header.removeprefix("# ").split() if "=" in part
    )
    listed = meta.get("first_candle")
    if listed is not None:
        at = int(
            datetime.fromisoformat(listed.replace("Z", "+00:00")).timestamp() * 1000
        )
        if at == first_ms:
            return None
    if first_ms <= _ms(p.development_start) - WARMED_BEFORE_DEVELOPMENT_MS:
        return None
    return (
        f"data starts {_iso(first_ms)}, after the {p.warmup_start} warm-up start,"
        " not at the perpetual's listing, and less than 30 days before the"
        " development start (truncated input)"
    )


def preflight(
    root: Path, margins: MarginSchedule, p: IntradayProtocol = PROTOCOL
) -> tuple[dict[str, dict[str, FileCheck]], list[str]]:
    """Validate every input before any evaluation or holdout claim."""
    checks: dict[str, dict[str, FileCheck]] = {}
    problems: list[str] = []
    holdout_end = _ms(p.holdout_end_exclusive)
    for symbol in p.symbols:
        files: dict[str, FileCheck] = {}
        try:
            path = funding_path(root, symbol)
            hours = path.stem.rsplit("_", 1)[1]
            files["funding"] = check_file(path, symbol, "funding", "1h", hours)
            for dataset in ("klines", "mark"):
                for interval in p.timeframes:
                    files[f"{dataset}_{interval}"] = check_file(
                        kline_path(root, symbol, dataset, interval),
                        symbol,
                        dataset,
                        interval,
                    )
        except (StudyError, ValueError, OSError, IndexError) as exc:
            problems.append(f"{symbol}: {exc}")
            continue
        for name, check in files.items():
            if name == "funding":
                continue
            needed = holdout_end - interval_ms(name.split("_")[1])
            if check.last_ms < needed:
                problems.append(
                    f"{symbol} {name}: data ends {_iso(check.last_ms)}, before the"
                    " holdout end"
                )
            if first_full_month(check.first_ms) >= _ms(p.development_end_exclusive):
                problems.append(f"{symbol} {name}: no full month before the holdout")
            start_problem = start_check(
                kline_path(root, symbol, *name.split("_")), check.first_ms, p
            )
            if start_problem:
                problems.append(f"{symbol} {name}: {start_problem}")
        checks[symbol] = files
        funding_step = int(hours.removesuffix("h")) * HOUR_MS
        first_kline = min(files[f"klines_{i}"].first_ms for i in p.timeframes)
        if files["funding"].first_ms > first_kline + funding_step:
            problems.append(
                f"{symbol} funding: starts {_iso(files['funding'].first_ms)}, after"
                " the candles"
            )
        if files["funding"].last_ms < holdout_end - funding_step:
            problems.append(
                f"{symbol} funding: ends {_iso(files['funding'].last_ms)}, before the"
                " holdout end"
            )
        problems += settlement_problems(
            root, symbol, files, first_kline, holdout_end, p
        )
        try:
            _check_margin_coverage(
                margins,
                symbol,
                datetime.fromtimestamp(_ms(p.warmup_start) / 1000, UTC),
                datetime.fromtimestamp(holdout_end / 1000, UTC),
                p.capital_usdt * 4,  # carry Amendment 1: capital <= cap / 4
            )
        except StudyError as exc:
            problems.append(str(exc))
    return checks, problems


def symbol_starts(
    checks: dict[str, dict[str, FileCheck]], start_ms: int, interval: str
) -> dict[str, int]:
    return {
        symbol: max(start_ms, first_full_month(files[f"klines_{interval}"].first_ms))
        for symbol, files in checks.items()
    }


def evaluate_set(
    root: Path,
    checks: dict[str, dict[str, FileCheck]],
    margins: MarginSchedule,
    window: SetWindow,
    *,
    development: bool,
    p: IntradayProtocol = PROTOCOL,
) -> dict[str, Any]:
    results: dict[str, Any] = {
        "status": "AVAILABLE",
        "start": _iso(window.start_ms),
        "end_exclusive": _iso(window.end_ms),
        "tests": {},
    }
    for interval in p.timeframes:
        starts = symbol_starts(checks, window.start_ms, interval)
        run = replay(root, checks, starts, window, interval, margins, p)
        for rule in p.rules:
            base = run["books"][(rule, D(1))]
            stressed = run["books"][(rule, p.cost_stress)]
            results["tests"][f"{rule}-{interval}"] = {
                "rule": rule,
                "name": RULE_NAMES[rule],
                "timeframe": interval,
                "symbol_starts": {k: _iso(v) for k, v in starts.items()},
                "costs_1x": summarise(
                    base,
                    window,
                    bootstrap=development,
                    windows=p.development_windows if development else 0,
                ),
                "costs_1.5x": summarise(stressed, window, bootstrap=False),
                "buy_and_hold_return": run["buy_and_hold_return"],
                "cash_return": D(0),
            }
    return results


def _write_json(path: Path, value: Any, *, exclusive: bool = False) -> None:
    with path.open("x" if exclusive else "w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(_jsonable(value), sort_keys=True, indent=2) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


STAGES = ("development", "holdout")
_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00")


def _events(
    checks: dict[str, dict[str, FileCheck]], start_ms: int, end_ms: int
) -> dict[str, dict[str, list[str]]]:
    """Accepted exchange events dated inside [start, end)."""

    def inside(event: str) -> bool:
        found = _STAMP.search(event)
        if found is None:
            return False
        at = int(datetime.fromisoformat(found.group(0)).timestamp() * 1000)
        return start_ms <= at < end_ms

    out: dict[str, dict[str, list[str]]] = {}
    for symbol, files in checks.items():
        chosen = {
            name: [e for e in check.events if inside(e)]
            for name, check in files.items()
        }
        chosen = {name: events for name, events in chosen.items() if events}
        if chosen:
            out[symbol] = chosen
    return out


def run_intraday_study(
    root: Path,
    out: Path,
    margin_path: Path,
    p: IntradayProtocol = PROTOCOL,
    *,
    stage: str = "development",
) -> dict[str, Any]:
    """``development`` writes the frozen development result; ``holdout``
    re-checks the same inputs and that result, claims and runs H once."""
    if stage not in STAGES:
        raise StudyError(f"Unknown IF1 stage {stage!r}.")
    with localcontext() as context:
        context.prec = 40
        if stage == "development":
            return _development(root, out, margin_path, p)
        return _holdout(root, out, margin_path, p)


def _inputs(
    root: Path, margin_path: Path, p: IntradayProtocol
) -> tuple[MarginSchedule, dict[str, dict[str, FileCheck]], list[str], dict[str, Any]]:
    margins = load_margin_schedule(margin_path, symbols=p.symbols)
    checks, problems = preflight(root, margins, p)
    binding = {
        "protocol_sha256": digest(asdict(p)),
        "margin_sha256": margins.content_sha256,
        "data_sha256": {
            symbol: {name: check.sha256 for name, check in files.items()}
            for symbol, files in checks.items()
        },
    }
    return margins, checks, problems, binding


def _development(
    root: Path, out: Path, margin_path: Path, p: IntradayProtocol
) -> dict[str, Any]:
    path = out / f"{p.protocol_id}.json"
    if path.exists():
        raise StudyError(f"{path} exists; development is written once.")
    margins, checks, problems, binding = _inputs(root, margin_path, p)
    report: dict[str, Any] = {
        "label": "RESEARCH_SIMULATION_ONLY",
        "protocol": asdict(p),
        "binding": binding,
        "assumptions": list(ASSUMPTIONS),
        "limitations": list(LIMITATIONS),
        "margin_source": margins.source,
        "margin_retrieved_at": margins.retrieved_at,
        "exchange_events": _events(checks, 0, _ms(p.holdout_start)),
        "preflight_problems": problems,
    }
    out.mkdir(parents=True, exist_ok=True)
    if problems:
        report["development"] = {
            "status": "UNAVAILABLE",
            "reason": "Input preflight failed before any evaluation.",
        }
        report["holdout"] = {
            "status": "UNAVAILABLE",
            "reason": "Development unavailable; holdout not accessed.",
        }
        report["verdicts"] = {}
        report["report_sha256"] = digest(report)
        _write_json(path, report, exclusive=True)
        return report
    development = evaluate_set(
        root,
        checks,
        margins,
        SetWindow(
            "development", _ms(p.development_start), _ms(p.development_end_exclusive)
        ),
        development=True,
        p=p,
    )
    report["development"] = development
    report["development_sha256"] = digest(development)
    report["holdout"] = {
        "status": "NOT_RUN",
        "reason": "Development frozen; run --stage holdout once to claim H.",
    }
    report["verdicts"] = {}
    _write_json(path, report, exclusive=True)
    path.with_suffix(".md").write_text(
        to_markdown(report), encoding="utf-8", newline="\n"
    )
    return report


def _holdout(
    root: Path, out: Path, margin_path: Path, p: IntradayProtocol
) -> dict[str, Any]:
    path = out / f"{p.protocol_id}.json"
    try:
        report = json.loads(path.read_text("utf-8"))
    except FileNotFoundError as exc:
        raise StudyError("Run --stage development first.") from exc
    margins, checks, problems, binding = _inputs(root, margin_path, p)
    development = report.get("development", {})
    if (
        problems
        or report.get("binding") != _jsonable(binding)
        or development.get("status") != "AVAILABLE"
        or report.get("development_sha256") != digest(development)
        or report.get("holdout", {}).get("status") != "NOT_RUN"
    ):
        raise StudyError(
            "Holdout refused: the development result, protocol, margin file or"
            " data differ from the frozen development run (or inputs fail"
            " preflight). Nothing was claimed."
        )
    claim = root / CLAIM_NAME
    try:
        _write_json(
            claim,
            {"binding": binding, "development_sha256": report["development_sha256"]},
            exclusive=True,
        )
    except FileExistsError as exc:
        raise StudyError("IF1 holdout already claimed; no repeat evaluation.") from exc
    holdout = _jsonable(
        evaluate_set(
            root,
            checks,
            margins,
            SetWindow("holdout", _ms(p.holdout_start), _ms(p.holdout_end_exclusive)),
            development=False,
            p=p,
        )
    )
    report["holdout"] = holdout
    report["holdout_exchange_events"] = _jsonable(
        _events(checks, _ms(p.holdout_start), _ms(p.holdout_end_exclusive))
    )
    verdicts: dict[str, Any] = {}
    for test_id, dev in development["tests"].items():
        hurdles = development_hurdles(
            _decimals(dev["costs_1x"]), _decimals(dev["costs_1.5x"]), p
        )
        hurdles += holdout_hurdles(_decimals(holdout["tests"][test_id]["costs_1x"]), p)
        verdicts[test_id] = {"verdict": verdict_for(hurdles), "hurdles": hurdles}
    report["verdicts"] = verdicts
    report.pop("report_sha256", None)
    report["report_sha256"] = digest(report)
    _write_json(path, report)
    path.with_suffix(".md").write_text(
        to_markdown(report), encoding="utf-8", newline="\n"
    )
    return report


def _decimals(summary: dict[str, Any]) -> dict[str, Any]:
    """The JSON summary's judged figures back as Decimal (written as strings)."""

    def number(value: Any) -> Any:
        return None if value is None else D(value)

    return {
        "trades": int(summary["trades"]),
        "expectancy": number(summary["expectancy"]),
        "net_return": number(summary["net_return"]),
        "max_drawdown": number(summary["max_drawdown"]),
        "bootstrap_lower_bound": number(summary.get("bootstrap_lower_bound")),
        "windows": [
            {**w, "pnl_usdt": D(w["pnl_usdt"])} for w in summary.get("windows", [])
        ],
    }


def build_margin_tiers(
    carry_path: Path,
    perp_path: Path,
    out_path: Path,
    p: IntradayProtocol = PROTOCOL,
    effective_from: str | None = None,
) -> dict[str, Any]:
    """Write the IF1 margin file (owner-answer:if1-margin-tiers, #516).

    ``effective_from`` (YYYY-MM-DD, optional) only widens the tiers' start
    EARLIER than the IF1 warm-up start, with identical values, for a study
    whose range begins before it (F-VT's 2020 holdout,
    owner-answer:fvt-margin-dates on #516). Without it the file is unchanged.

    Carry Amendment 1 rule over all 13 symbols: the highest tier-1 maintenance
    rate and the smallest tier-1 cap among the carry file's five symbols and
    the owner-supplied tier-1 values of the eight research perpetuals, applied
    to every symbol for the whole IF1 range with maintenance amount 0.
    Nothing is assumed: a missing or extra symbol, a non-zero maintenance
    amount, or a cap below 4 x capital fails closed and writes nothing.
    """
    carry = load_margin_schedule(carry_path)
    raw = perp_path.read_bytes()
    perp = json.loads(raw)
    source = perp["source"]
    if not isinstance(source, str) or not source.startswith("https://"):
        raise StudyError("Research-perpetual tier file needs its HTTPS source.")
    inputs: dict[str, tuple[Decimal, Decimal]] = {}
    for symbol in CARRY_SYMBOLS:
        first = [t for t in carry.tiers if t.symbol == symbol and t.floor == 0]
        if not first:
            raise StudyError(f"{symbol}: no tier-1 row in the carry margin file.")
        if any(t.amount != 0 for t in first):
            raise StudyError(f"{symbol}: carry tier-1 maintenance amount is not 0.")
        inputs[symbol] = (max(t.rate for t in first), min(t.cap for t in first))
    rows = perp["tier_1"]
    listed = [row["symbol"] for row in rows]
    if sorted(listed) != sorted(RESEARCH_PERP_SYMBOLS):
        raise StudyError(
            "Research-perpetual tier file must list exactly: "
            + ", ".join(RESEARCH_PERP_SYMBOLS)
        )
    for row in rows:
        rate, cap = D(row["maintenance_rate"]), D(row["notional_cap"])
        if (
            D(row["notional_floor"]) != 0
            or D(row["maintenance_amount"]) != 0
            or not D(0) < rate < D(1)
            or cap <= 0
        ):
            raise StudyError(f"{row['symbol']}: invalid tier-1 row.")
        inputs[row["symbol"]] = (rate, cap)
    if sorted(inputs) != sorted(p.symbols):
        raise StudyError("The combined tiers must cover exactly the 13 IF1 symbols.")
    rate = max(value[0] for value in inputs.values())
    cap = min(value[1] for value in inputs.values())
    if cap < p.capital_usdt * 4:
        raise StudyError(
            f"Combined tier-1 cap {cap} USDT is below 4 x capital"
            f" ({p.capital_usdt * 4} USDT; carry Amendment 1)."
        )
    start = p.warmup_start
    if effective_from is not None:
        try:
            date.fromisoformat(effective_from)
        except ValueError as exc:
            raise StudyError(
                f"--effective-from must be YYYY-MM-DD: {effective_from}"
            ) from exc
        if len(effective_from) != 10 or effective_from > p.warmup_start:
            raise StudyError(
                f"--effective-from {effective_from} may only move the start earlier"
                f" than {p.warmup_start}."
            )
        start = effective_from
    document = {
        "source": source,
        "retrieved_at": perp["retrieved_at"],
        "provenance": {
            "rule": (
                "carry Amendment 1 over the 13 IF1 symbols: highest tier-1"
                " maintenance rate and smallest tier-1 cap, maintenance amount 0,"
                " applied to every symbol for the whole IF1 range"
            ),
            "recorded_in": "owner-answer:if1-margin-tiers on #516 (2026-12-10)",
            "carry_file_sha256": carry.content_sha256,
            "carry_source": carry.source,
            "carry_retrieved_at": _jsonable(carry.retrieved_at),
            "research_perp_file_sha256": sha256(raw).hexdigest(),
            "tier_1_inputs": {
                symbol: {"maintenance_rate": str(r), "notional_cap": str(c)}
                for symbol, (r, c) in sorted(inputs.items())
            },
            "combined": {"maintenance_rate": str(rate), "notional_cap": str(cap)},
            **(
                {
                    "effective_from_widened": {
                        "from": f"{p.warmup_start}T00:00:00Z",
                        "to": f"{start}T00:00:00Z",
                        "recorded_in": "owner-answer:fvt-margin-dates on #516",
                    }
                }
                if start != p.warmup_start
                else {}
            ),
        },
        "tiers": [
            {
                "symbol": symbol,
                "effective_from": f"{start}T00:00:00Z",
                "effective_until": f"{p.holdout_end_exclusive}T00:00:00Z",
                "notional_floor": "0",
                "notional_cap": str(cap),
                "maintenance_rate": str(rate),
                "maintenance_amount": "0",
            }
            for symbol in p.symbols
        ],
    }
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8", newline="\n")
    load_margin_schedule(out_path, symbols=p.symbols)  # the study's own reader
    return document


def to_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# IF1 {report['protocol']['protocol_id']} (research simulation only)",
        "",
        f"Pre-registration: {report['protocol']['preregistration']}",
        "",
        "| Test | Verdict | D trades | D expectancy | D max DD | H trades | H net return |",
        "|---|---|---|---|---|---|---|",
    ]
    holdout_tests = report["holdout"].get("tests", {})
    for test_id, test in report["development"].get("tests", {}).items():
        dev = test["costs_1x"]
        hold = holdout_tests.get(test_id, {}).get("costs_1x", {})
        verdict = (
            report.get("verdicts", {})
            .get(test_id, {})
            .get("verdict", "HOLDOUT_NOT_RUN")
        )
        lines.append(
            f"| {test_id} | {verdict} | {dev['trades']} | {dev['expectancy']} "
            f"| {dev['max_drawdown']} | {hold.get('trades', '-')} "
            f"| {hold.get('net_return', '-')} |"
        )
    lines += ["", "## Assumptions", ""] + [f"- {a}" for a in report["assumptions"]]
    lines += ["", "## Limitations", ""] + [f"- {a}" for a in report["limitations"]]
    return "\n".join(lines) + "\n"
