"""`trade-anatomy-v1`, section 1: the eight lists of trades, and whether they are right.

The four saved hand lists are compared with every figure of their old reports. The four
all-hours lists are made again by the unchanged old programs and compared with what
survives of them. Every saved result is calculated once more from the prices. Only then
a path is measured (``broad_anatomy``). If a check of one account and view fails, that
one alone is "not available".
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_check_coins as check
from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research import broad_t1_check as t1
from trading_platform_api.research import broad_t1_ideas_study as ideas
from trading_platform_api.research.broad_anatomy import (
    STOP,
    Case,
    Measured,
    Rows,
    measure,
    rows_of,
)
from trading_platform_api.research.broad_check_coins import _at
from trading_platform_api.research.broad_data import DAY_MS, Market
from trading_platform_api.research.broad_files import stamp
from trading_platform_api.research.broad_hand import BOOK, Member
from trading_platform_api.research.broad_library import Enter
from trading_platform_api.research.broad_table import END_DAY, FIRST_DAY, score, series
from trading_platform_api.research.broad_trades import (
    STRESS,
    Minimums,
    Trade,
    cost_a_side,
    last_close,
)
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
)

D = Decimal
ZERO = D(0)
T1_SEVEN, T1_SIX, BOOK_SEVEN, BOOK_SIX = (
    "T1, seven design coins",
    "T1, six check coins",
    "The shared book (U1, B3, C1), seven design coins",
    "The shared book (U1, B3, C1), six check coins",
)
SEVEN, SIX = ideas.SEVEN, ideas.SIX
DECIDING = (T1_SEVEN, T1_SIX)  # in the hand view
VIEWS = (hs.HAND, hs.ALL_HOURS)
VIEW_NAMES = {hs.HAND: "hand view (his hours)", hs.ALL_HOURS: "all hours, older sizing"}

# ---- the old lists ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    """One account of section 1, as its old report and lists hold it."""

    name: str
    folder: str  # which of the three folders
    report: str
    sha256: str  # of the report; the report names the hashes of its lists
    lists: str  # how the names of its lists begin
    row: str
    form: str
    posted: Mapping[str, tuple[int, str]]  # view -> trades and result, section 1


SOURCES = (
    Source(
        T1_SEVEN,
        SEVEN,
        "hand-report.json",
        "f29c4b81ac21f487af3f597eda06805d20cc43eefb87b333ebde207683e9d450",  # pragma: allowlist secret
        "hand-",
        f"lead: {t1.THE_UNIT}",
        hs.AS_IS,
        {hs.HAND: (759, "1163.446"), hs.ALL_HOURS: (1243, "1564.917")},
    ),
    Source(
        T1_SIX,
        "t1-six",
        "t1-check-coins-result.json",
        "dbb9127ab00a1e2fa89d403298d58416d853b20402b36428547d4ddfd29cd2b8",  # pragma: allowlist secret
        "check-coins-",
        t1.THE_UNIT,
        hs.AS_IS,
        {hs.HAND: (692, "494.613"), hs.ALL_HOURS: (1107, "736.462")},
    ),
    Source(
        BOOK_SEVEN,
        SEVEN,
        "hand-report.json",
        "f29c4b81ac21f487af3f597eda06805d20cc43eefb87b333ebde207683e9d450",  # pragma: allowlist secret
        "hand-",
        check.THE_BOOK,
        hs.AS_IS,
        {hs.HAND: (1393, "282.355"), hs.ALL_HOURS: (2850, "1334.032")},
    ),
    Source(
        BOOK_SIX,
        "book-six",
        "check-coins-result.json",
        "c4b1c9cafed0d4c374b1236df747b4e85469f16e3abd8bba0836fdc7ecf11ecb",  # pragma: allowlist secret
        "check-coins-",
        check.THE_BOOK,
        hs.NOT_FALLING,
        {hs.HAND: (1206, "52.503"), hs.ALL_HOURS: (2269, "362.199")},
    ),
)
LISTS = ("trades", "days")
KEY = ("member", "coin", "side", "signal_time")
Line = Mapping[str, str]


class NotAvailable(ReadOnlyError):
    """A check of one account and view failed. The others go on."""


@dataclass
class Saved:
    """What survives of one account: its rows in the report, and its lists."""

    source: Source
    rows: dict[str, Mapping[str, Any]]  # by view
    trades: dict[str, list[dict[str, str]]]
    days: list[dict[str, str]]


def _of_row(data: bytes, source: Source) -> Iterator[dict[str, str]]:
    with gzip.open(io.BytesIO(data), "rt", encoding="utf-8", newline="") as text:
        for one in csv.DictReader(text):
            if (one["row"], one["form"]) == (source.row, source.form):
                yield one


def read_saved(folder: Path, source: Source) -> Saved:
    for file in (source.report, *(f"{source.lists}{n}.csv.gz" for n in LISTS)):
        if not (folder / file).is_file():
            raise NotAvailable(f"{file} is not there")
    raw = (folder / source.report).read_bytes()
    if hashlib.sha256(raw).hexdigest() != source.sha256:
        raise NotAvailable(f"{source.report} is not the posted report")
    report = json.loads(raw)
    rows = {
        one["view"]: one
        for one in report["rows"]
        if (one["row"], one["form"]) == (source.row, source.form)
    }
    if set(rows) != set(VIEWS):
        raise NotAvailable(f"{source.report} has not one row for each view")
    lists = {}
    for name in LISTS:
        file = f"{source.lists}{name}.csv.gz"
        data = (folder / file).read_bytes()
        if hashlib.sha256(data).hexdigest() != report["tables"][file]:
            raise NotAvailable(f"{file} is not the list of its report")
        lists[name] = list(_of_row(data, source))
    trades = {
        view: [one for one in lists["trades"] if one["view"] == view] for view in VIEWS
    }
    return Saved(source, rows, trades, lists["days"])


def _by_key(lines: Sequence[Line]) -> dict[tuple[str, ...], Line]:
    found = {tuple(one[k] for k in KEY): one for one in lines}
    if len(found) != len(lines):
        raise NotAvailable("a trade stands twice in the list")
    return found


# ---- are the hand lists what their report says ---------------------------------------------------


def _shown(value: Decimal, lines: int, saved: str | None, digits: int = 3) -> bool:
    """Whether a sum of ``lines`` saved nine-decimal numbers is the report's figure."""
    slack = D("0.0000000005") * lines
    return saved in {
        hs._show(one, digits) for one in (value - slack, value, value + slack)
    }


