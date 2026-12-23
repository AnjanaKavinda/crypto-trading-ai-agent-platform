"""futures-orderflow-full-v1 steps 2 and 3: the freeze and the development run (#516).

Every price, bar, reduced day, report and freeze record here is SYNTHETIC, and
every HTTP call is mocked: nothing reaches Binance, no figure is real, and no
development result of the study exists in this file.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import test_orderflow0_516 as s0
import test_orderflow1_516 as t1
from trading_platform_api.research import orderflow0_jobs as jobs
from trading_platform_api.research import orderflow0_rules as rules
from trading_platform_api.research import orderflow0_sources as sources
from trading_platform_api.research import orderflow1 as s1
from trading_platform_api.research import orderflow23 as s23
from trading_platform_api.research.provenance import ProvenanceError

COIN, COMMIT = s0.COIN, s0.COMMIT
UNIT = 10**8
DAY0 = t1.DEV[0]  # the first SYNTHETIC development day
START = jobs.day_start_ms(DAY0)
MINUTE, HOUR = 60_000, 3_600_000


def flat(price: float = 100.0) -> tuple[int, int, int, int]:
    value = int(price * UNIT)
    return (value, value, value, value)


def bar(
    opened: float, high: float, low: float, close: float
) -> tuple[int, int, int, int]:
    return (int(opened * UNIT), int(high * UNIT), int(low * UNIT), int(close * UNIT))


def market(
    minutes: list[tuple[int, int, int, int] | None],
    coin: str = COIN,
    marks: dict[int, list[int]] | None = None,
    funding: list[tuple[int, Decimal]] | None = None,
) -> s23.Market:
    """A SYNTHETIC market. Without ``marks``, every hour has a flat 1h mark."""
    if marks is None:
        hours = range(len(minutes) // 60 + 2)
        marks = {START + h * HOUR: list(flat()) for h in hours}
    return s23.Market(coin, START, minutes, marks, funding or [], {})


def price(value: float) -> Decimal:
    return Decimal(int(value * UNIT))


# ---- the rules are pinned -------------------------------------------------------------


def test_the_numbers_are_the_frozen_ones_and_a_change_fails_closed(
    monkeypatch: Any,
) -> None:
    s23.check()
    assert len(s23.TRADING_CELLS) == 11 == s23.K
    assert s23.INFORMATION_CELL == "A3 1d" and "A3 1d" not in s23.TRADING_CELLS
    assert sorted([*s23.TRADING_CELLS, "A3 1d"]) == sorted(s1.CELLS)
    assert (s23.SEED, s23.RESAMPLES) == (20261218, 122_000)
    assert round(s1.level_for(s23.K), 20) == round(Decimal("0.05") / 61, 20)
    # Section 14's coin pairs, without the coins step 0 dropped.
    assert s23.WORKERS == (
        ("BTCUSDT", "ETHUSDT"),
        ("SOLUSDT", "BNBUSDT"),
        ("XRPUSDT", "DOGEUSDT"),
        ("XAUUSDT",),
    )
    assert s23.INFORMATION_HEADING == (
        "information only \u2014 no verdict, not counted in k, cannot be promoted"
    )
    monkeypatch.setitem(s23.STEP23_CONSTANTS, "gate_trades_min", "50")
    with pytest.raises(rules.Step0Error, match="STEP23_RULES_CHANGED"):
        s23.check()


def test_a_changed_text_stops_every_stage(monkeypatch: Any) -> None:
    monkeypatch.setattr(rules, "PREREG_SHA256", "0" * 64)
    with pytest.raises(rules.Step0Error):
        s23.check()


# ---- days: development only -----------------------------------------------------------


def test_only_development_days_are_read(tmp_path: Path) -> None:
    assert s23.development_days("BTCUSDT")[0] == date(2024, 7, 1)
    assert s23.development_days("BTCUSDT")[-1] == date(2025, 6, 30)
    assert s23.development_days("XAUUSDT")[0] == date(2026, 4, 1)
    assert s23.development_days("XAUUSDT")[-1] == date(2026, 7, 31)
    fake = s0.Fake()
    for coin, day in (
        ("BTCUSDT", date(2025, 7, 1)),  # the first sealed day
        ("BTCUSDT", date(2024, 6, 30)),  # the last calibration day
        ("XAUUSDT", date(2026, 8, 1)),  # XAUUSDT's first sealed day
        ("XAUUSDT", date(2025, 1, 1)),  # a crypto development day, not gold's
    ):
        with pytest.raises(rules.Step0Error, match="OUTSIDE_DEVELOPMENT"):
            list(jobs.run_days(s0.context(fake, tmp_path), s23.PRICES, coin, [day]))
    with pytest.raises(rules.Step0Error, match="NOT_A_STUDY_COIN"):
        s23.refuse_outside_development("ADAUSDT", date(2024, 7, 1))
    assert fake.requests == []  # refused before any request


def test_funding_is_fetched_for_development_months_only(
    monkeypatch: Any, tmp_path: Path
) -> None:
    assert s23.funding_months("BTCUSDT")[0] == "2024-07"
    assert s23.funding_months("BTCUSDT")[-1] == "2025-06"
    assert s23.funding_months("XAUUSDT") == ["2026-04", "2026-05", "2026-06", "2026-07"]
    # SYNTHETIC window that ends inside a month: that month's file is refused.
    found = {"development": (date(2025, 7, 1), date(2025, 8, 15))}
    monkeypatch.setattr(rules, "windows", lambda source, coin: found)
    fake = s0.Fake()
    rows = "calc_time,funding_interval_hours,last_funding_rate\n"
    rows += f"{jobs.day_start_ms(date(2025, 7, 1)) + 8 * HOUR + 3},8,0.0001\n"
    fake.files[f"{COIN}-fundingRate-2025-07.zip"] = s0.zipped(rows)
    with pytest.raises(rules.Step0Error, match="OUTSIDE_DEVELOPMENT"):
        s23.fetch_funding(s0.context(fake, tmp_path), COIN)
    asked = [str(r.url).rsplit("/", 1)[-1] for r in fake.requests]
    assert asked and all("2025-07" in name for name in asked)  # August: no request
    assert not list((tmp_path / "tmp").glob("*/*"))
    found["development"] = (date(2025, 7, 1), date(2025, 7, 31))
    settled = s23.fetch_funding(s0.context(fake, tmp_path), COIN)
    # A settlement within a second of the hour is taken at the hour.
    assert settled == [
        (jobs.day_start_ms(date(2025, 7, 1)) + 8 * HOUR, Decimal("0.0001"))
    ]


def test_one_price_day_is_reduced_and_its_raw_files_deleted(
    t1_windows: None, tmp_path: Path
) -> None:
    fake = s0.Fake()
    hours = "open_time,open,high,low,close,volume,close_time,a,b,c,d,e\n" + "".join(
        f"{START + h * HOUR},100,101,99,100.5,0,{START + (h + 1) * HOUR - 1},0,0,0,0,0\n"
        for h in range(24)
    )
    fake.files[f"{COIN}-1h-{DAY0}.zip"] = s0.zipped(hours)
    metrics = "create_time,symbol,sum_open_interest,sum_open_interest_value\n"
    metrics += f"{DAY0} 00:05:00,{COIN},1000,100000\n"
    metrics += f"{DAY0 + s23.timedelta(days=1)} 00:00:00,{COIN},1010,101000\n"
    fake.files[f"{COIN}-metrics-{DAY0}.zip"] = s0.zipped(metrics)
    # SYNTHETIC: the mocked archive's klines are stamped for the step 0 day.
    fake.files[sources.archive_name("klines", COIN, DAY0)] = s0.zipped(
        t1.kline_csv(START)
    )
    list(jobs.run_days(s0.context(fake, tmp_path), s23.PRICES, COIN, [DAY0]))
    result = json.loads(jobs.result_path(tmp_path, s23.PRICES, COIN, DAY0).read_text())
    assert result["missing"] == [] and len(result["minutes"]) == 1440
    assert result["minutes"][0].split() == [str(v * UNIT) for v in (100, 101, 100, 100)]
    assert result["marks"]["23"] == [
        100 * UNIT,
        101 * UNIT,
        99 * UNIT,
        1005 * UNIT // 10,
    ]
    assert result["open_interest"] == {
        str(START + 5 * MINUTE): 1000 * UNIT,
        str(START + 24 * HOUR): 1010 * UNIT,
    }
    assert not s0.raw_left(tmp_path)
    kinds = [line["type"] for line in s0.manifest(tmp_path)]
    assert kinds == ["klines", "metrics", "markPriceKlines"]
    asked = {str(r.url) for r in fake.requests}
    assert any("/markPriceKlines/BTCUSDT/1h/" in url for url in asked)


t1_windows = t1.windows  # the SYNTHETIC windows of the step 1 tests


# ---- one trade: stop, target, time exit ----------------------------------------------


def test_the_stop_the_target_and_the_worse_outcome_inside_a_minute() -> None:
    stop, target = price(98), price(104)
    # A minute touching the target only.
    hit = market([flat(), bar(100, 104, 99, 103), flat()])
    out = s23.walk(hit, 1, 0, stop, target, 3)
    assert (out.reason, out.price, out.minute) == ("TARGET", target, 1)
    assert out.time == START + 2 * MINUTE  # out at the end of that minute
    # A minute touching the stop only.
    hit = market([flat(), bar(100, 101, 98, 99), flat()])
    assert s23.walk(hit, 1, 0, stop, target, 3).reason == "STOP"
    # A minute touching both: the worse outcome, a stop, and it is recorded.
    both = market([flat(), bar(100, 104, 98, 100), flat()])
    out = s23.walk(both, 1, 0, stop, target, 3)
    assert (out.reason, out.price, out.both_touched) == ("STOP", stop, True)
    # A minute opening beyond the stop exits at its open, not at the stop.
    gap = market([flat(), bar(97, 99, 96, 98), flat()])
    out = s23.walk(gap, 1, 0, stop, target, 3)
    assert (out.reason, out.price, out.time) == ("STOP_GAP", price(97), START + MINUTE)
    # The entry minute itself can be stopped, but cannot gap: it is the entry.
    first = market([bar(100, 100, 97, 99), flat()])
    assert s23.walk(first, 1, 0, stop, target, 2).reason == "STOP"
    # Shorts mirror: stop above, target below.
    short = market([flat(), bar(100, 102, 96, 97), flat()])
    out = s23.walk(short, -1, 0, price(102), price(96), 3)
    assert (out.reason, out.both_touched) == ("STOP", True)
    short = market([flat(), bar(100, 101, 96, 97), flat()])
    assert s23.walk(short, -1, 0, price(102), price(96), 3).reason == "TARGET"
    short = market([flat(), bar(103, 104, 102, 103), flat()])
    assert s23.walk(short, -1, 0, price(102), price(96), 3).reason == "STOP_GAP"


def test_the_time_exit_is_the_open_of_the_9th_bar_and_the_window_ends_a_trade() -> None:
    stop, target = price(90), price(110)
    assert s23.S23["bars_held"] == "8"  # the entry bar is the 1st, out at the 9th
    minutes = [flat() for _ in range(8 * 15)] + [bar(101, 105, 100, 104), flat()]
    out = s23.walk(market(minutes), 1, 0, stop, target, 8 * 15)
    assert (out.reason, out.price, out.time) == (
        "TIME",
        price(101),
        START + 120 * MINUTE,
    )
    # No kline at the exit minute: the last price seen.
    minutes[120] = None
    minutes[119] = bar(100, 100.5, 100, 100.25)
    out = s23.walk(market(minutes), 1, 0, stop, target, 120)
    assert (out.reason, out.price) == ("TIME", price(100.25))
    # The window ends first: closed at its last 1m close; nothing later is read.
    short = [flat(), flat(), bar(100, 101, 100, 100.75)]
    out = s23.walk(market(short), 1, 0, stop, target, 120)
    assert (out.reason, out.price) == ("END_OF_WINDOW", price(100.75))
    assert out.time == START + 3 * MINUTE
    # A missing 1m kline inside the hold is passed over.
    holed: list[Any] = [flat(), None, bar(100, 111, 100, 105), flat()]
    assert s23.walk(market(holed), 1, 0, stop, target, 4).reason == "TARGET"


# ---- one trade: costs, funding, liquidation ------------------------------------------


def test_costs_at_1x_and_1_5x() -> None:
    flat_day = market([flat() for _ in range(200)], "BTCUSDT")
    out = s23.Exit(120, START + 120 * MINUTE, price(100), "TIME")
    one = s23.value(flat_day, 1, START, price(100), out, Decimal(1))
    # BTC: taker 5 bps and slippage 3 bps a side. Long, in and out at 100:
    # proceeds = 0.9997 / 1.0003 per USDT; net = proceeds - 1 - fee - fee x proceeds.
    proceeds = Decimal("0.9997") / Decimal("1.0003")
    expected = proceeds - 1 - Decimal("0.0005") - Decimal("0.0005") * proceeds
    assert round(one["net"], 20) == round(expected, 20)
    assert one["gross"] == 0 and one["funding"] == 0 and not one["liquidated"]
    more = s23.value(flat_day, 1, START, price(100), out, Decimal("1.5"))
    proceeds = Decimal("0.99955") / Decimal("1.00045")
    expected = proceeds - 1 - Decimal("0.00075") - Decimal("0.00075") * proceeds
    assert round(more["net"], 20) == round(expected, 20)
    # The other coins (XAUUSDT included): slippage 5 bps a side.
    other = market([flat() for _ in range(200)], "XAUUSDT")
    wide = s23.value(other, -1, START, price(100), out, Decimal(1))
    proceeds = Decimal("1.0005") / Decimal("0.9995")
    expected = -(proceeds - 1) - Decimal("0.0005") - Decimal("0.0005") * proceeds
    assert round(wide["net"], 20) == round(expected, 20)


def test_funding_is_settled_after_the_entry_and_up_to_the_exit() -> None:
    rate = Decimal("0.001")
    settlements = [(START + h * HOUR, rate) for h in (0, 1, 2, 3)]
    held = market([flat() for _ in range(300)], "BTCUSDT", funding=settlements)
    out = s23.Exit(120, START + 2 * HOUR, price(100), "TIME")
    long = s23.value(held, 1, START, price(100), out, Decimal(1))
    # Entry at hour 0, exit at hour 2: the settlements at hours 1 and 2 count;
    # the one at the entry and the one after the exit do not. A long pays.
    units = 1 / (Decimal(100) * Decimal("1.0003"))
    assert round(long["funding"], 20) == round(-2 * rate * units * 100, 20)
    short = s23.value(held, -1, START, price(100), out, Decimal(1))
    assert short["funding"] > 0
    # Funding is not multiplied in the 1.5x run.
    stressed = s23.value(held, 1, START, price(100), out, Decimal("1.5"))
    units = 1 / (Decimal(100) * Decimal("1.00045"))
    assert round(stressed["funding"], 20) == round(-2 * rate * units * 100, 20)


def test_liquidation_on_the_1h_mark_and_a_missing_mark() -> None:
    minutes: list[Any] = [flat() for _ in range(300)]
    out = s23.Exit(180, START + 3 * HOUR, price(100), "TIME")
    marks = {START + h * HOUR: list(flat()) for h in range(5)}

    def run(side: int) -> dict[str, Any]:
        held = market(minutes, marks=marks)
        return s23.value(held, side, START, price(100), out, Decimal(1))

    # 1x isolated, maintenance 2.5% of the position's value: a short is
    # liquidated when the mark has about doubled (2 - x <= 0.025 x at x = 1.952).
    marks[START + HOUR] = list(bar(100, 196, 100, 150))
    liquidated = run(-1)
    assert liquidated["liquidated"] and liquidated["reason"] == "LIQUIDATION"
    assert liquidated["net"] == -(1 + Decimal("0.0005"))  # the margin and the entry fee
    assert liquidated["exit_time"] == START + HOUR
    marks[START + HOUR] = list(bar(100, 195, 100, 150))  # just under: it survives
    assert not run(-1)["liquidated"]
    # The same mark bar does not liquidate a long, nor does a 98% fall.
    assert not run(1)["liquidated"]
    marks[START + HOUR] = list(bar(100, 100, 2, 50))
    assert not run(1)["liquidated"]
    # A 1h mark missing while the position is held is counted.
    del marks[START + 2 * HOUR]
    assert run(1)["mark_gaps"] == 1


# ---- the book and the gate ------------------------------------------------------------


def a_trade(
    entry: int, exit_: int, net: str, coin: str = COIN, side: str = "long"
) -> dict[str, Any]:
    """One SYNTHETIC trade as a coin's step 3 stores it."""
    return {
        "coin": coin,
        "side": side,
        "entry_time": START + entry * HOUR,
        "month": "2025-07",
        "net": {"x1": net, "x1_5": net},
        "exit_time_by_run": {"x1": START + exit_ * HOUR, "x1_5": START + exit_ * HOUR},
        "reason": "TIME",
        "both_touched": False,
        "liquidated": {"x1": False, "x1_5": False},
        "mark_gaps": 0,
    }


