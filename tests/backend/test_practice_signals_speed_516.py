"""Practice-signal reads stay fast as research signals pile up (#516).

Real PostgreSQL, SYNTHETIC signals. The list and the track record used to read
and verify every recent research signal to find the few S4 ones.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Collection, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_lineage_postgresql import database_url as database_url
from test_practice_signals_516 import NOON, ORIGIN, URL, filled, gold, made, practice
from test_signal_engine import FakeSpot
from test_signals_api import signal
from test_spot_research_api import client_for
from trading_platform_api.practice_signals_api import S4_FIELDS, is_s4
from trading_platform_api.research.signal_record import SignalRecord
from trading_platform_api.signal_outcome_api import SignalOutcomeStore
from trading_platform_api.signal_store import SignalStore

# Old dates: never the newest signals for another test on this database.
FIRST = datetime(2019, 1, 1, tzinfo=UTC)
WINDOW = 5000


class AsBefore(SignalStore):
    """The earlier way: read every recent signal, then keep the wanted ones."""

    async def recent_matching(
        self, limit: int, wanted: Mapping[str, Collection[str]]
    ) -> list[SignalRecord]:
        return [
            r
            for r in await self.recent(limit)
            if all(getattr(r, name) in values for name, values in wanted.items())
        ]


class Counting(SignalStore):
    reads = 0

    async def _read(self, *args: Any) -> SignalRecord:
        self.reads += 1
        return await super()._read(*args)


def records() -> list[SignalRecord]:
    """120 signals, 4 of them S4; the near misses differ in one field each."""
    found = []
    misses: list[dict[str, Any]] = [
        {"symbol": "BTCUSDT"},
        {"validation_stage": "FAIL"},
        {"strategy_id": "ema-cross-1d-other"},
    ]
    for n in range(120):
        at = FIRST + timedelta(days=n)
        when = {"candle_close_time": at, "created_at": at + timedelta(minutes=1)}
        if n % 30 == 0:
            found.append(gold(**when))
        elif n % 30 <= len(misses):
            found.append(gold(**when, **misses[n % 30 - 1]))
        else:
            found.append(signal(**when))
    return found


def test_the_answers_are_the_same_and_fast(database_url: str) -> None:
    async def check() -> None:
        db = create_async_engine(database_url)
        sessions = async_sessionmaker(db, expire_on_commit=False)
        app: Any = client_for(FakeSpot(), allowed_origin=ORIGIN).app  # type: ignore[arg-type]
        try:
            signals = Counting(sessions)
            ours = records()
            for record in ours:
                await signals.append(record)
            before = AsBefore(sessions)
            expected = [str(r.signal_id) for r in ours if is_s4(r)]
            assert len(expected) == 4

            # The same signals, in the same order, also when the window cuts.
            for limit in (1, 50, 100, WINDOW):
                assert await signals.recent_matching(limit, S4_FIELDS) == (
                    await before.recent_matching(limit, S4_FIELDS)
                )

            app.state.practice_engine, _ = practice(None, NOON, filled(made()))
            app.state.signal_outcome_store = SignalOutcomeStore(sessions)
            paths = [
                URL,
                f"{URL}?setup=S4&coin=XAUUSDT",
                f"{URL}/track-record",
                f"{URL}/watching",
                f"{URL}/{expected[0]}",
            ]
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                app.state.signal_store = before
                old = [await client.get(path) for path in paths]
                app.state.signal_store = signals
                signals.reads = 0
                for path, was in zip(paths, old, strict=True):
                    start = time.perf_counter()
                    now = await client.get(path)
                    took = time.perf_counter() - start
                    assert (now.status_code, now.content) == (200, was.content), path
                    assert took < 1, (path, took)
            listed = {i["signal_id"] for i in old[1].json()["items"]}
            # Gold's evaluations here are from 2019: S4 is listed, out of date.
            assert old[1].json()["s4_status"] == "OUT_OF_DATE"
            assert set(expected) <= listed
            # Only S4 signals are read, once for each of the four S4 readers,
            # plus gold's latest evaluation once for each (its freshness).
            assert signals.reads == 4 * (len(listed) + 1)
        finally:
            await db.dispose()

    asyncio.run(check())


def test_an_s4_signal_that_does_not_verify_still_fails_closed(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def check() -> None:
        db = create_async_engine(database_url)
        try:
            signals = SignalStore(async_sessionmaker(db, expire_on_commit=False))
            await signals.append(records()[0])

            async def broken(*_: Any) -> SignalRecord:
                raise ValueError("does not verify")

            monkeypatch.setattr(signals, "_read", broken)
            with pytest.raises(ValueError, match="does not verify"):
                await signals.recent_matching(WINDOW, S4_FIELDS)
        finally:
            await db.dispose()

    asyncio.run(check())
