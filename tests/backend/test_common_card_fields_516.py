"""The fields for the one common signal card (#516, ``common-signal-card-rules`` and its
addition 1, sections 3 and 10). ALL DATA SYNTHETIC: made-up prices, trades and notes; no
result about any market."""

from __future__ import annotations

import asyncio
import json
import shutil
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_order_flow_paper_api_516 as flow
import test_practice_signals_516 as made_up
import test_vt_paper_record as vt_made_up
from test_hand_paper_marks_516 import (
    Desk,
    app,
    docker_environment,
    later,
    raw,
    rows,
    stack,
)
from test_older_note_first_516 import A, B, C, answer_of, last_of, opened, today
from test_order_flow_paper_api_516 import place
from trading_platform_api import futures_api, hidden_coins
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import hand_paper_record_desk_api as desk_api
from trading_platform_api import order_flow_paper_api as flow_api
from trading_platform_api import practice_signals_api as practice_api
from trading_platform_api import vt_paper_record_api as vt_api
from trading_platform_api.practice_signals import document, store
from trading_platform_api.practice_signals.rules import Event
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import vt_paper_record as vt_rec

__all__ = ["app", "docker_environment", "later", "place", "raw", "rows", "stack"]
AFTER, NOT_NOW = hidden_coins.AFTER, hidden_coins.NOT_NOW
OPEN_IN_ETH = "2027-03-04T08:00:00Z"  # T1 and R2 both hold ETH then
VT, FLOW = "/api/research/vt-ema-paper-record", flow.PATH


# ---- the practice list: size and latest end -------------------------------------------------


def money(size: str = "1000", risk: str = "0.5") -> tuple[Decimal, Decimal]:
    return Decimal(size), Decimal(risk)


def with_event(item: dict[str, Any], state: str, at: datetime) -> store.Stored:
    kept = made_up.filled(item)
    event = Event(state, at, None, None, None, None)
    asyncio.run(kept.add_events(item["signal_id"], [event], at))
    return kept.items[item["signal_id"]]


@pytest.mark.parametrize("frame", ["15m", "1h", "4h"])
def test_the_latest_end_before_and_after_the_entry(frame: str) -> None:
    item = made_up.made(timeframe=frame)
    step = {"15m": 15, "1h": 60, "4h": 240}[frame]
    hold = timedelta(minutes=step * item["plan"]["hold_candles"])
    waiting = practice_api.summary(store.Stored(item))
    assert waiting["latest_exit_at"] == document.iso(
        document.parse(item["expires_at"]) + hold
    )
    entry = document.parse(item["track_from"]) + timedelta(minutes=7)
    entered = practice_api.summary(with_event(item, "TRIGGERED", entry))
    assert entered["latest_exit_at"] == document.iso(entry + hold)
    assert entered["latest_exit_at"] <= waiting["latest_exit_at"]


@pytest.mark.parametrize("state", ["CLOSED", "CANCELLED"])
def test_an_ended_signal_keeps_its_size_and_has_no_latest_end(state: str) -> None:
    item = made_up.made()
    ended = with_event(item, state, made_up.NOON + made_up.H)
    shown = practice_api.summary(ended, money())
    size = document.sizing(item, *money())["position_size_usdt"]
    assert shown["size_usdt"] == size and Decimal(size) > 0
    assert shown["latest_exit_at"] is None and "loss_at_stop_usdt" not in shown


def test_the_list_gives_the_pages_own_size_and_none_without_an_account() -> None:
    item = made_up.made()
    client, _ = made_up.serve(made_up.filled(item))
    with client:
        query = "account_size=1000&risk_percent=0.5"
        (row,) = client.get(f"{made_up.URL}?{query}").json()["items"]
        page = client.get(f"{made_up.URL}/{item['signal_id']}?{query}").json()
        (bare,) = client.get(made_up.URL).json()["items"]
    assert row["size_usdt"] == page["signal"]["sizing"]["position_size_usdt"]
    assert "size_usdt" not in bare and bare["latest_exit_at"] == row["latest_exit_at"]


# ---- which coins wait ------------------------------------------------------------------------


