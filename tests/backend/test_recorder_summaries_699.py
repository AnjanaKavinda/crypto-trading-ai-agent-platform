"""#699 part 1: recorder summaries, GAP rules, 7-day raw retention, health.

All market data here is SYNTHETIC (invented prices, ids and times); nothing is
a real Binance record.
"""

from __future__ import annotations

import gzip
import json
import shutil
from collections import namedtuple
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from trading_platform_api.recorder import retention as retention_module
from trading_platform_api.recorder.retention import (
    maintain,
    plan_retention,
    storage_status,
)
from trading_platform_api.recorder.runner import Recorder
from trading_platform_api.recorder.storage import RecorderStore
from trading_platform_api.recorder.summaries import (
    LABEL,
    SummaryError,
    build_day,
    buildable_days,
    verify_day,
)

COMMIT = "a" * 40
DAY = "2026-12-01"  # SYNTHETIC day
S = int(datetime(2026, 12, 1, tzinfo=UTC).timestamp() * 1000)
DAY_MS = 86_400_000


def trade(a: int, price: str, qty: str, t: int, maker: bool, f: int, last: int) -> str:
    data = {"e": "aggTrade", "E": t, "s": "BTCUSDT", "a": a, "p": price, "q": qty}
    data |= {"f": f, "l": last, "T": t, "m": maker}
    return json.dumps({"stream": "btcusdt@aggTrade", "data": data})


def depth(first: int, final: int, previous: int, t: int, bids=(), asks=()) -> str:
    data = {"e": "depthUpdate", "E": t, "T": t, "s": "BTCUSDT", "U": first, "u": final}
    data |= {"pu": previous, "b": [list(b) for b in bids], "a": [list(a) for a in asks]}
    return json.dumps({"stream": "btcusdt@depth@100ms", "data": data})


def snapshot(last_id: int) -> str:
    data = {
        "lastUpdateId": last_id,
        "bids": [["99990", "1"], ["99000", "2"]],
        "asks": [["100010", "1"], ["101000", "2"]],
    }
    return json.dumps({"stream": "btcusdt@depthSnapshot", "data": data})


def write_day(root: Path, day_start: int = S) -> None:
    """A SYNTHETIC usdm day: warm-up before midnight, day records, next-day tail."""
    s = day_start
    records = [
        (s - 2000, "rest-snapshot", snapshot(1000)),
        (
            s - 950,
            "usdm-public",
            depth(999, 1001, 998, s - 1000, bids=[("99990", "3")]),
        ),
        (s - 400, "usdm-market", trade(100, "99999", "0.1", s - 500, False, 1, 1)),
        (
            s + 1050,
            "usdm-market",
            trade(101, "100000.5", "0.010", s + 1000, False, 2, 3),
        ),
        (s + 2010, "usdm-public", depth(1002, 1003, 1001, s + 2000)),
        (
            s + 2050,
            "usdm-market",
            trade(102, "100000.9", "0.020", s + 2000, True, 4, 4),
        ),
        (s + 7010, "usdm-public", depth(1004, 1005, 1003, s + 7000)),
        (s + 12010, "usdm-public", depth(1006, 1007, 1005, s + 12000)),
        (s + 17010, "usdm-public", depth(1010, 1011, 1009, s + 17000)),  # break
        (s + 22010, "usdm-public", depth(1012, 1013, 1011, s + 22000)),
        (s + 23000, "rest-snapshot", snapshot(2000)),
        (s + 24010, "usdm-public", depth(1999, 2001, 1998, s + 24000)),
        (s + 27010, "usdm-public", depth(2002, 2003, 2001, s + 27000)),
        (s + 31010, "usdm-public", depth(2004, 2005, 2003, s + 31000)),
        (
            s + 61050,
            "usdm-market",
            trade(103, "100001.0", "0.5", s + 61000, False, 5, 5),
        ),
        (
            s + 180050,
            "usdm-market",
            trade(105, "100002", "0.1", s + 180001, False, 7, 7),
        ),
        (
            s + DAY_MS + 600,
            "usdm-market",
            trade(106, "100003", "0.1", s + DAY_MS + 500, True, 8, 8),
        ),
    ]
    store = RecorderStore(root, clock=lambda: datetime(2026, 12, 3, tzinfo=UTC))
    for recv, conn, raw in sorted(records):
        store.write("usdm", conn, raw, recv)
    store.close_all()
    gaps = [
        {
            "recorded_at": iso(s + 6000),
            "market": "usdm",
            "symbol": None,
            "conn": "usdm-public",
            "kind": "DISCONNECTED closed by server",
        },
        {
            "recorded_at": iso(s + 5 * 60000 + 10),
            "market": "usdm",
            "symbol": None,
            "conn": "usdm-market",
            "kind": "DISCONNECTED ConnectionClosed",
        },
    ]
    with (root / "gaps.jsonl").open("a") as handle:
        for entry in gaps:
            handle.write(json.dumps(entry) + "\n")


