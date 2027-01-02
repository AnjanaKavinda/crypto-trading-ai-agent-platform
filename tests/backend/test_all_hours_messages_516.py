"""One Telegram message a signal for the running paper record and the 24-hour record
(#516, list ``all-hours``). ALL DATA SYNTHETIC; no network, no real Telegram."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import all_hours_made_up as made
import pytest
import test_all_hours_paper_516 as paper
from test_paper_messages_516 import Phone, place
from test_signal_scheduler import Clock
from trading_platform_api import all_hours_desk_api as api
from trading_platform_api import all_hours_texts as words
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import paper_messages as papers
from trading_platform_api import paper_texts as texts
from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import all_hours_rounds as rounds
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.all_hours_record import SENTENCES
from trading_platform_api.research.all_hours_shown import HELD_BACK
from trading_platform_api.research.broad_data import DAY_MS, QUARTER
from trading_platform_api.research.futures_data import HOUR_MS

__all__ = ["place"]
HALF, MINUTE = 2 * QUARTER, 60_000
BOTH = {papers.LISTS_ENV: "paper,all-hours"}


@pytest.fixture(scope="module")
def whole() -> ah.State:
    return paper.state(paper.rows_with(7))


@pytest.fixture
def folder(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Path:
    root = tmp_path_factory.mktemp("root")
    monkeypatch.setenv(api.futures_api.ROOT_ENV, str(root))
    return root / api.FOLDER


def at(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, UTC)


def phone_at(now: int, env: dict[str, str] | None = None) -> Phone:
    return Phone(env or BOTH, clock=Clock(at(now)))


def names(state: ah.State, night: bool | None = None) -> list[tuple[str, ah.Answer]]:
    return [
        (ah.name_of(one.key), one)
        for one in state.accounts["A"].answers
        if night is None or night is not ah.is_day_signal(one.key[3], one.entry)
    ]


def note(place: Path, name: str) -> None:
    mark = {"signal_id": name, "seen_in_time": True, "would_take": True}
    notes.save(place, mark | {"marked_at": "2027-03-01T08:05:00Z", "state": "ENTERED"})


def step(phone: Phone, state: ah.State, now: int, minutes: int = 2) -> list[str]:
    """The phone some minutes after the close ``now``, with a check of it."""
    return phone.at(at(now + minutes * MINUTE), made.hand(state, now))


def day_trade(state: ah.State, hours: int = 20) -> tuple[str, Any]:
    """A trade of the running record in a coin where nothing else of it is open."""
    for key, trade in state.accounts["B"].trades.items():
        same = [k for k in state.accounts["A"].trades if k[1] == key[1] and k != key]
        near = [k for k in same if abs(k[3] - key[3]) < 6 * DAY_MS]
        if key[0] == "r2-1h" and trade.out - trade.entry > hours * HOUR_MS and not near:
            return ah.name_of(key), trade
    raise AssertionError("the made-up market has none")


def titles(said: list[str]) -> list[str]:
    return [one.splitlines()[1].split(":")[0] for one in said]


# ---- one signal ----------------------------------------------------------------------------


def test_new_answer_and_end_of_a_day_signal_each_once(folder, place, whole) -> None:
    name, trade = day_trade(whole)
    close = trade.entry - made.DELAY
    phone = phone_at(close - HOUR_MS)
    made.write(folder, whole, close)
    said = [one for one in step(phone, whole, close) if name.split(":")[1] in one]
    (new,) = said
    assert new.splitlines()[1].startswith("NEW: ") and words.NOTICE in new
    assert "24-hour record: not decided yet" in new and SENTENCES["R2"] in new
    assert "Planned time limit" in new and "Paper record and 24-hour record" in new
    note(place, name)
    # The check is there, this record's round is not: the answer waits for it.
    assert not [
        o for o in step(phone, whole, close + HALF) if "ANSWER" in o or name in o
    ]
    assert (f"paper:{name}:ENTERED", "CLAIMED") not in phone.table.rows
    made.write(folder, whole, close + HALF)
    answer = "\n".join(step(phone, whole, close + HALF, 5))
    assert "ENTERED: " in answer and "The Paper record took this trade" in answer
    assert "24-hour record: taken in A, B" in answer and "LATE" not in answer
    end = trade.out + QUARTER
    end += -end % HALF
    made.write(folder, whole, end)
    (ended,) = [o for o in step(phone, whole, end) if "ENDED: " in o]
    assert "Result " in ended and "24-hour record, account A: " in ended
    assert HELD_BACK not in ended.lower() and "account B" in ended
    again = step(phone, whole, end + HALF)
    assert not [o for o in again if name.split(":")[1] in o.splitlines()[1]]
    stages = [k for k, e in phone.table.rows if e == "CLAIMED" and name in k]
    assert sorted(k.removeprefix(f"paper:{name}:") for k in stages) == [
        "ENDED",
        "ENTERED",
        "NEW",
    ]


def test_a_night_signal_is_new_and_then_says_who_took_it(folder, place, whole) -> None:
    name, one = next(
        (n, a) for n, a in names(whole, night=True) if a.taken and a.key[3] > made.S
    )
    close = one.key[3]
    phone = phone_at(close - HOUR_MS)
    made.write(folder, whole, close)
    before = made.hand(whole, close)["open"]
    for other in before:
        note(place, other)
    coin = one.key[1]
    (new,) = [o for o in step(phone, whole, close) if coin in o.splitlines()[1]]
    assert new.splitlines()[1].startswith("NEW: ") and words.OUTSIDE in new
    assert "Entry about 111.1" in new and "The rule looked at: EMA20 1.5" in new
    made.write(folder, whole, close + HALF)
    said = step(phone, whole, close + HALF, 3)
    (answer,) = [o for o in said if coin in o.splitlines()[1]]
    assert answer.splitlines()[1].startswith("ANSWER: ") and "LATE" not in answer
    assert "The Paper record did not take it: the signal came outside" in answer
    assert "24-hour record: taken in A" in answer and "In A" in answer
    assert "Time limit: " in answer


# ---- one record is late --------------------------------------------------------------------


def test_what_is_missing_is_named_and_comes_later_by_itself(
    folder, place, whole
) -> None:
    name, trade = day_trade(whole)
    close = trade.entry - made.DELAY
    phone = phone_at(close - HOUR_MS)
    made.write(folder, whole, close)
    step(phone, whole, close)
    note(place, name)
    key = f"paper:{name}:ENTERED"
    assert not step(phone, whole, close + HALF, 9)
    said = step(phone, whole, close + HALF, 11)  # 25 minutes after the entry
    (one,) = [o for o in said if "ENTERED: " in o]
    assert words.NO_ANSWER in one and (key, "SENT") in phone.table.rows
    made.write(folder, whole, close + 2 * HALF)
    said = step(phone, whole, close + 2 * HALF)
    (one,) = [o for o in said if "ANSWER: " in o and name.split(":")[1] in o]
    assert "its answer came in an earlier message" in one
    assert "24-hour record: taken in A, B" in one


def test_a_record_that_has_not_started_changes_no_message(folder, place, whole) -> None:
    _, trade = day_trade(whole)
    close = trade.entry - made.DELAY
    plain, both = (
        phone_at(close - HOUR_MS, {papers.LISTS_ENV: "paper"}),
        phone_at(close - HOUR_MS),
    )
    for now in (close, close + HALF):
        said = step(plain, whole, now)
        assert said and step(both, whole, now) == said


def test_what_is_a_day_old_comes_as_one_number(folder, place, whole) -> None:
    start = made.S + HOUR_MS
    now = made.S + 6 * DAY_MS
    phone = phone_at(start)
    for other in {n for n, _ in names(whole)}:
        note(place, other)
    made.write(folder, whole, now)
    said = step(phone, whole, now)
    # The running record tells its own late ones as it always did; the rest is one.
    own = [o for o in said if "worked out afterwards" in o]
    assert len(own) == 1 and "see the screen" in own[0]
    assert step(phone, whole, now, 3) == []


@pytest.mark.parametrize("paper_over", [True, False])
def test_with_off_a_restart_tells_nothing_and_a_correction_still_comes(
    folder, place, whole, paper_over: bool
) -> None:
    name, one = next(
        (n, a) for n, a in names(whole, night=True) if a.taken and a.key[3] > made.S
    )

    def left(answer: ah.Answer) -> ah.Answer:
        if answer.key != one.key or not answer.taken:
            return answer
        return replace(answer, trade=None, what="a trade was open")

    nowhere = replace(
        whole,
        accounts={
            account: replace(x, answers=[left(a) for a in x.answers])
            for account, x in whole.accounts.items()
        },
    )
    close, coin = one.key[3], one.key[1]
    phone = phone_at(close - HOUR_MS, BOTH | {papers.NOT_TAKEN_ENV: "off"})

    def about(state: ah.State, now: int, minutes: int = 2, **more: Any) -> list[str]:
        for other in made.hand(state, now)["open"]:
            if other not in notes.read_marks(place):
                note(place, other)
        made.write(folder, state, now, **more)
        said = step(phone, state, now, minutes)
        closed = f"Closed {texts.at(rec._iso_ms(close))}"
        return [o for o in said if coin in o.splitlines()[1] and closed in o]

    # The round of the close was late, so no NEW came; and then no account took it.
    row = (f"paper:{name}:ANSWER24", "ABANDONED")
    assert not about(nowhere, close + HALF, 12)
    assert phone.table.rows[row][2] == "OFF"
    if paper_over:  # the running record's half was closed before
        moment = at(close + HALF)
        phone.table.rows[f"paper:{name}:NOT_TAKEN", "ABANDONED"] = (moment, None, "")
    phone.start()
    assert not about(nowhere, close + 2 * DAY_MS)
    assert phone.table.rows[row][2] == "OFF"  # not in a message on late ones
    first = {
        key: [(made.S, answer)]
        for key, answer in rounds.answers_of(nowhere).items()
        if key[1:] == (name, rounds.ENTRY)
    }
    said = about(whole, close + 2 * DAY_MS + HALF, first=first)
    # Else the running record's own answer carries it.
    (fixed,) = said
    assert ("CORRECTION: " in fixed) is paper_over
    assert "24-hour record: taken in A" in fixed


@pytest.mark.parametrize("restart", [True, False])
def test_a_correction_comes_later_also_when_the_phone_kept_running(
    folder, place, whole, restart: bool
) -> None:
    name, one = next(
        (n, a) for n, a in names(whole, night=True) if a.taken and a.key[3] > made.S
    )
    left = replace(one, trade=None, what="a trade was open")
    answers = [left if a.key == one.key else a for a in whole.accounts["A"].answers]
    before = replace(
        whole,
        accounts=whole.accounts | {"A": replace(whole.accounts["A"], answers=answers)},
    )
    close = one.key[3]
    phone = phone_at(close - HOUR_MS)

    def said(state: ah.State, now: int, **more: Any) -> list[str]:
        for other in made.hand(state, now)["open"]:
            if other not in notes.read_marks(place):
                note(place, other)
        made.write(folder, state, now, **more)
        return [o for o in step(phone, state, now) if "CORRECTION: " in o]

    step_one = close + HOUR_MS
    assert not said(before, close) + said(before, step_one)
    assert f"paper:{name}:ANSWER24" in {k for k, _ in phone.table.rows}
    if restart:
        phone.start()
    key = ("A", name, rounds.ENTRY)
    first = {key: [(made.S, rounds.answers_of(before)[key])]}
    (fixed,) = said(whole, step_one + HOUR_MS, first=first)
    assert "24-hour record: taken in A" in fixed
    assert not said(whole, step_one + 2 * HOUR_MS, first=first)  # once


# ---- what must stay hidden -----------------------------------------------------------------


def test_a_held_back_end_is_remembered_and_told_nowhere(folder, place, whole) -> None:
    """A trade of A ends while the running record's trade in the coin waits for a note."""
    found = None
    for key, trade in whole.accounts["B"].trades.items():
        for other, theirs in whole.accounts["A"].trades.items():
            if (
                other[1] == key[1]
                and other != key
                and not theirs.is_open
                and other not in whole.accounts["B"].trades
                and trade.entry < theirs.out < trade.out - 6 * HOUR_MS
            ):
                found = ah.name_of(key), trade, ah.name_of(other), theirs
    assert found is not None
    own, trade, name, theirs = found
    phone = phone_at(min(trade.entry, theirs.entry) - HOUR_MS)
    now = theirs.out + QUARTER
    now += -now % HALF
    made.write(folder, whole, now)
    said = step(phone, whole, now)
    key = f"paper:{name}:END24:{rec._iso_ms(theirs.out)}"
    assert not [
        o for o in said if "24-hour record, account" in o and own.split(":")[1] in o
    ]
    assert phone.table.rows["held:" + key, "ABANDONED"][1] is None  # no text
    assert (key, "CLAIMED") not in phone.table.rows
    note(place, own)
    now += 4 * HALF
    made.write(folder, whole, now)
    late = [o for o in step(phone, whole, now) if HELD_BACK in o.lower()]
    (one,) = [o for o in late if texts.at(rec._iso_ms(theirs.out)) in o]
    assert "ENDED: " in one and "24-hour record, account A" in one
    assert (key, "SENT") in phone.table.rows


