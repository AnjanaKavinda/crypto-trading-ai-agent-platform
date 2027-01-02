"""Focused tests for the Telegram messages of the paper lists (#516).

Everything here is SYNTHETIC: the signals, prices, results, clock, token and chat are
invented, and a made-up transport stands in for Telegram. No network is used.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_vt_paper_record as vt_made
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_forward_api_postgresql import fresh_database as fresh_database
from test_hand_record_desk_516 import checked, closes_with_a_signal, moment
from test_hand_record_desk_516 import later as later
from test_hand_record_desk_516 import raw as raw
from test_hand_record_desk_516 import rows as rows
from test_lineage_postgresql import database_url as database_url
from test_signal_scheduler import Clock
from test_telegram_notifications_690 import CONFIG, FakeTransport, signal
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import hand_paper_record_desk_api as desk_api
from trading_platform_api import paper_looks as looks
from trading_platform_api import paper_messages as papers
from trading_platform_api import paper_texts as texts
from trading_platform_api.config import (
    AppSettings,
    DeploymentEnvironment,
    OperatingMode,
)
from trading_platform_api.hand_paper_record_desk_api import phone_since
from trading_platform_api.main import create_app
from trading_platform_api.notifications import (
    DispatchStore,
    Notifier,
    SendFailed,
    TelegramTransport,
)
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import hand_record_desk as desk
from trading_platform_api.research.all_hours_record import SENTENCES
from trading_platform_api.research.broad_data import DAY_MS, QUARTER

ROOT = Path(__file__).resolve().parents[2]
NOON = datetime(2027, 3, 1, 8, 0, tzinfo=UTC)  # 13:30 Colombo, a 4h close


def iso(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


class Table:
    """In-memory stand-in for ``notification_dispatches`` with its times."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], tuple[datetime, str | None, str | None]] = {}

    async def claim(self, key, event, text, at, covers=(), detail=None) -> bool:
        assert len(key) <= 160 and len(detail or "") <= 64
        if (key, event) in self.rows:
            return False
        self.rows[key, event] = (at, text, detail)
        for one in covers:
            self.rows.setdefault((one, "ABANDONED"), (at, None, "IN_DIGEST"))
        return True

    async def record(self, key, event, at, detail=None) -> None:
        self.rows.setdefault((key, event), (at, None, detail))

    async def known(self, keys, events=None) -> set[str]:
        return {
            k
            for k, e in self.rows
            if k in set(keys) and (events is None or e in events)
        }

    async def times(self, keys) -> dict[str, dict[str, datetime]]:
        found: dict[str, dict[str, datetime]] = {}
        for (key, event), (at, _, _) in self.rows.items():
            if key in keys:
                found.setdefault(key, {})[event] = at
        return found

    async def marks(self) -> list[tuple[str, datetime]]:
        return [(k, at) for (k, _), (at, _, _) in self.rows.items() if k[:5] == "mark:"]

    async def since(self, at) -> dict[str, dict[str, str | None]]:
        found: dict[str, dict[str, str | None]] = {}
        for (key, event), (_, text, _) in self.rows.items():
            found.setdefault(key, {})[event] = text
        return {
            k: v
            for k, v in found.items()
            if (k, "CLAIMED") in self.rows and self.rows[k, "CLAIMED"][0] >= at
        }

    def stages(self) -> list[str]:
        return [k.rsplit(":", 1)[1] for k, e in self.rows if e == "CLAIMED"]


@dataclass
class Checks:
    """The page's check, set by hand."""

    last: Any = None
    checked: int | None = None
    checked_at: datetime | None = None
    problem: str | None = None
    steps: int = 0

    async def step(self) -> bool:
        self.steps += 1
        return False


PAGE = {
    "costs": {"share_of_risk_percent": "3.0"},
    "costs_usdt": {"round_trip": "0.15"},
    "event_risk": {
        "status": "KNOWN",
        "hours": 12,
        "event": {"name": "CPI", "at": "2027-03-01T13:30:00Z"},
    },
    "strength": {
        "status": "SCORED",
        "points": 2,
        "out_of": 3,
        "parts": {
            "costs": {"state": "YES", "reason": "Stop 6.7% away"},
            "level": {"state": "DOES_NOT_COUNT", "reason": "no level"},
            "trend": {"state": "YES", "reason": "4h and 1d up"},
            "event_risk": {"state": "NO", "reason": "CPI is near"},
        },
    },
    "for_information": {"entry_price": "0.8071", "stop_price": "0.7527"},
}
FIGURES = {
    "entry_price": "0.8072",
    "stop_price": "0.7528",
    "size_usdt": "74.21",
    "risk_usdt": "5.01",
}
SECRETS = (
    "0.8072",
    "0.7528",
    "0.8071",
    "0.7527",
    "74.21",
    "5.01",
    "Stop 6.7%",
    "1d up",
)


def row(
    state: str, at: datetime = NOON, coin="ADAUSDT", key="t3-4h", side="long", **kw
):
    """A SYNTHETIC signal as the hourly check gives it."""
    one = {
        "signal_id": f"{key}:{coin}:{side}:{iso(at)}",
        "member_key": key,
        "coin": coin,
        "side": side,
        "signal_at": iso(at),
        "entry_at": iso(at + timedelta(minutes=15)),
        "exact_at": iso(at + timedelta(minutes=30)),
        "state": state,
        "about": FIGURES if state == "WAITING_FOR_ENTRY" else None,
        "reason": None,
        "likely_reason": None,
        **(FIGURES if state in ("ENTERED", "ENDED") else dict.fromkeys(FIGURES)),
    }
    return one | kw


