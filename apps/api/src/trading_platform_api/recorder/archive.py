"""Archive finished raw recorder days to a local drive (owner-answer:recorder-fields 1).

``recorder-pull`` (and the daily check) copy every finished raw day still on
the server, ``data/<market>/<day>/`` plus ``manifests/<day>.jsonl``, into
``RECORDER_RAW_ARCHIVE_DIR`` (for example ``D:\\of5-raw``), in the recorder's
own layout. The server's raw root is the folder that holds its
``summaries/`` (the parent of ``RECORDER_REMOTE_DIR``).

For each day:

1. The recorder manifest is copied first. A day is refused, before any data
   file is copied, when the archive drive's free space after the day's
   listed bytes would fall below the 20 GB floor.
2. Every listed file is copied into ``<archive>/.staging/<day>/`` and checked
   against the manifest (sha256 and size). A staged file that already
   verifies is reused. A file that fails is **moved** (never deleted) to
   ``<archive>/.rejected/<day>/<name>.<UTC time>`` and copied once more in the
   same run; if that copy also fails, the day is refused and reported.
3. Only when every file verifies are the files moved into place, and the
   manifest last: ``<archive>/manifests/<day>.jsonl`` marks the day archived.
   ``archive-log.jsonl`` gets one line per archived day.

Nothing is ever deleted, on the server or in the archive, and an archived
day is never overwritten. The full sha256 check runs at archive time; the
daily check confirms each archived day's files are present with their sizes.
Server credentials stay in local configuration (``recorder/pull.py``).
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any, Protocol

from trading_platform_api.recorder.pull import PullError, _env_file
from trading_platform_api.recorder.summaries import DAY, FILE_NAME, MARKETS

ARCHIVE_ENV = "RECORDER_RAW_ARCHIVE_DIR"
FLOOR_BYTES = 20 * 10**9  # never start a day that would leave under 20 GB free
STALE_DAYS = 5  # a finished server day older than this must be archived
FINISHED_AFTER = timedelta(hours=25, minutes=15)  # as summaries.buildable_days
LOG_NAME = "archive-log.jsonl"
STAGING = ".staging"
REJECTED = ".rejected"
CHUNK = 1 << 20


class RawTransport(Protocol):
    def list_raw_days(self) -> list[str]: ...

    def fetch_raw(self, relative: str, target: Path) -> None: ...


def raw_name_ok(relative: str, day: str) -> bool:
    """Only the recorder's own names: the day's manifest or one of its files."""
    if relative == f"manifests/{day}.jsonl":
        return True
    parts = relative.split("/")
    return (
        len(parts) == 4
        and parts[0] == "data"
        and parts[1] in MARKETS
        and parts[2] == day
        and FILE_NAME.fullmatch(parts[3]) is not None
        and parts[3].startswith(f"{parts[1]}-")
    )


def archive_dir(
    given: Path | None = None,
    env_file: Path = Path(".env"),
    environ: Mapping[str, str] | None = None,
) -> Path | None:
    """``--archive-dir``, then the environment, then ``.env``; None when unset."""
    if given is not None:
        return given
    env = os.environ if environ is None else environ
    value = (
        env.get(ARCHIVE_ENV) or _env_file(env_file, (ARCHIVE_ENV,)).get(ARCHIVE_ENV)
    ) or ""
    return Path(value.strip()) if value.strip() else None


def finished(day: str, now: datetime) -> bool:
    start = datetime.fromisoformat(day).replace(tzinfo=UTC)
    return now >= start + FINISHED_AFTER


def _sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def _verifies(path: Path, entry: dict[str, Any]) -> bool:
    return (
        path.is_file()
        and path.stat().st_size == entry["bytes"]
        and _sha256(path) == entry["sha256"]
    )


def _entries(text: str, day: str) -> list[dict[str, Any]]:
    entries = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        entry = json.loads(line)
        name = entry.get("file") if isinstance(entry, dict) else None
        if (
            not isinstance(name, str)
            or not raw_name_ok(name, day)
            or name.startswith("manifests/")
            or not re.fullmatch(r"[0-9a-f]{64}", str(entry.get("sha256")))
            or type(entry.get("bytes")) is not int
            or entry["bytes"] < 0
        ):
            raise ValueError(f"manifest line {number} is not a recorder file entry")
        entries.append(entry)
    if not entries:
        raise ValueError("the manifest lists no file")
    return entries


def archived_status(root: Path, day: str) -> str | None:
    """None when the day's manifest and every listed file are in the archive
    with their sizes (the sha256 was checked when it was archived)."""
    manifest = root / "manifests" / f"{day}.jsonl"
    if not manifest.is_file():
        return "NOT_ARCHIVED"
    try:
        entries = _entries(manifest.read_text("utf-8"), day)
    except (OSError, ValueError) as exc:
        return f"MANIFEST_UNREADABLE: {exc}"
    for entry in entries:
        path = root / entry["file"]
        if not path.is_file():
            return f"MISSING {entry['file']}"
        if path.stat().st_size != entry["bytes"]:
            return f"SIZE_MISMATCH {entry['file']}"
    return None


def archived_days(root: Path) -> list[str]:
    return sorted(
        p.stem
        for p in (root / "manifests").glob("*.jsonl")
        if DAY.fullmatch(p.stem) and archived_status(root, p.stem) is None
    )


def _stamp(now: datetime) -> str:
    return now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _set_aside(root: Path, day: str, path: Path, now: datetime) -> str:
    """Move a file that failed verification out of the way; never delete it."""
    target = root / REJECTED / day / f"{path.name}.{_stamp(now)}"
    counter = 0
    while target.exists():
        counter += 1
        target = target.with_name(f"{path.name}.{_stamp(now)}-{counter}")
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(path, target)
    return target.relative_to(root).as_posix()


def archive_day(
    transport: RawTransport,
    root: Path,
    day: str,
    now: datetime,
    floor: int = FLOOR_BYTES,
) -> dict[str, Any]:
    stage = root / STAGING / day
    stage.mkdir(parents=True, exist_ok=True)
    moved: list[str] = []
    fetched = stage / f".manifest-{day}.jsonl.fetching"
    if fetched.exists():
        moved.append(_set_aside(root, day, fetched, now))
    try:
        transport.fetch_raw(f"manifests/{day}.jsonl", fetched)
        text = fetched.read_text("utf-8")
        entries = _entries(text, day)
    except (PullError, OSError, ValueError) as exc:
        return {"day": day, "status": "REJECTED", "detail": f"manifest: {exc}"}
    staged_manifest = stage / "manifests" / f"{day}.jsonl"
    if staged_manifest.exists() and staged_manifest.read_text("utf-8") != text:
        moved.append(_set_aside(root, day, staged_manifest, now))
    staged_manifest.parent.mkdir(parents=True, exist_ok=True)
    os.replace(fetched, staged_manifest)

    def done(entry: dict[str, Any]) -> bool:
        return _verifies(stage / entry["file"], entry) or _verifies(
            root / entry["file"], entry
        )

    needed = sum(e["bytes"] for e in entries if not done(e))
    free = shutil.disk_usage(root).free
    if free - needed < floor:
        return {
            "day": day,
            "status": "REFUSED",
            "detail": (
                f"FREE_SPACE_FLOOR: {free / 10**9:.1f} GB free, the day needs"
                f" {needed / 10**9:.2f} GB, floor {floor / 10**9:.0f} GB"
            ),
            "set_aside": moved,
        }
    for entry in entries:
        final = root / entry["file"]
        if final.exists():
            if _verifies(final, entry):
                continue  # placed by an earlier, interrupted run
            moved.append(_set_aside(root, day, final, now))
        target = stage / entry["file"]
        target.parent.mkdir(parents=True, exist_ok=True)
        for _attempt in range(2):
            if not target.exists():
                try:
                    transport.fetch_raw(entry["file"], target)
                except (PullError, OSError) as exc:
                    return {
                        "day": day,
                        "status": "REJECTED",
                        "detail": f"{entry['file']}: {exc}",
                        "set_aside": moved,
                    }
            if _verifies(target, entry):
                break
            moved.append(_set_aside(root, day, target, now))
        else:
            return {
                "day": day,
                "status": "REJECTED",
                "detail": f"{entry['file']}: sha256 or size mismatch after a re-fetch",
                "set_aside": moved,
            }
    for entry in entries:
        staged = stage / entry["file"]
        if staged.exists():
            final = root / entry["file"]
            final.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staged, final)
    final_manifest = root / "manifests" / f"{day}.jsonl"
    final_manifest.parent.mkdir(parents=True, exist_ok=True)
    os.replace(staged_manifest, final_manifest)
    record = {
        "day": day,
        "archived_at": now.astimezone(UTC).isoformat(timespec="seconds"),
        "files": len(entries),
        "bytes": sum(e["bytes"] for e in entries),
        "manifest_sha256": sha256(text.encode("utf-8")).hexdigest(),
        "set_aside": moved,
    }
    with (root / LOG_NAME).open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return {"day": day, "status": "ARCHIVED", **record}


def archive(
    transport: RawTransport,
    root: Path,
    now: datetime,
    floor: int = FLOOR_BYTES,
) -> dict[str, Any]:
    """Archive every finished server day not yet archived; then the status."""
    root.mkdir(parents=True, exist_ok=True)
    server_days = sorted(d for d in transport.list_raw_days() if DAY.fullmatch(d))
    results: list[dict[str, Any]] = []
    for day in server_days:
        if not finished(day, now):
            continue
        if archived_status(root, day) is None:
            results.append({"day": day, "status": "ALREADY_ARCHIVED"})
            continue
        result = archive_day(transport, root, day, now, floor)
        results.append(result)
        if result["status"] == "REFUSED":
            break  # the floor holds for every later day too
    today = now.astimezone(UTC).date()
    stale = [
        d
        for d in server_days
        if (today - date.fromisoformat(d)).days > STALE_DAYS
        and archived_status(root, d) is not None
    ]
    free = shutil.disk_usage(root).free
    return {
        "results": results,
        "archived_days": archived_days(root),
        "stale_unarchived": stale,
        "free_bytes": free,
        "below_floor": free < floor,
    }
