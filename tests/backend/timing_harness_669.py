"""Timing harness for #669 (API saturation). SYNTHETIC data only.

Not a test: run by hand against a disposable PostgreSQL database

    python tests/backend/timing_harness_669.py postgresql+asyncpg://.../h669 --days 3

(from the repository root, so Alembic finds its configuration)

It never touches the owner's database: the URL must name a database whose
name starts with ``h669`` and the harness migrates it from empty. Every candle
comes from the synthetic test provider (``test_spot_research_api``); no
market data is fetched.

What it measures, in one asyncio event loop as the API runs:
1. Populate: refreshes at each 4h close (5 Spot coins) and each 00:00 close
   (5 coins + PAXG 1d), 501 candles each, timing every ``repository.persist``
   (H2: does persistence slow down as the tables grow?). The signal engine
   runs after each close, as the candle-close scheduler does, so signals
   accumulate realistically.
2. Event-loop lag (H1): the worst delay of a 50 ms heartbeat while the engine
   run and the outcomes run execute.
3. Concurrency: one 501-candle refresh's persistence time alone, and while an
   engine or outcomes run is in progress.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402
from test_spot_research_api import (  # noqa: E402
    SOURCE_SETTINGS,
    FakeProvider,
    policy_template,
    refresh_body,
    spot_producer_runtime,
)
from trading_platform_api.forward_api import ForwardService  # noqa: E402
from trading_platform_api.signal_engine_api import run_signal_engine  # noqa: E402
from trading_platform_api.signal_outcome_api import (  # noqa: E402
    SignalOutcomeStore,
    run_signal_outcomes,
)
from trading_platform_api.signal_store import SignalStore  # noqa: E402
from trading_platform_api.spot_research import (  # noqa: E402
    RefreshRequest,
    SpotResearchService,
)
from trading_platform_api.spot_research_store import (  # noqa: E402
    SqlAlchemySpotResearchStore,
)

COINS = (
    "BTC-USDT-SPOT",
    "ETH-USDT-SPOT",
    "BNB-USDT-SPOT",
    "SOL-USDT-SPOT",
    "XRP-USDT-SPOT",
)
DAILY = (*COINS, "PAXG-USDT-SPOT")
START = datetime(2026, 11, 20, tzinfo=UTC)


class LagProbe:
    """Worst lateness of a 50 ms heartbeat: how long the loop was blocked."""

    def __init__(self) -> None:
        self.samples: list[float] = []
        self._task: asyncio.Task[None] | None = None

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            expected = loop.time() + 0.05
            await asyncio.sleep(0.05)
            self.samples.append(max(0.0, loop.time() - expected))

    def __enter__(self) -> LagProbe:
        self.samples = []
        self._task = asyncio.get_running_loop().create_task(self._run())
        return self

    def __exit__(self, *_: object) -> None:
        assert self._task is not None
        self._task.cancel()

    def summary(self) -> dict[str, float]:
        if not self.samples:
            return {"max_lag_s": 0.0, "p95_lag_s": 0.0}
        ordered = sorted(self.samples)
        return {
            "max_lag_s": round(ordered[-1], 3),
            "p95_lag_s": round(ordered[int(0.95 * (len(ordered) - 1))], 3),
        }


async def timed(call: Callable[[], Awaitable[Any]]) -> tuple[float, Any]:
    started = time.perf_counter()
    result = await call()
    return time.perf_counter() - started, result


def _migrate(url: str) -> None:
    """Bring the empty h669 database to Alembic head (run from the repo root)."""
    import os

    from alembic import command
    from alembic.config import Config

    if not url.rsplit("/", 1)[-1].startswith("h669"):
        raise SystemExit("Refusing: the database name must start with h669.")
    os.environ["DATABASE_URL"] = url
    command.upgrade(Config("apps/api/alembic.ini"), "head")


async def main(url: str, days: int) -> dict[str, Any]:
    if not url.rsplit("/", 1)[-1].startswith("h669"):
        raise SystemExit("Refusing: the database name must start with h669.")
    engine = create_async_engine(url, poolclass=NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    repository = SqlAlchemySpotResearchStore(sessions)
    clock = {"now": START}
    service = SpotResearchService(
        provider_settings=SOURCE_SETTINGS,
        quality_policy=policy_template(),
        repository=repository,
        spot_agent_runtime=spot_producer_runtime(START),
        provider_factory=lambda settings: FakeProvider(settings, []),
        clock=lambda: clock["now"],
        monotonic=time.monotonic,
    )
    persist_times: list[float] = []
    original = repository.persist

    async def persist(**kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            return await original(**kwargs)
        finally:
            persist_times.append(time.perf_counter() - started)

    repository.persist = persist  # type: ignore[method-assign]
    forward = ForwardService(sessions, clock=lambda: clock["now"])
    signals = SignalStore(sessions)
    outcomes = SignalOutcomeStore(sessions)

    async def not_disconnected() -> bool:
        return False

    async def refresh(instrument: str, timeframe: str) -> float:
        body = RefreshRequest.model_validate(
            refresh_body(limit=501, timeframe=timeframe, now=clock["now"])
        )
        before = len(persist_times)
        await service.refresh(
            instrument_id=instrument,
            body=body,
            correlation_id="harness-669",
            is_disconnected=not_disconnected,
        )
        return persist_times[before] if len(persist_times) > before else float("nan")

    report: dict[str, Any] = {"label": "SYNTHETIC timing harness (#669)", "days": days}
    populate: list[dict[str, Any]] = []
    engine_runs: list[float] = []
    at = START
    end = START + timedelta(days=days)
    while at <= end:
        clock["now"] = at + timedelta(minutes=2)
        pairs = [(c, "4h") for c in COINS]
        if at.hour == 0:
            pairs += [(c, "1d") for c in DAILY]
        for instrument, timeframe in pairs:
            persisted = await refresh(instrument, timeframe)
            populate.append({"snapshots": len(persist_times), "persist_s": persisted})
        seconds, _ = await timed(
            lambda: run_signal_engine(service, forward, signals, now=clock["now"])
        )
        engine_runs.append(seconds)
        at += timedelta(hours=4)

    report["populate"] = {
        "snapshots": len(persist_times),
        "persist_first10_mean_s": round(
            statistics.mean(p["persist_s"] for p in populate[:10]), 3
        ),
        "persist_last10_mean_s": round(
            statistics.mean(p["persist_s"] for p in populate[-10:]), 3
        ),
        "engine_run_mean_s": round(statistics.mean(engine_runs), 2),
        "engine_run_max_s": round(max(engine_runs), 2),
    }
    report["signals"] = len(await outcomes.pending_signal_ids(100_000))

    clock["now"] += timedelta(minutes=30)
    with LagProbe() as probe:
        seconds, result = await timed(
            lambda: run_signal_engine(service, forward, signals, now=clock["now"])
        )
    report["engine_run"] = {"seconds": round(seconds, 2), **probe.summary()}
    with LagProbe() as probe:
        seconds, result = await timed(
            lambda: run_signal_outcomes(service, signals, outcomes, now=clock["now"])
        )
    report["outcomes_run"] = {
        "seconds": round(seconds, 2),
        "counts": result["counts"],
        **probe.summary(),
    }

    # Concurrency: one refresh's persistence alone, then beside each run.
    alone = await refresh("BTC-USDT-SPOT", "4h")
    clock["now"] += timedelta(hours=4)
    concurrent: dict[str, float] = {"alone_s": round(alone, 3)}
    for name, run in (
        (
            "with_engine_s",
            lambda: run_signal_engine(service, forward, signals, now=clock["now"]),
        ),
        (
            "with_outcomes_s",
            lambda: run_signal_outcomes(service, signals, outcomes, now=clock["now"]),
        ),
    ):
        background = asyncio.create_task(run())
        await asyncio.sleep(0.5)  # let the run get going
        concurrent[name] = round(await refresh("ETH-USDT-SPOT", "4h"), 3)
        await background
        clock["now"] += timedelta(hours=4)
    report["persistence"] = concurrent
    await engine.dispose()
    return report


class _Capture(SignalStore):
    """Captures the engine's records instead of storing them (digests)."""

    def __init__(self) -> None:
        self.records: list[Any] = []

    async def append(self, record: Any) -> tuple[Any, bool]:
        self.records.append(record)
        return record, True


