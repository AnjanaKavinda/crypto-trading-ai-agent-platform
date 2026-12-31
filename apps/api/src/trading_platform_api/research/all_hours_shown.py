"""`all-hours-paper-record-v1`: what may be shown. Every screen, list and message about this
record goes through ``Shown``, and nothing else reads ``counted.json.gz``.

The rule is that of the approved text, section 5, with note 1 (readings 1 to 4) and
addition 1: while a trade of the running record is open without his note, nothing here may
show how it is doing. The API gives the list of those trades (``Known``).

- **Everything that is hidden hangs on public things alone:** the protected trade's coin
  and entry, and the signals heard in that coin. So the very same fields are hidden
  whether the trade rises or falls, is open, has ended or was followed by another.
- From the protected trade's entry on, each account's answer to a signal in that coin is
  ``AFTER_YOUR_NOTE``; so is that to an earlier signal whose trade was still open then.
  For a later signal so are its prices and its evidence.
- An account that such a signal touches shows no value, fall, count of open trades, 75%
  days or own-money flag, and its ended result is partial. The number of trades held back
  is never given, only the coins.
- While anything is protected a refusal by either limit reads "a limit was reached".
- **What the API has not looked at yet counts as protected:** a day signal that this
  record has counted, but whose entry candle closed after ``checked_to``, could be a new
  trade of the running record. The answers to it are ``PENDING`` until the API has looked.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

from trading_platform_api.research import all_hours_compare as compare
from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.all_hours_counted import Counted
from trading_platform_api.research.all_hours_rounds import (
    END,
    ENTRY,
    IN_TIME,
    LATE,
    REBUILT,
    UNKNOWN,
    UNPAID,
)
from trading_platform_api.research.broad_data import DAY_MS, QUARTER
from trading_platform_api.research.broad_hand import OVER_BOOK, OVER_RISK, HandTrade
from trading_platform_api.research.broad_trades import ENTRY_DELAY

D = Decimal
AFTER = "AFTER_YOUR_NOTE"
PENDING = "PENDING"
LIMIT = "a limit was reached"
NOTICE = "Paper signal, not proven. No order is sent."
HELD_BACK = "held back until it could be shown"
NEW, ANSWERED, ENDED, CORRECTED = "NEW", "ANSWERED", "ENDED", "CORRECTED"
NONE_MISSING: dict[str, list[str]] = {
    "payments_missing": [],
    "of_these_beside_their_hour": [],
}
SENTENCES = {"t1-4h": ("T1", "D"), "r2-1h": ("R2",), "t3-4h": ("T3",)}
Json = dict[str, Any]


@dataclass(frozen=True)
class Protected:
    """An open trade of the running record without his note."""

    signal_id: str
    coin: str
    side: int
    entry: int  # the planned entry


@dataclass(frozen=True)
class Known:
    """What the API knows. ``checked_to``: the last 15m close that its own check of the
    running record has seen. If the notes cannot be read, every open trade is in it."""

    protected: tuple[Protected, ...]
    checked_to: int
    notes_readable: bool = True


@dataclass(frozen=True)
class Since:
    """From when on a coin is protected: the first protected trade in it."""

    entry: int

    @property
    def signal(self) -> int:
        return self.entry - ENTRY_DELAY


def key_of(name: str) -> ah.Key:
    member, coin, side, at = name.split(":", 3)
    return member, coin, 1 if side == "long" else -1, rec._parse(at)


def _usdt(value: Decimal) -> str:
    return rec._usdt(value) or "0.00"


def _open(value: Any) -> Json:
    return {"value": value, "reason": None}


@dataclass(frozen=True)
class Message:
    """One message of one signal. ``held``: not to be sent now. The sender remembers that
    and begins it with ``HELD_BACK`` when it may go out."""

    signal_id: str
    stage: str
    at: int  # when this program had it, for the order and for "older than 24 hours"
    held: bool
    body: Json | None  # None while it is held
    ended_at: str | None = None  # the exit; with it the names of two ends differ

    @property
    def name(self) -> str:
        parts = [
            self.signal_id,
            self.stage,
            *([self.ended_at] if self.ended_at else []),
        ]
        return "|".join(parts)


class Shown:
    def __init__(self, counted: Counted, known: Known) -> None:
        self.counted, self.known = counted, known
        self.keys = {name: key_of(name) for name in counted.signals}
        entries: dict[str, list[int]] = {}
        for one in known.protected:
            entries.setdefault(one.coin, []).append(one.entry)
        self.sure = {coin: min(found) for coin, found in entries.items()}
        for _, coin, _, now in self.keys.values():
            entry = now + ENTRY_DELAY
            if (
                entry < counted.end
                and entry + QUARTER > known.checked_to
                and ah.is_day_signal(now, entry)
            ):
                entries.setdefault(coin, []).append(entry)
        self.since = {coin: Since(min(found)) for coin, found in entries.items()}

    # ---- the rule ----------------------------------------------------------------------

    def hides_answer(self, key: ah.Key) -> bool:
        since = self.since.get(key[1])
        return since is not None and key[3] + ENTRY_DELAY >= since.entry

    def hides_price(self, key: ah.Key) -> bool:
        """Of a later signal in the coin; the protected trade's own signal is known."""
        since = self.since.get(key[1])
        return since is not None and key[3] > since.signal

    def holds(self, trade: HandTrade) -> bool:
        """Open when the protected trade was entered, or entered after it."""
        since = self.since.get(trade.coin)
        return since is not None and trade.out >= since.entry

    def touched_from(self, account: ah.Account) -> int | None:
        """The first moment from which this account can hold something back. By the
        signals its hours let through, never by whether it took them."""
        clock = account.plan.clock
        found = [
            self.since[a.key[1]].entry
            for a in account.answers
            if a.key[1] in self.since
            and (
                (self.hides_answer(a.key) and clock.outside(a.key[3], a.entry) is None)
                or (a.trade is not None and self.holds(a.trade))
            )
        ]
        return min(found, default=None)

    @property
    def why(self) -> str:
        """Why something is hidden. With nothing protected for sure, no note is owed."""
        return AFTER if self.sure else PENDING

    def _hidden(self) -> Json:
        return {"value": None, "reason": self.why}

    def reason(self, what: str) -> str:
        return LIMIT if self.since and what in (OVER_RISK, OVER_BOOK) else what

    def veiled(self, account: ah.Account) -> ah.Account:
        """Without the hidden answers. A trade from before, still open at the protected
        trade's entry, stays open for ever: its end is not known here."""
        answers = []
        for one in account.answers:
            if self.hides_answer(one.key):
                continue
            if one.trade is not None and self.holds(one.trade):
                one = replace(one, trade=replace(one.trade, is_open=True))
            answers.append(one)
        left = {one.key for one in answers}
        answers = [
            replace(a, held=tuple(k for k in a.held if k in left)) for a in answers
        ]
        return replace(account, answers=answers)

    # ---- the head and the accounts ----------------------------------------------------------

    def head(self) -> Json:
        counted = self.counted
        marks = Counter(str(one["mark"]) for one in counted.signals.values())
        return {
            **counted.facts,
            "counted_to": rec._iso_ms(counted.end),
            "counted_at": rec._iso_ms(counted.at),
            "provisional_from": counted.provisional_from,
            "above_the_sentences": counted.facts["above_the_sentences"].replace(
                " (section 1 of addition 1)", ""
            ),
            "notes_readable": self.known.notes_readable,
            "protected": [
                {"signal_id": one.signal_id, "coin": one.coin}
                for one in self.known.protected
            ],
            "held_back_coins": sorted(self.since),
            "signals_by_mark": {
                name: marks[name] for name in (IN_TIME, LATE, REBUILT, UNKNOWN)
            },
        }

    def accounts(self) -> dict[str, Json]:
        return {key: self._account(one) for key, one in self.counted.accounts.items()}

    def _account(self, account: ah.Account) -> Json:
        hidden = self.touched_from(account) is not None
        ended = [t for t in self.veiled(account).trades.values() if not t.is_open]
        own = account.own_money
        facts: Json = {
            "open_trades": len(account.open_trades),
            "value_usdt": _usdt(account.value),
            "largest_fall_usdt": _usdt(account.largest_fall(account.end)),
            "days_at_75_percent": [
                {"first": rec._iso_ms(at - DAY_MS)[:10], "days": days}
                for at, days in account.mark_spells
            ],
            "own_money": {
                "trades": len(own.trades),
                "highest_percent": own.highest
                and str((own.highest * 100).quantize(D("0.1"))),
                "nothing_left": own.nothing_left,
            },
            "no_new_trades_from": account.no_more_from
            and rec._iso_ms(account.no_more_from),
            "unresolved": [ah.name_of(key) for key in account.unresolved],
        }
        return {
            "ended_result_usdt": _usdt(sum((t.net() for t in ended), D(0))),
            "ended_trades": len(ended),
            "partial": hidden,
            **{k: self._hidden() if hidden else _open(v) for k, v in facts.items()},
        }

    # ---- A beside B, by month -------------------------------------------------------------------

    def months(self) -> list[Json]:
        accounts = self.counted.accounts
        if not accounts:
            return []
        a, b = accounts["A"], accounts["B"]
        froms = [x for x in map(self.touched_from, (a, b)) if x is not None]
        since = min(froms, default=None)
        cuts = compare.parts(a, b)
        if since is not None and len(cuts) == 2 and cuts[0][1] > since:
            cuts = [(a.start, a.end)]  # a stop in this time is not shown
        found = []
        for window in compare.windows(a.start, a.end):
            for part in cuts:
                if part[0] >= window[1]:
                    continue
                hidden = since is not None and window[1] > since
                found.append(self._month(window, part, len(cuts) == 2, hidden))
        return found

    def _month(
        self, window: compare.Window, part: compare.Window, cut: bool, hidden: bool
    ) -> Json:
        accounts = self.counted.accounts
        a, b = accounts["A"], accounts["B"]
        table = compare.table_of(self.veiled(a), self.veiled(b), window, part)
        waiting = {member: Counter[str]() for member in table.rows}
        for key in (one.key for one in a.answers if self.hides_answer(one.key)):
            if max(window[0], part[0]) <= key[3] < min(window[1], part[1]):
                waiting[key[0]][key[1]] += 1
                waiting[compare.ALL][key[1]] += 1
        return {
            "from": rec._iso_ms(window[0]),
            "until": rec._iso_ms(window[1]),
            "part": [rec._iso_ms(at) for at in part] if cut else None,
            "partial": hidden,
            "rows": {
                member: {name: self._row(row) for name, row in rows.items()}
                for member, rows in table.rows.items()
            },
            "after_your_note": {
                member: dict(sorted(one.items())) for member, one in waiting.items()
            },
            "more": self._hidden() if hidden else _open(self._more(a, b, window, part)),
        }

    def _why(self, account: str, what: str) -> str:
        """As in ``_answer``: a stop that has to stay hidden is not named either."""
        if what == ah.NO_MORE and self._stop_is_hidden(account):
            return self.why
        return self.reason(what)

    def _row(self, row: compare.Row) -> Json:
        reasons: dict[str, Counter[str]] = {}
        for name, counts in row.reasons.items():
            reasons[name] = Counter()
            for what, count in counts.items():
                reasons[name][self._why(name, what)] += count
        return {
            "signals": row.signals,
            "ended": dict(row.ended),
            "result_usdt": {
                name: _usdt(row.net[name]) if count else None
                for name, count in row.ended.items()
            },
            "reasons": {
                name: dict(sorted(one.items())) for name, one in reasons.items()
            },
        }

    def _more(
        self,
        a: ah.Account,
        b: ah.Account,
        window: compare.Window,
        part: compare.Window,
    ) -> Json:
        """Of a month that was over before anything was protected. A trade from it may
        have ended since, so what only B took comes from the veiled accounts."""
        pair = compare.rows_of(a, b, window, part)
        veiled = compare.table_of(self.veiled(a), self.veiled(b), window, part)
        touched = any(self.touched_from(one) is not None for one in (a, b))
        return {
            "only_b": [
                {
                    "signal_id": ah.name_of(one.key),
                    "reason_in_a": self.reason(one.reason),
                    "displaced_by_a_night_trade": one.displaced,
                    "result_usdt": None if one.net is None else _usdt(one.net),
                }
                for one in veiled.only_b
            ],
            "costs_of_ended_trades_usdt": {
                name: {
                    "fees": _usdt(one.fees),
                    "slippage": _usdt(one.slippage),
                    "funding": _usdt(one.funding),
                }
                for name, one in pair.charges.items()
            },
            "ended_trades_with_a_payment_missing": {
                name: self._unpaid(one, window, part)
                for name, one in (("A", a), ("B", b))
            },
            "change_usdt": {
                name: _usdt(one.total) for name, one in pair.changes.items()
            },
            "largest_fall_since_start_usdt": {
                name: _usdt(one) for name, one in pair.falls.items()
            },
            "complete": None if touched else pair.complete,
        }

    def _unpaid(
        self, account: ah.Account, window: compare.Window, part: compare.Window
    ) -> Json:
        """Trades that ended in the stretch without a payment that never came. Those for
        which the exchange gave one too far beside its hour are counted apart."""
        found = {"never_given": 0, "beside_its_hour": 0}
        for key, trade in account.trades.items():
            if trade.is_open or not window[0] <= trade.out < window[1]:
                continue
            told = self.counted.signals[ah.name_of(key)]["told"]
            last = told.get(account.plan.key, {}).get(UNPAID)
            if last is None or last["now"] is None or not part[0] <= key[3] < part[1]:
                continue
            beside = bool(last["now"]["of_these_beside_their_hour"])
            found["beside_its_hour" if beside else "never_given"] += 1
        return found

    # ---- D less C ---------------------------------------------------------------------------------

    def more_less(self) -> Json:
        accounts = self.counted.accounts
        if not accounts:
            return _open([])
        c, d = accounts["C"], accounts["D"]
        if any(self.touched_from(one) is not None for one in (c, d)):
            return self._hidden()
        found = []
        cuts = compare.parts(d, c)
        for part in cuts:
            one = compare.more_less(d, c, part)
            found.append(
                {
                    "part": [rec._iso_ms(at) for at in part]
                    if len(cuts) == 2
                    else None,
                    "whole_usdt": _usdt(one.whole),
                    "largest": [
                        {
                            "signal_id": ah.name_of(key),
                            "difference_usdt": _usdt(value),
                            "c_usdt": self._net(c, key),
                            "d_usdt": self._net(d, key),
                        }
                        for key, value in one.largest
                    ],
                    "without_the_largest_usdt": _usdt(one.without_the_largest),
                    "parts_usdt": {name: _usdt(x) for name, x in one.parts.items()},
                    # Only in here, where they are hidden with the figures: a count that
                    # moves would show that a trade has ended.
                    "signals": {"whole": len(one.differences), **one.counts},
                    "not_counted_yet": len(one.waiting),
                    "provisional": one.provisional,
                }
            )
        return _open(found)

    @staticmethod
    def _net(account: ah.Account, key: ah.Key) -> str | None:
        trade = account.trades.get(key)
        return None if trade is None else _usdt(trade.net())

    # ---- the signals --------------------------------------------------------------------------------

    def signals(self) -> list[Json]:
        """Newest first."""
        made = self._answers()
        return [
            self._signal(name, made)
            for name in sorted(
                self.keys, key=lambda n: (-self.keys[n][3], self.keys[n])
            )
        ]

    def _answers(self) -> dict[str, dict[ah.Key, ah.Answer]]:
        return {
            name: {one.key: one for one in account.answers}
            for name, account in self.counted.accounts.items()
        }

    def _signal(
        self, name: str, made: Mapping[str, Mapping[ah.Key, ah.Answer]]
    ) -> Json:
        key, one = self.keys[name], self.counted.signals[name]
        later = self.hides_price(key)
        accounts = {
            account: self._answer(account, name, made.get(account, {}).get(key))
            for account in self._names(key)
        }
        return {
            "signal_id": name,
            **{
                field: one[field]
                for field in (
                    "member_key", "coin", "side", "signal_at", "entry_at", "exact_at",
                    "data_complete_at", "mark", "own_round", "saved_at", "gone",
                )
            },
            "night": not ah.is_day_signal(key[3], key[3] + ENTRY_DELAY),
            "figures": self.why if later else None,
            "about": None if later else one["about"],
            "likely_reason": None if later else one["likely_reason"],
            "page": None if later else one["page"],
            "accounts": accounts,
        }  # fmt: skip

    @staticmethod
    def _names(key: ah.Key) -> str:
        return "ABCD" if key[0] == "t1-4h" else "AB"

    def _is_held(self, key: ah.Key, one: ah.Answer | None) -> bool:
        if self.hides_answer(key):
            return True
        return one is not None and one.trade is not None and self.holds(one.trade)

    def _answer(self, account: str, name: str, one: ah.Answer | None) -> Json:
        key = self.keys[name]
        if self._is_held(key, one):
            sure = self.sure.get(key[1])
            if sure is None:
                return {"state": PENDING}
            last = key[3] + ENTRY_DELAY
            if not self.hides_answer(key) and one is not None and one.trade is not None:
                last = one.trade.out
            return {"state": PENDING if last < sure else AFTER}
        if one is None:
            return {"state": PENDING}
        told = self.counted.signals[name]["told"].get(account, {})
        entry = told.get(ENTRY)
        if entry is None or entry["now"] is None:
            return {"state": PENDING}
        if one.what == ah.NO_MORE and self._stop_is_hidden(account):
            return {"state": self.why}
        found: Json = {
            "state": "NOT_TAKEN",
            **self._said(entry["now"]),
            "first_answer": entry["first"] and self._said(entry["first"]),
        }
        if (trade := one.trade) is None:
            return found
        own = self.counted.accounts[account].own_money
        found["state"] = "OPEN" if trade.is_open else "ENDED"
        found |= (told.get(UNPAID) or {}).get("now") or NONE_MISSING
        hidden = self.touched_from(self.counted.accounts[account]) is not None
        flag = one.key in own.trades
        found["more_than_own_money"] = self._hidden() if hidden else _open(flag)
        if trade.is_open:
            found["so_far_after_costs_1_5x_usdt"] = _usdt(trade.net())
        elif END in told:
            found["end"] = told[END]["now"]
        return found

    def _stop_is_hidden(self, account: str) -> bool:
        one = self.counted.accounts[account]
        since = self.touched_from(one)
        return since is not None and (one.no_more_from or 0) > since

    def _said(self, answer: Mapping[str, Any]) -> Json:
        """An answer without what a limit gives away while anything is protected."""
        found = {name: value for name, value in answer.items() if name != "held"}
        if found["reason"] is not None:
            found["reason"] = self.reason(found["reason"])
        if found["reason"] == LIMIT:
            found["size_usdt"] = found["risk_usdt"] = None
        return found

    # ---- the messages ----------------------------------------------------------------------------------

    def messages(self) -> list[Message]:
        """Every message there is, in order of time, each with a name of its own. The
        sender sends a name once. A late or rebuilt signal has none that says NEW."""
        made = self._answers()
        found: list[Message] = []
        for name, one in self.counted.signals.items():
            if one["gone"]:
                continue
            shown = self._signal(name, made)
            found += self._messages(name, one, shown, made)
        return sorted(
            found,
            key=lambda m: (rec._parse(m.ended_at) if m.ended_at else m.at, m.name),
        )

    def _messages(
        self,
        name: str,
        one: Mapping[str, Any],
        shown: Json,
        made: Mapping[str, Mapping[ah.Key, ah.Answer]],
    ) -> Iterable[Message]:
        key, told = self.keys[name], one["told"]
        base = {
            "notice": NOTICE,
            "begins_with": one["mark"] if one["mark"] in (LATE, REBUILT) else None,
            "time_not_proven": one["mark"] == UNKNOWN,
            **{
                field: shown[field]
                for field in (
                    "signal_id", "member_key", "coin", "side", "signal_at", "entry_at",
                    "night", "figures", "page",
                )
            },
        }  # fmt: skip
        if one["mark"] in (IN_TIME, UNKNOWN) and one["own_round"]:
            sentences = self.counted.facts["sentences_on_old_years"]
            body = {
                **base,
                "about": shown["about"],
                "likely_reason": shown["likely_reason"],
                "accounts": dict.fromkeys(self._names(key), {"state": PENDING}),
                "on_old_years": [sentences[k] for k in SENTENCES[key[0]]],
            }
            at = rec._parse(one["saved_at"] or one["entry_at"])
            yield Message(name, NEW, at, False, body)
        entries = {
            account: told[account][ENTRY]
            for account in self._names(key)
            if ENTRY in told.get(account, {})
        }
        if len(entries) < len(self._names(key)):
            return
        at = max(rec._parse(x["first_at"]) for x in entries.values())
        plain = {
            account: {k: v for k, v in x.items() if k in _AT_ENTRY}
            for account, x in shown["accounts"].items()
        }
        if any(x["state"] == PENDING for x in plain.values()):
            return  # the API has not looked at the running record so far
        yield Message(name, ANSWERED, at, False, {**base, "accounts": plain})
        turned = [
            account
            for account, x in entries.items()
            if x["first"] and x["now"] and x["first"]["taken"] != x["now"]["taken"]
        ]
        if turned:
            held = self.hides_answer(key) or any(
                self._is_held(key, made[account].get(key)) for account in turned
            )
            at = max(rec._parse(entries[account]["at"]) for account in turned)
            body = {**base, "accounts": plain}
            yield Message(name, CORRECTED, at, held, None if held else body)
        ends: dict[str, list[str]] = {}
        for account in self._names(key):
            trade = made[account][key].trade if key in made[account] else None
            if trade is not None and not trade.is_open and END in told[account]:
                ends.setdefault(rec._iso_ms(trade.out), []).append(account)
        for ended_at, accounts in ends.items():
            trades = [made[account][key].trade for account in accounts]
            held = any(trade is not None and self.holds(trade) for trade in trades)
            at = max(rec._parse(told[account][END]["first_at"]) for account in accounts)
            body = {
                **base,
                "ended_at": ended_at,
                "accounts": {a: told[a][END]["now"] for a in accounts},
            }
            yield Message(name, ENDED, at, held, None if held else body, ended_at)


_AT_ENTRY = (
    "state", "taken", "reason", "entry_price", "stop_price", "size_usdt", "risk_usdt",
    "time_limit_at",
)  # fmt: skip


def line_of(accounts: Mapping[str, Mapping[str, Any]]) -> str:
    """This record's line in a joined message about the answers of its accounts."""
    if all(one["state"] == AFTER for one in accounts.values()):
        return "24-hour record: after your note"
    parts = []
    for title, state in (("after your note", AFTER), ("not known yet", PENDING)):
        if names := [name for name, one in accounts.items() if one["state"] == state]:
            parts.append(f"{title} in {', '.join(names)}")
    taken = [name for name, one in accounts.items() if one.get("taken")]
    left: dict[str, list[str]] = {}
    for name, one in accounts.items():
        if one.get("taken") is False:
            left.setdefault(one["reason"], []).append(name)
    found = [f"taken in {', '.join(taken)}"] if taken else []
    found += [f"not taken in {', '.join(names)}: {why}" for why, names in left.items()]
    return "24-hour record: " + "; ".join([*found, *parts])
