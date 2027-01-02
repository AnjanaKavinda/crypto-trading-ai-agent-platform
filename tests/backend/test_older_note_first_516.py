"""The older note first, both directions (#516, additions 2 and 3 to
``mark-needed-cards-rules``). ALL DATA SYNTHETIC: made-up prices, trades and notes; no
result about any market."""

from __future__ import annotations

import copy
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from test_hand_paper_marks_516 import (
    Desk,
    app,
    docker_environment,
    later,
    note,
    raw,
    rows,
    stack,
)
from test_hand_record_desk_516 import moment
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import hand_paper_record_desk_api as desk_api
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.broad_data import QUARTER

__all__ = ["app", "docker_environment", "later", "raw", "rows", "stack"]
RESULT = notes.RESULT
EXACT = ("entry_price", "stop_price", "size_usdt", "risk_usdt")
RUNS = ("last_price", "open_result_after_entry_cost_usdt")
PAID = ("funding_so_far_usdt", "funding_counted_to")


def name_of(hour: int, coin: str = "ETHUSDT", rule: str = "r2-1h", day: int = 1) -> str:
    return f"{rule}:{coin}:long:2027-03-{day:02d}T{hour:02d}:00:00Z"


A, B, C = name_of(8, rule="t1-4h"), name_of(9), name_of(10)
SAME = name_of(8)  # another rule's signal at the same close as A
OTHER = name_of(9, "SOLUSDT")
NOW = moment(rec._parse("2027-03-01T12:01:00Z"), 0)


def traded(name: str, price: str = "77.7", **more: Any) -> dict[str, Any]:
    """A SYNTHETIC row of a taken signal; every figure holds ``price``."""
    at = name.split(":", 3)[3]
    return {
        "signal_id": name,
        "member_key": name.split(":")[0],
        "coin": name.split(":")[1],
        "side": "long",
        "signal_at": at,
        "entry_at": rec._iso_ms(rec._parse(at) + QUARTER),
        **dict.fromkeys(EXACT, price),
    } | more


def opened(name: str, price: str = "77.7") -> dict[str, Any]:
    return traded(name, price, **dict.fromkeys(RUNS, price), latest_exit_at="x")


def today(name: str, state: str, price: str = "77.7", **more: Any) -> dict[str, Any]:
    row = traded(name, price, state=state, about=None, reason=None, likely_reason=None)
    if state in ("WAITING_FOR_ENTRY", "NOT_TAKEN"):
        row |= dict.fromkeys(EXACT)
    if state == "WAITING_FOR_ENTRY":
        row["about"] = dict.fromkeys(EXACT, price)
    return row | more


def answer_of(
    still: Any = (), signals: Any = (), finished: Any = (), exits: Any = (), **more: Any
) -> dict[str, Any]:
    """As ``desk_answer`` puts it together, with the record's own positions in it."""
    return {
        "record": {
            "computed_through": "2027-03-01T00:00:00Z",
            "main_result": {
                "group": {"present_positions": [dict(one) for one in still]},
                "lines": [
                    {
                        "key": "line",
                        "present_positions": [
                            {
                                **{k: one[k] for k in ("coin", "side", "signal_at")},
                                "entry_price": one["entry_price"],
                                "last_close": one["last_price"],
                                "open_result_pct_of_trade": one["last_price"],
                            }
                            for one in still
                        ],
                    }
                ],
            },
        },
        "finished_trades": {"count": len(finished), "trades": list(finished)},
        "open_trades": list(still),
        "signals_not_taken": [],
        "today": {"status": "CHECKED", "signals": list(signals), "exits": list(exits)},
        "differences": [],
    } | more


