"""`all-weather-plan-v2`: the hand view, the old-years table and the choosing rule.
ALL DATA SYNTHETIC."""

from __future__ import annotations

import csv
import gzip
import io
import json
import random
from collections import defaultdict
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import __main__ as main
from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_confirm as bc
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_hand as bh
from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research import broad_library as bl
from trading_platform_api.research import broad_market as bm
from trading_platform_api.research import broad_table as bt
from trading_platform_api.research import broad_trades as tr
from trading_platform_api.research import broad_window as window
from trading_platform_api.research import provenance
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
QUARTER, HOUR, DAY = bd.QUARTER, bd.HOUR_MS, bd.DAY_MS
MINIMUMS = {
    coin: tr.Minimums(D(5), D("0.0001"), D("0.0001")) for coin in bf.DESIGN_COINS
} | {"BTCUSDT": tr.Minimums(D(100), D("0.001"), D("0.001"))}


def coin_rows(
    coin: str, prices: list[tuple[int, int, int, int]], start: int, volumes: list[int]
) -> bd.CoinData:
    """From 15m prices (open, high, low, close); hours are built from them."""
    rows = [
        [str(start + i * QUARTER), *map(str, p), str(v)]
        for i, (p, v) in enumerate(zip(prices, volumes, strict=True))
    ]
    hours = []
    for i in range(0, len(rows), 4):
        four = prices[i : i + 4]
        ends = (max(p[1] for p in four), min(p[2] for p in four), four[-1][3])
        cells = map(str, (four[0][0], *ends, sum(volumes[i : i + 4])))
        hours.append([rows[i][0], *cells])
    end = start + len(rows) * QUARTER
    funding = [(at, D("0.0002")) for at in range(start, end, 8 * HOUR)]
    return bd.coin_data(coin, rows, hours, funding)


def random_market(days: int = 200, start: str = "2021-11-01") -> bd.Market:
    shared = random.Random(8)
    count = days * 96
    moves = [
        (shared.gauss(0, 100), shared.lognormvariate(0, 0.9)) for _ in range(count)
    ]
    coins = {}
    for k, coin in enumerate(bf.DESIGN_COINS):
        rng, price, prices, volumes = random.Random(k), 40_000 + 3_000 * k, [], []
        for move, busy in moves:
            opened, price = price, max(9_000, price + int(move + rng.gauss(0, 70)))
            prices.append(
                (opened, max(opened, price) + 25, min(opened, price) - 25, price)
            )
            volumes.append(1 + int(100 * busy * rng.lognormvariate(0, 0.3)))
        coins[coin] = coin_rows(coin, prices, bf.ms(start), volumes)
    return bd.Market(coins, True, {})


@pytest.fixture(scope="module")
def m() -> bd.Market:
    return random_market()


def member_of(m: bd.Market, code: str, frame: str, own: bool = False) -> bh.Member:
    signal = next(one for one in library.LIBRARY if one.code == code)
    said = tr.listen(m, [signal], frame)[code]
    column = bh.column_of(signal, frame, own_exit=own)
    return bh.Member(f"{code} {frame}", signal, frame, column, said)


# ---- hours -----------------------------------------------------------------------------------


def test_his_hours_at_their_edges() -> None:
    day = bf.ms("2022-03-02")
    quarter_past_three = day + 3 * HOUR + QUARTER
    for frame in ("1d", bl.FIXED):
        assert bh.entry_time(day, frame) == quarter_past_three
    assert bh.entry_time(day, "4h") == bh.entry_time(day, "1h") == day + QUARTER
    assert bh.entry_time(day + 14 * HOUR, bl.FIXED) == day + 14 * HOUR + QUARTER
    three, five = day + 3 * HOUR, day + 17 * HOUR
    assert bh.first_inside(three) == three == bh.first_inside(three - QUARTER)
    assert bh.first_inside(day) == three and bh.first_inside(five) == five
    assert bh.first_inside(five + QUARTER) == three + DAY


# ---- a second program ------------------------------------------------------------------------


