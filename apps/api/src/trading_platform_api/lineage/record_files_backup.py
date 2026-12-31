"""One encrypted file a night with the small record files (#516).

``owner-answer:record-files-backup``. The paper records, our own Fear & Greed record,
the owner's notes and the marks of the one-time reads are files, not database rows, so
the database backup does not hold them.

- ``make`` packs them into ``record-files/YYYY/MM/DD/records-<UTC time>Z.zip`` under the
  backup root, encrypted with the database backup's own key and settings file.
- ``check`` decrypts one file in memory and compares every member with its sha256.
- ``open`` unpacks one file into a new, empty folder.

The records are only read: nothing here writes, moves or deletes one, or removes an
older backup. The encryption is tied to the file's name. No database, no Docker.

Exit codes: 0 good, 3 a file was made but something needs a look, 2 nothing was made.
Messages name records by their short names, never by their folders.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import re
import sys
import time
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from trading_platform_api.lineage import docker_local_backup as settings
from trading_platform_api.lineage.archive_storage import (
    ArchiveStorageError,
    ClientSideEncryption,
    EncryptedObjectStore,
    LocalFilesystemObjectStore,
)

# Short name, and whether the folder may be absent (the notes come later).
RECORDS = {
    "hand-paper-record": False,
    "vt-ema-paper-record": False,
    "fear-greed-own-record": False,
    "hand-paper-marks": True,
    "order-flow-paper-v1": True,
    "all-hours-paper-record-v1": True,
}
# Records whose folder the operator names once they are there (one lives in a checkout of
# its own). Not named: not saved, and not missed. Named: it must be there.
WHEN_NAMED = ("t1-10-against-30-paper",)
# order-flow-paper-v1 writes one folder a day that never changes and holds the trades and
# book around each signal (some MB a day). Each is in the backups of the KEEP_DAYS newest
# such folders, so every day stands in several files; the rest is saved every night.
# Named from their start on; the nightly step runs without.
LATER = {"order-flow-paper-v1", "all-hours-paper-record-v1"}
DATED = {"order-flow-paper-v1": "check"}
KEEP_DAYS = 3
FORMAT = "record-files-backup-v1"
MANIFEST = "manifest.json"
LIMIT_BYTES = 300 * 10**6  # far above the records; a wrong folder stops here
TRIES, WAIT_SECONDS = 5, 2.0
_NAME = re.compile(r"records-(\d{4})(\d{2})(\d{2})T\d{6}Z\.zip")
_UNFINISHED = re.compile(r".*\.(part|tmp|pulling|replaced|lock)", re.IGNORECASE)
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_SECRET = re.compile(r"(.*\.)?env(\..*)?|.*\.(pem|key|pfx)|pg_service\.conf", re.I)


class RecordFilesError(RuntimeError):
    """No file was made, or one could not be trusted."""


@dataclass
class Found:
    """What one run read: members by ``<record>/<path>``, and what needs a look."""

    states: dict[str, str] = field(default_factory=dict)
    files: dict[str, bytes] = field(default_factory=dict)
    unsteady: set[str] = field(default_factory=set)
    older: set[str] = field(default_factory=set)  # there, and saved on earlier nights
    warnings: list[str] = field(default_factory=list)


def marks_folders() -> dict[str, Path]:
    """The marks of the one-time reads, from the programs that keep them."""
    from trading_platform_api.research import broad_check_coins, broad_sealed, l2_read

    folders = (m.register() for m in (broad_sealed, broad_check_coins, l2_read))
    return {folder.name.lstrip("."): folder for folder in folders}


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def read_steady(path: Path, sleep: Callable[[float], None]) -> tuple[bytes, bool]:
    """The file's bytes, and whether nothing was writing to it meanwhile."""
    data: bytes | None = None
    problem: OSError | None = None
    for attempt in range(TRIES):
        if attempt:
            sleep(WAIT_SECONDS)
        try:
            before = path.stat()
            data = path.read_bytes()
            after = path.stat()
        except OSError as exc:  # a writer may hold or replace it just now
            problem = exc
            continue
        whole = path.suffix != ".jsonl" or not data or data.endswith(b"\n")
        same = (before.st_size, before.st_mtime_ns) == (
            after.st_size,
            after.st_mtime_ns,
        )
        if whole and same and len(data) == after.st_size:
            return data, True
    if data is None:
        assert problem is not None
        raise problem
    return data, False


