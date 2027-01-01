"""The data behind the paper record screen (#516). ALL DATA SYNTHETIC: no result about
any market."""

from __future__ import annotations

import asyncio
import copy
import json
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from test_hand_paper_record_516 import (
    FROZEN,
    START_MS,
    at_day,
    coin_rows,
    documents,
    freeze_raw,
    make_rows,
    ms,
)
from test_signal_engine import FakeSpot
from test_spot_research_api import client_for
from trading_platform_api import futures_api
from trading_platform_api import hand_paper_record_api as own
from trading_platform_api import hand_paper_record_desk_api as api
from trading_platform_api import hand_signal_check as service
from trading_platform_api.research import daily_check
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import hand_record_desk as desk
from trading_platform_api.research.broad_data import DAY_MS, QUARTER
from trading_platform_api.research.futures_data import HOUR_MS

D = Decimal
DAYS = 12


@pytest.fixture(scope="module")
def raw() -> dict[str, Any]:
    return make_rows(at_day(DAYS, 60))


@pytest.fixture(scope="module")
def rows(raw) -> dict[str, rec.CoinRows]:
    return coin_rows(raw)


@pytest.fixture(scope="module")
def later(rows) -> rec.HandRun:
    """What the record itself says once all the days are in."""
    return rec.hand_replay(rows, FROZEN, START_MS + DAYS * DAY_MS)


def moment(at: int, seconds: int = 60) -> datetime:
    return datetime.fromtimestamp(at / 1000 + seconds, UTC)


def cut_rows(rows, at: int) -> dict[str, rec.CoinRows]:
    return {coin: desk.closed_by(one, at) for coin, one in rows.items()}


def checked(
    rows, at: int, now: datetime | None = None, calendars: Any = ()
) -> dict[str, Any]:
    """The check at ``at``: the record's files of that morning, then newer candles."""
    stored = cut_rows(rows, at - at % DAY_MS + 2 * HOUR_MS)
    newer = {
        coin: desk.Newer(one.quarters[-1500:], one.hours[-1500:], one.funding)
        for coin, one in cut_rows(rows, at).items()
    }
    return desk.check(stored, newer, FROZEN, now or moment(at), calendars)


def closes_with_a_signal(later: rec.HandRun) -> list[int]:
    """The full hours at which the later record heard a signal he could take."""
    found = {
        o.now
        for o in later.group.outcomes
        if desk.FIRST_CHECK <= o.now % DAY_MS <= desk.LAST_SIGNAL
        and o.now >= START_MS + DAY_MS
    }
    return sorted(found)


# ---- a signal read at the close itself ------------------------------------------------


def test_a_signal_read_at_its_close_is_the_one_the_record_hears_later(
    rows, later
) -> None:
    keys = {member.name: key for key, member in later.members.items()}
    closes = set()
    for name in keys:  # each rule by itself: the first five closes with its signals
        own_closes = {o.now for o in later.group.outcomes if o.member == name}
        closes |= set(sorted(own_closes & set(closes_with_a_signal(later)))[:5])
    seen = 0
    for at in sorted(closes):
        want = {
            desk.signal_id(keys[o.member], o.enter.coin, o.enter.side, o.now)
            for o in later.group.outcomes
            if o.now == at
        }
        found = [
            s for s in checked(rows, at)["signals"] if s["signal_at"] == rec._iso_ms(at)
        ]
        assert {s["signal_id"] for s in found} == want
        assert all(s["state"] == "WAITING_FOR_ENTRY" for s in found)
        # Nothing is known of the entry before it: no price, no size.
        assert all(s["entry_price"] is s["size_usdt"] is None for s in found)
        assert all((s["about"] is None) != (s["likely_reason"] is None) for s in found)
        seen += len(found)
    assert seen >= 12


def test_a_quiet_close_gives_no_signal(rows, later) -> None:
    loud = set(closes_with_a_signal(later))
    first = START_MS + 5 * DAY_MS
    quiet = [
        at
        for at in range(first + 3 * HOUR_MS, first + 17 * HOUR_MS, HOUR_MS)
        if at not in loud
    ]
    assert quiet
    for at in quiet[:4]:
        found = checked(rows, at)["signals"]
        assert not [s for s in found if s["signal_at"] == rec._iso_ms(at)]


