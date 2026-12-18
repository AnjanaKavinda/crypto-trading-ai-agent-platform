"""futures-orderflow-full-v1 step 0: the two downloaders and the manifest.

- **Source A, Binance's public archive** (no key): daily zips, each checked
  against its ``.CHECKSUM``; one re-download on a mismatch, then the day is
  missing.
- **Source B, CryptoHFTData**: hourly Parquet files. The vendor key is optional
  (``TRADING_PLATFORM_CRYPTOHFTDATA_API_KEY`` in the local ``.env``); without it
  the vendor allows 60 requests a minute per address. The vendor takes the key in
  the URL, so B's URLs are never shown: errors carry only the file's name, the
  HTTP library's own URL logging is off during calls, and the original network
  exception is not attached.

Every file goes to the data directory the operator sets
(``TRADING_PLATFORM_ORDERFLOW_DATA_DIR`` or ``--data``); there is no default, so
nothing lands on another drive by accident. A raw file is deleted by its caller
as soon as it has been checked.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import re
import shutil
import time
import zipfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from trading_platform_api.recorder.pull import _env_file
from trading_platform_api.research.orderflow0_rules import Step0Error

DATA_ENV = "TRADING_PLATFORM_ORDERFLOW_DATA_DIR"
KEY_ENV = "TRADING_PLATFORM_CRYPTOHFTDATA_API_KEY"
ARCHIVE = "https://data.binance.vision/data/futures/um/daily"
LISTING = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
VENDOR = "https://api.cryptohftdata.com/v1"
VENDOR_MARKET = "binance_futures"
FLOOR_BYTES = 20 * 10**9  # the same free-space floor as the recorder archive
KEYLESS_PAUSE = 1.05  # seconds between requests: 60 a minute, per address
RETRY_DELAYS = (10.0, 60.0, 300.0)
MAX_THROTTLED = 10
_KEY = re.compile(r"[\x21-\x7e]{8,512}")
_HTTP_LOGGERS = (
    "httpx",
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.proxy",
    "httpcore.socks",
)

MISSING_CHECKSUM = "CHECKSUM_FAILED"
MISSING_FILE = "NOT_AVAILABLE"


@contextmanager
def _quiet_http() -> Iterator[None]:
    """httpx logs full request URLs (the vendor key included): off during calls."""
    loggers = [logging.getLogger(name) for name in _HTTP_LOGGERS]
    before = [logger.disabled for logger in loggers]
    for logger in loggers:
        logger.disabled = True
    try:
        yield
    finally:
        for logger, disabled in zip(loggers, before, strict=True):
            logger.disabled = disabled


def setting(name: str, env_file: Path, environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    return (env.get(name) or _env_file(env_file, (name,)).get(name) or "").strip()


def data_dir(
    given: Path | None,
    env_file: Path = Path(".env"),
    environ: Mapping[str, str] | None = None,
) -> Path:
    """``--data``, the environment, then ``.env``; refused when none is set."""
    text = str(given) if given else setting(DATA_ENV, env_file, environ)
    if not text:
        raise Step0Error(f"DATA_DIR_NOT_SET: set {DATA_ENV} or --data")
    root = Path(text)
    if not root.is_absolute():
        raise Step0Error("DATA_DIR_NOT_ABSOLUTE: give the full path, drive included")
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise Step0Error("DATA_DIR_UNAVAILABLE: it cannot be created") from None
    return root


def check_space(root: Path, floor: int = FLOOR_BYTES) -> None:
    free = shutil.disk_usage(root).free
    if free < floor:
        raise Step0Error(f"FREE_SPACE_FLOOR: {free} bytes free, floor {floor}")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


@dataclass
class Downloaded:
    """One file's outcome. ``path`` is None when the file is missing."""

    name: str
    path: Path | None
    status: str  # OK, CHECKSUM_FAILED or NOT_AVAILABLE
    bytes: int = 0
    sha256: str | None = None
    rows: int | None = None
    seconds: float = 0.0
    checksum_failures: int = 0

    def entry(self) -> dict[str, Any]:
        return {
            "file": self.name,
            "status": self.status,
            "bytes": self.bytes,
            "sha256": self.sha256,
            "rows": self.rows,
            "checksum_failures": self.checksum_failures,
        }


