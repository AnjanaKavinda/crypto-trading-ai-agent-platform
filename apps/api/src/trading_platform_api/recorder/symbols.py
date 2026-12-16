"""Recorder symbols, their tick sizes and summary rows (item (d), #516).

The recorder records ``RECORDER_SYMBOLS`` on the USDⓈ-M perpetual market and
``RECORDER_SPOT_SYMBOLS`` on Spot (both default ``BTCUSDT,ETHUSDT``, today's
behaviour). ``RECORDER_SPOT_SYMBOLS=none`` records no Spot at all
(``owner-answer:orderflow-hybrid-r1`` 1d: USD-M only); an empty value keeps
the default. A symbol other than BTCUSDT and ETHUSDT needs an entry in the
committed, sourced ``data/recorder-symbol-ticks.json`` (owner decision A on
#516); without one the recorder, the summaries and the API refuse it.

Rows (``owner-answer:orderflow-a-build-rows`` item 3):

- BTCUSDT and ETHUSDT keep their rows: footprint 1 / 0.1 USDT, book 5 / 0.5.
- Every other symbol (the Track A coins and XAUUSDT): per UTC day, the
  footprint row is the largest 1, 2 or 5 x 10^k that is <= 0.02 % of the
  **previous day's close** from the recorder's own data (the same rule as the
  Track A reducer), and the book row is 5 x the footprint row. The summaries
  compute them per day and record them in the day's manifest
  (:func:`day_rows`); with no previous close the symbol's day is GAP, never
  given a guessed row.
- The ticks file keeps each symbol's exchange ``tickSize`` for reference
  only; it no longer holds rows for those symbols.

The allow-list everywhere (API, pull, Docker gate) is BTCUSDT, ETHUSDT and
the symbols in that file; nothing else is ever accepted.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any

TICKS_PATH = Path(__file__).with_name("data") / "recorder-symbol-ticks.json"
SYMBOLS_ENV = "RECORDER_SYMBOLS"
SPOT_SYMBOLS_ENV = "RECORDER_SPOT_SYMBOLS"
DEFAULT = ("BTCUSDT", "ETHUSDT")
NONE = "none"  # RECORDER_SPOT_SYMBOLS: record no Spot (USD-M only)
SYMBOL = re.compile(r"^[A-Z0-9]{2,15}USDT$")
ROW_FRACTION = Decimal("0.0002")  # 0.02 % of the reference close
BOOK_MULTIPLE = 5
FIXED_ROWS = {  # unchanged since #699
    "BTCUSDT": (Decimal("1"), Decimal("5")),
    "ETHUSDT": (Decimal("0.1"), Decimal("0.5")),
}


class SymbolError(ValueError):
    """A configured symbol is unknown or the ticks file is invalid: refuse."""


@dataclass(frozen=True)
class Rows:
    footprint: Decimal
    book: Decimal


def decimal_row(previous_close: Decimal) -> Decimal:
    """The largest 1, 2 or 5 x 10^k that is <= 0.02 % of the previous close."""
    if not previous_close.is_finite() or previous_close <= 0:
        raise SymbolError("the previous close must be positive")
    limit = previous_close * ROW_FRACTION
    exponent = limit.adjusted()
    best = Decimal(0)
    for k in (exponent - 1, exponent):
        for mantissa in (1, 2, 5):
            value = Decimal(mantissa).scaleb(k)
            if best < value <= limit:
                best = value
    return best


def day_rows(symbol: str, previous_close: Decimal | None) -> Rows | None:
    """A day's rows: fixed for BTCUSDT/ETHUSDT, else from the previous close
    (None when there is none: that symbol's day is GAP)."""
    if symbol in FIXED_ROWS:
        return Rows(*FIXED_ROWS[symbol])
    if previous_close is None:
        return None
    footprint = decimal_row(previous_close)
    return Rows(footprint, footprint * BOOK_MULTIPLE)


def _decimal(value: Any, name: str) -> Decimal:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise SymbolError(f"{name} is not a number") from None
    if not number.is_finite() or number <= 0:
        raise SymbolError(f"{name} must be positive")
    return number


def parse_ticks(document: Any) -> dict[str, Decimal]:
    """Validated tick sizes per symbol from the ticks document (fail closed).

    BTCUSDT/ETHUSDT entries may repeat their fixed rows; any other symbol's
    entry holds no rows (they are per day, :func:`day_rows`)."""
    if not isinstance(document, dict) or not isinstance(document.get("symbols"), dict):
        raise SymbolError("not a recorder symbol-ticks file")
    ticks: dict[str, Decimal] = {}
    for symbol, entry in document["symbols"].items():
        if not SYMBOL.fullmatch(str(symbol)) or not isinstance(entry, dict):
            raise SymbolError(f"invalid entry {symbol!r}")
        tick = _decimal(entry.get("tick_size"), f"{symbol} tick_size")
        rows = {k: entry[k] for k in ("footprint_row", "book_row") if k in entry}
        if symbol in FIXED_ROWS:
            if (
                rows
                and (
                    _decimal(rows.get("footprint_row"), f"{symbol} footprint_row"),
                    _decimal(rows.get("book_row"), f"{symbol} book_row"),
                )
                != FIXED_ROWS[symbol]
            ):
                raise SymbolError(f"{symbol} rows are fixed at {FIXED_ROWS[symbol]}")
        elif rows:
            raise SymbolError(
                f"{symbol}: rows are per day from the previous close; the ticks "
                "file holds the tick size only"
            )
        ticks[str(symbol)] = tick
    return ticks


@lru_cache(maxsize=4)
def _load(path: str, stamp: float) -> dict[str, Decimal]:
    try:
        document = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise SymbolError(f"{Path(path).name} unreadable ({exc})") from None
    return parse_ticks(document)


def known_ticks(path: Path | None = None) -> dict[str, Decimal]:
    """The tick sizes in the ticks file (reference only)."""
    path = path or TICKS_PATH
    return dict(_load(str(path), path.stat().st_mtime)) if path.exists() else {}


def allowed(path: Path | None = None) -> tuple[str, ...]:
    """BTCUSDT and ETHUSDT plus every symbol in the ticks file."""
    return tuple(sorted({*DEFAULT, *known_ticks(path)}))


def _parse(
    raw: str | None, name: str, known: Collection[str], *, allow_none: bool = False
) -> tuple[str, ...]:
    if raw is None or not raw.strip():
        return DEFAULT
    if raw.strip().lower() == NONE:
        if not allow_none:
            raise SymbolError(f"{name} cannot be {NONE}; USD-M must record a symbol")
        return ()
    chosen = tuple(
        dict.fromkeys(s.strip().upper() for s in raw.split(",") if s.strip())
    )
    for symbol in chosen:
        if not SYMBOL.fullmatch(symbol):
            raise SymbolError(f"{name}: {symbol!r} is not a USDT symbol")
        if symbol not in known:
            raise SymbolError(
                f"{name}: {symbol} has no entry in recorder-symbol-ticks.json; "
                "run the ticks command and commit its file first"
            )
    if not chosen:
        raise SymbolError(f"{name} is empty")
    return chosen


def configured(
    environ: Mapping[str, str] | None = None,
    *,
    symbols: str | None = None,
    spot_symbols: str | None = None,
    path: Path | None = None,
) -> dict[str, tuple[str, ...]]:
    """The recorded symbols per market: arguments, then the environment. Spot
    is ``()`` when set to ``none``."""
    env = os.environ if environ is None else environ
    known = allowed(path)
    return {
        "spot": _parse(
            spot_symbols or env.get(SPOT_SYMBOLS_ENV),
            SPOT_SYMBOLS_ENV,
            known,
            allow_none=True,
        ),
        "usdm": _parse(symbols or env.get(SYMBOLS_ENV), SYMBOLS_ENV, known),
    }
