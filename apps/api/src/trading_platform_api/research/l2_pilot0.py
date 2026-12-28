"""l2-free-pilot-v1, stage 0: the terms gate, the two-day BTCUSDT probe and the
size projection (#516).

Approved text: ``docs/research/data/l2-free-pilot-v1-prereg.md``
(issuecomment-7993440803, with the owner's change of issuecomment-7993782833;
hash pinned here). Information only: no price move, detector, event count or
verdict, and no ledger row. Stages 1 and 2 are not built.

1. **Terms.** Nothing is requested from the vendor until the operator has read
   its terms, posted one line on #516, and passed that comment's address.
2. **Sizes.** Headers only (``HEAD``) for every first-of-month file of the seven
   coins: its HTTP status and size, and so each coin's first day.
3. **Probe.** BTCUSDT's earliest and latest pilot days, one raw day at a time:
   download, checksum, read, manifest line, delete. It measures the columns, the
   reach of the nearest 1,000 levels at every snapshot, the update gap, the
   vendor's delay, the sizes and the time.
4. **Projection** for the offered days, against the text's limits of 10 days and
   500 GB.

The counting of missing files, the reach and the extra file facts follow Fable's
review of the first report (issuecomment-8030261518, sections 1, 3 and 6).

Free files only: no account, no key, no payment.
"""

from __future__ import annotations

import base64
import binascii
import gzip
import hashlib
import json
import re
import shutil
import sys
import time
import zlib
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api.research.execution_counts import share, shown, table
from trading_platform_api.research.orderflow0_sources import (
    DATA_ENV,
    MAX_THROTTLED,
    RETRY_DELAYS,
    _quiet_http,
    append_manifest,
    check_space,
    data_dir,
    write_json,
)
from trading_platform_api.research.provenance import run_git
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)

STUDY_ID = "l2-free-pilot-v1"
REPORT = f"{STUDY_ID}-stage0"
LABEL = "PILOT, information only: no verdict, no ledger row, no price move computed"
ISSUE = "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516"
PREREG = f"{ISSUE}#issuecomment-7993440803"
OWNER_ANSWER = f"{ISSUE}#issuecomment-7993782833"
REVIEW = f"{ISSUE}#issuecomment-8030261518"
REPLACES = f"{ISSUE}#issuecomment-8029880979"
WHY_REPLACED = (
    "it counted 182 files for days before a coin existed, each as large as the"
    " largest file, so its stop for time was wrong; and it judged near-book"
    " coverage by the furthest price, which one stray order can move"
)
PREREG_PATH = Path("docs/research/data/l2-free-pilot-v1-prereg.md")
PREREG_SHA256 = "b03a14ea3edd306889969d1a554bcf1f369fac0c13bbc5ae1a03793e3a92c757"  # pragma: allowlist secret
TERMS = "https://docs.tardis.dev/legal/terms-of-service"
TERMS_COMMENT = re.compile(re.escape(ISSUE) + r"#issuecomment-\d{6,}")

# ---- section 1: the data ------------------------------------------------------------
DATASETS = "https://datasets.tardis.dev/v1/binance-futures"
EXCHANGE = "binance-futures"
BOOK, TRADES = "incremental_book_L2", "trades"
KINDS = (BOOK, TRADES)
COINS = (
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "DOGEUSDT",
    "XAUUSDT",
)
PROBE_COIN = "BTCUSDT"
DAYS = tuple(date(y, m, 1) for y in range(2020, 2027) for m in range(1, 13))  # 84
SUBSET_MONTHS = (1, 4, 7, 10)  # section 8's fixed subset, the owner's other choice
# What the vendor documents; anything else stops the pilot before stage 1.
COLUMNS = {
    BOOK: "exchange,symbol,timestamp,local_timestamp,is_snapshot,side,price,amount",
    TRADES: "exchange,symbol,timestamp,local_timestamp,id,side,price,amount",
}
SIDES = {BOOK: {b"bid", b"ask"}, TRADES: {b"buy", b"sell", b"unknown"}}

# ---- sections 2, 4 and 8 ------------------------------------------------------------
NEAR_BOOK_PERCENT = Decimal("0.25")
SNAPSHOT_LEVELS = 1000  # the exchange's snapshot limit (section 11, point 6)
GAP_FLAG_US = 250_000
MAX_WALL_DAYS = Decimal(10)
MAX_BYTES = 500 * 10**9
# An assumption of this build, not of the text: stage 1 rebuilds the book, runs
# three detectors, repeats them with shifted trades and two other level sizes, so
# its processing is projected at five times the probe's plain reading.
STAGE1_WORK = 5
# What the review expects without the 91 not-offered coin-days: coin-days and GB.
# A difference is reported; it decides nothing.
EXPECTED = {
    "all_days": (497, Decimal("153.5")),
    "january_april_july_october": (164, Decimal("45.7")),
}
NAMED_FILE = ("XAUUSDT", date(2026, 1, 1))  # before the contract's reported listing
EMPTY_BYTES = 100  # a file with no data is an empty gzip of about 20 bytes
MAX_LISTED = 40  # files named in the markdown; the json has all
UNANSWERED_IN_A_ROW = 5  # then the vendor is down, not a file missing
PAUSE = 0.25  # seconds between requests
LONGEST_WAIT = 600.0  # seconds; a vendor that asks for more is asked nothing more


def file_name(kind: str, coin: str, day: date) -> str:
    return f"{coin}-{kind}-{day.isoformat()}.csv.gz"


