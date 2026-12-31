"""``all-hours-paper-record-v1`` (#516), its journal, fetch, rounds, marks, freeze and
start. ALL DATA SYNTHETIC: no result about any market, and no real network."""

from __future__ import annotations

import gzip
import json
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
import test_hand_paper_record_516 as made
from trading_platform_api.research import all_hours_data as data
from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import all_hours_record as record
from trading_platform_api.research import all_hours_rounds as rounds
from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.broad_data import DAY_MS, QUARTER
from trading_platform_api.research.broad_hand import TRADED
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.read_only_report import ReadOnlyError

S = made.START_MS
HALF = 2 * QUARTER
MINUTE = 60_000
DAYS = 12
RAW = made.make_rows(made.at_day(DAYS), 7)
ROWS = made.coin_rows(RAW)
HAND = made.freeze_raw()
STEPS = data.STEPS
FEE = "fundingInfo"
KIND = {"klines": None, "fundingRate": data.FUNDING}
FAR = S + 700 * DAY_MS


class World:
    """SYNTHETIC: Binance and this computer's clock. ``hidden``: a row the exchange does
    not give before that time, on its own clock."""

    def __init__(self, now: int, ahead: int = 0) -> None:
        self.now, self.ahead = now, ahead
        self.beside = 7  # a payment's milliseconds beside its full hour
        self.odd: dict[tuple[str, int], int] = {}  # of one payment, another number
        self.hidden: dict[tuple[str, str, int], int] = {}
        self.other: dict[tuple[str, str, int], list[str]] = {}
        self.asked: list[tuple[str, dict[str, str]]] = []
        self.refuses: Callable[[str, str], int | None] = lambda path, coin: None
        self.wakes: dict[int, int] = {}  # asleep from -> until
        self.hours: dict[str, int] = {}  # between payments, where not eight
        self.wrong: tuple[int, int, int] = (0, 0, 0)  # from, until, ahead

    def clock(self) -> int:
        return self.now

    def pause(self, seconds: float) -> None:
        before, self.now = self.now, self.now + int(seconds * 1000)
        for asleep, awake in self.wakes.items():
            if before <= asleep < self.now:
                self.now = max(self.now, awake)

    def answer(self, request: httpx.Request) -> httpx.Response:
        path, asked = request.url.path.split("/")[-1], dict(request.url.params)
        self.asked.append((path, asked))
        assert request.url.host == "fapi.binance.com" and request.method == "GET"
        self.now += 50
        first, last, ahead = self.wrong
        ahead = ahead if first <= self.now < last else self.ahead
        theirs, coin = self.now + ahead, asked.get("symbol", "")
        if (status := self.refuses(path, coin)) is not None:
            return httpx.Response(status, headers={"retry-after": "900"})
        if path == "time":
            return httpx.Response(200, json={"serverTime": theirs})
        if path == FEE:
            return httpx.Response(
                200,
                json=[
                    {"symbol": coin, "fundingIntervalHours": hours}
                    for coin, hours in {"OTHERUSDT": 3, **self.hours}.items()
                ],
            )
        kind = KIND[path] or asked["interval"]
        first, last = int(asked["startTime"]), int(asked["endTime"])
        found: list[Any] = []
        for row in RAW[coin][kind]:
            at = int(row[0])
            place = (coin, kind, at)
            over = at if kind == data.FUNDING else at + STEPS[kind]
            if at > last or over > theirs or self.hidden.get(place, 0) > theirs:
                continue
            row = self.other.get(place, row)
            if kind == data.FUNDING:
                beside = self.odd.get((coin, at), self.beside)
                if first <= at + beside <= last:
                    found.append(
                        {
                            "symbol": coin,
                            "fundingTime": at + beside,
                            "fundingRate": row[1],
                        }
                    )
            elif at >= first:
                found.append([at, *row[1:6], at + STEPS[kind] - 1, "0", 0, "0", "0"])
        return httpx.Response(200, json=found[: int(asked["limit"])])

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.answer))


def saved_yes(folder: Path, what: str, name: str, at: int) -> Path:
    """SYNTHETIC: no comment on #516."""
    path = folder / f"yes-{what}.json"
    body = f"{record.MARKER.format(what)}\nSYNTHETIC. {name}"
    path.write_text(
        json.dumps(
            {
                "html_url": f"{rec.ISSUE}#issuecomment-123456789",
                "body": body,
                "created_at": rec._iso_ms(at),
            }
        )
    )
    return path


FROZEN_AT, YES_AT, BEGUN_AT = S - 9 * HOUR_MS, S - 8 * HOUR_MS, S - 7 * HOUR_MS


def frozen(folder: Path) -> str:
    yes = record.read_yes(saved_yes(folder, "freeze", "x", FROZEN_AT), "freeze", "x")
    return record.freeze(folder, HAND, "c" * 40, yes, FROZEN_AT)


def started(folder: Path, now: int = BEGUN_AT) -> tuple[str, int, int]:
    digest = frozen(folder)
    yes = record.read_yes(saved_yes(folder, "start", digest, YES_AT), "start", digest)
    return record.begin(folder, yes, digest, lambda: now, lambda: ROWS)


def lines(folder: Path) -> list[dict[str, Any]]:
    digest = record.sha((folder / record.START).read_bytes())
    return list(data.Journal(folder, digest).read())


def serve(folder: Path, world: World, until: int) -> dict[str, Any]:
    record.serve(
        folder, world.clock, world.client, world.pause, lambda: world.now < until
    )
    found: dict[str, Any] = json.loads((folder / record.STATUS).read_text())
    return found


def store_at(until: int) -> data.Store:
    """The rows of all coins up to ``until``, as a start copies them."""
    store = data.Store()
    store.warm_up(record._copy(ROWS, S - rec.WARM_UP_DAYS * DAY_MS, until))
    return store


def look(store: data.Store, world: World, until: int, **more: Any) -> dict[str, Any]:
    with world.client() as http:
        found = data.look(
            store,
            data.Exchange(http, world.clock, world.pause),
            until,
            world.now,
            **more,
        )
    store.add({**json.loads(json.dumps(found)), "at": world.now})
    return found


# ---- a morning on the laptop ------------------------------------------------------------------

