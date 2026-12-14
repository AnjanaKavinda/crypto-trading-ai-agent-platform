"""Signal position view: what the frozen rule did after one C-110 signal.

``GET /api/signals/{signal_id}/position`` (#516 ``owner-answer:signal-boxes-api``)
serves the fields the approved signal position boxes need. Everything is
computed on read from the stored C-110 signal, the stored C-111 outcome (if
any) and the same validated candles and costs C-111 uses. Nothing new is
persisted and no contract changes.

- **Position** (BUY only; there is no short code path): ``AWAITING_ENTRY``
  until the candle after the signal is in the validated candles; then the
  entry at the backtest's fill (next open x (1 + slippage)), the stop at fill
  (fill - the strategy's stop distance at the signal bar), 1R/2R reference
  levels (never targets) and, while ``OPEN``, the bars held, the unrealised
  return marked to the latest closed candle (entry costs only), the trailed
  stop and the live rule-exit level. ``CLOSED`` comes from the stored C-111
  outcome only; the replay is used for open positions. Anything that cannot
  be verified is ``UNAVAILABLE`` with a reason (fail closed).
- **Strategy facts**: stop or no stop, trailing stop, time exit, whether a
  target is defined (no engine strategy defines one) and the exit rule text.
- **Tested expectations**: the candidate's pooled trade statistics from the
  study report whose sha256 the trial ledger records, verified by hashing the
  file; never computed here.

SIMULATED research evidence: no order path, no exchange keys, no authority.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from trading_platform_api.research.backtest import CostAssumptions, run_segment
from trading_platform_api.research.candles import TIMEFRAME_SECONDS, Candle
from trading_platform_api.research.engine_registry import ENGINE_REGISTRY
from trading_platform_api.research.signal_engine import (
    EngineStrategy,
    latest_closed_open,
)
from trading_platform_api.research.signal_outcome import SignalOutcomeRecord
from trading_platform_api.research.signal_record import SignalRecord
from trading_platform_api.research.strategy import StrategySignals
from trading_platform_api.research.trial_ledger import (
    LEDGER_PATH,
    LedgerError,
    TrialRow,
    load,
)

NOTICE = "RESEARCH — not an order"
POSITION_LABEL = (
    "SIMULATED position replayed from the frozen strategy rule; RESEARCH — not an order"
)
FILL_CONVENTION = "next candle open x (1 + slippage), the backtest's fill"
R_LABEL = "reference, not a target"
UNREALISED_LABEL = (
    "unrealised, marked to the last closed candle's close, net of entry costs "
    "only (entry slippage and fee; no exit costs; funding not included), per 1 unit of "
    "notional invested"
)
TRAIL_LABEL = (
    "trailed stop after the last closed candle: highest close since entry "
    "minus the trail distance, never lowered"
)
EXPECTATIONS_LABEL = (
    "tested in a recorded study: pooled trades after costs, 1x; history, not a forecast"
)
REPORTS_DIR_ENV = "TRADING_PLATFORM_RESEARCH_REPORTS_DIR"
MAX_REPORT_FILES = 500
MAX_REPORT_BYTES = 512 * 1024 * 1024
# Judged sets of a tournament report, in the order they are searched for the
# signal's symbol (informational sets are never used).
REPORT_SETS = ("S1", "S2", "S3", "S5")
OUTCOMES = {
    "STOP": "STOPPED",
    "SIGNAL_EXIT": "EXITED_BY_RULE",
    "TIME_EXIT": "TIME_EXIT",
}
_BPS = Decimal("10000")

# (path, size, mtime_ns) -> sha256: a report folder is hashed once, not on
# every read. A hit is re-verified on the bytes actually parsed.
_HASHES: dict[tuple[str, int, int], str] = {}


class Unavailable(Exception):
    """A part of the view cannot be verified: served as UNAVAILABLE."""

    def __init__(self, reason: str, detail: str | None = None):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _time(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def registered_strategy(record: SignalRecord) -> EngineStrategy | None:
    for entry in ENGINE_REGISTRY:
        strategy = entry.strategy
        if (
            strategy.strategy_id == record.strategy_id
            and str(strategy.version) == record.strategy_version
        ):
            return strategy
    return None


def strategy_facts(
    record: SignalRecord, strategy: EngineStrategy | None
) -> dict[str, Any]:
    if strategy is None:
        return {"status": "UNAVAILABLE", "reason": "STRATEGY_NOT_REGISTERED"}
    if strategy.content_sha256 != record.strategy_sha256:
        return {"status": "UNAVAILABLE", "reason": "STRATEGY_DIGEST_CHANGED"}
    shape = strategy.signals(())
    text = getattr(strategy, "exit_rule_text", None)
    return {
        "status": "AVAILABLE",
        "reason": None,
        "stopless": shape.stopless,
        "trailing_stop": shape.trail_distance is not None,
        "max_bars_held": shape.max_bars_held,
        "target_defined": False,
        "target_level_at_fill": None,
        "exit_rule_text": text() if callable(text) else None,
        "rule_exit_is_price_level": shape.exit_level is not None,
    }


def _signal_index(record: SignalRecord, candles: Sequence[Candle]) -> int:
    step = timedelta(seconds=TIMEFRAME_SECONDS[record.timeframe])
    for index in range(len(candles) - 1, -1, -1):
        close = candles[index].open_time + step
        if close == record.candle_close_time:
            return index
        if close < record.candle_close_time:
            break
    raise Unavailable("SIGNAL_CANDLE_NOT_IN_HISTORY")


def _replayed_signals(
    record: SignalRecord, strategy: EngineStrategy, candles: tuple[Candle, ...]
) -> tuple[int, StrategySignals]:
    index = _signal_index(record, candles)
    signals = strategy.signals(candles)
    if index < signals.first_tradable_index:
        raise Unavailable("WARMUP_HISTORY_MISSING")
    if not signals.enter_long[index]:
        raise Unavailable("REPLAY_HAS_NO_ENTRY_AT_SIGNAL")
    return index, signals


def _entry(
    fill: Decimal, entry_time: datetime, signals: StrategySignals, index: int
) -> dict[str, Any]:
    distance = None if signals.stopless else signals.stop_distance[index]
    stop = None if distance is None else fill - distance
    return {
        "entry_time": entry_time.isoformat(),
        "entry_fill": str(fill),
        "fill_convention": FILL_CONVENTION,
        "stopless": signals.stopless,
        "stop_at_fill": _text(stop),
        "stop_distance_at_fill": _text(distance),
        "r_levels": None
        if distance is None
        else {"1R": str(fill + distance), "2R": str(fill + 2 * distance)},
        "r_levels_label": None if distance is None else R_LABEL,
        "target_level_at_fill": None,
    }


def _position(
    status: str,
    *,
    reason: str | None = None,
    detail: str | None = None,
    entry: dict[str, Any] | None = None,
    open_: dict[str, Any] | None = None,
    exit_: dict[str, Any] | None = None,
    levels_reason: str | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "reason": reason,
        "detail": detail,
        "label": POSITION_LABEL,
        "entry": entry,
        "open": open_,
        "exit": exit_,
        "levels_reason": levels_reason,
    }


def _closed(
    record: SignalRecord,
    strategy: EngineStrategy | None,
    stored: SignalOutcomeRecord,
    candles: tuple[Candle, ...] | Unavailable,
) -> dict[str, Any]:
    assert stored.entry_time is not None and stored.entry_fill is not None
    assert stored.exit_reason is not None and stored.exit_time is not None
    exit_ = {
        "source": "C-111",
        "outcome_content_sha256": stored.content_sha256,
        "outcome": OUTCOMES[stored.exit_reason],
        "exit_reason": stored.exit_reason,
        "exit_time": _time(stored.exit_time),
        "exit_fill": _text(stored.exit_fill),
        "bars_held": stored.bars_held,
        "net_return": _text(stored.net_return),
    }
    entry: dict[str, Any] = {
        "entry_time": stored.entry_time.isoformat(),
        "entry_fill": str(stored.entry_fill),
        "fill_convention": FILL_CONVENTION,
    }
    levels_reason: str | None = None
    try:
        if isinstance(candles, Unavailable):
            raise candles
        if strategy is None:
            raise Unavailable("STRATEGY_NOT_REGISTERED")
        if strategy.content_sha256 != record.strategy_sha256:
            raise Unavailable("STRATEGY_DIGEST_CHANGED")
        index, signals = _replayed_signals(record, strategy, candles)
        if index + 1 >= len(candles) or (
            candles[index + 1].open_time != stored.entry_time
        ):
            raise Unavailable("REPLAY_DISAGREES_WITH_STORED_OUTCOME")
        entry = _entry(stored.entry_fill, stored.entry_time, signals, index)
    except Unavailable as exc:
        levels_reason = exc.reason
    return _position("CLOSED", entry=entry, exit_=exit_, levels_reason=levels_reason)


def _trailed_stop(
    candles: tuple[Candle, ...],
    signals: StrategySignals,
    entry_index: int,
    stop: Decimal,
) -> Decimal | None:
    """The backtest's trailing rule applied after each held close so far."""
    trail = signals.trail_distance
    if trail is None:
        return None
    stop_now, highest = stop, Decimal(0)
    for index in range(entry_index, len(candles)):
        highest = max(highest, candles[index].close)
        distance = trail[index]
        if distance is not None:
            stop_now = max(stop_now, highest - distance)
    return stop_now


