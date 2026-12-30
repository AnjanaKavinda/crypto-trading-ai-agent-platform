"""`trade-anatomy-v1`: what happened inside winning and losing trades.
ALL DATA SYNTHETIC. The borders that the approved text names come first."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import random
from collections.abc import Callable, Iterator, Mapping, Sequence
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import test_broad_t1_ideas_516 as older
from trading_platform_api.research import __main__ as main
from trading_platform_api.research import broad_anatomy as a
from trading_platform_api.research import broad_anatomy_lists as lists
from trading_platform_api.research import broad_anatomy_report as report
from trading_platform_api.research import broad_anatomy_study as s
from trading_platform_api.research import broad_check_coins as check
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research import broad_t1_ideas_study as ideas
from trading_platform_api.research.broad_trades import Tools
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
QUARTER, HOUR, DAY = bd.QUARTER, bd.HOUR_MS, bd.DAY_MS
HIS, EVERY = a.CLOCKS
YES, NO, UNKNOWN = a.YES, a.NO, a.UNKNOWN
BUY, SELL = 1, -1
START = bf.ms("2022-03-01")
NINE = START + DAY + 9 * HOUR  # an entry at 09:00 UTC, inside his hours
Bar = tuple[int, int, int, int]  # open, high, low, close, in whole USDT


# ---- made-up rows of one coin -----------------------------------------------------------------


def rows(
    changes: Mapping[int, int | Bar | None] | None = None,
    *,
    price: int = 100,
    days: int = 20,
    start: int = START,
    funding: Mapping[int, str] | None = None,
    coin: str = "SOLUSDT",
    step: int = 8,
) -> a.Rows:
    """SYNTHETIC. The price stands still; from a moment on it stands elsewhere, or one
    candle has the prices given, or is not there (None). A payment of zero stands at
    every regular time unless ``funding`` says otherwise ('' is a missing one)."""
    changes, tape = changes or {}, bd.Tape(coin, "15m")
    one = 10**bd.PRICE_DIGITS
    end = min(start + days * DAY, bf.SCREEN_END)
    for at in range(start, end, QUARTER):
        change = changes.get(at, 0)
        if change is None:
            continue
        if isinstance(change, tuple):
            bar = change
        else:
            price = change or price
            bar = (price, price, price, price)
        tape.add(at, (*(value * one for value in bar), one, -1))  # type: ignore[arg-type]
    given = dict.fromkeys(range(start, end, step * HOUR), "0") | dict(funding or {})
    settled = [(at, D(rate)) for at, rate in sorted(given.items()) if rate]
    total = [D(0)]
    for at, rate in settled:
        index = tape.index(at)
        paid = tape.open[index] if tape.held(index) else 0
        total.append(total[-1] + rate * paid)
    times = [at for at, _ in settled]
    return a.Rows(tape, (times, total), a.payment_holes(times, step * HOUR, start, end))


def trade(
    entry: int = NINE,
    lasted: int = 60 * HOUR,
    *,
    side: int = BUY,
    risk: str = "5",
    end: str = "-5.20",
    why: str = "time",
    out: str = "100",
    row: int = 1,
    paid: str = "100",
    quantity: str = "1",
    signal: int | None = None,
) -> a.Case:
    return a.Case(
        row, "T1", "SOLUSDT", side, entry - QUARTER if signal is None else signal,
        entry, entry + lasted, why, D(quantity), D(paid), D(out), D(risk), D(end),
    )  # fmt: skip


def seen(case: a.Case, best: str, low: str, clock: str = EVERY) -> a.Clocked:
    """A trade whose marks lie at ``low``, except the first one, at ``best``."""
    marks = [
        a.Mark(at, D(low)) for at in range(case.entry + QUARTER, case.out, QUARTER)
    ]
    if marks:
        marks[0] = replace(marks[0], value=D(best))
    return a.clocked(case, marks, clock, False)


# ---- section 3: the table that was checked by hand ----------------------------------------------


@pytest.mark.parametrize(
    ("risk", "best", "low", "end", "hours", "kind"),
    [
        ("5.00", "1.00", "-4.00", "-5.20", 9, "P2"),
        ("5.00", "4.99", "-2.00", "-5.20", 24, "P2"),
        ("5.00", "3.00", "-4.00", "-2.10", 60, "P3"),
        ("5.00", "4.00", "-1.00", "2.00", 240, "P3"),
        ("5.00", "3.00", "-5.00", "-5.20", 60, "P4"),
        ("2.50", "2.50", "-1.00", "-2.60", 90, "P5"),
        ("5.00", "50.00", "-2.00", "25.00", 240, "P5"),
        ("5.00", "50.00", "-2.00", "40.00", 240, "P6"),
        ("2.50", "2.40", "-1.00", "1.00", 100, "P3"),
    ],
)
def test_the_made_up_trades_of_the_text(
    risk: str, best: str, low: str, end: str, hours: int, kind: str
) -> None:
    found = seen(trade(lasted=hours * HOUR, risk=risk, end=end), best, low)
    assert (found.kind, found.could_be) == (kind, {kind})
    assert (found.best, found.low) == (D(best), D(low))


@pytest.mark.parametrize(
    ("best", "low", "end", "lasted", "kind"),
    [
        ("4.99", "-9", "-5.20", 24 * HOUR + QUARTER, "P4"),
        ("4.99", "-4.99", "-5.20", 24 * HOUR + QUARTER, "P3"),
        ("4.99", "-9", "-5.20", 24 * HOUR, "P2"),
        ("5", "-9", "2.500000001", HOUR, "P6"),
        ("5", "-9", "2.5", HOUR, "P5"),
        ("5", "-9", "0", HOUR, "P5"),
    ],
)
def test_the_borders_of_the_path_kinds(
    best: str, low: str, end: str, lasted: int, kind: str
) -> None:
    assert seen(trade(lasted=lasted, end=end), best, low).kind == kind


def test_a_stop_inside_the_entry_candle_has_no_mark() -> None:
    """As the saved LTC trade of 3 January 2024: the same time for entry and stop."""
    at = bf.ms("2024-01-03T12:15")
    book = rows({at: (100, 101, 90, 92)}, start=bf.ms("2024-01-01"))
    case = trade(at, 0, why=a.STOP, out="95")
    found = a.measure(case, book)
    assert [found.clocks[c].kind for c in a.CLOCKS] == ["P1", "P1"]
    assert found.clocks[HIS].marks == 0 and found.candles_missing == 0
    # What the entry candle did before the stop is not known: 0 to +1, of a risk of 5.
    assert (found.best_price.least, found.best_price.most) == (0, D("0.2"))
    assert found.worst_price == a.Extreme(D(-1), D(-1), at)


def test_a_night_trade_has_marks_by_one_clock_only() -> None:
    """Entered 17:15 UTC, stop candle 02:15."""
    entry = START + DAY + 17 * HOUR + QUARTER
    stop = START + 2 * DAY + 2 * HOUR + QUARTER
    book = rows({entry + HOUR: 102, entry + 2 * HOUR: 97, stop: (97, 97, 90, 91)})
    found = a.measure(trade(entry, stop - entry, why=a.STOP, out="95"), book)
    assert found.clocks[HIS].kind == "P1" and found.clocks[HIS].marks == 0
    assert found.clocks[EVERY].kind == "P2" and found.clocks[EVERY].marks == 35
    assert report.only_outside(found, D(0), above=True) == YES
    assert report.only_outside(found, D(5), above=False) == NO


# ---- section 2: marks, clocks and value ------------------------------------------------------------


def test_marks_lie_strictly_between_entry_and_exit() -> None:
    marks = a.marks_of(trade(NINE, HOUR), rows())
    assert [m.at - NINE for m in marks] == [QUARTER, 2 * QUARTER, 3 * QUARTER]
    assert a.marks_of(trade(NINE, QUARTER), rows()) == []


def test_his_hours_hold_both_ends_by_the_closing_moment() -> None:
    entry = START + DAY + 16 * HOUR + 30 * 60_000
    case = trade(entry, 11 * HOUR)
    marks = a.marks_of(case, rows())
    mine = [m.at % DAY for m in marks if a.in_owner_hours(m.at)]
    assert mine == [16 * HOUR + 3 * QUARTER, 17 * HOUR, 3 * HOUR, 3 * HOUR + QUARTER]
    assert a.clocked(case, marks, HIS, False).marks == 4
    assert a.clocked(case, marks, EVERY, False).marks == len(marks) == 43


@pytest.mark.parametrize("side", [BUY, SELL])
def test_the_value_has_both_costs_at_one_and_a_half_and_each_payment_once(
    side: int,
) -> None:
    """Entry 08:00, itself a payment time; the next payments at 16:00 and 00:00."""
    entry = START + DAY + 8 * HOUR
    first, second = entry + 8 * HOUR, entry + 16 * HOUR
    book = rows(
        {entry + HOUR: 110},
        funding={entry: "0.5", first: "0.001", second: "0.002"},
    )
    case = trade(entry, 30 * HOUR, side=side, quantity="2")
    by = {m.at: m.value for m in a.marks_of(case, book)}

    def worth(price: int, paid: str) -> Decimal:
        costs = D("1.5") * D("0.001") * 2 * (100 + price)
        return side * 2 * D(price - 100) - costs - side * D(paid)

    assert by[entry + QUARTER] == worth(100, "0")
    assert by[first - QUARTER] == worth(110, "0")
    assert by[first] == worth(110, "0.22")  # at the mark's own moment: it counts
    assert by[second - QUARTER] == worth(110, "0.22")
    assert by[second] == by[case.out - QUARTER] == worth(110, "0.66")


def test_a_missing_payment_hides_every_later_value() -> None:
    entry = START + DAY + 8 * HOUR
    gone = entry + 8 * HOUR
    book = rows(funding={gone: ""})
    assert list(book.holes) == [gone]
    case = trade(entry, 30 * HOUR)
    marks = a.marks_of(case, book)
    assert [m.at < gone for m in marks] == [m.value is not None for m in marks]
    found = a.measure(case, book)
    assert found.payment_missing and not found.candles_missing
    assert {found.clocks[c].kind for c in a.CLOCKS} == {"P0"}
    assert report.lone_tables([found])["rows inside the trade"]["payment missing"]
    # At the entry it is not asked for, and after the exit neither; at the exit it is.
    assert not a.measure(trade(gone, HOUR), book).payment_missing
    assert not a.measure(trade(gone - HOUR, 3 * QUARTER), book).payment_missing
    assert a.measure(trade(gone - HOUR, HOUR), book).payment_missing


def test_which_payments_are_regular() -> None:
    def holes(hours: Sequence[int], step: int = 8, end: int = 48) -> list[int]:
        at = [START + h * HOUR for h in hours]
        found = a.payment_holes(at, step * HOUR, START, START + end * HOUR)
        return [(one - START) // HOUR for one in found]

    assert holes([0, 8, 16, 24, 32, 40]) == []
    assert holes([0, 8, 24, 32]) == [16, 40]
    assert holes([8, 16, 24, 32, 40]) == [0]
    # The coin pays every 4 hours from 16:00 on; one of these is not there.
    assert holes([0, 8, 16, 20, 24, 28, 32, 36, 40, 44]) == []
    assert holes([0, 8, 16, 20, 24, 32, 36, 40, 44]) == [28]
    # A single payment in between is no new rhythm.
    assert holes([0, 8, 12, 16, 24, 32, 40]) == []
    # A file of 4 hours needs a row at each of its times.
    assert holes([0, 4, 8, 16, 20], 4, 24) == [12]
    market = replace(
        ideas.synthetic_markets(3)[s.SEVEN],
        files={"SOLUSDT_funding_4h.csv": "", "ETHUSDT_funding_8h.csv": ""},
    )
    assert a.file_interval(market, "SOLUSDT") == 4 * HOUR
    assert a.file_interval(market, "ETHUSDT") == 8 * HOUR
    with pytest.raises(ReadOnlyError, match="NO_FUNDING_INTERVAL"):
        a.file_interval(replace(market, synthetic=False), "BTCUSDT")


# ---- missing candles ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("at", "missing"),
    [
        (-QUARTER, 0),
        (QUARTER, 1),
        (59 * HOUR + 3 * QUARTER, 1),
        (60 * HOUR + QUARTER, 0),
    ],
)
def test_p0_is_a_candle_between_entry_and_exit(at: int, missing: int) -> None:
    found = a.measure(trade(), rows({NINE + at: None}))
    assert found.candles_missing == missing
    assert (found.clocks[HIS].kind == "P0") is bool(missing)
    assert (found.clocks[EVERY].kind == "P0") is bool(missing)


def test_what_the_known_marks_decide_counts_for_certain() -> None:
    gone = {NINE + 30 * HOUR: None}
    # +1R was seen: a loser is P5 whatever the missing mark was.
    ahead = a.measure(trade(), rows({NINE + HOUR: 110, NINE + 2 * HOUR: 100} | gone))
    assert ahead.clocks[HIS].kind == "P0" and ahead.clocks[HIS].could_be == {"P5"}
    assert ahead.clocks[HIS].dip.state == YES
    # A winner could still be P5 or P6.
    winner = a.measure(trade(end="9"), rows({NINE + HOUR: 110} | gone))
    assert winner.clocks[HIS].could_be == {"P5", "P6"}
    assert a.of_kinds(HIS, "P5")(winner) == UNKNOWN
    # Nothing seen: P3, P4 and P5 stay open; with -1R seen, P3 is out.
    flat = a.measure(trade(), rows(gone))
    assert flat.clocks[HIS].could_be == {"P3", "P4", "P5"}
    deep = a.measure(trade(), rows({NINE + HOUR: 90} | gone))
    assert deep.clocks[HIS].could_be == {"P4", "P5"}
    assert a.of_kinds(HIS, "P3")(deep) == NO
    short = a.measure(trade(lasted=20 * HOUR), rows({NINE + 3 * HOUR: None}))
    assert short.clocks[HIS].could_be == {"P2", "P5"}


def test_a_night_gap_leaves_his_clock_whole() -> None:
    night = START + DAY + 22 * HOUR
    found = a.measure(trade(), rows({night: None}))
    assert {found.clocks[c].kind for c in a.CLOCKS} == {"P0"}
    assert found.clocks[HIS].whole and found.clocks[HIS].could_be == {"P3"}
    assert not found.clocks[EVERY].whole
    assert found.clocks[HIS].dip.state == NO
    assert found.clocks[EVERY].dip.state == UNKNOWN
    assert report.only_outside(found, D(0), above=True) == UNKNOWN
    # Ahead by night, and a mark of his hours is missing: it may have been ahead there.
    ahead = {night: (100, 109, 100, 109), night + QUARTER: 100}
    whole = a.measure(trade(), rows(ahead))
    assert report.only_outside(whole, D(0), above=True) == YES
    short = a.measure(trade(), rows({**ahead, NINE + HOUR: None}))
    assert short.clocks[EVERY].reached(D(5), above=False) == YES
    assert report.only_outside(short, D(0), above=True) == UNKNOWN


# ---- section 4 ---------------------------------------------------------------------------------------------


def test_the_value_after_4_24_and_48_hours() -> None:
    def later(case: a.Case, book: a.Rows, clock: str = HIS) -> list[str]:
        return [a.measure(case, book).clocks[clock].later[h][0] for h in (4, 24, 48)]

    assert later(trade(), rows()) == [a.OPEN] * 3
    assert later(trade(lasted=24 * HOUR), rows()) == [a.OPEN, a.CLOSED, a.CLOSED]
    assert later(trade(lasted=24 * HOUR + QUARTER), rows())[1] == a.OPEN
    at = START + DAY + 15 * HOUR  # after 4 hours it is 19:00
    assert later(trade(at), rows()) == [a.OUTSIDE, a.OPEN, a.OPEN]
    assert later(trade(at), rows(), EVERY) == [a.OPEN] * 3
    # The candle that closes there is missing; a later close never stands in.
    gone = {at + 4 * HOUR - QUARTER: None, at + DAY - QUARTER: None}
    assert later(trade(at), rows(gone)) == [a.OUTSIDE, a.MISSING, a.OPEN]
    assert later(trade(at, lasted=3 * HOUR), rows(gone)) == [a.CLOSED] * 3
    value = a.measure(trade(), rows({NINE + 4 * HOUR: 110})).clocks[HIS].later
    assert value[4][1] == D("-0.3") and value[24][1] == 10 - D("0.315")


def marks(*values: str | None) -> list[a.Mark]:
    return [
        a.Mark(NINE + (n + 1) * QUARTER, None if v is None else D(v))
        for n, v in enumerate(values)
    ]


@pytest.mark.parametrize(
    ("values", "end", "state", "passed", "place"),
    [
        (("4.99", "0"), "1", NO, None, None),
        (("5", "2.5"), "1", YES, NO, 1),
        (("5", "2.500001"), "1", NO, None, None),
        (("0", "5", "8", "4", "9"), "1", YES, YES, 3),
        (("0", "5", "8", "4", "8"), "8", YES, NO, 3),  # as high is not above
        (("5", "2", "3"), "5.000001", YES, YES, 1),  # only at its end
        (("2", "8"), "1", NO, None, None),  # the fall comes only with the end
        ((None, "5", "2"), "6", YES, UNKNOWN, 2),
        (("5", "2", None), "1", YES, UNKNOWN, 1),
        (("5", "2", None, "6"), "1", YES, YES, 1),
        (("5", None, "4"), "6", UNKNOWN, None, None),
        ((), "1", NO, None, None),
    ],
)
def test_the_dip(
    values: tuple[str | None, ...],
    end: str,
    state: str,
    passed: str | None,
    place: int | None,
) -> None:
    found = a.dip_of(trade(end=end), marks(*values))
    assert (found.state, found.passed) == (state, passed)
    assert found.at == (None if place is None else NINE + (place + 1) * QUARTER)


def test_the_24_hour_snapshot() -> None:
    n = 24 * 4  # the mark at exactly 24 hours

    def said(change: Mapping[int, str | None], lasted: int = 60 * HOUR) -> str:
        values: list[str | None] = ["0"] * 200
        for place, value in change.items():
            values[place - 1] = value
        case = trade(lasted=lasted)
        return a.snapshot_of(case, [m for m in marks(*values) if m.at < case.out])

    assert said({}) == YES
    assert said({}, 24 * HOUR) == NO  # it ended at that moment
    assert said({}, 24 * HOUR + QUARTER) == YES
    assert said({n: "5"}) == said({n: "-5"}) == said({1: "5.1"}) == NO
    assert said({n: "4.999", 1: "-4.999"}) == YES
    assert said({n + 1: "50"}) == YES
    assert said({n + 1: None}) == YES  # a gap after the full snapshot
    assert said({n: None}) == said({3: None}) == UNKNOWN
    assert said({3: None, 9: "7"}) == NO  # one known mark outside decides
    assert a.snapshot_of(trade(), []) == NO


@pytest.mark.parametrize("side", [BUY, SELL])
def test_best_and_worst_price(side: int) -> None:
    def turn(*prices: int) -> tuple[int, ...]:
        found = [100 + side * (p - 100) for p in prices]
        return (found[0], max(found), min(found), found[-1])

    stop = NINE + 3 * HOUR
    before = {
        NINE: turn(100, 104, 98, 100),
        NINE - QUARTER: turn(100, 150, 50, 100),  # before the entry
    }
    case = trade(lasted=3 * HOUR, side=side, why=a.STOP, out=str(100 - 5 * side))
    # The stop candle opened at 101, fell through the stop and rose to 107.
    found = a.measure(case, rows(before | {stop: turn(101, 107, 90, 95)}))  # type: ignore[arg-type]
    assert found.best_price == a.Extreme(D("0.8"), D("1.4"), None)
    assert found.worst_price == a.Extreme(D(-1), D(-1), stop)
    # It opened beyond the stop: it ended there, and the rest of the candle is later.
    gap = replace(case, price_out=D(100 - 7 * side))
    found = a.measure(gap, rows(before | {stop: turn(93, 107, 90, 95)}))  # type: ignore[arg-type]
    assert found.best_price == a.Extreme(D("0.8"), D("0.8"), NINE)
    assert found.worst_price == a.Extreme(D("-1.4"), D("-1.4"), stop)
    # A planned exit: the exit candle counts with its open alone.
    planned = replace(case, why="time", price_out=D(100 + 6 * side))
    found = a.measure(planned, rows(before | {stop: turn(106, 120, 80, 100)}))  # type: ignore[arg-type]
    assert found.best_price == a.Extreme(D("1.2"), D("1.2"), stop)
    assert found.worst_price == a.Extreme(D("-0.4"), D("-0.4"), NINE)
    hidden = a.measure(planned, rows(before | {stop: turn(106, 120, 80, 100), NINE + HOUR: None}))  # type: ignore[arg-type]  # fmt: skip
    assert hidden.best_price == hidden.worst_price == a.Extreme()


@pytest.mark.parametrize(
    ("low", "gap", "said"),
    [(96, False, YES), (97, False, NO), (96, True, YES), (97, True, UNKNOWN)],
)
def test_near_the_stop(low: int, gap: bool, said: str) -> None:
    changes: dict[int, Any] = {NINE + HOUR: (100, 100, low, 100)}
    if gap:
        changes[NINE + 2 * HOUR] = None
    assert a.measure(trade(end="3"), rows(changes)).near_stop == said


def test_a_touch_inside_the_rounding_of_the_risk_is_unknown() -> None:
    """A risk of 4 with six decimals: 0.75R lies at 3, known to within 0.000000375."""
    book = rows({NINE + HOUR: (100, 100, 97, 100)})
    for risk, said in (("4", UNKNOWN), ("3.999999", YES), ("4.000001", NO)):
        assert a.measure(trade(risk=risk, end="3"), book).near_stop == said


@pytest.mark.parametrize("side", [BUY, SELL])
@pytest.mark.parametrize(
    ("place", "price", "said"),
    [
        (0, 109, NO),  # the stop candle itself is left out
        (1, 106, YES),
        (1, 104, NO),
        (96, 106, YES),
        (96, 104, NO),
        (97, 109, NO),  # the candle after the 96th
    ],
)
def test_the_rebound(side: int, place: int, price: int, said: str) -> None:
    stop = NINE + HOUR
    low, far = sorted((100 - 6 * side, 100 + (price - 100) * side))
    calm = 100 - 5 * side
    changes: dict[int, Any] = {stop: calm}
    changes[stop + place * QUARTER] = (calm, max(far, calm), min(low, calm), calm)
    case = trade(lasted=HOUR, side=side, why=a.STOP, out=str(calm))
    assert a.rebound(case, rows(changes)) == said
    # The far side of the same candle is no rebound.
    other = trade(lasted=HOUR, side=-side, why=a.STOP, out="100", paid=str(calm))
    assert a.rebound(replace(other, risk=D(50)), rows(changes)) == NO


def test_a_rebound_needs_all_96_candles_to_be_a_no() -> None:
    stop = NINE + HOUR
    case = trade(lasted=HOUR, why=a.STOP, out="95")
    calm: dict[int, Any] = {stop: 95}
    assert a.rebound(case, rows(calm)) == NO
    assert a.rebound(case, rows(calm | {stop + 96 * QUARTER: None})) == UNKNOWN
    assert a.rebound(case, rows(calm | {stop + 97 * QUARTER: None})) == NO
    touch = {stop + QUARTER: None, stop + 5 * QUARTER: (95, 106, 95, 95)}
    assert a.rebound(case, rows(calm | touch)) == YES
    assert a.rebound(replace(case, why="time"), rows(calm)) is None


def test_the_end_of_2024_leaves_an_unfinished_window() -> None:
    first = bf.ms("2024-12-20")
    last = bf.SCREEN_END - 97 * QUARTER  # its 96th candle is the last one of 2024

    def said(stop: int, more: Mapping[int, Any]) -> str | None:
        case = trade(stop - HOUR, HOUR, why=a.STOP, out="95")
        return a.rebound(case, rows({stop: 95} | dict(more), start=first))

    assert said(last, {}) == NO
    assert said(last + QUARTER, {}) == UNKNOWN
    late = bf.SCREEN_END - QUARTER
    assert said(late, {}) == UNKNOWN  # no candle at all after it
    assert said(last + QUARTER, {late: (95, 106, 95, 95)}) == YES


def test_nothing_after_the_exit_changes_the_path() -> None:
    case = trade(lasted=30 * HOUR)
    book = rows({NINE + 2 * HOUR: 103})
    wild = rows({NINE + 2 * HOUR: 103, case.out: 200, case.out + HOUR: None})
    fast = replace(a.measure(case, book), rebound=None)
    # The exit candle's open is the exit price of a planned exit, given with the trade.
    assert replace(a.measure(case, wild), rebound=None) == fast


# ---- section 6 --------------------------------------------------------------------------------------------------


def made(
    end: str,
    *,
    kind: str | frozenset[str] = "P3",
    dip: str = NO,
    snapshot: str = NO,
    rebound: str | None = None,
    row: int = 1,
) -> a.Measured:
    left = kind if isinstance(kind, frozenset) else frozenset({kind})
    one = a.Clocked(1, 1, D(0), D(0), min(left), left, {}, a.Dip(dip), snapshot)
    case = trade(end=end, why="time" if rebound is None else a.STOP, row=row)
    empty = a.Extreme()
    return a.Measured(case, 0, False, {HIS: one, EVERY: one}, empty, empty, NO, rebound)


def states(trades: Sequence[a.Measured], name: str) -> list[str]:
    return [one.state for one in a.conditions(trades, HIS)[name]]


def test_exactly_25_percent_meets_and_exactly_50_fails_both() -> None:
    losers = [made("-25", kind="P5", rebound=YES), made("-75", kind="P3", rebound=NO)]
    winners = [made("50", kind="P6", dip=YES), made("50", kind="P6")]
    assert states(losers + winners, a.PROTECT) == [a.MET, a.FAILED]
    assert states(losers + winners, a.WIDER) == [a.MET]
    fewer = [made("49.999", kind="P6", dip=YES), made("50.001", kind="P6")]
    assert states(losers + fewer, a.PROTECT) == [a.MET, a.MET]
    less = [made("-24.999", kind="P5", rebound=YES), made("-75.001", rebound=NO)]
    assert states(less + winners, a.PROTECT)[0] == a.FAILED
    assert states(less, a.WIDER) == [a.FAILED]
    half = [made("-20", kind="P2"), made("-30", kind="P4"), made("-50", kind="P5")]
    assert states(half, a.ENTRY) == [a.FAILED]
    assert states([*half, made("-0.001", kind="P4")], a.ENTRY) == [a.MET]
    quiet = [made("-15", kind="P3"), made("-85", kind="P4")]
    calm = [made("25", kind="P6", snapshot=YES), made("75", kind="P6")]
    assert states(quiet + calm, a.EARLIER) == [a.MET, a.FAILED]
    calm[0] = made("24.9", kind="P6", snapshot=YES)
    assert states(quiet + calm, a.EARLIER) == [a.MET, a.MET]


def test_money_that_could_fit_leaves_a_line_unresolved() -> None:
    open_kind = frozenset({"P4", "P5"})
    losers = [made("-20", kind="P5"), made("-10", kind=open_kind), made("-70")]
    first = a.conditions(losers, HIS)[a.PROTECT][0]
    assert (first.found.certain, first.found.possible) == (20, 30)
    assert first.state == a.UNRESOLVED
    assert states([made("-30", kind="P5"), *losers[1:]], a.PROTECT)[0] == a.MET
    winners = [made("45", kind="P6", dip=UNKNOWN), made("55", kind="P6", dip=NO)]
    assert states(winners, a.PROTECT)[1] == a.MET
    winners = [made("55", kind="P6", dip=UNKNOWN), made("45", kind="P6", dip=NO)]
    assert states(winners, a.PROTECT)[1] == a.UNRESOLVED
    # Every unresolved trade is in the base. Kinds that all fit are certain.
    both = [made("-60", kind=frozenset({"P2", "P4"})), made("-40", kind="P5")]
    assert states(both, a.ENTRY) == [a.MET]
    stopped = [made("-10", rebound=UNKNOWN), made("-20", rebound=NO)]
    assert states(stopped, a.WIDER) == [a.UNRESOLVED]
    assert states([made("-9", rebound=YES), made("-1", rebound=UNKNOWN)], a.WIDER) == [
        a.MET
    ]


def test_a_base_of_zero_is_not_enough_information() -> None:
    assert states([made("5", kind="P6")], a.WIDER) == [a.UNRESOLVED]
    assert states([made("-5", kind="P5")], a.PROTECT) == [a.MET, a.UNRESOLVED]
    # A stopped trade that won is not in S.
    assert states([made("5", kind="P6", rebound=YES)], a.WIDER) == [a.UNRESOLVED]


def test_a_direction_needs_every_condition_in_both_accounts() -> None:
    good = [made("-100", kind="P5"), made("100", kind="P6", dip=NO)]
    bad = [made("-100", kind="P3"), made("100", kind="P6", dip=NO)]
    vague = [made("-100", kind="P5"), made("100", kind="P6", dip=UNKNOWN)]
    asked = {n: a.conditions(t, HIS) for n, t in (("good", good), ("bad", bad), ("vague", vague))}  # fmt: skip

    def said(*names: str) -> str:
        return a.directions([asked.get(name) for name in names])[a.PROTECT]

    assert said("good", "good") == a.ADVANCES
    assert said("good", "bad") == said("vague", "bad") == a.BLOCKED
    assert said("good", "vague") == a.OPEN_LINE
    assert said("good", "none") == said("bad", "none") == a.NO_ACCOUNT
    # Each direction stands for itself.
    assert a.directions([asked["bad"]] * 2)[a.EARLIER] == a.ADVANCES


def test_the_ten_largest_winners() -> None:
    trades = [made(str(10 + n % 3), row=n) for n in range(1, 16)] + [made("-9", row=99)]
    rows_of_top = [t.case.row for t in a.largest_winners(trades)]
    assert rows_of_top == [2, 5, 8, 11, 14, 1, 4, 7, 10, 13]
    assert len(a.largest_winners(trades[:4])) == 4
    assert a.figures(trades, a.largest_winners(trades))["of_the_ten_largest"] == 10


def test_the_three_splits_of_the_hours() -> None:
    def at(hour: int) -> a.Measured:
        case = trade(signal=START + hour * HOUR, end="10", risk="4", row=hour + 1)
        return replace(made("10"), case=case)

    found = a.hour_parts([at(hour) for hour in a.SIGNAL_HOURS])
    hours = {
        name: [t.case.signal % DAY // HOUR for t in part]
        for name, part in found.items()
    }
    assert hours["inside his hours"] == [4, 8, 12, 16]
    assert hours["outside his hours"] == [0, 20]
    assert [hours[f"{n} block"] for n in ("first", "second", "third")] == [
        [0, 4],
        [8, 12],
        [16, 20],
    ]
    assert len(found) == 11
    assert a.in_r(found["first block"]) == {
        "trades": 2,
        "sum_r": D(5),
        "average_r": D("2.5"),
    }
    with pytest.raises(ReadOnlyError, match="NOT_A_4H_SIGNAL"):
        a.hour_parts([at(5)])


# ---- section 1: the lists -----------------------------------------------------------------------------------------


Ran = tuple[dict[str, bd.Market], dict[str, Path], list[lists.Source], list[lists.View]]


@pytest.fixture(scope="module")
def ran(tmp_path_factory: pytest.TempPathFactory) -> Ran:
    """SYNTHETIC: what the older programs save on made-up prices, and the eight lists."""
    markets = ideas.synthetic_markets()
    folders, sources = s.synthetic_earlier(markets, tmp_path_factory.mktemp("old"))
    views = lists.the_views(markets, ideas.SYNTHETIC_MINIMUMS, folders, sources)
    return markets, folders, sources, views


def test_all_eight_lists_are_there_and_named_for_what_they_are(ran: Ran) -> None:
    views = ran[3]
    assert [v.why_not for v in views] == [None] * 8
    assert [(v.account, v.view) for v in views] == [
        (one.name, view) for one in lists.SOURCES for view in lists.VIEWS
    ]
    labels = {(v.account, v.view): v.label for v in views}
    for account in (lists.T1_SEVEN, lists.BOOK_SEVEN):
        assert labels[account, hs.ALL_HOURS] == "aggregate-checked reconstruction"
    for account in (lists.T1_SIX, lists.BOOK_SIX):
        assert "reconstructed, not verified" in labels[account, hs.ALL_HOURS]
    assert {labels[account, hs.HAND] for account in lists.DECIDING} == {
        lists.SAVED_LIST
    }
    # The share of the book: one seventh for T1, one twenty-first for the book.
    for view in views:
        if view.view == hs.ALL_HOURS:
            share = D(1000) / (7 if view.account in lists.DECIDING else 21)
            for t in view.trades:
                assert abs(t.case.quantity * t.case.price_in - share) < D("1e-20")


def test_the_posted_figures_are_those_of_section_1() -> None:
    text = (older.TEXTS / "broad-signal-trade-anatomy.md").read_text("utf-8")
    for one in lists.SOURCES:
        (hand, total), (many, whole) = (one.posted[v] for v in lists.VIEWS)
        assert f"| {hand:,}, +{total[:-4].replace(total[:-4], f'{int(total[:-4]):,}')}{total[-4:]} | {many:,}, +{int(whole[:-4]):,}{whole[-4:]} |" in text  # fmt: skip


def _saved(ran: Ran, name: str) -> lists.Saved:
    source = next(one for one in ran[2] if one.name == name)
    return deepcopy(lists.read_saved(ran[1][source.folder], source))


def _again(ran: Ran, name: str) -> tuple[lists.Saved, lists.Remade]:
    saved = _saved(ran, name)
    group = s.SEVEN if saved.source.folder == s.SEVEN else s.SIX
    study = lists.studies(ran[0], ideas.SYNTHETIC_MINIMUMS, lambda text: None)[group]
    return saved, lists.remake(study, saved.source)


def test_two_lists_with_one_total_that_differ_by_coin_are_told_apart(ran: Ran) -> None:
    saved, again = _again(ran, lists.T1_SEVEN)
    assert not saved.trades[hs.ALL_HOURS]  # no list survives: only the figures decide
    lists.check_remade(again, saved)
    by = saved.rows[hs.ALL_HOURS]["by"]
    one, other = (next(b for b in by if b["by"] == f"coin {c}") for c in ("BTCUSDT", "XRPUSDT"))  # fmt: skip
    name = "after_costs_1_5x"
    one[name], other[name] = other[name], one[name]
    with pytest.raises(lists.NotAvailable) as said:
        lists.check_remade(again, saved)
    assert "coin BTCUSDT" in str(said.value) and "coin XRPUSDT" in str(said.value)
    assert "figure" not in str(said.value)


def test_a_surviving_all_hours_list_is_compared_trade_by_trade(ran: Ran) -> None:
    saved, again = _again(ran, lists.BOOK_SIX)
    assert f"every field of {len(again.lines)} saved trades" in lists.check_remade(
        again, saved
    )
    line = saved.trades[hs.ALL_HOURS][7]
    line["funding"] = "0.000000001"
    with pytest.raises(lists.NotAvailable, match=r"trade field funding \(1\)"):
        lists.check_remade(again, saved)
    saved = _saved(ran, lists.BOOK_SIX)
    saved.trades[hs.ALL_HOURS][7]["signal_time"] = "2021-01-01 00:00"
    with pytest.raises(lists.NotAvailable, match="only in the remade list"):
        lists.check_remade(again, saved)


def _line_change(name: str, value: str) -> Callable[[lists.Saved], None]:
    def change(saved: lists.Saved) -> None:
        saved.trades[hs.HAND][3][name] = value

    return change


def _double(saved: lists.Saved) -> None:
    saved.trades[hs.HAND][4] = dict(saved.trades[hs.HAND][3])


def _day(saved: lists.Saved) -> None:
    line = next(one for one in saved.days if one["costs"] == "1.5x")
    line["usdt"] = str(D(line["usdt"]) + D("0.01"))


def _part(saved: lists.Saved) -> None:
    saved.rows[hs.HAND]["by"][0]["by"] = "weather wet"


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (_line_change("coin", "ADAUSDT"), "coin ADAUSDT"),
        (_line_change("market", "no such"), "market"),
        (_line_change("after_costs_1_5x", "0.000000000"), "the plan's result"),
        (_line_change("entry_time", "2020-01-01 00:00"), "year"),
        (_double, "stands twice"),
        (_day, "days, total 1.5x; booked in"),
        (_part, "not known: weather wet"),
    ],
)
def test_a_hand_list_must_give_every_figure_of_its_report(
    ran: Ran, change: Callable[[lists.Saved], None], said: str
) -> None:
    saved = _saved(ran, lists.T1_SEVEN)
    assert len(lists.check_hand(saved)) > 40
    change(saved)
    with pytest.raises(lists.NotAvailable, match=said):
        lists.check_hand(saved)


def test_the_candles_must_give_back_every_saved_trade(ran: Ran) -> None:
    saved = _saved(ran, lists.T1_SIX)
    study = lists.studies(ran[0], ideas.SYNTHETIC_MINIMUMS, lambda text: None)[s.SIX]
    book = a.rows_of(study.tools)
    lines = saved.trades[hs.HAND]
    cases = lists.hand_cases(lines)
    lists.check_prices(cases, lines, book)
    lists.check_days(cases, saved.days, book)
    for change, said in (
        ({"price_in": cases[0].price_in + D("0.00001")}, "entry price"),
        ({"quantity": cases[0].quantity * 2}, "before_costs"),
        ({"price_out": cases[0].price_out * 2}, "exit price"),
        ({"side": -cases[0].side}, "funding"),
    ):
        wrong = [replace(cases[0], **change), *cases[1:]]  # type: ignore[arg-type]
        with pytest.raises(lists.NotAvailable, match=said):
            lists.check_prices(wrong, lines, book)
    saved.days[5]["usdt"] = str(D(saved.days[5]["usdt"]) + D("0.01"))
    with pytest.raises(lists.NotAvailable, match="1 lines of the daily list"):
        lists.check_days(cases, saved.days, book)


def test_a_sum_at_a_rounding_border_may_be_either_neighbour() -> None:
    assert lists._shown(D("1.0004999999"), 1, "1.000")
    assert lists._shown(D("1.0004999999"), 1, "1.001")
    assert not lists._shown(D("1.0004999"), 1, "1.001")
    assert lists._shown(D("1.0004999"), 1000, "1.001")
    assert not lists._shown(D("1.0004999"), 1, None)


def test_only_the_failing_account_and_view_is_left_out(ran: Ran) -> None:
    markets, folders, sources, _ = ran
    lost = [
        replace(one, sha256="0" * 64)
        if one.name == lists.BOOK_SIX
        else replace(one, posted=one.posted | {hs.ALL_HOURS: (1, "1.000")})  # type: ignore[operator]
        if one.name == lists.T1_SEVEN
        else one
        for one in sources
    ]
    views = lists.the_views(markets, ideas.SYNTHETIC_MINIMUMS, folders, lost)
    gone = [(v.account, v.view) for v in views if v.why_not]
    assert gone == [
        (lists.T1_SEVEN, hs.ALL_HOURS),
        (lists.BOOK_SIX, hs.HAND),
        (lists.BOOK_SIX, hs.ALL_HOURS),
    ]
    assert not any(v.trades for v in views if v.why_not)
    assert set(report.decide(views).values()) != {a.NO_ACCOUNT}
    assert not report.summary(views[1])["available"]


def _holes(market: bd.Market, seed: int) -> tuple[bd.Market, set[tuple[str, int]]]:
    """SYNTHETIC: the same market without some candles and payments."""
    rng, coins, gone = random.Random(seed), {}, set()
    for coin, data in market.coins.items():
        old = data.tapes["15m"]
        tape = bd.Tape(coin, "15m", market.limits)
        for k in range(len(old)):
            if k and rng.random() < 0.004:
                gone.add((coin, old.time(k)))
                continue
            cells = (old.open, old.high, old.low, old.close, old.volume, old.taker)
            tape.add(old.time(k), tuple(c[k] for c in cells))  # type: ignore[arg-type]
        paid = tuple(one for one in data.funding if rng.random() > 0.02)
        coins[coin] = bd.CoinData({**data.tapes, "15m": tape}, paid)
    return replace(market, coins=coins), gone


@pytest.mark.parametrize("seed", [1, 2])
def test_a_second_way_of_counting_agrees_also_with_holes(ran: Ran, seed: int) -> None:
    """From the rows alone, one trade after the other, with nothing of the program."""
    market, gone = _holes(ran[0][s.SEVEN], seed)
    book = a.rows_of(Tools(market))
    view = ran[3][0]
    kinds: set[str] = set()
    for t in view.trades:
        case = t.case
        if (case.coin, case.entry) in gone or (case.coin, case.out) in gone:
            continue
        found = a.measure(case, book[case.coin])
        data = market.coins[case.coin]
        tape, rates = data.tapes["15m"], dict(data.funding)
        rate = D("0.0008") if case.coin in ("BTCUSDT", "ETHUSDT") else D("0.0010")
        paid: Decimal | None = D(0)
        values: dict[int, Decimal | None] = {}
        for at in range(case.entry + QUARTER, case.out, QUARTER):
            if at % (8 * HOUR) == 0:
                if at not in rates or paid is None:
                    paid = None
                else:
                    k = tape.index(at)
                    while not tape.held(k):
                        k -= 1
                    price = tape.open[k] if tape.time(k) == at else tape.close[k]
                    paid -= case.side * case.quantity * rates[at] * D(price) / 10**8
            k = tape.index(at) - 1
            if paid is None or not tape.held(k):
                values[at] = None
                continue
            price_now = D(tape.close[k]) / 10**8
            values[at] = (
                case.side * case.quantity * (price_now - case.price_in)
                - D("1.5") * rate * case.quantity * (price_now + case.price_in)
                + paid
            )
        for clock in a.CLOCKS:
            mine = {
                at: v
                for at, v in values.items()
                if clock == EVERY or 3 * HOUR <= at % DAY <= 17 * HOUR
            }
            known = [v for v in mine.values() if v is not None]
            one = found.clocks[clock]
            assert (one.marks, one.known) == (len(mine), len(known))
            if known:
                assert one.best is not None and one.low is not None
                assert abs(one.best - max(known)) < D("1e-15")
                assert abs(one.low - min(known)) < D("1e-15")
            day = [v for at, v in mine.items() if at <= case.entry + DAY]
            if case.out <= case.entry + DAY or not day:
                quiet = NO
            elif any(v is not None and abs(v) >= case.risk for v in day):
                quiet = NO
            else:
                quiet = UNKNOWN if None in day else YES
            assert one.snapshot == quiet
            kinds |= {one.kind, *one.could_be}
        holds = [(case.coin, at) in gone for at in range(case.entry, case.out, QUARTER)]
        assert found.candles_missing == sum(holds)
        due = range(case.entry - case.entry % HOUR + HOUR, case.out + 1, HOUR)
        lacks = any(at % (8 * HOUR) == 0 and at not in rates for at in due)
        assert found.payment_missing == lacks
        assert (found.clocks[HIS].kind == "P0") == (lacks or any(holds))
    assert kinds >= {"P0", "P2", "P3", "P4", "P5", "P6"}


# ---- the report and the command ---------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def written(ran: Ran, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    out = tmp_path_factory.mktemp("out")
    return out, report.write(out, ran[3], {}, True)[1]


def test_every_table_adds_up_to_its_account(
    ran: Ran, written: tuple[Path, str]
) -> None:
    whole = json.loads((written[0] / f"{report.REPORT}.json").read_bytes())
    for one, view in zip(whole["views"], ran[3], strict=True):
        for clock in a.CLOCKS:
            kinds = one["clocks"][clock]["tables"]["path kind"]
            assert list(kinds) == list(a.KINDS)
            assert sum(k["trades"] for k in kinds.values()) == len(view.trades)
            total = sum(D(k["won"]) - D(k["lost"]) for k in kinds.values())
            assert abs(total - D(one["bases"]["net"])) < D("0.01")
            assert sum(k["of_the_ten_largest"] for k in kinds.values()) == 10
        members = [n for n in one["clocks"][HIS]["tables"] if "member" in n]
        assert len(members) == (0 if one["account"] in lists.DECIDING else 3)
        assert ("hours" in one) is (one["view"] == hs.ALL_HOURS)
    broken = replace(ran[3][0], trades=ran[3][0].trades[:5])
    with pytest.raises(ReadOnlyError, match="DOES_NOT_ADD_UP"):
        report._adds_up(broken, "x", {"part": broken.trades[1:]}, broken.trades)


def test_the_report_says_what_it_is(ran: Ran, written: tuple[Path, str]) -> None:
    out, text = written
    assert "SYNTHETIC DATA" in text and "observed profit" in text
    assert "no hour is ranked" in text
    for reading in report.READINGS:
        assert reading in text
    whole = json.loads((out / f"{report.REPORT}.json").read_bytes())
    for name, sha in whole["tables"].items():
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == sha
    with gzip.open(out / "anatomy-trades.csv.gz", "rt", encoding="utf-8") as file:
        paths = list(csv.DictReader(file))
    assert len(paths) == sum(len(v.trades) for v in ran[3])
    with gzip.open(out / "anatomy-all-hours-lists.csv.gz", "rt", encoding="utf-8") as f:
        remade = list(csv.DictReader(f))
    assert {one["account"] for one in remade} == {one.name for one in lists.SOURCES}
    assert all(one["quantity"] and one["price_in"] for one in remade)
    advanced = a.ADVANCES in whole["directions"].values()
    assert (whole["nothing_holds"] is None) is advanced


def test_if_no_line_holds_the_report_says_so_in_the_words_of_the_text(
    ran: Ran, tmp_path: Path
) -> None:
    plan = (older.TEXTS / "broad-signal-trade-anatomy.md").read_text("utf-8")
    assert a.NOTHING_HOLDS in plan
    for name in (a.PROTECT, a.WIDER, a.EARLIER, a.ENTRY):
        assert f"| {name} |" in plan
    for kind, name in a.KIND_NAMES.items():
        if kind not in ("P5", "P6"):
            assert f"| {kind} {name} |" in plan
    broken = [replace(v, why_not="gone", trades=[]) for v in ran[3][:1]] + ran[3][1:]
    text = report.write(tmp_path, broken, {}, True)[1]
    assert a.NOTHING_HOLDS in text and "**NOT AVAILABLE:** gone." in text
    assert text.count(a.NO_ACCOUNT) == 4


class Desk(older.Desk):
    def go(self, *more: str) -> tuple[int, str]:
        given = [
            "--data", self.folder, "--files", self.files, "--rules", self.rules,
            "--files-sha256", self.sha(self.files), "--rules-sha256", self.sha(self.rules),
            "--seven-lists", self.folder / s.SEVEN,
            "--t1-six-lists", self.folder / "t1-six",
            "--book-six-lists", self.folder / "book-six",
            "--texts", older.TEXTS, "--out", self.folder / "out", "--stage", "run", *more,
        ]  # fmt: skip
        code = main.main(["trade-anatomy", *map(str, given)])
        said = self.capsys.readouterr()
        return code, said.out + said.err


@pytest.fixture
def desk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Iterator[Desk]:
    monkeypatch.setattr(older.provenance, "code_commit", lambda git: "a" * 40)
    monkeypatch.setattr(s, "low_priority", lambda: "")
    monkeypatch.setattr(s, "self_check", lambda: "left out in this test")
    monkeypatch.setattr(s, "require_parents", lambda: None)
    monkeypatch.setattr(bf, "LATEST_START", bf.SCREEN_END)
    yield Desk(tmp_path / "data", capsys)


def test_the_run_is_refused_before_any_price_file_is_opened(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    opened: list[Any] = []
    monkeypatch.setattr(s, "load", lambda *given: opened.append(given))
    monkeypatch.setattr(check, "load", lambda *given: opened.append(given))
    assert "NEEDS_A_YES" in desk.go()[1]
    approved = ("--run-approval", older.YES)
    assert "NEEDS_HASHES" in desk.go(*approved, "--files-sha256", "")[1]
    code, said = desk.go(*approved)
    assert (
        code == 2 and "WRONG_LISTS" in said and "hand-report.json is not there" in said
    )
    for name in s.TEXTS:
        folder = tmp_path / name
        folder.mkdir()
        for path in older.TEXTS.glob("broad-signal-*.md"):
            (folder / path.name).write_bytes(path.read_bytes())
        (folder / name).write_bytes((folder / name).read_bytes() + b"\n")
        said = desk.go(*approved, "--texts", str(folder))[1]
        assert "WRONG_LIBRARY" in said and name in said
    assert not opened and not (desk.folder / "out").exists()


def test_a_changed_old_program_is_refused(tmp_path: Path) -> None:
    here = Path(s.__file__).parent
    for name in s.PARENTS:
        data = (here / f"{name}.py").read_bytes()
        (tmp_path / f"{name}.py").write_bytes(data.replace(b"\n", b"\r\n"))
    changed = tmp_path / "broad_trades.py"
    changed.write_bytes(changed.read_bytes() + b"# more\n")
    with pytest.raises(ReadOnlyError, match="CHANGED_PROGRAM"):
        s.require_parents(tmp_path)


def test_the_whole_command_on_synthetic_files(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = check.read_check(desk.files, desk.sha(desk.files))
    markets: dict[str, bd.Market] = {
        s.SEVEN: bd.load(desk.folder, desk.files, desk.sha(desk.files)),
        s.SIX: check.load(desk.folder, held),
    }
    _, sources = s.synthetic_earlier(markets, desk.folder)
    approved = ("--run-approval", older.YES)
    code, said = desk.go(*approved)  # not the posted reports
    assert code == 2 and "WRONG_LISTS" in said and not (desk.folder / "out").exists()
    monkeypatch.setattr(s, "SOURCES", sources)
    monkeypatch.setattr(lists.the_views, "__defaults__", (sources, *lists.the_views.__defaults__[1:]))  # type: ignore[index]  # fmt: skip
    code, said = desk.go(*approved)
    assert code == 0 and "8 of 8 accounts and views measured" in said, said
    raw = (desk.folder / "out" / f"{report.REPORT}.json").read_bytes()
    found = json.loads(raw)
    assert hashlib.sha256(raw).hexdigest() in said
    assert found["run_approval"] == older.YES and len(found["files_sha256"]) == 39
    assert "SYNTHETIC" not in found["label"]
    text = (desk.folder / "out" / f"{report.REPORT}.md").read_text("utf-8")
    assert str(desk.folder) not in text + said
    assert "RUN_BEFORE" in desk.go(*approved)[1]
    # A list lost for good: the others only with the word for it.
    (desk.folder / "book-six" / "check-coins-days.csv.gz").unlink()
    again = (*approved, "--out", str(desk.folder / "out-2"))
    assert "WRONG_LISTS" in desk.go(*again)[1]
    code, said = desk.go(*again, "--go-on-without-lists")
    assert code == 0 and "6 of 8 accounts and views measured" in said


def test_the_texts_are_the_approved_ones() -> None:
    s.texts(older.TEXTS)
    plan = s.TEXTS["broad-signal-trade-anatomy.md"]
    for name in ("", "-build"):
        file = f"broad-signal-trade-anatomy{name}-approval.md"
        said = (older.TEXTS / file).read_text("utf-8")
        assert plan[0] in said and plan[1] in said


def test_the_self_check_passes() -> None:
    assert "self-check on synthetic data passed" in s.self_check()
