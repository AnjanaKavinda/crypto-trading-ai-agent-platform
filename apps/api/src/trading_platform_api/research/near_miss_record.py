"""``near-miss-paper-record-v1``: four near misses followed on paper, on new days only.

Text: ``claude-question:near-miss-paper-record-v1`` (issuecomment-8136189481), approved
in ``owner-answer:confirmation-m6-near-miss`` (issuecomment-8136922521). Three readings
were answered by the owner in ``owner-answer:near-miss-record-readings``
(issuecomment-8139698448): the pair's R2 takes the R2 member's hold; an open trade's
daily value carries only the entry cost it paid; the start is the next 00:00 UTC after
the freeze record is written.

- **The group:** M6 on 4h (both sides), T5 on 4h, R2 on 1h and ``BOOK T`` on 1D (T3 and
  T5 at their default holds), four equal shares, the seven design coins, the standard
  stop, the study's costs. The rules are the library's own, run by the engine of
  ``broad-signal-study-v1`` (``broad_trades``), imported and not changed.
- **Holds:** a single rule takes the hold that the approved final-hold rule gives on the
  data before 2025 (``broad_table.unit``). The freeze command works it out and writes it
  in the freeze record, whose sha256 is posted on #516 before the start. Nobody types a
  hold.
- **Three lines beside it, for information only:** M6's buys on 4h for 10 days; half M6's
  buys and half R2 on 1h; T5 on 1D, buys only, 5 days. Never judged, never promoted.
- **Start and warm-up:** the group starts flat at the start named in the freeze record.
  The candles of the 150 days before it are read for the indicators only: no trade is
  taken in them, no result is stored and nothing from them is shown.
- **Daily value** at each UTC day's end: closed trades after 1.5x fee and slippage and
  funding as settled; an open trade at the day's last close with its funding, less the
  1.5x entry cost it paid. Each trade is one seventh of its member's share.
- **The stop:** the group ends for good at a day's end at or below 75% of its highest
  daily value (the start included). Open trades are closed at the next 15m open, with
  1.5x costs. A stopped or discontinued group cannot pass.

"Near miss — followed on paper, nothing passed" is in every answer. SIMULATED: no order
path, no exchange keys, no size advice, no verdict, qualification or execution authority.
The 24-month judgement and the counted trial are not computed here.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research.broad_books import books_of
from trading_platform_api.research.broad_data import (
    DAY_MS,
    PRICE_DIGITS,
    QUARTER,
    Limits,
    Market,
    coin_data,
)
from trading_platform_api.research.broad_files import DESIGN_COINS
from trading_platform_api.research.broad_library import LONG, Enter, Signal
from trading_platform_api.research.broad_market import Baseline
from trading_platform_api.research.broad_table import Bench, unit
from trading_platform_api.research.broad_trades import (
    ENTRY_DELAY,
    STRESS,
    Column,
    Minimums,
    Said,
    Tools,
    Trade,
    _Leg,
    cost_a_side,
    in_owner_hours,
    last_close,
    listen,
    make_trade,
)
from trading_platform_api.research.forward import add_months
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.read_only_report import ReadOnlyError
from trading_platform_api.research.report import StudyError

D = Decimal
ISSUE = "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516"
RECORD_ID = "near-miss-paper-record-v1"
LABEL = "Near miss — followed on paper, nothing passed"
TEXT = f"{ISSUE}#issuecomment-8136189481"
# Named so that .gitattributes keeps its line ends (docs/research/data/broad-signal-*.md).
TEXT_FILE = "broad-signal-near-miss-paper-record-v1.md"
# sha256 of the comment body as `gh api ... --jq .body` prints it (the approval names it).
TEXT_SHA256 = "dfca687b7b26caf8c78c0b5073423688d99bd86b5b1497121f2eb1148524145a"  # pragma: allowlist secret
APPROVAL = f"{ISSUE}#issuecomment-8136922521"
APPROVAL_FILE = "broad-signal-sealed-m6-approval.md"  # the same comment, pinned already
READINGS = f"{ISSUE}#issuecomment-8139698448"
COINS = DESIGN_COINS
SLOTS = 7  # a trade is one seventh of its member's share (seven design coins)
WARM_UP_DAYS = 150
STOP_LEVEL = D("0.75")
REVIEW_MONTHS, JUDGEMENT_MONTHS = 12, 24
FOLDER = "near-miss-paper-record"
FREEZE_FILE = "freeze.json"
RUNS_FILE = "runs.jsonl"
TOO_LATE = "too late for this hold"  # broad_trades: the hold runs past the data
# The owner's word to end the record (section 4), added by a reviewed PR:
# (00:00 UTC ISO date at which it ends, #516 address). Final.
DISCONTINUED: tuple[tuple[str, str], ...] = ()
ONE = D(1)
LIMITATIONS = (
    "Paper record, not a test of any member: only the group is judged, once, after "
    "24 months, at 1.5x costs. That judgement is a counted trial entered in the trial "
    "ledger when the record starts; it is not computed by this version.",
    "Trades are the engine's of broad-signal-study-v1: entry at the 15m open 15 "
    "minutes after the signal candle, the standard stop, 5 bps fee and 3 bps (BTC, "
    "ETH) or 5 bps slippage a side at 1.5x, funding as settled. Modelled fills, not "
    "exchange fills.",
    "Daily value: closed trades after costs; an open trade at the day's last close "
    "with its funding, less the 1.5x entry cost it paid (owner-answer:"
    "near-miss-record-readings). Shares of the starting book, not compounded.",
    "Above the market: before costs, closed trades only, against each coin's mean "
    "1h move in each hour's own calendar year, counted from the start (the "
    "engine's method). It moves while the current year runs.",
    "The 150 days before the start are read for the indicators only.",
)


# ---- what is followed -----------------------------------------------------------------


@dataclass(frozen=True)
class Leg:
    """One signal on one timeframe inside a book."""

    code: str
    timeframe: str
    side: int | None  # None: both sides
    hold: str  # "final": the freeze record's; "default"; or a column name ("240h")
    share: Decimal  # of its book
    unit: str = ""  # the freeze record's unit whose final hold it takes


@dataclass(frozen=True)
class Book:
    key: str
    name: str
    legs: tuple[Leg, ...]


FINAL_UNITS = {"M6 4h": ("M6", "4h"), "T5 4h": ("T5", "4h"), "R2 1h": ("R2", "1h")}
HALF = D("0.5")
MEMBERS = (
    Book(
        "m6-4h", "M6 on 4h, both sides", (Leg("M6", "4h", None, "final", ONE, "M6 4h"),)
    ),
    Book("t5-4h", "T5 on 4h", (Leg("T5", "4h", None, "final", ONE, "T5 4h"),)),
    Book("r2-1h", "R2 on 1h", (Leg("R2", "1h", None, "final", ONE, "R2 1h"),)),
    Book(
        "book-t-1d",
        "BOOK T on 1D (T3 and T5)",
        (
            Leg("T3", "1d", None, "default", HALF),
            Leg("T5", "1d", None, "default", HALF),
        ),
    ),
)
LINES = (
    Book(
        "m6-4h-buys",
        "M6 on 4h, buys only, 10 days",
        (Leg("M6", "4h", LONG, "240h", ONE),),
    ),
    Book(
        "pair",
        "Half M6's buys on 4h (10 days), half R2 on 1h",
        (
            Leg("M6", "4h", LONG, "240h", HALF),
            Leg("R2", "1h", None, "final", HALF, "R2 1h"),
        ),
    ),
    Book(
        "t5-1d-buys",
        "T5 on 1D, buys only, 5 days",
        (Leg("T5", "1d", LONG, "120h", ONE),),
    ),
)


def signal(code: str) -> Signal:
    return next(one for one in library.LIBRARY if one.code == code)


def _spec(column: Column) -> dict[str, Any]:
    return {
        "name": column.name,
        "hours": column.hours,
        "stop_hours": column.stop_hours,
        "own": column.own,
        "own_stop": column.own_stop,
        "long_trend": column.long_trend,
    }


def _book_t() -> None:
    members = books_of(library.LIBRARY).get(("T", "1d"))
    if members != ("T3", "T5"):
        raise StudyError(f"BOOK T on 1D is not T3 and T5 in the library: {members}")


# ---- the freeze record (data before 2025) ---------------------------------------------


def next_midnight(now: datetime) -> datetime:
    day = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return day + timedelta(days=1)


def frozen_holds(market: Market) -> dict[str, dict[str, Any]]:
    """The approved final-hold rule on the screen's data before 2025: the engine's own
    output for each single rule (``broad_table.unit``), and BOOK T's default holds.
    Refuses if no hold keeps to the cost cap: that goes back to the owner."""
    _book_t()
    tools = Tools(market)
    found: dict[str, dict[str, Any]] = {}
    for name, (code, timeframe) in FINAL_UNITS.items():
        one = signal(code)
        said = listen(market, [one], timeframe)[code]
        bench = Bench(tools, one, timeframe, said)
        chosen = unit(bench)
        hold = None if chosen.final is None else chosen.final.name
        if hold is None:
            raise ReadOnlyError(
                f"NO_FINAL_HOLD: no hold of {name} keeps to the cost cap; back to the owner"
            )
        column = next(c for c in bench.columns if c.name == hold)
        found[name] = {"rare": chosen.rare, "column": _spec(column)}
    defaults = {}
    for leg in MEMBERS[3].legs:
        bench = Bench(tools, signal(leg.code), leg.timeframe, Said())
        defaults[f"{leg.code} {leg.timeframe}"] = _spec(bench.default)
    return {"final_holds": found, "book_t_default_holds": defaults}


def freeze_facts(
    holds: Mapping[str, Mapping[str, Any]],  # ``frozen_holds``
    minimums: Mapping[str, Minimums],
    read_on: str,
    *,
    now: datetime,
    commit: str,
    files_sha256: str,
    rules_sha256: str,
) -> dict[str, Any]:
    _book_t()
    if set(COINS) - set(minimums):
        raise ReadOnlyError("WRONG_RULES: a design coin is missing")
    start = next_midnight(now)
    return {
        "record_id": RECORD_ID,
        "label": LABEL,
        "text": TEXT,
        "text_sha256": TEXT_SHA256,
        "approval": APPROVAL,
        "readings": READINGS,
        "start": _iso_ms(_ms(start)),
        "warm_up_from": _iso_ms(_ms(start - timedelta(days=WARM_UP_DAYS))),
        "coins": list(COINS),
        "members": [_book_facts(book) for book in MEMBERS],
        "lines": [_book_facts(book) for book in LINES],
        "final_holds": dict(holds["final_holds"]),
        "book_t_default_holds": dict(holds["book_t_default_holds"]),
        "costs": "1.5x fee and slippage, funding as settled",
        "stop_level": str(STOP_LEVEL),
        "first_review": _iso_ms(_ms(add_months(start, REVIEW_MONTHS))),
        "judgement": _iso_ms(_ms(add_months(start, JUDGEMENT_MONTHS))),
        "order_minimums": {
            coin: {
                "notional": str(minimums[coin].notional),
                "step": str(minimums[coin].step),
                "quantity": str(minimums[coin].quantity),
            }
            for coin in COINS
        },
        "order_minimums_read_on": read_on,
        "order_minimums_sha256": rules_sha256,
        "file_check_sha256": files_sha256,
        "code_commit": commit,
        "written_at": now.astimezone(UTC).isoformat().replace("+00:00", "Z"),
    }


def _book_facts(book: Book) -> dict[str, Any]:
    return {
        "key": book.key,
        "name": book.name,
        "legs": [
            {
                "signal": leg.code,
                "timeframe": leg.timeframe,
                "side": "both" if leg.side is None else "buys",
                "hold": leg.unit or leg.hold,
                "share_of_book": str(leg.share),
            }
            for leg in book.legs
        ],
    }


def freeze_bytes(facts: Mapping[str, Any]) -> bytes:
    return (json.dumps(facts, indent=1, sort_keys=True) + "\n").encode()


@dataclass(frozen=True)
class Frozen:
    facts: Mapping[str, Any]
    sha256: str
    start: int
    warm_up_from: int
    columns: Mapping[str, Mapping[str, Any]]  # unit -> column spec
    minimums: Mapping[str, Minimums]


def read_freeze(raw: bytes) -> Frozen:
    """The freeze record as written by ``near-miss-freeze`` (raises if it is not one)."""
    facts = json.loads(raw)
    if (
        facts.get("record_id") != RECORD_ID
        or facts.get("text_sha256") != TEXT_SHA256
        or facts.get("approval") != APPROVAL
        or facts.get("coins") != list(COINS)
        or set(facts.get("final_holds", {})) != set(FINAL_UNITS)
    ):
        raise StudyError("The freeze record is not one of near-miss-paper-record-v1.")
    start = _parse(facts["start"])
    warm = _parse(facts["warm_up_from"])
    if start % DAY_MS or start - warm != WARM_UP_DAYS * DAY_MS:
        raise StudyError(
            "The freeze record's start or warm-up is not as the text says."
        )
    columns = {name: one["column"] for name, one in facts["final_holds"].items()}
    columns |= dict(facts["book_t_default_holds"])
    minimums = {
        coin: Minimums(D(one["notional"]), D(one["step"]), D(one["quantity"]))
        for coin, one in facts["order_minimums"].items()
    }
    return Frozen(
        facts, hashlib.sha256(raw).hexdigest(), start, warm, columns, minimums
    )


# ---- the inputs -------------------------------------------------------------------------


@dataclass(frozen=True)
class CoinRows:
    """One coin's validated rows (``futures_api.load_dataset``), from the warm-up on."""

    quarters: Sequence[Sequence[str]]  # 15m perpetual klines
    hours: Sequence[Sequence[str]]  # 1h perpetual klines
    funding: Sequence[tuple[int, Decimal]]
    fetched_at: str | None = None


