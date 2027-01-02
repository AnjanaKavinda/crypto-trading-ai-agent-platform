"""What the phone is told about the paper lists (#516, ``TELEGRAM_SIGNAL_LISTS``).

Only words, no reading and no sending (``paper_messages.py`` does that). Times are the
owner's (Colombo). Five rules stand above every message:

- NEW and ENTERED never carry a result or a sum of results, only how many paper trades
  have finished.
- **Figures after your note.** While an open paper trade waits for the owner's note, no
  message on that coin shows a price, a figure made from one, or evidence that could
  tell how the trade is doing (``hide``).
- While his note is missing, NEW and ENTERED carry what the note card of the desk shows:
  why the rule spoke, with its own figures at the close, and the rule's old result.
- What was found late says so and is never called new.
- Before the entry the figures are "about", and the record has not decided yet.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from trading_platform_api.research.all_hours_record import SENTENCES

PAPER_PREFIX = "PAPER ONLY. Not proven, not an order."
MESSAGE_LIMIT = 4000  # Telegram's is 4096; room for "(possible repeat)"
COLOMBO = timedelta(hours=5, minutes=30)
AFTER_NOTE = (
    "Figures after your note: an open paper trade in this coin still waits for it."
)
NOTES_UNREADABLE = "Figures after your note. Your notes cannot be read now."
NOTES_NOW = "Your notes cannot be read now"
ASKS = "Your note counts only if you save it before the trade ends"
OUTSIDE = "Paper record: not taken, the signal came outside 08:30 to 22:30"
UNDECIDED = "Paper record: not decided yet"
NO_SUCH = "Paper record: its check of this close is done and has no such new signal"
NOT_KNOWN = (
    "Figures after your note. It is not known now which paper trades in this coin "
    "still wait for it."
)
RULES = {
    "t1-4h": "T1 new trend, 4h",
    "r2-1h": "R2 back to the average, 1h",
    "t3-4h": "T3 strong trend, 4h",
}
# Decimals of a price, as on the desk (``signal-pages.mjs``).
DECIMALS = {
    "BTCUSDT": 1,
    "ETHUSDT": 2,
    "SOLUSDT": 2,
    "BNBUSDT": 2,
    "XRPUSDT": 4,
    "ADAUSDT": 4,
    "DOGEUSDT": 5,
}
SIDES = {"long": "BUY", "short": "SELL"}
REASONS = {
    "the signal is outside his hours": "the signal came outside 08:30 to 22:30",
    "the entry is outside his hours": "the entry fell outside 08:30 to 22:30",
    "a trade was open": "this rule already had a trade in this coin",
    "under the exchange's minimum": "too small for the exchange's minimum order",
    "over 2% at risk on this side": "over 2% at risk on one side",
    "over 100% of the book in open positions": "over 100% of the account in open trades",
    "no candle at the entry": "no price at the entry",
    "no ATR yet": "not enough prices yet to work out the stop",
    "too late for this hold": "too late for the rule's holding time",
}
ENDINGS = {
    "stop": "the stop was hit",
    "time": "its time was up",
    "own exit": "the trend turned",
    "group stop": "safety stop",
    "discontinued": "ended by your decision",
}


def parse(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def at(moment: datetime | str) -> str:
    """ "31 Dec 13:30", the owner's time."""
    known = parse(moment) if isinstance(moment, str) else moment.astimezone(UTC)
    return (known + COLOMBO).strftime("%d %b %H:%M")


def clock(moment: datetime | str) -> str:
    return at(moment)[-5:]


def lasted(time: timedelta) -> str:
    minutes = int(time.total_seconds() // 60)
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest} min" if hours else f"{rest} min"


def late_line(close: datetime, found: datetime) -> str:
    return (
        f"LATE: found {at(found)}, {lasted(found - close)} after the close. "
        "Do not read it as new."
    )


def message(*lines: str | None) -> str:
    whole = "\n".join([PAPER_PREFIX, *(line for line in lines if line)])
    return whole[:MESSAGE_LIMIT]


def not_new(text: str) -> str:
    """A first message that goes out only after the planned entry."""
    first, _, rest = text.partition("\n")
    if rest.startswith("NEW: "):
        rest = "LATE, not new any more: " + rest.removeprefix("NEW: ")
    return f"{first}\n{rest}"


