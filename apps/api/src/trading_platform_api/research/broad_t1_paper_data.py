"""`t1-10-against-30-paper-v1`: the stored rows of the seven coins, and what is missing.

Each round of questions of the daily step writes one file, ``runs/000001.json.gz`` and
so on, whole or not at all: what it asked the exchange for, the new rows, and what it
saw. No file is ever changed. Each names the sha256 of the one before. The record's rows
are all of them read in order; the row stored first stands (reading 2).

- **Missing** is every place of the 15m, 1h and 8-hour funding grid without a row, from
  the warm-up to now. Every run asks for it again. It is **provisional** after two
  successful answers "not there", at least 24 hours apart (reading 1).
- **Every page of an answer has its own time of receipt**, and so have its rows and its
  "not there". A run can go on over midnight; its end stands for none of its answers.
- **The rows as of a date** are those received by its end. A row that was missing then is
  a **verified** gap only if a successful answer of that very date says it is not there
  (part A of the note). Payments: see ``broad_t1_paper_archive``.
- **A payment between the regular times** leaves no hole that can be seen here. So the
  exchange's whole list of payments, from the warm-up on, is asked for again: at least
  every four weeks, daily while a stop waits for its check, and on every checking day.
- The fetch is the project's own, ``fetch_futures_data``, in the form that lists what is
  missing in place of refusing it. Every row is then checked here as the daily check
  does it.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api.research.broad_data import DAY_MS, QUARTER, STEP
from trading_platform_api.research.broad_files import stamp
from trading_platform_api.research.broad_hand import HandTrade
from trading_platform_api.research.broad_t1_paper import COINS, Rows
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.futures_data import (
    FUNDING_MS,
    HOUR_MS,
    RowValidator,
    document_lines,
    fetch_futures_data,
    snap_row,
)
from trading_platform_api.research.long_run import write_whole
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
RUNS = "runs"
CANDLES = ("15m", "1h")
FUNDING = "funding"
KINDS = (*CANDLES, FUNDING)
GRID = {"15m": QUARTER, "1h": HOUR_MS, FUNDING: FUNDING_MS}
AGAIN_AFTER = DAY_MS  # between the two fetches that make a gap provisional
MOST_STEPS = 24
# The whole list is asked again after four weeks: then every day is on a list that was
# received after it and before its own check, 30 days later.
LIST_AGAIN = 28 * DAY_MS
LIST_BY = "1d"  # the candles that the fetch brings with it: the fewest pages
REFUSED = "Binance refuses the question for this coin"
Fetch = Callable[..., Mapping[str, str]]
Clock = Callable[[], int]
Place = tuple[str, str]  # coin, kind
Range = tuple[int, int]
Answer = tuple[int, int, int]  # received at, from, to


@dataclass(frozen=True)
class Page:
    """One answer of the exchange: it says of every time from ``first`` to before
    ``until`` whether there is a row."""

    kind: str
    first: int
    until: int
    at: int  # when it was received
    times: frozenset[int]  # of its rows


# ---- the files of the runs ---------------------------------------------------------------------


@dataclass
class Store:
    """Everything the runs have stored."""

    rows: dict[Place, dict[int, str]] = field(
        default_factory=lambda: {(c, k): {} for c in COINS for k in KINDS}
    )
    asked: dict[Place, list[Answer]] = field(
        default_factory=lambda: {(c, k): [] for c in COINS for k in KINDS}
    )  # successful answers alone
    received: dict[Place, dict[int, int]] = field(
        default_factory=lambda: {(c, k): {} for c in COINS for k in KINDS}
    )
    changed: list[dict[str, Any]] = field(default_factory=list)
    gone: dict[str, int] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    archive: list[dict[str, Any]] = field(default_factory=list)
    # Every time at which a row or a coin's end came in: between two of them the rows as
    # of a date are the same.
    moments: set[int] = field(default_factory=set)
    count: int = 0
    last_sha256: str = ""
    last_ran_at: int = 0

    def add(self, run: Mapping[str, Any]) -> None:
        at = int(run["ran_at_ms"])
        if at < self.last_ran_at:
            raise ReadOnlyError(
                "RUNS_OUT_OF_ORDER: a run is earlier than the one before"
            )
        for when in {
            *(when for rows in run["rows"].values() for when, _ in rows),
            *(one[0] for answers in run["asked"].values() for one in answers),
            *(one["at_ms"] for one in run["archive"]),
        }:
            if not self.last_ran_at <= when <= at:
                raise ReadOnlyError("RUNS_OUT_OF_ORDER: an answer outside its run")
        for name, rows in run["rows"].items():
            coin, kind = name.split(" ")
            held = self.rows[coin, kind]
            for when, row in rows:
                time = int(row.split(",", 1)[0])
                if time not in held:
                    held[time] = row
                    self.received[coin, kind][time] = when
                    self.moments.add(when)
        for name, answers in run["asked"].items():
            coin, kind = name.split(" ")
            self.asked[coin, kind] += [(when, a, b) for when, a, b in answers]
        self.changed += run["changed"]
        for event in run["events"]:
            self.events.append({**event, "run": run["number"], "at_ms": at})
            if event["what"] == "gone":
                self.gone[event["coin"]] = int(event["end_ms"])
                self.moments.add(at)
        self.archive += run["archive"]
        self.last_ran_at = at

    def as_of(self, moment: int) -> Store:
        """With what was received before ``moment`` alone. The answers of all runs."""
        return replace(
            self,
            rows={
                place: {
                    at: row
                    for at, row in rows.items()
                    if self.received[place][at] < moment
                }
                for place, rows in self.rows.items()
            },
            gone={
                e["coin"]: int(e["end_ms"])
                for e in self.events
                if e["what"] == "gone" and e["at_ms"] < moment
            },
        )

    def coin(self, coin: str) -> Rows:
        def lines(kind: str) -> list[list[str]]:
            return [row.split(",") for _, row in sorted(self.rows[coin, kind].items())]

        funding = tuple((int(at), D(rate)) for at, rate in lines(FUNDING))
        return Rows(lines("15m"), lines("1h"), funding)

    def all_rows(self) -> dict[str, Rows]:
        return {coin: self.coin(coin) for coin in COINS}


def _name(number: int) -> str:
    return f"{number:06d}.json.gz"


def read(folder: Path, record: str) -> Store:
    """Every run in order. ``record``: the sha256 of the start record they belong to."""
    store, runs = Store(), folder / RUNS
    names = sorted(p.name for p in runs.glob("*.json.gz")) if runs.is_dir() else []
    for number, name in enumerate(names):
        raw = (runs / name).read_bytes()
        try:
            run = json.loads(gzip.decompress(raw))
            right = (
                name == _name(number)
                and run["number"] == number
                and run["before_sha256"] == store.last_sha256
                and run["start_sha256"] == record
            )
        except (OSError, EOFError, ValueError, KeyError, TypeError):
            right = False
        if not right:
            raise ReadOnlyError(f"BROKEN_RUNS: {name} is not the file that was written")
        store.add(run)
        store.count, store.last_sha256 = number + 1, hashlib.sha256(raw).hexdigest()
    return store


@dataclass
class Run:
    """What one run adds. ``at``: the time it has reached, in the end that of its file."""

    at: int
    rows: dict[Place, list[tuple[int, str]]] = field(default_factory=dict)
    asked: dict[Place, list[Answer]] = field(default_factory=dict)
    changed: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    archive: list[dict[str, Any]] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    new: dict[tuple[Place, int], str] = field(default_factory=dict)  # as in ``rows``

    def tick(self, clock: Clock | None) -> int:
        """The time now. It never goes back within a run."""
        if clock is not None:
            self.at = max(self.at, clock())
        return self.at

    def take(self, store: Store, place: Place, row: str, received: int) -> None:
        """A row of the exchange. One that is held already, or came earlier in this run,
        changes nothing."""
        at = int(row.split(",", 1)[0])
        before = store.rows[place].get(at, self.new.get((place, at)))
        if before is None:
            self.new[place, at] = row
            self.rows.setdefault(place, []).append((received, row))
        elif [D(x) for x in before.split(",")] != [D(x) for x in row.split(",")]:
            self.changed.append(
                {
                    "coin": place[0],
                    "kind": place[1],
                    "time": stamp(at),
                    "stored": before,
                    "now": row,
                    "received_ms": received,
                }
            )


def save(folder: Path, store: Store, run: Run, record: str) -> None:
    """One new file, and the store with it."""
    path = folder / RUNS / _name(store.count)
    if path.exists():
        raise ReadOnlyError(f"BROKEN_RUNS: {path.name} is there already")

    def named(values: Mapping[Place, Any]) -> dict[str, Any]:
        return {f"{coin} {kind}": v for (coin, kind), v in values.items() if v}

    made = {
        "number": store.count,
        "before_sha256": store.last_sha256,
        "start_sha256": record,
        "ran_at_ms": run.at,
        "ran_at": stamp(run.at),
        "rows": named(run.rows),
        "asked": named(run.asked),
        "changed": run.changed,
        "events": run.events,
        "archive": run.archive,
        "failed": run.failed,
    }
    raw = gzip.compress(json.dumps(made).encode(), 6, mtime=0)
    write_whole(path, raw)
    store.add(json.loads(json.dumps(made)))
    store.count += 1
    store.last_sha256 = hashlib.sha256(raw).hexdigest()


# ---- what is missing ------------------------------------------------------------------------------


def grid(store: Store, place: Place, first: int, end: int) -> range:
    """The times at which a row is due, before ``end`` and before the coin's own end."""
    step = GRID[place[1]]
    return range(first + -first % step, min(end, store.gone.get(place[0], end)), step)


