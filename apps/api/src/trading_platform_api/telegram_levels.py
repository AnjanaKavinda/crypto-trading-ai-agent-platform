"""How a Telegram message looks and sounds (#516, ``owner-answer:telegram-levels-build``).

Three levels, by the kind of the message and the clock alone, never by a price or a
result:

- **red, act now**: a new paper signal that the running record can take, before its
  planned entry. The only one with a sound.
- **yellow, good to know**: everything else that is sent.
- **white, only for the record**: the evening summary, which carries what is not sent
  alone (``Notifier.hold``).

The texts of the other modules stay the plain words that are stored, re-sent, corrected
and answered. Only here, at the moment of sending, they get a first line, and the long
part goes under a fold. **A line this module does not know goes under the fold, so no
sentence can get lost.** A message it does not know at all is sent as it is, silently.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from html import escape

from trading_platform_api import paper_texts as texts

RED, YELLOW, WHITE = "🔴", "🟡", "⚪"
SIDES = {"BUY": "⬆️ BUY", "SELL": "⬇️ SELL"}
SIDES |= {"long": SIDES["BUY"], "LONG": SIDES["BUY"]}
SIDES |= {"short": SIDES["SELL"], "SHORT": SIDES["SELL"]}
END = "🏁 ended"
REPEAT_MARK = " (possible repeat)"
LIMIT = 4096  # Telegram's, in UTF-16 units, counted without the tags
ENTRY_AFTER = timedelta(minutes=15)  # the planned entry, after the close in the name
SYSTEM = {
    "SCHEDULER_GAP": ("a close was missed", "closes"),
    "ENGINE_FAILED": ("the engine run failed", "the engine run"),
    "DATA_STALE": ("prices are old", "prices"),
    "GOLD_STALE": ("gold was not checked", "gold"),
}
# What stays in sight in a message of a list; the rest goes under the fold.
SEEN = (
    "LATE",
    "Found ",
    "Entry ",
    "Exit ",
    "Paper size ",
    "For information: ",
    "Probably not taken: ",
    "Figures after your note",
    texts.NOTES_NOW,
    "No result in this message",
    texts.RESULT,
    "24-hour record",
    "⚠ Conflict",
    "Candle close ",
)


@dataclass(frozen=True)
class Fold:
    title: str
    lines: Sequence[str]


@dataclass(frozen=True)
class Dressed:
    level: str
    first: str
    honest: str
    seen: Sequence[str] = ()
    folds: Sequence[Fold] = ()

    @property
    def plain(self) -> str:
        """The same without tags, for the case that Telegram refuses them."""
        lines = [f"{self.level} {self.first}", self.honest, *self.seen]
        for fold in self.folds:
            lines += ["", fold.title, *fold.lines]
        return "\n".join(lines)

    @property
    def html(self) -> str:
        lines = [f"<b>{escape(f'{self.level} {self.first}', quote=False)}</b>"]
        lines += [_bold(line) for line in (self.honest, *self.seen)]
        for fold in self.folds:
            inside = [f"<b>{escape(fold.title, quote=False)}</b>"]
            inside += [escape(line, quote=False) for line in fold.lines]
            lines.append(f"<blockquote expandable>{chr(10).join(inside)}</blockquote>")
        return "\n".join(lines)


def _bold(line: str) -> str:
    """The two requests to the owner stand out."""
    safe = escape(line, quote=False)
    return re.sub(
        r"^(Your mark is \w+\.|Mark the older \w+ trade first\.)", r"<b>\1</b>", safe
    )


def length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _coin(symbol: str) -> str:
    return symbol.removesuffix("USDT")


def _day(moment: datetime | str) -> str:
    """ "2 Jan", the owner's day."""
    return texts.at(moment)[:6].lstrip("0")


# ---- the clock ---------------------------------------------------------------------------


def new_until(key: str) -> datetime | None:
    """Until when a first message on a signal of the paper lists can still be new."""
    found = re.fullmatch(r"(?:paper|vt-ema|gold):.*?(\d{4}-\d\d-\d\dT[\d:]+Z):NEW", key)
    return None if found is None else texts.parse(found[1]) + ENTRY_AFTER


def repeated(text: str) -> str:
    """Marked as a copy, for a message that may have arrived already."""
    first, _, rest = text.partition("\n")
    return f"{first}{REPEAT_MARK}\n{rest}"


# ---- one message --------------------------------------------------------------------------


def dress(key: str, text: str) -> Dressed | None:
    """None: a message that this module does not know."""
    honest, _, rest = text.partition("\n")
    again = honest.endswith(REPEAT_MARK)
    title, *lines = rest.split("\n")
    kind = key.split(":", 1)[0]
    make = {
        "paper": _paper,
        "paper-late": _together,
        "vt-ema": _vt,
        "gold": _gold,
        "practice": _practice,
        "practice-group": _group,
        "practice-digest": _catch_up,
        "signal": _earned,
        "alert": _system,
        "summary": _morning,
        "evening": _evening,
    }.get(kind)
    try:
        made = None if make is None else make(key, title, lines)
    except (IndexError, KeyError, ValueError):
        made = None
    if made is None:
        return None
    first = made.first
    if again:
        if first.endswith(" passed"):  # "LATE, entry 13:45 passed"
            first = first[: first.rindex(" · ")] + " · LATE, possible repeat"
        else:
            first += " · possible repeat"
    whole = Dressed(
        made.level, first, honest.removesuffix(REPEAT_MARK), made.seen, made.folds
    )
    return whole if length(whole.plain) <= LIMIT else _shorter(whole)


