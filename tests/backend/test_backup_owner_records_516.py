"""E8 (#516): the encrypted backup holds, and the drill proves, the owner's records.

Real disposable PostgreSQL; candles come from the SYNTHETIC provider fixture and
every decision and signal below is synthetic.
"""

import asyncio
import base64
import json
import os
import sys
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from test_spot_research_api import INSTRUMENT, client_for, refresh_body
from test_spot_research_api import persisted_service as persisted_service
from trading_platform_api.journal_api import JournalService, SnapshotJournalRequest
from trading_platform_api.lineage import local_backup_cli as cli
from trading_platform_api.lineage.backups import BackupLimits
from trading_platform_api.lineage.local_backups import LocalBackupError


def run_sql(database_url: str, *statements: str, autocommit: bool = False) -> None:
    async def go() -> None:
        engine = create_async_engine(database_url)
        if autocommit:
            engine = engine.execution_options(isolation_level="AUTOCOMMIT")
        try:
            async with engine.connect() as connection:
                for statement in statements:
                    await connection.execute(text(statement))
                await connection.commit()
        finally:
            await engine.dispose()

    asyncio.run(go())


@pytest.fixture
def database_url(monkeypatch):
    """A source database of its own, so no other test sees these rows."""
    value = os.environ.get("LINEAGE_TEST_DATABASE_URL")
    if not value:
        pytest.skip("Real PostgreSQL requires LINEAGE_TEST_DATABASE_URL (Product CI).")
    server = make_url(value)
    assert server.host in ("127.0.0.1", "localhost")
    name = f"backup_owner_source_{uuid4().hex[:8]}"
    url = server.set(database=name).render_as_string(hide_password=False)
    run_sql(value, f"CREATE DATABASE {name}", autocommit=True)
    try:
        monkeypatch.setenv("DATABASE_URL", url)
        command.upgrade(Config("apps/api/alembic.ini"), "head")
        yield url
    finally:
        run_sql(value, f"DROP DATABASE {name} WITH (FORCE)", autocommit=True)


@pytest.fixture
def backup_settings(database_url, tmp_path, monkeypatch) -> str:
    """Source = the test database; the drill creates and drops its own target."""
    url = make_url(database_url)
    target = f"trading_restore_owner_{uuid4().hex[:8]}"
    service = tmp_path / "pg_service.conf"
    service.write_text(
        "".join(
            f"[{name}]\nhost=127.0.0.1\nport={url.port or 5432}\n"
            f"dbname={database}\nuser={url.username or 'postgres'}\n\n"
            for name, database in (("source", url.database), (target, target))
        ),
        encoding="utf-8",
    )
    service.chmod(0o600)
    for name, value in {
        "TRADING_PLATFORM_PG_SERVICE_FILE": str(service),
        "TRADING_PLATFORM_PG_DUMP_SERVICE": "source",
        "TRADING_PLATFORM_PG_RESTORE_SERVICE": target,
        "TRADING_PLATFORM_LOCAL_ARCHIVE_ROOT": str(tmp_path / "archive"),
        "TRADING_PLATFORM_LOCAL_BACKUP_ROOT": str(tmp_path / "backup"),
        "TRADING_PLATFORM_LOCAL_ENCRYPTION_ACTIVE_KEY_ID": "ci",
        "TRADING_PLATFORM_LOCAL_ENCRYPTION_KEYS_JSON": json.dumps(
            {"ci": base64.b64encode(b"\x19" * 32).decode("ascii")}
        ),
    }.items():
        monkeypatch.setenv(name, value)
    return target


def practice_decision(now: datetime) -> tuple[str, str]:
    signal, at = uuid4(), now.isoformat()
    return (
        "INSERT INTO practice_signals VALUES "
        f"('{signal}', 'synthetic-v1', 'S1', 'BTCUSDT', '15m', 'LONG', '{at}', "
        f"'{at}', 3, '{{}}', '{'a' * 64}')",
        "INSERT INTO practice_signal_decisions VALUES "
        f"('{uuid4()}', '{signal}', 'SKIP', 'synthetic', 'ACTIVE', '{at}')",
    )


