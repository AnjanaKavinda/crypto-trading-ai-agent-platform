"""6b, cost measurement: BTC and ETH spread and the displayed cost of a small
market order, from the recorder's daily book summaries (#516).

Part B of ``claude-note:execution-counts-and-cost-measure`` (second issue,
issuecomment-8022975529). Read-only. The only files opened are each day's
``manifest.json`` and its two USD-M book files; no footprint (trade) file is
opened or hashed, and no candle, signal or result is read. GAP and partial lines
are skipped and counted, never filled.

Costs are Decimal, in basis points of the mid, and are kept to 8 decimals of a
basis point (as integers) so that two weeks of 5-second lines fit in memory.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from array import array
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_EVEN, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from trading_platform_api.recorder.pull import default_dest
from trading_platform_api.recorder.summaries import (
    ACCEPTED_SCHEMAS,
    OK,
    expected_files,
)
from trading_platform_api.research.execution_counts import share, table
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)

BUILD_TEXT = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-8022975529"
)
REPORT = "execution-costs"
LABEL = "recorded (OF5), not evidence; PROVISIONAL: two weeks of December 2026"
COINS = {"BTCUSDT": Decimal(5), "ETHUSDT": Decimal("0.5")}  # B1: the depth rows
FIRST, LAST = date(2026, 12, 10), date(2026, 12, 23)  # B2
DAYS = tuple(FIRST + timedelta(days=n) for n in range((LAST - FIRST).days + 1))
LINES = 17_280  # 5-second lines a day
PER_MINUTE = 12
MINUTES = 1440
STEP_MS = 5_000

SIZES = (100, 500, 2_000, 10_000)  # B5; 100 is information only
INFORMATION_SIZE = 100
SIDES = ("buy", "sell")
FAST_BPS, VERY_FAST_BPS = Decimal(10), Decimal(30)  # B4
COMPLETE_LINES = 10  # of 12
CALM, FAST, FAST_INCOMPLETE = "calm", "fast", "fast, incomplete"
VERY_FAST, UNCLASSIFIED = "very fast", "unclassified"
CLASSES = (CALM, FAST, FAST_INCOMPLETE, VERY_FAST, UNCLASSIFIED)
FASTS = (FAST, FAST_INCOMPLETE, VERY_FAST)  # together in B7
GROUPS = ("all", CALM, *FASTS)

ASSUMED_BPS = Decimal(3)  # B6
TAKER_BPS, TAKER_BNB_BPS, MAKER_BPS = Decimal(5), Decimal("4.5"), Decimal(2)
FORWARD_SIZE = 2_000  # B7
FORWARD_PERCENT = 95
FORWARD_STEP = Decimal("0.5")
USABLE_SHARE, USABLE_DAYS = Decimal("0.90"), 10
FAST_MINUTES, FAST_DATES = 100, 10
UNUSABLE_MAX = Decimal("0.10")
STABLE_WITHIN = Decimal("0.5")

UNIT = 10**8  # a stored cost is an integer count of 1e-8 bps
NO_BEST_ROW, NO_DEPTH = "BEST_PRICE_ROW_NOT_LISTED", "NOT_ENOUGH_LISTED_DEPTH"
PARTIAL = "outside_covered_range"
Cell = tuple[int, str]  # (size, side)
CELLS: tuple[Cell, ...] = tuple((size, side) for size in SIZES for side in SIDES)


# ---- one day's files ----------------------------------------------------------------


def book_name(coin: str) -> str:
    return f"usdm-{coin}-book.jsonl.gz"


def checked_books(folder: Path, day: date) -> tuple[dict[str, bytes], str | None]:
    """The day's two book files when its manifest verifies (B2): schema, day,
    file list, and the sha256 of these two files. Otherwise nothing and why."""
    try:
        manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
    except OSError:
        return {}, "NO_SUMMARY"
    except ValueError:
        return {}, "SUMMARY_MANIFEST_UNREADABLE"
    if not isinstance(manifest, dict) or (
        manifest.get("schema") not in ACCEPTED_SCHEMAS
        or manifest.get("day") != day.isoformat()
    ):
        return {}, "SUMMARY_MANIFEST_MISMATCH"
    listed = {str(i.get("file")): i for i in manifest.get("files") or []}
    expected = expected_files(manifest)
    if len(manifest.get("files") or []) != len(expected) or set(listed) != expected:
        return {}, "SUMMARY_INCOMPLETE"
    rows = (manifest.get("parameters") or {}).get("book_row") or {}
    books = {}
    for coin, row in COINS.items():
        name = book_name(coin)
        if name not in listed:
            return {}, f"NOT_SUMMARISED {coin}"
        if Decimal(str(rows.get(coin, "0"))) != row:
            return {}, f"OTHER_ROW_SIZE {coin}"
        try:
            body = (folder / name).read_bytes()
        except OSError:
            return {}, f"SUMMARY_FILE_MISSING {name}"
        if hashlib.sha256(body).hexdigest() != listed[name].get("sha256"):
            return {}, f"SUMMARY_FILE_SHA256_MISMATCH {name}"
        books[coin] = body
    return books, None


def day_lines(body: bytes, day: date) -> Iterator[dict[str, Any]]:
    """The day's 17,280 lines, each at its own 5-second mark, or a refusal."""
    start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 1000
    count = 0
    for text in gzip.decompress(body).splitlines():
        line = json.loads(text)
        if line.get("t") != start + count * STEP_MS:
            raise ReadOnlyError(f"{day}: a book line is out of place")
        count += 1
        yield line
    if count != LINES:
        raise ReadOnlyError(f"{day}: {count} book lines, not {LINES}")


