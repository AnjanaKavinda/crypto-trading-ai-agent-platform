"""Order-flow paper record: the check of one UTC day from the recorder's files.

It replays the saved raw messages of BTC and ETH through the same feed and engine as
the live program, carries the whole state from the day before, and writes one folder
that never changes again:

- ``rows.jsonl``: every fact of the day; ``minutes.jsonl.gz``: the minute figures;
- ``around.jsonl.gz``: the trades and book states around signals, entries and ends;
- ``state.json.gz``: where the engines stand; ``accounts.json``;
- ``manifest.json``: the sha256 of each, of every raw file read, and of the manifest
  of the day before. The first folder is the lead-in day.

It asks the network for nothing. What the exchange publishes (order rules, payments,
4h candles, BTC's close) comes from ``exchange/<day>.json``. A raw file that is missing
or not what the recorder's manifest says stops the check, unless the operator says that
it is lost; then its hours are a named data fault.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from array import array
from bisect import bisect_left
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.recorder.summaries import (
    SCALE,
    _file_sha256,
    _market_entries,
    manifest_entries,
)
from trading_platform_api.research import flow_paper_accounts as ledgers
from trading_platform_api.research import flow_paper_table as table
from trading_platform_api.research.flow_paper_book import ASKS, BIDS, View
from trading_platform_api.research.flow_paper_engine import Engine, Fact, Settings
from trading_platform_api.research.flow_paper_events import (
    COINS,
    DAY,
    FOUR_HOURS,
    MINUTE,
    SECOND,
    TRADES,
    BtcClose,
    Candle4h,
    Clock,
    Event,
    Funding,
    Gap,
    OrderRules,
    Trade,
)
from trading_platform_api.research.flow_paper_feed import Feed
from trading_platform_api.research.flow_paper_rules import (
    OF2,
    OF3,
    SELL,
    SWING,
    UNKNOWN,
    text,
)
from trading_platform_api.research.flow_paper_trades import BY_HAND, ENTERED
from trading_platform_api.research.long_run import write_whole
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
HOUR = 60 * MINUTE
FORMAT = "order-flow-paper-check-day-v1"
CHECK, EXCHANGE, LIVE = "check", "exchange", "live"
FINAL = "final-table"  # in CHECK
UNCERTAIN_DAYS = "days_with_payment_interval_not_certain"
KEEP_RAW = "keep-raw.json"  # in CHECK: raw days that nobody may delete yet
LOOKS = "repair-looks.jsonl"  # in CHECK: each look for a repair that gave no answer
LEAD_IN = "lead-in-{}.json"  # the first day of the record
MONTH, NOW = "month.json", "now.json"
ROWS, MINUTES, AROUND = "rows.jsonl", "minutes.jsonl.gz", "around.jsonl.gz"
STATE, ACCOUNTS, MANIFEST = "state.json.gz", "accounts.json", "manifest.json"
PROTECTED = (("2026-12-14", "2026-12-23"), ("2027-01-04", "2027-01-10"))
PILOT_DAYS = tuple(
    f"{year}-{month}-01" for year in (2025, 2026) for month in ("01", "04", "07", "10")
)
REHEARSAL, RECORD = "REHEARSAL", "RECORD"
PARTS = ("trades", "book", BIDS, ASKS)
MOST_LOST = D("0.10")
KEEP_BEFORE, KEEP_AFTER = 60 * SECOND, 15 * SECOND
AFTER_SIGNAL = (BY_HAND + 15) * SECOND
PUBLISHED_WITHIN = 30 * SECOND
PAID_AT = (0, 8, 16)  # the regular hours, unless the exchange's list says more
PAID_WITHIN = 60 * SECOND

IN_TIME, LATE, NOT_ALERTED, CHANGED, TIME_UNKNOWN = (
    "published within 30 seconds",
    "late",
    "not alerted",
    "changed",
    "time not known",
)


def name_of(day: int) -> str:
    return datetime.fromtimestamp(day / 1000, UTC).strftime("%Y-%m-%d")


def start_of(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


def dumps(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def is_protected(day: int) -> bool:
    """Days that this record never opens (section 7): the recorder's raw days of the
    pilot's follow-up, and the pilot's own free days."""
    name = name_of(day)
    return any(first <= name <= last for first, last in PROTECTED) or name in PILOT_DAYS


def packed(lines: Iterable[Any]) -> bytes:
    body = "".join(dumps(line) + "\n" for line in lines).encode()
    return gzip.compress(body, 6, mtime=0)


# ---- the raw files ---------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    """The verified copy of the recorder's raw days, in the recorder's own layout."""

    root: Path

    def files(self, day: str, lost: Sequence[str]) -> tuple[list[Any], list[str]]:
        """The day's futures files that are what the manifest says, and the others.
        A file that is not in order stops the check unless it is named as lost."""
        entries = _market_entries(manifest_entries(self.root, day), "usdm")
        if not entries:
            raise ReadOnlyError(f"NO_RAW_DAY: {day} has no manifest in the copy")
        good, bad = [], []
        for entry in entries:
            path = self.root / entry["file"]
            if path.is_file() and _file_sha256(path) == entry["sha256"]:
                good.append(entry)
            else:
                bad.append(entry["file"])
        unnamed = [name for name in bad if name not in lost]
        if unnamed:
            raise ReadOnlyError(
                f"RAW_FILE_NOT_IN_ORDER: {', '.join(unnamed)}. If it is lost for good,"
                " name it with --lost"
            )
        return good, bad

    def messages(self, entries: Iterable[Any]) -> Iterator[tuple[str, dict[str, Any]]]:
        marks = tuple(f'"{coin}"' for coin in COINS)
        books = tuple(f'"{coin.lower()}@depthSnapshot"' for coin in COINS)
        for entry in entries:
            with gzip.open(self.root / entry["file"], "rt", encoding="utf-8") as lines:
                for line in lines:
                    if "@markPrice" in line or "@forceOrder" in line:
                        continue
                    if not any(mark in line for mark in (*marks, *books)):
                        continue
                    try:
                        record = json.loads(line)
                        yield record["conn"], record["msg"]
                    except (ValueError, KeyError, TypeError):
                        continue  # its number is missing: the hole shows itself


def millis(moment: str) -> int:
    found = datetime.fromisoformat(moment.replace("Z", "+00:00"))
    return int(found.timestamp() * 1000)


# ---- what the exchange publishes ----------------------------------------------------


Late = tuple[int, Candle4h]  # known from this moment on


@dataclass
class Public:
    """The figures of the public daily files that a day's check needs."""

    rules: dict[str, list[tuple[int, OrderRules]]]
    funding: dict[str, list[Funding]]
    candles: dict[str, dict[int, Candle4h]]
    closes: list[BtcClose]
    # the day's own file: candles that came late, with the moment they became known
    late: dict[str, list[Late]] = field(
        default_factory=lambda: {coin: [] for coin in COINS}
    )
    not_given: list[dict[str, Any]] = field(default_factory=list)
    interval_not_certain: list[str] = field(default_factory=list)