DAY2 = S + DAY_MS
# 12:00 is an ordinary round. The computer sleeps over 13:00 and wakes at 13:20, sleeps
# over 14:00 and wakes at 14:40, and at 15:00 its clock is 70 seconds behind.
END_AT = DAY2 + 15 * HOUR_MS + 40 * MINUTE


@pytest.fixture(scope="module")
def ran(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, World, dict[str, Any]]:
    folder = tmp_path_factory.mktemp("record")
    started(folder)
    world = World(DAY2 + 11 * HOUR_MS + 50 * MINUTE)
    world.wakes = {
        DAY2 + 12 * HOUR_MS + 50 * MINUTE: DAY2 + 13 * HOUR_MS + 20 * MINUTE,
        DAY2 + 13 * HOUR_MS + 50 * MINUTE: DAY2 + 14 * HOUR_MS + 40 * MINUTE,
    }
    world.wrong = (DAY2 + 15 * HOUR_MS - 5 * MINUTE, END_AT - 12 * MINUTE, 70_000)
    return folder, world, serve(folder, world, END_AT)


def test_each_signal_has_one_mark_and_the_right_one(ran: Any) -> None:
    folder, _, _ = ran
    marks = {
        name: one["mark"]
        for line in lines(folder)
        if line["what"] == "marks"
        for name, one in line["marks"].items()
    }
    by_hour = {name.split("T")[-1][:2]: set() for name in marks}
    for name, mark in marks.items():
        by_hour[name.split("T")[-1][:2]].add(mark)
    own = {
        name.split("T")[-1][:2]: one["own_round"]
        for line in lines(folder)
        if line["what"] == "marks"
        for name, one in line["marks"].items()
    }
    assert own == {"06": False, "12": True, "13": True, "14": False, "15": True}
    assert by_hour == {
        "06": {"rebuilt"},  # of the day before, when nothing ran
        "12": {"in time"},
        "13": {"late"},
        "14": {"rebuilt"},
        "15": {"unknown"},
    }
    assert sum(len(x["marks"]) for x in lines(folder) if x["what"] == "marks") == len(
        marks
    )


def test_the_signal_is_saved_before_the_accounts_with_about_figures(ran: Any) -> None:
    folder, _, _ = ran
    noon = rec._iso_ms(DAY2 + 12 * HOUR_MS)
    found = lines(folder)
    place = next(
        k
        for k, line in enumerate(found)
        if line["what"] == "signals" and line["signals"][0]["signal_at"] == noon
    )
    assert [one["what"] for one in found[place - 1 : place + 3]] == [
        "rows", "signals", "marks", "pages",
    ]  # fmt: skip
    line, name = found[place], f"r2-1h:BNBUSDT:long:{noon}"
    assert line["at"] < DAY2 + 12 * HOUR_MS + 2 * MINUTE
    one = next(row for row in line["signals"] if row["signal_id"] == name)
    close = next(r[4] for r in RAW["BNBUSDT"]["1h"] if int(r[0]) == DAY2 + 11 * HOUR_MS)
    assert one["about"]["entry_price"] == close and one["entry_price"] is None
    assert one["data_complete_at"] > noon
    page = found[place + 2]["pages"][name]
    assert page["signal_close"] == close and page["values"]["day_average"]
    first = next(
        line
        for line in found
        if line["what"] == "answers" and any(a[1] == name for a in line["answers"])
    )
    assert first["close"] == DAY2 + 12 * HOUR_MS + HALF
    told = {a[0]: a[3] for a in first["answers"] if a[1] == name}
    opened = next(
        r[1]
        for r in RAW["BNBUSDT"]["15m"]
        if int(r[0]) == DAY2 + 12 * HOUR_MS + QUARTER
    )
    assert set(told) == {"A", "B"} and told["A"]["entry_price"] == opened
    # Worked out when the entry candle was long over: nothing is "about" any more.
    old = next(
        row for x in found if x["what"] == "signals" for row in x["signals"]
        if row["signal_id"].endswith("T06:00:00Z")
    )  # fmt: skip
    assert old["about"] is None and old["likely_reason"] is None


def test_the_rounds_say_what_one_count_from_the_start_says(ran: Any) -> None:
    folder, world, status = ran
    saved = record.program_of(folder, world.clock).saved
    end = rec._parse(status["last_round"])
    rows = {coin: ah.closed_by(one, end) for coin, one in ROWS.items()}
    whole = ah.state_of(rows, made.FROZEN, S, rec._parse(status["end"]), end)
    assert {k: v[-1][1] for k, v in saved.answers.items()} == rounds.answers_of(whole)
    assert all(len(told) == 1 for told in saved.answers.values())
    assert {k[2] for k in saved.answers} == {rounds.ENTRY, rounds.END}
    refused = [
        v[0][1] for k, v in saved.answers.items()
        if k[0] == "A" and not v[0][1].get("taken", True)
    ]  # fmt: skip
    assert refused and all(one["held"] and one["reason"] != TRADED for one in refused)
    ended = [v[0][1] for k, v in saved.answers.items() if k[2] == rounds.END]
    trades = {ah.name_of(k): t for k, t in whole.accounts["A"].trades.items()}
    for (account, name, stage), told in saved.answers.items():
        if (account, stage) == ("A", rounds.END):
            net = trades[name].net()
            assert told[0][1]["result_after_costs_1_5x_usdt"] == rec._usdt(net)
    assert ended


def test_the_status_shows_no_money_and_no_trades(ran: Any) -> None:
    folder, _, status = ran
    assert status["status"] == "RECORDING" and status["provisional_from"] is None
    text = (folder / record.STATUS).read_text()
    for word in ('usdt"', "trade", "account", "signal", "result"):
        assert word not in text.lower()


def test_a_restart_adds_nothing_and_changes_no_mark(ran: Any, tmp_path: Path) -> None:
    folder, _, _ = ran
    copy = tmp_path / "copy"
    for path in folder.rglob("*"):
        if path.is_file():
            to = copy / path.relative_to(folder)
            to.parent.mkdir(parents=True, exist_ok=True)
            to.write_bytes(path.read_bytes())
    before = lines(copy)
    world = World(END_AT - 5 * MINUTE)
    serve(copy, world, END_AT)
    after = lines(copy)
    assert after[: len(before)] == before
    assert [(x["what"], x["rows"], x["missing"]) for x in after[len(before) :]] == [
        ("rows", {}, {})
    ]


