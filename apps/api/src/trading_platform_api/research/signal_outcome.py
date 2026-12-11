"""C-111v1: the prospective outcome of one signal-engine record (LM1a, #650).

``claude-correction:learning-module`` on #516 (SE4 expanded), with the design
fixed in ``owner-answer:lm1-design``. Every C-110 signal, research and
failed-strategy "shadow" signals included, gets one outcome once the candles
that decide it have closed. The outcome is computed deterministically from
validated candles, bound to their digests, and appended once (never edited):

- **BUY** (a trade): entry at the next open; exit by **replaying the frozen
  rule** on the candles (the strategy's exit signal at the next open, its time
  exit, or its stop if a bar trades through it), as the backtest and forward
  trackers do. Net return after the signal record's own fee and slippage, and
  for USD-M after the funding settled while the trade was open. Maximum
  adverse and favourable excursion against the entry fill.
- **NO_TRADE / EXIT** (no trade): what the next 1, 5 and 20 bars did,
  close to close from the signal close, with the excursions over those 20
  bars. No costs: nothing was traded.
- **Regime tag** at the signal: BTC above or below its 200-day simple average
  (last daily candle closed by the signal), and the instrument's volatility
  tercile: its 20-day realised volatility of daily closes ranked against the
  same measure over its trailing 365 days (``owner-answer:lm1-design``).

A scoreboard built on these is for learning and for proposing pre-registered
studies; it never makes a signal actionable. Research evidence only: no order
path, no exchange keys, and qualification, approval and execution authority
are fixed false.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from trading_platform_api.contracts.serialization import canonical_sha256
from trading_platform_api.research.backtest import CostAssumptions, run_segment
from trading_platform_api.research.candles import TIMEFRAME_SECONDS, Candle
from trading_platform_api.research.indicators import realised_volatility, sma
from trading_platform_api.research.signal_engine import (
    EngineStrategy,
    dataset_sha256,
)
from trading_platform_api.research.signal_record import (
    MARKETS,
    SIDES,
    STAGES,
    TIMEFRAMES,
    SignalRecord,
)

HORIZONS = (1, 5, 20)
KINDS = frozenset({"TRADE", "HORIZON"})
EXIT_REASONS = frozenset({"SIGNAL_EXIT", "TIME_EXIT", "STOP"})
BTC_TRENDS = frozenset({"ABOVE_200D", "BELOW_200D", "UNAVAILABLE"})
VOLATILITY_TERCILES = frozenset({"LOW", "MID", "HIGH", "UNAVAILABLE"})
BTC_AVERAGE_DAYS = 200
VOLATILITY_DAYS = 20
VOLATILITY_HISTORY_DAYS = 365
DAY = timedelta(days=1)
_HEX64 = frozenset("0123456789abcdef")


def _utc(name: str, value: object) -> datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware datetime.")
    return value.astimezone(UTC)


def _digest(name: str, value: object) -> str:
    if type(value) is not str or len(value) != 64 or not set(value) <= _HEX64:
        raise ValueError(f"{name} must be a lowercase SHA-256 hex digest.")
    return value


def _number(name: str, value: object, *, positive: bool = False) -> Decimal:
    if type(value) is not Decimal or not value.is_finite():
        raise ValueError(f"{name} must be a finite Decimal.")
    if positive and value <= 0:
        raise ValueError(f"{name} must be positive.")
    return value


@dataclass(frozen=True, slots=True)
class SignalOutcomeRecord:
    signal_id: UUID
    signal_content_sha256: str
    strategy_id: str
    strategy_version: str
    strategy_sha256: str
    market: str
    symbol: str
    timeframe: str
    signal_close_time: datetime
    side: str
    validation_stage: str
    kind: str
    # TRADE only (None for HORIZON)
    entry_time: datetime | None
    entry_fill: Decimal | None
    exit_time: datetime | None
    exit_fill: Decimal | None
    exit_reason: str | None
    bars_held: int | None
    gross_return: Decimal | None
    funding_return: Decimal | None
    net_return: Decimal | None
    # HORIZON only (None for TRADE): close-to-close after 1, 5 and 20 bars
    return_1: Decimal | None
    return_5: Decimal | None
    return_20: Decimal | None
    max_adverse_excursion: Decimal
    max_favourable_excursion: Decimal
    fee_bps: Decimal
    slippage_bps: Decimal
    regime_btc_trend: str
    regime_volatility: str
    candles_sha256: str
    candles_first_open: datetime
    candles_last_open: datetime
    regime_inputs_sha256: str
    computed_at: datetime
    content_sha256: str = field(init=False)
    contract_id: str = field(default="C-111", init=False)
    schema_version: str = field(default="1", init=False)
    profile: str = field(default="PERSONAL_RESEARCH", init=False)
    operating_mode: str = field(default="RESEARCH", init=False)
    origin: str = field(default="SIGNAL_OUTCOME_JOB", init=False)
    evidence_label: str = field(default="RESEARCH_NOT_PROVEN", init=False)
    qualification_authorized: bool = field(default=False, init=False)
    approval_authorized: bool = field(default=False, init=False)
    execution_authorized: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        if type(self.signal_id) is not UUID:
            raise ValueError("signal_id must be a UUID.")
        for name in (
            "signal_content_sha256",
            "strategy_sha256",
            "candles_sha256",
            "regime_inputs_sha256",
        ):
            _digest(name, getattr(self, name))
        for name in ("strategy_id", "strategy_version", "symbol"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip() or len(value) > 128:
                raise ValueError(f"{name} must be bounded non-empty text.")
        if self.market not in MARKETS or self.timeframe not in TIMEFRAMES:
            raise ValueError("Unknown market or timeframe.")
        if self.side not in SIDES or self.validation_stage not in STAGES:
            raise ValueError("Unknown side or validation stage.")
        if self.kind not in KINDS:
            raise ValueError("Outcome kind must be TRADE or HORIZON.")
        if self.kind != ("TRADE" if self.side in {"BUY", "SELL"} else "HORIZON"):
            raise ValueError("BUY/SELL outcomes are trades; others are horizons.")
        if self.regime_btc_trend not in BTC_TRENDS:
            raise ValueError("Unknown BTC trend regime.")
        if self.regime_volatility not in VOLATILITY_TERCILES:
            raise ValueError("Unknown volatility tercile.")
        for name in ("signal_close_time", "candles_first_open", "candles_last_open"):
            object.__setattr__(self, name, _utc(name, getattr(self, name)))
        object.__setattr__(self, "computed_at", _utc("computed_at", self.computed_at))
        if self.candles_last_open < self.candles_first_open:
            raise ValueError("Candle range is reversed.")
        for name in (
            "max_adverse_excursion",
            "max_favourable_excursion",
            "fee_bps",
            "slippage_bps",
        ):
            _number(name, getattr(self, name))
        if self.max_adverse_excursion > 0 or self.max_favourable_excursion < 0:
            raise ValueError("Adverse excursion is <= 0 and favourable is >= 0.")
        trade = (
            "entry_time",
            "entry_fill",
            "exit_time",
            "exit_fill",
            "exit_reason",
            "bars_held",
            "gross_return",
            "funding_return",
            "net_return",
        )
        horizon = ("return_1", "return_5", "return_20")
        present, absent = (trade, horizon) if self.kind == "TRADE" else (horizon, trade)
        if any(getattr(self, name) is None for name in present):
            raise ValueError(f"A {self.kind} outcome needs {', '.join(present)}.")
        if any(getattr(self, name) is not None for name in absent):
            raise ValueError(f"A {self.kind} outcome has no {', '.join(absent)}.")
        if self.kind == "TRADE":
            entry = _utc("entry_time", self.entry_time)
            exit_ = _utc("exit_time", self.exit_time)
            if not self.signal_close_time <= entry <= exit_:
                raise ValueError("A trade enters after its signal and exits after.")
            object.__setattr__(self, "entry_time", entry)
            object.__setattr__(self, "exit_time", exit_)
            _number("entry_fill", self.entry_fill, positive=True)
            _number("exit_fill", self.exit_fill, positive=True)
            if self.exit_reason not in EXIT_REASONS:
                raise ValueError("Unknown exit reason.")
            if type(self.bars_held) is not int or self.bars_held < 1:
                raise ValueError("bars_held must be a positive integer.")
            for name in ("gross_return", "funding_return", "net_return"):
                _number(name, getattr(self, name))
        else:
            for name in horizon:
                _number(name, getattr(self, name))
        material = {
            item.name: getattr(self, item.name)
            for item in fields(self)
            if item.name != "content_sha256"
        }
        object.__setattr__(self, "content_sha256", canonical_sha256(material))

    @property
    def outcome_id(self) -> str:
        """One outcome per signal: the C-111 record id is the signal id."""
        return str(self.signal_id)


class OutcomePending(Exception):
    """The candles that decide this outcome have not all closed yet."""


class OutcomeUnresolvable(Exception):
    """The inputs contradict the signal (fail closed; nothing is appended)."""


def _signal_index(record: SignalRecord, candles: Sequence[Candle]) -> int:
    step = timedelta(seconds=TIMEFRAME_SECONDS[record.timeframe])
    for index in range(len(candles) - 1, -1, -1):
        close = candles[index].open_time + step
        if close == record.candle_close_time:
            return index
        if close < record.candle_close_time:
            break
    # Not in the candles read for this run (for example older than the
    # stitched snapshots): tried again on the next run, never guessed.
    raise OutcomePending("SIGNAL_CANDLE_NOT_IN_HISTORY")


def regime(
    signal_close: datetime,
    btc_daily: Sequence[Candle],
    instrument_daily: Sequence[Candle],
) -> tuple[str, str, str]:
    """(BTC trend, volatility tercile, digest of the daily candles used)."""
    btc = [c for c in btc_daily if c.open_time + DAY <= signal_close]
    own = [c for c in instrument_daily if c.open_time + DAY <= signal_close]
    trend = "UNAVAILABLE"
    if len(btc) >= BTC_AVERAGE_DAYS:
        average = sma([c.close for c in btc[-BTC_AVERAGE_DAYS:]], BTC_AVERAGE_DAYS)[-1]
        assert average is not None
        trend = "ABOVE_200D" if btc[-1].close > average else "BELOW_200D"
    tercile = "UNAVAILABLE"
    needed = VOLATILITY_DAYS + VOLATILITY_HISTORY_DAYS
    if len(own) >= needed:
        closes = [c.close for c in own[-needed:]]
        series = realised_volatility(closes, VOLATILITY_DAYS)
        history = [value for value in series[-VOLATILITY_HISTORY_DAYS:]]
        if all(value is not None for value in history):
            values = [value for value in history if value is not None]
            current = values[-1]
            share = Decimal(sum(1 for value in values if value <= current)) / Decimal(
                len(values)
            )
            tercile = (
                "LOW"
                if share <= Decimal(1) / 3
                else "MID"
                if share <= Decimal(2) / 3
                else "HIGH"
            )
    used = (
        dataset_sha256(btc[-BTC_AVERAGE_DAYS:]),
        dataset_sha256(own[-needed:]),
    )
    return trend, tercile, canonical_sha256(used)


def _common(
    record: SignalRecord, regime_tag: tuple[str, str, str], candles: Sequence[Candle]
) -> dict[str, object]:
    trend, tercile, regime_sha = regime_tag
    return {
        "signal_id": record.signal_id,
        "signal_content_sha256": record.content_sha256,
        "strategy_id": record.strategy_id,
        "strategy_version": record.strategy_version,
        "strategy_sha256": record.strategy_sha256,
        "market": record.market,
        "symbol": record.symbol,
        "timeframe": record.timeframe,
        "signal_close_time": record.candle_close_time,
        "side": record.side,
        "validation_stage": record.validation_stage,
        "fee_bps": record.fee_bps,
        "slippage_bps": record.slippage_bps,
        "regime_btc_trend": trend,
        "regime_volatility": tercile,
        "regime_inputs_sha256": regime_sha,
        "candles_sha256": dataset_sha256(candles),
        "candles_first_open": candles[0].open_time,
        "candles_last_open": candles[-1].open_time,
    }


def horizon_outcome(
    record: SignalRecord,
    candles: Sequence[Candle],
    regime_tag: tuple[str, str, str],
    *,
    now: datetime,
) -> SignalOutcomeRecord:
    """What the next 1, 5 and 20 bars did after a NO_TRADE / EXIT signal."""
    index = _signal_index(record, candles)
    last = index + HORIZONS[-1]
    if last >= len(candles):
        raise OutcomePending("HORIZON_NOT_REACHED")
    base = candles[index].close
    window = candles[index + 1 : last + 1]
    return SignalOutcomeRecord(
        **_common(record, regime_tag, candles[: last + 1]),  # type: ignore[arg-type]
        kind="HORIZON",
        entry_time=None,
        entry_fill=None,
        exit_time=None,
        exit_fill=None,
        exit_reason=None,
        bars_held=None,
        gross_return=None,
        funding_return=None,
        net_return=None,
        return_1=candles[index + 1].close / base - 1,
        return_5=candles[index + 5].close / base - 1,
        return_20=candles[last].close / base - 1,
        max_adverse_excursion=min(Decimal(0), min(c.low for c in window) / base - 1),
        max_favourable_excursion=max(
            Decimal(0), max(c.high for c in window) / base - 1
        ),
        computed_at=now,
    )


def trade_outcome(
    record: SignalRecord,
    strategy: EngineStrategy,
    candles: Sequence[Candle],
    regime_tag: tuple[str, str, str],
    *,
    now: datetime,
    funding: Mapping[datetime, Decimal] | None = None,
    marks: Mapping[datetime, Decimal] | None = None,
) -> SignalOutcomeRecord:
    """Replay the frozen rule from the BUY signal to its own exit.

    ``funding`` (settlement time -> rate) and ``marks`` (settlement time ->
    mark price) are required for USD-M; each settlement after the entry open
    up to and including the exit open is paid or received on the position's
    units at the mark (the R1 convention).
    """
    if record.side != "BUY":
        raise OutcomeUnresolvable("UNSUPPORTED_SIDE")
    if strategy.content_sha256 != record.strategy_sha256:
        raise OutcomeUnresolvable("STRATEGY_DIGEST_CHANGED")
    candles = tuple(candles)
    index = _signal_index(record, candles)
    if index + 1 >= len(candles):
        raise OutcomePending("ENTRY_BAR_NOT_CLOSED")
    signals = strategy.signals(candles)
    if index < signals.first_tradable_index:
        raise OutcomePending("WARMUP_HISTORY_MISSING")
    if not signals.enter_long[index]:
        raise OutcomeUnresolvable("REPLAY_HAS_NO_ENTRY_AT_SIGNAL")
    costs = CostAssumptions(
        fee_bps_per_side=record.fee_bps,
        slippage_bps_per_side=record.slippage_bps,
        basis="signal record costs",
    )
    segment = run_segment(candles, signals, costs, start=index, end=len(candles))
    if (
        not segment.trades
        or segment.trades[0].entry_time != candles[index + 1].open_time
    ):
        raise OutcomeUnresolvable("REPLAY_HAS_NO_ENTRY_AT_SIGNAL")
    trade = segment.trades[0]
    if trade.exit_reason == "END_OF_SEGMENT":
        raise OutcomePending("TRADE_OPEN")
    entry_index = index + 1
    exit_index = entry_index + trade.bars_held - 1
    # The exit bar counts in full for a stop; only its open for an open exit.
    held = candles[entry_index : exit_index + (1 if trade.exit_reason == "STOP" else 0)]
    lows = [c.low for c in held] + [trade.exit_price]
    highs = [c.high for c in held] + [trade.exit_price]
    fill = trade.entry_price
    funding_return = Decimal(0)
    if record.market == "usdm":
        if funding is None or marks is None:
            raise OutcomePending("FUNDING_UNAVAILABLE")
        units = Decimal(1) / fill
        for at, rate in sorted(funding.items()):
            if trade.entry_time < at <= trade.exit_time:
                mark = marks.get(at)
                if mark is None:
                    raise OutcomeUnresolvable("NO_MARK_AT_SETTLEMENT")
                funding_return -= rate * units * mark
    return SignalOutcomeRecord(
        **_common(record, regime_tag, candles[: exit_index + 1]),  # type: ignore[arg-type]
        kind="TRADE",
        entry_time=trade.entry_time,
        entry_fill=fill,
        exit_time=trade.exit_time,
        exit_fill=trade.exit_price,
        exit_reason=trade.exit_reason,
        bars_held=trade.bars_held,
        gross_return=trade.gross_return,
        funding_return=funding_return,
        net_return=trade.net_return + funding_return,
        return_1=None,
        return_5=None,
        return_20=None,
        max_adverse_excursion=min(Decimal(0), min(lows) / fill - 1),
        max_favourable_excursion=max(Decimal(0), max(highs) / fill - 1),
        computed_at=now,
    )
