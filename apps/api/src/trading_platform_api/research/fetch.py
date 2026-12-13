"""Download closed Binance Spot klines from the public market-data endpoint.

Public, unauthenticated, read-only market data. No API key is used or
accepted. Only candles closed before the fetch time are written; the provider
values are written verbatim (no repair or interpolation).
"""

from __future__ import annotations

import csv
import io
import time
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api.research.candles import (
    APPROVED_SPOT_SYMBOLS,
    RESEARCH_ONLY_SPOT_SYMBOLS,
    TIMEFRAME_SECONDS,
    CandleDataError,
    format_candle_csv,
    parse_candle_csv,
    taker_quote_ok,
)

DEFAULT_BASE_URL = "https://data-api.binance.vision"
SOURCE_ID = "binance-spot-rest-v3-klines"
_PAGE = 1000
# Gold Amendment 1 (#516 owner-answer:gold-amendment-1): exchange-shortened
# Spot candles are accepted only in the gold-study fetches, i.e. only for
# these symbols and timeframes. Everything else still fails closed.
EXCHANGE_SHORT_ALLOWED = {("PAXGUSDT", "4h"), ("PAXGUSDT", "1h")}


def fetch_klines(
    *,
    symbol: str,
    timeframe: str,
    start: datetime,
    base_url: str = DEFAULT_BASE_URL,
    client: httpx.Client | None = None,
    now: datetime | None = None,
    pause_seconds: float = 0.2,
    research_only: bool = False,
    allow_exchange_short: bool = False,
    max_gap_steps: int = 0,
    validate: bool = True,
) -> str:
    """Return a validated candle CSV document for one symbol."""
    if symbol not in APPROVED_SPOT_SYMBOLS and not (
        research_only and symbol in RESEARCH_ONLY_SPOT_SYMBOLS
    ):
        raise ValueError(f"{symbol} is not an approved Spot symbol.")
    if timeframe not in TIMEFRAME_SECONDS:
        raise ValueError(f"Unsupported timeframe {timeframe}.")
    fetched_at = (now or datetime.now(UTC)).astimezone(UTC)
    cutoff_ms = int(fetched_at.timestamp() * 1000)
    step_ms = TIMEFRAME_SECONDS[timeframe] * 1000
    cursor = int(start.astimezone(UTC).timestamp() * 1000)
    cursor += (-cursor) % step_ms
    rows: list[tuple[Any, ...]] = []
    owned = client is None
    http = client or httpx.Client(timeout=20.0)
    try:
        while cursor < cutoff_ms:
            response = http.get(
                f"{base_url.rstrip('/')}/api/v3/klines",
                params={
                    "symbol": symbol,
                    "interval": timeframe,
                    "startTime": cursor,
                    "limit": _PAGE,
                },
            )
            response.raise_for_status()
            page = response.json()
            if not isinstance(page, list):
                raise ValueError("Unexpected provider response shape.")
            for item in page:
                open_ms, close_ms = int(item[0]), int(item[6])
                if close_ms >= cutoff_ms:
                    continue
                # Taker-buy base and quote volume (fields 9, 10) are kept when
                # the provider row carries them (#516 Futures focus plan).
                taker = (item[9], item[10]) if len(item) >= 11 else ()
                if taker:
                    taker_quote_ok(item)
                rows.append(
                    (open_ms, item[1], item[2], item[3], item[4], item[5], close_ms)
                    + taker
                )
            if len(page) < _PAGE:
                break
            cursor = int(page[-1][0]) + step_ms
            time.sleep(pause_seconds)
    finally:
        if owned:
            http.close()
    document = format_candle_csv(
        source=SOURCE_ID,
        symbol=symbol,
        timeframe=timeframe,
        fetched_at=fetched_at,
        rows=rows,
    )
    if validate:  # fail closed before anything is saved
        parse_candle_csv(
            document,
            research_only=research_only,
            allow_exchange_short=allow_exchange_short,
            max_gap_steps=max_gap_steps,
        )
    return document


def _stamp(milliseconds: int) -> str:
    return datetime.fromtimestamp(milliseconds / 1000, UTC).isoformat()


def scan_spot_document(
    document: str,
    *,
    research_only: bool = False,
    allow_exchange_short: bool = False,
) -> list[str]:
    """List every anomaly in an unvalidated fetch document (never raises).

    Gold Amendment 1: the Spot ``--scan-only``. Gaps, duplicates,
    out-of-order or misaligned rows, early or late close times and bad
    OHLC/price values are each listed; the full validation that a real fetch
    would apply is then run and its failure, if any, is listed as
    ``WOULD FAIL``. The first candle is listed as Binance returned it.
    """
    lines = document.splitlines()
    header = lines[0].split() if lines else []
    meta = dict(part.split("=", 1) for part in header[1:] if "=" in part)
    symbol, timeframe = meta.get("symbol", "?"), meta.get("timeframe", "?")
    tag = f"{symbol} {timeframe}"
    step = TIMEFRAME_SECONDS.get(timeframe, 0) * 1000
    found: list[str] = []
    rows = list(csv.reader(io.StringIO("\n".join(lines[2:]))))
    if not rows or not step:
        found.append(f"{tag}: no candles returned")
    expected: int | None = None
    for row in rows:
        try:
            at, close = int(row[0]), int(row[6])
        except (ValueError, IndexError):
            found.append(f"{tag}: unreadable row {row[:1]!r}")
            continue
        if expected is None:
            found.append(f"{tag}: first candle {_stamp(at)} (as Binance returned it)")
        elif at > expected:
            count = (at - expected) // step
            found.append(f"{tag}: gap of {count} candle(s) from {_stamp(expected)}")
        elif at < expected:
            found.append(f"{tag}: duplicate or out-of-order {_stamp(at)}")
        if at % step:
            found.append(f"{tag}: candle {_stamp(at)} not aligned to {timeframe}")
        if close < at + step - 1:
            found.append(f"{tag}: candle {_stamp(at)} closed early at {_stamp(close)}")
        elif close > at + step - 1:
            found.append(f"{tag}: candle {_stamp(at)} close_time too late")
        try:
            opening, high, low, last, volume = (Decimal(v) for v in row[1:6])
            if min(opening, high, low, last) <= 0 or volume < 0:
                found.append(f"{tag}: candle {_stamp(at)} non-positive price")
            elif low > min(opening, last) or high < max(opening, last):
                found.append(f"{tag}: candle {_stamp(at)} inconsistent OHLC")
        except (InvalidOperation, ValueError):
            found.append(f"{tag}: candle {_stamp(at)} unreadable OHLCV")
        expected = at + step if expected is None else max(expected, at + step)
    try:
        parse_candle_csv(
            document,
            research_only=research_only,
            allow_exchange_short=allow_exchange_short,
        )
    except CandleDataError as exc:
        found.append(f"WOULD FAIL: {tag}: {exc}")
    return found


def write_dataset(document: str, directory: Path, symbol: str, timeframe: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{symbol}_{timeframe}.csv"
    path.write_text(document, encoding="utf-8")
    return path
