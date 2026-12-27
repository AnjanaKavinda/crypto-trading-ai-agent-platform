"""`broad-signal-study-v1`: the signals of the library and of addendum 1.

ALL DATA SYNTHETIC. Every formula is checked against a second, plain reckoning: the
platform's own code where the library names it (IF1, ``strategy``), and otherwise the
words of the library text written out over whole lists.
"""

from __future__ import annotations

import random
import zoneinfo
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import cache
from statistics import median
from typing import Any

import pytest
from trading_platform_api.research import broad_counts, indicators
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_library as bl
from trading_platform_api.research import broad_signals as sig
from trading_platform_api.research import broad_signals_2 as part2
from trading_platform_api.research import broad_signals_3 as part3
from trading_platform_api.research import broad_table as bt
from trading_platform_api.research import broad_trades as tr
from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research.broad_approved import LIBRARY
from trading_platform_api.research.broad_signals_2 import PART_2
from trading_platform_api.research.broad_signals_3 import ADDENDUM_1
from trading_platform_api.research.candles import Candle as SpotCandle
from trading_platform_api.research.strategy import EmaTrendAtrStop

D = Decimal
Q, HOUR, DAY = bd.QUARTER, bd.HOUR_MS, bd.DAY_MS
START = bf.ms("2022-01-03")  # a Monday
BY_CODE = {signal.code: signal for signal in sig.PART_1}
COINS = bf.DESIGN_COINS


