"""Every open signal of every list, in one shape, for the results so far (#516,
``owner-answer:common-signal-card-build``; ``results_so_far.py``).

Only reading: each list's own answer or store says what is open, at which entry, stop and
size, and how it counts its costs. Nothing here leaves the API: the hidden trades of the
paper record are in it too, so that a stop touched while one was hidden is still known
after the owner's note.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from trading_platform_api import all_hours_desk_api as all_hours
from trading_platform_api import gold_signal_page, hidden_coins
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import hand_paper_record_desk_api as paper
from trading_platform_api import order_flow_paper_api as flow_api
from trading_platform_api import practice_signals_api as practice_api
from trading_platform_api import vt_paper_record_api as vt_api
from trading_platform_api.order_flow_live import desk as flow_desk
from trading_platform_api.practice_signals.document import parse, sizing
from trading_platform_api.practice_signals.rules import MINUTE
from trading_platform_api.research.broad_trades import STRESS, cost_a_side
from trading_platform_api.research.vt_trend import PROTOCOL as VT

LOGGER = logging.getLogger(__name__)
D = Decimal
Json = dict[str, Any]
PRACTICE, GOLD, PAPER, VT_EMA, FLOW, ALL_HOURS = (
    *("practice", "gold", "paper", "vt", "flow", "all-hours"),
)
LISTS = (PRACTICE, GOLD, PAPER, VT_EMA, FLOW, ALL_HOURS)
NOT_ENTERED, OPEN, FEED_LOST, TURNED = "NOT_ENTERED", "OPEN", "FEED_LOST", "TURNED"


@dataclass(frozen=True)
class Part:
    """One position: a signal has one, order flow one for each stop, the 24-hour record
    one for each account. ``rate``: fee and slippage of one side, counted ``stress``
    times on the value going in and coming out."""

    name: str
    entered_at: datetime
    entry: Decimal
    rate: Decimal
    stress: Decimal = D(1)
    size: Decimal | None = None  # USDT at the entry; None: only a percentage
    stop: Decimal | None = None
    target: Decimal | None = None
    until: datetime | None = None  # the time limit
    # The first minute to look at, where the entry's time is only its minute's opening.
    look_from: datetime | None = None
    funding: Decimal | None = None  # part of the entry's value; minus = paid
    slip_out: Decimal = D(0)  # where the entry price already holds its slippage


@dataclass(frozen=True)
class Signal:
    list: str
    signal_id: str
    coin: str
    side: int
    state: str
    parts: tuple[Part, ...] = ()

    @property
    def key(self) -> tuple[str, str]:
        return self.list, self.signal_id


@dataclass(frozen=True)
class Found:
    signals: tuple[Signal, ...]
    unread: tuple[str, ...]  # lists without an answer


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


def _from_ms(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, UTC)


def _side(name: str) -> int:
    return 1 if name.lower() in ("long", "buy") else -1


def _maybe(value: Any) -> Decimal | None:
    return None if value is None else D(str(value))


# ---- each list --------------------------------------------------------------------------


async def practice(state: Any, money: tuple[Decimal, Decimal] | None) -> list[Signal]:
    engine = getattr(state, "practice_engine", None)
    found = []
    for stored in [] if engine is None else await engine.store.unfinished():
        one = stored.document
        name, coin, side = one["signal_id"], one["coin"], _side(one["side"])
        event = next((e for e in stored.events if e["state"] == "TRIGGERED"), None)
        if event is None:
            found.append(Signal(PRACTICE, name, coin, side, NOT_ENTERED))
            continue
        size = None if money is None else sizing(one, *money)["position_size_usdt"]
        until = practice_api._latest_exit(stored)
        part = Part(
            "",
            event["occurred_at"],
            D(event["price"]),
            D(one["costs"]["round_trip_percent"]) / 200,
            size=_maybe(size),
            stop=D(one["plan"]["stop"]),
            target=D(one["plan"]["target"]),
            until=None if until is None else parse(until),
            look_from=event["occurred_at"] + MINUTE,
        )
        found.append(Signal(PRACTICE, name, coin, side, OPEN, (part,)))
    return found


async def gold(state: Any, now: datetime) -> list[Signal]:
    _, items = await practice_api.s4_items(state)
    still = [
        one
        for one in items
        if one["outcome"] is None and one["plan"]["entry"] is not None
    ]
    found = []
    for one in await asyncio.to_thread(gold_signal_page.with_pages, still, now):
        paid = _maybe(one["page"]["funding_while_open_percent"])
        part = Part(
            "",
            _at(one["candle_close_time"]),
            D(one["plan"]["entry"]),
            D(one["costs"]["round_trip_percent"]) / 200,
            funding=None if paid is None else paid / 100,
        )
        side = _side(one["side"])
        found.append(Signal(GOLD, one["signal_id"], one["coin"], side, OPEN, (part,)))
    return found


def paper_signals(answer: Json, last: Mapping[str, Any] | None) -> list[Signal]:
    """``answer``: as ``before_notes``. One that the record or the last check knows as
    ended is not open any more."""
    over = notes._ended(answer)
    rows = {
        one["signal_id"]: one
        for one in [*(answer["today"]["signals"] or []), *(answer["open_trades"] or [])]
        if one.get("state") in (None, "ENTERED", "WAITING_FOR_ENTRY")
    }
    ends, paid = (last or {}).get("latest_exits") or {}, (last or {}).get("funding")
    found = []
    for name, one in rows.items():
        side = _side(one["side"])
        if name in over:
            continue
        if one["entry_price"] is None:
            found.append(Signal(PAPER, name, one["coin"], side, NOT_ENTERED))
            continue
        size = D(one["size_usdt"])
        until = one.get("latest_exit_at") or ends.get(name)
        funding = _maybe(((paid or {}).get(name) or {}).get("funding_so_far_usdt"))
        part = Part(
            "",
            _at(one["entry_at"]),
            D(one["entry_price"]),
            cost_a_side(one["coin"]),
            STRESS,
            size=size,
            stop=D(one["stop_price"]),
            until=None if until is None else _at(until),
            funding=None if funding is None else funding / size,
        )
        found.append(Signal(PAPER, name, one["coin"], side, OPEN, (part,)))
    return found


def vt_signals(answer: Json) -> list[Signal]:
    """The entry price holds its slippage already; the fee of both sides and the
    slippage of the way out are taken off here."""
    found = []
    for one in answer["coins"]:
        held, coin = one["at_last_daily_close"], one["symbol"]
        if held is None or held["position"] == "flat":
            continue
        side, entry = _side(held["position"]), D(held["average_entry_price"])
        size = D(held["size_coin_units"]) * entry
        part = Part(
            "",
            _at(held["entry_date"]),
            entry,
            VT.taker_fee,
            size=size,
            funding=D(held["funding_while_open_usdt"]) / size,
            slip_out=VT.slippage_majors,
        )
        turned = (one["direction_now"] or {}).get("differs_from_figures") is True
        state = TURNED if turned else OPEN
        found.append(Signal(VT_EMA, coin, coin, side, state, (part,)))
    return found


def flow_signals(answer: Json) -> list[Signal]:
    """The trades counted for him: 120 seconds after the signal, both stops."""
    feed = answer["feed"]
    coins = feed["coins"] or {}
    old = feed["state"] == "LOST" and feed["since"] == feed["as_of"]
    down = old or feed["state"] == "NOT_RUNNING"
    found = []
    for one in answer["signals"]:
        mine = [t for t in one["trades"] if t["delay_seconds"] == flow_desk.BY_HAND]
        states = {t["state"] for t in mine}
        side, lost = _side(one["side"]), down
        lost |= any(s["lost_since"] for s in (coins.get(one["coin"]) or {}).values())
        if one["confirmed"] is False or one["tab"] != "ACTIVE":
            continue
        if flow_desk.UNRESOLVED in states or (flow_desk.OPEN in states and lost):
            state = FEED_LOST
        elif flow_desk.OPEN in states:
            state = OPEN
        elif flow_desk.WAITING in states:
            state = NOT_ENTERED
        else:
            continue
        parts = []
        for trade in mine if state == OPEN else []:
            if trade["state"] != flow_desk.OPEN:
                continue
            entry, stop = D(trade["entry"]), D(trade["stop"])
            # What the list says: costs of both sides in percent of the price loss.
            both = D(trade["cost_percent"]) / 100 * abs(entry - stop) / entry
            parts.append(
                Part(
                    trade["stop_kind"],
                    _from_ms(trade["entered_at"]),
                    entry,
                    both / 2,
                    STRESS,
                    size=D(trade["size"]) * entry,
                    stop=stop,
                    target=D(trade["target"]),
                    until=_from_ms(trade["limit_at"]),
                )
            )
        found.append(Signal(FLOW, one["id"], one["coin"], side, state, tuple(parts)))
    return found


def all_hours_signals(answer: Json, now: datetime) -> list[Signal]:
    """A trade that the 24-hour record itself holds back is not in its answer, and so
    not here."""
    found = []
    for one in answer["signals"] or []:
        coin, side = one["coin"], _side(one["side"])
        parts = [
            Part(
                name,
                _at(one["entry_at"]),
                D(held["entry_price"]),
                cost_a_side(coin),
                STRESS,
                size=_maybe(held["size_usdt"]),
                stop=D(held["stop_price"]),
                until=held["time_limit_at"] and _at(held["time_limit_at"]),
            )
            for name, held in one["accounts"].items()
            if held["state"] == "OPEN" and held.get("entry_price") is not None
        ]
        if parts:
            state = OPEN
        elif now < _at(one["entry_at"]) and not one["gone"]:
            state = NOT_ENTERED
        else:
            continue
        found.append(
            Signal(ALL_HOURS, one["signal_id"], coin, side, state, tuple(parts))
        )
    return found


# ---- all of them ------------------------------------------------------------------------


async def read(
    state: Any, now: datetime, money: tuple[Decimal, Decimal] | None = None
) -> Found:
    """A list that fails is left out and named; the others stay."""
    checker = getattr(state, "hand_signal_checker", None)
    last = None if checker is None else checker.last

    def of_paper() -> list[Signal]:
        return paper_signals(paper.before_notes(now, checker, None), last)

    def of_flow() -> list[Signal]:
        at = int(now.timestamp() * 1000)
        answer = flow_api.answer(flow_api._root(), notes.folder(), at)
        if answer["status"] == "UNREADABLE":
            raise ValueError("unreadable")
        return flow_signals(answer)

    def of_all_hours() -> list[Signal]:
        answer = all_hours.record_answer(
            all_hours.root(), now, all_hours.checkers_of(state), notes.folder()
        )
        return all_hours_signals(answer, now)

    made: dict[str, Callable[[], Any]] = {
        PRACTICE: lambda: practice(state, money),
        GOLD: lambda: gold(state, now),
        PAPER: lambda: asyncio.to_thread(of_paper),
        VT_EMA: lambda: asyncio.to_thread(
            lambda: vt_signals(vt_api.record_answer(now))
        ),
        FLOW: lambda: asyncio.to_thread(of_flow),
        ALL_HOURS: lambda: asyncio.to_thread(of_all_hours),
    }
    found: list[Signal] = []
    unread = []
    for name, make in made.items():
        try:
            found += await make()
        except Exception as exc:  # noqa: BLE001 - its type alone is told
            LOGGER.warning("open_signals_not_read %s %s", name, type(exc).__name__)
            unread.append(name)
    return Found(tuple(found), tuple(unread))


# ---- what may be shown ------------------------------------------------------------------


@dataclass(frozen=True)
class Hiding:
    """The newest word on which coins are closed. ``waits``: see ``hidden_coins``."""

    waits: hidden_coins.Waits
    unmarked: frozenset[str] | None  # entered paper trades without a note
    noted: frozenset[str]
    protected: Json

    def of(self, one: Signal) -> str | None:
        """None: open. ``""``: the hidden trade itself, it has no row at all."""
        if one.list == GOLD:
            return None
        oldest = (self.waits or {}).get(one.coin)
        if one.list == PAPER:
            mine = one.signal_id in (self.unmarked or ())
            if self.unmarked is None:
                mine = one.signal_id not in self.noted
            if oldest is not None:
                later = notes._later(one.signal_id, oldest)
                return "" if mine and not later else hidden_coins.AFTER
            if mine and one.state != NOT_ENTERED:
                return ""
        if one.state == NOT_ENTERED:
            return None
        if oldest is not None:
            return hidden_coins.AFTER
        coins = self.protected["protected_coins"]
        if self.waits is None or coins == "all":
            return hidden_coins.NOT_NOW
        return hidden_coins.AFTER if one.coin in coins else None


CLOSED_TO_ALL: Json = {
    "protected_coins": "all",
    "protected_next": [],
    "protected_good_until": None,
}


def hiding(state: Any, now: datetime) -> Hiding:
    """Any error closes everything."""
    checker = getattr(state, "hand_signal_checker", None)
    try:
        held = all_hours.read_notes(notes.folder())
        found = hidden_coins.waits(now, checker)
        unmarked = None
        last = None if checker is None else checker.last
        if found is not None:
            answer = paper.before_notes(now, checker, None)
            unmarked = frozenset(notes._without_note(answer, last, held or {}, now))
        newest = all_hours.newest(all_hours.checkers_of(state))
        if found == {} and last is None:  # no paper record is set up, or it stopped
            protected = CLOSED_TO_ALL | {"protected_coins": []}
        else:
            protected = notes.protected(newest, held, now)
        return Hiding(found, unmarked, frozenset(held or ()), protected)
    except Exception as exc:  # noqa: BLE001 - an error never opens a figure
        LOGGER.warning("hiding_not_known %s", type(exc).__name__)
        return Hiding(None, None, frozenset(), dict(CLOSED_TO_ALL))
