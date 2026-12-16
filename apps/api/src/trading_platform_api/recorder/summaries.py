"""Per-day recorder summaries built from the raw files (#699, part 1).

For each market (spot, usdm), symbol (BTCUSDT, ETHUSDT) and UTC day, two
compressed JSON-lines files are written under ``summaries/<day>/``:

- ``<market>-<SYMBOL>-footprint.jsonl.gz``: one line per minute (1440). Each
  line has buy-aggressor and sell-aggressor base volume and trade count per
  price row (BTC 1 USDT, ETH 0.1 USDT), from aggregate trades.
- ``<market>-<SYMBOL>-book.jsonl.gz``: one line per 5 s (17280). Each line has
  the bid and ask size per row (BTC 5 USDT, ETH 0.5 USDT) within ±0.5 % of mid,
  from a book rebuilt with the live recorder's sequence rules
  (:class:`DepthSequencer`).

Every other symbol's rows are per day (``owner-answer:orderflow-a-build-rows``
item 3): footprint = the largest 1, 2 or 5 x 10^k <= 0.02 % of the previous
UTC day's close in the same market, book = 5 x footprint. The close is the
price of the last aggregate trade (highest id) the recorder recorded on the
previous day, read from that day's summary manifest (``closes``) or, when
that has none, from its verified raw files. With no close the symbol's
footprint and book are GAP all day (``NO_PREVIOUS_CLOSE``). Each day's
manifest records the rows used and their previous close under ``rows``.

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

Schema v3 (owner-answer:recorder-fields 2) adds, for the perpetual market only:

- ``usdm-<SYMBOL>-liquidations.jsonl.gz``: one line per minute (1440). Each
  line has, per side (``long_liquidated`` = forced SELL, ``short_liquidated``
  = forced BUY), the count, total base size (filled quantity ``z``), total
  quote value (``z`` x average price ``ap``) and the largest single order
  (size and price), from the recorded ``@forceOrder`` messages; an order with
  ``z`` = 0 is skipped. A minute with none is an explicit zero row only when
  the perpetual market connection was proven connected for the whole minute
  (``markPrice@1s`` heartbeats no more than 5 s apart across it and no
  recorder gap on that connection); otherwise it is ``GAP``, so "no
  liquidations" is never confused with "not recorded". Binance pushes at most
  the latest liquidation per symbol per second, so the counts and sizes are a
  **lower bound** (``completeness: LOWER_BOUND_1_PER_SECOND``).

A v2 summary (no liquidation files) stays valid and readable. ``maintain``
adds the two liquidation files to a v2 day while its raw files exist
(:func:`add_liquidations`); nothing else is rebuilt.

``summaries/<day>/manifest.json`` lists each output file with its sha256,
the raw files read with their sha256 from the recorder manifests, every
recorder gap of the day, the parameters and the code commit. The day folder
appears only when the whole build succeeded; a raw file whose sha256 does not
match its manifest stops the build. Recorded data is not evidence.
"""

from __future__ import annotations

import bisect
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

from trading_platform_api.recorder.sequencer import (
    LIVE,
    DepthSequencer,
)
from trading_platform_api.recorder.symbols import (
    DEFAULT,
    FIXED_ROWS,
    Rows,
    configured,
    day_rows,
)