def test_the_book_puts_one_tenth_of_equity_on_a_trade() -> None:
    trades = [
        a_trade(0, 2, "0.10"),  # 100 USDT notional: +10
        a_trade(1, 3, "0.10", "ETHUSDT"),  # entered before the first closed: +10
        a_trade(4, 5, "-0.50"),  # equity is 1,020 by then: 102 notional, -51
    ]
    assert s23.run_book(trades, "x1") == [Decimal(10), Decimal(10), Decimal(-51)]
    figures, _ = s23.book_figures(trades)
    assert figures["net_usdt_x1"] == "-31.0000"
    assert figures["net_per_trade_usdt_x1"] == "-10.3333"
    # The order given does not matter: the book goes by entry time.
    assert s23.run_book(trades[::-1], "x1") == [Decimal(-51), Decimal(10), Decimal(10)]


def test_the_plain_mean_net_return_per_trade_is_beside_the_books_figure() -> None:
    # SYNTHETIC: +10% and -6% on the trades' own notional: the plain mean is +2%.
    # The book's net per trade differs, because the second notional is larger.
    trades = [a_trade(0, 1, "0.10"), a_trade(2, 3, "-0.06")]
    plain = s23.return_figures(trades)
    assert plain["plain_mean_net_return_percent_x1"] == "2.0000"
    assert plain["plain_mean_net_return_percent_x1_5"] == "2.0000"
    assert plain["mean_net_bps_x1"] == "200.00"  # the same figure in bps
    book, _ = s23.book_figures(trades)
    assert book["net_per_trade_usdt_x1"] == "1.9700"  # (10 - 6.06) / 2
    assert s23.return_figures([])["plain_mean_net_return_percent_x1"] is None
    # It does not enter the gate: a positive plain mean cannot pass a cell
    # whose book net per trade is not above zero.
    losing = {"x1": Decimal(0), "x1_5": Decimal(0)}
    assert s23.gate(100, losing, 0, 0, 7)[0] == s23.GATE_MISSED