def _sum(lines: Iterable[Line], name: str = "after_costs_1_5x") -> Decimal:
    return sum((D(one[name]) for one in lines), ZERO)


def _belongs(line: Line, by: str) -> bool:
    if by in ("buys", "sells"):
        return line["side"] == ("1" if by == "buys" else "-1")
    kind, _, name = by.partition(" ")
    if kind == "year":
        return line["entry_time"][:4] == name
    column = {"coin": "coin", "BTC": "btc", "market": "market", "member": "member"}
    if kind not in column:
        raise NotAvailable(f"the report has a part that is not known: {by}")
    return line[column[kind]] == name


def check_hand(saved: Saved) -> list[str]:
    """The saved hand list against every figure of its report. Returns what was
    compared; raises, and names what differs."""
    source, row = saved.source, saved.rows[hs.HAND]
    lines, stated = saved.trades[hs.HAND], row["figures"]
    _by_key(lines)
    wrong, done = [], []

    def compare(name: str, same: bool) -> None:
        done.append(name)
        if not same:
            wrong.append(name)

    n = len(lines)
    posted, total = source.posted[hs.HAND]
    compare("the plan's number of trades", n == posted)
    compare("the plan's result", _shown(_sum(lines), n, total))
    compare("trades", n == stated["trades"])
    for name in ("before_costs", "after_costs_1x", "after_costs_1_5x"):
        compare(name, _shown(_sum(lines, name), n, stated[name]))
    above = _sum(lines, "before_costs") - _sum(lines, "market_gave")
    compare("above_the_market", _shown(above, 2 * n, stated["above_the_market"]))
    wins = D(sum(D(one["after_costs_1x"]) > 0 for one in lines))
    rate = hs._show(wins / n, 4) if n else None
    compare("win_rate_1x", rate == stated["win_rate_1x"])
    days: dict[str, dict[int, Decimal]] = {"1.5x": {}, "1x": {}}
    for one in saved.days:
        day = _at(f"{one['day']} 00:00") // DAY_MS
        if day in days[one["costs"]]:
            raise NotAvailable("a day stands twice in the list")
        days[one["costs"]][day] = D(one["usdt"])
    judged = days["1.5x"]
    compare("days, total 1.5x", _near(sum(judged.values(), ZERO), _sum(lines), 9 * n))
    light = sum(days["1x"].values(), ZERO)
    compare("days, total 1x", _near(light, _sum(lines, "after_costs_1x"), 9 * n))
    for name, value in (
        ("score_1_5x", score(series(judged, FIRST_DAY, END_DAY))),
        ("largest_fall_1_5x", hs._fall(judged)),
    ):
        # Rounding of the days moves these two by far less than their last digit.
        shown = stated[name]
        fits = (value is None) == (shown is None) and (
            value is None or abs(value - D(shown)) <= D("0.000501")
        )
        compare(name, fits)
    booked: dict[str, list[Decimal]] = defaultdict(list)
    for day, value in judged.items():
        booked[stamp(day * DAY_MS)[:4]].append(value)
    for y, value in row["years"].items():
        part = booked.get(y, [])
        compare(f"booked in {y}", _shown(sum(part, ZERO), len(part), value))
    for one, value in row["types"].items():
        members = [t for t in lines if t["btc"] == one]
        compare(f"BTC {one}", _shown(_sum(members), len(members), value))
    for one in row["by"]:
        by = one["by"]
        members = [t for t in lines if _belongs(t, by)]
        if "trades" in one:
            compare(f"{by}, trades", len(members) == one["trades"])
        if not by.startswith("year "):  # a year's result is by the day booked, above
            shown = one["after_costs_1_5x"]
            compare(by, _shown(_sum(members), len(members), shown))
    if wrong:
        raise NotAvailable(f"differs from its report: {'; '.join(wrong)}")
    return done


