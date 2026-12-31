"""`all-hours-paper-record-v1`: two accounts side by side. Nothing here is judged.

- ``rows_of``: A (all hours) beside B (his hours) in a stretch of time. Every signal
  stands in exactly one of five rows. A signal is counted by its candle's close; a
  trade's result, its fees, slippage and funding by its exit. The two accounts are never
  added, and **their difference is not the profit of the night trades.**
- ``more_less``: T1 with 30 days (D) less T1 with 10 days (C), signal by signal: how few
  trades carry a lead. An arithmetic check, nothing more.

``windows`` gives the UTC months. Once an account takes no new trades ``parts`` gives two
parts, by the close of a signal's candle, so that the days both ran stand apart from the
days after.
Everything is exact and in USDT after 1.5x costs. Who may see it is not settled here: the
hidden-results rule of the text comes before every use of these figures.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal

from trading_platform_api.research.all_hours_paper import (
    Account,
    Answer,
    Key,
    is_day_signal,
    refusal,
)
from trading_platform_api.research.broad_data import DAY_MS
from trading_platform_api.research.broad_hand import (
    BOOK,
    OPEN_ALREADY,
    OVER_BOOK,
    OVER_RISK,
    HandTrade,
)
from trading_platform_api.research.broad_trades import FEE, STRESS, cost_a_side
from trading_platform_api.research.hand_paper_record import add_months
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
ZERO = D(0)
BOTH, ONLY_B, ONLY_A, NIGHT, NEITHER_DAY, NEITHER_NIGHT = (
    "day signal, taken by both",
    "day signal, taken only by B",
    "day signal, taken only by A",
    "night signal, taken by A",
    "day signal, taken by neither",
    "night signal, taken by neither",
)
ROWS = (BOTH, ONLY_B, ONLY_A, NIGHT, NEITHER_DAY, NEITHER_NIGHT)  # the last two: row 5
ALL = "all"
BEST = 5
SMALL = D("1e-15")  # USDT: what the rounding of the last digit may leave
Window = tuple[int, int]  # from, up to and not including


# ---- the stretches of time -----------------------------------------------------------------


def windows(start: int, end: int) -> list[Window]:
    """The UTC months from S to ``end``."""
    at = datetime.fromtimestamp(start / 1000, UTC).replace(day=1)
    cuts = {start, end}
    while (month := int(at.timestamp() * 1000)) < end:
        cuts.add(max(month, start))
        at = add_months(at, 1)
    edges = sorted(cuts)
    return list(zip(edges, edges[1:], strict=False))


def parts(a: Account, b: Account) -> list[Window]:
    """One part, or two: the days both took new trades, and the days after. A trade
    belongs to the part in which its signal's candle closed."""
    stops = [s for s in (a.no_more_from, b.no_more_from) if s is not None]
    first = min(stops, default=a.end)
    if first >= a.end:
        return [(a.start, a.end)]
    return [(a.start, first), (first, a.end)]


# ---- A beside B ------------------------------------------------------------------------------


@dataclass
class Charges:
    """Of the trades that ended in the stretch, after the 1.5x on fee and slippage."""

    fees: Decimal = ZERO
    slippage: Decimal = ZERO
    funding: Decimal = ZERO  # as it was: a minus was paid

    def add(self, trade: HandTrade) -> None:
        paid = STRESS * (trade.cost_in + trade.cost_out)
        fee = paid * FEE / cost_a_side(trade.coin)
        self.fees += fee
        self.slippage += paid - fee
        self.funding += trade.funding


@dataclass
class Row:
    signals: int = 0
    reasons: dict[str, Counter[str]] = field(
        default_factory=lambda: {"A": Counter(), "B": Counter()}
    )
    ended: dict[str, int] = field(default_factory=lambda: {"A": 0, "B": 0})
    net: dict[str, Decimal] = field(default_factory=lambda: {"A": ZERO, "B": ZERO})


@dataclass(frozen=True)
class OnlyB:
    """A day signal that B took and A did not. ``net``: B's result, None while open."""

    key: Key
    reason: str
    displaced: bool
    held: tuple[Key, ...]  # A's open trades at that moment
    net: Decimal | None


