"""A made-up 24-hour record that can be stopped at any moment (#516). ALL SYNTHETIC."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import test_all_hours_shown_516 as lane_r
from trading_platform_api.research import all_hours_counted as counted
from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import all_hours_rounds as rounds
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import hand_record_desk as desk
from trading_platform_api.research.broad_data import DAY_MS, QUARTER

S = lane_r.S
DELAY = ah.ENTRY_DELAY
OUTSIDE = "the signal is outside his hours"
PAGE = {
    "values": {"ema20": "1.5", "ema50": "1.4", "atr": None},
    "costs": {"share_of_risk_percent": "3.0"},
    "costs_usdt": {"round_trip": "0.15"},
    "event_risk": {"status": "NOT_KNOWN"},
    "strength": {"status": "NOT_SCORED"},
    "for_information": {"entry_price": "111.1", "stop_price": "99.9"},
}
ABOUT = {
    "entry_price": "111.1",
    "stop_price": "99.9",
    "size_usdt": "55.5",
    "risk_usdt": "5.05",
}


def cut(state: ah.State, at: int) -> ah.State:
    """The accounts as a round at ``at`` would have them, as far as answers and ends go."""
    accounts = {}
    for name, one in state.accounts.items():
        answers = [
            a
            if a.trade is None or a.trade.out + QUARTER <= at
            else replace(a, trade=replace(a.trade, is_open=True))
            for a in one.answers
            if a.entry + QUARTER <= at
        ]
        accounts[name] = replace(one, answers=answers, end=at)
    return replace(state, accounts=accounts, end=at)


def write(
    folder: Path,
    state: ah.State,
    at: int,
    marks: Mapping[str, Mapping[str, Any]] | None = None,
    status: str = "RECORDING",
    first: Mapping[Any, Any] | None = None,
) -> None:
    """The record's folder after its round at the close ``at``."""
    now, marks, first = at + 60_000, marks or {}, first or {}
    signals, all_marks = {}, {}
    for one in state.accounts["A"].answers:
        member, coin, side, close = one.key
        name = ah.name_of(one.key)
        if close > at:
            continue
        signals[name] = desk._signal(member, coin, side, close) | {
            "data_complete_at": rec._iso_ms(close + 5000),
            "about": ABOUT,
        }
        all_marks[name] = {
            "mark": "in time",
            "saved_at": rec._iso_ms(close + 60_000),
            "own_round": True,
        } | marks.get(name, {})
    there = cut(state, at)
    answers: dict[Any, Any] = {}
    for key, one in rounds.answers_of(there).items():
        entry = rec._parse(signals[key[1]]["entry_at"])
        # An answer that a recount changed comes with this round.
        told = [(now if key in first else entry + QUARTER + 60_000, one)]
        answers[key] = [*first.get(key, []), *told]
    program: Any = SimpleNamespace(
        state=there,
        clock=lambda: now,
        terms=SimpleNamespace(start=S),
        saved=SimpleNamespace(
            signals=signals,
            marks=all_marks,
            answers=answers,
            gone=set(),
            pages=dict.fromkeys(signals, PAGE),
            store=lane_r.STORE,
        ),
    )
    folder.mkdir(parents=True, exist_ok=True)
    counted.write(folder, lane_r.FACTS, program)
    start = {"start": rec._iso_ms(S), "end": rec._iso_ms(lane_r.FAR)}
    (folder / "start.json").write_text(json.dumps(start))
    said = start | {
        "status": status,
        "ran_at": rec._iso_ms(now),
        "last_round": rec._iso_ms(at),
        "stopped_at": None,
        "clock_ahead_ms": 12,
        "fetch_failed": [],
        "provisional_from": None,
        "not_in_yet": {},
    }
    (folder / "status.json").write_text(json.dumps(said))


def hand(state: ah.State, at: int) -> dict[str, Any]:
    """The API's own check of the running record at ``at``: account B is the same."""
    signals, trades, results = [], [], {}
    for one in cut(state, at).accounts["B"].answers + [
        a for a in state.accounts["B"].answers if a.key[3] <= at < a.entry + QUARTER
    ]:
        name, trade = ah.name_of(one.key), one.trade
        row = desk._signal(*one.key)
        if not ah.is_day_signal(one.key[3], one.entry):
            row |= {"state": "NOT_TAKEN", "reason": OUTSIDE}
        elif at < one.entry + QUARTER:
            row |= {"state": "WAITING_FOR_ENTRY", "about": ABOUT}
        elif trade is None:
            row |= {"state": "NOT_TAKEN", "reason": one.what}
        else:
            row |= desk._row(one.key[0], trade)
            row |= {"signal_id": name, "side": desk._side(one.key[2])}
            row["state"] = "ENTERED" if trade.is_open else "ENDED"
            trades.append(row)
            if not trade.is_open:
                results[name] = desk._exit(trade) | {
                    "result_usdt": rec._usdt(trade.net())
                }
        signals.append(row)
    return {
        "since": rec._iso_ms(at - DAY_MS),
        "candles_to": rec._iso_ms(at),
        "ended": False,
        "signals": signals,
        "trades": trades,
        "open": [t["signal_id"] for t in trades if t["signal_id"] not in results],
        "results": results,
        "exits": [],
        "pages": {s["signal_id"]: PAGE for s in signals},
    }
