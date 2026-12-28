"""`all-weather-plan-v2`, steps 3 and 4 with addition 1: one table on the old years, and
the rule that chooses.

Seven design coins, 2020-07 to 2024-12, data already seen, no counted trial. Every unit
of the library that is not on 15m, at its default hold, in the hand view (``broad_hand``)
and beside it in the all-hours view with the old sizing, in three forms: as it is, with
no new trades while BTC is falling, and with trend and volume. Then `BOOK DOWN` with its
two controls, the three leads of the paper record, the choice, and trend and volume
apart. Rows from 2025 on and check coins are refused.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research.broad_data import DAY_MS, SCREEN, STEP, Market
from trading_platform_api.research.broad_extra import (
    RULES_FILE,
    SOURCES,
    Extras,
    Folder,
    load_all,
    read_rules,
)
from trading_platform_api.research.broad_files import DESIGN_COINS, stamp
from trading_platform_api.research.broad_files import REPORT as FILES_REPORT
from trading_platform_api.research.broad_files import STUDY as BROAD
from trading_platform_api.research.broad_hand import (
    BOOK,
    LEFT_OUT,
    BMark,
    Found,
    HandTrade,
    HandView,
    Member,
    b_marks,
    column_of,
)
from trading_platform_api.research.broad_library import (
    HOLDS,
    LONG,
    SHORT,
    TIMEFRAMES,
    Enter,
    Signal,
)
from trading_platform_api.research.broad_market import Baseline
from trading_platform_api.research.broad_study import _groups_of
from trading_platform_api.research.broad_table import (
    END_DAY,
    FIRST_DAY,
    Bench,
    _show,
    daily,
    drawdown,
    market_types,
    score,
    series,
)
from trading_platform_api.research.broad_times import year
from trading_platform_api.research.broad_trades import (
    STRESS,
    Column,
    Minimums,
    Said,
    Tools,
    Trade,
    _closes,
    cell,
    counts_from,
    hold,
    listen,
)
from trading_platform_api.research.long_run import low_priority, write_whole
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)

D = Decimal
STUDY, REPORT = "all-weather-plan-v2", "hand-report"
AS_IS, NOT_FALLING, WITH_B = "as it is", "no new trades while BTC is falling", "with B"
FORMS = (AS_IS, NOT_FALLING, WITH_B)  # the simplest first: the order of the choice
FALLING, FLAT, RISING = "down", "sideways", "up"
TYPES = {FALLING: "BTC falling", FLAT: "BTC flat", RISING: "BTC rising"}
YEARS = (2021, 2022, 2023, 2024)
LEAST_DAYS, MOST_UNITS = 10, 3
# Their rules have used a read of 2025-2026 (answer 2 of issuecomment-8141490245).
READ_BEFORE = frozenset({("L3", "4h"), ("L4", "4h"), ("M6", "4h")})
HOLDS_B = "C1"  # contains trend and volume already
PAIRS = frozenset({"M1", "M2"})
DOWN_FAMILIES = "TBP"
FOUR_WAY = ("B1", "T5", "L4")
ALL_HOURS, HAND = "all hours, old sizing", "hand view"

ANSWERS = (
    "1. All 90 library units not on 15m are shown; the 70 ordinary ones can be chosen,"
    " the 17 'comparison' units and the 3 controls cannot.",
    "2. L3, L4 and M6 on 4h are shown and not chosen: their rules have already used a"
    " read of 2025-2026.",
    "3. 'Fails only with BTC falling': as it is, the unit meets every other condition,"
    " the total and each year included. The form without new trades while BTC is falling"
    " must then meet them all itself.",
    "4. The year is that of the day a result is booked. The market type is the one at"
    " the signal, for the whole trade.",
    "5. The 0.5% of a stop-out is the price distance alone; costs come on top.",
    "6. In a group or a book every trade risks 0.5% of the whole book, with one 2% limit"
    " a side shared by all members. Equal shares means equal risk per trade.",
    "7. CHANGED: the entry value of all open positions, buys and sells added up, is at"
    " most 100% of the starting book. A signal beyond it is skipped with its own reason;"
    " no trade is shrunk. The largest total position is shown.",
    "8. The quantity is rounded down to the coin's step; under the minimum order value"
    " or quantity the trade is skipped. Results use the rounded size.",
    "9. Signals of one moment: members in the listed order, then coins in the study's"
    " order.",
    "10. M1 and M2: the pair's stop is acted on only inside his hours; hit outside them,"
    " both legs close at the first open inside. The pair counts on the side of its first"
    " coin and is skipped if either leg is too small.",
    "11. M3 is entered at 03:15 UTC like the 1D signals. The stop distance uses the ATR"
    " at the signal.",
    "12. CHANGED: 'short while falling' is the book's members without their signals: each"
    " sells every coin at each of its candle closes while BTC is falling, with the same"
    " holds and sizes. For step 6 BOOK DOWN must be above zero after costs and above this"
    " control in both views. The control's trades are shown by coin.",
    "13. M6 on 1h and 4h get the form with trend and volume. Pairs, weekly and fixed-time"
    " units get none.",
    "14. Only C1 is marked as containing the condition already, and gets no such form.",
    "15. The four-way table uses the confirmation study's own unfiltered trades with its"
    " old sizing, every hold, both sides, and its own run on signals inside his hours.",
)
READINGS = (
    "The signal's close and the entry lie between 03:00 and 17:00 UTC, so the last 1h or"
    " 4h signal is the one at 16:00.",
    "An exit due outside his hours is done at the next 03:00 UTC open.",
    "The 10 days with a signal count signals inside his hours, skipped ones too.",
    "The 2% limit allows exactly 2.0%: four full-size trades a side.",
    "The score uses the day-by-day booking. T1 keeps its own stop. Nothing is compounded.",
    "The form with trend and volume can rescue a unit that failed for any reason, and"
    " must then meet every condition of step 4 itself. A market type in which the unit as"
    " it is has 10 days with a signal counts as failed if that form has fewer.",
    "A signal before EMA200 has its 200 candles counts as without trend and volume; in"
    " the four-way table trend is then 'no'.",
    "A signal that a form leaves out is dropped before the one-trade-per-coin rule and"
    " before the limits.",
    "If a signal is beyond both limits, the 2% limit is named.",
)


# ---- the pool ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class PoolUnit:
    signal: Signal
    timeframe: str

    @property
    def name(self) -> str:
        return f"{self.signal.code} {self.timeframe}"

    @property
    def kind(self) -> str:
        if self.signal.control:
            return "control"
        return "comparison" if self.timeframe in self.signal.comparison else "ordinary"

    @property
    def not_choosable(self) -> str | None:
        if self.kind != "ordinary":
            return self.kind
        if (self.signal.code, self.timeframe) in READ_BEFORE:
            return "its rule has used a read of 2025-2026"
        return None

    @property
    def b_form(self) -> str:
        if self.signal.code == HOLDS_B:
            return "already contains it"
        single = self.timeframe in STEP and self.signal.code not in PAIRS
        return "yes" if single else "none"

    def member(self, said: Said) -> Member:
        column = column_of(self.signal, self.timeframe)
        return Member(self.name, self.signal, self.timeframe, column, said)


def pool(signals: Iterable[Signal] = library.LIBRARY) -> list[PoolUnit]:
    return [
        PoolUnit(signal, timeframe)
        for signal in signals
        for timeframe in signal.timeframes
        if timeframe != "15m"
    ]


def pool_lines(units: Sequence[PoolUnit]) -> list[str]:
    counts = {
        kind: sum(one.kind == kind for one in units)
        for kind in ("ordinary", "comparison", "control")
    }
    choosable = sum(one.not_choosable is None for one in units)
    lines = [
        f"Pool: {len(units)} units not on 15m: {counts['ordinary']} ordinary,"
        f" {counts['comparison']} comparison, {counts['control']} controls."
        f" {choosable} can be chosen.",
    ]
    for one in units:
        hours = column_of(one.signal, one.timeframe).hours
        note = one.not_choosable
        lines.append(
            f"{one.name}: {one.signal.name}; hold {hours}h; {one.kind}"
            + (f"; not choosable: {note}" if note and note != one.kind else "")
            + f"; form with trend and volume: {one.b_form}"
        )
    return lines


# ---- figures -------------------------------------------------------------------------------------


@dataclass
class Row:
    """One row of the table: a unit or a book, in one form and one view."""

    name: str
    kind: str
    form: str
    view: str
    total: Decimal
    figures: dict[str, Any]
    years: dict[int, Decimal] = field(default_factory=dict)
    types: dict[str, Decimal] = field(default_factory=dict)
    type_days: dict[str, int] = field(default_factory=dict)
    by: list[dict[str, Any]] = field(default_factory=list)


class Study:
    """Collects the rows and the lists that can be recounted."""

    def __init__(
        self,
        market: Market,
        minimums: Mapping[str, Minimums],
        say: Callable[[str], None],
    ) -> None:
        self.market, self.say = market, say
        self.tools, self.baseline = Tools(market, minimums), Baseline(market)
        self.view = HandView(self.tools, self.baseline)
        self.types = market_types(market)
        self.marks: dict[str, dict[tuple[str, int, int], BMark]] = {}
        self.rows: list[Row] = []
        self.trades, self.signals, self.days = _Lines(), _Lines(), _Lines()

    def type_at(self, now: int) -> tuple[str, str]:
        """The market type of the last complete day before the signal."""
        return self.types.get(now // DAY_MS - 1, ("not known", "not known"))

    def mark(self, timeframe: str, now: int, enter: Enter) -> BMark | None:
        if timeframe not in STEP:
            return None
        if timeframe not in self.marks:
            self.marks[timeframe] = b_marks(self.market, timeframe)
        return self.marks[timeframe][enter.coin, now, enter.side]

    def allows(self, form: str, timeframe: str, now: int, enter: Enter) -> bool:
        if form == NOT_FALLING:
            return self.type_at(now)[0] != FALLING
        if form == WITH_B:
            mark = self.mark(timeframe, now, enter)
            return mark is not None and mark.b
        return True

    # ---- the hand view --------------------------------------------------------------------------

    def hand(
        self,
        name: str,
        kind: str,
        form: str,
        members: Sequence[Member],
        rule: Callable[[Member, int, Enter], bool] | None = None,
    ) -> Row:
        def allow(member: Member, now: int, enter: Enter) -> bool:
            if rule is not None and not rule(member, now, enter):
                return False
            return self.allows(form, member.timeframe, now, enter)

        found = self.view.run(members, allow)
        row = self._hand_row(name, kind, form, found)
        self.rows.append(row)
        same = {"row": name, "form": form, "view": HAND}
        for one in found.outcomes:
            if one.what != LEFT_OUT:
                self._signal_line(
                    same, one.member, members, one.now, one.enter, one.what
                )
        for t in found.trades:
            self._trade_line(same, t)
        for stress, label in ((STRESS, "1.5x"), (D(1), "1x")):
            for day, value in sorted(found.days(stress).items()):
                self.days.add(
                    same
                    | {
                        "costs": label,
                        "day": stamp(day * DAY_MS)[:10],
                        "usdt": _show(value, 9),
                    }
                )
        return row

    def _hand_row(self, name: str, kind: str, form: str, found: Found) -> Row:
        days, light = found.days(STRESS), found.days(D(1))
        years: dict[int, Decimal] = dict.fromkeys(range(2020, 2025), D(0))
        for day, value in days.items():
            years[year(day * DAY_MS)] += value
        type_days: dict[str, set[int]] = {one: set() for one in TYPES}
        for one in found.heard:
            type_days.setdefault(self.type_at(one.now)[0], set()).add(one.now // DAY_MS)
        reasons: dict[str, int] = defaultdict(int)
        for one in found.skipped:
            reasons[one.what] += 1
        trades = found.trades
        nets = [t.net() for t in trades]
        total = sum(nets, D(0))
        row = Row(name, kind, form, HAND, total, {}, years)
        row.type_days = {one: len(seen) for one, seen in type_days.items()}
        row.types = {
            one: sum((t.net() for t in trades if self.type_at(t.now)[0] == one), D(0))
            for one in TYPES
        }
        row.figures = {
            "signals": sum(one.what != LEFT_OUT for one in found.outcomes),
            "signals_in_his_hours": len(found.heard),
            "days_with_a_signal": len({one.now // DAY_MS for one in found.heard}),
            "trades": len(trades),
            "win_rate_1x": _show(
                D(sum(t.net(D(1)) > 0 for t in trades)) / len(trades), 4
            )
            if trades
            else None,
            "before_costs": _show(sum((t.gross for t in trades), D(0)), 3),
            "after_costs_1x": _show(sum(light.values(), D(0)), 3),
            "after_costs_1_5x": _show(total, 3),
            "above_the_market": _show(
                sum((t.gross - t.market for t in trades), D(0)), 3
            ),
            "score_1_5x": _show(score(series(days, FIRST_DAY, END_DAY)), 3),
            "largest_fall_1_5x": _show(_fall(days), 3),
            "largest_position": _show(found.largest_position, 2),
            "largest_risk_on_a_side": _show(found.largest_side_risk, 2),
            "skipped": dict(sorted(reasons.items())),
        }
        groups: list[tuple[str, Callable[[HandTrade], bool], Decimal | None]] = [
            (f"year {y}", lambda t, y=y: year(t.entry) == y, years[y])  # type: ignore[misc]
            for y in years
        ]
        groups += [
            (f"coin {coin}", lambda t, coin=coin: t.coin == coin, None)  # type: ignore[misc]
            for coin in self.market.coins
        ]
        for place, names in (
            (0, (*TYPES, "not known")),
            (1, ("wild", "calm", "not known")),
        ):
            groups += [
                (
                    f"{'BTC' if place == 0 else 'market'} {one}",
                    lambda t, one=one, place=place: self.type_at(t.now)[place] == one,  # type: ignore[misc]
                    None,
                )
                for one in names
            ]
        for by, belongs, booked in groups:
            part = [t for t in trades if belongs(t)]
            value = sum((t.net() for t in part), D(0)) if booked is None else booked
            row.by.append(
                {
                    "by": by,
                    "trades": len(part),
                    "after_costs_1_5x": _show(value, 3),
                    "days_with_a_signal": row.type_days.get(by[4:], None)
                    if by.startswith("BTC ")
                    else None,
                }
            )
        return row

    # ---- the all-hours view with the old sizing ------------------------------------------------

    def old(
        self,
        name: str,
        kind: str,
        form: str,
        members: Sequence[Member],
        rule: Callable[[Member, int, Enter], bool] | None = None,
        *,
        keep: bool = False,
    ) -> Row:
        """Equal shares of the members, one seventh a coin, per 1,000 of the book."""
        trades: list[Trade] = []
        places = self.tools.slots * len(members)
        for member in members:
            bench = Bench(
                self.tools, member.signal, member.timeframe, member.said, self.baseline
            )
            enters = member.said.enters
            chosen = [
                place
                for place, (now, enter) in enumerate(enters)
                if (rule is None or rule(member, now, enter))
                and self.allows(form, member.timeframe, now, enter)
            ]
            make = bench.maker(member.column, True)
            made, _, _ = cell(
                Said([enters[place] for place in chosen], member.said.leaves),
                lambda place, make=make, chosen=chosen: make(chosen[place]),  # type: ignore[misc]
            )
            trades += made
            if keep:
                same = {"row": name, "form": form, "view": ALL_HOURS}
                for t in made:
                    self._old_line(same, member, t, places)
        per = BOOK / places
        total = sum((t.net_stress for t in trades), D(0)) * per
        row = Row(name, kind, form, ALL_HOURS, total, {})
        for y in range(2020, 2025):
            row.years[y] = per * sum(
                (t.net_stress for t in trades if year(t.entry) == y), D(0)
            )
        for one in TYPES:
            row.types[one] = per * sum(
                (t.net_stress for t in trades if self.type_at(t.now)[0] == one), D(0)
            )
        row.figures = {
            "trades": len(trades),
            "win_rate_1x": _show(D(sum(t.net_1x > 0 for t in trades)) / len(trades), 4)
            if trades
            else None,
            "before_costs": _show(per * sum((t.gross for t in trades), D(0)), 3),
            "after_costs_1x": _show(per * sum((t.net_1x for t in trades), D(0)), 3),
            "after_costs_1_5x": _show(total, 3),
            "above_the_market": _show(
                per * sum((t.gross - t.market for t in trades), D(0)), 3
            ),
            "score_1_5x": _show(
                score(series(daily(trades, places), FIRST_DAY, END_DAY)), 3
            ),
            "largest_fall_1_5x": _show(drawdown(trades, STRESS, places) * BOOK, 3),
        }
        groups = [(f"year {y}", row.years[y]) for y in row.years]
        groups += [(f"BTC {one}", value) for one, value in row.types.items()]
        row.by = [{"by": by, "after_costs_1_5x": _show(v, 3)} for by, v in groups]
        for by, wanted in (
            *((f"coin {coin}", coin) for coin in self.market.coins),
            *((f"market {one}", one) for one in ("wild", "calm", "not known")),
        ):
            part = [
                t
                for t in trades
                if wanted == (t.coin if by[0] == "c" else self.type_at(t.now)[1])
            ]
            value = per * sum((t.net_stress for t in part), D(0))
            row.by.append(
                {"by": by, "trades": len(part), "after_costs_1_5x": _show(value, 3)}
            )
        self.rows.append(row)
        return row

    def both(
        self,
        name: str,
        kind: str,
        form: str,
        members: Sequence[Member],
        rule: Callable[[Member, int, Enter], bool] | None = None,
        *,
        keep: bool = False,
    ) -> tuple[Row, Row]:
        return (
            self.hand(name, kind, form, members, rule),
            self.old(name, kind, form, members, rule, keep=keep),
        )

    # ---- lists ----------------------------------------------------------------------------------

    def _signal_line(
        self,
        same: Mapping[str, Any],
        name: str,
        members: Sequence[Member],
        now: int,
        enter: Enter,
        what: str,
    ) -> None:
        member = next(one for one in members if one.name == name)
        self.signals.add(
            {
                **same,
                "member": name,
                "coin": enter.coin,
                "side": enter.side,
                "hedge": enter.hedge or "",
                "signal_time": stamp(now),
                "btc": self.type_at(now)[0],
                **self._mark_cells(member.timeframe, now, enter),
                "what": what,
            }
        )

    def _mark_cells(self, timeframe: str, now: int, enter: Enter) -> dict[str, Any]:
        mark = None if enter.hedge else self.mark(timeframe, now, enter)
        if mark is None:
            return {"trend": "", "volume": "", "B": ""}
        return {"trend": int(mark.trend), "volume": int(mark.volume), "B": int(mark.b)}

    def _trade_line(self, same: Mapping[str, Any], t: HandTrade) -> None:
        first, last = t.legs[0], t.legs[-1]
        pair = len(t.legs) > 1
        self.trades.add(
            {
                **same,
                "member": t.member,
                "coin": t.coin,
                "side": t.side,
                "hedge": last.coin if pair else "",
                "signal_time": stamp(t.now),
                "btc": self.type_at(t.now)[0],
                "market": self.type_at(t.now)[1],
                "entry_time": stamp(t.entry),
                "exit_due": stamp(t.due),
                "exit_time": stamp(t.out),
                "exit": t.why,
                "quantity": str(first.quantity),
                "price_in": str(first.price_in),
                "price_out": _show(first.price_out, 9),
                "hedge_quantity": str(last.quantity) if pair else "",
                "hedge_price_in": str(last.price_in) if pair else "",
                "hedge_price_out": _show(last.price_out, 9) if pair else "",
                "size": _show(t.size, 6),
                "risk": _show(t.risk, 6),
                "before_costs": _show(t.gross, 9),
                "cost_1x": _show(t.cost_in + t.cost_out, 9),
                "funding": _show(t.funding, 9),
                "after_costs_1x": _show(t.net(D(1)), 9),
                "after_costs_1_5x": _show(t.net(), 9),
                "market_gave": _show(t.market, 9),
            }
        )

    def _old_line(
        self, same: Mapping[str, Any], member: Member, t: Trade, places: int
    ) -> None:
        per = BOOK / places
        self.trades.add(
            {
                **same,
                "member": member.name,
                "coin": t.coin,
                "side": t.side,
                "signal_time": stamp(t.now),
                "btc": self.type_at(t.now)[0],
                "market": self.type_at(t.now)[1],
                "entry_time": stamp(t.entry),
                "exit_time": stamp(t.out),
                "exit": t.why,
                "size": _show(per, 6),
                "risk": _show(per * t.risk, 6),
                "before_costs": _show(per * t.gross, 9),
                "cost_1x": _show(per * (t.cost_in + t.cost_out), 9),
                "funding": _show(per * t.funding, 9),
                "after_costs_1x": _show(per * t.net_1x, 9),
                "after_costs_1_5x": _show(per * t.net_stress, 9),
                "market_gave": _show(per * t.market, 9),
            }
        )


def _fall(days: Mapping[int, Decimal]) -> Decimal:
    value = peak = deepest = D(0)
    for day in sorted(days):
        value += days[day]
        peak = max(peak, value)
        deepest = max(deepest, peak - value)
    return deepest


class _Lines:
    """A csv kept packed, since it can hold a million lines."""

    AT_ONCE = 5_000

    def __init__(self) -> None:
        self.raw, self.count = io.BytesIO(), 0
        self.columns: list[str] = []
        self.waiting: list[Mapping[str, Any]] = []

    def add(self, line: Mapping[str, Any]) -> None:
        # The hand view's own line comes first and has every column.
        self.columns = self.columns or list(line)
        self.waiting.append(line)
        self.count += 1
        if len(self.waiting) >= self.AT_ONCE:
            self._pack()

    def _pack(self) -> None:
        text = io.StringIO(newline="")
        table = csv.DictWriter(text, self.columns, lineterminator="\n")
        if not self.raw.tell():
            table.writeheader()
        table.writerows(self.waiting)
        self.waiting = []
        # Packed parts one after another are one packed file.
        self.raw.write(gzip.compress(text.getvalue().encode(), 6, mtime=0))

    def data(self) -> bytes:
        if self.waiting or not self.raw.tell():
            self._pack()
        return self.raw.getvalue()


# ---- step 4: the choosing rule ----------------------------------------------------------------------


def failures(row: Row, before: Row | None = None) -> list[str]:
    """Every condition of step 4 that a unit's hand view fails. ``before``: the unit as
    it is, whose requirements a filter may not remove."""
    found = [] if row.total > 0 else ["not above zero in total"]
    found += [f"not above zero in {y}" for y in YEARS if row.years[y] <= 0]
    for one, name in TYPES.items():
        enough = row.type_days[one] >= LEAST_DAYS
        if before is not None and before.type_days[one] >= LEAST_DAYS and not enough:
            found.append(f"{name}: under {LEAST_DAYS} days with a signal are left")
        elif enough and row.types[one] <= 0:
            found.append(f"not above zero with {name}")
    return found


ONLY_FALLING = [f"not above zero with {TYPES[FALLING]}"]


def qualify(forms: Mapping[str, Row]) -> tuple[str | None, dict[str, list[str]]]:
    """The simplest form that qualifies, and what each form fails."""
    failed = {AS_IS: failures(forms[AS_IS])}
    if not failed[AS_IS]:
        return AS_IS, failed
    if failed[AS_IS] == ONLY_FALLING:
        failed[NOT_FALLING] = failures(forms[NOT_FALLING])
        if not failed[NOT_FALLING]:
            return NOT_FALLING, failed
    if WITH_B in forms:
        failed[WITH_B] = failures(forms[WITH_B], forms[AS_IS])
        if not failed[WITH_B]:
            return WITH_B, failed
    return None, failed


def choose(
    units: Sequence[tuple[PoolUnit, Mapping[str, Row]]],
) -> list[dict[str, Any]]:
    """Ranked by the weakest year, at most three, one from a family. Never filled up."""
    judged = []
    for place, (one, forms) in enumerate(units):
        form, failed = qualify(forms)
        weakest = min(forms[form].years[y] for y in YEARS) if form else None
        judged.append((one, forms, form, failed, weakest, place))
    judged.sort(key=lambda j: (j[4] is None, -(j[4] or D(0)), j[5]))
    chosen: list[PoolUnit] = []
    report = []
    for one, _, form, failed, weakest, _ in judged:
        why = one.not_choosable
        if form is None:
            why = why or "does not qualify"
        elif why is None and any(
            one.signal.code[0] == c.signal.code[0] for c in chosen
        ):
            why = "a unit of this family is chosen"
        elif why is None and len(chosen) == MOST_UNITS:
            why = "three are chosen"
        if why is None:
            chosen.append(one)
        report.append(
            {
                "unit": one.name,
                "kind": one.kind,
                "qualifies_in_form": form,
                "weakest_year": _show(weakest, 3),
                "chosen": why is None,
                "why_not": why,
                "fails": failed,
            }
        )
    return report


# ---- BOOK DOWN and its controls ------------------------------------------------------------------------


def down_units(units: Sequence[PoolUnit]) -> list[PoolUnit]:
    return [
        one
        for one in units
        if one.signal.code[0] in DOWN_FAMILIES
        and one.timeframe in ("4h", "1d")
        and one.kind == "ordinary"
    ]


def without_signals(study: Study, one: PoolUnit) -> Said:
    """A sell on every coin at each of the unit's candle closes, once the coin counts
    for the unit. The falling condition is asked later, like for the book."""
    counts = counts_from(study.market, one.signal, one.timeframe)
    said = Said()
    for now, candles in _closes(study.market, one.timeframe):
        for coin in study.market.coins:
            if coin in candles and now >= counts[coin]:
                said.enters.append((now, Enter(coin, SHORT)))
    return said


def book_down(
    study: Study, units: Sequence[PoolUnit], heard: Mapping[str, Said]
) -> dict[str, Any]:
    def falling(member: Member, now: int, enter: Enter) -> bool:
        return enter.side == SHORT and study.type_at(now)[0] == FALLING

    def sells(member: Member, now: int, enter: Enter) -> bool:
        return enter.side == SHORT

    chosen = down_units(units)
    members = [one.member(heard[one.name]) for one in chosen]
    silent = [one.member(without_signals(study, one)) for one in chosen]
    found = {}
    for name, who, rule in (
        ("BOOK DOWN", members, falling),
        ("control: short while falling", silent, falling),
        ("control: BOOK DOWN without the falling condition", members, sells),
    ):
        found[name] = study.both(name, "book", AS_IS, who, rule, keep=True)
        study.view.forget()
    views: dict[str, Any] = {}
    for place, view in enumerate((HAND, ALL_HOURS)):
        book = found["BOOK DOWN"][place].total
        control = found["control: short while falling"][place].total
        views[view] = {
            "book": _show(book, 3),
            "short_while_falling": _show(control, 3),
            "above_zero": book > 0,
            "above_the_control": book > control,
        }
    held = all(v["above_zero"] and v["above_the_control"] for v in views.values())
    profile = []
    for timeframe in ("4h", "1d"):
        group = [m for m in members if m.timeframe == timeframe]
        for hours in HOLDS[timeframe]:
            sized = [
                Member(m.name, m.signal, m.timeframe, hold(hours), m.said)
                for m in group
            ]
            row = study.old(
                f"BOOK DOWN {timeframe} members, {hours}h", "hold profile", AS_IS, sized,
                falling,
            )  # fmt: skip
            profile.append(
                {
                    "timeframe": timeframe,
                    "hold": f"{hours}h",
                    "after_costs_1_5x": _show(row.total, 3),
                    "trades": row.figures["trades"],
                }
            )
    buys = {
        form: _show(
            study.old(
                "BOOK DOWN's members, buys", "description", form, members,
                lambda member, now, enter: enter.side == LONG,
            ).total,
            3,
        )
        for form in (AS_IS, NOT_FALLING)
    }  # fmt: skip
    return {
        "members": [one.name for one in chosen],
        "views": views,
        "step_6_condition_met": held,
        "hold_profile_of_the_sells_all_hours": profile,
        "buys_of_the_members_all_hours": buys,
    }


# ---- the three leads of the paper record -----------------------------------------------------------------


def leads(
    study: Study, heard: Mapping[str, Said], units: Sequence[PoolUnit]
) -> list[str]:
    by_name = {one.name: one for one in units}
    members = []
    for name, own in (("T1 4h", True), ("R2 1h", False), ("T3 4h", False)):
        one = by_name[name]
        column: Column = column_of(one.signal, one.timeframe, own_exit=own)
        members.append(
            Member(
                f"{name} {column.name}", one.signal, one.timeframe, column, heard[name]
            )
        )
    for member in members:
        study.both(f"lead: {member.name}", "lead", AS_IS, [member])
    study.both("leads as one group", "lead", AS_IS, members)
    study.both("leads as one group", "lead", NOT_FALLING, members)
    study.view.forget()
    return [member.name for member in members]


# ---- trend and volume apart (addition 1, section 6) -----------------------------------------------------


def four_way(study: Study, heard: Mapping[str, Said]) -> list[dict[str, Any]]:
    """The confirmation study's own unfiltered trades, divided four ways."""
    lines = []
    for code in FOUR_WAY:
        signal = next(one for one in library.LIBRARY if one.code == code)
        said = heard[f"{code} 4h"]
        bench = Bench(study.tools, signal, "4h", said, study.baseline)
        for column in bench.columns:
            for owner in (False, True):
                trades, _, _ = cell(said, bench.maker(column, True), owner_hours=owner)
                groups: dict[tuple[str, bool, bool], list[Trade]] = defaultdict(list)
                for t in trades:
                    mark = study.mark("4h", t.now, Enter(t.coin, t.side))
                    assert mark is not None
                    for by in ("whole", f"year {year(t.entry)}"):
                        groups[by, mark.trend, mark.volume].append(t)
                for by in ("whole", *(f"year {y}" for y in range(2020, 2025))):
                    for trend in (True, False):
                        for volume in (True, False):
                            part = groups[by, trend, volume]
                            total = sum((t.net_stress for t in part), D(0))
                            lines.append(
                                {
                                    "signal": code,
                                    "hold": column.name,
                                    "hours": "owner's hours" if owner else "all",
                                    "by": by,
                                    "trend": "yes" if trend else "no",
                                    "volume": "yes" if volume else "no",
                                    "trades": len(part),
                                    "per_trade_1_5x": _show(total / len(part), 9)
                                    if part
                                    else None,
                                }
                            )
    return lines


