"""What the paper record screen needs beside ``hand-paper-record-v1`` (#516).

A read-only view in two parts. Neither changes the record, its rules, its files or its
answer, and nothing here is an order:

- ``additions``: the record's own trades one by one, stop prices, the signals it did not
  take, the safety stop and a short reason code, for the days the record already covers;
- ``check``: the signals since then, from the record's stored candles and newer closed
  ones, by the record's own code (``hand_replay``) with the frozen holds and minimums.

The record alone counts. ``differences`` names every trade on which a check and the
record do not agree. Both parts have ``pages``: what the full signal page needs, by
signal (``signal_page_fields``). It stands apart from the rows, so that the kept lines of
``hand_paper_marks`` stay as they are.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any

from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.broad_data import DAY_MS, QUARTER
from trading_platform_api.research.broad_hand import (
    TRADED,
    HandTrade,
    Outcome,
    first_inside,
)
from trading_platform_api.research.broad_trades import (
    ENTRY_DELAY,
    STRESS,
    in_owner_hours,
)
from trading_platform_api.research.event_calendar import Calendars
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.report import StudyError
from trading_platform_api.research.signal_page_fields import (
    at_signals,
    loss_at_stop_usdt,
)

D = Decimal
PRICE = D("0.00000001")
FIRST_CHECK, LAST_CHECK = 3 * HOUR_MS, 16 * HOUR_MS + 2 * QUARTER  # 08:30, 22:00
LAST_SIGNAL = 16 * HOUR_MS  # 21:30 Colombo: a later signal's entry is outside


class NotChecked(StudyError):
    """The signals cannot be worked out now. Never shown as "no signals"."""


def signal_id(member_key: str, coin: str, side: int, signal_at: int) -> str:
    """The same for the check and the record, whenever it is worked out."""
    return f"{member_key}:{coin}:{_side(side)}:{rec._iso_ms(signal_at)}"


def _with_loss(
    pages: dict[str, dict[str, Any]],
    keys: Mapping[str, str],
    taken: Iterable[HandTrade],
    about: Iterable[HandTrade] = (),
) -> dict[str, dict[str, Any]]:
    """Each page with its loss at the stop; None for a signal without a trade. A trade
    that has ended keeps the same block, so an entered trade can never lose it before its
    exit stands in the answer. ``about``: the estimates of signals still waiting."""

    def name(one: HandTrade) -> str:
        return signal_id(keys[one.member], one.coin, one.side, one.now)

    found = {name(one): loss_at_stop_usdt(one, about=True) for one in about}
    found |= {name(one): loss_at_stop_usdt(one) for one in taken}
    return {
        key: page | {"loss_at_stop_usdt": found.get(key)} for key, page in pages.items()
    }


def _named(
    signals: Iterable[tuple[str, Outcome]],
) -> dict[str, tuple[str, Outcome]]:
    return {
        signal_id(key, one.enter.coin, one.enter.side, one.now): (key, one)
        for key, one in signals
    }


def _side(side: int) -> str:
    return "long" if side > 0 else "short"


def _price(value: Decimal) -> str:
    return format(value.quantize(PRICE).normalize(), "f")


def stop_price(trade: HandTrade) -> Decimal:
    """``risk`` is what the stop-out costs on ``size``: the way from entry to stop."""
    return trade.legs[0].price_in * (1 - trade.side * trade.risk / trade.size)


def _row(key: str, trade: HandTrade) -> dict[str, Any]:
    return {
        "signal_id": signal_id(key, trade.coin, trade.side, trade.now),
        "member_key": key,
        "coin": trade.coin,
        "side": _side(trade.side),
        "signal_at": rec._iso_ms(trade.now),
        "entry_at": rec._iso_ms(trade.entry),
        "entry_price": _price(trade.legs[0].price_in),
        "stop_price": _price(stop_price(trade)),
        "size_usdt": rec._usdt(trade.size),
        "risk_usdt": rec._usdt(trade.risk),
    }


def _exit(trade: HandTrade) -> dict[str, Any]:
    return {
        "exit_at": rec._iso_ms(trade.out),
        "exit_price": _price(trade.legs[0].price_out),
        "exit_reason": trade.why,
    }


def _latest_exit(trade: HandTrade) -> str:
    """When its time is up, at a moment inside his hours."""
    return rec._iso_ms(first_inside(trade.due))


# ---- the days the record covers ----------------------------------------------------------


def reason_code(body: Mapping[str, Any], *, files_there: bool) -> str | None:
    """A short code beside ``status_reason``; None when the record is up to date."""
    status, reason = body["status"], body["status_reason"]
    if status == "NOT_FROZEN":
        missing = reason == "No freeze record yet."
        return "NO_FREEZE_RECORD" if missing else "FILES_UNREADABLE"
    if status == "WAITING_FOR_FIRST_DAY":
        return "FIRST_DAY_RUNNING"
    if status == "STOPPED":
        fell = body["stop"]["reason"] == "STOPPED_75_PERCENT"
        return "STOPPED_75_PERCENT" if fell else "DISCONTINUED"
    if status == "DATA_MISSING":
        if body["computed_through"] is not None:
            return "NEWER_DAY_NOT_IN"
        first = not files_there or reason.startswith("No input covers the first day")
        return "FIRST_DAY_NOT_IN" if first else "FILES_UNREADABLE"
    return None


def _not_taken(run: rec.HandRun, keys: Mapping[str, str]) -> list[dict[str, Any]]:
    """Each signal the record counts under ``skipped``, newest first. No result, on
    purpose: what it "would have made" is never worked out. Its values, entry and stop
    "for information" stand in ``pages``."""
    return [
        {
            "signal_id": signal_id(
                keys[one.member], one.enter.coin, one.enter.side, one.now
            ),
            "member_key": keys[one.member],
            "coin": one.enter.coin,
            "side": _side(one.enter.side),
            "signal_at": rec._iso_ms(one.now),
            "reason": one.what,
        }
        for one in sorted(run.group.skipped, key=lambda one: one.now, reverse=True)
    ]


def additions(
    rows: Mapping[str, rec.CoinRows] | None,
    frozen: rec.Frozen | None,
    body: Mapping[str, Any],
    calendars: Calendars = (),
) -> dict[str, Any]:
    """The record's trades one by one, for exactly the days of its answer ``body``."""
    if rows is None or frozen is None or body["computed_through"] is None:
        return {
            "finished_trades": None,
            "open_trades": None,
            "signals_not_taken": None,
            "safety_stop": None,
            "pages": {},
        }
    end = rec._parse(body["computed_through"])
    run = rec.hand_replay(rows, frozen, end)
    keys = {member.name: key for key, member in run.members.items()}
    trades = run.group.trades
    stop = body["stop"]
    if stop is not None:
        fell = stop["reason"] == "STOPPED_75_PERCENT"
        why = "group stop" if fell else "discontinued"
        trades = [
            rec.hand_close_at(run, rows, t, end, why) if t.is_open else t
            for t in trades
        ]
    finished = [t for t in trades if not t.is_open]
    positions = {
        (one["member"], one["coin"], one["side"], one["signal_at"]): one
        for one in body["main_result"]["group"]["present_positions"]
    }
    still = []
    for trade in trades:
        if trade.is_open:
            row = _row(keys[trade.member], trade)
            place = (trade.member, trade.coin, row["side"], row["signal_at"])
            still.append(
                positions[place]
                | {name: row[name] for name in ("signal_id", "member_key")}
                | {
                    "stop_price": row["stop_price"],
                    "latest_exit_at": _latest_exit(trade),
                }
            )
    series = rec.hand_series(trades, STRESS, frozen.start, end)
    highest = max([rec.BOOK, *(value for _, value in series)])
    newest = sorted(finished, key=lambda t: (t.out, t.entry), reverse=True)
    return {
        "finished_trades": {
            "count": len(finished),
            "gained": sum(t.net() > 0 for t in finished),
            "trades": [
                _row(keys[t.member], t)
                | _exit(t)
                | {"result_after_costs_1_5x_usdt": rec._usdt(t.net())}
                for t in newest
            ],
        },
        "open_trades": still,
        "signals_not_taken": _not_taken(run, keys),
        "safety_stop": {
            "highest_value_usdt": rec._usdt(highest),
            "stop_value_usdt": rec._usdt(rec.STOP_LEVEL * highest),
        },
        "pages": _with_loss(
            at_signals(
                run,
                rows,
                _named((keys[one.member], one) for one in run.group.outcomes),
                calendars,
                trades,
            ),
            keys,
            trades,
        ),
    }