@dataclass
class Change:
    """One account over the stretch, its trades of one part."""

    ended: Decimal  # net of the trades that ended in it
    open_before: Decimal  # value of the open trades at its start, entry costs paid
    open_after: Decimal

    @property
    def total(self) -> Decimal:
        return self.ended + self.open_after - self.open_before


@dataclass
class Pair:
    window: Window
    part: Window
    rows: dict[str, dict[str, Row]]  # member key or ALL -> the rows
    only_b: list[OnlyB]
    charges: dict[str, Charges]
    changes: dict[str, Change]
    falls: dict[str, Decimal]  # the largest since S, of the whole account
    unresolved: tuple[Key, ...]  # not empty: incomplete

    @property
    def complete(self) -> bool:
        return not self.unresolved


def row_name(a: Answer, b: Answer) -> str:
    if not a.by_day:
        if b.taken:
            raise ReadOnlyError(f"WRONG_HOURS: B took a night signal, {a.key}")
        return NIGHT if a.taken else NEITHER_NIGHT
    if a.taken:
        return BOTH if b.taken else ONLY_A
    return ONLY_B if b.taken else NEITHER_DAY


def displaced(a: Answer, account: Account, other: Account) -> bool:
    """Is it "displaced by a night trade" (reading 9)? Only by A's own reason and the trades it
    held at that moment. No account is counted again."""
    trades, theirs = account.trades, other.trades
    held = {key: trades[key] for key in a.held}
    nights = {key for key, t in held.items() if not is_day_signal(t.now, t.entry)}
    if a.what == OPEN_ALREADY:
        return any(key[:2] == a.key[:2] for key in nights)
    if a.what not in (OVER_RISK, OVER_BOOK) or a.size is None or a.risk is None:
        return False

    def fits_without(gone: set[Key]) -> bool:
        assert a.size is not None and a.risk is not None
        rest = {key: t for key, t in held.items() if key not in gone}
        return refusal(a.size, a.risk, a.key[2], rest) is None

    # Day trades that B did not hold then. If the limit needed one of them as well, the
    # night alone was not the cause.
    strange = {
        key
        for key in held.keys() - nights
        if key not in theirs or theirs[key].free <= a.entry
    }
    return fits_without(nights) and not fits_without(strange)


def _of(account: Account, part: Window) -> dict[Key, HandTrade]:
    return {k: t for k, t in account.trades.items() if part[0] <= k[3] < part[1]}


def _ended(trades: dict[Key, HandTrade], window: Window) -> dict[Key, HandTrade]:
    return {
        key: t
        for key, t in trades.items()
        if not t.is_open and window[0] <= t.out < window[1]
    }


