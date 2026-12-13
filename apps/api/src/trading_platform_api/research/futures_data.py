"""Owner-approved E11a public USD-M research files; no trading authority."""

from __future__ import annotations

import csv
import io
import time
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api.research.candles import (
    CSV_HEADER,
    CSV_HEADER_TAKER,
    CandleDataError,
    taker_quote_ok,
)
from trading_platform_api.research.fetch import fetch_klines
from trading_platform_api.timeframes import (
    SPOT_TIMEFRAME_SECONDS,
    SPOT_TIMEFRAMES,
    anchor_seconds,
)

SYMBOLS = ("BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT")
# EX5 (#623, claude-correction:ex5-intraday): the eight research coins'
# USD-M perpetuals. Research data only, fetched from their listing without a
# Spot leg (their Spot candles come through the EX1 snapshot path). Not
# carry-study symbols.
RESEARCH_PERP_SYMBOLS = (
    "DOGEUSDT",
    "ADAUSDT",
    "AVAXUSDT",
    "LINKUSDT",
    "LTCUSDT",
    "DOTUSDT",
    "TRXUSDT",
    "BCHUSDT",
)
# EX2 (#609): the gold perpetual. Research data only; it has no Binance Spot
# market, so it is fetched without a Spot leg, from its listing, with the
# funding interval Binance reports (never assumed). Not a carry-study symbol.
GOLD_SYMBOLS = ("XAUUSDT",)
DATA_SYMBOLS = SYMBOLS + RESEARCH_PERP_SYMBOLS + GOLD_SYMBOLS
# Symbols fetched from their Binance listing (first candle recorded, no Spot leg).
LISTED_SYMBOLS = RESEARCH_PERP_SYMBOLS + GOLD_SYMBOLS
# owner-answer:EX5-funding-default (#516): a research perpetual that
# /fapi/v1/fundingInfo does not list is validated on Binance's documented
# default 8h, and the file says so. The gold perpetual keeps the strict EX2
# rule (fail closed when not reported).
DEFAULT_FUNDING_SOURCE = "binance-default-unlisted"
# EX5: every fixed TF1 kline interval, for perpetual, premium and mark candles.
FUTURES_INTERVALS = SPOT_TIMEFRAMES
# Explicit per-symbol allowlist of accepted Binance ``contractType`` values
# (claude-correction:ex2-tradfi-fix, #516). Binance lists XAUUSDT as a
# ``TRADIFI_PERPETUAL``; every other symbol must be a plain ``PERPETUAL``.
DEFAULT_CONTRACT_TYPES = ("PERPETUAL",)
ACCEPTED_CONTRACT_TYPES: dict[str, tuple[str, ...]] = {
    "XAUUSDT": ("PERPETUAL", "TRADIFI_PERPETUAL"),
}
BASE_URL = "https://fapi.binance.com"
HOUR_MS = 3_600_000
FUNDING_MS = 8 * HOUR_MS
MAX_ROWS = 200_000
# Binance stamps some historical settlements a few milliseconds after the 8h
# boundary. A settlement within this tolerance is placed on its boundary and
# counted in the file's provenance; anything further off still fails closed.
FUNDING_SNAP_TOLERANCE_MS = 1_000
# Amendment 3: the longest run of missing 1h candles accepted as a trading halt.
MAX_HALT_HOURS = 3
# owner-answer:xauusdt-funding-gap (#516, #629): for these symbols only, a
# regular funding settlement missing from Binance's history is accepted as an
# exchange event with no funding paid or received at that time (nothing is
# interpolated). Fail closed above MAX_MISSING_SETTLEMENTS in the whole range,
# or on 2 or more missing in a row.
MISSING_SETTLEMENT_SYMBOLS = ("XAUUSDT",)
MAX_MISSING_SETTLEMENTS = 3
MAX_MISSING_IN_A_ROW = 1


def interval_ms(interval: str) -> int:
    if interval not in SPOT_TIMEFRAME_SECONDS:
        raise CandleDataError(f"Unsupported Futures research interval {interval}.")
    return SPOT_TIMEFRAME_SECONDS[interval] * 1000


def first_open_ms(interval: str, at_ms: int) -> int:
    """The first candle open at or after ``at_ms`` on Binance's grid."""
    step = interval_ms(interval)
    anchor = anchor_seconds(interval) * 1000
    return at_ms + (anchor - at_ms) % step


def max_halt_candles(interval: str) -> int:
    """Amendment 3 accepts a halt of at most 3 hours, in candles of ``interval``."""
    return MAX_HALT_HOURS * HOUR_MS // interval_ms(interval)


def _stamp(milliseconds: int) -> str:
    return datetime.fromtimestamp(milliseconds / 1000, UTC).isoformat()


