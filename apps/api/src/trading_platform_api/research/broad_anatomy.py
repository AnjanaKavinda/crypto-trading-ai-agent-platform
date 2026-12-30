"""`trade-anatomy-v1`: what happened inside winning and losing trades, one trade at a
time, and the four lines.

This module only measures. It takes finished trades and the 15m candles, and says what a
trade was worth on its way, by the times and borders of sections 2 to 4 of the text. It
makes no trade, changes none, and gives no pass word. Which trades there are, and whether
their lists are right, is ``broad_anatomy_study``.

A measure that needs a row which is not there says "unknown". What decides something is
given twice: the money that fits for certain, and that plus all money that could fit.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from trading_platform_api.research.broad_data import (
    DAY_MS,
    PRICE_DIGITS,
    QUARTER,
    Market,
    Tape,
)
from trading_platform_api.research.broad_files import SCREEN_END
from trading_platform_api.research.broad_trades import (
    STRESS,
    Tools,
    cost_a_side,
    in_owner_hours,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
ZERO, HALF = D(0), D("0.5")
HIS_HOURS, EVERY_HOUR = "his hours", "every hour"
CLOCKS = (HIS_HOURS, EVERY_HOUR)
STOP = "stop"
YES, NO, UNKNOWN = "yes", "no", "unknown"

LONG_TRADE = 24 * HOUR_MS  # section 3: P2 ended after this or sooner
AFTER_HOURS = (4, 24, 48)
SNAPSHOT_HOURS = 24
NEAR_STOP = D("0.75")
REBOUND_CANDLES = 96
TOP = 10
RISK_ROUNDING = D("0.0000005")  # the lists hold the risk with six decimals

P0, P1, P2, P3, P4, P5, P6 = KINDS = ("P0", "P1", "P2", "P3", "P4", "P5", "P6")
KIND_NAMES = {
    P0: "Not enough rows inside the trade",
    P1: "No mark before the exit",
    P2: "At most 24 hours, Best below +1R",
    P3: "Over 24 hours, marks inside ±1R",
    P4: "Over 24 hours, Best below +1R, Low at −1R or lower",
    P5: "Best at least +1R, End at half of Best or less",
    P6: "Best at least +1R, End above half of Best",
}


@dataclass(frozen=True)
class Case:
    """One finished trade as its list holds it. Money in USDT, prices as traded."""

    row: int  # its place in its own list, from 1
    member: str
    coin: str
    side: int
    signal: int
    entry: int
    out: int  # of a stopped trade: the opening time of the stop candle
    why: str
    quantity: Decimal
    price_in: Decimal
    price_out: Decimal
    risk: Decimal
    end: Decimal  # the saved result after 1.5x costs

    @property
    def distance(self) -> Decimal:
        """1R as a price distance: the risk is the quantity times it."""
        return self.risk / self.quantity

    @property
    def distance_rounding(self) -> Decimal:
        return RISK_ROUNDING / self.quantity


# ---- the rows of one coin --------------------------------------------------------------------


def payment_holes(
    times: Sequence[int], step: int, first: int, end: int = SCREEN_END
) -> list[int]:
    """The regular payment times without a row. ``step``: the interval of the file. Every
    one of its times needs a row. Where the rows stand closer than that, on both sides of
    a longer pause, the times inside the pause that keep their distance need one too."""
    held = set(times)
    found = {at for at in range(first + -first % step, end, step) if at not in held}
    for a, b, c, d in zip(times, times[1:], times[2:], times[3:], strict=False):
        close = max(b - a, d - c)
        if close < c - b and (c - b) % close == 0:
            found |= set(range(b + close, c, close)) - held
    return sorted(found)


def file_interval(market: Market, coin: str) -> int:
    """The interval that the name of the coin's funding file states; 8 hours for made-up
    data without files."""
    found = [
        match[1]
        for name in market.files
        if (match := re.fullmatch(rf"{coin}_funding_(\d+)h\.csv", name))
    ]
    if len(found) > 1 or (not found and not market.synthetic):
        raise ReadOnlyError(f"NO_FUNDING_INTERVAL: {coin}")
    return int(found[0] if found else 8) * HOUR_MS


@dataclass(frozen=True)
class Rows:
    """The 15m candles of a coin and its payments, summed as the parent program does."""

    tape: Tape
    paid: tuple[Sequence[int], Sequence[Decimal]]
    holes: Sequence[int]

    def price(self, whole: int) -> Decimal:
        return D(whole).scaleb(-PRICE_DIGITS)

    def held(self, at: int) -> bool:
        return self.tape.held(self.tape.index(at))

    def funding(self, case: Case, at: int) -> Decimal:
        """Paid (minus) or received after the entry and up to ``at``, both by the
        parent's rule: not at the moment of the entry, but at ``at`` itself."""
        times, total = self.paid
        a, b = bisect_right(times, case.entry), bisect_right(times, at)
        return case.side * case.quantity * (total[a] - total[b]).scaleb(-PRICE_DIGITS)

    def hole(self, after: int, until: int) -> bool:
        """Whether a regular payment lacks its row after ``after``, up to ``until``."""
        place = bisect_right(self.holes, after)
        return place < len(self.holes) and self.holes[place] <= until


