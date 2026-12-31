"""Order-flow paper record: the repair of a lost stretch in an open trade.

The rule was fixed before the start (section 7 of the text, readings note 1, B1 and
C9). At the start the owner chooses once, for the whole record:

- ``ALWAYS``: each morning the exchange's public file of that day's trades is looked
  for. Before that the recorder's own raw days must be there. A file that is not
  published yet, cannot be fetched, or does not pass its checksum and format check is
  no attempt; the accounts wait, and the look is written down. The first sound file is
  read once, and that answer is final: its trades join the saved ones on both sides
  without a missing number, or the repair is impossible. If the exchange says that
  there is no such file, 7 days after the lost day, it is impossible too.
- ``NEVER``: every account that held the trade ends at the lost stretch.

A repaired trade is replayed over the lost trades. If it ended there, that is its end;
if not, it goes on as if nothing had been lost. The end's cost comes from the
recorder's own book. Each answer has its own folder, and no older file changes.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import zipfile
import zlib
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api.research import flow_paper_day as days
from trading_platform_api.research import flow_paper_trades as trades
from trading_platform_api.research.crowded_positioning import CrowdedError
from trading_platform_api.research.flow_paper_book import View
from trading_platform_api.research.flow_paper_events import (
    BOOK,
    DAY,
    SECOND,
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
ALWAYS, NEVER = "repairs are tried, always", "no repairs"
WAYS = (ALWAYS, NEVER)
HOST = "https://data.binance.vision"
FILE = "{coin}-aggTrades-{day}.zip"
URL = HOST + "/data/futures/um/daily/aggTrades/{coin}/" + FILE
COLUMNS = (
    "agg_trade_id",
    "price",
    "quantity",
    "first_trade_id",
    "last_trade_id",
    "transact_time",
    "is_buyer_maker",
)
OFFERED_WITHIN = 7  # whole UTC days after the lost one
PUBLIC = "public-trades.json.gz"

Get = Callable[[str], bytes | None]  # an address -> the file; None: there is none


class NoAnswer(Exception):
    """No attempt: the accounts go on waiting."""


class Unreachable(NoAnswer):
    """The network failed: nothing more is asked in this run."""


class Impossible(Exception):
    """The answer is final: the trades do not join, or are not offered."""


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


def first_holes(facts: Sequence[Fact]) -> dict[Key, Fact]:
    """Each trade's first open hole: a later one matters only if it got that far."""
    first: dict[Key, Fact] = {}
    for hole in days.unsettled(facts):
        first.setdefault(_key(hole), hole)
    return first


def open_holes(run: Path) -> tuple[dict[Stretch, list[Key]], list[Fact]]:
    """The stretches that are closed on both sides, and all facts."""
    facts = days.all_facts(run)
    ends: dict[tuple[str, int], int] = {}  # coin and number after: number before
    for fact in facts:
        if fact["kind"] == "exit_if_repaired":
            for hole in fact["holes"]:
                ends[fact["coin"], hole["after"]] = hole["before"]
    folders = days.day_folders(run)
    if folders:
        for coin, engine in days.carried_from(folders[-1]).engines.items():
            for position in engine.positions:
                for hole in position.holes:
                    if hole.before is not None:
                        ends[coin, hole.after] = hole.before
    found: dict[Stretch, list[Key]] = defaultdict(list)
    for key, fact in first_holes(facts).items():
        before = ends.get((fact["coin"], fact["after"]))
        if before is not None:
            place = fact["coin"], fact["after"], before, fact["since"], fact["until"]
            found[Stretch(*place)].append(key)
    return dict(found), facts


def raw_files(
    run: Path, source: days.Source, stretch: Stretch
) -> dict[int, tuple[list[Any], list[str]]]:
    """The recorder's own days that the cost of an end needs. A file that a day's check
    had already named as lost never reached the record; any other must be there."""
    found = {}
    for day in days.raw_days(stretch.since, stretch.until):
        folder = run / days.CHECK / days.name_of(day)
        gone = days.read_manifest(folder, ())[0]["raw_files_lost"]
        try:
            found[day] = source.files(days.name_of(day), gone)
        except ReadOnlyError as problem:
            raise NoAnswer(
                f"RAW_FILES_GONE: restore them from the backup ({problem})"
            ) from None
    return found


def _ask(url: str, get: Get) -> bytes | None:
    try:
        return get(url)
    except (CrowdedError, httpx.HTTPError, OSError) as problem:
        # the kind alone: the text can hold a folder of this computer
        kind = type(problem).__name__
        raise Unreachable(f"the exchange could not be asked ({kind})") from None


