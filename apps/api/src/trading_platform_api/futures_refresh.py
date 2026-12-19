"""Keeps the desk's Futures research data current (``owner-answer:desk-live-updates``).

Runs inside the API, like the Spot candle-close scheduler. Shortly after each
1h, 4h and 1d close it asks Binance's public, keyless endpoints for the candles
(perpetual, premium index, mark price) and funding settlements that are missing,
for the desk's perpetuals and XAUUSDT.

- **The research folder is never written.** It stays mounted read-only, and
  studies, the daily check and the signal engine keep reading it. Refreshed
  copies go to ``TRADING_PLATFORM_FUTURES_REFRESH_ROOT``, a folder of the API's
  own, in the same file format. ``futures_api`` serves whichever is newer.
- **Validated before it is published.** New rows are added to the last valid
  rows, the whole new file is written to a staging folder and read back through
  the loader every research file goes through, and only then renamed into place.
- **Fail closed.** If a download or a check fails, nothing is published: the last
  valid data stays, with its own times, and its responses say it is stale and why.
- **Polite.** Only missing rows are requested, one request at a time with a
  pause; failures back off, and a 418 or 429 answer stops everything for a while.

``futures_api.DESK_COPIES`` (``owner-answer:xau-4h-15m``) are chart timeframes the
research folder does not hold: 15m for the desk's perpetuals, and 15m and 4h for
XAUUSDT. Their first copy is the newest ``KEEP_CANDLES`` closed candles; after that
only new candles are asked for, like every other copy.

A copy holds the newest ``KEEP_CANDLES`` candles (the API serves at most 1,000)
and all funding. It can be deleted at any time: it is rebuilt from the research
folder. No key, no account, no order path.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api import futures_api
from trading_platform_api.futures_api import (
    DESK_PERPS,
    REFRESH_DELAY,
    REFRESH_INTERVALS,
    XAU_INTERVALS,
    XAU_SYMBOL,
    Dataset,
)
from trading_platform_api.research.candles import CandleDataError, taker_quote_ok
from trading_platform_api.research.futures_data import (
    BASE_URL,
    HOUR_MS,
    LISTED_SYMBOLS,
    MAX_ROWS,
    RESEARCH_PERP_SYMBOLS,
    SYMBOLS,
    first_open_ms,
    format_dataset,
    gold_listing,
    interval_ms,
    snap_row,
)
from trading_platform_api.research.report import StudyError

LOGGER = logging.getLogger(__name__)

REFRESH_SYMBOLS = (*SYMBOLS, *DESK_PERPS, XAU_SYMBOL)
KEEP_CANDLES = 1_500
PAGE = 1_000
REQUEST_PAUSE_SECONDS = 0.3
SLEEP_CHUNK_SECONDS = 30.0
FIRST_RETRY = timedelta(minutes=1)
LONGEST_RETRY = timedelta(minutes=15)
THROTTLE_PAUSE = timedelta(minutes=10)
# The files are looked at every SLEEP_CHUNK_SECONDS. If that has not happened for
# this long (a long download), the timeframes list reads them itself.
KNOWN_FILES_SECONDS = 300.0
FUNDING = "funding"
ENDPOINTS = {
    "klines": "klines",
    "premium": "premiumIndexKlines",
    "mark": "markPriceKlines",
    "funding": "fundingRate",
}
FAILURES = (
    httpx.HTTPError,
    StudyError,
    CandleDataError,
    OSError,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    ArithmeticError,
)


class Throttled(RuntimeError):
    """The exchange asked for fewer requests."""

    def __init__(self, status: int, wait: timedelta) -> None:
        super().__init__(f"HTTP {status}: the exchange asked for fewer requests")
        self.wait = wait


@dataclass
class Trouble:
    """Why a symbol's interval (or funding) is behind, until it works again."""

    reason: str
    failures: int
    retry_at: datetime


def _ms(moment: datetime) -> int:
    return int(moment.timestamp()) * 1000


