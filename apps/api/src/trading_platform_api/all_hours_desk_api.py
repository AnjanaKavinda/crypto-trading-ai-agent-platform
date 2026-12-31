"""``all-hours-paper-record-v1`` for the desk and the phone (#516,
``owner-answer:all-hours-paper-record-v1-build``).

- ``GET /api/research/all-hours-paper-record``: the program's state, the four accounts,
  A beside B by month, D less C, and the signals of the last ``DAYS`` days;
- ``GET /api/research/all-hours-paper-record/signals?month=YYYY-MM``: those of one month.

The record's own program (a service of its own) counts; this only reads its
``counted.json.gz`` and ``status.json`` under the Futures research root and counts
nothing again. ``counted.json.gz`` is unfiltered: it is never served or logged, and all
that leaves this module has gone through ``research/all_hours_shown.py``.

**What is hidden** hangs on the running paper record: which of its trades are open
without the owner's note, by the API's newest check of it. Without a check nothing of
this record is served (``NOT_CHECKED``). At night the page's own check stands still, so
``NightWatch`` runs a second one of the same kind while this record is on.

This module adds four times to a signal and never mixes them up: saved by the record's
program, first given to the desk, accepted by Telegram, and what the owner's own note
says. No verdict, no order path, no size advice.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from trading_platform_api import futures_api
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api.hand_signal_check import HandSignalChecker
from trading_platform_api.research import all_hours_counted as counted
from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import hand_record_desk as desk
from trading_platform_api.research.all_hours_record import LABEL, START, STATUS
from trading_platform_api.research.all_hours_rounds import IN_TIME
from trading_platform_api.research.all_hours_shown import (
    Known,
    Message,
    Protected,
    Shown,
    key_of,
)
from trading_platform_api.research.broad_data import DAY_MS
from trading_platform_api.research.broad_trades import ENTRY_DELAY
from trading_platform_api.research.read_only_report import ReadOnlyError
from trading_platform_api.research.signal_page_fields import (
    _costs_usdt as costs_usdt,
)

LOGGER = logging.getLogger(__name__)
FOLDER = ah.RECORD_ID
ON_DESK = "all-hours-on-desk.jsonl"  # beside the owner's notes, only added to
DAYS = 45  # longer than any trade can last (30 days in D)
STALE = timedelta(minutes=45)
WATCH_SECONDS = 15.0
PHONE_LIMIT_SECONDS = 2.0
OVER = ("ENDED", "STOPPED")
_HEADERS = {"Cache-Control": "no-store"}
_MONTH = re.compile(r"20\d{2}-(0[1-9]|1[0-2])")
_LOCK = threading.Lock()
Json = dict[str, Any]


def root() -> Path | None:
    raw = os.environ.get(futures_api.ROOT_ENV)
    return Path(raw) / FOLDER if raw else None


def _read(path: Path) -> Json | None:
    """A small file that the program replaces whole; None if it is not there."""
    for attempt in range(3):
        try:
            body = json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):  # just being replaced
            if attempt == 2:
                raise
            time.sleep(0.05)
            continue
        if not isinstance(body, dict):
            raise ValueError("not an object")
        return body
    return None


# ---- the program's state -----------------------------------------------------------------


def program(folder: Path | None, now: datetime) -> Json:
    """From ``status.json`` alone; it holds no figure in USDT and no number of trades."""
    found: Json = {
        "status": "NOT_STARTED",
        "ran_at": None,
        "stands_still": False,
        "last_round": None,
        "next_round_at": None,
        "fetch_failed": None,
        "not_in_yet": None,
        "clock_ahead_ms": None,
    }
    if folder is None or not (folder / START).is_file():
        return found
    said = _read(folder / STATUS)
    if said is None:
        return found | {"status": "WAITING_FOR_FIRST_ROUND"}
    status, ran_at = str(said["status"]), said["ran_at"]
    over = status in OVER
    found |= {name: said.get(name) for name in found if name in said}
    ran = datetime.fromisoformat(ran_at)
    half = now.replace(minute=now.minute // 30 * 30, second=0, microsecond=0)
    return found | {
        "stands_still": not over and now - ran > STALE,
        "next_round_at": None
        if over or status.startswith("REFUSED")
        else notes.iso(half + timedelta(minutes=31)),
    }


# ---- what the filter has to know -----------------------------------------------------------


def newest(checkers: Sequence[Any]) -> Mapping[str, Any] | None:
    """The newest check of the running paper record."""
    found = [one.last for one in checkers if one is not None and one.last is not None]
    return max(found, key=lambda one: rec._parse(one["candles_to"]), default=None)


def read_notes(place: Path | None) -> dict[str, Json] | None:
    """The owner's notes, or None when they cannot be read or are not set up."""
    if place is None or not place.is_dir():
        return None
    try:
        return notes.read_marks(place)
    except notes.MarksUnreadable:
        return None