def test_after_the_entry_candle_the_figures_are_the_records_own(rows, later) -> None:
    keys = {member.name: key for key, member in later.members.items()}
    trades = {
        desk.signal_id(keys[t.member], t.coin, t.side, t.now): t
        for t in later.group.trades
    }
    taken = left = 0
    for at in closes_with_a_signal(later)[::3]:
        found = checked(rows, at + 2 * QUARTER)
        for one in (s for s in found["signals"] if s["signal_at"] == rec._iso_ms(at)):
            trade = trades.get(one["signal_id"])
            if trade is None:
                said = next(
                    o.what
                    for o in later.group.outcomes
                    if o.now == at
                    and o.enter.coin == one["coin"]
                    and keys[o.member] == one["member_key"]
                    and desk._side(o.enter.side) == one["side"]
                )
                assert (one["state"], one["reason"]) == ("NOT_TAKEN", said)
                left += 1
            else:
                assert one["state"] in ("ENTERED", "ENDED")
                assert one["entry_price"] == desk._price(trade.legs[0].price_in)
                assert one["size_usdt"] == rec._usdt(trade.size)
                taken += 1
        own_rows = [desk._row(keys[t.member], t) for t in later.group.trades]
        through = rec._iso_ms(START_MS + DAYS * DAY_MS)
        assert desk.differences(found, own_rows, through) == []
    assert taken and left


def test_about_figures_are_the_last_price_and_exact_ones_replace_them(
    rows, later
) -> None:
    keys = {member.name: key for key, member in later.members.items()}
    trade = next(t for t in later.group.trades if t.now >= START_MS + 2 * DAY_MS)
    name = desk.signal_id(keys[trade.member], trade.coin, trade.side, trade.now)

    def at(cut: int) -> dict[str, Any]:
        signals = checked(rows, cut)["signals"]
        return next(s for s in signals if s["signal_id"] == name)

    before = at(trade.now)
    last = desk.closed_by(rows[trade.coin], trade.now).quarters[-1][4]
    assert D(before["about"]["entry_price"]) == D(last)
    share = D(before["about"]["risk_usdt"]) / D(before["about"]["size_usdt"])
    way = abs(D(before["about"]["stop_price"]) / D(last) - 1)
    assert abs(share - way) < D("0.001")
    assert {before[k] for k in desk._EXACT} == {None}
    assert before["exact_at"] == rec._iso_ms(trade.now + 2 * QUARTER)
    # A late check, while the entry candle is still open: still "about".
    assert at(trade.now + QUARTER)["state"] == "WAITING_FOR_ENTRY"
    after = at(trade.now + 2 * QUARTER)
    assert after["about"] is None and None not in {after[k] for k in desk._EXACT}
    assert D(after["entry_price"]) == trade.legs[0].price_in


def test_days_without_a_daily_check_are_covered_by_the_newer_candles(rows) -> None:
    at = START_MS + 9 * DAY_MS + 8 * HOUR_MS
    usual = checked(rows, at)
    old = cut_rows(rows, at - 6 * DAY_MS)  # the daily check did not run for six days
    newer = {
        coin: desk.Newer(one.quarters[-1500:], one.hours[-1500:], one.funding)
        for coin, one in cut_rows(rows, at).items()
    }
    found = desk.check(old, newer, FROZEN, moment(at))
    assert found["trades"] == usual["trades"]
    assert found["since"] < usual["since"]
    assert found["signals"][-len(usual["signals"]) :] == usual["signals"]
    # Longer than the copies reach back: refused, not guessed.
    short = {
        coin: replace(one, quarters=one.quarters[-96:]) for coin, one in newer.items()
    }
    with pytest.raises(desk.NotChecked, match="are missing after"):
        desk.check(old, short, FROZEN, moment(at))