def _fail(symbol: str, at: int, reason: str) -> None:
    raise CandleDataError(f"{symbol} {_stamp(at)}: {reason}")


def _number(value: str) -> Decimal:
    if any(char.isspace() for char in value) or "," in value:
        raise ValueError("invalid numeric CSV field")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("invalid decimal") from exc
    if not number.is_finite():
        raise ValueError("non-finite decimal")
    return number


class RowValidator:
    """``validate_rows`` one row at a time, so a long range is never held whole.

    Feeding the rows of a range in order (``add``) and then calling ``finish``
    gives exactly the result of ``validate_rows`` on the same rows; the IF1
    chunked fetch relies on this so chunk edges need no separate rule.
    """

    def __init__(
        self,
        *,
        symbol: str,
        dataset: str,
        start_ms: int,
        end_ms: int,
        funding_ms: int = FUNDING_MS,
        interval: str = "1h",
    ) -> None:
        self.symbol = symbol
        self.dataset = dataset
        self.end_ms = end_ms
        self.funding_ms = funding_ms
        self.candle_ms = interval_ms(interval)
        self.halt_limit = max_halt_candles(interval)
        self.step = funding_ms if dataset == "funding" else self.candle_ms
        self.expected = (
            start_ms + (-start_ms) % self.step
            if dataset == "funding"
            else first_open_ms(interval, start_ms)
        )
        self.events: list[str] = []
        self.previous = -1
        self.last_short = False
        self.missing = 0
        self.count = 0
        # 7 columns, or 9 with taker-buy volume (perpetual and Spot klines);
        # the first row fixes the width for the whole range.
        self.width: int | None = None

    def add(self, row: list[str]) -> None:
        symbol, dataset, end_ms = self.symbol, self.dataset, self.end_ms
        funding_ms, candle_ms = self.funding_ms, self.candle_ms
        expected = self.expected
        self.count += 1
        try:
            at = int(row[0])
        except (ValueError, IndexError) as exc:
            raise CandleDataError(
                f"{symbol} {_stamp(expected)}: invalid timestamp"
            ) from exc
        if (
            dataset == "funding"
            and at != expected
            and at % HOUR_MS == 0
            and max(self.previous, expected - funding_ms) < at < min(expected, end_ms)
        ):
            try:
                if len(row) != 2:
                    raise ValueError("invalid funding row")
                _number(row[1])
            except (ValueError, InvalidOperation) as exc:
                _fail(symbol, at, str(exc))
            self.events.append(f"{symbol} extra funding settlement {_stamp(at)}")
            self.previous = at
            return
        if (
            dataset == "funding"
            and symbol in MISSING_SETTLEMENT_SYMBOLS
            and expected < at < end_ms
            and (at - expected) % funding_ms == 0
        ):
            run = (at - expected) // funding_ms
            if run > MAX_MISSING_IN_A_ROW:
                _fail(
                    symbol,
                    expected,
                    f"{run} regular funding settlements missing in a row",
                )
            self.missing += run
            if self.missing > MAX_MISSING_SETTLEMENTS:
                _fail(
                    symbol,
                    expected,
                    f"more than {MAX_MISSING_SETTLEMENTS} regular funding"
                    " settlements missing",
                )
            self.events += [
                f"{symbol} missing funding settlement"
                f" {_stamp(expected + k * funding_ms)}: none published by Binance;"
                " no funding paid or received"
                for k in range(run)
            ]
            expected = at
        if (
            dataset != "funding"
            and self.previous >= 0  # a halt needs a candle before it
            and expected < at < end_ms
            and (at - expected) % candle_ms == 0
            and (at - expected) // candle_ms <= self.halt_limit
        ):
            self.events.append(
                f"{symbol} {dataset} trading halt: {(at - expected) // candle_ms}"
                f" missing candle(s) from {_stamp(expected)}"
            )
            expected = at
        if at != expected or at >= end_ms:
            _fail(
                symbol,
                expected,
                "missing, duplicate, off-grid or unexpected observation"
                f" (got {_stamp(at)})",
            )
        try:
            if dataset == "funding":
                if len(row) != 2:
                    raise ValueError("invalid funding row")
                _number(row[1])
            else:
                allowed = (7, 9) if dataset in ("klines", "spot") else (7,)
                if len(row) not in allowed or (
                    self.width is not None and len(row) != self.width
                ):
                    raise ValueError("invalid candle row")
                self.width = len(row)
                if len(row) == 9:
                    taker_base, taker_quote = _number(row[7]), _number(row[8])
                    if (
                        taker_base < 0
                        or taker_quote < 0
                        or taker_base > _number(row[5])
                    ):
                        raise ValueError("invalid taker-buy volume")
                close_ms = int(row[6])
                self.last_short = at <= close_ms < at + candle_ms - 1
                if self.last_short:
                    self.events.append(
                        f"{symbol} {dataset} candle {_stamp(at)} closed early"
                        f" at {_stamp(close_ms)}"
                    )
                elif close_ms != at + candle_ms - 1:
                    raise ValueError("close_time mismatch")
                if at + candle_ms > end_ms:
                    raise ValueError("unclosed candle")
                opening, high, low, close, volume = map(_number, row[1:6])
                if (
                    low > min(opening, close)
                    or high < max(opening, close)
                    or low > high
                ):
                    raise ValueError("inconsistent OHLC")
                if volume < 0 or (
                    dataset != "premium" and min(opening, high, low, close) <= 0
                ):
                    raise ValueError("invalid price or volume")
        except (ValueError, InvalidOperation) as exc:
            _fail(symbol, at, str(exc))
        self.previous = at
        self.expected = expected + self.step

    def finish(self) -> list[str]:
        if self.last_short:
            _fail(
                self.symbol,
                self.previous,
                "early-closed final candle has no on-time successor",
            )
        if self.expected < self.end_ms or not self.count:
            # Funding only needs settlements strictly before the closed-hour boundary.
            _fail(self.symbol, self.expected, "missing observation")
        return self.events


