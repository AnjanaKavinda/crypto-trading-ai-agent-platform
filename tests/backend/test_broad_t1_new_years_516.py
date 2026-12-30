"""`t1-new-years-v1`: the program of the one read of unchanged T1 on 2025-01 to 2026-11.
ALL DATA SYNTHETIC: no row of these years was opened for these tests."""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import random
import re
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import test_broad_hand_516 as second
from trading_platform_api.research import __main__ as main
from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_check_coins as check
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_funding_archive as fa
from trading_platform_api.research import broad_hand as bh
from trading_platform_api.research import broad_library as bl
from trading_platform_api.research import broad_new_years_files as nf
from trading_platform_api.research import broad_t1_new_years as n
from trading_platform_api.research import broad_table as bt
from trading_platform_api.research import broad_trades as tr
from trading_platform_api.research import provenance, trial_ledger
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
QUARTER, HOUR, DAY = bd.QUARTER, bd.HOUR_MS, bd.DAY_MS
TEXTS = Path(__file__).parents[2] / library.TEXTS_FOLDER
BUY, SELL = 1, -1
BEGIN, END = bf.SCREEN_END // DAY, bf.UNSEEN_END // DAY
ISSUE = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516"
    "#issuecomment-"
)
YES = ISSUE + "1"


SHIPPED_LEDGER = trial_ledger.load


@pytest.fixture(autouse=True)
def ledger_before_the_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shipped ledger holds the row of the one read (issuecomment-8219308594), and a
    recorded read refuses another. Here: as it stood before it."""
    rows, sha = SHIPPED_LEDGER()
    before = rows[: [row.study_id for row in rows].index(n.STUDY)]
    monkeypatch.setattr(trial_ledger, "load", lambda: (before, sha))


def test_the_shipped_ledger_refuses_a_second_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trial_ledger, "load", SHIPPED_LEDGER)
    with pytest.raises(ReadOnlyError, match="in the trial ledger"):
        n.refuse_a_second(tmp_path)


# ---- the eight lines and three words, at their edges ----------------------------------------------


def fake(coin: str, usdt: str, market: str = "0", **more: Any) -> bh.HandTrade:
    """A trade with this result and no costs."""
    zero, at = D(0), bf.SCREEN_END + 4 * HOUR + QUARTER
    given: dict[str, Any] = {
        "member": "T1", "coin": coin, "side": BUY, "now": at - QUARTER, "entry": at,
        "due": at, "out": at + HOUR, "free": at + HOUR, "why": "time", "is_open": False,
        "legs": (), "size": D(100), "risk": D(5), "gross": D(usdt), "funding": zero,
        "cost_in": zero, "cost_out": zero, "market": D(market), "marks": (),
    }  # fmt: skip
    return bh.HandTrade(**given | more)


def books(
    trades: Iterable[bh.HandTrade], days: dict[str, dict[int, str]] | None = None
) -> dict[str, n.Book]:
    """The daily results are given apart; without them each day adds a little, so that
    the score is high."""
    found, trades = {}, list(trades)
    for key, coins in n.ACCOUNTS.items():
        steady = {day: D(1 + day % 3) / 100 for day in range(BEGIN, END)}
        given = steady if days is None else {d: D(v) for d, v in days[key].items()}
        found[key] = n.Book([t for t in trades if t.coin in coins], given)
    return found


DESIGN, CHECK = bf.DESIGN_COINS, bf.CHECK_COINS
GOOD = [fake(coin, "4") for coin in (*DESIGN[:4], *CHECK[:4])] + [
    fake(coin, "-1") for coin in (*DESIGN[4:], *CHECK[4:])
]


def failed(trades: Iterable[bh.HandTrade], **more: Any) -> tuple[str, set[int]]:
    word, lines = n.verdict(books(trades, **more), BEGIN, END)
    assert [one.number for one in lines] == list(range(1, 9))
    return word, {one.number for one in lines if not one.met}


def test_all_eight_lines_hold() -> None:
    assert failed(GOOD) == (n.PASSED, set())
    assert END - BEGIN == 699


@pytest.mark.parametrize(
    ("trades", "word", "lines"),
    [
        # 7 coins above zero are enough, 6 are not; a coin at zero is not above it.
        (GOOD[1:], n.PASSED, set()),
        (GOOD[2:], n.NOT_SHOWN, {3, 5}),
        ([*GOOD[1:], fake(DESIGN[1], "-4")], n.NOT_SHOWN, {3, 5}),
        # An account at exactly zero, though both together are above it.
        ([*GOOD, fake(DESIGN[0], "-13")], n.NOT_SHOWN, {2, 5}),
        ([*GOOD, fake(CHECK[0], "-14")], n.NOT_SHOWN, {2, 5}),
        # In all exactly zero: then nothing is left without the best, and no share.
        (
            [*GOOD, fake(DESIGN[0], "-13"), fake(CHECK[0], "-14")],
            n.NOT_SHOWN,
            {1, 2, 3, 5, 6, 8},
        ),
        # Five best of 4 are 20 in all, taken once and not from each account.
        ([*GOOD, fake(DESIGN[4], "-6")], n.PASSED, set()),
        ([*GOOD, fake(DESIGN[4], "-7")], n.MIDDLE, {5}),
        # BTC with 23 of 46 has exactly half, which is allowed; 24 of 47 is more.
        ([*GOOD, *[fake("BTCUSDT", "1")] * 19], n.PASSED, set()),
        ([*GOOD, *[fake("BTCUSDT", "1")] * 20], n.MIDDLE, {6}),
        # The market gave as much, or a little less.
        ([*GOOD, fake("BTCUSDT", "0", market="27")], n.MIDDLE, {8}),
        ([*GOOD, fake("BTCUSDT", "0", market="26.9")], n.PASSED, set()),
    ],
)
def test_each_line_at_its_edge(
    trades: list[bh.HandTrade], word: str, lines: set[int]
) -> None:
    assert failed(trades) == (word, lines)


def test_costs_are_judged_at_one_and_a_half() -> None:
    """20 at 1x costs in both accounts and exactly zero at 1.5x."""
    paid = [
        replace(fake(coin, "30"), cost_in=D(10), cost_out=D(10))
        for coin in (*DESIGN, *CHECK)
    ]
    word, lines = failed(paid)
    assert word == n.NOT_SHOWN and {1, 2, 3} <= lines


def test_the_score_is_one_score_of_both_accounts_added() -> None:
    rng = random.Random(1)
    one = {day: D(rng.randrange(-900, 1_000)) / 100 for day in range(BEGIN, END, 2)}
    two = {day: D(rng.randrange(-900, 1_000)) / 100 for day in range(BEGIN, END, 3)}
    held = {n.SEVEN: n.Book(GOOD[:4], one), n.SIX: n.Book(GOOD[4:8], two)}
    line = n.verdict(held, BEGIN, END)[1][3]
    added = [one.get(day, D(0)) + two.get(day, D(0)) for day in range(BEGIN, END)]
    assert len(added) == 699
    assert D(line.found) == pytest.approx(bt.score(added), abs=D("0.0001"))


def test_a_score_that_cannot_be_calculated_fails_its_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    word, lines = failed(GOOD, days={n.SEVEN: {}, n.SIX: {}})
    assert (word, lines) == (n.MIDDLE, {4})
    shown = n.verdict(books(GOOD, {n.SEVEN: {}, n.SIX: {}}), BEGIN, END)[1][3].found
    assert shown == "cannot be calculated"
    for value, met in (("1.0", True), ("0.99999", False)):
        monkeypatch.setattr(n, "score", lambda days, value=value: D(value))
        assert (4 not in failed(GOOD)[1]) is met


@pytest.mark.parametrize(
    ("days", "day"),
    [
        ({0: "-249.99"}, None),
        ({0: "-250"}, 0),  # from the 1,000 of the start, on the first day
        ({0: "200", 5: "-299.9"}, None),  # 900.1 of 1,200
        ({0: "200", 5: "-300"}, 5),
        ({0: "200", 5: "-300", 6: "900"}, 5),  # made up later: it failed for good
        ({0: "200", 5: "-100", 9: "-199"}, None),
        ({0: "200", 5: "-100", 698: "-200"}, 698),  # the last day counts
    ],
)
@pytest.mark.parametrize("key", [n.SEVEN, n.SIX])
def test_a_fall_to_three_quarters_of_an_accounts_peak(
    key: str, days: dict[int, str], day: int | None
) -> None:
    given: dict[str, dict[int, str]] = {n.SEVEN: {}, n.SIX: {}}
    given[key] = {BEGIN + k: value for k, value in days.items()}
    word, lines = failed(GOOD, days=given)
    assert (7 in lines) is (day is not None)
    if day is not None:
        assert word == n.NOT_SHOWN
        line = n.verdict(books(GOOD, given), BEGIN, END)[1][6]
        assert bf.stamp((BEGIN + day) * DAY)[:10] in line.found


def test_the_words() -> None:
    n._check_the_words()
    assert n.word_of([n.Line(k, "", "", k not in (4, 5, 8)) for k in range(1, 9)]) == (
        n.MIDDLE
    )
    assert n.word_of([n.Line(k, "", "", k not in (4, 7)) for k in range(1, 9)]) == (
        n.NOT_SHOWN
    )


# ---- the two fixed descriptions --------------------------------------------------------------------


def test_the_two_descriptions() -> None:
    def said(*given: tuple[int, str, str, str]) -> dict[str, Any]:
        return n.descriptions(
            [
                n.Labelled(fake("BTCUSDT", usdt, side=side), trend, kind)
                for side, trend, kind, usdt in given
            ]
        )

    found = said(
        (BUY, "down", "wild", "-3"), (SELL, "up", "wild", "1"),
        (BUY, "up", "calm", "-1"), (SELL, "down", "calm", "2"),
        (BUY, "sideways", "not known", "-50"), (SELL, "not known", "calm", "-2"),
    )  # fmt: skip
    wild, against = found[n.WILD], found[n.AGAINST]
    assert (wild["word"], against["word"]) == (n.SUPPORTS, n.SUPPORTS)
    assert [wild[k]["trades"] for k in ("one_side", "other_side", "left_out")] == [
        2, 3, 1,
    ]  # fmt: skip
    assert [against[k]["trades"] for k in ("one_side", "other_side", "left_out")] == [
        2, 2, 2,
    ]  # fmt: skip
    # Below zero, but not worse a trade; worse a trade, but not below zero.
    assert (
        said((BUY, "up", "wild", "-1"), (BUY, "up", "calm", "-1"))[n.WILD]["word"]
        == n.NOT_SUPPORTED
    )
    assert (
        said((BUY, "up", "wild", "0"), (BUY, "up", "calm", "1"))[n.WILD]["word"]
        == n.NOT_SUPPORTED
    )
    # One side without a trade: no word.
    for given in ((BUY, "up", "wild", "-9"), (SELL, "up", "calm", "-9")):
        assert said(given)[n.WILD]["word"] is None
        assert said(given)[n.AGAINST]["word"] is None


def test_the_market_is_compared_with_the_result_after_costs() -> None:
    """27 after 1.5x costs and 30 before them, against 27 and 26.9 of the market."""
    for market, lines in (("27", {8}), ("26.9", set())):
        paid = replace(fake("BTCUSDT", "3", market=market), cost_in=D(2))
        assert failed([*GOOD, paid])[1] == lines


def test_the_fall_and_the_stops_that_are_shown() -> None:
    days = {BEGIN: D(1000), BEGIN + 3: D(-300), BEGIN + 9: D(400), BEGIN + 20: D(-310)}
    # 300 of 2,000 is the larger share, 310 of 2,100 the larger amount.
    assert n.fall(days, BEGIN, END, bh.BOOK) == {
        "largest_fall_usdt": "310.000",
        "largest_fall_percent": "15.00",
        "longest_wait_for_a_new_high_days": 698 - 9,
    }
    ended = [fake("BTCUSDT", x, why="stop") for x in ("-4.9", "-5", "-5.1")]
    ended.append(replace(ended[0], cost_in=D("0.1"), out=ended[0].out + 14 * HOUR))
    ended.append(fake("BTCUSDT", "-9"))
    found = n.stops(ended)
    assert found["lost_more_than_5_by_the_price_alone"] == 1
    assert found["lost_more_than_5_after_costs"] == 2
    assert found["worst"]["usdt"] == "-5.100"
    assert found["outside_his_hours"]["trades"] == 1
    assert n.stops([])["worst"] is None


def test_a_trade_over_new_year_belongs_to_the_year_of_its_entry() -> None:
    at = bf.ms("2025-12-29") + 4 * HOUR + QUARTER
    over = fake("BTCUSDT", "7", entry=at, out=at + 5 * DAY, free=at + 5 * DAY)
    booked = {bf.ms("2026-01-03") // DAY: D(7)}
    held = [n.Labelled(over, "up", "calm")]
    one = n.shown(held, booked, DESIGN, BEGIN, END, bh.BOOK)
    assert one["sides"]["buys, 2025"]["trades"] == 1
    assert one["sides"]["buys, 2026"]["trades"] == 0
    assert one["booked_by_year"] == {"2025": "0.000", "2026": "7.000"}
    assert one["booked_by_month"]["2026-01"] == "7.000"


# ---- the end of the window -------------------------------------------------------------------------


def flat(
    key: str, days: int = 61, start: str = "2026-10-01", end: int = bf.UNSEEN_END
) -> bd.Market:
    """SYNTHETIC: every coin at 10,000, with a range on the first day alone."""
    first = bf.ms(start)

    def one(coin: str, limits: bd.Limits) -> bd.CoinData:
        quarters, hours = (
            [
                [str(first + i * step), "10000", str(10_100 if i < 20 else 10_000)]
                + [str(9_900 if i < 20 else 10_000), "10000", "9"]
                for i in range(days * DAY // step)
            ]
            for step in (QUARTER, HOUR)
        )
        return bd.coin_data(coin, quarters, hours, [], limits=limits)

    limits = bd.Limits(n.ACCOUNTS[key], bf.SCREEN_END, end)
    coins = {coin: one(coin, limits) for coin in n.ACCOUNTS[key]}
    if key == n.SEVEN:
        return bd.Market(coins, True, {}, limits=limits)
    btc = one("BTCUSDT", bd.Limits(("BTCUSDT",), bf.SCREEN_END, end))
    return check.CheckMarket(coins, True, {}, limits=limits, btc_days=btc.tapes["1d"])


def account_of(
    key: str,
    market: bd.Market,
    monkeypatch: pytest.MonkeyPatch,
    enters: list[tuple[int, bl.Enter]],
    leaves: dict[tuple[str, int], list[int]] | None = None,
) -> n.Account:
    """The account with these signals in place of T1's."""
    unit = replace(n.the_unit(market), said=tr.Said(enters, leaves or {}))
    with monkeypatch.context() as patch:
        patch.setattr(n, "the_unit", lambda market: unit)
        return n.Account(key, market, n.SYNTHETIC_MINIMUMS)