def known_of(last: Mapping[str, Any], held: Mapping[str, Any] | None) -> Known:
    """The running record's open trades without a note, as of that check. Without
    readable notes every open trade is one."""
    found = []
    for name in sorted(last["open"]):
        if held is None or name not in held:
            _, coin, side, now = key_of(name)
            found.append(Protected(name, coin, side, now + ENTRY_DELAY))
    return Known(tuple(found), rec._parse(last["candles_to"]), held is not None)


@dataclass
class View:
    """One state of the file and of what is protected, each part worked out once."""

    shown: Shown
    _made: dict[str, Any] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _once(self, name: str, make: Callable[[], Any]) -> Any:
        with self._lock:
            if name not in self._made:
                self._made[name] = make()
            return self._made[name]

    def signals(self) -> list[Json]:
        """With the costs of each open trade that may be shown, for the live result."""

        def make() -> list[Json]:
            found = self.shown.signals()
            for row in found:
                for name, one in row["accounts"].items():
                    if one["state"] == "OPEN":
                        account = self.shown.counted.accounts[name]
                        trade = account.trades[key_of(row["signal_id"])]
                        one["costs_usdt"] = costs_usdt(trade)
            return found

        made: list[Json] = self._once("signals", make)
        return made

    def messages(self) -> list[Message]:
        found: list[Message] = self._once("messages", self.shown.messages)
        return found

    def rest(self) -> Json:
        def make() -> Json:
            one = self.shown
            return {
                "head": one.head(),
                "accounts": one.accounts(),
                "months": one.months(),
                "d_less_c": one.more_less(),
            }

        found: Json = self._once("rest", make)
        return found


# The last file read and the last view of it.
_FILE: dict[tuple[Any, ...], counted.Counted] = {}
_VIEW: dict[tuple[Any, ...], View] = {}


def is_not_counted(exc: Exception) -> bool:
    return isinstance(exc, ReadOnlyError) and str(exc).startswith("NOT_COUNTED")


def file_key(folder: Path) -> tuple[Any, ...]:
    facts = (folder / counted.COUNTED).stat()
    return str(folder), facts.st_size, facts.st_mtime_ns


def view(folder: Path, known: Known) -> View:
    """Raises ``ReadOnlyError`` if there is no whole file."""
    with _LOCK:
        try:
            key = file_key(folder)
        except FileNotFoundError:
            raise ReadOnlyError("NOT_COUNTED: no round has counted yet") from None
        made = _VIEW.get((key, known))
        if made is None:
            held = _FILE.get(key)
            if held is None:
                held = counted.read(folder)
                _FILE.clear()
                _FILE[key] = held
            made = View(Shown(held, known))
            _VIEW.clear()
            _VIEW[key, known] = made
        return made


# ---- the times -------------------------------------------------------------------------------


def read_on_desk(place: Path | None) -> dict[str, str] | None:
    """When the desk was first given each signal; None if that is not known."""
    if place is None or not place.is_dir():
        return None
    try:
        path = place / ON_DESK
        data = path.read_bytes() if path.exists() else b""
        if data and not data.endswith(b"\n"):
            raise ValueError("the last line is not whole")
        found: dict[str, str] = {}
        for raw in data.decode("utf-8").splitlines():
            line = json.loads(raw)
            for name in line["signals"]:
                found.setdefault(name, line["at"])
        return found
    except (OSError, ValueError, LookupError, TypeError) as exc:
        LOGGER.warning("all_hours_on_desk_not_read %s", type(exc).__name__)
        return None


def given_to_the_desk(
    place: Path | None, names: Sequence[str], now: datetime
) -> dict[str, str] | None:
    """The same, with the signals of this answer written down first."""
    with _LOCK:
        found = read_on_desk(place)
        if found is None or place is None:
            return None
        fresh = sorted(set(names) - found.keys())
        if fresh:
            at = notes.iso(now)
            try:
                notes._append(place / ON_DESK, {"at": at, "signals": fresh})
            except OSError as exc:
                LOGGER.warning("all_hours_on_desk_not_kept %s", type(exc).__name__)
                return found
            found |= dict.fromkeys(fresh, at)
        return found


def _seen(name: str, held: Mapping[str, Json] | None) -> Json:
    """Only his own note can say it; accepted by Telegram never means seen."""
    note = (held or {}).get(name)
    if note is None:
        return {"before_the_entry": "NOT_KNOWN", "note_saved_at": None}
    return {
        "before_the_entry": "YES" if note["seen_in_time"] else "NO",
        "note_saved_at": note["marked_at"],
    }