def read_json(path: Path, what: str) -> dict[str, Any]:
    if not path.is_file():
        raise ReadOnlyError(f"NOT_READY: {what} is not here yet")
    try:
        found = json.loads(path.read_text("utf-8"))
    except ValueError:
        raise ReadOnlyError(f"WRONG_FILE: {what} cannot be read") from None
    if not isinstance(found, dict):
        raise ReadOnlyError(f"WRONG_FILE: {what} cannot be read")
    return found


def _candle(row: Mapping[str, Any]) -> Candle4h:
    return Candle4h(int(row["start"]), D(row["high"]), D(row["low"]), D(row["close"]))


def _rules(day: str, row: Mapping[str, Any]) -> OrderRules:
    """Our orders would be market orders: the coarser of both rules holds."""
    return OrderRules(
        day,
        D(row["tick"]),
        max(D(row["lot"]), D(row["market_lot"])),
        max(D(row["smallest_quantity"]), D(row["market_smallest_quantity"])),
        D(row["smallest_order_usdt"]),
    )


def _payments(
    day: int, coin: str, body: Mapping[str, Any]
) -> tuple[list[Funding], bool]:
    """The day's payments, and whether its regular times are certain. A regular one
    that is not there, or has no rate or mark price, makes the day wait."""
    paid = []
    for row in body["funding"]:
        if row["coin"] == coin and day <= int(row["at"]) < day + DAY:
            one = Funding(int(row["at"]), D(row["rate"]), D(row["mark"]))
            if not (one.rate.is_finite() and one.mark.is_finite() and one.mark > 0):
                raise ValueError
            paid.append(one)
    paid.sort(key=lambda one: one.at)
    every = body["funding_interval_hours"][coin]  # null: not in the exchange's list
    if every is not None and (type(every) is not int or every not in (1, 2, 4, 8)):
        raise ValueError
    hours = set(PAID_AT)
    late = int(body["funding_interval_asked_at"]) > day + 2 * DAY
    if every is not None and not late:  # asked later, it may be another day's
        hours |= set(range(0, 24, every))
    there = {
        (one.at - day) // HOUR for one in paid if (one.at - day) % HOUR <= PAID_WITHIN
    }
    if lacking := sorted(hours - there):
        raise ReadOnlyError(
            f"NOT_READY: {EXCHANGE}/{name_of(day)}.json lacks the payment of {coin} at"
            f" {lacking[0]:02}:00 UTC"
        )
    return paid, not late and len(paid) == len(hours)


def _candles(day: int, rows: Sequence[Mapping[str, Any]]) -> list[Candle4h]:
    """Six rows; one that the exchange did not give is marked as missing."""
    if [int(row["start"]) for row in rows] != list(range(day, day + DAY, FOUR_HOURS)):
        raise ValueError
    return [_candle(row) for row in rows if row.get("missing") is not True]


def read_public(folder: Path, days: Sequence[int]) -> Public:
    """``days``: the day before and the day itself; the payments of the day must have
    been asked for after its end."""
    public = Public(
        {coin: [] for coin in COINS},
        {coin: [] for coin in COINS},
        {coin: {} for coin in COINS},
        [],
    )
    for day in days:
        name = name_of(day)
        what = f"{EXCHANGE}/{name}.json"
        body = read_json(folder / f"{name}.json", what)
        try:
            if body["day"] != name or int(body["funding_asked_at"]) < day + DAY:
                raise ValueError
            asked = body["order_rules"]
            for coin in COINS:
                if asked is not None:
                    rules = int(asked["asked_at"]), _rules(name, asked[coin])
                    public.rules[coin].append(rules)
                candles = _candles(day, body["candles_4h"][coin])
                public.candles[coin] |= {c.start: c for c in candles}
                paid, certain = _payments(day, coin, body)
                public.funding[coin] += paid
                if day != days[-1]:
                    continue
                if not certain:
                    public.interval_not_certain.append(coin)
                public.not_given += [
                    {"coin": coin, "start": start}
                    for start in range(day, day + DAY, FOUR_HOURS)
                    if start not in public.candles[coin]
                ]
                public.late[coin] = [
                    (int(row["known_at"]), _candle(row))
                    for row in body.get("late_candles_4h", {}).get(coin, ())
                ]
            public.closes.append(BtcClose(name, D(body["btc_close"])))
        except (KeyError, TypeError, ValueError, ArithmeticError):
            raise ReadOnlyError(f"WRONG_FILE: {what} is not whole") from None
    return public


# ---- one coin through one day ---------------------------------------------------------


def _minute_of(event: str) -> int:
    """The last part of an event's name, 20270210T0140Z."""
    found = datetime.strptime(event.rsplit("-", 1)[1], "%Y%m%dT%H%MZ")
    return int(found.replace(tzinfo=UTC).timestamp() * 1000)


def _next_second(at: int) -> int:
    return at - at % SECOND + SECOND


