"""Focused tests for the F-XS simulator (#662): scores, selection and book.

Every price, rate and candle here is a labelled SYNTHETIC fixture; no figure
is a research result. Hand-computed values are checked exactly in Decimal.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from trading_platform_api.research import xs_trend as x
from trading_platform_api.research.carry_inputs import MarginSchedule, MarginTier
from trading_platform_api.research.report import StudyError

D = Decimal
H = 3_600_000
DAY = 24 * H
MONDAY = x.ms("2021-01-04")  # a Monday


def margins(symbols=x.SYMBOLS, rate="0.0065") -> MarginSchedule:
    """SYNTHETIC tier table in the carry format (not Binance's)."""
    start, end = datetime(2020, 1, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)
    tiers = tuple(
        MarginTier(s, start, end, D(0), D(10_000), D(rate), D(0)) for s in symbols
    )
    return MarginSchedule("https://example.invalid/synthetic", start, tiers, "0" * 64)


def closes(prices: list[str], last_day: int) -> dict[int, Decimal]:
    """SYNTHETIC daily closes ending on ``last_day``."""
    n = len(prices)
    return {last_day - (n - 1 - i) * DAY: D(v) for i, v in enumerate(prices)}


# ----------------------------------------------------------------- scores


def test_scores_skip_the_last_day_and_use_their_own_lookback() -> None:
    s_day = MONDAY - 2 * DAY  # Saturday: the day before the skipped Sunday
    prices = ["100"] + ["110"] * 28 + ["999"]  # the skipped Sunday is 999
    daily = closes(prices, MONDAY - DAY)
    assert daily[s_day] == D(110)
    assert x.score(daily, MONDAY, x.CANDIDATES[0]) == D("0.1")  # 110/100 - 1
    assert x.score(daily, MONDAY, x.CANDIDATES[1]) is None  # 84 days missing
    del daily[s_day - 5 * DAY]
    assert x.score(daily, MONDAY, x.CANDIDATES[0]) is None  # a gap: not eligible


def test_volatility_scaled_score() -> None:
    prices = [D(100)]
    for i in range(28):
        prices.append(prices[-1] * (D("1.02") if i % 2 else D("0.99")))
    daily = closes([str(p) for p in prices] + ["1"], MONDAY - DAY)
    returns = [b / a - 1 for a, b in zip(prices, prices[1:])]
    mean = sum(returns) / 28
    std = (sum((r - mean) ** 2 for r in returns) / 27).sqrt()
    expected = (prices[-1] / prices[0] - 1) / std
    assert x.score(daily, MONDAY, x.CANDIDATES[2]) == expected


def test_selection_ties_and_fail_closed() -> None:
    scores = {
        "A": D(3),
        "B": D(3),
        "C": D(1),
        "D": D(0),
        "E": D(-1),
        "F": D(-1),
        "G": None,
    }
    longs, shorts = x.select(scores)
    assert longs == ["A", "B", "C"]
    assert shorts == ["F", "E", "D"]  # ties: symbol descending for shorts
    with pytest.raises(StudyError, match="Only 5 coins"):
        x.select({k: v for k, v in scores.items() if k != "A"})
    assert x.mondays(x.ms("2021-01-01"), x.ms("2021-01-19")) == [
        MONDAY,
        MONDAY + 7 * DAY,
        MONDAY + 14 * DAY,
    ]


def test_protocol_numbers_are_the_approved_text() -> None:
    p = x.PROTOCOL
    assert (p.development_start, p.development_end_exclusive) == (
        "2021-01-01",
        "2025-01-01",
    )
    assert (p.holdout_start, p.holdout_end_exclusive) == ("2025-01-01", "2026-12-05")
    assert (p.mean_block_days, p.bootstrap_resamples, p.bootstrap_seed) == (
        10,
        20_000,
        20261210,
    )
    assert p.bootstrap_quantile == D("0.05") / 3
    assert (p.taker_fee, p.slippage_majors, p.slippage_others) == (
        D("0.0005"),
        D("0.0003"),
        D("0.0005"),
    )
    assert (p.min_development_days, p.min_development_rebalances) == (500, 150)
    assert len(p.symbols) == 13 and p.capital_usdt == 1000
    assert len({c.content_sha256 for c in x.CANDIDATES}) == 3


# ------------------------------------------------------------------- book


def test_trades_resize_reduce_and_flip_with_exact_costs() -> None:
    book = x.Book(margins(), D(1), D(1000))
    book.trade("BTCUSDT", D(1), D(100), 0)  # buy 1 at 100 * 1.0003
    fill = D("100.03")
    assert book.positions["BTCUSDT"].entry == fill
    assert book.cash == D(1000) - fill * D("0.0005")
    book.trade("BTCUSDT", D(1), D(110), H)  # resize up: average entry
    assert book.positions["BTCUSDT"].entry == (fill + D("110.033")) / 2
    cash = book.cash
    book.trade("BTCUSDT", D(-1), D(120), 2 * H)  # sell 1 at 120 * 0.9997
    sold = D("119.964")
    entry = (fill + D("110.033")) / 2
    assert book.cash == cash + (sold - entry) - sold * D("0.0005")
    book.trade("BTCUSDT", D(-3), D(120), 3 * H)  # close 1, open a 2-unit short
    assert book.positions["BTCUSDT"].qty == -2
    assert book.positions["BTCUSDT"].entry == sold
    assert book.ledger.legs["long"] + book.ledger.legs["short"] == sum(
        book.ledger.pnl.values()
    )


def test_funding_direction_and_entry_hour() -> None:
    book = x.Book(margins(), D(1), D(1000))
    book.trade("ETHUSDT", D(-2), D(50), 8 * H)
    book.settle("ETHUSDT", 8 * H, D("0.0001"), D(50))  # opened at it: skipped
    cash = book.cash
    book.settle("ETHUSDT", 16 * H, D("0.0001"), D(50))
    assert book.cash == cash + D(2) * D(50) * D("0.0001")  # the short receives
    assert book.positions["ETHUSDT"].funding == D("0.01")


def test_a_short_is_liquidated_when_the_price_doubles() -> None:
    book = x.Book(margins(), D(1), D(1000))
    book.trade("DOGEUSDT", D(-1000), D("0.1"), MONDAY)
    entry = book.positions["DOGEUSDT"].entry
    margin = D(1000) * entry
    cash = book.cash
    calm = x.Bar(MONDAY + H, D("0.1"), D("0.15"), D("0.1"), D("0.1"))
    book.check_liquidation("DOGEUSDT", calm)
    assert "DOGEUSDT" in book.positions
    spike = x.Bar(MONDAY + 2 * H, D("0.1"), D("0.2"), D("0.1"), D("0.19"))
    book.check_liquidation("DOGEUSDT", spike)
    assert "DOGEUSDT" not in book.positions and book.liquidations == 1
    assert book.cash == cash - margin
    book.check_liquidation("DOGEUSDT", None)  # nothing open: nothing counted
    assert book.unchecked_bars == 0


# ---------------------------------------------------------------- one set


def flat_feeds(days: int, start: int, symbols, *, halt: tuple[str, int] | None = None):
    """SYNTHETIC: each coin trades flat at its own price; daily closes rise
    by its rank, so the ranking is fixed (A strongest)."""
    feeds = {}
    for rank, symbol in enumerate(symbols):
        price = D(10 + rank)
        history = {
            start - (i + 1) * DAY: price * (1 + D(len(symbols) - rank) / 100) ** -(i)
            for i in range(120)
        }
        history.update({start + i * DAY: price for i in range(days)})
        hours = [
            x.Bar(start + h * H, price, price, price, price)
            for h in range(days * 24)
            if halt is None or (symbol, start + h * H) != halt
        ]
        feeds[symbol] = x.Feed(history, iter(hours), iter(list(hours)), {})
    return feeds


def test_a_flat_market_loses_exactly_its_costs_and_samples_every_day() -> None:
    symbols = x.SYMBOLS[:7]
    start = x.ms("2021-01-01")
    result = x.run_set(
        flat_feeds(15, start, symbols),
        margins(),
        start,
        start + 15 * DAY,
        candidate=x.CANDIDATES[0],
    )
    assert [t for t, _ in result.daily_equity] == [start + i * DAY for i in range(16)]
    assert result.rebalances == 2  # Mondays 2021-01-04 and 2021-01-11
    first = result.selections[0]
    assert first["longs"] == ["BTCUSDT", "ETHUSDT", "BNBUSDT"]
    assert first["shorts"] == ["ADAUSDT", "DOGEUSDT", "XRPUSDT"]
    final = result.daily_equity[-1][1]
    # Every unit of PnL is in the ledger (fees and slippage here); Decimal
    # division leaves only 28th-digit rounding.
    assert abs(final - (D(1000) + sum(result.ledger.pnl.values()))) < D("1e-20")
    assert -sum(result.ledger.fees.values()) > 0 and final < D(1000)
    assert result.liquidations == 0
    stressed = x.run_set(
        flat_feeds(15, start, symbols),
        margins(),
        start,
        start + 15 * DAY,
        candidate=x.CANDIDATES[0],
        multiplier=D("1.5"),
    )
    assert stressed.daily_equity[-1][1] < result.daily_equity[-1][1]


def test_a_halted_open_delays_the_whole_rebalance_one_hour() -> None:
    symbols = x.SYMBOLS[:7]
    start = x.ms("2021-01-01")
    result = x.run_set(
        flat_feeds(5, start, symbols, halt=("BTCUSDT", MONDAY)),
        margins(),
        start,
        start + 5 * DAY,
        candidate=x.CANDIDATES[0],
    )
    assert result.rebalances == 1
    assert result.ledger.traded_notional > 0  # filled at 01:00 instead


def test_the_basket_is_long_every_eligible_coin() -> None:
    symbols = x.SYMBOLS[:7]
    start = x.ms("2021-01-01")
    result = x.run_set(
        flat_feeds(5, start, symbols),
        margins(),
        start,
        start + 5 * DAY,
        candidate=None,
    )
    assert result.selections[0]["longs"] == sorted(symbols)
    assert result.ledger.legs["short"] == 0


def test_a_held_hour_without_a_mark_is_counted() -> None:
    symbols = x.SYMBOLS[:7]
    start = x.ms("2021-01-01")
    feeds = flat_feeds(5, start, symbols)
    # SYNTHETIC: drop BTCUSDT's mark for the hour after the Monday fill.
    btc = feeds["BTCUSDT"]
    marks = [b for b in btc.marks if b.open_ms != MONDAY + H]
    feeds["BTCUSDT"] = x.Feed(btc.daily_closes, btc.klines, iter(marks), btc.funding)
    result = x.run_set(
        feeds, margins(), start, start + 5 * DAY, candidate=x.CANDIDATES[0]
    )
    assert result.unchecked_bars == 1
