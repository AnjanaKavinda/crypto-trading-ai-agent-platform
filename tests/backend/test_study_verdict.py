"""Focused tests for C-109 study verdict import (E2f2 part 2, #558).

The report documents here are SYNTHETIC; no real study result is represented.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest
from trading_platform_api.research.__main__ import record_verdict
from trading_platform_api.research.evaluation import WalkForwardProtocol
from trading_platform_api.research.strategy import RangeReversion4h, TrendDailyRegime
from trading_platform_api.research.study_verdict import (
    StudyVerdictRecord,
    verdict_record_from_report,
)

NOW = datetime(2026, 11, 27, tzinfo=UTC)
DIGEST = "a" * 64


def report(strategy=None, timeframe: str = "1d", **changes: object) -> dict:
    strategy = strategy or TrendDailyRegime()
    protocol = WalkForwardProtocol()
    base = {
        "report_type": "LEAN_SPOT_WALK_FORWARD_STUDY",
        "created_at": "2026-11-26T20:00:00Z",
        "stage": "HISTORICAL",
        "strategy": {**strategy.describe(), "content_sha256": strategy.content_sha256},
        "protocol": {**protocol.describe(), "content_sha256": protocol.content_sha256},
        "datasets": [
            {"symbol": "BTCUSDT", "timeframe": timeframe, "content_sha256": DIGEST},
            {"symbol": "ETHUSDT", "timeframe": timeframe, "content_sha256": "b" * 64},
        ],
        "verdict": {"status": "FAIL", "reasons": ["DOES_NOT_BEAT_CASH"]},
        "development_era_evidence": {"portfolio": {"max_drawdown": "0.41"}},
    }
    base.update(changes)
    return base


def test_report_becomes_an_append_only_verdict_record() -> None:
    record = verdict_record_from_report(report(), report_sha256=DIGEST, recorded_at=NOW)
    assert type(record) is StudyVerdictRecord
    assert (record.contract_id, record.schema_version) == ("C-109", "1")
    assert record.strategy_id == "trend-daily-regime"
    assert record.verdict_status == "FAIL"
    assert record.verdict_reasons == ("DOES_NOT_BEAT_CASH",)
    assert record.development_max_drawdown == Decimal("0.41")
    assert [item.symbol for item in record.datasets] == ["BTCUSDT", "ETHUSDT"]
    assert not (
        record.qualification_authorized
        or record.approval_authorized
        or record.execution_authorized
    )
    # Identity follows the report bytes, so an identical re-import is idempotent.
    later = verdict_record_from_report(
        report(), report_sha256=DIGEST, recorded_at=datetime(2027, 1, 1, tzinfo=UTC)
    )
    assert later.verdict_id == record.verdict_id
    assert later.content_sha256 != record.content_sha256
    assert record.historical().status == "FAIL"
    b = RangeReversion4h()
    four_hour = verdict_record_from_report(
        report(b, "4h"), report_sha256="c" * 64, recorded_at=NOW
    )
    assert four_hour.strategy_sha256 == b.content_sha256


@pytest.mark.parametrize(
    ("document", "match"),
    [
        (report(timeframe="4h"), "not all 1d"),
        (report(datasets=[]), "datasets"),
        (report(created_at=None), "creation time"),
        (report(protocol={"content_sha256": "x"}), "protocol digest"),
        (report(verdict=None), "historical verdict"),
        (report(strategy=None) | {"strategy": {"strategy_id": "x"}}, "registered"),
    ],
)
def test_malformed_or_mismatched_reports_fail_closed(document, match) -> None:
    with pytest.raises(ValueError, match=match):
        verdict_record_from_report(document, report_sha256=DIGEST, recorded_at=NOW)
    with pytest.raises(ValueError, match="SHA-256"):
        verdict_record_from_report(report(), report_sha256="nope", recorded_at=NOW)


def test_cli_posts_the_exact_report_bytes(tmp_path: Path, capsys) -> None:
    path = tmp_path / "study.json"
    path.write_text(json.dumps(report()), encoding="utf-8")
    calls = []

    def transport(method, url, headers, body):
        calls.append((method, url, dict(headers), body))
        result = {
            "strategy_id": "trend-daily-regime",
            "strategy_version": "1",
            "verdict_status": "FAIL",
            "report_sha256": sha256(body).hexdigest(),
        }
        return 200, json.dumps(result).encode()

    assert (
        record_verdict(path, base_url="http://127.0.0.1:5173/", transport=transport)
        == 0
    )
    method, url, headers, body = calls[0]
    assert (method, url) == (
        "POST",
        "http://127.0.0.1:5173/api/research/forward/verdicts",
    )
    assert headers["Origin"] == "http://127.0.0.1:5173"
    assert body == path.read_bytes()
    assert "trend-daily-regime v1: FAIL" in capsys.readouterr().out

    def rejected(method, url, headers, body):
        return 422, b'{"code":"FORWARD_REPORT_REJECTED","detail":"digest"}'

    assert record_verdict(path, base_url="http://x", transport=rejected) == 1
    assert "HTTP 422 digest" in capsys.readouterr().err

    def down(method, url, headers, body):
        raise OSError("refused")

    assert record_verdict(path, base_url="http://x", transport=down) == 1
    assert record_verdict(tmp_path / "missing.json", base_url="http://x") == 2


def _hurdles(document: dict) -> dict[str, tuple]:
    from trading_platform_api.research.verdict_hurdles import hurdle_rows

    rows = hurdle_rows(document)
    assert {(r.candidate_id, r.data_set) for r in rows} == {
        ("trend-daily-regime", "development_era")
    }
    return {r.hurdle: (r.value, r.comparator, r.threshold, r.met) for r in rows}


EVIDENCE = {
    "pooled": {"trades": 41, "expectancy": "0.0031", "profit_factor": "1.35"},
    "portfolio": {
        "total_return": "0.52",
        "max_drawdown": "0.22",
        "return_to_drawdown": "2.36",
    },
    "buy_and_hold_portfolio": {"return_to_drawdown": "1.10"},
    "bootstrap_lower_bound_mean_return": "0.0004",
}


def test_walk_forward_hurdles_are_the_reports_figures_and_reasons() -> None:
    """FW1 item 3 (#638), SYNTHETIC report: values from the evidence, thresholds
    from the protocol block, met from the report's own reasons."""
    per_symbol = {
        symbol: {"development_era": {"strategy_curve": {"max_drawdown": dd}}}
        for symbol, dd in (("BTCUSDT", "0.25"), ("ETHUSDT", "0.43"))
    }
    failed = report(
        development_era_evidence=EVIDENCE,
        per_symbol=per_symbol,
        positive_windows=3,
        verdict={
            "status": "FAIL",
            "reasons": ["SYMBOL_DRAWDOWN_LIMIT_EXCEEDED: ETHUSDT 43.00%"],
        },
    )
    assert _hurdles(failed) == {
        "MIN_TRADES": ("41", ">=", "30", True),
        "EXPECTANCY_AFTER_COSTS": ("0.0031", ">", "0", True),
        "BEATS_CASH": ("0.52", ">", "0", True),
        "PORTFOLIO_MAX_DRAWDOWN": ("0.22", "<=", "0.30", True),
        "SYMBOL_MAX_DRAWDOWN BTCUSDT": ("0.25", "<=", "0.40", True),
        "SYMBOL_MAX_DRAWDOWN ETHUSDT": ("0.43", "<=", "0.40", False),
        "RETURN_TO_DRAWDOWN_VS_BUY_AND_HOLD": ("2.36", ">=", "1.10", True),
        "POSITIVE_WINDOWS": ("3", ">=", "3", True),
        # A FAIL stops before these checks, so the report does not state them.
        "PROFIT_FACTOR": ("1.35", ">=", "1.20", None),
        "BOOTSTRAP_LOWER_BOUND": ("0.0004", ">", "0", None),
    }
    passed = report(
        development_era_evidence=EVIDENCE,
        verdict={
            "status": "HISTORICAL_PASS",
            "reasons": ["ALL_PREREGISTERED_CRITERIA_MET"],
        },
    )
    assert {row[3] for row in _hurdles(passed).values()} == {True}
    weak = report(
        development_era_evidence=EVIDENCE,
        verdict={
            "status": "INCONCLUSIVE",
            "reasons": ["PROFIT_FACTOR_BELOW_THRESHOLD"],
        },
    )
    assert _hurdles(weak)["PROFIT_FACTOR"][3] is False
    assert _hurdles(weak)["BOOTSTRAP_LOWER_BOUND"][3] is True
    short = _hurdles(
        report(
            verdict={
                "status": "INCONCLUSIVE",
                "reasons": ["INSUFFICIENT_SAMPLE: 12 development-era trades < 30"],
            }
        )
    )
    assert short.pop("MIN_TRADES")[3] is False
    assert {row[3] for row in short.values()} == {None}
