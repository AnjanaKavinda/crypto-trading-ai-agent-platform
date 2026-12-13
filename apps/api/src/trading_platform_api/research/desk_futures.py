"""Daily refresh of the desk's Futures research data (#675).

The desk reads ``<data>/um-futures`` (OF2). Fetched by hand, it is only as
fresh as the last manual fetch. The daily check now refreshes it once a day:
for each of the 14 research perpetuals, 1h, 4h and 1d perpetual, premium and
mark candles plus funding, through the existing validated fetch (perpetual
only, no Spot leg).

- **Start dates:** each interval is fetched from the first candle its stored
  file already starts at, so the desk's own start dates are kept and no new
  date is chosen. A symbol or interval with no stored file is not fetched.
- **Fail closed per symbol:** every interval of a symbol is fetched and
  checked before any of its files is written. A failure leaves that symbol's
  files unchanged; the other symbols still refresh.
- **No file shrinks:** a new candle file must start where the stored one does
  and end no earlier; the shared funding file keeps #671's rule.

Public data only; research evidence, no order path.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.futures_data import (
    DATA_SYMBOLS,
    _funding_settlements,
    keep_stored_funding,
)

DESK_FUTURES_INTERVALS = ("1h", "4h", "1d")
DESK_DATASETS = ("klines", "premium", "mark", "funding")


def _stamp(milliseconds: int) -> str:
    return (
        datetime.fromtimestamp(milliseconds / 1000, UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _first_last(lines: list[str], what: str) -> tuple[int, int]:
    """(first, last) row time in ms among a research file's data lines."""
    rows = [line.strip() for line in lines if line.strip()[:1].isdigit()]
    if not rows:
        raise CandleDataError(f"{what} has no data rows")
    return int(rows[0].split(",", 1)[0]), int(rows[-1].split(",", 1)[0])


def stored_range(path: Path) -> tuple[int, int]:
    """(first, last) row time of a stored file, reading only its two ends."""
    with path.open("rb") as handle:
        head = [handle.readline().decode("utf-8") for _ in range(3)]
        handle.seek(0, 2)
        size = handle.tell()
        handle.seek(max(0, size - 4096))
        tail = handle.read().decode("utf-8").splitlines()
    if size > 4096:
        tail = tail[1:]  # the first tail line may be cut
    return _first_last(head, path.name)[0], _first_last(tail, path.name)[1]


def _longer_funding(first: str, second: str) -> str:
    """Of two funding fetches of one run, the one holding the other's rows."""
    a = _funding_settlements(first, "funding fetch")
    b = _funding_settlements(second, "funding fetch")
    if any(a[at] != b[at] for at in a.keys() & b.keys()):
        raise CandleDataError("funding fetches of one run disagree; nothing written")
    if b.keys() >= a.keys():
        return second
    if a.keys() >= b.keys():
        return first
    raise CandleDataError(
        "funding fetches of one run cover different ranges (the stored files "
        "start at different dates); nothing written"
    )


def refresh_symbol(
    folder: Path,
    symbol: str,
    now: datetime,
    fetch: Callable[..., dict[str, str]],
) -> dict[str, Any]:
    """Fetch and check every interval, then write; raises with nothing written."""
    documents: dict[str, str] = {}
    for interval in DESK_FUTURES_INTERVALS:
        klines = folder / f"{symbol}_klines_{interval}.csv"
        if not klines.exists():
            raise CandleDataError(
                f"no stored {klines.name}; fetch it once by hand (the desk "
                "start date is taken from the stored file)"
            )
        fetched = fetch(
            symbol=symbol,
            start=datetime.fromtimestamp(stored_range(klines)[0] / 1000, UTC),
            now=now,
            include_mark=True,
            interval=interval,
            perp_only=True,
        )
        for dataset, document in fetched.items():
            if dataset not in DESK_DATASETS:
                continue
            stated = document.split(" interval=", 1)[1].split()[0]
            filename = f"{symbol}_{dataset}_{stated}.csv"
            if dataset == "funding" and filename in documents:
                # One funding file serves every interval.
                document = _longer_funding(documents[filename], document)
            documents[filename] = document
    kept: set[str] = set()
    for filename, document in documents.items():
        path = folder / filename
        if "_funding_" in filename:
            if keep_stored_funding(path, document):
                kept.add(filename)
            continue
        if path.exists():
            old_first, old_last = stored_range(path)
            new_first, new_last = _first_last(document.splitlines(), f"new {filename}")
            if new_first != old_first or new_last < old_last:
                raise CandleDataError(
                    f"{filename}: the new fetch covers {_stamp(new_first)} to "
                    f"{_stamp(new_last)}, the stored file {_stamp(old_first)} to "
                    f"{_stamp(old_last)}; nothing written (no file is shortened)"
                )
    # Staged, then committed as a unit (Codex #693): every new file is written
    # to a temporary name first; only when all are written are they renamed
    # over the stored files (each rename is atomic). A failed write (e.g. a
    # full disk) removes the temporary files and leaves every stored file as
    # it was.
    staged: list[tuple[Path, Path]] = []
    try:
        for filename, document in sorted(documents.items()):
            if filename in kept:
                continue
            temporary = folder / f".{filename}.refresh-tmp"
            staged.append((temporary, folder / filename))
            temporary.write_text(document, encoding="utf-8", newline="\n")
    except BaseException:
        for temporary, _ in staged:
            temporary.unlink(missing_ok=True)
        raise
    for temporary, target in staged:
        os.replace(temporary, target)
    funding = [name for name in sorted(documents) if "_funding_" in name]
    return {
        "symbol": symbol,
        "intervals": list(DESK_FUTURES_INTERVALS),
        "last_1h_candle_open": _stamp(
            stored_range(folder / f"{symbol}_klines_1h.csv")[1]
        ),
        "last_funding": _stamp(stored_range(folder / funding[0])[1])
        if funding
        else None,
        "written": sorted(set(documents) - kept),
        "kept": sorted(kept),
    }


def desk_futures_results(
    root: Path,
    now: datetime,
    fetch: Callable[..., dict[str, str]],
    symbols: tuple[str, ...] = DATA_SYMBOLS,
) -> list[tuple[str, bool, str, dict[str, Any] | None]]:
    """(name, ready, detail, evidence) per symbol for the daily check."""
    folder = root / "um-futures"
    if not folder.is_dir():
        return [
            (
                "desk Futures data",
                False,
                f"no desk Futures data folder at {folder}; run the manual "
                "um-futures fetch once first",
                None,
            )
        ]
    results: list[tuple[str, bool, str, dict[str, Any] | None]] = []
    for symbol in symbols:
        name = f"desk Futures data {symbol} (1h/4h/1d)"
        try:
            evidence = refresh_symbol(folder, symbol, now, fetch)
        except (
            httpx.HTTPError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            CandleDataError,
        ) as exc:
            results.append(
                (
                    name,
                    False,
                    f"not refreshed, files unchanged ({type(exc).__name__}: {exc})",
                    None,
                )
            )
            continue
        results.append(
            (
                name,
                True,
                f"refreshed; last 1h candle {evidence['last_1h_candle_open']}, "
                f"last funding {evidence['last_funding'] or 'none'}",
                evidence,
            )
        )
    return results
