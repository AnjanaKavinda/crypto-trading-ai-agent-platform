"""The live program's loop: messages in, the rule code's facts out into the log.

The rules are not here. ``Rules`` is the rule code the daily check uses too; this loop
hands it every event in order, fills minutes that were missed from public candles where
the plan allows that, and writes down what comes out and when. It has no result of its
own and nothing here can send an order.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from trading_platform_api.order_flow_live import day_files, pages
from trading_platform_api.order_flow_live.clock import JUMP_MS, ExchangeClock
from trading_platform_api.order_flow_live.feed import (
    Feed,
    PublicRequests,
    RequestFailed,
)
from trading_platform_api.order_flow_live.log import (
    HEALTH,
    LIVE,
    LiveLog,
    StateUnreadable,
    read_lines,
    run_name,
)
from trading_platform_api.order_flow_live.merge import (
    BOOK,
    CONN,
    TRADES,
    Merger,
    Message,
)
from trading_platform_api.order_flow_live.pages import Levels

LOGGER = logging.getLogger(__name__)

COINS = ("BTCUSDT", "ETHUSDT")
MODES = ("REHEARSAL", "RECORD")
LEAD_IN_DAYS = 2
# Days the approved text never uses, also not as lead-in: first and last of each stretch.
# (The order-book pilot's own days are all before these.)
NEVER_USED = (
    (date(2026, 12, 14), date(2026, 12, 23)),
    (date(2027, 1, 4), date(2027, 1, 10)),
)
TICK_SECONDS = 0.1
HEALTH_MS = 2_000
SUPPLY_MS = 30_000
SILENT_MS = 10_000
ALONE_MS = 600_000
TIMELY_MS = 30_000
CANDLE_ROOM_MS = 2_000
FILL_WAITS = (0.0, 1.0, 2.0, 4.0, 8.0)
PAGE_TRIES = 10  # over about eight hours
MINUTE_MS, DAY_MS = 60_000, 86_400_000


class RulesOfOneCoin(Protocol):
    """The rule code for one coin: its own feed and its own engine."""

    def message(self, conn: str, msg: Mapping[str, Any]) -> Iterable[Any]:
        """Checked events, in order."""

    @property
    def fresh(self) -> bool:
        """Nothing decided yet: the lead-in has to come first."""

    @property
    def needs_picture(self) -> bool: ...

    def missed(self, event: Any) -> tuple[int, int] | None:
        """From and to of lost trades, if this event says so."""

    def clock_of(self, event: Any) -> int | None:
        """The minute's end, if this event is one."""

    def refill(
        self, candles: Sequence[Mapping[str, Any]], held: Sequence[Any]
    ) -> Iterable[Any]:
        """The events held back, with a candle for each lost minute, in order."""

    def stop(self, at: int) -> None: ...

    def take(self, event: Any) -> Iterable[dict[str, Any]]: ...

    def order_rules(self, day: str, rules: Mapping[str, str]) -> Any: ...

    def candle_4h(self, candle: Mapping[str, Any]) -> Any: ...

    def btc_close(self, day: str, close: str) -> Any: ...

    def funding(self, payment: Mapping[str, Any]) -> Any: ...

    def wanted(self, now: int) -> Mapping[str, Any]: ...

    def open_trades(self) -> list[dict[str, Any]]: ...

    def save(self) -> str: ...


class Rules(Protocol):
    sha256: str

    def coin(self, coin: str, run: Run, state: str | None) -> RulesOfOneCoin: ...


# ---- may it run? -----------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    mode: str
    first: date
    until: date  # not included
    approval: str
    rules_sha256: str
    of3: bool = True  # false: the band check failed, OF3 and its twin do not start

    @property
    def name(self) -> str:
        return run_name(self.mode, self.first)


