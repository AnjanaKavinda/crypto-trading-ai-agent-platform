"""Focused tests for the Futures research data API (OF2, #600).

All files here are SYNTHETIC fixtures written in the E11a format; none of the
prices, rates or results is real market data.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_signal_engine import FakeSpot
from test_spot_research_api import client_for
from trading_platform_api import futures_api
from trading_platform_api.research.futures_data import (
    FUNDING_MS,
    HOUR_MS,
    format_dataset,
)

START = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp() * 1000)
HOURS = 48
FETCHED = datetime(2026, 1, 3, 1, tzinfo=UTC)


def _candles(base: str) -> list[list[str]]:
    rows = []
    for hour in range(HOURS):
        at = START + hour * HOUR_MS
        rows.append([str(at), base, base, base, base, "1", str(at + HOUR_MS - 1)])
    return rows


def write_set(root: Path, symbol: str = "BTCUSDT", mark: bool = True) -> None:
    folder = root / "um-futures"
    folder.mkdir(parents=True)
    datasets = {
        "klines": _candles("100"),
        "premium": _candles("-0.0001"),
        "funding": [[str(START + n * FUNDING_MS), "0.0001"] for n in range(HOURS // 8)],
    }
    if mark:
        datasets["mark"] = _candles("100.5")
    for name, rows in datasets.items():
        interval = "8h" if name == "funding" else "1h"
        document = format_dataset(rows, symbol=symbol, dataset=name, fetched_at=FETCHED)
        (folder / f"{symbol}_{name}_{interval}.csv").write_text(
            document, encoding="utf-8", newline="\n"
        )


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    futures_api._CACHE.clear()


def test_view_serves_window_with_provenance(tmp_path: Path) -> None:
    write_set(tmp_path)
    body = futures_api.futures_view(tmp_path, "BTCUSDT", 24)
    assert body["research_only"] and body["market"] == "usdm"
    assert len(body["perp_candles"]) == 24
    assert body["perp_candles"][-1]["close_time"] == "2026-01-03T00:00:00Z"
    assert body["window"]["start"] == "2026-01-02T00:00:00Z"
    assert len(body["premium_index"]) == 24 and len(body["mark_candles"]) == 24
    assert [f["funding_time"] for f in body["funding"]] == [
        "2026-01-02T00:00:00Z",
        "2026-01-02T08:00:00Z",
        "2026-01-02T16:00:00Z",
    ]
    assert body["perp_candles"][0]["close"] == "100"  # exact decimal strings
    sources = {p["dataset"]: p for p in body["provenance"]}
    assert set(sources) == {"klines", "premium", "funding", "mark"}
    assert all(len(p["file_sha256"]) == 64 for p in sources.values())
    assert sources["klines"]["fetched_at"] == FETCHED.isoformat()
    assert not any(body["authority"].values())


def test_missing_mark_is_reported_not_invented(tmp_path: Path) -> None:
    write_set(tmp_path, mark=False)
    body = futures_api.futures_view(tmp_path, "BTCUSDT", 10)
    assert body["mark_candles"] is None
    assert body["mark_unavailable_reason"].startswith("MARK_FILE_NOT_FETCHED")


def test_endpoint_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = "/api/research/futures/BTCUSDT"
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        monkeypatch.delenv(futures_api.ROOT_ENV, raising=False)
        assert client.get(path).json()["code"] == "FUTURES_DATA_NOT_CONFIGURED"
        monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
        missing = client.get(path)
        assert (missing.status_code, missing.json()["code"]) == (
            404,
            "FUTURES_DATA_NOT_FOUND",
        )
        unknown = client.get("/api/research/futures/DOGEUSDT")
        assert unknown.json()["code"] == "FUTURES_SYMBOL_NOT_RESEARCH"
        write_set(tmp_path)
        ok = client.get(path, params={"limit": 5})
        assert ok.status_code == 200, ok.text
        assert ok.headers["cache-control"] == "no-store"
        assert len(ok.json()["perp_candles"]) == 5
        assert client.get(path, params={"limit": 5000}).status_code == 422
        listed = client.get("/api/research/futures/symbols").json()
        assert "BTCUSDT" in listed["symbols"]
        # A tampered file no longer matches its recorded digest: 422, nothing served.
        file = tmp_path / "um-futures" / "BTCUSDT_klines_1h.csv"
        file.write_text(
            file.read_text(encoding="utf-8").replace(",100,", ",101,", 1),
            encoding="utf-8",
            newline="\n",
        )
        tampered = client.get(path)
        assert (tampered.status_code, tampered.json()["code"]) == (
            422,
            "FUTURES_DATA_INVALID",
        )
