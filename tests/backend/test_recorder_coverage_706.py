"""#706: book snapshots near the covered range's edge, adaptive REST snapshots,
the clipped coverage figure and the rebuild of older-schema summaries.

All market data here is SYNTHETIC (invented prices, ids and times).
"""

from __future__ import annotations

import asyncio
import gzip
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from trading_platform_api import recorder_api
from trading_platform_api.recorder.runner import Recorder, connections
from trading_platform_api.recorder.storage import RecorderStore
from trading_platform_api.recorder.summaries import (
    SCALE,
    SCHEMA,
    Book,
    Replay,
    build_day,
    buildable_days,
    verify_day,
)

COMMIT = "a" * 40
DAY = "2026-12-01"  # SYNTHETIC
S = int(datetime(2026, 12, 1, tzinfo=UTC).timestamp() * 1000)


def depth(first: int, final: int, previous: int, t: int, bids=(), asks=()) -> str:
    data = {"e": "depthUpdate", "E": t, "T": t, "s": "BTCUSDT", "U": first, "u": final}
    data |= {"pu": previous, "b": [list(b) for b in bids], "a": [list(a) for a in asks]}
    return json.dumps({"stream": "btcusdt@depth@100ms", "data": data})


def write_drift_day(root: Path) -> None:
    """The price moves up past the snapshot's range [99990, 100010]."""
    snapshot = {
        "lastUpdateId": 1000,
        "bids": [["99995", "1"], ["99990", "1"]],
        "asks": [["100005", "1"], ["100010", "1"]],
    }
    records = [
        (
            S - 2000,
            "rest-snapshot",
            json.dumps({"stream": "btcusdt@depthSnapshot", "data": snapshot}),
        ),
        (S - 950, "usdm-public", depth(999, 1001, 998, S - 1000)),
        # +3 s: both asks inside the range are taken; a new ask appears above
        # hi (outside the range, unknown to the book); a bid appears inside.
        (
            S + 3010,
            "usdm-public",
            depth(
                1002,
                1002,
                1001,
                S + 3000,
                bids=[("100005", "3")],
                asks=[("100005", "0"), ("100010", "0"), ("100015", "2")],
            ),
        ),
        (S + 8010, "usdm-public", depth(1003, 1003, 1002, S + 8000)),
        (S + 12010, "usdm-public", depth(1010, 1010, 1009, S + 12000)),  # break
    ]
    store = RecorderStore(root, clock=lambda: datetime(2026, 12, 3, tzinfo=UTC))
    for recv, conn, raw in sorted(records):
        store.write("usdm", conn, raw, recv)
    store.close_all()


def book_lines(root: Path) -> list[dict]:
    path = root / "summaries" / DAY / "usdm-BTCUSDT-book.jsonl.gz"
    with gzip.open(path, "rt") as handle:
        return [json.loads(line) for line in handle]


def test_drift_to_the_edge_lists_the_covered_side_not_a_gap(tmp_path: Path) -> None:
    write_drift_day(tmp_path)
    manifest = build_day(tmp_path, DAY, COMMIT)
    first, drifted, broken = book_lines(tmp_path)[:3]
    assert (
        first["status"] == "OK" and first["bid"] == "99995" and first["ask"] == "100005"
    )
    # Before #706 this slot was {"status": "GAP", "reason": "EMPTY_SIDE"}.
    assert drifted == {
        "t": S + 5000,
        "status": "OK",
        "bid": None,  # the true best bid may be above hi: unknown, not estimated
        "ask": None,
        "outside_covered_range": "ask",
        "lo": "99990",
        "hi": "100010",
        # exact inside [lo, hi]: the ask side truly has no level there now
        "rows": [["99990", "1", "0"], ["99995", "1", "0"], ["100005", "3", "0"]],
    }
    # A real sequence break is still a GAP.
    assert broken == {"t": S + 10000, "status": "GAP", "reason": "SEQUENCE_BREAK"}
    book = next(
        f
        for f in manifest["files"]
        if f["kind"] == "book" and f["market"] == "usdm" and f["symbol"] == "BTCUSDT"
    )
    assert book["snapshots_partial"] == 1 and book["snapshots_ok"] == 2
    served = recorder_api.book_view(
        tmp_path / "summaries", "usdm", "BTCUSDT", "5", S, S + 10_000, 5
    )
    assert served["snapshots"][1]["outside_covered_range"] == "ask"
    assert served["snapshots"][1]["bid"] is None