def read_run(root: Path, rules_sha256: str, now: int) -> tuple[Run | None, str]:
    """The run the owner's recorded start allows at ``now``, or why there is none."""
    path = root / "start.json"
    if not path.is_file():
        return None, "the owner's recorded start"
    try:
        body = json.loads(path.read_text("utf-8"))
        run = Run(
            body["mode"],
            date.fromisoformat(body["from"]),
            date.fromisoformat(body["until"]),
            body["approval"],
            body["rules_sha256"],
            body["of3"],
        )
        if run.mode not in MODES or run.first >= run.until:
            raise ValueError("not a run")
        if not isinstance(run.approval, str) or not run.approval.strip():
            raise ValueError("no approval")
        if type(run.of3) is not bool:
            raise ValueError("not said whether OF3 starts")
    except (OSError, ValueError, LookupError, TypeError):
        return None, "a start file that reads"
    if run.rules_sha256 != rules_sha256:
        return None, "the rules that were approved: this program holds others"
    lead = run.first - timedelta(days=LEAD_IN_DAYS)
    if any(lead <= last and first < run.until for first, last in NEVER_USED):
        return None, "a start whose days, with the two before it, are free to use"
    today = datetime.fromtimestamp(now / 1000, UTC).date()
    if today < lead:
        return None, f"the start on {run.first.isoformat()}"
    return run, ""


def read_stop(root: Path) -> int | None:
    """The moment of the owner's stop. A file that does not read raises: the program
    then decides nothing instead of going on over a stop."""
    path = root / "stop.json"
    if not path.is_file():
        return None
    at = json.loads(path.read_text("utf-8"))["at_ms"]
    if type(at) is not int:
        raise ValueError("a stop without its moment")
    return at


# ---- one coin --------------------------------------------------------------------


