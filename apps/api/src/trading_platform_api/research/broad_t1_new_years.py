"""`t1-new-years-v1`: unchanged T1 on 4h on 2025-01-01 to 2026-11-30, read once.

The approved text is issuecomment-8174084196 (issue 3). All 13 coins, in two accounts of
1,000 USDT: the seven design coins and the six check coins. T1, the hand view and the
entry cut-off by time alone are imported as they stand. No changed version came through
the old years, so section 6b of the text is empty here.

- ``files``: are the files whole, and could the read begin and end? Shows no price.
- ``freeze``: the record of everything that is fixed. Opens no candle file.
- ``read``: once. Two marks are kept in the user's own folder. ``opened`` is written
  after the files' hashes were compared and before the first row is worked through, so
  an interrupted start leaves a trace. ``used`` is written before the first list or
  figure is saved or shown; from there on nothing opens a repeat.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_check_coins as first
from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research import broad_new_years_files as files
from trading_platform_api.research import trial_ledger
from trading_platform_api.research.broad_check_coins import _need
from trading_platform_api.research.broad_data import (
    DAY_MS,
    Limits,
    Market,
    Tape,
    coin_data,
)
from trading_platform_api.research.broad_extra import RULES_FILE, read_rules
from trading_platform_api.research.broad_files import (
    CANDLES,
    CHECK_COINS,
    DESIGN_COINS,
    SCREEN_END,
    UNSEEN_END,
    ms,
    stamp,
)
from trading_platform_api.research.broad_files import REPORT as OLD_FILES
from trading_platform_api.research.broad_files import STUDY as BROAD
from trading_platform_api.research.broad_hand import (
    BOOK,
    TOO_LATE,
    Found,
    HandTrade,
    Member,
)
from trading_platform_api.research.broad_library import LONG, SHORT, Enter
from trading_platform_api.research.broad_new_years_files import (
    ACCOUNTS,
    COINS,
    SEVEN,
    SIX,
    STUDY,
    Markets,
)
from trading_platform_api.research.broad_sealed import _bytes, _now, register
from trading_platform_api.research.broad_t1_check import (
    ENDS,
    LONGEST,
    THE_UNIT,
    _part,
    _WholeHold,
    losing_run,
    the_unit,
    too_late,
)
from trading_platform_api.research.broad_table import score, series
from trading_platform_api.research.broad_times import year
from trading_platform_api.research.broad_trades import (
    FEE,
    STRESS,
    Minimums,
    cost_a_side,
    in_owner_hours,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.long_run import low_priority, only_one, write_whole
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)

D = Decimal
KEY = "t1-4h"  # with STUDY, the candidate of the ledger row
MARK = "t1-4h-new-years"  # the name of this read's own mark
REPORT, FREEZE = "t1-new-years-result", "t1-new-years-freeze.json"
TEXT, APPROVAL, BUILD, NOTE, NOTE_APPROVAL = (
    f"issuecomment-{n}"
    for n in (8174084196, 8174259515, 8182423197, 8184240431, 8189438200)
)
TEXTS = {
    "broad-signal-t1-new-years.md": (
        TEXT,
        "9a12b6a13b81306cf19c51a8a1705e564f4dd3fe7e152861d3ea40195e0ba58d",  # pragma: allowlist secret
    ),
    "broad-signal-t1-new-years-approval.md": (
        APPROVAL,
        "b5971cf4be7249a7e630fd8fda8551e6ac9bf680ba8239e5f3563e09c195ed9a",  # pragma: allowlist secret
    ),
    "broad-signal-t1-new-years-build-approval.md": (
        BUILD,
        "65ee106ebc81f1bbce5a802858c7a0eeb09ddefe62e614eedd1aa5afbd180181",  # pragma: allowlist secret
    ),
    "broad-signal-t1-new-years-readings.md": (
        NOTE,
        "aa625a777e37952435e9d7e123707dd2c13df4a472055ae77df8979c95b332bb",  # pragma: allowlist secret
    ),
    "broad-signal-t1-new-years-readings-approval.md": (
        NOTE_APPROVAL,
        "220c19de180dc1a92db778897bdb55904af8525c627c908ca98abe87187dfda5",  # pragma: allowlist secret
    ),
}
# How the owner's yes begins. Whole, as another record begins "...-v1-readings-1".
READ_MARKER = "<!-- owner-answer:t1-new-years-v1-read -->"
LAST_MOMENT = ms("2027-02-28T18:30")  # the end of 2027-02-28 in Colombo

BOTH = "both"
NAMES = {
    BOTH: "Both accounts together",
    SEVEN: "Seven design coins",
    SIX: "Six check coins",
}
PASSED, MIDDLE, NOT_SHOWN = "PASSED", "ABOVE_ZERO_NOT_PROVEN", "NOT_SHOWN"
LEAST_COINS, LEAST_SCORE, BEST, SHOWN_BEST = 7, D("1.0"), 5, 10
MOST_FROM_ONE, STOPPED_AT = D("0.5"), D("0.75")
MUST_HOLD = (1, 2, 3, 7)  # the lines without which there is only NOT_SHOWN
UP, FLAT, DOWN, UNKNOWN = "up", "sideways", "down", "not known"
RELATIVE = ("BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT")
RELATIVE_FROM = ms("2025-05-12")
SUPPORTS, NOT_SUPPORTED = "Supports it", "Does not support it"
WILD, AGAINST = "T1 loses in wild markets", "T1 loses against BTC's direction"
SIDES = {"buys": LONG, "sells": SHORT}
Days = Mapping[int, Decimal]

READINGS = (
    "The rules of the hand view are the 15 answers of issuecomment-8141490245, unchanged."
    " Signals of one moment go by the coins in the order of section 2 of the text.",
    "End: the entry time alone settles whether a signal is too late: the entry plus 240"
    " hours must be before 2026-12-01 00:00 UTC. No later cross, stop or price makes a"
    " late entry count. A later cross still ends an open trade.",
    "Start: rows before 2025 warm the formulas up and give no trade, no result, no hour"
    " of the market comparison and no scored day. The 4h candle that closes at"
    " 2025-01-01 00:00 is the first that counts; that moment is outside his hours.",
    "A fault of the input that can be known beforehand stops the way at the file check:"
    " a file that is not whole, other rows before 2025 than in the two old reads, a"
    " formula or BTC label not known on the first day, no price for the end of the last"
    " possible trade."
    " So do a file that does not match the hash in its own header and over 1% of the"
    " window's candles missing.",
    "Funding: a payment must stand at every regular time of the file's own interval. If a"
    " coin was also paid in between, its file cannot show that every such payment is"
    " there; then the times must be exactly those of the exchange's own archive, or the"
    " way stops before the freeze.",
    "Fewer missing candles than 1% are no fault. Without the candle at the entry there is"
    " no trade, and the signal is listed as such. Without the candle at an exit the exit"
    " is at the open of the next one that is there and inside his hours. A stop cannot be"
    " seen in a missing candle, which can favour T1; if the next one opens beyond the"
    " stop, it is filled at that open. A 4h candle that lacks a 1h candle is left out, so"
    " it gives no signal and the averages go on with the next whole one. A day of BTC that"
    " lacks one is left out of both labels. An open trade is booked at the last known"
    " price.",
    "Judged after 1.5x costs, on exact values. A coin's and an account's result is the"
    " sum of its trades. Zero is not above zero.",
    "Line 4: one score on the 699 daily results of both accounts added, as the hand view"
    " books them: the cost of the entry on its day, then each day's change at the last"
    " price with funding, and the rest on the day of the exit.",
    "Line 6 does not hold when the total is not above zero: then there is no share. This"
    " cannot change the word, as line 1 fails too.",
    "Line 7: an account's value at a day's end is 1,000 plus everything booked up to that"
    " day, so open trades count at their last price. The highest value is that of the"
    " days so far, starting from 1,000, never of a moment inside a day.",
    "Line 8: the market amount of a trade is the hand view's own figure, with each coin's"
    " average hourly move of 2025, and of 2026 up to the window's end. The line compares"
    " it with the result after 1.5x costs.",
    "Shown by year: the result of a year or month is what was booked on its days. In the"
    " tables of buys and sells by year a trade belongs to the year of its entry.",
    "BTC's label of a trade is that of the last complete day before its signal.",
    "The largest fall is shown in USDT and in percent of the highest value before it, for"
    " both accounts together on 2,000. The longest wait for a new high is in days, from"
    " the day before the window. Neither is judged: line 7 is another thing, each account"
    " against 75% of its own highest daily value.",
    "'Stops that lost more than 5 USDT' are counted twice: by the price alone, which"
    " means a fill beyond the stop, and after 1.5x costs, which nearly every stop is.",
    "The close relative's coins and dates: buys of BTC, ETH, BNB, SOL and XRP entered"
    " from 2025-05-12 00:00 UTC to the window's end.",
    "The all-hours view has the old sizing, one seventh a coin, also on six coins, and"
    " the same cut-off by entry time. It is not judged.",
    "Repeat: a start that broke off before the mark `used` has saved and shown nothing."
    " It may be repeated under the same freeze record, with a new yes of the owner to"
    " that start. From the mark on there is none, also after a crash.",
)
KNOWN = (
    "T1 on 4h has never been read on these years, on any coin. The years are not"
    " untouched; section 8 of the text lists every earlier read.",
    "The close relative `ema-trend-atr-stop` v1 (ledger row 1), buys only, spot, five"
    " coins, no 10-day limit, 2025-05-12 to 2026-11-25: 159 trades, -10.8% in total,"
    " while holding lost 44.9%. FAIL.",
    "The two sealed reads (issuecomment-8139854538), 2025-01 to 2026-11, all 13 coins:"
    " both rules lost. Neither was T1.",
    "T1 on the old years: +1,163 on the seven design coins, where it was found by"
    " search, and +494.61 on the six check coins, PASSED (issuecomment-8172553861).",
    "Of four changed versions on the old years none came through"
    " (issuecomment-8182423197), so unchanged T1 is read alone.",
)
MEANING = {
    PASSED: "Both accounts earned money and all eight lines held. It allows nothing by"
    " itself: T1 stays on paper, and any step with real money needs its own text and the"
    " owner's own yes.",
    MIDDLE: "Lines 1, 2, 3 and 7 held and at least one other line did not. T1 earned"
    " money in these years, and that is not shown to be more than luck. T1 stays on"
    " paper.",
    NOT_SHOWN: "Line 1, 2, 3 or 7 failed. T1 is not proposed for any step with real"
    " money. Both accounts may still have earned money. It does not prove that T1 never"
    " works.",
}


# ---- one account ------------------------------------------------------------------------------


class Account(hs.Study):
    """T1 in the hand view on one group of coins. The lists are those of the two old
    reads; the figures are this read's own."""

    def __init__(
        self, key: str, market: Market, minimums: Mapping[str, Minimums]
    ) -> None:
        super().__init__(market, minimums, lambda text: None)
        self.key, self.unit = key, the_unit(market)
        self.view = _WholeHold(self.tools, self.baseline)
        self.found = Found()
        self.hand(THE_UNIT, "judged", hs.AS_IS, [self.unit])
        self.all_hours = self.old(
            THE_UNIT, "judged", hs.AS_IS, [self.unit], self.in_time, keep=True
        ).figures
        del self.all_hours["score_1_5x"]  # it is that of the old years' days

    def _hand_row(self, name: str, kind: str, form: str, found: Found) -> hs.Row:
        self.found = found
        total = sum((t.net() for t in found.trades), D(0))
        return hs.Row(name, kind, form, hs.HAND, total, {}, {})

    def in_time(self, member: Member, now: int, enter: Enter) -> bool:
        return not too_late(member, now, self.tools.end)


