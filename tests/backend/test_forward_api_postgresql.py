"""Real PostgreSQL checkpoint for C-109 verdict import and the forward API.

Every report here is a SYNTHETIC fixture; no real study result is represented.
"""

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_lineage_postgresql import database_url as database_url
from test_spot_research_api import INSTRUMENT, client_for, refresh_body
from test_spot_research_api import persisted_service as persisted_service
from test_study_verdict import report
from trading_platform_api.forward_api import ForwardService
from trading_platform_api.research.strategy import TrendDailyRegime
from trading_platform_api.strategy_api import StrategySignalApiError

ORIGIN = "http://127.0.0.1:5173"


@pytest.fixture
def fresh_database(database_url):
    """A new, empty, migrated database per test, dropped afterwards.

    FW1 item 3 refuses a second report for a stored study/candidate, and the
    lineage store is append-only, so each test needs its own verdict store.
    """
    url = make_url(database_url)
    name = f"lineage_test_fw_{uuid4().hex[:12]}"
    admin = url.set(database="postgres").render_as_string(hide_password=False)
    fresh = url.set(database=name).render_as_string(hide_password=False)

    async def run(statement: str) -> None:
        engine = create_async_engine(
            admin, poolclass=NullPool, isolation_level="AUTOCOMMIT"
        )
        try:
            async with engine.connect() as connection:
                await connection.execute(text(statement))
        finally:
            await engine.dispose()

    asyncio.run(run(f'CREATE DATABASE "{name}"'))
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = fresh
    try:
        command.upgrade(Config("apps/api/alembic.ini"), "head")
        yield fresh
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
        asyncio.run(run(f'DROP DATABASE "{name}" WITH (FORCE)'))


