"""``all-hours-paper-record-v1`` (#516), the accounts and their comparison. ALL DATA
SYNTHETIC: no result about any market."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
import test_hand_paper_record_516 as made
from trading_platform_api.research import all_hours_compare as compare
from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_hand as bh
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.broad_data import DAY_MS, QUARTER
from trading_platform_api.research.broad_trades import FEE, STRESS, in_owner_hours
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
S = made.START_MS
DAYS = 40
END = S + DAYS * DAY_MS + 5 * QUARTER  # inside a day
FAR = S + 700 * DAY_MS
Rows = dict[str, rec.CoinRows]


def rows_with(seed: int) -> Rows:
    return made.coin_rows(made.make_rows(made.at_day(DAYS, 120), seed))


def state(rows: Rows, end: int = END, last: int = FAR, **more: Any) -> ah.State:
    return ah.state_of(rows, made.FROZEN, more.pop("start", S), last, end, **more)


def changed(rows: Rows, when: Callable[[int], bool], what: str) -> Rows:
    """SYNTHETIC: the rows of such times left out, or with other prices."""

    def one(row: tuple[str, ...]) -> tuple[str, ...]:
        if what == "other" and when(int(row[0])):
            return (row[0], *(str(int(p) * 3) for p in row[1:5]), *row[5:])
        return row

    return {
        coin: replace(
            r,
            quarters=[one(q) for q in r.quarters if what != "out" or not when(int(q[0]))],
            hours=[one(h) for h in r.hours if what != "out" or not when(int(h[0]))],
            funding=[
                (at, rate * 9 if what == "other" and when(at) else rate)
                for at, rate in r.funding
            ],
        )
        for coin, r in rows.items()
    }  # fmt: skip


@pytest.fixture(scope="module")
def rows() -> Rows:
    return rows_with(7)


@pytest.fixture(scope="module")
def whole(rows: Rows) -> ah.State:
    return state(rows)


# ---- the texts and the clock ---------------------------------------------------------------


def test_the_approved_texts_are_here_unchanged() -> None:
    library.require(library.TEXTS_FOLDER, ah.TEXTS)
    text = (library.TEXTS_FOLDER / "broad-signal-all-hours.md").read_text("utf-8")
    assert "third issue" in text and "**No day-hours copy.**" in text


@pytest.mark.parametrize(
    ("hour", "his"),
    [("02:00", 0), ("03:00", 1), ("16:00", 1), ("17:00", 0), ("18:00", 0)],
)
def test_the_table_of_section_2(hour: str, his: int) -> None:
    now = S + int(hour[:2]) * HOUR_MS  # 07:30, 08:30, 21:30, 22:30, 23:30 in Colombo
    assert (ah.HIS_HOURS.outside(now, now + QUARTER) is None) == bool(his)
    assert ah.is_day_signal(now, now + QUARTER) == bool(his)
    assert ah.ALL_HOURS.outside(now, now + QUARTER) is None


# ---- account B is the running record's own hand view ------------------------------------------


@pytest.mark.parametrize("seed", [7, 8, 9])
def test_with_his_hours_every_trade_and_reason_is_the_hand_views(seed: int) -> None:
    rows = rows_with(seed)
    for some in (rows, changed(rows, lambda at: at // QUARTER % 11 == 3, "out")):
        b = state(some, only=("B",))
        account = b.accounts["B"]
        members = account.plan.members
        found = bh.HandView(b.tools, open_at_end=True).run(list(members.values()))
        names = {member.name: key for key, member in members.items()}
        theirs = [
            ((names[o.member], o.enter.coin, o.enter.side, o.now), o.what)
            for o in found.outcomes
        ]
        assert [(a.key, a.what) for a in account.answers] == theirs
        assert list(account.trades.values()) == found.trades
        assert len(found.trades) > 20
        assert len({what for _, what in theirs}) >= 5


def test_b_is_the_running_records_group(rows: Rows) -> None:
    end = S + DAYS * DAY_MS
    group = rec.hand_replay(rows, made.FROZEN, end).group.trades
    mine = state(rows, end, only=("B",)).accounts["B"].trades.values()
    assert [replace(t, market=D(0)) for t in group] == list(mine)


def test_no_account_changes_another(rows: Rows, whole: ah.State) -> None:
    for key, account in whole.accounts.items():
        assert state(rows, only=(key,)).accounts[key] == account


# ---- all hours ----------------------------------------------------------------------------------


def test_all_hours_takes_night_signals_and_ends_at_any_hour(whole: ah.State) -> None:
    for key in "ACD":
        trades = whole.accounts[key].trades
        assert any(not ah.is_day_signal(t.now, t.entry) for t in trades.values())
        assert not {bh.SIGNAL_OUTSIDE, bh.ENTRY_OUTSIDE} & {
            a.what for a in whole.accounts[key].answers
        }
    member = whole.accounts["C"].plan.members["t1-4h"]
    crossed = [t for t in whole.accounts["D"].trades.values() if t.why == "own exit"]
    for t in crossed:
        first = next(at for at in member.said.leaves[t.coin, t.side] if at > t.now)
        assert t.out == t.due == first + QUARTER
    assert any(not in_owner_hours(t.out) for t in crossed)


def test_after_a_missing_price_it_ends_at_the_next_open_at_any_hour(
    rows: Rows, whole: ah.State
) -> None:
    trade = next(
        t
        for t in whole.accounts["C"].trades.values()
        if t.why == "own exit" and not in_owner_hours(t.out + 2 * QUARTER)
    )
    gap = range(trade.out, trade.out + 2 * QUARTER)
    holes = dict(rows)
    one = rows[trade.coin]
    holes[trade.coin] = replace(
        one, quarters=[q for q in one.quarters if int(q[0]) not in gap]
    )
    later = state(holes, only=("C",)).accounts["C"].trades
    now = later["t1-4h", trade.coin, trade.side, trade.now]
    assert (now.due, now.out, now.why) == (
        trade.out,
        trade.out + 2 * QUARTER,
        trade.why,
    )


def test_c_and_d_differ_by_the_limit_alone(whole: ah.State) -> None:
    c, d = (whole.accounts[key] for key in "CD")
    assert [a.key for a in c.answers] == [a.key for a in d.answers]
    assert all(t.out - t.entry <= 240 * HOUR_MS for t in c.trades.values())
    assert any(t.out - t.entry == 240 * HOUR_MS for t in c.trades.values())
    assert any(t.out - t.entry > 240 * HOUR_MS for t in d.trades.values())


# ---- the edges ------------------------------------------------------------------------------------


def test_the_candle_that_closes_at_s_counts_and_none_before(rows: Rows) -> None:
    said = state(rows, only=("A",)).accounts["A"].plan.members["t1-4h"].said.enters
    first = next(now for now, _ in said if now > S and now % DAY_MS == 0)
    keys = [a.key for a in state(rows, start=first, only=("A",)).accounts["A"].answers]
    assert min(key[3] for key in keys) == first


def test_the_last_entry_is_settled_by_the_entry_time_alone(rows: Rows) -> None:
    last = S + 34 * DAY_MS
    found = state(rows, last=last)
    assert found.end == last
    hours = {"t1-4h": 240, "r2-1h": 24, "t3-4h": 48}
    for key, account in found.accounts.items():
        late = 0
        for a in account.answers:
            limit = 720 if key in "CD" else hours[a.key[0]]
            over = a.entry + limit * HOUR_MS >= last
            if account.plan.clock.outside(a.key[3], a.entry) is None:
                assert (a.what == bh.TOO_LATE) == over
                late += over
            else:
                assert a.what in (bh.SIGNAL_OUTSIDE, bh.ENTRY_OUTSIDE)
        assert late > 0
        assert not account.open_trades  # each could end by its own rules
    assert not any(one.unresolved for one in found.accounts.values())


def test_a_limit_that_ends_after_e_by_15_minutes_is_too_late(rows: Rows) -> None:
    c = state(rows, only=("A",)).accounts["A"]
    now = next(
        a.key[3]
        for a in c.answers
        if a.key[0] == "t1-4h" and a.key[3] > S and a.key[3] % DAY_MS == 0
    )
    for last, late in ((now + 10 * DAY_MS, True), (now + 11 * DAY_MS, False)):
        for a in state(rows, last=last, only=("A",)).accounts["A"].answers:
            if a.key[0] == "t1-4h" and a.key[3] == now:
                assert (a.what == bh.TOO_LATE) is late


def test_when_a_trade_counts_as_open(whole: ah.State) -> None:
    """A stop inside the candle that starts at that moment has not happened yet; a
    trade that ends at a midnight is still in that day's value."""
    some = next(iter(whole.accounts["A"].trades.values()))
    entry, noon = S + QUARTER, S + DAY_MS // 2 + QUARTER
    stopped = replace(some, entry=entry, out=noon, free=noon + QUARTER)
    timed = replace(some, entry=entry, out=noon, free=noon)
    assert ah._open_at(stopped, noon) and not ah._open_at(timed, noon)
    assert ah._open_at(timed, entry) and not ah._open_at(timed, entry - QUARTER)
    midnight = S + DAY_MS
    at_night = replace(some, entry=entry, out=midnight, free=midnight + QUARTER)
    assert ah._open_at(at_night, midnight)
    assert not ah._open_at(replace(at_night, out=midnight - QUARTER), midnight)


