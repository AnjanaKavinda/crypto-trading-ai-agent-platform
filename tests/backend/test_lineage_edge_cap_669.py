"""#669 review: the bulk prefetch keeps get()'s per-record edge cap (LIMIT 2001).

SYNTHETIC records only: 2,000 fixture source records and one dataset version
that references all of them (2,000 lineage edges). Extra edge rows are then
inserted directly, as a corrupt store would hold them.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_lineage_postgresql import database_url  # noqa: F401 - fixture
from trading_platform_api.lineage.codec import LineageError, key_for
from trading_platform_api.lineage.store import SqlAlchemyLineageStore
from trading_platform_api.lineage.tables import links
from trading_platform_api.market_data.contracts import (
    CONTRACT_SCHEMA_VERSION,
    DatasetVersion,
    DataSourceRecord,
)

T = datetime(2026, 1, 2, tzinfo=UTC)  # SYNTHETIC
STEP = timedelta(minutes=1)
BUDGET = "Stored lineage edges exceed the read budget."


def _source() -> DataSourceRecord:
    return DataSourceRecord(
        uuid4(),
        "fixture",
        "1",
        T,
        T + STEP,
        T + STEP,
        "raw-1",
        "adapter-1",
        "synthetic",
        "a" * 64,
    )


def _edge(dataset, target) -> dict[str, str]:
    source, aim = key_for(dataset), key_for(target)
    return dict(
        contract_id=source.contract_id,
        record_id=source.record_id,
        version=source.version,
        target_contract_id=aim.contract_id,
        target_record_id=aim.record_id,
        target_version=aim.version,
    )


def test_bulk_prefetch_keeps_the_per_record_edge_cap(database_url) -> None:  # noqa: F811
    async def check() -> None:
        engine = create_async_engine(database_url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        sources = [_source() for _ in range(2000)]
        extra = [_source() for _ in range(50)]
        dataset = DatasetVersion(
            f"edge-cap-{uuid4()}",
            "1",
            T + 3 * STEP,
            T,
            T + 2 * STEP,
            T + 2 * STEP,
            tuple(item.source_record_id for item in sources),
            CONTRACT_SCHEMA_VERSION,
            "b" * 64,
        )
        key = key_for(dataset)
        try:
            async with sessions.begin() as session:
                store = SqlAlchemyLineageStore(session)
                for record in (*sources, *extra, dataset):
                    await store.append(record)
            # Exactly 2,000 edges: accepted, the same as the per-key read.
            async with sessions() as session:
                store = SqlAlchemyLineageStore(session)
                found = await store._prefetch([key])
                assert len(found.links[key]) == 2000
                assert await store.get(key, prefetched=found) == dataset
                assert await store.get(key) == dataset
            # 2,001 edges: refused with get()'s own error, on both paths.
            async with sessions.begin() as session:
                await session.execute(insert(links), [_edge(dataset, extra[0])])
            async with sessions() as session:
                store = SqlAlchemyLineageStore(session)
                with pytest.raises(LineageError) as per_key:
                    await store.get(key)
                with pytest.raises(LineageError) as bulk:
                    await store.resolve((key,))
                assert str(bulk.value) == str(per_key.value) == BUDGET
                assert type(bulk.value) is type(per_key.value)
            # 2,050 edges: at most 2,001 rows are loaded for the record.
            async with sessions.begin() as session:
                await session.execute(
                    insert(links), [_edge(dataset, item) for item in extra[1:]]
                )
            async with sessions() as session:
                store = SqlAlchemyLineageStore(session)
                found = await store._prefetch([key])
                assert len(found.links[key]) == 2001
                with pytest.raises(LineageError, match=BUDGET):
                    await store.resolve((key,))
        finally:
            await engine.dispose()

    asyncio.run(check())