def missing(store: Store, place: Place, first: int, end: int) -> list[int]:
    held = store.rows[place]
    return [at for at in grid(store, place, first, end) if at not in held]


def provisional(store: Store, place: Place, at: int) -> bool:
    """Asked for twice, at least 24 hours apart, and not there."""
    times = [when for when, a, b in store.asked[place] if a <= at < b]
    return bool(times) and max(times) - min(times) >= AGAIN_AFTER


def all_missing(store: Store, first: int, end: int) -> dict[Place, list[int]]:
    places = [(coin, kind) for coin in COINS for kind in KINDS]
    found = {place: missing(store, place, first, end) for place in places}
    return {place: times for place, times in found.items() if times}


def open_gaps(store: Store, first: int, end: int) -> dict[Place, list[int]]:
    """What is missing and not passed yet."""
    found = {}
    for place, times in all_missing(store, first, end).items():
        if left := [at for at in times if not provisional(store, place, at)]:
            found[place] = left
    return found


def complete_to(store: Store, first: int, start: int, end: int) -> int:
    """The last day end up to which nothing is open; ``start`` if there is none."""
    gaps = open_gaps(store, first, end)
    until = min((left[0] for left in gaps.values()), default=end)
    return max(start, until - until % DAY_MS)


def ranges(times: Sequence[int], step: int) -> list[Range]:
    found: list[Range] = []
    for at in times:
        if found and found[-1][1] == at:
            found[-1] = (found[-1][0], at + step)
        else:
            found.append((at, at + step))
    return found


