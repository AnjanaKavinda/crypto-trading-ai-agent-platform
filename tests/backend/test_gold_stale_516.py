"""A stopped daily check is made visible (#516, 2026-12-27).

Gold (R1, XAUUSDT) is evaluated only by the daily check. When its latest stored
evaluation is more than 26 hours behind the last daily close, Telegram says so
once (and "recovered" later) and S4 in the practice answers says OUT_OF_DATE
with the day it was last evaluated. Everything here is SYNTHETIC.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_lineage_postgresql import database_url as database_url
from test_practice_signals_516 import (
    URL,
    NoOutcomes,
    filled,
    gold,
    gold_evaluated,
    made,
    serve,
)
from test_signal_scheduler import Clock
from test_signals_api import FakeSignalStore
from test_telegram_notifications_690 import (
    CONFIG,
    ORIGIN,
    PREFIX,
    FakeScheduler,
    FakeSignals,
    FakeTransport,
    MemoryDispatch,
    close_run,
    signal,
    started,
)
from trading_platform_api.gold_freshness import (
    GOLD_FIELDS,
    GoldFreshness,
    gold_freshness,
    last_daily_close,
)
from trading_platform_api.notifications import Notifier
from trading_platform_api.signal_store import SignalStore

DAY = timedelta(days=1)
CLOSE_15 = datetime(2026, 12, 16, tzinfo=UTC)  # the close of 2026-12-15
NOW = datetime(2026, 12, 27, 12, 26, tzinfo=UTC)


def fresh(last: datetime | None, now: datetime = NOW) -> GoldFreshness:
    return GoldFreshness(last, last_daily_close(now))


# ---- the rule ------------------------------------------------------------------------


def test_more_than_26_hours_behind_the_last_daily_close_is_out_of_date() -> None:
    close = last_daily_close(NOW)
    assert close == datetime(2026, 12, 27, tzinfo=UTC)
    assert not fresh(close).stale
    # Before today's daily check has run, yesterday's close is still current.
    assert not fresh(close - DAY).stale
    assert not fresh(close - timedelta(hours=26)).stale
    assert fresh(close - timedelta(hours=26, seconds=1)).stale
    assert fresh(close - 2 * DAY).stale
    assert fresh(None).stale

    view = fresh(CLOSE_15).view()
    assert view["status"] == "OUT_OF_DATE"
    assert view["last_evaluated_day"] == "2026-12-15"
    assert view["last_evaluated_candle_close"] == "2026-12-16T00:00:00Z"
    assert view["hours_behind"] == 11 * 24
    assert view["label"] == "Out of date — gold last evaluated 2026-12-15"
    assert "daily check has not run" in view["text"]
    assert fresh(close).view()["status"] == "CURRENT"
    assert fresh(close).view()["label"] is None
    assert fresh(None).view()["last_evaluated_day"] is None


def test_the_latest_gold_record_is_read_whatever_its_side_or_stage() -> None:
    old = gold(side="BUY", candle_close_time=CLOSE_15, created_at=CLOSE_15)
    later = CLOSE_15 + DAY
    newest = gold_evaluated(later, validation_stage="NOT_VALIDATED")
    other = gold(symbol="BTCUSDT", candle_close_time=NOW, created_at=NOW)
    store = FakeSignalStore([old, newest, other])
    assert asyncio.run(gold_freshness(store, NOW)).last_close == later
    assert asyncio.run(gold_freshness(FakeSignalStore([other]), NOW)).last_close is None


# ---- Telegram: once per incident, then "recovered" -----------------------------------------


class Gold:
    def __init__(self, last: datetime | None) -> None:
        self.last: datetime | None = last
        self.broken = False

    async def __call__(self, now: datetime) -> GoldFreshness:
        if self.broken:
            raise OSError("database down")
        return GoldFreshness(self.last, last_daily_close(now))


def notifier(
    transport: FakeTransport,
    dispatch: MemoryDispatch,
    clock: Clock,
    check: Gold,
    **kw: Any,
) -> Notifier:
    return Notifier(
        CONFIG,
        transport,
        dispatch,
        kw.get("signals") or FakeSignals(),
        origin=ORIGIN,
        scheduler=FakeScheduler(),
        clock=clock,
        sleep=clock.sleep,
        gold=check,
    )


def test_gold_out_of_date_is_alerted_once_then_recovered() -> None:
    transport, dispatch, clock = FakeTransport(), MemoryDispatch(), Clock(NOW)
    check = Gold(CLOSE_15)
    earned = signal()
    n = notifier(transport, dispatch, clock, check, signals=FakeSignals([earned]))
    asyncio.run(started(n))
    asyncio.run(n.process([close_run()], []))
    alerts = [t for t in transport.sent if "ALERT" in t]
    assert len(alerts) == 1
    assert alerts[0].startswith(
        f"{PREFIX}\nALERT: gold not evaluated (daily check not running). "
        "Gold (XAUUSDT, R1) was last evaluated for 2026-12-15"
    )
    assert "Run the daily check on the PC." in alerts[0]
    # The earned signal still goes out beside it.
    assert any(f"Signal id: {earned.signal_id}" in t for t in transport.sent)
    assert n.status()["open_alerts"] == ["GOLD_STALE"]

    # Later runs while still out of date, and a restart: no second alert.
    clock.now += timedelta(hours=4)
    asyncio.run(n.process([close_run()], []))
    again = notifier(transport, dispatch, clock, check)
    asyncio.run(started(again))
    asyncio.run(again.process([close_run()], []))
    assert sum("ALERT" in t for t in transport.sent) == 1

    # A failed read changes nothing; the daily check runs again: recovered.
    check.broken = True
    asyncio.run(again.process([close_run()], []))
    assert again.status()["open_alerts"] == ["GOLD_STALE"]
    check.broken, check.last = False, last_daily_close(clock.now)
    asyncio.run(again.process([close_run()], []))
    assert transport.sent[-1].startswith(
        f"{PREFIX}\nRECOVERED: gold not evaluated (daily check not running)"
    )
    assert again.status()["open_alerts"] == []
    sent = len(transport.sent)
    asyncio.run(again.process([close_run()], []))
    assert len(transport.sent) == sent


def test_without_the_gold_check_nothing_changes() -> None:
    transport = FakeTransport()
    n = Notifier(CONFIG, transport, MemoryDispatch(), FakeSignals(), clock=Clock(NOW))
    asyncio.run(started(n))
    asyncio.run(n.process([close_run()], []))
    assert transport.sent == [] and n.status()["open_alerts"] == []


# ---- the practice answers say it plainly ----------------------------------------------------


def test_s4_says_out_of_date_with_the_day_gold_was_last_evaluated() -> None:
    record = gold(candle_close_time=CLOSE_15, created_at=CLOSE_15 + timedelta(hours=6))
    now = datetime(2026, 12, 27, 12, tzinfo=UTC)
    client, _ = serve(filled(made(stars=5)), now=now)
    with client:
        state = client.app.state  # type: ignore[attr-defined]
        store = FakeSignalStore([record])
        state.signal_store = store
        state.signal_outcome_store = NoOutcomes()
        body = client.get(URL).json()
        assert body["s4_status"] == "OUT_OF_DATE"
        assert body["s4_freshness"]["last_evaluated_day"] == "2026-12-15"
        assert body["s4_freshness"]["hours_behind"] == 11 * 24
        (item,) = [i for i in body["items"] if i["setup"] == "S4"]
        assert item["label"] == "Out of date — gold last evaluated 2026-12-15"
        one = client.get(f"{URL}/{item['signal_id']}").json()["signal"]
        assert one == item
        row = client.get(f"{URL}/track-record").json()["by_setup"][-1]
        assert row["status"] == "OUT_OF_DATE" and row["label"] == item["label"]
        assert row["freshness"] == body["s4_freshness"]
        assert store.records == [record]  # nothing stored or filled in

        # The daily check runs again (a NO_TRADE evaluation at today's close).
        today = datetime(2026, 12, 27, tzinfo=UTC)
        store.records.append(gold_evaluated(today))
        body = client.get(URL).json()
        assert body["s4_status"] == "AVAILABLE"
        assert body["s4_freshness"]["status"] == "CURRENT"
        (item,) = [i for i in body["items"] if i["setup"] == "S4"]
        assert item["label"] == "Forward testing"


def test_s4_is_left_out_when_its_freshness_cannot_be_read() -> None:
    class Broken(FakeSignalStore):
        async def latest_matching(self, wanted: dict) -> Any:
            raise OSError("database down")

    client, _ = serve(filled(made(stars=5)))
    with client:
        state = client.app.state  # type: ignore[attr-defined]
        state.signal_store = Broken([gold()])
        state.signal_outcome_store = NoOutcomes()
        body = client.get(URL).json()
        assert body["s4_status"] == "UNAVAILABLE" and body["s4_freshness"] is None
        assert not [i for i in body["items"] if i["setup"] == "S4"]


# ---- real PostgreSQL ------------------------------------------------------------------------


def test_postgresql_latest_matching_reads_the_newest_gold_record(database_url) -> None:
    async def check() -> None:
        db = create_async_engine(database_url)
        try:
            store = SignalStore(async_sessionmaker(db, expire_on_commit=False))
            # Old dates and another coin's symbol keep this test apart.
            first = datetime(2018, 3, 1, tzinfo=UTC)
            marker = "XAUUSDT"
            for n in range(3):
                at = first + n * DAY
                await store.append(gold_evaluated(at))
            found = await store.latest_matching(GOLD_FIELDS)
            assert found is not None and found.symbol == marker
            assert found.candle_close_time >= first + 2 * DAY
            assert await store.latest_matching({"symbol": ("NOT-A-COIN",)}) is None
        finally:
            await db.dispose()

    asyncio.run(check())
