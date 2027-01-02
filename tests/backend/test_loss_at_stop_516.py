"""The loss at the stop with costs on paper and practice signals (#516). ALL DATA
SYNTHETIC: made-up prices, trades and notes; no result about any market."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import timedelta
from decimal import ROUND_CEILING, ROUND_HALF_EVEN, Decimal
from pathlib import Path
from typing import Any

import pytest
import test_practice_signals_516 as practice
from test_hand_paper_marks_516 import (
    Desk,
    app,
    docker_environment,
    first_waiting,
    in_his_hours,
    later,
    raw,
    rows,
    stack,
)
from test_signal_page_fields_516 import body, more, not_taken_after, one_open, screen
from trading_platform_api import gold_signal_page
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import hand_paper_record_desk_api as desk_api
from trading_platform_api.practice_signals import document, rules
from trading_platform_api.research import broad_trades as engine
from trading_platform_api.research import hand_record_desk as desk
from trading_platform_api.research.broad_data import DAY_MS, QUARTER
from trading_platform_api.research.signal_page_fields import loss_at_stop_usdt

__all__ = ["app", "body", "docker_environment", "later", "more", "raw", "rows", "stack"]
D = Decimal
CENT = D("0.01")
KEY = "loss_at_stop_usdt"
FIELDS = {"planned", "costs", "total", "cost_multiple", "about_entry"} | {
    "funding_included"
}


def rate(coin: str) -> Decimal:
    """Written down again here: 0.08% a side for BTC and ETH, 0.10% for the others."""
    return D("0.0008") if coin in ("BTCUSDT", "ETHUSDT") else D("0.001")


def fits(block: dict[str, Any], about: bool) -> None:
    assert set(block) == FIELDS
    assert block["about_entry"] is about and block["funding_included"] is False
    assert block["cost_multiple"] == "1.5"
    for name in ("planned", "costs", "total"):
        assert D(block[name]).as_tuple().exponent == -2 and D(block[name]) > 0
    assert D(block["planned"]) + D(block["costs"]) == D(block["total"])


# ---- the figure ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("coin", "quantity", "entry", "stop", "planned", "costs", "total"),
    [
        ("ETHUSDT", "0.052", "2400", "2304", "4.99", "0.30", "5.29"),  # the picture
        ("BTCUSDT", "0.002", "60000", "58000", "4.00", "0.29", "4.29"),
        ("BTCUSDT", "0.002", "60000", "62000", "4.00", "0.30", "4.30"),
        ("DOGEUSDT", "1000", "0.1", "0.095", "5.00", "0.30", "5.30"),
        ("DOGEUSDT", "1000", "0.1", "0.105", "5.00", "0.31", "5.31"),
        # Costs of exactly 0.30: no cent more.
        ("DOGEUSDT", "1000", "0.1", "0.1000", "0.00", "0.30", "0.30"),
    ],
)
def test_the_figure_by_hand(coin, quantity, entry, stop, planned, costs, total) -> None:
    size, way = D(quantity) * D(entry), D(stop) / D(entry) - 1
    found = document.loss_at_stop(
        size, abs(way), -1 if way > 0 else 1, rate(coin), about=False
    )
    assert (found["planned"], found["costs"], found["total"]) == (planned, costs, total)


def test_each_paper_trade_has_it_counted_again_from_its_own_row(more) -> None:
    trades = [*more["finished_trades"]["trades"], *more["open_trades"]]
    assert {one["side"] for one in trades} == {"long", "short"}
    for one in trades:
        block = more["pages"][one["signal_id"]][KEY]
        fits(block, about=False)
        entry, stop = D(one["entry_price"]), D(one["stop_price"])
        quantity = D(one["size_usdt"]) / entry  # the row's size has two decimals
        assert abs(D(block["planned"]) - quantity * abs(entry - stop)) <= CENT
        costs = D("1.5") * rate(one["coin"]) * quantity * (entry + stop)
        assert D("-0.0001") < D(block["costs"]) - costs < CENT + D("0.0001")
    for one in more["finished_trades"]["trades"]:
        block = more["pages"][one["signal_id"]][KEY]
        assert block["planned"] == one["risk_usdt"]  # the line above it on the page


def test_price_exit_funding_and_result_are_not_in_it(later) -> None:
    for trade in later.group.trades[:20]:
        leg = trade.legs[0]
        found = {
            json.dumps(
                loss_at_stop_usdt(
                    replace(
                        trade,
                        legs=(replace(leg, price_out=leg.price_in * factor),),
                        gross=trade.size * (factor - 1),
                        funding=factor,
                        cost_out=trade.cost_in * factor,
                        is_open=is_open,
                    )
                )
            )
            for factor in (D("0.5"), D("1.02"), D(2))
            for is_open in (True, False)
        }
        assert found == {json.dumps(loss_at_stop_usdt(trade))}


# ---- the states, as the screen gets them ---------------------------------------------------


def rows_of(app: Desk, name: str) -> tuple[list[dict[str, Any]], bool]:
    """The signal's rows in one answer, and whether its exit stands in the same one."""
    answer = desk_api.desk_answer(app.now, app.checker, None)
    today, ended = answer["today"], answer["finished_trades"] or {"trades": []}
    both = [*(answer["open_trades"] or []), *(today["signals"] or [])]
    out = [*(today["exits"] or []), *ended["trades"]]
    return [s for s in both if s["signal_id"] == name], any(
        one["signal_id"] == name for one in out
    )


