"""``exchange/YYYY-MM-DD.json``: the exchange's own public figures of one UTC day.

The daily check asks the network for nothing, so the live program saves what the check
needs, once, after the day has ended: the order rules asked during that day, every
funding payment, the 4h candles and BTC's close. A file is written whole or not at all
and is never changed. Only a 4h candle can be marked as missing (readings note 1, A1): a
day after the day's end, if the exchange answers without it. If it comes later, it
stands in the next day's file. After days with the computer off, the missing files follow; their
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
from trading_platform_api.order_flow_live.log import LIVE, LiveLog, read_lines

FOLDER = "exchange"
FORMAT = "order-flow-paper-exchange-day-v1"
BTC = "BTCUSDT"
MINUTE_MS, HOUR_MS, DAY_MS = 60_000, 3_600_000, 86_400_000
LEAD_IN = "lead-in-{}.json"
LEAD_CANDLES, LEAD_CLOSES = 900, 40
SETTLED_MS = 600_000  # ten minutes after the day's end
FOUR_MS = 4 * HOUR_MS
PAID_EVERY = 8  # hours: readings note 1, A2
PAID_ROOM_MS = 60_000  # a payment's own time can be a little after the hour


class NotGiven(RequestFailed):
    """The exchange answered, and the candle was not in its answer."""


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


def missing(coin: str, interval: str, at: int) -> str:
    moment = datetime.fromtimestamp(at / 1000, UTC)
    return f"the {interval} candle of {coin} at {moment:%Y-%m-%d %H:%M} UTC is missing"


async def given(
    requests: PublicRequests, coin: str, interval: str, step: int, start: int, end: int
) -> dict[int, dict[str, Any]]:
    """The candles opening in ``[start, end)`` that the exchange gives, by their start.
    One that is not here was not in a correct answer; a failure is a refusal."""
    found: dict[int, dict[str, Any]] = {}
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
        if not isinstance(rows, list):
            raise RequestFailed("unexpected answer")
        if not rows:
            break
        for row in rows:
            try:
                opened = int(row[0])
                names = ("open", "high", "low", "close", "quantity", "taker_buy")
                values = [_text(row[i]) for i in (1, 2, 3, 4, 5, 9)]
            except (LookupError, TypeError, ValueError):
                raise RequestFailed("unexpected candle") from None
            if not at <= opened < end or (opened - start) % step:
                raise RequestFailed("unexpected candle times")
            found[opened] = {"start": opened, **dict(zip(names, values, strict=True))}
            at = opened + step
    return found


async def candles(
    requests: PublicRequests, coin: str, interval: str, step: int, start: int, end: int
) -> list[dict[str, Any]]:
    """Every candle opening in ``[start, end)``: all of them, or a refusal."""
    found = await given(requests, coin, interval, step, start, end)
    for at in range(start, end, step):
        if at not in found:
            raise NotGiven(missing(coin, interval, at))
    return list(found.values())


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


async def paid_every(
    requests: PublicRequests, coins: Sequence[str]
) -> dict[str, int | None]:
    """Hours between two payments, from the exchange's list. None: it answered, and the
    coin is not in the list."""
    rows = await requests.get("/fapi/v1/fundingInfo")
    found: dict[str, int | None] = dict.fromkeys(coins)
    try:
        if not isinstance(rows, list):
            raise ValueError
        for row in rows:
            if row["symbol"] in found:
                hours = row["fundingIntervalHours"]
                if type(hours) is not int or hours not in (1, 2, 4, 8):
                    raise ValueError
                found[row["symbol"]] = hours
    except (KeyError, TypeError, ValueError):
        raise RequestFailed("unexpected list of payment intervals") from None
    return found


async def payments_of_day(
    requests: PublicRequests, coin: str, start: int, hours: int | None, asked: int
) -> list[dict[str, Any]]:
    """Every payment of the day, if none of its regular times is missing. A list that
    was first asked for a day after the day's end says nothing about that day."""
    end = start + DAY_MS
    found = await payments(requests, coin, start, end)
    steps = {PAID_EVERY}
    if hours is not None and hours < PAID_EVERY and asked <= end + DAY_MS:
        steps.add(hours)
    for at in sorted({at for n in steps for at in range(start, end, n * HOUR_MS)}):
        if not any(at <= one["at"] <= at + PAID_ROOM_MS for one in found):
            moment = datetime.fromtimestamp(at / 1000, UTC)
            raise RequestFailed(
                f"the payment of {coin} at {moment:%Y-%m-%d %H:%M} UTC is missing"
            )
    return found


