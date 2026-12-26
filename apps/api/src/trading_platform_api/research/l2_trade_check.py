"""``l2-free-pilot-v1``: the trade-check diagnostic, one run on one coin-day (#516).

Stage 1 stopped on BTCUSDT 2026-10-01 because only 55.85% of the trades passed the
trade check. This measures whether that rule is too strict or the book is wrong. The
text (issuecomment-8096960906) and the owner's approval with its one change
(issuecomment-8097249616) are pinned by hash.

The reader, the book and the trade rule are those of the stopped run, unchanged and
themselves pinned. No detector runs and no mid is saved. The report holds shares only:
no price, no direction, nothing by hour.
"""

from __future__ import annotations

import contextlib
import math
import shutil
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from fractions import Fraction
from itertools import tee
from pathlib import Path
from typing import Any

from trading_platform_api.research import l2_pilot1 as stage1
from trading_platform_api.research.l2_book import (
    ASK,
    BID,
    Book,
    Source,
    Trade,
    read_trades,
    read_updates,
)
from trading_platform_api.research.l2_day import END, STOP_EVERY, Integrity
from trading_platform_api.research.l2_pilot0 import (
    BOOK,
    ISSUE,
    KINDS,
    STUDY_ID,
    TRADES,
    Vendor,
    fetch,
    file_name,
    file_url,
    milliseconds,
    nearest_rank,
)
from trading_platform_api.research.l2_trade_check_synthetic import Made, make
from trading_platform_api.research.long_run import (
    check_code,
    is_running,
    low_priority,
    only_one,
)
from trading_platform_api.research.orderflow0_sources import (
    DATA_ENV,
    FLOOR_BYTES,
    check_space,
    data_dir,
)
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded_plain,
    write_pair,
)

REPORT = f"{STUDY_ID}-trade-check"
FOLDER = "trade-check"
TEXT = f"{ISSUE}#issuecomment-8096960906"
APPROVAL = f"{ISSUE}#issuecomment-8097249616"
TEXTS = {
    Path(
        "docs/research/data/l2-free-pilot-v1-trade-check.md"
    ): "a0f62bb86ca6a71be1ef9e180634588a5a0608de1886d4b808a9e72102c3208d",  # pragma: allowlist secret
    Path(
        "docs/research/data/l2-free-pilot-v1-trade-check-approval.md"
    ): "2713384f12b297f9453604d6fa09a5dd211d0ab6bb67e161913409ab908f9c46",  # pragma: allowlist secret
}
RUN_COMMIT = "d5d3196cf79a418806e917e8097a15d517d99332"  # pragma: allowlist secret
SOURCE = Path("apps/api/src/trading_platform_api/research")
# The reader and the book, and the trade rule, as they were in the stopped run.
SAME_CODE = {
    SOURCE
    / "l2_book.py": "552730d7b6cf28ae69fb3df67e57b5be11fb074c35b80728d703791e96e0736a",  # pragma: allowlist secret
    SOURCE
    / "l2_day.py": "9746ada65f4a43d7adf19abbd84a0d66e00fbd7e247538819b274a828f275347",  # pragma: allowlist secret
}

COIN, DAY = "BTCUSDT", date(2026, 10, 1)
BYTES = {BOOK: 796_135_847, TRADES: 24_112_509}  # the approval names these sizes
STOPPED_AT = "55.85"  # percent, all rows: the run's own figure

MILLISECOND = 1000
SHIFTS: tuple[int, ...] = (  # ms
    *(-2000, -1000, -500, -200, -100, -50, -20),
    0,
    *(20, 50, 100, 200, 500, 1000, 2000),
)
NONE = SHIFTS.index(0)
SOON = 5 * MILLISECOND  # T7
IN_STEP = 100  # ms
FAR_SHIFTS = (-2000, 2000)
HIGH, LOW, FALL = Fraction(90, 100), Fraction(70, 100), Fraction(30, 100)
RULE_LIMIT, OUTSIDE_LIMIT = Fraction(95, 100), Fraction(1, 100)
LEAST_ORDERS, LEAST_SHARE = 50_000, Fraction(10, 100)

