"""Focused tests for the signal-engine runner (SE2, #580).

All candles, snapshots, strategies and verdicts here are SYNTHETIC fixtures;
none of them represents real market data, a real signal or a real result.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from trading_platform_api import signal_engine_api
from trading_platform_api.research.backtest import CostAssumptions
from trading_platform_api.research.candles import Candle
from trading_platform_api.research.signal_engine import (
    FRESHNESS_RULE,
    dataset_sha256,
    evaluate_latest,
    latest_closed_open,
)
from trading_platform_api.research.signal_record import SignalRecord
from trading_platform_api.research.strategy import StrategySignals
from trading_platform_api.signal_engine_api import run_signal_engine
from trading_platform_api.signal_store import SignalConflictError
from trading_platform_api.spot_research import SpotResearchError

DAY = timedelta(days=1)
NOW = datetime(2026, 12, 4, 12, 30, tzinfo=UTC)
LAST_CLOSED = datetime(2026, 12, 3, tzinfo=UTC)
COSTS = CostAssumptions()


def candles(count: int = 6, last: datetime = LAST_CLOSED) -> tuple[Candle, ...]:
    """SYNTHETIC flat-ish daily candles ending at ``last``."""
    start = last - DAY * (count - 1)
    return tuple(
        Candle(
            start + DAY * i,
            Decimal(100 + i),
            Decimal(102 + i),
            Decimal(98 + i),
            Decimal(101 + i),
            Decimal(1),
        )
        for i in range(count)
    )


@dataclass(frozen=True)
class FakeStrategy:
    """SYNTHETIC strategy: enter/exit flags per bar index, first tradable 2."""

    enter: frozenset[int] = frozenset()
    leave: frozenset[int] = frozenset()
    strategy_id: str = "synthetic-strategy"
    version: int = 1
    content_sha256: str = "a" * 64
    max_bars_held: int | None = None

    def signals(self, bars: tuple[Candle, ...]) -> StrategySignals:
        n = len(bars)
        return StrategySignals(
            tuple(i in self.enter for i in range(n)),
            tuple(i in self.leave for i in range(n)),
            tuple(Decimal(10) for _ in range(n)),
            2,
            max_bars_held=self.max_bars_held,
        )


def evaluate(strategy: FakeStrategy, **changes: object) -> SignalRecord:
    arguments: dict[str, object] = dict(
        market="spot",
        symbol="BTCUSDT",
        timeframe="1d",
        candles=candles(),
        data_quality_status="VALID",
        snapshot_id="synthetic-snapshot",
        stage="FORWARD_PASS",
        stage_reason=None,
        costs=COSTS,
        now=NOW,
    )
    arguments.update(changes)
    return evaluate_latest(strategy, **arguments)  # type: ignore[arg-type]


def test_freshness_rule_is_the_latest_closed_candle() -> None:
    assert latest_closed_open("1d", NOW) == LAST_CLOSED
    assert latest_closed_open("4h", NOW) == datetime(2026, 12, 4, 8, tzinfo=UTC)
    stale = evaluate(
        FakeStrategy(enter=frozenset({5})), candles=candles(last=LAST_CLOSED - DAY)
    )
    assert (stale.side, stale.data_fresh, stale.actionable) == (
        "NO_TRADE",
        False,
        False,
    )
    assert stale.reason_codes[:2] == ("DATA_STALE", FRESHNESS_RULE)
    assert stale.candle_close_time == LAST_CLOSED
    with pytest.raises(ValueError, match="not closed"):
        evaluate(FakeStrategy(), candles=candles(last=LAST_CLOSED + DAY))


def test_entry_on_last_close_is_buy_and_actionable_only_at_forward_pass() -> None:
    record = evaluate(FakeStrategy(enter=frozenset({5})))
    assert (record.side, record.actionable, record.reason_codes) == ("BUY", True, ())
    assert record.candle_close_time == LAST_CLOSED + DAY
    assert record.simulated_entry == Decimal(106) * Decimal("1.0005")
    assert record.simulated_stop == record.simulated_entry - 10
    assert record.simulated_size_fraction == Decimal(1)
    assert record.dataset_sha256 == dataset_sha256(candles())
    failed = evaluate(
        FakeStrategy(enter=frozenset({5})), stage="FAIL", stage_reason="HISTORICAL_FAIL"
    )
    assert failed.side == "BUY" and not failed.actionable
    assert failed.reason_codes == (
        "STRATEGY_FAILED_VALIDATION",
        "RESEARCH_ONLY_STAGE_FAIL",
        "HISTORICAL_FAIL",
    )


def test_position_state_gives_exit_hold_or_no_entry() -> None:
    held = FakeStrategy(enter=frozenset({2}))
    assert evaluate(held).reason_codes == ("POSITION_HELD_NO_EXIT",)
    assert (
        evaluate(FakeStrategy(enter=frozenset({2}), leave=frozenset({5}))).side
        == "EXIT"
    )
    timed = FakeStrategy(enter=frozenset({2}), max_bars_held=3)
    assert evaluate(timed).side == "EXIT"
    flat = evaluate(FakeStrategy())
    assert (flat.side, flat.reason_codes) == ("NO_TRADE", ("NO_ENTRY_SIGNAL",))


def test_invalid_data_and_warmup_fail_closed() -> None:
    bad = evaluate(FakeStrategy(enter=frozenset({5})), data_quality_status="DEGRADED")
    assert (bad.side, bad.reason_codes[0]) == ("NO_TRADE", "DATA_INVALID")
    warm = evaluate(FakeStrategy(enter=frozenset({1})), candles=candles(2))
    assert (warm.side, warm.reason_codes) == ("NO_TRADE", ("WARMUP",))
    changed = candles()[:-1] + (
        candles()[-1].__class__(LAST_CLOSED, *[Decimal(7)] * 5),
    )
    assert dataset_sha256(changed) != dataset_sha256(candles())


def served(symbol: str, bars: tuple[Candle, ...]) -> dict[str, object]:
    """SYNTHETIC snapshot read in the shape the Spot research API serves."""
    return {
        "symbol": symbol,
        "snapshot_id": f"synthetic-{symbol}",
        "data_quality": {"status": "VALID"},
        "candles": [
            {
                "open_time": c.open_time.isoformat(),
                "metrics": {
                    k: {"value": str(getattr(c, k))}
                    for k in ("open", "high", "low", "close", "volume")
                },
            }
            for c in bars
        ],
    }


@dataclass
class FakeSpot:
    missing: str = "XRP-USDT-SPOT"
    shift: Decimal = Decimal(0)
    reads: list[tuple[str, str]] = field(default_factory=list)

    async def read(self, *, instrument_id, timeframe, as_of, limit, correlation_id):
        self.reads.append((instrument_id, timeframe))
        if instrument_id == self.missing:
            raise SpotResearchError(
                status=404, code="SPOT_SNAPSHOT_NOT_FOUND", title="t", detail="d"
            )
        step = DAY if timeframe == "1d" else timedelta(hours=4)
        last = (
            datetime.fromtimestamp(
                int(NOW.timestamp())
                // int(step.total_seconds())
                * int(step.total_seconds()),
                UTC,
            )
            - step
        )
        bars = tuple(
            Candle(
                last - step * (299 - i),
                Decimal(100) + self.shift,
                Decimal(101),
                Decimal(99),
                Decimal(100),
                Decimal(1),
            )
            for i in range(300)
        )
        return served(instrument_id.replace("-SPOT", "").replace("-", ""), bars)


class FakeForward:
    async def latest_verdict(self, strategy_sha256):
        return None


@dataclass
class FakeStore:
    """In-memory stand-in with the SignalStore append contract."""

    saved: dict[object, SignalRecord] = field(default_factory=dict)

    async def append(self, record):
        old = self.saved.get(record.signal_id)
        if old is None:
            self.saved[record.signal_id] = record
            return record, True
        if old.dataset_sha256 != record.dataset_sha256:
            raise SignalConflictError("changed")
        return old, False


def test_runner_evaluates_every_strategy_and_pair_and_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from trading_platform_api.futures_api import ROOT_ENV

    monkeypatch.delenv(ROOT_ENV, raising=False)  # no XAUUSDT files: fail closed
    spot, store = FakeSpot(), FakeStore()
    result = asyncio.run(run_signal_engine(spot, FakeForward(), store, now=NOW))  # type: ignore[arg-type]
    items = result["items"]
    assert result["label"] == signal_engine_api.LABEL
    assert result["authority"] == dict.fromkeys(
        ("qualification_authorized", "approval_authorized", "execution_authorized"),
        False,
    )
    # 2 protocol v2 + 8 tournament shadow entries (C9 = trend-daily-regime) x 5,
    # plus C2 on PAXGUSDT (SE-G1).
    # ... plus R1 on the XAUUSDT perpetual (#633), UNAVAILABLE without its files.
    assert len(items) == 52 and len(store.saved) == 41
    assert {
        (i["strategy_id"], i["timeframe"]) for i in items if not i["candidate_id"]
    } == {
        ("range-reversion-4h", "4h"),
        ("trend-daily-regime", "1d"),
    }
    missing = [i for i in items if i["status"] == "UNAVAILABLE"]
    assert {i["instrument_id"] for i in missing} == {"XRP-USDT-SPOT", "XAUUSDT"}
    assert all(
        i["reason_codes"]
        == (
            ["XAU_FORWARD_DATA_UNAVAILABLE"]
            if i["market"] == "usdm"
            else ["SPOT_SNAPSHOT_NOT_FOUND"]
        )
        for i in missing
    )
    # One snapshot read per (pair, timeframe) per run, shared by the entries;
    # PAXG is read once more for its E2v stage history.
    assert len(set(spot.reads)) == 11
    assert len(spot.reads) == 12 and spot.reads.count(("PAXG-USDT-SPOT", "1d")) == 2
    stored = [i for i in items if i["status"] == "STORED"]
    assert all(not i["actionable"] and i["data_fresh"] for i in stored)
    v2 = [i for i in stored if i["stage_source"] == "PROTOCOL_V2"]
    shadow = [i for i in stored if i["stage_source"] == "TOURNAMENT_V1_SHADOW"]
    paxg = [i for i in stored if i["stage_source"] == "PAXG_FORWARD_E2V"]
    assert len(v2) == 8 and len(shadow) == 32 and len(paxg) == 1
    assert all(i["validation_stage"] == "NOT_VALIDATED" for i in v2)
    assert all("NO_HISTORICAL_VERDICT_RECORDED" in i["reason_codes"] for i in v2)
    assert all(i["validation_stage"] == "FAIL" for i in shadow)
    assert all(
        {"STRATEGY_FAILED_VALIDATION", "TOURNAMENT_V1_RECORDED_FAIL"}
        <= set(i["reason_codes"])
        for i in shadow
    )
    assert all(i["side"] != "SELL" for i in stored)

    again = asyncio.run(run_signal_engine(spot, FakeForward(), store, now=NOW))  # type: ignore[arg-type]
    assert {i["status"] for i in again["items"]} == {"ALREADY_RECORDED", "UNAVAILABLE"}
    changed = FakeSpot(shift=Decimal("0.5"))
    conflict = asyncio.run(run_signal_engine(changed, FakeForward(), store, now=NOW))  # type: ignore[arg-type]
    assert {i["status"] for i in conflict["items"]} == {"CONFLICT", "UNAVAILABLE"}


def test_run_endpoint_is_local_origin_bound_and_fails_closed_without_storage() -> None:
    from test_spot_research_api import client_for

    origin = "http://127.0.0.1:5173"
    path = "/api/research/signal-engine/run"
    with client_for(FakeSpot(), allowed_origin=origin) as client:  # type: ignore[arg-type]
        assert client.post(path).status_code == 403
        missing = client.post(path, headers={"origin": origin})
        assert missing.status_code == 503
        assert missing.json()["code"] == "SIGNAL_ENGINE_STORAGE_UNAVAILABLE"
        client.app.state.forward_service = FakeForward()  # type: ignore[attr-defined]
        client.app.state.signal_store = FakeStore()  # type: ignore[attr-defined]
        assert client.get(path).status_code == 405
        ran = client.post(path, headers={"origin": origin})
        assert ran.status_code == 200, ran.text
        assert ran.headers["cache-control"] == "no-store"
        assert len(ran.json()["items"]) == 52
        registry = client.get("/api/research/signal-engine/registry")
        assert registry.status_code == 200, registry.text
        entries = registry.json()["entries"]
        assert len(entries) == 12
        assert all(not e["actionable_possible"] for e in entries)
        assert {e["candidate_id"] for e in entries} == {
            None,
            "C1",
            "C2",
            "C3",
            "C4",
            "C5",
            "C6",
            "C7",
            "C8",
        }


def test_runner_evaluates_only_the_given_targets() -> None:
    spot, store = FakeSpot(), FakeStore()
    targets = frozenset({("4h", "BTC-USDT-SPOT"), ("4h", "ETH-USDT-SPOT")})
    result = asyncio.run(
        run_signal_engine(spot, FakeForward(), store, now=NOW, targets=targets)  # type: ignore[arg-type]
    )
    assert {(i["timeframe"], i["instrument_id"]) for i in result["items"]} == targets
    assert all(timeframe == "4h" for _, timeframe in spot.reads)


def test_registry_lists_v2_and_tournament_shadow_once() -> None:
    from trading_platform_api.research.engine_registry import (
        ENGINE_REGISTRY,
        TOURNAMENT_V1_SHADOW,
    )
    from trading_platform_api.research.strategy import TOURNAMENT_CANDIDATES

    keys = [(entry.key, entry.instruments) for entry in ENGINE_REGISTRY]
    assert len(keys) == len(set(keys)) == 12
    shadow = [e for e in ENGINE_REGISTRY if e.stage_source == TOURNAMENT_V1_SHADOW]
    assert [e.candidate_id for e in shadow] == [f"C{n}" for n in range(1, 9)]
    c9 = dict(TOURNAMENT_CANDIDATES)["C9"]
    v2 = {e.strategy.strategy_id: e for e in ENGINE_REGISTRY if not e.candidate_id}
    assert v2[c9.strategy_id].strategy.content_sha256 == c9.content_sha256
    assert all(e.timeframe == "1d" and e.market == "spot" for e in shadow)
    assert all(
        len(e.instruments) == 5
        for e in ENGINE_REGISTRY
        if e.stage_source not in ("PAXG_FORWARD_E2V", "XAU_FORWARD_R1")
    )


def test_registry_lists_c2_on_paxg_staged_by_the_e2v_tracker() -> None:
    """SE-G1 (#625): C2 ema-cross-1d v1 on PAXGUSDT 1d, Spot."""
    from trading_platform_api.research.engine_registry import (
        ENGINE_REGISTRY,
        PAXG_FORWARD_E2V,
    )

    (entry,) = [e for e in ENGINE_REGISTRY if e.stage_source == PAXG_FORWARD_E2V]
    assert (
        entry.describe()
        == {
            "strategy_id": "ema-cross-1d",
            "version": 1,
            "strategy_sha256": (
                "f0f80642028d59e360ed34f26cb287275c7665016524e08b12f3817be44fbfb2"  # pragma: allowlist secret
            ),
            "candidate_id": "C2",
            "market": "spot",
            "instruments": ["PAXG-USDT-SPOT"],
            "timeframe": "1d",
            "stage_source": PAXG_FORWARD_E2V,
        }
    )


def test_paxg_record_is_forward_testing_research_and_fails_closed() -> None:
    """SYNTHETIC flat PAXG candles: no trade, so the E2v review point is not
    reached; the record is stored as research, never actionable."""
    paxg = frozenset({("1d", "PAXG-USDT-SPOT")})
    spot, store = FakeSpot(), FakeStore()
    result = asyncio.run(
        run_signal_engine(spot, FakeForward(), store, now=NOW, targets=paxg)  # type: ignore[arg-type]
    )
    (item,) = result["items"]
    assert item["status"] == "STORED" and item["symbol"] == "PAXGUSDT"
    assert item["stage_source"] == "PAXG_FORWARD_E2V"
    assert item["validation_stage"] == "FORWARD_TESTING"
    assert item["actionable"] is False and item["data_fresh"] is True
    assert "RESEARCH_ONLY_STAGE_FORWARD_TESTING" in item["reason_codes"]
    (record,) = store.saved.values()
    assert record.symbol == "PAXGUSDT" and record.actionable is False

    # History that does not reach the latest closed day: stage unverified.
    late = asyncio.run(
        run_signal_engine(
            FakeSpot(),
            FakeForward(),  # type: ignore[arg-type]
            FakeStore(),  # type: ignore[arg-type]
            now=NOW + DAY,
            targets=paxg,
        )
    )
    assert late["items"][0]["validation_stage"] == "NOT_VALIDATED"
    assert late["items"][0]["actionable"] is False
    # No PAXG snapshot: nothing recorded.
    gone = FakeSpot(missing="PAXG-USDT-SPOT")
    none = asyncio.run(
        run_signal_engine(gone, FakeForward(), FakeStore(), now=NOW, targets=paxg)  # type: ignore[arg-type]
    )
    assert none["items"][0]["status"] == "UNAVAILABLE"
