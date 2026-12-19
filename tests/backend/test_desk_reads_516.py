"""Desk reads from memory give the answers storage gives (E3, #516).

Real PostgreSQL, SYNTHETIC signals, verdicts and candles. ``CAPTURED`` holds the
SHA-256 of every answer as origin/dev 7f088608 (before E3) gave it on this data.
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_forward_api_postgresql import fresh_database as fresh_database
from test_lineage_postgresql import database_url as database_url
from test_signals_api import signal
from test_spot_research_api import SOURCE_SETTINGS, client_for
from test_study_verdict import report
from trading_platform_api.config import (
    AppSettings,
    DeploymentEnvironment,
    OperatingMode,
)
from trading_platform_api.desk_cache import CachedSpotReads, attach_desk_warmer
from trading_platform_api.forward_api import ForwardService, c2_records
from trading_platform_api.lineage.policy import PERSONAL_SPOT_INSTRUMENTS
from trading_platform_api.lineage.store import LineageIntegrityError
from trading_platform_api.market_data.binance_spot.adapter import BinanceSpotProvider
from trading_platform_api.research.strategy import RangeReversion4h
from trading_platform_api.signal_store import SignalStore
from trading_platform_api.spot_research import (
    RefreshRequest,
    SpotResearchService,
    approved_quality_policy_template,
)
from trading_platform_api.spot_research_store import SqlAlchemySpotResearchStore

AT = datetime(2026, 12, 18, 12, 0, 31, tzinfo=UTC)
SECONDS = {"15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}
PATHS = (
    "/api/signals",
    "/api/signals?symbol=ETHUSDT&stage=FAIL",
    "/api/signals?actionable=true",
    "/api/research/forward/verdicts",
    "/api/research/forward/trend-daily-regime",
    "/api/research/forward/range-reversion-4h",
)
CAPTURED = {
    "/api/signals": "441ab1120a047fd842257408c8b1ed08f3ddadf4136c097ce4341c8fcbc1d78d",  # pragma: allowlist secret
    "/api/signals?symbol=ETHUSDT&stage=FAIL": "81d85fedbd6ce930718ede47eab856cdf326669c8a8820602db4c257a80ab0e4",  # pragma: allowlist secret
    "/api/signals?actionable=true": "b64377f7cb4ff1604e685e8f373ce3339f1e685a7ae976d63eed33b49d9bd638",  # pragma: allowlist secret
    "/api/research/forward/verdicts": "d5817981a2fab60aad9ce9a3303749c0d41d96301ce0f002264bf9371e4348d8",  # pragma: allowlist secret
    "/api/research/forward/trend-daily-regime": "f5245f3244b533944ab874d39a8c1365cd997fa6836e8b5710d894ebdd8f01c9",  # pragma: allowlist secret
    "/api/research/forward/range-reversion-4h": "3e7b346a4719152fdf36ec662d7d8caabc46571772ed0e087b4125617cc17873",  # pragma: allowlist secret
}
# ``c2_records`` at ``AT`` (its endpoint uses the wall clock).
CAPTURED_C2 = "1f0ed25e8040ac521b44450053dfd8fe25973f47d221bddcb85701fc26f8800c"  # pragma: allowlist secret


class Exchange:
    """Binance's two public Spot endpoints with SYNTHETIC candles."""

    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []
        self.status = 200
        self.edit: Any = lambda rows: rows

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        query = dict(request.url.params)
        if self.status != 200:
            return httpx.Response(self.status, json={})
        if request.url.path.endswith("exchangeInfo"):
            item = {
                "symbol": query["symbol"],
                "baseAsset": query["symbol"].removesuffix("USDT"),
                "quoteAsset": "USDT",
                "status": "TRADING",
                "isSpotTradingAllowed": True,
            }
            return httpx.Response(200, json={"symbols": [item]})
        step = SECONDS[query["interval"]] * 1000
        rows: list[list[Any]] = []
        for at in range(int(query["startTime"]), int(query["endTime"]) + 1, step):
            made = random.Random(f"{query['symbol']} {at}")
            start, end = (f"{100 + made.random() * 9:.2f}" for _ in range(2))
            low, high = sorted((float(start), float(end)))
            rows.append(
                [at, start, f"{high + 1:.2f}", f"{low - 1:.2f}", end, "7.5"]
                + [at + step - 1, "1.0", 5, "1.0", "1.0", "0"]
            )
        return httpx.Response(200, json=self.edit(rows)[: int(query["limit"])])


