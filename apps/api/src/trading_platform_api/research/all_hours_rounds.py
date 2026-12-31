"""`all-hours-paper-record-v1`: one round, and the times that are written once.

Two rounds an hour, a little after each full and half hour. A round

1. asks the exchange's clock, then for every candle and payment that is not there;
2. works out the signals **from the rules alone**, saves the new ones with "about"
   figures and marks them (reading 5), then adds the figures the rule looked at;
3. counts all four accounts again from S and saves what is new in their answers.

=========  =====================================================================
Mark       Said when
=========  =====================================================================
in time    on disk strictly before the planned entry
late       the round of its own close ran, but it was on disk only later
rebuilt    the round of its own close never ran; a later one worked it out
unknown    no proof of the time, or this computer's clock was more than 60
           seconds from the exchange's in the round that saved it
=========  =====================================================================

A round has run when its line ``rows`` stands in the journal. ``own_round`` beside a mark
says whether that of its own close ran: without it a signal is never sent as new, whatever
its mark. A mark is written once. So
is the first answer of an account; if a candle that comes later changes it, the new one
is saved behind it and counts (reading 14). No account is kept between two rounds.

Nothing here filters what is hidden: no screen and no message may read these lines
without the filter that follows.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, cast

from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import hand_record_desk as desk
from trading_platform_api.research.all_hours_data import (
    ASKED_FOR,
    CLOCK_LIMIT,
    Clock,
    Exchange,
    Journal,
    Store,
    look,
)
from trading_platform_api.research.broad_data import DAY_MS, QUARTER
from trading_platform_api.research.broad_hand import HandTrade, Outcome, b_marks
from trading_platform_api.research.broad_library import Enter
from trading_platform_api.research.broad_trades import ENTRY_DELAY
from trading_platform_api.research.event_calendar import Calendars
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.report import StudyError
from trading_platform_api.research.signal_page_fields import at_signals

HALF = 2 * QUARTER
SETTLED = 10_000  # a candle is asked for when it has been over this long
PATIENCE = 8 * 60_000  # how long a round waits for a candle that is not in yet
AGAIN_SECONDS = 20.0
IN_TIME, LATE, REBUILT, UNKNOWN = "in time", "late", "rebuilt", "unknown"
ENTRY, END, UNPAID = "ENTRY", "END", "PAYMENT_MISSING"
_EXACT = ("entry_price", "stop_price", "size_usdt", "risk_usdt")
Told = tuple[str, str, str]  # account, signal's name, one of the three


@dataclass(frozen=True)
class Terms:
    """What the freeze and the start record fix."""

    frozen: rec.Frozen  # the running record's freeze record
    start: int  # S
    last: int  # E
    stopped: int | None = None  # the owner ended the record here

    @property
    def limit(self) -> int:
        """No price from here on is used."""
        return self.last if self.stopped is None else min(self.last, self.stopped)


# ---- the signals, from the rules alone ------------------------------------------------------


@dataclass(frozen=True)
class Heard:
    """Every signal from S to ``close``, in order of time."""

    close: int
    signals: dict[ah.Key, Enter]
    tools: ah.Tools
    members: Mapping[str, ah.Member]


def signals_at(rows: Mapping[str, rec.CoinRows], terms: Terms, close: int) -> Heard:
    """The price stands still from ``close`` until the entry of the newest signals, as on
    the running record's screen: for the "about" figures only."""
    end = close + HALF
    still = {
        coin: desk._flat(desk.closed_by(one, close), close, end)
        for coin, one in rows.items()
    }
    tools, members = ah.heard_by(still, terms.frozen, terms.start, end)
    found = {
        (key, enter.coin, enter.side, now): enter
        for key, member in members.items()
        for now, enter in member.said.enters
        if now <= close and now + ENTRY_DELAY < terms.limit
    }
    return Heard(
        close,
        dict(sorted(found.items(), key=lambda one: one[0][3])),
        tools,
        members,
    )


