"""#699 part 2: recorder-pull (sha256-verified copy) and the read-only desk API.

All summary content here is SYNTHETIC (invented prices, sizes and times).
"""

from __future__ import annotations

import gzip
import json
import shutil
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from test_signal_engine import FakeSpot
from test_spot_research_api import client_for
from trading_platform_api import recorder_api
from trading_platform_api.recorder.pull import (
    PullConfig,
    PullError,
    SshTransport,
    load_config,
    pull,
)
from trading_platform_api.recorder.summaries import LABEL, SCHEMA_V2
from trading_platform_api.research.daily_check import recorder_pull_check

DAY = "2026-12-11"  # SYNTHETIC
S = int(datetime(2026, 12, 11, tzinfo=UTC).timestamp() * 1000)


def _gz(path: Path, lines: list[dict]) -> dict:
    with gzip.GzipFile(path, "wb", mtime=0) as handle:
        for line in lines:
            handle.write((json.dumps(line) + "\n").encode())
    return {"file": path.name, "sha256": sha256(path.read_bytes()).hexdigest()}


def footprint_lines() -> list[dict]:
    lines = []
    for minute in range(1440):
        t = S + minute * 60_000
        if minute == 125:
            lines.append({"t": t, "status": "GAP", "reason": "TRADE_ID_GAP"})
        else:
            rows = [["100000", "0.1", "0.2", 1, 2], ["100005", "0.3", "0", 3, 0]]
            lines.append({"t": t, "status": "OK", "rows": rows})
    return lines


def book_lines() -> list[dict]:
    rows = [
        ["99990", "1", "0"],
        ["99995", "2", "0"],
        ["100000", "0", "3"],
        ["100005", "0", "4"],
    ]
    lines = []
    for slot in range(17280):
        t = S + slot * 5000
        if slot == 2:
            lines.append({"t": t, "status": "GAP", "reason": "SEQUENCE_BREAK"})
        else:
            lines.append(
                {
                    "t": t,
                    "status": "OK",
                    "bid": "99995",
                    "ask": "100000",
                    "lo": "99990",
                    "hi": "100010",
                    "rows": rows,
                }
            )
    return lines


def write_summary_day(folder: Path, day: str = DAY) -> Path:
    """A SYNTHETIC pulled day: 8 files and a manifest with their sha256."""
    folder.mkdir(parents=True)
    files = []
    for market in ("spot", "usdm"):
        for symbol in ("BTCUSDT", "ETHUSDT"):
            fp = footprint_lines() if symbol == "BTCUSDT" else []
            bk = book_lines() if symbol == "BTCUSDT" else []
            for kind, lines in (("footprint", fp), ("book", bk)):
                entry = _gz(folder / f"{market}-{symbol}-{kind}.jsonl.gz", lines)
                files.append(
                    {**entry, "market": market, "symbol": symbol, "kind": kind}
                )
    manifest = {
        "schema": SCHEMA_V2,  # a v2 day stays valid and readable
        "label": LABEL,
        "day": day,
        "code_commit": "c" * 40,
        "raw_files": [],
        "recorder_gaps": [],
        "files": files,
    }
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return folder


# ---- recorder-pull ------------------------------------------------------------


class FolderTransport:
    """A local stand-in for the server's summaries/ folder."""

    def __init__(self, server: Path) -> None:
        self.server = server
        self.fetched: list[str] = []

    def list_days(self) -> list[str]:
        return sorted(p.name for p in self.server.iterdir() if p.is_dir())

    def fetch(self, day: str, name: str, target: Path) -> None:
        self.fetched.append(f"{day}/{name}")
        shutil.copyfile(self.server / day / name, target)