def file_url(kind: str, coin: str, day: date) -> str:
    return f"{DATASETS}/{kind}/{day:%Y/%m/%d}/{coin}.csv.gz"


def check_terms(comment: str | None) -> str:
    """The posted line's address, or a refusal before any request."""
    if not comment or not TERMS_COMMENT.fullmatch(comment):
        raise ReadOnlyError(
            f"TERMS_NOT_CONFIRMED: read {TERMS}, post one line on #516 confirming"
            " personal research use, then pass that comment's address with"
            " --terms-comment. Nothing was requested from the vendor"
        )
    return comment


def check_text(repo: Path) -> None:
    text = (repo / PREREG_PATH).read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(text).hexdigest() != PREREG_SHA256:
        raise ReadOnlyError("PROTOCOL_CHANGED: not the approved text")


# ---- the vendor ---------------------------------------------------------------------

Status = int | str  # an HTTP status, or the kind of failure when there was none


class NoAnswer(ReadOnlyError):
    """Every retry ended in a rate limit, a server error or no response."""

    def __init__(self, name: str, status: Status) -> None:
        kind = f"HTTP {status}" if isinstance(status, int) else status
        super().__init__(f"DOWNLOAD_STOPPED on {name}: {kind}")
        self.status = status


class Blocked(ReadOnlyError):
    """The vendor's rate limit asks for a long wait. It is respected: no more requests."""

    def __init__(self, name: str, until: datetime | None) -> None:
        when = (
            f"until {until:%Y-%m-%d %H:%M} UTC"
            if until
            else "and gives no date: ask again on another day"
        )
        super().__init__(f"BLOCKED on {name}: HTTP 429, the vendor asks to wait {when}")
        self.until = until


def wait_asked(response: httpx.Response, now: datetime) -> float | None:
    """The seconds of a Retry-After header, which may also be a date."""
    text = response.headers.get("retry-after", "").strip()
    if text.isdigit():
        return float(text)
    try:
        when = parsedate_to_datetime(text)
    except ValueError:
        return None
    when = when if when.tzinfo else when.replace(tzinfo=UTC)
    return max((when - now).total_seconds(), 0.0)


class NotOffered(ReadOnlyError):
    def __init__(self, name: str, status: int) -> None:
        super().__init__(f"NOT_OFFERED: {name}: HTTP {status}")
        self.status = status


@dataclass
class Vendor:
    """Keyless requests with bounded retries. Messages name the file only."""

    transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    now: Callable[[], datetime] = lambda: datetime.now(UTC)

    def _tries(self, once: Callable[[], httpx.Response], name: str) -> httpx.Response:
        failures = throttled = 0
        problem: Status
        while True:
            self.sleep(PAUSE)
            try:
                with _quiet_http():
                    response = once()
                problem = response.status_code
                if response.status_code == 429:
                    now = self.now()
                    wait = wait_asked(response, now)
                    if wait is not None and wait > LONGEST_WAIT:
                        raise Blocked(name, now + timedelta(seconds=wait))
                    if throttled < MAX_THROTTLED:
                        throttled += 1
                        self.sleep(60.0 if wait is None else wait)
                        continue
                if response.status_code < 500 and response.status_code != 429:
                    return response
            except httpx.HTTPError as exc:
                problem = type(exc).__name__
            if failures == len(RETRY_DELAYS):
                raise NoAnswer(name, problem)
            self.sleep(RETRY_DELAYS[failures])
            failures += 1

    def _client(self) -> httpx.Client:
        return httpx.Client(
            transport=self.transport, timeout=120.0, follow_redirects=True
        )

    def size(self, url: str, name: str) -> tuple[Status, int | None]:
        """(status, compressed bytes) from the headers alone. A rate limit, a
        server error or a timeout that outlasts the retries is a status too."""

        def once() -> httpx.Response:
            with self._client() as http:
                return http.head(url)

        try:
            response = self._tries(once, name)
        except NoAnswer as exc:
            return exc.status, None
        length = response.headers.get("content-length", "")
        return response.status_code, int(length) if length.isdigit() else None

    def download(self, url: str, name: str, target: Path) -> httpx.Response:
        """The bytes exactly as sent: a .csv.gz stays compressed even when the
        server also calls that a content encoding."""

        def once() -> httpx.Response:
            with self._client() as http, http.stream("GET", url) as response:
                if response.status_code == 200:
                    with target.open("wb") as handle:
                        for chunk in response.iter_raw(1 << 20):
                            handle.write(chunk)
                return response

        return self._tries(once, name)


def stated_md5(response: httpx.Response) -> str | None:
    """The whole file's MD5 as lower-case hex, when a response states one."""
    for one in (*response.history, response):
        for header in ("x-md5", "x-amz-meta-md5", "etag"):
            text = one.headers.get(header, "").strip().strip('"')
            if re.fullmatch(r"[0-9a-fA-F]{32}", text):
                return text.lower()
            try:
                raw = base64.b64decode(text, validate=True)
            except (binascii.Error, ValueError):
                continue
            if len(raw) == 16:
                return raw.hex()
    return None


# ---- sizes of every file ------------------------------------------------------------


# coin -> data type -> day -> [status, compressed bytes or None]
Listing = Mapping[str, Mapping[str, Mapping[str, Sequence[Any]]]]


