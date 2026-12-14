"""Track A part 1: the aggregate-trades reducer (``futures-orderflow-a-v1``).

Approved in ``owner-answer:orderflow-a-prereg`` with the build answers in
``owner-answer:orderflow-a-build-rows`` and the storage plan in comment
7699224077 on #516. Research data only; nothing here trades.

**Sources, one reducer:** the public USDⓈ-M daily aggregate-trades archive
(``<SYM>-aggTrades-<day>.zip`` with its ``.CHECKSUM``) and the recorder's raw
usdm ``aggTrade`` messages go through the same :func:`reduce_day`, so a
forward confirmation computes identical features on live data. Columns:
agg id, price, quantity, first id, last id, time (ms), buyer is maker. A CSV
header is skipped only when line 1 starts with ``agg_trade_id``.

**Output, per coin and UTC day** (``footprints/<SYM>/<day>.jsonl.gz``, 1440
lines): per minute either ``GAP`` with the reason or ``OK`` with

- ``rows``: ``[row price, buy base, sell base, buy quote, sell quote, buy
  trades, sell trades]`` per price row (exact quote sums; trades are the
  underlying trades ``l - f + 1``);
- per side (``buy`` = the buyer was the aggressor): base, quote and trade
  totals, quote value in size buckets ``<10k, 10-50k, 50-250k, 250k-1M,
  >=1M`` USDT (a value exactly at an edge goes in the upper bucket), and the
  count and value of sweeps that start in the minute.

**Price rows:** BTCUSDT 1 and ETHUSDT 0.1 USDT; every other coin, per UTC
day, the largest value of the form 1, 2 or 5 x 10^k that is <= 0.02 % of the
previous day's close (no tick size). A trade's row is its price rounded down
to a multiple of the row. The row and its reference close go in the day's
manifest line.

**Sweeps:** a greedy run of consecutive same-side aggregate trades that ends
at the first trade on the other side, at a better price for the aggressor,
or more than 1,000 ms after the run's first trade (that trade starts the next
run). A run is a sweep when it has >= 5 aggregate trades, its last price has
moved >= 0.05 % from its first in the aggressor's direction, and its value is
at least the coin's large-trade threshold (250,000 USDT BTC/ETH, 50,000
others). It counts once, in the minute of its first trade.

**Gaps:** an aggregate-trade id jump marks the minutes from the last trade to
the next as GAP; for the recorder source, recorder gaps (``gaps.jsonl``,
restarts included) do too. Each manifest line keeps the day's first and last
ids so a day-boundary id jump can be checked when windows are built.

**Storage:** ``ORDERFLOW_A_DATA_DIR`` (environment or ``.env``) holds ``tmp/``
(the current day's zip only: verified, reduced, deleted) and ``footprints/``.
A day is refused when the drive's free space is under the 20 GB floor, which
is shared with the raw archive on the same drive. No file dated 2024-01-01 or
later is fetched until a graduation record whose sha256 matches the posted
one is given.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import os
import shutil
import time
import zipfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

STUDY_ID = "futures-orderflow-a-v1"
REDUCER_VERSION = "orderflow-a-reducer-v1"
COINS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT", "DOGEUSDT")
FIXED_ROWS = {"BTCUSDT": Decimal("1"), "ETHUSDT": Decimal("0.1")}
ROW_FRACTION = Decimal("0.0002")
LARGE = {"BTCUSDT": Decimal(250_000), "ETHUSDT": Decimal(250_000)}
LARGE_OTHERS = Decimal(50_000)
BUCKETS = (Decimal(10_000), Decimal(50_000), Decimal(250_000), Decimal(1_000_000))
SWEEP_TRADES = 5
SWEEP_MS = 1_000
SWEEP_MOVE = Decimal("0.0005")  # 0.05 %, the amended sweep condition
FLOOR_BYTES = 20 * 10**9
SEALED_FROM = date(2024, 1, 1)
DATA_ENV = "ORDERFLOW_A_DATA_DIR"
ARCHIVE = "https://data.binance.vision/data/futures/um/daily/aggTrades"
HEADER = "agg_trade_id"
MINUTE_MS = 60_000
DAY_MS = 86_400_000
LABEL = "RESEARCH - reduced aggregate trades, not evidence by itself"


class ReduceError(RuntimeError):
    """A day cannot be reduced safely; nothing of it is kept."""


@dataclass(frozen=True)
class Trade:
    agg_id: int
    price: Decimal
    quantity: Decimal
    first_id: int
    last_id: int
    time_ms: int
    buyer_maker: bool

    @property
    def side(self) -> str:
        return "sell" if self.buyer_maker else "buy"  # maker buyer: seller aggressed


# ---- sources ----------------------------------------------------------------


def csv_trades(lines: Iterable[str]) -> Iterator[Trade]:
    """The archive CSV; line 1 is skipped only when it is the header."""
    first = True
    for row in csv.reader(lines):
        if not row:
            continue
        if first:
            first = False
            if row[0].strip().startswith(HEADER):
                continue
        if len(row) != 7:
            raise ReduceError(f"expected 7 columns, got {len(row)}")
        yield Trade(
            int(row[0]),
            Decimal(row[1]),
            Decimal(row[2]),
            int(row[3]),
            int(row[4]),
            int(row[5]),
            row[6].strip().lower() == "true",
        )


def recorder_trades(records: Iterable[dict[str, Any]], symbol: str) -> Iterator[Trade]:
    """The recorder's raw usdm ``aggTrade`` messages for ``symbol``."""
    for record in records:
        message = record.get("msg")
        data = message.get("data") if isinstance(message, dict) else None
        if not isinstance(data, dict) or data.get("e") != "aggTrade":
            continue
        if data.get("s") != symbol:
            continue
        yield Trade(
            int(data["a"]),
            Decimal(str(data["p"])),
            Decimal(str(data["q"])),
            int(data["f"]),
            int(data["l"]),
            int(data["T"]),
            bool(data["m"]),
        )