@pytest.mark.parametrize("notes_kept", [False, True])
def test_days_of_both_records_together(folder, place, whole, notes_kept: bool) -> None:
    """Every half hour of nine days: nothing twice, nothing lost, nothing hidden told."""
    start = made.S + DAY_MS
    phone = phone_at(start)
    sent: list[tuple[int, str]] = []
    until = made.S + 10 * DAY_MS
    kept: set[str] = set()
    for now in range(start + HALF, until, HALF):
        made.write(folder, whole, now)
        for name in made.hand(whole, now)["open"]:
            if notes_kept and name not in kept:
                note(place, name)
                kept.add(name)
        for minutes in (2, 12):
            sent += [(now, one) for one in step(phone, whole, now, minutes)]
    rows = phone.table.rows
    news = [k for k, e in rows if e == "CLAIMED" and k.endswith(":NEW")]
    heard = {n for n, a in names(whole) if start <= a.key[3] < until - HOUR_MS}
    assert {k.removeprefix("paper:").removesuffix(":NEW") for k in news} >= heard
    assert len(sent) == len({one for _, one in sent})
    # Every answer went out in one message with both records.
    for name in {n for n in heard if (f"paper:{n}:NEW", "SENT") in rows}:
        own = {f"paper:{name}:{s}" for s in ("ENTERED", "NOT_TAKEN", "ANSWER24")}
        claimed = [k for k, e in rows if e == "CLAIMED" and k in own]
        assert len(claimed) == 1, (name, claimed)
        assert not claimed[0].endswith("ANSWER24")
    # Every end of every account that may be shown was told once.
    for account, one in whole.accounts.items():
        for key, trade in one.trades.items():
            if key[3] < start or trade.out > until - DAY_MS or trade.is_open:
                continue
            end = f"paper:{ah.name_of(key)}:END24:{rec._iso_ms(trade.out)}"
            told = {(end, "CLAIMED"), (end, "ABANDONED")} & rows.keys()
            assert told or ("held:" + end, "ABANDONED") in rows, (account, end)
            assert told or not notes_kept, (account, end)
    if notes_kept:
        assert not [k for k, _ in rows if k.startswith("held:")]
        return
    protected = [
        (key[1], trade.entry, trade.out)
        for key, trade in whole.accounts["B"].trades.items()
    ]
    for now, text in sent:
        for coin, entry, out in protected:
            if entry + QUARTER <= now < out and coin in text.splitlines()[1]:
                assert "24-hour record, account" not in text, text
                assert "24-hour record: taken" not in text, text


