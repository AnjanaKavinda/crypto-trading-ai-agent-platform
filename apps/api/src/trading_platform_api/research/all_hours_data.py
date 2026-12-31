"""`all-hours-paper-record-v1`: the record's own journal, its rows and the fetch.

**The journal.** Everything the program finds out is one line of ``days/<UTC day>.jsonl``,
on disk before the next step. A line is only added, never changed, and names the sha256
of the line before, back to the start record. When a new day begins, the file of the day
before is packed (``.jsonl.gz``). A line that a crash cut off counts as never written.

**The rows.** The 150 days before S are copied once at the start. After that this record
asks the exchange itself, one question at a time, only for what it does not hold.

- The candle stored first stands. Another answer later is logged as ``changed``.
- **Waiting:** a candle that is over, of which the exchange has given neither it nor a
  later one.
- **Missing** (readings note 1, reading 13): the exchange gave a later candle but not this
  one. It is asked for again for 7 days from that answer; after them the gap is final, and
  a candle that still comes is logged as ``late`` and not used.
- Payments are read the same way, at each coin's own payment times as the exchange lists
  them. The last 7 days of payments are asked for in every round, so one at another time is
  found too. One that is final and not there is never taken as zero in silence.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api.research.broad_data import DAY_MS, QUARTER
from trading_platform_api.research.broad_t1_paper_data import _checked
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.futures_data import (
    BASE_URL,
    FUNDING_MS,
    FUNDING_SNAP_TOLERANCE_MS,
    HOUR_MS,
    snap_row,
)
from trading_platform_api.research.hand_paper_record import COINS, CoinRows, _iso_ms
from trading_platform_api.research.long_run import write_whole
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
DAYS = "days"
FUNDING = "funding"
STEPS = {"15m": QUARTER, "1h": HOUR_MS, FUNDING: FUNDING_MS}
PLACES = tuple((coin, kind) for coin in COINS for kind in STEPS)
ASKED_FOR = 7 * DAY_MS
EVERY = 8  # hours between two payments of a coin that the exchange's list leaves out
CLOCK_LIMIT = 60_000
PAGE = 1_000
PAUSE_SECONDS = 0.3
THROTTLE_SECONDS = 600
Place = tuple[str, str]  # coin, kind
Row = tuple[str, ...]
Clock = Callable[[], int]
FAILURES = (
    httpx.HTTPError, OSError, ValueError, TypeError, KeyError, IndexError,
    ArithmeticError, CandleDataError,
)  # fmt: skip


# ---- the journal ---------------------------------------------------------------------------


@dataclass
class Journal:
    """The lines of one record, in order. Only the program that holds the lock adds."""

    folder: Path
    record: str  # the sha256 of the start record: the first line names it
    before: str = ""
    count: int = 0
    day: str = ""  # of the file that is being written
    whole: tuple[Path, int] | None = None  # after a failed write: the length before it

    def _files(self) -> tuple[list[Path], Path | None]:
        """The packed days, and the open one. A crash can leave a day in both forms: then
        the packed one counts."""
        folder = self.folder / DAYS
        packed = sorted(folder.glob("*.jsonl.gz"))
        names = {path.name.removesuffix(".gz") for path in packed}
        plain = sorted(p for p in folder.glob("*.jsonl") if p.name not in names)
        if len(plain) > 1 or (plain and packed and plain[0].name < packed[-1].name):
            raise ReadOnlyError("BROKEN_JOURNAL: more than one day is open")
        return packed, plain[0] if plain else None

    def read(self) -> Iterator[dict[str, Any]]:
        """Every whole line. Refuses one that is not where it was written."""
        self.before, self.count, self.day = self.record, 0, ""
        packed, plain = self._files()
        for path in (*packed, *([plain] if plain else [])):
            self.day = path.name.split(".")[0]
            try:
                raw = path.read_bytes()
                raw = gzip.decompress(raw) if path.suffix == ".gz" else raw
            except (OSError, EOFError):
                raise ReadOnlyError(f"BROKEN_JOURNAL: {path.name}") from None
            for line in raw.split(b"\n")[:-1]:
                try:
                    found = json.loads(line)
                    right = found["before"] == self.before and found["n"] == self.count
                except (ValueError, KeyError, TypeError):
                    right = False
                if not right:
                    raise ReadOnlyError(f"BROKEN_JOURNAL: {path.name}, {self.count}")
                self.before = hashlib.sha256(line).hexdigest()
                self.count += 1
                yield found

    def _pack(self) -> None:
        """The day that is over, whole, before its plain form goes."""
        path = self.folder / DAYS / f"{self.day}.jsonl"
        if path.exists():
            write_whole(
                path.with_name(f"{path.name}.gz"),
                gzip.compress(path.read_bytes(), 6, mtime=0),
            )
            path.unlink()

    def _cut_off(self, path: Path) -> None:
        """Take away what a crash left of a line."""
        if path.exists() and not (raw := path.read_bytes()).endswith(b"\n"):
            with path.open("r+b") as handle:
                handle.truncate(raw.rfind(b"\n") + 1)

    def _take_back(self) -> None:
        """A line that was not surely on disk goes, whole or not: nobody acted on it."""
        if self.whole is not None:
            path, size = self.whole
            if size == 0:  # a new day's file: only one day may be open
                path.unlink(missing_ok=True)
            elif path.exists():
                with path.open("r+b") as handle:
                    handle.truncate(size)
                    os.fsync(handle.fileno())
            self.whole = None

    def add(self, at: int, what: str, **more: Any) -> dict[str, Any]:
        """One line, on disk when this returns. If it fails nothing was added: the next
        call takes back what it left, before anything else."""
        self._take_back()
        made = {"n": self.count, "before": self.before, "at": at, "what": what, **more}
        line = json.dumps(made, separators=(",", ":")).encode()
        day = max(self.day, _iso_ms(at)[:10])
        if self.day and day != self.day:
            self._cut_off(self.folder / DAYS / f"{self.day}.jsonl")
            self._pack()
        path = self.folder / DAYS / f"{day}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.with_name(f"{path.name}.gz").exists():
            raise ReadOnlyError(f"BROKEN_JOURNAL: {path.name} is packed already")
        self._cut_off(path)
        self.whole = path, path.stat().st_size if path.exists() else 0
        with path.open("ab") as handle:
            handle.write(line + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        self.whole = None
        self.day, self.before = day, hashlib.sha256(line).hexdigest()
        self.count += 1
        found: dict[str, Any] = json.loads(line)
        return found


# ---- the rows --------------------------------------------------------------------------------


def _same(a: Sequence[str], b: Sequence[str]) -> bool:
    return [D(x) for x in a] == [D(x) for x in b]


@dataclass
class Store:
    """The rows of the seven coins, and what is known of those that are not there."""

    rows: dict[Place, dict[int, Row]] = field(
        default_factory=lambda: {place: {} for place in PLACES}
    )
    first: dict[Place, int] = field(default_factory=dict)  # from here it asks itself
    received: dict[Place, dict[int, int]] = field(
        default_factory=lambda: {place: {} for place in PLACES}
    )
    # A place without a row -> when the exchange first gave a later one without it.
    missing: dict[Place, dict[int, int]] = field(
        default_factory=lambda: {place: {} for place in PLACES}
    )
    changed: dict[tuple[str, str, int], Row] = field(default_factory=dict)
    late: dict[tuple[str, str, int], Row] = field(default_factory=dict)
    # Payments that stand off their full hour, as the exchange gave them. Not used.
    beside: dict[str, dict[int, str]] = field(
        default_factory=lambda: {coin: {} for coin in COINS}
    )
    # Hours between payments, as listed: coin -> [hours, first and last time listed so].
    listed: dict[str, list[tuple[int, int, int]]] = field(
        default_factory=lambda: {coin: [] for coin in COINS}
    )

    def warm_up(self, rows: Mapping[str, Sequence[Sequence[str]]]) -> None:
        """The copy that was made at the start. What it lacks stays as it is, because the
        running record counts with the same candles."""
        for coin, kind in PLACES:
            held = self.rows[coin, kind]
            for row in rows[f"{coin} {kind}"]:
                held[int(row[0])] = tuple(row)
            if held:
                last, step = max(held), HOUR_MS if kind == FUNDING else STEPS[kind]
                self.first[coin, kind] = last - last % step + step

    def add(self, line: Mapping[str, Any]) -> None:
        """A line ``rows`` of the journal."""
        for coin, hours in (line["payment_hours"] or {}).items():
            spans = self.listed[coin]
            if spans and spans[-1][0] == hours:
                spans[-1] = (hours, spans[-1][1], line["at"])
            else:
                spans.append((hours, line["at"], line["at"]))
        for name, rows in line["rows"].items():
            coin, kind = name.split(" ")
            for when, row in rows:
                at = int(row[0])
                self.rows[coin, kind][at] = tuple(row)
                self.received[coin, kind][at] = when
                self.missing[coin, kind].pop(at, None)
        for name, gaps in line["missing"].items():
            coin, kind = name.split(" ")
            for when, at in gaps:
                self.missing[coin, kind].setdefault(at, when)
        for coin, at, rate in line["beside"]:
            self.beside[coin][at] = rate
        for found, held in ((line["changed"], self.changed), (line["late"], self.late)):
            for coin, kind, _, row in found:
                held[coin, kind, int(row[0])] = tuple(row)

    def _hours(self, coin: str, at: int) -> int:
        """Between two lists that differ, only what both name is due."""
        around = []
        for hours, first, last in self.listed[coin]:
            if first <= at <= last:
                return hours
            if last < at:
                around = [hours]
            else:
                around.append(hours)
                break
        return max(around, default=EVERY)

    def due(self, place: Place, first: int, end: int) -> Iterator[int]:
        """Each time from ``first`` to before ``end`` at which a row is due."""
        coin, kind = place
        step = HOUR_MS if kind == FUNDING else STEPS[kind]
        for at in range(first + -first % step, end, step):
            if kind != FUNDING or at % (self._hours(coin, at) * HOUR_MS) == 0:
                yield at

    def lost_payments(self, now: int) -> dict[str, list[int]]:
        """What is still missing after the 7 days."""
        return {
            coin: found
            for coin in COINS
            if (
                found := sorted(
                    at
                    for at in self.missing[coin, FUNDING]
                    if self.is_final((coin, FUNDING), at, now)
                )
            )
        }

    def beside_of(self) -> dict[str, set[int]]:
        """The full hours that such a payment stands beside."""
        return {
            coin: {(at + HOUR_MS // 2) // HOUR_MS * HOUR_MS for at in found}
            for coin, found in self.beside.items()
        }

    def is_final(self, place: Place, at: int, now: int) -> bool:
        since = self.missing[place].get(at)
        return since is not None and now >= since + ASKED_FOR

    def open_gaps(self, until: int, now: int) -> dict[Place, list[int]]:
        """What is due before ``until``, not there and not final: missing or waiting. A
        payment is due at its own time, a candle when it is over."""
        found = {}
        for place in PLACES:
            held, step = self.rows[place], STEPS[place[1]]
            end = until + 1 if place[1] == FUNDING else until - step + 1
            left = [
                at
                for at in self.due(place, self.first[place], end)
                if at not in held and not self.is_final(place, at, now)
            ]
            if left:
                found[place] = left
        return found

    def waiting(self, close: int) -> list[str]:
        """The coins whose candles up to ``close`` can still come at any moment: they had
        some in the three hours before."""
        found = []
        for coin in COINS:
            last = {kind: max(self.rows[coin, kind], default=0) for kind in STEPS}
            hour = close - close % HOUR_MS - HOUR_MS
            if last["15m"] >= close - 3 * HOUR_MS and (
                last["15m"] < close - QUARTER or last["1h"] < hour
            ):
                found.append(coin)
        return found

    def coins(self) -> dict[str, CoinRows]:
        def of(coin: str, kind: str) -> list[Row]:
            return [row for _, row in sorted(self.rows[coin, kind].items())]

        return {
            coin: CoinRows(
                of(coin, "15m"),
                of(coin, "1h"),
                [(int(at), D(rate)) for at, rate in of(coin, FUNDING)],
            )
            for coin in COINS
        }


# ---- the exchange ----------------------------------------------------------------------------------


class Throttled(RuntimeError):
    """The exchange asks for fewer requests: no question at all for ``seconds``."""

    def __init__(self, status: int, seconds: int) -> None:
        super().__init__(f"HTTP {status}")
        self.seconds = seconds


@dataclass
class Exchange:
    """Binance's public answers. No key, no account, no order path."""

    client: httpx.Client
    clock: Clock
    pause: Callable[[float], None] = time.sleep
    # Payments more than a second beside a full hour: (coin, their time, rate).
    beside: list[tuple[str, int, str]] = field(default_factory=list)

    def _answer(self, path: str, **params: Any) -> Any:
        response = self.client.get(f"{BASE_URL}/fapi/v1/{path}", params=params)
        if response.status_code in (418, 429):
            after = response.headers.get("retry-after", "")
            asked = int(after) if after.isdigit() else 0
            raise Throttled(response.status_code, max(asked, THROTTLE_SECONDS))
        response.raise_for_status()
        return response.json()

    def _get(self, path: str, **params: Any) -> Any:
        self.pause(PAUSE_SECONDS)
        return self._answer(path, **params)

    def time(self) -> tuple[int, int]:
        """How far the exchange's clock is ahead of this computer's, and how much that
        can be off, both in ms."""
        sent = self.clock()
        theirs = int(self._answer("time")["serverTime"])
        back = self.clock()
        return theirs - (sent + back) // 2, abs(back - sent) // 2 + 1

    def payment_hours(self) -> dict[str, int]:
        """The hours between two payments of each coin, by the exchange's own list. It
        leaves out the coins with the usual eight."""
        listed = {
            item["symbol"]: int(item["fundingIntervalHours"])
            for item in self._get("fundingInfo")
            if item["symbol"] in COINS
        }
        if not set(listed.values()) <= {1, 2, 4, 8}:
            raise CandleDataError("fundingInfo: other hours than 1, 2, 4 or 8")
        return {coin: listed.get(coin, EVERY) for coin in COINS}

    def rows(self, place: Place, first: int, until: int) -> list[tuple[int, Row]]:
        """Each row from ``first`` to before ``until`` with the time of its receipt. The
        caller asks for closed candles alone. A payment stands a moment beside its full
        hour on the exchange's clock; it is put on it. One that is further off is not
        used and not moved: ``beside`` holds it, and its regular time stays open."""
        coin, kind = place
        found: list[tuple[int, list[str]]] = []
        cursor, end = first, until
        if kind == FUNDING:
            cursor -= FUNDING_SNAP_TOLERANCE_MS
            until += FUNDING_SNAP_TOLERANCE_MS
        while cursor < until:
            asked: dict[str, Any] = {
                "symbol": coin,
                "startTime": cursor,
                "endTime": until - 1,
                "limit": PAGE,
            }
            if kind == FUNDING:
                page = self._get("fundingRate", **asked)
            else:
                asked["limit"] = min(PAGE, (until - cursor) // STEPS[kind] + 1)
                page = self._get("klines", interval=kind, **asked)
            at = self.clock()
            if not isinstance(page, list) or len(page) > PAGE:
                raise CandleDataError(f"{coin} {kind}: unexpected answer")
            for item in page:
                if kind == FUNDING:
                    if item["symbol"] != coin:
                        raise CandleDataError(f"{coin} {kind}: another coin")
                    row = [str(item["fundingTime"]), str(item["fundingRate"])]
                else:
                    row = [str(item[i]) for i in range(7)]
                if not cursor <= int(row[0]) < until:
                    raise CandleDataError(f"{coin} {kind}: outside the question")
                cursor = int(row[0]) + 1
                found.append((at, snap_row(row)[0] if kind == FUNDING else row))
            if len(page) < asked["limit"]:
                break
        found = [(at, row) for at, row in found if first <= int(row[0]) < end]
        if kind == FUNDING:
            for _, row in found:
                if int(row[0]) % HOUR_MS:
                    self.beside.append((coin, int(row[0]), row[1]))
            found = [(at, row) for at, row in found if not int(row[0]) % HOUR_MS]
        checked = _checked(coin, kind, (row for _, row in found), first, end)
        return [
            (at, tuple(row.split(",")))
            for (at, _), row in zip(found, checked, strict=True)
        ]


# ---- one question about everything that is not there -----------------------------------------------


def _wanted(store: Store, place: Place, until: int, now: int) -> int:
    """From when on a coin's rows are asked for."""
    kind = place[1]
    step = HOUR_MS if kind == FUNDING else STEPS[kind]
    last = max(store.rows[place], default=0)
    following = max(store.first[place], last - last % step + step)
    gaps = [at for at in store.missing[place] if not store.is_final(place, at, now)]
    if kind == FUNDING:
        return min([following, *gaps, max(store.first[place], until - ASKED_FOR)])
    return min([following, *gaps])


def look(
    store: Store, exchange: Exchange, until: int, now: int, coins: Iterable[str] = COINS
) -> dict[str, Any]:
    """Ask for everything that is not there and over at ``until``: what a line ``rows``
    holds. A coin whose questions fail stays as it was; that is never a gap. Payments
    that fail hold back no candle."""
    rows: dict[str, list[tuple[int, Row]]] = {}
    missing: dict[str, list[tuple[int, int]]] = {}
    changed: list[tuple[str, str, int, Row]] = []
    late: list[tuple[str, str, int, Row]] = []
    failed: dict[str, str] = {}
    hours: dict[str, int] | None = None
    if coins is COINS:
        try:
            hours = exchange.payment_hours()
        except FAILURES as exc:
            failed["payment times"] = type(exc).__name__
    for coin in coins:
        got: list[tuple[str, int, list[tuple[int, Row]]]] = []
        for name, kinds in ((coin, ("15m", "1h")), (f"{coin} {FUNDING}", (FUNDING,))):
            there_now = []
            try:
                for kind in kinds:
                    step = STEPS[kind]
                    first = _wanted(store, (coin, kind), until, now)
                    end = until + 1 if kind == FUNDING else until - until % step
                    if first < end:
                        answer = exchange.rows((coin, kind), first, end)
                        there_now.append((kind, first, answer))
            except FAILURES as exc:
                said = f": {exc}" if isinstance(exc, CandleDataError) else ""
                failed[name] = f"{type(exc).__name__}{said}"
                continue
            got += there_now
        for kind, first, answer in got:
            place, name = (coin, kind), f"{coin} {kind}"
            held, there = store.rows[place], {int(row[0]) for _, row in answer}
            for when, row in answer:
                at = int(row[0])
                if at in held:
                    known = store.changed.get((coin, kind, at), held[at])
                    if not _same(known, row):
                        changed.append((coin, kind, when, row))
                elif store.is_final(place, at, now):
                    if (coin, kind, at) not in store.late:
                        late.append((coin, kind, when, row))
                else:
                    rows.setdefault(name, []).append((when, row))
            if not answer:
                continue
            when, newest = answer[-1][0], int(answer[-1][1][0])
            for at in store.due(place, max(first, store.first[place]), newest):
                if (
                    at not in there
                    and at not in held
                    and at not in store.missing[place]
                ):
                    missing.setdefault(name, []).append((when, at))
    beside = [one for one in exchange.beside if one[1] not in store.beside[one[0]]]
    exchange.beside.clear()
    return {
        "rows": rows,
        "missing": missing,
        "changed": changed,
        "late": late,
        "beside": beside,
        "payment_hours": hours,
        "failed": failed,
    }
