"""Recorder symbols, their tick sizes and summary rows (item (d), #516).

The recorder records ``RECORDER_SYMBOLS`` on the USDⓈ-M perpetual market and
``RECORDER_SPOT_SYMBOLS`` on Spot (both default ``BTCUSDT,ETHUSDT``, today's
behaviour). A symbol other than BTCUSDT and ETHUSDT needs an entry in the
committed, sourced ``data/recorder-symbol-ticks.json`` (owner decision A on
#516); without one the recorder, the summaries and the API refuse it.

Rows (``claude-correction:orderflow-a-rows``):

- BTCUSDT and ETHUSDT keep their rows: footprint 1 / 0.1 USDT, book 5 / 0.5.
- Every other symbol: the footprint row is the **largest** multiple of the
  perpetual's ``tickSize`` that is <= 0.02 % of a reference close (Track A
  coins: the lowest daily close 2021-01-01..2023-12-31; XAUUSDT: the lowest
  daily close since listing in the validated xau-forward files), and the
  book row is 5 x the footprint row. The ``ticks`` command computes them;
  the file records the reference close with its date, the klines file's
  sha256 and the computed-on date, and the exchangeInfo response's sha256.
  When no multiple fits (the tick is wider than 0.02 % of the close) the
  symbol is refused, never given a guessed row.

The allow-list everywhere (API, pull, Docker gate) is BTCUSDT, ETHUSDT and
the symbols in that file; nothing else is ever accepted.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any

TICKS_PATH = Path(__file__).with_name("data") / "recorder-symbol-ticks.json"
SYMBOLS_ENV = "RECORDER_SYMBOLS"
SPOT_SYMBOLS_ENV = "RECORDER_SPOT_SYMBOLS"
DEFAULT = ("BTCUSDT", "ETHUSDT")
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


def footprint_row(tick: Decimal, reference_close: Decimal) -> Decimal:
    """The largest multiple of ``tick`` that is <= 0.02 % of the close."""
    if tick <= 0 or reference_close <= 0:
        raise SymbolError("tickSize and the reference close must be positive")
    multiple = (reference_close * ROW_FRACTION) // tick
    if multiple < 1:
        raise SymbolError(
            f"NO_ROW_WITHIN_0.02%: tick {tick} is wider than 0.02% of the "
            f"reference close {reference_close}"
        )
    return multiple * tick


def _decimal(value: Any, name: str) -> Decimal:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise SymbolError(f"{name} is not a number") from None
    if not number.is_finite() or number <= 0:
        raise SymbolError(f"{name} must be positive")
    return number


def parse_ticks(document: Any) -> dict[str, Rows]:
    """Validated rows per symbol from the ticks document (fail closed)."""
    if not isinstance(document, dict) or not isinstance(document.get("symbols"), dict):
        raise SymbolError("not a recorder symbol-ticks file")
    rows: dict[str, Rows] = {}
    for symbol, entry in document["symbols"].items():
        if not SYMBOL.fullmatch(str(symbol)) or not isinstance(entry, dict):
            raise SymbolError(f"invalid entry {symbol!r}")
        tick = _decimal(entry.get("tick_size"), f"{symbol} tick_size")
        footprint = _decimal(entry.get("footprint_row"), f"{symbol} footprint_row")
        book = _decimal(entry.get("book_row"), f"{symbol} book_row")
        if symbol in FIXED_ROWS:
            if (footprint, book) != FIXED_ROWS[symbol]:
                raise SymbolError(f"{symbol} rows are fixed at {FIXED_ROWS[symbol]}")
        else:
            reference = entry.get("reference") or {}
            close = _decimal(reference.get("close"), f"{symbol} reference close")
            if footprint != footprint_row(tick, close):
                raise SymbolError(f"{symbol} footprint_row does not follow the rule")
            if book != footprint * BOOK_MULTIPLE:
                raise SymbolError(f"{symbol} book_row must be 5 x footprint_row")
            for key in ("date", "klines_sha256"):
                if not reference.get(key):
                    raise SymbolError(f"{symbol} reference has no {key}")
        rows[str(symbol)] = Rows(footprint, book)
    return rows


@lru_cache(maxsize=4)
def _load(path: str, stamp: float) -> dict[str, Rows]:
    try:
        document = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise SymbolError(f"{Path(path).name} unreadable ({exc})") from None
    return parse_ticks(document)


def known_rows(path: Path | None = None) -> dict[str, Rows]:
    """BTCUSDT and ETHUSDT plus every symbol in the ticks file."""
    path = path or TICKS_PATH
    rows = {s: Rows(*FIXED_ROWS[s]) for s in DEFAULT}
    if path.exists():
        rows.update(_load(str(path), path.stat().st_mtime))
    return rows


def allowed(path: Path | None = None) -> tuple[str, ...]:
    return tuple(sorted(known_rows(path)))


def _parse(raw: str | None, name: str, known: Mapping[str, Rows]) -> tuple[str, ...]:
    if raw is None or not raw.strip():
        return DEFAULT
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
    """The recorded symbols per market: arguments, then the environment."""
    env = os.environ if environ is None else environ
    known = known_rows(path)
    return {
        "spot": _parse(
            spot_symbols or env.get(SPOT_SYMBOLS_ENV), SPOT_SYMBOLS_ENV, known
        ),
        "usdm": _parse(symbols or env.get(SYMBOLS_ENV), SYMBOLS_ENV, known),
    }


def rows_for(symbol: str, path: Path | None = None) -> Rows:
    rows = known_rows(path)
    if symbol not in rows:
        raise SymbolError(f"{symbol} has no entry in recorder-symbol-ticks.json")
    return rows[symbol]
