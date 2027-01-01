"""The owner's notes on the paper record's signals (#516). ALL DATA SYNTHETIC: no
result about any market, and no real note."""

from __future__ import annotations

import asyncio
import fcntl
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_docker_local import ORIGIN, PROXY_HEADER, client, docker_environment
from test_hand_paper_record_516 import START_MS
from test_hand_record_desk_516 import (
    checked,
    closes_with_a_signal,
    later,
    moment,
    raw,
    rows,
    stack,
    state_of,
)
from test_signal_engine import FakeSpot
from test_spot_research_api import client_for
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import hand_signal_check as service
from trading_platform_api import notes_lock
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import hand_record_desk as desk
from trading_platform_api.research.broad_data import DAY_MS, QUARTER

__all__ = ["docker_environment", "later", "raw", "rows", "stack"]
PATH = "/api/research/hand-paper-record"
WEB = "http://localhost:5173"
ROOT = Path(__file__).parents[2]


_ANSWERS: dict[int, dict[str, Any]] = {}  # each check of the same candles once


def answer_at(rows, at: int) -> dict[str, Any]:
    if at not in _ANSWERS:
        _ANSWERS[at] = checked(rows, at)
    return _ANSWERS[at]


class Desk:
    """The app with a check that reads the synthetic candles at a clock we set."""

    def __init__(self, rows, place: Path, api: Any) -> None:
        self.rows, self.place, self.api = rows, place, api
        self.now, self.calls = moment(START_MS), 0
        self.checker = service.HandSignalChecker(
            place, place, clock=lambda: self.now, work=self.work, marks=place
        )
        api.app.state.hand_signal_checker = self.checker

    async def work(self, now: datetime) -> dict[str, Any]:
        self.calls += 1
        return answer_at(self.rows, rec._ms(now) // QUARTER * QUARTER)

    def at(self, at: int, seconds: int = 60) -> dict[str, dict[str, Any]]:
        self.now = moment(at, seconds)
        found, problem = asyncio.run(self.checker.fresh())
        assert found is not None, problem
        return {one["signal_id"]: one for one in found["signals"]}

    def save(self, name: str, seen: Any = True, take: Any = False, **more: Any) -> Any:
        body = {"signal_id": name, "seen_in_time": seen, "would_take": take} | more
        return self.api.post(f"{PATH}/marks", json=body, headers={"Origin": WEB})

    def lines(self, name: str = notes.MARKS) -> list[dict[str, Any]]:
        path = self.place / name
        text = path.read_text("utf-8") if path.exists() else ""
        return [json.loads(line) for line in text.splitlines()]


@pytest.fixture
def app(rows, stack, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    place = tmp_path / "notes"
    place.mkdir()
    monkeypatch.setenv(notes.FOLDER_ENV, str(place))

    async def nothing_missing(self, wanted: int) -> None:
        return None

    monkeypatch.setattr(service.HandSignalChecker, "_missing", nothing_missing)
    with client_for(FakeSpot(), allowed_origin=WEB) as api:  # type: ignore[arg-type]
        yield Desk(rows, place, api)


def first_waiting(app: Desk, later) -> tuple[int, str]:
    for at in closes_with_a_signal(later):
        for name, one in app.at(at).items():
            if one["state"] == "WAITING_FOR_ENTRY" and one["about"]:
                return at, name
    raise AssertionError("the synthetic days have no such signal")


def test_a_note_is_saved_once_with_the_servers_time_and_apart_from_the_record(
    app: Desk, later, stack
) -> None:
    at, name = first_waiting(app, later)
    before = state_of(stack[0])
    said = app.save(name, True, False)
    assert said.status_code == 201, said.text
    saved = rec._iso_ms(at + 60_000)
    mark = {"seen_in_time": True, "would_take": False, "marked_at": saved}
    here = {"channel": "page", "before_entry": True}  # one minute after the close
    assert said.json()["mark"] == mark | here | {"counts": True, "reason": None}
    (line,) = app.lines()
    assert line["signal_id"] == name and line["marked_at"] == saved
    assert line["state"] == "WAITING_FOR_ENTRY" and line["shown"]["about"]
    assert line["shown"]["entry_price"] is None  # never an estimate as exact

    app.now += timedelta(minutes=2)
    again = app.save(name, False, True)
    assert again.status_code == 409 and again.json()["code"] == "ALREADY_MARKED"
    assert again.json()["mark"] == said.json()["mark"]
    assert app.lines() == [line]
    assert state_of(stack[0]) == before


def test_marks_and_can_mark_are_on_the_screens_answer(app: Desk, later) -> None:
    _, name = first_waiting(app, later)

    def one() -> dict[str, Any]:
        from trading_platform_api import hand_paper_record_desk_api as desk_api

        body = desk_api.desk_answer(app.now, app.checker, None)
        assert body["record"] == desk_api.own.record_answer(app.now)
        assert body["marks"]["status"] == "ON"
        return next(s for s in body["today"]["signals"] if s["signal_id"] == name)

    assert one()["mark"] is None and one()["can_mark"] is True
    assert app.save(name).status_code == 201
    assert one()["mark"]["counts"] is True and one()["can_mark"] is False


def in_his_hours(at: int) -> bool:
    return 3 <= at % DAY_MS / (4 * QUARTER) <= 16


def test_ended_not_taken_and_unknown_signals_are_refused(app: Desk) -> None:
    found = app.at(START_MS + 6 * DAY_MS + 15 * 4 * QUARTER)
    left = min(n for n, one in found.items() if one["state"] == "NOT_TAKEN")
    last = app.checker.last
    ended = min({t["signal_id"] for t in last["trades"]} - set(last["open"]))
    for name, status, code in (
        (left, 409, "SIGNAL_NOT_TAKEN"),
        (ended, 409, "TRADE_ENDED"),
        ("t1-4h:BTCUSDT:long:2020-01-01T00:00:00Z", 404, "UNKNOWN_SIGNAL"),
    ):
        said = app.save(name)
        assert (said.status_code, said.json()["code"]) == (status, code)
    assert app.lines() == []


def test_a_trade_that_ended_since_the_last_check_is_refused(app: Desk, later) -> None:
    """The last check still shows it open; saving looks at the newest candle first."""
    trade = next(
        t
        for t in later.group.trades
        if t.why == "stop" and in_his_hours(t.out) and t.out > t.entry + QUARTER
    )
    keys = {member.name: key for key, member in later.members.items()}
    name = desk.signal_id(keys[trade.member], trade.coin, trade.side, trade.now)
    app.at(trade.out)  # the candle that reaches the stop has only begun
    assert name in app.checker.last["open"]
    calls = app.calls
    app.now = moment(trade.out + QUARTER)
    said = app.save(name)
    assert said.status_code == 409 and said.json()["code"] == "TRADE_ENDED"
    assert app.calls == calls + 1 and app.lines() == []


def test_an_open_trade_from_an_earlier_day_can_be_marked(app: Desk) -> None:
    for day in range(3, 11):
        shown = app.at(START_MS + day * DAY_MS + 4 * 4 * QUARTER)
        older = set(app.checker.last["open"]) - shown.keys()
        if older:
            break
    oldest = min(app.checker.last["open"], key=lambda one: one.split(":", 3)[3])
    assert oldest in older
    said = app.save(oldest)
    assert said.status_code == 201, said.text
    assert app.lines()[0]["shown"]["entry_price"]


def test_without_a_fresh_check_or_a_folder_nothing_is_saved(
    app: Desk, later, monkeypatch: pytest.MonkeyPatch
) -> None:
    at, name = first_waiting(app, later)

    async def missing(self, wanted: int) -> str:
        # Ten minutes late at the most.
        assert wanted == at + QUARTER
        return "SOLUSDT: the newest 15m candle is not in yet."

    monkeypatch.setattr(service.HandSignalChecker, "_missing", missing)
    app.now = moment(at + QUARTER, 11 * 60)
    said = app.save(name)
    assert said.status_code == 503 and said.json()["code"] == "NOT_CHECKED"
    assert "SOLUSDT" in said.json()["reason"] and app.lines() == []
    monkeypatch.setenv(notes.FOLDER_ENV, str(app.place / "not-there"))
    off = app.save(name)
    assert off.status_code == 503 and off.json()["code"] == "NOTES_OFF"
    assert not (app.place / "not-there").exists()


def test_only_a_plain_note_from_the_apps_own_page_is_read(app: Desk, later) -> None:
    _, name = first_waiting(app, later)
    good = {"signal_id": name, "seen_in_time": True, "would_take": True}
    assert app.api.post(f"{PATH}/marks", json=good).status_code == 403
    head = {"Origin": WEB}
    text = app.api.post(
        f"{PATH}/marks",
        content=json.dumps(good),
        headers=head | {"Content-Type": "text/plain"},
    )
    assert text.status_code == 415
    assert app.save(name, "yes").status_code == 422
    assert app.save(name, 1).status_code == 422
    assert app.save(name, marked_at="2020-01-01T00:00:00Z").status_code == 422
    assert app.save("x" * 2000).status_code == 413
    assert app.lines() == []


@pytest.mark.parametrize("case", ["torn", "twice", "answer"])
def test_a_damaged_file_is_said_and_never_added_to(app: Desk, later, case: str) -> None:
    _, name = first_waiting(app, later)
    assert app.save(name).status_code == 201
    path = app.place / notes.MARKS
    good = path.read_bytes()
    bad = {
        "torn": good + good[:20],
        "twice": good + good,
        "answer": good.replace(b"true", b'"no"'),
    }[case]
    assert bad != good
    path.write_bytes(bad)
    said = app.save(name)
    assert said.status_code == 503 and said.json()["code"] == "NOTES_UNREADABLE"
    assert path.read_bytes() == bad
    marks = app.api.get(f"{PATH}/desk").json()["marks"]
    assert marks["status"] == "UNREADABLE"
    assert marks["summary"] is marks["saved"] is marks["without_trade"] is None


def test_a_failed_write_leaves_no_part_of_a_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    line = {
        "signal_id": "t1-4h:BTCUSDT:long:2027-03-01T08:00:00Z",
        "seen_in_time": True,
        "would_take": True,
        "marked_at": "2027-03-01T08:05:00Z",
        "state": "WAITING_FOR_ENTRY",
    }
    notes.save(tmp_path, line)
    before = (tmp_path / notes.MARKS).read_bytes()

    def full(_: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(notes.os, "fsync", full)
    other = line | {"signal_id": line["signal_id"].replace("BTC", "ETH")}
    with pytest.raises(OSError):
        notes.save(tmp_path, other)
    assert (tmp_path / notes.MARKS).read_bytes() == before


def test_a_disk_that_fills_up_in_the_middle_of_a_note_leaves_the_file_as_it_was(
    tmp_path: Path,
) -> None:
    """A real write that stops part way: a size limit stands in for the full disk."""
    resource = pytest.importorskip("resource")
    one, other = (
        note(f"t1-4h:{coin}:long:2026-12-29T08:00:00Z", at, True, True)
        for coin, at in (
            ("BTCUSDT", "2026-12-29T08:01:00Z"),
            ("ETHUSDT", "2026-12-29T08:02:00Z"),
        )
    )
    notes.save(tmp_path, one)
    before = (tmp_path / notes.MARKS).read_bytes()
    limits = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (len(before) + 20, limits[1]))
    try:
        with pytest.raises(OSError):
            notes.save(tmp_path, other)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, limits)
    assert (tmp_path / notes.MARKS).read_bytes() == before
    notes.save(tmp_path, other)
    assert len(notes.read_marks(tmp_path)) == 2


def test_what_each_check_showed_is_kept_and_never_stops_a_check(
    app: Desk, later
) -> None:
    at, name = first_waiting(app, later)
    kept = app.lines(notes.CHECKS)
    assert kept[-1]["candles_to"] == rec._iso_ms(at)
    assert name in [one["signal_id"] for one in kept[-1]["new_or_changed"]]
    after = app.at(at + 2 * QUARTER)
    line = app.lines(notes.CHECKS)[-1]
    assert line["signals_shown"] == len(after)
    assert name in [one["signal_id"] for one in line["new_or_changed"]]  # now exact
    (app.place / notes.CHECKS).unlink()
    (app.place / notes.CHECKS).mkdir()  # cannot be written
    app.at(at + 3 * QUARTER)


# ---- the notes beside the trades ---------------------------------------------------------


def note(name: str, at: str, seen: bool, take: bool, state: str = "ENTERED") -> dict:
    return {
        "signal_id": name,
        "seen_in_time": seen,
        "would_take": take,
        "marked_at": at,
        "state": state,
    }


def test_a_late_note_counts_as_no_mark_and_the_summary_adds_up(tmp_path: Path) -> None:
    def name(coin: str, hour: int = 8, day: int = 1) -> str:
        return f"r2-1h:{coin}:long:2027-03-0{day}T{hour:02d}:00:00Z"

    end = "2027-03-01T08:45:00Z"  # the start of the candle that reached the stop
    results = {"A": "1.29", "B": "-5.39", "C": "-1.26", "D": "2.48", "E": "-4.00"}
    trades = [
        {"signal_id": name(coin), "exit_at": end, notes.RESULT: result}
        for coin, result in results.items()
    ]
    soon = "2027-03-01T08:44:59Z"
    for one in (
        note(name("A"), soon, True, True),
        note(name("B"), soon, True, False),
        note(name("C"), soon, False, True),
        note(name("D"), "2027-03-01T08:50:00Z", True, True),  # after the stop
        note(name("F"), soon, True, True, "WAITING_FOR_ENTRY"),
        note(name("G"), soon, True, True),
        note(name("H", day=2), "2027-03-02T08:05:00Z", True, True),
    ):
        notes.save(tmp_path, one)
    answer = {
        "record": {"computed_through": "2027-03-02T00:00:00Z"},
        "finished_trades": {"count": 5, "gained": 2, "trades": trades},
        "open_trades": [],
        "today": {"status": "CHECKED", "signals": [], "exits": []},
    }
    last = {"ended": False, "signals": [], "trades": [], "open": []}
    body = notes.beside(answer, last, tmp_path)
    marks = {one["signal_id"]: one["mark"] for one in body["finished_trades"]["trades"]}
    assert marks[name("A")]["counts"] is True
    assert marks[name("D")]["reason"] == "ended_before_saved"
    assert marks[name("D")]["would_take"] is True  # the note itself is kept
    assert marks[name("E")] is None
    found = body["marks"]["summary"]
    assert {k: (v["count"], v[notes.RESULT]) for k, v in found.items()} == {
        "seen_would_take": (1, "1.29"),
        "seen_would_not_take": (1, "-5.39"),
        "missed": (1, "-1.26"),
        "after_later_card": (0, "0.00"),
        "no_mark": (2, "-1.52"),
        "all": (5, "-6.88"),
    }
    assert {
        one["signal_id"]: one["reason"] for one in body["marks"]["without_trade"]
    } == {
        name("F"): "not_taken",
        name("G"): "not_in_record",
        name("H", day=2): "not_known_yet",
    }
    # Apart by the day the note cards show their reasons: by the signal's own time.
    cards = body["marks"]["with_reasons"]
    assert cards == notes.NEVER_ON | {"before": None, "after": None}
    trades[4]["signal_id"] = name("E", hour=9)
    assert notes.cards_are_live(tmp_path, moment(rec._parse("2027-03-01T08:59:00Z")))
    cards = notes.beside(answer, last, tmp_path)["marks"]["with_reasons"]
    assert (cards["status"], cards["since"]) == ("ON_SINCE", "2027-03-01T09:00:00Z")
    assert (cards["before"]["all"]["count"], cards["after"]["all"]["count"]) == (4, 1)
    assert cards["after"]["no_mark"] == {"count": 1, notes.RESULT: "-4.00"}
    off = notes.beside(answer, last, None)
    assert off["marks"]["with_reasons"]["status"] == "NOT_KNOWN"
    assert off["marks"]["status"] == "OFF" and off["marks"]["summary"] is None
    # Once the record has ended there are no new notes.
    assert notes.find(last | {"ended": True}, name("A"))[0] == "RECORD_ENDED"


def test_the_stack_has_one_more_writable_folder_and_takes_the_note(
    docker_environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = (ROOT / "compose.yaml").read_text("utf-8")
    assert text.count(f"{notes.FOLDER_ENV}: /hand-paper-marks\n") == 1
    host = "${TRADING_PLATFORM_HAND_PAPER_MARKS_HOST_DIR:-./research-data/hand-paper-marks}"
    assert text.count(f"- {host}:/hand-paper-marks\n") == 1
    secret = {PROXY_HEADER: docker_environment["LOCAL_PROXY_SECRET"]}
    good = {"signal_id": "x", "seen_in_time": True, "would_take": True}
    with client() as api:
        inside = api.post(
            f"{PATH}/marks", json=good, headers=secret | {"Origin": ORIGIN}
        )
        assert inside.status_code == 503 and inside.json()["code"] == "NOTES_OFF"
        assert api.post(f"{PATH}/marks", json=good, headers=secret).status_code == 421


def test_the_day_of_the_new_cards_is_written_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.delenv(notes.FOLDER_ENV, raising=False)
    assert notes.main(["new-cards-are-live"]) == 2
    monkeypatch.setenv(notes.FOLDER_ENV, str(tmp_path))
    assert notes.main([]) == 2 and not list(tmp_path.iterdir())
    assert notes.main(["new-cards-are-live"]) == 0
    first = (tmp_path / notes.CARDS).read_bytes()
    assert notes.main(["new-cards-are-live"]) == 1
    assert (tmp_path / notes.CARDS).read_bytes() == first
    assert notes.cards_since(tmp_path)["status"] == "ON_SINCE"
    assert str(tmp_path) not in capsys.readouterr().out
    for damaged in ("", "[]", "{}", '{"since": 5}', '{"since": "5 January"}'):
        (tmp_path / notes.CARDS).write_text(damaged)
        assert notes.cards_since(tmp_path) == notes.NOT_KNOWN


def test_a_failed_write_of_the_day_leaves_nothing_and_can_be_repeated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.setenv(notes.FOLDER_ENV, str(tmp_path))

    def full(handle: int) -> None:
        raise OSError(28, "No space left on device", str(tmp_path))

    with monkeypatch.context() as broken:
        broken.setattr(notes.os, "fsync", full)
        assert notes.main(["new-cards-are-live"]) == 1
    assert not list(tmp_path.iterdir())
    assert str(tmp_path) not in capsys.readouterr().out
    (tmp_path / "new-cards.tmp").write_text("{")  # the container stopped half-way
    assert notes.cards_since(tmp_path) == notes.NEVER_ON
    assert notes.main(["new-cards-are-live"]) == 0
    assert [one.name for one in tmp_path.iterdir()] == [notes.CARDS]


def test_the_old_results_are_the_fixed_sentences(app: Desk) -> None:
    from trading_platform_api.research import all_hours_record as record24

    said = app.api.get(f"{PATH}/desk").json()["rule_sentences_on_old_years"]
    assert said == {rule: record24.SENTENCES[rule] for rule in ("T1", "R2", "T3")}
    assert all(text.endswith("Not proven.") for text in said.values())


# ---- one safe way to save, and the notes by channel (telegram-answers-v1) ----------------

SAVE = """
import json, sys, time
from pathlib import Path
from trading_platform_api import hand_paper_marks as notes
while time.time() < float(sys.argv[2]):
    pass
try:
    notes.save(Path(sys.argv[1]), json.loads(sys.argv[3]))
    print("SAVED")
except notes.AlreadyMarked:
    print("ALREADY")
"""


def a_note(name: str, saved: str, seen=True, take=True, **more: Any) -> dict[str, Any]:
    return {
        "signal_id": name,
        "seen_in_time": seen,
        "would_take": take,
        "marked_at": saved,
        "state": "ENTERED",
    } | more


def test_two_processes_at_the_same_moment_save_exactly_one_note(tmp_path: Path) -> None:
    name = "t3-4h:ADAUSDT:long:2027-03-01T08:00:00Z"
    start = str(time.time() + 2)
    children = [
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                SAVE,
                str(tmp_path),
                start,
                json.dumps(a_note(name, "2027-03-01T08:05:00Z", take=take)),
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        for take in (True, False, True, False)
    ]
    said = sorted(child.communicate(timeout=60)[0].strip() for child in children)
    assert said == ["ALREADY"] * 3 + ["SAVED"]
    assert list(notes.read_marks(tmp_path)) == [name]


def test_the_lock_is_shown_with_a_real_process_and_never_waited_for_forever(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert notes_lock.works(tmp_path)
    with (tmp_path / notes_lock.LOCK_FILE).open("ab") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        with (
            pytest.raises(notes_lock.Busy),
            notes_lock.alone(tmp_path, wait=0.05),
        ):
            raise AssertionError("two writers")
        assert not notes_lock.works(tmp_path)
    with notes_lock.alone(tmp_path):
        pass
    assert not notes_lock.works(tmp_path / "not there")

    def knows_no_lock(*_: Any) -> None:
        raise OSError("not supported")

    monkeypatch.setattr(notes_lock.fcntl, "flock", knows_no_lock)
    assert not notes_lock.works(tmp_path)  # so no second channel is let in
    name = "t3-4h:ADAUSDT:long:2027-03-01T08:00:00Z"
    notes.save(tmp_path, a_note(name, "2027-03-01T08:05:00Z"))  # the page still can
    assert name in notes.read_marks(tmp_path)


def test_notes_by_channel_and_by_the_time_of_the_decision(tmp_path: Path) -> None:
    """The planned entry is 08:15:00. Exactly at it is not before it, and exactly at the
    recorded end does not count."""
    name = "t3-4h:ADAUSDT:long:2027-03-01T08:00:00Z"
    phone = {"channel": "telegram"}
    end = "2027-03-01T12:00:00Z"
    made = [
        (a_note(name, "2027-03-01T08:14:59Z", **phone), "1.00"),
        (a_note(name, "2027-03-01T08:15:00Z", **phone), "2.00"),
        (a_note(name, "2027-03-01T08:14:59Z", take=False), "4.00"),
        (a_note(name, "2027-03-01T09:00:00Z", take=False), "8.00"),
        (a_note(name, "2027-03-01T08:10:00Z", seen=False), "16.00"),
        (a_note(name, end, **phone), "32.00"),
        (None, "64.00"),
    ]
    finished = [
        {"mark": notes.shown(mark, end), notes.RESULT: result} for mark, result in made
    ]
    found = notes.by_channel(finished)
    sums = {
        (channel, group): value[notes.RESULT]
        for channel in ("page", "telegram")
        for group, value in found[channel].items()
        if value["count"]
    }
    assert sums == {
        ("telegram", "before_entry_would_take"): "1.00",
        ("telegram", "after_entry_would_take"): "2.00",
        ("telegram", "saved_not_counted"): "32.00",
        ("telegram", "all"): "35.00",
        ("page", "before_entry_would_leave"): "4.00",
        ("page", "after_entry_would_leave"): "8.00",
        ("page", "seen_too_late"): "16.00",
        ("page", "all"): "28.00",
    }
    assert found["no_answer"] == {"count": 1, notes.RESULT: "64.00"}
    notes.save(tmp_path, a_note(name, end, channel="letter"))
    with pytest.raises(notes.MarksUnreadable):
        notes.read_marks(tmp_path)
