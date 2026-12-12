"""#674: importing IF1 (intraday-futures-v1) verdicts into Research results.

The report is a SYNTHETIC holdout-stage IF1 report in exactly the shape the
runner writes (``intraday_futures._holdout``): the frozen v1 protocol, its
binding, a development result and its digest, a holdout result, and one
verdict per test with its D and H hurdles. Every figure is invented; none is
IF1's result.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_forward_api_postgresql import fresh_database as fresh_database
from test_lineage_postgresql import database_url as database_url
from trading_platform_api.forward_api import ForwardService, verdict_view
from trading_platform_api.lineage.codec import decode, encode
from trading_platform_api.research.carry import digest
from trading_platform_api.research.intraday_futures import (
    PROTOCOL,
    development_hurdles,
    holdout_hurdles,
    verdict_for,
)
from trading_platform_api.research.protocol_verdict import (
    CODE_COMMIT_NOT_RECORDED,
    INTRADAY_FUTURES,
    protocol_verdict_from_report,
    report_kind,
    served_scope,
)
from trading_platform_api.research.report import _jsonable
from trading_platform_api.research.verdict_hurdles import hurdles_record
from trading_platform_api.strategy_api import StrategySignalApiError

NOW = datetime(2026, 12, 12, tzinfo=UTC)
TESTS = [f"{r}-{i}" for r in PROTOCOL.rules for i in PROTOCOL.timeframes]
FILES = ("funding", "klines_15m", "klines_1h", "mark_15m", "mark_1h")


def _set(trades: int, expectancy: str) -> dict:
    """SYNTHETIC set figures for one test (invented, not IF1's)."""
    return {
        "trades": trades,
        "expectancy": expectancy,
        "net_return": expectancy,
        "max_drawdown": "0.31",
        "bootstrap_lower_bound": "-0.002",
        "windows": [{"pnl_usdt": -1}, {"pnl_usdt": 2}],
    }


def if1_report(*, holdout: bool = True) -> dict:
    """A SYNTHETIC IF1 report, shaped as the runner writes it."""
    from decimal import Decimal

    def decimals(value: dict) -> dict:
        return {
            key: Decimal(item) if isinstance(item, str) else item
            for key, item in value.items()
        }

    development = {
        "status": "AVAILABLE",
        "tests": {
            t: {"costs_1x": _set(400, "-0.001"), "costs_1.5x": _set(400, "-0.002")}
            for t in TESTS
        },
    }
    report: dict = {
        "label": "RESEARCH_SIMULATION_ONLY",
        "protocol": _jsonable(asdict(PROTOCOL)),
        "binding": {
            "protocol_sha256": digest(asdict(PROTOCOL)),
            "margin_sha256": "c" * 64,
            "data_sha256": {
                symbol: {
                    name: sha256(f"{symbol}{name}".encode()).hexdigest()
                    for name in FILES
                }
                for symbol in PROTOCOL.symbols
            },
        },
        "development": _jsonable(development),
        "development_sha256": digest(development),
        "holdout": {"status": "NOT_RUN"},
        "verdicts": {},
    }
    if holdout:
        held = {t: {"costs_1x": _set(60, "-0.003")} for t in TESTS}
        report["holdout"] = {"status": "AVAILABLE", "tests": _jsonable(held)}
        verdicts = {}
        for t in TESTS:
            dev = development["tests"][t]
            hurdles = development_hurdles(
                decimals(dev["costs_1x"]), decimals(dev["costs_1.5x"])
            ) + holdout_hurdles(decimals(held[t]["costs_1x"]))
            verdicts[t] = {"verdict": verdict_for(hurdles), "hurdles": hurdles}
        report["verdicts"] = verdicts
        report["report_sha256"] = digest(report)
    return json.loads(json.dumps(_jsonable(report), sort_keys=True))


def as_bytes(report: dict) -> bytes:
    return (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()


def test_all_six_imported_with_hurdles() -> None:
    report = if1_report()
    assert report_kind(report) == INTRADAY_FUTURES
    raw = as_bytes(report)
    record = protocol_verdict_from_report(
        report, report_sha256=sha256(raw).hexdigest(), recorded_at=NOW
    )
    assert record.report_sha256 == sha256(raw).hexdigest()
    assert record.protocol_id == "intraday-futures-v1"
    assert {c.candidate_id for c in record.candidates} == set(TESTS)
    assert {c.status for c in record.candidates} == {"FAIL"}
    assert {c.strategy_id for c in record.candidates} == {
        "breakout-atr",
        "trend-pullback",
        "session-vwap-reversion",
    }
    assert all(c.reasons[-1] == CODE_COMMIT_NOT_RECORDED for c in record.candidates)
    assert "D_expectancy not met" in record.candidates[0].reasons
    assert len(record.files) == 13 * 5 + 1  # every bound file and the margins
    assert decode(encode(record)) == record
    rows = hurdles_record(report, record, recorded_at=NOW).rows
    assert len(rows) == 6 * 10  # 6 D + 4 H hurdles per test, as served
    assert {r.data_set for r in rows} == {"development", "holdout"}
    first = [r for r in rows if r.candidate_id == "I1-15m"]
    assert first[0].hurdle == "D_trades" and first[0].value == "400"
    assert first[0].threshold == "300" and first[0].met is True
    scope = served_scope(record)
    assert set(scope["instruments"]) == set(PROTOCOL.symbols)
    served = verdict_view(record, hurdles_record(report, record, recorded_at=NOW))
    assert served["code_commit"] is None
    assert served["code_commit_note"] == "not recorded in report"


def test_a_development_only_report_is_refused() -> None:
    report = if1_report(holdout=False)
    report["report_sha256"] = digest(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )
    with pytest.raises(ValueError, match="development only"):
        protocol_verdict_from_report(report, report_sha256="1" * 64, recorded_at=NOW)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda r: r["verdicts"]["I1-15m"].update(verdict="PASS_TO_FORWARD"),
            "own report_sha256",
        ),
        (
            lambda r: r["development"]["tests"]["I1-1h"]["costs_1x"].update(trades=1),
            "own report_sha256",
        ),
        (lambda r: r["protocol"].update(max_drawdown="0.5"), "protocol digest"),
    ],
)
def test_a_digest_mismatch_is_refused(change, message: str) -> None:
    report = if1_report()
    change(report)
    with pytest.raises(ValueError, match=message):
        protocol_verdict_from_report(report, report_sha256="1" * 64, recorded_at=NOW)