def test_backup_and_drill_cover_the_owner_records(
    database_url, persisted_service, backup_settings, monkeypatch
) -> None:
    research, _, repository, now = persisted_service
    ticks = iter(range(1_000, 100_000, 100))
    research.monotonic = lambda: float(next(ticks))  # no refresh rate limit
    viewed = None
    with client_for(research) as client:
        # Two 501-candle snapshots already exceed the store's 2000-record budget.
        for timeframe in ("1h", "4h"):
            response = client.post(
                f"/api/research/spot/{INSTRUMENT}/refresh",
                json=refresh_body(timeframe=timeframe, limit=501, now=now),
            )
            assert response.status_code == 200, response.text
            viewed = response.json()
    assert viewed is not None
    journal = JournalService(
        repository._session_factory, clock=lambda: now, research=research
    )

    def decide() -> None:
        request = SnapshotJournalRequest.model_validate(
            {
                "request_id": str(uuid4()),
                "instrument_id": INSTRUMENT,
                "timeframe": "4h",
                "snapshot_id": viewed["snapshot_id"],
                "quality_report_id": viewed["data_quality"]["report_id"],
                "declared_action": "ABSTAIN",
                "declared_at": now.isoformat(),
                "note": "synthetic",
            }
        )
        asyncio.run(journal.save_snapshot(request))

    decide()
    run_sql(database_url, *practice_decision(now))

    key, digest = asyncio.run(cli._backup())
    restored_digest, database, checks = asyncio.run(cli._restore_drill(key))
    assert (restored_digest, database) == (digest, backup_settings)
    assert checks.resolved_c001 >= 501  # one whole snapshot's graph
    # The decision, its links and request row; the practice signal and decision.
    assert checks.owner_records >= 5
    assert checks.owner_records_not_in_backup == 0

    # Recorded after the backup: the drill still passes and says so.
    decide()
    run_sql(database_url, *practice_decision(now + timedelta(minutes=1)))
    later = asyncio.run(cli._restore_drill(key))[2]
    assert later.owner_records == checks.owner_records
    assert later.owner_records_not_in_backup >= 5

    # A changed restored decision, or a damaged document, fails the drill.
    real_restore = cli._restore
    target_url = (
        make_url(database_url)
        .set(database=backup_settings)
        .render_as_string(hide_password=False)
    )
    for change, message in (
        (
            (
                "ALTER TABLE practice_signal_decisions DISABLE TRIGGER USER",
                "UPDATE practice_signal_decisions SET choice = 'FOLLOW'",
            ),
            "owner records differ",
        ),
        (
            (
                "ALTER TABLE lineage_records DISABLE TRIGGER USER",
                "UPDATE lineage_records SET document = document || ' ' "
                "WHERE contract_id = 'C-107'",
            ),
            "digest check",
        ),
    ):

        async def tampered(object_key: str, change=change) -> str:
            result = await real_restore(object_key)
            await asyncio.to_thread(run_sql, target_url, *change)
            return result

        monkeypatch.setattr(cli, "_restore", tampered)
        with pytest.raises(LocalBackupError, match=message):
            asyncio.run(cli._restore_drill(key))
    # Every drill removed its own database.
    assert asyncio.run(cli._database_identity(backup_settings)) == (False, None)


def test_the_command_bound_is_larger_than_the_library_default(
    monkeypatch, capsys
) -> None:
    assert cli._LIMITS.max_bundle_bytes == 1024**3 > BackupLimits().max_bundle_bytes

    async def too_large() -> tuple[str, str]:
        raise cli.BackupBundleError("Backup exceeds the configured byte limit.")

    monkeypatch.setattr(cli, "_backup", too_large)
    monkeypatch.setattr(sys, "argv", ["local_backup_cli", "backup"])
    with pytest.raises(SystemExit) as failure:
        cli.main()
    assert failure.value.code == 2
    assert "exceeds the configured byte limit" in capsys.readouterr().err