# ---- rows -------------------------------------------------------------------


def decimal_row(previous_close: Decimal) -> Decimal:
    """The largest 1, 2 or 5 x 10^k that is <= 0.02 % of the close (one
    implementation, shared with the recorder's summaries)."""
    from trading_platform_api.recorder.symbols import SymbolError
    from trading_platform_api.recorder.symbols import decimal_row as shared

    try:
        return shared(previous_close)
    except SymbolError as exc:
        raise ReduceError(str(exc)) from None


def row_for(symbol: str, previous_close: Decimal | None) -> Decimal:
    if symbol in FIXED_ROWS:
        return FIXED_ROWS[symbol]
    if previous_close is None:
        raise ReduceError(f"{symbol}: no previous close for the per-day row")
    return decimal_row(previous_close)


def bucket(value: Decimal) -> int:
    """0..4 for <10k, 10-50k, 50-250k, 250k-1M, >=1M (edges go up)."""
    for index, edge in enumerate(BUCKETS):
        if value < edge:
            return index
    return len(BUCKETS)


# ---- the reducer --------------------------------------------------------------


@dataclass
class _Side:
    base: Decimal = Decimal(0)
    quote: Decimal = Decimal(0)
    trades: int = 0
    buckets: list[Decimal] = field(default_factory=lambda: [Decimal(0)] * 5)
    sweeps: int = 0
    sweep_value: Decimal = Decimal(0)


@dataclass
class _Run:
    side: str
    first_ms: int
    first_price: Decimal
    last_price: Decimal
    count: int
    value: Decimal


def _amount(value: Decimal) -> str:
    return "0" if value == 0 else format(value.normalize(), "f")