SCHEMA_V2 = "of5-recorder-summary-v2"  # v2: OUTSIDE_COVERED_RANGE sides (#706)
SCHEMA = "of5-recorder-summary-v3"  # v3: + usdm liquidations (recorder-fields 2)
LIQUIDATION_MARKET = "usdm"
COMPLETENESS = "LOWER_BOUND_1_PER_SECOND"
HEARTBEAT_MAX_GAP_MS = 5_000  # markPrice@1s: a longer silence is not "connected"
LABEL = "recorded (OF5) — not evidence"
MARKETS = ("spot", "usdm")
SCALE = 10**8  # prices are held as integer ticks of 1e-8
# BTCUSDT/ETHUSDT rows (fixed); every other symbol's rows are per day
# (symbols.day_rows), recorded in the day's manifest. Kept for older callers.
FOOTPRINT_ROW = {"BTCUSDT": Decimal("1"), "ETHUSDT": Decimal("0.1")}
BOOK_ROW = {"BTCUSDT": Decimal("5"), "ETHUSDT": Decimal("0.5")}
DEFAULT_SYMBOLS: dict[str, tuple[str, ...]] = {
    "spot": DEFAULT,
    "usdm": DEFAULT,
}  # every v2/early-v3 manifest
BOOK_BAND = Decimal("0.005")  # ±0.5 % of mid
BOOK_INTERVAL_MS = 5_000
MINUTE_MS = 60_000
DAY_MS = 86_400_000
RECENT_EVENTS = 600  # about 60 s of 100 ms diffs, replayed onto a new snapshot
TRADE_CONN = {"spot": "spot", "usdm": "usdm-market"}  # also forceOrder, markPrice
DEPTH_CONN = {"spot": "spot", "usdm": "usdm-public"}
COMMIT = re.compile(r"[0-9a-f]{40}")
FILE_NAME = re.compile(
    r"^(?P<market>[a-z]+)-(?P<hour>\d{8}T\d{2})-(?P<n>\d+)\.jsonl\.gz$"
)
OK = "OK"
GAP = "GAP"
NO_PREVIOUS_CLOSE = "NO_PREVIOUS_CLOSE"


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


RESTART_KINDS = ("STARTED", "STOPPED")


def recorder_gaps(root: Path, day: str) -> list[dict[str, Any]]:
    """The day's ``gaps.jsonl`` entries, and a ``STARTED`` entry recorded on a
    later day whose hole (``since``) reaches back into this one."""
    path = root / "gaps.jsonl"
    if not path.exists():
        return []
    gaps = []
    for line in path.read_text("utf-8").splitlines():
        if line:
            entry = json.loads(line)
            recorded = str(entry.get("recorded_at", ""))
            since = str(entry.get("since") or "")
            if recorded.startswith(day) or (
                since and since[:10] <= day < recorded[:10]
            ):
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
    rows: Rows | None = None  # the day's rows; None: fixed rows or none at all
    no_row: str = NO_PREVIOUS_CLOSE  # the GAP reason when there is no row
    close: tuple[int, str, int] | None = None  # the day's last trade (id, price, T)

    def __post_init__(self) -> None:
        rows = self.rows or day_rows(self.symbol, None)
        self.row = 0 if rows is None else int(rows.footprint * SCALE)
        if self.row <= 0:
            self.mark(0, 1439, self.no_row)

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
        self.close = (agg_id, str(data["p"]), moment)
        if self.row <= 0:
            return  # no row today: every minute is already GAP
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


# ---- liquidations (schema v3, usdm only) ---------------------------------------

SIDES = {"SELL": "long_liquidated", "BUY": "short_liquidated"}


