"""`t1-10-against-30-paper-v1`: T1 with a 10-day against a 30-day limit, on new days.

The approved text is issuecomment-8182842079 (third issue). Two paper accounts of 1,000
USDT, seven design coins each, that differ in the time limit alone. T1, the hand view,
costs, limits and the market comparison are imported as they stand. New here: the end E
that is fixed beforehand, a coin taken off the exchange, the two safety stops looked at
on the same day, the seven lines and the four words.

Every calculation is a replay from the start S out of the stored rows. Nothing is kept
between two days, so a late or interrupted day gives what an unbroken run gives.
``broad_t1_paper_data`` holds the rows, ``broad_t1_paper_record`` the commands. SIMULATED:
no order path, no exchange key.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research.broad_data import (
    DAY_MS,
    QUARTER,
    Limits,
    Market,
    coin_data,
)
from trading_platform_api.research.broad_files import DESIGN_COINS, ms, stamp
from trading_platform_api.research.broad_hand import (
    TOO_LATE,
    Found,
    HandTrade,
    HandView,
    Member,
    entry_time,
)
from trading_platform_api.research.broad_library import LONG, Enter
from trading_platform_api.research.broad_t1_check import LONGEST, the_unit
from trading_platform_api.research.broad_t1_ideas import LONG_LIMIT, his_hours
from trading_platform_api.research.broad_t1_ideas_study import (
    Key,
    Replay,
    key_of,
    position_hours,
    split,
)
from trading_platform_api.research.broad_t1_new_years import Line, stopped
from trading_platform_api.research.broad_table import bootstrap_error, score, series
from trading_platform_api.research.broad_times import year
from trading_platform_api.research.broad_trades import (
    ATR_PERIOD,
    STRESS,
    Minimums,
    _distance,
    _Leg,
    last_close,
)
from trading_platform_api.research.forward import add_months
from trading_platform_api.research.futures_data import HOUR_MS

D = Decimal
ZERO = D(0)
STUDY = "t1-10-against-30-paper-v1"
COINS = DESIGN_COINS
TEN, THIRTY = "10 days", "30 days"
HOURS = {TEN: LONGEST, THIRTY: LONG_LIMIT}
WARM_UP = 150 * DAY_MS
MONTHS, FIRST_REPORT = 24, 12
NOT_BEFORE = ms("2027-01-01")

JUDGED_NOT, SHOWN_NOT = "NOT_JUDGED", "NOT_SHOWN"
BETTER, AHEAD = "LONGER_BETTER", "AHEAD_NOT_PROVEN"
LEAST_SCORE, BEST, TIMES_THE_FALL = D("1.5"), 5, 2

GONE = "the coin was taken off the exchange"
SAFETY = "safety stop"

# What the text leaves open. Part A and points 1 to 10 are readings note 1, third issue
# (issuecomment-8194856068), approved in issuecomment-8196536046. Points 11 to 19 are the
# builder's; the owner sees them before any freeze. All stand here.
READINGS = (
    "A. For each date T, in order and once, after T has ended: with the rows received"
    " by the end of T, on which day is the first safety stop up to T minus 30? None:"
    " nothing is due on T. Exactly T minus 30: that is the deciding day for good."
    " Earlier: NOT_JUDGED for good. For T = the last day before E plus 30 the last day"
    " before E is the deciding day. On a checking day every row still missing up to"
    " the deciding day, warm-up included, needs a successful answer of the date T"
    " itself that it is not there. Without it: NOT_JUDGED for good. An answer of any"
    " other date says nothing.",
    "1. A row is provisional after two successful answers 'not there' at least 24"
    " hours apart. The record goes on and lists it. Every daily step asks for it again"
    " until the record is decided. The two answers never stand in for that of the"
    " checking day.",
    "2. The first valid row received stands. If one request to the exchange for a coin"
    " fails, nothing of that coin counts from that round of questions (part A1); each"
    " file of the archive counts for itself. Rows that are held are not fetched again"
    " one by one; a held row can come back beside a missing one that is asked for, and"
    " a held payment with the lists of reading 18; a different value is listed, never"
    " used.",
    "3. The check is on the UTC date of the day plus 30 days. A late run asks the"
    " question of that date with the rows received by the end of that date and with"
    " that date's own answers.",
    "4. A safety stop closes at the first published 15m open after the stop day that"
    " was received by the end of the checking day, at any hour, only before E, booked"
    " apart from the day-end values. An open trade without such a price: NOT_JUDGED."
    " Only an account that hit the stop is closed.",
    "5. After a stop neither account is followed on in the reports. One that did not"
    " hit it is valued at the end of the stop day, its open trades at their last"
    " price. No later price of it is needed. The fetch goes on until a check has"
    " decided the record.",
    "6. The program never decides that a coin is gone for good. A command enters it"
    " with the #516 comment that records it. It refuses if a later candle exists, or"
    " while a gap up to the end time of the notice is open. If the exchange refuses"
    " the question for that coin, the end can be entered only if no gap up to it is"
    " open.",
    "7. No start record is made if EMA20, EMA50 or an ATR has no value for a coin."
    " From S on, S and the trial stay; if they are still missing under the rows of the"
    " check: NOT_JUDGED.",
    "8. Both accounts are looked at on the same day end. The order of two stops can"
    " be told with the data of the check; the case that cannot be told is that of part"
    " A.",
    "9. Each 15m step counts once towards the 24 if either account holds a trade in a"
    " coin whose candle is missing: from the entry up to, not including, the exit, and"
    " not after the deciding day.",
    "10. Years and months as booked day by day; sides and coins as sums of trades."
    " 'Reached day 10': ended at the limit in the 10-day account, or still open 240"
    " hours after its entry in the 30-day account.",
    "11. S is the first 00:00 UTC after the time of the #516 comment with the yes to"
    " the start, and not before 2027-01-01.",
    "12. The record runs from a checkout of its own at the frozen commit and refuses"
    " any other.",
    "13. The daily line shows a money figure only if the owner chose so before the"
    " freeze; the freeze record says which.",
    "14. The warm-up rows are copied once from the running paper record's folder. All"
    " later rows, and those that the copy lacks, are fetched by this record itself.",
    "15. No account is kept between two days: every calculation is a replay from S.",
    "16. A coin's end that is entered after the date of a check does not count for"
    " that check: its missing candles are a gap there.",
    "17. A missing payment is checked with the archive's file of its month (and of"
    " the month before, for 00:00 on the first); payments between the regular times"
    " with the files of all months. The daily step asks for them itself, on the"
    " checking day once more, and only those answers count. A month that is not"
    " published by then: NOT_JUDGED. Until then the replay goes on with the payments"
    " that are stored and says that a stop is not excluded.",
    "18. A payment between the regular times that the exchange publishes late leaves"
    " no hole that can be seen. So the daily step asks for the exchange's whole list"
    " of payments again for every coin: every four weeks, on every day it runs while a"
    " stop waits for its check, and on the checking day. A payment found so is a late"
    " row under part A. A list that could not be asked on the checking day changes no"
    " word by itself (part A4), but a payment that was published late can then be"
    " missing. The report names the coin and its last complete list, if one can be"
    " shown.",
    "19. Part A3's 'from S to T minus 30' includes the warm-up rows that the replay"
    " needs: a missing one needs its answer of the checking day like any other gap. So"
    " a second sentence follows the approved notice of part A4: 'The same holds for a"
    " gap in the warm-up or a payment between the regular times.' The last date"
    " has a notice of its own, unless the stop that is shown is on the last day before"
    " E: 'On this UTC date the computer must run, if any exchange gap lies between S"
    " and the last day before E.', with the same second sentence.",
)


def end_of(start: int) -> int:
    """S plus 24 calendar months; the last day of the month if it has no such day."""
    return after_months(start, MONTHS)


def after_months(start: int, months: int) -> int:
    moment = datetime.fromtimestamp(start / 1000, UTC)
    return int(add_months(moment, months).timestamp() * 1000)


# ---- the accounts ----------------------------------------------------------------------------


class PaperView(HandView):
    """The hand view for a record that runs: an open trade is kept, no entry whose 30
    days do not end before E, and a coin can end for good. The end E and the end of a
    coin are given; neither is read from the prices."""

    def __init__(self, study: hs.Study, last: int, gone: Mapping[str, int]) -> None:
        super().__init__(study.tools, study.baseline, open_at_end=True)
        self.last, self.gone = last, gone

    def trade(self, member: Member, now: int, enter: Enter) -> HandTrade | str:
        entry = entry_time(now, member.timeframe)
        if his_hours(member, now):
            if entry + LONG_LIMIT * HOUR_MS >= self.last:
                return TOO_LATE
            if entry >= self.gone.get(enter.coin, self.last):
                return GONE
        return super().trade(member, now, enter)

    def _make(self, member: Member, now: int, enter: Enter) -> HandTrade | str:
        made = super()._make(member, now, enter)
        at = self.gone.get(enter.coin)
        if isinstance(made, str) or not made.is_open or at is None:
            return made
        price = D(last_close(self.tools.market.tape(enter.coin, "15m"), at))
        return self.end_at(member, made, enter, at, at, price, GONE)

    def end_at(
        self,
        member: Member,
        trade: HandTrade,
        enter: Enter,
        at: int,
        free: int,
        price: Decimal,
        why: str,
    ) -> HandTrade:
        """The same trade, closed at ``at``, booked as the hand view books any end."""
        leg = _Leg(self.tools, trade.coin, trade.side, trade.entry)
        atr = self.tools.hourly_atr(trade.coin, trade.now) or ZERO
        away = _distance(enter, member.column, leg, atr) / leg.price
        made = self._sized(
            member.name, enter, trade.now, trade.entry, at, at, free, why, False,
            [leg], [price], away,
        )  # fmt: skip
        assert isinstance(made, HandTrade)  # it had this very size when it was taken
        return made


class Accounts(hs.Study):
    """Both accounts on one market, valued to its end. The lists are those of the
    old-years study, line by line."""

    def __init__(
        self,
        market: Market,
        minimums: Mapping[str, Minimums],
        last: int,
        gone: Mapping[str, int] | None = None,
        names: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(market, minimums, lambda text: None)
        # An outage of all coins at the end of the data moves no day end.
        self.tools.end = market.limits.end
        self.view: PaperView = PaperView(self, last, gone or {})
        unit = the_unit(market)
        self.members = {
            key: unit
            if key == TEN
            else replace(
                unit,
                name="T1 4h, 30 days",
                column=replace(unit.column, hours=HOURS[key]),
            )
            for key in HOURS
        }
        self.found: dict[str, Found] = {}
        for key, member in self.members.items():
            self._key = key
            self.hand((names or {}).get(key, key), "judged", hs.AS_IS, [member])

    def _hand_row(self, name: str, kind: str, form: str, found: Found) -> hs.Row:
        self.found[self._key] = found
        total = sum((t.net() for t in found.trades), ZERO)
        return hs.Row(name, kind, form, hs.HAND, total, {}, {})


@dataclass(frozen=True)
class Rows:
    """One coin's stored rows, in order of time."""

    quarters: Sequence[Sequence[str]]
    hours: Sequence[Sequence[str]]
    funding: Sequence[tuple[int, Decimal]]