def test_only_public_questions_are_put_and_few(ran: Any) -> None:
    _, world, _ = ran
    assert {path for path, _ in world.asked} == {"time", "klines", "fundingRate", FEE}
    assert all(set(a) <= {"symbol", "interval", "startTime", "endTime", "limit"}
               for _, a in world.asked)  # fmt: skip


# ---- the clock of the marks ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ran_own", "on_disk", "off", "mark"),
    [
        (True, QUARTER - 1, 60_000, "in time"),
        (True, QUARTER, 60_000, "late"),
        (True, QUARTER - 1, 60_001, "unknown"),
        (False, QUARTER - 1, 0, "rebuilt"),
        (False, 9 * QUARTER, 60_001, "unknown"),
    ],
)
def test_both_sides_of_each_border(
    ran_own: bool, on_disk: int, off: int, mark: str
) -> None:
    saved = rounds.Saved(data.Store(), {S} if ran_own else {S + HALF})
    assert rounds.mark_of(saved, ("r2-1h", "BTCUSDT", 1, S), S + on_disk, off) == mark


def test_the_first_mark_and_the_first_not_there_stand() -> None:
    saved = rounds.Saved(data.Store())
    for mark in ("late", "in time"):
        saved.add({"what": "marks", "marks": {"a": {"mark": mark}}})
    assert saved.marks == {"a": {"mark": "late"}}
    nothing = {"what": "rows", "close": S, "rows": {}, "changed": [], "late": [],
               "beside": [], "payment_hours": None}  # fmt: skip
    for when in (S + 1, S + 2):
        saved.add({**nothing, "missing": {"BTCUSDT 1h": [[when, S]]}})
    assert saved.store.missing["BTCUSDT", "1h"] == {S: S + 1}


def test_a_signal_without_its_mark_after_a_crash_is_unknown(
    ran: Any, tmp_path: Path
) -> None:
    folder, world, _ = ran
    program = record.program_of(folder, world.clock)
    other = data.Journal(tmp_path, "x")
    list(other.read())
    name, row = next(iter(program.saved.signals.items()))
    other.add(S, "signals", signals=[row])
    made_new = rounds.Program(
        program.terms,
        data.Journal(tmp_path, "x"),
        rounds.Saved(data.Store()),
        world.clock,
    )
    made_new.load()
    assert made_new.saved.marks == {
        name: {"mark": "unknown", "saved_at": None, "own_round": False}
    }


# ---- a candle that comes later -------------------------------------------------------------------


def program(tmp_path: Path, world: World, until: int, **terms: Any) -> rounds.Program:
    """A program whose rows end at ``until``, without a freeze or start record."""
    found = rounds.Program(
        replace(rounds.Terms(made.FROZEN, S, FAR), **terms),
        data.Journal(tmp_path, "x"),
        rounds.Saved(store_at(until)),
        world.clock,
    )
    found.load()
    return found


def round_at(one: rounds.Program, world: World, at: int) -> dict[str, Any]:
    world.now = at
    with world.client() as http:
        found = one.run(data.Exchange(http, world.clock, world.pause), world.pause)
    assert found is not None
    return found


def test_a_recount_counts_and_the_first_answer_stays(tmp_path: Path) -> None:
    noon = DAY2 + 12 * HOUR_MS
    world = World(noon)
    world.hidden["BNBUSDT", "15m", noon + QUARTER] = noon + 3 * HOUR_MS
    one = program(tmp_path, world, noon)
    round_at(one, world, noon + MINUTE)
    name = f"r2-1h:BNBUSDT:long:{rec._iso_ms(noon)}"
    mark = one.saved.marks[name]
    # Waiting: a later one has not come either. The round waits, then goes on.
    status = round_at(one, world, noon + HALF + MINUTE)
    assert world.now > noon + HALF + MINUTE + rounds.PATIENCE
    assert status["not_in_yet"] == {"BNBUSDT 15m": 1}
    assert status["provisional_from"] == rec._iso_ms(noon + QUARTER)
    first = one.saved.answers["A", name, rounds.ENTRY]
    assert not first[0][1]["taken"] and "candle" in first[0][1]["reason"]
    round_at(one, world, noon + 2 * HALF + MINUTE)
    assert one.saved.store.missing["BNBUSDT", "15m"].keys() == {noon + QUARTER}
    status = round_at(one, world, noon + 3 * HOUR_MS + MINUTE)
    told = one.saved.answers["A", name, rounds.ENTRY]
    assert [answer["taken"] for _, answer in told] == [False, True]
    assert told[0] == first[0] and one.saved.marks[name] == mark
    assert mark["mark"] == "in time" and status["provisional_from"] is None
    whole = ah.state_of(ROWS, made.FROZEN, S, FAR, noon + 3 * HOUR_MS)
    assert {
        k: v[-1][1] for k, v in one.saved.answers.items() if v[-1][1]
    } == rounds.answers_of(whole)
    again = record.data.Journal(tmp_path, "x")
    assert [x["what"] for x in again.read()].count("signals") >= 2


def test_a_signal_that_a_recount_no_longer_has(tmp_path: Path) -> None:
    noon = DAY2 + 12 * HOUR_MS
    world = World(noon)
    one = program(tmp_path, world, noon + HALF)
    round_at(one, world, noon + HALF + MINUTE)
    name = f"r2-1h:BNBUSDT:long:{rec._iso_ms(noon)}"
    told = one.saved.answers["A", name, rounds.ENTRY]
    held = one.saved.store.rows["BNBUSDT", "1h"]
    at = noon - HOUR_MS
    row = held[at]

    def again() -> None:
        one.tell_signals(noon + HALF, 0)
        one.tell_answers(noon + HALF)

    held[at] = (row[0], *["30000"] * 4, row[5])
    again()
    assert one.saved.gone == {name} and name in one.saved.signals
    held[at] = row
    again()
    # The other price made a signal of its own, which is gone now.
    assert one.saved.gone and all("t1-4h:BNBUSDT:short" in n for n in one.saved.gone)
    first = told[0][1]
    assert first["taken"] and [answer for _, answer in told] == [first, None, first]
    count = one.journal.count
    again()
    assert one.journal.count == count