def event_line(risk: Mapping[str, Any]) -> str:
    if risk["status"] != "KNOWN":
        return "Event risk: not known"
    event = risk["event"]
    if event is None:
        return f"Event risk: no big event in the {risk['hours']} hours after it"
    return f"Event risk: {event['name']} at {at(event['at'])}"


# ---- the paper record --------------------------------------------------------------------


def name(one: Mapping[str, Any]) -> str:
    rule = RULES.get(one["member_key"], one["member_key"])
    return f"{SIDES[one['side']]} {one['coin']}, {rule}"


def reason(text: str | None) -> str:
    return REASONS.get(text or "", text or "reason not given")


def far(entry: str, stop: str) -> str:
    share = abs(Decimal(stop) / Decimal(entry) - 1) * 100
    return f"{share:.1f}% away"


def price(coin: str, value: Any) -> str:
    """With the coin's decimals; a value with fewer stays as it is."""
    places, known = DECIMALS.get(coin), Decimal(value)
    if places is None or -int(known.as_tuple().exponent) <= places:
        return str(value)
    return f"{known:.{places}f}"


def why(one: Mapping[str, Any], page: Mapping[str, Any]) -> str:
    """The rule in plain words, with its own values at the signal's close."""
    values, close = page.get("values") or {}, page.get("signal_close")
    coin, up = one["coin"], one["side"] == "long"
    hopes = f"The rule expects a {'rise' if up else 'fall'}."
    try:
        if one["member_key"].startswith("r2-"):
            moves = abs(Decimal(values["distance_in_atr"]))
            return (
                f"Why: the 1-hour candle closed at {price(coin, close)}. That is "
                f"{moves:.1f} hourly moves {'below' if up else 'above'} the average "
                f"price of the day, {price(coin, values['day_average'])}. The rule "
                f"{'buys' if up else 'sells'} when it is more than 2. It expects the "
                f"price to come back {'up' if up else 'down'}."
            )
        if one["member_key"].startswith("t1-"):
            fast, slow = (price(coin, values[name]) for name in ("ema20", "ema50"))
            return (
                f"Why: the fast average price (EMA20, {fast}) crossed "
                f"{'above' if up else 'below'} the slow one (EMA50, {slow}) at this "
                f"4-hour candle. {hopes}"
            )
        before, now = Decimal(values["adx_before"]), Decimal(values["adx"])
        sides = [Decimal(values[name]) for name in ("plus_di", "minus_di")]
        leads = "up" if sides[0] > sides[1] else "down"
        return (
            f"Why: the trend strength (ADX) rose from {before:.2f} to {now:.2f}. The "
            f"rule needs a rise above 25. The {leads} side leads, {max(sides):.0f} "
            f"against {min(sides):.0f}. {hopes}"
        )
    except (KeyError, TypeError, ArithmeticError):
        return "Why: the rule's own figures are not known now"


def old_result(one: Mapping[str, Any]) -> str:
    """The approved sentence, word for word."""
    return SENTENCES[one["member_key"].split("-", 1)[0].upper()]


def _figures(figures: Mapping[str, str], about: str, coin: str = "") -> str:
    entry, stop = figures["entry_price"], figures["stop_price"]
    return (
        f"Entry {about}{price(coin, entry)}. Stop {about}{price(coin, stop)}, "
        f"{far(entry, stop)}\n"
        f"Paper size {about}{figures['size_usdt']} USDT. "
        f"Loss at the stop {about}{figures['risk_usdt']} USDT before costs"
    )


def _evidence(page: Mapping[str, Any]) -> str:
    share = page["costs"]["share_of_risk_percent"]
    lines = [
        "Costs in and out: "
        + (f"about {share}% of that loss" if share is not None else "not known")
    ]
    strength = page["strength"]
    if strength["status"] == "SCORED":
        lines.append(
            f"Signal points {strength['points']} of {strength['out_of']}. "
            "They are not a win chance"
        )
        words = {"YES": "yes", "NO": "no", "NOT_KNOWN": "not known"}
        titles = {"costs": "costs", "trend": "trend", "event_risk": "event risk"}
        lines += [
            f"- {titles[key]}: {words[part['state']]}. {part['reason']}"
            for key, part in strength["parts"].items()
            if part["state"] in words and key in titles
        ]
    return "\n".join(lines)


