"""Retention of routine 15m/1h Spot snapshots (#516, retention-in-principle).

Real disposable PostgreSQL; SYNTHETIC candles, decisions and signals.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_backup_owner_records_516 import backup_settings as backup_settings
from test_backup_owner_records_516 import database_url as database_url
from test_backup_owner_records_516 import run_sql
from test_desk_reads_516 import Exchange, refresh, spot_service
from test_signal_record import signal
from trading_platform_api.journal_api import JournalService, SnapshotJournalRequest
from trading_platform_api.lineage import local_backup_cli as cli
from trading_platform_api.lineage import snapshot_retention as retention
from trading_platform_api.signal_store import SignalStore
from trading_platform_api.spot_data_refresh import Pair, SpotDataRefresher

BTC = "BTC-USDT-SPOT"
DAY = datetime(2026, 12, 1, tzinfo=UTC)
LATER = datetime.now(UTC) + timedelta(days=60)  # rows are stored with today's time
TABLES = ("lineage_records", "lineage_links", "spot_research_snapshots")


def at(day: int, hour: int) -> datetime:
    return DAY + timedelta(days=day, hours=hour, seconds=31)


def rows(url: str, query: str) -> list[Any]:
    async def go() -> list[Any]:
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            async with engine.connect() as connection:
                return list((await connection.execute(text(query))).all())
        finally:
            await engine.dispose()

    return asyncio.run(go())


def contents(url: str) -> dict[str, set[str]]:
    return {
        table: {row[0] for row in rows(url, f"SELECT t::text FROM {table} t")}
        for table in (
            *TABLES,
            "lineage_market_payloads",
            "research_journal_requests",
            "practice_signals",
        )
    }


def run(url: str, **options: Any) -> retention.Plan:
    return asyncio.run(
        retention.run_retention(url, **{"now": LATER, "delete": False} | options)
    )


@pytest.fixture
def stored(database_url: str) -> tuple[str, dict[str, str]]:
    """1h snapshots of one day, each used differently, and a few others."""
    ids: dict[str, str] = {}

    async def go() -> None:
        engine = create_async_engine(database_url, poolclass=NullPool)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        clock = [at(0, 9)]
        spot = spot_service(sessions, clock, Exchange())

        async def sleep(_: float) -> None:
            return None

        worker = SpotDataRefresher(spot, clock=lambda: clock[0], sleep=sleep)
        worker.pairs = {("1h", BTC): Pair()}

        async def hourly(name: str, day: int, hour: int) -> None:
            clock[0] = at(day, hour)
            await worker.step(clock[0] + timedelta(days=1))
            served = await spot.read(
                instrument_id=BTC, timeframe="1h", as_of=None, limit=501
            )
            ids[name] = served["snapshot_id"]
            ids[f"{name} report"] = served["data_quality"]["report_id"]

        try:
            await hourly("unused", 0, 9)
            await hourly("decision", 0, 10)
            request = SnapshotJournalRequest.model_validate(
                {
                    "request_id": str(uuid4()),
                    "instrument_id": BTC,
                    "timeframe": "1h",
                    "snapshot_id": ids["decision"],
                    "quality_report_id": ids["decision report"],
                    "declared_action": "ABSTAIN",
                    "declared_at": clock[0].isoformat(),
                    "note": "synthetic",
                }
            )
            journal = JournalService(sessions, clock=lambda: clock[0], research=spot)
            await journal.save_snapshot(request)
            await hourly("signal", 0, 11)  # named in the signal's text, not linked
            await SignalStore(sessions).append(
                signal(
                    timeframe="1h",
                    snapshot_id=ids["signal"],
                    candle_close_time=at(0, 11).replace(second=0),
                    created_at=at(0, 11),
                )
            )
            await hourly("practice", 0, 12)
            await hourly("unused too", 0, 13)
            await hourly("last of day", 0, 14)
            await hourly("next day", 1, 9)
            for hour in (8, 12):  # two 4h snapshots of one old day
                clock[0] = at(2, hour)
                await refresh(spot, BTC, "4h", 30)
        finally:
            await engine.dispose()

    asyncio.run(go())
    moment = at(0, 12).isoformat()
    run_sql(
        database_url,
        "INSERT INTO practice_signals VALUES "
        f"('{uuid4()}', 'synthetic-v1', 'S1', 'BTCUSDT', '15m', 'LONG', '{moment}', "
        f"'{moment}', 3, '{json.dumps({'report'.upper(): ids['practice report']})}', "
        f"'{'a' * 64}')",
    )
    return database_url, ids


def test_only_unused_old_snapshots_go_and_the_backup_drill_still_passes(
    stored, backup_settings
) -> None:
    url, ids = stored
    before = contents(url)

    # Younger than 14 days, by when they were stored: nothing to remove.
    assert run(url, now=datetime.now(UTC)).snapshots == []

    plan = run(url)
    unused = {ids["unused"], ids["unused too"]}
    assert set(plan.snapshots) == unused
    group = plan.groups[(BTC, "1h")]
    assert list(plan.groups) == [(BTC, "1h")]  # 4h is not looked at
    assert (group.stored, group.last_of_day, group.referenced, group.remove) == (
        7,
        2,
        3,
        2,
    )
    # 501 candles and 501 sources each, and the report's link to its snapshot.
    assert plan.links == 2 * (501 + 501 + 1) and plan.bytes > 300_000
    assert "would remove 2 snapshots" in retention.render(plan, deleted=False)
    assert contents(url) == before  # a dry run changes nothing

    assert set(run(url, delete=True).snapshots) == unused
    after = contents(url)
    for table in ("lineage_market_payloads", "research_journal_requests"):
        assert after[table] == before[table]
    gone = {table: before[table] - after[table] for table in TABLES}
    assert {table: len(gone[table]) for table in TABLES} == {
        "lineage_records": 4,
        "lineage_links": plan.links,
        "spot_research_snapshots": 2,
    }
    assert all(after[table] <= before[table] for table in TABLES)
    assert run(url, delete=True).snapshots == []

    # The append-only guards are back, and what is left still verifies.
    for table in TABLES:
        with pytest.raises(DBAPIError, match="append-only"):
            run_sql(url, f"DELETE FROM {table}")

    async def served(moment: datetime) -> Any:
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            spot = spot_service(sessions, [at(3, 0)], Exchange())
            return await spot.repository.read_latest(
                instrument_id=BTC, timeframe="1h", as_of=moment, maximum_candles=501
            )
        finally:
            await engine.dispose()

    for name, moment in (
        ("decision", at(0, 10)),
        ("practice", at(0, 13)),  # the removed 13:00 one gives the one before it
        ("last of day", at(0, 23)),
        ("next day", at(1, 9)),
    ):
        found = asyncio.run(served(moment))
        assert str(found.snapshot.snapshot_id) == ids[name]
        assert len(found.observations) == 501

    key, digest = asyncio.run(cli._backup())
    restored, _, checks = asyncio.run(cli._restore_drill(key))
    assert restored == digest and checks.resolved_c001 >= 30
    assert checks.owner_records >= 4 and checks.owner_records_not_in_backup == 0


def test_doubt_keeps_everything_and_an_error_undoes_everything(
    stored, monkeypatch, capsys
) -> None:
    url, _ = stored
    before = contents(url)

    # The delete finds something else than the plan: all of it is undone.
    real_plan = retention.build_plan

    async def wrong(connection: Any, now: datetime) -> retention.Plan:
        plan = await real_plan(connection, now)
        plan.links += 1
        return plan

    monkeypatch.setattr(retention, "build_plan", wrong)
    with pytest.raises(retention.RetentionError, match="planned"):
        run(url, delete=True)
    monkeypatch.setattr(retention, "build_plan", real_plan)
    assert contents(url) == before
    with pytest.raises(DBAPIError, match="append-only"):
        run_sql(url, "DELETE FROM lineage_links")

    # A signal whose snapshot cannot be found keeps its pair and timeframe.
    async def unresolved() -> None:
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            await SignalStore(async_sessionmaker(engine)).append(
                signal(timeframe="1h", snapshot_id=str(uuid4()))
            )
        finally:
            await engine.dispose()

    asyncio.run(unresolved())
    plan = run(url)
    assert plan.snapshots == [] and plan.groups[(BTC, "1h")].unresolved == 2

    # A record that fails its digest check stops the run.
    run_sql(
        url,
        "ALTER TABLE lineage_records DISABLE TRIGGER USER",
        "UPDATE lineage_records SET document = document || ' '"
        " WHERE contract_id = 'C-107'",
        "ALTER TABLE lineage_records ENABLE TRIGGER USER",
    )
    assert retention.main([]) == 2
    assert "REFUSED - nothing was changed: 1 decision" in capsys.readouterr().err


@pytest.mark.parametrize(
    "flags",
    [
        ["--delete"],
        ["--confirm-retained-project", "spot-research"],
        ["--delete", "--confirm-retained-project", "spot-test-1"],
    ],
)
def test_delete_needs_both_flags(flags: list[str], monkeypatch) -> None:
    async def never(*_: Any, **__: Any) -> None:
        raise AssertionError("the database must not be opened")

    monkeypatch.setattr(retention, "run_retention", never)
    with pytest.raises(SystemExit) as refused:
        retention.main(flags)
    assert refused.value.code == 2
