"""`broad-signal-study-v1`, sections 4, 5 and 7: the table of every result, the score,
the luck line and the pick rule.

Results are shares of the book. Each trade is one seventh of the starting book; nothing
is compounded. A day without a closed trade is a zero and stays in the series.
"""

from __future__ import annotations

import random
from array import array
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from functools import cache, cached_property
from itertools import accumulate
from operator import itemgetter
from typing import Any

from trading_platform_api.research.broad_data import DAY_MS, STEP, Market
from trading_platform_api.research.broad_files import DESIGN_COINS, SCREEN_END, ms
from trading_platform_api.research.broad_library import (
    HOLDS,
    LONG,
    LONG_TREND,
    LONG_TREND_STOP,
    SHORT,
    Enter,
    Signal,
    clock,
)
from trading_platform_api.research.broad_times import session
from trading_platform_api.research.broad_trades import (
    ENTRY_DELAY,
    SCREEN_START,
    STRESS,
    Column,
    Said,
    Tools,
    Trade,
    cell,
    check_book,
    hold,
    make_trade,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.intraday_futures import WilderAtr

D = Decimal
FIRST_DAY, END_DAY = SCREEN_START // DAY_MS, SCREEN_END // DAY_MS
MEAN_BLOCK, LUCK_RESAMPLES, LUCK_SEED = 10, 1_000, 20261227
COST_CAP = D("0.10")
TREND = D("0.10")  # BTC over 28 days
TEST_YEARS = (2022, 2023, 2024)
MIN_SCORE, MIN_COINS, MIN_SIGNAL_DAYS = D("2.0"), 4, 20
RARE_BELOW, RARE_YEARS = 60, 3
MAX_CORRELATION, MOST_PICKS = D("0.7"), 3
SIDES = {"long": LONG, "short": SHORT, "both": None}
ONE, ZERO = D(1), D(0)


@cache
def _year(day: int) -> int:
    return datetime.fromtimestamp(day * 86_400, UTC).year


def year(at: int) -> int:
    return _year(at // DAY_MS)


def day_of(day: str) -> int:
    return ms(day) // DAY_MS


# ---- market type, from BTC alone -----------------------------------------------------


def market_types(market: Market) -> dict[int, tuple[str, str]]:
    """UTC day -> (up, down or sideways; calm or wild), known at that day's end. Wild:
    the daily ATR as a share of the close is above the middle of its last 365."""
    tape, atr = market.tape("BTCUSDT", "1d"), WilderAtr(14)
    found: dict[int, tuple[str, str]] = {}
    ranges: list[Decimal] = []
    for index in range(len(tape)):
        if not tape.held(index):
            continue
        c = tape.candle(index)
        trend = wildness = "not known"
        if tape.held(index - 28):
            change = c.close / tape.candle(index - 28).close - 1
            trend = "sideways"
            if abs(change) > TREND:
                trend = "up" if change > 0 else "down"
        value = atr.update(c.high, c.low, c.close)
        if value is not None:
            value /= c.close
            ranges.append(value)
            if len(ranges) >= 365:
                middle = sorted(ranges[-365:])[182]
                wildness = "wild" if value > middle else "calm"
        found[c.open_ms // DAY_MS] = (trend, wildness)
    return found


# ---- daily results and the score ------------------------------------------------------


def daily(trades: Iterable[Trade], places: int = 7) -> dict[int, Decimal]:
    """The book's result per UTC day at 1.5x costs; a trade counts on the day it ends.
    ``places``: each trade is this part of the book."""
    found: dict[int, Decimal] = defaultdict(Decimal)
    for trade in trades:
        found[trade.out // DAY_MS] += trade.net_stress
    return {day: value / places for day, value in found.items()}


def series(days: Mapping[int, Decimal], first: int, end: int) -> list[Decimal]:
    return [days.get(day, ZERO) for day in range(first, end)]


def bootstrap_error(values: Sequence[Decimal], block: int = MEAN_BLOCK) -> Decimal:
    """The standard error of the mean under the platform's stationary block bootstrap
    (mean block 10 days), reckoned exactly instead of by drawing resamples.

    In a resample two days that lie i apart are still neighbours i apart in the data
    with chance q^i, q = 1 - 1/block, and independent otherwise. So the variance of
    the mean is (1/n^2) [sum x^2 + 2 sum_i (1 - i/n) q^i sum_t x_t x_(t+i)], the days
    taken in a circle and x measured from the mean. The two inner sums run backwards
    in one pass."""
    n = len(values)
    with localcontext() as context:
        context.prec = 40
        mean = sum(values, D(0)) / n
        x = [value - mean for value in values]
        q = 1 - D(1) / block
        around = q**n
        a = b = D(0)  # for the last day: sums over i of q^i x and of i q^i x
        power = D(1)
        for i in range(1, n):
            power *= q
            a += power * x[i - 1]
            b += i * power * x[i - 1]
        total = D(0)
        for t in range(n - 1, -1, -1):
            if t < n - 1:
                a = q * (x[t + 1] + a) - around * x[t]
                b = q * b + a - (n - 1) * around * x[t]
            total += x[t] * (x[t] + 2 * (a - b / n))
        return max(total, D(0)).sqrt() / n


def score(values: Sequence[Decimal]) -> Decimal | None:
    """The mean daily result divided by its uncertainty."""
    if len(values) < 2 or not any(values):
        return None
    error = bootstrap_error(values)
    return sum(values, D(0)) / len(values) / error if error else None


def compact(values: Iterable[Decimal]) -> array[int]:
    """A daily series in whole numbers of 10^-12, small enough to keep for each row."""
    return array("q", (int(value * 10**12) for value in values))


LUCK_AT_ONCE = 250


def _from_their_mean(
    rows: Sequence[Sequence[int]],
) -> tuple[list[list[int]], list[float]]:
    """Running sums of each row, taken twice round, and one over its error."""
    scale = 1_000
    sums, errors = [], []
    for row in rows:
        values = [D(value) for value in row]
        error = bootstrap_error(values) if any(values) else D(0)
        if not error:
            continue
        mean = sum(values, D(0)) / len(values)
        whole = [int((value - mean) * scale) for value in values]
        sums.append(list(accumulate(whole + whole, initial=0)))
        errors.append(1 / (float(error) * len(values) * scale))
    return sums, errors


def luck_line(
    rows: Sequence[Sequence[int]],
    *,
    resamples: int = LUCK_RESAMPLES,
    seed: int = LUCK_SEED,
) -> dict[str, Any]:
    """How good the best of these rows looks if none of them is worth anything.

    Every row is measured from its own mean, so its true score is zero. All rows get
    the same resampled days, which keeps the links between them. The rows are
    ``compact`` ones; a score does not depend on the unit."""
    n, rng, draws = len(rows[0]) if rows else 0, random.Random(seed), []
    for _ in range(resamples if n else 0):
        starts, ends, left = [], [], n
        while left:
            # The length of a block: a restart has the chance 1/10 on every day.
            length = 1
            while length < left and rng.randrange(MEAN_BLOCK):
                length += 1
            start = rng.randrange(n)
            starts.append(start)
            ends.append(start + length)
            left -= length
        # ``itemgetter`` of one place gives a number, not a tuple: ask twice for zero.
        draws.append((itemgetter(0, *starts), itemgetter(0, *ends)))
    best, used = [float("-inf")] * resamples, 0
    for first in range(0, len(rows), LUCK_AT_ONCE):  # or the sums fill the memory
        sums, errors = _from_their_mean(rows[first : first + LUCK_AT_ONCE])
        used += len(sums)
        for k, (begin, finish) in enumerate(draws if sums else ()):
            found = max(
                (sum(finish(row)) - sum(begin(row))) * factor
                for row, factor in zip(sums, errors, strict=True)
            )
            best[k] = max(best[k], found)
    if not used:
        return {"rows": 0}
    best.sort()
    return {
        "rows": used,
        "resamples": resamples,
        "seed": seed,
        "best_score_by_luck_median": f"{best[resamples // 2]:.2f}",
        "best_score_by_luck_1_in_20": f"{best[resamples * 95 // 100]:.2f}",
    }


# ---- one row -------------------------------------------------------------------------


def _show(value: Decimal | None, digits: int = 6) -> str | None:
    if value is None:
        return None
    text = f"{value:.{digits}f}"
    return text.removeprefix("-") if not float(text) else text


def drawdown(trades: Iterable[Trade], stress: Decimal, places: int = 7) -> Decimal:
    """The deepest fall of the account from its highest day's end, in shares of the
    starting book. Open trades are valued at each day's end."""
    change: dict[int, Decimal] = defaultdict(Decimal)
    for trade in trades:
        if not trade.marks:  # it began and ended on one day
            change[trade.out // DAY_MS] += trade.net(stress)
            continue
        day, before = trade.entry // DAY_MS, D(0)
        paid = stress * trade.cost_in
        for mark in trade.marks:
            change[day] += mark - paid - before
            before = mark - paid
            day += 1
        change[trade.out // DAY_MS] += trade.net(stress) - before
    value = peak = deepest = D(0)
    for day in sorted(change):
        value += change[day]
        peak = max(peak, value)
        deepest = max(deepest, peak - value)
    return deepest / places


def measures(
    trades: Sequence[Trade], signal_times: Sequence[int], places: int = 7
) -> dict[str, Any]:
    """The figures of section 4 for one set of trades."""
    found: dict[str, Any] = {
        "signals": len(signal_times),
        "trades": len(trades),
        "days_with_a_signal": len({now // DAY_MS for now in signal_times}),
    }
    if not trades:
        return found
    nets = [trade.net_1x for trade in trades]
    wins = [net for net in nets if net > 0]
    losses = [net for net in nets if net <= 0]
    shares = sorted(trade.cost_share for trade in trades)
    small = [trade.small for trade in trades]
    known = None not in small
    return found | {
        "win_rate": _show(D(len(wins)) / len(nets), 4),
        "average_win": _show(sum(wins, D(0)) / len(wins)) if wins else None,
        "average_loss": _show(sum(losses, D(0)) / len(losses)) if losses else None,
        "before_costs": _show(sum((t.gross for t in trades), D(0)) / places),
        "after_costs_1x": _show(sum(nets, D(0)) / places),
        "after_costs_1_5x": _show(sum((t.net_stress for t in trades), D(0)) / places),
        "drawdown_1x": _show(drawdown(trades, ONE, places)),
        "drawdown_1_5x": _show(drawdown(trades, STRESS, places)),
        "cost_share_of_risk": _show(shares[len(shares) // 2], 4),
        "trades_within_cost_cap": _show(
            D(sum(share <= COST_CAP for share in shares)) / len(shares), 4
        ),
        "too_small_share": _show(D(small.count(True)) / len(small), 4)
        if known
        else None,
        "small_account": ("no" if 4 * small.count(True) >= len(small) else "yes")
        if known
        else "not known",
    }


def _groups(
    coin: str, now: int, types: Mapping[int, tuple[str, str]]
) -> tuple[str, ...]:
    """Where a signal belongs. The market type is that of the last complete day."""
    trend, wildness = types.get(now // DAY_MS - 1, ("not known", "not known"))
    return (
        f"coin {coin}",
        f"year {year(now + ENTRY_DELAY)}",
        f"trend {trend}",
        f"market {wildness}",
        f"session {session(now + ENTRY_DELAY)}",
    )


def splits(
    trades: Sequence[Trade],
    signals: Sequence[tuple[int, Enter]],
    where: Callable[[str, int], tuple[str, ...]],
    places: int = 7,
) -> dict[str, dict[str, Any]]:
    by_trade: dict[str, list[Trade]] = defaultdict(list)
    by_signal: dict[str, list[int]] = defaultdict(list)
    for trade in trades:
        for key in where(trade.coin, trade.now):
            by_trade[key].append(trade)
    for now, enter in signals:
        for key in where(enter.coin, now):
            by_signal[key].append(now)
    found = {}
    for key in sorted(by_signal):
        found[key] = measures(by_trade.get(key, []), by_signal[key], places)
        if key.startswith("session "):
            few = found[key]["days_with_a_signal"] < MIN_SIGNAL_DAYS
            found[key]["mark"] = "too few to judge" if few else ""
    return found


# ---- one signal on one timeframe -------------------------------------------------------


class Bench:
    """All trades of one signal on one timeframe, each reckoned once."""

    def __init__(self, tools: Tools, signal: Signal, timeframe: str, said: Said):
        self.tools, self.signal, self.timeframe = tools, signal, timeframe
        self.said = said
        self.columns = [hold(hours) for hours in HOLDS[timeframe]]
        if own := signal.own_exit:
            longest = HOLDS[timeframe][-1]
            if own.candles is not None:
                candles = own.candles * STEP[clock(timeframe)] // HOUR_MS
                longest = min(longest, candles)
            default = signal.default_hold(timeframe)
            if own.at_default:
                longest = default
            self.columns.append(Column(longest, default, True, own.own_stop))
        if signal.long_trend:
            self.columns.append(
                Column(LONG_TREND, LONG_TREND_STOP, own=True, long_trend=True)
            )
        # Trades are kept for one way to end at a time, or the memory would grow.
        self.made: dict[tuple[int, Column, bool], Trade | str] = {}

    def maker(self, column: Column, stopped: bool) -> Callable[[int], Trade | str]:
        def make(place: int) -> Trade | str:
            key = (place, column, stopped)
            if key not in self.made:
                now, enter = self.said.enters[place]
                self.made[key] = make_trade(
                    self.tools,
                    now,
                    enter,
                    column,
                    stopped=stopped,
                    leaves=self.said.leaves.get((enter.coin, enter.side), ()),
                )
            return self.made[key]

        return make

    def rows(
        self, types: Mapping[int, tuple[str, str]]
    ) -> Iterator[tuple[dict[str, Any], list[Decimal]]]:
        """Every row of the table, good or bad, with its daily series."""

        @cache
        def where(coin: str, now: int) -> tuple[str, ...]:
            return _groups(coin, now, types)

        for column in self.columns:
            for stopped in (True, False):
                self.made.clear()
                make = self.maker(column, stopped)
                for side, wanted in SIDES.items():
                    for owner_hours in (False, True):
                        trades, not_traded, signals = cell(
                            self.said, make, side=wanted, owner_hours=owner_hours
                        )
                        places = self.tools.slots
                        check_book(trades, places)
                        days = series(daily(trades, places), FIRST_DAY, END_DAY)
                        times = [now for now, _ in signals]
                        yield (
                            {
                                "signal": self.signal.code,
                                "timeframe": self.timeframe,
                                "side": side,
                                "hold": column.name,
                                "stop": "with stop" if stopped else "time exit alone",
                                "hours": "owner's hours" if owner_hours else "all",
                                "comparison": self.timeframe in self.signal.comparison,
                                "control": self.signal.control,
                                **measures(trades, times, places),
                                "score_1_5x": _show(score(days), 3),
                                "not_traded": not_traded,
                                "by": splits(trades, signals, where, places),
                            },
                            days,
                        )


# ---- the pick (section 5) and rare units (section 7) -----------------------------------


@dataclass
class Unit:
    """One signal on one timeframe: both sides, all hours, the standard stop, 1.5x."""

    code: str
    timeframe: str
    comparison: bool
    rare: bool
    holds: dict[int, str]  # year -> the hold used in it
    trades: list[Trade]
    signal_days: int
    by_hand: bool | None  # None: no trade in the owner's hours
    control: bool = False
    coin: str | None = None  # bound to this coin

    @cached_property
    def days(self) -> dict[int, Decimal]:
        return daily(self.trades)

    @cached_property
    def score(self) -> Decimal | None:
        first = FIRST_DAY if self.rare else day_of("2022-01-01")
        return score(series(self.days, first, END_DAY))

    def by_year(self) -> dict[int, Decimal]:
        found = dict.fromkeys(self.holds, D(0))
        for trade in self.trades:
            found[year(trade.entry)] += trade.net_stress / 7
        return found

    def by_coin(self) -> dict[str, Decimal]:
        found = dict.fromkeys(DESIGN_COINS, D(0))
        for trade in self.trades:
            found[trade.coin] += trade.net_stress / 7
        return found

    def not_pickable(self) -> list[str]:
        """Every condition of section 5 or 7 that it fails. None: it may be picked."""
        years, coins = self.by_year(), self.by_coin()
        good_years = sum(value > 0 for value in years.values())
        within = sum(trade.cost_share <= COST_CAP for trade in self.trades)
        checks = {
            "comparison": self.comparison,
            "control": self.control,
            "score below 2.0": self.score is None or self.score < MIN_SCORE,
            "not above zero in enough years": good_years
            < (RARE_YEARS if self.rare else len(TEST_YEARS)),
            "not above zero in 4 coins": self.coin is None
            and sum(value > 0 for value in coins.values()) < MIN_COINS,
            "not above zero on its coin": self.coin is not None
            and coins[self.coin] <= 0,
            "cost over 10% of the risk in more than half its trades": 2 * within
            < len(self.trades)
            or not self.trades,
            "under 20 days with a signal": self.signal_days < MIN_SIGNAL_DAYS,
        }
        return [name for name, failed in checks.items() if failed]


def best_hold(bench: Bench, before: int) -> Column | None:
    """The hold with the highest score on trades that ended before that year. The
    first of the list wins a tie."""
    best: tuple[Decimal, Column] | None = None
    for column in bench.columns:
        bench.made.clear()
        trades, _, _ = cell(bench.said, bench.maker(column, True))
        values = series(daily(trades), FIRST_DAY, day_of(f"{before}-01-01"))
        found = score(values)
        if found is not None and (best is None or found > best[0]):
            best = (found, column)
    return best[1] if best else None


def unit(bench: Bench) -> Unit:
    signal, timeframe = bench.signal, bench.timeframe
    heard = [now for now, _ in bench.said.enters]
    entered = [now + ENTRY_DELAY for now in heard]
    test_days = {
        now // DAY_MS
        for now, at in zip(heard, entered, strict=True)
        if year(at) in TEST_YEARS
    }
    rare = len(test_days) < RARE_BELOW
    default = hold(signal.default_hold(timeframe))
    if rare:
        years = tuple(range(year(SCREEN_START), TEST_YEARS[-1] + 1))
        holds = dict.fromkeys(years, default)
    else:
        years = TEST_YEARS
        holds = {y: best_hold(bench, y) or default for y in years}

    def make(place: int) -> Trade | str:
        return bench.maker(holds[year(entered[place])], True)(place)

    # Only signals of the judged years, so that no earlier trade holds a coin.
    chosen = [i for i, at in enumerate(entered) if year(at) in holds]
    said = Said([bench.said.enters[i] for i in chosen], bench.said.leaves)
    trades, _, _ = cell(said, lambda place: make(chosen[place]))
    by_hand, _, _ = cell(said, lambda place: make(chosen[place]), owner_hours=True)
    return Unit(
        code=signal.code,
        timeframe=timeframe,
        comparison=timeframe in signal.comparison,
        rare=rare,
        holds={y: column.name for y, column in holds.items()},
        trades=trades,
        signal_days=len({heard[i] // DAY_MS for i in chosen}),
        by_hand=sum((trade.net_stress for trade in by_hand), D(0)) > 0
        if by_hand
        else None,
        control=signal.control,
        coin=signal.coin,
    )


def correlation(one: Sequence[Decimal], two: Sequence[Decimal]) -> Decimal:
    a, b = sum(one, D(0)) / len(one), sum(two, D(0)) / len(two)
    x, y = [value - a for value in one], [value - b for value in two]
    both = sum((v * w for v, w in zip(x, y, strict=True)), D(0))
    size = (sum((v * v for v in x), D(0)) * sum((w * w for w in y), D(0))).sqrt()
    return both / size if size else D(0)


def pick(units: Sequence[Unit]) -> tuple[list[Unit], list[dict[str, Any]]]:
    """At most three, the highest scores first; and what became of every unit."""
    picked: list[Unit] = []
    report = []
    first = day_of("2022-01-01")  # both were judged on these days, rare or not

    def order(u: Unit) -> tuple[Decimal, str, str]:
        return (-(u.score if u.score is not None else D("-1e9")), u.code, u.timeframe)

    for one in sorted(units, key=order):
        reasons = one.not_pickable()
        if not reasons:
            if any(one.code == other.code for other in picked):
                reasons = ["another timeframe of this signal is picked"]
            elif near := [
                other
                for other in picked
                if correlation(
                    series(one.days, first, END_DAY), series(other.days, first, END_DAY)
                )
                > MAX_CORRELATION
            ]:
                reasons = [f"moves with {near[0].code} {near[0].timeframe}"]
            elif len(picked) == MOST_PICKS:
                reasons = ["three are picked already"]
        if not reasons:
            picked.append(one)
        report.append(
            {
                "signal": one.code,
                "timeframe": one.timeframe,
                "score": _show(one.score, 3),
                "rare": one.rare,
                "holds": {str(y): name for y, name in one.holds.items()},
                "trades": len(one.trades),
                "days_with_a_signal": one.signal_days,
                "by_year": {str(y): _show(v) for y, v in one.by_year().items()},
                "by_coin": {coin: _show(v) for coin, v in one.by_coin().items()},
                "by_hand": "no trades in the owner's hours"
                if one.by_hand is None
                else "yes"
                if one.by_hand
                else "not tradable by hand",
                "picked": not reasons,
                "why_not": reasons,
            }
        )
    return picked, report
