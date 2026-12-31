"""Order-flow paper record: the accounts, calculated from the saved facts alone.

``order-flow-paper-v1``, third issue, section 6. 1,000 USDT each. With the close
stop: OF1, OF2, OF3, their three twins and the group; with the wide stop: the three
strategies and the group; each once for his hours and once for all hours, always at
120 seconds. That is 22 accounts, 16 without OF3. The costs at 1.5 times decide what
an account can take; the figures at 1 time value the same trades.

Nothing here decides a signal, a price or a size. The same facts always give the
same accounts, so a day's rows can be checked against every later day's.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from trading_platform_api.research.flow_paper_events import COINS, SECOND
from trading_platform_api.research.flow_paper_rules import (
    BUY,
    OF1,
    OF2,
    OF3,
    YES,
    day_of,
    text,
)
from trading_platform_api.research.flow_paper_trades import (
    BY_HAND,
    CLOSE,
    ENTERED,
    FEE,
    MOVED,
    OPEN,
    PLAIN,
    STRESS,
    WIDE,
    in_his_hours,
    moved_limit,
)

D = Decimal
Fact = Mapping[str, Any]
CASH = D(1000)
SIDE_SHARE = D("0.02")
STOPPED_AT = D(750)
STRATEGIES = OF1, OF2, OF3
GROUP = "group"
HIS, ALL = "his hours", "all hours"

AGREES, CONFLICTS, LIMIT = "agrees", "conflicts", "limit"
ACCOUNT_STOPPED = "account stopped at 750"
RUNNING, WAITS = "running", "waiting for the repair"
ENDED = "ended at the lost stretch"

Key = tuple[str, str, str]  # signal, stop, limit


@dataclass(frozen=True, slots=True)
class Name:
    takes: str  # a strategy or the group
    twin: bool
    stop: str
    hours: str

    def __str__(self) -> str:
        kind = f"twin of {self.takes}" if self.twin else self.takes
        return f"{kind}, {self.stop} stop, {self.hours}"

    def wants(self, signal: Fact) -> bool:
        if self.takes not in (GROUP, signal["strategy"]):
            return False
        if signal.get("ended_for_lost_data"):
            return False
        if not self.twin and signal["flag"] != YES:
            return False
        if self.hours == ALL:
            return True
        d = int(signal["d"])
        due = d + BY_HAND * SECOND
        return in_his_hours(d) and in_his_hours(due) and day_of(d) == day_of(due)


def names(with_of3: bool = True) -> list[Name]:
    chosen = STRATEGIES if with_of3 else (OF1, OF2)
    found = []
    for hours in (HIS, ALL):
        for stop in (CLOSE, WIDE):
            found += [Name(one, False, stop, hours) for one in (*chosen, GROUP)]
            if stop == CLOSE:
                found += [Name(one, True, stop, hours) for one in chosen]
    return found


@dataclass(slots=True)
class Held:
    signal: str
    coin: str
    side: str
    entry: Decimal | None = None  # None: still waiting for it
    size: Decimal = D(0)
    rate_in: Decimal = D(0)
    rate_out: Decimal = D(0)
    planned_loss: Decimal = D(0)
    paid: Decimal = D(0)

    def worth(self, price: Decimal) -> Decimal:
        """The result so far at 1.5 times costs, with the end's costs as they were
        estimated at the entry."""
        assert self.entry is not None
        gross = self.size * (price - self.entry) * (1 if self.side == BUY else -1)
        costs = self.size * self.entry * (FEE + self.rate_in)
        costs += self.size * price * (FEE + self.rate_out)
        return gross - STRESS * costs + self.paid


@dataclass(slots=True)
class Account:
    name: Name
    cash: Decimal = CASH
    cash_1x: Decimal = CASH
    state: str = RUNNING
    since: int | None = None  # of a state that is not running
    held: dict[str, Held] = field(default_factory=dict)  # by coin
    rows: list[dict[str, Any]] = field(default_factory=list)
    stopped: bool = False
    lowest_end: Decimal = CASH
    ended_days: list[tuple[int, Decimal]] = field(default_factory=list)
    again: list[dict[str, Any]] = field(default_factory=list)

    def value(self, prices: Mapping[str, Decimal]) -> Decimal:
        return self.cash + sum(
            (h.worth(prices[h.coin]) for h in self.held.values() if h.entry),
            D(0),
        )


# ---- the facts in order ------------------------------------------------------


@dataclass
class Book:
    """The facts by what an account asks for."""

    signals: dict[str, Fact] = field(default_factory=dict)
    entries: dict[str, Fact] = field(default_factory=dict)  # at 120 seconds
    ends: dict[Key, Fact] = field(default_factory=dict)
    payments: dict[Key, list[Fact]] = field(default_factory=lambda: defaultdict(list))
    lost: dict[Key, Fact] = field(default_factory=dict)  # the first open hole
    marks: dict[int, Mapping[str, Decimal]] = field(default_factory=dict)
    day_ends: list[int] = field(default_factory=list)
    impossible: set[Key] = field(default_factory=set)
    repaired: dict[Key, int] = field(default_factory=dict)  # from which moment on


def key_of(fact: Fact) -> Key:
    return fact["id"], fact["stop_kind"], fact["limit"]


def settle(facts: Iterable[Fact], delay: int = BY_HAND) -> Book:
    """What each trade came to, repairs taken in. A hole without a repair leaves its
    trade unresolved from there on, whatever the prices did afterwards."""
    book = Book()
    holes: dict[Key, list[Fact]] = defaultdict(list)
    later: dict[Key, Fact] = {}
    repairs: dict[Key, dict[int, Fact]] = defaultdict(dict)
    for fact in facts:
        kind = fact["kind"]
        if kind == "signal":
            book.signals[fact["id"]] = fact
        elif kind == "mark":
            prices = {c: D(p) for c, p in fact["prices"].items() if p is not None}
            book.marks[fact["at"]] = prices
            if fact["day_end"]:
                book.day_ends.append(fact["at"])
        elif fact.get("delay") != delay:
            continue
        elif kind == "entry":
            book.entries[fact["id"]] = fact
        elif kind == "exit":
            book.ends[key_of(fact)] = fact
        elif kind == "exit_if_repaired":
            later[key_of(fact)] = fact
        elif kind == "payment":
            book.payments[key_of(fact)].append(fact)
        elif kind == "unresolved":
            holes[key_of(fact)].append(fact)
        elif kind == "repair":
            repairs[key_of(fact)][fact["since"]] = fact
        elif kind == "impossible":
            book.impossible.add(key_of(fact))
    book.repaired = {key: min(found) for key, found in repairs.items() if found}
    for key, found in holes.items():
        for hole in sorted(found, key=lambda one: one["since"]):
            repair = repairs[key].get(hole["since"])
            if repair is None:
                book.lost[key] = hole
                break
            if repair["end"] is not None:
                book.ends[key] = repair["end"]
                break
        else:
            if key in later:
                book.ends[key] = {**later[key], "repaired": True}
    return book


def his_key(entry: Fact, stop: str) -> Key:
    """In his hours a time limit in the night is the moved one."""
    limit = int(entry["stops"][stop]["limit_at"])
    moved = entry["his_hours"] and moved_limit(limit) != limit
    return entry["id"], stop, MOVED if moved else PLAIN


def key_in(name: Name, entry: Fact) -> Key:
    if name.hours == HIS:
        return his_key(entry, name.stop)
    return entry["id"], name.stop, PLAIN


# ---- one account ---------------------------------------------------------------

DAY_END, DECIDE, PAY, END, LOSE, ENTER = range(6)


def _steps(book: Book, name: Name) -> list[tuple[int, int, int, int, Any]]:
    """What can touch this account, in time. At one moment: the day's end, then the
    decisions (they use only what is before it), payments, ends, and entries last."""
    steps: list[tuple[int, int, int, int, Any]] = []
    order = {strategy: k for k, strategy in enumerate(STRATEGIES)}

    def add(at: int, step: int, coin: str, strategy: str, what: Any) -> None:
        steps.append((at, step, order.get(strategy, 0), COINS.index(coin), what))

    for at in book.day_ends:
        steps.append((at, DAY_END, 0, 0, at))
    wanted = [signal for signal in book.signals.values() if name.wants(signal)]
    by_moment: dict[int, list[Fact]] = defaultdict(list)
    for signal in wanted:
        by_moment[int(signal["d"])].append(signal)
        entry = book.entries.get(signal["id"])
        if entry is None:
            continue
        coin, strategy = signal["coin"], signal["strategy"]
        add(int(entry["at"]), ENTER, coin, strategy, entry)
        leg = entry["stops"].get(name.stop)
        if entry["state"] != ENTERED or leg is None or leg["state"] != OPEN:
            continue
        key = key_in(name, entry)
        end = book.ends.get(key)
        for payment in book.payments.get(key, ()):
            if end is None or payment["at"] <= end["at"]:
                add(int(payment["at"]), PAY, coin, strategy, payment)
        if end is not None:
            add(int(end["at"]), END, coin, strategy, end)
        if key in book.lost:
            what = book.lost[key], key in book.impossible
            add(int(book.lost[key]["since"]), LOSE, coin, strategy, what)
    for d, group in by_moment.items():
        steps.append((d, DECIDE, 0, 0, group))
    return sorted(steps, key=lambda step: step[:4])


def run(book: Book, name: Name) -> Account:
    account = Account(name)
    for at, step, _, _, what in _steps(book, name):
        if account.state != RUNNING:
            break
        if step == DAY_END:
            _day_end(account, at, book)
        elif step == DECIDE:
            _decide(account, at, what)
        elif step == ENTER:
            _enter(account, at, what, book)
        elif step == LOSE:
            hole, impossible = what
            held = account.held.get(hole["coin"])
            if held is not None and held.signal == hole["id"]:
                account.state = ENDED if impossible else WAITS
                account.since = at
                _row(account, at, hole["id"], account.state)
        else:
            held = account.held.get(what["coin"])
            if held is None or held.signal != what["id"]:
                continue
            if step == PAY:
                held.paid += D(what["amount"])
            else:
                _end(account, at, what)
    return account


def _row(account: Account, at: int, signal: str, what: str, **more: Any) -> None:
    account.rows.append({"at": at, "id": signal, "what": what, **more})


def _day_end(account: Account, at: int, book: Book) -> None:
    value = account.value(book.marks[at])
    account.ended_days.append((at, value))
    account.lowest_end = min(account.lowest_end, value)
    if value <= STOPPED_AT and not account.stopped:
        account.stopped = True
        _row(account, at, "", ACCOUNT_STOPPED, value=text(value))
        for coin, held in list(account.held.items()):
            if held.entry is None:
                del account.held[coin]
                _row(account, at, held.signal, "cancelled", reason=ACCOUNT_STOPPED)


def _decide(account: Account, at: int, group: Sequence[Fact]) -> None:
    ordered = sorted(
        group,
        key=lambda s: (STRATEGIES.index(s["strategy"]), COINS.index(s["coin"])),
    )
    sides = defaultdict(set)
    for signal in ordered:
        sides[signal["coin"]].add(signal["side"])
    for signal in ordered:
        coin, side, name = signal["coin"], signal["side"], signal["id"]
        held = account.held.get(coin)
        if account.stopped:
            reason = ACCOUNT_STOPPED
        elif len(sides[coin]) == 2:
            reason = CONFLICTS
        elif held is not None:
            reason = AGREES if held.side == side else CONFLICTS
        else:
            account.held[coin] = Held(name, coin, side)
            continue
        _row(account, at, name, "refused", reason=reason)


def _enter(account: Account, at: int, entry: Fact, book: Book) -> None:
    held = account.held.get(entry["coin"])
    if held is None or held.signal != entry["id"]:
        return
    leg = entry["stops"].get(account.name.stop)
    reason = entry["state"] if leg is None else leg["state"]
    if entry["state"] == ENTERED and leg is not None and reason == OPEN:
        price, size = D(entry["price"]), D(leg["size"])
        prices = book.marks[at]
        others = [h for h in account.held.values() if h.entry is not None]
        value = account.value(prices)
        risk = D(leg["planned_loss"]) + sum(
            (h.planned_loss for h in others if h.side == held.side), D(0)
        )
        exposed = size * price + sum((h.size * prices[h.coin] for h in others), D(0))
        if risk <= SIDE_SHARE * value and exposed <= value:
            held.entry, held.size = price, size
            held.rate_in = D(leg["slippage_in"])
            held.rate_out = D(leg["slippage_out_estimate"])
            held.planned_loss = D(leg["planned_loss"])
            _row(account, at, entry["id"], "entered", value=text(value))
            since = book.repaired.get(key_in(account.name, entry))
            if since is not None:
                account.again.append({"id": entry["id"], "from": since})
            return
        reason = LIMIT
    del account.held[entry["coin"]]
    _row(account, at, entry["id"], "refused", reason=reason)


def _end(account: Account, at: int, end: Fact) -> None:
    del account.held[end["coin"]]
    account.cash += D(end["result_1_5x"])
    account.cash_1x += D(end["result_1x"])
    _row(
        account,
        at,
        end["id"],
        "ended",
        reason=end["reason"],
        result_1x=end["result_1x"],
        result_1_5x=end["result_1_5x"],
        extended=end["limit"] == MOVED,
        cash=text(account.cash),
    )


def shown(account: Account) -> dict[str, Any]:
    """The account as the daily file and the desk give it."""
    ended = [row for row in account.rows if row["what"] == "ended"]
    results = [D(row["result_1_5x"]) for row in ended]
    peak, fall = CASH, D(0)
    for _, value in account.ended_days:
        peak = max(peak, value)
        fall = max(fall, peak - value)
    refused: dict[str, int] = defaultdict(int)
    for row in account.rows:
        if row["what"] in ("refused", "cancelled"):
            refused[row["reason"]] += 1
    last = account.ended_days[-1] if account.ended_days else None
    return {
        "name": str(account.name),
        "takes": account.name.takes,
        "twin": account.name.twin,
        "stop": account.name.stop,
        "hours": account.name.hours,
        "delay": BY_HAND,
        "modelled": True,
        "read_first": account.name.stop == CLOSE and account.name.hours == HIS,
        "state": account.state,
        "since": account.since,
        "takes_new_entries": account.state == RUNNING and not account.stopped,
        "cash_1_5x": text(account.cash),
        "cash_1x": text(account.cash_1x),
        "value_at_the_last_day_end": None if last is None else text(last[1]),
        "last_day_end": None if last is None else last[0],
        "largest_fall_between_day_ends": text(fall),
        "trades": len(ended),
        "winners": sum(1 for r in results if r > 0),
        "result_1_5x": text(sum(results, D(0))),
        "refused": dict(sorted(refused.items())),
        "open": sorted(held.signal for held in account.held.values()),
        # what was shown between that moment and the repair has been replaced
        "calculated_again_after_a_repair": account.again,
        "rows": account.rows,
    }


def accounts(facts: Iterable[Fact], with_of3: bool = True) -> list[dict[str, Any]]:
    book = settle(facts)
    return [shown(run(book, name)) for name in names(with_of3)]


def same_so_far(
    before: Sequence[Mapping[str, Any]], now: Sequence[Mapping[str, Any]]
) -> list[str]:
    """Accounts whose earlier rows are no longer what they were. A lost stretch that
    has been repaired since takes away only its own waiting row."""
    changed = []
    for old, new in zip(before, now, strict=True):
        rows = [row for row in old["rows"] if row["what"] != WAITS]
        if old["name"] != new["name"] or new["rows"][: len(rows)] != rows:
            changed.append(old["name"])
    return changed
