"""The first look at a daily close for VT-EMA and gold, some minutes after 00:00 UTC (#516).

The daily check works both out at 07:40 Colombo and its records count. This look does
the same sum earlier, by the same rules, from the record's own daily candles and the
newer closed ones that the chart refresh already keeps. It fetches, stores and changes
nothing. A candle that is missing, or not the same in both files, stops the look.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from trading_platform_api import futures_api
from trading_platform_api.practice_signals.document import number
from trading_platform_api.research import signal_page_fields as fields
from trading_platform_api.research import vt_paper_record as vt
from trading_platform_api.research import xau_forward as gold
from trading_platform_api.research.broad_data import DAY_MS
from trading_platform_api.research.event_calendar import calendar_or_none
from trading_platform_api.research.hand_record_desk import NotChecked, join

DAY = timedelta(days=1)
BACK = 7  # closes looked at again after the laptop was off


@dataclass(frozen=True)
class Look:
    coin: str
    side: str
    close: datetime
    page: Mapping[str, Any]


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def last_close(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def closes_since(now: datetime, since: datetime) -> list[datetime]:
    """The daily closes to look at, oldest first: only those after ``since``."""
    newest = last_close(now)
    found = [newest - k * DAY for k in reversed(range(BACK))]
    return [close for close in found if close >= since]


def _rows(
    stored: Path, root: Path, refreshed: Path, symbol: str, now: datetime
) -> list[Sequence[str]]:
    """The record's own 1d candles, then the newer closed ones, up to the last close."""
    old = futures_api.load_dataset(stored, symbol, "klines", "1d").rows
    place = futures_api.folder_for(
        futures_api.source(root, symbol, refreshed), symbol, "klines", "1d"
    )
    new = futures_api.load_dataset(place, symbol, "klines", "1d").rows
    end = _ms(last_close(now))
    ended = [
        [row for row in rows if int(row[0]) + DAY_MS <= end] for rows in (old, new)
    ]
    rows = join(ended[0], ended[1], DAY_MS, f"{symbol} 1d")
    if int(rows[-1][0]) + DAY_MS != end:
        raise NotChecked(f"{symbol}: the newest daily candle is not in yet.")
    return rows


def _risk(close: datetime) -> dict[str, Any]:
    return fields.event_risk(calendar_or_none(), close)


def vt_looks(root: Path, refreshed: Path, now: datetime, since: datetime) -> list[Look]:
    """Each close at which the rule's direction turned."""
    from trading_platform_api.vt_paper_record_api import _page

    wanted = [c for c in closes_since(now, since) if _ms(c) > vt.START_MS]
    found = []
    for coin in vt.SYMBOLS if wanted else ():
        rows = _rows(root / vt.FOLDER, root, refreshed, coin, now)
        closes = {int(row[0]): Decimal(row[4]) for row in rows}
        data = vt.CoinData(daily_closes=closes, klines=(), marks=(), funding={})
        for close in wanted:
            said = vt.direction_now(data, _ms(close), None)
            if said is None or said["status"] != "AVAILABLE":
                raise NotChecked(f"{coin}: {(said or {}).get('reason')}")
            if (
                said["applies_from"] != vt.iso(_ms(close))
                or said["direction"] == "flat"
            ):
                continue
            page = _page(coin, {coin: data}, None, close)
            if page["problem"] is not None:
                raise NotChecked(f"{coin}: {page['problem']}")
            page["event_risk"] = _risk(close)
            found.append(Look(coin, said["direction"], close, page))
    return found


def gold_looks(
    root: Path, refreshed: Path, now: datetime, since: datetime, stage: str
) -> list[Look]:
    """Each close at which gold's rule buys or ends its trade, by the signal engine."""
    from trading_platform_api.research.signal_engine import evaluate_latest
    from trading_platform_api.signal_engine_api import PERP_COSTS, XAU_FOLDER

    wanted = closes_since(now, since)
    if not wanted:
        return []
    coin = gold.XAU_SYMBOL
    rows = _rows(root / XAU_FOLDER, root, refreshed, coin, now)
    candles = gold.candles_from(cast(Any, SimpleNamespace(rows=rows)))
    days = (gold.STRATEGY.fast_period, gold.STRATEGY.slow_period)
    found = []
    for close in wanted:
        part = tuple(c for c in candles if c.open_time + DAY <= close)
        said = evaluate_latest(
            gold.STRATEGY,
            market="usdm",
            symbol=coin,
            timeframe="1d",
            candles=part,
            data_quality_status="VALID",
            snapshot_id=None,
            stage=stage,
            stage_reason=None,
            costs=PERP_COSTS,
            now=close,
        )
        if said.side not in ("BUY", "EXIT"):
            continue
        fast, slow = gold.STRATEGY.exit_rule_values(part).values()
        if fast is None or slow is None:
            raise NotChecked(f"{coin}: too few daily candles.")
        page = {
            **fields.averages(close, part[-1].close, fast, slow, days),
            "costs": fields.costs_a_side(gold.FEE + gold.SLIPPAGE),
            "event_risk": _risk(close),
            "price": number(part[-1].close),
        }
        found.append(Look(coin, said.side, close, page))
    return found