def load_inputs(folder: Path) -> dict[str, CoinRows]:
    from trading_platform_api.futures_api import load_dataset

    found = {}
    for coin in COINS:
        quarters = load_dataset(folder, coin, "klines", "15m")
        hours = load_dataset(folder, coin, "klines", "1h")
        funding = load_dataset(folder, coin, "funding")
        found[coin] = CoinRows(
            quarters.rows,
            hours.rows,
            tuple((int(r[0]), D(r[1])) for r in funding.rows),
            min(quarters.fetched_at, hours.fetched_at, funding.fetched_at),
        )
    return found


def read_runs(folder: Path) -> list[datetime]:
    path = folder / RUNS_FILE
    if not path.is_file():
        return []
    runs = []
    for line in path.read_text("utf-8").splitlines():
        moment = datetime.fromisoformat(json.loads(line)["ran_at"])
        if moment.tzinfo is None:
            raise ValueError("runs.jsonl needs UTC times")
        runs.append(moment.astimezone(UTC))
    return runs


def covered_end(rows: CoinRows) -> int:
    """The last day end D the rows let the record value: 15m candles to D + 30 minutes
    (the candle at D + 15 minutes is the next open of section 4 and ends a check of
    every open trade), 1h candles to D, and the settlement at D."""
    if not (rows.quarters and rows.hours and rows.funding):
        return 0
    quarters_to = int(rows.quarters[-1][0]) + QUARTER
    hours_to = int(rows.hours[-1][0]) + HOUR_MS
    return _floor_day(min(quarters_to - 2 * QUARTER, hours_to, rows.funding[-1][0]))