def test_nothing_after_a_moment_changes_what_was_there(
    rows: Rows, whole: ah.State
) -> None:
    for end in (S + 17 * DAY_MS, S + 23 * DAY_MS + 41 * QUARTER):
        then = state(rows, end)
        assert then == replace(
            state(changed(rows, lambda at, end=end: at >= end, "other"), end),
            tools=then.tools,
        )
        for key, account in then.accounts.items():
            later = whole.accounts[key]
            for before, after in zip(account.answers, later.answers, strict=False):
                assert (before.key, before.what) == (after.key, after.what)
                assert before.held == after.held
                if before.trade and not before.trade.is_open:
                    assert before.trade == after.trade
            assert account.days == later.days[: len(account.days)]


def test_no_price_at_or_after_the_end_is_used(rows: Rows) -> None:
    last = S + 34 * DAY_MS
    other = changed(rows, lambda at: at >= last, "other")
    one, two = state(rows, last=last), state(other, last=last)
    assert one.accounts == two.accounts


def test_what_cannot_end_before_e_is_unresolved_and_never_zero(rows: Rows) -> None:
    last, gone = S + 52 * DAY_MS, S + 21 * DAY_MS + 5 * HOUR_MS
    holes = changed(rows, lambda at: at >= gone, "out")
    found = state(holes, last, last)
    assert found.end == last
    assert all(one.unresolved for one in found.accounts.values())
    a, b = found.accounts["A"], found.accounts["B"]
    pair = compare.rows_of(a, b, (S, last))
    assert set(pair.unresolved) == {*a.open_trades, *b.open_trades}
    assert not pair.complete
    c, d = found.accounts["C"], found.accounts["D"]
    more = compare.more_less(d, c, (S, last))
    assert more.provisional
    assert not set(more.waiting) & more.differences.keys()
    assert {*c.unresolved, *d.unresolved} == set(more.waiting)