@pytest.mark.parametrize("folder", ["there", "off", "unreadable"])
def test_from_waiting_to_the_end_without_a_note(
    app: Desk, later, folder: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also when the price is past the stop and the answer holds no exit yet, and when
    the notes are off or cannot be read."""
    if folder == "off":
        monkeypatch.delenv(notes.FOLDER_ENV)
        app.checker.marks = None
    if folder == "unreadable":
        (app.place / notes.MARKS).write_text("not a note\n", "utf-8")
    trade = next(
        t
        for t in later.group.trades
        if t.why == "stop" and in_his_hours(t.now) and in_his_hours(t.out)
    )
    keys = {member.name: key for key, member in later.members.items()}
    name = desk.signal_id(keys[trade.member], trade.coin, trade.side, trade.now)
    for at in (trade.now, trade.now + QUARTER):  # the second: entry time passed
        app.at(at)
        (row,), _ = rows_of(app, name)
        assert row["state"] == "WAITING_FOR_ENTRY" and row["mark"] is None
        fits(row["page"][KEY], about=True)
        assert row["page"][KEY]["planned"] == row["about"]["risk_usdt"]
    seen = set()
    middle = trade.entry + (trade.out - trade.entry) // 2
    for at in (trade.entry + QUARTER, middle - middle % QUARTER, trade.out):
        app.at(at)
        found, over = rows_of(app, name)
        assert found and not over
        for row in found:
            assert row["mark"] is None
            fits(row["page"][KEY], about=False)
            seen.add(json.dumps(row["page"][KEY]))
    assert len(seen) == 1
    app.at(trade.out + QUARTER)  # the candle that reached the stop has closed
    assert rows_of(app, name)[1]


def test_over_more_than_two_days_it_stays_the_same(app: Desk, later) -> None:
    """The up and down case is in ``test_signal_page_fields_516``: whole pages equal."""
    trade = next(t for t in later.group.trades if t.out > t.entry + 2 * DAY_MS)
    keys = {member.name: key for key, member in later.members.items()}
    name = desk.signal_id(keys[trade.member], trade.coin, trade.side, trade.now)
    seen = []
    for at in (trade.entry + n * DAY_MS + QUARTER for n in range(3)):
        app.at(at)
        page = app.checker.last["pages"].get(name)  # since the record's last day end
        seen += [json.dumps(page[KEY])] if page else []
        seen += [json.dumps(row["page"][KEY]) for row in rows_of(app, name)[0]]
    assert len(seen) > 2 and set(seen) == {json.dumps(loss_at_stop_usdt(trade))}


def test_a_signal_without_a_trade_has_none(app: Desk, more, body, tmp_path) -> None:
    for one in more["signals_not_taken"]:
        assert more["pages"][one["signal_id"]][KEY] is None
    mark, name = one_open(more)  # locked: a later signal in the coin of a hidden trade
    answer = screen(not_taken_after(more, "61234.5"), body, tmp_path)
    (locked,) = [s for s in answer["signals_not_taken"] if s["signal_id"] == name]
    assert locked["page"] == {"status": notes.AFTER, "signal_id_to_mark": mark}
    (hidden,) = [s for s in answer["open_trades"] if s["signal_id"] == mark]
    assert hidden["mark"] is None and hidden["page"][KEY]


def test_probably_left_out_has_none(app: Desk, later) -> None:
    from test_hand_record_desk_516 import closes_with_a_signal

    for at in closes_with_a_signal(later):
        found = [
            one
            for one in app.at(at).values()
            if one["state"] == "WAITING_FOR_ENTRY" and one["about"] is None
        ]
        if found:
            break
    page = app.checker.last["pages"][found[0]["signal_id"]]
    assert page[KEY] is None


def test_a_saved_note_changes_nothing(app: Desk, later) -> None:
    at, name = first_waiting(app, later)
    before = rows_of(app, name)[0][0]["page"][KEY]
    assert app.save(name).status_code == 201
    (row,), _ = rows_of(app, name)
    assert row["mark"] and row["page"][KEY] == before


# ---- practice signals ----------------------------------------------------------------------


def test_practice_coins_cost_what_the_paper_record_counts() -> None:
    for coin in rules.COINS:
        assert rules.round_trip(coin) == 2 * engine.cost_a_side(coin) == 2 * rate(coin)


def by_hand(item: dict[str, Any], amount: str) -> list[str]:
    """His risk over stop and costs counted once gives the quantity; then the two parts."""
    entry, stop = D(item["plan"]["entry"]), D(item["plan"]["stop"])
    one_side = rate(item["coin"])
    quantity = D(amount) / (abs(entry - stop) + 2 * one_side * entry)
    planned = (quantity * abs(entry - stop)).quantize(CENT, ROUND_HALF_EVEN)
    costs = D("1.5") * one_side * quantity * (entry + stop)
    up = costs.quantize(CENT, ROUND_CEILING)
    return [str(planned), str(up), str(planned + up)]


def mirrored(item: dict[str, Any]) -> dict[str, Any]:
    """The same SYNTHETIC signal as a sell: stop above the entry, target below."""
    plan = item["plan"] | {"stop": "102", "target": "96"}
    return item | {"side": "SHORT", "plan": plan}


def test_the_practice_page_and_list_follow_his_account_and_risk() -> None:
    buy = practice.made()
    sell = mirrored(practice.made(1, coin="ETHUSDT"))
    over = practice.made(2)
    kept = practice.filled(buy, sell, over)
    practice.close(kept, over, "1.5", practice.NOON + 3 * timedelta(hours=1))
    client, _ = practice.serve(kept)
    with client:
        plain = client.get(practice.URL).json()
        assert KEY not in json.dumps(plain)
        for query, amount in (
            ("account_size=1000&risk_percent=0.5", "5"),
            ("account_size=2500&risk_percent=1", "25"),
        ):
            items = client.get(f"{practice.URL}?{query}").json()["items"]
            found = {one["signal_id"]: one for one in items}
            assert KEY not in found[over["signal_id"]]  # it has ended
            for item in (buy, sell):
                block = found[item["signal_id"]].pop(KEY)
                fits(block, about=True)
                assert [block[k] for k in ("planned", "costs", "total")] == by_hand(
                    item, amount
                )
                path = f"{practice.URL}/{item['signal_id']}?{query}"
                sizing = client.get(path).json()["signal"]["sizing"]
                assert sizing[KEY] == block
                # Made so that the loss with costs counted once is his risk.
                assert sizing["loss_if_stopped"] == f"-{amount}"
            sizes = [one.pop("size_usdt") for one in found.values()]
        assert all(D(size) > 0 for size in sizes)  # the ended one has it too
        assert list(found.values()) == plain["items"]  # nothing else changes


def test_the_practice_list_wants_both_numbers_and_usable_ones() -> None:
    client, _ = practice.serve(practice.filled(practice.made()))
    with client:
        for bad in (
            "account_size=1000",
            "risk_percent=1",
            "account_size=0&risk_percent=1",
            "account_size=1000&risk_percent=NaN",
        ):
            said = client.get(f"{practice.URL}?{bad}")
            assert said.status_code == 422, bad
            assert said.json()["code"] == "PRACTICE_SIZING_INVALID"


def test_gold_and_vt_ema_have_no_such_line() -> None:
    from trading_platform_api import vt_paper_record_api

    for module in (gold_signal_page, vt_paper_record_api):
        assert KEY not in Path(module.__file__).read_text("utf-8")
