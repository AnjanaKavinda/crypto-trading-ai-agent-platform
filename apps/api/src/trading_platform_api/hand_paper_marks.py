"""The owner's own notes on the paper record's signals (#516,
``owner-answer:paper-record-screen-notes-and-about-figures``).

Files in one folder of their own, apart from the record, only ever added to:

- ``marks.jsonl``: one line a note (did he see the signal in time, would he take it),
  with the server's time and what the screen showed then. One note a signal, fixed.
- ``checks.jsonl``: what each good signal check showed, so that a later difference from
  the record can be looked up: every new or changed signal, and those no longer shown.
- ``new-cards.json``: since when the note cards show their reasons, written once by
  ``python -m trading_platform_api.hand_paper_marks new-cards-are-live``.
- ``older-note-first.json``: the same for the rule below, ``older-note-first-is-live``.

The older note first (#516, additions 2 and 3 to ``mark-needed-cards-rules``): while an
open trade has no note, its coin's other trades would show how it is doing. So every later
signal in the coin keeps its figures back and takes no note, and a trade whose own note is
saved keeps back its running figures.

A note never changes the record and is not an order. A note counts only when it was
saved before its trade ended. It can come from the page or, when that is switched on,
from the phone (``telegram_answers``): both save through ``decide``, one note a signal,
and ``channel`` says which. A stop's time is the start of the 15m candle that reached
it, so a note saved inside that candle does not count either.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.notes_lock import alone
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import hand_record_desk as desk
from trading_platform_api.research.broad_trades import ENTRY_DELAY
from trading_platform_api.research.report import StudyError

FOLDER_ENV = "TRADING_PLATFORM_HAND_PAPER_MARKS_DIR"
MARKS, CHECKS, CARDS = "marks.jsonl", "checks.jsonl", "new-cards.json"
OLDER_FIRST = "older-note-first.json"
FIGURES = ("entry_price", "stop_price", "size_usdt", "risk_usdt", "about")
RESULT = "result_after_costs_1_5x_usdt"
PAGE, TELEGRAM = "page", "telegram"  # where a note came from; not said: the page


class MarksUnreadable(Exception):
    """The file does not read back cleanly. It is never added to or guessed at."""


class AlreadyMarked(Exception):
    def __init__(self, mark: dict[str, Any]) -> None:
        super().__init__("already marked")
        self.mark = mark


def folder() -> Path | None:
    raw = os.environ.get(FOLDER_ENV, "").strip()
    return Path(raw) if raw else None


# ---- the files ---------------------------------------------------------------------------


def _checked(line: Any) -> dict[str, Any]:
    if not isinstance(line, dict) or not isinstance(line["signal_id"], str):
        raise ValueError("no signal")
    if not all(isinstance(line[name], bool) for name in ("seen_in_time", "would_take")):
        raise ValueError("no answer")
    rec._parse(line["marked_at"])
    _signal_at(line)
    if not isinstance(line["state"], str):
        raise ValueError("no state")
    if line.get("channel", PAGE) not in (PAGE, TELEGRAM):
        raise ValueError("no such channel")
    return line


def _signal_at(mark: Mapping[str, Any]) -> int:
    return rec._parse(mark["signal_id"].split(":", 3)[3])


def read_marks(place: Path) -> dict[str, dict[str, Any]]:
    """Every note by its signal. A missing file: none yet."""
    path = place / MARKS
    try:
        data = path.read_bytes() if path.exists() else b""
        if data and not data.endswith(b"\n"):
            raise ValueError("the last line is not whole")
        lines = [_checked(json.loads(one)) for one in data.decode("utf-8").splitlines()]
    except (OSError, ValueError, LookupError, TypeError, StudyError) as exc:
        raise MarksUnreadable(type(exc).__name__) from exc
    found = {line["signal_id"]: line for line in lines}
    if len(found) != len(lines):
        raise MarksUnreadable("two notes on one signal")
    return found


def _append(path: Path, line: Mapping[str, Any]) -> None:
    """One whole line, or none. The folder has to be there: without its mount the line
    would be lost with the container."""
    data = (json.dumps(line, sort_keys=True) + "\n").encode("utf-8")
    # No buffer: after a failed write a buffered file would write its rest once more.
    with path.open("ab", buffering=0) as handle:
        size = handle.seek(0, os.SEEK_END)
        try:
            if handle.write(data) != len(data):
                raise OSError("only a part of the line was written")
            os.fsync(handle.fileno())
        except OSError:
            handle.truncate(size)
            raise


def save(place: Path, mark: dict[str, Any]) -> None:
    with alone(place):
        held = read_marks(place).get(mark["signal_id"])
        if held is not None:
            raise AlreadyMarked(held)
        _append(place / MARKS, mark)


def keep_check(place: Path, line: Mapping[str, Any]) -> None:
    with alone(place):
        _append(place / CHECKS, line)


NEVER_ON: dict[str, Any] = {"status": "NEVER_ON", "since": None}
NOT_KNOWN: dict[str, Any] = {"status": "NOT_KNOWN", "since": None}


def cards_since(place: Path, name: str = CARDS) -> dict[str, Any]:
    """Since when the cards show their reasons, or the older note comes first
    (``OLDER_FIRST``). A file that does not read is told."""
    try:
        since = str(json.loads((place / name).read_bytes())["since"])
        rec._parse(since)
    except FileNotFoundError:
        return dict(NEVER_ON)
    except (OSError, ValueError, LookupError, TypeError, StudyError):
        return dict(NOT_KNOWN)
    return {"status": "ON_SINCE", "since": since}


def cards_are_live(place: Path, now: datetime, name: str = CARDS) -> str:
    """Written once, with the time of this moment, and never changed. The file gets its
    name only when it is whole, so a failed write leaves the day still to be set."""
    path, since = place / name, iso(now)
    if path.exists():
        raise FileExistsError(name)
    part = path.with_suffix(".tmp")
    try:
        with part.open("w", encoding="utf-8") as handle:
            handle.write(json.dumps({"since": since}) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    return since


def shown_line(
    before: Mapping[str, Any], found: Mapping[str, Any], checked_at: str
) -> dict[str, Any]:
    """What this check showed that the one ``before`` (by signal) did not."""
    now = {one["signal_id"]: one for one in found.get("signals") or []}
    return {
        "checked_at": checked_at,
        "candles_to": found.get("candles_to"),
        "signals_shown": len(now),
        "new_or_changed": [one for name, one in now.items() if before.get(name) != one],
        "no_longer_shown": sorted(before.keys() - now.keys()),
    }


# ---- may this signal be marked now? ------------------------------------------------------

REFUSED = {
    "RECORD_ENDED": "The paper record has ended. No new notes.",
    "TRADE_ENDED": "Not saved. This trade has already finished.",
    "SIGNAL_NOT_TAKEN": "Not saved. The record did not take this signal.",
    "UNKNOWN_SIGNAL": "Not saved. The record has no such signal.",
    "OLDER_NOTE_FIRST": "Not saved. An older open trade in this coin has no note yet."
    " Save that note first.",
}
NOTED = "This signal has a note. It cannot be changed."
UNKNOWN = "Not saved. It is not known now whether this trade is still open."


def find(found: Mapping[str, Any], name: str) -> tuple[str | None, dict[str, Any]]:
    """Why a note is refused after the check ``found`` (or None), and the signal."""
    if found["ended"]:
        return "RECORD_ENDED", {}
    for one in found["signals"]:
        if one["signal_id"] == name:
            refused = {"ENDED": "TRADE_ENDED", "NOT_TAKEN": "SIGNAL_NOT_TAKEN"}
            return refused.get(one["state"]), one
    for one in found["trades"]:  # from before the record's last day end
        if one["signal_id"] == name:
            still = name in found["open"]
            return None if still else "TRADE_ENDED", one | {"state": "ENTERED"}
    return "UNKNOWN_SIGNAL", {}


def older_first(
    found: Mapping[str, Any], name: str, notes: Mapping[str, Any]
) -> str | None:
    """The oldest open trade without a note in the signal's coin, if it came before the
    signal: that note has to be saved first."""
    oldest = _oldest(n for n in found["open"] if n not in notes).get(_coin_of(name))
    return oldest if oldest is not None and _later(name, oldest) else None


def mark_line(
    one: Mapping[str, Any],
    *,
    seen_in_time: bool,
    would_take: bool,
    marked_at: str,
    candles_to: str,
) -> dict[str, Any]:
    return {
        "signal_id": one["signal_id"],
        "seen_in_time": seen_in_time,
        "would_take": would_take,
        "marked_at": marked_at,
        "candles_to": candles_to,
        "state": one["state"],
        "shown": {name: one.get(name) for name in FIGURES},
    }


@dataclass(frozen=True)
class Decision:
    """What became of one answer. ``status`` is the page's HTTP status."""

    status: int
    code: str
    detail: str
    mark: Mapping[str, Any] | None = None  # the note that is there now
    reason: str | None = None
    older: str | None = None  # the trade whose note comes first

    @property
    def saved(self) -> bool:
        return self.code == "SAVED"