@dataclass(frozen=True)
class Line:
    number: int
    what: str
    found: str
    met: bool


@dataclass
class Book:
    """What is judged of one account, on exact values."""

    trades: Sequence[HandTrade]
    days: Days  # what each day adds, after 1.5x costs

    @property
    def total(self) -> Decimal:
        return sum((t.net() for t in self.trades), D(0))


def stopped(days: Days, begin: int, end: int) -> tuple[int, Decimal, Decimal] | None:
    """The first day that ends at or below 75% of the highest value so far, that
    highest value, and the day's."""
    value = peak = BOOK
    for day in range(begin, end):
        value += days.get(day, D(0))
        peak = max(peak, value)
        if value <= STOPPED_AT * peak:
            return day, peak, value
    return None


def together(books: Iterable[Book]) -> dict[int, Decimal]:
    found: dict[int, Decimal] = defaultdict(Decimal)
    for one in books:
        for day, value in one.days.items():
            found[day] += value
    return dict(found)


def word_of(lines: Iterable[Line]) -> str:
    failed = {one.number for one in lines if not one.met}
    if failed & set(MUST_HOLD):
        return NOT_SHOWN
    return MIDDLE if failed else PASSED


def verdict(books: Mapping[str, Book], begin: int, end: int) -> tuple[str, list[Line]]:
    """The word and the eight lines of section 3. Shown values are rounded; none that
    is rounded decides."""
    trades = [t for key in ACCOUNTS for t in books[key].trades]
    nets = sorted((t.net() for t in trades), reverse=True)
    total = sum(nets, D(0))
    coins = dict.fromkeys(COINS, D(0))
    for t in trades:
        coins[t.coin] += t.net()
    good = sum(value > 0 for value in coins.values())
    found_score = score(series(together(books.values()), begin, end))
    rest = sum(nets[BEST:], D(0))
    top = max(COINS, key=lambda coin: coins[coin])
    ended = {key: stopped(books[key].days, begin, end) for key in ACCOUNTS}
    less = sum((t.net() - t.market for t in trades), D(0))
    show = hs._show
    lines = [
        Line(1, "above zero in total, both accounts", f"{show(total, 3)}", total > 0),
        Line(
            2,
            "each account above zero",
            "; ".join(f"{key} {show(books[key].total, 3)}" for key in ACCOUNTS),
            all(books[key].total > 0 for key in ACCOUNTS),
        ),
        Line(
            3,
            f"above zero in at least {LEAST_COINS} of the {len(COINS)} coins",
            str(good),
            good >= LEAST_COINS,
        ),
        Line(
            4,
            f"score of at least {LEAST_SCORE}, both accounts",
            "cannot be calculated"
            if found_score is None
            else f"{show(found_score, 4)}",
            found_score is not None and found_score >= LEAST_SCORE,
        ),
        Line(
            5,
            f"above zero without the {BEST} best trades",
            f"{show(rest, 3)}",
            rest > 0,
        ),
        Line(
            6,
            "no single coin gives more than half of the total",
            f"{top} {show(100 * coins[top] / total, 2)}%" if total > 0 else "no share",
            total > 0 and coins[top] <= MOST_FROM_ONE * total,
        ),
        Line(
            7,
            "no account ends a day at or below 75% of its highest daily value",
            "; ".join(
                f"{key} never"
                if one is None
                else f"{key} on {stamp(one[0] * DAY_MS)[:10]}: {show(one[2], 3)} after"
                f" {show(one[1], 3)}"
                for key, one in ended.items()
            ),
            not any(ended.values()),
        ),
        Line(
            8,
            "above the market comparison, both accounts",
            f"{show(less, 3)}",
            less > 0,
        ),
    ]
    return word_of(lines), lines