def rows_of(tools: Tools) -> dict[str, Rows]:
    market, found = tools.market, {}
    for coin, data in market.coins.items():
        tape = data.tapes["15m"]
        times = [at for at, _ in data.funding]
        end = min(market.limits.end, tools.end)
        holes = payment_holes(times, file_interval(market, coin), tape.first, end)
        found[coin] = Rows(tape, tools.funding[coin], holes)
    return found


# ---- the value on the way ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Mark:
    at: int  # when its candle was complete
    value: Decimal | None  # None: a row that it needs is not there


def value_at(case: Case, rows: Rows, price: Decimal, at: int) -> Decimal:
    """What the trade would give if closed at this price: the price result, less fee and
    slippage of both sides at 1.5x, with the funding up to this moment as it was."""
    gross = case.side * case.quantity * (price - case.price_in)
    costs = cost_a_side(case.coin) * case.quantity * (case.price_in + price)
    return gross + rows.funding(case, at) - STRESS * costs


def marks_of(case: Case, rows: Rows) -> list[Mark]:
    """The closes of the completed candles strictly between entry and exit, in order."""
    found, tape = [], rows.tape
    for at in range(case.entry + QUARTER, case.out, QUARTER):
        index = tape.index(at - QUARTER)
        known = tape.held(index) and not rows.hole(case.entry, at)
        price = rows.price(tape.close[index]) if known else None
        found.append(
            Mark(at, None if price is None else value_at(case, rows, price, at))
        )
    return found


# ---- one clock -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Dip:
    state: str  # yes, no or unknown
    at: int | None = None
    value: Decimal | None = None
    peak: Decimal | None = None
    passed: str | None = None  # whether it later rose above the old peak


@dataclass(frozen=True)
class Clocked:
    """One trade as one clock saw it."""

    marks: int  # that this clock needs
    known: int
    best: Decimal | None  # of the known marks
    low: Decimal | None
    kind: str  # as the table shows it
    # For the lines: every kind that the known marks leave open. One: it is certain.
    could_be: frozenset[str]
    later: Mapping[int, tuple[str, Decimal | None]]  # hours -> state and value
    dip: Dip
    snapshot: str

    @property
    def whole(self) -> bool:
        return self.known == self.marks

    def reached(self, level: Decimal, *, above: bool) -> str:
        """Whether a mark stood at ``level`` or, with ``above``, above it."""
        if self.best is not None and (
            self.best > level if above else self.best >= level
        ):
            return YES
        return NO if self.whole else UNKNOWN


