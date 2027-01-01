"""The API's fields for the live result of open paper trades (#516, way 1). The screen
works the live result out; the API says for which coins it may not. ALL DATA SYNTHETIC."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import all_hours_made_up as made
import pytest
import test_all_hours_paper_516 as paper
from test_hand_paper_marks_516 import app as app
from test_hand_record_desk_516 import HOUR_MS, START_MS, checked
from test_hand_record_desk_516 import raw as raw
from test_hand_record_desk_516 import rows as rows
from test_hand_record_desk_516 import stack as stack
from trading_platform_api import all_hours_desk_api as api
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import hand_paper_record_desk_api as desk_api
from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.broad_data import DAY_MS, QUARTER

HELD = "t1-4h:ADAUSDT:long:2027-02-28T08:00:00Z"
WAITS = "r2-1h:DOGEUSDT:short:2027-03-01T08:00:00Z"


def utc(hour: int, minute: int = 0, second: int = 0, day: int = 1) -> datetime:
    return datetime(2027, 3, day, hour, minute, second, tzinfo=UTC)


def check(to: datetime, opened: Any = (HELD,), waits: Any = (), ended: bool = False):
    return {
        "candles_to": notes.iso(to),
        "open": list(opened),
        "ended": ended,
        "signals": [
            {
                "signal_id": name,
                "coin": name.split(":")[1],
                "state": "WAITING_FOR_ENTRY",
                "entry_at": "2027-03-01T08:15:00Z",
            }
            for name in waits
        ],
    }


# ---- which coins ---------------------------------------------------------------------------


def test_a_coin_is_protected_from_the_planned_entry_on() -> None:
    last = check(utc(8), waits=[WAITS])
    before = notes.protected(last, {}, utc(8, 14, 59))
    assert before == {
        "protected_coins": ["ADAUSDT"],
        "protected_next": [{"coin": "DOGEUSDT", "from": "2027-03-01T08:15:00Z"}],
        "protected_good_until": "2027-03-01T09:15:00Z",
    }
    after = notes.protected(last, {}, utc(8, 15))
    assert after["protected_coins"] == ["ADAUSDT", "DOGEUSDT"]
    assert after["protected_next"] == []
    saved = notes.protected(last, {WAITS: {}, HELD: {}}, utc(8, 15))
    assert saved["protected_coins"] == saved["protected_next"] == []


@pytest.mark.parametrize(
    ("to", "until"),
    [
        (utc(17), utc(3, 15, day=2)),  # a check at 22:30 Colombo is good for the night
        (utc(15), utc(16, 15)),  # one at 20:30 until the next possible entry, 21:45
        (utc(8, 45), utc(9, 15)),
    ],
)
def test_the_list_is_good_until_the_first_entry_nobody_checked(to, until) -> None:
    last = check(to)
    just_before = notes.protected(last, {}, until - timedelta(seconds=1))
    assert just_before["protected_coins"] == ["ADAUSDT"]
    assert just_before["protected_good_until"] == notes.iso(until)
    assert notes.protected(last, {}, until)["protected_coins"] == "all"


def test_what_is_not_known_protects_every_coin() -> None:
    last = check(utc(8))
    for one, held in ((None, {}), (last, None)):
        found = notes.protected(one, held, utc(8, 1))
        assert found["protected_coins"] == "all"
        assert found["protected_good_until"] is None
    over = notes.protected(check(utc(8), (), ended=True), {}, utc(8, 1, day=20))
    assert over["protected_coins"] == []


# ---- the desk's answer ----------------------------------------------------------------------


def test_the_desk_shows_the_funding_only_after_the_note(app: Any) -> None:
    for day in range(3, 11):
        app.at(rec._parse("2027-02-28T00:00:00Z") + day * DAY_MS + 16 * QUARTER)
        paid = {
            name: one
            for name, one in app.checker.last["funding"].items()
            if Decimal(one["funding_so_far_usdt"]) != 0
        }
        if paid:
            break
    name = min(paid)
    coin = name.split(":")[1]

    def one() -> tuple[dict[str, Any], dict[str, Any]]:
        body = desk_api.desk_answer(app.now, app.checker, None)
        both = [*(body["open_trades"] or []), *(body["today"]["signals"] or [])]
        return body, next(row for row in both if row["signal_id"] == name)

    body, row = one()
    assert row["funding_so_far_usdt"] is row["funding_counted_to"] is None
    assert coin in body["protected_coins"]
    # The oldest note of the coin first; while one is missing, no figure of the others.
    mine = [n for n in app.checker.last["open"] if n.split(":")[1] == coin]
    for each in sorted(mine, key=lambda n: n.split(":", 3)[3]):
        assert one()[1]["funding_so_far_usdt"] is None
        assert app.save(each).status_code == 201
    body, row = one()
    assert row["funding_so_far_usdt"] == paid[name]["funding_so_far_usdt"]
    assert rec._parse(row["funding_counted_to"]) <= rec._ms(app.now)
    assert coin not in body["protected_coins"]
    # At other hours the second check is the newer one.
    later = app.checker.last | {"open": [], "signals": []}
    later["candles_to"] = rec._iso_ms(rec._parse(later["candles_to"]) + QUARTER)
    night = SimpleNamespace(last=later)
    found = desk_api.desk_answer(app.now, app.checker, None, night=night)
    assert found["protected_coins"] == []


def test_the_last_payment_named_is_the_last_one_in_the_sum(rows) -> None:
    """Also at a payment time: the replay leaves out a payment exactly at the cut."""
    seen = set()
    for hour in (3 * 24 + 8, 3 * 24 + 16, 4 * 24 + 8):
        cut = START_MS + hour * HOUR_MS
        found = checked(rows, cut)["funding"]
        without = {
            coin: replace(one, funding=[x for x in one.funding if x[0] < cut])
            for coin, one in rows.items()
        }
        assert any(at == cut for one in rows.values() for at, _ in one.funding)
        assert checked(without, cut)["funding"] == found
        for name, one in found.items():
            _, coin, _, close = name.split(":", 3)
            entry = rec._parse(close) + QUARTER
            times = [at for at, _ in rows[coin].funding if entry < at < cut]
            named = one["funding_counted_to"]
            assert named == (rec._iso_ms(times[-1]) if times else None)
            assert named is not None or Decimal(one["funding_so_far_usdt"]) == 0
            seen.add(named is None)
    assert seen == {True, False}


def test_an_open_trade_of_the_24_hour_record_has_its_costs(tmp_path: Path) -> None:
    whole = paper.state(paper.rows_with(7))
    now = made.S + 4 * DAY_MS
    folder, marks = tmp_path / api.FOLDER, tmp_path / "marks"
    marks.mkdir()
    made.write(folder, whole, now)
    checker = SimpleNamespace(last=made.hand(whole, now))
    moment = datetime.fromtimestamp(now / 1000, UTC)

    def opened() -> list[tuple[str, str, dict[str, Any]]]:
        found = api.record_answer(folder, moment, (checker,), marks)
        return [
            (one["signal_id"], name, account)
            for one in found["signals"]
            for name, account in one["accounts"].items()
            if "costs_usdt" in account or account["state"] == "OPEN"
        ]

    hidden = {name.split(":")[1] for name in checker.last["open"]}
    assert hidden and not {name.split(":")[1] for name, _, _ in opened()} & hidden
    for name in checker.last["open"]:
        mark = {"signal_id": name, "seen_in_time": True, "would_take": True}
        mark |= {"marked_at": "2027-03-01T08:05:00Z", "state": "ENTERED"}
        notes.save(marks, mark)
    shown = opened()
    assert shown
    for name, account, one in shown:
        trade = whole.accounts[account].trades[api.key_of(name)]
        costs = Decimal(one["costs_usdt"]["counted_round_trip"])
        assert abs(costs - ah.STRESS * 2 * trade.cost_in) < Decimal("0.01")
        assert one["costs_usdt"]["out_is_about"] and one["time_limit_at"]
