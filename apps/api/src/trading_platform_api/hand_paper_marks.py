"""The owner's own notes on the paper record's signals (#516,
``owner-answer:paper-record-screen-notes-and-about-figures``).

Files in one folder of their own, apart from the record, only ever added to:

- ``marks.jsonl``: one line a note (did he see the signal in time, would he take it),
  with the server's time and what the screen showed then. One note a signal, fixed.
- ``checks.jsonl``: what each good signal check showed, so that a later difference from
  the record can be looked up: every new or changed signal, and those no longer shown.
- ``new-cards.json``: since when the note cards show their reasons, written once by
  ``python -m trading_platform_api.hand_paper_marks new-cards-are-live``.

A note never changes the record and is not an order. A note counts only when it was
saved before its trade ended. A stop's time is the start of the 15m candle that reached
it, so a note saved inside that candle does not count either.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import hand_record_desk as desk
from trading_platform_api.research.broad_trades import ENTRY_DELAY
from trading_platform_api.research.report import StudyError

FOLDER_ENV = "TRADING_PLATFORM_HAND_PAPER_MARKS_DIR"
MARKS, CHECKS, CARDS = "marks.jsonl", "checks.jsonl", "new-cards.json"
FIGURES = ("entry_price", "stop_price", "size_usdt", "risk_usdt", "about")
RESULT = "result_after_costs_1_5x_usdt"
_LOCK = threading.Lock()  # one writer at a time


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
    with _LOCK:
        held = read_marks(place).get(mark["signal_id"])
        if held is not None:
            raise AlreadyMarked(held)
        _append(place / MARKS, mark)


def keep_check(place: Path, line: Mapping[str, Any]) -> None:
    with _LOCK:
        _append(place / CHECKS, line)


NEVER_ON: dict[str, Any] = {"status": "NEVER_ON", "since": None}
NOT_KNOWN: dict[str, Any] = {"status": "NOT_KNOWN", "since": None}


def cards_since(place: Path) -> dict[str, Any]:
    """Since when the cards show their reasons. A file that does not read is told."""
    try:
        since = str(json.loads((place / CARDS).read_bytes())["since"])
        rec._parse(since)
    except FileNotFoundError:
        return dict(NEVER_ON)
    except (OSError, ValueError, LookupError, TypeError, StudyError):
        return dict(NOT_KNOWN)
    return {"status": "ON_SINCE", "since": since}


def cards_are_live(place: Path, now: datetime) -> str:
    """Written once, with the time of this moment, and never changed. The file gets its
    name only when it is whole, so a failed write leaves the day still to be set."""
    path, since = place / CARDS, iso(now)
    if path.exists():
        raise FileExistsError(CARDS)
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
}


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


# ---- the notes beside the trades ---------------------------------------------------------


def shown(
    mark: Mapping[str, Any] | None,
    exit_at: str | None = None,
    reason: str | None = None,
) -> dict[str, Any] | None:
    """A note as the screen gets it. ``counts``: saved before its trade ended."""
    if mark is None:
        return None
    if exit_at is not None and rec._parse(exit_at) <= rec._parse(mark["marked_at"]):
        reason = "ended_before_saved"
    answers = {n: mark[n] for n in ("seen_in_time", "would_take", "marked_at")}
    return answers | {"counts": reason is None, "reason": reason}


def _group(mark: Mapping[str, Any] | None) -> str:
    if mark is None or not mark["counts"]:
        return "no_mark"
    if not mark["seen_in_time"]:
        return "missed"
    return "seen_would_take" if mark["would_take"] else "seen_would_not_take"


def summary(finished: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The finished trades by the owner's note, as sums of the results shown."""
    groups: dict[str, list[Decimal]] = {
        name: []
        for name in ("seen_would_take", "seen_would_not_take", "missed", "no_mark")
    }
    for one in finished:
        groups[_group(one["mark"])].append(Decimal(one[RESULT]))
    groups["all"] = [value for values in groups.values() for value in values]
    return {
        name: {"count": len(values), RESULT: rec._usdt(sum(values, Decimal(0)))}
        for name, values in groups.items()
    }


AFTER = "AFTER_YOUR_NOTE"


def hidden(
    answer: Mapping[str, Any], last: Mapping[str, Any] | None, notes: Mapping[str, Any]
) -> dict[str, str]:
    """The oldest trade of each coin whose result the owner may not see yet: open after
    its entry, and no note saved."""
    today = answer["today"]
    ended = {one["signal_id"] for one in today["exits"] or []}
    names = {one["signal_id"] for one in answer["open_trades"] or []}
    names |= {
        one["signal_id"] for one in today["signals"] or [] if one["state"] == "ENTERED"
    }
    names |= set((last or {}).get("open") or [])
    found: dict[str, str] = {}
    for name in sorted(names - ended - notes.keys(), key=_time_of):
        found.setdefault(name.split(":", 2)[1], name)
    return found