def test_a_candle_that_comes_two_minutes_later_is_still_in_time(tmp_path: Path) -> None:
    noon = DAY2 + 12 * HOUR_MS
    world = World(noon)
    world.hidden["BNBUSDT", "1h", noon - HOUR_MS] = noon + 3 * MINUTE
    one = program(tmp_path, world, noon - HOUR_MS)
    round_at(one, world, noon + MINUTE)
    mark = one.saved.marks[f"r2-1h:BNBUSDT:long:{rec._iso_ms(noon)}"]
    assert mark["mark"] == "in time" and mark["saved_at"] > rec._iso_ms(
        noon + 3 * MINUTE
    )
    other = one.saved.marks[f"r2-1h:XRPUSDT:long:{rec._iso_ms(noon)}"]
    assert other["saved_at"] < rec._iso_ms(noon + 2 * MINUTE)  # it did not wait


def test_a_trade_over_a_payment_that_never_comes_is_named(tmp_path: Path) -> None:
    lost = DAY2  # the trade of 06:00 the day before is open over it
    world = World(S)
    one = program(tmp_path, world, DAY2 - HOUR_MS)
    world.hidden["ETHUSDT", data.FUNDING, lost] = FAR
    round_at(one, world, DAY2 + 9 * HOUR_MS)
    name = "r2-1h:ETHUSDT:long:2027-02-28T06:00:00Z"
    assert ("A", name, rounds.UNPAID) not in one.saved.answers
    store = one.saved.store
    since = store.missing["ETHUSDT", data.FUNDING][lost]
    world.now = since + data.ASKED_FOR
    one.tell_answers(DAY2 + 9 * HOUR_MS)
    named = {k: v[0][1] for k, v in one.saved.answers.items() if k[2] == rounds.UNPAID}
    assert named == {
        (account, name, rounds.UNPAID): {
            "payments_missing": [rec._iso_ms(lost)],
            "of_these_beside_their_hour": [],
        }
        for account in "AB"
    }
    # One at the moment of the exit is paid, one at that of the entry is not.
    state = ah.state_of(ROWS, made.FROZEN, S, FAR, DAY2 + 9 * HOUR_MS)
    trade = next(iter(state.accounts["A"].trades.values()))
    for at, count in ((trade.entry, 0), (trade.out, 2), (trade.out + 1, 0)):
        told = rounds.answers_of(state, {"ETHUSDT": [at]})
        assert sum(k[2] == rounds.UNPAID for k in told) == count


def test_a_fault_in_the_evidence_stops_neither_signal_nor_accounts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fault(*_: Any) -> dict[str, Any]:
        raise KeyError("x")

    monkeypatch.setattr(rounds, "pages_of", fault)
    world = World(S)
    at = S + 6 * HOUR_MS
    one = program(tmp_path, world, at + HALF)
    round_at(one, world, at + HALF + MINUTE)
    assert len(one.saved.signals) == 1 and len(one.saved.answers) == 2
    assert list(one.saved.pages.values()) == [
        {"status": "NOT_KNOWN", "reason": "KeyError"}
    ]


@pytest.mark.parametrize("which", ["last", "stopped"])
def test_nothing_from_the_end_on(tmp_path: Path, which: str) -> None:
    end = DAY2 + 12 * HOUR_MS + (0 if which == "stopped" else 12 * HOUR_MS)
    world = World(end)
    one = program(tmp_path, world, end - HOUR_MS, **{which: end})
    world.hidden["ADAUSDT", "15m", end - QUARTER] = FAR
    status = round_at(one, world, end + 5 * HOUR_MS)
    assert status["status"] == "ENDING"  # one candle is still asked for
    status = round_at(one, world, end + 8 * DAY_MS)
    assert max(one.saved.store.rows["BTCUSDT", "15m"]) == end - QUARTER
    assert max(one.saved.store.rows["BTCUSDT", "1h"]) == end - HOUR_MS
    assert max(one.saved.store.rows["BTCUSDT", data.FUNDING]) <= end
    assert status["status"] == {"last": "ENDED", "stopped": "STOPPED"}[which]
    # The signal at noon would enter after the stop.
    assert all(row["entry_at"] < rec._iso_ms(end) for row in one.saved.signals.values())
    if which == "stopped":
        entry = one.saved.answers[
            "A", "r2-1h:ETHUSDT:long:2027-02-28T06:00:00Z", "ENTRY"
        ]
        assert entry[0][1]["taken"]  # what was taken before it stays


def test_the_candle_that_closes_at_the_start_counts() -> None:
    """Reading 8, with a start moved onto a made-up signal's day."""
    keys = ah.state_of(ROWS, made.FROZEN, S, FAR, S + 5 * DAY_MS).accounts["A"].answers
    day = next(a.key[3] for a in keys if a.key[3] % DAY_MS == 0)
    terms = rounds.Terms(made.FROZEN, day, FAR)
    heard = rounds.signals_at(ROWS, terms, day)
    assert heard.signals and {key[3] for key in heard.signals} == {day}
    assert not rounds.signals_at(ROWS, replace(terms, start=day + DAY_MS), day).signals


# ---- the fetch ------------------------------------------------------------------------------------


def test_waiting_missing_final_and_late() -> None:
    begun = S + HOUR_MS
    store, world = store_at(begun), World(begun + 2 * HOUR_MS)
    place, at = ("SOLUSDT", "15m"), begun + QUARTER
    world.hidden[(*place, at)] = begun + 8 * DAY_MS
    found = look(store, world, begun + 2 * QUARTER)
    assert not found["missing"] and store.open_gaps(begun + HALF, world.now) == {
        place: [at]
    }
    found = look(store, world, begun + HOUR_MS)
    since = found["missing"]["SOLUSDT 15m"][0][0]
    assert found["missing"] == {"SOLUSDT 15m": [(since, at)]}
    assert not store.is_final(place, at, since + data.ASKED_FOR - 1)
    assert store.is_final(place, at, since + data.ASKED_FOR)
    # Asked for again, and only it: the first answer's time stands.
    world.asked.clear()
    assert not look(store, world, begun + HOUR_MS)["missing"]
    assert {a["symbol"] for p, a in world.asked if p == "klines"} == {"SOLUSDT"}
    world.now = since + data.ASKED_FOR
    look(store, world, begun + 6 * DAY_MS)
    assert not store.open_gaps(begun + 6 * DAY_MS, world.now)
    # It comes after the seven days, with another question: logged, not used.
    del world.hidden[(*place, at)]
    store.missing[place][at + 40 * QUARTER] = world.now  # SYNTHETIC: a second gap
    del store.rows[place][at + 40 * QUARTER]
    world.now += MINUTE
    store.missing[place][at - QUARTER] = world.now  # asks from before the first gap
    del store.rows[place][at - QUARTER]
    found = look(store, world, begun + 6 * DAY_MS)
    assert [one[:2] for one in found["late"]] == [place]
    assert at not in store.rows[place] and (*place, at) in store.late
    assert at - QUARTER in store.rows[place]