def position_view(
    record: SignalRecord,
    strategy: EngineStrategy | None,
    candles: tuple[Candle, ...] | Unavailable,
    stored: SignalOutcomeRecord | None,
    *,
    now: datetime,
) -> dict[str, Any]:
    if record.side == "SELL":
        return _position("UNAVAILABLE", reason="NO_SHORT_ENTRIES_IN_ENGINE")
    if record.side != "BUY":
        return _position("UNAVAILABLE", reason="NOT_AN_ENTRY_SIGNAL")
    if stored is not None and stored.kind == "TRADE":
        return _closed(record, strategy, stored, candles)
    try:
        if strategy is None:
            raise Unavailable("STRATEGY_NOT_REGISTERED")
        if strategy.content_sha256 != record.strategy_sha256:
            raise Unavailable("STRATEGY_DIGEST_CHANGED")
        if isinstance(candles, Unavailable):
            raise candles
        if not candles:
            raise Unavailable("NO_VALIDATED_CANDLES")
        latest = candles[-1]
        if latest.open_time != latest_closed_open(record.timeframe, now):
            raise Unavailable(
                "DATA_STALE",
                f"The latest validated candle opened at {latest.open_time.isoformat()}"
                ", not the latest closed candle.",
            )
        index, signals = _replayed_signals(record, strategy, candles)
    except Unavailable as exc:
        return _position("UNAVAILABLE", reason=exc.reason, detail=exc.detail)
    entry_index = index + 1
    if entry_index >= len(candles):
        return _position("AWAITING_ENTRY")
    costs = CostAssumptions(
        fee_bps_per_side=record.fee_bps,
        slippage_bps_per_side=record.slippage_bps,
        basis="signal record costs",
    )
    segment = run_segment(candles, signals, costs, start=index, end=len(candles))
    if (
        not segment.trades
        or segment.trades[0].entry_time != candles[entry_index].open_time
    ):
        return _position("UNAVAILABLE", reason="REPLAY_HAS_NO_ENTRY_AT_SIGNAL")
    trade = segment.trades[0]
    entry = _entry(trade.entry_price, trade.entry_time, signals, index)
    if trade.exit_reason != "END_OF_SEGMENT":
        # The replay has exited but no C-111 outcome is stored yet: the
        # outcome is served from C-111 only (the daily outcome job stores it).
        return _position(
            "UNAVAILABLE",
            reason="EXITED_OUTCOME_NOT_STORED",
            detail="The rule has exited; its outcome appears once C-111 stores it.",
            entry=entry,
        )
    last = len(candles) - 1
    fee = record.fee_bps / _BPS
    units = (Decimal(1) - fee) / trade.entry_price
    level = signals.exit_level[last] if signals.exit_level is not None else None
    values = getattr(strategy, "exit_rule_values", None)
    stop = None if signals.stopless else trade.stop_price
    trailed = (
        None if stop is None else _trailed_stop(candles, signals, entry_index, stop)
    )
    time_exit = (
        signals.max_bars_held is not None and trade.bars_held >= signals.max_bars_held
    )
    open_ = {
        "bars_held": trade.bars_held,
        "latest_candle_open_time": latest.open_time.isoformat(),
        "latest_close": str(latest.close),
        "unrealised_return": str(units * latest.close - Decimal(1)),
        "unrealised_label": UNREALISED_LABEL,
        "trailing_stop_now": _text(trailed),
        "trailing_stop_label": None if trailed is None else TRAIL_LABEL,
        "rule_exit_level": _text(level),
        "rule_exit_level_candle_open_time": None
        if level is None
        else latest.open_time.isoformat(),
        "rule_exit_reason": None
        if signals.exit_level is not None
        else "NOT_A_PRICE_LEVEL",
        "rule_indicators_now": None
        if signals.exit_level is not None or not callable(values)
        else {name: _text(value) for name, value in values(candles).items()},
        "exit_pending_next_open": bool(signals.exit_long[last]) or time_exit,
    }
    return _position("OPEN", entry=entry, open_=open_)


