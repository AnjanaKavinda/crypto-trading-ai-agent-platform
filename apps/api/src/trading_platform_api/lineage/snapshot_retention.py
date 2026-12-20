"""Thins old routine 15m and 1h Spot snapshots (#516, retention-in-principle).

The desk refresh stores a new 501-candle snapshot per pair after every 15m and 1h
close. Nearly all of its size is the list of candles it holds, not new candles.

**Rule.** A 15m or 1h snapshot is removed only when all of this is true:

- it is older than 14 days, by its own time and by when it was stored;
- it is not the last one of its UTC day for that pair and timeframe;
- nothing refers to it or to its quality report: no lineage link, and no mention
  of either id in any other stored record or table. New tables are searched too;
- no 15m/1h Spot signal of that pair and timeframe names an unknown snapshot.

Only the snapshot, its quality report and their links are removed. Candles and
their sources, and every 4h, 1d or other snapshot, are never touched.

Dry run by default, in a read-only transaction. A real run needs ``--delete
--confirm-retained-project spot-research`` and is one transaction: it blocks new
writes, works the plan out again, lifts the append-only guards of three tables,
deletes, and puts the guards back. Foreign keys stay enforced throughout. Any
error or unexpected count rolls everything back, guards included.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from trading_platform_api.persistence.config import load_database_settings

RETAINED_PROJECT = "spot-research"
TIMEFRAMES = ("15m", "1h")
KEEP_ALL = timedelta(days=14)

_UUID = "[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
# Not searched for mentions: candles and their bookkeeping, the links (read
# exactly instead) and the snapshot list itself. Every other table is searched.
_NOT_SEARCHED = {
    "alembic_version",
    "lineage_archive_members",
    "lineage_archive_objects",
    "lineage_links",
    "lineage_market_payloads",
    "lineage_payload_events",
    "spot_research_snapshots",
}
_GUARDS = (
    ("lineage_links", "lineage_links_immutable"),
    ("spot_research_snapshots", "spot_research_snapshots_immutable"),
    ("lineage_records", "lineage_records_delete_guard"),
)


class RetentionError(RuntimeError):
    """The run was refused or undone; nothing was removed."""


@dataclass
class Group:
    """One pair and timeframe."""

    stored: int = 0
    recent: int = 0
    last_of_day: int = 0
    referenced: int = 0
    unresolved: int = 0
    remove: int = 0
    bytes: int = 0


@dataclass
class Plan:
    cutoff: datetime
    groups: dict[tuple[str, str], Group] = field(
        default_factory=lambda: defaultdict(Group)
    )
    snapshots: list[str] = field(default_factory=list)
    reports: list[str] = field(default_factory=list)
    links: int = 0
    link_bytes: int = 0
    index_factor: float = 1.0  # size of the links table with its index, over without

    @property
    def bytes(self) -> int:
        return sum(group.bytes for group in self.groups.values())


async def _mentioned_ids(connection: AsyncConnection) -> set[str]:
    """Every id written anywhere outside the routine snapshots themselves."""
    tables = await connection.scalars(
        text(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n"
            " ON n.oid = c.relnamespace"
            " WHERE c.relkind IN ('r', 'p') AND n.nspname = 'public'"
        )
    )
    found: set[str] = set()
    for table in sorted(set(tables) - _NOT_SEARCHED):
        where = ""
        if table == "lineage_records":
            where = (
                "WHERE contract_id NOT IN ('C-001', 'C-091')"
                " AND NOT (contract_id IN ('C-002', 'C-003') AND version = '1')"
            )
        found.update(
            await connection.scalars(
                text(
                    "SELECT DISTINCT lower(hit[1]) FROM"
                    f' (SELECT item::text AS body FROM "{table}" item {where}) rows,'
                    " LATERAL regexp_matches(body, :uuid, 'g') hit"
                ),
                {"uuid": f"({_UUID})"},
            )
        )
    return found


async def _unresolved(connection: AsyncConnection) -> set[tuple[str, str]]:
    """Pairs and timeframes where a signal's own snapshot cannot be found."""
    rows = await connection.execute(
        text(
            "SELECT DISTINCT body ->> 'symbol', body ->> 'timeframe' FROM"
            " (SELECT document::jsonb -> 'payload' AS body FROM lineage_records"
            "  WHERE contract_id = 'C-110') signals"
            " WHERE body ->> 'market' = 'spot' AND body ->> 'timeframe' = ANY(:tf)"
            " AND NOT EXISTS (SELECT 1 FROM spot_research_snapshots s"
            "  WHERE s.snapshot_id = body ->> 'snapshot_id')"
        ),
        {"tf": list(TIMEFRAMES)},
    )
    return {(symbol, timeframe) for symbol, timeframe in rows}