# ---- the fetch ----------------------------------------------------------------------------------------


def _checked(
    coin: str, kind: str, rows: Iterable[list[str]], first: int, end: int
) -> Iterator[str]:
    """The rows as they are kept, each checked by the daily check's own validator. A
    missing one is only left out; anything else that is wrong refuses the fetch."""
    if kind == FUNDING:
        before = first - 1
        for row in rows:
            at, rate = int(row[0]), D(row[1])
            if at % HOUR_MS or not before < at < end or not rate.is_finite():
                raise CandleDataError(f"{coin} funding {stamp(at)}: not as expected")
            before = at
            yield f"{at},{row[1]}"
        return
    look = RowValidator(
        symbol=coin, dataset="klines", start_ms=first, end_ms=end, interval=kind
    )
    for row in rows:
        at = int(row[0])
        if at > look.expected and (at - look.expected) % STEP[kind] == 0:
            look.expected = at
        look.add(row)  # one that the exchange closed early is final: its time is over
        yield ",".join(row[:6])


class _Client(httpx.Client):
    """Binance, without the question whether a coin is still traded. The project's fetch
    asks it first for some coins and refuses any other status, so the last candles of a
    coin that has ended could never be asked for. The seven coins of this record are
    fixed, and their end is entered by hand. Candles and payments are asked as ever, and
    each page is noted with the time at which it was received."""

    def __init__(
        self,
        coin: str,
        transport: httpx.BaseTransport | None,
        clock: Clock,
        pages: list[Page],
    ) -> None:
        super().__init__(timeout=20.0, transport=transport)
        self.coin, self.clock, self.pages = coin, clock, pages

    def get(self, url: Any, **more: Any) -> httpx.Response:
        known: Any
        if str(url).endswith("/exchangeInfo"):
            known = {
                "symbols": [
                    {
                        "symbol": self.coin, "contractType": "PERPETUAL",
                        "quoteAsset": "USDT", "status": "TRADING", "onboardDate": 0,
                    }
                ]
            }  # fmt: skip
        elif str(url).endswith("/fundingInfo"):
            known = []  # the interval is not used: every payment time is looked at here
        else:
            response = super().get(url, **more)
            self._note(str(url), more["params"], response, self.clock())
            return response
        return httpx.Response(200, json=known, request=httpx.Request("GET", url))

    def _note(
        self, url: str, asked: Mapping[str, Any], response: httpx.Response, at: int
    ) -> None:
        """A page that is not full speaks for all that was asked, a full one up to its
        last row. The fetch asks again behind the last row in both cases. If more rows
        come then, the page before was a part only, and speaks up to its last row too."""
        if response.status_code != 200:
            return  # the fetch refuses it
        rows, first, until = response.json(), asked["startTime"], asked["endTime"] + 1
        full = len(rows) >= asked["limit"]
        if url.endswith("/fundingRate"):
            kind, times = FUNDING, [int(row["fundingTime"]) for row in rows]
            if full:
                until = max(times) + 1
            times = [int(snap_row([str(time), "0"])[0][0]) for time in times]
        elif asked["interval"] not in GRID:
            return  # candles that only come with the list of payments
        else:
            kind, times = asked["interval"], [int(row[0]) for row in rows]
            if full:
                until = max(times) + GRID[kind]
        if times and self.pages and self.pages[-1].kind == kind:
            before = self.pages[-1]
            self.pages[-1] = replace(before, until=min(before.until, first))
        self.pages.append(Page(kind, first, until, at, frozenset(times)))


