"""``all-hours-paper-record-v1`` (#516), what may be shown. ALL DATA SYNTHETIC: no result
about any market."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_all_hours_paper_516 as paper
import test_all_hours_rounds_516 as told
from trading_platform_api.research import all_hours_compare as compare
from trading_platform_api.research import all_hours_counted as counted
from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import all_hours_record as record
from trading_platform_api.research import all_hours_rounds as rounds
from trading_platform_api.research import all_hours_shown as shown
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.all_hours_shown import AFTER, PENDING, Known, Shown
from trading_platform_api.research.broad_data import DAY_MS, QUARTER
from trading_platform_api.research.broad_hand import OVER_BOOK, OVER_RISK, TRADED
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
S, END, FAR = paper.S, paper.END, paper.FAR
FACTS = {
    "record_id": ah.RECORD_ID,
    "start": rec._iso_ms(S),
    "end": rec._iso_ms(FAR),
    "stopped_at": None,
    "above_the_sentences": record.ABOVE,
    "sentences_on_old_years": record.SENTENCES,
}


STORE = told.data.Store()
STORE.warm_up(
    record._copy(paper.rows_with(7), S - rec.WARM_UP_DAYS * DAY_MS, END + QUARTER)
)


def saved(folder: Path, state: ah.State) -> counted.Counted:
    """SYNTHETIC: as if every signal had been heard in its own round."""
    signals, marks = {}, {}
    for one in state.accounts["A"].answers:
        member, coin, side, now = one.key
        name = ah.name_of(one.key)
        signals[name] = rounds.desk._signal(member, coin, side, now) | {
            "data_complete_at": rec._iso_ms(now + 5000),
            "about": {"entry_price": "SYNTHETIC"},
            "likely_reason": "SYNTHETIC",
        }
        marks[name] = {
            "mark": "in time",
            "saved_at": rec._iso_ms(now + 90_000),
            "own_round": True,
        }
    answers = {
        key: [(rec._parse(signals[key[1]]["entry_at"]) + QUARTER + 60_000, one)]
        for key, one in rounds.answers_of(state).items()
    }
    program: Any = SimpleNamespace(
        state=state,
        clock=lambda: state.end + 60_000,
        terms=SimpleNamespace(start=S),
        saved=SimpleNamespace(
            signals=signals, marks=marks, answers=answers, gone=set(),
            pages={name: {"signal_close": "SYNTHETIC"} for name in signals},
            store=STORE,
        ),
    )  # fmt: skip
    counted.write(folder, FACTS, program)
    return counted.read(folder)


@pytest.fixture(scope="module")
def whole() -> ah.State:
    return paper.state(paper.rows_with(7))


@pytest.fixture(scope="module")
def all_of_it(tmp_path_factory: pytest.TempPathFactory, whole: ah.State) -> Any:
    return saved(tmp_path_factory.mktemp("counted"), whole)


def of(key: ah.Key) -> shown.Protected:
    return shown.Protected(ah.name_of(key), key[1], key[2], key[3] + ah.ENTRY_DELAY)


def everything(one: Shown) -> str:
    """All that may leave the filter. Of a held message only the sender knows."""
    sent = [(m.name, m.at, m.body) for m in one.messages() if not m.held]
    return json.dumps(
        [one.head(), one.accounts(), one.months(), one.more_less(), one.signals(), sent]
    )


def protected_in(state: ah.State, at_least: int = 20) -> list[ah.Key]:
    """Day trades of the hand view that later signals and earlier months surround."""
    return [
        k
        for k, t in state.accounts["B"].trades.items()
        if t.entry > S + at_least * DAY_MS
    ]


# ---- the file ---------------------------------------------------------------------------------


def test_the_file_gives_back_the_accounts_unchanged(
    whole: ah.State, all_of_it: counted.Counted
) -> None:
    for name, account in whole.accounts.items():
        back = all_of_it.accounts[name]
        assert back.answers == account.answers and back.days == account.days
        assert back.value == account.value
        assert back.own_money.trades == account.own_money.trades
        assert back.own_money.highest == account.own_money.highest
        assert back.own_money.nothing_left is account.own_money.nothing_left is False
        assert list(back.plan.members) == list(account.plan.members)
        assert back.plan.clock == account.plan.clock
        assert (back.start, back.last, back.end) == (S, FAR, END)


def test_a_file_that_is_not_whole_is_refused(tmp_path: Path, whole: ah.State) -> None:
    with pytest.raises(ReadOnlyError, match="NOT_COUNTED"):
        counted.read(tmp_path)
    saved(tmp_path, whole)
    path = tmp_path / counted.COUNTED
    path.write_bytes(path.read_bytes()[:-200])
    with pytest.raises(ReadOnlyError, match="BROKEN"):
        counted.read(tmp_path)


def test_the_program_writes_it_and_the_filter_reads_it(tmp_path: Path) -> None:
    told.started(tmp_path)
    noon = told.DAY2 + 12 * told.HOUR_MS
    world = told.World(noon - 10 * told.MINUTE)
    told.serve(tmp_path, world, noon + 5 * told.MINUTE)
    first = Shown(counted.read(tmp_path), Known((), noon))
    new = [m for m in first.messages() if m.stage == shown.NEW]
    assert new and all(m.signal_id.endswith("T12:00:00Z") for m in new)
    assert new[0].body and new[0].body["about"]["entry_price"]
    assert all(x["state"] == PENDING for x in new[0].body["accounts"].values())
    assert not any(
        m.stage == shown.ANSWERED and m.signal_id == new[0].signal_id
        for m in first.messages()
    )
    told.serve(tmp_path, world, noon + 40 * told.MINUTE)
    now = Shown(counted.read(tmp_path), Known((), noon + told.HALF))
    answered = [m for m in now.messages() if m.signal_id == new[0].signal_id]
    assert [m.stage for m in answered] == [shown.NEW, shown.ANSWERED]
    assert now.head()["order_minimums_read_on"]
    old = [m for m in now.messages() if m.signal_id.endswith("T06:00:00Z")]
    assert old and shown.NEW not in {m.stage for m in old}
    assert {m.body["begins_with"] for m in old if m.body} == {"rebuilt"}


def test_a_new_signal_is_there_before_the_accounts_and_a_first_answer_stays(
    tmp_path: Path,
) -> None:
    noon = told.DAY2 + 12 * told.HOUR_MS
    world = told.World(noon)
    world.hidden["BNBUSDT", "15m", noon + QUARTER] = noon + 3 * told.HOUR_MS
    one = told.program(tmp_path, world, noon - told.HOUR_MS)
    seen: list[tuple[int, int]] = []

    def publish(program: rounds.Program) -> None:
        seen.append((len(program.saved.marks), len(program.saved.answers)))
        counted.write(tmp_path, FACTS, program)

    one.publish = publish
    told.round_at(one, world, noon - told.HALF + told.MINUTE)
    seen.clear()
    told.round_at(one, world, noon + told.MINUTE)
    assert len(seen) == 2 and seen[0][0] == seen[1][0] > 0  # the signals at once
    for minutes in (31, 181):
        told.round_at(one, world, noon + minutes * told.MINUTE)
    name = f"r2-1h:BNBUSDT:long:{rec._iso_ms(noon)}"
    screen = Shown(counted.read(tmp_path), Known((), noon + 3 * told.HOUR_MS))
    row = next(x for x in screen.signals() if x["signal_id"] == name)["accounts"]["A"]
    assert row["taken"] is True and row["first_answer"]["taken"] is False
    stages = [m.stage for m in screen.messages() if m.signal_id == name]
    assert stages == [shown.NEW, shown.ANSWERED, shown.CORRECTED]


# ---- with nothing to hide ------------------------------------------------------------------------


def test_with_nothing_protected_everything_is_there(
    whole: ah.State, all_of_it: counted.Counted
) -> None:
    one = Shown(all_of_it, Known((), END))
    text = everything(one)
    assert AFTER not in text and PENDING not in json.dumps(one.signals())
    accounts, months = one.accounts(), one.months()
    for name, account in whole.accounts.items():
        told_ = accounts[name]
        ended = [t for t in account.trades.values() if not t.is_open]
        assert told_["partial"] is False and told_["ended_trades"] == len(ended)
        assert told_["value_usdt"]["value"] == rec._usdt(account.value)
        assert told_["open_trades"]["value"] == len(account.open_trades)
    for side in "AB":
        of_months = sum(
            D(row["result_usdt"][side] or 0)
            for month in months for row in month["rows"]["all"].values()
        )  # fmt: skip
        assert abs(of_months - D(accounts[side]["ended_result_usdt"])) < D("0.2")
        assert (
            sum(row["ended"][side] for m in months for row in m["rows"]["all"].values())
            == accounts[side]["ended_trades"]
        )
    whole_ = compare.more_less(
        whole.accounts["D"], whole.accounts["C"], (S, whole.accounts["C"].end)
    )
    more = one.more_less()["value"][0]
    assert more["whole_usdt"] == rec._usdt(whole_.whole)
    assert more["not_counted_yet"] == len(whole_.waiting)
    assert more["signals"] == {"whole": len(whole_.differences), **whole_.counts}
    assert more["signals"]["whole"] == sum(whole_.counts.values()) > 0
    assert not any(m.held for m in one.messages())
    names = [m.name for m in one.messages()]
    assert len(names) == len(set(names))


# ---- the rule --------------------------------------------------------------------------------------


def other_ends(state: ah.State, since: int, coin: str, kind: str) -> ah.State:
    """SYNTHETIC: another world after the protected entry, in what must stay hidden."""
    accounts = {}
    for name, account in state.accounts.items():
        donor = next(t for t in account.trades.values() if t.coin == coin)
        answers = []
        for one in account.answers:
            later = one.key[1] == coin and one.entry >= since
            trade = one.trade
            if later and one.what in (TRADED, *REFUSALS):
                if kind == "none":
                    one = replace(one, what=ah.OPEN_ALREADY, trade=None)
                else:
                    entry = one.entry
                    out = entry + QUARTER if kind != "open" else state.end
                    gross = D(300) if kind == "rise" else D(-300)
                    trade = replace(
                        donor, side=one.key[2], now=one.key[3], entry=entry, out=out,
                        gross=gross, is_open=kind == "open", marks=(),
                    )  # fmt: skip
                    one = replace(one, what=TRADED, trade=trade, held=())
            elif trade and trade.coin == coin and trade.out >= since:
                gross = D(300) if kind == "rise" else D(-300)
                trade = replace(
                    trade, gross=gross, is_open=kind == "open",
                    out=since if kind != "open" else state.end,
                )  # fmt: skip
                one = replace(one, trade=trade)
            elif one.entry >= since and one.what in (OVER_RISK, OVER_BOOK):
                one = replace(one, what=OVER_RISK if kind == "rise" else OVER_BOOK)
            answers.append(one)
        days = [
            (
                at,
                value
                if at <= since
                else {"rise": D(2000), "fall": D(400)}.get(kind, value),
            )
            for at, value in account.days
        ]
        if not any(
            a.key[1] == coin
            and (a.entry >= since and a.what != b.what or a.trade != b.trade)
            for a, b in zip(answers, account.answers, strict=True)
        ):  # it never heard one: nothing of it may change
            accounts[name] = replace(account, answers=answers)
            continue
        own = ah.OwnMoney(
            {a.key for a in answers if a.trade and kind == "fall"}, [], D(3), kind == "fall"
        )  # fmt: skip
        accounts[name] = replace(account, answers=answers, days=days, own_money=own)
    return replace(state, accounts=accounts)


REFUSALS = (OVER_RISK, OVER_BOOK, ah.OPEN_ALREADY)


@pytest.mark.parametrize("which", [0, 5, -1])
def test_what_becomes_of_the_hidden_trade_changes_no_byte(
    tmp_path: Path, whole: ah.State, which: int
) -> None:
    key = protected_in(whole, 0 if which == 0 else 12)[which]
    trade, known = of(key), Known((of(key),), END)
    texts = set()
    held = set()
    for kind in ("rise", "fall", "open", "none"):
        state = other_ends(whole, trade.entry, trade.coin, kind)
        one = Shown(saved(tmp_path, state), known)
        texts.add(everything(one))
        held.add(sum(m.held for m in one.messages()))
    assert len(texts) == 1
    assert len(held) > 1  # the worlds do differ


@pytest.mark.parametrize("kind", ["rise", "fall"])
def test_the_counts_of_d_less_c_are_hidden_with_its_figures(
    tmp_path: Path, whole: ah.State, kind: str
) -> None:
    trade = of(next(k for k in protected_in(whole, 12) if k[0] == "t1-4h"))
    counted_ = saved(tmp_path, other_ends(whole, trade.entry, trade.coin, kind))
    # Without the protection they stand there, and they are not those of before.
    before = compare.more_less(whole.accounts["D"], whole.accounts["C"], (S, whole.end))
    block = Shown(counted_, Known((), END)).more_less()["value"][0]
    assert block["signals"] != {"whole": len(before.differences), **before.counts}
    hidden = Shown(counted_, Known((trade,), END))
    assert hidden.more_less() == {"value": None, "reason": AFTER}
    # Nor anywhere else, under this or another name.
    text = everything(hidden)
    assert '"only D"' not in text and '"only C"' not in text


def edited(
    all_of_it: counted.Counted,
    name: str,
    change: Callable[[ah.Answer], ah.Answer],
    **more: Any,
) -> counted.Counted:
    account = all_of_it.accounts[name]
    found = replace(account, answers=[change(a) for a in account.answers], **more)
    return replace(all_of_it, accounts={**all_of_it.accounts, name: found})


def test_a_wick_that_stops_the_trade_shows_nowhere_in_its_coin(
    tmp_path: Path, whole: ah.State
) -> None:
    """Counted anew from other candles: the stop is hit at once, the signals stay."""
    key = protected_in(whole, 12)[3]
    trade = whole.accounts["B"].trades[key]
    known = Known((of(key),), END)
    rows = paper.rows_with(7)
    at = trade.entry + QUARTER
    wick = [
        (q[0], q[1], q[2] if key[2] > 0 else str(D(q[2]) * 2),
         str(D(q[3]) / 2) if key[2] > 0 else q[3], *q[4:])
        if int(q[0]) == at else q
        for q in rows[key[1]].quarters
    ]  # fmt: skip
    rows[key[1]] = replace(rows[key[1]], quarters=wick)
    other = paper.state(rows)
    now = other.accounts["B"].trades[key]
    assert not now.is_open and now.out < trade.out and now.net() != trade.net()
    seen = []
    for state in (whole, other):
        one = Shown(saved(tmp_path, state), known)
        accounts = {
            k: {x: y for x, y in v.items() if not x.startswith("ended_")}
            for k, v in one.accounts().items()
        }
        rows_of_coin = [x for x in one.signals() if x["coin"] == key[1]]
        early = [m for m in one.months() if not m["partial"]]
        messages = [
            (m.name, m.body) for m in one.messages() if key[1] in m.name and not m.held
        ]
        seen.append(json.dumps([one.head(), accounts, rows_of_coin, early, messages]))
    assert seen[0] == seen[1]


def test_which_fields_are_hidden(whole: ah.State, all_of_it: counted.Counted) -> None:
    key = next(k for k in protected_in(whole, 12) if k[0] == "t1-4h")
    open_, one = (
        Shown(all_of_it, Known((), END)),
        Shown(all_of_it, Known((of(key),), END)),
    )
    since = of(key).entry
    assert one.head()["held_back_coins"] == [key[1]]
    for name, account in one.accounts().items():
        assert account["partial"] is True
        for field in ("value_usdt", "largest_fall_usdt", "open_trades", "own_money",
                      "days_at_75_percent", "no_new_trades_from", "unresolved"):  # fmt: skip
            assert account[field] == {"value": None, "reason": AFTER}
        trades = whole.accounts[name].trades.values()
        assert account["ended_trades"] == sum(
            not t.is_open and (t.coin != key[1] or t.out < since) for t in trades
        )
    assert one.more_less() == {"value": None, "reason": AFTER}
    before = {x["signal_id"]: x for x in open_.signals()}
    for row in one.signals():
        now, name = rec._parse(row["signal_at"]), row["signal_id"]
        if row["coin"] == key[1] and now + ah.ENTRY_DELAY >= since:
            assert all(x == {"state": AFTER} for x in row["accounts"].values())
            later = now > key[3]
            assert row["figures"] == (AFTER if later else None)
            for field in ("page", "about", "likely_reason"):
                assert (row[field] is None) is later
        elif row["coin"] != key[1]:
            assert row["figures"] is None and row["page"]
            assert [x["state"] for x in row["accounts"].values()] == [
                x["state"] for x in before[name]["accounts"].values()
            ]
    for month, full in zip(one.months(), open_.months(), strict=True):
        assert month["partial"] is (rec._parse(month["until"]) > since)
        if month["partial"]:
            assert month["more"] == {"value": None, "reason": AFTER}
    waiting = sum(sum(m["after_your_note"]["all"].values()) for m in one.months())
    assert waiting == sum(
        k[1] == key[1] and a.entry >= since
        for k, a in ((a.key, a) for a in whole.accounts["A"].answers)
    )


def test_a_trade_of_r2_hides_nothing_of_c_and_d(
    whole: ah.State, all_of_it: counted.Counted
) -> None:
    c = whole.accounts["C"]
    key = next(
        k for k in reversed(protected_in(whole))
        if not any(a.key[1] == k[1] and a.entry >= of(k).entry for a in c.answers)
        and not any(t.coin == k[1] and t.out >= of(k).entry for t in c.trades.values())
    )  # fmt: skip
    # D still holds an older trade in that coin; without it D has nothing to hide.
    assert Shown(all_of_it, Known((of(key),), END)).accounts()["D"]["partial"]
    without = edited(
        all_of_it, "D",
        lambda x: replace(x, what=ah.OPEN_ALREADY, trade=None)
        if x.key[1] == key[1] else x,
    )  # fmt: skip
    one = Shown(without, Known((of(key),), END))
    accounts = one.accounts()
    assert [accounts[k]["partial"] for k in "ABCD"] == [True, True, False, False]
    assert one.more_less()["value"]


def test_open_at_the_protected_entry_or_over_before_it(
    whole: ah.State, all_of_it: counted.Counted
) -> None:
    key, trade = next(
        (k, t) for k, t in whole.accounts["A"].trades.items()
        if not t.is_open and t.out % QUARTER == 0 and t.out > t.entry + QUARTER
    )  # fmt: skip
    for entry, state in ((trade.out, AFTER), (trade.out + QUARTER, "ENDED")):
        protected = shown.Protected("SYNTHETIC", key[1], 1, entry)
        one = Shown(all_of_it, Known((protected,), END))
        row = next(x for x in one.signals() if x["signal_id"] == ah.name_of(key))
        assert row["accounts"]["A"]["state"] == state
        ends = [
            m for m in one.messages()
            if m.stage == shown.ENDED and m.signal_id == ah.name_of(key)
        ]  # fmt: skip
        first = next(m for m in ends if m.ended_at == rec._iso_ms(trade.out))
        assert first.held is (state == AFTER) and (first.body is None) is first.held


def test_what_only_b_took_does_not_tell_its_end(
    all_of_it: counted.Counted, whole: ah.State
) -> None:
    """Taken in a month that was over before; ended after the protected entry."""
    border = compare.windows(S, END)[1][1]
    a, b = whole.accounts["A"], whole.accounts["B"]
    key = next(
        k for k, t in b.trades.items()
        if border - 9 * DAY_MS < k[3] < border - DAY_MS and k in a.trades
    )  # fmt: skip
    left = edited(
        all_of_it, "A",
        lambda x: replace(x, what=OVER_RISK, trade=None, size=D(100), risk=D(5))
        if x.key == key else x,
    )  # fmt: skip
    protected = shown.Protected("SYNTHETIC", key[1], 1, border + QUARTER)
    days = tuple((day, D(1)) for day in range(S // DAY_MS, END // DAY_MS))
    found = set()
    for gross in (D(300), D(-300)):
        now = edited(
            left, "B",
            lambda x, gross=gross: replace(
                x, trade=replace(x.trade, out=border + DAY_MS, is_open=False, gross=gross, marks=days)
            )
            if x.key == key and x.trade else x,
        )  # fmt: skip
        one = Shown(now, Known((protected,), END))
        a_, b_ = now.accounts["A"], now.accounts["B"]
        window = compare.windows(S, END)[1]
        # The day values are not those of the edited trades, so without the check.
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(compare, "SMALL", D(10**6))
            told_ = one._more(a_, b_, window, (S, END))
        assert ah.name_of(key) in {x["signal_id"] for x in told_["only_b"]}
        assert told_["complete"] is None
        found.add(json.dumps(told_["only_b"]))
    assert len(found) == 1


def test_a_limit_is_named_only_while_nothing_is_protected(
    whole: ah.State, all_of_it: counted.Counted
) -> None:
    key = protected_in(whole, 12)[0]
    one = next(
        a for a in whole.accounts["A"].answers
        if a.what in (OVER_RISK, OVER_BOOK) and a.key[1] != key[1]
    )  # fmt: skip
    for known, reason in ((), one.what), ((of(key),), shown.LIMIT):
        screen = Shown(all_of_it, Known(known, END))
        row = next(x for x in screen.signals() if x["signal_id"] == ah.name_of(one.key))
        said = row["accounts"]["A"]
        assert said["reason"] == reason and "held" not in said
        assert (said["size_usdt"] is None) is (reason == shown.LIMIT)
        text = everything(screen)
        assert (OVER_RISK in text or OVER_BOOK in text) is (reason != shown.LIMIT)


def test_what_the_api_has_not_looked_at_is_not_known_yet(
    whole: ah.State, all_of_it: counted.Counted
) -> None:
    last = max(a.entry for a in whole.accounts["B"].answers if a.by_day)
    names = {ah.name_of(a.key) for a in whole.accounts["A"].answers if a.entry == last}
    for seen, state in ((last + QUARTER - 1, PENDING), (last + QUARTER, "")):
        one = Shown(all_of_it, Known((), seen))
        rows = [x for x in one.signals() if x["signal_id"] in names]
        states = {x["state"] for row in rows for x in row["accounts"].values()}
        assert (states == {PENDING}) is (state == PENDING)
        assert (AFTER in everything(one)) is False
        answered = {m.signal_id for m in one.messages() if m.stage == shown.ANSWERED}
        assert answered.isdisjoint(names) is (state == PENDING)
        assert bool(one.head()["held_back_coins"]) is (state == PENDING)


def test_a_stop_after_the_protected_entry_is_not_named(
    tmp_path: Path, whole: ah.State
) -> None:
    key = next(k for k in protected_in(whole, 12) if k[0] == "t1-4h")
    since = of(key).entry
    a = whole.accounts["A"]
    for stop, named in ((since - DAY_MS, True), (since + DAY_MS, False)):
        answers = [
            replace(x, what=ah.NO_MORE, trade=None, held=()) if x.entry >= stop else x
            for x in a.answers
        ]
        stopped = replace(a, answers=answers, no_more_from=stop)
        now = saved(tmp_path, replace(whole, accounts={**whole.accounts, "A": stopped}))
        one = Shown(now, Known((of(key),), END))
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(compare, "SMALL", D(10**6))
            months = one.months()
        for part in (one.signals(), months, [m.body for m in one.messages()]):
            assert (ah.NO_MORE in json.dumps(part)) is named
        assert any(m["part"] for m in months) is named
        assert rec._iso_ms(since + DAY_MS) not in json.dumps(
            [m["part"] for m in months]
        )


def test_two_protected_trades_in_one_coin_count_from_the_first(
    whole: ah.State, all_of_it: counted.Counted
) -> None:
    keys = [k for k in protected_in(whole, 5) if k[1] == "BTCUSDT"]
    first, last = of(keys[0]), of(keys[-1])
    assert first.entry < last.entry
    both = Shown(all_of_it, Known((last, first), END)).signals()
    assert both == Shown(all_of_it, Known((first,), END)).signals()
    # The later one not looked at so far changes nothing either; alone it is not known.
    looked = last.entry + QUARTER - 1
    unsure = Shown(all_of_it, Known((first,), looked)).signals()
    assert [x for x in both if x["coin"] == "BTCUSDT"] == [
        x for x in unsure if x["coin"] == "BTCUSDT"
    ]
    one = Shown(all_of_it, Known((last,), first.entry))
    states = {
        rec._parse(x["entry_at"]) >= last.entry: x["accounts"]["A"]["state"]
        for x in one.signals()
        if x["coin"] == "BTCUSDT" and rec._parse(x["entry_at"]) >= first.entry
    }
    assert states == {True: AFTER, False: PENDING}


def test_a_month_counts_the_trades_without_a_payment(
    whole: ah.State, all_of_it: counted.Counted
) -> None:
    ended = [k for k, t in whole.accounts["B"].trades.items() if not t.is_open][:3]
    now = all_of_it
    for key, beside in zip(ended, ([], ["x"], ["x"]), strict=True):
        name = ah.name_of(key)
        said = {"payments_missing": ["x"], "of_these_beside_their_hour": beside}
        told_ = json.loads(json.dumps(now.signals[name]["told"]))
        told_["B"][rounds.UNPAID] = {"now": said}
        now = with_signal(now, name, told=told_)
        row = next(
            x for x in Shown(now, Known((), END)).signals() if x["signal_id"] == name
        )
        assert row["accounts"]["B"]["of_these_beside_their_hour"] == beside
    counts = [
        m["more"]["value"]["ended_trades_with_a_payment_missing"]
        for m in Shown(now, Known((), END)).months()
    ]
    assert sum(x["B"]["never_given"] for x in counts) == 1
    assert sum(x["B"]["beside_its_hour"] for x in counts) == 2
    assert not any(sum(x["A"].values()) for x in counts)


# ---- the messages ------------------------------------------------------------------------------------


def with_signal(all_of_it: counted.Counted, name: str, **more: Any) -> counted.Counted:
    row = {**all_of_it.signals[name], **more}
    return replace(all_of_it, signals={**all_of_it.signals, name: row})


def test_new_only_in_its_own_round_and_the_others_say_what_they_are(
    all_of_it: counted.Counted,
) -> None:
    name = next(iter(all_of_it.signals))
    for mark, own, new, begins in (
        ("in time", True, True, None),
        ("unknown", True, True, None),
        ("unknown", False, False, None),
        ("late", True, False, "late"),
        ("rebuilt", False, False, "rebuilt"),
    ):
        one = Shown(
            with_signal(all_of_it, name, mark=mark, own_round=own), Known((), END)
        )
        mine = [m for m in one.messages() if m.signal_id == name]
        assert (shown.NEW in {m.stage for m in mine}) is new
        assert {m.body["begins_with"] for m in mine if m.body} == {begins}
        assert {m.body["time_not_proven"] for m in mine if m.body} == {
            mark == "unknown"
        }
    one = Shown(with_signal(all_of_it, name, gone=True), Known((), END))
    assert not [m for m in one.messages() if m.signal_id == name]


def test_no_answer_goes_out_before_all_accounts_have_one(
    all_of_it: counted.Counted,
) -> None:
    name = next(n for n in all_of_it.signals if n.startswith("t1-4h"))
    told_ = {k: v for k, v in all_of_it.signals[name]["told"].items() if k != "D"}
    one = Shown(with_signal(all_of_it, name, told=told_), Known((), END))
    assert [m.stage for m in one.messages() if m.signal_id == name] == [shown.NEW]


def test_the_new_message_has_its_own_sentences_and_no_sum(
    all_of_it: counted.Counted,
) -> None:
    messages = Shown(all_of_it, Known((), END)).messages()
    said = {
        m.signal_id.split(":")[0]: m.body["on_old_years"]
        for m in messages if m.stage == shown.NEW and m.body
    }  # fmt: skip
    lines = record.SENTENCES
    assert said == {
        "t1-4h": [lines["T1"], lines["D"]],
        "r2-1h": [lines["R2"]],
        "t3-4h": [lines["T3"]],
    }
    for m in messages:
        assert m.body and m.body["notice"] == shown.NOTICE
        if m.stage != shown.ENDED:
            assert "result" not in json.dumps({**m.body, "on_old_years": None})


def test_one_message_for_each_different_end(
    whole: ah.State, all_of_it: counted.Counted
) -> None:
    ends: dict[str, dict[int, set[str]]] = {}
    for name, account in whole.accounts.items():
        for key, trade in account.trades.items():
            if not trade.is_open:
                by = ends.setdefault(ah.name_of(key), {})
                by.setdefault(trade.out, set()).add(name)
    found: dict[str, dict[int, set[str]]] = {}
    for m in Shown(all_of_it, Known((), END)).messages():
        if m.stage == shown.ENDED and m.body and m.ended_at:
            found.setdefault(m.signal_id, {})[rec._parse(m.ended_at)] = set(
                m.body["accounts"]
            )
    assert found == ends
    assert any(len(by) > 1 for by in ends.values())


def test_a_correction_only_if_taken_turned(
    whole: ah.State, all_of_it: counted.Counted
) -> None:
    key = protected_in(whole, 12)[0]
    name = ah.name_of(key)
    before = json.loads(json.dumps(all_of_it.signals[name]["told"]))
    entry = before["B"][rounds.ENTRY]
    for taken, known, corrected in (
        (True, (), []), (False, (), [False]), (False, (of(key),), [True]),
    ):  # fmt: skip
        entry["first"] = {**entry["now"], "taken": taken, "entry_price": "1"}
        one = Shown(with_signal(all_of_it, name, told=before), Known(known, END))
        mine = [m for m in one.messages() if m.signal_id == name]
        assert [m.held for m in mine if m.stage == shown.CORRECTED] == corrected
        row = next(x for x in one.signals() if x["signal_id"] == name)
        if not known:
            assert row["accounts"]["B"]["first_answer"]["entry_price"] == "1"


def test_this_records_line_in_a_joined_message() -> None:
    taken = {"state": "OPEN", "taken": True}
    left = {"state": "NOT_TAKEN", "taken": False, "reason": "R"}
    hidden, waits = {"state": AFTER}, {"state": PENDING}
    assert shown.line_of({"A": taken, "B": left, "C": taken, "D": taken}) == (
        "24-hour record: taken in A, C, D; not taken in B: R"
    )
    assert (
        shown.line_of({"A": hidden, "B": hidden}) == "24-hour record: after your note"
    )
    assert shown.line_of({"A": hidden, "B": left, "C": waits, "D": waits}) == (
        "24-hour record: not taken in B: R; after your note in A; not known yet in C, D"
    )
