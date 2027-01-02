"""What the phone is told about ``all-hours-paper-record-v1`` (#516), beside the words of
the running paper record in ``paper_texts``. Only words; the figures come from the
record's own filter. No sum of results stands in any of them."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from trading_platform_api import paper_texts as texts
from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.all_hours_record import SENTENCES
from trading_platform_api.research.all_hours_shown import (
    HELD_BACK,
    NOTICE,
    key_of,
    line_of,
)
from trading_platform_api.research.all_hours_shown import SENTENCES as BY_RULE
from trading_platform_api.research.futures_data import HOUR_MS

Json = Mapping[str, Any]
TITLE = "24-hour record"
NO_ANSWER = f"{TITLE}: no answer yet"
AFTER_LINE = f"{TITLE}: after your note"
NONE_ENDED = f"{TITLE}: no trade of it ended at this time"
END_NOT_KNOWN = f"{TITLE}: its ends are not known yet"
OUTSIDE = texts.OUTSIDE
HOLDS = {"t1-4h": ah.TEN, "r2-1h": 24, "t3-4h": 48}  # hours
MORE_REASONS = {
    ah.NO_MORE: "the account takes no new trades",
    ah.PASSED: "the price had already passed its stop level",
}
FIGURES = {
    "ema20": "EMA20",
    "ema50": "EMA50",
    "atr": "ATR",
    "day_average": "day average",
    "distance_in_atr": "distance in ATR",
    "ema200_slope": "slope of EMA200",
    "adx_before": "ADX before",
    "adx": "ADX",
    "plus_di": "+DI",
    "minus_di": "-DI",
}


def legend(accounts: Mapping[str, Any]) -> str:
    said = "A all hours, B 08:30 to 22:30"
    return said + ("; T1 at all hours: C 10 days, D 30 days" if "C" in accounts else "")


def _marked(body: Json) -> list[str | None]:
    return [
        "It is not proven that this was worked out in time"
        if body["time_not_proven"]
        else None
    ]


def begins(body: Json | None) -> str:
    """ "LATE: " or "REBUILT: ", for a signal that was never a chance in time."""
    word = None if body is None else body["begins_with"]
    return "" if word is None else f"{word.upper()}: "


def _rule_figures(page: Json) -> str:
    known = {k: v for k, v in (page.get("values") or {}).items() if v is not None}
    said = ", ".join(f"{FIGURES.get(k, k)} {v}" for k, v in known.items())
    return f"The rule looked at: {said or 'not known'}"


def limits(found: Mapping[str, str], before: str) -> str:
    """``found``: by account, when its time is up at the latest."""
    by_time: dict[str, list[str]] = {}
    for name, at in found.items():
        by_time.setdefault(at, []).append(name)
    said = [f"{texts.at(at)} in {', '.join(names)}" for at, names in by_time.items()]
    return f"{before}: {'; '.join(said)}"


def planned(name: str) -> str:
    """When its time is up at the latest, by the fixed terms alone."""
    member, _, _, now = key_of(name)
    accounts = {"A": ah.ALL_HOURS, "B": ah.HIS_HOURS}
    if member == "t1-4h":
        accounts |= {"C": ah.ALL_HOURS, "D": ah.ALL_HOURS}
    found = {}
    for account, clock in accounts.items():
        hours = ah.THIRTY if account == "D" else HOLDS[member]
        due = now + ah.ENTRY_DELAY + hours * HOUR_MS
        found[account] = rec._iso_ms(clock.first(due))
    return limits(found, "Planned time limit")


def new_lines(name: str) -> list[str]:
    """Added to the running record's NEW message."""
    member = name.split(":", 1)[0]
    return [
        NOTICE,
        f"{TITLE}: not decided yet either",
        planned(name),
        *(SENTENCES[key] for key in BY_RULE[member]),
    ]


