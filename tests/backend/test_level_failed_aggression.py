"""Focused tests for futures-level-failed-aggression-v1 step 1 (counts only).

Every candle, footprint line, volume and price here is SYNTHETIC: invented
values built in memory, not Binance data.
"""

from __future__ import annotations

import json
from array import array
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import level_failed_aggression as lfa
from trading_platform_api.research import sweep_reclaim as sw

D = Decimal
S = lfa.SCALE
MIN = lfa.MINUTE_MS


def ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp() * 1000)


def flat_minutes(start: date, days: int, price: int = 20000) -> sw.Minutes:
    """SYNTHETIC 1m candles: every bar open = high = low = close = price."""
    n = days * 1440

    def filled() -> array:  # type: ignore[type-arg]
        return array("q", [price * S]) * n

    return sw.Minutes(ms(start), filled(), filled(), filled(), filled())


def set_bar(
    m: sw.Minutes, index: int, o: float, h: float, low: float, c: float
) -> None:
    assert m.open is not None
    m.open[index], m.high[index] = int(o * S), int(h * S)
    m.low[index], m.close[index] = int(low * S), int(c * S)


def line(
    t: int = 0,
    buy: str = "20000",
    sell: str = "20000",
    rows: list[list[Any]] | None = None,
    status: str = "OK",
) -> dict[str, Any]:
    """A SYNTHETIC footprint minute (buy and sell are quote values)."""
    if status != "OK":
        return {"t": t, "status": "GAP", "reason": "SYNTHETIC"}
    rows = [["20000", "1", "1", buy, sell, 1, 1]] if rows is None else rows
    return {
        "t": t,
        "status": "OK",
        "rows": rows,
        "buy": {"quote": buy},
        "sell": {"quote": sell},
    }


class FakePrints:
    """SYNTHETIC footprints: a default line every minute, with overrides."""

    def __init__(self) -> None:
        self.overrides: dict[int, dict[str, Any]] = {}
        self.asked: list[date] = []

    def day(
        self, symbol: str, moment: int
    ) -> tuple[Decimal, dict[int, dict[str, Any]]]:
        self.asked.append(datetime.fromtimestamp(moment / 1000, UTC).date())
        lines = {moment + i * MIN: line(moment + i * MIN) for i in range(1440)}
        lines.update({t: v for t, v in self.overrides.items() if t in lines})
        return D(1), lines


# ---- section 2: levels ------------------------------------------------------


def test_bin_width_is_the_largest_1_2_5_step_within_five_bps_of_the_close() -> None:
    for close, width in (
        ("20000", "10"),
        ("43210", "20"),
        ("16000", "5"),
        ("3000", "1"),
        ("1234.5", "0.5"),
        ("999", "0.2"),
    ):
        assert lfa.bin_width(int(D(close) * S)) == int(D(width) * S)


def test_poc_and_value_area_with_the_tie_rules() -> None:
    v = {k: D(x) for k, x in {10: 5, 11: 9, 12: 5, 13: 1}.items()}
    # POC 11 (45 %); neighbours tie at 5: the upper is added -> 70 %.
    assert lfa.value_area(v) == (11, 11, 12)
    assert lfa.value_area({1: D(5), 2: D(5)})[0] == 1  # POC tie: the lower bin
    # The larger neighbour is below: 9 + 6 = 75 %.
    assert lfa.value_area({10: D(6), 11: D(9), 12: D(2), 13: D(3)}) == (11, 10, 11)
    # An empty bin between traded ones is a neighbour with no volume.
    assert lfa.value_area({10: D(4), 12: D(10), 14: D(6)}) == (12, 12, 14)
    assert lfa.value_area({5: D(5), 6: D(6)}) == (6, 5, 6)  # nothing above the POC
    assert lfa.value_area({7: D(3)}) == (7, 7, 7)
    assert lfa.value_area({1: D(69), 2: D(31)}) == (1, 1, 2)  # 69 % is not enough
    assert lfa.value_area({1: D(70), 2: D(30)}) == (1, 1, 1)  # exactly 70 % is
    with pytest.raises(lfa.LfaError):
        lfa.value_area({})


