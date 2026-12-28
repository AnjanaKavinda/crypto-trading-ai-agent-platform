"""`confirmation-study-v1`, stages 1 and 2: does a second signal's agreement add anything?

Three entries on 4h (B1, T5, L4), each with company (A), with trend and volume (B) and
with both (AB), on the seven design coins from 2020-07 to 2024-12. The approved text is
issuecomment-8136189251, sections 1 to 3 and 5 to 9 (issuecomment-8136922521).

- **Inside the entry:** the entry runs once without a filter. Every signal is marked
  before any trade is taken, and the entry's trades are divided by that mark.
- **As a book of its own:** the filter comes before the one-trade-per-coin rule.
- **BOOK KA, KB, KAB:** the entries with A, with B and with both; at most two go on.

Trades, holds, costs, the score and the book conditions are those of the broad study.
The sealed read (stage 3) is not here: rows from 2025 on and check coins are refused.
"""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import random
import sys
import time
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from statistics import median
from typing import Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research.broad_books import Book
from trading_platform_api.research.broad_data import (
    DAY_MS,
    SCREEN,
    Candle,
    Market,
    load,
)
from trading_platform_api.research.broad_extra import RULES_FILE, read_rules
from trading_platform_api.research.broad_files import DESIGN_COINS, stamp
from trading_platform_api.research.broad_files import REPORT as FILES_REPORT
from trading_platform_api.research.broad_files import STUDY as BROAD
from trading_platform_api.research.broad_library import LONG, SHORT, Enter, Signal
from trading_platform_api.research.broad_market import Baseline
from trading_platform_api.research.broad_sealed import Company
from trading_platform_api.research.broad_study import COLUMNS, READINGS, SplitTable
from trading_platform_api.research.broad_table import (
    TEST_YEARS,
    WHOLE,
    Bench,
    _groups,
    _show,
    correlation,
    count_signals,
    market_types,
    table_row,
    unit,
)
from trading_platform_api.research.broad_times import year
from trading_platform_api.research.broad_trades import (
    ENTRY_DELAY,
    Column,
    Minimums,
    Said,
    Tools,
    Trade,
    _closes,
    cell,
    counts_from,
    in_owner_hours,
    listen,
)
from trading_platform_api.research.intraday_futures import Ema
from trading_platform_api.research.long_run import low_priority, write_whole
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)

D = Decimal
STUDY, FRAME, REPORT = "confirmation-study-v1", "4h", "confirmation-report"
TEXT = "broad-signal-confirmation-study-v1.md"
ENTRIES = ("B1", "T5", "L4")
CONFIRMATIONS = {"A": "company", "B": "trend and volume", "AB": "both"}
SIDES: dict[str, int | None] = {"both": None, "long": LONG, "short": SHORT}
DRAWS, SEED = 1_000, 20261228
LEAST_TRADES, LEAST_MEMBERS, LEAST_YEARS, MOST_BOOKS = 30, 2, 2, 2
UNIT = 10**15  # results as whole numbers, so that equal ones are equal

NOTES = (
    "A, company: at least 4 of the other 6 coins had a B1 break the same way at the"
    " entry's signal candle or in the five before. The number never falls; a peer whose"
    " history is missing counts as no break, and signals lost that way are counted.",
    "B, trend and volume: the close beyond EMA200 on the trade's side, and volume at"
    " least 1.5x the median of the 48 candles before. A signal before EMA200 has its 200"
    " candles counts as not confirmed, and is counted (answer of 2026-12-28).",
    "'Confirmed' and 'other' trades are those of the one unfiltered run of the entry,"
    " divided by the mark of their signal. 'Own book' is a second run on the confirmed"
    " signals alone.",
    "Result per trade: after 1.5x costs, as a share of the trade. A trade belongs to the"
    " year of its entry.",
    "Winning trades left out: the 'other' trades above zero after 1.5x costs.",
    "Every hold is shown, with the standard stop. The own exit of B1 and T5 is one more"
    " column and one of the choices of the final hold, as its approved rule says.",
    "Random control: a day is the UTC day in which the signal candle closed. For each"
    " year and side a draw takes, without putting back, as many of the entry's days with"
    " a signal as the confirmed trades have, and keeps every trade of the entry on them."
    " A draw without a trade counts as not as good. It is no formal test.",
    "Moving together: the correlation of the daily results at 1.5x costs of two entries'"
    " own books, 2020-07 to 2024-12, days without a trade kept.",
    "Final hold (issuecomment-8120727092): chosen on the member's own book. A member with"
    " under 60 days with a signal in 2022-2024 is a rare unit and takes the default hold.",
    "Member minimum: 30 trades of the member's own book entered in 2022-2024, at its"
    " chosen hold (answer of 2026-12-28).",
    "The confirmation added something: for each year the mean over the members of"
    " 'confirmed' less 'other' per trade, inside the entry, at the member's hold. A year"
    " in which a member lacks one of the two sides is not won (answer of 2026-12-28).",
    "At most two books go on, the highest score first. Nothing replaces a book that does"
    " not qualify.",
)


