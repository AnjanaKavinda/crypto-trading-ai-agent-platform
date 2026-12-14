"""``python -m trading_platform_api.recorder measure``: one day's cost per symbol.

For the coin measurement (item (d), #516): per market and symbol, the
day's message count, uncompressed bytes and raw bytes (each closed file's
compressed bytes shared out by the symbols' uncompressed shares; the totals
are exact from the recorder manifest), summary bytes per symbol, CPU and
memory from a ``docker stats`` log, the disk forecast at the retention
setting, and the archive rate on the PC. Descriptive only; nothing changes.
"""

from __future__ import annotations

import gzip
import json
import re
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.recorder.archive import FLOOR_BYTES
from trading_platform_api.recorder.summaries import manifest_entries

GB = Decimal(10**9)
_UNITS = {
    "B": 1,
    "KiB": 2**10,
    "MiB": 2**20,
    "GiB": 2**30,
    "kB": 10**3,
    "MB": 10**6,
    "GB": 10**9,
}


def _symbol(line: str) -> str:
    match = re.search(r'"stream":\s*"([a-z0-9]+)@', line)
    return match.group(1).upper() if match else "UNATTRIBUTED"


def raw_by_symbol(root: Path, day: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for entry in manifest_entries(root, day):
        market = entry["file"].split("/")[1]
        sizes: dict[str, list[int]] = {}
        path = root / entry["file"]
        if not path.is_file():
            continue
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            for line in handle:
                cell = sizes.setdefault(_symbol(line), [0, 0])
                cell[0] += 1
                cell[1] += len(line.encode("utf-8"))
        total = sum(c[1] for c in sizes.values()) or 1
        for symbol, (messages, raw) in sizes.items():
            item = out.setdefault(
                f"{market}:{symbol}",
                {"messages": 0, "uncompressed_bytes": 0, "raw_bytes": Decimal(0)},
            )
            item["messages"] += messages
            item["uncompressed_bytes"] += raw
            item["raw_bytes"] += Decimal(entry["bytes"]) * raw / total
    for item in out.values():
        item["raw_bytes"] = int(item["raw_bytes"].to_integral_value())
    return out


def summary_by_symbol(root: Path, day: str) -> dict[str, int]:
    path = root / "summaries" / day / "manifest.json"
    if not path.is_file():
        return {}
    out: dict[str, int] = {}
    for item in json.loads(path.read_text("utf-8")).get("files") or []:
        key = f"{item['market']}:{item['symbol']}"
        out[key] = out.get(key, 0) + int(item["bytes"])
    return out


def docker_stats(path: Path) -> dict[str, Any]:
    """``<time>,<CPU%>,<used> / <limit>`` lines from the runbook's sampler."""
    cpu: list[Decimal] = []
    memory: list[int] = []
    for line in path.read_text("utf-8").splitlines():
        parts = line.split(",")
        if len(parts) < 3:
            continue
        try:
            cpu.append(Decimal(parts[1].strip().rstrip("%")))
            used = parts[2].split("/")[0].strip()
            unit = re.search(r"[A-Za-z]+$", used)
            if unit is None or unit.group(0) not in _UNITS:
                continue
            memory.append(int(Decimal(used[: unit.start()]) * _UNITS[unit.group(0)]))
        except (ArithmeticError, ValueError):
            continue
    if not cpu:
        return {"samples": 0}
    return {
        "samples": len(cpu),
        "cpu_percent_mean": str(round(sum(cpu) / len(cpu), 2)),
        "cpu_percent_max": str(max(cpu)),
        "memory_max_mib": str(round(Decimal(max(memory or [0])) / 2**20, 1)),
    }


def measure(
    root: Path,
    day: str,
    *,
    stats_log: Path | None = None,
    keep_days: int = 14,
    archive_free_gb: Decimal | None = None,
) -> dict[str, Any]:
    entries = manifest_entries(root, day)
    raw_day = sum(int(e["bytes"]) for e in entries)
    summaries = summary_by_symbol(root, day)
    per_symbol = raw_by_symbol(root, day)
    for key, size in summaries.items():
        per_symbol.setdefault(
            key, {"messages": 0, "uncompressed_bytes": 0, "raw_bytes": 0}
        )["summary_bytes"] = size
    on_disk = sum(
        p.stat().st_size for p in (root / "data").glob("*/*/*") if p.is_file()
    )
    usage = shutil.disk_usage(root)
    at_retention = keep_days * raw_day
    report: dict[str, Any] = {
        "label": "recorder coin measurement (descriptive; recorded — not evidence)",
        "day": day,
        "per_symbol": dict(sorted(per_symbol.items())),
        "raw_bytes_day": raw_day,
        "summary_bytes_day": sum(summaries.values()),
        "server": {
            "disk_total_bytes": usage.total,
            "disk_free_bytes": usage.free,
            "raw_bytes_on_disk_now": on_disk,
            "keep_days": keep_days,
            "raw_bytes_at_retention": at_retention,
            "free_bytes_at_retention_estimate": usage.free + on_disk - at_retention,
        },
        "archive": {
            "bytes_per_day": raw_day,
            "floor_bytes": FLOOR_BYTES,
        },
    }
    if archive_free_gb is not None and raw_day:
        spare = archive_free_gb * GB - FLOOR_BYTES
        report["archive"]["days_until_floor"] = int(max(spare, Decimal(0)) // raw_day)
    if stats_log is not None:
        report["process"] = docker_stats(stats_log)
    return report