async def decide(
    name: str,
    seen_in_time: bool,
    would_take: bool,
    checker: Any,
    *,
    marked_at: str | None = None,
    more: Mapping[str, Any] | None = None,
) -> Decision:
    """The one way to save a note, for every channel. ``marked_at``: when the answer
    arrived, if that was written down before; else the time after the check. ``more``:
    what the channel adds to the note."""
    place = folder()
    if checker is None or place is None or not place.is_dir():
        return Decision(503, "NOTES_OFF", "Not saved. Saving notes is not set up here.")
    try:
        held = (await asyncio.to_thread(read_marks, place)).get(name)
        if held is not None:
            raise AlreadyMarked(held)
        found, problem = await checker.fresh()
        if found is None:
            return Decision(503, "NOT_CHECKED", UNKNOWN, reason=problem)
        refused, one = find(found, name)
        if refused is not None:
            status = 404 if refused == "UNKNOWN_SIGNAL" else 409
            return Decision(status, refused, REFUSED[refused])
        # Read again: a note on the older trade may have come in meanwhile.
        saved = await asyncio.to_thread(read_marks, place)
        older = older_first(found, name, saved)
        if older is not None:
            code = "OLDER_NOTE_FIRST"
            return Decision(409, code, REFUSED[code], older=older)
        mark = mark_line(
            one,
            seen_in_time=seen_in_time,
            would_take=would_take,
            marked_at=marked_at or iso(checker.clock()),
            candles_to=found["candles_to"],
        ) | dict(more or {})
        await asyncio.to_thread(save, place, mark)
    except AlreadyMarked as exc:
        return Decision(409, "ALREADY_MARKED", NOTED, exc.mark)
    except MarksUnreadable:
        return Decision(
            503, "NOTES_UNREADABLE", "Not saved. The file with the notes is damaged."
        )
    except OSError:
        return Decision(503, "NOT_SAVED", "Not saved. The note could not be written.")
    return Decision(201, "SAVED", "Saved.", mark)