STRICT = "Rule too strict"
WRONG = "Build wrong, or book and trades out of step"
UNCLEAR = "Unclear"

FEW = ("1", "2 to 5", "6 to 20", "more")
PER_UPDATE = ("none", "1", "2 to 5", "more")
TICKS = ("0", "1", "2", "3 to 5", "6 to 20", "more")
MORE = 21

Share = tuple[int, int]  # how many, of how many


# ---- the measurement ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Order:
    """Consecutive raw rows with one exchange time and one side."""

    time: int
    side: int
    first: int  # the key of the first row's price
    keys: tuple[int, ...]  # every row's


def orders(trades: Iterator[Trade]) -> Iterator[Order]:
    held: list[int] = []
    at = (-1, -1)
    for time_, side, key, _ in trades:
        if held and at == (time_, side):
            held.append(key)
            continue
        if held:
            yield Order(*at, held[0], tuple(held))
        held, at = [key], (time_, side)
    if held:
        yield Order(*at, held[0], tuple(held))


@dataclass
class TradeFile(Source):
    ids_back: int = 0  # rows whose id is not after the one before

    def lines(self) -> Iterator[list[bytes]]:
        seen = -1
        for cells in super().lines():
            try:
                number = int(cells[4])
            except ValueError:
                raise self.unreadable() from None
            self.ids_back += number <= seen
            seen = number
            yield cells


@dataclass
class Tally:
    """One shift's orders: the used ones, or all of them. Known book only."""

    orders: int = 0
    matched: int = 0
    ticks: Counter[int] = field(default_factory=Counter)  # MORE and beyond as one

    @property
    def match(self) -> Share:
        return self.matched, self.orders


@dataclass
class Figures:
    """Everything the tables are made of. Counts only."""

    rows: int = 0
    orders: int = 0
    updates: int = 0
    ids_back: int = 0
    first_rows: int = 0
    prices: Counter[int] = field(default_factory=Counter)  # orders by prices
    per_update: Counter[int] = field(default_factory=Counter)
    rule: dict[str, Share] = field(default_factory=dict)
    used: list[Tally] = field(default_factory=lambda: [Tally() for _ in SHIFTS])
    every: list[Tally] = field(default_factory=lambda: [Tally() for _ in SHIFTS])
    other_used: int = 0
    other_every: int = 0
    outside: int = 0  # rows at moments when the book is not known
    nearest: Counter[int] = field(default_factory=Counter)  # microseconds
    soon: Tally = field(default_factory=Tally)


RULES = ("all", "first", "later", "used")


@contextlib.contextmanager
def closed(*generators: Iterator[Any]) -> Iterator[None]:
    try:
        yield
    finally:
        for one in generators:
            if isinstance(one, Generator):
                one.close()


