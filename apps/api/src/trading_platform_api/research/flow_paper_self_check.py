"""``order-flow-paper-v1``: the self-check, on MADE-UP data only.

One failed break of the previous day's low with the prices of the text's example, for
the engine in one piece and for one that is saved and loaded at every minute. Both must
give the same facts, and the target must pay what the text says.
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

from trading_platform_api.research.flow_paper_engine import Engine, Fact, Settings
from trading_platform_api.research.flow_paper_events import (
    DAY,
    MINUTE,
    SECOND,
    TRADES,
    Change,
    Clock,
    Event,
    Gap,
    OrderRules,
    Picture,
    Trade,
)
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
START = 20_000 * DAY  # any day that is no first of a month
MID = D(90_010)
BREAK = 30  # minutes after midnight
FIRST = START - DAY - MINUTE


def _events() -> Iterator[Event]:
    """Made up: a level day, then a break of its low that fails, then a rise."""
    number, change = 0, 99
    yield Gap(TRADES, FIRST, FIRST, "NO_EARLIER_TRADE")
    yield Picture(
        100,
        FIRST,
        tuple((str(MID - k), "5") for k in range(1, 400)),
        tuple((str(MID + k), "5") for k in range(0, 400)),
    )
    for minute in range(24 * 60 + BREAK + 9):
        at = FIRST + minute * MINUTE
        since = minute - 24 * 60 - 1 - BREAK
        prices = {
            0: ("89985", "89980", "89990"),
            1: ("89990", "89981", "89988"),
            2: ("89995", "89998", "90001"),
        }.get(since, ("90000", "90005", "90010"))
        if since > 6:
            prices = ("90900", "91500", "91500")
        size = D(5) if since == 1 else D(1)
        for k, price in enumerate(prices):
            number += 1
            moment = at + (10_000 if since > 6 else 100) + k * 100
            yield Trade(number, number, number, D(price), size, moment, True)
        for moment in (at + 50, at + 2_900, at + 30_500, at + 57 * SECOND):
            if since > 6:
                break  # no book at the end: its cost is assumed
            change += 1
            yield Change(change, change, change - 1, moment, (), ())
        if 3 <= since <= 6:  # for the entries after 2 and 30 seconds
            for second in (2, 30):
                number += 1
                when = at + second * SECOND + 1_000
                yield Trade(number, number, number, MID - 10, D(1), when, True)
        yield Clock(at + MINUTE)


def _ordered() -> list[Event]:
    found = list(_events())
    return found[:2] + sorted(
        found[2:],
        key=lambda e: (e.at, 0 if isinstance(e, Clock) else 1),  # type: ignore[union-attr]
    )


def _run(events: list[Event], saved_each_minute: bool) -> list[Fact]:
    engine = Engine("BTCUSDT", Settings(START, START + 5 * DAY))
    engine.take(OrderRules("made up", D("0.1"), D("0.001"), D("0.001"), D(100)))
    facts: list[Fact] = []
    for event in events:
        facts += engine.take(event)
        if saved_each_minute and isinstance(event, Clock) and event.at >= START:
            engine = Engine.load(engine.save())
    return facts


def self_check() -> str:
    events = _ordered()
    facts = _run(events, False)
    if facts != _run(events, True):
        raise ReadOnlyError("SELF_CHECK_FAILED: a restart changes the facts")
    signals = [f for f in facts if f["kind"] == "signal"]
    ends = {
        (f["delay"], f["stop_kind"]): f["result_1_5x"]
        for f in facts
        if f["kind"] == "exit"
    }
    if [s["flag"] for s in signals] != ["yes"] or ends.get((120, "close")) != "6.11136":
        raise ReadOnlyError("SELF_CHECK_FAILED: the example of the text")
    return (
        "self-check on made-up data passed: one failed break, target +6.11 USDT as in"
        " the text, the same after a restart at every minute"
    )