@dataclass
class Kept:
    """The trades and book states that stay when the raw files are gone."""

    coin: str
    lines: list[dict[str, Any]] = field(default_factory=list)
    recent: deque[Trade] = field(default_factory=deque)
    until: int = -1
    last: int = -1

    def trade(self, trade: Trade) -> None:
        self.recent.append(trade)
        while self.recent[0].at < trade.at - KEEP_BEFORE:
            self.recent.popleft()
        if trade.at <= self.until:
            self._keep()

    def _keep(self) -> None:
        for one in self.recent:
            if one.id > self.last:
                self.last = one.id
                row = [one.id, one.at, str(one.price), str(one.quantity)]
                self.lines.append(
                    {"coin": self.coin, "trade": [*row, one.buyer_rested]}
                )

    def look(self, at: int, what: str, view: View | str) -> None:
        after = KEEP_AFTER if " " in what else AFTER_SIGNAL
        self.until = max(self.until, at + after)
        self._keep()
        state: dict[str, Any] = {"coin": self.coin, "book": what, "at": at}
        if isinstance(view, View):
            state |= {"of": view.at, BIDS: view.levels(BIDS), ASKS: view.levels(ASKS)}
        else:
            state["not_known"] = view
        self.lines.append(state)


class Follower:
    """Hands one coin's events to the engine, puts the public figures in at their
    time, and counts what was lost, in seconds."""

    def __init__(
        self,
        engine: Engine,
        public: Public,
        day: int,
        late: Iterable[Late] = (),
        replaced: list[int] | None = None,
    ) -> None:
        coin = engine.coin
        self.late = deque(sorted([*late, *public.late[coin]], key=lambda one: one[0]))
        # starts of the exchange's own candles that took the place of ours
        self.replaced = [] if replaced is None else replaced
        self.engine, self.public = engine, public
        since = day if engine.clock is None else engine.clock
        self.payments = deque(p for p in public.funding[coin] if p.at >= since)
        # an engine without a clock takes older ones too: they are known already
        self.rules = deque(
            r for r in public.rules[coin] if r[0] >= since or engine.clock is None
        )
        self.rules_since: int | None = None  # set if the first ones came here
        self.facts: list[Fact] = []
        self.minutes: list[dict[str, Any]] = []
        self.kept = Kept(coin)
        engine.look = self.kept.look
        self.times, self.prices = array("q"), array("q")  # prices in 1e-8 USDT
        self.first_price = engine.last_trade
        self.lost: dict[int, dict[str, int]] = {}  # by day
        self.holes: list[dict[str, Any]] = []
        stands = engine.resume()
        known = [m for m in (stands["trade_at"], stands["change_at"]) if m is not None]
        # the next second to look at; the day before looked at those up to its end
        self.second = _next_second(max(known)) if known else 0
        self.lost_to = self.second - SECOND

    def _lose(self, at: int, part: str) -> None:
        """The second that ends at ``at``."""
        day = (at - 1) - (at - 1) % DAY
        parts = self.lost.setdefault(day, dict.fromkeys(PARTS, 0))
        parts[part] += 1

    def _seconds(self, until: int) -> None:
        while self.second <= until:
            view = self.engine.book.before(self.second)
            if isinstance(view, View):
                for side in (BIDS, ASKS):
                    if not view.band_known(side):
                        self._lose(self.second, side)
            else:
                for part in ("book", BIDS, ASKS):
                    self._lose(self.second, part)
            self.second += SECOND

    def _gap(self, gap: Gap) -> None:
        self.holes.append(
            {
                "coin": self.engine.coin,
                "stream": gap.stream,
                "since": gap.since,
                "until": gap.until,
                "reason": gap.reason,
            }
        )
        if gap.stream == TRADES:
            first = max(_next_second(gap.since), self.lost_to + SECOND)
            last = _next_second(gap.until)
            for at in range(first, last + 1, SECOND):
                self._lose(at, "trades")
            self.lost_to = max(self.lost_to, last)

    def take(self, event: Event) -> None:
        engine = self.engine
        at = getattr(event, "at", 0)
        self.second = self.second or _next_second(at)
        self._seconds(at)
        while self.rules and self.rules[0][0] <= at:
            asked, rules = self.rules.popleft()
            if engine.order_rules is None:
                self.rules_since = asked
            engine.take(rules)
        while self.payments and self.payments[0].at <= at:
            self.facts += engine.take(self.payments.popleft())
        given = False
        while self.late and self.late[0][0] <= at:
            engine.take(self.late.popleft()[1])
            given = True
        if isinstance(event, Gap):
            self._gap(event)
        elif isinstance(event, Trade):
            self.kept.trade(event)
            self.times.append(event.at)
            self.prices.append(int(event.price * SCALE))
        elif isinstance(event, Clock):
            wanted = engine.rules.candles.missing(event.at - 1)
            if event.at % FOUR_HOURS == 0 and engine.clock is not None:
                wanted.append(event.at - FOUR_HOURS)  # used only if ours is not whole
            for start in wanted:
                if start in self.public.candles[engine.coin]:
                    engine.take(self.public.candles[engine.coin][start])
                    given = True
        found = engine.take(event)
        if given:
            self._note_replaced()
        self.facts += [self._with_replaced(fact) for fact in found]
        if isinstance(event, Clock):
            minute = engine.rules.minutes[-1]
            self.minutes.append(
                {
                    "coin": engine.coin,
                    "start": minute.start,
                    "state": minute.state,
                    "high": text(minute.high),
                    "low": text(minute.low),
                    "close": text(minute.close),
                    "buying": text(minute.buying),
                    "selling": text(minute.selling),
                    BIDS: text(minute.bids),
                    ASKS: text(minute.asks),
                    "book": minute.book,
                }
            )

    def _note_replaced(self) -> None:
        candles, own = self.engine.rules.candles, self.engine.settings.start - DAY
        for one in (*candles.last, *candles.waiting.values()):
            if one.public and one.start >= own and one.start not in self.replaced:
                self.replaced.append(one.start)  # before ``own`` it is the lead-in

    def _with_replaced(self, fact: Fact) -> Fact:
        """How far a signal rests on such candles (readings note 1, A1)."""
        if fact["kind"] != "signal":
            return fact
        d, first = fact["d"], self.engine.rules.candles.first or 0
        known = [at for at in sorted(self.replaced) if at + FOUR_HOURS <= d]
        more = {"replacement_candles_in_averages": sum(at >= first for at in known)}
        if fact["strategy"] != OF2:
            return {**fact, **more}
        a = _minute_of(fact["event"])
        since = a - a % FOUR_HOURS - SWING * FOUR_HOURS
        return {**fact, **more, "replacement_candles": [k for k in known if k >= since]}

    def price_before(self, at: int) -> Decimal | None:
        place = bisect_left(self.times, at)
        if place:
            return D(self.prices[place - 1]) / SCALE
        return None if self.first_price is None else self.first_price.price