def with_times(
    signals: Sequence[Json],
    held: Mapping[str, Json] | None,
    on_desk: Mapping[str, str] | None,
    accepted: Mapping[str, str] | None,
) -> list[Json]:
    """``phone``: ``known`` false means the database did not answer."""
    return [
        one
        | {
            "times": {
                "saved_at": one["saved_at"],
                "first_given_to_the_desk_at": (on_desk or {}).get(one["signal_id"]),
                "accepted_by_telegram_at": (accepted or {}).get(one["signal_id"]),
                "telegram_known": accepted is not None,
                "seen_by_him": _seen(one["signal_id"], held),
            }
        }
        for one in signals
    ]


def _parts(
    months: Sequence[Json], signals: Sequence[Json], held: Mapping[str, Json] | None
) -> list[Json]:
    """Each month with how many of its signals were saved before the entry, and how many
    he saw in time by his own notes. Signals are public, so nothing is hidden here."""
    there = [one for one in signals if not one["gone"]]
    found = []
    for month in months:
        ends = [(month["from"], month["until"])]
        if month["part"] is not None:
            ends.append((month["part"][0], month["part"][1]))
        begin = max(rec._parse(a) for a, _ in ends)
        until = min(rec._parse(b) for _, b in ends)
        mine = [one for one in there if begin <= rec._parse(one["signal_at"]) < until]
        seen = Counter(
            _seen(one["signal_id"], held)["before_the_entry"] for one in mine
        )
        found.append(
            month
            | {
                "signals_saved_in_time": sum(one["mark"] == IN_TIME for one in mine),
                "seen_before_the_entry": None
                if held is None
                else {
                    "yes": seen["YES"],
                    "not_in_time": seen["NO"],
                    "not_known": seen["NOT_KNOWN"],
                },
            }
        )
    return found


# ---- the answers --------------------------------------------------------------------------------

EMPTY: Json = {
    "head": None,
    "accounts": None,
    "months": None,
    "d_less_c": None,
    "signals_from": None,
    "signals": None,
}


def _answered(
    folder: Path | None,
    now: datetime,
    checkers: Sequence[Any],
    place: Path | None,
    empty: Json,
    make: Callable[[View, dict[str, Json] | None], Json],
) -> Json:
    """The program's state and, when the figures can be served, what ``make`` takes from
    the view. Any error is told by its type alone: its text could hold a figure."""
    body: Json = {"label": LABEL, "as_of": notes.iso(now), "reason": None}
    body |= {"program": None, "paper_record_checked_to": None}
    try:
        body |= {"program": program(folder, now)}
        body |= {"status": body["program"]["status"]}
        if folder is None or body["status"] == "NOT_STARTED":
            return body | empty
        last = newest(checkers)
        if last is None:
            why = (
                "Which paper trades still wait for your note is not known yet: the "
                "check of the paper record has not finished since the API started."
            )
            return body | {"status": "NOT_CHECKED", "reason": why} | empty
        held = read_notes(place)
        found = make(view(folder, known_of(last, held)), held)
        return body | {"paper_record_checked_to": last["candles_to"]} | found
    except ReadOnlyError as exc:
        code = str(exc).split(":", 1)[0]
        status = "NOT_COUNTED" if code == "NOT_COUNTED" else "UNREADABLE"
        return body | {"status": status, "reason": code} | empty
    except Exception as exc:  # noqa: BLE001 - its type alone is told
        LOGGER.warning("all_hours_record_not_read %s", type(exc).__name__)
        return body | {"status": "UNREADABLE", "reason": type(exc).__name__} | empty


def _between(signals: Sequence[Json], begin: int, end: int) -> list[Json]:
    return [one for one in signals if begin <= rec._parse(one["signal_at"]) < end]


def record_answer(
    folder: Path | None, now: datetime, checkers: Sequence[Any], place: Path | None
) -> Json:
    begin = rec._ms(now) - DAYS * DAY_MS

    def make(made: View, held: dict[str, Json] | None) -> Json:
        signals, rest = made.signals(), made.rest()
        return rest | {
            "months": _parts(rest["months"], signals, held),
            "signals_from": rec._iso_ms(begin),
            "signals": _between(signals, begin, rec._ms(now) + DAY_MS),
        }

    return _answered(folder, now, checkers, place, EMPTY, make)


def month_answer(
    folder: Path | None,
    now: datetime,
    checkers: Sequence[Any],
    place: Path | None,
    month: str,
) -> Json:
    begin = datetime.fromisoformat(f"{month}-01T00:00:00+00:00")
    end = (begin + timedelta(days=32)).replace(day=1)

    def make(made: View, _: dict[str, Json] | None) -> Json:
        return {"signals": _between(made.signals(), rec._ms(begin), rec._ms(end))}

    empty: Json = {"signals": None}
    return _answered(folder, now, checkers, place, empty, make) | {"month": month}