def end_of(one: dict[str, Any], at: datetime, result: str = "-5.21") -> dict[str, Any]:
    return {
        one["signal_id"]: {
            "exit_at": iso(at),
            "exit_price": "0.7528",
            "exit_reason": "stop",
            "result_usdt": result,
        }
    }


def check(*signals, to: datetime, held=(), ended=None, since=NOON - timedelta(hours=8)):
    trades = [*held, *(s for s in signals if s["state"] in ("ENTERED", "ENDED"))]
    ended = ended or {}
    return {
        "since": iso(since),
        "candles_to": iso(to),
        "ended": False,
        "signals": list(signals),
        "trades": trades,
        "open": [t["signal_id"] for t in trades if t["signal_id"] not in ended],
        "results": ended,
        "exits": [],
        "pages": {s["signal_id"]: PAGE for s in signals},
    }


@dataclass
class Phone:
    """The service with a made-up Telegram."""

    env: dict[str, str] = field(default_factory=lambda: {papers.LISTS_ENV: "paper"})
    table: Any = field(default_factory=Table)
    transport: FakeTransport = field(default_factory=FakeTransport)
    clock: Clock = field(default_factory=lambda: Clock(NOON - timedelta(hours=1)))
    signals: Any = None

    def __post_init__(self) -> None:
        self.page, self.night = Checks(), Checks()
        self.start()

    def start(self) -> None:
        """The API starts (again)."""
        chosen = papers.choices(self.env)
        self.notifier = Notifier(
            CONFIG,
            self.transport,
            self.table,
            self.signals,
            quiet=chosen.is_quiet if chosen.quiet else None,
            clock=self.clock,
            sleep=self.clock.sleep,
        )
        self.marks = papers.ListMarks(
            self.table, chosen.lists, clock=self.clock, sleep=self.clock.sleep
        )
        asyncio.run(self.marks.run_forever())
        self.service = papers.PaperMessages(
            self.notifier, chosen, self.marks, page=self.page, night=self.night
        )
        asyncio.run(self.notifier.recover())

    def at(self, now: datetime, last: dict[str, Any]) -> list[str]:
        """The check of this moment is there; what the phone gets."""
        self.clock.now = now
        before = len(self.transport.sent)
        wanted = desk.wanted_all_hours(now)
        source = self.page if desk.wanted_cut(now) == wanted else self.night
        source.last, source.checked, source.checked_at = last, wanted, now
        asyncio.run(self.service.step())
        assert not self.service.problems, self.service.problems
        return self.transport.sent[before:]


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(notes.FOLDER_ENV, str(tmp_path))
    return tmp_path


def mark(place: Path, name: str) -> None:
    notes.save(
        place,
        {
            "signal_id": name,
            "seen_in_time": True,
            "would_take": True,
            "marked_at": iso(NOON + timedelta(minutes=5)),
            "state": "ENTERED",
        },
    )


SOON, HALF = NOON + timedelta(minutes=2), NOON + timedelta(minutes=32)


# ---- the three messages ------------------------------------------------------------------


def test_new_then_entered_then_ended_each_once(place: Path) -> None:
    phone = Phone()
    old = row("ENTERED", NOON - timedelta(days=9), coin="XRPUSDT")
    over = end_of(old, NOON - timedelta(days=8), "12.34")
    first = row("WAITING_FOR_ENTRY")
    (new,) = phone.at(SOON, check(first, to=NOON, held=[old], ended=over))
    assert new.splitlines()[:3] == [
        texts.PAPER_PREFIX,
        "NEW: BUY ADAUSDT, T3 strong trend, 4h",
        "List: Paper record. Closed 01 Mar 13:30, found 13:32",
    ]
    assert "Planned entry 13:45. The record has not taken it yet" in new
    assert "Entry about 0.8072. Stop about 0.7528, 6.7% away" in new
    assert "Signal points 2 of 3" in new and "Event risk: CPI at 01 Mar 19:00" in new
    assert "1 finished trades so far. The record is judged only after 24 months" in new
    assert "12.34" not in new and "no level" not in new  # never a result or a sum
    taken = row("ENTERED")
    held = check(taken, to=HALF, held=[old], ended=over)
    (entered,) = phone.at(HALF, held)
    assert "ENTERED: BUY ADAUSDT" in entered and "LATE" not in entered
    assert "Entry 0.8072. Stop 0.7528" in entered and "about 0.8072" not in entered
    assert "12.34" not in entered
    assert phone.at(HALF + timedelta(minutes=1), dict(held)) == []
    phone.start()  # a restart sends nothing again
    assert phone.at(HALF + timedelta(minutes=2), dict(held)) == []
    out = NOON + timedelta(hours=3)
    done = check(row("ENDED"), to=out, ended=end_of(taken, out - timedelta(minutes=15)))
    (ended,) = phone.at(out + timedelta(minutes=2), done)
    assert "Result -5.21 USDT after 1.5 times the costs" in ended
    assert "the stop was hit" in ended and "LATE" not in ended
    key = f"paper:{first['signal_id']}:NEW"
    assert phone.table.rows[key, "CLAIMED"][2] == f"found {iso(SOON)}"
    assert (key, "SENT") in phone.table.rows