def kinds_left(
    case: Case, marks: int, known: int, best: Decimal | None, low: Decimal | None
) -> frozenset[str]:
    """The path kinds P1 to P6 that fit, with every value that an unknown mark could
    have. With all marks known there is exactly one."""
    if not marks:
        return frozenset({P1})
    whole, risk = known == marks, case.risk
    over = case.out - case.entry > LONG_TRADE
    found = set()
    if best is None or best < risk:
        deep = low is not None and low <= -risk
        if not over:
            found.add(P2)
        elif deep:
            found.add(P4)
        else:
            found |= {P3} if whole else {P3, P4}
        if whole:
            return frozenset(found)
    # Best is at least +1R, or could be.
    least = risk if best is None else max(best, risk)
    if whole:
        return frozenset({P5 if case.end <= HALF * least else P6})
    found.add(P5)  # an unknown mark could lie as high as one likes
    if case.end > HALF * least:
        found.add(P6)
    return frozenset(found)


def dip_of(case: Case, marks: Sequence[Mark]) -> Dip:
    """The first mark at half of the highest earlier one or less, once that is +1R."""
    peak: Decimal | None = None
    gap = False
    for place, mark in enumerate(marks):
        if mark.value is None:
            gap = True
            continue
        if peak is not None and peak >= case.risk and mark.value <= HALF * peak:
            rest = marks[place + 1 :]
            higher = case.end > peak or any(
                one.value is not None and one.value > peak for one in rest
            )
            if gap:
                passed = UNKNOWN  # the old peak itself may have been higher
            elif higher:
                passed = YES
            else:
                passed = UNKNOWN if any(one.value is None for one in rest) else NO
            return Dip(YES, mark.at, mark.value, peak, passed)
        peak = mark.value if peak is None else max(peak, mark.value)
    return Dip(UNKNOWN if gap else NO)


def snapshot_of(case: Case, marks: Sequence[Mark]) -> str:
    """Still open after 24 hours, and never at +1R or -1R up to that moment."""
    until = case.entry + SNAPSHOT_HOURS * HOUR_MS
    early = [one.value for one in marks if one.at <= until]
    if case.out <= until or not early:
        return NO
    if any(v is not None and abs(v) >= case.risk for v in early):
        return NO
    return UNKNOWN if None in early else YES


CLOSED, OUTSIDE, MISSING, OPEN = (
    "already closed",
    "outside his hours",
    "row missing",
    "still open",
)


def later_values(
    case: Case, marks: Mapping[int, Mark], clock: str
) -> dict[int, tuple[str, Decimal | None]]:
    found: dict[int, tuple[str, Decimal | None]] = {}
    for hours in AFTER_HOURS:
        at = case.entry + hours * HOUR_MS
        if case.out <= at:
            found[hours] = CLOSED, None
        elif clock == HIS_HOURS and not in_owner_hours(at):
            found[hours] = OUTSIDE, None
        else:
            value = marks[at].value
            found[hours] = (MISSING if value is None else OPEN), value
    return found


def clocked(case: Case, marks: Sequence[Mark], clock: str, lacks_rows: bool) -> Clocked:
    mine = [one for one in marks if clock == EVERY_HOUR or in_owner_hours(one.at)]
    values = [one.value for one in mine if one.value is not None]
    best, low = max(values, default=None), min(values, default=None)
    left = kinds_left(case, len(mine), len(values), best, low)
    return Clocked(
        marks=len(mine),
        known=len(values),
        best=best,
        low=low,
        kind=P0 if lacks_rows else next(iter(left)),
        could_be=left,
        later=later_values(case, {one.at: one for one in marks}, clock),
        dip=dip_of(case, mine),
        snapshot=snapshot_of(case, mine),
    )


# ---- price alone -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Extreme:
    """The furthest price for or against the trade, in R from the entry price. ``most``
    differs from ``least`` if what came first inside a candle is not known; both are
    None if a candle is missing."""

    least: Decimal | None = None
    most: Decimal | None = None
    at: int | None = None  # the opening time of its candle, if that is known