def rows(seed: int, step: int, count: int, move: float, mirror: bool) -> list:
    """A made-up walk with uneven volume and now and then a shock."""
    rng, price, found = random.Random(seed), 50_000, []
    for k in range(count):
        size = move * (6 if rng.random() < 0.02 else 1)
        opened, price = price, price + int(rng.gauss(0, size))
        price = min(max(price, 20_000), 80_000)
        high = max(opened, price) + int(abs(rng.gauss(0, move / 2)))
        low = min(opened, price) - int(abs(rng.gauss(0, move / 2)))
        candle = [opened, high, low, price]
        if mirror:
            candle = [100_000 - v for v in (opened, low, high, price)]
        volume = rng.randrange(50, 150) * (5 if size > move else 1)
        at = START + k * step
        found.append([str(at), *map(str, candle), str(volume), "0", str(volume // 3)])
    return found


def hours_of(quarters: list) -> list:
    found = []
    for k in range(0, len(quarters), 4):
        part = quarters[k : k + 4]
        found.append(
            [part[0][0], part[0][1]]
            + [str(max(int(r[2]) for r in part)), str(min(int(r[3]) for r in part))]
            + [part[-1][4], str(sum(int(r[5]) for r in part)), "0", "0"]
        )
    return found


@cache
def fine(mirror: bool = False) -> bd.Market:
    """15m candles and the hours made of them, 40 days."""
    coins = {}
    for k, coin in enumerate(COINS):
        quarters = rows(k, Q, 40 * 96, 150, mirror)
        coins[coin] = bd.coin_data(coin, quarters, hours_of(quarters), [])
    return bd.Market(coins, True, {})


@cache
def long(mirror: bool = False) -> bd.Market:
    """Hours for 420 days with funding; the 15m candles are only a stub."""
    coins = {}
    for k, coin in enumerate(COINS):
        hourly = rows(100 + k, HOUR, 420 * 24, 300, mirror)
        rng = random.Random(k)
        rates, rate = [], 0.0
        for at in range(START, START + 420 * DAY, 8 * HOUR):
            rate = 0.8 * rate + rng.gauss(0, 0.0004)
            rates.append((at, D(str(round(rate, 6)))))
        coins[coin] = bd.coin_data(coin, hourly[:1], hourly, rates)
    return bd.Market(coins, True, {})


def said(code: str, timeframe: str, m: bd.Market) -> tr.Said:
    return tr.listen(m, [BY_CODE[code]], timeframe)[code]


def entries(found: tr.Said) -> set[tuple[int, str, int]]:
    return {(now, e.coin, e.side) for now, e in found.enters}


def candles(m: bd.Market, coin: str, timeframe: str) -> list[bd.Candle]:
    tape = m.tape(coin, timeframe)
    return [tape.candle(i) for i in range(len(tape)) if tape.held(i)]


def spot(found: list[bd.Candle]) -> tuple[SpotCandle, ...]:
    return tuple(
        SpotCandle(
            datetime.fromtimestamp(c.open_ms / 1000, UTC),
            c.open,
            c.high,
            c.low,
            c.close,
            c.volume,
        )
        for c in found
    )


# ---- the library as a whole ---------------------------------------------------------------


def test_the_library_is_the_table_of_the_text() -> None:
    assert list(BY_CODE) == "R1 D1 M1 F1 U4 M2 B1 P1 R2 R4 T1 M3".split()
    all4 = ("15m", "1h", "4h", "1d")
    fixed = (bl.FIXED,)
    assert {code: s.timeframes for code, s in BY_CODE.items()} == {
        "R1": all4,
        "D1": fixed,
        "M1": all4[:3],
        "F1": fixed,
        "U4": fixed,
        "M2": fixed,
        "B1": all4,
        "P1": all4,
        "R2": all4[:2],
        "R4": all4[:3],
        "T1": all4,
        "M3": fixed,
    }
    assert {c: s.comparison for c, s in BY_CODE.items() if s.comparison} == {
        "U4": fixed,
        "B1": ("15m", "1h", "1d"),
        "P1": ("15m", "1h", "1d"),
        "R2": ("15m", "1h"),
        "R4": ("15m", "1h", "4h"),
        "T1": ("4h", "1d"),
    }
    assert all(s.seen for s in sig.PART_1 if s.comparison)
    holds = {
        (code, t): s.default_hold(t)
        for code, s in BY_CODE.items()
        for t in s.timeframes
    }
    standard = {"15m": 8, "1h": 24, "4h": 48, "1d": 120}
    named = {"D1": 8, "F1": 48, "U4": 120, "M2": 48, "M3": 120}
    for (code, timeframe), hours in holds.items():
        if code == "M1":
            assert hours == (8 if timeframe == "4h" else 4)
        else:
            assert hours == named.get(code, standard.get(timeframe))
    assert all(s.part == 1 for s in sig.PART_1)


def test_the_columns_of_a_signal() -> None:
    def names(code: str, timeframe: str) -> list[tuple[str, int, int]]:
        tools = tr.Tools(long())
        bench = bt.Bench(tools, BY_CODE[code], timeframe, tr.Said())
        return [(c.name, c.hours, c.stop_hours) for c in bench.columns]

    assert [n for n, _, _ in names("R1", "1h")] == ["4h", "8h", "24h", "48h", "120h"]
    # The longest hold shown; P1 ends after 24 candles if that is sooner.
    assert names("B1", "15m")[-1] == ("own exit", 48, 8)
    assert [names("P1", t)[-1][1] for t in ("15m", "1h", "4h", "1d")] == [
        6,
        24,
        96,
        240,
    ]
    assert names("D1", bl.FIXED)[-1] == ("own exit", 240, 8)
    # D8 and its control: the standard stop of one hour, and the column a rare one uses.
    for code in ("D8", "D8c"):
        bench = bt.Bench(tr.Tools(long()), REST[code], "15m", tr.Said())
        own = bench.columns[-1]
        assert (own.name, own.stop_hours, own.own_stop) == ("own exit", 1, False)
        assert bench.default is own
    bench = bt.Bench(tr.Tools(long()), REST["D4a"], "15m", tr.Said())
    assert bench.default == tr.hold(8)
    # M1 and M2: their own stop, or else their default hold.
    m1 = [names("M1", t)[-1] for t in ("15m", "1h", "4h")]
    assert m1 == [("own exit", 4, 4), ("own exit", 4, 4), ("own exit", 8, 8)]
    assert names("M2", bl.FIXED)[-1] == ("own exit", 48, 48)
    assert [h for _, h, _ in names("F1", bl.FIXED)] == [24, 48, 120, 240]


@pytest.mark.parametrize("code", ["R1", "B1", "P1", "R2", "R4", "T1"])
def test_a_short_is_the_mirror_of_a_long(code: str) -> None:
    """The same candles upside down give the same signals with the side turned."""
    for timeframe in BY_CODE[code].timeframes:
        make = fine if timeframe == "15m" else long
        up, down = said(code, timeframe, make()), said(code, timeframe, make(True))
        assert {(now, c, -s) for now, c, s in entries(down)} == entries(up)
        assert {s for _, _, s in entries(up)} == {1, -1} or timeframe in ("4h", "1d")
        turned = {(c, -s): times for (c, s), times in down.leaves.items()}
        assert turned == dict(up.leaves)


def test_a_coin_joins_when_its_files_and_its_warm_up_are_there() -> None:
    whole, late = long(), 100 * DAY
    data = whole.coins["SOLUSDT"]
    kept = [
        [str(c.open_ms), str(c.open), str(c.high), str(c.low), str(c.close)]
        + [str(c.volume)]
        for c in candles(whole, "SOLUSDT", "1h")
        if c.open_ms >= START + late
    ]
    rates = [(at, rate) for at, rate in data.funding if at >= START + late]
    sol = bd.coin_data("SOLUSDT", kept[:1], kept, rates)
    m = bd.Market({**whole.coins, "SOLUSDT": sol}, True, {})
    hours = {"D1": 15 * 24, "U4": 28 * 24 + 1, "M2": 25, "M3": 30 * 24, "F1": 16}
    for code, wanted in hours.items():
        joined = tr.counts_from(m, BY_CODE[code], bl.FIXED)["SOLUSDT"]
        assert joined == START + late + wanted * HOUR
    for signal in sig.PART_1:
        for timeframe in signal.timeframes:
            if timeframe == "15m":
                continue
            joins = tr.counts_from(m, signal, timeframe)
            assert joins["SOLUSDT"] > joins["BTCUSDT"]
            # The stated warm-up hides nothing: the formula is silent until then.
            bare = replace(signal, warm_up={bl.OWN: 1})
            for now, e in tr.listen(m, [bare], timeframe)[signal.code].enters:
                assert now >= joins[e.coin]


def test_a_candle_without_volume() -> None:
    def candle(k: int, close: int, volume: int) -> bd.Candle:
        prices = (D(1000), D(1005), D(min(995, close)), D(close))
        return bd.Candle(START + k * Q, START + (k + 1) * Q, *prices, D(volume), None)

    one = sig.R1("BTCUSDT", "15m")
    for k in range(60):
        assert list(one.candle(candle(k, 1000, 0 if k % 20 == 0 else 100))) == []
    assert list(one.candle(candle(60, 900, 0))) == []  # a fall, but no volume
    assert list(one.candle(candle(61, 800, 300))) == [bl.Enter("BTCUSDT", bl.LONG)]
    two = sig.R2("BTCUSDT", "15m")
    assert list(two.candle(candle(0, 1000, 0))) == []  # no VWAP yet
    assert two.volume == 0


def test_no_formula_looks_ahead() -> None:
    whole = long()
    cut = START + 300 * DAY + 7 * HOUR
    coins = {}
    for coin, data in whole.coins.items():
        tape = data.tapes["1h"]
        kept = [
            [str(c.open_ms), str(c.open), str(c.high), str(c.low), str(c.close)]
            + [str(c.volume)]
            for c in candles(whole, coin, "1h")
            if c.close_ms <= cut
        ]
        assert len(kept) < len(tape)
        rates = [(at, rate) for at, rate in data.funding if at <= cut]
        coins[coin] = bd.coin_data(coin, kept[:1], kept, rates)
    part = bd.Market(coins, True, {})
    for timeframe in ("1h", "4h", "1d", bl.FIXED):
        a = tr.listen(whole, sig.PART_1, timeframe)
        b = tr.listen(part, sig.PART_1, timeframe)
        for code in a:
            assert [e for e in a[code].enters if e[0] <= cut] == b[code].enters
            assert b[code].enters or timeframe == "1d"


# ---- the four rules that exist in the platform ----------------------------------------------


@pytest.mark.parametrize("timeframe", ["15m", "1h"])
def test_b1_p1_and_r2_are_if1s_rules(timeframe: str) -> None:
    m = fine() if timeframe == "15m" else long()
    names = {"I1": "B1", "I2": "P1", "I3": "R2"}
    ours = {rule: said(code, timeframe, m) for rule, code in names.items()}
    for coin in COINS[:3]:

        def bars(name: str) -> Any:
            return (
                if1.Bar(c.open_ms, c.open, c.high, c.low, c.close, c.volume)
                for c in candles(m, coin, name)  # noqa: B023
            )

        theirs = if1.SymbolSignals(if1.PROTOCOL, timeframe)
        slope = if1.HourSlope(if1.PROTOCOL, bars("1h"))
        enters: dict[str, list] = {rule: [] for rule in names}
        leaves: dict[tuple[str, int], list] = {
            (r, s): [] for r in names for s in (1, -1)
        }
        for bar in bars(timeframe):
            now = bar.open_ms + bd.STEP[timeframe]
            own = timeframe == "1h"
            says = theirs.update(bar, None if own else slope.at(now), own=own)
            for rule in names:
                distance = says.stop_distance[rule]
                if says.entry[rule] and distance is not None:
                    enters[rule].append((now, says.entry[rule], distance))
                if says.exit_long[rule]:
                    leaves[rule, 1].append(now)
                if says.exit_short[rule]:
                    leaves[rule, -1].append(now)
        for rule, found in ours.items():
            mine = [
                (n, e.side, e.stop_distance) for n, e in found.enters if e.coin == coin
            ]
            joined = tr.counts_from(m, BY_CODE[names[rule]], timeframe)[coin]
            assert mine == [e for e in enters[rule] if e[0] >= joined]
            assert len(mine) > 10
            for side in (1, -1):
                assert found.leaves[coin, side] == leaves[rule, side]
    # R2 ends with the day.
    for now, e in ours["I3"].enters:
        assert e.until is not None and 0 < e.until - now < DAY and e.until % DAY == 0


@pytest.mark.parametrize("timeframe", ["1h", "4h", "1d"])
def test_t1_is_the_earlier_trend_rule(timeframe: str) -> None:
    found = said("T1", timeframe, long())
    total = 0
    for coin in COINS:
        bars = candles(long(), coin, timeframe)
        theirs = EmaTrendAtrStop().signals(spot(bars))
        up = [c.close_ms for c, yes in zip(bars, theirs.enter_long, strict=True) if yes]
        down = [
            c.close_ms for c, yes in zip(bars, theirs.exit_long, strict=True) if yes
        ]
        mine = [(n, e) for n, e in found.enters if e.coin == coin]
        assert [n for n, e in mine if e.side > 0] == up
        assert [n for n, e in mine if e.side < 0] == down
        assert found.leaves.get((coin, 1), []) == down
        assert found.leaves.get((coin, -1), []) == up
        stops = dict(zip((c.close_ms for c in bars), theirs.stop_distance, strict=True))
        assert all(e.stop_distance == stops[n] for n, e in mine)
        total += len(mine)
    assert total > 5


# ---- the others, by the words of the text -----------------------------------------------------


@pytest.mark.parametrize("timeframe", ["15m", "1h", "4h", "1d"])
def test_r1_shock_fade(timeframe: str) -> None:
    m = fine() if timeframe == "15m" else long()
    wanted = set()
    for coin in COINS:
        bars = candles(m, coin, timeframe)
        atr = indicators.atr_wilder(spot(bars), 14)
        for t in range(48, len(bars)):
            c, before = bars[t], atr[t - 1]
            assert before is not None
            loud = c.volume >= 3 * median([b.volume for b in bars[t - 48 : t]])
            if loud and c.open - c.close >= 3 * before:
                wanted.add((c.close_ms, coin, 1))
            if loud and c.close - c.open >= 3 * before:
                wanted.add((c.close_ms, coin, -1))
    found = said("R1", timeframe, m)
    assert entries(found) == wanted and (wanted or timeframe in ("4h", "1d"))
    assert not found.leaves


@pytest.mark.parametrize("timeframe", ["15m", "1h", "4h"])
def test_r4_sweep_and_reclaim(timeframe: str) -> None:
    m = fine() if timeframe == "15m" else long()
    wanted = set()
    for coin in COINS:
        bars, hourly = candles(m, coin, timeframe), candles(m, coin, "1h")
        atr = indicators.atr_wilder(spot(bars), 14)
        size = 2 * DAY // bd.STEP[timeframe]
        by_day: dict[int, list[bd.Candle]] = {}
        for h in hourly:
            by_day.setdefault(h.open_ms // DAY, []).append(h)
        for t in range(15, len(bars)):
            c, prior, room = bars[t], bars[t - 1], atr[t - 1]
            assert room is not None
            levels = []
            if yesterday := by_day.get(c.open_ms // DAY - 1):
                levels.append(yesterday)
            if t >= size:
                levels.append(bars[t - size : t])
            lows = [min(b.low for b in part) for part in levels]
            highs = [max(b.high for b in part) for part in levels]
            if any(prior.close > x > c.low >= x - room and c.close > x for x in lows):
                wanted.add((c.close_ms, coin, 1))
            if any(prior.close < x < c.high <= x + room and c.close < x for x in highs):
                wanted.add((c.close_ms, coin, -1))
    found = entries(said("R4", timeframe, m))
    assert found == wanted and len(wanted) > 20
    # Also at a day's last candle, where that day is finished at the same moment.
    assert timeframe == "4h" or any(now % DAY == 0 for now, _, _ in found)


def closes(m: bd.Market, coin: str) -> dict[int, Decimal]:
    assert m is long()
    return _closes(coin)


@cache
def _closes(coin: str) -> dict[int, Decimal]:
    return {c.close_ms: c.close for c in candles(long(), coin, "1h")}


def daily_atr(m: bd.Market, coin: str) -> dict[int, Decimal | None]:
    """By the moment at which the day is finished."""
    bars = candles(m, coin, "1d")
    values = indicators.atr_wilder(spot(bars), 14)
    return dict(zip((c.close_ms for c in bars), values, strict=True))


def at(hour: int, *, weekday: int | None = None) -> list[int]:
    days = range(START, START + 420 * DAY, DAY)
    return [
        day + hour * HOUR
        for day in days
        if weekday is None
        or datetime.fromtimestamp(day / 1000, UTC).weekday() == weekday
    ]


def test_d1_us_window() -> None:
    m, wanted = long(), {}
    for coin in COINS:
        atr = daily_atr(m, coin)
        opens = {c.open_ms: c.open for c in candles(m, coin, "1h")}
        for now in at(15):
            close, wide = closes(m, coin)[now], atr.get(now - 15 * HOUR)
            if wide is None:
                continue
            move = close / opens[now - 3 * HOUR] - 1
            if abs(move) >= D("0.5") * wide / close:
                wanted[now, coin, 1 if move > 0 else -1] = now + 12 * HOUR
    found = said("D1", bl.FIXED, m)
    assert {(n, e.coin, e.side): e.until for n, e in found.enters} == wanted
    assert {side for _, _, side in wanted} == {1, -1}


def moves(m: bd.Market, now: int, step: int) -> dict[str, Decimal]:
    found = {}
    for coin in COINS:
        tape = m.tape(coin, next(t for t, s in bd.STEP.items() if s == step))
        c = tape.candle(tape.index(now - step))
        found[coin] = c.close / c.open - 1
    return found


@pytest.mark.parametrize(
    ("timeframe", "least"), [("15m", "0.005"), ("1h", "0.01"), ("4h", "0.02")]
)
def test_m1_laggards(timeframe: str, least: str) -> None:
    m, step = (fine() if timeframe == "15m" else long()), bd.STEP[timeframe]
    wanted = set()
    for c in candles(m, "BTCUSDT", timeframe):
        found = moves(m, c.close_ms, step)
        b = found.pop("BTCUSDT")
        if b >= D(least):
            low = sorted((r, coin) for coin, r in found.items() if r <= b / 4)
            wanted |= {(c.close_ms, coin, 1, b) for _, coin in low[:2]}
        elif b <= -D(least):
            high = sorted((-r, coin) for coin, r in found.items() if r >= b / 4)
            wanted |= {(c.close_ms, coin, -1, -b) for _, coin in high[:2]}
    joined = tr.counts_from(m, BY_CODE["M1"], timeframe)["BTCUSDT"]
    assert joined == START + 15 * HOUR
    wanted = {w for w in wanted if w[0] >= joined}
    result = said("M1", timeframe, m).enters
    assert {(n, e.coin, e.side, e.pair_stop) for n, e in result} == wanted
    assert len(wanted) > 50 and {w[2] for w in wanted} == {1, -1}
    assert {e.hedge for _, e in result} == {"BTCUSDT"}


def test_m2_relative_overreaction() -> None:
    m, wanted = long(), set()
    for now in at(14)[1:]:
        back = {c: closes(m, c)[now] / closes(m, c)[now - DAY] - 1 for c in COINS}
        b = back.pop("BTCUSDT")
        for coin, r in back.items():
            if abs(b - r) >= D("0.08"):
                wanted.add((now, coin, 1 if r < b else -1, abs(b - r) / 2))
    found = said("M2", bl.FIXED, m).enters
    assert {(n, e.coin, e.side, e.pair_stop) for n, e in found} == wanted
    assert len(wanted) > 20 and {e.hedge for _, e in found} == {"BTCUSDT"}


def test_f1_crowding() -> None:
    m, wanted = long(), set()
    for coin in COINS:
        rates = dict(m.coins[coin].funding)
        for now in at(14)[1:]:
            three = [rates[now - h * HOUR] for h in (6, 14, 22)]
            mean = sum(three) / 3
            if mean <= D("-0.0004"):
                wanted.add((now, coin, 1))
            if mean >= D("0.0004"):
                wanted.add((now, coin, -1))
    assert entries(said("F1", bl.FIXED, m)) == wanted and len(wanted) > 100


def test_f1_at_the_line_and_with_a_settlement_missing() -> None:
    def says(rates: Mapping[int, str]) -> list[bl.Say]:
        one = sig.F1("ETHUSDT", bl.FIXED)
        for hour, rate in rates.items():
            one.funding(START + hour * HOUR, D(rate))
        c = bd.Candle(
            START + 37 * HOUR, START + 38 * HOUR, *(D(1),) * 5, taker_buy=None
        )
        return list(one.candle(c))

    assert says({16: "0.0003", 24: "0.0004", 32: "0.0005"}) == [
        bl.Enter("ETHUSDT", bl.SHORT)
    ]
    assert says({16: "0.0003", 24: "0.0004", 32: "0.0004999"}) == []
    assert says({8: "0.001", 24: "0.001", 32: "0.001"}) == []
    assert says({24: "-0.001", 32: "-0.001"}) == []


def test_u4_trend_with_volume() -> None:
    m, wanted, left = long(), set(), set()
    for coin in COINS:
        atr, last = daily_atr(m, coin), 0
        volume = {c.close_ms: c.volume for c in candles(m, coin, "1h")}
        for now in at(14, weekday=0)[4:]:
            change = closes(m, coin)[now] / closes(m, coin)[now - 28 * DAY] - 1

            def mean(days: int) -> Decimal:
                hours = range(24 * days)
                return sum(volume[now - h * HOUR] for h in hours) / D(days)  # noqa: B023

            side = (1 if change > 0 else -1) if mean(7) >= mean(28) else 0
            if last and side != last:
                left.add((now, coin, last))
            if side and side != last:
                wide = atr[now - 14 * HOUR]
                assert wide is not None
                wanted.add((now, coin, side, 3 * wide))
            last = side
    found = said("U4", bl.FIXED, m)
    assert {(n, e.coin, e.side, e.stop_distance) for n, e in found.enters} == wanted
    leaves = {(n, coin, s) for (coin, s), times in found.leaves.items() for n in times}
    assert leaves == left and len(wanted) > 40


def test_m3_strongest_and_weakest() -> None:
    m, wanted, left = long(), set(), set()
    group: dict[str, int] = {}
    for now in at(0, weekday=0)[5:]:
        # XS-28 skips the last day: the closes of Sunday 00:00 and 28 days before.
        change = {
            c: closes(m, c)[now - DAY] / closes(m, c)[now - 29 * DAY] - 1 for c in COINS
        }
        order = sorted(COINS, key=lambda c: change[c])
        new = dict.fromkeys(order[-2:], 1) | dict.fromkeys(order[:2], -1)
        wanted |= {(now, c, s) for c, s in new.items() if group.get(c) != s}
        left |= {(now, c, s) for c, s in group.items() if new.get(c) != s}
        group = new
    found = said("M3", bl.FIXED, m)
    assert entries(found) == wanted and len(wanted) > 60
    leaves = {(n, coin, s) for (coin, s), times in found.leaves.items() for n in times}
    assert leaves == left
    assert all(e.hedge is None for _, e in found.enters)


# ---- part 2 and addendum 1 ------------------------------------------------------------------------


REST = {signal.code: signal for signal in (*PART_2, *ADDENDUM_1)}
ALL = ("15m", "1h", "4h", "1d")
LENGTH = 100  # days of ``busy``


@cache
def busy() -> bd.Market:
    """15m candles for 100 days across both changes to summer time, with funding, the
    taker-buy volume and spot candles."""
    coins = {}
    for k, coin in enumerate(COINS):
        rng = random.Random(500 + k)
        quarters = rows(200 + k, Q, LENGTH * 96, 150, False)
        for row in quarters:  # calm and wild spells, so that quiet hours exist
            row[7] = str(int(int(row[5]) * rng.betavariate(6, 6)))
        for start in range(0, len(quarters), 4):
            if rng.random() < 0.35:
                _squeeze(quarters[start : start + 4])
        for row in quarters:  # large moves around the openings
            if 7 <= int(row[0]) % DAY // HOUR < 15 and rng.random() < 0.12:
                close = int(row[1]) + rng.choice((-1, 1)) * rng.randrange(600, 2_000)
                row[2] = str(max(int(row[2]), close))
                row[3] = str(min(int(row[3]), close))
                row[4] = str(close)
        hourly = hours_of(quarters)
        for j, row in enumerate(hourly):
            row[7] = str(sum(int(q[7]) for q in quarters[4 * j : 4 * j + 4]))
        spot = bd.Tape(coin, "1h")
        for row in hourly:
            o, h, low, c = (int(v) * 10**8 for v in row[1:5])
            volume = int(row[5]) * 10**6
            share = rng.betavariate(6, 6)
            spot.add(int(row[0]), (o, h, low, c, volume, int(volume * share)))
        rates = [
            (at, D(str(round(rng.gauss(0.0001, 0.0003), 6))))
            for at in range(START, START + LENGTH * DAY + 1, 8 * HOUR)
        ]
        extra = bd.Extra({}, spot)
        coins[coin] = bd.coin_data(coin, quarters, hourly, rates, extra)
    return bd.Market(coins, True, {}, frozenset({bd.TAKER, bd.SPOT}))


def _squeeze(part: list) -> None:
    """A flat hour: the price stays, and jumps back at the next candle."""
    price = int(part[0][1])
    for row in part:
        row[1:5] = [str(price), str(price + 8), str(price - 8), str(price)]


@cache
def heard(code: str, timeframe: str, name: str) -> tr.Said:
    m = {"busy": busy, "long": long}[name]()
    return tr.listen(m, [REST[code]], timeframe)[code]


class Sheet:
    """One coin's candles and every indicator over the whole list."""

    def __init__(self, m: bd.Market, coin: str, timeframe: str) -> None:
        self.bars = candles(m, coin, timeframe)
        self.by_open = {c.open_ms: t for t, c in enumerate(self.bars)}
        self.by_close = {c.close_ms: t for t, c in enumerate(self.bars)}
        plain = spot(self.bars)
        self.close = [c.close for c in self.bars]
        self.atr = indicators.atr_wilder(plain, 14)
        self.rsi = indicators.rsi_wilder(self.close, 14)
        self.adx = indicators.adx_wilder(plain, 14)
        self.band = indicators.bollinger(self.close, 20)
        self.plain = plain

    @cache  # noqa: B019
    def ema(self, period: int) -> list[Decimal | None]:
        return indicators.ema(self.close, period)

    def last(self, now: int) -> int | None:
        """The last candle that is closed at ``now``."""
        found = [t for close, t in self.by_close.items() if close <= now]
        return max(found) if found else None

    def usual(self, t: int) -> Decimal:
        return median([c.volume for c in self.bars[t - 48 : t]])


@cache
def sheet(name: str, coin: str, timeframe: str) -> Sheet:
    return Sheet({"busy": busy, "long": long}[name](), coin, timeframe)


def turn(before: Decimal, now: Decimal, line: Decimal) -> int:
    return 1 if before <= line < now else -1 if before >= line > now else 0


def t2(s: Sheet, t: int) -> int:
    x = [s.close[k] / s.close[k - 28] - 1 for k in (t - 1, t)]
    return turn(x[0], x[1], D(0))


def t3(s: Sheet, t: int) -> int:
    if not s.adx[t - 1] <= 25 < s.adx[t]:
        return 0
    up, down = directional(s, t)
    return 1 if up > down else -1 if up < down else 0


def directional(s: Sheet, t: int) -> tuple[Decimal, Decimal]:
    """Wilder's smoothed +DM and -DM from the start of the list."""
    ups, downs = [], []
    for k in range(1, t + 1):
        up = s.bars[k].high - s.bars[k - 1].high
        down = s.bars[k - 1].low - s.bars[k].low
        ups.append(up if up > max(down, 0) else D(0))
        downs.append(down if down > max(up, 0) else D(0))
    found = []
    for moves in (ups, downs):
        value = sum(moves[:14]) / D(14)
        for move in moves[14:]:
            value = (value * 13 + move) / 14
        found.append(value)
    return found[0], found[1]


def t5(s: Sheet, t: int) -> int:
    if s.rsi[t - 1] <= 70 < s.rsi[t]:
        return 1
    return -1 if s.rsi[t - 1] >= 30 > s.rsi[t] else 0


def b2(s: Sheet, t: int) -> int:
    widths = sorted((b[1] - b[2]) / b[0] for b in s.band[t - 120 : t])
    before = s.band[t - 1]
    if (before[1] - before[2]) / before[0] > widths[23]:
        return 0
    c, band = s.close[t], s.band[t]
    return 1 if c > band[1] else -1 if c < band[2] else 0


def b3(s: Sheet, t: int) -> int:
    c, p = s.bars[t], s.bars[t - 1]
    wide = c.high - c.low
    if wide < 2 * s.atr[t - 1]:
        return 0
    if 4 * (c.high - c.close) <= wide and c.close > p.high:
        return 1
    return -1 if 4 * (c.close - c.low) <= wide and c.close < p.low else 0


def b4(s: Sheet, t: int) -> int:
    sizes = [c.high - c.low for c in s.bars[t - 7 : t]]
    if sizes[-1] > min(sizes):
        return 0
    c, p = s.close[t], s.bars[t - 1]
    return 1 if c > p.high else -1 if c < p.low else 0


def p2(s: Sheet, t: int) -> int:
    a, b, c200 = s.ema(20), s.ema(50), s.ema(200)
    c = s.bars[t]
    if s.adx[t] < 25:
        return 0
    before = range(t - 5, t)
    clear = all(s.bars[k].low > a[k] for k in before)
    if clear and a[t] > b[t] > c200[t] and c.low <= a[t] < c.close and c.close > c.open:
        return 1
    clear = all(s.bars[k].high < a[k] for k in before)
    if (
        clear
        and a[t] < b[t] < c200[t]
        and c.high >= a[t] > c.close
        and c.close < c.open
    ):
        return -1
    return 0


def r3(s: Sheet, t: int) -> int:
    if s.adx[t] >= 20:
        return 0
    if s.close[t] < s.band[t][2] and s.rsi[t] < 30:
        return 1
    return -1 if s.close[t] > s.band[t][1] and s.rsi[t] > 70 else 0


def r5(s: Sheet, t: int) -> int:
    steps = [s.close[k] - s.close[k - 1] for k in range(t - 4, t + 1)]
    if all(x < 0 for x in steps) and s.rsi[t] < 25:
        return 1
    return -1 if all(x > 0 for x in steps) and s.rsi[t] > 75 else 0


def r6(s: Sheet, t: int) -> int:
    c = s.bars[t]
    return int(
        s.close[t - 1] - c.close >= 2 * s.atr[t - 1]
        and c.volume == max(b.volume for b in s.bars[t - 19 : t + 1])
        and 4 * (c.close - c.low) >= c.high - c.low
    )


def u1(s: Sheet, t: int) -> int:
    c, before = s.bars[t], s.atr[t - 1]
    body, wide = c.close - c.open, c.high - c.low
    if c.volume < 3 * s.usual(t) or not before <= abs(body) < 3 * before:
        return 0
    if body > 0:
        return int(4 * (c.high - c.close) <= wide)
    return -int(4 * (c.close - c.low) <= wide)


def u2(s: Sheet, t: int) -> int:
    obv = [D(0)]
    for k in range(t - 18, t + 1):  # only its differences matter
        step = s.close[k] - s.close[k - 1]
        volume = s.bars[k].volume
        obv.append(obv[-1] + (volume if step > 0 else -volume if step < 0 else 0))
    if s.close[t] == max(s.close[t - 19 : t + 1]) and obv[-1] < max(obv[:-1]):
        return -1
    lowest = s.close[t] == min(s.close[t - 19 : t + 1])
    return 1 if lowest and obv[-1] > min(obv[:-1]) else 0


def u3(s: Sheet, t: int) -> int:
    c = s.bars[t]
    assert c.taker_buy is not None
    if c.volume < D("1.5") * s.usual(t):
        return 0
    share = c.taker_buy / c.volume
    return 1 if share >= D("0.6") else -1 if share <= D("0.4") else 0


def u5(s: Sheet, t: int, weak: bool = False) -> int:
    c = s.bars[t]
    assert c.taker_buy is not None and c.spot_share is not None
    side = 1 if c.close > c.open else -1
    if abs(c.close - c.open) < s.atr[t - 1]:
        return 0
    lean = side * (c.taker_buy / c.volume - D("0.5"))
    other = side * (c.spot_share - D("0.5"))
    spot_says = other < 0 if weak else other >= D("0.05")
    return side if lean >= D("0.05") and spot_says else 0


def b1(s: Sheet, t: int) -> int:
    window = s.bars[t - 48 : t]
    if s.close[t] > max(c.high for c in window):
        return 1
    return -1 if s.close[t] < min(c.low for c in window) else 0


def c1(s: Sheet, t: int) -> int:
    side = b1(s, t)
    fits = side * (s.close[t] - s.ema(200)[t]) > 0
    return side if fits and s.bars[t].volume >= D("1.5") * s.usual(t) else 0


def t8(s: Sheet, t: int) -> int:
    def state(k: int) -> int:
        a, b = s.ema(20)[k] - s.ema(50)[k], s.ema(40)[k] - (s.ema(100)[k] or 0)
        return 1 if a > 0 and b > 0 else -1 if a < 0 and b < 0 else 0

    now = state(t)
    return now if t == 99 or now != state(t - 1) else 0


# The rule, the first candle that can say something, the market.
BY_ONE_LIST = {
    "T2": (t2, 29, "long", ALL[1:]),
    "T3": (t3, 28, "busy", ("1h", "4h", "1d")),
    "T5": (t5, 15, "long", ALL[1:]),
    "B2": (b2, 139, "long", ALL[1:]),
    "B3": (b3, 15, "long", ALL[1:]),
    "B4": (b4, 7, "long", ALL[1:]),
    "P2": (p2, 199, "long", ALL[1:]),
    "R3": (r3, 27, "long", ALL[1:]),
    "R5": (r5, 14, "long", ALL[1:]),
    "R6": (r6, 19, "long", ("1d",)),
    "U1": (u1, 48, "long", ALL[1:]),
    "U2": (u2, 19, "long", ALL[1:]),
    "U3": (u3, 48, "busy", ALL[:3]),
    "U5": (u5, 15, "busy", ("1h", "4h")),
    "U5c": (lambda s, t: u5(s, t, weak=True), 15, "busy", ("1h", "4h")),
    "C1": (c1, 199, "long", ("1h", "4h")),
    "T8": (t8, 99, "long", ("1d",)),
}


@pytest.mark.parametrize("code", BY_ONE_LIST)
def test_a_rule_on_one_list_of_candles(code: str) -> None:
    rule, first, name, timeframes = BY_ONE_LIST[code]
    m = {"busy": busy, "long": long}[name]()
    total = 0
    for timeframe in timeframes:
        joined = tr.counts_from(m, REST[code], timeframe)
        wanted = set()
        for coin in COINS:
            s = sheet(name, coin, timeframe)
            for t in range(first, len(s.bars)):
                now = s.bars[t].close_ms
                if now >= joined[coin] and (side := rule(s, t)):
                    wanted.add((now, coin, side))
            assert joined[coin] >= s.bars[first].close_ms
        assert entries(heard(code, timeframe, name)) == wanted, timeframe
        total += len(wanted)
    assert total > 10 or code == "R6"


def test_r6_capitulation_day() -> None:
    def says(close: int = 700, volume: int = 500, low: int = 600) -> list[bl.Say]:
        one = part2.R6("BTCUSDT", "1d")
        prices = (D(1000), D(1020), D(980), D(1000))
        for k in range(25):
            day = bd.Candle(k * DAY, (k + 1) * DAY, *prices, D(100 + k), None)
            assert list(one.candle(day)) == []
        last = (D(1000), D(1000), D(low), D(close), D(volume), None)
        return list(one.candle(bd.Candle(25 * DAY, 26 * DAY, *last)))

    assert says() == [bl.Enter("BTCUSDT", bl.LONG)]
    assert says(close=699) == []  # in the lowest quarter of its range
    assert says(volume=123) == []  # not the highest volume of 20 days
    assert says(close=921, low=900) == []  # under 2x ATR, which is 40
    assert says(close=920, low=850) == [bl.Enter("BTCUSDT", bl.LONG)]


@pytest.mark.parametrize(
    ("code", "spot_share"), [("U3", "0.6"), ("U5", "0.6"), ("U5c", "0.4")]
)
def test_no_taker_buy_value_no_signal(code: str, spot_share: str) -> None:
    """The same candle fires with the value and stays silent without it."""

    def says(taker: Decimal | None) -> list[bl.Say]:
        one = REST[code].formula("ETHUSDT", "1h")
        assert isinstance(one, bl.OneCoin)
        calm = (D(1000), D(1005), D(995), D(1000), D(100), D(50), D("0.5"))
        for k in range(60):
            candle = bd.Candle(START + k * HOUR, START + (k + 1) * HOUR, *calm)
            assert not list(one.candle(candle) or ())
        last = (D(1000), D(1100), D(1000), D(1100), D(200), taker, D(spot_share))
        at_60 = bd.Candle(START + 60 * HOUR, START + 61 * HOUR, *last)
        return list(one.candle(at_60) or ())

    assert says(D(140)) == [bl.Enter("ETHUSDT", bl.LONG)]
    assert says(None) == []


def test_the_own_exits_of_part_2() -> None:
    for coin in COINS[:3]:
        s = sheet("long", coin, "1h")
        closes_at = [c.close_ms for c in s.bars]
        found = heard("T2", "1h", "long").leaves
        change = [s.close[t] / s.close[t - 28] - 1 for t in range(28, len(s.bars))]
        assert found[coin, 1] == [
            now for now, x in zip(closes_at[28:], change, strict=True) if x <= 0
        ]
        found = heard("T5", "1h", "long").leaves
        assert found[coin, -1] == [
            now for now, x in zip(closes_at, s.rsi, strict=True) if x and x > 50
        ]
        r3s = heard("R3", "1h", "long")
        assert r3s.leaves[coin, 1] == [
            now
            for now, x, band in zip(closes_at, s.close, s.band, strict=True)
            if band and x >= band[0]
        ]
        for now, e in r3s.enters:
            if e.coin == coin:
                assert e.stop_distance == D("1.5") * s.atr[s.by_close[now]]
        found = heard("T8", "1d", "long")
        days = {now: e.side for now, e in found.enters if e.coin == coin}
        ends = sorted(
            found.leaves.get((coin, 1), []) + found.leaves.get((coin, -1), [])
        )
        assert all(any(end > start for end in ends) for start in sorted(days)[:-1])


def side_above(s: Sheet, line: Decimal, close: Decimal) -> int:
    return 1 if close > line else -1 if close < line else 0


@pytest.mark.parametrize("timeframe", ["15m", "1h"])
def test_t4_three_timeframes(timeframe: str) -> None:
    higher = {"15m": ("1h", "4h"), "1h": ("4h", "1d")}[timeframe]
    wanted = set()
    joined = tr.counts_from(busy(), REST["T4"], timeframe)
    for coin in COINS:
        s = sheet("busy", coin, timeframe)
        uppers = [sheet("busy", coin, name) for name in higher]
        last = None
        for t in range(49, len(s.bars)):
            now, close = s.bars[t].close_ms, s.close[t]
            lines = [s.ema(50)[t]]
            for upper in uppers:
                k = (now - upper.bars[0].close_ms) // bd.STEP[
                    "1h"
                    if upper is uppers[0] and timeframe == "15m"
                    else higher[uppers.index(upper)]
                ]
                lines.append(upper.ema(50)[k] if k >= 0 else None)
            if None in lines:
                continue
            says = {side_above(s, line, close) for line in lines}
            side = says.pop() if len(says) == 1 else 0
            if side and last is not None and side != last and now >= joined[coin]:
                wanted.add((now, coin, side))
            last = side
    assert entries(heard("T4", timeframe, "busy")) == wanted and len(wanted) > 20


def daily_sides(name: str, coin: str) -> dict[int, int]:
    """By the moment a day is finished: EMA20 against EMA50."""
    s = sheet(name, coin, "1d")
    return {
        c.close_ms: side_above(s, b, a)
        for c, a, b in zip(s.bars, s.ema(20), s.ema(50), strict=True)
        if a is not None and b is not None
    }


@pytest.mark.parametrize("timeframe", ["15m", "1h"])
def test_p3_turn_with_the_daily_trend(timeframe: str) -> None:
    wanted = set()
    for coin in COINS:
        s, day = sheet("busy", coin, timeframe), sheet("busy", coin, "1d")
        sides = daily_sides("busy", coin)
        for t in range(27, len(s.bars)):
            now = s.bars[t].close_ms
            midnight = now - now % DAY
            if midnight not in sides:
                continue
            k = day.by_close[midnight]
            line, close = day.ema(50)[k], day.close[k]
            gap = [s.close[j] - s.ema(20)[j] for j in (t - 1, t)]
            before = s.rsi[t - 12 : t]
            if sides[midnight] == 1 and close > line and min(before) < 40:
                if gap[0] <= 0 < gap[1]:
                    wanted.add((now, coin, 1))
            if sides[midnight] == -1 and close < line and max(before) > 60:
                if gap[0] >= 0 > gap[1]:
                    wanted.add((now, coin, -1))
    assert entries(heard("P3", timeframe, "busy")) == wanted and len(wanted) > 20


@pytest.mark.parametrize(
    ("code", "timeframe", "days"),
    [("L1", "15m", 1), ("L1", "1h", 1), ("L3", "1h", 7), ("L3", "4h", 7)],
)
def test_l1_and_l3_first_close_beyond_the_last_period(
    code: str, timeframe: str, days: int
) -> None:
    wanted = set()
    for coin in COINS:
        s = sheet("busy", coin, timeframe)
        periods: dict[int, list[bd.Candle]] = {}
        for c in s.bars:  # START is a Monday
            periods.setdefault((c.open_ms - START) // (days * DAY), []).append(c)
        for k, part in periods.items():
            if k == 0:
                continue
            high = max(c.high for c in periods[k - 1])
            low = min(c.low for c in periods[k - 1])
            up = [c for c in part if c.close > high][:1]
            down = [c for c in part if c.close < low][:1]
            wanted |= {(c.close_ms, coin, 1) for c in up}
            wanted |= {(c.close_ms, coin, -1) for c in down}
    assert entries(heard(code, timeframe, "busy")) == wanted and len(wanted) > 40


@pytest.mark.parametrize("timeframe", ["15m", "1h", "4h"])
def test_l4_break_and_retest(timeframe: str) -> None:
    wanted = set()
    joined = tr.counts_from(busy(), REST["L4"], timeframe)
    for coin in COINS:
        s = sheet("busy", coin, timeframe)
        for t in range(48, len(s.bars)):
            side = b1(s, t)
            if not side:
                continue
            window = s.bars[t - 48 : t]
            level = (
                max(c.high for c in window) if side > 0 else min(c.low for c in window)
            )
            for k in range(t + 1, min(t + 13, len(s.bars))):
                c = s.bars[k]
                if side * (c.close - level) < 0:
                    break
                near = c.low if side > 0 else c.high
                if (
                    side * (near - level) <= s.atr[k] / 4
                    and side * (c.close - level) > 0
                    and side * (c.close - c.open) > 0
                ):
                    if c.close_ms >= joined[coin]:
                        wanted.add((c.close_ms, coin, side))
                    break
    assert entries(heard("L4", timeframe, "busy")) == wanted and len(wanted) > 20


def test_l5_value_area() -> None:
    from trading_platform_api.practice_signals import rules

    # The way of growing the area is the platform's: same rows, same answer.
    day = candles(busy(), "BTCUSDT", "15m")[:96]
    val, vah = part2.value_area(day)
    row = day[0].open * D("0.0002")
    volumes: dict[int, Decimal] = {}
    for c in day:
        first, last = int(c.low // row), int(c.high // row)
        for index in range(first, last + 1):
            share = c.volume / (last - first + 1)
            volumes[index] = volumes.get(index, D(0)) + share
    held = sum(v for k, v in volumes.items() if val <= k * row < vah)
    assert D("0.7") * sum(volumes.values()) <= held + D("1e-15")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rules, "decimal_row", lambda price: row)
        bars = [
            rules.Bar(
                datetime.fromtimestamp(c.open_ms / 1000, UTC),
                c.open,
                c.high,
                c.low,
                c.close,
                c.volume,
                D(0),
            )
            for c in day
        ]
        theirs = rules.volume_profile(bars)
    assert (theirs.val, theirs.vah) == (val, vah)
    total = 0
    for timeframe in ("15m", "1h"):
        wanted = {}
        for coin in COINS:
            s, quarters = (
                sheet("busy", coin, timeframe),
                sheet("busy", coin, "15m").bars,
            )
            atr = daily_atr_of(busy(), coin)
            size = DAY // bd.STEP[timeframe]
            for d in range(15, LENGTH):
                low, high = part2.value_area(quarters[96 * (d - 1) : 96 * d])
                today = s.bars[size * d : size * (d + 1)]
                side = 1 if today[0].open < low else -1 if today[0].open > high else 0
                inside = [low <= c.close <= high for c in today]
                pair = [k for k in range(1, size) if inside[k - 1] and inside[k]][:1]
                if not side or not pair:
                    continue
                c = today[pair[0]]
                wide = atr[c.close_ms - c.close_ms % DAY]
                near, far = (low, high) if side > 0 else (high, low)
                assert wide is not None
                if side * (far / c.close - 1) >= D("0.015"):
                    stop = near - side * wide / 4
                    wanted[c.close_ms, coin, side] = (stop, far)
        found = heard("L5", timeframe, "busy").enters
        assert {(n, e.coin, e.side): (e.stop, e.target) for n, e in found} == wanted
        total += len(wanted)
    assert total > 10


def daily_atr_of(m: bd.Market, coin: str) -> dict[int, Decimal | None]:
    bars = candles(m, coin, "1d")
    values = indicators.atr_wilder(spot(bars), 14)
    return dict(zip((c.close_ms for c in bars), values, strict=True))


def test_d2_asia_range() -> None:
    wanted = set()
    for coin in COINS:
        bars = sheet("busy", coin, "15m").bars
        for d in range(1, LENGTH):
            day = bars[96 * d : 96 * (d + 1)]
            high = max(c.high for c in day[:28])
            low = min(c.low for c in day[:28])
            out = [c for c in day[28:48] if not low <= c.close <= high][:1]
            wanted |= {(c.close_ms, coin, 1 if c.close > high else -1) for c in out}
    assert entries(heard("D2", "15m", "busy")) == wanted and len(wanted) > 100


def test_d3_weekend_move() -> None:
    m, wanted = long(), set()
    for coin in COINS:
        atr, close = daily_atr(m, coin), closes(m, coin)
        for monday in at(3, weekday=0)[3:]:
            move = close[monday] / close[monday - 54 * HOUR] - 1
            wide = atr[monday - 3 * HOUR]
            assert wide is not None
            if abs(move) >= wide / close[monday]:
                wanted.add((monday, coin, -1 if move > 0 else 1))
    assert entries(heard("D3", bl.FIXED, "long")) == wanted and len(wanted) > 20


def starts(city: str, hour: int, minute: int) -> list[int]:
    """The same local time on every day of ``busy``, from the time-zone files."""
    zone = zoneinfo.ZoneInfo(city) if city != "UTC" else UTC
    first = datetime(2022, 1, 3, hour, minute, tzinfo=zone)
    found = []
    for d in range(LENGTH):
        there = first.replace(tzinfo=None) + timedelta(days=d)
        found.append(int(there.replace(tzinfo=zone).timestamp()) * 1000)
    return found


@pytest.mark.parametrize(
    ("code", "city", "hour", "minute"),
    [
        ("D4a", "UTC", 0, 0),
        ("D4b", "UTC", 13, 30),
        ("D4c", "America/New_York", 9, 30),
    ],
)
def test_d4_quiet_opening_hour(code: str, city: str, hour: int, minute: int) -> None:
    wanted = {}
    for coin in COINS:
        s = sheet("busy", coin, "15m")
        begins = starts(city, hour, minute)
        sizes = []
        for d, begin in enumerate(begins):
            t = s.by_open.get(begin)
            if t is None:
                continue
            part = s.bars[t : t + 4]
            high, low = max(c.high for c in part), min(c.low for c in part)
            sizes.append(high - low)
            if d < 20 or 2 * (high - low) > median(sizes[d - 20 : d]):
                continue
            until = begin + 13 * HOUR
            after = [c for c in s.bars[t + 4 : t + 52] if not low <= c.close <= high][
                :1
            ]
            for c in after:
                side = 1 if c.close > high else -1
                edge, stop = (high, low) if side > 0 else (low, high)
                target = edge + side * (high - low)
                wanted[c.close_ms, coin, side] = (stop, target, until)
    found = heard(code, "15m", "busy").enters
    assert {
        (n, e.coin, e.side): (e.stop, e.target, e.until) for n, e in found
    } == wanted
    assert len(wanted) > 50


@pytest.mark.parametrize(
    ("code", "city", "hour", "minute", "candles_long"),
    [
        ("D5", "Europe/London", 8, 0, 2),
        ("D6", "America/New_York", 9, 30, 2),
        ("D7", "America/New_York", 8, 30, 1),
    ],
)
def test_opening_drives_in_local_time(
    code: str, city: str, hour: int, minute: int, candles_long: int
) -> None:
    wanted = set()
    for coin in COINS:
        s, atr = sheet("busy", coin, "15m"), daily_atr_of(busy(), coin)
        for d, begin in enumerate(starts(city, hour, minute)):
            wide = atr.get(begin - begin % DAY)
            if d % 7 >= 5 or wide is None:  # START is a Monday
                continue
            t = s.by_open[begin]
            last = s.bars[t + candles_long - 1]
            move = last.close / s.bars[t].open - 1
            if abs(move) >= wide / last.close / 4:
                wanted.add((last.close_ms, coin, 1 if move > 0 else -1))
    assert entries(heard(code, "15m", "busy")) == wanted and len(wanted) > 20


@pytest.mark.parametrize(("code", "weekday"), [("D8", 4), ("D8c", 3)])
def test_d8_options_expiry(code: str, weekday: int) -> None:
    s, wanted = sheet("busy", "BTCUSDT", "15m"), {}
    for d in range(weekday, LENGTH, 7):
        t = s.by_open[START + d * DAY + 7 * HOUR + 2 * Q]
        now = s.bars[t + 1].close_ms
        move = s.close[t + 1] / s.bars[t].open - 1
        if abs(move) >= D("0.002"):
            # In at 08:15, out one hour later.
            wanted[now, "BTCUSDT", -1 if move > 0 else 1] = now + Q + HOUR
    found = heard(code, "15m", "busy").enters
    assert {(n, e.coin, e.side): e.until for n, e in found} == wanted
    assert len(wanted) > 2


def mean_funding(m: bd.Market, coin: str, now: int) -> Decimal | None:
    last = [rate for when, rate in m.coins[coin].funding if when <= now][-3:]
    return sum(last) / 3 if len(last) == 3 else None


def test_f2_trend_with_funding() -> None:
    m, wanted = long(), set()
    for coin in COINS:
        close, last = closes(m, coin), 0
        rates = dict(m.coins[coin].funding)
        for now in at(14)[28:]:
            change = close[now] / close[now - 28 * DAY] - 1
            mean = sum(rates[now - h * HOUR] for h in (6, 14, 22)) / 3
            side = 1 if change > 0 and mean <= 0 else 0
            if change < 0 and mean >= D("0.0003"):
                side = -1
            if side and side != last:
                wanted.add((now, coin, side))
            last = side
    assert entries(heard("F2", bl.FIXED, "long")) == wanted and len(wanted) > 30


def test_the_count_for_f2_has_no_outcome_and_is_right() -> None:
    m, wanted = long(), {}
    for coin in COINS:
        close, rates = closes(m, coin), dict(m.coins[coin].funding)
        pairs = {"buys": [0, 0], "sells": [0, 0]}
        for now in at(14)[28:]:
            change = close[now] / close[now - 28 * DAY] - 1
            mean = sum(rates[now - h * HOUR] for h in (6, 14, 22)) / 3
            if not change:
                continue
            side = "buys" if change > 0 else "sells"
            pairs[side][0] += 1
            pairs[side][1] += mean <= 0 if change > 0 else mean >= D("0.0003")
        wanted[coin] = pairs
    found = broad_counts.count(m)
    assert found["coins"] == wanted
    total = found["total"]
    assert total["buys"][0] > total["buys"][1] > 0
    text = broad_counts.to_markdown({**found, "code_commit": "c" * 40}, "d")
    assert f"{total['sells'][1]:,}" in text and "No outcome" in text
    half = {
        "coins": {},
        "total": {"buys": [10, 5], "sells": [10, 6]},
        "code_commit": "",
    }
    text = broad_counts.to_markdown(half, "d")
    assert "buys: 50.0%, not above half" in text and "sells: 60.0%, ABOVE half" in text


@pytest.mark.parametrize("timeframe", ["1h", "4h"])
def test_c2_pullback_with_funding(timeframe: str) -> None:
    wanted = set()
    for coin in COINS:
        s = sheet("busy", coin, timeframe)
        for t in range(199, len(s.bars)):
            if side := p2(s, t):
                mean = mean_funding(busy(), coin, s.bars[t].close_ms)
                assert mean is not None
                if mean <= D("0.0002") if side > 0 else mean >= 0:
                    wanted.add((s.bars[t].close_ms, coin, side))
    assert entries(heard("C2", timeframe, "busy")) == wanted
    assert wanted or timeframe == "4h"


@pytest.mark.parametrize("code", ["C3", "R7"])
def test_c3_and_r7_follow_the_daily_trend(code: str) -> None:
    base, total = {"C3": "R1", "R7": "R4"}[code], 0
    for timeframe in ("15m", "1h", "4h"):
        joined = tr.counts_from(busy(), REST[code], timeframe)
        wanted = set()
        for now, coin, side in entries(said(base, timeframe, busy())):
            if now >= joined[coin]:
                if daily_sides("busy", coin)[now - now % DAY] == side:
                    wanted.add((now, coin, side))
        assert entries(heard(code, timeframe, "busy")) == wanted
        total += len(wanted)
    assert total > 10
    assert all(e.stop_distance is None for _, e in heard(code, "15m", "busy").enters)


@pytest.mark.parametrize(
    ("timeframe", "higher"), [("15m", "1h"), ("1h", "4h"), ("4h", "1d")]
)
def test_c4_squeeze_with_the_higher_timeframe(timeframe: str, higher: str) -> None:
    wanted = set()
    for coin in COINS:
        s, upper = sheet("busy", coin, timeframe), sheet("busy", coin, higher)
        for t in range(139, len(s.bars)):
            if side := b2(s, t):
                now = s.bars[t].close_ms
                k = (now - upper.bars[0].close_ms) // bd.STEP[higher]
                line = upper.ema(50)[k] if k >= 0 else None
                if line is not None and side_above(s, line, s.close[t]) == side:
                    wanted.add((now, coin, side))
    assert entries(heard("C4", timeframe, "busy")) == wanted
    assert wanted or timeframe == "4h"


@pytest.mark.parametrize("timeframe", ["1h", "4h"])
def test_m6_break_with_company(timeframe: str) -> None:
    broke = {
        coin: {
            c.close_ms: b1(sheet("long", coin, timeframe), t)
            for t, c in enumerate(sheet("long", coin, timeframe).bars)
            if t >= 48
        }
        for coin in COINS
    }
    step, wanted = bd.STEP[timeframe], set()
    for coin in COINS:
        for now, side in broke[coin].items():
            others = sum(
                any(broke[o].get(now - k * step) == side for k in range(6))
                for o in COINS
                if o != coin
            )
            if side and others >= 4:
                wanted.add((now, coin, side))
    assert entries(heard("M6", timeframe, "long")) == wanted and wanted


def two_and_two(values: Mapping[str, Decimal]) -> dict[str, int]:
    order = sorted(values, key=lambda coin: values[coin])
    return dict.fromkeys(order[-2:], 1) | dict.fromkeys(order[:2], -1)


def test_m4_and_m5_are_plain_groups_and_not_hedged() -> None:
    m, wanted, group = long(), set(), {}
    for now in at(14, weekday=0)[1:]:
        new = two_and_two(
            {c: closes(m, c)[now] / closes(m, c)[now - 7 * DAY] for c in COINS}
        )
        wanted |= {(now, c, s) for c, s in new.items() if group.get(c) != s}
        group = new
    found = heard("M4", bl.FIXED, "long")
    assert entries(found) == wanted and len(wanted) > 60 and found.leaves
    assert all(e.hedge is None for _, e in found.enters)
    wanted = set()
    for now in at(14)[1:]:
        new = two_and_two(
            {c: closes(m, c)[now] / closes(m, c)[now - DAY] for c in COINS}
        )
        wanted |= {(now, c, -s) for c, s in new.items()}  # against the move
    found = heard("M5", bl.FIXED, "long")
    assert entries(found) == wanted and not found.leaves
    assert all(e.hedge is None for _, e in found.enters)


def test_t6_and_t7_the_path_and_its_control() -> None:
    m = long()
    for code, least in (("T6", 10), ("T7", 0)):
        wanted, left = set(), set()
        for coin in COINS:
            days, last = [c.close for c in candles(m, coin, "1d")], 0
            for now in at(14, weekday=0)[3:]:
                part = days[(now - START) // DAY - 15 : (now - START) // DAY]
                ups = sum(b > a for a, b in zip(part, part[1:], strict=False))
                downs = sum(b < a for a, b in zip(part, part[1:], strict=False))
                side = 1 if part[-1] > part[0] and ups >= least else 0
                if part[-1] < part[0] and downs >= least:
                    side = -1
                if side and side != last:
                    wanted.add((now, coin, side))
                if last and side != last:
                    left.add((now, coin, last))
                last = side
        found = heard(code, bl.FIXED, "long")
        assert entries(found) == wanted and len(wanted) > 10
        assert {(n, c, s) for (c, s), ns in found.leaves.items() for n in ns} == left


def test_m7_trend_score() -> None:
    m, wanted, group = long(), set(), {}
    volume = {c: {x.close_ms: x.volume for x in candles(m, c, "1h")} for c in COINS}
    days = {c: [x.close for x in candles(m, c, "1d")] for c in COINS}

    def mean(coin: str, now: int, count: int) -> Decimal:
        return sum(volume[coin][now - h * HOUR] for h in range(24 * count)) / D(count)

    for now in at(14, weekday=0)[8:]:
        d = (now - START) // DAY
        columns = []
        for back in (7, 14, 28):
            columns.append(
                {c: closes(m, c)[now] / closes(m, c)[now - back * DAY] for c in COINS}
            )
        for size in (20, 50):
            columns.append(
                {
                    c: closes(m, c)[now] / sum(days[c][d - size : d]) * size
                    for c in COINS
                }
            )
        columns.append({c: mean(c, now, 7) / mean(c, now, 28) for c in COINS})
        total = dict.fromkeys(COINS, D(0))
        for column in columns:
            for place, coin in enumerate(sorted(COINS, key=lambda c: column[c])):  # noqa: B023
                total[coin] += place
        # Equal sums: the first name for a long, the last one for a short.
        names = sorted(COINS)
        top = sorted(names, key=lambda c: -total[c])[:2]  # noqa: B023
        low = sorted(names[::-1], key=lambda c: total[c])[:2]  # noqa: B023
        new = dict.fromkeys(top, 1) | dict.fromkeys(low, -1)
        wanted |= {(now, c, s) for c, s in new.items() if group.get(c) != s}
        group = new
    assert entries(heard("M7", bl.FIXED, "long")) == wanted and len(wanted) > 40
    assert part3.ranks({"a": D(1), "b": D(3), "c": D(1)}) == {
        "a": D("1.5"),
        "b": D(3),
        "c": D("1.5"),
    }


def test_the_rest_of_the_library_is_the_table_of_the_texts() -> None:
    names = "T2 T3 T4 T5 B2 B3 B4 P2 P3 R3 R5 R6 U1 U2 U3 L1 L3 L4 L5 D2 D3 D4a D4b"
    assert [s.code for s in PART_2] == f"{names} F2 M4 M5 M6 C1 C2 C3 C4".split()
    names = "T6 T7 T8 U5 U5c R7 D4c D5 D6 D7 D8 D8c M7"
    assert [s.code for s in ADDENDUM_1] == names.split()
    assert len(LIBRARY) == 56 and len({s.code for s in LIBRARY}) == 56

    def units(signals: Any) -> int:
        return sum(len(s.timeframes) for s in signals)

    assert units(sig.PART_1 + PART_2) == 109 and units(LIBRARY) == 126
    barred = sum(s.control or t in s.comparison for s in LIBRARY for t in s.timeframes)
    assert (barred, 126 - barred) == (27, 99)
    assert {s.code for s in LIBRARY if s.control} == {"T7", "U5c", "D8c"}
    assert {s.code for s in LIBRARY if s.long_trend} == set(
        "T1 T2 T6 T7 T8 U4 M3 M4 M7".split()
    )
    assert {s.code: s.coin for s in LIBRARY if s.coin} == {
        "D8": "BTCUSDT",
        "D8c": "BTCUSDT",
    }
    assert {s.code: s.needs for s in LIBRARY if s.needs} == {
        "U3": (bd.TAKER,),
        "U5": (bd.TAKER, bd.SPOT),
        "U5c": (bd.TAKER, bd.SPOT),
    }
    assert {s.code: s.defaults for s in PART_2 + ADDENDUM_1 if s.defaults} == {
        "L3": {"1h": 48, "4h": 48},
        "D3": {bl.FIXED: 24},
        "M5": {bl.FIXED: 24},
    }
    assert "fixed 13:30 UTC window" in REST["D4b"].name
    own = {s.code: s.own_exit.own_stop for s in PART_2 + ADDENDUM_1 if s.own_exit}
    assert {c for c, stop in own.items() if stop} == {"R3", "L5", "D4a", "D4b", "D4c"}
    assert {c for c, stop in own.items() if not stop} == set(
        "T2 T5 M4 T6 T7 T8 D8 D8c M7".split()
    )


@pytest.mark.parametrize(
    "code", "T2 T3 T4 T5 B2 B3 B4 P2 P3 R3 R5 U1 U2 L1 L3 L4 C1 C3 C4 T8 R7".split()
)
def test_a_short_of_the_rest_is_the_mirror_of_a_long(code: str) -> None:
    timeframe = "1d" if code == "T8" else "1h"
    up = tr.listen(long(), [REST[code]], timeframe)[code]
    down = tr.listen(long(True), [REST[code]], timeframe)[code]
    if code in ("T2", "B2", "C4", "R3"):
        # A return and a band width are not mirrored exactly by turning prices round.
        both = entries(up) & {(n, c, -s) for n, c, s in entries(down)}
        assert len(both) > 0.6 * len(entries(up)) > 0
        return
    assert entries(up) == {(n, c, -s) for n, c, s in entries(down)}
    assert {s for _, _, s in entries(up)} == {1, -1} or code in ("C3", "T8")


def test_the_rest_does_not_look_ahead_and_joins_in_time() -> None:
    whole, cut = busy(), START + 90 * DAY + 7 * HOUR
    coins = {}
    for coin, data in whole.coins.items():
        quarters, hourly = (
            [
                [str(c.open_ms), str(c.open), str(c.high), str(c.low), str(c.close)]
                + [str(c.volume), "0", str(c.taker_buy)]
                for c in candles(whole, coin, name)
                if c.close_ms <= cut
            ]
            for name in ("15m", "1h")
        )
        tape, other = bd.Tape(coin, "1h"), data.tapes["1h"].spot
        assert other is not None
        for i in range(len(hourly)):
            columns = (other.open, other.high, other.low, other.close)
            prices = [column[i] for column in columns]
            tape.add(other.time(i), (*prices, other.volume[i], other.taker[i]))  # type: ignore[arg-type]
        rates = [(when, rate) for when, rate in data.funding if when <= cut]
        extra = bd.Extra({}, tape)
        coins[coin] = bd.coin_data(coin, quarters, hourly, rates, extra)
    part = bd.Market(coins, True, {}, whole.has)
    signals = [*REST.values()]
    spoke = set()
    for timeframe in bl.TIMEFRAMES:
        a = tr.listen(whole, signals, timeframe)
        b = tr.listen(part, signals, timeframe)
        bare = [replace(s, warm_up={bl.OWN: 1}) for s in signals]
        early = tr.listen(part, bare, timeframe)
        for code in a:
            assert [e for e in a[code].enters if e[0] <= cut] == b[code].enters
            joined = tr.counts_from(whole, REST[code], timeframe)
            assert all(now >= joined[e.coin] for now, e in early[code].enters), code
            if a[code].enters:
                spoke.add(code)
    assert set(REST) - spoke <= {"R6", "D3", "F2", "M6"}
