"""Focused tests for the candle-close scheduler (SE2b, #587).

The spot service, engine and clock here are SYNTHETIC fakes; no market data,
signal or result in this file is real.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from trading_platform_api.lineage.policy import PERSONAL_SPOT_INSTRUMENTS
from trading_platform_api.signal_scheduler import (
    CLOSE_DELAY,
    SLEEP_CHUNK_SECONDS,
    CandleCloseScheduler,
    closes_between,
    engine_timeframes,
    next_close,
    refresh_request,
)
from trading_platform_api.spot_research import SpotResearchError

PAIRS = sorted(PERSONAL_SPOT_INSTRUMENTS)
# SE-G1: C2 on PAXGUSDT is evaluated (and so refreshed) at 1d only.
PAIRS_1D = sorted({*PERSONAL_SPOT_INSTRUMENTS, "PAXG-USDT-SPOT"})


@dataclass
class Clock:
    now: datetime
    slept: list[float] = field(default_factory=list)

    def __call__(self) -> datetime:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += timedelta(seconds=seconds)


@dataclass
class FakeSpot:
    """SYNTHETIC refresh stand-in: ``failures`` maps a pair to its errors."""

    failures: dict[str, list[SpotResearchError]] = field(default_factory=dict)
    calls: list[tuple[str, str, datetime, int]] = field(default_factory=list)

    async def refresh(self, *, instrument_id, body, correlation_id, is_disconnected):
        assert await is_disconnected() is False
        self.calls.append(
            (instrument_id, body.timeframe, body.coverage_end, body.limit)
        )
        pending = self.failures.get(instrument_id)
        if pending:
            raise pending.pop(0)
        return {}


@dataclass
class FakeEngine:
    calls: list[dict[str, Any]] = field(default_factory=list)
    status: str = "STORED"

    async def __call__(self, spot, forward, store, **kwargs):
        self.calls.append(kwargs)
        return {
            "items": [{"status": self.status} for _ in kwargs["targets"]],
        }


def problem(status: int, code: str) -> SpotResearchError:
    return SpotResearchError(status=status, code=code, title="t", detail="d")


def scheduler(clock: Clock, spot: FakeSpot, engine: FakeEngine, **kw: Any):
    return CandleCloseScheduler(
        spot, object(), object(), clock=clock, sleep=clock.sleep, engine=engine, **kw
    )


def test_timeframes_closes_and_refresh_window() -> None:
    assert engine_timeframes() == ("4h", "1d")
    start = datetime(2026, 12, 4, 3, 0, tzinfo=UTC)
    assert next_close(("4h", "1d"), start) == datetime(2026, 12, 4, 4, tzinfo=UTC)
    assert next_close(("1d",), start) == datetime(2026, 12, 5, tzinfo=UTC)
    assert closes_between("4h", start, datetime(2026, 12, 4, 12, tzinfo=UTC)) == [
        datetime(2026, 12, 4, 4, tzinfo=UTC),
        datetime(2026, 12, 4, 8, tzinfo=UTC),
        datetime(2026, 12, 4, 12, tzinfo=UTC),
    ]
    close = datetime(2026, 12, 4, 8, tzinfo=UTC)
    body = refresh_request("4h", close)
    assert body.coverage_end == close and body.limit == 501
    assert body.coverage_start == close - timedelta(hours=4) * 501
    hourly = refresh_request("1h", close)
    assert hourly.limit == 501
    assert refresh_request("1d", datetime(2026, 12, 4, tzinfo=UTC)).limit == 501


def test_on_time_close_refreshes_each_pair_then_runs_engine_on_them() -> None:
    close = datetime(2026, 12, 4, 8, tzinfo=UTC)
    clock = Clock(close + CLOSE_DELAY)
    spot, engine = FakeSpot(), FakeEngine()
    sched = scheduler(clock, spot, engine)
    cursor = asyncio.run(sched.tick(close - timedelta(minutes=1)))
    assert cursor >= close
    assert [(c[0], c[1], c[2]) for c in spot.calls] == [
        (pair, "4h", close) for pair in PAIRS
    ]
    assert engine.calls[0]["targets"] == frozenset(("4h", pair) for pair in PAIRS)
    run = sched.status()["last_run"]
    assert run["status"] == "OK" and run["refreshed"] == 5
    assert run["candle_close_time"] == "2026-12-04T08:00:00Z"
    assert sched.status()["gaps"] == []


def test_daily_close_runs_both_timeframes_once() -> None:
    close = datetime(2026, 12, 5, tzinfo=UTC)
    clock = Clock(close + CLOSE_DELAY)
    spot, engine = FakeSpot(), FakeEngine()
    sched = scheduler(clock, spot, engine)
    asyncio.run(sched.tick(close - timedelta(minutes=1)))
    assert len(engine.calls) == 1
    assert {tf for tf, _ in engine.calls[0]["targets"]} == {"4h", "1d"}
    assert ("1d", "PAXG-USDT-SPOT") in engine.calls[0]["targets"]
    assert ("4h", "PAXG-USDT-SPOT") not in engine.calls[0]["targets"]
    assert sched.status()["last_run"]["timeframes"] == ["4h", "1d"]


def test_retry_with_backoff_then_gap_and_pair_excluded() -> None:
    close = datetime(2026, 12, 4, 8, tzinfo=UTC)
    clock = Clock(close + CLOSE_DELAY)
    busy = problem(429, "REFRESH_ALREADY_RUNNING")
    spot = FakeSpot(
        failures={
            "BTC-USDT-SPOT": [busy],
            "ETH-USDT-SPOT": [problem(503, "UPSTREAM")] * 3,
            "SOL-USDT-SPOT": [problem(403, "COLLECTION_NOT_ENABLED")],
        }
    )
    engine = FakeEngine()
    sched = scheduler(clock, spot, engine)
    asyncio.run(sched.tick(close - timedelta(minutes=1)))
    attempts = [c[0] for c in spot.calls]
    assert attempts.count("BTC-USDT-SPOT") == 2
    assert attempts.count("ETH-USDT-SPOT") == 3
    assert attempts.count("SOL-USDT-SPOT") == 1  # not retryable
    assert 30.0 in clock.slept and 120.0 in clock.slept
    targets = engine.calls[0]["targets"]
    assert ("4h", "ETH-USDT-SPOT") not in targets
    assert ("4h", "SOL-USDT-SPOT") not in targets
    assert ("4h", "BTC-USDT-SPOT") in targets
    status = sched.status()
    assert status["last_run"]["status"] == "PARTIAL"
    gaps = {(g["instrument_id"], g["reason"]) for g in status["gaps"]}
    assert gaps == {
        ("ETH-USDT-SPOT", "REFRESH_FAILED"),
        ("SOL-USDT-SPOT", "REFRESH_FAILED"),
    }


def test_late_wake_records_missed_closes_and_never_back_fills() -> None:
    cursor = datetime(2026, 12, 4, 3, 0, tzinfo=UTC)
    clock = Clock(datetime(2026, 12, 4, 13, 0, tzinfo=UTC))  # slept ~10h
    spot, engine = FakeSpot(), FakeEngine()
    sched = scheduler(clock, spot, engine)
    asyncio.run(sched.tick(cursor))
    assert engine.calls == []  # no late signal
    missed = [g for g in sched.status()["gaps"] if g["reason"] == "MISSED_CLOSE"]
    assert sorted(g["candle_close_time"] for g in missed) == [
        "2026-12-04T04:00:00Z",
        "2026-12-04T08:00:00Z",
        "2026-12-04T12:00:00Z",
    ]
    # One catch-up refresh of the latest closed candle per engine timeframe.
    assert [(c[0], c[1], c[2]) for c in spot.calls] == [
        (pair, "4h", datetime(2026, 12, 4, 12, tzinfo=UTC)) for pair in PAIRS
    ] + [(pair, "1d", datetime(2026, 12, 4, tzinfo=UTC)) for pair in PAIRS_1D]
    run = sched.status()["last_run"]
    assert run["kind"] == "CATCH_UP_REFRESH" and run["engine"] is None
    assert run["status"] == "OK" and run["refreshed"] == 11
    assert run["candle_close_times"] == {
        "4h": "2026-12-04T12:00:00Z",
        "1d": "2026-12-04T00:00:00Z",
    }


class Suspended(Exception):
    """Stops the SYNTHETIC run_forever loop in the test."""


def test_run_forever_fires_after_a_suspend_jump_with_one_catch_up() -> None:
    """SCH1: the wall clock jumps 3 days while one sleep chunk "returns"."""
    start = datetime(2026, 12, 6, 17, 15, tzinfo=UTC)
    clock = Clock(start)
    spot, engine = FakeSpot(), FakeEngine()
    slept: list[float] = []
    resume = datetime(2026, 12, 9, 15, 59, 50, tzinfo=UTC)

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 1:
            clock.now = resume  # host suspended; the monotonic sleep returned
            return
        clock.now += timedelta(seconds=seconds)
        if clock.now > datetime(2026, 12, 9, 16, 5, tzinfo=UTC):
            raise Suspended

    sched = CandleCloseScheduler(
        spot, object(), object(), clock=clock, sleep=sleep, engine=engine
    )
    try:
        asyncio.run(sched.run_forever())
    except Suspended:
        pass
    assert max(slept[:-1]) <= SLEEP_CHUNK_SECONDS  # never one long sleep
    gaps = sched.status()["gaps"]
    missed = {g["candle_close_time"] for g in gaps if g["reason"] == "MISSED_CLOSE"}
    assert "2026-12-06T20:00:00Z" in missed and "2026-12-09T12:00:00Z" in missed
    assert "2026-12-09T00:00:00Z" in missed  # 1d close
    kinds = [run["kind"] for run in reversed(sched.status()["runs"])]
    # The wake records gaps and refreshes once; the 16:00 close then runs on time.
    assert kinds == ["CATCH_UP_REFRESH", "CLOSE"]
    assert len(engine.calls) == 1
    assert engine.calls[0]["targets"] == frozenset(("4h", pair) for pair in PAIRS)
    status = sched.status()
    assert status["last_run"]["candle_close_time"] == "2026-12-09T16:00:00Z"
    assert status["status"] == "RUNNING" and status["last_wake_check_at"]


def test_status_reports_stalled_when_next_due_close_is_overdue() -> None:
    clock = Clock(datetime(2026, 12, 9, 15, 15, tzinfo=UTC))
    sched = scheduler(clock, FakeSpot(), FakeEngine())
    assert sched.status()["status"] == "NOT_STARTED"
    sched.started_at = datetime(2026, 12, 5, tzinfo=UTC)
    sched.next_due_close = datetime(2026, 12, 9, 12, tzinfo=UTC)
    status = sched.status()
    assert status["status"] == "STALLED"
    assert "2026-12-09T12:00:00Z" in status["status_reason"]
    sched.next_due_close = datetime(2026, 12, 9, 16, tzinfo=UTC)
    assert sched.status()["status"] == "RUNNING"
    assert sched.status()["status_reason"] is None


def test_engine_failure_is_a_gap_and_failed_run() -> None:
    close = datetime(2026, 12, 4, 8, tzinfo=UTC)
    clock = Clock(close + CLOSE_DELAY)

    async def broken(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("synthetic failure")

    sched = CandleCloseScheduler(
        FakeSpot(), object(), object(), clock=clock, sleep=clock.sleep, engine=broken
    )
    asyncio.run(sched.tick(close - timedelta(minutes=1)))
    status = sched.status()
    assert status["last_run"]["status"] == "FAILED"
    assert status["gaps"][0]["reason"] == "ENGINE_FAILED"


def test_schedule_endpoint_reports_disabled_without_opt_in() -> None:
    from test_spot_research_api import client_for

    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        response = client.get("/api/research/signal-engine/schedule")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["enabled"] is False
        assert body["reason"] == "SCHEDULER_NOT_ENABLED"
        clock = Clock(datetime(2026, 12, 4, 8, tzinfo=UTC))
        client.app.state.signal_scheduler = scheduler(  # type: ignore[attr-defined]
            clock, FakeSpot(), FakeEngine()
        )
        enabled = client.get("/api/research/signal-engine/schedule").json()
        assert enabled["enabled"] is True and enabled["timeframes"] == ["4h", "1d"]
