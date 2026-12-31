"""`all-hours-paper-record-v1`: T1, R2 and T3 on paper at every hour, four accounts.

The approved text is #516, issuecomment-8244978460 (third issue), with readings note 1,
issuecomment-8246539176, and its addition 1, issuecomment-8247538829. A record without a verdict: no pass word, no counted trial, no
order, no key, no advice. It changes nothing in the running record
``hand-paper-record-v1``, whose rules, holds and minimums it takes from that record's
freeze record.

=======  ================================  =========
Account  Holds                             Hours
=======  ================================  =========
A        T1, R2 and T3 as one group        all
B        the same                          his hours
C        T1 alone, 10-day limit            all
D        T1 alone, 30-day limit            all
=======  ================================  =========

**No account is kept between two calls.** ``state_of`` counts all four again from the
start S out of the stored rows, up to a finished 15m candle. It reads no clock and no
file. The size, the costs, the funding and the end by price of a trade are those of
``broad_hand.HandView``; what is new is the clock (``ALL_HOURS`` in place of
``HIS_HOURS``) and what an account does beside it: the last entry before the end E, the
stop at a value of zero, the 75% mark and the flag "above the owner's own money".
``all_hours_compare`` lays two accounts side by side.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.broad_data import DAY_MS, QUARTER, Tape
from trading_platform_api.research.broad_hand import (
    BOOK,
    ENTRY_OUTSIDE,
    NO_ATR,
    NO_CANDLE,
    OPEN_ALREADY,
    OVER_BOOK,
    OVER_RISK,
    SIDE_RISK,
    SIGNAL_OUTSIDE,
    TOO_LATE,
    TRADED,
    HandTrade,
    HandView,
    Member,
    entry_time,
    first_inside,
)
from trading_platform_api.research.broad_library import Enter
from trading_platform_api.research.broad_trades import (
    ENTRY_DELAY,
    STRESS,
    Column,
    Tools,
    _by_price,
    _distance,
    _Leg,
    in_owner_hours,
    last_close,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.hand_record_desk import (
    closed_by,
    signal_id,
)
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
ZERO = D(0)
RECORD_ID = "all-hours-paper-record-v1"
# How the texts are read where they leave a point open. Each names the sentence it makes
# exact. The statistics lead has agreed; the owner sees them with the freeze question.
READINGS = (
    '1. "The account\'s value is taken at every planned entry" (note 1, reading 10):'
    " the planned entry of every signal that the account's hours let through, taken or"
    " left out. A trade entered at that moment counts already.",
    '2. "A trade that is unresolved is never set to zero" (text, section 6): a signal'
    " waits while its trade in C or D is open or unresolved. It is in no sum, the"
    " number of waiting signals is given and the figure is provisional.",
    '3. "The largest fall of A and of B" (section 2): the largest fall since the start,'
    " up to the end of the month.",
    '4. "Fees, slippage and funding of A and of B" (section 2): those of the trades'
    " that ended in the month, like their results.",
    '5. "Left out, with the reason" (section 2): the first that holds of: outside the'
    " hours, the account takes no new trades, too late before E, a trade was open, and"
    " then the hand view's own order.",
    '6. "The comparison of that pair is shown in two parts" (section 4): cut at the'
    " first stop of either account. A trade belongs to the part in which its signal's"
    " candle closed, with its whole result; only the month is that of its exit.",
    '7. "Is marked with the date" (section 4): every day\'s end at or below 75% is kept;'
    " shown are the first day of each such stretch and its number of days.",
    '8. "The round of its own close ran" (note 1, reading 5): the exchange\'s'
    " answers of that round are saved, also if the questions about one coin failed."
    " A signal that is saved only later is then late, not rebuilt.",
    '9. "Away from the exchange\'s at that round" (note 1, reading 5; 60 seconds):'
    " the difference and what its measuring can be off, together. Unknown goes"
    " before the other three marks; that its own round never ran is kept beside"
    " every mark, and such a signal is never sent as new.",
    '10. "Asked for again for 7† days" (note 1, reading 13): from the exchange\'s'
    " first answer that holds a later candle but not this one. A candle after which"
    " nothing has come yet is waited for: about 8 minutes in its round (this"
    " program's own number), then the record goes on with the last known price,"
    " provisional, and asks again in every round.",
    '11. "A coin that ends" (section 4) follows the running record\'s fault rules.'
    " If one is taken off the exchange, the last known price stands, no new entry,"
    " and its open trades stay open. They are unresolved at E, never valued with a"
    " later price and never set to zero, and every comparison they touch stays"
    " incomplete.",
    '12. "After the 7 days the state is final" (note 1, reading 13), for payments:'
    " due at the times that the exchange lists for the coin. One that is still"
    " missing after 7 days is never taken as zero in silence: the trades open over"
    " it are named. One that the exchange gives more than one second beside its full"
    " hour (the running record's own limit) is not used and not moved: it is kept with"
    " its time and rate, its regular time stays missing, and both are named.",
)
TEXTS = {
    "broad-signal-all-hours.md": (
        "issuecomment-8244978460",
        "a401b401b498987c2a644eb50f713ce3405f313f63014bf8b5dbf86ebc676e1e",  # pragma: allowlist secret
    ),
    "broad-signal-all-hours-approval.md": (
        "issuecomment-8246405113",
        "4aabc3b0bf102eaa2df186f35f1a1b7cba11a6b640eb199842adc34ba72f0b7d",  # pragma: allowlist secret
    ),
    "broad-signal-all-hours-readings.md": (
        "issuecomment-8246539176",
        "468d243c5b38a1bc2f91d596ffa24cdc3d6a892e2ae6d949d9bd36193c255431",  # pragma: allowlist secret
    ),
    "broad-signal-all-hours-readings-approval.md": (
        "issuecomment-8247090784",
        "becb4e5122e0530e9bf00ccc860415537fdb523f89d6c3aaa55e8447fa4e9754",  # pragma: allowlist secret
    ),
    "broad-signal-all-hours-readings-addition-1.md": (
        "issuecomment-8247538829",
        "98473a9657457e2a85c797f0dacfbd3a9b0629dd81c9e51f0a7b1641bfcdad6c",  # pragma: allowlist secret
    ),
    "broad-signal-all-hours-readings-addition-1-approval.md": (
        "issuecomment-8247697390",
        "1d72f38e0f47292fd0d9090ff0bc3719809cd059f33a08d8c30013297b4c881e",  # pragma: allowlist secret
    ),
    "broad-signal-all-hours-build-approval.md": (
        "issuecomment-8247116313",
        "5f84ecf446c2e06b53df8496ddfc69207979fb1d26b338ece1a6230a5344a64e",  # pragma: allowlist secret
    ),
}
MARK_LEVEL = D("0.75")
TEN, THIRTY = 240, 720  # hours
NO_MORE = "the account takes no new trades"
PASSED = "own level already passed"
Key = tuple[str, str, int, int]  # member key, coin, side, close of the signal's candle


def name_of(key: Key) -> str:
    """The signal's fixed name, the same as in the running record."""
    return signal_id(*key)


