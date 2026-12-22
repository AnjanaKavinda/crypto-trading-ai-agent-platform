"""futures-orderflow-full-v1 step 0: one coin and UTC day at a time.

Three jobs, each ending in one small result file (counts only) in the data
directory:

- ``A``: source A's integrity (section 11 a), and on sample days aggTrades
  against the 1m klines (b);
- ``B``: source B's integrity (a), and on sample days its trades against Binance
  (b) and its book bands against ``bookDepth`` (c);
- ``D``: source B's book against our own OF5 recorder (d), read-only.

A raw file is deleted as soon as it has been read. No return, score, signal or
outcome is computed.
"""

from __future__ import annotations

import heapq
import shutil
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.recorder import summaries
from trading_platform_api.recorder.archive import archived_days
from trading_platform_api.research import orderflow0_rules as rules
from trading_platform_api.research.orderflow0_book import (
    BOOK_COLUMNS,
    DAY_MS,
    HOUR_MS,
    SECONDS,
    Levels,
    Rebuilder,
    is_checkpoint,
    messages,
    read_table,
    unique_rows,
)
from trading_platform_api.research.orderflow0_rules import (
    Histogram,
    Step0Error,
    T,
    difference,
    scaled,
    share,
    within,
)
from trading_platform_api.research.orderflow0_sources import (
    FLOOR_BYTES,
    Downloaded,
    Http,
    Vendor,
    append_manifest,
    check_space,
    fetch_archive,
    write_json,
    zip_rows,
)

MINUTES = 1440
MINUTE_MS = 60_000
BANDS = (1, 2, 3, 4, 5)
SIDES = ("bid", "ask")
TRADE_COLUMNS = (
    "received_time",
    "event_time",
    "symbol",
    "trade_id",
    "price",
    "quantity",
    "trade_time",
    "is_buyer_maker",
    "order_type",
)


def day_start_ms(day: date) -> int:
    start = datetime(day.year, day.month, day.day, tzinfo=UTC)
    return int(start.timestamp()) * 1000


# ---- Binance files ------------------------------------------------------------------


@dataclass
class Depth:
    """One ``bookDepth`` day: sizes per band, and the sanity counts."""

    at: dict[int, dict[int, int]] = field(default_factory=dict)  # second -> band
    snapshots: int = 0
    sane: int = 0
    cumulative: int = 0
    backward: bool = False
    rows: int = 0
    spacing: dict[int, int] = field(default_factory=dict)
    # Clarification 1b: per snapshot, second and band -> (size, notional)
    prices: list[tuple[int, dict[int, tuple[int, int]]]] = field(default_factory=list)
    # the 0.2 % band, where present: second and sign -> (size, notional)
    near: list[tuple[int, dict[int, tuple[int, int]]]] = field(default_factory=list)