def test_an_unfinished_hour_candle_is_never_used(rows) -> None:
    at = START_MS + 4 * DAY_MS + 8 * HOUR_MS + 2 * QUARTER
    before = checked(rows, at)
    changed = {
        coin: replace(
            one,
            hours=[
                r if int(r[0]) + HOUR_MS <= at else (*r[:4], "1", *r[5:])
                for r in one.hours
            ],
        )
        for coin, one in rows.items()
    }
    newer = {
        coin: desk.Newer(
            [r for r in one.quarters if int(r[0]) + QUARTER <= at][-1500:],
            [r for r in one.hours if int(r[0]) < at][-1500:],  # one is still running
            [r for r in one.funding if r[0] <= at],
        )
        for coin, one in changed.items()
    }
    stored = cut_rows(rows, at - at % DAY_MS + 2 * HOUR_MS)
    assert desk.check(stored, newer, FROZEN, moment(at)) == before


# ---- never "no signals" when it was not checked ------------------------------------------


@pytest.mark.parametrize("case", ["late", "other", "gap"])
def test_candles_that_do_not_fit_are_refused(rows, case: str) -> None:
    at = START_MS + 4 * DAY_MS + 8 * HOUR_MS
    stored = cut_rows(rows, at - at % DAY_MS + 2 * HOUR_MS)
    newer = {
        coin: desk.Newer(one.quarters[-1500:], one.hours[-1500:])
        for coin, one in cut_rows(rows, at).items()
    }
    sol = newer["SOLUSDT"]
    if case == "late":
        newer["SOLUSDT"], said = replace(sol, quarters=sol.quarters[:-1]), "not in yet"
    elif case == "other":
        first = (*sol.hours[0][:4], "1", *sol.hours[0][5:])
        newer["SOLUSDT"] = replace(sol, hours=[first, *sol.hours[1:]])
        said = "is not the record's"
    else:
        newer["SOLUSDT"], said = replace(sol, hours=sol.hours[-2:]), "are missing after"
    with pytest.raises(desk.NotChecked, match=f"SOLUSDT.*{said}"):
        desk.check(stored, newer, FROZEN, moment(at))


def test_when_a_check_is_wanted_and_when_the_next_signal_can_come() -> None:
    def at(hour: int, minute: int = 0) -> datetime:
        return datetime(2027, 3, 4, hour, minute, tzinfo=UTC)

    assert desk.wanted_cut(at(8, 1)) == ms(at(8))
    assert desk.wanted_cut(at(8, 31)) == ms(at(8, 30))
    assert desk.wanted_cut(at(2, 59)) == ms(at(16, 30) - timedelta(days=1))
    assert desk.wanted_cut(at(23)) == ms(at(16, 30))
    assert desk.next_signal(at(8, 1)) == ms(at(9))
    assert desk.next_signal(at(16)) == ms(at(3) + timedelta(days=1))


def test_a_difference_from_the_record_is_named() -> None:
    row = {
        "signal_id": "x",
        "entry_at": "2027-03-04T08:15:00Z",
        "entry_price": "1",
        "stop_price": "0.9",
        "size_usdt": "50.00",
        "risk_usdt": "5.00",
    }
    seen = {"candles_to": "2027-03-04T09:00:00Z", "trades": [row]}
    through = "2027-03-05T00:00:00Z"
    assert desk.differences(seen, [row], through) == []
    [other] = desk.differences(seen, [row | {"entry_price": "2"}], through)
    assert (other["check"]["entry_price"], other["record"]["entry_price"]) == ("1", "2")
    [gone] = desk.differences(seen, [], through)
    assert gone["record"] is None
    # A time that one of the two does not cover is no difference.
    assert desk.differences(seen, [], "2027-03-04T00:00:00Z") == []


# ---- the record's own days ------------------------------------------------------------------