def iso(ms: int) -> str:
    moment = datetime.fromtimestamp(ms / 1000, UTC).isoformat(timespec="milliseconds")
    return moment.replace("+00:00", "Z")


def lines(root: Path, name: str, day: str = DAY) -> list[dict]:
    with gzip.open(root / "summaries" / day / name, "rt") as handle:
        return [json.loads(line) for line in handle]


@pytest.fixture
def built(tmp_path: Path) -> Path:
    write_day(tmp_path)
    build_day(tmp_path, DAY, COMMIT)
    return tmp_path


def test_footprint_from_known_trades(built: Path) -> None:
    minutes = lines(built, "usdm-BTCUSDT-footprint.jsonl.gz")
    assert len(minutes) == 1440
    assert minutes[0] == {
        "t": S,
        "status": "OK",
        "rows": [["100000", "0.01", "0.02", 2, 1]],  # 1 USDT row; buy 2 trades, sell 1
    }
    assert minutes[4] == {
        "t": S + 4 * 60000,
        "status": "OK",
        "rows": [],
    }  # ids continuous
    assert minutes[1439]["status"] == "OK"  # confirmed by the next day's trade 106


def test_gaps_are_marked_never_filled(built: Path) -> None:
    minutes = lines(built, "usdm-BTCUSDT-footprint.jsonl.gz")
    # trade 104 is missing between minute 1 and minute 3: all three are GAP,
    # and trade 103 (minute 1) is not shown on its own.
    for minute in (1, 2, 3):
        assert minutes[minute] == {
            "t": S + minute * 60000,
            "status": "GAP",
            "reason": "TRADE_ID_GAP",
        }
    assert minutes[5]["reason"] == "RECORDER_DISCONNECTED"  # gaps.jsonl, trade conn
    spot = lines(built, "spot-BTCUSDT-footprint.jsonl.gz")
    assert {m["status"] for m in spot} == {"GAP"}  # nothing recorded: nothing invented
    manifest = json.loads((built / "summaries" / DAY / "manifest.json").read_text())
    assert len(manifest["recorder_gaps"]) == 2


def test_book_snapshots_only_from_a_sequence_checked_book(built: Path) -> None:
    snaps = lines(built, "usdm-BTCUSDT-book.jsonl.gz")
    assert len(snaps) == 17280
    assert snaps[0] == {
        "t": S,
        "status": "OK",
        "bid": "99990",
        "ask": "100010",
        "lo": "99500",
        "hi": "100505",
        "rows": [["99990", "3", "0"], ["100010", "0", "1"]],
    }
    reasons = [s.get("reason") for s in snaps[:8]]
    assert reasons == [
        None,
        "RECORDER_DISCONNECTED",  # gaps.jsonl on the depth connection
        None,
        "SEQUENCE_BREAK",  # the diff at +17 s does not follow +12 s
        "BOOK_NOT_SYNCED",  # re-syncing: no snapshot
        None,  # bridged from the +23 s REST snapshot, confirmed by +27 s
        None,
        "NO_LATER_EVENT",  # nothing proves the book after +31 s
    ]


def test_build_is_deterministic_with_provenance(tmp_path: Path) -> None:
    first, second = tmp_path / "one", tmp_path / "two"
    write_day(first)
    shutil.copytree(first, second)
    a, b = build_day(first, DAY, COMMIT), build_day(second, DAY, COMMIT)
    assert a == b
    for item in a["files"]:
        assert (first / "summaries" / DAY / item["file"]).read_bytes() == (
            second / "summaries" / DAY / item["file"]
        ).read_bytes()
    assert a["label"] == LABEL and a["code_commit"] == COMMIT
    assert [r["file"].split("/")[2] for r in a["raw_files"]] == [DAY]
    assert len(a["context_files"]) == 2  # the warm-up hour and the next-day hour


def test_build_fails_closed(tmp_path: Path) -> None:
    write_day(tmp_path)
    with pytest.raises(SummaryError, match="40-hex"):
        build_day(tmp_path, DAY, "unknown")
    raw = next((tmp_path / "data" / "usdm" / DAY).glob("*.gz"))
    raw.write_bytes(raw.read_bytes() + b"x")
    with pytest.raises(SummaryError, match="does not match its sha256"):
        build_day(tmp_path, DAY, COMMIT)
    assert not (tmp_path / "summaries" / DAY).exists()