# ---- the whole day --------------------------------------------------------------------


@dataclass
class Carried:
    """What a day hands to the next one."""

    engines: dict[str, Engine]
    lost: dict[str, dict[str, int]]  # this month so far, by coin and part
    due: int  # seconds of this month so far that belong to the record
    ended: list[dict[str, Any]]  # parts that ended for lost data
    manifest: str  # sha256 of the day's manifest
    late: dict[str, list[Late]] = field(  # known only after the last checked moment
        default_factory=lambda: {coin: [] for coin in COINS}
    )
    replaced: dict[str, list[int]] = field(
        default_factory=lambda: {coin: [] for coin in COINS}
    )


def fresh(settings: Settings, lead: Mapping[str, Any], public: Public) -> Carried:
    """The engines before the lead-in day, with 150 days of public 4h candles and
    BTC's daily closes."""
    engines = {coin: Engine(coin, settings) for coin in COINS}
    try:
        for coin, engine in engines.items():
            for row in lead["candles_4h"][coin]:
                engine.take(_candle(row))
            for row in lead["btc_closes"]:
                engine.take(BtcClose(row["day"], D(row["close"])))
    except (KeyError, TypeError, ValueError, ArithmeticError):
        raise ReadOnlyError("WRONG_FILE: the lead-in file is not whole") from None
    nothing = {coin: dict.fromkeys(PARTS, 0) for coin in COINS}
    return Carried(engines, nothing, 0, [], "")


def _first_of_month(day: int) -> bool:
    return name_of(day).endswith("-01")


def judge_month(carried: Carried, day: int) -> list[Fact]:
    """At a month's end: a part of which more than 10% of the seconds were lost ends
    there, for that coin."""
    found: list[Fact] = []
    known = {(one["coin"], one["part"]) for one in carried.ended}
    for coin, parts in carried.lost.items():
        for part, seconds in parts.items():
            if carried.due and D(seconds) / carried.due > MOST_LOST:
                if (coin, part) not in known:
                    found.append(
                        {
                            "kind": "part_ended",
                            "coin": coin,
                            "at": day,
                            "part": part,
                            "lost_seconds": seconds,
                            "due_seconds": carried.due,
                        }
                    )
    return found


def apply_ended(fact: Fact, ended: Sequence[Mapping[str, Any]]) -> Fact:
    """Trades or book ended: the coin's signals stay listed and nothing takes them.
    Only a side's band ended: OF3's flag on that side is not known any more."""
    if fact["kind"] != "signal":
        return fact
    parts = {
        one["part"]
        for one in ended
        if one["coin"] == fact["coin"] and one["at"] <= fact["d"]
    }
    if parts & {"trades", "book"}:
        return {**fact, "ended_for_lost_data": True}
    band = BIDS if fact.get("side", SELL) == SELL else ASKS
    if fact["strategy"] == OF3 and band in parts and "side" in fact:
        changed = [
            {**part, "state": UNKNOWN, "reason": "ENDED_FOR_LOST_DATA"}
            if part["name"] == "thin"
            else part
            for part in fact["parts"]
        ]
        return {**fact, "parts": changed, "flag": UNKNOWN}
    return fact


@dataclass
class Checked:
    day: str
    facts: list[Fact]
    minutes: list[dict[str, Any]]
    around: list[dict[str, Any]]
    health: dict[str, Any]
    carried: Carried


def replay(
    day: int,
    carried: Carried,
    messages: Iterable[tuple[str, dict[str, Any]]],
    public: Public,
    say: Callable[[str], None] = lambda _: None,
) -> Checked:
    """All messages of the day through both engines. The day ends at the last moment
    that both streams have passed; the next day goes on from exactly there."""
    engines, settings = carried.engines, carried.engines[COINS[0]].settings
    facts: list[Fact] = []
    first_real = day >= settings.start
    feeds, followers, clocks = {}, {}, {}
    for coin, engine in engines.items():
        feeds[coin] = Feed(coin, patience_ms=None, resume=engine.resume())
        followers[coin] = Follower(
            engine, public, day, carried.late[coin], carried.replaced[coin]
        )
        clocks[coin] = engine.clock
    for close in public.closes:
        if close.day != name_of(day):
            for engine in engines.values():
                engine.take(close)
    for number, (conn, msg) in enumerate(messages):
        if number % 1_000_000 == 0:
            say(f"{name_of(day)}: {number:,} messages")
        for coin, feed in feeds.items():
            for event in feed.message(conn, msg):
                followers[coin].take(event)
    for coin, feed in feeds.items():
        for event in feed.finish():
            followers[coin].take(event)
    for coin, follower in followers.items():
        carried.late[coin] = list(follower.late)
        facts += [apply_ended(one, carried.ended) for one in follower.facts]
    if not settings.rehearsal:
        facts += _marks(day, settings, facts, followers)
    if first_real:
        facts += _count_lost(day, settings, carried, followers)
    health = {
        coin: {
            "clock_from": clocks[coin],
            "clock_to": follower.engine.clock,
            "last_trade_at": feeds[coin].trade_at,
            "last_book_change_at": feeds[coin].change_at,
            "times_that_went_back": feeds[coin].backwards,
            "lost_seconds": _summed(follower.lost),
            "minutes": len(follower.minutes),
            "minutes_lost": sum(1 for m in follower.minutes if m["state"] == "lost"),
        }
        for coin, follower in followers.items()
    }
    holes = [hole for follower in followers.values() for hole in follower.holes]
    return Checked(
        name_of(day),
        sorted(facts, key=lambda one: (one["at"], one["kind"] != "signal")),
        [minute for follower in followers.values() for minute in follower.minutes],
        [line for follower in followers.values() for line in follower.kept.lines],
        {
            "coins": health,
            "holes": holes,
            "candles_4h_not_given": public.not_given,
            "payment_interval_not_certain": public.interval_not_certain,
            "first_order_rules_at": {
                coin: follower.rules_since for coin, follower in followers.items()
            },
        },
        carried,
    )


