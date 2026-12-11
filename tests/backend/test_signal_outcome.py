"""Focused tests for LM1a: C-111 signal outcomes (#650).

Every candle, signal, funding rate and mark here is a labelled SYNTHETIC
fixture; nothing is real market data and no figure is a research result.
"""

from __future__ import annotations

import asyncio
import os
import random
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_signal_engine import FakeStrategy, served
from trading_platform_api.lineage.codec import decode, encode, key_for
from trading_platform_api.research.backtest import CostAssumptions, run_segment
from trading_platform_api.research.candles import Candle
from trading_platform_api.research.signal_engine import evaluate_latest
from trading_platform_api.research.signal_outcome import (
    OutcomePending,
    OutcomeUnresolvable,
    SignalOutcomeRecord,
    horizon_outcome,
    regime,
    trade_outcome,
)
from trading_platform_api.research.signal_record import SignalRecord
from trading_platform_api.signal_outcome_api import (
    SignalOutcomeStore,
    run_signal_outcomes,
)

D = Decimal
DAY = timedelta(days=1)
START = datetime(2024, 1, 1, tzinfo=UTC)
COSTS = CostAssumptions()
TAG = ("ABOVE_200D", "MID", "f" * 64)


def walk(
    count: int, seed: int = 5, start: datetime = START, swing: int = 40
) -> tuple[Candle, ...]:
    """SYNTHETIC daily random walk (no real prices)."""
    rng = random.Random(seed)
    price = D(100)
    out = []
    for index in range(count):
        close = (price * (1 + D(rng.randint(-swing, swing)) / D(1000))).quantize(
            D("0.01")
        )
        out.append(
            Candle(
                start + DAY * index,
                price,
                max(price, close) + 1,
                min(price, close) - 1,
                close,
                D(1),
            )
        )
        price = close
    return tuple(out)


def signal_at(
    strategy: FakeStrategy, bars: tuple[Candle, ...], index: int, **changes: object
) -> SignalRecord:
    """The engine's own record for the candle at ``index`` (closed just now)."""
    history = bars[: index + 1]
    arguments: dict[str, object] = dict(
        market="spot",
        symbol="BTCUSDT",
        timeframe="1d",
        candles=history,
        data_quality_status="VALID",
        snapshot_id="synthetic",
        stage="FAIL",
        stage_reason=None,
        costs=COSTS,
        now=history[-1].open_time + DAY,
    )
    arguments.update(changes)
    return evaluate_latest(strategy, **arguments)  # type: ignore[arg-type]


def test_horizon_outcome_is_what_the_next_bars_did() -> None:
    bars = walk(60)
    record = signal_at(FakeStrategy(), bars, 30)
    assert record.side == "NO_TRADE"
    with pytest.raises(OutcomePending, match="HORIZON_NOT_REACHED"):
        horizon_outcome(record, bars[:50], TAG, now=bars[-1].open_time)
    outcome = horizon_outcome(record, bars, TAG, now=bars[-1].open_time)
    base = bars[30].close
    assert outcome.kind == "HORIZON"
    assert outcome.return_1 == bars[31].close / base - 1
    assert outcome.return_5 == bars[35].close / base - 1
    assert outcome.return_20 == bars[50].close / base - 1
    assert outcome.max_adverse_excursion == min(
        D(0), min(b.low for b in bars[31:51]) / base - 1
    )
    assert outcome.max_favourable_excursion == max(
        D(0), max(b.high for b in bars[31:51]) / base - 1
    )
    assert outcome.net_return is None and outcome.entry_time is None
    assert outcome.candles_last_open == bars[50].open_time
    assert outcome.evidence_label == "RESEARCH_NOT_PROVEN"
    assert not outcome.execution_authorized


