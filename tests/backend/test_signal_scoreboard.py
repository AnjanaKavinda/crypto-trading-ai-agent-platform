"""Focused tests for LM1b: the research-signal scoreboard (#650).

Every outcome here is a labelled SYNTHETIC fixture built directly; no figure is
a research result.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from test_signal_engine import FakeSpot
from test_spot_research_api import client_for
from trading_platform_api.research.signal_outcome import SignalOutcomeRecord
from trading_platform_api.research.signal_scoreboard import (
    FORWARD_PASS,
    NOT_PROVEN,
    scoreboard,
    trade_stats,
)

D = Decimal
T0 = datetime(2026, 12, 1, tzinfo=UTC)
DAY = timedelta(days=1)


def outcome(
    day: int,
    *,
    side: str = "BUY",
    net: str = "0.01",
    trend: str = "ABOVE_200D",
    vol: str = "MID",
    stage: str = "FAIL",
    symbol: str = "BTCUSDT",
    market: str = "spot",
) -> SignalOutcomeRecord:
    """A SYNTHETIC C-111 outcome."""
    close = T0 + DAY * day
    trade = side in {"BUY", "SELL"}
    return SignalOutcomeRecord(
        signal_id=uuid4(),
        signal_content_sha256="a" * 64,
        strategy_id="synthetic-strategy",
        strategy_version="1",
        strategy_sha256="b" * 64,
        market=market,
        symbol=symbol,
        timeframe="1d",
        signal_close_time=close,
        side=side,
        validation_stage=stage,
        kind="TRADE" if trade else "HORIZON",
        entry_time=close if trade else None,
        entry_fill=D(100) if trade else None,
        exit_time=close + DAY if trade else None,
        exit_fill=D(101) if trade else None,
        exit_reason="SIGNAL_EXIT" if trade else None,
        bars_held=1 if trade else None,
        gross_return=D(net) if trade else None,
        funding_return=D(0) if trade else None,
        net_return=D(net) if trade else None,
        return_1=None if trade else D("0.01"),
        return_5=None if trade else D("0.02"),
        return_20=None if trade else D("-0.03"),
        max_adverse_excursion=D("-0.01"),
        max_favourable_excursion=D("0.02"),
        fee_bps=D(10),
        slippage_bps=D(5),
        regime_btc_trend=trend,
        regime_volatility=vol,
        candles_sha256="c" * 64,
        candles_first_open=close - DAY * 10,
        candles_last_open=close,
        regime_inputs_sha256="d" * 64,
        computed_at=close + DAY * 30,
    )


def test_trade_stats_after_costs() -> None:
    trades = [outcome(0, net="0.10"), outcome(1, net="-0.05"), outcome(2, net="0.02")]
    stats = trade_stats(trades)
    assert stats["trades"] == 3 and stats["wins"] == 2
    assert stats["win_rate"] == D(2) / D(3)
    assert stats["average_win"] == D("0.06")
    assert stats["average_loss"] == D("-0.05")
    assert stats["expectancy"] == D("0.07") / D(3)
    assert stats["profit_factor"] == D("0.12") / D("0.05")
    # Compounded in exit order: 1.10 -> 1.045 (drawdown 5%) -> 1.0659.
    assert stats["max_drawdown"] == (D("1.10") - D("1.10") * D("0.95")) / D("1.10")
    empty = trade_stats([])
    assert empty["trades"] == 0 and empty["expectancy"] is None
    assert trade_stats([outcome(0, net="0.01")])["profit_factor"] is None


def test_groups_regimes_horizons_and_labels() -> None:
    items = [
        outcome(0, net="0.04", trend="ABOVE_200D", vol="LOW"),
        outcome(1, net="-0.02", trend="BELOW_200D", vol="HIGH"),
        outcome(2, side="NO_TRADE"),
        outcome(3, side="EXIT"),
        outcome(4, net="0.01", symbol="ETHUSDT", stage="FORWARD_PASS"),
    ]
    rows = {row["symbol"]: row for row in scoreboard(items)}
    btc = rows["BTCUSDT"]
    assert btc["label"] == NOT_PROVEN and btc["latest_validation_stage"] == "FAIL"
    assert btc["signals"] == 4
    assert btc["signals_by_side"] == {"BUY": 2, "SELL": 0, "EXIT": 1, "NO_TRADE": 1}
    assert btc["trades"]["trades"] == 2
    assert btc["by_btc_trend"]["ABOVE_200D"]["expectancy"] == D("0.04")
    assert btc["by_btc_trend"]["BELOW_200D"]["expectancy"] == D("-0.02")
    assert btc["by_btc_trend"]["UNAVAILABLE"]["trades"] == 0
    assert btc["by_volatility"]["HIGH"]["trades"] == 1
    assert btc["no_trade_horizons"]["signals"] == 2
    assert btc["no_trade_horizons"]["mean_return_20"] == D("-0.03")
    assert (btc["first_signal_close"], btc["last_signal_close"]) == (T0, T0 + DAY * 3)
    assert rows["ETHUSDT"]["label"] == FORWARD_PASS


def test_futures_sell_outcomes_count_as_trades() -> None:
    """SYNTHETIC: a Futures short (SELL) is a trade and is counted by side."""
    items = [
        outcome(0, net="0.03", market="usdm"),
        outcome(1, side="SELL", net="-0.01", market="usdm"),
    ]
    (row,) = scoreboard(items)
    assert row["signals_by_side"] == {"BUY": 1, "SELL": 1, "EXIT": 0, "NO_TRADE": 0}
    assert row["trades"]["trades"] == 2
    assert row["trades"]["expectancy"] == D("0.01")


class FakeOutcomes:
    def __init__(self, items: list[SignalOutcomeRecord]):
        self.items = items

    async def all(self) -> list[SignalOutcomeRecord]:
        return self.items


def test_scoreboard_api_is_labelled_and_filtered() -> None:
    items = [outcome(0), outcome(1, symbol="ETHUSDT")]
    with client_for(FakeSpot(), allowed_origin="http://127.0.0.1:5173") as client:  # type: ignore[arg-type]
        assert client.get("/api/research/signal-outcomes/scoreboard").status_code == 503
        client.app.state.signal_store = object()  # type: ignore[attr-defined]
        client.app.state.signal_outcome_store = FakeOutcomes(items)  # type: ignore[attr-defined]
        body = client.get("/api/research/signal-outcomes/scoreboard").json()
        assert body["outcomes"] == 2 and len(body["groups"]) == 2
        assert "never makes a signal actionable" in body["rule"]
        assert body["groups"][0]["label"] == NOT_PROVEN
        assert body["groups"][0]["trades"]["expectancy"] == "0.01"
        one = client.get(
            "/api/research/signal-outcomes/scoreboard?symbol=ETHUSDT"
        ).json()
        assert [g["symbol"] for g in one["groups"]] == ["ETHUSDT"]