def _shorter(made: Dressed) -> Dressed:
    """Whole lines are left out from the end of the last fold, and it says so."""
    folds = list(made.folds)
    if not folds:
        return made
    last = folds.pop()
    lines = list(last.lines)
    while lines:
        lines.pop()
        fold = Fold(last.title, [*lines, "The rest is on the desk"])
        made = Dressed(made.level, made.first, made.honest, made.seen, [*folds, fold])
        if length(made.plain) <= LIMIT:
            break
    return made


def _split(
    title: str, lines: Sequence[str], more: Sequence[str] = ()
) -> tuple[list[str], list[Fold]]:
    """(what stays in sight, the fold), each in today's order."""
    starts = (*SEEN, *more)
    seen = [line for line in lines if line.startswith(starts)]
    rest = [line for line in lines if line and not line.startswith(starts)]
    return seen, [Fold(title, rest)] if rest else []


def _paper(key: str, title: str, lines: list[str]) -> Dressed | None:
    _, member, symbol, side, close = key.split(":", 4)
    found = re.fullmatch(
        r"(.*?)(NEW|LATE, [^:]+|ENTERED|NOT TAKEN|ANSWER|ENDED|CORRECTION): .*", title
    )
    if found is None:
        return None
    before, state = found[1].strip(" .:"), found[2]
    entry = texts.clock(texts.parse(close[:20]) + ENTRY_AFTER)
    rule = texts.RULES.get(member, member)
    seen, folds = _split(
        f"{rule} · checks",
        lines,
        ("The record did not take", "The Paper record did not take", "Paper record: "),
    )
    asked = any(line.startswith(texts.ASKS) for line in lines)
    level, mark = YELLOW, []
    if state == "NEW" or state.startswith("LATE, "):
        unlikely = any(line.startswith("Probably not taken: ") for line in lines)
        if state != "NEW":
            what = f"LATE, entry {entry} passed"
            asks = f"Your mark is needed. {entry} has passed."
        elif unlikely or texts.OUTSIDE in lines or texts.NO_SUCH in lines:
            what, asks = "probably not taken", ""
            if not unlikely:  # only the 24-hour record can take it
                what = f"24-hour record, entry {entry}"
        else:
            level, what = RED, f"entry {entry}"
            asks = f"Your mark is needed. In time means before {entry}."
            if texts.AFTER_NOTE in lines:
                mark.append(f"Mark the older {_coin(symbol)} trade first.")
        if asked and asks:
            if texts.NOTES_UNREADABLE in lines:
                asks += " Your older notes can't be read just now, so look at the desk."
            mark.append(asks)
    elif state == "ENTERED":
        what = f"entered {entry}"
        if texts.NOTES_NOW not in lines and texts.NOTES_UNREADABLE not in lines:
            mark.append(f"Your mark is {'missing' if asked else 'saved'}.")
    else:
        what = {
            "NOT TAKEN": "not taken",
            "ANSWER": "answer",
            "ENDED": END,
            "CORRECTION": "correction",
        }[state]
    if before:
        mark.insert(0, before)
    first = f"PAPER · {_coin(symbol)} {SIDES[side]} · {what}"
    return Dressed(level, first, "", [*mark, *seen], folds)


def _together(key: str, title: str, lines: list[str]) -> Dressed:
    count = re.search(r"(\d+) signal", title)
    first = f"PAPER · {count[1] if count else 'some'} signals · found late"
    return Dressed(YELLOW, first, "", [title], [Fold("Signals", lines)])


def _vt(key: str, title: str, lines: list[str]) -> Dressed:
    _, symbol, side, rest = key.split(":", 3)
    at, state = rest.rsplit(":", 1)
    what = {
        "NEW": "LATE, not new" if title.startswith("LATE") else "new",
        "ENTERED": f"entered {_day(at)}",
        "ENDED": END,
        "CORRECTION": "correction",
    }[state]
    seen, folds = _split("VT-EMA daily trend · checks", lines)
    return Dressed(
        YELLOW, f"VT-EMA · {_coin(symbol)} {SIDES[side]} · {what}", "", seen, folds
    )


def _gold(key: str, title: str, lines: list[str]) -> Dressed:
    _, _, side, rest = key.split(":", 3)
    if rest.endswith(":CORRECTION"):
        first = "GOLD · correction"
    elif side == "SELL":  # this rule buys only, so it ends the buy
        first = f"GOLD {SIDES['BUY']} · 🏁 ends, first look"
    else:
        late = title.startswith("LATE")
        first = f"GOLD {SIDES['BUY']} · {'LATE, not new' if late else 'new'}"
    seen, folds = _split("S4 gold daily trend · checks", lines)
    return Dressed(YELLOW, first, "", seen, folds)