def read_sizes(
    vendor: Vendor,
    say: Callable[[str], None] = lambda _: None,
    wanted: Mapping[str, Sequence[date]] | None = None,
) -> dict[str, dict[str, dict[str, list[Any]]]]:
    """The status and size of every file, as the vendor's headers give them; or of the
    ``wanted`` days alone, where a rate limit that lasts ends the reading."""
    found: dict[str, dict[str, dict[str, list[Any]]]] = {}
    unanswered = 0
    for coin, days in (wanted or dict.fromkeys(COINS, DAYS)).items():
        found[coin] = {}
        for kind in KINDS:
            files = found[coin][kind] = {}
            for day in days:
                name = file_name(kind, coin, day)
                status, size = vendor.size(file_url(kind, coin, day), name)
                if wanted is not None and status == 429:
                    raise Blocked(name, None)
                answered = isinstance(status, int) and status != 429 and status < 500
                unanswered = 0 if answered else unanswered + 1
                if unanswered == UNANSWERED_IN_A_ROW:
                    raise ReadOnlyError(
                        f"VENDOR_NOT_ANSWERING: {unanswered} files in a row, the last"
                        f" {name}: {status}. Run the same command later"
                    )
                files[day.isoformat()] = [status, size]
        say(f"{coin}: sizes read")
    return found


def sized(file: Sequence[Any]) -> bool:
    """The file is offered and holds data."""
    status, size = file
    return status == 200 and size is not None and size >= EMPTY_BYTES


@dataclass(frozen=True)
class Offer:
    """One coin's days, by the review's section 1."""

    first_day: date | None  # the earliest day with both files offered
    planned: tuple[date, ...]
    not_offered: tuple[date, ...]  # listed, and in no total
    # (data type, day, status, size) of files that keep the cautious filler
    unsized: tuple[tuple[str, date, Status, int | None], ...]


def offer(files: Mapping[str, Mapping[str, Sequence[Any]]]) -> Offer:
    """A file is "not offered" when the server answers with a client error (4xx,
    not 429) on a day before the coin's first sized file. Its day leaves the plan.
    Every other file without a size stays in the plan and keeps the filler."""

    def at(kind: str, day: date) -> Sequence[Any]:
        return files[kind][day.isoformat()]

    first_sized = next((d for d in DAYS if any(sized(at(k, d)) for k in KINDS)), None)

    def absent(kind: str, day: date) -> bool:
        status = at(kind, day)[0]
        refused = isinstance(status, int) and 400 <= status < 500 and status != 429
        return refused and (first_sized is None or day < first_sized)

    gone = tuple(d for d in DAYS if any(absent(k, d) for k in KINDS))
    planned = tuple(d for d in DAYS if d not in gone)
    return Offer(
        next((d for d in DAYS if all(sized(at(k, d)) for k in KINDS)), None),
        planned,
        gone,
        tuple(
            (kind, day, at(kind, day)[0], at(kind, day)[1])
            for day in planned
            for kind in KINDS
            if not sized(at(kind, day))
        ),
    )


def probe_days(listing: Listing) -> tuple[date, date]:
    files = listing[PROBE_COIN]
    there = [d for d in DAYS if all(sized(files[k][d.isoformat()]) for k in KINDS)]
    if len(there) < 2:
        raise ReadOnlyError(f"fewer than two {PROBE_COIN} days are offered")
    return there[0], there[-1]


# ---- reading one file ---------------------------------------------------------------


@dataclass
class Gaps:
    """Gaps between the times of successive updates, in microseconds."""

    counts: Counter[int] = field(default_factory=Counter)
    backward: int = 0
    last: int | None = None

    def add(self, at: int) -> None:
        if self.last is not None:
            if at < self.last:
                self.backward += 1
                return
            if at > self.last:
                self.counts[at - self.last] += 1
        self.last = at