def test_not_taken_says_why_and_a_night_signal_comes_once(place: Path) -> None:
    phone = Phone()
    phone.at(SOON, check(row("WAITING_FOR_ENTRY"), to=NOON))
    why = "over 100% of the book in open positions"
    (said,) = phone.at(HALF, check(row("NOT_TAKEN", reason=why), to=HALF))
    assert "NOT TAKEN" in said and "over 100% of the account" in said
    assert "Signal points" not in said  # the first message had them
    night = datetime(2027, 3, 1, 20, 0, tzinfo=UTC)  # 01:30 Colombo
    one = row("NOT_TAKEN", night, reason="the signal is outside his hours")
    (said,) = phone.at(night + timedelta(minutes=2), check(one, to=night))
    assert phone.night.steps and "came outside 08:30 to 22:30" in said
    assert "price at the close 0.8071" in said and "Signal points 2 of 3" in said
    assert "LATE" not in said


def test_only_signals_after_the_switch_on(place: Path) -> None:
    phone = Phone(clock=Clock(NOON + timedelta(minutes=1)))
    assert phone.at(HALF, check(row("ENTERED"), to=HALF)) == []


# ---- hidden results ------------------------------------------------------------------------


@pytest.mark.parametrize("broken", [False, True])
def test_figures_after_your_note_in_every_message(place: Path, broken: bool) -> None:
    phone = Phone()
    held = row("ENTERED", NOON - timedelta(hours=4), key="t1-4h")
    if broken:  # a note is there, but the file does not read back
        mark(place, held["signal_id"])
        (place / notes.MARKS).write_bytes(b"torn")
    why = texts.NOTES_UNREADABLE if broken else texts.AFTER_NOTE
    now = NOON + timedelta(hours=3)
    said = []
    said += phone.at(SOON, check(row("WAITING_FOR_ENTRY"), to=NOON, held=[held]))
    said += phone.at(HALF, check(row("ENTERED"), to=HALF, held=[held]))
    gone = end_of(row("ENTERED"), now)
    said += phone.at(now, check(row("ENDED"), to=now, held=[held], ended=gone))
    other = row("NOT_TAKEN", now, key="r2-1h", reason="a trade was open")
    said += phone.at(
        now + timedelta(minutes=31), check(other, to=now, held=[held], ended=gone)
    )
    assert [one.splitlines()[1].split(":")[0] for one in said] == [
        "NEW",
        "ENTERED",
        "ENDED",
        "NOT TAKEN",
    ]
    for one in said:
        assert not [word for word in (*SECRETS, "-5.21", "0.15", "3.0%") if word in one]
        assert why in one or texts.HIDDEN_RESULT in one
        assert "Signal points" not in one


def test_with_the_note_saved_the_figures_come(place: Path) -> None:
    phone = Phone()
    held = row("ENTERED", NOON - timedelta(hours=4), key="t1-4h")
    mark(place, held["signal_id"])
    (new,) = phone.at(SOON, check(row("WAITING_FOR_ENTRY"), to=NOON, held=[held]))
    assert "0.8072" in new
    assert "paper BUY ADAUSDT, T1 new trend, 4h" in new  # the other open signal
    # A signal of the same close shows nothing of a trade that starts with it.
    both = [row("ENTERED"), row("ENTERED", key="t1-4h", side="short")]
    said = phone.at(HALF, check(*both, to=HALF))
    assert len(said) == 2 and all("0.8072" in one for one in said)


# ---- late, failed, unknown -----------------------------------------------------------------


def test_a_signal_found_late_is_never_new_and_stays_late(place: Path) -> None:
    phone = Phone()
    late = NOON + timedelta(minutes=20)  # the entry candle is still open
    assert phone.at(late, check(row("WAITING_FOR_ENTRY"), to=late)) == []
    (said,) = phone.at(HALF, check(row("ENTERED"), to=HALF))
    assert "LATE: found 01 Mar 14:02, 32 min after the close" in said
    assert "NEW" not in said and "Signal points 2 of 3" in said


def test_a_first_message_that_failed_or_came_after_the_entry_is_said(place) -> None:
    phone = Phone(transport=FakeTransport([SendFailed("HTTP_500")] * 3))
    assert phone.at(SOON, check(row("WAITING_FOR_ENTRY"), to=NOON)) == []
    (said,) = phone.at(HALF, check(row("ENTERED"), to=HALF))
    assert "LATE: the first message could not be sent" in said
    slow = Phone(transport=FakeTransport([SendFailed("HTTP_500")]))
    almost = NOON + timedelta(minutes=14, seconds=55)
    (said,) = slow.at(almost, check(row("WAITING_FOR_ENTRY"), to=NOON))
    assert "LATE, sent after the planned entry: BUY" in said and "NEW" not in said
    (said,) = slow.at(HALF, check(row("ENTERED"), to=HALF))
    assert "reached Telegram only at 13:45, after the planned entry" in said


