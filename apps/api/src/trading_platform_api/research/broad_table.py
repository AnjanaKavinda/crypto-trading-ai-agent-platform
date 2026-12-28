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
from decimal import Decimal, localcontext
from functools import cache, cached_property
from itertools import accumulate
from operator import itemgetter
from typing import Any

from trading_platform_api.research.broad_data import (
    DAY_MS,
    SCREEN_START,
    STEP,
    Market,
)
from trading_platform_api.research.broad_files import (
    DESIGN_COINS,
    SCREEN_END,
    ms,
    stamp,
)
from trading_platform_api.research.broad_library import (
    HOLDS,
    LONG,
    LONG_TREND,
    LONG_TREND_STOP,
    SHORT,
    Signal,
    clock,
)
from trading_platform_api.research.broad_market import (
    ANY_TIME,
    X0,
    X0_HOLDS,
    AnyTime,
    Baseline,
)
from trading_platform_api.research.broad_times import session, year
from trading_platform_api.research.broad_trades import (
    ENTRY_DELAY,
    STRESS,
    Column,
    Said,
    Tools,
    Trade,
    cell,
    check_book,
    hold,
    in_owner_hours,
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
LARGE_FALL = D("0.25")
SIDES = {"long": LONG, "short": SHORT, "both": None}
ONE, ZERO = D(1), D(0)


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


Places = Callable[[Sequence[int]], tuple[int, ...]]


def block_draws(
    n: int, resamples: int, rng: random.Random
) -> Iterator[tuple[Places, Places]]:
    """Resamples of the stationary block bootstrap: for each, the places where its
    blocks begin and end in the running sums of a series taken twice round."""
    for _ in range(resamples):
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
        yield itemgetter(0, *starts), itemgetter(0, *ends)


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
    n = len(rows[0]) if rows else 0
    draws = list(block_draws(n, resamples if n else 0, random.Random(seed)))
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
    trades: Sequence[Trade], signals: int, signal_days: int, places: int = 7
) -> dict[str, Any]:
    """The figures of section 4 for one set of trades."""
    found: dict[str, Any] = {
        "signals": signals,
        "trades": len(trades),
        "days_with_a_signal": signal_days,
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
        "above_the_market": _show(
            sum((t.gross - t.market for t in trades), D(0)) / places
        ),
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


Where = Callable[[str, int], tuple[str, ...]]
Heard = dict[str, tuple[int, int]]  # group -> signals, days with a signal
WHOLE = "all"


def count_signals(signals: Iterable[tuple[int, str]], where: Where) -> Heard:
    """How many signals, and on how many days: in all and in every group."""
    count: dict[str, int] = {WHOLE: 0}
    days: dict[str, set[int]] = defaultdict(set)
    for now, coin in signals:
        for key in (WHOLE, *where(coin, now)):
            count[key] = count.get(key, 0) + 1
            days[key].add(now // DAY_MS)
    return {key: (number, len(days[key])) for key, number in count.items()}


def splits(
    trades: Sequence[Trade], heard: Heard, where: Where, places: int = 7
) -> dict[str, dict[str, Any]]:
    by_trade: dict[str, list[Trade]] = defaultdict(list)
    for trade in trades:
        for key in where(trade.coin, trade.now):
            by_trade[key].append(trade)
    found = {}
    for key in sorted(set(heard) - {WHOLE}):
        found[key] = measures(by_trade.get(key, []), *heard[key], places)
        if key.startswith("session "):
            few = found[key]["days_with_a_signal"] < MIN_SIGNAL_DAYS
            found[key]["mark"] = "too few to judge" if few else ""
    return found


def table_row(
    names: Mapping[str, Any],
    trades: Sequence[Trade],
    heard: Heard,
    not_traded: Mapping[str, int],
    where: Where,
    places: int,
) -> tuple[dict[str, Any], list[Decimal]]:
    check_book(trades, places)
    days = series(daily(trades, places), FIRST_DAY, END_DAY)
    row = {
        **names,
        **measures(trades, *heard[WHOLE], places),
        "score_1_5x": _show(score(days), 3),
        "not_traded": dict(not_traded),
        "by": splits(trades, heard, where, places),
    }
    return row, days


def any_time_rows(
    tools: Tools, baseline: Baseline, types: Mapping[int, tuple[str, str]]
) -> Iterator[tuple[dict[str, Any], list[Decimal]]]:
    """X0's rows. A long and a short at every close make no third row together."""
    x0 = AnyTime(tools)

    def where(coin: str, now: int) -> tuple[str, ...]:
        return _groups(coin, now, types)

    for owner_hours in (False, True):
        closes = (
            (now, coin)
            for coin in tools.market.coins
            for now in x0.closes(coin)
            if not owner_hours or in_owner_hours(now)
        )
        heard = count_signals(closes, where)
        for hours in X0_HOLDS:
            for stopped in (True, False):
                for name in ("long", "short"):
                    side = SIDES[name] or LONG
                    trades: list[Trade] = []
                    not_traded: dict[str, int] = defaultdict(int)
                    for made in x0.trades(
                        side, hours, stopped=stopped, owner_hours=owner_hours
                    ):
                        if isinstance(made, str):
                            not_traded[made] += 1
                            continue
                        object.__setattr__(made, "market", baseline.of(made))
                        trades.append(made)
                    left = heard[WHOLE][0] - len(trades) - sum(not_traded.values())
                    not_traded["a trade was open"] = left
                    names = {
                        "signal": X0.code,
                        "timeframe": ANY_TIME,
                        "side": name,
                        "hold": f"{hours}h",
                        "stop": "with stop" if stopped else "time exit alone",
                        "hours": "owner's hours" if owner_hours else "all",
                        "comparison": False,
                        "control": True,
                        "remark": "",
                    }
                    yield table_row(
                        names, trades, heard, not_traded, where, tools.slots
                    )


# ---- one signal on one timeframe -------------------------------------------------------


class Bench:
    """All trades of one signal on one timeframe, each reckoned once."""

    def __init__(
        self,
        tools: Tools,
        signal: Signal,
        timeframe: str,
        said: Said,
        baseline: Baseline | None = None,
    ) -> None:
        self.baseline = baseline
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
            stop_hours = own.stop_hours or default
            self.columns.append(Column(longest, stop_hours, True, own.own_stop))
        if signal.long_trend:
            self.columns.append(
                Column(LONG_TREND, LONG_TREND_STOP, own=True, long_trend=True)
            )
        self.default = hold(signal.default_hold(timeframe))
        if signal.own_exit and signal.own_exit.is_default:
            self.default = next(column for column in self.columns if column.own)
        # Trades are kept for one way to end at a time, or the memory would grow.
        self.made: dict[tuple[int, Column, bool], Trade | str] = {}

    def maker(self, column: Column, stopped: bool) -> Callable[[int], Trade | str]:
        def make(place: int) -> Trade | str:
            key = (place, column, stopped)
            if key not in self.made:
                now, enter = self.said.enters[place]
                made = self.made[key] = make_trade(
                    self.tools,
                    now,
                    enter,
                    column,
                    stopped=stopped,
                    leaves=self.said.leaves.get((enter.coin, enter.side), ()),
                )
                if self.baseline is not None and isinstance(made, Trade):
                    value = self.baseline.of(made, enter.hedge)
                    object.__setattr__(made, "market", value)
            return self.made[key]

        return make

    def rows(
        self, types: Mapping[int, tuple[str, str]]
    ) -> Iterator[tuple[dict[str, Any], list[Decimal]]]:
        """Every row of the table, good or bad, with its daily series."""

        @cache
        def where(coin: str, now: int) -> tuple[str, ...]:
            return _groups(coin, now, types)

        heard = {
            (side, owner_hours): count_signals(
                (
                    (now, enter.coin)
                    for now, enter in self.said.enters
                    if (side is None or enter.side == side)
                    and (not owner_hours or in_owner_hours(now))
                ),
                where,
            )
            for side in SIDES.values()
            for owner_hours in (False, True)
        }
        for column in self.columns:
            for stopped in (True, False):
                self.made.clear()
                make = self.maker(column, stopped)
                for side, wanted in SIDES.items():
                    for owner_hours in (False, True):
                        trades, not_traded, _ = cell(
                            self.said, make, side=wanted, owner_hours=owner_hours
                        )
                        names = {
                            "signal": self.signal.code,
                            "timeframe": self.timeframe,
                            "side": side,
                            "hold": column.name,
                            "stop": "with stop" if stopped else "time exit alone",
                            "hours": "owner's hours" if owner_hours else "all",
                            "comparison": self.timeframe in self.signal.comparison,
                            "control": self.signal.control,
                            "remark": remark(column),
                        }
                        yield table_row(
                            names,
                            trades,
                            heard[wanted, owner_hours],
                            not_traded,
                            where,
                            self.tools.slots,
                        )


def remark(column: Column) -> str:
    """A trade must be able to run its whole hold before 2025: for the long trend that
    leaves nine months of 2024."""
    if not column.long_trend:
        return ""
    last = SCREEN_END - column.hours * HOUR_MS - 1
    return f"2024 holds entries to {stamp(last)[:10]} only"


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
    remark: str = ""
    final: FinalHold | None = None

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

    def largest_fall(self) -> Decimal:
        """At 1.5x costs, on the three test years, in shares of the book."""
        chosen = [t for t in self.trades if year(t.entry) in TEST_YEARS]
        return drawdown(chosen, STRESS)

    def above_the_market(self) -> Decimal:
        """Before costs, over the three test years (addendum 2)."""
        chosen = [t for t in self.trades if year(t.entry) in TEST_YEARS]
        return sum((t.gross - t.market for t in chosen), D(0)) / 7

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


@dataclass(frozen=True)
class FinalHold:
    """The hold that a pick takes to the unseen test (issuecomment-8120727092). Its
    own figures on the three test years are for information: it was chosen with those
    years in view."""

    name: str | None  # None: no hold keeps to the cost cap
    by_year: Mapping[int, Decimal]
    score: Decimal | None


class Holds:
    """Every hold of a unit on all its trades, each made once."""

    def __init__(self, bench: Bench) -> None:
        self.bench = bench
        self.found: list[tuple[Column, dict[int, Decimal], bool]] = []
        for column in bench.columns:
            bench.made.clear()
            trades, _, _ = cell(bench.said, bench.maker(column, True))
            within = sum(trade.cost_share <= COST_CAP for trade in trades)
            self.found.append((column, daily(trades), 2 * within >= len(trades)))

    def best(self, before: int, *, within_cap: bool = False) -> Column | None:
        """The highest score on trades that ended before that year. The first of the
        list, the shorter one, wins a tie."""
        best: tuple[Decimal, Column] | None = None
        for column, days, within in self.found:
            if within_cap and not within:
                continue
            found = score(series(days, FIRST_DAY, day_of(f"{before}-01-01")))
            if found is not None and (best is None or found > best[0]):
                best = (found, column)
        return best[1] if best else None


def final_hold(bench: Bench, column: Column | None) -> FinalHold:
    if column is None:
        return FinalHold(None, {}, None)
    entered = [now + ENTRY_DELAY for now, _ in bench.said.enters]
    chosen = [i for i, at in enumerate(entered) if year(at) in TEST_YEARS]
    said = Said([bench.said.enters[i] for i in chosen], bench.said.leaves)
    make = bench.maker(column, True)
    trades, _, _ = cell(said, lambda place: make(chosen[place]))
    by_year = dict.fromkeys(TEST_YEARS, D(0))
    for trade in trades:
        by_year[year(trade.entry)] += trade.net_stress / 7
    days = series(daily(trades), day_of("2022-01-01"), END_DAY)
    return FinalHold(column.name, by_year, score(days))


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
    default = bench.default
    final: Column | None = default
    if rare:
        years = tuple(range(year(SCREEN_START), TEST_YEARS[-1] + 1))
        holds = dict.fromkeys(years, default)
    else:
        years = TEST_YEARS
        every = Holds(bench)
        holds = {y: every.best(y) or default for y in years}
        # The unseen window is treated as the next test year.
        final = every.best(TEST_YEARS[-1] + 1, within_cap=True)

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
        final=final_hold(bench, final),
        remark="; ".join(sorted({remark(column) for column in holds.values()} - {""})),
    )


def correlation(one: Sequence[Decimal], two: Sequence[Decimal]) -> Decimal:
    a, b = sum(one, D(0)) / len(one), sum(two, D(0)) / len(two)
    x, y = [value - a for value in one], [value - b for value in two]
    both = sum((v * w for v, w in zip(x, y, strict=True)), D(0))
    size = (sum((v * v for v in x), D(0)) * sum((w * w for w in y), D(0))).sqrt()
    return both / size if size else D(0)


def _final(one: Unit) -> dict[str, Any] | None:
    """Shown for a pick alone: the choice comes after the pick and changes nothing."""
    if one.final is None:
        return None
    return {
        "hold": one.final.name or "none keeps to the cost cap: back to the owner",
        "for_information": {
            "by_year": {str(y): _show(v) for y, v in one.final.by_year.items()},
            "score_2022_2024": _show(one.final.score, 3),
        },
    }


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
                "above_the_market": _show(one.above_the_market()),
                "market_mark": ""
                if one.above_the_market() > 0
                else "no better than being in the market",
                "largest_fall": _show(one.largest_fall()),
                "fall_mark": "large fall" if one.largest_fall() > LARGE_FALL else "",
                "final_hold": _final(one) if not reasons else None,
                "remark": one.remark,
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
