"""FW1 item 8: import the spot-trend-holdout v1 report (ema-trend-atr-stop v1).

claude-correction:fw1-spot-trend-holdout (#516). The reports here are built by
the real ``report.run_study`` on SYNTHETIC candles (no real prices or results)
and re-read from JSON exactly as the owner's file would be.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from test_research_lane import synthetic_csv, wave
from trading_platform_api.forward_api import view
from trading_platform_api.research.candles import parse_candle_csv
from trading_platform_api.research.evaluation import EvaluationProtocol
from trading_platform_api.research.protocol_verdict import (
    CODE_COMMIT_NOT_RECORDED,
    SPOT_TREND_HOLDOUT,
    SPOT_TREND_PROTOCOL_SHA256,
    SPOT_TREND_STRATEGY_SHA256,
    protocol_verdict_from_report,
    report_kind,
)
from trading_platform_api.research.report import run_study, to_json
from trading_platform_api.research.strategy import EmaTrendAtrStop
from trading_platform_api.research.verdict_hurdles import hurdle_rows

NOW = datetime(2026, 12, 10, tzinfo=UTC)
SHA = "c" * 64


@pytest.fixture(scope="module")
def report() -> dict[str, Any]:
    series = [
        parse_candle_csv(synthetic_csv(wave(900, drift="0.01"), symbol="BTCUSDT")),
        parse_candle_csv(
            synthetic_csv(wave(900, base="50", period=90), symbol="ETHUSDT")
        ),
    ]
    built = run_study(series, created_at=datetime(2026, 11, 25, 18, tzinfo=UTC))
    return json.loads(to_json(built))


def test_frozen_digests_are_the_operator_verified_ones() -> None:
    assert EvaluationProtocol().content_sha256 == SPOT_TREND_PROTOCOL_SHA256
    assert EmaTrendAtrStop().content_sha256 == SPOT_TREND_STRATEGY_SHA256
    assert SPOT_TREND_PROTOCOL_SHA256.startswith("4ab04210")
    assert SPOT_TREND_STRATEGY_SHA256.startswith("53425349")


def test_report_becomes_a_record_without_inventing_a_commit(
    report: dict[str, Any],
) -> None:
    assert report_kind(report) == SPOT_TREND_HOLDOUT
    record = protocol_verdict_from_report(report, report_sha256=SHA, recorded_at=NOW)
    assert (record.protocol_id, record.protocol_version) == ("spot-trend-holdout", "1")
    assert record.protocol_sha256 == SPOT_TREND_PROTOCOL_SHA256
    (candidate,) = record.candidates
    assert candidate.strategy_id == "ema-trend-atr-stop"
    assert candidate.strategy_sha256 == SPOT_TREND_STRATEGY_SHA256
    assert candidate.status == report["verdict"]["status"]
    assert candidate.reasons == (
        *report["verdict"]["reasons"],
        CODE_COMMIT_NOT_RECORDED,
    )
    assert {(f.symbol, f.dataset, f.content_sha256) for f in record.files} == {
        (d["symbol"], "spot_4h", d["content_sha256"]) for d in report["datasets"]
    }
    served = view(record)
    assert served["code_commit"] is None
    assert served["code_commit_note"] == "not recorded in report"
    assert served["timeframe"] == "4h"
    assert served["instruments"] == ["BTCUSDT", "ETHUSDT"]


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda r: r["strategy"].update(stop_atr_multiple="3"), "ema-trend-atr-stop"),
        (lambda r: r["protocol"].update(min_holdout_trades=20), "spot-trend-holdout"),
        (lambda r: r.update(method_version="lean-spot-backtest-v0"), "method"),
        (lambda r: r["verdict"].update(status="HISTORICAL_PASS"), "status"),
        (lambda r: r.pop("created_at"), "creation time"),
        # Codex on #645: an edited verdict must follow from the evidence.
        (
            lambda r: r["verdict"].update(
                status="PASS", reasons=["ALL_PREREGISTERED_CRITERIA_MET"]
            ),
            "does not follow from its own holdout evidence",
        ),
        (
            lambda r: r["verdict"].update(reasons=["SOMETHING_ELSE"]),
            "does not follow from its own holdout evidence",
        ),
        # Codex on #645: only the registered 4h timeframe is accepted.
        (
            lambda r: [d.update(timeframe="1h") for d in r["datasets"]],
            "registered timeframe",
        ),
    ],
)
def test_anything_else_fails_closed(
    report: dict[str, Any], mutate: Any, match: str
) -> None:
    changed = json.loads(json.dumps(report))
    mutate(changed)
    with pytest.raises(ValueError, match=match):
        protocol_verdict_from_report(changed, report_sha256=SHA, recorded_at=NOW)


def test_hurdles_are_the_reports_holdout_figures(report: dict[str, Any]) -> None:
    rows = {row.hurdle: row for row in hurdle_rows(report)}
    evidence = report["holdout_evidence"]
    assert {row.data_set for row in rows.values()} == {"holdout"}
    assert rows["MIN_TRADES"].value == str(evidence["pooled"]["trades"])
    assert rows["MIN_TRADES"].threshold == "30"
    assert rows["PORTFOLIO_MAX_DRAWDOWN"].value == evidence["portfolio"]["max_drawdown"]
    assert rows["PORTFOLIO_MAX_DRAWDOWN"].threshold == "0.30"
    assert rows["SYMBOL_MAX_DRAWDOWN BTCUSDT"].threshold == "0.40"
    reasons = report["verdict"]["reasons"]
    short = any(r.startswith("INSUFFICIENT_SAMPLE") for r in reasons)
    assert rows["MIN_TRADES"].met is (not short)
    if not short:
        assert rows["EXPECTANCY_AFTER_COSTS"].met is (
            "NON_POSITIVE_EXPECTANCY_AFTER_COSTS" not in reasons
        )
    if report["verdict"]["status"] == "FAIL":
        assert rows["PROFIT_FACTOR"].met is None  # not judged after a failure


@pytest.fixture(scope="module")
def failed_report() -> dict[str, Any]:
    """SYNTHETIC 3-coin run with enough holdout trades to reach a FAIL."""
    series = [
        parse_candle_csv(
            synthetic_csv(wave(3000, period=40, drift=drift), symbol=symbol)
        )
        for symbol, drift in (
            ("BTCUSDT", "0.01"),
            ("ETHUSDT", "-0.01"),
            ("SOLUSDT", "0"),
        )
    ]
    built = run_study(series, created_at=datetime(2026, 11, 25, 18, tzinfo=UTC))
    return json.loads(to_json(built))


def test_a_judged_fail_is_rederived_exactly_from_the_evidence(
    failed_report: dict[str, Any],
) -> None:
    verdict = failed_report["verdict"]
    assert verdict["status"] == "FAIL"
    assert any(
        r.startswith("SYMBOL_DRAWDOWN_LIMIT_EXCEEDED") for r in verdict["reasons"]
    )
    record = protocol_verdict_from_report(
        failed_report, report_sha256=SHA, recorded_at=NOW
    )
    assert record.candidates[0].status == "FAIL"
    # Dropping one stated failure is refused.
    edited = json.loads(json.dumps(failed_report))
    edited["verdict"]["reasons"] = edited["verdict"]["reasons"][1:]
    with pytest.raises(ValueError, match="does not follow"):
        protocol_verdict_from_report(edited, report_sha256=SHA, recorded_at=NOW)
    rows = {row.hurdle: row for row in hurdle_rows(failed_report)}
    assert rows["EXPECTANCY_AFTER_COSTS"].met is False
    assert rows["PROFIT_FACTOR"].met is None