def test_after_a_crash_it_comes_once_more_and_not_as_new(place: Path) -> None:
    phone = Phone()
    key = f"paper:{row('ENTERED')['signal_id']}:NEW"
    text = texts.message("NEW: BUY ADAUSDT")
    asyncio.run(phone.table.claim(key, "CLAIMED", text, SOON))
    phone.clock.now = NOON + timedelta(minutes=40)
    phone.start()
    (said,) = phone.transport.sent
    assert "(possible repeat)" in said and "LATE, not new any more: BUY" in said
    (said,) = phone.at(HALF + timedelta(minutes=30), check(row("ENTERED"), to=HALF))
    assert "reached Telegram only at 14:10" in said
    phone.start()
    assert len(phone.transport.sent) == 2


def test_many_late_signals_that_were_not_taken_come_together(place: Path) -> None:
    phone = Phone()
    coins = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    some = [row("NOT_TAKEN", coin=c, reason="a trade was open") for c in coins]
    now = NOON + timedelta(hours=5)
    (said,) = phone.at(now, check(*some, to=now))
    assert "3 signals the paper record did not take. None of them is new" in said
    assert phone.at(now, check(*some, to=now)) == []


def test_an_end_that_the_daily_record_changes_is_corrected_once(place: Path) -> None:
    phone = Phone()
    out, one = NOON + timedelta(hours=2), row("ENDED")
    phone.at(out, check(one, to=out, ended=end_of(one, out)))
    later_on = NOON + timedelta(days=1)
    same = {"to": later_on, "since": later_on - timedelta(hours=8), "held": [one]}
    changed = end_of(one, out, "-5.30")
    early = check(to=later_on, held=[one], ended=changed)
    assert phone.at(later_on, early) == []  # the record does not cover that day yet
    assert phone.at(later_on, check(**same, ended=end_of(one, out))) == []
    (said,) = phone.at(later_on, check(**same, ended=changed))
    assert "CORRECTION" in said and "Result -5.30 USDT" in said
    assert phone.at(later_on, check(**same, ended=changed)) == []


def test_an_error_stops_nothing_and_is_tried_again(place: Path) -> None:
    phone = Phone()
    good, phone.table.times = phone.table.times, None
    with pytest.raises(AssertionError):
        phone.at(SOON, check(row("WAITING_FOR_ENTRY"), to=NOON))
    assert phone.service.problems == {"paper": "TypeError"}
    phone.table.times = good
    phone.clock.now += timedelta(minutes=2)
    asyncio.run(phone.service.step())
    assert len(phone.transport.sent) == 1 and not phone.service.problems


# ---- the settings ----------------------------------------------------------------------------


def test_empty_settings_change_nothing_and_bad_ones_turn_their_part_off() -> None:
    assert papers.choices({}) == papers.Choices()
    found = papers.choices(
        {
            papers.LISTS_ENV: "paper, gold,order-flow",
            papers.NOT_TAKEN_ENV: "sometimes",
            papers.QUIET_ENV: "17:30",
            papers.EVENING_ENV: "25:00",
        }
    )
    assert found.lists == ("paper", "gold") and found.not_taken == "off"
    assert found.quiet is None and found.evening is None and len(found.problems) == 4
    quiet = papers.choices({papers.QUIET_ENV: "17:30-00:30"})
    hours = {
        h: quiet.is_quiet(datetime(2027, 3, 1, h, 0, tzinfo=UTC)) for h in range(24)
    }
    assert [h for h, on in hours.items() if on] == [0, 18, 19, 20, 21, 22, 23]
    text = (ROOT / "compose.yaml").read_text("utf-8")
    for name, value in {
        papers.LISTS_ENV: "",
        papers.NOT_TAKEN_ENV: "each",
        papers.QUIET_ENV: "",
        papers.EVENING_ENV: "",
    }.items():
        assert text.count(f"      {name}: ${{{name}:-{value}}}\n") == 1


def test_quiet_hours_send_without_a_sound(monkeypatch: pytest.MonkeyPatch) -> None:
    bodies = []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *_: Any) -> None: ...

        def read(self, _: int) -> bytes:
            return b'{"ok": true}'

    def opened(request, timeout):
        bodies.append(json.loads(request.data))
        return Answer()

    monkeypatch.setattr("urllib.request.urlopen", opened)
    clock = Clock(NOON)
    quiet = papers.choices({papers.QUIET_ENV: "07:00-09:00"}).is_quiet
    built = Notifier(
        CONFIG, TelegramTransport(CONFIG), Table(), None, quiet=quiet, clock=clock
    )
    new = texts.message("NEW: BUY ADAUSDT, T3 strong trend, 4h")
    asyncio.run(built._deliver(f"paper:{row('X')['signal_id']}:NEW", new))
    clock.now = NOON + timedelta(hours=1)
    asyncio.run(built._deliver(f"paper:{row('X', key='t1-4h')['signal_id']}:NEW", new))
    assert bodies[0]["disable_notification"] is True
    assert "disable_notification" not in bodies[1]  # a red message, and only that
    asyncio.run(built._deliver("b", "two"))
    assert bodies[2]["disable_notification"] is True


