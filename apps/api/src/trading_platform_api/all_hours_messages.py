"""The 24-hour record's part of the paper messages (#516, list ``all-hours``).

Both records hear the same T1, R2 and T3 signals, so **a message belongs to the signal**:
NEW comes once, and an answer or an end that both records have at the same time stands in
one message. Each record's half has a name of its own, and a message that carries both
closes both names, so nothing is sent twice and nothing is lost if one record is late:

- the running record's halves keep their names (``ENTERED``, ``NOT_TAKEN``, ``ENDED``);
- this record's are ``ANSWER24``, ``FIXED24`` and ``END24:<exit time>``.

``paper_messages`` sends the running record's half and asks here for the other one
(``answer``, ``end``). It waits for it ``ANSWER_WAIT`` or ``END_WAIT``; what is still
missing is named and comes by itself later (``send_own``).

Everything comes from ``research/all_hours_shown.py``. A message that must be **held back**
is only remembered (``held:`` in the same table, no text), named nowhere, and counted
nowhere. Whether this waits, and what a line says, hangs on public facts alone: how far
each record has looked, and which coins are held back. An error is told by its type alone.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from trading_platform_api import all_hours_desk_api as desk24
from trading_platform_api import all_hours_texts as words
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import paper_looks as looks
from trading_platform_api import paper_texts as texts
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.all_hours_record import START, STATUS
from trading_platform_api.research.all_hours_shown import (
    AFTER,
    ANSWERED,
    CORRECTED,
    ENDED,
    NEW,
    Message,
)

LOGGER = logging.getLogger(__name__)
CANDLE = timedelta(minutes=15)
PAPER_FIRST = timedelta(minutes=5)  # before the entry it is not waited for any more
ANSWER_WAIT = timedelta(
    minutes=25
)  # after the planned entry: its candle and 10 minutes
END_WAIT = timedelta(minutes=75)  # after the exit: each record looks at least hourly
OLD = timedelta(hours=24)
HELD = "held:"
ASK = 5000  # names in one question to the database
PROBLEM = "24-hour record"


@dataclass(frozen=True)
class Look:
    """What the filter lets out now, by signal."""

    since: datetime
    until: datetime
    counted_to: datetime | None = None
    messages: tuple[Message, ...] = ()
    coins: frozenset[str] = frozenset()  # held back
    by_name: Mapping[str, tuple[Message, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class Half:
    """This record's part of a message of the running record."""

    first: str  # the head's first word
    lines: Sequence[str | None]
    covers: Sequence[str] = ()  # the names it closes
    taken_nowhere: bool = False  # every account can be seen, and none took it


def key(name: str, stage: str) -> str:
    return f"paper:{name}:{stage}"


def key24(one: Message) -> str:
    if one.stage == ENDED:
        return key(one.signal_id, f"END24:{one.ended_at}")
    stage = {NEW: "NEW", ANSWERED: "ANSWER24", CORRECTED: "FIXED24"}[one.stage]
    return key(one.signal_id, stage)


