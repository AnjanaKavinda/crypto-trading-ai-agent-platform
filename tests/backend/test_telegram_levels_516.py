"""How the Telegram messages look and sound (#516, the three levels).

ALL DATA SYNTHETIC: signals, prices, results, clock and token are invented, and a made-up
transport stands in for Telegram. No network is used.
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import urllib.error
from datetime import UTC, datetime, timedelta
from html import unescape
from pathlib import Path
from typing import Any

import pytest
import test_practice_telegram_516 as practice
from test_paper_messages_516 import (
    FIGURES,
    HALF,
    NOON,
    PAGE,
    SECRETS,
    SOON,
    Phone,
    Table,
    check,
    end_of,
    iso,
    mark,
    place,
    row,
)
from test_signal_scheduler import Clock
from test_telegram_notifications_690 import CONFIG, FakeTransport
from trading_platform_api import hand_signal_check, notifications, telegram_levels
from trading_platform_api import paper_messages as papers
from trading_platform_api import paper_texts as texts
from trading_platform_api.notifications import (
    PREFIX,
    Notifier,
    SendFailed,
    TelegramTransport,
)
from trading_platform_api.practice_alerts import PRACTICE_PREFIX, S4_PREFIX
from trading_platform_api.telegram_levels import LIMIT, dress, length

__all__ = ["place"]
EVENING = {papers.LISTS_ENV: "paper", papers.EVENING_ENV: "17:00"}
AT_2230 = datetime(2027, 3, 1, 17, 1, tzinfo=UTC)
NAME = row("X", coin="BNBUSDT")["signal_id"]
SOUND = True


def firsts(phone: Phone) -> list[tuple[str, bool]]:
    return [(text.split("\n")[0], sound) for text, sound in phone.transport.looks]


def waiting(**kw: Any) -> dict[str, Any]:
    return row("WAITING_FOR_ENTRY", coin="BNBUSDT", **kw)


# ---- every kind ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "text", "first"),
    [
        (
            "vt-ema:BTCUSDT:SELL:2027-03-02T00:00:00Z:NEW",
            texts.message("NEW: SELL BTCUSDT, VT-EMA daily trend", "List: x"),
            "🟡 VT-EMA · BTC ⬇️ SELL · new",
        ),
        (
            "vt-ema:BTCUSDT:SELL:2027-01-03T00:00:00Z:ENTERED",
            texts.message("ENTERED: SELL BTCUSDT, VT-EMA daily trend", "List: x"),
            "🟡 VT-EMA · BTC ⬇️ SELL · entered 3 Jan",
        ),
        (
            "vt-ema:BTCUSDT:SELL:2027-01-03T00:00:00Z:ENDED",
            texts.message("ENDED: SELL BTCUSDT, VT-EMA daily trend", "Result 1 USDT"),
            "🟡 VT-EMA · BTC ⬇️ SELL · 🏁 ended",
        ),
        (
            "vt-ema:BTCUSDT:SELL:2027-01-03T00:00:00Z:CORRECTION",
            texts.message("CORRECTION: SELL BTCUSDT", "x"),
            "🟡 VT-EMA · BTC ⬇️ SELL · correction",
        ),
        (
            "gold:XAUUSDT:BUY:2027-03-02T00:00:00Z:NEW",
            f"{PREFIX}\nNEW: BUY XAUUSDT, S4 gold daily trend\nx",
            "🟡 GOLD ⬆️ BUY · new",
        ),
        (
            "gold:XAUUSDT:SELL:2027-03-02T00:00:00Z:NEW",
            f"{PREFIX}\nNEW: SELL XAUUSDT, S4 gold daily trend\nx",
            "🟡 GOLD ⬆️ BUY · 🏁 ends, first look",
        ),
        (
            "gold:XAUUSDT:BUY:2027-03-02T00:00:00Z:CORRECTION",
            f"{PREFIX}\nCORRECTION: BUY XAUUSDT\nx",
            "🟡 GOLD · correction",
        ),
        (
            "practice:s4:CLOSED",
            f"{S4_PREFIX}\nCLOSED: LONG XAUUSDT 1d · S4 EMA cross (gold)\nx",
            "🟡 GOLD ⬆️ BUY · 🏁 ended",
        ),
        (
            "practice:a:ACTIVE",
            f"{PRACTICE_PREFIX}\nNEW: LONG ETHUSDT 1h · S1 Failed selling · ★★★☆☆ · v1\nx",
            "🟡 PRACTICE · ETH ⬆️ BUY · new ★★★☆☆",
        ),
        (
            "practice-group:a",
            f"{PRACTICE_PREFIX}\nNEW GROUP: 4 LONG 1h signals · S1 x\n• one\n• two",
            "🟡 PRACTICE · 4 coins ⬆️ BUY · new group",
        ),
        (
            "signal:a",
            f"{PREFIX}\nSignal: BUY · BTCUSDT Spot · 4h\nStrategy: Made Up v1\nx",
            "🟡 SIGNAL · BTC ⬆️ BUY · new",
        ),
        (
            "signal:b",
            f"{PREFIX}\nSignal: EXIT · BTCUSDT Spot · 4h\nStrategy: Made Up v1\nx",
            "🟡 SIGNAL · BTC · EXIT",
        ),
        (
            "alert:SCHEDULER_GAP:t:open",
            f"{PREFIX}\nALERT: scheduler gap. 1 close(s) missed",
            "🟡 SYSTEM · a close was missed",
        ),
        (
            "alert:ENGINE_FAILED:t:open",
            f"{PREFIX}\nALERT: engine run failed. x",
            "🟡 SYSTEM · the engine run failed",
        ),
        (
            "alert:GOLD_STALE:t:open",
            f"{PREFIX}\nALERT: gold x",
            "🟡 SYSTEM · gold was not checked",
        ),
        (
            "alert:DATA_STALE:t:open",
            f"{PREFIX}\nALERT: data stale or unavailable. At close "
            "2027-01-02T03:30:00Z, 2 x",
            "🟡 SYSTEM · prices are old since 09:00",
        ),
    ],
)
def test_the_first_line_of_every_other_kind(key: str, text: str, first: str) -> None:
    made = dress(key, text)
    assert made is not None and made.level == "🟡"
    lines = made.plain.split("\n")
    assert lines[:2] == [first, text.split("\n")[0]] and len(first) <= 46
    for line in text.split("\n")[2:]:
        assert line in made.plain  # no sentence is lost


def test_red_has_a_sound_and_nothing_else(place: Path) -> None:
    phone = Phone()
    phone.at(SOON, check(waiting(), to=NOON))
    phone.at(HALF, check(row("ENTERED", coin="BNBUSDT"), to=HALF))
    out = NOON + timedelta(hours=3)
    ended = end_of(row("ENDED", coin="BNBUSDT"), out)
    phone.at(out, check(row("ENDED", coin="BNBUSDT"), to=out, ended=ended))
    assert firsts(phone) == [
        ("🔴 PAPER · BNB ⬆️ BUY · entry 13:45", SOUND),
        ("🟡 PAPER · BNB ⬆️ BUY · entered 13:45", not SOUND),
        ("🟡 PAPER · BNB ⬆️ BUY · 🏁 ended", not SOUND),
    ]
    new, entered, over = (text.split("\n") for text, _ in phone.transport.looks)
    assert new[1] == entered[1] == over[1] == texts.PAPER_PREFIX
    assert new[2] == "Your mark is needed. In time means before 13:45."
    assert entered[2] == "Your mark is missing."
    seen = "\n".join(new[: new.index("")])
    assert "Entry about 0.81. Stop about 0.75" in seen and "Signal points" not in seen
    assert "Result -5.21 USDT" in "\n".join(over[: over.index("")])
    # Every line of today's text is still there.
    for stored, (shown, _) in zip(
        phone.transport.sent, phone.transport.looks, strict=True
    ):
        assert all(line in shown for line in stored.split("\n")[2:])


def test_probably_not_taken_and_the_answer(place: Path) -> None:
    phone = Phone(EVENING)
    unlikely = waiting(about=None, likely_reason="a trade was open")
    phone.at(SOON, check(unlikely, to=NOON))
    no = row("NOT_TAKEN", coin="BNBUSDT", reason="a trade was open")
    phone.at(HALF, check(no, to=HALF))
    assert firsts(phone) == [
        ("🟡 PAPER · BNB ⬆️ BUY · probably not taken", not SOUND),
        ("🟡 PAPER · BNB ⬆️ BUY · not taken", not SOUND),
    ]


# ---- what must stay hidden ----------------------------------------------------------------


@pytest.mark.parametrize("unreadable", [False, True])
def test_an_older_trade_without_a_note_stays_hidden(place, unreadable) -> None:
    if unreadable:
        (place / papers.notes.MARKS).write_bytes(b"torn")
    seen = []
    for stop in ("0.7528", "0.2000"):  # the open trade is far up, or far down
        phone = Phone()
        held = row("ENTERED", NOON - timedelta(hours=4), "BNBUSDT", "t1-4h")
        held |= {"stop_price": stop, "result_usdt": stop}
        phone.at(SOON, check(waiting(), to=NOON, held=[held]))
        phone.at(HALF, check(row("ENTERED", coin="BNBUSDT"), to=HALF, held=[held]))
        seen.append(phone.transport.looks)
    assert seen[0] == seen[1]
    new, entered = (text for text, _ in seen[0])
    assert seen[0][0][1] is SOUND and new.startswith("🔴 PAPER · BNB ⬆️ BUY · entry")
    assert not [word for word in SECRETS if word in new + entered]
    if unreadable:
        assert new.split("\n")[2] == (
            "Your mark is needed. In time means before 13:45. Your older notes can't be "
            "read just now, so look at the desk."
        )
        assert texts.NOTES_UNREADABLE in new.split("\n\n")[0]
        assert "older BNB trade" not in new and "Your mark is missing" not in entered
    else:
        assert new.split("\n")[2] == "Mark the older BNB trade first."


def test_a_held_back_end_says_nothing_of_when_or_how(place: Path) -> None:
    """A stop at 18:45 and an end at 20:00, both found at 20:01, letter by letter."""
    found = datetime(2027, 3, 1, 14, 31, tzinfo=UTC)
    seen = []
    for back, result in ((75, "-5.21"), (0, "9.99")):
        phone = Phone()
        held = row("ENTERED", NOON - timedelta(hours=4), "BNBUSDT", "t1-4h")
        one = row("ENDED", coin="BNBUSDT")
        at = datetime(2027, 3, 1, 14, 30, tzinfo=UTC) - timedelta(minutes=back)
        phone.at(SOON, check(waiting(), to=NOON, held=[held]))
        last = check(one, to=found, held=[held], ended=end_of(one, at, result))
        phone.at(found, last)
        seen.append(phone.transport.looks[-1])
    assert seen[0] == seen[1]
    said = seen[0][0]
    assert said.startswith("🟡 PAPER · BNB ⬆️ BUY · 🏁 ended\n")
    assert "Found 20:01" in said and "after the end" not in said
    assert texts.HIDDEN_RESULT in said and "18:45" not in said and "20:00" not in said


def test_the_order_tells_nothing_of_a_held_back_end(place: Path) -> None:
    """Held back: an end at 18:45 or at 20:00. Shown: one at 19:30."""
    shown_end = datetime(2027, 3, 1, 14, 0, tzinfo=UTC)
    now = shown_end + timedelta(minutes=31)
    seen = []
    for minutes in (-45, 30):
        phone = Phone()
        held = row("ENTERED", NOON - timedelta(hours=4), "BNBUSDT", "t1-4h")
        hidden, shown = row("ENDED", coin="BNBUSDT"), row("ENDED", coin="SOLUSDT")
        ends = end_of(hidden, shown_end + timedelta(minutes=minutes))
        ends |= end_of(shown, shown_end)
        phone.at(now, check(hidden, shown, to=now, held=[held], ended=ends))
        seen.append(phone.transport.looks)
    assert seen[0] == seen[1] and len(seen[0]) == 2


@pytest.mark.parametrize("result", ["-5.21", "0.01", "88.00"])
def test_gain_and_loss_have_the_same_first_line(place: Path, result: str) -> None:
    phone, one = Phone(), row("ENDED", coin="BNBUSDT")
    out = NOON + timedelta(hours=3)
    phone.at(out, check(one, to=out, ended=end_of(one, out, result)))
    assert firsts(phone) == [("🟡 PAPER · BNB ⬆️ BUY · 🏁 ended", not SOUND)]


# ---- the clock, and a copy in doubt --------------------------------------------------------

LAST_SECOND = NOON + timedelta(minutes=14, seconds=59)
ENTRY = NOON + timedelta(minutes=15)
DOUBT = SendFailed("TimeoutError", doubt=True)


@pytest.mark.parametrize(
    ("at", "first", "sound"),
    [
        (LAST_SECOND, "🔴 PAPER · BNB ⬆️ BUY · entry 13:45", True),
        (ENTRY, "🟡 PAPER · BNB ⬆️ BUY · LATE, entry 13:45 passed", False),
    ],
)
def test_red_until_the_last_second(at: datetime, first: str, sound: bool) -> None:
    new, late = (
        texts.new_text(
            waiting(),
            PAGE,
            found=SOON,
            hide=None,
            others=(),
            count=0,
            note=False,
            late=x,
        )
        for x in (False, True)
    )
    phone = Phone()
    phone.clock.now = at
    asyncio.run(phone.notifier._deliver(f"paper:{NAME}:NEW", new, late=(ENTRY, late)))
    assert firsts(phone) == [(first, sound)]


@pytest.mark.parametrize(
    ("at", "first", "sound"),
    [
        (LAST_SECOND, "🔴 PAPER · BNB ⬆️ BUY · entry 13:45 · possible repeat", True),
        (ENTRY, "🟡 PAPER · BNB ⬆️ BUY · LATE, possible repeat", False),
    ],
)
@pytest.mark.parametrize("restart", [False, True])
def test_one_marked_copy_by_the_clock(place, at, first, sound, restart) -> None:
    phone = Phone()
    if restart:  # the API stopped before Telegram's answer
        text = texts.new_text(
            waiting(), PAGE, found=SOON, hide=None, others=(), count=0, note=False
        )
        asyncio.run(phone.table.claim(f"paper:{NAME}:NEW", "CLAIMED", text, SOON))
        phone.clock.now = at
        phone.start()
    else:  # Telegram's answer did not come; the copy goes ten seconds later
        phone.transport.failures = [DOUBT]
        phone.at(at - timedelta(seconds=10), check(waiting(), to=NOON))
    assert firsts(phone) == [(first, sound)]
    shown = phone.transport.looks[0][0]
    assert ("13:45 has passed." in shown) is not sound
    phone.start()
    assert len(phone.transport.looks) == 1


def test_only_what_surely_did_not_arrive_is_sent_again_unmarked() -> None:
    def sends(*failures: Exception) -> tuple[Phone, set[str]]:
        phone = Phone(transport=FakeTransport(list(failures)))
        asyncio.run(phone.notifier._deliver("signal:a", f"{PREFIX}\nSignal: x"))
        return phone, {e for k, e in phone.table.rows if k == "signal:a"}

    phone, events = sends(SendFailed("HTTP_429"), SendFailed("URLError"))
    assert events == {"CLAIMED", "SENT"} and "repeat" not in phone.transport.sent[0]
    phone, events = sends(DOUBT)
    assert events == {"CLAIMED", "REPEAT_CLAIMED", "REPEAT_SENT"}
    phone, events = sends(DOUBT, DOUBT)
    assert events == {"CLAIMED", "REPEAT_CLAIMED", "REPEAT_FAILED"}
    assert phone.transport.attempts == 2 and not phone.transport.sent
    # A connection that broke twice, and then an answer that did not come.
    phone, events = sends(SendFailed("URLError"), SendFailed("URLError"), DOUBT)
    assert phone.transport.attempts == 4 and "REPEAT_SENT" in events


# ---- Telegram's own form -------------------------------------------------------------------


class Telegram:
    """What ``urlopen`` gets; ``answers``: an error to raise, or None for "ok"."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *answers: Any) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.answers = list(answers)
        monkeypatch.setattr("urllib.request.urlopen", self)

    def __call__(self, request: Any, timeout: float) -> Any:
        self.bodies.append(json.loads(request.data))
        answer = self.answers.pop(0) if self.answers else None
        if answer is not None:
            raise answer
        return io.BytesIO(b'{"ok": true}')