# ---- the signals since then ----------------------------------------------------------------


def _checks(day: int) -> range:
    return range(day + FIRST_CHECK, day + LAST_CHECK + 1, 2 * QUARTER)


def wanted_cut(now: datetime) -> int:
    """The last moment up to ``now`` at which there is something to work out: each full
    hour a signal can come at (08:30 to 21:30 Colombo), and 30 minutes later, when the
    candle of its entry has closed."""
    at = rec._ms(now)
    today = rec._floor_day(at)
    return max(
        cut for day in (today - DAY_MS, today) for cut in _checks(day) if cut <= at
    )


def wanted_all_hours(now: datetime) -> int:
    """The same for the phone's messages: every full and half hour of the day."""
    at = rec._ms(now)
    return at - at % (2 * QUARTER)


def next_signal(now: datetime) -> int:
    """The next full hour at which a signal can come that he could take."""
    at = rec._ms(now)
    today = rec._floor_day(at)
    return min(
        moment
        for day in (today, today + DAY_MS)
        for moment in range(day + FIRST_CHECK, day + LAST_SIGNAL + 1, HOUR_MS)
        if moment > at
    )


def join(
    old: Sequence[Sequence[str]], new: Sequence[Sequence[str]], step: int, what: str
) -> list[Sequence[str]]:
    """The record's stored candles, then the newer ones. Where both have a candle it
    has to be the same one. After the record's last candle none may be missing; a hole
    in the record's own candles stays as it is, because the record counts."""
    if not old or not new:
        raise NotChecked(f"{what}: no candles.")
    last = int(old[-1][0])
    if int(new[0][0]) > last + step:
        raise NotChecked(f"{what}: candles are missing after {rec._iso_ms(last)}.")
    known = {int(row[0]): row for row in old}
    for row in new:
        held = known.get(int(row[0]))
        if held is not None and [D(x) for x in held[1:6]] != [D(x) for x in row[1:6]]:
            raise NotChecked(
                f"{what}: the candle of {rec._iso_ms(int(row[0]))} is not the record's."
            )
    after = [row for row in new if int(row[0]) > last]
    for place, row in enumerate(after, start=1):
        expected = last + place * step
        if int(row[0]) != expected:
            raise NotChecked(
                f"{what}: the candle of {rec._iso_ms(expected)} is missing."
            )
    return [*old, *after]


