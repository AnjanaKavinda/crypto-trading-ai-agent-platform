"""The result so far of every open signal, each full hour (#516,
``owner-answer:common-signal-card-build``: ``common-signal-card-rules`` with addition 1).

- ``GET /api/results-so-far``: the last check, one row an open signal. Asks nothing.
- ``POST /api/results-so-far``: ``{}`` when the desk is opened (checks once, unless the
  last good check is younger than five minutes); ``{"list", "signal_id"}`` for the round
  arrow on one card.

**Public prices only:** one request for the last futures prices and the candles of the
coins with an open stop. No key, no account, no order path. The figure comes from the last
price; the candles only tell whether a stop or target was touched since the last look.

**Kept in memory only,** by signal: price, time and what was touched. Nothing is written
to a file, a record, the database or a note, and nothing here counts as a result. After a
restart the first check reads the candles again from the entry on.

**Hidden results win.** The rows are worked out when the screen asks, after the newest
word on which coins are closed (``open_signals.hiding``). A closed row has its state and
nothing else, a hidden trade has no row, and the head speaks of the check as a whole.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from trading_platform_api import open_signals as lists
from trading_platform_api.hand_paper_marks import iso
from trading_platform_api.open_signals import Part, Signal
from trading_platform_api.practice_signals.engine import (
    BinanceKlines,
    SourceError,
    Throttled,
)
from trading_platform_api.practice_signals.rules import Bar
from trading_platform_api.practice_signals_api import _account_and_risk

LOGGER = logging.getLogger(__name__)
D = Decimal
Json = dict[str, Any]
Money = tuple[Decimal, Decimal] | None
MINUTE, QUARTER, HOUR = (timedelta(minutes=m) for m in (1, 15, 60))
RETRY = timedelta(minutes=5)
YOUNG = timedelta(minutes=5)  # opening the desk asks nothing if the check is younger
PAUSE = timedelta(seconds=30)
GRACE = timedelta(minutes=2)  # an hour counts as missed only after this
LONG = timedelta(hours=16)  # from here on 15m candles are enough
TRADED_WITHIN = timedelta(minutes=10)  # an older last trade is no price of now
PRESS_SECONDS = 9.0  # the screen gives up after ten
SLEEP_SECONDS = 15.0
CENT = D("0.01")
STOP, TARGET = "STOP", "TARGET"
TOUCHED = {
    frozenset({STOP}): "REACHED_STOP",
    frozenset({TARGET}): "REACHED_TARGET",
    frozenset({STOP, TARGET}): "REACHED_BOTH",
}
NO_ANSWER = "The exchange did not answer."
FEWER = "The exchange asked for fewer requests."
NOT_ON = "The API does not ask for futures prices in this setup."
_HEADERS = {"Cache-Control": "no-store"}
_LONGEST = 1_000


# ---- the exchange ------------------------------------------------------------------------


class Source(Protocol):
    async def prices(self, coin: str | None = None) -> dict[str, Decimal]: ...
    async def bars(
        self, coin: str, timeframe: str, start: datetime, end: datetime
    ) -> list[Bar]: ...


class PublicPrices(BinanceKlines):
    """The last USD-M futures prices beside the candles, both without a key."""

    async def prices(self, coin: str | None = None) -> dict[str, Decimal]:
        """Of all coins in one request, or of one."""
        params = {} if coin is None else {"symbol": coin}
        answer = await self._get("/fapi/v2/ticker/price", params)
        rows = [answer] if isinstance(answer, dict) else answer
        oldest = (datetime.now(UTC) - TRADED_WITHIN).timestamp() * 1000
        found = {}
        try:
            for row in rows:
                price = D(str(row["price"]))
                if price.is_finite() and price > 0 and int(row["time"]) >= oldest:
                    found[str(row["symbol"])] = price
        except (KeyError, TypeError, ValueError, InvalidOperation):
            raise SourceError("unexpected answer") from None
        if not found:
            raise SourceError("no price")
        return found


# ---- what is known of one position -----------------------------------------------------------


@dataclass(frozen=True)
class Track:
    price: Decimal
    at: datetime
    touched: frozenset[str] = frozenset()
    between: tuple[datetime, datetime] | None = None
    pressed: bool = False


Key = tuple[str, str, str, datetime]  # list, signal, part, its entry


def key_of(one: Signal, part: Part) -> Key:
    return one.list, one.signal_id, part.name, part.entered_at


def _up(moment: datetime, step: timedelta) -> datetime:
    """The first full step at or after ``moment``."""
    low = _down(moment, step)
    return low if low == moment else low + step


def _down(moment: datetime, step: timedelta) -> datetime:
    size = int(step.total_seconds())
    return datetime.fromtimestamp(int(moment.timestamp()) // size * size, UTC)


def _reached(side: int, part: Part, low: Decimal, high: Decimal) -> set[str]:
    bad, good = (low, high) if side > 0 else (high, low)
    found = set()
    if part.stop is not None and side * (bad - part.stop) <= 0:
        found.add(STOP)
    if part.target is not None and side * (good - part.target) >= 0:
        found.add(TARGET)
    return found


def _begin(part: Part, old: Track | None) -> datetime:
    """From the first full minute after the entry; later from the minute of the last
    look on, which was not over then. Never the minute of the entry itself."""
    first = part.look_from or _up(part.entered_at, MINUTE)
    return first if old is None else max(first, _down(old.at, MINUTE))


async def _bars(
    source: Source, coin: str, begins: Sequence[datetime], now: datetime
) -> Callable[[datetime], list[Bar]]:
    """The candles since each of ``begins``, with few requests."""
    minutes: list[Bar] = []
    quarters: list[Bar] = []
    near = [at for at in begins if now - at <= LONG and at < now]
    far = [at for at in begins if now - at > LONG]
    if near:
        minutes += await source.bars(coin, "1m", min(near), now)
    if far:
        quarters += await source.bars(coin, "15m", _up(min(far), QUARTER), now)
        for at in sorted({at for at in far if at != _up(at, QUARTER)}):
            minutes += await source.bars(coin, "1m", at, _up(at, QUARTER))
    for some, asked in ((minutes, near), (quarters, far)):
        newest = max((bar.open_time for bar in some), default=None)
        late = now - (QUARTER if some is quarters else MINUTE) - 2 * MINUTE
        if asked and min(asked) <= late and (newest is None or newest < late):
            raise SourceError("candles are missing")

    def since(begin: datetime) -> list[Bar]:
        if now - begin <= LONG:
            return [bar for bar in minutes if bar.open_time >= begin]
        whole = _up(begin, QUARTER)
        return [bar for bar in minutes if begin <= bar.open_time < whole] + [
            bar for bar in quarters if bar.open_time >= whole
        ]

    return since


def looked(
    one: Signal,
    part: Part,
    old: Track | None,
    price: Decimal,
    bars: Sequence[Bar],
    now: datetime,
) -> Track:
    """What is known after a look at ``now``. What was touched once stays."""
    if old is not None and old.touched:
        return replace(old, price=price, at=now, pressed=False)
    until = part.until or datetime.max.replace(tzinfo=UTC)
    found: set[str] = set()
    for bar in bars:
        if bar.open_time < until:
            found |= _reached(one.side, part, bar.low, bar.high)
    if now < until:
        found |= _reached(one.side, part, price, price)
    begin = part.entered_at if old is None else old.at
    return Track(price, now, frozenset(found), (begin, now) if found else None)


# ---- the figure ------------------------------------------------------------------------------


def about(one: Signal, part: Part, price: Decimal) -> tuple[Decimal, Decimal | None]:
    """Percent of the position and, with a size, USDT: the way from the entry less the
    costs of both sides, as the list counts them, and the funding that is known."""
    out = price * (1 - one.side * part.slip_out) / part.entry
    share = one.side * (out - 1) - part.stress * part.rate * (1 + out)
    share += part.funding or D(0)
    return share * 100, None if part.size is None else share * part.size


def _away(one: Signal, price: Decimal, level: Decimal | None, way: int) -> str | None:
    """How far the price is from it, in percent of the price."""
    if level is None:
        return None
    return str((one.side * way * (level - price) / price * 100).quantize(CENT))


def block(one: Signal, part: Part, track: Track | None, now: datetime) -> Json:
    """The state of one position and, only while it is ``SO_FAR``, its figures."""
    if track is not None and track.touched:
        assert track.between is not None
        return {
            "state": TOUCHED[track.touched],
            "between": [iso(at) for at in track.between],
        }
    if part.until is not None and now >= part.until:
        return {"state": "TIME_IS_UP"}
    if track is None:
        return {"state": "FIRST_CHECK_COMES"}
    percent, money = about(one, part, track.price)
    return {
        "state": "SO_FAR",
        "price_at": iso(track.at),
        "checked_by_you": track.pressed,
        "about_usdt": None if money is None else str(money.quantize(CENT)),
        "about_percent": str(percent.quantize(CENT)),
        "from_stop_percent": _away(one, track.price, part.stop, -1),
        "from_target_percent": _away(one, track.price, part.target, 1),
        "funding_counted": part.funding is not None,
    }


# ---- the service -----------------------------------------------------------------------------


Reads = Callable[[Money], Awaitable[lists.Found]]


class ResultsSoFar:
    def __init__(
        self,
        source: Source | None,
        reads: Reads,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        press_seconds: float = PRESS_SECONDS,
    ) -> None:
        self.source, self.reads = source, reads
        self.clock, self.sleep = clock, sleep
        self.press_seconds = press_seconds
        self.tracks: dict[Key, Track] = {}
        self.no_price: set[Key] = set()  # asked for, and there was none
        self.checked_at: datetime | None = None
        self.tried_at: datetime | None = None
        self.problem: str | None = None
        self.again: dict[str, datetime] = {}  # by coin, the end of the pause
        self.pressed: dict[str, dict[Key, Track]] = {}  # by coin, the last press
        self.lock = asyncio.Lock()
        self.coin_locks: dict[str, asyncio.Lock] = {}

    # the full check ---------------------------------------------------------------------------

    async def step(self) -> bool:
        """The check of the full hour, or the one after a failure. True: a good one."""
        async with self.lock:
            now = self.clock()
            if self.problem is not None and self.tried_at is not None:
                due = now >= self.tried_at + RETRY
            else:
                due = self.checked_at is None or self.checked_at < _down(now, HOUR)
            return await self._check() if due else False

    async def opened(self) -> None:
        """The desk was opened. The hourly rhythm does not move."""
        async with self.lock:
            now = self.clock()
            young = self.checked_at is not None and now - self.checked_at < YOUNG
            tried = self.tried_at is not None and now - self.tried_at < PAUSE
            if self.source is not None and not young and not tried:
                await self._check()

    async def _check(self) -> bool:
        assert self.source is not None
        self.tried_at = self.clock()
        try:
            prices = await self.source.prices()
        except SourceError as exc:
            self.problem = FEWER if isinstance(exc, Throttled) else NO_ANSWER
            return False
        now = self.clock()
        found = await self.reads(None)
        coins: dict[str, list[tuple[Signal, Part]]] = {}
        for one in found.signals:
            if one.state == lists.OPEN:
                coins.setdefault(one.coin, []).extend((one, p) for p in one.parts)
        known = {key_of(one, part) for some in coins.values() for one, part in some}
        self.tracks = {
            key: track
            for key, track in self.tracks.items()
            if key in known or key[0] in found.unread
        }
        for coin, some in coins.items():
            try:
                fresh = await self._look(coin, some, prices.get(coin), now)
            except Throttled as exc:
                LOGGER.warning("results_so_far_throttled %s", exc)
                self._missed(coins)
                # The whole exchange said it: a failed try. What was read stays.
                self.problem = FEWER
                return False
            except SourceError as exc:
                LOGGER.warning("results_so_far_coin_failed %s", exc)
                self.no_price |= {key_of(*pair) for pair in some}
                continue
            self._take(fresh)
        self.no_price &= known
        # By now a press may have brought a newer price; only the whole check counts.
        self.checked_at, self.problem = now, None
        return True

    def _missed(self, coins: Mapping[str, Sequence[tuple[Signal, Part]]]) -> None:
        for some in coins.values():
            self.no_price |= {key_of(*pair) for pair in some}

    def _take(self, fresh: Mapping[Key, Track]) -> None:
        for key, track in fresh.items():
            old = self.tracks.get(key)
            if old is None or old.at <= track.at:
                self.tracks[key] = track
            self.no_price.discard(key)

    async def _look(
        self,
        coin: str,
        some: Sequence[tuple[Signal, Part]],
        price: Decimal | None,
        now: datetime,
    ) -> dict[Key, Track]:
        """A look at all positions of one coin. Nothing is half taken."""
        assert self.source is not None
        if price is None:
            raise SourceError("no price")
        some = [pair for pair in some if pair[1].entered_at <= now]
        old = {key_of(*pair): self.tracks.get(key_of(*pair)) for pair in some}
        begins = {
            key_of(one, part): _begin(part, old[key_of(one, part)])
            for one, part in some
            if part.stop is not None
            and not ((was := old[key_of(one, part)]) is not None and was.touched)
        }
        since = await _bars(self.source, coin, list(begins.values()), now)
        return {
            key: looked(
                one,
                part,
                old[key],
                price,
                since(begins[key]) if key in begins else (),
                now,
            )
            for one, part in some
            for key in [key_of(one, part)]
        }

    # the round arrow ---------------------------------------------------------------------------

    async def press(self, one: Signal) -> tuple[datetime | None, datetime | None]:
        """One look at the coin of ``one``; only its own figure changes. Gives the end of
        the pause and, if there was no answer, when. During the pause it takes what the
        last press in this coin brought."""
        if self.source is None:
            return None, self.clock()
        async with self.coin_locks.setdefault(one.coin, asyncio.Lock()):
            now = self.clock()
            failed = None
            if now >= self.again.get(one.coin, now):
                self.again[one.coin] = now + PAUSE
                self.pressed.pop(one.coin, None)
                try:
                    self.pressed[one.coin] = await asyncio.wait_for(
                        self._press(one.coin), self.press_seconds
                    )
                except (SourceError, TimeoutError) as exc:
                    LOGGER.warning("results_so_far_press %s", type(exc).__name__)
            fresh = self.pressed.get(one.coin)
            if fresh is None:
                failed = self.again[one.coin] - PAUSE
            else:
                mine = [key_of(one, part) for part in one.parts]
                self._take(
                    {k: replace(fresh[k], pressed=True) for k in mine if k in fresh}
                )
            return self.again[one.coin], failed

    async def _press(self, coin: str) -> dict[Key, Track]:
        assert self.source is not None
        price = (await self.source.prices(coin)).get(coin)
        now = self.clock()
        found = await self.reads(None)
        some = [
            (one, part)
            for one in found.signals
            if one.coin == coin and one.state == lists.OPEN
            for part in one.parts
        ]
        return await self._look(coin, some, price, now)

    # the answer -----------------------------------------------------------------------------

    def head(self, now: datetime) -> Json:
        missed = 0
        if self.checked_at is not None:
            hours = int((_down(now, HOUR) - _down(self.checked_at, HOUR)) / HOUR)
            waiting = now - _down(now, HOUR) < GRACE and self.problem is None
            missed = max(0, hours - waiting)
        status = "ON" if self.checked_at is not None else "STARTING"
        if self.problem is not None:
            status = "FAILING"
        if self.source is None:
            status = "OFF"
        return {
            "answered_at": iso(now),
            "status": status,
            "reason": NOT_ON if self.source is None else self.problem,
            "checked_at": None if self.checked_at is None else iso(self.checked_at),
            "next_check_at": None
            if self.source is None
            else iso(_down(now, HOUR) + HOUR),
            "missed_checks": missed,
        }

    def row(self, one: Signal, why: str | None, now: datetime) -> Json:
        name = {"list": one.list, "signal_id": one.signal_id}
        if why is not None:
            return name | {"state": why}
        if one.state != lists.OPEN:
            return name | {"state": one.state}
        made = [(part, self._block(one, part, now)) for part in one.parts]
        if one.list not in (lists.FLOW, lists.ALL_HOURS):
            return name | made[0][1]
        parts = {part.name: found for part, found in made}
        states = {found["state"] for found in parts.values()}
        return (
            name
            | {"state": states.pop() if len(states) == 1 else "PARTS"}
            | {"parts": parts}
        )

    def _block(self, one: Signal, part: Part, now: datetime) -> Json:
        key = key_of(one, part)
        found = block(one, part, self.tracks.get(key), now)
        if found["state"] == "FIRST_CHECK_COMES" and key in self.no_price:
            return {"state": "NO_PRICE"}
        return found

    async def run_forever(self) -> None:
        while True:
            try:
                await self.step()
            except Exception:  # noqa: BLE001 - logged; the API keeps running
                self.problem, self.tried_at = NO_ANSWER, self.clock()
                LOGGER.exception("results_so_far_failed")
            await self.sleep(SLEEP_SECONDS)


def attach_results_so_far(app: Any) -> None:
    """Sets ``app.state.results_so_far``. It asks the exchange only where the API already
    fetches public futures candles (``futures_refresh``); no setting of its own."""
    on = app.state.futures_refresher is not None

    async def reads(money: Money) -> lists.Found:
        return await lists.read(app.state, app.state.results_so_far.clock(), money)

    app.state.results_so_far = ResultsSoFar(PublicPrices() if on else None, reads)


# ---- the routes ------------------------------------------------------------------------------


class Asked(BaseModel):
    """``{}``: the desk was opened. Both names: the round arrow on that card."""

    model_config = ConfigDict(extra="forbid", strict=True)

    list: str | None = Field(default=None, max_length=20)
    signal_id: str | None = Field(default=None, min_length=1, max_length=200)


async def _whole(
    state: Any, money: Money
) -> tuple[Json, dict[tuple[str, str], tuple[Signal, str | None]]]:
    """The answer, and each signal with why it is closed. The hiding is asked last, so
    that nothing that came in between stays open."""
    service: ResultsSoFar = state.results_so_far
    found = await service.reads(money)
    now = service.clock()
    hides = await asyncio.to_thread(lists.hiding, state, now)
    each = {one.key: (one, hides.of(one)) for one in found.signals}
    body = (
        service.head(now)
        | hides.protected
        | {
            "lists_not_read": list(found.unread),
            "signals": [
                service.row(one, why, now) for one, why in each.values() if why != ""
            ],
        }
    )
    return body, each


def _said(status: int, code: str, detail: str) -> JSONResponse:
    content = {"code": code, "detail": detail}
    return JSONResponse(content, status_code=status, headers=_HEADERS)


CLOSED_SAYS = {
    lists.hidden_coins.AFTER: "After your note.",
    lists.hidden_coins.NOT_NOW: "Not shown now.",
}


def _refused(why: str) -> JSONResponse:
    """The same short answer each time, whatever the trade does."""
    code = why or lists.hidden_coins.AFTER
    return _said(409, code, CLOSED_SAYS[code])


def _outside(request: Request) -> JSONResponse | None:
    settings = request.app.state.settings
    if settings.mode.value == "research" and (
        settings.environment.value in {"dev", "test"}
    ):
        return None
    return _said(
        403,
        "RESULTS_SO_FAR_LOCAL_RESEARCH_REQUIRED",
        "The results so far are served in local research mode only.",
    )


async def _asked(request: Request) -> Asked | JSONResponse:
    allowed = request.app.state.allowed_origin
    if allowed is None or request.headers.get("origin") != allowed:
        return _said(403, "ORIGIN_REQUIRED", "Results are checked from the app only.")
    kind = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if kind != "application/json":
        return _said(415, "JSON_REQUIRED", "This is sent as JSON.")
    body = bytearray()
    async for part in request.stream():
        body.extend(part)
        if len(body) > _LONGEST:
            return _said(413, "REQUEST_TOO_LARGE", "The request is too large.")
    try:
        asked = Asked.model_validate(json.loads(bytes(body)))
    except (ValidationError, ValueError):
        asked = None
    if asked is None or (asked.list is None) != (asked.signal_id is None):
        return _said(422, "REQUEST_INVALID", "Send the list and the signal, or {}.")
    return asked


def _money(account_size: str | None, risk_percent: str | None) -> Money:
    """As the practice list: both or neither."""
    if account_size is None and risk_percent is None:
        return None
    return _account_and_risk(account_size or "", risk_percent or "")


def create_results_so_far_router() -> APIRouter:
    router = APIRouter(prefix="/api", tags=["results-so-far"])

    @router.get("/results-so-far")
    async def read(
        request: Request,
        account_size: str | None = None,
        risk_percent: str | None = None,
    ) -> JSONResponse:
        outside = _outside(request)
        if outside is not None:
            return outside
        money = _money(account_size, risk_percent)
        body, _ = await _whole(request.app.state, money)
        return JSONResponse(body, headers=_HEADERS)

    @router.post("/results-so-far")
    async def check(
        request: Request,
        account_size: str | None = None,
        risk_percent: str | None = None,
    ) -> JSONResponse:
        outside = _outside(request)
        if outside is not None:
            return outside
        asked = await _asked(request)
        if isinstance(asked, JSONResponse):
            return asked
        money = _money(account_size, risk_percent)
        state = request.app.state
        service: ResultsSoFar = state.results_so_far
        if asked.list is None or asked.signal_id is None:
            await service.opened()
            body, _ = await _whole(state, money)
            return JSONResponse(body, headers=_HEADERS)
        key = (asked.list, asked.signal_id)
        again = failed = None
        # Before the request and after it: the other trade's entry may come in between.
        for asks in (True, False):
            body, each = await _whole(state, money)
            if key not in each:
                return _said(404, "UNKNOWN_SIGNAL", "This signal is not open.")
            one, why = each[key]
            if why is not None:
                return _refused(why)
            row = service.row(one, why, service.clock())
            states = {row["state"]} | {
                part["state"] for part in row.get("parts", {}).values()
            }
            if asks and states & {"SO_FAR", "FIRST_CHECK_COMES", "NO_PRICE"}:
                again, failed = await service.press(one)
        head = {name: value for name, value in body.items() if name != "signals"}
        return JSONResponse(
            head
            | {
                "signal": row,
                "again_at": None if again is None else iso(again),
                "no_connection_at": None if failed is None else iso(failed),
            },
            headers=_HEADERS,
        )

    return router