def test_the_development_gate_at_its_boundaries() -> None:
    up = {"x1": Decimal("0.01"), "x1_5": Decimal("0.01")}
    assert s23.gate(100, up, 0, 0, 7) == (s23.GATE_PASSED, [])
    assert s23.gate(99, up, 0, 0, 7)[0] == s23.GATE_MISSED
    assert s23.gate(99, up, 0, 0, 7)[1] == ["99 trades, 100 needed"]
    # Net per trade must be above zero, at 1x and at 1.5x: zero misses.
    zero = {"x1": Decimal(0), "x1_5": Decimal("0.01")}
    assert s23.gate(100, zero, 0, 0, 7)[0] == s23.GATE_MISSED
    stressed = {"x1": Decimal("0.01"), "x1_5": Decimal(0)}
    assert s23.gate(100, stressed, 0, 0, 7)[0] == s23.GATE_MISSED
    below = {"x1": Decimal("0.01"), "x1_5": Decimal("-0.0001")}
    assert s23.gate(500, below, 0, 0, 7)[0] == s23.GATE_MISSED
    assert s23.gate(0, {"x1": None, "x1_5": None}, 0, 0, 7)[0] == s23.GATE_MISSED
    # UNAVAILABLE comes first: a mark gap while held, or thin bars for most coins.
    assert s23.gate(500, up, 1, 0, 7)[0] == s23.UNAVAILABLE
    assert s23.gate(500, up, 0, 4, 7)[0] == s23.UNAVAILABLE  # more than half
    assert s23.gate(500, up, 0, 3, 7)[0] == s23.GATE_PASSED


