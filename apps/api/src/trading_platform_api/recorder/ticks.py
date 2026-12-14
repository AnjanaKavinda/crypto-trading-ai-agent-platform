"""``python -m trading_platform_api.recorder ticks``: the sourced symbol-ticks file.

Reads Binance's public USDⓈ-M ``/fapi/v1/exchangeInfo`` (no key; or a saved
response with ``--exchange-info``) and records each symbol's ``PRICE_FILTER``
``tickSize`` with the response's sha256 and retrieval time. The file is the
recorder's allow-list; the tick sizes are kept **for reference only**
(``owner-answer:orderflow-a-build-rows`` item 3): rows for every symbol other
than BTCUSDT and ETHUSDT are computed per day from the previous day's close
(:func:`trading_platform_api.recorder.symbols.day_rows`), so no klines are
needed here.

All or nothing: a symbol missing from the response stops the command and
nothing is written. Research data only; nothing here trades.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.recorder.symbols import (
    DEFAULT,
    FIXED_ROWS,
    SYMBOL,
    SymbolError,
    parse_ticks,
)

EXCHANGE_INFO_URL = "https://fapi.binance.com/fapi/v1/exchangeInfo"
RULE = (
    "tick_size: exchange PRICE_FILTER, reference only. Rows: BTCUSDT/ETHUSDT "
    "fixed; every other symbol per UTC day, footprint = largest 1/2/5 x 10^k "
    "<= 0.02% of the previous day's close from the recorder's own data, book "
    "= 5 x footprint, recorded in each day's summary manifest "
    "(owner-answer:orderflow-a-build-rows)"
)


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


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


def build_document(
    exchange_info: str, retrieved_at: datetime, symbols: list[str]
) -> dict[str, Any]:
    """The ticks document for BTCUSDT, ETHUSDT and every symbol in ``symbols``."""
    chosen = [*DEFAULT, *dict.fromkeys(s for s in symbols if s not in DEFAULT)]
    problems = [s for s in chosen if not SYMBOL.fullmatch(s)]
    if problems:
        raise SymbolError(f"not USDT symbols: {', '.join(problems)}")
    ticks = tick_sizes(exchange_info, chosen)
    missing = [s for s in chosen if s not in ticks]
    if missing:
        raise SymbolError(f"not in exchangeInfo: {', '.join(missing)}")
    entries: dict[str, Any] = {}
    for symbol in chosen:
        entries[symbol] = {"tick_size": _plain(ticks[symbol])}
        if symbol in FIXED_ROWS:
            footprint, book = FIXED_ROWS[symbol]
            entries[symbol] |= {
                "footprint_row": _plain(footprint),
                "book_row": _plain(book),
                "rows": "fixed since #699 (unchanged)",
            }
        else:
            entries[symbol]["rows"] = "per day from the previous close"
    document = {
        "label": "recorder symbol ticks (sourced; reference only, not evidence)",
        "rule": RULE,
        "exchange_info": {
            "url": EXCHANGE_INFO_URL,
            "retrieved_at": retrieved_at.astimezone(UTC).isoformat(timespec="seconds"),
            "sha256": hashlib.sha256(exchange_info.encode("utf-8")).hexdigest(),
        },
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