def _paths(folder: Path, name: str, found: Found) -> list[Path]:
    paths: list[Path] = []
    for item in sorted(folder.iterdir()):
        label = f"{name}: {item.name}"
        if _UNFINISHED.fullmatch(item.name):
            continue
        if _is_link(item):
            found.warnings.append(f"{label} is a link and was left out")
        elif _SECRET.fullmatch(item.name):
            found.warnings.append(f"{label} may hold a secret and was left out")
        elif item.is_dir():
            paths += _paths(item, name, found)
        elif item.is_file():
            paths.append(item)
    return paths


def dated_day(key: str) -> str | None:
    """The day of a file in a folder a day, or None for one saved every night."""
    name, _, rest = key.partition("/")
    parts = rest.split("/")
    if len(parts) > 2 and parts[0] == DATED.get(name) and _DAY.fullmatch(parts[1]):
        return parts[1]
    return None


def _newest_days(
    name: str, folder: Path, paths: list[Path], found: Found
) -> list[Path]:
    keys = {path: f"{name}/{path.relative_to(folder).as_posix()}" for path in paths}
    days = {path: dated_day(key) for path, key in keys.items()}
    newest = sorted({day for day in days.values() if day})[-KEEP_DAYS:]
    kept = [path for path, day in days.items() if day is None or day in newest]
    found.older |= {keys[path] for path in paths} - {keys[path] for path in kept}
    return kept


def read_records(
    folders: Mapping[str, Path],
    optional: set[str],
    sleep: Callable[[float], None] = time.sleep,
) -> Found:
    found = Found()
    total = 0
    for name, folder in folders.items():
        if not folder.exists():
            found.states[name] = "NOT_THERE"
            if name not in optional:
                found.warnings.append(f"{name}: the folder is not there")
            continue
        found.states[name] = "SAVED"
        try:
            paths = _newest_days(name, folder, _paths(folder, name, found), found)
        except OSError as exc:
            found.warnings.append(f"{name}: not readable ({type(exc).__name__})")
            continue
        if not paths and name not in optional:
            found.warnings.append(f"{name}: no record file is in the folder")
        for path in paths:
            key = f"{name}/{path.relative_to(folder).as_posix()}"
            try:
                total += path.stat().st_size
                if total > LIMIT_BYTES:
                    raise RecordFilesError(
                        f"More than {LIMIT_BYTES // 10**6} MB of files, up to {name}:"
                        " a folder is probably wrong. Nothing was made."
                    )
                data, steady = read_steady(path, sleep)
            except OSError as exc:
                found.warnings.append(f"{key}: NOT SAVED ({type(exc).__name__})")
                continue
            found.files[key] = data
            if not steady:
                found.unsteady.add(key)
                found.warnings.append(f"{key}: saved while something was writing to it")
    if not found.files:
        raise RecordFilesError("No record file was found. Nothing was made.")
    return found


def compare_with_last(found: Found, old: Backup) -> list[str]:
    """Files that were saved before and are gone, and logs that lost old lines.

    The list of expected files is carried on, so a missing file is named every night."""
    warnings = [
        f"{key}: was saved before and is not there now"
        for key in old.manifest["expected"]
        if key not in found.files and key not in found.older
    ]
    for key, data in found.files.items():
        before = old.files.get(key)
        if before is None or not key.endswith(".jsonl") or key in old.unsteady:
            continue
        if not data.startswith(before):
            warnings.append(f"{key}: older lines are gone or changed")
    return warnings


def pack(found: Found, expected: Sequence[str], made_at: datetime) -> bytes:
    manifest = {
        "format": FORMAT,
        "made_at": made_at.isoformat(),
        "records": found.states,
        "expected": sorted(set(expected) | set(found.files)),
        "warnings": found.warnings,
        "files": {
            key: {
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "steady": key not in found.unsteady,
            }
            for key, data in found.files.items()
        },
    }
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr(MANIFEST, json.dumps(manifest, indent=1, sort_keys=True))
        for key, data in found.files.items():
            bundle.writestr(f"files/{key}", data)
    return stream.getvalue()


@dataclass(frozen=True)
class Backup:
    manifest: dict[str, Any]
    files: dict[str, bytes]

    @property
    def unsteady(self) -> set[str]:
        return {k for k, v in self.manifest["files"].items() if not v["steady"]}


def _safe(key: str) -> bool:
    parts = key.split("/")
    return (
        len(parts) > 1
        and not any(c in key for c in '\\:*?"<>|\0')
        and all(part.strip(". ") for part in parts)
        and not PurePosixPath(key).is_absolute()
    )