def extremes(case: Case, rows: Rows) -> tuple[Extreme, Extreme]:
    """The best and the worst price while the trade was open."""
    tape, side = rows.tape, case.side
    a, b = tape.index(case.entry), tape.index(case.out)
    stopped = case.why == STOP
    if not all(tape.held(k) for k in range(a, b + stopped)):
        return Extreme(), Extreme()

    def moved(price: Decimal) -> Decimal:
        return side * (price - case.price_in)

    good, bad = (tape.high, tape.low) if side > 0 else (tape.low, tape.high)
    best, best_at, worst, worst_at = ZERO, case.entry, ZERO, case.entry
    for k in range(a, b):
        high, low = moved(rows.price(good[k])), moved(rows.price(bad[k]))
        if high > best:
            best, best_at = high, tape.time(k)
        if low < worst:
            worst, worst_at = low, tape.time(k)
    last = moved(case.price_out)
    if last < worst:
        worst, worst_at = last, case.out
    if last > best:
        best, best_at = last, case.out
    most = best
    if stopped:
        opened = rows.price(tape.open[b])
        if opened != case.price_out:  # it did not end at that open
            if moved(opened) > best:
                best, best_at = moved(opened), case.out
            most = max(best, moved(rows.price(good[b])))
    one = case.distance
    return (
        Extreme(best / one, most / one, best_at if most == best else None),
        Extreme(worst / one, worst / one, worst_at),
    )


def near_stop(case: Case, rows: Rows) -> str:
    """Whether the price went 0.75R or more against the trade."""
    tape, _, worst = rows.tape, *extremes(case, rows)
    level, rounding = NEAR_STOP * case.distance, NEAR_STOP * case.distance_rounding
    if worst.most is not None:
        return _touched(-worst.most * case.distance, level, rounding, False)
    # A candle is missing. Those that are there, and the exit, can still show it.
    a, b = tape.index(case.entry), tape.index(case.out)
    prices = tape.low if case.side > 0 else tape.high
    seen = [rows.price(prices[k]) for k in range(a, b) if tape.held(k)]
    against = max(case.side * (case.price_in - p) for p in (*seen, case.price_out))
    return _touched(against, level, rounding, True)


def _touched(moved: Decimal, level: Decimal, rounding: Decimal, gap: bool) -> str:
    """The level is known to within ``rounding``. A touch inside that is unknown."""
    if moved >= level + rounding:
        return YES
    return UNKNOWN if gap or moved > level - rounding else NO


def rebound(case: Case, rows: Rows) -> str | None:
    """After a stop: whether one of the next 96 candles reached entry price plus 1R (a
    buy) or less 1R (a sell). The stop candle is left out. None: not stopped."""
    if case.why != STOP:
        return None
    tape, best, gap = rows.tape, None, False
    prices = tape.high if case.side > 0 else tape.low
    first = tape.index(case.out) + 1
    for k in range(first, first + REBOUND_CANDLES):
        if not tape.held(k):  # also every candle from 2025 on: none is ever loaded
            gap = True
            continue
        moved = case.side * (rows.price(prices[k]) - case.price_in)
        best = moved if best is None else max(best, moved)
    if best is None:
        return UNKNOWN
    return _touched(best, case.distance, case.distance_rounding, gap)


# ---- one trade, whole ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Measured:
    case: Case
    candles_missing: int
    payment_missing: bool
    clocks: Mapping[str, Clocked]
    best_price: Extreme
    worst_price: Extreme
    near_stop: str
    rebound: str | None

    @property
    def end(self) -> Decimal:
        return self.case.end


def measure(case: Case, rows: Rows) -> Measured:
    if case.out < case.entry or (case.out - case.entry) % QUARTER:
        raise ReadOnlyError(f"BAD_TRADE: {case.coin}, row {case.row}")
    if case.risk <= 0 or case.quantity <= 0:
        raise ReadOnlyError(f"BAD_TRADE: no risk or quantity in row {case.row}")
    missing = sum(not rows.held(at) for at in range(case.entry, case.out, QUARTER))
    hole = rows.hole(case.entry, case.out)
    marks = marks_of(case, rows)
    best, worst = extremes(case, rows)
    return Measured(
        case,
        missing,
        hole,
        {clock: clocked(case, marks, clock, hole or missing > 0) for clock in CLOCKS},
        best,
        worst,
        near_stop(case, rows),
        rebound(case, rows),
    )