def last_of(answer: dict[str, Any], price: str = "77.7") -> dict[str, Any]:
    """The check behind that answer; ``price`` is in every figure of B."""

    def of(name: str) -> str:
        return price if name == B else "77.7"

    held = [*answer["open_trades"], *answer["finished_trades"]["trades"]]
    signals = answer["today"]["signals"]
    ended = {one["signal_id"] for one in answer["today"]["exits"]}
    names = {one["signal_id"] for one in answer["open_trades"]}
    names |= {one["signal_id"] for one in signals if one["state"] == "ENTERED"}
    every = {one["signal_id"] for one in (*held, *signals)}
    return {
        "ended": False,
        "signals": signals,
        "trades": [traded(one["signal_id"], of(one["signal_id"])) for one in held],
        "open": sorted(names - ended),
        "pages": {name: {"status": "SHOWN", "close": of(name)} for name in every},
        "funding": {name: dict.fromkeys(PAID, of(name)) for name in names - ended},
    }


def seen(answer: dict[str, Any], place: Path | None, price: str = "77.7", now=NOW):
    last = last_of(answer, price)
    return notes.beside(copy.deepcopy(answer), last, place, notes.NEVER_ON, now)


def row_in(body: dict[str, Any], name: str) -> dict[str, Any]:
    every = [*body["open_trades"], *body["finished_trades"]["trades"]]
    return next(
        s for s in [*every, *body["today"]["signals"]] if s["signal_id"] == name
    )


def saved(place: Path, *names: str, at: str = "2027-03-01T11:00:00Z") -> None:
    for name in names:
        notes.save(place, note(name, at, True, True))


# ---- through the page, with the record's own code --------------------------------------------


def test_the_older_note_first_then_the_later_one(app: Desk) -> None:
    """ETH: T1 sells on 3 March, R2 sells nine hours later; both are open."""
    at = rec._parse("2027-03-04T08:00:00Z")
    app.at(at)
    coin = [n for n in app.checker.last["open"] if n.split(":")[1] == "ETHUSDT"]
    older, newer = sorted(coin, key=lambda one: one.split(":", 3)[3])

    def both() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        body = desk_api.desk_answer(app.now, app.checker, None)
        found = {one["signal_id"]: one for one in body["open_trades"]}
        places = {
            (one["coin"], one["signal_at"]): one
            for one in body["record"]["main_result"]["group"]["present_positions"]
        }
        for name in (older, newer):
            own = places[("ETHUSDT", name.split(":", 3)[3])]
            assert {k: own[k] for k in (*RUNS, "entry_price", "size_usdt")} == {
                k: found[name][k] for k in (*RUNS, "entry_price", "size_usdt")
            }
        return found[older], found[newer], body

    first, second, _ = both()
    assert first["page"]["status"] == "SHOWN" and first["can_mark"] is True
    assert first["running_after_note_on"] is None and first["last_price"]
    assert second["page"] == {"status": notes.AFTER, "signal_id_to_mark": older}
    assert second["can_mark"] is False
    assert {second[k] for k in (*EXACT, *RUNS, *PAID)} == {None}
    assert second["latest_exit_at"] and second["entry_at"] and second["side"]

    said = app.save(newer)
    assert said.status_code == 409 and said.json()["code"] == "OLDER_NOTE_FIRST"
    assert said.json()["signal_id_to_mark"] == older and app.lines() == []

    assert app.save(older, True, True).status_code == 201
    first, second, body = both()
    assert second["page"]["status"] == "SHOWN" and second["can_mark"] is True
    assert None not in {second[k] for k in (*EXACT, *RUNS)}
    assert first["running_after_note_on"] == newer
    assert {first[k] for k in (*RUNS, *PAID)} == {None}
    assert first["page"]["status"] == "SHOWN" and first["mark"]
    assert None not in {first[k] for k in EXACT}
    # The other coins are as the record says them.
    own = desk_api.own.record_answer(app.now)
    for one, known in zip(
        body["record"]["main_result"]["group"]["present_positions"],
        own["main_result"]["group"]["present_positions"],
        strict=True,
    ):
        assert one["coin"] == "ETHUSDT" or one == known

    assert app.save(newer, False, False).status_code == 201
    first, second, body = both()
    assert first["running_after_note_on"] is second["running_after_note_on"] is None
    assert None not in {one[k] for one in (first, second) for k in RUNS}
    assert body["record"] == own


