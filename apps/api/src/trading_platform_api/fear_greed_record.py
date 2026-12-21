"""The daily Fear & Greed record for ``practice-signal-feargreed-v1`` (#516).

``owner-answer:fear-greed-prereg`` (follow-on): "the daily fetch stores each index
value with its fetch time from the start". ``owner-answer:fear-greed-own-record-mount``:
the API writes the study's own file through one writable mount.

Once per UTC day, from 01:00 UTC (the study's cut-over), the API reads the
alternative.me index and appends one line to ``<folder>/desk-daily.jsonl``, in
the format ``research/fear_greed.py``'s ``own-record`` stage reads
(``own-record/*.jsonl``): ``fetched_at`` (UTC), ``latest_day``, ``value``, plus the
vendor's label and time stamp.

- **Append-only.** A line is never rewritten or deleted; a day already stored is
  skipped; a file that does not read back cleanly is never appended to.
- **Point in time.** Only today's value is stored, fetched today. After downtime
  past days are never back-filled from the vendor (they would not be point in time).
- **Fail closed, quietly.** A failed read retries later the same day; the log line
  carries a reason code only, never a value.

Information only: no signal, rule or order path.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api.research import fear_greed_today
from trading_platform_api.research.fear_greed import own_record
from trading_platform_api.research.fear_greed_today import FearGreedUnavailable

LOGGER = logging.getLogger(__name__)

FOLDER_ENV = "TRADING_PLATFORM_FEAR_GREED_OWN_RECORD_DIR"
READ_ENV = "TRADING_PLATFORM_FEAR_GREED"  # the desk read's switch turns this off too
FILE_NAME = "desk-daily.jsonl"
SOURCE = "api-daily"
CUTOVER = timedelta(hours=1)
RETRY_SECONDS = 15 * 60.0


class RecordInvalid(Exception):
    """The file does not read back as the study reads it; nothing is appended."""


def folder() -> Path | None:
    raw = os.environ.get(FOLDER_ENV, "").strip()
    return Path(raw) if raw else None


def read_lines(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        lines = [
            json.loads(line) for line in path.read_text("utf-8").splitlines() if line
        ]
        if not all(isinstance(line, dict) for line in lines):
            raise ValueError("a line is not a JSON object")
        own_record(lines)  # exactly the study's reader
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RecordInvalid(f"{type(exc).__name__}") from exc
    return lines


def summary(path: Path | None, not_recording: str | None = None) -> dict[str, Any]:
    """Days stored as the study counts them, the first and last day, and whether
    this API is adding to the record (``not_recording`` says why not)."""
    empty = {"days_stored": None, "first_day": None, "last_day": None}
    if path is None:
        return {"status": "OFF", "reason": not_recording or "NO_FOLDER", **empty}
    try:
        days = sorted(own_record(read_lines(path / FILE_NAME)))
    except RecordInvalid as exc:
        return {"status": "INVALID", "reason": f"RECORD_UNREADABLE: {exc}", **empty}
    return {
        "status": "NOT_RECORDING" if not_recording else "RECORDING",
        "reason": not_recording,
        "days_stored": len(days),
        "first_day": days[0].isoformat() if days else None,
        "last_day": days[-1].isoformat() if days else None,
    }


def line_for(reading: fear_greed_today.Reading, fetched_at: datetime) -> dict[str, Any]:
    return {
        "fetched_at": fetched_at.astimezone(UTC).isoformat(),
        "latest_day": reading.day.isoformat(),
        "value": reading.value,
        "label": reading.label,
        "vendor_timestamp": int(reading.stamped_at.timestamp()),
        "source": SOURCE,
    }


def client() -> httpx.AsyncClient:
    """Plain client: no auth, no cookies kept between reads, no redirects."""
    return httpx.AsyncClient(
        timeout=fear_greed_today.TIMEOUT_SECONDS, follow_redirects=False
    )


class FearGreedRecorder:
    def __init__(
        self,
        root: Path,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.root = root
        self.clock = clock
        self.sleep = sleep

    @property
    def path(self) -> Path:
        return self.root / FILE_NAME

    async def store_today(self) -> str:
        """One attempt. Returns what happened, as a code (never a value)."""
        now = self.clock()
        today = now.date()
        if now - datetime.combine(today, datetime.min.time(), UTC) < CUTOVER:
            return "BEFORE_CUTOVER"
        try:
            stored = own_record(read_lines(self.path))
        except RecordInvalid as exc:
            return f"RECORD_UNREADABLE {exc}"
        if today in stored:
            return "ALREADY_STORED"
        try:
            async with client() as http:
                readings = await fear_greed_today.fetch_readings(http, now)
        except FearGreedUnavailable as exc:
            return exc.reason
        fetched_at = self.clock()
        found = [r for r in readings if r.day == today]
        if not found or fetched_at.date() != today:
            return "TODAY_NOT_PUBLISHED"  # never a past day
        line = json.dumps(line_for(found[0], fetched_at), sort_keys=True) + "\n"
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            if self.path.is_file() and self.path.stat().st_size:
                with self.path.open("rb") as existing:
                    existing.seek(-1, os.SEEK_END)
                    if existing.read(1) != b"\n":  # a hand-edited last line
                        line = "\n" + line
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            return f"WRITE_FAILED {type(exc).__name__}"
        return "STORED"

    async def run_forever(self) -> None:
        while True:
            try:
                outcome = await self.store_today()
            except Exception:  # noqa: BLE001 - logged; the API keeps running
                outcome = "RUN_FAILED"
                LOGGER.exception("fear_greed_record_run_failed")
            if outcome == "STORED":
                LOGGER.info("fear_greed_record_stored")
            elif outcome not in ("ALREADY_STORED", "BEFORE_CUTOVER", "RUN_FAILED"):
                LOGGER.warning("fear_greed_record_not_stored %s", outcome)
            await self.sleep(RETRY_SECONDS)


def disabled_reason(settings: Any) -> str | None:
    if os.environ.get(READ_ENV, "enabled").strip().lower() == "disabled":
        return f"{READ_ENV} is disabled; nothing is read or stored"
    if settings.mode.value != "research" or settings.environment.value != "dev":
        return "LOCAL_RESEARCH_REQUIRED"
    if folder() is None:
        return f"{FOLDER_ENV} is not set; nothing is stored"
    return None


def attach_fear_greed_record(app: Any) -> None:
    """Sets ``app.state.fear_greed_recorder`` (or why there is none)."""
    reason = disabled_reason(app.state.settings)
    root = folder()
    app.state.fear_greed_record_disabled_reason = reason
    app.state.fear_greed_recorder = (
        FearGreedRecorder(root) if reason is None and root is not None else None
    )