def new_text(
    body: Json,
    *,
    hide: str | None,
    others: Sequence[str] | None,
    late: bool,
    paper: str,
) -> str:
    """When this record has the signal first; at night it always has. ``paper``: what is
    known of the running record. Only a signal it may still take asks for a note."""
    about, page = body["about"], body["page"]
    shown = None if hide or not page or "costs" not in page else page
    figures = texts._figures(about, "about ", body["coin"]) if about else None
    if shown is not None and figures is None:
        figures = texts._information(shown, body["coin"])
    return texts.message(
        ("LATE, sent after the planned entry: " if late else "NEW: ")
        + texts.name(body),
        f"List: Paper record and {TITLE}. Closed {texts.at(body['signal_at'])}",
        NOTICE,
        *_marked(body),
        f"Planned entry {texts.clock(body['entry_at'])}. A second message says which "
        "accounts took it",
        paper,
        f"{TITLE}: not decided yet",
        f"Probably not taken in A: {texts.reason(body['likely_reason'])}"
        if not hide and body["likely_reason"]
        else None,
        hide or figures,
        planned(body["signal_id"]),
        None if shown is None else _rule_figures(shown),
        None if shown is None else texts._evidence(shown),
        None if shown is None else texts.event_line(shown["event_risk"]),
        texts.others_line(others),
        *(SENTENCES[key] for key in BY_RULE[body["member_key"]]),
        texts.ASKS if paper == texts.UNDECIDED else None,
    )


def taken_nowhere(body: Json) -> bool:
    """Every account's answer can be seen, and none took it."""
    return all(one.get("taken") is False for one in body["accounts"].values())


def answer_lines(body: Json, exact: Json | None = None) -> list[str | None]:
    """``exact``: the running record's figures, when they already stand there."""
    accounts = body["accounts"]
    said = {
        name: one
        if one.get("reason") is None
        else {
            **one,
            "reason": MORE_REASONS.get(one["reason"]) or texts.reason(one["reason"]),
        }
        for name, one in accounts.items()
    }
    keys = ("entry_price", "stop_price", "size_usdt", "risk_usdt")
    by_figures: dict[tuple[str, ...], list[str]] = {}
    for name, one in accounts.items():
        if one.get("taken"):
            by_figures.setdefault(tuple(one[key] for key in keys), []).append(name)
    there = None if exact is None else tuple(exact[key] for key in keys)
    lines: list[str | None] = [line_of(said), legend(accounts)]
    for figures, names in by_figures.items():
        if figures != there:
            made = dict(zip(keys, figures, strict=True))
            lines.append(
                f"In {', '.join(names)}: {texts._figures(made, '', body['coin'])}"
            )
    until = {n: x["time_limit_at"] for n, x in accounts.items() if x.get("taken")}
    return [*lines, limits(until, "Time limit") if until else None, *_marked(body)]


def answer_text(body: Json, paper: str) -> str:
    """This record's answer without the running record's. ``paper``: what is known there."""
    return texts.message(
        f"{begins(body)}ANSWER: {texts.name(body)}",
        f"List: {TITLE}. Closed {texts.at(body['signal_at'])}",
        NOTICE,
        paper,
        *answer_lines(body),
    )


def corrected_text(body: Json) -> str:
    return texts.message(
        f"{begins(body)}CORRECTION: {texts.name(body)}",
        f"List: {TITLE}. Closed {texts.at(body['signal_at'])}",
        "A candle came in late, and the accounts were counted again. This answer counts",
        *answer_lines(body),
    )


def end_lines(body: Json) -> list[str]:
    return [
        f"{TITLE}, account {name}: {one['result_after_costs_1_5x_usdt']} USDT after 1.5 "
        f"times the costs. Exit {one['exit_price']}: "
        f"{texts.ENDINGS.get(one['exit_reason'], one['exit_reason'])}"
        for name, one in body["accounts"].items()
    ]


def ended_text(body: Json, held_back: bool) -> str:
    return texts.message(
        (f"{HELD_BACK[0].upper()}{HELD_BACK[1:]}. " if held_back else "")
        + f"{begins(body)}ENDED: {texts.name(body)}",
        f"List: {TITLE}. Signal {texts.at(body['signal_at'])}, "
        f"ended {texts.at(body['ended_at'])}",
        NOTICE,
        *end_lines(body),
        *_marked(body),
    )


def afterwards_text(count: int) -> str:
    return texts.message(
        f"{count} signal{'s were' if count != 1 else ' was'} worked out afterwards, "
        "see the screen",
        f"List: {TITLE}. Nothing in it is new",
    )


def joined(text: str, first: str, lines: Sequence[str | None]) -> str:
    """The running record's message with this record's lines under its head."""
    head, title, place, *rest = text.split("\n")
    place = place.replace("Paper record.", f"Paper record and {TITLE}.", 1)
    return texts.message(first + title, place, *lines, *rest)