# ---- the notes beside the trades ---------------------------------------------------------


def shown(
    mark: Mapping[str, Any] | None,
    exit_at: str | None = None,
    reason: str | None = None,
) -> dict[str, Any] | None:
    """A note as the screen gets it. ``counts``: saved before its trade ended.
    ``before_entry``: saved before the planned entry, worked out from the saved time."""
    if mark is None:
        return None
    if exit_at is not None and rec._parse(exit_at) <= rec._parse(mark["marked_at"]):
        reason = "ended_before_saved"
    answers = {n: mark[n] for n in ("seen_in_time", "would_take", "marked_at")}
    return answers | {
        "counts": reason is None,
        "reason": reason,
        "channel": mark.get("channel", PAGE),
        "before_entry": rec._parse(mark["marked_at"]) < _signal_at(mark) + ENTRY_DELAY,
    }


def _group(mark: Mapping[str, Any] | None) -> str:
    if mark is None or not mark["counts"]:
        return "no_mark"
    if mark.get("after_later_card"):
        return "after_later_card"
    if not mark["seen_in_time"]:
        return "missed"
    return "seen_would_take" if mark["would_take"] else "seen_would_not_take"


def summary(finished: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The finished trades by the owner's note, as sums of the results shown."""
    names = (
        *("seen_would_take", "seen_would_not_take", "missed"),
        *("after_later_card", "no_mark"),
    )
    return _sums(names, [(_group(one["mark"]), one) for one in finished])


def _sums(
    names: Sequence[str], rows: Sequence[tuple[str, Mapping[str, Any]]]
) -> dict[str, Any]:
    groups: dict[str, list[Decimal]] = {name: [] for name in names}
    for name, one in rows:
        groups[name].append(Decimal(one[RESULT]))
    groups["all"] = [value for values in groups.values() for value in values]
    return {
        name: {"count": len(values), RESULT: rec._usdt(sum(values, Decimal(0)))}
        for name, values in groups.items()
    }


DECISIONS = (
    "before_entry_would_take",
    "before_entry_would_leave",
    "after_entry_would_take",
    "after_entry_would_leave",
    "seen_too_late",
    "after_later_card",
    "saved_not_counted",
)


def _decision(mark: Mapping[str, Any]) -> str:
    if not mark["counts"]:
        return "saved_not_counted"
    if mark.get("after_later_card"):
        return "after_later_card"
    if not mark["seen_in_time"]:
        return "seen_too_late"
    when = "before" if mark["before_entry"] else "after"
    return f"{when}_entry_would_{'take' if mark['would_take'] else 'leave'}"


def by_channel(finished: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The same finished trades by where the note came from and when it was saved. A
    description only: it does not say whether his judgement is better."""
    noted = [one for one in finished if one["mark"] is not None]
    return {
        channel: _sums(
            DECISIONS,
            [
                (_decision(one["mark"]), one)
                for one in noted
                if one["mark"]["channel"] == channel
            ],
        )
        for channel in (PAGE, TELEGRAM)
    } | {
        "no_answer": _sums(
            ("none",), [("none", one) for one in finished if one["mark"] is None]
        )["none"]
    }


AFTER = "AFTER_YOUR_NOTE"


def hidden(
    answer: Mapping[str, Any], last: Mapping[str, Any] | None, notes: Mapping[str, Any]
) -> dict[str, str]:
    """The oldest trade of each coin whose result the owner may not see yet: open after
    its entry, and no note saved."""
    return _oldest(_entered(answer, last) - notes.keys())


def _ended(answer: Mapping[str, Any]) -> set[str]:
    """Every trade whose end is known. The record can know it before the next check."""
    held = (answer["finished_trades"] or {"trades": []})["trades"]
    return {one["signal_id"] for one in (*held, *(answer["today"]["exits"] or []))}


def _entered(answer: Mapping[str, Any], last: Mapping[str, Any] | None) -> set[str]:
    """Every trade that is open, by the record or the last check."""
    today = answer["today"]
    names = {one["signal_id"] for one in answer["open_trades"] or []}
    names |= {
        one["signal_id"] for one in today["signals"] or [] if one["state"] == "ENTERED"
    }
    return (names | set((last or {}).get("open") or [])) - _ended(answer)


def _oldest(names: Iterable[str]) -> dict[str, str]:
    """The oldest of these signals in each coin."""
    found: dict[str, str] = {}
    for name in sorted(names, key=lambda one: (_time_of(one), one)):
        found.setdefault(_coin_of(name), name)
    return found


def _coin_of(name: str) -> str:
    return name.split(":", 2)[1]


def _later(name: str, other: str) -> bool:
    """At the same signal time neither is the later one."""
    return _time_of(name) > _time_of(other)


def _time_of(name: str) -> int:
    return rec._parse(name.split(":", 3)[3])


def pages(
    answer: Mapping[str, Any], last: Mapping[str, Any] | None, waits: Mapping[str, str]
) -> dict[str, Any]:
    """``answer`` with ``page`` on each trade and signal. One that came after a hidden
    trade's signal in its coin (``waits``: see ``hidden``) gets none of its values: its
    prices would show how that trade is doing."""
    known = {**((last or {}).get("pages") or {}), **(answer.get("pages") or {})}

    def rows(some: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]] | None:
        if some is None:
            return None
        return [
            dict(one)
            | {
                "page": known.get(one["signal_id"])
                if (older := _behind(one["signal_id"], waits)) is None
                else {"status": AFTER, "signal_id_to_mark": older}
            }
            for one in some
        ]

    held, today = answer["finished_trades"], answer["today"]
    return {name: value for name, value in answer.items() if name != "pages"} | {
        "finished_trades": held and held | {"trades": rows(held["trades"])},
        "open_trades": rows(answer["open_trades"]),
        "signals_not_taken": rows(answer.get("signals_not_taken")),
        "today": today | {"signals": rows(today["signals"])},
    }


def _behind(name: str, waits: Mapping[str, str]) -> str | None:
    """The hidden trade whose note comes before this signal's figures, if there is one."""
    oldest = waits.get(_coin_of(name))
    return oldest if oldest is not None and _later(name, oldest) else None


# ---- the older note first ------------------------------------------------------------------

# What moves with the price after the entry, then what else is or follows from a price.
RUNNING = (
    *("last_price", "last_close"),
    *("open_result_after_entry_cost_usdt", "open_result_pct_of_trade"),
    *("funding_so_far_usdt", "funding_counted_to"),
)
# The time of an exit before the planned one says that the stop was reached, and when.
CLOSED = (
    *(*RUNNING, *FIGURES, RESULT, "trend_and_volume"),
    *("exit_price", "exit_reason", "exit_at"),
)


def _without(one: Mapping[str, Any], names: Sequence[str]) -> dict[str, Any]:
    return {name: None if name in names else value for name, value in one.items()}


def _without_note(
    answer: Mapping[str, Any],
    last: Mapping[str, Any] | None,
    notes: Mapping[str, Any],
    now: datetime | None,
) -> set[str]:
    """Every trade that is entered, not ended and has no note."""
    waits = _entered(answer, last) - notes.keys()
    for one in answer["today"]["signals"] or []:
        if one["state"] == "WAITING_FOR_ENTRY" and one["signal_id"] not in notes:
            if now is not None and rec._parse(one["entry_at"]) <= rec._ms(now):
                waits.add(one["signal_id"])
    return waits - _ended(answer)


def coins_waiting(
    answer: Mapping[str, Any],
    last: Mapping[str, Any] | None,
    notes: Mapping[str, Any],
    now: datetime,
) -> dict[str, str]:
    """By coin, the oldest trade whose note is missing. Until it is saved, no other list
    shows a running result in that coin: it would tell how this trade is doing."""
    return _oldest(_without_note(answer, last, notes, now))


def _running_after(
    answer: Mapping[str, Any],
    last: Mapping[str, Any] | None,
    notes: Mapping[str, Any],
    now: datetime | None,
) -> dict[str, str]:
    """Each other trade whose running figures wait, and the open one without a note in
    its coin that they wait for. That one counts from its planned entry on, also when no
    check has looked since. A trade that has just ended keeps its exit alone."""
    entered = _entered(answer, last)
    waits = _without_note(answer, last, notes, now)
    oldest = _oldest(waits)
    rows = entered | {one["signal_id"] for one in answer["open_trades"] or []}
    rows |= {
        one["signal_id"]
        for one in answer["today"]["signals"] or []
        if one["state"] == "ENTERED"
    }
    return {
        name: oldest[_coin_of(name)]
        for name in rows - waits
        if _coin_of(name) in oldest
    }


def _place(name: str) -> tuple[str, ...]:
    """Coin, side and signal time, as a position in the record's own answer says them."""
    return tuple(name.split(":", 3)[1:])


def closed(
    answer: Mapping[str, Any], waits: Mapping[str, str], running: Mapping[str, str]
) -> dict[str, Any]:
    """``answer`` without the figures that would show how a hidden trade is doing. Only
    its rows: the sums hold every ended trade, as the rules say. The record itself and
    its files are not changed."""

    def row(one: Mapping[str, Any]) -> dict[str, Any]:
        name = one["signal_id"]
        if _behind(name, waits) is not None:
            return _without(one, CLOSED)
        return _without(one, RUNNING) if name in running else dict(one)

    def still_open(one: Mapping[str, Any]) -> dict[str, Any]:
        name = one["signal_id"]
        ended = name in ends or _behind(name, waits) is not None
        return row(one) | {
            "running_after_note_on": None if ended else running.get(name)
        }

    def sides(one: Mapping[str, Any]) -> dict[str, Any]:
        if _behind(one["signal_id"], waits) is None:
            return dict(one)
        return dict(one) | {
            name: one[name] and _without(one[name], CLOSED)
            for name in ("check", "record")
        }

    places = {_place(name) for name in running}

    def position(one: Mapping[str, Any]) -> dict[str, Any]:
        oldest = waits.get(one["coin"])
        if oldest is not None and rec._parse(one["signal_at"]) > _time_of(oldest):
            return _without(one, CLOSED)
        mine = (one["coin"], one["side"], one["signal_at"]) in places
        return _without(one, RUNNING) if mine else dict(one)

    def positions(part: Any) -> Any:
        """Every list of open positions in the record's own answer, in each of its books."""
        if isinstance(part, list):
            return [positions(one) for one in part]
        if not isinstance(part, dict):
            return part
        return {
            name: [position(one) for one in value]
            if name == "present_positions"
            else positions(value)
            for name, value in part.items()
        }

    def each(make: Any, some: Sequence[Mapping[str, Any]] | None) -> Any:
        return None if some is None else [make(one) for one in some]

    held, today = answer["finished_trades"], answer["today"]
    ends = _ended(answer)
    found = dict(answer) | {
        "record": positions(answer["record"]),
        "finished_trades": held and held | {"trades": each(row, held["trades"])},
        "open_trades": each(still_open, answer["open_trades"]),
        "today": today
        | {
            "signals": None
            if today["signals"] is None
            else [
                still_open(s) if s["state"] == "ENTERED" else row(s)
                for s in today["signals"]
            ],
            "exits": each(row, today["exits"]),
        },
    }
    if "differences" in answer:
        found["differences"] = each(sides, answer["differences"])
    return found


def later_seen(place: Path, names: Iterable[str]) -> tuple[dict[str, int], bool]:
    """When each signal that the record expected or took was first known, from what each
    check showed; for a trade (``names``) no check has kept, its signal's time. False: a
    part of that file does not read, so a signal can be missing."""
    found: dict[str, int] = {}
    whole = True
    try:
        data = (place / CHECKS).read_bytes()
    except FileNotFoundError:
        data = b""
    except OSError:
        data, whole = b"", False
    for line in data.splitlines():
        try:
            kept = json.loads(line)
            at = rec._parse(kept["checked_at"])
            for one in kept["new_or_changed"]:
                expected = one["state"] == "WAITING_FOR_ENTRY" and one["about"]
                if expected or one["state"] in ("ENTERED", "ENDED"):
                    _time_of(one["signal_id"])
                    found[one["signal_id"]] = min(at, found.get(one["signal_id"], at))
        except (ValueError, LookupError, TypeError, AttributeError, StudyError):
            whole = False
    return {name: _time_of(name) for name in names} | found, whole


def _after_later(
    mark: Mapping[str, Any],
    seen: Mapping[str, int],
    whole: bool,
    live: Mapping[str, Any],
) -> bool | None:
    """Was the note saved after a later signal of its coin was known, before the older
    note came first? He may have seen how the trade was going. None: not known."""
    name, saved = mark["signal_id"], rec._parse(mark["marked_at"])
    if live["since"] is not None and saved >= rec._parse(live["since"]):
        return False
    if any(
        at <= saved and _coin_of(one) == _coin_of(name) and _later(one, name)
        for one, at in seen.items()
    ):
        return None if live["status"] == "NOT_KNOWN" else True
    return False if whole else None


def protected(
    last: Mapping[str, Any] | None, notes: Mapping[str, Any] | None, now: datetime
) -> dict[str, Any]:
    """In which coins no list may show a live result: from the planned entry on of a
    signal without a note, until its trade has ended or the note is saved.

    ``protected_coins``: names, or "all" when it is not known. ``protected_next``: coins
    that are protected from a coming entry on. ``protected_good_until``: the first entry
    whose signal no check has seen; from then on this list counts as "all"."""
    unknown: dict[str, Any] = {
        "protected_coins": "all",
        "protected_next": [],
        "protected_good_until": None,
    }
    if last is None or notes is None:
        return unknown
    if last["ended"]:  # no trade is open, and none comes
        return unknown | {"protected_coins": []}
    checked = datetime.fromtimestamp(rec._parse(last["candles_to"]) / 1000, UTC)
    until = desk.next_signal(checked) + ENTRY_DELAY
    if rec._ms(now) >= until:
        return unknown
    coins = {name.split(":", 2)[1] for name in last["open"] if name not in notes}
    coming: dict[str, str] = {}
    for one in last["signals"]:
        if one["state"] != "WAITING_FOR_ENTRY" or one["signal_id"] in notes:
            continue
        if rec._parse(one["entry_at"]) <= rec._ms(now):
            coins.add(one["coin"])
        else:
            coming[one["coin"]] = one["entry_at"]
    return {
        "protected_coins": sorted(coins),
        "protected_next": [
            {"coin": coin, "from": at} for coin, at in sorted(coming.items())
        ],
        "protected_good_until": rec._iso_ms(until),
    }


def apart(
    finished: Sequence[Mapping[str, Any]] | None, change: Mapping[str, Any]
) -> dict[str, Any]:
    """The same sums apart for the signals before and after a change, because the notes do
    not mean the same: with the phone messages he can see a signal sooner, with the new
    cards he decides knowing more. ``change``: ``status`` ON_SINCE, NEVER_ON or
    NOT_KNOWN, and ``since``."""
    since = change["since"]
    if finished is None or since is None:
        return dict(change) | {"before": None, "after": None}
    parts: dict[bool, list[Mapping[str, Any]]] = {False: [], True: []}
    for one in finished:
        parts[_time_of(one["signal_id"]) >= rec._parse(since)].append(one)
    return dict(change) | {
        "before": summary(parts[False]),
        "after": summary(parts[True]),
    }


def beside(
    answer: Mapping[str, Any],
    last: Mapping[str, Any] | None,
    place: Path | None,
    phone: Mapping[str, Any] = NEVER_ON,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The screen's answer with the notes: ``mark`` and ``can_mark`` on each trade and
    signal, and ``marks``. Notes that cannot be read are never shown as "no mark".
    ``page``: see ``pages``; what waits for an older or a later note: see ``closed``."""
    status, notes = "ON", {}
    if place is None or not place.is_dir():
        status = "OFF"
    else:
        try:
            notes = read_marks(place)
        except MarksUnreadable:
            status = "UNREADABLE"
    hides = hidden(answer, last, notes)
    running = _running_after(answer, last, notes, now)
    answer = pages(answer, last, hides)
    today, held = answer["today"], answer["finished_trades"]
    ends = {one["signal_id"]: one["exit_at"] for one in today["exits"] or []}
    waits = status != "ON" or today["status"] not in ("CHECKED", "CHECKING")
    off = place is None or status == "OFF"
    first = NOT_KNOWN if off or place is None else cards_since(place, OLDER_FIRST)
    seen: dict[str, int] = {}
    whole = True
    if notes and place is not None:
        taken = [*(held or {"trades": []})["trades"], *(answer["open_trades"] or [])]
        names = {t["signal_id"] for t in (*taken, *((last or {}).get("trades") or []))}
        seen, whole = later_seen(place, names)

    def told(
        mark: Mapping[str, Any] | None, exit_at: str | None, why: str | None
    ) -> dict[str, Any] | None:
        found = shown(mark, exit_at, why)
        if mark is None or found is None:
            return None
        return found | {"after_later_card": _after_later(mark, seen, whole, first)}

    def row(
        one: Mapping[str, Any], exit_at: str | None, why: str | None = None
    ) -> dict[str, Any]:
        name = one["signal_id"]
        free = not waits and exit_at is None and name not in notes
        free = free and _behind(name, hides) is None
        return dict(one) | {
            "mark": told(notes.get(name), exit_at, why),
            "can_mark": free and last is not None and find(last, name)[0] is None,
        }

    paid = (last or {}).get("funding") or {}
    nothing = {"funding_so_far_usdt": None, "funding_counted_to": None}

    def held_open(one: dict[str, Any]) -> dict[str, Any]:
        """A trade that is or was open, with its funding only once its note is saved."""
        known = one["mark"] is not None and one["signal_id"] in paid
        return one | (paid[one["signal_id"]] if known else nothing)

    finished = [row(t, t["exit_at"]) for t in (held or {"trades": []})["trades"]]
    still = [
        held_open(row(t, ends.get(t["signal_id"]))) for t in answer["open_trades"] or []
    ]
    signals = [
        row(
            one,
            ends.get(one["signal_id"]),
            "not_taken" if one["state"] == "NOT_TAKEN" else None,
        )
        for one in today["signals"] or []
    ]
    signals = [held_open(s) if s["state"] == "ENTERED" else s for s in signals]
    known = {one["signal_id"] for one in (*finished, *still, *signals)}
    noted = finished if status == "ON" and held is not None else None
    cards = NOT_KNOWN if off or place is None else cards_since(place)
    through = answer["record"]["computed_through"]
    beside_it = dict(answer) | {
        "finished_trades": None if held is None else held | {"trades": finished},
        "open_trades": None if answer["open_trades"] is None else still,
        "today": today | {"signals": None if today["signals"] is None else signals},
        "marks": {
            "status": status,
            "saved": len(notes) if status == "ON" else None,
            "summary": None if noted is None else summary(noted),
            "phone_messages": apart(noted, phone),
            "with_reasons": apart(noted, cards),
            "older_note_first": first,
            "by_channel": None if noted is None else by_channel(noted),
            "without_trade": [
                {"signal_id": name}
                | (told(mark, None, _why_none(mark, held is not None, through)) or {})
                for name, mark in notes.items()
                if name not in known
            ]
            if status == "ON"
            else None,
        },
    }
    return closed(beside_it, hides, running)


def _why_none(mark: Mapping[str, Any], readable: bool, through: str | None) -> str:
    """Why a note stands on no trade. The record alone counts."""
    if not readable or through is None or _signal_at(mark) >= rec._parse(through):
        return "not_known_yet"
    return "not_taken" if mark["state"] == "WAITING_FOR_ENTRY" else "not_in_record"


def iso(moment: datetime) -> str:
    return rec._iso_ms(rec._ms(moment) // 1000 * 1000)


LIVE = {
    "new-cards-are-live": (
        CARDS,
        "signals from {} on count as seen with the new cards",
    ),
    "older-note-first-is-live": (
        OLDER_FIRST,
        "notes saved from {} on came with the older note first",
    ),
}


def main(argv: Sequence[str]) -> int:
    """For the operator, once each, on the day the screen with it goes live."""
    place = folder()
    asked = LIVE.get(argv[0]) if len(argv) == 1 else None
    if asked is None or place is None or not place.is_dir():
        print("Nothing written: wrong words, or the notes are not set up here.")
        return 2
    name, words = asked
    try:
        since = cards_are_live(place, datetime.now(UTC), name)
    except FileExistsError:
        said = json.dumps(cards_since(place, name))
        print(f"Nothing written: it was set before. {said}")
        return 1
    except OSError as exc:
        print(f"Nothing written: {type(exc).__name__}. It can be run again.")
        return 1
    print(f"Written once: {words.format(since)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
