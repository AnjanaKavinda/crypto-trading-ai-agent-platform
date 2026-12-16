"""``futures-ofi-l1-v1`` (H1-L1): level-1 order-flow imbalance study.

Implements the approved pre-registration ``claude-question:h1-l1-prereg``
(comment 7768230947 on #516; a copy is committed as
``docs/research/data/ofi-l1-v1-prereg.md``), approved with two changes in
``owner-answer:h1-l1-prereg`` (comment 7768364735). Research only: there is
no PASS, nothing is actionable, and there is no order path. No aggregate
trades are read.

**Reducer (one coin-day at a time).** Download the public USD-M ``bookTicker``
daily zip and its ``.CHECKSUM``, verify the sha256, reduce to a per-minute
feature file, write a manifest line, delete the raw file. At most one raw day
is held. Rows are ordered by ``transaction_time`` (``event_time`` only when a
file has no ``transaction_time``); rows with the same time keep their file
order. Minute ``t`` covers ``(t - 60 s, t]``. Per minute:

- ``ofi``: the sum of ``e_n`` (section 2) over the minute's rows, in units of
  1e-8 of the quantity; the first row of a file uses the previous day's last
  row (manifest) when it is not later than that row, else it only seeds;
- ``size_area`` / ``area_ms``: the time integral of ``qb + qa`` and the time
  it covers (time-weighted size = size_area / (2 area_ms));
- ``imb_area``: the time integral of ``(qb - qa) / (qb + qa)``;
- ``mid2``: ``Pb + Pa`` (twice the mid, 1e-8 units) from the last row at or
  before ``t``;
- ``max_gap_ms``: the longest stretch inside the minute with no row (a pair
  of consecutive rows whose later row is in the minute, and the time from the
  minute's last row to ``t``); ``null`` before the first known state;
- ``complete``: the state is known from the minute's start.

Rows at or before the day's start, or after its end, update the state but
are not counted; the manifest records them and the runner drops the
neighbouring day's minutes they touch.

**Runner.** ``develop`` (calibration 2023-05-16 → 2023-06-14: feature means,
standard deviations and the 10th/90th nOFI percentiles, no outcome;
development 2023-06-15 → 2023-12-31: the section 5 regression, the day-block
stationary bootstrap, the section 6 events, the development gate),
``freeze`` (the freeze record and its sha256) and ``sealed`` (2024-01-01 →
2024-03-30, once, only with a freeze record whose sha256 matches the posted
one and whose development gate passed).
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import os
import random
import time
import zipfile
from array import array
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_EVEN, Decimal, localcontext
from pathlib import Path
from typing import Any

from trading_platform_api.research import orderflow_reduce as of

STUDY_ID = "futures-ofi-l1-v1"
REDUCER = "ofi-l1-reducer-v1"
COINS = ("BTCUSDT", "ETHUSDT")
CALIBRATION = (date(2023, 5, 16), date(2023, 6, 14))
DEVELOPMENT = (date(2023, 6, 15), date(2023, 12, 31))
SEALED = (date(2024, 1, 1), date(2024, 3, 30))
SEALED_FROM = SEALED[0]
BOOK_ARCHIVE = "https://data.binance.vision/data/futures/um/daily/bookTicker"
KLINE_ARCHIVE = "https://data.binance.vision/data/futures/um/daily/klines"
PREREG_PATH = Path("docs/research/data/ofi-l1-v1-prereg.md")
SCALE = 10**8  # prices and quantities as integer units of 1e-8
MINUTE_MS = 60_000
DAY_MS = 86_400_000
MAX_GAP_MS = 60_000  # a longer stretch with no row drops the grid point
FEATURE_MS = 300_000
IMBALANCE_MS = 60_000
OUTCOME_MS = 900_000
DESCRIPTIVE_MS = (300_000, 3_600_000)
EVENT_PERCENTILE = Decimal("0.90")
EVENT_SPACING_MS = 900_000
FLOOR_BPS = Decimal(4)  # 0.04 %
MIN_SEALED_EVENTS = 300
MIN_SEALED_DAYS = 60
MIN_WINDOWS = 10_000
SEED = 20261216
MEAN_BLOCK = 3
RESAMPLES = 98_000
ALPHA_PERCENT, TRIALS = 5, 49  # one-sided bound at 5 % / 49
FIX = 10**9  # z-scores and outcomes enter the regression sums at 1e-9
FEATURES = ("R", "TFI", "OFI", "I1")
LABEL = "RESEARCH - futures-ofi-l1-v1; not evidence by itself; no PASS, not actionable"


class OfiError(RuntimeError):
    """A check failed: nothing is written, counted or downloaded."""


# ---- dates and the sealed guard -------------------------------------------------


def days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def ms_of(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp() * 1000)


@dataclass(frozen=True)
class SealedAccess:
    """Made only by :func:`verify_freeze`: lets the reducer read 2024 days."""

    freeze_sha256: str


def guard(day: date, access: SealedAccess | None) -> None:
    if day < CALIBRATION[0] or day > SEALED[1]:
        raise OfiError(f"{day} is outside the study's data (2023-05-16 → 2024-03-30)")
    if day >= SEALED_FROM and access is None:
        raise OfiError(
            f"{day} is in the sealed window: no 2024 file is downloaded or read"
            " until the sealed stage runs with the posted freeze record"
        )


# ---- the reducer --------------------------------------------------------------------


def scaled(text: str) -> int:
    """A non-negative decimal string as an exact integer of 1e-8 units."""
    whole, _, frac = text.strip().partition(".")
    if len(frac) > 8 or not (whole + frac).isdigit():
        raise OfiError(f"{text!r} is not a price or quantity with at most 8 decimals")
    return int(whole + frac.ljust(8, "0"))


@dataclass(frozen=True)
class Row:
    t: int
    pb: int
    qb: int
    pa: int
    qa: int


def e_n(row: Row, prev: Row) -> int:
    """Section 2: the level-1 order-flow contribution of event n."""
    return (
        (row.qb if row.pb >= prev.pb else 0)
        - (prev.qb if row.pb <= prev.pb else 0)
        - (row.qa if row.pa <= prev.pa else 0)
        + (prev.qa if row.pa >= prev.pa else 0)
    )


def minute_of(moment: int) -> int:
    """The end ``t`` of the minute ``(t - 60 s, t]`` that holds ``moment``."""
    return -(-moment // MINUTE_MS) * MINUTE_MS


@dataclass
class DayFeatures:
    minutes: list[dict[str, Any]]
    rows: int
    rows_before: int
    min_before: int | None
    rows_after: int
    max_after: int | None
    seeded: bool
    last: Row | None


def reduce_rows(rows: Iterable[Row], day: date, seed: Row | None) -> DayFeatures:
    """Per-minute features of one UTC day from rows already in time order."""
    start = ms_of(day)
    end = start + DAY_MS
    ofi = [0] * 1440
    size_area = [0] * 1440
    imb_area = [Decimal(0)] * 1440
    area_ms = [0] * 1440
    count = [0] * 1440
    pair_gap: list[int] = [-1] * 1440  # -1: no pair in the minute
    last_in: list[Row | None] = [None] * 1440
    zero_size = [False] * 1440
    prev: Row | None = None
    initial: Row | None = None  # the state at the day's start (seed or earlier rows)
    first_in_day: int | None = None
    rows_n = before = after = 0
    min_before: int | None = None
    max_after: int | None = None
    started = False
    seeded = False

    def integrate(state: Row, a: int, b: int) -> None:
        a = max(a, start)
        b = min(b, end)
        size = state.qb + state.qa
        while a < b:
            boundary = (a // MINUTE_MS + 1) * MINUTE_MS
            stop = min(b, boundary)
            index = (boundary - start) // MINUTE_MS - 1
            span = stop - a
            area_ms[index] += span
            size_area[index] += size * span
            if size == 0:
                zero_size[index] = True
            else:
                imb_area[index] += Decimal(state.qb - state.qa) / Decimal(size) * span
            a = stop

    with localcontext() as ctx:
        ctx.prec = 34
        for row in rows:
            rows_n += 1
            if not started:
                started = True
                if seed is not None and seed.t <= row.t:
                    prev, seeded = seed, True
            if prev is not None:
                integrate(prev, prev.t, row.t)
            if row.t <= start:
                before += 1
                min_before = row.t if min_before is None else min(min_before, row.t)
                prev = row
                continue
            if row.t > end:
                after += 1
                max_after = row.t if max_after is None else max(max_after, row.t)
                prev = row
                continue
            index = (minute_of(row.t) - start) // MINUTE_MS - 1
            if first_in_day is None:
                first_in_day, initial = row.t, prev
            count[index] += 1
            if prev is not None:
                ofi[index] += e_n(row, prev)
                pair_gap[index] = max(pair_gap[index], row.t - prev.t)
            last_in[index] = row
            prev = row
        if prev is not None:
            integrate(prev, prev.t, end)
    if first_in_day is None:
        initial = prev if prev is not None and prev.t <= start else None
    known_from = (
        initial.t if initial is not None else first_in_day
    )  # the time from which the state is known
    minutes = []
    state = initial
    for i in range(1440):
        m = start + (i + 1) * MINUTE_MS
        if last_in[i] is not None:
            state = last_in[i]
        complete = (
            known_from is not None and known_from <= m - MINUTE_MS and not zero_size[i]
        )
        gap = None
        if complete and state is not None:
            gap = max(pair_gap[i], m - state.t)
        minutes.append(
            {
                "t": m,
                "rows": count[i],
                "ofi": ofi[i],
                "size_area": size_area[i],
                "imb_area": str(imb_area[i]),
                "area_ms": area_ms[i],
                "mid2": None if state is None else state.pb + state.pa,
                "max_gap_ms": gap,
                "complete": complete,
            }
        )
    return DayFeatures(
        minutes, rows_n, before, min_before, after, max_after, seeded, prev
    )


def _book_columns(
    lines: Iterator[str], symbol: str, day: date
) -> tuple[Iterator[list[str]], str, list[int]]:
    reader = csv.reader(lines)
    header = [h.strip() for h in next(reader, [])]
    need = ("best_bid_price", "best_bid_qty", "best_ask_price", "best_ask_qty")
    if any(name not in header for name in need):
        raise OfiError(
            f"{symbol} {day}: no bookTicker header line ({header[:7]}); refused"
        )
    field = "transaction_time" if "transaction_time" in header else "event_time"
    if field not in header:
        raise OfiError(f"{symbol} {day}: neither transaction_time nor event_time")
    return reader, field, [header.index(n) for n in (field, *need)]


def book_rows(
    open_lines: Callable[[], Iterator[str]], symbol: str, day: date
) -> tuple[Iterator[Row], str, bool]:
    """Rows of a bookTicker CSV in ``transaction_time`` order (``event_time``
    only when there is no ``transaction_time``; ties keep file order). The
    file must start with its header line (the operator confirms it).

    A first pass reads only the times; a file already in order is then
    streamed, otherwise its rows are held in compact arrays and stably sorted.
    """
    reader, field, at = _book_columns(open_lines(), symbol, day)
    in_order = True
    last = None
    for number, raw in enumerate(reader, start=2):
        if not raw:
            continue
        try:
            t = int(raw[at[0]])
        except (IndexError, ValueError):
            raise OfiError(
                f"{symbol} {day} line {number}: not a bookTicker row"
            ) from None
        if last is not None and t < last:
            in_order = False
            break
        last = t

    def parsed() -> Iterator[Row]:
        rows, _field, cols = _book_columns(open_lines(), symbol, day)
        for number, raw in enumerate(rows, start=2):
            if not raw:
                continue
            try:
                yield Row(
                    int(raw[cols[0]]),
                    scaled(raw[cols[1]]),
                    scaled(raw[cols[2]]),
                    scaled(raw[cols[3]]),
                    scaled(raw[cols[4]]),
                )
            except (IndexError, ValueError, OfiError):
                raise OfiError(
                    f"{symbol} {day} line {number}: not a bookTicker row"
                ) from None

    if in_order:
        return parsed(), field, True
    columns = [array("q") for _ in range(5)]
    for row in parsed():
        for column, value in zip(
            columns, (row.t, row.pb, row.qb, row.pa, row.qa), strict=True
        ):
            column.append(value)
    order = sorted(range(len(columns[0])), key=columns[0].__getitem__)  # stable

    def sorted_rows() -> Iterator[Row]:
        for i in order:
            yield Row(*(c[i] for c in columns))

    return sorted_rows(), field, False


def _zip_lines(path: Path) -> Iterator[str]:
    with zipfile.ZipFile(path) as archive:
        members = [m for m in archive.namelist() if m.endswith(".csv")]
        if len(members) != 1:
            raise OfiError(f"{path.name}: expected one CSV member, got {members}")
        with archive.open(members[0]) as raw:
            yield from io.TextIOWrapper(raw, encoding="utf-8")


def manifest(root: Path) -> dict[tuple[str, str, str], dict[str, Any]]:
    path = root / "manifest.jsonl"
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text("utf-8").splitlines():
        if line.strip():
            entry = json.loads(line)
            out[(entry["kind"], entry["coin"], entry["date"])] = entry
    return out


def _append(root: Path, entry: dict[str, Any]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with (root / "manifest.jsonl").open("a", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(entry, sort_keys=True) + "\n")
        out.flush()
        os.fsync(out.fileno())


def _download(
    url: str, target: Path, fetch: of.Fetch, sleep: Callable[[float], None]
) -> str:
    """Fetch ``url`` and its checksum; returns ``OK``, ``CHECKSUM_FAILED`` or
    ``NOT_IN_ARCHIVE`` (a 404). A network failure stops the run."""
    import httpx

    check = target.with_name(target.name + ".CHECKSUM")
    try:
        of.fetch_with_retry(fetch, f"{url}.CHECKSUM", check, sleep)
        of.fetch_with_retry(fetch, url, target, sleep)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return "NOT_IN_ARCHIVE"
        raise
    finally:
        expected = (
            check.read_text("utf-8").split()[0].strip().lower()
            if check.exists()
            else ""
        )
        check.unlink(missing_ok=True)
    if not target.exists() or of._file_sha256(target) != expected:
        return "CHECKSUM_FAILED"
    return "OK"


def reduce_book_day(
    root: Path,
    symbol: str,
    day: date,
    *,
    access: SealedAccess | None = None,
    fetch: of.Fetch = of.http_fetch,
    sleep: Callable[[float], None] = time.sleep,
    code_commit: str | None = None,
) -> dict[str, Any]:
    """One coin-day: download, verify, reduce, record, delete the raw file."""
    if symbol not in COINS:
        raise OfiError(f"{symbol} is not a study coin")
    guard(day, access)
    key = ("bookTicker", symbol, day.isoformat())
    listed = manifest(root)
    done = listed.get(key)
    if done is not None:
        if done["status"] != "REDUCED":
            return {**done, "result": "ALREADY_RECORDED"}
        path = root / done["features"]
        if path.is_file() and of._file_sha256(path) == done["features_sha256"]:
            return {**done, "result": "ALREADY_REDUCED"}
    name = f"{symbol}-bookTicker-{day.isoformat()}.zip"
    url = f"{BOOK_ARCHIVE}/{symbol}/{name}"
    tmp = root / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    for stale in tmp.iterdir():  # never more than one raw day
        stale.unlink()
    raw = tmp / name
    entry: dict[str, Any] = {
        "kind": "bookTicker",
        "study": STUDY_ID,
        "reducer": REDUCER,
        "code_commit": code_commit,
        "coin": symbol,
        "date": day.isoformat(),
        "url": url,
    }
    try:
        status = _download(url, raw, fetch, sleep)
        if status != "OK":
            _append(root, {**entry, "status": status})
            return {**entry, "status": status, "result": status}
        checksum = of._file_sha256(raw)
        rows, field, in_order = book_rows(lambda: _zip_lines(raw), symbol, day)
        previous = listed.get(
            ("bookTicker", symbol, (day - timedelta(days=1)).isoformat())
        )
        seed = None
        if previous is not None and previous.get("last") is not None:
            seed = Row(**previous["last"])
        features = reduce_rows(rows, day, seed)
    finally:
        raw.unlink(missing_ok=True)
    path = root / "features" / symbol / f"{day.isoformat()}.jsonl.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    work = path.with_suffix(".tmp")
    with gzip.GzipFile(work, "wb", 6, mtime=0) as handle:
        for line in features.minutes:
            handle.write((json.dumps(line, separators=(",", ":")) + "\n").encode())
    os.replace(work, path)
    entry |= {
        "status": "REDUCED",
        "zip_sha256": checksum,
        "rows": features.rows,
        "timestamp_field": field,
        "file_in_time_order": in_order,
        "rows_at_or_before_day_start": features.rows_before,
        "first_before_ms": features.min_before,
        "rows_after_day_end": features.rows_after,
        "last_after_ms": features.max_after,
        "seeded_from_previous_day": features.seeded,
        "last": None if features.last is None else asdict(features.last),
        "features": f"features/{symbol}/{day.isoformat()}.jsonl.gz",
        "features_sha256": of._file_sha256(path),
    }
    _append(root, entry)
    return {**entry, "result": "REDUCED"}


# ---- 1m klines (close and taker-buy volume) ---------------------------------------


def parse_klines(
    lines: Iterator[str], symbol: str, day: date
) -> dict[int, tuple[Decimal, Decimal]]:
    """open time -> (volume, taker-buy volume); a missing minute is allowed (the
    grid point drops), anything else wrong fails closed."""
    start = ms_of(day)
    out: dict[int, tuple[Decimal, Decimal]] = {}
    for number, row in enumerate(csv.reader(lines), start=1):
        if not row or (number == 1 and row[0].strip() == "open_time"):
            continue
        try:
            opened, closed = int(row[0]), int(row[6])
            volume, taker = Decimal(row[5]), Decimal(row[9])
        except (IndexError, ValueError, ArithmeticError):
            raise OfiError(
                f"{symbol} {day} kline line {number}: not a kline row"
            ) from None
        if not start <= opened < start + DAY_MS or opened % MINUTE_MS:
            raise OfiError(f"{symbol} {day} kline {opened}: outside the day")
        if opened in out:
            raise OfiError(f"{symbol} {day} kline {opened}: duplicate")
        if closed != opened + MINUTE_MS - 1:
            raise OfiError(
                f"{symbol} {day} kline {opened}: close time is not open + 59,999 ms"
            )
        if not (
            volume.is_finite() and taker.is_finite() and Decimal(0) <= taker <= volume
        ):
            raise OfiError(
                f"{symbol} {day} kline {opened}: taker-buy volume outside [0, volume]"
            )
        out[opened] = (volume, taker)
    return out


def fetch_kline_day(
    root: Path,
    symbol: str,
    day: date,
    *,
    access: SealedAccess | None = None,
    fetch: of.Fetch = of.http_fetch,
    sleep: Callable[[float], None] = time.sleep,
    code_commit: str | None = None,
) -> dict[str, Any]:
    """One coin-day of 1m klines (kept: small), verified and recorded."""
    if symbol not in COINS:
        raise OfiError(f"{symbol} is not a study coin")
    guard(day, access)
    key = ("klines", symbol, day.isoformat())
    done = manifest(root).get(key)
    name = f"{symbol}-1m-{day.isoformat()}.zip"
    target = root / "klines" / symbol / name
    if done is not None and (
        done["status"] != "REDUCED"
        or (target.is_file() and of._file_sha256(target) == done["zip_sha256"])
    ):
        return {**done, "result": "ALREADY_RECORDED"}
    target.parent.mkdir(parents=True, exist_ok=True)
    url = f"{KLINE_ARCHIVE}/{symbol}/1m/{name}"
    entry: dict[str, Any] = {
        "kind": "klines",
        "study": STUDY_ID,
        "code_commit": code_commit,
        "coin": symbol,
        "date": day.isoformat(),
        "url": url,
    }
    work = target.with_suffix(".part")
    try:
        status = _download(url, work, fetch, sleep)
        if status != "OK":
            _append(root, {**entry, "status": status})
            return {**entry, "status": status, "result": status}
        klines = parse_klines(_zip_lines(work), symbol, day)
        os.replace(work, target)
    finally:
        work.unlink(missing_ok=True)
    entry |= {
        "status": "REDUCED",
        "zip_sha256": of._file_sha256(target),
        "file": f"klines/{symbol}/{name}",
        "minutes": len(klines),
        "missing_minutes": 1440 - len(klines),
    }
    _append(root, entry)
    return {**entry, "result": "REDUCED"}


# ---- loading for the runner -------------------------------------------------------


@dataclass
class CoinData:
    minutes: dict[int, dict[str, Any]]
    klines: dict[int, tuple[Decimal, Decimal]]
    invalid: set[int]  # minute ends touched by another day's outside rows
    day_status: dict[str, str]  # "REDUCED" or why not


def load(root: Path, symbol: str, first: date, last: date) -> CoinData:
    """Feature minutes and klines for ``first .. last`` (sha256-checked)."""
    listed = manifest(root)
    data = CoinData({}, {}, set(), {})
    for day in days(first, last):
        book = listed.get(("bookTicker", symbol, day.isoformat()))
        kline = listed.get(("klines", symbol, day.isoformat()))
        status = "NOT_REDUCED" if book is None else book["status"]
        if book is not None and status == "REDUCED":
            path = root / book["features"]
            if not path.is_file() or of._file_sha256(path) != book["features_sha256"]:
                raise OfiError(
                    f"{book['features']} is missing or does not match its sha256"
                )
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                for line in map(json.loads, handle):
                    data.minutes[int(line["t"])] = line
            start = ms_of(day)
            if book["rows_at_or_before_day_start"]:
                first_m = minute_of(book["first_before_ms"])
                data.invalid.update(range(first_m, start + 1, MINUTE_MS))
            if book["rows_after_day_end"]:
                last_m = minute_of(book["last_after_ms"])
                data.invalid.update(
                    range(start + DAY_MS + MINUTE_MS, last_m + 1, MINUTE_MS)
                )
        kline_status = "NOT_FETCHED" if kline is None else kline["status"]
        if kline is not None and kline_status == "REDUCED":
            path = root / kline["file"]
            if not path.is_file() or of._file_sha256(path) != kline["zip_sha256"]:
                raise OfiError(
                    f"{kline['file']} is missing or does not match its sha256"
                )
            data.klines.update(parse_klines(_zip_lines(path), symbol, day))
        data.day_status[day.isoformat()] = (
            "REDUCED"
            if status == "REDUCED" and kline_status == "REDUCED"
            else f"{status}/{kline_status}"
        )
    return data


# ---- grid points ---------------------------------------------------------------------


def _ln(x: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 34
        return x.ln()


def _book_ok(data: CoinData, first_end: int, last_end: int) -> str | None:
    """None when every minute ending in [first_end, last_end] is usable."""
    for m in range(first_end, last_end + 1, MINUTE_MS):
        line = data.minutes.get(m)
        if line is None:
            return "BOOK_MINUTE_MISSING"
        if m in data.invalid or not line["complete"]:
            return "BOOK_STATE_INCOMPLETE"
        if line["max_gap_ms"] is None or line["max_gap_ms"] > MAX_GAP_MS:
            return "BOOK_GAP_OVER_60S"
    return None


def features_at(data: CoinData, t: int) -> tuple[dict[str, Decimal] | None, str | None]:
    """The section 2 features at ``t`` or the reason the grid point drops."""
    problem = _book_ok(data, t - FEATURE_MS + MINUTE_MS, t)
    if problem:
        return None, problem
    before = data.minutes.get(t - FEATURE_MS)
    if before is None or before.get("mid2") is None or t - FEATURE_MS in data.invalid:
        return None, "BOOK_MINUTE_MISSING"
    window = [
        data.minutes[m] for m in range(t - FEATURE_MS + MINUTE_MS, t + 1, MINUTE_MS)
    ]
    volume = taker = Decimal(0)
    for opened in range(t - FEATURE_MS, t, MINUTE_MS):
        kline = data.klines.get(opened)
        if kline is None:
            return None, "KLINE_MISSING"
        volume += kline[0]
        taker += kline[1]
    if volume == 0:
        return None, "KLINE_ZERO_VOLUME"
    size = sum(int(w["size_area"]) for w in window)
    covered = sum(int(w["area_ms"]) for w in window)
    if size == 0:
        return None, "BOOK_STATE_INCOMPLETE"
    with localcontext() as ctx:
        ctx.prec = 34
        ofi = sum(int(w["ofi"]) for w in window)
        now = data.minutes[t]
        return {
            "R": _ln(Decimal(now["mid2"]) / Decimal(before["mid2"])),
            "TFI": (2 * taker - volume) / volume,
            "OFI": Decimal(ofi) * 2 * covered / size,
            "I1": Decimal(now["imb_area"]) / Decimal(now["area_ms"]),
        }, None


def outcome_at(
    data: CoinData, t: int, horizon: int, end: int
) -> tuple[Decimal | None, str | None]:
    """ln(mid at t + horizon / mid at t) in bps, or why not (never past ``end``)."""
    if t + horizon > end:
        return None, "OUTCOME_PAST_WINDOW"
    problem = _book_ok(data, t + MINUTE_MS, t + horizon)
    if problem:
        return None, f"OUTCOME_{problem}"
    later, now = data.minutes[t + horizon]["mid2"], data.minutes[t]["mid2"]
    return _ln(Decimal(later) / Decimal(now)) * 10_000, None


@dataclass
class Point:
    coin: str
    t: int
    x: dict[str, Decimal]
    y: Decimal | None
    extra: dict[int, Decimal | None]
    signs: tuple[int, ...]  # sign of each one-minute OFI in (t - 300 s, t]


def grid(
    data: CoinData, coin: str, first: date, last: date, *, outcomes: bool, end: int
) -> tuple[list[Point], dict[str, int], int]:
    """Valid grid points for t in ``first .. last``, drop counts, total points."""
    points: list[Point] = []
    dropped: dict[str, int] = {}
    total = 0
    for day in days(first, last):
        start = ms_of(day)
        for t in range(start, start + DAY_MS, MINUTE_MS):
            total += 1
            x, problem = features_at(data, t)
            y = None
            extra: dict[int, Decimal | None] = {}
            if x is not None and outcomes:
                y, problem = outcome_at(data, t, OUTCOME_MS, end)
                for h in DESCRIPTIVE_MS:
                    extra[h] = outcome_at(data, t, h, end)[0]
            if problem:
                dropped[problem] = dropped.get(problem, 0) + 1
                continue
            assert x is not None
            signs = tuple(
                (lambda v: (v > 0) - (v < 0))(int(data.minutes[m]["ofi"]))
                for m in range(t - FEATURE_MS + MINUTE_MS, t + 1, MINUTE_MS)
            )
            points.append(Point(coin, t, x, y, extra, signs))
    return points, dropped, total


# ---- calibration ------------------------------------------------------------------


def calibration_stats(points: Sequence[Point]) -> dict[str, Any]:
    """Per-feature mean and (population) standard deviation, and the nOFI
    10th/90th percentiles (nearest rank). No outcome is involved."""
    if len(points) < 2:
        raise OfiError("too few calibration grid points")
    out: dict[str, Any] = {"points": len(points)}
    with localcontext() as ctx:
        ctx.prec = 34
        for name in FEATURES:
            values = [p.x[name] for p in points]
            mean = sum(values, Decimal(0)) / len(values)
            sd = (
                sum(((v - mean) ** 2 for v in values), Decimal(0)) / len(values)
            ).sqrt()
            if sd == 0:
                raise OfiError(f"calibration standard deviation of {name} is zero")
            out[name] = {"mean": str(mean), "sd": str(sd)}
        ordered = sorted(p.x["OFI"] for p in points)
        n = len(ordered)
        out["nofi_p90"] = str(ordered[_rank(EVENT_PERCENTILE, n) - 1])
        out["nofi_p10"] = str(ordered[_rank(1 - EVENT_PERCENTILE, n) - 1])
    return out


def _rank(fraction: Decimal, n: int) -> int:
    """Nearest rank: ceil(fraction x n), at least 1."""
    return max(1, int((fraction * n).to_integral_value(rounding=ROUND_CEILING)))


def _z(point: Point, stats: dict[str, Any]) -> list[int]:
    with localcontext() as ctx:
        ctx.prec = 34
        return [
            int(
                (
                    (point.x[n] - Decimal(stats[n]["mean"]))
                    / Decimal(stats[n]["sd"])
                    * FIX
                ).quantize(Decimal(1), rounding=ROUND_HALF_EVEN)
            )
            for n in FEATURES
        ]


# ---- regression (per-coin intercepts) and the day-block bootstrap -------------------

K = len(FEATURES)
PAIRS = [(i, j) for i in range(K) for j in range(i, K)]
WIDTH = 1 + K + len(PAIRS) + K + 2  # n, sx, sxx, sxy, sy, syy


def point_sums(x: Sequence[int], y: int) -> list[int]:
    return [1, *x, *(x[i] * x[j] for i, j in PAIRS), *(v * y for v in x), y, y * y]


def add(a: list[int], b: Sequence[int]) -> list[int]:
    return [p + q for p, q in zip(a, b, strict=True)]


def fit(
    totals: Mapping[str, Sequence[int]], columns: Sequence[int] = tuple(range(K))
) -> tuple[list[Decimal], Decimal]:
    """OLS slopes on ``columns`` with a separate intercept per coin (within-coin
    centring), and the explained share of the within-coin variance."""
    k = len(columns)
    with localcontext() as ctx:
        ctx.prec = 60
        a = [[Decimal(0)] * k for _ in range(k)]
        c = [Decimal(0)] * k
        sst = Decimal(0)
        for s in totals.values():
            n = Decimal(s[0])
            if n == 0:
                continue
            sx = [Decimal(s[1 + i]) for i in range(K)]
            sxx = {pair: Decimal(s[1 + K + p]) for p, pair in enumerate(PAIRS)}
            sxy = [Decimal(s[1 + K + len(PAIRS) + i]) for i in range(K)]
            sy, syy = Decimal(s[-2]), Decimal(s[-1])
            for r, i in enumerate(columns):
                c[r] += sxy[i] - sx[i] * sy / n
                for q, j in enumerate(columns):
                    a[r][q] += sxx[(min(i, j), max(i, j))] - sx[i] * sx[j] / n
            sst += syy - sy * sy / n
        b = _solve(a, c)
        explained = sum((bi * ci for bi, ci in zip(b, c, strict=True)), Decimal(0))
        share = explained / sst if sst else Decimal(0)
        return [bi.quantize(Decimal("1E-12")) for bi in b], share.quantize(
            Decimal("1E-12")
        )


def _solve(a: list[list[Decimal]], c: list[Decimal]) -> list[Decimal]:
    n = len(c)
    m = [row[:] + [c[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        if m[pivot][col] == 0:
            raise OfiError("the regression is singular")
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(n):
            if r != col and m[r][col] != 0:
                f = m[r][col] / m[col][col]
                m[r] = [x - f * y for x, y in zip(m[r], m[col], strict=True)]
    return [m[i][n] / m[i][i] for i in range(n)]


def day_sums(
    points: Sequence[Point], stats: dict[str, dict[str, Any]], window: Sequence[date]
) -> list[dict[str, list[int]]]:
    """Per UTC day (every calendar day of the window) and coin: the regression
    sums of that day's grid points. ``y`` enters at 1e-9 bps."""
    index = {d: i for i, d in enumerate(window)}
    out = [{c: [0] * WIDTH for c in COINS} for _ in window]
    for p in points:
        assert p.y is not None
        day = datetime.fromtimestamp(p.t / 1000, UTC).date()
        y = int((p.y * FIX).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
        cell = out[index[day]]
        cell[p.coin] = add(cell[p.coin], point_sums(_z(p, stats[p.coin]), y))
    return out


def bound_index() -> int:
    """0-based index of the one-sided lower bound: int(q x B), q = 5 % / 49."""
    return (ALPHA_PERCENT * RESAMPLES) // (100 * TRIALS)


def bootstrap_b2(
    sums: Sequence[dict[str, list[int]]],
    *,
    resamples: int = RESAMPLES,
    seed: int = SEED,
    mean_block: int = MEAN_BLOCK,
) -> list[Decimal]:
    """Sorted b2 over stationary-bootstrap resamples of whole days (the V2
    draw scheme of statistics_v2: start at randrange(T); each next day jumps
    to randrange(T) when randrange(L) == 0, else moves on, wrapping). Each
    resample is fitted exactly from the days' sums."""
    size = len(sums)
    prefix = {c: [[0] * WIDTH] for c in COINS}
    for day in sums:
        for c in COINS:
            prefix[c].append(add(prefix[c][-1], day[c]))

    def segment(c: str, a: int, length: int) -> list[int]:
        """Sum of ``length`` days from ``a`` (wrapping)."""
        p = prefix[c]
        b = a + length
        if b <= size:
            return [q - r for q, r in zip(p[b], p[a], strict=True)]
        first = [q - r for q, r in zip(p[size], p[a], strict=True)]
        return add(first, p[b - size])

    rng = random.Random(seed)
    out = []
    for _ in range(resamples):
        runs: list[tuple[int, int]] = []
        start = index = rng.randrange(size)
        length = 1
        for _ in range(size - 1):
            if rng.randrange(mean_block) == 0:
                runs.append((start, length))
                start = index = rng.randrange(size)
                length = 1
            else:
                index = (index + 1) % size
                length += 1
        runs.append((start, length))
        totals = {}
        for c in COINS:
            acc = [0] * WIDTH
            for a, length in runs:
                acc = add(acc, segment(c, a, length))
            totals[c] = acc
        out.append(fit(totals)[0][2])
    return sorted(out)


def regression_block(
    points: Sequence[Point],
    stats: dict[str, Any],
    window: Sequence[date],
    *,
    bootstrap: bool,
) -> dict[str, Any]:
    sums = day_sums(points, stats, window)
    totals = {c: [0] * WIDTH for c in COINS}
    for day in sums:
        for c in COINS:
            totals[c] = add(totals[c], day[c])
    full, share = fit(totals)
    base_r, share_r = fit(totals, (0,))
    base_rt, share_rt = fit(totals, (0, 1))
    block: dict[str, Any] = {
        "grid_points": len(points),
        "coefficients": dict(
            zip(("b0_R", "b1_TFI", "b2_OFI", "b3_I1bar"), map(str, full), strict=True)
        ),
        "explained_share": {
            "R": str(share_r),
            "R_TFI": str(share_rt),
            "full": str(share),
        },
        "baselines": {
            "R": [str(v) for v in base_r],
            "R_TFI": [str(v) for v in base_rt],
        },
        "per_coin": {},
    }
    for c in COINS:
        if totals[c][0] > K + 1:
            block["per_coin"][c] = [str(v) for v in fit({c: totals[c]})[0]]
    months: dict[str, dict[str, list[int]]] = {}
    for d, day in zip(window, sums, strict=True):
        key = f"{d:%Y-%m}"
        months.setdefault(key, {c: [0] * WIDTH for c in COINS})
        for c in COINS:
            months[key][c] = add(months[key][c], day[c])
    block["per_month_b2"] = {}
    for key, tot in months.items():
        try:
            block["per_month_b2"][key] = str(fit(tot)[0][2])
        except OfiError:
            block["per_month_b2"][key] = None
    if bootstrap:
        draws = bootstrap_b2(sums)
        block["bootstrap"] = {
            "resamples": RESAMPLES,
            "seed": SEED,
            "mean_block_days": MEAN_BLOCK,
            "quantile": f"{ALPHA_PERCENT}% / {TRIALS}",
            "bound_index_0_based": bound_index(),
            "b2_lower_bound": str(draws[bound_index()]),
        }
    return block


# ---- events ----------------------------------------------------------------------


def events(
    points: Sequence[Point], stats: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Section 6: per coin, at most one event every 15 minutes (either side)."""
    out = []
    for c in COINS:
        hi, lo = Decimal(stats[c]["nofi_p90"]), Decimal(stats[c]["nofi_p10"])
        last: int | None = None
        for p in sorted((p for p in points if p.coin == c), key=lambda p: p.t):
            if last is not None and p.t < last + EVENT_SPACING_MS:
                continue
            side = None
            if p.x["OFI"] >= hi and all(s > 0 for s in p.signs) and p.x["I1"] > 0:
                side = "long"
            elif p.x["OFI"] <= lo and all(s < 0 for s in p.signs) and p.x["I1"] < 0:
                side = "short"
            if side is None:
                continue
            last = p.t
            sign = 1 if side == "long" else -1
            out.append(
                {
                    "coin": c,
                    "t": p.t,
                    "side": side,
                    "move_bps": None if p.y is None else sign * p.y,
                    "move_300s_bps": None
                    if p.extra.get(300_000) is None
                    else sign * p.extra[300_000],  # type: ignore[operator]
                    "move_3600s_bps": None
                    if p.extra.get(3_600_000) is None
                    else sign * p.extra[3_600_000],  # type: ignore[operator]
                }
            )
    return out


def event_summary(found: Sequence[dict[str, Any]]) -> dict[str, Any]:
    def mean(values: list[Decimal]) -> str | None:
        return (
            None
            if not values
            else str((sum(values, Decimal(0)) / len(values)).quantize(Decimal("1E-6")))
        )

    summary: dict[str, Any] = {"events": len(found)}
    for c in (*COINS, "all"):
        for side in ("long", "short", "both"):
            chosen = [
                e
                for e in found
                if (c == "all" or e["coin"] == c)
                and (side == "both" or e["side"] == side)
            ]
            summary[f"{c}:{side}"] = {
                "events": len(chosen),
                "mean_move_bps": mean(
                    [e["move_bps"] for e in chosen if e["move_bps"] is not None]
                ),
                "mean_move_300s_bps": mean(
                    [
                        e["move_300s_bps"]
                        for e in chosen
                        if e["move_300s_bps"] is not None
                    ]
                ),
                "mean_move_3600s_bps": mean(
                    [
                        e["move_3600s_bps"]
                        for e in chosen
                        if e["move_3600s_bps"] is not None
                    ]
                ),
            }
    return summary


# ---- reports, freeze and sealed stages --------------------------------------------


def write_report(
    out: Path, name: str, document: dict[str, Any], markdown: list[str]
) -> tuple[Path, str]:
    text = json.dumps(document, indent=2, sort_keys=True) + "\n"
    digest = hashlib.sha256(text.encode()).hexdigest()
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}-{digest[:16]}.json"
    path.write_text(text, encoding="utf-8", newline="\n")
    path.with_suffix(".md").write_text(
        "\n".join(
            [
                f"# {STUDY_ID}: {name}",
                "",
                f"{LABEL}. JSON sha256 `{digest}`.",
                "",
                *markdown,
                "",
            ]
        ),
        encoding="utf-8",
        newline="\n",
    )
    return path, digest


def _summary_lines(
    block: dict[str, Any], ev: dict[str, Any], dropped: dict[str, Any]
) -> list[str]:
    lines = [
        f"- Grid points used: {block['grid_points']}",
        f"- Coefficients: {block['coefficients']}",
        f"- Explained share (R / R+TFI / full): {block['explained_share']}",
    ]
    if "bootstrap" in block:
        lines.append(
            f"- b2 one-sided lower bound ({block['bootstrap']['quantile']}): {block['bootstrap']['b2_lower_bound']}"
        )
    lines += [
        f"- b2 by month: {block['per_month_b2']}",
        f"- Events: {ev['events']}; all coins both sides: {ev['all:both']}",
        f"- Dropped grid points: {dropped}",
    ]
    return lines


def develop(
    root: Path, out: Path, *, code_commit: str
) -> tuple[Path, str, dict[str, Any]]:
    """Calibration (features only), then one development run."""
    stats: dict[str, Any] = {}
    calibration_dropped: dict[str, Any] = {}
    dev_points: list[Point] = []
    dev_dropped: dict[str, Any] = {}
    dev_end = ms_of(DEVELOPMENT[1]) + DAY_MS
    for coin in COINS:
        data = load(root, coin, CALIBRATION[0], DEVELOPMENT[1])
        cal, dropped, total = grid(
            data, coin, *CALIBRATION, outcomes=False, end=ms_of(CALIBRATION[1]) + DAY_MS
        )
        stats[coin] = calibration_stats(cal)
        calibration_dropped[coin] = {"total": total, "dropped": dropped}
        points, dropped, total = grid(
            data, coin, *DEVELOPMENT, outcomes=True, end=dev_end
        )
        dev_points += points
        dev_dropped[coin] = {
            "total": total,
            "dropped": dropped,
            "days": data.day_status,
        }
    window = days(*DEVELOPMENT)
    block = regression_block(dev_points, stats, window, bootstrap=True)
    found = events(dev_points, stats)
    b2 = Decimal(block["coefficients"]["b2_OFI"])
    gate = b2 > 0
    document: dict[str, Any] = {
        "label": LABEL,
        "study": STUDY_ID,
        "stage": "develop",
        "evidence": False,
        "code_commit": code_commit,
        "prereg_sha256": _prereg_sha256(),
        "windows": {
            "calibration": [str(d) for d in CALIBRATION],
            "development": [str(d) for d in DEVELOPMENT],
        },
        "calibration": stats,
        "calibration_grid": calibration_dropped,
        "development": block,
        "development_grid": dev_dropped,
        "events": event_summary(found),
        "development_gate": {
            "rule": "b2 point estimate on development > 0",
            "b2": str(b2),
            "passed": gate,
            "result": "GATE_PASSED (sealed window may be read once, after the freeze record)"
            if gate
            else "NOT_CONFIRMED",
        },
    }
    path, digest = write_report(
        out,
        "develop",
        document,
        _summary_lines(
            block, document["events"], {c: v["dropped"] for c, v in dev_dropped.items()}
        )
        + [f"- Development gate: {document['development_gate']['result']}"],
    )
    return path, digest, document


def _prereg_sha256(path: Path = PREREG_PATH) -> str:
    """The committed pre-registration text's sha256 (run from the repository
    root, like the other study commands); a missing file is refused."""
    if not path.is_file():
        raise OfiError(f"{path} not found: run from the repository root")
    return of._file_sha256(path)


def freeze(report: Path, out: Path, *, code_commit: str) -> tuple[Path, str]:
    """The freeze record: the development report's facts, written before any
    2024 file is downloaded."""
    document = json.loads(report.read_text("utf-8"))
    if document.get("study") != STUDY_ID or document.get("stage") != "develop":
        raise OfiError("not a development report of this study")
    if document["code_commit"] != code_commit:
        raise OfiError(
            "the development report was made on another commit; freeze refused"
        )
    record = {
        "label": LABEL,
        "study": STUDY_ID,
        "kind": "freeze-record",
        "code_commit": code_commit,
        "prereg_sha256": _prereg_sha256(),
        "development_report_sha256": of._file_sha256(report),
        "calibration": document["calibration"],
        "development_gate": document["development_gate"],
    }
    text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    out.mkdir(parents=True, exist_ok=True)
    path = out / "freeze-record.json"
    if path.exists():
        raise OfiError("a freeze record already exists; it is written once")
    path.write_text(text, encoding="utf-8", newline="\n")
    return path, hashlib.sha256(text.encode()).hexdigest()


def verify_freeze(
    path: Path, posted_sha256: str, *, code_commit: str
) -> tuple[SealedAccess, dict[str, Any]]:
    if not path.is_file():
        raise OfiError("no freeze record: the sealed stage is refused")
    text = path.read_bytes()
    digest = hashlib.sha256(text).hexdigest()
    if digest != posted_sha256.strip().lower():
        raise OfiError("the freeze record does not match the posted sha256; refused")
    record = json.loads(text)
    if record.get("study") != STUDY_ID or record.get("kind") != "freeze-record":
        raise OfiError("not a freeze record of this study")
    if record["code_commit"] != code_commit:
        raise OfiError("the code changed after the freeze record; refused")
    if record["prereg_sha256"] != _prereg_sha256():
        raise OfiError("the pre-registration text changed after the freeze; refused")
    if not record["development_gate"]["passed"]:
        raise OfiError(
            "the development gate was missed (NOT_CONFIRMED): the 2024 files are never downloaded"
        )
    return SealedAccess(digest), record


def claim_sealed(out: Path, access: SealedAccess) -> None:
    """The sealed result is computed once. The claim is written before any
    2024 file is fetched. A run interrupted while downloading (no result yet)
    may resume under the same freeze record. Once the result is written the
    claim is marked complete and every later run is refused."""
    out.mkdir(parents=True, exist_ok=True)
    path = out / "sealed-claim.json"
    try:
        with path.open("x", encoding="utf-8") as handle:
            json.dump(
                {"study": STUDY_ID, "freeze_sha256": access.freeze_sha256}, handle
            )
        return
    except FileExistsError:
        pass
    claim = json.loads(path.read_text("utf-8"))
    if claim.get("result_sha256") is not None:
        raise OfiError(
            "the sealed stage already ran (sealed-claim.json holds its result); refused"
        )
    if claim.get("freeze_sha256") != access.freeze_sha256:
        raise OfiError("the sealed claim names another freeze record; refused")


def complete_claim(out: Path, result_sha256: str) -> None:
    path = out / "sealed-claim.json"
    claim = json.loads(path.read_text("utf-8"))
    claim["result_sha256"] = result_sha256
    path.write_text(json.dumps(claim, sort_keys=True), encoding="utf-8")


def sealed(
    root: Path,
    out: Path,
    freeze_path: Path,
    posted_sha256: str,
    *,
    code_commit: str,
    fetch: of.Fetch = of.http_fetch,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[Path, str, dict[str, Any]]:
    access, record = verify_freeze(freeze_path, posted_sha256, code_commit=code_commit)
    claim_sealed(out, access)
    for coin in COINS:
        for day in days(*SEALED):
            reduce_book_day(
                root,
                coin,
                day,
                access=access,
                fetch=fetch,
                sleep=sleep,
                code_commit=code_commit,
            )
            fetch_kline_day(
                root,
                coin,
                day,
                access=access,
                fetch=fetch,
                sleep=sleep,
                code_commit=code_commit,
            )
    stats = record["calibration"]
    sealed_end = ms_of(SEALED[1]) + DAY_MS
    points: list[Point] = []
    grid_info: dict[str, Any] = {}
    valid_days: dict[str, int] = {}
    for coin in COINS:
        data = load(root, coin, DEVELOPMENT[1], SEALED[1])
        found, dropped, total = grid(data, coin, *SEALED, outcomes=True, end=sealed_end)
        points += found
        grid_info[coin] = {"total": total, "dropped": dropped}
        valid_days[coin] = sum(
            1 for d in days(*SEALED) if data.day_status[d.isoformat()] == "REDUCED"
        )
    window = days(*SEALED)
    block = regression_block(points, stats, window, bootstrap=True)
    found_events = events(points, stats)
    moves = [e["move_bps"] for e in found_events if e["move_bps"] is not None]
    windows15 = sum(1 for p in points if p.t % OUTCOME_MS == 0)
    lower = Decimal(block["bootstrap"]["b2_lower_bound"])
    mean_move = sum(moves, Decimal(0)) / len(moves) if moves else None
    if min(valid_days.values()) < MIN_SEALED_DAYS or windows15 < MIN_WINDOWS:
        outcome = "UNDERPOWERED"
    elif lower <= 0:
        outcome = "NOT_CONFIRMED"
    elif len(moves) < MIN_SEALED_EVENTS:
        outcome = "UNDERPOWERED"
    elif mean_move is not None and mean_move >= FLOOR_BPS:
        outcome = "PREDICTIVE_CONFIRMED_ABOVE_FLOOR"
    else:
        outcome = "PREDICTIVE_CONFIRMED_BELOW_FLOOR"
    document: dict[str, Any] = {
        "label": LABEL,
        "study": STUDY_ID,
        "stage": "sealed",
        "evidence": False,
        "code_commit": code_commit,
        "freeze_sha256": access.freeze_sha256,
        "sealed": block,
        "sealed_grid": grid_info,
        "valid_sealed_days": valid_days,
        "non_overlapping_15m_windows": windows15,
        "events": event_summary(found_events),
        "floor": {
            "bps": str(FLOOR_BPS),
            "events_needed": MIN_SEALED_EVENTS,
            "mean_move_bps": None
            if mean_move is None
            else str(mean_move.quantize(Decimal("1E-6"))),
        },
        "outcome": outcome,
        "note": "No PASS; nothing here is actionable.",
    }
    path, digest = write_report(
        out,
        "sealed",
        document,
        _summary_lines(
            block, document["events"], {c: v["dropped"] for c, v in grid_info.items()}
        )
        + [f"- Outcome: **{outcome}**"],
    )
    complete_claim(out, digest)
    return path, digest, document


def reduce_range(
    root: Path,
    coins: Sequence[str],
    first: date,
    last: date,
    *,
    code_commit: str,
    report: Callable[[str], None] = print,
) -> None:
    """The operator's development download (never a 2024 day: :func:`guard`)."""
    for day in days(first, last):
        guard(day, None)
    for coin in coins:
        for day in days(first, last):
            book = reduce_book_day(root, coin, day, code_commit=code_commit)
            kline = fetch_kline_day(root, coin, day, code_commit=code_commit)
            report(
                f"{coin} {day}: bookTicker {book['result']}, klines {kline['result']}"
            )