def test_day_profile_bins_footprint_rows_and_a_gap_day_has_no_profile() -> None:
    rows = [
        ["20003", "1", "1", "0", "0", 1, 1],
        ["20009", "2", "0", "0", "0", 1, 0],
        ["20010", "1", "0.5", "0", "0", 1, 1],
        ["19995", "0.5", "0", "0", "0", 1, 0],
    ]
    lines = [line(rows=rows)] + [line(rows=[]) for _ in range(1439)]
    profile = lfa.day_profile(1 * S, lines, 20000 * S)
    # Bins of 10: [19990) 0.5, [20000) 4, [20010) 1.5. POC mid 20005; 4/6 = 67 %,
    # so the larger neighbour (20010, above) is added.
    assert profile == lfa.Profile(20005 * S, 20020 * S, 20000 * S, 10 * S)
    assert lfa.day_profile(1 * S, [line(status="GAP"), *lines[1:]], 20000 * S) is None
    assert lfa.day_profile(1 * S, [line(rows=[])] * 1440, 20000 * S) is None
    with pytest.raises(lfa.LfaError, match="not a multiple"):
        lfa.day_profile(3 * S, lines, 20000 * S)


def test_naked_prior_poc_is_untouched_since_its_day_and_nearest_the_open() -> None:
    m = flat_minutes(date(2022, 1, 1), 12)
    today = 11 * 1440
    pocs = [(2, 20050 * S), (3, 20400 * S), (5, 19900 * S)]
    assert lfa.naked_poc(pocs, m, today, 20000 * S) == 20050 * S  # nearest the open
    set_bar(m, today - 100, 20000, 20060, 20000, 20000)  # D-1 trades through 20050
    assert lfa.naked_poc(pocs, m, today, 20000 * S) == 19900 * S
    # A bar on the POC's own day does not count; the day after does.
    set_bar(m, today - 5 * 1440 + 10, 20000, 20000, 19890, 20000)
    assert lfa.naked_poc(pocs, m, today, 20000 * S) == 19900 * S
    set_bar(m, today - 4 * 1440 + 10, 20000, 20000, 19900, 20000)  # low == POC
    assert lfa.naked_poc(pocs, m, today, 20000 * S) == 20400 * S
    set_bar(m, today - 1, 20000, 20400, 20000, 20000)
    assert lfa.naked_poc(pocs, m, today, 20000 * S) is None
    tie = [(4, 19950 * S), (2, 20050 * S)]
    assert (
        lfa.naked_poc(tie, flat_minutes(date(2022, 1, 1), 12), today, 20000 * S)
        == 20050 * S
    )


def test_levels_within_a_tenth_of_a_percent_merge_in_the_stated_order() -> None:
    levels = [
        ("PDH", 20300 * S),
        ("PDL", 19700 * S),
        ("VAH", 20010 * S),
        ("VAL", 20000 * S),
        ("POC", 20005 * S),
        ("NPOC", 20320 * S),
    ]
    assert lfa.merge_levels(levels) == [
        ("PDH", 20300 * S),
        ("PDL", 19700 * S),
        ("VAH", 20010 * S),
    ]
    assert lfa.merge_levels([("PDH", 20000 * S), ("POC", 20020 * S)]) == [
        ("PDH", 20000 * S)
    ]
    assert len(lfa.merge_levels([("PDH", 20000 * S), ("POC", 20021 * S)])) == 2


# ---- sections 3 and 4 -------------------------------------------------------


def test_window_is_1330_to_1630_utc_on_weekdays_holidays_included() -> None:
    assert (lfa.WINDOW.start, lfa.WINDOW.stop, len(lfa.WINDOW)) == (810, 990, 180)
    assert lfa.is_window_day(date(2022, 1, 3)) and lfa.is_window_day(date(2022, 1, 7))
    assert not lfa.is_window_day(date(2022, 1, 8)) and not lfa.is_window_day(
        date(2022, 1, 9)
    )
    assert lfa.is_window_day(date(2022, 12, 26))  # a holiday on a Monday still counts