class FuturesRefresher:
    def __init__(
        self,
        root: Path,
        refreshed: Path,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        pause: Callable[[float], None] = time.sleep,
        transport: httpx.BaseTransport | None = None,
        symbols: tuple[str, ...] = REFRESH_SYMBOLS,
    ) -> None:
        self.root, self.refreshed = root, refreshed
        self.clock, self.sleep, self.pause = clock, sleep, pause
        self.transport, self.symbols = transport, symbols
        self.troubles: dict[tuple[str, str], Trouble] = {}
        self.stopped_until: datetime | None = None
        self.stopping = threading.Event()
        # symbol -> (size and time of each of its files, what they say, looked at)
        self.known: dict[str, tuple[object, futures_api.TimeframeFiles, float]] = {}

    # what the timeframes list needs --------------------------------------------

    def known_files(self, symbol: str) -> futures_api.TimeframeFiles | None:
        """What ``symbol``'s files say, or None when they must be read again."""
        held = self.known.get(symbol)
        if held is None or time.monotonic() - held[2] > KNOWN_FILES_SECONDS:
            return None
        return held[1]

    def _look(self) -> dict[str, object]:
        """Size and time of every file, by symbol; no file is opened."""
        found: dict[str, list[tuple[str, int, int]]] = {}
        for root in (self.root, self.refreshed):
            for folder in (root, root / futures_api.XAU_FOLDER):
                try:
                    entries = list(os.scandir(folder / "um-futures"))
                except FileNotFoundError:
                    continue
                for entry in entries:
                    symbol = entry.name.split("_", 1)[0]
                    if entry.name.endswith(".csv") and (
                        symbol in futures_api.DATA_SYMBOLS
                    ):
                        stat = entry.stat()
                        found.setdefault(symbol, []).append(
                            (entry.path, stat.st_size, stat.st_mtime_ns)
                        )
        return {symbol: sorted(files) for symbol, files in found.items()}

    # what is missing -----------------------------------------------------------

    def covers(self, symbol: str, interval: str) -> bool:
        if symbol not in self.symbols:
            return False
        if futures_api.desk_copy(symbol, interval):
            return True
        if interval not in REFRESH_INTERVALS:
            return False
        source = futures_api.source(self.root, symbol, self.refreshed)
        return not source.xau_forward or interval in XAU_INTERVALS

    def trouble(self, symbol: str, part: str) -> Trouble | None:
        return self.troubles.get((symbol, part))

    def retry_at(self, symbol: str, part: str, now: datetime) -> datetime:
        """When a late part is tried next."""
        found = self.trouble(symbol, part)
        times = [now, self.stopped_until or now, found.retry_at if found else now]
        return max(times)

    def due(self, now: datetime) -> list[tuple[str, str]]:
        """(symbol, interval or ``funding``) with a closed candle or settlement
        missing. Judged by the data itself, so a sleep or restart catches up."""
        ready = _ms(now - REFRESH_DELAY)
        found = []
        charts = []  # after everything else, so nothing waits for them
        for symbol in self.symbols:
            source = futures_api.source(self.root, symbol, self.refreshed)
            for part in (*REFRESH_INTERVALS, FUNDING):
                trouble = self.trouble(symbol, part)
                if trouble is not None and now < trouble.retry_at:
                    continue
                if part != FUNDING and not self.covers(symbol, part):
                    continue
                if futures_api.desk_copy(symbol, part):
                    continue  # below
                try:
                    if part == FUNDING:
                        folder = futures_api.folder_for(source, symbol, FUNDING, "1h")
                        path = futures_api._path(folder, symbol, FUNDING)
                        step = int(path.stem.rsplit("_", 1)[1].removesuffix("h"))
                        # Served once the hour it falls in has closed.
                        wait = step * HOUR_MS + HOUR_MS
                    else:
                        folder = futures_api.folder_for(source, symbol, "klines", part)
                        path = futures_api._path(folder, symbol, "klines", part)
                        wait = 2 * interval_ms(part)
                    last = futures_api.last_time(path)
                except FileNotFoundError:
                    continue  # never fetched: it stays "not found"
                except (StudyError, CandleDataError, ValueError, OSError) as exc:
                    self._failed(symbol, part, exc, now)
                    continue
                if last + wait <= ready:
                    found.append((symbol, part))
            charts += self._charts_due(source, symbol, now, ready)
        return found + charts

    def _charts_due(
        self, source: futures_api.Source, symbol: str, now: datetime, ready: int
    ) -> list[tuple[str, str]]:
        """The ``DESK_COPIES`` of a desk symbol that are missing or behind."""
        found = []
        for interval in futures_api.DESK_COPIES.get(symbol, ()):
            trouble = self.trouble(symbol, interval)
            if trouble is not None and now < trouble.retry_at:
                continue
            try:
                # Only for a symbol that has been fetched (and is on the desk).
                if not futures_api._path(source.research, symbol, "klines").exists():
                    continue
                folder = futures_api.folder_for(source, symbol, "klines", interval)
                last = futures_api.last_time(
                    futures_api._path(folder, symbol, "klines", interval)
                )
            except (StudyError, CandleDataError, ValueError, OSError):
                found.append((symbol, interval))  # none yet, or unreadable
                continue
            if last + 2 * interval_ms(interval) <= ready:
                found.append((symbol, interval))
        return found

    def _failed(self, symbol: str, part: str, exc: Exception, now: datetime) -> None:
        before = self.trouble(symbol, part)
        failures = before.failures + 1 if before else 1
        wait = min(FIRST_RETRY * 2 ** min(failures - 1, 10), LONGEST_RETRY)
        if isinstance(exc, httpx.HTTPStatusError):
            reason = f"Binance answered HTTP {exc.response.status_code}"
        elif isinstance(exc, httpx.HTTPError):
            reason = f"Binance could not be reached ({type(exc).__name__})"
        else:
            reason = str(exc)[:300] or type(exc).__name__
        self.troubles[symbol, part] = Trouble(reason, failures, now + wait)
        LOGGER.warning("futures_refresh_failed %s %s %s", symbol, part, reason)

    # download ------------------------------------------------------------------

    def _get(self, http: httpx.Client, dataset: str, params: dict[str, Any]) -> Any:
        self.pause(REQUEST_PAUSE_SECONDS)
        response = http.get(f"{BASE_URL}/fapi/v1/{ENDPOINTS[dataset]}", params=params)
        if response.status_code in (418, 429):
            after = response.headers.get("retry-after", "")
            asked = timedelta(seconds=int(after) if after.isdigit() else 0)
            raise Throttled(response.status_code, max(asked, THROTTLE_PAUSE))
        response.raise_for_status()
        return response.json()

    def _new_rows(
        self,
        http: httpx.Client,
        symbol: str,
        dataset: str,
        interval: str,
        start: int,
        end: int,
    ) -> list[list[str]]:
        """Published rows in ``[start, end)`` ms, exactly as the exchange sent them."""
        rows: list[list[str]] = []
        cursor = start
        while cursor < end:
            params: dict[str, Any] = {
                "symbol": symbol,
                "startTime": cursor,
                "endTime": end - 1,
                "limit": PAGE,
            }
            if dataset != FUNDING:
                params["interval"] = interval
            page = self._get(http, dataset, params)
            if not isinstance(page, list) or len(page) > PAGE:
                raise CandleDataError(f"{symbol} {dataset}: unexpected answer")
            for item in page:
                if dataset == FUNDING:
                    if item["symbol"] != symbol:
                        raise CandleDataError(f"{symbol} funding: another symbol")
                    row = [str(item["fundingTime"]), str(item["fundingRate"])]
                else:
                    row = [str(item[i]) for i in range(7)]
                    if dataset == "klines" and len(item) >= 11:
                        taker_quote_ok(item)
                        row += [str(item[9]), str(item[10])]
                if not cursor <= int(row[0]) < end:
                    raise CandleDataError(f"{symbol} {dataset}: outside the request")
                cursor = int(row[0]) + 1
                rows.append(row)
                if len(rows) > MAX_ROWS:
                    raise CandleDataError(f"{symbol} {dataset}: too many rows")
            if len(page) < PAGE:
                break
        return rows

    # validate, then publish ----------------------------------------------------

    def _last_valid(self, symbol: str, dataset: str, interval: str) -> Dataset:
        """The rows to continue from: the file now served, completely validated,
        or the research folder's when the refreshed copy does not validate."""
        source = futures_api.source(self.root, symbol, self.refreshed)
        folder = futures_api.folder_for(source, symbol, dataset, interval)
        try:
            return self._read(folder, symbol, dataset, interval)
        except FileNotFoundError:
            raise
        except FAILURES:
            if folder == source.research:
                raise
            return self._read(source.research, symbol, dataset, interval)

    def _chart_base(
        self, symbol: str, dataset: str, interval: str, end: int
    ) -> tuple[Dataset, int]:
        """What a ``DESK_COPIES`` file continues from, and its last candle.

        Without a valid copy, or when it ends before the candles a copy keeps,
        that is no rows, starting ``KEEP_CANDLES`` candles ago (or at the listing).
        """
        step = interval_ms(interval)
        start = end - KEEP_CANDLES * step
        try:
            base = self._last_valid(symbol, dataset, interval)
            last = int(base.rows[-1][0])
            if last + step >= start:
                return base, last
        except FAILURES:
            pass
        # The listing facts every file of these symbols states (EX2, EX5).
        meta = dict(self._last_valid(symbol, "klines", "1h").meta)
        if "listed_at" in meta:
            listed = datetime.fromisoformat(meta["listed_at"])
            start = max(start, first_open_ms(interval, _ms(listed)))
        empty = Dataset((), "", "", (), interval, tuple(meta.items()))
        return empty, start - step

    @staticmethod
    def _first_rows(
        base: Dataset, new: list[list[str]], symbol: str, dataset: str, start: int
    ) -> Dataset:
        """``base`` with the listing facts of its first rows, which must start at
        the candle asked for."""
        if not new or int(new[0][0]) != start:
            raise CandleDataError(
                f"{symbol} {dataset} {base.interval}: Binance did not send the"
                f" candle at {futures_api._iso(start)}"
            )
        meta = dict(base.meta)
        if "first_candle" in meta:
            meta["first_candle"] = futures_api._iso(start)
        return replace(base, meta=tuple(meta.items()))

    @staticmethod
    def _read(folder: Path, symbol: str, dataset: str, interval: str) -> Dataset:
        path = futures_api._path(folder, symbol, dataset, interval)
        stated = path.stem.rsplit("_", 1)[1]
        return futures_api._read_dataset(path, symbol, dataset, stated, interval)

    def _document(
        self,
        base: Dataset,
        new: list[list[str]],
        *,
        symbol: str,
        dataset: str,
        interval: str,
        now: datetime,
    ) -> str:
        rows = [list(row) for row in base.rows]
        snapped = None
        if dataset == FUNDING:
            moved, worst = base.snapped or (0, 0)
            last = rows[-1]
            for row in new:
                placed, offset = snap_row(row)
                if int(placed[0]) == int(last[0]):
                    if placed[1] != last[1]:
                        raise CandleDataError(
                            f"{symbol} funding: the stored rate at {last[0]} is"
                            f" {last[1]}, Binance now has {placed[1]}"
                        )
                    continue
                rows.append(placed)
                moved, worst = moved + bool(offset), max(worst, offset)
            snapped = (moved, worst) if base.snapped or moved else None
        else:
            # A file keeps its own columns (older ones have no taker volume).
            width = len((rows or new)[0])
            rows = (rows + [row[:width] for row in new])[-KEEP_CANDLES:]
        return format_dataset(
            rows,
            symbol=symbol,
            dataset=dataset,
            fetched_at=now,
            snapped=snapped,
            funding_hours=int(base.interval.removesuffix("h"))
            if dataset == FUNDING
            else 8,
            extra=dict(base.meta),
            interval=interval,
        )

    def refresh(
        self, http: httpx.Client, symbol: str, part: str, now: datetime
    ) -> None:
        """Bring one interval (or the funding history) up to date, or raise with
        nothing published."""
        source = futures_api.source(self.root, symbol, self.refreshed)
        assert source.refreshed is not None
        funding = part == FUNDING
        interval = "1h" if funding else part
        step = interval_ms(interval)
        # The open of the candle still forming: only earlier ones count.
        end = first_open_ms(interval, _ms(now - REFRESH_DELAY) - step + 1)
        datasets = [FUNDING] if funding else ["premium", "klines"]
        chart = not funding and futures_api.desk_copy(symbol, interval)
        if chart or (
            not funding
            and futures_api._path(source.research, symbol, "mark", interval).exists()
        ):
            datasets.insert(0, "mark")
        staging = source.refreshed / ".staging"
        shutil.rmtree(staging, ignore_errors=True)
        (staging / "um-futures").mkdir(parents=True)
        names: list[str] = []
        try:
            for dataset in datasets:
                if chart:
                    base, last = self._chart_base(symbol, dataset, interval, end)
                else:
                    base = self._last_valid(symbol, dataset, interval)
                    last = int(base.rows[-1][0])
                if funding:
                    size = int(base.interval.removesuffix("h")) * HOUR_MS
                    if symbol in LISTED_SYMBOLS:
                        self._check_listing(http, symbol, base.interval)
                    needed = (end - 1) // size * size
                else:
                    needed = end - step
                new = self._new_rows(
                    http,
                    symbol,
                    dataset,
                    interval,
                    last + (1 if funding else step),
                    end,
                )
                if not base.rows:
                    base = self._first_rows(base, new, symbol, dataset, last + step)
                document = self._document(
                    base,
                    new,
                    symbol=symbol,
                    dataset=dataset,
                    interval=interval,
                    now=now,
                )
                stated = base.interval if funding else interval
                name = f"{symbol}_{dataset}_{stated}.csv"
                (staging / "um-futures" / name).write_text(
                    document, encoding="utf-8", newline="\n"
                )
                # The same complete validation as every research file.
                checked = self._read(staging, symbol, dataset, interval)
                if int(checked.rows[-1][0]) < needed:
                    raise CandleDataError(
                        f"{symbol} {dataset} {stated}: Binance has not published"
                        f" {futures_api._iso(needed)} yet"
                    )
                names.append(name)
            target = source.refreshed / "um-futures"
            target.mkdir(parents=True, exist_ok=True)
            for name in names:  # perpetual candles last: they set the window
                os.replace(staging / "um-futures" / name, target / name)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            self.known.pop(symbol, None)

    @staticmethod
    def _check_listing(http: httpx.Client, symbol: str, stored: str) -> None:
        """Still trading, with the funding interval the stored file states."""
        _, hours = gold_listing(http, symbol)
        if hours is None and symbol in RESEARCH_PERP_SYMBOLS:
            hours = 8  # owner-answer:EX5-funding-default
        if hours is None:
            raise CandleDataError(
                f"{symbol}: funding interval not reported by Binance fundingInfo"
            )
        if f"{hours}h" != stored:
            raise CandleDataError(
                f"{symbol}: Binance reports funding every {hours}h, the stored file"
                f" {stored}; fetch it again by hand"
            )

    def run_once(self) -> int:
        """Refresh everything that is due; returns how many parts were published."""
        now = self.clock()
        if self.stopped_until is not None and now < self.stopped_until:
            return 0
        self.stopped_until = None
        due = self.due(now)
        if not due:
            return 0
        done = 0
        with httpx.Client(timeout=20.0, transport=self.transport) as http:
            for symbol, part in due:
                if self.stopping.is_set():
                    break
                now = self.clock()
                try:
                    self.refresh(http, symbol, part, now)
                except Throttled as exc:
                    self.stopped_until = now + exc.wait
                    self._failed(symbol, part, exc, now)
                    break
                except FAILURES as exc:
                    self._failed(symbol, part, exc, now)
                else:
                    self.troubles.pop((symbol, part), None)
                    done += 1
                    self._warm((symbol,))
        return done

    async def run_forever(self) -> None:
        try:
            while True:
                try:
                    await asyncio.to_thread(self.run_once)
                    # Validate what the timeframes list needs in the background.
                    await asyncio.to_thread(self._warm)
                except Exception:  # noqa: BLE001 - logged; the API keeps running
                    LOGGER.exception("futures_refresh_run_failed")
                await self.sleep(SLEEP_CHUNK_SECONDS)
        finally:
            self.stopping.set()

    def _warm(self, symbols: tuple[str, ...] = futures_api.DATA_SYMBOLS) -> None:
        """Read the files of each symbol again if any of them changed."""
        now = self._look()
        for symbol in symbols:
            if self.stopping.is_set():
                return
            files, held = now.get(symbol), self.known.get(symbol)
            if held is not None and held[0] == files:
                self.known[symbol] = (files, held[1], time.monotonic())
                continue
            self.known.pop(symbol, None)
            said = futures_api.timeframe_files(self.root, symbol, self.refreshed)
            self.known[symbol] = (files, said, time.monotonic())


def attach_futures_refresh(app: Any) -> None:
    """Sets ``app.state.futures_refresher`` (or why there is none)."""
    settings = app.state.settings
    app.state.futures_refresher = None
    app.state.futures_refresh_disabled_reason = None
    root = os.environ.get(futures_api.ROOT_ENV)
    refreshed = futures_api.refresh_root()
    if os.environ.get(futures_api.REFRESH_ENV, "enabled") != "enabled":
        reason = "AUTO_REFRESH_DISABLED"
    elif settings.mode.value != "research" or settings.environment.value != "dev":
        reason = "LOCAL_RESEARCH_REQUIRED"
    elif not root or refreshed is None:
        reason = "REFRESH_FOLDER_NOT_CONFIGURED"
    else:
        app.state.futures_refresher = FuturesRefresher(Path(root), refreshed)
        return
    app.state.futures_refresh_disabled_reason = reason
