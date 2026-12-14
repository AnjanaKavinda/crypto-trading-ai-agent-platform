"""Focused tests for the raw-day archive (owner-answer:recorder-fields 1).

The "server" is a SYNTHETIC folder in the recorder layout and the transport
copies from it; no file holds real market data.
"""

from __future__ import annotations

import gzip
import json
import shutil
import subprocess
from collections import namedtuple
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from trading_platform_api.recorder import archive as a
from trading_platform_api.recorder.pull import PullConfig, PullError, SshTransport
from trading_platform_api.research.daily_check import recorder_archive_check

GB = 10**9
usage = namedtuple("usage", "total used free")
NOW = datetime(2026, 12, 14, 3, tzinfo=UTC)


def write_server_day(server: Path, day: str) -> None:
    """SYNTHETIC raw files for two markets and the day's recorder manifest."""
    compact = day.replace("-", "")
    lines = []
    for market in ("spot", "usdm"):
        for hour in ("00", "01"):
            name = f"data/{market}/{day}/{market}-{compact}T{hour}-0.jsonl.gz"
            path = server / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(gzip.compress(f"SYNTHETIC {name}\n".encode(), mtime=0))
            raw = path.read_bytes()
            lines.append(
                json.dumps(
                    {"file": name, "sha256": sha256(raw).hexdigest(), "bytes": len(raw)}
                )
            )
    manifest = server / "manifests" / f"{day}.jsonl"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")


class FakeServer:
    def __init__(self, root: Path, corrupt: dict[str, int] | None = None) -> None:
        self.root = root
        self.corrupt = dict(corrupt or {})  # file -> how many bad copies first
        self.fetched: list[str] = []

    def list_raw_days(self) -> list[str]:
        return sorted({p.name for p in (self.root / "data").glob("*/*") if p.is_dir()})

    def fetch_raw(self, relative: str, target: Path) -> None:
        self.fetched.append(relative)
        shutil.copyfile(self.root / relative, target)
        if self.corrupt.get(relative, 0) > 0:
            self.corrupt[relative] -= 1
            target.write_bytes(target.read_bytes() + b"x")


def snapshot(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in folder.rglob("*")
        if p.is_file()
    }


@pytest.fixture
def plenty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(a.shutil, "disk_usage", lambda _: usage(500 * GB, 0, 100 * GB))


def test_finished_days_are_copied_verified_and_never_redone(
    tmp_path: Path, plenty: None
) -> None:
    server, root = tmp_path / "server", tmp_path / "D-of5-raw"
    for day in ("2026-12-11", "2026-12-12", "2026-12-13"):
        write_server_day(server, day)
    before = snapshot(server)
    status = a.archive(FakeServer(server), root, NOW)
    # 2026-12-13 is not finished until 2026-12-14 01:15 UTC: it is (NOW is 03:00)
    assert [r["status"] for r in status["results"]] == ["ARCHIVED"] * 3
    assert status["archived_days"] == ["2026-12-11", "2026-12-12", "2026-12-13"]
    for name, raw in before.items():
        assert (root / name).read_bytes() == raw  # recorder layout, byte for byte
    assert snapshot(server) == before  # the server is never changed
    log = [json.loads(x) for x in (root / a.LOG_NAME).read_text().splitlines()]
    assert [x["day"] for x in log] == ["2026-12-11", "2026-12-12", "2026-12-13"]
    assert log[0]["files"] == 4 and log[0]["set_aside"] == []
    again = FakeServer(server)
    assert {r["status"] for r in a.archive(again, root, NOW)["results"]} == {
        "ALREADY_ARCHIVED"
    }
    assert again.fetched == []
    early = datetime(2026, 12, 14, 1, 0, tzinfo=UTC)
    write_server_day(server, "2026-12-14")
    assert "2026-12-14" not in [
        r["day"] for r in a.archive(FakeServer(server), root, early)["results"]
    ]


def test_a_bad_copy_is_moved_aside_and_fetched_once_more(
    tmp_path: Path, plenty: None
) -> None:
    server, root = tmp_path / "server", tmp_path / "archive"
    write_server_day(server, "2026-12-11")
    bad = "data/usdm/2026-12-11/usdm-20261211T01-0.jsonl.gz"
    result = a.archive(FakeServer(server, {bad: 1}), root, NOW)["results"][0]
    assert result["status"] == "ARCHIVED"
    assert len(result["set_aside"]) == 1
    aside = root / result["set_aside"][0]
    assert aside.parent == root / ".rejected" / "2026-12-11"
    assert aside.read_bytes().endswith(b"x")  # kept, never deleted
    assert (root / bad).read_bytes() == (server / bad).read_bytes()


def test_two_bad_copies_refuse_the_day_and_keep_everything(
    tmp_path: Path, plenty: None
) -> None:
    server, root = tmp_path / "server", tmp_path / "archive"
    write_server_day(server, "2026-12-11")
    bad = "data/usdm/2026-12-11/usdm-20261211T01-0.jsonl.gz"  # the last entry
    status = a.archive(FakeServer(server, {bad: 2}), root, NOW)
    result = status["results"][0]
    assert result["status"] == "REJECTED" and "after a re-fetch" in result["detail"]
    assert len(list((root / ".rejected" / "2026-12-11").iterdir())) == 2
    assert not (root / "manifests" / "2026-12-11.jsonl").exists()
    assert status["archived_days"] == []
    # the next run reuses the staged files that verify and finishes the day
    rerun = FakeServer(server)
    assert a.archive(rerun, root, NOW)["results"][0]["status"] == "ARCHIVED"
    assert rerun.fetched == ["manifests/2026-12-11.jsonl", bad]
    assert len(list((root / ".rejected" / "2026-12-11").iterdir())) == 2