# ---- the two confirmations -----------------------------------------------------------------


class Beside(Company):
    """M6's own count of company, asked for any signal and not for breaks alone."""

    def with_it(self, coin: str, side: int, now: int) -> tuple[int, int]:
        """How many others broke the same way, and of how many more nobody can say."""
        since = now - 5 * self.step
        others = [one for one in self.coins if one != coin]
        alone = [one for one in others if self.last.get((one, side), -1) < since]
        blind = sum(sum(at >= since for at in self.judged[one]) < 6 for one in alone)
        return len(others) - len(alone), blind


class TrendAndVolume:
    """C1's two conditions, for one coin."""

    def __init__(self) -> None:
        self.slow, self.volumes = Ema(200), deque[Decimal](maxlen=48)

    def candle(self, c: Candle) -> dict[int, bool | None]:
        """By side: met, not met, or None where only missing history stands between."""
        slow = self.slow.update(c.close)
        usual = median(self.volumes) if len(self.volumes) == 48 else None
        self.volumes.append(c.volume)
        if not c.volume or (usual is not None and c.volume < D("1.5") * usual):
            return {LONG: False, SHORT: False}
        if slow is None or usual is None:
            return {LONG: None, SHORT: None}
        return {side: side * (c.close - slow) > 0 for side in (LONG, SHORT)}


@dataclass(frozen=True)
class Mark:
    """What was known of one signal at the close of its own candle."""

    company: int
    a: bool
    b: bool
    a_unknown: bool  # not confirmed, but might be if no peer's history was missing
    b_unknown: bool  # the same for EMA200

    def by(self, confirmation: str) -> bool:
        return {"A": self.a, "B": self.b, "AB": self.a and self.b}[confirmation]

    def lost(self, confirmation: str) -> bool:
        if self.by(confirmation):
            return False
        a, b = self.a or self.a_unknown, self.b or self.b_unknown
        return {"A": a, "B": b, "AB": a and b}[confirmation]


Key = tuple[int, str, int]  # when, coin, side


def marks(market: Market, wanted: Iterable[Key]) -> dict[Key, Mark]:
    asked: dict[int, list[Key]] = defaultdict(list)
    for key in sorted(set(wanted)):
        asked[key[0]].append(key)
    company = Beside(tuple(market.coins), FRAME)
    trend = {coin: TrendAndVolume() for coin in market.coins}
    found = {}
    for now, candles in _closes(market, FRAME):
        company.moment(now, candles)
        judged = {coin: trend[coin].candle(c) for coin, c in candles.items()}
        for key in asked.get(now, ()):
            _, coin, side = key
            others, blind = company.with_it(coin, side, now)
            b = judged[coin][side]
            found[key] = Mark(
                others,
                others >= company.needed,
                b is True,
                others < company.needed <= others + blind,
                b is None,
            )
    return found


# ---- one entry -------------------------------------------------------------------------------


@dataclass
class Entry:
    """One entry's signals with their marks, and its trades under any hold."""

    signal: Signal
    said: Said
    marks: Mapping[Key, Mark]
    tools: Tools
    baseline: Baseline

    def __post_init__(self) -> None:
        self.bench = Bench(self.tools, self.signal, FRAME, self.said, self.baseline)

    def mark(self, now: int, enter: Enter) -> Mark:
        return self.marks[now, enter.coin, enter.side]

    def with_tools(self, tools: Tools) -> Entry:
        return Entry(self.signal, self.said, self.marks, tools, self.baseline)

    def filtered(self, confirmation: str) -> Said:
        kept = [one for one in self.said.enters if self.mark(*one).by(confirmation)]
        return Said(kept, self.said.leaves)

    def run(
        self,
        column: Column,
        confirmation: str | None = None,
        side: int | None = None,
        owner_hours: bool = False,
    ) -> tuple[list[Trade], dict[str, int], list[tuple[int, Enter]]]:
        """``confirmation``: as a book of its own. The trades are the entry's own ones."""
        make, enters = self.bench.maker(column, True), self.said.enters
        chosen = [
            place
            for place, one in enumerate(enters)
            if confirmation is None or self.mark(*one).by(confirmation)
        ]
        said = Said([enters[place] for place in chosen], self.said.leaves)
        return cell(
            said,
            lambda place: make(chosen[place]),
            side=side,
            owner_hours=owner_hours,
        )

    def split(
        self, trades: Iterable[Trade], confirmation: str
    ) -> tuple[list[Trade], list[Trade]]:
        """The confirmed trades of the unfiltered run, and the others."""
        both: tuple[list[Trade], list[Trade]] = ([], [])
        for t in trades:
            confirmed = self.marks[t.now, t.coin, t.side].by(confirmation)
            both[0 if confirmed else 1].append(t)
        return both


