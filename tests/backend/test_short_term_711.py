"""#711 futures-short-term-quality-v1, part 1: the frozen I1-1h base replay.

All candles here are SYNTHETIC (the IF1 test generator); no real prices.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from test_intraday_futures import PROTOCOL as TEST_IF1
from test_intraday_futures import write_data, write_margins
from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research import short_term as st
from trading_platform_api.research.carry_inputs import load_margin_schedule
from trading_platform_api.research.report import StudyError

D = Decimal


def _setup(tmp_path: Path):
    write_data(tmp_path)
    margins = load_margin_schedule(write_margins(tmp_path / "m.json"), TEST_IF1.symbols)
    checks, problems = if1.preflight(tmp_path, margins, TEST_IF1)
    assert problems == []
    window = if1.SetWindow(
        "D", if1._ms(TEST_IF1.development_start), if1._ms(TEST_IF1.holdout_start)
    )
    return checks, margins, window


def test_costs_are_the_preregistered_round_trips() -> None:
    assert st.round_trip_cost() == D("0.0016")
    assert st.round_trip_cost(D("1.5")) == D("0.0024")


def test_base_rule_is_ifs_frozen_protocol() -> None:
    assert st.check_base_rule() == st.IF1_PROTOCOL_SHA256
    changed = if1.PROTOCOL.__class__(breakout_bars=47)
    with pytest.raises(StudyError, match="base rule changed"):
        st.check_base_rule(changed)


def test_per_coin_replay_equals_the_multi_coin_if1_trades(tmp_path: Path) -> None:
    """Without a margin skip, BTCUSDT's I1-1h trades are IF1's trades exactly."""
    checks, margins, window = _setup(tmp_path)
    starts = if1.symbol_starts(checks, window.start_ms, "1h")
    run = if1.replay(tmp_path, checks, starts, window, "1h", margins, TEST_IF1)
    book = run["books"][("I1", D(1))]
    assert book.skipped_no_margin == 0
    stressed = run["books"][("I1", D("1.5"))]
    expected = [
        (t.side, t.entry_ms, t.exit_ms, t.reason, t.net_return)
        for t in book.trades
        if t.symbol == "BTCUSDT"
    ]
    expected_15 = [t.net_return for t in stressed.trades if t.symbol == "BTCUSDT"]
    trades = st.base_trades(tmp_path, "BTCUSDT", checks["BTCUSDT"], window, margins)
    assert expected, "the synthetic series must produce I1-1h trades"
    assert [
        (t.side, t.entry_ms, t.exit_ms, t.reason, t.net_1x) for t in trades
    ] == expected
    assert [t.net_15x for t in trades] == expected_15
    # the signal bar is the bar before the fill, closing at the fill's open here
    assert all(t.signal_close_ms == t.entry_ms for t in trades)
    assert len(st.trades_sha256(trades)) == 64
    assert st.trades_sha256(trades) == st.trades_sha256(
        st.base_trades(tmp_path, "BTCUSDT", checks["BTCUSDT"], window, margins)
    )


def test_only_study_coins_are_replayed() -> None:
    with pytest.raises(StudyError, match="not a study coin"):
        st.coin_protocol("DOGEUSDT")