def _near(one: Decimal, other: Decimal, lines: int) -> bool:
    return abs(one - other) <= D("0.000000001") * (lines + 1)


# ---- the all-hours lists, made again ---------------------------------------------------------------


@dataclass(frozen=True)
class Remade:
    """An all-hours row by the old program, with the trades behind its lines."""

    row: hs.Row
    lines: list[dict[str, str]]
    trades: list[Trade]


class _Last(hs._Lines):
    """A list that is not written: only the line just added is looked at."""

    last: Mapping[str, Any]

    def add(self, line: Mapping[str, Any]) -> None:
        self.last = line


class _Kept(hs.Study):
    """The old-years table's own study. It also keeps the trades of an all-hours row."""

    def __init__(
        self,
        market: Market,
        minimums: Mapping[str, Minimums],
        say: Callable[[str], None],
    ) -> None:
        super().__init__(market, minimums, say)
        self.trades = self.newest = _Last()
        self.begin()

    def begin(self) -> None:
        self.lines_kept: list[dict[str, str]] = []
        self.trades_kept: list[Trade] = []

    def _old_line(
        self, same: Mapping[str, Any], member: Member, t: Trade, places: int
    ) -> None:
        super()._old_line(same, member, t, places)
        line = self.newest.last  # as a csv file holds it
        self.lines_kept.append(
            {k: "" if v is None else str(v) for k, v in line.items()}
        )
        self.trades_kept.append(t)


class _Six(_Kept, check.CheckStudy):
    pass


def studies(
    markets: Mapping[str, Market],
    minimums: Mapping[str, Minimums],
    say: Callable[[str], None],
) -> dict[str, _Kept]:
    return {
        SEVEN: _Kept(markets[SEVEN], minimums, say),
        SIX: _Six(markets[SIX], minimums, say),
    }