def fetch_rows(
    *,
    clock: Clock,
    pages: list[Page],
    transport: httpx.BaseTransport | None = None,
    **given: Any,
) -> Mapping[str, str]:
    """The project's own fetch, for a coin of this record whether it is traded or not.
    ``pages`` takes every answer with its time."""
    with _Client(given["symbol"], transport, clock, pages) as client:
        return fetch_futures_data(client=client, **given)


def _body(document: str) -> list[list[str]]:
    return [line.split(",") for line in document_lines(document, skip=2) if line]


def _answers(pages: Iterable[Page], a: int, b: int) -> list[Answer]:
    """What the pages of one question say, if they leave out nothing of it."""
    found: list[Answer] = []
    until = a
    for page in pages:
        if page.first > until:
            break
        until = max(until, page.until)
        found.append((page.at, page.first, min(page.until, b)))
    if until < b:
        raise CandleDataError("the answer covers a part of the question only")
    return found


Call = tuple[str, Range, tuple[str, ...]]  # interval, from and to, the kinds to keep


def ask(
    store: Store,
    run: Run,
    wanted: Mapping[Place, Sequence[int]],
    fetch: Fetch,
    clock: Clock | None = None,
) -> None:
    """Ask the exchange for these times. A coin whose fetch fails is left as it was: that
    is a delay, never a gap at the exchange."""
    calls: dict[str, list[Call]] = {}
    for coin in COINS:
        # The two calls that the daily check makes too. Payments come with both, and
        # both answers are kept: the first valid row of the two stands.
        with_funding = ranges(
            sorted(
                {*wanted.get((coin, "1h"), ())}
                | {at - at % HOUR_MS for at in wanted.get((coin, FUNDING), ())}
            ),
            HOUR_MS,
        )
        calls[coin] = [
            *(
                ("15m", one, ("15m", FUNDING))
                for one in ranges(sorted(wanted.get((coin, "15m"), ())), QUARTER)
            ),
            *(("1h", one, ("1h", FUNDING)) for one in with_funding),
        ]
    _ask(store, run, calls, fetch, clock)


