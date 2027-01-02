"""Focused tests for one-way Telegram notifications (#690).

Everything here is SYNTHETIC: the signals, runs, clock, token and chat id are
invented, and a fake transport stands in for Telegram. No network is used.
"""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.error
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text as sql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_forward_api_postgresql import fresh_database as fresh_database
from test_lineage_postgresql import database_url as database_url
from test_signal_scheduler import Clock, FakeEngine, FakeSpot, scheduler
from trading_platform_api import notifications
from trading_platform_api.notifications import (
    PREFIX,
    DispatchStore,
    Notifier,
    SendFailed,
    TelegramConfig,
    TelegramTransport,
    disabled_status,
    earned,
    send_test_message,
    telegram_config,
)
from trading_platform_api.research.__main__ import main as research_main
from trading_platform_api.telegram_levels import REPEAT_MARK

# SYNTHETIC credentials: shaped like real ones, valid for nothing.
# Built at run time so no token-shaped literal sits in the repository.
TOKEN = ":".join(("123456789", "SYNTHETIC" + "-token-" + "not-real" + "-0123456789"))
CHAT = "-1001234567890"
CONFIG = TelegramConfig(token=TOKEN, chat_id=CHAT)
ORIGIN = "http://127.0.0.1:5173"
NOW = datetime(2026, 12, 12, 4, 0, 40, tzinfo=UTC)


def signal(side: str = "BUY", stage: str = "FORWARD_TESTING", **kw: Any) -> Any:
    """A SYNTHETIC stored C-110 signal (only the fields the notifier reads)."""
    values = {
        "signal_id": uuid4(),
        "side": side,
        "validation_stage": stage,
        "market": "spot",
        "symbol": "BTCUSDT",
        "timeframe": "4h",
        "candle_close_time": datetime(2026, 12, 12, 4, tzinfo=UTC),
        "strategy_id": "trend-daily-regime",
        "strategy_version": "1",
        "indicator_values": (SimpleNamespace(name="close", value="101234.5"),),
    }
    values.update(kw)
    return SimpleNamespace(**values)


@dataclass
class FakeTransport:
    """Stands in for Telegram; ``failures`` errors are raised first."""

    failures: list[Exception] = field(default_factory=list)
    sent: list[str] = field(default_factory=list)
    attempts: int = 0
    looks: list[tuple[str, bool]] = field(default_factory=list)  # as seen, has a sound

    async def send(self, text, *, silent=False, dressed=None) -> None:
        self.attempts += 1
        if self.failures:
            raise self.failures.pop(0)
        self.sent.append(text)
        self.looks.append((text if dressed is None else dressed.plain, not silent))


@dataclass
class MemoryDispatch:
    """In-memory stand-in for ``notification_dispatches`` (same rules)."""

    rows: dict[tuple[str, str], tuple[str | None, str | None]] = field(
        default_factory=dict
    )

    async def claim(self, key, event, text, at, detail=None) -> bool:
        if (key, event) in self.rows:
            return False
        self.rows[(key, event)] = (text, None)
        return True

    async def record(self, key, event, at, detail=None) -> None:
        self.rows.setdefault((key, event), (None, detail))

    async def known(self, keys, events=None) -> set[str]:
        return {
            key
            for key, event in self.rows
            if key in set(keys) and (events is None or event in events)
        }

    async def since(self, at):
        result: dict[str, dict[str, str | None]] = {}
        for (key, event), (text, _) in self.rows.items():
            result.setdefault(key, {})[event] = text
        return {k: v for k, v in result.items() if "CLAIMED" in v}

    def events(self, key: str) -> set[str]:
        return {event for k, event in self.rows if k == key}


@dataclass
class FakeSignals:
    items: list[Any] = field(default_factory=list)

    async def created_since(self, since, limit):
        return self.items[:limit]


