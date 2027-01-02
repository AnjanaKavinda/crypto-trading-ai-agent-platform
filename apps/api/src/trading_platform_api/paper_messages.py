"""Telegram messages for the paper lists, all 24 hours (#516).

The owner's yes covers the lists named in ``TELEGRAM_SIGNAL_LISTS``: ``paper`` (T1, R2
and T3 of ``hand-paper-record-v1``), ``vt-ema`` and ``gold``. Empty: nothing of this
runs and the other messages stay as they are.

- **The records are only read.** In the owner's hours the messages use the Paper record
  page's own hourly check; at other hours a second one of the same kind runs, in a
  process of its own. A failed or slow message stops and delays no check, record or
  answer: this service has its own task and swallows every error.
- **One name a message**: list, rule, coin, side, close and stage. It is written into
  ``notification_dispatches`` before it is sent, so it is never sent twice. The line
  holds when the signal was found (``detail``) and saved (``occurred_at``), the line
  ``SENT`` when Telegram accepted it. Accepted is not the same as seen by the owner.
  The close, and with it the planned entry, stand in the name.
- **The switch-on is a saved mark** in the same table (``mark:<list>:on:<time>``), and
  so is each later switch-off and switch-on. Only signals after the last switch-on are
  sent. The first mark of ``paper`` divides the owner's notes (``hand_paper_marks``).
- **Late stays late.** ``NEW`` is sent only before the planned entry. A signal found
  later, or whose first message failed or came after the entry, says so in the next one.
- ``all-hours`` adds ``all-hours-paper-record-v1`` to the messages of ``paper``: one
  message a signal for both records (``all_hours_messages``).
- **Levels** (``telegram_levels``). Signals outside the owner's hours, and late ones that
  were not taken, are not sent alone: they stand in the evening summary, with what the
  practice signals and the alerts hold back (``Notifier.hold``). Each summary carries all
  that was held since the last one that Telegram confirmed. Without an evening summary
  nothing is held back.
- What may not be shown while a paper trade waits for the owner's note: ``paper_texts``.

No order path, no size advice, nothing is ever read from the phone.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any

from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import paper_looks as looks
from trading_platform_api import paper_texts as texts
from trading_platform_api import vt_paper_record_api as vt_api
from trading_platform_api.all_hours_messages import AllHours
from trading_platform_api.all_hours_texts import joined
from trading_platform_api.gold_freshness import GOLD_FIELDS
from trading_platform_api.hand_signal_check import LATE, only_waits
from trading_platform_api.notifications import (
    ALERT_KEY,
    EARNED_STAGES,
    EVENING,
    GOLD,
    MARK,
    PRACTICE_PAUSE_SECONDS,
    Notifier,
)
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import hand_record_desk as desk

LOGGER = logging.getLogger(__name__)

LISTS_ENV = "TELEGRAM_SIGNAL_LISTS"
NOT_TAKEN_ENV = "TELEGRAM_NOT_TAKEN"
QUIET_ENV = "TELEGRAM_QUIET_HOURS_UTC"
EVENING_ENV = "TELEGRAM_EVENING_SUMMARY_UTC"
PAPER, VT, GOLD_LIST, ALL_HOURS = "paper", "vt-ema", "gold", "all-hours"
LISTS = (PAPER, VT, GOLD_LIST, ALL_HOURS)
STEP_SECONDS = 15.0
RETRY = timedelta(minutes=1)
RECORD_EVERY = timedelta(minutes=10)
SOON = timedelta(minutes=15)  # after a close; later the first look is late
GRACE = timedelta(hours=1)
LOOK_BACK = timedelta(days=8)  # for corrections
ENDED_BACK = timedelta(days=30)
KNOWN_SOON = timedelta(minutes=45)  # after the entry; later its message is late
TOGETHER = 3  # this many late signals that were not taken come as one message
NO_CHECK = "The check of this half hour is not there yet."
LONG_AGO = timedelta(days=31)  # how far an evening summary looks back
_TIME = r"([01][0-9]|2[0-3]):([0-5][0-9])"


# ---- the settings ------------------------------------------------------------------------


@dataclass(frozen=True)
class Choices:
    lists: tuple[str, ...] = ()
    not_taken: str = "each"
    quiet: tuple[time, time] | None = None
    evening: time | None = None
    problems: tuple[str, ...] = ()

    @property
    def how(self) -> str:
        """Where a signal goes that was not taken and not told before: "off" nowhere,
        "evening" into the summary, "each" alone, because there is no summary."""
        if self.not_taken == "off":
            return "off"
        return "each" if self.evening is None else "evening"

    def is_quiet(self, now: datetime) -> bool:
        if self.quiet is None:
            return False
        start, end = self.quiet
        at = now.astimezone(UTC).time()
        return start <= at < end if start < end else at >= start or at < end


def choices(env: Mapping[str, str]) -> Choices:
    """What cannot be read turns only its own part off, and the status says so."""
    problems = []
    named = [one.strip() for one in env.get(LISTS_ENV, "").split(",") if one.strip()]
    if set(named) - set(LISTS):
        problems.append("SIGNAL_LIST_UNKNOWN")
    if ALL_HOURS in named and PAPER not in named:  # they share their messages
        problems.append("ALL_HOURS_NEEDS_PAPER")
        named = [one for one in named if one != ALL_HOURS]
    not_taken = env.get(NOT_TAKEN_ENV, "").strip() or "each"
    if not_taken not in ("each", "evening", "off"):
        problems.append("NOT_TAKEN_INVALID")
        not_taken = "off"
    quiet = evening = None
    text = env.get(QUIET_ENV, "").strip()
    found = re.fullmatch(f"{_TIME}-{_TIME}", text)
    if found is not None:
        a, b, c, d = map(int, found.groups())
        quiet = (time(a, b), time(c, d))
    if text and (quiet is None or quiet[0] == quiet[1]):
        problems.append("QUIET_HOURS_INVALID")
        quiet = None
    text = env.get(EVENING_ENV, "").strip()
    found = re.fullmatch(_TIME, text)
    if found is not None:
        evening = time(int(found[1]), int(found[2]))
    elif text:
        problems.append("EVENING_SUMMARY_TIME_INVALID")
    if not_taken == "evening" and evening is None:
        problems.append("NOT_TAKEN_NEEDS_AN_EVENING_SUMMARY")
        not_taken = "each"  # nothing is dropped silently
    return Choices(
        tuple(one for one in LISTS if one in named),
        not_taken,
        quiet,
        evening,
        tuple(problems),
    )


# ---- switched on and off -------------------------------------------------------------------


def last_marks(
    marks: Sequence[tuple[str, datetime]],
) -> dict[str, tuple[str, datetime]]:
    """By list: its last mark, "on" or "off", and when."""
    found = {}
    for key, at in marks:
        _, name, state, _ = key.split(":", 3)
        found[name] = (state, at)
    return found


async def keep_marks(
    store: Any, lists: Sequence[str], now: datetime
) -> dict[str, datetime]:
    """Write what changed since the last start; by list, since when it is on."""
    last = last_marks(await store.marks())
    on = {}
    for name in LISTS:
        state, at = last.get(name, ("off", now))
        wanted = "on" if name in lists else "off"
        if state != wanted:
            at = now
            key = f"{MARK}{name}:{wanted}:{_iso(now)}"
            await store.claim(key, "CLAIMED", f"Messages {name}: {wanted}", now)
        if wanted == "on":
            on[name] = at
    return on


async def first_switch_on(store: Any) -> datetime | None:
    """When the paper record's messages were switched on for the first time."""
    wanted = f"{MARK}{PAPER}:on:"
    return next((at for key, at in await store.marks() if key.startswith(wanted)), None)


