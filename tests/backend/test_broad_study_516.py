"""`broad-signal-study-v1`: the engine, the table, the pick and the guards.

ALL DATA SYNTHETIC. The signals here are made up for the tests; those of the library
are tested in ``test_broad_signals_516``.
"""

from __future__ import annotations

import csv
import fnmatch
import hashlib
import io
import json
import random
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import broad_approved as sig
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_library as bl
from trading_platform_api.research import broad_market as bm
from trading_platform_api.research import broad_study as bs
from trading_platform_api.research import broad_table as bt
from trading_platform_api.research import broad_times as times
from trading_platform_api.research import broad_trades as tr
from trading_platform_api.research.__main__ import _parser
from trading_platform_api.research.broad_library import (
    LONG,
    SHORT,
    Enter,
    ManyCoins,
    OneCoin,
    OwnExit,
    Signal,
)
from trading_platform_api.research.intraday_futures import WilderAtr
from trading_platform_api.research.read_only_report import ReadOnlyError
from trading_platform_api.research.statistics_v2 import stationary_bootstrap_means

D = Decimal
Q, HOUR, DAY = bd.QUARTER, bd.HOUR_MS, bd.DAY_MS
START = bf.ms("2022-03-01")
Path4 = tuple[int, int, int, int]  # open, high, low, close


# ---- made-up markets ------------------------------------------------------------------


