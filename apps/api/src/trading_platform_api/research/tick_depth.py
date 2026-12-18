"""Tick-level order-book history (T_DEPTH): coverage and acquisition only (#516).

``owner-answer:full-orderflow-binance-tickdata``. This is the only module that
reads an exchange key, under the exception in ``AGENTS.md`` 4.1: one read-only,
IP-restricted Binance key, read from the local ``.env`` file and used only to
request order-book history download links. No study, no feature, no signal.

- **Safety gate first.** ``open_client`` asks Binance for the key's permissions
  and refuses unless reading is on, the key is IP-restricted and every other
  permission is present and false. A missing, unknown or non-boolean permission
  refuses too. No client exists without a passed gate.
- **Two signed GET paths, nothing else** (``SIGNED_PATHS``), on one fixed host.
- **Secrets never leave the client.** The key goes only into the request header
  and the secret only into the signature. Network errors are replaced by messages
  without URLs (and without the original exception attached), the HTTP library's
  own URL logging is switched off during calls, and download links (which are
  signed too) are never printed or written.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import sys
import tarfile
import time
import zlib
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from trading_platform_api.recorder.pull import _env_file

KEY_NAME = "TRADING_PLATFORM_BINANCE_DATA_API_KEY"
SECRET_NAME = "TRADING_PLATFORM_BINANCE_DATA_API_SECRET"  # pragma: allowlist secret
BASE_URL = "https://api.binance.com"
RESTRICTIONS_PATH = "/sapi/v1/account/apiRestrictions"
LINK_PATH = "/sapi/v1/futures/histDataLink"
SIGNED_PATHS = (RESTRICTIONS_PATH, LINK_PATH)
DATA_TYPE = "T_DEPTH"
LINK_HOST_SUFFIX = ".amazonaws.com"  # Binance serves the files from its S3 bucket
MAX_DAYS_PER_REQUEST = 7
PAUSE_SECONDS = 2.0  # between signed link requests
FLOOR_BYTES = 20 * 10**9  # same free-space floor as the other reducers
DEFAULT_DATA = Path("research-data/futures/tick-depth")
DEFAULT_OUT = Path("research-output/tick-coverage")

# Every one must be present and false (Binance's documented permission fields).
MUST_BE_FALSE = (
    "enableWithdrawals",
    "enableInternalTransfer",
    "permitsUniversalTransfer",
    "enableSpotAndMarginTrading",
    "enableMargin",
    "enableFutures",
    "enableVanillaOptions",
    "enablePortfolioMarginTrading",
    "enableFixApiTrade",
)
MUST_BE_TRUE = ("enableReading", "ipRestrict")
MAY_BE_TRUE = ("enableFixReadOnly",)  # read-only, no trading or transfer right
# A day-level answer ("no such symbol or range"); any other error stops the run.
FATAL_CODES = frozenset({-1003, -1021, -1022, -2008, -2014, -2015})

_SYMBOL = re.compile(r"[A-Z0-9]{5,20}")
_CREDENTIAL = re.compile(r"[A-Za-z0-9]{16,128}")
_HTTP_LOGGERS = (
    "httpx",
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.proxy",
    "httpcore.socks",
)


class TickDataError(RuntimeError):
    """Refused or failed closed. The message never holds a key or a link."""


@dataclass(frozen=True)
class Credentials:
    key: str = field(repr=False)
    secret: str = field(repr=False)


def load_credentials(env_file: Path = Path(".env")) -> Credentials:
    """The two values from the local ``.env`` file, the only place allowed."""
    stored = _env_file(env_file, (KEY_NAME, SECRET_NAME))
    for name in (KEY_NAME, SECRET_NAME):
        value = stored.get(name, "")
        if not value:
            raise TickDataError(f"{name} is not set in {env_file}")
        if not _CREDENTIAL.fullmatch(value):
            raise TickDataError(f"{name} in {env_file} is malformed")
    return Credentials(stored[KEY_NAME], stored[SECRET_NAME])


def check_restrictions(document: Any) -> dict[str, bool]:
    """The key's permission booleans, or a refusal naming each unsafe one."""
    if not isinstance(document, dict):
        raise TickDataError("KEY_REFUSED: unreadable permission answer")
    problems = []
    for name in MUST_BE_TRUE:
        if document.get(name) is not True:
            problems.append(f"{name} is not true")
    for name in MUST_BE_FALSE:
        if name not in document:
            problems.append(f"{name} is missing")
        elif document[name] is not False:
            problems.append(f"{name} is not false")
    known = {*MUST_BE_TRUE, *MUST_BE_FALSE, *MAY_BE_TRUE}
    for name in sorted(set(document) - known):
        permission = name.startswith(("enable", "permits"))
        if document[name] is True or (permission and document[name] is not False):
            problems.append(f"unknown permission {name[:60]!r} is not false")
    if problems:
        raise TickDataError("KEY_REFUSED: " + "; ".join(problems))
    return {k: v for k, v in sorted(document.items()) if isinstance(v, bool)}


