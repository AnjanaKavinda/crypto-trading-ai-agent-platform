"""`broad-signal-study-v1`, addendum 3: family books and their ranking.

A book is one family (the letter of the code) on one timeframe: all its units that can
be picked, except one bound to a single coin, and at least two of them. Nothing is
fitted: every member trades at its default hold with the standard stop, both sides, all
hours, and has an equal share of the book. The library gives 31 books.

Every book has a row in the table, good or bad. Which books go to the unseen test is
said only with the owner's yes to the pick and the choice of books.
"""

from __future__ import annotations

import copy
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from typing import Any

from trading_platform_api.research.broad_library import Signal
from trading_platform_api.research.broad_table import (
    COST_CAP,
    END_DAY,
    MIN_COINS,
    TEST_YEARS,
    WHOLE,
    Bench,
    Heard,
    _groups,
    _show,
    count_signals,
    daily,
    day_of,
    score,
    series,
    table_row,
)
from trading_platform_api.research.broad_times import year
from trading_platform_api.research.broad_trades import Trade, cell

D = Decimal
MIN_BOOK_SCORE, MIN_BOOK_YEARS, MOST_BOOKS = D("1.0"), 2, 3
Key = tuple[str, str]  # family, timeframe


def books_of(library: Iterable[Signal]) -> dict[Key, tuple[str, ...]]:
    """Family and timeframe -> its members' codes, in the order of the library."""
    found: dict[Key, list[str]] = defaultdict(list)
    for signal in library:
        for timeframe in signal.timeframes:
            barred = signal.control or timeframe in signal.comparison
            if not barred and signal.coin is None:
                found[signal.code[0], timeframe].append(signal.code)
    return {key: tuple(codes) for key, codes in found.items() if len(codes) > 1}


@dataclass
class Book:
    family: str
    timeframe: str
    members: tuple[str, ...]
    trades: list[Trade]
    places: int  # each trade is this part of the book: 1/7 of a member's share

    @property
    def name(self) -> str:
        return f"BOOK {self.family}"

    @cached_property
    def tested(self) -> list[Trade]:
        return [t for t in self.trades if year(t.entry) in TEST_YEARS]

    @cached_property
    def score(self) -> Decimal | None:
        """On 2022-2024, at 1.5x costs."""
        days = daily(self.tested, self.places)
        return score(series(days, day_of("2022-01-01"), END_DAY))

    def _by(self, key: str) -> dict[Any, Decimal]:
        found: dict[Any, Decimal] = defaultdict(Decimal)
        for t in self.tested:
            place = year(t.entry) if key == "year" else t.coin
            found[place] += t.net_stress / self.places
        return dict(found)

    def above_the_market(self) -> Decimal:
        return sum((t.gross - t.market for t in self.tested), D(0)) / self.places

    def not_qualified(self) -> list[str]:
        years, coins = self._by("year"), self._by("coin")
        within = sum(t.cost_share <= COST_CAP for t in self.tested)
        checks = {
            "score below 1.0": self.score is None or self.score < MIN_BOOK_SCORE,
            "not above zero in two of the three years": sum(
                value > 0 for value in years.values()
            )
            < MIN_BOOK_YEARS,
            "not above zero in 4 coins": sum(value > 0 for value in coins.values())
            < MIN_COINS,
            "not above the market": self.above_the_market() <= 0,
            "cost over 10% of the risk in more than half its trades": not self.tested
            or 2 * within < len(self.tested),
        }
        return [name for name, failed in checks.items() if failed]

    def summary(self) -> dict[str, Any]:
        """What the ranking needs, without the trades."""
        years, coins = self._by("year"), self._by("coin")
        return {
            "book": self.name,
            "family": self.family,
            "timeframe": self.timeframe,
            "members": list(self.members),
            "score_2022_2024": _show(self.score, 3),
            "trades_2022_2024": len(self.tested),
            "by_year": {str(y): _show(years.get(y, D(0))) for y in TEST_YEARS},
            "coins_above_zero": sum(value > 0 for value in coins.values()),
            "above_the_market": _show(self.above_the_market()),
            "why_not": self.not_qualified(),
            "_score": self.score,
        }


class Builder:
    """Collects the members of one timeframe, family after family, and gives each book
    when its last member is there."""

    def __init__(self, wanted: Mapping[Key, Sequence[str]], places: int) -> None:
        self.wanted, self.places = wanted, places
        self.trades: dict[Key, list[Trade]] = defaultdict(list)
        self.signals: dict[Key, list[tuple[int, str]]] = defaultdict(list)
        self.come: dict[Key, list[str]] = defaultdict(list)

    def wants(self, signal: Signal, timeframe: str) -> bool:
        return signal.code in self.wanted.get((signal.code[0], timeframe), ())

    def add(self, bench: Bench) -> Book | None:
        key = (bench.signal.code[0], bench.timeframe)
        members = self.wanted.get(key, ())
        if bench.signal.code not in members:
            return None
        # The size of a trade, for the small-account mark, is that in the book.
        tools = copy.copy(bench.tools)
        tools.members = len(members)
        own = Bench(tools, bench.signal, bench.timeframe, bench.said, bench.baseline)
        trades, _, signals = cell(own.said, own.maker(own.default, True))
        self.trades[key] += trades
        self.signals[key] += [(now, enter.coin) for now, enter in signals]
        self.come[key].append(bench.signal.code)
        if len(self.come[key]) < len(members):
            return None
        return Book(
            *key, tuple(members), self.trades.pop(key), self.places * len(members)
        )

    def row(
        self, book: Book, types: Mapping[int, tuple[str, str]]
    ) -> tuple[dict[str, Any], list[Decimal]]:
        def where(coin: str, now: int) -> tuple[str, ...]:
            return _groups(coin, now, types)

        signals = self.signals.pop((book.family, book.timeframe))
        heard: Heard = count_signals(signals, where)
        names = {
            "signal": book.name,
            "timeframe": book.timeframe,
            "side": "both",
            "hold": "default holds",
            "stop": "with stop",
            "hours": "all",
            "comparison": False,
            "control": False,
            "remark": "members: " + " ".join(book.members),
        }
        why = {"signals without a trade": heard[WHOLE][0] - len(book.trades)}
        return table_row(names, book.trades, heard, why, where, book.places)


def choose(summaries: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The ranking: highest score first, at most one book a family, at most three."""

    def order(one: Mapping[str, Any]) -> tuple[Decimal, str, str]:
        found = one["_score"]
        return (-(D("-1e9") if found is None else found), one["book"], one["timeframe"])

    chosen: list[str] = []
    ranking = []
    for one in sorted(summaries, key=order):
        why = list(one["why_not"])
        if not why and one["family"] in chosen:
            why = ["a book of this family is chosen"]
        elif not why and len(chosen) == MOST_BOOKS:
            why = ["three are chosen already"]
        if not why:
            chosen.append(one["family"])
        shown = {name: value for name, value in one.items() if name != "_score"}
        ranking.append(shown | {"why_not": why, "chosen": not why})
    return ranking