def signal_row(heard: Heard, key: ah.Key, data_at: int | None) -> dict[str, Any]:
    """The signal as it is saved. ``about`` only while the entry candle is not over."""
    member_key, coin, side, now = key
    row = desk._signal(member_key, coin, side, now) | {
        "data_complete_at": None if data_at is None else rec._iso_ms(data_at)
    }
    if now + ENTRY_DELAY + QUARTER > heard.close:
        view = ah.ClockView(heard.tools, ah.ALL_HOURS)
        made = view.trade(heard.members[member_key], now, heard.signals[key])
        if isinstance(made, str):
            row["likely_reason"] = made
        else:
            exact = desk._row(member_key, made)
            row["about"] = {name: exact[name] for name in _EXACT}
    return row


def pages_of(
    rows: Mapping[str, rec.CoinRows],
    heard: Heard,
    keys: Iterable[ah.Key],
    calendars: Calendars,
) -> dict[str, Any]:
    """The figures each rule looked at, as on the running record's signal page."""
    run = SimpleNamespace(
        market=heard.tools.market,
        members=heard.members,
        marks=b_marks(heard.tools.market, "4h"),
        study=SimpleNamespace(tools=heard.tools),
    )
    wanted = {
        ah.name_of(key): (
            key[0],
            Outcome(heard.members[key[0]].name, key[3], heard.signals[key], "about"),
        )
        for key in keys
    }
    return at_signals(cast(rec.HandRun, run), rows, wanted, calendars, ())


# ---- the accounts' answers -------------------------------------------------------------------------


def _entry(account: ah.Account, one: ah.Answer) -> dict[str, Any]:
    by_clock = account.plan.clock.outside(one.key[3], one.entry) is not None
    found: dict[str, Any] = {
        "taken": one.taken,
        "reason": None if one.taken else one.what,
        **dict.fromkeys(_EXACT),
        "time_limit_at": None,
        "held": [] if one.taken or by_clock else [ah.name_of(k) for k in one.held],
    }
    if one.trade is not None:
        row = desk._row(one.key[0], one.trade)
        hours = account.plan.members[one.key[0]].column.hours
        out = account.plan.clock.first(one.entry + hours * HOUR_MS)
        found |= {name: row[name] for name in _EXACT}
        found["time_limit_at"] = rec._iso_ms(out)
    elif one.size is not None:
        found |= {
            "size_usdt": rec._usdt(one.size),
            "risk_usdt": rec._usdt(one.risk),
        }
    return found


def _end(trade: HandTrade) -> dict[str, Any]:
    return desk._exit(trade) | {
        "result_after_costs_1_5x_usdt": rec._usdt(trade.net()),
        "costs_1_5x_usdt": rec._usdt(trade.gross + trade.funding - trade.net()),
        "funding_usdt": rec._usdt(trade.funding),
    }


def answers_of(
    state: ah.State,
    lost: Mapping[str, Sequence[int]] | None = None,
    beside: Mapping[str, Collection[int]] | None = None,
) -> dict[Told, dict[str, Any]]:
    """Every answer up to now. ``lost``: payments that will not come any more; a trade
    that was open over one is named, because its funding is not known in full.
    ``beside``: the hours for which the exchange gave one that stands too far off."""
    found = {}
    for name, account in state.accounts.items():
        for one in account.answers:
            signal = ah.name_of(one.key)
            found[name, signal, ENTRY] = _entry(account, one)
            if one.trade is not None and not one.trade.is_open:
                found[name, signal, END] = _end(one.trade)
            if one.trade is not None and lost:
                last = min(one.trade.out, state.end)
                times = [t for t in lost.get(one.key[1], ()) if one.entry < t <= last]
                if times:
                    found[name, signal, UNPAID] = {
                        "payments_missing": [rec._iso_ms(t) for t in times],
                        "of_these_beside_their_hour": [
                            rec._iso_ms(t)
                            for t in times
                            if t in (beside or {}).get(one.key[1], ())
                        ],
                    }
    return found


# ---- everything that is saved ------------------------------------------------------------------------


