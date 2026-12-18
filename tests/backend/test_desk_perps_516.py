"""Focused tests for the desk's four added perpetuals (owner request
2026-12-18, #516).

All files here are SYNTHETIC (invented prices and rates, no network).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_futures_api import write_set
from test_signal_engine import FakeSpot
from test_spot_research_api import client_for
from trading_platform_api import futures_api
from trading_platform_api.research.futures_data import format_dataset

START = datetime(2026, 11, 1, tzinfo=UTC)
END = datetime(2026, 12, 10, tzinfo=UTC)
FETCHED = datetime(2026, 12, 10, 1, tzinfo=UTC)
STEP = {"1h": timedelta(hours=1), "4h": timedelta(hours=4), "1d": timedelta(days=1)}
FOUR = ["DOGEUSDT", "ADAUSDT", "LINKUSDT", "AVAXUSDT"]
URL = "/api/research/futures/desk-perps"
LISTING = {
    "listed_at": "2026-11-01T00:00:00Z",
    "first_candle": "2026-11-01T00:00:00Z",
    "funding_interval_source": "fundingInfo",
}


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def store(root: Path, symbol: str) -> None:
    """SYNTHETIC desk files of one listed perpetual at 1h, 4h and 1d."""
    folder = root / "um-futures"
    folder.mkdir(parents=True, exist_ok=True)

    def write(dataset: str, rows: list[list[str]], interval: str, stated: str) -> None:
        document = format_dataset(
            rows,
            symbol=symbol,
            dataset=dataset,
            fetched_at=FETCHED,
            interval=interval,
            extra=LISTING,
        )
        (folder / f"{symbol}_{dataset}_{stated}.csv").write_text(
            document, encoding="utf-8", newline="\n"
        )

    for interval, step in STEP.items():
        candles = [
            [str(_ms(at)), "100", "101", "99", "100.5", "1", str(_ms(at + step) - 1)]
            for at in (START + n * step for n in range((END - START) // step))
        ]
        for dataset in ("klines", "premium", "mark"):
            write(dataset, candles, interval, interval)
    eight = timedelta(hours=8)
    write(
        "funding",
        [
            [str(_ms(START + n * eight)), "0.0001"]
            for n in range((END - START) // eight)
        ],
        "1h",
        "8h",
    )


@pytest.fixture(autouse=True)
def _clear() -> None:
    futures_api._CACHE.clear()
    futures_api._CHECKS.clear()


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for symbol in FOUR:
        store(tmp_path, symbol)
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    return tmp_path


def tamper(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace(",100,", ",100.25,", 1), encoding="utf-8", newline="\n"
    )


def test_the_four_are_listed_and_open_like_any_perpetual(root: Path) -> None:
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        answer = client.get(URL)
        assert answer.status_code == 200, answer.text
        assert answer.headers["cache-control"] == "no-store"
        body = answer.json()
        assert [item["symbol"] for item in body["instruments"]] == FOUR
        assert body["hidden"] == [] and body["research_only"] is True
        first = body["instruments"][0]
        # How current it is (owner-answer:desk-live-updates): added fields.
        added = ("as_of", "next_update_expected_at", "stale", "stale_reason")
        assert first["as_of"] == first["last_1h_close"]
        assert {k: v for k, v in first.items() if k not in added} == {
            "symbol": "DOGEUSDT",
            "shown": True,
            "instrument_id": "DOGE-USDT-PERP",
            "venue": "BINANCE-USDM",
            "intervals": ["1h", "4h", "1d"],
            "fetched_at": FETCHED.isoformat(),
            "last_1h_close": "2026-12-10T00:00:00Z",
            "order_flow": {
                "recorded": False,
                "reason": "ORDER_FLOW_NOT_RECORDED "
                "(the recorder does not record this symbol)",
            },
        }
        assert not futures_api._CACHE, "the check keeps no candles in memory"
        for symbol in FOUR:
            for interval in ("1h", "4h", "1d"):
                view = client.get(
                    f"/api/research/futures/{symbol}", params={"interval": interval}
                )
                assert view.status_code == 200, view.text
                assert view.json()["funding"] and view.json()["premium_index"]


def test_a_coin_that_fails_validation_is_hidden_with_its_reason(root: Path) -> None:
    folder = root / "um-futures"
    tamper(folder / "ADAUSDT_premium_4h.csv")
    (folder / "LINKUSDT_klines_1d.csv").unlink()
    (folder / "AVAXUSDT_mark_1h.csv").unlink()  # optional, as for every perpetual
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        body = client.get(URL).json()
        assert [item["symbol"] for item in body["instruments"]] == [
            "DOGEUSDT",
            "AVAXUSDT",
        ]
        ada, link = body["hidden"]
        assert (ada["symbol"], ada["code"]) == ("ADAUSDT", "FUTURES_DATA_INVALID")
        assert "premium 4h failed validation" in ada["reason"]
        assert "SHA256 mismatch" in ada["reason"]
        assert link == {
            "symbol": "LINKUSDT",
            "shown": False,
            "code": "FUTURES_DATA_NOT_FOUND",
            "reason": "LINKUSDT klines 1d: no file fetched yet",
        }
        # A file repaired by the next fetch is checked again and listed.
        store(root, "ADAUSDT")
        store(root, "LINKUSDT")
        again = client.get(URL).json()
        assert [item["symbol"] for item in again["instruments"]] == FOUR
        # One that goes bad after it was listed is hidden on the next read.
        tamper(folder / "DOGEUSDT_klines_1h.csv")
        assert client.get(URL).json()["hidden"][0]["symbol"] == "DOGEUSDT"


def test_a_file_whose_header_is_broken_hides_only_its_coin(root: Path) -> None:
    (root / "um-futures" / "AVAXUSDT_klines_1h.csv").write_text("broken", "utf-8")
    (root / "um-futures" / "DOGEUSDT_funding_4h.csv").write_text("second", "utf-8")
    body = futures_api.desk_perps_view(root)
    assert [item["symbol"] for item in body["instruments"]] == ["ADAUSDT", "LINKUSDT"]
    assert [item["symbol"] for item in body["hidden"]] == ["DOGEUSDT", "AVAXUSDT"]
    assert "more than one funding file" in body["hidden"][0]["reason"]


def test_without_a_data_folder_nothing_is_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        monkeypatch.delenv(futures_api.ROOT_ENV, raising=False)
        unset = client.get(URL)
        assert (unset.status_code, unset.json()["code"]) == (
            503,
            "FUTURES_DATA_NOT_CONFIGURED",
        )
        monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
        body = client.get(URL).json()
        assert body["instruments"] == []
        assert [item["symbol"] for item in body["hidden"]] == FOUR


def test_existing_list_and_responses_are_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_set(tmp_path)  # BTCUSDT
    store(tmp_path, "DOGEUSDT")
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    paths = [f"/api/research/futures/{s}" for s in ("BTCUSDT", "DOGEUSDT", "ETHUSDT")]
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        assert client.get("/api/research/futures/symbols").json() == {
            "label": "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER",
            "symbols": "BTCUSDT ETHUSDT BNBUSDT SOLUSDT XRPUSDT DOGEUSDT ADAUSDT "
            "AVAXUSDT LINKUSDT LTCUSDT DOTUSDT TRXUSDT BCHUSDT XAUUSDT".split(),
            "intervals": list(futures_api.FUTURES_INTERVALS),
            "symbol_intervals": {"XAUUSDT": ["1h", "1d"]},
            "research_only": True,
        }
        before = [client.get(path) for path in paths]
        client.get(URL)
        after = [client.get(path) for path in paths]
    assert [r.status_code for r in before] == [200, 200, 404]
    assert [r.content for r in before][:2] == [r.content for r in after][:2]
    assert set(before[0].json()) == {
        *("label", "symbol", "market", "research_only", "temporal_context"),
        *("interval", "window", "perp_candles", "premium_index", "funding"),
        *("funding_interval_ms", "mark_candles", "mark_unavailable_reason"),
        *("provenance", "order_flow", "data_folder", "authority"),
        *("as_of", "next_update_expected_at", "stale", "stale_reason"),
        "served_from",
    }
