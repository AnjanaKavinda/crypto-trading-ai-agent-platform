"""l2-free-pilot-v1, stage 0: the terms gate, the two-day BTCUSDT probe and the
size projection (#516).

Approved text: ``docs/research/data/l2-free-pilot-v1-prereg.md``
(issuecomment-7993440803, with the owner's change of issuecomment-7993782833;
hash pinned here). Information only: no price move, detector, event count or
verdict, and no ledger row. Stages 1 and 2 are not built.

1. **Terms.** Nothing is requested from the vendor until the operator has read
   its terms, posted one line on #516, and passed that comment's address.
2. **Sizes.** Headers only (``HEAD``) for every first-of-month file of the seven
   coins: which files exist, from when, and how large they are.
3. **Probe.** BTCUSDT's earliest and latest pilot days, one raw day at a time:
   download, checksum, read, manifest line, delete. It measures the columns, the
   snapshot depth, the update gap, the sizes and the time.
4. **Projection** for all days, against the text's limits of 10 days and 500 GB.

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
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api.research.execution_counts import table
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
GAP_FLAG_US = 250_000
MAX_WALL_DAYS = Decimal(10)
MAX_BYTES = 500 * 10**9
# An assumption of this build, not of the text: stage 1 rebuilds the book, runs
# three detectors, repeats them with shifted trades and two other level sizes, so
# its processing is projected at five times the probe's plain reading.
STAGE1_WORK = 5
EMPTY_BYTES = 100  # a file with no data is an empty gzip of about 20 bytes
PAUSE = 0.25  # seconds between requests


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


@dataclass
class Vendor:
    """Keyless requests with bounded retries. Messages name the file only."""

    transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic

    def _tries(self, once: Callable[[], httpx.Response], name: str) -> httpx.Response:
        failures = throttled = 0
        while True:
            self.sleep(PAUSE)
            try:
                with _quiet_http():
                    response = once()
                problem = f"HTTP {response.status_code}"
                if response.status_code == 429 and throttled < MAX_THROTTLED:
                    throttled += 1
                    later = response.headers.get("retry-after", "")
                    self.sleep(min(float(later) if later.isdigit() else 60.0, 600.0))
                    continue
                if response.status_code < 500 and response.status_code != 429:
                    return response
            except httpx.HTTPError as exc:
                problem = type(exc).__name__
            if failures == len(RETRY_DELAYS):
                raise ReadOnlyError(f"DOWNLOAD_STOPPED on {name}: {problem}")
            self.sleep(RETRY_DELAYS[failures])
            failures += 1

    def _client(self) -> httpx.Client:
        return httpx.Client(
            transport=self.transport, timeout=120.0, follow_redirects=True
        )

    def size(self, url: str, name: str) -> tuple[int, int | None]:
        """(status, compressed bytes) from the headers alone."""

        def once() -> httpx.Response:
            with self._client() as http:
                return http.head(url)

        response = self._tries(once, name)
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


def read_sizes(
    vendor: Vendor, say: Callable[[str], None] = lambda _: None
) -> dict[str, dict[str, dict[str, int | None]]]:
    """coin -> data type -> day -> compressed bytes. 0: no file, or an empty one.
    None: the vendor gave no size."""
    found: dict[str, dict[str, dict[str, int | None]]] = {}
    for coin in COINS:
        found[coin] = {}
        for kind in KINDS:
            sizes: dict[str, int | None] = {}
            for day in DAYS:
                status, size = vendor.size(
                    file_url(kind, coin, day), file_name(kind, coin, day)
                )
                if status == 404:
                    size = 0
                elif status != 200:
                    size = None
                elif size is not None and size < EMPTY_BYTES:
                    size = 0
                sizes[day.isoformat()] = size
            found[coin][kind] = sizes
        say(f"{coin}: sizes read")
    return found


def exists(sizes: Mapping[str, Any], day: date) -> bool:
    """Both files are there, as far as the vendor's headers tell."""
    return all(sizes[kind][day.isoformat()] != 0 for kind in KINDS)