# ---- the two clocks ----------------------------------------------------------------------


@dataclass(frozen=True)
class Clock:
    """Where the rule of his hours acts, and where it does not."""

    name: str
    his: bool

    def outside(self, now: int, entry: int) -> str | None:
        """Why a signal of this moment is not taken by the clock alone."""
        if not self.his:
            return None
        if not in_owner_hours(now):
            return SIGNAL_OUTSIDE
        return None if in_owner_hours(entry) else ENTRY_OUTSIDE

    def first(self, at: int) -> int:
        """The first 15m open at or after ``at`` at which a trade may be ended."""
        return first_inside(at) if self.his else at


ALL_HOURS, HIS_HOURS = Clock("all hours", False), Clock("his hours", True)


def is_day_signal(now: int, entry: int) -> bool:
    """One that passes both hours checks of account B. Every other is a night signal."""
    return HIS_HOURS.outside(now, entry) is None


# ---- one trade ---------------------------------------------------------------------------


class ClockView(HandView):
    """``HandView`` for trades of one coin, with a clock. With ``HIS_HOURS`` it gives the
    very same trades; a test compares the two."""

    def __init__(self, tools: Tools, clock: Clock) -> None:
        super().__init__(tools, open_at_end=True)
        self.clock = clock

    def _make(self, member: Member, now: int, enter: Enter) -> HandTrade | str:
        if enter.hedge is not None:
            raise ReadOnlyError("NO_PAIRS: this record holds trades of one coin")
        entry = entry_time(now, member.timeframe)
        outside = self.clock.outside(now, entry)
        if outside is not None:
            return outside
        tools, column = self.tools, member.column
        tape = tools.market.tape(enter.coin, "15m")
        if entry >= tools.end or not tape.held(tape.index(entry)):
            return NO_CANDLE
        atr = tools.hourly_atr(enter.coin, now)
        if not atr:
            return NO_ATR
        leg = _Leg(tools, enter.coin, enter.side, entry)
        distance = _distance(enter, column, leg, atr)
        if distance <= 0:
            return PASSED
        leaves = member.said.leaves.get((enter.coin, enter.side), ())
        due, out, why = self._planned([tape], now, entry, enter, column, leaves)
        is_open = out is None
        last = tools.end if out is None else out
        end = _by_price(leg, entry, last, distance, None)
        if end is not None:
            last, free, prices, why = end
            due, is_open = last, False
        elif is_open:
            free, prices, why = last, [D(last_close(tape, last))], "open"
        else:
            free, prices = last, [D(tape.open[tape.index(last)])]
        return self._sized(
            member.name, enter, now, entry, due, last, free, why, is_open,
            [leg], prices, distance / leg.price,
        )  # fmt: skip

    def _planned(
        self,
        tapes: Sequence[Tape],
        now: int,
        entry: int,
        enter: Enter,
        column: Column,
        leaves: Sequence[int],
    ) -> tuple[int, int | None, str]:
        """The time limit or the opposite cross, each at the first valid open."""
        tape, end = tapes[0], self.tools.end

        def done(at: int) -> int | None:
            at = self.clock.first(at)
            while at < end and not tape.held(tape.index(at)):
                at = self.clock.first(at + QUARTER)
            return at if at < end else None

        due, why = entry + column.hours * HOUR_MS, "time"
        if column.own and enter.until is not None and enter.until < due:
            due, why = max(enter.until, entry), "own exit"
        out = done(due)
        place = bisect_right(leaves, now) if column.own else len(leaves)
        if place < len(leaves):
            asked = max(leaves[place] + ENTRY_DELAY, entry)
            left = done(asked)
            if left is not None and (out is None or left < out):
                due, out, why = asked, left, "own exit"
        return due, out, why