_ORIGINAL_UUID4 = uuid.uuid4


def _count_uuids() -> None:
    """Make every ``uuid4`` a counter from 1 (deterministic responses)."""
    counter = iter(range(1, 1_000_000))

    def fake() -> uuid.UUID:
        return uuid.UUID(int=next(counter))

    _set_uuid4(fake)


def _restore_uuids() -> None:
    _set_uuid4(_ORIGINAL_UUID4)


def _set_uuid4(function: Any) -> None:
    current = uuid.uuid4
    uuid.uuid4 = function  # type: ignore[assignment]
    for name, module in list(sys.modules.items()):
        if name.startswith("trading_platform_api") and (
            getattr(module, "uuid4", None) in (current, _ORIGINAL_UUID4)
        ):
            module.uuid4 = function  # type: ignore[attr-defined]


def _digest(value: Any) -> str:
    """sha256 of the response exactly as the API's JSON encoder would see it."""
    import hashlib

    from fastapi.encoders import jsonable_encoder

    text = json.dumps(jsonable_encoder(value), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


async def measure(url: str, days: int, digests: Path) -> dict[str, Any]:
    """On a populated database (a fresh copy per code version): digests of
    every read response, engine record and outcome decision at a fixed clock,
    then the engine and outcomes run times, loop lag and the persistence time
    of one refresh alone and beside each run."""
    from trading_platform_api.research.signal_outcome import (
        OutcomePending,
        OutcomeUnresolvable,
    )
    from trading_platform_api.signal_outcome_api import (
        _Inputs,
        _strategies,
        history_starts,
        outcome_for,
    )

    if not url.rsplit("/", 1)[-1].startswith("h669"):
        raise SystemExit("Refusing: the database name must start with h669.")
    engine = create_async_engine(url, poolclass=NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    repository = SqlAlchemySpotResearchStore(sessions)
    fixed = START + timedelta(days=days, hours=1)
    clock = {"now": fixed}
    service = SpotResearchService(
        provider_settings=SOURCE_SETTINGS,
        quality_policy=policy_template(),
        repository=repository,
        spot_agent_runtime=spot_producer_runtime(START),
        provider_factory=lambda settings: FakeProvider(settings, []),
        clock=lambda: clock["now"],
        monotonic=time.monotonic,
    )
    forward = ForwardService(sessions, clock=lambda: clock["now"])
    signals = SignalStore(sessions)
    outcomes = SignalOutcomeStore(sessions)
    found: dict[str, str] = {}
    for instrument in DAILY:
        for timeframe in ("4h", "1d"):
            windows = await repository.snapshot_windows(
                instrument_id=instrument,
                timeframe=timeframe,
                since=START - timedelta(days=600),
            )
            for as_of in [None, *[w[0] for w in windows]]:
                _count_uuids()  # a read's own ids (correlation) are random
                try:
                    served = await service.read(
                        instrument_id=instrument,
                        timeframe=timeframe,
                        as_of=as_of,
                        limit=501,
                    )
                except Exception as exc:  # noqa: BLE001 - recorded, compared
                    found[f"read {instrument} {timeframe} {as_of}"] = type(exc).__name__
                    continue
                found[f"read {instrument} {timeframe} {as_of}"] = _digest(served)
    _restore_uuids()
    capture = _Capture()
    result = await run_signal_engine(service, forward, capture, now=fixed)
    for record in capture.records:
        found[f"engine {record.signal_id}"] = record.content_sha256
    found["engine items"] = _digest(
        [
            {k: v for k, v in item.items() if k != "signal_id"}
            for item in result["items"]
        ]
    )
    # Every signal, stored outcome or not: outcome_for is recomputed for all.
    loaded = sorted(await signals.recent(100_000), key=lambda s: s.signal_id)
    pending = [s.signal_id for s in loaded]
    inputs = _Inputs(service, None, history_starts(loaded))
    strategies = _strategies()
    for signal_id, signal in zip(pending, loaded, strict=True):
        try:
            record = await outcome_for(signal, inputs, strategies, now=fixed)
            found[f"outcome {signal_id}"] = record.content_sha256
        except (OutcomePending, OutcomeUnresolvable) as exc:
            found[f"outcome {signal_id}"] = f"{type(exc).__name__}:{exc}"
    digests.write_text(json.dumps(found, sort_keys=True, indent=1))
    report: dict[str, Any] = {"digests": len(found)}
    with LagProbe() as probe:
        seconds, _ = await timed(
            lambda: run_signal_engine(service, forward, _Capture(), now=fixed)
        )
    report["engine_run"] = {"seconds": round(seconds, 2), **probe.summary()}
    with LagProbe() as probe:
        seconds, result = await timed(
            lambda: run_signal_outcomes(service, signals, outcomes, now=fixed)
        )
    report["outcomes_run"] = {
        "seconds": round(seconds, 2),
        "counts": result["counts"],
        **probe.summary(),
    }
    persist_times: list[float] = []
    original = repository.persist

    async def persist(**kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            return await original(**kwargs)
        finally:
            persist_times.append(time.perf_counter() - started)

    repository.persist = persist  # type: ignore[method-assign]

    async def not_disconnected() -> bool:
        return False

    async def refresh(instrument: str) -> float:
        body = RefreshRequest.model_validate(
            refresh_body(limit=501, timeframe="4h", now=clock["now"])
        )
        before = len(persist_times)
        await service.refresh(
            instrument_id=instrument,
            body=body,
            correlation_id="harness-669",
            is_disconnected=not_disconnected,
        )
        return persist_times[before]

    clock["now"] = fixed + timedelta(hours=4)
    concurrent = {"alone_s": round(await refresh("BTC-USDT-SPOT"), 3)}
    for name, run in (
        (
            "with_engine_s",
            lambda: run_signal_engine(service, forward, _Capture(), now=clock["now"]),
        ),
        (
            "with_outcomes_s",
            lambda: run_signal_outcomes(service, signals, outcomes, now=clock["now"]),
        ),
    ):
        clock["now"] += timedelta(hours=4)
        background = asyncio.create_task(run())
        await asyncio.sleep(0.5)
        with LagProbe() as probe:
            concurrent[name] = round(await refresh("ETH-USDT-SPOT"), 3)
        concurrent[name + "_max_lag_s"] = probe.summary()["max_lag_s"]
        await background
    report["persistence"] = concurrent
    await engine.dispose()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--measure", type=Path, help="digests file; skip populating")
    args = parser.parse_args()
    if args.measure:
        print(
            json.dumps(
                asyncio.run(measure(args.url, args.days, args.measure)), indent=2
            )
        )
    else:
        _migrate(args.url)
        print(json.dumps(asyncio.run(main(args.url, args.days)), indent=2))
