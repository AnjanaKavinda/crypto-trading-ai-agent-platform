"""Real PostgreSQL checkpoint for the C-110 signal store (SE1, #578).

Every signal here is a SYNTHETIC fixture; no real signal or result is represented.
"""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_lineage_postgresql import database_url as database_url
from test_signal_record import signal
from trading_platform_api.signal_store import SignalConflictError, SignalStore


def test_signal_append_is_idempotent_per_candle_and_fails_closed(database_url):
    engine = create_async_engine(database_url, poolclass=NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    store = SignalStore(sessions)
    # A unique synthetic strategy id so reruns against a retained database differ.
    record = signal(strategy_id=f"synthetic-{uuid4().hex[:12]}")

    async def check():
        (first, created_a), (second, created_b) = await asyncio.gather(
            store.append(record), store.append(record)
        )
        assert first == second == record
        assert sorted((created_a, created_b)) == [False, True]
        retry = replace(record, created_at=record.created_at + timedelta(hours=1))
        assert await store.append(retry) == (record, False)
        assert await store.get(str(record.signal_id)) == record
        with pytest.raises(SignalConflictError):
            await store.append(replace(record, strategy_sha256="c" * 64))
        # SE2: a repeat on different data for the same candle is a conflict.
        with pytest.raises(SignalConflictError):
            await store.append(replace(record, dataset_sha256="d" * 64))
        next_candle = replace(
            record,
            candle_close_time=datetime(2026, 12, 5, tzinfo=UTC),
            created_at=datetime(2026, 12, 5, 0, 1, tzinfo=UTC),
        )
        stored, created = await store.append(next_candle)
        assert created and stored.signal_id != record.signal_id
        # SE3 reads: lookup by id and newest-first listing.
        assert await store.find(str(record.signal_id)) == record
        assert await store.find(str(uuid4())) is None
        newest = await store.recent(5000)
        assert newest.index(next_candle) < newest.index(record)
        assert len(await store.recent(1)) == 1

    try:
        asyncio.run(check())
    finally:
        asyncio.run(engine.dispose())
