"""The 24-hour record on the desk, in the daily check line and in the nightly check of
its protected trades (#516). ALL DATA SYNTHETIC: no result about any market."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import all_hours_made_up as made
import pytest
import test_all_hours_paper_516 as paper
from test_docker_local import ORIGIN, PROXY_HEADER, client, docker_environment
from trading_platform_api import all_hours_desk_api as api
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api.lineage import record_files_backup as backup
from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.all_hours_shown import AFTER
from trading_platform_api.research.broad_data import DAY_MS
from trading_platform_api.research.daily_check import all_hours_check
from trading_platform_api.research.futures_data import HOUR_MS

__all__ = ["docker_environment"]
PATH = "/api/research/all-hours-paper-record"


@pytest.fixture(scope="module")
def whole() -> ah.State:
    return paper.state(paper.rows_with(7))


@pytest.fixture
def places(tmp_path: Path) -> tuple[Path, Path]:
    marks = tmp_path / "marks"
    marks.mkdir()
    return tmp_path / api.FOLDER, marks


def at(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, UTC)


def asked(places: Any, whole: ah.State, now: int, **more: Any) -> dict[str, Any]:
    """The desk's answer two minutes after a round and a check at ``now``."""
    folder, marks = places
    made.write(folder, whole, now)
    checker = SimpleNamespace(last=made.hand(whole, more.pop("checked", now)))
    moment = at(now) + timedelta(minutes=2)
    return api.record_answer(folder, moment, (None, checker), more.get("place", marks))


def note(place: Path, name: str, seen: bool = True) -> None:
    mark = {"signal_id": name, "seen_in_time": seen, "would_take": True}
    notes.save(place, mark | {"marked_at": "2027-03-01T08:05:00Z", "state": "ENTERED"})


def open_one(whole: ah.State) -> tuple[ah.Key, Any]:
    """A trade of the running record that is open for some days."""
    trades = whole.accounts["B"].trades.items()
    return next((k, t) for k, t in trades if t.out - t.entry > 5 * DAY_MS)


def test_before_the_start_and_before_a_check_no_figure_is_served(places, whole) -> None:
    folder, marks = places
    now = made.S + 3 * DAY_MS
    found = api.record_answer(folder, at(now), (), marks)
    assert found["status"] == found["program"]["status"] == "NOT_STARTED"
    made.write(folder, whole, now)
    # A trade from before this start could be open without a note: it is not known.
    found = api.record_answer(
        folder, at(now), (None, SimpleNamespace(last=None)), marks
    )
    assert found["status"] == "NOT_CHECKED" and "not known yet" in found["reason"]
    assert found["program"]["status"] == "RECORDING"
    assert all(found[part] is None for part in api.EMPTY)
    (folder / "counted.json.gz").unlink()
    assert asked_only(folder, marks, whole, now)["status"] == "NOT_COUNTED"
    (folder / "counted.json.gz").write_bytes(b"torn")
    assert asked_only(folder, marks, whole, now)["status"] == "UNREADABLE"


def asked_only(folder: Path, marks: Path, whole: ah.State, now: int) -> dict[str, Any]:
    checker = SimpleNamespace(last=made.hand(whole, now))
    return api.record_answer(folder, at(now), (checker,), marks)


def test_an_open_trade_without_a_note_hides_and_the_note_shows(places, whole) -> None:
    key, trade = open_one(whole)
    name, now = ah.name_of(key), trade.entry + 2 * DAY_MS
    found = asked(places, whole, now)
    assert found["status"] == "RECORDING" and found["reason"] is None
    assert key[1] in found["head"]["held_back_coins"]
    row = next(one for one in found["signals"] if one["signal_id"] == name)
    assert {one["state"] for one in row["accounts"].values()} == {AFTER}
    assert found["accounts"]["A"]["value_usdt"]["value"] is None
    for other in made.hand(whole, now)["open"]:
        note(places[1], other)
    found = asked(places, whole, now)
    assert found["head"]["held_back_coins"] == []
    row = next(one for one in found["signals"] if one["signal_id"] == name)
    assert row["accounts"]["B"]["state"] == "OPEN"
    assert found["accounts"]["A"]["value_usdt"]["value"] is not None