def closed_by(rows: rec.CoinRows, cut: int) -> rec.CoinRows:
    """Only what was complete at ``cut``."""
    return replace(
        rows,
        quarters=[r for r in rows.quarters if int(r[0]) + QUARTER <= cut],
        hours=[r for r in rows.hours if int(r[0]) + HOUR_MS <= cut],
        funding=[one for one in rows.funding if one[0] <= cut],
    )


@dataclass(frozen=True)
class Newer:
    """One coin's newer closed candles, from the API's own copies."""

    quarters: Sequence[Sequence[str]]
    hours: Sequence[Sequence[str]]
    funding: Sequence[tuple[int, Decimal]] = ()


def _joined(coin: str, old: rec.CoinRows, new: Newer) -> rec.CoinRows:
    last = old.funding[-1][0] if old.funding else 0
    return replace(
        old,
        quarters=join(old.quarters, new.quarters, QUARTER, f"{coin} 15m"),
        hours=join(old.hours, new.hours, HOUR_MS, f"{coin} 1h"),
        funding=[*old.funding, *(one for one in new.funding if one[0] > last)],
    )


def check(
    stored: Mapping[str, rec.CoinRows],
    newer: Mapping[str, Newer],
    frozen: rec.Frozen,
    now: datetime,
    calendars: Calendars = (),
) -> dict[str, Any]:
    """Every signal since the record's last day end, up to the last closed 15m candle."""
    since = max(frozen.start, min(rec.covered_end(one) for one in stored.values()))
    rows = {coin: _joined(coin, stored[coin], newer[coin]) for coin in rec.COINS}
    moment = rec._ms(now)
    cut = min(
        [moment - moment % QUARTER]
        + [int(one.quarters[-1][0]) + QUARTER for one in rows.values()]
    )
    wanted = wanted_cut(now)
    for coin, one in rows.items():
        hours_to = int(one.hours[-1][0]) + HOUR_MS
        if (
            int(one.quarters[-1][0]) + QUARTER < wanted
            or hours_to < cut - cut % HOUR_MS
        ):
            raise NotChecked(f"{coin}: the newest candle is not in yet.")
    if cut <= frozen.start:
        raise NotChecked("The record has not started yet.")
    rows = {coin: closed_by(one, cut) for coin, one in rows.items()}
    run = rec.hand_replay(rows, frozen, cut)
    keys = {member.name: key for key, member in run.members.items()}
    trades = run.group.trades
    found = {
        "since": rec._iso_ms(since),
        "candles_to": rec._iso_ms(cut),
        "trades": [_row(keys[t.member], t) for t in trades],
        "open": [
            signal_id(keys[t.member], t.coin, t.side, t.now)
            for t in trades
            if t.is_open
        ],
        # For a trade whose note is saved (``hand_paper_marks``): what funding has brought
        # (below zero: cost) up to the last payment in it: as
        # the replay counts, after the entry and before the cut. None: no payment so far.
        "funding": {
            signal_id(keys[t.member], t.coin, t.side, t.now): {
                "funding_so_far_usdt": rec._usdt(t.funding),
                "funding_counted_to": rec._iso_ms(paid[-1]) if paid else None,
            }
            for t in trades
            if t.is_open
            for paid in [[at for at, _ in rows[t.coin].funding if t.entry < at < t.out]]
        },
        # For the results so far only (``open_signals``): when its time is up.
        "latest_exits": {
            signal_id(keys[t.member], t.coin, t.side, t.now): _latest_exit(t)
            for t in trades
            if t.is_open
        },
        # For the phone only (``paper_messages``): the screen's answer leaves it out.
        "results": {
            signal_id(keys[t.member], t.coin, t.side, t.now): _exit(t)
            | {"result_usdt": rec._usdt(t.net())}
            for t in trades
            if not t.is_open
        },
    }
    days = rec.hand_series(trades, STRESS, frozen.start, rec._floor_day(cut))
    if rec.stop_day(rec._shares(days)) is not None or any(
        frozen.start < rec._ms(datetime.fromisoformat(f"{day}T00:00:00+00:00")) <= cut
        for day, _ in rec.DISCONTINUED
    ):
        return found | {
            "ended": True,
            "open": [],
            "signals": [],
            "exits": [],
            "pages": {},
        }
    made = {(t.member, t.now, t.coin, t.side): t for t in trades}
    signals, asked = [], []
    for said in run.group.outcomes:
        if said.now < since:
            continue
        asked.append((keys[said.member], said))
        key, enter = keys[said.member], said.enter
        trade = made.get((said.member, said.now, enter.coin, enter.side))
        base = _signal(key, enter.coin, enter.side, said.now)
        if said.what == TRADED and trade is not None:
            state = "ENTERED" if trade.is_open else "ENDED"
            base |= _row(key, trade) | {"state": state}
        else:
            base |= {"state": "NOT_TAKEN", "reason": said.what}
        signals.append(base)
    waiting, more, about = _waiting(rows, frozen, cut)
    signals += waiting
    return found | {
        "ended": False,
        "signals": signals,
        "exits": [
            {"signal_id": signal_id(keys[t.member], t.coin, t.side, t.now)} | _exit(t)
            for t in trades
            if not t.is_open and t.out >= since
        ],
        "pages": _with_loss(
            at_signals(run, rows, _named([*asked, *more]), calendars, trades),
            keys,
            trades,
            about,
        ),
    }