@contextmanager
def _quiet_http() -> Iterator[None]:
    """httpx logs full request URLs (signature included): off during calls."""
    loggers = [logging.getLogger(name) for name in _HTTP_LOGGERS]
    before = [logger.disabled for logger in loggers]
    for logger in loggers:
        logger.disabled = True
    try:
        yield
    finally:
        for logger, disabled in zip(loggers, before, strict=True):
            logger.disabled = disabled


@dataclass(frozen=True)
class Link:
    """A signed download link; its URL is never shown."""

    symbol: str
    day: date
    url: str = field(repr=False)

    @property
    def name(self) -> str:
        return file_name(self.symbol, self.day)


def file_name(symbol: str, day: date) -> str:
    return f"{symbol}_{DATA_TYPE}_{day.isoformat()}.tar.gz"


def _check_link(symbol: str, day: date, url: Any) -> Link:
    """The link must be https, on the file host, and name this symbol and day."""
    try:
        parts = urlsplit(url if isinstance(url, str) else "")
        host, path = parts.hostname or "", parts.path
    except ValueError:
        host, path, parts = "", "", None
    expected = file_name(symbol, day)
    if (
        parts is None
        or parts.scheme != "https"
        or not host.endswith(LINK_HOST_SUFFIX)
        or path.rsplit("/", 1)[-1] != expected
    ):
        raise TickDataError(f"UNEXPECTED_LINK for {expected}: refused")
    return Link(symbol, day, url)


class DayError(TickDataError):
    """Binance refused one symbol or range; the key itself is fine."""