def test_the_trades_one_by_one_add_up_to_the_record(rows) -> None:
    body = rec.paper_record(rows, FROZEN, as_of=at_day(DAYS, 40))
    more = desk.additions(rows, FROZEN, body)
    group = body["main_result"]["group"]
    done, still = more["finished_trades"], more["open_trades"]
    assert done["count"] == len(done["trades"]) == group["trades_closed"] > 0
    assert len(still) == group["trades_open"] > 0
    results = [D(t["result_after_costs_1_5x_usdt"]) for t in done["trades"]]
    assert done["gained"] == sum(r > 0 for r in results)
    parts = sum(results) + sum(D(t["open_result_after_entry_cost_usdt"]) for t in still)
    rounding = D("0.005") * (len(results) + len(still) + 1)
    assert abs(parts - D(group["result_after_costs_1_5x_usdt"])) <= rounding
    for one in done["trades"]:
        assert one["exit_reason"] in ("stop", "time", "own exit")
        gap = D(one["entry_price"]) - D(one["stop_price"])
        assert (gap > 0) == (one["side"] == "long")
        lost = D(one["size_usdt"]) * abs(gap) / D(one["entry_price"])
        assert abs(lost - D(one["risk_usdt"])) < D("0.02")
    stopped = [t for t in done["trades"] if t["exit_reason"] == "stop"]
    assert any(t["exit_price"] == t["stop_price"] for t in stopped)
    for one, position in zip(still, group["present_positions"], strict=True):
        assert position.items() <= one.items()  # every field as the record gives it
        assert one["latest_exit_at"] > body["computed_through"]
    values = [D(1000), *(D(d["group_value_usdt"]) for d in body["days"])]
    assert D(more["safety_stop"]["highest_value_usdt"]) == max(values)
    stop = D(more["safety_stop"]["stop_value_usdt"])
    assert abs(stop - max(values) * D("0.75")) <= D("0.01")


NOT_TAKEN = {"signal_id", "member_key", "coin", "side", "signal_at", "reason"}


def named_as_counted(more: dict[str, Any], body: dict[str, Any]) -> list[Any]:
    """The signals not taken, after a check that they are the ones the record counts."""
    named, main = more["signals_not_taken"], body["main_result"]
    assert Counter(s["reason"] for s in named) == main["group"]["skipped"]
    for one in main["members"]:
        own_part = (s["reason"] for s in named if s["member_key"] == one["key"])
        assert Counter(own_part) == one["skipped"]
    return named


def test_every_signal_not_taken_is_named_with_its_reason_and_no_result(rows) -> None:
    body = rec.paper_record(rows, FROZEN, as_of=at_day(DAYS, 40))
    before = copy.deepcopy(body)
    more = desk.additions(rows, FROZEN, body)
    assert body == before
    named = named_as_counted(more, body)
    assert len({s["reason"] for s in named}) > 1
    assert all(set(s) == NOT_TAKEN for s in named)
    ids = [s["signal_id"] for s in named]
    trades = [*more["finished_trades"]["trades"], *more["open_trades"]]
    assert len(set(ids)) == len(ids)
    assert not set(ids) & {t["signal_id"] for t in trades}
    times = [s["signal_at"] for s in named]
    assert times == sorted(times, reverse=True)
    assert body["freeze"]["start"] <= times[-1] and times[0] < body["computed_through"]
    # The check of a day named the same signals, with the same words.
    moments = [rec._parse(at) for at in times]
    early = {at - at % DAY_MS for at in moments if at % DAY_MS < desk.LAST_CHECK}
    midnights = sorted(early - {START_MS})[-3:]
    assert len(midnights) == 3
    for midnight in midnights:
        that_day = checked(rows, midnight + desk.LAST_CHECK)
        said = {
            s["signal_id"]: s["reason"]
            for s in that_day["signals"]
            if s["state"] == "NOT_TAKEN"
        }
        until = that_day["candles_to"]
        assert said == {
            s["signal_id"]: s["reason"]
            for s in named
            if rec._iso_ms(midnight) <= s["signal_at"] < until
        }
        assert said


def test_a_stopped_record_closes_every_trade_and_gives_no_new_signal(
    rows, monkeypatch: pytest.MonkeyPatch
) -> None:
    # SYNTHETIC: a level just under the start makes the first falling day the stop.
    monkeypatch.setattr(rec, "STOP_LEVEL", D("0.999999"))
    body = rec.paper_record(rows, FROZEN, as_of=at_day(DAYS, 40))
    more = desk.additions(rows, FROZEN, body)
    assert desk.reason_code(body, files_there=True) == "STOPPED_75_PERCENT"
    assert more["open_trades"] == []
    assert (
        more["finished_trades"]["count"]
        == (body["main_result"]["group"]["trades_closed"])
    )
    named = named_as_counted(more, body)
    assert all(s["signal_at"] < body["computed_through"] for s in named)
    found = checked(rows, START_MS + (DAYS - 1) * DAY_MS + 8 * HOUR_MS)
    assert found["ended"] is True and found["signals"] == []


