"""Order-flow paper record: the repair of a lost stretch in an open trade.

The rule was fixed before the start (section 7 of the text). The trades of the lost
stretch come from the exchange's own public trade history and must join the saved ones
on both sides without a missing number. The trade is then replayed over them. If it
ended there, that is its end, "repaired from public trades"; if not, it goes on as if
nothing had been lost. The end's cost comes from the recorder's own book of that
moment, or is assumed when there is none.

If no repair is possible, that is the owner's word, not the program's: the accounts
that held the trade then end at the lost stretch. Each repair has its own folder, and
no older file changes.
"""

from __future__ import annotations

import gzip
import json
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import flow_paper_day as days
from trading_platform_api.research import flow_paper_trades as trades
from trading_platform_api.research.flow_paper_book import View
from trading_platform_api.research.flow_paper_events import (
    BOOK,
    Change,
    Gap,
    Picture,
    Trade,
)
from trading_platform_api.research.flow_paper_feed import Feed
from trading_platform_api.research.flow_paper_rules import day_of
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
Fact = dict[str, Any]
Key = tuple[str, int, str, str]  # signal, delay, stop, limit
URL = (
    "https://fapi.binance.com/fapi/v1/aggTrades"
    "?symbol={coin}&fromId={number}&limit={limit}"
)
A_PAGE = 1000
MOST = 2_000_000  # trades in one stretch: more is a fault, not a repair
PUBLIC = "public-trades.json.gz"


@dataclass(frozen=True)
class Stretch:
    """Lost numbers of one coin: after ``after`` and before ``before``."""

    coin: str
    after: int
    before: int
    since: int
    until: int


def _key(fact: Mapping[str, Any]) -> Key:
    return fact["id"], fact["delay"], fact["stop_kind"], fact["limit"]


def open_holes(run: Path) -> tuple[dict[Stretch, list[Key]], list[Fact]]:
    """What can be repaired now, and all facts. Only a trade's first open hole: a
    later one matters only if the trade got that far."""
    facts = days.all_facts(run)
    first: dict[Key, Fact] = {}
    done: dict[Key, set[int]] = defaultdict(set)
    over: set[Key] = set()
    ends: dict[tuple[str, int], int] = {}  # coin and number after: number before
    for fact in facts:
        if fact["kind"] == "repair":
            done[_key(fact)].add(fact["since"])
            if fact["end"] is not None:
                over.add(_key(fact))
        elif fact["kind"] == "impossible":
            over.add(_key(fact))
        elif fact["kind"] == "exit_if_repaired":
            for hole in fact["holes"]:
                ends[fact["coin"], hole["after"]] = hole["before"]
    folders = days.day_folders(run)
    if folders:
        for coin, engine in days.carried_from(folders[-1]).engines.items():
            for position in engine.positions:
                for hole in position.holes:
                    if hole.before is not None:
                        ends[coin, hole.after] = hole.before
    for fact in facts:
        if fact["kind"] == "unresolved":
            key = _key(fact)
            if key not in over and fact["since"] not in done[key]:
                first.setdefault(key, fact)
    found: dict[Stretch, list[Key]] = defaultdict(list)
    for key, fact in first.items():
        before = ends.get((fact["coin"], fact["after"]))
        if before is not None:
            place = fact["coin"], fact["after"], before, fact["since"], fact["until"]
            found[Stretch(*place)].append(key)
    return dict(found), facts


def fetch(stretch: Stretch, get: Callable[[str], bytes | None]) -> list[dict[str, Any]]:
    """The exchange's public rows for exactly these numbers, as they came."""
    if not 0 < stretch.before - stretch.after - 1 <= MOST:
        raise ReadOnlyError("REPAIR_NOT_POSSIBLE: the lost stretch is not countable")
    rows: list[dict[str, Any]] = []
    number = stretch.after + 1
    while number < stretch.before:
        limit = min(A_PAGE, stretch.before - number)
        raw = get(URL.format(coin=stretch.coin, number=number, limit=limit))
        try:
            page = json.loads(raw or b"[]")
            numbers = [int(row["a"]) for row in page]
        except (ValueError, KeyError, TypeError):
            raise ReadOnlyError("REPAIR_NOT_POSSIBLE: an unreadable answer") from None
        if numbers != list(range(number, number + limit)):
            raise ReadOnlyError(
                "REPAIR_NOT_POSSIBLE: the public trades do not join the saved ones"
            )
        rows += page
        number += limit
    return rows


def joined(stretch: Stretch, rows: Sequence[Mapping[str, Any]]) -> list[Trade]:
    numbers = list(range(stretch.after + 1, stretch.before))
    found: list[Trade] = []
    try:
        if not numbers or [int(row["a"]) for row in rows] != numbers:
            raise ValueError
        at = stretch.since
        for row in rows:
            moment, price = int(row["T"]), D(row["p"])
            if not (stretch.since <= moment <= stretch.until and price > 0):
                raise ValueError
            at = max(at, moment)
            number, first, last = (int(row[name]) for name in ("a", "f", "l"))
            size, rested = D(row["q"]), bool(row["m"])
            found.append(Trade(number, first, last, price, size, at, rested))
    except (KeyError, TypeError, ValueError, ArithmeticError):
        raise ReadOnlyError(
            "REPAIR_NOT_POSSIBLE: the public trades do not join the saved ones"
        ) from None
    return found


def position_of(entry: Mapping[str, Any], side: str, key: Key) -> trades.Position:
    """The trade as it stood after its entry, from the saved row."""
    _, delay, stop, limit = key
    leg = entry["stops"][stop]
    limit_at = int(leg["limit_at"])
    return trades.Position(
        entry["id"],
        side,
        delay,
        stop,
        limit,
        trades.moved_limit(limit_at) if limit == trades.MOVED else limit_at,
        D(entry["price"]),
        entry["entered_at"],
        entry["trade_id"],
        D(leg["stop"]),
        D(leg["target"]),
        D(leg["size"]),
        D(leg["slippage_in"]),
        D(leg["slippage_out_estimate"]),
        D(leg["planned_loss"]),
    )