def test_a_candle_within_the_seven_days_is_used() -> None:
    begun = S + HOUR_MS
    store, world = store_at(begun), World(begun + 2 * HOUR_MS)
    place, at = ("SOLUSDT", "1h"), begun
    world.hidden[(*place, at)] = begun + 6 * DAY_MS
    look(store, world, begun + 2 * HOUR_MS)
    assert list(store.missing[place]) == [at]
    world.now = begun + 6 * DAY_MS + MINUTE
    look(store, world, begun + 6 * DAY_MS)
    assert at in store.rows[place] and not store.missing[place]
    assert store.received[place][at] > begun + 6 * DAY_MS


def test_the_first_candle_stands_and_another_is_logged_once() -> None:
    begun = S + HOUR_MS
    store, world = store_at(begun), World(begun + 2 * HOUR_MS)
    look(store, world, begun + HOUR_MS)
    first = store.rows["BTCUSDT", "15m"][begun + QUARTER]
    world.other["BTCUSDT", "15m", begun + QUARTER] = [
        str(begun + QUARTER), "9", "9", "9", "9", "1",
    ]  # fmt: skip
    store.missing["BTCUSDT", "15m"][begun] = world.now  # SYNTHETIC: asks from there on
    del store.rows["BTCUSDT", "15m"][begun]
    found = look(store, world, begun + HOUR_MS)
    assert [one[:2] for one in found["changed"]] == [("BTCUSDT", "15m")]
    assert store.rows["BTCUSDT", "15m"][begun + QUARTER] == first
    store.missing["BTCUSDT", "15m"][begun] = world.now
    del store.rows["BTCUSDT", "15m"][begun]
    assert not look(store, world, begun + HOUR_MS)["changed"]


@pytest.mark.parametrize("beside", [7, -7])
def test_payments_a_full_page_and_one_between_the_regular_times(
    monkeypatch: pytest.MonkeyPatch, beside: int
) -> None:
    begun = S + HOUR_MS
    store, world = store_at(begun), World(S + 11 * DAY_MS + MINUTE)
    world.beside = beside
    monkeypatch.setattr(data, "PAGE", 100)
    look(store, world, S + 11 * DAY_MS)
    for kind, step in STEPS.items():
        due = [at for at in store.rows["ADAUSDT", kind] if at >= begun]
        until = S + 11 * DAY_MS + (1 if kind == data.FUNDING else 0)
        assert sorted(due) == list(range(begun + -begun % step, until, step))
    extra = S + 10 * DAY_MS + HOUR_MS
    monkeypatch.setitem(
        RAW["ADAUSDT"], "funding",
        sorted([*RAW["ADAUSDT"]["funding"], [str(extra), "0.0003"]], key=lambda r: int(r[0])),
    )  # fmt: skip
    found = look(store, world, S + 11 * DAY_MS)
    assert found["rows"] == {
        "ADAUSDT funding": [
            (found["rows"]["ADAUSDT funding"][0][0], (str(extra), "0.0003"))
        ]
    }
    assert store.coins()["ADAUSDT"].funding[-1][0] == S + 11 * DAY_MS


@pytest.mark.parametrize("beside", [7, -7])
def test_a_payment_at_the_border_of_the_question(beside: int) -> None:
    at, world = S + 8 * HOUR_MS, World(S + DAY_MS)
    world.beside = beside
    with world.client() as http:
        exchange = data.Exchange(http, world.clock, world.pause)
        place = ("ADAUSDT", data.FUNDING)
        assert [r[1][0] for r in exchange.rows(place, at, at + 1)] == [str(at)]
        assert exchange.rows(place, at + 1, at + HOUR_MS) == []
        assert exchange.rows(place, at - HOUR_MS, at) == []


def test_payments_are_due_when_the_exchange_lists_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    begun = S + HOUR_MS
    store, world = store_at(begun), World(S + 9 * HOUR_MS)
    look(store, world, S + 9 * HOUR_MS)
    assert not store.missing["ADAUSDT", data.FUNDING]  # every eight hours
    # From here on every four, listed first when the program runs again at 21:00. What
    # was due in between nobody can say, so 12:00 and 20:00 are no gaps.
    world.hours, world.now = {"ADAUSDT": 4}, S + 21 * HOUR_MS
    look(store, world, S + 21 * HOUR_MS)
    assert store._hours("ADAUSDT", S + 12 * HOUR_MS) == 8
    world.now = DAY2 + 9 * HOUR_MS
    found = look(store, world, DAY2 + 9 * HOUR_MS)
    # 00:00 and 08:00 are there, so 04:00 is missed.
    assert [at for _, at in found["missing"]["ADAUSDT funding"]] == [DAY2 + 4 * HOUR_MS]
    assert set(found["missing"]) == {"ADAUSDT funding"}
    assert store.open_gaps(DAY2 + 9 * HOUR_MS, world.now) == {
        ("ADAUSDT", data.FUNDING): [DAY2 + 4 * HOUR_MS]
    }
    world.refuses = lambda path, coin: 500 if path == FEE else None
    found = look(store, world, DAY2 + 9 * HOUR_MS)
    assert found["payment_hours"] is None and "payment times" in found["failed"]
    assert store._hours("ADAUSDT", DAY2 + 8 * HOUR_MS) == 4
    # Back to eight later: what was listed at the time stands.
    world.refuses, world.hours = lambda path, coin: None, {}
    world.now = DAY2 + 20 * HOUR_MS
    look(store, world, DAY2 + 20 * HOUR_MS)
    hours = [store._hours("ADAUSDT", DAY2 + k * HOUR_MS) for k in (4, 12, 20)]
    assert hours == [4, 8, 8]


