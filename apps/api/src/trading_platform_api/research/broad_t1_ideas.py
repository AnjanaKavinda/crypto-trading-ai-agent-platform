"""`t1-ideas-old-years-v1`: four changed versions of T1, their lines and random accounts.

The approved texts are issuecomment-8173929972 and its addition 1, issuecomment-8174084593
(which wins on wording). T1 and the hand view are imported as they stand. What is new:

- **1a** no new trades while BTC's market is wild;
- **2a** a time limit of 30 days in place of 10;
- **2b** after 10 days a trade behind its entry price is closed as now; for one ahead the
  stop moves to the entry price, and it ends at the opposite cross, the stop or 30 days;
- **3a** only coins whose efficiency ratio is in the upper half of their account;
- the 1,000 random accounts beside 3a, and the lines A1 to A6.

``broad_t1_ideas_study`` runs them and writes the report. This is a search on years
already seen: it proves nothing by itself.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction
from typing import Any

from trading_platform_api.research.broad_data import DAY_MS, QUARTER, STEP, Market
from trading_platform_api.research.broad_files import stamp
from trading_platform_api.research.broad_hand import (
    TOO_LATE,
    HandTrade,
    Member,
    entry_time,
    first_inside,
)
from trading_platform_api.research.broad_hand_study import YEARS, _fall
from trading_platform_api.research.broad_library import Enter
from trading_platform_api.research.broad_t1_check import LONGEST, _WholeHold
from trading_platform_api.research.broad_table import END_DAY, FIRST_DAY, score, series
from trading_platform_api.research.broad_times import year
from trading_platform_api.research.broad_trades import (
    Tools,
    _by_price,
    _distance,
    _Leg,
    in_owner_hours,
    last_close,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
ZERO = D(0)
LONG_LIMIT = 720  # hours: the 30 days of 2a and 2b
IDEAS = {"idea 1": ("1a",), "idea 2": ("2a", "2b"), "idea 3": ("3a",)}
VERSIONS = tuple(name for names in IDEAS.values() for name in names)

# How a trade of 2b can end, beside "stop", "own exit" and "time" of the hand view.
BEHIND = "closed at day 10, not ahead"
THROUGH = "closed at day 10, open at or beyond entry"
AT_ENTRY = "stop at the entry price"
# What can be marked at a decision at day 10.
DELAYED = "the checkpoint was delayed, as its candle is missing"
SUBSTITUTED = "the last known price decided, as the deciding candle is missing"
AT_NIGHT = "the decision fell outside his hours"


# ---- how trades are closed: 2a and 2b --------------------------------------------------------


def his_hours(member: Member, now: int) -> bool:
    return in_owner_hours(now) and in_owner_hours(entry_time(now, member.timeframe))


class CutView(_WholeHold):
    """Unchanged T1, or 2a, without the entries whose 30 days end after the data. That is
    settled from the entry time alone. It never touches the exit of an open trade."""

    def trade(self, member: Member, now: int, enter: Enter) -> HandTrade | str:
        last = entry_time(now, member.timeframe) + LONG_LIMIT * HOUR_MS
        if his_hours(member, now) and last >= self.tools.end:
            return TOO_LATE
        return super().trade(member, now, enter)


class MovedStopView(CutView):
    """2b. The checkpoint is the moment at which unchanged T1 closes the trade by time."""

    def __init__(self, *given: Any, **named: Any) -> None:
        super().__init__(*given, **named)
        self._decided: dict[tuple[str, int, int], tuple[str, ...]] = {}

    def at_day_10(
        self, trades: Iterable[HandTrade]
    ) -> dict[tuple[str, int, int], tuple[str, ...]]:
        """Those of these trades that came to the decision, with what was not normal
        about it. A trade can have more than one mark."""
        keys = ((t.coin, t.side, t.now) for t in trades)
        return {key: self._decided[key] for key in keys if key in self._decided}

    def _make(self, member: Member, now: int, enter: Enter) -> HandTrade | str:
        as_now = replace(member, column=replace(member.column, hours=LONGEST))
        ten = super()._make(as_now, now, enter)
        if isinstance(ten, str) or ten.why != "time":
            return ten  # an earlier stop or opposite cross cancels all the rest
        point, entry, side = ten.out, ten.entry, ten.side
        tape = self.tools.market.tape(enter.coin, "15m")
        leaves = member.said.leaves.get((enter.coin, side), ())
        due, out, why = self._planned([tape], now, entry, enter, member.column, leaves)
        if out is None:
            return TOO_LATE
        if out == point:  # an opposite cross due at the checkpoint goes first
            return replace(ten, due=due, why=why)
        leg = _Leg(self.tools, enter.coin, side, entry)
        # The 15m candle that ended 15 minutes before the checkpoint decides.
        self._decided[enter.coin, side, now] = tuple(
            name
            for name, so in (
                (DELAYED, point != entry + LONGEST * HOUR_MS),
                (SUBSTITUTED, not tape.held(tape.index(point - 2 * QUARTER))),
                (AT_NIGHT, not in_owner_hours(point - QUARTER)),
            )
            if so
        )
        if side * (last_close(tape, point - QUARTER) - leg.price) <= 0:
            return replace(ten, why=BEHIND)
        if side * (tape.open[tape.index(point)] - leg.price) <= 0:
            return replace(ten, why=THROUGH)
        end = _by_price(leg, point, out, ZERO, None)
        free, prices = out, [D(tape.open[tape.index(out)])]
        if end is not None:
            out, free, prices, _ = end
            due, why = out, AT_ENTRY
        atr = self.tools.hourly_atr(enter.coin, now) or ZERO
        away = _distance(enter, member.column, leg, atr) / leg.price
        return self._sized(
            member.name, enter, now, entry, due, out, free, why, False,
            [leg], prices, away,
        )  # fmt: skip


def check_time_exits(tools: Tools, member: Member) -> None:
    """Every signal that the entry time admits must have a price for its time exit before
    the end of the data, after 10 and after 30 days. If not, the input is at fault; a
    later cross or stop does not make up for it."""
    for now, enter in member.said.enters:
        entry = entry_time(now, member.timeframe)
        tape = tools.market.tape(enter.coin, "15m")
        if not his_hours(member, now) or not tape.held(tape.index(entry)):
            continue
        for hours in (LONGEST, LONG_LIMIT):
            due = at = entry + hours * HOUR_MS
            while at < tools.end and not tape.held(tape.index(at)):
                at = first_inside(at + QUARTER)
            if due < tools.end <= at:
                raise ReadOnlyError(
                    f"INPUT_FAULT: {enter.coin}, signal of {stamp(now)}: no price for"
                    f" its exit after {hours // 24} days. Nothing was judged"
                )


# ---- which coins: 3a -------------------------------------------------------------------------

STEPS = 30  # completed 4h candles; 31 closes
NOT_LISTED = "not ranked: not listed long enough"
MISSING = "not ranked: a candle is missing"
LOWER_HALF = "its efficiency ratio is in the lower half"
FOUR_HOURS = STEP["4h"]


def efficiency(market: Market, coin: str, now: int) -> Fraction | str:
    """Of the 31 scheduled 4h closes from ``now`` - 124 h to ``now`` - 4 h: the change
    from the first to the last, over the sum of the changes between them. Exact, so that
    a tie is a tie. Or the reason why the coin is not ranked."""
    tape = market.tape(coin, "4h")
    first = now - (STEPS + 2) * FOUR_HOURS  # the open of the candle of the first close
    if not len(tape) or tape.first > first:
        return NOT_LISTED
    places = range(tape.index(first), tape.index(first) + STEPS + 1)
    if not all(tape.held(place) for place in places):
        return MISSING
    closes = [tape.close[place] for place in places]
    path = sum(abs(b - a) for a, b in zip(closes, closes[1:], strict=False))
    return Fraction(abs(closes[-1] - closes[0]), path) if path else Fraction(0)


@dataclass(frozen=True)
class Moment:
    """The ranking of one account at the close of a signal candle, for every signal of
    that moment, and before any limit of the account is looked at."""

    now: int
    ratios: Mapping[str, Fraction | str]  # every coin of the account, in its order
    ranked: tuple[str, ...]  # in the order of the account, not of the ratio
    allowed: frozenset[str]

    def reason(self, coin: str) -> str | None:
        if coin in self.allowed:
            return None
        ratio = self.ratios[coin]
        return ratio if isinstance(ratio, str) else LOWER_HALF


def rank(now: int, ratios: Mapping[str, Fraction | str]) -> Moment:
    """The upper half, rounded up. A tie goes to the coin that comes first."""
    known = {coin: one for coin, one in ratios.items() if isinstance(one, Fraction)}
    ranked = tuple(known)
    best = sorted(ranked, key=lambda coin: -known[coin])  # keeps the order in a tie
    return Moment(now, ratios, ranked, frozenset(best[: (len(ranked) + 1) // 2]))


def moments(market: Market, member: Member) -> dict[int, Moment]:
    """Every moment at which T1 gives a signal on a coin of the account, in order of
    time, also outside his hours."""
    return {
        now: rank(now, {coin: efficiency(market, coin, now) for coin in market.coins})
        for now in sorted({now for now, _ in member.said.enters})
    }


# ---- the random accounts -----------------------------------------------------------------------

SEED, REPLICAS, BELOW = 20261229, 1_000, 900
ACCOUNTS = {"seven": 1, "six": 2}
GENERATOR = (
    "The Mersenne Twister (MT19937) of Python's `random.Random`, seeded with the whole"
    f" number {SEED} x 100000 + 10000 x account + replica (account 1: seven coins, 2: six"
    " coins; replica 1 to 1000), and asked only for `getrandbits(32)`. Drawing routine,"
    " version 1: at each moment, in order of time, the ranked coins stand in the order of"
    " the account; as often as 3a allows coins, a number x is drawn, drawn again while x"
    " is not below the largest multiple of the coins left, and the coin at place x modulo"
    " the coins left is taken out. Nothing is drawn where no coin is ranked."
)
# SYNTHETIC: the first draws of replica 1 of each account, at three moments that let 4 of
# 7, 3 of 6 and 1 of 1 coin trade.
EXAMPLE_MOMENTS = (("A", "B", "C", "D", "E", "F", "G"), tuple("ABCDEF"), ("C",))


def stream(account: str, replica: int) -> random.Random:
    return random.Random(SEED * 100_000 + ACCOUNTS[account] * 10_000 + replica)


def draw(rng: random.Random, ranked: Sequence[str], count: int) -> tuple[str, ...]:
    """``count`` of the ranked coins, evenly and without putting back."""
    left, taken = list(ranked), []
    for _ in range(count):
        most = 2**32 - 2**32 % len(left)
        while (x := rng.getrandbits(32)) >= most:
            pass
        taken.append(left.pop(x % len(left)))
    return tuple(taken)


def drawn(
    account: str, replica: int, ranking: Mapping[int, Moment]
) -> dict[int, frozenset[str]]:
    """The coins one random account may trade at each moment. Nothing that it holds is
    asked, so its draws never depend on it."""
    rng = stream(account, replica)
    return {
        now: frozenset(draw(rng, one.ranked, len(one.allowed)))
        for now, one in ranking.items()
    }


def example(account: str) -> list[str]:
    rng = stream(account, 1)
    return [
        "".join(draw(rng, coins, (len(coins) + 1) // 2)) for coins in EXAMPLE_MOMENTS
    ]


# ---- the lines ------------------------------------------------------------------------------------

LEAST_SCORE, LEAST_YEARS = D("1.0"), 3
STAGE_A = ("A1", "A2", "A3", "A4", "A5", "A6")
STAGE_B = ("A1", "A4", "A5", "A6")
MET, NOT_MET = "met", "NOT met"


@dataclass(frozen=True)
class Result:
    """What the lines look at: one account after 1.5x costs."""

    total: Decimal
    days: Mapping[int, Decimal]  # booked day by day

    @property
    def fall(self) -> Decimal:
        return _fall(self.days)

    def year(self, which: int) -> Decimal:
        return sum((v for d, v in self.days.items() if year(d * DAY_MS) == which), ZERO)


@dataclass(frozen=True)
class Line:
    name: str
    what: str
    found: Decimal | int | None
    against: Decimal | int | None
    met: bool


@dataclass(frozen=True)
class Judged:
    version: str
    lines: tuple[Line, ...]
    score: Decimal | None  # of the daily difference

    @property
    def passed(self) -> bool:
        return all(line.met for line in self.lines)


def without_the_best_month(difference: Sequence[Decimal]) -> tuple[str, Decimal]:
    """The calendar month with the largest gain, and what is left without it."""
    months: dict[str, Decimal] = defaultdict(Decimal)
    for day, value in enumerate(difference, FIRST_DAY):
        months[stamp(day * DAY_MS)[:7]] += value
    best = max(months, key=lambda month: months[month])
    rest = (value for month, value in months.items() if month != best)
    return best, sum(rest, ZERO)


def judge(
    version: str,
    mine: Result,
    base: Result,
    stage: Sequence[str],
    randoms: Sequence[Decimal] = (),
) -> Judged:
    """All on exact values. Equal is not above."""
    pairs = zip(
        series(mine.days, FIRST_DAY, END_DAY),
        series(base.days, FIRST_DAY, END_DAY),
        strict=True,
    )
    difference = [one - other for one, other in pairs]
    of = score(difference)
    ahead = sum(mine.year(y) > base.year(y) for y in YEARS)
    month, rest = without_the_best_month(difference)
    lines = [
        Line(
            "A1",
            "total above unchanged T1's",
            mine.total,
            base.total,
            mine.total > base.total,
        ),
        Line(
            "A2",
            "score of the daily difference at least 1.0",
            of,
            LEAST_SCORE,
            of is not None and of >= LEAST_SCORE,
        ),
        Line(
            "A3",
            "ahead of unchanged T1 in at least 3 of the 4 years 2021 to 2024",
            ahead,
            LEAST_YEARS,
            ahead >= LEAST_YEARS,
        ),
        Line(
            "A4",
            "largest fall not larger than unchanged T1's",
            mine.fall,
            base.fall,
            mine.fall <= base.fall,
        ),
        Line(
            "A5",
            f"ahead without its best month against T1 ({month})",
            rest,
            ZERO,
            rest > 0,
        ),
    ]
    if version == "3a":
        below = sum(one < mine.total for one in randoms)
        whole = len(randoms) == REPLICAS
        lines.append(
            Line(
                "A6",
                "random totals below its total, at least 900 of 1,000",
                below,
                BELOW,
                whole and below >= BELOW,
            )
        )
    return Judged(version, tuple(one for one in lines if one.name in stage), of)


def go_on(judged: Mapping[str, Judged]) -> dict[str, str | None]:
    """Idea -> the one version that goes to stage B. Those that fail a line are out
    first. Of 2a and 2b the higher score of A2 goes on; if they are equal, 2a."""
    found: dict[str, str | None] = {}
    for idea, names in IDEAS.items():
        left = [name for name in names if judged[name].passed]
        found[idea] = (
            max(left, key=lambda name: judged[name].score or ZERO) if left else None
        )
    return found