def test_signals_not_taken_wait_for_the_evening_message(place: Path) -> None:
    env = {
        papers.LISTS_ENV: "paper",
        papers.NOT_TAKEN_ENV: "evening",
        papers.EVENING_ENV: "17:00",
    }
    phone = Phone(env)
    one = row("NOT_TAKEN", reason="under the exchange's minimum")
    assert phone.at(HALF, check(one, to=HALF)) == []
    evening = datetime(2027, 3, 1, 17, 1, tzinfo=UTC)
    (said,) = phone.at(evening, check(one, to=evening))
    assert "Evening summary 01 Mar 22:30" in said and "did not take: 1" in said
    assert "BUY ADAUSDT, T3 strong trend, 4h: too small" in said and "0.80" not in said
    phone.start()
    assert phone.at(evening + timedelta(minutes=30), check(one, to=evening)) == []


def test_each_switch_on_and_off_is_written_and_the_first_one_divides(place) -> None:
    phone, on = Phone(), NOON - timedelta(hours=1)
    phone.start()  # nothing changed, nothing written
    phone.env = {}
    phone.clock.now = NOON
    phone.start()
    phone.env = {papers.LISTS_ENV: "paper"}
    phone.clock.now = NOON + timedelta(hours=1)
    phone.start()
    states = [key.split(":")[1:3] for key, _ in asyncio.run(phone.table.marks())]
    assert states == [["paper", "on"], ["paper", "off"], ["paper", "on"]]
    assert asyncio.run(papers.first_switch_on(phone.table)) == on
    # A signal from the time it was off is not sent.
    assert phone.at(NOON + timedelta(hours=2), check(row("ENTERED"), to=NOON)) == []
    assert phone.transport.sent == []


def test_the_notes_before_and_after_the_switch_on_stand_apart() -> None:
    def trade(at: datetime, result: str) -> dict[str, Any]:
        return {"signal_id": row("ENDED", at)["signal_id"], notes.RESULT: result} | {
            "mark": None
        }

    some = [trade(NOON - timedelta(days=1), "1.00"), trade(NOON, "-2.00")]
    found = notes.apart(some, {"status": "ON_SINCE", "since": iso(NOON)})
    assert found["before"]["all"] == {"count": 1, notes.RESULT: "1.00"}
    assert found["after"]["no_mark"] == {"count": 1, notes.RESULT: "-2.00"}
    assert notes.apart(some, notes.NEVER_ON)["before"] is None


# ---- VT-EMA and gold ---------------------------------------------------------------------------

MIDNIGHT = datetime(2027, 3, 2, tzinfo=UTC)
DAILY = {
    "ema20": "100",
    "ema50": "101",
    "last_close": "99.5",
    "part_of_account_percent": "43.21",
    "costs": {"round_trip_percent": "0.12"},
    "event_risk": PAGE["event_risk"] | {"event": None},
    "price": "2650.1",
}


def daily(phone: Phone, **files: Any) -> None:
    phone.service.root = phone.service.refreshed = Path("/not/used")


@pytest.mark.parametrize("stale", [False, True])
def test_vt_ema_first_look_hides_and_the_record_confirms_or_corrects(
    place: Path, monkeypatch: pytest.MonkeyPatch, stale: bool
) -> None:
    phone = Phone({papers.LISTS_ENV: "vt-ema"})
    daily(phone)
    found = [
        looks.Look("BTCUSDT", "short", MIDNIGHT, DAILY),
        looks.Look("ETHUSDT", "long", MIDNIGHT, DAILY),
    ]
    monkeypatch.setattr(looks, "vt_looks", lambda *_: found)
    monkeypatch.setattr(papers.vt_api, "_root", lambda: Path("/not/used"))
    monkeypatch.setattr(
        papers.vt_api, "_files_key", lambda _: answer["computed_through"]
    )
    answer: dict[str, Any] = {"computed_through": None, "coins": [], "status": "X"}
    monkeypatch.setattr(papers.vt_api, "record_answer", lambda _: answer)
    btc = row("ENTERED", MIDNIGHT - timedelta(days=1), coin="BTCUSDT")
    now = MIDNIGHT + timedelta(minutes=2)
    one, two = phone.at(now, check(to=MIDNIGHT, held=[btc]))
    assert "NEW: SELL BTCUSDT, VT-EMA" in one and texts.AFTER_NOTE in one
    assert "99.5" not in one and "EMA20" not in one and "43.21" not in one
    assert "NEW: BUY ETHUSDT" in two and "about 99.5" in two and "not scored" in two
    # The next day the record has the ETH position, but no change in BTC.
    eth = {"position": "long", "entry_date": iso(MIDNIGHT), "entry_price": "99.6"}
    coins = [
        {
            "symbol": "BTCUSDT",
            "at_last_daily_close": {
                "position": "long",
                "entry_date": "2026-12-05T00:00:00Z",
            },
            "page": {"finished_positions": []},
        },
        {
            "symbol": "ETHUSDT",
            "at_last_daily_close": eth,
            "page": {"finished_positions": []},
        },
    ]
    answer |= {
        "computed_through": iso(MIDNIGHT + timedelta(days=1)),
        "coins": coins,
        "status": "RECORDING",
    }
    later_on = MIDNIGHT + timedelta(days=1, hours=2)
    monkeypatch.setattr(looks, "vt_looks", lambda *_: [])
    if stale:  # the paper check has not worked since yesterday
        phone.clock.now = later_on
        asyncio.run(phone.service.step())
        assert "waits for the paper record" in phone.service.problems["vt-ema-record"]
        phone.clock.now = later_on + timedelta(hours=2)
        sent = len(phone.transport.sent)
        asyncio.run(phone.service.step())
        said = phone.transport.sent[sent:]
        assert texts.NOT_KNOWN in said[0] and "99.6" not in said[0]
        return
    said = phone.at(later_on, check(to=later_on))
    assert ["ENTERED: BUY ETHUSDT" in one for one in said] == [True, False]
    assert "Entry 99.6" in said[0] and "CORRECTION: SELL BTCUSDT" in said[1]
    assert phone.at(later_on + timedelta(minutes=30), check(to=later_on)) == []