def _open_value(trades: dict[Key, HandTrade], at: int, end: int) -> Decimal:
    """What the open trades had brought at ``at``, a midnight or the account's end. One
    that ends at that very moment is booked after it, so it is still open."""
    if at == end:
        return sum((t.net() for t in trades.values() if t.is_open), ZERO)
    return sum(
        (
            dict(t.marks)[at // DAY_MS - 1] - STRESS * t.cost_in
            for t in trades.values()
            if t.entry < at <= t.out
        ),
        ZERO,
    )


def change_of(account: Account, window: Window, part: Window | None = None) -> Change:
    """The stretch's change from the trades of a part. The whole account's change is
    checked against its own daily value each time."""

    def change(trades: dict[Key, HandTrade]) -> Change:
        ended = sum((t.net() for t in _ended(trades, window).values()), ZERO)
        before, after = (_open_value(trades, at, account.end) for at in window)
        return Change(ended, before, after)

    values = {account.start: BOOK, **dict(account.days), account.end: account.value}
    whole = change(account.trades)
    if abs(whole.total - (values[window[1]] - values[window[0]])) > SMALL:
        raise ReadOnlyError(f"DOES_NOT_ADD_UP: account {account.plan.key}")
    return whole if part is None else change(_of(account, part))


@dataclass
class Table:
    """The five rows of a stretch, for the signals of a part."""

    rows: dict[str, dict[str, Row]]  # member key or ALL -> the rows
    only_b: list[OnlyB]
    charges: dict[str, Charges]


def table_of(a: Account, b: Account, window: Window, part: Window) -> Table:
    pair = {"A": a, "B": b}
    ours, theirs = ({one.key: one for one in x.answers} for x in (a, b))
    if ours.keys() != theirs.keys():
        raise ReadOnlyError("NOT_THE_SAME_SIGNALS: the two accounts heard others")
    names = {
        key: row_name(ours[key], theirs[key])
        for key in ours
        if part[0] <= key[3] < part[1]
    }
    rows = {member: {name: Row() for name in ROWS} for member in (*a.plan.members, ALL)}
    only_b = []
    for key, name in names.items():
        if not window[0] <= key[3] < window[1]:
            continue
        for member in (key[0], ALL):
            row = rows[member][name]
            row.signals += 1
            for side, one in (("A", ours[key]), ("B", theirs[key])):
                if not one.taken:
                    row.reasons[side][one.what] += 1
        if name == ONLY_B:
            one, trade = ours[key], theirs[key].trade
            assert trade is not None
            net = None if trade.is_open else trade.net()
            by_night = displaced(one, a, b)
            only_b.append(OnlyB(key, one.what, by_night, one.held, net))
    charges = {name: Charges() for name in pair}
    for name, account in pair.items():
        for key, trade in _ended(_of(account, part), window).items():
            charges[name].add(trade)
            for member in (key[0], ALL):
                row = rows[member][names[key]]
                row.ended[name] += 1
                row.net[name] += trade.net()
    return Table(rows, only_b, charges)


def rows_of(
    a: Account,
    b: Account,
    window: Window,
    part: Window | None = None,
) -> Pair:
    """A beside B in one stretch, for the signals of ``part`` (``None``: all).
    What is still open at E, in either account, leaves the comparison incomplete."""
    pair, part = {"A": a, "B": b}, part or (a.start, a.end)
    table = table_of(a, b, window, part)
    return Pair(
        window=window,
        part=part,
        rows=table.rows,
        only_b=table.only_b,
        charges=table.charges,
        changes={name: change_of(one, window, part) for name, one in pair.items()},
        falls={name: one.largest_fall(window[1]) for name, one in pair.items()},
        unresolved=tuple(sorted({*a.unresolved, *b.unresolved})),
    )


# ---- 30 days less 10 days ----------------------------------------------------------------------


@dataclass(frozen=True)
class MoreLess:
    """D less C over the signals of a part, each matched by coin, side and close."""

    differences: dict[Key, Decimal]
    parts: dict[str, Decimal]  # "both", "only D", "only C"; they add up to ``whole``
    counts: dict[str, int]  # the signals in each part, also where they come to zero
    largest: tuple[tuple[Key, Decimal], ...]  # up to five, positive ones only
    waiting: tuple[Key, ...]  # a trade of either is still open, or unresolved at E

    @property
    def whole(self) -> Decimal:
        return sum(self.differences.values(), ZERO)

    @property
    def without_the_largest(self) -> Decimal:
        return self.whole - sum((value for _, value in self.largest), ZERO)

    @property
    def provisional(self) -> bool:
        return bool(self.waiting)


def more_less(d: Account, c: Account, part: Window) -> MoreLess:
    """Of the signals whose candle closed in ``part``. A zero stands only where an account left the signal out. A trade that has not
    ended is no zero: its signal waits and the figure is provisional."""
    ours, theirs = ({one.key: one.trade for one in x.answers} for x in (d, c))
    if ours.keys() != theirs.keys():
        raise ReadOnlyError("NOT_THE_SAME_SIGNALS: the two accounts heard others")
    differences: dict[Key, Decimal] = {}
    sums, waiting = {"both": ZERO, "only D": ZERO, "only C": ZERO}, []
    counts = dict.fromkeys(sums, 0)
    for key, more in ours.items():
        less = theirs[key]
        taken = [t for t in (more, less) if t is not None]
        if not part[0] <= key[3] < part[1] or not taken:
            continue
        if any(t.is_open for t in taken):
            waiting.append(key)
            continue
        value = (more.net() if more else ZERO) - (less.net() if less else ZERO)
        differences[key] = value
        name = "both" if len(taken) == 2 else "only D" if more else "only C"
        sums[name] += value
        counts[name] += 1
    best = sorted(
        ((key, value) for key, value in differences.items() if value > 0),
        key=lambda one: (-one[1], one[0][3], one[0]),
    )
    return MoreLess(differences, sums, counts, tuple(best[:BEST]), tuple(waiting))