def spot_service(
    sessions: Any, clock: list[datetime], exchange: Exchange
) -> SpotResearchService:
    client = httpx.AsyncClient(transport=httpx.MockTransport(exchange))
    return SpotResearchService(
        provider_settings=SOURCE_SETTINGS,
        quality_policy=approved_quality_policy_template(),
        repository=SqlAlchemySpotResearchStore(sessions),
        provider_factory=lambda settings: BinanceSpotProvider(
            settings, client=client, clock=lambda: clock[0]
        ),
        clock=lambda: clock[0],
        monotonic=iter(range(0, 10**6, 100)).__next__,
    )


def window(timeframe: str, at: datetime, limit: int) -> RefreshRequest:
    seconds = SECONDS[timeframe]
    close = datetime.fromtimestamp(int(at.timestamp()) // seconds * seconds, UTC)
    return RefreshRequest(
        timeframe=timeframe,  # type: ignore[arg-type]
        coverage_start=close - timedelta(seconds=seconds) * limit,
        coverage_end=close,
        limit=limit,
    )


async def connected() -> bool:
    return False


async def refresh(
    spot: SpotResearchService, pair: str, timeframe: str, limit: int
) -> None:
    await spot.refresh(
        instrument_id=pair,
        body=window(timeframe, spot.clock(), limit),
        correlation_id="synthetic",
        is_disconnected=connected,
    )


def signals() -> list[Any]:
    found = []
    for n in range(30):
        at = datetime(2026, 11, 1, tzinfo=UTC) + timedelta(days=n)
        found.append(
            signal(
                symbol=("BTCUSDT", "ETHUSDT", "SOLUSDT")[n % 3],
                candle_close_time=at,
                created_at=at + timedelta(minutes=1),
                **(
                    {}
                    if n % 2
                    else {
                        "validation_stage": "FAIL",
                        "reason_codes": ("STRATEGY_FAILED_VALIDATION",),
                    }
                ),
            )
        )
    return found


async def seeded(sessions: Any) -> Any:
    """An app over stored SYNTHETIC evidence, with every clock at ``AT``."""
    clock = [AT]
    spot = spot_service(sessions, clock, Exchange())
    for pair in sorted(PERSONAL_SPOT_INSTRUMENTS):
        await refresh(spot, pair, "4h", 260)
        await refresh(spot, pair, "1d", 260)
    await refresh(spot, "PAXG-USDT-SPOT", "1d", 260)
    store = SignalStore(sessions)
    for record in signals():
        await store.append(record)
    forward = ForwardService(sessions, clock=lambda: AT)
    for made in (report(), report(RangeReversion4h(), timeframe="4h")):
        await forward.import_report(json.dumps(made, sort_keys=True).encode())
    app: Any = client_for(spot).app
    app.state.signal_store, app.state.forward_service = store, forward
    return SimpleNamespace(
        app=app, spot=spot, store=store, forward=forward, clock=clock
    )


async def answers(made: Any) -> tuple[dict[str, bytes], float]:
    """Every answer, and the longest any of them took."""
    found, longest = {}, 0.0
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=made.app), base_url="http://testserver"
    ) as client:
        for path in PATHS:
            start = time.perf_counter()
            answer = await client.get(path)
            longest = max(longest, time.perf_counter() - start)
            assert answer.status_code == 200, answer.text
            found[path] = answer.content
    return found, longest


def digests(found: dict[str, bytes]) -> dict[str, str]:
    return {path: sha256(body).hexdigest() for path, body in found.items()}


async def c2(spot: Any) -> str:
    made = await c2_records(spot, now=AT, correlation_id=None)
    return sha256(json.dumps(made).encode()).hexdigest()