def market_of(
    rows: Mapping[str, Rows], start: int, end: int, synthetic: bool = False
) -> Market:
    """The rows before ``end``. No trade can begin before ``start``."""
    limits = Limits(COINS, start, end)
    coins = {
        coin: coin_data(
            coin,
            (list(r) for r in rows[coin].quarters if int(r[0]) < end),
            (list(r) for r in rows[coin].hours if int(r[0]) < end),
            ((at, rate) for at, rate in rows[coin].funding if at < end),
            limits=limits,
        )
        for coin in COINS
    }
    return Market(coins, synthetic, {}, limits=limits)


def not_set_up(market: Market, at: int) -> list[str]:
    """Coins without EMA20, EMA50 or an ATR at ``at``, counted as the engine counts."""
    need = max(the_unit(market).signal.warm_up.values())
    found = []
    for coin in COINS:
        tapes = market.coins[coin].tapes
        held = {
            frame: sum(
                tapes[frame].held(k)
                for k in range(len(tapes[frame]))
                if tapes[frame].time(k) + tapes[frame].step <= at
            )
            for frame in ("4h", "1h")
        }
        if held["4h"] < need or held["1h"] < ATR_PERIOD + 1:
            found.append(coin)
    return found


# ---- the state at one moment -----------------------------------------------------------------