# ---- shown beside, deciding nothing --------------------------------------------------------------


@dataclass(frozen=True)
class Labelled:
    trade: HandTrade
    trend: str
    wildness: str


def fall(days: Days, begin: int, end: int, start: Decimal) -> dict[str, Any]:
    value = peak = start
    deepest = share = D(0)
    high, wait = begin - 1, 0
    for day in range(begin, end):
        value += days.get(day, D(0))
        if value > peak:
            peak, high = value, day
        wait = max(wait, day - high)
        deepest = max(deepest, peak - value)
        share = max(share, (peak - value) / peak)
    return {
        "largest_fall_usdt": hs._show(deepest, 3),
        "largest_fall_percent": hs._show(100 * share, 2),
        "longest_wait_for_a_new_high_days": wait,
    }


def money(trades: Sequence[HandTrade]) -> dict[str, Any]:
    """From the price result to the result after 1.5x costs."""

    def total(value: Callable[[HandTrade], Decimal]) -> Decimal:
        return sum(map(value, trades), D(0))

    costs = total(lambda t: t.cost_in + t.cost_out)
    fees = total(lambda t: (t.cost_in + t.cost_out) * FEE / cost_a_side(t.coin))
    return {
        name: hs._show(value, 3)
        for name, value in {
            "before_costs_and_funding": total(lambda t: t.gross),
            "fees_1x": fees,
            "slippage_1x": costs - fees,
            "funding": total(lambda t: t.funding),
            "after_costs_1x": total(lambda t: t.net(D(1))),
            "after_costs_1_5x": total(HandTrade.net),
        }.items()
    }


def stops(trades: Sequence[HandTrade]) -> dict[str, Any]:
    ended = [t for t in trades if t.why == "stop"]
    worst = min(ended, key=HandTrade.net, default=None)
    return {
        "lost_more_than_5_by_the_price_alone": sum(t.gross < -5 for t in ended),
        "lost_more_than_5_after_costs": sum(t.net() < -5 for t in ended),
        "worst": None if worst is None else _one(worst),
        "outside_his_hours": _part([t for t in ended if not in_owner_hours(t.out)]),
    }


def _one(t: HandTrade) -> dict[str, Any]:
    return {
        "coin": t.coin,
        "side": "buy" if t.side == LONG else "sell",
        "entry_time": stamp(t.entry),
        "exit_time": stamp(t.out),
        "ended": ENDS[t.why],
        "usdt": hs._show(t.net(), 3),
    }


def compare(worse: Sequence[HandTrade], better: Sequence[HandTrade]) -> dict[str, Any]:
    """One of the two fixed descriptions: a word only if both sides have a trade."""
    a, b = (sum((t.net() for t in part), D(0)) for part in (worse, better))
    word = None
    if worse and better:
        held = a < 0 and a / len(worse) < b / len(better)
        word = SUPPORTS if held else NOT_SUPPORTED
    return {"word": word, "one_side": _part(worse), "other_side": _part(better)}


def descriptions(held: Sequence[Labelled]) -> dict[str, Any]:
    def chosen(rule: Callable[[Labelled], bool]) -> list[HandTrade]:
        return [one.trade for one in held if rule(one)]

    def with_btc(one: Labelled, sign: int) -> bool:
        return one.trend == (UP if sign * one.trade.side == LONG else DOWN)

    return {
        WILD: compare(
            chosen(lambda one: one.wildness == "wild"),
            chosen(lambda one: one.wildness == "calm"),
        )
        | {"left_out": _part(chosen(lambda one: one.wildness == UNKNOWN))},
        AGAINST: compare(
            chosen(lambda one: with_btc(one, -1)), chosen(lambda one: with_btc(one, 1))
        )
        | {"left_out": _part(chosen(lambda one: one.trend in (FLAT, UNKNOWN)))},
    }