def test_the_free_space_floor_refuses_a_day_before_any_data_is_copied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server, root = tmp_path / "server", tmp_path / "archive"
    write_server_day(server, "2026-12-11")
    monkeypatch.setattr(a.shutil, "disk_usage", lambda _: usage(500 * GB, 0, 20 * GB))
    fake = FakeServer(server)
    status = a.archive(fake, root, NOW)
    assert status["results"][0]["status"] == "REFUSED"
    assert status["results"][0]["detail"].startswith("FREE_SPACE_FLOOR: 20.0 GB free")
    assert fake.fetched == ["manifests/2026-12-11.jsonl"]  # no data file copied
    assert status["below_floor"] is False  # exactly 20 GB free is not below it


def test_daily_check_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    server, root = tmp_path / "server", tmp_path / "archive"
    for day in ("2026-12-07", "2026-12-12"):
        write_server_day(server, day)
    monkeypatch.setattr(a.shutil, "disk_usage", lambda _: usage(500 * GB, 0, 19 * GB))
    line = recorder_archive_check(root, FakeServer(server), NOW)
    assert not line.ready
    assert "FREE SPACE BELOW THE 20 GB FLOOR" in line.detail
    assert "not archived, older than 5 days: 2026-12-07" in line.detail
    monkeypatch.setattr(a.shutil, "disk_usage", lambda _: usage(500 * GB, 0, 90 * GB))
    line = recorder_archive_check(root, FakeServer(server), NOW)
    assert line.ready, line.detail
    assert "archived 2 day(s) this run (2026-12-07, 2026-12-12)" in line.detail
    assert "free 90.0 GB (floor 20 GB)" in line.detail
    # a day already deleted on the server is not counted (nothing to recover)
    shutil.rmtree(server / "data")
    write_server_day(server, "2026-12-12")
    shutil.rmtree(root / "data" / "spot" / "2026-12-12")  # SYNTHETIC damage
    line = recorder_archive_check(root, FakeServer(server), NOW)
    assert line.ready is True  # the damaged day is re-archived from the server
    assert "2 day(s) in the archive (2026-12-07 .. 2026-12-12)" in line.detail


def test_presence_and_size_are_checked_for_archived_days(
    tmp_path: Path, plenty: None
) -> None:
    server, root = tmp_path / "server", tmp_path / "archive"
    write_server_day(server, "2026-12-11")
    a.archive(FakeServer(server), root, NOW)
    path = root / "data" / "usdm" / "2026-12-11" / "usdm-20261211T00-0.jsonl.gz"
    path.write_bytes(path.read_bytes() + b"x")
    assert a.archived_status(root, "2026-12-11").startswith("SIZE_MISMATCH")


def test_only_recorder_names_are_fetched() -> None:
    day = "2026-12-11"
    assert a.raw_name_ok(f"manifests/{day}.jsonl", day)
    assert a.raw_name_ok(f"data/usdm/{day}/usdm-20261211T05-2.jsonl.gz", day)
    for bad in (
        f"data/usdm/{day}/../../etc/passwd",
        f"data/usdm/{day}/spot-20261211T05-0.jsonl.gz",
        f"data/other/{day}/other-20261211T05-0.jsonl.gz",
        "manifests/../.ssh/id_rsa.jsonl",
        f"summaries/{day}/manifest.json",
    ):
        assert not a.raw_name_ok(bad, day)
    calls: list[list[str]] = []

    def runner(command):  # type: ignore[no-untyped-def]
        calls.append(list(command))
        out = (
            "/srv/recorder/data/spot/2026-12-11\n/srv/recorder/data/usdm/2026-12-12/\n"
        )
        return subprocess.CompletedProcess(command, 0, out, "")

    transport = SshTransport(
        PullConfig("host.invalid", "user", Path("/key"), "/srv/recorder/summaries"),
        runner,
    )
    assert transport.list_raw_days() == ["2026-12-11", "2026-12-12"]
    assert "/srv/recorder/data" in calls[0][-1]
    with pytest.raises(PullError, match="unexpected remote name"):
        transport.fetch_raw("data/usdm/2026-12-11/../../x.jsonl.gz", Path("x"))
    transport.fetch_raw(f"manifests/{day}.jsonl", Path("m"))
    assert calls[-1][-2].endswith(f":/srv/recorder/manifests/{day}.jsonl")


def test_archive_dir_comes_only_from_local_configuration(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    assert a.archive_dir(env_file=env, environ={}) is None
    env.write_text("RECORDER_RAW_ARCHIVE_DIR=D:/of5-raw\nOTHER=1\n")
    assert a.archive_dir(env_file=env, environ={}) == Path("D:/of5-raw")
    assert a.archive_dir(env_file=env, environ={a.ARCHIVE_ENV: "/x"}) == Path("/x")