@dataclass
class Liquidations:
    symbol: str
    start: int
    heartbeats: list[int] = field(default_factory=list)
    sides: dict[int, dict[str, list[Any]]] = field(default_factory=dict)
    forced: dict[int, str] = field(default_factory=dict)
    orders: int = 0
    skipped_zero_fill: int = 0
    statuses: dict[str, int] = field(default_factory=dict)
    status: list[str | None] = field(default_factory=list)

    def heartbeat(self, data: dict[str, Any]) -> None:
        self.heartbeats.append(int(data["E"]))

    def order(self, data: dict[str, Any]) -> None:
        order = data["o"]
        side = SIDES.get(str(order.get("S")))
        size = Decimal(str(order["z"]))
        if side is None:
            return
        if size == 0:
            self.skipped_zero_fill += 1
            return
        minute = (int(order["T"]) - self.start) // MINUTE_MS
        if not 0 <= minute < 1440:
            return
        price = Decimal(str(order["ap"]))
        key = str(order.get("X", ""))
        self.statuses[key] = self.statuses.get(key, 0) + 1
        self.orders += 1
        cell = self.sides.setdefault(minute, {}).setdefault(
            side, [0, Decimal(0), Decimal(0), Decimal(0), Decimal(0)]
        )
        cell[0] += 1
        cell[1] += size
        cell[2] += size * price
        if size > cell[3]:
            cell[3], cell[4] = size, price

    def finish(self) -> None:
        """Mark every minute not proven connected for the whole minute."""
        beats = sorted(set(self.heartbeats))
        self.status = [None] * 1440
        for minute in range(1440):
            if minute in self.forced:
                self.status[minute] = self.forced[minute]
                continue
            low = self.start + minute * MINUTE_MS
            high = low + MINUTE_MS
            # the last heartbeat at or before the minute's start, every one
            # inside it, and the first at or after its end
            i = bisect.bisect_right(beats, low) - 1
            j = bisect.bisect_left(beats, high)
            if i < 0 or j >= len(beats):
                self.status[minute] = "NO_HEARTBEAT_AROUND_MINUTE"
                continue
            chain = beats[i : j + 1]
            if (
                low - chain[0] > HEARTBEAT_MAX_GAP_MS
                or chain[-1] - high > HEARTBEAT_MAX_GAP_MS
                or any(
                    b - a > HEARTBEAT_MAX_GAP_MS
                    for a, b in zip(chain, chain[1:], strict=False)
                )
            ):
                self.status[minute] = "NOT_CONNECTED_WHOLE_MINUTE"

    def lines(self) -> Iterator[dict[str, Any]]:
        for minute in range(1440):
            line: dict[str, Any] = {"t": self.start + minute * MINUTE_MS}
            reason = self.status[minute]
            if reason is not None:
                line.update(status=GAP, reason=reason)
            else:
                found = self.sides.get(minute, {})
                line["status"] = OK
                for side in SIDES.values():
                    cell = found.get(side)
                    line[side] = (
                        {"count": 0, "base": "0", "quote": "0", "largest": None}
                        if cell is None
                        else {
                            "count": cell[0],
                            "base": _amount(cell[1]),
                            "quote": _amount(cell[2]),
                            "largest": {
                                "size": _amount(cell[3]),
                                "price": _amount(cell[4]),
                            },
                        }
                    )
            yield line

    def counts(self) -> dict[str, Any]:
        in_gap = sum(
            c[0]
            for minute, found in self.sides.items()
            if self.status[minute] is not None
            for c in found.values()
        )
        return {
            "completeness": COMPLETENESS,
            "minutes_ok": sum(1 for r in self.status if r is None),
            "minutes_gap": sum(1 for r in self.status if r is not None),
            "orders": self.orders,
            "orders_in_gap_minutes": in_gap,
            "skipped_zero_fill": self.skipped_zero_fill,
            "order_statuses": dict(sorted(self.statuses.items())),
        }


def _liquidation_side(liquidations: dict[str, Liquidations]) -> Any:
    def handle(record: dict[str, Any]) -> None:
        message = record.get("msg")
        data = message.get("data") if isinstance(message, dict) else None
        if not isinstance(data, dict):
            return
        try:
            if data.get("e") == "markPriceUpdate":
                target = liquidations.get(str(data.get("s", "")))
                if target is not None:
                    target.heartbeat(data)
            elif data.get("e") == "forceOrder" and isinstance(data.get("o"), dict):
                target = liquidations.get(str(data["o"].get("s", "")))
                if target is not None:
                    target.order(data)
        except (KeyError, TypeError, ValueError, ArithmeticError):
            return  # malformed: never guessed; heartbeat loss shows as GAP

    return handle


def _write_liquidations(
    work: Path,
    liquidations: dict[str, Liquidations],
) -> list[dict[str, Any]]:
    outputs = []
    for symbol, item in liquidations.items():
        item.finish()
        path = work / f"{LIQUIDATION_MARKET}-{symbol}-liquidations.jsonl.gz"
        with gzip.GzipFile(path, "wb", 6, mtime=0) as handle:
            for line in item.lines():
                handle.write((json.dumps(line, separators=(",", ":")) + "\n").encode())
        outputs.append(
            _output(
                work, path, LIQUIDATION_MARKET, symbol, "liquidations", item.counts()
            )
        )
    return outputs


def _new_liquidations(
    gaps: list[dict[str, Any]], start: int, symbols: tuple[str, ...] = DEFAULT
) -> dict[str, Liquidations]:
    out = {}
    for symbol in symbols:
        item = Liquidations(symbol, start)
        item.forced = _forced_slots(
            gaps, LIQUIDATION_MARKET, symbol, start, MINUTE_MS, "trade"
        )
        out[symbol] = item
    return out