def _count_lost(
    day: int, settings: Settings, carried: Carried, followers: Mapping[str, Follower]
) -> list[Fact]:
    """Seconds lost before the midnight that began this day belong to the day before.
    On the first of a month, which holds no signal, the old month is judged."""
    found: list[Fact] = []
    for before in (True, False):
        for coin, follower in followers.items():
            for of, lost in follower.lost.items():
                if (of < day) == before and of >= settings.start:
                    for part, seconds in lost.items():
                        carried.lost[coin][part] += seconds
        if before and _first_of_month(day) and day > settings.start:
            found = judge_month(carried, day)
            carried.ended += [dict(one) for one in found]
            carried.due = 0
            carried.lost = {coin: dict.fromkeys(PARTS, 0) for coin in COINS}
    carried.due += DAY // SECOND
    return found


def _summed(lost: Mapping[int, Mapping[str, int]]) -> dict[str, int]:
    return {part: sum(one[part] for one in lost.values()) for part in PARTS}


def _marks(
    day: int,
    settings: Settings,
    facts: Sequence[Fact],
    followers: Mapping[str, Follower],
) -> list[Fact]:
    """Both coins' last prices strictly before each entry by hand and before the
    midnight that began this day: what the accounts are valued with."""
    moments = {
        int(one["at"])
        for one in facts
        if one["kind"] == "entry"
        and one["delay"] == BY_HAND
        and one["state"] == ENTERED
    }
    found: list[Fact] = []
    midnights = {day} if day > settings.start else set()
    for at in sorted(moments | midnights):
        prices = {coin: text(f.price_before(at)) for coin, f in followers.items()}
        found.append(
            {
                "kind": "mark",
                "coin": "",
                "at": at,
                "prices": prices,
                "day_end": at in midnights,
            }
        )
    return found


# ---- the live program's log ------------------------------------------------------------


WRONG_CLOCK = "clock_wrong"
CANDLE_TAKEN = "candle_taken"
YES, NO, NOT_KNOWN = "yes", "no", "not known"


def run_name(settings: Settings) -> str:
    """What the live program writes on each line: a new try is another run."""
    mode = REHEARSAL if settings.rehearsal else RECORD
    return f"{mode} {name_of(settings.start)}"


def _live_lines(folder: Path, days: Iterable[int], name: str) -> list[dict[str, Any]]:
    """The log of this run: a rehearsal's lines never count for the record."""
    lines = []
    for day in days:
        path = folder / f"{name_of(day)}.jsonl"
        if not path.is_file():
            continue
        for line in path.read_text("utf-8").splitlines():
            try:
                found = json.loads(line)
            except ValueError:
                continue  # a line that the power cut: it says nothing
            if not isinstance(found, dict) or found.get("run") != name:
                continue
            other = found.get("kind") in (WRONG_CLOCK, CANDLE_TAKEN)
            if isinstance(found.get("id"), str) or other:
                lines.append(found)
    return lines


def _live_near(
    folder: Path, day: int, name: str, facts: Iterable[Fact]
) -> list[dict[str, Any]]:
    """The log around a day; further back only for the candles that a signal used."""
    seen = _live_lines(folder, (day - DAY, day, day + DAY), name)
    if any(fact.get("replacement_candles") for fact in facts):
        weeks = range(day - 9 * DAY, day - DAY, DAY)  # 42 candles and a day more
        older = _live_lines(folder, weeks, name)
        seen = [x for x in older if x.get("kind") == CANDLE_TAKEN] + seen
    return seen


def _had_candles(
    fact: Fact, line: Mapping[str, Any] | None, live: Sequence[Mapping[str, Any]]
) -> str | None:
    """Whether the live program had the replacement candles at D. It has all it needs
    if it found the signal itself; without a word in its log nobody knows. ``None``:
    the signal used none."""
    used = fact.get("replacement_candles")
    if not used:
        return None
    if line is not None and line["id"] == fact["id"]:
        return YES
    first: dict[int, int | None] = {}  # ``None``: the clock was not compared
    for one in live:
        if one.get("kind") == CANDLE_TAKEN and one.get("coin") == fact["coin"]:
            first.setdefault(one["start"], one["taken_at"])
    times = [first.get(start) for start in used]
    if any(at is not None and at > fact["d"] for at in times):
        return NO
    return NOT_KNOWN if None in times else YES