def test_pull_copies_verified_days_and_rejects_a_sha_mismatch(tmp_path: Path) -> None:
    server, dest = tmp_path / "server", tmp_path / "pc"
    write_summary_day(server / DAY)
    write_summary_day(server / "2026-12-12", "2026-12-12")
    bad = server / "2026-12-12" / "usdm-BTCUSDT-book.jsonl.gz"
    bad.write_bytes(bad.read_bytes() + b"x")
    results = pull(FolderTransport(server), dest)
    assert results[0] == {"day": DAY, "status": "PULLED", "files": 8}
    assert results[1]["status"] == "REJECTED"
    assert (
        results[1]["detail"]
        == "SUMMARY_FILE_SHA256_MISMATCH usdm-BTCUSDT-book.jsonl.gz"
    )
    assert (dest / DAY / "manifest.json").exists()
    assert not (dest / "2026-12-12").exists()  # nothing of a rejected day is kept
    assert [p.name for p in dest.iterdir()] == [DAY]  # no leftover work folder
    again = FolderTransport(server)
    # a v2 day: only the server's manifest is read, to see whether it is v3 yet
    assert pull(again, dest, days=[DAY]) == [
        {
            "day": DAY,
            "status": "ALREADY_VERIFIED",
            "detail": "v2; the server has no liquidation summary",
        }
    ]
    assert again.fetched == [f"{DAY}/manifest.json"]
    check = recorder_pull_check(dest, FolderTransport(server))
    assert not check.ready and "2026-12-12 REJECTED" in check.detail