def test_the_older_trade_shows_its_figures_when_the_later_one_has_ended(
    app: Desk,
) -> None:
    app.at(rec._parse("2027-03-04T08:00:00Z"))
    coin = [n for n in app.checker.last["open"] if n.split(":")[1] == "ETHUSDT"]
    older, newer = sorted(coin, key=lambda one: one.split(":", 3)[3])
    assert app.save(older).status_code == 201
    app.at(rec._parse("2027-03-04T13:30:00Z"))
    assert newer not in app.checker.last["open"]
    body = desk_api.desk_answer(app.now, app.checker, None)
    first = next(one for one in body["open_trades"] if one["signal_id"] == older)
    assert first["running_after_note_on"] is None and first["last_price"]


# ---- every row, once far up and once far down ------------------------------------------------


@pytest.mark.parametrize("own", [False, True])
@pytest.mark.parametrize("folder", ["on", "off", "damaged"])
@pytest.mark.parametrize(
    "state", ["expected", "entered", "open", "ended", "ending", "finished", "left out"]
)
def test_a_later_trade_is_the_same_far_up_and_far_down(
    tmp_path: Path, state: str, folder: str, own: bool
) -> None:
    """``own``: the later trade has a note of its own, from before this rule."""
    place = None if folder == "off" else tmp_path
    if own:
        saved(tmp_path, B)
    if folder == "damaged":
        with (tmp_path / notes.MARKS).open("ab") as handle:
            handle.write(b"torn")
    found = {}
    for price, why, at in (("61234.5", "stop", "11:15"), ("23456.7", "time", "11:30")):
        gone = {"exit_at": f"2027-03-01T{at}:00Z", "exit_price": price}
        gone |= {"exit_reason": why}
        still, signals, finished, exits = [opened(A)], [], [], []
        if state == "expected":
            signals = [today(B, "WAITING_FOR_ENTRY", price)]
        if state == "entered":
            signals = [today(B, "ENTERED", price)]
        if state == "open":
            still.append(opened(B, price))
        if state == "ended":
            signals, exits = [today(B, "ENDED", price)], [{"signal_id": B} | gone]
        if state == "ending":  # the record has it open, the check knows the end
            still, exits = [*still, opened(B, price)], [{"signal_id": B} | gone]
        if state == "finished":
            finished = [traded(B, price, **gone) | {RESULT: price}]
        if state == "left out":
            signals = [today(B, "NOT_TAKEN", reason="a trade was open")]
        apart = {"signal_id": B, "check": traded(B, price), "record": traded(B, "1")}
        answer = answer_of(still, signals, finished, exits, differences=[apart])
        body = seen(answer, place, price)
        marks = body["marks"]
        by = marks["by_channel"] or {}
        parts = [marks["summary"], *marks["with_reasons"].values(), by.get("page")]
        for sums in (*parts, {"none": by["no_answer"]} if by else None):
            if isinstance(sums, dict):  # they hold every ended trade
                for one in sums.values():
                    one[RESULT] = None
        assert price not in json.dumps(body)
        row = row_in(body, B)
        assert row["page"] == {"status": notes.AFTER, "signal_id_to_mark": A}
        assert row["can_mark"] is False
        assert {row[k] for k in (*EXACT, "about", RESULT, *PAID) if k in row} == {None}
        # That it has ended stays; when, would tell that the stop was reached.
        assert [
            (one["signal_id"], one["exit_at"]) for one in body["today"]["exits"]
        ] == [(B, None) for _ in exits]
        assert row.get("exit_at") is None
        (told,) = body["differences"]
        assert {told[k]["entry_price"] for k in ("check", "record")} == {None}
        assert told["check"]["entry_at"]
        assert row_in(body, A)["page"]["status"] == "SHOWN"
        found[price] = body
    up, down = found.values()
    assert up == down