def test_no_candle_that_is_not_over_and_none_of_a_coin_that_fails() -> None:
    begun = S + HOUR_MS
    store, world = store_at(begun), World(begun + HOUR_MS - 5 * MINUTE)
    world.refuses = lambda path, coin: 500 if coin == "XRPUSDT" else None
    found = look(store, world, begun + 2 * HALF - QUARTER)
    assert found["failed"] == dict.fromkeys(
        ("XRPUSDT", "XRPUSDT funding"), "HTTPStatusError"
    )
    assert max(store.rows["BTCUSDT", "15m"]) == begun + 2 * QUARTER
    assert max(store.rows["XRPUSDT", "15m"]) == begun - QUARTER
    assert not store.missing["XRPUSDT", "15m"]
    assert store.waiting(begun + HALF) == ["XRPUSDT"]
    assert store.waiting(begun + 12 * HOUR_MS) == []  # it is not waited for any more


def test_a_payment_beside_its_hour_holds_back_nothing_and_is_named(
    tmp_path: Path,
) -> None:
    world = World(S)
    world.odd["ETHUSDT", DAY2] = 1500
    one = program(tmp_path, world, DAY2 - HOUR_MS)
    for hours in (1, 9):
        status = round_at(one, world, DAY2 + hours * HOUR_MS + MINUTE)
    store = one.saved.store
    rate = next(r[1] for r in RAW["ETHUSDT"]["funding"] if int(r[0]) == DAY2)
    assert store.beside["ETHUSDT"] == {DAY2 + 1500: rate}
    assert max(store.rows["ETHUSDT", "15m"]) == DAY2 + 9 * HOUR_MS - QUARTER
    paid = store.rows["ETHUSDT", data.FUNDING]
    assert DAY2 not in paid and DAY2 + 8 * HOUR_MS in paid
    assert status["fetch_failed"] == []
    assert status["not_in_yet"] == {"ETHUSDT funding": 1}
    assert status["payments_beside_their_hour"] == {"ETHUSDT": 1}
    kept = [
        x["beside"] for x in data.Journal(tmp_path, "x").read() if x["what"] == "rows"
    ]
    assert [x for x in kept if x] == [[["ETHUSDT", DAY2 + 1500, rate]]]
    world.now = store.missing["ETHUSDT", data.FUNDING][DAY2] + data.ASKED_FOR
    one.tell_answers(DAY2 + 9 * HOUR_MS)
    named = [v[-1][1] for k, v in one.saved.answers.items() if k[2] == rounds.UNPAID]
    day = [rec._iso_ms(DAY2)]
    assert named and all(
        x == {"payments_missing": day, "of_these_beside_their_hour": day} for x in named
    )


def test_payments_that_fail_hold_back_no_candle() -> None:
    begun = S + HOUR_MS
    store, world = store_at(begun), World(S + 9 * HOUR_MS)
    world.refuses = lambda path, coin: (
        500 if (path, coin) == ("fundingRate", "XRPUSDT") else None
    )
    found = look(store, world, S + 9 * HOUR_MS)
    assert found["failed"] == {"XRPUSDT funding": "HTTPStatusError"}
    assert max(store.rows["XRPUSDT", "15m"]) == S + 9 * HOUR_MS - QUARTER


def test_what_failed_first_is_still_named_after_a_wait(tmp_path: Path) -> None:
    world = World(S)
    one = program(tmp_path, world, DAY2 + 12 * HOUR_MS)
    world.hidden["BNBUSDT", "15m", DAY2 + 12 * HOUR_MS + QUARTER] = FAR
    until = DAY2 + 12 * HOUR_MS + HALF
    failing = {"XRPUSDT": until + 2 * MINUTE}
    world.refuses = lambda path, coin: (
        500 if path == FEE or world.now < failing.get(coin, 0) else None
    )
    status = round_at(one, world, until + MINUTE)
    assert len([a for a in world.asked if a[0] == FEE]) == 1
    assert status["fetch_failed"] == ["payment times"]  # XRP came with a later question


# ---- the journal ------------------------------------------------------------------------------------


def test_each_day_is_packed_and_no_line_can_be_changed(tmp_path: Path) -> None:
    journal = data.Journal(tmp_path, "start")
    assert list(journal.read()) == []
    for k in range(3):
        journal.add(S + k * DAY_MS, "rows", k=k)
    days = tmp_path / data.DAYS
    assert sorted(p.name for p in days.iterdir()) == [
        "2027-02-28.jsonl.gz", "2027-03-01.jsonl.gz", "2027-03-02.jsonl",
    ]  # fmt: skip
    journal.add(S, "rows", k=3)  # the clock went back: the open day goes on
    again = data.Journal(tmp_path, "start")
    assert [line["k"] for line in again.read()] == [0, 1, 2, 3]
    assert (again.before, again.count, again.day) == (
        journal.before, journal.count, "2027-03-02",
    )  # fmt: skip
    with pytest.raises(ReadOnlyError, match="BROKEN_JOURNAL"):
        list(data.Journal(tmp_path, "other").read())
    path = days / "2027-03-01.jsonl.gz"
    raw = gzip.decompress(path.read_bytes())
    path.write_bytes(gzip.compress(raw.replace(b'"k":1', b'"k":7')))
    with pytest.raises(ReadOnlyError, match="BROKEN_JOURNAL"):
        list(data.Journal(tmp_path, "start").read())