def public_file(
    coin: str, day: int, get: Get, clock: Callable[[], int]
) -> tuple[bytes, str]:
    """The day's published file, equal to its published checksum."""
    name = FILE.format(coin=coin, day=days.name_of(day))
    url = URL.format(coin=coin, day=days.name_of(day))
    raw = _ask(url, get)
    if raw is None:
        if clock() >= day + (OFFERED_WITHIN + 1) * DAY:
            raise Impossible(f"the exchange does not offer {name}")
        raise NoAnswer(f"{name} is not published yet")
    said = _ask(f"{url}.CHECKSUM", get)
    digest = hashlib.sha256(raw).hexdigest()
    if said is None or said.decode("ascii", "replace").split() != [digest, name]:
        raise NoAnswer(f"{name} does not pass its checksum")
    return raw, digest


def rows_in(raw: bytes, name: str, day: int, stretch: Stretch) -> list[dict[str, Any]]:
    """The format check of the whole file, and its rows of the lost numbers."""
    found, last = [], -1
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as packed:
            if packed.namelist() != [name.replace(".zip", ".csv")]:
                raise ValueError
            with packed.open(packed.namelist()[0]) as lines:
                for place, line in enumerate(io.TextIOWrapper(lines, "ascii")):
                    cells = line.strip().split(",")
                    if place == 0 and tuple(cells) == COLUMNS:
                        continue
                    number, price, size, first, final, at, rested = cells
                    a, moment = int(number), int(at)
                    if (
                        a <= last
                        or not day <= moment < day + DAY
                        or rested not in ("true", "false")
                        or not D(price) > 0
                        or not D(size) >= 0
                        or int(first) > int(final)
                    ):
                        raise ValueError
                    last = a
                    if stretch.after < a < stretch.before:
                        found.append(
                            {"a": a, "p": price, "q": size, "f": int(first)}
                            | {"l": int(final), "T": moment, "m": rested == "true"}
                        )
            if last < 0:
                raise ValueError
    except (ValueError, ArithmeticError, zipfile.BadZipFile, zlib.error, EOFError):
        raise NoAnswer(f"{name} does not pass its format check") from None
    return found


def fetch(
    stretch: Stretch, get: Get, clock: Callable[[], int]
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """The public rows of the lost numbers, and the sha256 of each file. All files of a
    stretch over midnight must be sound before any is used."""
    rows, files = [], {}
    # so close to midnight a step back can put a number into the other day's file
    since, until = stretch.since - SECOND, stretch.until + SECOND
    for day in range(since - since % DAY, until + 1, DAY):
        name = FILE.format(coin=stretch.coin, day=days.name_of(day))
        raw, files[name] = public_file(stretch.coin, day, get, clock)
        rows += rows_in(raw, name, day, stretch)
    return sorted(rows, key=lambda row: int(row["a"])), files


def joined(stretch: Stretch, rows: Sequence[Mapping[str, Any]]) -> list[Trade]:
    """The numbers alone decide. The exchange's time can step back between two numbers;
    as in the feed, a trade is then never earlier than the one before it."""
    numbers = list(range(stretch.after + 1, stretch.before))
    found: list[Trade] = []
    try:
        if not numbers or [int(row["a"]) for row in rows] != numbers:
            raise ValueError
        at = stretch.since
        for row in rows:
            moment, price = int(row["T"]), D(row["p"])
            if price <= 0:
                raise ValueError
            at = min(max(at, moment), stretch.until)
            number, first, last = (int(row[name]) for name in ("a", "f", "l"))
            size, rested = D(row["q"]), bool(row["m"])
            found.append(Trade(number, first, last, price, size, at, rested))
    except (KeyError, TypeError, ValueError, ArithmeticError):
        raise Impossible("the public trades do not join the saved ones") from None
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


def book_before(
    run: Path, source: days.Source, files: Mapping[int, Any], coin: str, trade: Trade
) -> View | str:
    """The recorder's book strictly before the trade, rebuilt from the day before."""
    day = day_of(trade.at)
    carried = days.carried_from(run / days.CHECK / days.name_of(day - DAY))
    engine = carried.engines[coin]
    earlier, today = files[day - DAY][0], files[day][0]
    feed = Feed(coin, patience_ms=None, resume=engine.resume())
    needed = days._still_needed(carried, day, earlier)
    for conn, msg in source.messages([*needed, *today]):
        for event in feed.message(conn, msg):
            at = getattr(event, "at", 0)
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
    files: Mapping[int, Any],
    stretch: Stretch,
    keys: Sequence[Key],
    facts: Sequence[Fact],
    lost: Sequence[Trade],
    rows: Sequence[Mapping[str, Any]],
    more: Mapping[str, Any],
) -> Path:
    """All trades that this stretch hit, replayed over it, in one new folder."""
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
                views[trade.id] = book_before(run, source, files, stretch.coin, trade)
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
    saved = {
        days.ROWS: "".join(days.dumps(fact) + "\n" for fact in found).encode(),
        PUBLIC: gzip.compress(json.dumps(list(rows)).encode(), 6, mtime=0),
    }
    about = {
        "coin": stretch.coin,
        "from_trade": stretch.after + 1,
        "to_trade": stretch.before - 1,
        "since": stretch.since,
        "until": stretch.until,
        "previous_manifest_sha256": _last_manifest(run),
    }
    days.write_folder(folder, saved, {**about, **more})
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