async def _accepted(state: Any, signals: Sequence[Json]) -> dict[str, str] | None:
    """When Telegram accepted the first message on each signal."""
    from trading_platform_api.paper_messages import PAPER

    store = getattr(state, "dispatch_store", None)
    if store is None:
        return None
    keys = {f"{PAPER}:{one['signal_id']}:NEW": one["signal_id"] for one in signals}
    try:
        found = await asyncio.wait_for(store.times(list(keys)), PHONE_LIMIT_SECONDS)
    except Exception:  # noqa: BLE001 - said in the answer; the page is still served
        return None
    accepted = {}
    for key, events in found.items():
        at = events.get("SENT") or events.get("REPEAT_SENT")
        if at is not None:
            accepted[keys[key]] = notes.iso(at)
    return accepted


async def _served(state: Any, make: Callable[..., Json], *more: Any) -> Json:
    now, place = datetime.now(UTC), notes.folder()
    checkers = checkers_of(state)
    # In a thread: the other answers do not wait while this is worked out.
    body = await asyncio.to_thread(make, root(), now, checkers, place, *more)
    if body["signals"] is None:
        return body
    names = [one["signal_id"] for one in body["signals"]]
    on_desk = await asyncio.to_thread(given_to_the_desk, place, names, now)
    accepted = await _accepted(state, body["signals"])
    held = await asyncio.to_thread(read_notes, place)
    return body | {"signals": with_times(body["signals"], held, on_desk, accepted)}


def checkers_of(state: Any) -> tuple[Any, Any]:
    return (
        getattr(state, "hand_signal_checker", None),
        getattr(state, "night_signal_checker", None),
    )


def _said(status: int, code: str, detail: str) -> JSONResponse:
    content = {"label": LABEL, "code": code, "detail": detail}
    return JSONResponse(content, status_code=status, headers=_HEADERS)


def _outside(request: Request) -> JSONResponse | None:
    settings = request.app.state.settings
    if settings.mode.value == "research" and (
        settings.environment.value in {"dev", "test"}
    ):
        return None
    return _said(
        403,
        "ALL_HOURS_PAPER_RECORD_LOCAL_RESEARCH_REQUIRED",
        "The 24-hour paper record is served in local research mode only.",
    )


def create_all_hours_record_router() -> APIRouter:
    router = APIRouter(prefix="/api/research", tags=["all-hours-paper-record"])

    @router.get("/all-hours-paper-record")
    async def read(request: Request) -> JSONResponse:
        outside = _outside(request)
        if outside is not None:
            return outside
        content = await _served(request.app.state, record_answer)
        return JSONResponse(content, headers=_HEADERS)

    @router.get("/all-hours-paper-record/signals")
    async def signals(request: Request, month: str = "") -> JSONResponse:
        outside = _outside(request)
        if outside is not None:
            return outside
        if not _MONTH.fullmatch(month):
            return _said(422, "MONTH_INVALID", "A month is written like 2027-03.")
        content = await _served(request.app.state, month_answer, month)
        return JSONResponse(content, headers=_HEADERS)

    return router


# ---- the check at the other hours --------------------------------------------------------------------


class NightWatch:
    """Keeps the list of protected trades new while this record runs: at the hours at
    which the Paper record page's own check stands still, the second one goes on."""

    def __init__(
        self,
        night: Any,
        folder: Callable[[], Path | None] = root,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.night, self.folder = night, folder
        self.clock, self.sleep = clock, sleep

    async def step(self) -> bool:
        """True: a check was asked for."""
        now, folder = self.clock(), self.folder()
        if folder is None or desk.wanted_cut(now) == desk.wanted_all_hours(now):
            return False
        if not await asyncio.to_thread((folder / START).is_file):
            return False
        await self.night.step()
        return True

    async def run_forever(self) -> None:
        while True:
            try:
                await self.step()
            except Exception:  # noqa: BLE001 - logged; the API keeps running
                LOGGER.exception("all_hours_night_check_failed")
            await self.sleep(WATCH_SECONDS)


def attach_all_hours(app: Any) -> None:
    """Sets ``app.state.night_signal_checker`` and ``app.state.night_watch``. The phone's
    messages use the same second check."""
    page = app.state.hand_signal_checker
    app.state.night_signal_checker = app.state.night_watch = None
    if page is not None:
        night = HandSignalChecker(
            page.root, page.refreshed, timetable=desk.wanted_all_hours
        )
        app.state.night_signal_checker = night
        app.state.night_watch = NightWatch(night)
