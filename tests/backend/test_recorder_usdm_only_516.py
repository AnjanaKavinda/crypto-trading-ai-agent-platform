"""Recorder USD-M only (``owner-answer:orderflow-hybrid-r1`` 1d, #516).

``RECORDER_SPOT_SYMBOLS=none`` records no Spot: no Spot socket, book, REST
snapshot or restart gap; summaries list ``spot: []``; the day Spot stopped
keeps its Spot data; the desk API says "not recorded" (404). Every message,
price and file here is SYNTHETIC.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_recorder_summaries_699 import COMMIT, DAY, DAY_MS, S, trade, write_day
from trading_platform_api import recorder_api
from trading_platform_api.recorder import summaries as sm
from trading_platform_api.recorder import symbols as sy
from trading_platform_api.recorder.runner import Recorder, connections
from trading_platform_api.recorder.storage import RecorderStore

USDM = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT")
PREVIOUS = "2026-11-30"  # SYNTHETIC day before DAY


def test_spot_none_is_explicit_and_usdm_none_is_refused() -> None:
    # The committed ticks file already holds SOLUSDT and BNBUSDT.
    chosen = sy.configured(
        {sy.SYMBOLS_ENV: ",".join(USDM), sy.SPOT_SYMBOLS_ENV: "None"}
    )
    assert chosen == {"spot": (), "usdm": USDM}
    assert sy.configured({}, spot_symbols="none")["spot"] == ()
    # an empty value keeps today's default: a blank variable never stops Spot
    assert sy.configured({sy.SPOT_SYMBOLS_ENV: " "})["spot"] == sy.DEFAULT
    with pytest.raises(sy.SymbolError, match="USD-M must record"):
        sy.configured({sy.SYMBOLS_ENV: "none"})
    with pytest.raises(ValueError, match="at least one USD-M symbol"):
        connections((), ())


def test_runner_opens_no_spot_connection_book_snapshot_or_gap(
    tmp_path: Path,
) -> None:
    conns = connections(USDM, ())
    assert [c.name for c in conns] == ["usdm-market", "usdm-public"]
    assert all("streams=" in c.url and not c.url.endswith("=") for c in conns)
    assert "bnbusdt@depth@100ms" in conns[1].url
    fetched: list[tuple[str, str]] = []

    async def fetch(market: str, symbol: str) -> str:
        fetched.append((market, symbol))
        return json.dumps({"lastUpdateId": 1, "bids": [], "asks": []})

    clock = lambda: datetime(2026, 12, 16, 10, 0, 5, tzinfo=UTC)  # noqa: E731

    async def scenario() -> Recorder:
        recorder = Recorder(
            RecorderStore(tmp_path, clock), fetch, symbols=USDM, spot_symbols=()
        )
        recorder.record_started()
        for conn in recorder.connections:
            recorder.connected(conn)
        task = asyncio.get_running_loop().create_task(recorder.heartbeat())
        await asyncio.sleep(0.05)
        task.cancel()
        recorder.record_stopped()
        recorder.store.close_all()
        return recorder

    recorder = asyncio.run(scenario())
    assert set(recorder.books) == {("usdm", s) for s in USDM}
    assert fetched and {market for market, _ in fetched} == {"usdm"}
    gaps = [json.loads(x) for x in (tmp_path / "gaps.jsonl").read_text().splitlines()]
    assert [(g["market"], g["kind"]) for g in gaps] == [
        ("usdm", "STARTED"),
        ("usdm", "STOPPED"),
    ]
    health = json.loads((tmp_path / "health.json").read_text())
    assert set(health["connections"]) == {"usdm-market", "usdm-public"}
    assert not (tmp_path / "data" / "spot").exists()


def test_summaries_list_no_spot_and_the_api_says_not_recorded(
    tmp_path: Path,
) -> None:
    write_day(tmp_path)
    manifest = sm.build_day(
        tmp_path, DAY, COMMIT, {"spot": (), "usdm": ("BTCUSDT", "ETHUSDT")}
    )
    assert manifest["symbols"]["spot"] == []
    assert not [f for f in manifest["files"] if f["market"] == "spot"]
    assert sm.verify_day(tmp_path, DAY) is None  # retention can still verify it
    pulled = tmp_path / "summaries"
    with pytest.raises(recorder_api.StrategySignalApiError) as spot:
        recorder_api.footprint_view(
            pulled, "spot", "BTCUSDT", "1m", None, S, S + 60_000
        )
    assert spot.value.status == 404
    assert spot.value.code == "RECORDER_NOT_RECORDED"
    assert "spot BTCUSDT was not recorded on 2026-12-01" in spot.value.detail
    with pytest.raises(recorder_api.StrategySignalApiError) as book:
        recorder_api.book_view(pulled, "spot", "ETHUSDT", None, S, S + 60_000, 5)
    assert book.value.code == "RECORDER_NOT_RECORDED"
    served = recorder_api.footprint_view(
        pulled, "usdm", "BTCUSDT", "1m", None, S, S + 60_000
    )
    assert served["market"] == "usdm" and served["bars"]


def test_the_day_spot_stopped_keeps_its_spot_data(tmp_path: Path) -> None:
    write_day(tmp_path)
    store = RecorderStore(tmp_path, clock=lambda: datetime(2026, 12, 3, tzinfo=UTC))
    store.write(
        "spot", "spot", trade(500, "100000", "0.1", S + 1000, False, 1, 1), S + 1050
    )
    store.close_all()
    usdm_only = {"spot": (), "usdm": ("BTCUSDT", "ETHUSDT")}
    with pytest.raises(sm.SummaryError, match="raw Spot files but Spot is set to none"):
        sm.build_day(tmp_path, DAY, COMMIT, usdm_only)
    assert not (tmp_path / "summaries" / DAY).exists()  # nothing built, raw kept
    # The previous day was summarised with Spot (built elsewhere, then copied).
    other = tmp_path.parent / "previous-root"
    write_day(other, S - DAY_MS)
    sm.build_day(
        other, PREVIOUS, COMMIT, {"spot": sy.DEFAULT, "usdm": ("BTCUSDT", "ETHUSDT")}
    )
    shutil.copytree(other / "summaries" / PREVIOUS, tmp_path / "summaries" / PREVIOUS)
    manifest = sm.build_day(tmp_path, DAY, COMMIT, usdm_only)
    assert manifest["symbols"]["spot"] == list(sy.DEFAULT)
    names = {f["file"] for f in manifest["files"]}
    assert "spot-BTCUSDT-footprint.jsonl.gz" in names
    assert sm.verify_day(tmp_path, DAY) is None
