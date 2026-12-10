"""Focused tests for the R1 forward tracker on XAUUSDT (#633).

Every candle, mark, funding rate and margin tier here is SYNTHETIC; nothing
reaches Binance and no value is real.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from trading_platform_api.research.candles import Candle
from trading_platform_api.research.strategy import StrategySignals
from trading_platform_api.research.xau_forward import (
    FEE,
    SLIPPAGE,
    Mark,
    descriptive,
    history_start,
    simulate,
    xau_forward_record,
)

DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
D0 = datetime(2026, 3, 2, tzinfo=UTC)  # SYNTHETIC
RATE = Decimal("0.0001")


@dataclass(frozen=True)
class FakeRows:
    """SYNTHETIC stand-in for a validated ``futures_api.Dataset``."""

    rows: tuple[tuple[str, ...], ...]
    interval: str
    events: tuple[str, ...] = ()
    sha256: str = "synthetic"


def ms(at: datetime) -> str:
    return str(int(at.timestamp() * 1000))


def flat(days: int, price: str = "100", start: datetime = D0) -> tuple[Candle, ...]:
    p = Decimal(price)
    return tuple(Candle(start + DAY * i, p, p, p, p, Decimal(1)) for i in range(days))


def marks(days: int, low: str = "100", start: datetime = D0) -> dict[datetime, Mark]:
    return {
        start + HOUR * h: Mark(Decimal(100), Decimal(low)) for h in range(days * 24)
    }


def four_hourly(days: int, start: datetime = D0) -> dict[datetime, Decimal]:
    return {start + HOUR * h: RATE for h in range(0, days * 24, 4)}


def signals(days: int, enter: int, leave: int) -> StrategySignals:
    return StrategySignals(
        enter_long=tuple(i == enter for i in range(days)),
        exit_long=tuple(i == leave for i in range(days)),
        stop_distance=(None,) * days,
        first_tradable_index=0,
        stopless=True,
    )


class Tiers:
    def __init__(self, rate: Decimal) -> None:
        self.rate = rate

    def maintenance(self, symbol: str, at: datetime, notional: Decimal) -> Decimal:
        assert symbol == "XAUUSDT"
        return notional * self.rate


def test_long_trade_pays_funding_between_entry_and_exit() -> None:
    """Signal at day 0 close, entry at day 1 open, exit signal at day 2 close,
    exit at day 3 open: settlements after the entry open through the exit open
    (5 on day 1, 6 on day 2, the day-3 00:00 one) = 12 are paid."""
    run = simulate(
        flat(5),
        start=0,
        marks=marks(5),
        funding=four_hourly(5),
        margins=Tiers(Decimal("0.005")),
        signals=signals(5, enter=0, leave=2),
    )
    units = (1 - FEE) / (Decimal(100) * (1 + SLIPPAGE))
    proceeds = units * 100 * (1 - SLIPPAGE) * (1 - FEE) - 12 * RATE * units * 100
    (trade,) = run.trades
    assert trade.exit_reason == "SIGNAL_EXIT"
    assert trade.entry_time == D0 + DAY and trade.exit_time == D0 + 3 * DAY
    assert trade.net_return == proceeds - 1
    assert run.liquidation_check == "VERIFIED" and not run.liquidated
    assert run.equity[-1] == proceeds


def test_unpublished_settlement_is_no_funding() -> None:
    settlements = four_hourly(5)
    del settlements[D0 + DAY + 8 * HOUR]  # XAUUSDT funding-gap rule
    run = simulate(
        flat(5),
        start=0,
        marks=marks(5),
        funding=settlements,
        margins=None,
        signals=signals(5, enter=0, leave=2),
    )
    units = (1 - FEE) / (Decimal(100) * (1 + SLIPPAGE))
    proceeds = units * 100 * (1 - SLIPPAGE) * (1 - FEE) - 11 * RATE * units * 100
    assert run.trades[0].net_return == proceeds - 1
    assert run.liquidation_check == "UNVERIFIED"


def test_liquidation_is_total_loss_of_margin() -> None:
    run = simulate(
        flat(5),
        start=0,
        marks=marks(5, low="40"),
        funding={},
        # At 1x long the balance at the mark low equals the notional, so only
        # a SYNTHETIC 100% maintenance rate (or funding drain) can liquidate.
        margins=Tiers(Decimal(1)),
        signals=signals(5, enter=0, leave=3),
    )
    (trade,) = run.trades
    assert run.liquidated and trade.exit_reason == "LIQUIDATION"
    assert trade.net_return == Decimal(-1)
    assert run.equity[-1] == 0


def test_missing_mark_at_a_settlement_fails_closed() -> None:
    gappy = marks(5)
    del gappy[D0 + DAY + 4 * HOUR]
    with pytest.raises(ValueError, match="no mark price"):
        simulate(
            flat(5),
            start=0,
            marks=gappy,
            funding=four_hourly(5),
            margins=None,
            signals=signals(5, enter=0, leave=2),
        )


def datasets(start: datetime, days_after: int) -> tuple[FakeRows, FakeRows, FakeRows]:
    first = history_start(start)
    days = (start - first).days + days_after
    klines = FakeRows(
        tuple(
            (ms(first + DAY * i), "100", "100", "100", "100", "1", "0")
            for i in range(days)
        ),
        "1d",
    )
    mark = FakeRows(
        tuple(
            (ms(first + HOUR * h), "100", "100", "100", "100", "0", "0")
            for h in range(days * 24)
        ),
        "1h",
    )
    funding = FakeRows(
        tuple((ms(first + HOUR * h), "0.0001") for h in range(0, days * 24, 4)),
        "4h",
        events=(
            "XAUUSDT missing funding settlement 2026-10-20T08:00:00+00:00:"
            " none published by Binance; no funding paid or received",
        ),
    )
    return klines, mark, funding


def test_record_is_forward_testing_research_and_lists_events() -> None:
    start = datetime(2026, 12, 6, tzinfo=UTC)  # SYNTHETIC start for the test
    klines, mark, funding = datasets(start, days_after=4)
    record = xau_forward_record(
        klines, mark, funding, start=start, as_of=start + 4 * DAY, margins=None
    )
    assert record["stage"] == "FORWARD_TESTING"
    assert record["reason"] == "REVIEW_POINT_NOT_REACHED"
    assert record["market"] == "usdm" and record["closed_trades"] == 0
    assert record["authority"] == dict.fromkeys(
        ("qualification_authorized", "approval_authorized", "execution_authorized"),
        False,
    )
    assert any("missing funding settlement" in e for e in record["exchange_events"])
    assert record["descriptive"]["status"] == "INFORMATIONAL_NEVER_JUDGED"
    assert record["descriptive"]["funding_missing_settlements"] == 1
    assert record["review_point"]["date"] == datetime(2027, 6, 6, tzinfo=UTC)


def test_record_fails_closed_on_short_or_stale_history() -> None:
    start = datetime(2026, 12, 6, tzinfo=UTC)
    klines, mark, funding = datasets(start, days_after=4)
    with pytest.raises(ValueError, match="latest closed day"):
        xau_forward_record(
            klines, mark, funding, start=start, as_of=start + 6 * DAY, margins=None
        )
    short = FakeRows(klines.rows[3:], "1d")
    with pytest.raises(ValueError, match="fixed warm-up"):
        xau_forward_record(
            short, mark, funding, start=start, as_of=start + 4 * DAY, margins=None
        )


def test_start_not_reached_is_reported() -> None:
    start = datetime(2026, 12, 6, tzinfo=UTC)
    klines, mark, funding = datasets(start, days_after=0)
    record = xau_forward_record(
        klines, mark, funding, start=start, as_of=start, margins=None
    )
    assert record["reason"] == "PROSPECTIVE_START_NOT_REACHED"


def test_descriptive_counts_a_missing_slot_as_zero() -> None:
    funding = FakeRows(
        (("0", "0.0001"), (str(8 * 3_600_000), "0.0001")),
        "4h",
        events=("XAUUSDT missing funding settlement x",),
    )
    section = descriptive(funding, None, None)
    assert section["funding_mean_annualised"] == (
        Decimal("0.0002") / 3 * Decimal(365 * 6)
    )
    assert section["basis"].startswith("UNAVAILABLE")