def test_verdict_import_is_idempotent_and_drives_the_forward_api(
    fresh_database, persisted_service
):
    research, _, _, now = persisted_service
    engine = create_async_engine(fresh_database, poolclass=NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    # A unique synthetic report so reruns against a retained database differ.
    body = json.dumps(report(created_at=now.isoformat()), sort_keys=True).encode()
    service = ForwardService(sessions, clock=lambda: now)

    async def check():
        first, concurrent = await asyncio.gather(
            service.import_report(body), service.import_report(body)
        )
        assert first == concurrent
        first, hurdles = first
        assert first.report_sha256 == sha256(body).hexdigest()
        assert hurdles.verdict_id == first.verdict_id
        later = ForwardService(sessions, clock=lambda: datetime(2030, 1, 1, tzinfo=UTC))
        assert await later.import_report(body) == (first, hurdles)
        assert first in await service.verdicts()
        latest = await service.latest_verdict(TrendDailyRegime().content_sha256)
        assert latest is not None and latest.recorded_at >= first.recorded_at
        with pytest.raises(StrategySignalApiError) as rejected:
            await service.import_report(json.dumps(report(timeframe="4h")).encode())
        assert rejected.value.code == "FORWARD_REPORT_REJECTED"
        with pytest.raises(StrategySignalApiError) as not_json:
            await service.import_report(b"[1, 2]")
        assert not_json.value.code == "FORWARD_REPORT_NOT_JSON"

    try:
        asyncio.run(check())
        with client_for(research, allowed_origin=ORIGIN) as client:
            client.app.state.forward_service = service
            listed = client.get("/api/research/forward/verdicts")
            assert listed.status_code == 200, listed.text
            assert listed.json()["items"]
            no_origin = client.post(
                "/api/research/forward/verdicts",
                content=body,
                headers={"content-type": "application/json"},
            )
            assert no_origin.status_code == 403
            saved = client.post(
                "/api/research/forward/verdicts",
                content=body,
                headers={"content-type": "application/json", "origin": ORIGIN},
            )
            assert saved.status_code == 200, saved.text
            assert saved.json()["report_sha256"] == sha256(body).hexdigest()
            unknown = client.get("/api/research/forward/range-reversion-4h?version=2")
            assert unknown.status_code == 404
            # No 1d snapshots are persisted for this fixture: fail closed.
            missing = client.get("/api/research/forward/trend-daily-regime")
            assert missing.status_code == 422
            assert missing.json()["code"] in {
                "FORWARD_SNAPSHOT_UNAVAILABLE",
                "FORWARD_SNAPSHOT_NOT_VALID",
                "FORWARD_HISTORY_INSUFFICIENT",
            }
    finally:
        asyncio.run(engine.dispose())


def test_snapshot_windows_list_persisted_snapshots(persisted_service):
    research, _, repository, now = persisted_service
    with client_for(research) as client:
        response = client.post(
            f"/api/research/spot/{INSTRUMENT}/refresh",
            json=refresh_body(timeframe="1m", limit=50, now=now),
        )
    assert response.status_code == 200, response.text
    windows = asyncio.run(
        repository.snapshot_windows(
            instrument_id=INSTRUMENT, timeframe="1m", since=now - timedelta(days=1)
        )
    )
    assert windows and windows[0][1] == 50
    assert windows == tuple(sorted(windows, reverse=True))
    assert windows[0][0].tzinfo is not None


def test_carry_and_gold_verdicts_are_stored_and_listed(fresh_database, tmp_path):
    """RV1 (#621): SYNTHETIC carry and gold reports import as C-109v2."""
    from test_protocol_verdict import carry_report, gold_report

    engine = create_async_engine(fresh_database, poolclass=NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    stamp = datetime.now(UTC)
    service = ForwardService(sessions, clock=lambda: stamp)
    # Unique synthetic bytes so reruns against a retained database differ.
    carry = json.dumps(
        carry_report(tmp_path, margin_retrieved_at=stamp), sort_keys=True
    ).encode()
    gold = dict(gold_report(), created_at=stamp.isoformat())
    gold_body = json.dumps(gold, sort_keys=True).encode()

    async def check():
        first, again = await asyncio.gather(
            service.import_report(carry), service.import_report(carry)
        )
        assert first == again
        first = first[0]
        assert first.schema_version == "2"
        assert first.report_sha256 == sha256(carry).hexdigest()
        stored_gold, _ = await service.import_report(gold_body)
        listed = await service.protocol_verdicts()
        assert first in listed and stored_gold in listed
        assert first not in await service.verdicts()

    try:
        asyncio.run(check())
    finally:
        asyncio.run(engine.dispose())


async def _count(sessions, version: str) -> int:
    from trading_platform_api.lineage.tables import records

    async with sessions() as session:
        return int(
            await session.scalar(
                select(func.count()).where(
                    records.c.contract_id == "C-109", records.c.version == version
                )
            )
        )


def test_hurdles_attach_once_and_a_different_file_is_refused(
    fresh_database, persisted_service, tmp_path
):
    """FW1 item 3 (#638), SYNTHETIC reports: verdicts imported before C-109v3
    show the Unavailable text; re-importing the same bytes attaches the hurdles
    once; a different file for the same study and candidate is refused."""
    from test_protocol_verdict import carry_report, gold_report
    from trading_platform_api.lineage.store import SqlAlchemyLineageStore
    from trading_platform_api.research.protocol_verdict import (
        protocol_verdict_from_report,
    )
    from trading_platform_api.research.study_verdict import (
        verdict_record_from_report,
    )
    from trading_platform_api.research.verdict_hurdles import (
        UNAVAILABLE_TEXT,
        hurdle_rows,
    )

    research, _, _, now = persisted_service
    engine = create_async_engine(fresh_database, poolclass=NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    service = ForwardService(sessions, clock=lambda: now)
    old = now - timedelta(days=3)
    spot = report()
    spot_body = json.dumps(spot, sort_keys=True).encode()
    carry = carry_report(tmp_path)
    carry_body = json.dumps(carry, sort_keys=True).encode()

    async def legacy():
        # Verdicts stored before schema 3 existed: no hurdles record.
        async with sessions.begin() as session:
            store = SqlAlchemyLineageStore(session)
            await store.append(
                verdict_record_from_report(
                    spot, report_sha256=sha256(spot_body).hexdigest(), recorded_at=old
                )
            )
            await store.append(
                protocol_verdict_from_report(
                    carry, report_sha256=sha256(carry_body).hexdigest(), recorded_at=old
                )
            )

    def listed(client):
        response = client.get("/api/research/forward/verdicts")
        assert response.status_code == 200, response.text
        return response.json()

    try:
        asyncio.run(legacy())
        with client_for(research, allowed_origin=ORIGIN) as client:
            client.app.state.forward_service = service
            before = listed(client)
            for item in (*before["items"], *before["protocol_verdicts"]):
                assert item["hurdles"] is None
                assert item["hurdles_unavailable"] == UNAVAILABLE_TEXT

            async def reimport():
                first, again = await asyncio.gather(
                    service.import_report(spot_body), service.import_report(spot_body)
                )
                assert first == again
                verdict, hurdles = first
                assert verdict.recorded_at == old  # the existing verdict, kept
                assert hurdles.verdict_id == verdict.verdict_id
                assert hurdles.rows == hurdle_rows(spot)
                carry_verdict, carry_hurdles = await service.import_report(carry_body)
                assert carry_verdict.recorded_at == old
                assert carry_hurdles.rows == hurdle_rows(carry)
                counts = [await _count(sessions, v) for v in ("1", "2", "3")]
                assert counts == [1, 1, 2]
                # A third import of the same bytes appends nothing.
                assert await service.import_report(spot_body) == first
                assert [await _count(sessions, v) for v in ("1", "2", "3")] == counts

            asyncio.run(reimport())
            after = listed(client)
            (item,) = after["items"]
            assert item["hurdles_unavailable"] is None
            assert {row["hurdle"] for row in item["hurdles"]} >= {
                "MIN_TRADES",
                "BEATS_CASH",
                "POSITIVE_WINDOWS",
            }
            beats_cash = next(r for r in item["hurdles"] if r["hurdle"] == "BEATS_CASH")
            assert beats_cash["met"] is False  # DOES_NOT_BEAT_CASH in the report
            (carried,) = after["protocol_verdicts"]
            assert carried["hurdles"] and carried["timeframe"] == "1h"

            # A different file for the same study and candidate is refused.
            other = json.dumps(
                report(created_at="2026-11-27T20:00:00Z"), sort_keys=True
            ).encode()
            refused = client.post(
                "/api/research/forward/verdicts",
                content=other,
                headers={"content-type": "application/json", "origin": ORIGIN},
            )
            assert refused.status_code == 422, refused.text
            body = refused.json()
            assert body["code"] == "FORWARD_REPORT_DIFFERENT_FILE_FOR_SAME_STUDY"
            assert sha256(spot_body).hexdigest() in body["detail"]
            other_carry = json.dumps(
                carry_report(tmp_path, margin_retrieved_at=now), sort_keys=True
            ).encode()
            with pytest.raises(StrategySignalApiError) as carry_refused:
                asyncio.run(service.import_report(other_carry))
            assert (
                carry_refused.value.code
                == "FORWARD_REPORT_DIFFERENT_FILE_FOR_SAME_STUDY"
            )
            assert [asyncio.run(_count(sessions, v)) for v in ("1", "2", "3")] == [
                1,
                1,
                2,
            ]

            # A new study's report: verdict and hurdles in one import.
            gold_body = json.dumps(gold_report(), sort_keys=True).encode()
            saved = client.post(
                "/api/research/forward/verdicts",
                content=gold_body,
                headers={"content-type": "application/json", "origin": ORIGIN},
            )
            assert saved.status_code == 200, saved.text
            assert saved.json()["hurdles_unavailable"] is None
            assert len(saved.json()["hurdles"]) == 3 * 7
            assert [asyncio.run(_count(sessions, v)) for v in ("1", "2", "3")] == [
                1,
                2,
                3,
            ]
    finally:
        asyncio.run(engine.dispose())