def test_what_a_crash_leaves(tmp_path: Path) -> None:
    journal = data.Journal(tmp_path, "start")
    list(journal.read())
    journal.add(S, "rows", k=0)
    path = tmp_path / data.DAYS / "2027-02-28.jsonl"
    whole = path.read_bytes()
    path.write_bytes(whole + b'{"n":1,"bef')
    again = data.Journal(tmp_path, "start")
    assert [line["k"] for line in again.read()] == [0]
    again.add(S + 1, "rows", k=1)
    assert [line["k"] for line in data.Journal(tmp_path, "start").read()] == [0, 1]
    # Packed, but the plain file is still there.
    path.with_name(f"{path.name}.gz").write_bytes(gzip.compress(path.read_bytes()))
    last = data.Journal(tmp_path, "start")
    assert [line["k"] for line in last.read()] == [0, 1]
    last.add(S + DAY_MS, "rows", k=2)
    assert [line["k"] for line in data.Journal(tmp_path, "start").read()] == [0, 1, 2]


@pytest.mark.parametrize("cut_fails", [False, True])
def test_a_line_that_is_not_surely_on_disk_is_taken_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut_fails: bool
) -> None:
    journal = data.Journal(tmp_path, "start")
    list(journal.read())
    journal.add(S, "rows", k=0)
    sync, faults = data.os.fsync, [OSError(28, "SYNTHETIC: full")] * (1 + cut_fails)

    def full(handle: int) -> None:
        if faults:
            raise faults.pop()
        sync(handle)

    monkeypatch.setattr(data.os, "fsync", full)
    for _ in range(1 + cut_fails):
        with pytest.raises(OSError, match="full"):
            journal.add(S + 1, "rows", k=1)
    journal.add(S + DAY_MS, "rows", k=2)
    assert [x["k"] for x in data.Journal(tmp_path, "start").read()] == [0, 2]


def test_a_new_day_whose_first_line_fails_leaves_no_second_open_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = data.Journal(tmp_path, "start")
    list(journal.read())
    journal.add(S, "rows", k=0)

    done = []

    def full(_: int) -> None:
        if done:  # the day before is packed; then the disk is full
            raise OSError(28, "SYNTHETIC: full")
        done.append(1)

    with monkeypatch.context() as patch:
        patch.setattr(data.os, "fsync", full)
        with pytest.raises(OSError, match="full"):
            journal.add(S + DAY_MS, "rows", k=1)
    journal.add(S + 2 * DAY_MS, "rows", k=2)
    assert [x["k"] for x in data.Journal(tmp_path, "start").read()] == [0, 2]


# ---- freeze, start and stop ----------------------------------------------------------------------------


def test_the_sentences_are_those_of_addition_1() -> None:
    folder = library.TEXTS_FOLDER
    text = (folder / "broad-signal-all-hours-readings-addition-1.md").read_text("utf-8")
    for sentence in record.SENTENCES.values():
        assert f'"{sentence}"' in text
    assert set(record.SENTENCES) == {"T1", "R2", "T3", "C", "D"}


def test_freeze_and_start_fix_everything(tmp_path: Path) -> None:
    digest, start, end = started(tmp_path)
    assert (start, rec._iso_ms(end)) == (S, "2029-02-28T00:00:00Z")
    facts = json.loads((tmp_path / record.FREEZE).read_text())
    assert facts["code_sha256"] == record.code_sha256()
    assert all(one in facts["sources"] for one in (*KIND, FEE, "time"))
    assert facts["running_record"]["freeze_sha256"] == made.FROZEN.sha256
    assert facts["running_record"]["order_minimums_read_on"] == "2026-12-27"
    copied = json.loads(gzip.decompress((tmp_path / record.WARM_UP).read_bytes()))
    first, last = S - rec.WARM_UP_DAYS * DAY_MS, BEGUN_AT
    for name, rows in copied.items():
        step = 0 if name.endswith("funding") else STEPS[name.split(" ")[1]]
        assert first <= int(rows[0][0]) and int(rows[-1][0]) + step <= last
    assert digest == record.sha((tmp_path / record.START).read_bytes())
    with pytest.raises(ReadOnlyError, match="FROZEN_BEFORE"):
        frozen(tmp_path)
    yes = record.Yes("x", YES_AT, "x")
    freeze_sha = record.sha((tmp_path / record.FREEZE).read_bytes())
    with pytest.raises(ReadOnlyError, match="STARTED_BEFORE"):
        record.begin(tmp_path, yes, freeze_sha, lambda: BEGUN_AT, lambda: ROWS)


