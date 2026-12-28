"""``hand-paper-record-v1``: three leads followed on paper, on new days only.

Text: ``all-weather-plan-v2``, step 2 (issuecomment-8140887302), approved with two
additions in issuecomment-8141122448; addition 1, section 5 (issuecomment-8141289282),
approved in issuecomment-8141342174. Four readings were answered by the owner in
``owner-answer:hand-paper-record-readings`` (issuecomment-8141463938). It replaces
``near-miss-paper-record-v1``, which is never started.

- **Members:** T1 on 4h with its own exit and stop, R2 on 1h for 24 hours, T3 on 4h for
  48 hours; the seven design coins; the rules are the library's own, run by the engine of
  ``broad-signal-study-v1`` (``broad_trades``), imported and not changed.
- **The main result is the hand view** of step 1 (the owner's hours, risk-based sizing on
  a 1,000 USDT book, day-by-day booking). It is Lane R's code and is connected here once
  that is merged; until then the freeze command refuses and nothing starts. The
  trend-and-volume mark on T1's and T3's trades (addition 1, section 5) and the form "no
  new trades while BTC is falling" come from Lane R's code too.
- **Shown beside, for information:** the all-hours view with the study's sizing (computed
  here); T5 on 4h at the hold the final-hold rule gives on data before 2025 (reading 1);
  the group with no new trades while BTC is falling (reading 3); each member's sells
  alone, one line per member (reading 2). Lines are never judged or promoted.
- **Freeze record:** the start (the next 00:00 UTC), T5's hold, the members' holds, each
  member's hand-view result on 2020-2024 after 1.5x costs (reading 4) and the readings.
  A member below zero there does not start and is not replaced.
- **Unchanged from the approved record:** new days only, a flat start, the warm-up of 150
  days read for the indicators only, the fault rules, a report after 12 months, one
  judgement after 24 months as a counted trial, the stop at 75% of the highest value.

"Lead — followed on paper, nothing passed" is in every answer. SIMULATED: no order path,
no exchange keys, no size advice, no verdict, qualification or execution authority.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research.broad_data import (
    DAY_MS,
    PRICE_DIGITS,
    QUARTER,
    Limits,
    Market,
    coin_data,
)
from trading_platform_api.research.broad_files import DESIGN_COINS
from trading_platform_api.research.broad_library import LONG, SHORT, Enter, Signal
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
RECORD_ID = "hand-paper-record-v1"
LABEL = "Lead — followed on paper, nothing passed"
# The approved texts, pinned by the sha256 of the comment body as `gh api ... --jq .body`
# prints it. Named so that .gitattributes keeps their line ends.
TEXTS = {
    "broad-signal-all-weather-plan-v2.md": (
        f"{ISSUE}#issuecomment-8140887302",
        "95cccd18f9b437bb081198ab2e364d041053f2fdb5e38e276e47affda22c9ae4",  # pragma: allowlist secret
    ),
    "broad-signal-all-weather-plan-v2-approval.md": (
        f"{ISSUE}#issuecomment-8141122448",
        "1fa68eb19d35422eb78f4d53011fb636a2558f816b4e1e4d1107eae1595e79b8",  # pragma: allowlist secret
    ),
    "broad-signal-all-weather-plan-v2-addition-1.md": (
        f"{ISSUE}#issuecomment-8141289282",
        "7609afae4470470ba34667fe1e751525ae4437fdf1e44e8c2af0e5623e61323d",  # pragma: allowlist secret
    ),
    "broad-signal-all-weather-plan-v2-addition-1-approval.md": (
        f"{ISSUE}#issuecomment-8141342174",
        "68b5679cc8fb5d4c6f9f36eaca0e3f263c5678dc409fff7e801d483568469ff4",  # pragma: allowlist secret
    ),
}
TEXT, TEXT_SHA256 = TEXTS["broad-signal-all-weather-plan-v2.md"]
APPROVAL = TEXTS["broad-signal-all-weather-plan-v2-approval.md"][0]
READINGS = f"{ISSUE}#issuecomment-8141463938"
# owner-answer:hand-paper-record-readings, his selections as given.
OWNER_READINGS = (
    "T5 on 4h (shown line): Final-hold rule output",
    "Each member's sells alone: One line per member",
    "BTC falling: Engine's 'trend down'",
    "Freeze check of each member's 2020-2024 hand-view result: 1.5x costs",
)
# The build session's reading of step 2 (2026-12-28), listed in the freeze record.
LINE_READING = (
    "A line follows its members. A member that does not start takes its sells line "
    "with it, and the line 'no new trades while BTC is falling' holds only the members "
    "that started, in equal shares. If no member starts, the record does not start. "
    "T5 is not a member: its line does not depend on the check."
)
COINS = DESIGN_COINS
SLOTS = 7  # all-hours view: a trade is one seventh of its member's share
WARM_UP_DAYS = 150
STOP_LEVEL = D("0.75")
REVIEW_MONTHS, JUDGEMENT_MONTHS = 12, 24
FOLDER = "hand-paper-record"
FREEZE_FILE = "freeze.json"
RUNS_FILE = "runs.jsonl"
TOO_LATE = "too late for this hold"  # broad_trades: the hold runs past the data
NOT_CONNECTED = (
    "HAND_VIEW_NOT_CONNECTED: the hand view (step 1), its 100% entry-value limit, the "
    "trend-and-volume mark and the form 'no new trades while BTC is falling' are Lane "
    "R's code; this record is connected to it once that is merged"
)
# The owner's word to end the record (section 4), added by a reviewed PR:
# (00:00 UTC ISO date at which it ends, #516 address). Final.
DISCONTINUED: tuple[tuple[str, str], ...] = ()
ONE = D(1)
LIMITATIONS = (
    "Paper record, not a test of any member: only the group is judged, once, after "
    "24 months, at 1.5x costs. That judgement is a counted trial entered in the trial "
    "ledger when the record starts; it is not computed by this version.",
    "The main result is the hand view of all-weather-plan-v2, step 1. The all-hours "
    "view beside it uses the study's sizing (each trade one seventh of its member's "
    "share, equal shares, not compounded) and is for information only.",
    "Trades are the engine's of broad-signal-study-v1: entry at the 15m open 15 "
    "minutes after the signal candle, the standard stop or the rule's own, 5 bps fee "
    "and 3 bps (BTC, ETH) or 5 bps slippage a side at 1.5x, funding as settled. "
    "Modelled fills, not exchange fills.",
    "All-hours daily value: closed trades after costs; an open trade at the day's "
    "last close with its funding, less the 1.5x entry cost it paid (the engine's "
    "largest-fall method).",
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
    hold: str  # a column name ("own exit", "24h"), or "final": the freeze record's
    share: Decimal  # of its book
    member: str = ""  # the member it belongs to: it follows that member's start


@dataclass(frozen=True)
class Book:
    key: str
    name: str
    legs: tuple[Leg, ...]
    waits_for: str = ""  # a part of Lane R's code it needs: not shown until connected


THIRD = ONE / 3
MEMBERS = (
    Book(
        "t1-4h",
        "T1 on 4h, its own exit and stop",
        (Leg("T1", "4h", None, "own exit", ONE, "t1-4h"),),
    ),
    Book("r2-1h", "R2 on 1h, 24 hours", (Leg("R2", "1h", None, "24h", ONE, "r2-1h"),)),
    Book("t3-4h", "T3 on 4h, 48 hours", (Leg("T3", "4h", None, "48h", ONE, "t3-4h"),)),
)
FINAL_UNITS = {"T5 4h": ("T5", "4h")}  # reading 1: the final-hold rule's output
LINES = (
    Book(
        "t5-4h",
        "T5 on 4h (shown, never judged)",
        (Leg("T5", "4h", None, "final", ONE),),
    ),
    Book(
        "group-btc-not-falling",
        "The group with no new trades while BTC is falling",
        tuple(
            Leg(m.legs[0].code, m.legs[0].timeframe, None, m.legs[0].hold, THIRD, m.key)
            for m in MEMBERS
        ),
        waits_for="the form 'no new trades while BTC is falling' (Lane R, step 3)",
    ),
    *(
        Book(
            f"{m.key}-sells",
            f"{m.name}: its sells alone",
            (
                Leg(
                    m.legs[0].code,
                    m.legs[0].timeframe,
                    SHORT,
                    m.legs[0].hold,
                    ONE,
                    m.key,
                ),
            ),
        )
        for m in MEMBERS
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


def _named(tools: Tools | None, leg: Leg) -> Column:
    bench = Bench(tools, signal(leg.code), leg.timeframe, Said())  # type: ignore[arg-type]
    column = next((c for c in bench.columns if c.name == leg.hold), None)
    if column is None:
        raise StudyError(f"{leg.code} {leg.timeframe} has no hold {leg.hold}.")
    return column


# ---- the freeze record (data before 2025) ---------------------------------------------


def next_midnight(now: datetime) -> datetime:
    day = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return day + timedelta(days=1)


def frozen_holds(market: Market) -> dict[str, dict[str, Any]]:
    """The members' holds as the text names them, and T5's: the approved final-hold
    rule on the screen's data before 2025, the engine's own output
    (``broad_table.unit``). Refuses if no hold of T5 keeps to the cost cap: that goes
    back to the owner."""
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
    members = {m.key: _spec(_named(tools, m.legs[0])) for m in MEMBERS}
    return {"final_holds": found, "member_holds": members}


HAND_VIEW_CONNECTED = False  # set with the connection to Lane R's hand view


def member_checks(market: Market) -> dict[str, Decimal]:
    """Each member's hand-view result on 2020-2024 after 1.5x costs (reading 4), from
    Lane R's hand view: connected once that is merged."""
    raise ReadOnlyError(NOT_CONNECTED)