def test_the_oldest_trade_without_a_note_is_named() -> None:
    """A and B are open; C waits for its entry, which has passed since the check."""
    answer = answer_of(still=[opened(A), opened(B)], signals=[today(C, "ENTERED")])
    last, now = last_of(answer), datetime(2027, 3, 1, 12, 1, tzinfo=UTC)
    note = {"marked_at": "2027-03-01T11:00:00Z"}
    assert notes.coins_waiting(answer, last, {}, now) == {"ETHUSDT": A}
    assert notes.coins_waiting(answer, last, {A: note}, now) == {"ETHUSDT": B}
    assert notes.coins_waiting(answer, last, {A: note, B: note, C: note}, now) == {}
    passed = answer_of(signals=[today(C, "WAITING_FOR_ENTRY")])
    last = last_of(passed)
    assert notes.coins_waiting(passed, last, {}, now) == {"ETHUSDT": C}
    before = datetime(2027, 3, 1, 10, 14, tzinfo=UTC)
    assert notes.coins_waiting(passed, last, {}, before) == {}
    out = answer_of(still=[opened(A)], exits=[{"signal_id": A}])
    assert notes.coins_waiting(out, last_of(out), {}, now) == {}


def names_in(app: Desk, coin: str) -> list[str]:
    found = [n for n in app.checker.last["open"] if n.split(":")[1] == coin]
    return sorted(found, key=lambda one: one.split(":", 3)[3])


def test_the_notes_open_a_coin_one_after_the_other(app: Desk) -> None:
    app.at(rec._parse(OPEN_IN_ETH))
    older, newer = names_in(app, "ETHUSDT")
    assert hidden_coins.waits(app.now, app.checker)["ETHUSDT"] == older
    assert app.save(older).status_code == 201
    assert hidden_coins.waits(app.now, app.checker)["ETHUSDT"] == newer
    assert app.save(newer).status_code == 201
    assert "ETHUSDT" not in hidden_coins.waits(app.now, app.checker)
    # Damaged notes count as not saved; an old check alone closes nothing more.
    later_on = app.now + timedelta(hours=9)
    assert "ETHUSDT" not in hidden_coins.waits(later_on, app.checker)
    (app.place / notes.MARKS).write_text("{")
    assert hidden_coins.waits(app.now, app.checker)["ETHUSDT"] == older