def build_market(rows: Mapping[str, CoinRows], frozen: Frozen, end: int) -> Market:
    """The engine's market for a record valued to the day end ``end``. Rows before the
    warm-up and after ``end`` (15m: after the candle at ``end`` + 15 minutes) are not
    handed to it; no trade can start before the start (``Limits.start``)."""
    cut = end + 2 * QUARTER
    limits = Limits(COINS, frozen.start, cut)
    coins = {}
    for coin in COINS:
        one = rows[coin]
        coins[coin] = coin_data(
            coin,
            (
                list(r[:6])
                for r in one.quarters
                if frozen.warm_up_from <= int(r[0]) < cut
            ),
            (list(r[:6]) for r in one.hours if frozen.warm_up_from <= int(r[0]) < end),
            ((at, rate) for at, rate in one.funding if frozen.warm_up_from <= at < cut),
            limits=limits,
        )
    return Market(coins, False, {}, limits=limits)


# ---- trades ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Held:
    """A trade of a book, with its part of the book."""

    trade: Trade
    weight: Decimal
    book: str
    leg: Leg
    open: bool  # its hold runs past the record's last day end


def is_open_at(held: Held, end: int) -> bool:
    return held.open or held.trade.out >= end


def _column(bench: Bench, leg: Leg, frozen: Frozen) -> Column:
    if leg.hold == "final":
        wanted = frozen.columns[leg.unit]
    elif leg.hold == "default":
        wanted = frozen.columns[f"{leg.code} {leg.timeframe}"]
    else:
        wanted = None
    name = wanted["name"] if wanted is not None else leg.hold
    column = next((c for c in bench.columns if c.name == name), None)
    if leg.hold == "default" and column != bench.default:
        column = None
    if column is None or (wanted is not None and _spec(column) != dict(wanted)):
        raise StudyError(
            f"NOT_AS_FROZEN: {leg.code} {leg.timeframe} has no hold {name} as frozen."
        )
    return column