def test_first_touch_per_level_and_the_two_readings() -> None:
    m = flat_minutes(date(2022, 1, 3), 1, 20100)
    levels = [("PDH", 20300 * S), ("PDL", 19900 * S), ("VAH", 20200 * S)]
    set_bar(m, 809, 20100, 20200, 20100, 20100)  # 13:29: VAH touched before the window
    set_bar(m, 850, 20150, 20310, 20150, 20150)  # from below: PDH (and VAH again)
    set_bar(m, 860, 20100, 20320, 20100, 20100)  # PDH again: not the first
    set_bar(m, 989, 20000, 20000, 19890, 20000)  # 16:29, from above: PDL, a long
    whole = lfa.first_touches(m, 0, levels, whole_day=True)
    assert whole == [(850, "PDH", 20300 * S, "short"), (989, "PDL", 19900 * S, "long")]
    window = lfa.first_touches(m, 0, levels, whole_day=False)
    assert window == [
        (850, "PDH", 20300 * S, "short"),
        (850, "VAH", 20200 * S, "short"),
        (989, "PDL", 19900 * S, "long"),
    ]
    late = flat_minutes(date(2022, 1, 3), 1, 20100)
    set_bar(late, 990, 20100, 20300, 20100, 20100)  # 16:30 is outside the window
    set_bar(late, 900, 20300, 20350, 20300, 20300)  # opens at the level: no touch
    assert lfa.first_touches(late, 0, levels[:1], whole_day=True) == []


def test_baseline_is_the_median_of_900_window_minutes_with_empty_minutes_zero() -> None:
    day = [line(buy="0", sell="0", rows=[])] * 1440  # nothing traded: zeros
    assert lfa.window_totals(day) == [D(0)] * 180
    busy = list(day)
    busy[810] = line(buy="70", sell="30")
    busy[809] = line(buy="999", sell="999")  # 13:29, outside the window
    assert sorted(lfa.window_totals(busy) or [])[-2:] == [D(0), D(100)]
    assert lfa.window_totals([*day[:900], line(status="GAP"), *day[901:]]) is None
    assert lfa.window_totals([line(status="GAP"), *day[1:]]) == [D(0)] * 180
    five = [[D(0)] * 180, [D(10)] * 180, [D(20)] * 180, [D(30)] * 180, [D(40)] * 180]
    assert lfa.baseline(five) == D(20)
    # 449 zeros, then 100s: the 450th and 451st sorted values are 100 and 100.
    mixed = [
        [D(0)] * 180,
        [D(0)] * 180,
        [D(0)] * 89 + [D(100)] * 91,
        [D(100)] * 180,
        [D(100)] * 180,
    ]
    assert lfa.baseline(mixed) == D(100)
    mixed[2] = [D(0)] * 90 + [D(100)] * 90  # 450 zeros: the middle pair is 0 and 100
    assert lfa.baseline(mixed) == D(50)
    assert lfa.baseline(five[:4]) is None and lfa.baseline([*five[:4], None]) is None


def trigger_day() -> tuple[sw.Minutes, list[dict[str, Any]]]:
    """SYNTHETIC: bar 840 touches 20300 from below with heavy buying."""
    m = flat_minutes(date(2022, 1, 6), 1, 20100)
    set_bar(m, 840, 20295, 20400, 20290, 20390)
    set_bar(m, 841, 20390, 20395, 20280, 20290)
    lines = [line() for _ in range(1440)]
    lines[840] = line(
        buy="300000",
        sell="100000",
        rows=[
            ["20350", "10", "1", "0", "0", 1, 1],
            ["20300", "2", "4", "0", "0", 1, 1],
        ],
    )
    lines[841] = line(buy="10000", sell="30000")
    return m, lines


def run(
    m: sw.Minutes, lines: list[dict[str, Any]], side: str = "short", base: str = "40000"
) -> tuple[str, int | None]:
    return lfa.idea_trigger(m, lines, 0, 840, side, D(base), 1 * S)