# ---- settings and words --------------------------------------------------------------------


def test_the_list_needs_the_paper_list() -> None:
    chosen = papers.choices({papers.LISTS_ENV: "all-hours,gold"})
    assert chosen.lists == ("gold",) and chosen.problems == ("ALL_HOURS_NEEDS_PAPER",)
    assert papers.choices(BOTH).lists == ("paper", "all-hours")


def test_late_and_rebuilt_begin_the_message(folder, place, whole) -> None:
    name, trade = day_trade(whole)
    close = trade.entry - made.DELAY
    phone = phone_at(close - HOUR_MS)
    marks = {name: {"mark": "rebuilt", "own_round": False}}
    note(place, name)
    made.write(folder, whole, close + HALF, marks)
    (one,) = [o for o in step(phone, whole, close + HALF) if name.split(":")[1] in o]
    assert one.splitlines()[1].startswith("REBUILT: ENTERED: ")


def test_a_failure_is_told_by_its_type_alone(
    folder, place, whole, monkeypatch, caplog
) -> None:
    _, trade = day_trade(whole)
    close = trade.entry - made.DELAY
    phone = phone_at(close - HOUR_MS)
    made.write(folder, whole, close)

    def broken(*_: Any) -> None:
        raise KeyError("SECRET 123.45")

    monkeypatch.setattr(api.View, "messages", broken)
    phone.clock.now = at(close + 2 * MINUTE)
    with pytest.raises(AssertionError, match="cannot be read"):
        step(phone, whole, close)  # the running record's own message still went
    assert titles(phone.transport.sent)[0] == "NEW"
    assert "SECRET" not in caplog.text + str(phone.service.problems)