def alerts(
    checked: Checked, live: Sequence[Mapping[str, Any]], ranges: Mapping[str, Any]
) -> list[Fact]:
    """The one alert state of each signal, and what only the live program found. The
    first line on a thing stands."""
    signals: dict[str, Mapping[str, Any]] = {}
    published: dict[str, Mapping[str, Any]] = {}
    wrong = {x["clock_checked_at"] for x in live if x.get("kind") == WRONG_CLOCK}
    for line in live:
        if line.get("kind") == "signal":
            signals.setdefault(line["id"], line)
        elif line.get("kind") == "published":
            if line.get("clock_checked_at") in wrong:
                line = {**line, "published_at": None}  # that clock had stood still
            published.setdefault(line["id"], line)
    by_event: dict[str, Mapping[str, Any]] = {}
    for line in signals.values():
        by_event.setdefault(line["event"], line)
    found: list[Fact] = []
    matched = set()
    for fact in checked.facts:
        if fact["kind"] != "signal":
            continue
        mine = signals.get(fact["id"]) or by_event.get(fact["event"])
        row: Fact = {
            "kind": "alert",
            "coin": fact["coin"],
            "at": fact["d"],
            "id": fact["id"],
            "event": fact["event"],
            "state": NOT_ALERTED,
            "published_at": None,
            "live_flag": None,
            "live_id": None,
            "live_provisional": False,
            "live_had_replacement_candles": _had_candles(fact, mine, live),
            "book_part_differed": False,
        }
        found.append(row)
        if mine is None:
            continue
        line = mine
        matched.add(line["id"])
        said = published.get(line["id"])
        moment = None if said is None else said.get("published_at")
        same = line["id"] == fact["id"]
        row |= {
            "published_at": moment,
            "live_flag": line["flag"],
            "live_id": line["id"],
            "live_provisional": bool(line.get("provisional")),
            "book_part_differed": same and _only_book(fact, line),
        }
        if said is not None and said.get("not_alerted"):
            row["state"] = NOT_ALERTED
        elif not same or line["flag"] != fact["flag"]:
            row["state"] = CHANGED
        elif moment is None:
            row["state"] = TIME_UNKNOWN
        else:
            within = moment <= fact["d"] + PUBLISHED_WITHIN
            row["state"] = IN_TIME if within else LATE
    for name, line in signals.items():
        since, until = ranges[line["coin"]]
        if name in matched or not since < line["d"] <= until:
            continue
        said = published.get(name) or {}
        found.append(
            {
                "kind": "live_only",
                "coin": line["coin"],
                "at": line["d"],
                "id": name,
                "event": line["event"],
                "strategy": line["strategy"],
                "flag": line["flag"],
                "published_at": said.get("published_at"),
            }
        )
    return found


def _only_book(fact: Fact, line: Mapping[str, Any]) -> bool:
    def states(one: Mapping[str, Any]) -> dict[str, str]:
        return {part["name"]: part["state"] for part in one.get("parts") or ()}

    mine, live = states(fact), states(line)
    differs = {name for name in mine if mine[name] != live.get(name)}
    return differs == {"thin"}


# ---- the folder ------------------------------------------------------------------------


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_manifest(
    folder: Path, names: Sequence[str] | None = None
) -> tuple[dict[str, Any], str]:
    """A day's manifest, with the files of the folder checked against it."""
    path = folder / MANIFEST
    name = f"{CHECK}/{folder.name}/{MANIFEST}"
    found = read_json(path, name)
    for file, sha in found.get("files", {}).items():
        if names is not None and file not in names:
            continue
        target = folder / file
        if not target.is_file() or _digest(target.read_bytes()) != sha:
            raise ReadOnlyError(f"CHANGED: {CHECK}/{folder.name}/{file}")
    return found, _digest(path.read_bytes())


def carried_from(folder: Path) -> Carried:
    _, digest = read_manifest(folder)
    body = json.loads(gzip.decompress((folder / STATE).read_bytes()))
    if body.get("format") != FORMAT:
        raise ReadOnlyError(f"WRONG_FILE: {CHECK}/{folder.name}/{STATE}")
    return Carried(
        {coin: Engine.load(saved) for coin, saved in body["engines"].items()},
        body["lost"],
        body["due"],
        body["ended"],
        digest,
        {
            coin: [
                (at, Candle4h(start, D(h), D(low), D(c))) for at, start, h, low, c in v
            ]
            for coin, v in body["late"].items()
        },
        body["replaced"],
    )


def rows_of(folder: Path) -> list[Fact]:
    lines = (folder / ROWS).read_text("utf-8").splitlines()
    return [json.loads(line) for line in lines]


def all_facts(run: Path) -> list[Fact]:
    """Every saved fact of the record, day by day, then the repairs."""
    found: list[Fact] = []
    for folder in day_folders(run) + repair_folders(run):
        read_manifest(folder, (ROWS,))
        found += rows_of(folder)
    return found


def day_folders(run: Path) -> list[Path]:
    return sorted(p for p in (run / CHECK).glob("20??-??-??") if p.is_dir())


def repair_folders(run: Path) -> list[Path]:
    return sorted(p for p in (run / CHECK).glob("repair-*") if p.is_dir())


def write_folder(folder: Path, files: Mapping[str, bytes], more: Fact) -> str:
    """Whole or not at all, and never over an old one."""
    if folder.exists():
        raise ReadOnlyError(f"DONE_BEFORE: {CHECK}/{folder.name} is there")
    manifest = {
        "format": FORMAT,
        "files": {name: _digest(data) for name, data in files.items()},
        **more,
    }
    body = (json.dumps(manifest, indent=1, sort_keys=True) + "\n").encode()
    part = folder.with_name(folder.name + ".part")
    if part.exists():  # an earlier run was cut off; nobody has read it
        for old in part.iterdir():
            old.unlink()
    part.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        write_whole(part / name, data)
    write_whole(part / MANIFEST, body)
    part.rename(folder)
    return _digest(body)


def next_day(run: Path, settings: Settings) -> int:
    """The lead-in day first, then one day after the other."""
    done = day_folders(run)
    return start_of(done[-1].name) + DAY if done else settings.start - DAY