def book_before(run: Path, source: days.Source, coin: str, trade: Trade) -> View | str:
    """The recorder's book strictly before the trade, if the raw files still exist."""
    day = day_of(trade.at)
    folder = run / days.CHECK / days.name_of(day - days.DAY)
    try:
        carried = days.carried_from(folder)
        engine = carried.engines[coin]
        earlier, _ = source.files(days.name_of(day - days.DAY), ())
        today, _ = source.files(days.name_of(day), ())
    except ReadOnlyError:
        return "RAW_FILES_NO_LONGER_HELD"
    feed = Feed(coin, patience_ms=None, resume=engine.resume())
    needed = days._still_needed(carried, day, earlier)
    for conn, msg in source.messages([*needed, *today]):
        for event in feed.message(conn, msg):
            at = event.since if isinstance(event, Gap) else getattr(event, "at", 0)
            if at >= trade.at:
                return engine.book.before(trade.at)
            if isinstance(event, Change):
                engine.book.change(event)
            elif isinstance(event, Picture):
                engine.book.picture(event)
            elif isinstance(event, Gap) and event.stream == BOOK:
                engine.book.broken()
    return engine.book.before(trade.at)


def repair(
    run: Path,
    source: days.Source,
    stretch: Stretch,
    keys: Sequence[Key],
    facts: Sequence[Fact],
    rows: Sequence[Mapping[str, Any]],
    more: Mapping[str, Any],
) -> Path:
    """All trades that this stretch hit, replayed over it, in one new folder."""
    lost = joined(stretch, rows)
    signals = {f["id"]: f for f in facts if f["kind"] == "signal"}
    entries = {(f["id"], f["delay"]): f for f in facts if f["kind"] == "entry"}
    found: list[Fact] = []
    views: dict[int, View | str] = {}
    for key in keys:
        name, delay, stop, limit = key
        position = position_of(entries[name, delay], signals[name]["side"], key)
        base = {
            "coin": stretch.coin,
            "id": name,
            "delay": delay,
            "stop_kind": stop,
            "limit": limit,
        }
        end: Fact | None = None
        for trade in lost:
            how = trades.ends(position, trade)
            if how is None:
                continue
            position.paid = -sum(
                (
                    D(f["amount"])
                    for f in facts
                    if f["kind"] == "payment" and _key(f) == key and f["at"] <= trade.at
                ),
                D(0),
            )
            if trade.id not in views:
                views[trade.id] = book_before(run, source, stretch.coin, trade)
            result = trades.result(position, *how, trade, views[trade.id])
            end = {"kind": "exit", "at": trade.at, **base}
            end |= trades.shown(result, position) | {"repaired": True}
            break
        found.append(
            {
                "kind": "repair",
                "at": stretch.until if end is None else end["at"],
                **base,
                "since": stretch.since,
                "until": stretch.until,
                "trades": len(lost),
                "end": end,
            }
        )
    name = f"repair-{days.name_of(stretch.since)}-{stretch.coin}-{stretch.after}"
    folder = run / days.CHECK / _free(run, name)
    files = {
        days.ROWS: "".join(days.dumps(fact) + "\n" for fact in found).encode(),
        PUBLIC: gzip.compress(json.dumps(list(rows)).encode(), 6, mtime=0),
    }
    about = {
        "source": URL.split("?")[0],
        "coin": stretch.coin,
        "from_trade": stretch.after + 1,
        "to_trade": stretch.before - 1,
        "since": stretch.since,
        "until": stretch.until,
        "previous_manifest_sha256": _last_manifest(run),
    }
    days.write_folder(folder, files, {**about, **more})
    return folder


def _free(run: Path, name: str) -> str:
    """The same stretch can hit a trade again only after an earlier hole of that trade
    was repaired; that repair then has its own number."""
    number, found = 1, name
    while (run / days.CHECK / found).exists():
        number += 1
        found = f"{name}-{number}"
    return found


def _last_manifest(run: Path) -> str:
    folders = days.day_folders(run)
    return days.read_manifest(folders[-1], ())[1] if folders else ""


def impossible(run: Path, signal: str, more: Mapping[str, Any]) -> Path:
    """The owner's word that a trade's lost stretch cannot be repaired."""
    facts = days.all_facts(run)
    closed = {
        _key(f)
        for f in facts
        if f["kind"] == "impossible" or (f["kind"] == "repair" and f["end"])
    }
    repaired = {(_key(f), f["since"]) for f in facts if f["kind"] == "repair"}
    left: dict[Key, Fact] = {}
    for fact in facts:
        if fact["kind"] != "unresolved" or fact["id"] != signal:
            continue
        if _key(fact) not in closed and (_key(fact), fact["since"]) not in repaired:
            left.setdefault(_key(fact), fact)
    if not left:
        raise ReadOnlyError("NOTHING_UNRESOLVED: that signal has no open lost stretch")
    rows = [
        {
            name: fact[name]
            for name in ("coin", "at", "id", "delay", "stop_kind", "limit", "since")
        }
        | {"kind": "impossible"}
        for fact in left.values()
    ]
    folder = run / days.CHECK / _free(run, f"repair-impossible-{signal}")
    files = {days.ROWS: "".join(days.dumps(row) + "\n" for row in rows).encode()}
    about = {"signal": signal, "previous_manifest_sha256": _last_manifest(run)}
    days.write_folder(folder, files, {**about, **more})
    return folder