@pytest.mark.parametrize("failed", [False, True])
def test_gold_is_told_once_first_look_or_daily_check(
    place: Path, monkeypatch: pytest.MonkeyPatch, failed: bool
) -> None:
    before = signal("NO_TRADE", symbol="XAUUSDT", candle_close_time=NOON)
    stored = [before]

    class Signals:
        async def recent_matching(self, *_):
            return stored

        async def created_since(self, *_):
            return stored

    phone = Phone({papers.LISTS_ENV: "gold"}, signals=Signals())
    daily(phone)
    look = looks.Look("XAUUSDT", "BUY", MIDNIGHT, DAILY)
    monkeypatch.setattr(looks, "gold_looks", lambda *_: [look])
    if failed:
        phone.transport.failures = [SendFailed("HTTP_500")] * 3
    phone.clock.now = MIDNIGHT + timedelta(minutes=2)
    asyncio.run(phone.service.step())
    assert len(phone.transport.sent) == (0 if failed else 1)
    stored.insert(0, signal("BUY", symbol="XAUUSDT", candle_close_time=MIDNIGHT))
    asyncio.run(phone.notifier.process([], []))
    assert len(phone.transport.sent) == 1  # never twice, and never lost
    assert ("First look" in phone.transport.sent[0]) is not failed
    stored[0] = signal("NO_TRADE", symbol="XAUUSDT", candle_close_time=MIDNIGHT)
    phone.clock.now = MIDNIGHT + timedelta(hours=2, minutes=30)  # the same morning
    asyncio.run(phone.service.step())
    assert "CORRECTION: BUY XAUUSDT" in phone.transport.sent[-1]


# ---- with the record's own check ---------------------------------------------------------------


def test_the_messages_of_two_days_agree_with_the_record(rows, later, place) -> None:
    """The real check at every half hour that matters: each signal the record hears
    gets its messages once, by the record's own code, and nothing raises."""
    start = rec._parse(rec._iso_ms(closes_with_a_signal(later)[0]))
    first = start - start % DAY_MS + 2 * DAY_MS
    heard = [o for o in later.group.outcomes if first <= o.now < first + 2 * DAY_MS]
    cuts = sorted({o.now for o in heard} | {o.now + 2 * QUARTER for o in heard})
    phone = Phone(clock=Clock(moment(first - DAY_MS)))
    for cut in cuts:
        phone.at(moment(cut, 90), checked(rows, cut))
    keys = {member.name: key for key, member in later.members.items()}
    done = {k for k, e in phone.table.rows if e == "SENT"}
    taken = night = 0
    trades = {(t.member, t.now, t.coin, t.side) for t in later.group.trades}
    for o in heard:
        name = desk.signal_id(keys[o.member], o.enter.coin, o.enter.side, o.now)
        inside = desk.FIRST_CHECK <= o.now % DAY_MS <= desk.LAST_SIGNAL
        assert (f"paper:{name}:NEW" in done) == inside
        got = {
            s for s in ("ENTERED", "ENDED", "NOT_TAKEN") if f"paper:{name}:{s}" in done
        }
        if (o.member, o.now, o.enter.coin, o.enter.side) in trades:
            assert got & {"ENTERED", "ENDED"} and "NOT_TAKEN" not in got
            taken += 1
        else:
            assert got == {"NOT_TAKEN"}
            night += not inside
    assert taken and night
    assert all(len(one) < 2500 for one in phone.transport.sent)


# ---- the real table ------------------------------------------------------------------------------


def test_the_real_table_keeps_the_marks_and_the_times(fresh_database: str) -> None:
    async def run() -> None:
        engine = create_async_engine(fresh_database, poolclass=NullPool)
        store = DispatchStore(async_sessionmaker(engine, expire_on_commit=False))
        assert await papers.keep_marks(store, ["paper"], NOON) == {"paper": NOON}
        after = NOON + timedelta(hours=1)
        assert await papers.keep_marks(store, ["paper"], after) == {"paper": NOON}
        assert await papers.keep_marks(store, [], after) == {}
        assert await papers.first_switch_on(store) == NOON
        assert len(await store.marks()) == 2
        assert await store.claim("paper:x:NEW", "CLAIMED", "t", NOON, detail="found x")
        assert not await store.claim("paper:x:NEW", "CLAIMED", "t", after)
        await store.record("paper:x:NEW", "SENT", after)
        assert await store.times(["paper:x:NEW"]) == {
            "paper:x:NEW": {"CLAIMED": NOON, "SENT": after}
        }
        await engine.dispose()

    asyncio.run(run())