_EXACT = ("entry_price", "stop_price", "size_usdt", "risk_usdt")


def _signal(key: str, coin: str, side: int, now: int) -> dict[str, Any]:
    """``entry_price`` and the figures with it are exact or None. Estimates stand under
    ``about`` alone, so that the two cannot be mixed up."""
    return {
        "signal_id": signal_id(key, coin, side, now),
        "member_key": key,
        "coin": coin,
        "side": _side(side),
        "signal_at": rec._iso_ms(now),
        "entry_at": rec._iso_ms(now + ENTRY_DELAY),
        **dict.fromkeys(_EXACT),
        "about": None,
        "exact_at": rec._iso_ms(now + ENTRY_DELAY + QUARTER),
        "reason": None,
        "likely_reason": None,
    }


def _flat(rows: rec.CoinRows, cut: int, end: int) -> rec.CoinRows:
    """With the last known price standing still from ``cut`` to ``end``. Only for the
    "about" figures: these candles are never stored, shown or used for anything else."""
    price = rows.quarters[-1][4]
    still = [
        (str(at), price, price, price, price, "0") for at in range(cut, end, QUARTER)
    ]
    return replace(rows, quarters=[*rows.quarters, *still])


def _waiting(
    rows: Mapping[str, rec.CoinRows], frozen: rec.Frozen, cut: int
) -> tuple[list[dict[str, Any]], list[tuple[str, Outcome]], list[HandTrade]]:
    """Signals whose entry candle has not closed. Whether the record takes one, and at
    what price, is only known then. Until then "about": the record's own code as if the
    price stood still until the entry."""
    now = cut - cut % HOUR_MS
    entry = now + ENTRY_DELAY
    if entry < cut or not (in_owner_hours(now) and in_owner_hours(entry)):
        return [], [], []
    end = entry + QUARTER
    run = rec.hand_replay(
        {coin: _flat(one, cut, end) for coin, one in rows.items()}, frozen, end
    )
    keys = {member.name: key for key, member in run.members.items()}
    made = {(t.member, t.coin, t.side): t for t in run.group.trades if t.now == now}
    found, asked = [], []
    for said in run.group.outcomes:
        if said.now != now:
            continue
        key, enter = keys[said.member], said.enter
        one = _signal(key, enter.coin, enter.side, now) | {"state": "WAITING_FOR_ENTRY"}
        trade = made.get((said.member, enter.coin, enter.side))
        if trade is None:
            one["likely_reason"] = said.what
        else:
            row = _row(key, trade)
            one["about"] = {name: row[name] for name in _EXACT}
        found.append(one)
        asked.append((key, said))
    return found, asked, list(made.values())


# ---- the check beside the record -----------------------------------------------------------


def differences(
    checked: Mapping[str, Any], own: Iterable[Mapping[str, Any]], through: str
) -> list[dict[str, Any]]:
    """Trades on which a check and the record do not agree, for the time both cover.
    The record is the one that counts."""
    until = min(rec._parse(checked["candles_to"]), rec._parse(through))

    def by_id(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        return {
            row["signal_id"]: {"entry_at": row["entry_at"]}
            | {name: format(D(row[name]).normalize(), "f") for name in _EXACT}
            for row in rows
            if rec._parse(row["entry_at"]) < until
        }

    ours, theirs = by_id(checked["trades"]), by_id(own)
    return [
        {"signal_id": name, "check": ours.get(name), "record": theirs.get(name)}
        for name in sorted(ours.keys() | theirs.keys())
        if ours.get(name) != theirs.get(name)
    ]