def per_trade(trades: Sequence[Trade]) -> Decimal | None:
    return sum((t.net_stress for t in trades), D(0)) / len(trades) if trades else None


def difference(one: Sequence[Trade], two: Sequence[Trade]) -> Decimal | None:
    a, b = per_trade(one), per_trade(two)
    return None if a is None or b is None else a - b


def compared(
    confirmed: Sequence[Trade], other: Sequence[Trade], heard: Sequence[int]
) -> dict[str, Any]:
    """``heard``: when each confirmed signal of this group was."""
    winners = [t for t in other if t.net_stress > 0]
    return {
        "confirmed_signals": len(heard),
        "confirmed_days_with_a_signal": len({now // DAY_MS for now in heard}),
        "confirmed_trades": len(confirmed),
        "confirmed_per_trade": _show(per_trade(confirmed), 9),
        "other_trades": len(other),
        "other_per_trade": _show(per_trade(other), 9),
        "difference": _show(difference(confirmed, other), 9),
        "winners_left_out": len(winners),
        "winners_left_out_sum": _show(sum((t.net_stress for t in winners), D(0)), 9),
    }


# ---- the random control ------------------------------------------------------------------------


def random_control(
    trades: Sequence[Trade],
    signals: Iterable[tuple[int, int]],
    confirmed: Sequence[Trade],
    seed: str,
    draws: int = DRAWS,
) -> dict[str, Any]:
    """``signals``: when and on which side the entry spoke, trades or not."""
    if not confirmed:
        return {"draws": 0}
    days: dict[tuple[int, int], set[int]] = defaultdict(set)
    for now, side in signals:
        days[year(now + ENTRY_DELAY), side].add(now // DAY_MS)
    held: dict[tuple[int, int, int], list[int]] = defaultdict(lambda: [0, 0])
    for t in trades:
        one = held[year(t.entry), t.side, t.now // DAY_MS]
        one[0] += int(t.net_stress * UNIT)
        one[1] += 1
    need: dict[tuple[int, int], set[int]] = defaultdict(set)
    for t in confirmed:
        need[year(t.entry), t.side].add(t.now // DAY_MS)
    # A day without a trade is drawn like any other and brings nothing.
    pools = [
        ([held.get((*group, day), [0, 0]) for day in sorted(days[group])], len(taken))
        for group, taken in sorted(need.items())
    ]
    mine = sum(int(t.net_stress * UNIT) for t in confirmed)
    rng, counts, good = random.Random(seed), [], 0
    for _ in range(draws):
        total = count = 0
        for pool, size in pools:
            for value, number in rng.sample(pool, size):
                total += value
                count += number
        counts.append(count)
        good += count > 0 and total * len(confirmed) >= mine * count
    counts.sort()
    return {
        "draws": draws,
        "draw_days": sum(size for _, size in pools),
        "draw_trades_least": counts[0],
        "draw_trades_median": counts[draws // 2],
        "draw_trades_most": counts[-1],
        "draws_without_a_trade": counts.count(0),
        "share_as_good": _show(D(good) / draws, 3),
    }


# ---- stage 1 -------------------------------------------------------------------------------------


@dataclass
class Found:
    rows: list[dict[str, Any]] = field(default_factory=list)
    comparisons: list[dict[str, Any]] = field(default_factory=list)
    trades: list[dict[str, Any]] = field(default_factory=list)
    signals: list[dict[str, Any]] = field(default_factory=list)
    together: list[dict[str, Any]] = field(default_factory=list)
    books: list[dict[str, Any]] = field(default_factory=list)


def _names(
    signal: str, kind: str, confirmation: str, side: str, hold: str, owner: bool
) -> dict[str, Any]:
    return {
        "kind": kind,
        "confirmation": confirmation,
        "signal": signal,
        "timeframe": FRAME,
        "side": side,
        "hold": hold,
        "stop": "with stop",
        "hours": "owner's hours" if owner else "all",
        "comparison": False,
        "control": False,
        "remark": "",
    }


class Table:
    """Adds rows of the broad study's kind."""

    def __init__(self, market: Market, found: Found) -> None:
        self.types, self.found = market_types(market), found

    def _where(self, coin: str, now: int) -> tuple[str, ...]:
        return _groups(coin, now, self.types)

    def add(
        self,
        names: Mapping[str, Any],
        trades: Sequence[Trade],
        signals: Iterable[tuple[int, Enter]],
        places: int,
        why: Mapping[str, int] | None = None,
    ) -> list[Decimal]:
        heard = count_signals(((now, one.coin) for now, one in signals), self._where)
        if why is None:
            why = {"signals without a trade": heard[WHOLE][0] - len(trades)}
        row, days = table_row(names, trades, heard, why, self._where, places)
        self.found.rows.append(row | {"per_trade_1_5x": _show(per_trade(trades), 9)})
        return days


def _trade_lines(
    names: Mapping[str, Any], trades: Iterable[Trade], entry: Entry
) -> Iterable[dict[str, Any]]:
    for t in trades:
        mark = entry.marks[t.now, t.coin, t.side]
        yield {
            "kind": names["kind"],
            "confirmation": names["confirmation"],
            "signal": entry.signal.code,
            "side_run": names["side"],
            "hold": names["hold"],
            "coin": t.coin,
            "side": t.side,
            "signal_time": stamp(t.now),
            "entry_time": stamp(t.entry),
            "exit_time": stamp(t.out),
            "exit": t.why,
            "A": int(mark.a),
            "B": int(mark.b),
            **{
                name: _show(value, 12)
                for name, value in (
                    ("before_costs", t.gross),
                    ("cost_1x", t.cost_in + t.cost_out),
                    ("funding", t.funding),
                    ("after_costs_1x", t.net_1x),
                    ("after_costs_1_5x", t.net_stress),
                    ("market", t.market),
                    ("risk", t.risk),
                )
            },
        }


def describe(
    entries: Sequence[Entry], table: Table, found: Found, draws: int = DRAWS
) -> None:
    """Stage 1: every entry, confirmation, hold and side."""
    daily_results: dict[tuple[str, str, str], dict[str, list[Decimal]]] = defaultdict(
        dict
    )
    for entry in entries:
        code, places = entry.signal.code, entry.tools.slots
        for column in entry.bench.columns:
            entry.bench.made.clear()
            for side, wanted in SIDES.items():
                for owner in (False, True):
                    trades, why, signals = entry.run(column, None, wanted, owner)
                    names = _names(code, "entry", "", side, column.name, owner)
                    table.add(names, trades, signals, places, why)
                    if not owner:
                        found.trades += _trade_lines(names, trades, entry)
                    for confirmation in CONFIRMATIONS:
                        parts = entry.split(trades, confirmation)
                        yes = [s for s in signals if entry.mark(*s).by(confirmation)]
                        no = [s for s in signals if not entry.mark(*s).by(confirmation)]
                        for kind, part, spoke in (
                            ("confirmed", parts[0], yes),
                            ("other", parts[1], no),
                        ):
                            table.add(
                                names | {"kind": kind, "confirmation": confirmation},
                                part,
                                spoke,
                                places,
                            )
                        _compare(
                            entry, names, confirmation, trades, signals, found, draws
                        )
                        own, left, kept = entry.run(column, confirmation, wanted, owner)
                        names_own = names | {
                            "kind": "own book",
                            "confirmation": confirmation,
                        }
                        days = table.add(names_own, own, kept, places, left)
                        if not owner:
                            found.trades += _trade_lines(names_own, own, entry)
                            key = (confirmation, column.name, side)
                            daily_results[key][code] = days
    for (confirmation, name, side), by_entry in daily_results.items():
        for one, two in combinations(by_entry, 2):
            a, b = by_entry[one], by_entry[two]
            found.together.append(
                {
                    "confirmation": confirmation,
                    "hold": name,
                    "side": side,
                    "one": one,
                    "two": two,
                    "correlation": _show(correlation(a, b), 4)
                    if any(a) and any(b)
                    else None,
                }
            )


def _compare(
    entry: Entry,
    names: Mapping[str, Any],
    confirmation: str,
    trades: Sequence[Trade],
    signals: Sequence[tuple[int, Enter]],
    found: Found,
    draws: int,
) -> None:
    """Confirmed against other trades: whole, by year and by coin."""
    confirmed, other = entry.split(trades, confirmation)
    yes = [one for one in signals if entry.mark(*one).by(confirmation)]
    same = {
        name: names[name] for name in ("signal", "timeframe", "side", "hold", "hours")
    } | {"confirmation": confirmation}
    whole = compared(confirmed, other, [now for now, _ in yes])
    whole["signals"] = len(signals)
    whole["signals_lost_to_missing_history"] = sum(
        entry.mark(*one).lost(confirmation) for one in signals
    )
    if names["hours"] == "all":
        seed = (
            f"{SEED} {names['signal']} {confirmation} {names['hold']} {names['side']}"
        )
        spoke = [(now, enter.side) for now, enter in signals]
        whole |= random_control(trades, spoke, confirmed, seed, draws)
    found.comparisons.append({"by": "whole"} | same | whole)
    groups: list[tuple[str, int | None, str | None]] = [
        *((f"year {y}", y, None) for y in range(2020, 2025)),
        *((f"coin {coin}", None, coin) for coin in entry.tools.market.coins),
    ]
    for by, y, coin in groups:

        def belongs(
            name: str, at: int, y: int | None = y, coin: str | None = coin
        ) -> bool:
            return year(at) == y if coin is None else name == coin

        found.comparisons.append(
            {"by": by}
            | same
            | compared(
                [t for t in confirmed if belongs(t.coin, t.entry)],
                [t for t in other if belongs(t.coin, t.entry)],
                [now for now, e in yes if belongs(e.coin, now + ENTRY_DELAY)],
            )
        )


# ---- stage 2 -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Member:
    entry: Entry
    column: Column | None  # None: no hold keeps to the cost cap
    rare: bool
    information: dict[str, Any]
    trades: int  # of its own book, entered in 2022-2024


def member(entry: Entry, confirmation: str) -> Member:
    """Its hold, chosen once by the approved rule on the confirmed member alone."""
    said = entry.filtered(confirmation)
    bench = Bench(entry.tools, entry.signal, FRAME, said, entry.baseline)
    one = unit(bench)
    assert one.final is not None
    name = one.final.name
    column = next((c for c in bench.columns if c.name == name), None)
    own = entry.run(column, confirmation)[0] if column else []
    return Member(
        entry,
        column,
        one.rare,
        {
            "score_2022_2024": _show(one.final.score, 3),
            "by_year": {str(y): _show(v) for y, v in one.final.by_year.items()},
        },
        sum(year(t.entry) in TEST_YEARS for t in own),
    )


def added(
    members: Sequence[tuple[Entry, Column]], confirmation: str
) -> tuple[dict[str, Any], int]:
    """Confirmed less other per trade, inside the entry: by year, the mean over the
    members with equal weight, and in how many years it is above zero."""
    parts = [
        (e.signal.code, *e.split(e.run(column)[0], confirmation))
        for e, column in members
    ]
    shown, won = {}, 0
    for y in TEST_YEARS:
        each = {
            code: difference(
                [t for t in yes if year(t.entry) == y],
                [t for t in no if year(t.entry) == y],
            )
            for code, yes, no in parts
        }
        known = [value for value in each.values() if value is not None]
        whole = bool(each) and len(known) == len(each)
        mean = sum(known, D(0)) / len(known) if whole else None
        won += mean is not None and mean > 0
        shown[str(y)] = {
            "mean": _show(mean, 9),
            "members": {code: _show(value, 9) for code, value in each.items()},
            "won": mean is not None and mean > 0,
        }
    return shown, won


def book(
    entries: Sequence[Entry], confirmation: str, table: Table, found: Found
) -> dict[str, Any]:
    """One book, its two controls, and every condition it fails."""
    all_members = [member(entry, confirmation) for entry in entries]
    name, why = f"BOOK K{confirmation}", []
    for one in all_members:
        if one.column is None:
            why.append(
                f"{one.entry.signal.code}: no hold keeps to the cost cap: back to the owner"
            )
    kept = [
        (one.entry, one.column)
        for one in all_members
        if one.column is not None and one.trades >= LEAST_TRADES
    ]
    summary: dict[str, Any] = {
        "book": name,
        "confirmation": CONFIRMATIONS[confirmation],
        "members": [entry.signal.code for entry, _ in kept],
        "every_member": {
            one.entry.signal.code: {
                "hold": one.column.name if one.column else None,
                "rare_unit_default_hold": one.rare,
                "trades_2022_2024": one.trades,
                "in_the_book": one.column is not None and one.trades >= LEAST_TRADES,
                "alone_for_information": one.information,
            }
            for one in all_members
        },
        "_score": None,
    }
    if len(kept) < LEAST_MEMBERS:
        why.append(f"{len(kept)} members with {LEAST_TRADES} trades, two needed")
        return summary | {"why_not": why}
    # The size of a trade, for the small-account mark, is that in the book.
    tools = copy.copy(entries[0].tools)
    tools.members = len(kept)
    sized = [(entry.with_tools(tools), column) for entry, column in kept]
    places = tools.slots * tools.members
    holds = ", ".join(f"{e.signal.code} {column.name}" for e, column in sized)
    made: dict[tuple[str, bool], tuple[list[Trade], list[tuple[int, Enter]]]] = {}
    for owner in (False, True):
        for kind in ("book", "control: other trades", "control: unfiltered entries"):
            trades: list[Trade] = []
            signals: list[tuple[int, Enter]] = []
            names = _names(name, kind, confirmation, "both", "chosen holds", owner)
            names["remark"] = holds
            names["control"] = kind != "book"
            for entry, column in sized:
                filtered = confirmation if kind == "book" else None
                own, _, spoke = entry.run(column, filtered, owner_hours=owner)
                if kind == "control: other trades":
                    own = entry.split(own, confirmation)[1]
                    spoke = [s for s in spoke if not entry.mark(*s).by(confirmation)]
                trades += own
                signals += spoke
                if not owner:
                    label = names | {"kind": f"{name}, {kind}", "hold": column.name}
                    found.trades += _trade_lines(label, own, entry)
            table.add(names, trades, signals, places)
            made[kind, owner] = trades, signals
    one_book = Book(
        f"K{confirmation}",
        FRAME,
        tuple(entry.signal.code for entry, _ in sized),
        made["book", False][0],
        places,
    )
    shown, won = added(sized, confirmation)
    why += one_book.not_qualified()
    if won < LEAST_YEARS:
        why.append("the confirmation added something in under two of the three years")
    figures = one_book.summary()
    return (
        summary
        | {key: value for key, value in figures.items() if key != "why_not"}
        | {"added_per_trade": shown, "years_added": won, "why_not": why}
    )


def choose(summaries: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Highest score first, at most two. Nothing replaces a book that fails."""

    def order(one: Mapping[str, Any]) -> tuple[Decimal, str]:
        found = one["_score"]
        return (-(D("-1e9") if found is None else found), one["book"])

    ranking, going = [], 0
    for one in sorted(summaries, key=order):
        why = list(one["why_not"])
        if not why and going == MOST_BOOKS:
            why = ["two books go on already"]
        going += not why
        shown = {key: value for key, value in one.items() if key != "_score"}
        ranking.append(shown | {"why_not": why, "goes_on": not why})
    return ranking


# ---- the run -------------------------------------------------------------------------------------


def run(
    market: Market,
    texts: Path = library.TEXTS_FOLDER,
    say: Callable[[str], None] = lambda text: None,
    *,
    minimums: Mapping[str, Minimums] | None = None,
    draws: int = DRAWS,
) -> tuple[Found, dict[str, Any]]:
    if market.limits != SCREEN or not set(market.coins) <= set(DESIGN_COINS):
        raise ReadOnlyError("NOT_THE_SCREEN: stages 1 and 2 use the design coins alone")
    if not market.synthetic:
        require(texts)
        if tuple(market.coins) != DESIGN_COINS:
            raise ReadOnlyError("NOT_THE_SCREEN: all seven design coins are needed")
    signals = [one for one in library.LIBRARY if one.code in ENTRIES]
    signals.sort(key=lambda one: ENTRIES.index(one.code))
    heard = listen(market, signals, FRAME)
    marked = marks(
        market,
        ((now, e.coin, e.side) for said in heard.values() for now, e in said.enters),
    )
    say("signals heard and marked")
    tools, baseline, found = Tools(market, minimums), Baseline(market), Found()
    entries = [Entry(one, heard[one.code], marked, tools, baseline) for one in signals]
    for entry in entries:
        for now, enter in entry.said.enters:
            mark = entry.mark(now, enter)
            found.signals.append(
                {
                    "signal": entry.signal.code,
                    "coin": enter.coin,
                    "side": enter.side,
                    "signal_time": stamp(now),
                    "owners_hours": int(in_owner_hours(now)),
                    "company": mark.company,
                    "A": int(mark.a),
                    "B": int(mark.b),
                    "AB": int(mark.by("AB")),
                    "A_history_missing": int(mark.a_unknown),
                    "B_history_missing": int(mark.b_unknown),
                }
            )
    table = Table(market, found)
    for entry in entries:
        say(f"{entry.signal.code}: {len(entry.said.enters):,} signals")
    started = time.monotonic()
    describe(entries, table, found, draws)
    say(f"stage 1: {time.monotonic() - started:.0f} s")
    started = time.monotonic()
    for entry in entries:
        entry.bench.made.clear()
    found.books = choose(
        [book(entries, confirmation, table, found) for confirmation in CONFIRMATIONS]
    )
    say(f"stage 2: {time.monotonic() - started:.0f} s")
    return found, {
        "counts_from": {
            one.code: {
                coin: stamp(at) for coin, at in counts_from(market, one, FRAME).items()
            }
            for one in signals
        },
        "draws": draws,
        "seed": SEED,
    }


def require(folder: Path) -> None:
    library.require(folder)
    library.require(folder, library.SEALED_TEXTS)


# ---- the files -----------------------------------------------------------------------------------

ROW_COLUMNS = ("kind", "confirmation", *COLUMNS, "per_trade_1_5x")
SAME = ("kind", "confirmation", *COLUMNS[:9])


def _csv(lines: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> bytes:
    text = io.StringIO(newline="")
    table = csv.DictWriter(text, columns, extrasaction="ignore", lineterminator="\n")
    table.writeheader()
    table.writerows(lines)
    return text.getvalue().encode()


def _columns(lines: Iterable[Mapping[str, Any]]) -> list[str]:
    return list(dict.fromkeys(name for line in lines for name in line))


def tables(found: Found) -> dict[str, bytes]:
    splits = [
        {"by": by} | {name: row[name] for name in SAME} | one
        for row in found.rows
        for by, one in row["by"].items()
    ]
    split_columns = ("by", *SplitTable.FIELDS[1:2], *SAME, *COLUMNS[9:-1])
    return {
        "confirmation-table.csv": _csv(found.rows, ROW_COLUMNS),
        "confirmation-table-by-coin-year-market-session.csv": _csv(
            splits, split_columns
        ),
        "confirmation-comparison.csv": _csv(
            found.comparisons, _columns(found.comparisons)
        ),
        "confirmation-together.csv": _csv(found.together, _columns(found.together)),
        "confirmation-signals.csv": _csv(found.signals, _columns(found.signals)),
        "confirmation-trades.csv": _csv(found.trades, _columns(found.trades)),
    }


def _cell(value: Any) -> str:
    return "-" if value is None else str(value)


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    lines = [
        f"# `{STUDY}`, stages 1 and 2: seven design coins, 2020-07 to 2024-12",
        "",
        f"_{report['label']}_",
        "",
        f"**Every row is in the csv tables:** {report['rows']:,} rows. No counted trial.",
        "",
        "**Stage 2: the three confirmed books, 2022-2024, 1.5x costs**",
        "",
        "| Book | Members | Score | Trades | 2022 | 2023 | 2024 | Coins above zero |"
        " Above the market | Years it added | Goes on | Why not |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for one in report["books"]:
        years = one.get("by_year", {})
        lines.append(
            f"| {one['book']} | {' '.join(one['members']) or '-'} |"
            f" {_cell(one.get('score_2022_2024'))} | {_cell(one.get('trades_2022_2024'))}"
            + "".join(f" | {_cell(years.get(str(y)))}" for y in TEST_YEARS)
            + f" | {_cell(one.get('coins_above_zero'))} |"
            f" {_cell(one.get('above_the_market'))} | {_cell(one.get('years_added'))} |"
            f" {'**yes**' if one['goes_on'] else 'no'} |"
            f" {'; '.join(one['why_not']) or '-'} |"
        )
    going = [one["book"] for one in report["books"] if one["goes_on"]]
    lines += [
        "",
        f"**Going on to a sealed read, each with the owner's own yes:**"
        f" {', '.join(going) or 'none'}. This gate is weak: the ideas came from these"
        " years.",
        "",
        "| Book | Member | Hold | Trades 2022-2024 | In the book |"
        " Added per trade 2022 | 2023 | 2024 |",
        "|---|---|---|---:|---|---:|---:|---:|",
    ]
    for one in report["books"]:
        for code, part in one["every_member"].items():
            hold = part["hold"] or "none"
            if part["rare_unit_default_hold"]:
                hold += " (rare unit: default)"
            gains = one.get("added_per_trade", {})
            lines.append(
                f"| {one['book']} | {code} | {hold} | {part['trades_2022_2024']} |"
                f" {'yes' if part['in_the_book'] else 'no'}"
                + "".join(
                    f" | {_cell(gains.get(str(y), {}).get('members', {}).get(code))}"
                    for y in TEST_YEARS
                )
                + " |"
            )
        if "added_per_trade" in one:
            means = (one["added_per_trade"][str(y)]["mean"] for y in TEST_YEARS)
            lines.append(
                f"| {one['book']} | *mean of the members* | | | | "
                + " | ".join(_cell(mean) for mean in means)
                + " |"
            )
    lines += [
        "",
        "**The books and their controls, 2020-07 to 2024-12.** No control can be promoted.",
        "",
        "| Book | Row | Hours | Trades | Per trade, 1.5x | After costs, 1.5x |"
        " Largest fall, 1.5x | Above the market | Small account |",
        "|---|---|---|---:|---:|---:|---:|---:|---|",
    ]
    lines += [
        f"| {row['signal']} | {row['kind']} | {row['hours']} | {row['trades']:,} |"
        f" {_cell(row['per_trade_1_5x'])} | {_cell(row.get('after_costs_1_5x'))} |"
        f" {_cell(row.get('drawdown_1_5x'))} | {_cell(row.get('above_the_market'))} |"
        f" {_cell(row.get('small_account'))} |"
        for row in report["book_rows"]
    ]
    lines += [
        "",
        "**Stage 1: inside the entry, both sides, all hours.** Results per trade after"
        " 1.5x costs. 'As good' is the share of random draws at least as good; it is a"
        " description, not a test.",
        "",
        "| Entry | With | Hold | Confirmed | Per trade | Other | Per trade | Difference |"
        " As good | Winners left out | Lost to missing history |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    lines += [
        f"| {one['signal']} | {one['confirmation']} | {one['hold']} |"
        f" {one['confirmed_trades']:,} | {_cell(one['confirmed_per_trade'])} |"
        f" {one['other_trades']:,} | {_cell(one['other_per_trade'])} |"
        f" {_cell(one['difference'])} | {_cell(one.get('share_as_good'))} |"
        f" {one['winners_left_out']:,} | {one['signals_lost_to_missing_history']:,} |"
        for one in report["whole_comparisons"]
    ]
    rules = report["minimums_read_on"]
    lines += [
        "",
        "Small account (1,000 USDT): "
        + (f"minimums as read on {rules}." if rules else "not known, no rules given."),
        "",
        "**How the text was read:**",
        "",
        *(f"- {note}" for note in report["notes"]),
        "- Everything else is read as in the broad study; its list is in the json.",
        "",
        "**Hashes (sha256):**",
        "",
        *(f"- `{name}`: `{sha}`" for name, sha in report["tables"].items()),
        f"- Approved text `{TEXT}`: `{report['texts'][TEXT]}`",
        f"- File check: `{report['file_check_sha256']}`",
        f"- Report json: `{digest}`",
        f"- Code commit: `{report['code_commit']}`",
        "",
    ]
    return "\n".join(lines)


def write(
    out: Path,
    market: Market,
    found: Found,
    beside: Mapping[str, Any],
    commit: str,
    *,
    file_check_sha256: str | None = None,
    minimums_sha256: str | None = None,
    minimums_read_on: str | None = None,
) -> str:
    made = tables(found)
    for name, data in made.items():
        write_whole(out / name, data)
    texts = library.TEXTS | library.SEALED_TEXTS
    report = {
        "study": STUDY,
        "stages": [1, 2],
        "label": "SYNTHETIC DATA: no result about any market"
        if market.synthetic
        else "Data already seen. Nothing here is called good: only the unseen read says"
        " anything",
        "rows": len(found.rows),
        "books": found.books,
        "book_rows": [
            {key: value for key, value in row.items() if key != "by"}
            for row in found.rows
            if row["signal"].startswith("BOOK")
        ],
        "whole_comparisons": [
            one
            for one in found.comparisons
            if (one["by"], one["side"], one["hours"]) == ("whole", "both", "all")
        ],
        **beside,
        "notes": NOTES,
        "readings_of_the_broad_study": READINGS,
        "minimums_read_on": minimums_read_on,
        "minimums_sha256": minimums_sha256,
        "file_check_sha256": file_check_sha256,
        "files": dict(market.files),
        "texts": {name: sha for name, (_, sha) in texts.items()},
        "tables": {
            name: hashlib.sha256(data).hexdigest() for name, data in made.items()
        },
        "code_commit": commit,
    }
    return write_pair(out, REPORT, json.loads(json.dumps(report)), to_markdown)[1]


# ---- the command ---------------------------------------------------------------------------------


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "confirmation-study",
        help=f"{STUDY} (#516), stages 1 and 2, on the seven design coins before 2025."
        " Refuses unless the approved texts are the pinned ones.",
    )
    broad = Path(f"research-output/{BROAD}")
    command.add_argument("--data", type=Path, default=Path("research-data/futures"))
    command.add_argument("--files", type=Path, default=broad / f"{FILES_REPORT}.json")
    command.add_argument(
        "--files-sha256", required=True, help="Of the file check's json, as posted"
    )
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    command.add_argument("--out", type=Path, default=Path(f"research-output/{STUDY}"))
    command.add_argument("--rules", type=Path, default=broad / RULES_FILE)
    command.add_argument("--rules-sha256", help="Of Binance's order minimums as stored")


def run_command(args: Any) -> int:
    def work(commit: str) -> None:
        require(args.texts)  # before any data file is touched
        low_priority()
        started = time.monotonic()
        rules, read_on = None, None
        if args.rules_sha256:
            rules, read_on = read_rules(args.rules, args.rules_sha256)
        market = load(args.data, args.files, args.files_sha256)
        print(f"files read: {time.monotonic() - started:.0f} s", flush=True)
        found, beside = run(
            market, args.texts, lambda text: print(text, flush=True), minimums=rules
        )
        write(
            args.out,
            market,
            found,
            beside,
            commit,
            file_check_sha256=args.files_sha256,
            minimums_sha256=args.rules_sha256,
            minimums_read_on=read_on,
        )
        sys.stdout.write(
            f"{len(found.rows):,} rows in {time.monotonic() - started:.0f} s. Wrote"
            f" {REPORT}.md, {REPORT}.json and six tables in the output folder.\n"
        )

    return guarded(work, (args.data, args.files, args.texts, args.out, args.rules))
