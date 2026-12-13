"""Local E11 research inputs; sourced historical margin tiers, never account APIs."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from trading_platform_api.research.candles import (
    CSV_HEADER,
    CSV_HEADER_TAKER,
    Candle,
    parse_candle_csv,
)
from trading_platform_api.research.futures_data import (
    FUNDING_SNAP_TOLERANCE_MS,
    HOUR_MS,
    LISTED_SYMBOLS,
    MAX_HALT_HOURS,
    SYMBOLS,
    interval_ms,
    validate_rows,
)
from trading_platform_api.research.report import StudyError


def utc(value: str) -> datetime:
    at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if at.tzinfo is None:
        raise StudyError("Input timestamps must have an explicit timezone.")
    return at.astimezone(UTC)


def number(value: object) -> Decimal:
    if not isinstance(value, str):
        raise StudyError("Margin/monetary values must be decimal strings.")
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise StudyError("Invalid financial decimal input.") from exc
    if not result.is_finite():
        raise StudyError("Non-finite financial input.")
    return result


@dataclass(frozen=True)
class MarginTier:
    symbol: str
    start: datetime
    end: datetime
    floor: Decimal
    cap: Decimal
    rate: Decimal
    amount: Decimal


@dataclass(frozen=True)
class MarginSchedule:
    source: str
    retrieved_at: datetime
    tiers: tuple[MarginTier, ...]
    content_sha256: str

    def maintenance(self, symbol: str, at: datetime, notional: Decimal) -> Decimal:
        matches = [
            t
            for t in self.tiers
            if t.symbol == symbol
            and t.start <= at < t.end
            and t.floor <= notional < t.cap
        ]
        if len(matches) != 1:
            raise StudyError(
                f"{symbol} {at.isoformat()}: historical margin tier unavailable"
            )
        tier = matches[0]
        required = notional * tier.rate - tier.amount
        if required < 0:
            raise StudyError("Margin table produces negative maintenance margin.")
        return required


def load_margin_schedule(
    path: Path, symbols: Sequence[str] = SYMBOLS
) -> MarginSchedule:
    """Load a sourced tier table; ``symbols`` are the ones it may cover (the
    carry symbols by default; the R1 XAUUSDT tracker passes its own)."""
    raw = path.read_bytes()
    body = json.loads(raw)
    source = body["source"]
    if not isinstance(source, str) or not source.startswith("https://"):
        raise StudyError("Margin table needs its HTTPS source reference.")
    source_url = urlsplit(source)
    if not source_url.hostname or source_url.username or source_url.password:
        raise StudyError(
            "Margin source must be a public reference without credentials."
        )
    retrieved = utc(body["retrieved_at"])
    tiers = tuple(
        MarginTier(
            row["symbol"],
            utc(row["effective_from"]),
            utc(row["effective_until"]),
            number(row["notional_floor"]),
            number(row["notional_cap"]),
            number(row["maintenance_rate"]),
            number(row["maintenance_amount"]),
        )
        for row in body["tiers"]
    )
    if not tiers:
        raise StudyError("Empty maintenance-margin schedule.")
    for i, tier in enumerate(tiers):
        if (
            tier.symbol not in symbols
            or tier.start >= tier.end
            or not Decimal(0) <= tier.floor < tier.cap
            or not Decimal(0) < tier.rate < Decimal(1)
            or tier.amount < 0
            or tier.floor * tier.rate - tier.amount < 0
        ):
            raise StudyError("Invalid maintenance-margin tier.")
        for other in tiers[:i]:
            if (
                tier.symbol == other.symbol
                and tier.start < other.end
                and other.start < tier.end
                and tier.floor < other.cap
                and other.floor < tier.cap
            ):
                raise StudyError("Overlapping maintenance-margin tiers.")
    return MarginSchedule(source, retrieved, tiers, sha256(raw).hexdigest())


@dataclass(frozen=True)
class CarryData:
    symbol: str
    spot: tuple[Candle, ...]
    perp: tuple[Candle, ...]
    mark: tuple[Candle, ...]
    funding: tuple[tuple[datetime, Decimal], ...]
    digests: dict[str, str]
    # E11b Amendment 2: accepted exchange events, for the report's Limitations.
    events: tuple[str, ...] = ()


# EX2 (#609) / EX5 (#623): provenance keys a listed perpetual's file carries
# (listing check: listing time, first candle, funding interval source).
GOLD_KEYS = frozenset({"listed_at", "first_candle", "funding_interval_source"})


def _futures_rows(
    path: Path,
    symbol: str,
    dataset: str,
    funding_interval: str = "8h",
    kline_interval: str = "1h",
) -> tuple[list[list[str]], str]:
    raw = path.read_bytes()
    document = raw.decode("utf-8")
    header, body = document.split("\n", 1)
    prefix, recorded = header.rsplit(" content_sha256=", 1)
    if sha256((prefix + "\n" + body).encode()).hexdigest() != recorded:
        raise StudyError(f"{path.name}: content SHA256 mismatch")
    parts = prefix.removeprefix("# ").split()
    meta = dict(part.split("=", 1) for part in parts)
    if len(parts) != len(meta):
        raise StudyError(f"{path.name}: duplicate provenance field")
    snap_keys = {"grid_snapped_rows", "grid_snap_max_offset_ms"}
    extra = set(meta) - {
        "source",
        "venue",
        "symbol",
        "dataset",
        "interval",
        "fetched_at",
    }
    if symbol in LISTED_SYMBOLS:
        if not GOLD_KEYS <= extra:
            raise StudyError(f"{path.name}: provenance mismatch")
        extra = extra - GOLD_KEYS
    # F-VT (#679): a perpetual-only fetch that skipped the premium index says
    # so; a premium file can never carry it.
    skipped = meta.get("premium") == "skipped" and dataset != "premium"
    if skipped:
        extra = extra - {"premium"}
    if extra and (
        dataset != "funding"
        or extra != snap_keys
        or not all(meta[key].isdigit() for key in snap_keys)
        or int(meta["grid_snap_max_offset_ms"]) > FUNDING_SNAP_TOLERANCE_MS
    ):
        raise StudyError(f"{path.name}: provenance mismatch")
    if (
        not header.startswith("# ")
        or len(meta)
        != 6
        + len(extra)
        + (len(GOLD_KEYS) if symbol in LISTED_SYMBOLS else 0)
        + int(skipped)
        or meta["venue"] != "BINANCE-USDM"
        or meta["symbol"] != symbol
        or meta["dataset"] != dataset
        or not meta["source"]
        or meta["interval"]
        != (funding_interval if dataset == "funding" else kline_interval)
    ):
        raise StudyError(f"{path.name}: provenance mismatch")
    fetched = utc(meta["fetched_at"])
    reader = csv.reader(io.StringIO(body))
    columns = tuple(next(reader))
    expected = (
        (("funding_time_ms", "funding_rate"),)
        if dataset == "funding"
        # Perpetual klines may carry taker-buy volume (#516); older files do not.
        else (CSV_HEADER, CSV_HEADER_TAKER)
        if dataset == "klines"
        else (CSV_HEADER,)
    )
    if columns not in expected:
        raise StudyError(f"{path.name}: invalid CSV columns")
    rows = list(reader)
    if not rows:
        raise StudyError(f"{path.name}: empty data")
    # Validate the whole supplied file, including its closure and stated grid.
    start_ms, last_ms = int(rows[0][0]), int(rows[-1][0])
    end_ms = last_ms + (1 if dataset == "funding" else interval_ms(kline_interval))
    if end_ms > int(fetched.timestamp() * 1000):
        raise StudyError(f"{path.name}: unsettled or unclosed data")
    hours = funding_interval.removesuffix("h")
    if not hours.isdigit() or int(hours) not in (1, 2, 4, 8):
        raise StudyError(f"{path.name}: unsupported funding interval")
    validate_rows(
        rows,
        symbol=symbol,
        dataset=dataset,
        start_ms=start_ms,
        end_ms=end_ms,
        funding_ms=int(hours) * HOUR_MS,
        interval=kline_interval,
    )
    return rows, sha256(raw).hexdigest()


def load_carry_data(
    directory: Path, symbol: str, start: datetime, end: datetime
) -> CarryData:
    """Load one fixed set without changing dates or substituting symbols."""
    if symbol not in SYMBOLS:
        raise StudyError("Unregistered carry symbol.")
    start_ms, end_ms = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
    spot_bytes = (directory / "spot" / f"{symbol}_1h.csv").read_bytes()
    spot_series = parse_candle_csv(
        spot_bytes.decode().replace("\r\n", "\n"),
        allow_exchange_short=True,
        max_gap_steps=MAX_HALT_HOURS,
    )
    if spot_series.symbol != symbol or spot_series.timeframe != "1h":
        raise StudyError("Spot symbol/timeframe mismatch.")
    spot = tuple(c for c in spot_series.candles if start <= c.open_time < end)
    digests = {"spot": sha256(spot_bytes).hexdigest()}
    events = [
        f"{symbol} spot candle {at.isoformat()} closed early"
        for at in spot_series.short_candles
        if start <= at < end
    ]
    events += [
        f"{symbol} spot trading halt: candle {at.isoformat()} missing"
        for at in spot_series.missing_candles
        if start <= at < end
    ]
    loaded: dict[str, list[list[str]]] = {}
    for kind in ("klines", "premium", "funding", "mark"):
        interval = "8h" if kind == "funding" else "1h"
        rows, digest = _futures_rows(
            directory / "um-futures" / f"{symbol}_{kind}_{interval}.csv", symbol, kind
        )
        selected = [r for r in rows if start_ms <= int(r[0]) < end_ms]
        events += validate_rows(
            selected, symbol=symbol, dataset=kind, start_ms=start_ms, end_ms=end_ms
        )
        digests[kind] = digest
        loaded[kind] = selected

    def candles(kind: str) -> tuple[Candle, ...]:
        return tuple(
            Candle(
                datetime.fromtimestamp(int(r[0]) / 1000, UTC),
                *(Decimal(v) for v in r[1:6]),
            )
            for r in loaded[kind]
        )

    perp, mark = candles("klines"), candles("mark")
    # Amendment 4: trade only hours where Spot and the perpetual both traded;
    # a halt in either market skips the other's candle (validated <= 3h runs).
    spot_times = {c.open_time for c in spot}
    perp_times = {c.open_time for c in perp}
    traded = spot_times & perp_times
    events += [
        f"{symbol} {at.isoformat()} skipped: "
        + ("perpetual halted" if at in spot_times else "Spot halted")
        for at in sorted(spot_times ^ perp_times)
    ]
    spot = tuple(c for c in spot if c.open_time in traded)
    perp = tuple(c for c in perp if c.open_time in traded)
    if not traded <= {c.open_time for c in mark}:
        raise StudyError(
            f"{symbol}: mark candle missing where Spot and perpetual traded"
        )
    mark = tuple(c for c in mark if c.open_time in traded)
    funding = tuple(
        (datetime.fromtimestamp(int(r[0]) / 1000, UTC), Decimal(r[1]))
        for r in loaded["funding"]
    )
    return CarryData(symbol, spot, perp, mark, funding, digests, tuple(events))