# ---- one line -----------------------------------------------------------------------


@dataclass(frozen=True)
class Cost:
    best: Decimal  # bps of the mid
    worst: Decimal
    in_first_row: bool


def price_text(price: Decimal) -> str:
    return format(price.normalize(), "f")  # as the recorder writes a row's price


def order_cost(
    side: str,
    quantity: Decimal,
    bid: Decimal,
    ask: Decimal,
    row: Decimal,
    line: Mapping[str, Any],
    sizes: Mapping[str, Sequence[str]],
) -> Cost | str:
    """B5 for one coin quantity. A buy walks the ask rows up from the one that
    holds the best ask; a sell mirrors it down the bid rows. In the best case
    the first row fills at the best price and later rows at their near edge; in
    the worst case every row fills at its far edge. Or the reason to skip."""
    buy = side == "buy"
    sign, best_price = (1, ask) if buy else (-1, bid)
    column = 2 if buy else 1
    low = best_price - best_price % row  # the row's lower edge
    lowest, highest = Decimal(line["lo"]), Decimal(line["hi"])

    def listed(edge: Decimal) -> Decimal:
        cells = sizes.get(price_text(edge))
        return Decimal(0) if cells is None else Decimal(cells[column])

    size = listed(low)
    if not lowest <= low < highest or size <= 0:
        return NO_BEST_ROW
    in_first_row = quantity <= size
    left, best, worst = quantity, Decimal(0), Decimal(0)
    near = best_price
    while True:
        taken = min(left, size)
        far = low + row if buy else low
        best += taken * near
        worst += taken * far
        left -= taken
        if not left:
            break
        low += sign * row
        if not lowest <= low < highest:
            return NO_DEPTH
        near = low if buy else low + row
        size = listed(low)
    mid = (bid + ask) / 2

    def bps(notional: Decimal) -> Decimal:
        return sign * (notional / quantity - mid) / mid * 10_000

    return Cost(bps(best), bps(worst), in_first_row)


# ---- one coin -----------------------------------------------------------------------


@dataclass
class Series:
    """One figure's values, each with the minute it belongs to."""

    minutes: array[int] = field(default_factory=lambda: array("l"))
    values: array[int] = field(default_factory=lambda: array("q"))

    def add(self, minute: int, bps: Decimal) -> None:
        self.minutes.append(minute)
        self.values.append(
            int((bps * UNIT).to_integral_value(rounding=ROUND_HALF_EVEN))
        )

    def of(self, keep: Sequence[bool]) -> list[int]:
        pairs = zip(self.minutes, self.values, strict=True)
        return sorted(value for minute, value in pairs if keep[minute])