# ---- the predictive part --------------------------------------------------------------


def sums_of(rows: list[tuple[int, int, int]]) -> list[int]:
    total = [0] * s23.WIDTH
    for x1, x2, y in rows:
        total = [a + b for a, b in zip(total, s23.point_sums(x1, x2, y), strict=True)]
    return total


def test_the_regression_recovers_known_coefficients_with_a_coin_intercept() -> None:
    # SYNTHETIC: y = intercept + 3 x1 + 2 x2 exactly, another intercept per coin.
    points = [(x1, x2) for x1 in range(-3, 4) for x2 in (-2, 0, 1, 5)]
    first = sums_of([(x1, x2, 10 + 3 * x1 + 2 * x2) for x1, x2 in points])
    second = sums_of([(x1, x2 + 1, -7 + 3 * x1 + 2 * (x2 + 1)) for x1, x2 in points])
    assert s23.fit([first, second]) == (Decimal(3), Decimal(2), Decimal(1))
    assert s23.fit([first, [0] * s23.WIDTH]) == (Decimal(3), Decimal(2), Decimal(1))
    flat_scores = sums_of([(x1, 4, x1) for x1 in range(5)])  # the score never moves
    assert s23.fit([flat_scores]) is None


def test_the_bootstrap_resamples_whole_days_and_is_deterministic() -> None:
    # SYNTHETIC days whose score coefficient is 2 on even days and 4 on odd ones.
    days = []
    for number in range(12):
        slope = 2 if number % 2 == 0 else 4
        rows = [(x1, x2, slope * x2 + x1) for x1 in (-1, 0, 1) for x2 in (-2, -1, 1, 2)]
        days.append(sums_of(rows))
    draws = s23.bootstrap_bs(days, mean_block=3, resamples=200, seed=20261218)
    assert draws == sorted(draws) and len(draws) == 200
    assert Decimal(2) <= draws[0] and draws[-1] <= Decimal(4)
    assert draws[0] < draws[-1]
    assert draws == s23.bootstrap_bs(days, mean_block=3, resamples=200, seed=20261218)
    assert draws != s23.bootstrap_bs(days, mean_block=3, resamples=200, seed=1)