def shown(
    held: Sequence[Labelled],
    days: Days,
    coins: Sequence[str],
    begin: int,
    end: int,
    start: Decimal,
) -> dict[str, Any]:
    """Section 5 for one account or both, all from the same trades and days."""
    trades = [one.trade for one in held]
    # One order for both accounts together: by entry, then by the coins of the text.
    trades.sort(key=lambda t: (t.entry, COINS.index(t.coin)))
    best = sorted(trades, key=HandTrade.net, reverse=True)
    booked: dict[str, Decimal] = {}
    for day in range(begin, end):
        month = stamp(day * DAY_MS)[:7]
        for name in (month[:4], month):
            booked[name] = booked.get(name, D(0)) + days.get(day, D(0))

    def cells(rule: Callable[[Labelled], bool]) -> dict[str, Any]:
        return _part([one.trade for one in held if rule(one)])

    years = [name for name in booked if len(name) == 4]
    less = sum((t.net() - t.market for t in trades), D(0))
    return {
        "all": _part(trades),
        "won_after_1_5x_costs": sum(t.net() > 0 for t in trades),
        "score": hs._show(score(series(days, begin, end)), 4),
        "coins": {coin: _part([t for t in trades if t.coin == coin]) for coin in coins},
        "booked_by_year": {name: hs._show(booked[name], 3) for name in years},
        "booked_by_month": {
            name: hs._show(value, 3) for name, value in booked.items() if len(name) > 4
        },
        "sides": {
            f"{name}, {when}": _part(
                [
                    t
                    for t in trades
                    if t.side == side and when in ("all", str(year(t.entry)))
                ]
            )
            for name, side in SIDES.items()
            for when in ("all", *years)
        },
        "btc_direction": {
            f"{name}, BTC {trend}": cells(
                lambda one, side=side, trend=trend: (  # type: ignore[misc]
                    (one.trade.side, one.trend) == (side, trend)
                )
            )
            for name, side in SIDES.items()
            for trend in (UP, FLAT, DOWN, UNKNOWN)
        },
        "market": {
            kind: cells(lambda one, kind=kind: one.wildness == kind)  # type: ignore[misc]
            for kind in ("wild", "calm", UNKNOWN)
        },
        "how_trades_ended": {
            name: _part([t for t in trades if t.why == why])
            for why, name in ENDS.items()
        },
        "ten_best_trades": [_one(t) for t in best[:SHOWN_BEST]],
        "without_the_five_best": _part(best[BEST:]),
        "without_the_ten_best": _part(best[SHOWN_BEST:]),
        **fall(days, begin, end, start),
        "longest_losing_run": losing_run(trades),
        "stops": stops(trades),
        "money": money(trades),
        "above_the_market_after_1_5x_costs": hs._show(less, 3),
        "close_relative_buys": _part(
            [
                t
                for t in trades
                if t.coin in RELATIVE and t.side == LONG and t.entry >= RELATIVE_FROM
            ]
        ),
    }


# ---- the run ------------------------------------------------------------------------------------


@dataclass
class Study:
    accounts: dict[str, Account]
    word: str
    lines: list[Line]
    beside: dict[str, Any]
    synthetic: bool = False
    tables: dict[str, bytes] = field(default_factory=dict)


def run(markets: Markets, minimums: Mapping[str, Minimums]) -> Study:
    """Everything in memory. Nothing is written or printed, and no message of an error
    tells a figure."""
    if tuple(markets) != tuple(ACCOUNTS):
        raise ReadOnlyError("NOT_THE_READ: both accounts are read, in one run")
    limits = {market.limits.end for market in markets.values()}
    for key, market in markets.items():
        if tuple(market.coins) != ACCOUNTS[key] or market.limits.start != SCREEN_END:
            raise ReadOnlyError("NOT_THE_READ: other coins or another start")
        if not market.synthetic and market.limits.end != UNSEEN_END:
            raise ReadOnlyError("NOT_THE_READ: another end")
        if problems := files.not_ready(market):
            raise ReadOnlyError(f"INPUT_FAULT: {'; '.join(problems)}")
    if len(limits) != 1:
        raise ReadOnlyError("NOT_THE_READ: the accounts end on different days")
    if not set(COINS) <= set(minimums):
        raise ReadOnlyError("WRONG_RULES: a coin is missing")
    begin, end = SCREEN_END // DAY_MS, limits.pop() // DAY_MS
    accounts = {key: Account(key, one, minimums) for key, one in markets.items()}
    books, held = {}, {}
    for key, account in accounts.items():
        found, days = account.found, account.found.days(STRESS)
        book = books[key] = Book(found.trades, days)
        inside = all(begin <= day < end for day in days)
        if not inside or abs(sum(days.values(), D(0)) - book.total) > D("1e-9"):
            raise ReadOnlyError("DAYS_DIFFER: the days are not those of the trades")
        held[key] = [Labelled(t, *account.type_at(t.now)) for t in found.trades]
    word, lines = verdict(books, begin, end)
    everything = [one for key in ACCOUNTS for one in held[key]]
    beside = {
        BOTH: shown(everything, together(books.values()), COINS, begin, end, 2 * BOOK)
    }
    for key, account in accounts.items():
        found = account.found
        beside[key] = shown(
            held[key], books[key].days, ACCOUNTS[key], begin, end, BOOK
        ) | {
            "signals": len(found.outcomes),
            "skipped": dict(sorted(Counter(o.what for o in found.skipped).items())),
            "largest_total_position": hs._show(found.largest_position, 2),
            "largest_risk_on_a_side": hs._show(found.largest_side_risk, 2),
            "all_hours_view": account.all_hours,
        }
    beside["descriptions"] = descriptions(everything)
    study = Study(accounts, word, lines, beside, markets[SEVEN].synthetic)
    study.tables = {
        f"t1-new-years-{key}-{name}.csv.gz": lines_.data()
        for key, account in accounts.items()
        for name, lines_ in (
            ("trades", account.trades),
            ("signals", account.signals),
            ("days", account.days),
        )
    }
    return study


# ---- once, and frozen before ---------------------------------------------------------------------


def mark() -> Path:
    """Beside the marks of the sealed reads, under a name of its own."""
    return register() / f"{MARK}.json"


def _entry() -> dict[str, Any] | None:
    if not mark().exists():
        return None
    try:
        found: dict[str, Any] = json.loads(mark().read_bytes())
        if not found["runs"] or found["state"] not in ("opened", "used", "read"):
            raise ValueError
    except (ValueError, KeyError, TypeError) as exc:
        raise ReadOnlyError("READ_BEFORE: the mark cannot be understood") from exc
    return found


def refuse_a_second(out: Path) -> dict[str, Any] | None:
    """The start that broke off before anything was saved or shown, if there was one."""
    try:
        rows, _ = trial_ledger.load()
    except trial_ledger.LedgerError as exc:
        raise ReadOnlyError(f"LEDGER: {exc}") from exc
    if any(row.study_id == STUDY for row in rows):
        raise ReadOnlyError("READ_BEFORE: this read is in the trial ledger")
    found = _entry()
    if found is not None and found["state"] != "opened":
        raise ReadOnlyError(
            "READ_BEFORE: this read is used up, for good, also if it broke off"
        )
    if any(out.glob("t1-new-years-*.csv.gz")) or any(out.glob(f"{REPORT}.*")):
        raise ReadOnlyError("READ_BEFORE: the output folder has a result of this read")
    return found