@dataclass
class FakeScheduler:
    next_due_close: datetime | None = datetime(2026, 12, 12, 8, tzinfo=UTC)

    def health(self):
        return "RUNNING", None


def notifier(
    transport=None, dispatch=None, signals=None, clock=None, scheduler_=None
) -> tuple[Notifier, Clock]:
    clock = clock or Clock(NOW)
    built = Notifier(
        CONFIG,
        transport or FakeTransport(),
        dispatch if dispatch is not None else MemoryDispatch(),
        signals or FakeSignals(),
        origin=ORIGIN,
        scheduler=scheduler_ or FakeScheduler(),
        clock=clock,
        sleep=clock.sleep,
    )
    return built, clock


def close_run(engine: dict | None = None, **kw: Any) -> dict[str, Any]:
    run = {
        "kind": "CLOSE",
        "candle_close_time": "2026-12-12T04:00:00Z",
        "started_at": "2026-12-12T04:00:30Z",
        "refresh_failed": [],
        "engine": {"items": 4, "statuses": {"STORED": 4}, "stale": 0}
        if engine is None
        else engine,
    }
    run.update(kw)
    return run


async def started(n: Notifier) -> Notifier:
    await n.recover()
    return n


# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("side", "stage", "expected"),
    [
        ("BUY", "FORWARD_TESTING", True),
        ("SELL", "FORWARD_PASS", True),
        ("EXIT", "FORWARD_TESTING", True),
        ("NO_TRADE", "FORWARD_PASS", False),
        ("BUY", "NOT_VALIDATED", False),
        ("BUY", "FAIL", False),
    ],
)
def test_earned_is_forward_testing_or_better_with_a_side(side, stage, expected):
    assert earned(signal(side, stage)) is expected