@dataclass
class Saved:
    """The journal's lines, read in order. The marks and first answers are here only."""

    store: Store
    rounds: set[int] = field(default_factory=set)
    signals: dict[str, dict[str, Any]] = field(default_factory=dict)
    marks: dict[str, dict[str, Any]] = field(default_factory=dict)
    pages: dict[str, Any] = field(default_factory=dict)
    gone: set[str] = field(default_factory=set)  # a recount no longer has them
    # Each answer with its time, the first one first. The last one counts; None: a
    # recount no longer has it.
    answers: dict[Told, list[tuple[int, dict[str, Any] | None]]] = field(
        default_factory=dict
    )

    def add(self, line: Mapping[str, Any]) -> None:
        what = line["what"]
        if what == "rows":
            self.rounds.add(line["close"])
            self.store.add(line)
        elif what == "signals":
            self.signals |= {one["signal_id"]: one for one in line["signals"]}
        elif what == "marks":
            for name, mark in line["marks"].items():
                self.marks.setdefault(name, mark)
        elif what == "pages":
            self.pages |= line["pages"]
        elif what == "recount":
            self.gone = (self.gone | set(line["gone"])) - set(line["back"])
        elif what == "answers":
            for account, name, stage, answer in line["answers"]:
                told = self.answers.setdefault((account, name, stage), [])
                told.append((line["at"], answer))
        else:
            raise StudyError(f"BROKEN_JOURNAL: a line of the kind {what}")


def mark_of(
    saved: Saved, key: ah.Key, on_disk: int, clock_off: int
) -> str:  # reading 5
    now = key[3]
    if clock_off > CLOCK_LIMIT:
        return UNKNOWN
    if now not in saved.rounds:
        return REBUILT
    return IN_TIME if on_disk < now + ENTRY_DELAY else LATE


def provisional_from(store: Store, until: int, now: int) -> str | None:
    """Reading 13: what hangs on prices from here on can still change."""
    gaps = store.open_gaps(until, now).values()
    return rec._iso_ms(min(times[0] for times in gaps)) if gaps else None


# ---- one round ----------------------------------------------------------------------------------------