# ---- the run ------------------------------------------------------------------------------------------------


def require(folder: Path) -> None:
    library.require(folder)
    library.require(folder, library.SEALED_TEXTS)
    library.require(folder, library.HAND_TEXTS)


def run(
    market: Market,
    minimums: Mapping[str, Minimums],
    texts: Path = library.TEXTS_FOLDER,
    say: Callable[[str], None] = lambda text: None,
) -> tuple[Study, dict[str, Any]]:
    if market.limits != SCREEN or not set(market.coins) <= set(DESIGN_COINS):
        raise ReadOnlyError("NOT_THE_SCREEN: the old-years table uses the design coins")
    if not market.synthetic:
        require(texts)
        if tuple(market.coins) != DESIGN_COINS:
            raise ReadOnlyError("NOT_THE_SCREEN: all seven design coins are needed")
    units = pool()
    study = Study(market, minimums, say)
    unavailable = {
        one.name: ", ".join(name for name in one.signal.needs if name not in market.has)
        for one in units
    }
    unavailable = {name: lacks for name, lacks in unavailable.items() if lacks}
    if unavailable and not market.synthetic:
        # The choice is made over the whole pool or not at all.
        raise ReadOnlyError(f"POOL_NOT_WHOLE: no data for {', '.join(unavailable)}")
    needed = {one.name for one in down_units(units)}
    needed |= {"T1 4h", "R2 1h", "T3 4h", *(f"{code} 4h" for code in FOUR_WAY)}
    kept: dict[str, Said] = {}
    forms: dict[str, dict[str, Row]] = {}
    ready = [one for one in units if one.name not in unavailable]
    for timeframe in TIMEFRAMES:
        chosen = [one.signal for one in ready if one.timeframe == timeframe]
        for group in _groups_of(chosen, timeframe):
            heard = listen(market, group, timeframe)
            for signal in group:
                started = time.monotonic()
                one = PoolUnit(signal, timeframe)
                said = heard[signal.code]
                if one.name in needed:
                    kept[one.name] = said
                member = one.member(said)
                forms[one.name] = {}
                for form in FORMS:
                    if form == WITH_B and one.b_form != "yes":
                        continue
                    forms[one.name][form] = study.both(
                        one.name, one.kind, form, [member]
                    )[0]
                study.view.forget()
                say(f"{one.name}: {time.monotonic() - started:.0f} s")
        study.marks = {k: v for k, v in study.marks.items() if k == "4h"}
    choice = choose([(one, forms[one.name]) for one in ready])
    book = [one for one in choice if one["chosen"]]
    if book:
        by_name = {one.name: one for one in ready}
        form_of = {one["unit"]: one["qualifies_in_form"] for one in book}
        again = {
            timeframe: listen(
                market, [by_name[n].signal for n in form_of if n.endswith(f" {timeframe}")],
                timeframe,
            )
            for timeframe in {by_name[n].timeframe for n in form_of}
        }  # fmt: skip
        members = [
            by_name[n].member(again[by_name[n].timeframe][by_name[n].signal.code])
            for n in form_of
        ]
        study.both(
            "the chosen book", "chosen", AS_IS, members,
            lambda member, now, enter: study.allows(
                form_of[member.name], member.timeframe, now, enter
            ),
        )  # fmt: skip
        study.view.forget()
    say("the pool is done")
    down = book_down(study, ready, kept)
    say("BOOK DOWN is done")
    lead_names = leads(study, kept, ready)
    apart = four_way(study, kept)
    return study, {
        "pool": pool_lines(units),
        "pool_count": len(units),
        "unavailable": unavailable,
        "choice": choice,
        "chosen_book": [
            {"unit": one["unit"], "form": one["qualifies_in_form"]} for one in book
        ],
        "book_down": down,
        "leads": lead_names,
        "four_way": apart,
    }


