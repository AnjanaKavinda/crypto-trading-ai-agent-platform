"""Raw-file retention and the daily maintenance run (#699, part 1).

``maintain`` builds the summaries of every finished day that has none, then
applies retention. It runs as its own process (a daily ``docker exec``), so
the live recorder and its raw files are never touched by the build.

Retention deletes a raw day only when **all** hold:

- the day is older than the retention setting (UTC): ``RECORDER_RAW_KEEP_DAYS``
  or ``maintain --keep-days``, default 14 days (owner-answer:recorder-retention-14).
  When the disk has less than 10 GB free, that run uses 7 days instead and
  says so (``retention`` in ``maintenance.json`` and ``health.json``);
- ``summaries/<day>/manifest.json`` exists and every summary file matches its
  sha256 (:func:`verify_day`);
- the summaries were built from exactly the raw files the day's recorder
  manifest lists now;
- the summary has its liquidation files (schema v3): a v2 summary whose
  liquidation build failed keeps its raw day (``NO_LIQUIDATION_SUMMARY``).

Before retention, ``maintain`` adds the liquidation files to every v2 day
whose raw files are still here (``add_liquidations``; nothing else rebuilt).

Only files listed in the recorder manifest are deleted (a file with no
manifest line was never verified, so it is kept and reported). Recorder
manifests, ``gaps.jsonl`` and summaries are never deleted. Every deletion is
appended to ``retention.jsonl`` (day, files, bytes); ``--dry-run`` only lists
it. ``maintenance.json`` records what was built, deleted and kept (with the
reason), and the recorder's ``health.json`` shows it with a free-disk check.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from trading_platform_api.recorder.summaries import (
    SummaryError,
    add_liquidations,
    build_day,
    buildable_days,
    lacks_liquidations,
    liquidation_days,
    manifest_entries,
    verify_day,
)

KEEP_DAYS = 14
FALLBACK_KEEP_DAYS = 7
FALLBACK_FREE_BYTES = 10 * 10**9  # below 10 GB free, the run keeps 7 days
KEEP_DAYS_ENV = "RECORDER_RAW_KEEP_DAYS"
LOW_DISK_FRACTION = 0.20
STATUS_FILE = "maintenance.json"
LOG_FILE = "retention.jsonl"


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def disk_status(root: Path) -> dict[str, Any]:
    usage = shutil.disk_usage(root)
    free = usage.free / usage.total if usage.total else 0.0
    return {
        "total_bytes": usage.total,
        "free_bytes": usage.free,
        "free_percent": round(free * 100, 1),
        "warning": (
            f"LOW_DISK: {free * 100:.1f}% free, below {LOW_DISK_FRACTION * 100:.0f}%"
            if free < LOW_DISK_FRACTION
            else None
        ),
    }


class RetentionSettingError(ValueError):
    """The retention setting is not a whole number of days >= 7."""


def configured_keep_days(
    given: int | None = None, environ: Mapping[str, str] | None = None
) -> int:
    """``--keep-days``, then ``RECORDER_RAW_KEEP_DAYS``, then 14."""
    raw: object = given
    if raw is None:
        raw = (os.environ if environ is None else environ).get(KEEP_DAYS_ENV) or None
    if raw is None:
        return KEEP_DAYS
    try:
        days = int(str(raw).strip())
    except ValueError:
        raise RetentionSettingError(f"{KEEP_DAYS_ENV} must be a whole number") from None
    if days < FALLBACK_KEEP_DAYS:
        raise RetentionSettingError(
            f"raw retention must be at least {FALLBACK_KEEP_DAYS} days, not {days}"
        )
    return days


def retention_days(root: Path, configured: int) -> dict[str, Any]:
    """The days this run keeps: the setting, or 7 when the disk is low."""
    free = shutil.disk_usage(root).free
    low = free < FALLBACK_FREE_BYTES and configured > FALLBACK_KEEP_DAYS
    return {
        "configured_days": configured,
        "applied_days": FALLBACK_KEEP_DAYS if low else configured,
        "fallback_reason": (
            f"LOW_DISK_FALLBACK: {free / 10**9:.1f} GB free, below"
            f" {FALLBACK_FREE_BYTES // 10**9} GB; this run keeps"
            f" {FALLBACK_KEEP_DAYS} days instead of {configured}"
            if low
            else None
        ),
    }


def raw_days(root: Path) -> list[str]:
    found = {p.name for p in (root / "data").glob("*/*") if p.is_dir()}
    return sorted(found)


def plan_retention(
    root: Path, today: date, keep_days: int = KEEP_DAYS
) -> dict[str, Any]:
    """What retention would delete now, and why every other old day is kept."""
    delete: list[dict[str, Any]] = []
    kept: dict[str, str] = {}
    unlisted: dict[str, list[str]] = {}
    for day in raw_days(root):
        age = (today - date.fromisoformat(day)).days
        if age <= keep_days:
            continue
        reason = verify_day(root, day)
        if reason is None and lacks_liquidations(root, day):
            reason = "NO_LIQUIDATION_SUMMARY"
        if reason is not None:
            kept[day] = reason
            continue
        listed = {e["file"] for e in manifest_entries(root, day)}
        present = [p for p in sorted((root / "data").glob(f"*/{day}/*")) if p.is_file()]
        files = [p for p in present if p.relative_to(root).as_posix() in listed]
        others = [p.relative_to(root).as_posix() for p in present if p not in files]
        if others:
            unlisted[day] = others
        if files:
            delete.append(
                {
                    "day": day,
                    "files": [p.relative_to(root).as_posix() for p in files],
                    "bytes": sum(p.stat().st_size for p in files),
                }
            )
    return {"delete": delete, "kept": kept, "unlisted_kept": unlisted}


def apply_retention(
    root: Path,
    today: date,
    *,
    dry_run: bool,
    now: datetime,
    keep_days: int = KEEP_DAYS,
) -> dict[str, Any]:
    plan = plan_retention(root, today, keep_days)
    if dry_run:
        return {"dry_run": True, **plan}
    for item in plan["delete"]:
        for name in item["files"]:
            (root / name).unlink()
        for folder in (root / "data").glob(f"*/{item['day']}"):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        entry = {"deleted_at": _iso(now), **item}
        with (root / LOG_FILE).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
    return {"dry_run": False, **plan}


def _listed_size(root: Path, day: str) -> dict[str, int]:
    listed = {e["file"] for e in manifest_entries(root, day)}
    files = [
        p
        for p in (root / "data").glob(f"*/{day}/*")
        if p.is_file() and p.relative_to(root).as_posix() in listed
    ]
    return {"files": len(files), "bytes": sum(p.stat().st_size for p in files)}


def _nothing_deleted_reason(
    root: Path, today: date, retention: dict[str, Any], keep_days: int
) -> str | None:
    if retention["delete"]:
        return None
    if retention["kept"]:
        return "Old raw days kept: " + ", ".join(
            f"{day} {reason}" for day, reason in sorted(retention["kept"].items())
        )
    old = [
        d for d in raw_days(root) if (today - date.fromisoformat(d)).days > keep_days
    ]
    if not old:
        return f"No raw day is older than {keep_days} days."
    return "Only files with no manifest line remain in old raw days (kept)."


def maintain(
    root: Path,
    commit: str,
    *,
    dry_run: bool = False,
    keep_days: int | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    now = clock()
    days = retention_days(root, configured_keep_days(keep_days))
    built: list[str] = []
    errors: dict[str, str] = {}
    for day in buildable_days(root, now):
        if dry_run:
            built.append(day)
            continue
        try:
            build_day(root, day, commit)
            built.append(day)
        except SummaryError as exc:
            errors[day] = str(exc)
    # Schema v3: liquidation files for v2 days whose raw files are still here.
    liquidations: list[str] = []
    liquidation_errors: dict[str, str] = {}
    for day in liquidation_days(root):
        if dry_run:
            liquidations.append(day)
            continue
        try:
            add_liquidations(root, day, commit)
            liquidations.append(day)
        except (SummaryError, OSError, ValueError) as exc:
            liquidation_errors[day] = str(exc)
    today = now.astimezone(UTC).date()
    retention = apply_retention(
        root, today, dry_run=dry_run, now=now, keep_days=days["applied_days"]
    )
    kept = dict(retention["kept"])
    deletions = [
        {"day": i["day"], "files": len(i["files"]), "bytes": i["bytes"]}
        for i in retention["delete"]
    ]
    status: dict[str, Any] = {
        "updated_at": _iso(now),
        "dry_run": dry_run,
        ("summaries_to_build" if dry_run else "summaries_built"): built,
        "summary_errors": errors,
        ("liquidations_to_add" if dry_run else "liquidations_added"): liquidations,
        "liquidation_errors": liquidation_errors,
        "retention": days,
        ("would_delete" if dry_run else "deleted"): deletions,
    }
    if dry_run:
        # A real run builds these summaries first, then deletes the raw day
        # when the new summaries verify: preview that too, kept apart.
        after = [d for d in built if kept.get(d) == "NO_SUMMARY"]
        status["would_delete_after_build"] = [
            {"day": d, **_listed_size(root, d)} for d in after
        ]
        for day in after:
            kept.pop(day)
    status |= {
        "kept": kept,
        "unlisted_kept": retention["unlisted_kept"],
        "nothing_deleted_reason": (
            None
            if dry_run and status["would_delete_after_build"]
            else _nothing_deleted_reason(root, today, retention, days["applied_days"])
        ),
        "disk": disk_status(root),
    }
    if not dry_run:
        temporary = root / f"{STATUS_FILE}.tmp"
        temporary.write_text(json.dumps(status, indent=2, sort_keys=True), "utf-8")
        os.replace(temporary, root / STATUS_FILE)
    return {**status, "plan": retention}


def storage_status(root: Path) -> dict[str, Any]:
    """The last maintenance result, for ``health.json`` (never raises)."""
    path = root / STATUS_FILE
    if not path.exists():
        return {
            "status": "NOT_RUN",
            "nothing_deleted_reason": "maintain has not run yet; nothing is deleted.",
        }
    try:
        status = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {
            "status": "UNREADABLE",
            "nothing_deleted_reason": "maintenance.json unreadable.",
        }
    return {
        "status": (
            "ERRORS"
            if status.get("summary_errors") or status.get("liquidation_errors")
            else "OK"
        ),
        "updated_at": status.get("updated_at"),
        "summary_errors": status.get("summary_errors"),
        "liquidation_errors": status.get("liquidation_errors"),
        "retention": status.get("retention"),
        "deleted": status.get("deleted"),
        "kept": status.get("kept"),
        "nothing_deleted_reason": status.get("nothing_deleted_reason"),
    }
