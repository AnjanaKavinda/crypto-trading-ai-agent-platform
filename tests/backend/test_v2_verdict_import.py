"""Focused tests for the C-109 schema 4 import of V2 study verdicts (#662).

The report is a SYNTHETIC F-XS run on a short synthetic calendar (see
``test_xs_study``), relabelled with the approved protocol digest so the import
path can be exercised. No figure is an F-XS result; nothing runs the study
on real data.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_forward_api_postgresql import fresh_database as fresh_database
from test_lineage_postgresql import database_url as database_url
from test_xs_study import run, setup
from trading_platform_api.forward_api import ForwardService, verdict_view
from trading_platform_api.lineage.codec import decode, encode, key_for
from trading_platform_api.research.carry import digest
from trading_platform_api.research.v2_verdict_record import (
    V2StudyVerdictRecord,
    v2_verdict_from_report,
)
from trading_platform_api.research.verdict_hurdles import hurdles_record
from trading_platform_api.research.xs_trend import PROTOCOL
from trading_platform_api.strategy_api import StrategySignalApiError

NOW = datetime(2026, 12, 11, tzinfo=UTC)


def relabelled(report: dict) -> dict:
    """The SYNTHETIC run's report under the approved protocol digest."""
    body = json.loads(json.dumps(report))
    approved = json.loads(json.dumps(digest_ready(PROTOCOL.describe())))
    body["protocol"] = approved
    body["protocol_sha256"] = PROTOCOL.content_sha256
    body["provenance"]["protocol_sha256"] = PROTOCOL.content_sha256
    body.pop("report_sha256", None)
    body["report_sha256"] = digest(body)
    return body


def digest_ready(value):
    from trading_platform_api.research.report import _jsonable

    return _jsonable(value)


@pytest.fixture(scope="module")
def final_report(tmp_path_factory) -> dict:
    tmp = tmp_path_factory.mktemp("fxs")
    data, out, tiers = setup(tmp)
    run(data, out, tiers, "development")
    return relabelled(run(data, out, tiers, "holdout"))


def as_bytes(report: dict) -> bytes:
    return json.dumps(report, sort_keys=True).encode()


def test_record_rules_round_trip_and_hurdles(final_report: dict) -> None:
    raw = as_bytes(final_report)
    record = v2_verdict_from_report(
        final_report, report_sha256=sha256(raw).hexdigest(), recorded_at=NOW
    )
    assert record.schema_version == "4" and key_for(record).version == "4"
    assert decode(encode(record)) == record
    assert record.code_commit == "a" * 40 and record.ledger_n == 21
    assert record.deflated_sharpe_trials == 24
    assert {c.candidate_id for c in record.candidates} == {"XS-28", "XS-84", "XS-28v"}
    assert not record.actionable and not record.execution_authorized
    rows = hurdles_record(final_report, record, recorded_at=NOW).rows
    assert len(rows) == 33  # 8 D + 3 H hurdles for each of 3 candidates
    assert {r.data_set for r in rows} == {"development", "holdout"}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda r: r["verdicts"]["XS-28"].update(status="PASS"), "report_sha256"),
        (lambda r: r["provenance"].update(code_commit=None), "code commit"),
        (lambda r: r["provenance"].update(dirty=True), "modified tree"),
        (lambda r: r.update(protocol_sha256="0" * 64), "protocol digest"),
        (lambda r: r["holdout"].pop("candidates"), "holdout was not run"),
    ],
)
def test_import_fails_closed(final_report: dict, change, message: str) -> None:
    report = json.loads(json.dumps(final_report))
    change(report)
    if message not in ("report_sha256",):
        report.pop("report_sha256")
        report["report_sha256"] = digest(report)  # only the named defect remains
    with pytest.raises(ValueError, match=message):
        v2_verdict_from_report(report, report_sha256="1" * 64, recorded_at=NOW)


def test_an_unknown_v2_status_is_refused(final_report: dict) -> None:
    record = v2_verdict_from_report(
        final_report, report_sha256="1" * 64, recorded_at=NOW
    )
    with pytest.raises(ValueError, match="Unknown V2 verdict status"):
        V2StudyVerdictRecord(
            **{
                **{
                    f: getattr(record, f)
                    for f in (
                        "report_sha256",
                        "report_self_sha256",
                        "report_kind",
                        "protocol_id",
                        "protocol_version",
                        "protocol_sha256",
                        "code_commit",
                        "ledger_sha256",
                        "ledger_n",
                        "deflated_sharpe_trials",
                        "files",
                        "recorded_at",
                    )
                },
                "candidates": (
                    type(record.candidates[0])(
                        **{
                            **{
                                f: getattr(record.candidates[0], f)
                                for f in (
                                    "candidate_id",
                                    "strategy_id",
                                    "strategy_version",
                                    "strategy_sha256",
                                    "reasons",
                                )
                            },
                            "status": "INCONCLUSIVE",
                        }
                    ),
                ),
            }
        )


def test_postgresql_import_is_idempotent_listed_and_one_per_study(
    fresh_database, final_report: dict, tmp_path: Path
) -> None:
    engine = create_async_engine(fresh_database, poolclass=NullPool)
    service = ForwardService(
        async_sessionmaker(engine, expire_on_commit=False), clock=lambda: NOW
    )
    raw = as_bytes(final_report)

    async def check() -> None:
        first, hurdles = await service.import_report(raw)
        again, _ = await service.import_report(raw)
        assert first == again and type(first) is V2StudyVerdictRecord
        listed = await service.v2_verdicts()
        assert listed == [first]
        assert await service.protocol_verdicts() == []  # old lists unchanged
        served = verdict_view(first, (await service.hurdles())[first.verdict_id])
        assert served["code_commit"] == "a" * 40 and len(served["hurdles"]) == 33
        other = json.loads(raw)
        other["development"]["start"] = "SYNTHETIC-different-file"
        other.pop("report_sha256")
        other["report_sha256"] = digest(other)
        with pytest.raises(StrategySignalApiError) as failure:
            await service.import_report(as_bytes(other))
        assert failure.value.code == "FORWARD_REPORT_DIFFERENT_FILE_FOR_SAME_STUDY"
        await engine.dispose()

    asyncio.run(check())


def test_unavailable_is_a_v2_status(final_report: dict) -> None:
    """owner-answer:fxs-mark-gaps: UNAVAILABLE is stored, never actionable."""
    report = json.loads(json.dumps(final_report))
    report["verdicts"]["XS-84"].update(
        status="UNAVAILABLE", reason="MARK_GAP_WHILE_HELD"
    )
    report.pop("report_sha256")
    report["report_sha256"] = digest(report)
    record = v2_verdict_from_report(report, report_sha256="1" * 64, recorded_at=NOW)
    statuses = {c.candidate_id: c.status for c in record.candidates}
    assert statuses["XS-84"] == "UNAVAILABLE" and not record.actionable