def in_time(now: int | None = None) -> None:
    at = int(datetime.now(UTC).timestamp() * 1000) if now is None else now
    if at >= LAST_MOMENT:
        raise ReadOnlyError(
            "TOO_LATE: the text allows the read until 2027-02-28. A later one needs a"
            " new text"
        )


def require_yes(address: str | None, what: str) -> str:
    """An address of a comment that can be a yes to this step. That it is the owner's
    own, and to this command, a person must check."""
    given = library.require_yes(address, what)
    if given.rsplit("#", 1)[1] in (TEXT, APPROVAL, BUILD, NOTE, NOTE_APPROVAL):
        raise ReadOnlyError(
            f"WRONG_APPROVAL: that comment does not cover {what}; it needs its own yes"
        )
    return given


def approval_text(path: Path | None, freeze_sha256: str) -> str:
    """The sha256 of the saved text of the owner's yes, which must name this read and
    its freeze record. So no older yes, and none to another record, can be used."""
    if path is None or not path.is_file():
        raise ReadOnlyError(
            "NEEDS_THE_YES: give --approval-text, a file with the text of that comment"
        )
    raw = path.read_bytes()
    try:  # Windows PowerShell saves what a command prints as UTF-16
        text = raw.decode(
            "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
        )
    except UnicodeDecodeError:
        raise ReadOnlyError("WRONG_APPROVAL: that file is no text") from None
    if not text.removeprefix("\ufeff").startswith(READ_MARKER):
        raise ReadOnlyError("WRONG_APPROVAL: that is not the yes to this read")
    if freeze_sha256 not in text:
        raise ReadOnlyError("WRONG_APPROVAL: that yes does not name this freeze record")
    return hashlib.sha256(raw).hexdigest()


def begin_read(
    before: dict[str, Any] | None, freeze_sha256: str, approval: str, text_sha256: str
) -> dict[str, Any]:
    """The mark ``opened``: before the first row is worked through."""
    runs = before["runs"] if before else []
    if before is not None:
        if before["freeze_sha256"] != freeze_sha256:
            raise ReadOnlyError("OPENED_BEFORE: it began under another freeze record")
        if any(run["approval"] == approval for run in runs):
            raise ReadOnlyError(
                "NEEDS_A_NEW_YES: a start broke off before anything was saved or shown."
                " A repeat needs its own yes"
            )
        if "broke_off" not in runs[-1]:
            runs[-1] |= {"broke_off": "at a time not known", "cause": "stopped"}
    now = {"began": _now(), "approval": approval, "approval_text_sha256": text_sha256}
    entry = {
        "study": STUDY,
        "candidate": KEY,
        "state": "opened",
        "freeze_sha256": freeze_sha256,
        "runs": [*runs, now],
    }
    write_whole(mark(), _bytes(entry))
    return entry


def read_once(
    entry: dict[str, Any],
    work: Callable[[], Study],
    frozen: Mapping[str, Any],
    out: Path,
) -> tuple[str, dict[str, Any]]:
    """The report's sha256, and the report. The mark says ``used`` before the first list
    is saved; what cannot be saved after it is named as missing."""
    try:
        study = work()
        report = report_of(study, frozen, entry)
        to_markdown(report, "")  # a report that cannot be made is no read yet
    except BaseException as exc:
        # Neither a figure nor a path stands in what is kept or shown.
        known = isinstance(exc, ReadOnlyError)
        entry["runs"][-1] |= {"broke_off": _now(), "cause": type(exc).__name__}
        write_whole(mark(), _bytes(entry))
        if known or not isinstance(exc, Exception):
            raise
        raise ReadOnlyError(
            f"BROKE_OFF: {type(exc).__name__}. Nothing was saved or shown"
        ) from None
    entry |= {"state": "used", "used_at": _now()}
    write_whole(mark(), _bytes(entry))
    missing = []
    for name, data in study.tables.items():
        try:
            write_whole(out / name, data)
        except OSError:
            missing.append(name)
    report["missing"] = missing
    entry["missing"] = [*missing, f"{REPORT}.json", f"{REPORT}.md"]
    write_whole(mark(), _bytes(entry))
    digest, _ = write_pair(out, REPORT, report, to_markdown)
    entry |= {
        "state": "read",
        "read_at": _now(),
        "result_sha256": digest,
        "missing": missing,
    }
    write_whole(mark(), _bytes(entry))
    return digest, report


def facts_of(
    commit: str, check: Mapping[str, Any], files_sha256: str, rules_sha256: str
) -> dict[str, Any]:
    rows, ledger_sha256 = trial_ledger.load()
    pinned = library.TEXTS | library.HAND_TEXTS | library.T1_TEXTS | TEXTS
    return {
        "study": STUDY,
        "candidate": KEY,
        "text": TEXT,
        "approval_of_the_text": APPROVAL,
        "approval_of_the_build": BUILD,
        "readings_note": NOTE,
        "approval_of_the_readings_note": NOTE_APPROVAL,
        "unit": THE_UNIT,
        "changed_versions": [],
        "longest_hold_in_hours": LONGEST,
        "view": hs.HAND,
        "accounts": {key: list(coins) for key, coins in ACCOUNTS.items()},
        "window": [stamp(SCREEN_END), stamp(UNSEEN_END)],
        "last_entry": stamp(files.last_due(UNSEEN_END) - LONGEST * HOUR_MS),
        "first_rows": {
            coin: held["files"]["candles_15m"]["first"]
            for coin, held in check["coins"].items()
        },
        "judged_at_costs": "1.5x",
        "lines": {
            "1": "total above zero",
            "2": "each account above zero",
            "3": f"at least {LEAST_COINS} of {len(COINS)} coins above zero",
            "4": f"score at least {LEAST_SCORE}",
            "5": f"above zero without the {BEST} best trades",
            "6": f"no coin above {MOST_FROM_ONE} of the total",
            "7": f"no day at or below {STOPPED_AT} of the highest daily value",
            "8": "above the market comparison",
        },
        "must_hold_for_the_middle_word": list(MUST_HOLD),
        "readings": list(READINGS),
        "known_before": list(KNOWN),
        "code_commit": commit,
        "file_check_sha256": files_sha256,
        "file_check_approval": check["approval"],
        "files_sha256": files.file_hashes(check),
        "funding": check["funding"],
        "funding_archive": check["funding_archive"],
        "counts_in_window": files.counts(check),
        "order_minimums_sha256": rules_sha256,
        "texts_sha256": {f"{n} ({at})": sha for n, (at, sha) in pinned.items()},
        "ledger_sha256": ledger_sha256,
        "ledger_trials_before": trial_ledger.trial_count(rows),
    }