def validate_rows(
    rows: Iterable[list[str]],
    *,
    symbol: str,
    dataset: str,
    start_ms: int,
    end_ms: int,
    funding_ms: int = FUNDING_MS,
    interval: str = "1h",
) -> list[str]:
    """Require the entire requested half-open grid; never repair provider data.

    E11b Amendment 2: an exchange-shortened 1h candle followed by a later
    candle, and an extra funding settlement on an exact hour strictly between
    two regular settlements, are accepted unchanged and returned as events.
    Amendment 3: a run of at most ``MAX_HALT_HOURS`` missing 1h candles is
    accepted as a trading halt (the cross-market rule is checked by callers).
    XAUUSDT funding-gap rule: a missing regular settlement followed by a later
    one on the grid is an event (no funding at that time), within the limits
    above. A settlement missing at the end of the range still fails closed.
    """
    validator = RowValidator(
        symbol=symbol,
        dataset=dataset,
        start_ms=start_ms,
        end_ms=end_ms,
        funding_ms=funding_ms,
        interval=interval,
    )
    for row in rows:
        validator.add(row)
    return validator.finish()


def missing_hours(
    rows: Iterable[list[str]] | set[int], start_ms: int, end_ms: int
) -> set[int]:
    """Open times (ms) on the 1h grid in [start, end) with no candle row.

    ``rows`` may also be the set of open times already read.
    """
    present = rows if isinstance(rows, set) else {int(row[0]) for row in rows}
    first = start_ms + (-start_ms) % HOUR_MS
    return {at for at in range(first, end_ms, HOUR_MS) if at not in present}


def _times(rows: Iterable[list[str]]) -> set[int]:
    found = set()
    for row in rows:
        try:
            found.add(int(row[0]))
        except (ValueError, IndexError):
            continue  # unreadable rows already fail in validate_rows
    return found


def check_common_halts(
    symbol: str, rows: dict[str, list[list[str]]], start_ms: int, end_ms: int
) -> list[str]:
    """Amendments 3-4: the strategy trades only hours where Spot and perp both traded.

    A halt in either market (or both) of at most ``MAX_HALT_HOURS`` consecutive
    hours is accepted; the other market's candles there are skipped. Mark and
    premium candles may not be missing where both traded, and no funding
    settlement may fall inside a halt. Returns one event per skipped hour.
    """
    return check_common_halt_times(
        symbol, {name: _times(value) for name, value in rows.items()}, start_ms, end_ms
    )


def check_common_halt_times(
    symbol: str, times: dict[str, set[int]], start_ms: int, end_ms: int
) -> list[str]:
    """``check_common_halts`` on each dataset's set of open (settlement) times."""
    spot = missing_hours(times["spot"], start_ms, end_ms)
    perp = missing_hours(times["klines"], start_ms, end_ms)
    halted = spot | perp
    previous, run_start, length = -1, -1, 0
    for at in sorted(halted):
        if at == previous + HOUR_MS:
            length += 1
        else:
            run_start, length = at, 1
        if length > MAX_HALT_HOURS:
            _fail(symbol, run_start, "combined Spot/perpetual halt longer than 3 hours")
        previous = at
    for dataset in ("premium", "mark"):
        if dataset in times:
            gaps = missing_hours(times[dataset], start_ms, end_ms) - halted
            if gaps:
                _fail(
                    symbol,
                    min(gaps),
                    f"{dataset} candle missing where Spot and perpetual traded",
                )
    settled = times.get("funding", set())
    if settled & halted:
        # The simulator settles funding only on an hour where both legs traded.
        _fail(symbol, min(settled & halted), "funding settlement inside a trading halt")
    return [
        f"{symbol} {_stamp(at)} skipped: "
        + (
            "both markets halted"
            if at in spot and at in perp
            else "Spot halted"
            if at in spot
            else "perpetual halted"
        )
        for at in sorted(halted)
    ]


