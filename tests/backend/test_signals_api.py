"""Focused tests for the C-110 signals read API (SE3, #583).

Every signal here is a SYNTHETIC fixture; no real signal or result is represented.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

import pytest
from test_signal_engine import FakeSpot
from test_signal_record import CLOSE, signal
from test_spot_research_api import client_for
from trading_platform_api.research.signal_record import SignalRecord
from trading_platform_api.signals_api import SCAN_LIMIT, latest_per_key

ORIGIN = "http://127.0.0.1:5173"
RESEARCH = {"validation_stage": "FAIL", "reason_codes": ("STRATEGY_FAILED_VALIDATION",)}


@dataclass
class FakeSignalStore:
    """In-memory stand-in with the SignalStore read contract."""

    records: list[SignalRecord] = field(default_factory=list)
    limits: list[int] = field(default_factory=list)

    async def recent(self, limit: int) -> list[SignalRecord]:
        self.limits.append(limit)
        return sorted(self.records, key=lambda r: r.created_at, reverse=True)[:limit]

    async def recent_matching(self, limit: int, wanted: dict) -> list[SignalRecord]:
        return [
            r
            for r in await self.recent(limit)
            if all(getattr(r, name) in values for name, values in wanted.items())
        ]

    async def find(self, signal_id: str) -> SignalRecord | None:
        return next((r for r in self.records if str(r.signal_id) == signal_id), None)

    async def latest_matching(self, wanted: dict) -> SignalRecord | None:
        found = await self.recent_matching(len(self.records), wanted)
        return found[0] if found else None


def later(record: SignalRecord, days: int, **changes: object) -> SignalRecord:
    moment = CLOSE + timedelta(days=days)
    return signal(
        **{
            "candle_close_time": moment,
            "created_at": moment + timedelta(minutes=1),
            **{k: getattr(record, k) for k in ("symbol", "market", "timeframe")},
            **changes,
        }
    )


def fixtures() -> list[SignalRecord]:
    btc_old = signal(**RESEARCH)
    btc_new = later(btc_old, 1, **RESEARCH)
    eth = signal(symbol="ETHUSDT")  # actionable: FORWARD_PASS, VALID, fresh
    short = signal(
        market="usdm",
        side="SELL",
        simulated_entry=Decimal(100),
        simulated_stop=Decimal(104),
        simulated_size_fraction=Decimal("0.5"),
        validation_stage="FORWARD_TESTING",
        reason_codes=("RESEARCH_ONLY_STAGE_FORWARD_TESTING",),
    )
    return [btc_old, btc_new, eth, short]


def test_latest_per_key_keeps_the_newest_candle() -> None:
    records = fixtures()
    latest = latest_per_key(records)
    assert len(latest) == 3
    btc = [r for r in latest if r.symbol == "BTCUSDT" and r.market == "spot"]
    assert [r.candle_close_time for r in btc] == [CLOSE + timedelta(days=1)]


def test_list_filters_label_and_read_by_id() -> None:
    store = FakeSignalStore(fixtures())
    with client_for(FakeSpot(), allowed_origin=ORIGIN) as client:  # type: ignore[arg-type]
        assert client.get("/api/signals").status_code == 503
        client.app.state.signal_store = store  # type: ignore[attr-defined]
        listed = client.get("/api/signals")
        assert listed.status_code == 200, listed.text
        assert listed.headers["cache-control"] == "no-store"
        body = listed.json()
        assert body["label"] == "SIMULATED RESEARCH EVIDENCE - NOT AN ORDER"
        assert (body["scanned"], body["scan_limit"]) == (4, SCAN_LIMIT)
        assert body["complete"] is True
        assert store.limits == [SCAN_LIMIT]
        assert len(body["items"]) == 3
        assert all("indicator_values" not in item for item in body["items"])
        labels = {(i["symbol"], i["market"]): i["label"] for i in body["items"]}
        assert labels == {
            ("BTCUSDT", "spot"): "RESEARCH_NOT_ACTIONABLE",
            ("ETHUSDT", "spot"): "ACTIONABLE_SIMULATED",
            ("BTCUSDT", "usdm"): "RESEARCH_NOT_ACTIONABLE",
        }
        for query, expected in (
            ("actionable=true", {"ETHUSDT"}),
            ("market=usdm", {"BTCUSDT"}),
            ("stage=FAIL&symbol=BTCUSDT", {"BTCUSDT"}),
            ("timeframe=4h", set()),
        ):
            items = client.get(f"/api/signals?{query}").json()["items"]
            assert {i["symbol"] for i in items} == expected, query
        for bad in ("market=coinm", "symbol=btc", "timeframe=2h", "stage=PASS"):
            rejected = client.get(f"/api/signals?{bad}")
            assert rejected.status_code == 422, bad
            assert rejected.json()["code"] == "SIGNALS_FILTER_INVALID"

        record = store.records[2]
        one = client.get(f"/api/signals/{record.signal_id}")
        assert one.status_code == 200, one.text
        detail = one.json()["signal"]
        assert detail["signal_id"] == str(record.signal_id)
        assert detail["indicator_values"] and detail["label"] == "ACTIONABLE_SIMULATED"
        assert detail["execution_authorized"] is False
        missing = client.get("/api/signals/00000000-0000-5000-8000-000000000000")
        assert (missing.status_code, missing.json()["code"]) == (
            404,
            "SIGNAL_NOT_FOUND",
        )
        upper = str(record.signal_id).upper()
        assert client.get(f"/api/signals/{upper}").status_code == 422
        assert client.get("/api/signals/not-a-uuid").status_code == 422
        assert (
            client.post("/api/signals", headers={"origin": ORIGIN}).status_code == 405
        )


def test_list_is_marked_incomplete_when_the_scan_limit_is_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SYNTHETIC: more stored records than the scan limit (SE2d, #595)."""
    from trading_platform_api import signals_api

    monkeypatch.setattr(signals_api, "SCAN_LIMIT", 3)
    first = signal(**RESEARCH)
    records = [first, *(later(first, n, **RESEARCH) for n in range(1, 5))]
    store = FakeSignalStore(records)
    with client_for(FakeSpot(), allowed_origin=ORIGIN) as client:  # type: ignore[arg-type]
        client.app.state.signal_store = store  # type: ignore[attr-defined]
        body = client.get("/api/signals").json()
    assert store.limits == [3]
    assert (body["scanned"], body["scan_limit"], body["complete"]) == (3, 3, False)