def refused(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://made.up", code, "x", None, None)  # type: ignore[arg-type]


def read(html: str) -> str:
    """As Telegram reads it; every tag must be closed in order."""
    open_tags: list[str] = []
    for shut, tag in re.findall(r"<(/?)(\w+)[^>]*>", html):
        if shut:
            assert open_tags.pop() == tag
        else:
            assert tag not in open_tags  # a fold never stands in a fold
            open_tags.append(tag)
    assert not open_tags
    return unescape(re.sub(r"<[^>]*>", "", html))


def test_signs_length_and_a_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    long = [f"- <b> & >{n} " + "é" * 60 for n in range(90)]
    title = "NEW: BUY BNBUSDT, T3 <strong> & trend, 4h"
    text = "\n".join([texts.PAPER_PREFIX, title, *long, texts.ASKS])
    key = f"paper:{NAME}:NEW"
    telegram = Telegram(monkeypatch, None, refused(400), None)
    clock = Clock(SOON)
    built = Notifier(CONFIG, TelegramTransport(CONFIG), Table(), None, clock=clock)
    asyncio.run(built._deliver(key, text))
    (body,) = telegram.bodies
    made = dress(key, text)
    assert made is not None and body["parse_mode"] == "HTML"
    shown = read(body["text"])
    assert length(shown) <= LIMIT and "The rest is on the desk" in shown
    assert "- <b> & >0 " in shown and shown.startswith("🔴 PAPER")
    # Refused: the same words without tags, so that no signal is lost.
    asyncio.run(built._deliver(key.replace("t3", "r2"), text))
    first, second = telegram.bodies[1:]
    assert "parse_mode" in first and "parse_mode" not in second
    assert second["text"].startswith("🔴 PAPER") and "- <b> & >0 " in second["text"]
    assert built.sent == 2
    # A message that no list knows goes as it is.
    asyncio.run(built._deliver("other:x", "one <two>"))
    assert telegram.bodies[-1]["text"] == "one <two>"
    assert "parse_mode" not in telegram.bodies[-1]


@pytest.mark.parametrize(
    ("error", "doubt"),
    [
        (refused(429), False),
        (refused(403), False),
        (refused(502), True),
        (urllib.error.URLError("no way out"), False),
        (TimeoutError("11 seconds"), True),
        (ConnectionResetError(), True),
        (notifications.http.client.RemoteDisconnected(), True),
    ],
)
def test_when_it_is_in_doubt(monkeypatch, error: Exception, doubt: bool) -> None:
    Telegram(monkeypatch, error)
    with pytest.raises(SendFailed) as found:
        asyncio.run(TelegramTransport(CONFIG).send("x"))
    assert found.value.doubt is doubt


def test_the_longest_first_line() -> None:
    name = row("X", coin="DOGEUSDT", side="short")["signal_id"]
    text = texts.message("LATE, sent after the planned entry: SELL DOGEUSDT, T3", "x")
    made = dress(f"paper:{name}:NEW", text)
    assert made is not None
    assert made.first == "PAPER · DOGE ⬇️ SELL · LATE, entry 13:45 passed"
    assert len(made.first) <= 48
    again = dress(f"paper:{name}:NEW", telegram_levels.repeated(text))
    assert again is not None and again.first.endswith("SELL · LATE, possible repeat")


# ---- the evening summary -------------------------------------------------------------------


def night(n: int, **kw: Any) -> dict[str, Any]:
    at = datetime(2027, 3, 1, 18, 0, tzinfo=UTC) + timedelta(minutes=30 * n)
    why = "the signal is outside his hours"
    return row("NOT_TAKEN", at, reason=why, **kw)


def hold(phone: Phone, count: int, kind: str = "practice") -> None:
    for n in range(count):
        key = f"{kind}:{phone.clock.now:%d%H%M}-{n}:CLOSED"
        line = f"- 01 Mar 13:{n % 60:02} BUY made-up {n}: target reached, +1.00 R"
        asyncio.run(phone.notifier.hold(key, line))


def evenings(phone: Phone) -> list[str]:
    return [text for text, _ in phone.transport.looks if "EVENING" in text]


def test_what_is_held_comes_once_also_after_two_days_off(place: Path) -> None:
    phone = Phone(EVENING)
    phone.at(HALF, check(to=HALF))
    hold(phone, 1)
    phone.at(AT_2230, check(to=AT_2230))
    (first,) = evenings(phone)
    assert first.startswith("⚪ EVENING · 1 Mar · everything is running\n")
    assert first.count("made-up 0") == 1
    assert not phone.transport.looks[-1][1]  # no sound
    # Held after the summary; then the laptop is off over the next two evenings.
    late = night(1)
    phone.at(AT_2230 + timedelta(hours=2), check(late, to=late_at(late)))
    hold(phone, 2)
    back = AT_2230 + timedelta(days=2, hours=7, minutes=40)
    phone.clock.now = back
    phone.start()
    phone.at(back, check(to=back))
    assert len(evenings(phone)) == 1
    due = AT_2230 + timedelta(days=3)
    phone.at(due, check(to=due))
    (_, second) = evenings(phone)
    top = second.split("\n")[0]
    assert top == "⚪ EVENING · 4 Mar · since 1 Mar 22:31 · everything is running"
    assert "made-up 1" in second and second.count("BUY ADAUSDT") == 1
    assert "01 Mar 13:00" in second  # each line has its day
    phone.start()
    day = due + timedelta(days=1)
    phone.at(day, check(to=day))
    assert len(evenings(phone)) == 3 and "made-up" not in evenings(phone)[-1]


def late_at(one: dict[str, Any]) -> datetime:
    return texts.parse(one["signal_at"])


def test_an_unconfirmed_summary_goes_once_more_and_nothing_is_lost(place) -> None:
    phone = Phone(EVENING)
    hold(phone, 1)
    phone.transport.failures = [DOUBT, DOUBT]
    phone.at(AT_2230, check(to=AT_2230))
    assert not evenings(phone)
    day = AT_2230 + timedelta(days=1)
    phone.transport.failures = [DOUBT]
    phone.at(day, check(to=day))
    (said,) = evenings(phone)
    assert said.split("\n")[0].endswith("everything is running · possible repeat")
    assert "made-up 0" in said


@pytest.mark.parametrize(("count", "parts"), [(21, 1), (200, 3), (400, 3)])
def test_many_held_events(place: Path, count: int, parts: int) -> None:
    phone = Phone(EVENING)
    hold(phone, count)
    for n in range(2):
        one = night(0, coin=("BTCUSDT", "ETHUSDT")[n])
        line = texts.not_taken_line(one)
        asyncio.run(phone.notifier.hold(f"paper:{one['signal_id']}:NOT_TAKEN", line))
    phone.at(AT_2230, check(to=AT_2230))
    said = evenings(phone)
    assert len(said) == parts and all(length(one) <= LIMIT for one in said)
    lines = [line for one in said for line in one.split("\n") if "made-up" in line]
    assert len(lines) == len(set(lines))
    left = re.search(r"And (\d+) more, on the desk", said[-1])
    assert len(lines) + (int(left[1]) if left else 0) == count
    assert said[0].index("BUY BTCUSDT") < said[0].index("made-up")  # paper first
    if parts > 1:
        assert said[1].startswith("⚪ EVENING · 1 Mar · part 2\n")
    day = AT_2230 + timedelta(days=1)
    phone.start()
    phone.at(day, check(to=day))
    assert "made-up" not in evenings(phone)[-1]


@pytest.mark.parametrize("summary", [True, False])
@pytest.mark.parametrize("setting", ["each", "evening", "off"])
def test_each_value_of_the_setting(place: Path, summary: bool, setting: str) -> None:
    env = {papers.LISTS_ENV: "paper", papers.NOT_TAKEN_ENV: setting}
    phone = Phone(env | ({papers.EVENING_ENV: "17:00"} if summary else {}))
    missed = row("NOT_TAKEN", reason="a trade was open")
    phone.at(HALF, check(missed, to=HALF))
    alone = not summary and setting != "off"
    assert len(phone.transport.sent) == alone
    if alone:
        assert firsts(phone) == [("🟡 PAPER · ADA ⬆️ BUY · not taken", not SOUND)]
    # The answer after a NEW comes in every case.
    at = NOON + timedelta(hours=1)
    told = row("WAITING_FOR_ENTRY", at, "ETHUSDT", about=FIGURES)
    phone.at(at + timedelta(minutes=2), check(told, to=at))
    no = row("NOT_TAKEN", at, "ETHUSDT", reason="a trade was open")
    later_on = at + timedelta(minutes=32)
    phone.at(later_on, check(no, to=later_on))
    assert [one for one, _ in firsts(phone)][-2:] == [
        "🔴 PAPER · ETH ⬆️ BUY · entry 14:45",
        "🟡 PAPER · ETH ⬆️ BUY · not taken",
    ]
    if summary:
        phone.at(AT_2230, check(missed, no, to=AT_2230))
        assert evenings(phone)[0].count("BUY ADAUSDT") == (setting != "off")


def test_an_open_problem_makes_the_summary_yellow(place: Path) -> None:
    phone = Phone(EVENING)
    phone.at(HALF, check(to=HALF))
    phone.notifier.incidents["DATA_STALE"] = iso(NOON)
    hold(phone, 1, "alert:ENGINE_FAILED")
    phone.at(AT_2230, check(to=AT_2230))
    (said,) = evenings(phone)
    assert said.startswith("🟡 EVENING · 1 Mar · not working: data stale")
    assert "Working again" in said


def test_marks_that_are_saved_are_not_asked_for(place: Path) -> None:
    mark(place, NAME)
    phone = Phone()
    phone.at(HALF, check(row("ENTERED", coin="BNBUSDT"), to=HALF))
    assert phone.transport.looks[0][0].split("\n")[2] == "Your mark is saved."


def test_a_practice_signal_is_told_alone_and_what_became_of_it_in_the_evening(
    place: Path,
) -> None:
    item = practice.made(stars=3)
    item["created_at"] = iso(NOON)
    at = NOON + timedelta(minutes=5)
    entered = {"state": "TRIGGERED", "reason": "ENTRY", "occurred_at": at}
    entered |= {"recorded_at": at, "price": "100", "missing_minutes": 0}
    phone = Phone(EVENING)
    store = practice.Kept(practice.stored(item))
    phone.notifier.practice = practice.PracticeAlerts(store, 1, practice.no_s4)
    for moment in (NOON, at):
        phone.clock.now = moment + timedelta(minutes=1)
        asyncio.run(phone.notifier.process_practice())
        store.items = [practice.stored(item, entered)]
    assert firsts(phone) == [("🟡 PRACTICE · BTC ⬆️ BUY · new ★★★☆☆", not SOUND)]
    phone.at(AT_2230, check(to=AT_2230))
    assert "Practice signals, what happened: 1\n- 01 Mar 13:35" in evenings(phone)[0]


# ---- the evening summary and the check of its own half hour ---------------------------------

DUE = datetime(2027, 3, 1, 17, 0, tzinfo=UTC)
CUT = papers.desk.wanted_all_hours(DUE)
WAITS = f"BTCUSDT: the newest 15m{hand_signal_check.NOT_IN}"


def half_hour(problem: str | None = WAITS, lists: str = "paper") -> Phone:
    """17:00 UTC: a candle closes, and its check is not there yet."""
    phone = Phone({**EVENING, papers.LISTS_ENV: lists}, clock=Clock(DUE))
    for one in (phone.page, phone.night):
        one.last = check(to=DUE - timedelta(minutes=30))
        one.checked, one.checked_at, one.problem = CUT - 1_800_000, DUE, problem
    return phone


def steps(phone: Phone, *seconds: int) -> list[str]:
    for second in seconds:
        phone.clock.now = DUE + timedelta(seconds=second)
        asyncio.run(phone.service.step())
    return evenings(phone)


def ready(phone: Phone) -> None:
    for one in (phone.page, phone.night):
        one.last, one.checked, one.problem = check(to=DUE), CUT, None


@pytest.mark.parametrize("restart", [False, True])
def test_the_summary_waits_for_the_check_of_its_half_hour(place, restart) -> None:
    phone = half_hour()
    assert steps(phone, 0, 30, 60) == [] and not phone.service.problems
    if restart:
        phone.start()
        assert steps(phone, 70) == []
    ready(phone)
    (said,) = steps(phone, 80, 110, 700)
    assert said.startswith("⚪ EVENING · 1 Mar · everything is running\n")
    assert "checked up to 01 Mar 22:30" in said and "LATE" not in said


@pytest.mark.parametrize("problem", [WAITS, None, "The check took too long."])
def test_a_check_that_never_comes_is_said_after_ten_minutes(place, problem) -> None:
    phone = half_hour(problem)
    assert steps(phone, 0, 300, 599) == []
    # A check that failed counts at once in the status; one that only waits does not.
    assert ("check" in phone.service.problems) == (problem not in (WAITS, None))
    (said,) = steps(phone, 600, 630)
    assert said.startswith("🟡 EVENING · 1 Mar · not working: check\n")


def test_without_the_paper_record_it_never_waits_for_long(place, monkeypatch) -> None:
    (said,) = steps(half_hour(lists="gold"), 0)
    assert "EVENING" in said
    phone = half_hour(lists="vt-ema,gold")
    assert steps(phone, 0, 599) == [] and len(steps(phone, 600, 630)) == 1
