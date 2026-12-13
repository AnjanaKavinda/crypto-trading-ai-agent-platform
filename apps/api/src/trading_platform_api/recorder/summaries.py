"""Per-day recorder summaries built from the raw files (#699, part 1).

For each market (spot, usdm), symbol (BTCUSDT, ETHUSDT) and UTC day, two
compressed JSON-lines files are written under ``summaries/<day>/``:

- ``<market>-<SYMBOL>-footprint.jsonl.gz``: one line per minute (1440). Each
  line has buy-aggressor and sell-aggressor base volume and trade count per
  fixed price row (BTC 1 USDT, ETH 0.1 USDT), from aggregate trades.
- ``<market>-<SYMBOL>-book.jsonl.gz``: one line per 5 s (17280). Each line has
  the bid and ask size per row (BTC 5 USDT, ETH 0.5 USDT) within ±0.5 % of mid,
  from a book rebuilt with the live recorder's sequence rules
  (:class:`DepthSequencer`).

Nothing is estimated, filled or interpolated. A minute or a snapshot is
``GAP`` when its data cannot be proven complete:

- footprint: an aggregate-trade id jump, no continuous trade before or after,
  or a recorder gap on the trade connection;
- book: the book is not LIVE (awaiting a snapshot or re-syncing), the next
  diff event breaks the sequence (or never arrives), or a recorder gap on the
  depth connection. A snapshot is emitted only when the *next* diff event
  proves that no update was missed in between.

The book is known only within the price range of the last applied REST
snapshot (1000 levels), so each line lists only rows fully inside that range
and states it (``lo``/``hi``). Every hourly REST snapshot refreshes it.

``summaries/<day>/manifest.json`` lists each output file with its sha256,
the raw files read with their sha256 from the recorder manifests, every
recorder gap of the day, the parameters and the code commit. The day folder
appears only when the whole build succeeded; a raw file whose sha256 does not
match its manifest stops the build. Recorded data is not evidence.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import shutil
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Any

from trading_platform_api.recorder.runner import SYMBOLS
from trading_platform_api.recorder.sequencer import (
    LIVE,
    DepthSequencer,
)

SCHEMA = "of5-recorder-summary-v2"  # v2: OUTSIDE_COVERED_RANGE sides (#706)
LABEL = "recorded (OF5) — not evidence"
MARKETS = ("spot", "usdm")
SCALE = 10**8  # prices are held as integer ticks of 1e-8
FOOTPRINT_ROW = {"BTCUSDT": Decimal("1"), "ETHUSDT": Decimal("0.1")}
BOOK_ROW = {"BTCUSDT": Decimal("5"), "ETHUSDT": Decimal("0.5")}
BOOK_BAND = Decimal("0.005")  # ±0.5 % of mid
BOOK_INTERVAL_MS = 5_000
MINUTE_MS = 60_000
DAY_MS = 86_400_000
RECENT_EVENTS = 600  # about 60 s of 100 ms diffs, replayed onto a new snapshot
TRADE_CONN = {"spot": "spot", "usdm": "usdm-market"}
DEPTH_CONN = {"spot": "spot", "usdm": "usdm-public"}
COMMIT = re.compile(r"[0-9a-f]{40}")
FILE_NAME = re.compile(
    r"^(?P<market>[a-z]+)-(?P<hour>\d{8}T\d{2})-(?P<n>\d+)\.jsonl\.gz$"
)
OK = "OK"
GAP = "GAP"


class SummaryError(RuntimeError):
    """The day cannot be summarised honestly: nothing is written."""


# ---- small helpers ---------------------------------------------------------


@lru_cache(maxsize=1 << 16)
def _tick(text: str) -> int:
    return int(Decimal(text) * SCALE)


def _price(tick: int) -> str:
    return format((Decimal(tick) / SCALE).normalize(), "f")


def _amount(value: Decimal) -> str:
    return "0" if value == 0 else format(value.normalize(), "f")


def _zero(text: str) -> bool:
    return text.strip("0.") == ""


def _day_start(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


def _iso_ms(text: str) -> int:
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000)


def code_commit_from_env(explicit: str | None) -> str:
    commit = (explicit or os.environ.get("RECORDER_CODE_COMMIT", "")).strip()
    if not COMMIT.fullmatch(commit):
        raise SummaryError(
            "The code commit is unknown: build the image with "
            "--build-arg CODE_COMMIT=$(git rev-parse HEAD) or pass --code-commit."
        )
    return commit


def _file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def manifest_entries(root: Path, day: str) -> list[dict[str, Any]]:
    path = root / "manifests" / f"{day}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


def _order(entry: dict[str, Any]) -> tuple[str, int]:
    match = FILE_NAME.match(Path(entry["file"]).name)
    if match is None:
        raise SummaryError(f"Unexpected raw file name {entry['file']}.")
    return match["hour"], int(match["n"])


def _market_entries(entries: list[dict[str, Any]], market: str) -> list[dict[str, Any]]:
    chosen = [e for e in entries if e["file"].split("/")[1] == market]
    return sorted(chosen, key=_order)


def recorder_gaps(root: Path, day: str) -> list[dict[str, Any]]:
    path = root / "gaps.jsonl"
    if not path.exists():
        return []
    gaps = []
    for line in path.read_text("utf-8").splitlines():
        if line:
            entry = json.loads(line)
            if str(entry.get("recorded_at", "")).startswith(day):
                gaps.append(entry)
    return gaps


# ---- footprint ---------------------------------------------------------------


@dataclass
class Footprint:
    symbol: str
    start: int
    row: int = 0
    last_id: int | None = None
    last_time: int | None = None
    id_breaks: int = 0
    cells: dict[int, dict[int, list[Any]]] = field(default_factory=dict)
    status: list[str | None] = field(default_factory=lambda: [None] * 1440)

    def __post_init__(self) -> None:
        self.row = int(FOOTPRINT_ROW[self.symbol] * SCALE)

    def _minute(self, moment: int) -> int:
        return (moment - self.start) // MINUTE_MS

    def mark(self, first: int, last: int, reason: str) -> None:
        for minute in range(max(first, 0), min(last, 1439) + 1):
            if self.status[minute] is None:
                self.status[minute] = reason

    def trade(self, data: dict[str, Any]) -> None:
        agg_id, moment = int(data["a"]), int(data["T"])
        if self.last_id is not None and agg_id <= self.last_id:
            return  # the same aggregate trade received again
        if self.last_id is None:
            self.mark(0, self._minute(moment), "NO_EARLIER_TRADE")
        elif agg_id != self.last_id + 1:
            self.id_breaks += 1
            assert self.last_time is not None
            self.mark(
                self._minute(self.last_time), self._minute(moment), "TRADE_ID_GAP"
            )
        self.last_id, self.last_time = agg_id, moment
        minute = self._minute(moment)
        if not 0 <= minute < 1440:
            return
        price = _tick(str(data["p"]))
        row = price - price % self.row
        cell = self.cells.setdefault(minute, {}).setdefault(
            row, [Decimal(0), Decimal(0), 0, 0]
        )
        count = int(data["l"]) - int(data["f"]) + 1
        if data["m"]:  # buyer is the maker: the seller was the aggressor
            cell[1] += Decimal(str(data["q"]))
            cell[3] += count
        else:
            cell[0] += Decimal(str(data["q"]))
            cell[2] += count

    def finish(self) -> None:
        if self.last_time is None:
            self.mark(0, 1439, "NO_TRADE_RECORDED")
        else:
            self.mark(self._minute(self.last_time), 1439, "NO_LATER_TRADE")

    def lines(self) -> Iterator[dict[str, Any]]:
        for minute in range(1440):
            line: dict[str, Any] = {"t": self.start + minute * MINUTE_MS}
            reason = self.status[minute]
            if reason is not None:
                line.update(status=GAP, reason=reason)
            else:
                cells = self.cells.get(minute, {})
                line.update(
                    status=OK,
                    rows=[
                        [_price(r), _amount(c[0]), _amount(c[1]), c[2], c[3]]
                        for r, c in sorted(cells.items())
                    ],
                )
            yield line


# ---- order book ----------------------------------------------------------------


@dataclass
class Depth:
    first: int
    final: int
    previous: int | None
    time: int
    bids: list[list[str]]
    asks: list[list[str]]


class Replay:
    """One rebuilt book: a REST snapshot plus diffs, checked by DepthSequencer."""

    def __init__(self, market: str, snapshot: dict[str, Any]) -> None:
        self.seq = DepthSequencer(market)
        self.bids = {_tick(p): q for p, q in snapshot["bids"] if not _zero(q)}
        self.asks = {_tick(p): q for p, q in snapshot["asks"] if not _zero(q)}
        prices = [*self.bids, *self.asks]
        self.lo = min(prices) if prices else 0
        self.hi = max(prices) if prices else 0
        self.failed: str | None = None
        self.seq.apply_snapshot(int(snapshot["lastUpdateId"]))  # empty id buffer

    @property
    def live(self) -> bool:
        return self.seq.status == LIVE

    def continuous(self, event: Depth) -> bool:
        assert self.seq.last_u is not None
        if self.seq.market == "usdm":
            return event.previous == self.seq.last_u
        return event.first == self.seq.last_u + 1

    def feed(self, event: Depth) -> None:
        """Bridge or extend with one diff event; a break marks this replay failed."""
        before = self.seq.status
        reason = self.seq.on_event(event.first, event.final, event.previous)
        if reason is not None:
            self.failed = reason
            return
        if before == LIVE or self.seq.status == LIVE:
            for side, levels in ((self.bids, event.bids), (self.asks, event.asks)):
                for price_text, quantity in levels:
                    price = _tick(price_text)
                    if not self.lo <= price <= self.hi:
                        continue  # outside the snapshot's range: unknown
                    if _zero(quantity):
                        side.pop(price, None)
                    else:
                        side[price] = quantity


@dataclass
class Book:
    market: str
    symbol: str
    start: int
    gap_slots: dict[int, str]
    out: Any  # gzip file handle
    current: Replay | None = None
    pending: Replay | None = None
    recent: deque[Depth] = field(default_factory=lambda: deque(maxlen=RECENT_EVENTS))
    next_slot: int = 0
    ok: int = 0
    gaps: int = 0
    coverage: list[Decimal] = field(default_factory=list)
    resyncs: int = 0
    partial: int = 0

    def __post_init__(self) -> None:
        self.row = int(BOOK_ROW[self.symbol] * SCALE)

    # emission ---------------------------------------------------------------

    def _emit_until(self, moment: int, reason: str | None) -> None:
        """Emit every 5 s slot before ``moment``: OK from the current book, or GAP."""
        while self.next_slot < 17280:
            slot_time = self.start + self.next_slot * BOOK_INTERVAL_MS
            if slot_time >= moment:
                return
            forced = self.gap_slots.get(self.next_slot)
            line: dict[str, Any] = {"t": slot_time}
            if reason is None and forced is None:
                assert self.current is not None
                line.update(self._rows(self.current))
            else:
                line.update(status=GAP, reason=forced or reason)
            self._write(line)
            self.next_slot += 1

    def _write(self, line: dict[str, Any]) -> None:
        if line["status"] == OK:
            self.ok += 1
        else:
            self.gaps += 1
        self.out.write((json.dumps(line, separators=(",", ":")) + "\n").encode())

    def _rows(self, book: Replay) -> dict[str, Any]:
        """One snapshot line from a LIVE book (#706).

        Every level inside the last REST snapshot's range [lo, hi] is known
        exactly. Both sides inside it: rows within ±BOOK_BAND of mid, with the
        exact best bid and ask. One side has no level inside it (the price has
        moved towards or past the range's edge): that side's market is
        ``OUTSIDE_COVERED_RANGE``; the covered rows nearest that edge are
        still listed (exact: the other side truly has no level inside the
        range), and best bid and ask are unknown (null), never estimated.
        """
        if not book.bids and not book.asks:
            return {"status": GAP, "reason": "OUTSIDE_COVERED_RANGE"}
        if not book.bids or not book.asks:
            outside = "ask" if not book.asks else "bid"
            edge = Decimal(book.hi if outside == "ask" else book.lo)
            listed = self._band(book, edge)
            if listed is None:
                return {"status": GAP, "reason": "NO_COVERED_ROW"}
            self.partial += 1
            return {
                "status": OK,
                "bid": None,
                "ask": None,
                "outside_covered_range": outside,
                **listed,
            }
        best_bid, best_ask = max(book.bids), min(book.asks)
        if best_bid >= best_ask:
            return {"status": GAP, "reason": "CROSSED_BOOK"}
        mid = Decimal(best_bid + best_ask) / 2
        listed = self._band(book, mid, track=True)
        if listed is None:
            return {"status": GAP, "reason": "NO_COVERED_ROW"}
        return {
            "status": OK,
            "bid": _price(best_bid),
            "ask": _price(best_ask),
            **listed,
        }

    def _band(
        self, book: Replay, centre: Decimal, track: bool = False
    ) -> dict[str, Any] | None:
        """Rows wholly inside both ±BOOK_BAND of ``centre`` and [lo, hi]."""
        low_exact, high_exact = centre * (1 - BOOK_BAND), centre * (1 + BOOK_BAND)
        low, high = int(low_exact), int(high_exact)
        first = max(low - low % self.row, book.lo + (-book.lo) % self.row)
        last = min(high - high % self.row, book.hi - book.hi % self.row - self.row)
        if last < first:
            return None
        rows: dict[int, list[Decimal]] = {}
        for side, index in ((book.bids, 0), (book.asks, 1)):
            for price, quantity in side.items():
                if first <= price < last + self.row:
                    row = price - price % self.row
                    cell = rows.setdefault(row, [Decimal(0), Decimal(0)])
                    cell[index] += Decimal(quantity)
        if track:
            # The share of the ±band actually listed, clipped to the band
            # (row rounding no longer pushes it above 1).
            covered = min(high_exact, Decimal(last + self.row)) - max(
                low_exact, Decimal(first)
            )
            self.coverage.append(max(Decimal(0), covered) / (high_exact - low_exact))
        return {
            "lo": _price(first),
            "hi": _price(last + self.row),
            "rows": [
                [_price(r), _amount(c[0]), _amount(c[1])]
                for r, c in sorted(rows.items())
            ],
        }

    # input ------------------------------------------------------------------

    def depth(self, event: Depth) -> None:
        current = self.current
        if current is not None and current.live:
            if current.continuous(event):
                self._emit_until(event.time, None)
            else:
                self._emit_until(event.time, "SEQUENCE_BREAK")
            current.feed(event)
            if current.failed is not None:
                self.current = None
        else:
            self._emit_until(event.time, "BOOK_NOT_SYNCED")
            if current is not None:
                current.feed(event)
                if current.failed is not None:
                    self.current = None
        self.recent.append(event)
        pending = self.pending
        if pending is not None:
            pending.feed(event)
            self._settle_pending()

    def snapshot(self, data: dict[str, Any]) -> None:
        candidate = Replay(self.market, data)
        for event in self.recent:
            candidate.feed(event)
            if candidate.failed is not None:
                return
        self.resyncs += 1
        if self.current is None or not self.current.live:
            self.current = candidate
            self.pending = None
        else:
            self.pending = candidate
            self._settle_pending()

    def _settle_pending(self) -> None:
        pending, current = self.pending, self.current
        if pending is None:
            return
        if pending.failed is not None:
            self.pending = None
        elif current is None or not current.live:
            if pending.live:
                self.current, self.pending = pending, None
        elif pending.live and pending.seq.last_u == current.seq.last_u:
            self.current, self.pending = pending, None  # refreshed coverage

    def finish(self) -> None:
        self._emit_until(self.start + DAY_MS, "NO_LATER_EVENT")


# ---- the day build ---------------------------------------------------------------


def _records(path: Path) -> Iterator[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if "@markPrice" in line or "@forceOrder" in line:
                continue
            try:
                yield json.loads(line)
            except ValueError:
                continue  # the recorder already logged UNPARSEABLE_MESSAGE


def _verified(
    root: Path, entries: list[dict[str, Any]], required: bool
) -> list[dict[str, Any]]:
    usable = []
    for entry in entries:
        path = root / entry["file"]
        if path.exists() and _file_sha256(path) == entry["sha256"]:
            usable.append(entry)
        elif required:
            state = "is missing" if not path.exists() else "does not match its sha256"
            raise SummaryError(f"Raw file {entry['file']} {state}.")
    return usable


def _forced_slots(
    gaps: list[dict[str, Any]],
    market: str,
    symbol: str,
    start: int,
    size: int,
    kind: str,
) -> dict[int, str]:
    slots: dict[int, str] = {}
    for entry in gaps:
        if entry.get("market") != market:
            continue
        conn, gap_symbol = entry.get("conn"), entry.get("symbol")
        if kind == "trade":
            applies = conn == TRADE_CONN[market]
        else:
            applies = gap_symbol in (None, symbol) and (
                conn == DEPTH_CONN[market] or (conn is None and gap_symbol == symbol)
            )
        if applies:
            index = (_iso_ms(entry["recorded_at"]) - start) // size
            slots.setdefault(
                index, f"RECORDER_{str(entry.get('kind', 'GAP')).split()[0]}"
            )
    return slots


def build_day(root: Path, day: str, commit: str) -> dict[str, Any]:
    """Build and write ``summaries/<day>/``; return its manifest."""
    if not COMMIT.fullmatch(commit):
        raise SummaryError("The code commit is not a full 40-hex git SHA.")
    target = root / "summaries" / day
    if target.exists() and not outdated_summary(target):
        raise SummaryError(f"Summaries for {day} already exist.")
    entries = manifest_entries(root, day)
    if not entries:
        raise SummaryError(f"No closed raw file is listed for {day}.")
    when = date.fromisoformat(day)
    before = [
        e
        for e in manifest_entries(root, (when - timedelta(days=1)).isoformat())
        if _order(e)[0].endswith("T23")
    ]
    after = [
        e
        for e in manifest_entries(root, (when + timedelta(days=1)).isoformat())
        if _order(e)[0].endswith("T00")
    ]
    day_files = _verified(root, entries, required=True)
    warm = _verified(root, before, required=False)
    tail = _verified(root, after, required=False)
    gaps = recorder_gaps(root, day)
    start = _day_start(day)
    work = root / "summaries" / f".{day}.building"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    outputs: list[dict[str, Any]] = []
    try:
        for market in MARKETS:
            files = [
                *_market_entries(warm, market),
                *_market_entries(day_files, market),
                *_market_entries(tail, market),
            ]
            outputs.extend(_build_market(root, work, market, files, gaps, start, day))
        manifest = {
            "schema": SCHEMA,
            "label": LABEL,
            "day": day,
            "code_commit": commit,
            "parameters": {
                "footprint_row": {s: str(v) for s, v in FOOTPRINT_ROW.items()},
                "book_row": {s: str(v) for s, v in BOOK_ROW.items()},
                "book_band_fraction": str(BOOK_BAND),
                "book_interval_ms": BOOK_INTERVAL_MS,
            },
            "raw_files": [_raw(e) for e in sorted(day_files, key=lambda e: e["file"])],
            "context_files": [
                _raw(e) for e in sorted([*warm, *tail], key=lambda e: e["file"])
            ],
            "recorder_gaps": gaps,
            "files": outputs,
        }
        (work / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", "utf-8"
        )
        if target.exists():
            # An older-schema summary (#706): replaced only by a complete new
            # build; derived data, the raw files are untouched.
            retired = root / "summaries" / f".{day}.retired"
            shutil.rmtree(retired, ignore_errors=True)
            os.replace(target, retired)
            os.replace(work, target)
            shutil.rmtree(retired, ignore_errors=True)
        else:
            os.replace(work, target)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    return manifest


def _raw(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: entry[k] for k in ("file", "sha256", "bytes", "records")}


def _build_market(
    root: Path,
    work: Path,
    market: str,
    files: list[dict[str, Any]],
    gaps: list[dict[str, Any]],
    start: int,
    day: str,
) -> list[dict[str, Any]]:
    names = {s: f"{market}-{s}" for s in SYMBOLS}
    handles = {
        s: gzip.GzipFile(work / f"{names[s]}-book.jsonl.gz", "wb", 6, mtime=0)
        for s in SYMBOLS
    }
    try:
        footprints = {s: Footprint(s, start) for s in SYMBOLS}
        books = {
            s: Book(
                market,
                s,
                start,
                _forced_slots(gaps, market, s, start, BOOK_INTERVAL_MS, "depth"),
                handles[s],
            )
            for s in SYMBOLS
        }
        for s in SYMBOLS:
            for minute, reason in _forced_slots(
                gaps, market, s, start, MINUTE_MS, "trade"
            ).items():
                footprints[s].mark(minute, minute, reason)
        for entry in files:
            for record in _records(root / entry["file"]):
                _dispatch(record, footprints, books)
        for s in SYMBOLS:
            books[s].finish()
            footprints[s].finish()
    finally:
        for handle in handles.values():
            handle.close()
    outputs = []
    for s in SYMBOLS:
        path = work / f"{names[s]}-footprint.jsonl.gz"
        with gzip.GzipFile(path, "wb", 6, mtime=0) as handle:
            for line in footprints[s].lines():
                handle.write((json.dumps(line, separators=(",", ":")) + "\n").encode())
        statuses = footprints[s].status
        outputs.append(
            _output(
                work,
                path,
                market,
                s,
                "footprint",
                {
                    "minutes_ok": sum(1 for r in statuses if r is None),
                    "minutes_gap": sum(1 for r in statuses if r is not None),
                    "trade_id_breaks": footprints[s].id_breaks,
                },
            )
        )
        book = books[s]
        cover = sorted(book.coverage)
        outputs.append(
            _output(
                work,
                work / f"{names[s]}-book.jsonl.gz",
                market,
                s,
                "book",
                {
                    "snapshots_ok": book.ok,
                    "snapshots_partial": book.partial,  # within ok (#706)
                    "snapshots_gap": book.gaps,
                    "rest_snapshots_applied": book.resyncs,
                    "median_band_covered_fraction": (
                        str(cover[len(cover) // 2].quantize(Decimal("0.0001")))
                        if cover
                        else None
                    ),
                },
            )
        )
    return outputs


def _output(
    work: Path, path: Path, market: str, symbol: str, kind: str, counts: dict[str, Any]
) -> dict[str, Any]:
    return {
        "file": path.name,
        "sha256": _file_sha256(path),
        "bytes": path.stat().st_size,
        "market": market,
        "symbol": symbol,
        "kind": kind,
        **counts,
    }


def _dispatch(
    record: dict[str, Any], footprints: dict[str, Footprint], books: dict[str, Book]
) -> None:
    message = record.get("msg")
    if not isinstance(message, dict):
        return
    data = message.get("data")
    if not isinstance(data, dict):
        return
    stream = str(message.get("stream", ""))
    if record.get("conn") == "rest-snapshot":
        symbol = stream.split("@")[0].upper()
        if symbol in books and "lastUpdateId" in data:
            books[symbol].snapshot(data)
        return
    kind, symbol = data.get("e"), str(data.get("s", ""))
    if kind == "aggTrade" and symbol in footprints:
        footprints[symbol].trade(data)
    elif kind == "depthUpdate" and symbol in books:
        try:
            event = Depth(
                int(data["U"]),
                int(data["u"]),
                int(data["pu"]) if "pu" in data else None,
                int(data["E"]),
                data.get("b") or [],
                data.get("a") or [],
            )
        except (KeyError, TypeError, ValueError):
            return  # MALFORMED_DEPTH_EVENT: the next event fails the sequence check
        books[symbol].depth(event)


# ---- verification (used by retention and later by the pull) -----------------------


SUMMARY_FILE = re.compile(r"^(spot|usdm)-[A-Z0-9]+-(footprint|book)\.jsonl\.gz$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def read_verified_manifest(
    folder: Path, day: str
) -> tuple[dict[str, Any] | None, str | None]:
    """The day folder's manifest when every summary file matches its sha256
    (on the server or after a pull); otherwise ``(None, reason)``."""
    path = folder / "manifest.json"
    if not path.exists():
        return None, "NO_SUMMARY"
    try:
        manifest = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None, "SUMMARY_MANIFEST_UNREADABLE"
    if not isinstance(manifest, dict):
        return None, "SUMMARY_MANIFEST_UNREADABLE"
    if manifest.get("schema") != SCHEMA or manifest.get("day") != day:
        return None, "SUMMARY_MANIFEST_MISMATCH"
    expected = len(MARKETS) * len(SYMBOLS) * 2
    files = manifest.get("files") or []
    if len(files) != expected:
        return None, "SUMMARY_INCOMPLETE"
    for item in files:
        name = str(item.get("file"))
        if not SUMMARY_FILE.fullmatch(name):
            return None, f"SUMMARY_FILE_NAME_UNEXPECTED {name}"
        target = folder / name
        if not target.exists():
            return None, f"SUMMARY_FILE_MISSING {name}"
        if _file_sha256(target) != item.get("sha256"):
            return None, f"SUMMARY_FILE_SHA256_MISMATCH {name}"
    return manifest, None


def verify_day(root: Path, day: str) -> str | None:
    """None when ``summaries/<day>`` is complete and matches its manifest and
    the day's current raw manifest; otherwise the reason."""
    manifest, reason = read_verified_manifest(root / "summaries" / day, day)
    if manifest is None:
        return reason
    raw_now = {(e["file"], e["sha256"]) for e in manifest_entries(root, day)}
    raw_read = {(e["file"], e["sha256"]) for e in manifest.get("raw_files") or []}
    if raw_now != raw_read:
        return "RAW_MANIFEST_CHANGED_SINCE_SUMMARY"
    return None


def buildable_days(root: Path, now: datetime) -> list[str]:
    """Recorded days whose next UTC hour 00 file should be closed and that have
    no summary, or one under an older schema (rebuilt from the raw files)."""
    days = sorted(p.stem for p in (root / "manifests").glob("*.jsonl"))
    ready = []
    for day in days:
        closes = datetime.fromisoformat(day).replace(tzinfo=UTC) + timedelta(
            hours=25, minutes=15
        )
        target = root / "summaries" / day
        if now >= closes and (not target.exists() or outdated_summary(target)):
            ready.append(day)
    return ready


def outdated_summary(folder: Path) -> bool:
    """True for a summary folder written under an older schema (#706)."""
    try:
        manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
    except (OSError, ValueError):
        return False  # incomplete or unreadable: left for the owner, never replaced
    return isinstance(manifest, dict) and manifest.get("schema") != SCHEMA