def ask_lists(
    store: Store,
    run: Run,
    coins: Iterable[str],
    first: int,
    until: int,
    fetch: Fetch,
    clock: Clock | None = None,
) -> None:
    """The exchange's whole list of payments again, for these coins. One that is not held
    is a late row like any other."""
    calls: dict[str, list[Call]] = {
        coin: [(LIST_BY, (first, until), (FUNDING,))] for coin in coins
    }
    _ask(store, run, calls, fetch, clock)


def _ask(
    store: Store,
    run: Run,
    calls: Mapping[str, Sequence[Call]],
    fetch: Fetch,
    clock: Clock | None,
) -> None:
    """Everything about one coin, or nothing of it (part A1)."""
    for coin, of_coin in calls.items():
        got: list[tuple[Place, str, int]] = []
        asked: dict[Place, list[Answer]] = {}
        try:
            for interval, (a, b), kinds in of_coin:
                pages: list[Page] = []
                documents = fetch(
                    symbol=coin,
                    start=datetime.fromtimestamp(a / 1000, UTC),
                    now=datetime.fromtimestamp(b / 1000, UTC),
                    interval=interval,
                    perp_only=True,
                    no_premium=True,
                    scan=[],
                    clock=lambda: run.tick(clock),
                    pages=pages,
                )
                for kind in kinds:
                    name = FUNDING if kind == FUNDING else "klines"
                    mine = [page for page in pages if page.kind == kind]
                    asked.setdefault((coin, kind), []).extend(_answers(mine, a, b))
                    when = {time: page.at for page in mine for time in page.times}
                    for row in _checked(coin, kind, _body(documents[name]), a, b):
                        at = when[int(row.split(",", 1)[0])]
                        got.append(((coin, kind), row, at))
        except (
            httpx.HTTPError, OSError, ValueError, TypeError, KeyError,
            IndexError, ArithmeticError, CandleDataError,
        ) as exc:  # fmt: skip
            said = f": {exc}" if isinstance(exc, CandleDataError) else ""
            run.failed[coin] = f"{type(exc).__name__}{said}"
            if (
                isinstance(exc, httpx.HTTPStatusError)
                and exc.response.status_code == 400
            ):
                run.failed[coin] = REFUSED
            continue
        for place, row, at in got:
            run.take(store, place, row, at)
        for place, answers in asked.items():
            run.asked.setdefault(place, []).extend(answers)


def _whole(answers: Iterable[Answer], first: int, until: int) -> bool:
    """Do these answers together leave out nothing?"""
    for _, a, b in sorted(answers, key=lambda one: one[1]):
        if a > first:
            break
        first = max(first, b)
    return first >= until