def test_trigger_needs_three_times_the_baseline_and_a_thirty_percent_delta() -> None:
    m, lines = trigger_day()
    assert run(m, lines) == ("failure", 841)
    assert run(m, lines, base="100000") == ("failure", 841)  # exactly 3 x
    assert run(m, lines, base="100001") == ("touch", None)
    lines[840] = {**lines[840], "buy": {"quote": "300000"}, "sell": {"quote": "162000"}}
    assert run(m, lines) == ("touch", None)  # delta 29.9 %
    lines[840]["sell"] = {"quote": "161538"}
    assert run(m, lines)[0] == "failure"  # delta just over 30 %
    lines[840] = line(status="GAP")
    assert run(m, lines) == ("footprint_gap", None)


def test_failure_needs_a_close_beyond_the_big_trade_and_a_delta_flip_within_three_bars() -> (
    None
):
    m, lines = trigger_day()
    lines[841] = line(buy="30000", sell="10000")  # closes below P* but buyers lead
    assert run(m, lines) == ("aggression", None)
    set_bar(m, 842, 20290, 20300, 20270, 20280)
    lines[842] = line(buy="1", sell="2")
    assert run(m, lines) == ("failure", 842)
    set_bar(m, 842, 20290, 20360, 20270, 20350)  # closes at P* (20350): not below
    assert run(m, lines) == ("aggression", None)
    set_bar(m, 843, 20350, 20350, 20200, 20210)
    lines[843] = line(buy="1", sell="2")
    assert run(m, lines) == ("failure", 843)
    set_bar(m, 843, 20350, 20350, 20349, 20350)
    set_bar(m, 844, 20350, 20350, 20200, 20210)  # the 4th bar is too late
    lines[844] = line(buy="1", sell="2")
    assert run(m, lines) == ("aggression", None)
    lines[842] = line(status="GAP")
    assert run(m, lines) == ("footprint_gap", None)


def test_continuation_voids_the_failure() -> None:
    m, lines = trigger_day()
    # 0.05 % above bar m's high of 20400 is 20410.2.
    set_bar(m, 841, 20390, 20410.2, 20280, 20290)
    assert run(m, lines) == ("failure", 841)  # not more than 0.05 %
    set_bar(m, 841, 20390, 20410.3, 20280, 20290)
    assert run(m, lines) == ("aggression", None)  # bar c itself continued
    set_bar(m, 841, 20390, 20411, 20380, 20390)
    set_bar(m, 842, 20390, 20390, 20270, 20280)
    lines[842] = line(buy="1", sell="2")
    assert run(m, lines) == ("aggression", None)  # an earlier bar continued


def test_big_trade_row_ties_and_the_long_mirror() -> None:
    rows = [
        ["20300", "5", "9", "0", "0", 1, 1],
        ["20350", "5", "9", "0", "0", 1, 1],
        ["20320", "1", "2", "0", "0", 1, 1],
    ]
    assert (
        lfa.big_trade_price(line(rows=rows), 1 * S, "short") == 20350 * S
    )  # higher row
    assert (
        lfa.big_trade_price(line(rows=rows), 1 * S, "long") == 20301 * S
    )  # lower, top edge
    assert lfa.big_trade_price(line(rows=[]), 1 * S, "short") is None
    m = flat_minutes(date(2022, 1, 6), 1, 20100)
    set_bar(m, 840, 19905, 19910, 19800, 19810)  # touches 19900 from above
    set_bar(m, 841, 19810, 19930, 19805, 19920)
    lines = [line() for _ in range(1440)]
    lines[840] = line(
        buy="100000", sell="300000", rows=[["19850", "1", "10", "0", "0", 1, 1]]
    )
    lines[841] = line(buy="30000", sell="10000")
    assert run(m, lines, side="long") == ("failure", 841)
    set_bar(m, 841, 19810, 19930, 19805, 19851)  # the close must clear the row's top
    assert run(m, lines, side="long") == ("aggression", None)
    set_bar(m, 841, 19810, 19930, 19790, 19920)  # 0.05 % under 19800 is 19790.1
    assert run(m, lines, side="long") == ("aggression", None)
    assert run(m, lines, side="short") == ("touch", None)  # no buying into it