def _time_of(name: str) -> int:
    return rec._parse(name.split(":", 3)[3])


def pages(
    answer: Mapping[str, Any], last: Mapping[str, Any] | None, notes: Mapping[str, Any]
) -> dict[str, Any]:
    """``answer`` with ``page`` on each trade and signal. A signal that was not taken (or
    will not be) and came after a hidden trade's signal in its coin gets none of its
    values: its price would show how that trade is doing."""
    known = {**((last or {}).get("pages") or {}), **(answer.get("pages") or {})}
    waits = hidden(answer, last, notes)

    def row(one: Mapping[str, Any], state: str) -> dict[str, Any]:
        name = one["signal_id"]
        page, mark = known.get(name), waits.get(name.split(":", 2)[1])
        not_taken = state == "NOT_TAKEN" or (
            state == "WAITING_FOR_ENTRY" and one["about"] is None
        )
        if not_taken and mark is not None and _time_of(name) > _time_of(mark):
            page = {"status": AFTER, "signal_id_to_mark": mark}
        return dict(one) | {"page": page}

    def rows(
        some: Sequence[Mapping[str, Any]] | None, state: str | None = None
    ) -> list[dict[str, Any]] | None:
        return (
            None if some is None else [row(one, state or one["state"]) for one in some]
        )

    held, today = answer["finished_trades"], answer["today"]
    return {name: value for name, value in answer.items() if name != "pages"} | {
        "finished_trades": held and held | {"trades": rows(held["trades"], "ENDED")},
        "open_trades": rows(answer["open_trades"], "ENTERED"),
        "signals_not_taken": rows(answer.get("signals_not_taken"), "NOT_TAKEN"),
        "today": today | {"signals": rows(today["signals"])},
    }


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
) -> dict[str, Any]:
    """The screen's answer with the notes: ``mark`` and ``can_mark`` on each trade and
    signal, and ``marks``. Notes that cannot be read are never shown as "no mark".
    ``page``: see ``pages``."""
    status, notes = "ON", {}
    if place is None or not place.is_dir():
        status = "OFF"
    else:
        try:
            notes = read_marks(place)
        except MarksUnreadable:
            status = "UNREADABLE"
    answer = pages(answer, last, notes)
    today, held = answer["today"], answer["finished_trades"]
    ends = {one["signal_id"]: one["exit_at"] for one in today["exits"] or []}
    waits = status != "ON" or today["status"] not in ("CHECKED", "CHECKING")

    def row(
        one: Mapping[str, Any], exit_at: str | None, why: str | None = None
    ) -> dict[str, Any]:
        name = one["signal_id"]
        free = not waits and exit_at is None and name not in notes
        return dict(one) | {
            "mark": shown(notes.get(name), exit_at, why),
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
    cards = NOT_KNOWN if place is None or status == "OFF" else cards_since(place)
    through = answer["record"]["computed_through"]
    return dict(answer) | {
        "finished_trades": None if held is None else held | {"trades": finished},
        "open_trades": None if answer["open_trades"] is None else still,
        "today": today | {"signals": None if today["signals"] is None else signals},
        "marks": {
            "status": status,
            "saved": len(notes) if status == "ON" else None,
            "summary": None if noted is None else summary(noted),
            "phone_messages": apart(noted, phone),
            "with_reasons": apart(noted, cards),
            "without_trade": [
                {"signal_id": name}
                | (shown(mark, None, _why_none(mark, held is not None, through)) or {})
                for name, mark in notes.items()
                if name not in known
            ]
            if status == "ON"
            else None,
        },
    }


def _why_none(mark: Mapping[str, Any], readable: bool, through: str | None) -> str:
    """Why a note stands on no trade. The record alone counts."""
    if not readable or through is None or _signal_at(mark) >= rec._parse(through):
        return "not_known_yet"
    return "not_taken" if mark["state"] == "WAITING_FOR_ENTRY" else "not_in_record"


def iso(moment: datetime) -> str:
    return rec._iso_ms(rec._ms(moment) // 1000 * 1000)


def main(argv: Sequence[str]) -> int:
    """For the operator, once, on the day the screen with the new cards goes live."""
    place = folder()
    if list(argv) != ["new-cards-are-live"] or place is None or not place.is_dir():
        print("Nothing written: wrong words, or the notes are not set up here.")
        return 2
    try:
        since = cards_are_live(place, datetime.now(UTC))
    except FileExistsError:
        print(f"Nothing written: it was set before. {json.dumps(cards_since(place))}")
        return 1
    except OSError as exc:
        print(f"Nothing written: {type(exc).__name__}. It can be run again.")
        return 1
    print(f"Written once: signals from {since} on count as seen with the new cards.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