# ---- the files --------------------------------------------------------------------------------------------------


def _csv(lines: Sequence[Mapping[str, Any]]) -> bytes:
    text = io.StringIO(newline="")
    columns = list(dict.fromkeys(name for line in lines for name in line))
    table = csv.DictWriter(text, columns, lineterminator="\n")
    table.writeheader()
    table.writerows(lines)
    return text.getvalue().encode()


def tables(study: Study, beside: Mapping[str, Any]) -> dict[str, bytes]:
    names = [
        {"row": r.name, "kind": r.kind, "form": r.form, "view": r.view}
        for r in study.rows
    ]
    rows = [
        same
        | {key: value for key, value in r.figures.items() if key != "skipped"}
        | {f"skipped: {why}": n for why, n in r.figures.get("skipped", {}).items()}
        for same, r in zip(names, study.rows, strict=True)
    ]
    splits = [
        same | one for same, r in zip(names, study.rows, strict=True) for one in r.by
    ]
    choice = [
        {key: value for key, value in one.items() if key != "fails"}
        | {f"fails, {form}": "; ".join(why) for form, why in one["fails"].items()}
        for one in beside["choice"]
    ]
    return {
        "hand-table.csv": _csv(rows),
        "hand-table-by.csv": _csv(splits),
        "hand-choice.csv": _csv(choice),
        "hand-four-way.csv": _csv(beside["four_way"]),
        "hand-trades.csv.gz": study.trades.data(),
        "hand-signals.csv.gz": study.signals.data(),
        "hand-days.csv.gz": study.days.data(),
    }