def test_b0_is_a_close_beyond_bar_m_open_within_three_bars() -> None:
    m, _ = trigger_day()
    assert lfa.b0_trigger(m, 0, 840, "short") == 841  # 20290 < bar m's open, 20295
    for i in (841, 842, 843):
        set_bar(m, i, 20300, 20300, 20295, 20295)  # a close at the open is not below
    set_bar(m, 844, 20300, 20300, 20200, 20200)  # the 4th bar is too late
    assert lfa.b0_trigger(m, 0, 840, "short") is None
    set_bar(m, 843, 20300, 20300, 20290, 20294)
    assert lfa.b0_trigger(m, 0, 840, "short") == 843
    assert lfa.b0_trigger(m, 0, 840, "long") is None
    set_bar(m, 842, 20300, 20300, 20295, 20296)
    assert lfa.b0_trigger(m, 0, 840, "long") == 842


def test_a_target_between_one_and_four_r_must_exist() -> None:
    atr = D(100)  # stop = max(20400 + 10, 20290 + 50) = 20410: R = 120
    entry, extreme = 20290 * S, 20400 * S

    def short(*prices: float) -> bool:
        levels = [("X", int(p * S)) for p in prices]
        return lfa.has_target("short", entry, extreme, atr, levels)

    assert short(20010)  # 280 away
    assert short(20170) and not short(20170.01)  # exactly 1R is inside
    assert short(19810) and not short(19809.99)  # exactly 4R is inside
    assert not short(20300, 20500)  # levels behind the entry do not count
    assert short(20300, 19700, 20100)
    # The stop is never closer than 0.5 x ATR: ATR 400 -> max(20440, 20490): R = 200.
    assert not lfa.has_target("short", entry, extreme, D(400), [("X", 20100 * S)])
    assert lfa.has_target("short", entry, extreme, D(400), [("X", 20090 * S)])
    # Long mirror: entry 20000, low 19900, ATR 100 -> stop 19890: R = 110.
    assert lfa.has_target("long", 20000 * S, 19900 * S, atr, [("X", 20110 * S)])
    assert not lfa.has_target("long", 20000 * S, 19900 * S, atr, [("X", 20109 * S)])
    assert not lfa.has_target("long", 20000 * S, 19900 * S, atr, [("X", 19000 * S)])


def test_limits_two_a_day_and_one_position_for_six_hours() -> None:
    day2 = 1440
    candidates = [820, 900, 980, day2 + 815, day2 + 820]
    assert lfa.apply_limits(candidates, hold=False) == [
        820,
        900,
        day2 + 815,
        day2 + 820,
    ]
    assert lfa.apply_limits(candidates, hold=True) == [820, day2 + 815]
    assert lfa.apply_limits([100, 459, 460], hold=True) == [100, 460]  # free after 360


def test_imbalances_and_their_fill_within_thirty_minutes() -> None:
    m = flat_minutes(date(2022, 1, 6), 1, 20100)
    set_bar(m, 851, 20100, 20200, 20100, 20200)
    set_bar(m, 852, 20200, 20200, 20150, 20200)  # low above bar 850's high: up
    for i in range(853, 1440):
        set_bar(m, i, 20200, 20200, 20200, 20200)
    assert lfa.imbalances(m, 0) == [("up", False)]
    set_bar(m, 882, 20200, 20200, 20100, 20200)  # the 30th bar after bar 3: filled
    assert lfa.imbalances(m, 0) == [("up", True)]
    set_bar(m, 882, 20200, 20200, 20200, 20200)
    set_bar(m, 883, 20200, 20200, 20100, 20200)  # the 31st is too late
    assert lfa.imbalances(m, 0) == [("up", False)]
    down = flat_minutes(date(2022, 1, 6), 1, 20100)
    set_bar(down, 851, 20100, 20100, 20000, 20000)
    for i in range(852, 1440):
        set_bar(down, i, 20000, 20050, 20000, 20000)  # high below bar 850's low
    assert lfa.imbalances(down, 0) == [("down", False)]
    set_bar(down, 860, 20000, 20100, 20000, 20000)
    assert lfa.imbalances(down, 0) == [("down", True)]
    early = flat_minutes(date(2022, 1, 6), 1, 20100)
    set_bar(early, 809, 20100, 20300, 20250, 20300)  # bar 3 at 13:29: before the window
    for i in range(810, 1440):
        set_bar(early, i, 20300, 20300, 20300, 20300)
    assert lfa.imbalances(early, 0) == []