# --- Tested expectations --------------------------------------------------


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _find_report(folder: Path, wanted: str) -> Path:
    files = sorted(item for item in folder.rglob("*.json") if item.is_file())
    for path in files[:MAX_REPORT_FILES]:
        stat = path.stat()
        if stat.st_size > MAX_REPORT_BYTES:
            continue
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        known = _HASHES.get(key)
        if known is None:
            known = _file_sha256(path)
            _HASHES[key] = known
        if known == wanted:
            return path
    detail = (
        f"Scanned {min(len(files), MAX_REPORT_FILES)} of {len(files)} report files."
    )
    raise Unavailable("REPORT_FILE_NOT_FOUND", detail)


def _decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as exc:
        raise Unavailable("REPORT_STATS_INVALID") from exc
    if not parsed.is_finite():
        raise Unavailable("REPORT_STATS_INVALID")
    return parsed


def _latest_row(
    rows: Sequence[TrialRow], strategy_sha256: str, market: str, timeframe: str
) -> TrialRow:
    matching = [
        row
        for row in rows
        if row.strategy_sha256 == strategy_sha256
        and row.market == market
        and row.timeframe == timeframe
        and row.report_sha256 is not None
    ]
    if not matching:
        raise Unavailable("NO_RECORDED_REPORT")
    return max(matching, key=lambda row: row.seq)


