"""Validated closed Spot candles loaded from a provenance-stamped CSV file.

File format (written by ``research fetch``)::

    # source=<id> venue=BINANCE-SPOT symbol=BTCUSDT timeframe=4h fetched_at=<UTC>
    open_time_ms,open,high,low,close,volume,close_time_ms
    1546300800000,3701.23,3810.16,3642.00,3797.14,7457.2,1546315199999

Any gap, misalignment, unclosed candle, inconsistent OHLC value or missing
provenance rejects the whole file. Nothing is filled in or repaired.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from typing import Any

TIMEFRAME_SECONDS = {"1h": 3600, "4h": 14400, "1d": 86400}
APPROVED_SPOT_SYMBOLS = {
    "BTCUSDT": "BTC-USDT-SPOT",
    "ETHUSDT": "ETH-USDT-SPOT",
    "BNBUSDT": "BNB-USDT-SPOT",
    "SOLUSDT": "SOL-USDT-SPOT",
    "XRPUSDT": "XRP-USDT-SPOT",
}
# Research-only symbols for the candidate tournament (owner-approved
# "tournament OK" and gold amendment, #516, 2026-11-27). Never used by the UI,
# the daily check or the live refresh path, which stay on APPROVED_SPOT_SYMBOLS.
RESEARCH_ONLY_SPOT_SYMBOLS = {
    "ADAUSDT": "ADA-USDT-SPOT",
    "DOGEUSDT": "DOGE-USDT-SPOT",
    "LTCUSDT": "LTC-USDT-SPOT",
    "LINKUSDT": "LINK-USDT-SPOT",
    "AVAXUSDT": "AVAX-USDT-SPOT",
    "DOTUSDT": "DOT-USDT-SPOT",
    "TRXUSDT": "TRX-USDT-SPOT",
    "BCHUSDT": "BCH-USDT-SPOT",
    "PAXGUSDT": "PAXG-USDT-SPOT",
}
CSV_HEADER = ("open_time_ms", "open", "high", "low", "close", "volume", "close_time_ms")
# Taker-buy volume (Binance kline fields 9 and 10), kept since the Futures focus
# plan on #516: free provider data that was discarded. Files written before it
# keep the 7-column header and stay valid.
TAKER_COLUMNS = ("taker_buy_base_volume", "taker_buy_quote_volume")
CSV_HEADER_TAKER = CSV_HEADER + TAKER_COLUMNS
MAX_CANDLES = 200_000


class CandleDataError(ValueError):
    """Candle data is missing, unprovenanced, discontinuous or inconsistent."""


@dataclass(frozen=True, slots=True)
class Candle:
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass(frozen=True, slots=True)
class CandleSeries:
    source: str
    venue: str
    symbol: str
    timeframe: str
    fetched_at: datetime
    candles: tuple[Candle, ...]
    content_sha256: str
    # Amendment 2 (E11b only): exchange-shortened candles accepted as recorded.
    short_candles: tuple[datetime, ...] = ()
    # Amendment 3 (E11b only): open times of candles missing in a trading halt.
    missing_candles: tuple[datetime, ...] = ()

    @property
    def instrument_id(self) -> str:
        return (
            APPROVED_SPOT_SYMBOLS.get(self.symbol)
            or (RESEARCH_ONLY_SPOT_SYMBOLS[self.symbol])
        )

    @property
    def first_open(self) -> datetime:
        return self.candles[0].open_time

    @property
    def last_open(self) -> datetime:
        return self.candles[-1].open_time


def _utc_from_ms(value: str, field: str, line: int) -> datetime:
    if not value.isdigit():
        raise CandleDataError(f"line {line}: {field} must be integer milliseconds.")
    return datetime.fromtimestamp(int(value) / 1000, tz=UTC)


def _decimal(value: str, field: str, line: int) -> Decimal:
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise CandleDataError(f"line {line}: {field} is not a decimal.") from exc
    if not number.is_finite():
        raise CandleDataError(f"line {line}: {field} must be finite.")
    return number


def _parse_metadata(line: str) -> dict[str, str]:
    if not line.startswith("# "):
        raise CandleDataError("The provenance header line is missing.")
    fields: dict[str, str] = {}
    for part in line[2:].split():
        key, separator, value = part.partition("=")
        if not separator or not value or key in fields:
            raise CandleDataError("The provenance header is malformed.")
        fields[key] = value
    for key in ("source", "venue", "symbol", "timeframe", "fetched_at"):
        if key not in fields:
            raise CandleDataError(f"The provenance header lacks {key}.")
    return fields


def parse_candle_csv(
    text: str,
    *,
    research_only: bool = False,
    allow_exchange_short: bool = False,
    max_gap_steps: int = 0,
) -> CandleSeries:
    """Parse and validate one provenance-stamped candle CSV document.

    ``research_only`` also accepts ``RESEARCH_ONLY_SPOT_SYMBOLS`` (tournament).
    ``allow_exchange_short`` (E11b Amendment 2 only) accepts a candle that the
    exchange closed early, unchanged, if a later candle follows it.
    ``max_gap_steps`` (E11b Amendment 3 only) accepts a run of at most that many
    missing candles as a trading halt; they are reported, never filled.
    """
    lines = text.splitlines()
    if len(lines) < 3:
        raise CandleDataError("The candle file has no candles.")
    meta = _parse_metadata(lines[0])
    symbol, timeframe = meta["symbol"], meta["timeframe"]
    if symbol not in APPROVED_SPOT_SYMBOLS and not (
        research_only and symbol in RESEARCH_ONLY_SPOT_SYMBOLS
    ):
        raise CandleDataError(f"{symbol} is not an approved Spot symbol.")
    if timeframe not in TIMEFRAME_SECONDS:
        raise CandleDataError(f"Unsupported timeframe {timeframe}.")
    if meta["venue"] != "BINANCE-SPOT":
        raise CandleDataError("Only BINANCE-SPOT candles are supported.")
    try:
        fetched_at = datetime.fromisoformat(meta["fetched_at"].replace("Z", "+00:00"))
    except ValueError as exc:
        raise CandleDataError("fetched_at is not an ISO-8601 time.") from exc
    if fetched_at.tzinfo is None:
        raise CandleDataError("fetched_at must be timezone-aware.")
    fetched_at = fetched_at.astimezone(UTC)

    reader = csv.reader(io.StringIO("\n".join(lines[1:])))
    header = tuple(next(reader))
    if header not in (CSV_HEADER, CSV_HEADER_TAKER):
        raise CandleDataError("The CSV column header is not the expected header.")
    step_ms = TIMEFRAME_SECONDS[timeframe] * 1000
    candles: list[Candle] = []
    previous_ms: int | None = None
    shorts: list[datetime] = []
    missing: list[datetime] = []
    for offset, row in enumerate(reader):
        line = offset + 3
        if len(row) != len(header):
            raise CandleDataError(f"line {line}: expected {len(header)} fields.")
        open_ms = int(row[0]) if row[0].isdigit() else -1
        if open_ms < 0:
            raise CandleDataError(f"line {line}: open_time_ms must be an integer.")
        if open_ms % step_ms != 0:
            raise CandleDataError(f"line {line}: candle is not aligned to {timeframe}.")
        if (
            previous_ms is not None
            and open_ms > previous_ms + step_ms
            and (open_ms - previous_ms) % step_ms == 0
            and (open_ms - previous_ms) // step_ms - 1 <= max_gap_steps
        ):
            missing.extend(
                _utc_from_ms(str(at), "gap", line)
                for at in range(previous_ms + step_ms, open_ms, step_ms)
            )
        elif previous_ms is not None and open_ms != previous_ms + step_ms:
            gap_start = _utc_from_ms(str(previous_ms + step_ms), "gap", line)
            raise CandleDataError(
                f"line {line}: candles are not contiguous; first missing candle "
                f"opens at {gap_start.isoformat()}. Choose a period without gaps."
            )
        open_time = _utc_from_ms(row[0], "open_time_ms", line)
        close_ms = row[6]
        short = (
            allow_exchange_short
            and close_ms.isdigit()
            and open_ms <= int(close_ms) < open_ms + step_ms - 1
        )
        if short:
            shorts.append(open_time)
        elif close_ms != str(open_ms + step_ms - 1):
            raise CandleDataError(
                f"line {line}: {symbol} candle opening at {open_time.isoformat()} "
                f"has close_time_ms {close_ms}, expected {open_ms + step_ms - 1}; "
                "close_time_ms does not match. Choose a later start."
            )
        if _utc_from_ms(close_ms, "close_time_ms", line) >= fetched_at:
            raise CandleDataError(f"line {line}: candle was not closed when fetched.")
        values = [
            _decimal(row[index], CSV_HEADER[index], line) for index in range(1, 6)
        ]
        opening, high, low, close, volume = values
        if min(opening, high, low, close) <= 0 or volume < 0:
            raise CandleDataError(f"line {line}: prices must be positive.")
        if low > min(opening, close) or high < max(opening, close):
            raise CandleDataError(f"line {line}: OHLC values are inconsistent.")
        if header == CSV_HEADER_TAKER:
            check_taker_buy(row, line)
        candles.append(Candle(open_time, opening, high, low, close, volume))
        previous_ms = open_ms
        if len(candles) > MAX_CANDLES:
            raise CandleDataError("The candle file exceeds the supported size.")
    if not candles:
        raise CandleDataError("The candle file has no candles.")
    if shorts and shorts[-1] == candles[-1].open_time:
        raise CandleDataError(
            "The last candle closed early; it must be followed by an on-time candle."
        )
    digest = sha256(text.encode("utf-8")).hexdigest()
    return CandleSeries(
        source=meta["source"],
        venue=meta["venue"],
        symbol=symbol,
        timeframe=timeframe,
        fetched_at=fetched_at,
        candles=tuple(candles),
        content_sha256=digest,
        short_candles=tuple(shorts),
        missing_candles=tuple(missing),
    )


def check_taker_buy(row: Sequence[str], line: int) -> None:
    """Taker-buy base and quote volume: finite, >= 0, base <= volume."""
    taker_base = _decimal(row[7], TAKER_COLUMNS[0], line)
    taker_quote = _decimal(row[8], TAKER_COLUMNS[1], line)
    if (
        taker_base < 0
        or taker_quote < 0
        or taker_base > _decimal(row[5], "volume", line)
    ):
        raise CandleDataError(
            f"line {line}: taker-buy volume is negative or exceeds the volume."
        )


def taker_quote_ok(item: Sequence[Any]) -> None:
    """A provider kline's taker-buy quote volume (field 10) must not exceed
    its total quote volume (field 7); checked while field 7 is still present,
    since files keep only the taker columns (Codex #698)."""
    try:
        taker, total = Decimal(str(item[10])), Decimal(str(item[7]))
    except (InvalidOperation, IndexError) as exc:
        raise CandleDataError("Malformed provider kline volume fields.") from exc
    if not taker.is_finite() or not total.is_finite() or taker < 0 or taker > total:
        raise CandleDataError(
            "Provider kline: taker-buy quote volume is negative or exceeds the "
            "quote volume (fails closed)."
        )


def format_candle_csv(
    *,
    source: str,
    symbol: str,
    timeframe: str,
    fetched_at: datetime,
    rows: Sequence[tuple[Any, ...]],
) -> str:
    """Write provider rows verbatim with the provenance header (7 columns, or
    9 with taker-buy volume; every row of one document has the same width)."""
    widths = {len(row) for row in rows}
    if widths - {len(CSV_HEADER), len(CSV_HEADER_TAKER)} or len(widths) > 1:
        raise CandleDataError("Candle rows have an unexpected or mixed width.")
    header = CSV_HEADER_TAKER if widths == {len(CSV_HEADER_TAKER)} else CSV_HEADER
    stamp = fetched_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    out = [
        f"# source={source} venue=BINANCE-SPOT symbol={symbol} "
        f"timeframe={timeframe} fetched_at={stamp}",
        ",".join(header),
    ]
    out.extend(",".join(str(value) for value in row) for row in rows)
    return "\n".join(out) + "\n"