@dataclass
class Book:
    """One account after 1.5x costs."""

    trades: list[HandTrade]
    days: dict[int, Decimal] = field(init=False)

    def __post_init__(self) -> None:
        days: dict[int, Decimal] = defaultdict(Decimal)
        for trade in self.trades:
            for day, value in trade.booked(STRESS):
                days[day] += value
        self.days = dict(days)

    @property
    def total(self) -> Decimal:
        return sum((t.net() for t in self.trades), ZERO)

    @property
    def fall(self) -> Decimal:
        return hs._fall(self.days)

    @property
    def replay(self) -> Replay:
        return Replay("", self.trades, self.days)


@dataclass
class State:
    """The record valued to the day end ``end``. After a first safety stop ``end`` is
    that day's end, and every trade of an account that hit it is closed after it."""

    start: int
    end: int
    accounts: Accounts
    books: dict[str, Book]  # with the closings of a safety stop
    as_held: dict[str, Book]  # before them: what the day ends were worth
    stops: dict[str, int]  # account -> its stop day's end; only those of the first day
    waiting: bool = False  # a closing has no candle yet

    @property
    def open_trades(self) -> dict[str, int]:
        return {k: sum(t.is_open for t in b.trades) for k, b in self.books.items()}


def _held(accounts: Accounts) -> dict[str, Book]:
    return {key: Book(list(accounts.found[key].trades)) for key in HOURS}