@pytest.mark.parametrize("state", ["ENTERED", "WAITING_FOR_ENTRY"])
def test_a_trade_with_its_note_is_the_same_while_the_later_one_has_none(
    tmp_path: Path, state: str
) -> None:
    saved(tmp_path, A)
    found = {}
    for price in ("61234.5", "23456.7"):
        older = opened(A) | dict.fromkeys(RUNS, price)
        answer = answer_of([older], [today(B, state)])
        last = last_of(answer)
        last["funding"][A] = dict.fromkeys(PAID, price)
        body = notes.beside(answer, last, tmp_path, notes.NEVER_ON, NOW)
        assert price not in json.dumps(body)
        row = row_in(body, A)
        assert row["running_after_note_on"] == B and row["page"]["status"] == "SHOWN"
        assert {row[k] for k in EXACT} == {"77.7"} and row["mark"]["counts"] is True
        assert row_in(body, B)["page"]["status"] == "SHOWN"
        found[price] = body
    up, down = found.values()
    assert up == down


def test_the_running_figures_wait_from_the_planned_entry_on(tmp_path: Path) -> None:
    """Also between two checks: the same answer one second before and at the entry."""
    saved(tmp_path, A)
    answer = answer_of([opened(A)], [today(B, "WAITING_FOR_ENTRY")])
    entry = moment(rec._parse("2027-03-01T09:15:00Z"), 0)
    before = row_in(seen(answer, tmp_path, now=entry - timedelta(seconds=1)), A)
    assert before["running_after_note_on"] is None and before["last_price"] == "77.7"
    after = row_in(seen(answer, tmp_path, now=entry), A)
    assert after["running_after_note_on"] == B and after["last_price"] is None


def test_an_ended_trade_keeps_its_exit_and_result(tmp_path: Path) -> None:
    saved(tmp_path, A, SAME)
    gone = {"exit_at": "2027-03-01T11:30:00Z", "exit_price": "5", "exit_reason": "time"}
    done = traded(SAME, **gone) | {RESULT: "1.50"}
    answer = answer_of(
        [opened(A)], [today(B, "ENTERED")], [done], [{"signal_id": A} | gone]
    )
    body = seen(answer, tmp_path)
    assert body["today"]["exits"] == answer["today"]["exits"]
    assert row_in(body, SAME)[RESULT] == "1.50"
    row = row_in(body, A)  # its price at the record's last day end is not its end
    assert row["running_after_note_on"] is None and row["last_price"] is None


@pytest.mark.parametrize("own", [False, True])
@pytest.mark.parametrize("state", ["ENTERED", "WAITING_FOR_ENTRY"])
def test_a_trade_that_ended_in_the_night_closes_nothing(
    tmp_path: Path, own: bool, state: str
) -> None:
    """The record knows the end from the morning run on; the last check, of the evening
    before, still has the trade open or expected."""
    if own:
        saved(tmp_path, B)
    gone = {"exit_at": "2027-03-01T11:30:00Z", "exit_price": "5", "exit_reason": "stop"}
    answer = answer_of(
        [opened(B)], [today(A, state)], [traded(A, **gone) | {RESULT: "-5.00"}]
    )
    last = last_of(answer)
    last["open"] = [A, B]
    body = notes.beside(answer, last, tmp_path, notes.NEVER_ON, NOW)
    row = row_in(body, B)
    assert row["page"]["status"] == "SHOWN" and row["can_mark"] is not own
    assert (row["last_price"], row["entry_price"]) == ("77.7", "77.7")
    assert row["running_after_note_on"] is None
    assert body["record"] == answer["record"]
    assert row_in(body, A)[RESULT] == "-5.00"


