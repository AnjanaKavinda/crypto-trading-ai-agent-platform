"""Hourly gzip JSON-lines files, SHA-256 manifests, gap report and heartbeat.

Layout under the output root (all times UTC):

- ``data/<market>/<YYYY-MM-DD>/<market>-<YYYYMMDDTHH>-<n>.jsonl.gz``: one line
  per received message, ``{"recv_ms": ..., "conn": ..., "msg": <raw message>}``
  with the exchange's message kept byte for byte. ``n`` numbers the segments
  of one hour (a restart starts a new segment; no file is ever reopened).
- ``manifests/<YYYY-MM-DD>.jsonl``: one line per closed file with its SHA-256,
  size, record count and first/last receive time.
- ``gaps.jsonl``: every disconnect, sequence gap and failed snapshot, and
  every restart: ``STOPPED`` on a clean shutdown and ``STARTED`` on start,
  with ``since``, the last record time of the previous run's closed files.
- ``health.json``: the heartbeat, replaced atomically every few seconds.
"""

from __future__ import annotations

import gzip
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any


def _now_ms(clock: Callable[[], datetime]) -> int:
    return int(clock().timestamp() * 1000)


def _iso(milliseconds: int) -> str:
    return (
        datetime.fromtimestamp(milliseconds / 1000, UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


@dataclass
class _Open:
    path: Path
    handle: gzip.GzipFile
    hour: str
    records: int = 0
    first_ms: int | None = None
    last_ms: int | None = None


class RecorderStore:
    def __init__(
        self, root: Path, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self.root = root
        self.clock = clock
        self._open: dict[str, _Open] = {}
        for folder in ("data", "manifests"):
            (root / folder).mkdir(parents=True, exist_ok=True)

    # ---- data files -------------------------------------------------------

    def _path(self, market: str, hour: str) -> Path:
        day = f"{hour[:4]}-{hour[4:6]}-{hour[6:8]}"
        folder = self.root / "data" / market / day
        folder.mkdir(parents=True, exist_ok=True)
        segment = 0
        while True:
            path = folder / f"{market}-{hour}-{segment}.jsonl.gz"
            if not path.exists():
                return path
            segment += 1

    def write(self, market: str, conn: str, raw: str, recv_ms: int) -> None:
        """Append one raw exchange message (already valid JSON text)."""
        hour = datetime.fromtimestamp(recv_ms / 1000, UTC).strftime("%Y%m%dT%H")
        current = self._open.get(market)
        if current is not None and current.hour != hour:
            self._close(market)
            current = None
        if current is None:
            path = self._path(market, hour)
            current = _Open(path, gzip.open(path, "wb"), hour)
            self._open[market] = current
        line = f'{{"recv_ms":{recv_ms},"conn":{json.dumps(conn)},"msg":{raw}}}\n'
        current.handle.write(line.encode("utf-8"))
        current.records += 1
        current.first_ms = recv_ms if current.first_ms is None else current.first_ms
        current.last_ms = recv_ms

    def rotate(self) -> None:
        """Close every file whose hour has ended (called from the heartbeat)."""
        hour = self.clock().astimezone(UTC).strftime("%Y%m%dT%H")
        for market in [m for m, o in self._open.items() if o.hour != hour]:
            self._close(market)
        # Flush the open files so a crash loses seconds, not an hour. A file
        # with no manifest line (crash before close) is never trusted.
        for current in self._open.values():
            current.handle.flush()

    def close_all(self) -> None:
        for market in list(self._open):
            self._close(market)

    def _close(self, market: str) -> None:
        current = self._open.pop(market)
        current.handle.close()
        raw = current.path.read_bytes()
        entry = {
            "file": current.path.relative_to(self.root).as_posix(),
            "sha256": sha256(raw).hexdigest(),
            "bytes": len(raw),
            "records": current.records,
            "first_recv": _iso(current.first_ms or 0),
            "last_recv": _iso(current.last_ms or 0),
            "closed_at": _iso(_now_ms(self.clock)),
        }
        day = f"{current.hour[:4]}-{current.hour[4:6]}-{current.hour[6:8]}"
        self._append(self.root / "manifests" / f"{day}.jsonl", entry)

    # ---- gap report and heartbeat ----------------------------------------

    def gap(self, **fields: Any) -> dict[str, Any]:
        entry = {"recorded_at": _iso(_now_ms(self.clock)), **fields}
        self._append(self.root / "gaps.jsonl", entry)
        return entry

    def last_record_iso(self, market: str) -> str | None:
        """The latest ``last_recv`` of a closed file of ``market`` (manifests)."""
        for manifest in sorted((self.root / "manifests").glob("*.jsonl"), reverse=True):
            found = [
                str(entry.get("last_recv"))
                for entry in (
                    json.loads(line)
                    for line in manifest.read_text("utf-8").splitlines()
                    if line.strip()
                )
                if str(entry.get("file", "")).split("/")[1:2] == [market]
            ]
            if found:
                return max(found)
        return None

    def health(self, body: dict[str, Any]) -> None:
        target = self.root / "health.json"
        temporary = self.root / "health.json.tmp"
        temporary.write_text(json.dumps(body, indent=2, sort_keys=True), "utf-8")
        os.replace(temporary, target)

    @staticmethod
    def _append(path: Path, entry: dict[str, Any]) -> None:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())


def day_summary(root: Path, day: str) -> dict[str, Any]:
    """Measured storage for one UTC day from its manifest (for the estimate)."""
    manifest = root / "manifests" / f"{day}.jsonl"
    per_market: dict[str, dict[str, int]] = {}
    if manifest.exists():
        for line in manifest.read_text("utf-8").splitlines():
            entry = json.loads(line)
            market = entry["file"].split("/")[1]
            item = per_market.setdefault(market, {"files": 0, "bytes": 0, "records": 0})
            item["files"] += 1
            item["bytes"] += int(entry["bytes"])
            item["records"] += int(entry["records"])
    gaps = 0
    gap_file = root / "gaps.jsonl"
    if gap_file.exists():
        gaps = sum(
            1
            for line in gap_file.read_text("utf-8").splitlines()
            if json.loads(line).get("recorded_at", "").startswith(day)
        )
    return {
        "day": day,
        "markets": per_market,
        "total_bytes": sum(item["bytes"] for item in per_market.values()),
        "gaps_recorded": gaps,
    }
