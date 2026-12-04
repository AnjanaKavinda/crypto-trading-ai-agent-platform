"""C-110v1: one signal-engine evaluation of a strategy on a closed candle (SE1).

Owner direction 2026-12-04 (#516 ``owner-answer:order-flow-desk``): the signal
engine is the top Lane E priority. A ``SignalRecord`` is what the engine (SE2)
writes and the signals API / desk UI (SE3, UF3) read. It records, for one
strategy version on one market, symbol, timeframe and closed candle: the side
(BUY / SELL / EXIT / NO_TRADE), the strategy's validation stage, the data
state, reason codes, evidence and SIMULATED levels under fixed costs.

``actionable`` is derived, never supplied: it is true ONLY when the stage is
FORWARD_PASS, the data quality is VALID and fresh, and the side is not
NO_TRADE. Every other record is research / NO_TRADE evidence and must carry
at least one reason code. ``SELL`` opens a simulated short and is allowed on
``usdm`` only; a Spot long is closed with ``EXIT`` (SE2 review on #516). Records are append-only; identity is the natural
key (strategy, version, market, symbol, timeframe, candle close), so a repeat
evaluation of the same candle returns the first stored record.

Research evidence only: no order path, no exchange keys, and qualification,
approval and execution authority are fixed false.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, fields
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid5

from trading_platform_api.contracts.serialization import canonical_sha256

SIGNAL_NAMESPACE = UUID("5e7a1c90-4b2d-5f38-8e61-0c9d3a2b7f14")
MARKETS = frozenset({"spot", "usdm"})
TIMEFRAMES = frozenset({"1h", "4h", "8h", "1d"})
SIDES = frozenset({"BUY", "SELL", "EXIT", "NO_TRADE"})
# HISTORICAL_PASS is the forward tracker's stage before any forward bar exists.
STAGES = frozenset(
    {"NOT_VALIDATED", "HISTORICAL_PASS", "FORWARD_TESTING", "FORWARD_PASS", "FAIL"}
)
DATA_STATUSES = frozenset(
    {"VALID", "DEGRADED", "STALE", "INCOMPLETE", "INVALID", "UNAVAILABLE"}
)
MAX_REASONS = 20
MAX_INDICATORS = 50
_HEX64 = frozenset("0123456789abcdef")
_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
_SYMBOL = re.compile(r"[A-Z0-9]{2,20}")
_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


def _utc(name: str, value: object) -> datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware datetime.")
    return value.astimezone(UTC)


def _digest(name: str, value: object) -> str:
    if type(value) is not str or len(value) != 64 or not set(value) <= _HEX64:
        raise ValueError(f"{name} must be a lowercase SHA-256 hex digest.")
    return value


def _text(name: str, value: object, limit: int = 128) -> str:
    if (
        type(value) is not str
        or not value.strip()
        or value != value.strip()
        or len(value) > limit
    ):
        raise ValueError(f"{name} must be bounded non-empty text.")
    return value


def _decimal(name: str, value: object, *, positive: bool) -> Decimal:
    if type(value) is not Decimal or not value.is_finite():
        raise ValueError(f"{name} must be a finite Decimal.")
    if value < 0 or (positive and value == 0):
        raise ValueError(f"{name} must be {'positive' if positive else '>= 0'}.")
    return value


@dataclass(frozen=True, slots=True)
class SignalIndicatorValue:
    """One indicator value the strategy used on the signal candle."""

    name: str
    value: Decimal

    def __post_init__(self) -> None:
        if type(self.name) is not str or not _NAME.fullmatch(self.name):
            raise ValueError("Indicator name must be a bounded identifier.")
        if type(self.value) is not Decimal or not self.value.is_finite():
            raise ValueError("Indicator value must be a finite Decimal.")


@dataclass(frozen=True, slots=True)
class SignalRecord:
    strategy_id: str
    strategy_version: str
    strategy_sha256: str
    market: str
    symbol: str
    timeframe: str
    candle_close_time: datetime
    side: str
    validation_stage: str
    data_quality_status: str
    data_fresh: bool
    reason_codes: tuple[str, ...]
    snapshot_id: str | None
    dataset_sha256: str
    indicator_values: tuple[SignalIndicatorValue, ...]
    simulated_entry: Decimal | None
    simulated_stop: Decimal | None
    simulated_target: Decimal | None
    simulated_size_fraction: Decimal | None
    fee_bps: Decimal
    slippage_bps: Decimal
    created_at: datetime
    signal_id: UUID = field(init=False)
    actionable: bool = field(init=False)
    content_sha256: str = field(init=False)
    contract_id: str = field(default="C-110", init=False)
    schema_version: str = field(default="1", init=False)
    profile: str = field(default="PERSONAL_RESEARCH", init=False)
    operating_mode: str = field(default="RESEARCH", init=False)
    origin: str = field(default="SIGNAL_ENGINE", init=False)
    simulation_label: str = field(default="SIMULATED", init=False)
    qualification_authorized: bool = field(default=False, init=False)
    approval_authorized: bool = field(default=False, init=False)
    execution_authorized: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        _text("strategy_id", self.strategy_id)
        _text("strategy_version", self.strategy_version, 32)
        _digest("strategy_sha256", self.strategy_sha256)
        _digest("dataset_sha256", self.dataset_sha256)
        if self.market not in MARKETS:
            raise ValueError("Market must be spot or usdm.")
        if type(self.symbol) is not str or not _SYMBOL.fullmatch(self.symbol):
            raise ValueError("Symbol must be an upper-case exchange symbol.")
        if self.timeframe not in TIMEFRAMES:
            raise ValueError("Unsupported signal timeframe.")
        if self.side not in SIDES:
            raise ValueError("Side must be BUY, SELL, EXIT or NO_TRADE.")
        if self.validation_stage not in STAGES:
            raise ValueError("Unknown validation stage.")
        if self.data_quality_status not in DATA_STATUSES:
            raise ValueError("Unknown data quality status.")
        if type(self.data_fresh) is not bool:
            raise ValueError("data_fresh must be a bool.")
        close = _utc("candle_close_time", self.candle_close_time)
        created = _utc("created_at", self.created_at)
        if created < close:
            raise ValueError("A signal cannot be created before its candle closes.")
        object.__setattr__(self, "candle_close_time", close)
        object.__setattr__(self, "created_at", created)
        if self.snapshot_id is not None:
            _text("snapshot_id", self.snapshot_id)
        self._check_reasons()
        self._check_evidence()
        self._check_simulation()
        actionable = (
            self.validation_stage == "FORWARD_PASS"
            and self.data_quality_status == "VALID"
            and self.data_fresh
            and self.side != "NO_TRADE"
        )
        if not actionable and not self.reason_codes:
            raise ValueError("A research / NO_TRADE signal needs a reason code.")
        object.__setattr__(self, "actionable", actionable)
        object.__setattr__(self, "signal_id", signal_id_for(*self.natural_key()))
        material = {
            item.name: getattr(self, item.name)
            for item in fields(self)
            if item.name not in {"signal_id", "content_sha256"}
        }
        object.__setattr__(self, "content_sha256", canonical_sha256(material))

    def _check_reasons(self) -> None:
        reasons = self.reason_codes
        if type(reasons) is not tuple or len(reasons) > MAX_REASONS:
            raise ValueError("Reason codes must be a bounded tuple.")
        if len(set(reasons)) != len(reasons):
            raise ValueError("Reason codes must be unique.")
        for reason in reasons:
            if type(reason) is not str or not _CODE.fullmatch(reason):
                raise ValueError("Reason codes must be UPPER_SNAKE_CASE.")

    def _check_evidence(self) -> None:
        values = self.indicator_values
        if (
            type(values) is not tuple
            or len(values) > MAX_INDICATORS
            or any(type(item) is not SignalIndicatorValue for item in values)
        ):
            raise ValueError("Indicator values must be a bounded tuple.")
        if len({item.name for item in values}) != len(values):
            raise ValueError("Indicator names must be unique.")

    def _check_simulation(self) -> None:
        _decimal("fee_bps", self.fee_bps, positive=False)
        _decimal("slippage_bps", self.slippage_bps, positive=False)
        levels = {
            "simulated_entry": self.simulated_entry,
            "simulated_stop": self.simulated_stop,
            "simulated_target": self.simulated_target,
        }
        for name, value in levels.items():
            if value is not None:
                _decimal(name, value, positive=True)
        size = self.simulated_size_fraction
        if size is not None and _decimal("size", size, positive=True) > 1:
            raise ValueError("Simulated size fraction must be in (0, 1].")
        has_levels = any(value is not None for value in levels.values())
        if self.data_quality_status != "VALID" and self.side != "NO_TRADE":
            raise ValueError("Data that is not VALID can only give NO_TRADE.")
        if self.side == "SELL" and self.market == "spot":
            # SELL with entry levels opens a short; a Spot long closes with EXIT.
            raise ValueError("Spot cannot open a short: use EXIT to close a long.")
        if self.side in {"NO_TRADE", "EXIT"}:
            if has_levels or size is not None:
                raise ValueError(f"{self.side} carries no simulated entry levels.")
            return
        entry = self.simulated_entry
        if entry is None or size is None:
            raise ValueError(f"{self.side} needs a simulated entry and size.")
        sign = 1 if self.side == "BUY" else -1
        stop, target = self.simulated_stop, self.simulated_target
        if stop is not None and sign * (entry - stop) <= 0:
            raise ValueError("The simulated stop is on the wrong side of entry.")
        if target is not None and sign * (target - entry) <= 0:
            raise ValueError("The simulated target is on the wrong side of entry.")

    def natural_key(self) -> tuple[str, str, str, str, str, datetime]:
        return (
            self.strategy_id,
            self.strategy_version,
            self.market,
            self.symbol,
            self.timeframe,
            self.candle_close_time,
        )


def signal_id_for(
    strategy_id: str,
    strategy_version: str,
    market: str,
    symbol: str,
    timeframe: str,
    candle_close_time: datetime,
) -> UUID:
    """Deterministic C-110 identity of one strategy evaluation of one candle."""
    close = _utc("candle_close_time", candle_close_time)
    key = "|".join(
        (strategy_id, strategy_version, market, symbol, timeframe, close.isoformat())
    )
    return uuid5(SIGNAL_NAMESPACE, "C-110:1:" + key)