@dataclass
class Http:
    """GET only, with bounded retries. Messages name the file, never the URL."""

    transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    pause: float = 0.0
    _last: float | None = field(default=None, repr=False)

    def _wait(self) -> None:
        if self.pause and self._last is not None:
            self.sleep(max(0.0, self._last + self.pause - self.clock()))
        self._last = self.clock()

    def _once(self, url: str, target: Path | None) -> tuple[int, str, bytes, str]:
        """(status, network failure, small body, Retry-After)."""
        status, failure, body, later = 0, "", b"", ""
        try:
            with (
                _quiet_http(),
                httpx.Client(
                    transport=self.transport, timeout=120.0, follow_redirects=True
                ) as http,
                http.stream("GET", url) as response,
            ):
                status = response.status_code
                later = response.headers.get("retry-after", "")
                if status == 200 and target is not None:
                    with target.open("wb") as handle:
                        for chunk in response.iter_bytes(1 << 20):
                            handle.write(chunk)
                elif status == 200:
                    body = response.read()
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            failure = type(exc).__name__
        return status, failure, body, later

    def get(self, url: str, name: str, target: Path | None = None) -> bytes | None:
        """The body (or ``b""`` once written to ``target``); None when absent."""
        failures = throttled = 0
        while True:
            self._wait()
            status, failure, body, later = self._once(url, target)
            if not failure and status == 200:
                return body
            if target is not None:
                target.unlink(missing_ok=True)
            if not failure and status == 404:
                return None
            if not failure and status == 429 and throttled < MAX_THROTTLED:
                throttled += 1
                wait = float(later) if later.isascii() and later.isdigit() else 60.0
                self.sleep(min(max(wait, 1.0), 600.0))
                continue
            reason = failure or f"HTTP {status}"
            retryable = bool(failure) or status >= 500
            if not retryable or failures == len(RETRY_DELAYS):
                raise Step0Error(f"DOWNLOAD_STOPPED on {name}: {reason}")
            self.sleep(RETRY_DELAYS[failures])
            failures += 1

    def exists(self, url: str, name: str) -> bool:
        """Headers only: the body is not read."""
        self._wait()
        status, failure = 0, ""
        try:
            with (
                _quiet_http(),
                httpx.Client(
                    transport=self.transport, timeout=60.0, follow_redirects=True
                ) as http,
                http.stream("GET", url) as response,
            ):
                status = response.status_code
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            failure = type(exc).__name__
        if failure or status not in (200, 404):
            raise Step0Error(f"PROBE_STOPPED on {name}: {failure or f'HTTP {status}'}")
        return status == 200


# ---- source A ---------------------------------------------------------------------

ARCHIVE_KINDS = ("bookDepth", "aggTrades", "klines")


def archive_name(kind: str, coin: str, day: date) -> str:
    return f"{coin}-{'1m' if kind == 'klines' else kind}-{day.isoformat()}.zip"


def archive_url(kind: str, coin: str, day: date) -> str:
    folder = f"klines/{coin}/1m" if kind == "klines" else f"{kind}/{coin}"
    return f"{ARCHIVE}/{folder}/{archive_name(kind, coin, day)}"


def fetch_archive(http: Http, tmp: Path, kind: str, coin: str, day: date) -> Downloaded:
    """One verified daily zip: one re-download on a mismatch, then missing."""
    name, url = archive_name(kind, coin, day), archive_url(kind, coin, day)
    target, started = tmp / name, time.monotonic()
    result = Downloaded(name, None, MISSING_FILE)
    for _attempt in range(2):
        check = http.get(f"{url}.CHECKSUM", f"{name}.CHECKSUM")
        if check is None or http.get(url, name, target) is None:
            result.status = MISSING_FILE
            break
        words = check.decode("utf-8", "replace").split()
        result.bytes, result.sha256 = target.stat().st_size, file_sha256(target)
        if words and words[0].lower() == result.sha256:
            result.status, result.path = "OK", target
            break
        target.unlink()
        result.checksum_failures += 1
        result.status = MISSING_CHECKSUM
    result.seconds = time.monotonic() - started
    return result


def zip_rows(path: Path, header: str) -> Iterator[list[str]]:
    """The single CSV member's rows; a first row starting ``header`` is skipped."""
    try:
        with zipfile.ZipFile(path) as archive:
            members = [m for m in archive.namelist() if m.endswith(".csv")]
            if len(members) != 1:
                raise Step0Error(f"{path.name}: expected one CSV file")
            with archive.open(members[0]) as raw:
                text = io.TextIOWrapper(raw, encoding="utf-8")
                for number, row in enumerate(csv.reader(text)):
                    if row and not (number == 0 and row[0].strip() == header):
                        yield row
    except (zipfile.BadZipFile, UnicodeDecodeError, csv.Error):
        raise Step0Error(f"{path.name}: not a readable zip") from None


