"""#516: recorder-pull lists the server's summaries with a 60 s limit and one retry.

On 2026-12-22 and 2026-12-24 the listing ``ssh`` call hung until the pull's
300 s limit. No server is contacted here: the runners are SYNTHETIC stand-ins.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.recorder import pull as pull_module
from trading_platform_api.recorder.pull import (
    LIST_ATTEMPTS,
    LIST_TIMEOUT_SECONDS,
    PULL_LOG,
    PullConfig,
    PullError,
    SshTransport,
    pull,
)

HOST, USER = "203.0.113.9", "anjana"  # TEST-NET address, SYNTHETIC user


def _config(tmp_path: Path) -> PullConfig:
    return PullConfig(HOST, USER, tmp_path / "keys" / "id_ed25519")


def _clock(step: float) -> Any:
    now = [0.0]

    def tick() -> float:
        now[0] += step
        return now[0]

    return tick


def _listing(replies: list[str | None]) -> Any:
    """``None`` hangs (TimeoutExpired); a string is a successful listing.
    Copies (``scp``) fail: no day is on this stand-in server."""
    calls: list[list[str]] = []

    def runner(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if command[0] == "scp":
            return subprocess.CompletedProcess(command, 1, "", "scp: no such file")
        calls.append(list(command))
        reply = replies[len(calls) - 1]
        if reply is None:
            raise subprocess.TimeoutExpired(list(command), LIST_TIMEOUT_SECONDS)
        return subprocess.CompletedProcess(command, 0, reply, "")

    runner.calls = calls  # type: ignore[attr-defined]
    return runner


def _log(dest: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in (dest / PULL_LOG).read_text().splitlines()]


def test_the_listing_has_its_own_60_second_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (LIST_TIMEOUT_SECONDS, LIST_ATTEMPTS) == (60, 2)
    assert pull_module.TIMEOUT_SECONDS == 300  # copies keep the old limit
    seen: list[float] = []

    def fake_run(command: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.append(kwargs["timeout"])
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(pull_module.subprocess, "run", fake_run)
    transport = SshTransport(_config(tmp_path))
    assert transport.list_runner is pull_module._run_listing
    transport.list_days()
    transport.fetch("2026-12-11", "manifest.json", tmp_path / "m.json")
    assert seen == [60, 300]


def test_a_hung_first_listing_is_retried_once_and_both_attempts_are_logged(
    tmp_path: Path,
) -> None:
    runner = _listing([None, "2026-12-11\n.2026-12-12.building\n"])
    transport = SshTransport(_config(tmp_path), runner, clock=_clock(30.0))
    dest = tmp_path / "pc"
    # The day itself is not on this stand-in server, so its copy is REJECTED;
    # this test is about the listing only.
    results = pull(transport, dest)
    assert [(r["day"], r["status"]) for r in results] == [("2026-12-11", "REJECTED")]
    assert len(runner.calls) == 2 and runner.calls[0] == runner.calls[1]
    log = _log(dest)
    assert [(e["attempt"], e["of"], e["outcome"]) for e in log] == [
        (1, 2, "TimeoutExpired"),
        (2, 2, "OK"),
    ]
    assert {e["event"] for e in log} == {"list_summaries"}
    assert {e["limit_seconds"] for e in log} == {60}
    assert [e["seconds"] for e in log] == ["30.0", "30.0"]
    text = (dest / PULL_LOG).read_text()
    for secret in (HOST, USER, "id_ed25519", "keys", "/srv/recorder"):
        assert secret not in text


def test_two_hung_listings_fail_as_before_and_change_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _listing([None, None])
    transport = SshTransport(_config(tmp_path), runner, clock=_clock(60.0))
    dest = tmp_path / "pc"
    with pytest.raises(PullError) as raised:
        pull(transport, dest)
    assert str(raised.value) == "Listing the server's summaries failed: TimeoutExpired"
    assert len(runner.calls) == LIST_ATTEMPTS
    log = _log(dest)
    assert [(e["attempt"], e["outcome"]) for e in log] == [
        (1, "TimeoutExpired"),
        (2, "TimeoutExpired"),
    ]
    assert sorted(p.name for p in dest.iterdir()) == [PULL_LOG]
    text = (dest / PULL_LOG).read_text()
    assert HOST not in text and USER not in text and "id_ed25519" not in text


def test_a_failed_listing_logs_its_exit_code_without_the_message(
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    def runner(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        calls.append(command[0])
        if len(calls) == 1:
            return subprocess.CompletedProcess(
                command, 255, "", f"ssh: connect to host {HOST}: Connection reset"
            )
        return subprocess.CompletedProcess(command, 0, "", "")

    transport = SshTransport(_config(tmp_path), runner, clock=_clock(1.0))
    assert transport.list_days() == []
    assert [(a["outcome"]) for a in transport.list_attempts] == ["exit 255", "OK"]
    assert HOST not in json.dumps(transport.list_attempts)
