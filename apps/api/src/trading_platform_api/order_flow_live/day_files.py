"""``exchange/YYYY-MM-DD.json``: the exchange's own public figures of one UTC day.

The daily check asks the network for nothing, so the live program saves what the check
needs, once, after the day has ended: the order rules asked during that day, every
funding payment, the 4h candles and BTC's close. A file is written whole or not at all
and is never changed. After days with the computer off, the missing files follow; their
order rules are null, because nobody asked for them on that day.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from trading_platform_api.order_flow_live.feed import PublicRequests, RequestFailed
from trading_platform_api.order_flow_live.log import LIVE, read_lines

FOLDER = "exchange"
FORMAT = "order-flow-paper-exchange-day-v1"
BTC = "BTCUSDT"
MINUTE_MS, HOUR_MS, DAY_MS = 60_000, 3_600_000, 86_400_000
LEAD_IN = "lead-in-{}.json"
LEAD_CANDLES, LEAD_CLOSES = 900, 40
SETTLED_MS = 600_000  # ten minutes after the day's end


def start_of(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 1000


def _text(value: Any) -> str:
    """An exact number of the exchange, as it was given."""
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise RequestFailed("not a number") from None
    if not number.is_finite():
        raise RequestFailed("not a number")
    return str(value)


def _missing(coin: str, interval: str, at: int) -> str:
    moment = datetime.fromtimestamp(at / 1000, UTC)
    return f"the {interval} candle of {coin} at {moment:%Y-%m-%d %H:%M} UTC is missing"


async def candles(
    requests: PublicRequests, coin: str, interval: str, step: int, start: int, end: int
) -> list[dict[str, Any]]:
    """Every candle opening in ``[start, end)``: all of them, or a refusal."""
    found: list[dict[str, Any]] = []
    at = start
    while at < end:
        rows = await requests.get(
            "/fapi/v1/klines",
            {
                "symbol": coin,
                "interval": interval,
                "startTime": at,
                "endTime": end - 1,
                "limit": 1000,
            },
        )
        if not isinstance(rows, list) or not rows:
            raise RequestFailed(_missing(coin, interval, at))
        for row in rows:
            try:
                opened = int(row[0])
                names = ("open", "high", "low", "close", "quantity", "taker_buy")
                values = [_text(row[i]) for i in (1, 2, 3, 4, 5, 9)]
            except (LookupError, TypeError, ValueError):
                raise RequestFailed("unexpected candle") from None
            if opened != at:
                raise RequestFailed(_missing(coin, interval, at))
            found.append({"start": opened, **dict(zip(names, values, strict=True))})
            at += step
    if at != end:
        raise RequestFailed("unexpected candle times")
    return found


async def payments(
    requests: PublicRequests, coin: str, start: int, end: int
) -> list[dict[str, Any]]:
    rows = await requests.get(
        "/fapi/v1/fundingRate",
        {"symbol": coin, "startTime": start, "endTime": end - 1, "limit": 1000},
    )
    if not isinstance(rows, list) or not rows:
        raise RequestFailed("no funding payment")
    found: list[dict[str, Any]] = []
    last = -1
    try:
        for row in rows:
            at = int(row["fundingTime"])
            if row["symbol"] != coin or not start <= at < end or at <= last:
                raise RequestFailed("unexpected funding payment")
            last = at
            if Decimal(_text(row["markPrice"])) <= 0:
                raise RequestFailed("no mark price")
            rate = _text(row["fundingRate"])
            found.append(
                {"coin": coin, "at": at, "rate": rate, "mark": str(row["markPrice"])}
            )
    except (KeyError, TypeError, ValueError):
        raise RequestFailed("unexpected funding payment") from None
    return found


def rules_asked(root: Path, day: date) -> dict[str, Any] | None:
    """The first order rules the live log holds for that UTC day."""
    path = root / LIVE / f"{day.isoformat()}.jsonl"
    if not path.is_file():
        return None
    for line in read_lines(path):
        if line is not None and line["kind"] == "order_rules":
            return {"asked_at": line["written_at"], **line["rules"]}
    return None


def path_of(root: Path, day: date) -> Path:
    return root / FOLDER / f"{day.isoformat()}.json"


def missing_days(root: Path, first: date, now: int) -> list[date]:
    """Finished days from ``first`` on that have no file yet, oldest first."""
    last = datetime.fromtimestamp((now - SETTLED_MS) / 1000, UTC).date()
    days = (first + timedelta(days=n) for n in range((last - first).days))
    return [day for day in days if not path_of(root, day).exists()]


async def save_day(
    root: Path, requests: PublicRequests, coins: Sequence[str], day: date, now: int
) -> Mapping[str, Any]:
    start = start_of(day)
    end = start + DAY_MS
    if now < end + SETTLED_MS:
        raise ValueError("the day has not ended")
    daily = await candles(requests, BTC, "1d", DAY_MS, start, end)
    body = {
        "format": FORMAT,
        "day": day.isoformat(),
        "order_rules": rules_asked(root, day),
        "funding": [
            one for coin in coins for one in await payments(requests, coin, start, end)
        ],
        "funding_asked_at": now,
        "btc_close": daily[0]["close"],
        "candles_4h": {
            coin: await candles(requests, coin, "4h", 4 * HOUR_MS, start, end)
            for coin in coins
        },
    }
    _write(path_of(root, day), body)
    return body


def _write(path: Path, body: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(body, indent=1, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    if path.exists():
        raise FileExistsError("this file is saved already")
    os.replace(temporary, path)


def lead_in_of(root: Path, first: date) -> Path:
    return root / FOLDER / LEAD_IN.format(first.isoformat())


async def save_lead_in(
    root: Path, requests: PublicRequests, coins: Sequence[str], first: date
) -> None:
    """What the daily check needs before its first day, the day before ``first``: the
    4h candles up to that day's 00:00 UTC and BTC's daily closes before it."""
    end = start_of(first - timedelta(days=1))
    four = 4 * HOUR_MS
    body = {
        "candles_4h": {
            coin: await candles(
                requests, coin, "4h", four, end - LEAD_CANDLES * four, end
            )
            for coin in coins
        },
        "btc_closes": [
            {
                "day": datetime.fromtimestamp(one["start"] / 1000, UTC)
                .date()
                .isoformat(),
                "close": one["close"],
            }
            for one in await candles(
                requests, BTC, "1d", DAY_MS, end - LEAD_CLOSES * DAY_MS, end
            )
        ],
    }
    _write(lead_in_of(root, first), body)