# ---- the accounts' own safety rules -----------------------------------------------------------------


def test_at_zero_an_account_takes_no_new_trade_for_good(
    rows: Rows, whole: ah.State, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = whole.accounts["A"]
    day = 15
    real = ah._values

    def poor(trades: Any, start: int, end: int) -> list[tuple[int, Decimal]]:
        """SYNTHETIC: the value is zero at one day's end only."""
        return [
            (at, D(0) if at == S + day * DAY_MS else value)
            for at, value in real(trades, start, end)
        ]

    monkeypatch.setattr(ah, "_values", poor)
    now = state(rows, only=("A",)).accounts["A"]
    stop = S + day * DAY_MS
    assert now.no_more_from == stop and before.no_more_from is None
    for old, new in zip(before.answers, now.answers, strict=True):
        assert new.what == ah.NO_MORE if new.entry >= stop else new == old
    assert any(t.out > stop for t in now.trades.values())  # followed to their end


def test_the_75_percent_mark_is_a_warning_against_earlier_days(
    whole: ah.State,
) -> None:
    values = [D(1000), D(750), D("750.01"), D(1200), D(901), D(900), D(100), D(90)]
    days = [(S + (k + 1) * DAY_MS, value) for k, value in enumerate(values)]
    account = replace(whole.accounts["A"], days=days)
    assert account.marks == [days[1][0], days[5][0], days[6][0], days[7][0]]
    assert account.mark_spells == [(days[1][0], 1), (days[5][0], 3)]
    assert account.largest_fall(days[4][0]) == D(299)
    assert account.largest_fall(days[6][0]) == D(1100)
    assert replace(account, days=[(S + DAY_MS, D(750))]).marks == [S + DAY_MS]


def test_more_than_his_own_money(rows: Rows, monkeypatch: pytest.MonkeyPatch) -> None:
    """A book of 150 USDT, so that a loss brings the positions above the value."""
    monkeypatch.setattr(ah, "BOOK", D(150))
    monkeypatch.setattr(rec, "BOOK", D(150))
    found = state(rows, only=("A", "B"))
    flagged = 0
    for account in found.accounts.values():
        trades = account.trades
        asked = {at for at, _ in account.days} | {
            a.entry
            for a in account.answers
            if account.plan.key == "A" or ah.is_day_signal(a.key[3], a.entry)
        }
        highest, moments, names = D(0), [], set()
        for at in sorted(asked):
            value, size, still = D(150), D(0), []
            midnight = at % DAY_MS == 0
            for key, t in trades.items():
                if t.entry > at:
                    continue
                if (t.out < at) if midnight else (t.free <= at):
                    value += t.net()
                    continue
                close = D(
                    next(
                        q[4] for q in rows[t.coin].quarters if int(q[0]) == at - QUARTER
                    )
                )
                leg = t.legs[0]
                value += t.side * leg.quantity * (close - leg.price_in)
                for settled, rate in rows[t.coin].funding:
                    if t.entry < settled < at:
                        opened = next(
                            q[1] for q in rows[t.coin].quarters if int(q[0]) == settled
                        )
                        value -= t.side * rate * leg.quantity * D(opened)
                value -= STRESS * t.cost_in
                size += t.size
                still.append(key)
            if still:
                highest = max(highest, size / value)
            if size > value:
                moments.append(at)
                names |= set(still)
        assert account.own_money.moments == moments
        assert account.own_money.trades == names
        assert account.own_money.highest is not None
        assert abs(account.own_money.highest - highest) < D("1e-12")
        flagged += len(names)
    assert flagged > 0


def test_a_days_value_is_the_same_in_both_ways_of_counting(whole: ah.State) -> None:
    for account in whole.accounts.values():
        for at, value in account.days:
            total = ah.BOOK
            for t in account.trades.values():
                if t.entry < at:
                    ended = not ah._open_at(t, at)
                    total += t.net() if ended else ah.value_at(whole.tools, t, at)
            assert abs(total - value) < compare.SMALL


# ---- A beside B ---------------------------------------------------------------------------------------


def test_every_signal_stands_in_one_row_and_every_account_adds_up(
    whole: ah.State,
) -> None:
    a, b = whole.accounts["A"], whole.accounts["B"]
    parts = compare.windows(S, whole.end)
    assert [w[0] for w in parts] == [
        int(datetime(2027, month, day, tzinfo=UTC).timestamp() * 1000)
        for month, day in ((2, 28), (3, 1), (4, 1))
    ]
    pairs = [compare.rows_of(a, b, window) for window in parts]
    one = compare.rows_of(a, b, (S, whole.end))
    assert one.complete
    for name in compare.ROWS:
        assert one.rows[compare.ALL][name].signals > 0, name
        for member in (*a.plan.members, compare.ALL):
            row = one.rows[member][name]
            assert row.signals == sum(p.rows[member][name].signals for p in pairs)
            for key in "AB":
                assert row.ended[key] == sum(
                    p.rows[member][name].ended[key] for p in pairs
                )
        total = one.rows[compare.ALL][name]
        assert total.signals == sum(one.rows[m][name].signals for m in a.plan.members)
    assert sum(r.signals for r in one.rows[compare.ALL].values()) == len(a.answers)
    assert one.rows[compare.ALL][compare.NIGHT].ended["B"] == 0
    for key, account in (("A", a), ("B", b)):
        rows = one.rows[compare.ALL].values()
        assert abs(sum(r.net[key] for r in rows) - one.changes[key].ended) < D("1e-15")
        assert abs(one.changes[key].total - (account.value - 1000)) < D("1e-15")
        assert abs(
            sum(p.changes[key].total for p in pairs) - one.changes[key].total
        ) < D("1e-15")
        ended = [t for t in account.trades.values() if not t.is_open]
        charges = one.charges[key]
        sides = sum(t.size + t.legs[0].quantity * t.legs[0].price_out for t in ended)
        assert abs(charges.fees - STRESS * FEE * sides) < D("1e-15")
        paid = STRESS * sum(t.cost_in + t.cost_out for t in ended)
        assert abs(charges.fees + charges.slippage - paid) < D("1e-15")
        assert charges.funding == sum(t.funding for t in ended)
        assert one.falls[key] == account.largest_fall(whole.end)


def test_a_trade_that_ends_at_a_midnight_is_booked_after_it(
    rows: Rows, whole: ah.State
) -> None:
    key, trade, at = next(
        (key, t, at)
        for key, t in whole.accounts["B"].trades.items()
        for at in range(S + DAY_MS, whole.end, DAY_MS)
        if t.side > 0 and t.entry < at - HOUR_MS and at + HOUR_MS < t.out
    )
    one = rows[trade.coin]
    deep = {  # SYNTHETIC: the candle that starts at that midnight reaches the stop
        trade.coin: replace(
            one,
            quarters=[
                (*q[:3], "1", *q[4:]) if int(q[0]) == at else q for q in one.quarters
            ],
        )
    }
    found = state(rows | deep)
    b = found.accounts["B"]
    assert (b.trades[key].out, b.trades[key].why) == (at, "stop")
    before, after = (
        compare.rows_of(found.accounts["A"], b, window)
        for window in ((S, at), (at, found.end))
    )
    late = [k for k, t in b.trades.items() if not t.is_open and t.out >= at]
    assert key in late
    count = [sum(r.ended["B"] for r in p.rows["all"].values()) for p in (before, after)]
    assert count[1] == len(late)
    assert sum(count) == sum(not t.is_open for t in b.trades.values())
    assert before.changes["B"].open_after == after.changes["B"].open_before != 0


def test_after_a_stop_a_trade_keeps_the_part_of_its_signal(whole: ah.State) -> None:
    a, b = whole.accounts["A"], whole.accounts["B"]
    assert compare.parts(a, b) == [(S, whole.end)]
    stop = S + 20 * DAY_MS
    a = replace(  # SYNTHETIC: A takes no new trades from then on
        a,
        no_more_from=stop,
        answers=[
            replace(one, what=ah.NO_MORE, trade=None, held=())
            if one.entry >= stop
            else one
            for one in a.answers
        ],
    )
    a = replace(a, days=ah._values(list(a.trades.values()), S, whole.end))
    b = replace(b, no_more_from=stop + 3 * DAY_MS)  # only the first one cuts
    both, after = compare.parts(a, b)
    assert (both, after) == ((S, stop), (stop, whole.end))
    assert compare.parts(b, a) == [both, after]
    one = compare.rows_of(a, b, (S, whole.end))
    for name, account in (("A", a), ("B", b)):
        nets = []
        for part in (both, after):
            mine = [
                t
                for t in account.trades.values()
                if part[0] <= t.now < part[1] and not t.is_open
            ]
            pairs = [
                compare.rows_of(a, b, window, part)
                for window in compare.windows(S, whole.end)
            ]
            rows = [row for p in pairs for row in p.rows["all"].values()]
            assert sum(r.ended[name] for r in rows) == len(mine)
            net = sum(r.net[name] for r in rows)
            assert abs(net - sum(t.net() for t in mine)) < compare.SMALL
            nets.append(sum(p.changes[name].total for p in pairs))
            fees = sum(p.charges[name].fees for p in pairs)
            whole_part = compare.rows_of(a, b, (S, whole.end), part)
            assert abs(fees - whole_part.charges[name].fees) < compare.SMALL
            for p in pairs:
                assert all(part[0] <= o.key[3] < part[1] for o in p.only_b)
        assert abs(sum(nets) - one.changes[name].total) < compare.SMALL
    late = compare.rows_of(a, b, (stop, whole.end), both)
    assert any(r.ended["A"] for r in late.rows["all"].values())  # taken before it
    last = compare.rows_of(a, b, (S, whole.end), after)
    assert not any(r.ended["A"] for r in last.rows["all"].values())
    assert last.changes["A"].total == 0


def test_an_account_that_does_not_add_up_is_refused(whole: ah.State) -> None:
    a = whole.accounts["A"]
    days = [(at, value + D("0.01")) for at, value in a.days]
    with pytest.raises(ReadOnlyError, match="DOES_NOT_ADD_UP"):
        compare.change_of(replace(a, days=days), (S, S + 9 * DAY_MS))


# ---- displaced by a night trade -------------------------------------------------------------------------

NIGHT, DAY = S + 20 * HOUR_MS, S + 28 * HOUR_MS  # closes; the second is in his hours


def fake(
    whole: ah.State, coin: str, side: int, now: int, size: int, risk: int
) -> tuple[ah.Key, bh.HandTrade]:
    """SYNTHETIC: a trade that is open for five days."""
    some = next(iter(whole.accounts["A"].trades.values()))
    entry = now + QUARTER
    trade = replace(
        some, coin=coin, side=side, now=now, entry=entry, size=D(size), risk=D(risk),
        out=entry + 5 * DAY_MS, free=entry + 5 * DAY_MS, is_open=False,
    )  # fmt: skip
    return ("t1-4h", coin, side, now), trade


@pytest.mark.parametrize(
    ("what", "ours", "theirs", "expected"),
    [
        # The night trade on SOL and a day trade that B holds too: the night was it.
        (bh.OVER_RISK, [("SOL", NIGHT, 5), ("XRP", DAY - HOUR_MS, 12)], ["XRP"], True),
        # The day trade is A's alone, and without it the signal would have fitted too.
        (bh.OVER_RISK, [("SOL", NIGHT, 5), ("XRP", DAY - HOUR_MS, 12)], [], False),
        # A's own day trade is there, but it was not needed for the limit.
        (bh.OVER_RISK, [("SOL", NIGHT, 16), ("XRP", DAY - HOUR_MS, 1)], [], True),
        # Without the night trade the limit is still broken.
        (bh.OVER_RISK, [("SOL", NIGHT, 1), ("XRP", DAY - HOUR_MS, 18)], ["XRP"], False),
        # No limit and no place: another reason is never "displaced".
        (bh.NO_ATR, [("SOL", NIGHT, 16)], [], False),
    ],
)
def test_displaced_only_where_the_record_proves_it(
    whole: ah.State,
    what: str,
    ours: list[tuple[str, int, int]],
    theirs: list[str],
    expected: bool,
) -> None:
    held = dict(fake(whole, coin, 1, now, 100, risk) for coin, now, risk in ours)
    answers = [ah.Answer(k, k[3] + QUARTER, bh.TRADED, t) for k, t in held.items()]
    a = replace(whole.accounts["A"], answers=answers)
    b = replace(a, answers=[one for one in answers if one.key[1] in theirs])
    signal = ah.Answer(
        ("r2-1h", "BTC", 1, DAY), DAY + QUARTER, what, None, D(100), D(5), tuple(held)
    )
    assert compare.displaced(signal, a, b) is expected


def test_a_day_trade_that_b_no_longer_holds_is_as_one_it_never_took(
    whole: ah.State,
) -> None:
    night, day = (
        fake(whole, coin, 1, now, 100, risk)
        for coin, now, risk in (("SOL", NIGHT, 5), ("XRP", DAY - HOUR_MS, 12))
    )
    signal = ah.Answer(
        ("r2-1h", "BTC", 1, DAY), DAY + QUARTER, bh.OVER_RISK, None, D(100), D(5),
        (night[0], day[0]),
    )  # fmt: skip
    a = replace(
        whole.accounts["A"],
        answers=[ah.Answer(k, t.entry, bh.TRADED, t) for k, t in (night, day)],
    )
    for free, expected in ((DAY + QUARTER, False), (DAY + 2 * QUARTER, True)):
        ended = replace(day[1], out=free, free=free)
        b = replace(a, answers=[ah.Answer(day[0], ended.entry, bh.TRADED, ended)])
        assert compare.displaced(signal, a, b) is expected


def test_a_place_held_by_a_night_trade_is_displaced(whole: ah.State) -> None:
    for now, expected in ((NIGHT, True), (DAY - HOUR_MS, False)):
        key, trade = fake(whole, "BTC", -1, now, 100, 5)
        a = replace(
            whole.accounts["A"],
            answers=[ah.Answer(key, trade.entry, bh.TRADED, trade)],
        )
        for member, same in (("t1-4h", True), ("t3-4h", False)):
            signal = ah.Answer(
                (member, "BTC", 1, DAY), DAY + QUARTER, bh.OPEN_ALREADY, held=(key,)
            )
            assert compare.displaced(signal, a, a) is (expected and same)


def test_what_only_b_took_names_as_reason_and_open_trades(whole: ah.State) -> None:
    a, b = whole.accounts["A"], whole.accounts["B"]
    only = compare.rows_of(a, b, (S, whole.end)).only_b
    assert only and any(one.displaced for one in only)
    answers = {one.key: one for one in a.answers}
    for one in only:
        entry = one.key[3] + QUARTER
        assert one.reason == answers[one.key].what
        assert set(one.held) == {
            key for key, t in a.trades.items() if t.entry < entry < t.free
        } | {k for k in one.held if a.trades[k].entry == entry}
        trade = b.trades[one.key]
        assert one.net == (None if trade.is_open else trade.net())


# ---- 30 days less 10 days ----------------------------------------------------------------------------------


def test_more_less_adds_up_and_takes_out_positive_ones_only(whole: ah.State) -> None:
    c, d = whole.accounts["C"], whole.accounts["D"]
    found = compare.more_less(d, c, (S, whole.end))
    assert abs(sum(found.parts.values()) - found.whole) < D("1e-15")
    ours, theirs = d.trades, c.trades
    assert found.counts == {
        "both": len([k for k in found.differences if k in ours and k in theirs]),
        "only D": len([k for k in found.differences if k not in theirs]),
        "only C": len([k for k in found.differences if k not in ours]),
    }
    assert found.counts["both"] and found.counts["only C"]
    for key, value in found.differences.items():
        zero = D(0)
        mine = ours[key].net() if key in ours else zero
        base = theirs[key].net() if key in theirs else zero
        assert value == mine - base
    half = S + 20 * DAY_MS
    early, late = (
        compare.more_less(d, c, part) for part in ((S, half), (half, whole.end))
    )
    assert early.differences and late.differences
    assert early.differences | late.differences == found.differences
    assert all(key[3] < half for key in early.differences)
    assert all(key[3] >= half for key in late.differences)
    waiting = {k for k, t in (*ours.items(), *theirs.items()) if t.is_open}
    assert set(found.waiting) == waiting
    assert found.provisional == bool(waiting)
    assert len(found.largest) <= 5 and all(value > 0 for _, value in found.largest)
    smallest = min(value for _, value in found.largest)
    rest = [v for k, v in found.differences.items() if k not in dict(found.largest)]
    assert all(value <= smallest for value in rest)
    assert abs(found.without_the_largest - sum(rest)) < D("1e-15")


def test_five_positive_ones_at_the_most(whole: ah.State) -> None:
    keys = [("t1-4h", "BTCUSDT", 1, S + k * 4 * HOUR_MS) for k in range(7)]
    some = next(t for t in whole.accounts["C"].trades.values() if not t.is_open)

    def account(gross: list[int | None]) -> ah.Account:
        answers = [
            ah.Answer(k, k[3] + QUARTER, bh.OVER_BOOK)
            if g is None
            else ah.Answer(k, k[3] + QUARTER, bh.TRADED, replace(some, gross=D(g)))
            for k, g in zip(keys, gross, strict=True)
        ]
        return replace(whole.accounts["C"], answers=answers)

    found = compare.more_less(
        account([9, 1, 5, *[None] * 4]), account([2, 4, 5, *[None] * 4]), (S, END)
    )
    assert list(found.differences.values()) == [D(7), D(-3), D(0)]
    assert [key for key, _ in found.largest] == [keys[0]]
    assert found.whole == D(4) and found.without_the_largest == D(-3)
    many = compare.more_less(
        account([1, 2, 3, 4, 5, 6, 7]), account([None] * 7), (S, END)
    )
    assert [key for key, _ in many.largest] == keys[:1:-1]


def test_the_readings_quote_the_approved_texts() -> None:
    folder = library.TEXTS_FOLDER
    text = " ".join(
        (folder / name).read_text("utf-8").replace("*", "") for name in ah.TEXTS
    )
    assert [one.split(".")[0] for one in ah.READINGS] == [str(k) for k in range(1, 13)]
    for one in ah.READINGS:
        quoted = one.split('"')[1]
        assert quoted[1:] in " ".join(text.split()), quoted


# ---- names ------------------------------------------------------------------------------------------------------


def test_a_signal_has_the_running_records_name() -> None:
    key = ("t1-4h", "BTCUSDT", -1, S + 4 * HOUR_MS)
    assert ah.name_of(key) == "t1-4h:BTCUSDT:short:2027-02-28T04:00:00Z"


def test_a_t1_that_is_not_as_frozen_is_refused(whole: ah.State) -> None:
    members = dict(whole.accounts["A"].plan.members)
    with pytest.raises(ReadOnlyError, match="WRONG_MEMBERS"):
        ah.plans_of({"t1-4h": members["t1-4h"]})
    t1 = members["t1-4h"]
    members["t1-4h"] = replace(t1, column=replace(t1.column, hours=239))
    with pytest.raises(ReadOnlyError, match="NOT_AS_FROZEN"):
        ah.plans_of(members)


def test_the_times_are_checked(rows: Rows) -> None:
    for start, last, end in ((S + 1, FAR, END), (S, FAR, END + 1), (S, FAR, S)):
        with pytest.raises(ReadOnlyError, match="WRONG_TIMES"):
            state(rows, end, last, start=start)
