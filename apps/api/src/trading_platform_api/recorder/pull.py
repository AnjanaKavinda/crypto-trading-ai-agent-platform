"""Copy verified recorder summaries from the server to the PC (#699, part 2).

``python -m trading_platform_api.research recorder-pull`` lists the server's
``summaries/`` folder over SSH, copies each day it does not yet hold verified
(``manifest.json`` first, then every file it lists) with ``scp``, checks every
file's sha256 against the manifest, and only then moves the day into
``<research root>/recorder/<day>/``. A mismatch rejects the whole day: nothing
of it is kept. The research root is ``TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR``
(environment or ``.env``), the folder the Docker stack mounts for the desk API,
so pulled days land where the desk reads them; unset, it is ``research-data``.

The server's address, user and key path come only from local configuration:
command-line arguments, the environment, or the repository's ``.env`` file
(``RECORDER_SSH_HOST``, ``RECORDER_SSH_USER``, ``RECORDER_SSH_KEY``,
optional ``RECORDER_REMOTE_DIR``). They are never written to a file, a report
or a message: errors name "the server" and redact those values. SSH runs in
batch mode with strict host-key checking, so an unknown host fails closed.

Listing the server's summaries (the first step) has its own 60 s limit and
one automatic retry (#516: on 2026-12-22 and 2026-12-24 that ``ssh`` call hung
until the 300 s limit). Each attempt is logged to ``pull-log.jsonl`` with its
outcome and duration only: no address, user or path. When both attempts fail,
the pull fails as before, with the same message.

Copied data is labelled "recorded (OF5) — not evidence".
"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import shlex
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from trading_platform_api.recorder.summaries import (
    DAY,
    SCHEMA,
    SCHEMA_V2,
    SUMMARY_FILE,
    read_verified_manifest,
)
from trading_platform_api.recorder.symbols import allowed

DEFAULT_REMOTE_DIR = "/srv/recorder/summaries"
DEFAULT_DEST = Path("research-data/recorder")
HOST_DIR_KEY = "TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR"
KEYS = (
    "RECORDER_SSH_HOST",
    "RECORDER_SSH_USER",
    "RECORDER_SSH_KEY",
    "RECORDER_REMOTE_DIR",
)
TIMEOUT_SECONDS = 300
# Listing the summaries: a shorter limit and one retry (#516, hung ssh calls).
LIST_TIMEOUT_SECONDS = 60
LIST_ATTEMPTS = 2
PULL_LOG = "pull-log.jsonl"


class PullError(RuntimeError):
    """The server could not be reached or listed; nothing is changed."""

    def __init__(self, message: str, kind: str = "") -> None:
        super().__init__(message)
        # What failed, without any detail text: an exception name or "exit N".
        self.kind = kind


@dataclass(frozen=True)
class PullConfig:
    host: str
    user: str
    key: Path
    remote_dir: str = DEFAULT_REMOTE_DIR

    def redact(self, text: str) -> str:
        for secret in (self.host, self.user, str(self.key)):
            if secret:
                text = text.replace(secret, "<redacted>")
        return text


def _env_file(path: Path, keys: Sequence[str] = KEYS) -> dict[str, str]:
    """Only the named keys from a ``KEY=VALUE`` file (nothing exported)."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text("utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key.strip() in keys:
            values[key.strip()] = value.strip().strip("'\"")
    return values


def default_dest(
    env_file: Path = Path(".env"), environ: dict[str, str] | None = None
) -> Path:
    """``<research root>/recorder``: the folder the desk API reads.

    The Docker stack mounts ``TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR``
    (default ``./research-data``) as the API's research root and serves
    ``<root>/recorder``; the pull follows the same setting, from the
    environment, then ``.env``."""
    env = os.environ if environ is None else environ
    value = (
        env.get(HOST_DIR_KEY)
        or _env_file(env_file, (HOST_DIR_KEY,)).get(HOST_DIR_KEY)
        or ""
    ).strip()
    return Path(value) / "recorder" if value else DEFAULT_DEST


