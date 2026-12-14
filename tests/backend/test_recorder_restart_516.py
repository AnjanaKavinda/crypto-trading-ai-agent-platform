"""Focused tests for restart gaps (claude-note:recorder-rebuild-dc7dbdb on #516).

A clean ``docker stop`` / start used to leave no ``gaps.jsonl`` line. Every
recorded message here is SYNTHETIC.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from test_recorder_summaries_699 import COMMIT, DAY, S, iso, lines, write_day
from trading_platform_api.recorder import summaries as sm
from trading_platform_api.recorder.runner import Recorder
from trading_platform_api.recorder.storage import RecorderStore


async def _never(market: str, symbol: str) -> str:
    return "{}"


def test_start_records_the_hole_since_the_last_closed_record(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 14, 11, 21, 27, 634000, tzinfo=UTC)]
    store = RecorderStore(tmp_path, clock=lambda: clock[0])
    store.write(
        "usdm", "usdm-market", '{"SYNTHETIC": 1}', int(clock[0].timestamp() * 1000) - 50
    )
    store.write(
        "spot", "spot", '{"SYNTHETIC": 2}', int(clock[0].timestamp() * 1000) - 80
    )
    store.close_all()
    recorder = Recorder(store, _never, clock=lambda: clock[0])
    recorder.record_stopped()
    clock[0] += timedelta(seconds=9.2)
    restarted = Recorder(RecorderStore(tmp_path, clock=lambda: clock[0]), _never)
    restarted.record_started()
    gaps = [json.loads(x) for x in (tmp_path / "gaps.jsonl").read_text().splitlines()]
    assert [(g["kind"], g["market"]) for g in gaps] == [
        ("STOPPED", "spot"),
        ("STOPPED", "usdm"),
        ("STARTED", "spot"),
        ("STARTED", "usdm"),
    ]
    assert gaps[3]["since"] == "2026-12-14T11:21:27.584Z"  # usdm's last closed record
    assert gaps[2]["since"] == "2026-12-14T11:21:27.554Z"
    assert gaps[3]["conn"] is None and gaps[3]["symbol"] is None
    assert restarted.recent_gaps[0]["kind"] == "STARTED"
    # a first ever start has nothing before it
    fresh = Recorder(RecorderStore(tmp_path / "new"), _never)
    fresh.record_started()
    first = json.loads((tmp_path / "new" / "gaps.jsonl").read_text().splitlines()[0])
    assert first["since"] is None


def _restart(root: Path, since_ms: int, started_ms: int) -> None:
    with (root / "gaps.jsonl").open("a") as handle:
        for kind, at in (("STOPPED", since_ms + 40), ("STARTED", started_ms)):
            for market in ("spot", "usdm"):
                entry = {"recorded_at": iso(at), "market": market, "symbol": None}
                entry |= {"conn": None, "kind": kind}
                if kind == "STARTED":
                    entry["since"] = iso(since_ms)
                handle.write(json.dumps(entry) + "\n")


def test_a_restart_hole_is_gap_even_when_the_data_looks_continuous(
    tmp_path: Path,
) -> None:
    """Footprint minutes 7-8 and book snapshot 2 are OK in the SYNTHETIC day
    (trade ids and diffs continue across them); a STARTED entry alone turns
    exactly its hole into GAP."""
    baseline = tmp_path / "baseline"
    write_day(baseline)
    sm.build_day(baseline, DAY, COMMIT)
    assert lines(baseline, "usdm-BTCUSDT-footprint.jsonl.gz")[7]["status"] == "OK"
    assert lines(baseline, "usdm-BTCUSDT-footprint.jsonl.gz")[8]["status"] == "OK"
    assert lines(baseline, "usdm-BTCUSDT-book.jsonl.gz")[2]["status"] == "OK"
    root = tmp_path / "restarted"
    write_day(root)
    _restart(root, S + 7 * 60_000 + 50_000, S + 8 * 60_000 + 800)  # 07:50 -> 08:00.8
    _restart(root, S + 10_500, S + 12_400)  # inside book snapshot 2 (10-15 s)
    sm.build_day(root, DAY, COMMIT)
    minutes = lines(root, "usdm-BTCUSDT-footprint.jsonl.gz")
    assert minutes[7]["status"] == "GAP"
    assert minutes[8]["status"] == "GAP" and minutes[9]["status"] == "OK"
    assert minutes[7]["reason"] in ("RECORDER_STOPPED", "RECORDER_STARTED")
    snaps = lines(root, "usdm-BTCUSDT-book.jsonl.gz")
    assert snaps[2]["status"] == "GAP" and snaps[2]["reason"].startswith("RECORDER_")
    assert snaps[0]["status"] == "OK"  # outside the hole nothing changes
    spot = lines(root, "spot-BTCUSDT-footprint.jsonl.gz")
    assert spot[7]["status"] == "GAP"  # every market of the restart
    manifest = json.loads((root / "summaries" / DAY / "manifest.json").read_text())
    assert [g["kind"] for g in manifest["recorder_gaps"]].count("STARTED") == 4


def test_forced_slots_cover_the_whole_hole_and_reach_back_a_day(tmp_path: Path) -> None:
    start = sm._day_start(DAY)
    gaps = [
        {
            "recorded_at": iso(start + 60_000 * 10 + 9_000),
            "market": "usdm",
            "symbol": None,
            "conn": None,
            "kind": "STARTED",
            "since": iso(start + 60_000 * 8 + 30_000),
        }
    ]
    slots = sm._forced_slots(gaps, "usdm", "BTCUSDT", start, 60_000, "trade")
    assert slots == {
        8: "RECORDER_STARTED",
        9: "RECORDER_STARTED",
        10: "RECORDER_STARTED",
    }
    depth = sm._forced_slots(gaps, "usdm", "ETHUSDT", start, 5_000, "depth")
    assert (
        min(depth) == (8 * 60_000 + 30_000) // 5_000
        and max(depth) == (10 * 60_000 + 9_000) // 5_000
    )
    assert sm._forced_slots(gaps, "spot", "BTCUSDT", start, 60_000, "trade") == {}
    odd = [{"recorded_at": iso(start), "market": "usdm", "symbol": None, "conn": None}]
    assert sm._forced_slots(odd, "usdm", "BTCUSDT", start, 60_000, "depth") == {}
    # a restart just after midnight marks the previous day's last minute too
    late = {
        "recorded_at": "2026-12-02T00:00:05.000Z",
        "market": "usdm",
        "symbol": None,
        "conn": None,
        "kind": "STARTED",
        "since": "2026-12-01T23:59:55.000Z",
    }
    (tmp_path / "gaps.jsonl").write_text(json.dumps(late) + "\n")
    assert sm.recorder_gaps(tmp_path, DAY) == [late]
    previous = sm._forced_slots([late], "usdm", "BTCUSDT", start, 60_000, "trade")
    assert previous == {1439: "RECORDER_STARTED"}
