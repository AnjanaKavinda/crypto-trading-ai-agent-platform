"""Focused tests for the EX1 Spot symbol registry (#606)."""

from __future__ import annotations

from typing import get_args

from trading_platform_api.lineage.policy import PERSONAL_SPOT_INSTRUMENTS
from trading_platform_api.readiness_api import readiness
from trading_platform_api.research.engine_registry import (
    ENGINE_REGISTRY,
    PAXG_FORWARD_E2V,
    XAU_FORWARD_R1,
)
from trading_platform_api.spot_research import ApprovedInstrument, Instrument
from trading_platform_api.spot_symbols import (
    ALL_INSTRUMENTS,
    APPROVED_INSTRUMENTS,
    SPOT_SYMBOLS,
)


def test_registry_statuses_and_every_api_type_agree() -> None:
    research = {s.symbol for s in SPOT_SYMBOLS if s.status == "RESEARCH"}
    assert research == {
        "ADAUSDT",
        "DOGEUSDT",
        "LTCUSDT",
        "LINKUSDT",
        "AVAXUSDT",
        "DOTUSDT",
        "TRXUSDT",
        "BCHUSDT",
        "PAXGUSDT",
    }
    assert set(get_args(Instrument)) == ALL_INSTRUMENTS
    assert set(get_args(ApprovedInstrument)) == APPROVED_INSTRUMENTS
    assert PERSONAL_SPOT_INSTRUMENTS == APPROVED_INSTRUMENTS
    assert len(APPROVED_INSTRUMENTS) == 5


def test_research_symbols_never_borrow_an_approved_stage() -> None:
    # The engine evaluates only approved pairs until a symbol has its own
    # per-symbol stage source; a strategy's result never transfers. SE-G1:
    # PAXGUSDT has one (the E2v tracker), and is never mixed with other pairs.
    for entry in ENGINE_REGISTRY:
        if entry.stage_source == PAXG_FORWARD_E2V:
            assert entry.instruments == ("PAXG-USDT-SPOT",)
        elif entry.stage_source == XAU_FORWARD_R1:  # its own perp tracker (#633)
            assert entry.market == "usdm" and entry.instruments == ("XAUUSDT",)
        else:
            assert set(entry.instruments) <= APPROVED_INSTRUMENTS


def test_readiness_lists_symbols_with_status() -> None:
    listed = {s["symbol"]: s["status"] for s in readiness()["spot_symbols"]}
    assert listed["PAXGUSDT"] == "RESEARCH" and listed["BTCUSDT"] == "APPROVED"