def test_the_status_says_what_is_on() -> None:
    phone = Phone({papers.LISTS_ENV: "paper,nonsense"})
    phone.notifier.papers = phone.service
    said = phone.notifier.status()["paper_lists"]
    assert said["lists"]["paper"]["enabled"] and not said["lists"]["gold"]["enabled"]
    assert said["settings_not_read"] == ["SIGNAL_LIST_UNKNOWN"]
    assert SimpleNamespace(**said).problems == {}


# ---- the first look itself, by the records' own rules --------------------------------------------


def daily_files(monkeypatch, rows_of: dict[str, list[list[str]]], stored_to: int):
    """SYNTHETIC 1d candles: the record's folder ends early, the newer copy does not."""

    def load(folder: Path, symbol: str, *_: Any) -> SimpleNamespace:
        every = rows_of[symbol]
        copy = folder == Path("copy")
        return SimpleNamespace(rows=every[-40:] if copy else every[:stored_to])

    monkeypatch.setattr(looks.futures_api, "load_dataset", load)
    monkeypatch.setattr(looks.futures_api, "folder_for", lambda *_: Path("copy"))


def test_the_vt_look_turns_on_the_day_the_record_turns(monkeypatch) -> None:
    end = vt_made.START + 40 * vt_made.DAY
    flip = vt_made.START + 5 * vt_made.DAY
    data = vt_made.coins(end, [(flip, "0.0003"), (10**15, "-0.0006")])
    turn = next(
        n
        for n in range(1, 40)
        if vt_made.answer(data, n)["coins"][0]["direction_now"]["direction"] == "short"
    )
    close = datetime.fromtimestamp((vt_made.START + turn * vt_made.DAY) / 1000, UTC)
    made = {
        coin: [
            [str(t), *[str(c)] * 4, "1"] for t, c in sorted(one.daily_closes.items())
        ]
        for coin, one in data.items()
    }
    days = {
        coin: [r for r in some if int(r[0]) < close.timestamp() * 1000]
        for coin, some in made.items()
    }
    daily_files(monkeypatch, days, -1)
    root, since = Path("root"), close - timedelta(days=30)
    soon = close + timedelta(minutes=2)
    found = looks.vt_looks(root, root, soon, since)
    btc = next(one for one in found if one.coin == "BTCUSDT")
    assert (btc.side, btc.close) == ("short", close)
    assert btc.page["ema20"] and btc.page["part_of_account_percent"]
    assert looks.vt_looks(root, root, soon, soon) == []  # before the switch-on
    # A day later the same turn is found again, and no other one.
    daily_files(monkeypatch, made, -1)
    again = looks.vt_looks(root, root, soon + timedelta(days=1), since)
    assert [(o.side, o.close) for o in again if o.coin == "BTCUSDT"] == [
        ("short", close)
    ]
    with pytest.raises(looks.NotChecked, match="not in yet"):
        daily_files(monkeypatch, days, -1)
        looks.vt_looks(root, root, soon + timedelta(days=1), since)


def test_the_gold_look_is_the_signal_engines_own(monkeypatch) -> None:
    made, price = [], 4000
    start = datetime(2026, 6, 1, tzinfo=UTC)
    for i in range(140):
        price += -10 if i < 80 else 30
        at = int((start + timedelta(days=i)).timestamp() * 1000)
        made.append([str(at), *[str(price)] * 4, "1"])
    candles = looks.gold.candles_from(SimpleNamespace(rows=made))
    buys = looks.gold.STRATEGY.signals(candles).enter_long
    close = candles[next(i for i, b in enumerate(buys) if b)].open_time + looks.DAY
    days = [r for r in made if int(r[0]) < close.timestamp() * 1000]
    daily_files(monkeypatch, {"XAUUSDT": days}, -1)
    soon = close + timedelta(minutes=2)
    args = (Path("root"), Path("root"), soon)
    (one,) = looks.gold_looks(*args, close - timedelta(days=20), "FORWARD_TESTING")
    assert (one.side, one.close) == ("BUY", close)
    text = texts.gold_new_text(
        one.side, close, one.page["price"], one.page, found=soon, late=False
    )
    assert "NEW: BUY, XAUUSDT" in text and "not scored" in text