def nearest_rank(counts: Mapping[int, int], percent: int) -> int | None:
    """The value at position ceil(n x percent / 100) of the counted values."""
    total = sum(counts.values())
    rank = max(-(-total * percent // 100), 1)
    for value in sorted(counts):
        rank -= counts[value]
        if rank <= 0:
            return value
    return None


def milliseconds(microseconds: int | None) -> str | None:
    return None if microseconds is None else f"{Decimal(microseconds) / 1000:.3f}"


def snapshot_figures(
    at: int, levels: Mapping[bytes, Mapping[bytes, bytes]]
) -> dict[str, Any]:
    """Per side: the occupied levels, how far the 1,000 nearest the mid reach, and
    how many lie within 0.25% of it. Percentages and counts only, never a price.

    Coverage is claimed only when both sides have 1,000 levels and they reach
    0.25%: with fewer, the furthest one may be a stray order."""
    prices = {
        side: [Decimal(p.decode()) for p, amount in book.items() if amount.strip(b"0.")]
        for side, book in levels.items()
    }
    bids, asks = prices[b"bid"], prices[b"ask"]
    figures: dict[str, Any] = {
        "at": moment(at),
        "bid_levels": len(bids),
        "ask_levels": len(asks),
        "reach_of_nearest_1000_percent": {"bid": None, "ask": None},
        "levels_within_0.25_percent": {"bid": None, "ask": None},
        "covers_near_book": "no",
    }
    if not bids or not asks:
        return figures
    mid = (max(bids) + min(asks)) / 2
    reaches = []
    for name, side in (("bid", bids), ("ask", asks)):
        away = sorted(abs(price - mid) / mid * 100 for price in side)
        reaches.append(away[:SNAPSHOT_LEVELS][-1])
        figures["reach_of_nearest_1000_percent"][name] = f"{reaches[-1]:.4f}"
        figures["levels_within_0.25_percent"][name] = sum(
            far <= NEAR_BOOK_PERCENT for far in away
        )
    if min(reaches) >= NEAR_BOOK_PERCENT:
        enough = min(len(bids), len(asks)) >= SNAPSHOT_LEVELS
        figures["covers_near_book"] = "yes" if enough else "fewer than 1,000 levels"
    return figures


def moment(microseconds: int) -> str:
    seconds, rest = divmod(microseconds, 10**6)
    return f"{datetime.fromtimestamp(seconds, UTC):%Y-%m-%dT%H:%M:%S}.{rest:06d}Z"


@dataclass
class Lines:
    """A gzip CSV's lines, with the uncompressed bytes counted."""

    path: Path
    size: int = 0

    def __iter__(self) -> Iterator[bytes]:
        try:
            with gzip.open(self.path, "rb") as handle:
                for line in handle:
                    self.size += len(line)
                    yield line
        except (OSError, EOFError, zlib.error):
            raise ReadOnlyError(f"{self.path.name}: not a readable gzip file") from None


def read_file(path: Path, kind: str, coin: str, day: date) -> dict[str, Any]:
    """One pass over a day file: its format, the vendor's delay, and for the book
    its snapshots and update gap, for trades how many are grouped. A plain book is kept up to date only so that the time measured
    is that of a rebuild; nothing about its prices is reported."""
    lines = Lines(path)
    stream = iter(lines)
    header = next(stream, b"").decode("utf-8", "replace").rstrip("\r\n")
    differs: list[str] = []
    if header != COLUMNS[kind]:
        differs.append(f"columns: {header[:200] or 'the file is empty'}")
    found: dict[str, Any] = {"columns": header.split(","), "rows": 0}
    if differs:  # nothing can be read by position
        return found | {"format_differs": differs, "uncompressed_bytes": lines.size}
    rows = bad = early = local_back = no_id = repeats = 0
    first_local = last_local = 0
    names: set[tuple[bytes, bytes]] = set()
    sides: Counter[bytes] = Counter()
    gaps = Gaps()
    # Rows come in batches that share both times, so times are read once a batch.
    delays: Counter[int] = Counter()  # receive time less exchange time, by row
    batch = at = local = 0
    batch_times: tuple[bytes, bytes] | None = None
    shared: Counter[int] = Counter()  # update rows per exchange time
    update_at, update_rows = -1, 0
    last_trade: tuple[bytes, bytes, bytes] | None = None
    snapshots: list[dict[str, Any]] = []
    book: dict[bytes, dict[bytes, bytes]] = {b"bid": {}, b"ask": {}}
    opening: dict[bytes, dict[bytes, bytes]] | None = None  # the snapshot being read
    opened_local = b""
    is_book = kind == BOOK
    allowed = SIDES[kind]
    for line in stream:
        cells = line.rstrip(b"\r\n").split(b",")
        rows += 1
        if len(cells) != 8 or cells[5] not in allowed:
            bad += 1
            continue
        exchange, symbol, at_text, local_text, fifth, side, price, amount = cells
        if batch_times != (at_text, local_text):
            try:
                times = int(at_text), int(local_text)
            except ValueError:
                bad += 1
                continue
            if batch:
                delays[local - at] += batch
            (at, local), batch, batch_times = times, 0, (at_text, local_text)
            first_local = first_local or local
            local_back += local < last_local
            last_local = max(last_local, local)
        batch += 1
        names.add((exchange, symbol))
        sides[side] += 1
        if not is_book:
            no_id += not fifth
            gaps.add(at)
            trade = (at_text, side, price)
            repeats += trade == last_trade
            last_trade = trade
            continue
        if fifth == b"true":
            if opening is None or local_text != opened_local:  # a new snapshot
                if opening is not None:
                    snapshots.append(snapshot_figures(int(opened_local), opening))
                opening, opened_local = {b"bid": {}, b"ask": {}}, local_text
                book = {b"bid": {}, b"ask": {}}
            opening[side][price] = amount
            book[side][price] = amount
            continue
        if fifth != b"false":
            bad += 1
            continue
        if opening is not None:
            snapshots.append(snapshot_figures(int(opened_local), opening))
            opening = None
        elif not snapshots:
            early += 1  # before the first snapshot: skipped, as documented
            continue
        if at != update_at:
            if update_rows:
                shared[update_rows] += 1
            update_at, update_rows = at, 0
            gaps.add(at)
        update_rows += 1
        if amount.strip(b"0.") == b"":
            book[side].pop(price, None)
        else:
            book[side][price] = amount
    if opening is not None:
        snapshots.append(snapshot_figures(int(opened_local), opening))
    if batch:
        delays[local - at] += batch
    if update_rows:
        shared[update_rows] += 1
    if bad:
        differs.append(f"{bad} rows do not have the documented fields")
    if names != {(EXCHANGE.encode(), coin.encode())}:
        differs.append("another exchange or symbol is in the file")
    start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 10**6
    if rows and not start <= first_local <= last_local < start + 86_400 * 10**6:
        differs.append("its times are not microseconds of that UTC day")
    if is_book and not snapshots:
        differs.append("no snapshot row")
    median = nearest_rank(gaps.counts, 50)
    found |= {
        "rows": rows,
        "uncompressed_bytes": lines.size,
        "format_differs": differs,
        "sides": {side.decode(): n for side, n in sorted(sides.items())},
        "first_local_time": moment(first_local) if rows else None,
        "last_local_time": moment(last_local) if rows else None,
        "local_times_going_back": local_back,
        "exchange_times_going_back": gaps.backward,
        "delay_ms": {
            "median": milliseconds(nearest_rank(delays, 50)),
            "p95": milliseconds(nearest_rank(delays, 95)),
        },
        "rows_received_before_their_exchange_time": sum(
            n for delay, n in delays.items() if delay < 0
        ),
    }
    if not is_book:
        pairs = max(sides.total() - 1, 0)
        return found | {
            "rows_without_id": no_id,
            "same_time_side_and_price_as_the_trade_before": share(repeats, pairs),
        }
    updates = sum(size * times for size, times in shared.items())
    return found | {
        "rows_before_first_snapshot": early,
        "snapshots": snapshots,
        "update_gap_ms": {
            name: milliseconds(nearest_rank(gaps.counts, percent))
            for name, percent in (
                ("median", 50),
                ("p95", 95),
                ("p99", 99),
                ("largest", 100),
            )
        },
        "rows_per_exchange_time": {
            "exchange_times": shared.total(),
            "mean": f"{Decimal(updates) / shared.total():.1f}" if updates else None,
            "median": nearest_rank(shared, 50),
            "p95": nearest_rank(shared, 95),
            "largest": nearest_rank(shared, 100),
        },
        "median_gap_over_250_ms": median is not None and median > GAP_FLAG_US,
    }


# ---- one probe day ------------------------------------------------------------------


def peak_memory() -> int | None:
    """This process's peak resident bytes so far; None when the system hides it."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        ask = kernel.K32GetProcessMemoryInfo
        ask.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        done = ask(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
        return int(counters.PeakWorkingSetSize) if done else None
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def digests(path: Path) -> tuple[str, str]:
    sha, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            sha.update(block)
            md5.update(block)
    return sha.hexdigest(), md5.hexdigest()


def fetch(vendor: Vendor, tmp: Path, kind: str, coin: str, day: date) -> dict[str, Any]:
    """One raw file, checked against the vendor's own length and MD5 where it
    states them; one more download on a mismatch, then a refusal."""
    name = file_name(kind, coin, day)
    target = tmp / name
    for _ in range(2):
        started = vendor.clock()
        response = vendor.download(file_url(kind, coin, day), name, target)
        seconds = vendor.clock() - started
        if response.status_code != 200:
            raise NotOffered(name, response.status_code)
        size = target.stat().st_size
        sha, md5 = digests(target)
        stated, length = stated_md5(response), response.headers.get("content-length")
        if (stated or md5) == md5 and (length or str(size)) == str(size):
            return {
                "file": name,
                "bytes": size,
                "sha256": sha,
                "md5_checked": stated is not None,
                "download_seconds": round(seconds, 2),
            }
    raise ReadOnlyError(f"CHECKSUM_FAILED: {name} differs from what the vendor states")


def probe_day(
    root: Path,
    vendor: Vendor,
    day: date,
    commit: str,
    say: Callable[[str], None] = lambda _: None,
) -> dict[str, Any]:
    """One raw day: download, sha256, read, manifest line, delete. A finished day
    of the same code is not downloaded again."""
    done = root / "results" / f"stage0-{PROBE_COIN}-{day.isoformat()}.json"
    if done.is_file():
        stored: dict[str, Any] = json.loads(done.read_text("utf-8"))
        if stored.get("code_commit") == commit:
            return stored
    tmp = root / "tmp" / "stage0"
    shutil.rmtree(tmp, ignore_errors=True)  # only this command's unfinished files
    tmp.mkdir(parents=True)
    result: dict[str, Any] = {"day": day.isoformat(), "code_commit": commit}
    try:
        for kind in KINDS:
            check_space(root)
            entry = fetch(vendor, tmp, kind, PROBE_COIN, day)
            say(f"{entry['file']}: {entry['bytes']:,} bytes, reading")
            path = tmp / entry["file"]
            started = vendor.clock()
            read = read_file(path, kind, PROBE_COIN, day)
            seconds = round(vendor.clock() - started, 2)
            result[kind] = entry | {"processing_seconds": seconds} | read
            result[kind]["process_peak_memory_bytes"] = peak_memory()
            append_manifest(
                root,
                PROBE_COIN,
                {"stage": 0, "day": day.isoformat(), "kind": kind, "rows": read["rows"]}
                | {k: entry[k] for k in ("file", "bytes", "sha256")}
                | {"code_commit": commit},
            )
            path.unlink()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if tmp.exists():
        raise ReadOnlyError("TEMP_NOT_DELETED: a raw file is still in the tmp folder")
    write_json(done, result)
    return result


# ---- the projection -----------------------------------------------------------------


def project(listing: Listing, probes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The offered days of the seven coins, from the vendor's own file sizes and
    the probe's slower figures. A file that should have a size but has none is
    taken as large as the larger probe file of its type."""
    largest = {kind: max(probe[kind]["bytes"] for probe in probes) for kind in KINDS}
    offers = {coin: offer(listing[coin]) for coin in COINS}

    def slower(figure: str) -> Decimal:
        """Seconds per compressed byte on the slower of the two probe days."""
        return max(
            sum(Decimal(str(probe[kind][figure])) for kind in KINDS)
            / sum(probe[kind]["bytes"] for kind in KINDS)
            for probe in probes
        )

    download, reading = slower("download_seconds"), slower("processing_seconds")

    def plan(name: str, months: Sequence[int]) -> dict[str, Any]:
        total = days = unsized = left_out = 0
        per_coin = {}
        for coin, found in offers.items():
            there = [d for d in found.planned if d.month in months]
            left_out += sum(d.month in months for d in found.not_offered)
            size = 0
            for day in there:
                for kind in KINDS:
                    file = listing[coin][kind][day.isoformat()]
                    unsized += not sized(file)
                    size += file[1] if sized(file) else largest[kind]
            per_coin[coin] = {"days": len(there), "bytes": size}
            total, days = total + size, days + len(there)
        fetching = total * download / 86_400
        once = total * reading / 86_400
        wall = fetching + once * STAGE1_WORK
        limit = None  # the factor at which this plan reaches 10 days, rounded down
        if once:
            limit = (max(MAX_WALL_DAYS - fetching, Decimal(0)) / once).quantize(
                Decimal("0.1"), rounding=ROUND_DOWN
            )
        expected_days, expected_gb = EXPECTED[name]
        gb = (Decimal(total) / 10**9).quantize(Decimal("0.1"))
        return {
            "coin_days": days,
            "not_offered_coin_days": left_out,
            "bytes": total,
            "files_without_a_stated_size": unsized,
            "download_days": f"{fetching:.2f}",
            "processing_days": f"{once * STAGE1_WORK:.2f}",
            "wall_days": f"{wall:.2f}",
            "factor_at_10_days": None if limit is None else str(limit),
            "over_500_gb": total > MAX_BYTES,
            "over_10_days": wall > MAX_WALL_DAYS,
            "per_coin": per_coin,
            "check": {
                "expected_coin_days": expected_days,
                "expected_gb": str(expected_gb),
                "coin_days_difference": days - expected_days,
                "gb_difference": str(gb - expected_gb),
            },
        }

    return {
        "all_days": plan("all_days", range(1, 13)),
        "january_april_july_october": plan("january_april_july_october", SUBSET_MONTHS),
        "assumed_stage1_work_times_reading": STAGE1_WORK,
        "download_mb_per_second": f"{1 / download / 10**6:.2f}" if download else None,
        "reading_mb_per_second": f"{1 / reading / 10**6:.2f}" if reading else None,
    }


def offers_report(listing: Listing) -> dict[str, Any]:
    found = {}
    for coin in COINS:
        one = offer(listing[coin])
        found[coin] = {
            "first_day": one.first_day.isoformat() if one.first_day else None,
            "not_offered_days": [day.isoformat() for day in one.not_offered],
            "statuses": {
                str(status): n
                for status, n in sorted(
                    Counter(
                        str(file[0])
                        for k in KINDS
                        for file in listing[coin][k].values()
                    ).items()
                )
            },
            "without_a_size": [
                {"file": file_name(kind, coin, day), "status": status, "bytes": size}
                for kind, day, status, size in one.unsized
            ],
        }
    return found


def outcome(
    listing: Listing,
    projection: Mapping[str, Any],
    probes: Sequence[Mapping[str, Any]],
) -> tuple[bool, list[str]]:
    """What section 8 says happens next: (stop?, reasons)."""
    reasons = [
        f"{probe[kind]['file']}: {problem}"
        for probe in probes
        for kind in KINDS
        for problem in probe[kind]["format_differs"]
    ]
    for probe in probes:  # the projection rests on the vendor's stated sizes
        for kind in KINDS:
            if listing[PROBE_COIN][kind][probe["day"]][1] != probe[kind]["bytes"]:
                reasons.append(f"{probe[kind]['file']}: not the size the vendor states")
    if projection["all_days"]["over_500_gb"]:
        reasons.append("the projection is over 500 GB: the owner chooses")
    if projection["all_days"]["over_10_days"]:
        reasons.append("the projection is over 10 days: the owner chooses")
    return bool(reasons), reasons


def run_stage0(
    root: Path,
    vendor: Vendor,
    terms: str,
    commit: str,
    say: Callable[[str], None] = lambda _: None,
) -> dict[str, Any]:
    path = root / "results" / "stage0-sizes.json"
    stored = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    if stored.get("code_commit") != commit:
        stored = {"code_commit": commit, "files": read_sizes(vendor, say)}
        write_json(path, stored)
    listing: Listing = stored["files"]
    probes = [probe_day(root, vendor, day, commit, say) for day in probe_days(listing)]
    projection = project(listing, probes)
    stop, reasons = outcome(listing, projection, probes)
    coin, day = NAMED_FILE
    return {
        "report": REPORT,
        "study": STUDY_ID,
        "stage": 0,
        "label": LABEL,
        "replaces": REPLACES,
        "why_it_replaces": WHY_REPLACED,
        "review": REVIEW,
        "pre_registration": PREREG,
        "owner_answer": OWNER_ANSWER,
        "pre_registration_sha256": PREREG_SHA256,
        "terms_comment": terms,
        "stop_before_stage_1": stop,
        "reasons": reasons,
        "probe_coin": PROBE_COIN,
        "probe": probes,
        "projection": projection,
        "offered": offers_report(listing),
        "named_files": [
            {
                "file": file_name(kind, coin, day),
                "status": listing[coin][kind][day.isoformat()][0],
                "bytes": listing[coin][kind][day.isoformat()][1],
            }
            for kind in KINDS
        ],
        "files": listing,
        "code_commit": commit,
    }


# ---- the report ---------------------------------------------------------------------


def gigabytes(size: int) -> str:
    return f"{Decimal(size) / 10**9:,.2f}"


def megabytes(size: int | None) -> str:
    return "n/a" if size is None else f"{Decimal(size) / 10**6:,.0f}"


def day_ranges(days: Sequence[str]) -> str:
    """First-of-month days, with unbroken runs shortened."""
    order = [day.isoformat() for day in DAYS]
    runs: list[list[str]] = []
    for day in days:
        if runs and order.index(day) == order.index(runs[-1][-1]) + 1:
            runs[-1].append(day)
        else:
            runs.append([day])
    return "; ".join(
        run[0] if len(run) == 1 else f"{run[0]} to {run[-1]} ({len(run)} days)"
        for run in runs
    )


def pair(values: Mapping[str, Any]) -> str:
    return " / ".join("n/a" if v is None else str(v) for v in values.values())


def signed(difference: int | str) -> str:
    return "none" if not Decimal(difference) else f"{Decimal(difference):+}"


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    projection = report["projection"]
    plans = (
        ("All offered first-of-month days", projection["all_days"]),
        (
            "January, April, July, October only",
            projection["january_april_july_october"],
        ),
    )
    lines = [
        f"# {report['study']}: stage 0",
        "",
        f"_{report['label']}_",
        "",
        "**Stop: back to the owner before stage 1.** " + "; ".join(report["reasons"])
        if report["stop_before_stage_1"]
        else "**Within the limits** (500 GB, 10 days), and the format is as "
        "documented. Stage 1 is not built and does not start by itself.",
        "",
        f"**This report replaces {report['replaces']}**, because "
        f"{report['why_it_replaces']}. Corrected after {report['review']}.",
        "",
        f"Terms confirmed: {report['terms_comment']}",
        "",
        f"## Files, size and time ({report['probe_coin']})",
        "",
        *table(
            (
                "File",
                "Compressed MB",
                "Uncompressed MB",
                "Rows",
                "Download s",
                "Reading s",
                "Peak memory MB",
                "MD5 checked",
                "Format",
            ),
            [
                (
                    f["file"],
                    f"{Decimal(f['bytes']) / 10**6:,.1f}",
                    f"{Decimal(f['uncompressed_bytes']) / 10**6:,.1f}",
                    f"{f['rows']:,}",
                    f["download_seconds"],
                    f["processing_seconds"],
                    megabytes(f["process_peak_memory_bytes"]),
                    "yes" if f["md5_checked"] else "none stated",
                    "; ".join(f["format_differs"]) or "as documented",
                )
                for probe in report["probe"]
                for f in (probe[kind] for kind in KINDS)
            ],
        ),
        *(
            f"- `{kind}` columns, {probe['day']}: {', '.join(probe[kind]['columns'])}"
            for probe in report["probe"]
            for kind in KINDS
        ),
        "",
        "Peak memory is the process's highest so far, so a later file can only show "
        "the same or more.",
        "",
        "## Near book: every snapshot",
        "",
    ]
    gaps = [
        file for found in report["offered"].values() for file in found["without_a_size"]
    ]
    readable = [p for p in report["probe"] if "snapshots" in p[BOOK]]
    lines += [
        *table(
            (
                "Received (UTC)",
                "Levels, bid / ask",
                "Reach of the nearest 1,000, bid / ask (% of mid)",
                "Levels within 0.25%, bid / ask",
                "Covers 0.25%",
            ),
            [
                (
                    snapshot["at"],
                    f"{snapshot['bid_levels']:,} / {snapshot['ask_levels']:,}",
                    pair(snapshot["reach_of_nearest_1000_percent"]),
                    pair(snapshot["levels_within_0.25_percent"]),
                    snapshot["covers_near_book"],
                )
                for probe in readable
                for snapshot in probe[BOOK]["snapshots"]
            ],
        ),
        "With fewer than 1,000 levels on a side the reach is that of all its levels, "
        "and coverage is not claimed: the furthest one may be a stray order.",
        "",
        "## Update gap and batches",
        "",
        *table(
            (
                "Day",
                "Snapshots",
                "Rows before the first",
                "Gap ms: median / 95th / 99th / largest",
                "Median over 250 ms",
                "Rows per exchange time: mean / median / 95th / largest",
            ),
            [
                (
                    probe["day"],
                    len(book["snapshots"]),
                    f"{book['rows_before_first_snapshot']:,}",
                    pair(book["update_gap_ms"]),
                    "YES" if book["median_gap_over_250_ms"] else "no",
                    " / ".join(
                        str(book["rows_per_exchange_time"][k])
                        for k in ("mean", "median", "p95", "largest")
                    ),
                )
                for probe in readable
                for book in (probe[BOOK],)
            ],
        ),
        "The gap is between successive distinct exchange times of updates after the "
        "first snapshot, so it is a gap between batches of rows. Percentiles are "
        "nearest rank.",
        "",
        "## Vendor's delay, and grouped trades",
        "",
        *table(
            ("File", "Delay ms: median / 95th", "Rows received before exchange time"),
            [
                (
                    file["file"],
                    pair(file["delay_ms"]),
                    f"{file['rows_received_before_their_exchange_time']:,}",
                )
                for probe in report["probe"]
                for file in (probe[kind] for kind in KINDS)
                if "delay_ms" in file
            ],
        ),
        "The delay is the vendor's receive time less the exchange time, over all rows.",
        "",
        *table(
            ("Day", "Trades with the exchange time, side and price of the one before"),
            [
                (probe["day"], shown(probe[TRADES][grouped]))
                for grouped in ("same_time_side_and_price_as_the_trade_before",)
                for probe in report["probe"]
                if grouped in probe[TRADES]
            ],
        ),
        "## Which files are offered",
        "",
        *table(
            ("Coin", "First day", "Days in the plan", "GB", "Not offered", "Statuses"),
            [
                (
                    coin,
                    found["first_day"] or "none",
                    projection["all_days"]["per_coin"][coin]["days"],
                    gigabytes(projection["all_days"]["per_coin"][coin]["bytes"]),
                    day_ranges(found["not_offered_days"]) or "none",
                    ", ".join(f"{s}: {n}" for s, n in found["statuses"].items()),
                )
                for coin, found in report["offered"].items()
            ],
        ),
        "First day: the earliest day with both files. Not offered: a client error "
        "(4xx, not 429) before the coin's first sized file; in no total.",
        "",
        *(
            f"- `{file['file']}`: status {file['status']}, "
            + ("no size" if file["bytes"] is None else f"{file['bytes']:,} bytes")
            for file in report["named_files"]
        ),
        "",
        *(
            ["Files in the plan without a usable size (cautious filler):", ""]
            * bool(gaps)
        ),
        *(f"- `{f['file']}`: status {f['status']}" for f in gaps[:MAX_LISTED]),
        *(
            [f"- and {len(gaps) - MAX_LISTED} more, in the json"]
            * (len(gaps) > MAX_LISTED)
        ),
        *([""] * bool(gaps)),
        "## Projection for the seven coins",
        "",
        *table(
            (
                "Plan",
                "Coin-days",
                "Download GB",
                "Download days",
                "Processing days",
                "Wall days",
                "Over 500 GB",
                "Over 10 days",
                "Factor at 10 days",
            ),
            [
                (
                    name,
                    f"{p['coin_days']:,}",
                    gigabytes(p["bytes"]),
                    p["download_days"],
                    p["processing_days"],
                    p["wall_days"],
                    "YES" if p["over_500_gb"] else "no",
                    "YES" if p["over_10_days"] else "no",
                    p["factor_at_10_days"] or "n/a",
                )
                for name, p in plans
            ],
        ),
        f"**The factor {projection['assumed_stage1_work_times_reading']} is an "
        "assumption, not a measurement:** stage 1 also runs the detectors and their "
        "repeats, so its processing is projected at that many times the probe's plain "
        "reading. The last column is the factor at which a plan reaches 10 days, "
        "rounded down. Stage 1 will measure the real one.",
        "",
        *table(
            ("Check against the review", "Coin-days", "Difference", "GB", "Difference"),
            [
                (
                    name,
                    f"{p['coin_days']:,} (expected {p['check']['expected_coin_days']})",
                    signed(p["check"]["coin_days_difference"]),
                    f"{gigabytes(p['bytes'])} (expected {p['check']['expected_gb']})",
                    signed(p["check"]["gb_difference"]),
                )
                for name, p in plans
            ],
        ),
        "Sizes are the vendor's own, from headers only; "
        f"{projection['all_days']['files_without_a_stated_size']} files in the plan "
        "had no usable size and are taken as large as the larger probe file. "
        f"{projection['all_days']['not_offered_coin_days']} coin-days are not offered "
        "and are left out. One file at a time.",
        "",
        f"- Approved text: {report['pre_registration']} "
        f"(sha256 `{report['pre_registration_sha256']}`)",
        f"- Code commit: `{report['code_commit']}`",
        f"- Report json sha256: `{digest}`",
        "",
        "Data: Tardis.dev, free first-of-month files.",
        "",
    ]
    return "\n".join(lines)


# ---- the command --------------------------------------------------------------------


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "l2-pilot-stage0",
        help="l2-free-pilot-v1 stage 0 (#516): two BTCUSDT days of free Tardis.dev"
        " files and the size projection. Needs the posted terms line.",
    )
    command.add_argument(
        "--terms-comment", help="address of the #516 comment that confirms the terms"
    )
    command.add_argument(
        "--data",
        type=Path,
        help=f"Full path (default: {STUDY_ID} inside {DATA_ENV}, or .env)",
    )
    command.add_argument("--env-file", type=Path, default=Path(".env"))
    command.add_argument(
        "--out", type=Path, default=Path(f"research-output/{STUDY_ID}")
    )


def run_command(args: Any, vendor: Vendor | None = None) -> int:
    """Exit 0: within the limits; 1: back to the owner; 2: refused."""
    stopped = False

    def work(commit: str) -> None:
        nonlocal stopped
        terms = check_terms(args.terms_comment)
        git = run_git(Path(__file__).resolve().parent)
        check_text(Path(git(["rev-parse", "--show-toplevel"]).strip()))
        root = data_dir(args.data, args.env_file)
        if args.data is None:
            root = root / STUDY_ID
            root.mkdir(exist_ok=True)
        report = run_stage0(
            root,
            vendor or Vendor(),
            terms,
            commit,
            lambda text: print(text, flush=True),
        )
        stopped = report["stop_before_stage_1"]
        _, text = write_pair(args.out, REPORT, report, to_markdown)
        print(text)
        print(f"wrote {REPORT}.json and {REPORT}.md in the output folder")

    code = guarded(work, (args.data, args.out))
    return 1 if code == 0 and stopped else code