def test_the_planned_time_limit_is_that_of_the_accounts(whole) -> None:
    checked = 0
    for name, one in names(whole):
        answers = {
            k: a
            for k, x in whole.accounts.items()
            for a in x.answers
            if a.key == one.key and a.taken
        }
        for account, answer in answers.items():
            plan = whole.accounts[account].plan
            hours = plan.members[one.key[0]].column.hours
            due = rec._iso_ms(plan.clock.first(answer.entry + hours * HOUR_MS))
            said = words.planned(name)
            part = next(p for p in said.split(";") if account in p.split(" in ")[1])
            assert texts.at(due) in part
            checked += 1
    assert checked > 50


def test_the_words() -> None:
    assert words.AFTER_LINE == words.line_of({"A": {"state": "AFTER_YOUR_NOTE"}})
    one = {"state": "NOT_TAKEN", "taken": False, "reason": ah.PASSED}
    body = {"accounts": {"A": one, "B": one}, "time_not_proven": True}
    said = "\n".join(str(line) for line in words.answer_lines(body))
    assert "not taken in A, B: the price had already passed its stop level" in said
    assert "not proven" in said and words.taken_nowhere(body)


# ---- the levels ------------------------------------------------------------------------------


def test_red_only_when_the_running_record_can_take_it(folder, place, whole) -> None:
    name, trade = day_trade(whole)
    close = trade.entry - made.DELAY
    coin = name.split(":")[1].removesuffix("USDT")

    def news(phone: Phone) -> list[tuple[str, bool]]:
        firsts = [(text.split("\n")[0], on) for text, on in phone.transport.looks]
        return [one for one in firsts if f" {coin} " in one[0] and "entry" in one[0]]

    # The running record's check of this close is not there yet: it goes first, until
    # five minutes before the entry.
    phone = phone_at(close - HOUR_MS)
    made.write(folder, whole, close)
    older = made.hand(whole, close - HOUR_MS)
    phone.at(at(close + 9 * MINUTE), older)
    assert not news(phone)
    phone.at(at(close + 11 * MINUTE), dict(older))
    ((first, sound),) = news(phone)
    assert first.startswith("🔴 PAPER") and sound
    # It is there, and has no such signal: nobody asks for a note.
    phone = phone_at(close - HOUR_MS)
    last = made.hand(whole, close)
    last["signals"] = [one for one in last["signals"] if one["signal_id"] != name]
    phone.at(at(close + 2 * MINUTE), last)
    ((first, sound),) = news(phone)
    assert first.startswith("🟡 PAPER") and "· 24-hour record, entry " in first
    assert not sound and "Your mark is needed" not in phone.transport.looks[-1][0]