# ---- one account -------------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    """What an account is. ``limits``: member key -> its time limit for the last entry."""

    key: str
    clock: Clock
    members: Mapping[str, Member]  # member key -> the member, in the record's order
    limits: Mapping[str, int]  # hours


@dataclass(frozen=True)
class Answer:
    """What an account did with one signal: ``TRADED``, or the reason why not."""

    key: Key
    entry: int  # the planned entry
    what: str
    trade: HandTrade | None = None
    # What it would have taken; only where a limit refused it.
    size: Decimal | None = None
    risk: Decimal | None = None
    held: tuple[Key, ...] = ()  # the account's open trades then, saved with a refusal

    @property
    def taken(self) -> bool:
        return self.trade is not None

    @property
    def by_day(self) -> bool:
        return is_day_signal(self.key[3], self.entry)


@dataclass
class OwnMoney:
    """The flag "above the owner's own money", looked at at every planned entry and every UTC
    day's end, at the last finished 15m close (reading 10)."""

    trades: set[Key] = field(default_factory=set)  # flagged; a flag stays
    moments: list[int] = field(default_factory=list)
    highest: Decimal | None = None  # open entry value over the account's value
    nothing_left: bool = False  # there were open trades at a value of zero or less


@dataclass
class Account:
    """One account counted from S to ``end``."""

    plan: Plan
    start: int
    last: int  # E
    end: int
    answers: list[Answer]
    days: list[tuple[int, Decimal]]  # each UTC day's end -> the value in USDT
    no_more_from: int | None  # a day's end with a value of zero or less
    own_money: OwnMoney = field(default_factory=OwnMoney)

    @property
    def trades(self) -> dict[Key, HandTrade]:
        return {a.key: a.trade for a in self.answers if a.trade is not None}

    @property
    def open_trades(self) -> dict[Key, HandTrade]:
        return {key: trade for key, trade in self.trades.items() if trade.is_open}

    @property
    def unresolved(self) -> tuple[Key, ...]:
        """What is still open at E because a price is missing. Never counted as zero."""
        return tuple(self.open_trades) if self.end == self.last else ()

    @property
    def value(self) -> Decimal:
        """After 1.5x costs, open trades at the last price."""
        return BOOK + sum((t.net() for t in self.trades.values()), ZERO)

    @property
    def marks(self) -> list[int]:
        """The day ends at or below 75% of the highest earlier one. A warning only."""
        highest, found = BOOK, []
        for at, value in self.days:
            if value <= MARK_LEVEL * highest:
                found.append(at)
            highest = max(highest, value)
        return found

    @property
    def mark_spells(self) -> list[tuple[int, int]]:
        """The first day's end of each unbroken stretch of ``marks``, and its days."""
        found: list[tuple[int, int]] = []
        for at in self.marks:
            if found and at == found[-1][0] + found[-1][1] * DAY_MS:
                found[-1] = (found[-1][0], found[-1][1] + 1)
            else:
                found.append((at, 1))
        return found

    def largest_fall(self, until: int) -> Decimal:
        """In USDT, from the highest day's end up to ``until``, S included."""
        highest, deepest = BOOK, ZERO
        for at, value in self.days:
            if at <= until:
                highest = max(highest, value)
                deepest = max(deepest, highest - value)
        return deepest