class Plain:
    """The hand view once more, from the words of the text, on dicts of candles and
    floats of nothing: exact numbers, but no code shared with the module."""

    def __init__(self, m: bd.Market) -> None:
        self.m, self.bars, self.fund, self.atr = m, {}, {}, {}
        for coin in m.coins:
            tape = m.tape(coin, "15m")
            self.bars[coin] = {tape.time(i): tape.candle(i) for i in range(len(tape))}
            self.fund[coin] = dict(m.coins[coin].funding)
            hours = m.tape(coin, "1h")
            candles = [hours.candle(i) for i in range(len(hours))]
            value, found = None, {}
            ranges: list[Decimal] = []
            for before, c in zip(candles, candles[1:], strict=False):
                wide = max(
                    c.high - c.low,
                    abs(c.high - before.close),
                    abs(c.low - before.close),
                )
                ranges.append(wide)
                if len(ranges) == 14:
                    value = sum(ranges) / 14
                elif value is not None:
                    value = (value * 13 + wide) / 14
                if value is not None:
                    found[c.close_ms] = value
            self.atr[coin] = found
        self.end = max(max(bars) for bars in self.bars.values()) + QUARTER

    @staticmethod
    def inside(at: int) -> bool:
        return 3 * HOUR <= at % DAY <= 17 * HOUR

    def wait(self, at: int) -> int:
        while not self.inside(at):
            at += QUARTER
        return at

    def one(self, member: bh.Member, now: int, e: bl.Enter) -> dict[str, Any] | str:
        daily = now % DAY == 0 and member.timeframe in ("1d", bl.FIXED)
        entry = now + (13 * QUARTER if daily else QUARTER)
        if not daily and not self.inside(now):
            return bh.SIGNAL_OUTSIDE
        if not self.inside(entry):
            return bh.ENTRY_OUTSIDE
        if entry >= self.end:
            return bh.NO_CANDLE
        legs = [(e.coin, e.side)] + ([(e.hedge, -e.side)] if e.hedge else [])
        paid = [self.bars[coin][entry].open for coin, _ in legs]
        column = member.column
        away = D("1.5") * self.atr[e.coin][now] * D(column.stop_hours).sqrt()
        if column.own_stop:
            assert e.stop_distance is not None
            away = e.stop_distance
        out, why = self.wait(entry + column.hours * HOUR), "time"
        if column.own:
            for left in member.said.leaves[e.coin, e.side]:
                if left > now:
                    asked = self.wait(left + QUARTER)
                    if asked < out:
                        out, why = asked, "own exit"
                    break
        if out >= self.end:
            return bh.TOO_LATE
        got = [self.bars[coin][out].open for coin, _ in legs]
        free = out
        if e.hedge is None:
            stop = paid[0] - e.side * away
            for at in range(entry, out, QUARTER):
                c = self.bars[e.coin][at]
                if (c.low <= stop) if e.side > 0 else (c.high >= stop):
                    worse = min(stop, c.open) if e.side > 0 else max(stop, c.open)
                    out, free, got, why = at, at + QUARTER, [worse], "stop"
                    break
        else:
            for at in range(entry, out - QUARTER, QUARTER):
                x, y = (self.bars[coin][at].close for coin, _ in legs)
                if e.side * (x / paid[0] - y / paid[1]) <= -away / paid[0]:
                    asked = self.wait(at + QUARTER)
                    if asked < out:
                        out = free = asked
                        got = [self.bars[coin][out].open for coin, _ in legs]
                        why = "stop"
                    break
        quantities = []
        for (coin, _), price in zip(legs, paid, strict=True):
            rule = MINIMUMS[coin]
            steps = int(5 / (away / paid[0]) / price / rule.step)
            quantities.append(steps * rule.step)
            if steps * rule.step * price < rule.notional or steps * rule.step == 0:
                return bh.TOO_SMALL
        days: dict[int, Decimal] = defaultdict(Decimal)
        costs = D(0)
        for (coin, side), q, a, b in zip(legs, quantities, paid, got, strict=True):
            rate = D("0.0008") if coin in tr.MAJORS else D("0.0010")
            days[entry // DAY] -= D("1.5") * rate * q * a
            days[out // DAY] -= D("1.5") * rate * q * b
            costs += rate * q * (a + b)
            last = a
            for day in range(entry // DAY, out // DAY):
                price = self.bars[coin][(day + 1) * DAY - QUARTER].close
                days[day] += side * q * (price - last)
                last = price
            days[out // DAY] += side * q * (b - last)
            for at, rate in self.fund[coin].items():
                if entry < at <= out:
                    # One at midnight belongs to the day that begins with it.
                    days[at // DAY] -= side * q * self.bars[coin][at].open * rate
        size = sum(q * p for q, p in zip(quantities, paid, strict=True))
        risk = size / len(legs) * away / paid[0]
        return {
            "key": (member.name, e.coin, e.side, now), "entry": entry, "out": out,
            "free": free, "why": why, "size": size, "risk": risk, "days": days,
            "side": e.side, "costs": costs,
        }  # fmt: skip

    def group(self, members: list[bh.Member]) -> tuple[list[Any], dict[Any, str]]:
        coins = list(self.m.coins)
        queue = []
        for k, member in enumerate(members):
            for now, e in member.said.enters:
                daily = now % DAY == 0 and member.timeframe in ("1d", bl.FIXED)
                at = now + (13 if daily else 1) * QUARTER
                queue.append((at, k, coins.index(e.coin), now, e))
        trades, why = [], {}
        for at, k, _, now, e in sorted(queue, key=lambda one: one[:4]):
            made = self.one(members[k], now, e)
            key = (members[k].name, e.coin, e.side, now)
            hours = (bh.SIGNAL_OUTSIDE, bh.ENTRY_OUTSIDE)
            busy = [t for t in trades if t["free"] > at]
            if made not in hours and any(
                t["key"][:2] == (members[k].name, e.coin) for t in busy
            ):
                made = bh.OPEN_ALREADY
            if isinstance(made, dict):
                same = sum(t["risk"] for t in busy if t["side"] == e.side)
                if same + made["risk"] > D("20.000000001"):
                    made = bh.OVER_RISK
                elif sum(t["size"] for t in busy) + made["size"] > 1000:
                    made = bh.OVER_BOOK
            if isinstance(made, dict):
                trades.append(made)
            else:
                why[key] = made
        return trades, why


def test_a_second_program_gives_the_same_trades_days_and_reasons(m: bd.Market) -> None:
    plain, view = Plain(m), bh.HandView(tr.Tools(m, MINIMUMS), bm.Baseline(m))
    t1 = member_of(m, "T1", "4h", own=True)
    r2, t3 = member_of(m, "R2", "1h"), member_of(m, "T3", "4h")
    daily, monday = member_of(m, "T3", "1d"), member_of(m, "M3", bl.FIXED)
    pair, breaks = member_of(m, "M1", "1h"), member_of(m, "B1", "1h")
    seen: set[str] = set()
    for members in (
        [t1],
        [r2],
        [t3],
        [daily],
        [monday],
        [pair],
        [breaks],
        [t1, r2, t3],
    ):
        trades, why = plain.group(members)
        found = view.run(members)
        assert [(t.member, t.coin, t.side, t.now) for t in found.trades] == [
            t["key"] for t in trades
        ]
        days: dict[int, Decimal] = defaultdict(Decimal)
        for mine, other in zip(found.trades, trades, strict=True):
            assert (mine.entry, mine.out, mine.free, mine.why) == tuple(
                other[name] for name in ("entry", "out", "free", "why")
            )
            assert mine.size == pytest.approx(other["size"], abs=D("1e-9"))
            assert mine.risk == pytest.approx(other["risk"], abs=D("1e-9"))
            assert mine.net() == pytest.approx(
                sum(other["days"].values()), abs=D("1e-9")
            )
            costs = mine.cost_in + mine.cost_out
            assert costs == pytest.approx(other["costs"], abs=D("1e-9"))
            for day, value in other["days"].items():
                days[day] += value
            seen.add(mine.why)
        booked = found.days()
        for day in {*days, *booked}:
            assert booked.get(day, D(0)) == pytest.approx(days[day], abs=D("1e-9"))
        assert {
            (one.member, one.enter.coin, one.enter.side, one.now): one.what
            for one in found.skipped
        } == why
        assert len(found.trades) > 3, members[0].name
        seen |= set(why.values())
    wanted = {"stop", "time", "own exit", bh.OPEN_ALREADY, bh.OVER_RISK, bh.OVER_BOOK}
    assert seen >= wanted | {bh.TOO_SMALL, bh.SIGNAL_OUTSIDE, bh.TOO_LATE}


# ---- limits, sizes and the pair, by hand ------------------------------------------------------


class Quiet(bl.OneCoin):
    pass


def flat_market(
    price: int = 10_000, wide: int = 100, days: int = 20, **changes: dict[int, int]
) -> bd.Market:
    """Every coin stands still with the same range, but for given closes at a place."""
    coins = {}
    for coin in bf.DESIGN_COINS:
        at, prices = price, []
        for i in range(days * 96):
            opened, at = at, changes.get(coin, {}).get(i, at)
            top, bottom = max(opened, at), min(opened, at)
            prices.append((opened, top + wide, bottom - wide, at))
        coins[coin] = coin_rows(coin, prices, bf.ms("2022-03-01"), [9] * len(prices))
    return bd.Market(coins, True, {})


def given(name: str, enters: list[tuple[int, bl.Enter]], hours: int = 24) -> bh.Member:
    signal = bl.Signal(name, "synthetic", ("1h",), Quiet)
    return bh.Member(name, signal, "1h", tr.hold(hours), tr.Said(enters))


TEN = bf.ms("2022-03-08") + 10 * HOUR
FINE = {coin: tr.Minimums(D("0.01"), D("1e-9"), D("1e-9")) for coin in bf.DESIGN_COINS}


def test_four_full_trades_a_side_and_not_one_more() -> None:
    # ATR 200, 16 hours: the stop is 1.5 x 200 x 4 = 1,200 of 10,000, so 41.67 USDT each.
    view = bh.HandView(tr.Tools(flat_market(), FINE))
    buys = [(TEN, bl.Enter(coin, 1)) for coin in bf.DESIGN_COINS]
    sells = [(TEN, bl.Enter(coin, -1)) for coin in bf.DESIGN_COINS]
    found = view.run([given("Z", buys, 16)])
    assert [t.coin for t in found.trades] == list(bf.DESIGN_COINS[:4])
    assert {one.what for one in found.skipped} == {bh.OVER_RISK}
    assert found.trades[0].size == pytest.approx(D(5) / D("0.12"), abs=D("1e-4"))
    assert found.largest_side_risk == pytest.approx(D(20), abs=D("1e-3"))
    # Exactly the limit is allowed, a hair less is not.
    exact = 4 * found.trades[0].risk
    for limit, count in ((exact, 4), (exact - D("1e-12"), 3)):
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(bh, "SIDE_RISK", limit)
            assert len(view.run([given("Z", buys, 16)]).trades) == count
    # The sells have a limit of their own; members go in their order, then coins.
    both = view.run([given("S", sells, 16), given("Z", buys, 16)])
    assert [t.member for t in both.trades] == ["S"] * 4 + ["Z"] * 4
    # A place is free again at the very moment a trade ends.
    after = (TEN + 4 * HOUR, bl.Enter("ADAUSDT", 1))
    before = (TEN + 3 * HOUR, bl.Enter("ADAUSDT", 1))
    again = view.run([given("Z", [*buys, before, after], 4)])
    assert [t.coin for t in again.trades] == [*bf.DESIGN_COINS[:4], "ADAUSDT"]
    assert again.trades[4].entry == again.trades[0].out == TEN + 4 * HOUR + QUARTER
    assert again.skipped[-1].now == before[0]


def test_the_book_is_never_worth_more_than_its_start() -> None:
    # ATR 20, 1 hour: a stop of 30 of 10,000 makes a trade of 1,667 USDT.
    tight = bh.HandView(tr.Tools(flat_market(wide=10), FINE))
    enters = [(TEN, bl.Enter(coin, 1)) for coin in bf.DESIGN_COINS]
    found = tight.run([given("Z", enters, 1)])
    assert found.trades == [] and {o.what for o in found.skipped} == {bh.OVER_BOOK}
    # ATR 100, 4 hours: 5 / 0.03 = 166.7 each. Buys and sells are added up.
    view = bh.HandView(tr.Tools(flat_market(wide=50), FINE))
    sides = [
        (TEN, bl.Enter(c, 1 if i % 2 else -1)) for i, c in enumerate(bf.DESIGN_COINS)
    ]
    found = view.run([given("Z", sides, 4)])
    assert len(found.trades) == 6 and {o.what for o in found.skipped} == {bh.OVER_BOOK}
    assert found.largest_position + found.trades[0].size > 1000
    assert len({t.size for t in found.trades}) == 1  # none was shrunk to fit
    # Exactly the whole book is allowed.
    first = found.trades[0].size
    for book, count in ((first * 3, 3), (first * 3 - D("1e-9"), 2)):
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(bh, "BOOK", book)
            assert len(view.run([given("Z", sides, 4)]).trades) == count


def test_the_minimum_after_rounding_down() -> None:
    m = flat_market()  # 41.67 USDT at 10,000: 0.0041666
    enters = [(TEN, bl.Enter("ETHUSDT", 1))]
    for notional, step, least, traded in (
        ("40", "0.001", "0.001", True),  # rounded to 0.004: 40 USDT
        ("40.01", "0.001", "0.001", False),
        ("41", "0.0001", "0.0041", True),
        ("41", "0.0001", "0.0042", False),
        ("1", "0.01", "0.01", False),  # rounds to nothing
    ):
        rules = tr.Minimums(D(notional), D(step), D(least))
        view = bh.HandView(tr.Tools(m, dict.fromkeys(bf.DESIGN_COINS, rules)))
        found = view.run([given("Z", enters, 16)])
        assert bool(found.trades) is traded
        if traded:
            assert found.trades[0].legs[0].quantity % D(step) == 0
            assert found.trades[0].size in (D(40), D(41))
        else:
            assert found.skipped[0].what == bh.TOO_SMALL
    with pytest.raises(ReadOnlyError, match="NEEDS_MINIMUMS"):
        bh.HandView(tr.Tools(m))


def test_a_pair_waits_for_his_hours_and_stays_stopped() -> None:
    start = bf.ms("2022-03-01")
    entry = TEN + QUARTER
    night = (bf.ms("2022-03-08") + 20 * HOUR - start) // QUARTER
    # ETH falls 30% against BTC at 20:00 UTC and is back at 22:00.
    changes = {"ETHUSDT": {night: 7_000, night + 8: 10_000}}
    view = bh.HandView(tr.Tools(flat_market(**changes), FINE))
    enters = [(TEN, bl.Enter("ETHUSDT", 1, hedge="BTCUSDT"))]
    (t,) = view.run([given("Z", enters, 48)]).trades
    assert (t.entry, t.why) == (entry, "stop")
    assert t.out == t.free == bf.ms("2022-03-09") + 3 * HOUR
    assert [leg.side for leg in t.legs] == [1, -1] and t.side == 1
    assert t.risk == pytest.approx(D(5), abs=D("1e-4"))
    # Either leg under its minimum: no pair.
    small = FINE | {"BTCUSDT": tr.Minimums(D(10_000), D("1e-9"), D("1e-9"))}
    view = bh.HandView(tr.Tools(flat_market(), small))
    assert view.run([given("Z", enters, 48)]).skipped[0].what == bh.TOO_SMALL


def test_open_at_the_end_is_kept_only_when_asked() -> None:
    last = bf.ms("2022-03-20") + 10 * HOUR
    changes = {"ETHUSDT": {(last - bf.ms("2022-03-01")) // QUARTER + 5: 10_200}}
    tools = tr.Tools(flat_market(**changes), FINE)
    enters = [(last, bl.Enter("ETHUSDT", 1)), (last + HOUR, bl.Enter("ETHUSDT", 1))]
    assert bh.HandView(tools).run([given("Z", enters)]).skipped[0].what == bh.TOO_LATE
    found = bh.HandView(tools, open_at_end=True).run([given("Z", enters)])
    (t,) = found.trades
    assert t.is_open and t.why == "open" and t.cost_out == 0
    assert t.legs[0].price_out == 10_200 and found.skipped[0].what == bh.OPEN_ALREADY
    assert t.gross == pytest.approx(t.size * D("0.02"), abs=D("1e-9"))
    assert sum(v for _, v in t.booked()) == pytest.approx(t.net(), abs=D("1e-15"))
    assert max(found.days()) == bf.ms("2022-03-20") // DAY


# ---- the mark B ------------------------------------------------------------------------------------


def test_b_is_the_confirmation_studys_own(m: bd.Market) -> None:
    signals = [one for one in library.LIBRARY if one.code in bc.ENTRIES]
    heard = tr.listen(m, signals, "4h")
    keys = [(now, e.coin, e.side) for said in heard.values() for now, e in said.enters]
    known, mine = bc.marks(m, keys), bh.b_marks(m, "4h")
    halves = set()
    for (now, coin, side), mark in known.items():
        assert mine[coin, now, side].b == mark.b
        halves.add((mine[coin, now, side].trend, mine[coin, now, side].volume))
    assert len(halves) == 4 and any(mark.b for mark in known.values())
    for frame in ("1h", "1d"):
        assert bh.b_marks(m, frame)
    with pytest.raises(ReadOnlyError, match="NO_CANDLE_OF_ITS_OWN"):
        bh.b_marks(m, bl.FIXED)


# ---- the pool and the rule ------------------------------------------------------------------------


def test_the_pool() -> None:
    units = hs.pool()
    assert len(units) == 90 and "Pool: 90 units" in hs.pool_lines(units)[0]
    kinds = [one.kind for one in units]
    assert [kinds.count(k) for k in ("ordinary", "comparison", "control")] == [
        70,
        17,
        3,
    ]
    barred = [one.name for one in units if one.kind == "ordinary" and one.not_choosable]
    assert barred == ["L3 4h", "L4 4h", "M6 4h"]
    assert {one.name for one in units if one.b_form == "already contains it"} == {
        "C1 1h",
        "C1 4h",
    }
    none = {one.name for one in units if one.b_form == "none"}
    assert {"M1 1h", "M1 4h"} < none
    assert all(name.endswith(bl.FIXED) for name in none - {"M1 1h", "M1 4h"})
    assert next(one for one in units if one.name == "M6 1h").b_form == "yes"
    down = [one.name for one in hs.down_units(units)]
    assert len(down) == 15 and sum(name.endswith("4h") for name in down) == 9


def row(
    years: tuple[int, ...] = (1, 1, 1, 1),
    types: tuple[int, int, int] = (1, 1, 1),
    days: tuple[int, int, int] = (10, 10, 10),
    total: int = 5,
) -> hs.Row:
    made = hs.Row("X", "ordinary", "", hs.HAND, D(total), {})
    made.years = {2020: D(-9)} | {y: D(v) for y, v in zip(hs.YEARS, years, strict=True)}
    made.types = {k: D(v) for k, v in zip(hs.TYPES, types, strict=True)}
    made.type_days = dict(zip(hs.TYPES, days, strict=True))
    return made


def test_the_conditions_and_the_order_of_the_forms() -> None:
    assert hs.failures(row()) == []  # 2020 is no condition
    assert hs.failures(row(total=0)) == ["not above zero in total"]
    for place, y in enumerate(hs.YEARS):
        years = tuple(0 if k == place else 1 for k in range(4))
        assert hs.failures(row(years)) == [f"not above zero in {y}"]
    assert hs.failures(row(types=(1, 0, 1))) == ["not above zero with BTC flat"]
    # Under ten days with a signal a market type is not asked.
    assert hs.failures(row(types=(1, -5, 1), days=(10, 9, 10))) == []
    bad = row(types=(-1, 1, 1))
    good = row(types=(0, 1, 1), days=(0, 10, 10))
    as_is, calm, b = hs.FORMS
    assert hs.qualify({as_is: row(), calm: row(), b: row()})[0] == as_is
    assert hs.qualify({as_is: bad, calm: good, b: row()})[0] == calm
    assert hs.qualify({as_is: bad, calm: row((0, 1, 1, 1)), b: row()})[0] == b
    # Failing anything else too: not that form, but B may still rescue it.
    worse = row((0, 1, 1, 1), types=(-1, 1, 1))
    assert hs.qualify({as_is: worse, calm: good})[0] is None
    assert hs.qualify({as_is: worse, calm: good, b: row()})[0] == b
    # The filter may not remove a requirement of the unit as it is.
    thin = row(days=(9, 10, 10))
    form, failed = hs.qualify({as_is: worse, calm: good, b: thin})
    assert form is None and "BTC falling: under 10 days" in failed[b][0]
    few = row((0, 1, 1, 1), days=(9, 10, 10))
    assert hs.qualify({as_is: few, calm: good, b: thin})[0] == b


def test_the_choice_goes_by_the_weakest_year_one_a_family_at_most_three() -> None:
    units = {one.name: one for one in hs.pool()}

    def picked(**weakest: int) -> list[str]:
        given = [
            (units[name.replace("_", " ")], {hs.AS_IS: row((9, value, 9, 9))})
            for name, value in weakest.items()
        ]
        return [one["unit"] for one in hs.choose(given) if one["chosen"]]

    assert picked(T3_4h=5, T5_4h=6, P2_4h=1, R5_4h=2, U1_4h=3) == [
        "T5 4h",
        "U1 4h",
        "R5 4h",
    ]
    assert picked(T3_4h=5, T5_4h=0) == ["T3 4h"]  # never filled up
    assert picked(T3_4h=0) == []
    # Comparison units and those whose rule was read are never chosen, nor block.
    assert picked(T1_4h=9, T3_4h=2, L3_4h=8, L3_1h=1, M6_4h=7) == ["T3 4h", "L3 1h"]


# ---- the table --------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def small() -> Any:
    """A part of the pool, enough for every kind of row."""
    keep = {"T1", "T3", "R2", "B1", "T5", "L4", "M6", "C1", "M2", "P1", "P2", "B2"}
    with pytest.MonkeyPatch.context() as patch:
        units = [one for one in hs.pool() if one.signal.code in keep]
        patch.setattr(hs, "pool", lambda: units)
        patch.setattr(
            hs,
            "choose",
            lambda given: [
                {
                    "unit": one.name,
                    "kind": one.kind,
                    "qualifies_in_form": form,
                    "weakest_year": "0",
                    "chosen": form is not None,
                    "why_not": None,
                    "fails": {},
                }
                for one, _ in given
                for form in [
                    {"T3 4h": hs.NOT_FALLING, "B1 4h": hs.WITH_B}.get(one.name)
                ]
            ],
        )
        m = random_market(300, "2021-10-01")
        return m, *hs.run(m, MINIMUMS)


def table_of(data: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(gzip.decompress(data).decode())))


def test_every_row_can_be_recounted_from_the_lists(small: Any) -> None:
    m, study, beside = small
    made = hs.tables(study, beside)
    trades, signals, days = (
        table_of(made[f"hand-{name}.csv.gz"]) for name in ("trades", "signals", "days")
    )
    types = bt.market_types(m)
    by_trades, by_days, by_signals = (defaultdict(list) for _ in range(3))
    for lines, into in ((trades, by_trades), (days, by_days), (signals, by_signals)):
        for one in lines:
            into[one["row"], one["form"], one["view"]].append(one)
    checked = 0
    for r in study.rows:
        if r.view != hs.HAND:
            continue
        key = (r.name, r.form, r.view)
        own, spoke = by_trades[key], by_signals[key]
        assert len(own) == r.figures["trades"]
        assert len(spoke) == r.figures["signals"]
        assert sum(one["what"] == "trade" for one in spoke) == len(own)
        booked = [d for d in by_days[key] if d["costs"] == "1.5x"]
        for y in range(2020, 2025):
            total = sum((D(d["usdt"]) for d in booked if d["day"][:4] == str(y)), D(0))
            assert total == pytest.approx(r.years[y], abs=D("1e-5"))
        for name in hs.TYPES:
            part = [t for t in own if t["btc"] == name]
            total = sum((D(t["after_costs_1_5x"]) for t in part), D(0))
            assert total == pytest.approx(r.types[name], abs=D("1e-5"))
        for one in spoke:
            at = bf.ms(one["signal_time"].replace(" ", "T"))
            assert one["btc"] == types.get(at // DAY - 1, ("not known",))[0]
            if r.form == hs.NOT_FALLING:
                assert one["btc"] != "down"
            if r.form == hs.WITH_B:
                assert one["B"] == "1" == one["trend"] == one["volume"]
        checked += len(own)
    assert checked > 1_000


def test_book_down_and_its_controls(small: Any) -> None:
    m, study, beside = small
    down, types = beside["book_down"], bt.market_types(m)
    assert len(down["members"]) == 10  # those of the units kept for this test
    lines = table_of(hs.tables(study, beside)["hand-signals.csv.gz"])
    book = [one for one in lines if one["row"] == "BOOK DOWN"]
    assert book and all((o["side"], o["btc"]) == ("-1", "down") for o in book)
    free = [
        one for one in lines if one["row"].endswith("without the falling condition")
    ]
    assert {o["side"] for o in free} == {"-1"} and len({o["btc"] for o in free}) > 1
    # The control: every coin at each candle close of each member while BTC falls.
    control = [one for one in lines if "short while falling" in one["row"]]
    counts: dict[str, int] = defaultdict(int)
    for one in control:
        counts[one["member"]] += 1
    for name in down["members"]:
        code, frame = name.split()
        signal = next(one for one in library.LIBRARY if one.code == code)
        ready = tr.counts_from(m, signal, frame)
        step, wanted = bd.STEP[frame], 0
        for coin in m.coins:
            tape = m.tape(coin, frame)
            closes = (tape.time(i) + step for i in range(len(tape)))
            wanted += sum(
                now >= ready[coin] and types.get(now // DAY - 1, ("",))[0] == "down"
                for now in closes
            )
        assert counts[name] == wanted > 0
    # The old sizing: equal shares of the members, one seventh a coin.
    trades = table_of(hs.tables(study, beside)["hand-trades.csv.gz"])
    old = [t for t in trades if (t["row"], t["view"]) == ("BOOK DOWN", hs.ALL_HOURS)]
    share = D(1000) / 7 / len(down["members"])
    assert old and all(D(t["size"]) == pytest.approx(share, abs=D("1e-6")) for t in old)
    total = sum(D(t["after_costs_1_5x"]) for t in old)
    assert D(down["views"][hs.ALL_HOURS]["book"]) == pytest.approx(
        total, abs=D("0.001")
    )


def test_the_control_begins_when_a_coin_counts(m: bd.Market) -> None:
    study = hs.Study(m, MINIMUMS, print)
    one = next(u for u in hs.pool() if u.name == "B1 4h")
    said, ready = hs.without_signals(study, one), tr.counts_from(m, one.signal, "4h")
    for coin in m.coins:
        own = [now for now, enter in said.enters if enter.coin == coin]
        assert own[0] == ready[coin]
        assert own == list(range(own[0], own[-1] + 1, bd.STEP["4h"]))
    assert {enter.side for _, enter in said.enters} == {-1}


@pytest.mark.parametrize("bad", [None, "zero", "control"])
@pytest.mark.parametrize("view", [0, 1])
def test_step_6_needs_both_conditions_in_both_views(
    bad: str | None, view: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    def both(name: str, *rest: Any, **more: Any) -> tuple[hs.Row, hs.Row]:
        rows = [row(total=5 if name == "BOOK DOWN" else 2) for _ in range(2)]
        if bad == "zero" and name == "BOOK DOWN":
            rows[view].total = D(0)
        if bad == "zero" and "short" in name:
            rows[view].total = D(-1)
        if bad == "control" and "short" in name:
            rows[view].total = D(5)
        return rows[0], rows[1]

    old = row()
    old.figures = {"trades": 0}
    study: Any = type(
        "S",
        (),
        {
            "both": staticmethod(both),
            "old": staticmethod(lambda *a, **k: old),
            "view": type("V", (), {"forget": staticmethod(lambda: None)}),
        },
    )
    monkeypatch.setattr(hs, "without_signals", lambda study, one: tr.Said())
    units = hs.pool()
    found = hs.book_down(study, units, defaultdict(tr.Said))
    assert found["step_6_condition_met"] is (bad is None)


def test_the_old_view_is_the_broad_studys_row(small: Any) -> None:
    m, study, _ = small
    tools, base, types = tr.Tools(m), bm.Baseline(m), bt.market_types(m)
    signals = [one for one in library.LIBRARY if one.code in ("B1", "T3", "M6", "C1")]
    said, compared = tr.listen(m, signals, "4h"), 0
    for signal in signals:
        rows = bt.Bench(tools, signal, "4h", said[signal.code], base).rows(types)
        for r, _ in rows:
            same = (r["side"], r["hold"], r["stop"], r["hours"])
            if same != ("both", "48h", "with stop", "all"):
                continue
            (mine,) = [
                o
                for o in study.rows
                if (o.name, o.form, o.view)
                == (f"{signal.code} 4h", hs.AS_IS, hs.ALL_HOURS)
            ]
            assert mine.figures["trades"] == r["trades"]
            for name in ("before_costs", "after_costs_1x", "after_costs_1_5x"):
                assert D(mine.figures[name]) == pytest.approx(
                    D(r[name]) * 1000, abs=D("0.002")
                )
            assert mine.figures["score_1_5x"] == r["score_1_5x"]
            compared += 1
    assert compared == 4


def test_the_four_ways_add_up_to_the_confirmation_studys_trades(small: Any) -> None:
    m, _, beside = small
    found, _ = bc.run(m, draws=1)
    for r in found.rows:
        if (r["kind"], r["side"]) != ("entry", "both"):
            continue
        same = (r["signal"], r["hold"], r["hours"])
        lines = [
            one
            for one in beside["four_way"]
            if (one["signal"], one["hold"], one["hours"]) == same
        ]
        assert len(lines) == 6 * 4
        for by in {one["by"] for one in lines}:
            part = [one for one in lines if one["by"] == by]
            count = (
                r["by"].get(by, {}).get("trades", 0) if by != "whole" else r["trades"]
            )
            assert sum(one["trades"] for one in part) == count
        (both,) = [
            o
            for o in lines
            if (o["by"], o["trend"], o["volume"]) == ("whole", "yes", "yes")
        ]
        (b,) = [
            one
            for one in found.comparisons
            if (one["by"], one["side"], one["confirmation"]) == ("whole", "both", "B")
            and (one["signal"], one["hold"], one["hours"]) == same
        ]
        assert both["trades"] == b["confirmed_trades"]
        assert both["per_trade_1_5x"] == b["confirmed_per_trade"]


def test_the_leads_and_the_chosen_book(small: Any) -> None:
    _, study, beside = small
    assert beside["leads"] == ["T1 4h own exit", "R2 1h 24h", "T3 4h 48h"]
    names = [(r.name, r.form, r.view) for r in study.rows if r.kind == "lead"]
    assert (
        len(names) == 10 and names.count(("leads as one group", hs.AS_IS, hs.HAND)) == 1
    )
    assert beside["chosen_book"] == [
        {"unit": "B1 4h", "form": hs.WITH_B},
        {"unit": "T3 4h", "form": hs.NOT_FALLING},
    ]
    lines = table_of(hs.tables(study, beside)["hand-signals.csv.gz"])
    book = [one for one in lines if one["row"] == "the chosen book"]
    assert {one["member"] for one in book} == {"B1 4h", "T3 4h"}
    for one in book:
        assert one["B"] == "1" if one["member"] == "B1 4h" else one["btc"] != "down"


# ---- the guards ---------------------------------------------------------------------------------------


def test_what_it_refuses(m: bd.Market, tmp_path: Path) -> None:
    with pytest.raises(ReadOnlyError, match="NOT_THE_SCREEN"):
        hs.run(replace(m, limits=window.WINDOW), MINIMUMS)
    with pytest.raises(ReadOnlyError, match="NOT_THE_SCREEN"):
        hs.run(bd.Market({"LTCUSDT": m.coins["BTCUSDT"]}, True, {}), MINIMUMS)
    with pytest.raises(ReadOnlyError, match="LIBRARY_NOT_APPROVED"):
        hs.run(replace(m, synthetic=False), MINIMUMS, tmp_path)
    texts = Path(__file__).parents[2] / library.TEXTS_FOLDER
    with pytest.raises(ReadOnlyError, match="POOL_NOT_WHOLE"):
        hs.run(replace(m, synthetic=False), MINIMUMS, texts)


def test_the_command_prints_the_pool_first(
    tmp_path: Path,
    small: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(provenance, "code_commit", lambda git: "a" * 40)
    monkeypatch.setattr(hs, "low_priority", lambda: "")
    texts = Path(__file__).parents[2] / library.TEXTS_FOLDER

    def go(*more: str, texts: Path = texts) -> int:
        fixed = ["--texts", str(texts), "--out", str(tmp_path / "out")]
        return main.main(["hand-table", *fixed, *more])

    assert go("--pool-only", texts=tmp_path) == 2
    capsys.readouterr()
    assert go("--pool-only") == 0
    assert capsys.readouterr().out.startswith("Pool: 90 units")
    assert go() == 2 and "NEEDS_HASHES" in capsys.readouterr().err
    given = [
        part
        for name in ("files", "rules", "perp", "spot")
        for part in (f"--{name}-sha256", "0" * 64)
    ]
    assert go(*given[:4]) == 2 and "U3 and U5" in capsys.readouterr().err
    m, study, beside = small
    monkeypatch.setattr(hs, "read_rules", lambda path, sha: (MINIMUMS, "2026-12-27"))
    monkeypatch.setattr(hs, "Folder", lambda *a: None)
    monkeypatch.setattr(hs, "load_all", lambda *a: (m, {}))

    def ran(*rest: Any) -> Any:
        assert "Pool: " in capsys.readouterr().out  # before any result
        return study, beside

    monkeypatch.setattr(hs, "run", ran)
    assert go(*given) == 0
    report = json.loads((tmp_path / "out/hand-report.json").read_bytes())
    text = (tmp_path / "out/hand-report.md").read_text("utf-8")
    assert len(report["answers"]) == 15 and all(
        one in text for one in report["answers"]
    )
    assert all(one in text for one in report["readings"])
    assert len(report["tables"]) == 7 and "SYNTHETIC" in text
    assert str(tmp_path) not in json.dumps(report)