@dataclass
class Program:
    """The one program that adds to the journal."""

    terms: Terms
    journal: Journal
    saved: Saved
    clock: Clock
    calendars: Calendars = ()
    state: ah.State | None = None  # of the last count since the program began
    publish: Callable[[Program], None] = lambda program: None

    def _add(self, what: str, **more: Any) -> dict[str, Any]:
        line = self.journal.add(self.clock(), what, **more)
        self.saved.add(line)
        return line

    def load(self) -> None:
        for line in self.journal.read():
            self.saved.add(line)
        # On disk, but the program ended before it had looked at the time.
        if left := [
            name for name in self.saved.signals if name not in self.saved.marks
        ]:
            self._add(
                "marks",
                marks={
                    name: {
                        "mark": UNKNOWN,
                        "saved_at": None,
                        "own_round": rec._parse(self.saved.signals[name]["signal_at"])
                        in self.saved.rounds,
                    }
                    for name in left
                },
            )

    def tell_signals(self, close: int, clock_off: int) -> None:
        saved, rows = self.saved, self.saved.store.coins()
        heard = signals_at(rows, self.terms, close)
        names = {ah.name_of(key): key for key in heard.signals}
        if new := {n: key for n, key in names.items() if n not in saved.signals}:
            made = [signal_row(heard, key, self._data_at(key)) for key in new.values()]
            self._add("signals", signals=made)
            on_disk = self.clock()
            marks = {
                name: {
                    "mark": mark_of(saved, key, on_disk, clock_off),
                    "saved_at": rec._iso_ms(on_disk),
                    "own_round": key[3] in saved.rounds,
                }
                for name, key in new.items()
            }
            self._add("marks", marks=marks)
        gone = [n for n in saved.signals if n not in names and n not in saved.gone]
        back = [n for n in names if n in saved.gone]
        if gone or back:
            self._add("recount", gone=gone, back=back)
        if left := [key for name, key in names.items() if name not in saved.pages]:
            found: dict[str, Any]
            try:
                found = pages_of(rows, heard, left, self.calendars)
            except (StudyError, ArithmeticError, LookupError, ValueError) as exc:
                # The signal stands without them; the accounts must go on.
                why = {"status": "NOT_KNOWN", "reason": type(exc).__name__}
                found = {ah.name_of(key): why for key in left}
            self._add("pages", pages=found)

    def _data_at(self, key: ah.Key) -> int | None:
        """When the last hour's candles before the signal were in."""
        _, coin, _, now = key
        got = self.saved.store.received
        times = [
            got[coin, "1h"].get(now - HOUR_MS),
            got[coin, "15m"].get(now - QUARTER),
        ]
        there = [at for at in times if at is not None]
        return max(there) if len(there) == len(times) else None

    def tell_answers(self, close: int) -> None:
        terms, saved = self.terms, self.saved
        if close <= terms.start:
            return
        rows = saved.store.coins()
        state = ah.state_of(rows, terms.frozen, terms.start, terms.last, close)
        self.state = state
        now = answers_of(
            state, saved.store.lost_payments(self.clock()), saved.store.beside_of()
        )
        new: list[list[Any]] = [
            [*told, answer]
            for told, answer in now.items()
            if told not in saved.answers or saved.answers[told][-1][1] != answer
        ]
        new += [
            [*told, None]
            for told, before in saved.answers.items()
            if told not in now and before[-1][1] is not None
        ]
        if new:
            first = provisional_from(saved.store, close, self.clock())
            self._add("answers", close=close, provisional_from=first, answers=new)

    def run(
        self, exchange: Exchange, pause: Callable[[float], None], after: int = 0
    ) -> dict[str, Any] | None:
        """The round of the last half hour that is over on the exchange's clock. None if
        that is not later than ``after``: then this computer's clock is ahead."""
        ahead, unsure = exchange.time()
        begun = self.clock()
        close = (begun + ahead - SETTLED) // HALF * HALF
        if close <= after:
            return None
        until = min(close, self.terms.limit)
        coins: Iterable[str] = rec.COINS
        first = True  # then also what an earlier round did not finish
        failed: dict[str, str] = {}  # by the last question about each thing
        while True:
            found = look(self.saved.store, exchange, until, self.clock(), coins)
            failed = {
                name: why
                for name, why in failed.items()
                if name.split()[0] not in coins
            } | found["failed"]
            self._add(
                "rows",
                close=close,
                clock_ahead_ms=ahead,
                clock_unsure_ms=unsure,
                **found,
            )
            if until >= self.terms.start and (first or found["rows"]):
                known = len(self.saved.marks)
                self.tell_signals(until, abs(ahead) + unsure)
                if self.state is not None and len(self.saved.marks) > known:
                    self.publish(self)  # at once: the accounts take longer
            coins = self.saved.store.waiting(until)
            if not coins or self.clock() >= begun + PATIENCE:
                break
            pause(AGAIN_SECONDS)
            first = False
        self.tell_answers(until)
        self.publish(self)
        return self.status(close, ahead, failed)

    def status(
        self, close: int, ahead: int, failed: Mapping[str, str]
    ) -> dict[str, Any]:
        """For the daily check. No figure in USDT, no account and no number of trades."""
        now, store = self.clock(), self.saved.store
        until = min(close, self.terms.limit)
        gaps = store.open_gaps(until, now)
        if until < self.terms.start:
            said = "WAITING_FOR_START"
        elif until < self.terms.limit:
            said = "RECORDING"
        elif gaps and now < self.terms.limit + ASKED_FOR + DAY_MS:
            said = "ENDING"  # a candle is still asked for
        else:
            said = "ENDED" if self.terms.stopped is None else "STOPPED"
        return {
            "record_id": ah.RECORD_ID,
            "status": said,
            "ran_at": rec._iso_ms(now),
            "last_round": rec._iso_ms(close),
            "start": rec._iso_ms(self.terms.start),
            "end": rec._iso_ms(self.terms.last),
            "stopped_at": None
            if self.terms.stopped is None
            else rec._iso_ms(self.terms.stopped),
            "clock_ahead_ms": ahead,
            "fetch_failed": sorted(failed),
            "provisional_from": provisional_from(store, until, now),
            "not_in_yet": {
                f"{coin} {kind}": len(times) for (coin, kind), times in gaps.items()
            },
            "payments_beside_their_hour": {
                coin: len(found) for coin, found in store.beside.items() if found
            },
            "changed_rows": len(store.changed),
            "late_rows_not_used": len(store.late),
        }