@pytest.mark.parametrize("key", [n.SEVEN, n.SIX])
def test_the_last_entry_is_on_20_november_by_the_entry_time_alone(
    key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    market = flat(key)
    coin = next(iter(market.coins))
    assert bf.stamp(nf.last_due(bf.UNSEEN_END)) == "2026-11-30 16:15"
    for text, hour, taken in (
        ("2026-11-20", 4, 1),
        ("2026-11-20", 16, 1),
        ("2026-11-21", 4, 0),
        ("2026-11-24", 12, 0),
    ):
        now = bf.ms(text) + hour * HOUR
        enters = [(now, bl.Enter(coin, BUY, stop_distance=D(500)))]
        # A cross two days later ends an open trade and does not let a late one in.
        for leaves in ({}, {(coin, BUY): [now + 2 * DAY]}):
            account = account_of(key, market, monkeypatch, enters, leaves)
            assert len(account.found.trades) == taken, (text, hour)
            assert account.all_hours["trades"] == taken
            if taken:
                (t,) = account.found.trades
                wanted = 2 * DAY + QUARTER if leaves else 10 * DAY + QUARTER
                assert (t.out - now, t.why) == (
                    wanted,
                    "own exit" if leaves else "time",
                )
            else:
                assert [o.what for o in account.found.outcomes] == [bh.TOO_LATE]


# ---- the whole program on made-up prices -------------------------------------------------------------


@pytest.fixture(scope="module")
def markets() -> nf.Markets:
    return n.synthetic_markets()


@pytest.fixture(scope="module")
def study(markets: nf.Markets) -> n.Study:
    return n.run(markets, n.SYNTHETIC_MINIMUMS)


class Again(second.Plain):
    """The plain program of the hand view's own test, with this text's last entry."""

    def one(self, member: bh.Member, now: int, e: bl.Enter) -> dict[str, Any] | str:
        entry = now + QUARTER
        if self.inside(now) and self.inside(entry) and entry + 10 * DAY >= self.end:
            return bh.TOO_LATE
        return super().one(member, now, e)


def crosses(market: bd.Market, coin: str) -> list[tuple[int, int, float]]:
    """T1's signals from the words: when, which side, and the stop's distance. In plain
    floating point, from the 1h candles."""
    hours, found = market.tape(coin, "1h"), []
    closes: list[float] = []
    ranges: list[float] = []
    fast = slow = atr = gap = None
    for i in range(0, len(hours) - 3, 4):
        high, low = max(hours.high[i : i + 4]) / 1e8, min(hours.low[i : i + 4]) / 1e8
        close = hours.close[i + 3] / 1e8
        before = closes[-1] if closes else None
        closes.append(close)
        # Wilder's range needs the close before, so it starts with the second candle.
        if before is not None:
            ranges.append(max(high, before) - min(low, before))
            if len(ranges) == 14:
                atr = sum(ranges) / 14
            elif atr is not None:
                atr = (atr * 13 + ranges[-1]) / 14
        for length in (20, 50):
            value = fast if length == 20 else slow
            if len(closes) == length:
                value = sum(closes) / length
            elif value is not None:
                value += (close - value) * 2 / (length + 1)
            if length == 20:
                fast = value
            else:
                slow = value
        now = hours.time(i) + 4 * HOUR
        old, gap = gap, None if fast is None or slow is None else fast - slow
        if old is None or gap is None or old * gap > 0 or gap == 0:
            continue
        assert atr is not None
        if now >= bf.SCREEN_END:
            found.append((now, BUY if gap > 0 else SELL, 2 * atr))
    return found


@pytest.mark.parametrize("key", [n.SEVEN, n.SIX])
def test_a_second_program_gives_the_same_signals_trades_and_days(
    key: str, study: n.Study, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(second, "MINIMUMS", n.SYNTHETIC_MINIMUMS)
    account = study.accounts[key]
    enters = account.unit.said.enters
    for coin in account.market.coins:
        mine = [(at, e.side, e.stop_distance) for at, e in enters if e.coin == coin]
        other = crosses(account.market, coin)
        assert [one[:2] for one in mine] == [one[:2] for one in other]
        for (_, _, a), (_, _, b) in zip(mine, other, strict=True):
            assert float(a or 0) == pytest.approx(b, rel=1e-9)
    trades = Again(account.market).group([account.unit])[0]
    assert [
        (t.coin, t.side, t.now, t.entry, t.out, t.free, t.why)
        for t in account.found.trades
    ] == [(*t["key"][1:], t["entry"], t["out"], t["free"], t["why"]) for t in trades]
    days: dict[int, Decimal] = defaultdict(Decimal)
    for mine_, other_ in zip(account.found.trades, trades, strict=True):
        net = sum(other_["days"].values())
        assert mine_.net() == pytest.approx(net, abs=D("1e-9"))
        for when, value in other_["days"].items():
            days[when] += value
    booked = account.found.days()
    for when in days.keys() | booked.keys():
        assert booked.get(when, D(0)) == pytest.approx(days[when], abs=D("1e-9"))
    assert {t["why"] for t in trades} == {"stop", "own exit", "time"}


def csv_of(data: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(gzip.decompress(data).decode())))


def test_what_is_shown_comes_from_the_written_lists(study: n.Study) -> None:
    """Every table of section 5 once more from the csv files alone."""
    near = D("0.002")
    lists = {
        key: [
            o
            for o in csv_of(study.tables[f"t1-new-years-{key}-trades.csv.gz"])
            if o["view"] == "hand view"
        ]
        for key in n.ACCOUNTS
    }
    lists[n.BOTH] = [*lists[n.SEVEN], *lists[n.SIX]]

    def net(lines: Iterable[dict[str, str]]) -> Decimal:
        return sum((D(o["after_costs_1_5x"]) for o in lines), D(0))

    for key, lines in lists.items():
        one = study.beside[key]

        def same(shown: dict[str, Any], part: list[dict[str, str]]) -> None:
            assert shown["trades"] == len(part)
            assert D(shown["usdt"]) == pytest.approx(net(part), abs=near)

        same(one["all"], lines)
        for coin, shown in one["coins"].items():
            same(shown, [o for o in lines if o["coin"] == coin])
        for name, side in (("buys", "1"), ("sells", "-1")):
            part = [o for o in lines if o["side"] == side]
            same(one["sides"][f"{name}, all"], part)
            same(
                one["sides"][f"{name}, 2025"],
                [o for o in part if o["entry_time"][:4] == "2025"],
            )
            for trend in ("up", "sideways", "down"):
                same(
                    one["btc_direction"][f"{name}, BTC {trend}"],
                    [o for o in part if o["btc"] == trend],
                )
        for kind in ("wild", "calm"):
            same(one["market"][kind], [o for o in lines if o["market"] == kind])
        for why, name in n.ENDS.items():
            same(one["how_trades_ended"][name], [o for o in lines if o["exit"] == why])
        ranked = sorted(lines, key=lambda o: -D(o["after_costs_1_5x"]))
        same(one["without_the_five_best"], ranked[5:])
        same(one["without_the_ten_best"], ranked[10:])
        assert [o["usdt"] for o in one["ten_best_trades"]] == [
            f"{D(o['after_costs_1_5x']):.3f}" for o in ranked[:10]
        ]
        same(
            one["close_relative_buys"],
            [
                o
                for o in lines
                if o["coin"] in ("BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT")
                and o["side"] == "1"
                and o["entry_time"] >= "2025-05-12"
            ],
        )
        stops = [o for o in lines if o["exit"] == "stop"]
        assert one["stops"]["lost_more_than_5_after_costs"] == sum(
            D(o["after_costs_1_5x"]) < -5 for o in stops
        )
        night = [o for o in stops if not "03:00" <= o["exit_time"][11:] <= "17:00"]
        same(one["stops"]["outside_his_hours"], night)
        assert night
        money = {name: D(value) for name, value in one["money"].items()}
        gross = sum((D(o["before_costs"]) for o in lines), D(0))
        costs = sum((D(o["cost_1x"]) for o in lines), D(0))
        funding = sum((D(o["funding"]) for o in lines), D(0))
        # 5 bps of fee; slippage 3 bps for BTC and ETH, 5 for the others.
        fees = sum(
            D(o["cost_1x"])
            * (D(5) / 8 if o["coin"] in ("BTCUSDT", "ETHUSDT") else D("0.5"))
            for o in lines
        )
        for name, value in {
            "before_costs_and_funding": gross, "fees_1x": fees,
            "slippage_1x": costs - fees, "funding": funding,
            "after_costs_1x": gross + funding - costs,
            "after_costs_1_5x": gross + funding - D("1.5") * costs,
        }.items():  # fmt: skip
            assert money[name] == pytest.approx(value, abs=near), name
        less = sum(
            (D(o["after_costs_1_5x"]) - D(o["market_gave"]) for o in lines), D(0)
        )
        shown_less = D(one["above_the_market_after_1_5x_costs"])
        assert shown_less == pytest.approx(less, abs=near)
        months: dict[str, Decimal] = defaultdict(Decimal)
        wait = 0
        value = peak = D(2000 if key == n.BOTH else 1000)
        by_day: dict[str, Decimal] = defaultdict(Decimal)
        for part_key in n.ACCOUNTS if key == n.BOTH else (key,):
            for o in csv_of(study.tables[f"t1-new-years-{part_key}-days.csv.gz"]):
                if o["costs"] == "1.5x":
                    months[o["day"][:7]] += D(o["usdt"])
                    by_day[o["day"]] += D(o["usdt"])
        high, deepest = BEGIN - 1, D(0)
        last = study.accounts[n.SEVEN].tools.end // DAY
        for day in range(BEGIN, last):
            value += by_day[bf.stamp(day * DAY)[:10]]
            if value > peak:
                peak, high = value, day
            deepest, wait = max(deepest, peak - value), max(wait, day - high)
        assert D(one["largest_fall_usdt"]) == pytest.approx(deepest, abs=near)
        assert one["longest_wait_for_a_new_high_days"] == wait
        for month, shown_ in one["booked_by_month"].items():
            assert D(shown_) == pytest.approx(months[month], abs=near)
        assert D(one["booked_by_year"]["2025"]) == pytest.approx(net(lines), abs=near)
    for key in n.ACCOUNTS:
        signals = [
            o["what"]
            for o in csv_of(study.tables[f"t1-new-years-{key}-signals.csv.gz"])
            if o["view"] == "hand view"
        ]
        one = study.beside[key]
        assert one["signals"] == len(signals)
        assert one["skipped"] == {
            what: signals.count(what) for what in set(signals) - {bh.TRADED}
        }


def test_the_market_comparison_is_split_at_new_year() -> None:
    """SYNTHETIC: 0.1% an hour in 2025 and -0.2% in 2026; December 2024 moves 5% an hour
    and counts for nothing. A trade over New Year gets each hour at its own year's."""
    first, rows = bf.ms("2024-12-01"), []
    for i in range(80 * 24):
        at = first + i * HOUR if i < 31 * 24 else bf.ms("2025-12-10") + (i - 744) * HOUR
        year = bf.stamp(at)[:4]
        close = {"2024": "10500", "2025": "10010", "2026": "9980"}[year]
        rows.append([str(at), "10000", "10500", "9000", close, "9"])
    limits = nf.limits_of(n.SEVEN)
    tape = bd.coin_data("BTCUSDT", rows, rows, [], limits=limits)
    base = n.hs.Baseline(bd.Market({"BTCUSDT": tape}, True, {}, limits=limits))
    assert base.per_hour["BTCUSDT"] == {2025: D("0.001"), 2026: D("-0.002")}
    trade = fake(
        "BTCUSDT",
        "0",
        entry=bf.ms("2025-12-31") + 16 * HOUR + QUARTER,
        free=bf.ms("2026-01-01") + 6 * HOUR + 2 * QUARTER,
    )
    moved = base.move("BTCUSDT", trade)  # type: ignore[arg-type]
    assert moved == D("7.75") * D("0.001") - D("6.5") * D("0.002")


# ---- nothing from the future ---------------------------------------------------------------------------


def changed_after(market: bd.Market, moment: int) -> bd.Market:
    """Every price from ``moment`` on is another one."""
    rng, coins = random.Random(5), {}
    for coin, data in market.coins.items():
        tape = data.tapes["15m"]
        price, quarters = 0, []
        for i in range(len(tape)):
            at = tape.time(i)
            old = [p[i] // 10**8 for p in (tape.open, tape.high, tape.low, tape.close)]
            if at >= moment:
                opened = price
                price = max(5_000, price + rng.randrange(-400, 401))
                old = [
                    opened, max(opened, price) + 90, min(opened, price) - 90, price,
                ]  # fmt: skip
            price = old[3]
            quarters.append([str(at), *map(str, old), "9"])
        hours = []
        for i in range(0, len(quarters), 4):
            four = quarters[i : i + 4]
            high = str(max(int(q[2]) for q in four))
            low = str(min(int(q[3]) for q in four))
            hours.append([four[0][0], four[0][1], high, low, four[3][4], "9"])
        coins[coin] = bd.coin_data(
            coin, quarters, hours, data.funding, limits=market.limits
        )
    return replace(market, coins=coins)


@pytest.mark.parametrize("key", [n.SEVEN, n.SIX])
def test_later_prices_change_no_earlier_decision_and_no_ended_trade(
    key: str, markets: nf.Markets, study: n.Study
) -> None:
    before = study.accounts[key]
    for text in ("2025-03-20T09:00", "2025-05-02T21:30"):
        moment = bf.ms(text)
        after = n.Account(
            key, changed_after(markets[key], moment), n.SYNTHETIC_MINIMUMS
        )

        def settled(account: n.Account, moment: int = moment) -> list[Any]:
            """Decided and entered before the moment: the entry's open is known then."""
            return [
                (o.member, o.now, o.enter, o.what)
                for o in account.found.outcomes
                if bh.entry_time(o.now, "4h") < moment
            ]

        def ended(account: n.Account, moment: int = moment) -> list[Any]:
            return [
                # The market's yearly average is known only afterwards; it judges alone.
                replace(t, market=D(0))
                for t in account.found.trades
                if t.free <= moment and t.out < moment
            ]

        assert settled(after) == settled(before) and len(settled(before)) > 40
        assert ended(after) == ended(before) and len(ended(before)) > 15
        assert after.found.trades != before.found.trades


def test_the_answer_does_not_hang_on_rows_from_2025_for_the_start(
    markets: nf.Markets,
) -> None:
    for key, market in markets.items():
        assert nf.not_ready(market) == []
        assert nf.not_ready(changed_after(market, bf.SCREEN_END)) == [], key


# ---- can the read begin and end? ---------------------------------------------------------------------------


def without(market: bd.Market, coin: str, times: Iterable[int]) -> bd.Market:
    """The market with these 15m candles missing."""
    data = market.coins[coin]
    tape = bd.Tape(coin, "15m", market.limits)
    gone, old = set(times), data.tapes["15m"]
    columns = (old.open, old.high, old.low, old.close, old.volume, old.taker)
    for i in range(len(old)):
        if old.time(i) not in gone:
            tape.add(old.time(i), tuple(c[i] for c in columns))  # type: ignore[arg-type]
    made = replace(data, tapes={**data.tapes, "15m": tape})
    return replace(market, coins={**market.coins, coin: made})


def test_what_the_start_and_the_end_need(markets: nf.Markets) -> None:
    seven, six = markets[n.SEVEN], markets[n.SIX]
    due = nf.last_due(seven.limits.end)
    assert bf.stamp(due) == "2025-07-02 16:15"
    evening = range(due, due + 4 * QUARTER, QUARTER)  # 16:15 to 17:00, his last open
    for market, coin in ((seven, "ADAUSDT"), (six, "LTCUSDT")):
        assert nf.not_ready(without(market, coin, evening)) == [
            f"{coin}: no price to end the last possible trade"
        ]
        # One open is enough; the night's are none.
        assert nf.not_ready(without(market, coin, evening[:-1])) == []
    late = without(six, "BCHUSDT", evening)
    with pytest.raises(ReadOnlyError, match="INPUT_FAULT: BCHUSDT"):
        n.run({n.SEVEN: seven, n.SIX: late}, n.SYNTHETIC_MINIMUMS)
    short = n.synthetic_markets(days=430, start="2024-12-01")
    found = nf.not_ready(short[n.SEVEN])
    assert "BTC: wild or calm is not known on the first day" in found
    # 31 days of 4h candles are enough for EMA50 and the ATR; 28 days for the direction.
    assert len(found) == 1
    new = flat(n.SEVEN, 40, "2024-12-28", bf.ms("2024-12-28") + 40 * DAY)
    assert "BTCUSDT: EMA20, EMA50 or ATR is not known on the first day" in (
        nf.not_ready(new)
    )
    assert "BTC: 28-day direction is not known on the first day" in nf.not_ready(new)
    limits = replace(seven.limits, end=seven.limits.end + DAY)
    assert "the candles do not reach the end of the window" in (
        nf.not_ready(replace(seven, limits=limits))
    )


def test_only_these_accounts_and_this_window(markets: nf.Markets) -> None:
    seven, six = markets[n.SEVEN], markets[n.SIX]
    for bad in (
        {n.SEVEN: seven},
        {n.SIX: six, n.SEVEN: seven},
        {n.SEVEN: six, n.SIX: seven},
        {n.SEVEN: replace(seven, synthetic=False), n.SIX: six},
        {
            n.SEVEN: replace(seven, limits=replace(seven.limits, start=0)),
            n.SIX: six,
        },
    ):
        with pytest.raises(ReadOnlyError, match="NOT_THE_READ"):
            n.run(bad, n.SYNTHETIC_MINIMUMS)
    assert n.ACCOUNTS[n.SEVEN] == (
        "BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT",
    )  # fmt: skip
    assert n.ACCOUNTS[n.SIX] == (
        "AVAXUSDT", "LINKUSDT", "LTCUSDT", "DOTUSDT", "TRXUSDT", "BCHUSDT",
    )  # fmt: skip
    for key in n.ACCOUNTS:
        limits = nf.limits_of(key)
        assert (limits.start, limits.end) == (bf.ms("2025-01-01"), bf.ms("2026-12-01"))


# ---- the mark, on a small stand-in for the study ----------------------------------------------------------------


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    return tmp_path / "home"


FREEZE_SHA = "f" * 64


def go(study: n.Study, out: Path, yes: str = YES, **more: Any) -> str:
    entry = n.begin_read(n.refuse_a_second(out), FREEZE_SHA, yes, "t" * 64)
    work = more.get("work", lambda: study)
    return n.read_once(entry, work, n.SYNTHETIC_FACTS, out)[0]


def test_the_mark_comes_before_the_first_save(
    study: n.Study, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, saved = tmp_path / "out", []
    real, pair = n.write_whole, n.write_pair

    def state() -> str:
        return str(json.loads(n.mark().read_bytes())["state"])

    def whole(path: Path, data: bytes) -> None:
        if path.parent == out:
            saved.append((path.name, state()))
        real(path, data)

    def both(*given: Any) -> tuple[str, str]:
        saved.append((given[1], state()))
        return pair(*given)

    def work() -> n.Study:
        assert state() == "opened" and not out.exists()
        return study

    monkeypatch.setattr(n, "write_whole", whole)
    monkeypatch.setattr(n, "write_pair", both)
    digest = go(study, out, work=work)
    assert len(saved) == 7 and {said for _, said in saved} == {"used"}
    entry = json.loads(n.mark().read_bytes())
    assert (entry["state"], entry["result_sha256"]) == ("read", digest)
    assert entry["missing"] == [] and entry["runs"][0]["approval"] == YES
    assert n.mark().parent == home / ".broad-signal-sealed-reads"
    for folder in (out, tmp_path / "another"):
        with pytest.raises(ReadOnlyError, match="READ_BEFORE"):
            n.refuse_a_second(folder)


@pytest.mark.parametrize(
    "fault",
    [ValueError("made 12.34 USDT"), ReadOnlyError("INPUT_FAULT"), KeyboardInterrupt()],
)
def test_a_start_that_broke_off_leaves_a_trace_and_needs_a_new_yes(
    fault: BaseException, study: n.Study, home: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out"

    def work() -> n.Study:
        raise fault

    wanted = (
        KeyboardInterrupt if isinstance(fault, KeyboardInterrupt) else ReadOnlyError
    )
    with pytest.raises(wanted) as told:
        go(study, out, work=work)
    assert "12.34" not in str(told.value) and "12.34" not in n.mark().read_text()
    entry = json.loads(n.mark().read_bytes())
    assert entry["state"] == "opened" and not out.exists()
    assert entry["runs"][0]["cause"] == type(fault).__name__
    with pytest.raises(ReadOnlyError, match="NEEDS_A_NEW_YES"):
        go(study, out)
    with pytest.raises(ReadOnlyError, match="another freeze record"):
        n.begin_read(n.refuse_a_second(out), "0" * 64, ISSUE + "2", "")
    go(study, out, ISSUE + "2")
    text = (out / f"{n.REPORT}.md").read_text("utf-8")
    assert "broke off" in text and "nothing was saved" in text
    assert text.count("- Began ") == 2


def test_a_start_killed_from_outside_is_seen(
    study: n.Study, home: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    n.begin_read(None, FREEZE_SHA, YES, "")  # and then the power goes
    go(study, out, ISSUE + "2")
    runs = json.loads(n.mark().read_bytes())["runs"]
    assert runs[0]["broke_off"] == "at a time not known" and len(runs) == 2


def test_a_fault_after_the_mark_uses_the_read_up(
    study: n.Study, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What is whole is released, what is missing is named, and nothing is repeated."""
    out, real = tmp_path / "out", n.write_whole

    def full(path: Path, data: bytes) -> None:
        if path.name == "t1-new-years-six-days.csv.gz":
            raise OSError("no room")
        real(path, data)

    monkeypatch.setattr(n, "write_whole", full)
    go(study, out)
    report = json.loads((out / f"{n.REPORT}.json").read_bytes())
    assert report["missing"] == ["t1-new-years-six-days.csv.gz"]
    assert "Missing outputs: t1-new-years-six-days.csv.gz" in (
        (out / f"{n.REPORT}.md").read_text("utf-8")
    )
    assert len(list(out.glob("*.csv.gz"))) == 5
    with pytest.raises(ReadOnlyError, match="READ_BEFORE"):
        n.refuse_a_second(tmp_path / "new")


def test_a_report_lost_after_the_mark_is_not_made_again(
    study: n.Study, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*given: Any) -> None:
        raise OSError("no room")

    monkeypatch.setattr(n, "write_pair", full)
    with pytest.raises(OSError):
        go(study, tmp_path / "out")
    entry = json.loads(n.mark().read_bytes())
    assert entry["state"] == "used"
    assert entry["missing"] == [f"{n.REPORT}.json", f"{n.REPORT}.md"]
    with pytest.raises(ReadOnlyError, match="READ_BEFORE"):
        n.refuse_a_second(tmp_path / "new")


def test_a_mark_or_a_result_that_is_there_already(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    assert n.refuse_a_second(out) is None
    out.mkdir()
    for name in ("t1-new-years-six-days.csv.gz", f"{n.REPORT}.md"):
        (out / name).write_text("")
        with pytest.raises(ReadOnlyError, match="the output folder has a result"):
            n.refuse_a_second(out)
        (out / name).unlink()
    n.mark().parent.mkdir(parents=True)
    for text in (
        "",
        "{}",
        '{"state": "?", "runs": [1]}',
        '{"state": "opened", "runs": []}',
    ):
        n.mark().write_text(text)
        with pytest.raises(ReadOnlyError, match="cannot be understood"):
            n.refuse_a_second(out)
    n.mark().unlink()
    rows, sha = trial_ledger.load()
    mine = replace(rows[-1], study_id=n.STUDY, candidate=n.KEY)
    monkeypatch.setattr(trial_ledger, "load", lambda: ([*rows, mine], sha))
    with pytest.raises(ReadOnlyError, match="in the trial ledger"):
        n.refuse_a_second(out)


# ---- the owner's yes ----------------------------------------------------------------------------------------------


def test_the_yes_to_the_read_names_the_freeze_record(tmp_path: Path) -> None:
    path = tmp_path / "yes.md"
    good = f"{n.READ_MARKER}\nHis words. Freeze record `{FREEZE_SHA}`.\n"
    for encoding in ("utf-8", "utf-8-sig", "utf-16"):
        path.write_text(good, encoding=encoding)
        found = n.approval_text(path, FREEZE_SHA)
        assert found == hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ReadOnlyError, match="does not name this freeze"):
        n.approval_text(path, "0" * 64)
    for other in ("v1-build", "v1-readings-1"):
        path.write_text(good.replace("v1-read", other))
        with pytest.raises(ReadOnlyError, match="not the yes to this read"):
            n.approval_text(path, FREEZE_SHA)
    path.write_bytes(b"\xff\x00\xd8")
    with pytest.raises(ReadOnlyError, match="WRONG_APPROVAL"):
        n.approval_text(path, FREEZE_SHA)
    for nothing in (None, tmp_path / "none.md"):
        with pytest.raises(ReadOnlyError, match="NEEDS_THE_YES"):
            n.approval_text(nothing, FREEZE_SHA)
    assert n.require_yes(YES, "x") == YES
    for old in (n.TEXT, n.APPROVAL, n.BUILD, n.NOTE, n.NOTE_APPROVAL):
        with pytest.raises(ReadOnlyError, match="WRONG_APPROVAL"):
            n.require_yes(ISSUE + old.removeprefix("issuecomment-"), "x")
    for bad in (None, "", "yes", YES + "x"):
        with pytest.raises(ReadOnlyError, match="NEEDS_A_YES"):
            n.require_yes(bad, "x")


def test_the_last_day_is_that_of_colombo() -> None:
    n.in_time(bf.ms("2027-02-28T18:29"))
    with pytest.raises(ReadOnlyError, match="TOO_LATE"):
        n.in_time(bf.ms("2027-02-28T18:30"))


def test_the_texts_are_the_approved_ones() -> None:
    library.require(TEXTS, n.TEXTS)
    approval = (TEXTS / "broad-signal-t1-new-years-approval.md").read_text("utf-8")
    build = (TEXTS / "broad-signal-t1-new-years-build-approval.md").read_text("utf-8")
    at, sha = n.TEXTS["broad-signal-t1-new-years.md"]
    assert at in approval and sha in approval and at in build and sha in build
    assert '"1 yes, 2 yes, 3 yes, 4 yes"' in build
    note = (TEXTS / "broad-signal-t1-new-years-readings-approval.md").read_text("utf-8")
    assert all(one in note for one in n.TEXTS["broad-signal-t1-new-years-readings.md"])
    for coin, key in (("BTCUSDT", n.SEVEN), ("LTCUSDT", n.SIX)):
        with pytest.raises(ReadOnlyError, match="AFTER_THE_WINDOW"):
            bd.Tape(coin, "15m", nf.limits_of(key)).add(
                bf.UNSEEN_END, (1, 1, 1, 1, 1, -1)
            )


# ---- the files and the command --------------------------------------------------------------------------------------


COLUMNS = {
    "klines": ",".join(nf.CSV_HEADER),
    "funding": ",".join(nf.FUNDING_COLUMNS),
}
STOP = bf.ms("2025-07-03")  # the window's end in these tests


def text_of(coin: str, dataset: str, interval: str, rows: Iterable[list[str]]) -> bytes:
    source = "klines" if dataset == "klines" else "fundingRate"
    top = f"# source=binance-usdm-rest-{source} venue=BINANCE-USDM symbol={coin} dataset={dataset} interval={interval}\n"
    body = "".join(",".join(row) + "\n" for row in rows)
    return (top + COLUMNS[dataset] + "\n" + body).encode()


def signed(data: bytes) -> bytes:
    """The file with the hash of its own text in its header, as the downloader does."""
    top, rest = data.split(b"\n", 1)
    top = top.rsplit(b" content_sha256=", 1)[0]
    found = hashlib.sha256(top + b"\n" + rest).hexdigest()
    return top + f" content_sha256={found}\n".encode() + rest


def with_close(rows: list[list[str]], step: int) -> list[list[str]]:
    return [[*row[:6], str(int(row[0]) + step - 1)] for row in rows]


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """SYNTHETIC files of all 13 coins, whole, with rows after the window that are not
    even text."""
    base = tmp_path_factory.mktemp("data")
    (base / "um-futures").mkdir()
    rows = check.synthetic_rows(580, "2023-12-01")
    some = dict(zip(bf.DESIGN_COINS, reversed(rows.values()), strict=True))
    old: dict[str, Any] = {}
    for coin, (quarters, hours, funding) in (rows | some).items():
        old[coin] = {"files": {}}
        for kind, dataset, interval, lines in (
            ("candles_15m", "klines", "15m", with_close(quarters, QUARTER)),
            ("candles_1h", "klines", "1h", with_close(hours, HOUR)),
            ("funding", "funding", "8h", [[str(at), str(r)] for at, r in funding]),
        ):
            data = text_of(coin, dataset, interval, lines)
            name = f"{coin}_{dataset}_{interval}.csv"
            after = f"{STOP},not a price\n".encode() + b"\xff\xfe December 2026"
            (base / "um-futures" / name).write_bytes(signed(data + after))
            columns = (COLUMNS[dataset] + "\n").encode()
            early = columns + b"".join(
                (",".join(r) + "\n").encode()
                for r in lines
                if int(r[0]) < bf.SCREEN_END
            )
            old[coin]["files"][kind] = {
                "name": name,
                "bytes_before_2025": len(early),
                "sha256_rows_before_2025": hashlib.sha256(early).hexdigest(),
            }
    (base / "old.json").write_text(json.dumps({"study": bf.STUDY, "coins": old}))
    rules = {"minimum_order_usdt": "5"} | dict.fromkeys(
        ("quantity_step", "minimum_quantity"), "0.0001"
    )
    kept = {"read_on": "2026-12-27", "coins": dict.fromkeys(old, rules)}
    (base / "rules.json").write_text(json.dumps(kept))
    return base


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def small_window(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nf, "UNSEEN_END", STOP)
    monkeypatch.setattr(n, "UNSEEN_END", STOP)
    monkeypatch.setattr(nf, "OTHERS_FROM", "2023-12-01")
    monkeypatch.setattr(nf, "FIRST_DAYS", {})
    monkeypatch.setattr(nf, "OLD_CHECK", sha(folder / "old.json"))


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda b: b, []),
        (lambda b: b.replace(b"interval=15m", b"interval=1h", 1), ["WRONG_HEADER"]),
        (lambda b: b.replace(b"open_time", b"when", 1), ["WRONG_COLUMNS"]),
        (lambda b: line_out(b, 40), ["NOT_THE_OLD_ROWS"]),  # a row of 2023
        (lambda b: other_volume(b, 40), ["NOT_THE_OLD_ROWS"]),  # of the same length
        (lambda b: line_out(b, 1), ["NOT_THE_OLD_ROWS"]),
        (lambda b: b"".join(b.splitlines(True)[:3]), ["EMPTY"]),
        (lambda b: b"".join(b.splitlines(True)[:-300]), ["TOO_SHORT", "TOO_FEW"]),
        (lambda b: line_out(b, 45_000, 300), ["TOO_FEW"]),
        (lambda b: line_out(b, 45_000), []),  # one missing candle is no fault
        (lambda b: swapped(b, 45_000), ["OUT_OF_ORDER"]),
        (lambda b: spoiled(b, 45_000), ["BAD_ROWS"]),
    ],
)
def test_the_file_check_names_every_fault(
    change: Callable[[bytes], bytes],
    said: list[str],
    folder: Path,
    small_window: None,
    tmp_path: Path,
) -> None:
    name = "LTCUSDT_klines_15m.csv"
    old = nf.old_facts(folder / "old.json")[name]
    path = tmp_path / name
    path.write_bytes(signed(change((folder / "um-futures" / name).read_bytes())))
    faults, facts = nf.one_file(path, "LTCUSDT", "klines", "15m", old)
    assert [fault.split(":")[0] for fault in faults] == said
    assert nf.one_file(tmp_path / "x.csv", "LTCUSDT", "klines", "15m", old) == (
        ["MISSING"],
        {},
    )
    if not said:
        gone = facts["missing_window"]
        assert gone == (path.read_bytes().count(b"\n") < 55_683)
        assert facts["last"] == "2025-07-02 23:45"
        assert facts["first"] == "2023-12-01 00:00"
        assert "NOT_THE_OLD_ROWS" in " ".join(
            nf.one_file(path, "LTCUSDT", "klines", "15m", None)[0]
        )


@pytest.mark.parametrize("frame", ["15m", "1h"])
def test_missing_candles_are_those_of_the_window_alone(
    frame: str, folder: Path, small_window: None, tmp_path: Path
) -> None:
    """At its start, inside, at its end, and just before it, which is no part of it."""
    name = f"LTCUSDT_klines_{frame}.csv"
    step = nf.interval_ms(frame)
    data, path = (folder / "um-futures" / name).read_bytes(), tmp_path / name
    lines = data.splitlines(True)
    first = next(
        k
        for k, line in enumerate(lines)
        if line.startswith(str(bf.SCREEN_END).encode())
    )
    end = first + (STOP - bf.SCREEN_END) // step  # the row after the last candle
    january, last = "2025-01-01 00:00", bf.stamp(STOP - step)
    for gone, count, said, gaps in (
        ([end - 1], 1, ["TOO_SHORT"], [f"from {last}: 1 candle"]),
        ([first - 1], 0, [], []),
        ([first], 1, [], [f"from {january}: 1 candle"]),
        (
            [first - 2, first - 1, first, first + 1],
            2,
            [],
            [f"from {january}: 2 candles"],
        ),
        (
            [first + 9, first + 50, first + 51, end - 1],
            4,
            ["TOO_SHORT"],
            [
                f"from {bf.stamp(bf.SCREEN_END + 50 * step)}: 2 candles",
                f"from {bf.stamp(bf.SCREEN_END + 9 * step)}: 1 candle",
                f"from {last}: 1 candle",
            ],
        ),
    ):
        left = [line for k, line in enumerate(lines) if k not in gone]
        path.write_bytes(signed(b"".join(left)))
        early = [k for k in range(2, first) if k not in gone]
        rows = lines[1] + b"".join(lines[k] for k in early)
        old = {  # as if the old reads had had the same gap before 2025
            "bytes_before_2025": len(rows),
            "sha256_rows_before_2025": hashlib.sha256(rows).hexdigest(),
        }
        faults, facts = nf.one_file(path, "LTCUSDT", "klines", frame, old)
        assert [fault.split(":")[0] for fault in faults] == said, gone
        assert facts["missing_window"] == count, gone
        assert facts["expected_window"] == facts["present_window"] + count
        assert facts["longest_gaps"] == gaps, gone


def test_only_a_whole_file_check_of_this_window_is_taken(tmp_path: Path) -> None:
    kinds = {"candles_15m": "klines_15m", "candles_1h": "klines_1h", "funding": "f"}
    whole: dict[str, Any] = {
        "report": nf.REPORT,
        "ready": True,
        "funding": nf.VERIFIED,
        "window": ["2025-01-01 00:00", "2026-12-01 00:00"],
        "old_file_check_sha256": nf.OLD_CHECK,
        "coins": {
            c: {"files": {k: {"name": f"{c}_{x}.csv"} for k, x in kinds.items()}}
            for c in nf.COINS
        },
    }
    path = tmp_path / "files.json"

    def told(**change: Any) -> dict[str, Any]:
        path.write_text(json.dumps(whole | change))
        return nf.read_check(path, sha(path))

    assert told() == whole
    assert told(funding=nf.MATCHES)["funding"] == nf.MATCHES
    fewer = dict(list(whole["coins"].items())[1:])
    for change in (
        {"ready": False},
        {"funding": nf.UNVERIFIED},
        {"funding": nf.REFUSED},
        {"report": "broad-sealed-files"},
        {"window": ["2025-01-01 00:00", "2027-01-01 00:00"]},
        {"old_file_check_sha256": "0"},
        {"coins": fewer},
    ):
        with pytest.raises(ReadOnlyError, match="FILES_NOT_READY"):
            told(**change)
    for files in (
        {"funding": {"name": "BTCUSDT_f.csv"}},
        whole["coins"]["ETHUSDT"]["files"],
    ):
        with pytest.raises(ReadOnlyError, match="WRONG_FILE_CHECK"):
            told(coins=whole["coins"] | {"BTCUSDT": {"files": files}})


def test_a_file_that_is_not_the_text_its_header_states(
    folder: Path, small_window: None, tmp_path: Path
) -> None:
    """A possible price of the window, a row after it, or no hash at all."""
    name = "LTCUSDT_klines_15m.csv"
    old = nf.old_facts(folder / "old.json")[name]
    data, path = (folder / "um-futures" / name).read_bytes(), tmp_path / name
    lines = data.splitlines(True)
    cells = lines[52_000].split(b",")
    assert int(cells[0]) >= bf.SCREEN_END and cells[4] != cells[2]
    cells[4] = cells[2]  # the close is the candle's high
    lines[52_000] = b",".join(cells)
    for changed in (
        b"".join(lines),
        data.replace(b"December 2026", b"December 2027"),
        re.sub(rb" content_sha256=\w+", b"", data, count=1),
    ):
        assert changed != data
        path.write_bytes(changed)
        faults, _ = nf.one_file(path, "LTCUSDT", "klines", "15m", old)
        assert [fault.split(":")[0] for fault in faults] == ["CHANGED"]


def test_every_regular_payment_must_be_there(
    folder: Path, small_window: None, tmp_path: Path
) -> None:
    """183 days of 3 payments. One missing is a fault; over 1% is the older one too."""
    name = "ETHUSDT_funding_8h.csv"
    old = nf.old_facts(folder / "old.json")[name]
    data, path = (folder / "um-futures" / name).read_bytes(), tmp_path / name
    lines = data.splitlines(True)
    start = str(bf.SCREEN_END).encode()
    first = next(k for k, one in enumerate(lines) if one.startswith(start))
    count = 183 * 3

    def told(left: list[bytes]) -> tuple[list[str], dict[str, Any]]:
        path.write_bytes(signed(b"".join(left)))
        faults, facts = nf.one_file(path, "ETHUSDT", "funding", "8h", old)
        return [fault.split(":")[0] for fault in faults], facts

    january = "from 2025-01-01 00:00: "
    for begin, gone, said, longest in (
        (0, 0, [], []),
        (0, 1, ["FUNDING_MISSING"], [january + "1 payment"]),
        (0, 5, ["FUNDING_MISSING"], [january + "5 payments"]),
        (0, 6, ["TOO_FEW", "FUNDING_MISSING"], [january + "6 payments"]),
        (
            count - 1,
            1,
            ["TOO_SHORT", "FUNDING_MISSING"],
            ["from 2025-07-02 16:00: 1 payment"],
        ),
    ):
        faults, facts = told(lines[: first + begin] + lines[first + begin + gone :])
        assert faults == said
        assert facts["longest_gaps"] == longest
        held = {"ETH": {"files": {"funding": facts | {"name": name}}}}
        assert nf.counts({"coins": held})[name] == {
            "expected": count,
            "present": count - gone,
            "missing": gone,
            "longest_gap": (longest or ["none"])[0],
            "rows_in_between": 0,
        }
    # The outside reviewer's file: every 8-hour block has a row, at 04:00, 12:00, 20:00.
    moved = [
        str(int(one.split(b",")[0]) + 4 * HOUR).encode() + b",0.0001\n"
        for one in lines[first : first + count]
    ]
    faults, facts = told(lines[:first] + moved + lines[first + count :])
    assert faults == ["FUNDING_MISSING"]
    assert (facts["present_window"], facts["rows_in_between"]) == (0, count)
    # A payment some milliseconds late was never stored so by the downloader.
    late = lines[first].replace(start, str(bf.SCREEN_END + 5).encode())
    assert told([*lines[:first], late, *lines[first + 1 :]])[0] == [
        "OFF_THE_HOUR",
        "FUNDING_MISSING",
    ]
    other = [lines[0].replace(b"rest-fundingRate", b"archive"), *lines[1:]]
    assert told(other)[0] == ["WRONG_SOURCE"]


def with_extra(data: bytes, extra: Iterable[int]) -> bytes:
    """SYNTHETIC: more payments, at these times, in their place."""
    top, names, *rows = data.splitlines(True)
    held = [one for one in rows if one[:13].isdigit() and int(one[:13]) < STOP]
    more = [f"{at},0.0003\n".encode() for at in extra]
    tail = rows[len(held) :]
    ordered = sorted(held + more, key=lambda one: int(one.split(b",")[0]))
    return signed(b"".join([top, names, *ordered, *tail]))


MARCH = bf.ms("2025-03-01")
EXTRA = [MARCH + 4 * HOUR + k * 8 * HOUR for k in range(9)]  # every 4 hours, 3 days


def test_payments_in_between_are_told_with_their_spacing(
    folder: Path, small_window: None, tmp_path: Path
) -> None:
    name = "ETHUSDT_funding_8h.csv"
    old = nf.old_facts(folder / "old.json")[name]
    data, path = (folder / "um-futures" / name).read_bytes(), tmp_path / name
    hourly = [MARCH + 30 * DAY + k * HOUR for k in (1, 2, 3, 5, 6, 7)]
    path.write_bytes(with_extra(data, [*EXTRA, *hourly]))
    faults, facts = nf.one_file(path, "ETHUSDT", "funding", "8h", old)
    assert faults == [] and facts["rows_in_between"] == 15
    assert facts["missing_window"] == 0
    assert facts["stretches_in_between"] == [
        "2025-03-01 04:00 to 2025-03-03 20:00: 9 in between, payments 4 hours apart",
        "2025-03-31 01:00 to 2025-03-31 07:00: 6 in between, payments 1 and 2 hours"
        " apart",
    ]

    path.write_bytes(with_extra(data, [MARCH + 5 * HOUR]))
    assert nf.one_file(path, "ETHUSDT", "funding", "8h", old)[1][
        "stretches_in_between"
    ] == [
        "2025-03-01 05:00 to 2025-03-01 05:00: 1 in between, payments 3 and 5 hours apart"
    ]


@pytest.mark.parametrize(
    ("hours", "faults", "between", "only_there"),
    [
        ((4, 12, 20), ["FUNDING_MISSING"], 3, None),
        ((0, 4, 16), ["FUNDING_MISSING"], 1, None),
        ((0, 4, 8, 16), [], 1, 1),  # 12 was lost; the archive has it
        ((0, 8, 16), [], 0, None),  # 4 was lost, and nothing here can show it
        ((0, 8, 8, 16), ["OUT_OF_ORDER"], None, None),
    ],
)
def test_the_reviewers_examples_of_one_day(
    hours: tuple[int, ...],
    faults: list[str],
    between: int | None,
    only_there: int | None,
    folder: Path,
    small_window: None,
    tmp_path: Path,
) -> None:
    name = "ETHUSDT_funding_8h.csv"
    old = nf.old_facts(folder / "old.json")[name]
    data, path = (folder / "um-futures" / name).read_bytes(), tmp_path / name
    day = {str(MARCH + k * 8 * HOUR).encode() for k in range(3)}
    left = [one for one in data.splitlines(True) if one.split(b",")[0] not in day]
    path.write_bytes(with_extra(b"".join(left), [MARCH + h * HOUR for h in hours]))
    found, facts = nf.one_file(path, "ETHUSDT", "funding", "8h", old)
    assert [fault.split(":")[0] for fault in found] == faults
    assert facts.get("rows_in_between") == between
    if only_there is not None:
        theirs = sorted([*REGULAR, MARCH + 4 * HOUR, MARCH + 12 * HOUR])
        month_files(tmp_path / "archive", "ETHUSDT", theirs)
        ours = [at for at in theirs if at < STOP and at != MARCH + 12 * HOUR]
        one = fa.compare(tmp_path / "archive", "ETHUSDT", ours, bf.SCREEN_END, STOP)
        assert (one["only_in_the_archive"], one["only_in_our_file"]) == (only_there, 0)


@pytest.mark.parametrize(
    ("frame", "expected", "most"), [("15m", 67_104, 671), ("1h", 16_776, 167)]
)
def test_the_one_percent_of_the_whole_window(
    frame: str, expected: int, most: int, tmp_path: Path
) -> None:
    """SYNTHETIC candles for all 699 days, with the real borders."""
    step, first = nf.interval_ms(frame), bf.ms("2020-06-01")
    path = tmp_path / f"BTCUSDT_klines_{frame}.csv"
    january = bf.SCREEN_END
    early = [[str(first), "5", "5", "5", "5", "1", str(first + step - 1)]]
    rows = early + [
        [str(at), "5", "5", "5", "5", "1", str(at + step - 1)]
        for at in range(january, bf.UNSEEN_END, step)
    ]
    assert len(rows) - 1 == expected
    old = COLUMNS["klines"] + "\n" + ",".join(early[0]) + "\n"
    pinned = {
        "bytes_before_2025": len(old),
        "sha256_rows_before_2025": hashlib.sha256(old.encode()).hexdigest(),
    }
    for gone, said in ((most, []), (most + 1, ["TOO_FEW"])):
        left = rows[:101] + rows[101 + gone :]
        path.write_bytes(signed(text_of("BTCUSDT", "klines", frame, left)))
        faults, facts = nf.one_file(path, "BTCUSDT", "klines", frame, pinned)
        assert [fault.split(":")[0] for fault in faults] == said
        assert facts["missing_window"] == gone
        where = bf.stamp(january + 100 * step)
        assert facts["longest_gaps"] == [f"from {where}: {gone} candles"]


def test_the_first_days_are_those_of_the_data_approval() -> None:
    root = Path(__file__).parents[2] / "docs/research/data"
    text = (root / "broad-signal-study-v1-data-approval.md").read_text("utf-8")
    line = next(one for one in text.splitlines() if one.startswith("- Later starts: "))
    late, others = line.removeprefix("- Later starts: ").rstrip(".").split("; ")
    assert nf.FIRST_DAYS == dict(one.split(" ") for one in late.split(", "))
    assert others == f"the others {nf.OTHERS_FROM}"


@pytest.mark.parametrize("frame", ["15m", "1h"])
@pytest.mark.parametrize("coin", nf.COINS)
def test_each_coin_starts_on_its_own_day_and_no_other(
    coin: str, frame: str, tmp_path: Path
) -> None:
    """SYNTHETIC: a few candles at the coin's real first day, a day before and after."""
    step = nf.interval_ms(frame)
    real = {"DOGEUSDT": "2020-07-10", "SOLUSDT": "2020-10-01"}
    real |= {"DOTUSDT": "2020-08-22", "AVAXUSDT": "2020-09-23"}
    day = bf.ms(real.get(coin, "2020-06-01"))
    path = tmp_path / f"{coin}_klines_{frame}.csv"
    for moved in (-DAY, -step, 0, 9 * HOUR, DAY):
        times = (day + moved, bf.SCREEN_END, bf.UNSEEN_END - step)
        rows = [[str(at), "5", "5", "5", "5", "1", str(at + step - 1)] for at in times]
        old = f"{COLUMNS['klines']}\n{','.join(rows[0])}\n".encode()
        pinned = {
            "bytes_before_2025": len(old),
            "sha256_rows_before_2025": hashlib.sha256(old).hexdigest(),
        }
        path.write_bytes(signed(text_of(coin, "klines", frame, rows)))
        faults, _ = nf.one_file(path, coin, "klines", frame, pinned)
        wrong = [f"WRONG_START: {bf.stamp(day + moved)}"]
        found = [fault for fault in faults if not fault.startswith("TOO_FEW")]
        assert found == ([] if moved in (0, 9 * HOUR) else wrong)


@pytest.mark.parametrize("kind", ["15m", "1h", "funding"])
@pytest.mark.parametrize("coin", nf.COINS)
def test_a_file_without_its_first_rows_is_not_the_old_one(
    coin: str, kind: str, tmp_path: Path
) -> None:
    """SYNTHETIC: it begins on the right day, one or two rows late."""
    begins = {"DOGEUSDT": "2020-07-10T09:00", "DOTUSDT": "2020-08-22T07:00"}
    begins |= {"AVAXUSDT": "2020-09-23T07:00", "SOLUSDT": "2020-10-01"}
    first, step = bf.ms(begins.get(coin, "2020-06-01")), 8 * HOUR
    dataset, interval = "funding", "8h"
    if kind != "funding":
        dataset, interval, step = "klines", kind, nf.interval_ms(kind)
    first += -first % step
    window = range(bf.SCREEN_END, bf.UNSEEN_END, step)
    times = [first + k * step for k in range(4)]
    times += window if kind == "funding" else (window[0], window[-1])
    rows = [
        [str(at), "0.0001"]
        if kind == "funding"
        else [str(at), "5", "5", "5", "5", "1", str(at + step - 1)]
        for at in times
    ]
    old = COLUMNS[dataset] + "\n" + "".join(",".join(r) + "\n" for r in rows[:4])
    pinned = {
        "bytes_before_2025": len(old),
        "sha256_rows_before_2025": hashlib.sha256(old.encode()).hexdigest(),
    }
    path = tmp_path / f"{coin}_{dataset}_{interval}.csv"
    for gone in (0, 1, 2):
        path.write_bytes(signed(text_of(coin, dataset, interval, rows[gone:])))
        faults, _ = nf.one_file(path, coin, dataset, interval, pinned)
        found = [one.split(":")[0] for one in faults if not one.startswith("TOO_FEW")]
        assert found == (["NOT_THE_OLD_ROWS"] if gone else [])


# ---- against the exchange's archive ----------------------------------------------------------------


def month_files(folder: Path, coin: str, times: Iterable[int]) -> None:
    """SYNTHETIC month files in the form of the exchange's archive."""
    folder.mkdir(exist_ok=True)
    months: dict[str, list[int]] = defaultdict(list)
    for at in times:
        months[bf.stamp(at)[:7]].append(at)
    for month, held in months.items():
        name = f"{coin}-fundingRate-{month}"
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as made:
            rows = "".join(f"{at + 7},8,0.0001\n" for at in held)  # 7 ms late
            head = "calc_time,funding_interval_hours,last_funding_rate\n"
            made.writestr(f"{name}.csv", head + rows)
        path = folder / f"{name}.zip"
        path.write_bytes(packed.getvalue())
        (folder / f"{name}.zip.CHECKSUM").write_text(f"{sha(path)}  {name}.zip\n")


REGULAR = range(bf.SCREEN_END, bf.ms("2025-08-01"), 8 * HOUR)


def test_the_archive_must_have_the_very_same_times(tmp_path: Path) -> None:
    ours = [at for at in sorted([*REGULAR, *EXTRA]) if at < STOP]
    folder = tmp_path / "archive"

    def against(times: Iterable[int]) -> tuple[int, int]:
        month_files(folder, "ETHUSDT", sorted(times))
        one = fa.compare(folder, "ETHUSDT", ours, bf.SCREEN_END, STOP)
        assert len(one["files_sha256"]) == 7
        assert "0.000" not in json.dumps(one)
        return one["only_in_the_archive"], one["only_in_our_file"]

    whole = [*REGULAR, *EXTRA]
    assert against(whole) == (0, 0)
    assert against([*whole, MARCH + 76 * HOUR]) == (1, 0)
    assert against(whole[:-1]) == (0, 1)
    # One second off is taken at the hour, more is another time (7 ms are added).
    assert against([*whole[:-1], EXTRA[-1] - 1_007]) == (0, 0)
    assert against([*whole[:-1], EXTRA[-1] - 1_008]) == (1, 1)
    assert against([*whole[:-1], EXTRA[-1] + 993]) == (0, 0)
    assert against([*whole[:-1], EXTRA[-1] + 994]) == (1, 1)
    assert fa.months(bf.SCREEN_END, bf.UNSEEN_END)[::11] == [
        "2025-01", "2025-12", "2026-11",
    ]  # fmt: skip
    assert len(fa.months(bf.SCREEN_END, bf.UNSEEN_END)) == 23


def test_a_payment_at_the_border_of_two_months(tmp_path: Path) -> None:
    """Midnight of 1 April, stamped before it: it stands in the file of March."""
    folder, april = tmp_path / "archive", bf.ms("2025-04-01")
    ours = [at for at in REGULAR if at < STOP]
    others = [at for at in REGULAR if at != april]
    for early, found in ((april - 1_007, (0, 0)), (april - 1_008, (1, 1))):
        month_files(folder, "ETHUSDT", sorted([*others, early]))
        one = fa.compare(folder, "ETHUSDT", ours, bf.SCREEN_END, STOP)
        assert (one["only_in_the_archive"], one["only_in_our_file"]) == found
    # In both files: the same payment twice, which a set would hide.
    month_files(folder, "ETHUSDT", sorted([*REGULAR, april - 17]))
    with pytest.raises(fa.NotUsable, match="2025-04.zip .* or twice"):
        fa.compare(folder, "ETHUSDT", ours, bf.SCREEN_END, STOP)
    # The window's own borders: nothing after it counts.
    month_files(folder, "ETHUSDT", REGULAR)
    assert fa.compare(folder, "ETHUSDT", ours, bf.SCREEN_END, STOP)["times"] == 549


def test_an_archive_that_cannot_answer(tmp_path: Path) -> None:
    folder, name = tmp_path / "archive", "ETHUSDT-fundingRate-2025-03.zip"
    zipped, stated = folder / name, folder / f"{name}.CHECKSUM"

    def fails(why: str) -> None:
        with pytest.raises(fa.NotUsable, match=why):
            fa.compare(folder, "ETHUSDT", REGULAR, bf.SCREEN_END, STOP)
        month_files(folder, "ETHUSDT", REGULAR)

    def refill(rows: str) -> None:
        with zipfile.ZipFile(zipped, "w") as made:
            made.writestr("x.csv", rows)
        stated.write_text(f"{sha(zipped)}  {name}")

    month_files(folder, "ETHUSDT", REGULAR)
    zipped.unlink()
    fails("2025-03.zip is missing")
    stated.unlink()
    fails("has no checksum")
    stated.write_text(f"{sha(zipped)}  another.zip")
    fails("has no checksum")
    zipped.write_bytes(zipped.read_bytes() + b"x")
    fails("does not match")
    zipped.write_bytes(b"no zip")
    stated.write_text(f"{sha(zipped)}  {name}")
    fails("cannot be read")
    for rows, why in (
        ("when,x\n1,2\n", "cannot be read"),
        ("calc_time,x\nabc,2\n", "cannot be read"),
        ("calc_time,x\n", "payments of its month"),
        (f"calc_time,x\n{bf.ms('2025-04-02')},2\n", "payments of its month"),
        (f"calc_time,x\n{MARCH},2\n{MARCH + 3},2\n", "out of order or twice"),
    ):
        refill(rows)
        fails(why)
    # The older study kept the checksums in one list, after its own comparison.
    kept = {}
    for one in folder.glob("*.CHECKSUM"):
        kept[one.name.removesuffix(".CHECKSUM")] = one.read_text().split()[0]
        one.unlink()
    (folder / fa.MANIFEST).write_text(json.dumps(kept))
    found = fa.compare(folder, "ETHUSDT", REGULAR[:549], bf.SCREEN_END, STOP)
    assert found["files_sha256"] == kept and found["only_in_the_archive"] == 0
    (folder / fa.MANIFEST).write_text(json.dumps(kept | {name: "0" * 64}))
    fails("does not match")


def line_out(data: bytes, place: int, count: int = 1) -> bytes:
    lines = data.splitlines(True)
    return b"".join(lines[: place + 1] + lines[place + 1 + count :])


def other_volume(data: bytes, place: int) -> bytes:
    lines = data.splitlines(True)
    cells = lines[place].split(b",")
    cells[5] = bytes([cells[5][0] ^ 1]) + cells[5][1:]  # another first digit
    lines[place] = b",".join(cells)
    return b"".join(lines)


def swapped(data: bytes, place: int) -> bytes:
    lines = data.splitlines(True)
    lines[place], lines[place + 1] = lines[place + 1], lines[place]
    return b"".join(lines)


def spoiled(data: bytes, place: int) -> bytes:
    lines = data.splitlines(True)
    cells = lines[place].split(b",")
    cells[2] = b"1"  # the high is below the low
    lines[place] = b",".join(cells)
    return b"".join(lines)


class Desk:
    def __init__(
        self, data: Path, folder: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self.data, self.folder, self.capsys = data, folder, capsys
        self.out, self.yes = folder / "out", folder / "yes.md"

    def go(self, stage: str, **more: Any) -> tuple[int, str]:
        given: dict[str, Any] = {
            "--data": self.data,
            "--old-files": self.data / "old.json",
            "--rules": self.data / "rules.json",
            "--rules-sha256": sha(self.data / "rules.json"),
            "--files": self.out / f"{nf.REPORT}.json",
            "--texts": TEXTS,
            "--out": self.out,
            "--approval": YES,
        }
        if given["--files"].is_file():
            given["--files-sha256"] = sha(given["--files"])
        if (self.out / n.FREEZE).is_file() and stage == "read":
            frozen = given["--freeze-sha256"] = sha(self.out / n.FREEZE)
            self.yes.write_text(f"{n.READ_MARKER} {frozen}")
            given["--approval-text"] = self.yes
        given |= {f"--{name.replace('_', '-')}": value for name, value in more.items()}
        flat_ = [str(x) for k, v in given.items() if v is not None for x in (k, v)]
        code = main.main(["t1-new-years", "--stage", stage, *flat_])
        said = self.capsys.readouterr()
        return code, said.out + said.err


@pytest.fixture
def desk(
    folder: Path,
    small_window: None,
    home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Iterator[Desk]:
    monkeypatch.setattr(provenance, "code_commit", lambda git: "a" * 40)
    monkeypatch.setattr(n, "low_priority", lambda: "")
    monkeypatch.setattr(n, "self_check", lambda: "left out in this test")
    monkeypatch.setattr(n, "in_time", lambda: None)
    yield Desk(folder, tmp_path, capsys)


def test_the_whole_command_on_synthetic_files(
    desk: Desk, study: n.Study, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """File check, freeze and read, and every refusal on the way. The files hold the
    same made-up prices as the study of the other tests."""
    for stage in ("files", "freeze", "read"):
        assert "NEEDS_A_YES" in desk.go(stage, approval=None)[1]
        build = ISSUE + n.BUILD.removeprefix("issuecomment-")
        assert "WRONG_APPROVAL" in desk.go(stage, approval=build)[1]
    assert "NEEDS_HASHES" in desk.go("freeze")[1]
    assert "NO_FILE_CHECK" in desk.go("freeze", files_sha256="0" * 64)[1]
    rules = desk.go("files", old_files=desk.data / "rules.json")[1]
    assert "WRONG_FILE_CHECK" in rules
    assert not desk.out.exists()

    code, said = desk.go("files")
    assert code == 0 and "**Ready: yes. FUNDING_VERIFIED.**" in said, said
    assert (
        "FUNDING_VERIFIED means that all required payment times were present." in said
    )
    assert "Compared with the archive: none." in said
    assert f"Not compared with the archive: {', '.join(nf.COINS)}." in said
    assert str(desk.data) not in said
    held = json.loads((desk.out / f"{nf.REPORT}.json").read_bytes())
    assert len(nf.file_hashes(held)) == 39 and held["approval"] == YES

    monkeypatch.setattr(nf, "load", lambda *given: pytest.fail("a candle was opened"))
    assert "NEEDS_THE_FREEZE" in desk.go("read")[1]
    assert "WRONG_FILE_CHECK" in desk.go("freeze", files_sha256="0" * 64)[1]
    assert "WRONG_RULES" in desk.go("freeze", rules_sha256="0" * 64)[1]
    code, said = desk.go("freeze")
    assert code == 0 and sha(desk.out / n.FREEZE) in said, said
    frozen = json.loads((desk.out / n.FREEZE).read_bytes())
    assert (
        frozen["texts_sha256"][f"broad-signal-t1-new-years.md ({n.TEXT})"]
        == (n.TEXTS["broad-signal-t1-new-years.md"][1])
    )
    assert frozen["changed_versions"] == [] and frozen["code_commit"] == "a" * 40
    counted = frozen["counts_in_window"]
    assert set(counted) == set(nf.file_hashes(held))
    assert {one["missing"] for one in counted.values()} == {0}
    assert counted["BTCUSDT_klines_1h.csv"]["expected"] == 183 * 24
    assert (frozen["funding"], frozen["funding_archive"]) == (nf.VERIFIED, {})
    assert frozen["order_minimums_read_on"] == "2026-12-27"
    assert frozen["last_entry"] == "2025-06-22 16:15"

    # Every refusal here leaves no mark: the read has not begun.
    assert "NEEDS_THE_YES" in desk.go("read", approval_text=None)[1]
    assert (
        "WRONG_FREEZE"
        in desk.go(
            "read", freeze_sha256="0" * 64, approval_text=yes_to(tmp_path, "0" * 64)
        )[1]
    )
    with monkeypatch.context() as patch:
        patch.setattr(provenance, "code_commit", lambda git: "b" * 40)
        assert "NOT_AS_FROZEN: code_commit" in desk.go("read")[1]
    path = desk.data / "um-futures" / "BCHUSDT_funding_8h.csv"
    whole = path.read_bytes()
    try:
        path.write_bytes(whole.replace(b",0.0001\n", b",0.0002\n", 1))
        assert "CHANGED: BCHUSDT_funding_8h.csv" in desk.go("read")[1]
        path.unlink()
        assert "MISSING: BCHUSDT_funding_8h.csv" in desk.go("read")[1]
    finally:
        path.write_bytes(whole)
    assert not n.mark().exists()

    # A start that breaks off: a trace, nothing saved, and a new yes for the repeat.
    monkeypatch.setattr(nf, "load", lambda *given: {}["12.5 USDT"])
    code, said = desk.go("read")
    assert code == 2 and "BROKE_OFF: KeyError" in said and "12.5" not in said
    assert json.loads(n.mark().read_bytes())["state"] == "opened"


def yes_to(folder: Path, freeze_sha256: str) -> Path:
    path = folder / "another-yes.md"
    path.write_text(f"{n.READ_MARKER} {freeze_sha256}")
    return path


def test_the_read_goes_through_once(desk: Desk, study: n.Study) -> None:
    assert desk.go("files")[0] == 0
    assert desk.go("freeze")[0] == 0
    code, said = desk.go("read")
    assert code == 0 and f"Word: {study.word}" in said, said
    raw = (desk.out / f"{n.REPORT}.json").read_bytes()
    report = json.loads(raw)
    assert hashlib.sha256(raw).hexdigest() in said
    assert "SYNTHETIC" not in report["label"]
    assert report["lines"] == [
        {"line": o.number, "what": o.what, "found": o.found, "met": o.met}
        for o in study.lines
    ]
    assert report["beside"] == json.loads(json.dumps(study.beside))
    for name, digest in report["tables"].items():
        assert sha(desk.out / name) == digest
        assert (desk.out / name).read_bytes() == study.tables[name]
    text = (desk.out / f"{n.REPORT}.md").read_text("utf-8")
    assert "- FUNDING_VERIFIED means that all" in text
    assert "- Compared with the archive: none." in text
    assert "Order minimums, read on 2026-12-27:" in text
    assert text.count("Not judged: largest fall") == 3
    assert str(desk.folder) not in text + said and str(desk.data) not in text + said
    for stage in ("files", "freeze", "read"):
        assert "READ_BEFORE" in desk.go(stage, approval=ISSUE + "2")[1]


def test_a_coin_with_payments_in_between_needs_the_archive(
    desk: Desk, tmp_path: Path
) -> None:
    """Without it, or with one payment more in it, the way stops before the freeze."""
    path = desk.data / "um-futures" / "ETHUSDT_funding_8h.csv"
    whole, archive = path.read_bytes(), tmp_path / "archive"
    report = desk.out / f"{nf.REPORT}.json"
    try:
        path.write_bytes(with_extra(whole, EXTRA))
        code, said = desk.go("files")
        assert code == 2 and "**Ready: NO. FUNDING_COVERAGE_UNVERIFIED.**" in said
        assert "- ETHUSDT: 2025-03-01 04:00 to 2025-03-03 20:00: 9 in between" in said
        assert "FILES_NOT_READY" in desk.go("freeze")[1]
        assert "is missing" in desk.go("files", funding_archive=archive)[1]
        month_files(archive, "ETHUSDT", sorted([*REGULAR, *EXTRA, MARCH + 76 * HOUR]))
        code, said = desk.go("files", funding_archive=archive)
        assert code == 2 and "1 only there, 0 only in our file" in said
        assert "(the first: 2025-03-04 04:00)" in said
        month_files(archive, "ETHUSDT", sorted([*REGULAR, *EXTRA[1:]]))
        code, said = desk.go("files", funding_archive=archive)
        assert code == 2 and "0 only there, 1 only in our file" in said
        month_files(archive, "ETHUSDT", sorted([*REGULAR, *EXTRA]))
        code, said = desk.go("files", funding_archive=archive)
        assert code == 0 and "**Ready: yes. FUNDING_MATCHES_THE_ARCHIVE.**" in said
        assert str(archive) not in said and "0.0003" not in said
        assert "Compared with the archive: ETHUSDT." in said
        assert "Not compared with the archive: BTCUSDT, BNBUSDT, SOLUSDT" in said
        assert desk.go("freeze")[0] == 0
        frozen = json.loads((desk.out / n.FREEZE).read_bytes())
        assert frozen["funding"] == nf.MATCHES
        assert len(frozen["funding_archive"]["ETHUSDT"]["files_sha256"]) == 7
        # A coin before it with payments in between that the archive lacks.
        other = desk.data / "um-futures" / "BTCUSDT_funding_8h.csv"
        kept = other.read_bytes()
        try:
            other.write_bytes(with_extra(kept, EXTRA))
            said = desk.go("files", funding_archive=archive)[1]
            assert "Ready: NO. FUNDING_COVERAGE_UNVERIFIED" in said
            other.write_bytes(signed(b"".join(kept.splitlines(True)[:-9])))
            said = desk.go("files", funding_archive=archive)[1]
            assert "Ready: NO. FUNDING_REFUSED" in said
        finally:
            other.write_bytes(kept)
        assert json.loads(report.read_bytes())["ready"] is False
    finally:
        path.write_bytes(whole)


def test_the_word_tells_of_missing_candles(study: n.Study) -> None:
    counts = {
        "BTCUSDT_klines_15m.csv": {"missing": 4},
        "ETHUSDT_klines_15m.csv": {"missing": 1_000},
        "ETHUSDT_klines_1h.csv": {"missing": 2},
        "ETHUSDT_funding_8h.csv": {"missing": 0},
    }
    entry = {"freeze_sha256": "", "runs": [{"began": "-", "approval": "-"}]}
    said = "With 1,006 missing candles (1,004 of 15m and 2 of 1h), handled as readings"
    for held, told in ((counts, True), ({}, False)):
        facts = n.SYNTHETIC_FACTS | {"counts_in_window": held}
        text = n.to_markdown(n.report_of(study, facts, entry), "")
        assert (said in text) is told


def test_a_funding_file_of_an_unknown_interval_is_not_taken(desk: Desk) -> None:
    path = desk.data / "um-futures" / "ETHUSDT_funding_8h.csv"
    other = path.with_name("ETHUSDT_funding_3h.csv")
    path.rename(other)
    try:
        code, said = desk.go("files")
        assert (
            code == 2
            and "ETHUSDT funding: 1 files, one of 1, 2, 4 or 8 hours needed" in said
        )
        assert "Ready: NO. FUNDING_REFUSED" in said
        assert "means that all required" not in said
    finally:
        other.rename(path)


def test_a_missing_list_is_told_by_the_command(
    desk: Desk, study: n.Study, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert desk.go("files")[0] == 0 and desk.go("freeze")[0] == 0
    real, lost = n.write_whole, "t1-new-years-seven-signals.csv.gz"

    def full(path: Path, data: bytes) -> None:
        if path.name == lost:
            raise OSError("no room")
        real(path, data)

    monkeypatch.setattr(n, "write_whole", full)
    monkeypatch.setattr(n, "run", lambda markets, minimums: study)
    code, said = desk.go("read")
    assert code == 2 and f"MISSING_OUTPUT: {lost}" in said and "Word: " in said
    assert "READ_BEFORE" in desk.go("read", approval=ISSUE + "2")[1]


def test_a_changed_text_or_a_late_day_stops_every_stage(
    desk: Desk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "texts"
    folder.mkdir()
    for path in TEXTS.glob("broad-signal-*.md"):
        (folder / path.name).write_bytes(path.read_bytes())
    for name in n.TEXTS:
        kept = (folder / name).read_bytes()
        (folder / name).write_bytes(kept + b"\n")
        for stage in ("self-check", "files", "freeze", "read"):
            said = desk.go(stage, texts=folder)[1]
            assert "WRONG_LIBRARY" in said and name in said
        (folder / name).write_bytes(kept)

    def late() -> None:
        raise ReadOnlyError("TOO_LATE")

    monkeypatch.setattr(n, "in_time", late)
    for stage in ("files", "freeze", "read"):
        assert "TOO_LATE" in desk.go(stage)[1]
    assert desk.go("self-check")[0] == 0 and not desk.out.exists()


def test_the_self_check_passes() -> None:
    assert "self-check on synthetic data passed" in n.self_check()