def remake(study: _Kept, source: Source) -> Remade:
    """The all-hours row once more, by the program, rules, sizing and order of signals
    of its old run."""
    study.begin()
    if source.name in DECIDING:
        members = [t1.the_unit(study.market)]
    else:
        members = check.the_members(study.market)

    def rule(member: Member, now: int, enter: Enter) -> bool:
        if source.name == T1_SIX:  # its read left out what could not run 10 days
            return not t1.too_late(member, now, study.tools.end)
        if source.name == BOOK_SEVEN:  # the form belonged to the member, not to the row
            return study.allows(hs.NOT_FALLING, member.timeframe, now, enter)
        return True

    row = study.old(source.row, "", source.form, members, rule, keep=True)
    if source.name == T1_SIX:  # as that read's own report shows it
        row.by = [one for one in row.by if not one["by"].startswith("member ")]
    return Remade(row, study.lines_kept, study.trades_kept)


def _flat(row: Mapping[str, Any]) -> dict[str, Any]:
    found = {f"figure {name}": value for name, value in row["figures"].items()}
    found |= {f"year {name}": value for name, value in row["years"].items()}
    found |= {f"BTC type {name}": value for name, value in row["types"].items()}
    for one in row["by"]:
        for name, value in one.items():
            if name != "by":
                found[f"{one['by']}: {name}"] = value
    return found


def check_remade(made: Remade, saved: Saved) -> list[str]:
    """Every surviving figure of the row, and every field of every surviving trade."""
    row, source = made.row, saved.source
    here = {
        "figures": row.figures,
        "years": {str(y): hs._show(value, 3) for y, value in row.years.items()},
        "types": {one: hs._show(value, 3) for one, value in row.types.items()},
        "by": row.by,
    }
    mine, theirs = (
        _flat(json.loads(json.dumps(here))),
        _flat(saved.rows[hs.ALL_HOURS]),
    )
    wrong = [
        name
        for name in sorted(mine.keys() | theirs.keys())
        if mine.get(name) != theirs.get(name)
    ]
    posted, total = source.posted[hs.ALL_HOURS]
    done = [*sorted(theirs), "the plan's number of trades", "the plan's result"]
    if len(made.lines) != posted:
        wrong.append(done[-2])
    if hs._show(row.total, 3) != total:
        wrong.append(done[-1])
    ours, lines = _by_key(made.lines), saved.trades[hs.ALL_HOURS]
    if lines:
        known = _by_key(lines)
        fields: Counter[str] = Counter()
        fields["trades only in the remade list"] = len(ours.keys() - known.keys())
        fields["trades only in the saved list"] = len(known.keys() - ours.keys())
        for key in ours.keys() & known.keys():
            one, other = ours[key], known[key]
            for name in one.keys() | other.keys():
                fields[f"trade field {name}"] += one.get(name, "") != other.get(
                    name, ""
                )
        wrong += [f"{name} ({n})" for name, n in sorted(fields.items()) if n]
        done.append(f"every field of {len(lines)} saved trades")
    if wrong:
        raise NotAvailable(f"the remade list differs: {'; '.join(wrong)}")
    return done


# ---- cases --------------------------------------------------------------------------------------------


def _case(
    row: int,
    line: Line,
    quantity: Decimal,
    price_in: Decimal,
    price_out: Decimal,
) -> Case:
    if line.get("hedge"):
        raise NotAvailable("a trade with two legs has no path of its own")
    return Case(
        row=row,
        member=line["member"],
        coin=line["coin"],
        side=int(line["side"]),
        signal=_at(line["signal_time"]),
        entry=_at(line["entry_time"]),
        out=_at(line["exit_time"]),
        why=line["exit"],
        quantity=quantity,
        price_in=price_in,
        price_out=price_out,
        risk=D(line["risk"]),
        end=D(line["after_costs_1_5x"]),
    )


def hand_cases(lines: Sequence[Line]) -> list[Case]:
    return [
        _case(
            place,
            one,
            *(D(one[name]) for name in ("quantity", "price_in", "price_out")),
        )
        for place, one in enumerate(lines, 1)
    ]