async def _candles_4h(
    requests: PublicRequests, coin: str, start: int, now: int
) -> list[dict[str, Any]]:
    end = start + DAY_MS
    if now < end + DAY_MS:
        return await candles(requests, coin, "4h", FOUR_MS, start, end)
    found = await given(requests, coin, "4h", FOUR_MS, start, end)
    return [
        found.get(at, {"start": at, "missing": True})
        for at in range(start, end, FOUR_MS)
    ]


def _still_missing(root: Path, coins: Sequence[str], day: date) -> dict[str, list[int]]:
    """Candles marked as missing in the files before ``day`` that no file has since."""
    marked: dict[str, set[int]] = {coin: set() for coin in coins}
    came: dict[str, set[int]] = {coin: set() for coin in coins}
    for path in (root / FOLDER).glob("????-??-??.json"):
        body = json.loads(path.read_text("utf-8"))
        for coin in coins:
            came[coin] |= {one["start"] for one in body["late_candles_4h"][coin]}
            if body["day"] < day.isoformat():
                rows = body["candles_4h"][coin]
                marked[coin] |= {one["start"] for one in rows if "missing" in one}
    return {coin: sorted(marked[coin] - came[coin]) for coin in coins}


async def intervals(
    root: Path, log: LiveLog, requests: PublicRequests, coins: Sequence[str], day: date
) -> tuple[dict[str, int | None], int]:
    """The first list of payment intervals asked for that day, and when. It is kept in
    the live log, so that a file that waits is held to it."""
    today = datetime.fromtimestamp(log.now() / 1000, UTC).date()
    for later in range(1, (today - day).days + 1):
        path = root / LIVE / f"{(day + timedelta(days=later)).isoformat()}.jsonl"
        for line in read_lines(path) if path.is_file() else ():
            if line is not None and line["kind"] == "payment_intervals":
                if line["day"] == day.isoformat():
                    return line["hours"], line["asked_at"]
    asked = log.now()
    hours = await paid_every(requests, coins)
    log.write("payment_intervals", day=day.isoformat(), hours=hours, asked_at=asked)
    return hours, asked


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
    root: Path,
    requests: PublicRequests,
    coins: Sequence[str],
    day: date,
    log: LiveLog,
) -> Mapping[str, Any]:
    now = log.now()
    start = start_of(day)
    end = start + DAY_MS
    if now < end + SETTLED_MS:
        raise ValueError("the day has not ended")
    daily = await candles(requests, BTC, "1d", DAY_MS, start, end)
    hours, asked = await intervals(root, log, requests, coins, day)
    late: dict[str, list[dict[str, Any]]] = {}
    for coin, wanted in _still_missing(root, coins, day).items():
        late[coin] = []
        for at in wanted:
            found = await given(requests, coin, "4h", FOUR_MS, at, at + FOUR_MS)
            late[coin] += [one | {"known_at": log.now()} for one in found.values()]
    body = {
        "format": FORMAT,
        "day": day.isoformat(),
        "order_rules": rules_asked(root, day),
        "funding": [
            one
            for coin in coins
            for one in await payments_of_day(requests, coin, start, hours[coin], asked)
        ],
        "funding_asked_at": now,
        "funding_interval_hours": hours,
        "funding_interval_asked_at": asked,
        "btc_close": daily[0]["close"],
        "candles_4h": {
            coin: await _candles_4h(requests, coin, start, now) for coin in coins
        },
        "late_candles_4h": late,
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
    body = {
        "candles_4h": {
            coin: await candles(
                requests, coin, "4h", FOUR_MS, end - LEAD_CANDLES * FOUR_MS, end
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
