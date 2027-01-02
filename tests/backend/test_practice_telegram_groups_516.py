"""Grouped practice-signal messages and conflict lines on Telegram (#516).

``owner-answer:signal-groups-design``. SYNTHETIC signals, clock and token; a
fake transport stands in for Telegram. No network is used.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

import pytest
from test_forward_api_postgresql import fresh_database as fresh_database
from test_lineage_postgresql import database_url as database_url
from test_practice_signals_516 import D, made
from test_practice_telegram_516 import (
    MINUTE,
    Dispatch,
    Kept,
    alerts,
    stored,
    with_stores,
)
from test_signal_scheduler import Clock
from test_telegram_notifications_690 import FakeTransport
from trading_platform_api.practice_alerts import (
    GROUP_KEY,
    PRACTICE_PREFIX,
    group_texts,
)
from trading_platform_api.practice_signals.document import parse
from trading_platform_api.practice_signals.rules import Event
from trading_platform_api.practice_signals.store import PracticeStore
from trading_platform_api.telegram_levels import REPEAT_MARK

SIX = ("SOLUSDT", "XRPUSDT", "LINKUSDT", "DOGEUSDT", "ADAUSDT", "ETHUSDT")


def signal(n: int = 0, *, coin: str, side: str = "LONG", **kw: Any) -> dict[str, Any]:
    """A SYNTHETIC 4h signal; ``n`` picks the candle."""
    item = made(n, coin=coin, timeframe=kw.pop("timeframe", "4h"), **kw)
    if side == "SHORT":
        item["side"] = "SHORT"
        item["signal_id"] += "-short"
    return item


def at_birth(item: dict[str, Any]) -> Clock:
    return Clock(parse(item["created_at"]) + MINUTE)


def run(n: Any, times: int = 2) -> None:
    async def go() -> None:
        await n.recover()
        for _ in range(times):
            await n.process_practice()

    asyncio.run(go())


def test_three_or_more_new_signals_on_one_candle_are_one_message() -> None:
    group = [signal(coin=coin, stars=2) for coin in SIX]
    other_candle = signal(coin="BTCUSDT", stars=2)
    other_candle["candle_close_time"] = "2026-12-16T08:00:00Z"  # created as live
    other_side = signal(coin="BNBUSDT", side="SHORT", stars=2)
    other_timeframe = signal(coin="AVAXUSDT", timeframe="1h", stars=2)
    store = Kept(*map(stored, [*group, other_candle, other_side, other_timeframe]))
    transport, dispatch = FakeTransport(), Dispatch()
    run(alerts(store, at_birth(group[0]), dispatch, transport))

    grouped = [text for text in transport.sent if "NEW GROUP" in text]
    assert len(grouped) == 1 and len(transport.sent) == 4
    lines = grouped[0].split("\n")
    assert lines[0] == PRACTICE_PREFIX
    assert lines[1].startswith("NEW GROUP: 6 LONG 4h signals · candle close ")
    assert lines[-1] == (
        "⚠ Group: 6 LONG signals on this candle (ADAUSDT, DOGEUSDT, ETHUSDT, "
        "LINKUSDT, SOLUSDT, XRPUSDT) — they move together; treat as one trade."
    )
    assert lines[2] == (
        "• ADAUSDT · S1 Failed selling/buying at a level · v1 · ★★☆☆☆ · entry 100 · "
        "stop 98 · target 104 · R:R 2"
    )
    assert len(lines) == 2 + 6 + 1
    # The others stay one message each, unchanged.
    singles = [text for text in transport.sent if "NEW GROUP" not in text]
    assert sorted(text.split("\n")[1].split(" · ")[0] for text in singles) == [
        "NEW: LONG AVAXUSDT 1h",
        "NEW: LONG BTCUSDT 4h",
        "NEW: SHORT BNBUSDT 4h",
    ]
    # The members are never sent one by one, and the group not again.
    group_keys = {key for key, _ in dispatch.rows if key.startswith(GROUP_KEY)}
    assert len(group_keys) == 1
    run(alerts(store, at_birth(group[0]), dispatch, transport))  # a restart
    assert len(transport.sent) == 4


def test_two_on_a_candle_and_the_star_setting_come_before_grouping() -> None:
    two = [signal(coin=coin, stars=3) for coin in SIX[:2]]
    low = signal(coin=SIX[2], stars=2)  # below the setting: not sent, not counted
    transport = FakeTransport()
    store = Kept(*map(stored, [*two, low]))
    run(alerts(store, at_birth(low), Dispatch(), transport, stars=3))
    assert len(transport.sent) == 2
    assert all(text.split("\n")[1].startswith("NEW: LONG") for text in transport.sent)
    assert not any("Group" in text for text in transport.sent)


def test_a_conflict_is_said_on_the_new_signal_only_while_the_other_is_open() -> None:
    short = stored(signal(-1, coin="SOLUSDT", side="SHORT", stars=1))
    long = signal(coin="SOLUSDT", stars=2)

    class Store(Kept):
        async def changed_since(self, since: datetime) -> list[Any]:
            return [stored(long)]  # the SHORT changed long ago

    transport = FakeTransport()
    run(alerts(Store(short), at_birth(long), Dispatch(), transport))
    (text,) = transport.sent
    assert text.split("\n")[1].startswith("NEW: LONG SOLUSDT 4h")
    assert text.endswith("\n⚠ Conflict: SOLUSDT 4h also has an open SHORT.")

    # Entered (TRIGGERED) is still open; once it has ended there is no conflict.
    entered = {"state": "TRIGGERED", "occurred_at": parse(long["created_at"])}
    transport = FakeTransport()
    run(
        alerts(
            Store(stored(short.document, entered)),
            at_birth(long),
            Dispatch(),
            transport,
        )
    )
    assert "⚠ Conflict" in transport.sent[0]
    ended = {"state": "CANCELLED", "occurred_at": parse(long["created_at"])}
    transport = FakeTransport()
    run(
        alerts(
            Store(stored(short.document, ended)), at_birth(long), Dispatch(), transport
        )
    )
    assert "Conflict" not in transport.sent[0]
    # Other coin or timeframe, or the same side: no conflict either.
    for item in (
        signal(-1, coin="ETHUSDT", side="SHORT"),
        signal(-1, coin="SOLUSDT", side="SHORT", timeframe="1h"),
        signal(-1, coin="SOLUSDT"),
    ):
        transport = FakeTransport()
        run(alerts(Store(stored(item)), at_birth(long), Dispatch(), transport))
        assert "Conflict" not in transport.sent[0]


def test_a_member_in_conflict_says_so_on_its_group_line() -> None:
    short = stored(signal(-1, coin="SOLUSDT", side="SHORT"))
    group = [signal(coin=coin, stars=2) for coin in SIX[:3]]

    class Store(Kept):
        async def changed_since(self, since: datetime) -> list[Any]:
            return [stored(item) for item in group]

    transport = FakeTransport()
    run(alerts(Store(short), at_birth(group[0]), Dispatch(), transport))
    (text,) = transport.sent
    (line,) = [line for line in text.split("\n") if line.startswith("• SOLUSDT")]
    assert line.endswith(" · ⚠ Conflict: SOLUSDT 4h also has an open SHORT.")
    assert text.count("Conflict") == 1


def test_a_long_group_splits_cleanly_and_resumes_after_a_crash() -> None:
    coins = [f"C{n:02d}USDT" for n in range(60)]
    group = []
    for coin in coins:
        item = signal(coin=coin, stars=5)
        item["setup_name"] = "A deliberately long synthetic setup name " * 2
        group.append(item)
    store = Kept(*map(stored, group))

    class CrashSecond(FakeTransport):
        async def send(self, text, *, silent=False, dressed=None) -> None:
            if "(part 2 of" in text:
                raise asyncio.CancelledError  # the API stops while sending
            await super().send(text, silent=silent, dressed=dressed)

    dispatch, clock = Dispatch(), at_birth(group[0])
    first = CrashSecond()
    n = alerts(store, clock, dispatch, first)

    async def crash() -> None:
        await n.recover()
        with pytest.raises(asyncio.CancelledError):
            await n.process_practice()

    asyncio.run(crash())
    assert len(first.sent) == 1 and "(part 1 of " in first.sent[0]

    transport = FakeTransport()
    run(alerts(store, clock, dispatch, transport))
    parts = int(first.sent[0].split("(part 1 of ")[1].split(")")[0])
    # Part 2 was claimed but unconfirmed: sent once more, marked; the rest once.
    assert transport.sent[0].startswith(f"{PRACTICE_PREFIX}{REPEAT_MARK}\nNEW GROUP")
    assert parts >= 3 and len(transport.sent) == parts - 1
    every = first.sent + transport.sent
    for coin in coins:  # every member exactly once, never on its own
        assert sum(f"• {coin} ·" in text for text in every) == 1
    for text in every:
        assert len(text) + len(REPEAT_MARK) <= 4096
        assert text.rstrip().endswith("treat as one trade.")
    assert not any(text.split("\n")[1].startswith("NEW: ") for text in every)


def test_entered_closed_and_cancelled_stay_one_message_each(fresh_database) -> None:
    async def check(store: PracticeStore, dispatch: Any) -> None:
        items = [signal(coin=coin, stars=2) for coin in SIX[:4]]
        for item in items:
            await store.add_signal(item)
        clock = at_birth(items[0])
        transport = FakeTransport()
        n = alerts(store, clock, dispatch, transport)
        await n.recover()
        await n.process_practice()
        assert len(transport.sent) == 1 and "NEW GROUP: 4 LONG 4h" in transport.sent[0]
        # A restart: the group is not sent again (its members are closed).
        n = alerts(store, clock, dispatch, transport)
        await n.recover()
        await n.process_practice()
        assert len(transport.sent) == 1

        at = clock.now + MINUTE
        for item in items[:3]:
            await store.add_events(
                item["signal_id"], [Event("TRIGGERED", at, "ENTRY", D(100))], at
            )
        clock.now = at + MINUTE
        await n.process_practice()
        assert sorted(
            text.split("\n")[1].split(" · ")[0] for text in transport.sent[1:]
        ) == sorted(f"ENTERED: LONG {item['coin']} 4h" for item in items[:3])

    with_stores(fresh_database, check)


def test_one_line_too_long_for_a_message_is_cut_not_dropped() -> None:
    item = signal(coin="SOLUSDT")
    item["setup_name"] = "y" * 5000
    (change,) = [c for c in alerts_changes(item) if c.group is not None]
    texts = group_texts([change, change, change])
    assert len(texts) == 3 and all(len(text) <= 4000 for text in texts)


def alerts_changes(item: dict[str, Any]) -> list[Any]:
    from trading_platform_api.practice_alerts import signal_changes

    return signal_changes(stored(item))


def test_no_message_text_in_the_log(caplog) -> None:
    caplog.set_level(logging.DEBUG)

    class Failing(FakeTransport):
        async def send(self, text, *, silent=False, dressed=None) -> None:
            raise RuntimeError("refused")

    group = [signal(coin=coin, stars=2) for coin in SIX[:3]]
    run(alerts(Kept(*map(stored, group)), at_birth(group[0]), Dispatch(), Failing()))
    assert "SOLUSDT" not in caplog.text and "Group" not in caplog.text