def load_config(
    *,
    host: str | None = None,
    user: str | None = None,
    key: str | None = None,
    remote_dir: str | None = None,
    env_file: Path = Path(".env"),
    environ: dict[str, str] | None = None,
) -> PullConfig | None:
    """Arguments, then the environment, then ``.env``; None when not configured."""
    env = dict(os.environ if environ is None else environ)
    stored = _env_file(env_file)

    def pick(given: str | None, name: str) -> str:
        return (given or env.get(name) or stored.get(name) or "").strip()

    chosen_host = pick(host, "RECORDER_SSH_HOST")
    chosen_user = pick(user, "RECORDER_SSH_USER")
    chosen_key = pick(key, "RECORDER_SSH_KEY")
    if not (chosen_host and chosen_user and chosen_key):
        return None
    return PullConfig(
        chosen_host,
        chosen_user,
        Path(chosen_key).expanduser(),
        pick(remote_dir, "RECORDER_REMOTE_DIR") or DEFAULT_REMOTE_DIR,
    )


class Transport(Protocol):
    def list_days(self) -> list[str]: ...

    def fetch(self, day: str, name: str, target: Path) -> None: ...


Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


def _run(
    command: Sequence[str], timeout: float = TIMEOUT_SECONDS
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(command),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _run_listing(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return _run(command, timeout=LIST_TIMEOUT_SECONDS)


class SshTransport:
    """``ssh``/``scp`` with the owner's key; batch mode, strict host keys."""

    def __init__(
        self,
        config: PullConfig,
        runner: Runner = _run,
        list_runner: Runner | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.runner = runner
        # The summaries listing runs with the shorter limit; a runner given
        # for tests is used for it too unless a list runner is given.
        self.list_runner = list_runner or (_run_listing if runner is _run else runner)
        self.clock = clock
        # One entry per listing attempt: outcome and seconds, nothing else.
        self.list_attempts: list[dict[str, Any]] = []

    def _options(self) -> list[str]:
        return [
            "-i",
            str(self.config.key),
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=20",
        ]

    def _call(self, command: list[str], what: str, runner: Runner | None = None) -> str:
        try:
            done = (runner or self.runner)(command)
        except (OSError, subprocess.SubprocessError) as exc:
            name = type(exc).__name__
            raise PullError(f"{what} failed: {name}", name) from None
        if done.returncode != 0:
            lines = (done.stderr or "").strip().splitlines()
            detail = self.config.redact(lines[-1]) if lines else ""
            raise PullError(
                f"{what} failed (exit {done.returncode}) {detail[:200]}".strip(),
                f"exit {done.returncode}",
            )
        return done.stdout

    def list_days(self) -> list[str]:
        target = f"{self.config.user}@{self.config.host}"
        command = [
            "ssh",
            *self._options(),
            target,
            f"ls -1 {shlex.quote(self.config.remote_dir)}",
        ]
        self.list_attempts = []
        output = ""
        for attempt in range(1, LIST_ATTEMPTS + 1):
            started = self.clock()
            outcome = "OK"
            try:
                output = self._call(
                    command, "Listing the server's summaries", self.list_runner
                )
            except PullError as exc:
                outcome = exc.kind or "FAILED"
                if attempt == LIST_ATTEMPTS:
                    raise
            finally:
                self.list_attempts.append(
                    {
                        "event": "list_summaries",
                        "attempt": attempt,
                        "of": LIST_ATTEMPTS,
                        "outcome": outcome,
                        "seconds": f"{self.clock() - started:.1f}",
                        "limit_seconds": LIST_TIMEOUT_SECONDS,
                        "at": datetime.now(UTC).isoformat(timespec="seconds"),
                    }
                )
            if outcome == "OK":
                break
        return sorted(
            n.strip() for n in output.splitlines() if DAY.fullmatch(n.strip())
        )

    @property
    def raw_root(self) -> str:
        """The server's recorder root: the folder holding ``summaries/``."""
        return posixpath.dirname(self.config.remote_dir.rstrip("/")) or "/"

    def list_raw_days(self) -> list[str]:
        """Days that still have a raw folder on the server (archive, #516)."""
        target = f"{self.config.user}@{self.config.host}"
        data = shlex.quote(posixpath.join(self.raw_root, "data"))
        output = self._call(
            [
                "ssh",
                *self._options(),
                target,
                f"find {data} -mindepth 2 -maxdepth 2 -type d",
            ],
            "Listing the server's raw days",
        )
        days = {
            line.strip().rstrip("/").rsplit("/", 1)[-1] for line in output.splitlines()
        }
        return sorted(d for d in days if DAY.fullmatch(d))

    def fetch_raw(self, relative: str, target: Path) -> None:
        from trading_platform_api.recorder.archive import raw_name_ok

        parts = relative.split("/")
        day = (
            parts[2]
            if parts[0] == "data" and len(parts) == 4
            else relative.removeprefix("manifests/").removesuffix(".jsonl")
        )
        if not DAY.fullmatch(day) or not raw_name_ok(relative, day):
            raise PullError(f"Refused an unexpected remote name {relative}.")
        remote = (
            f"{self.config.user}@{self.config.host}:"
            f"{posixpath.join(self.raw_root, relative)}"
        )
        self._call(
            ["scp", "-q", *self._options(), remote, str(target)],
            f"Copying {relative}",
        )

    def fetch(self, day: str, name: str, target: Path) -> None:
        if not DAY.fullmatch(day) or not (
            name == "manifest.json" or SUMMARY_FILE.fullmatch(name)
        ):
            raise PullError(f"Refused an unexpected remote name {day}/{name}.")
        remote = f"{self.config.user}@{self.config.host}:{self.config.remote_dir}/{day}/{name}"
        self._call(
            ["scp", "-q", *self._options(), remote, str(target)],
            f"Copying {day}/{name}",
        )


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _log(dest: Path, entry: dict[str, Any]) -> None:
    with (dest / PULL_LOG).open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def local_status(dest: Path, day: str) -> str | None:
    """None when ``dest/<day>`` verifies against its manifest; else the reason."""
    return read_verified_manifest(dest / day, day)[1]


def pull(
    transport: Transport, dest: Path, days: Sequence[str] | None = None
) -> list[dict[str, Any]]:
    """Copy and verify every server day not yet held verified; one result per day."""
    dest.mkdir(parents=True, exist_ok=True)
    known = allowed()  # the recorder allow-list (#516): no other symbol is pulled
    if days is None:
        try:
            wanted = transport.list_days()
        finally:
            # Each listing attempt (outcome and seconds only), also on failure.
            for entry in getattr(transport, "list_attempts", None) or []:
                _log(dest, entry)
    else:
        wanted = list(days)
    results: list[dict[str, Any]] = []
    for day in wanted:
        if not DAY.fullmatch(day):
            results.append(
                {"day": day, "status": "REJECTED", "detail": "not a UTC day"}
            )
            continue
        local, reason = read_verified_manifest(dest / day, day)
        upgrade = local is not None and local.get("schema") == SCHEMA_V2
        if reason is None and not upgrade:
            results.append({"day": day, "status": "ALREADY_VERIFIED"})
            continue
        work = dest / f".{day}.pulling"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        try:
            transport.fetch(day, "manifest.json", work / "manifest.json")
            manifest = json.loads((work / "manifest.json").read_text("utf-8"))
            if upgrade and manifest.get("schema") != SCHEMA:
                # The server's copy is still v2 (no liquidations): keep ours.
                shutil.rmtree(work, ignore_errors=True)
                results.append(
                    {
                        "day": day,
                        "status": "ALREADY_VERIFIED",
                        "detail": "v2; the server has no liquidation summary",
                    }
                )
                continue
            for item in manifest.get("files") or []:
                name = str(item.get("file"))
                if not SUMMARY_FILE.fullmatch(name) or name.split("-")[1] not in known:
                    raise PullError(f"Unexpected file name in the manifest: {name}")
                transport.fetch(day, name, work / name)
            _, reason = read_verified_manifest(work, day)
            if reason is not None:
                raise PullError(reason)
            final = dest / day
            if upgrade:
                # v2 -> v3 once the whole v3 day verifies; summaries are
                # derived from raw, so replacing the v2 copy loses nothing.
                replaced = _file_sha256(final / "manifest.json")
                retired = dest / f".{day}.replaced"
                shutil.rmtree(retired, ignore_errors=True)
                os.replace(final, retired)
                os.replace(work, final)
                shutil.rmtree(retired, ignore_errors=True)
                _log(
                    dest,
                    {
                        "day": day,
                        "replaced_schema": SCHEMA_V2,
                        "replaced_manifest_sha256": replaced,
                        "new_manifest_sha256": _file_sha256(final / "manifest.json"),
                    },
                )
                results.append(
                    {"day": day, "status": "UPGRADED", "files": len(manifest["files"])}
                )
                continue
            if final.exists():
                shutil.rmtree(final)  # an unverified earlier copy
            os.replace(work, final)
            results.append(
                {"day": day, "status": "PULLED", "files": len(manifest["files"])}
            )
        except (PullError, OSError, ValueError, AttributeError) as exc:
            shutil.rmtree(work, ignore_errors=True)
            results.append({"day": day, "status": "REJECTED", "detail": str(exc)})
    return results