async def build_plan(connection: AsyncConnection, now: datetime) -> Plan:
    """What the rule removes; reads only."""
    damaged = await connection.scalar(
        text(
            "SELECT count(*) FROM lineage_records WHERE contract_id BETWEEN 'C-107'"
            " AND 'C-112' AND encode(sha256(convert_to(document, 'UTF8')), 'hex')"
            " IS DISTINCT FROM document_sha256"
        )
    )
    if damaged:
        raise RetentionError(
            f"{damaged} decision, outcome, verdict or signal record(s) fail their"
            " digest check, so what they refer to is not certain."
        )
    plan = Plan(cutoff=now - KEEP_ALL)
    rows = (
        await connection.execute(
            text(
                "SELECT snapshot_id, report_id, instrument_id, timeframe,"
                " greatest(as_of, created_at) AS newest, row_number() OVER ("
                "  PARTITION BY instrument_id, timeframe,"
                "   (as_of AT TIME ZONE 'UTC')::date"
                "  ORDER BY as_of DESC, snapshot_id DESC) AS place"
                " FROM spot_research_snapshots WHERE timeframe = ANY(:tf)"
                " ORDER BY instrument_id, timeframe, as_of"
            ),
            {"tf": list(TIMEFRAMES)},
        )
    ).all()
    # A quality report's own link to its snapshot is the only expected one.
    own = {(row.report_id, row.snapshot_id) for row in rows}
    linked = {
        link.target_record_id
        for link in await connection.execute(
            text(
                "SELECT contract_id, record_id, version, target_record_id"
                " FROM lineage_links WHERE target_contract_id IN ('C-002', 'C-003')"
            )
        )
        if (link.contract_id, link.version) != ("C-003", "1")
        or (link.record_id, link.target_record_id) not in own
    }
    used = linked | await _mentioned_ids(connection)
    unresolved = await _unresolved(connection)
    removed: dict[str, Group] = {}
    for row in rows:
        group = plan.groups[(row.instrument_id, row.timeframe)]
        group.stored += 1
        symbol = row.instrument_id.removesuffix("-SPOT").replace("-", "")
        if row.newest >= plan.cutoff:
            group.recent += 1
        elif row.place == 1:
            group.last_of_day += 1
        elif row.snapshot_id in used or row.report_id in used:
            group.referenced += 1
        elif (symbol, row.timeframe) in unresolved:
            group.unresolved += 1
        else:
            group.remove += 1
            plan.snapshots.append(row.snapshot_id)
            plan.reports.append(row.report_id)
            removed[row.snapshot_id] = removed[row.report_id] = group
    if not plan.snapshots:
        return plan
    for size in await connection.execute(
        text(
            "SELECT record_id, sum(pg_column_size(item.*)) AS bytes, 0 AS links"
            " FROM lineage_records item WHERE contract_id IN ('C-002', 'C-003')"
            "  AND version = '1' AND record_id = ANY(:ids) GROUP BY 1"
            " UNION ALL SELECT record_id, sum(pg_column_size(item.*)), count(*)"
            " FROM lineage_links item WHERE contract_id IN ('C-002', 'C-003')"
            "  AND version = '1' AND record_id = ANY(:ids) GROUP BY 1"
            " UNION ALL SELECT snapshot_id, pg_column_size(item.*), 0"
            " FROM spot_research_snapshots item WHERE snapshot_id = ANY(:ids)"
        ),
        {"ids": plan.snapshots + plan.reports},
    ):
        removed[size.record_id].bytes += int(size.bytes)
        plan.links += size.links
        plan.link_bytes += int(size.bytes) if size.links else 0
    plan.index_factor = float(
        await connection.scalar(
            text(
                "SELECT pg_total_relation_size('lineage_links')::float8"
                " / greatest(pg_relation_size('lineage_links'), 1)"
            )
        )
        or 1.0
    )
    return plan