def test_trade_outcome_replays_the_rule_to_its_own_exit() -> None:
    strategy = FakeStrategy(enter=frozenset({30}), leave=frozenset({36}))
    bars = walk(60, swing=5)  # calm: the 10-point stop is never reached
    record = signal_at(strategy, bars, 30)
    assert record.side == "BUY"
    with pytest.raises(OutcomePending, match="TRADE_OPEN"):
        trade_outcome(record, strategy, bars[:35], TAG, now=bars[-1].open_time)
    outcome = trade_outcome(record, strategy, bars, TAG, now=bars[-1].open_time)
    expected = run_segment(
        bars, strategy.signals(bars), COSTS, start=30, end=len(bars)
    ).trades[0]
    assert outcome.kind == "TRADE"
    assert (outcome.entry_time, outcome.exit_time) == (
        bars[31].open_time,
        bars[37].open_time,
    )
    assert outcome.exit_reason == expected.exit_reason
    assert outcome.net_return == expected.net_return
    assert outcome.funding_return == 0
    assert outcome.bars_held == expected.bars_held
    held = bars[31:37]
    assert outcome.max_adverse_excursion == min(
        D(0),
        min([b.low for b in held] + [expected.exit_price]) / expected.entry_price - 1,
    )
    assert outcome.return_1 is None


def test_stop_exit_and_usdm_funding() -> None:
    strategy = FakeStrategy(enter=frozenset({30}))
    bars = list(walk(60))
    # SYNTHETIC crash on bar 33 trades through the 10-point stop.
    bars[33] = replace(bars[33], low=bars[33].low - 40)
    bars = tuple(bars)
    record = signal_at(strategy, bars, 30, market="usdm", symbol="XAUUSDT")
    with pytest.raises(OutcomePending, match="FUNDING_UNAVAILABLE"):
        trade_outcome(record, strategy, bars, TAG, now=bars[-1].open_time)
    settle = bars[32].open_time + timedelta(hours=8)
    funding = {bars[31].open_time: D("0.001"), settle: D("0.0002")}
    marks = {bars[31].open_time: D(100), settle: D(110)}
    outcome = trade_outcome(
        record,
        strategy,
        bars,
        TAG,
        now=bars[-1].open_time,
        funding=funding,
        marks=marks,
    )
    assert outcome.exit_reason == "STOP"
    # The settlement at the entry open is before the entry: not paid.
    assert outcome.funding_return == -D("0.0002") * D(110) / outcome.entry_fill
    trade = run_segment(bars, strategy.signals(bars), COSTS, start=30, end=60).trades[0]
    assert outcome.net_return == trade.net_return + outcome.funding_return


def test_a_replay_that_disagrees_with_the_signal_fails_closed() -> None:
    bars = walk(60)
    record = signal_at(FakeStrategy(enter=frozenset({30})), bars, 30)
    with pytest.raises(OutcomeUnresolvable, match="REPLAY_HAS_NO_ENTRY"):
        trade_outcome(record, FakeStrategy(), bars, TAG, now=bars[-1].open_time)
    other = FakeStrategy(enter=frozenset({30}), content_sha256="b" * 64)
    with pytest.raises(OutcomeUnresolvable, match="STRATEGY_DIGEST_CHANGED"):
        trade_outcome(record, other, bars, TAG, now=bars[-1].open_time)