def _probe(
    tools: Tools,
    now: int,
    enter: Enter,
    column: Column,
    leaves: Sequence[int],
    end: int,
) -> Trade:
    """A trade whose hold runs past the data, checked by the engine itself up to the
    15m open after ``end``: the same column cut short. What ends it before then
    (stop, target, own exit) ends the real trade identically; otherwise it is open,
    and its day-end marks to ``end`` are the real ones."""
    entry = now + ENTRY_DELAY
    # Never longer than the rule's own hold: with that hold the engine said "too late".
    longest = min((end + QUARTER - entry) // HOUR_MS, column.hours - 1)
    for hours in range(longest, 0, -1):
        cut = Column(hours, column.stop_hours, column.own, column.own_stop)
        made = make_trade(tools, now, enter, cut, stopped=True, leaves=leaves)
        if isinstance(made, Trade):
            return made
    raise StudyError(f"No candle after the entry of {enter.coin} at {_iso_ms(entry)}.")


def leg_trades(
    market: Market,
    tools: Tools,
    said: Said,
    leg: Leg,
    column: Column,
    end: int,
    *,
    owner_hours: bool,
    baseline: Baseline,
    book: str,
) -> tuple[list[Held], dict[str, int]]:
    """``broad_trades.cell`` for one leg, signals before ``end`` only, with the trades
    still open at ``end``: one open trade per coin, a coin blocked while it is open."""
    if leg.side is not None and leg.side not in (LONG, -LONG):
        raise StudyError("A leg's side is long, short or both.")
    weight = leg.share / SLOTS
    bench = Bench(tools, signal(leg.code), leg.timeframe, said, baseline)
    make = bench.maker(column, True)
    found: list[Held] = []
    not_traded: dict[str, int] = defaultdict(int)
    free: dict[str, int] = {}
    for place, (now, enter) in enumerate(said.enters):
        if now >= end:
            break
        if leg.side is not None and enter.side != leg.side:
            continue
        if owner_hours and not in_owner_hours(now):
            continue
        if enter.hedge is not None:
            raise StudyError("A hedged trade is not in this record.")
        if now + ENTRY_DELAY < free.get(enter.coin, 0):
            not_traded["a trade was open"] += 1
            continue
        made = make(place)
        still = False
        if made == TOO_LATE:
            leaves = said.leaves.get((enter.coin, enter.side), ())
            made = _probe(tools, now, enter, column, leaves, end)
            object.__setattr__(made, "market", baseline.of(made))
            still = made.why == "time"
        if isinstance(made, str):
            not_traded[made] += 1
            continue
        found.append(Held(made, weight, book, leg, still))
        free[enter.coin] = 2**62 if still else made.free
    return found, dict(not_traded)


def close_at(tools: Tools, baseline: Baseline, held: Held, at: int, why: str) -> Held:
    """Section 4: an open trade closed at the 15m open at ``at``, with costs. A missing
    candle there: the last known price."""
    trade = held.trade
    leg = _Leg(tools, trade.coin, trade.side, trade.entry)
    index = leg.tape.index(at)
    price = D(
        leg.tape.open[index] if leg.tape.held(index) else last_close(leg.tape, at)
    )
    first = trade.entry - trade.entry % DAY_MS + DAY_MS
    marks = tuple(m for k, m in enumerate(trade.marks) if first + k * DAY_MS <= at)
    closed = Trade(
        coin=trade.coin,
        side=trade.side,
        now=trade.now,
        entry=trade.entry,
        out=at,
        free=at + QUARTER,
        why=why,
        gross=trade.side * (price / leg.price - 1),
        cost_in=trade.cost_in,
        cost_out=cost_a_side(trade.coin) * price / leg.price,
        funding=leg.paid(at, True),
        risk=trade.risk,
        marks=marks,
        small=trade.small,
    )
    object.__setattr__(closed, "market", baseline.of(closed))
    return Held(closed, held.weight, held.book, held.leg, False)


# ---- values -------------------------------------------------------------------------


def changes(helds: Iterable[Held], stress: Decimal, end: int) -> dict[int, Decimal]:
    """UTC day -> change of the book's value over that day (``broad_table.drawdown``'s
    method): open trades at each day's end less the entry cost paid, a trade's whole
    result on the day it ends. Shares of the starting book."""
    change: dict[int, Decimal] = defaultdict(Decimal)
    for held in helds:
        trade, weight = held.trade, held.weight
        settled = not is_open_at(held, end)
        if not trade.marks:
            if settled:
                change[trade.out // DAY_MS] += weight * trade.net(stress)
            continue
        day, before, paid = trade.entry // DAY_MS, D(0), stress * trade.cost_in
        for mark in trade.marks:
            change[day] += weight * (mark - paid - before)
            before = mark - paid
            day += 1
        if settled:
            change[trade.out // DAY_MS] += weight * (trade.net(stress) - before)
    return change


def values(
    change: Mapping[int, Decimal], start: int, end: int
) -> list[tuple[int, Decimal]]:
    """The value at each day end after the start, the start being 1."""
    value, found = ONE, []
    for day in range(start // DAY_MS, end // DAY_MS):
        value += change.get(day, D(0))
        found.append(((day + 1) * DAY_MS, value))
    return found


def largest_fall(series: Sequence[tuple[int, Decimal]]) -> Decimal:
    """From the highest day end, the start included, in shares of the starting book."""
    peak, deepest = ONE, D(0)
    for _, value in series:
        peak = max(peak, value)
        deepest = max(deepest, peak - value)
    return deepest


def stop_day(series: Sequence[tuple[int, Decimal]]) -> int | None:
    """The first day end at or below 75% of the highest day end so far."""
    peak = ONE
    for at, value in series:
        peak = max(peak, value)
        if value <= STOP_LEVEL * peak:
            return at
    return None


# ---- the record ----------------------------------------------------------------------


@dataclass
class Run:
    """Every book's trades for both views, valued to ``end``."""

    market: Market
    tools: Tools
    baseline: Baseline
    end: int
    trades: dict[tuple[str, bool], list[Held]]  # (book key, owner's hours)
    not_traded: dict[str, dict[str, int]]


def replay(rows: Mapping[str, CoinRows], frozen: Frozen, end: int) -> Run:
    _book_t()
    market = build_market(rows, frozen, end)
    tools = Tools(market, frozen.minimums)
    baseline = Baseline(market)
    legs = [(book, leg) for book in (*MEMBERS, *LINES) for leg in book.legs]
    said: dict[tuple[str, str], Said] = {}
    for timeframe in sorted({leg.timeframe for _, leg in legs}):
        wanted = sorted({leg.code for _, leg in legs if leg.timeframe == timeframe})
        each = listen(market, [signal(code) for code in wanted], timeframe)
        said |= {(code, timeframe): each[code] for code in wanted}
    trades: dict[tuple[str, bool], list[Held]] = defaultdict(list)
    not_traded: dict[str, dict[str, int]] = {}
    for book, leg in legs:
        members = len(MEMBERS) if book in MEMBERS else 1
        own = copy.copy(tools)
        own.members = int(members / leg.share)  # the small-account size of section 6
        heard = said[leg.code, leg.timeframe]
        column = _column(
            Bench(own, signal(leg.code), leg.timeframe, heard), leg, frozen
        )
        for hours in (False, True):
            found, why = leg_trades(
                market,
                own,
                heard,
                leg,
                column,
                end,
                owner_hours=hours,
                baseline=baseline,
                book=book.key,
            )
            trades[book.key, hours] += found
            if not hours:
                not_traded[f"{book.key} {leg.code} {leg.timeframe}"] = why
    return Run(market, tools, baseline, end, dict(trades), not_traded)


def _group(run: Run, hours: bool, stress: Decimal, end: int) -> dict[int, Decimal]:
    found: dict[int, Decimal] = defaultdict(Decimal)
    for book in MEMBERS:
        for day, value in changes(run.trades[book.key, hours], stress, end).items():
            found[day] += value / len(MEMBERS)
    return found


def ended(run: Run, at: int, why: str) -> Run:
    """The record as it stands when it ends at the day end ``at``: no signal from then
    on, and every trade open at ``at`` closed at the 15m open there."""
    trades = {}
    for key, helds in run.trades.items():
        kept = []
        for held in helds:
            if held.trade.entry >= at:
                continue
            if is_open_at(held, at):
                held = close_at(run.tools, run.baseline, held, at, why)
            kept.append(held)
        trades[key] = kept
    return Run(run.market, run.tools, run.baseline, at, trades, run.not_traded)


def _pct(value: Decimal | None) -> str | None:
    return None if value is None else str((value * 100).quantize(D("0.01")))


def _price(value: Decimal | int) -> str:
    return str(D(value).scaleb(-PRICE_DIGITS).normalize())


def _result(
    helds: Sequence[Held], stress: Decimal, start: int, end: int, after: bool
) -> Decimal:
    """The book's result at ``end``; once it has ended, with its closings too."""
    if after:
        return sum((h.weight * h.trade.net(stress) for h in helds), D(0))
    series = values(changes(helds, stress, end), start, end)
    return series[-1][1] - 1 if series else D(0)


def _above(helds: Sequence[Held], end: int, after: bool) -> Decimal:
    closed = [h for h in helds if after or not is_open_at(h, end)]
    return sum((h.weight * (h.trade.gross - h.trade.market) for h in closed), D(0))


def _figures(
    run: Run, key: str, start: int, end: int, *, after: bool
) -> dict[str, Any]:
    """One book's figures, in shares of its own starting book. ``after``: the record
    has ended and its open trades were closed at the next 15m open."""
    helds, hours = run.trades[key, False], run.trades[key, True]
    series = values(changes(helds, STRESS, end), start, end)
    closed = sum(after or not is_open_at(h, end) for h in helds)
    return {
        "result_after_costs_1_5x_pct": _pct(_result(helds, STRESS, start, end, after)),
        "result_after_costs_1x_pct": _pct(_result(helds, ONE, start, end, after)),
        "above_the_market_closed_trades_pct": _pct(_above(helds, end, after)),
        "largest_fall_pct": _pct(largest_fall(series)),
        "owners_hours_result_1_5x_pct": _pct(_result(hours, STRESS, start, end, after)),
        "trades_closed": closed,
        "trades_open": len(helds) - closed,
        "present_positions": [] if after else _positions(run, helds, end),
    }


def _positions(run: Run, helds: Sequence[Held], end: int) -> list[dict[str, Any]]:
    found = []
    for held in helds:
        if not is_open_at(held, end):
            continue
        trade = held.trade
        tape = run.market.tape(trade.coin, "15m")
        found.append(
            {
                "signal": f"{held.leg.code} {held.leg.timeframe}",
                "coin": trade.coin,
                "side": "long" if trade.side > 0 else "short",
                "signal_at": _iso_ms(trade.now),
                "entry_at": _iso_ms(trade.entry),
                "entry_price": _price(tape.open[tape.index(trade.entry)]),
                "last_close": _price(last_close(tape, end)),
                "open_result_pct_of_trade": _pct(
                    trade.marks[-1] - STRESS * trade.cost_in if trade.marks else None
                ),
                "part_of_its_book": f"1/{int(SLOTS / held.leg.share)}",
            }
        )
    return found


def _missing(market: Market, start: int, end: int) -> dict[str, Any]:
    """Section 3: a missing price is replaced by the last known one (the engine's
    ``last_close``), and logged here."""
    found = {}
    for coin in COINS:
        tape = market.tape(coin, "15m")
        first = max(0, tape.index(start))
        gaps = [
            _iso_ms(tape.time(i))
            for i in range(first, tape.index(end + QUARTER) + 1)
            if not tape.held(i)
        ]
        if gaps:
            found[coin] = {"missing_15m_candles": len(gaps), "first": gaps[:10]}
    return found


def _review(frozen: Frozen, as_of: datetime, final: bool) -> dict[str, Any]:
    start = datetime.fromtimestamp(frozen.start / 1000, UTC)
    first, judged = (
        add_months(start, REVIEW_MONTHS),
        add_months(start, JUDGEMENT_MONTHS),
    )
    upcoming = (
        None
        if final
        else first
        if as_of < first
        else judged
        if as_of < judged
        else None
    )
    return {
        "report_for_information": first.date().isoformat(),
        "judgement": judged.date().isoformat(),
        "next_review_date": None if upcoming is None else upcoming.date().isoformat(),
        "judgement_rule": "Once, after 24 months, the group alone at 1.5x costs: above "
        "zero in total and in at least 4 of 7 coins, with a score of at least 1.0. "
        "Then a GOOD CASE that may join the followed group of addendum 3. A stopped or "
        "discontinued group cannot pass. Members and lines are never judged.",
        "judged": False,
        "judgement_note": "Not computed by this version of the record.",
    }


def _base(frozen: Frozen | None, as_of: datetime) -> dict[str, Any]:
    return {
        "label": LABEL,
        "record_id": RECORD_ID,
        "text": TEXT,
        "text_sha256": TEXT_SHA256,
        "approval": APPROVAL,
        "readings": READINGS,
        "simulated": True,
        "as_of": as_of.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "freeze": None
        if frozen is None
        else {
            "sha256": frozen.sha256,
            "note": "Compare with the sha256 posted on #516 before the start.",
            "start": _iso_ms(frozen.start),
            "warm_up_from": _iso_ms(frozen.warm_up_from),
            "final_holds": {
                k: v["column"]["name"] for k, v in frozen.facts["final_holds"].items()
            },
            "code_commit": frozen.facts.get("code_commit"),
        },
        "authority": {
            "order_path": False,
            "size_advice": False,
            "qualification_authorized": False,
            "approval_authorized": False,
            "execution_authorized": False,
        },
        "limitations": list(LIMITATIONS),
    }


def _not_yet(
    frozen: Frozen | None, as_of: datetime, status: str, reason: str
) -> dict[str, Any]:
    return _base(frozen, as_of) | {
        "status": status,
        "status_reason": reason,
        "computed_through": None,
        "group": None,
        "members": [],
        "lines": [],
        "stop": None,
        "review": None if frozen is None else _review(frozen, as_of, False),
        "faults": None,
        "days": [],
    }


def paper_record(
    rows: Mapping[str, CoinRows] | None,
    frozen: Frozen | None,
    *,
    as_of: datetime,
    runs: Sequence[datetime] = (),
    problem: str | None = None,
) -> dict[str, Any]:
    """The record as of ``as_of``. ``problem`` names inputs that could not be read."""
    if frozen is None:
        return _not_yet(None, as_of, "NOT_FROZEN", problem or "No freeze record yet.")
    expected = _floor_day(int(as_of.timestamp() * 1000))
    if expected <= frozen.start:
        return _not_yet(
            frozen,
            as_of,
            "WAITING_FOR_FIRST_DAY",
            f"The first day closes at {_iso_ms(frozen.start + DAY_MS)}.",
        )
    if rows is None or problem is not None:
        reason = problem or "The record's files are missing."
        return _not_yet(frozen, as_of, "DATA_MISSING", reason)
    end = min([expected, *(covered_end(one) for one in rows.values())])
    if end <= frozen.start:
        return _not_yet(
            frozen,
            as_of,
            "DATA_MISSING",
            f"No input covers the first day ({_iso_ms(frozen.start)}).",
        )
    run = replay(rows, frozen, end)
    group = values(_group(run, False, STRESS, end), frozen.start, end)
    stop: tuple[int, str] | None = None
    fell = stop_day(group)
    if fell is not None:
        stop = (fell, "STOPPED_75_PERCENT")
    for day, evidence in DISCONTINUED:
        at = _ms(datetime.fromisoformat(day).replace(tzinfo=UTC))
        if at <= end and (stop is None or at < stop[0]):
            stop = (at, f"DISCONTINUED ({evidence})")
    if stop is not None:
        # From the data to the stop alone, so that nothing after it moves a figure.
        end = stop[0]
        why = "group stop" if fell == stop[0] else "discontinued"
        run = ended(replay(rows, frozen, end), end, why)
        group = values(_group(run, False, STRESS, end), frozen.start, end)
    after = stop is not None
    members = [
        {"key": b.key, "name": b.name, "share_of_group": "1/4"}
        | _figures(run, b.key, frozen.start, end, after=after)
        for b in MEMBERS
    ]
    lines = [
        {"key": b.key, "name": b.name, "for_information_only": True}
        | _figures(run, b.key, frozen.start, end, after=after)
        for b in LINES
    ]
    every = [h for b in MEMBERS for h in run.trades[b.key, False]]
    by_hand = [h for b in MEMBERS for h in run.trades[b.key, True]]
    quarter = D(len(MEMBERS))

    def group_result(hours: bool, stress: Decimal) -> Decimal:
        """Equal shares, not compounded: the mean of the four members."""
        if after:
            helds = by_hand if hours else every
            return _result(helds, stress, frozen.start, end, True) / quarter
        return values(_group(run, hours, stress, end), frozen.start, end)[-1][1] - 1

    if stop is not None:
        status, reason = (
            "STOPPED",
            f"{stop[1]} at {_iso_ms(stop[0])}; final, cannot pass.",
        )
    elif end < expected:
        status = "DATA_MISSING"
        reason = f"Inputs cover the record to {_iso_ms(end)} only; later days are not filled in."
    else:
        status, reason = "RECORDING", "Up to date."
    ran = {moment.date() for moment in runs}
    return _base(frozen, as_of) | {
        "status": status,
        "status_reason": reason,
        "computed_through": _iso_ms(end),
        "last_update": min(
            (r.fetched_at for r in rows.values() if r.fetched_at), default=None
        ),
        "group": {
            "result_after_costs_1_5x_pct": _pct(group_result(False, STRESS)),
            "result_after_costs_1x_pct": _pct(group_result(False, ONE)),
            "above_the_market_closed_trades_pct": _pct(
                _above(every, end, after) / quarter
            ),
            "largest_fall_pct": _pct(largest_fall(group)),
            "owners_hours_result_1_5x_pct": _pct(group_result(True, STRESS)),
            "stop_level_pct_of_highest": _pct(STOP_LEVEL),
            "owners_hours_note": "A share whose signal falls outside 03:00-17:00 UTC "
            "stays in cash; the daily signals at 00:00 UTC always do.",
        },
        "members": members,
        "lines": lines,
        "lines_note": "Shown for information only: never judged, never promoted.",
        "signals_without_a_trade": run.not_traded,
        "stop": None
        if stop is None
        else {"at": _iso_ms(stop[0]), "reason": stop[1], "final": True},
        "discontinued": [{"at": d, "evidence": e} for d, e in DISCONTINUED],
        "review": _review(frozen, as_of, stop is not None),
        "faults": {"missing_prices": _missing(run.market, frozen.start, end)},
        "days": [
            {
                "date": _iso_ms(at - DAY_MS)[:10],
                "close_at": _iso_ms(at),
                "group_value_1_5x": str(value.quantize(D("0.000001"))),
                "source": "recorded by the daily run"
                if datetime.fromtimestamp(at / 1000, UTC).date() in ran
                else "not running (computed later from the stored candles)",
            }
            for at, value in group
        ],
    }


# ---- small helpers --------------------------------------------------------------------


def _floor_day(value: int) -> int:
    return value - value % DAY_MS


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def _iso_ms(value: int) -> str:
    return datetime.fromtimestamp(value / 1000, UTC).isoformat().replace("+00:00", "Z")


def _parse(text: str) -> int:
    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise StudyError("The freeze record needs UTC times.")
    return _ms(moment)


__all__ = [
    "LABEL",
    "LINES",
    "MEMBERS",
    "RECORD_ID",
    "CoinRows",
    "Frozen",
    "covered_end",
    "freeze_bytes",
    "freeze_facts",
    "frozen_holds",
    "load_inputs",
    "paper_record",
    "read_freeze",
    "read_runs",
    "replay",
]


# ---- the freeze command -----------------------------------------------------------------


def add_command(commands: Any) -> None:
    from trading_platform_api.research.broad_extra import RULES_FILE
    from trading_platform_api.research.broad_files import REPORT, STUDY

    command = commands.add_parser(
        "near-miss-freeze",
        help=f"{RECORD_ID} (#516): the freeze record (holds from the data before 2025,"
        " the start). Once; its sha256 is posted on #516 before the start.",
    )
    study = Path(f"research-output/{STUDY}")
    command.add_argument(
        "--approval", required=True, help=f"The owner's yes: {APPROVAL}"
    )
    command.add_argument("--data", type=Path, default=Path("research-data/futures"))
    command.add_argument("--files", type=Path, default=study / f"{REPORT}.json")
    command.add_argument(
        "--files-sha256", required=True, help="Of the file check's json"
    )
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    command.add_argument("--rules", type=Path, default=study / RULES_FILE)
    command.add_argument("--rules-sha256", required=True, help="Of the order minimums")
    command.add_argument(
        "--out",
        type=Path,
        default=Path("research-data") / FOLDER,
        help="The record's folder, which the daily check and the API read",
    )


def run_command(args: Any) -> int:
    from trading_platform_api.research.broad_data import load
    from trading_platform_api.research.broad_extra import read_rules
    from trading_platform_api.research.long_run import low_priority, write_whole
    from trading_platform_api.research.read_only_report import guarded

    def work(commit: str) -> None:
        if args.approval != APPROVAL:
            raise ReadOnlyError(f"WRONG_APPROVAL: the owner's yes is {APPROVAL}")
        library.require(args.texts)  # the study's texts, before any data file
        mine = {
            TEXT_FILE: (TEXT, TEXT_SHA256),
            APPROVAL_FILE: library.SEALED_TEXTS[APPROVAL_FILE],
        }
        library.require(args.texts, mine)
        path = args.out / FREEZE_FILE
        if path.exists():
            raise ReadOnlyError("FROZEN_BEFORE: the record has its freeze record")
        try:
            _book_t()
        except StudyError as exc:
            raise ReadOnlyError(str(exc)) from exc
        minimums, read_on = read_rules(args.rules, args.rules_sha256)
        low_priority()
        market = load(args.data, args.files, args.files_sha256)  # before 2025 only
        facts = freeze_facts(
            frozen_holds(market),
            minimums,
            read_on,
            now=datetime.now(UTC),
            commit=commit,
            files_sha256=args.files_sha256,
            rules_sha256=args.rules_sha256,
        )
        data = freeze_bytes(facts)
        write_whole(path, data)
        holds = {k: v["column"]["name"] for k, v in facts["final_holds"].items()}
        print(f"start {facts['start']}; holds {holds}")
        print(f"wrote {FREEZE_FILE}, sha256 {hashlib.sha256(data).hexdigest()}")
        print("Post this sha256 on #516 before the start.")

    return guarded(work, (args.data, args.files, args.texts, args.rules, args.out))
