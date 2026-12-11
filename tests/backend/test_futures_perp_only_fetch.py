"""IF1 --perp-only fetch (claude-correction:if1-perp-only-fetch on #516).

Labelled SYNTHETIC public responses; no network or owner database access.
"""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from trading_platform_api.research import __main__ as cli
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.futures_data import HOUR_MS, fetch_futures_data

START = datetime(2024, 1, 1, tzinfo=UTC)
BASE = int(START.timestamp() * 1000)
NOW = START + timedelta(hours=16, minutes=30)


def synthetic_rows(count=16, *, premium=False):
    values = (
        ["-0.001", "0", "-0.002", "-0.001", "0"]
        if premium
        else ["100", "101", "99", "100", "1"]
    )
    return [
        [str(BASE + i * HOUR_MS), *values, str(BASE + (i + 1) * HOUR_MS - 1)]
        for i in range(count)
    ]


def spot_halt_client(requested):
    """SYNTHETIC: the perpetual trades every hour; Spot misses 02:00-05:00 (4h)."""

    def response(request):
        assert request.method == "GET" and "X-MBX-APIKEY" not in request.headers
        requested.append(request.url.path)
        cursor = int(request.url.params["startTime"])
        if request.url.path.endswith("fundingRate"):
            rows = [
                {
                    "symbol": request.url.params["symbol"],
                    "fundingTime": BASE + i * 8 * HOUR_MS,
                    "fundingRate": "0.0001",
                }
                for i in range(2)
            ]
            return httpx.Response(
                200, json=[r for r in rows if r["fundingTime"] >= cursor]
            )
        rows = synthetic_rows(premium=request.url.path.endswith("premiumIndexKlines"))
        if request.url.path.startswith("/api/"):
            del rows[2:6]
        return httpx.Response(200, json=[r for r in rows if int(r[0]) >= cursor])

    return httpx.Client(transport=httpx.MockTransport(response))


def test_carry_default_still_fails_on_a_spot_halt():
    requested: list[str] = []
    with spot_halt_client(requested) as client, pytest.raises(CandleDataError):
        fetch_futures_data(
            symbol="BTCUSDT", start=START, now=NOW, client=client, pause_seconds=0
        )
    assert any(path.startswith("/api/") for path in requested)


def test_perp_only_skips_the_spot_leg_and_keeps_perp_datasets():
    requested: list[str] = []
    with spot_halt_client(requested) as client:
        documents = fetch_futures_data(
            symbol="BTCUSDT",
            start=START,
            now=NOW,
            client=client,
            pause_seconds=0,
            include_mark=True,
            perp_only=True,
        )
    assert set(documents) == {"klines", "premium", "mark", "funding"}
    assert not any(path.startswith("/api/") for path in requested)


def test_perp_only_scan_reports_no_spot_finding():
    requested: list[str] = []
    findings: list[str] = []
    with spot_halt_client(requested) as client:
        fetch_futures_data(
            symbol="BTCUSDT",
            start=START,
            now=NOW,
            client=client,
            pause_seconds=0,
            scan=findings,
            perp_only=True,
        )
    assert not [f for f in findings if f.startswith("WOULD FAIL")]
    assert not any("Spot" in f for f in findings)


def test_cli_passes_perp_only_and_refuses_it_for_spot(monkeypatch, tmp_path, capsys):
    seen: list[bool] = []

    def fake_fetch(**kwargs):
        seen.append(kwargs["perp_only"])
        kwargs["scan"].append("SYNTHETIC finding")
        return {}

    monkeypatch.setattr(cli, "fetch_futures_data", fake_fetch)
    args = [
        "fetch",
        "--market",
        "um-futures",
        "--timeframe",
        "1h",
        "--start",
        "2024-01-01",
    ]
    args += ["--symbols", "BTCUSDT", "--scan-only", "--data", str(tmp_path)]
    assert cli.main([*args, "--perp-only"]) == 0
    assert cli.main(args) == 0
    assert seen == [True, False]
    spot = ["fetch", "--timeframe", "1h", "--symbols", "BTCUSDT", "--perp-only"]
    assert cli.main([*spot, "--data", str(tmp_path)]) == 2
    assert "--perp-only requires --market um-futures" in capsys.readouterr().err