class RowScanner:
    """``scan_rows`` one row at a time (``add`` in order, then ``finish``)."""

    def __init__(
        self,
        *,
        symbol: str,
        dataset: str,
        start_ms: int,
        end_ms: int,
        funding_ms: int = FUNDING_MS,
        interval: str = "1h",
    ) -> None:
        self.symbol = symbol
        self.dataset = dataset
        self.start_ms = start_ms
        self.end_ms = end_ms
        self.funding_ms = funding_ms
        self.found: list[str] = []
        self.times: list[int] = []
        if dataset != "funding":
            self.step = interval_ms(interval)
            self.expected = first_open_ms(interval, start_ms)

    def add(self, row: list[str]) -> None:
        symbol, dataset, found = self.symbol, self.dataset, self.found
        if dataset == "funding":
            try:
                self.times.append(int(row[0]))
            except (ValueError, IndexError):
                found.append(f"{symbol} funding: unreadable row {row!r}")
            return
        step = self.step
        try:
            at, close = int(row[0]), int(row[6])
        except (ValueError, IndexError):
            found.append(f"{symbol} {dataset}: unreadable row {row[:1]!r}")
            return
        if at > self.expected:
            count = (at - self.expected) // step
            found.append(
                f"{symbol} {dataset}: gap of {count} candle(s) from"
                f" {_stamp(self.expected)}"
            )
        elif at < self.expected:
            found.append(f"{symbol} {dataset}: duplicate or out-of-order {_stamp(at)}")
        if close < at + step - 1:
            found.append(
                f"{symbol} {dataset}: candle {_stamp(at)} closed early at {_stamp(close)}"
            )
        elif close > at + step - 1:
            found.append(f"{symbol} {dataset}: candle {_stamp(at)} close_time too late")
        self.expected = max(self.expected, at + step)

    def finish(self) -> list[str]:
        symbol, found = self.symbol, self.found
        if self.dataset == "funding":
            funding_ms = self.funding_ms
            first = self.start_ms + (-self.start_ms) % funding_ms
            for at in sorted(
                set(range(first, self.end_ms, funding_ms)) - set(self.times)
            ):
                found.append(
                    f"{symbol} funding: missing regular settlement {_stamp(at)}"
                )
            for at in self.times:
                if at % funding_ms == 0:
                    continue
                kind = (
                    "extra settlement on the hour" if at % HOUR_MS == 0 else "off-grid"
                )
                found.append(f"{symbol} funding: {kind} {_stamp(at)}")
            return found
        if self.expected < self.end_ms:
            count = (self.end_ms - self.expected) // self.step
            found.append(
                f"{symbol} {self.dataset}: {count} missing candle(s) at the end"
                f" from {_stamp(self.expected)}"
            )
        return found


def scan_rows(
    rows: Iterable[list[str]],
    *,
    symbol: str,
    dataset: str,
    start_ms: int,
    end_ms: int,
    funding_ms: int = FUNDING_MS,
    interval: str = "1h",
) -> list[str]:
    """List every anomaly (never raises); used by ``--scan-only``."""
    scanner = RowScanner(
        symbol=symbol,
        dataset=dataset,
        start_ms=start_ms,
        end_ms=end_ms,
        funding_ms=funding_ms,
        interval=interval,
    )
    for row in rows:
        scanner.add(row)
    return scanner.finish()