def remade_cases(made: Remade, places: int, rows: Mapping[str, Rows]) -> list[Case]:
    """With the three fields that no old list holds: the entry price of the candle, the
    share of the book divided by it, and the exit price that gives the price result."""
    found, per = [], BOOK / places
    for place, (line, t) in enumerate(zip(made.lines, made.trades, strict=True), 1):
        coin = rows[t.coin]
        paid = coin.price(coin.tape.open[coin.tape.index(t.entry)])
        got = paid * (1 + t.side * t.gross)
        found.append(_case(place, line, per / paid, paid, got.quantize(D("1e-9"))))
    return found


def check_prices(
    cases: Sequence[Case], lines: Sequence[Line], rows: Mapping[str, Rows]
) -> str:
    """Every saved result once more, from the prices, the quantity, the costs and the
    funding file; and the prices in the candles."""
    wrong: Counter[str] = Counter()
    for case, line in zip(cases, lines, strict=True):
        coin = rows[case.coin]
        tape = coin.tape
        a, b = tape.index(case.entry), tape.index(case.out)
        if not (tape.held(a) and tape.held(b)):
            wrong["a candle at the entry or exit"] += 1
            continue
        wrong["entry price"] += case.price_in != coin.price(tape.open[a])
        opened, high, low = (coin.price(p[b]) for p in (tape.open, tape.high, tape.low))
        inside = low - D("1e-9") <= case.price_out <= high + D("1e-9")
        wrong["exit price"] += not (
            inside if case.why == STOP else case.price_out == opened
        )
        q = case.quantity
        gross = case.side * q * (case.price_out - case.price_in)
        costs = cost_a_side(case.coin) * q * (case.price_in + case.price_out)
        paid = coin.funding(case, case.out)
        for name, value in (
            ("before_costs", gross),
            ("cost_1x", costs),
            ("funding", paid),
            ("after_costs_1x", gross + paid - costs),
            ("after_costs_1_5x", gross + paid - STRESS * costs),
        ):
            # The exit price has nine decimals, and so has the result.
            wrong[name] += abs(value - D(line[name])) > D("1e-9") * (q + 1)
    if any(wrong.values()):
        named = "; ".join(f"{name} ({n})" for name, n in sorted(wrong.items()) if n)
        raise NotAvailable(f"the candles do not give back the saved trades: {named}")
    return f"{len(cases)} results from the prices, costs and funding"