# ---- the 2024 guard and the counts report -----------------------------------


class Refusing:
    def day(self, symbol: str, moment: int) -> Any:
        raise AssertionError("a footprint was opened")


def test_no_2024_footprint_is_ever_read() -> None:
    with pytest.raises(lfa.LfaError, match="holdout"):
        lfa.footprint_day(Refusing(), "BTCUSDT", date(2024, 1, 1))
    with pytest.raises(lfa.LfaError, match="before 2021-12-21"):
        lfa.footprint_day(Refusing(), "BTCUSDT", date(2021, 12, 20))
    m = flat_minutes(date(2023, 12, 1), 40)  # SYNTHETIC candles that run into 2024
    with pytest.raises(lfa.LfaError, match="outside 2021-12-21..2023-12-31"):
        lfa.count_coin("BTCUSDT", m, Refusing(), date(2023, 12, 20), date(2024, 1, 2))
    prints = FakePrints()
    lfa.count_coin("BTCUSDT", m, prints, date(2023, 12, 20))  # the default last day
    assert max(prints.asked) == date(2023, 12, 31) and min(prints.asked) == date(
        2023, 12, 20
    )
    assert lfa.DEV_END < lfa.SEALED_FROM == sw.SEALED_FROM


def scenario() -> tuple[sw.Minutes, FakePrints]:
    """SYNTHETIC: flat at 20000; Wed 2022-01-05 prints a 20300 high and a 19700
    low; on Thu 2022-01-06 bar 14:00 runs into 20300 on heavy buying and fails
    in the next bar."""
    m = flat_minutes(date(2021, 12, 1), 38)
    wed = (ms(date(2022, 1, 5)) - m.start) // MIN
    thu = wed + 1440
    set_bar(m, wed + 180, 20000, 20300, 20000, 20000)
    set_bar(m, wed + 240, 20000, 20000, 19700, 20000)
    for i in range(thu, thu + 840):
        set_bar(m, i, 20100, 20100, 20100, 20100)
    set_bar(m, thu + 840, 20295, 20400, 20290, 20390)
    set_bar(m, thu + 841, 20390, 20395, 20280, 20290)
    for i in range(thu + 842, thu + 1440):
        set_bar(m, i, 20290, 20290, 20290, 20290)
    prints = FakePrints()
    t = m.time(thu + 840)
    prints.overrides[t] = line(
        t, buy="300000", sell="100000", rows=[["20350", "10", "1", "0", "0", 1, 1]]
    )
    prints.overrides[t + MIN] = line(t + MIN, buy="10000", sell="30000")
    return m, prints