LIQUIDATION_PARAMETERS = {
    "liquidation_stream": "forceOrder (usdm-market connection)",
    "liquidation_completeness": COMPLETENESS,
    "liquidation_size": "filled quantity z; value z x average price ap; z = 0 skipped",
    "liquidation_heartbeat": "markPrice@1s, at most 5 s apart across the minute",
}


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
    rows: Rows | None = None  # the day's rows; None: fixed rows or none at all
    no_row: str = NO_PREVIOUS_CLOSE  # the GAP reason when there is no row

    def __post_init__(self) -> None:
        rows = self.rows or day_rows(self.symbol, None)
        self.row = 0 if rows is None else int(rows.book * SCALE)
        if self.row <= 0:
            self.gap_slots = dict.fromkeys(range(17280), self.no_row)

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


def _records(path: Path, side: Any = None) -> Iterator[dict[str, Any]]:
    """The trade and depth records; mark-price and liquidation lines go to
    ``side`` (schema v3) when given, else they are skipped."""
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if "@markPrice" in line or "@forceOrder" in line:
                if side is not None:
                    try:
                        side(json.loads(line))
                    except ValueError:
                        pass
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
    count = DAY_MS // size
    for entry in gaps:
        if entry.get("market") != market:
            continue
        conn, gap_symbol = entry.get("conn"), entry.get("symbol")
        restart = (str(entry.get("kind", "")).split() or [""])[0] in RESTART_KINDS
        if restart and conn is None and gap_symbol is None:
            # A restart stops every connection of the market: the whole hole
            # (since the previous run's last record) is GAP, never "fewer trades".
            end = (_iso_ms(entry["recorded_at"]) - start) // size
            since = entry.get("since")
            first = end if not since else (_iso_ms(str(since)) - start) // size
            reason = f"RECORDER_{str(entry['kind']).split()[0]}"
            for index in range(max(first, 0), min(end, count - 1) + 1):
                slots.setdefault(index, reason)
            continue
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


STALE_CLOSE_MS = 5 * MINUTE_MS  # a last trade before 23:55 UTC is noted


def _iso(moment: int) -> str:
    text = datetime.fromtimestamp(moment / 1000, UTC).isoformat(timespec="milliseconds")
    return text.replace("+00:00", "Z")


ROW_RULE = (
    "BTCUSDT/ETHUSDT fixed; other symbols per UTC day: footprint = largest "
    "1/2/5 x 10^k <= 0.02% of the previous day's close in the same market, "
    "book = 5 x footprint (owner-answer:orderflow-a-build-rows)"
)


def previous_closes(
    root: Path, day: str, market: str, symbols: tuple[str, ...]
) -> dict[str, dict[str, Any] | None]:
    """The previous UTC day's close per non-fixed symbol, from the recorder's
    own data: that day's summary manifest (``closes``) or, failing that, its
    raw files when every one of them verifies. None when neither has it."""
    need = [s for s in symbols if s not in FIXED_ROWS]
    if not need:
        return {}
    before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    found: dict[str, dict[str, Any] | None] = {}
    try:
        manifest = json.loads(
            (root / "summaries" / before / "manifest.json").read_text("utf-8")
        )
    except (OSError, ValueError):
        manifest = None
    if isinstance(manifest, dict) and manifest.get("day") == before:
        listed = (manifest.get("closes") or {}).get(market) or {}
        for s in need:
            if isinstance(listed.get(s), dict) and listed[s].get("close"):
                found[s] = {
                    "date": before,
                    "close": str(listed[s]["close"]),
                    "t": listed[s].get("t"),
                    "source": "summary manifest",
                }
    rest = [s for s in need if s not in found]
    if rest:
        found.update(_raw_closes(root, before, market, rest))
    return {s: found.get(s) for s in need}


def _raw_closes(
    root: Path, day: str, market: str, symbols: list[str]
) -> dict[str, dict[str, Any] | None]:
    entries = _market_entries(manifest_entries(root, day), market)
    usable = _verified(root, entries, required=False)
    if not entries or len(usable) != len(entries):
        return {}  # a missing or changed file could hold the last trade
    start = _day_start(day)
    last: dict[str, tuple[int, str, int]] = {}
    for entry in usable:
        with gzip.open(root / entry["file"], "rt", encoding="utf-8") as handle:
            for line in handle:
                if "@aggTrade" not in line:
                    continue
                try:
                    message = json.loads(line).get("msg") or {}
                    data = message.get("data") or {}
                    symbol, agg_id = str(data.get("s")), int(data["a"])
                    if data.get("e") != "aggTrade" or symbol not in symbols:
                        continue
                    if not start <= int(data["T"]) < start + DAY_MS:
                        continue
                    if symbol not in last or agg_id > last[symbol][0]:
                        last[symbol] = (agg_id, str(data["p"]), int(data["T"]))
                except (AttributeError, KeyError, TypeError, ValueError):
                    continue
    return {
        s: {"date": day, "close": _amount(Decimal(p)), "t": t, "source": "recorder raw"}
        for s, (_, p, t) in last.items()
    }