def _cell(value: Any) -> str:
    return "-" if value is None else str(value)


def _row_lines(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    lines = [
        "| Row | Form | View | Total | 2020 | 2021 | 2022 | 2023 | 2024 | BTC falling |"
        " flat | rising | Score | Largest fall | Trades | Largest position |",
        "|---|---|---|" + "---:|" * 13,
    ]
    for r in rows:
        figures = r["figures"]
        cells = [
            *(r["years"][str(y)] for y in range(2020, 2025)),
            *(r["types"][one] for one in TYPES),
            figures["score_1_5x"],
            figures["largest_fall_1_5x"],
            f"{figures['trades']:,}",
            figures.get("largest_position"),
        ]
        lines.append(
            f"| {r['row']} | {r['form']} | {r['view']} | {figures['after_costs_1_5x']} | "
            + " | ".join(_cell(one) for one in cells)
            + " |"
        )
    return lines


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    down = report["book_down"]
    lines = [
        f"# `{STUDY}`, steps 3 and 4: the old years in the hand view",
        "",
        f"_{report['label']}_",
        "",
        "USDT on a starting book of 1,000, after 1.5x costs. Seven design coins, 2020-07"
        " to 2024-12. No counted trial.",
        "",
        f"**{report['pool'][0]}** The list stands at the end.",
        "",
        "**Step 4, the choice:** "
        + (
            ", ".join(f"{one['unit']} ({one['form']})" for one in report["chosen_book"])
            or "none. No book and no unseen read"
        )
        + ".",
        "",
        "| Unit | Kind | Qualifies in form | Weakest year | Chosen | Why not |",
        "|---|---|---|---:|---|---|",
    ]
    lines += [
        f"| {one['unit']} | {one['kind']} | {one['qualifies_in_form']} |"
        f" {one['weakest_year']} | {'**yes**' if one['chosen'] else 'no'} |"
        f" {_cell(one['why_not'])} |"
        for one in report["choice"]
        if one["qualifies_in_form"]
    ]
    others = sum(not one["qualifies_in_form"] for one in report["choice"])
    lines += [
        "",
        f"{others} units qualify in no form; `hand-choice.csv` says why for each.",
        "",
        "**`BOOK DOWN` and its controls** (step 6 asks for both conditions in both views):",
        "",
        "| View | BOOK DOWN | Short while falling | Above zero | Above the control |",
        "|---|---:|---:|---|---|",
    ]
    lines += [
        f"| {view} | {one['book']} | {one['short_while_falling']} |"
        f" {'yes' if one['above_zero'] else 'NO'} |"
        f" {'yes' if one['above_the_control'] else 'NO'} |"
        for view, one in down["views"].items()
    ]
    lines += [
        "",
        "**A sealed read can be proposed again: "
        + (
            "yes, by a new text**"
            if down["step_6_condition_met"]
            else "no. The sell study ends here**"
        ),
        "",
        f"Members: {', '.join(down['members'])}.",
        "",
        *_row_lines(
            r for r in report["rows"] if r["kind"] in ("book", "chosen", "lead")
        ),
        "",
        "**Short while falling, by coin**",
        "",
        "| View | " + " | ".join(report["coins"]) + " |",
        "|---|" + "---:|" * len(report["coins"]),
    ]
    for r in report["rows"]:
        if r["row"] == "control: short while falling":
            by = {one["by"]: one for one in r["by"]}
            cells = (by[f"coin {coin}"] for coin in report["coins"])
            lines.append(
                f"| {r['view']} | "
                + " | ".join(
                    f"{one['trades']:,} trades, {one['after_costs_1_5x']}"
                    for one in cells
                )
                + " |"
            )
    lines += [
        "",
        "Hold profile of the sells while BTC is falling, all hours, old sizing: "
        + ", ".join(
            f"{one['timeframe']} {one['hold']} {one['after_costs_1_5x']}"
            for one in down["hold_profile_of_the_sells_all_hours"]
        )
        + ".",
        "",
        "The members' buys, all hours, old sizing: "
        + ", ".join(
            f"{form} {value}"
            for form, value in down["buys_of_the_members_all_hours"].items()
        )
        + ".",
        "",
        "**Every unit**",
        "",
        *_row_lines(
            r
            for r in report["rows"]
            if r["kind"] in ("ordinary", "comparison", "control")
        ),
        "",
        "**Trend and volume apart, whole period** (description only; neither half becomes"
        " a form). Trades and result per trade after 1.5x costs:",
        "",
        "| Entry | Hold | Hours | Both | Trend only | Volume only | Neither |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    whole = [one for one in report["four_way"] if one["by"] == "whole"]
    for first in range(0, len(whole), 4):
        four = whole[first : first + 4]
        lines.append(
            f"| {four[0]['signal']} | {four[0]['hold']} | {four[0]['hours']} | "
            + " | ".join(
                f"{one['trades']:,}: {_cell(one['per_trade_1_5x'])}" for one in four
            )
            + " |"
        )
    if report["unavailable"]:
        lines += ["", "**UNAVAILABLE, and not in the table or the choice:**", ""]
        lines += [
            f"- {name}: needs {why}" for name, why in report["unavailable"].items()
        ]
    lines += [
        "",
        "**The 15 answers, fixed before any result** (issuecomment-8141490245)",
        "",
        *(f"- {one}" for one in report["answers"]),
        "",
        "**The readings**",
        "",
        *(f"- {one}" for one in report["readings"]),
        "",
        "**The pool**",
        "",
        *(f"- {one}" for one in report["pool"][1:]),
        "",
        "**Hashes (sha256):**",
        "",
        *(f"- `{name}`: `{sha}`" for name, sha in report["tables"].items()),
        f"- File check: `{report['file_check_sha256']}`",
        f"- Order minimums: `{report['minimums_sha256']}`, read on"
        f" {report['minimums_read_on']}",
        f"- Report json: `{digest}`",
        f"- Code commit: `{report['code_commit']}`",
        "",
    ]
    return "\n".join(lines)


def write(
    out: Path,
    study: Study,
    beside: Mapping[str, Any],
    commit: str,
    *,
    file_check_sha256: str | None = None,
    minimums_sha256: str | None = None,
    minimums_read_on: str | None = None,
    extra: Mapping[str, Any] | None = None,
) -> str:
    made = tables(study, beside)
    for name, data in made.items():
        write_whole(out / name, data)
    texts = library.TEXTS | library.SEALED_TEXTS | library.HAND_TEXTS
    report = {
        "study": STUDY,
        "label": "SYNTHETIC DATA: no result about any market"
        if study.market.synthetic
        else "Data already seen. Nothing here has passed anything",
        **beside,
        "coins": list(study.market.coins),
        "rows": [
            {
                "row": r.name,
                "kind": r.kind,
                "form": r.form,
                "view": r.view,
                "years": {str(y): _show(value, 3) for y, value in r.years.items()},
                "types": {one: _show(value, 3) for one, value in r.types.items()},
                "days_with_a_signal_by_type": r.type_days,
                "figures": r.figures,
                "by": r.by,
            }
            for r in study.rows
        ],
        "answers": ANSWERS,
        "readings": READINGS,
        "lines": {
            "trades": study.trades.count,
            "signals": study.signals.count,
            "days": study.days.count,
        },
        "file_check_sha256": file_check_sha256,
        "minimums_sha256": minimums_sha256,
        "minimums_read_on": minimums_read_on,
        "files": dict(study.market.files),
        "extra_data": dict(extra or {}),
        "texts": {name: sha for name, (_, sha) in texts.items()},
        "tables": {
            name: hashlib.sha256(data).hexdigest() for name, data in made.items()
        },
        "code_commit": commit,
    }
    return write_pair(out, REPORT, json.loads(json.dumps(report)), to_markdown)[1]


# ---- the command --------------------------------------------------------------------------------------------------


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "hand-table",
        help=f"{STUDY} (#516), steps 3 and 4: every unit in the hand view on the seven"
        " design coins before 2025, and the choosing rule.",
    )
    command.add_argument(
        "--pool-only", action="store_true", help="Print the pool and its count, no more"
    )
    broad = Path(f"research-output/{BROAD}")
    command.add_argument("--data", type=Path, default=Path("research-data/futures"))
    command.add_argument("--files", type=Path, default=broad / f"{FILES_REPORT}.json")
    command.add_argument("--files-sha256", help="Of the file check's json, as posted")
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    command.add_argument("--out", type=Path, default=Path(f"research-output/{STUDY}"))
    command.add_argument("--rules", type=Path, default=broad / RULES_FILE)
    command.add_argument("--rules-sha256", help="Of Binance's order minimums as stored")
    for source in SOURCES.values():
        command.add_argument(f"--{source.name}", type=Path, default=source.folder)
        command.add_argument(f"--{source.name}-sha256", help="Of its manifest.json")


def run_command(args: Any) -> int:
    def work(commit: str) -> None:
        require(args.texts)  # before any data file is touched
        print("\n".join(pool_lines(pool())), flush=True)
        if args.pool_only:
            return
        if not args.files_sha256 or not args.rules_sha256:
            raise ReadOnlyError("NEEDS_HASHES: give --files-sha256 and --rules-sha256")
        if not args.perp_sha256 or not args.spot_sha256:
            raise ReadOnlyError(
                "NEEDS_HASHES: U3 and U5 need --perp-sha256 and --spot-sha256"
            )
        low_priority()
        started = time.monotonic()
        rules, read_on = read_rules(args.rules, args.rules_sha256)
        folders = {
            name: Folder(source, getattr(args, name), sha)
            for name, source in SOURCES.items()
            if (sha := getattr(args, f"{name}_sha256"))
        }
        market, extra = load_all(
            args.data,
            args.files,
            args.files_sha256,
            Extras(folders.get("perp"), folders.get("spot")),
        )
        print(f"files read: {time.monotonic() - started:.0f} s", flush=True)
        study, beside = run(
            market, rules, args.texts, lambda text: print(text, flush=True)
        )
        write(
            args.out,
            study,
            beside,
            commit,
            file_check_sha256=args.files_sha256,
            minimums_sha256=args.rules_sha256,
            minimums_read_on=read_on,
            extra=extra,
        )
        sys.stdout.write(
            f"{len(study.rows):,} rows in {time.monotonic() - started:.0f} s. Wrote"
            f" {REPORT}.md, {REPORT}.json and seven tables in the output folder.\n"
        )

    folders = (args.data, args.files, args.texts, args.out, args.rules)
    return guarded(work, (*folders, args.perp, args.spot))