class AllHours:
    def __init__(self, papers: Any, folder: Callable[[], Path | None] = desk24.root):
        """``papers``: the ``PaperMessages`` it belongs to."""
        self.papers, self.folder = papers, folder
        self.look: Look | None = None  # None: this record has not started
        self.made: Any = None  # the view of ``look``
        self.over: set[str] = set()  # names there is nothing more to do for
        self.told: Any = None  # the view whose messages are all sent or remembered
        self.told_last: Any = None

    # ---- what is there -------------------------------------------------------------

    async def refresh(self) -> None:
        """A failed look tells nothing, and the other half goes on without it."""
        folder, now = self.folder(), self.papers.clock()
        problems = self.papers.problems
        try:
            if folder is None or not await asyncio.to_thread((folder / START).is_file):
                self.look = None
                return
            await asyncio.to_thread(self._read, folder, now)
        except Exception as exc:  # noqa: BLE001 - its type alone is told
            if self.look is not None:
                self.look = Look(self.look.since, self.look.until)
            self.made = None
            why = "its file cannot be read"
            if isinstance(exc, looks.NotChecked):
                why = str(exc)
            elif desk24.is_not_counted(exc):
                why = "it has not counted yet"
            LOGGER.warning("all_hours_messages_not_read %s", type(exc).__name__)
            problems[PROBLEM] = why
        else:
            problems.pop(PROBLEM, None)
            said = await asyncio.to_thread(desk24.program, folder, now)
            if said["stands_still"] or said["status"].startswith("REFUSED"):
                problems[PROBLEM] = "its program does not run"

    def _read(self, folder: Path, now: datetime) -> None:
        start = desk24._read(folder / START) or {}
        status = desk24._read(folder / STATUS) or {}
        since = texts.parse(start["start"])
        until = texts.parse(status.get("stopped_at") or start["end"])
        if self.look is None:
            self.look = Look(since, until)
        last = self.papers._last()
        if last is None:
            raise looks.NotChecked("it waits for the paper record's check")
        held = desk24.read_notes(notes.folder())
        view = desk24.view(folder, desk24.known_of(last, held))
        if view is self.made:
            return
        by_name: dict[str, list[Message]] = {}
        for one in view.messages():
            by_name.setdefault(one.signal_id, []).append(one)
        self.look = Look(
            since,
            until,
            texts.parse(rec._iso_ms(view.shown.counted.end)),
            tuple(view.messages()),
            frozenset(view.shown.since),
            {name: tuple(found) for name, found in by_name.items()},
        )
        self.made = view

    def shares(self, name: str) -> bool:
        """This signal is one of both records, from the switch-on of this list on."""
        look, on = self.look, self.papers.marks.on.get("all-hours")
        if look is None or on is None:
            return False
        at = texts.parse(name.split(":", 3)[3])
        return max(on, look.since) <= at < look.until

    def _of(self, name: str, stage: str) -> list[Message]:
        found = () if self.look is None else self.look.by_name.get(name, ())
        return [one for one in found if one.stage == stage and not one.held]

    # ---- the other half of the running record's message ---------------------------------

    def new(self, name: str) -> list[str]:
        try:
            return words.new_lines(name)
        except Exception as exc:  # noqa: BLE001 - its type alone is told
            LOGGER.warning("all_hours_message_failed %s", type(exc).__name__)
            return [words.NO_ANSWER]

    def answer(self, name: str, exact: Mapping[str, Any] | None) -> Half | None:
        """None: wait for it."""
        try:
            for one in self._of(name, ANSWERED):
                assert one.body is not None
                nowhere = words.taken_nowhere(one.body)
                lines = words.answer_lines(one.body, exact)
                # These lines say what counts now, so a correction is told with them.
                closed = [key24(x) for x in (one, *self._of(name, CORRECTED))]
                return Half(words.begins(one.body), lines, closed, nowhere)
        except Exception as exc:  # noqa: BLE001 - its type alone is told
            LOGGER.warning("all_hours_message_failed %s", type(exc).__name__)
        entry = texts.parse(name.split(":", 3)[3]) + CANDLE
        if self.papers.clock() < entry + ANSWER_WAIT:
            return None
        return Half("", [words.NO_ANSWER])

    def end(self, name: str, at: datetime, hide: bool) -> Half | None:
        """The same for an end of the running record at ``at``. ``hide``: that record
        shows no result now, so neither does this one; its half comes later by itself."""
        assert self.look is not None
        seen = self.look.counted_to is not None and self.look.counted_to >= at + CANDLE
        if not seen and self.papers.clock() < at + END_WAIT:
            return None
        if hide:
            return Half("", [words.AFTER_LINE])
        try:
            for one in self._of(name, ENDED):
                assert one.body is not None and one.ended_at is not None
                if texts.parse(one.ended_at) == at:
                    lines = words.end_lines(one.body)
                    return Half(words.begins(one.body), lines, [key24(one)])
        except Exception as exc:  # noqa: BLE001 - its type alone is told
            LOGGER.warning("all_hours_message_failed %s", type(exc).__name__)
            return Half("", [words.END_NOT_KNOWN])
        if not seen:
            return Half("", [words.END_NOT_KNOWN])
        if name.split(":", 2)[1] in self.look.coins:
            return Half("", [words.AFTER_LINE])
        return Half("", [words.NONE_ENDED])

    # ---- what the running record has no half for ------------------------------------------

    async def _done(self, names: Sequence[str]) -> dict[str, dict[str, datetime]]:
        found: dict[str, dict[str, datetime]] = {}
        for at in range(0, len(names), ASK):
            found |= await self.papers.dispatch.times(names[at : at + ASK])
        return found

    async def send_own(self) -> None:
        last = self.papers._last()
        if self.look is None or self.made is None or last is None:
            return
        if self.told is self.made and self.told_last is last:
            return
        mine = [
            one
            for one in self.look.messages
            if key24(one) not in self.over and self.shares(one.signal_id)
        ]
        asked = {key24(one) for one in mine} | {HELD + key24(one) for one in mine}
        # ANSWER24 also when it is over: a correction needs the time it was told.
        stages = ("NEW", "ENTERED", "NOT_TAKEN", "ENDED", "ANSWER24")
        for name in {one.signal_id for one in mine}:
            asked |= {key(name, stage) for stage in stages}
        done = await self._done(sorted(asked))
        hidden = await self.papers._hidden(last)
        old: list[Message] = []
        waits = False
        for one in mine:
            try:
                state = await self._one(one, done, last, hidden)
            except Exception as exc:  # noqa: BLE001 - its type alone is told
                LOGGER.warning("all_hours_message_failed %s", type(exc).__name__)
                self.papers.problems[PROBLEM] = "a message could not be sent"
                state = "WAITS"
            if state == "OLD":
                old.append(one)
            elif state == "OVER":
                self.over.add(key24(one))
            else:
                waits = True
        if old:
            keys = sorted(key24(one) for one in old)
            digest = hashlib.sha256("\n".join(keys).encode()).hexdigest()
            text = words.afterwards_text(len({one.signal_id for one in old}))
            await self.papers._send(
                f"paper-late:{digest}", text, self.papers.clock(), covers=keys
            )
        if not waits:
            self.told, self.told_last = self.made, last

    async def _one(
        self,
        one: Message,
        done: Mapping[str, Mapping[str, datetime]],
        last: Mapping[str, Any],
        hidden: Any,
    ) -> str:
        """``OVER``, ``WAITS``, or ``OLD``: it goes into the one message on all that was
        worked out more than a day too late."""
        now, name, own = self.papers.clock(), one.signal_id, key24(one)
        if own in done:
            return "OVER"
        coin = name.split(":", 2)[1]
        if one.held or (one.stage == ENDED and hidden.open_in(coin)):
            # Remembered, and told nowhere. The phone tells no end in a coin in which any
            # paper trade waits for a note, also one from before that trade.
            if HELD + own not in done:
                await self.papers.dispatch.record(HELD + own, "ABANDONED", now, "HELD")
            return "WAITS"
        assert one.body is not None
        entry = texts.parse(one.body["entry_at"])
        first = done.get(key(name, "NEW"))
        if one.stage == NEW:
            if now >= entry:
                return "OVER"
            return await self._new(one, entry, last, hidden)
        if one.stage == ANSWERED:
            if now < entry + ANSWER_WAIT:
                return "WAITS"
            if now - entry > OLD:
                return "OLD"
            return await self._answer(one, done, first is not None)
        if one.stage == CORRECTED:
            told = done.get(key(name, "ANSWER24")) or {}
            at = told.get("CLAIMED") or told.get("ABANDONED")
            if at is None and key(name, "ANSWER24") not in self.over:
                return "WAITS"  # its answer comes first, and is the counted one
            if at is None or rec._ms(at) >= one.at:
                return "OVER"
            text = words.corrected_text(one.body)
            await self.papers._send(own, text, now)
            return "OVER"
        assert one.ended_at is not None
        ended, remembered = texts.parse(one.ended_at), HELD + own in done
        if now < ended + END_WAIT and key(name, "ENDED") not in done:
            theirs = last["results"].get(name)
            if theirs is not None and texts.parse(theirs["exit_at"]) == ended:
                return "WAITS"  # the running record's message carries it
            if texts.parse(last["candles_to"]) < ended + CANDLE:
                return "WAITS"
        if now - ended > OLD and not remembered:
            return "OLD"
        text = words.ended_text(one.body, remembered and now >= ended + END_WAIT)
        await self.papers._send(own, text, now)
        return "OVER"

    async def _new(
        self, one: Message, entry: datetime, last: Mapping[str, Any], hidden: Any
    ) -> str:
        assert one.body is not None
        name, body = one.signal_id, one.body
        if body["about"] is None and not body["figures"]:
            if self.papers.chosen.how != "each":
                return "OVER"
        at, paper = self.papers.clock(), words.OUTSIDE
        if not body["night"]:
            # The running record's check says whether it can take it, so it goes first.
            paper = texts.NO_SUCH
            if texts.parse(last["candles_to"]) < texts.parse(body["signal_at"]):
                if at < entry - PAPER_FIRST:
                    return "WAITS"
                paper = texts.UNDECIDED
        hide = hidden.after(name)
        if hide is None and body["figures"]:
            hide = texts.AFTER_NOTE if body["figures"] == AFTER else texts.NOT_KNOWN
        others = (await self.papers._others(last))(body["coin"], name)
        text, late = (
            words.new_text(body, hide=hide, others=others, late=after, paper=paper)
            for after in (False, True)
        )
        await self.papers._send(key24(one), text, at, late=(entry, late))
        return "OVER"

    async def _answer(self, one: Message, done: Mapping[str, Any], told: bool) -> str:
        assert one.body is not None
        name, now = one.signal_id, self.papers.clock()
        if done.keys() & {key(name, "ENTERED"), key(name, "NOT_TAKEN")}:
            paper = "Paper record: its answer came in an earlier message"
        elif one.body["night"]:
            paper = words.OUTSIDE
        else:
            paper = "Paper record: no answer yet"
        how = "each" if told else self.papers.chosen.how
        if how != "each" and words.taken_nowhere(one.body):
            if how == "evening":
                line = f"- {texts.at(one.body['signal_at'])} {texts.name(one.body)}: "
                await self.papers._hold(key24(one), f"{line}{words.TITLE}", now)
            else:  # written down: after a restart it is not found "afterwards"
                await self.papers.dispatch.record(key24(one), "ABANDONED", now, "OFF")
            return "OVER"
        await self.papers._send(key24(one), words.answer_text(one.body, paper), now)
        return "OVER"
