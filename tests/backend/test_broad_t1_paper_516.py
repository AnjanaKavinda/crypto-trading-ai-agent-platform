"""`t1-10-against-30-paper-v1`: every price here is made up (SYNTHETIC)."""

from __future__ import annotations

import copy
import csv
import gzip
import hashlib
import io
import json
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import replace
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from typing import Any

import httpx
import pytest
import test_broad_hand_516 as second
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_hand as bh
from trading_platform_api.research import broad_library as bl
from trading_platform_api.research import broad_t1_ideas_study as old
from trading_platform_api.research import broad_t1_new_years as new_years
from trading_platform_api.research import broad_t1_paper as p
from trading_platform_api.research import broad_t1_paper_data as d
from trading_platform_api.research import broad_t1_paper_record as r
from trading_platform_api.research import broad_table as bt
from trading_platform_api.research import broad_trades as tr
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
HOUR, DAY, QUARTER = 3_600_000, 86_400_000, 900_000
S = p.NOT_BEFORE
LENGTH = 200
E = S + LENGTH * DAY
BTC = "BTCUSDT"


# ---- the lines and the word ----------------------------------------------------------------


def fake(usdt: str, day: int = 0, **more: Any) -> bh.HandTrade:
    """A trade that ends on that day of the record with this result and no costs."""
    zero, out = D(0), S + day * DAY + 12 * HOUR
    given: dict[str, Any] = {
        "member": "T1", "coin": BTC, "side": 1, "now": out - 2 * HOUR,
        "entry": out - HOUR, "due": out, "out": out, "free": out, "why": "time",
        "is_open": False, "legs": (), "size": D(100), "risk": D(5), "gross": D(usdt),
        "funding": zero, "cost_in": zero, "cost_out": zero, "market": zero, "marks": (),
    }  # fmt: skip
    return bh.HandTrade(**given | more)


def state(
    ten: Iterable[bh.HandTrade], thirty: Iterable[bh.HandTrade], days: int = 90
) -> p.State:
    books = {p.TEN: p.Book(list(ten)), p.THIRTY: p.Book(list(thirty))}
    return p.State(S, S + days * DAY, None, books, books, {})  # type: ignore[arg-type]


def failed(one: p.State) -> set[int]:
    return {line.number for line in p.lines_of(one) if not line.met}


def steady(each: str, days: int = 90, **more: Any) -> list[bh.HandTrade]:
    return [fake(each, n, **more) for n in range(days)]


def test_all_seven_lines_hold() -> None:
    one = state(steady("0.1"), [fake("1" if n % 2 else "0.5", n) for n in range(90)])
    assert failed(one) == set()
    assert p.word_of(True, {}, p.lines_of(one)) == p.BETTER


def test_line_1_needs_more_than_the_same_and_more_than_zero() -> None:
    assert 1 in failed(state(steady("1"), steady("1")))
    assert 1 in failed(state(steady("-1"), steady("0")))
    assert 1 not in failed(state(steady("-1"), steady("0.001")))


def test_line_2_is_the_projects_score_of_every_day() -> None:
    more = [fake("3" if n % 3 else "-4", n) for n in range(80)]
    one = state([], more)
    daily = [D(3 if n % 3 else -4) for n in range(80)] + [D(0)] * 10
    assert p.difference(one) == daily
    found = bt.score(daily)
    assert found is not None
    assert (2 in failed(one)) == (found < p.LEAST_SCORE)
    assert 2 in failed(state(steady("1"), steady("1")))  # it cannot be calculated


