"""4h and 1d refreshes store only new or changed candles (E14, #516).

``owner-answer:reuse-candles-4h-1d``: every answer stays the same on the same
data. The same SYNTHETIC history is refreshed into two new databases, with the
reuse on and off and the same made-up ids and clock, and the answers compared.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_backup_owner_records_516 import backup_settings as backup_settings
from test_backup_owner_records_516 import database_url as database_url
from test_backup_owner_records_516 import practice_decision, run_sql
from test_desk_reads_516 import Exchange, connected, refresh, spot_service, window
from test_spot_research_api import client_for
from test_study_verdict import report
from trading_platform_api import spot_research as module
from trading_platform_api.forward_api import ForwardService, c2_records
from trading_platform_api.lineage import local_backup_cli as cli
from trading_platform_api.lineage.policy import PERSONAL_SPOT_INSTRUMENTS
from trading_platform_api.market_data import quality
from trading_platform_api.market_data.binance_spot import adapter
from trading_platform_api.research.strategy import RangeReversion4h
from trading_platform_api.signal_engine_api import run_signal_engine
from trading_platform_api.signal_store import SignalStore

START = datetime(2026, 12, 17, 20, 0, 31, tzinfo=UTC)
MIDNIGHT = START + timedelta(hours=4)
PAIRS = sorted(PERSONAL_SPOT_INSTRUMENTS)
BTC = "BTC-USDT-SPOT"
CORRECTED = datetime(2026, 12, 10, tzinfo=UTC)  # a candle Binance changes later
LIMIT = 260
# Of a reused candle, only its ids and these facts of its first receipt differ.
RECEIPT = ("retrieval_time", "availability_time", "content_sha256")


def corrected(rows: list[list[Any]]) -> list[list[Any]]:
    for row in rows:
        # 7.5 is sent as Binance sends it; only the corrected candle differs.
        changed = row[0] == int(CORRECTED.timestamp()) * 1000
        row[5] = "8.50000000" if changed else "7.50000000"
    return rows


async def history(sessions: Any, *, limit: int = LIMIT) -> dict[str, bytes]:
    """Two closes of every pair, the engine after each, then every answer."""
    clock, exchange = [START], Exchange()
    spot = spot_service(sessions, clock, exchange)
    forward = ForwardService(sessions, clock=lambda: clock[0])
    store = SignalStore(sessions)
    for made in (report(), report(RangeReversion4h(), timeframe="4h")):
        await forward.import_report(json.dumps(made, sort_keys=True).encode())
    found: dict[str, bytes] = {}
    for moment in (START, MIDNIGHT):
        clock[0] = moment
        for timeframe in ("4h", "1d"):
            for pair in (*PAIRS, *(["PAXG-USDT-SPOT"] if timeframe == "1d" else [])):
                reply = await spot.refresh(
                    instrument_id=pair,
                    body=window(timeframe, moment, limit),
                    correlation_id=str(UUID(int=7)),
                    is_disconnected=connected,
                )
                if pair == BTC:
                    found[f"refresh {timeframe} {moment}"] = json.dumps(reply).encode()
        ran = await run_signal_engine(
            spot, forward, store, now=clock[0], correlation_id=str(UUID(int=7))
        )
        found[f"engine {moment}"] = json.dumps(ran, default=str).encode()
        exchange.edit = corrected
    c2 = await c2_records(spot, now=MIDNIGHT, correlation_id=None)
    found["c2"] = json.dumps(c2).encode()
    app: Any = client_for(spot).app
    app.state.signal_store, app.state.forward_service = store, forward
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        for path in (
            "/api/signals",
            "/api/research/forward/verdicts",
            "/api/research/forward/trend-daily-regime",
            "/api/research/forward/range-reversion-4h",
            *(
                f"/api/research/spot/{BTC}/strategy-markers?timeframe={timeframe}"
                f"&limit=501&strategy={strategy}&version=1"
                for timeframe, strategy in (
                    ("4h", "range-reversion-4h"),
                    ("1d", "trend-daily-regime"),
                )
            ),
            *(
                f"/api/research/spot/{pair}/candles?timeframe={timeframe}&limit=501{at}"
                for pair in (BTC, "XRP-USDT-SPOT")
                for timeframe in ("4h", "1d")
                for at in ("", "&as_of=2026-12-17T20:01:00Z")
            ),
        ):
            answer = await client.get(
                path, headers={"X-Correlation-ID": str(UUID(int=7))}
            )
            assert answer.status_code == 200, f"{path} {answer.text}"
            found[path] = answer.content
    return found


def named(body: bytes) -> tuple[str, dict[str, Any]]:
    """The answer with each candle's ids written as its open time, and its
    sources' receipt facts taken out."""
    payload = json.loads(body)
    ids = {
        candle[key]: f"{key} of {candle['open_time']}"
        for candle in payload["candles"]
        for key in ("market_data_id", "source_record_id")
    }
    receipts = {}
    for source in payload["lineage"]["sources"]:
        name = ids[source["source_record_id"]]
        receipts[name] = {key: source.pop(key) for key in RECEIPT}
    # An evidence id is computed from its candles' ids: number it by its place.
    plain = re.sub(
        r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",
        lambda hit: ids.setdefault(hit.group(), f"id {len(ids)}"),
        json.dumps(payload, indent=1),
    )
    return plain, receipts


