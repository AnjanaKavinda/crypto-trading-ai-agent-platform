"""Focused tests for the desk's gold reads (#713 part 1).

All files here are SYNTHETIC fixtures in the E11a and candle-CSV formats; none
of the prices, rates or results is real market data.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_futures_api import FETCHED, write_set
from test_signal_engine import FakeSpot
from test_spot_research_api import client_for
from trading_platform_api import futures_api, gold_api
from trading_platform_api.research.candles import format_candle_csv
from trading_platform_api.research.futures_data import (
    HOUR_MS,
    format_dataset,
)

XAU = "/api/research/futures/XAUUSDT"
PAXG = "/api/research/gold/PAXGUSDT"
DAY_MS = 24 * HOUR_MS
START = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp() * 1000)


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    futures_api._CACHE.clear()
    gold_api._CACHE.clear()


GOLD_META = {
    "listed_at": "2025-12-31T00:00:00Z",
    "first_candle": "2026-01-01T00:00:00Z",
    "funding_interval_source": "binance-fundingInfo",
}


def _rows(base: str, step: int, count: int) -> list[list[str]]:
    return [
        [str(at), base, base, base, base, "1", str(at + step - 1)]
        for at in (START + n * step for n in range(count))
    ]


def write_xau(root: Path) -> None:
    """SYNTHETIC XAUUSDT files as the XAU forward check stores them.

    1h klines, premium and mark; 1d klines and premium (no mark); 8h funding.
    """
    folder = root / "xau-forward" / "um-futures"
    folder.mkdir(parents=True)
    datasets = [
        ("klines", "1h", _rows("2600", HOUR_MS, 48)),
        ("premium", "1h", _rows("0.0001", HOUR_MS, 48)),
        ("mark", "1h", _rows("2600.5", HOUR_MS, 48)),
        ("klines", "1d", _rows("2600", DAY_MS, 2)),
        ("premium", "1d", _rows("0.0001", DAY_MS, 2)),
        ("funding", "8h", [[str(START + n * 8 * HOUR_MS), "0.0001"] for n in range(6)]),
    ]
    for name, interval, rows in datasets:
        document = format_dataset(
            rows,
            symbol="XAUUSDT",
            dataset=name,
            fetched_at=FETCHED,
            extra=GOLD_META,
            interval="1h" if name == "funding" else interval,
        )
        (folder / f"XAUUSDT_{name}_{interval}.csv").write_text(
            document, encoding="utf-8", newline="\n"
        )


def write_paxg(root: Path, *, short_at: int | None = None) -> None:
    """SYNTHETIC PAXGUSDT 4h candles in the gold-study file format."""
    step = 4 * HOUR_MS
    rows = []
    for n in range(12):
        at = START + n * step
        close = at + step - 1 if n != short_at else at + HOUR_MS
        rows.append((at, "2600", "2601", "2599", "2600.5", "3", close))
    folder = root / "gold"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "PAXGUSDT_4h.csv").write_text(
        format_candle_csv(
            source="synthetic",
            symbol="PAXGUSDT",
            timeframe="4h",
            fetched_at=datetime(2026, 1, 3, tzinfo=UTC),
            rows=rows,
        ),
        encoding="utf-8",
        newline="\n",
    )


def test_xau_reads_the_forward_folder_at_validated_intervals_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_xau(tmp_path)
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        hourly = client.get(XAU, params={"limit": 5})
        assert hourly.status_code == 200, hourly.text
        body = hourly.json()
        assert len(body["perp_candles"]) == 5 and len(body["mark_candles"]) == 5
        assert body["data_folder"] == "xau-forward/um-futures"
        # XAUUSDT is in the committed recorder-symbol-ticks.json (#516)
        assert body["order_flow"] == {"recorded": True, "reason": None}
        daily = client.get(XAU, params={"interval": "1d"}).json()
        assert daily["perp_candles"][-1]["close"] == "2600"
        assert daily["mark_candles"] is None
        assert daily["mark_unavailable_reason"].startswith("MARK_NOT_STORED_AT_1D")
        refused = client.get(XAU, params={"interval": "4h"})
        assert (refused.status_code, refused.json()["code"]) == (
            422,
            "FUTURES_INTERVAL_NOT_VALIDATED",
        )
        listed = client.get("/api/research/futures/symbols").json()
        assert listed["symbol_intervals"] == {"XAUUSDT": ["1h", "1d"]}


def test_btc_reports_order_flow_recorded(tmp_path: Path) -> None:
    write_set(tmp_path)
    assert futures_api.futures_view(tmp_path, "BTCUSDT", 5)["order_flow"] == {
        "recorded": True,
        "reason": None,
    }


def test_paxg_serves_validated_gold_file_with_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_paxg(tmp_path, short_at=3)
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        ok = client.get(PAXG, params={"limit": 4})
        assert ok.status_code == 200, ok.text
        assert ok.headers["cache-control"] == "no-store"
        body = ok.json()
        assert body["research_only"] and body["interval"] == "4h"
        assert [c["close"] for c in body["candles"]] == ["2600.5"] * 4
        assert body["window"]["end"] == "2026-01-03T00:00:00Z"
        source = body["provenance"]
        assert source["file"] == "gold/PAXGUSDT_4h.csv" and source["rows"] == 12
        assert len(source["file_sha256"]) == 64
        assert source["accepted_exchange_events"] == [
            "SHORT_CANDLE 2026-01-01T12:00:00Z"
        ]
        assert body["order_flow"]["recorded"] is False
        assert not any(body["authority"].values())


def test_paxg_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        monkeypatch.delenv(futures_api.ROOT_ENV, raising=False)
        assert client.get(PAXG).json()["code"] == "GOLD_DATA_NOT_CONFIGURED"
        monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
        missing = client.get(PAXG)
        assert (missing.status_code, missing.json()["code"]) == (
            404,
            "GOLD_DATA_NOT_FOUND",
        )
        assert client.get(PAXG, params={"interval": "1d"}).status_code == 422
        other = client.get("/api/research/gold/XAUUSDT")
        assert other.json()["code"] == "GOLD_SYMBOL_NOT_RESEARCH"
        write_paxg(tmp_path)
        file = tmp_path / "gold" / "PAXGUSDT_4h.csv"
        file.write_text(
            file.read_text(encoding="utf-8").replace(",2601,", ",2599,", 1),
            encoding="utf-8",
            newline="\n",
        )
        broken = client.get(PAXG)
        assert (broken.status_code, broken.json()["code"]) == (
            422,
            "GOLD_DATA_INVALID",
        )
