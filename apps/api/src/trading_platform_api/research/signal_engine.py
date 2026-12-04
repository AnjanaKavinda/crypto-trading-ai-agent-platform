"""Signal-engine evaluation of one strategy on its latest closed candle (SE2).

Owner direction 2026-12-04 (#516 ``owner-answer:order-flow-desk``, SE2 issue
#580). For one registered strategy version, market, symbol and timeframe the
engine replays the frozen strategy rules (``research/strategy.py``, unchanged)
over the candles of one persisted snapshot and turns the decision known at the
LAST closed candle into a C-110 ``SignalRecord``: signal at that close, any
simulated fill at the next open.

Freshness rule (the single written rule; ``claude-correction:se2-from-se1-review``):
the data is fresh only when the snapshot's last candle is the most recent
closed candle for that timeframe at evaluation time, i.e. its open time equals
``floor(now, timeframe) - timeframe``. Otherwise the record is NO_TRADE with
``DATA_STALE`` and ``FRESHNESS_RULE_LAST_CANDLE_IS_LATEST_CLOSED``.

Fail closed, in this order, always as NO_TRADE with explicit reasons:
``DATA_INVALID`` (quality not VALID), ``DATA_STALE`` (rule above), ``WARMUP``
(not enough candles for the strategy's indicators). A strategy whose stage is
FAIL carries ``STRATEGY_FAILED_VALIDATION``; any stage other than FORWARD_PASS
is research only (``RESEARCH_ONLY_STAGE_<stage>``). ``actionable`` stays the
C-110 derivation: FORWARD_PASS and VALID, fresh data and not NO_TRADE.

Position state: the long position (if any) at the last close is the one the
backtest engine holds when it replays the rules over this snapshot from the
strategy's first tradable candle. A flat strategy with an entry signal gives
BUY; a held position with a signal or time exit gives EXIT; anything else is
NO_TRADE (``NO_ENTRY_SIGNAL`` or ``POSITION_HELD_NO_EXIT``). Spot is long-only:
the engine never emits SELL on Spot.

The simulated entry is a reference level only: the signal close moved against
the trade by the modelled slippage (the real simulated fill is the next open).
Research evidence only: no order path, no exchange keys, no authority.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Protocol

from trading_platform_api.contracts.serialization import canonical_sha256
from trading_platform_api.research.backtest import CostAssumptions, run_segment
from trading_platform_api.research.candles import TIMEFRAME_SECONDS, Candle
from trading_platform_api.research.signal_record import (
    SignalIndicatorValue,
    SignalRecord,
)
from trading_platform_api.research.strategy import StrategySignals

FRESHNESS_RULE = "FRESHNESS_RULE_LAST_CANDLE_IS_LATEST_CLOSED"


class EngineStrategy(Protocol):
    @property
    def strategy_id(self) -> str: ...

    @property
    def version(self) -> int: ...

    @property
    def content_sha256(self) -> str: ...

    def signals(self, candles: tuple[Candle, ...]) -> StrategySignals: ...


def latest_closed_open(timeframe: str, now: datetime) -> datetime:
    """Open time of the most recent fully closed candle at ``now``."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware.")
    seconds = TIMEFRAME_SECONDS[timeframe]
    floor = int(now.astimezone(UTC).timestamp()) // seconds * seconds
    return datetime.fromtimestamp(floor - seconds, UTC)


def dataset_sha256(candles: Sequence[Candle]) -> str:
    """Deterministic digest of exactly the candles the engine evaluated."""
    return canonical_sha256(
        tuple(
            (
                item.open_time.astimezone(UTC).isoformat(),
                str(item.open),
                str(item.high),
                str(item.low),
                str(item.close),
                str(item.volume),
            )
            for item in candles
        )
    )


def _decision(
    candles: tuple[Candle, ...], signals: StrategySignals, costs: CostAssumptions
) -> tuple[str, str | None]:
    """(side, reason) at the last close from the replayed position state."""
    last = len(candles) - 1
    segment = run_segment(
        candles, signals, costs, start=signals.first_tradable_index, end=len(candles)
    )
    held = next((t for t in segment.trades if t.exit_reason == "END_OF_SEGMENT"), None)
    if held is None:
        if signals.enter_long[last]:
            return "BUY", None
        return "NO_TRADE", "NO_ENTRY_SIGNAL"
    time_exit = (
        signals.max_bars_held is not None and held.bars_held >= signals.max_bars_held
    )
    if signals.exit_long[last] or time_exit:
        return "EXIT", None
    return "NO_TRADE", "POSITION_HELD_NO_EXIT"


def evaluate_latest(
    strategy: EngineStrategy,
    *,
    market: str,
    symbol: str,
    timeframe: str,
    candles: Sequence[Candle],
    data_quality_status: str,
    snapshot_id: str | None,
    stage: str,
    stage_reason: str | None,
    costs: CostAssumptions,
    now: datetime,
) -> SignalRecord:
    """One C-110 record for the last candle of ``candles`` (see module doc)."""
    candles = tuple(candles)
    if not candles:
        raise ValueError("The signal engine needs at least one candle.")
    step = timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
    last = candles[-1]
    if last.open_time + step > now:
        raise ValueError("The snapshot contains a candle that has not closed.")
    reasons: list[str] = []
    if stage == "FAIL":
        reasons.append("STRATEGY_FAILED_VALIDATION")
    if stage != "FORWARD_PASS":
        reasons.append(f"RESEARCH_ONLY_STAGE_{stage}")
    if stage_reason and stage_reason not in reasons:
        reasons.append(stage_reason)
    fresh = last.open_time == latest_closed_open(timeframe, now)
    side = "NO_TRADE"
    signals: StrategySignals | None = None
    if data_quality_status != "VALID":
        reasons.insert(0, "DATA_INVALID")
    elif not fresh:
        reasons[:0] = ["DATA_STALE", FRESHNESS_RULE]
    else:
        signals = strategy.signals(candles)
        if len(candles) <= signals.first_tradable_index:
            reasons.insert(0, "WARMUP")
            signals = None
        else:
            side, reason = _decision(candles, signals, costs)
            if reason is not None:
                reasons.append(reason)
    entry = stop = size = None
    indicators = [SignalIndicatorValue("close", last.close)]
    if side == "BUY":
        assert signals is not None
        index = len(candles) - 1
        entry = last.close * (Decimal(1) + costs.slippage_rate)
        distance = signals.stop_distance[index]
        if not signals.stopless and distance is not None:
            indicators.append(SignalIndicatorValue("stop_distance", distance))
            stop = entry - distance if entry - distance > 0 else None
        fraction = (
            signals.position_fraction[index]
            if signals.position_fraction is not None
            else None
        )
        size = fraction if fraction is not None else Decimal(1)
    return SignalRecord(
        strategy_id=strategy.strategy_id,
        strategy_version=str(strategy.version),
        strategy_sha256=strategy.content_sha256,
        market=market,
        symbol=symbol,
        timeframe=timeframe,
        candle_close_time=last.open_time + step,
        side=side,
        validation_stage=stage,
        data_quality_status=data_quality_status,
        data_fresh=fresh,
        reason_codes=tuple(reasons),
        snapshot_id=snapshot_id,
        dataset_sha256=dataset_sha256(candles),
        indicator_values=tuple(indicators),
        simulated_entry=entry,
        simulated_stop=stop,
        simulated_target=None,
        simulated_size_fraction=size,
        fee_bps=costs.fee_bps_per_side,
        slippage_bps=costs.slippage_bps_per_side,
        created_at=now.astimezone(UTC),
    )