def database(url: str, work: Callable[[Any], Any]) -> Any:
    async def go() -> Any:
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            return await work(async_sessionmaker(engine, expire_on_commit=False))
        finally:
            await engine.dispose()

    return asyncio.run(go())


async def counts(sessions: Any) -> dict[str, int]:
    async with sessions() as session:
        rows = await session.execute(
            text("SELECT contract_id, count(*) FROM lineage_records GROUP BY 1")
        )
        return {contract: int(number) for contract, number in rows}


def same_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    for place in (adapter, quality, module):
        numbers = count()
        monkeypatch.setattr(
            place,
            "uuid4",
            lambda place=place, numbers=numbers: uuid5(
                NAMESPACE_URL, f"{place.__name__} {next(numbers)}"
            ),
        )


def test_answers_are_the_same_and_unchanged_candles_are_stored_once(
    database_url: str, backup_settings: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = f"reuse_off_{uuid4().hex[:8]}"
    whole_url = (
        make_url(database_url).set(database=other).render_as_string(hide_password=False)
    )
    run_sql(
        database_url,
        f"CREATE DATABASE {other} TEMPLATE {make_url(database_url).database}",
        autocommit=True,
    )
    try:
        with monkeypatch.context() as patch:
            same_ids(patch)
            patch.setattr(module, "REUSED_TIMEFRAMES", frozenset())
            before = database(whole_url, history)
            stored_before = database(whole_url, counts)
        with monkeypatch.context() as patch:
            same_ids(patch)
            after = database(database_url, history)
            stored_after = database(database_url, counts)
    finally:
        run_sql(database_url, f"DROP DATABASE {other} WITH (FORCE)", autocommit=True)

    assert list(before) == list(after)
    for path in before:
        if "/candles?" not in path and not path.startswith("refresh"):
            assert after[path] == before[path], path  # byte for byte
            continue
        old, old_receipts = named(before[path])
        new, new_receipts = named(after[path])
        assert new == old, path
        differ = {
            name for name in old_receipts if old_receipts[name] != new_receipts[name]
        }
        if "as_of" in path or str(START) in path:  # the first snapshot
            assert after[path] == before[path]
        else:
            # Every candle but the new one and the corrected one.
            assert len(differ) == LIMIT - 2

    # 11 series, two closes: one new candle each, plus the corrected one.
    records = 11 * (LIMIT + 2)
    assert stored_before["C-001"] == stored_before["C-091"] == 22 * LIMIT
    assert stored_after["C-001"] == stored_after["C-091"] == records
    for contract in ("C-002", "C-003", "C-109", "C-110"):
        assert stored_after[contract] == stored_before[contract] > 0

    # The backup drill reads a whole reused window back and compares decisions.
    run_sql(database_url, *practice_decision(MIDNIGHT))
    key, digest = asyncio.run(cli._backup())
    restored, _, checks = asyncio.run(cli._restore_drill(key))
    assert restored == digest and checks.resolved_c001 >= LIMIT
    assert checks.owner_records > 2 and checks.owner_records_not_in_backup == 0


def test_a_stored_window_that_does_not_verify_is_not_reused(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock, warned = [START], []
    monkeypatch.setattr(module._LOG, "warning", lambda *args: warned.append(args))

    async def once(sessions: Any) -> dict[str, int]:
        await refresh(spot_service(sessions, clock, Exchange()), BTC, "4h", 30)
        return await counts(sessions)

    assert database(database_url, once)["C-001"] == 30
    run_sql(
        database_url,
        "ALTER TABLE lineage_market_payloads DISABLE TRIGGER USER",
        "UPDATE lineage_market_payloads SET document = replace(document, '7.5', '7.6')",
        "ALTER TABLE lineage_market_payloads ENABLE TRIGGER USER",
    )
    clock[0] = MIDNIGHT
    assert database(database_url, once)["C-001"] == 60  # a full copy, as before
    assert warned[0][0].startswith("stored_candles_not_reused") and len(warned) == 1