def read_depth(path: Path, day: date) -> Depth:
    """Rows ``timestamp, percentage, depth, notional``; ``depth`` is the size."""
    result = Depth()
    start = day_start_ms(day) // 1000
    stamp, bands = "", {}  # type: tuple[str, dict[int, int]]
    last: int | None = None
    notional: dict[int, int] = {}
    near: dict[int, tuple[int, int]] = {}
    near_band = rules.NEAR_BAND_TENTHS * 10**7

    def close() -> None:
        nonlocal last
        moment = datetime.fromisoformat(stamp).replace(tzinfo=UTC)
        second = int(moment.timestamp()) - start
        result.snapshots += 1
        result.prices.append((second, {b: (bands[b], notional[b]) for b in bands}))
        if near:
            result.near.append((second, dict(near)))
        full = all(sign * band in bands for band in BANDS for sign in (-1, 1))
        outward = full and all(
            bands[sign * band] <= bands[sign * (band + 1)]
            for band in BANDS[:-1]
            for sign in (-1, 1)
        )
        result.cumulative += outward
        result.sane += outward and all(size > 0 for size in bands.values())
        if last is not None:
            if second <= last:
                result.backward = True
            else:
                gap = second - last
                result.spacing[gap] = result.spacing.get(gap, 0) + 1
        last = second
        if full and 0 <= second < SECONDS:
            result.at[second] = dict(bands)

    for row in zip_rows(path, "timestamp"):
        if len(row) != 4:
            raise Step0Error(f"{path.name}: expected 4 columns, got {len(row)}")
        result.rows += 1
        if row[0] != stamp:
            if stamp:
                close()
            stamp, bands = row[0], {}
            notional.clear()
            near.clear()
        percentage, size = scaled(row[1]), scaled(row[2])
        if percentage % 10**8 == 0 and abs(percentage // 10**8) in BANDS:
            bands[percentage // 10**8] = size  # other bands (0.2 %) are not used
            notional[percentage // 10**8] = scaled(row[3])
        elif abs(percentage) == near_band:  # information only
            near[1 if percentage > 0 else -1] = (size, scaled(row[3]))
    if stamp:
        close()
    return result


@dataclass
class Minutes:
    """Per minute: buy and sell size, trade count, lowest and highest price."""

    buy: list[int] = field(default_factory=lambda: [0] * MINUTES)
    sell: list[int] = field(default_factory=lambda: [0] * MINUTES)
    count: list[int] = field(default_factory=lambda: [0] * MINUTES)
    low: list[int | None] = field(default_factory=lambda: [None] * MINUTES)
    high: list[int | None] = field(default_factory=lambda: [None] * MINUTES)
    outside_day: int = 0

    def add(self, offset_ms: int, price: int, size: int, seller: bool) -> None:
        if not 0 <= offset_ms < DAY_MS:
            self.outside_day += 1
            return
        minute = offset_ms // MINUTE_MS
        (self.sell if seller else self.buy)[minute] += size
        self.count[minute] += 1
        low, high = self.low[minute], self.high[minute]
        self.low[minute] = price if low is None else min(low, price)
        self.high[minute] = price if high is None else max(high, price)


@dataclass
class Trades:
    minutes: Minutes = field(default_factory=Minutes)
    rows: int = 0
    backward: bool = False
    agg_ids: tuple[int, int] | None = None
    raw_ids: tuple[int, int] | None = None


def read_agg_trades(path: Path, day: date) -> Trades:
    result, start = Trades(), day_start_ms(day)
    previous: tuple[int, int] | None = None
    first_raw = last_raw = first_agg = 0
    for row in zip_rows(path, "agg_trade_id"):
        if len(row) != 7:
            raise Step0Error(f"{path.name}: expected 7 columns, got {len(row)}")
        agg, moment = int(row[0]), int(row[5])
        if previous is None:
            first_agg, first_raw = agg, int(row[3])
        elif agg <= previous[0] or moment < previous[1]:
            result.backward = True
        previous, last_raw = (agg, moment), int(row[4])
        result.rows += 1
        seller = row[6].strip().lower() == "true"  # the buyer was the maker
        result.minutes.add(moment - start, scaled(row[1]), scaled(row[2]), seller)
    if previous is not None:
        result.agg_ids = (first_agg, previous[0])
        result.raw_ids = (first_raw, last_raw)
    return result


@dataclass(frozen=True)
class Kline:
    low: int
    high: int
    volume: int
    taker_buy: int


@dataclass
class Klines:
    at: dict[int, Kline] = field(default_factory=dict)
    rows: int = 0
    backward: bool = False


def read_klines(path: Path, day: date) -> Klines:
    result, start = Klines(), day_start_ms(day)
    last = -1
    for row in zip_rows(path, "open_time"):
        if len(row) < 11:
            raise Step0Error(f"{path.name}: expected 12 columns, got {len(row)}")
        minute, odd = divmod(int(row[0]) - start, MINUTE_MS)
        if odd or not 0 <= minute < MINUTES:
            raise Step0Error(f"{path.name}: a minute outside the day")
        result.backward |= minute <= last
        last = minute
        result.rows += 1
        result.at[minute] = Kline(*(scaled(row[i]) for i in (3, 2, 5, 9)))
    return result


def price_inside(minutes: Minutes, klines: Klines) -> int:
    """Minutes whose every trade price is inside the kline's low to high."""
    inside = 0
    for minute in range(MINUTES):
        low, high = minutes.low[minute], minutes.high[minute]
        kline = klines.at.get(minute)
        inside += kline is not None and (
            low is None or high is None or (kline.low <= low and high <= kline.high)
        )
    return inside


def day_totals(trades: Trades, klines: Klines) -> dict[str, Any]:
    """Clarification 3, 2: the day's aggTrades volume against the summed 1m
    kline volume, and the same for taker-buy volume; both within 0.1 %."""
    m = trades.minutes
    agg_volume, agg_buy = sum(m.buy) + sum(m.sell), sum(m.buy)
    kline_volume = sum(kline.volume for kline in klines.at.values())
    kline_buy = sum(kline.taker_buy for kline in klines.at.values())
    return {
        "agg_volume": agg_volume,
        "kline_volume": kline_volume,
        "agg_taker_buy": agg_buy,
        "kline_taker_buy": kline_buy,
        "passes": rules.day_totals_agree(agg_volume, kline_volume, agg_buy, kline_buy),
    }


def step1_day_check(trades: Trades, klines: Klines, backward_files: int) -> list[str]:
    """Step 1's day validation for source A (Clarification 3, 1 and 2), to be
    run on every day of its windows before any outcome: the reasons the day is
    invalid, or none. A backward file makes the day invalid; so do day totals
    outside 0.1 %."""
    reasons = []
    if backward_files:
        reasons.append(rules.BACKWARD_DAY)
    if not day_totals(trades, klines)["passes"]:
        reasons.append(rules.DAY_TOTALS_DAY)
    return reasons


def agg_against_klines(trades: Trades, klines: Klines) -> dict[str, Any]:
    m, agree = trades.minutes, 0
    for minute in range(MINUTES):
        kline = klines.at.get(minute)
        agree += kline is not None and (
            within(
                m.buy[minute] + m.sell[minute], kline.volume, T["agg_kline_tolerance"]
            )
            and within(m.buy[minute], kline.taker_buy, T["agg_kline_tolerance"])
        )
    inside = price_inside(m, klines)
    return {
        "minutes": MINUTES,
        "volume_agrees": agree,
        "price_inside": inside,
        "passes": share(agree, MINUTES) >= T["agg_kline_minutes_min"]
        and share(inside, MINUTES) >= T["price_inside_kline_minutes_min"],
        # Clarification 3: the minute-level "passes" above is withdrawn (kept
        # as a count only); the day totals replace it.
        "day_totals": day_totals(trades, klines),
    }


# ---- source B ---------------------------------------------------------------------


@dataclass
class HourFiles:
    """The 24 hourly files of one type; one manifest line for the day."""

    kind: str
    files: list[Downloaded] = field(default_factory=list)

    @property
    def missing(self) -> int:
        return sum(f.path is None for f in self.files)


Count = dict[int, int]
# Clarification 1, 2a: a snapshot's farthest bid, farthest ask and twice its mid
Reach = tuple[int, int, int]


def _count(counts: Count, value: int) -> None:
    counts[value] = counts.get(value, 0) + 1


@dataclass
class BookDay:
    files: HourFiles
    rebuilder: Rebuilder
    rows: int = 0
    duplicates: int = 0
    backward_files: int = 0
    known_seconds: int = 0
    crossed_seconds: int = 0
    starts_known: bool = False
    layout: dict[str, str] = field(default_factory=dict)
    levels: dict[str, Count] = field(default_factory=dict)
    reach: dict[str, Count] = field(default_factory=dict)
    read_seconds: float = 0.0
    # Clarification 1: the latest snapshot's reach, its spread, and B2's seconds
    reach_now: Reach | None = None
    reach_mid: dict[str, Count] = field(default_factory=dict)
    b2_valid_seconds: int = 0

    def summary(self) -> dict[str, Any]:
        gaps: dict[str, int] = {}
        for gap in self.rebuilder.gaps:
            gaps[gap.cause] = gaps.get(gap.cause, 0) + 1
        reasons = []
        if self.files.missing:
            reasons.append("MISSING_FILE")
        if share(self.crossed_seconds, SECONDS) > T["crossed_seconds_max"]:
            reasons.append("CROSSED_BOOK")
        if share(self.duplicates, self.rows) > T["duplicate_rows_max"]:
            reasons.append("DUPLICATE_ROWS")
        return {
            "missing_files": self.files.missing,
            "rows": self.rows,
            "duplicate_rows": self.duplicates,
            "backward_files": self.backward_files,
            "known_seconds": self.known_seconds,
            "crossed_seconds": self.crossed_seconds,
            "starts_known": self.starts_known,
            "gaps": gaps,
            "stale_updates": self.rebuilder.stale,
            "layout": self.layout,
            "snapshot_levels": self.levels,
            "snapshot_reach": self.reach,
            "reach_mid": self.reach_mid,
            "b2_valid_seconds": self.b2_valid_seconds,
            "valid": not reasons,
            "reasons": reasons,
        }


OnSecond = Callable[[int, Levels | None, Levels | None], None]


def run_book(
    vendor: Vendor,
    tmp: Path,
    coin: str,
    day: date,
    on_second: OnSecond,
    on_reach: Callable[[Reach | None], None] | None = None,
) -> BookDay:
    """Download, rebuild and delete the day's 24 order-book files, in order."""
    start = day_start_ms(day)

    def second(index: int, bids: Levels | None, asks: Levels | None) -> None:
        if bids and asks:
            state.known_seconds += 1
            state.crossed_seconds += max(bids) >= min(asks)
            state.starts_known |= index <= 1
            state.b2_valid_seconds += b2_valid(state.reach_now)
        on_second(index, bids, asks)

    state = BookDay(HourFiles("orderbook"), Rebuilder(start, second))
    for hour in range(24):
        file = vendor.fetch(tmp, "orderbook", coin, day, hour)
        state.files.files.append(file)
        if file.path is None:
            state.rebuilder.lose("MISSING_HOUR", start + hour * HOUR_MS)
            continue
        began = time.monotonic()
        try:
            table, layout = read_table(file.path, BOOK_COLUMNS)
        finally:
            file.path.unlink(missing_ok=True)
        state.layout = state.layout or layout
        duplicates, rows = unique_rows(table)
        file.rows = table.num_rows
        state.rows += table.num_rows
        state.duplicates += duplicates
        previous, backward = 0, False
        for message in messages(rows, coin):
            if not start - DAY_MS <= message.time_ms < start + 2 * DAY_MS:
                raise Step0Error(f"UNEXPECTED_LAYOUT: {file.name} event time unit")
            if message.snapshot:
                _measure(state, message.levels, is_checkpoint(message))
            else:
                backward |= message.time_ms < previous
                previous = message.time_ms
            state.rebuilder.feed(message)
            if message.snapshot:  # after the feed: earlier seconds keep the old reach
                state.reach_now = snapshot_reach(message.levels)
                _measure_mid(state, state.reach_now)
                if on_reach is not None:
                    on_reach(state.reach_now)
        state.backward_files += backward
        state.read_seconds += time.monotonic() - began
    state.rebuilder.finish()
    return state


def _measure(
    state: BookDay, levels: tuple[tuple[str, int, int], ...], checkpoint: bool
) -> None:
    """How deep the snapshot goes: levels a side, and distance in 0.01 %."""
    for side in SIDES:
        prices = [p for s, p, q in levels if s == side and q]
        name = f"{'checkpoint' if checkpoint else 'exchange'} {side}"
        _count(state.levels.setdefault(name, {}), len(prices))
        if prices:
            best, far = (
                (max(prices), min(prices))
                if side == "bid"
                else (min(prices), max(prices))
            )
            reach = abs(best - far) * rules.STEP // best
            _count(state.reach.setdefault(name, {}), reach)


def snapshot_reach(levels: tuple[tuple[str, int, int], ...]) -> Reach | None:
    """Clarification 1, 2a: None when the snapshot lacks a side."""
    bids = [p for s, p, q in levels if s == "bid" and q]
    asks = [p for s, p, q in levels if s == "ask" and q]
    if not bids or not asks:
        return None
    return min(bids), max(asks), max(bids) + min(asks)


def _measure_mid(state: BookDay, reach: Reach | None) -> None:
    """The reach from the mid, per side, in 0.01 % steps (2f)."""
    if reach is not None:
        for side, far in zip(SIDES, reach[:2], strict=True):
            steps = rules.reach_steps(far, reach[2])
            _count(state.reach_mid.setdefault(side, {}), steps)


def band_covered(reach: Reach | None, band: int) -> bool:
    """2b: the latest snapshot reached band ``band`` (signed percent)."""
    if reach is None:
        return False
    sign = -1 if band < 0 else 1
    far = reach[0] if sign < 0 else reach[1]
    return rules.reach_covers(far, reach[2], sign, Decimal(abs(band)) / 100)


def b2_valid(reach: Reach | None) -> bool:
    """A second is valid for B2 when the snapshot reached 0.05 % on both sides."""
    near = rules.C1["b2_reach_both_sides"]
    return reach is not None and all(
        rules.reach_covers(far, reach[2], sign, near)
        for sign, far in ((-1, reach[0]), (1, reach[1]))
    )


def band_sums(bids: Levels, asks: Levels) -> dict[int, int]:
    """Summed size from the mid outward to 1..5 %, per side (bids negative)."""
    twice_mid = max(bids) + min(asks)
    parts = dict.fromkeys([s * b for b in BANDS for s in (-1, 1)], 0)
    for sign, side in ((-1, bids), (1, asks)):
        edges = [(band, twice_mid * (100 + sign * band)) for band in BANDS]
        for price, size in side.items():
            scaled_price = price * 200
            for band, edge in edges:
                if (scaled_price - edge) * sign <= 0:
                    parts[sign * band] += size
                    break
        for band in BANDS[1:]:
            parts[sign * band] += parts[sign * (band - 1)]
    return parts


@dataclass
class BandCheck:
    """Section 11 c) for one day."""

    depth: Depth
    matched: int = 0
    differences: dict[int, Histogram] = field(default_factory=dict)
    lower: dict[int, int] = field(default_factory=dict)

    def second(self, index: int, bids: Levels | None, asks: Levels | None) -> None:
        official = self.depth.at.get(index)
        if official is None or not bids or not asks:
            return
        self.matched += 1
        for band, size in band_sums(bids, asks).items():
            histogram = self.differences.setdefault(band, {})
            rules.add(histogram, difference(size, official[band]))
            self.lower[band] = self.lower.get(band, 0) + (size < official[band])

    def summary(self) -> dict[str, Any]:
        missed = [b for b, h in self.differences.items() if not rules.sizes_agree(h)]
        far = [band for band in missed if abs(band) > 1]
        low = [band for band in missed if 2 * self.lower[band] > self.matched]
        return {
            "snapshots": len(self.depth.at),
            "matched": self.matched,
            "compared": self.matched > 0,
            "one_percent_agrees": self.matched > 0
            and not any(abs(band) == 1 for band in missed),
            "one_percent_missed_b_lower": [b for b in low if abs(b) == 1],
            "far_missed_b_lower": [b for b in far if b in low],
            "far_missed_other": [b for b in far if b not in low],
            "differences": self.differences,
            "b_lower": self.lower,
        }


@dataclass
class ComparableBands:
    """Clarification 1, section 11 c) restated, for one day: a band at a
    bookDepth timestamp is compared only when the latest source B snapshot
    reached it; otherwise it is skipped and counted."""

    depth: Depth
    reach: Reach | None = None
    timestamps: int = 0  # bookDepth timestamps at which B's book is known
    one_percent: int = 0  # of those, both the -1 % and +1 % band comparable
    comparable: dict[int, int] = field(default_factory=dict)
    skipped: dict[int, int] = field(default_factory=dict)
    differences: dict[int, Histogram] = field(default_factory=dict)
    lower: dict[int, int] = field(default_factory=dict)

    def on_reach(self, reach: Reach | None) -> None:
        self.reach = reach

    def second(self, index: int, bids: Levels | None, asks: Levels | None) -> None:
        official = self.depth.at.get(index)
        if official is None or not bids or not asks:
            return
        self.timestamps += 1
        self.one_percent += band_covered(self.reach, -1) and band_covered(self.reach, 1)
        for band, size in band_sums(bids, asks).items():
            if not band_covered(self.reach, band):
                self.skipped[band] = self.skipped.get(band, 0) + 1
                continue
            self.comparable[band] = self.comparable.get(band, 0) + 1
            rules.add(
                self.differences.setdefault(band, {}), difference(size, official[band])
            )
            self.lower[band] = self.lower.get(band, 0) + (size < official[band])

    def summary(self) -> dict[str, Any]:
        snapshots = len(self.depth.at)
        counts = rules.day_counts(self.one_percent, snapshots)
        missed = [b for b, h in self.differences.items() if not rules.sizes_agree(h)]
        far = [band for band in missed if abs(band) > 1]
        low = [b for b in missed if 2 * self.lower[b] > self.comparable[b]]
        return {
            "snapshots": snapshots,
            "timestamps": self.timestamps,
            "one_percent_comparable": self.one_percent,
            "day_counts": counts,
            "one_percent_agrees": counts and not any(abs(b) == 1 for b in missed),
            "one_percent_missed_b_lower": [b for b in low if abs(b) == 1],
            "far_missed_b_lower": [b for b in far if b in low],
            "far_missed_other": [b for b in far if b not in low],
            "comparable": self.comparable,
            "skipped": self.skipped,
            "differences": self.differences,
            "b_lower": self.lower,
        }


def implied_prices(depth: Depth, klines: Klines | None) -> dict[str, int]:
    """Clarification 1b: snapshots whose every band's ``notional / size`` lies
    inside its band, the minute's low and high allowed for."""
    passed = 0
    needed = [sign * band for band in BANDS for sign in (-1, 1)]
    for second, bands in depth.prices:
        kline = None
        if klines is not None and 0 <= second < SECONDS:
            kline = klines.at.get(second // 60)
        passed += kline is not None and all(
            band in bands
            and rules.implied_price_inside(band, *bands[band], kline.low, kline.high)
            for band in needed
        )
    return {"snapshots": len(depth.prices), "passed": passed}


def near_implied_prices(depth: Depth, klines: Klines | None) -> dict[str, int]:
    """The same test on the 0.2 % band where a snapshot has it. Information
    only: it changes no label and makes no day invalid."""
    passed = 0
    tenths = rules.NEAR_BAND_TENTHS
    for second, sides in depth.near:
        kline = None
        if klines is not None and 0 <= second < SECONDS:
            kline = klines.at.get(second // 60)
        passed += kline is not None and all(
            rules.implied_price_inside_tenths(
                sign * tenths, *pair, kline.low, kline.high
            )
            for sign, pair in sides.items()
        )
    return {"snapshots": len(depth.near), "passed": passed}


def vendor_trades(
    vendor: Vendor, tmp: Path, coin: str, day: date
) -> tuple[HourFiles, Minutes, dict[str, Any], tuple[int, int] | None]:
    files, minutes = HourFiles("trades"), Minutes()
    start = day_start_ms(day)
    ids: tuple[int, int] | None = None
    duplicates = rows = excluded = 0
    for hour in range(24):
        file = vendor.fetch(tmp, "trades", coin, day, hour)
        files.files.append(file)
        if file.path is None:
            continue
        try:
            table, _ = read_table(file.path, TRADE_COLUMNS)
        finally:
            file.path.unlink(missing_ok=True)
        repeated, unique = unique_rows(table)
        duplicates += repeated
        file.rows = table.num_rows
        rows += table.num_rows
        for row in unique:
            if row[2] != coin:
                raise Step0Error("UNEXPECTED_LAYOUT: a trade of another symbol")
            trade, moment = int(row[3]), int(row[6])
            if not start - DAY_MS <= moment < start + 2 * DAY_MS:
                raise Step0Error(f"UNEXPECTED_LAYOUT: {file.name} trade time unit")
            size = scaled(str(row[5]))
            if row[8] == "NA" or not size:
                excluded += 1  # the vendor: not a market trade, size 0
                continue
            ids = (
                (trade, trade)
                if ids is None
                else (min(ids[0], trade), max(ids[1], trade))
            )
            minutes.add(moment - start, scaled(str(row[4])), size, bool(row[7]))
    counts = {"rows": rows, "duplicate_rows": duplicates, "not_market": excluded}
    return files, minutes, counts, ids


def stream_kind(ids: tuple[int, int] | None, official: Trades) -> str:
    """Whether B's trade ids are Binance's aggregate ids or the single-trade ids."""

    def overlaps(other: tuple[int, int] | None) -> bool:
        return (
            ids is not None
            and other is not None
            and max(ids[0], other[0]) <= min(ids[1], other[1])
        )

    aggregated, single = overlaps(official.agg_ids), overlaps(official.raw_ids)
    if aggregated == single:
        return "unknown"
    return "aggregated" if aggregated else "single"


def trades_against_binance(
    minutes: Minutes, official: Trades, klines: Klines, kind: str
) -> dict[str, Any]:
    mine, theirs, near = minutes, official.minutes, T["b_volume_tolerance"]
    buy = [within(a, b, near) for a, b in zip(mine.buy, theirs.buy, strict=True)]
    sell = [within(a, b, near) for a, b in zip(mine.sell, theirs.sell, strict=True)]
    count = [within(a, b, near) for a, b in zip(mine.count, theirs.count, strict=True)]
    return {
        "minutes": MINUTES,
        "buy_agrees": sum(buy),
        "sell_agrees": sum(sell),
        "both_agree": sum(b and s for b, s in zip(buy, sell, strict=True)),
        "price_inside": price_inside(minutes, klines),
        "stream": kind,
        "count_agrees": sum(count) if kind == "aggregated" else None,
        "outside_day": minutes.outside_day,
    }


# ---- our own recorder (read-only) ---------------------------------------------------


@dataclass(frozen=True)
class RecorderSecond:
    bid: int
    ask: int
    top: tuple[int, int] | None  # summed size of the best 10 levels a side
    low: int
    high: int
    band: tuple[int, int]  # summed size within +-0.5 % and the covered range


class SecondBook(summaries.Book):
    """The summaries' own book replay, read at whole seconds. Writes nothing."""

    def __init__(self, coin: str, start_ms: int, gap_slots: dict[int, str]) -> None:
        self.seconds: dict[int, RecorderSecond] = {}
        self.sizes: dict[str, int] = {}
        super().__init__("usdm", coin, start_ms, gap_slots, None)

    def __post_init__(self) -> None:
        pass  # no summary rows here

    def _size(self, text: str) -> int:
        value = self.sizes.get(text)
        if value is None:
            value = self.sizes[text] = scaled(text)
        return value

    def _emit_until(self, moment: int, reason: str | None) -> None:
        while self.next_slot < SECONDS:
            if self.start + self.next_slot * 1000 >= moment:
                return
            if reason is None and self.next_slot not in self.gap_slots:
                self._read()
            self.next_slot += 1

    def _read(self) -> None:
        book = self.current
        if book is None or not book.bids or not book.asks:
            return
        bid, ask = max(book.bids), min(book.asks)
        if bid >= ask:
            return
        half = summaries.BOOK_BAND
        low = max(book.lo, int(Decimal(bid + ask) / 2 * (1 - half)))
        high = min(book.hi, int(Decimal(bid + ask) / 2 * (1 + half)))
        size = self._size
        top = None
        if len(book.bids) >= 10 and len(book.asks) >= 10:
            top = (
                sum(size(book.bids[p]) for p in heapq.nlargest(10, book.bids)),
                sum(size(book.asks[p]) for p in heapq.nsmallest(10, book.asks)),
            )
        band = (
            sum(size(q) for p, q in book.bids.items() if p >= low),
            sum(size(q) for p, q in book.asks.items() if p <= high),
        )
        self.seconds[self.next_slot] = RecorderSecond(bid, ask, top, low, high, band)


def recorder_quality(summary_root: Path, coin: str, day: date) -> str | None:
    """None when the day's own summary verifies with no GAP book snapshot."""
    name = day.isoformat()
    manifest, reason = summaries.read_verified_manifest(summary_root / name, name)
    if manifest is None:
        return reason or "NO_SUMMARY"
    for item in manifest["files"]:
        if (item.get("market"), item.get("symbol"), item.get("kind")) == (
            "usdm",
            coin,
            "book",
        ):
            gaps = item.get("snapshots_gap")
            return None if gaps == 0 else f"SNAPSHOTS_GAP {gaps}"
    return "COIN_NOT_RECORDED"


def recorder_days(
    archive: Path, summary_root: Path, coin: str
) -> tuple[list[date], dict[str, str]]:
    """The first days (at most 3) that pass, and why other days were not used."""
    chosen: list[date] = []
    refused: dict[str, str] = {}
    for name in archived_days(archive):
        day = date.fromisoformat(name)
        if day < rules.RECORDER_FROM or len(chosen) >= int(T["recorder_days_min"]):
            continue
        reason = recorder_quality(summary_root, coin, day)
        if reason is None:
            chosen.append(day)
        else:
            refused[name] = reason
    return chosen, refused


def replay_recorder(archive: Path, coin: str, day: date) -> dict[int, RecorderSecond]:
    """Our raw files, opened for reading only and checked against their manifest."""
    name, start = day.isoformat(), day_start_ms(day)
    entries = summaries._market_entries(
        summaries.manifest_entries(archive, name), "usdm"
    )
    try:
        summaries._verified(archive, entries, required=True)
    except summaries.SummaryError as exc:
        raise Step0Error(f"RECORDER_ARCHIVE: {exc}") from None
    gaps = summaries.recorder_gaps(archive, name)
    book = SecondBook(
        coin,
        start,
        summaries._forced_slots(gaps, "usdm", coin, start, 1000, "depth"),
    )
    for entry in entries:
        for record in summaries._records(archive / entry["file"]):
            summaries._dispatch(record, {}, {coin: book})
    book.finish()
    return book.seconds


@dataclass
class GroundTruth:
    """Section 11 d) for one day."""

    recorder: dict[int, RecorderSecond]
    best: dict[int, tuple[int, int]] = field(default_factory=dict)
    sizes: dict[str, Histogram] = field(default_factory=dict)

    def second(self, index: int, bids: Levels | None, asks: Levels | None) -> None:
        if not bids or not asks:
            return
        self.best[index] = (max(bids), min(asks))
        ours = self.recorder.get(index)
        if ours is None:
            return
        pairs = []
        if ours.top is not None:
            top = (
                sum(bids[p] for p in heapq.nlargest(10, bids)),
                sum(asks[p] for p in heapq.nsmallest(10, asks)),
            )
            pairs += [("top10 bid", top[0], ours.top[0])]
            pairs += [("top10 ask", top[1], ours.top[1])]
        low = sum(q for p, q in bids.items() if p >= ours.low)
        high = sum(q for p, q in asks.items() if p <= ours.high)
        pairs += [("band bid", low, ours.band[0]), ("band ask", high, ours.band[1])]
        for name, size, official in pairs:
            rules.add(self.sizes.setdefault(name, {}), difference(size, official))

    def summary(self) -> dict[str, Any]:
        matched = [s for s in self.recorder if s in self.best]
        equal = 0
        for second in matched:
            ours = (self.recorder[second].bid, self.recorder[second].ask)
            near = (self.best.get(second + step) for step in (-1, 0, 1))
            equal += ours in near
        return {
            "recorder_seconds": len(self.recorder),
            "matched_seconds": len(matched),
            "best_equal": equal,
            "differences": self.sizes,
        }


# ---- jobs --------------------------------------------------------------------------


@dataclass
class Context:
    root: Path
    http: Http  # Binance's archive
    commit: str
    vendor: Vendor | None = None
    archive: Path | None = None  # the recorder's raw archive
    floor: int = FLOOR_BYTES


def result_path(root: Path, source: str, coin: str, day: date) -> Path:
    return root / "results" / source / coin / f"{day.isoformat()}.json"


@dataclass
class _Binance:
    """Downloads one day's Binance files one at a time, and deletes each."""

    context: Context
    tmp: Path
    coin: str
    day: date
    files: dict[str, Downloaded] = field(default_factory=dict)

    def read(self, kind: str, reader: Callable[[Path, date], Any]) -> Any:
        file = fetch_archive(self.context.http, self.tmp, kind, self.coin, self.day)
        self.files[kind] = file
        if file.path is None:
            return None
        try:
            parsed = reader(file.path, self.day)
        finally:
            file.path.unlink(missing_ok=True)
        file.rows = parsed.rows
        return parsed


def job_a(context: Context, tmp: Path, coin: str, day: date) -> dict[str, Any]:
    binance = _Binance(context, tmp, coin, day)
    depth: Depth | None = binance.read("bookDepth", read_depth)
    trades: Trades | None = binance.read("aggTrades", read_agg_trades)
    klines: Klines | None = binance.read("klines", read_klines)
    reasons = [
        f"{file.status} {kind}"
        for kind, file in binance.files.items()
        if file.path is None
    ]
    if depth is not None and (
        share(depth.sane, depth.snapshots) < T["bookdepth_sane_snapshots_min"]
    ):
        reasons.append("BOOKDEPTH_SANITY")
    implied = None if depth is None else implied_prices(depth, klines)
    if implied is not None and not rules.implied_price_passes(
        implied["passed"], implied["snapshots"]
    ):
        reasons.append("IMPLIED_PRICE")  # Clarification 1b
    result: dict[str, Any] = {
        "valid": not reasons,
        "reasons": reasons,
        "missing": any(file.path is None for file in binance.files.values()),
        "checksum_failures": sum(f.checksum_failures for f in binance.files.values()),
        "backward_files": sum(
            parsed is not None and parsed.backward for parsed in (depth, trades, klines)
        ),
        "depth": None
        if depth is None
        else {
            "snapshots": depth.snapshots,
            "sane": depth.sane,
            "cumulative": depth.cumulative,
            "spacing": depth.spacing,
        },
        "agg_kline": None,
        "implied_price": implied,
        "implied_price_near": None  # the 0.2 % band: information only
        if depth is None
        else near_implied_prices(depth, klines),
        "excluded_by_rule": rules.a_excluded(day),  # Clarification 1a
    }
    if day in rules.sample_days(coin) and trades is not None and klines is not None:
        result["agg_kline"] = agg_against_klines(trades, klines)
    _finish(context, "A", coin, day, list(binance.files.items()), [])
    result["download_seconds"] = sum(f.seconds for f in binance.files.values())
    result["bytes"] = sum(f.bytes for f in binance.files.values())
    return result


def job_b(context: Context, tmp: Path, coin: str, day: date) -> dict[str, Any]:
    assert context.vendor is not None
    binance = _Binance(context, tmp, coin, day)
    bands: BandCheck | None = None
    restated: ComparableBands | None = None  # Clarification 1
    sampled = day in rules.sample_days(coin)
    if sampled:
        depth = binance.read("bookDepth", read_depth)
        bands = None if depth is None else BandCheck(depth)
        restated = None if depth is None else ComparableBands(depth)

    def second(index: int, bids: Levels | None, asks: Levels | None) -> None:
        if bands is not None and restated is not None:
            bands.second(index, bids, asks)
            restated.second(index, bids, asks)

    book = run_book(
        context.vendor,
        tmp,
        coin,
        day,
        second,
        restated.on_reach if restated else None,
    )
    result = book.summary()
    hours = [book.files]
    result.update(sampled=sampled, trades=None, bands=None, bands_c1=None)
    if bands is not None and restated is not None:
        result["bands"] = bands.summary()
        result["bands_c1"] = restated.summary()
    if sampled:
        trades: Trades | None = binance.read("aggTrades", read_agg_trades)
        klines: Klines | None = binance.read("klines", read_klines)
        if trades is not None and klines is not None:
            files, minutes, counts, ids = vendor_trades(context.vendor, tmp, coin, day)
            hours.append(files)
            kind = stream_kind(ids, trades)
            result["trades"] = {
                **trades_against_binance(minutes, trades, klines, kind),
                **counts,
                "missing_files": files.missing,
            }
    _finish(context, "B", coin, day, list(binance.files.items()), hours)
    every = [*binance.files.values(), *(f for group in hours for f in group.files)]
    result["download_seconds"] = sum(f.seconds for f in every)
    result["bytes"] = sum(f.bytes for f in every)
    return result


D_EVERY_MS = 1000  # at most one comparison per second of event time


class _Fetched:
    """The vendor, with every file it hands out noted for the manifest."""

    def __init__(self, vendor: Vendor) -> None:
        self.vendor, self.files = vendor, HourFiles("orderbook")

    def fetch(self, *where: Any) -> Downloaded:
        file = self.vendor.fetch(*where)
        self.files.files.append(file)
        return file


def job_d(context: Context, tmp: Path, coin: str, day: date) -> dict[str, Any]:
    """Section 11 d), as Clarification 3 sets it: source B's book against our
    recorder's **at the same exchange update id**. The comparison is the one
    diagnostic check 4 made; its code is used, not copied."""
    # Imported here: that module builds on this one.
    from trading_platform_api.research import orderflow0_diagnostics as diagnostics

    assert context.vendor is not None and context.archive is not None
    vendor = _Fetched(context.vendor)
    found = diagnostics.check4_day(
        vendor,  # type: ignore[arg-type]
        context.archive,
        tmp,
        coin,
        day,
        D_EVERY_MS,
    )
    _finish(context, "D", coin, day, [], [vendor.files])
    best = found["identical"]["best"]
    return {
        "matched_by": rules.D_MATCHED_BY,
        "same_update_id": found["same_update_id"],
        "compared": found["compared"],
        "best_equal": best["equal"],
        "best_compared": best["compared"],
        "differences": {
            name.removesuffix(" sum"): histogram
            for name, histogram in found["histograms"].items()
        },
        "recorder_states": found["recorder_states"],
        "source_b_states": found["source_b_states"],
        "missing_files": vendor.files.missing,
        "download_seconds": sum(f.seconds for f in vendor.files.files),
        "bytes": sum(f.bytes for f in vendor.files.files),
    }


# ---- Clarification 1, 2g: bookDepth against our own recorder (read-only) ----------


@dataclass(frozen=True)
class RecorderBand:
    """The recorder's book at one bookDepth timestamp."""

    sizes: tuple[int, int]  # summed size within 1 % of the mid: bids, asks
    covered: tuple[bool, bool]  # its known range reaches 1 %: bid side, ask side
    reach: tuple[int, int]  # the known range from the mid, in 0.01 % steps


class BandBook(SecondBook):
    """The summaries' own book replay, read at the wanted seconds only."""

    def __init__(
        self, coin: str, start_ms: int, gap_slots: dict[int, str], wanted: set[int]
    ) -> None:
        self.wanted = wanted
        self.bands: dict[int, RecorderBand] = {}
        super().__init__(coin, start_ms, gap_slots)

    def _read(self) -> None:
        book = self.current
        if self.next_slot not in self.wanted or book is None:
            return
        if not book.bids or not book.asks:
            return
        bid, ask = max(book.bids), min(book.asks)
        if bid >= ask:
            return
        twice_mid = bid + ask
        one = Decimal("0.01")
        size = self._size
        self.bands[self.next_slot] = RecorderBand(
            (
                sum(size(q) for p, q in book.bids.items() if p * 200 >= twice_mid * 99),
                sum(
                    size(q) for p, q in book.asks.items() if p * 200 <= twice_mid * 101
                ),
            ),
            (
                rules.reach_covers(book.lo, twice_mid, -1, one),
                rules.reach_covers(book.hi, twice_mid, 1, one),
            ),
            (
                rules.reach_steps(book.lo, twice_mid),
                rules.reach_steps(book.hi, twice_mid),
            ),
        )


def recorder_days_c1(
    archive: Path, summary_root: Path, coin: str
) -> tuple[list[date], dict[str, str]]:
    """Every recorder day that passes its own check, in date order (check d)'s
    days are the first of them), and why other days are not used."""
    chosen: list[date] = []
    refused: dict[str, str] = {}
    for name in archived_days(archive):
        day = date.fromisoformat(name)
        if day < rules.RECORDER_FROM:
            continue
        reason = recorder_quality(summary_root, coin, day)
        if reason is None:
            chosen.append(day)
        else:
            refused[name] = reason
    return chosen, refused


def replay_recorder_bands(
    archive: Path, coin: str, day: date, wanted: set[int]
) -> dict[int, RecorderBand]:
    """Our raw files, opened for reading only and checked against their manifest."""
    name, start = day.isoformat(), day_start_ms(day)
    entries = summaries._market_entries(
        summaries.manifest_entries(archive, name), "usdm"
    )
    try:
        summaries._verified(archive, entries, required=True)
    except summaries.SummaryError as exc:
        raise Step0Error(f"RECORDER_ARCHIVE: {exc}") from None
    gaps = summaries.recorder_gaps(archive, name)
    book = BandBook(
        coin,
        start,
        summaries._forced_slots(gaps, "usdm", coin, start, 1000, "depth"),
        wanted,
    )
    for entry in entries:
        for record in summaries._records(archive / entry["file"]):
            summaries._dispatch(record, {}, {coin: book})
    book.finish()
    return book.bands


def recorder_bands(depth: Depth, ours: dict[int, RecorderBand]) -> dict[str, Any]:
    """2g for one day: source A's +-1 % band sizes against the recorder's book
    where the recorder's range reaches the band; skipped and counted otherwise."""
    differences: dict[int, Histogram] = {-1: {}, 1: {}}
    comparable, skipped, lower = {-1: 0, 1: 0}, {-1: 0, 1: 0}, {-1: 0, 1: 0}
    reach: dict[str, Count] = {side: {} for side in SIDES}
    both = 0
    for second, official in depth.at.items():
        seen = ours.get(second)
        if seen is None:
            skipped[-1] += 1
            skipped[1] += 1
            continue
        both += all(seen.covered)
        for index, band in enumerate((-1, 1)):
            _count(reach[SIDES[index]], seen.reach[index])
            if not seen.covered[index]:
                skipped[band] += 1
                continue
            comparable[band] += 1
            rules.add(differences[band], difference(official[band], seen.sizes[index]))
            lower[band] += official[band] < seen.sizes[index]
    counts = rules.day_counts(both, len(depth.at))
    return {
        "snapshots": len(depth.at),
        "recorder_known": sum(second in ours for second in depth.at),
        "one_percent_comparable": both,
        "day_counts": counts,
        "agrees": counts and all(rules.sizes_agree(h) for h in differences.values()),
        "comparable": comparable,
        "skipped": skipped,
        "differences": differences,
        "a_lower": lower,
        "recorder_reach": reach,
    }


def job_r(context: Context, tmp: Path, coin: str, day: date) -> dict[str, Any]:
    """Clarification 1, 2g. Reads the recorder archive; writes nothing to it."""
    assert context.archive is not None
    binance = _Binance(context, tmp, coin, day)
    depth: Depth | None = binance.read("bookDepth", read_depth)
    result: dict[str, Any] = {"missing": depth is None, "day_counts": False}
    if depth is not None:
        ours = replay_recorder_bands(context.archive, coin, day, set(depth.at))
        result.update(recorder_bands(depth, ours))
    _finish(context, "R", coin, day, list(binance.files.items()), [])
    result["download_seconds"] = sum(f.seconds for f in binance.files.values())
    result["bytes"] = sum(f.bytes for f in binance.files.values())
    return result


def _finish(
    context: Context,
    source: str,
    coin: str,
    day: date,
    files: list[tuple[str, Downloaded]],
    hours: list[HourFiles],
) -> None:
    """The manifest lines: one per data type, file names only."""
    base = {"job": source, "coin": coin, "day": day.isoformat()}
    for kind, file in files:
        append_manifest(
            context.root, coin, {**base, "source": "A", "type": kind, **file.entry()}
        )
    for group in hours:
        line = {
            **base,
            "source": "B",
            "type": group.kind,
            "status": "OK" if not group.missing else f"{group.missing}_HOURS_MISSING",
            "bytes": sum(f.bytes for f in group.files),
            "rows": sum(f.rows or 0 for f in group.files),
            "files": [f.entry() for f in group.files],
        }
        append_manifest(context.root, coin, line)


JOBS: dict[str, Callable[[Context, Path, str, date], dict[str, Any]]] = {
    "A": job_a,
    "B": job_b,
    "D": job_d,
    "R": job_r,  # Clarification 1, 2g
}


def _gone(tmp: Path) -> None:
    """Stop when the day's temporary folder could not be deleted (on Windows,
    a file that is still open): ``rmtree(ignore_errors=True)`` would hide it."""
    if tmp.exists():
        raise Step0Error(f"TEMP_NOT_DELETED: {tmp.name} still holds a raw file")


def run_days(
    context: Context, source: str, coin: str, days: list[date], limit: int | None = None
) -> Iterator[tuple[date, dict[str, Any]]]:
    """Each day without a result yet, in order; stops at the first error."""
    done = 0
    tmp = context.root / "tmp" / f"{source}-{coin}"
    for day in days:
        path = result_path(context.root, source, coin, day)
        if path.exists():
            continue
        if limit is not None and done >= limit:
            return
        check_space(context.root, context.floor)
        shutil.rmtree(tmp, ignore_errors=True)  # only our own unfinished files
        _gone(tmp)
        tmp.mkdir(parents=True)
        began = time.monotonic()
        try:
            result = JOBS[source](context, tmp, coin, day)
        except (ValueError, TypeError, IndexError, ArithmeticError) as exc:
            raise Step0Error(
                f"UNEXPECTED_LAYOUT on {source} {coin} {day}: {type(exc).__name__}"
            ) from exc
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        _gone(tmp)  # a raw file must never stay behind unnoticed
        result["total_seconds"] = round(time.monotonic() - began, 3)
        result["download_seconds"] = round(result["download_seconds"], 3)
        result.update(source=source, coin=coin, day=day.isoformat())
        result["code_commit"] = context.commit
        write_json(path, result)
        done += 1
        yield day, result
