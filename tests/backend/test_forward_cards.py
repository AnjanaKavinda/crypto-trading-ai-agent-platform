"""Focused tests for FW1 (#638): forward cards and C2's forward records.

Every candle, record and file here is SYNTHETIC; nothing is real.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from test_signal_engine import NOW, FakeSpot
from trading_platform_api.research.forward import forward_card

START = datetime(2026, 12, 6, tzinfo=UTC)
REVIEW = datetime(2027, 6, 6, tzinfo=UTC)


def card(**kw):
    base = {
        "prospective_start": START,
        "completed_through": START + timedelta(days=90),
        "closed_trades": 3,
        "required_trades": 10,
        "review_date": REVIEW,
        "rule": "ALL",
        "net_return": Decimal("0.02"),
        "max_drawdown": Decimal("0.05"),
    }
    return forward_card(**(base | kw))


def test_card_fields_and_all_rule_estimate() -> None:
    """3 trades in 90 days: 7 more at 1 per 30 days = 210 days after day 90."""
    result = card()
    assert result["days_in_forward"] == 90
    assert result["months_in_forward"] == Decimal("2.96")
    assert (result["closed_trades"], result["required_trades"]) == (3, 10)
    assert result["last_evaluated_close"] == "2027-03-06T00:00:00Z"
    estimate = result["estimated_review"]
    assert estimate["label"] == "estimate"
    # ALL: the later of the date (2027-06-06) and the trade count (2027-10-02).
    assert estimate["review_date"] == "2027-10-02T00:00:00Z"
    assert result["net_return_after_costs"] == Decimal("0.02")


def test_any_rule_takes_the_earlier_and_no_trades_has_no_estimate() -> None:
    assert card(rule="ANY")["estimated_review"]["review_date"] == (
        "2027-06-06T00:00:00Z"
    )
    none = card(closed_trades=0)["estimated_review"]
    assert none["review_date"] is None and none["reason"] == "NO_CLOSED_TRADES_YET"
    # ANY with no trades: the date still reaches the review.
    assert card(closed_trades=0, rule="ANY")["estimated_review"]["review_date"] == (
        "2027-06-06T00:00:00Z"
    )
    with pytest.raises(ValueError):
        card(rule="SOME")


def test_c2_records_serve_paxg_with_a_card_and_xau_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from trading_platform_api.forward_api import c2_records
    from trading_platform_api.futures_api import ROOT_ENV

    monkeypatch.delenv(ROOT_ENV, raising=False)
    result = asyncio.run(c2_records(FakeSpot(), now=NOW, correlation_id=None))
    paxg, xau = result["records"]
    assert paxg["instrument"] == "PAXGUSDT" and paxg["stage"] == "FORWARD_TESTING"
    assert paxg["card"]["review_rule"] == "ALL"
    assert paxg["card"]["required_trades"] == 10
    assert paxg["card"]["estimated_review"]["reason"] == "NO_CLOSED_TRADES_YET"
    assert xau == {
        "instrument": "XAUUSDT",
        "market": "usdm",
        "status": "UNAVAILABLE",
        "reason": "XAU_FORWARD_DATA_NOT_CONFIGURED",
    }
    assert result["authority"] == dict.fromkeys(
        ("qualification_authorized", "approval_authorized", "execution_authorized"),
        False,
    )
    # A PAXG history that does not reach the latest closed day fails closed.
    late = asyncio.run(
        c2_records(FakeSpot(), now=NOW + 2 * timedelta(days=1), correlation_id=None)
    )
    assert late["records"][0]["status"] == "UNAVAILABLE"


def test_c2_records_serve_xau_from_the_daily_check_files(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pathlib import Path

    from test_xau_forward import _binance, _paxg_fetch
    from trading_platform_api import signal_engine_api
    from trading_platform_api.forward_api import c2_records
    from trading_platform_api.futures_api import ROOT_ENV
    from trading_platform_api.research import daily_check
    from trading_platform_api.research.futures_data import fetch_futures_data
    from trading_platform_api.research.xau_forward import XAU_HISTORY_START, XAU_START

    now = XAU_START + timedelta(days=3, minutes=10)
    client = _binance(XAU_HISTORY_START, now)
    margin = Path(__file__).parents[2] / "docs/research/data/xau-margin-tiers.json"
    assert daily_check._xau_forward_check(
        now,
        tmp_path / signal_engine_api.XAU_FOLDER,
        margin,
        lambda **kw: fetch_futures_data(client=client, pause_seconds=0, **kw),
        _paxg_fetch,
    ).ready
    monkeypatch.setenv(ROOT_ENV, str(tmp_path))
    result = asyncio.run(c2_records(None, now=now, correlation_id=None))
    paxg, xau = result["records"]
    assert paxg["reason"] == "FORWARD_SNAPSHOTS_UNAVAILABLE"  # no Spot service here
    assert xau["instrument"] == "XAUUSDT" and xau["stage"] == "FORWARD_TESTING"
    assert xau["card"]["days_in_forward"] == 3
    assert xau["card"]["last_evaluated_close"] == "2026-12-09T00:00:00Z"
    assert xau["card"]["review_date"] == "2027-06-06T00:00:00Z"


@dataclass
class ClockedForward:
    """SYNTHETIC forward service: no imported verdict, a fixed clock."""

    def clock(self) -> datetime:
        return NOW

    async def latest_verdict(self, strategy_sha256):
        return None


def test_registered_strategy_response_has_a_card() -> None:
    from test_spot_research_api import client_for

    with client_for(FakeSpot(missing="none")) as client:  # type: ignore[arg-type]
        client.app.state.forward_service = ClockedForward()  # type: ignore[attr-defined]
        response = client.get("/api/research/forward/trend-daily-regime")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["stage"] == "NOT_VALIDATED"
        assert body["card"]["review_rule"] == "ANY"
        assert body["card"]["last_evaluated_close"] == "2026-12-04T00:00:00Z"
        c2 = client.get("/api/research/forward/ema-cross-1d")
        assert c2.status_code == 200, c2.text
        assert [r["instrument"] for r in c2.json()["records"]] == [
            "PAXGUSDT",
            "XAUUSDT",
        ]