# ---- the report ------------------------------------------------------------------------------------


def report_of(
    study: Study, frozen: Mapping[str, Any], entry: Mapping[str, Any]
) -> dict[str, Any]:
    report = {
        "study": STUDY,
        "candidate": KEY,
        "label": "SYNTHETIC DATA: no result about any market"
        if study.synthetic
        else "One read of new years. No claim of an edge",
        "word": study.word,
        "lines": [
            {"line": o.number, "what": o.what, "found": o.found, "met": o.met}
            for o in study.lines
        ],
        "beside": study.beside,
        "tables": {
            name: hashlib.sha256(data).hexdigest()
            for name, data in study.tables.items()
        },
        "missing": [],
        "frozen": frozen,
        "freeze_sha256": entry["freeze_sha256"],
        "runs": entry["runs"],
    }
    whole: dict[str, Any] = json.loads(json.dumps(report))
    return whole


def _parts(title: str, column: str, parts: Mapping[str, Any]) -> Iterator[str]:
    yield f"**{title}**"
    yield ""
    yield f"| {column} | Trades | USDT | Average trade | Middle trade |"
    yield "|---|---:|---:|---:|---:|"
    for name, one in parts.items():
        cells = (hs._cell(one[k]) for k in ("trades", "usdt", "average", "middle"))
        yield f"| {name} | " + " | ".join(cells) + " |"
    yield ""


def _scope(key: str, one: Mapping[str, Any]) -> Iterator[str]:
    yield f"## {NAMES[key]}"
    yield ""
    m, st = one["money"], one["stops"]
    yield (
        f"{one['all']['trades']} trades, {one['won_after_1_5x_costs']} won,"
        f" {one['all']['usdt']} USDT after 1.5x costs, score {hs._cell(one['score'])}."
        f" By the price alone {m['before_costs_and_funding']}, fees {m['fees_1x']},"
        f" slippage {m['slippage_1x']} (1x), funding {m['funding']}; after 1x costs"
        f" {m['after_costs_1x']}. Above the market comparison, after 1.5x costs:"
        f" {one['above_the_market_after_1_5x_costs']}."
    )
    yield ""
    yield (
        f"Not judged: largest fall {one['largest_fall_usdt']} USDT and"
        f" {one['largest_fall_percent']}% (each the largest by itself), longest wait for"
        f" a new high {one['longest_wait_for_a_new_high_days']} days, longest losing run"
        f" {one['longest_losing_run']} trades. Without the five best trades"
        f" {one['without_the_five_best']['usdt']}, without the ten best"
        f" {one['without_the_ten_best']['usdt']}."
    )
    yield ""
    worst = st["worst"]
    yield (
        "Stops that lost more than 5 USDT:"
        f" {st['lost_more_than_5_by_the_price_alone']} by the price alone,"
        f" {st['lost_more_than_5_after_costs']} after 1.5x costs. The worst:"
        + (
            " none."
            if worst is None
            else f" {worst['coin']} {worst['side']}, {worst['exit_time']}, {worst['usdt']}."
        )
        + f" Outside his hours: {st['outside_his_hours']['trades']},"
        f" {st['outside_his_hours']['usdt']} USDT."
    )
    yield ""
    if "skipped" in one:
        why = "; ".join(f"{name}: {n:,}" for name, n in one["skipped"].items())
        old = one["all_hours_view"]
        yield (
            f"Signals: {one['signals']:,}. Without a trade: {why or 'none'}. Largest"
            f" total position {one['largest_total_position']}, largest risk on a side"
            f" {one['largest_risk_on_a_side']}. All-hours view with the old sizing, not"
            f" judged: {old['trades']} trades, {old['after_costs_1_5x']} USDT, largest"
            f" fall {old['largest_fall_1_5x']}."
        )
        yield ""
    yield from _parts("Coins", "Coin", one["coins"])
    yield "**Booked by year and by month**"
    yield ""
    yield "| Time | USDT |"
    yield "|---|---:|"
    for name, value in (one["booked_by_year"] | one["booked_by_month"]).items():
        yield f"| {name} | {value} |"
    yield ""
    yield from _parts("Buys and sells, by the year of entry", "Part", one["sides"])
    yield from _parts("By BTC's 28-day direction", "Part", one["btc_direction"])
    yield from _parts("Wild and calm markets", "Market", one["market"])
    yield from _parts("How the trades ended", "End", one["how_trades_ended"])
    beside = {"buys, five coins, entered from 2025-05-12": one["close_relative_buys"]}
    yield from _parts("To set beside the close relative", "Part", beside)
    yield "**The ten best trades**"
    yield ""
    yield "| Coin | Side | Entry (UTC) | Exit (UTC) | End | USDT |"
    yield "|---|---|---|---|---|---:|"
    for best in one["ten_best_trades"]:
        yield f"| {' | '.join(best.values())} |"
    yield ""


