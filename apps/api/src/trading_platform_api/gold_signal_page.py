"""``page`` of the gold signals (S4) for the full signal page (#516, the approved
``signal-details-rules``): the averages of the newest daily close, the turning price,
costs, event risk, and the funding an open signal has paid so far.

Read only, from the files the daily check validates and stores (``xau_root``), by the
gold record's own rule (``STRATEGY``) and replay (``xau_forward.simulate``). A file that
cannot be read leaves its values out with a reason; the list itself is still served.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.practice_signals.document import iso, rounded
from trading_platform_api.research import signal_page_fields as fields
from trading_platform_api.research import xau_forward as gold
from trading_platform_api.research.candles import Candle
from trading_platform_api.research.event_calendar import calendar_or_none

DAY = timedelta(days=1)
_PROBLEMS = (OSError, ValueError, KeyError, IndexError, ArithmeticError)
# The last answer, for one state of the files, one day and the same open signals.
_CACHE: dict[tuple[Any, ...], tuple[dict[str, Any], dict[str, str | None]]] = {}


def funding_paid(
    candles: tuple[Candle, ...],
    marks: dict[datetime, gold.Mark],
    funding: dict[datetime, Decimal],
    closed_at: datetime,
) -> Decimal | None:
    """Percent of the money put in, minus = paid, for the buy signal of the candle that
    closed at ``closed_at``: the record's own replay with and without funding. None: it
    has no closed day yet, or the replay does not hold it to the last day."""
    at = next(
        (i for i, c in enumerate(candles) if c.open_time + DAY == closed_at), None
    )
    signals = gold.STRATEGY.signals(candles)
    if at is None or at + 1 >= len(candles) or not signals.enter_long[at]:
        return None
    results = []
    for settled in (funding, {}):
        run = gold.simulate(
            candles, start=at, marks=marks, funding=settled, margins=None
        )
        if len(run.trades) != 1 or run.trades[0].exit_reason != "END_OF_SEGMENT":
            return None
        results.append(run.trades[0].net_return)
    return (results[0] - results[1]) * 100


def _work_out(
    root: Path, now: datetime, open_since: tuple[str, ...]
) -> tuple[dict[str, Any], dict[str, str | None]]:
    from trading_platform_api.futures_api import load_dataset

    page: dict[str, Any] = {"problem": None, **fields.NO_AVERAGES}
    paid: dict[str, str | None] = {}
    try:
        candles = gold.candles_from(load_dataset(root, gold.XAU_SYMBOL, "klines", "1d"))
        candles = tuple(c for c in candles if c.open_time + DAY <= now)
        fast, slow = gold.STRATEGY.exit_rule_values(candles).values()
        if fast is None or slow is None:
            raise ValueError("too few candles")
    except _PROBLEMS:
        return page | {"problem": "Gold's daily candles cannot be read now."}, paid
    last = candles[-1]
    days = (gold.STRATEGY.fast_period, gold.STRATEGY.slow_period)
    page |= fields.averages(last.open_time + DAY, last.close, fast, slow, days)
    if last.open_time + 2 * DAY <= now:
        page["problem"] = "The newest daily close is not in yet."
    try:
        marks = gold.marks_from(load_dataset(root, gold.XAU_SYMBOL, "mark", "1h"))
        rates = gold.settlements_from(load_dataset(root, gold.XAU_SYMBOL, "funding"))
        for since in open_since:
            found = funding_paid(candles, marks, rates, datetime.fromisoformat(since))
            paid[since] = None if found is None else rounded(found)
    except _PROBLEMS:
        paid = {}
    return page, paid


def _files_key(root: Path) -> tuple[Any, ...]:
    files = sorted((root / "um-futures").glob(f"{gold.XAU_SYMBOL}_*"))
    return tuple((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in files)


def with_pages(items: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """The S4 items with ``page``. The averages are those of now, not of the signal."""
    from trading_platform_api.signal_engine_api import xau_root

    if not items:
        return items
    root, now = xau_root(), now.astimezone(UTC)
    is_open = {
        one["candle_close_time"]
        for one in items
        if one["outcome"] is None and one["side"] == "LONG"
    }
    if root is None:
        page: dict[str, Any] = {
            "problem": "Gold's daily candles are not configured.",
            **fields.NO_AVERAGES,
        }
        paid: dict[str, str | None] = {}
    else:
        since = tuple(sorted(is_open))
        try:
            key: tuple[Any, ...] = (str(root), _files_key(root), iso(now)[:10], since)
        except OSError:
            key = ()
        kept = _CACHE.get(key) if key else None
        if kept is None:
            kept = _work_out(root, now, since)
            if key:
                _CACHE.clear()
                _CACHE[key] = kept
        page, paid = kept
    more = {
        "costs": fields.costs_a_side(gold.FEE + gold.SLIPPAGE),
        "event_risk": fields.event_risk(calendar_or_none(), now),
    }

    def funding(one: dict[str, Any]) -> str | None:
        return paid.get(one["candle_close_time"]) if one["outcome"] is None else None

    return [
        one | {"page": page | more | {"funding_while_open_percent": funding(one)}}
        for one in items
    ]