def test_buildable_days_wait_for_the_next_hour_file(tmp_path: Path) -> None:
    write_day(tmp_path)
    early = datetime(2026, 12, 2, 1, 0, tzinfo=UTC)
    assert DAY not in buildable_days(tmp_path, early)
    assert DAY in buildable_days(tmp_path, early + timedelta(minutes=20))


def test_retention_deletes_only_old_verified_days(built: Path) -> None:
    day = date.fromisoformat(DAY)
    assert plan_retention(built, day + timedelta(days=7), 7)["delete"] == []  # not old
    unlisted = built / "data" / "usdm" / DAY / "usdm-20261201T05-0.jsonl.gz"
    unlisted.write_bytes(b"crashed file with no manifest line")
    dry = maintain(
        built,
        COMMIT,
        dry_run=True,
        keep_days=7,
        clock=lambda: datetime(2026, 12, 9, 2, tzinfo=UTC),
    )
    assert [d["day"] for d in dry["would_delete"]] == [DAY]
    # the unsummarised warm-up day is previewed as deleted once a real run builds it
    assert [d["day"] for d in dry["would_delete_after_build"]] == ["2026-11-30"]
    assert dry["would_delete_after_build"][0]["files"] == 1
    assert "2026-11-30" not in dry["kept"]
    assert (
        len(list((built / "data" / "usdm" / DAY).iterdir())) == 2
    )  # dry run: nothing gone
    assert not (built / "retention.jsonl").exists()
    result = maintain(
        built, COMMIT, keep_days=7, clock=lambda: datetime(2026, 12, 9, 2, tzinfo=UTC)
    )
    # maintain also summarised the warm-up day (2026-11-30), so it went too
    assert [d["day"] for d in result["deleted"]] == ["2026-11-30", DAY]
    assert result["unlisted_kept"] == {DAY: [unlisted.relative_to(built).as_posix()]}
    assert unlisted.exists()  # never verified, so never deleted
    log = [json.loads(x) for x in (built / "retention.jsonl").read_text().splitlines()]
    assert log[1]["day"] == DAY and log[1]["bytes"] > 0 and len(log[1]["files"]) == 1
    assert (built / "summaries" / DAY / "manifest.json").exists()
    assert verify_day(built, DAY) is None  # still verifies after the raw deletion


def test_retention_never_deletes_unsummarised_or_unverified_days(
    tmp_path: Path,
) -> None:
    write_day(tmp_path)
    shutil.rmtree(tmp_path / "data" / "usdm" / "2026-11-30")  # no warm-up day here
    (tmp_path / "manifests" / "2026-11-30.jsonl").unlink()
    old = datetime(2026, 12, 9, 2, tzinfo=UTC)
    plan = plan_retention(tmp_path, old.date(), 7)
    assert plan["delete"] == [] and plan["kept"] == {DAY: "NO_SUMMARY"}
    build_day(tmp_path, DAY, COMMIT)
    target = tmp_path / "summaries" / DAY / "usdm-BTCUSDT-book.jsonl.gz"
    target.write_bytes(target.read_bytes() + b"x")
    status = maintain(tmp_path, COMMIT, keep_days=7, clock=lambda: old)
    assert status["deleted"] == []
    assert status["kept"][DAY].startswith("SUMMARY_FILE_SHA256_MISMATCH")
    assert "2026-12-01 SUMMARY_FILE_SHA256_MISMATCH" in status["nothing_deleted_reason"]
    assert any((tmp_path / "data" / "usdm" / DAY).iterdir())
    assert storage_status(tmp_path)["kept"][DAY].startswith("SUMMARY_FILE_SHA256")


def test_health_reports_disk_and_storage_without_changing_existing_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fetch(market: str, symbol: str) -> str:
        return "{}"

    recorder = Recorder(RecorderStore(tmp_path), fetch)
    body = recorder.health_body()
    for key in (
        "updated_at",
        "connections",
        "books",
        "gaps_total",
        "recent_gaps",
        "note",
    ):
        assert key in body
    assert body["storage"]["status"] == "NOT_RUN"
    assert "nothing is deleted" in body["storage"]["nothing_deleted_reason"]
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(
        retention_module.shutil, "disk_usage", lambda _: usage(100, 85, 15)
    )
    assert recorder.health_body()["disk"]["warning"].startswith("LOW_DISK: 15.0% free")
    monkeypatch.setattr(
        retention_module.shutil, "disk_usage", lambda _: usage(100, 70, 30)
    )
    assert recorder.health_body()["disk"]["warning"] is None