def _missing(frozen: Mapping[str, Any]) -> list[str]:
    """Said under the word if any candle of the window is missing."""
    found = {frame: 0 for frame in CANDLES}
    for name, one in frozen["counts_in_window"].items():
        for frame in CANDLES:
            if name.endswith(f"_klines_{frame}.csv"):
                found[frame] += one["missing"]
    if not any(found.values()):
        return []
    said = " and ".join(f"{count:,} of {frame}" for frame, count in found.items())
    return [
        f"With {sum(found.values()):,} missing candles ({said}), handled as readings note"
        " 1 says.",
        "",
    ]


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    beside, frozen = report["beside"], report["frozen"]
    failed = [str(one["line"]) for one in report["lines"] if not one["met"]]
    totals = ", ".join(f"{NAMES[k]} {beside[k]['all']['usdt']}" for k in ACCOUNTS)
    lines = [
        f"# `{STUDY}`: unchanged T1 on 4h on 2025-01-01 to 2026-11-30",
        "",
        f"_{report['label']}_",
        "",
        f"**Word: {report['word']}.** Lines that failed: {', '.join(failed) or 'none'}."
        f" USDT after 1.5x costs: {totals}.",
        "",
        *_missing(frozen),
        MEANING[report["word"]]
        + " No word says anything about real fills by hand, about the future, or about"
        " proof.",
        "",
        "| # | Line | Found | |",
        "|---:|---|---|---|",
        *(
            f"| {one['line']} | {one['what']} | {one['found']} |"
            f" {'met' if one['met'] else 'NOT met'} |"
            for one in report["lines"]
        ),
        "",
        "Only these eight lines are judged. The rest is for information.",
        "",
        "## Two fixed descriptions, exploratory: they can produce no pass and no filter",
        "",
        "| Idea | Word | One side: trades, USDT, average | Other side | Left out |",
        "|---|---|---|---|---|",
    ]
    for idea, one in beside["descriptions"].items():
        cells = (
            f"{part['trades']}, {part['usdt']}, {hs._cell(part['average'])}"
            for part in (one["one_side"], one["other_side"], one["left_out"])
        )
        lines.append(f"| {idea} | {one['word'] or 'no word'} | {' | '.join(cells)} |")
    lines += [
        "",
        "One side: wild markets; buys with BTC down and sells with BTC up. Other side:"
        " calm markets; buys with BTC up and sells with BTC down.",
        "",
    ]
    for key in NAMES:
        lines += _scope(key, beside[key])
    lines += ["## The funding", ""]
    said = files.scope(frozen["funding"], frozen["funding_archive"])
    lines += [*(f"- {one}" for one in said), "", "## The read", ""]
    for one in report["runs"]:
        end = "gave this report"
        if "broke_off" in one:
            end = f"broke off {one['broke_off']} ({one['cause']}); nothing was saved"
        lines.append(f"- Began {one['began']} on the yes at {one['approval']}: {end}.")
    lines += [
        f"- Missing outputs: {', '.join(report['missing']) or 'none'}",
        "",
        "**What was known about these years**",
        "",
        *(f"- {one}" for one in frozen["known_before"]),
        "",
        "**How the text was read**",
        "",
        *(f"- {one}" for one in frozen["readings"]),
        "",
        "**Hashes (sha256)**",
        "",
        *(f"- `{name}`: `{sha}`" for name, sha in report["tables"].items()),
        f"- Freeze record: `{report['freeze_sha256']}`",
        f"- File check: `{frozen['file_check_sha256']}`",
        f"- Order minimums, read on {frozen['order_minimums_read_on']}:"
        f" `{frozen['order_minimums_sha256']}`",
        f"- Report json: `{digest}`",
        f"- Code commit: `{frozen['code_commit']}`",
        f"- Counted trials before this read: {frozen['ledger_trials_before']}",
        "",
    ]
    return "\n".join(lines)


# ---- the self-check, on synthetic data ----------------------------------------------------------------


SYNTHETIC_MINIMUMS = {coin: Minimums(D(5), D("0.0001"), D("0.0001")) for coin in COINS}
SYNTHETIC_FACTS = {
    "known_before": (), "readings": (), "file_check_sha256": "",
    "order_minimums_sha256": "", "counts_in_window": {}, "funding": "", "funding_archive": {}, "order_minimums_read_on": "", "code_commit": "", "ledger_trials_before": 0,
}  # fmt: skip


def synthetic_markets(days: int = 580, start: str = "2023-12-01") -> Markets:
    """SYNTHETIC: the made-up prices of the check coins' self-check, once under the names
    of the check coins and once, in the other order, under those of the design coins.
    They end in 2025, and so does this market."""
    rows = first.synthetic_rows(days, start)
    end = ms(start) + days * DAY_MS
    limits = {key: Limits(coins, SCREEN_END, end) for key, coins in ACCOUNTS.items()}
    seven = {
        coin: coin_data(coin, *one, limits=limits[SEVEN])
        for coin, one in zip(DESIGN_COINS, reversed(rows.values()), strict=True)
    }
    six = {
        coin: coin_data(coin, *rows[coin], limits=limits[SIX]) for coin in CHECK_COINS
    }
    return files.markets_of(seven, six, True, limits=limits)


