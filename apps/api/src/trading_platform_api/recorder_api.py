"""Read-only desk API for recorded order flow (#699, part 2).

Serves the OF5 recorder summaries that ``recorder-pull`` copied to
``<Futures research root>/recorder/<day>/`` (in the Docker stack the
folder ``TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR``, default ``./research-data``,
is mounted there): recorded footprint aggregated from the
per-minute summaries to the chart's timeframe and row size, and 5 s book
snapshots for the heatmap, with every GAP mark kept, and (schema v3) per-minute
perpetual liquidations aggregated to the chart's timeframe, labelled a lower
bound (Binance pushes at most one liquidation per symbol per second).

- Rows: BTCUSDT/ETHUSDT fixed; every other symbol's stored row is per day
  (recorded in each day's manifest). A requested row must be a multiple of
  every day's stored row in the range; the default is their least common
  multiple (one day: that day's row).
- Aggregation is exact (Decimal sums of the stored rows). A bar is ``GAP``
  when any of its minutes is GAP: it carries no rows, never a partial or
  filled value. A coarser book row is listed only when it lies wholly inside
  the snapshot's covered range.
- Every response is labelled "recorded (OF5) — not evidence".
- Fails closed: an unconfigured root is 503, a day not pulled 404, a day whose
  manifest does not list the market and symbol (not recorded, for example
  Spot set to ``none``) 404 ``RECORDER_NOT_RECORDED``, a day whose files do
  not match its manifest 422. Nothing is fetched, repaired or filled.

No order path, no keys, no account data; local research mode only.
"""

from __future__ import annotations

import gzip
import json
import math
import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from trading_platform_api.recorder.summaries import (
    BOOK_INTERVAL_MS,
    COMPLETENESS,
    LABEL,
    LIQUIDATION_MARKET,
    MARKETS,
    SIDES,
    manifest_symbols,
    read_verified_manifest,
)
from trading_platform_api.recorder.symbols import FIXED_ROWS, allowed
from trading_platform_api.strategy_api import StrategySignalApiError

ROOT_ENV = "TRADING_PLATFORM_RECORDER_ROOT"
FUTURES_ROOT_ENV = "TRADING_PLATFORM_FUTURES_RESEARCH_ROOT"
MINUTE_MS = 60_000
DAY_MS = 86_400_000
TIMEFRAMES = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "4h": 240,
    "1d": 1440,
}
MAX_FOOTPRINT_DAYS = 31
MAX_FOOTPRINT_BARS = 2000
MAX_BOOK_SNAPSHOTS = 4320


def error(status: int, code: str, detail: str) -> StrategySignalApiError:
    return StrategySignalApiError(
        status=status, code=code, title="Recorded order flow unavailable", detail=detail
    )


def recorder_root() -> Path:
    explicit = os.environ.get(ROOT_ENV)
    if explicit:
        return Path(explicit)
    futures = os.environ.get(FUTURES_ROOT_ENV)
    if futures:
        return Path(futures) / "recorder"
    raise error(
        503,
        "RECORDER_DATA_NOT_CONFIGURED",
        f"Set {FUTURES_ROOT_ENV} (or {ROOT_ENV}) to the research data folder.",
    )


# A verified day is cached by its files' (name, size, mtime): a change re-verifies.
_VERIFIED: dict[tuple[Any, ...], dict[str, Any]] = {}


