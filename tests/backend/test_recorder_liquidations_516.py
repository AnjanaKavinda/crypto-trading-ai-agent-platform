"""Focused tests for the per-minute liquidation summaries (schema v3,
owner-answer:recorder-fields 2). Every raw message here is SYNTHETIC.
"""

from __future__ import annotations

import gzip
import json
import shutil
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from trading_platform_api import recorder_api
from trading_platform_api.recorder import retention
from trading_platform_api.recorder import summaries as sm
from trading_platform_api.recorder.pull import PULL_LOG, pull
from trading_platform_api.recorder.storage import RecorderStore

COMMIT = "b" * 40
DAY = "2026-12-01"  # SYNTHETIC
S = int(datetime(2026, 12, 1, tzinfo=UTC).timestamp() * 1000)
M = 60_000


def mark(symbol: str, t: int) -> str:
    data = {"e": "markPriceUpdate", "E": t, "s": symbol, "p": "100000"}
    return json.dumps({"stream": f"{symbol.lower()}@markPrice@1s", "data": data})


def force(
    symbol: str, side: str, z: str, ap: str, t: int, status: str = "FILLED"
) -> str:
    order = {"s": symbol, "S": side, "o": "LIMIT", "f": "IOC", "q": z, "p": ap}
    order |= {"ap": ap, "X": status, "l": z, "z": z, "T": t}
    data = {"e": "forceOrder", "E": t + 5, "o": order}
    return json.dumps({"stream": f"{symbol.lower()}@forceOrder", "data": data})