def freeze_facts(
    holds: Mapping[str, Mapping[str, Any]],  # ``frozen_holds``
    checks: Mapping[str, Decimal],  # each member's hand view on 2020-2024, 1.5x costs
    minimums: Mapping[str, Minimums],
    read_on: str,
    *,
    now: datetime,
    commit: str,
    files_sha256: str,
    rules_sha256: str,
) -> dict[str, Any]:
    if set(COINS) - set(minimums):
        raise ReadOnlyError("WRONG_RULES: a design coin is missing")
    if set(checks) != {m.key for m in MEMBERS}:
        raise ReadOnlyError("CHECK_MISSING: every member's hand-view result is needed")
    started = [m.key for m in MEMBERS if checks[m.key] > 0]
    if not started:
        raise ReadOnlyError(
            "NO_MEMBER_STARTS: every member is at or below zero on 2020-2024; the record"
            " does not start"
        )
    start = next_midnight(now)
    return {
        "record_id": RECORD_ID,
        "label": LABEL,
        "texts": {
            name: {"comment": c, "sha256": sha} for name, (c, sha) in TEXTS.items()
        },
        "text": TEXT,
        "text_sha256": TEXT_SHA256,
        "approval": APPROVAL,
        "readings": READINGS,
        "owner_readings": list(OWNER_READINGS),
        "line_reading": LINE_READING,
        "start": _iso_ms(_ms(start)),
        "warm_up_from": _iso_ms(_ms(start - timedelta(days=WARM_UP_DAYS))),
        "coins": list(COINS),
        "members": [_book_facts(book) for book in MEMBERS],
        "lines": [_book_facts(book) for book in LINES],
        "member_check": {
            "rule": "each member's hand-view result on 2020-2024 after 1.5x costs; "
            "a member at or below zero does not start and is not replaced",
            "results": {key: str(value) for key, value in checks.items()},
            "started": started,
        },
        "final_holds": dict(holds["final_holds"]),
        "member_holds": dict(holds["member_holds"]),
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
                "side": "both"
                if leg.side is None
                else "sells"
                if leg.side == SHORT
                else "buys",
                "hold": leg.hold,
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
    columns: Mapping[str, Mapping[str, Any]]  # unit or member -> column spec
    minimums: Mapping[str, Minimums]
    started: tuple[str, ...]  # the members that start


def read_freeze(raw: bytes) -> Frozen:
    """The freeze record as written by ``hand-record-freeze`` (raises if it is not one)."""
    facts = json.loads(raw)
    if (
        facts.get("record_id") != RECORD_ID
        or facts.get("text_sha256") != TEXT_SHA256
        or facts.get("approval") != APPROVAL
        or facts.get("coins") != list(COINS)
        or set(facts.get("final_holds", {})) != set(FINAL_UNITS)
        or set(facts.get("member_holds", {})) != {m.key for m in MEMBERS}
    ):
        raise StudyError("The freeze record is not one of hand-paper-record-v1.")
    start = _parse(facts["start"])
    warm = _parse(facts["warm_up_from"])
    if start % DAY_MS or start - warm != WARM_UP_DAYS * DAY_MS:
        raise StudyError(
            "The freeze record's start or warm-up is not as the text says."
        )
    check = facts["member_check"]
    started = tuple(m.key for m in MEMBERS if m.key in check["started"])
    if not started or any(D(check["results"][k]) <= 0 for k in started):
        raise StudyError("The freeze record's member check is not as the text says.")
    columns = {name: one["column"] for name, one in facts["final_holds"].items()}
    columns |= dict(facts["member_holds"])
    minimums = {
        coin: Minimums(D(one["notional"]), D(one["step"]), D(one["quantity"]))
        for coin, one in facts["order_minimums"].items()
    }
    return Frozen(
        facts, hashlib.sha256(raw).hexdigest(), start, warm, columns, minimums, started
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
    """The leg's hold as the freeze record has it: T5's from the final-hold rule, a
    member's (and its lines') as the text names it."""
    if leg.hold == "final":
        wanted = frozen.columns[f"{leg.code} {leg.timeframe}"]
    else:
        wanted = frozen.columns[leg.member]
    name = wanted["name"]
    column = next((c for c in bench.columns if c.name == name), None)
    if leg.hold not in ("final", name):
        column = None
    if column is None or _spec(column) != dict(wanted):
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
    members: tuple[Book, ...]  # the members that started
    lines: tuple[Book, ...]  # the lines shown now


def lines_of(frozen: Frozen) -> tuple[Book, ...]:
    """``LINE_READING``: a line keeps only the legs of members that started, in equal
    shares; a line left without a leg is not shown. T5's line has no member."""
    found = []
    for line in LINES:
        legs = [
            leg for leg in line.legs if not leg.member or leg.member in frozen.started
        ]
        if not legs:
            continue
        if len(legs) < len(line.legs):
            legs = [replace(leg, share=ONE / len(legs)) for leg in legs]
        found.append(replace(line, legs=tuple(legs)))
    return tuple(found)


def books_of(frozen: Frozen) -> tuple[tuple[Book, ...], tuple[Book, ...]]:
    """The started members, and the lines shown now (not those still waiting for a
    part of Lane R's code)."""
    members = tuple(m for m in MEMBERS if m.key in frozen.started)
    return members, tuple(line for line in lines_of(frozen) if not line.waits_for)


def replay(rows: Mapping[str, CoinRows], frozen: Frozen, end: int) -> Run:
    market = build_market(rows, frozen, end)
    tools = Tools(market, frozen.minimums)
    baseline = Baseline(market)
    members, lines = books_of(frozen)
    legs = [(book, leg) for book in (*members, *lines) for leg in book.legs]
    said: dict[tuple[str, str], Said] = {}
    for timeframe in sorted({leg.timeframe for _, leg in legs}):
        wanted = sorted({leg.code for _, leg in legs if leg.timeframe == timeframe})
        each = listen(market, [signal(code) for code in wanted], timeframe)
        said |= {(code, timeframe): each[code] for code in wanted}
    trades: dict[tuple[str, bool], list[Held]] = defaultdict(list)
    not_traded: dict[str, dict[str, int]] = {}
    for book, leg in legs:
        shares = len(members) if book in members else 1
        own = copy.copy(tools)
        own.members = int(shares / leg.share)  # the trade's size for the small account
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
    return Run(market, tools, baseline, end, dict(trades), not_traded, members, lines)


def _group(run: Run, hours: bool, stress: Decimal, end: int) -> dict[int, Decimal]:
    found: dict[int, Decimal] = defaultdict(Decimal)
    for book in run.members:
        for day, value in changes(run.trades[book.key, hours], stress, end).items():
            found[day] += value / len(run.members)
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
    return Run(
        run.market,
        run.tools,
        run.baseline,
        at,
        trades,
        run.not_traded,
        run.members,
        run.lines,
    )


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


def _hand_view_waiting(frozen: Frozen) -> dict[str, Any]:
    return {
        "view": "hand view (all-weather-plan-v2, step 1)",
        "status": "NOT_CONNECTED",
        "reason": NOT_CONNECTED,
        "trend_and_volume_mark": {
            "members": [m for m in ("t1-4h", "t3-4h") if m in frozen.started],
            "status": "NOT_CONNECTED",
            "note": "Each T1 and T3 trade marked at entry 'with trend and volume' or "
            "'without', with the result per trade of both sets; a mark on the "
            "member's own trades, never judged (addition 1, section 5).",
        },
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
            "members_started": list(frozen.started),
            "holds": {key: one["name"] for key, one in sorted(frozen.columns.items())},
            "owner_readings": frozen.facts.get("owner_readings"),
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
    # Connected with the hand view: the stop and the days are then judged on it.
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
        {"key": b.key, "name": b.name, "share_of_group": f"1/{len(run.members)}"}
        | _figures(run, b.key, frozen.start, end, after=after)
        for b in run.members
    ]
    lines = [
        {"key": b.key, "name": b.name, "for_information_only": True}
        | _figures(run, b.key, frozen.start, end, after=after)
        for b in run.lines
    ]
    every = [h for b in run.members for h in run.trades[b.key, False]]
    by_hand = [h for b in run.members for h in run.trades[b.key, True]]
    quarter = D(len(run.members))

    def group_result(hours: bool, stress: Decimal) -> Decimal:
        """Equal shares, not compounded: the mean of the members."""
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
        "main_result": _hand_view_waiting(frozen),
        "all_hours_view_note": "For information: all hours, the study's sizing. The "
        "main result is the hand view.",
        "lines_waiting": [
            {"key": b.key, "name": b.name, "waits_for": b.waits_for}
            for b in LINES
            if b.waits_for
        ],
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
        "hand-record-freeze",
        help=f"{RECORD_ID} (#516): the freeze record (T5's hold and each member's hand"
        " view on the data before 2025, the start). Once; its sha256 is posted on #516"
        " before the start.",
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
        library.require(args.texts, TEXTS)
        path = args.out / FREEZE_FILE
        if path.exists():
            raise ReadOnlyError("FROZEN_BEFORE: the record has its freeze record")
        if not HAND_VIEW_CONNECTED:
            raise ReadOnlyError(NOT_CONNECTED)
        minimums, read_on = read_rules(args.rules, args.rules_sha256)
        low_priority()
        market = load(args.data, args.files, args.files_sha256)  # before 2025 only
        facts = freeze_facts(
            frozen_holds(market),
            member_checks(market),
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
        started = facts["member_check"]["started"]
        print(
            f"start {facts['start']}; T5's hold {holds}; members that start {started}"
        )
        print(f"wrote {FREEZE_FILE}, sha256 {hashlib.sha256(data).hexdigest()}")
        print("Post this sha256 on #516 before the start.")

    return guarded(work, (args.data, args.files, args.texts, args.rules, args.out))
