"""Focused tests for the OF5 public-data recorder (#603).

Every message, snapshot and id here is a SYNTHETIC fixture; no network.
"""

from __future__ import annotations

import asyncio
import gzip
import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

from trading_platform_api.recorder.runner import Recorder, connections
from trading_platform_api.recorder.sequencer import (
    AWAITING_SNAPSHOT,
    LIVE,
    DepthSequencer,
)
from trading_platform_api.recorder.storage import RecorderStore, day_summary

T0 = datetime(2026, 12, 5, 10, 59, 58, tzinfo=UTC)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def test_spot_sequence_bridges_snapshot_then_detects_a_gap() -> None:
    book = DepthSequencer("spot")
    for first, final in ((95, 99), (100, 104), (105, 110)):
        assert book.on_event(first, final, None) is None  # buffered
    assert book.apply_snapshot(102) is None  # 95-99 dropped, 100-104 bridges 103
    assert book.status == LIVE and book.last_u == 110
    assert book.on_event(111, 115, None) is None
    gap = book.on_event(117, 120, None)
    assert gap == "SEQUENCE_GAP expected 116 got 117"
    assert book.status == AWAITING_SNAPSHOT


def test_spot_snapshot_older_than_stream_is_not_bridged() -> None:
    book = DepthSequencer("spot")
    book.on_event(200, 205, None)
    reason = book.apply_snapshot(150)
    assert reason is not None and reason.startswith("SNAPSHOT_NOT_BRIDGED")
    assert book.status == AWAITING_SNAPSHOT


def test_usdm_uses_previous_final_id() -> None:
    book = DepthSequencer("usdm")
    assert book.apply_snapshot(100) is None
    assert book.on_event(90, 99, 89) is None  # older than the snapshot
    assert book.on_event(98, 103, 97) is None  # U <= 100 <= u bridges
    assert book.on_event(104, 108, 103) is None
    assert book.on_event(110, 112, 109) == "SEQUENCE_GAP expected 108 got 109"


def test_store_rotates_hourly_with_manifest_sha256(tmp_path: Path) -> None:
    clock = Clock(T0)
    store = RecorderStore(tmp_path, clock)
    t0 = int(T0.timestamp() * 1000)
    store.write("spot", "spot", '{"stream":"x","data":{"p":"1.10"}}', t0)
    store.write("spot", "spot", '{"stream":"x","data":{"p":"1.20"}}', t0 + 3000)
    clock.now = T0 + timedelta(seconds=5)
    store.rotate()
    store.close_all()
    manifest = tmp_path / "manifests" / "2026-12-05.jsonl"
    entries = [json.loads(line) for line in manifest.read_text().splitlines()]
    assert [e["records"] for e in entries] == [1, 1]
    first = tmp_path / entries[0]["file"]
    assert first.name == "spot-20261205T10-0.jsonl.gz"
    assert entries[1]["file"].endswith("spot-20261205T11-0.jsonl.gz")
    assert sha256(first.read_bytes()).hexdigest() == entries[0]["sha256"]
    line = json.loads(gzip.decompress(first.read_bytes()).decode())
    assert line["msg"]["data"]["p"] == "1.10"  # exchange text kept exactly
    # A restart in the same hour starts a new segment; nothing is reopened.
    store.write("spot", "spot", "{}", t0)
    store.close_all()
    assert (first.parent / "spot-20261205T10-1.jsonl.gz").exists()
    summary = day_summary(tmp_path, "2026-12-05")
    assert summary["markets"]["spot"]["files"] == 3
    assert summary["total_bytes"] > 0


def depth(symbol: str, first: int, final: int, previous: int | None = None) -> str:
    data = {"e": "depthUpdate", "s": symbol, "U": first, "u": final}
    if previous is not None:
        data["pu"] = previous
    return json.dumps({"stream": f"{symbol.lower()}@depth@100ms", "data": data})


def test_recorder_records_gaps_and_resyncs(tmp_path: Path) -> None:
    clock = Clock(T0)
    fetched: list[tuple[str, str]] = []

    async def fetch(market: str, symbol: str) -> str:
        fetched.append((market, symbol))
        return json.dumps({"lastUpdateId": 102, "bids": [], "asks": []})

    async def scenario() -> Recorder:
        recorder = Recorder(RecorderStore(tmp_path, clock), fetch)
        spot = next(c for c in recorder.connections if c.name == "spot")
        recorder.handle(spot, depth("BTCUSDT", 100, 104))
        recorder.connected(spot)
        await asyncio.sleep(0.01)
        assert recorder.books[("spot", "BTCUSDT")].status == LIVE
        recorder.handle(spot, depth("BTCUSDT", 105, 106))
        recorder.handle(spot, depth("BTCUSDT", 200, 201))  # gap
        await asyncio.sleep(0.01)
        recorder.disconnected(spot, "ConnectionClosed")
        recorder.store.health(recorder.health_body())
        recorder.store.close_all()
        return recorder

    recorder = asyncio.run(scenario())
    gaps = [json.loads(x) for x in (tmp_path / "gaps.jsonl").read_text().splitlines()]
    kinds = [g["kind"] for g in gaps]
    assert kinds[0] == "SEQUENCE_GAP expected 107 got 200"
    assert kinds[-1] == "DISCONNECTED ConnectionClosed"
    assert fetched.count(("spot", "BTCUSDT")) >= 2  # initial sync + re-sync
    health = json.loads((tmp_path / "health.json").read_text())
    assert health["connections"]["spot"] == "DISCONNECTED"
    assert health["gaps_total"] == recorder.gaps_total == len(gaps)
    data = sorted((tmp_path / "data" / "spot").rglob("*.jsonl.gz"))
    lines = [
        json.loads(line)
        for path in data
        for line in gzip.decompress(path.read_bytes()).decode().splitlines()
    ]
    assert any(line["conn"] == "rest-snapshot" for line in lines)
    assert sum(line["conn"] == "spot" for line in lines) == 3


def test_public_stream_urls_only() -> None:
    urls = [c.url for c in connections()]
    assert all(url.startswith("wss://") for url in urls)
    assert all("listenKey" not in url and "@" in url for url in urls)
    assert "btcusdt@forceOrder" in urls[1] and "ethusdt@markPrice@1s" in urls[1]