class TickClient:
    """Signed link requests. Build it with ``open_client`` (the safety gate)."""

    def __init__(
        self,
        credentials: Credentials,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._credentials = credentials
        self._transport = transport
        self._sleep = sleep
        self.permissions: dict[str, bool] | None = None

    def _http(self) -> httpx.Client:
        return httpx.Client(
            transport=self._transport, timeout=60.0, follow_redirects=False
        )

    def _signed_get(self, path: str, params: dict[str, str]) -> Any:
        if path not in SIGNED_PATHS:
            raise TickDataError("this client requests two read-only paths only")
        if path != RESTRICTIONS_PATH and self.permissions is None:
            raise TickDataError("the key's permissions were not checked")
        query = urlencode(
            {**params, "recvWindow": "10000", "timestamp": str(time.time_ns() // 10**6)}
        )
        signature = hmac.new(
            self._credentials.secret.encode(), query.encode(), hashlib.sha256
        ).hexdigest()
        failure, status, body = "", 0, b""
        try:
            with _quiet_http(), self._http() as http:
                response = http.get(
                    f"{BASE_URL}{path}?{query}&signature={signature}",
                    headers={"X-MBX-APIKEY": self._credentials.key},
                )
                status, body = response.status_code, response.content
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            failure = type(exc).__name__
        # Raised outside the handler: the original exception (which holds the
        # signed request) is not attached to ours.
        if failure:
            raise TickDataError(f"NETWORK_ERROR on {path}: {failure}")
        try:
            document = json.loads(body)
        except ValueError:
            document = None
        if status == 200 and document is not None:
            return document
        code = document.get("code") if isinstance(document, dict) else None
        code = code if isinstance(code, int) else None
        # Binance's message text is not repeated: only its number.
        text = f"BINANCE_ERROR on {path}: HTTP {status}, code {code}"
        if status == 400 and code is not None and code not in FATAL_CODES:
            raise DayError(text)
        raise TickDataError(text)

    def check_key(self) -> dict[str, bool]:
        self.permissions = check_restrictions(self._signed_get(RESTRICTIONS_PATH, {}))
        return self.permissions

    def links(self, symbol: str, first: date, last: date) -> dict[date, Link]:
        """The links Binance returns for ``first``..``last`` (at most 7 days)."""
        if not first <= last < first + timedelta(days=MAX_DAYS_PER_REQUEST):
            raise TickDataError("one link request covers 1 to 7 days")
        document = self._signed_get(
            LINK_PATH,
            {
                "symbol": symbol,
                "dataType": DATA_TYPE,
                "startTime": str(_ms(first)),
                "endTime": str(_ms(last + timedelta(days=1)) - 1),
            },
        )
        self._sleep(PAUSE_SECONDS)
        rows = document.get("data") if isinstance(document, dict) else None
        if not isinstance(rows, list):
            raise TickDataError(f"UNEXPECTED_ANSWER on {LINK_PATH}: no data list")
        links: dict[date, Link] = {}
        for row in rows:
            try:
                day = date.fromisoformat(row["day"])
                url = row["url"]
            except (KeyError, TypeError, ValueError):
                day = None
            if day is None:
                raise TickDataError(f"UNEXPECTED_ANSWER on {LINK_PATH}: bad data row")
            if first <= day <= last:
                links[day] = _check_link(symbol, day, url)
        return links

    @contextmanager
    def _file(self, link: Link, headers: dict[str, str]) -> Iterator[httpx.Response]:
        """GET the file link without the API key (the link is its own pass)."""
        failure = ""
        try:
            with (
                _quiet_http(),
                self._http() as http,
                http.stream("GET", link.url, headers=headers) as response,
            ):
                yield response
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            failure = type(exc).__name__
        if failure:
            raise TickDataError(f"NETWORK_ERROR on {link.name}: {failure}")

    def probe(self, link: Link) -> tuple[str, int | None, str | None]:
        """(status, size, reason) from the response headers; no file is read.

        A signed link allows GET only, so one byte is asked for and the body is
        never read. Binance can return a link whose file does not exist (403)."""
        with self._file(link, {"Range": "bytes=0-0"}) as response:
            code = response.status_code
            size = _size(response)
        if code in (403, 404):
            return "NOT_AVAILABLE", None, f"HTTP_{code}"
        if code not in (200, 206):
            return "UNKNOWN", None, f"HTTP_{code}"
        if size is None:
            return "UNKNOWN", None, "NO_SIZE"
        return ("AVAILABLE", size, None) if size else ("NOT_AVAILABLE", 0, "EMPTY")

    def download(self, link: Link, target: Path, floor: int) -> int:
        """The whole file to ``target``; refused when short or the disk is full."""
        with self._file(link, {}) as response:
            if response.status_code != 200:
                raise TickDataError(f"{link.name}: HTTP {response.status_code}")
            size = _size(response)
            if not size:
                raise TickDataError(f"{link.name}: no file size given")
            free = shutil.disk_usage(target.parent).free
            if free - size < floor:
                raise TickDataError(
                    f"FREE_SPACE_FLOOR: {free} bytes free, file {size}, floor {floor}"
                )
            written, failure = 0, ""
            with target.open("wb") as handle:
                try:
                    for chunk in response.iter_raw(1 << 20):
                        written += handle.write(chunk)
                except httpx.HTTPError as exc:
                    failure = type(exc).__name__
        if failure:
            raise TickDataError(f"NETWORK_ERROR on {link.name}: {failure}")
        if written != size:
            raise TickDataError(f"{link.name}: {written} of {size} bytes received")
        return size


def _size(response: httpx.Response) -> int | None:
    if response.status_code == 206:
        total = response.headers.get("content-range", "").rpartition("/")[2]
    else:
        total = response.headers.get("content-length", "")
    return int(total) if total.isascii() and total.isdigit() else None


def _ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 1000


def open_client(
    env_file: Path = Path(".env"),
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> TickClient:
    """Read the key, check its permissions, and only then return a client."""
    client = TickClient(load_credentials(env_file), transport, sleep)
    client.check_key()
    return client


def parse_symbols(text: str) -> list[str]:
    symbols = list(dict.fromkeys(s.strip().upper() for s in text.split(",")))
    if not all(_SYMBOL.fullmatch(symbol) for symbol in symbols):
        raise TickDataError("--symbols must be a comma-separated list like BTCUSDT")
    return symbols


def check_days(first: date, last: date, today: date) -> None:
    if first > last:
        raise TickDataError("--from is after --to")
    if last >= today:
        raise TickDataError("only finished UTC days can be asked for")


def coverage(
    client: TickClient, symbols: Sequence[str], first: date, last: date
) -> dict[str, Any]:
    """Per symbol and day: available or not, and the file size. No download."""
    rows: list[dict[str, Any]] = []
    for symbol in symbols:
        start = first
        while start <= last:
            end = min(start + timedelta(days=MAX_DAYS_PER_REQUEST - 1), last)
            refused = None
            links: dict[date, Link] = {}
            try:
                links = client.links(symbol, start, end)
            except DayError as exc:
                refused = str(exc)
            day = start
            while day <= end:
                status = "NOT_AVAILABLE"
                size: int | None = None
                reason: str | None = "NO_LINK"
                if refused is not None:
                    status, reason = "UNKNOWN", refused
                elif day in links:
                    try:
                        status, size, reason = client.probe(links[day])
                    except TickDataError as exc:
                        status, reason = "UNKNOWN", str(exc)
                rows.append(
                    {
                        "symbol": symbol,
                        "day": day.isoformat(),
                        "status": status,
                        "bytes": size,
                        "reason": reason,
                    }
                )
                day += timedelta(days=1)
            start = end + timedelta(days=1)
    summary = {}
    for symbol in symbols:
        mine = [row for row in rows if row["symbol"] == symbol]
        days = [row["day"] for row in mine if row["status"] == "AVAILABLE"]
        summary[symbol] = {
            "days": len(mine),
            "available": len(days),
            "not_available": sum(r["status"] == "NOT_AVAILABLE" for r in mine),
            "unknown": sum(r["status"] == "UNKNOWN" for r in mine),
            "bytes": sum(row["bytes"] or 0 for row in mine),
            "first_available": days[0] if days else None,
            "last_available": days[-1] if days else None,
        }
    return {
        "data_type": DATA_TYPE,
        "from": first.isoformat(),
        "to": last.isoformat(),
        "summary": summary,
        "days": rows,
    }


def inspect_archive(path: Path) -> list[dict[str, Any]]:
    """Read the whole archive once (gzip checksum included); nothing is extracted."""
    members = []
    try:
        with gzip.open(path, "rb") as raw:
            with tarfile.open(fileobj=raw, mode="r|") as archive:
                for member in archive:
                    handle = archive.extractfile(member) if member.isfile() else None
                    if handle is None:
                        continue
                    first = handle.readline(400)
                    size = len(first)
                    while chunk := handle.read(1 << 20):
                        size += len(chunk)
                    if size != member.size:
                        raise TickDataError(f"{path.name}: a member is cut short")
                    members.append(
                        {
                            "name": member.name[:200],
                            "bytes": size,
                            "first_line": first.decode("utf-8", "replace").strip(),
                        }
                    )
            while raw.read(1 << 20):  # to the end, so gzip checks its CRC
                pass
    except (OSError, EOFError, ValueError, tarfile.TarError, zlib.error) as exc:
        raise TickDataError(
            f"{path.name}: not a readable tar.gz ({type(exc).__name__})"
        ) from None
    if not any(member["bytes"] for member in members):
        raise TickDataError(f"{path.name}: the archive holds no data")
    return members


def manifest_path(root: Path) -> Path:
    return root / "manifest.jsonl"


def acquire_day(
    client: TickClient,
    root: Path,
    symbol: str,
    day: date,
    *,
    floor: int = FLOOR_BYTES,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Skeleton: download one day, verify it, record it, delete the raw file.

    Binance publishes no checksum for these files, so the check is the stated
    size plus a full read of the archive (gzip CRC); ``raw_sha256`` is computed
    here. No feature is written: that comes with the pre-registered study."""
    link = client.links(symbol, day, day).get(day)
    if link is None:
        raise TickDataError(f"{file_name(symbol, day)}: NOT_AVAILABLE (NO_LINK)")
    tmp = root / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    target = tmp / link.name
    try:
        size = client.download(link, target, floor)
        members = inspect_archive(target)
        digest = hashlib.sha256()
        with target.open("rb") as handle:
            while chunk := handle.read(1 << 20):
                digest.update(chunk)
    finally:
        target.unlink(missing_ok=True)
    entry = {
        "symbol": symbol,
        "day": day.isoformat(),
        "data_type": DATA_TYPE,
        "file": link.name,
        "status": "VERIFIED_NOT_REDUCED",
        "raw_bytes": size,
        "raw_sha256": digest.hexdigest(),
        "members": members,
        "features": None,
        "recorded_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"),
    }
    with manifest_path(root).open("a", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(entry, sort_keys=True) + "\n")
        out.flush()
        os.fsync(out.fileno())
    return entry


def add_commands(commands: Any) -> None:
    cover = commands.add_parser(
        "tick-coverage",
        help="Which days of Binance tick-level order-book history exist, and their"
        " size (read-only data key from .env; no file download).",
    )
    cover.add_argument("--symbols", required=True, help="Comma-separated USD-M symbols")
    cover.add_argument("--from", dest="first", required=True, type=date.fromisoformat)
    cover.add_argument(
        "--to",
        dest="last",
        required=True,
        type=date.fromisoformat,
        help="Inclusive UTC day",
    )
    cover.add_argument("--out", type=Path, default=DEFAULT_OUT)
    reduce = commands.add_parser(
        "tick-reduce",
        help="Skeleton: download, verify and record one tick-level order-book day,"
        " then delete the raw file. No features yet.",
    )
    reduce.add_argument("--symbol", required=True)
    reduce.add_argument("--day", required=True, type=date.fromisoformat)
    reduce.add_argument("--data", type=Path, default=DEFAULT_DATA)
    for command in (cover, reduce):
        command.add_argument("--env-file", type=Path, default=Path(".env"))


def run_command(
    args: argparse.Namespace,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
    floor: int = FLOOR_BYTES,
) -> int:
    today = datetime.now(UTC).date()
    try:
        if args.command == "tick-coverage":
            symbols = parse_symbols(args.symbols)
            check_days(args.first, args.last, today)
        else:
            symbols = parse_symbols(args.symbol)
            if len(symbols) != 1:
                raise TickDataError("--symbol takes one symbol")
            check_days(args.day, args.day, today)
        client = open_client(args.env_file, transport, sleep)
        for name, value in (client.permissions or {}).items():
            print(f"key permission {name}: {str(value).lower()}")
        print("key check passed: read-only and IP-restricted")
        if args.command == "tick-reduce":
            entry = acquire_day(client, args.data, symbols[0], args.day, floor=floor)
            print(
                f"{entry['file']}: verified {entry['raw_bytes']} bytes, sha256"
                f" {entry['raw_sha256']}; raw file deleted; no features written"
            )
            return 0
        report = coverage(client, symbols, args.first, args.last)
    except TickDataError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    for row in report["days"]:
        detail = row["reason"] if row["bytes"] is None else f"{row['bytes']} bytes"
        print(f"{row['symbol']} {row['day']} {row['status']} {detail}")
    for symbol, item in report["summary"].items():
        print(
            f"{symbol}: {item['available']} of {item['days']} days available,"
            f" {item['unknown']} unknown, {item['bytes']} bytes"
        )
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"tick-coverage-{report['from']}-{report['to']}.json"
    path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", "utf-8", newline="\n"
    )
    print(f"wrote {path}")
    return 0
