"""Practice-signal alerts and the late daily summary on Telegram (#516).

``owner-answer:practice-signal-telegram``. SYNTHETIC signals, clock and token;
a fake transport stands in for Telegram. No network is used.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_forward_api_postgresql import fresh_database as fresh_database
from test_lineage_postgresql import database_url as database_url
from test_practice_signals_516 import D, FakeSource, made, practice
from test_signal_scheduler import Clock
from test_telegram_notifications_690 import (
    CONFIG,
    FakeScheduler,
    FakeSignals,
    FakeTransport,
    MemoryDispatch,
    signal,
)
from trading_platform_api.config import (
    AppSettings,
    DeploymentEnvironment,
    OperatingMode,
)
from trading_platform_api.main import create_app
from trading_platform_api.notifications import (
    PREFIX,
    DispatchStore,
    Notifier,
    SendFailed,
)
from trading_platform_api.practice_alerts import (
    PRACTICE_PREFIX,
    S4_PREFIX,
    PracticeAlerts,
    digest,
    min_stars,
    signal_changes,
)
from trading_platform_api.practice_signals.document import parse
from trading_platform_api.practice_signals.rules import Event
from trading_platform_api.practice_signals.store import PracticeStore
from trading_platform_api.telegram_levels import REPEAT_MARK

MINUTE = timedelta(minutes=1)
ITEM = made(stars=4)
BORN = parse(ITEM["created_at"])


class Dispatch(MemoryDispatch):
    async def claim(self, key, event, text, at, covers=(), detail=None) -> bool:
        if not await super().claim(key, event, text, at):
            return False
        for covered in covers:
            self.rows[(covered, "ABANDONED")] = (None, "IN_DIGEST")
        return True


async def no_s4() -> tuple[str, list[dict[str, Any]]]:
    return "AVAILABLE", []


def alerts(
    store: Any, clock: Clock, dispatch: Any, transport: Any, *, stars=1, s4=no_s4, **kw
) -> Notifier:
    """A notifier as after an API start."""
    return Notifier(
        CONFIG,
        transport,
        dispatch,
        kw.pop("signals", FakeSignals()),
        scheduler=FakeScheduler(),
        practice=PracticeAlerts(store, stars, s4),
        clock=clock,
        sleep=clock.sleep,
    )


def with_stores(url: str, check: Any) -> None:
    """``check(practice store, dispatch store)`` on a new PostgreSQL database."""

    async def go() -> None:
        engine = create_async_engine(url, poolclass=NullPool)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            await check(PracticeStore(sessions), DispatchStore(sessions))
        finally:
            await engine.dispose()

    asyncio.run(go())


def test_each_event_is_sent_once_also_across_a_restart(fresh_database) -> None:
    async def check(store: PracticeStore, dispatch: DispatchStore) -> None:
        clock, transport = Clock(BORN + MINUTE), FakeTransport()
        n = alerts(store, clock, dispatch, transport)
        await n.recover()
        await store.add_signal(ITEM)
        await n.process_practice()
        await n.process_practice()
        assert transport.sent == [
            f"{PRACTICE_PREFIX}\n"
            "NEW: LONG BTCUSDT 1h · S1 Failed selling/buying at a level · ★★★★☆ · v1\n"
            + transport.sent[0].split("\n")[2]
            + "\nEntry 100 · stop 98 · target 104\n"
            "Reward to risk 2 before costs · costs are 8% of the risk"
        ]
        assert "waits for the entry price until" in transport.sent[0]

        name = ITEM["signal_id"]
        at = BORN + 5 * MINUTE
        await store.add_events(name, [Event("TRIGGERED", at, "ENTRY", D(100))], at)
        clock.now = at + 2 * MINUTE
        await n.process_practice()
        # A restart between two events, and again after the last one.
        n = alerts(store, clock, dispatch, transport)
        await n.recover()
        closed = Event(
            "CLOSED", at + MINUTE, "TARGET", D(104), D(2), D("1.92"), missing_minutes=3
        )
        await store.add_events(name, [closed], clock.now)
        await n.process_practice()
        n = alerts(store, clock, dispatch, transport)
        await n.recover()
        await n.process_practice()
        assert [text.split("\n")[1].split(":")[0] for text in transport.sent] == [
            "NEW",
            "ENTERED",
            "CLOSED",
        ]
        assert (
            "target reached, +1.92 R after costs (3 minutes of data missing)"
            in transport.sent[2]
        )
        for text in transport.sent:  # every message carries the whole plan
            assert text.startswith(PRACTICE_PREFIX + "\n")
            assert "★★★★☆" in text and "Entry 100 · stop 98 · target 104" in text

    with_stores(fresh_database, check)


def test_after_downtime_one_digest_and_nothing_twice(fresh_database) -> None:
    async def check(store: PracticeStore, dispatch: DispatchStore) -> None:
        for n in range(4):
            item = made(-n, stars=3, coin=("BTCUSDT", "ETHUSDT", "SOLUSDT")[n % 3])
            await store.add_signal(item)
        back = BORN + timedelta(hours=9)  # the API was down; tracking catches up
        cancelled = Event("CANCELLED", BORN + MINUTE, "STOP_TOUCHED_FIRST", D(98))
        first = made(-1, stars=3, coin="ETHUSDT")["signal_id"]
        await store.add_events(first, [cancelled], back)
        live = made(9, stars=3, coin="XRPUSDT")
        await store.add_signal(live)
        clock = Clock(parse(live["created_at"]) + MINUTE)

        class Crash(FakeTransport):
            async def send(self, text, *, silent=False, dressed=None) -> None:
                raise asyncio.CancelledError  # the API stops while sending

        n = alerts(store, clock, dispatch, Crash())
        await n.recover()
        with pytest.raises(asyncio.CancelledError):
            await n.process_practice()

        transport = FakeTransport()
        n = alerts(store, clock, dispatch, transport)
        await n.recover()
        await n.process_practice()
        caught_up, new = transport.sent
        assert caught_up.startswith(f"{PRACTICE_PREFIX}{REPEAT_MARK}\nCATCH-UP: 4 ")
        assert caught_up.count("•") == 4
        assert "ETHUSDT" in caught_up
        assert "the stop was touched before the entry" in caught_up
        assert "NEW: LONG XRPUSDT" in new
        await n.process_practice()
        assert len(transport.sent) == 2

    with_stores(fresh_database, check)


def test_the_longest_digest_fits_in_one_telegram_message() -> None:
    changes = []
    for n in range(60):
        item = made(n, stars=5, coin="DOGEUSDT", timeframe="15m")
        item["side"] = "SHORT"
        at = BORN + n * MINUTE
        closed = {
            "state": "CLOSED",
            "reason": "TIME_EXIT",
            "occurred_at": at,
            "recorded_at": at,
            "net_r": "-10.08",
            "missing_minutes": 1440,
        }
        changes.append(signal_changes(stored(item, closed))[-1])
    text = digest(changes)
    assert "CATCH-UP: 60 " in text and "The latest 20:" in text
    assert text.count("•") == 20 and len(text) < 4096


class Kept:
    def __init__(self, *items: Any) -> None:
        self.items = list(items)

    async def changed_since(self, since: datetime) -> list[Any]:
        return self.items

    async def unfinished(self) -> list[Any]:
        return [
            item
            for item in self.items
            if not {"CLOSED", "CANCELLED"} & {e["state"] for e in item.events}
        ]


def stored(item: dict[str, Any], *events: dict[str, Any]) -> Any:
    from trading_platform_api.practice_signals.store import Stored

    return Stored(item, list(events))


def test_the_star_setting_and_s4() -> None:
    assert min_stars({}) == (1, None)
    assert min_stars({"TELEGRAM_PRACTICE_MIN_STARS": "4"}) == (4, None)
    assert min_stars({"TELEGRAM_PRACTICE_MIN_STARS": "off"})[0] is None
    assert min_stars({"TELEGRAM_PRACTICE_MIN_STARS": "9"}) == (
        None,
        "PRACTICE_MIN_STARS_INVALID",
    )
    item = {
        "signal_id": "s4",
        "setup": "S4",
        "setup_name": "EMA cross (gold)",
        "coin": "XAUUSDT",
        "timeframe": "1d",
        "side": "LONG",
        "plan": {"entry": "4100.5", "stop": None, "target_text": "exit by rule"},
        "costs": {"round_trip_percent": "0.3"},
        "outcome": {
            "at": "2026-12-12T00:00:00Z",
            "price": "4182.5",
            "net_return_percent": "1.7",
        },
    }
    running = {**item, "signal_id": "open", "outcome": None}

    async def s4() -> tuple[str, list[dict[str, Any]]]:
        return "AVAILABLE", [item, running]

    transport, clock = FakeTransport(), Clock(datetime(2026, 12, 13, 5, tzinfo=UTC))
    low = made(stars=3)
    low["created_at"] = "2026-12-13T04:59:00Z"
    n = alerts(Kept(stored(low)), clock, Dispatch(), transport, stars=4, s4=s4)

    async def twice() -> None:
        await n.recover()
        await n.process_practice()
        await n.process_practice()

    asyncio.run(twice())
    assert len(transport.sent) == 1  # no 3-star signal; S4's entry is sent by #690
    assert transport.sent[0].startswith(f"{S4_PREFIX}\nCLOSED: LONG XAUUSDT 1d · S4")
    assert "return +1.70% after costs" in transport.sent[0]
    assert "★" not in transport.sent[0]


def test_practice_trouble_never_reaches_the_engine_or_other_messages(caplog) -> None:
    class Broken:
        async def changed_since(self, since: datetime) -> list[Any]:
            raise ConnectionError("SECRET-MESSAGE-TEXT")

    caplog.set_level(logging.DEBUG)
    clock = Clock(datetime(2026, 12, 12, 3, 0, 20, tzinfo=UTC))
    transport = FakeTransport()
    n = alerts(
        Broken(), clock, Dispatch(), transport, signals=FakeSignals([signal("BUY")])
    )

    async def all_of_it() -> None:
        await n.recover()
        await n.process_practice()
        await n.process([], [])
        assert await n.summary_if_due() is True

    asyncio.run(all_of_it())
    assert transport.sent[0].startswith(f"{PREFIX}\nSignal: BUY")
    assert transport.sent[1].endswith("Practice signals in 24 h: could not be read.")

    # While a practice message waits for its retries, an earned signal goes out.
    live = made(stars=2)
    live["created_at"] = "2026-12-12T03:00:00Z"
    order: list[str] = []

    class Slow:
        async def send(self, text, *, silent=False, dressed=None) -> None:
            order.append(text.split("\n")[0])
            if text.startswith(PRACTICE_PREFIX):
                raise SendFailed("HTTP_429")

    async def waits(_: float) -> None:
        await asyncio.sleep(0.01)

    n = alerts(
        Kept(stored(live)),
        clock,
        Dispatch(),
        Slow(),
        signals=FakeSignals([signal("SELL")]),
    )
    n.sleep = waits

    async def together() -> None:
        await n.recover()
        n.after_practice()
        await asyncio.sleep(0.005)
        n.after_practice()  # still sending: nothing is started twice
        await n.process([], [])
        await asyncio.gather(*n._tasks)

    asyncio.run(together())
    assert order == [PRACTICE_PREFIX, PREFIX, PRACTICE_PREFIX, PRACTICE_PREFIX]
    assert n.status()["last_failure"] == "HTTP_429"
    assert "BTCUSDT" not in caplog.text  # no message text in the log

    class Raises:
        def after_practice(self) -> None:
            raise RuntimeError("notifier down")

    engine = practice(FakeSource({}), clock.now)[0]
    engine.notifier = Raises()
    ran: list[int] = []

    async def work() -> None:
        ran.append(1)

    asyncio.run(engine._safely(work))
    assert ran == [1]


def test_the_api_connects_the_engine_and_the_notifier(
    fresh_database, monkeypatch
) -> None:
    for name, value in {
        "DATABASE_URL": fresh_database,
        "TRADING_PLATFORM_SIGNAL_SCHEDULER": "enabled",
        "TRADING_PLATFORM_PRACTICE_SIGNALS": "enabled",
        "TELEGRAM_NOTIFICATIONS": "enabled",
        "TELEGRAM_BOT_TOKEN": CONFIG.token,
        "TELEGRAM_CHAT_ID": CONFIG.chat_id,
    }.items():
        monkeypatch.setenv(name, value)
    settings = AppSettings(
        environment=DeploymentEnvironment.DEV, mode=OperatingMode.RESEARCH
    )

    def connected(**env: str) -> tuple[bool, dict[str, Any]]:
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        state = create_app(settings).state
        assert state.practice_loop is None or (
            state.practice_loop.notifier is state.notifier
        )
        assert state.signal_scheduler.notifier is state.notifier  # as before
        status = state.notifier.status()["practice_signals"]
        return state.notifier.practice is not None, status

    on = {"enabled": True, "reason": None, "min_stars": 1}
    assert connected() == (True, on)
    for env, reason in (
        ({"TELEGRAM_PRACTICE_MIN_STARS": "six"}, "PRACTICE_MIN_STARS_INVALID"),
        ({"TELEGRAM_PRACTICE_MIN_STARS": "off"}, "PRACTICE_ALERTS_TURNED_OFF"),
        (
            {
                "TELEGRAM_PRACTICE_MIN_STARS": "",
                "TRADING_PLATFORM_PRACTICE_SIGNALS": "disabled",
            },
            "PRACTICE_SIGNALS_NOT_ENABLED",
        ),
    ):
        off = {"enabled": False, "reason": reason, "min_stars": None}
        assert connected(**env) == (False, off)


def test_a_missed_daily_summary_is_sent_once_marked_late() -> None:
    dispatch, transport = Dispatch(), FakeTransport()
    start = datetime(2026, 12, 19, 15, 31, tzinfo=UTC)
    ended = {
        "state": "CLOSED",
        "reason": "STOP",
        "occurred_at": start - timedelta(hours=2),
        "recorded_at": start,
        "net_r": "-1.08",
        "missing_minutes": 0,
    }
    young = made()
    young["created_at"] = "2026-12-19T13:00:00Z"
    kept = Kept(stored(young, ended))

    def boot(at: datetime) -> Notifier:
        return alerts(kept, Clock(at), dispatch, transport)

    # Turned on for the first time after 03:00: nothing was missed.
    assert asyncio.run(boot(start - timedelta(days=1)).summary_if_due()) is False
    asyncio.run(dispatch.claim("summary:2026-12-18", "CLAIMED", "x", start))

    n = boot(start)
    assert asyncio.run(n.summary_if_due()) is True
    assert asyncio.run(n.summary_if_due()) is False
    assert asyncio.run(boot(start + timedelta(hours=1)).summary_if_due()) is False
    # Still the same one the next night, before 03:00; then the normal one.
    assert asyncio.run(boot(start + timedelta(hours=11)).summary_if_due()) is False
    assert asyncio.run(boot(start + timedelta(hours=12)).summary_if_due()) is True
    assert transport.sent[0].startswith(
        f"{PREFIX}\nDaily summary 2026-12-19 (late: due 2026-12-19 03:00 UTC, "
        "sent 2026-12-19 15:31 UTC): "
    )
    assert transport.sent[0].endswith(
        "\nPractice signals in 24 h (not validated): 1 new · 0 entered · 1 closed "
        "(-1.08 R after costs) · 0 cancelled."
    )
    assert transport.sent[1].startswith(f"{PREFIX}\nDaily summary 2026-12-20: ")
    # Down for two days: one summary, for the latest time that was missed.
    assert asyncio.run(boot(start + timedelta(days=3)).summary_if_due()) is True
    assert "2026-12-22 (late" in transport.sent[2]