def state_of(
    rows: Mapping[str, Rows],
    minimums: Mapping[str, Minimums],
    start: int,
    last: int,
    end: int,
    gone: Mapping[str, int] | None = None,
    synthetic: bool = False,
) -> State:
    """Both accounts from S to the day end ``end``. ``last`` is E."""
    gone = {c: at for c, at in (gone or {}).items() if at <= end}
    accounts = Accounts(market_of(rows, start, end, synthetic), minimums, last, gone)
    books = _held(accounts)
    fell = {
        key: (one[0] + 1) * DAY_MS
        for key, book in books.items()
        if (one := stopped(book.days, start // DAY_MS, end // DAY_MS)) is not None
    }
    if not fell:
        return State(start, end, accounts, books, books, {})
    first = min(fell.values())
    stops = {key: at for key, at in fell.items() if at == first}
    if first < end:
        # From the days up to the stop alone, so that nothing after it moves a figure.
        accounts = Accounts(
            market_of(rows, start, first, synthetic),
            minimums,
            last,
            {c: at for c, at in gone.items() if at <= first},
        )
        books = _held(accounts)
    closed, waiting = _closed(
        rows, minimums, accounts, stops, start, last, first, synthetic
    )
    return State(start, first, accounts, books | closed, books, stops, waiting)


def _closed(
    rows: Mapping[str, Rows],
    minimums: Mapping[str, Minimums],
    accounts: Accounts,
    stopped: Iterable[str],
    start: int,
    last: int,
    at: int,
    synthetic: bool,
) -> tuple[dict[str, Book], bool]:
    """Section 5: every trade that an account which hit the stop has open at the stop
    day's end ends at the next 15m open."""
    waiting, books = False, {}
    views: dict[int, Accounts] = {}
    for key in stopped:
        member = accounts.members[key]
        enters = {(e.coin, e.side, now): e for now, e in member.said.enters}
        made = []
        for trade in accounts.found[key].trades:
            if trade.is_open:
                row = next(
                    (r for r in rows[trade.coin].quarters if at <= int(r[0]) < last),
                    None,
                )
                if row is None:
                    waiting = True
                    made.append(trade)
                    continue
                out = int(row[0])
                if out not in views:
                    views[out] = Accounts(
                        market_of(rows, start, out + QUARTER, synthetic), minimums, last
                    )
                view = views[out].view
                tape = view.tools.market.tape(trade.coin, "15m")
                price = D(tape.open[tape.index(out)])
                trade = view.end_at(
                    member, trade, enters[key_of(trade)], out, out + QUARTER, price,
                    SAFETY,
                )  # fmt: skip
            made.append(trade)
        books[key] = Book(made)
    return books, waiting


# ---- the seven lines and the word ---------------------------------------------------------------


def difference(state: State) -> list[Decimal]:
    """Of every day from S to before E: 30 days less 10 days."""
    span = (state.start // DAY_MS, state.end // DAY_MS)
    more, less = (series(state.books[key].days, *span) for key in (THIRTY, TEN))
    return [a - b for a, b in zip(more, less, strict=True)]


def without_the_best_month(
    values: Sequence[Decimal], first: int
) -> tuple[str, Decimal]:
    months: dict[str, Decimal] = defaultdict(Decimal)
    for day, value in enumerate(values, first):
        months[stamp(day * DAY_MS)[:7]] += value
    best = max(months, key=lambda month: months[month])
    return best, sum((v for month, v in months.items() if month != best), ZERO)


def without_the_best(book: Book) -> Decimal | None:
    nets = sorted((t.net() for t in book.trades), reverse=True)
    return sum(nets[BEST:], ZERO) if len(nets) >= BEST else None


def above_market(book: Book) -> Decimal:
    return sum((t.net() - t.market for t in book.trades), ZERO)


def lines_of(state: State) -> list[Line]:
    """Section 5, on exact values. What is shown is rounded and decides nothing."""
    ten, thirty = state.books[TEN], state.books[THIRTY]
    ahead, daily, show = thirty.total - ten.total, difference(state), hs._show
    of = score(daily)
    month, rest = without_the_best_month(daily, state.start // DAY_MS)
    left = {key: without_the_best(book) for key, book in state.books.items()}
    deeper = max(ZERO, thirty.fall - ten.fall)
    over = {key: above_market(book) for key, book in state.books.items()}

    def both(values: Mapping[str, Decimal | None]) -> str:
        return "; ".join(
            f"{key} {'too few trades' if v is None else show(v, 3)}"
            for key, v in values.items()
        )

    a, b = left[THIRTY], left[TEN]
    return [
        Line(
            1,
            "30 days above zero and above 10 days",
            both({key: book.total for key, book in state.books.items()}),
            thirty.total > 0 and ahead > 0,
        ),
        Line(
            2,
            f"score of the daily difference at least {LEAST_SCORE}",
            "cannot be calculated" if of is None else str(show(of, 4)),
            of is not None and of >= LEAST_SCORE,
        ),
        Line(
            3,
            "ahead without the calendar month with the largest sum",
            f"{show(rest, 3)} without {month}",
            rest > 0,
        ),
        Line(
            4,
            f"ahead when each account loses its {BEST} largest trade results",
            both(left),
            a is not None and b is not None and a > b,
        ),
        Line(
            5,
            f"ahead by at least {TIMES_THE_FALL} times the deeper fall",
            f"ahead {show(ahead, 3)}; falls {show(thirty.fall, 3)} and"
            f" {show(ten.fall, 3)}",
            ahead >= TIMES_THE_FALL * deeper,
        ),
        Line(
            6,
            "ahead after each account's market amount is taken off",
            both(over),
            over[THIRTY] > over[TEN],
        ),
        Line(
            7,
            "no safety stop",
            "; ".join(
                f"{k} on {stamp(at - DAY_MS)[:10]}" for k, at in state.stops.items()
            )
            or "none",
            not state.stops,
        ),
    ]


def word_of(good_data: bool, stops: Iterable[str], lines: Iterable[Line]) -> str:
    """The fixed order of section 5, first that fits."""
    first = set(stops)
    failed = {one.number for one in lines if not one.met}
    if not good_data:
        return JUDGED_NOT
    if first:
        return SHOWN_NOT if THIRTY in first else JUDGED_NOT
    if 1 in failed:
        return SHOWN_NOT
    return AHEAD if failed else BETTER


# ---- shown beside, judged by nothing --------------------------------------------------------------


def _money(trades: Sequence[HandTrade]) -> dict[str, Any]:
    return {
        "trades": len(trades),
        "usdt": hs._show(sum((t.net() for t in trades), ZERO), 3),
    }


def improvements(state: State) -> list[tuple[Key, Decimal]]:
    """Matched by coin, side and signal time; a trade not taken counts zero."""
    more, less = (state.books[key].replay.by_key() for key in (THIRTY, TEN))
    found = [
        (key, (more[key].net() if key in more else ZERO)
         - (less[key].net() if key in less else ZERO))
        for key in more.keys() | less.keys()
    ]  # fmt: skip
    return sorted(found, key=lambda one: (-one[1], one[0][2], one[0][0], one[0][1]))


def day_10(state: State) -> list[dict[str, Any]]:
    """Reading 10, one trade after the other."""
    ten, thirty = (state.books[key].replay.by_key() for key in (TEN, THIRTY))
    limit = LONGEST * HOUR_MS
    keys = {key for key, t in ten.items() if t.why == "time"}
    keys |= {key for key, t in thirty.items() if t.out > t.entry + limit}

    def one(trade: HandTrade | None) -> dict[str, Any] | str:
        if trade is None:
            return "not taken"
        return {"usdt": hs._show(trade.net(), 3), "exit": trade.why}

    return [
        {
            "coin": coin,
            "side": "buy" if side == LONG else "sell",
            "signal_time": stamp(now),
            TEN: one(ten.get((coin, side, now))),
            THIRTY: one(thirty.get((coin, side, now))),
        }
        for coin, side, now in sorted(keys, key=lambda k: (k[2], k[0], k[1]))
    ]


def _account(state: State, key: str) -> dict[str, Any]:
    book, found = state.books[key], state.accounts.found[key]
    years: dict[int, Decimal] = dict.fromkeys(
        range(year(state.start), year(state.end - 1) + 1), ZERO
    )
    for day, value in book.days.items():
        years[year(day * DAY_MS)] = years.get(year(day * DAY_MS), ZERO) + value
    refused: dict[str, int] = defaultdict(int)
    for one in found.skipped:
        refused[one.what] += 1
    hours = position_hours(book.trades)
    top = value = D(1000)
    share = ZERO
    for day in range(state.start // DAY_MS, state.end // DAY_MS + 2):
        value += book.days.get(day, ZERO)
        top = max(top, value)
        share = max(share, (top - value) / top)
    show = hs._show
    return {
        "usdt": show(book.total, 3),
        "after_costs_1x": show(sum((t.net(D(1)) for t in book.trades), ZERO), 3),
        "trades": len(book.trades),
        "still_open": state.open_trades[key],
        "largest_fall_usdt": show(book.fall, 3),
        "largest_fall_pct_of_the_top": show(100 * share, 2),
        "years": {str(y): show(v, 3) for y, v in years.items()},
        "coins": {c: _money([t for t in book.trades if t.coin == c]) for c in COINS},
        "buys": _money([t for t in book.trades if t.side == LONG]),
        "sells": _money([t for t in book.trades if t.side != LONG]),
        "exits": {
            why: _money([t for t in book.trades if t.why == why])
            for why in sorted({t.why for t in book.trades})
        },
        "signals_without_a_trade": dict(sorted(refused.items())),
        "funding": show(sum((t.funding for t in book.trades), ZERO), 3),
        "days_held": show(
            sum((D(t.out - t.entry) for t in book.trades), ZERO) / DAY_MS, 2
        ),
        "entry_value_times_hours": show(hours, 0),
        "usdt_per_1000_usdt_held_a_day": show(24_000 * book.total / hours, 4)
        if hours
        else None,
        "above_the_market": show(above_market(book), 3),
    }


def beside(state: State) -> dict[str, Any]:
    """Section 5, "shown beside"."""
    show, daily = hs._show, difference(state)
    ranked = improvements(state)
    both, only_30, only_10 = split(state.books[THIRTY].replay, state.books[TEN].replay)
    error = bootstrap_error(daily, 30) if any(daily) and len(daily) > 1 else ZERO
    return {
        "accounts": {key: _account(state, key) for key in HOURS},
        "lead": show(state.books[THIRTY].total - state.books[TEN].total, 3),
        "five_largest_improvements": [
            {
                "coin": coin,
                "side": "buy" if side == LONG else "sell",
                "signal_time": stamp(now),
                "usdt": show(value, 3),
            }
            for (coin, side, now), value in ranked[:BEST]
        ],
        "lead_without_them": show(sum((v for _, v in ranked[BEST:]), ZERO), 3),
        "lead_in_parts": {
            "trades both took": show(both, 3),
            "trades only the 30-day account took": show(only_30, 3),
            "less trades only the 10-day account took": show(only_10, 3),
        },
        "score_with_30_day_blocks": show(
            sum(daily, ZERO) / len(daily) / error if error else None, 4
        ),
        "trades_that_reached_day_10": day_10(state),
    }