def check_day(
    run: Path,
    source: Source,
    settings: Settings,
    code_commit: str,
    record: str,
    lost: Sequence[str] = (),
    say: Callable[[str], None] = lambda _: None,
) -> Path:
    """The next day of the record. ``record``: the sha256 of the start record."""
    day = next_day(run, settings)
    name = name_of(day)
    if is_protected(day) or (day < settings.start and is_protected(day - DAY)):
        raise ReadOnlyError(f"PROTECTED_DAY: {name}")
    before = day_folders(run)
    public_days = (day - DAY, day) if before else (day,)
    public = read_public(run / EXCHANGE, public_days)
    if before:
        carried = carried_from(before[-1])
        for engine in carried.engines.values():
            if replace(engine.settings, end=settings.end) != settings:
                raise ReadOnlyError("OTHER_RECORD: the state has other settings")
            engine.settings = settings  # the owner's stop may have moved the end
            engine.rules.end = settings.end
        if is_over(carried, settings):
            raise ReadOnlyError("RECORD_OVER: every trade has its end")
    else:
        lead_in = LEAD_IN.format(name_of(settings.start))
        lead = read_json(run / EXCHANGE / lead_in, f"{EXCHANGE}/{lead_in}")
        carried = fresh(settings, lead, public)
    entries, bad = source.files(name, lost)
    earlier, bad_before = source.files(name_of(day - DAY), lost)
    needed = _still_needed(carried, day, earlier)
    ranges = {coin: engine.clock or 0 for coin, engine in carried.engines.items()}
    previous = carried.manifest
    checked = replay(day, carried, source.messages([*needed, *entries]), public, say)
    seen = _live_near(run / LIVE, day, run_name(settings), checked.facts)
    spans = {
        coin: (ranges[coin], engine.clock or 0)
        for coin, engine in carried.engines.items()
    }
    facts = checked.facts + alerts(checked, seen, spans)
    files = {
        ROWS: "".join(dumps(fact) + "\n" for fact in facts).encode(),
        STATE: gzip.compress(
            dumps(
                {
                    "format": FORMAT,
                    "engines": {c: e.save() for c, e in carried.engines.items()},
                    "lost": carried.lost,
                    "due": carried.due,
                    "ended": carried.ended,
                    "late": {
                        coin: [
                            [at, c.start, str(c.high), str(c.low), str(c.close)]
                            for at, c in rows
                        ]
                        for coin, rows in carried.late.items()
                    },
                    "replaced": carried.replaced,
                }
            ).encode(),
            6,
            mtime=0,
        ),
    }
    if not settings.rehearsal:
        files[MINUTES] = packed(checked.minutes)
        files[AROUND] = packed(checked.around)
        everything = [*all_facts(run), *facts]
        accounts = ledgers.accounts(everything, settings.with_of3)
        if before:
            old = json.loads((before[-1] / ACCOUNTS).read_bytes())
            changed = ledgers.same_so_far(old, accounts)
            if changed:
                raise ReadOnlyError(f"ACCOUNTS_CHANGED: {'; '.join(changed)}")
        files[ACCOUNTS] = (json.dumps(accounts, indent=1) + "\n").encode()
        until = table_until(day, settings, is_done(carried))
        if until is not None:
            shown = table.comparison(
                everything, until, settings.start, settings.with_of3,
                whole_month(until, settings.start),
            )  # fmt: skip
            today = {name} if public.interval_not_certain else set()
            shown[UNCERTAIN_DAYS] = _uncertain_days(run, settings.start, until, today)
            files[MONTH] = (json.dumps(shown, indent=1) + "\n").encode()
    folder = run / CHECK / name
    write_folder(
        folder,
        files,
        {
            "day": name,
            "code_commit": code_commit,
            "start_sha256": record,
            "previous_manifest_sha256": previous,
            "health": checked.health,
            "first_day_of_a_month": _first_of_month(day),  # reference and ends only
            "raw_files": [
                {key: entry[key] for key in ("file", "sha256", "records")}
                for entry in [*needed, *entries]
            ],
            "raw_files_lost": sorted({*bad, *bad_before}),
            "exchange_files": {
                f"{name_of(d)}.json": _digest(
                    (run / EXCHANGE / f"{name_of(d)}.json").read_bytes()
                )
                for d in public_days
            },
        },
    )
    return folder