def verified_day(root: Path, day: str) -> dict[str, Any]:
    folder = root / day
    if not (folder / "manifest.json").exists():
        raise error(
            404,
            "RECORDER_DAY_MISSING",
            f"No pulled summary for {day}; run recorder-pull. Nothing is served.",
        )
    stamp = (
        day,
        *sorted(
            (p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in folder.iterdir()
        ),
    )
    cached = _VERIFIED.get(stamp)
    if cached is not None:
        return cached
    manifest, reason = read_verified_manifest(folder, day)
    if manifest is None:
        raise error(
            422,
            "RECORDER_DAY_UNVERIFIED",
            f"The summary for {day} does not verify ({reason}); nothing is served.",
        )
    _VERIFIED[stamp] = manifest
    return manifest


def _parse_time(text: str, name: str) -> int:
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise error(
            422, "RECORDER_RANGE_INVALID", f"{name} must be an ISO-8601 UTC time."
        ) from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return int(moment.timestamp() * 1000)


def _days(start: int, end: int) -> list[str]:
    first = datetime.fromtimestamp(start / 1000, UTC).date()
    last = datetime.fromtimestamp((end - 1) / 1000, UTC).date()
    return [
        (first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)
    ]


def stored_row(
    manifest: dict[str, Any], market: str, symbol: str, kind: str
) -> Decimal | None:
    """The row a day's ``kind`` (footprint or book) file was built with; None
    when that day had none (no previous close: the whole day is GAP)."""
    listed = ((manifest.get("rows") or {}).get(market) or {}).get(symbol)
    if isinstance(listed, dict):
        value = listed.get(kind)
        return None if value is None else Decimal(str(value))
    older = ((manifest.get("parameters") or {}).get(f"{kind}_row") or {}).get(symbol)
    if older is not None:
        return Decimal(str(older))
    fixed = FIXED_ROWS.get(symbol)
    return None if fixed is None else fixed[0 if kind == "footprint" else 1]


def _lcm(rows: list[Decimal]) -> Decimal:
    places = max(-min(r.as_tuple().exponent, 0) for r in rows)  # type: ignore[operator]
    scale = Decimal(10) ** places
    return Decimal(math.lcm(*(int(r * scale) for r in rows))) / scale


def _row(
    text: str | None,
    days: list[tuple[str, dict[str, Any]]],
    market: str,
    symbol: str,
    kind: str,
) -> Decimal:
    bases = [
        b for _, m in days if (b := stored_row(m, market, symbol, kind)) is not None
    ]
    if text is None:
        if not bases:
            raise error(
                422,
                "RECORDER_NO_ROW",
                "No day in the range has a stored row for this symbol (no "
                "previous close); every bar is GAP.",
            )
        return _lcm(bases)
    try:
        row = Decimal(text)
    except InvalidOperation:
        raise error(422, "RECORDER_ROW_INVALID", "row must be a number.") from None
    if not row.is_finite() or row <= 0 or any(row % b != 0 for b in bases):
        listed = ", ".join(sorted({_amount(b) for b in bases}))
        raise error(
            422,
            "RECORDER_ROW_INVALID",
            f"row must be a positive multiple of the stored row(s) {listed}.",
        )
    return row


def _lines(path: Path) -> Iterator[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            yield json.loads(line)


def _amount(value: Decimal) -> str:
    return "0" if value == 0 else format(value.normalize(), "f")


def _bucket(price: Decimal, row: Decimal) -> Decimal:
    return price - price % row


def _provenance(
    days: list[tuple[str, dict[str, Any]]], kind: str, market: str, symbol: str
) -> list[dict[str, Any]]:
    out = []
    for day, manifest in days:
        item = next(
            f
            for f in manifest["files"]
            if f["kind"] == kind and f["market"] == market and f["symbol"] == symbol
        )
        out.append(
            {
                "day": day,
                "file": item["file"],
                "sha256": item["sha256"],
                "code_commit": manifest.get("code_commit"),
                "stored_row": (
                    None
                    if (b := stored_row(manifest, market, symbol, kind)) is None
                    else _amount(b)
                ),
                "raw_files": len(manifest.get("raw_files") or []),
                "recorder_gaps": len(manifest.get("recorder_gaps") or []),
            }
        )
    return out


def _recorded(days: list[tuple[str, dict[str, Any]]], market: str, symbol: str) -> None:
    """Fail closed with 404 when a day in the range did not record ``market``
    ``symbol`` (its manifest does not list it: for example Spot set to ``none``,
    owner-answer:orderflow-hybrid-r1 1d). Nothing is served or filled."""
    for day, manifest in days:
        if symbol not in manifest_symbols(manifest)[market]:
            raise error(
                404,
                "RECORDER_NOT_RECORDED",
                f"{market} {symbol} was not recorded on {day} (recorder setting);"
                " nothing is served.",
            )


def footprint_view(
    root: Path,
    market: str,
    symbol: str,
    timeframe: str,
    row_text: str | None,
    start: int,
    end: int,
) -> dict[str, Any]:
    step = TIMEFRAMES[timeframe] * MINUTE_MS
    first = start - start % step
    last = end if end % step == 0 else end - end % step + step
    if last <= first:
        raise error(422, "RECORDER_RANGE_INVALID", "end must be after start.")
    if (
        last - first
    ) // step > MAX_FOOTPRINT_BARS or last - first > MAX_FOOTPRINT_DAYS * DAY_MS:
        raise error(
            422,
            "RECORDER_RANGE_TOO_LARGE",
            f"At most {MAX_FOOTPRINT_BARS} bars and {MAX_FOOTPRINT_DAYS} days per request.",
        )
    days = [(d, verified_day(root, d)) for d in _days(first, last)]
    _recorded(days, market, symbol)
    row = _row(row_text, days, market, symbol, "footprint")
    name = f"{market}-{symbol}-footprint.jsonl.gz"
    bars: dict[int, dict[str, Any]] = {}
    for day, _ in days:
        for line in _lines(root / day / name):
            t = int(line["t"])
            if not first <= t < last:
                continue
            bar = bars.setdefault(
                t - t % step, {"gap_minutes": 0, "minutes": 0, "cells": {}}
            )
            bar["minutes"] += 1
            if line["status"] != "OK":
                bar["gap_minutes"] += 1
                continue
            for price, buy, sell, buys, sells in line["rows"]:
                cell = bar["cells"].setdefault(
                    _bucket(Decimal(price), row), [Decimal(0), Decimal(0), 0, 0]
                )
                cell[0] += Decimal(buy)
                cell[1] += Decimal(sell)
                cell[2] += int(buys)
                cell[3] += int(sells)
    out = []
    for t in range(first, last, step):
        found = bars.get(t)
        expected = TIMEFRAMES[timeframe]
        if found is None or found["minutes"] != expected or found["gap_minutes"]:
            out.append(
                {
                    "t": t,
                    "status": "GAP",
                    "gap_minutes": expected
                    if found is None
                    else found["gap_minutes"] + expected - found["minutes"],
                }
            )
            continue
        cells = found["cells"]
        out.append(
            {
                "t": t,
                "status": "OK",
                "rows": [
                    [_amount(p), _amount(c[0]), _amount(c[1]), c[2], c[3]]
                    for p, c in sorted(cells.items())
                ],
                "buy_volume": _amount(sum((c[0] for c in cells.values()), Decimal(0))),
                "sell_volume": _amount(sum((c[1] for c in cells.values()), Decimal(0))),
            }
        )
    return {
        "label": LABEL,
        "evidence": False,
        "market": market,
        "symbol": symbol,
        "timeframe": timeframe,
        "row": _amount(row),
        "columns": ["price", "buy_volume", "sell_volume", "buy_trades", "sell_trades"],
        "bars": out,
        "provenance": _provenance(days, "footprint", market, symbol),
    }


def book_view(
    root: Path,
    market: str,
    symbol: str,
    row_text: str | None,
    start: int,
    end: int,
    every: int,
) -> dict[str, Any]:
    if every <= 0 or every % (BOOK_INTERVAL_MS // 1000) != 0:
        raise error(
            422, "RECORDER_EVERY_INVALID", "every must be a positive multiple of 5 s."
        )
    every_ms = every * 1000
    if end <= start:
        raise error(422, "RECORDER_RANGE_INVALID", "end must be after start.")
    if (end - start) // every_ms > MAX_BOOK_SNAPSHOTS:
        raise error(
            422,
            "RECORDER_RANGE_TOO_LARGE",
            f"At most {MAX_BOOK_SNAPSHOTS} snapshots per request; raise every.",
        )
    days = [(d, verified_day(root, d)) for d in _days(start, end)]
    _recorded(days, market, symbol)
    row = _row(row_text, days, market, symbol, "book")
    name = f"{market}-{symbol}-book.jsonl.gz"
    snapshots = []
    for day, _ in days:
        for line in _lines(root / day / name):
            t = int(line["t"])
            if not start <= t < end or t % every_ms != 0:
                continue
            if line["status"] != "OK":
                snapshots.append(
                    {"t": t, "status": "GAP", "reason": line.get("reason")}
                )
                continue
            low, high = Decimal(line["lo"]), Decimal(line["hi"])
            first = low if low % row == 0 else _bucket(low, row) + row
            cells: dict[Decimal, list[Decimal]] = {}
            for price, bid, ask in line["rows"]:
                bucket = _bucket(Decimal(price), row)
                if bucket < first or bucket + row > high:
                    continue  # a coarser row not wholly inside the covered range
                cell = cells.setdefault(bucket, [Decimal(0), Decimal(0)])
                cell[0] += Decimal(bid)
                cell[1] += Decimal(ask)
            last = _bucket(high, row)
            if last <= first:
                snapshots.append({"t": t, "status": "GAP", "reason": "NO_COVERED_ROW"})
                continue
            snapshots.append(
                {
                    "t": t,
                    "status": "OK",
                    "bid": line["bid"],
                    "ask": line["ask"],
                    **(
                        {"outside_covered_range": line["outside_covered_range"]}
                        if line.get("outside_covered_range")
                        else {}
                    ),
                    "lo": _amount(first),
                    "hi": _amount(last),
                    "rows": [
                        [_amount(p), _amount(c[0]), _amount(c[1])]
                        for p, c in sorted(cells.items())
                    ],
                }
            )
    return {
        "label": LABEL,
        "evidence": False,
        "market": market,
        "symbol": symbol,
        "row": _amount(row),
        "every_seconds": every,
        "columns": ["price", "bid_size", "ask_size"],
        "snapshots": snapshots,
        "provenance": _provenance(days, "book", market, symbol),
    }


def liquidations_view(
    root: Path, symbol: str, timeframe: str, start: int, end: int
) -> dict[str, Any]:
    step = TIMEFRAMES[timeframe] * MINUTE_MS
    first = start - start % step
    last = end if end % step == 0 else end - end % step + step
    if last <= first:
        raise error(422, "RECORDER_RANGE_INVALID", "end must be after start.")
    if (
        last - first
    ) // step > MAX_FOOTPRINT_BARS or last - first > MAX_FOOTPRINT_DAYS * DAY_MS:
        raise error(
            422,
            "RECORDER_RANGE_TOO_LARGE",
            f"At most {MAX_FOOTPRINT_BARS} bars and {MAX_FOOTPRINT_DAYS} days per request.",
        )
    days = [(d, verified_day(root, d)) for d in _days(first, last)]
    name = f"{LIQUIDATION_MARKET}-{symbol}-liquidations.jsonl.gz"
    for day, manifest in days:
        if not any(f.get("file") == name for f in manifest["files"]):
            raise error(
                404,
                "LIQUIDATIONS_NOT_SUMMARISED",
                f"The summary for {day} has no liquidation file (schema v2); "
                "nothing is served.",
            )
    bars: dict[int, dict[str, Any]] = {}
    for day, _ in days:
        for line in _lines(root / day / name):
            t = int(line["t"])
            if not first <= t < last:
                continue
            bar = bars.setdefault(
                t - t % step,
                {
                    "gap_minutes": 0,
                    "minutes": 0,
                    "sides": {
                        s: [0, Decimal(0), Decimal(0), None] for s in SIDES.values()
                    },
                },
            )
            bar["minutes"] += 1
            if line["status"] != "OK":
                bar["gap_minutes"] += 1
                continue
            for side, cell in bar["sides"].items():
                found = line[side]
                cell[0] += int(found["count"])
                cell[1] += Decimal(found["base"])
                cell[2] += Decimal(found["quote"])
                big = found.get("largest")
                if big is not None and (
                    cell[3] is None or Decimal(big["size"]) > Decimal(cell[3]["size"])
                ):
                    cell[3] = big
    out = []
    expected = TIMEFRAMES[timeframe]
    for t in range(first, last, step):
        found_bar = bars.get(t)
        if (
            found_bar is None
            or found_bar["minutes"] != expected
            or found_bar["gap_minutes"]
        ):
            out.append(
                {
                    "t": t,
                    "status": "GAP",
                    "gap_minutes": expected
                    if found_bar is None
                    else found_bar["gap_minutes"] + expected - found_bar["minutes"],
                }
            )
            continue
        bar_out: dict[str, Any] = {"t": t, "status": "OK"}
        for side, cell in found_bar["sides"].items():
            bar_out[side] = {
                "count": cell[0],
                "base": _amount(cell[1]),
                "quote": _amount(cell[2]),
                "largest": cell[3],
            }
        out.append(bar_out)
    return {
        "label": LABEL,
        "evidence": False,
        "market": LIQUIDATION_MARKET,
        "symbol": symbol,
        "timeframe": timeframe,
        "completeness": COMPLETENESS,
        "completeness_note": (
            "Binance's @forceOrder stream pushes at most the latest liquidation per"
            " symbol per second: counts and sizes are a lower bound."
        ),
        "bars": out,
        "provenance": _provenance(days, "liquidations", LIQUIDATION_MARKET, symbol),
    }


def _check(market: str, symbol: str) -> None:
    if market not in MARKETS:
        raise error(404, "RECORDER_MARKET_UNKNOWN", f"Markets: {', '.join(MARKETS)}.")
    known = allowed()  # BTCUSDT, ETHUSDT and recorder-symbol-ticks.json (#516)
    if symbol not in known:
        raise error(404, "RECORDER_SYMBOL_UNKNOWN", f"Symbols: {', '.join(known)}.")


def _local_only(request: Request) -> None:
    settings = request.app.state.settings
    if settings.mode.value != "research" or settings.environment.value not in {
        "dev",
        "test",
    }:
        raise error(
            403,
            "RECORDER_LOCAL_RESEARCH_REQUIRED",
            "Recorded order flow is served in local research mode only.",
        )


def create_recorder_router() -> APIRouter:
    router = APIRouter(prefix="/api/research/recorder", tags=["recorder"])
    headers = {"Cache-Control": "no-store"}

    @router.get("/days")
    async def days(request: Request) -> JSONResponse:
        _local_only(request)
        root = recorder_root()
        listed = []
        if root.is_dir():
            for folder in sorted(
                p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")
            ):
                _, reason = read_verified_manifest(folder, folder.name)
                listed.append(
                    {"day": folder.name, "verified": reason is None, "reason": reason}
                )
        return JSONResponse(
            {"label": LABEL, "evidence": False, "days": listed}, headers=headers
        )

    @router.get("/{market}/{symbol}/footprint")
    async def footprint(
        request: Request,
        market: str,
        symbol: str,
        start: str = Query(..., max_length=40),
        end: str = Query(..., max_length=40),
        timeframe: str = Query(default="1m", max_length=4),
        row: str | None = Query(default=None, max_length=20),
    ) -> JSONResponse:
        _local_only(request)
        _check(market, symbol)
        if timeframe not in TIMEFRAMES:
            raise error(
                422,
                "RECORDER_TIMEFRAME_UNSUPPORTED",
                f"Timeframes: {', '.join(TIMEFRAMES)}.",
            )
        content = footprint_view(
            recorder_root(),
            market,
            symbol,
            timeframe,
            row,
            _parse_time(start, "start"),
            _parse_time(end, "end"),
        )
        return JSONResponse(content, headers=headers)

    @router.get("/usdm/{symbol}/liquidations")
    async def liquidations(
        request: Request,
        symbol: str,
        start: str = Query(..., max_length=40),
        end: str = Query(..., max_length=40),
        timeframe: str = Query(default="1m", max_length=4),
    ) -> JSONResponse:
        _local_only(request)
        _check(LIQUIDATION_MARKET, symbol)
        if timeframe not in TIMEFRAMES:
            raise error(
                422,
                "RECORDER_TIMEFRAME_UNSUPPORTED",
                f"Timeframes: {', '.join(TIMEFRAMES)}.",
            )
        content = liquidations_view(
            recorder_root(),
            symbol,
            timeframe,
            _parse_time(start, "start"),
            _parse_time(end, "end"),
        )
        return JSONResponse(content, headers=headers)

    @router.get("/{market}/{symbol}/book")
    async def book(
        request: Request,
        market: str,
        symbol: str,
        start: str = Query(..., max_length=40),
        end: str = Query(..., max_length=40),
        row: str | None = Query(default=None, max_length=20),
        every: int = Query(default=5, ge=5, le=86_400),
    ) -> JSONResponse:
        _local_only(request)
        _check(market, symbol)
        content = book_view(
            recorder_root(),
            market,
            symbol,
            row,
            _parse_time(start, "start"),
            _parse_time(end, "end"),
            every,
        )
        return JSONResponse(content, headers=headers)

    return router
