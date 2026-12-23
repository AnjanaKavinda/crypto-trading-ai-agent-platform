"""Practice signals: the live engine (public, keyless klines only).

New signals follow the current rules version, ``CURRENT`` (practice-signals-v2
since #516's v2 switch-over); a stored signal is tracked from its own stored
plan, so a v1 signal already open finishes under v1.

Runs inside the API when ``TRADING_PLATFORM_PRACTICE_SIGNALS`` is ``enabled`` in
local research mode. It evaluates each setup timeframe once after its candle
closes and tracks every open signal on 1m candles. A close it cannot evaluate in
time is recorded as missed and never evaluated late. It only ever sends GET
requests for public market data: no key, no account, no order.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

import httpx

from trading_platform_api.practice_signals import document, rules, rules_v2
from trading_platform_api.practice_signals.rules import (
    COINS,
    MINUTE,
    STEP,
    TIMEFRAMES,
    Bar,
    PracticeDataError,
    T,
)
from trading_platform_api.practice_signals.store import Store
from trading_platform_api.research.event_calendar import (
    EventCalendar,
    EventCalendarError,
    load_calendar,
)

LOGGER = logging.getLogger(__name__)

ENABLE_ENV = "TRADING_PLATFORM_PRACTICE_SIGNALS"
BASE_URL = "https://fapi.binance.com"
PAGE = 1500
CLOSE_DELAY = timedelta(seconds=20)
TRACK_EVERY = timedelta(minutes=5)
LATE = timedelta(minutes=int(rules.RULES["late_minutes"]))
SLEEP_CHUNK_SECONDS = 30.0
RETRY_SECONDS = (2.0, 10.0)
NOT_READY_SECONDS = 5.0
NOT_READY_TRIES = 4
LOG_SIZE = 200
CURRENT = rules_v2.VERSION
# Today's forming levels are read last and within this time: they are only shown.
FORMING_SECONDS = 60.0


class SourceError(RuntimeError):
    """Public market data could not be read."""


class Throttled(SourceError):
    """The exchange asked for fewer requests: stop until the next run."""


class Source(Protocol):
    async def bars(
        self, coin: str, timeframe: str, start: datetime, end: datetime
    ) -> list[Bar]: ...
    async def tick(self, coin: str) -> Decimal: ...


def _ms(moment: datetime) -> int:
    return int(moment.timestamp()) * 1000


class BinanceKlines:
    """Keyless ``GET`` of USD-M klines and price ticks."""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.transport = transport
        self.sleep = sleep
        self.ticks: dict[str, Decimal] = {}

    async def _get(self, path: str, params: dict[str, Any]) -> Any:
        reason = ""
        for wait in (0.0, *RETRY_SECONDS):
            if wait:
                await self.sleep(wait)
            try:
                async with httpx.AsyncClient(
                    base_url=BASE_URL, transport=self.transport, timeout=20.0
                ) as client:
                    response = await client.get(path, params=params)
            except httpx.HTTPError as exc:
                reason = type(exc).__name__
                continue
            if response.status_code in (418, 429):
                raise Throttled(f"HTTP {response.status_code}")
            if response.status_code == 200:
                try:
                    return response.json()
                except ValueError:
                    raise SourceError("unreadable answer") from None
            reason = f"HTTP {response.status_code}"
            if response.status_code < 500:
                break
        raise SourceError(reason)

    async def bars(
        self, coin: str, timeframe: str, start: datetime, end: datetime
    ) -> list[Bar]:
        """Candles opening in ``[start, end)``, oldest first, as published."""
        found: list[Bar] = []
        at = start
        while at < end:
            rows = await self._get(
                "/fapi/v1/klines",
                {
                    "symbol": coin,
                    "interval": timeframe,
                    "startTime": _ms(at),
                    "endTime": _ms(end) - 1,
                    "limit": PAGE,
                },
            )
            page = [_bar(row) for row in rows] if isinstance(rows, list) else None
            if page is None:
                raise SourceError("unexpected answer")
            if page and page[0].open_time < at:
                raise SourceError("unexpected candle times")
            found += [bar for bar in page if bar.open_time < end]
            if len(page) < PAGE:
                break
            at = page[-1].open_time + STEP[timeframe]
        return found

    async def tick(self, coin: str) -> Decimal:
        if coin not in self.ticks:
            answer = await self._get("/fapi/v1/exchangeInfo", {})
            try:
                for symbol in answer["symbols"]:
                    if symbol["symbol"] in COINS:
                        size = next(
                            Decimal(str(item["tickSize"]))
                            for item in symbol["filters"]
                            if item["filterType"] == "PRICE_FILTER"
                        )
                        if size <= 0:
                            raise SourceError("unexpected price tick")
                        self.ticks[symbol["symbol"]] = size
            except (KeyError, TypeError, StopIteration, InvalidOperation):
                raise SourceError("unexpected answer") from None
        if coin not in self.ticks:
            raise SourceError(f"no price tick for {coin}")
        return self.ticks[coin]


def _bar(row: Any) -> Bar:
    try:
        numbers = [Decimal(str(row[i])) for i in (1, 2, 3, 4, 5, 9)]
        opened = datetime.fromtimestamp(int(row[0]) / 1000, UTC)
    except (IndexError, TypeError, ValueError, InvalidOperation):
        raise SourceError("unexpected candle") from None
    if not all(value.is_finite() for value in numbers):
        raise SourceError("unexpected candle")
    return Bar(opened, *numbers)


def bars_digest(bars: Sequence[Bar]) -> str:
    text = "\n".join(
        ",".join(
            [document.iso(b.open_time)]
            + [
                document.number(v)
                for v in (b.open, b.high, b.low, b.close, b.volume, b.taker_buy)
            ]
        )
        for b in bars
    )
    return hashlib.sha256(text.encode()).hexdigest()


def floor_close(timeframe: str, moment: datetime) -> datetime:
    step = int(STEP[timeframe].total_seconds())
    return datetime.fromtimestamp(int(moment.timestamp()) // step * step, UTC)


class PracticeEngine:
    def __init__(
        self,
        store: Store,
        source: Source,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        calendar: Callable[[], EventCalendar] = load_calendar,
        coins: Sequence[str] = COINS,
        rules_version: str = CURRENT,
    ) -> None:
        if rules_version not in (rules.RULES_VERSION, rules_v2.VERSION):
            raise ValueError(f"unknown rules version {rules_version}")
        self.rules_version = rules_version
        self.store, self.source = store, source
        self.clock, self.sleep, self.calendar = clock, sleep, calendar
        self.coins = tuple(coins)
        self.lock = asyncio.Lock()
        self.profiles: dict[tuple[str, str, datetime], tuple[rules.Profile, str]] = {}
        self.started_at: datetime | None = None
        self.updated_at: datetime | None = None
        self.gaps: deque[dict[str, Any]] = deque(maxlen=LOG_SIZE)
        self.last_run: dict[str, Any] | None = None
        self.watching: dict[str, Any] | None = None
        # For display: the levels as ``watch`` got them, and today's so far.
        self.key_levels: dict[str, Any] | None = None
        self.forming: dict[str, Any] | None = None
        # Told after each run; what it does never reaches the engine.
        self.notifier: Any = None

    def status(self) -> dict[str, Any]:
        return {
            "status": "RUNNING" if self.started_at else "NOT_STARTED",
            "started_at": self.started_at and document.iso(self.started_at),
            "updated_at": self.updated_at and document.iso(self.updated_at),
            "last_run": self.last_run,
            "gaps": list(self.gaps),
            "log_scope": "IN_MEMORY_SINCE_API_START",
        }

    def _gap(self, timeframe: str, closed_at: datetime, reason: str, **more: Any):
        self.gaps.appendleft(
            {
                "timeframe": timeframe,
                "candle_close_time": document.iso(closed_at),
                "reason": reason,
                **more,
            }
        )

    # inputs ------------------------------------------------------------------

    async def _closed(
        self, coin: str, timeframe: str, count: int, end: datetime
    ) -> list[Bar]:
        """The last ``count`` candles closed by ``end`` (fewer for a new coin)."""
        step = STEP[timeframe]
        last = floor_close(timeframe, end) - step
        for attempt in range(NOT_READY_TRIES):
            if attempt:
                await self.sleep(NOT_READY_SECONDS)
            bars = await self.source.bars(
                coin, timeframe, last - (count - 1) * step, last + step
            )
            if bars and bars[-1].open_time == last:
                rules.check_bars(bars, timeframe)
                return bars
        raise PracticeDataError(f"the last {timeframe} candle is not published")

    async def _profile(
        self, coin: str, kind: str, start: datetime
    ) -> tuple[rules.Profile, str]:
        key = (coin, kind, start)
        if key not in self.profiles:
            timeframe, length = (
                ("1m", timedelta(days=1))
                if kind == "day"
                else ("15m", timedelta(days=7))
            )
            bars = await self.source.bars(coin, timeframe, start, start + length)
            if len(bars) != length // STEP[timeframe] or bars[0].open_time != start:
                raise PracticeDataError(f"the prior {kind} is not complete")
            rules.check_bars(bars, timeframe)
            profile = await asyncio.to_thread(rules.volume_profile, bars)
            for old in [
                k
                for k in self.profiles
                if k[:2] == (coin, kind) and k[2] < start - 2 * length
            ]:
                del self.profiles[old]
            self.profiles[key] = (profile, bars_digest(bars))
        return self.profiles[key]

    async def _levels(
        self, coin: str, opened: datetime, why: dict[str, str] | None = None
    ) -> tuple[dict[str, Decimal], dict[str, str]]:
        """The levels known when a candle opens. A period that is not complete
        leaves its levels out; a failed read is not that, and stops the coin.
        ``why``, if given, receives the reason for each period left out."""
        why = {} if why is None else why
        found: dict[str, tuple[rules.Profile, str] | None] = {}
        for kind, start in (
            ("day", rules.prior_day(opened)),
            ("week", rules.prior_week(opened)),
        ):
            try:
                found[kind] = await self._profile(coin, kind, start)
            except PracticeDataError as exc:
                found[kind], why[f"prior_{kind}"] = None, str(exc)
        window: list[Bar] | None = await self.source.bars(
            coin, "15m", opened - timedelta(hours=48), opened
        )
        try:
            rules.check_bars(window or [], "15m")
            rules.levels_from(None, None, window)
        except PracticeDataError as exc:
            window, why["hours48"] = None, str(exc)
        day, week = found["day"], found["week"]
        return rules.levels_from(day and day[0], week and week[0], window), {
            "prior_day_sha256": day[1] if day else "",
            "prior_week_sha256": week[1] if week else "",
            "hours48_sha256": bars_digest(window) if window else "",
        }

    # evaluation ----------------------------------------------------------------

    async def evaluate(
        self, coin: str, timeframe: str, closed_at: datetime
    ) -> dict[str, int]:
        """Every setup and side of one coin on one closed candle."""
        bars = await self._closed(coin, timeframe, int(T["history_candles"]), closed_at)
        flipped = [bar.mirrored() for bar in bars]
        counts: dict[str, int] = {}
        levels_at: dict[datetime, tuple[dict[str, Decimal], dict[str, str]]] = {}
        context: dict[str, Any] = {}
        for setup in rules.SETUPS:
            opened = bars[rules.setup_start(setup, len(bars))].open_time
            if opened not in levels_at:
                levels_at[opened] = await self._levels(coin, opened)
            levels, digests = levels_at[opened]
            for side in ("LONG", "SHORT"):
                long = side == "LONG"
                view = levels if long else rules.mirror_levels(levels)
                found = rules.find(setup, bars if long else flipped, view)
                if found is None:
                    continue
                tick = await self.source.tick(coin)
                plan = (
                    rules_v2.make_plan(coin, side, found, view, tick, timeframe)
                    if self.rules_version == rules_v2.VERSION
                    else rules.make_plan(coin, side, found, view, tick)
                )
                if isinstance(plan, str):
                    counts[plan] = counts.get(plan, 0) + 1
                    continue
                if not context:
                    context = await self._context(coin, closed_at)
                parts = {
                    "level": rules.level_part(found, side, view),
                    "order_flow": rules.flow_part(found),
                    "trend": rules.trend_part(
                        side, context["trends"]["4h"], context["trends"]["1d"]
                    ),
                    "costs": rules.cost_part(plan),
                    "event_risk": rules.event_part(context["calendar"], closed_at),
                }
                now = self.clock()
                if now - closed_at > LATE:
                    raise PracticeDataError("too late to record a signal")
                made = document.build(
                    coin=coin,
                    timeframe=timeframe,
                    closed_at=closed_at,
                    created_at=now,
                    found=found,
                    plan=plan,
                    parts=parts,
                    bars=bars[-len(found.bars) - 1 :],
                    levels=levels,
                    trends=context["trends"],
                    tick=tick,
                    sources={
                        "history_sha256": bars_digest(bars),
                        **digests,
                        **context["digests"],
                    },
                    rules_version=self.rules_version,
                )
                name = await self.store.add_signal(made)
                counts[name] = counts.get(name, 0) + 1
        return counts

    async def _context(self, coin: str, closed_at: datetime) -> dict[str, Any]:
        """Trends and the event calendar, read only when a setup fits."""
        trends, digests = {}, {}
        for timeframe in ("4h", "1d"):
            bars = await self._closed(
                coin, timeframe, int(T["trend_candles"]), closed_at
            )
            trends[timeframe] = rules.trend(bars)
            digests[f"trend_{timeframe}_sha256"] = bars_digest(bars)
        try:
            calendar: EventCalendar | None = self.calendar()
        except (OSError, EventCalendarError):
            calendar = None
        digests["event_calendar_sha256"] = calendar.sha256 if calendar else ""
        return {"trends": trends, "digests": digests, "calendar": calendar}

    # watching list ---------------------------------------------------------------

    async def watch(self, closed_at: datetime) -> None:
        """Trigger levels near the last closed 15m close: shown, never stored."""
        near: dict[str, list[rules.Watched]] = {}
        failed: dict[str, str] = {}
        known: dict[str, dict[str, Any]] = {}
        for coin in self.coins:
            try:
                quarter = await self._closed(coin, "15m", 1, closed_at)
                hourly = await self._closed(
                    coin, "1h", int(T["history_candles"]), closed_at
                )
                why: dict[str, str] = {}
                levels, digests = await self._levels(coin, closed_at, why)
                known[coin] = {"levels": levels, "digests": digests, "why": why}
                near[coin] = rules.near_levels(
                    quarter[-1].close, rules.atr_before(hourly, len(hourly)), levels
                )
            except Throttled:
                raise
            except (SourceError, PracticeDataError) as exc:
                failed[coin] = str(exc)
        self.watching = {"as_of": closed_at, "near": near, "failed": failed}
        self.key_levels = {"as_of": closed_at, "coins": known, "failed": failed}

    async def form(self, closed_at: datetime) -> None:
        """Today's high, low and POC so far. Shown only: no signal reads them, so
        this runs after the signals and never raises."""
        start = rules.prior_day(closed_at) + timedelta(days=1)
        known: dict[str, rules.Profile] = {}
        failed: dict[str, str] = {}
        late = "not read in time"
        try:
            async with asyncio.timeout(FORMING_SECONDS):
                for coin in self.coins:
                    try:
                        known[coin] = await self._form_one(coin, start, closed_at)
                    except Throttled:
                        late = "the exchange asked for fewer requests"
                        break
                    except (SourceError, PracticeDataError) as exc:
                        failed[coin] = str(exc)
        except TimeoutError:
            pass
        except Exception as exc:  # noqa: BLE001 - logged; the signals go on
            LOGGER.exception("practice_signal_forming_failed")
            late = type(exc).__name__
        for coin in self.coins:
            if coin not in known:
                failed.setdefault(coin, late)
        self.forming = {"as_of": closed_at, "coins": known, "failed": failed}

    async def _form_one(
        self, coin: str, start: datetime, end: datetime
    ) -> rules.Profile:
        if end == start:
            raise PracticeDataError("the UTC day has just started")
        bars = await self.source.bars(coin, "1m", start, end)
        if len(bars) != (end - start) // MINUTE or bars[0].open_time != start:
            raise PracticeDataError("today's 1m candles are not complete")
        rules.check_bars(bars, "1m")
        return await asyncio.to_thread(rules.volume_profile, bars)

    # tracking --------------------------------------------------------------------

    async def track_one(self, stored: dict[str, Any], now: datetime) -> int:
        """Bring one signal up to the last closed minute."""
        plan = document.track_plan(stored)
        end = now.replace(second=0, microsecond=0)
        if end <= plan.track_from:
            return 0
        bars = await self.source.bars(stored["coin"], "1m", plan.track_from, end)
        found = rules.track(plan, bars)
        if not found:
            return 0
        return await self.store.add_events(stored["signal_id"], found, now)

    async def track_all(self) -> dict[str, int]:
        counts = {"open": 0, "changes": 0, "failed": 0}
        for item in await self.store.unfinished():
            counts["open"] += 1
            try:
                counts["changes"] += await self.track_one(item.document, self.clock())
            except Throttled:
                raise
            except (SourceError, PracticeDataError) as exc:
                counts["failed"] += 1
                LOGGER.warning("practice_signal_track_failed: %s", exc)
        return counts

    async def decide(self, signal_id: str, choice: str, reason: str) -> dict[str, Any]:
        """Up to date first, then the decision: refused once it has ended."""
        async with self.lock:
            stored = await self.store.get(signal_id)
            if stored is None:
                raise KeyError(signal_id)
            if stored.ended is None:
                await self.track_one(stored.document, self.clock())
            return await self.store.add_decision(
                signal_id, choice, reason, self.clock()
            )

    # the loop ----------------------------------------------------------------------

    async def run(self, after: datetime) -> datetime:
        """Handle every close in ``(after, now - delay]``, then track."""
        now = self.clock()
        until = now - CLOSE_DELAY
        due: list[tuple[datetime, str]] = []
        for timeframe in TIMEFRAMES:
            step = STEP[timeframe]
            first = floor_close(timeframe, after) + step
            last = floor_close(timeframe, until)
            if last < first:
                continue
            if now - last <= LATE:
                due.append((last, timeframe))
                last -= step
            if last >= first:
                self._gap(
                    timeframe,
                    last,
                    "MISSED_CLOSE",
                    first=document.iso(first),
                    count=(last - first) // step + 1,
                )
        run: dict[str, Any] = {"started_at": document.iso(now), "evaluated": []}
        async with self.lock:
            try:
                run["tracking"] = await self.track_all()
                for closed_at, timeframe in sorted(due):
                    run["evaluated"].append(
                        {
                            "timeframe": timeframe,
                            "candle_close_time": document.iso(closed_at),
                            **await self._evaluate_all(timeframe, closed_at),
                        }
                    )
                for closed_at, timeframe in due:
                    if timeframe == "15m":
                        await self.watch(closed_at)
            except Throttled as exc:
                run["stopped"] = f"the exchange asked for fewer requests ({exc})"
                for closed_at, timeframe in due:
                    self._gap(timeframe, closed_at, "THROTTLED")
        run["finished_at"] = document.iso(self.clock())
        self.updated_at, self.last_run = self.clock(), run
        if "stopped" not in run:
            for closed_at, timeframe in due:
                if timeframe == "15m":
                    await self.form(closed_at)
        return max(after, until)

    async def _evaluate_all(
        self, timeframe: str, closed_at: datetime
    ) -> dict[str, Any]:
        counts: dict[str, int] = {}
        failed: list[str] = []
        for coin in self.coins:
            try:
                for name, count in (
                    await self.evaluate(coin, timeframe, closed_at)
                ).items():
                    counts[name] = counts.get(name, 0) + count
            except Throttled:
                raise
            except (SourceError, PracticeDataError) as exc:
                failed.append(coin)
                self._gap(
                    timeframe, closed_at, "NOT_EVALUATED", coin=coin, detail=str(exc)
                )
        return {"counts": counts, "failed": failed}

    async def run_forever(self) -> None:
        self.started_at = cursor = self.clock()
        await self._safely(self._track_now)
        while True:
            now = self.clock()
            every = int(TRACK_EVERY.total_seconds())
            next_at = (
                datetime.fromtimestamp(
                    (int((now - CLOSE_DELAY).timestamp()) // every + 1) * every, UTC
                )
                + CLOSE_DELAY
            )
            # Short sleeps: a computer that slept is noticed within one chunk.
            while (wait := (next_at - self.clock()).total_seconds()) > 0:
                await self.sleep(min(wait, SLEEP_CHUNK_SECONDS))

            async def step() -> None:
                nonlocal cursor
                cursor = await self.run(cursor)

            await self._safely(step)

    async def _track_now(self) -> None:
        closed_at = floor_close("15m", self.clock() - CLOSE_DELAY)
        async with self.lock:
            await self.track_all()
            await self.watch(closed_at)
        self.updated_at = self.clock()
        await self.form(closed_at)

    async def _safely(self, work: Callable[[], Awaitable[None]]) -> None:
        try:
            await work()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - logged; the API keeps running
            LOGGER.exception("practice_signal_run_failed")
        if self.notifier is not None:
            try:
                self.notifier.after_practice()
            except Exception:  # noqa: BLE001 - logged; the engine goes on
                LOGGER.exception("practice_signal_notify_failed")