def test_a_later_trade_that_ended_in_the_night_closes_nothing(tmp_path: Path) -> None:
    """The other direction; a note can't be saved any more on the later one."""
    saved(tmp_path, A)
    for state in ("ENTERED", "WAITING_FOR_ENTRY"):
        answer = answer_of([opened(A)], [today(B, state)], [done(B, "-5.00")])
        last = last_of(answer)
        last["open"] = [A, B]
        row = row_in(notes.beside(answer, last, tmp_path, notes.NEVER_ON, NOW), A)
        assert (row["last_price"], row["running_after_note_on"]) == ("77.7", None)


# ---- which one comes first -------------------------------------------------------------------


def test_three_trades_open_one_after_the_other(tmp_path: Path) -> None:
    answer = answer_of([opened(A), opened(B), opened(C), opened(OTHER)])

    def state() -> dict[str, Any]:
        body = seen(answer, tmp_path)
        assert row_in(body, OTHER)["page"]["status"] == "SHOWN"
        assert row_in(body, OTHER)["last_price"] == "77.7"
        return {
            name: (one["page"].get("signal_id_to_mark"), one["running_after_note_on"])
            for name in (A, B, C)
            for one in [row_in(body, name)]
        }

    last = last_of(answer)
    assert state() == {A: (None, None), B: (A, None), C: (A, None)}
    assert notes.older_first(last, C, notes.read_marks(tmp_path)) == A
    saved(tmp_path, A)
    assert state() == {A: (None, B), B: (None, None), C: (B, None)}
    assert notes.older_first(last, B, notes.read_marks(tmp_path)) is None
    saved(tmp_path, B)
    assert state() == {A: (None, C), B: (None, C), C: (None, None)}
    saved(tmp_path, C)
    assert state() == dict.fromkeys((A, B, C), (None, None))


def test_at_the_same_signal_time_neither_is_the_later_one(tmp_path: Path) -> None:
    answer = answer_of([opened(A), opened(SAME)])
    body = seen(answer, tmp_path)
    for name in (A, SAME):
        row = row_in(body, name)
        assert row["page"]["status"] == "SHOWN" and row["can_mark"] is True
        assert notes.older_first(last_of(answer), name, {}) is None
    saved(tmp_path, SAME)  # whichever of the two has the note
    body = seen(answer, tmp_path)
    assert row_in(body, SAME)["running_after_note_on"] == A
    assert row_in(body, SAME)["last_price"] is None
    assert row_in(body, A)["page"]["status"] == "SHOWN"


def test_without_a_hidden_trade_nothing_is_closed_also_with_an_old_check(
    tmp_path: Path,
) -> None:
    saved(tmp_path, A, B)
    answer = answer_of([opened(A), opened(B)])
    answer["today"]["status"] = "NOT_CHECKED"
    body = seen(answer, tmp_path, now=NOW + timedelta(hours=12))
    assert body["record"] == answer["record"]
    for name in (A, B):
        row = row_in(body, name)
        assert (row["last_price"], row["running_after_note_on"]) == ("77.7", None)


# ---- notes from before this rule -------------------------------------------------------------


def kept_check(place: Path, at: str, *signals: dict[str, Any]) -> None:
    found = {"signals": list(signals), "candles_to": at}
    notes.keep_check(place, notes.shown_line({}, found, at))


def done(name: str, result: str) -> dict[str, Any]:
    gone = {"exit_at": "2027-03-02T08:15:00Z", "exit_price": "5", "exit_reason": "time"}
    return traded(name, **gone) | {RESULT: result}