def _values(
    trades: Sequence[HandTrade], start: int, end: int
) -> list[tuple[int, Decimal]]:
    return rec.hand_series(trades, STRESS, start, end - end % DAY_MS)


def answers_of(
    view: ClockView, plan: Plan, last: int, no_more_from: int | None
) -> list[Answer]:
    """The account's signals in order of time, then of the members, then of the coins,
    as ``HandView.run`` takes them. ``last`` is E."""
    coins = {coin: place for place, coin in enumerate(view.tools.market.coins)}
    queue = sorted(
        (entry_time(now, member.timeframe), k, coins[enter.coin], now, place)
        for k, member in enumerate(plan.members.values())
        for place, (now, enter) in enumerate(member.said.enters)
    )
    keys, members = list(plan.members), list(plan.members.values())
    still: dict[Key, HandTrade] = {}
    found = []
    for entry, k, _, now, place in queue:
        if entry >= view.tools.end:
            continue  # its entry candle has not closed yet: no answer
        member, enter = members[k], members[k].said.enters[place][1]
        key = (keys[k], enter.coin, enter.side, now)
        still = {name: one for name, one in still.items() if one.free > entry}
        what = plan.clock.outside(now, entry)
        if what is None and no_more_from is not None and entry >= no_more_from:
            what = NO_MORE
        if what is None and entry + plan.limits[keys[k]] * HOUR_MS >= last:
            what = TOO_LATE
        if what is None and any(name[:2] == key[:2] for name in still):
            what = OPEN_ALREADY
        held = tuple(still)
        if what is not None:
            found.append(Answer(key, entry, what, held=held))
            continue
        made = view.trade(member, now, enter)
        if isinstance(made, str):
            found.append(Answer(key, entry, made, held=held))
            continue
        what = refusal(made.size, made.risk, enter.side, still)
        if what is not None:
            found.append(Answer(key, entry, what, None, made.size, made.risk, held))
            continue
        still[key] = made
        found.append(Answer(key, entry, TRADED, made))
    return found


def refusal(
    size: Decimal, risk: Decimal, side: int, still: Mapping[Key, HandTrade]
) -> str | None:
    """The limit that a new trade would break beside those that are open."""
    open_trades = still.values()
    if risk + sum((t.risk for t in open_trades if t.side == side), ZERO) > SIDE_RISK:
        return OVER_RISK
    if size + sum((t.size for t in open_trades), ZERO) > BOOK:
        return OVER_BOOK
    return None


def account_of(view: ClockView, plan: Plan, start: int, last: int) -> Account:
    end = view.tools.end
    answers = answers_of(view, plan, last, None)
    days = _values([a.trade for a in answers if a.trade], start, end)
    stop = next((at for at, value in days if value <= 0), None)
    if stop is not None:  # what came before it stays as it was
        answers = answers_of(view, plan, last, stop)
        days = _values([a.trade for a in answers if a.trade], start, end)
    made = Account(plan, start, last, end, answers, days, stop)
    made.own_money = own_money(view.tools, made)
    return made


# ---- above the owner's own money -----------------------------------------------------------


def _open_at(trade: HandTrade, at: int) -> bool:
    """At a day's end a trade that ends at that very moment is still open, as in the
    value of that day; at an entry its place is free."""
    if at % DAY_MS == 0:
        return trade.entry < at <= trade.out
    return trade.entry <= at < trade.free


def value_at(tools: Tools, trade: HandTrade, at: int) -> Decimal:
    """An open trade's result so far at ``at`` after 1.5x of its entry cost, at the last
    finished 15m close."""
    leg = _Leg(tools, trade.coin, trade.side, trade.entry)
    price = D(last_close(leg.tape, at))
    return trade.size * leg.value(price, at, settled_at=False) - STRESS * trade.cost_in