def test_the_api_starts_the_service_only_when_a_list_is_named(
    fresh_database, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name, value in {
        "DATABASE_URL": fresh_database,
        "TRADING_PLATFORM_SIGNAL_SCHEDULER": "enabled",
        "TELEGRAM_NOTIFICATIONS": "enabled",
        "TELEGRAM_BOT_TOKEN": CONFIG.token,
        "TELEGRAM_CHAT_ID": CONFIG.chat_id,
        looks.futures_api.ROOT_ENV: str(tmp_path / "root"),
        looks.futures_api.REFRESH_ROOT_ENV: str(tmp_path / "copies"),
    }.items():
        monkeypatch.setenv(name, value)
    (tmp_path / "root").mkdir()
    settings = AppSettings(
        environment=DeploymentEnvironment.DEV, mode=OperatingMode.RESEARCH
    )
    plain = create_app(settings).state
    assert plain.paper_messages is None and plain.notifier.quiet is None
    assert plain.notifier.status()["paper_lists"] is None
    monkeypatch.setenv(papers.LISTS_ENV, "paper,vt-ema")
    state = create_app(settings).state
    service = state.paper_messages
    assert service.page is state.hand_signal_checker is not None
    assert service.night is not service.page and service.night.marks is None
    assert service.night.timetable is desk.wanted_all_hours
    assert state.list_marks.lists == ("paper", "vt-ema")
    monkeypatch.setenv("TELEGRAM_NOTIFICATIONS", "disabled")
    off = create_app(settings).state
    assert off.paper_messages is None and off.list_marks.lists == ()

    async def since() -> list[dict[str, Any]]:
        before = await phone_since(off)
        await papers.keep_marks(off.dispatch_store, ["paper"], NOON)
        return [before, await phone_since(off)]

    on = {"status": "ON_SINCE", "since": iso(NOON)}
    assert asyncio.run(since()) == [notes.NEVER_ON, on]


def test_one_signal_without_a_page_costs_only_its_own_message(place: Path) -> None:
    phone = Phone()
    bad = check(row("ENTERED"), row("ENTERED", coin="ETHUSDT"), to=HALF)
    name = row("ENTERED")["signal_id"]
    del bad["pages"][name]
    phone.clock.now = HALF
    phone.page.last, phone.page.checked = bad, desk.wanted_all_hours(HALF)
    phone.page.checked_at = HALF
    asyncio.run(phone.service.step())
    (said,) = phone.transport.sent
    assert "ETHUSDT" in said
    assert phone.service.problems == {f"signal {name}": "KeyError"}
    later_on = HALF + timedelta(minutes=30)
    (said,) = phone.at(later_on, check(row("ENTERED"), to=later_on))
    assert "ADAUSDT" in said


@pytest.mark.parametrize("state", ["ENTERED", "NOT_TAKEN"])
def test_an_answer_found_hours_later_says_so(place: Path, state: str) -> None:
    phone = Phone()
    phone.at(SOON, check(row("WAITING_FOR_ENTRY"), to=NOON))
    late = NOON + timedelta(hours=6)
    one = row(state, reason="a trade was open" if state == "NOT_TAKEN" else None)
    (said,) = phone.at(late, check(one, to=late))
    assert "LATE: found 01 Mar 19:30, 5 h 45 min after the planned entry" in said


def test_the_page_does_not_wait_for_a_table_that_does_not_answer(monkeypatch) -> None:
    class Stuck:
        async def marks(self) -> None:
            await asyncio.sleep(60)

    monkeypatch.setattr(desk_api, "PHONE_LIMIT_SECONDS", 0.05)
    said = asyncio.run(phone_since(SimpleNamespace(dispatch_store=Stuck())))
    assert said == {"status": "NOT_KNOWN", "since": None}


# ---- what the note card of the desk shows, in the message (telegram-answers-v1) ----------


@pytest.mark.parametrize(
    ("key", "side", "coin", "close", "values", "said"),
    [
        (
            "r2-1h",
            "long",
            "BNBUSDT",
            "530.98",
            {"day_average": "538.32214", "distance_in_atr": "-2.0912"},
            "Why: the 1-hour candle closed at 530.98. That is 2.1 hourly moves below "
            "the average price of the day, 538.32. The rule buys when it is more than "
            "2. It expects the price to come back up.",
        ),
        (
            "t1-4h",
            "short",
            "ETHUSDT",
            "2290",
            {"ema20": "2297.58812", "ema50": "2297.8841"},
            "Why: the fast average price (EMA20, 2297.59) crossed below the slow one "
            "(EMA50, 2297.88) at this 4-hour candle. The rule expects a fall.",
        ),
        (
            "t3-4h",
            "long",
            "ADAUSDT",
            "0.8071",
            {
                "adx_before": "23.1",
                "adx": "26.4",
                "plus_di": "28.2",
                "minus_di": "14.1",
            },
            "Why: the trend strength (ADX) rose from 23.10 to 26.40. The rule needs a "
            "rise above 25. The up side leads, 28 against 14. The rule expects a rise.",
        ),
    ],
)
def test_the_message_says_why_and_the_rules_old_result(
    key, side, coin, close, values, said
) -> None:
    page = PAGE | {"signal_close": close, "values": values}
    one = row("WAITING_FOR_ENTRY", key=key, side=side, coin=coin)
    more = {"found": SOON, "others": [], "count": 0}
    text = texts.new_text(one, page, hide=None, note=False, **more)
    assert said in text and "They are not a win chance" in text
    old = SENTENCES[key[:2].upper()]
    assert old in text and "Not proven." in old
    taken = row("ENTERED", key=key, side=side, coin=coin)
    entered = texts.entered_text(taken, page, first=None, hide=None, note=False, **more)
    assert said in entered and old in entered and "Signal points 2 of 3" in entered
    noted = texts.entered_text(taken, page, first=None, hide=None, note=True, **more)
    assert "Why:" not in noted and old not in noted
    hidden = texts.new_text(one, page, hide=texts.AFTER_NOTE, note=False, **more)
    assert "Why:" not in hidden and old in hidden
    assert not any(value in hidden for value in (close, *values.values()))
    assert "figures are not known" in texts.new_text(
        one, PAGE, hide=None, note=False, **more
    )


def test_prices_in_a_message_have_the_coins_decimals() -> None:
    assert texts.price("BNBUSDT", "437.75392649") == "437.75"
    assert texts.price("DOGEUSDT", "0.123456") == "0.12346"
    assert texts.price("ADAUSDT", "0.8") == "0.8"
    assert texts.price("OTHER", "1.23456789") == "1.23456789"