def test_band_covered_fraction_is_clipped_to_one() -> None:
    """Row rounding used to list up to two rows beyond the band (> 1, e.g.
    ETH 1.036 on 2026-12-11); the share of the band listed is now <= 1."""
    wide = {
        "lastUpdateId": 1,
        "bids": [[str(p), "1"] for p in range(3400, 3500)],
        "asks": [[str(p), "1"] for p in range(3501, 3600)],
    }
    replay = Replay("usdm", wide)
    book = Book("usdm", "ETHUSDT", S, {}, out=None)
    assert book._band(
        replay, Decimal("3500.25") * SCALE, track=True
    )  # ticks is not None
    assert book.coverage == [Decimal(1)]


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def test_adaptive_snapshot_once_per_minimum_interval(tmp_path: Path) -> None:
    clock = Clock(datetime(2026, 12, 1, 0, 0, tzinfo=UTC))
    fetched: list[tuple[str, str]] = []

    async def fetch(market: str, symbol: str) -> str:
        fetched.append((market, symbol))
        return json.dumps(
            {
                "lastUpdateId": 5,
                "bids": [["99900", "1"], ["99800", "1"]],
                "asks": [["100100", "1"], ["100200", "1"]],
            }
        )

    market = next(c for c in connections() if c.name == "usdm-market")

    def trade(price: str) -> str:
        data = {
            "e": "aggTrade",
            "s": "BTCUSDT",
            "a": 1,
            "p": price,
            "q": "1",
            "f": 1,
            "l": 1,
            "T": 1,
            "m": False,
        }
        return json.dumps({"stream": "btcusdt@aggTrade", "data": data})

    async def scenario() -> Recorder:
        recorder = Recorder(RecorderStore(tmp_path, clock=clock), fetch, clock=clock)
        await recorder._snapshot("usdm", "BTCUSDT", apply=False)  # range 99800..100200
        assert fetched == [("usdm", "BTCUSDT")]
        recorder.handle(market, trade("100000"))  # centre: no extra snapshot
        recorder.handle(market, trade("100149"))  # 0.745 of the half-range: none
        await asyncio.sleep(0)
        assert len(fetched) == 1
        recorder.handle(market, trade("100150"))  # within 25% of the edge
        recorder.handle(market, trade("100190"))  # same minute: no second request
        await asyncio.sleep(0)
        assert len(fetched) == 2
        clock.now += timedelta(seconds=59)
        recorder.handle(market, trade("100190"))
        await asyncio.sleep(0)
        assert len(fetched) == 2
        clock.now += timedelta(seconds=1)
        recorder.handle(market, trade("100190"))  # 60 s later: allowed again
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert len(fetched) == 3
        recorder.store.close_all()
        return recorder

    recorder = asyncio.run(scenario())
    assert recorder.adaptive_snapshots == 2
    assert recorder.health_body()["adaptive_snapshots_since_start"] == 2
    # every extra snapshot is a recorded rest-snapshot line, nothing else changes
    lines = []
    for path in sorted((tmp_path / "data" / "usdm").rglob("*.gz")):
        with gzip.open(path, "rt") as handle:
            lines += [json.loads(line) for line in handle]
    assert [line["conn"] for line in lines].count("rest-snapshot") == 3


def test_older_schema_summaries_are_rebuilt_and_never_verify(tmp_path: Path) -> None:
    write_drift_day(tmp_path)
    build_day(tmp_path, DAY, COMMIT)
    path = tmp_path / "summaries" / DAY / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["schema"] = "of5-recorder-summary-v1"
    path.write_text(json.dumps(manifest))
    assert (
        verify_day(tmp_path, DAY) == "SUMMARY_MANIFEST_MISMATCH"
    )  # retention keeps raw
    assert DAY in buildable_days(tmp_path, datetime(2026, 12, 3, tzinfo=UTC))
    rebuilt = build_day(tmp_path, DAY, COMMIT)
    assert rebuilt["schema"] == SCHEMA
    assert verify_day(tmp_path, DAY) is None
    assert not (tmp_path / "summaries" / f".{DAY}.retired").exists()
    assert DAY not in buildable_days(tmp_path, datetime(2026, 12, 3, tzinfo=UTC))


def test_adaptive_snapshot_is_not_duplicated_while_one_is_in_flight(
    tmp_path: Path,
) -> None:
    """A slow or failing REST snapshot (retrying with backoff) never gets a
    second adaptive request for the same book until it has finished."""
    clock = Clock(datetime(2026, 12, 1, 0, 0, tzinfo=UTC))
    release = None
    calls: list[str] = []
    body = json.dumps(
        {
            "lastUpdateId": 5,
            "bids": [["99900", "1"], ["99800", "1"]],
            "asks": [["100100", "1"], ["100200", "1"]],
        }
    )

    async def fetch(market: str, symbol: str) -> str:
        calls.append(symbol)
        if len(calls) > 1:
            assert release is not None
            await release.wait()  # the adaptive request hangs
        return body

    market = next(c for c in connections() if c.name == "usdm-market")
    data = {
        "e": "aggTrade",
        "s": "BTCUSDT",
        "a": 1,
        "p": "100190",
        "q": "1",
        "f": 1,
        "l": 1,
        "T": 1,
        "m": False,
    }
    raw = json.dumps({"stream": "btcusdt@aggTrade", "data": data})

    async def scenario() -> Recorder:
        nonlocal release
        release = asyncio.Event()
        recorder = Recorder(RecorderStore(tmp_path, clock=clock), fetch, clock=clock)
        await recorder._snapshot("usdm", "BTCUSDT", apply=False)
        recorder.handle(market, raw)
        await asyncio.sleep(0)
        clock.now += timedelta(seconds=120)  # past the minimum interval
        recorder.handle(market, raw)
        await asyncio.sleep(0)
        assert len(calls) == 2  # still the one in-flight adaptive request
        release.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        recorder.handle(market, raw)  # finished: a new one may start
        await asyncio.sleep(0)
        assert len(calls) == 3
        await asyncio.sleep(0)
        recorder.store.close_all()
        return recorder

    assert asyncio.run(scenario()).adaptive_snapshots == 2