@pytest.mark.parametrize(("value", "met"), [("1.5", True), ("1.4999999", False)])
def test_line_2_at_its_edge(
    value: str, met: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(p, "score", lambda days: D(value))
    assert (2 not in failed(state([], steady("1")))) is met


def test_line_3_takes_out_the_month_with_the_largest_sum() -> None:
    # January +31, February -28, March +31: without a best month 3 are left.
    turns = [fake("1" if n < 31 or n >= 59 else "-1", n) for n in range(90)]
    assert 3 not in failed(state([], turns))
    assert p.without_the_best_month(p.difference(state([], turns)), S // DAY) == (
        "2027-01",
        D(3),
    )
    assert 3 in failed(state([], [fake("50", 3), fake("0.0", 40)]))


def test_line_4_takes_the_five_largest_of_each_account() -> None:
    base = [fake("1", n) for n in range(10)]  # 5 are left
    five = [fake("100", n) for n in range(5)]
    assert 4 in failed(state(base, [*five, fake("5", 9)]))
    assert 4 not in failed(state(base, [*five, fake("5.001", 9)]))
    assert 4 in failed(state(base, five[:4]))  # too few trades
    assert 4 in failed(state(base[:4], [*five, fake("50", 9)]))


def test_line_5_asks_twice_the_deeper_fall() -> None:
    # The 10-day account never falls. The other falls 40 and must be 80 ahead.
    def lead(last: str) -> set[int]:
        return failed(state([], [fake("-40", 2), fake(last, 5)]))

    assert 5 not in lead("120")
    assert 5 in lead("119.999")
    # A smaller fall asks for nothing beyond being ahead.
    assert 5 not in failed(state([fake("-40", 2), fake("41", 3)], [fake("1.5", 4)]))
    # And it never makes up for being behind.
    assert 5 in failed(state([fake("-40", 2), fake("50", 3)], [fake("-5", 4)]))


def test_the_fall_counts_from_the_start_in_usdt() -> None:
    assert p.Book([fake("-30", 1), fake("100", 2), fake("-20", 3)]).fall == 30


def test_line_6_compares_after_the_market_amount() -> None:
    ten = [fake("10", market=D(4))]
    assert 6 in failed(state(ten, [fake("16", market=D(10))]))
    assert 6 not in failed(state(ten, [fake("16.1", market=D(10))]))
    assert 6 not in failed(state([fake("0", market=D(9))], [fake("1", market=D(9))]))


def test_the_words_in_their_fixed_order() -> None:
    def lines(*wrong: int) -> list[Any]:
        return [p.Line(n, "", "", n not in wrong) for n in range(1, 8)]

    ten, thirty, both = [p.TEN], [p.THIRTY], [p.TEN, p.THIRTY]
    assert p.word_of(True, [], lines()) == p.BETTER
    assert p.word_of(True, [], lines(1, 2)) == p.SHOWN_NOT
    for n in (2, 3, 4, 5, 6):
        assert p.word_of(True, [], lines(n)) == p.AHEAD
    assert p.word_of(True, thirty, []) == p.SHOWN_NOT
    assert p.word_of(True, both, []) == p.SHOWN_NOT
    assert p.word_of(True, ten, []) == p.JUDGED_NOT
    for stops in ([], ten, thirty, both):
        assert p.word_of(False, stops, lines()) == p.JUDGED_NOT


def test_the_parts_of_the_lead_add_up_and_ties_keep_an_order() -> None:
    def at(day: int, usdt: str, coin: str = BTC) -> bh.HandTrade:
        return fake(usdt, day, coin=coin)

    ten = [at(1, "5"), at(2, "7"), at(3, "-2"), at(9, "1")]
    thirty = [at(1, "9"), at(3, "-6"), at(4, "8"), at(4, "8", "ETHUSDT"), at(9, "2")]
    one = state(ten, thirty)
    ranked = p.improvements(one)
    assert [value for _, value in ranked] == [8, 8, 4, 1, -4, -7]
    assert [key[0] for key, _ in ranked[:2]] == [BTC, "ETHUSDT"]
    assert sum(value for _, value in ranked) == 21 - 11
    both, only_30, only_10 = p.split(
        one.books[p.THIRTY].replay, one.books[p.TEN].replay
    )
    assert (both, only_30, only_10) == (1, 16, -7)


def test_who_reached_day_10() -> None:
    entry = S + 4 * HOUR + QUARTER

    def one(after: int, why: str, coin: str) -> bh.HandTrade:
        return fake("1", now=entry - QUARTER, entry=entry, out=entry + after, why=why,
                    coin=coin)  # fmt: skip

    ten_days = 240 * HOUR
    ten = [one(ten_days, "time", BTC), one(HOUR, "stop", "ETHUSDT")]
    thirty = [
        one(ten_days, "own exit", BTC),  # no longer open at that moment
        one(HOUR, "stop", "ETHUSDT"),
        one(ten_days + QUARTER, "stop", "SOLUSDT"),
        one(ten_days, "own exit", "XRPUSDT"),
    ]
    found = p.day_10(state(ten, thirty))
    assert [x["coin"] for x in found] == [BTC, "SOLUSDT"]
    assert found[1][p.TEN] == "not taken"
    assert found[0][p.THIRTY] == {"usdt": "1.000", "exit": "own exit"}


# ---- both accounts on made-up prices --------------------------------------------------------


@pytest.fixture(scope="module")
def market_rows() -> Mapping[str, p.Rows]:
    exchange = r.Exchange(S - p.WARM_UP, 150 + LENGTH)
    return {
        coin: p.Rows(
            [list(row) for _, row in sorted(exchange.quarters[coin].items())],
            [list(row) for _, row in sorted(exchange.hours[coin].items())],
            [(at, D(row[1])) for at, row in sorted(exchange.funding[coin].items())],
        )
        for coin in p.COINS
    }


def at(rows: Mapping[str, p.Rows], end: int, **more: Any) -> p.State:
    given = {"start": S, "last": E, "end": end, "synthetic": True} | more
    return p.state_of(rows, r.SYNTHETIC_MINIMUMS, **given)


@pytest.fixture(scope="module")
def whole(market_rows: Mapping[str, p.Rows]) -> p.State:
    return at(market_rows, E)


class Again(second.Plain):
    """The plain program of the hand view's own test, with this text's last entry."""

    def one(self, member: bh.Member, now: int, e: bl.Enter) -> dict[str, Any] | str:
        entry = now + QUARTER
        if self.inside(now) and self.inside(entry) and entry + 30 * DAY >= self.end:
            return bh.TOO_LATE
        return super().one(member, now, e)


@pytest.mark.parametrize("key", [p.TEN, p.THIRTY])
def test_a_second_program_gives_the_same_trades_and_days(
    key: str, whole: p.State, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(second, "MINIMUMS", r.SYNTHETIC_MINIMUMS)
    assert not whole.stops
    member = whole.accounts.members[key]
    trades, why = Again(whole.accounts.market).group([member])
    book = whole.books[key]
    assert [
        (t.coin, t.side, t.now, t.entry, t.out, t.free, t.why) for t in book.trades
    ] == [(*t["key"][1:], t["entry"], t["out"], t["free"], t["why"]) for t in trades]
    days: dict[int, Decimal] = defaultdict(Decimal)
    for other in trades:
        for when, value in other["days"].items():
            days[when] += value
    for when in days.keys() | book.days.keys():
        assert book.days.get(when, D(0)) == pytest.approx(days[when], abs=D("1e-9"))
    assert {t["why"] for t in trades} == {"stop", "own exit", "time"}
    assert len(trades) > 50 and bh.TOO_LATE in why.values()


def test_both_accounts_differ_in_the_limit_alone(whole: p.State) -> None:
    ten, thirty = (whole.accounts.members[key] for key in (p.TEN, p.THIRTY))
    assert (ten.column.hours, thirty.column.hours) == (240, 720)
    assert replace(thirty, name=ten.name, column=ten.column) == ten
    assert replace(thirty.column, hours=240) == ten.column


def test_the_last_entry_is_30_days_before_the_end_in_both(
    market_rows: Mapping[str, p.Rows], whole: p.State
) -> None:
    signal = whole.accounts.found[p.TEN].trades[20]
    for last, taken in ((signal.entry + 720 * HOUR + 1, True),
                        (signal.entry + 720 * HOUR, False)):  # fmt: skip
        accounts = at(market_rows, signal.entry + DAY - signal.entry % DAY, last=last)
        for key in (p.TEN, p.THIRTY):
            found = accounts.accounts.found[key]
            assert any(t.now == signal.now for t in found.trades) <= taken
            said = {o.what for o in found.outcomes if o.now == signal.now}
            assert (bh.TOO_LATE in said) is not taken


@pytest.mark.parametrize("days", [35, 77, 120])
def test_a_day_later_nothing_that_was_decided_is_another(
    days: int, market_rows: Mapping[str, p.Rows], whole: p.State
) -> None:
    """The record as it stood on a day, against the same days seen from the end."""
    end = S + days * DAY
    then = at(market_rows, end)
    for key in (p.TEN, p.THIRTY):
        for day in range(S // DAY, end // DAY):
            one, other = (x.books[key].days.get(day, D(0)) for x in (then, whole))
            assert one == pytest.approx(other, abs=D("1e-20"))
        ended = [replace(t, market=D(0)) for t in then.books[key].trades
                 if not t.is_open]  # fmt: skip
        assert ended == [
            replace(t, market=D(0)) for t in whole.books[key].trades if t.out < end
        ]
        kept = [(t.coin, t.now) for t in then.books[key].trades]
        assert kept == [
            (t.coin, t.now) for t in whole.books[key].trades if t.entry < end
        ]
    assert sum(then.open_trades.values()) > 0


def test_a_coin_taken_off_the_exchange_ends_at_its_last_close(
    market_rows: Mapping[str, p.Rows], whole: p.State
) -> None:
    trade = next(
        t for t in whole.books[p.THIRTY].trades if t.out - t.entry > 12 * DAY
        and t.entry > S + 20 * DAY
    )  # fmt: skip
    coin, gone = trade.coin, trade.entry + 2 * DAY + 5 * HOUR
    one = market_rows[coin]
    rows = dict(market_rows) | {
        coin: p.Rows(
            [x for x in one.quarters if int(x[0]) < gone],
            [x for x in one.hours if int(x[0]) < gone],
            [x for x in one.funding if x[0] < gone],
        )
    }
    found = at(rows, E, gone={coin: gone})
    for key in (p.TEN, p.THIRTY):
        (mine,) = [t for t in found.books[key].trades
                   if (t.coin, t.now) == (coin, trade.now)]  # fmt: skip
        assert (mine.why, mine.out, mine.free) == (p.GONE, gone, gone)
        last = D(rows[coin].quarters[-1][4])
        assert mine.legs[0].price_out == last and not mine.is_open
        gross = mine.side * mine.legs[0].quantity * (last - mine.legs[0].price_in)
        assert mine.gross == pytest.approx(gross, abs=D("1e-9"))
        assert mine.cost_out > 0
        assert not [t for t in found.books[key].trades
                    if t.coin == coin and t.entry >= gone]  # fmt: skip
    # Without the entry in the record the same trade stays open and holds its place.
    unknown = at(rows, E)
    (mine,) = [t for t in unknown.books[p.THIRTY].trades
               if (t.coin, t.now) == (coin, trade.now)]  # fmt: skip
    assert mine.is_open


def test_a_missing_hour_leaves_its_4h_candle_out(
    market_rows: Mapping[str, p.Rows], whole: p.State
) -> None:
    signal = next(t for t in whole.books[p.TEN].trades if t.entry > S + 30 * DAY)
    one = market_rows[signal.coin]
    lost = signal.now - 2 * HOUR
    rows = dict(market_rows) | {
        signal.coin: replace(one, hours=[x for x in one.hours if int(x[0]) != lost])
    }
    found = at(rows, signal.now + 20 * DAY - signal.now % DAY)
    said = {(o.enter.coin, o.now) for o in found.accounts.found[p.TEN].outcomes}
    assert (signal.coin, signal.now) not in said


def test_a_missing_entry_candle_gives_no_trade(
    market_rows: Mapping[str, p.Rows], whole: p.State
) -> None:
    signal = next(t for t in whole.books[p.TEN].trades if t.entry > S + 30 * DAY)
    one = market_rows[signal.coin]
    rows = dict(market_rows) | {
        signal.coin: replace(
            one, quarters=[x for x in one.quarters if int(x[0]) != signal.entry]
        )
    }
    found = at(rows, signal.entry - signal.entry % DAY + DAY)
    for key in (p.TEN, p.THIRTY):
        said = [o.what for o in found.accounts.found[key].outcomes
                if (o.enter.coin, o.now) == (signal.coin, signal.now)]  # fmt: skip
        assert said in ([bh.NO_CANDLE], [bh.OPEN_ALREADY])
    refused = p._account(found, p.TEN)["signals_without_a_trade"]
    assert refused[bh.NO_CANDLE] >= 1


def test_the_end_falls_on_the_same_day_two_years_later() -> None:
    assert bf.stamp(p.end_of(bf.ms("2027-01-01"))) == "2029-01-01 00:00"
    assert bf.stamp(p.end_of(bf.ms("2028-02-29"))) == "2030-02-28 00:00"


# ---- the stops on the same day --------------------------------------------------------------


@pytest.mark.parametrize(
    ("ten", "thirty", "stops"),
    [
        ({3: "-250"}, {}, {p.TEN}),  # exactly 75%
        ({3: "-249.999"}, {}, set()),
        ({3: "-250"}, {3: "-300"}, {p.TEN, p.THIRTY}),
        ({4: "-250"}, {3: "-300"}, {p.THIRTY}),
        ({3: "-250"}, {4: "-300"}, {p.TEN}),
        ({1: "1000", 3: "-499.99"}, {1: "1000", 3: "-500"}, {p.THIRTY}),
    ],
)
def test_the_first_stop_day_decides(
    ten: dict[int, str],
    thirty: dict[int, str],
    stops: set[str],
    market_rows: Mapping[str, p.Rows],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made = {
        p.TEN: [fake(v, n) for n, v in ten.items()],
        p.THIRTY: [fake(v, n) for n, v in thirty.items()],
    }

    def held(accounts: p.Accounts) -> dict[str, p.Book]:
        end = accounts.market.limits.end
        return {k: p.Book([t for t in v if t.out < end]) for k, v in made.items()}

    monkeypatch.setattr(p, "_held", held)
    monkeypatch.setattr(p, "_closed", lambda *given: (held(given[2]), False))
    found = at(market_rows, S + 6 * DAY)
    assert set(found.stops) == stops
    if stops:
        day = min(n for one in (ten, thirty) for n, v in one.items() if D(v) <= -250)
        assert set(found.stops.values()) == {S + (day + 1) * DAY} == {found.end}


# ---- the stored rows --------------------------------------------------------------------------


@pytest.fixture
def exchange() -> r.Exchange:
    return r.Exchange(S - 2 * DAY, 8)


FIRST = S - 2 * DAY


def ask(store: d.Store, folder: Path, now: int, until: int, fetch: Any) -> d.Run:
    run = d.Run(now)
    d.ask(store, run, d.open_gaps(store, FIRST, until), fetch)
    d.save(folder, store, run, "S")
    return run


def test_a_run_asks_only_for_what_it_does_not_hold(
    exchange: r.Exchange, tmp_path: Path
) -> None:
    store = d.Store()
    ask(store, tmp_path, S + HOUR, S, exchange)
    assert d.complete_to(store, FIRST, FIRST, S) == S
    exchange.asked.clear()
    ask(store, tmp_path, S + 2 * DAY, S + DAY, exchange)
    assert {(a, b) for _, _, a, b in exchange.asked} == {(S, S + DAY)}
    exchange.asked.clear()
    ask(store, tmp_path, S + 3 * DAY, S + DAY, exchange)
    assert exchange.asked == []
    again = d.read(tmp_path, "S")
    assert (again.rows, again.asked) == (store.rows, store.asked)
    assert (again.count, again.last_sha256) == (3, store.last_sha256)


def test_a_failed_fetch_is_a_delay_and_never_a_gap(
    exchange: r.Exchange, tmp_path: Path
) -> None:
    def broken(**given: Any) -> Mapping[str, str]:
        if given["symbol"] == "ETHUSDT" and given["interval"] == "1h":
            raise OSError("no network")
        return exchange(**given)

    store = d.Store()
    for k in range(4):
        run = ask(store, tmp_path, S + k * DAY + HOUR, S, broken)
        assert run.failed == {"ETHUSDT": "OSError"}
    # Neither the rows nor the empty answers of that coin count, and nothing passes.
    assert not store.rows["ETHUSDT", "15m"] and not store.asked["ETHUSDT", "15m"]
    assert d.complete_to(store, FIRST, FIRST, S) == FIRST
    ask(store, tmp_path, S + 4 * DAY, S, exchange)
    assert d.complete_to(store, FIRST, FIRST, S) == S


@pytest.mark.parametrize(
    ("hours", "passed"), [((0, 24), True), ((0, 23.99), False), ((0, 5, 24), True)]
)
def test_a_gap_passes_after_two_fetches_24_hours_apart(
    hours: tuple[float, ...], passed: bool, exchange: r.Exchange, tmp_path: Path
) -> None:
    lost = S - 10 * HOUR
    del exchange.quarters[BTC][lost]
    store = d.Store()
    for hour in hours:
        ask(store, tmp_path, S + HOUR + int(hour * HOUR), S, exchange)
    assert d.missing(store, (BTC, "15m"), FIRST, S) == [lost]
    assert d.provisional(store, (BTC, "15m"), lost) is passed
    assert (d.complete_to(store, FIRST, FIRST, S) == S) is passed
    (gap,) = d.gaps_shown(store, FIRST, S)
    assert gap["state"] == ("provisional" if passed else "open") and gap["rows"] == 1


def test_a_filled_gap_and_an_unbroken_run_hold_the_same(
    exchange: r.Exchange, tmp_path: Path
) -> None:
    kept = exchange.quarters[BTC].pop(S - 10 * HOUR)
    store = d.Store()
    ask(store, tmp_path / "a", S + HOUR, S, exchange)
    exchange.quarters[BTC][S - 10 * HOUR] = kept
    ask(store, tmp_path / "a", S + 9 * HOUR, S, exchange)
    other = d.Store()
    ask(other, tmp_path / "b", S + HOUR, S, exchange)
    assert store.all_rows() == other.all_rows()


def test_the_row_stored_first_stands(exchange: r.Exchange, tmp_path: Path) -> None:
    store = d.Store()
    ask(store, tmp_path, S + HOUR, S, exchange)
    before = dict(store.rows[BTC, "1h"])
    moment = S - 8 * HOUR
    exchange.hours[BTC][moment] = (str(moment), "1", "9", "1", "5", "7")
    run = d.Run(S + DAY)
    d.ask(store, run, {(BTC, "1h"): [moment]}, exchange)
    d.save(tmp_path, store, run, "S")
    assert store.rows[BTC, "1h"] == before
    (said,) = d.read(tmp_path, "S").changed
    assert (said["coin"], said["time"]) == (BTC, bf.stamp(moment))
    assert (said["stored"], said["now"]) == (before[moment], f"{moment},1,9,1,5,7")
    # The same number written otherwise is no change.
    run = d.Run(S + 2 * DAY)
    at_ = S - 9 * HOUR
    exchange.hours[BTC][at_] = tuple([str(at_), *(f"{x}.0" for x in
                                      exchange.hours[BTC][at_][1:])])  # fmt: skip
    d.ask(store, run, {(BTC, "1h"): [at_]}, exchange)
    assert run.changed == []


@pytest.mark.parametrize(
    "row",
    [
        "{at},10,9,8,9,1,{close}",  # the high is below the open
        "{at},10,11,0,9,1,{close}",
        "{at},10,11,8,9,-1,{close}",
        "{off},10,11,8,9,1,{close}",
        "{at},10,11,8,nan,1,{close}",
        "{late},10,11,8,9,1,{close}",
    ],
)
def test_a_row_that_is_wrong_refuses_the_fetch(row: str) -> None:
    text = row.format(at=S, off=S + 60_000, late=S + DAY, close=S + HOUR - 1)
    with pytest.raises(Exception, match=BTC):
        list(d._checked(BTC, "1h", [text.split(",")], S, S + DAY))


def test_a_candle_that_the_exchange_closed_early_counts() -> None:
    row = f"{S},10,11,8,9,1,{S + HOUR // 2}".split(",")
    assert list(d._checked(BTC, "1h", [row], S, S + HOUR)) == [f"{S},10,11,8,9,1"]


@pytest.mark.parametrize("times", [[S + 60_000], [S + HOUR, S], [S, S], [S + DAY]])
def test_a_payment_off_the_hour_out_of_order_or_outside_is_refused(
    times: list[int],
) -> None:
    with pytest.raises(Exception, match="funding"):
        list(d._checked(BTC, d.FUNDING, [[str(t), "0.1"] for t in times], S, S + DAY))


def test_the_files_of_the_runs_cannot_be_changed_unseen(
    exchange: r.Exchange, tmp_path: Path
) -> None:
    store = d.Store()
    for k in range(3):
        ask(store, tmp_path, S + k * HOUR, S - DAY + k * HOUR, exchange)
    runs = tmp_path / d.RUNS
    whole = {path.name: path.read_bytes() for path in runs.iterdir()}
    with pytest.raises(ReadOnlyError, match="BROKEN_RUNS"):
        d.read(tmp_path, "another start record")
    content = json.loads(gzip.decompress(whole["000001.json.gz"]))
    content["rows"] = {}
    changed = gzip.compress(json.dumps(content).encode())
    for name, raw in (("000001.json.gz", changed), ("000001.json.gz", b"half")):
        (runs / name).write_bytes(raw)
        with pytest.raises(ReadOnlyError, match="BROKEN_RUNS"):
            d.read(tmp_path, "S")
    (runs / "000001.json.gz").unlink()
    with pytest.raises(ReadOnlyError, match="BROKEN_RUNS"):
        d.read(tmp_path, "S")


# ---- are the data good enough? ----------------------------------------------------------------


def held(coin: str, first: int, last: int) -> bh.HandTrade:
    """A trade from step ``first`` of the first day up to, not including, ``last``."""
    return fake("1", coin=coin, entry=S + first * QUARTER, out=S + last * QUARTER)


def with_rows(lost: Mapping[str, Iterable[int]], days: int = 3) -> d.Store:
    store = d.Store()
    for coin in p.COINS:
        without = {S + n * QUARTER for n in lost.get(coin, ())}
        store.rows[coin, "15m"] = {
            at: "" for at in range(S, S + days * DAY, QUARTER) if at not in without
        }
    return store


def test_which_steps_count() -> None:
    store = with_rows({BTC: [9, 10, 11, 20, 21, 97], "ETHUSDT": [10, 11, 12]})
    end = S + DAY

    def steps(*trades: bh.HandTrade) -> list[int]:
        found = d.missing_steps(store, trades, S, end)
        return [(at - S) // QUARTER for at, _ in found]

    assert steps(held(BTC, 10, 21)) == [10, 11, 20]  # from the entry, before the exit
    assert steps(held(BTC, 9, 12), held("ETHUSDT", 9, 13)) == [9, 10, 11, 12]
    assert steps(held(BTC, 9, 12), held(BTC, 9, 12)) == [9, 10, 11]  # both accounts
    assert steps(held("SOLUSDT", 0, 90)) == []  # no gap in the coin that is held
    assert steps(held(BTC, 90, 200)) == []  # step 97 is after the deciding day
    found = d.missing_steps(store, [held(BTC, 9, 12), held("ETHUSDT", 9, 13)], S, end)
    assert found[1] == (S + 10 * QUARTER, [BTC, "ETHUSDT"])
    store.gone[BTC] = S + 20 * QUARTER
    assert steps(held(BTC, 10, 30)) == [10, 11]  # after its end nothing is missing


class Archive:
    """SYNTHETIC month files with their checksums. A month that has none is not
    published."""

    def __init__(self, times: Mapping[tuple[str, str], Iterable[int]]) -> None:
        self.times, self.asked = dict(times), []  # type: ignore[var-annotated]
        self.down = False

    def __call__(self, address: str) -> bytes | None:
        self.asked.append(address)
        if self.down:
            raise r.payments.CrowdedError("NETWORK_UNAVAILABLE")
        name = address.rsplit("/", 1)[1].removesuffix(".CHECKSUM")
        coin, _, month = name.removesuffix(".zip").split("-", 2)
        assert address.startswith(f"{r.payments.FOLDER}/{coin}/{name}")
        if (coin, month) not in self.times:
            return None
        times = self.times[coin, month]
        rows = "calc_time,interval,rate\n" + "".join(f"{t},8,0.1\n" for t in times)
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w") as packed:
            packed.writestr(zipfile.ZipInfo("x.csv"), rows)
        if address.endswith(".CHECKSUM"):
            digest = hashlib.sha256(raw.getvalue()).hexdigest()
            return f"{digest}  {name}\n".encode()
        return raw.getvalue()


def even(days: int = 3) -> d.Store:
    """Everything that is due, received on the day itself."""
    store = with_rows({}, days)
    for coin in p.COINS:
        end = S + days * DAY
        store.rows[coin, "1h"] = {at: "" for at in range(S, end, HOUR)}
        store.rows[coin, d.FUNDING] = {at: "" for at in range(S, end, 8 * HOUR)}
    store.received = {k: dict.fromkeys(rows, S) for k, rows in store.rows.items()}
    return store


CHECK = S + 32 * DAY


def said(store: d.Store, days: int = 3) -> list[str]:
    then, end = d.rows_as_of(store, S, S + days * DAY, CHECK), S + days * DAY
    return d.unanswered(then) + r.payments.unresolved(then.store, S, end, CHECK)


def told(store: d.Store, when: int, **months: Iterable[int]) -> None:
    """The archive's answers for BTC: ``m2027_01=times``."""
    store.archive += [
        {"coin": BTC, "month": name[1:].replace("_", "-"), "times": list(times),
         "at_ms": when}
        for name, times in months.items()
    ]  # fmt: skip


def test_no_payment_is_told_from_a_missing_one_by_the_archive() -> None:
    store = even()
    assert said(store) == []
    paid, lost = store.rows[BTC, d.FUNDING], S + 32 * HOUR
    del paid[lost], store.received[BTC, d.FUNDING][lost]
    assert r.payments.months_needed(store, BTC, S, S + 3 * DAY) == ["2027-01"]
    told(store, CHECK, m2027_01=paid)
    never = [
        f"{BTC} funding from 2027-01-02 08:00: 1 rows missing, and no answer of the"
        " checking day that they are not there"
    ]
    assert said(store) == never
    for other_date in (CHECK - 1, CHECK + DAY):
        store.asked[BTC, d.FUNDING].append((other_date, lost, lost + HOUR))
        assert said(store) == never
    store.asked[BTC, d.FUNDING].append((CHECK, lost, lost + HOUR))
    assert said(store) == []
    # The archive has it: it is a missing payment, and never one of zero.
    store.archive = []
    told(store, CHECK, m2027_01=sorted([*paid, lost]))
    assert said(store) == [
        f"{BTC} funding: 1 payment times differ from the archive, the first"
        " 2027-01-02 08:00"
    ]
    # Only the archive's answer of the checking day counts.
    for when in (CHECK - 1, CHECK + DAY):
        store.archive = []
        told(store, when, m2027_01=paid)
        assert said(store) == [
            f"{BTC} funding: no answer of the archive on the checking day for 2027-01"
        ]


def test_payments_in_between_count_only_as_the_archive_has_them() -> None:
    store = even()
    paid = store.rows[BTC, d.FUNDING]
    paid[S + 4 * HOUR] = ""
    store.received[BTC, d.FUNDING][S + 4 * HOUR] = S
    told(store, CHECK, m2027_01=[at for at in sorted(paid) if at % (8 * HOUR) == 0])
    assert "1 payment times differ" in said(store)[0]
    told(store, CHECK + 1, m2027_01=sorted(paid))  # the last answer of the date
    assert said(store) == []
    # All months are needed then, also those without anything unusual.
    assert r.payments.months_needed(store, BTC, S - DAY, S + 3 * DAY) == [
        "2026-12", "2027-01",
    ]  # fmt: skip


def test_a_payment_a_moment_before_the_month(tmp_path: Path) -> None:
    """00:00 of the first can stand in the old month's file: both are asked for."""
    store = even(33)
    new = S + 31 * DAY  # 1 February
    paid = store.rows[BTC, d.FUNDING]
    del paid[new], store.received[BTC, d.FUNDING][new]
    store.asked[BTC, d.FUNDING].append((CHECK, new, new + HOUR))
    january = [at for at in sorted(paid) if at < new]
    february = [at for at in sorted(paid) if at >= new]
    assert r.payments.months_needed(store, BTC, S, S + 33 * DAY) == [
        "2027-01", "2027-02",
    ]  # fmt: skip
    told(store, CHECK, m2027_01=january, m2027_02=february)
    assert said(store, 33) == []
    run = d.Run(CHECK)
    files = Archive(
        {(BTC, "2027-01"): [*january, new - 40], (BTC, "2027-02"): february}
    )
    r.payments.ask(run, [(BTC, "2027-01"), (BTC, "2027-02")], files)
    assert run.archive[0]["times"][-1] == new and not run.failed
    store.archive = [{**one, "at_ms": CHECK} for one in run.archive]
    assert "the first 2027-02-01 00:00" in said(store, 33)[0]
    # With 00:00 there and another one missing, only February is asked for: the one of
    # 00:00 is then not held against it.
    paid[new], store.received[BTC, d.FUNDING][new] = "", S
    lost = new + 16 * HOUR
    del paid[lost], store.received[BTC, d.FUNDING][lost]
    store.asked[BTC, d.FUNDING].append((CHECK, lost, lost + HOUR))
    store.archive = []
    told(store, CHECK, m2027_02=[at for at in sorted(paid) if at > new])
    assert said(store, 33) == []
    # A payment that stands in both files is told, not hidden.
    paid[new + 4 * HOUR], store.received[BTC, d.FUNDING][new + 4 * HOUR] = "", S
    february = [at for at in sorted(paid) if at >= new]
    told(store, CHECK, m2027_01=january, m2027_02=february)
    assert said(store, 33) == []
    told(store, CHECK, m2027_01=[*january, new])
    assert "the first 2027-02-01 00:00" in said(store, 33)[0]


def test_a_file_that_is_not_right_is_no_answer() -> None:
    run, times = d.Run(S), [S, S + 8 * HOUR]
    files = Archive({(BTC, "2027-01"): times[::-1], (BTC, "2026-12"): times})
    months = [(BTC, "2027-01"), (BTC, "2026-12"), (BTC, "2027-03")]
    r.payments.ask(run, months, files)
    assert not run.archive and len(run.failed) == 3
    files.down, files.asked = True, []
    r.payments.ask(d.Run(S), months, files)
    assert len(files.asked) == 1  # it does not knock again at every file


def test_no_folder_of_this_computer_is_shown(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither in the line nor in any file of the record."""
    place = "C:/Users/some-name/Temp"
    whole = copy.copy(two_months)
    whole.funding = dict(two_months.funding) | {
        BTC: {at: x for at, x in two_months.funding[BTC].items() if at != PAID}
    }
    story = Story(tmp_path, whole, monkeypatch, None, None)

    def broken(*_: Any, **given: Any) -> Any:
        if given and given["symbol"] != "ADAUSDT":
            return story.fetch(**given)
        raise PermissionError(13, "Access is denied", place)

    now = S + 32 * DAY + 2 * HOUR
    status = r.day(tmp_path, story.plan, now, broken, files=broken)
    assert status["fetch_failed"] == ["ADAUSDT"]
    assert status["archive_refused"] == {
        "BTCUSDT archive 2027-01": "the archive could not be asked (PermissionError)"
    }
    written = [gzip.decompress(x.read_bytes()) for x in (tmp_path / d.RUNS).iterdir()]
    written += [(tmp_path / r.STATUS).read_bytes(), r.line_of(status).encode()]
    assert len(written) >= 4 and not any(b"some-name" in one for one in written)


@pytest.mark.parametrize(
    ("answers", "arrives", "verified"),
    [
        ([], None, False),
        ([CHECK - 1], None, False),
        ([CHECK], None, True),
        ([CHECK + DAY - 1], None, True),
        ([CHECK + DAY], None, False),
        ([CHECK + 3 * DAY], CHECK + 5 * DAY, False),
        ([CHECK], CHECK + 2 * DAY, True),
        ([CHECK], CHECK + DAY, True),  # at 00:00 of the next date: not used
        ([CHECK], CHECK + DAY - 1, True),  # at 23:59 of the date: used
        ([], CHECK + DAY, False),
        ([], CHECK + DAY - 1, True),
    ],
)
def test_what_was_known_on_the_date_of_a_check(
    answers: list[int], arrives: int | None, verified: bool
) -> None:
    store, lost = even(), S + 5 * QUARTER
    if arrives is None:
        del store.rows[BTC, "15m"][lost]
    store.received[BTC, "15m"].pop(lost)
    if arrives is not None:
        store.received[BTC, "15m"][lost] = arrives
    store.asked[BTC, "15m"] = [(at, lost, lost + QUARTER) for at in answers]
    then = d.rows_as_of(store, S, S + 3 * DAY, CHECK)
    assert then.unanswered == ([] if verified else [((BTC, "15m"), lost)])
    assert (lost in then.store.rows[BTC, "15m"]) == (arrives == CHECK + DAY - 1)
    assert then.same == (arrives is None or arrives < CHECK + DAY)
    # A gap after the days that are looked at asks for nothing.
    assert d.rows_as_of(store, S, S + HOUR, CHECK) == d.AsOf(then.store, [], True)


# ---- the question of every date ------------------------------------------------------------------


STOP_DAY = 9  # 10 January 2027; its check is on 9 February
LOST = S + 2 * DAY + 5 * HOUR


@pytest.fixture(scope="module")
def two_months() -> r.Exchange:
    return r.Exchange(S - DAY, 71)


class Story:
    """The daily run with made-up stops: ``without`` and ``with_`` give the first stop
    day, by whether the candle at ``LOST`` is among the rows."""

    def __init__(
        self,
        folder: Path,
        whole: r.Exchange,
        monkeypatch: pytest.MonkeyPatch,
        without: int | None,
        with_: int | None,
        days: int = 60,
    ) -> None:
        monkeypatch.setattr(r, "WARM_UP", DAY)
        monkeypatch.setattr(r, "state_at", self.state)
        self.days = {False: without, True: with_}
        self.plan = r.Plan(S, S + days * DAY, r.SYNTHETIC_MINIMUMS, "S", "c")
        self.folder, self.whole, self.lost, self.down = folder, whole, True, False
        self.also: set[tuple[str, int]] = set()  # further candles that are missing
        self.files = Archive({})
        self.no_list: set[str] = set()  # coins whose list of payments cannot be asked
        self.mover: tuple[d.Place, int] = ((BTC, "15m"), LOST)

    def state(self, plan: r.Plan, store: d.Store, end: int) -> p.State:
        day = self.days[self.mover[1] in store.rows[self.mover[0]]]
        books = {key: p.Book([]) for key in p.HOURS}
        stop = None if day is None else S + (day + 1) * DAY
        if stop is None or stop > end:
            return p.State(S, end, None, books, books, {})  # type: ignore[arg-type]
        return p.State(S, stop, None, books, books, {p.THIRTY: stop})  # type: ignore[arg-type]

    def fetch(self, **given: Any) -> Mapping[str, str]:
        if self.down:
            raise OSError("no network")
        if given["interval"] == d.LIST_BY and given["symbol"] in self.no_list:
            raise OSError("no network")
        gone = self.also | ({(BTC, LOST)} if self.lost else set())
        kept = {(c, at): self.whole.quarters[c].pop(at) for c, at in gone}
        try:
            return self.whole(**given)
        finally:
            for (coin, at), row in kept.items():
                self.whole.quarters[coin][at] = row

    def run(self, *days: int, hour: float = 2.2) -> str:
        said = ""
        for day in days:
            now = S + day * DAY + int(hour * HOUR)
            status = r.day(self.folder, self.plan, now, self.fetch, files=self.files)
            self.payments, said = status["payments_not_verified"], status["status"]
        return said

    @property
    def decided(self) -> tuple[int, str] | None:
        found = r.decision(d.read(self.folder, "S"))
        return found and ((found.limit - S) // DAY - 1, found.how)

    @property
    def unanswered(self) -> int:
        store = d.read(self.folder, "S")
        found = r.decision(store)
        assert found is not None
        return len(d.rows_as_of(store, S - DAY, found.limit, found.date).unanswered)


T = STOP_DAY + 30  # 9 February


def test_a_stop_is_confirmed_by_the_first_run_after_its_date(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    story = Story(tmp_path, two_months, monkeypatch, STOP_DAY, None)
    assert story.run(10, 11) == "BEHIND" or story.run(12) == "STOPPED_PROVISIONAL"
    assert story.run(20, T - 1) == "STOPPED_PROVISIONAL"
    assert story.run(T) == "STOPPED_PROVISIONAL" and story.decided is None
    assert story.run(T + 1) == "DECIDED"
    assert (story.decided, story.unanswered) == ((STOP_DAY, r.STOP), 0)
    # Nothing later changes it: the candle appears on 20 February.
    story.lost = False
    before = sorted((tmp_path / d.RUNS).iterdir())
    assert story.run(T + 11) == "DECIDED"
    assert sorted((tmp_path / d.RUNS).iterdir()) == before


def test_a_candle_that_moves_the_stop_behind_its_own_date(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reviewer's example: 10 January becomes 5 January on 9 February."""
    story = Story(tmp_path, two_months, monkeypatch, STOP_DAY, 4)
    story.run(10, 12, T - 1)
    story.lost = False
    assert story.run(T) == "STOPPED_PROVISIONAL"
    assert story.run(T + 1) == "DECIDED"
    assert story.decided == (STOP_DAY, r.EARLIER)


def test_a_candle_that_moves_the_stop_while_its_own_date_is_still_to_come(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    story = Story(tmp_path, two_months, monkeypatch, STOP_DAY, 4)
    story.run(10, 12)
    story.lost = False
    story.run(20)
    assert story.run(34) == "STOPPED_PROVISIONAL"
    assert story.run(35) == "DECIDED"
    assert (story.decided, story.unanswered) == ((4, r.STOP), 0)


@pytest.mark.parametrize("answered", [True, False])
def test_a_stop_that_is_first_seen_on_its_checking_day(
    answered: bool,
    tmp_path: Path,
    two_months: r.Exchange,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A candle of 4 February shows a stop on 5 January, and another is still missing."""
    story = Story(tmp_path, two_months, monkeypatch, None, 4)
    story.also = {("ETHUSDT", LOST + DAY)}
    story.run(10, 12)
    assert story.run(33) == "RECORDING"  # with a "not there" of 3 February
    story.lost, rest = False, story.fetch

    def broken(**given: Any) -> Mapping[str, str]:
        if given["symbol"] == "ETHUSDT":
            raise OSError("no answer")
        return rest(**given)

    if not answered:
        monkeypatch.setattr(story, "fetch", broken)
    now = S + 34 * DAY + 2 * HOUR
    status = r.day(tmp_path, story.plan, now, story.fetch)
    assert status["checking_days"] == ["2027-02-04", "2027-03-31"]
    monkeypatch.setattr(story, "fetch", rest)
    assert story.run(35) == "DECIDED"
    assert (story.decided, story.unanswered) == ((4, r.STOP), 0 if answered else 1)


@pytest.mark.parametrize("on_its_day", ["not there", "filled", "nothing"])
def test_a_candle_that_moves_the_stop_later(
    on_its_day: str,
    tmp_path: Path,
    two_months: r.Exchange,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On 9 February the stop of 10 January goes; that of 15 January is due on the 14th,
    and an answer of the 9th is no use for it."""
    story = Story(tmp_path, two_months, monkeypatch, STOP_DAY, 14)
    story.also = {("ETHUSDT", LOST + DAY)}
    story.run(10, 12)
    story.lost = False
    now = S + T * DAY + 2 * HOUR
    status = r.day(tmp_path, story.plan, now, story.fetch)
    assert status["safety_stop"]["day"] == "2027-01-15"
    assert status["checking_days"] == ["2027-02-14", "2027-03-31"]
    assert story.run(T + 1) == "STOPPED_PROVISIONAL" and story.decided is None
    if on_its_day == "filled":
        story.also = set()
    if on_its_day != "nothing":
        story.run(44)
    assert story.run(45) == "DECIDED"
    assert story.decided == (14, r.STOP)
    assert story.unanswered == (1 if on_its_day == "nothing" else 0)


def test_a_candle_that_takes_the_stop_away(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    story = Story(tmp_path, two_months, monkeypatch, STOP_DAY, None)
    assert story.run(10, 12, 25) == "STOPPED_PROVISIONAL"
    story.lost = False
    assert story.run(T) == "RECORDING"
    assert story.run(T + 1, 50, 60) in ("RECORDING", "ENDED") and story.decided is None
    assert story.run(89) == "ENDED"  # the last day before E is day 59
    assert story.run(90) == "DECIDED"
    assert (story.decided, story.unanswered) == ((59, r.LAST_DAY), 0)


@pytest.mark.parametrize("on_the_date", ["answered", "off", "failed"])
@pytest.mark.parametrize("filled", [None, 2, 5])
def test_a_gap_needs_its_answer_on_the_checking_day(
    on_the_date: str,
    filled: int | None,
    tmp_path: Path,
    two_months: r.Exchange,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Neither the candle nor a "not there" of a later date changes the answer, and
    nobody waits for them."""
    story = Story(tmp_path, two_months, monkeypatch, STOP_DAY, None)
    story.run(10, 12, T - 1)
    story.down = on_the_date == "failed"
    if on_the_date != "off":
        story.run(T)
    story.down = False
    if filled == 2:
        story.lost = False
    assert story.run(T + 2) == "DECIDED"
    story.lost = filled is None
    story.run(T + 5)
    assert story.decided == (STOP_DAY, r.STOP)
    assert story.unanswered == (0 if on_the_date == "answered" else 1)


def test_an_exchange_that_never_answers(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The coin with the gap is never answered for again: no waiting for it."""
    story = Story(tmp_path, two_months, monkeypatch, STOP_DAY, None)
    story.run(10, 12)
    rest = story.fetch

    def broken(**given: Any) -> Mapping[str, str]:
        if given["symbol"] == BTC:
            raise OSError("no answer")
        return rest(**given)

    monkeypatch.setattr(story, "fetch", broken)
    assert story.run(T - 5, T) == "STOPPED_PROVISIONAL"
    assert story.run(T + 1) == "DECIDED"
    assert (story.decided, story.unanswered) == ((STOP_DAY, r.STOP), 1)


@pytest.mark.parametrize("last", [23.98, 24])
def test_the_candle_of_the_last_minute_wins_over_an_earlier_answer(
    last: float, tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    story = Story(tmp_path, two_months, monkeypatch, STOP_DAY, None)
    story.run(10, 12, T)  # "not there" on the date itself
    story.lost = False
    story.run(T, hour=last)
    story.run(T + 1)
    decided = None if last < 24 else (STOP_DAY, r.STOP)
    assert story.decided == decided
    assert decided is None or story.unanswered == 0


def test_a_day_off_on_which_nothing_is_due(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With an old gap open, and the last date reached and answered."""
    story = Story(tmp_path, two_months, monkeypatch, None, None)
    story.run(10, 12, 45)
    assert story.run(60) == "ENDED" and story.decided is None
    story.run(89, 90)
    assert (story.decided, story.unanswered) == ((59, r.LAST_DAY), 0)


def test_a_late_run_gives_what_an_unbroken_one_gives(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = []
    for name, days in (("a", range(1, T + 2)), ("b", (1, 12, T - 2, T + 9))):
        story = Story(tmp_path / name, two_months, monkeypatch, STOP_DAY, STOP_DAY)
        story.lost = False
        story.run(*days)
        found.append((story.decided, story.unanswered))
    assert found[0] == found[1] == ((STOP_DAY, r.STOP), 0)


PAID = S + 3 * DAY + 8 * HOUR  # 4 January, 08:00


@pytest.mark.parametrize("on_the_date", ["same", "other", "down"])
def test_an_open_payment(
    on_the_date: str,
    tmp_path: Path,
    two_months: r.Exchange,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The archive is asked when January is over, and again on the checking day. The
    record never says that there is no stop, and no answer but that day's counts."""
    whole = copy.copy(two_months)
    whole.funding = dict(two_months.funding) | {
        BTC: {at: x for at, x in two_months.funding[BTC].items() if at != PAID}
    }
    story = Story(tmp_path, whole, monkeypatch, STOP_DAY, STOP_DAY)
    story.lost = False
    story.run(5, 7, 30)
    one = {"coin": BTC, "payments_missing": 1, "archive": "months without an answer"}
    assert story.payments == [one] and story.files.asked == []
    story.run(32)  # over, and not published yet
    assert story.payments == [one] and len(story.files.asked) == 1
    said_now = r.line_of(json.loads((tmp_path / r.STATUS).read_bytes()))
    name = "BTCUSDT-fundingRate-2027-01.zip"
    assert f"no answer for BTCUSDT archive 2027-01: {name} is not published" in said_now
    january = [S + k * 8 * HOUR for k in range(93)]
    same = [at for at in january if at != PAID]
    story.files.times = {(BTC, "2027-01"): same}
    story.run(35)
    assert story.payments == [one | {"archive": "the same times"}]
    asked = len(story.files.asked)
    story.run(36)
    assert len(story.files.asked) == asked  # it has its answer
    status = json.loads((tmp_path / r.STATUS).read_bytes())
    assert "so a stop is not excluded: BTCUSDT" in r.line_of(status)
    story.files.down = on_the_date == "down"
    if on_the_date == "other":
        story.files.times = {(BTC, "2027-01"): january}
    story.run(T)
    assert len(story.files.asked) > asked
    said = {"same": "the same times", "other": "other times"}
    assert story.payments == [
        one | {"archive": said.get(on_the_date, "months without an answer")}
    ]
    asked = len(story.files.asked)
    story.run(T, hour=5)  # once a date, unless it failed
    assert (len(story.files.asked) > asked) is (on_the_date == "down")
    story.files.down, story.files.times = False, {(BTC, "2027-01"): same}
    assert story.run(T + 1) == "DECIDED"
    store, found = d.read(tmp_path, "S"), story.decided
    assert found == (STOP_DAY, r.STOP) and story.unanswered == 0
    last = r.decision(store)
    assert last is not None
    faults = r.payments.unresolved(store, S - DAY, last.limit, last.date)
    assert len(faults) == (0 if on_the_date == "same" else 1)


def test_a_gap_that_holds_the_record_up_does_not_hide_a_stop(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    """First asked for on the checking day: not provisional yet when the date is over,
    so the record itself stands before the stop."""
    story = Story(tmp_path, two_months, monkeypatch, STOP_DAY, None)
    story.run(1)
    assert story.run(T) == "BEHIND"
    assert story.run(T + 1, hour=1) == "DECIDED"
    assert (story.decided, story.unanswered) == ((STOP_DAY, r.STOP), 0)


def test_a_checking_day_that_no_run_had_named(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A gap that was asked for only once holds the record up, but the question of the
    date looks past it: so the archive is asked on that date too."""
    story = Story(tmp_path, two_months, monkeypatch, STOP_DAY, None)
    story.run(1)
    store = d.read(tmp_path, "S")
    now = S + T * DAY + 2 * HOUR
    assert r.due_today(story.plan, store, now, S, None) == S + (STOP_DAY + 1) * DAY
    assert r.due_today(story.plan, store, now + DAY, S, None) is not None  # earlier
    assert r.due_today(story.plan, store, now - DAY, S, None) is None
    assert r.due_today(story.plan, store, S + 29 * DAY, S, None) is None


class Midnight:
    """A run that goes on over 00:00 UTC: the coins ``before`` are answered at 23:59:59,
    all others at 00:00:01, and the run ends a minute later."""

    def __init__(self, story: Story, midnight: int, *before: str) -> None:
        self.story, self.midnight, self.before = story, midnight, before
        self.now = midnight - 10_000

    def fetch(self, **given: Any) -> Mapping[str, str]:
        after = given["symbol"] not in self.before
        self.now = self.midnight + (1_000 if after else -1_000)
        return self.story.fetch(**given)

    def run(self) -> dict[str, Any]:
        found = r.day(
            self.story.folder, self.story.plan, self.now, self.fetch,
            lambda: self.now, self.story.files,
        )  # fmt: skip
        self.now = self.midnight + 60_000
        return found


@pytest.mark.parametrize(
    ("midnight", "unanswered"),
    [(T, 1), (T + 1, 0)],  # answered on the day before T; on T itself
)
def test_an_answer_counts_for_the_date_on_which_it_was_received(
    midnight: int,
    unanswered: int,
    tmp_path: Path,
    two_months: r.Exchange,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The outside reviewer's table: Bitcoin just before midnight, the others after."""
    found = []
    for name in ("one", "two"):
        story = Story(tmp_path / name, two_months, monkeypatch, STOP_DAY, None)
        story.run(10, 12)
        at_ = S + midnight * DAY
        if name == "one":
            Midnight(story, at_, BTC).run()
        else:  # the same answers at the same times, from two runs
            rest = story.fetch

            def only(coins: set[str], rest: Any = rest) -> d.Fetch:
                def fetch(**given: Any) -> Mapping[str, str]:
                    if given["symbol"] not in coins:
                        raise OSError("not asked")
                    return dict(rest(**given))

                return fetch

            others = set(p.COINS) - {BTC}
            r.day(story.folder, story.plan, at_ - 1_000, only({BTC}))
            r.day(story.folder, story.plan, at_ + 1_000, only(others))
        store = d.read(story.folder, "S")
        when = {a for a, x, y in store.asked[BTC, "15m"] if x <= LOST < y}
        assert max(when) == at_ - 1_000
        assert set(store.received["ETHUSDT", "15m"].values()) >= {at_ + 1_000}
        story.run(T + 1, hour=3)
        found.append((story.decided, story.unanswered))
    assert found == [((STOP_DAY, r.STOP), unanswered)] * 2


@pytest.mark.parametrize("midnight", [T, T + 1, T + 2])
def test_a_row_counts_from_the_moment_it_was_received(
    midnight: int, tmp_path: Path, two_months: r.Exchange, monkeypatch: Any
) -> None:
    """The candle that takes the stop away, one second before midnight."""
    story = Story(tmp_path, two_months, monkeypatch, STOP_DAY, None)
    story.run(10, 12)
    if midnight == T + 2:
        story.run(T)
    story.lost = False
    if midnight == T + 2:  # one second into T + 1: too late for T
        Midnight(story, S + (T + 1) * DAY).run()
        assert story.decided == (STOP_DAY, r.STOP) and story.unanswered == 0
    else:
        Midnight(story, S + midnight * DAY, BTC).run()
        story.run(T + 1, hour=3)
        assert story.decided is None


def test_each_file_of_the_archive_has_its_own_time(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bitcoin's on the date; Ether's sum only after it; Solana's after it."""
    coins = (BTC, "ETHUSDT", "SOLUSDT")
    whole = copy.copy(two_months)
    whole.funding = dict(two_months.funding) | {
        c: {at: x for at, x in two_months.funding[c].items() if at != PAID}
        for c in coins
    }
    story = Story(tmp_path, whole, monkeypatch, STOP_DAY, STOP_DAY)
    story.lost = False
    story.run(10, 12)
    january = [S + k * 8 * HOUR for k in range(93) if S + k * 8 * HOUR != PAID]
    story.files.times = {(c, "2027-01"): january for c in coins}
    over = S + (T + 1) * DAY
    now = [over - 60_000]

    def files(address: str) -> bytes | None:
        if address.endswith("ETHUSDT-fundingRate-2027-01.zip.CHECKSUM"):
            now[0] = over
        return story.files(address)

    status = r.day(tmp_path, story.plan, now[0], story.fetch, lambda: now[0], files)
    assert status["status"] == "DECIDED"
    store = d.read(tmp_path, "S")
    assert {one["coin"]: one["at_ms"] for one in store.archive} == {
        BTC: over - 60_000, "ETHUSDT": over, "SOLUSDT": over
    }  # fmt: skip
    last = r.decision(store)
    assert last is not None and last.date == S + T * DAY
    faults = r.payments.unresolved(store, S - DAY, last.limit, last.date)
    assert [x.split(" ")[0] for x in faults] == ["ETHUSDT", "SOLUSDT"]


EXTRA = S + 2 * DAY + 4 * HOUR  # a time at which no payment is due


@pytest.mark.parametrize(
    ("without", "with_", "decided"),
    [
        (STOP_DAY, None, (STOP_DAY, r.STOP)),  # it would take the stop away
        (None, STOP_DAY, (STOP_DAY + 1, r.EARLIER)),  # it would make one
        (STOP_DAY, STOP_DAY - 3, (STOP_DAY, r.STOP)),  # it would move it
    ],
)
def test_a_late_payment_in_between_enters_no_earlier_decision(
    without: int | None,
    with_: int | None,
    decided: tuple[int, str],
    tmp_path: Path,
    two_months: r.Exchange,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It comes in after T, when the missing hourly candle beside it is asked for."""
    whole = copy.copy(two_months)
    whole.hours = dict(two_months.hours) | {
        BTC: {at: x for at, x in two_months.hours[BTC].items() if at != EXTRA}
    }
    story = Story(tmp_path, whole, monkeypatch, without, with_)
    story.lost, story.mover = False, ((BTC, d.FUNDING), EXTRA)
    story.run(10, 12, T)
    paid = two_months.funding[BTC] | {EXTRA: (str(EXTRA), "0.0001")}
    whole.funding = dict(two_months.funding) | {BTC: paid}
    story.run(T + 1)
    store = d.read(tmp_path, "S")
    assert store.received[BTC, d.FUNDING][EXTRA] >= S + (T + 1) * DAY
    limit, date = S + (STOP_DAY + 1) * DAY, S + T * DAY
    then = d.rows_as_of(store, S - DAY, limit, date)
    assert not then.same and EXTRA not in then.store.rows[BTC, d.FUNDING]
    if without is None:
        assert story.decided is None
        story.run(T + 2)
    assert story.decided == decided
    # Once more from the whole log, and as the judgement asks it.
    store = d.read(tmp_path, "S")
    saved = [e for e in store.events if e["what"] in ("asked", "decided")]
    store.events = []
    again = r.questions(story.plan, store, store.last_ran_at, S, None)
    assert again == [
        {k: v for k, v in e.items() if k not in ("run", "at_ms")} for e in saved
    ]
    last = saved[-1]
    then = d.rows_as_of(store, S - DAY, last["limit_ms"], last["date_ms"])
    stop = r.first_stop(story.plan, then.store, last["limit_ms"])
    assert r.answer(story.plan, last["limit_ms"], stop) == last["how"]


@pytest.fixture
def late(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> Any:
    """SYNTHETIC: a payment in between with every candle beside it stored long ago, so
    nothing here shows that it is missing. ``publish`` lets the exchange show it."""

    def make(without: int | None, with_: int | None) -> tuple[Story, Any]:
        whole = copy.copy(two_months)
        story = Story(tmp_path, whole, monkeypatch, without, with_)
        story.lost, story.mover = False, ((BTC, d.FUNDING), EXTRA)

        def publish() -> None:
            paid = two_months.funding[BTC] | {EXTRA: (str(EXTRA), "0.0001")}
            whole.funding = dict(two_months.funding) | {BTC: paid}

        return story, publish

    return make


def came(story: Story) -> int | None:
    """The day on which the payment was received."""
    at_ = d.read(story.folder, "S").received[BTC, d.FUNDING].get(EXTRA)
    return None if at_ is None else (at_ - S) // DAY


def test_a_late_payment_shows_after_four_weeks_at_the_latest(late: Any) -> None:
    story, publish = late(None, None)
    story.run(3)
    publish()
    story.run(4, 30)
    assert came(story) is None  # asked on day 3, and not again before day 31
    assert story.payments == []
    story.run(31)
    assert came(story) == 31
    assert [one["coin"] for one in story.payments] == [BTC]
    store = d.read(story.folder, "S")
    asked = {when for when, a, b in store.asked["ETHUSDT", d.FUNDING] if b - a > DAY}
    assert {(when - S) // DAY for when in asked} >= {3, 31}


def test_every_day_is_on_a_list_before_its_own_check(late: Any) -> None:
    """Every day of the record, by a run a day: a list came after it and before the date
    of its check, without any stop."""
    story, _ = late(None, None)
    story.run(*range(1, 60))
    store = d.read(story.folder, "S")
    for day in range(29):
        over, check = S + (day + 1) * DAY, S + (day + T - STOP_DAY) * DAY
        for coin in p.COINS:
            last = d.last_list(store, coin, S - DAY, over, check)
            assert last is not None and over <= last < check


@pytest.mark.parametrize(
    ("without", "with_", "on", "decided"),
    [
        (STOP_DAY, None, T, None),  # it takes the stop away, on the checking day
        (STOP_DAY, None, T + 1, (STOP_DAY, r.STOP)),  # a day later: not used
        (STOP_DAY, STOP_DAY - 3, T, (STOP_DAY, r.EARLIER)),
        (STOP_DAY, STOP_DAY - 3, T + 1, (STOP_DAY, r.STOP)),
        (STOP_DAY, STOP_DAY + 2, T, (STOP_DAY + 2, r.STOP)),
        (STOP_DAY, STOP_DAY - 3, 20, (STOP_DAY - 3, r.STOP)),  # asked every day now
    ],
)
def test_a_payment_that_only_the_whole_list_shows(
    without: int,
    with_: int | None,
    on: int,
    decided: tuple[int, str] | None,
    late: Any,
) -> None:
    story, publish = late(without, with_)
    story.run(10, 12)
    for day in range(13, T + 2):
        if day == on:
            publish()
        story.run(day)
    if decided is not None and decided[0] > STOP_DAY:
        assert story.decided is None
        story.run(T + 2, T + 3)
    assert story.decided == decided
    assert came(story) == (None if on == T + 1 and came(story) is None else on)


@pytest.mark.parametrize("fails", [{BTC}, set(p.COINS)])
def test_a_list_that_could_not_be_asked_on_the_checking_day(
    fails: set[str], late: Any
) -> None:
    """The stored rows are enough (part A4), and the status says so. The other answers
    of that day stand."""
    story, publish = late(STOP_DAY, None)
    story.run(10, 12, 20)
    publish()
    story.no_list = fails
    now = S + T * DAY + 2 * HOUR
    status = r.day(story.folder, story.plan, now, story.fetch, files=story.files)
    assert status["payment_list_failed"] == sorted(fails)
    assert "no complete new list of payments could be had for" in r.line_of(status)
    assert status["fetch_failed"] == [] and status["status"] == "STOPPED_PROVISIONAL"
    store = d.read(story.folder, "S")
    assert store.received[BTC, "15m"][S + (T - 1) * DAY] == now
    limit = S + (STOP_DAY + 1) * DAY
    last = {c: d.last_list(store, c, S - DAY, limit, now + 1) for c in p.COINS}
    assert last[BTC] == S + 20 * DAY + int(2.2 * HOUR)
    assert {c for c in p.COINS if last[c] == now} == set(p.COINS) - fails
    story.run(T + 1)
    assert story.decided == (STOP_DAY, r.STOP)


@pytest.mark.parametrize(
    ("midnight", "seconds", "with_", "times", "decided"),
    [
        (T, -1, None, 1, None),  # before T begins: the stop is gone, T checks nothing
        (T, -1, STOP_DAY, 2, (STOP_DAY, r.STOP)),  # it stays: asked again on T
        (T + 1, -1, None, 1, None),  # the last second of T
        (T + 1, 1, None, 1, (STOP_DAY, r.STOP)),  # the first second after T
    ],
)
def test_a_list_counts_by_the_time_at_which_it_was_received(
    midnight: int,
    seconds: int,
    with_: int | None,
    times: int,
    decided: tuple[int, str] | None,
    late: Any,
) -> None:
    story, publish = late(STOP_DAY, with_)
    story.run(10, 12)
    publish()
    border = S + midnight * DAY
    now, lists = [border - 60_000], []

    def fetch(**given: Any) -> Mapping[str, str]:
        if given["interval"] == d.LIST_BY:
            now[0] = max(now[0], border + seconds * 1_000)
            if given["symbol"] != BTC:
                now[0] = border + 2_000
            lists.append((given["symbol"], now[0]))
        return story.fetch(**given)

    r.day(story.folder, story.plan, now[0], fetch, lambda: now[0], story.files)
    assert came(story) == midnight + (0 if seconds > 0 else -1)
    assert len([c for c, _ in lists if c == BTC]) == times
    story.run(T + 1, hour=3)
    assert story.decided == decided


def test_the_whole_list_through_the_real_fetch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SYNTHETIC: Binance with 880 days of payments and one in between. How many
    requests, and nothing but payments is kept."""
    waited: list[float] = []
    monkeypatch.setattr("time.sleep", waited.append)
    first, until = S - p.WARM_UP, S + 730 * DAY
    paid = sorted({*range(first, until, 8 * HOUR), EXTRA})
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        given = request.url.params
        a, b, most = (int(given[k]) for k in ("startTime", "endTime", "limit"))
        asked.append(request.url.path)
        assert request.url.host == "fapi.binance.com" and most == 1000
        if request.url.path.endswith("klines"):
            days = range(a, b + 1, DAY)[:most]
            return httpx.Response(
                200, json=[[t, "10", "11", "9", "10", "5", t + DAY - 1] for t in days]
            )
        rows = [t for t in paid if a <= t <= b][:most]
        return httpx.Response(
            200,
            json=[
                {"symbol": given["symbol"], "fundingTime": t + 3, "fundingRate": "0.1"}
                for t in rows
            ],
        )

    def fetch(**given: Any) -> Mapping[str, str]:
        return d.fetch_rows(transport=httpx.MockTransport(answer), **given)

    store, run, now = d.Store(), d.Run(until), [until]

    def clock() -> int:
        now[0] += 1_000
        return now[0]

    store.rows[BTC, d.FUNDING] = {t: f"{t},0.1" for t in paid if t != EXTRA}
    d.ask_lists(store, run, p.COINS, first, until, fetch, clock)
    assert not run.failed and not run.changed
    # At the very end of the record, the most there ever are.
    assert len(asked) == 7 * 5 and len([x for x in asked if "funding" in x]) == 7 * 4
    assert len(waited) >= 7 * 2
    assert set(run.rows) == {(coin, d.FUNDING) for coin in p.COINS} == set(run.asked)
    assert [row for _, row in run.rows[BTC, d.FUNDING]] == [f"{EXTRA},0.1"]
    pages = run.asked[BTC, d.FUNDING]
    assert pages[0][1] == first and pages[-1][2] == until
    assert all(one[2] >= two[1] for one, two in pairwise(pages))  # no hole
    assert len({at_ for at_, _, _ in pages}) == len(pages)
    d.save(tmp_path, store, run, "S")
    assert d.last_list(store, BTC, first, until, now[0] + 1) == pages[0][0]
    # The third page is not full and speaks to the end; without it the list is not whole.
    assert d.last_list(store, BTC, first, until, pages[-2][0]) is None


def test_which_answers_make_a_whole_list() -> None:
    store = d.Store()
    mine = store.asked[BTC, d.FUNDING]
    mine += [(1, S, S + DAY), (1, S + DAY, S + 3 * DAY), (5, S + DAY, S + 2 * DAY)]

    def last(until: int, before: int = 9) -> int | None:
        return d.last_list(store, BTC, S, S + until * DAY, before)

    assert (last(3), last(4), last(3, before=1)) == (1, None, None)
    mine += [(6, S, S + DAY), (7, S + 2 * DAY, S + 3 * DAY)]
    assert last(3) == 1  # the second day was asked about at 5, before 6
    mine += [(8, S + DAY, S + 2 * DAY)]
    assert last(3) == 6
    store.gone[BTC] = S + DAY  # nothing is due after its end
    assert last(9) == 6


def test_a_run_file_with_an_answer_outside_its_run_is_refused(tmp_path: Path) -> None:
    store = d.Store()
    d.save(tmp_path, store, d.Run(S), "S")
    row = f"{S - DAY},1,1,1,1,1"
    for when in (S - 1, S + 3):
        run = d.Run(S + 2, rows={(BTC, "15m"): [(when, row)]})
        with pytest.raises(ReadOnlyError, match="RUNS_OUT_OF_ORDER"):
            d.save(tmp_path / str(when), d.read(tmp_path, "S"), run, "S")
        run = d.Run(S + 2, asked={(BTC, "15m"): [(when, S - DAY, S)]})
        with pytest.raises(ReadOnlyError, match="RUNS_OUT_OF_ORDER"):
            d.save(tmp_path / f"{when}b", d.read(tmp_path, "S"), run, "S")


def test_a_day_that_is_still_open_is_not_asked(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    story = Story(tmp_path, two_months, monkeypatch, 0, 0)
    story.lost = False
    assert story.run(1, 29) == "STOPPED_PROVISIONAL"
    assert story.run(30, hour=23.9) == "STOPPED_PROVISIONAL"
    assert story.run(31, hour=0) == "DECIDED"
    assert story.decided == (0, r.STOP)


def test_the_status_file(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    story = Story(tmp_path, two_months, monkeypatch, STOP_DAY, None)
    status = r.day(tmp_path, story.plan, S - HOUR, story.fetch)
    assert status["status"] == "WAITING_FOR_START" and not two_months.asked[9999:]
    story.run(1)
    status = r.day(tmp_path, story.plan, S + 2 * DAY + 2 * HOUR, story.fetch)
    assert status == json.loads((tmp_path / r.STATUS).read_bytes())
    assert set(status) == {
        "record_id", "label", "status", "ran_at", "start", "end", "complete_to",
        "fetch_failed", "missing_rows", "payments_not_verified", "archive_refused",
        "payment_list_failed", "changed_rows", "coins_gone", "open_trades",
        "safety_stop", "checking_days", "decided",
    }  # fmt: skip
    assert "USDT" not in r.line_of(status) and "result" not in r.line_of(status)
    assert status["checking_days"] == ["2027-03-31"]
    last = (
        "2027-03-31: On this UTC date the computer must run, if any exchange gap lies"
        " between S and the last day before E. The same holds for a gap in the warm-up or"
        " a payment between the regular times"
    )
    assert last in r.line_of(status) and "stop day" not in r.line_of(status)
    note = Path("docs/research/data/broad-signal-t1-paper-readings.md")
    assert f'It says: "{r.NOTICE}"' in note.read_text(encoding="utf-8")
    assert all(any(x in one for one in p.READINGS) for x in (r.ALSO, r.LAST_NOTICE))
    assert (status["status"], status["complete_to"]) == (
        "RECORDING", "2027-01-03T00:00:00Z",
    )  # fmt: skip
    story.down = True
    status = r.day(tmp_path, story.plan, S + 3 * DAY + 2 * HOUR, story.fetch)
    assert status["status"] == "BEHIND" and len(status["fetch_failed"]) == 7
    story.down = False
    story.run(11)
    status = r.day(tmp_path, replace(story.plan, money=True), S + 13 * DAY, story.fetch)
    assert status["result_usdt"] == {p.TEN: "0.00", p.THIRTY: "0.00"}
    assert status["safety_stop"] == {
        "day": "2027-01-10", "accounts": [p.THIRTY], "checked_on": "2027-02-09",
    }  # fmt: skip
    assert status["checking_days"] == ["2027-02-09", "2027-03-31"]
    assert f"2027-02-09: {r.NOTICE} {r.ALSO} {last}" in r.line_of(status)
    with pytest.raises(ReadOnlyError, match="CLOCK"):
        r.day(tmp_path, story.plan, S + 11 * DAY, story.fetch)


# ---- a coin that ended, and a record that ended ----------------------------------------------------


def test_the_end_of_a_coin_needs_its_record_and_settled_gaps(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    story = Story(tmp_path, two_months, monkeypatch, None, None)
    coin, ended = "ADAUSDT", S + 3 * DAY + 9 * HOUR
    over = copy.copy(two_months)
    over.quarters, over.hours, over.funding = (
        dict(x) | {coin: {at: row for at, row in x[coin].items() if at < ended}}
        for x in (two_months.quarters, two_months.hours, two_months.funding)
    )
    del over.quarters[coin][ended - QUARTER]  # its last quarter of an hour
    story.whole, story.lost = over, False
    yes = r.Yes("https://a", 0, "")

    def gone(day: float, ended: int = ended) -> int:
        now = S + int(day * DAY)
        return r.coin_gone(tmp_path, story.plan, coin, ended, yes, now, story.fetch)

    story.run(3)
    with pytest.raises(ReadOnlyError, match="NOT_GONE"):
        gone(4)  # too soon
    with pytest.raises(ReadOnlyError, match="NOT_GONE"):
        gone(4.6, ended - DAY)  # it has later candles
    with pytest.raises(ReadOnlyError, match="OPEN_GAP"):
        gone(4.7)
    story.down = True
    with pytest.raises(ReadOnlyError, match="NOT_ASKED"):
        gone(5)
    story.down = False
    with pytest.raises(ReadOnlyError, match="WRONG_COIN"):
        r.coin_gone(
            tmp_path, story.plan, "LTCUSDT", ended, yes, S + 5 * DAY, story.fetch
        )
    assert gone(5.8) == ended - QUARTER
    store = d.read(tmp_path, "S")
    assert store.gone == {coin: ended - QUARTER}
    assert store.events[-1]["evidence"] == "https://a"
    assert d.complete_to(store, S - DAY, S, S + 5 * DAY) == S + 3 * DAY
    assert story.run(6) == "RECORDING"  # nothing of that coin is due any more
    with pytest.raises(ReadOnlyError, match="WRONG_COIN"):
        gone(7)


def binance(status: str, last: int, after: int = 200) -> httpx.MockTransport:
    """SYNTHETIC: a coin with this status and candles before ``last``, or an exchange
    that answers every question for it with this error."""

    def answer(request: httpx.Request) -> httpx.Response:
        path, asked = request.url.path, request.url.params
        if path.endswith("exchangeInfo"):
            one = {"contractType": "PERPETUAL", "quoteAsset": "USDT", "status": status}
            every = [{**one, "symbol": c, "onboardDate": 0} for c in p.COINS]
            return httpx.Response(200, json={"symbols": every})
        if path.endswith("fundingInfo"):
            return httpx.Response(200, json=[])
        a, b = int(asked["startTime"]), int(asked["endTime"])
        if after != 200:
            return httpx.Response(after, json={"code": -1122})
        if path.endswith("fundingRate"):
            due = range(a + -a % (8 * HOUR), min(b + 1, last), 8 * HOUR)
            rows: list[Any] = [
                {"symbol": asked["symbol"], "fundingTime": t, "fundingRate": "0.0001"}
                for t in due
            ]
        else:
            step = d.GRID[asked["interval"]]
            rows = [
                [t, "10", "11", "9", "10", "5", t + step - 1, "50", 1, "2", "20", "0"]
                for t in range(a, min(b + 1, last), step)
            ]
        return httpx.Response(200, json=rows)

    return httpx.MockTransport(answer)


@pytest.mark.parametrize("coin", ["DOGEUSDT", "ADAUSDT", "SOLUSDT"])
@pytest.mark.parametrize("status", ["SETTLING", "CLOSE", "TRADING"])
@pytest.mark.parametrize("held", [True, False])
def test_a_coin_that_is_not_traded_any_more_can_still_be_asked_for(
    held: bool, coin: str, status: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(r, "WARM_UP", DAY)
    monkeypatch.setattr("time.sleep", lambda _: None)
    plan = r.Plan(S, S + 60 * DAY, r.SYNTHETIC_MINIMUMS, "S", "c")
    ended, yes = S + 3 * DAY + 9 * HOUR, r.Yes("https://a", 0, "")

    def ask(after: int) -> d.Fetch:
        return lambda **given: d.fetch_rows(
            transport=binance(status, ended, after), **given
        )

    def gone(day: int, after: int = 200, ended: int = ended) -> int:
        return r.coin_gone(tmp_path, plan, coin, ended, yes, S + day * DAY, ask(after))

    store, run = d.Store(), d.Run(S + 2 * DAY)
    wanted = d.all_missing(store, plan.first, S + 2 * DAY)
    d.ask(store, run, {k: x for k, x in wanted.items() if k[0] == coin}, ask(200))
    assert not run.failed
    d.save(tmp_path, store, run, "S")
    # A refusal says nothing: with rows still missing before the end none can be entered.
    with pytest.raises(ReadOnlyError, match="OPEN_GAP"):
        gone(5, after=400)
    with pytest.raises(ReadOnlyError, match="NOT_GONE"):
        gone(5, ended=ended - 2 * DAY)  # and it has later candles
    with pytest.raises(ReadOnlyError, match="NOT_ASKED"):
        gone(5, after=500)  # an outage is no refusal
    if held:  # fetched in time: nothing is left to verify
        store, run = d.read(tmp_path, "S"), d.Run(S + 5 * DAY)
        d.ask(store, run, d.all_missing(store, plan.first, ended), ask(200))
        d.save(tmp_path, store, run, "S")
        with pytest.raises(ReadOnlyError, match="NOT_ASKED"):
            gone(5, after=500)
    assert gone(5, after=400 if held else 200) == ended
    store = d.read(tmp_path, "S")
    assert store.gone == {coin: ended}
    assert len(store.rows[coin, "15m"]) == (ended - S + DAY) // QUARTER


@pytest.mark.parametrize("fails", [None, "error", "short"])
def test_every_page_of_an_answer_has_its_own_time(
    fails: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SYNTHETIC: 1,152 candles come in two pages, with midnight between them."""
    monkeypatch.setattr("time.sleep", lambda _: None)
    end, now = S + 12 * DAY, [S + 13 * DAY - 1]
    lost, border = {S + 5 * QUARTER, S + 1_100 * QUARTER}, S + 1_001 * QUARTER
    extra = S + 4 * HOUR + 5  # a payment five thousandths after the hour

    def answer(request: httpx.Request) -> httpx.Response:
        asked = request.url.params
        a, b = int(asked["startTime"]), int(asked["endTime"])
        if request.url.path.endswith("fundingRate"):
            due = [t for t in (S, extra, S + 8 * HOUR) if a <= t <= b]
            return httpx.Response(
                200,
                json=[
                    {"symbol": BTC, "fundingTime": t, "fundingRate": "0"} for t in due
                ],
            )
        step = d.GRID[asked["interval"]]
        times = [t for t in range(a, b + 1, step) if t not in lost][:1000]
        if times and times[0] > S:
            now[0] = S + 13 * DAY
            if fails:
                return httpx.Response(500 if fails == "error" else 200, json=[])
        rows = [[t, "10", "11", "9", "10", "5", t + step - 1] for t in times]
        return httpx.Response(200, json=rows)

    def fetch(**given: Any) -> Mapping[str, str]:
        return d.fetch_rows(transport=httpx.MockTransport(answer), **given)

    store, run = d.Store(), d.Run(now[0])
    d.ask(store, run, {(BTC, "15m"): range(S, end, QUARTER)}, fetch, lambda: now[0])
    if fails == "error":  # the first page alone counts for nothing
        assert run.failed and not run.rows and not run.asked
        return
    early, late = S + 13 * DAY - 1, S + 13 * DAY
    assert run.asked[BTC, "15m"] == [(early, S, border), (late, border, end)]
    got = {int(row.split(",")[0]): when for when, row in run.rows[BTC, "15m"]}
    assert got == {
        t: early if t < border else late
        for t in range(S, border if fails else end, QUARTER)
        if t not in lost
    }
    run = d.Run(late)
    hours = range(S, S + 9 * HOUR, HOUR)
    d.ask(store, run, {(BTC, d.FUNDING): hours}, fetch)
    paid = [int(row.split(",")[0]) for _, row in run.rows[BTC, d.FUNDING]]
    assert not run.failed and paid == [S, S + 4 * HOUR, S + 8 * HOUR]


class Payments:
    """SYNTHETIC: Binance through the project's own fetch, for one coin. The two calls
    are answered at the times ``at_`` ("15m", "1h") and show the payments ``paid``."""

    def __init__(
        self,
        at_: Mapping[str, int],
        paid: Mapping[str, Mapping[int, str]],
        fails: str = "",
    ) -> None:
        self.at_, self.paid, self.fails = at_, paid, fails
        self.now, self.call = 0, ""

    def answer(self, request: httpx.Request) -> httpx.Response:
        asked = request.url.params
        a, b = int(asked["startTime"]), int(asked["endTime"])
        if not request.url.path.endswith("fundingRate"):
            self.call, step = asked["interval"], d.GRID[asked["interval"]]
            self.now = max(self.now, self.at_[self.call])
            rows: list[Any] = [
                [t, "10", "11", "9", "10", "5", t + step - 1]
                for t in range(a, b + 1, step)
            ]
            return httpx.Response(200, json=rows)
        if self.call == self.fails:
            return httpx.Response(500, json={})
        paid = self.paid[self.call]
        return httpx.Response(
            200,
            json=[
                {"symbol": asked["symbol"], "fundingTime": t, "fundingRate": rate}
                for t, rate in paid.items()
                if a <= t <= b
            ],
        )

    def ask(self, folder: Path, store: d.Store) -> d.Run:
        """A 15m candle and a payment of the same hour are missing."""
        store.rows[BTC, "1h"][DUE] = f"{DUE},10,11,9,10,5"

        def fetch(**given: Any) -> Mapping[str, str]:
            return d.fetch_rows(transport=httpx.MockTransport(self.answer), **given)

        run = d.Run(self.at_["15m"] - 1)
        wanted = {(BTC, "15m"): [DUE], (BTC, d.FUNDING): [DUE]}
        d.ask(store, run, wanted, fetch, lambda: self.now)
        run.tick(lambda: self.now)
        d.save(folder, store, run, "S")
        return run


DUE = S + DAY + 8 * HOUR


@pytest.mark.parametrize(
    ("first", "second", "held", "answered"),
    [
        # What each call shows, the rate that stands for T, and whether T has an answer.
        ({DUE: "0.1"}, {DUE: "0.1"}, "0.1", True),
        ({DUE: "0.1"}, {DUE: "0.10"}, "0.1", True),
        ({DUE: "0.1"}, {DUE: "0.2"}, "0.1", True),  # the first stands, both are listed
        ({DUE: "0.1"}, {}, "0.1", True),
        ({}, {DUE: "0.1"}, None, True),  # "not there" on T, and it came after T
        ({}, {}, None, True),
    ],
)
def test_both_answers_about_a_payment_count(
    first: dict[int, str],
    second: dict[int, str],
    held: str | None,
    answered: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The 15m call brings it a millisecond before T ends, the 1h call one after."""
    monkeypatch.setattr("time.sleep", lambda _: None)
    over = CHECK + DAY
    for at_, dated in (
        ({"15m": over - 1, "1h": over + 1}, CHECK),
        ({"15m": CHECK - 1, "1h": CHECK + 1}, CHECK - DAY),  # into T
    ):
        folder, store = tmp_path / str(dated), even()
        for kind in ("15m", d.FUNDING):
            del store.rows[BTC, kind][DUE], store.received[BTC, kind][DUE]
        run = Payments(at_, {"15m": first, "1h": second}).ask(folder, store)
        assert not run.failed
        begin = DUE - DUE % HOUR
        assert run.asked[BTC, d.FUNDING][0] == (at_["15m"], begin, begin + QUARTER)
        assert {a for a, _, _ in run.asked[BTC, d.FUNDING]} == set(at_.values())
        for one in (store, d.read(folder, "S")):
            told = one.rows[BTC, d.FUNDING].get(DUE)
            rate = next(iter({**second, **first}.values()), None)
            assert told == (None if rate is None else f"{DUE},{rate}")
            if rate is not None:
                came = at_["15m"] if first else at_["1h"]
                assert one.received[BTC, d.FUNDING][DUE] == came
            assert len(one.changed) == (second == {DUE: "0.2"})
            assert all(x["received_ms"] == at_["1h"] for x in one.changed)
        then = d.rows_as_of(store, S, S + 3 * DAY, dated)
        row = then.store.rows[BTC, d.FUNDING].get(DUE)
        assert row == (None if held is None else f"{DUE},{held}")
        assert (then.unanswered == []) is answered


def test_an_answer_of_both_calls_for_the_judgement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A payment that both show, received on T by the first call: the same as from one
    that asked on T alone. An extra one that the first alone shows is kept too."""
    monkeypatch.setattr("time.sleep", lambda _: None)
    over, extra = CHECK + DAY, DUE - 4 * HOUR
    found = []
    for name, later in (("both", over + 1), ("alone", over - 1)):
        store = even()
        for kind in ("15m", d.FUNDING):
            del store.rows[BTC, kind][DUE], store.received[BTC, kind][DUE]
        paid = {DUE: "0.1"}
        at_ = {"15m": over - 1, "1h": later}
        Payments(at_, {"15m": paid, "1h": paid}).ask(tmp_path / name, store)
        then = d.rows_as_of(store, S, S + 3 * DAY, CHECK)
        faults = r.payments.unresolved(then.store, S, S + 3 * DAY, CHECK)
        found.append((then.store.rows, d.unanswered(then), faults))
    assert found[0] == found[1] and found[0][1:] == ([], [])
    # An extra payment beside a 15m candle, with no call for the hour.
    store = even()
    del store.rows[BTC, "15m"][extra], store.received[BTC, "15m"][extra]
    one = Payments({"15m": over - 1}, {"15m": {extra + 5: "0.3"}})
    run = d.Run(over - 2)

    def fetch(**given: Any) -> Mapping[str, str]:
        return d.fetch_rows(transport=httpx.MockTransport(one.answer), **given)

    d.ask(store, run, {(BTC, "15m"): [extra]}, fetch, lambda: one.now)
    d.save(tmp_path / "extra", store, run, "S")
    then = d.rows_as_of(store, S, S + 3 * DAY, CHECK)
    assert then.store.rows[BTC, d.FUNDING][extra] == f"{extra},0.3"
    assert r.payments.unresolved(then.store, S, S + 3 * DAY, CHECK)


@pytest.mark.parametrize("fails", ["15m", "1h"])
def test_a_failed_question_leaves_nothing_of_the_coin(
    fails: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("time.sleep", lambda _: None)
    store, paid = even(), {DUE: "0.1"}
    for kind in ("15m", d.FUNDING):
        del store.rows[BTC, kind][DUE], store.received[BTC, kind][DUE]
    at_ = {"15m": CHECK + 1, "1h": CHECK + 2}
    run = Payments(at_, {"15m": paid, "1h": paid}, fails).ask(tmp_path, store)
    assert run.failed == {BTC: "HTTPStatusError"}
    assert (run.rows, run.asked, run.changed) == ({}, {}, [])
    assert len(d.rows_as_of(store, S, S + 3 * DAY, CHECK).unanswered) == 2


@pytest.mark.parametrize("more", [False, True])
def test_a_page_that_is_not_full_speaks_for_all_that_was_asked(
    more: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fetch asks once more behind the last row, here after midnight. If that brings
    another row, the first page was a part of the answer and said nothing of it."""
    monkeypatch.setattr("time.sleep", lambda _: None)
    end, over, now = S + 4 * QUARTER, CHECK + DAY, [CHECK + DAY - 1]

    def answer(request: httpx.Request) -> httpx.Response:
        asked = request.url.params
        if request.url.path.endswith("fundingRate"):
            return httpx.Response(200, json=[])
        a = int(asked["startTime"])
        times = [S, S + QUARTER] if a == S else [S + 3 * QUARTER] if more else []
        if a > S:
            now[0] = over
        rows = [[t, "10", "11", "9", "10", "5", t + QUARTER - 1] for t in times]
        return httpx.Response(200, json=rows)

    def fetch(**given: Any) -> Mapping[str, str]:
        return d.fetch_rows(transport=httpx.MockTransport(answer), **given)

    run = d.Run(now[0])
    wanted = {(BTC, "15m"): range(S, end, QUARTER)}
    d.ask(d.Store(), run, wanted, fetch, lambda: now[0])
    assert not run.failed and run.asked[BTC, "15m"] == [
        (over - 1, S, S + 2 * QUARTER if more else end),
        (over, S + 2 * QUARTER, end),
    ]


def test_a_part_of_an_answer_is_none() -> None:
    def page(a: int, b: int, at_: int = 1) -> d.Page:
        return d.Page("15m", a, b, at_, frozenset())

    assert d._answers([page(0, 5), page(5, 12, 2)], 0, 9) == [(1, 0, 5), (2, 5, 9)]
    for pages in ([], [page(0, 5)], [page(0, 4), page(5, 9)], [page(1, 9)]):
        with pytest.raises(d.CandleDataError, match="a part"):
            d._answers(pages, 0, 9)


def test_an_end_is_entered_at_the_time_it_is_written(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its rows count from their receipt, one second before midnight; the end counts
    for the date on which it was entered."""
    story = Story(tmp_path, two_months, monkeypatch, None, None)
    coin, ended, over = "ADAUSDT", S + 3 * DAY, S + 6 * DAY
    whole = copy.copy(two_months)
    whole.quarters, whole.hours, whole.funding = (
        dict(x) | {coin: {at: row for at, row in x[coin].items() if at < ended}}
        for x in (two_months.quarters, two_months.hours, two_months.funding)
    )
    story.whole, story.lost = whole, False
    story.run(2)
    ticks = iter([over - 1_000] * 3)
    r.coin_gone(
        tmp_path, story.plan, coin, ended, r.Yes("a", 0, ""), over - 9_000,
        story.fetch, lambda: next(ticks, over),
    )  # fmt: skip
    store = d.read(tmp_path, "S")
    assert max(store.received[coin, "15m"].values()) == over - 1_000
    assert store.as_of(over).gone == {} and store.as_of(over + 1).gone == {coin: ended}
    assert ended - QUARTER in store.as_of(over).rows[coin, "15m"]
    assert {over - 1_000, over} <= store.moments  # both part the dates


def test_a_record_that_the_owner_ends_has_no_word(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    story = Story(tmp_path, two_months, monkeypatch, None, None)
    story.run(1, 2)
    r.discontinue(tmp_path, story.plan, r.Yes("a", 0, ""), S + 3 * DAY)
    assert story.run(4) == "DISCONTINUED"
    store = d.read(tmp_path, "S")
    assert store.count == 3
    for work in (
        lambda: r.judge(story.plan, store),
        lambda: r.after_12_months(story.plan, store, S + 400 * DAY),
        lambda: r.discontinue(tmp_path, story.plan, r.Yes("a", 0, ""), S + 5 * DAY),
    ):
        with pytest.raises(ReadOnlyError, match="DISCONTINUED"):
            work()


# ---- the closing after a stop, and the judgement -----------------------------------------------------


@pytest.fixture
def shallow(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stop at 97% in place of 75%, so that the made-up prices reach it."""
    monkeypatch.setattr(new_years, "STOPPED_AT", D("0.97"))


def without(rows: Mapping[str, p.Rows], first: int, end: int) -> dict[str, p.Rows]:
    return {
        coin: replace(
            one, quarters=[x for x in one.quarters if not first <= int(x[0]) < end]
        )
        for coin, one in rows.items()
    }


def only_these_stop(monkeypatch: pytest.MonkeyPatch, keys: set[str], end: int) -> None:
    """Made-up stops of these accounts on the day that ends at ``end``."""
    turn = [key for key in p.HOURS]

    def stopped(days: Any, begin: int, until: int) -> Any:
        turn.append(turn.pop(0))
        reached = until * DAY >= end and turn[-1] in keys
        return (end // DAY - 1, D(0), D(0)) if reached else None

    monkeypatch.setattr(p, "stopped", stopped)


@pytest.mark.parametrize("stopped", [None, {p.TEN}, {p.THIRTY}, {p.TEN, p.THIRTY}])
@pytest.mark.parametrize("lost", [0, 1, 40])
def test_only_an_account_that_stopped_is_closed(
    lost: int,
    stopped: set[str] | None,
    market_rows: Mapping[str, p.Rows],
    shallow: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    whole = at(market_rows, E)
    assert whole.stops and whole.end < E
    end = whole.end
    rows = without(market_rows, end, end + lost * QUARTER)
    if stopped is None:
        stopped = set(whole.stops)
    else:
        only_these_stop(monkeypatch, stopped, end)
    found = at(rows, end + 5 * DAY)
    assert (found.end, found.stops) == (end, dict.fromkeys(stopped, end))
    assert not found.waiting
    closed = 0
    for key in p.HOURS:
        if key not in stopped:  # valued at the day's end, and nothing of it is closed
            assert found.books[key] == found.as_held[key]
            assert any(t.is_open for t in found.books[key].trades)
            continue
        for before, after in zip(
            found.as_held[key].trades, found.books[key].trades, strict=True
        ):
            if not before.is_open:
                assert after == before
                continue
            closed += 1
            out = end + lost * QUARTER
            quarters = rows[after.coin].quarters
            opened = {int(x[0]): D(x[1]) for x in quarters}

            def price(t: int) -> D:  # noqa: B023 -- used in this turn alone
                """The open, or the last close if that candle is missing."""
                known = [x for x in quarters if int(x[0]) < t]  # noqa: B023
                return opened[t] if t in opened else D(known[-1][4])  # noqa: B023

            assert (after.why, after.out, after.is_open) == (p.SAFETY, out, False)
            assert after.legs[0].price_out == opened[out]
            assert after.legs[0].quantity == before.legs[0].quantity
            paid = sum(
                -after.side * after.legs[0].quantity * rate * price(t)
                for t, rate in rows[after.coin].funding
                if after.entry < t <= out
            )
            assert after.funding == pytest.approx(paid, abs=D("1e-9"))
            rate = tr.cost_a_side(after.coin)
            assert after.cost_out == pytest.approx(
                rate * after.legs[0].quantity * opened[out], abs=D("1e-9")
            )
    assert closed >= 1
    # What the day ends were worth is not moved by the closing.
    for key in p.HOURS:
        for day in range(S // DAY, end // DAY):
            assert found.books[key].days.get(day, D(0)) == pytest.approx(
                found.as_held[key].days.get(day, D(0)), abs=D("1e-9")
            )


def test_no_price_from_the_end_on_closes_a_trade(
    market_rows: Mapping[str, p.Rows], shallow: None
) -> None:
    end = at(market_rows, E).end
    # E is moved: the first candle after the stop day is at E itself, or one before.
    for lost, waiting in ((8, True), (7, False)):
        rows = without(market_rows, end, end + lost * QUARTER)
        found = p.state_of(rows, r.SYNTHETIC_MINIMUMS, S, E, end, synthetic=True)
        books, wait = p._closed(
            rows, r.SYNTHETIC_MINIMUMS, found.accounts, found.stops, S,
            end + 8 * QUARTER, end, True,
        )  # fmt: skip
        assert wait is waiting
        assert any(t.is_open for b in books.values() for t in b.trades) is waiting


@pytest.mark.parametrize("stopped", [{p.TEN}, {p.THIRTY}, {p.TEN, p.THIRTY}])
def test_a_later_price_is_needed_only_by_an_account_that_stopped(
    stopped: set[str],
    whole: p.State,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A coin that one account alone holds at the end of the stop day has no candle
    after it."""

    def held(key: str, end: int) -> set[str]:
        trades = whole.books[key].trades
        return {t.coin for t in trades if t.entry < end <= t.out}

    lone = p.TEN if stopped == {p.THIRTY} else p.THIRTY
    other = p.THIRTY if lone == p.TEN else p.TEN
    end, coin = next(
        (end, min(coins))
        for end in range(S + 20 * DAY, E - 40 * DAY, DAY)
        if held(other, end) and (coins := held(lone, end) - held(other, end))
    )
    only_these_stop(monkeypatch, stopped, end)
    exchange = r.Exchange(S - p.WARM_UP, 150 + LENGTH)
    plan = r.Plan(S, E, r.SYNTHETIC_MINIMUMS, "S", "c", synthetic=True)
    for time in [x for x in exchange.quarters[coin] if x >= end]:
        del exchange.quarters[coin][time]
    store, date = d.Store(), r.check_of(end)
    run = d.Run(date)
    d.ask(store, run, d.all_missing(store, plan.first, end + 5 * DAY), exchange)
    run.events = [{"what": "decided", "date_ms": date, "limit_ms": end, "how": r.STOP}]
    d.save(tmp_path, store, run, "S")
    report, state = r.judge(plan, store)
    assert any(t.is_open and t.coin == coin for t in state.books[lone].trades)
    faults = ["a trade has no price for its exit before E"] if lone in stopped else []
    assert report["data_not_good_enough"] == faults
    assert report["word"] == p.word_of(not faults, stopped, [])


def test_the_judgement_after_a_stop(
    tmp_path: Path, market_rows: Mapping[str, p.Rows], shallow: None
) -> None:
    whole = at(market_rows, E)
    exchange = r.Exchange(S - p.WARM_UP, 150 + LENGTH)
    plan = r.Plan(S, E, r.SYNTHETIC_MINIMUMS, "S", "c", synthetic=True)
    day = (whole.end - S) // DAY - 1
    lost = {}
    for n in range(26):  # an outage of 25 steps after the stop, and one step before
        time = whole.end + n * QUARTER if n < 25 else whole.end - 6 * HOUR
        for coin in p.COINS:
            lost[coin, time] = exchange.quarters[coin].pop(time)
    for n in (day + 1, day + 2, day + 30, day + 31):
        if n == day + 31:  # all of it comes back a day too late: nothing changes
            for (coin, time), row in lost.items():
                exchange.quarters[coin][time] = row
        said = r.day(tmp_path, plan, S + n * DAY + 3 * HOUR, exchange)
    assert said["status"] == "DECIDED"
    report, state = r.judge(plan, d.read(tmp_path, "S"))
    assert (state.end, state.stops) == (whole.end, whole.stops)
    assert report["data_not_good_enough"] == [] and report["lines"] == []
    assert report["word"] == p.word_of(True, whole.stops, [])
    assert len(report["missing_steps_with_a_trade"]) == 1  # the later ones do not count
    assert len(report["closed_by_the_safety_stop"]) == sum(
        t.why == p.SAFETY for b in state.books.values() for t in b.trades
    )
    assert {one["exit_time"] for one in report["closed_by_the_safety_stop"]} == {
        r.stamp(whole.end + 25 * QUARTER)
    }
    text = r.to_markdown(report, "x")
    assert "First safety stop" in text and report["word"] in text
    assert all(one["asked_on_the_checking_day"] for one in report["payment_lists"])
    assert "no complete list" not in text
    # A list that was not asked on that day changes no word; the report names the coin.
    for since, after in ((report["checking_day"], True), (r.stamp(whole.end), False)):
        store = d.read(tmp_path, "S")
        store.asked[BTC, d.FUNDING] = [
            one
            for one in store.asked[BTC, d.FUNDING]
            if r.stamp(one[0])[:10] < since[:10]
        ]
        other, _ = r.judge(plan, store)
        assert (other["word"], other["data_not_good_enough"]) == (report["word"], [])
        (one,) = (
            x for x in other["payment_lists"] if not x["asked_on_the_checking_day"]
        )
        assert one["coin"] == BTC and one["asked_after_the_deciding_day"] is after
        text = r.to_markdown(other, "x")
        assert "BTCUSDT: no complete list of the exchange's payments could be" in text
        assert "was not asked" not in text and "changes no word (part A4), but" in text
        assert ("NONE CAN BE SHOWN AFTER THE DECIDING DAY" in text) is not after
    # No price before E closes the open trades: no word either.
    store = d.read(tmp_path, "S")
    for coin in p.COINS:
        held = store.rows[coin, "15m"]
        store.rows[coin, "15m"] = {k: x for k, x in held.items() if k < whole.end}
    report, _ = r.judge(plan, store)
    assert (report["word"], report["data_not_good_enough"]) == (
        p.JUDGED_NOT, ["a trade has no price for its exit before E"],
    )  # fmt: skip
    # Nor with a payment that only the exchange's list was asked about.
    store = d.read(tmp_path, "S")
    paid = S + 8 * HOUR
    del store.rows[BTC, d.FUNDING][paid]
    date = next(e["date_ms"] for e in store.events if e["what"] == "decided")
    store.asked[BTC, d.FUNDING].append((date, paid, paid + HOUR))
    report, _ = r.judge(plan, store)
    assert report["word"] == p.JUDGED_NOT
    assert "no answer of the archive" in report["data_not_good_enough"][0]
    # Nor without the indicators at S.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(p, "not_set_up", lambda *_: ["ADAUSDT"])
        report, _ = r.judge(plan, d.read(tmp_path, "S"))
    assert (report["word"], report["data_not_good_enough"]) == (
        p.JUDGED_NOT, ["no indicators at S: ADAUSDT"],
    )  # fmt: skip
    # The same stop, but not seen by the rows of its own date: no word for it.
    store = d.read(tmp_path, "S")
    last = next(e for e in store.events if e["what"] == "decided")
    last["date_ms"] += DAY
    last["limit_ms"] += DAY
    with pytest.raises(ReadOnlyError, match="NOT_AS_DECIDED"):
        r.judge(plan, store)
    last["how"] = r.EARLIER
    report, _ = r.judge(plan, store)
    assert report["word"] == p.JUDGED_NOT
    assert len(report["data_not_good_enough"]) == 1
    assert "that the rows of its own check" in report["data_not_good_enough"][0]


@pytest.mark.parametrize(("steps", "word_given"), [(24, True), (25, False)])
def test_24_steps_pass_and_25_do_not(
    steps: int, word_given: bool, tmp_path: Path, market_rows: Mapping[str, p.Rows]
) -> None:
    length = 100 * DAY
    exchange = r.Exchange(S - p.WARM_UP, 250)
    plan = r.Plan(S, S + length, r.SYNTHETIC_MINIMUMS, "S", "c", synthetic=True)
    held = at(market_rows, S + length, last=S + length)
    # A stretch in which one coin is held by an account all the time.
    trade = next(
        t for t in held.books[p.THIRTY].trades if t.out - t.entry > 8 * DAY
    )  # fmt: skip
    first = trade.entry + DAY
    for n in range(steps):
        exchange.quarters[trade.coin].pop(first + n * QUARTER)
    for n in (99, 100, 129, 130):
        said = r.day(tmp_path, plan, S + n * DAY + 3 * HOUR, exchange)
    assert said["status"] == "DECIDED"
    report, _ = r.judge(plan, d.read(tmp_path, "S"))
    assert len(report["missing_steps_with_a_trade"]) == steps
    assert (report["word"] != p.JUDGED_NOT) is word_given
    assert len(report["lines"]) == 7
    assert (report["data_not_good_enough"] == []) is word_given


def test_an_entry_that_comes_back_changes_which_steps_count(
    market_rows: Mapping[str, p.Rows],
) -> None:
    held = at(market_rows, S + 100 * DAY)
    trade = max(held.books[p.THIRTY].trades, key=lambda t: t.out - t.entry)
    first = trade.entry + DAY
    gap = without(market_rows, first, first + 25 * QUARTER)
    rows = dict(market_rows) | {trade.coin: gap[trade.coin]}
    lost = without(rows, trade.entry, trade.entry + QUARTER)
    missed = dict(rows) | {trade.coin: lost[trade.coin]}
    found = []
    for one in (missed, rows):
        state = at(one, S + 100 * DAY)
        store = d.Store()
        for coin in p.COINS:
            store.rows[coin, "15m"] = {int(x[0]): "" for x in one[coin].quarters}
        # The 10-day account holds the same trade: every step still counts once.
        trades = [
            t
            for book in state.books.values()
            for t in book.trades
            if t.coin == trade.coin and t.entry in (trade.entry, first)
        ]
        steps = d.missing_steps(store, trades, S, S + 100 * DAY)
        found.append((len(trades), len(steps)))
    assert found == [(0, 0), (2, 25)]


@pytest.mark.parametrize("filled", [True, False])
def test_a_warm_up_candle_that_was_missing_at_the_start(
    filled: bool, tmp_path: Path
) -> None:
    """The start and the trial stay, whether it comes later or never."""
    exchange = r.Exchange(S - p.WARM_UP, 150 + 60)
    plan = r.Plan(S, S + 60 * DAY, r.SYNTHETIC_MINIMUMS, "S", "c", synthetic=True)
    kept = exchange.hours[BTC].pop(S - 7 * HOUR)
    for n in (1, 2):
        r.day(tmp_path, plan, S + n * DAY + 3 * HOUR, exchange)
    if filled:
        exchange.hours[BTC][S - 7 * HOUR] = kept
    for n in (59, 89, 90):
        said = r.day(tmp_path, plan, S + n * DAY + 3 * HOUR, exchange)
    assert said["status"] == "DECIDED" and said["start"] == "2027-01-01T00:00:00Z"
    store = d.read(tmp_path, "S")
    report, state = r.judge(plan, store)
    assert report["word"] != p.JUDGED_NOT and report["gaps"] == (
        []
        if filled
        else [
            {"coin": BTC, "kind": "1h", "from": "2026-12-31 17:00", "rows": 1,
             "state": "provisional"}
        ]
    )  # fmt: skip
    if filled:  # as if it had never been missing
        rows = r.Exchange(S - p.WARM_UP, 150 + 60)
        other = d.Store()
        run = d.Run(S)
        d.ask(other, run, d.all_missing(other, S - p.WARM_UP, plan.end), rows)
        d.save(tmp_path / "other", other, run, "S")
        assert r.tables(state) == r.tables(r.state_at(plan, other, plan.end))


@pytest.mark.parametrize("comes", [None, 25, 45])
def test_an_unresolved_payment_that_would_be_a_stop(
    comes: int | None, whole: p.State, tmp_path: Path
) -> None:
    """Reading 17. SYNTHETIC: a payment so large that the account stops by it. While it
    is missing the record shows no stop and says that none is excluded. It comes while
    the stop's own date is still ahead, or after it, or never."""
    exchange = r.Exchange(S - p.WARM_UP, 150 + 60)
    plan = r.Plan(S, S + 60 * DAY, r.SYNTHETIC_MINIMUMS, "S", "c", synthetic=True)
    trade, paid = next(
        (t, at_)
        for t in whole.books[p.THIRTY].trades
        for at_ in range(S + 8 * DAY, S + 12 * DAY, 8 * HOUR)
        if t.entry + DAY < at_ < t.out - DAY
    )
    rate = "3" if trade.side == bl.LONG else "-3"
    del exchange.funding[trade.coin][paid]
    january = [S + k * 8 * HOUR for k in range(93)]
    files = Archive({(trade.coin, "2027-01"): january})

    def run(*days: int) -> dict[str, Any]:
        for n in days:
            now = S + n * DAY + 3 * HOUR
            status = r.day(tmp_path, plan, now, exchange, files=files)
        return status

    stop = paid // DAY * DAY + DAY
    status = run(20, 22)
    assert status["safety_stop"] is None
    assert f"a stop is not excluded: {trade.coin}" in r.line_of(status)
    if comes is not None:
        exchange.funding[trade.coin][paid] = (str(paid), rate)
        status = run(comes)
        assert status["safety_stop"]["day"] == bf.stamp(stop - DAY)[:10]
    status = run(46, 89, 90)
    assert status["status"] == "DECIDED"
    last = r.decision(d.read(tmp_path, "S"))
    assert last is not None
    report, _ = r.judge(plan, d.read(tmp_path, "S"))
    if comes == 25:
        assert (last.limit, last.how) == (stop, r.STOP)
        assert report["data_not_good_enough"] == []
        return
    assert last.how == (r.LAST_DAY if comes is None else r.EARLIER)
    assert report["word"] == p.JUDGED_NOT
    (fault,) = report["data_not_good_enough"]
    assert ("differ from the archive" in fault) is (comes is None)


def test_a_computer_that_was_off_for_longer_than_30_days(tmp_path: Path) -> None:
    """What was not there on the date of the last check cannot be told any more."""
    exchange = r.Exchange(S - p.WARM_UP, 150 + 60)
    plan = r.Plan(S, S + 60 * DAY, r.SYNTHETIC_MINIMUMS, "S", "c", synthetic=True)
    for n in (20, 95):
        said = r.day(tmp_path, plan, S + n * DAY + 3 * HOUR, exchange)
    assert said["status"] == "DECIDED"
    report, _ = r.judge(plan, d.read(tmp_path, "S"))
    assert report["word"] == p.JUDGED_NOT
    first = report["data_not_good_enough"][0]
    assert first.startswith("BTCUSDT 15m from 2027-01-21 02:00: ")
    late = [x for x in report["data_not_good_enough"] if x.endswith("not there")]
    assert len(late) == 3 * len(p.COINS)


def test_an_end_entered_after_the_date_does_not_count_for_it() -> None:
    store, ended = even(), S + DAY
    for kind in d.KINDS:
        for time in [x for x in store.rows[BTC, kind] if x >= ended]:
            del store.rows[BTC, kind][time], store.received[BTC, kind][time]
    then = d.rows_as_of(store, S, S + 3 * DAY, CHECK)
    assert len(then.unanswered) == 192 + 48 + 6
    for entered, gone in ((CHECK + DAY - 1, {BTC: ended}), (CHECK + DAY, {})):
        store.gone = {BTC: ended}
        store.events = [
            {"what": "gone", "coin": BTC, "end_ms": ended, "at_ms": entered}
        ]
        then = d.rows_as_of(store, S, S + 3 * DAY, CHECK)
        assert bool(then.unanswered) is not bool(gone) and then.store.gone == gone
        assert then.same is bool(gone)


def test_a_judgement_before_any_check_is_refused(
    tmp_path: Path, two_months: r.Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    story = Story(tmp_path, two_months, monkeypatch, None, None)
    story.run(1, 2)
    with pytest.raises(ReadOnlyError, match="TOO_EARLY"):
        r.judge(story.plan, d.read(tmp_path, "S"))


def test_a_warm_up_without_enough_candles_is_seen(
    market_rows: Mapping[str, p.Rows],
) -> None:
    whole = p.market_of(market_rows, S, S + DAY, True)
    assert p.not_set_up(whole, S) == []
    one = market_rows["XRPUSDT"]
    for days, lacking in ((9, []), (8, ["XRPUSDT"])):  # 54 and 48 candles of 4 hours
        rows = dict(market_rows) | {
            "XRPUSDT": replace(one, hours=[x for x in one.hours
                                           if int(x[0]) >= S - days * DAY])
        }  # fmt: skip
        assert p.not_set_up(p.market_of(rows, S, S + DAY, True), S) == lacking


# ---- freeze and start --------------------------------------------------------------------------


def comment(path: Path, what: str, body: str, created: str) -> Path:
    path.write_text(
        json.dumps(
            {
                "html_url": "https://github.com/AnjanaKavinda/"
                "crypto-trading-ai-agent-platform/issues/516#issuecomment-1",
                "body": f"{r.MARKER.format(what)}\n{body}",
                "created_at": created,
            }
        )
    )
    return path


def frozen(folder: Path, now: str) -> str:
    yes = r.Yes("a", 0, "b")
    facts = r.freeze_facts("c0de", r.SYNTHETIC_MINIMUMS, "", "", yes, bf.ms(now))
    raw = r._bytes(facts)
    folder.mkdir(exist_ok=True)
    (folder / r.FREEZE).write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def begin(folder: Path, sha: str, created: str, now: str, **more: Any) -> Any:
    yes = r.read_yes(
        comment(folder / "yes", "start", f"yes, {sha}", created), "start", sha
    )
    exchange = r.Exchange(bf.ms("2026-08-01"), 170)
    rows = {
        coin: p.Rows(
            [x for x in exchange.quarters[coin].values()],
            [x for x in exchange.hours[coin].values()],
            [(at, D(x[1])) for at, x in exchange.funding[coin].items()],
        )
        for coin in p.COINS
    }
    given = {"commit": "c0de", "warm": lambda: rows, "clock": None} | more
    return r.begin(
        folder, yes, given["commit"], sha, bf.ms(now), given["warm"], given["clock"]
    )


@pytest.mark.parametrize(
    ("created", "now", "start"),
    [
        ("2026-12-30T10:00:00Z", "2026-12-30T12:00", "2027-01-01"),
        ("2027-01-05T10:00:00Z", "2027-01-05T12:00", "2027-01-06"),
        ("2027-01-05T00:00:00Z", "2027-01-05T00:01", "2027-01-06"),
    ],
)
def test_the_start_is_the_first_midnight_after_the_yes(
    created: str, now: str, start: str, tmp_path: Path
) -> None:
    sha = frozen(tmp_path, "2026-12-29")
    digest, begins, ends = begin(tmp_path, sha, created, now)
    assert begins == bf.ms(start) and ends == p.end_of(begins)
    plan = r.plan_of(tmp_path, digest, "c0de")
    assert (plan.start, plan.end) == (begins, ends)
    assert plan.minimums == r.SYNTHETIC_MINIMUMS
    store = d.read(tmp_path, digest)
    times = store.rows[BTC, "15m"]
    assert min(times) == begins - 150 * DAY and max(times) < bf.ms(now)
    with pytest.raises(ReadOnlyError, match="OTHER_CODE"):
        r.plan_of(tmp_path, digest, "another")
    with pytest.raises(ReadOnlyError, match="WRONG_RECORD"):
        r.plan_of(tmp_path, "0" * 64, "c0de")
    with pytest.raises(ReadOnlyError, match="STARTED_BEFORE"):
        begin(tmp_path, sha, created, now)


@pytest.mark.parametrize(
    ("created", "now", "why"),
    [
        ("2027-01-05T10:00:00Z", "2027-01-06T00:00", "NEEDS_A_NEW_YES"),
        ("2026-12-28T10:00:00Z", "2026-12-30T00:00", "older than the freeze"),
    ],
)
def test_a_late_start_and_an_old_yes_are_refused(
    created: str, now: str, why: str, tmp_path: Path
) -> None:
    sha = frozen(tmp_path, "2026-12-29")
    with pytest.raises(ReadOnlyError, match=why):
        begin(tmp_path, sha, created, now)
    assert not (tmp_path / r.START).exists() and not (tmp_path / d.RUNS).exists()


def test_a_start_whose_copy_ends_after_midnight_is_refused(tmp_path: Path) -> None:
    sha, created = frozen(tmp_path, "2026-12-29"), "2027-01-05T10:00:00Z"
    midnight = bf.ms("2027-01-06")
    with pytest.raises(ReadOnlyError, match="NEEDS_A_NEW_YES"):
        begin(tmp_path, sha, created, "2027-01-05T23:59", clock=lambda: midnight)
    assert not (tmp_path / r.START).exists() and not (tmp_path / d.RUNS).exists()
    begin(tmp_path, sha, created, "2027-01-05T23:59", clock=lambda: midnight - 1)


def test_a_yes_is_that_of_its_own_step(tmp_path: Path) -> None:
    when = "2026-12-30T10:00:00Z"
    path = comment(tmp_path / "yes", "start", "names abc", when)
    assert r.read_yes(path, "start", "abc").created == bf.ms("2026-12-30T10:00")
    path.write_text(path.read_text(), encoding="utf-16")  # as PowerShell saves it
    assert r.read_yes(path, "start", "abc").address.endswith("#issuecomment-1")
    for what, name in (("freeze", "abc"), ("start", "abd")):
        with pytest.raises(ReadOnlyError, match="WRONG_APPROVAL"):
            r.read_yes(path, what, name)
    comment(path, "start-2", "names abc", when)
    with pytest.raises(ReadOnlyError, match="WRONG_APPROVAL"):
        r.read_yes(path, "start", "abc")
    path.write_text("yes")
    with pytest.raises(ReadOnlyError, match="WRONG_APPROVAL"):
        r.read_yes(path, "start", "abc")
    with pytest.raises(ReadOnlyError, match="NEEDS_A_YES"):
        r.read_yes(None, "start", "abc")


def test_the_texts_are_the_approved_ones() -> None:
    folder = Path("docs/research/data")
    r.library.require(folder, r.TEXTS)
    text = (folder / "broad-signal-t1-paper.md").read_text("utf-8")
    assert "third issue" in text and "at least 1.5" in text


# ---- the check on the old years -----------------------------------------------------------------


@pytest.fixture(scope="module")
def old_study(tmp_path_factory: pytest.TempPathFactory) -> tuple[Any, Path, str]:
    """SYNTHETIC: the closed study's own program on made-up prices, and its lists."""
    market = old.synthetic_markets()[old.SEVEN]
    account = old.Account(old.SEVEN, market, old.SYNTHETIC_MINIMUMS, lambda text: None)
    for row in (old.CUT, "2a"):
        account.replay(row)
    folder = tmp_path_factory.mktemp("old")
    hashes = {}
    for name in old.LISTS:
        raw = getattr(account, name).data()
        file = f"t1-ideas-{old.SEVEN}-{name}.csv.gz"
        (folder / file).write_bytes(raw)
        hashes[file] = hashlib.sha256(raw).hexdigest()
    return market, folder, result_of(folder, hashes)


def result_of(folder: Path, hashes: Mapping[str, str]) -> str:
    raw = json.dumps({"tables": hashes}).encode()
    (folder / f"{old.REPORT}.json").write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def test_the_old_study_is_repeated_line_by_line(
    old_study: tuple[Any, Path, str], tmp_path: Path
) -> None:
    market, folder, sha = old_study
    end = max(t.time(len(t)) for t in (market.tape(c, "15m") for c in p.COINS))
    minimums = {c: old.SYNTHETIC_MINIMUMS[c] for c in p.COINS}

    def accounts(last: int = end, **more: Any) -> p.Accounts:
        limits = replace(market.limits, end=end)
        return p.Accounts(replace(market, limits=limits), minimums | more, last)

    mine = accounts()
    assert mine.trades.count > 100
    assert r.first_difference(mine, folder, sha) == r.SAME
    said = r.first_difference(accounts(end - 9 * DAY), folder, sha)
    assert said.startswith("not the same: 10 days, trades")
    coarse = r.Minimums(D(5), D("0.01"), D("0.01"))
    said = r.first_difference(accounts(BTCUSDT=coarse), folder, sha)
    assert said.startswith("not the same") and not any(
        t["after_costs_1x"] in said for t in csv_of(mine.trades.data())
    )
    with pytest.raises(ReadOnlyError, match="WRONG_LISTS"):
        r.first_difference(mine, folder)  # made-up lists are not the posted ones


def csv_of(raw: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(gzip.decompress(raw).decode())))
