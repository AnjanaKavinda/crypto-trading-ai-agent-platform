"""What the phone is told about practice signals (#516).

``owner-answer:practice-signal-telegram``. One message per stored event of a
practice signal: new, entered, closed (R after costs) or cancelled (and why).
Times are the owner's (Colombo). Entered, closed and cancelled, and whatever is found
late, are not sent alone when there is an evening summary: they stand in it.
This module only reads stored records and writes text; ``notifications.py``
claims, sends and recovers, exactly as for its other messages.

- **After downtime, one digest.** Tracking catches up from public candles and
  finds changes that happened long ago. Whatever is more than 15 minutes old
  when it is first seen goes into a single digest, never one message each.
- **Only changes recorded in the last 26 hours** are looked at, so turning
  this on does not replay the history.
- **S4 (the gold EMA cross)** is a research signal: the earned-signal message
  already reports its entry. Only its result is added here, without stars.
- **Groups and conflicts** (``owner-answer:signal-groups-design``). Three or
  more NEW signals with the same side, timeframe and candle close (any coins)
  go out as one message that says to treat them as one trade. A NEW signal
  whose coin and timeframe already has an open (ACTIVE or TRIGGERED) signal
  the other way says so. Display only: no rule, star or outcome changes.

One-way and read-only: no order, no account, no reply is ever read.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from trading_platform_api.paper_texts import at as colombo
from trading_platform_api.practice_signals.document import number, parse

MIN_STARS_ENV = "TELEGRAM_PRACTICE_MIN_STARS"
PRACTICE_PREFIX = "Practice — not validated · not an order"
S4_PREFIX = "Forward testing — not proven · not an order"
KEY = "practice:"
DIGEST_KEY = "practice-digest:"
GROUP_KEY = "practice-group:"
GROUP_MIN = 3  # this many NEW signals on one candle are one trade
# Telegram's limit is 4096 characters; room is kept for "(possible repeat)".
MESSAGE_LIMIT = 4000
LIVE = timedelta(minutes=15)
WINDOW = timedelta(hours=26)
DIGEST_LINES = 20  # the longest lines still fit Telegram's 4096 characters

REASONS = {
    "TARGET": "target reached",
    "STOP": "stop reached",
    "TIME_EXIT": "time limit reached",
    "CLOSED_THROUGH_LEVEL": "a candle closed through the cancel price",
    "NOT_ENTERED_IN_TIME": "price did not reach the entry in time",
    "OPENED_BEYOND_TARGET": "price opened beyond the target",
    "STOP_TOUCHED_FIRST": "the stop was touched before the entry",
}
# S4 comes as the practice list shows it: (status, items).
S4Reader = Callable[[], Awaitable[tuple[str, list[dict[str, Any]]]]]


def min_stars(env: Mapping[str, str]) -> tuple[int | None, str | None]:
    """(1 to 5, None), or (None, why practice alerts are off)."""
    text = env.get(MIN_STARS_ENV, "").strip() or "1"
    if text == "off":
        return None, "PRACTICE_ALERTS_TURNED_OFF"
    if text not in {"1", "2", "3", "4", "5"}:
        return None, "PRACTICE_MIN_STARS_INVALID"
    return int(text), None


@dataclass(frozen=True)
class Change:
    """One thing that happened to one signal."""

    key: str
    at: datetime  # when it happened; the digest rule is about this
    text: str
    line: str  # the same, as one line of a digest
    # A NEW signal only: (side, timeframe, candle close), its coin, and its line
    # in a group message.
    group: tuple[str, str, datetime] | None = None
    coin: str = ""
    member: str = ""
    # Only for the record: in the evening summary, when there is one, and not alone.
    hold: bool = False

    @property
    def held_line(self) -> str:
        return f"- {colombo(self.at)} {self.line}"


def _r(value: str | None) -> str:
    return "not known" if value is None else f"{Decimal(value):+.2f} R"


def _version(document: Mapping[str, Any]) -> str:
    """The rules version, short: "v1", "v2"."""
    return str(document["rules_version"]).rpartition("-")[2]


def _head(document: Mapping[str, Any]) -> str:
    stars = int(document["strength"]["stars"])
    return (
        f"{document['side']} {document['coin']} {document['timeframe']} · "
        f"{document['setup']} {document['setup_name']} · {'★' * stars}{'☆' * (5 - stars)}"
        f" · {_version(document)}"
    )


def _plan(document: Mapping[str, Any]) -> str:
    plan, costs = document["plan"], document["costs"]
    return (
        f"Entry {plan['entry']} · stop {plan['stop']} · target {plan['target']}\n"
        f"Reward to risk {plan['reward_to_risk']} before costs · costs are "
        f"{Decimal(costs['share_of_risk_percent']):.0f}% of the risk"
        + "".join(
            f"\n{document[name]}"
            for name in ("target_note", "break_even_note")
            if document.get(name)
        )
    )


def _result(event: Mapping[str, Any]) -> str:
    reason = REASONS.get(event["reason"], event["reason"])
    if event["state"] == "CANCELLED":
        return reason
    missing = event.get("missing_minutes") or 0
    return f"{reason}, {_r(event['net_r'])} after costs" + (
        f" ({missing} minutes of data missing)" if missing else ""
    )


_OPPOSITE = {"LONG": "SHORT", "SHORT": "LONG"}


def conflict_line(
    document: Mapping[str, Any], open_sides: Collection[tuple[str, str, str]]
) -> str | None:
    """The warning when this coin and timeframe has an open signal the other way."""
    coin, timeframe = document["coin"], document["timeframe"]
    other = _OPPOSITE.get(document["side"])
    if other is None or (coin, timeframe, other) not in open_sides:
        return None
    return f"⚠ Conflict: {coin} {timeframe} also has an open {other}."


def _member(document: Mapping[str, Any], conflict: str | None) -> str:
    plan, stars = document["plan"], int(document["strength"]["stars"])
    return (
        f"• {document['coin']} · {document['setup']} {document['setup_name']} · "
        f"{_version(document)} · {'★' * stars}{'☆' * (5 - stars)} · entry {plan['entry']} · stop "
        f"{plan['stop']} · target {plan['target']} · R:R {plan['reward_to_risk']}"
        + (f" · {conflict}" if conflict else "")
    )


def signal_changes(stored: Any, conflict: str | None = None) -> list[Change]:
    """Every event of one S1 to S3 signal, oldest first. ``conflict`` is added
    to the NEW message only."""
    document = stored.document
    name, head, plan = document["signal_id"], _head(document), _plan(document)
    created = parse(document["created_at"])
    close = parse(document["candle_close_time"])

    def change(state: str, at: datetime, title: str, detail: str) -> Change:
        return Change(
            f"{KEY}{name}:{state}",
            at,
            f"{PRACTICE_PREFIX}\n{title}: {head}\n{detail}\n{plan}",
            f"{title}: {head}" + (f" · {detail}" if state in _ENDED else ""),
            hold=state != "ACTIVE",
        )

    new = change(
        "ACTIVE",
        created,
        "NEW",
        f"Candle close {colombo(close)} · waits for "
        f"the entry price until {colombo(parse(document['expires_at']))}",
    )
    found = [
        replace(
            new,
            text=new.text + (f"\n{conflict}" if conflict else ""),
            group=(document["side"], document["timeframe"], close),
            coin=document["coin"],
            member=_member(document, conflict),
        )
    ]
    for event in stored.events:
        state, at = event["state"], event["occurred_at"]
        detail = (
            f"Entry price reached at {colombo(at)}"
            if state == "TRIGGERED"
            else _result(event)
        )
        found.append(change(state, at, _TITLES.get(state, state), detail))
    return found


_ENDED = {"CLOSED", "CANCELLED"}
_TITLES = {"TRIGGERED": "ENTERED", "CLOSED": "CLOSED", "CANCELLED": "CANCELLED"}


def s4_result(item: Mapping[str, Any], now: datetime) -> Change | None:
    """The result of one S4 signal. Its outcome is worked out by the daily check,
    long after the exit, so it counts as happening when it is first seen."""
    outcome = item["outcome"]
    if outcome is None or outcome["at"] is None:
        return None
    exited = parse(outcome["at"])
    percent = outcome["net_return_percent"]
    result = "not known" if percent is None else f"{Decimal(percent):+.2f}%"
    plan = item["plan"]
    entry, stop, price = (
        "not recorded" if value is None else number(Decimal(value))
        for value in (plan["entry"], plan["stop"], outcome["price"])
    )
    text = (
        f"{S4_PREFIX}\nCLOSED: {item['side']} {item['coin']} {item['timeframe']} · "
        f"{item['setup']} {item['setup_name']}\n"
        f"Exit {colombo(exited)} at {price} · return {result} after costs\n"
        f"Entry {entry} · stop {stop} · target: {plan['target_text']}\n"
        f"Round-trip costs {item['costs']['round_trip_percent']}%"
    )
    return Change(f"{KEY}{item['signal_id']}:CLOSED", now, text, text)


def groups(changes: Sequence[Change]) -> list[list[Change]]:
    """NEW signals sharing side, timeframe and candle close, GROUP_MIN or more."""
    found: dict[tuple[str, str, datetime], list[Change]] = {}
    for item in changes:
        if item.group is not None:
            found.setdefault(item.group, []).append(item)
    return [
        sorted(members, key=lambda item: (item.coin, item.key))
        for _, members in sorted(found.items(), key=lambda pair: pair[0][::-1])
        if len(members) >= GROUP_MIN
    ]


def group_texts(members: Sequence[Change]) -> list[str]:
    """One message for a group; split by whole lines if it would not fit."""
    side, timeframe, close = members[0].group or ("", "", members[0].at)
    coins = ", ".join(item.coin for item in members)
    head = (
        f"NEW GROUP: {len(members)} {side} {timeframe} signals · candle close "
        f"{colombo(close)}"
    )
    warning = (
        f"⚠ Group: {len(members)} {side} signals on this candle ({coins}) — they "
        "move together; treat as one trade."
    )

    def text(lines: Sequence[str], part: str) -> str:
        return "\n".join([PRACTICE_PREFIX, head + part, *lines, warning])

    room = MESSAGE_LIMIT - len(text([], " (part 99 of 99)"))
    parts: list[list[str]] = [[]]
    used = 0
    for item in members:
        line = item.member[: room - 1]  # never longer than one message
        if parts[-1] and used + 1 + len(line) > room:
            parts.append([])
            used = 0
        parts[-1].append(line)
        used += 1 + len(line)
    if len(parts) == 1:
        return [text(parts[0], "")]
    return [
        text(lines, f" (part {n} of {len(parts)})") for n, lines in enumerate(parts, 1)
    ]


def digest(changes: Sequence[Change]) -> str:
    """One message for everything that happened while nothing could be sent."""
    ordered = sorted(changes, key=lambda item: item.at)
    shown = ordered[-DIGEST_LINES:]
    lines = [
        PRACTICE_PREFIX,
        f"CATCH-UP: {len(ordered)} practice-signal change(s) from "
        f"{colombo(ordered[0].at)} to {colombo(ordered[-1].at)}, found late, for "
        "example after the PC or the API was down.",
    ]
    if len(shown) < len(ordered):
        lines.append(f"The latest {len(shown)}:")
    lines += [f"• {colombo(item.at)} {item.line}" for item in shown]
    return "\n".join(lines)


class PracticeAlerts:
    def __init__(self, store: Any, stars: int, s4: S4Reader) -> None:
        self.store, self.stars, self.s4 = store, stars, s4

    async def changes(self, now: datetime) -> list[Change]:
        """Changes recorded in the window, oldest first; sent or not."""
        since = now - WINDOW
        found: list[Change] = []
        open_sides: set[tuple[str, str, str]] | None = None
        for stored in await self.store.changed_since(since):
            if stored.document["strength"]["stars"] < self.stars:
                continue
            recorded = {
                "ACTIVE": parse(stored.document["created_at"]),
                **{event["state"]: event["recorded_at"] for event in stored.events},
            }
            conflict = None
            if recorded["ACTIVE"] >= since:  # its NEW message is in the window
                if open_sides is None:  # every open signal, whatever its stars
                    open_sides = {
                        (
                            item.document["coin"],
                            item.document["timeframe"],
                            item.document["side"],
                        )
                        for item in await self.store.unfinished()
                    }
                conflict = conflict_line(stored.document, open_sides)
            found += [
                item
                for item in signal_changes(stored, conflict)
                if recorded[item.key.rpartition(":")[2]] >= since
            ]
        _, items = await self.s4()
        for item in items:
            result = s4_result(item, now)
            if result is not None and parse(item["outcome"]["at"]) >= (
                now - timedelta(days=7)
            ):
                found.append(result)
        return sorted(found, key=lambda item: item.at)

    async def summary_line(self, now: datetime) -> str:
        """What happened in the last 24 hours, whatever the star setting."""
        since = now - timedelta(days=1)
        counts: Counter[str] = Counter()
        total = Decimal(0)
        for stored in await self.store.changed_since(since):
            if parse(stored.document["created_at"]) >= since:
                counts["new"] += 1
            for event in stored.events:
                if event["occurred_at"] >= since:
                    counts[event["state"]] += 1
                    if event["state"] == "CLOSED" and event["net_r"] is not None:
                        total += Decimal(event["net_r"])
        closed = f"{counts['CLOSED']} closed" + (
            f" ({total:+.2f} R after costs)" if counts["CLOSED"] else ""
        )
        return (
            f"Practice signals in 24 h (not validated): {counts['new']} new · "
            f"{counts['TRIGGERED']} entered · {closed} · "
            f"{counts['CANCELLED']} cancelled."
        )
