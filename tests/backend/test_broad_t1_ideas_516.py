"""`t1-ideas-old-years-v1`: four changed versions of T1 on the old years.
ALL DATA SYNTHETIC. The tests of section 9 of the approved text come first."""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import random
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from statistics import median
from typing import Any

import pytest
import test_broad_hand_516 as second
from trading_platform_api.research import __main__ as main
from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_check_coins as check
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_hand as bh
from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research import broad_library as bl
from trading_platform_api.research import broad_t1_ideas as ideas
from trading_platform_api.research import broad_t1_ideas_study as s
from trading_platform_api.research import broad_table as bt
from trading_platform_api.research import broad_trades as tr
from trading_platform_api.research import provenance
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
QUARTER, HOUR, DAY = bd.QUARTER, bd.HOUR_MS, bd.DAY_MS
TEXTS = Path(__file__).parents[2] / library.TEXTS_FOLDER
BUY, SELL = 1, -1
START = bf.ms("2022-03-01")
NOON = START + 3 * DAY + 12 * HOUR  # a signal; the entry is at 12:15
ENTRY, POINT = NOON + QUARTER, NOON + QUARTER + 10 * DAY
PAID = 10_000
Bar = tuple[int, int, int, int]


# ---- made-up markets of straight lines -------------------------------------------------------


def line_market(
    paths: dict[str, dict[int, int | Bar]],
    days: int = 50,
    start: str = "2022-03-01",
) -> bd.Market:
    """SYNTHETIC. Every coin stands at 10,000, with a range on the first day alone, so
    that there is an ATR. ``paths``: from a moment on it stands at another price (a gap
    at that open), or one candle has the prices given."""
    made, first = {}, bf.ms(start)
    for coin in bf.DESIGN_COINS:
        price, bars = PAID, []
        path = paths.get(coin, {})
        for i in range(days * 96):
            change = path.get(first + i * QUARTER)
            if isinstance(change, tuple):
                bars.append(change)
                continue
            price = change or price
            wide = 100 if i < 96 else 0
            bars.append((price, price + wide, price - wide, price))
        made[coin] = second.coin_rows(coin, bars, first, [9] * len(bars))
    return bd.Market(made, True, {})


def account_of(
    market: bd.Market,
    monkeypatch: pytest.MonkeyPatch,
    enters: list[tuple[int, bl.Enter]],
    leaves: dict[tuple[str, int], list[int]] | None = None,
    key: str = s.SEVEN,
) -> s.Account:
    """The account with these signals in place of T1's."""
    unit = replace(s.the_unit(market), said=tr.Said(enters, leaves or {}))
    with monkeypatch.context() as patch:
        patch.setattr(s, "the_unit", lambda market: unit)
        return s.Account(key, market, s.SYNTHETIC_MINIMUMS, lambda text: None)


def signal(coin: str = "BTCUSDT", side: int = BUY, away: int = 1_000) -> bl.Enter:
    return bl.Enter(coin, side, stop_distance=D(away))


# ---- 2b at day 10 ------------------------------------------------------------------------------


AHEAD, BEHIND = 500, -500
DECIDES = POINT - 2 * QUARTER  # 11:45, closes at 12:00
WAITS = POINT - QUARTER  # 12:00, closes at 12:15