# ---- money --------------------------------------------------------------------------------------------


def won(trades: Iterable[Measured]) -> Decimal:
    return sum((t.end for t in trades if t.end > 0), ZERO)


def lost(trades: Iterable[Measured]) -> Decimal:
    return -sum((t.end for t in trades if t.end < 0), ZERO)


def largest_winners(trades: Sequence[Measured]) -> list[Measured]:
    """The ten largest by End, ties by the trade's row number. Fewer if fewer won."""
    winners = [t for t in trades if t.end > 0]
    return sorted(winners, key=lambda t: (-t.end, t.case.row))[:TOP]


Fits = Callable[[Measured], str]  # yes, no or unknown


@dataclass(frozen=True)
class Share:
    """A part of a money base: for certain, and with all that could still fit."""

    base: Decimal
    certain: Decimal
    possible: Decimal

    @property
    def lower(self) -> Decimal | None:
        return self.certain / self.base if self.base else None

    @property
    def upper(self) -> Decimal | None:
        return self.possible / self.base if self.base else None


def share(
    trades: Sequence[Measured],
    fits: Fits,
    money: Callable[[Iterable[Measured]], Decimal],
    base: Decimal,
) -> Share:
    said = [(t, fits(t)) for t in trades]
    return Share(
        base,
        money(t for t, one in said if one == YES),
        money(t for t, one in said if one != NO),
    )


def of_kinds(clock: str, *kinds: str) -> Fits:
    wanted = frozenset(kinds)

    def fits(t: Measured) -> str:
        left = t.clocks[clock].could_be
        if left <= wanted:
            return YES
        return UNKNOWN if left & wanted else NO

    return fits


# ---- the four lines ----------------------------------------------------------------------------------------


MET, FAILED, UNRESOLVED = "met", "failed", "unresolved"
AT_LEAST, LESS_THAN, MORE_THAN = "at least", "less than", "more than"
PROTECT, WIDER, EARLIER, ENTRY = (
    "Protect an observed profit",
    "Wider or later stop",
    "Earlier exit from quiet trades",
    "Look at the entry",
)


@dataclass(frozen=True)
class Condition:
    what: str
    sign: str
    limit: Decimal
    found: Share

    @property
    def state(self) -> str:
        """Met or failed only for certain. Money is compared, not a rounded share."""
        if not self.found.base:
            return UNRESOLVED  # a base of zero is not enough information
        level = self.limit * self.found.base
        low, high = self.found.certain, self.found.possible
        if self.sign == AT_LEAST:
            met, failed = low >= level, high < level
        elif self.sign == MORE_THAN:
            met, failed = low > level, high <= level
        else:
            met, failed = high < level, low >= level
        return MET if met else FAILED if failed else UNRESOLVED


def conditions(trades: Sequence[Measured], clock: str) -> dict[str, list[Condition]]:
    """Section 6, for one account, one entry list and one clock."""
    losing, winning = lost(trades), won(trades)
    stopped = [t for t in trades if t.case.why == STOP]

    def dip(t: Measured) -> str:
        return t.clocks[clock].dip.state

    def quiet(t: Measured) -> str:
        return t.clocks[clock].snapshot

    return {
        PROTECT: [
            Condition(
                "lost money of P5 losers ÷ L",
                AT_LEAST,
                D("0.25"),
                share(trades, of_kinds(clock, P5), lost, losing),
            ),
            Condition(
                "won money of winners with a dip ÷ W",
                LESS_THAN,
                D("0.50"),
                share(trades, dip, won, winning),
            ),
        ],
        WIDER: [
            Condition(
                "lost money of stopped losers with a rebound ÷ S",
                AT_LEAST,
                D("0.25"),
                share(stopped, lambda t: t.rebound or NO, lost, lost(stopped)),
            )
        ],
        EARLIER: [
            Condition(
                "lost money of P3 losers ÷ L",
                AT_LEAST,
                D("0.15"),
                share(trades, of_kinds(clock, P3), lost, losing),
            ),
            Condition(
                "won money of the snapshot's later winners ÷ W",
                LESS_THAN,
                D("0.25"),
                share(trades, quiet, won, winning),
            ),
        ],
        ENTRY: [
            Condition(
                "lost money of P2 and P4 losers together ÷ L",
                MORE_THAN,
                D("0.50"),
                share(trades, of_kinds(clock, P2, P4), lost, losing),
            )
        ],
    }