def _rehash(report: dict) -> dict:
    report["report_sha256"] = digest(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )
    return report


@pytest.mark.parametrize(
    ("change", "message"),
    [
        # Codex #688: a verdict changed to PASS with failing hurdles, self-hash refreshed.
        (
            lambda r: r["verdicts"]["I1-15m"].update(verdict="PASS_TO_FORWARD"),
            "does not follow from its hurdles",
        ),
        # A hurdle marked met although its value misses the threshold.
        (
            lambda r: r["verdicts"]["I1-15m"]["hurdles"][1].update(met=True),
            "does not follow from its hurdles",
        ),
        # A relaxed threshold, or a dropped hurdle: not the frozen v1 hurdles.
        (
            lambda r: r["verdicts"]["I1-15m"]["hurdles"][3].update(threshold="0.50"),
            "not the frozen v1 hurdles",
        ),
        (
            lambda r: r["verdicts"]["I1-15m"]["hurdles"].pop(),
            "not the frozen v1 hurdles",
        ),
    ],
)
def test_a_verdict_is_re_derived_from_its_hurdles(change, message: str) -> None:
    report = if1_report()
    assert report["verdicts"]["I1-15m"]["verdict"] == "FAIL"
    change(report)
    with pytest.raises(ValueError, match=message):
        protocol_verdict_from_report(
            _rehash(report), report_sha256="1" * 64, recorded_at=NOW
        )


def test_postgresql_import_is_idempotent_by_digest(
    fresh_database, tmp_path: Path
) -> None:
    engine = create_async_engine(fresh_database, poolclass=NullPool)
    service = ForwardService(
        async_sessionmaker(engine, expire_on_commit=False), clock=lambda: NOW
    )
    raw = as_bytes(if1_report())

    async def check() -> None:
        first, hurdles = await service.import_report(raw)
        again, _ = await service.import_report(raw)
        assert first == again and first.report_kind == INTRADAY_FUTURES
        assert await service.protocol_verdicts() == [first]
        assert len(hurdles.rows) == 60
        other = if1_report()
        other["development"]["tests"]["I1-15m"]["costs_1x"]["max_drawdown"] = "0.32"
        other["development_sha256"] = digest(other["development"])
        other.pop("report_sha256")
        other["report_sha256"] = digest(other)
        with pytest.raises(StrategySignalApiError) as failure:
            await service.import_report(as_bytes(other))
        assert failure.value.code == "FORWARD_REPORT_DIFFERENT_FILE_FOR_SAME_STUDY"
        await engine.dispose()

    asyncio.run(check())