@dataclass
class Minute:
    used: int = 0
    first: Decimal | None = None
    high: Decimal = Decimal(0)
    low: Decimal = Decimal(0)

    def add(self, mid: Decimal) -> None:
        if self.first is None:
            self.first = self.high = self.low = mid
        self.high, self.low = max(self.high, mid), min(self.low, mid)
        self.used += 1


@dataclass
class Coin:
    minutes: list[Minute]
    spread: Series = field(default_factory=Series)
    best: dict[Cell, Series] = field(default_factory=dict)
    worst: dict[Cell, Series] = field(default_factory=dict)
    fits: dict[Cell, Series] = field(default_factory=dict)  # 1 or 0, unscaled
    gaps: list[Counter[str]] = field(default_factory=list)  # by day
    skips: list[Counter[tuple[int, str, str]]] = field(default_factory=list)
    classes: list[str] = field(default_factory=list)


def classify(minutes: Sequence[Minute]) -> list[str]:
    """B4. ``minutes`` are consecutive UTC minutes; the last has no next one."""
    found = []
    for at, minute in enumerate(minutes):
        if minute.first is None:
            found.append(UNCLASSIFIED)
            continue
        after = minutes[at + 1].first if at + 1 < len(minutes) else None
        high, low = minute.high, minute.low
        if after is not None:
            high, low = max(high, after), min(low, after)
        moved = (high - low) / minute.first * 10_000
        complete = minute.used >= COMPLETE_LINES and after is not None
        if moved >= VERY_FAST_BPS:
            found.append(VERY_FAST)
        elif moved >= FAST_BPS:
            found.append(FAST if complete else FAST_INCOMPLETE)
        else:
            found.append(CALM if complete else UNCLASSIFIED)
    return found


def measure_coin(coin: str, bodies: Sequence[bytes | None]) -> Coin:
    """Every line of the 14 days; a day that did not verify is ``None``."""
    row = COINS[coin]
    found = Coin([Minute() for _ in range(len(DAYS) * MINUTES)])
    for table_ in (found.best, found.worst, found.fits):
        table_.update({cell: Series() for cell in CELLS})
    for number, (day, body) in enumerate(zip(DAYS, bodies, strict=True)):
        gaps: Counter[str] = Counter()
        skips: Counter[tuple[int, str, str]] = Counter()
        found.gaps.append(gaps)
        found.skips.append(skips)
        if body is None:
            continue
        for slot, line in enumerate(day_lines(body, day)):
            if line.get("status") != OK:
                gaps[f"GAP {line.get('reason') or 'NO_REASON'}"] += 1
                continue
            if line.get("bid") is None or line.get("ask") is None:
                gaps[PARTIAL] += 1
                continue
            try:
                bid, ask = Decimal(line["bid"]), Decimal(line["ask"])
            except (InvalidOperation, TypeError):
                raise ReadOnlyError(f"{coin} {day}: a price is not a number") from None
            if not 0 < bid < ask:
                raise ReadOnlyError(f"{coin} {day}: a book line is crossed")
            minute = number * MINUTES + slot // PER_MINUTE
            mid = (bid + ask) / 2
            found.minutes[minute].add(mid)
            found.spread.add(minute, (ask - bid) / 2 / mid * 10_000)
            sizes = {cells[0]: cells for cells in line["rows"]}
            for size, side in CELLS:
                cost = order_cost(side, size / mid, bid, ask, row, line, sizes)
                if isinstance(cost, str):
                    skips[(size, side, cost)] += 1
                    continue
                found.best[(size, side)].add(minute, cost.best)
                found.worst[(size, side)].add(minute, cost.worst)
                fits = found.fits[(size, side)]
                fits.minutes.append(minute)
                fits.values.append(cost.in_first_row)
    found.classes = classify(found.minutes)
    return found


# ---- figures ------------------------------------------------------------------------