def own_money(tools: Tools, account: Account) -> OwnMoney:
    clock = account.plan.clock
    asked = {
        a.entry for a in account.answers if clock.outside(a.key[3], a.entry) is None
    } | {at for at, _ in account.days}
    found, trades, waiting = OwnMoney(), account.trades, sorted(asked)
    for at in waiting:
        still = {key: t for key, t in trades.items() if _open_at(t, at)}
        if not still:
            continue
        ended = sum(
            (t.net() for k, t in trades.items() if t.entry <= at and k not in still),
            ZERO,
        )
        value = BOOK + ended + sum(value_at(tools, t, at) for t in still.values())
        size = sum((t.size for t in still.values()), ZERO)
        if value > 0:
            ratio = size / value
            found.highest = max(found.highest or ZERO, ratio)
        else:
            found.nothing_left = True
        if size > value:
            found.moments.append(at)
            found.trades |= still.keys()
    return found


# ---- the four accounts ---------------------------------------------------------------------


@dataclass
class State:
    """All four accounts from S to ``end``, the end of a finished 15m candle."""

    start: int
    last: int  # E
    end: int
    tools: Tools
    accounts: dict[str, Account]


def plans_of(members: Mapping[str, Member]) -> list[Plan]:
    """The four accounts. ``members`` as the running record froze them."""
    if set(members) != {one.key for one in rec.MEMBERS}:
        raise ReadOnlyError("WRONG_MEMBERS: the record needs T1, R2 and T3")
    ten = members["t1-4h"]
    if ten.column.hours != TEN or not ten.column.own or not ten.column.own_stop:
        raise ReadOnlyError("NOT_AS_FROZEN: T1 has another limit, exit or stop")
    thirty = replace(
        ten, name=f"{ten.name}, 30 days", column=replace(ten.column, hours=THIRTY)
    )
    own = {key: one.column.hours for key, one in members.items()}
    late = {"t1-4h": THIRTY}  # C and D alike, so that C gets no extra signals
    return [
        Plan("A", ALL_HOURS, members, own),
        Plan("B", HIS_HOURS, members, own),
        Plan("C", ALL_HOURS, {"t1-4h": ten}, late),
        Plan("D", ALL_HOURS, {"t1-4h": thirty}, late),
    ]


def heard_by(
    rows: Mapping[str, rec.CoinRows], frozen: rec.Frozen, start: int, end: int
) -> tuple[Tools, dict[str, Member]]:
    """The prices up to ``end`` and what each rule said, for entries from S to before
    ``end``."""
    own = replace(frozen, start=start, warm_up_from=start - rec.WARM_UP_DAYS * DAY_MS)
    market = rec.build_market(rows, own, end, hand=True)
    tools = Tools(market, frozen.minimums)
    tools.end = end  # also when the newest candles of all coins are missing
    books, _ = rec.books_of(own)
    heard = rec._heard(market, books, end)
    members = {}
    for book in books:
        leg = book.legs[0]
        members[book.key] = rec.hand_member(book, heard[leg.code, leg.timeframe])
        if rec._spec(members[book.key].column) != dict(frozen.columns[book.key]):
            raise ReadOnlyError(f"NOT_AS_FROZEN: {book.key} has another hold")
    return tools, members


def state_of(
    rows: Mapping[str, rec.CoinRows],
    frozen: rec.Frozen,
    start: int,
    last: int,
    end: int,
    only: Sequence[str] = ("A", "B", "C", "D"),
) -> State:
    """``frozen``: the running record's freeze record. ``start`` is S, ``last`` is E.
    Nothing after ``end`` or E is handed on."""
    end = min(end, last)
    if start % DAY_MS or last % DAY_MS or end % QUARTER or end <= start:
        raise ReadOnlyError("WRONG_TIMES: S and E are midnights, the end a 15m close")
    tools, members = heard_by(
        {coin: closed_by(rows[coin], end) for coin in rec.COINS}, frozen, start, end
    )
    views = {clock: ClockView(tools, clock) for clock in (ALL_HOURS, HIS_HOURS)}
    accounts = {
        plan.key: account_of(views[plan.clock], plan, start, last)
        for plan in plans_of(members)
        if plan.key in only
    }
    return State(start, last, end, tools, accounts)