def booked(
    cases: Sequence[Case], rows: Mapping[str, Rows]
) -> dict[str, dict[int, Decimal]]:
    """What each UTC day adds, by the hand view's own way: the entry's costs on its day,
    then each day's end, then the rest on the day of the exit."""
    found: dict[str, dict[int, Decimal]] = {
        "1.5x": defaultdict(Decimal),
        "1x": defaultdict(Decimal),
    }
    for case in cases:
        coin, cost = rows[case.coin], cost_a_side(case.coin) * case.quantity
        before = ZERO
        steps: list[tuple[int, Decimal]] = []
        for end in range(
            case.entry - case.entry % DAY_MS + DAY_MS, case.out + 1, DAY_MS
        ):
            price = coin.price(last_close(coin.tape, end))
            value = case.side * case.quantity * (price - case.price_in)
            # A payment at the day's end belongs to the next day.
            value += coin.funding(case, end - 1)
            steps.append((end // DAY_MS - 1, value - before))
            before = value
        whole = case.side * case.quantity * (case.price_out - case.price_in)
        steps.append(
            (case.out // DAY_MS, whole + coin.funding(case, case.out) - before)
        )
        for name, stress in (("1.5x", STRESS), ("1x", D(1))):
            days = found[name]
            days[case.entry // DAY_MS] -= stress * cost * case.price_in
            days[case.out // DAY_MS] -= stress * cost * case.price_out
            for day, value in steps:
                days[day] += value
    return found


def check_days(
    cases: Sequence[Case], saved: Sequence[Line], rows: Mapping[str, Rows]
) -> str:
    mine = booked(cases, rows)
    slack = D("1e-9") * (max((c.quantity for c in cases), default=ZERO) * 30 + 1)
    known = {
        (one["costs"], _at(f"{one['day']} 00:00") // DAY_MS): D(one["usdt"])
        for one in saved
    }
    ours = {(name, day): v for name, days in mine.items() for day, v in days.items()}
    wrong = len(known.keys() ^ ours.keys()) + sum(
        abs(known[at] - ours[at]) > slack for at in known.keys() & ours.keys()
    )
    if wrong:
        raise NotAvailable(f"{wrong} lines of the daily list are not given back")
    return f"{len(known)} lines of the daily list"


# ---- one account and view -----------------------------------------------------------------------------


@dataclass
class View:
    account: str
    view: str
    label: str
    checked: list[str] = field(default_factory=list)
    not_checked: tuple[str, ...] = ()
    why_not: str | None = None  # why it is not available
    lines: list[dict[str, str]] = field(default_factory=list)
    trades: list[Measured] = field(default_factory=list)

    @property
    def name(self) -> str:
        return f"{self.account}, {VIEW_NAMES[self.view]}"


SAVED_LIST = "the saved list"
FILLED = (
    "the saved list; its entry price, exit price and quantity were never saved:"
    " reconstructed, not verified"
)
AGGREGATE = "aggregate-checked reconstruction"
NOT_OF_A_TRADE = (
    "the report's numbers of signals and skipped signals and its largest position and"
    " risk on a side: they are not sums of the trades",
)
NOT_POSSIBLE = (
    "trade by trade: no list of these trades survives",
    "entry price, exit price and quantity: never saved",
)


def the_views(
    markets: Mapping[str, Market],
    minimums: Mapping[str, Minimums],
    folders: Mapping[str, Path],
    sources: Sequence[Source] = SOURCES,
    say: Callable[[str], None] = lambda text: None,
) -> list[View]:
    """All eight, checked. A path is measured only after every check."""
    made = studies(markets, minimums, say)
    rows = {name: rows_of(study.tools) for name, study in made.items()}
    found: list[tuple[View, list[Case], Mapping[str, Rows]]] = []
    for source in sources:
        group = SEVEN if source.folder == SEVEN else SIX
        study, of_coin = made[group], rows[group]
        hand = View(source.name, hs.HAND, SAVED_LIST, not_checked=NOT_OF_A_TRADE)
        whole = View(source.name, hs.ALL_HOURS, AGGREGATE if group == SEVEN else FILLED)
        whole.not_checked = NOT_POSSIBLE if group == SEVEN else NOT_POSSIBLE[1:]
        cases: dict[str, list[Case]] = {}
        try:
            saved = read_saved(folders[source.folder], source)
        except NotAvailable as exc:
            hand.why_not = whole.why_not = str(exc)
            found += [(hand, [], of_coin), (whole, [], of_coin)]
            continue
        try:
            hand.checked = check_hand(saved)
            hand.lines = saved.trades[hs.HAND]
            cases[hs.HAND] = hand_cases(hand.lines)
            hand.checked.append(check_prices(cases[hs.HAND], hand.lines, of_coin))
            hand.checked.append(check_days(cases[hs.HAND], saved.days, of_coin))
        except ReadOnlyError as exc:
            hand.why_not = str(exc)
        try:
            if (group == SIX) != bool(saved.trades[hs.ALL_HOURS]):
                raise NotAvailable(
                    "the surviving list is not the one that the plan names"
                )
            again = remake(study, source)
            whole.checked = check_remade(again, saved)
            whole.lines = again.lines
            places = study.tools.slots
            if source.name not in DECIDING:
                places *= len(check.MEMBERS)
            cases[hs.ALL_HOURS] = remade_cases(again, places, of_coin)
            whole.checked.append(
                check_prices(cases[hs.ALL_HOURS], whole.lines, of_coin)
            )
        except ReadOnlyError as exc:
            whole.why_not = str(exc)
        for one in (hand, whole):
            found.append((one, [] if one.why_not else cases[one.view], of_coin))
            say(f"{one.name}: {one.why_not or 'checked'}")
    for view, listed, coins in found:
        view.trades = [measure(case, coins[case.coin]) for case in listed]
        if listed:
            say(f"{view.name}: {len(listed):,} paths")
    return [view for view, _, _ in found]