def snap_row(row: list[str]) -> tuple[list[str], int]:
    """One settlement placed on its 8h (else 1h) boundary within the tolerance.

    Returns the row and the offset moved (0 when unchanged). Rows further off,
    or with an unreadable time, are left for validation to reject.
    """
    try:
        at = int(row[0])
    except (ValueError, IndexError):
        return row, 0
    boundary = (at + FUNDING_MS // 2) // FUNDING_MS * FUNDING_MS
    if abs(at - boundary) > FUNDING_SNAP_TOLERANCE_MS:
        # Amendment 2: an extra settlement may sit on an exact hour.
        boundary = (at + HOUR_MS // 2) // HOUR_MS * HOUR_MS
    offset = abs(at - boundary)
    if 0 < offset <= FUNDING_SNAP_TOLERANCE_MS:
        return [str(boundary), *row[1:]], offset
    return row, 0


def snap_funding(rows: list[list[str]]) -> tuple[list[list[str]], int, int]:
    """Place settlements within the tolerance on their 8h (else 1h) boundary.

    Returns the rows, how many were moved and the largest offset moved (ms).
    Rows further off, or with an unreadable time, are left for validation to reject.
    """
    snapped: list[list[str]] = []
    moved = worst = 0
    for row in rows:
        placed, offset = snap_row(row)
        snapped.append(placed)
        if offset:
            moved += 1
            worst = max(worst, offset)
    return snapped, moved, worst


def format_dataset(
    rows: list[list[str]],
    *,
    symbol: str,
    dataset: str,
    fetched_at: datetime,
    snapped: tuple[int, int] | None = None,
    funding_hours: int = 8,
    extra: dict[str, str] | None = None,
    interval: str = "1h",
) -> str:
    return dataset_document(
        "".join(",".join(row) + "\n" for row in rows),
        symbol=symbol,
        dataset=dataset,
        fetched_at=fetched_at,
        snapped=snapped,
        funding_hours=funding_hours,
        extra=extra,
        interval=interval,
    )


def dataset_document(
    body: str,
    *,
    symbol: str,
    dataset: str,
    fetched_at: datetime,
    snapped: tuple[int, int] | None = None,
    funding_hours: int = 8,
    extra: dict[str, str] | None = None,
    interval: str = "1h",
) -> str:
    """The file text for ``body`` (CSV data lines), hashed without extra copies."""
    first = body[: body.find("\n")] if "\n" in body else body
    header = (
        "funding_time_ms,funding_rate"
        if dataset == "funding"
        else ",".join(CSV_HEADER_TAKER if first.count(",") == 8 else CSV_HEADER)
    )
    interval = f"{funding_hours}h" if dataset == "funding" else interval
    source = {
        "funding": "fundingRate",
        "premium": "premiumIndexKlines",
        "klines": "klines",
        "mark": "markPriceKlines",
    }[dataset]
    provenance = (
        f"# source=binance-usdm-rest-{source} venue=BINANCE-USDM symbol={symbol} "
        f"dataset={dataset} interval={interval} fetched_at={fetched_at.isoformat()}"
        + (
            ""
            if snapped is None
            else f" grid_snapped_rows={snapped[0]} grid_snap_max_offset_ms={snapped[1]}"
        )
        + "".join(f" {key}={value}" for key, value in (extra or {}).items())
    )
    digest = sha256((provenance + "\n" + header + "\n").encode("utf-8"))
    digest.update(body.encode("utf-8"))
    return f"{provenance} content_sha256={digest.hexdigest()}\n{header}\n{body}"


def gold_listing(http: httpx.Client, symbol: str) -> tuple[int, int | None]:
    """(onboard time in ms, funding interval hours or None) as Binance reports.

    The listing must be a TRADING USDT-margined perpetual whose contract type
    is in ``ACCEPTED_CONTRACT_TYPES`` for the symbol. The interval comes
    from ``/fapi/v1/fundingInfo``; a symbol it does not list has no reported
    interval (None). The caller fails closed on None for the gold perpetual;
    for an EX5 research perpetual it records Binance's documented default 8h
    as ``binance-default-unlisted`` (owner-answer:EX5-funding-default).
    """
    response = http.get(f"{BASE_URL}/fapi/v1/exchangeInfo")
    response.raise_for_status()
    listed = [
        s for s in response.json().get("symbols", []) if s.get("symbol") == symbol
    ]
    if len(listed) != 1:
        raise CandleDataError(
            f"{symbol}: listed {len(listed)} times on Binance, need 1"
        )
    item = listed[0]
    accepted = ACCEPTED_CONTRACT_TYPES.get(symbol, DEFAULT_CONTRACT_TYPES)
    if (
        item.get("contractType") not in accepted
        or item.get("quoteAsset") != "USDT"
        or item.get("status") != "TRADING"
    ):
        raise CandleDataError(
            f"{symbol}: not a trading USDT perpetual on Binance (contractType "
            f"{item.get('contractType')!r}, accepted {', '.join(accepted)}; "
            f"quoteAsset {item.get('quoteAsset')!r}; status {item.get('status')!r})"
        )
    onboard = int(listed[0]["onboardDate"])
    response = http.get(f"{BASE_URL}/fapi/v1/fundingInfo")
    response.raise_for_status()
    hours = [
        int(item["fundingIntervalHours"])
        for item in response.json()
        if item.get("symbol") == symbol
    ]
    if len(hours) > 1 or (hours and hours[0] not in (1, 2, 4, 8)):
        raise CandleDataError(f"{symbol}: unexpected funding interval report")
    return onboard, (hours[0] if hours else None)


def fetch_chunks(start_ms: int, end_ms: int, candle_ms: int) -> list[tuple[int, int]]:
    """Consecutive [start, end) windows of at most ``MAX_ROWS`` candles each.

    IF1 (claude-correction:futures-fetch-memory): the row cap applies per
    chunk, so a long 15m range (about 208k candles from 2021) is fetched in
    validated pieces that meet exactly at their edges.
    """
    span = MAX_ROWS * candle_ms
    return [(at, min(at + span, end_ms)) for at in range(start_ms, end_ms, span)]


def document_lines(text: str, *, skip: int = 0) -> Iterator[str]:
    """The lines of ``text`` one at a time, after the first ``skip`` lines."""
    position = 0
    index = 0
    size = len(text)
    while position < size:
        newline = text.find("\n", position)
        stop = size if newline < 0 else newline
        if index >= skip:
            yield text[position:stop]
        index += 1
        position = stop + 1


def _funding_settlements(text: str, what: str) -> dict[int, str]:
    rows: dict[int, str] = {}
    for line in document_lines(text, skip=2):
        if not line:
            continue
        parts = line.split(",")
        try:
            if len(parts) != 2:
                raise ValueError(line)
            at = int(parts[0])
        except ValueError as exc:
            raise CandleDataError(f"{what}: unreadable funding row {line!r}") from exc
        rows[at] = parts[1]
    return rows


def keep_stored_funding(path: Path, document: str) -> bool:
    """#671: True when the stored funding file must be kept as it is.

    One funding file per symbol is shared by every kline interval, and a
    fetch's funding range ends at its interval's last closed candle, so a 1d
    fetch after a 1h fetch would rewrite it shorter. A new file is written
    only when it holds every stored settlement with the same rate; a stored
    file that holds every new settlement with the same rate is kept. Rows that
    disagree, or a new file that would drop stored settlements, fail closed
    (nothing is merged and nothing is written).
    """
    if not path.exists():
        return False
    stored = _funding_settlements(path.read_text(encoding="utf-8"), str(path))
    new = _funding_settlements(document, f"new {path.name}")
    for at in sorted(stored.keys() & new.keys()):
        if stored[at] != new[at]:
            raise CandleDataError(
                f"{path.name}: the stored funding rate at {_stamp(at)} is "
                f"{stored[at]}, the new fetch has {new[at]}; nothing written"
            )
    if new.keys() >= stored.keys():
        return False
    if stored.keys() >= new.keys():
        return True
    dropped = sorted(stored.keys() - new.keys())
    raise CandleDataError(
        f"{path.name}: the new fetch would drop {len(dropped)} stored funding "
        f"settlement(s) ({_stamp(dropped[0])} to {_stamp(dropped[-1])}), so it "
        "was refused: the funding file is shared by every interval in this "
        "folder. Use the same --start as the stored files (first settlement "
        f"{_stamp(min(stored))}), or a separate --data folder; nothing written"
    )


def fetch_futures_data(
    *,
    symbol: str,
    start: datetime,
    now: datetime | None = None,
    client: httpx.Client | None = None,
    pause_seconds: float = 0.7,
    include_mark: bool = False,
    scan: list[str] | None = None,
    interval: str = "1h",
    perp_only: bool = False,
    no_premium: bool = False,
) -> dict[str, str]:
    """Validate Spot + all three Futures datasets before the caller writes any file.

    ``interval`` (EX5) is the kline interval of the perpetual, premium-index and
    mark candles; funding is always the settlement history. The Spot leg (and
    the cross-market halt rule) belongs to the carry symbols at 1h only; at
    other intervals, and for listed research symbols, the perpetual is fetched
    alone. Only closed candles before fetch time are requested. The current candle is
    deliberately outside the request, rather than silently dropping bad rows.
    Premium-index OHLC can legitimately be negative or zero (it is a rate).
    With ``scan`` (a list), nothing fails: every anomaly and every validation
    failure is appended to it instead, and the caller writes nothing.
    ``perp_only`` (IF1, claude-correction:if1-perp-only-fetch on #516) drops
    the Spot leg and the cross-market halt rule for the carry symbols too:
    studies that read no Spot are not failed by Spot data. Every perpetual,
    premium, mark and funding check is unchanged.
    ``no_premium`` (F-VT, #679, ``owner-answer:F-VT-holdout-data``) skips the
    premium-index download and its checks; it is allowed only with
    ``perp_only``. Every written file then records ``premium=skipped`` in its
    provenance header. Every other perpetual-side check is unchanged.
    """
    if start.tzinfo is None or (now is not None and now.tzinfo is None):
        raise CandleDataError("Research fetch requires timezone-aware timestamps.")
    if no_premium and not perp_only:
        raise CandleDataError(
            "Skipping the premium index (no_premium) is allowed only with perp_only."
        )
    fetched = (now or datetime.now(UTC)).astimezone(UTC)
    start_ms = int(start.timestamp() * 1000)
    if interval not in FUTURES_INTERVALS:
        _fail(symbol, start_ms, f"unsupported Futures research interval {interval}")
    candle_ms = interval_ms(interval)
    # The open of the candle forming at fetch time: only earlier candles count.
    now_ms = int(fetched.timestamp()) * 1000
    end_ms = first_open_ms(interval, now_ms - candle_ms + 1)
    if (
        symbol not in DATA_SYMBOLS
        or start.microsecond
        or first_open_ms(interval, start_ms) != start_ms
        or start_ms >= end_ms
    ):
        _fail(
            symbol,
            start_ms,
            f"unsupported symbol or invalid {interval} research window",
        )
    owned = client is None
    http = client or httpx.Client(timeout=20.0)
    documents: dict[str, str] = {}
    listed = symbol in LISTED_SYMBOLS
    funding_hours = 8
    extra: dict[str, str] = {}
    if listed:
        try:
            onboard, reported = gold_listing(http, symbol)
        except CandleDataError:
            # The specific reason (e.g. the contract type) is kept, never masked.
            if owned:
                http.close()
            raise
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            if owned:
                http.close()
            raise CandleDataError(
                f"{symbol}: listing check failed: {type(exc).__name__}: {exc}"
            ) from exc
        source = "binance-fundingInfo"
        if reported is None and symbol in RESEARCH_PERP_SYMBOLS:
            # owner-answer:EX5-funding-default: Binance's documented default.
            reported, source = 8, DEFAULT_FUNDING_SOURCE
        if reported is None:
            if scan is None:
                if owned:
                    http.close()
                raise CandleDataError(
                    f"{symbol}: funding interval not reported by Binance fundingInfo"
                )
            scan.append(
                f"WOULD FAIL: {symbol} funding interval not reported by Binance "
                "fundingInfo; nothing assumed"
            )
            # Scan only (nothing is written): list settlement gaps on 8h.
            funding_hours = 8
        else:
            funding_hours = reported
        # The first available candle is the first full candle after the listing.
        start_ms = max(start_ms, first_open_ms(interval, onboard))
        if start_ms >= end_ms:
            _fail(symbol, start_ms, f"no closed {interval} candle since the listing")
        extra = {
            "listed_at": _stamp(onboard).replace("+00:00", "Z"),
            "first_candle": _stamp(start_ms).replace("+00:00", "Z"),
            "funding_interval_source": source,
        }
    funding_ms = funding_hours * HOUR_MS
    if no_premium:
        # Recorded in every file's provenance header (owner-answer:F-VT-holdout-data).
        extra = {**extra, "premium": "skipped"}

    carry_leg = not listed and interval == "1h" and not perp_only
    # Open (settlement) times per dataset, kept only for the 1h cross-market rule.
    times: dict[str, set[int]] = {}

    def stream(dataset: str) -> tuple[RowValidator, RowScanner | None]:
        validator = RowValidator(
            symbol=symbol,
            dataset=dataset,
            start_ms=start_ms,
            end_ms=end_ms,
            funding_ms=funding_ms,
            interval=interval,
        )
        scanner = (
            None
            if scan is None
            else RowScanner(
                symbol=symbol,
                dataset=dataset,
                start_ms=start_ms,
                end_ms=end_ms,
                funding_ms=funding_ms,
                interval=interval,
            )
        )
        return validator, scanner

    def finish(
        dataset: str,
        validator: RowValidator,
        scanner: RowScanner | None,
        failure: CandleDataError | None,
    ) -> None:
        if scan is None or scanner is None:
            validator.finish()
            return
        scan.extend(scanner.finish())
        if failure is None:
            try:
                validator.finish()
            except CandleDataError as exc:
                failure = exc
        if failure is not None:
            scan.append(f"WOULD FAIL: {failure}")

    try:
        endpoints = (
            (("klines", "klines"),)
            + (() if no_premium else (("premium", "premiumIndexKlines"),))
            + (("funding", "fundingRate"),)
            + ((("mark", "markPriceKlines"),) if include_mark else ())
        )
        for dataset, endpoint in endpoints:
            validator, scanner = stream(dataset)
            failure: CandleDataError | None = None
            body = io.StringIO()
            seen: set[int] = set()
            moved = worst = 0
            step = funding_ms if dataset == "funding" else candle_ms
            for chunk_start, chunk_end in fetch_chunks(start_ms, end_ms, candle_ms):
                # Each chunk is requested and capped on its own; the one validator
                # sees every row of the range in order, so a gap or overlap at a
                # chunk edge fails exactly as it would inside a chunk.
                cursor = chunk_start
                chunk_rows = 0
                while cursor < chunk_end:
                    params: dict[str, Any] = {
                        "symbol": symbol,
                        "startTime": cursor,
                        "endTime": chunk_end - 1,
                        "limit": 1000,
                    }
                    if dataset != "funding":
                        params["interval"] = interval
                    response = http.get(f"{BASE_URL}/fapi/v1/{endpoint}", params=params)
                    response.raise_for_status()
                    page = response.json()
                    if not isinstance(page, list) or len(page) > 1000:
                        _fail(symbol, cursor, "unexpected provider response")
                    if not page:
                        break
                    last = cursor
                    for item in page:
                        try:
                            if dataset == "funding":
                                if item["symbol"] != symbol:
                                    raise ValueError("funding symbol mismatch")
                                row = [
                                    str(item["fundingTime"]),
                                    str(item["fundingRate"]),
                                ]
                            else:
                                row = [str(item[i]) for i in (0, 1, 2, 3, 4, 5, 6)]
                                # Taker-buy base and quote volume (fields 9,
                                # 10), kept for perpetual klines (#516).
                                if dataset == "klines" and len(item) >= 11:
                                    taker_quote_ok(item)
                                    row += [str(item[9]), str(item[10])]
                            at = int(row[0])
                        except CandleDataError:
                            raise  # a specific provider-data refusal, kept as is
                        except (TypeError, KeyError, IndexError, ValueError) as exc:
                            raise CandleDataError(
                                f"{symbol} {_stamp(cursor)}: malformed provider row"
                            ) from exc
                        if at < cursor or at >= chunk_end:
                            _fail(
                                symbol, cursor, "out-of-window or unclosed observation"
                            )
                        chunk_rows += 1
                        if chunk_rows > MAX_ROWS:
                            _fail(symbol, at, "research dataset exceeds supported size")
                        last = at
                        if dataset == "funding":
                            row, offset = snap_row(row)
                            if offset:
                                moved += 1
                                worst = max(worst, offset)
                        if scanner is not None:
                            scanner.add(row)
                        if failure is None:
                            try:
                                validator.add(row)
                            except CandleDataError as exc:
                                if scan is None:
                                    raise
                                failure = exc
                        if carry_leg:
                            seen.add(int(row[0]))
                        body.write(",".join(row))
                        body.write("\n")
                    next_cursor = last + (1 if dataset == "funding" else step)
                    if next_cursor <= cursor:
                        _fail(symbol, cursor, "pagination did not advance")
                    cursor = next_cursor
                    if cursor < end_ms:
                        time.sleep(pause_seconds)
            finish(dataset, validator, scanner, failure)
            if carry_leg:
                times[dataset] = seen
            documents[dataset] = dataset_document(
                body.getvalue(),
                symbol=symbol,
                dataset=dataset,
                fetched_at=fetched,
                snapped=(moved, worst) if dataset == "funding" else None,
                funding_hours=funding_hours,
                extra=extra,
                interval=interval,
            )
            body.close()
        if not carry_leg:
            # No Spot leg here: listed research symbols get their Spot candles
            # through the EX1 snapshot path (gold has no Spot market), and the
            # carry Spot leg and common-halt rule are defined on 1h only.
            return documents
        try:
            spot = fetch_klines(
                symbol=symbol,
                timeframe="1h",
                start=start,
                now=datetime.fromtimestamp(end_ms / 1000, UTC),
                client=http,
                pause_seconds=pause_seconds,
                allow_exchange_short=True,
                max_gap_steps=MAX_HALT_HOURS,
                validate=scan is None,
            )
        except (TypeError, IndexError, KeyError, OverflowError, OSError) as exc:
            raise CandleDataError(
                f"{symbol} {_stamp(start_ms)}: malformed Spot provider response"
            ) from exc
        # Stream-parse the Spot document (futures-fetch-memory, #516): no
        # split/join copies of the whole text.
        validator, scanner = stream("spot")
        failure = None
        seen = set()
        for row in csv.reader(document_lines(spot, skip=2)):
            if scanner is not None:
                scanner.add(row)
            if failure is None:
                try:
                    validator.add(row)
                except CandleDataError as exc:
                    if scan is None:
                        raise
                    failure = exc
            try:
                seen.add(int(row[0]))
            except (ValueError, IndexError):
                pass  # the validator has already failed on it
        finish("spot", validator, scanner, failure)
        times["spot"] = seen
        try:
            skipped = check_common_halt_times(symbol, times, start_ms, end_ms)
            if scan is not None:
                scan.extend(skipped)
        except CandleDataError as exc:
            if scan is None:
                raise
            scan.append(f"WOULD FAIL: {exc}")
        # Each side has been checked against exactly the same full UTC hour grid.
        documents["spot"] = spot
    finally:
        if owned:
            http.close()
    return documents