class CoinLoop:
    def __init__(
        self,
        coin: str,
        rules: RulesOfOneCoin,
        log: LiveLog,
        clock: ExchangeClock,
        requests: PublicRequests,
        sleep: Callable[[float], Awaitable[None]],
        run: Run,
        paid: int,
        known: set[tuple[Any, ...]],
    ) -> None:
        self.coin, self.rules, self.log, self.clock = coin, rules, log, clock
        self.requests, self.sleep, self.run = requests, sleep, run
        # Events that wait until the candles of missed minutes are there.
        self.held: list[Any] | None = [] if rules.fresh else None
        self.lead: Mapping[str, Any] | None = None
        self.catching_up = False
        self.received: dict[str, int | None] = {TRADES: None, BOOK: None}
        self.paid = paid  # the last funding payment the rules have
        self.known = known  # facts in the log: after a crash some come again
        self.saved_minute = -1
        self.new_signals: list[tuple[str, str, int]] = []  # their page is not saved

    # events -----------------------------------------------------------------------

    def messages(self, found: Iterable[Message]) -> None:
        for conn, msg in found:
            for event in self.rules.message(conn, msg):
                self.event(event)

    def event(self, event: Any) -> None:
        if self.held is not None:
            self.held.append(event)
            return
        if self.rules.missed(event) is not None:
            self.held = [event]
            return
        self.take(event)

    def take(self, event: Any) -> None:
        names: list[str] = []
        for fact in self.rules.take(event):
            if fact["kind"] == "signal":
                # In a rehearsal a buy and a sell of one minute have the same name.
                names.append(fact["id"])
                if (count := names.count(fact["id"])) > 1:
                    fact = fact | {"id": f"{fact['id']}-{count}"}
            self.fact(fact)

    def fact(self, fact: dict[str, Any]) -> None:
        """One line a fact. For a signal a second one: when the first was on the disk."""
        name = name_of(fact)
        if name in self.known:
            return
        self.known.add(name)
        decided = self.clock.now()
        written = self.log.write(**fact)
        if fact["kind"] != "signal":
            return
        self.new_signals.append((fact["id"], fact["coin"], fact["d"]))
        if decided < fact["d"]:
            self.clock_wrong()  # decided before the pattern was complete: impossible
        old = decided - fact["d"] > TIMELY_MS
        missed = self.catching_up and old
        known = self.clock.known and not missed
        self.log.write(
            "published",
            id=fact["id"],
            event=fact["event"],
            flag=fact["flag"],
            d=fact["d"],
            input_ready_at=self.received[TRADES],
            decided_at=decided if self.clock.known else None,
            published_at=written if known else None,
            not_alerted=missed,
            clock_difference_ms=self.clock.offset,
            clock_checked_at=self.clock.checked_at,
            fact=fact,
        )

    def clock_wrong(self) -> None:
        """Every signal published on the same answer of the exchange's time loses its
        time: the log keeps the line, and this one says that it was wrong."""
        rested = self.clock.doubt()
        if rested is not None:
            self.log.write("clock_wrong", clock_checked_at=rested)

    # missed minutes ---------------------------------------------------------------

    def _hole(self) -> tuple[int, int] | None:
        """Whole minutes from the first to the last lost trade among the events held,
        once the last of these minutes is over."""
        gaps = [gap for one in self.held or [] if (gap := self.rules.missed(one))]
        if not gaps:
            return None
        start = min(since for since, _ in gaps) // MINUTE_MS * MINUTE_MS
        end = max(until for _, until in gaps) // MINUTE_MS * MINUTE_MS + MINUTE_MS
        if self.rules.fresh:
            if self.lead is None:
                return None
            start = self.lead["minutes_from"]
        clocks = (self.rules.clock_of(one) for one in self.held or [])
        if not any(at is not None and at >= end for at in clocks):
            return None
        return None if self.clock.now() < end + CANDLE_ROOM_MS else (start, end)

    async def fill(self) -> None:
        """Public 1m candles for the minutes a trade gap touches. If they do not come,
        the gap stays a gap; only the very first start waits until it has them."""
        hole = self._hole()
        if hole is None:
            return
        candles: list[dict[str, Any]] | None = None
        for wait in FILL_WAITS:
            if wait:
                await self.sleep(wait)
            try:
                candles = await day_files.candles(
                    self.requests, self.coin, "1m", MINUTE_MS, *hole
                )
                break
            except RequestFailed as exc:
                self.log.write("fill_failed", coin=self.coin, reason=str(exc))
        if candles is None and self.rules.fresh:
            return
        if self._hole() != hole:
            return  # another hole came meanwhile: all of them together, next time
        held, self.held = self.held or [], None
        self.log.write(
            "filled",
            coin=self.coin,
            since=hole[0],
            until=hole[1],
            candles=len(candles or []),
        )
        self.catching_up = True
        try:
            for event in list(self.rules.refill(candles or [], held)):
                self.take(event)
        finally:
            self.catching_up = False

    # what else the rules ask for --------------------------------------------------

    async def supply(self) -> None:
        """4h candles and BTC's daily closes that the rules miss, once they are over. A
        4h candle that the exchange does not give keeps nothing else from coming."""
        now = self.clock.now()
        wanted = self.rules.wanted(now)
        if self.rules.fresh and self.lead is None:
            self.lead = wanted
        four, not_given = day_files.FOUR_MS, []
        over = now - CANDLE_ROOM_MS
        starts = [at for at in wanted["candles_4h"] if at + four <= over]
        for start, end in stretches(starts, four):
            found = await day_files.given(
                self.requests, self.coin, "4h", four, start, end
            )
            for candle in found.values():
                self.take(self.rules.candle_4h(candle))
                self.candle_taken(candle["start"])
            not_given += [at for at in range(start, end, four) if at not in found]
        days = [day_files.start_of(date.fromisoformat(d)) for d in wanted["btc_closes"]]
        days = [at for at in days if at + DAY_MS <= over]
        for start, end in stretches(days, DAY_MS):
            for candle in await day_files.candles(
                self.requests, day_files.BTC, "1d", DAY_MS, start, end
            ):
                day = datetime.fromtimestamp(candle["start"] / 1000, UTC).date()
                self.take(self.rules.btc_close(day.isoformat(), candle["close"]))
        if not_given:
            raise day_files.NotGiven(day_files.missing(self.coin, "4h", not_given[0]))

    def candle_taken(self, start: int) -> None:
        """For the daily check: did the live program have this public candle at a
        signal? Not for those of the lead-in, which are in the check's own file."""
        lead_in_ends = day_files.start_of(self.run.first - timedelta(days=1))
        if start >= lead_in_ends:
            at = self.clock.now() if self.clock.known else None
            self.log.write("candle_taken", coin=self.coin, start=start, taken_at=at)

    async def payments(self) -> None:
        """New funding payments, as the exchange's public list shows them."""
        now = self.clock.now()
        try:
            found = await day_files.payments(
                self.requests, self.coin, self.paid + 1, now
            )
        except RequestFailed:
            return  # none yet, or not now: asked again
        for payment in found:
            self.paid = payment["at"]
            self.take(self.rules.funding(payment))

    # state and health -------------------------------------------------------------

    def save(self, force: bool = False) -> None:
        minute = self.clock.now() // MINUTE_MS
        if self.held is None and (force or minute != self.saved_minute):
            self.saved_minute = minute
            body = {"paid": self.paid, "rules": self.rules.save()}
            self.log.save_state(self.coin, self.run.name, json.dumps(body))

    def lost_since(self, merger: Merger, feed: Feed, now: int) -> dict[str, Any]:
        found = {}
        for stream in (TRADES, BOOK):
            last = self.received[stream]
            quiet = last is None or now - last > SILENT_MS or not feed.up[stream]
            if stream == BOOK and merger.needs_picture:
                quiet = True
            found[stream] = {"lost_since": (last or now) if quiet else None}
        return found