def last_list(
    store: Store, coin: str, first: int, until: int, before: int
) -> int | None:
    """The last time from which on the exchange was asked about every payment from
    ``first`` to ``until``, by the answers received before ``before``."""
    until = min(until, store.gone.get(coin, until))
    later: list[Answer] = []
    for one in sorted(store.asked[coin, FUNDING], reverse=True):
        if one[0] < before:
            later.append(one)
            if one[1] <= first and _whole(later, first, until):
                return one[0]
    return None


def warm_up(
    store: Store, run: Run, rows: Mapping[str, Any], first: int, end: int
) -> None:
    """Reading 14: the rows that the running paper record has stored, copied once."""
    for coin in COINS:
        one = rows[coin]
        for kind, part in (("15m", one.quarters), ("1h", one.hours)):
            for row in part:
                if first <= int(row[0]) < end:
                    run.take(store, (coin, kind), ",".join(row[:6]), run.at)
        for at, rate in one.funding:
            if first <= at < end:
                run.take(store, (coin, FUNDING), f"{at},{rate}", run.at)


# ---- are the data good enough? ---------------------------------------------------------------------------


def missing_steps(
    store: Store, trades: Iterable[HandTrade], start: int, end: int
) -> list[tuple[int, list[str]]]:
    """Reading 9: every 15m step at which a coin that either account holds has no
    candle, once, with the coins."""
    found: dict[int, set[str]] = {}
    for trade in trades:
        held = store.rows[trade.coin, "15m"]
        until = min(trade.out, end, store.gone.get(trade.coin, end))
        for at in range(max(trade.entry, start), until, QUARTER):
            if at not in held:
                found.setdefault(at, set()).add(trade.coin)
    return [(at, sorted(coins)) for at, coins in sorted(found.items())]


@dataclass(frozen=True)
class AsOf:
    """The rows as of one date, for the days before ``limit``."""

    store: Store
    unanswered: list[tuple[Place, int]]  # missing, without a "not there" of that date
    same: bool  # no row of these days and no coin's end came in later


def rows_as_of(
    store: Store, first: int, limit: int, date: int, then: Store | None = None
) -> AsOf:
    """Part A2. ``date``: 00:00 UTC of the date. ``then``: its rows, if they are known.
    An answer of any other date, earlier or later, says nothing about this one."""
    over = date + DAY_MS
    then = then or store.as_of(over)
    # Every row, also a payment at a time at which none is due.
    same = then.gone == store.gone and not any(
        when >= over and at < limit
        for received in store.received.values()
        for at, when in received.items()
    )
    unanswered = []
    for place, times in all_missing(then, first, limit).items():
        asked = [
            (a, b) for when, a, b in store.asked[place] if date <= when < date + DAY_MS
        ]
        unanswered += [
            (place, at) for at in times if not any(a <= at < b for a, b in asked)
        ]
    return AsOf(then, unanswered, same)


def unanswered(data: AsOf) -> list[str]:
    """Section 6: the stretches that nobody verified on the checking day."""
    found = []
    for coin, kind in dict.fromkeys(place for place, _ in data.unanswered):
        times = [at for place, at in data.unanswered if place == (coin, kind)]
        for a, b in ranges(times, GRID[kind]):
            found.append(
                f"{coin} {kind} from {stamp(a)}: {(b - a) // GRID[kind]} rows missing, and"
                " no answer of the checking day that they are not there"
            )
    return found


def gaps_shown(store: Store, first: int, end: int) -> list[dict[str, Any]]:
    """Every stretch that is missing, with its state now."""
    found = []
    for coin in COINS:
        for kind in KINDS:
            step = GRID[kind]
            for a, b in ranges(missing(store, (coin, kind), first, end), step):
                passed = all(
                    provisional(store, (coin, kind), at) for at in range(a, b, step)
                )
                found.append(
                    {
                        "coin": coin,
                        "kind": kind,
                        "from": stamp(a),
                        "rows": (b - a) // step,
                        "state": "provisional" if passed else "open",
                    }
                )
    return found