def together(states: Iterable[str]) -> str:
    """One condition failed for certain blocks. All met for certain: met."""
    found = list(states)
    if FAILED in found:
        return FAILED
    return MET if found and all(one == MET for one in found) else UNRESOLVED


ADVANCES, BLOCKED = "worth a later text", "does not advance"
OPEN_LINE = "does not advance: unresolved, not failed"
NO_ACCOUNT = "does not advance: a deciding account is not available"
NOTHING_HOLDS = (
    "No proposed direction met both accounts' exploratory requirements on the available"
    " observations. No change is advanced by this study. This does not establish that the"
    " losses were unavoidable or necessary for the wins."
)


def directions(
    deciding: Sequence[Mapping[str, Sequence[Condition]] | None],
) -> dict[str, str]:
    """``deciding``: the conditions of the two deciding accounts; None: not available."""
    found = {}
    for name in (PROTECT, WIDER, EARLIER, ENTRY):
        if None in deciding or len(deciding) != 2:
            found[name] = NO_ACCOUNT
            continue
        said = together(c.state for one in deciding if one for c in one[name])
        found[name] = {MET: ADVANCES, FAILED: BLOCKED, UNRESOLVED: OPEN_LINE}[said]
    return found


# ---- the hours of the day ---------------------------------------------------------------------------------------


SIGNAL_HOURS = (0, 4, 8, 12, 16, 20)
BLOCKS = {0: "first", 4: "first", 8: "second", 12: "second", 16: "third", 20: "third"}


def hour_parts(trades: Sequence[Measured]) -> dict[str, list[Measured]]:
    """The three splits by the close of the signal candle, and no other."""
    parts: dict[str, list[Measured]] = {
        **{f"{hour:02d}:00 UTC": [] for hour in SIGNAL_HOURS},
        "inside his hours": [],
        "outside his hours": [],
        **{f"{name} block": [] for name in ("first", "second", "third")},
    }
    for t in trades:
        hour, rest = divmod(t.case.signal % DAY_MS, HOUR_MS)
        if rest or hour not in BLOCKS:
            raise ReadOnlyError(f"NOT_A_4H_SIGNAL: row {t.case.row}")
        inside = in_owner_hours(t.case.signal)
        parts[f"{hour:02d}:00 UTC"].append(t)
        parts["inside his hours" if inside else "outside his hours"].append(t)
        parts[f"{BLOCKS[hour]} block"].append(t)
    return parts


def in_r(trades: Sequence[Measured]) -> dict[str, Any]:
    total = sum((t.end / t.case.risk for t in trades), ZERO)
    return {
        "trades": len(trades),
        "sum_r": total,
        "average_r": total / len(trades) if trades else None,
    }


def figures(trades: Sequence[Measured], top: Iterable[Measured]) -> dict[str, Any]:
    """Trades of one kind or part, with their lost and won money, and how many of the
    ten largest winners are among them."""
    rows = {t.case.row for t in top}
    return {
        "trades": len(trades),
        "lost_trades": sum(t.end < 0 for t in trades),
        "lost": lost(trades),
        "won_trades": sum(t.end > 0 for t in trades),
        "won": won(trades),
        "flat_trades": sum(t.end == 0 for t in trades),
        "of_the_ten_largest": sum(t.case.row in rows for t in trades),
    }