def test_a_note_written_after_a_later_card_stands_in_its_own_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    coins = ("ETHUSDT", "SOLUSDT", "ADAUSDT", "XRPUSDT")
    eth, sol, ada, xrp = (name_of(8, coin) for coin in coins)
    finished = [done(eth, "1.00"), done(sol, "2.00"), done(ada, "4.00")]
    finished += [done(xrp, "8.00"), done(B, "16.00")]
    # ETH: a later trade. SOL: a later signal that was expected and then left out. ADA:
    # a later signal that was never expected. XRP: the later signal came after the note.
    kept_check(
        tmp_path,
        "2027-03-01T09:01:00Z",
        today(B, "WAITING_FOR_ENTRY"),
        today(name_of(9, "SOLUSDT"), "WAITING_FOR_ENTRY"),
        today(name_of(9, "ADAUSDT"), "WAITING_FOR_ENTRY", about=None),
    )
    kept_check(
        tmp_path, "2027-03-01T12:01:00Z", today(name_of(12, "XRPUSDT"), "ENTERED")
    )
    saved(tmp_path, eth, sol, ada, xrp)
    answer = answer_of(finished=finished)

    def flags() -> dict[str, Any]:
        body = seen(answer, tmp_path)
        marks = {name: row_in(body, name)["mark"] for name in (eth, sol, ada, xrp)}
        return {
            "marks": [one["after_later_card"] for one in marks.values()],
            "sums": {
                name: (one["count"], one[RESULT])
                for name, one in body["marks"]["summary"].items()
            },
            "day": body["marks"]["older_note_first"],
            "page": {
                name: one[RESULT]
                for name, one in body["marks"]["by_channel"]["page"].items()
                if one["count"]
            },
        }

    found = flags()
    assert found["marks"] == [True, True, False, False]
    assert found["day"] == notes.NEVER_ON
    assert found["sums"] == {
        "seen_would_take": (2, "12.00"),
        "seen_would_not_take": (0, "0.00"),
        "missed": (0, "0.00"),
        "after_later_card": (2, "3.00"),
        "no_mark": (1, "16.00"),
        "all": (5, "31.00"),
    }
    assert found["page"] == {
        "after_entry_would_take": "12.00",
        "after_later_card": "3.00",
        "all": "15.00",
    }
    # The day is written once, by its own command; the notes from before it keep the mark.
    monkeypatch.setenv(notes.FOLDER_ENV, str(tmp_path))
    assert notes.main(["older-note-first-is-live"]) == 0
    assert notes.main(["older-note-first-is-live"]) == 1
    assert not (tmp_path / notes.CARDS).exists()
    assert str(tmp_path) not in capsys.readouterr().out
    path = tmp_path / notes.OLDER_FIRST
    since = json.loads(path.read_text("utf-8"))["since"]
    day = {"status": "ON_SINCE", "since": since}
    assert flags()["day"] == day
    path.write_text(json.dumps({"since": "2027-03-01T11:00:01Z"}), "utf-8")
    assert flags()["marks"] == [True, True, False, False]
    path.write_text(json.dumps({"since": "2027-03-01T11:00:00Z"}), "utf-8")
    assert flags()["marks"] == [False] * 4  # saved with the rule
    path.write_text("torn", "utf-8")
    assert flags()["marks"] == [None, None, False, False]
    assert flags()["day"] == notes.NOT_KNOWN


def test_a_later_trade_no_check_has_kept_counts_from_its_signal_on(
    tmp_path: Path,
) -> None:
    saved(tmp_path, A)
    answer = answer_of(finished=[done(A, "1.00"), done(B, "2.00")])
    row = row_in(seen(answer, tmp_path), A)
    assert row["mark"]["after_later_card"] is True
    alone = answer_of(finished=[done(A, "1.00")])
    assert row_in(seen(alone, tmp_path), A)["mark"]["after_later_card"] is False
    # A part of the file does not read: not known, never "no".
    with (tmp_path / notes.CHECKS).open("ab") as handle:
        handle.write(b'{"checked_at": "2027-03\n')
    body = seen(alone, tmp_path)
    assert row_in(body, A)["mark"]["after_later_card"] is None
    assert body["marks"]["summary"]["seen_would_take"]["count"] == 1