def tested_expectations(
    record: SignalRecord,
    *,
    ledger_path: Path = LEDGER_PATH,
    reports_dir: str | None = None,
) -> dict[str, Any]:
    folder_setting = (
        reports_dir if reports_dir is not None else os.environ.get(REPORTS_DIR_ENV)
    )
    try:
        try:
            rows, _ = load(ledger_path)
        except LedgerError as exc:
            raise Unavailable("TRIAL_LEDGER_INVALID") from exc
        row = _latest_row(rows, record.strategy_sha256, record.market, record.timeframe)
        assert row.report_sha256 is not None
        if not folder_setting:
            raise Unavailable(
                "REPORTS_FOLDER_NOT_CONFIGURED",
                f"Set {REPORTS_DIR_ENV} to the research reports folder.",
            )
        folder = Path(folder_setting)
        if not folder.is_dir():
            raise Unavailable("REPORTS_FOLDER_NOT_FOUND")
        try:
            path = _find_report(folder, row.report_sha256)
            data = path.read_bytes()
        except OSError as exc:
            raise Unavailable("REPORT_FILE_NOT_FOUND") from exc
        if hashlib.sha256(data).hexdigest() != row.report_sha256:
            raise Unavailable(
                "REPORT_SHA256_MISMATCH",
                "The report file changed since it was hashed; nothing is served.",
            )
        try:
            report = json.loads(data)
        except (ValueError, UnicodeDecodeError) as exc:
            raise Unavailable("REPORT_NOT_JSON") from exc
        candidates = report.get("candidates") if isinstance(report, dict) else None
        candidate = next(
            (
                item
                for item in candidates or []
                if isinstance(item, dict)
                and isinstance(item.get("strategy"), dict)
                and item["strategy"].get("content_sha256") == record.strategy_sha256
            ),
            None,
        )
        if candidate is None or not isinstance(candidate.get("sets"), dict):
            raise Unavailable("CANDIDATE_NOT_IN_REPORT")
        chosen = next(
            (
                (name, item)
                for name in REPORT_SETS
                if isinstance(item := candidate["sets"].get(name), dict)
                and isinstance(item.get("pooled"), dict)
                and record.symbol in (item.get("symbols") or [])
            ),
            None,
        )
        if chosen is None:
            raise Unavailable("SYMBOL_NOT_IN_REPORT")
        set_name, evidence = chosen
        pooled = evidence["pooled"]
        protocol = report.get("protocol") or {}
        trades = pooled.get("trades")
        if type(trades) is not int or trades < 0:
            raise Unavailable("REPORT_STATS_INVALID")
        stats = {
            name: _text(_decimal(pooled.get(name)))
            for name in ("win_rate", "average_win", "average_loss", "expectancy")
        }
    except Unavailable as exc:
        return {
            "status": "UNAVAILABLE",
            "reason": exc.reason,
            "detail": exc.detail,
            "label": EXPECTATIONS_LABEL,
        }
    return {
        "status": "AVAILABLE",
        "reason": None,
        "detail": None,
        "label": EXPECTATIONS_LABEL,
        "trades": trades,
        **stats,
        "expectancy_definition": "mean net return per trade at 1x, after costs",
        "report_sha256": row.report_sha256,
        "report_path": path.relative_to(folder).as_posix(),
        "candidate_id": candidate.get("candidate_id"),
        "set": set_name,
        "set_symbols": list(evidence.get("symbols") or []),
        "period": {
            "development_start": protocol.get("development_start"),
            "development_end": protocol.get("development_end"),
        },
        "set_start": evidence.get("start"),
        "set_end": evidence.get("end"),
        "ledger": {
            "seq": row.seq,
            "study_id": row.study_id,
            "verdict": row.verdict,
            "source": row.source,
        },
    }