def finished_line(count: int) -> str:
    return (
        f"{count} finished trades so far. The record is judged only after 24 months, "
        "not before."
    )


def others_line(others: Sequence[str] | None) -> str:
    if others is None:
        return "Other open signals in this coin: not known now"
    return "Other open signals in this coin: " + (", ".join(others) or "none")


def _closed(one: Mapping[str, Any], found: datetime) -> str:
    return f"List: Paper record. Closed {at(one['signal_at'])}, found {clock(found)}"


def new_text(
    one: Mapping[str, Any],
    page: Mapping[str, Any],
    *,
    found: datetime,
    hide: str | None,
    others: Sequence[str] | None,
    count: int,
    note: bool,
    late: bool = False,
    old: bool = True,
) -> str:
    """Before the entry. ``late``: the words for when it arrives after the entry time.
    ``old``: false when the 24-hour record's lines below bring the old result."""
    about = one["about"]
    return message(
        ("LATE, sent after the planned entry: " if late else "NEW: ") + name(one),
        _closed(one, found),
        None if hide or note else why(one, page),
        f"Planned entry {clock(one['entry_at'])}. The record has not taken it yet: that "
        f"is known at {clock(one['exact_at'])}, and a second message says it",
        f"Probably not taken: {reason(one['likely_reason'])}"
        if about is None
        else None,
        hide
        or (
            _figures(about, "about ", one["coin"])
            if about
            else _information(page, one["coin"])
        ),
        None if hide else _evidence(page),
        event_line(page["event_risk"]),
        old_result(one) if old and not note else None,
        others_line(others),
        finished_line(count),
        None if note else ASKS,
    )


def entered_text(
    one: Mapping[str, Any],
    page: Mapping[str, Any],
    *,
    found: datetime,
    first: str | None,
    hide: str | None,
    others: Sequence[str] | None,
    count: int,
    note: bool,
    record: str = "The record",
    unread: bool = False,
) -> str:
    """The record took it. ``first``: what went wrong with the first message, or None
    when it reached Telegram before the planned entry. ``unread``: the notes cannot be
    read, so it is not known whether there is one."""
    costs = page["costs_usdt"]
    return message(
        f"ENTERED: {name(one)}",
        _closed(one, found),
        first,
        None if hide or note else why(one, page),
        f"{record} took this trade at {clock(one['entry_at'])}. The figures are exact",
        hide or _figures(one, "", one["coin"]),
        NOTES_NOW if unread and not hide else None,
        None
        if hide or costs is None
        else f"Costs in and out about {costs['round_trip']} USDT",
        _evidence(page) if (first or not note) and not hide else None,
        event_line(page["event_risk"]) if first or not note else None,
        None if note else old_result(one),
        others_line(others),
        finished_line(count),
        None if note else ASKS,
    )


def _information(page: Mapping[str, Any], coin: str = "") -> str | None:
    known = page.get("for_information")
    if not known:
        return None
    stop = known["stop_price"]
    return (
        f"For information: price at the close {price(coin, known['entry_price'])}, "
        + ("stop not known" if stop is None else f"stop would be {price(coin, stop)}")
    )


def not_taken_text(
    one: Mapping[str, Any],
    page: Mapping[str, Any],
    *,
    found: datetime,
    first: str | None,
    told: bool,
    hide: str | None,
    others: Sequence[str] | None,
    title: str = "NOT TAKEN",
    record: str = "The record",
) -> str:
    """The record did not take it. ``told``: a first message was sent before."""
    return message(
        f"{title}: {name(one)}",
        _closed(one, found),
        first,
        f"{record} did not take it: {reason(one['reason'])}",
        hide or _information(page, one["coin"]),
        None if told or hide else _evidence(page),
        None if told else event_line(page["event_risk"]),
        None if told else others_line(others),
    )


def not_taken_line(one: Mapping[str, Any]) -> str:
    return f"- {at(one['signal_at'])} {name(one)}: {reason(one['reason'])}"