def write_day(root: Path) -> None:
    """Heartbeats every second for both symbols over minutes 0-9 (BTC silent
    for 7 s in minute 3), forced orders in minutes 1-4, a market-connection
    gap in minute 6, and nothing after minute 10."""
    records = []
    for symbol in ("BTCUSDT", "ETHUSDT"):
        for t in range(S - 3000, S + 10 * M + 3000, 1000):
            if symbol == "BTCUSDT" and S + 3 * M + 10_000 < t < S + 3 * M + 17_000:
                continue
            records.append((t + 20, mark(symbol, t)))
    records += [
        (S + M + 1_000, force("BTCUSDT", "SELL", "0.5", "100000", S + M + 900)),
        (S + M + 2_000, force("BTCUSDT", "SELL", "1.2", "99990", S + M + 1_900)),
        (S + M + 3_000, force("BTCUSDT", "BUY", "0.3", "100100", S + M + 2_900)),
        (
            S + 2 * M + 1_000,
            force("BTCUSDT", "SELL", "0", "100000", S + 2 * M + 900, "EXPIRED"),
        ),
        (
            S + 3 * M + 30_000,
            force("BTCUSDT", "SELL", "2", "99000", S + 3 * M + 29_000),
        ),
        (
            S + 3 * M + 30_000,
            force("ETHUSDT", "BUY", "4", "3000.5", S + 3 * M + 29_500),
        ),
    ]
    store = RecorderStore(root, clock=lambda: datetime(2026, 12, 3, tzinfo=UTC))
    for recv, raw in sorted(records):
        store.write("usdm", "usdm-market", raw, recv)
    store.close_all()
    gap = {
        "recorded_at": datetime.fromtimestamp((S + 6 * M + 10_000) / 1000, UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z"),
        "market": "usdm",
        "symbol": None,
        "conn": "usdm-market",
        "kind": "DISCONNECTED ConnectionClosed",
    }
    (root / "gaps.jsonl").write_text(json.dumps(gap) + "\n")


def lines(folder: Path, symbol: str) -> list[dict]:
    with gzip.open(folder / f"usdm-{symbol}-liquidations.jsonl.gz", "rt") as handle:
        return [json.loads(line) for line in handle]


def make_v2(root: Path) -> None:
    """Turn a v3 build into the v2 summary an older image wrote (SYNTHETIC)."""
    folder = root / "summaries" / DAY
    manifest = json.loads((folder / "manifest.json").read_text())
    for item in manifest["files"]:
        if item["kind"] == "liquidations":
            (folder / item["file"]).unlink()
    manifest["files"] = [f for f in manifest["files"] if f["kind"] != "liquidations"]
    manifest["schema"] = sm.SCHEMA_V2
    manifest.pop("liquidations_code_commit")
    for key in sm.LIQUIDATION_PARAMETERS:
        manifest["parameters"].pop(key)
    (folder / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    )


@pytest.fixture
def built(tmp_path: Path) -> Path:
    write_day(tmp_path)
    sm.build_day(tmp_path, DAY, COMMIT)
    return tmp_path


def test_minutes_sides_largest_and_lower_bound(built: Path) -> None:
    folder = built / "summaries" / DAY
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["schema"] == sm.SCHEMA and len(manifest["files"]) == 10
    assert sm.verify_day(built, DAY) is None
    btc = lines(folder, "BTCUSDT")
    assert len(btc) == 1440 and btc[0]["t"] == S
    assert btc[1] == {
        "t": S + M,
        "status": "OK",
        "long_liquidated": {
            "count": 2,
            "base": "1.7",
            "quote": "169988",  # 0.5 x 100000 + 1.2 x 99990
            "largest": {"size": "1.2", "price": "99990"},
        },
        "short_liquidated": {
            "count": 1,
            "base": "0.3",
            "quote": "30030",
            "largest": {"size": "0.3", "price": "100100"},
        },
    }
    zero = {"count": 0, "base": "0", "quote": "0", "largest": None}
    # a z = 0 order is skipped; a connected minute with none is an explicit zero row
    assert btc[2] == {
        "t": S + 2 * M,
        "status": "OK",
        "long_liquidated": zero,
        "short_liquidated": zero,
    }
    assert btc[4]["status"] == "OK" and btc[4]["long_liquidated"] == zero
    # not connected for the whole minute: GAP, never a zero (or the order inside it)
    assert btc[3] == {
        "t": S + 3 * M,
        "status": "GAP",
        "reason": "NOT_CONNECTED_WHOLE_MINUTE",
    }
    assert btc[6] == {
        "t": S + 6 * M,
        "status": "GAP",
        "reason": "RECORDER_DISCONNECTED",
    }
    assert (
        btc[20]["status"] == "GAP" and btc[20]["reason"] == "NO_HEARTBEAT_AROUND_MINUTE"
    )
    eth = lines(folder, "ETHUSDT")
    assert eth[3]["status"] == "OK" and eth[3]["short_liquidated"]["quote"] == "12002"
    entry = next(
        f
        for f in manifest["files"]
        if f["file"] == "usdm-BTCUSDT-liquidations.jsonl.gz"
    )
    assert entry["completeness"] == "LOWER_BOUND_1_PER_SECOND"
    assert entry["orders"] == 4 and entry["orders_in_gap_minutes"] == 1
    assert entry["skipped_zero_fill"] == 1 and entry["order_statuses"] == {"FILLED": 4}
    assert entry["minutes_ok"] == 8  # minutes 0-9 less 3 and 6
    assert (
        manifest["parameters"]["liquidation_completeness"] == "LOWER_BOUND_1_PER_SECOND"
    )


def test_v2_stays_valid_and_gains_only_the_liquidation_files(built: Path) -> None:
    folder = built / "summaries" / DAY
    fresh = {p.name: p.read_bytes() for p in folder.glob("*liquidations*")}
    make_v2(built)
    v2_files = {
        p.name: p.read_bytes() for p in folder.iterdir() if p.name != "manifest.json"
    }
    assert sm.verify_day(built, DAY) is None  # v2 still valid and readable
    assert sm.outdated_summary(folder) is False  # never rebuilt
    assert DAY not in sm.buildable_days(built, datetime(2026, 12, 9, tzinfo=UTC))
    assert sm.liquidation_days(built) == [DAY]
    upgraded = sm.add_liquidations(built, DAY, "c" * 40)
    assert (
        upgraded["schema"] == sm.SCHEMA
        and upgraded["liquidations_code_commit"] == "c" * 40
    )
    assert upgraded["code_commit"] == COMMIT  # the v2 build's commit is kept
    for name, raw in v2_files.items():
        assert (folder / name).read_bytes() == raw  # byte-identical
    for name, raw in fresh.items():
        assert (folder / name).read_bytes() == raw  # same as a fresh v3 build
    assert sm.verify_day(built, DAY) is None and sm.liquidation_days(built) == []


def test_a_v2_day_whose_raw_is_gone_stays_v2(built: Path) -> None:
    make_v2(built)
    shutil.rmtree(built / "data" / "usdm" / DAY)  # retention deleted it (manifest kept)
    assert sm.liquidation_days(built) == []
    assert sm.read_verified_manifest(built / "summaries" / DAY, DAY)[1] is None


def test_maintain_adds_liquidations_and_retention_guards_a_failed_build(
    built: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_v2(built)
    when = datetime(2026, 12, 20, 2, tzinfo=UTC)
    dry = retention.maintain(
        built, COMMIT, dry_run=True, keep_days=7, clock=lambda: when
    )
    assert dry["liquidations_to_add"] == [DAY]
    assert dry["kept"][DAY] == "NO_LIQUIDATION_SUMMARY"

    def broken(*_args: object) -> None:
        raise sm.SummaryError("SYNTHETIC failure")

    monkeypatch.setattr(retention, "add_liquidations", broken)
    status = retention.maintain(built, COMMIT, keep_days=7, clock=lambda: when)
    assert status["liquidation_errors"] == {DAY: "SYNTHETIC failure"}
    assert DAY not in [d["day"] for d in status["deleted"]]
    assert status["kept"][DAY] == "NO_LIQUIDATION_SUMMARY"
    assert any((built / "data" / "usdm" / DAY).iterdir())  # raw kept
    assert retention.storage_status(built)["status"] == "ERRORS"
    monkeypatch.undo()
    status = retention.maintain(built, COMMIT, keep_days=7, clock=lambda: when)
    assert status["liquidations_added"] == [DAY]
    assert DAY in [d["day"] for d in status["deleted"]]  # now v3: deletable


class FolderTransport:
    def __init__(self, server: Path) -> None:
        self.server = server

    def list_days(self) -> list[str]:
        return sorted(p.name for p in self.server.iterdir() if p.is_dir())

    def fetch(self, day: str, name: str, target: Path) -> None:
        shutil.copyfile(self.server / day / name, target)


def test_pull_upgrades_a_v2_copy_only_when_the_server_has_v3(
    built: Path, tmp_path: Path
) -> None:
    server, dest = built / "summaries", tmp_path / "pc"
    make_v2(built)
    assert pull(FolderTransport(server), dest)[0]["status"] == "PULLED"
    old = sha256((dest / DAY / "manifest.json").read_bytes()).hexdigest()
    again = pull(FolderTransport(server), dest)[0]
    assert again["status"] == "ALREADY_VERIFIED" and again["detail"].startswith("v2")
    sm.add_liquidations(built, DAY, COMMIT)
    result = pull(FolderTransport(server), dest)[0]
    assert result == {"day": DAY, "status": "UPGRADED", "files": 10}
    log = [json.loads(x) for x in (dest / PULL_LOG).read_text().splitlines()]
    assert log == [
        {
            "day": DAY,
            "replaced_schema": sm.SCHEMA_V2,
            "replaced_manifest_sha256": old,
            "new_manifest_sha256": sha256(
                (dest / DAY / "manifest.json").read_bytes()
            ).hexdigest(),
        }
    ]
    assert sm.read_verified_manifest(dest / DAY, DAY)[0]["schema"] == sm.SCHEMA
    assert pull(FolderTransport(server), dest)[0]["status"] == "ALREADY_VERIFIED"


def test_api_serves_liquidations_with_gaps_and_the_lower_bound(
    built: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(recorder_api.ROOT_ENV, str(built / "summaries"))
    recorder_api._VERIFIED.clear()
    root = built / "summaries"
    one = recorder_api.liquidations_view(root, "BTCUSDT", "1m", S + M, S + 2 * M)
    assert one["completeness"] == "LOWER_BOUND_1_PER_SECOND"
    assert "lower bound" in one["completeness_note"]
    assert one["bars"][0]["long_liquidated"]["quote"] == "169988"
    five = recorder_api.liquidations_view(root, "BTCUSDT", "5m", S, S + 10 * M)
    assert five["bars"][0] == {"t": S, "status": "GAP", "gap_minutes": 1}  # minute 3
    assert five["bars"][1] == {"t": S + 5 * M, "status": "GAP", "gap_minutes": 1}
    two = recorder_api.liquidations_view(root, "BTCUSDT", "1m", S + 4 * M, S + 6 * M)
    assert [b["status"] for b in two["bars"]] == ["OK", "OK"]
    assert two["provenance"][0]["file"] == "usdm-BTCUSDT-liquidations.jsonl.gz"
    make_v2(built)
    recorder_api._VERIFIED.clear()
    with pytest.raises(recorder_api.StrategySignalApiError) as refused:
        recorder_api.liquidations_view(root, "BTCUSDT", "1m", S, S + M)
    assert refused.value.code == "LIQUIDATIONS_NOT_SUMMARISED"
