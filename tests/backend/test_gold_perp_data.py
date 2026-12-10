"""Focused tests for the EX2 gold perpetual data (#609).

Every response here is a labelled SYNTHETIC public response (in-memory httpx
transport); nothing reaches Binance and no value is real.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from test_futures_api import _clear_cache  # noqa: F401  (autouse fixture)
from trading_platform_api import futures_api
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.futures_data import (
    HOUR_MS,
    fetch_futures_data,
    gold_listing,
)

LISTED = datetime(2026, 1, 5, 2, 30, tzinfo=UTC)  # SYNTHETIC listing time
FIRST = int(datetime(2026, 1, 5, 3, tzinfo=UTC).timestamp() * 1000)
HOURS = 12
NOW = datetime(2026, 1, 5, 3 + HOURS, 10, tzinfo=UTC)


def gold_client(
    *, interval: int | None = 4, contract: str = "PERPETUAL", missing_funding=False
) -> httpx.Client:
    def response(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and "X-MBX-APIKEY" not in request.headers
        path = request.url.path
        if path.endswith("exchangeInfo"):
            return httpx.Response(
                200,
                json={
                    "symbols": [
                        {
                            "symbol": "XAUUSDT",
                            "contractType": contract,
                            "quoteAsset": "USDT",
                            "status": "TRADING",
                            "onboardDate": int(LISTED.timestamp() * 1000),
                        }
                    ]
                },
            )
        if path.endswith("fundingInfo"):
            listed = (
                []
                if interval is None
                else [{"symbol": "XAUUSDT", "fundingIntervalHours": interval}]
            )
            return httpx.Response(200, json=listed)
        assert path.startswith("/fapi/"), "gold has no Spot leg"
        cursor = int(request.url.params["startTime"])
        assert cursor >= FIRST, "nothing is requested before the listing"
        if path.endswith("fundingRate"):
            step = (interval or 8) * HOUR_MS
            rows = [
                {
                    "symbol": "XAUUSDT",
                    "fundingTime": FIRST + 1 * HOUR_MS + i * step,
                    "fundingRate": "0.00005",
                }
                for i in range(HOURS * HOUR_MS // step)
                if FIRST + 1 * HOUR_MS + i * step < FIRST + HOURS * HOUR_MS
            ]
            if missing_funding:
                rows.pop(1)
            return httpx.Response(
                200, json=[r for r in rows if r["fundingTime"] >= cursor]
            )
        premium = path.endswith("premiumIndexKlines")
        rows = [
            [
                FIRST + i * HOUR_MS,
                *(("0.0001",) * 4 if premium else ("2650.1", "2651", "2649", "2650.5")),
                "0" if premium else "12.5",
                FIRST + (i + 1) * HOUR_MS - 1,
            ]
            for i in range(HOURS)
        ]
        return httpx.Response(200, json=[r for r in rows if r[0] >= cursor])

    return httpx.Client(transport=httpx.MockTransport(response))


def fetch(client: httpx.Client, **kw: object) -> dict[str, str]:
    return fetch_futures_data(
        symbol="XAUUSDT",
        start=datetime(2025, 1, 1, tzinfo=UTC),
        now=NOW,
        client=client,
        pause_seconds=0,
        **kw,  # type: ignore[arg-type]
    )


def test_gold_starts_at_listing_and_records_reported_interval() -> None:
    """Funding settles at 04/08/12 UTC (04 and 12 are off the 8h grid): the 4h
    interval comes from fundingInfo, and the validated grid follows it."""
    with gold_client() as client:
        documents = fetch(client, include_mark=True)
    assert set(documents) == {"klines", "premium", "funding", "mark"}
    header = documents["funding"].split("\n", 1)[0]
    assert "interval=4h" in header
    assert "listed_at=2026-01-05T02:30:00Z" in header
    assert "first_candle=2026-01-05T03:00:00Z" in header
    assert "funding_interval_source=binance-fundingInfo" in header
    assert documents["klines"].split("\n")[2].startswith(str(FIRST))


def test_gold_without_a_reported_interval_fails_closed() -> None:
    with gold_client(interval=None) as client, pytest.raises(CandleDataError):
        fetch(client)
    findings: list[str] = []
    with gold_client(interval=None) as client:
        fetch(client, scan=findings)
    assert any("funding interval not reported" in f for f in findings)


def test_gold_listing_fails_closed() -> None:
    # A single missing XAUUSDT settlement is now an accepted exchange event
    # (owner-answer:xauusdt-funding-gap, #629): see test_xau_funding_gap.py.
    with (
        gold_client(contract="CURRENT_QUARTER") as client,
        pytest.raises(CandleDataError),
    ):
        fetch(client)


def test_gold_files_are_served_by_the_futures_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_signal_engine import FakeSpot
    from test_spot_research_api import client_for

    with gold_client() as client:
        documents = fetch(client, include_mark=True)
    folder = tmp_path / "um-futures"
    folder.mkdir()
    for name, document in documents.items():
        interval = document.split(" interval=", 1)[1].split()[0]
        (folder / f"XAUUSDT_{name}_{interval}.csv").write_text(
            document, encoding="utf-8", newline="\n"
        )
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    with client_for(FakeSpot()) as api:  # type: ignore[arg-type]
        assert "XAUUSDT" in api.get("/api/research/futures/symbols").json()["symbols"]
        body = api.get("/api/research/futures/XAUUSDT", params={"limit": 6})
    assert body.status_code == 200, body.text
    data = body.json()
    assert data["funding_interval_ms"] == 4 * HOUR_MS
    funding = next(p for p in data["provenance"] if p["dataset"] == "funding")
    assert funding["interval"] == "4h"
    assert funding["listed_at"] == "2026-01-05T02:30:00Z"
    assert funding["first_candle"] == "2026-01-05T03:00:00Z"
    assert len(data["perp_candles"]) == 6 and data["mark_candles"]


def test_carry_study_symbols_are_unchanged() -> None:
    from trading_platform_api.research.futures_data import SYMBOLS

    assert "XAUUSDT" not in SYMBOLS


def test_tradifi_listing_is_accepted_for_xauusdt_only() -> None:
    """claude-correction:ex2-tradfi-fix: Binance lists XAUUSDT as a
    TRADIFI_PERPETUAL (SYNTHETIC response); the 4h funding grid is accepted."""
    with gold_client(contract="TRADIFI_PERPETUAL") as client:
        documents = fetch(client)
    assert "interval=4h" in documents["funding"].split("\n", 1)[0]

    def listing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "symbols": [
                    {
                        "symbol": "BTCUSDT",
                        "contractType": "TRADIFI_PERPETUAL",
                        "quoteAsset": "USDT",
                        "status": "TRADING",
                        "onboardDate": 0,
                    }
                ]
            },
        )

    with (
        httpx.Client(transport=httpx.MockTransport(listing)) as client,
        pytest.raises(CandleDataError, match="TRADIFI_PERPETUAL"),
    ):
        gold_listing(client, "BTCUSDT")


def test_listing_failure_keeps_its_specific_reason() -> None:
    with (
        gold_client(contract="CURRENT_QUARTER") as client,
        pytest.raises(CandleDataError) as raised,
    ):
        fetch(client)
    message = str(raised.value)
    assert "listing check failed" not in message
    assert "contractType 'CURRENT_QUARTER'" in message
    findings: list[str] = []
    with gold_client(contract="CURRENT_QUARTER") as client:
        with pytest.raises(CandleDataError, match="CURRENT_QUARTER"):
            fetch(client, scan=findings)