def test_notes_that_cannot_be_read_hide_every_open_trade(places, whole) -> None:
    _, trade = open_one(whole)
    now = trade.entry + 2 * DAY_MS
    opened = made.hand(whole, now)["open"]
    for name in opened:
        note(places[1], name)
    (places[1] / notes.MARKS).write_bytes(b"torn")
    for place in (places[1], None):
        found = asked(places, whole, now, place=place)
        assert not found["head"]["notes_readable"]
        assert [one["signal_id"] for one in found["head"]["protected"]] == sorted(
            opened
        )
        assert found["months"][0]["seen_before_the_entry"] is None


def test_the_newer_of_the_two_checks_counts(whole) -> None:
    old, new = (
        SimpleNamespace(last=made.hand(whole, made.S + n * HOUR_MS)) for n in (50, 53)
    )
    assert api.newest((old, new)) is api.newest((new, None, old)) is new.last


def test_the_signals_are_a_public_stretch_and_the_rest_come_by_month(
    places, whole, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api, "DAYS", 10)
    now = made.S + 20 * DAY_MS
    found = asked(places, whole, now)
    heard = {ah.name_of(a.key): a.key[3] for a in whole.accounts["A"].answers}
    first = now + 120_000 - 10 * DAY_MS
    assert [one["signal_id"] for one in found["signals"]] and {
        one["signal_id"] for one in found["signals"]
    } == {name for name, close in heard.items() if first <= close <= now}
    folder, marks = places
    checker = SimpleNamespace(last=made.hand(whole, now))
    got = [
        api.month_answer(folder, at(now), (checker,), marks, month)["signals"]
        for month in ("2027-02", "2027-03", "2027-04")
    ]
    assert sum(map(len, got)) == sum(close <= now for close in heard.values())
    assert got[2] == [] and "accounts" in got[1][0]


def test_four_times_that_are_never_mixed_up(places, whole) -> None:
    place, now = places[1], made.S + 5 * DAY_MS
    found = asked(places, whole, now)["signals"]
    names = [one["signal_id"] for one in found]
    note(place, names[0], seen=False)
    note(place, names[1])
    seen_at = at(now) + timedelta(minutes=2)
    api.given_to_the_desk(place, names[:2], seen_at)
    later = api.given_to_the_desk(place, names, seen_at + timedelta(hours=1))
    assert later is not None and later[names[0]] == notes.iso(seen_at)  # the first time
    held = api.read_notes(place)
    told = api.with_times(found, held, later, {names[2]: "2027-03-05T00:00:30Z"})
    times = [one["times"] for one in told]
    assert [one["seen_by_him"]["before_the_entry"] for one in times[:3]] == [
        "NO",
        "YES",
        "NOT_KNOWN",  # accepted by Telegram does not mean seen
    ]
    assert times[2]["accepted_by_telegram_at"] == "2027-03-05T00:00:30Z"
    assert times[0]["saved_at"] == found[0]["saved_at"]
    assert times[0]["accepted_by_telegram_at"] is None and times[0]["telegram_known"]
    assert not api.with_times(found, held, later, None)[0]["times"]["telegram_known"]
    months = asked(places, whole, now)["months"]
    counts = [one["seen_before_the_entry"] for one in months]
    assert sum(one["yes"] for one in counts) == sum(
        one["not_in_time"] for one in counts
    )
    assert sum(sum(one.values()) for one in counts) == len(found)
    assert sum(one["signals_saved_in_time"] for one in months) == len(found)


def test_a_program_that_stands_still_is_said(places, whole) -> None:
    folder, _ = places
    now = made.S + DAY_MS
    made.write(folder, whole, now)
    fresh = api.program(folder, at(now) + timedelta(minutes=2))
    assert not fresh["stands_still"]
    assert fresh["next_round_at"] == rec._iso_ms(now + 31 * 60_000)
    assert api.program(folder, at(now) + timedelta(minutes=50))["stands_still"]
    made.write(folder, whole, now, status="REFUSED: CodeChanged")
    assert api.program(folder, at(now))["next_round_at"] is None
    made.write(folder, whole, now, status="ENDED")
    assert not api.program(folder, at(now) + timedelta(days=9))["stands_still"]


