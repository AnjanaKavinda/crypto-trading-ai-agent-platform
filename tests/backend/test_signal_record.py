"""Focused tests for the C-110 signal record contract (SE1, #578).

Every value here is a SYNTHETIC fixture; no real signal or result is represented.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from trading_platform_api.lineage.codec import decode, encode, key_for
from trading_platform_api.research.signal_record import (
    SignalIndicatorValue,
    SignalRecord,
    signal_id_for,
)

CLOSE = datetime(2026, 12, 4, tzinfo=UTC)


def signal(**changes: object) -> SignalRecord:
    base: dict[str, object] = dict(
        strategy_id="synthetic-strategy",
        strategy_version="1",
        strategy_sha256="a" * 64,
        market="spot",
        symbol="BTCUSDT",
        timeframe="1d",
        candle_close_time=CLOSE,
        side="BUY",
        validation_stage="FORWARD_PASS",
        data_quality_status="VALID",
        data_fresh=True,
        reason_codes=(),
        snapshot_id="synthetic-snapshot",
        dataset_sha256="b" * 64,
        indicator_values=(SignalIndicatorValue("EMA20", Decimal("100.5")),),
        simulated_entry=Decimal("101"),
        simulated_stop=Decimal("95"),
        simulated_target=None,
        simulated_size_fraction=Decimal("1"),
        fee_bps=Decimal("10"),
        slippage_bps=Decimal("5"),
        created_at=CLOSE + timedelta(minutes=1),
    )
    base.update(changes)
    return SignalRecord(**base)  # type: ignore[arg-type]


def test_actionable_only_at_forward_pass_with_valid_fresh_data() -> None:
    record = signal()
    assert record.actionable is True
    assert (record.contract_id, record.schema_version) == ("C-110", "1")
    assert record.simulation_label == "SIMULATED"
    assert not (
        record.qualification_authorized
        or record.approval_authorized
        or record.execution_authorized
    )
    research = {"reason_codes": ("RESEARCH_ONLY",)}
    for stage in ("NOT_VALIDATED", "HISTORICAL_PASS", "FORWARD_TESTING", "FAIL"):
        assert signal(validation_stage=stage, **research).actionable is False
    assert signal(data_fresh=False, reason_codes=("DATA_STALE",)).actionable is False
    no_trade = signal(
        side="NO_TRADE",
        reason_codes=("NO_ENTRY",),
        simulated_entry=None,
        simulated_stop=None,
        simulated_size_fraction=None,
    )
    assert no_trade.actionable is False


def test_non_actionable_signal_needs_a_reason_and_bad_data_gives_no_trade() -> None:
    with pytest.raises(ValueError, match="reason code"):
        signal(validation_stage="FORWARD_TESTING")
    with pytest.raises(ValueError, match="NO_TRADE"):
        signal(data_quality_status="INVALID", reason_codes=("DATA_INVALID",))
    stale = signal(
        side="NO_TRADE",
        data_quality_status="STALE",
        data_fresh=False,
        reason_codes=("DATA_STALE",),
        simulated_entry=None,
        simulated_stop=None,
        simulated_size_fraction=None,
    )
    assert stale.actionable is False


def test_simulated_levels_are_checked() -> None:
    with pytest.raises(ValueError, match="stop"):
        signal(simulated_stop=Decimal("102"))
    with pytest.raises(ValueError, match="target"):
        signal(simulated_target=Decimal("100"))
    with pytest.raises(ValueError, match="entry and size"):
        signal(simulated_entry=None)
    with pytest.raises(ValueError, match="size"):
        signal(simulated_size_fraction=Decimal("1.5"))
    with pytest.raises(ValueError, match="finite Decimal"):
        signal(fee_bps=10)
    sell = signal(
        market="usdm",
        side="SELL",
        simulated_entry=Decimal("100"),
        simulated_stop=Decimal("104"),
        simulated_target=Decimal("90"),
        simulated_size_fraction=Decimal("0.5"),
    )
    assert sell.actionable is True
    with pytest.raises(ValueError, match="Spot cannot open a short"):
        replace(sell, market="spot")
    with pytest.raises(ValueError, match="no simulated entry"):
        signal(side="EXIT")


def test_identity_is_the_natural_key_and_no_look_ahead() -> None:
    record = signal()
    later = replace(record, created_at=CLOSE + timedelta(hours=3))
    assert later.signal_id == record.signal_id
    assert later.content_sha256 != record.content_sha256
    assert record.signal_id == signal_id_for(
        "synthetic-strategy", "1", "spot", "BTCUSDT", "1d", CLOSE
    )
    assert signal(symbol="ETHUSDT").signal_id != record.signal_id
    assert signal(market="usdm").signal_id != record.signal_id
    with pytest.raises(ValueError, match="before its candle closes"):
        signal(created_at=CLOSE - timedelta(seconds=1))
    with pytest.raises(ValueError):
        signal(candle_close_time=datetime(2026, 12, 4))
    with pytest.raises(ValueError, match="UPPER_SNAKE_CASE"):
        signal(validation_stage="FAIL", reason_codes=("not a code",))
    with pytest.raises(ValueError, match="Market"):
        signal(market="coinm")


def test_lineage_round_trip_is_canonical() -> None:
    record = signal(simulated_target=Decimal("120.25"))
    key = key_for(record)
    assert (key.contract_id, key.record_id, key.version) == (
        "C-110",
        str(record.signal_id),
        "1",
    )
    document = encode(record)
    assert decode(document) == record
