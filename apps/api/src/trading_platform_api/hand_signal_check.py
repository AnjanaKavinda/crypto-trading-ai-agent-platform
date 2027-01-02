"""The paper record's new signals during the owner's hours (#516, the approved
``paper-record-screen-design``).

At each full hour from 08:30 to 21:30 Colombo a rule of ``hand-paper-record-v1`` can
give a signal that he could take. After that close, and again 30 minutes later when the
candle of the entry has closed, this works the signals out with the record's own code.

- **No request of its own.** It reads the record's stored candles and the newer closed
  ones that ``futures_refresh`` already keeps for the charts, both read only.
- **Apart from everything else.** Each check is a short process of its own with a time
  limit. If it fails or hangs, the last good check stays with its own time, the answer
  says "not checked" and why, and no other answer and no record run waits for it.
- **It writes nothing of the record's.** The last check is kept in memory and is worked
  out again after a restart. What each check showed is added to ``checks.jsonl`` beside
  the owner's notes (``hand_paper_marks``), when that folder is there. The record alone
  counts; the screen names any difference.
- **Before a note is saved** (``fresh``) it checks again if a newer candle has closed.

Not an order, not an alert, no size advice.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from trading_platform_api import futures_api
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import hand_record_desk as desk
from trading_platform_api.research.broad_data import QUARTER
from trading_platform_api.research.event_calendar import calendars_in_use
from trading_platform_api.research.futures_data import HOUR_MS

LOGGER = logging.getLogger(__name__)
SLEEP_SECONDS = 15.0
TIME_LIMIT_SECONDS = 180.0
RETRY = timedelta(minutes=1)
LATE = timedelta(minutes=10)  # after a close, before "not checked" is said
FIRST_RUNNING = "The first check since the start has not finished yet."
NEWEST_RUNNING = "The newest check has not finished yet."
Work = Callable[[datetime], Awaitable[dict[str, Any]]]


# ---- the files ---------------------------------------------------------------------------


def _served(root: Path, refreshed: Path, symbol: str, name: str, step: str) -> Path:
    found = futures_api.source(root, symbol, refreshed)
    return futures_api.folder_for(found, symbol, name, step)


NOT_IN = " candle is not in yet."
FETCHED_AGAIN = (
    " candles are not there yet. After a start of the API they are fetched again, which "
    "can take some minutes."
)


def only_waits(problem: str) -> bool:
    """Nothing went wrong yet: a candle comes about a minute after its close."""
    return problem.endswith((NOT_IN, FETCHED_AGAIN))


def newest_missing(root: Path, refreshed: Path, wanted: int) -> str | None:
    """What a check of ``wanted`` still waits for. Reads the ends of the files only."""
    for coin in rec.COINS:
        for interval, step in (("15m", QUARTER), ("1h", HOUR_MS)):
            folder = _served(root, refreshed, coin, "klines", interval)
            path = futures_api._path(folder, coin, "klines", interval)
            try:
                last = futures_api.last_time(path)
            except FileNotFoundError:
                # A new container starts without the chart refresh's own copies.
                return f"{coin}: the {interval}{FETCHED_AGAIN}"
            except futures_problems():
                return f"{coin}: no {interval} candles can be read."
            if last + step < wanted - wanted % step:
                return f"{coin}: the newest {interval}{NOT_IN}"
    return None


def futures_problems() -> tuple[type[Exception], ...]:
    from trading_platform_api.hand_paper_record_api import _PROBLEMS

    return _PROBLEMS


def work_out(root: Path, refreshed: Path, now: datetime) -> dict[str, Any]:
    folder = root / rec.FOLDER
    frozen = rec.read_freeze((folder / rec.FREEZE_FILE).read_bytes())
    stored = rec.load_inputs(folder)
    newer = {}
    for coin in rec.COINS:
        parts = {
            step: futures_api.load_dataset(
                _served(root, refreshed, coin, "klines", step), coin, "klines", step
            ).rows
            for step in ("15m", "1h")
        }
        funding = futures_api.load_dataset(
            _served(root, refreshed, coin, "funding", "1h"), coin, "funding"
        ).rows
        newer[coin] = desk.Newer(
            parts["15m"],
            parts["1h"],
            [(int(row[0]), rec.D(row[1])) for row in funding],
        )
    return desk.check(stored, newer, frozen, now, calendars_in_use())


def main() -> int:
    """One check in a process of its own: the answer, or why there is none, as JSON."""
    root, refreshed, now = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    if hasattr(os, "nice"):
        os.nice(10)
    try:
        answer = work_out(root, refreshed, datetime.fromisoformat(now))
    except futures_problems() as exc:
        # Only this view's own messages: another one may name a path.
        said = str(exc) if isinstance(exc, desk.NotChecked) else type(exc).__name__
        answer = {"problem": said}
    print(json.dumps(answer))
    return 0


# ---- the service --------------------------------------------------------------------------


class CheckFailed(RuntimeError):
    pass


class HandSignalChecker:
    def __init__(
        self,
        root: Path,
        refreshed: Path,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        work: Work | None = None,
        time_limit: float = TIME_LIMIT_SECONDS,
        marks: Path | None = None,
        timetable: Callable[[datetime], int] = desk.wanted_cut,
    ) -> None:
        self.root, self.refreshed = root, refreshed
        self.clock, self.sleep = clock, sleep
        self.work = work or self._process
        self.time_limit = time_limit
        self.marks = marks
        self.timetable = timetable
        self.lock = asyncio.Lock()  # one check at a time
        self.before: dict[str, Any] = {}  # the signals of the last kept line
        self.last: dict[str, Any] | None = None
        self.checked_at: datetime | None = None
        self.checked: int | None = None  # the moment the last good check was for
        self.problem: str | None = None
        self.retry_at: datetime | None = None

    async def _process(self, now: datetime) -> dict[str, Any]:
        keep = ("PATH", "PYTHONPATH", "SYSTEMROOT", "LANG", "HOME")
        child = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "trading_platform_api.hand_signal_check",
            str(self.root),
            str(self.refreshed),
            now.isoformat(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={name: os.environ[name] for name in keep if name in os.environ},
        )
        try:
            out, _ = await child.communicate()
        finally:
            if child.returncode is None:  # the time limit, or the API stops
                child.kill()
                await child.wait()
        if child.returncode != 0:
            raise CheckFailed("The check ended without an answer.")
        found = json.loads(out)
        if "problem" in found:
            raise CheckFailed(
                f"The signals could not be worked out: {found['problem']}"
            )
        return found

    async def step(self) -> bool:
        """Check if something is due. True: there is a new good check."""
        async with self.lock:
            return await self._step()

    async def _step(self) -> bool:
        now = self.clock()
        wanted = self.timetable(now)
        if self.checked is not None and self.checked >= wanted:
            return False
        if self.retry_at is not None and now < self.retry_at:
            return False
        missing = await self._missing(wanted)
        if missing is not None:
            self.problem = missing
            return False
        self.problem = await self._run(now)
        if self.problem is None:
            return True
        LOGGER.warning("hand_signal_check_failed %s", self.problem)
        self.retry_at = now + RETRY
        return False

    async def _missing(self, wanted: int) -> str | None:
        folder = self.root / rec.FOLDER
        if not (folder / rec.FREEZE_FILE).is_file():
            return "The record has no freeze record."
        if not (folder / "um-futures").is_dir():
            return "The record's own candles are not in yet."
        return await asyncio.to_thread(
            newest_missing, self.root, self.refreshed, wanted
        )

    async def _run(self, now: datetime) -> str | None:
        """One check. None: it is the new last one. Otherwise what went wrong."""
        try:
            found = await asyncio.wait_for(self.work(now), self.time_limit)
        except TimeoutError:
            return "The check took too long and was stopped."
        except (CheckFailed, OSError, ValueError) as exc:
            return str(exc) if isinstance(exc, CheckFailed) else type(exc).__name__
        self.last, self.checked_at = found, self.clock()
        self.checked = self.timetable(now)
        self.problem = self.retry_at = None
        await asyncio.to_thread(self._keep, found, _iso(self.checked_at))
        return None

    def _keep(self, found: dict[str, Any], checked_at: str) -> None:
        """What this check showed, for later. A failure here never stops a check."""
        if self.marks is None or not self.marks.is_dir():
            return
        try:
            notes.keep_check(
                self.marks, notes.shown_line(self.before, found, checked_at)
            )
        except OSError as exc:
            LOGGER.warning("hand_signal_check_not_kept %s", type(exc).__name__)
        else:
            self.before = {s["signal_id"]: s for s in found.get("signals") or []}

    async def fresh(self) -> tuple[dict[str, Any] | None, str | None]:
        """The last check if no newer candle has closed since, or a new one now; or why
        it is not known which trades are still open. A candle may be ``LATE``."""
        async with self.lock:
            now = self.clock()
            newest = rec._ms(now) // QUARTER * QUARTER
            if self.last is None or rec._parse(self.last["candles_to"]) < newest:
                problem = await self._missing(
                    rec._ms(now - LATE) // QUARTER * QUARTER
                ) or await self._run(now)
                if problem is not None:
                    return None, problem
            return self.last, None

    async def run_forever(self) -> None:
        while True:
            try:
                await self.step()
            except Exception:  # noqa: BLE001 - logged; the API keeps running
                self.problem = "The check failed."
                self.retry_at = self.clock() + RETRY
                LOGGER.exception("hand_signal_check_run_failed")
            await self.sleep(SLEEP_SECONDS)

    def answer(self, now: datetime) -> dict[str, Any]:
        """``CHECKED`` only when the last close that matters has really been checked."""
        wanted = desk.wanted_cut(now)
        status, reason = "CHECKED", None
        if self.checked is None or self.checked < wanted:
            late = now - datetime.fromtimestamp(wanted / 1000, UTC) >= LATE
            status = "NOT_CHECKED" if late or self.checked is None else "CHECKING"
            reason = self.problem
            if reason is None and status == "NOT_CHECKED":
                reason = FIRST_RUNNING if self.checked is None else NEWEST_RUNNING
        elif self.last is not None and self.last["ended"]:
            status = "ENDED"
        last = self.last or {}
        return {
            "status": status,
            "reason": reason,
            "checked_at": None if self.checked_at is None else _iso(self.checked_at),
            "candles_to": last.get("candles_to"),
            "next_check_at": None
            if status == "ENDED"
            else rec._iso_ms(desk.next_signal(now)),
            "since": last.get("since"),
            "signals": last.get("signals"),
            "exits": last.get("exits"),
        }


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


OFF = {
    "status": "OFF",
    "checked_at": None,
    "candles_to": None,
    "next_check_at": None,
    "since": None,
    "signals": None,
    "exits": None,
}


def attach_hand_signal_check(app: Any) -> None:
    """Sets ``app.state.hand_signal_checker`` (or why there is none). It needs the
    candles that ``futures_refresh`` keeps, so it is on only when that is."""
    app.state.hand_signal_checker = None
    app.state.hand_signal_check_disabled_reason = (
        app.state.futures_refresh_disabled_reason
    )
    root = os.environ.get(futures_api.ROOT_ENV)
    refreshed = futures_api.refresh_root()
    if app.state.futures_refresher is not None and root and refreshed is not None:
        app.state.hand_signal_checker = HandSignalChecker(
            Path(root), refreshed, marks=notes.folder()
        )


if __name__ == "__main__":
    raise SystemExit(main())