def test_each_state_has_its_short_code(rows) -> None:
    def code(rows, frozen, day: float, there: bool = True, **more: Any) -> str | None:
        when = START_MS / 1000 + day * 86400
        now = datetime.fromtimestamp(when, UTC)
        body = rec.paper_record(rows, frozen, as_of=now, **more)
        return desk.reason_code(body, files_there=there)

    assert code(None, None, 1) == "NO_FREEZE_RECORD"
    assert code(None, None, 1, problem="unreadable") == "FILES_UNREADABLE"
    assert code(None, FROZEN, 0.5) == "FIRST_DAY_RUNNING"
    assert code(None, FROZEN, 1.1, there=False) == "FIRST_DAY_NOT_IN"
    assert code(None, FROZEN, 3, problem="unreadable") == "FILES_UNREADABLE"
    early = cut_rows(rows, START_MS + 2 * HOUR_MS)
    assert code(early, FROZEN, 1.1) == "FIRST_DAY_NOT_IN"
    assert code(cut_rows(rows, START_MS + 2 * DAY_MS), FROZEN, 3.1) == (
        "NEWER_DAY_NOT_IN"
    )
    assert code(rows, FROZEN, DAYS + 0.02) is None


# ---- the service, the files and the API ----------------------------------------------------


def write(raw, folder: Path, at: int, *, keep: int | None = None) -> None:
    """The files as the daily check or the chart refresh stores them, up to ``at``."""
    steps = {"15m": QUARTER, "1h": HOUR_MS, "funding": 0}
    short = {
        coin: {
            name: [r for r in one[name] if int(r[0]) + step <= at][
                -keep if keep and step else None :
            ]
            for name, step in steps.items()
        }
        for coin, one in raw.items()
    }
    (folder / "um-futures").mkdir(parents=True, exist_ok=True)
    for coin in raw:
        for step, parts in documents(short, coin, moment(at)).items():
            for name, text in parts.items():
                stated = "8h" if name == "funding" else step
                path = folder / "um-futures" / f"{coin}_{name}_{stated}.csv"
                path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def stack(raw, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """A research folder with the record of that morning, and the API's own copies."""
    for cache in (futures_api._CACHE, own._CACHE, api._CACHE):
        cache.clear()
    root, copies = tmp_path / "research", tmp_path / "copies"
    day = START_MS + 4 * DAY_MS
    record = root / rec.FOLDER
    write(raw, record, day + 2 * HOUR_MS)
    (record / rec.FREEZE_FILE).write_bytes(freeze_raw())
    write(raw, copies, day + 8 * HOUR_MS, keep=1500)
    # The chart refresh only keeps copies of coins the research folder has.
    write(raw, root, day)
    for old in (root / "um-futures").glob("*_15m.csv"):
        old.unlink()
    monkeypatch.setenv(futures_api.ROOT_ENV, str(root))
    return root, copies


NOW = moment(START_MS + 4 * DAY_MS + 8 * HOUR_MS)


def state_of(folder: Path) -> dict[str, tuple[int, bytes]]:
    return {
        str(p): (p.stat().st_mtime_ns, p.read_bytes())
        for p in folder.rglob("*")
        if p.is_file()
    }


def without_positions(part: Any) -> Any:
    if isinstance(part, list):
        return [without_positions(one) for one in part]
    if not isinstance(part, dict):
        return part
    kept = {k: v for k, v in part.items() if k != "present_positions"}
    return {name: without_positions(value) for name, value in kept.items()}


def test_the_check_in_its_own_process_reads_the_files_and_writes_nothing(
    rows, stack
) -> None:
    root, copies = stack
    before = state_of(root), state_of(copies)
    checker = service.HandSignalChecker(root, copies, clock=lambda: NOW)
    assert asyncio.run(checker.step()) is True, checker.problem
    assert checker.last == checked(rows, ms(NOW) - 60_000)
    assert (state_of(root), state_of(copies)) == before
    said = checker.answer(NOW)
    assert said["status"] == "CHECKED" and said["reason"] is None
    assert said["next_check_at"] == "2027-03-04T09:00:00Z"
    assert asyncio.run(checker.step()) is False  # nothing more to do until 08:30

    body = api.desk_answer(NOW, checker, None)
    # A later position in the coin of a trade without a note keeps its figures back
    # (``test_older_note_first_516``); all the rest is the record's own answer.
    plain = own.record_answer(NOW)
    assert without_positions(body["record"]) == without_positions(plain)
    assert body["differences"] == [] and body["trades_problem"] is None
    assert body["today"]["signals"] == checker.last["signals"]
    json.dumps(body)


@pytest.mark.parametrize("name", ["quarters", "hours"])
def test_a_hole_in_the_newer_candles_is_named_and_the_records_own_stays(
    rows, name: str
) -> None:
    at = START_MS + 4 * DAY_MS + 8 * HOUR_MS
    now = cut_rows(rows, at)
    stored = cut_rows(rows, at - at % DAY_MS + 2 * HOUR_MS)
    newer = {c: desk.Newer(o.quarters[-1500:], o.hours[-1500:]) for c, o in now.items()}

    def without(one: Any, hole: int) -> Any:
        kept = [row for row in getattr(one, name) if int(row[0]) != hole]
        assert len(kept) == len(getattr(one, name)) - 1
        return replace(one, **{name: kept})

    hole = at - 3 * HOUR_MS
    broken = newer | {"SOLUSDT": without(newer["SOLUSDT"], hole)}
    step = "15m" if name == "quarters" else "1h"
    said = f"SOLUSDT {step}: the candle of {rec._iso_ms(hole)} is missing"
    with pytest.raises(desk.NotChecked, match=said):
        desk.check(stored, broken, FROZEN, moment(at))
    # The same hole in the record's own candles: the check goes on, like the record.
    old = at - at % DAY_MS - 3 * HOUR_MS
    stored["SOLUSDT"] = without(stored["SOLUSDT"], old)
    desk.check(stored, newer, FROZEN, moment(at))


def test_not_checked_after_a_start_says_why(stack) -> None:
    root, copies = stack
    checker = service.HandSignalChecker(root, copies, clock=lambda: NOW)
    said = checker.answer(NOW)
    assert said["status"] == "NOT_CHECKED" and said["signals"] is None
    assert said["reason"] == "The first check since the start has not finished yet."
    # Later on, a check that is late without a known problem has a reason too.
    checker.checked = desk.wanted_cut(NOW)
    late = checker.answer(NOW + timedelta(hours=1, minutes=10))
    assert late["status"] == "NOT_CHECKED"
    assert late["reason"] == "The newest check has not finished yet."


def test_a_candle_that_is_not_in_is_waited_for_and_said(raw, stack) -> None:
    root, copies = stack
    calls: list[datetime] = []

    async def work(now: datetime) -> dict[str, Any]:
        calls.append(now)
        return {"ended": False}

    later = NOW + timedelta(hours=1)
    checker = service.HandSignalChecker(root, copies, clock=lambda: later, work=work)
    assert asyncio.run(checker.step()) is False and not calls
    said = checker.answer(later + timedelta(minutes=10))
    assert said["status"] == "NOT_CHECKED" and "not in yet" in said["reason"]
    assert said["signals"] is None  # never an empty list
    write(raw, copies, ms(later) - 60_000, keep=1500)
    assert asyncio.run(checker.step()) is True and calls == [later]


def test_candles_still_being_fetched_after_a_start_are_said(stack) -> None:
    root, copies = stack
    path = copies / "um-futures" / "BTCUSDT_klines_15m.csv"
    held = path.read_bytes()
    path.unlink()
    checker = service.HandSignalChecker(root, copies, clock=lambda: NOW)
    assert asyncio.run(checker.step()) is False
    said = checker.answer(NOW)
    assert said["status"] == "NOT_CHECKED" and said["signals"] is None
    assert said["reason"].startswith("BTCUSDT: the 15m candles are not there yet.")
    path.write_text("damaged", encoding="utf-8")  # there, but not readable
    assert asyncio.run(checker.step()) is False
    assert checker.problem == "BTCUSDT: no 15m candles can be read."
    path.write_bytes(held)  # no waiting for the next hour
    assert asyncio.run(checker.step()) is True


@pytest.mark.parametrize("case", ["fails", "hangs", "breaks"])
def test_a_failed_or_slow_check_keeps_the_last_one_and_blocks_nothing(
    stack, case: str
) -> None:
    root, copies = stack
    clock = [NOW]
    good = {"ended": False, "signals": [], "exits": [], "candles_to": "then"}

    async def work(now: datetime) -> dict[str, Any]:
        if clock[0] == NOW:
            return good
        if case == "hangs":
            await asyncio.sleep(3600)
        raise service.CheckFailed("no") if case == "fails" else RuntimeError("broken")

    async def run() -> int:
        """The service beside other work of the API: how often that got its turn."""
        turns = 0

        async def other() -> None:
            nonlocal turns
            while True:
                turns += 1
                await asyncio.sleep(0.005)

        async def nap(_: float) -> None:
            clock[0] = NOW + timedelta(minutes=30)
            await asyncio.sleep(0.02)

        checker.sleep = nap
        tasks = [asyncio.create_task(t) for t in (checker.run_forever(), other())]
        await asyncio.sleep(1.0)
        assert not tasks[0].done()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        return turns

    checker = service.HandSignalChecker(
        root, copies, clock=lambda: clock[0], work=work, time_limit=0.1
    )
    write_missing = service.newest_missing
    try:
        service.newest_missing = lambda *_: None  # type: ignore[assignment]
        assert asyncio.run(run()) > 20
    finally:
        service.newest_missing = write_missing
    assert checker.last == good and checker.checked_at == NOW
    said = checker.answer(clock[0] + timedelta(minutes=11))
    assert said["status"] == "NOT_CHECKED" and said["reason"]
    assert said["candles_to"] == "then"  # the last good check, with its own time


def test_a_hanging_process_is_ended(stack, monkeypatch: pytest.MonkeyPatch) -> None:
    root, copies = stack
    made = []
    start = asyncio.create_subprocess_exec

    async def slow(program: str, *_: Any, **more: Any) -> Any:
        child = await start(program, "-c", "import time; time.sleep(60)", **more)
        made.append(child)
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", slow)
    checker = service.HandSignalChecker(root, copies, clock=lambda: NOW, time_limit=0.3)
    assert asyncio.run(checker.step()) is False
    assert checker.problem == "The check took too long and was stopped."
    assert made[0].returncode is not None


def test_the_daily_record_run_is_the_same_with_a_broken_check(
    raw, stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, copies = stack
    folder = root / rec.FOLDER
    now = at_day(4, 130)
    short = {
        coin: {
            n: [r for r in part if int(r[0]) < ms(at_day(4, 120))]
            for n, part in one.items()
        }
        for coin, one in raw.items()
    }

    def fetch(**asked: Any) -> dict[str, str]:
        return documents(short, asked["symbol"], now)[asked["interval"]]

    alone = daily_check.hand_record_check(now, folder, fetch)
    files = {k: v[1] for k, v in state_of(folder).items() if "runs" not in k}

    async def broken(_: datetime) -> dict[str, Any]:
        raise RuntimeError("broken")

    checker = service.HandSignalChecker(root, copies, clock=lambda: NOW, work=broken)
    with pytest.raises(RuntimeError):
        asyncio.run(checker.step())
    beside = daily_check.hand_record_check(now, folder, fetch)
    assert alone.ready and beside == alone
    assert files == {k: v[1] for k, v in state_of(folder).items() if "runs" not in k}
    # The record's own answer does not know the check at all.
    body = own.record_answer(now)
    assert body == alone.evidence | {"as_of": body["as_of"]}


def test_the_route_is_read_only_and_says_that_the_check_is_off(
    stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = stack
    path = "/api/research/hand-paper-record"
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        body = client.get(f"{path}/desk")
        assert body.status_code == 200, body.text
        assert body.headers["cache-control"] == "no-store"
        assert body.json()["label"] == rec.LABEL
        today = body.json()["today"]
        assert today["status"] == "OFF" and today["reason"]
        assert today["signals"] is None
        assert client.post(f"{path}/desk").status_code == 405
        (root / rec.FOLDER / rec.FREEZE_FILE).unlink()
        gone = client.get(f"{path}/desk").json()
        assert gone["reason_code"] == "NO_FREEZE_RECORD"
        assert gone["finished_trades"] is gone["differences"] is None
        assert gone["signals_not_taken"] is None
        old = client.get(path).json()
        assert {**gone["record"], "as_of": 0} == {**old, "as_of": 0}