_LISTED = re.compile(r"<Key>([^<]+)</Key>")


def archive_listing(http: Http, kind: str, coin: str) -> dict[str, Any]:
    """First and last archive day of ``kind`` for ``coin``, from the listing."""
    prefix = f"data/futures/um/daily/{kind}/{coin}/"
    pattern = re.compile(re.escape(f"{coin}-{kind}-") + r"(\d{4}-\d{2}-\d{2})\.zip")
    found: set[str] = set()
    marker = ""
    while True:
        query = urlencode({"prefix": prefix, "marker": marker, "max-keys": 1000})
        name = f"listing {kind} {coin}"
        body = http.get(f"{LISTING}?{query}", name)
        text = (body or b"").decode("utf-8", "replace")
        if "<ListBucketResult" not in text:
            raise Step0Error(f"UNEXPECTED_ANSWER on {name}")
        keys = _LISTED.findall(text)
        for key in keys:
            match = pattern.fullmatch(key.rsplit("/", 1)[-1])
            if match:
                found.add(match[1])
        if "<IsTruncated>true</IsTruncated>" not in text or not keys:
            break
        if keys[-1] <= marker:
            raise Step0Error(f"UNEXPECTED_ANSWER on {name}: the listing repeats")
        marker = keys[-1]
    ordered = sorted(found)
    return {
        "first": ordered[0] if ordered else None,
        "last": ordered[-1] if ordered else None,
        "days": len(ordered),
    }


# ---- source B ---------------------------------------------------------------------


@dataclass(frozen=True)
class Vendor:
    """CryptoHFTData; the key is optional and never shown."""

    http: Http
    key: str = field(default="", repr=False)

    def url(self, path: str, **params: str) -> str:
        if self.key:
            params["api_key"] = self.key
        return f"{VENDOR}/{path}?{urlencode(params, quote_via=quote, safe='/')}"

    def symbols(self) -> list[str]:
        name = "source B symbols"
        url = self.url("symbols", exchange=VENDOR_MARKET, data_type="orderbook")
        body = self.http.get(url, name)
        try:
            listed = json.loads(body or b"")["symbols"]
        except (ValueError, KeyError, TypeError):
            listed = None
        if not isinstance(listed, list):
            raise Step0Error(f"UNEXPECTED_ANSWER on {name}")
        return sorted(str(s) for s in listed)

    def has(self, kind: str, coin: str, day: date, hour: int) -> bool:
        name = vendor_name(kind, coin, day, hour)
        return self.http.exists(self.url("download", file=name), name)

    def fetch(
        self, tmp: Path, kind: str, coin: str, day: date, hour: int
    ) -> Downloaded:
        name, started = vendor_name(kind, coin, day, hour), time.monotonic()
        target = tmp / f"{coin}-{day.isoformat()}-{hour:02d}-{kind}.parquet"
        body = self.http.get(self.url("download", file=name), name, target)
        if body is None:
            seconds = time.monotonic() - started
            return Downloaded(name, None, MISSING_FILE, seconds=seconds)
        size, digest = target.stat().st_size, file_sha256(target)
        seconds = time.monotonic() - started
        return Downloaded(name, target, "OK", size, digest, seconds=seconds)


def vendor_name(kind: str, coin: str, day: date, hour: int) -> str:
    return f"{VENDOR_MARKET}/{day.isoformat()}/{hour:02d}/{coin}_{kind}.parquet"


def open_vendor(
    http: Http, env_file: Path, environ: Mapping[str, str] | None = None
) -> Vendor:
    key = setting(KEY_ENV, env_file, environ)
    if key and not _KEY.fullmatch(key):
        raise Step0Error(f"{KEY_ENV} is malformed")
    if not key:
        http.pause = KEYLESS_PAUSE
    return Vendor(http, key)


# ---- manifest and results -----------------------------------------------------------


def append_manifest(root: Path, coin: str, entry: Mapping[str, Any]) -> None:
    """One line per coin, day and data type; one file per coin, append-only."""
    path = root / "manifest" / f"{coin}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def write_json(path: Path, document: Mapping[str, Any]) -> str:
    """Written whole or not at all; returns its sha256."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(document, sort_keys=True, indent=1) + "\n").encode()
    part = path.with_suffix(".part")
    part.write_bytes(data)
    os.replace(part, path)
    return hashlib.sha256(data).hexdigest()