def test_a_start_that_must_not_be(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    digest = frozen(tmp_path)

    def begin(yes_at: int = YES_AT, now: int = BEGUN_AT, **more: Any) -> None:
        clock = more.get("clock", lambda: now)
        rows = more.get("rows", ROWS)
        yes = record.Yes("x", yes_at, "x")
        record.begin(tmp_path, yes, more.get("sha", digest), clock, lambda: rows)
        raise AssertionError

    with pytest.raises(ReadOnlyError, match="NEEDS_A_NEW_YES"):
        begin(now=S)
    times = iter([S - 1, S])  # midnight passes while the rows are copied
    with pytest.raises(ReadOnlyError, match="NEEDS_A_NEW_YES"):
        begin(clock=lambda: next(times))
    with pytest.raises(ReadOnlyError, match="older than the freeze"):
        begin(yes_at=FROZEN_AT)
    with pytest.raises(ReadOnlyError, match="WRONG_RECORD"):
        begin(sha="0" * 64)
    short = {
        coin: replace(
            one,
            quarters=[r for r in one.quarters if int(r[0]) >= S - 5 * DAY_MS],
            hours=[r for r in one.hours if int(r[0]) >= S - 5 * DAY_MS],
        )
        if coin == "XRPUSDT"
        else one
        for coin, one in ROWS.items()
    }
    with pytest.raises(ReadOnlyError, match="NOT_SET_UP: too few rows for XRPUSDT"):
        begin(rows=short)
    monkeypatch.setattr(record, "code_sha256", lambda: "0" * 64)
    with pytest.raises(ReadOnlyError, match="OTHER_CODE"):
        begin()
    assert not (tmp_path / record.START).exists()


def test_a_yes_for_midnight_itself_starts_a_day_later() -> None:
    facts = {"written_at_ms": 0}
    assert record.start_of(record.Yes("x", S, "x"), facts, S) == S + DAY_MS
    assert record.start_of(record.Yes("x", S - 1, "x"), facts, S - 1) == S


def test_only_the_right_comment_is_a_yes(tmp_path: Path) -> None:
    path = saved_yes(tmp_path, "start", "abc", YES_AT)
    assert record.read_yes(path, "start", "abc").created == YES_AT
    for what, name in (("freeze", "abc"), ("start", "abd")):
        with pytest.raises(ReadOnlyError, match="WRONG_APPROVAL"):
            record.read_yes(path, what, name)
    with pytest.raises(ReadOnlyError, match="NEEDS_A_YES"):
        record.read_yes(None, "start", "abc")


def test_a_stop_is_written_once_and_ends_the_program(tmp_path: Path) -> None:
    started(tmp_path)
    yes = record.Yes("x", S + HOUR_MS, "x")
    with pytest.raises(ReadOnlyError, match="NOT_RUNNING"):
        record.stop(tmp_path, yes, S)
    world = World(S + 6 * HOUR_MS + 25 * MINUTE)
    at = record.stop(tmp_path, yes, S + 6 * HOUR_MS + 40 * MINUTE)
    assert at == S + 6 * HOUR_MS + HALF
    with pytest.raises(ReadOnlyError, match="STOPPED_BEFORE"):
        record.stop(tmp_path, yes, S + 7 * HOUR_MS)
    status = serve(tmp_path, world, S + 9 * HOUR_MS)
    assert status["status"] == "STOPPED"
    assert status["last_round"] == rec._iso_ms(S + 6 * HOUR_MS + HALF)
    assert sum(path == "time" for path, _ in world.asked) == 2  # 06:00 and 06:30


# ---- the program ------------------------------------------------------------------------------------------


def test_it_puts_no_question_before_the_start_record(tmp_path: Path) -> None:
    frozen(tmp_path)
    world = World(S)
    record.serve(
        tmp_path,
        world.clock,
        world.client,
        world.pause,
        lambda: world.now < S + HOUR_MS,
    )
    assert not world.asked and not (tmp_path / record.STATUS).exists()


def test_other_code_or_another_copy_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(record, "code_sha256", lambda: "0" * 64)
        with pytest.raises(ReadOnlyError, match="OTHER_CODE"):
            record.program_of(tmp_path, lambda: S)
    (tmp_path / record.HAND).write_bytes(HAND + b" ")
    with pytest.raises(ReadOnlyError, match="WRONG_RECORD: hand-freeze.json"):
        record.program_of(tmp_path, lambda: S)
    (tmp_path / record.HAND).write_bytes(HAND)
    path = tmp_path / record.WARM_UP
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(ReadOnlyError, match="WRONG_RECORD: warm-up"):
        record.program_of(tmp_path, lambda: S)


def test_it_waits_as_long_as_the_exchange_asks(tmp_path: Path) -> None:
    started(tmp_path)
    begun = S - 3 * HOUR_MS + 2 * MINUTE
    world = World(begun)
    world.refuses = lambda path, coin: 429 if world.now < begun + 5 * MINUTE else None
    record.serve(tmp_path, world.clock, world.client, world.pause,
                 lambda: world.now < begun + 14 * MINUTE)  # fmt: skip
    assert len(world.asked) == 1
    status = json.loads((tmp_path / record.STATUS).read_text())
    assert status["status"] == "ASKED_TO_WAIT"
    status = serve(tmp_path, world, begun + 20 * MINUTE)
    assert status["status"] == "WAITING_FOR_START" and len(world.asked) > 10


def test_a_round_that_fails_is_tried_again_after_a_minute(tmp_path: Path) -> None:
    started(tmp_path)
    begun = S - 3 * HOUR_MS + 2 * MINUTE
    world = World(begun)
    world.refuses = lambda path, coin: 503 if path == "time" else None
    status = serve(tmp_path, world, begun + 5 * MINUTE)
    assert status["status"] == "ROUND_FAILED: HTTPStatusError"
    assert 3 <= len(world.asked) <= 5


@pytest.mark.parametrize("ahead", [-5 * MINUTE, 5 * MINUTE])
def test_a_wrong_clock_does_not_move_the_rounds(tmp_path: Path, ahead: int) -> None:
    """Behind the exchange or before it by five minutes: the exchange's clock says which
    half hour is over, and no half hour is left out."""
    started(tmp_path)
    begun = S - 3 * HOUR_MS + 10 * MINUTE
    world = World(begun, ahead)
    status = serve(tmp_path, world, begun + HOUR_MS)
    ran_for = [line["close"] for line in lines(tmp_path)]
    assert ran_for == [S - 3 * HOUR_MS + k * HALF for k in range(3)]
    assert status["clock_ahead_ms"] == pytest.approx(ahead, abs=60)
    asked = [world.asked[k][0] for k in range(len(world.asked))]
    assert asked.count("time") <= 3 + (12 if ahead < 0 else 0)


def test_the_service_is_off_unless_it_is_switched_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def slept(_: float) -> None:
        raise SystemExit

    monkeypatch.delenv(record.ENABLE_ENV, raising=False)
    monkeypatch.setattr(record.time, "sleep", slept)
    monkeypatch.setattr(record, "serve", lambda *_: pytest.fail("it ran"))
    with pytest.raises(SystemExit):
        record.main()


def test_the_hash_covers_every_file_that_the_program_uses() -> None:
    code = (
        "import sys, trading_platform_api.research.all_hours_record as r;"
        "print(*(m.__file__ for n, m in sys.modules.items()"
        " if n.startswith('trading_platform_api.') and '.research' not in n))"
    )
    found = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.split()
    package = Path(record.__file__).parent.parent
    names = {Path(one).relative_to(package).as_posix() for one in found}
    assert {n for n in names if not n.endswith("__init__.py")} == set(record.BESIDE)


def test_a_refusal_is_the_last_word_of_the_status(tmp_path: Path) -> None:
    started(tmp_path)
    begun = S - 3 * HOUR_MS + 2 * MINUTE
    world = World(begun)
    before = serve(tmp_path, world, begun + 5 * MINUTE)
    (tmp_path / record.STOP).write_text('{"record_id": "SYNTHETIC"}')
    with pytest.raises(ReadOnlyError, match="WRONG_RECORD"):
        serve(tmp_path, world, begun + HOUR_MS)
    status = json.loads((tmp_path / record.STATUS).read_text())
    assert before["status"] == "WAITING_FOR_START"
    assert status["status"] == "REFUSED: WRONG_RECORD"