def test_counts_report_end_to_end(tmp_path: Path) -> None:
    m, prints = scenario()
    document = lfa.count({"BTCUSDT": m}, prints, last_day=date(2022, 1, 6))
    assert (
        max(prints.asked) == date(2022, 1, 6)
        and min(prints.asked) == lfa.FOOTPRINTS_FROM
    )
    coin = document["coins"]["BTCUSDT"]
    # Thursday's set: PDH 20300, PDL 19700, VAH 20010 (VAL, POC and the naked
    # POC merge into it); the three flat weekdays before have one level each.
    assert coin["levels_marked"]["2022"] == {
        "PDH": 4,
        "PDL": 1,
        "VAH": 1,
        "VAL": 0,
        "POC": 0,
        "NPOC": 0,
    }
    assert coin["days"]["2022"] == {
        "window_days": 4,
        "skipped_profile_gap": 0,
        "skipped_baseline_gap": 0,
    }
    for reading in lfa.READINGS:
        cell = coin["table"][reading]["2022"]["short"]["PDH"]
        assert cell == {
            "touches": 1,
            "footprint_gap": 0,
            "aggression_bars": 1,
            "failures": 1,
            "entry_after_window": 0,
            "no_atr": 0,
            "no_target": 0,
            "candidates": 1,
            "entries_max": 1,
            "entries": 1,
            "b0_events": 1,
            "b0_candidates": 1,
            "b0_entries": 1,
            "distinct_entry_dates": 1,
        }
        others = [
            c[stage]
            for side, cells in coin["table"][reading]["2022"].items()
            for kind, c in cells.items()
            for stage in lfa.STAGES
            if (side, kind) != ("short", "PDH")
        ]
        assert not any(others)
        assert document["go_no_go"][reading]["by_year"]["2022"] == {
            "entries": 1,
            "distinct_entry_dates": 1,
            "met": False,
        }
    assert document["go_no_go"]["status"] == "UNDERPOWERED"
    assert document["go_no_go"]["readings_agree"] is True
    assert coin["imbalances"]["2022"]["up"] == {
        "count": 2,
        "filled": 0,
        "fill_rate_percent": "0.00",
    }
    assert document["returns_computed"] is False and document["holdout_read"] is False
    path, digest = lfa.write_counts(
        tmp_path,
        document,
        code_commit="a" * 40,
        klines_manifest_sha256="k",
        footprint_manifest_sha256="f",
    )
    assert path.name == f"lfa-counts-{digest[:16]}.json"
    assert (
        json.loads(path.read_text("utf-8"))["inputs"]["klines_manifest_sha256"] == "k"
    )
    text = path.with_suffix(".md").read_text("utf-8")
    assert "**Go/no-go: UNDERPOWERED**" in text
    assert (
        "| BTCUSDT | 2022 | short | PDH | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 1 | 1 | 1 |"
        in text
    )
    assert "No return, outcome or cost was computed" in text


def test_a_touch_before_the_window_uses_the_level_up_and_gap_days_are_skipped() -> None:
    m, prints = scenario()
    thu = (ms(date(2022, 1, 6)) - m.start) // MIN
    set_bar(m, thu + 600, 20100, 20300, 20100, 20100)  # 10:00 touches 20300 first
    document = lfa.count({"BTCUSDT": m}, prints, last_day=date(2022, 1, 6))
    table = document["coins"]["BTCUSDT"]["table"]
    assert table["first_touch_of_day"]["2022"]["short"]["PDH"]["touches"] == 0
    assert table["first_touch_in_window"]["2022"]["short"]["PDH"]["entries"] == 1
    assert document["go_no_go"]["status"] == "UNDERPOWERED"
    m, prints = scenario()
    wed = ms(date(2022, 1, 5))
    prints.overrides[wed + 5 * MIN] = line(wed + 5 * MIN, status="GAP")  # D-1 profile
    document = lfa.count({"BTCUSDT": m}, prints, last_day=date(2022, 1, 6))
    coin = document["coins"]["BTCUSDT"]
    assert coin["days"]["2022"]["skipped_profile_gap"] == 1
    assert coin["table"]["first_touch_of_day"]["2022"]["short"]["PDH"]["touches"] == 0
    m, prints = scenario()
    tue = ms(date(2022, 1, 4))
    prints.overrides[tue + 900 * MIN] = line(
        tue + 900 * MIN, status="GAP"
    )  # a window minute
    coin = lfa.count({"BTCUSDT": m}, prints, last_day=date(2022, 1, 6))["coins"][
        "BTCUSDT"
    ]
    # Tuesday's profile is unknown (Wednesday skipped) and Tuesday's window has
    # a GAP, so the baseline is unknown on Wednesday and Thursday.
    assert coin["days"]["2022"] == {
        "window_days": 4,
        "skipped_profile_gap": 1,
        "skipped_baseline_gap": 1,
    }