def test_the_days_of_the_pooled_sample_are_cryptos_then_golds() -> None:
    slots = s23.day_slots()
    assert len(slots) == 365 + 122
    assert slots[0] == ("2024-07-01", s1.COINS[:6]) and slots[364][0] == "2025-06-30"
    assert slots[365] == ("2026-04-01", ("XAUUSDT",))


# ---- the freeze, and step 3 on SYNTHETIC days -----------------------------------------


def minute_prices(day_number: int) -> list[str]:
    """SYNTHETIC 1m klines: a wave of 4 around 100 every 2 hours, each minute
    running from one value to the next, so stops (1.6 away) and targets (3.2
    away) are both reached inside minutes."""

    def at(minute: int) -> int:
        step = (day_number * 1440 + minute) % 120
        wave = step if step <= 60 else 120 - step  # 0 .. 60 .. 0
        return int((Decimal(98) + Decimal(wave) / 15) * UNIT)

    out = []
    for minute in range(1440):
        opened, close = at(minute), at(minute + 1)
        out.append(f"{opened} {max(opened, close)} {min(opened, close)} {close}")
    return out


class World:
    root: Path
    freeze: dict[str, Any]
    digest: str
    step1: dict[str, Any]


@pytest.fixture(scope="module")
def world(tmp_path_factory: Any) -> Iterator[World]:
    """One SYNTHETIC study: every coin's 90 reduced days (the step 1 tests'),
    a step 0 and a step 1 report made from them, 80 days of prices, the freeze
    and every coin's step 3. BTC and ETH pass the cost rule; the others do not."""
    patch = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("study")
    found = {"calibration": t1.CAL, "development": t1.DEV, "sealed": t1.SEALED}
    patch.setattr(rules, "windows", lambda source, coin: found)
    for coin in s1.COINS:
        for number, day in enumerate(s1.step1_days(coin)):
            t1.stored_day(root, coin, day, number)
            # Closes of 99.8 to 100.0 inside the same range: bar returns that
            # move, the same ATR (0.8), and R still 1.6% of the close or a
            # little more.
            path = jobs.result_path(root, s1.SOURCE, coin, day)
            stored = json.loads(path.read_text("utf-8"))
            for index, part in enumerate(stored["bins"]):
                part["ohlc"][3] = 100 * UNIT - ((index * 5 + number) % 3) * UNIT // 10
            sources.write_json(path, stored)
    t1.step0_report(root, patch, {})
    step1, _, digest = s1.write_report(root, COMMIT)
    patch.setattr(s23, "STEP1_REPORT_SHA256", digest)
    patch.setattr(s23, "TRADING_CELLS", tuple(step1["trading_cells"]))
    patch.setattr(s23, "K", step1["k"])
    for coin in s1.COINS:
        for number, day in enumerate(s23.development_days(coin)):
            start = jobs.day_start_ms(day)
            sources.write_json(
                jobs.result_path(root, s23.PRICES, coin, day),
                {
                    "missing": [],
                    "minutes": minute_prices(number),
                    "marks": {str(h): list(flat()) for h in range(24)},
                    "open_interest": {
                        str(start + m * 15 * MINUTE): (1000 + m) * UNIT
                        for m in range(97)
                    },
                },
            )
    made = World()
    made.root, made.step1 = root, step1
    path, made.digest = s23.write_freeze(root, COMMIT)
    made.freeze = s23.load_freeze(root, made.digest, COMMIT)
    for coin in s1.COINS:
        funding = [
            (jobs.day_start_ms(d) + 8 * HOUR, Decimal("0.0001")) for d in t1.DEV[:1]
        ]
        result = s23.develop_coin(root, coin, made.freeze, made.digest, funding, COMMIT)
        sources.write_json(s23.coin_path(root, coin), result)
    yield made
    patch.undo()


def test_the_freeze_record(world: World) -> None:
    record = world.freeze
    assert record["study"] == rules.STUDY_ID and record["source"] == "A only"
    assert record["approved_text_sha256"] == rules.PREREG_SHA256
    assert record["code_commit"] == COMMIT
    assert record["usable_coins"] == list(s1.COINS)
    assert record["predictive_only"] == ["A3 1d"]
    assert s23.INFORMATION_HEADING in record["a3_1d_information"]
    assert record["coverage_section"] == list(s23.COVERAGE)
    assert record["bootstrap"] == {"seed": 20261218, "resamples": 122_000}
    assert record["sealed_window"] == "not read; refused by the code"
    # The 2.5% maintenance margin is marked as an assumption.
    assert record["maintenance_margin"]["rate"] == "0.025"
    assert record["maintenance_margin"]["status"] == (
        "assumption (text gives no rate; cautious vs Binance's lower"
        " small-position rate)"
    )
    # The end-of-window rule is recorded for the sealed window too.
    assert any(
        "END_OF_WINDOW" in line and "end of the sealed window" in line
        for line in record["readings"]
    )
    assert record["outcome_computed"] is False
    assert record["calibration_table_sha256"] == s23.table_sha256(
        s23.calibration_table(world.step1)
    )
    scale = record["return_scales"][COIN]["15m"]
    assert set(scale) == {"n", "mean", "sd"} and Decimal(scale["sd"]) > 0
    # The same inputs give the same record and sha256.
    assert s23.write_freeze(world.root, COMMIT)[1] == world.digest
    text = (world.root / "report" / f"freeze-{world.digest[:16]}.json").read_text()
    assert str(world.root) not in text