@dataclass
class DayReducer:
    symbol: str
    day: str
    row: Decimal
    forced: dict[int, str] = field(default_factory=dict)
    strict: bool = True  # archive days must hold only that day's trades

    def __post_init__(self) -> None:
        self.start = int(
            datetime.fromisoformat(self.day).replace(tzinfo=UTC).timestamp() * 1000
        )
        self.large = LARGE.get(self.symbol, LARGE_OTHERS)
        self.cells: dict[int, dict[Decimal, list[Any]]] = {}
        self.sides: dict[int, dict[str, _Side]] = {}
        self.status: list[str | None] = [None] * 1440
        for minute, reason in self.forced.items():
            if 0 <= minute < 1440:
                self.status[minute] = reason
        self.first_id: int | None = None
        self.last_id: int | None = None
        self.last_ms: int | None = None
        self.agg_trades = 0
        self.id_breaks = 0
        self.run: _Run | None = None
        self.sweeps = 0

    def _minute(self, moment: int) -> int:
        return (moment - self.start) // MINUTE_MS

    def _mark(self, first: int, last: int, reason: str) -> None:
        for minute in range(max(first, 0), min(last, 1439) + 1):
            if self.status[minute] is None:
                self.status[minute] = reason

    def _side(self, minute: int, side: str) -> _Side:
        return self.sides.setdefault(minute, {}).setdefault(side, _Side())

    def _close_run(self) -> None:
        run = self.run
        self.run = None
        if run is None or run.count < SWEEP_TRADES or run.value < self.large:
            return
        move = (
            run.last_price >= run.first_price * (1 + SWEEP_MOVE)
            if run.side == "buy"
            else run.last_price <= run.first_price * (1 - SWEEP_MOVE)
        )
        if not move:
            return
        minute = self._minute(run.first_ms)
        if 0 <= minute < 1440:
            cell = self._side(minute, run.side)
            cell.sweeps += 1
            cell.sweep_value += run.value
            self.sweeps += 1

    def _sweep(self, trade: Trade, value: Decimal) -> None:
        run = self.run
        if run is not None:
            worse_or_equal = (
                trade.price >= run.last_price
                if run.side == "buy"
                else trade.price <= run.last_price
            )
            if (
                trade.side == run.side
                and worse_or_equal
                and trade.time_ms - run.first_ms <= SWEEP_MS
            ):
                run.last_price = trade.price
                run.count += 1
                run.value += value
                return
            self._close_run()
        self.run = _Run(trade.side, trade.time_ms, trade.price, trade.price, 1, value)

    def add(self, trade: Trade) -> None:
        if self.last_id is not None and trade.agg_id <= self.last_id:
            return  # the same aggregate trade again
        if self.last_id is not None and trade.agg_id != self.last_id + 1:
            self.id_breaks += 1
            assert self.last_ms is not None
            self._mark(
                self._minute(self.last_ms), self._minute(trade.time_ms), "TRADE_ID_GAP"
            )
        if self.first_id is None:
            self.first_id = trade.agg_id
        self.last_id, self.last_ms = trade.agg_id, trade.time_ms
        minute = self._minute(trade.time_ms)
        if not 0 <= minute < 1440:
            if self.strict:
                raise ReduceError(f"{self.symbol} {self.day}: a trade outside the day")
            return  # recorder files hold whole receive hours; the next day's trade
        self.agg_trades += 1
        value = trade.price * trade.quantity
        count = trade.last_id - trade.first_id + 1
        row = trade.price - trade.price % self.row
        cell = self.cells.setdefault(minute, {}).setdefault(
            row, [Decimal(0), Decimal(0), Decimal(0), Decimal(0), 0, 0]
        )
        index = 0 if trade.side == "buy" else 1
        cell[index] += trade.quantity
        cell[2 + index] += value
        cell[4 + index] += count
        side = self._side(minute, trade.side)
        side.base += trade.quantity
        side.quote += value
        side.trades += count
        side.buckets[bucket(value)] += value
        self._sweep(trade, value)

    def finish(self) -> None:
        self._close_run()
        if self.first_id is None:
            self._mark(0, 1439, "NO_TRADE_RECORDED")

    def lines(self) -> Iterator[dict[str, Any]]:
        for minute in range(1440):
            line: dict[str, Any] = {"t": self.start + minute * MINUTE_MS}
            reason = self.status[minute]
            if reason is not None:
                line.update(status="GAP", reason=reason)
                yield line
                continue
            line["status"] = "OK"
            line["rows"] = [
                [
                    _amount(price),
                    _amount(c[0]),
                    _amount(c[1]),
                    _amount(c[2]),
                    _amount(c[3]),
                    c[4],
                    c[5],
                ]
                for price, c in sorted(self.cells.get(minute, {}).items())
            ]
            for name in ("buy", "sell"):
                side = self.sides.get(minute, {}).get(name, _Side())
                line[name] = {
                    "base": _amount(side.base),
                    "quote": _amount(side.quote),
                    "trades": side.trades,
                    "buckets": [_amount(v) for v in side.buckets],
                    "sweeps": side.sweeps,
                    "sweep_value": _amount(side.sweep_value),
                }
            yield line


