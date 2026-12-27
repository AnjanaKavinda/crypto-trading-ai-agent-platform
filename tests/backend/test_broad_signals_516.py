"""`broad-signal-study-v1`: the 12 signals of library part 1.

ALL DATA SYNTHETIC. Every formula is checked against a second, plain reckoning: the
platform's own code where the library names it (IF1, ``strategy``), and otherwise the
words of the library text written out over whole lists.
"""

from __future__ import annotations

import random
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from functools import cache
from statistics import median
from typing import Any

import pytest
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_library as bl
from trading_platform_api.research import broad_signals as sig
from trading_platform_api.research import broad_table as bt
from trading_platform_api.research import broad_trades as tr
from trading_platform_api.research import indicators
from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research.candles import Candle as SpotCandle
from trading_platform_api.research.strategy import EmaTrendAtrStop

D = Decimal
Q, HOUR, DAY = bd.QUARTER, bd.HOUR_MS, bd.DAY_MS
START = bf.ms("2022-01-03")  # a Monday
BY_CODE = {signal.code: signal for signal in sig.LIBRARY}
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
    assert all(s.seen for s in sig.LIBRARY if s.comparison)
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
    assert all(s.part == 1 for s in sig.LIBRARY)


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
    for signal in sig.LIBRARY:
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
        a = tr.listen(whole, sig.LIBRARY, timeframe)
        b = tr.listen(part, sig.LIBRARY, timeframe)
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
