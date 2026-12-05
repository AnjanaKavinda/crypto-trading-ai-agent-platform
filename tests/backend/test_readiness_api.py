"""Focused tests for the data-readiness API (OF1, #597)."""

from __future__ import annotations

from test_signal_engine import FakeSpot
from test_spot_research_api import client_for
from trading_platform_api.readiness_api import STATUSES, TOOLS, readiness

PATH = "/api/research/readiness"


def test_every_tool_has_one_known_status_per_market_with_needs_and_issue() -> None:
    body = readiness()
    assert body["statuses"] == list(STATUSES)
    keys = [(t["id"], t["market"]) for t in body["tools"]]
    assert len(keys) == len(set(keys))
    assert {t["market"] for t in body["tools"]} == {"spot", "futures"}
    for tool in body["tools"]:
        assert tool["status"] in STATUSES
        assert tool["needs"] and tool["issue"].startswith("#")
        assert tool["usable"] is (tool["status"] in {"LIVE", "CANDLE_PROXY"})
    assert len({tool.id for tool in TOOLS}) == len(TOOLS)


def test_only_served_validated_data_is_usable() -> None:
    tools = {(t["id"], t["market"]): t for t in readiness()["tools"]}
    assert tools[("vwap", "spot")]["status"] == "CANDLE_PROXY"
    assert tools[("bar-stats", "spot")]["status"] == "LIVE"
    # Futures candles are historical research data (OF2), never usable.
    assert tools[("vwap", "futures")]["status"] == "RESEARCH_DATA"
    assert not any(
        t["usable"] for (_, market), t in tools.items() if market == "futures"
    )
    assert tools[("cvd", "spot")]["status"] == "NEEDS_TRADES"
    assert tools[("cvd", "spot")]["issue"] == "#355"
    assert tools[("book-heatmap", "futures")]["status"] == "NEEDS_BOOK"
    assert tools[("liquidation-map", "futures")]["status"] == "NEEDS_LIQUIDATIONS"
    assert ("liquidation-map", "spot") not in tools
    assert ("funding-basis", "spot") not in tools


def test_endpoint_filters_by_market_and_rejects_unknown() -> None:
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        whole = client.get(PATH)
        assert whole.status_code == 200, whole.text
        assert whole.headers["cache-control"] == "no-store"
        spot = client.get(PATH, params={"market": "spot"}).json()
        assert {t["market"] for t in spot["tools"]} == {"spot"}
        assert spot["served_intervals"] == {
            "spot": [
                "1m",
                "3m",
                "5m",
                "15m",
                "30m",
                "1h",
                "2h",
                "4h",
                "6h",
                "8h",
                "12h",
                "1d",
                "3d",
                "1w",
            ]
        }
        futures = client.get(PATH, params={"market": "futures"}).json()
        assert futures["served_intervals"] == {"futures": ["1h"]}
        bad = client.get(PATH, params={"market": "usdm"})
        assert bad.status_code == 422
        assert bad.json()["code"] == "READINESS_MARKET_INVALID"