def name_of(fact: Mapping[str, Any]) -> tuple[Any, ...]:
    """What makes a fact one and the same."""
    names = ("kind", "coin", "id", "event", "delay", "stop_kind", "limit")
    more = ("at", "reason") if fact["kind"] not in ("signal", "entry", "exit") else ()
    return tuple(fact.get(name) for name in (*names, *more))


def sent_at(msg: Mapping[str, Any]) -> int:
    """When the exchange sent a message, by its own clock."""
    data = msg["data"]
    return max((at for name in "ET" if type(at := data.get(name)) is int), default=0)


def stretches(starts: Sequence[int], step: int) -> list[tuple[int, int]]:
    """Neighbours together, so that one question answers many."""
    found: list[tuple[int, int]] = []
    for start in sorted(set(starts)):
        if found and found[-1][1] == start:
            found[-1] = (found[-1][0], start + step)
        else:
            found.append((start, start + step))
    return found


# ---- the program -----------------------------------------------------------------


class Program:
    def __init__(
        self,
        root: Path,
        rules: Rules,
        run: Run,
        *,
        clock: ExchangeClock,
        requests: PublicRequests,
        connect: Any = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.root, self.run, self.clock = root, run, clock
        self.requests, self.sleep = requests, sleep
        self.log = LiveLog(root, clock.now)
        self.log.run = run.name
        self.started = clock.now()
        self.mergers = {coin: Merger(coin) for coin in COINS}
        self.loops: dict[str, CoinLoop] = {}
        before = _health(root)
        self.log.write(
            "started",
            off_since=before.get("updated_at") if before else None,
            rules_sha256=run.rules_sha256,
        )
        known = {
            name_of(line)
            for path in sorted(self.log.folder.glob("*.jsonl"))
            for line in read_lines(path)
            if line is not None and line.get("run") == run.name
        }
        for coin in COINS:
            state, paid = None, self.started
            try:
                saved = self.log.load_state(coin, run.name)
                if saved is not None:
                    body = json.loads(saved)
                    state, paid = body["rules"], body["paid"]
            except StateUnreadable as exc:
                self.log.write("state_unreadable", coin=coin, reason=str(exc))
            self.loops[coin] = CoinLoop(
                coin,
                rules.coin(coin, run, state),
                self.log,
                clock,
                requests,
                sleep,
                run,
                paid,
                known,
            )
        more = {} if connect is None else {"connect": connect}
        self.feed = Feed(
            self.mergers,
            requests,
            clock.now,
            self.give,
            sleep=sleep,
            note=self.note,
            **more,
        )
        self.rules_day: str | None = None
        self.stopped_at: int | None = None
        self.lead_in_problem: str | None = None
        self.not_given: set[str] = set()  # 4h candles, each named once in the log
        self.obey_stop()
        self.levels = Levels(requests)
        # Signal: how often its candles did not come, and when to ask again.
        self.no_page = self.without_page()
        self.no_book = dict.fromkeys(COINS, self.started)
        self.health_at = 0

    def note(self, kind: str, **more: Any) -> None:
        self.log.write(kind, **more)

    def give(self, coin: str, messages: list[Message]) -> None:
        if any(self.clock.ahead(sent_at(msg)) for _, msg in messages):
            self.loops[coin].clock_wrong()
        now = self.clock.now()
        trades = self.loops[coin].received[TRADES] or self.started
        if now - trades > ALONE_MS:
            # The rules' feed keeps the book back until the trades follow. After ten
            # minutes without a trade the book is dropped: it starts anew later.
            if any(conn == CONN[BOOK] for conn, _ in messages):
                self.mergers[coin].disconnected(BOOK)
            messages = [one for one in messages if one[0] == CONN[TRADES]]
        for conn, _ in messages:
            stream = {CONN[TRADES]: TRADES, CONN[BOOK]: BOOK}.get(conn)
            if stream is not None:
                self.loops[coin].received[stream] = now
        self.loops[coin].messages(messages)

    def look_after_books(self) -> None:
        """If the rules' own book did not join, although it seemed to here: again."""
        now = self.clock.now()
        for coin, loop in self.loops.items():
            merger = self.mergers[coin]
            if loop.held is not None or not loop.rules.needs_picture:
                self.no_book[coin] = now
            elif now - self.no_book[coin] > SUPPLY_MS and not merger.needs_picture:
                self.no_book[coin] = now
                merger.disconnected(BOOK)

    # the parts that run beside the feed -------------------------------------------

    async def _every(self, seconds: float, work: Callable[[], Awaitable[None]]) -> None:
        while True:
            try:
                await work()
            except RequestFailed as exc:
                self.log.write("request_failed", reason=str(exc))
            await self.sleep(seconds)

    async def check_clock(self) -> None:
        if not self.clock.due:
            return
        before = (self.clock.checked_at, self.clock.offset)
        known = self.clock.known
        found = await self.clock.check()
        self.log.write("clock", **found)
        if known and found["ok"] and before[1] is not None:
            if abs(found["difference_ms"] - before[1]) > JUMP_MS:
                self.log.write("clock_wrong", clock_checked_at=before[0])

    async def day_rules(self) -> None:
        """The order rules, once a UTC day, before anything is decided on that day."""
        day = datetime.fromtimestamp(self.clock.now() / 1000, UTC).date().isoformat()
        if day == self.rules_day:
            return
        rules = await self.requests.order_rules(COINS)
        self.log.write("order_rules", rules=rules)
        self.rules_day = day
        for coin, loop in self.loops.items():
            loop.take(loop.rules.order_rules(day, rules[coin]))

    async def supplies(self) -> None:
        failed: RequestFailed | None = None
        # Later the averages start afresh after a hole (note 1, B2), by themselves.
        first_start = not day_files.lead_in_of(self.root, self.run.first).exists()
        for loop in self.loops.values():
            try:
                await loop.supply()
            except day_files.NotGiven as exc:
                if loop.rules.fresh and first_start:  # its lead-in must be whole
                    failed = failed or exc
                elif str(exc) not in self.not_given:
                    self.not_given.add(str(exc))
                    self.log.write("candle_not_given", reason=str(exc))
            except RequestFailed as exc:
                failed = failed or exc
            await loop.payments()
        if failed is not None:
            raise failed

    async def day_file(self) -> None:
        now = self.clock.now()
        first = self.run.first - timedelta(days=LEAD_IN_DAYS)
        if (
            not day_files.lead_in_of(self.root, self.run.first).exists()
            and now
            >= day_files.start_of(self.run.first - timedelta(days=1))
            + day_files.SETTLED_MS
        ):
            try:
                await day_files.save_lead_in(
                    self.root, self.requests, COINS, self.run.first
                )
                self.log.write("lead_in_saved")
                self.lead_in_problem = None
            except RequestFailed as exc:  # the day files go on; a person must look
                self.lead_in_problem = str(exc)
                self.log.write("lead_in_failed", reason=str(exc))
        failed: RequestFailed | None = None
        for day in day_files.missing_days(self.root, first, now):
            try:
                await day_files.save_day(self.root, self.requests, COINS, day, self.log)
            except RequestFailed as exc:  # the other days do not wait for this one
                failed = failed or exc
            else:
                self.log.write("exchange_day_saved", day=day.isoformat())
        if failed is not None:
            raise failed

    def obey_stop(self) -> None:
        if self.stopped_at is None and (at := read_stop(self.root)) is not None:
            self.stopped_at = at
            for loop in self.loops.values():
                loop.rules.stop(at)
            self.log.write("stop_read", at=at)

    async def stop_file(self) -> None:
        self.obey_stop()

    def without_page(self) -> dict[tuple[str, str, int], tuple[int, int]]:
        """Signals of this run in the log whose levels are not. A rehearsal has none."""
        if self.run.mode != "RECORD":
            return {}
        signals: dict[str, tuple[str, str, int]] = {}
        for path in sorted(self.log.folder.glob("*.jsonl")):
            for line in read_lines(path):
                if line is None or line.get("run") != self.run.name:
                    continue
                if line["kind"] == "signal":
                    signals[line["id"]] = (line["id"], line["coin"], line["d"])
                elif line["kind"] == "page":
                    signals.pop(line["id"], None)
        return dict.fromkeys(signals.values(), (0, 0))

    async def save_pages(self) -> None:
        """Beside the rules: what the signal's page shows, once, after the alert."""
        if self.run.mode == "RECORD":
            for loop in self.loops.values():
                for one in loop.new_signals:
                    self.no_page.setdefault(one, (0, 0))
                loop.new_signals.clear()
        now = self.clock.now()
        for one, (tries, again) in list(self.no_page.items()):
            name, coin, d = one
            if now < max(d + CANDLE_ROOM_MS, again):
                continue
            last = tries + 1 >= PAGE_TRIES
            page = None
            try:
                found, whole = await self.levels.at(coin, d)
                if whole or last:
                    page = pages.page(found, d)
            except Exception as exc:  # noqa: BLE001 - only shown: the alerts go on
                LOGGER.exception("order_flow_page_failed")
                self.log.write("page_failed", id=name, reason=type(exc).__name__)
            if page is not None:
                self.log.write("page", id=name, d=d, page=page)
            if page is not None or last:
                del self.no_page[one]
            else:
                self.no_page[one] = (tries + 1, now + 2**tries * MINUTE_MS)

    async def fills(self) -> None:
        for loop in self.loops.values():
            await loop.fill()

    async def beat(self) -> None:
        self.feed.poll()
        self.look_after_books()
        for loop in self.loops.values():
            loop.save()
        now = self.clock.now()
        if now - self.health_at >= HEALTH_MS or now < self.health_at:
            self.health_at = now
            self.log.health(self.health("RUNNING"))

    def health(self, state: str) -> dict[str, Any]:
        now = self.clock.now()
        messages = [at for at in self.feed.last_message.values() if at is not None]
        # The rehearsal shows no direction, no price and no result, live either.
        shown = self.run.mode == "RECORD"
        return {
            "state": state,
            "wall_at": self.clock.wall(),
            "updated_at": now,
            "running_since": self.started,
            "lead_in_problem": self.lead_in_problem,
            "last_message_at": max(messages, default=None),
            "clock_difference_ms": self.clock.offset,
            "clock_checked_at": self.clock.checked_at,
            "coins": {
                coin: loop.lost_since(self.mergers[coin], self.feed, now)
                for coin, loop in self.loops.items()
            },
            "open_trades": [
                trade
                for loop in self.loops.values()
                for trade in loop.rules.open_trades()
            ]
            if shown
            else [],
        }

    def finished(self) -> bool:
        """After the last day, once every trade has ended and the public figures of the
        days it needed are saved (the last trades end on the day after)."""
        now, until = self.clock.now(), self.run.until
        if self.stopped_at is not None:
            stopped = datetime.fromtimestamp(self.stopped_at / 1000, UTC).date()
            until = min(until, stopped + timedelta(days=1))
        after = until + timedelta(days=1)
        if now < day_files.start_of(after) + day_files.SETTLED_MS:
            return False
        if any(loop.rules.open_trades() for loop in self.loops.values()):
            return False
        first = self.run.first - timedelta(days=LEAD_IN_DAYS)
        return not any(
            day < after for day in day_files.missing_days(self.root, first, now)
        )

    async def prepare(self) -> None:
        """What the rules need before the first decision. While it does not come, the
        health file says that the program waits and for what."""
        said = ""
        while True:
            try:
                await self.day_rules()
                await self.supplies()
                return
            except RequestFailed as exc:
                if str(exc) != said:
                    said = str(exc)
                    self.log.write("request_failed", reason=said)
                self.log.health(self.health("WAITING") | {"waiting_for": said})
                await self.sleep(5)

    async def go(self) -> None:
        await self.prepare()
        work = [
            self.feed.run(),
            self._every(TICK_SECONDS, self.beat),
            self._every(1, self.fills),
            self._every(5, self.stop_file),
            self._every(15, self.save_pages),
            self._every(5, self.check_clock),
            self._every(5, self.day_rules),
            self._every(SUPPLY_MS / 1000, self.supplies),
            self._every(300, self.day_file),
        ]
        tasks = [asyncio.create_task(one) for one in work]
        try:
            while not self.finished():
                ended, _ = await asyncio.wait(
                    tasks, timeout=1, return_when=asyncio.FIRST_COMPLETED
                )
                for task in ended:
                    task.result()  # none ends by itself: this raises
                    raise RuntimeError("a part of the program ended")
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            with suppress(OSError):
                for loop in self.loops.values():
                    loop.save(force=True)
                self.log.write("stopped")


def _health(root: Path) -> dict[str, Any] | None:
    try:
        body = json.loads((root / LIVE / HEALTH).read_text("utf-8"))
        return body if isinstance(body, dict) else None
    except (OSError, ValueError):
        return None