def test_the_freeze_refuses_a_modified_tree_and_another_text(
    world: World, monkeypatch: Any, capsys: Any
) -> None:
    from trading_platform_api.research import __main__ as cli

    argv = ["orderflow-step23", "--stage", "freeze", "--data", str(world.root)]

    def modified(git: Any) -> str:
        raise ProvenanceError("A tracked file is modified: x.py")

    monkeypatch.setattr(s23, "check", lambda: None)  # SYNTHETIC constants above
    monkeypatch.setattr(s23, "code_commit", modified)
    assert cli.main(argv) == 2
    assert "A tracked file is modified" in capsys.readouterr().err
    monkeypatch.undo()
    monkeypatch.setattr(s23, "code_commit", lambda git: COMMIT)
    monkeypatch.setattr(rules, "PREREG_SHA256", "0" * 64)  # a different text hash
    assert cli.main(argv) == 2
    assert "stopped (fail closed)" in capsys.readouterr().err


def test_the_freeze_needs_the_reviewed_step_1_report_and_its_reduced_days(
    world: World, monkeypatch: Any, tmp_path: Path
) -> None:
    monkeypatch.setattr(s23, "STEP1_REPORT_SHA256", "f" * 64)
    with pytest.raises(rules.Step0Error, match="STEP1_REPORT_MISSING"):
        s23.write_freeze(world.root, COMMIT)
    (world.root / "report" / f"step1-{'f' * 16}.json").write_text("{}")
    with pytest.raises(rules.Step0Error, match="STEP1_REPORT_CHANGED"):
        s23.write_freeze(world.root, COMMIT)
    (world.root / "report" / f"step1-{'f' * 16}.json").unlink()
    monkeypatch.undo()
    # Reduced days that are not the report's: the calibration table differs.
    table = s23.calibration_table(world.step1)
    changed = json.loads(json.dumps(table))
    changed[COIN]["1h"]["A1"]["mean"] = "0.123456789012"
    found = s23.coin_bars(world.root, COIN, {})
    s23.check_calibration(found, table)
    with pytest.raises(rules.Step0Error, match="CALIBRATION_DIFFERS: BTCUSDT 1h"):
        s23.check_calibration(found, changed)


def test_step_3_refuses_without_the_posted_freeze(
    world: World, monkeypatch: Any
) -> None:
    root = world.root
    with pytest.raises(rules.Step0Error, match="FREEZE_SHA256_NOT_GIVEN"):
        s23.load_freeze(root, None, COMMIT)
    with pytest.raises(rules.Step0Error, match="FREEZE_RECORD_MISSING"):
        s23.load_freeze(root, "a" * 64, COMMIT)
    with pytest.raises(rules.Step0Error, match="FREEZE_SHA256_DIFFERS"):
        s23.load_freeze(root, world.digest[:16] + "0" * 48, COMMIT)
    with pytest.raises(rules.Step0Error, match="FREEZE_SHA256_DIFFERS"):
        s23.load_freeze(root, world.digest[:16], COMMIT)  # not the whole sha256
    with pytest.raises(rules.Step0Error, match="CODE_CHANGED_SINCE_FREEZE"):
        s23.load_freeze(root, world.digest, "b" * 40)
    assert s23.load_freeze(root, world.digest, COMMIT) == world.freeze
    monkeypatch.setattr(rules, "PREREG_SHA256", "0" * 64)
    with pytest.raises(rules.Step0Error, match="TEXT_CHANGED_SINCE_FREEZE"):
        s23.load_freeze(root, world.digest, COMMIT)
    monkeypatch.undo()
    monkeypatch.setattr(s23, "STEP23_SHA256", "0" * 64)
    with pytest.raises(rules.Step0Error, match="RULES_CHANGED_SINCE_FREEZE"):
        s23.load_freeze(root, world.digest, COMMIT)


def test_the_commands_of_step_3_refuse_without_the_freeze_sha256(
    world: World, monkeypatch: Any, capsys: Any
) -> None:
    from trading_platform_api.research import __main__ as cli

    monkeypatch.setattr(s23, "check", lambda: None)
    monkeypatch.setattr(s23, "code_commit", lambda git: COMMIT)
    fake = s0.Fake()
    monkeypatch.setattr(s23, "Http", lambda: s0.context(fake, Path(".")).http)
    base = ["orderflow-step23", "--data", str(world.root)]
    for stage in (["--stage", "development", "--worker", "1"], ["--stage", "report"]):
        assert cli.main([*base, *stage]) == 2
        assert "FREEZE_SHA256_NOT_GIVEN" in capsys.readouterr().err
        assert cli.main([*base, *stage, "--freeze-sha256", "c" * 64]) == 2
        assert "FREEZE_RECORD_MISSING" in capsys.readouterr().err
    assert fake.requests == []