# --- The read ---------------------------------------------------------------


async def _candles(
    record: SignalRecord, spot: Any, correlation_id: str | None
) -> tuple[Candle, ...] | Unavailable:
    """The validated candles C-111 uses (same loader), or why not."""
    from trading_platform_api.research.signal_outcome import OutcomePending
    from trading_platform_api.signal_outcome_api import _Inputs, history_starts

    inputs = _Inputs(spot, correlation_id, history_starts([record]))
    try:
        return tuple(
            await inputs.candles(record.market, record.symbol, record.timeframe)
        )
    except OutcomePending as exc:
        return Unavailable(str(exc))
    except (ValueError, TypeError, ArithmeticError, KeyError) as exc:
        return Unavailable("CANDLES_INVALID", type(exc).__name__)


async def signal_position(
    record: SignalRecord,
    *,
    spot: Any,
    outcomes: Any,
    now: datetime,
    correlation_id: str | None = None,
    ledger_path: Path = LEDGER_PATH,
) -> dict[str, Any]:
    strategy = registered_strategy(record)
    if record.side != "BUY":
        position = position_view(
            record, strategy, Unavailable("NOT_READ"), None, now=now
        )
    elif outcomes is None:
        position = _position("UNAVAILABLE", reason="OUTCOME_STORAGE_UNAVAILABLE")
    else:
        stored = await outcomes.find(str(record.signal_id))
        candles = await _candles(record, spot, correlation_id)
        position = position_view(record, strategy, candles, stored, now=now)
    return {
        "notice": NOTICE,
        "simulation_label": record.simulation_label,
        "computed_at": now.isoformat(),
        "signal": {
            "signal_id": str(record.signal_id),
            "strategy_id": record.strategy_id,
            "strategy_version": record.strategy_version,
            "strategy_sha256": record.strategy_sha256,
            "market": record.market,
            "symbol": record.symbol,
            "timeframe": record.timeframe,
            "side": record.side,
            "validation_stage": record.validation_stage,
            "signal_close_time": record.candle_close_time.isoformat(),
            "fee_bps": str(record.fee_bps),
            "slippage_bps": str(record.slippage_bps),
        },
        "strategy": strategy_facts(record, strategy),
        "position": position,
        "tested_expectations": tested_expectations(record, ledger_path=ledger_path),
        "authority": {
            "qualification_authorized": False,
            "approval_authorized": False,
            "execution_authorized": False,
        },
    }