class ListMarks:
    """At the start of the API, also when notifications as a whole are off."""

    def __init__(
        self,
        store: Any,
        lists: Sequence[str],
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.store, self.lists = store, tuple(lists)
        self.clock, self.sleep = clock, sleep
        self.on: dict[str, datetime] = {}
        self.ready = asyncio.Event()

    async def run_forever(self) -> None:
        """Until it is written; then there is nothing left to do."""
        while not self.ready.is_set():
            try:
                self.on = await keep_marks(self.store, self.lists, self.clock())
            except Exception:  # noqa: BLE001 - retried; the API keeps running
                LOGGER.exception("paper_messages_mark_failed")
                await self.sleep(RETRY.total_seconds())
            else:
                self.ready.set()


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- the service -----------------------------------------------------------------------------


class PaperMessages:
    def __init__(
        self,
        notifier: Notifier,
        chosen: Choices,
        marks: ListMarks,
        *,
        page: Any = None,
        night: Any = None,
        practice: Any = None,
        root: Path | None = None,
        refreshed: Path | None = None,
    ) -> None:
        """``page``: the Paper record page's hourly check, only read here. ``night``: one
        of the same kind for the other hours. ``practice``: the practice signals."""
        self.notifier, self.chosen, self.marks = notifier, chosen, marks
        self.page, self.night, self.practice = page, night, practice
        self.root, self.refreshed = root, refreshed
        notifier.holds = chosen.evening is not None
        self.clock, self.sleep = notifier.clock, notifier.sleep
        self.dispatch = notifier.dispatch
        self.problems: dict[str, str] = {}
        self.retry: dict[str, datetime] = {}
        self.seen: Any = None  # the check whose signals have all been told
        self.looked: dict[str, datetime] = {}  # by list, the last close looked at
        self.record_key: Any = None
        self.record_at = self.gold_at = datetime.min.replace(tzinfo=UTC)
        self.record_seen: tuple[Any, datetime] | None = None  # new files, since when
        self.evening_done: str | None = None
        self.all_hours = AllHours(self)
        self.first_found: dict[str, datetime] = {}  # of answers that wait for the other

    # -- the loop -----------------------------------------------------------------------

    async def run_forever(self) -> None:
        await self.marks.ready.wait()
        await self.notifier._recovered.wait()
        while True:
            await self.step()
            await self.sleep(STEP_SECONDS)

    async def step(self) -> None:
        """Each part by itself: one that fails is tried again and stops no other."""
        parts: list[tuple[str, Callable[[], Awaitable[None]]]] = []
        if {PAPER, VT} & set(self.chosen.lists):
            parts.append((PAPER, self._paper))
        if ALL_HOURS in self.chosen.lists:
            parts.append((ALL_HOURS, self._own_of_all_hours))
        if VT in self.chosen.lists:
            parts.append((VT, self._vt))
            parts.append(("vt-ema-record", self._vt_record))
        if GOLD_LIST in self.chosen.lists:
            parts.append((GOLD_LIST, self._gold))
            parts.append(("gold-record", self._gold_record))
        if self.chosen.evening is not None:
            parts.append(("evening", self._evening))
        for name, part in parts:
            now = self.clock()
            if now < self.retry.get(name, now):
                continue
            try:
                await part()
            except asyncio.CancelledError:
                raise
            except looks.NotChecked as exc:  # its own words, no path in them
                self._later(name, str(exc), now)
            except Exception as exc:  # noqa: BLE001 - never leaves this service
                self._later(name, type(exc).__name__, now)
                LOGGER.exception("paper_messages_failed %s", name)
            else:
                self.problems.pop(name, None)
                self.retry.pop(name, None)

    def _later(self, name: str, problem: str, now: datetime) -> None:
        self.problems[name], self.retry[name] = problem, now + RETRY

    async def _send(
        self,
        key: str,
        text: str,
        found: datetime,
        late: tuple[datetime, str] | None = None,
        covers: Sequence[str] = (),
    ) -> None:
        await self.notifier._deliver(
            key, text, detail=f"found {_iso(found)}", late=late, covers=covers
        )
        await self.sleep(PRACTICE_PAUSE_SECONDS)

    # -- what is known now ----------------------------------------------------------------

    async def _check(self) -> Any:
        """The check for this half hour, or None while it is not there yet."""
        now = self.clock()
        wanted = desk.wanted_all_hours(now)
        if self.page is None or self.night is None:
            raise looks.NotChecked("The paper record's signal check is not running.")
        if desk.wanted_cut(now) == wanted:
            source = self.page
        else:
            source = self.night
            await self.night.step()
        if source.checked is None or source.checked < wanted:
            problem = source.problem
            if now - datetime.fromtimestamp(wanted / 1000, UTC) >= LATE:
                self.problems["check"] = problem or NO_CHECK
            elif problem is not None and not only_waits(problem):
                self.problems["check"] = problem
            return None
        self.problems.pop("check", None)
        return source

    def _last(self) -> Mapping[str, Any] | None:
        """The newer of the two checks."""
        found = [
            one.last
            for one in (self.page, self.night)
            if one is not None and one.last is not None
        ]
        return max(found, key=lambda one: rec._parse(one["candles_to"]), default=None)

    def _last_to(self, moment: datetime, wait_until: datetime) -> Any:
        """The last check if it reaches ``moment``, the newest price of a message. Else
        an open trade can be missing in it: first wait for it, then None (not known)."""
        last = self._last()
        if last is not None and texts.parse(last["candles_to"]) >= moment:
            return last
        if self.clock() < wait_until:
            raise looks.NotChecked(
                "It waits for the paper record's check, to hide what waits for a note."
            )
        return None

    async def _hidden(self, last: Mapping[str, Any] | None) -> _Hidden:
        place = notes.folder()
        held: set[str] | None = None
        if place is not None and place.is_dir():
            try:
                held = set(await asyncio.to_thread(notes.read_marks, place))
            except notes.MarksUnreadable:
                held = None
        return _Hidden(last, held)

    async def _others(
        self, last: Mapping[str, Any] | None
    ) -> Callable[[str, str], list[str] | None]:
        """Names of the other open signals in a coin; no price and no result."""
        found: list[tuple[str, str, str]] = []
        known = last is not None
        if last is not None:
            still = set(last["open"])
            rows = {one["signal_id"]: one for one in last["trades"]}
            rows |= {
                one["signal_id"]: one
                for one in last["signals"]
                if one["state"] == "WAITING_FOR_ENTRY" and one["about"] is not None
            }
            for name, one in rows.items():
                if name in still or one.get("state") == "WAITING_FOR_ENTRY":
                    found.append((one["coin"], name, f"paper {texts.name(one)}"))
        if self.practice is not None:
            try:
                for stored in await self.practice.unfinished():
                    said = stored.document
                    side = {"LONG": "BUY", "SHORT": "SELL"}.get(said["side"], "")
                    line = f"practice {side} {said['setup']} {said['timeframe']}"
                    found.append((said["coin"], said["signal_id"], line))
            except Exception:  # noqa: BLE001 - said in the message
                LOGGER.exception("paper_messages_practice_not_read")
                known = False

        def of(coin: str, own: str) -> list[str] | None:
            if not known:
                return None
            return sorted(line for c, name, line in found if c == coin and name != own)

        return of

    # -- the paper record -------------------------------------------------------------------

    async def _paper(self) -> None:
        source = await self._check()
        if source is None or source.last is self.seen:
            return
        last, found = source.last, source.checked_at or self.clock()
        if ALL_HOURS in self.chosen.lists:
            await self.all_hours.refresh()  # with this check's protected trades
        waits = False
        if PAPER in self.chosen.lists:
            waits = await self._tell(last, found, self.marks.on[PAPER])
            await self._correct(last)
        if not waits:
            self.seen = last

    async def _own_of_all_hours(self) -> None:
        await self.all_hours.refresh()
        await self.all_hours.send_own()

    async def _tell(
        self, last: Mapping[str, Any], checked_at: datetime, since: datetime
    ) -> bool:
        """True: a message still waits for the 24-hour record's half."""
        found, both, waits = checked_at, self.all_hours, False
        hidden, others = await self._hidden(last), await self._others(last)
        ended, pages = last["results"], last.get("pages") or {}
        count = len(ended)
        rows = {one["signal_id"]: one for one in last["trades"]}
        signals = [
            one
            for one in last["signals"]
            if texts.parse(one["signal_at"]) >= since and one["state"] != "ENDED"
        ]
        over = [
            (rows[name], end)
            for name, end in ended.items()
            if name in rows
            and texts.parse(rows[name]["signal_at"]) >= since
            and texts.parse(end["exit_at"]) >= found - ENDED_BACK
        ]
        names = [one["signal_id"] for one in signals]
        names += [one["signal_id"] for one, _ in over]
        stages = ("NEW", "ENTERED", "NOT_TAKEN", "ENDED", "ANSWER24")
        done = await self.dispatch.times(
            [_key(name, stage) for name in names for stage in stages]
        )
        for name in [name for name in self.problems if name.startswith("signal ")]:
            del self.problems[name]
        late_ones: list[tuple[list[str], str, str]] = []
        for one in sorted(signals, key=lambda one: one["signal_at"]):
            name = one["signal_id"]
            stage = {"WAITING_FOR_ENTRY": "NEW"}.get(one["state"], one["state"])
            key, first = _key(name, stage), done.get(_key(name, "NEW"))
            if key in done:
                continue
            how = "each" if first is not None else self.chosen.how
            found, shared, half = checked_at, both.shares(name), None
            if shared and stage != "NEW":
                found = self.first_found.setdefault(key, checked_at)
                half = both.answer(name, one if stage == "ENTERED" else None)
                if half is None:
                    waits = True
                    continue
                if not half.taken_nowhere:  # taken there, or not to be seen
                    how = "each"
            if stage == "NOT_TAKEN" and how == "off":
                continue
            if stage == "NEW" and not self._still_new(one):
                continue
            trouble = _first_trouble(one, first, found)

            def words(
                one: Mapping[str, Any] = one,
                name: str = name,
                stage: str = stage,
                found: datetime = found,
                shared: bool = shared,
                half: Any = half,
                told: bool = first is not None,
                trouble: str | None = trouble,
            ) -> list[str]:
                more: dict[str, Any] = {
                    "found": found,
                    "hide": hidden.after(name),
                    "others": others(one["coin"], name),
                }
                page = pages[name]
                if stage == "NOT_TAKEN":
                    more |= {"first": trouble, "told": told}
                    if shared:
                        more |= {"title": "ANSWER", "record": "The Paper record"}
                    text = texts.not_taken_text(one, page, **more)
                    if half is not None:
                        text = joined(text, half.first, half.lines)
                    return [text, texts.not_taken_line(one)]
                more |= {"count": count, "note": hidden.noted(name)}
                if stage == "ENTERED":
                    more["unread"] = hidden.held is None
                    if shared:
                        more["record"] = "The Paper record"
                    text = texts.entered_text(one, page, first=trouble, **more)
                    return [
                        text if half is None else joined(text, half.first, half.lines)
                    ]
                both_new = [
                    texts.new_text(one, page, late=late, old=not shared, **more)
                    for late in (False, True)
                ]
                if shared:
                    both_new = [joined(text, "", both.new(name)) for text in both_new]
                return both_new

            said = self._words(name, words)
            if said is None:
                continue
            if stage == "NEW":
                late = (texts.parse(one["entry_at"]), said[1])
                await self._send(key, said[0], found, late=late)
                continue
            covers = [] if half is None else half.covers
            seen = half is None or half.taken_nowhere
            if stage == "ENTERED":
                await self._send(key, said[0], found, covers=covers)
            elif how == "evening":
                await self._hold(key, said[1], found, covers)
            elif first is None and trouble is not None and seen:
                late_ones.append(([key, *covers], said[0], said[1]))
            else:
                await self._send(key, said[0], found, covers=covers)
            self.first_found.pop(key, None)
        found = checked_at
        if len(late_ones) < TOGETHER:
            for (key, *covers), text, _ in late_ones:
                await self._send(key, text, found, covers=covers)
        else:
            keys = [key for names, _, _ in late_ones for key in names]
            digest = hashlib.sha256("\n".join(sorted(keys)).encode()).hexdigest()
            text = texts.not_taken_together([line for _, _, line in late_ones], found)
            await self._send(f"{PAPER}-late:{digest}", text, found, covers=keys)
        # Not by the time of the end: the place of one that is held back would tell it.
        for one, end in sorted(
            over, key=lambda pair: (pair[0]["signal_at"], pair[0]["signal_id"])
        ):
            name = one["signal_id"]
            if _key(name, "ENDED") in done:
                continue
            firsts = [done.get(_key(name, s)) or {} for s in ("ENTERED", "ANSWER24")]
            other = None
            if both.shares(name):
                hide = hidden.open_in(one["coin"]) is not None
                other = both.end(name, texts.parse(end["exit_at"]), hide)
                if other is None:
                    waits = True
                    continue

            def closing(
                one: Mapping[str, Any] = one,
                end: Mapping[str, Any] = end,
                other: Any = other,
                told: bool = any(map(_accepted, firsts)),
            ) -> list[str]:
                none = "No message on its entry reached Telegram before"
                text = texts.ended_text(
                    one,
                    end,
                    found=found,
                    first=None if told else none,
                    hide=hidden.open_in(one["coin"]),
                    count=count,
                )
                return [
                    text if other is None else joined(text, other.first, other.lines)
                ]

            said = self._words(name, closing)
            if said is not None:
                covers = [] if other is None else other.covers
                await self._send(_key(name, "ENDED"), said[0], found, covers=covers)
        return waits

    def _words(self, name: str, make: Callable[[], list[str]]) -> list[str] | None:
        """A signal whose message cannot be made costs only its own message; the next
        check tries it again."""
        try:
            return make()
        except Exception as exc:  # noqa: BLE001 - said in the status
            self.problems[f"signal {name}"] = type(exc).__name__
            LOGGER.exception("paper_messages_signal_failed %s", name)
            return None

    def _still_new(self, one: Mapping[str, Any]) -> bool:
        """After the planned entry the next check says what became of it."""
        if self.clock() >= texts.parse(one["entry_at"]):
            return False
        return one["about"] is not None or self.chosen.not_taken != "off"

    async def _hold(
        self, key: str, line: str, found: datetime, covers: Sequence[str] = ()
    ) -> None:
        """Written down for the evening message, not sent."""
        await self.notifier.hold(
            key, line, covers=covers, detail=f"found {_iso(found)}"
        )

    async def _correct(self, last: Mapping[str, Any]) -> None:
        """An end that was told, against the days that the daily record covers now."""
        if last["ended"]:
            return
        now, covered = self.clock(), texts.parse(last["since"])
        told = {
            key.removeprefix(f"{PAPER}:").removesuffix(":ENDED"): events
            for key, events in (await self.dispatch.since(now - LOOK_BACK)).items()
            if key.startswith(f"{PAPER}:") and key.endswith(":ENDED")
        }
        if not told:
            return
        done = await self.dispatch.times(
            [_key(name, stage) for name in told for stage in ("ENDED", "CORRECTION")]
        )
        hidden = await self._hidden(last)
        rows = {one["signal_id"]: one for one in last["trades"]}
        for name, events in told.items():
            text, end = events.get("CLAIMED") or "", last["results"].get(name)
            if texts.RESULT not in text or _key(name, "CORRECTION") in done:
                continue  # it showed no result, so there is nothing to correct
            line = None if end is None else texts.result_line(end)
            if end is not None:
                counts = texts.parse(end["exit_at"]) < covered
            else:
                counts = done[_key(name, "ENDED")]["CLAIMED"] < covered
            if not counts or (line is not None and line in text):
                continue
            hide = hidden.open_in(name.split(":", 2)[1])
            said = texts.correction_text(name, rows.get(name), line, hide)
            await self._send(_key(name, "CORRECTION"), said, now)

    # -- VT-EMA and gold --------------------------------------------------------------------

    def _files(self) -> tuple[Path, Path]:
        if self.root is None or self.refreshed is None:
            raise looks.NotChecked("The candles are not configured.")
        return self.root, self.refreshed

    async def _vt(self) -> None:
        now = self.clock()
        close, since = looks.last_close(now), self.marks.on[VT]
        if self.looked.get(VT) == close:
            return
        root, refreshed = self._files()
        found = await asyncio.to_thread(looks.vt_looks, root, refreshed, now, since)
        last = self._last_to(close, close + GRACE) if found else None
        hidden, others = await self._hidden(last), await self._others(last)
        for one in found:
            name = f"{VT}:{one.coin}:{one.side}:{_iso(one.close)}"
            seen_at = self.clock()
            text, late = (
                texts.vt_new_text(
                    one.coin,
                    one.side,
                    one.close,
                    one.page,
                    found=seen_at,
                    late=late or seen_at - one.close > SOON,
                    hide=hidden.open_in(one.coin),
                    others=others(one.coin, name),
                )
                for late in (False, True)
            )
            if not await self.dispatch.known([f"{name}:NEW", f"{name}:ENTERED"]):
                until = (one.close + SOON, late)
                await self._send(f"{name}:NEW", text, seen_at, late=until)
        self.looked[VT] = close

    async def _vt_record(self) -> None:
        """What the daily record itself says, once its files are new."""
        now, since = self.clock(), self.marks.on[VT]
        if now < self.record_at:
            return
        folder = vt_api._root()
        if folder is None:
            raise looks.NotChecked("The VT-EMA record's folder is not configured.")
        key = await asyncio.to_thread(vt_api._files_key, folder)
        if key == self.record_key:
            self.record_at = now + RECORD_EVERY
            return
        answer = await asyncio.to_thread(vt_api.record_answer, now)
        covered = answer.get("computed_through")
        if covered is None:
            self.record_key = key
            return
        through = texts.parse(covered)
        if self.record_seen is None or self.record_seen[0] != key:
            self.record_seen = (key, now)
        last = self._last_to(through, self.record_seen[1] + GRACE)
        hidden = await self._hidden(last)
        kept: set[str] = set()
        for coin in answer["coins"]:
            symbol = coin["symbol"]
            hide, held = hidden.open_in(symbol), coin["at_last_daily_close"]
            if held["position"] != "flat" and held["entry_date"]:
                name = f"{VT}:{symbol}:{held['position']}:{held['entry_date']}"
                kept.add(name)
                if texts.parse(held["entry_date"]) >= since:
                    text = texts.vt_entered_text(symbol, held["position"], held, hide)
                    await self._once(f"{name}:ENTERED", text, now)
            for row in coin["page"]["finished_positions"] or []:
                name = f"{VT}:{symbol}:{row['side']}:{row['opened_at']}"
                kept.add(name)
                if texts.parse(row["opened_at"]) >= since:
                    text = texts.vt_ended_text(symbol, row, hide)
                    await self._once(f"{name}:ENDED", text, now)
        for told in await self.dispatch.since(now - LOOK_BACK):
            name = told.removesuffix(":NEW")
            if not told.startswith(f"{VT}:") or name == told or name in kept:
                continue
            _, symbol, side, close = name.split(":", 3)
            if texts.parse(close) < through and answer["status"] != "DATA_MISSING":
                what = f"{texts.SIDES[side]} {symbol}, VT-EMA daily trend"
                text = texts.look_correction_text(what, texts.parse(close))
                await self._once(f"{name}:CORRECTION", text, now)
        self.record_key = key

    async def _once(self, key: str, text: str, found: datetime) -> None:
        if not await self.dispatch.known([key]):
            await self._send(key, text, found)

    async def _gold(self) -> None:
        now = self.clock()
        close, since = looks.last_close(now), self.marks.on[GOLD_LIST]
        if self.looked.get(GOLD_LIST) == close:
            return
        root, refreshed = self._files()
        stored = await self.notifier.signals.recent_matching(1000, GOLD_FIELDS)
        # The rule's stage as the last daily check stored it.
        stage = stored[0].validation_stage if stored else None
        if stage in EARNED_STAGES:
            found = await asyncio.to_thread(
                looks.gold_looks, root, refreshed, now, since, stage
            )
            known = {one.candle_close_time for one in stored}
            for one in found:
                if one.close in known:
                    continue  # the daily check has it: its own message says it
                seen_at = self.clock()
                text, late = (
                    texts.gold_new_text(
                        one.side,
                        one.close,
                        one.page["price"],
                        one.page,
                        found=seen_at,
                        late=late or seen_at - one.close > SOON,
                    )
                    for late in (False, True)
                )
                key = f"{GOLD}{one.coin}:{one.side}:{_iso(one.close)}:NEW"
                if not await self.dispatch.known([key]):
                    until = (one.close + SOON, late)
                    await self._send(key, text, seen_at, late=until)
        self.looked[GOLD_LIST] = close

    async def _gold_record(self) -> None:
        """What the daily check stored for a close that a first look has told."""
        now = self.clock()
        if now < self.gold_at:
            return
        told_now = await self.dispatch.since(now - LOOK_BACK)
        names = [
            key.removesuffix(":NEW")
            for key in told_now
            if key.startswith(GOLD) and key.endswith(":NEW")
        ]
        stored = (
            await self.notifier.signals.recent_matching(1000, GOLD_FIELDS)
            if names
            else []
        )
        by_close = {_iso(one.candle_close_time): one.side for one in stored}
        for name in names:
            _, coin, side, at = name.split(":", 3)
            if by_close.get(at, side) != side:
                text = texts.look_correction_text(
                    f"{side} {coin}, S4 gold", texts.parse(at)
                )
                await self._once(f"{name}:CORRECTION", text, now)
        self.gold_at = now + RECORD_EVERY

    # -- the evening ---------------------------------------------------------------------------

    async def _evening(self) -> None:
        assert self.chosen.evening is not None
        now = self.clock()
        due = datetime.combine(now.date(), self.chosen.evening, UTC)
        if now < due:
            return
        day = due.date().isoformat()
        if self.evening_done == day:
            return
        if now < due + LATE and {PAPER, VT} & set(self.chosen.lists):
            # Its own half hour has just closed: the check of it comes in some minutes.
            wanted = desk.wanted_all_hours(due)
            checks = [one.checked for one in (self.page, self.night) if one is not None]
            if checks and not any(at is not None and at >= wanted for at in checks):
                return
        async with self.notifier.holding:  # nothing is held back while this looks
            now = self.clock()
            rows = await self.dispatch.since(now - LONG_AGO)
            if EVENING + day in rows:  # sent before a restart
                self.evening_done = day
                return
            if now >= due + GRACE and not any(key.startswith(EVENING) for key in rows):
                self.evening_done = day  # the first switch-on came after that time
                return
            times = await self._times(
                [
                    key
                    for key, events in rows.items()
                    if key.startswith(EVENING) or _is_held(events)
                ]
            )
            last = _last_evening(rows, times)
        held: dict[str, list[tuple[datetime, str]]] = {
            HELD_PAPER: [],
            HELD_PRACTICE: [],
        }
        for key, events in rows.items():
            if _is_held(events):
                at = times[key]["CLAIMED"]
                if at <= now and (last is None or at > last):
                    name = _held_as(key)
                    held.setdefault(name, []).append((at, str(events["CLAIMED"])))
        day_ago = due - timedelta(days=1)
        since = last if last is not None and last < day_ago else None
        # The 24-hour record has no messages apart from the paper record's.
        counts = {name: [0, 0] for name in self.chosen.lists if name != ALL_HOURS}
        for key, events in (await self.dispatch.since(since or day_ago)).items():
            name = key.split(":", 1)[0].removesuffix("-late")
            if name in counts:
                counts[name][0] += bool({"SENT", "REPEAT_SENT"} & events.keys())
                counts[name][1] += bool({"FAILED", "REPEAT_FAILED"} & events.keys())
        titles = {}
        if ALL_HOURS in self.chosen.lists:
            titles[PAPER] = "paper, with the 24-hour record"
        if self.chosen.not_taken == "off" and not held[HELD_PAPER]:
            del held[HELD_PAPER]
        if self.notifier.practice is None and not held[HELD_PRACTICE]:
            del held[HELD_PRACTICE]
        checked = self._last()
        said = texts.evening_texts(
            due,
            now if now >= due + GRACE else None,
            since,
            {titles.get(name, name): (n[0], n[1]) for name, n in counts.items()},
            None if checked is None else checked["candles_to"],
            [*self.notifier.troubles(), *sorted(self.problems)],
            [
                (name, [line for _, line in sorted(lines, reverse=True)])
                for name, lines in held.items()
            ],
        )
        for n, text in enumerate(said, 1):
            key = f"{EVENING}{day}" + (f":{n}" if n > 1 else "")
            await self.notifier._deliver(key, text, at=now)
            await self.sleep(PRACTICE_PAUSE_SECONDS)
        self.evening_done = day

    async def _times(self, keys: Sequence[str]) -> dict[str, dict[str, datetime]]:
        found: dict[str, dict[str, datetime]] = {}
        for at in range(0, len(keys), ASK):
            found |= await self.dispatch.times(keys[at : at + ASK])
        return found

    # -- for the status ------------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        quiet, evening = self.chosen.quiet, self.chosen.evening
        return {
            "lists": {
                name: {
                    "enabled": name in self.chosen.lists,
                    "on_since": _iso(self.marks.on[name])
                    if name in self.marks.on
                    else None,
                }
                for name in LISTS
            },
            "not_taken": self.chosen.not_taken,
            "quiet_hours_utc": quiet
            and f"{quiet[0].strftime('%H:%M')}-{quiet[1].strftime('%H:%M')}",
            "evening_summary_utc": evening and evening.strftime("%H:%M"),
            "settings_not_read": list(self.chosen.problems),
            "problems": dict(self.problems),
        }


def _key(name: str, stage: str) -> str:
    return f"{PAPER}:{name}:{stage}"


HELD_PAPER = "Signals the paper record did not take"
HELD_PRACTICE = "Practice signals, what happened"
HELD_SYSTEM = "Working again"
ASK = 5000  # names in one question to the database


def _is_held(events: Mapping[str, str | None]) -> bool:
    return (events.get("CLAIMED") or "").startswith("- ")


def _held_as(key: str) -> str:
    if key.startswith(ALERT_KEY):
        return HELD_SYSTEM
    return HELD_PRACTICE if key.startswith("practice") else HELD_PAPER


def _last_evening(
    rows: Mapping[str, Mapping[str, str | None]],
    times: Mapping[str, Mapping[str, datetime]],
) -> datetime | None:
    """Up to when the last summary looked that Telegram confirmed, with all its parts."""
    found = []
    for key, events in rows.items():
        if not key.startswith(EVENING) or key.count(":") > 1:
            continue
        text = events.get("CLAIMED") or ""
        _, _, more = text.partition(texts.GOES_ON)
        parts = 1 + (int(more.split("\n")[0]) if more else 0)
        names = [key, *(f"{key}:{n}" for n in range(2, parts + 1))]
        if all({"SENT", "REPEAT_SENT"} & rows.get(name, {}).keys() for name in names):
            found.append(times[key]["CLAIMED"])
    return max(found, default=None)


def _accepted(events: Mapping[str, datetime]) -> datetime | None:
    return events.get("SENT") or events.get("REPEAT_SENT")


def _first_trouble(
    one: Mapping[str, Any], first: Mapping[str, datetime] | None, found: datetime
) -> str | None:
    """Why the first message on this signal was no warning in time, or None."""
    close, entry = texts.parse(one["signal_at"]), texts.parse(one["entry_at"])
    if first is None:
        return texts.late_line(close, found) if found >= entry else None
    accepted = _accepted(first)
    if accepted is None:
        # After a send in doubt there is a REPEAT row: the first may have arrived.
        failed = "FAILED" in first
        return (
            "LATE: the first message could not be sent"
            if failed
            else "LATE: it is not known whether the first message reached Telegram"
        )
    if accepted >= entry:
        return (
            f"LATE: the first message reached Telegram only at {texts.clock(accepted)}, "
            "after the planned entry"
        )
    if found - entry > KNOWN_SOON:
        return f"LATE: found {texts.at(found)}, {texts.lasted(found - entry)} after the planned entry"
    return None


class _Hidden:
    """Which figures wait for the owner's note, from the newest check. ``noted``: the
    signals with a note; None: the notes cannot be read, so every open trade waits."""

    def __init__(self, last: Mapping[str, Any] | None, held: set[str] | None) -> None:
        self.known, self.held = last is not None, held
        self.waits: dict[str, list[datetime]] = {}
        for name in (last or {}).get("open") or []:
            if name not in (held or set()):
                _, coin, _, at = name.split(":", 3)
                self.waits.setdefault(coin, []).append(texts.parse(at))

    def noted(self, name: str) -> bool:
        return name in (self.held or set())

    def _why(self) -> str:
        return texts.AFTER_NOTE if self.held is not None else texts.NOTES_UNREADABLE

    def after(self, name: str) -> str | None:
        """For a signal that came later than an open trade in its coin."""
        _, coin, _, at = name.split(":", 3)
        if any(one < texts.parse(at) for one in self.waits.get(coin, [])):
            return self._why()
        return None

    def open_in(self, coin: str) -> str | None:
        """For an end, a correction or another list: any open trade in the coin."""
        if not self.known:
            return texts.NOT_KNOWN
        return self._why() if self.waits.get(coin) else None


def attach_paper_messages(app: Any, chosen: Choices) -> None:
    """Sets ``app.state.list_marks`` and ``app.state.paper_messages`` (None when off)."""
    state = app.state
    state.list_marks = state.paper_messages = None
    if state.dispatch_store is None:
        return
    notifier = state.notifier
    # With notifications off, a list that was on is off now, and that is written down.
    state.list_marks = ListMarks(
        state.dispatch_store, () if notifier is None else chosen.lists
    )
    if notifier is None or (
        not chosen.lists and chosen.evening is None and not chosen.problems
    ):
        return
    page, loop = state.hand_signal_checker, state.practice_loop
    state.paper_messages = notifier.papers = PaperMessages(
        notifier,
        chosen,
        state.list_marks,
        page=page,
        night=state.night_signal_checker,
        practice=None if loop is None else loop.store,
        root=None if page is None else page.root,
        refreshed=None if page is None else page.refreshed,
    )