def test_a_worker_runs_its_coin_pair_and_writes_each_coins_tables(
    world: World, monkeypatch: Any, capsys: Any
) -> None:
    from trading_platform_api.research import __main__ as cli

    monkeypatch.setattr(s23, "check", lambda: None)
    monkeypatch.setattr(s23, "code_commit", lambda git: COMMIT)
    fake = s0.Fake()
    monkeypatch.setattr(s23, "Http", lambda: s0.context(fake, Path(".")).http)
    monkeypatch.setattr(jobs, "check_space", lambda root, floor: None)
    # SYNTHETIC: the prices are already stored; no funding file is fetched.
    monkeypatch.setattr(s23, "fetch_funding", lambda context, coin: [])
    before = s23.coin_path(world.root, "ETHUSDT").read_bytes()
    argv = ["orderflow-step23", "--stage", "development", "--data", str(world.root)]
    argv += ["--freeze-sha256", world.digest, "--worker", "1"]
    assert cli.main(argv) == 0
    out = capsys.readouterr().out
    assert "BTCUSDT: prices for 80 of 80 days" in out
    assert "ETHUSDT: wrote report/step3-ETHUSDT.md" in out
    assert fake.requests == []  # every day was there already: nothing is read again
    table = (world.root / "report" / "step3-BTCUSDT.md").read_text("utf-8")
    assert "One coin's tables are not a verdict" in table
    assert str(world.root) not in table
    # Without funding the trades differ from the fixture's; put it back.
    s23.coin_path(world.root, "ETHUSDT").write_bytes(before)
    funding = [(jobs.day_start_ms(t1.DEV[0]) + 8 * HOUR, Decimal("0.0001"))]
    result = s23.develop_coin(
        world.root, COIN, world.freeze, world.digest, funding, COMMIT
    )
    sources.write_json(s23.coin_path(world.root, COIN), result)
    # A coin that is not in the study is refused.
    assert cli.main([*argv[:-2], "--coins", "ADAUSDT"]) == 2
    assert "NOT_A_STUDY_COIN" in capsys.readouterr().err


def gate_text(text: str) -> str:
    return text[text.index("Development gate") : text.index("Every figure")]


def cell_of(world: World, coin: str, cell: str) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(s23.coin_path(world.root, coin).read_text())
    return found["cells"][cell]


def test_a_coins_signals_and_skip_decision_are_the_step_1_reports(world: World) -> None:
    for coin in ("BTCUSDT", "SOLUSDT"):
        for cell in s1.CELLS:
            counts = cell_of(world, coin, cell)["counts"]
            frozen = world.step1["by_coin"][coin]["cells"][cell]
            for side in s23.SIDES:
                c = counts[side]
                assert c["signals"] == frozen[side]["signals"]
                assert c["pass_cost"] == frozen[side]["pass_cost"]
                # Every signal ends in exactly one place.
                assert c["signals"] == c["no_atr"] + c["below_cost"] + c["pass_cost"]
                assert c["pass_cost"] == (
                    c["trades"]
                    + c["position_open"]
                    + c["both_sides"]
                    + c["no_entry_price"]
                    + c["after_window"]
                )
    # R = 2 x ATR14 / close is 1.6% on every SYNTHETIC bar: exactly the minimum
    # for BTC and ETH (traded), under the 2.0% of the others (skipped, counted).
    assert cell_of(world, "BTCUSDT", "A1 15m")["counts"]["long"]["trades"] > 0
    assert cell_of(world, "ETHUSDT", "A1 15m")["counts"]["long"]["below_cost"] == 0
    skipped = cell_of(world, "SOLUSDT", "A1 15m")
    assert skipped["trades"] == [] and skipped["counts"]["long"]["pass_cost"] == 0
    assert (
        skipped["counts"]["long"]["below_cost"] == skipped["counts"]["long"]["signals"]
    )
    assert cell_of(world, "XAUUSDT", "A2 1h")["trades"] == []


def test_a_coins_trades_follow_section_8(world: World) -> None:
    trades = cell_of(world, "BTCUSDT", "A1 15m")["trades"]
    reasons = {t["reason"] for t in trades}
    assert {"STOP", "TARGET"} <= reasons and reasons <= {
        "STOP",
        "STOP_GAP",
        "TARGET",
        "TIME",
        "END_OF_WINDOW",
    }
    last_exit = 0
    for trade in trades:
        entry, stop, target = (Decimal(trade[k]) for k in ("entry", "stop", "target"))
        sign = 1 if trade["side"] == "long" else -1
        # Stop 2 x ATR14 from the entry (ATR is 0.8 here); target 2R.
        assert (entry - stop) * sign == Decimal("1.6") * UNIT
        assert (target - entry) * sign == Decimal("3.2") * UNIT
        # The entry is at a bar's open, the bar after the signal.
        assert (trade["entry_time"] - START) % (15 * MINUTE) == 0
        # At most 8 bars held, and one position at a time.
        assert trade["exit_time"] - trade["entry_time"] <= 8 * 15 * MINUTE
        assert trade["entry_time"] >= last_exit
        last_exit = trade["exit_time"]
        # The 1.5x run costs more than the 1x run, on the same path.
        assert Decimal(trade["net"]["x1_5"]) < Decimal(trade["net"]["x1"])
    day_trades = cell_of(world, "BTCUSDT", "A1 1d")["trades"]
    for trade in day_trades:
        assert trade["exit_time"] - trade["entry_time"] <= 8 * 1440 * MINUTE
    # A daily signal on the window's last day has no bar to enter in.
    counts = cell_of(world, "BTCUSDT", "A1 1d")["counts"]
    assert sum(counts[s]["after_window"] for s in s23.SIDES) <= 1
    assert all(
        t["exit_time"] <= jobs.day_start_ms(t1.DEV[1]) + 24 * HOUR for t in day_trades
    )


def test_step_3_refuses_counts_that_are_not_the_frozen_ones(world: World) -> None:
    counts = cell_of(world, COIN, "A1 15m")["counts"]
    s23.check_counts(COIN, "A1 15m", counts, world.step1)
    counts["short"]["pass_cost"] += 1
    with pytest.raises(rules.Step0Error, match="COUNTS_DIFFER: BTCUSDT A1 15m short"):
        s23.check_counts(COIN, "A1 15m", counts, world.step1)