def recount(study: Study) -> dict[str, dict[str, Any]]:
    """Both accounts once more from the written lists and the candles, with the check
    coins' own recount, whose arithmetic is not that of the hand view."""
    found = {}
    for key, account in study.accounts.items():
        made = {
            f"check-coins-{name}.csv.gz": study.tables[
                f"t1-new-years-{key}-{name}.csv.gz"
            ]
            for name in ("trades", "signals", "days")
        }
        lines = first._lines_of(made["check-coins-trades.csv.gz"])
        hand = [one for one in lines if one["view"] == hs.HAND]
        net: dict[str, Decimal] = defaultdict(Decimal)
        nets, less = [], D(0)
        for one in hand:
            tape = account.market.tape(one["coin"], "15m")
            entry = first._at(one["entry_time"])
            paid, got, size = (D(one[k]) for k in ("price_in", "price_out", "quantity"))
            _need(
                paid == D(tape.open[tape.index(entry)]).scaleb(-8), "an entry's price"
            )
            _need(in_owner_hours(entry), "an entry outside his hours")
            _need(entry >= SCREEN_END, "a trade before the window")
            _need(entry + LONGEST * HOUR_MS < account.tools.end, "a late entry")
            rate = D("1.5") * cost_a_side(one["coin"])
            value = int(one["side"]) * size * (got - paid) + D(one["funding"])
            value -= rate * size * (paid + got)
            _need(abs(value - D(one["after_costs_1_5x"])) < D("1e-5"), "a result")
            net[one["coin"]] += value
            nets.append(value)
            less += value - D(one["market_gave"])
        days: dict[int, Decimal] = defaultdict(Decimal)
        for one in first._lines_of(made["check-coins-days.csv.gz"]):
            if one["costs"] == "1.5x":
                days[ms(one["day"]) // DAY_MS] += D(one["usdt"])
        found[key] = {"coins": net, "nets": nets, "less": less, "days": days}
    return found


def _check_the_words() -> None:
    """Which lines decide between the three words, one line failing at a time."""
    for number in range(1, 9):
        lines = [Line(n, "", "", n != number) for n in range(1, 9)]
        wanted = NOT_SHOWN if number in MUST_HOLD else MIDDLE
        _need(word_of(lines) == wanted, f"the word without line {number}")
    _need(word_of([Line(n, "", "", True) for n in range(1, 9)]) == PASSED, "PASSED")


def self_check() -> str:
    """From candles to the report on synthetic data, recounted from its lists, and the
    refusals. Raises if anything is not as it should."""
    markets = synthetic_markets()
    study = run(markets, SYNTHETIC_MINIMUMS)
    again = recount(study)
    nets = sorted((x for one in again.values() for x in one["nets"]), reverse=True)
    coins = {c: v for one in again.values() for c, v in one["coins"].items()}
    total, small = sum(nets, D(0)), D("0.001")
    _need(len(nets) >= 60, "too few trades to check")
    trades = [t for one in study.accounts.values() for t in one.found.trades]
    _need({t.why for t in trades} == set(ENDS), "an end without a trade")
    for key, one in again.items():
        given = D(study.beside[key]["all"]["usdt"])
        _need(abs(sum(one["nets"], D(0)) - given) < small, "an account's total")
        _need(abs(sum(one["days"].values(), D(0)) - given) < small, "an account's days")
    skipped = (o.what for one in study.accounts.values() for o in one.found.skipped)
    _need(TOO_LATE in set(skipped), "no signal too late")
    met = {one.number: one.met for one in study.lines}
    _need(
        {n: met[n] for n in (1, 2, 3, 5, 6, 8)}
        == {
            1: total > 0,
            2: all(sum(one["nets"], D(0)) > 0 for one in again.values()),
            3: sum(value > 0 for value in coins.values()) >= LEAST_COINS,
            5: sum(nets[BEST:], D(0)) > 0,
            6: total > 0 and 2 * max(coins.values()) <= total,
            8: sum((one["less"] for one in again.values()), D(0)) > 0,
        },
        "the lines",
    )
    _check_the_words()
    try:
        Tape("BTCUSDT", "15m", files.limits_of(SEVEN)).add(
            UNSEEN_END, (1, 1, 1, 1, 1, -1)
        )
    except ReadOnlyError:
        pass
    else:
        raise ReadOnlyError("SELF_CHECK_FAILED: a row of December 2026 was taken")
    entry = {"freeze_sha256": "", "runs": [{"began": "-", "approval": "-"}]}
    with tempfile.TemporaryDirectory() as folder:
        report = report_of(study, SYNTHETIC_FACTS, entry)
        _, text = write_pair(Path(folder), REPORT, report, to_markdown)
        _need("SYNTHETIC" in text and study.word in text, "the report")
    return (
        f"self-check on synthetic data passed: {len(nets)} trades recounted in two"
        " accounts, with all three ends"
    )


# ---- the command ------------------------------------------------------------------------------------


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "t1-new-years",
        help=f"{STUDY} (#516): the one read of unchanged T1 on 4h on 2025-01-01 to"
        " 2026-11-30, all 13 coins. Each stage needs the owner's own yes.",
    )
    command.add_argument(
        "--stage", choices=("self-check", "files", "freeze", "read"), required=True
    )
    broad, out = Path(f"research-output/{BROAD}"), Path(f"research-output/{STUDY}")
    command.add_argument("--data", type=Path, default=Path("research-data/futures"))
    command.add_argument(
        "--old-files",
        type=Path,
        default=broad / f"{OLD_FILES}.json",
        help="The file check that the two old reads of T1 used",
    )
    command.add_argument(
        "--funding-archive",
        type=Path,
        help="Only for --stage files, and only if a coin was paid at extra times: a"
        " folder with Binance's month files of it and their checksums",
    )
    command.add_argument("--files", type=Path, default=out / f"{files.REPORT}.json")
    command.add_argument("--files-sha256", help="Of the json of --stage files")
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    command.add_argument("--out", type=Path, default=out)
    command.add_argument("--rules", type=Path, default=broad / RULES_FILE)
    command.add_argument("--rules-sha256", help="Of Binance's order minimums as stored")
    command.add_argument("--freeze-sha256", help="Of the freeze record, as posted")
    command.add_argument(
        "--approval", help="Address of the owner's yes on #516 to this very stage"
    )
    command.add_argument(
        "--approval-text", type=Path, help="A file with the text of the yes to the read"
    )


def _check_files(args: Any, commit: str, approval: str) -> None:
    report = files.check(
        args.data, args.old_files, commit, approval, args.funding_archive
    )
    digest, text = write_pair(args.out, files.REPORT, report, files.to_markdown)
    sys.stdout.write(text.encode("ascii", "replace").decode() + "\n")
    if not report["ready"]:
        raise ReadOnlyError("FILES_NOT_READY: see the list above")
    print(f"wrote {files.REPORT}.json, sha256 {digest}")


def run_command(args: Any) -> int:
    def work(commit: str) -> None:
        library.require(args.texts)
        library.require(args.texts, library.HAND_TEXTS | library.T1_TEXTS | TEXTS)
        text_sha256 = approval = ""
        if args.stage != "self-check":
            in_time()
            approval = require_yes(args.approval, f"--stage {args.stage}")
            before = refuse_a_second(args.out)
            if before is not None and args.stage != "read":
                raise ReadOnlyError(
                    "OPENED_BEFORE: a read began under an earlier freeze record"
                )
        if args.stage in ("freeze", "read"):
            if not args.files_sha256 or not args.rules_sha256:
                raise ReadOnlyError(
                    "NEEDS_HASHES: give --files-sha256 and --rules-sha256"
                )
        if args.stage == "read":
            if not args.freeze_sha256:
                raise ReadOnlyError("NEEDS_THE_FREEZE: give --freeze-sha256")
            text_sha256 = approval_text(args.approval_text, args.freeze_sha256)
        low_priority()
        started = time.monotonic()
        print(self_check(), flush=True)
        if args.stage == "self-check":
            return
        with only_one(register() / f"{MARK}.lock"):
            before = refuse_a_second(args.out)
            if args.stage == "files":
                _check_files(args, commit, approval)
                return
            check = files.read_check(args.files, args.files_sha256)
            minimums, read_on = read_rules(args.rules, args.rules_sha256)
            if not set(COINS) <= set(minimums):
                raise ReadOnlyError("WRONG_RULES: a coin is missing")
            facts = facts_of(commit, check, args.files_sha256, args.rules_sha256)
            facts["order_minimums_read_on"] = read_on
            if args.stage == "freeze":
                stated = f"{_now()}, on the yes at {approval}"
                data = _bytes(facts | {"written_at": stated})
                write_whole(args.out / FREEZE, data)
                print(f"wrote {FREEZE}, sha256 {hashlib.sha256(data).hexdigest()}")
                print("Post this sha256 on #516 before the read. No candle was opened.")
                return
            first.as_frozen(args.out / FREEZE, args.freeze_sha256, facts)
            files.still_whole(args.data, check)
            entry = begin_read(before, args.freeze_sha256, approval, text_sha256)
            digest, report = read_once(
                entry,
                lambda: run(files.load(args.data, check), minimums),
                facts,
                args.out,
            )
        sys.stdout.write(
            f"Word: {report['word']}. Read once, in {time.monotonic() - started:.0f} s."
            f" Wrote {REPORT}.md, {REPORT}.json (sha256 {digest}) and"
            f" {len(report['tables']) - len(report['missing'])} lists in the output"
            " folder.\n"
        )
        if report["missing"]:
            raise ReadOnlyError(f"MISSING_OUTPUT: {', '.join(report['missing'])}")

    folders = (args.data, args.old_files, args.files, args.texts, args.out, args.rules)
    return guarded(
        work, (*folders, args.approval_text, args.funding_archive, register())
    )