def day_row_entries(
    root: Path, day: str, market: str, symbols: tuple[str, ...]
) -> dict[str, dict[str, Any]]:
    """The rows each symbol uses on ``day`` in ``market``, with their source."""
    closes = previous_closes(root, day, market, symbols)
    entries: dict[str, dict[str, Any]] = {}
    for s in symbols:
        if s in FIXED_ROWS:
            footprint, book = FIXED_ROWS[s]
            entries[s] = {
                "footprint": _amount(footprint),
                "book": _amount(book),
                "rule": "FIXED",
            }
            continue
        close = closes.get(s)
        rows = day_rows(s, None if close is None else Decimal(close["close"]))
        entry: dict[str, Any] = {
            "rule": "PER_DAY_PREVIOUS_CLOSE",
            "previous_close": close,
        }
        moment = None if close is None else close.get("t")
        if isinstance(moment, int) and moment < _day_start(day) - STALE_CLOSE_MS:
            # The recording ended early on the previous day: the row still
            # follows this close, but it is visible (owner, #729 default 2).
            entry |= {
                "close_source_note": "LAST_RECORDED_TRADE_STALE",
                "last_trade_at": _iso(moment),
            }
        if rows is None or (rows.footprint * SCALE) % 1 != 0:
            reason = NO_PREVIOUS_CLOSE if rows is None else "ROW_BELOW_PRICE_SCALE"
            entry |= {"footprint": None, "book": None, "reason": reason}
        else:
            entry |= {"footprint": _amount(rows.footprint), "book": _amount(rows.book)}
        entries[s] = entry
    return entries


def _entry_rows(entry: dict[str, Any]) -> Rows | None:
    if entry.get("footprint") is None:
        return None
    return Rows(Decimal(entry["footprint"]), Decimal(entry["book"]))