class Measure:
    def __init__(self, book_file: Source, trade_file: TradeFile) -> None:
        self.files = book_file, trade_file
        self.book = Book()
        self.found = Figures()
        self.rule = {name: Integrity() for name in RULES}
        self.tick = 1

    def _rows(self, order: Order, used: bool, last: int | None, next_: int) -> None:
        """What is counted by raw row, at no shift: the rule, T1 and T5."""
        found, at = self.found, order.time
        found.orders += 1
        found.rows += len(order.keys)
        found.prices[len(set(order.keys))] += 1
        away = next_ - at if last is None else min(at - last, next_ - at)
        found.nearest[away] += len(order.keys)
        for key in order.keys:
            price = abs(key)
            self.rule["all"].trade(at, price)
            if key != order.first:
                self.rule["later"].trade(at, price)
                continue
            found.first_rows += 1
            self.rule["first"].trade(at, price)
            if used:
                self.rule["used"].trade(at, price)

    def _known(
        self, shift: int, waiting: Sequence[Order], last: int, before: Sequence[Any]
    ) -> None:
        """The orders between two updates, against the book as the first of them left
        it (``before``) and as the second one has just left it."""
        found = self.found
        after = [side.best for side in self.book.sides]
        for number, order in enumerate(waiting):
            side, first = order.side, order.first
            best = before[side] if side in (ASK, BID) else None
            match = side in (ASK, BID) and first in (best, after[side])
            ticks = MORE if best is None else -(-abs(first - best) // self.tick)
            ticks = min(ticks, MORE)
            for tally in (found.every[shift], found.used[shift])[: 2 - bool(number)]:
                tally.orders += 1
                tally.matched += match
                tally.ticks[ticks] += 1
            if shift == NONE:
                other = before[1 - side] if side in (ASK, BID) else None
                at_other = other is not None and first == -other
                found.other_every += at_other
                if number == 0:
                    found.other_used += at_other
                    if order.time - last <= SOON:
                        found.soon.orders += 1
                        found.soon.matched += match

    def run(self, look: Callable[[], None]) -> Figures:
        book_file, trade_file = self.files
        trades = read_trades(trade_file)
        updates = read_updates(book_file)
        # Closed in every case: Windows cannot delete a file that is still open.
        with closed(trades, updates):
            streams = tee(orders(trades), len(SHIFTS))
            heads = [next(stream, None) for stream in streams]
            moved = [shift * MILLISECOND for shift in SHIFTS]
            due = [END if h is None else h.time + m for h, m in zip(heads, moved)]
            last: int | None = None
            for number, update in enumerate(updates, 1):
                now = update.time
                if number % STOP_EVERY == 0:
                    look()
                # Known from a snapshot up to the last row before the next one.
                known = last is not None and not update.snapshot
                if last is not None and update.snapshot:
                    for rule in self.rule.values():
                        rule.lost(last)
                before = [side.best for side in self.book.sides]
                taken: list[tuple[int, list[Order]]] = []
                here: list[Order] = []  # the orders of this interval at no shift
                for at, when in enumerate(due):
                    if when > now:
                        continue
                    waiting, head = [], heads[at]
                    while head is not None and head.time + moved[at] <= now:
                        waiting.append(head)
                        head = next(streams[at], None)
                    heads[at] = head
                    due[at] = END if head is None else head.time + moved[at]
                    taken.append((at, waiting))
                    if at == NONE:
                        here = waiting
                for place, order in enumerate(here):
                    self._rows(order, known and place == 0, last, now)
                    if not known:
                        self.found.outside += len(order.keys)
                if known:
                    self.found.per_update[len(here)] += 1
                self.book.apply(update)
                if last is None:
                    prices = [k for side in self.book.sides for k in side.sizes]
                    self.tick = math.gcd(*prices) or 1
                for rule in self.rule.values():
                    rule.quote(now, self.book)
                if known and last is not None:
                    for at, waiting in taken:
                        self._known(at, waiting, last, before)
                last = now
                self.found.updates = number
            if last is None:
                raise book_file.stop("no snapshot in the file")
            for rule in self.rule.values():
                rule.lost(last)
            rest = heads[NONE]
            while rest is not None:  # after the last book row
                self._rows(rest, False, last, END)
                self.found.outside += len(rest.keys)
                rest = next(streams[NONE], None)
        self.found.rule = {
            name: (rule.trades_good, rule.trades) for name, rule in self.rule.items()
        }
        self.found.ids_back = trade_file.ids_back
        return self.found


def percent(share: Share) -> str:
    """Two decimals, rounded as in the stopped run's message."""
    part, whole = share
    return f"{Decimal(part) / whole * 100:.2f}" if whole else "none"


def check_same(found: Figures, wanted: str = STOPPED_AT) -> None:
    """T2: the diagnostic measures what the run measured, or it stops."""
    seen = percent(found.rule["all"])
    if seen != wanted:
        raise ReadOnlyError(
            f"NOT_THE_SAME_MEASUREMENT: the approved rule gives {seen}% on all rows,"
            f" not {wanted}%. No table is shown and no report is written. Do not start"
            " it again: back to the owner"
        )


# ---- the verdict (section 3, with the owner's one change) -------------------------------


def verdict(found: Figures, least: int = LEAST_ORDERS) -> dict[str, Any]:
    match = {
        shift: Fraction(tally.matched, tally.orders)
        for shift, tally in zip(SHIFTS, found.used)
        if tally.orders
    }
    if 0 not in match:
        return {"verdict": UNCLEAR, "enough_orders": False, "highest_at_ms": None}
    # A tie goes to the shift nearest zero; of two as near, to the first in the list.
    peak = min(match, key=lambda shift: (-match[shift], abs(shift)))
    highest = match[peak]
    enough = all(
        found.used[SHIFTS.index(shift)].orders >= least
        and found.used[SHIFTS.index(shift)].orders >= LEAST_SHARE * found.orders
        for shift in (0, peak)
    )
    other = Fraction(found.other_used, found.used[NONE].orders)
    good, rows = found.rule["used"]
    outside = Fraction(found.outside, found.rows)
    strict = {
        "the highest match is within 100 ms of no shift": abs(peak) <= IN_STEP,
        "the match at no shift is at least 90%": match[0] >= HIGH,
        "the match at -2,000 and +2,000 ms is at least 30 points lower": all(
            shift in match and highest - match[shift] >= FALL for shift in FAR_SHIFTS
        ),
        "the rule gives at least 95% on first-price rows of used orders": (
            rows > 0 and Fraction(good, rows) >= RULE_LIMIT
        ),
        "the other side's match is below the match at no shift": other < match[0],
        "under 1% of trades lie outside the book's span": outside < OUTSIDE_LIMIT,
    }
    low = "the highest match is under 70%"
    wrong = {
        "the highest match is beyond 100 ms from no shift": abs(peak) > IN_STEP,
        low: highest < LOW,
        "the other side's match is at or above the match at no shift": (
            other >= match[0]
        ),
        "1% or more of trades lie outside the book's span": outside >= OUTSIDE_LIMIT,
    }
    if not enough:
        result = UNCLEAR
    elif any(met for name, met in wrong.items() if name != low):
        result = WRONG  # the owner's change: ``low`` alone is not enough
    elif all(strict.values()):
        result = STRICT
    else:
        result = UNCLEAR
    return {
        "verdict": result,
        "enough_orders": enough,
        "highest_at_ms": peak,
        "rule_too_strict_needs_all": strict,
        "build_wrong_needs_any": wrong,
    }


# ---- the report -----------------------------------------------------------------------


def buckets(counts: Mapping[int, int], names: Sequence[str]) -> dict[str, str]:
    """Shares by size: 0 (if named), 1, 2 (if named), up to 5, up to 20, more."""
    ends = {"none": 0, "0": 0, "1": 1, "2": 2, "2 to 5": 5, "3 to 5": 5, "6 to 20": 20}
    whole = sum(counts.values())
    shares, below = {}, -1
    for name in names:
        end = ends.get(name, max([*counts, 0]))
        part = sum(n for value, n in counts.items() if below < value <= end)
        shares[name] = percent((part, whole))
        below = max(below, end)
    return shares


def tables(found: Figures) -> dict[str, Any]:
    def by_shift(tallies: Sequence[Tally]) -> dict[str, Any]:
        return {
            str(shift): {
                "match": percent(tally.match),
                "ticks": buckets(tally.ticks, TICKS),
            }
            for shift, tally in zip(SHIFTS, tallies)
        }

    several = sum(n for prices, n in found.prices.items() if prices > 1)
    used, every = found.used[NONE], found.every[NONE]
    return {
        "T1": {
            "rows": found.rows,
            "orders": found.orders,
            "orders_with_more_than_one_price": percent((several, found.orders)),
            "later_price_rows": percent((found.rows - found.first_rows, found.rows)),
            "orders_by_prices": buckets(found.prices, FEW),
            "book_updates": found.updates,
            "orders_per_update_interval": buckets(found.per_update, PER_UPDATE),
            "rows_not_in_id_order": found.ids_back,
        },
        "T2": {name: percent(found.rule[name]) for name in RULES},
        "T3": {"used": by_shift(found.used), "all": by_shift(found.every)},
        "T4": {
            "used": percent((found.other_used, used.orders)),
            "all": percent((found.other_every, every.orders)),
        },
        "T5": {
            "trades_outside_the_known_span": percent((found.outside, found.rows)),
            "to_the_nearest_update_ms": {
                "median": milliseconds(nearest_rank(found.nearest, 50)),
                "95th": milliseconds(nearest_rank(found.nearest, 95)),
            },
        },
        "T6": {
            str(shift): {
                "used_orders": one.orders,
                "of_all_orders": percent((one.orders, found.orders)),
                "left_out_book_not_known": percent(
                    (found.orders - all_.orders, found.orders)
                ),
            }
            for shift, one, all_ in zip(SHIFTS, found.used, found.every)
        },
        "T7": {
            "match": percent(found.soon.match),
            "of_used_orders": percent((found.soon.orders, used.orders)),
        },
    }


def shares(values: Mapping[str, str]) -> str:
    return " / ".join(values.values())


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    t, v = report["tables"], report["result"]
    one, two, five = t["T1"], t["T2"], t["T5"]
    lines = [
        f"# {REPORT}: the trade-check diagnostic",
        "",
        "_Information only: no price, no direction, no detector, no ledger row_",
        "",
        f"**Result: {v['verdict']}**",
        "",
        f"BTCUSDT 2026-10-01, one run. The approved rule gives {two['all']}% on all raw"
        " rows, as in the stopped run. Every figure is a share in percent unless named"
        " otherwise.",
        "",
        "## T1. Orders and updates",
        "",
        "| | |",
        "|---|---|",
        f"| Raw trade rows | {one['rows']:,} |",
        f"| Orders | {one['orders']:,} |",
        f"| Orders with more than one price | {one['orders_with_more_than_one_price']} |",
        f"| Rows that are later-price rows | {one['later_price_rows']} |",
        f"| Orders by prices: {' / '.join(FEW)} | {shares(one['orders_by_prices'])} |",
        f"| Book updates | {one['book_updates']:,} |",
        f"| Update intervals by orders: {' / '.join(PER_UPDATE)} |"
        f" {shares(one['orders_per_update_interval'])} |",
        f"| Rows whose id is not after the one before | {one['rows_not_in_id_order']:,} |",
        "",
        "## T2. The approved rule at no shift, raw rows",
        "",
        "| Rows | Share |",
        "|---|---|",
        f"| All | {two['all']} |",
        f"| First-price rows of all orders | {two['first']} |",
        f"| Later-price rows | {two['later']} |",
        f"| **First-price rows of used orders** | {two['used']} |",
        "",
        "## T3. The match, and the distance to the best price just before",
        "",
    ]
    for name, label in (
        ("used", "Used orders"),
        ("all", "All orders, for information"),
    ):
        lines += [
            f"**{label}**",
            "",
            f"| Shift ms | Match | Ticks away: {' / '.join(TICKS)} |",
            "|---|---|---|",
            *(
                f"| {int(shift):+,} | {row['match']} | {shares(row['ticks'])} |"
                for shift, row in t["T3"][name].items()
            ),
            "",
        ]
    near = five["to_the_nearest_update_ms"]
    lines += [
        "## T4. The best price on the other side, no shift",
        "",
        f"Used orders {t['T4']['used']}; all orders {t['T4']['all']}, for information.",
        "",
        "## T5. The book's span",
        "",
        f"- Trades outside the known span: {five['trades_outside_the_known_span']}",
        "- From a trade to the nearest book update:"
        f" median {near['median']} ms, 95th percentile {near['95th']} ms",
        "",
        "## T6. Orders used",
        "",
        "| Shift ms | Used orders | Of all orders | Left out: book not known |",
        "|---|---|---|---|",
        *(
            f"| {int(shift):+,} | {row['used_orders']:,} | {row['of_all_orders']} |"
            f" {row['left_out_book_not_known']} |"
            for shift, row in t["T6"].items()
        ),
        "",
        "## T7. Used orders within 5 ms after their update (information only)",
        "",
        f"Match {t['T7']['match']}, on {t['T7']['of_used_orders']} of the used orders.",
        "",
        "## The verdict's conditions, all on used orders",
        "",
        f"- Highest match at: {v['highest_at_ms']} ms",
        f"- Enough used orders: {'yes' if v['enough_orders'] else 'no'}",
        "",
    ]
    for name, title in (
        ("rule_too_strict_needs_all", f"{STRICT} (all are needed)"),
        ("build_wrong_needs_any", f"{WRONG} (any; under 70% alone is not enough)"),
    ):
        lines += [f"**{title}**", ""]
        lines += [
            f"- {'met' if met else 'not met'}: {what}"
            for what, met in v.get(name, {}).items()
        ]
        lines += [""]
    lines += [
        "This changes no limit, no rule and no detector, and does not restart stage 1.",
        "",
        "## Where it comes from",
        "",
        f"- Text: {TEXT}; approval with one change: {APPROVAL}",
        f"- Code commit: `{report['code_commit']}`; reader, book and trade rule as in"
        f" `{RUN_COMMIT}`",
        *(
            f"- `{f['file']}`: {f['bytes']:,} bytes, sha256 `{f['sha256']}`, checksum"
            " checked, deleted after the run"
            for f in report["files"]
        ),
        f"- Report json sha256: `{digest}`",
        "",
        "Data: Tardis.dev, free first-of-month files.",
        "",
    ]
    return "\n".join(lines)


# ---- the one run ----------------------------------------------------------------------


def download(root: Path, tmp: Path, vendor: Vendor) -> list[dict[str, Any]]:
    for kind in KINDS:  # before 820 MB: is it still the approved file?
        name = file_name(kind, COIN, DAY)
        status, size = vendor.size(file_url(kind, COIN, DAY), name)
        if (status, size) != (200, BYTES[kind]):
            raise ReadOnlyError(
                f"NOT_THE_APPROVED_FILE: {name}: status {status}, {size} bytes instead"
                f" of {BYTES[kind]}"
            )
    check_space(root, FLOOR_BYTES + sum(BYTES.values()))
    entries = [fetch(vendor, tmp, kind, COIN, DAY) for kind in KINDS]
    for kind, entry in zip(KINDS, entries):
        if not entry["md5_checked"] or entry["bytes"] != BYTES[kind]:
            raise ReadOnlyError(
                f"CHECKSUM_FAILED: {entry['file']} could not be checked in full"
            )
    return entries


def watch(source: Source, say: Callable[[str], None]) -> Callable[[], None]:
    """A line for every tenth of the book file. Timings only."""
    started, shown = time.monotonic(), 0

    def look() -> None:
        nonlocal shown
        tenth = int(source.share_read * 10)
        if tenth > shown:
            shown = tenth
            took = stage1.clock_text(time.monotonic() - started)
            say(f"{tenth * 10}% of the book file read in {took}")

    return look


def run_once(
    root: Path, commit: str, vendor: Vendor, say: Callable[[str], None]
) -> str:
    """Download, measure, write the report, delete. Returns the report's text."""
    folder, tmp = root / FOLDER, root / "tmp" / FOLDER
    shutil.rmtree(tmp, ignore_errors=True)  # after a power cut
    if any((folder / f"{REPORT}.{kind}").exists() for kind in ("json", "md")):
        raise ReadOnlyError("ALREADY_DONE: the report exists. One run is approved")
    tmp.mkdir(parents=True)
    try:
        say("downloading both files")
        entries = download(root, tmp, vendor)
        paths = {kind: tmp / entry["file"] for kind, entry in zip(KINDS, entries)}
        book = Source(paths[BOOK], BOOK, COIN, DAY)
        say("reading them")
        found = Measure(book, TradeFile(paths[TRADES], TRADES, COIN, DAY)).run(
            watch(book, say)
        )
        check_same(found)
        report = {
            "study": STUDY_ID,
            "text": TEXT,
            "approval": APPROVAL,
            "texts_sha256": {path.name: sha for path, sha in TEXTS.items()},
            "code_commit": commit,
            "same_code_as": RUN_COMMIT,
            "coin": COIN,
            "day": DAY.isoformat(),
            "files": [{k: e[k] for k in ("file", "bytes", "sha256")} for e in entries],
            "tables": tables(found),
            "result": verdict(found),
        }
        _, text = write_pair(folder, REPORT, report, to_markdown)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if tmp.exists():
            say(
                "NOT DELETED: a raw file is still in tmp/trade-check; delete it by hand"
            )
    if tmp.exists():
        raise ReadOnlyError(
            "TEMP_NOT_DELETED: the report is written, a raw file is left"
        )
    say("both raw files are deleted")
    return text


# ---- the command ----------------------------------------------------------------------


def measure_made(made: Made, folder: Path) -> Figures:
    """The same measurement on SYNTHETIC files."""
    paths = make(made, folder)
    return Measure(
        Source(paths[BOOK], BOOK, COIN, DAY),
        TradeFile(paths[TRADES], TRADES, COIN, DAY),
    ).run(lambda: None)


SELF_CHECKS = (  # SYNTHETIC books whose answer is known
    ("a correct book", Made(), STRICT),
    ("a correct book, quote moves between updates", Made(moves=4), UNCLEAR),
    ("a book 2 s late", Made(late_ms=2000), WRONG),
    ("buys and sells swapped", Made(swapped=True), WRONG),
)
SELF_CHECK_ORDERS = 1000  # these books are small


def self_check(commit: str) -> None:
    print(f"code: this checkout, clean, at {commit}")
    print(f"texts: {len(TEXTS)} pinned texts; reader, book and rule as in {RUN_COMMIT}")
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        with only_one(folder / "self-check.lock"):
            if not is_running(folder / "self-check.lock"):
                raise ReadOnlyError("LOCK_FAILED: a second holder was let in")
        print("lock: taken, refused to a second holder, released")
        for what, made, wanted in SELF_CHECKS:
            found = measure_made(made, folder)
            seen = verdict(found, SELF_CHECK_ORDERS)["verdict"]
            print(f"SYNTHETIC, {what}: {seen}")
            if seen != wanted:
                raise ReadOnlyError(f"SELF_CHECK_FAILED: {what} should give: {wanted}")
        with contextlib.suppress(ReadOnlyError):
            check_same(found)
            raise AssertionError("another share than the stopped run's was accepted")
        print(f"a rule share other than {STOPPED_AT}% is refused")
    print(f"priority: {low_priority()}")
    print("self-check passed. Nothing was downloaded, and no real data was read")


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "l2-pilot-trade-check",
        help="l2-free-pilot-v1 (#516): the approved trade-check diagnostic, one run on"
        " BTCUSDT 2026-10-01 only. Shares only.",
    )
    command.add_argument("--checkout", type=Path, help="the run's own checkout")
    command.add_argument("--commit", default="", help="its full 40-character commit")
    command.add_argument(
        "--data",
        type=Path,
        help=f"Full path (default: {STUDY_ID} inside {DATA_ENV}, or --env-file)",
    )
    command.add_argument("--env-file", type=Path, default=Path(".env"))
    command.add_argument(
        "--self-check",
        action="store_true",
        help="try everything on synthetic data, and end. Contacts nobody",
    )


def run_command(args: Any, vendor: Vendor | None = None) -> int:
    """Exit 0: the report is written; 2: refused or stopped; 3: Ctrl+C."""
    stopped = False

    def say(text: str) -> None:
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}", flush=True)

    def work() -> None:
        nonlocal stopped
        if args.checkout is None:
            raise ReadOnlyError("WRONG_CODE: give the run's own checkout: --checkout")
        check_code(args.checkout, args.commit)
        stage1.check_texts(args.checkout, {**stage1.TEXTS, **TEXTS, **SAME_CODE})
        if args.self_check:
            self_check(args.commit)
            return
        root = data_dir(args.data, args.env_file)
        if args.data is None:
            root = root / STUDY_ID
            root.mkdir(exist_ok=True)
        with only_one(root / "trade-check.lock"):
            say(f"code {args.commit}; priority {low_priority()}")
            try:
                text = run_once(root, args.commit, vendor or Vendor(), say)
            except KeyboardInterrupt:
                say("stopped by hand: both raw files are deleted, no report is written")
                stopped = True
                return
        print(text)
        print(f"wrote {REPORT}.json and .md in the data folder, in {FOLDER}")

    code = guarded_plain(work, (args.data, args.checkout))
    return 3 if stopped else code
