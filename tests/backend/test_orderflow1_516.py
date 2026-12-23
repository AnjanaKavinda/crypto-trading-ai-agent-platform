"""futures-orderflow-full-v1 step 1: reduce and counts (#516).

Every file, snapshot, trade, kline, reduced day and step 0 report here is
SYNTHETIC, and every HTTP call is mocked: nothing reaches Binance and no
figure is real. The file builders come from the step 0 tests.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
import test_orderflow0_516 as s0
from trading_platform_api.research import indicators
from trading_platform_api.research import orderflow0_jobs as jobs
from trading_platform_api.research import orderflow0_rules as rules
from trading_platform_api.research import orderflow0_sources as sources
from trading_platform_api.research import orderflow1 as s1
from trading_platform_api.research.candles import Candle

COIN, DAY, COMMIT = s0.COIN, s0.DAY, s0.COMMIT
UNIT = 10**8  # prices and sizes are integers of 1e-8
CAL = (date(2025, 7, 1), date(2025, 7, 10))  # SYNTHETIC windows: 10 and 80 days
DEV = (date(2025, 7, 11), date(2025, 9, 28))
SEALED = (date(2025, 9, 29), date(2025, 10, 31))


@pytest.fixture
def windows(monkeypatch: Any) -> None:
    """Short SYNTHETIC windows for every coin; DAY is a calibration day."""
    found = {"calibration": CAL, "development": DEV, "sealed": SEALED}
    monkeypatch.setattr(rules, "windows", lambda source, coin: found)


def reduce(fake: s0.Fake, root: Path, day: date = DAY) -> dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    list(jobs.run_days(s0.context(fake, root), s1.SOURCE, COIN, [day]))
    path = jobs.result_path(root, s1.SOURCE, COIN, day)
    return json.loads(path.read_text("utf-8"))


def side_price(second: int, band: float) -> str:
    return "100.4" if band < 0 else "100.6"  # inside every band of the kline


def full_depth(fake: s0.Fake, stamps: list[int] | None = None) -> None:
    """A SYNTHETIC bookDepth day: a snapshot every 30 seconds."""
    text = s0.depth_csv(stamps or list(range(0, 86_400, 30)), price=side_price)
    fake.files[sources.archive_name("bookDepth", COIN, DAY)] = s0.zipped(text)


# ---- the rules are pinned -------------------------------------------------------------


def test_the_numbers_are_the_approved_ones_and_a_change_fails_closed(
    monkeypatch: Any,
) -> None:
    s1.check()
    assert s1.COINS == (
        "BTCUSDT",
        "ETHUSDT",
        "SOLUSDT",
        "BNBUSDT",
        "XRPUSDT",
        "DOGEUSDT",
        "XAUUSDT",
    )
    assert len(s1.CELLS) == 12 and s1.CELLS[0] == "A1 15m" and s1.CELLS[-1] == "A3 1d"
    assert s1.PERCENTILES == (10, 20, 80, 90)
    assert sorted(c for pair in s1.WORKERS for c in pair) == sorted(s1.COINS)
    apart = [pair for pair in s1.WORKERS if "BTCUSDT" in pair or "ETHUSDT" in pair]
    assert len(apart) == 2  # BTC and ETH on separate workers
    monkeypatch.setitem(s1.STEP1_CONSTANTS, "cell_signals_min", "100")
    with pytest.raises(rules.Step0Error, match="STEP1_RULES_CHANGED"):
        s1.check()


def test_step_1_computes_no_outcome() -> None:
    source = Path(s1.__file__ or "").read_text("utf-8").lower()
    for name in (
        "def pnl",
        "equity_curve",
        "sharpe",
        "bootstrap(",
        "/fapi/",
        "funding",
    ):
        assert name not in source, name
    assert "next_bar" not in source and "forward_return" not in source


# ---- days: calibration and development only -------------------------------------------


def test_the_real_windows_hold_no_sealed_day() -> None:
    crypto = s1.step1_days("BTCUSDT")
    assert (crypto[0], crypto[-1]) == (date(2024, 4, 1), date(2025, 6, 30))
    assert len(crypto) == 91 + 365
    gold = s1.step1_days("XAUUSDT")
    assert (gold[0], gold[-1]) == (date(2026, 1, 5), date(2026, 7, 31))
    assert len(gold) == 86 + 122
    for coin in s1.COINS:
        first, last = rules.windows("A", coin)["sealed"]
        assert not [d for d in s1.step1_days(coin) if first <= d <= last]


def test_a_sealed_day_or_a_dropped_coin_is_refused_before_any_request(
    tmp_path: Path,
) -> None:
    fake = s0.Fake()
    for coin, day in (
        ("BTCUSDT", date(2025, 7, 1)),  # the first sealed day
        ("BTCUSDT", date(2024, 3, 31)),  # before calibration
        ("XAUUSDT", date(2026, 8, 1)),
    ):
        with pytest.raises(rules.Step0Error, match="SEALED_OR_OUTSIDE"):
            list(jobs.run_days(s0.context(fake, tmp_path), s1.SOURCE, coin, [day]))
    with pytest.raises(rules.Step0Error, match="NOT_A_STEP1_COIN"):
        s1.refuse_other_days("ADAUSDT", date(2024, 4, 1))
    assert fake.requests == []
    assert not list(tmp_path.rglob("*.json"))


# ---- reduce ---------------------------------------------------------------------------


def test_one_day_is_checked_reduced_and_its_raw_files_deleted(
    windows: None, tmp_path: Path
) -> None:
    fake = s0.Fake()
    full_depth(fake)
    result = reduce(fake, tmp_path)
    assert result["valid"] and result["reasons"] == []
    assert result["day_totals"]["passes"] and not result["excluded_by_rule"]
    assert result["depth"] == {"snapshots": 2880, "sane": 2880, "outside_day": 0}
    assert len(result["bins"]) == 96
    first = result["bins"][0]
    assert (first["n"], first["bad_size"], first["bad_price"]) == (30, 0, 0)
    assert first["first"] == first["last"] == [10 * UNIT, 10 * UNIT]
    assert (first["bid"], first["ask"]) == (300 * UNIT, 300 * UNIT)
    assert (first["buy"], first["sell"]) == (30 * UNIT, 15 * UNIT)
    assert first["ohlc"] == [100 * UNIT, 101 * UNIT, 100 * UNIT, 100 * UNIT, 15]
    assert not s0.raw_left(tmp_path)  # no raw file stays behind
    lines = s0.manifest(tmp_path)
    assert {line["job"] for line in lines} == {"S1"}
    assert [line["type"] for line in lines] == ["bookDepth", "aggTrades", "klines"]
    # The scores of a bar, from the reduced day alone.
    bars = s1.build_bars([DAY], {DAY: result}, {}, 1)
    assert len(bars) == 96 and all(bar.valid for bar in bars)
    bar = bars[0]
    assert bar.a1 is not None and bar.a2 is not None and bar.tfi is not None
    # A1: (Bid1 - Ask1) / (Bid1 + Ask1) in quote value = (1004 - 1006) / 2010.
    assert round(bar.a1, 20) == round(Decimal(-2) / Decimal(2010), 20)
    # A2: ((0 + sell 15) - (0 + buy 30)) / (average Bid1 10 + average Ask1 10).
    assert bar.a2 == Decimal("-0.75")
    assert round(bar.tfi, 20) == round(Decimal(1) / Decimal(3), 20)  # (30 - 15) / 45
    day_bar = s1.build_bars([DAY], {DAY: result}, {}, 96)[0]
    assert day_bar.valid and day_bar.a2 == Decimal("-72")  # (1440 - 2880) / 20
    assert day_bar.ohlc == (100 * UNIT, 101 * UNIT, 100 * UNIT, 100 * UNIT)


def test_the_per_snapshot_checks_are_step_0s(windows: None, tmp_path: Path) -> None:
    def sizes(second: int, band: int) -> Any:
        if second == 90 and band == 2:
            return 5  # 2% holds less than 1%: not cumulative
        return 10 * band

    def price(second: int, band: float) -> str:
        return "150" if second == 930 else side_price(second, band)  # far outside

    fake = s0.Fake()
    text = s0.depth_csv(list(range(0, 86_400, 30)), sizes=sizes, price=price)
    fake.files[sources.archive_name("bookDepth", COIN, DAY)] = s0.zipped(text)
    result = reduce(fake, tmp_path)
    assert result["valid"]  # 2,879 of 2,880 snapshots pass each check: above 99.5%
    assert (
        result["depth"]["sane"]
        == 2879
        == sum(b["n"] - b["bad_size"] for b in result["bins"])
    )
    assert (
        result["implied_price"]["passed"]
        == 2879
        == sum(b["n"] - b["bad_price"] for b in result["bins"])
    )
    assert (result["bins"][0]["bad_size"], result["bins"][1]["bad_price"]) == (1, 1)
    bars = s1.build_bars([DAY], {DAY: result}, {}, 1)
    assert [bar.why for bar in bars[:3]] == [s1.BAD_SIZE, s1.BAD_PRICE, None]
    hour = s1.build_bars([DAY], {DAY: result}, {}, 4)
    assert hour[0].why == s1.BAD_SIZE and hour[1].valid  # one snapshot costs the bar


def test_day_totals_at_their_boundary_make_the_day_invalid(
    windows: None, tmp_path: Path
) -> None:
    # SYNTHETIC: each skipped minute buys 0.1 less. Taker-buy volume is 2,880, so
    # 0.1% is 2.88: 28 short minutes stay inside, 29 fall outside.
    name = sources.archive_name("aggTrades", COIN, DAY)
    inside = s0.Fake()
    inside.files[name] = s0.zipped(s0.agg_csv(skip=tuple(range(28))))
    result = reduce(inside, tmp_path / "inside")
    assert result["valid"] and result["day_totals"]["passes"]
    outside = s0.Fake()
    outside.files[name] = s0.zipped(s0.agg_csv(skip=tuple(range(29))))
    result = reduce(outside, tmp_path / "outside")
    assert not result["valid"] and result["reasons"] == [rules.DAY_TOTALS_DAY]
    assert not result["day_totals"]["passes"]


def test_a_missing_file_makes_the_day_invalid_and_is_said(
    windows: None, tmp_path: Path
) -> None:
    fake = s0.Fake()
    fake.files[sources.archive_name("bookDepth", COIN, DAY)] = 404
    result = reduce(fake, tmp_path)
    assert not result["valid"] and result["reasons"] == ["NOT_AVAILABLE bookDepth"]
    assert result["depth"] is None and all(b["n"] == 0 for b in result["bins"])
    assert result["bins"][0]["ohlc"] is not None  # prices are still kept, for ATR


def kline_csv(start: int) -> str:
    """SYNTHETIC 1m klines for any day."""
    lines = ["open_time,open,high,low,close,volume,close_time,quote_volume,count,x,y,z"]
    for minute in range(1440):
        at = start + minute * 60_000
        lines.append(f"{at},100,101,100,100,3,{at + 59_999},300,2,2,200,0")
    return "\n".join(lines) + "\n"


def test_a_rule_excluded_day_reads_only_the_klines(
    monkeypatch: Any, tmp_path: Path
) -> None:
    day = date(2025, 5, 1)  # inside 2025-04-19 to 2025-05-19 (Clarification 1a)
    fake = s0.Fake()
    fake.files[sources.archive_name("klines", COIN, day)] = s0.zipped(
        kline_csv(jobs.day_start_ms(day))
    )
    result = reduce(fake, tmp_path, day)  # the real windows: a development day
    assert not result["valid"] and result["excluded_by_rule"]
    assert result["reasons"] == [rules.A_EXCLUDED_REASON]
    assert result["day_totals"] is None and result["depth"] is None
    asked = {str(request.url).rsplit("/", 1)[-1] for request in fake.requests}
    assert asked == {f"{COIN}-1m-{day}.zip", f"{COIN}-1m-{day}.zip.CHECKSUM"}
    assert result["bins"][95]["ohlc"][4] == 15


# ---- bars -----------------------------------------------------------------------------


def a_bin(
    snapshots: int = 30,
    ratio: str = "0",
    first: tuple[int, int] = (10, 10),
    last: tuple[int, int] = (10, 10),
    buy: int = 2,
    sell: int = 2,
    width: str = "0.4",
    **change: Any,
) -> dict[str, Any]:
    """One SYNTHETIC quarter-hour bin: ``snapshots`` clean snapshots whose A1
    term is ``ratio``; prices open and close at 100 and reach 100 +/- width."""
    high = int((Decimal(100) + Decimal(width)) * UNIT)
    low = int((Decimal(100) - Decimal(width)) * UNIT)
    made = {
        "n": snapshots,
        "bad_size": 0,
        "bad_price": 0,
        "a1": str(Decimal(ratio) * snapshots),
        "first": [first[0] * UNIT, first[1] * UNIT] if snapshots else None,
        "last": [last[0] * UNIT, last[1] * UNIT] if snapshots else None,
        "bid": 10 * UNIT * snapshots,
        "ask": 10 * UNIT * snapshots,
        "buy": buy * UNIT,
        "sell": sell * UNIT,
        "ohlc": [100 * UNIT, high, low, 100 * UNIT, 15],
    }
    return made | change


def test_a_bar_needs_80_percent_of_its_snapshots() -> None:
    assert s1.expected_snapshots(1) == 30 and s1.expected_snapshots(96) == 2880
    assert s1.make_bar(DAY, 0, [a_bin(24)], True).valid  # exactly 80%
    assert s1.make_bar(DAY, 0, [a_bin(23)], True).why == s1.TOO_FEW
    hour = [a_bin(30), a_bin(30), a_bin(30), a_bin(6)]  # 96 of 120
    assert s1.make_bar(DAY, 0, hour, True).valid
    hour[3] = a_bin(5)  # 95 of 120
    assert s1.make_bar(DAY, 0, hour, True).why == s1.TOO_FEW
    empty = [a_bin(30), a_bin(0), a_bin(30), a_bin(30), *[a_bin(30)] * 12]
    assert s1.make_bar(DAY, 0, empty, True).valid  # 450 of 480, one empty quarter


def test_why_a_bar_is_not_valid_and_what_it_keeps() -> None:
    assert s1.make_bar(DAY, 0, [a_bin()], False).why == s1.DAY_INVALID
    assert s1.make_bar(DAY, 0, [a_bin(bad_size=1)], True).why == s1.BAD_SIZE
    assert s1.make_bar(DAY, 0, [a_bin(bad_price=1)], True).why == s1.BAD_PRICE
    invalid = s1.make_bar(DAY, 0, [a_bin()], False)
    assert invalid.a1 is None and invalid.ohlc is not None  # prices stay, for ATR
    short = a_bin(ohlc=[100 * UNIT, 101 * UNIT, 99 * UNIT, 100 * UNIT, 14])
    assert s1.make_bar(DAY, 0, [short], True).ohlc is None  # a minute is missing
    assert s1.make_bar(DAY, 0, [a_bin(ohlc=None)], True).ohlc is None


def test_the_scores_of_a_bar() -> None:
    # SYNTHETIC hour: A1 terms 0.1, 0.3 (30 snapshots each), then 0.2 on 20.
    parts = [
        a_bin(30, "0.1", first=(10, 10), last=(12, 10), buy=5, sell=1),
        a_bin(30, "0.3", first=(12, 10), last=(11, 9), buy=1, sell=1),
        a_bin(20, "0.2", first=(11, 9), last=(14, 8), buy=0, sell=2),
        a_bin(20, "0.2", first=(14, 8), last=(13, 12), buy=2, sell=0),
    ]
    bar = s1.make_bar(DAY, 0, parts, True)
    assert bar.valid
    assert bar.a1 == Decimal("0.2")  # (3 + 9 + 4 + 4) / 100 snapshots
    # NetAddBid = 13 - 10 + sells 4 = 7; NetAddAsk = 12 - 10 + buys 8 = 10;
    # average Bid1 + average Ask1 = 10 + 10.
    assert bar.a2 == Decimal("-0.15")
    assert bar.tfi is not None
    assert round(bar.tfi, 20) == round(Decimal(8 - 4) / Decimal(12), 20)
    quiet = s1.make_bar(DAY, 0, [a_bin(buy=0, sell=0)], True)
    assert quiet.valid and quiet.tfi is None  # no trade: no TFI, so no A3 signal


# ---- calibration and signals ----------------------------------------------------------


def test_nearest_rank_percentiles() -> None:
    ten = [Decimal(n) for n in range(1, 11)]
    assert [s1.nearest_rank(ten, p) for p in (10, 20, 80, 90, 100)] == [1, 2, 8, 9, 10]
    eleven = [Decimal(n) for n in range(1, 12)]
    # rank = ceil(p x 11 / 100): 1.1 -> 2, 2.2 -> 3, 8.8 -> 9, 9.9 -> 10
    assert [s1.nearest_rank(eleven, p) for p in (10, 20, 80, 90)] == [2, 3, 9, 10]
    assert s1.nearest_rank([Decimal(7)], 10) == 7


def test_calibration_figures() -> None:
    found = s1.calibrate([Decimal(n) for n in (2, 4, 4, 4, 5, 5, 7, 9)])
    assert found is not None
    assert found["n"] == 8 and found["mean"] == 5
    assert round(found["sd"] ** 2, 20) == round(Decimal(32) / Decimal(7), 20)  # n - 1
    assert found["percentiles"] == {10: 2, 20: 4, 80: 7, 90: 9}
    assert s1.calibrate([Decimal(1)]) is None and s1.calibrate([]) is None


def bar_with(a1: str | None, a2: str = "0", tfi: str | None = "0") -> s1.Bar:
    return s1.Bar(
        DAY,
        0,
        None,
        None if a1 is None else Decimal(a1),
        Decimal(a2),
        None if tfi is None else Decimal(tfi),
    )


def test_signals_at_their_percentiles() -> None:
    def cuts(p10: str, p20: str, p80: str, p90: str) -> dict[str, Any]:
        values = (Decimal(p10), Decimal(p20), Decimal(p80), Decimal(p90))
        return {"percentiles": dict(zip((10, 20, 80, 90), values, strict=True))}

    found = {
        "A1": cuts("-2", "-1", "1", "2"),
        "A2": cuts("-4", "-3", "3", "4"),
        "TFI": cuts("-0.5", "-0.4", "0.4", "0.5"),
    }
    assert s1.signal_sides("A1", bar_with("2"), found) == ["long"]  # at the 90th
    assert s1.signal_sides("A1", bar_with("1.99"), found) == []
    assert s1.signal_sides("A1", bar_with("-2"), found) == ["short"]  # at the 10th
    assert s1.signal_sides("A2", bar_with("9", a2="4"), found) == ["long"]
    assert s1.signal_sides("A2", bar_with("9", a2="3.9"), found) == []
    # A3: A1 and TFI both at or beyond their 80th / 20th.
    assert s1.signal_sides("A3", bar_with("1", tfi="0.4"), found) == ["long"]
    assert s1.signal_sides("A3", bar_with("1", tfi="0.39"), found) == []
    assert s1.signal_sides("A3", bar_with("0.9", tfi="0.9"), found) == []
    assert s1.signal_sides("A3", bar_with("-1", tfi="-0.4"), found) == ["short"]
    assert s1.signal_sides("A3", bar_with("1", tfi=None), found) == []  # no trade
    assert s1.signal_sides("A1", bar_with("2"), {"A1": None}) == []  # no calibration


# ---- the cost rule --------------------------------------------------------------------


def priced(rows: list[tuple[int, int, int, int] | None]) -> list[s1.Bar]:
    return [s1.Bar(DAY, i, None, ohlc=row) for i, row in enumerate(rows)]


def test_atr_is_wilders_as_in_the_repository_and_restarts_on_a_gap() -> None:
    # SYNTHETIC prices: 40 bars with a drifting, widening range.
    rows = [(100 + n, 103 + 2 * n, 98 + n, 101 + n) for n in range(40)]
    ours = s1.wilder_atr(priced(list(rows)))
    start = datetime(2025, 7, 1, tzinfo=UTC)
    candles = [
        Candle(start + timedelta(hours=n), *(Decimal(v) for v in row), Decimal(1))
        for n, row in enumerate(rows)
    ]
    theirs = indicators.atr_wilder(candles, 14)
    assert ours[:14] == [None] * 14 and ours[14] is not None
    assert ours == theirs
    gap: list[tuple[int, int, int, int] | None] = list(rows)
    gap[20] = None  # a bar with a 1m kline missing
    after = s1.wilder_atr(priced(gap))
    assert after[:20] == ours[:20] and after[20:35] == [None] * 15
    assert after[35] == indicators.atr_wilder(candles[21:], 14)[14]


def test_the_cost_rule_at_its_boundary() -> None:
    close = 100 * UNIT
    # R = 2 x ATR / close: 1.6% for BTC and ETH, 2.0% for the others.
    assert s1.passes_cost("BTCUSDT", Decimal("0.8") * UNIT, close) is True
    assert s1.passes_cost("ETHUSDT", Decimal("0.7999") * UNIT, close) is False
    assert s1.passes_cost("SOLUSDT", Decimal("0.8") * UNIT, close) is False
    assert s1.passes_cost("SOLUSDT", Decimal("1") * UNIT, close) is True
    assert s1.passes_cost("XAUUSDT", Decimal("0.9999") * UNIT, close) is False
    assert s1.passes_cost("BTCUSDT", None, close) is None  # no ATR yet: cannot pass


def test_a_trading_cell_needs_200_signals_on_60_dates_and_k_sets_the_level() -> None:
    assert s1.is_trading_cell(200, 60)
    assert not s1.is_trading_cell(199, 60)
    assert not s1.is_trading_cell(200, 59)
    assert s1.level_for(0) == Decimal("0.001")  # 5% / 50
    assert round(s1.level_for(12), 20) == round(Decimal("0.05") / 62, 20)


# ---- counts: the whole report on SYNTHETIC reduced days -------------------------------


def ratio_of(day_number: int, index: int) -> Fraction:
    """The SYNTHETIC A1 term of a quarter-hour: 21 values from -0.10 to 0.10."""
    return Fraction((index * 5 + day_number * 3) % 21 - 10, 100)


def stored_day(
    root: Path, coin: str, day: date, day_number: int, **change: Any
) -> None:
    """One SYNTHETIC reduced day, as ``reduce`` stores it."""
    bins = []
    for index in range(96):
        value = ratio_of(day_number, index)
        text = f"{value.numerator / value.denominator:.2f}"
        bins.append(a_bin(30, text, buy=2 + index % 3, sell=2))
    result = {
        "valid": True,
        "reasons": [],
        "excluded_by_rule": False,
        "backward_files": 0,
        "day_totals": {"passes": True},
        "bins": bins,
        "code_commit": COMMIT,
        "source": s1.SOURCE,
        "coin": coin,
        "day": day.isoformat(),
    }
    sources.write_json(jobs.result_path(root, s1.SOURCE, coin, day), result | change)


def step0_report(
    root: Path, monkeypatch: Any, invalid: dict[str, dict[str, str]], **change: Any
) -> None:
    """A SYNTHETIC reviewed step 0 report, pinned by its own sha256."""
    report = {
        "clarification_3": {"usable_coins_source_a": list(s1.COINS)},
        "sources": {
            "A": {c: {"invalid_days": invalid.get(c, {})} for c in rules.COINS}
        },
    } | change
    digest = sources.write_json(root / "report" / "step0.json", report)
    (root / "report" / "step0.json").replace(
        root / "report" / f"step0-{digest[:16]}.json"
    )
    monkeypatch.setattr(s1, "STEP0_REPORT_SHA256", digest)


@pytest.fixture
def reduced(windows: None, monkeypatch: Any, tmp_path: Path) -> Path:
    """Every coin's 90 SYNTHETIC days reduced; the range is 0.8 wide, so
    R = 2 x 0.8 / 100 = 1.6%: the cost check passes for BTC and ETH only."""
    for coin in s1.COINS:
        for number, day in enumerate(s1.step1_days(coin)):
            stored_day(tmp_path, coin, day, number)
    step0_report(tmp_path, monkeypatch, {})
    return tmp_path


def expected_a1_15m() -> tuple[int, int]:
    """Independent arithmetic: long and short A1 15m signals of one coin. Every
    day holds each of the 21 values, so every development day has a signal."""
    calibration = sorted(ratio_of(d, i) for d in range(10) for i in range(96))
    high = calibration[(90 * len(calibration) + 99) // 100 - 1]
    low = calibration[(10 * len(calibration) + 99) // 100 - 1]
    development = [ratio_of(d, i) for d in range(10, 90) for i in range(96)]
    return sum(v >= high for v in development), sum(v <= low for v in development)


def test_the_counts_report(reduced: Path) -> None:
    report, path, digest = s1.write_report(reduced, COMMIT)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    assert report["outcome_computed"] is False and report["coins"] == list(s1.COINS)
    long, short = expected_a1_15m()
    assert long > 0 and short > 0
    for coin in s1.COINS:
        entry = report["by_coin"][coin]
        assert entry["windows"]["calibration"] == {
            "days": 10,
            "valid": 10,
            "invalid": 0,
            "excluded_by_rule": 0,
            "invalid_from_step_0": 0,
            "invalid_from_step_1": 0,
        }
        assert entry["windows"]["development"]["valid"] == 80
        bars = entry["timeframes"]["15m"]["bars"]
        assert (
            bars["calibration"]["valid"] == 960 and bars["development"]["bars"] == 7680
        )
        assert entry["timeframes"]["1d"]["bars"]["development"]["valid"] == 80
        assert entry["timeframes"]["15m"]["calibration"]["A1"]["n"] == 960
        cell = entry["cells"]["A1 15m"]
        assert (cell["long"]["signals"], cell["short"]["signals"]) == (long, short)
        passes = coin in ("BTCUSDT", "ETHUSDT")  # 1.6% is enough for these two only
        for side, signals in (("long", long), ("short", short)):
            assert cell[side]["pass_cost"] == (signals if passes else 0)
            assert cell[side]["below_cost"] == (0 if passes else signals)
            assert cell[side]["no_atr"] == 0  # calibration warms the ATR up
        for found in entry["cells"].values():
            for side in ("long", "short"):
                counted = found[side]
                assert counted["signals"] == (
                    counted["pass_cost"] + counted["below_cost"] + counted["no_atr"]
                )
    pooled = report["cells"]["A1 15m"]
    assert pooled["signals"] == 7 * (long + short)
    assert pooled["pass_cost"] == 2 * (long + short) and pooled["pass_cost_dates"] == 80
    assert pooled["trading_cell"] and pooled["status"] == "TRADING_CELL"
    daily = report["cells"]["A1 1d"]  # 80 daily bars a coin cannot give 200 signals
    assert daily["pass_cost"] < 200 and daily["status"] == "NOT_TRADABLE_BY_COST"
    assert report["trading_cells"] == [
        c for c, e in report["cells"].items() if e["trading_cell"]
    ]
    k = report["k"]
    assert k == len(report["trading_cells"]) and report["n"] == 50 + k
    assert report["test_level"] == f"0.05 / (50 + {k})"
    assert Decimal(report["test_level_value"]) == s1.level_for(k)
    text = path.with_suffix(".md").read_text("utf-8")
    assert digest in text and "No sealed-window day was read" in text
    assert str(reduced) not in text + path.read_text("utf-8")
    # The same reduced days give the same report, byte for byte.
    assert s1.write_report(reduced, COMMIT)[2] == digest


def test_invalid_days_from_step_0_the_rule_and_this_pass(
    reduced: Path, monkeypatch: Any
) -> None:
    from_step0, own = date(2025, 7, 12), date(2025, 7, 13)
    step0_report(reduced, monkeypatch, {COIN: {from_step0.isoformat(): "a) X"}})
    stored_day(reduced, COIN, own, 12, valid=False, reasons=[rules.DAY_TOTALS_DAY])
    entry = s1.build_report(reduced, COMMIT)["by_coin"][COIN]
    assert entry["invalid_days"] == {
        "2025-07-12": "step 0: a) X",
        "2025-07-13": f"step 1: {rules.DAY_TOTALS_DAY}",
    }
    assert entry["days_failed_by_day_totals"] == ["2025-07-13"]
    window = entry["windows"]["development"]
    assert (window["valid"], window["invalid"]) == (78, 2)
    assert (window["invalid_from_step_0"], window["invalid_from_step_1"]) == (1, 1)
    bars = entry["timeframes"]["15m"]["bars"]["development"]
    assert bars["valid"] == 7680 - 192 and bars["not_valid"][s1.DAY_INVALID] == 192
    other = s1.build_report(reduced, COMMIT)["by_coin"]["ETHUSDT"]
    assert other["invalid_days"] == {}  # that coin only


def test_nothing_is_counted_until_every_day_is_reduced(reduced: Path) -> None:
    jobs.result_path(reduced, s1.SOURCE, "XAUUSDT", date(2025, 8, 1)).unlink()
    with pytest.raises(rules.Step0Error, match="INCOMPLETE: XAUUSDT has 1 days"):
        s1.write_report(reduced, COMMIT)
    assert not list((reduced / "report").glob("step1*"))


def test_a_sealed_day_in_the_folder_is_never_counted(reduced: Path) -> None:
    before = s1.build_report(reduced, COMMIT)
    stored_day(reduced, COIN, SEALED[0], 5)  # SYNTHETIC: it should not be there
    assert s1.build_report(reduced, COMMIT) == before


def test_the_reviewed_step_0_report_is_required(
    reduced: Path, monkeypatch: Any
) -> None:
    step0_report(
        reduced,
        monkeypatch,
        {},
        clarification_3={"usable_coins_source_a": ["BTCUSDT"]},
    )
    with pytest.raises(rules.Step0Error, match="STEP0_COINS_DIFFER"):
        s1.load_step0(reduced)
    monkeypatch.setattr(s1, "STEP0_REPORT_SHA256", "f" * 64)
    with pytest.raises(rules.Step0Error, match="STEP0_REPORT_MISSING"):
        s1.load_step0(reduced)
    (reduced / "report" / f"step0-{'f' * 16}.json").write_text("{}")
    with pytest.raises(rules.Step0Error, match="STEP0_REPORT_CHANGED"):
        s1.load_step0(reduced)


# ---- the command ----------------------------------------------------------------------


def command(monkeypatch: Any, fake: s0.Fake, *argv: str) -> int:
    from trading_platform_api.research import __main__ as cli

    monkeypatch.setattr(s1, "Http", lambda: s0.context(fake, Path(".")).http)
    monkeypatch.setattr(s1, "code_commit", lambda git: COMMIT)
    monkeypatch.setattr(jobs, "check_space", lambda root, floor: None)
    return cli.main(["orderflow-step1", *argv])


def test_the_command_reduces_a_worker_then_counts(
    windows: None, monkeypatch: Any, tmp_path: Path, capsys: Any
) -> None:
    fake = s0.Fake()
    data: Callable[[str], list[str]] = lambda stage: [  # noqa: E731
        "--stage",
        stage,
        "--data",
        str(tmp_path),
    ]
    # Without the reviewed step 0 report nothing is downloaded.
    assert command(monkeypatch, fake, *data("reduce"), "--worker", "4") == 2
    assert "STEP0_REPORT_MISSING" in capsys.readouterr().err and fake.requests == []
    step0_report(tmp_path, monkeypatch, {})
    assert command(monkeypatch, fake, *data("reduce")) == 2  # no worker, no coins
    assert command(monkeypatch, fake, *data("reduce"), "--coins", "ADAUSDT") == 2
    assert "NOT_A_STEP1_COIN" in capsys.readouterr().err
    # SYNTHETIC: the mocked archive serves the same day's file for one day only.
    run = [*data("reduce"), "--coins", COIN, "--max-days", "1"]
    assert command(monkeypatch, fake, *run) == 0
    out = capsys.readouterr().out
    assert f"S1 {COIN} {DAY}" in out and f"S1 {COIN}: 1 of 90 days reduced" in out
    assert command(monkeypatch, fake, *data("counts")) == 2
    assert "INCOMPLETE" in capsys.readouterr().err