def reduce_day(
    trades: Iterable[Trade],
    symbol: str,
    day: str,
    row: Decimal,
    forced: dict[int, str] | None = None,
    *,
    strict: bool = True,
) -> DayReducer:
    reducer = DayReducer(symbol, day, row, dict(forced or {}), strict)
    for trade in trades:
        reducer.add(trade)
    reducer.finish()
    return reducer


def write_footprint(reducer: DayReducer, path: Path) -> tuple[str, int]:
    path.parent.mkdir(parents=True, exist_ok=True)
    work = path.with_suffix(".tmp")
    with gzip.GzipFile(work, "wb", 6, mtime=0) as handle:
        for line in reducer.lines():
            handle.write((json.dumps(line, separators=(",", ":")) + "\n").encode())
    os.replace(work, path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return digest, path.stat().st_size


# ---- storage, guard and the archive day -----------------------------------------


def data_dir(
    given: Path | None = None,
    env_file: Path = Path(".env"),
    environ: dict[str, str] | None = None,
) -> Path:
    if given is not None:
        return given
    env = os.environ if environ is None else environ
    value = (env.get(DATA_ENV) or "").strip()
    if not value and env_file.is_file():
        for line in env_file.read_text("utf-8").splitlines():
            key, sep, raw = line.strip().partition("=")
            if sep and key.strip() == DATA_ENV:
                value = raw.strip().strip("'\"")
    if not value:
        raise ReduceError(f"Set {DATA_ENV} (environment or .env) to the data folder.")
    return Path(value)


def prepare_root(root: Path) -> None:
    """Create the data folder with ``tmp/`` and ``footprints/`` (a fresh
    ``ORDERFLOW_A_DATA_DIR`` is fine); a path that cannot be created is
    refused with its name."""
    try:
        for folder in (root / "tmp", root / "footprints"):
            folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ReduceError(
            f"DATA_FOLDER_UNAVAILABLE: cannot create the data folder {root} "
            f"({exc.strerror or exc}); check {DATA_ENV}"
        ) from None


def check_floor(root: Path, floor: int = FLOOR_BYTES) -> int:
    prepare_root(root)  # disk_usage needs an existing folder
    free = shutil.disk_usage(root).free
    if free < floor:
        raise ReduceError(
            f"FREE_SPACE_FLOOR: {free} bytes free on the drive, floor {floor}"
            " (shared with the raw archive); the day was not started"
        )
    return free


def check_sealed(
    day: str, graduation: Path | None, expected_sha256: str | None
) -> None:
    """No file from 2024-01-01 on before the graduation record exists."""
    if date.fromisoformat(day) < SEALED_FROM:
        return
    if graduation is None or not expected_sha256:
        raise ReduceError(
            f"{day} is in the sealed period: no file from 2024-01-01 on is fetched"
            " until the graduation record's sha256 is posted"
        )
    text = graduation.read_bytes()
    if hashlib.sha256(text).hexdigest() != expected_sha256:
        raise ReduceError("the graduation record does not match the posted sha256")
    record = json.loads(text)
    if record.get("study") != STUDY_ID or not record.get("graduates"):
        raise ReduceError("not a graduating record of this study")


Fetch = Callable[[str, Path], None]


def http_fetch(url: str, target: Path) -> None:
    import httpx

    with httpx.stream("GET", url, timeout=120.0, follow_redirects=True) as response:
        response.raise_for_status()
        with target.open("wb") as handle:
            for chunk in response.iter_bytes(1 << 20):
                handle.write(chunk)


RETRY_DELAYS = (10.0, 60.0, 300.0)  # seconds before retries 1, 2 and 3


def _transient(exc: BaseException) -> bool:
    """A network failure worth retrying: no connection (DNS included), a
    read timeout, a broken response, or a 5xx from the archive."""
    import httpx

    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(
        exc,
        (
            httpx.ConnectError,
            httpx.ConnectTimeout,
            httpx.ReadTimeout,
            httpx.RemoteProtocolError,
        ),
    )


def fetch_with_retry(
    fetch: Fetch,
    url: str,
    target: Path,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """``fetch`` with up to 3 retries (10 s, 60 s, 300 s) on a transient
    network error; a partial file is removed before each retry. Still failing:
    ``NETWORK_UNAVAILABLE`` (the day is refused, nothing recorded)."""
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            fetch(url, target)
            return
        except Exception as exc:
            target.unlink(missing_ok=True)
            if not _transient(exc):
                raise
            if attempt == len(RETRY_DELAYS):
                raise ReduceError(
                    f"NETWORK_UNAVAILABLE: {url} failed {attempt + 1} times "
                    f"(last: {type(exc).__name__}: {exc}); the day was not reduced"
                ) from None
            sleep(RETRY_DELAYS[attempt])


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def manifest_path(root: Path) -> Path:
    return root / "footprints" / "manifest.jsonl"


def reduced(root: Path) -> dict[tuple[str, str], dict[str, Any]]:
    path = manifest_path(root)
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text("utf-8").splitlines():
        if line.strip():
            entry = json.loads(line)
            out[(entry["symbol"], entry["day"])] = entry
    return out


def _append(root: Path, entry: dict[str, Any]) -> None:
    path = manifest_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _fetch_and_reduce(
    tmp: Path,
    symbol: str,
    day: str,
    row: Decimal,
    output: Path,
    fetch: Fetch,
    sleep: Callable[[float], None],
) -> tuple[str, str, DayReducer, str, int]:
    """Fetch and verify one archive day in ``tmp``, reduce it to ``output``;
    the zip and its checksum are always deleted."""
    tmp.mkdir(parents=True, exist_ok=True)
    name = f"{symbol}-aggTrades-{day}.zip"
    url = f"{ARCHIVE}/{symbol}/{name}"
    zip_path, check_path = tmp / name, tmp / f"{name}.CHECKSUM"
    try:
        fetch_with_retry(fetch, f"{url}.CHECKSUM", check_path, sleep)
        fetch_with_retry(fetch, url, zip_path, sleep)
        expected = check_path.read_text("utf-8").split()[0].strip().lower()
        actual = _file_sha256(zip_path)
        if actual != expected:
            raise ReduceError(f"{name}: sha256 {actual} does not match its .CHECKSUM")
        with zipfile.ZipFile(zip_path) as archive:
            members = [m for m in archive.namelist() if m.endswith(".csv")]
            if len(members) != 1:
                raise ReduceError(f"{name}: expected one CSV member, got {members}")
            with archive.open(members[0]) as raw:
                text = io.TextIOWrapper(raw, encoding="utf-8")
                reducer = reduce_day(csv_trades(text), symbol, day, row)
        digest, size = write_footprint(reducer, output)
    finally:
        zip_path.unlink(missing_ok=True)
        check_path.unlink(missing_ok=True)
    return url, actual, reducer, digest, size


def archive_day(
    root: Path,
    symbol: str,
    day: str,
    previous_close: dict[str, Any] | None,
    *,
    fetch: Fetch = http_fetch,
    sleep: Callable[[float], None] = time.sleep,
    graduation: Path | None = None,
    graduation_sha256: str | None = None,
    floor: int = FLOOR_BYTES,
    now: datetime | None = None,
    code_commit: str | None = None,
) -> dict[str, Any]:
    """Fetch, verify, reduce and record one archive day; the zip is deleted.
    ``code_commit`` (the checked-out commit) is recorded on the manifest line."""
    if symbol not in COINS:
        raise ReduceError(f"{symbol} is not a study coin")
    check_sealed(day, graduation, graduation_sha256)
    done = reduced(root).get((symbol, day))
    if done is not None:
        output = root / done["output"]
        if output.is_file() and _file_sha256(output) == done["output_sha256"]:
            return {**done, "status": "ALREADY_REDUCED"}
    free = check_floor(root, floor)
    close = None if previous_close is None else Decimal(str(previous_close["close"]))
    row = row_for(symbol, close)
    output = root / "footprints" / symbol / f"{day}.jsonl.gz"
    url, actual, reducer, digest, size = _fetch_and_reduce(
        root / "tmp", symbol, day, row, output, fetch, sleep
    )
    entry = {
        "label": LABEL,
        "study": STUDY_ID,
        "reducer": REDUCER_VERSION,
        "code_commit": code_commit,
        "symbol": symbol,
        "day": day,
        "source": {"kind": "binance-archive", "url": url, "zip_sha256": actual},
        "row": _amount(row),
        "row_rule": "fixed"
        if symbol in FIXED_ROWS
        else "decimal 1/2/5 x 10^k <= 0.02% of the previous close",
        "previous_close": previous_close,
        "first_agg_id": reducer.first_id,
        "last_agg_id": reducer.last_id,
        "agg_trades": reducer.agg_trades,
        "id_breaks": reducer.id_breaks,
        "minutes_gap": sum(1 for s in reducer.status if s is not None),
        "sweeps": reducer.sweeps,
        "output": f"footprints/{symbol}/{day}.jsonl.gz",
        "output_sha256": digest,
        "output_bytes": size,
        "free_bytes_before": free,
        "reduced_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"),
    }
    _append(root, entry)
    return {**entry, "status": "REDUCED"}


def previous_closes(
    klines_root: Path, symbol: str, days: list[str]
) -> dict[str, dict[str, Any]]:
    """Each day's previous 1d close from the validated perpetual klines."""
    from trading_platform_api.futures_api import load_dataset

    loaded = load_dataset(klines_root, symbol, "klines", "1d")
    by_day = {
        datetime.fromtimestamp(int(r[0]) / 1000, UTC).date().isoformat(): r
        for r in loaded.rows
    }
    out: dict[str, dict[str, Any]] = {}
    for day in days:
        before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        row = by_day.get(before)
        if row is not None:
            out[day] = {
                "date": before,
                "close": row[4],
                "klines_sha256": loaded.sha256,
            }
    return out


def storage_report(root: Path) -> dict[str, Any]:
    """Bytes per coin-day, measured from the files written."""
    per: dict[str, dict[str, Any]] = {}
    for (symbol, _day), entry in sorted(reduced(root).items()):
        path = root / entry["output"]
        if not path.is_file():
            continue
        item = per.setdefault(symbol, {"days": 0, "bytes": 0})
        item["days"] += 1
        item["bytes"] += path.stat().st_size
    for item in per.values():
        item["bytes_per_coin_day"] = (
            item["bytes"] // item["days"] if item["days"] else 0
        )
    usage = shutil.disk_usage(root) if root.exists() else None
    return {
        "per_symbol": per,
        "total_bytes": sum(i["bytes"] for i in per.values()),
        "drive_free_bytes": None if usage is None else usage.free,
        "floor_bytes": FLOOR_BYTES,
    }


# ---- the consistency gate (before Part 2 screening) ------------------------------

# Fixed before looking at any data: the 15th of the sandbox window's first,
# middle (18th) and last month, for every coin.
GATE_DAYS = ("2021-01-15", "2022-06-15", "2023-12-15")


def consistency_gate(
    root: Path,
    *,
    fetch: Fetch = http_fetch,
    sleep: Callable[[float], None] = time.sleep,
    floor: int = FLOOR_BYTES,
    symbols: Iterable[str] = COINS,
    days: Iterable[str] = GATE_DAYS,
) -> dict[str, Any]:
    """Re-reduce the fixed sample with the current code and require each
    footprint's sha256 to equal its manifest line; otherwise refuse, listing
    the days. Nothing in ``footprints/`` or the manifest is changed."""
    check_floor(root, floor)
    done = reduced(root)
    work = root / "tmp" / "gate"
    checked: list[dict[str, Any]] = []
    problems: list[str] = []
    try:
        for symbol in symbols:
            for day in days:
                entry = done.get((symbol, day))
                if entry is None:
                    problems.append(f"{symbol} {day} NOT_REDUCED")
                    continue
                close = entry.get("previous_close")
                row = row_for(
                    symbol, None if close is None else Decimal(str(close["close"]))
                )
                # The same base name as footprints/<SYMBOL>/<day>.jsonl.gz:
                # the gzip header records the file name, so it must match.
                output = work / symbol / f"{day}.jsonl.gz"
                _, zip_sha256, _, digest, _ = _fetch_and_reduce(
                    work, symbol, day, row, output, fetch, sleep
                )
                output.unlink(missing_ok=True)
                item = {
                    "symbol": symbol,
                    "day": day,
                    "manifest_sha256": entry["output_sha256"],
                    "current_sha256": digest,
                    "manifest_code_commit": entry.get("code_commit"),
                }
                checked.append(item)
                if zip_sha256 != entry["source"]["zip_sha256"]:
                    problems.append(f"{symbol} {day} SOURCE_ZIP_CHANGED")
                elif _amount(row) != entry["row"]:
                    problems.append(f"{symbol} {day} ROW_CHANGED")
                elif digest != entry["output_sha256"]:
                    problems.append(f"{symbol} {day} OUTPUT_SHA256_MISMATCH")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if problems:
        raise ReduceError(
            "CONSISTENCY_GATE_FAILED: the current reducer does not reproduce "
            "the manifest for " + "; ".join(problems)
        )
    return {
        "status": "CONSISTENT",
        "reducer": REDUCER_VERSION,
        "days_rule": "the 15th of the window's first, middle and last month",
        "checked": checked,
    }


# ---- the recorder source (forward confirmation) ----------------------------------


def _recorder_files(rec_root: Path, day: str) -> list[dict[str, Any]]:
    """The day's usdm raw files, each verified against its recorder manifest."""
    from trading_platform_api.recorder.summaries import (
        _market_entries,
        _verified,
        manifest_entries,
    )

    return _verified(
        rec_root,
        _market_entries(manifest_entries(rec_root, day), "usdm"),
        required=True,
    )


def _recorder_records(
    rec_root: Path, entries: list[dict[str, Any]]
) -> Iterator[dict[str, Any]]:
    for entry in entries:
        with gzip.open(rec_root / entry["file"], "rt", encoding="utf-8") as handle:
            for line in handle:
                if "@aggTrade" not in line:
                    continue
                try:
                    yield json.loads(line)
                except ValueError:
                    continue  # the recorder logged UNPARSEABLE_MESSAGE


def recorder_previous_close(
    rec_root: Path, symbol: str, day: str
) -> dict[str, Any] | None:
    """The previous day's close from the recorder's own data: the price of its
    last aggregate trade (what a 1d kline's close is)."""
    before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    start = int(datetime.fromisoformat(before).replace(tzinfo=UTC).timestamp() * 1000)
    last: Trade | None = None
    entries = _recorder_files(rec_root, before)
    for trade in recorder_trades(_recorder_records(rec_root, entries), symbol):
        if start <= trade.time_ms < start + DAY_MS and (
            last is None or trade.agg_id > last.agg_id
        ):
            last = trade
    if last is None:
        return None
    return {"date": before, "close": _amount(last.price), "source": "recorder raw"}


def recorder_day(
    rec_root: Path, symbol: str, day: str, previous_close: dict[str, Any] | None
) -> DayReducer:
    """The same reducer over the recorder's raw usdm ``aggTrade`` messages;
    recorder gaps (restarts included) are GAP as well as id jumps."""
    from trading_platform_api.recorder.summaries import _forced_slots, recorder_gaps

    close = None if previous_close is None else Decimal(str(previous_close["close"]))
    row = row_for(symbol, close)
    start = int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)
    forced = _forced_slots(
        recorder_gaps(rec_root, day), "usdm", symbol, start, MINUTE_MS, "trade"
    )
    entries = _recorder_files(rec_root, day)
    trades = recorder_trades(_recorder_records(rec_root, entries), symbol)
    return reduce_day(trades, symbol, day, row, forced, strict=False)