def nearest_rank(ordered: Sequence[int], percent: int) -> Decimal | None:
    """The value at position ceil(n x percent / 100), in bps."""
    if not ordered:
        return None
    rank = -(-len(ordered) * percent // 100)
    return Decimal(ordered[max(rank, 1) - 1]) / UNIT


def mean(values: Sequence[int]) -> Decimal | None:
    return Decimal(sum(values)) / len(values) / UNIT if values else None


def num(value: Decimal | None) -> str | None:
    return None if value is None else format(round(value, 4), "f")


def figures(ordered: Sequence[int]) -> dict[str, Any]:
    return {
        "lines": len(ordered),
        "mean": num(mean(ordered)),
        "median": num(nearest_rank(ordered, 50)),
        "p95": num(nearest_rank(ordered, 95)),
        "p99": num(nearest_rank(ordered, 99)),
    }


def group_minutes(classes: Sequence[str], group: str) -> list[bool]:
    return [group in ("all", name) for name in classes]


def cost_figures(found: Coin, keep: Sequence[bool], cell: Cell) -> dict[str, Any]:
    best, worst = found.best[cell].of(keep), found.worst[cell].of(keep)
    fits = found.fits[cell].of(keep)
    low, high = mean(best), mean(worst)
    return {
        "fits_in_first_row": share(sum(fits), len(fits)),
        "best_case": figures(best),
        "worst_case": figures(worst),
        "mean_bracket_width": None if low is None or high is None else num(high - low),
    }


def round_up(value: Decimal) -> Decimal:
    steps = (value / FORWARD_STEP).to_integral_value(rounding=ROUND_CEILING)
    return steps * FORWARD_STEP


def put_forward(found: Coin) -> dict[str, Any]:
    """B7: one figure, by the fixed rule, only when all four conditions hold."""
    fast = [name in FASTS for name in found.classes]
    cells = [(FORWARD_SIZE, side) for side in SIDES]

    def figure(keep: Sequence[bool]) -> Decimal | None:
        tails = [
            nearest_rank(found.worst[cell].of(keep), FORWARD_PERCENT) for cell in cells
        ]
        known = [tail for tail in tails if tail is not None]
        return round_up(max(known)) if len(known) == len(cells) else None

    full = figure(fast)
    without = {}
    for number, day in enumerate(DAYS):
        kept = [on and at // MINUTES != number for at, on in enumerate(fast)]
        without[day.isoformat()] = figure(kept)
    good_days = sum(
        sum(m.used for m in found.minutes[n * MINUTES : (n + 1) * MINUTES])
        >= USABLE_SHARE * LINES
        for n in range(len(DAYS))
    )
    sides: dict[str, dict[str, Any]] = {}
    for cell in cells:
        inside = [at for at in found.worst[cell].minutes if fast[at]]
        lines = PER_MINUTE * sum(fast)
        sides[cell[1]] = {
            "minutes": len(set(inside)),
            "dates": len({at // MINUTES for at in inside}),
            "unusable_lines": share(lines - len(inside), lines),
        }
    conditions = {
        "1. enough usable days": good_days >= USABLE_DAYS,
        "2. enough fast minutes on enough dates": all(
            s["minutes"] >= FAST_MINUTES and s["dates"] >= FAST_DATES
            for s in sides.values()
        ),
        "3. few unusable lines in them": all(
            s["unusable_lines"]["of"] > 0
            and s["unusable_lines"]["count"] <= UNUSABLE_MAX * s["unusable_lines"]["of"]
            for s in sides.values()
        ),
        "4. stable without any one day": full is not None
        and all(
            other is not None and abs(other - full) <= STABLE_WITHIN
            for other in without.values()
        ),
    }
    failed = [name for name, met in conditions.items() if not met]
    return {
        "put_forward_bps": None if failed or full is None else str(full),
        "failed": failed,
        "days_with_90_percent_usable": good_days,
        "fast_minutes": sides,
        "figure_without_each_day": {
            day: None if value is None else str(value) for day, value in without.items()
        },
    }


def coverage(found: Coin, refused: Sequence[str | None]) -> dict[str, Any]:
    days = {}
    for number, day in enumerate(DAYS):
        span = slice(number * MINUTES, (number + 1) * MINUTES)
        used = sum(m.used for m in found.minutes[span])
        skips = found.skips[number]
        days[day.isoformat()] = {
            "not_verified": refused[number],
            "used": share(used, LINES),
            "not_used_by_reason": dict(sorted(found.gaps[number].items())),
            "skipped_by_size_and_side": {
                f"{size} {side}": sum(
                    n for (s, d, _), n in skips.items() if (s, d) == (size, side)
                )
                for size, side in CELLS
            },
            "minutes": {name: found.classes[span].count(name) for name in CLASSES},
        }
    total: Counter[tuple[int, str, str]] = sum(found.skips, Counter())
    unusable = {}
    for name in CLASSES:
        inside = [
            m.used
            for m, c in zip(found.minutes, found.classes, strict=True)
            if c == name
        ]
        lines = PER_MINUTE * len(inside)
        unusable[name] = share(lines - sum(inside), lines)
    beside = sum(
        minute.used == 0
        and any(
            0 <= near < len(found.classes) and found.classes[near] in FASTS
            for near in (at - 1, at + 1)
        )
        for at, minute in enumerate(found.minutes)
    )
    return {
        "days": days,
        "skipped_by_reason": {
            f"{size} {side} {why}": n for (size, side, why), n in sorted(total.items())
        },
        "minutes": {name: found.classes.count(name) for name in CLASSES},
        "unusable_lines_inside_class": unusable,
        "empty_minutes_beside_a_fast_one": beside,
    }


def coin_report(found: Coin, refused: Sequence[str | None]) -> dict[str, Any]:
    keeps = {group: group_minutes(found.classes, group) for group in GROUPS}
    spread = {}
    for group, keep in keeps.items():
        ordered = found.spread.of(keep)
        largest = Decimal(ordered[-1]) / UNIT if ordered else None
        spread[group] = figures(ordered) | {"largest": num(largest)}
    orders = {
        group: {f"{s} {d}": cost_figures(found, keep, (s, d)) for s, d in CELLS}
        for group, keep in keeps.items()
    }
    by_day = {}
    for number, day in enumerate(DAYS):
        kept = [at // MINUTES == number for at in range(len(found.classes))]
        gap = sum(n for why, n in found.gaps[number].items() if why != PARTIAL)
        verified = refused[number] is None
        by_day[day.isoformat()] = {
            "mean_spread_cost": num(mean(found.spread.of(kept))),
            "gap_lines": share(gap, LINES) if verified else None,
        }
    trips: dict[str, dict[str, str | None] | None] = {}
    everything = [True] * len(found.classes)
    for size in SIZES:
        sides = [mean(found.worst[(size, side)].of(everything)) for side in SIDES]
        if any(side is None for side in sides):
            trips[str(size)] = None
            continue
        cost = sum((side for side in sides if side is not None), Decimal(0))
        trips[str(size)] = {
            "worst_mean_buy_plus_sell": num(cost),
            "with_taker_fees": num(2 * TAKER_BPS + cost),
            "with_taker_fees_paid_in_bnb": num(2 * TAKER_BNB_BPS + cost),
        }
    return {
        "coverage": coverage(found, refused),
        "spread_cost_bps": spread,
        "order_cost_bps": orders,
        "by_day": by_day,
        "round_trip_bps": trips,
        "put_forward": put_forward(found),
    }


def measure(root: Path, commit: str, say: Any = lambda _: None) -> dict[str, Any]:
    bodies: dict[str, list[bytes | None]] = {coin: [] for coin in COINS}
    refused: list[str | None] = []
    hashes = {}
    for day in DAYS:
        books, reason = checked_books(root / day.isoformat(), day)
        refused.append(reason)
        for coin in COINS:
            body = books.get(coin)
            bodies[coin].append(body)
            if body is not None:
                name = f"{day} {book_name(coin)}"
                hashes[name] = hashlib.sha256(body).hexdigest()
    if not hashes:
        raise ReadOnlyError("no recorder day verifies in the given folder")
    coins = {}
    for coin in COINS:
        coins[coin] = coin_report(measure_coin(coin, bodies.pop(coin)), refused)
        say(f"{coin}: measured")
    listing = json.dumps(hashes, sort_keys=True, separators=(",", ":"))
    return {
        "report": REPORT,
        "label": LABEL,
        "build_text": BUILD_TEXT,
        "days": [FIRST.isoformat(), LAST.isoformat()],
        "lines_per_day": LINES,
        "assumed_bps_a_side": str(ASSUMED_BPS),
        "maker_fee_bps": str(MAKER_BPS),
        "coins": coins,
        "book_files_sha256": hashes,
        "input_manifest_sha256": hashlib.sha256(listing.encode()).hexdigest(),
        "code_commit": commit,
    }


# ---- the report ---------------------------------------------------------------------

FIGURES = ("mean", "median", "p95", "p99")


def _show(value: Any) -> str:
    return "n/a" if value is None else str(value)


def _share(cell: Mapping[str, Any] | None) -> str:
    if cell is None or cell["percent"] is None:
        return "n/a"
    return f"{cell['count']:,} ({cell['percent']}%)"


def _reasons(counts: Mapping[str, int]) -> str:
    return "; ".join(f"{why} {n:,}" for why, n in counts.items()) or "none"


def coin_markdown(coin: str, c: Mapping[str, Any]) -> list[str]:
    cover, names = c["coverage"], [f"{s} {d}" for s, d in CELLS]
    lines = [
        f"## {coin}",
        "",
        f"### {coin} 1. Coverage (out of {LINES:,} lines a day)",
        "",
        *table(
            ("Day", "Used", "Not used, by reason", *(f"Minutes {n}" for n in CLASSES)),
            [
                (
                    day,
                    _share(d["used"]),
                    f"day not used: {d['not_verified']}"
                    if d["not_verified"]
                    else _reasons(d["not_used_by_reason"]),
                    *(f"{n:,}" for n in d["minutes"].values()),
                )
                for day, d in cover["days"].items()
            ],
        ),
        "Used lines skipped for an order, by size (USDT) and side:",
        "",
        *table(
            ("Day", *names),
            [
                (day, *(f"{d['skipped_by_size_and_side'][n]:,}" for n in names))
                for day, d in cover["days"].items()
            ],
        ),
        f"By reason: {_reasons(cover['skipped_by_reason'])}.",
        "",
        *table(
            ("Class", "Minutes", "Unusable lines inside"),
            [
                (
                    name,
                    f"{cover['minutes'][name]:,}",
                    _share(cover["unusable_lines_inside_class"][name]),
                )
                for name in CLASSES
            ],
        ),
        "Minutes with no used line directly before or after a fast or very fast "
        f"minute: {cover['empty_minutes_beside_a_fast_one']:,}.",
        "",
        f"### {coin} 2. Spread cost per side (bps)",
        "",
        *table(
            ("Class", "Lines", "Mean", "Median", "95th", "99th", "Largest"),
            [
                (
                    group,
                    f"{f['lines']:,}",
                    *(_show(f[k]) for k in (*FIGURES, "largest")),
                )
                for group, f in c["spread_cost_bps"].items()
            ],
        ),
        f"### {coin} 3. Order cost per side (bps, spread included)",
        "",
        *table(
            (
                "Class",
                "Size and side",
                "Lines",
                "Fits in first row",
                *(f"Best {k}" for k in FIGURES),
                *(f"Worst {k}" for k in FIGURES),
                "Mean bracket width",
            ),
            [
                (
                    group,
                    name,
                    f"{f['worst_case']['lines']:,}",
                    _share(f["fits_in_first_row"]),
                    *(_show(f["best_case"][k]) for k in FIGURES),
                    *(_show(f["worst_case"][k]) for k in FIGURES),
                    _show(f["mean_bracket_width"]),
                )
                for group, cells in c["order_cost_bps"].items()
                for name, f in cells.items()
            ],
        ),
        f"The {INFORMATION_SIZE} USDT size is information only.",
        "",
        f"### {coin} 4. By day",
        "",
        *table(
            ("Day", "Mean spread cost (bps)", "GAP lines"),
            [
                (day, _show(d["mean_spread_cost"]), _share(d["gap_lines"]))
                for day, d in c["by_day"].items()
            ],
        ),
        f"### {coin} 5. Beside the {ASSUMED_BPS} bps a side we assume (all lines)",
        "",
        *table(
            ("Size and side", "Worst-case mean", "Worst-case 95th", "Assumed"),
            [
                (n, _show(f["worst_case"]["mean"]), _show(f["worst_case"]["p95"]), 3)
                for n, f in c["order_cost_bps"]["all"].items()
            ],
        ),
        f"### {coin} 6. Round trip, market in and out (bps)",
        "",
        *table(
            ("Size", "Worst mean, buy + sell", "With taker fees", "Fees paid in BNB"),
            [
                (size, *(["n/a"] * 3 if trip is None else trip.values()))
                for size, trip in c["round_trip_bps"].items()
            ],
        ),
        f"For comparison only: a limit fill pays the maker fee of {MAKER_BPS} bps.",
        "",
    ]
    forward = c["put_forward"]
    value = forward["put_forward_bps"]
    lines += [
        f"### {coin} 7. The figure put forward",
        "",
        f"**{value} bps a side,** for the owner to accept or refuse."
        if value is not None
        else f"**Nothing is put forward.** Failed: {'; '.join(forward['failed'])}.",
        "",
        f"Rule: 95th percentile of the worst-case cost of {FORWARD_SIZE:,} USDT in "
        "fast, fast-incomplete and very fast minutes; the larger of buy and sell, "
        "rounded up to the next 0.5 bps.",
        "",
        f"Days with 90% or more lines usable: {forward['days_with_90_percent_usable']}.",
        "",
        *table(
            ("Side", "Fast minutes with a line", "Dates", "Unusable lines in them"),
            [
                (side, f"{s['minutes']:,}", s["dates"], _share(s["unusable_lines"]))
                for side, s in forward["fast_minutes"].items()
            ],
        ),
        *table(
            ("Without this day", "Figure (bps)"),
            [(d, _show(v)) for d, v in forward["figure_without_each_day"].items()],
        ),
    ]
    return lines


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    lines = [
        "# 6b: BTC and ETH spread and small-order cost",
        "",
        f"_{report['label']}_",
        "",
        f"USD-M perpetuals, {report['days'][0]} to {report['days'][1]} (UTC), one "
        "book picture every 5 seconds. The worst case is the cost of crossing the "
        "displayed book at one instant: a quote benchmark, not a fill. GAP and "
        "partial lines are skipped and counted, never filled. No trade, candle, "
        "signal or result was read. It changes nothing by itself: past studies, the "
        "10% cost cap and the 3 bps assumed for stops stay.",
        "",
        "**Put forward:** "
        + "; ".join(
            f"{coin} "
            + (
                "nothing"
                if c["put_forward"]["put_forward_bps"] is None
                else f"{c['put_forward']['put_forward_bps']} bps a side"
            )
            for coin, c in report["coins"].items()
        )
        + ".",
        "",
    ]
    for coin, c in report["coins"].items():
        lines += coin_markdown(coin, c)
    lines += [
        "## What this cannot show",
        "",
        "Limit-order fills, real stop slippage, delays between a signal and an "
        "order, our own order's effect beyond the listed size, other times, and "
        "other coins.",
        "",
        "The minute classes use later prices inside the minute: they describe, they "
        "do not predict. Percentiles are nearest rank.",
        "",
        f"- Build text: {report['build_text']}",
        f"- Input files sha256 ({len(report['book_files_sha256'])} book files, "
        f"each listed in the json): `{report['input_manifest_sha256']}`",
        f"- Code commit: `{report['code_commit']}`",
        f"- Report json sha256: `{digest}`",
        "",
    ]
    return "\n".join(lines)


# ---- the command --------------------------------------------------------------------


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "execution-costs",
        help="6b (#516): BTC and ETH spread and small-order cost from the recorder's"
        " daily book summaries, 2026-12-10 to 2026-12-23. Read-only.",
    )
    command.add_argument(
        "--data",
        type=Path,
        help="the folder with the pulled <day>/ summaries (default: where"
        " recorder-pull puts them)",
    )
    command.add_argument("--env-file", type=Path, default=Path(".env"))
    command.add_argument(
        "--out", type=Path, default=Path("research-output/execution-costs")
    )


def run_command(args: Any) -> int:
    root = args.data or default_dest(args.env_file)

    def work(commit: str) -> None:
        report = measure(root, commit, lambda text: print(text, flush=True))
        _, text = write_pair(args.out, REPORT, report, to_markdown)
        print(text)
        print(f"wrote {REPORT}.json and {REPORT}.md in the output folder")

    return guarded(work, (root, args.out))