def test_an_error_is_told_by_its_type_alone(places, whole, monkeypatch, caplog) -> None:
    def broken(*_: Any) -> None:
        raise KeyError("SECRET 123.45")

    monkeypatch.setattr(api.View, "rest", broken)
    found = asked(places, whole, made.S + DAY_MS)
    assert found["status"] == "UNREADABLE" and found["reason"] == "KeyError"
    assert "SECRET" not in json.dumps(found) + caplog.text


def test_the_routes(
    docker_environment, monkeypatch: pytest.MonkeyPatch, places, whole
) -> None:
    folder, marks = places
    now = made.S + 3 * DAY_MS
    made.write(folder, whole, now)
    monkeypatch.setenv(api.futures_api.ROOT_ENV, str(folder.parent))
    monkeypatch.setenv(notes.FOLDER_ENV, str(marks))
    secret = {PROXY_HEADER: docker_environment["LOCAL_PROXY_SECRET"]}
    with client() as http:
        state: Any = http.app.state  # type: ignore[attr-defined]
        state.hand_signal_checker = SimpleNamespace(last=made.hand(whole, now))
        state.dispatch_store = None
        found = http.get(PATH, headers=secret)
        assert found.status_code == 200 and found.headers["cache-control"] == "no-store"
        assert found.json()["status"] == "RECORDING"
        month = http.get(f"{PATH}/signals?month=2027-03", headers=secret).json()
        rows = month["signals"]
        assert (
            month["month"] == "2027-03"
            and rows
            and all(not one["times"]["telegram_known"] for one in rows)
        )
        assert all(one["times"]["first_given_to_the_desk_at"] for one in rows)
        for wrong in ("2027-3", "2027-13", "../x", ""):
            path = f"{PATH}/signals?month={wrong}"
            assert http.get(path, headers=secret).status_code == 422
        headers = secret | {"Origin": ORIGIN}
        assert http.post(PATH, headers=headers).status_code == 405


def test_the_night_check_runs_only_for_a_started_record_at_other_hours(
    places, whole
) -> None:
    folder, _ = places
    night = SimpleNamespace(steps=0)

    async def step() -> bool:
        night.steps += 1
        return True

    night.step = step
    now = [datetime(2027, 3, 1, 20, 2, tzinfo=UTC)]  # 01:32 Colombo
    watch = api.NightWatch(night, lambda: folder, clock=lambda: now[0])
    assert not asyncio.run(watch.step())  # not started
    made.write(folder, whole, made.S + DAY_MS)
    assert asyncio.run(watch.step()) and night.steps == 1
    now[0] = datetime(2027, 3, 1, 8, 2, tzinfo=UTC)  # the page's own check has it
    assert not asyncio.run(watch.step()) and night.steps == 1


# ---- the daily check line and the backup ---------------------------------------------------


def test_the_daily_check_line(places, whole) -> None:
    folder, _ = places
    now = made.S + DAY_MS
    made.write(folder, whole, now)
    moment = at(now) + timedelta(minutes=10)
    good = all_hours_check(moment, folder)
    assert good.ready and "RECORDING" in good.detail and "USDT" not in good.detail
    old = all_hours_check(moment + timedelta(hours=1), folder)
    assert not old.ready and "not running" in old.detail
    made.write(folder, whole, now, status="REFUSED: CodeChanged")
    assert not all_hours_check(moment, folder).ready
    said = json.loads((folder / "status.json").read_text())
    for more in ({"fetch_failed": ["BTCUSDT 15m"]}, {"clock_ahead_ms": -90_000}):
        text = json.dumps(said | {"status": "RECORDING"} | more)
        (folder / "status.json").write_text(text)
        assert not all_hours_check(moment, folder).ready
    made.write(folder, whole, now, status="ENDED")
    assert all_hours_check(moment + timedelta(days=9), folder).ready
    (folder / "status.json").write_text("{")
    assert "do not read" in all_hours_check(moment, folder).detail
    (folder / "status.json").unlink()
    assert "has not run yet" in all_hours_check(moment, folder).detail


def test_its_folder_is_in_the_backup_only_when_it_is_named() -> None:
    assert backup.RECORDS[api.FOLDER] and api.FOLDER in backup.LATER
    make = ["--config", "c", "make", *(
        part
        for name in backup.RECORDS
        if name not in backup.LATER
        for part in (f"--{name}", "x")
    )]  # fmt: skip
    assert backup._parser().parse_args(make).all_hours_paper_record_v1 is None