def test_what_is_not_known_is_closed_and_no_record_closes_nothing(
    app: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert hidden_coins.waits(app.now, app.checker) is None  # no check has finished
    assert hidden_coins.waits(app.now, None) is None
    app.at(rec._parse(OPEN_IN_ETH))
    real = desk_api.before_notes(app.now, app.checker, None)

    def says(**more: Any) -> Any:
        answer = real | more
        monkeypatch.setattr(desk_api, "before_notes", lambda *_: answer)
        return hidden_coins.waits(app.now, app.checker)

    assert says(reason_code="FILES_UNREADABLE") is None
    assert says(trades_problem="synthetic") is None
    assert says(reason_code="NO_FREEZE_RECORD") == {}
    assert says(record=real["record"] | {"status": "STOPPED"}) == {}

    def broken(*_: Any) -> Any:
        raise KeyError("synthetic")

    monkeypatch.setattr(desk_api, "before_notes", broken)
    state = SimpleNamespace(hand_signal_checker=app.checker)
    assert hidden_coins.waits_now(state) is None


def test_a_check_that_ends_while_the_desk_answers_is_for_the_next_answer(
    app: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Or today's signals would stand there without their pages (SYNTHETIC)."""
    app.at(rec._parse(OPEN_IN_ETH))
    first, app.checker.last = app.checker.last, None  # the API has just started
    at_once = desk_api._additions

    def meanwhile(body: Any) -> Any:
        app.checker.last = first
        return at_once(body)

    monkeypatch.setattr(desk_api, "_additions", meanwhile)
    before = desk_api.desk_answer(app.now, app.checker, None)
    assert app.checker.last is first and before["today"]["candles_to"] is None
    after = desk_api.desk_answer(app.now, app.checker, None)
    assert after["today"]["candles_to"] == first["candles_to"]


# ---- through the two routes ------------------------------------------------------------------


def clock(at: Any) -> Any:
    class Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return at()

    return Clock


@pytest.fixture
def both(app: Desk, place: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """The paper record, VT-EMA (two open buys) and order flow under one root."""
    root = Path(desk_api.own._root()).parent  # type: ignore[arg-type]
    own = tmp_path / "vt"
    own.mkdir()
    with monkeypatch.context() as patch:
        vt_made_up.test_daily_check_stores_the_files_and_the_api_reads_them(own, patch)
    shutil.copytree(own / vt_rec.FOLDER, root / vt_rec.FOLDER)
    vt_api._CACHE.clear()
    day = datetime(2027, 1, 2, 0, 30, tzinfo=UTC)
    monkeypatch.setenv(futures_api.ROOT_ENV, str(root))
    monkeypatch.setattr(vt_api, "datetime", clock(lambda: day))
    monkeypatch.setattr(hidden_coins, "datetime", clock(lambda: app.now))
    monkeypatch.setattr(flow_api, "_root", lambda: place.root)
    monkeypatch.setattr(flow_api, "_wall", lambda: flow.NOW)
    yield app
    vt_api._CACHE.clear()


def coin_of(app: Desk, symbol: str) -> dict[str, Any]:
    answer = app.api.get(VT)
    assert answer.status_code == 200, answer.text
    return next(one for one in answer.json()["coins"] if one["symbol"] == symbol)


def signal_in(app: Desk) -> dict[str, Any]:
    answer = app.api.get(FLOW)
    assert answer.status_code == 200, answer.text
    (one,) = answer.json()["signals"]
    return one


WHY = ("running_after_note_on", "running_hidden", "size_at_entry_usdt")


def bare(one: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in one.items() if k not in WHY}


def why(one: dict[str, Any]) -> tuple[Any, Any]:
    return tuple(one[name] for name in WHY[:2])  # type: ignore[return-value]


def record_says(symbol: str) -> dict[str, Any]:
    body = vt_api.record_answer(vt_api.datetime.now(UTC))
    return next(one for one in body["coins"] if one["symbol"] == symbol)


def closed_as_it_should(shown: dict[str, Any], real: dict[str, Any]) -> None:
    held, was = shown["at_last_daily_close"], real["at_last_daily_close"]
    size = Decimal(was["size_coin_units"]) * Decimal(was["average_entry_price"])
    assert Decimal(shown["size_at_entry_usdt"]) == round(size, 2)
    assert shown["size_at_entry_usdt"] != was["size_notional_usdt"]
    assert {held[name] for name in hidden_coins.VT_RUNNING} == {None}
    assert None not in {was[name] for name in hidden_coins.VT_RUNNING}
    kept = was.keys() - set(hidden_coins.VT_RUNNING)
    assert {k: held[k] for k in kept} == {k: was[k] for k in kept}
    assert shown["result_since_start_usdt"] is shown["page"]["last_close"] is None
    page = {k: v for k, v in real["page"].items() if k != "last_close"}
    assert {k: v for k, v in shown["page"].items() if k != "last_close"} == page
    changed = {"at_last_daily_close", "result_since_start_usdt", "page"}
    rest = real.keys() - changed
    assert {k: shown[k] for k in rest} == {k: real[k] for k in rest}


def test_vt_ema_in_a_coin_that_waits_for_his_note(both: Desk) -> None:
    both.at(rec._parse(OPEN_IN_ETH))
    for name in names_in(both, "ETHUSDT"):
        shown = coin_of(both, "ETHUSDT")
        assert why(shown) == (name, AFTER)
        closed_as_it_should(shown, record_says("ETHUSDT"))
        assert both.save(name).status_code == 201
    shown = coin_of(both, "ETHUSDT")
    assert why(shown) == (None, None) and bare(shown) == record_says("ETHUSDT")
    for name in names_in(both, "BTCUSDT"):
        assert both.save(name).status_code == 201
    assert bare(coin_of(both, "BTCUSDT")) == record_says("BTCUSDT")


def test_without_a_finished_check_both_say_not_shown_now(both: Desk, place) -> None:
    name = "OF1-BTCUSDT-buy-1"
    lines = (flow.signal(name), flow.published(name), flow.entry(name))
    place(*lines, open_trades=[flow.running(name, "close"), flow.running(name, "wide")])
    shown = coin_of(both, "BTCUSDT")
    assert why(shown) == (None, NOT_NOW)
    closed_as_it_should(shown, record_says("BTCUSDT"))
    one = signal_in(both)
    assert why(one) == (None, NOT_NOW)
    assert {t["about"] for t in one["trades"]} == {None}


def test_order_flow_in_a_coin_that_waits_for_his_note(both: Desk, place) -> None:
    name = "OF1-ETHUSDT-buy-1"
    lines = (flow.signal(name), flow.published(name), flow.entry(name))
    open_now = [flow.running(name, "close"), flow.running(name, "wide")]
    both.at(rec._parse(OPEN_IN_ETH))
    first, _ = names_in(both, "ETHUSDT")

    (real,) = place(*lines, open_trades=open_now)["signals"]
    one = signal_in(both)
    assert why(one) == (first, AFTER)
    assert [t["state"] for t in one["trades"]] == [t["state"] for t in real["trades"]]
    for shown, was in zip(one["trades"], real["trades"], strict=True):
        assert shown == was | {"about": None}
    assert any(t["about"] for t in real["trades"])
    assert {k: one[k] for k in real if k != "trades"} == {
        k: real[k] for k in real if k != "trades"
    }

    # One stop has ended: its result stays, the other one's running result does not.
    half = (*lines, flow.end(name, "close", "-4.68"))
    place(*half, open_trades=open_now[1:])
    close, wide = flow.by_hand(signal_in(both))
    assert close["state"] == "ENDED" and close["about"]["result_1_5x_usdt"] == "-4.68"
    assert wide["state"] == "OPEN" and wide["about"] is None

    # Both have ended: everything stays.
    (real,) = place(*half, flow.end(name, "wide", "7.98"))["signals"]
    one = signal_in(both)
    assert "OPEN" not in {t["state"] for t in real["trades"]}
    assert why(one) == (None, None) and bare(one) == real

    place(*lines, open_trades=open_now)
    for waiting in names_in(both, "ETHUSDT"):
        assert both.save(waiting).status_code == 201
    (real,) = place(*lines, open_trades=open_now)["signals"]
    one = signal_in(both)
    assert why(one) == (None, None) and bare(one) == real


def test_far_up_and_far_down_give_the_same_answers(both: Desk, place) -> None:
    both.at(rec._parse(OPEN_IN_ETH))
    name = "OF1-ETHUSDT-buy-1"
    lines = (flow.signal(name), flow.published(name), flow.entry(name))
    found = hidden_coins.waits(both.now, both.checker)
    real = vt_api.record_answer(vt_api.datetime.now(UTC))
    flows, coins = set(), set()
    for about in ("99.99", "-99.99"):
        held = [
            flow.running(name, stop) | dict.fromkeys(("about_1x", "about_1_5x"), about)
            for stop in ("close", "wide")
        ]
        place(*lines, open_trades=held)
        flows.add(json.dumps(signal_in(both), sort_keys=True))
        moved = [
            one
            | {
                "at_last_daily_close": one["at_last_daily_close"]
                | dict.fromkeys(hidden_coins.VT_RUNNING, about),
                "result_since_start_usdt": about,
                "page": one["page"] | {"last_close": about},
            }
            for one in real["coins"]
        ]
        answer = hidden_coins.vt_closed(real | {"coins": moved}, found)
        eth = next(one for one in answer["coins"] if one["symbol"] == "ETHUSDT")
        coins.add(json.dumps(eth, sort_keys=True))
    assert len(flows) == len(coins) == 1


def test_a_flat_position_and_a_waiting_signal_have_nothing_to_hide() -> None:
    held = {"position": "flat", "size_coin_units": None}
    flat = {"symbol": "ETHUSDT", "at_last_daily_close": held}
    none = {"symbol": "ETHUSDT", "at_last_daily_close": None}
    waiting = {"coin": "ETHUSDT", "trades": [{"state": "WAITING", "about": None}]}
    nothing = dict.fromkeys(WHY)
    for found in ({"ETHUSDT": A}, None):
        coins = hidden_coins.vt_closed({"coins": [flat, none]}, found)["coins"]
        assert coins == [flat | nothing, none | nothing]
        (one,) = hidden_coins.flow_closed({"signals": [waiting]}, found)["signals"]
        assert one == waiting | dict.fromkeys(WHY[:2])