def probe_days(sizes: Mapping[str, Any]) -> tuple[date, date]:
    there = [day for day in DAYS if exists(sizes[PROBE_COIN], day)]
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

    def percentile(self, percent: int) -> int | None:
        """Nearest rank."""
        total = self.counts.total()
        if not total:
            return None
        rank = max(-(-total * percent // 100), 1)
        for gap in sorted(self.counts):
            rank -= self.counts[gap]
            if rank <= 0:
                return gap
        raise AssertionError


def snapshot_figures(
    at: int, levels: Mapping[bytes, Sequence[bytes]]
) -> dict[str, Any]:
    """Levels per side and how far they reach from the mid. No price is kept."""
    bids = [Decimal(p.decode()) for p in levels[b"bid"]]
    asks = [Decimal(p.decode()) for p in levels[b"ask"]]
    reach: dict[str, str | None] = {"bid": None, "ask": None}
    covers = False
    if bids and asks:
        mid = (max(bids) + min(asks)) / 2
        down = (mid - min(bids)) / mid * 100
        up = (max(asks) - mid) / mid * 100
        reach = {"bid": f"{down:.4f}", "ask": f"{up:.4f}"}
        covers = min(down, up) >= NEAR_BOOK_PERCENT
    return {
        "at": moment(at),
        "bid_levels": len(bids),
        "ask_levels": len(asks),
        "reach_percent_of_mid": reach,
        "covers_near_book": covers,
    }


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
    """One pass over a day file: its format, and for the book its snapshots and
    update gap. A plain book is kept up to date only so that the time measured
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
    rows = bad = early = local_back = no_id = 0
    first_local = last_local = 0
    names: set[tuple[bytes, bytes]] = set()
    sides: Counter[bytes] = Counter()
    gaps = Gaps()
    snapshots: list[dict[str, Any]] = []
    book: dict[bytes, dict[bytes, bytes]] = {b"bid": {}, b"ask": {}}
    opening: dict[bytes, list[bytes]] | None = None  # the snapshot being read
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
        try:
            at, local = int(at_text), int(local_text)
        except ValueError:
            bad += 1
            continue
        names.add((exchange, symbol))
        first_local = first_local or local
        local_back += local < last_local
        last_local = max(last_local, local)
        sides[side] += 1
        if not is_book:
            no_id += not fifth
            gaps.add(at)
            continue
        if fifth == b"true":
            if opening is None or local_text != opened_local:  # a new snapshot
                if opening is not None:
                    snapshots.append(snapshot_figures(int(opened_local), opening))
                opening, opened_local = {b"bid": [], b"ask": []}, local_text
                book = {b"bid": {}, b"ask": {}}
            opening[side].append(price)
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
        gaps.add(at)
        if amount.strip(b"0.") == b"":
            book[side].pop(price, None)
        else:
            book[side][price] = amount
    if opening is not None:
        snapshots.append(snapshot_figures(int(opened_local), opening))
    if bad:
        differs.append(f"{bad} rows do not have the documented fields")
    if names != {(EXCHANGE.encode(), coin.encode())}:
        differs.append("another exchange or symbol is in the file")
    start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 10**6
    if rows and not start <= first_local <= last_local < start + 86_400 * 10**6:
        differs.append("its times are not microseconds of that UTC day")
    if is_book and not snapshots:
        differs.append("no snapshot row")
    median = gaps.percentile(50)
    found |= {
        "rows": rows,
        "uncompressed_bytes": lines.size,
        "format_differs": differs,
        "sides": {side.decode(): n for side, n in sorted(sides.items())},
        "first_local_time": moment(first_local) if rows else None,
        "last_local_time": moment(last_local) if rows else None,
        "local_times_going_back": local_back,
        "exchange_times_going_back": gaps.backward,
    }
    if not is_book:
        return found | {"rows_without_id": no_id}
    return found | {
        "rows_before_first_snapshot": early,
        "snapshots": snapshots,
        "update_gap_ms": {
            name: None if gap is None else f"{Decimal(gap) / 1000:.3f}"
            for name, gap in (
                ("median", median),
                ("p95", gaps.percentile(95)),
                ("p99", gaps.percentile(99)),
                ("largest", gaps.percentile(100)),
            )
        },
        "distinct_update_times": gaps.counts.total() + 1,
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
            raise ReadOnlyError(f"NOT_OFFERED: {name}: HTTP {response.status_code}")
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


def project(
    sizes: Mapping[str, Any], probes: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Every pilot day of the seven coins, from the vendor's own file sizes and
    the probe's slower figures. A file whose size the vendor did not give is
    taken as large as the larger probe file of its type."""
    largest = {kind: max(probe[kind]["bytes"] for probe in probes) for kind in KINDS}

    def slower(figure: str) -> Decimal:
        """Seconds per compressed byte on the slower of the two probe days."""
        return max(
            sum(Decimal(str(probe[kind][figure])) for kind in KINDS)
            / sum(probe[kind]["bytes"] for kind in KINDS)
            for probe in probes
        )

    download, reading = slower("download_seconds"), slower("processing_seconds")

    def plan(months: Sequence[int]) -> dict[str, Any]:
        total = days = unsized = 0
        per_coin = {}
        for coin in COINS:
            there = [d for d in DAYS if d.month in months and exists(sizes[coin], d)]
            size = 0
            for day in there:
                for kind in KINDS:
                    stated = sizes[coin][kind][day.isoformat()]
                    unsized += stated is None
                    size += largest[kind] if stated is None else stated
            per_coin[coin] = {
                "days": len(there),
                "first": there[0].isoformat() if there else None,
                "bytes": size,
            }
            total, days = total + size, days + len(there)
        wall = (total * download + total * reading * STAGE1_WORK) / 86_400
        return {
            "coin_days": days,
            "bytes": total,
            "files_without_a_stated_size": unsized,
            "download_days": f"{total * download / 86_400:.2f}",
            "processing_days": f"{total * reading * STAGE1_WORK / 86_400:.2f}",
            "wall_days": f"{wall:.2f}",
            "over_500_gb": total > MAX_BYTES,
            "over_10_days": wall > MAX_WALL_DAYS,
            "per_coin": per_coin,
        }

    return {
        "all_days": plan(range(1, 13)),
        "january_april_july_october": plan(SUBSET_MONTHS),
        "assumed_stage1_work_times_reading": STAGE1_WORK,
        "download_mb_per_second": f"{1 / download / 10**6:.2f}" if download else None,
        "reading_mb_per_second": f"{1 / reading / 10**6:.2f}" if reading else None,
    }


def outcome(
    sizes: Mapping[str, Any],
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
            stated = sizes[PROBE_COIN][kind][probe["day"]]
            if stated is not None and stated != probe[kind]["bytes"]:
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
    listing = root / "results" / "stage0-sizes.json"
    stored = json.loads(listing.read_text("utf-8")) if listing.is_file() else {}
    if stored.get("code_commit") != commit:
        stored = {"code_commit": commit, "sizes": read_sizes(vendor, say)}
        write_json(listing, stored)
    sizes = stored["sizes"]
    probes = [probe_day(root, vendor, day, commit, say) for day in probe_days(sizes)]
    projection = project(sizes, probes)
    stop, reasons = outcome(sizes, projection, probes)
    return {
        "report": REPORT,
        "study": STUDY_ID,
        "stage": 0,
        "label": LABEL,
        "pre_registration": PREREG,
        "owner_answer": OWNER_ANSWER,
        "pre_registration_sha256": PREREG_SHA256,
        "terms_comment": terms,
        "stop_before_stage_1": stop,
        "reasons": reasons,
        "probe_coin": PROBE_COIN,
        "probe": probes,
        "projection": projection,
        "gold_offered": any(exists(sizes["XAUUSDT"], day) for day in DAYS),
        "code_commit": commit,
    }


# ---- the report ---------------------------------------------------------------------


def gigabytes(size: int) -> str:
    return f"{Decimal(size) / 10**9:,.2f}"


def megabytes(size: int | None) -> str:
    return "n/a" if size is None else f"{Decimal(size) / 10**6:,.0f}"


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    projection = report["projection"]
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
        "## Book: snapshots and update gap",
        "",
    ]
    readable = [p for p in report["probe"] if "snapshots" in p[BOOK]]
    lines += table(
        (
            "Day",
            "Snapshots",
            "Opening snapshot",
            "Bid / ask levels",
            "Reach from mid, bid / ask (%)",
            "Covers 0.25%",
            "Rows before it",
            "Gap ms: median / 95th / 99th / largest",
            "Median over 250 ms",
        ),
        [
            (
                probe["day"],
                len(book["snapshots"]),
                first.get("at", "none"),
                f"{first.get('bid_levels')} / {first.get('ask_levels')}",
                " / ".join(
                    str(v) for v in first.get("reach_percent_of_mid", {}).values()
                ),
                "yes" if first.get("covers_near_book") else "NO",
                f"{book['rows_before_first_snapshot']:,}",
                " / ".join(str(v) for v in book["update_gap_ms"].values()),
                "YES" if book["median_gap_over_250_ms"] else "no",
            )
            for probe in readable
            for book in (probe[BOOK],)
            for first in ((book["snapshots"] or [{}])[0],)
        ],
    )
    lines += [
        "The gap is between successive distinct exchange times of updates after the "
        "first snapshot. Percentiles are nearest rank.",
        "",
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
                )
                for name, p in (
                    ("All first-of-month days", projection["all_days"]),
                    (
                        "January, April, July, October only",
                        projection["january_april_july_october"],
                    ),
                )
            ],
        ),
        *table(
            ("Coin", "First day", "Days", "GB"),
            [
                (coin, c["first"] or "not offered", c["days"], gigabytes(c["bytes"]))
                for coin, c in projection["all_days"]["per_coin"].items()
            ],
        ),
        "Sizes are the vendor's own, from headers only; "
        f"{projection['all_days']['files_without_a_stated_size']} files had no "
        "stated size and are taken as large as the larger probe file. Processing is "
        f"projected at {projection['assumed_stage1_work_times_reading']} times the "
        "probe's plain reading (an assumption of this build: stage 1 also runs the "
        "detectors and their repeats). One file at a time.",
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