def not_taken_together(lines: Sequence[str], found: datetime) -> str:
    """Several signals that were found late and not taken, in one message."""
    shown = list(lines[-20:])
    return message(
        f"LATE, found together {at(found)}: {len(lines)} signals the paper record did "
        "not take. None of them is new",
        None if len(shown) == len(lines) else f"The latest {len(shown)}:",
        *shown,
        "Their pages in the Paper record show more",
    )


RESULT = "Result "


def result_line(end: Mapping[str, Any]) -> str:
    return (
        f"{RESULT}{end['result_usdt']} USDT after 1.5 times the costs. "
        f"Exit {end['exit_price']} at {at(end['exit_at'])}: "
        f"{ENDINGS.get(end['exit_reason'], end['exit_reason'])}"
    )


HIDDEN_RESULT = (
    "No result in this message: another open paper trade in this coin may still wait "
    "for your note. No later message brings it, the desk shows it"
)


def ended_text(
    one: Mapping[str, Any],
    end: Mapping[str, Any],
    *,
    found: datetime,
    first: str | None,
    hide: str | None,
    count: int,
) -> str:
    """``hide``: then nothing says when or how it ended, also not that it was found
    late: that alone can tell a stop from an end by time."""
    ended = parse(end["exit_at"])
    late = found - ended > timedelta(minutes=45)
    return message(
        f"ENDED: {name(one)}",
        f"List: Paper record. Signal {at(one['signal_at'])}, entry {at(one['entry_at'])}",
        first,
        f"Found {clock(found)}"
        if hide
        else f"LATE: found {at(found)}, {lasted(found - ended)} after the end"
        if late
        else None,
        HIDDEN_RESULT if hide else result_line(end),
        None if hide else _figures(one, "", one["coin"]),
        "This is the API's own look. If the daily record differs, a correction follows",
        finished_line(count),
    )


def correction_text(
    signal: str, one: Mapping[str, Any] | None, line: str | None, hide: str | None
) -> str:
    """``line``: the record's own result; None: it has no such ended trade."""
    said = signal if one is None else name(one)
    return message(
        f"CORRECTION: {said}",
        f"Signal {at(signal.split(':', 3)[3])}. The daily record differs from the "
        "message on its end. The record counts",
        hide
        and HIDDEN_RESULT
        or line
        or "The record does not show this trade as ended",
    )


# ---- VT-EMA and gold -----------------------------------------------------------------------


def _averages(page: Mapping[str, Any]) -> str:
    return (
        f"Averages of the daily closes: EMA20 {page['ema20']}, EMA50 {page['ema50']}\n"
        f"Costs in and out {page['costs']['round_trip_percent']}% of the position\n"
        "Signal points: not scored, this rule has no stop and no level"
    )


def vt_new_text(
    coin: str,
    side: str,
    close: datetime,
    page: Mapping[str, Any],
    *,
    found: datetime,
    late: bool,
    hide: str | None,
    others: Sequence[str] | None,
) -> str:
    return message(
        ("LATE, not new any more: " if late else "NEW: ")
        + f"{SIDES[side]} {coin}, VT-EMA daily trend, 1d",
        f"List: VT-EMA paper record. Closed {at(close)}, found {clock(found)}",
        late_line(close, found) if late else None,
        f"First look: the direction turns to {side}. The daily record decides, and a "
        "second message says its exact figures",
        hide
        or f"Entry about {page['last_close']}, the last close. It has no stop: it "
        "stays until the direction turns\n"
        f"Paper size about {page['part_of_account_percent']}% of its paper account",
        None if hide else _averages(page),
        event_line(page["event_risk"]),
        others_line(others),
        "The record is judged not before 12 months and 10 changes of direction",
    )


def vt_entered_text(
    coin: str, side: str, held: Mapping[str, Any], hide: str | None
) -> str:
    return message(
        f"ENTERED: {SIDES[side]} {coin}, VT-EMA daily trend, 1d",
        f"List: VT-EMA paper record. In this position since {at(held['entry_date'])}",
        "The daily record has it now. The figures are exact",
        hide or f"Entry {held['entry_price']}. It has no stop",
        "The record is judged not before 12 months and 10 changes of direction",
    )


VT_HOW = {
    "DIRECTION_CHANGE": "the direction turned",
    "LIQUIDATION": "liquidation",
    "RECORD_STOPPED": "the record stopped",
}