def test_ssh_transport_is_batch_strict_and_never_names_the_server(
    tmp_path: Path,
) -> None:
    config = PullConfig(
        "203.0.113.9", "anjana", tmp_path / "id_ed25519"
    )  # TEST-NET address
    calls: list[list[str]] = []

    def runner(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        calls.append(list(command))
        if command[0] == "ssh":
            return subprocess.CompletedProcess(
                command, 0, f"{DAY}\n.2026-12-12.building\nx\n", ""
            )
        return subprocess.CompletedProcess(
            command,
            1,
            "",
            "ssh: connect to host 203.0.113.9 as anjana: Connection refused",
        )

    transport = SshTransport(config, runner)
    assert transport.list_days() == [DAY]
    assert "BatchMode=yes" in calls[0] and "StrictHostKeyChecking=yes" in calls[0]
    with pytest.raises(PullError) as raised:
        transport.fetch(DAY, "manifest.json", tmp_path / "m.json")
    message = str(raised.value)
    assert "203.0.113.9" not in message and "anjana" not in message
    assert "<redacted>" in message
    with pytest.raises(PullError, match="unexpected remote name"):
        transport.fetch(DAY, "../../etc/passwd", tmp_path / "x")


def test_pull_config_comes_only_from_local_configuration(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "TELEGRAM_BOT_TOKEN=not-read\nRECORDER_SSH_HOST=example.invalid\n"
        "RECORDER_SSH_USER=me\nRECORDER_SSH_KEY=~/.ssh/key\n"
    )
    assert load_config(env_file=tmp_path / "none", environ={}) is None
    config = load_config(env_file=env_file, environ={})
    assert config is not None and config.host == "example.invalid"
    assert config.remote_dir == "/srv/recorder/summaries"
    override = load_config(host="other.invalid", env_file=env_file, environ={})
    assert override is not None and override.host == "other.invalid"


def test_recorder_pull_runs_as_a_module(tmp_path: Path) -> None:
    """``python -m trading_platform_api.research recorder-pull`` reaches the
    command (not configured here: it refuses with exit 2, no traceback)."""
    import os
    import sys

    env = {k: v for k, v in os.environ.items() if not k.startswith("RECORDER_")}
    done = subprocess.run(
        [sys.executable, "-m", "trading_platform_api.research", "recorder-pull"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 2, done.stderr
    assert "recorder-pull not configured" in done.stderr
    assert "Traceback" not in done.stderr


# ---- desk API -----------------------------------------------------------------


@pytest.fixture
def pulled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    write_summary_day(tmp_path / "recorder" / DAY)
    monkeypatch.delenv(recorder_api.ROOT_ENV, raising=False)
    monkeypatch.setenv(recorder_api.FUTURES_ROOT_ENV, str(tmp_path))
    recorder_api._VERIFIED.clear()
    return tmp_path / "recorder"


def test_api_aggregates_1m_into_1h_and_coarser_rows_exactly(pulled: Path) -> None:
    view = recorder_api.footprint_view(
        pulled, "usdm", "BTCUSDT", "1h", "10", S, S + 3 * 3_600_000
    )
    assert view["label"] == LABEL == "recorded (OF5) — not evidence"
    assert view["evidence"] is False
    first = view["bars"][0]
    # 60 minutes x (0.1 + 0.3) buy, 60 x 0.2 sell, all in the 100000 row of 10 USDT
    assert first == {
        "t": S,
        "status": "OK",
        "rows": [["100000", "24", "12", 240, 120]],
        "buy_volume": "24",
        "sell_volume": "12",
    }
    one_row = recorder_api.footprint_view(
        pulled, "usdm", "BTCUSDT", "1m", "1", S, S + 60_000
    )
    assert one_row["bars"][0]["rows"] == [
        ["100000", "0.1", "0.2", 1, 2],
        ["100005", "0.3", "0", 3, 0],
    ]
    # minute 125 is GAP: the 02:00 bar is GAP with no rows, never partial
    assert view["bars"][2] == {
        "t": S + 2 * 3_600_000,
        "status": "GAP",
        "gap_minutes": 1,
    }
    assert view["provenance"][0]["sha256"]


def test_api_book_rows_stay_inside_the_covered_range(pulled: Path) -> None:
    view = recorder_api.book_view(pulled, "usdm", "BTCUSDT", "10", S, S + 20_000, 5)
    assert [s["status"] for s in view["snapshots"]] == ["OK", "OK", "GAP", "OK"]
    assert view["snapshots"][0]["rows"] == [["99990", "3", "0"], ["100000", "0", "7"]]
    assert view["snapshots"][2]["reason"] == "SEQUENCE_BREAK"
    sampled = recorder_api.book_view(pulled, "usdm", "BTCUSDT", "5", S, S + 30_000, 10)
    assert [s["t"] - S for s in sampled["snapshots"]] == [0, 10_000, 20_000]
    # a 20 USDT row would reach past the covered range (99990-100010): not listed
    coarse = recorder_api.book_view(pulled, "usdm", "BTCUSDT", "20", S, S + 5_000, 5)
    assert coarse["snapshots"][0] == {
        "t": S,
        "status": "GAP",
        "reason": "NO_COVERED_ROW",
    }


def test_api_fails_closed(pulled: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = "/api/research/recorder/usdm/BTCUSDT/footprint"
    window = {
        "start": "2026-12-11T00:00:00Z",
        "end": "2026-12-11T02:00:00Z",
        "timeframe": "1h",
    }
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        ok = client.get(path, params={**window, "row": "10"})
        assert ok.status_code == 200 and ok.json()["label"] == LABEL
        assert (
            client.get(path, params={**window, "row": "1.5"}).json()["code"]
            == "RECORDER_ROW_INVALID"
        )
        for bad in ("NaN", "Infinity", "-Infinity", "sNaN"):
            rejected = client.get(path, params={**window, "row": bad})
            assert rejected.status_code == 422
            assert rejected.json()["code"] == "RECORDER_ROW_INVALID"
        missing = client.get(
            path,
            params={
                **window,
                "start": "2026-12-12T00:00:00Z",
                "end": "2026-12-12T01:00:00Z",
            },
        )
        assert (
            missing.status_code == 404
            and missing.json()["code"] == "RECORDER_DAY_MISSING"
        )
        days = client.get("/api/research/recorder/days").json()
        assert days["days"] == [{"day": DAY, "verified": True, "reason": None}]
        target = pulled / DAY / "usdm-BTCUSDT-footprint.jsonl.gz"
        target.write_bytes(target.read_bytes() + b"x")
        tampered = client.get(path, params=window)
        assert (
            tampered.status_code == 422
            and tampered.json()["code"] == "RECORDER_DAY_UNVERIFIED"
        )
        monkeypatch.delenv(recorder_api.FUTURES_ROOT_ENV)
        assert (
            client.get(path, params=window).json()["code"]
            == "RECORDER_DATA_NOT_CONFIGURED"
        )


def test_pull_dest_follows_the_research_root_the_desk_reads(tmp_path: Path) -> None:
    """The stack mounts TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR as the API's
    research root and serves <root>/recorder; the pull lands there too (the
    owner's .env set ./research-data/futures, and the pulled days were invisible)."""
    from trading_platform_api.recorder import pull as pull_module

    env_file = tmp_path / ".env"
    env_file.write_text(
        "TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR=./research-data/futures\n",
        encoding="utf-8",
    )
    assert pull_module.default_dest(env_file, environ={}) == Path(
        "research-data/futures/recorder"
    )
    environ = {"TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR": "/data/research"}
    assert pull_module.default_dest(env_file, environ=environ) == Path(
        "/data/research/recorder"
    )
    assert pull_module.default_dest(tmp_path / "missing.env", environ={}) == Path(
        "research-data/recorder"
    )