def unpack(data: bytes) -> Backup:
    """Every member checked against the manifest; nothing is written."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            names = bundle.namelist()
            manifest = json.loads(bundle.read(MANIFEST))
            if manifest["format"] != FORMAT:
                raise RecordFilesError("The file has an unknown format.")
            listed = manifest["files"]
            if sorted(names) != sorted([MANIFEST, *(f"files/{key}" for key in listed)]):
                raise RecordFilesError("The files inside do not match the file's list.")
            files = {}
            for key, facts in listed.items():
                if not _safe(key):
                    raise RecordFilesError("A file inside has an unsafe name.")
                member = bundle.read(f"files/{key}")
                if hashlib.sha256(member).hexdigest() != facts["sha256"]:
                    raise RecordFilesError(f"{key}: the sha256 does not match.")
                files[key] = member
    except (zipfile.BadZipFile, KeyError, TypeError, ValueError) as exc:
        raise RecordFilesError("The file is damaged or not a record file.") from exc
    return Backup(manifest, files)


def key_of(name: str) -> str:
    match = _NAME.fullmatch(name)
    if match is None:
        raise RecordFilesError(
            "The encryption is tied to the name records-<UTC time>Z.zip."
            " Give the original name with --name."
        )
    return f"record-files/{match[1]}/{match[2]}/{match[3]}/{name}"


def read_backup(
    path: Path, encryption: ClientSideEncryption, name: str | None = None
) -> Backup:
    return unpack(encryption.decrypt(key_of(name or path.name), path.read_bytes()))


def last_backup(
    root: Path, encryption: ClientSideEncryption
) -> tuple[Backup | None, list[str]]:
    """The newest record file that opens, and the names of newer ones that do not."""
    paths = [
        path
        for path in root.glob("record-files/*/*/*/records-*.zip")
        if _NAME.fullmatch(path.name)
    ]
    damaged: list[str] = []
    for path in sorted(paths, key=lambda path: path.name, reverse=True):
        try:
            return read_backup(path, encryption), damaged
        except (RecordFilesError, ArchiveStorageError, OSError):
            damaged.append(path.name)
    return None, damaged


def make(
    folders: Mapping[str, Path],
    optional: set[str],
    root: Path,
    encryption: ClientSideEncryption,
    *,
    now: datetime,
    accept_missing: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[str, Found]:
    """Read, pack, encrypt, store whole or not at all, and read it back."""
    found = read_records(folders, optional, sleep)
    expected: list[str] = []
    old, damaged = last_backup(root, encryption)
    found.warnings += [f"{name}: this record file cannot be opened" for name in damaged]
    if damaged and old is None:
        found.warnings.append("no older record file opens: nothing to compare with")
    if old is not None and not accept_missing:
        expected = old.manifest["expected"]
        found.warnings += compare_with_last(found, old)
    data = pack(found, expected, now)
    key = key_of(f"records-{now.astimezone(UTC):%Y%m%dT%H%M%SZ}.zip")
    store = EncryptedObjectStore(LocalFilesystemObjectStore(root), encryption)
    asyncio.run(store.put_if_absent(key, data))  # reads back and compares
    if unpack(asyncio.run(store.get(key))).files != found.files:
        raise RecordFilesError("The new file does not read back as it was made.")
    return key, found


def compare_with_originals(backup: Backup, folders: Mapping[str, Path]) -> list[str]:
    lines = []
    for key, data in backup.files.items():
        name, _, rest = key.partition("/")
        folder = folders.get(name)
        try:
            now = folder.joinpath(*rest.split("/")).read_bytes() if folder else None
        except OSError:
            now = None
        if now is None:
            said = "NOT THERE now"
        elif now == data:
            said = "same"
        elif key.endswith(".jsonl") and key not in backup.unsteady:
            said = "same, longer now" if now.startswith(data) else "DIFFERENT"
        else:
            said = "changed since"
        lines.append(f"{key}: {said}")
    return lines


def open_into(backup: Backup, target: Path, forbidden: Sequence[Path]) -> int:
    """Into a new or empty folder, never in or around a record's own folder."""
    target = target.expanduser()
    if _is_link(target):
        raise RecordFilesError("The target must not be a link.")
    target = target.resolve()
    named = {*RECORDS, *WHEN_NAMED, "own-record"}
    for place in (path.expanduser().resolve() for path in forbidden):
        if target == place or place in target.parents or target in place.parents:
            raise RecordFilesError("The target is too near the originals or backups.")
    if any(part in named for part in target.parts):
        raise RecordFilesError("The target is too near the originals or backups.")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise RecordFilesError("The target folder must be new or empty.")
    for key, data in backup.files.items():
        path = target.joinpath(*key.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(data)
    return len(backup.files)


def load_settings(config: Path) -> tuple[Path, ClientSideEncryption]:
    """Backup root and key from the database backup's protected settings file."""
    config = settings._resolve_external_path(str(config), directory=False)
    values = settings._read_env_file(config)
    settings._validate_protected_file(config)
    root = settings._resolve_external_path(
        values["TRADING_PLATFORM_LOCAL_BACKUP_ROOT"], directory=True
    )
    encryption = ClientSideEncryption.from_environment(
        values, prefix="TRADING_PLATFORM_LOCAL"
    )
    return root, encryption


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m trading_platform_api.lineage.record_files_backup",
        description="Back up the small record files, or check or open one backup.",
    )
    parser.add_argument(
        "--config",
        required=True,
        type=Path,
        help="the database backup's protected settings file (backup root and key)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    make_ = commands.add_parser("make", help="make tonight's encrypted file")
    check = commands.add_parser("check", help="verify one file; writes nothing")
    open_ = commands.add_parser("open", help="unpack one file into a new folder")
    make_.add_argument(
        "--accept-missing",
        action="store_true",
        help="once, by hand: do not compare with the last file, and start its list anew",
    )
    check.add_argument(
        "--compare", action="store_true", help="also compare with the originals"
    )
    for command, needed in ((make_, True), (check, False)):
        for name in RECORDS:
            command.add_argument(
                f"--{name}",
                type=Path,
                required=needed and name not in LATER,
                help="the record's folder",
            )
        for name in WHEN_NAMED:
            command.add_argument(
                f"--{name}", type=Path, help="the record's folder, once it is there"
            )
    for command in (check, open_):
        command.add_argument("file", type=Path)
        command.add_argument("--name", help="the original name, if it was renamed")
    open_.add_argument("--to", type=Path, required=True, help="a new or empty folder")
    return parser


def _run(arguments: argparse.Namespace) -> int:
    root, encryption = load_settings(arguments.config)
    marks = marks_folders()
    folders = {
        name: path
        for name in (*RECORDS, *WHEN_NAMED)
        if (path := getattr(arguments, name.replace("-", "_"), None)) is not None
    } | marks
    if arguments.command == "make":
        optional = {name for name, may in RECORDS.items() if may} | set(marks)
        key, found = make(
            folders,
            optional,
            root,
            encryption,
            now=datetime.now(UTC),
            accept_missing=arguments.accept_missing,
        )
        for name, state in found.states.items():
            count = sum(1 for one in found.files if one.startswith(f"{name}/"))
            print(f"{name}: {f'{count} file(s)' if state == 'SAVED' else 'not there'}")
        for warning in found.warnings:
            print(f"WARNING {warning}")
        size = root.joinpath(*key.split("/")).stat().st_size
        digest = hashlib.sha256(root.joinpath(*key.split("/")).read_bytes()).hexdigest()
        print(f"Record files verified: key={key} size_bytes={size} sha256={digest}")
        return 3 if found.warnings else 0
    backup = read_backup(arguments.file, encryption, arguments.name)
    made = backup.manifest["made_at"]
    if arguments.command == "open":
        forbidden = [*marks.values(), root, settings._REPO_ROOT]
        count = open_into(backup, arguments.to, forbidden)
        print(f"Opened {count} file(s) of the record file made at {made}")
        return 0
    print(f"Good: {len(backup.files)} file(s), made at {made}, every sha256 matches")
    for warning in backup.manifest["warnings"]:
        print(f"WARNING when it was made: {warning}")
    if arguments.compare:
        lines = compare_with_originals(backup, folders)
        print("\n".join(lines))
        if any(line.endswith((": DIFFERENT", ": NOT THERE now")) for line in lines):
            return 3
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        return _run(arguments)
    except (RecordFilesError, ArchiveStorageError) as exc:
        reason = str(exc)
    except settings.DockerBackupError as exc:
        reason = f"settings refused: {exc}"
    except (OSError, ValueError) as exc:
        reason = type(exc).__name__  # its own text can name a folder
    print(f"record files backup failed: {reason}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