def _still_needed(
    carried: Carried, day: int, earlier: Sequence[Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    """The files of the day before that hold anything after the moment where the
    engines stand; for the lead-in day its last hour, for a whole first minute."""
    stands = [engine.resume() for engine in carried.engines.values()]
    moments = [one[name] for one in stands for name in ("trade_at", "change_at")]
    known = [moment for moment in moments if moment is not None]
    since = min(known, default=day - 60 * MINUTE)
    return [entry for entry in earlier if millis(entry["last_recv"]) >= since]


def is_done(carried: Carried) -> bool:
    return not any(e.waiting or e.positions for e in carried.engines.values())


def is_over(carried: Carried, settings: Settings) -> bool:
    """The last minute of a day comes with the next day's check, so every clock must
    have passed the end too."""
    clocks = [engine.clock or 0 for engine in carried.engines.values()]
    return min(clocks) >= settings.end and is_done(carried)


def _of(fact: Mapping[str, Any]) -> tuple[str, int, str, str]:
    return fact["id"], fact["delay"], fact["stop_kind"], fact["limit"]


def unsettled(facts: Iterable[Fact]) -> list[Fact]:
    """Lost stretches in a trade whose repair has not reached its final state."""
    over, repaired, holes = set(), set(), []
    for fact in facts:
        if fact["kind"] == "impossible" or (fact["kind"] == "repair" and fact["end"]):
            over.add(_of(fact))
        elif fact["kind"] == "repair":
            repaired.add((_of(fact), fact["since"]))
        elif fact["kind"] == "unresolved":
            holes.append(fact)
    return [
        hole
        for hole in holes
        if _of(hole) not in over and (_of(hole), hole["since"]) not in repaired
    ]


def raw_days(since: int, until: int) -> range:
    """What the repair of a stretch needs: from the day before it to its last day."""
    return range(since - since % DAY - DAY, until + 1, DAY)


def _uncertain(run: Path) -> list[dict[str, str]]:
    word = "payment_interval_not_certain"
    return [
        {"day": folder.name, "coin": coin}
        for folder in day_folders(run)
        for coin in read_manifest(folder, ())[0]["health"][word]
    ]


def _uncertain_days(run: Path, start: int, until: int, today: set[str]) -> int:
    """How many days of a table had payment times that nobody could make certain."""
    found = today | {one["day"] for one in _uncertain(run)}
    return sum(start <= start_of(name) < until for name in found)


def write_final(run: Path, settings: Settings, code_commit: str, record: str) -> bool:
    """The final table: every trade has its end or is unresolved for good, and every
    day's payments were there, because no day is checked without them."""
    folders, folder = day_folders(run), run / CHECK / FINAL
    if settings.rehearsal or not folders or folder.exists():
        return False
    if not is_over(carried_from(folders[-1]), settings):
        return False
    facts = all_facts(run)
    if unsettled(facts):
        return False
    until = start_of(folders[-1].name) + DAY
    shown = table.comparison(
        facts, until, settings.start, settings.with_of3,
        whole_month(until, settings.start),
    )  # fmt: skip
    shown[UNCERTAIN_DAYS] = _uncertain_days(run, settings.start, until, set())
    accounts = ledgers.accounts(facts, settings.with_of3)
    files = {
        MONTH: (json.dumps(shown | {"final": True}, indent=1) + "\n").encode(),
        ACCOUNTS: (json.dumps(accounts, indent=1) + "\n").encode(),
    }
    write_folder(
        folder,
        files,
        {
            "code_commit": code_commit,
            "start_sha256": record,
            "previous_manifest_sha256": read_manifest(folders[-1], ())[1],
            "repairs": {p.name: read_manifest(p, ())[1] for p in repair_folders(run)},
        },
    )
    return True


def whole_month(until: int, start: int) -> bool:
    """Whether the last month in a table is there from its first to its last day."""
    last = datetime.fromtimestamp((until - DAY) / 1000, UTC)
    first = int(last.replace(day=1, hour=0, minute=0, second=0).timestamp() * 1000)
    return _first_of_month(until) and start <= first


def table_until(day: int, settings: Settings, done: bool) -> int | None:
    """The table is made once a month and at the end of the record; ``None``: not on
    this day. The final one stands apart (``write_final``)."""
    if day < settings.end < day + DAY and done:  # stopped, and nothing is open
        return day + DAY
    if day <= settings.start:
        return None
    if _first_of_month(day) and day - DAY < settings.end:
        return day
    return day if day - DAY < settings.end <= day else None


# ---- what the desk reads ------------------------------------------------------------------


def _waiting(run: Path, holes: Sequence[Fact]) -> list[dict[str, Any]]:
    """Each lost stretch that still waits, with the last look for its repair."""
    path = run / CHECK / LOOKS
    lines = path.read_bytes().splitlines() if path.is_file() else []
    last: dict[tuple[str, int], Mapping[str, Any]] = {}
    for line in lines:
        try:
            one = json.loads(line)
            last[one["coin"], one["after"]] = one
        except (ValueError, KeyError, TypeError):
            continue  # a line that the power cut
    found: dict[tuple[str, int], dict[str, Any]] = {}
    for hole in holes:
        place = hole["coin"], hole["after"]
        look = last.get(place, {})
        shown = found.setdefault(
            place,
            {
                "coin": hole["coin"],
                "since": hole["since"],
                "until": hole["until"],
                "signals": [],
                "last_look_at": look.get("at"),
                "reason": look.get("reason"),
            },
        )
        if hole["id"] not in shown["signals"]:
            shown["signals"].append(hole["id"])
    return list(found.values())


def _without_rules(run: Path, settings: Settings) -> list[dict[str, Any]]:
    """The time from the start on in which the exchange's order rules had not been
    asked for yet: a data gap without signals. ``until`` is null while it lasts."""
    folders = day_folders(run)
    if not folders or start_of(folders[-1].name) < settings.start:
        return []
    first: dict[str, int] = {}
    for folder in folders:
        said = read_manifest(folder, ())[0]["health"]["first_order_rules_at"]
        first |= {coin: at for coin, at in said.items() if at is not None}
    return [
        {"coin": coin, "since": settings.start, "until": first.get(coin)}
        for coin in COINS
        if first.get(coin, settings.start + 1) > settings.start
    ]


def _keep_raw(run: Path, holes: Sequence[Fact]) -> None:
    kept: dict[int, set[str]] = {}
    for hole in holes:
        for day in raw_days(hole["since"], hole["until"]):
            kept.setdefault(day, set()).add(hole["id"])
    body = {
        "do_not_delete_the_raw_files_of": [
            {"day": name_of(day), "for": sorted(kept[day])} for day in sorted(kept)
        ]
    }
    write_whole(run / CHECK / KEEP_RAW, (json.dumps(body, indent=1) + "\n").encode())


def write_now(run: Path, source: Source, settings: Settings) -> dict[str, Any]:
    """``check/now.json``, replaced whole. Everything in it comes from the saved
    folders, so it can be made again at any time."""
    folders = day_folders(run)
    facts = all_facts(run)
    missing = []
    for folder in folders:
        manifest, _ = read_manifest(folder, ())
        for coin, health in manifest["health"]["coins"].items():
            if any(health["lost_seconds"].values()) or manifest["raw_files_lost"]:
                missing.append(
                    {
                        "day": folder.name,
                        "coin": coin,
                        "lost_seconds": health["lost_seconds"],
                        "raw_files_lost": len(manifest["raw_files_lost"]),
                    }
                )
    open_holes = unsettled(facts)
    body: dict[str, Any] = {
        "run": run_name(settings),
        "last_check": folders[-1].name if folders else None,
        "missing_data": missing,
        "payment_interval_not_certain": _uncertain(run),
        "repairs_waiting": _waiting(run, open_holes),
        "order_rules_not_known": _without_rules(run, settings),
        "signals": [],
        "live_only": [],
        "monthly_table": None,
        "counts": table.rehearsal_counts(facts),
    }
    if not settings.rehearsal:
        held = {p.name for p in (source.root / "data" / "usdm").glob("20??-??-??")}
        body["signals"] = table.desk_signals(
            facts, lambda day: name_of(day) not in held
        )
        body["live_only"] = [f for f in facts if f["kind"] == "live_only"]
        body["parts_ended_for_lost_data"] = [
            f for f in facts if f["kind"] == "part_ended"
        ]
        body["accounts"] = ledgers.accounts(facts, settings.with_of3)
        made = [*folders, run / CHECK / FINAL]
        months = [f / MONTH for f in made if (f / MONTH).is_file()]
        if months:
            body["monthly_table"] = json.loads(months[-1].read_bytes())
    _keep_raw(run, open_holes)
    write_whole(run / CHECK / NOW, (json.dumps(body, indent=1) + "\n").encode())
    return body
