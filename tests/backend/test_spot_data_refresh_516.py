"""15m and 1h Spot data refresh (E2, #516): only validated data is stored.

SYNTHETIC candles from a fake exchange; storage is a real PostgreSQL.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_desk_reads_516 import Exchange, spot_service
from test_forward_api_postgresql import fresh_database as fresh_database
from test_lineage_postgresql import database_url as database_url
from test_signal_scheduler import Clock, FakeEngine, FakeSpot, problem
from trading_platform_api import spot_data_refresh as module
from trading_platform_api.lineage.policy import PERSONAL_SPOT_INSTRUMENTS
from trading_platform_api.lineage.tables import records
from trading_platform_api.main import create_app
from trading_platform_api.signal_scheduler import CandleCloseScheduler
from trading_platform_api.spot_data_refresh import SpotDataRefresher

PAIRS = sorted(PERSONAL_SPOT_INSTRUMENTS)
BTC = "BTC-USDT-SPOT"
NOON = datetime(2026, 12, 18, 12, 0, 31, tzinfo=UTC)
FAR = NOON + timedelta(days=1)


def stored(
    url: str, check: Callable[[Any, Exchange, SpotDataRefresher, list], Awaitable[None]]
) -> None:
    """Runs ``check`` with one pair at 15m over a new database."""

    async def run() -> None:
        db = create_async_engine(url, poolclass=NullPool)
        clock, exchange = [NOON], Exchange()

        async def sleep(_: float) -> None:
            return None

        try:
            sessions = async_sessionmaker(db, expire_on_commit=False)
            spot = spot_service(sessions, clock, exchange)
            worker = SpotDataRefresher(spot, clock=lambda: clock[0], sleep=sleep)
            worker.pairs = {("15m", BTC): module.Pair()}
            await check(spot, exchange, worker, clock)
        finally:
            await db.dispose()

    asyncio.run(run())


async def latest(spot: Any) -> Any:
    return await spot.repository.read_latest(
        instrument_id=BTC, timeframe="15m", as_of=None, maximum_candles=501
    )


async def count(spot: Any) -> int:
    async with spot.repository._session_factory() as session:
        return int(await session.scalar(select(func.count()).select_from(records)))


def candles_asked(exchange: Exchange) -> list[int]:
    """How many candles each klines request since the last call asked for."""
    asked = [
        (int(q["endTime"]) + 1 - int(q["startTime"])) // 900_000
        for q in (dict(r.url.params) for r in exchange.seen)
        if "startTime" in q
    ]
    exchange.seen.clear()
    return asked


def test_only_new_candles_are_fetched_and_stored(fresh_database: str) -> None:
    async def check(spot: Any, exchange: Any, worker: Any, clock: Any) -> None:
        await worker.step(FAR)
        first = await latest(spot)
        assert len(first.observations) == 501 and candles_asked(exchange) == [501]
        assert first.observations[-1].event_time == NOON.replace(
            hour=11, minute=45, second=0
        )

        # Nothing is asked for until another candle has closed.
        await worker.step(FAR)
        assert exchange.seen == []

        clock[0] += timedelta(minutes=15)
        before = await count(spot)
        await worker.step(FAR)
        second = await latest(spot)
        assert candles_asked(exchange) == [2]  # the last stored one, and the new one
        assert second.observations[:-1] == first.observations[1:]
        assert second.sources[:-1] == first.sources[1:]
        # One candle, its source, the snapshot and its quality report.
        assert await count(spot) == before + 4
        # The normal read verifies all of it and serves the whole window.
        served = await spot.read(
            instrument_id=BTC, timeframe="15m", as_of=None, limit=501
        )
        assert served["data_quality"]["status"] == "VALID"
        assert len(served["candles"]) == 501
        # The candles are those a fetch of the whole window gives.
        whole = Exchange()
        other = spot_service(None, clock, whole)
        batch = await other.provider_factory(
            replace(other.provider_settings, timeframe="15m", page_size=501)
        ).fetch(_request(clock[0]))
        assert [o.metrics for o in batch.market_data] == [
            o.metrics for o in second.observations
        ]

        # After a longer gap every missing candle is fetched.
        clock[0] += timedelta(hours=2)
        await worker.step(FAR)
        assert candles_asked(exchange) == [9]
        assert (item := worker.status()["items"][0])["stale"] is False
        assert item["as_of"] == "2026-12-18T14:15:00Z" and item["stale_reason"] is None

        # A restart finds the stored snapshot current and stores nothing.
        before = await count(spot)
        worker.pairs = {("15m", BTC): module.Pair()}
        await worker.step(FAR)
        assert exchange.seen == [] and await count(spot) == before
        assert worker.status()["items"][0]["stale"] is False

    stored(fresh_database, check)


def _request(now: datetime) -> Any:
    from uuid import uuid4

    from trading_platform_api.market_data.providers import (
        MarketDataRequest,
        ProviderDataKind,
    )

    window = module.refresh_window("15m", module.latest_close("15m", now))
    return MarketDataRequest(
        request_id=uuid4(),
        correlation_id="synthetic",
        data_kind=ProviderDataKind.OHLCV,
        instrument_id=BTC,
        venue_id="BINANCE-SPOT",
        requested_at=now,
        as_of=now,
        maximum_records=501,
        range_start=window.coverage_start,
        range_end=window.coverage_end,
    )


def test_a_changed_stored_candle_means_the_whole_window_is_fetched(
    fresh_database: str,
) -> None:
    async def check(spot: Any, exchange: Any, worker: Any, clock: Any) -> None:
        await worker.step(FAR)
        first = await latest(spot)
        candles_asked(exchange)
        clock[0] += timedelta(minutes=15)

        def revised(rows: list[list[Any]]) -> list[list[Any]]:
            for row in rows:
                if row[0] == int(first.observations[-1].event_time.timestamp()) * 1000:
                    row[5] = "8.5"
            return rows

        exchange.edit = revised
        await worker.step(FAR)
        assert candles_asked(exchange) == [2, 501]
        second = await latest(spot)
        assert not {o.market_data_id for o in first.observations} & {
            o.market_data_id for o in second.observations
        }

    stored(fresh_database, check)


def test_a_failure_stores_nothing_and_says_why_it_is_stale(fresh_database: str) -> None:
    async def check(spot: Any, exchange: Any, worker: Any, clock: Any) -> None:
        await worker.step(FAR)
        first, before = await latest(spot), await count(spot)

        def broken(edit: Callable[[list], list]) -> None:
            exchange.status, exchange.edit = 200, edit

        def impossible(rows: list[list[Any]]) -> list[list[Any]]:
            rows[-1][3] = "500.00"  # a low above its high
            return rows

        faults: list[Callable[[], None]] = [
            lambda: setattr(exchange, "status", 503),
            lambda: broken(lambda rows: rows[:-1]),  # the new candle is missing
            lambda: broken(impossible),
        ]
        clock[0] += timedelta(minutes=15)
        for fault in faults:
            fault()
            await worker.step(FAR)
            assert worker.pairs["15m", BTC].problem is not None
            assert (await latest(spot)) == first and await count(spot) == before
            clock[0] = worker.pairs["15m", BTC].retry_at
        (item,) = worker.status()["items"]
        assert item["as_of"] == "2026-12-18T12:00:00Z" and item["stale"] is True
        assert item["stale_reason"].startswith(
            "OUT_OF_DATE: the 15m candles end at 2026-12-18T12:00:00Z."
            " Last refresh failed: "
        )
        assert item["failures"] == 3
        exchange.status, exchange.edit = 200, lambda rows: rows
        await worker.step(FAR)
        (item,) = worker.status()["items"]
        assert (item["stale"], item["failures"], item["stale_reason"]) == (
            False,
            0,
            None,
        )

    stored(fresh_database, check)


class Refusing(FakeSpot):
    """SYNTHETIC: records the calls; ``failures`` as in the scheduler tests."""

    persisted = True

    async def refresh(self, *, provider_factory: Any = None, **kwargs: Any) -> Any:
        await super().refresh(**kwargs)
        quality = {"report_status": "VALID" if self.persisted else "INCOMPLETE"}
        return {"persisted": self.persisted, "data_quality": quality}


def quiet(spot: Any) -> tuple[SpotDataRefresher, Clock]:
    clock = Clock(NOON)
    return SpotDataRefresher(spot, clock=clock, sleep=clock.sleep), clock


def test_every_pair_once_per_close_backing_off_and_pausing_on_a_rate_limit() -> None:
    spot = Refusing()
    worker, clock = quiet(spot)
    asyncio.run(worker.step(FAR))
    assert [(c[1], c[0]) for c in spot.calls] == [
        (timeframe, pair) for timeframe in ("15m", "1h") for pair in PAIRS
    ]
    assert {c[3] for c in spot.calls} == {501}
    clock.now = NOON + timedelta(minutes=15)
    spot.calls.clear()
    asyncio.run(worker.step(FAR))
    assert {c[1] for c in spot.calls} == {"15m"} and len(spot.calls) == 5

    # Waits 1, 2, 4, 8, 15, 15 minutes between attempts.
    spot = Refusing(failures={BTC: [problem(502, "PROVIDER_UNAVAILABLE")] * 9})
    worker, clock = quiet(spot)
    worker.pairs = {("15m", BTC): module.Pair()}
    waits = []
    for _ in range(6):
        asyncio.run(worker.step(FAR + timedelta(days=1)))
        waits.append(worker.pairs["15m", BTC].retry_at - clock.now)
        calls = len(spot.calls)
        asyncio.run(worker.step(FAR + timedelta(days=1)))
        assert len(spot.calls) == calls
        clock.now = worker.pairs["15m", BTC].retry_at
    minutes = [round((w.total_seconds() + 1.5) / 60) for w in waits]
    assert minutes == [1, 2, 4, 8, 15, 15]

    spot = Refusing(failures={BTC: [problem(429, "PROVIDER_RATE_LIMITED")]})
    worker, clock = quiet(spot)
    asyncio.run(worker.step(FAR))
    asked = [c[0] for c in spot.calls]
    assert asked == PAIRS[: PAIRS.index(BTC) + 1]  # everything stops
    assert worker.status()["paused_until"] is not None
    clock.now += timedelta(minutes=9)
    asyncio.run(worker.step(FAR))
    assert len(spot.calls) == len(asked)

    # A window that was not stored is a failure, never "refreshed".
    spot = Refusing()
    spot.persisted = False
    worker, _ = quiet(spot)
    asyncio.run(worker.step(FAR))
    assert worker.status()["items"][0]["stale_reason"] == (
        "NOT_REFRESHED_SINCE_API_START Last refresh failed: DATA_QUALITY_INCOMPLETE."
    )


def test_the_4h_and_1d_runs_are_unchanged_and_never_delayed() -> None:
    class Done(Exception):
        pass

    def run(with_data: bool) -> tuple[list[Any], Any, Any]:
        clock = Clock(datetime(2026, 12, 18, 11, 50, tzinfo=UTC))
        spot, engine = Refusing(), FakeEngine()

        async def sleep(seconds: float) -> None:
            await clock.sleep(seconds)
            if clock.now > datetime(2026, 12, 18, 12, 20, tzinfo=UTC):
                raise Done

        scheduler = CandleCloseScheduler(
            spot, object(), object(), clock=clock, sleep=sleep, engine=engine
        )
        if with_data:
            scheduler.data_refresh = SpotDataRefresher(spot, clock=clock, sleep=sleep)
        with pytest.raises(Done):
            asyncio.run(scheduler.run_forever())
        return spot.calls, engine, scheduler.status()

    calls, engine, plain = run(False)
    every, engine_too, status = run(True)
    assert [c for c in every if c[1] in ("4h", "1d")] == calls
    assert [c["targets"] for c in engine_too.calls] == [
        c["targets"] for c in engine.calls
    ]
    assert len(engine.calls) == 1
    assert status["runs"] == plain["runs"] and status["gaps"] == plain["gaps"] == []
    assert status["timeframes"] == ["4h", "1d"]
    assert plain["spot_data_refresh"] is None
    # At noon the 4h pairs go first, then the 15m and 1h candles.
    noon = [c[1] for c in every if c[2].hour == 12 and c[2].minute == 0]
    assert noon == ["4h"] * 5 + ["15m"] * 5 + ["1h"] * 5
    assert not any(i["stale"] for i in status["spot_data_refresh"]["items"])

    # Nothing starts within two minutes of the next 4h/1d run.
    spot = Refusing()
    worker, clock = quiet(spot)
    asyncio.run(worker.step(clock.now + timedelta(seconds=119)))
    assert spot.calls == []


def test_it_runs_with_the_scheduler_unless_turned_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u@127.0.0.1:1/none")
    monkeypatch.setenv("TRADING_PLATFORM_ENVIRONMENT", "dev")
    monkeypatch.setenv("TRADING_PLATFORM_MODE", "research")
    monkeypatch.delenv(module.ENABLE_ENV, raising=False)
    assert create_app().state.signal_scheduler is None
    monkeypatch.setenv("TRADING_PLATFORM_SIGNAL_SCHEDULER", "enabled")
    assert create_app().state.signal_scheduler.data_refresh is not None
    monkeypatch.setenv(module.ENABLE_ENV, "disabled")
    assert create_app().state.signal_scheduler.data_refresh is None


def test_httpx_is_the_only_network_and_no_key_is_sent(fresh_database: str) -> None:
    async def check(spot: Any, exchange: Any, worker: Any, clock: Any) -> None:
        await worker.step(FAR)
        seen: list[httpx.Request] = exchange.seen
        assert {r.url.path for r in seen} == {"/api/v3/exchangeInfo", "/api/v3/klines"}
        assert {r.method for r in seen} == {"GET"}
        assert not any("x-mbx-apikey" in r.headers for r in seen)

    stored(fresh_database, check)