def give_up(
    run: Path, holes: Mapping[Key, Fact], reason: str, more: Mapping[str, Any]
) -> Path:
    """The final word that these trades are not repaired. Their accounts end there."""
    rows = [
        {
            name: hole[name]
            for name in ("coin", "at", "id", "delay", "stop_kind", "limit", "since")
        }
        | {"kind": "impossible", "reason": reason}
        for hole in holes.values()
    ]
    first = next(iter(holes.values()))
    name = f"repair-none-{days.name_of(first['since'])}-{first['coin']}"
    folder = run / days.CHECK / _free(run, f"{name}-{first['after']}")
    files = {days.ROWS: "".join(days.dumps(row) + "\n" for row in rows).encode()}
    about = {"reason": reason, "previous_manifest_sha256": _last_manifest(run)}
    days.write_folder(folder, files, {**about, **more})
    return folder


def note_look(run: Path, stretch: Stretch, reason: str, at: int) -> None:
    line = {"coin": stretch.coin, "after": stretch.after, "at": at, "reason": reason}
    path = run / days.CHECK / days.LOOKS
    old = path.read_bytes() if path.is_file() else b""
    cut = "\n" if old and not old.endswith(b"\n") else ""  # by a power cut
    with path.open("a", encoding="utf-8") as out:
        out.write(cut + days.dumps(line) + "\n")


def settle_all(
    run: Path,
    source: days.Source,
    way: str,
    more: Mapping[str, Any],
    get: Get,
    clock: Callable[[], int],
) -> list[str]:
    """Every open stretch, by the way that was chosen at the start."""
    said: list[str] = []
    if way == NEVER:
        while holes := first_holes(days.all_facts(run)):
            one = next(iter(holes.values()))
            place = one["coin"], one["after"]
            same = {k: h for k, h in holes.items() if (h["coin"], h["after"]) == place}
            give_up(run, same, NEVER, more)
            said.append(f"{one['coin']} after {one['after']}: {NEVER}")
        return said
    if way != ALWAYS:
        raise ReadOnlyError("WRONG_RECORD: the start record names no way of repairs")
    seen: set[Stretch] = set()
    down: Unreachable | None = None
    while True:
        found, facts = open_holes(run)
        left = [one for one in found if one not in seen]
        if not left:
            return said
        stretch = min(left, key=lambda one: (one.since, one.coin))
        seen.add(stretch)
        keys = found[stretch]
        name = f"{stretch.coin} {stretch.after + 1} to {stretch.before - 1}"
        about: dict[str, Any] = {**more}
        try:
            if down is not None:
                raise down
            files = raw_files(run, source, stretch)
            rows, sums = fetch(stretch, get, clock)
            about |= {"source": HOST, "public_files_sha256": sums}
            lost = joined(stretch, rows)
        except NoAnswer as problem:
            down = problem if isinstance(problem, Unreachable) else None
            note_look(run, stretch, str(problem), clock())
            said.append(f"{name}: waits, {problem}")
            continue
        except Impossible as problem:
            holes = first_holes(facts)
            about |= {"tried_at_ms": clock()}
            give_up(run, {key: holes[key] for key in keys}, str(problem), about)
            said.append(f"{name}: no repair, {problem}")
            continue
        repair(run, source, files, stretch, keys, facts, lost, rows, about)
        said.append(f"{name}: {len(keys)} trades replayed")