def coin_from(
    coin: str,
    candles: dict[int, Path4],
    funding: Iterable[tuple[int, str]] = (),
) -> bd.CoinData:
    """15m candles by time; the 1h candles are built from them."""

    def row(at: int, c: Path4, volume: int) -> list[str]:
        return [str(at), *map(str, c), str(volume), "0", str(volume // 2)]

    hours: dict[int, list[Path4]] = {}
    for at, c in sorted(candles.items()):
        hours.setdefault(at - at % HOUR, []).append(c)
    built = [
        row(at, (g[0][0], max(c[1] for c in g), min(c[2] for c in g), g[-1][3]), 40)
        for at, g in hours.items()
    ]
    return bd.coin_data(
        coin,
        [row(at, c, 10) for at, c in sorted(candles.items())],
        built,
        [(at, D(rate)) for at, rate in funding],
    )


def flat(days: int = 4, price: int = 1000, start: int = START) -> dict[int, Path4]:
    """One price, with a range of 10 in every hour: ATR(1h) is exactly 10."""
    candle = (price, price + 5, price - 5, price)
    return {at: candle for at in range(start, start + days * DAY, Q)}


def walk(
    seed: int, days: int, start: int = START, step: int = 8, inside: int = 15
) -> dict[int, Path4]:
    """A fair walk of single steps, so that highs and lows are truly touched."""
    rng, price, found = random.Random(seed), 100_000, {}
    for at in range(start, start + days * DAY, Q):
        path = [price]
        for _ in range(inside):
            path.append(path[-1] + rng.choice((-step, step)))
        price = path[-1]
        found[at] = (path[0], max(path), min(path), price)
    return found


def market(**coins: bd.CoinData) -> bd.Market:
    return bd.Market(coins, True, {})


NOW = START + 2 * DAY + 5 * HOUR  # the signal's candle is complete
ENTRY = NOW + Q


def one(
    candles: dict[int, Path4],
    enter: Enter,
    hours: int = 4,
    *,
    stopped: bool = True,
    own: tr.Column | None = None,
    leaves: Sequence[int] = (),
    funding: Iterable[tuple[int, str]] = (),
) -> tr.Trade | str:
    tools = tr.Tools(market(**{enter.coin: coin_from(enter.coin, candles, funding)}))
    column = own or tr.hold(hours)
    return tr.make_trade(tools, NOW, enter, column, stopped=stopped, leaves=leaves)


def trade(*args: Any, **more: Any) -> tr.Trade:
    made = one(*args, **more)
    assert isinstance(made, tr.Trade), made
    return made


# ---- trades worked out by hand --------------------------------------------------------


def test_a_long_trade_by_hand() -> None:
    candles = flat()
    candles[ENTRY + 4 * HOUR] = (1020, 1025, 1015, 1020)
    settled = [(ENTRY, "0.01"), (ENTRY + HOUR, "0.001"), (ENTRY + 4 * HOUR, "0.002")]
    made = trade(candles, Enter("BTCUSDT", LONG), funding=settled)
    assert (made.entry, made.out, made.free) == (
        ENTRY,
        ENTRY + 4 * HOUR,
        ENTRY + 4 * HOUR,
    )
    assert made.why == "time" and made.gross == D("0.02")
    # BTC: 5 + 3 bps a side, on 1 at the entry and on 1.02 at the exit.
    assert (made.cost_in, made.cost_out) == (D("0.0008"), D("0.000816"))
    # Not the one at the entry; 0.001 at 1000 and 0.002 at 1020, for an entry at 1000.
    assert made.funding == D("-0.00304")
    assert made.net(D(1)) == D("0.02") - D("0.00304") - D("0.001616")
    assert made.net(D("1.5")) == D("0.02") - D("0.00304") - D("0.002424")
    # 1.5 x ATR 10 x the root of 4 hours = 30, of 1000.
    assert made.risk == D("0.03") and made.cost_share == D("0.001616") / D("0.03")


def test_a_short_trade_and_another_coins_cost_by_hand() -> None:
    candles = flat()
    candles[ENTRY + 4 * HOUR] = (980, 985, 975, 980)
    settled = [(ENTRY + HOUR, "0.001")]
    made = trade(candles, Enter("SOLUSDT", SHORT), funding=settled)
    assert (made.gross, made.funding) == (D("0.02"), D("0.001"))
    assert made.cost_in + made.cost_out == D("0.001") * D("1.98")


@pytest.mark.parametrize("side", [LONG, SHORT])
def test_the_stop_by_hand(side: int) -> None:
    def candle(opened: int, against: int) -> Path4:
        a, b = 1000 + side * opened, 1000 + side * against
        return (a, max(a, b), min(a, b), a)

    hit = ENTRY + 5 * Q
    # 29 against it is not enough, 30 is.
    made = trade(flat() | {hit: candle(0, -29)}, Enter("ETHUSDT", side))
    assert made.why == "time"
    made = trade(flat() | {hit: candle(0, -30)}, Enter("ETHUSDT", side))
    assert (made.why, made.gross) == ("stop", D("-0.03"))
    assert (made.out, made.free) == (hit, hit + Q)
    # The open is already past the stop: out at the open.
    made = trade(flat() | {hit: candle(-40, -45)}, Enter("ETHUSDT", side))
    assert (made.why, made.gross) == ("stop", D("-0.04"))
    # The entry candle counts, the candle of the time exit does not.
    made = trade(flat() | {ENTRY: candle(0, -30)}, Enter("ETHUSDT", side))
    assert (made.why, made.out) == ("stop", ENTRY)
    late = {ENTRY + 4 * HOUR: candle(0, -30)}
    assert trade(flat() | late, Enter("ETHUSDT", side)).why == "time"
    # The time exit alone.
    made = trade(flat() | {hit: candle(0, -30)}, Enter("ETHUSDT", side), stopped=False)
    assert (made.why, made.gross, made.risk) == ("time", 0, D("0.03"))


def test_the_stop_grows_with_the_root_of_the_hold() -> None:
    enter = Enter("BTCUSDT", LONG)
    risks = [trade(flat(9), enter, hours).risk for hours in (4, 16, 100)]
    assert risks == [D("0.03"), D("0.06"), D("0.15")]


def test_an_own_exit_with_its_own_stop_and_target() -> None:
    enter = Enter("BTCUSDT", LONG, stop=D(990), target=D(1050))
    own = tr.Column(12, 4, own=True, own_stop=True)
    hit = ENTRY + 7 * Q
    made = trade(flat() | {hit: (1000, 1050, 995, 1000)}, enter, own=own)
    assert (made.why, made.gross, made.risk) == ("target", D("0.05"), D("0.01"))
    # An open above the target gives no more than the target.
    made = trade(flat() | {hit: (1070, 1080, 1060, 1070)}, enter, own=own)
    assert made.gross == D("0.05")
    # Both in one candle: the stop. Without the stop: the target.
    both = flat() | {hit: (1000, 1050, 990, 1000)}
    assert trade(both, enter, own=own).why == "stop"
    assert trade(both, enter, own=own, stopped=False).why == "target"
    # Its longest hold.
    assert trade(flat(), enter, own=own).out == ENTRY + 12 * HOUR
    for passed in (replace(enter, stop=D(1000)), replace(enter, target=D(1000))):
        assert one(flat(), passed, own=own) == "own level already passed"
    # The same stop, said as a distance from the entry price.
    away = Enter("BTCUSDT", LONG, stop_distance=D(10))
    made = trade(flat() | {hit: (1000, 1005, 990, 1000)}, away, own=own)
    assert (made.why, made.gross) == ("stop", D("-0.01"))
    with pytest.raises(ReadOnlyError, match="BAD_SIGNAL"):
        one(flat(), Enter("BTCUSDT", LONG), own=own)
    short = Enter("BTCUSDT", SHORT, stop=D(1010), target=D(950))
    made = trade(flat() | {hit: (1000, 1005, 950, 1000)}, short, own=own)
    assert (made.why, made.gross) == ("target", D("0.05"))


def test_an_own_exit_by_a_condition_or_a_time() -> None:
    enter, own = Enter("BTCUSDT", LONG), tr.Column(36, 9, own=True)
    leaves = [NOW - HOUR, NOW, NOW + 2 * HOUR, NOW + 3 * HOUR]
    made = trade(flat(), enter, own=own, leaves=leaves)
    # The first one after the signal, acted on 15 minutes later.
    assert (made.why, made.out) == ("own exit", NOW + 2 * HOUR + Q)
    assert made.risk == D("0.045")  # the standard stop for the default hold, 9 hours
    # The holds do not listen to it, nor to a time.
    until = replace(enter, until=NOW + HOUR)
    assert trade(flat(), until, 4, leaves=leaves).out == ENTRY + 4 * HOUR
    # A stated time is that time, without the 15 minutes; else the longest hold.
    made = trade(flat(), until, own=own, leaves=leaves)
    assert (made.why, made.out) == ("own exit", NOW + HOUR)
    assert trade(flat(), enter, own=own).out == ENTRY + 36 * HOUR
    late = replace(enter, until=ENTRY)
    assert one(flat(), late, own=own) == "own exit already passed"


def pair_tools(eth: dict[int, Path4], btc: dict[int, Path4]) -> tr.Tools:
    funding = [(ENTRY + HOUR, "0.001")]
    return tr.Tools(
        market(
            BTCUSDT=coin_from("BTCUSDT", btc, funding),
            ETHUSDT=coin_from("ETHUSDT", eth),
        )
    )


def test_a_hedged_trade_by_hand() -> None:
    enter = Enter("ETHUSDT", LONG, hedge="BTCUSDT")
    out = ENTRY + 4 * HOUR
    eth = flat() | {out: (1040, 1045, 1035, 1040)}
    btc = flat(price=2000) | {out: (2020, 2025, 2015, 2020)}
    tools = pair_tools(eth, btc)
    made = tr.make_trade(tools, NOW, enter, tr.hold(4), stopped=True)
    assert isinstance(made, tr.Trade)
    # Half of +4% and half of -1%; BTC's short leg receives half of 0.1%.
    assert made.gross == D("0.015") and made.funding == D("0.0005")
    assert made.cost_in == D("0.0008")
    assert made.cost_out == D("0.0004") * D("1.04") + D("0.0004") * D("1.01")
    assert made.risk == D("0.015")  # half of the coin's 3%


def test_the_stop_of_a_hedged_trade() -> None:
    enter, hit = Enter("ETHUSDT", LONG, hedge="BTCUSDT"), ENTRY + 3 * Q
    # Both fall 5%: no loss against the hedge, so no stop.
    eth = flat() | {hit: (950, 955, 945, 950)}
    btc = flat(price=2000) | {hit: (1900, 1905, 1895, 1900)}
    column = tr.hold(4)
    made = tr.make_trade(pair_tools(eth, btc), NOW, enter, column, stopped=True)
    assert isinstance(made, tr.Trade) and made.why == "time"
    # The coin alone falls 3%, read at the close; out at the next open of both.
    for close, why in ((971, "time"), (970, "stop")):
        eth = flat() | {
            hit: (1000, 1005, close - 5, close),
            hit + Q: (980, 985, 975, 980),
        }
        tools = pair_tools(eth, flat(price=2000))
        made = tr.make_trade(tools, NOW, enter, column, stopped=True)
        assert isinstance(made, tr.Trade) and made.why == why
    assert made.gross == D("-0.01") and made.out == made.free == hit + Q
    # A stop of its own: 1% against the hedge.
    own = tr.Column(4, 4, own=True, own_stop=True)
    eth = flat() | {hit: (1000, 1005, 985, 990)}
    tools = pair_tools(eth, flat(price=2000))
    near = replace(enter, pair_stop=D("0.01"))
    made = tr.make_trade(tools, NOW, near, own, stopped=True)
    assert isinstance(made, tr.Trade) and made.why == "stop"
    assert (made.out, made.risk) == (hit + Q, D("0.005"))


# ---- missing candles and the end of the data --------------------------------------------


def test_missing_candles() -> None:
    enter = Enter("BTCUSDT", LONG)
    candles = flat()
    del candles[ENTRY]
    assert one(candles, enter) == "no candle at the entry"
    candles = flat()
    for at in (ENTRY + 4 * HOUR, ENTRY + 4 * HOUR + Q, ENTRY + HOUR):
        del candles[at]
    made = trade(candles, enter, funding=[(ENTRY + HOUR, "0.001")])
    assert made.out == ENTRY + 4 * HOUR + 2 * Q  # the next one that exists
    assert made.funding == D("-0.001")  # at the last price before it


def test_no_trade_that_cannot_run_its_hold() -> None:
    enter = Enter("BTCUSDT", LONG)
    left = (START + 4 * DAY - ENTRY) // HOUR  # the last open is before this
    assert one(flat(), enter, left + 1) == "too late for this hold"
    assert trade(flat(), enter, left - 1).why == "time"


def test_no_trade_before_the_atr_exists() -> None:
    tools = tr.Tools(market(BTCUSDT=coin_from("BTCUSDT", flat())))
    early, enter = START + 14 * HOUR, Enter("BTCUSDT", LONG)
    column = tr.hold(4)
    assert tr.make_trade(tools, early, enter, column, stopped=True) == "no ATR yet"
    made = tr.make_trade(tools, early + HOUR, enter, column, stopped=True)
    assert isinstance(made, tr.Trade)


def test_4h_and_1d_candles_come_from_whole_hours_only() -> None:
    candles = {
        START + i * Q: (100 + i, 105 + i, 95 + i, 101 + i) for i in range(2 * 96)
    }
    data = coin_from("BTCUSDT", candles).tapes
    four = data["4h"].candle(1)
    assert (four.open, four.high, four.low, four.close) == (116, 136, 111, 132)
    assert (four.volume, four.taker_buy) == (160, 80)
    assert four.close_ms == START + 8 * HOUR and len(data["1d"]) == 2
    for k in range(4):
        del candles[START + 5 * HOUR + k * Q]
    data = coin_from("BTCUSDT", candles).tapes
    assert not data["4h"].held(1) and data["4h"].held(2)
    assert data["1d"].first == START + DAY


# ---- signals: one open trade, hours, and no look-ahead ------------------------------------


class Listed(OneCoin):
    """Says what the test wants at given times."""

    at: dict[int, int] = {}

    def candle(self, c: bd.Candle) -> Iterable[bl.Say]:
        if c.close_ms in self.at:
            yield self.enter(self.at[c.close_ms])


def signal(formula: Any, code: str = "X1", timeframes=("15m",), **more: Any) -> Signal:
    return Signal(code, "synthetic", timeframes, formula, **more)


def bench(
    m: bd.Market, s: Signal, timeframe: str = "15m", tools: tr.Tools | None = None
) -> bt.Bench:
    said = tr.listen(m, [s], timeframe)[s.code]
    return bt.Bench(tools or tr.Tools(m), s, timeframe, said)


def test_one_open_trade_per_coin_and_cell(monkeypatch: pytest.MonkeyPatch) -> None:
    times = {NOW: LONG, NOW + HOUR: SHORT, NOW + 2 * HOUR: LONG, NOW + 3 * HOUR: LONG}
    monkeypatch.setattr(Listed, "at", times)
    b = bench(market(BTCUSDT=coin_from("BTCUSDT", flat())), signal(Listed))
    make = b.maker(tr.hold(2), True)
    trades, why, signals = tr.cell(b.said, make)
    # The entry at the very moment of the exit is allowed.
    assert [t.now for t in trades] == [NOW, NOW + 2 * HOUR]
    assert why == {"a trade was open": 2} and len(signals) == 4
    assert [t.now for t in tr.cell(b.said, make, side=SHORT)[0]] == [NOW + HOUR]
    make = b.maker(tr.hold(4), True)
    assert [t.now for t in tr.cell(b.said, make, side=LONG)[0]] == [NOW]


def test_the_owners_hours_are_0830_to_2230_in_colombo() -> None:
    minutes = [m for m in range(0, 1440, 15) if tr.in_owner_hours(START + m * 60_000)]
    assert (minutes[0], minutes[-1]) == (8 * 60 + 30 - 330, 22 * 60 + 30 - 330)
    assert len(minutes) == 57


def test_a_trade_outside_the_hours_does_not_block_one_inside(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    night, morning = START + 2 * DAY + 2 * HOUR, START + 2 * DAY + 3 * HOUR
    monkeypatch.setattr(Listed, "at", {night: LONG, morning: LONG})
    b = bench(market(BTCUSDT=coin_from("BTCUSDT", flat())), signal(Listed))
    make = b.maker(tr.hold(4), True)
    assert [t.now for t in tr.cell(b.said, make)[0]] == [night]
    assert [t.now for t in tr.cell(b.said, make, owner_hours=True)[0]] == [morning]


class Heard(ManyCoins):
    log: list[tuple[str, int, int]] = []

    def also(self, timeframe: str, candles: Any) -> None:
        close = next(iter(candles.values())).close_ms
        self.log.append((timeframe, close, len(candles)))

    def funding(self, at: int, rates: Any) -> None:
        self.log.append(("funding", at, len(rates)))

    def moment(self, now: int, candles: Any) -> None:
        assert all(c.close_ms == now for c in candles.values())
        self.log.append(("now", now, len(candles)))


def test_a_formula_hears_everything_in_time_and_nothing_early(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(Heard, "log", [])
    funding = [(START + k * 8 * HOUR, "0.0001") for k in range(6)]
    m = market(
        BTCUSDT=coin_from("BTCUSDT", flat(2), funding),
        ETHUSDT=coin_from("ETHUSDT", flat(1), funding),
    )
    s = signal(Heard, timeframes=("1h",), also=("15m", "1d"))
    assert tr.listen(m, [s], "1h")["X1"].enters == []
    now, told = 0, {"15m": 0, "1d": 0, "funding": 0}
    for kind, at, coins in reversed(Heard.log):
        if kind == "now":
            now = at
        else:
            assert at <= now  # it was complete at the next moment
            told[kind] += 1
        assert coins == (2 if at <= START + DAY or kind == "funding" else 1)
    assert told == {"15m": 192, "1d": 2, "funding": 6}


class Jumpy(OneCoin):
    """Trades both ways, often, from the last candles, the day and the funding."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.last: list[Decimal] = []
        self.day = self.rate = D(0)

    def also(self, timeframe: str, candle: bd.Candle) -> None:
        self.day = candle.close - candle.open

    def funding(self, at: int, rate: Decimal) -> None:
        self.rate = rate

    def candle(self, c: bd.Candle) -> Iterable[bl.Say]:
        self.last = [*self.last[-7:], c.close]
        if len(self.last) == 8:
            move = c.close - self.last[0] + self.day / 50 + self.rate
            if move > 60:
                yield self.enter(LONG, stop=c.close - 150, target=c.close + 200)
            elif move < -60:
                yield self.enter(SHORT, stop=c.close + 150, target=c.close - 200)
            else:
                yield self.leave(LONG if self.last[-2] > c.close else SHORT)


JUMPY = signal(
    Jumpy, timeframes=("15m", "1h"), also=("1d",), own_exit=OwnExit(own_stop=True)
)


def jumpy_market(end: int, seed: int = 5, days: int = 20) -> bd.Market:
    coins = {}
    for k, coin in enumerate(("BTCUSDT", "ETHUSDT", "SOLUSDT")):
        candles = walk(seed + k, days)
        rng = random.Random(k)
        for at in rng.sample(sorted(candles), 15):
            del candles[at]
        rates = [
            (at, str(D(rng.randrange(-9, 10)) / 10_000))
            for at in range(START, START + days * DAY, 8 * HOUR)
        ]
        coins[coin] = coin_from(
            coin,
            {at: c for at, c in candles.items() if at < end},
            [(at, rate) for at, rate in rates if at < end],
        )
    return market(**coins)


def test_no_look_ahead() -> None:
    """Cut the data anywhere: what was said and earned before the cut is the same."""
    whole = jumpy_market(START + 20 * DAY)
    for cut in (START + 9 * DAY, START + 13 * DAY + 7 * HOUR):
        part = jumpy_market(cut)
        for timeframe in ("15m", "1h"):
            a = bench(whole, JUMPY, timeframe)
            b = bench(part, JUMPY, timeframe)
            before = [e for e in a.said.enters if e[0] <= cut]
            assert before == b.said.enters and len(before) > 20
            for column in a.columns:
                for stopped in (True, False):
                    full = tr.cell(a.said, a.maker(column, stopped))[0]
                    cutoff = tr.cell(b.said, b.maker(column, stopped))[0]
                    # Near the cut a trade is refused, as its hold would not end.
                    done = [t for t in full if t.entry <= cut - 6 * DAY]
                    assert done and done == cutoff[: len(done)]


def test_an_independent_recount() -> None:
    """The same trades from a plain second program that shares no code with the
    engine: every candle in a dict, one step at a time."""
    m = jumpy_market(START + 20 * DAY, seed=40)
    for timeframe in ("15m", "1h"):
        b = bench(m, JUMPY, timeframe)
        for column in b.columns:
            for stopped in (True, False):
                trades = tr.cell(b.said, b.maker(column, stopped))[0]
                again = recount(m, b.said, column, stopped)
                assert len(trades) == len(again) > 5
                for t, (coin, entry, out, gross, funding) in zip(
                    trades, again, strict=True
                ):
                    assert (t.coin, t.entry, t.out) == (coin, entry, out)
                    assert abs(t.gross - gross) < D("1e-20")
                    assert abs(t.funding - funding) < D("1e-20")


def recount(m: bd.Market, said: tr.Said, column: tr.Column, stopped: bool) -> list:
    books = {}
    for coin, data in m.coins.items():
        tape, hours = data.tapes["15m"], data.tapes["1h"]
        candles = [tape.candle(i) for i in range(len(tape)) if tape.held(i)]
        atr, atrs = WilderAtr(14), {}
        for i in range(len(hours)):
            if hours.held(i):
                c = hours.candle(i)
                value = atr.update(c.high, c.low, c.close)
                if value is not None:
                    atrs[c.close_ms] = value
        books[coin] = ({c.open_ms: c for c in candles}, atrs, dict(data.funding))
    free: dict[str, int] = {}
    found = []
    for now, e in said.enters:
        candles, atrs, rates = books[e.coin]
        entry, long = now + Q, e.side > 0
        known = [at for at in atrs if at <= now]
        if entry < free.get(e.coin, 0) or entry not in candles or not known:
            continue
        price = candles[entry].open
        span = column.hours
        limit = entry + span * HOUR
        if limit > max(candles):
            continue
        target = None
        if column.own:
            stop, target = e.stop, e.target
            assert stop is not None and target is not None
            if e.side * (price - stop) <= 0 or e.side * (target - price) <= 0:
                continue
        else:
            distance = D("1.5") * atrs[max(known)] * D(span).sqrt()
            stop = price - e.side * distance
        leaves = said.leaves.get((e.coin, e.side), ()) if column.own else ()
        at, paid, last, out = entry, D(0), price, None
        while True:
            c = candles.get(at)
            if at > entry and at in rates:
                paid -= e.side * rates[at] * (c.open if c else last) / price
            if c:
                if at >= limit or any(now < x and x + Q <= at for x in leaves):
                    out, free[e.coin] = c.open, at
                    break
                against, towards = (c.low, c.high) if long else (c.high, c.low)
                if stopped and e.side * (against - stop) <= 0:
                    out = c.open if e.side * (c.open - stop) < 0 else stop
                elif target is not None and e.side * (towards - target) >= 0:
                    out = target
                if out is not None:
                    free[e.coin] = at + Q
                    break
                last = c.close
            at += Q
        found.append((e.coin, entry, at, e.side * (out / price - 1), paid))
    return found


class Coin(OneCoin):
    """A coin toss: knows nothing."""

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.rng = random.Random(coin)

    def candle(self, c: bd.Candle) -> Iterable[bl.Say]:
        if self.rng.random() < 0.1:
            yield self.enter(self.rng.choice((LONG, SHORT)))


def test_a_random_signal_earns_about_nothing_before_costs() -> None:
    coins = {c: coin_from(c, walk(k, 150)) for k, c in enumerate(bf.DESIGN_COINS)}
    b = bench(market(**coins), signal(Coin))
    for hours in (2, 8):
        for stopped in (True, False):
            trades = tr.cell(b.said, b.maker(tr.hold(hours), stopped))[0]
            values = [float(t.gross) for t in trades]
            n, mean = len(values), sum(values) / len(values)
            error = (sum((v - mean) ** 2 for v in values)) ** 0.5 / n
            assert n > 2_000 and abs(mean) < 3 * error
            # After costs it loses the costs: about 0.2% a trade, 0.16% for BTC, ETH.
            cost = sum(t.cost_in + t.cost_out for t in trades) / n
            assert D("0.0018") < cost < D("0.0020")
            net = sum(t.net(D(1)) for t in trades) / n
            assert net == pytest.approx(D(mean) - cost, abs=D("1e-12"))
            assert any(t.why == "stop" for t in trades) is stopped


# ---- the figures ------------------------------------------------------------------------


def made_trade(**more: Any) -> tr.Trade:
    base = dict(
        coin="BTCUSDT",
        side=LONG,
        now=NOW,
        entry=ENTRY,
        out=ENTRY + HOUR,
        free=ENTRY + HOUR,
        why="time",
        gross=D("0.07"),
        cost_in=D(0),
        cost_out=D(0),
        funding=D(0),
        risk=D("0.02"),
        marks=(),
    )
    return tr.Trade(**(base | more))


def test_the_measures_by_hand() -> None:
    cost = {"cost_in": D("0.001"), "cost_out": D("0.001")}
    trades = [
        made_trade(**cost),
        made_trade(gross=D("-0.035"), risk=D("0.05"), **cost),
        made_trade(gross=D("0.001"), out=ENTRY + DAY, risk=D("0.01"), **cost),
    ]
    found = bt.measures(trades, 4, 3)
    assert (found["signals"], found["trades"], found["days_with_a_signal"]) == (4, 3, 3)
    assert (found["win_rate"], found["average_win"]) == ("0.3333", "0.068000")
    assert found["average_loss"] == "-0.019000"
    assert found["before_costs"] == "0.005143"  # 0.036 / 7
    assert found["after_costs_1x"] == "0.004286"  # 0.030 / 7
    assert found["after_costs_1_5x"] == "0.003857"  # 0.027 / 7
    assert (found["cost_share_of_risk"], found["trades_within_cost_cap"]) == (
        "0.1000",
        "0.6667",
    )
    assert bt.measures([], 1, 1) == {
        "signals": 1,
        "trades": 0,
        "days_with_a_signal": 1,
    }


def test_a_trade_counts_on_the_day_it_ends() -> None:
    made = made_trade(out=ENTRY + 2 * DAY, cost_in=D("0.02"))
    assert bt.daily([made, made]) == {ENTRY // DAY + 2: 2 * D("0.04") / 7}
    assert bt.daily([made, made], 13) == {ENTRY // DAY + 2: 2 * D("0.04") / 13}


def test_the_drawdown_sees_open_trades() -> None:
    # +7% on day 1, then a trade that stands at -14% at one day's end and ends at 0.
    good = made_trade()
    bad = made_trade(
        entry=ENTRY + DAY,
        out=ENTRY + 3 * DAY,
        gross=D(0),
        marks=(D("-0.14"), D("-0.07")),
        cost_in=D("0.007"),
    )
    assert bt.drawdown([good, bad], D(0)) == pytest.approx(D("0.02"), abs=D("1e-20"))
    assert bt.drawdown([good, bad], D(1)) == pytest.approx(D("0.021"), abs=D("1e-20"))
    assert bt.drawdown([good], D(1)) == 0


def test_marks_are_the_value_at_each_days_end() -> None:
    late = flat(6)
    midnight = START + 3 * DAY
    late[midnight - Q] = (1000, 1012, 995, 1010)
    made = trade(late, Enter("BTCUSDT", LONG), 48, funding=[(midnight, "0.001")])
    # The settlement at midnight belongs to the next day.
    assert made.marks == (D("0.01"), D("-0.001"))


def noise(seed: int, n: int) -> list[Decimal]:
    rng, last, found = random.Random(seed), 0.0, []
    for _ in range(n):
        last = 0.4 * last + rng.gauss(0, 1)
        found.append(D(str(round(last, 6))) if rng.random() < 0.6 else D(0))
    return found


def test_the_uncertainty_is_that_of_the_platforms_block_bootstrap() -> None:
    values = noise(1, 60)
    n, mean = 60, sum(values) / 60
    x = [v - mean for v in values]
    by_definition = sum(v * v for v in x)
    for i in range(1, n):
        linked = sum(x[t] * x[(t + i) % n] for t in range(n))
        by_definition += 2 * (1 - D(i) / n) * D("0.9") ** i * linked
    exact = bt.bootstrap_error(values)
    assert exact == pytest.approx(by_definition.sqrt() / n, rel=D("1e-18"))
    drawn = stationary_bootstrap_means(values, mean_block=10, resamples=8_000, seed=3)
    centre = sum(drawn) / len(drawn)
    spread = (sum((m - centre) ** 2 for m in drawn) / len(drawn)).sqrt()
    assert spread == pytest.approx(exact, rel=D("0.03"))
    assert bt.score([D(0)] * 9) is None


def test_the_luck_line_grows_with_the_library() -> None:
    rows = [bt.compact(v / 100 for v in noise(seed, 400)) for seed in range(40)]
    few, many = (bt.luck_line(rows[:n], resamples=400) for n in (1, 40))
    assert abs(float(few["best_score_by_luck_median"])) < 0.2
    assert 1.8 < float(many["best_score_by_luck_median"]) < 2.7
    assert many == bt.luck_line([*rows, bt.compact([D(0)] * 400)], resamples=400)
    # A real gain in a row does not lift the line.
    lifted = [bt.compact(v / 100 + 1 for v in noise(0, 400)), *rows[1:]]
    assert bt.luck_line(lifted, resamples=400) == many


def test_market_types_use_btc_and_only_complete_days() -> None:
    start = bf.ms("2021-01-01")
    candles = {}
    for at in range(start, start + 430 * DAY, Q):
        day = (at - start) // DAY
        price = 1000 if day < 50 else 1101 if day < 100 else 990
        wide = 60 if day >= 420 else 5
        candles[at] = (price, price + wide, price - wide, price)
    types = bt.market_types(market(BTCUSDT=coin_from("BTCUSDT", candles)))
    first = start // DAY
    assert types[first + 27] == ("not known", "not known")
    assert [types[first + d][0] for d in (28, 50, 77, 78, 100)] == [
        "sideways",
        "up",
        "up",
        "sideways",
        "down",
    ]
    assert types[first + 377][1] == "not known" and types[first + 378][1] == "calm"
    assert types[first + 425][1] == "wild"
    # A signal gets the type of the last complete day.
    now = (first + 50) * DAY + 5 * HOUR
    assert "trend sideways" in bt._groups("BTCUSDT", now, types)
    assert "trend up" in bt._groups("BTCUSDT", now + DAY, types)


def test_a_rising_price_alone_is_not_wild() -> None:
    """The price doubles in a year while the daily range slowly shrinks as a share of
    it: wider in USDT every month, and still calm."""
    start, days = bf.ms("2021-01-01"), 430
    candles = {}
    for at in range(start, start + days * DAY, Q):
        day = (at - start) // DAY
        price = 100_000 + 250 * day
        wide = price * (2_000 - day) // 200_000
        candles[at] = (price, price + wide, price - wide, price)
    types = bt.market_types(market(BTCUSDT=coin_from("BTCUSDT", candles)))
    assert types[start // DAY + days - 1][1] == "calm"


# ---- the pick -----------------------------------------------------------------------------


def daily_unit(code: str, seed: int, *, timeframe: str = "1h", **more: Any) -> bt.Unit:
    """A unit that wins on most days, one trade a day, coins in turn."""
    rng, trades = random.Random(seed), []
    for day in range(bt.day_of("2022-01-01"), bt.day_of("2025-01-01") - 1):
        at = day * DAY + 5 * HOUR
        trades.append(
            made_trade(
                coin=bf.DESIGN_COINS[day % 7],
                entry=at,
                now=at - Q,
                out=at + HOUR,
                gross=D(str(round(rng.gauss(0.002, 0.02), 6))),
            )
        )
    base = dict(
        code=code,
        timeframe=timeframe,
        comparison=False,
        rare=False,
        holds=dict.fromkeys(bt.TEST_YEARS, "4h"),
        trades=trades,
        signal_days=len(trades),
        by_hand=True,
    )
    return bt.Unit(**(base | more))


def changed(u: bt.Unit, change: Any, keep: Any = lambda t: True) -> bt.Unit:
    trades = [change(t) if keep(t) else t for t in u.trades]
    return replace(u, trades=trades)


def test_every_condition_of_the_pick() -> None:
    good = daily_unit("G", 1)
    assert good.not_pickable() == []
    lose = lambda t: replace(t, gross=D("-0.004"))  # noqa: E731
    assert replace(good, comparison=True).not_pickable() == ["comparison"]
    assert replace(good, signal_days=19).not_pickable() == [
        "under 20 days with a signal"
    ]
    assert replace(good, signal_days=20).not_pickable() == []
    bad_year = changed(good, lose, lambda t: bt.year(t.entry) == 2023)
    assert "not above zero in enough years" in bad_year.not_pickable()
    three = changed(good, lose, lambda t: t.coin in bf.DESIGN_COINS[3:])
    assert "not above zero in 4 coins" in three.not_pickable()
    four = changed(good, lose, lambda t: t.coin in bf.DESIGN_COINS[4:])
    assert "not above zero in 4 coins" not in four.not_pickable()
    # Exactly half within the cap is enough; one fewer is not.
    dear = lambda t: replace(t, cost_in=D("0.0021"), gross=t.gross + 1)  # noqa: E731
    n = len(good.trades)
    for limit, fails in ((n // 2, False), (n // 2 + 1, True)):
        chosen = {id(t) for t in good.trades[:limit]}
        u = changed(good, dear, lambda t: id(t) in chosen)  # noqa: B023
        assert any("cost over" in why for why in u.not_pickable()) is fails
    weak = changed(good, lambda t: replace(t, gross=t.gross - D("0.0019")))
    assert "score below 2.0" in weak.not_pickable()
    assert "score below 2.0" in replace(good, trades=[]).not_pickable()


def test_a_rare_unit_is_judged_on_five_years() -> None:
    def at(day: str) -> tr.Trade:
        entry = bf.ms(day) + 5 * HOUR
        return made_trade(entry=entry, now=entry - Q, out=entry + HOUR)

    trades = [at(f"{y}-0{m}-01") for y in (2021, 2022, 2023) for m in range(1, 9)]
    trades = [
        replace(t, coin=bf.DESIGN_COINS[i % 7], gross=D(3 + i % 2) / 100)
        for i, t in enumerate(trades)
    ]
    years = dict.fromkeys(range(2020, 2025), "4h")
    u = daily_unit("R", 0, rare=True, holds=years, trades=trades, signal_days=24)
    assert u.not_pickable() == []  # three good years of five
    two = replace(u, trades=trades[:16])
    assert "not above zero in enough years" in two.not_pickable()


def test_the_three_best_one_timeframe_and_not_the_same_thing_twice() -> None:
    units = [
        daily_unit(code, seed) for code, seed in zip("ABCDE", range(1, 6), strict=True)
    ]
    units = [u for u in units if not u.not_pickable()]
    assert len(units) >= 4
    units.sort(key=lambda u: -(u.score or 0))
    best, second = units[0], units[1]
    twin = replace(second, code="T")
    again = replace(best, timeframe="4h")
    picked, report = bt.pick([*units, twin, again])
    assert [u.code for u in picked] == [u.code for u in units[:3]]
    why = {(r["signal"], r["timeframe"]): r["why_not"] for r in report}
    assert why["T", "1h"] == [f"moves with {second.code} 1h"]
    assert why[best.code, "4h"] == ["another timeframe of this signal is picked"]
    assert why[units[3].code, "1h"] == ["three are picked already"]
    assert len(report) == len(units) + 2
    # Fewer, or none, when fewer qualify.
    assert bt.pick([replace(u, comparison=True) for u in units])[0] == []
    assert bt.correlation([D(1), D(2), D(3)], [D(3), D(2), D(1)]) == -1


class Weekly(OneCoin):
    def candle(self, c: bd.Candle) -> Iterable[bl.Say]:
        day = c.close_ms // DAY
        if c.close_ms % DAY == 6 * HOUR and day % 3 == 0:
            yield self.enter(LONG if day // 3 % 2 else SHORT)


def trending(
    first: str, until: str, best: int, price: int = 100_000, win: int = 1
) -> dict:
    """The side of ``Weekly`` wins for ``best`` hours after its signal, then loses.
    With a negative ``win`` it loses first."""
    candles = {}
    for at in range(bf.ms(first), bf.ms(until), HOUR):
        since = (at - 6 * HOUR) % (3 * DAY) // HOUR
        side = 1 if (at - 6 * HOUR) // (3 * DAY) % 2 else -1
        size = win * (60 + (at // HOUR * 7919) % 11)
        opened, price = price, price + side * (size if since <= best else -size)
        candles[at] = (opened, max(opened, price), min(opened, price), price)
    return candles


def hourly(coin: str, candles: dict[int, Path4]) -> bd.CoinData:
    """Each hour as four 15m candles: the move is in the first."""
    quarters = {}
    for at, (opened, high, low, close) in candles.items():
        quarters[at] = (opened, high, low, close)
        for k in (1, 2, 3):
            quarters[at + k * Q] = (close, close, close, close)
    return coin_from(coin, quarters)


def test_the_hold_is_chosen_on_earlier_data_only() -> None:
    s = signal(Weekly, timeframes=("1h",))
    early = trending("2020-06-20", "2022-01-01", 4)
    b = bench(market(BTCUSDT=hourly("BTCUSDT", early)), s, "1h")
    chosen = bt.Holds(b).best(2022)
    assert chosen == tr.hold(4)
    # What happens from 2022 on, whatever it is, does not change the choice for 2022.
    for best, win in ((4, 1), (8, -3)):
        last = early[max(early)][3]
        later = trending("2022-01-01", "2024-07-01", best, last, win)
        more = bench(market(BTCUSDT=hourly("BTCUSDT", early | later)), s, "1h")
        assert bt.Holds(more).best(2022) == chosen
        found = bt.unit(more)
        assert found.holds[2022] == "4h" and not found.rare
        assert (found.holds[2024] == "4h") is (win == 1)
        used = {
            bt.year(t.entry): (t.out - t.entry) // HOUR
            for t in found.trades
            if t.why == "time"
        }
        assert {bt.year(t.entry) for t in found.trades} == {2022, 2023, 2024}
        assert {2023, 2024} <= set(used)  # the others ended at their stop
        assert all(f"{hours}h" == found.holds[y] for y, hours in used.items())


def test_a_rare_signal_uses_the_default_hold() -> None:
    m = market(BTCUSDT=hourly("BTCUSDT", trending("2020-06-20", "2022-04-01", 4)))
    found = bt.unit(bench(m, signal(Weekly, timeframes=("1h",)), "1h"))
    assert found.rare and set(found.holds.values()) == {"24h"}
    assert sorted(found.holds) == [2020, 2021, 2022, 2023, 2024]
    assert {bt.year(t.entry) for t in found.trades} == {2020, 2021, 2022}


# ---- the guards ---------------------------------------------------------------------------


def test_no_row_from_2025_on() -> None:
    end = bf.SCREEN_END
    candles = flat(1, start=end - DAY)
    m = market(BTCUSDT=coin_from("BTCUSDT", candles))
    assert tr.Tools(m).end == end
    with pytest.raises(ReadOnlyError, match="FROM_2025"):
        coin_from("BTCUSDT", candles | {end: (1000, 1005, 995, 1000)})
    with pytest.raises(ReadOnlyError, match="FROM_2025"):
        coin_from("BTCUSDT", candles, [(end, "0.0001")])


@pytest.mark.parametrize("coin", [*bf.CHECK_COINS, "XAUUSDT"])
def test_no_check_coin(coin: str) -> None:
    with pytest.raises(ReadOnlyError, match="CHECK_COIN"):
        bd.Tape(coin, "15m")


TEXTS = Path(__file__).parents[2] / "docs/research/data"


def test_the_approved_texts_are_the_pinned_ones(tmp_path: Path) -> None:
    sig.require(TEXTS)
    assert (
        sig.TEXTS["broad-signal-study-v1-prereg.md"]
        == (bf.TEXTS["broad-signal-study-v1-prereg.md"])
    )
    # The owner's answer names the hashes of both parts.
    answer = (TEXTS / "broad-signal-library-v1-approval.md").read_text("utf-8")
    for part in (1, 2):
        at, sha = sig.TEXTS[f"broad-signal-library-v1-part-{part}.md"]
        assert at in answer and sha in answer
    for name in sig.TEXTS:
        for other in sig.TEXTS:
            (tmp_path / other).write_bytes((TEXTS / other).read_bytes())
        sig.require(tmp_path)
        (tmp_path / name).write_bytes((TEXTS / name).read_bytes() + b" ")
        with pytest.raises(ReadOnlyError, match="WRONG_LIBRARY"):
            sig.require(tmp_path)
        (tmp_path / name).unlink()
        with pytest.raises(ReadOnlyError, match="LIBRARY_NOT_APPROVED"):
            sig.require(tmp_path)


def test_no_real_result_outside_the_approved_library(tmp_path: Path) -> None:
    real = replace(market(BTCUSDT=coin_from("BTCUSDT", flat())), synthetic=False)
    with pytest.raises(ReadOnlyError, match="LIBRARY_NOT_APPROVED"):
        bs.run(real, sig.LIBRARY, tmp_path)
    for signals in ([signal(Listed)], [replace(sig.LIBRARY[0], comparison=ALL)]):
        with pytest.raises(ReadOnlyError, match="NOT_IN_LIBRARY"):
            bs.run(real, signals, TEXTS)


ALL = ("15m", "1h", "4h", "1d")
YES = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516"
    "#issuecomment-1"
)


def test_part_1_may_run_and_the_rest_needs_its_own_yes() -> None:
    real = replace(market(BTCUSDT=coin_from("BTCUSDT", flat())), synthetic=False)
    first = [one for one in sig.LIBRARY if one.part == 1]
    sig.require_for(real, first, TEXTS)
    with pytest.raises(ReadOnlyError, match="NEEDS_A_YES"):
        sig.require_for(real, sig.LIBRARY, TEXTS)
    sig.require_for(real, sig.LIBRARY, TEXTS, YES)
    with pytest.raises(ReadOnlyError, match="NEEDS_A_YES: the pick"):
        sig.require_for(real, sig.LIBRARY, TEXTS, YES, None, True)
    with pytest.raises(ReadOnlyError, match="PICK_TOO_EARLY"):
        sig.require_for(real, first, TEXTS, YES, YES, True)
    sig.require_for(real, sig.LIBRARY, TEXTS, YES, YES, True)


def test_the_command_refuses_before_it_opens_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        "trading_platform_api.research.provenance.code_commit", lambda _: "c" * 40
    )
    monkeypatch.setattr(bs, "load_all", lambda *_: pytest.fail("a file was opened"))
    out = tmp_path / "out"

    def refusal(*more: str, texts: Path = TEXTS) -> str:
        args = _parser().parse_args(
            ["broad-study", "--files-sha256", "0" * 64, *more]
            + ["--out", str(out), "--texts", str(texts)]
        )
        assert bs.run_command(args) == 2 and not out.exists()
        return capsys.readouterr().err

    said = refusal(texts=tmp_path)
    assert "LIBRARY_NOT_APPROVED" in said and str(tmp_path) not in said
    # Part 2 with addendum 1, and the pick, each need the address of their own yes.
    assert "NEEDS_A_YES: the run of part 2" in refusal("--parts", "all")
    assert "NEEDS_A_YES" in refusal("--parts", "all", "--run-approval", "yes")
    assert "NEEDS_A_YES: the pick" in refusal("--pick-approval", "yes")
    assert "PICK_TOO_EARLY" in refusal("--pick-approval", YES)
    assert "NEEDS_ALL_PARTS" in refusal("--books-only")


def saved(folder: Path, *, later: bytes) -> tuple[Path, str]:
    """Files of the seven coins and a file check that names them."""
    (folder / "um-futures").mkdir(exist_ok=True)
    coins: dict[str, Any] = {}
    start = bf.SCREEN_END - 2 * DAY
    for coin in bf.DESIGN_COINS:
        files = {}
        for kind, name, step in (
            ("candles_15m", f"{coin}_klines_15m.csv", Q),
            ("candles_1h", f"{coin}_klines_1h.csv", HOUR),
            ("funding", f"{coin}_funding_8h.csv", 8 * HOUR),
        ):
            times = range(start, bf.SCREEN_END, step)
            if kind == "funding":
                rows = [f"{at},0.0001" for at in times]
            else:
                rows = [
                    f"{at},10.5,10.6,10.4,10.5,7,{at + step - 1},3,1" for at in times
                ]
            part = ("columns\n" + "\n".join(rows) + "\n").encode()
            (folder / "um-futures" / name).write_bytes(b"# header\n" + part + later)
            files[kind] = {
                "name": name,
                "bytes_before_2025": len(part),
                "sha256_rows_before_2025": hashlib.sha256(part).hexdigest(),
            }
        coins[coin] = {"files": files}
    report = {"study": bf.STUDY, "part_1_files_ready": True, "coins": coins}
    raw = json.dumps(report).encode()
    (folder / "files.json").write_bytes(raw)
    return folder / "files.json", hashlib.sha256(raw).hexdigest()


def test_loading_refuses_files_with_too_little_before_2025(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also when an older file check said that the files are ready."""
    monkeypatch.setattr(bf, "LATEST_START", bf.ms("2021-01-01"))
    files, sha = saved(tmp_path, later=b"")
    with pytest.raises(ReadOnlyError, match="BTCUSDT 15m: TOO_FEW_BEFORE_2025"):
        bd.load(tmp_path, files, sha)


def test_loading_reads_only_what_the_file_check_hashed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bf, "LATEST_START", bf.SCREEN_END)
    # What follows the last row of 2024 is not even text: it is never looked at.
    files, sha = saved(tmp_path, later=b"\xff\xfe not a row")
    m = bd.load(tmp_path, files, sha)
    assert not m.synthetic and tuple(m.coins) == bf.DESIGN_COINS
    assert len(m.tape("ADAUSDT", "15m")) == 192 and len(m.files) == 21
    candle = m.tape("ADAUSDT", "1h").candle(0)
    assert (candle.open, candle.volume, candle.taker_buy) == (D("10.5"), 7, 3)
    with pytest.raises(ReadOnlyError, match="WRONG_FILE_CHECK"):
        bd.load(tmp_path, files, "0" * 64)
    path = tmp_path / "um-futures/SOLUSDT_klines_1h.csv"
    path.write_bytes(path.read_bytes().replace(b",7,", b",8,", 1))
    with pytest.raises(ReadOnlyError, match="CHANGED: SOLUSDT_klines_1h.csv"):
        bd.load(tmp_path, files, sha)


def test_the_whole_command_on_made_up_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(bf, "LATEST_START", bf.SCREEN_END)
    monkeypatch.setattr(bs, "low_priority", lambda: "unchanged")
    monkeypatch.setattr(
        "trading_platform_api.research.provenance.code_commit", lambda _: "c" * 40
    )
    files, sha = saved(tmp_path, later=b"")

    def run(name: str, *more: str) -> tuple[dict[str, Any], str]:
        out = tmp_path / name
        args = _parser().parse_args(
            ["broad-study", "--data", str(tmp_path), "--files", str(files)]
            + ["--files-sha256", sha, "--texts", str(TEXTS), "--out", str(out), *more]
        )
        assert bs.run_command(args) == 0, capsys.readouterr().err
        for table, digest in json.loads((out / "broad-signal-report.json").read_text())[
            "tables"
        ].items():
            assert hashlib.sha256((out / table).read_bytes()).hexdigest() == digest
        assert not list(out.glob("*.part"))
        report = json.loads((out / "broad-signal-report.json").read_text())
        return report, (out / "broad-signal-report.md").read_text()

    report, text = run("one")
    assert set(report["signals"]) == {s.code for s in sig.LIBRARY if s.part == 1}
    assert "SYNTHETIC" not in text and "**No pick.**" in text
    assert "HEDGED TRADES" in text and "M4 and M5" not in text
    report, text = run("all", "--parts", "all", "--run-approval", YES)
    assert set(report["unavailable"]) == {
        *("U3", "U5", "U5c"),
        *("BOOK U 15m", "BOOK U 1h", "BOOK U 4h"),  # U3 or U5 is a member
    }
    assert report["books"] == 28 and report["book_ranking"] is None
    assert len(report["signals"]) == 56 and report["approvals"]["run"] == YES
    assert "- U3: taker-buy volume: its download was not given" in text
    assert "M4 and M5 are not hedged pairs" in text and report["pick"] is None


def test_a_file_check_cannot_lead_to_a_check_coin(tmp_path: Path) -> None:
    files, _ = saved(tmp_path, later=b"")
    report = json.loads(files.read_bytes())
    held = report["coins"]["BTCUSDT"]["files"]["candles_1h"]
    for name in ("LTCUSDT_klines_1h.csv", "BTCUSDT_/../LTCUSDT_klines_1h.csv"):
        held["name"] = name
        raw = json.dumps(report).encode()
        files.write_bytes(raw)
        with pytest.raises(ReadOnlyError, match="WRONG_FILE_CHECK"):
            bd.load(tmp_path, files, hashlib.sha256(raw).hexdigest())


def test_a_signal_must_be_whole() -> None:
    for wrong in (
        {"timeframes": ("2h",)},
        {"timeframes": ("1h",), "comparison": ("4h",)},
        {"timeframes": ("1h",), "defaults": {"4h": 8}},
        {"also": ("5m",)},
    ):
        with pytest.raises(ReadOnlyError, match="LIBRARY"):
            signal(Listed, **wrong)

    class Wrong(OneCoin):
        def candle(self, c: bd.Candle) -> Iterable[bl.Say]:
            yield Enter("LTCUSDT", LONG)

    m = market(BTCUSDT=coin_from("BTCUSDT", flat(1)))
    with pytest.raises(ReadOnlyError, match="BAD_SIGNAL"):
        tr.listen(m, [signal(Wrong)], "15m")


# ---- the whole run ---------------------------------------------------------------------------


def test_the_run_keeps_every_row_and_part_1_names_no_pick(tmp_path: Path) -> None:
    m = jumpy_market(START + 20 * DAY)
    never = signal(Listed, code="X9")  # says nothing: its rows are kept too
    rows, beside = bs.run(m, [JUMPY, never])
    # signals and timeframes x holds (own exit) x stop or not x 3 sides x 2 hours
    x0 = [row for row in rows if row["signal"] == "X0"]
    # Seven holds x stop or not x 2 sides x 2 hours; a control, outside the luck line.
    assert len(x0) == 7 * 2 * 2 * 2 and all(row["control"] for row in x0)
    assert len(rows) - len(x0) == (6 + 6 + 5) * 2 * 3 * 2
    assert beside["rows"] == len(rows) and beside["luck"]["rows"] <= len(rows) - len(x0)
    keys = [tuple(row[name] for name in bs.COLUMNS[:6]) for row in rows]
    assert len(set(keys)) == len(rows)
    assert beside["pick"] is None
    for row in rows:
        lost = sum(row["not_traded"].values())
        assert row["signals"] == row["trades"] + lost
        for start in ("coin", "year", "trend", "market"):
            part = [v for k, v in row["by"].items() if k.startswith(start)]
            assert sum(v["trades"] for v in part) == row["trades"]
            assert sum(v["signals"] for v in part) == row["signals"]
    text = bs.write(
        tmp_path, m, [JUMPY, never], rows, beside, "c" * 40, splits_sha256="s" * 64
    )
    assert "SYNTHETIC DATA" in text and "**No pick.**" in text
    assert "| *files begin* | 2022-03-01 00:00 |" in text
    assert beside["counts_from"]["X1 15m"]["BTCUSDT"] == "2022-03-01 15:00"
    table = (tmp_path / "broad-signal-table.csv").read_bytes()
    assert hashlib.sha256(table).hexdigest() in text
    assert table.count(b"\n") == len(rows) + 1
    # The same data give the same bytes.
    out = io.BytesIO()
    splits = bs.SplitTable(out)
    again, _ = bs.run(m, [JUMPY, never], splits=splits)
    assert bs.table_file(again) == table
    # The splits go straight to the file and do not stay in memory.
    assert not any("by" in row for row in again)
    lines = list(csv.DictReader(io.StringIO(out.getvalue().decode())))
    assert len(lines) == sum(len(row["by"]) for row in rows)
    assert hashlib.sha256(out.getvalue()).hexdigest() == splits.sha.hexdigest()
    first = next(row for row in rows if row["by"])
    name, figures = next(iter(first["by"].items()))
    assert (lines[0]["by"], lines[0]["hold"]) == (name, first["hold"])
    assert lines[0]["after_costs_1x"] == (figures.get("after_costs_1x") or "")


def test_the_pick_is_asked_for_and_covers_all_parts() -> None:
    m = jumpy_market(START + 6 * DAY)
    library = [JUMPY, signal(Coin, code="X2", part=2), signal(Coin, code="X3", part=3)]
    assert bs.run(m, library)[1]["pick"] is None
    with pytest.raises(ReadOnlyError, match="PICK_TOO_EARLY"):
        bs.run(m, library[:2], with_pick=True)
    pick = bs.run(m, library, with_pick=True)[1]["pick"]
    assert sorted(r["signal"] for r in pick) == ["X1", "X1", "X2", "X3"]
    assert not any(r["picked"] for r in pick)


# ---- addendum 1 --------------------------------------------------------------------------------


def test_a_signal_without_its_data_is_unavailable_and_stops_nothing(
    tmp_path: Path,
) -> None:
    m = jumpy_market(START + 6 * DAY)
    needy = signal(Coin, code="X4", needs=(bd.TAKER, bd.SPOT))
    m = replace(m, missing={bd.TAKER: "its download was not given"})
    rows, beside = bs.run(m, [JUMPY, needy])
    assert {row["signal"] for row in rows} == {"X0", "X1"}
    assert beside["unavailable"] == {
        "X4": "taker-buy volume: its download was not given;"
        " spot candles: not in this market"
    }
    text = bs.write(
        tmp_path, m, [JUMPY, needy], rows, beside, "c" * 40, splits_sha256="s" * 64
    )
    assert "UNAVAILABLE" in text and "- X4: taker-buy" in text
    left = {"ETHUSDT": {"perp 1h": {"candles": 9, "other_prices": {"2024-10-28": 2}}}}
    text = bs.write(
        tmp_path,
        m,
        [JUMPY],
        rows,
        beside,
        "c" * 40,
        extra=left,
        splits_sha256="s" * 64,
    )
    assert "- ETHUSDT perp 1h: other prices **2** (2024-10-28: 2)" in text
    m = replace(m, has=frozenset({bd.TAKER, bd.SPOT}), missing={})
    assert {row["signal"] for row in bs.run(m, [needy])[0]} == {"X0", "X4"}


def test_the_long_trend_column() -> None:
    s = replace(JUMPY, long_trend=True)
    b = bt.Bench(tr.Tools(jumpy_market(START + 6 * DAY)), s, "15m", tr.Said())
    long = b.columns[-1]
    assert (long.name, long.hours, long.stop_hours) == ("long trend", 90 * 24, 240)
    # Its own exit ends it, but the stop is the standard one of ten days, not its own.
    enter = Enter("BTCUSDT", LONG, stop=D(999))
    candles = flat(100)
    made = trade(candles, enter, own=long, leaves=[NOW + 40 * DAY])
    assert (made.why, made.out) == ("own exit", NOW + 40 * DAY + Q)
    assert made.risk == D("0.015") * D(240).sqrt()
    assert trade(candles, enter, own=long).out == ENTRY + 90 * DAY
    with pytest.raises(ReadOnlyError, match="own exit"):
        signal(Listed, long_trend=True)


def test_the_book_is_never_over_100_percent() -> None:
    def coins(n: int) -> bd.Market:
        data = coin_from("BTCUSDT", flat(1))
        return bd.Market({str(k): data for k in range(n)}, True, {})

    # Seven design coins, six check coins, all 13.
    assert [tr.slots(coins(n)) for n in (7, 6, 13)] == [7, 7, 13]
    book = [made_trade(coin=str(k)) for k in range(7)]
    tr.check_book(book, 7)
    after = made_trade(coin="8", entry=ENTRY + HOUR, out=ENTRY + 2 * HOUR)
    tr.check_book([*book, after], 7)  # it begins as the others end
    with pytest.raises(ReadOnlyError, match="OVER_100_PERCENT"):
        tr.check_book([*book, made_trade(coin="8")], 7)


RULES = tr.Minimums(D(100), D("0.001"), D("0.001"))


def test_what_is_too_small_for_a_small_account() -> None:
    plain = D(1000) / 7
    assert not tr.too_small(plain, D(20_000), RULES)  # 0.00714 becomes 0.007
    # 0.00142 becomes 0.001: 30% less.
    assert tr.too_small(plain, D(100_000), RULES)
    assert tr.too_small(plain / 2, D(20_000), RULES)  # under 100 USDT
    assert not tr.too_small(plain / 2, D(5_000), replace(RULES, notional=D(20)))
    assert tr.too_small(plain, D(20_000), replace(RULES, quantity=D("0.01")))
    # Exactly 10% is not more than 10%.
    ten = replace(RULES, step=D("0.9"), quantity=D("0.9"))
    assert not tr.too_small(D(100), D(100), ten)


def test_the_small_account_mark() -> None:
    def marked(*small: bool | None) -> tuple[Any, Any]:
        found = bt.measures([made_trade(small=one) for one in small], 1, 1)
        return found["too_small_share"], found["small_account"]

    assert marked(True, False, False, False) == ("0.2500", "no")
    assert marked(True, False, False, False, False) == ("0.2000", "yes")
    assert marked(None, None) == (None, "not known")
    # A hedged trade is judged on both legs, each half: BTC's is under 100 USDT.
    tools = pair_tools(flat(), flat(price=2000))
    small = replace(RULES, notional=D(20))
    tools.minimums = {"BTCUSDT": RULES, "ETHUSDT": small}
    enter = Enter("ETHUSDT", LONG, hedge="BTCUSDT")
    pair = tr.make_trade(tools, NOW, enter, tr.hold(4), stopped=True)
    alone = tr.make_trade(tools, NOW, Enter("ETHUSDT", LONG), tr.hold(4), stopped=True)
    assert isinstance(pair, tr.Trade) and isinstance(alone, tr.Trade)
    assert pair.small is True and alone.small is False


def test_a_session_with_few_days_is_marked(monkeypatch: pytest.MonkeyPatch) -> None:
    # 2022-03-01 was a Tuesday: 25 days at 05:15 UTC, seven of them at a weekend.
    times = {START + d * DAY + 5 * HOUR: LONG for d in range(1, 26)}
    monkeypatch.setattr(Listed, "at", times)
    b = bench(market(BTCUSDT=coin_from("BTCUSDT", flat(30))), signal(Listed))
    split = next(b.rows({}))[0]["by"]
    found = {k: v for k, v in split.items() if k.startswith("session")}
    assert {k: v["signals"] for k, v in found.items()} == {
        "session Asia": 18,
        "session Weekend": 7,
    }
    assert all(v["mark"] == "too few to judge" for v in found.values())
    monkeypatch.setattr(bt, "MIN_SIGNAL_DAYS", 18)
    split = next(b.rows({}))[0]["by"]
    assert split["session Asia"]["mark"] == "" != split["session Weekend"]["mark"]
    # A trade belongs to the session of its entry, not of its signal.
    late = bt._groups("BTCUSDT", bf.ms("2022-03-01") + 8 * HOUR - Q, {})
    assert late[-1] == "session Europe"


def test_controls_and_a_signal_of_one_coin_in_the_pick() -> None:
    good = daily_unit("G", 1)
    assert replace(good, control=True).not_pickable() == ["control"]
    btc = replace(good, trades=[replace(t, coin="BTCUSDT") for t in good.trades])
    assert btc.not_pickable() == ["not above zero in 4 coins"]
    bound = replace(btc, coin="BTCUSDT")
    assert bound.not_pickable() == []
    lost = changed(bound, lambda t: replace(t, gross=D("-0.004")))
    assert "not above zero on its coin" in lost.not_pickable()
    # Seen beside the pick, never a reason for it.
    for by_hand, words in (
        (None, "no trades in the owner's hours"),
        (True, "yes"),
        (False, "not tradable by hand"),
    ):
        picked, report = bt.pick([replace(good, by_hand=by_hand)])
        assert len(picked) == 1 and report[0]["by_hand"] == words


def test_a_unit_without_a_trade_in_the_owners_hours() -> None:
    m = market(BTCUSDT=hourly("BTCUSDT", trending("2020-06-20", "2022-04-01", 4)))

    class Night(Weekly):
        def candle(self, c: bd.Candle) -> Iterable[bl.Say]:
            return super().candle(replace(c, close_ms=c.close_ms + 6 * HOUR))

    assert bt.unit(bench(m, signal(Weekly, timeframes=("1h",)), "1h")).by_hand in (
        True,
        False,
    )
    night = bt.unit(bench(m, signal(Night, timeframes=("1h",)), "1h"))
    assert night.trades and night.by_hand is None


def test_a_signal_of_one_coin_hears_only_that_coin() -> None:
    m = jumpy_market(START + 6 * DAY)
    said = tr.listen(m, [signal(Coin, coin="ETHUSDT")], "15m")["X1"]
    assert {enter.coin for _, enter in said.enters} == {"ETHUSDT"}


def test_the_share_of_a_related_signal_is_reported_without_an_outcome() -> None:
    m = jumpy_market(START + 6 * DAY)
    related = signal(Coin, code="X2", related_to="X1")
    beside = bs.run(m, [JUMPY, related, signal(Coin, code="X3", related_to="X2")])[1]
    assert beside["coincide"]["X3 15m with X2"] == "1.000"
    assert 0 < float(beside["coincide"]["X2 15m with X1"]) < 1


# ---- addendum 2, the final hold and the marks ---------------------------------------------------


class Always(OneCoin):
    def candle(self, c: bd.Candle) -> Iterable[bl.Say]:
        yield self.enter(self.side)

    side = LONG


def test_x0_is_a_signal_at_every_close() -> None:
    """Stepping from trade to trade gives what the engine gives for a formula that
    speaks at every candle, also with candles missing and in the owner's hours."""
    m = jumpy_market(START + 12 * DAY)
    tools = tr.Tools(m)
    for side in (LONG, SHORT):
        formula = type("Every", (Always,), {"side": side})
        b = bench(m, signal(formula), tools=tools)
        for hours in (2, 24, 72 if side > 0 else 48):
            for stopped in (True, False):
                for owner in (False, True):
                    make = b.maker(tr.hold(hours), stopped)
                    trades, why, signals = tr.cell(b.said, make, owner_hours=owner)
                    x0 = bm.AnyTime(tools)
                    made = list(
                        x0.trades(side, hours, stopped=stopped, owner_hours=owner)
                    )
                    mine = [t for t in made if isinstance(t, tr.Trade)]
                    key = lambda t: (t.coin, t.entry)  # noqa: E731
                    assert sorted(mine, key=key) == sorted(trades, key=key)
                    refused = [t for t in made if isinstance(t, str)]
                    assert len(refused) == sum(
                        n for name, n in why.items() if name != "a trade was open"
                    )
                    closes = sum(
                        not owner or tr.in_owner_hours(now)
                        for coin in m.coins
                        for now in x0.closes(coin)
                    )
                    assert closes == len(signals)
                b.made.clear()


def rising(first: str, days: int, change: dict[int, int]) -> dict[int, Path4]:
    """Every hour the price moves by ``change`` of its year, and jumps back."""
    candles = {}
    for at in range(bf.ms(first), bf.ms(first) + days * DAY, Q):
        up = change[bt.year(at)] if at % HOUR == HOUR - Q else 0
        candles[at] = (1000, 1000 + up, 1000, 1000 + up)
    return candles


def test_what_the_market_gave_by_hand() -> None:
    # +1% an hour in 2022, +3% in 2023, each hour from open to close.
    eth = coin_from("ETHUSDT", rising("2022-12-20", 24, {2022: 10, 2023: 30}))
    btc = coin_from("BTCUSDT", rising("2022-12-20", 24, {2022: 2, 2023: 4}))
    base = bm.Baseline(market(ETHUSDT=eth, BTCUSDT=btc))
    assert base.per_hour["ETHUSDT"] == {2022: D("0.01"), 2023: D("0.03")}
    begin = bf.ms("2022-12-31") + 20 * HOUR

    def open_for(quarters: int, **more: Any) -> tr.Trade:
        end = begin + quarters * Q
        return made_trade(coin="ETHUSDT", entry=begin, out=end, free=end, **more)

    assert base.of(open_for(6)) == D("0.015")
    assert base.of(open_for(6, side=SHORT)) == D("-0.015")
    # Four hours in 2022 and two in 2023: each at its own year's average.
    assert base.of(open_for(24)) == D("0.10")
    # A pair: the coin's move less BTC's, half the trade on each leg.
    assert base.of(open_for(24), "BTCUSDT") == (D("0.10") - D("0.016")) / 2
    # A stop inside a candle: open to its end.
    stopped = made_trade(
        coin="ETHUSDT", entry=begin, out=begin + Q, free=begin + 2 * Q, why="stop"
    )
    assert base.of(stopped) == D("0.005")


def test_above_the_market_in_the_table() -> None:
    m = jumpy_market(START + 12 * DAY)
    base, tools = bm.Baseline(m), tr.Tools(m)
    said = tr.listen(m, [JUMPY], "15m")["X1"]
    b = bt.Bench(tools, JUMPY, "15m", said, base)
    rows = [row for row, _ in b.rows({})]
    plain = [row for row, _ in bt.Bench(tools, JUMPY, "15m", said).rows({})]
    for row, before in zip(rows, plain, strict=True):
        # Only the new column depends on it: every other figure is what it was.
        same = set(row) - {"above_the_market", "by"}
        assert {k: row[k] for k in same} == {k: before[k] for k in same}
    for row in rows:
        column = next(c for c in b.columns if c.name == row["hold"])
        trades = tr.cell(
            said,
            b.maker(column, row["stop"] == "with stop"),
            side=bt.SIDES[row["side"]],
            owner_hours=row["hours"] != "all",
        )[0]
        if trades:
            above = sum(t.gross - base.of(t) for t in trades) / 7
            assert D(row["above_the_market"]) == pytest.approx(above, abs=D("1e-6"))


def test_the_long_trend_says_how_short_its_last_year_is() -> None:
    long = tr.Column(90 * 24, 240, own=True, long_trend=True)
    assert bt.remark(long) == "2024 holds entries to 2024-10-02 only"
    assert bt.remark(tr.hold(240)) == ""
    # The day after it, the engine opens none.
    end = bf.SCREEN_END
    candles = flat(100, start=end - 100 * DAY)
    tools = tr.Tools(market(BTCUSDT=coin_from("BTCUSDT", candles)))
    enter, last = Enter("BTCUSDT", LONG), end - 90 * DAY - 2 * Q
    made = tr.make_trade(tools, last, enter, long, stopped=True)
    assert isinstance(made, tr.Trade)
    assert bf.stamp(made.entry) == "2024-10-02 23:45"
    late = tr.make_trade(tools, last + Q, enter, long, stopped=True)
    assert late == "too late for this hold"


def test_the_final_hold_is_chosen_on_all_years_within_the_cost_cap() -> None:
    s = signal(Weekly, timeframes=("1h",))
    early = trending("2020-06-20", "2022-01-01", 4)
    later = trending("2022-01-01", "2024-12-20", 8, early[max(early)][3], -3)
    b = bench(market(BTCUSDT=hourly("BTCUSDT", early | later)), s, "1h")
    holds = bt.Holds(b)
    scores = {}
    for column in b.columns:
        trades = tr.cell(b.said, b.maker(column, True))[0]
        scores[column] = bt.score(bt.series(bt.daily(trades), bt.FIRST_DAY, bt.END_DAY))
    best = max(scores, key=lambda c: scores[c] or D(-99))
    assert holds.best(2025) == best != holds.best(2022) == tr.hold(4)
    # A hold whose trades break the cost cap cannot be the final one.
    holds.found = [(column, days, column != best) for column, days, _ in holds.found]
    second = holds.best(2025, within_cap=True)
    assert holds.best(2025) == best and second not in (None, best)
    holds.found = [(column, days, False) for column, days, _ in holds.found]
    assert holds.best(2025, within_cap=True) is None
    # Equal scores: the shorter hold.
    days = holds.found[0][1]
    holds.found = [(column, days, True) for column in b.columns]
    assert holds.best(2025, within_cap=True) == b.columns[0]
    # The unit takes it along, and it plays no part in the pick.
    found = bt.unit(b)
    assert found.final is not None and found.final.name is not None
    assert set(found.final.by_year) == {2022, 2023, 2024}
    without = replace(found, final=None)
    assert found.not_pickable() == without.not_pickable()


def test_the_units_final_hold_obeys_the_cost_cap() -> None:
    """Four hours score best in every year, but their costs are over the cap."""
    s = signal(Weekly, timeframes=("1h",))
    candles = trending("2020-06-20", "2024-12-20", 4)
    b = bench(market(BTCUSDT=hourly("BTCUSDT", candles)), s, "1h")
    holds = bt.Holds(b)
    assert holds.best(2025) == tr.hold(4)
    allowed = holds.best(2025, within_cap=True)
    assert allowed != tr.hold(4)
    found = bt.unit(b)
    assert found.holds == dict.fromkeys((2022, 2023, 2024), "4h")
    assert found.final is not None
    assert found.final.name == (allowed.name if allowed else None)


def test_a_rare_unit_keeps_its_default_hold_to_the_end() -> None:
    m = market(BTCUSDT=hourly("BTCUSDT", trending("2020-06-20", "2022-04-01", 4)))
    found = bt.unit(bench(m, signal(Weekly, timeframes=("1h",)), "1h"))
    assert found.rare and found.final is not None and found.final.name == "24h"


def test_the_marks_at_the_pick_change_nothing() -> None:
    good = daily_unit("G", 1)
    final = bt.FinalHold("8h", {2022: D(1)}, D("1.5"))

    def shown(u: bt.Unit) -> dict[str, Any]:
        picked, report = bt.pick([u])
        assert len(picked) == 1  # a mark never bars a unit
        return report[0]

    first = shown(replace(good, final=final))
    assert (first["fall_mark"], first["market_mark"]) == ("", "")
    assert first["final_hold"] == {
        "hold": "8h",
        "for_information": {
            "by_year": {"2022": "1.000000"},
            "score_2022_2024": "1.500",
        },
    }
    none = shown(replace(good, final=bt.FinalHold(None, {}, None)))
    assert "back to the owner" in none["final_hold"]["hold"]
    market_did_it = changed(good, lambda t: replace(t, market=t.gross))
    assert shown(market_did_it)["market_mark"] == "no better than being in the market"
    # One fall of just over, and one of exactly, 25% of the book.
    for deep, mark in (("-1.7501", "large fall"), ("-1.75", "")):
        u = replace(good, trades=[*good.trades])
        u.trades = [replace(t, gross=D("0.01")) for t in u.trades]
        u.trades[5] = replace(u.trades[5], gross=D(deep))
        assert (u.largest_fall() > D("0.25")) is bool(mark)
        assert bt.pick([u])[1][0]["fall_mark"] == mark
    # Not picked: no final hold is shown.
    assert (
        bt.pick([replace(good, comparison=True, final=final)])[1][0]["final_hold"]
        is None
    )


def test_the_approved_texts_keep_their_line_endings_on_windows() -> None:
    """A checkout that turns LF into CRLF would change their hashes."""
    rules = [
        line.split()
        for line in (TEXTS.parents[2] / ".gitattributes").read_text().splitlines()
        if line and not line.startswith("#")
    ]
    kept = [rule[0] for rule in rules if "eol=lf" in rule]
    for name in {*sig.TEXTS, *bf.TEXTS}:
        path = f"docs/research/data/{name}"
        assert any(fnmatch.fnmatch(path, pattern) for pattern in kept), name


# ---- local time and sessions -----------------------------------------------------------------------


def test_local_time_is_that_of_the_zone_files() -> None:
    zoneinfo = pytest.importorskip("zoneinfo")
    names = {
        times.LONDON: "Europe/London",
        times.NEW_YORK: "America/New_York",
        times.TOKYO: "Asia/Tokyo",
    }
    try:
        zones = {city: zoneinfo.ZoneInfo(name) for city, name in names.items()}
    except zoneinfo.ZoneInfoNotFoundError:
        pytest.skip("this machine has no time-zone files")
    for at in range(bf.ms("2020-01-01"), bf.ms("2027-01-01"), HOUR):
        for city, zone in zones.items():
            there = datetime.fromtimestamp(at / 1000, zone)
            _, weekday, clock = times.local(at, city)
            assert (weekday, clock) == (there.weekday(), there.hour * HOUR)


def test_the_five_sessions() -> None:
    def name(text: str) -> str:
        moment = datetime.fromisoformat(text).replace(tzinfo=UTC)
        return times.session(int(moment.timestamp()) * 1000)

    winter = {
        "00:00": times.ASIA,
        "07:45": times.ASIA,
        "08:00": times.EUROPE,
        "14:15": times.EUROPE,
        "14:30": times.OVERLAP,
        "16:15": times.OVERLAP,
        "16:30": times.US,
        "23:45": times.US,
    }
    summer = {
        "06:45": times.ASIA,
        "07:00": times.EUROPE,
        "13:15": times.EUROPE,
        "13:30": times.OVERLAP,
        "15:15": times.OVERLAP,
        "15:30": times.US,
        "23:45": times.US,
    }
    assert {t: name(f"2024-01-10T{t}") for t in winter} == winter
    assert {t: name(f"2024-07-10T{t}") for t in summer} == summer
    # Between the two changes of March New York is one hour closer to London.
    assert name("2024-03-20T13:30") == times.OVERLAP
    assert name("2024-03-20T07:45") == times.ASIA
    # The weekend: Saturday 00:00 UTC to Monday 09:00 in Tokyo, which is 00:00 UTC.
    assert name("2024-01-12T23:45") == times.US
    assert name("2024-01-13T00:00") == name("2024-01-14T23:45") == times.WEEKEND
    assert name("2024-01-15T00:00") == times.ASIA