def test_the_pooled_report(world: World) -> None:
    report = s23.build_report(
        world.root, world.freeze, world.digest, COMMIT, resamples=40
    )
    text = s23.to_markdown(report, "0" * 64)
    # The coverage section opens the report, before any figure.
    lines = text.splitlines()
    assert lines[2] == "## Coverage: what this study tested and what it could not"
    assert lines[4:8] == [f"- {line}" for line in s23.COVERAGE]
    assert text.index("Coverage:") < text.index("Development gate")
    assert "absorption at a price, icebergs and spoofing" in text
    # A gate line for every trading cell, and none for A3 1d.
    assert list(report["gate"]) == list(s23.TRADING_CELLS)
    assert "A3 1d" not in report["gate"] and "A3 1d" not in report["trading_cells"]
    for cell, found in report["gate"].items():
        pooled = report["trading_cells"][cell]["pooled"]
        assert found["trades"] == pooled["trades"]
        assert found["result"] in (s23.GATE_PASSED, s23.GATE_MISSED)
        by_coin = report["trading_cells"][cell]["by_coin"]
        assert set(by_coin) <= {"BTCUSDT", "ETHUSDT"}  # the others never trade
        assert sum(e["trades"] for e in by_coin.values()) == pooled["trades"]
        for key in ("by_side", "by_month"):
            groups = report["trading_cells"][cell][key]
            assert sum(e["trades"] for e in groups.values()) == pooled["trades"]
        # The plain mean net return (%) stands beside the book's net per trade,
        # for the cell and each of its groups; the gate result ignores it.
        for run in ("x1", "x1_5"):
            key = f"plain_mean_net_return_percent_{run}"
            assert found[key] == pooled[key]
            assert all(key in e for e in by_coin.values())
    column = "Plain mean net return per trade (%) 1x"
    # Once in the gate table, once for each trading cell, once for A3 1d.
    assert column in gate_text(text)
    assert text.count(column) == len(s23.TRADING_CELLS) + 2
    information = text[text.index(f"## {s23.INFORMATION_HEADING}") :]
    assert column in information
    assert s23.INFORMATION_CELL in report["a3_1d_information"]["cell"]
    info_pooled = report["a3_1d_information"]["figures"]["pooled"]
    assert "plain_mean_net_return_percent_x1_5" in info_pooled
    months = report["trading_cells"]["A1 15m"]["by_month"]
    assert list(months) == ["2025-07", "2025-08", "2025-09"]
    # A3 1d: its own table under the exact heading, in no pooled figure.
    info = report["a3_1d_information"]
    assert info["cell"] == "A3 1d" and info["heading"] == s23.INFORMATION_HEADING
    heading = (
        "## information only \u2014 no verdict, not counted in k, cannot be promoted"
    )
    assert text.count(heading) == 1
    assert text.index(heading) > text.index("Predictive part")
    gate_table = text[text.index("Development gate") : text.index("Every figure")]
    assert "A3 1d" not in gate_table
    # The predictive part covers all 12 cells; the open interest too.
    assert list(report["predictive"]) == list(s1.CELLS)
    first = report["predictive"]["A1 15m"]
    assert first["bars"] > 0 and first["bootstrap"]["resamples"] == 40
    assert first["bootstrap"]["bound_index_0_based"] == 2  # int(0.05 x 40)
    assert first["bootstrap"]["mean_block_days"] == 3
    assert report["predictive"]["A1 1d"]["bootstrap"]["mean_block_days"] == 10
    # SYNTHETIC: the A2 daily score never moves, so nothing can be fitted; the
    # cell is reported without a coefficient.
    assert report["predictive"]["A2 1d"]["bS_zScore"] is None
    interest = report["open_interest_at_signals"]["A1 15m"]["long"]
    assert interest["signals_with_open_interest"] > 0
    # Provenance, and nothing of the machine.
    assert report["provenance"]["freeze_sha256"] == world.digest
    assert report["provenance"]["code_commit"] == COMMIT
    assert str(world.root) not in text + json.dumps(report)
    assert "no sealed-window day was read" in text
    # The same inputs give the same report.
    again = s23.build_report(
        world.root, world.freeze, world.digest, COMMIT, resamples=40
    )
    assert again == report
    coin_text = s23.coin_markdown(
        json.loads(s23.coin_path(world.root, COIN).read_text())
    )
    assert "One coin's tables are not a verdict" in coin_text
    assert coin_text.splitlines()[2].startswith("## Coverage")


def test_no_pooled_figure_before_all_seven_coins_are_in(world: World) -> None:
    path = s23.coin_path(world.root, "XAUUSDT")
    kept = path.read_bytes()
    path.unlink()
    try:
        with pytest.raises(rules.Step0Error, match="INCOMPLETE: XAUUSDT not in yet"):
            s23.build_report(
                world.root, world.freeze, world.digest, COMMIT, resamples=5
            )
        other = json.loads(kept)
        other["freeze_sha256"] = "d" * 64
        sources.write_json(path, other)
        with pytest.raises(rules.Step0Error, match="OTHER_FREEZE: XAUUSDT"):
            s23.build_report(
                world.root, world.freeze, world.digest, COMMIT, resamples=5
            )
    finally:
        path.write_bytes(kept)


def test_prices_must_cover_the_whole_window(world: World) -> None:
    path = jobs.result_path(world.root, s23.PRICES, "DOGEUSDT", t1.DEV[1])
    kept = path.read_bytes()
    path.unlink()
    try:
        with pytest.raises(rules.Step0Error, match="INCOMPLETE: DOGEUSDT has 1"):
            s23.load_market(world.root, "DOGEUSDT", [])
    finally:
        path.write_bytes(kept)