PRACTICE = {
    "NEW": "new",
    "ENTERED": "entered",
    "CLOSED": END,
    "CANCELLED": "cancelled",
}


def _practice(key: str, title: str, lines: list[str]) -> Dressed | None:
    state, _, said = title.partition(": ")
    head, rule, *more = said.split(" · ")
    side, symbol, timeframe = head.split(" ")
    what = PRACTICE[state]
    if rule.startswith("S4 "):
        first = f"GOLD {SIDES[side]} · {what}"
    else:
        first = f"PRACTICE · {_coin(symbol)} {SIDES[side]} · {what}"
        if state == "NEW" and more:
            first += f" {more[0]}"
    ends = tuple(f"{word}" for word in _ENDINGS) if state in _ENDED else ()
    seen, folds = _split(f"{rule}, {timeframe} · checks", lines, ends)
    return Dressed(
        YELLOW, first, "", [" · ".join([timeframe, rule, *more]), *seen], folds
    )


_ENDED = ("CLOSED", "CANCELLED")
_ENDINGS = (
    "target reached",
    "stop reached",
    "time limit reached",
    "a candle closed",
    "price did not",
    "price opened",
    "the stop was",
)


def _group(key: str, title: str, lines: list[str]) -> Dressed | None:
    found = re.match(r"NEW GROUP: (\d+) (LONG|SHORT) \S+ signals", title)
    if found is None:
        return None
    part = re.search(r"\((part \d+ of \d+)\)", title)
    first = f"PRACTICE · {found[1]} coins {SIDES[found[2]]} · new group"
    members = [line for line in lines if line.startswith("• ")]
    others = [line for line in lines if not line.startswith("• ")]
    return Dressed(
        YELLOW,
        first + (f", {part[1]}" if part else ""),
        "",
        [title, *others],
        [Fold("The signals", members)],
    )


def _catch_up(key: str, title: str, lines: list[str]) -> Dressed | None:
    found = re.match(r"CATCH-UP: (\d+) ", title)
    if found is None:
        return None
    first = f"PRACTICE · {found[1]} changes · found late"
    return Dressed(YELLOW, first, "", [title], [Fold("The changes", lines)])


def _earned(key: str, title: str, lines: list[str]) -> Dressed | None:
    side, symbol = title.removeprefix("Signal: ").split(" · ")[:2]
    coin = _coin(symbol.split(" ")[0])
    first = f"SIGNAL · {coin} " + (
        f"{SIDES[side]} · new" if side in SIDES else "· EXIT"
    )
    rule = [line for line in lines if line.startswith("Strategy: ")]
    rest = [line for line in lines if line not in rule]
    return Dressed(YELLOW, first, "", [*rule, title, *rest])


def _system(key: str, title: str, lines: list[str]) -> Dressed:
    kind, state = key.split(":", 2)[1], key.rsplit(":", 1)[1]
    trouble, thing = SYSTEM[kind]
    if state == "recovered":
        return Dressed(YELLOW, f"SYSTEM · working again: {thing}", "", [title, *lines])
    since = re.search(r"At close (\S+?),", title)
    first = f"SYSTEM · {trouble}"
    if kind == "DATA_STALE" and since is not None:
        first += f" since {texts.clock(since[1])}"
    return Dressed(YELLOW, first, "", [title, *lines])


def _morning(key: str, title: str, lines: list[str]) -> Dressed | None:
    day = _day(f"{key.split(':', 1)[1]}T03:00:00+00:00")
    fine = "open alerts: none" in title and "scheduler RUNNING" in title
    what = "everything is running" if fine else "not everything is running"
    return Dressed(YELLOW, f"MORNING · {day} · {what}", "", [title, *lines])


def _evening(key: str, title: str, lines: list[str]) -> Dressed | None:
    """Lines that begin with "- " go under the line before them."""
    day = _day(f"{key.split(':')[1]}T12:00:00+00:00")
    part = re.search(r", part (\d+)", title)
    bad = [line for line in lines if line.startswith("Not working now: ")]
    gap = [line for line in lines if line.startswith(SINCE)]
    level = WHITE
    if part is not None:
        first = f"EVENING · {day} · part {part[1]}"
    else:
        what = "everything is running"
        if bad:
            level = YELLOW
            one, *more = bad[0].removeprefix("Not working now: ").split(", ")
            what = f"not working: {one}" + (f" and {len(more)} more" if more else "")
        since = (
            f"since {gap[0].removeprefix(SINCE).rstrip(':').lstrip('0')} · "
            if gap
            else ""
        )
        first = f"EVENING · {day} · {since}{what}"
    seen: list[str] = [title]
    folds: list[Fold] = []
    for line in lines:
        if not line.startswith("- "):
            seen.append(line)
        elif folds and folds[-1].title == seen[-1]:
            folds[-1] = Fold(folds[-1].title, [*folds[-1].lines, line])
        else:
            folds.append(Fold(seen[-1], [line]))
    titles = {fold.title for fold in folds}
    return Dressed(
        level, first, "", [line for line in seen if line not in titles], folds
    )


SINCE = "Messages since "