async def _delete(connection: AsyncConnection, plan: Plan) -> None:
    ids = {"snapshots": plan.snapshots, "reports": plan.reports}
    for table, guard in _GUARDS:
        await connection.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER {guard}"))
    counts: Counter[str] = Counter()
    for name, statement in (
        (
            "links",
            "DELETE FROM lineage_links WHERE version = '1' AND ((contract_id = 'C-002'"
            " AND record_id = ANY(:snapshots)) OR (contract_id = 'C-003'"
            " AND record_id = ANY(:reports)))",
        ),
        (
            "snapshots",
            "DELETE FROM spot_research_snapshots WHERE snapshot_id = ANY(:snapshots)"
            " AND report_id = ANY(:reports)",
        ),
        # For this transaction only: the foreign key checks below look records up
        # by these columns, and without an index each check reads a whole table.
        ("", "CREATE INDEX retention_links ON lineage_links (target_record_id)"),
        ("", "CREATE INDEX retention_events ON lineage_payload_events (record_id)"),
        (
            "records",
            "DELETE FROM lineage_records WHERE version = '1' AND ((contract_id ="
            " 'C-002' AND record_id = ANY(:snapshots)) OR (contract_id = 'C-003'"
            " AND record_id = ANY(:reports)))",
        ),
        ("", "DROP INDEX retention_links"),
        ("", "DROP INDEX retention_events"),
    ):
        if name:
            counts[name] = (await connection.execute(text(statement), ids)).rowcount
        else:
            await connection.execute(text(statement))
    expected = {
        "links": plan.links,
        "snapshots": len(plan.snapshots),
        "records": len(plan.snapshots) + len(plan.reports),
    }
    if dict(counts) != expected:
        raise RetentionError(f"Removed {dict(counts)} but planned {expected}.")
    for table, guard in _GUARDS:
        await connection.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER {guard}"))


async def run_retention(
    database_url: str, *, now: datetime, delete: bool = False
) -> Plan:
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.connect() as connection, connection.begin():
            if not delete:
                await connection.execute(
                    text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                )
                return await build_plan(connection, now)
            # Reads go on; a refresh or a decision waits, so no new reference
            # can appear between the plan and the delete.
            await connection.execute(text("SET LOCAL lock_timeout = '30s'"))
            await connection.execute(
                text(
                    "LOCK TABLE lineage_records, lineage_links,"
                    " spot_research_snapshots IN SHARE ROW EXCLUSIVE MODE"
                )
            )
            plan = await build_plan(connection, now)
            if plan.snapshots:
                await _delete(connection, plan)
            return plan
    finally:
        await engine.dispose()


def render(plan: Plan, *, deleted: bool) -> str:
    verb = "removed" if deleted else "would remove"
    with_index = plan.bytes + plan.link_bytes * (plan.index_factor - 1)
    lines = [
        "REMOVED" if deleted else "DRY RUN - nothing was changed",
        f"15m and 1h Spot snapshots older than {plan.cutoff:%Y-%m-%d %H:%M} UTC;"
        " 4h, 1d and all candles are never touched.",
        "",
        f"{'pair':<16}{'tf':<5}{'stored':>8}{'<14 days':>10}{'day last':>10}"
        f"{'in use':>8}{'unclear':>9}{verb:>14}{'MB':>9}",
    ]
    for (pair, timeframe), g in sorted(plan.groups.items()):
        lines.append(
            f"{pair:<16}{timeframe:<5}{g.stored:>8}{g.recent:>10}{g.last_of_day:>10}"
            f"{g.referenced:>8}{g.unresolved:>9}{g.remove:>14}{g.bytes / 10**6:>9.1f}"
        )
    lines += [
        "",
        f"Total: {verb} {len(plan.snapshots)} snapshots ({plan.links} links),"
        f" {plan.bytes} bytes of rows,"
        f" about {with_index / 10**6:.1f} MB with indexes.",
    ]
    if deleted:
        lines.append(
            "The next backup is smaller at once. PostgreSQL reuses the freed space,"
            " so the database size stops growing for a while instead of dropping."
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m trading_platform_api.lineage.snapshot_retention",
        description="Show (default) or remove old routine 15m/1h Spot snapshots.",
    )
    parser.add_argument(
        "--delete", action="store_true", help="really remove them (default: dry run)"
    )
    parser.add_argument(
        "--confirm-retained-project",
        help=f"must be exactly {RETAINED_PROJECT} together with --delete",
    )
    arguments = parser.parse_args(argv)
    if arguments.delete != (arguments.confirm_retained_project == RETAINED_PROJECT):
        parser.error(
            f"--delete and --confirm-retained-project {RETAINED_PROJECT} are only"
            " accepted together; without both, run the dry run."
        )
    if (
        "DATABASE_URL" not in os.environ
        and os.environ.get("TRADING_PLATFORM_DOCKER_LOCAL") == "true"
    ):
        from trading_platform_api.docker_local import configure_database

        configure_database()
    try:
        plan = asyncio.run(
            run_retention(
                load_database_settings().database_url,
                now=datetime.now(UTC),
                delete=arguments.delete,
            )
        )
    except (RetentionError, SQLAlchemyError, OSError, ValueError) as exc:
        # A driver error can quote the statement or the address: name it only.
        reason = str(exc) if type(exc) is RetentionError else type(exc).__name__
        print(f"REFUSED - nothing was changed: {reason}", file=sys.stderr)
        return 2
    print(render(plan, deleted=arguments.delete))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
