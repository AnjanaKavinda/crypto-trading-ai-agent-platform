"""``python -m trading_platform_api.recorder ticks``: the sourced symbol-ticks file.

Reads Binance's public USDⓈ-M ``/fapi/v1/exchangeInfo`` (no key; or a saved
response with ``--exchange-info``), takes each symbol's ``PRICE_FILTER``
``tickSize`` and, for every symbol other than BTCUSDT and ETHUSDT, computes
the rows from the validated 1d klines (``claude-correction:orderflow-a-rows``):
footprint row = the largest multiple of tickSize <= 0.02 % of the lowest
daily close in the window, book row = 5 x footprint row. The window is
2021-01-01..2023-12-31 (Track A coins; a later listing starts at its first
candle) or, with ``--since-listing``, every row of the file (XAUUSDT, from
the xau-forward folder). The output records each reference close with its
date, the klines file's sha256, the response's sha256 and the computed-on
date, so the rows are reproducible and reviewed before they are committed.

All or nothing: a symbol missing from the response, without validated klines,
or with no multiple of its tick inside 0.02 % stops the command and nothing
is written. Research data only; nothing here trades.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.recorder.symbols import (
    BOOK_MULTIPLE,
    DEFAULT,
    FIXED_ROWS,
    SYMBOL,
    SymbolError,
    footprint_row,
    parse_ticks,
)

EXCHANGE_INFO_URL = "https://fapi.binance.com/fapi/v1/exchangeInfo"
WINDOW = ("2021-01-01", "2024-01-01")  # Track A sandbox, end exclusive
RULE = (
    "footprint row = largest multiple of tickSize <= 0.02% of the reference "
    "close; book row = 5 x footprint row (claude-correction:orderflow-a-rows)"
)


@dataclass(frozen=True)
class KlineSource:
    """Where a symbol's validated 1d perpetual klines are (the E11a loader)."""

    root: Path
    since_listing: bool = False


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _ms(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


def _day(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).date().isoformat()


def tick_sizes(text: str, symbols: list[str]) -> dict[str, Decimal]:
    document = json.loads(text)
    found: dict[str, Decimal] = {}
    for item in document.get("symbols") or []:
        name = str(item.get("symbol"))
        if name not in symbols:
            continue
        for rule in item.get("filters") or []:
            if rule.get("filterType") == "PRICE_FILTER":
                found[name] = Decimal(str(rule["tickSize"]))
    return found


def reference_close(symbol: str, source: KlineSource) -> dict[str, Any]:
    from trading_platform_api.futures_api import load_dataset

    loaded = load_dataset(source.root, symbol, "klines", "1d")
    rows = [
        r
        for r in loaded.rows
        if source.since_listing or _ms(WINDOW[0]) <= int(r[0]) < _ms(WINDOW[1])
    ]
    if not rows:
        raise SymbolError(f"{symbol}: no validated 1d close in the window")
    lowest = min(rows, key=lambda r: (Decimal(r[4]), int(r[0])))
    return {
        "close": _plain(Decimal(lowest[4])),
        "date": _day(int(lowest[0])),
        "interval": "1d",
        "market": "usdm",
        "window": {
            "first": _day(int(rows[0][0])),
            "last": _day(int(rows[-1][0])),
            "rule": "since listing"
            if source.since_listing
            else "2021-01-01..2023-12-31",
        },
        "klines_file": f"{symbol}_klines_1d.csv",
        "klines_sha256": loaded.sha256,
        "klines_fetched_at": loaded.fetched_at,
    }


def build_document(
    exchange_info: str,
    retrieved_at: datetime,
    sources: dict[str, KlineSource],
    computed_on: datetime,
) -> dict[str, Any]:
    """The ticks document for BTCUSDT, ETHUSDT and every symbol in ``sources``."""
    symbols = [*DEFAULT, *(s for s in sources if s not in DEFAULT)]
    problems = [s for s in symbols if not SYMBOL.fullmatch(s)]
    if problems:
        raise SymbolError(f"not USDT symbols: {', '.join(problems)}")
    ticks = tick_sizes(exchange_info, symbols)
    missing = [s for s in symbols if s not in ticks]
    if missing:
        raise SymbolError(f"not in exchangeInfo: {', '.join(missing)}")
    entries: dict[str, Any] = {}
    errors: list[str] = []
    for symbol in symbols:
        tick = ticks[symbol]
        if symbol in FIXED_ROWS:
            footprint, book = FIXED_ROWS[symbol]
            entries[symbol] = {
                "tick_size": _plain(tick),
                "footprint_row": _plain(footprint),
                "book_row": _plain(book),
                "rows": "fixed since #699 (unchanged)",
            }
            continue
        try:
            reference = reference_close(symbol, sources[symbol])
            footprint = footprint_row(tick, Decimal(reference["close"]))
        except (SymbolError, OSError, ValueError, ArithmeticError) as exc:
            errors.append(f"{symbol}: {exc}")
            continue
        entries[symbol] = {
            "tick_size": _plain(tick),
            "footprint_row": _plain(footprint),
            "book_row": _plain(footprint * BOOK_MULTIPLE),
            "reference": reference,
        }
    if errors:
        raise SymbolError("; ".join(errors))
    document = {
        "label": "recorder symbol ticks and rows (sourced; research data, not evidence)",
        "rule": RULE,
        "exchange_info": {
            "url": EXCHANGE_INFO_URL,
            "retrieved_at": retrieved_at.astimezone(UTC).isoformat(timespec="seconds"),
            "sha256": hashlib.sha256(exchange_info.encode("utf-8")).hexdigest(),
        },
        "computed_on": computed_on.astimezone(UTC).date().isoformat(),
        "symbols": entries,
    }
    parse_ticks(document)  # the recorder's own check, before anything is written
    return document


def fetch_exchange_info() -> str:
    import httpx

    response = httpx.get(EXCHANGE_INFO_URL, timeout=30.0)
    response.raise_for_status()
    return response.text


def write_document(document: dict[str, Any], out: Path) -> str:
    text = json.dumps(document, indent=2, sort_keys=True) + "\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