def test_regime_tags_btc_trend_and_own_volatility_tercile() -> None:
    btc = tuple(
        Candle(START + DAY * i, D(100 + i), D(101 + i), D(99 + i), D(100 + i), D(1))
        for i in range(250)
    )  # SYNTHETIC rising series: above its 200-day average
    close = btc[-1].open_time + DAY
    calm_then_wild = walk(400, seed=1)
    trend, tercile, digest = regime(close, btc, calm_then_wild[:10])
    assert (trend, tercile) == ("ABOVE_200D", "UNAVAILABLE")
    falling = tuple(replace(c, close=D(400 - i)) for i, c in enumerate(btc))
    assert regime(close, falling, ())[0] == "BELOW_200D"
    own = tuple(
        Candle(
            START + DAY * i, D(100), D(100), D(100), D(100 + (i % 2) * (i // 40)), D(1)
        )
        for i in range(400)
    )  # SYNTHETIC: daily swings grow over time, so the latest is HIGH
    own_close = own[-1].open_time + DAY
    assert regime(own_close, btc, own)[1] == "HIGH"
    assert regime(btc[0].open_time, btc, own)[0] == "UNAVAILABLE"
    assert len(digest) == 64


def test_record_rules_and_lineage_round_trip() -> None:
    bars = walk(60)
    outcome = horizon_outcome(
        signal_at(FakeStrategy(), bars, 30), bars, TAG, now=bars[-1].open_time
    )
    assert key_for(outcome).contract_id == "C-111"
    assert decode(encode(outcome)) == outcome
    with pytest.raises(ValueError, match="BUY/SELL outcomes are trades"):
        replace(outcome, kind="TRADE")
    with pytest.raises(ValueError, match="volatility"):
        replace(outcome, regime_volatility="EXTREME")


# ------------------------------------------------------------------- the job


@dataclass
class FakeSpot:
    """SYNTHETIC snapshots: the same daily walk for every symbol."""

    bars: tuple[Candle, ...]
    repository: None = None  # no older persisted snapshots to stitch

    async def read(self, *, instrument_id, timeframe, as_of, limit, correlation_id):
        return served(instrument_id.replace("-SPOT", "").replace("-", ""), self.bars)


@dataclass
class FakeSignals:
    saved: dict[str, SignalRecord]

    async def get(self, signal_id: str) -> SignalRecord:
        return self.saved[signal_id]


@dataclass
class FakeOutcomes:
    saved: dict[str, SignalOutcomeRecord] = field(default_factory=dict)
    signals: dict[str, SignalRecord] = field(default_factory=dict)

    async def pending_signal_ids(self, limit: int) -> list[str]:
        return [key for key in self.signals if key not in self.saved][:limit]

    async def all(self) -> list[SignalOutcomeRecord]:
        return list(self.saved.values())

    async def find(self, signal_id: str) -> SignalOutcomeRecord | None:
        return self.saved.get(signal_id)

    async def append(self, record: SignalOutcomeRecord):
        if record.outcome_id in self.saved:
            return self.saved[record.outcome_id], False
        self.saved[record.outcome_id] = record
        return record, True


def test_job_appends_decided_outcomes_once_and_leaves_the_rest_pending() -> None:
    bars = walk(60)
    decided = signal_at(FakeStrategy(), bars, 30)
    recent = signal_at(FakeStrategy(), bars, 50)
    unknown = replace(decided, strategy_id="not-registered", side="NO_TRADE")
    signals = {str(r.signal_id): r for r in (decided, recent, unknown)}
    outcomes = FakeOutcomes(signals=signals)
    now = bars[-1].open_time + DAY
    result = asyncio.run(
        run_signal_outcomes(FakeSpot(bars), FakeSignals(signals), outcomes, now=now)  # type: ignore[arg-type]
    )
    assert result["counts"] == {"STORED": 2, "PENDING": 1, "UNRESOLVABLE": 0}
    assert result["reasons"] == {"HORIZON_NOT_REACHED": 1}
    assert str(decided.signal_id) in outcomes.saved
    stored = outcomes.saved[str(decided.signal_id)]
    assert stored.regime_btc_trend in {"ABOVE_200D", "BELOW_200D", "UNAVAILABLE"}
    again = asyncio.run(
        run_signal_outcomes(FakeSpot(bars), FakeSignals(signals), outcomes, now=now)  # type: ignore[arg-type]
    )
    assert again["counts"]["STORED"] == 0 and again["examined"] == 1
    assert not any(result["authority"].values())


def test_a_signal_older_than_the_read_window_stays_pending_not_lost() -> None:
    """Codex on #653: history beyond the latest window is stitched from older
    snapshots; when none cover it, the signal stays pending (never unresolvable)."""
    from trading_platform_api.signal_outcome_api import history_starts

    bars = walk(80)
    old = signal_at(FakeStrategy(), bars, 30)
    buy = signal_at(FakeStrategy(enter=frozenset({40})), bars, 40)
    starts = history_starts([old, buy])
    assert starts[("spot", "BTCUSDT", "1d")] == bars[40].open_time + DAY - DAY * 501
    signals = {str(old.signal_id): old}
    outcomes = FakeOutcomes(signals=signals)
    recent_window = FakeSpot(bars[40:])  # the latest read no longer has bar 30
    result = asyncio.run(
        run_signal_outcomes(
            recent_window, FakeSignals(signals), outcomes, now=bars[-1].open_time + DAY
        )  # type: ignore[arg-type]
    )
    assert result["counts"] == {"STORED": 0, "PENDING": 1, "UNRESOLVABLE": 0}
    assert result["reasons"] == {"SIGNAL_CANDLE_NOT_IN_HISTORY": 1}


def test_api_runs_locally_lists_labelled_outcomes_and_reads_one() -> None:
    from test_spot_research_api import client_for

    bars = walk(60)
    decided = signal_at(FakeStrategy(), bars, 30)
    signals = {str(decided.signal_id): decided}
    origin = "http://127.0.0.1:5173"
    with client_for(FakeSpot(bars), allowed_origin=origin) as client:  # type: ignore[arg-type]
        assert client.get("/api/research/signal-outcomes").status_code == 503
        client.app.state.signal_store = FakeSignals(signals)  # type: ignore[attr-defined]
        outcomes = FakeOutcomes(signals=signals)
        client.app.state.signal_outcome_store = outcomes  # type: ignore[attr-defined]
        refused = client.post("/api/research/signal-outcomes/run")
        assert refused.json()["code"] == "SIGNAL_OUTCOMES_ORIGIN_REQUIRED"
        ran = client.post(
            "/api/research/signal-outcomes/run", headers={"Origin": origin}
        )
        assert ran.status_code == 200, ran.text
        assert ran.json()["counts"]["STORED"] == 1
        listed = client.get("/api/research/signal-outcomes?symbol=BTCUSDT").json()
        assert listed["total"] == 1 and "NOT PROVEN" in listed["label"]
        item = listed["items"][0]
        assert item["signal_id"] == str(decided.signal_id)
        assert item["execution_authorized"] is False and "NOT PROVEN" in item["label"]
        assert (
            client.get("/api/research/signal-outcomes?symbol=ETHUSDT").json()["total"]
            == 0
        )
        one = client.get(f"/api/research/signal-outcomes/{decided.signal_id}")
        assert one.status_code == 200 and one.json()["kind"] == "HORIZON"
        missing = client.get(
            "/api/research/signal-outcomes/00000000-0000-5000-8000-000000000000"
        )
        assert missing.status_code == 404


# ------------------------------------------------------------ real PostgreSQL


@pytest.mark.skipif(
    not os.environ.get("LINEAGE_TEST_DATABASE_URL"),
    reason="Real PostgreSQL requires LINEAGE_TEST_DATABASE_URL (enabled in Product CI).",
)
def test_outcome_store_appends_once_and_lists_pending_signals(fresh_database) -> None:
    from trading_platform_api.signal_store import SignalStore

    engine = create_async_engine(fresh_database, poolclass=NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    signals, outcomes = SignalStore(sessions), SignalOutcomeStore(sessions)
    bars = walk(60)
    first = signal_at(FakeStrategy(), bars, 30)
    second = signal_at(FakeStrategy(), bars, 31)

    async def run() -> None:
        for record in (first, second):
            await signals.append(record)
        pending = await outcomes.pending_signal_ids(10)
        assert set(pending) == {str(first.signal_id), str(second.signal_id)}
        outcome = horizon_outcome(first, bars, TAG, now=bars[-1].open_time)
        assert (await outcomes.append(outcome)) == (outcome, True)
        later = replace(outcome, computed_at=outcome.computed_at + DAY)
        assert (await outcomes.append(later)) == (outcome, False)  # first wins
        assert await outcomes.pending_signal_ids(10) == [str(second.signal_id)]
        assert await outcomes.find(str(first.signal_id)) == outcome
        assert await outcomes.all() == [outcome]
        await engine.dispose()

    asyncio.run(run())


from test_forward_api_postgresql import fresh_database as fresh_database  # noqa: E402
from test_lineage_postgresql import database_url as database_url  # noqa: E402
