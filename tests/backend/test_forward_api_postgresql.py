"""Real PostgreSQL checkpoint for C-109 verdict import and the forward API.

Every report here is a SYNTHETIC fixture; no real study result is represented.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest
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


def test_verdict_import_is_idempotent_and_drives_the_forward_api(
    database_url, persisted_service
):
    research, _, _, now = persisted_service
    engine = create_async_engine(database_url, poolclass=NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    # A unique synthetic report so reruns against a retained database differ.
    body = json.dumps(report(created_at=now.isoformat()), sort_keys=True).encode()
    service = ForwardService(sessions, clock=lambda: now)

    async def check():
        first, concurrent = await asyncio.gather(
            service.import_report(body), service.import_report(body)
        )
        assert first == concurrent
        assert first.report_sha256 == sha256(body).hexdigest()
        later = ForwardService(sessions, clock=lambda: datetime(2030, 1, 1, tzinfo=UTC))
        assert await later.import_report(body) == first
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


def test_carry_and_gold_verdicts_are_stored_and_listed(database_url, tmp_path):
    """RV1 (#621): SYNTHETIC carry and gold reports import as C-109v2."""
    from test_protocol_verdict import carry_report, gold_report

    engine = create_async_engine(database_url, poolclass=NullPool)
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
        assert first == again and first.schema_version == "2"
        assert first.report_sha256 == sha256(carry).hexdigest()
        stored_gold = await service.import_report(gold_body)
        listed = await service.protocol_verdicts()
        assert first in listed and stored_gold in listed
        assert first not in await service.verdicts()

    try:
        asyncio.run(check())
    finally:
        asyncio.run(engine.dispose())