def build_day(
    root: Path,
    day: str,
    commit: str,
    symbols: dict[str, tuple[str, ...]] | None = None,
) -> dict[str, Any]:
    """Build and write ``summaries/<day>/``; return its manifest. ``symbols``
    per market default to the recorder setting (``RECORDER_SYMBOLS`` /
    ``RECORDER_SPOT_SYMBOLS``)."""
    chosen = symbols or configured()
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
    chosen = _switch_day_spot(root, day, chosen, entries)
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
    rows = {m: day_row_entries(root, day, m, chosen[m]) for m in MARKETS}
    closes: dict[str, dict[str, Any]] = {m: {} for m in MARKETS}
    try:
        for market in MARKETS:
            files = [
                *_market_entries(warm, market),
                *_market_entries(day_files, market),
                *_market_entries(tail, market),
            ]
            outputs.extend(
                _build_market(
                    root,
                    work,
                    market,
                    files,
                    gaps,
                    start,
                    day,
                    chosen[market],
                    rows[market],
                    closes[market],
                )
            )
        manifest = {
            "schema": SCHEMA,
            "label": LABEL,
            "day": day,
            "code_commit": commit,
            "liquidations_code_commit": commit,
            "symbols": {m: list(chosen[m]) for m in MARKETS},
            "rows": rows,
            "closes": closes,
            "parameters": {
                "footprint_row": {
                    s: str(FIXED_ROWS[s][0])
                    for s in sorted({*chosen["spot"], *chosen["usdm"]} & {*FIXED_ROWS})
                },
                "book_row": {
                    s: str(FIXED_ROWS[s][1])
                    for s in sorted({*chosen["spot"], *chosen["usdm"]} & {*FIXED_ROWS})
                },
                "row_rule": ROW_RULE,
                "book_band_fraction": str(BOOK_BAND),
                "book_interval_ms": BOOK_INTERVAL_MS,
                **LIQUIDATION_PARAMETERS,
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


def _switch_day_spot(
    root: Path,
    day: str,
    chosen: dict[str, tuple[str, ...]],
    entries: list[dict[str, Any]],
) -> dict[str, tuple[str, ...]]:
    """Spot set to ``none`` (owner-answer:orderflow-hybrid-r1 1d) while the
    day still has raw Spot files (the day Spot stopped): summarise them with
    the previous day's summarised Spot symbols, so the switch never drops
    recorded Spot data; with no such summary, refuse (raw files are kept)."""
    if chosen["spot"] or not _market_entries(entries, "spot"):
        return chosen
    previous = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    manifest, _reason = read_verified_manifest(root / "summaries" / previous, previous)
    spot = () if manifest is None else manifest_symbols(manifest)["spot"]
    if not spot:
        raise SummaryError(
            f"{day} has raw Spot files but Spot is set to none and {previous} has"
            " no summarised Spot symbols; build it with RECORDER_SPOT_SYMBOLS set"
            " to the symbols Spot recorded that day. Nothing was built."
        )
    return {**chosen, "spot": spot}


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
    symbols: tuple[str, ...] = DEFAULT,
    row_entries: dict[str, dict[str, Any]] | None = None,
    closes: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """``row_entries``: the day's rows per symbol (:func:`day_row_entries`);
    without them the fixed rows (BTCUSDT/ETHUSDT) are used."""
    names = {s: f"{market}-{s}" for s in symbols}
    entries = row_entries or {}
    rows = {s: _entry_rows(e) for s, e in entries.items()}
    no_row = {s: str(e.get("reason") or NO_PREVIOUS_CLOSE) for s, e in entries.items()}
    handles = {
        s: gzip.GzipFile(work / f"{names[s]}-book.jsonl.gz", "wb", 6, mtime=0)
        for s in symbols
    }
    try:
        footprints = {
            s: Footprint(
                s, start, rows=rows.get(s), no_row=no_row.get(s, NO_PREVIOUS_CLOSE)
            )
            for s in symbols
        }
        books = {
            s: Book(
                market,
                s,
                start,
                _forced_slots(gaps, market, s, start, BOOK_INTERVAL_MS, "depth"),
                handles[s],
                rows=rows.get(s),
                no_row=no_row.get(s, NO_PREVIOUS_CLOSE),
            )
            for s in symbols
        }
        for s in symbols:
            for minute, reason in _forced_slots(
                gaps, market, s, start, MINUTE_MS, "trade"
            ).items():
                footprints[s].mark(minute, minute, reason)
        liquidations = (
            _new_liquidations(gaps, start, symbols)
            if market == LIQUIDATION_MARKET
            else None
        )
        side = None if liquidations is None else _liquidation_side(liquidations)
        for entry in files:
            for record in _records(root / entry["file"], side):
                _dispatch(record, footprints, books)
        for s in symbols:
            books[s].finish()
            footprints[s].finish()
            last = footprints[s].close
            if closes is not None and last is not None:
                closes[s] = {
                    "close": _amount(Decimal(last[1])),
                    "agg_id": last[0],
                    "t": last[2],
                }
    finally:
        for handle in handles.values():
            handle.close()
    outputs = []
    for s in symbols:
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
    if liquidations is not None:
        outputs.extend(_write_liquidations(work, liquidations))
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


SUMMARY_FILE = re.compile(
    r"^((spot|usdm)-[A-Z0-9]+-(footprint|book)|usdm-[A-Z0-9]+-liquidations)\.jsonl\.gz$"
)
# Accepted schemas and their file counts: v2 summaries stay valid (no rebuild).
ACCEPTED_SCHEMAS = (SCHEMA_V2, SCHEMA)


def manifest_symbols(manifest: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    """The symbols a summary covers: listed in v3 builds with the recorder
    setting (item (d)); BTCUSDT and ETHUSDT on both markets otherwise."""
    listed = manifest.get("symbols")
    if not isinstance(listed, dict):
        return DEFAULT_SYMBOLS
    return {m: tuple(str(s) for s in listed.get(m) or ()) for m in MARKETS}


def expected_files(manifest: dict[str, Any]) -> set[str]:
    chosen = manifest_symbols(manifest)
    names = {
        f"{m}-{s}-{kind}.jsonl.gz"
        for m in MARKETS
        for s in chosen[m]
        for kind in ("footprint", "book")
    }
    if manifest.get("schema") == SCHEMA:
        names |= {
            f"{LIQUIDATION_MARKET}-{s}-liquidations.jsonl.gz"
            for s in chosen[LIQUIDATION_MARKET]
        }
    return names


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
    if manifest.get("schema") not in ACCEPTED_SCHEMAS or manifest.get("day") != day:
        return None, "SUMMARY_MANIFEST_MISMATCH"
    files = manifest.get("files") or []
    expected = expected_files(manifest)
    if len(files) != len(expected) or {str(i.get("file")) for i in files} != expected:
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
    """True for a summary folder written under a retired schema (v1, #706).
    v2 is not outdated: it gains liquidation files instead (add_liquidations)."""
    try:
        manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
    except (OSError, ValueError):
        return False  # incomplete or unreadable: left for the owner, never replaced
    return isinstance(manifest, dict) and manifest.get("schema") not in ACCEPTED_SCHEMAS


def lacks_liquidations(root: Path, day: str) -> bool:
    """A verified v2 summary (no liquidation files) whose raw day is still here."""
    manifest, reason = read_verified_manifest(root / "summaries" / day, day)
    if reason is not None or manifest is None or manifest.get("schema") != SCHEMA_V2:
        return False
    # Recorder manifests are kept after retention: require the raw files
    # themselves, so a v2 day whose raw is gone simply stays v2.
    raw = [
        e
        for e in manifest_entries(root, day)
        if e["file"].split("/")[1] == LIQUIDATION_MARKET
    ]
    return bool(raw) and all((root / e["file"]).is_file() for e in raw)


def liquidation_days(root: Path) -> list[str]:
    folder = root / "summaries"
    if not folder.is_dir():
        return []
    return sorted(
        p.name
        for p in folder.iterdir()
        if p.is_dir() and DAY.fullmatch(p.name) and lacks_liquidations(root, p.name)
    )


def add_liquidations(root: Path, day: str, commit: str) -> dict[str, Any]:
    """Add the two liquidation files to a v2 day from its raw files and make
    the manifest v3. The eight v2 files stay byte-identical; nothing else is
    rebuilt. The manifest is replaced atomically, last."""
    if not COMMIT.fullmatch(commit):
        raise SummaryError("The code commit is not a full 40-hex git SHA.")
    folder = root / "summaries" / day
    if verify_day(root, day) is not None or not lacks_liquidations(root, day):
        raise SummaryError(f"{day}: not a verified v2 summary with its raw day here.")
    manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
    when = date.fromisoformat(day)
    entries = _market_entries(manifest_entries(root, day), LIQUIDATION_MARKET)
    before = [
        e
        for e in _market_entries(
            manifest_entries(root, (when - timedelta(days=1)).isoformat()),
            LIQUIDATION_MARKET,
        )
        if _order(e)[0].endswith("T23")
    ]
    after = [
        e
        for e in _market_entries(
            manifest_entries(root, (when + timedelta(days=1)).isoformat()),
            LIQUIDATION_MARKET,
        )
        if _order(e)[0].endswith("T00")
    ]
    files = [
        *_verified(root, before, required=False),
        *_verified(root, entries, required=True),
        *_verified(root, after, required=False),
    ]
    start = _day_start(day)
    liquidations = _new_liquidations(
        recorder_gaps(root, day), start, manifest_symbols(manifest)[LIQUIDATION_MARKET]
    )
    side = _liquidation_side(liquidations)
    for entry in files:
        with gzip.open(root / entry["file"], "rt", encoding="utf-8") as handle:
            for line in handle:  # only mark-price and liquidation lines are parsed
                if "@markPrice" in line or "@forceOrder" in line:
                    try:
                        side(json.loads(line))
                    except ValueError:
                        continue
    work = root / "summaries" / f".{day}.liquidations"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        outputs = _write_liquidations(work, liquidations)
        for item in outputs:
            os.replace(work / item["file"], folder / item["file"])
        upgraded = {
            **manifest,
            "schema": SCHEMA,
            "liquidations_code_commit": commit,
            "parameters": {**manifest.get("parameters", {}), **LIQUIDATION_PARAMETERS},
            "files": [*manifest["files"], *outputs],
        }
        temporary = work / "manifest.json"
        temporary.write_text(
            json.dumps(upgraded, indent=2, sort_keys=True) + "\n", "utf-8"
        )
        os.replace(temporary, folder / "manifest.json")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return upgraded