def test_the_answers_are_byte_identical_fast_and_follow_their_sources(
    fresh_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def check() -> None:
        db = create_async_engine(fresh_database, poolclass=NullPool)
        try:
            made = await seeded(async_sessionmaker(db, expire_on_commit=False))
            reads: list[str] = []
            read, load = made.spot.read, made.store._read

            async def counted(**kwargs: Any) -> Any:
                reads.append(kwargs["instrument_id"])
                return await read(**kwargs)

            async def loaded(*args: Any) -> Any:
                reads.append("signal")
                return await load(*args)

            monkeypatch.setattr(made.spot, "read", counted)
            monkeypatch.setattr(made.store, "_read", loaded)

            # The background reader takes the slow first read.
            made.app.state.settings = AppSettings(
                environment=DeploymentEnvironment.DEV, mode=OperatingMode.RESEARCH
            )
            attach_desk_warmer(made.app)
            warmer = made.app.state.desk_warmer
            assert await warmer.run_once() is True
            assert len(reads) == 11 + 30  # each snapshot and signal once
            assert await warmer.run_once() is False

            reads.clear()
            found, longest = await answers(made)
            assert digests(found) == CAPTURED
            assert await c2(made.app.state.desk_spot_reads) == CAPTURED_C2
            assert reads == [] and longest < 1

            # A new signal is in the next answer; only that one is read.
            newest = replace(
                signals()[-1],
                candle_close_time=AT - timedelta(minutes=2),
                created_at=AT - timedelta(minutes=1),
            )
            await made.store.append(newest)
            reads.clear()
            listed = json.loads((await answers(made))[0]["/api/signals"])
            assert listed["scanned"] == 31 and reads == ["signal"]
            assert str(newest.signal_id) in {i["signal_id"] for i in listed["items"]}
            assert await warmer.run_once() is True

            # So is a new snapshot: what is served equals an uncached read.
            made.clock[0] = AT + timedelta(hours=4)
            for pair in sorted(PERSONAL_SPOT_INSTRUMENTS):
                await refresh(made.spot, pair, "4h", 260)
            reads.clear()
            path = "/api/research/forward/range-reversion-4h"
            after = (await answers(made))[0][path]
            assert sorted(reads) == sorted(PERSONAL_SPOT_INSTRUMENTS)
            made.app.state.desk_spot_reads = CachedSpotReads(made.spot)
            assert (await answers(made))[0][path] == after != found[path]
        finally:
            await db.dispose()

    asyncio.run(check())


def test_remembered_reads_still_fail_closed(fresh_database: str) -> None:
    async def check() -> None:
        db = create_async_engine(fresh_database, poolclass=NullPool)
        try:
            sessions = async_sessionmaker(db, expire_on_commit=False)
            clock = [AT]
            spot = spot_service(sessions, clock, Exchange())
            await refresh(spot, "BTC-USDT-SPOT", "4h", 30)
            cached = CachedSpotReads(spot)

            async def status(reader: Any) -> str:
                served = await reader.read(
                    instrument_id="BTC-USDT-SPOT",
                    timeframe="4h",
                    as_of=None,
                    limit=501,
                )
                found: str = served["data_quality"]["status"]
                return found

            assert await status(cached) == await status(spot) == "VALID"
            assert await status(cached) == "VALID"
            # Whether it is fresh is judged now, not when it was read.
            for later in (
                timedelta(hours=3, minutes=59),
                timedelta(hours=4, seconds=1),
            ):
                clock[0] = AT.replace(second=0) + later
                assert await status(cached) == await status(spot)
            assert await status(cached) == "STALE"

            # A stored document that changed is read again and refused.
            store = SignalStore(sessions)
            await store.append(signals()[0])
            assert await store.recent(10) == await store.recent(10) == [signals()[0]]
            async with db.begin() as connection:
                await connection.execute(
                    text("ALTER TABLE lineage_records DISABLE TRIGGER USER")
                )
                await connection.execute(
                    text(
                        "UPDATE lineage_records SET document ="
                        " replace(document, 'BTCUSDT', 'ETHUSDT')"
                        " WHERE contract_id = 'C-110'"
                    )
                )
            with pytest.raises(LineageIntegrityError, match="digest mismatch"):
                await store.recent(10)
        finally:
            await db.dispose()

    asyncio.run(check())


def test_readiness_shows_the_database_size(database_url: str) -> None:
    async def check() -> None:
        db = create_async_engine(database_url, poolclass=NullPool)
        try:
            app: Any = client_for(SimpleNamespace(repository=None)).app  # type: ignore[arg-type]
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                path = "/api/research/readiness"
                none = (await client.get(path)).json()["database"]
                assert none["size_bytes"] is None
                assert none["unavailable_reason"] == "STORAGE_NOT_CONFIGURED"
                app.state.signal_store = SignalStore(async_sessionmaker(db))
                size = (await client.get(path)).json()["database"]
                assert size["size_bytes"] > 10**6 and size["size"].endswith(" MB")
                assert size["unavailable_reason"] is None
        finally:
            await db.dispose()

    asyncio.run(check())