@pytest.mark.parametrize("side", [BUY, SELL])
@pytest.mark.parametrize(
    ("path", "why", "out", "price"),
    [
        # Behind, or exactly at entry: closed at the checkpoint's open.
        ({DECIDES: BEHIND}, s.BEHIND, POINT, BEHIND),
        ({DECIDES: 0}, s.BEHIND, POINT, 0),
        ({DECIDES: -1, WAITS: AHEAD}, s.BEHIND, POINT, AHEAD),
        ({WAITS: AHEAD}, s.BEHIND, POINT, AHEAD),  # ahead only after the decision
        # Ahead, and the checkpoint's open is at or through the entry price.
        ({DECIDES: AHEAD, WAITS: BEHIND}, s.THROUGH, POINT, BEHIND),
        ({DECIDES: AHEAD, POINT: 0}, s.THROUGH, POINT, 0),
        ({DECIDES: AHEAD, POINT: -700}, s.THROUGH, POINT, -700),  # a gap
        # Ahead, and the old stop is touched from 12:00 to 12:15.
        ({DECIDES: AHEAD, WAITS: (400, 400, -1000, 400)}, "stop", WAITS, -1000),
        # Kept: the new stop counts from the checkpoint's own candle on.
        ({DECIDES: 1}, "time", ENTRY + 30 * DAY, 1),
        (
            {DECIDES: AHEAD, WAITS: (400, 400, -999, 400)},
            "time",
            ENTRY + 30 * DAY,
            AHEAD,
        ),
        ({DECIDES: AHEAD, POINT: (300, 300, 0, 300)}, s.AT_ENTRY, POINT, 0),
        (
            {DECIDES: AHEAD, POINT + 5 * DAY: (300, 300, -9, 300)},
            s.AT_ENTRY,
            POINT + 5 * DAY,
            0,
        ),
        # A gap through the entry price at night: filled at the worse open.
        (
            {DECIDES: AHEAD, POINT + 12 * HOUR: -300},
            s.AT_ENTRY,
            POINT + 12 * HOUR,
            -300,
        ),
        # The old stop before day 10 cancels all this.
        ({NOON + DAY: (0, 0, -1000, 0), DECIDES: AHEAD}, "stop", NOON + DAY, -1000),
    ],
)
def test_2b_at_day_10(
    side: int,
    path: dict[int, Any],
    why: str,
    out: int,
    price: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Moves are in the trade's direction, from the entry price."""

    def at(move: int | Bar) -> int | Bar:
        if isinstance(move, int):
            return PAID + side * move
        opened, best, worst, close = (PAID + side * one for one in move)
        return (opened, max(best, worst), min(best, worst), close)

    # The level goes back where it was after a candle with prices of its own.
    market = line_market({"BTCUSDT": {when: at(move) for when, move in path.items()}})
    account = account_of(market, monkeypatch, [(NOON, signal(side=side))])
    (t,) = account.replay("2b").trades
    assert (t.why, t.out, t.legs[0].price_out) == (why, out, PAID + side * price)
    stopped = why in ("stop", s.AT_ENTRY)
    assert t.free == (out + QUARTER if stopped else out)
    assert t.gross == pytest.approx(t.size * price / PAID, abs=D("1e-9"))
    assert t.risk == pytest.approx(D(5), abs=D("0.02"))  # as at its entry
    if why == s.AT_ENTRY and price == 0:
        # A plain stop at entry ends below zero after costs. Here a sell is paid funding.
        assert t.gross == 0 and t.net() - t.funding < 0
        assert side == SELL or t.net() < 0
    (old,) = account.replay(s.T1).trades
    if out <= POINT and why != s.AT_ENTRY:  # exactly as unchanged T1 closes it
        assert replace(t, member=old.member, why=old.why) == old
    else:
        assert old.out == POINT


@pytest.mark.parametrize("side", [BUY, SELL])
@pytest.mark.parametrize("ahead", [True, False])
def test_an_opposite_cross_at_the_checkpoint_goes_first(
    side: int, ahead: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    move = side * (AHEAD if ahead else BEHIND)
    market = line_market({"BTCUSDT": {DECIDES: PAID + move}})
    for cross, out, why in (
        (POINT - QUARTER, POINT, "own exit"),
        (POINT - DAY - QUARTER, POINT - DAY, "own exit"),  # an earlier one cancels it
        (POINT + DAY, POINT + DAY + QUARTER, "own exit"),
    ):
        if out > POINT and not ahead:
            out, why = POINT, s.BEHIND
        leaves = {("BTCUSDT", side): [cross]}
        account = account_of(market, monkeypatch, [(NOON, signal(side=side))], leaves)
        (t,) = account.replay("2b").trades
        assert (t.out, t.free, t.why) == (out, out, why)


def test_2b_uses_nothing_from_the_future(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever comes from 12:00 on, only the close of 12:00 decides."""
    enters = [(NOON, signal())]
    for decides, closed in ((PAID + 1, False), (PAID, True), (PAID - 1, True)):
        for later in (PAID + 900, PAID + 1, PAID - 900):
            path: dict[int, int | Bar] = {DECIDES: decides, POINT + QUARTER: later}
            account = account_of(line_market({"BTCUSDT": path}), monkeypatch, enters)
            (t,) = account.replay("2b").trades
            assert (t.why == s.BEHIND) is closed
            assert (t.out == POINT) is closed


def test_a_missing_candle_at_the_checkpoint_moves_it_as_t1s_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    market = line_market({"BTCUSDT": {POINT - QUARTER: PAID + 300}})
    tape = market.tape("BTCUSDT", "15m")
    gone = tape.index(POINT)
    for column, value in ((tape.open, 0), (tape.high, 0), (tape.low, bd.NO_LOW)):
        column[gone] = value
    account = account_of(market, monkeypatch, [(NOON, signal())])
    (old,), (t,) = (account.replay(name).trades for name in (s.T1, "2b"))
    # T1 ends at 12:30, so the candle that ended at 12:15 decides: ahead.
    assert old.out == POINT + QUARTER and t.why == "time"
    (marks,) = account.replays["2b"].at_day_10.values()
    assert marks == (ideas.DELAYED,)  # the deciding candle is there


def without(market: bd.Market, coin: str, times: Iterable[int]) -> bd.Market:
    """The market with these 15m candles missing."""
    tape = market.tape(coin, "15m")
    for at in times:
        place = tape.index(at)
        for column, value in ((tape.open, 0), (tape.high, 0), (tape.low, bd.NO_LOW)):
            column[place] = value
    return market


NIGHT = POINT - POINT % DAY + DAY  # midnight after the checkpoint


@pytest.mark.parametrize("before", [AHEAD, BEHIND])
@pytest.mark.parametrize(
    ("missing", "decides", "out", "marks"),
    [
        ([POINT], WAITS, POINT + QUARTER, (ideas.DELAYED,)),
        ([DECIDES], DECIDES - QUARTER, POINT, (ideas.SUBSTITUTED,)),
        ([DECIDES, POINT], WAITS, POINT + QUARTER, (ideas.DELAYED,)),
        (
            [POINT, WAITS],
            DECIDES,
            POINT + QUARTER,
            (ideas.DELAYED, ideas.SUBSTITUTED),
        ),
        # No open until his evening ends: 03:00 UTC, decided at 02:45, 08:15 Colombo.
        (
            range(POINT, NIGHT + HOUR, QUARTER),
            NIGHT + 150 * 60_000,
            NIGHT + 3 * HOUR,
            (ideas.DELAYED, ideas.AT_NIGHT),
        ),
        (
            range(POINT, NIGHT + 3 * HOUR, QUARTER),
            WAITS,
            NIGHT + 3 * HOUR,
            (ideas.DELAYED, ideas.SUBSTITUTED, ideas.AT_NIGHT),
        ),
    ],
)
def test_a_delayed_checkpoint_and_a_missing_candle_are_two_things(
    before: int,
    missing: Iterable[int],
    decides: int,
    out: int,
    marks: tuple[str, ...],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The close of ``decides`` is the last one known 15 minutes before the open, and
    everything around it says the opposite."""
    path: dict[int, int | Bar] = {
        POINT - 4 * QUARTER: PAID - before,
        decides: PAID + before,
        decides + QUARTER: PAID - before,
        out: PAID + 50,
    }
    market = without(line_market({"BTCUSDT": path}), "BTCUSDT", missing)
    account = account_of(market, monkeypatch, [(NOON, signal())])
    (old,), made = account.replay(s.T1).trades, account.replay("2b")
    (t,) = made.trades
    assert old.out == out and t.why == ("time" if before > 0 else s.BEHIND)
    assert list(made.at_day_10.values()) == [marks]
    shown = s.describe(made, account.replay(s.CUT), ())["at_day_10"]
    assert shown == {"decisions at day 10": 1} | {
        mark: int(mark in marks) for mark in s.MARKS
    }
    text = " ".join(s._version_lines("2b", s.describe(made, made, ())))
    assert all(f"{mark}: {shown[mark]}" in text for mark in s.MARKS)
    # An opposite cross at the checkpoint needs no decision and is not counted.
    if ideas.AT_NIGHT not in marks:
        leaves = {("BTCUSDT", BUY): [out - QUARTER]}
        account = account_of(market, monkeypatch, [(NOON, signal())], leaves)
        assert account.replay("2b").trades[0].why == "own exit"
        assert not account.replays["2b"].at_day_10


# ---- the end of the window ---------------------------------------------------------------------


def test_the_cut_is_for_entries_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """A cross after the last entry date still ends an open trade; the new signal it
    brings is left out in 2a, 2b and their T1, and not in unchanged T1."""
    last = bf.ms("2024-12-01") + 12 * HOUR
    market = line_market({}, days=61, start="2024-11-01")
    assert tr.Tools(market).end == bf.SCREEN_END
    cross = last + 8 * DAY
    enters = [
        (last, signal()),
        (last + DAY, signal("ETHUSDT")),  # 2 December
        (cross, signal(side=SELL)),
    ]
    leaves = {("BTCUSDT", BUY): [cross]}
    account = account_of(market, monkeypatch, enters, leaves)
    for name in (s.CUT, "2a", "2b"):
        (t,) = account.replay(name).trades
        assert (t.now, t.out, t.why) == (last, cross + QUARTER, "own exit")
        assert account.replays[name].refused == {bh.TOO_LATE: 2}
    assert [t.now for t in account.replay(s.T1).trades] == [last, last + DAY, cross]


@pytest.mark.parametrize(("key", "coin"), [(s.SEVEN, "BTCUSDT"), (s.SIX, "LTCUSDT")])
def test_no_later_cross_makes_a_late_entry_count(
    key: str, coin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The outside reviewer's two paths, equal up to the stop on 25 December. Only a cross
    on 27 December tells them apart. The seven-coin run of before took the loss with it
    and not without it; nothing that is judged takes it in either."""
    now = bf.ms("2024-12-24") + 12 * HOUR
    cross = bf.ms("2024-12-27") + 12 * HOUR
    market = until_the_end(key)
    tape = market.tape(coin, "15m")
    tape.low[tape.index(now + DAY)] = 9_000 * 10**8  # through the stop at 9,500
    monkeypatch.setattr(s, "REPLICAS", 20)
    for leaves in ({}, {(coin, BUY): [cross]}):
        account = account_of(
            market, monkeypatch, [(now, signal(coin, away=500))], leaves, key
        )
        earlier = account.replay(s.FIRST)
        if key == s.SEVEN and leaves:
            (t,) = earlier.trades
            assert (t.why, t.out, t.legs[0].price_out) == ("stop", now + DAY, 9_500)
            shown = s.figures(earlier, list(market.coins))["entered_after_2024-12-21"]
            assert shown["trades"] == 1
        else:
            assert earlier.refused == {bh.TOO_LATE: 1}
        for name in (s.T1, s.CUT, *s.VERSIONS):
            assert account.replay(name).refused == {bh.TOO_LATE: 1}, name
        assert coin in account.moments[now].allowed
        assert {one.trades for one in account.randoms()} == {0}
        assert any(
            coin in ideas.drawn(key, n, account.moments)[now] for n in range(1, 21)
        )


@pytest.mark.parametrize("key", [s.SEVEN, s.SIX])
def test_the_last_entry_dates(key: str, monkeypatch: pytest.MonkeyPatch) -> None:
    market = until_the_end(key)
    coin = next(iter(market.coins))
    ten, thirty = (s.T1, "1a", "3a"), (s.CUT, "2a", "2b")
    for text, taken in (
        ("2024-12-01", (*ten, *thirty)),
        ("2024-12-02", ten),
        ("2024-12-21", ten),
        ("2024-12-22", ()),
    ):
        for hour in (4, 16):  # his first and his last signal of that day
            now = bf.ms(text) + hour * HOUR
            account = account_of(market, monkeypatch, [(now, signal(coin))], None, key)
            ideas.check_time_exits(account.tools, account.unit)
            for name in (*ten, *thirty):
                assert len(account.replay(name).trades) == (name in taken), (text, name)


def test_a_time_exit_without_a_price_is_an_input_fault(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Neither a stop nor a later cross rescues it."""
    now = bf.ms("2024-12-21") + 12 * HOUR
    due = now + QUARTER + 10 * DAY
    for gone, fault in (
        (range(due, bf.SCREEN_END, QUARTER), True),
        (range(due, due + 4 * HOUR + 2 * QUARTER, QUARTER), False),  # 16:45 is there
        # Prices only after his evening: there is no open for him.
        (range(due, due + 5 * HOUR, QUARTER), True),
    ):
        market = without(until_the_end(s.SEVEN), "BTCUSDT", gone)
        for leaves in ({}, {("BTCUSDT", BUY): [now + DAY]}):
            account = account_of(market, monkeypatch, [(now, signal())], leaves)
            if fault:
                with pytest.raises(
                    ReadOnlyError, match="INPUT_FAULT: BTCUSDT.*10 days"
                ):
                    ideas.check_time_exits(account.tools, account.unit)
            else:
                ideas.check_time_exits(account.tools, account.unit)
    now = bf.ms("2024-12-01") + 12 * HOUR
    gone = range(now + QUARTER + 30 * DAY, bf.SCREEN_END, QUARTER)
    market = without(until_the_end(s.SEVEN), "BTCUSDT", gone)
    account = account_of(market, monkeypatch, [(now, signal())])
    with pytest.raises(ReadOnlyError, match="after 30 days"):
        ideas.check_time_exits(account.tools, account.unit)
    # A signal that is too late, or outside his hours, needs no price.
    late = [(now + 25 * DAY, signal()), (now + 8 * HOUR, signal())]
    account = account_of(market, monkeypatch, late)
    ideas.check_time_exits(account.tools, account.unit)


def test_an_input_fault_stops_the_run_before_anything_is_judged(
    ran: Ran, markets: dict[str, bd.Market], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, folders, earlier = ran
    seen: list[str] = []
    real = s.Account.replay

    def fault(tools: tr.Tools, member: bh.Member) -> None:
        if "AVAXUSDT" in tools.market.coins:
            raise ReadOnlyError("INPUT_FAULT: made up")

    monkeypatch.setattr(s, "check_time_exits", fault)
    monkeypatch.setattr(
        s.Account, "replay", lambda self, name: seen.append(name) or real(self, name)
    )
    with pytest.raises(ReadOnlyError, match="INPUT_FAULT"):
        s.run(markets, s.SYNTHETIC_MINIMUMS, folders, earlier)
    assert seen == [s.FIRST, s.FIRST]


def until_the_end(key: str) -> bd.Market:
    """SYNTHETIC: flat prices to the last candle of 2024."""
    if key == s.SEVEN:
        return line_market({}, days=61, start="2024-11-01")
    first, made = bf.ms("2024-11-01"), {}
    for coin in (*bf.CHECK_COINS, check.BTC):
        quarters, hours = (
            [
                [str(first + i * step), "10000", str(10_100 if i < 20 else 10_000)]
                + [str(9_900 if i < 20 else 10_000), "10000", "9"]
                for i in range(61 * DAY // step)
            ]
            for step in (QUARTER, HOUR)
        )
        limits = bd.SCREEN if coin == check.BTC else check.CHECK
        made[coin] = bd.coin_data(coin, quarters, hours, [], limits=limits)
    btc = made.pop(check.BTC)
    return check.check_market(made, btc, True, {})


# ---- 2a and 2b, and the limits --------------------------------------------------------------------


def lines_in(account: s.Account, name: str) -> list[dict[str, str]]:
    return list(s._lines(account.trades.data(), name, s.SAID[name]))


def test_2a_and_2b_differ_and_do_not_depend_on_the_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path: dict[int, int | Bar] = {
        DECIDES: PAID + 500,
        POINT + DAY: PAID - 200,
        POINT + 3 * DAY: PAID + 900,
    }
    market = line_market({"BTCUSDT": path, "ETHUSDT": {DECIDES: PAID - 300}})
    enters = [(NOON, signal()), (NOON, signal("ETHUSDT"))]
    seen = []
    for order in (["2a", "2b", s.T1], [s.T1, "2b", "2a"], ["2b"], ["2a"]):
        account = account_of(market, monkeypatch, enters)
        for name in order:
            account.replay(name)
        seen.append({name: lines_in(account, name) for name in order})
    assert seen[0]["2a"] == seen[1]["2a"] == seen[3]["2a"]
    assert seen[0]["2b"] == seen[1]["2b"] == seen[2]["2b"]
    whole = [(t["coin"][:3], t["exit"], t["price_out"]) for t in seen[0]["2a"]]
    moved = [(t["coin"][:3], t["exit"], t["price_out"]) for t in seen[0]["2b"]]
    assert whole == [
        ("BTC", "time", "10900.000000000"),
        ("ETH", "time", "9700.000000000"),
    ]
    assert moved == [
        ("BTC", s.AT_ENTRY, "9800.000000000"),
        ("ETH", s.BEHIND, "9700.000000000"),
    ]


FOUR = ("BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT")


def test_a_moved_stop_frees_no_room(monkeypatch: pytest.MonkeyPatch) -> None:
    """Four trades with their stop at entry still count with the risk of their entry."""
    paths: dict[str, dict[int, int | Bar]] = {c: {DECIDES: PAID + 500} for c in FOUR}
    paths["BTCUSDT"][POINT + 5 * DAY] = PAID - 1  # its stop at entry ends it
    enters = [(NOON, signal(coin)) for coin in FOUR]
    later = POINT - QUARTER + 2 * DAY
    enters += [(later, signal("XRPUSDT")), (later, signal("DOGEUSDT", SELL))]
    enters += [(later + 5 * DAY, signal("XRPUSDT"))]
    account = account_of(line_market(paths, days=60), monkeypatch, enters)
    made = account.replay("2b")
    assert [(t.coin, t.now) for t in made.trades[4:]] == [
        ("DOGEUSDT", later),  # the other side has its own limit
        ("XRPUSDT", later + 5 * DAY),  # after one of the four has ended
    ]
    assert made.refused == {bh.OVER_RISK: 1} and made.for_an_old_one == 1
    # In unchanged T1 all four were closed at day 10, and there was room.
    assert len(account.replay(s.T1).trades) == 6
    assert account.replays[s.T1].for_an_old_one == 0


@pytest.mark.parametrize("opposite", [250, 200])
def test_the_count_of_the_2_percent_limit_looks_at_no_other_limit(
    opposite: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The outside reviewer's case. Without the old buy the risk is 20, but with a sell of
    250 the positions would be 1,050; with one of 200 they would be 1,000. The count is
    one in both, and the words say what it leaves open."""
    old, young = NOON, NOON + 11 * DAY
    later = young + DAY
    sizes = {"BTCUSDT": 100, "ETHUSDT": 200, "BNBUSDT": 200, "SOLUSDT": 200}
    enters = [
        (old if coin == "BTCUSDT" else young, signal(coin, away=5 * PAID // size))
        for coin, size in sizes.items()
    ]
    enters += [(young, signal("DOGEUSDT", SELL, 5 * PAID // opposite))]
    enters += [(later, signal("XRPUSDT", away=250))]
    market = line_market({"BTCUSDT": {DECIDES: PAID + 100}}, days=60)
    account = account_of(market, monkeypatch, enters)
    made = account.replay("2b")
    assert [round(t.size) for t in made.trades] == [100, 200, 200, 200, opposite]
    assert made.refused == {bh.OVER_RISK: 1} and made.for_an_old_one == 1
    # Taken away for real, the 100% limit refuses it in the first case alone.
    account = account_of(market, monkeypatch, enters[1:])
    assert account.replay("2b").refused == ({bh.OVER_BOOK: 1} if opposite > 200 else {})
    text = " ".join(s._version_lines("2b", s.describe(made, made, ())))
    assert "of these, 1 would clear that limit alone if the trades" in text
    assert "Other limits may still have refused them." in text


@pytest.mark.parametrize("side", [BUY, SELL])
@pytest.mark.parametrize(
    ("path", "cross", "why", "room"),
    [
        ({DECIDES: BEHIND}, False, s.BEHIND, True),
        ({DECIDES: AHEAD, POINT: 0}, False, s.THROUGH, True),
        ({DECIDES: AHEAD, POINT: BEHIND}, False, s.THROUGH, True),
        ({DECIDES: AHEAD}, True, "own exit", True),
        # The old stop in the last candle before: free when that candle has ended.
        ({DECIDES: AHEAD, WAITS: (0, 0, -1000, 0)}, False, "stop", True),
        # Kept, or stopped at entry inside the checkpoint's own candle: no place yet.
        ({DECIDES: AHEAD}, False, "time", False),
        ({DECIDES: AHEAD, POINT: (300, 300, 0, 300)}, False, s.AT_ENTRY, False),
    ],
)
def test_a_new_signal_needs_the_last_place_at_the_checkpoint(
    side: int,
    path: dict[int, Any],
    cross: bool,
    why: str,
    room: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def at(move: int | Bar) -> int | Bar:
        if isinstance(move, int):
            return PAID + side * move
        prices = [PAID + side * one for one in move]
        return (prices[0], max(prices), min(prices), prices[3])

    paths: dict[str, dict[int, int | Bar]] = {
        "SOLUSDT": {when: at(move) for when, move in path.items()}
    }
    # Four trades fill the 2%; three of them began a day later, so only one is at day 10.
    enters = [(NOON, signal("SOLUSDT", side))]
    enters += [(NOON + DAY, signal(coin, side)) for coin in FOUR[:3]]
    enters += [(POINT - QUARTER, signal("XRPUSDT", side))]
    leaves = {("SOLUSDT", side): [POINT - QUARTER]} if cross else {}
    account = account_of(line_market(paths), monkeypatch, enters, leaves)
    made = account.replay("2b")
    assert made.trades[0].why == why and made.trades[0].coin == "SOLUSDT"
    assert (made.trades[-1].coin == "XRPUSDT") is room
    assert made.refused == ({} if room else {bh.OVER_RISK: 1})


# ---- 3a: the ranking ----------------------------------------------------------------------------------


def four_hours(
    closes: dict[str, list[int | None]], start: str = "2022-03-01"
) -> bd.Market:
    """SYNTHETIC: the closes of the 4h candles of each coin; None: none was made."""
    first, coins = bf.ms(start), {}
    for coin, values in closes.items():
        tape = bd.Tape(coin, "4h")
        for i, value in enumerate(values):
            if value is not None:
                tape.add(first + i * 4 * HOUR, (value, value, value, value, 1, -1))
        coins[coin] = bd.CoinData({"4h": tape}, ())
    return bd.Market(coins, True, {})


def test_the_ratio_and_its_four_other_cases() -> None:
    """31 closes from t - 124 h to t - 4 h. t is the close of candle 39."""
    now = START + 40 * 4 * HOUR
    up = [100 + i for i in range(40)]
    zigzag = [100 + 10 * (i % 2) for i in range(40)]
    late: list[int | None] = [None] * 9 + up[9:]
    just: list[int | None] = [None] * 8 + up[8:]
    gap: list[int | None] = [*up[:20], None, *up[21:]]
    made = {
        "BTCUSDT": up,
        "ETHUSDT": zigzag,
        "BNBUSDT": [100] * 40,  # no movement at all
        "SOLUSDT": late,
        "XRPUSDT": gap,
        "DOGEUSDT": just,
        "ADAUSDT": [*range(200, 170, -1), 170, *[171] * 9],
    }
    market = four_hours(made)
    found = {coin: ideas.efficiency(market, coin, now) for coin in made}
    walk = made["ADAUSDT"][8:39]
    path = sum(abs(b - a) for a, b in zip(walk, walk[1:], strict=False))
    assert found == {
        "BTCUSDT": Fraction(1),
        "ETHUSDT": Fraction(0),  # 30 steps there and back
        "BNBUSDT": Fraction(0),
        "SOLUSDT": ideas.NOT_LISTED,
        "XRPUSDT": ideas.MISSING,
        "DOGEUSDT": Fraction(1),
        "ADAUSDT": Fraction(abs(walk[-1] - walk[0]), path),
    }
    assert 0 < found["ADAUSDT"] < 1  # type: ignore[operator]
    # The candle that gives the signal, and the one before the first close, do not count.
    for i in (7, 39):
        other = list(up)
        other[i] = 120
        changed = four_hours(made | {"BTCUSDT": other})
        assert ideas.efficiency(changed, "BTCUSDT", now) == 1
    for i in (8, 38):
        other = list(up)
        other[i] = 120
        changed = four_hours(made | {"BTCUSDT": other})
        assert ideas.efficiency(changed, "BTCUSDT", now) != 1
    # A gap is not bridged by reaching further back, and after 31 closes it is over.
    assert ideas.efficiency(market, "XRPUSDT", now - 4 * HOUR) == ideas.MISSING
    assert ideas.efficiency(four_hours({"XRPUSDT": [*gap, *range(140, 160)]}),
                            "XRPUSDT", now + 13 * 4 * HOUR) != ideas.MISSING  # fmt: skip
    # Rows of the file check: a candle missing at the very end is missing too.
    assert ideas.efficiency(market, "BTCUSDT", now + 8 * HOUR) == ideas.MISSING


def test_the_upper_half_and_the_ties() -> None:
    coins = bf.DESIGN_COINS

    def of(*values: Any) -> ideas.Moment:
        return ideas.rank(0, dict(zip(coins, values, strict=False)))

    one = of(*(Fraction(n, 10) for n in (1, 2, 3, 4, 5, 6, 7)))
    assert one.allowed == set(coins[3:]) and one.ranked == coins
    # Equal: the coin that comes first in the order of the account.
    assert of(*[Fraction(1, 2)] * 7).allowed == set(coins[:4])
    tie = of(*(Fraction(n, 9) for n in (1, 3, 3, 3, 3, 3, 9)))
    assert tie.allowed == {coins[1], coins[2], coins[3], coins[6]}
    assert of(*[Fraction(1, 2)] * 6).allowed == set(coins[:3])
    gone = of(ideas.MISSING, ideas.NOT_LISTED, *[Fraction(n, 9) for n in range(5)])
    assert gone.ranked == coins[2:] and gone.allowed == set(coins[4:])
    assert [gone.reason(coin) for coin in (coins[0], coins[1], coins[2], coins[6])] == [
        ideas.MISSING,
        ideas.NOT_LISTED,
        ideas.LOWER_HALF,
        None,
    ]
    assert of(ideas.MISSING, Fraction(0)).allowed == {coins[1]}  # one ranked coin
    none = of(ideas.MISSING, ideas.NOT_LISTED)
    assert none.ranked == () and none.allowed == frozenset()


def test_a_coin_that_is_not_ranked_is_not_traded_and_says_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    market = line_market({})
    now = NOON + 5 * DAY
    enters = [(now, signal(coin)) for coin in bf.DESIGN_COINS]
    account = account_of(market, monkeypatch, enters)
    hole = market.tape("ETHUSDT", "4h")
    hole.open[hole.index(now - 3 * DAY)] = 0
    market.tape("BNBUSDT", "4h").first += 40 * 4 * HOUR
    made = account.replay("3a")
    assert {coin: why for (coin, _, _), why in made.left.items()} == {
        "ETHUSDT": ideas.MISSING,
        "BNBUSDT": ideas.NOT_LISTED,
        "DOGEUSDT": ideas.LOWER_HALF,
        "ADAUSDT": ideas.LOWER_HALF,
    }
    # The coins stand still and are equal: the order of the account.
    assert [t.coin for t in made.trades] == ["BTCUSDT", "SOLUSDT", "XRPUSDT"]
    listed = s._lines(account.signals.data(), "3a", s.SAID["3a"])
    assert Counter(one["what"] for one in listed) == {
        "trade": 3, ideas.LOWER_HALF: 2, ideas.MISSING: 1, ideas.NOT_LISTED: 1,
    }  # fmt: skip


# ---- the random accounts ----------------------------------------------------------------------------------


def test_the_draws_are_the_named_ones() -> None:
    """The routine once more, from its description in the report."""
    for account, number in (("seven", 1), ("six", 2)):
        for replica in (1, 2, 1000):
            twister = random.Random(20261229 * 100_000 + 10_000 * number + replica)
            rng = ideas.stream(account, replica)
            for coins in (*ideas.EXAMPLE_MOMENTS, tuple("ABCDE")):
                count, left, mine = (len(coins) + 1) // 2, list(coins), []
                while len(mine) < count:
                    x = twister.getrandbits(32)
                    if x < 2**32 // len(left) * len(left):
                        mine.append(left[x % len(left)])
                        left.remove(mine[-1])
                assert ideas.draw(rng, coins, count) == tuple(mine)
    assert ideas.example("seven") == ["GEBD", "ABE", "C"]
    assert ideas.example("six") == ["CAFB", "BFC", "C"]
    # Evenly: each of seven coins comes about four times in seven.
    seen = Counter(
        coin
        for replica in range(1, 3001)
        for coin in ideas.draw(ideas.stream("seven", replica), "ABCDEFG", 4)
    )
    assert all(abs(n - 3000 * 4 / 7) < 110 for n in seen.values())


def test_a_draw_above_the_last_whole_multiple_is_drawn_again() -> None:
    class Given:
        def __init__(self) -> None:
            self.values = iter([2**32 - 1, 2**32 - 4, 2**32 - 5, 3])

        def getrandbits(self, bits: int) -> int:
            return next(self.values)

    # 2**32 is 4 above a multiple of 7: the two largest are drawn again.
    rng: Any = Given()
    assert ideas.draw(rng, "ABCDEFG", 2) == ("G", "D")


def test_one_shared_draw_at_one_moment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Several signals of one moment share a draw, and what an account holds or is
    refused changes no later draw."""
    later = NOON + 2 * DAY
    many = [(NOON, signal(coin)) for coin in bf.DESIGN_COINS]
    after = [(later, signal(coin, SELL)) for coin in bf.DESIGN_COINS]
    market = line_market({})
    wide = account_of(market, monkeypatch, many + after)
    few = account_of(market, monkeypatch, many[:1] + after)
    # A narrow stop makes each position large: the 100% limit refuses some.
    tight = account_of(
        market,
        monkeypatch,
        [(now, replace(e, stop_distance=D(110))) for now, e in many] + after,
    )
    assert list(wide.moments) == [NOON, later]
    assert wide.moments[NOON].ranked == ()  # three days of candles are too few
    now, then = NOON + 10 * DAY, NOON + 21 * DAY  # the first trades have ended
    shifted = [
        [(now if at == NOON else then, e) for at, e in one.unit.said.enters]
        for one in (wide, few, tight)
    ]
    accounts = [account_of(market, monkeypatch, enters) for enters in shifted]
    for replica in (1, 2, 3):
        draws = [ideas.drawn("seven", replica, one.moments) for one in accounts]
        assert draws[0] == draws[1] == draws[2] and list(draws[0]) == [now, then]
        assert len(draws[0][now]) == len(draws[0][then]) == 4
    monkeypatch.setattr(s, "REPLICAS", 3)
    made = [one.randoms() for one in accounts]
    assert [one.trades for one in made[0]] == [8] * 3
    assert all(one.trades < 8 for one in made[2])  # refused, and the draws were equal


# ---- the lines, and what goes on ----------------------------------------------------------------------------


def day(text: str) -> int:
    return bf.ms(text) // DAY


def result(days: dict[str, str]) -> ideas.Result:
    booked = {day(when): D(value) for when, value in days.items()}
    return ideas.Result(sum(booked.values(), D(0)), booked)


NOTHING = result({"2021-01-05": "-10", "2024-06-01": "50"})


def met(one: ideas.Judged) -> dict[str, bool]:
    return {line.name: line.met for line in one.lines}


def steady(
    gain: str = "1", years: tuple[int, ...] = (2021, 2022, 2023)
) -> dict[str, str]:
    """A gain on the 10th of every month of these years."""
    return {f"{y}-{m:02}-10": gain for y in years for m in range(1, 13)}


BASE = {"2021-01-05": "-10", "2024-06-01": "50"}


def test_each_line_at_its_edge() -> None:
    good = ideas.judge("2a", result(BASE | steady()), NOTHING, ideas.STAGE_A)
    assert good.passed and list(met(good)) == ["A1", "A2", "A3", "A4", "A5"]
    # A3: two years are too few, and 2020 is not one of the four.
    two = BASE | steady(years=(2020, 2021, 2022)) | {"2020-06-10": "0"}
    two = {k: v for k, v in two.items() if k >= "2020-07"}
    assert met(ideas.judge("2a", result(two), NOTHING, ideas.STAGE_A)) == {
        "A1": True, "A2": True, "A3": False, "A4": True, "A5": True,
    }  # fmt: skip
    # A4: an equal fall is not larger.
    deep = BASE | steady() | {"2021-01-05": "-10.000000001"}
    assert good.lines[3].found == good.lines[3].against == 10
    assert not met(ideas.judge("2a", result(deep), NOTHING, ideas.STAGE_A))["A4"]
    # A5: everything came in one month; exactly zero is left.
    one = BASE | {"2022-03-10": "30", "2022-03-20": "30"}
    judged = ideas.judge("2a", result(one), NOTHING, ideas.STAGE_A)
    assert judged.lines[4].found == 0 and not met(judged)["A5"] and met(judged)["A1"]
    assert "2022-03" in judged.lines[4].what
    more = one | {"2022-04-01": "0.000000001"}
    assert met(ideas.judge("2a", result(more), NOTHING, ideas.STAGE_A))["A5"]
    # Stage B asks for A1, A4 and A5 alone, and for 3a A6 too.
    b = ideas.judge("2a", result(BASE | steady()), NOTHING, ideas.STAGE_B)
    assert list(met(b)) == ["A1", "A4", "A5"]
    b = ideas.judge("3a", result(BASE), NOTHING, ideas.STAGE_B, [D(0)] * 1000)
    assert list(met(b)) == ["A1", "A4", "A5", "A6"]


def test_the_score_line_is_the_score_of_the_daily_difference() -> None:
    mine = result(BASE | steady("1") | steady("-0.5", (2024,)))
    difference = [
        mine.days.get(d, D(0)) - NOTHING.days.get(d, D(0))
        for d in range(day("2020-07-01"), day("2025-01-01"))
    ]
    judged = ideas.judge("2a", mine, NOTHING, ideas.STAGE_A)
    assert judged.score == judged.lines[1].found == bt.score(difference)
    low, high = replace(judged, score=D("0.99")), judged.score
    assert low.score is not None and high is not None and high >= 1


def test_equal_paths_and_an_undefined_score_do_not_pass() -> None:
    same = ideas.judge("2a", NOTHING, NOTHING, ideas.STAGE_A)
    assert same.score is None and same.lines[1].found is None
    assert met(same) == {
        "A1": False, "A2": False, "A3": False, "A4": True, "A5": False,
    }  # fmt: skip
    assert s._judged(same)[1]["found"] == "not calculable"


@pytest.mark.parametrize(
    ("below", "equal", "passes"),
    [(900, 0, True), (899, 101, False), (900, 100, True), (899, 1, False)],
)
def test_a_tie_at_the_900th_random_total(below: int, equal: int, passes: bool) -> None:
    mine = result(BASE | steady())
    randoms = [mine.total - 1] * below + [mine.total] * equal
    randoms += [mine.total + 1] * (1000 - len(randoms))
    judged = ideas.judge("3a", mine, NOTHING, ideas.STAGE_A, randoms)
    assert met(judged)["A6"] is passes and judged.passed is passes
    # Fewer than 1,000 replays never pass.
    assert not ideas.judge("3a", mine, NOTHING, ideas.STAGE_A, randoms[:999]).passed


def said(version: str, score: str | None, fails: str = "") -> ideas.Judged:
    lines = tuple(
        ideas.Line(name, "", None, None, name != fails) for name in ideas.STAGE_A
    )
    return ideas.Judged(version, lines, None if score is None else D(score))


def test_at_most_one_exit_goes_on() -> None:
    def goes(**given: ideas.Judged) -> dict[str, str | None]:
        rest = {"1a": said("1a", "1", "A2"), "3a": said("3a", "1", "A6")}
        return ideas.go_on(rest | {name[1:]: one for name, one in given.items()})

    both = goes(_2a=said("2a", "1.2"), _2b=said("2b", "1.3"))
    assert both == {"idea 1": None, "idea 2": "2b", "idea 3": None}
    assert goes(_2a=said("2a", "1.3"), _2b=said("2b", "1.3"))["idea 2"] == "2a"
    # The one with the higher A2 fails A4: the other one goes on.
    better = said("2a", "3", "A4")
    assert goes(_2a=better, _2b=said("2b", "1.1"))["idea 2"] == "2b"
    assert goes(_2a=better, _2b=said("2b", "1.1", "A5"))["idea 2"] is None


# ---- a second program for the whole way ----------------------------------------------------------------------


Ran = tuple[s.Study, dict[str, Path], dict[str, s.Earlier]]
EVERY: dict[str, str | None] = {"idea 1": "1a", "idea 2": "2b", "idea 3": "3a"}


@pytest.fixture(scope="module")
def markets() -> dict[str, bd.Market]:
    return s.synthetic_markets()


@pytest.fixture(scope="module")
def ran(markets: dict[str, bd.Market], tmp_path_factory: pytest.TempPathFactory) -> Ran:
    """Every version walks through both stages, whatever its lines say."""
    folders, earlier = s.synthetic_earlier(markets, tmp_path_factory.mktemp("old"))
    study = s.run(
        markets, s.SYNTHETIC_MINIMUMS, folders, earlier, choose=lambda judged: EVERY
    )
    return study, folders, earlier


class Again(second.Plain):
    """The plain program of the hand view's own test, with this text's exits, last entry
    dates and choices, written once more from its words."""

    def __init__(self, m: bd.Market, name: str, whole: bool) -> None:
        super().__init__(m)
        self.name, self.whole = name, whole

    def one(self, member: bh.Member, now: int, e: bl.Enter) -> dict[str, Any] | str:
        days = {"2a": 30, "2b": 30, s.CUT: 30, s.FIRST: 10 if self.whole else 0}.get(
            self.name, 10
        )
        entry = now + QUARTER
        if days and self.inside(now) and self.inside(entry):
            if entry + days * DAY >= self.end:
                return bh.TOO_LATE
        hours = 720 if self.name == "2a" else 240
        t1 = replace(member, column=replace(member.column, hours=hours))
        made = super().one(t1, now, e)
        if self.name != "2b" or isinstance(made, str) or made["why"] != "time":
            return made
        bars, point, side = self.bars[e.coin], made["out"], e.side
        paid = bars[entry].open
        crosses = [at for at in member.said.leaves[e.coin, side] if at > now]
        cross = self.wait(crosses[0] + QUARTER) if crosses else self.end
        if cross == point:
            return made | {"why": "own exit"}
        if side * (bars[point - 2 * QUARTER].close - paid) <= 0:
            return made | {"why": s.BEHIND}
        if side * (bars[point].open - paid) <= 0:
            return made | {"why": s.THROUGH}
        last = self.wait(entry + 30 * DAY)
        out, why = (cross, "own exit") if cross < last else (last, "time")
        got, free = bars[out].open, out
        for at in range(point, out, QUARTER):
            c = bars[at]
            if side * ((c.low if side > 0 else c.high) - paid) <= 0:
                got = c.open if side * (c.open - paid) < 0 else paid
                out, free, why = at, at + QUARTER, s.AT_ENTRY
                break
        q, rate = made["size"] / paid, D("0.0010")
        if e.coin in ("BTCUSDT", "ETHUSDT"):
            rate = D("0.0008")
        booked: dict[int, Decimal] = defaultdict(Decimal)
        booked[entry // DAY] -= D("1.5") * rate * q * paid
        booked[out // DAY] -= D("1.5") * rate * q * got
        before = paid
        for midnight in range((entry // DAY + 1) * DAY, out + 1, DAY):
            price = bars[midnight - QUARTER].close
            booked[midnight // DAY - 1] += side * q * (price - before)
            before = price
        booked[out // DAY] += side * q * (got - before)
        for at, paid_rate in self.fund[e.coin].items():
            if entry < at <= out:
                booked[at // DAY] -= side * q * bars[at].open * paid_rate
        return made | {"out": out, "free": free, "why": why, "days": booked}

    def wild(self) -> set[int]:
        """The days after whose end the market is wild, from BTC's daily candles."""
        tape = self.m.tape("BTCUSDT", "1d")
        c = [tape.candle(i) for i in range(len(tape))]
        reach = [
            max(b.high, a.close) - min(b.low, a.close)
            for a, b in zip(c, c[1:], strict=False)
        ]
        atr, shares, found = sum(reach[:14]) / 14, [], set()
        for i in range(14, len(c)):
            if i > 14:
                atr = (atr * 13 + reach[i - 1]) / 14
            shares.append(atr / c[i].close)
            if len(shares) >= 365 and shares[-1] > median(shares[-365:]):
                found.add(c[i].close_ms // DAY)  # the day on which it is known
        return found

    def straight(self, now: int) -> list[str]:
        """The coins 3a may trade at this moment."""
        four, found = 4 * HOUR, []
        for place, coin in enumerate(self.m.coins):
            ends = [now - k * four - QUARTER for k in range(31, 0, -1)]
            if not all(at in self.bars[coin] for at in (ends[0] - four, *ends)):
                continue
            closes = [self.bars[coin][at].close for at in ends]
            path = sum(abs(b - a) for a, b in zip(closes, closes[1:], strict=False))
            ratio = Fraction(abs(closes[-1] - closes[0])) / Fraction(path)
            found.append((-ratio, place, coin))
        return [coin for _, _, coin in sorted(found)[: -(-len(found) // 2)]]

    def replay(self, member: bh.Member) -> list[dict[str, Any]]:
        enters = member.said.enters
        if self.name == "1a":
            wild = self.wild()
            enters = [one for one in enters if one[0] // DAY not in wild]
        if self.name == "3a":
            may = {now: self.straight(now) for now, _ in enters}
            enters = [one for one in enters if one[1].coin in may[one[0]]]
        return self.group([replace(member, said=tr.Said(enters, member.said.leaves))])[
            0
        ]


@pytest.mark.parametrize("key", [s.SEVEN, s.SIX])
def test_a_second_program_gives_the_same_trades_and_days(
    key: str, ran: Ran, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(second, "MINIMUMS", s.SYNTHETIC_MINIMUMS)
    account, seen = ran[0].accounts[key], set()
    plain = Again(account.market, "", key == s.SIX)
    for name, replay in account.replays.items():
        plain.name = name
        trades = plain.replay(account.unit)
        assert [
            (t.coin, t.side, t.now, t.entry, t.out, t.free, t.why)
            for t in replay.trades
        ] == [
            (*t["key"][1:], t["entry"], t["out"], t["free"], t["why"]) for t in trades
        ], name
        days: dict[int, Decimal] = defaultdict(Decimal)
        for mine, other in zip(replay.trades, trades, strict=True):
            net = sum(other["days"].values())
            assert mine.net() == pytest.approx(net, abs=D("1e-9"))
            assert mine.risk == pytest.approx(other["risk"], abs=D("1e-9"))
            for when, value in other["days"].items():
                days[when] += value
            seen.add((name, mine.why))
        for when in days.keys() | replay.days.keys():
            booked = replay.days.get(when, D(0))
            assert booked == pytest.approx(days[when], abs=D("1e-9"))
    assert set(account.replays) == set(s.ROWS) - ({"2a"} if key == s.SIX else set())
    wanted = {"stop", "own exit", "time", s.BEHIND, s.AT_ENTRY}
    assert {why for name, why in seen if name == "2b"} >= wanted - {s.BEHIND}
    assert account.replays["1a"].left and account.replays["3a"].left


def test_the_random_accounts_are_full_replays(
    ran: Ran, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(second, "MINIMUMS", s.SYNTHETIC_MINIMUMS)
    account = ran[0].accounts[s.SIX]
    plain, unit = Again(account.market, "3a", True), account.unit
    counts = {now: len(plain.straight(now)) for now, _ in unit.said.enters}
    plain.name = "a random account"
    made = ran[0].randoms[s.SIX]
    assert len(made) == 1000 and len({one.total for one in made}) > 900
    for replica in (1, 2, 1000):
        rng, may = ideas.stream("six", replica), {}
        for now in sorted(counts):
            may[now] = ideas.draw(rng, bf.CHECK_COINS, counts[now])
        enters = [one for one in unit.said.enters if one[1].coin in may[one[0]]]
        trades = plain.replay(replace(unit, said=tr.Said(enters, unit.said.leaves)))
        total = sum(sum(t["days"].values()) for t in trades)
        assert made[replica - 1].trades == len(trades)
        assert made[replica - 1].total == pytest.approx(total, abs=D("1e-9"))
        held = sum(t["size"] * (t["out"] - t["entry"]) for t in trades) / HOUR
        assert made[replica - 1].position_hours == pytest.approx(held, abs=D("1e-6"))


# ---- the first check ---------------------------------------------------------------------------------------------


def test_the_two_earlier_runs_are_the_posted_ones() -> None:
    known = {key: (one.total, one.trades) for key, one in s.EARLIER.items()}
    assert known == {s.SEVEN: ("1163.45", 759), s.SIX: ("494.61", 692)}
    assert s.EARLIER[s.SEVEN].sha256.startswith("f29c4b81")
    assert s.EARLIER[s.SIX].sha256.startswith("dbb9127a")


def rewritten(
    folder: Path, old: s.Earlier, file: str, change: Any, to: Path
) -> tuple[Path, s.Earlier]:
    """The saved files with one of them changed, and their hashes made to fit."""
    to.mkdir()
    for path in folder.iterdir():
        (to / path.name).write_bytes(path.read_bytes())
    report = json.loads((to / old.report).read_bytes())
    if file:
        name = f"{old.lists}{file}.csv.gz"
        lines = list(
            csv.DictReader(
                io.StringIO(gzip.decompress((to / name).read_bytes()).decode())
            )
        )
        change(
            [one for one in lines if one["row"] == old.row and one["view"] == hs.HAND],
            lines,
        )
        data = gzip.compress(hs._csv(lines))
        (to / name).write_bytes(data)
        report["tables"][name] = hashlib.sha256(data).hexdigest()
    else:
        change(next(one for one in report["rows"] if one["view"] == hs.HAND))
    raw = json.dumps(report).encode()
    (to / old.report).write_bytes(raw)
    return to, replace(old, sha256=hashlib.sha256(raw).hexdigest())


def put(field: str, value: str) -> Any:
    def change(rows: list[dict[str, str]], lines: Any) -> None:
        assert rows[3][field] != value
        rows[3][field] = value

    return change


@pytest.mark.parametrize(
    ("file", "change", "named"),
    [
        ("trades", put("exit_time", "2021-08-01 12:15"), "trades: exit_time (1)"),
        ("trades", put("exit", "time out"), "trades: exit (1)"),
        ("trades", put("size", "1.000000"), "trades: size (1)"),
        ("trades", put("after_costs_1_5x", "0.000000001"), "trades: after_costs_1_5x (1)"),
        ("trades", put("entry_time", "2021-08-01 12:15"), "trades: entry_time (1)"),
        ("trades", lambda rows, lines: lines.remove(rows[5]), "trades: only in this replay (1)"),
        ("trades", put("side", "0"), "trades: only in the saved list (1)"),
        ("days", put("usdt", "0.000000001"), "days: usdt (1)"),
        ("signals", put("what", "another word"), "signals: what (1)"),
        ("", lambda row: row["figures"].update(largest_fall_1_5x="1.000"), "figure largest_fall_1_5x"),
        ("", lambda row: row["years"].update({"2022": "1.000"}), "figure years"),
    ],
)  # fmt: skip
@pytest.mark.parametrize("key", [s.SEVEN, s.SIX])
def test_any_difference_stops_the_run_and_is_named(
    key: str, file: str, change: Any, named: str, ran: Ran, tmp_path: Path
) -> None:
    study, folders, earlier = ran
    folder, old = rewritten(folders[key], earlier[key], file, change, tmp_path / "x")
    account = study.accounts[key]
    assert s.first_check(account, folders[key], earlier[key])["differences"] == "none"
    with pytest.raises(ReadOnlyError) as problem:
        s.first_check(account, folder, old)
    assert str(problem.value).startswith("FIRST_CHECK_FAILED")
    assert named in str(problem.value) and s.NAMES[key] in str(problem.value)


def test_no_version_runs_before_both_checks_are_done(
    ran: Ran, markets: dict[str, bd.Market], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, folders, earlier = ran
    seen: list[str] = []
    real = s.Account.replay
    monkeypatch.setattr(
        s.Account, "replay", lambda self, name: seen.append(name) or real(self, name)
    )
    for wrong, named in (
        ({"trades": earlier[s.SIX].trades + 1}, "the posted number of trades"),
        ({"total": "1.00"}, "the posted total"),
        ({"sha256": "0" * 64}, "WRONG_LISTS"),
    ):
        olds = earlier | {s.SIX: replace(earlier[s.SIX], **wrong)}  # type: ignore[arg-type]
        with pytest.raises(ReadOnlyError, match=named):
            s.run(markets, s.SYNTHETIC_MINIMUMS, folders, olds)
    assert set(seen) == {s.FIRST}


def test_a_list_that_is_not_the_reports_is_refused(ran: Ran, tmp_path: Path) -> None:
    study, folders, earlier = ran
    for path in folders[s.SIX].iterdir():
        (tmp_path / path.name).write_bytes(path.read_bytes())
    (tmp_path / "check-coins-days.csv.gz").write_bytes(gzip.compress(b"row,form,view"))
    with pytest.raises(ReadOnlyError, match="WRONG_LISTS"):
        s.first_check(study.accounts[s.SIX], tmp_path, earlier[s.SIX])


# ---- the report --------------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def written(
    ran: Ran, tmp_path_factory: pytest.TempPathFactory
) -> tuple[Any, str, Path]:
    out = tmp_path_factory.mktemp("out")
    digest, text = s.write(out, ran[0], {"code_commit": "a" * 40})
    raw = (out / f"{s.REPORT}.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == digest
    return json.loads(raw), text, out


def csv_of(path: Path) -> list[dict[str, str]]:
    data = path.read_bytes()
    text = gzip.decompress(data) if path.suffix == ".gz" else data
    return list(csv.DictReader(io.StringIO(text.decode())))


def test_what_is_shown_comes_from_the_written_lists(written: Any) -> None:
    report, _, out = written
    trades: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    days: dict[tuple[str, str], dict[str, Decimal]] = defaultdict(
        lambda: defaultdict(D)
    )
    for key in (s.SEVEN, s.SIX):
        for one in csv_of(out / f"t1-ideas-{key}-trades.csv.gz"):
            for where in (key, s.BOTH):
                trades[where, one["row"]].append(one)
        for one in csv_of(out / f"t1-ideas-{key}-days.csv.gz"):
            if one["costs"] == "1.5x":
                for where in (key, s.BOTH):
                    days[where, one["row"]][one["day"]] += D(one["usdt"])

    def near(shown: str | None, value: Any) -> None:
        assert shown is not None
        assert D(shown) == pytest.approx(D(value), abs=D("0.0011")), (shown, value)

    def net(one: dict[str, str]) -> Decimal:
        return D(one["after_costs_1_5x"])

    def id_of(one: dict[str, str]) -> tuple[str, ...]:
        return one["coin"], one["side"], one["signal_time"]

    for where in (s.SEVEN, s.SIX, s.BOTH):
        for name in s.ROWS:
            shown, mine = report["figures"][where][name], trades[where, name]
            if name == "2a" and where != s.SEVEN:
                assert shown == (s.NOT_RUN if where == s.SIX else s.NOT_AVAILABLE)
                assert report["beside_t1"][where][name] == shown
                continue
            nets = [net(one) for one in mine]
            near(shown["total"], sum(nets))
            assert shown["trades"] == len(nets)
            near(shown["share_won"], D(sum(one > 0 for one in nets)) / len(nets))
            near(shown["usdt_a_trade"], sum(nets) / len(nets))
            near(shown["after_costs_1x"], sum(D(one["after_costs_1x"]) for one in mine))
            near(shown["before_costs"], sum(D(one["before_costs"]) for one in mine))
            value = peak = fall = D(0)
            high, wait, booked = -1, 0, days[where, name]
            for i in range(day("2025-01-01") - day("2020-07-01")):
                value += booked.get(bf.stamp((day("2020-07-01") + i) * DAY)[:10], D(0))
                if value > peak:
                    peak, high = value, i
                fall, wait = max(fall, peak - value), max(wait, i - high)
            near(shown["largest_fall"], fall)
            assert shown["longest_wait_in_days"] == wait
            for y, usdt in shown["years"].items():
                near(usdt, sum(v for d, v in booked.items() if d[:4] == y))
            for coin, part in shown["coins"].items():
                near(part["usdt"], sum(net(o) for o in mine if o["coin"] == coin))
            near(shown["buys"]["usdt"], sum(net(o) for o in mine if o["side"] == "1"))
            near(shown["sells"]["usdt"], sum(net(o) for o in mine if o["side"] == "-1"))
            if name not in s.VERSIONS:
                continue
            beside = report["beside_t1"][where][name]
            assert beside["beside"] == (s.CUT if name in ("2a", "2b") else s.T1)
            here = {id_of(one): net(one) for one in mine}
            there = {id_of(one): net(one) for one in trades[where, beside["beside"]]}
            parts = beside["difference_in_parts"]
            both = here.keys() & there.keys()
            near(parts["trades_both_took"], sum(here[k] - there[k] for k in both))
            near(
                parts["trades_only_the_version_took"],
                sum(v for k, v in here.items() if k not in there),
            )
            near(
                parts["less_trades_only_t1_took"],
                -sum(v for k, v in there.items() if k not in here),
            )
            near(beside["difference"], sum(here.values()) - sum(there.values()))
            best = sorted(there, key=lambda k: -there[k])[:10]
            ten = beside["ten_best_of_t1"]
            assert ten["still_taken"] == sum(k in here for k in best)
            near(ten["given_up"], sum(there[k] - here.get(k, D(0)) for k in best))
            left = beside["signals_left_out"]
            assert bool(left) is (name in ("1a", "3a"))
            if left:
                signals = [
                    one
                    for key in ((s.SEVEN, s.SIX) if where == s.BOTH else (where,))
                    for one in csv_of(out / f"t1-ideas-{key}-signals.csv.gz")
                    if one["row"] == name and one["what"] in left
                ]
                assert len(signals) == sum(part["signals"] for part in left.values())
                gone = [there[id_of(o)] for o in signals if id_of(o) in there]
                assert len(gone) == sum(part["in_trades"] for part in left.values())
                near(str(sum(D(p["in_usdt"]) for p in left.values())), sum(gone))


def test_a_signal_outside_his_hours_keeps_that_reason_in_every_row(
    written: Any,
) -> None:
    said: dict[str, set[str]] = defaultdict(set)
    for one in csv_of(written[2] / "t1-ideas-seven-signals.csv.gz"):
        at = bf.ms(one["signal_time"].replace(" ", "T"))
        if not tr.in_owner_hours(at):
            said[one["row"]].add(one["what"])
    assert said == {name: {bh.SIGNAL_OUTSIDE} for name in s.ROWS}


def test_both_t1_lines_are_shown_and_only_one_is_judged(written: Any, ran: Ran) -> None:
    report, text, out = written
    apart = report["first_check_beside_judged_t1"]
    for key in (s.SEVEN, s.SIX, s.BOTH):
        old, now = (report["figures"][key][name] for name in (s.FIRST, s.T1))
        assert abs(old["trades"] - now["trades"]) <= apart[key]["trades"]
    # The synthetic data ends early too: the seven coins have such a trade, the six not.
    assert apart[s.SEVEN]["trades"] == apart[s.BOTH]["trades"] > 0
    assert apart[s.SIX]["trades"] == 0
    assert text.count("- **T1 as in the earlier run** beside the judged T1") == 3
    accounts = ran[0].accounts
    assert all(one.as_earlier is not one.judged for one in accounts.values())
    for stage in ("stage_a", "stage_b"):
        for name, one in report[stage].items():
            if one != s.NOT_RUN:
                key = s.SEVEN if stage == "stage_a" else s.SIX
                base = report["figures"][key][s.base_of(name)]["total"]
                assert D(one["lines"][0]["against"]) == pytest.approx(
                    D(base), abs=D("0.001")
                )
    # The other way round nothing gets lost either.
    first, judged = (accounts[s.SEVEN].replays[name] for name in (s.FIRST, s.T1))
    turned = s.both_t1(judged, first)
    assert turned["only_judged"] == apart[s.SEVEN]["only_as_in_the_earlier_run"]
    assert turned["trades"] == turned["only_judged"]["trades"] > 0
    assert turned["only_as_in_the_earlier_run"]["trades"] == 0
    listed = csv_of(out / "t1-ideas-seven-day-10.csv")
    shown = report["beside_t1"][s.SEVEN]["2b"]["at_day_10"]
    assert len(listed) == shown["decisions at day 10"] > 5


def hours_of(lines: list[dict[str, str]]) -> Decimal:
    def at(text: str) -> int:
        return bf.ms(text.replace(" ", "T"))

    return sum(
        (
            D(o["size"]) * (at(o["exit_time"]) - at(o["entry_time"])) / HOUR
            for o in lines
        ),
        D(0),
    )


def test_the_smaller_t1_and_the_exits(written: Any, ran: Ran) -> None:
    report, text, out = written
    lines = csv_of(out / "t1-ideas-seven-trades.csv.gz")
    part = {name: [o for o in lines if o["row"] == name] for name in s.ROWS}
    ratio = hours_of(part["1a"]) / hours_of(part[s.T1])
    shown = report["beside_t1"][s.SEVEN]["1a"]["smaller_t1"]
    assert D(shown["ratio"]) == pytest.approx(ratio, abs=D("0.0001"))
    total = D(report["figures"][s.SEVEN][s.T1]["total"])
    assert D(shown["total"]) == pytest.approx(total * ratio, abs=D("0.01"))
    # The score does not change when every day is made smaller by one ratio.
    assert shown["score"] == report["figures"][s.SEVEN][s.T1]["score"]
    empty = s.Replay(s.T1, [], {})
    assert "not calculable" in str(s.smaller([(empty, empty)]))
    # Both together: the sum of the two smaller accounts, each with its own ratio.
    six = csv_of(out / "t1-ideas-six-trades.csv.gz")
    own = {
        s.SEVEN: ratio,
        s.SIX: hours_of([o for o in six if o["row"] == "1a"])
        / hours_of([o for o in six if o["row"] == s.T1]),
    }
    assert abs(own[s.SEVEN] - own[s.SIX]) > D("0.001")
    both = report["beside_t1"][s.BOTH]["1a"]["smaller_t1"]
    assert both["ratio"] == " and ".join(f"{one:.4f}" for one in own.values())
    value = peak = fall = whole = D(0)
    days: dict[str, Decimal] = defaultdict(Decimal)
    for key, one in own.items():
        whole += one * D(report["figures"][key][s.T1]["total"])
        for o in csv_of(out / f"t1-ideas-{key}-days.csv.gz"):
            if (o["row"], o["costs"]) == (s.T1, "1.5x"):
                days[o["day"]] += one * D(o["usdt"])
    for when in sorted(days):
        value += days[when]
        peak = max(peak, value)
        fall = max(fall, peak - value)
    assert D(both["total"]) == pytest.approx(whole, abs=D("0.002"))
    assert D(both["largest_fall"]) == pytest.approx(fall, abs=D("0.001"))
    for name in ("2a", "2b"):
        exits = report["beside_t1"][s.SEVEN][name]["exits"]
        for who, row in (("version", name), ("t1", s.CUT)):
            mine, one = part[row], exits[who]
            assert sum(p["trades"] for p in one["how_trades_ended"].values()) == len(
                mine
            )
            days_held = hours_of([o | {"size": "1"} for o in mine]) / 24 / len(mine)
            assert D(one["average_days_held"]) == pytest.approx(
                days_held, abs=D("0.01")
            )
            paid = sum(D(o["funding"]) for o in mine)
            assert D(one["funding"]) == pytest.approx(paid, abs=D("0.001"))
    assert s.STOP_SENTENCE in text


def test_beside_the_random_accounts(written: Any, ran: Ran) -> None:
    report, _, out = written
    randoms = {
        key: [D(one["total"]) for one in csv_of(out / f"t1-ideas-{key}-random.csv")]
        for key in (s.SEVEN, s.SIX)
    }
    randoms[s.BOTH] = [
        a + b for a, b in zip(randoms[s.SEVEN], randoms[s.SIX], strict=True)
    ]
    for where, totals in randoms.items():
        shown = report["beside_random"][where]
        mine = D(report["figures"][where]["3a"]["total"])
        assert shown["random_totals_below"] == sum(one < mine for one in totals)
        assert D(shown["random_total"]["middle"]) == pytest.approx(
            median(totals), abs=D("0.001")
        )
    lines = report["stage_a"]["3a"]["lines"]
    assert lines[5]["line"] == "A6"
    assert (
        int(lines[5]["found"])
        == report["beside_random"][s.SEVEN]["random_totals_below"]
    )


def test_was_the_cross_late(written: Any, ran: Ran) -> None:
    account = ran[0].accounts[s.SEVEN]
    found: dict[str, list[Decimal]] = defaultdict(list)
    stops = {(e.coin, now): e.stop_distance for now, e in account.unit.said.enters}
    for t in account.replays[s.T1].trades:
        quarters = account.market.tape(t.coin, "15m")

        def close(at: int, tape: bd.Tape = quarters) -> Decimal:
            return tape.candle(tape.index(at - QUARTER)).close

        before = t.now - 4 * HOUR  # the close just before the signal candle
        away = stops[t.coin, t.now]
        assert away is not None
        moved = t.side * (close(before) - close(before - 48 * HOUR)) / (away / 2)
        found[s.ENDS[t.why]].append(moved)
    shown = written[0]["was_the_cross_late"][s.SEVEN]
    for end, values in found.items():
        assert shown[end]["trades"] == len(values)
        assert D(shown[end]["average_atr"]) == pytest.approx(
            sum(values) / len(values), abs=D("0.001")
        )
        assert shown[end]["above_zero"] == sum(value > 0 for value in values)


def test_every_line_is_in_the_report_also_when_nobody_comes_through(
    ran: Ran, markets: dict[str, bd.Market], written: Any
) -> None:
    _, folders, earlier = ran
    study = s.run(markets, s.SYNTHETIC_MINIMUMS, folders, earlier)
    report = study.report
    assert report["came_through"] == []
    assert {name: len(one["lines"]) for name, one in report["stage_a"].items()} == {
        "1a": 5, "2a": 5, "2b": 5, "3a": 6,
    }  # fmt: skip
    assert report["stage_b"] == dict.fromkeys(s.VERSIONS, s.NOT_RUN)
    assert set(report["beside_t1"][s.BOTH].values()) == {s.NOT_AVAILABLE}
    assert not isinstance(report["figures"][s.BOTH][s.CUT], str)
    whole = {"study": s.STUDY, "tables": {}, "facts": {}, "readings": [],
             "known_before": [], "label": "", "random_accounts": written[0]["random_accounts"]}  # fmt: skip
    text = s.to_markdown(whole | json.loads(json.dumps(report)), "")
    assert "Came through both stages: none.** Unchanged T1's own read stays" in text
    assert text.count("NOT RUN") >= 8 and text.count("not available") == 4
    # Where every version was sent on, all four stand in both stages but 2a.
    assert written[0]["stage_b"]["2a"] == s.NOT_RUN
    assert [len(written[0]["stage_b"][v]["lines"]) for v in ("1a", "2b", "3a")] == [
        3,
        3,
        4,
    ]
    assert "SYNTHETIC DATA" in written[1]


# ---- the command --------------------------------------------------------------------------------------------------------


YES = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516"
    "#issuecomment-1"
)


class Desk:
    """The command on synthetic files that go on after 2024."""

    def __init__(self, folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.folder, self.capsys = folder, capsys
        (folder / "um-futures").mkdir(parents=True)
        rows = check.synthetic_rows(150, "2024-08-04")
        some = dict(zip(bf.DESIGN_COINS, reversed(rows.values()), strict=True))
        coins: dict[str, Any] = {}
        for coin, (quarters, hours, funding) in (rows | some).items():
            files = {}
            for kind, name, lines in (
                ("candles_15m", "klines_15m", quarters),
                ("candles_1h", "klines_1h", hours),
                ("funding", "funding_8h", [[str(at), str(r)] for at, r in funding]),
            ):
                part = (
                    b"columns\n" + "".join(",".join(r) + "\n" for r in lines).encode()
                )
                path = folder / "um-futures" / f"{coin}_{name}.csv"
                # What follows the last row of 2024 is not even text.
                path.write_bytes(b"# made at some time\n" + part + b"\xff\xfe 2025")
                files[kind] = {
                    "name": path.name,
                    "faults": [],
                    "bytes_before_2025": len(part),
                    "sha256_rows_before_2025": hashlib.sha256(part).hexdigest(),
                }
            coins[coin] = {"files": files}
        self.files, self.rules = folder / "files.json", folder / "rules.json"
        ready = {"study": bf.STUDY, "coins": coins, "part_1_files_ready": True}
        self.files.write_text(json.dumps(ready))
        minimums = {"minimum_order_usdt": "5"} | dict.fromkeys(
            ("quantity_step", "minimum_quantity"), "0.0001"
        )
        kept = {"read_on": "2026-12-27", "coins": dict.fromkeys(coins, minimums)}
        self.rules.write_text(json.dumps(kept))

    def sha(self, path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def go(self, *more: str) -> tuple[int, str]:
        given = [
            "--data", self.folder, "--files", self.files, "--rules", self.rules,
            "--files-sha256", self.sha(self.files), "--rules-sha256", self.sha(self.rules),
            "--seven-lists", self.folder / s.SEVEN, "--six-lists", self.folder / s.SIX,
            "--texts", TEXTS, "--out", self.folder / "out", "--stage", "run", *more,
        ]  # fmt: skip
        code = main.main(["t1-ideas-old-years", *map(str, given)])
        said = self.capsys.readouterr()
        return code, said.out + said.err


@pytest.fixture
def desk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Iterator[Desk]:
    monkeypatch.setattr(provenance, "code_commit", lambda git: "a" * 40)
    monkeypatch.setattr(s, "low_priority", lambda: "")
    monkeypatch.setattr(s, "self_check", lambda: "left out in this test")
    monkeypatch.setattr(bf, "LATEST_START", bf.SCREEN_END)
    yield Desk(tmp_path / "data", capsys)


def test_the_run_needs_his_yes_and_the_hashes(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    opened: list[Any] = []
    monkeypatch.setattr(s, "load", lambda *given: opened.append(given))
    monkeypatch.setattr(check, "load", lambda *given: opened.append(given))
    assert "NEEDS_A_YES" in desk.go()[1]
    code, said = desk.go("--run-approval", "issuecomment-8174259734")
    assert code == 2 and "NEEDS_A_YES" in said
    assert "NEEDS_HASHES" in desk.go("--run-approval", YES, "--rules-sha256", "")[1]
    wrong = desk.go("--run-approval", YES, "--rules-sha256", "0" * 64)[1]
    assert "WRONG_RULES" in wrong
    for name in s.IDEAS_TEXTS:
        folder = tmp_path / name
        folder.mkdir()
        for path in TEXTS.glob("broad-signal-*.md"):
            (folder / path.name).write_bytes(path.read_bytes())
        with (folder / name).open("ab") as text:
            text.write(b"\n")
        said = desk.go("--run-approval", YES, "--texts", str(folder))[1]
        assert "WRONG_LIBRARY" in said and name in said
    assert not opened and not (desk.folder / "out").exists()


def test_the_whole_command_on_synthetic_files(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The posted runs are not these prices, so the first check stops it. With the lists
    of the older programs on these prices it goes to the end, once."""
    files = json.loads(desk.files.read_bytes())
    held = check.read_check(desk.files, desk.sha(desk.files))
    markets: dict[str, bd.Market] = {
        s.SEVEN: bd.load(desk.folder, desk.files, desk.sha(desk.files)),
        s.SIX: check.load(desk.folder, held),
    }
    assert len(files["coins"]) == 13
    _, earlier = s.synthetic_earlier(markets, desk.folder)
    code, said = desk.go("--run-approval", YES)
    assert code == 2 and "WRONG_LISTS" in said and not (desk.folder / "out").exists()
    bad = earlier | {s.SIX: replace(earlier[s.SIX], trades=1)}
    monkeypatch.setattr(s.run, "__defaults__", (bad, *s.run.__defaults__[1:]))  # type: ignore[index]
    code, said = desk.go("--run-approval", YES)
    assert code == 2 and "FIRST_CHECK_FAILED on the six check coins" in said
    assert "2a" not in said and not (desk.folder / "out").exists()
    monkeypatch.setattr(s.run, "__defaults__", (earlier, *s.run.__defaults__[1:]))  # type: ignore[index]
    code, said = desk.go("--run-approval", YES)
    assert code == 0 and "Came through both stages: " in said, said
    raw = (desk.folder / "out" / f"{s.REPORT}.json").read_bytes()
    report = json.loads(raw)
    assert hashlib.sha256(raw).hexdigest() in said
    assert report["facts"]["run_approval"] == YES
    assert len(report["facts"]["files_sha256"]) == 39
    assert report["facts"]["code_commit"] == "a" * 40
    for name, sha in report["tables"].items():
        assert desk.sha(desk.folder / "out" / name) == sha
    for key in (s.SEVEN, s.SIX):
        lines = csv_of(desk.folder / "out" / f"t1-ideas-{key}-signals.csv.gz")
        # The last candle of 2024 closes at that midnight.
        assert lines and max(o["signal_time"] for o in lines) <= "2025-01-01 00:00"
    text = (desk.folder / "out" / f"{s.REPORT}.md").read_text("utf-8")
    assert str(desk.folder) not in text + said
    assert "RUN_BEFORE" in desk.go("--run-approval", YES)[1]


def test_the_texts_are_the_approved_ones_and_nothing_of_2025_is_taken() -> None:
    s.texts(TEXTS)
    approval = (TEXTS / "broad-signal-t1-ideas-old-years-approval.md").read_text(
        "utf-8"
    )
    assert '"1 yes, 2 yes"' in approval
    for name, (at, sha) in s.IDEAS_TEXTS.items():
        if "approval" not in name:
            assert sha in approval and at in approval
    for coin, limits in (("BTCUSDT", bd.SCREEN), ("LTCUSDT", check.CHECK)):
        with pytest.raises(ReadOnlyError, match="FROM_2025"):
            bd.Tape(coin, "15m", limits).add(bf.SCREEN_END, (1, 1, 1, 1, 1, -1))


def test_no_other_coins(ran: Ran, markets: dict[str, bd.Market]) -> None:
    _, folders, earlier = ran
    changed = {s.SEVEN: markets[s.SIX], s.SIX: markets[s.SIX]}
    with pytest.raises(ReadOnlyError, match="NOT_THE_COINS"):
        s.run(changed, s.SYNTHETIC_MINIMUMS, folders, earlier)


def test_the_self_check_passes() -> None:
    assert "self-check on synthetic data passed" in s.self_check()