def test_config_is_off_by_default_and_explains_why() -> None:
    assert telegram_config({}) == (None, "NOTIFICATIONS_NOT_ENABLED")
    on = {"TELEGRAM_NOTIFICATIONS": "enabled"}
    assert telegram_config(on)[1] == "TELEGRAM_BOT_TOKEN_MISSING"
    assert telegram_config({**on, "TELEGRAM_BOT_TOKEN": "x"})[1] == (
        "TELEGRAM_BOT_TOKEN_INVALID"
    )
    assert telegram_config({**on, "TELEGRAM_BOT_TOKEN": TOKEN})[1] == (
        "TELEGRAM_CHAT_ID_MISSING"
    )
    full = {**on, "TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT}
    config, reason = telegram_config(full)
    assert reason is None and config is not None
    assert config.summary_at.isoformat() == "03:00:00"
    assert telegram_config({**full, "TELEGRAM_DAILY_SUMMARY_UTC": "25:00"})[1] == (
        "DAILY_SUMMARY_TIME_INVALID"
    )
    assert TOKEN not in repr(config) and TOKEN not in repr(TelegramTransport(config))


def test_earned_signals_are_sent_once_across_a_restart() -> None:
    buy = signal("BUY")
    stored = FakeSignals(
        [
            buy,
            signal("NO_TRADE", "FORWARD_PASS"),
            signal("BUY", "NOT_VALIDATED"),
            signal("SELL", "FAIL"),
        ]
    )
    dispatch, transport = MemoryDispatch(), FakeTransport()
    first, _ = notifier(transport, dispatch, stored)
    asyncio.run(started(first))
    asyncio.run(first.process([close_run()], []))
    asyncio.run(first.process([close_run()], []))
    assert len(transport.sent) == 1
    text = transport.sent[0]
    assert text.startswith(PREFIX + "\n")
    assert "Signal: BUY · BTCUSDT Spot · 4h" in text
    assert "Candle close: 2026-12-12 04:00 UTC · close 101234.5" in text
    assert "trend-daily-regime v1 · stage FORWARD_TESTING" in text
    assert f"{ORIGIN}/?instrument=BTC-USDT-SPOT&timeframe=4h#charts" in text
    # Restart: a new notifier on the same record sends nothing again.
    again, _ = notifier(transport, dispatch, stored)
    asyncio.run(started(again))
    asyncio.run(again.process([close_run()], []))
    assert len(transport.sent) == 1
    assert dispatch.events(f"signal:{buy.signal_id}") == {"CLAIMED", "SENT"}


def test_a_failed_send_is_retried_then_recorded_and_never_raises() -> None:
    transport = FakeTransport(failures=[SendFailed("HTTP_502")] * 3)
    dispatch = MemoryDispatch()
    n, clock = notifier(transport, dispatch, FakeSignals([signal("EXIT")]))
    asyncio.run(started(n))
    asyncio.run(n.process([close_run()], []))
    assert transport.attempts == 3 and transport.sent == []
    assert clock.slept == [10.0, 60.0]
    key = next(k for k, _ in dispatch.rows)
    assert dispatch.events(key) == {"CLAIMED", "FAILED"}
    assert dispatch.rows[(key, "FAILED")][1] == "HTTP_502"
    assert n.status()["failed"] == 1


def test_a_notifier_failure_never_fails_or_changes_a_scheduler_run() -> None:
    clock = Clock(datetime(2026, 12, 12, 4, 0, 31, tzinfo=UTC))
    run_scheduler = scheduler(clock, FakeSpot(), FakeEngine(), timeframes=("4h",))

    class Broken:
        def after_tick(self, runs, missed):
            raise RuntimeError("notifier down")

    run_scheduler.notifier = Broken()
    cursor = asyncio.run(run_scheduler.tick(datetime(2026, 12, 12, 3, 59, tzinfo=UTC)))
    assert cursor > datetime(2026, 12, 12, 4, tzinfo=UTC)
    assert run_scheduler.runs[0]["status"] == "OK"


def test_the_scheduler_hands_each_new_run_and_missed_close_to_the_notifier():
    clock = Clock(datetime(2026, 12, 12, 4, 0, 31, tzinfo=UTC))
    run_scheduler = scheduler(clock, FakeSpot(), FakeEngine(), timeframes=("4h",))
    seen: list[tuple[list, list]] = []
    run_scheduler.notifier = SimpleNamespace(
        after_tick=lambda runs, missed: seen.append((runs, missed))
    )
    asyncio.run(run_scheduler.tick(datetime(2026, 12, 12, 3, 59, tzinfo=UTC)))
    assert len(seen) == 1 and seen[0][0][0]["kind"] == "CLOSE" and seen[0][1] == []
    assert seen[0][0][0]["engine"]["stale"] == 0
    # A wake long after a close: the missed close is handed over as a gap.
    clock.now = datetime(2026, 12, 12, 9, 0, 0, tzinfo=UTC)
    asyncio.run(run_scheduler.tick(datetime(2026, 12, 12, 4, 1, tzinfo=UTC)))
    assert [gap["reason"] for gap in seen[-1][1]] == ["MISSED_CLOSE"]


def test_alerts_are_sent_once_per_incident_with_a_recovered_message() -> None:
    transport = FakeTransport()
    n, clock = notifier(transport)
    asyncio.run(started(n))
    failed = close_run({"error": "OperationalError"})
    asyncio.run(n.process([failed], []))
    asyncio.run(n.process([failed], []))
    assert len(transport.sent) == 1
    assert transport.sent[0].startswith(f"{PREFIX}\nALERT: engine run failed.")
    clock.now += timedelta(hours=4)
    asyncio.run(n.process([close_run()], []))
    assert transport.sent[1].startswith(f"{PREFIX}\nRECOVERED: engine run failed")
    # Stale data and a scheduler gap are incidents too.
    stale = close_run({"items": 4, "statuses": {"STORED": 4}, "stale": 2})
    gap = {"candle_close_time": "2026-12-12T08:00:00Z", "reason": "MISSED_CLOSE"}
    asyncio.run(n.process([stale], [gap]))
    assert "ALERT: scheduler gap. 1 close(s) missed" in transport.sent[2]
    assert "ALERT: data stale or unavailable. At close" in transport.sent[3]
    assert n.status()["open_alerts"] == ["DATA_STALE", "SCHEDULER_GAP"]
    asyncio.run(n.process([close_run()], []))
    assert sum("RECOVERED" in text for text in transport.sent) == 3
    assert n.status()["open_alerts"] == []


def test_after_a_crash_an_unconfirmed_signal_or_alert_is_resent_once_marked() -> None:
    """owner-answer:notifications-build: once, "(possible repeat)", never again;
    an unconfirmed summary too (owner-answer:telegram-levels-build)."""
    dispatch = MemoryDispatch()
    text = f"{PREFIX}\nSignal: BUY · BTCUSDT Spot · 4h"
    alert = f"{PREFIX}\nALERT: engine run failed. x"
    asyncio.run(dispatch.claim("signal:a", "CLAIMED", text, NOW))
    asyncio.run(dispatch.claim("alert:ENGINE_FAILED:t:open", "CLAIMED", alert, NOW))
    asyncio.run(dispatch.claim("summary:2026-12-11", "CLAIMED", f"{PREFIX}\nx", NOW))
    transport = FakeTransport()
    n, _ = notifier(transport, dispatch)
    asyncio.run(n.recover())
    assert sorted(transport.sent) == sorted(
        [
            f"{PREFIX}{REPEAT_MARK}\nSignal: BUY · BTCUSDT Spot · 4h",
            f"{PREFIX}{REPEAT_MARK}\nALERT: engine run failed. x",
            f"{PREFIX}{REPEAT_MARK}\nx",
        ]
    )
    assert dispatch.events("signal:a") == {"CLAIMED", "REPEAT_CLAIMED", "REPEAT_SENT"}
    assert "REPEAT_SENT" in dispatch.events("summary:2026-12-11")
    # Another restart: nothing more.
    again, _ = notifier(transport, dispatch)
    asyncio.run(again.recover())
    assert len(transport.sent) == 3
    # A repeat that was itself unconfirmed is never sent again.
    asyncio.run(dispatch.claim("signal:b", "CLAIMED", text, NOW))
    asyncio.run(dispatch.claim("signal:b", "REPEAT_CLAIMED", text, NOW))
    third, _ = notifier(transport, dispatch)
    asyncio.run(third.recover())
    assert len(transport.sent) == 3
    assert "ABANDONED" in dispatch.events("signal:b")


def test_the_daily_summary_is_sent_once_at_its_time_only() -> None:
    transport = FakeTransport()
    stored = FakeSignals([signal("NO_TRADE", "FORWARD_PASS") for _ in range(5)])
    early = Clock(datetime(2026, 12, 12, 2, 59, tzinfo=UTC))
    n, clock = notifier(transport, signals=stored, clock=early)
    asyncio.run(started(n))
    assert asyncio.run(n.summary_if_due()) is False
    clock.now = datetime(2026, 12, 12, 3, 0, 20, tzinfo=UTC)
    assert asyncio.run(n.summary_if_due()) is True
    assert asyncio.run(n.summary_if_due()) is False
    assert transport.sent == [
        f"{PREFIX}\nDaily summary 2026-12-12: All quiet: 5 signals in 24 h, all "
        "NO_TRADE; scheduler RUNNING; open alerts: none; next close "
        "2026-12-12 08:00 UTC."
    ]
    # More than an hour late (e.g. the PC was asleep): no summary that day.
    late, _ = notifier(transport, clock=Clock(datetime(2026, 12, 13, 4, 1, tzinfo=UTC)))
    assert asyncio.run(late.summary_if_due()) is False


def test_the_token_never_appears_in_logs_errors_or_status(caplog, monkeypatch):
    def refuse(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, TOKEN, {}, None)

    monkeypatch.setattr(notifications.urllib.request, "urlopen", refuse)
    transport = TelegramTransport(CONFIG)
    with pytest.raises(SendFailed) as failed:
        asyncio.run(transport.send("hi"))
    assert failed.value.code == "HTTP_401" and TOKEN not in str(failed.value)
    assert failed.value.__cause__ is None and failed.value.__suppress_context__
    caplog.set_level(logging.DEBUG)
    dispatch = MemoryDispatch()
    leaky = FakeTransport(failures=[SendFailed(f"bad {TOKEN}")] * 3)
    n, _ = notifier(leaky, dispatch, FakeSignals([signal("BUY")]))
    asyncio.run(started(n))
    asyncio.run(n.process([close_run()], []))
    logged = " ".join(
        f"{record.getMessage()} {record.__dict__}" for record in caplog.records
    )
    assert TOKEN not in logged
    assert TOKEN not in json.dumps(
        [list(k) + list(v) for k, v in dispatch.rows.items()]
    )
    assert TOKEN not in json.dumps(n.status())
    assert TOKEN not in json.dumps(disabled_status("TELEGRAM_CHAT_ID_MISSING"))


def test_notify_test_command(monkeypatch, capsys) -> None:
    for name in ("TELEGRAM_NOTIFICATIONS", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(name, raising=False)
    assert research_main(["notify-test"]) == 2
    assert capsys.readouterr().out.strip() == "NOT_SENT NOTIFICATIONS_NOT_ENABLED"
    monkeypatch.setenv("TELEGRAM_NOTIFICATIONS", "enabled")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", CHAT)
    sent: list[str] = []

    async def fake_send(self, text):
        sent.append(text)

    monkeypatch.setattr(TelegramTransport, "send", fake_send)
    assert research_main(["notify-test"]) == 0
    out = capsys.readouterr().out
    assert out.strip() == "SENT" and TOKEN not in out
    assert sent[0].startswith(PREFIX + "\n")
    failing = FakeTransport(failures=[SendFailed("HTTP_403")])
    assert asyncio.run(send_test_message(CONFIG, failing)) == "NOT_SENT HTTP_403"


def test_postgresql_dispatch_claims_each_key_and_event_once(fresh_database) -> None:
    engine = create_async_engine(fresh_database, poolclass=NullPool)
    store = DispatchStore(async_sessionmaker(engine, expire_on_commit=False))

    async def scenario() -> None:
        try:
            assert await store.claim("signal:x", "CLAIMED", f"{PREFIX}\nx", NOW)
            assert not await store.claim("signal:x", "CLAIMED", f"{PREFIX}\nx", NOW)
            await store.record("signal:x", "SENT", NOW)
            await store.record("signal:x", "SENT", NOW)
            assert await store.claim("summary:d", "CLAIMED", f"{PREFIX}\ns", NOW)
            assert await store.known(["signal:x", "signal:y"]) == {"signal:x"}
            rows = await store.since(NOW - timedelta(days=1))
            assert rows["signal:x"] == {"CLAIMED": f"{PREFIX}\nx", "SENT": None}
            assert rows["summary:d"] == {"CLAIMED": f"{PREFIX}\ns"}
            assert await store.known(["signal:x", "summary:d"], ("SENT",)) == {
                "signal:x"
            }
            # Append-only (Codex #692): rows can be neither changed nor removed.
            for statement in (
                "UPDATE notification_dispatches SET detail = 'x'",
                "DELETE FROM notification_dispatches",
                "TRUNCATE notification_dispatches",
            ):
                with pytest.raises(DBAPIError):
                    async with engine.begin() as connection:
                        await connection.execute(sql(statement))
            assert len(await store.since(NOW - timedelta(days=1))) == 2
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_schedule_endpoint_says_notifications_are_off_and_why(monkeypatch) -> None:
    from test_spot_research_api import client_for

    monkeypatch.delenv("TELEGRAM_NOTIFICATIONS", raising=False)
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        body = client.get("/api/research/signal-engine/schedule").json()
        assert body["notifications"] == {
            "enabled": False,
            "reason": "NOTIFICATIONS_NOT_ENABLED",
            "channel": "TELEGRAM_ONE_WAY",
        }
        n, _ = notifier()
        client.app.state.notifier = n  # type: ignore[attr-defined]
        served = client.get("/api/research/signal-engine/schedule").text
        assert '"enabled":true' in served.replace(" ", "") and TOKEN not in served


# Codex #692 findings ------------------------------------------------------


def test_the_summary_counts_only_confirmed_sends_and_retries_after_an_error():
    ok, failed = signal("BUY"), signal("SELL")
    dispatch = MemoryDispatch()
    asyncio.run(dispatch.claim(f"signal:{ok.signal_id}", "CLAIMED", "t", NOW))
    asyncio.run(dispatch.record(f"signal:{ok.signal_id}", "SENT", NOW))
    asyncio.run(dispatch.claim(f"signal:{failed.signal_id}", "CLAIMED", "t", NOW))
    asyncio.run(dispatch.record(f"signal:{failed.signal_id}", "FAILED", NOW))

    class Flaky(FakeSignals):
        calls = 0

        async def created_since(self, since, limit):
            self.calls += 1
            if self.calls == 1:
                raise ConnectionError("database briefly down")
            return [ok, failed]

    transport = FakeTransport()
    clock = Clock(datetime(2026, 12, 12, 3, 0, 20, tzinfo=UTC))
    n, _ = notifier(transport, dispatch, Flaky(), clock=clock)
    with pytest.raises(ConnectionError):
        asyncio.run(n.summary_if_due())
    assert n.last_summary_date is None, "not marked: retried within the grace"
    assert asyncio.run(n.summary_if_due()) is True
    assert "BUY 1 · SELL 1 · NO_TRADE 0); earned signals sent 1;" in transport.sent[0]


def test_recovery_is_retried_after_a_database_outage_at_start() -> None:
    class Outage(MemoryDispatch):
        failures = 1

        async def since(self, at):
            if self.failures:
                self.failures -= 1
                raise ConnectionError("database starting")
            return await super().since(at)

    class Stop(Exception):
        pass

    dispatch = Outage()
    asyncio.run(dispatch.claim("signal:a", "CLAIMED", f"{PREFIX}\nSignal: x", NOW))
    transport = FakeTransport()
    clock = Clock(NOW)
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise Stop

    n = Notifier(CONFIG, transport, dispatch, FakeSignals(), clock=clock, sleep=sleep)
    with pytest.raises(Stop):
        asyncio.run(n.run_forever())
    assert transport.sent == [f"{PREFIX}{REPEAT_MARK}\nSignal: x"]


def test_an_open_incident_survives_a_restart() -> None:
    dispatch, transport = MemoryDispatch(), FakeTransport()
    first, clock = notifier(transport, dispatch)
    asyncio.run(started(first))
    asyncio.run(first.process([close_run({"error": "OperationalError"})], []))
    assert len(transport.sent) == 1
    # Restart while the engine is still failing: no second alert ...
    again, _ = notifier(transport, dispatch, clock=clock)
    asyncio.run(started(again))
    assert again.status()["open_alerts"] == ["ENGINE_FAILED"]
    asyncio.run(again.process([close_run({"error": "OperationalError"})], []))
    assert len(transport.sent) == 1
    # ... and its "recovered" still arrives when it clears.
    asyncio.run(again.process([close_run()], []))
    assert transport.sent[1].startswith(f"{PREFIX}\nRECOVERED: engine run failed")
    third, _ = notifier(transport, dispatch, clock=clock)
    asyncio.run(started(third))
    assert third.status()["open_alerts"] == []