def vt_ended_text(coin: str, row: Mapping[str, Any], hide: str | None) -> str:
    return message(
        f"ENDED: {SIDES[row['side']]} {coin}, VT-EMA daily trend, 1d",
        f"List: VT-EMA paper record. From {at(row['opened_at'])}"
        + (
            ""
            if hide
            else f" to {at(row['closed_at'])}: "
            f"{VT_HOW.get(row['closed_by'], row['closed_by'])}"
        ),
        HIDDEN_RESULT
        if hide
        else f"{RESULT}{row['result_usdt']} USDT after costs. "
        f"Average entry {row['average_entry_price']}, exit {row['exit_price']}",
        "The record is judged not before 12 months and 10 changes of direction",
    )


def gold_new_text(
    side: str,
    close: datetime,
    price: str,
    page: Mapping[str, Any],
    *,
    found: datetime,
    late: bool,
) -> str:
    said = "BUY" if side == "BUY" else "SELL, the gold trade ends"
    return message(
        ("LATE, not new any more: " if late else "NEW: ")
        + f"{said}, XAUUSDT, S4 gold daily trend, 1d",
        f"List: gold forward test. Closed {at(close)}, found {clock(found)}",
        late_line(close, found) if late else None,
        "First look. The daily check at 07:40 decides; a correction follows if it differs",
        f"{'Entry' if side == 'BUY' else 'Exit'} about {price}, the last close. "
        "It has no fixed stop: it ends by its rule",
        _averages(page),
        event_line(page["event_risk"]),
        "This rule buys only. It is still in its forward test",
    )


def look_correction_text(what: str, close: datetime) -> str:
    return message(
        f"CORRECTION: {what}",
        f"Close {at(close)}. The first look said a signal. The daily record does not "
        "have it. The record counts",
    )


# ---- the evening ---------------------------------------------------------------------------


PARTS = 3  # messages of one summary
ROOM = 3700  # of Telegram's 4096, in UTF-16 units; the first line comes on top


def evening_texts(
    due: datetime,
    late: datetime | None,
    since: datetime | None,
    counts: Mapping[str, tuple[int, int]],
    checked_to: str | None,
    problems: Sequence[str],
    held: Sequence[tuple[str, Sequence[str]]] | None,
) -> list[str]:
    """The evening sign that the laptop and the API run, in up to ``PARTS`` messages.
    ``since``: the last summary, when it is more than a day old. ``held``: by title, the
    lines that come only here, each list with its newest first."""
    title = f"Evening summary {at(due)}"
    sent = [
        f"{name}: {sent} sent" + (f", {failed} FAILED" if failed else "")
        for name, (sent, failed) in counts.items()
    ]
    messages = (
        f"Messages since {at(since)}:" if since else "Messages in the last 24 hours:"
    )
    parts = [
        [
            title
            + (f", LATE: sent {at(late)}" if late else "")
            + ". The laptop and the API are running",
            messages if sent else "No paper list is switched on",
            *sent,
            "Paper record checked up to "
            + (at(checked_to) if checked_to else "no close since the start of the API"),
            *([f"Not working now: {', '.join(problems)}"] if problems else []),
            *(f"{name}: {len(lines)}" for name, lines in held or () if not lines),
        ]
    ]
    used, left = _size(parts[0]), 0
    for name, lines in held or ():
        head = f"{name}: {len(lines)}"
        for n, whole in enumerate(lines):
            line = whole[:400]
            more = ([head] if n == 0 else []) + [line]
            if used + _size(more) > ROOM:
                if len(parts) == PARTS:
                    left += len(lines) - n
                    break
                parts.append([f"{title}, part {len(parts) + 1}"])
                more = [head if n == 0 else f"{name}, going on", line]
                used = _size(parts[-1])
            parts[-1] += more
            used += _size(more)
    if left:
        parts[-1].append(f"And {left} more, on the desk")
    if len(parts) > 1:
        parts[0].append(f"{GOES_ON}{len(parts) - 1}")
    return ["\n".join([PAPER_PREFIX, *lines]) for lines in parts]


GOES_ON = "More messages of this summary: "


def _size(lines: Sequence[str]) -> int:
    return sum(len(line.encode("utf-16-le")) // 2 + 1 for line in lines)
