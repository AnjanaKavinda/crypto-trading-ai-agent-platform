"""What the desk shows of ``order-flow-paper-v1``: one row a signal (#516).

Two sources, never mixed: the live program's own log ("about") and the daily check's
``check/now.json`` ("final"). Every row keeps both, and says which one it follows. No
price of the moment is given as a figure, no count is summed over strategies, delays or
the two stops, and in the rehearsal there are counts only.

Pure functions; the route reads the files.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from trading_platform_api.order_flow_live import pages

DELAYS = (2, 30, 60, 120)
BY_HAND = 120
STOPS = ("close", "wide")
PUBLISHED_WITHIN_MS = 30_000
FEED_OLD_MS = 15_000
HOUR_MS, DAY_MS = 3_600_000, 86_400_000
FROM_MS, TO_MS = 3 * HOUR_MS, 17 * HOUR_MS  # 08:30 up to, not including, 22:30 Colombo
IN_TIME = "published within 30 seconds"
WITH, UNKNOWN, NOT_POSSIBLE, PRICE_ONLY = (
    "WITH_ORDER_FLOW",
    "ORDER_FLOW_NOT_KNOWN",
    "COULD_NOT_HAVE_TAKEN",
    "PRICE_PATTERN_ONLY",
)
GROUPS = (WITH, UNKNOWN, NOT_POSSIBLE, PRICE_ONLY)
WAITING, OPEN, ENDED, NOT_TAKEN, REFUSED, UNRESOLVED = (
    "WAITING",
    "OPEN",
    "ENDED",
    "NOT_TAKEN",
    "REFUSED_OVER_THE_CAP",
    "RESULT_NOT_KNOWN",
)
SIGNAL_FIELDS = (
    "id",
    "event",
    "strategy",
    "coin",
    "side",
    "d",
    "flag",
    "parts",
    "pattern",
    "volume",
    "trend_4h",
    "btc_28d",
    "provisional",
)


@dataclass
class Live:
    """Everything the live log holds on one signal."""

    signal: dict[str, Any]
    published: dict[str, Any] | None = None
    page: dict[str, Any] | None = None
    entries: dict[int, dict[str, Any]] = field(default_factory=dict)
    exits: dict[tuple[int, str], dict[str, Any]] = field(default_factory=dict)
    unresolved: dict[tuple[int, str], dict[str, Any]] = field(default_factory=dict)


def live_signals(lines: Iterable[Mapping[str, Any] | None]) -> dict[str, Live]:
    """By id. The first line on a thing stands; a later one never replaces it. Only a
    time of publishing goes, if the clock it rests on turned out to be wrong."""
    found: dict[str, Live] = {}
    wrong: set[int] = set()
    for line in lines:
        if line is None:
            continue
        if line["kind"] == "clock_wrong":
            wrong.add(line["clock_checked_at"])
        if not isinstance(line.get("id"), str):
            continue
        name, kind = line["id"], line["kind"]
        if kind == "signal":
            found.setdefault(name, Live(dict(line)))
            continue
        one = found.get(name)
        if one is None or line.get("limit", "plain") != "plain":
            continue
        if kind == "published" and one.published is None:
            one.published = dict(line)
        elif kind == "page" and one.page is None and line["d"] == one.signal["d"]:
            one.page = line["page"]
        elif kind == "entry":
            one.entries.setdefault(line["delay"], dict(line))
        elif kind == "exit":
            one.exits.setdefault((line["delay"], line["stop_kind"]), dict(line))
        elif kind == "unresolved":
            one.unresolved.setdefault((line["delay"], line["stop_kind"]), dict(line))
    for one in found.values():
        if one.published and one.published.get("clock_checked_at") in wrong:
            one.published["published_at"] = one.published["decided_at"] = None
    return found


def alert(live: Live | None, checked: Mapping[str, Any] | None) -> str:
    """The daily check's word once there is one, before that the log's own."""
    if checked is not None:
        return str(checked["alert"])
    assert live is not None
    said = live.published
    if said is not None and said.get("not_alerted"):
        return "not alerted"  # found after a start or a gap: never shown as new
    if said is None or said.get("published_at") is None:
        return "time not known"
    late = said["published_at"] - live.signal["d"] > PUBLISHED_WITHIN_MS
    return "late" if late else IN_TIME


def his_hours(decided: int, entry: int) -> bool:
    """D and the entry in his hours, on one UTC day."""
    same_day = decided // DAY_MS == entry // DAY_MS
    return same_day and all(FROM_MS <= at % DAY_MS < TO_MS for at in (decided, entry))


# ---- one trade: one stop at one delay --------------------------------------------


def _percent(ratio: Any) -> str | None:
    return None if ratio is None else format(Decimal(str(ratio)) * 100, ".1f")


def _result(end: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if end is None:
        return None
    return {
        "reason": end["reason"],
        "ended_at": end["at"],
        "result_1x_usdt": end["result_1x"],
        "result_1_5x_usdt": end["result_1_5x"],
        "exit_cost_assumed": bool(end.get("exit_cost_assumed")),
    }


def trade(
    signal: Mapping[str, Any],
    live: Live | None,
    checked: Mapping[str, Any] | None,
    running: Mapping[tuple[str, int, str], Mapping[str, Any]],
    delay: int,
    stop: str,
) -> dict[str, Any]:
    """The final word where the check has one; before that the live one, "about"."""
    final_entry = next(
        (e for e in (checked or {}).get("entries") or [] if e["delay"] == delay), None
    )
    live_entry = live.entries.get(delay) if live else None
    entry = final_entry or live_entry
    now = running.get((signal["id"], delay, stop))
    row: dict[str, Any] = {
        "delay_seconds": delay,
        "stop_kind": stop,
        "same_trade": bool(entry and entry.get("same_trade")),
        "state": WAITING,
        "reason": None,
        "planned_entry_at": signal["d"] + delay * 1000,
        "entry": None,
        "entered_at": None,
        "stop": None,
        "target": None,
        "limit_at": None,
        "size": None,
        "cost_percent": None,
        "about": None,
        "final": None,
        "is_final": False,
    }
    if entry is None:
        if now is not None and now["state"] == "unresolved":
            row["state"] = UNRESOLVED
        return row
    row["entered_at"] = entry.get("entered_at")
    if entry["state"] != "entered":
        row |= {"state": NOT_TAKEN, "reason": entry["state"]}
        row["is_final"] = final_entry is not None
        return row
    row["entry"] = entry["price"]
    plan = entry["stops"][stop]
    row["cost_percent"] = _percent(plan.get("cost_ratio"))
    if plan["state"] != "open":
        refused = plan["state"] == "over the cap"
        row |= {"state": REFUSED if refused else NOT_TAKEN, "reason": plan["state"]}
        row["is_final"] = final_entry is not None
        return row
    row |= {name: plan[name] for name in ("stop", "target", "limit_at", "size")}
    ended = live.exits.get((delay, stop)) if live else None
    lost = live is not None and (delay, stop) in live.unresolved
    if ended is not None:
        row["about"] = _result(ended)
    elif now is not None and now["state"] == "open":
        row["about"] = {
            "reason": None,
            "ended_at": None,
            "result_1x_usdt": now["about_1x"],
            "result_1_5x_usdt": now["about_1_5x"],
            "price_at": now["price_at"],
            "place": now.get("place"),  # 0 at the stop, 1 at the target
        }
    result = plan.get("result") if final_entry is not None else None
    if isinstance(result, Mapping):
        row |= {"state": ENDED, "final": _result(result), "is_final": True}
    elif result == "unresolved":
        row |= {"state": UNRESOLVED, "is_final": True, "about": None}
    elif ended is not None:
        row["state"] = ENDED
    elif lost or (now is not None and now["state"] == "unresolved"):
        row |= {"state": UNRESOLVED, "about": None}
    else:
        row["state"] = OPEN
    return row


# ---- one signal ------------------------------------------------------------------


def _group(flag: str, said: str) -> str:
    if said != IN_TIME:
        return NOT_POSSIBLE
    return {"yes": WITH, "no": PRICE_ONLY}.get(flag, UNKNOWN)


def row(
    live: Live | None,
    checked: Mapping[str, Any] | None,
    running: Mapping[tuple[str, int, str], Mapping[str, Any]],
    seen: Mapping[str, int],
    *,
    unconfirmed: bool = False,
) -> dict[str, Any]:
    signal = checked if checked is not None else live.signal if live else None
    assert signal is not None
    said = alert(live, checked)
    trades = [
        trade(signal, live, checked, running, delay, stop)
        for delay in DELAYS
        for stop in STOPS
    ]
    if unconfirmed:  # the check did not find it: it has no result and is not counted
        for one in trades:
            one["about"] = None
    close, wide = (
        next(t for t in trades if t["delay_seconds"] == BY_HAND and t["stop_kind"] == s)
        for s in STOPS
    )
    over = [_over(line) for line in (close, wide)]
    final = close["is_final"] and wide["is_final"]
    outcome = None
    if final and close["final"] is not None and not unconfirmed:
        result = Decimal(close["final"]["result_1_5x_usdt"])
        outcome = "WIN" if result > 0 else "LOSS" if result < 0 else "EVEN"
    published = live.published if live else None
    marks = list((checked or {}).get("marks") or [])
    if (
        live is not None
        and live.signal.get("provisional")
        and "provisional" not in marks
    ):
        marks.append("provisional")
    if checked is not None and checked.get("book_part_differed"):
        marks.append("book part differed")
    if live is not None and checked is not None and said == "changed":
        marks.append("changed by the check")
    entered = close["entered_at"] or wide["entered_at"] or close["planned_entry_at"]
    name = signal["id"]
    return {
        **{key: signal.get(key) for key in SIGNAL_FIELDS},
        "group": _group(signal["flag"], said),
        "in_his_hours": his_hours(signal["d"], entered),
        "alert": said,
        "times": {
            "pattern_complete": signal["d"],
            "input_ready": (published or {}).get("input_ready_at"),
            "decided": (published or {}).get("decided_at"),
            "published": (published or {}).get("published_at"),
            "seen": seen.get(name),
            "planned_entry": signal["d"] + BY_HAND * 1000,
        },
        "live_flag": live.signal["flag"] if live else None,
        "in_the_check": checked is not None,
        "confirmed": False if unconfirmed else True if checked is not None else None,
        "marks": marks,
        # Only once checked: 4h candles of the exchange in place of our own (OF2).
        "replacement_candles": None
        if checked is None
        else {
            "among_the_42": checked.get("replacement_candles"),
            "in_the_averages": checked.get("replacement_candles_in_averages"),
            "live_had_them": checked.get("live_had_replacement_candles"),
        },
        "trades": trades,
        "page": _page(live, signal["d"]),
        "tab": "CLOSED" if unconfirmed or all(over) else "ACTIVE",
        "outcome": outcome,
        "final": final,
        "can_be_seen": said == IN_TIME
        and not unconfirmed
        and not all(over)
        and name not in seen,
    }


def _page(live: Live | None, d: int) -> dict[str, Any]:
    """Levels and event risk known at the signal. Not saved for this D: not known."""
    if live is not None and live.page is not None and live.signal["d"] == d:
        return live.page
    return pages.page({}, d)


def _over(line: Mapping[str, Any]) -> bool:
    """Ended for the buttons. A trade that only the live feed lost is still open."""
    if line["state"] == UNRESOLVED:
        return bool(line["is_final"])
    return line["state"] in (ENDED, NOT_TAKEN, REFUSED)


def _beside_others(rows: Sequence[dict[str, Any]]) -> None:
    """With or against an open order-flow trade in the same coin, at D."""

    def until(one: Mapping[str, Any]) -> float:
        ends = []
        for t in one["trades"]:
            if t["delay_seconds"] != BY_HAND:
                continue
            end = t["final"] or (t["about"] if t["state"] == ENDED else None)
            if end is not None:
                ends.append(float(end["ended_at"]))
            elif t["state"] in (NOT_TAKEN, REFUSED):
                ends.append(float(one["d"]))
            else:
                ends.append(float("inf"))
        return max(ends)

    ends = {one["id"]: until(one) for one in rows}
    for one in rows:
        sides = {
            "with" if other["side"] == one["side"] else "against"
            for other in rows
            if other["coin"] == one["coin"]
            and other["id"] != one["id"]
            and other["d"] < one["d"] < ends[other["id"]]
            and other["confirmed"] is not False
        }
        one["beside_open_trade"] = (
            "with and against" if len(sides) == 2 else next(iter(sides), None)
        )


def rows(
    live: Mapping[str, Live],
    check: Mapping[str, Any] | None,
    running: Iterable[Mapping[str, Any]],
    seen: Mapping[str, int],
) -> list[dict[str, Any]]:
    """Every signal once, newest first. A live one that the check found with another D
    or flag is the check's row, with the live figures beside it."""
    now = {
        (t["id"], t["delay"], t["stop_kind"]): t for t in running if "stop_kind" in t
    }  # a waiting entry has no stop yet
    checked = {one["id"]: one for one in (check or {}).get("signals") or []}
    only = {one["id"] for one in (check or {}).get("live_only") or []}
    by_event = {one["event"]: one for one in checked.values()}
    found: list[dict[str, Any]] = []
    used: set[str] = set()
    for name, one in live.items():
        if name in checked or name in only:
            continue
        other = by_event.get(one.signal["event"])
        if other is not None and other["id"] not in live:
            used.add(other["id"])
            found.append(row(one, other, now, seen))
        else:
            found.append(row(one, None, now, seen))
    for name in only:
        if name in live:
            found.append(row(live[name], None, now, seen, unconfirmed=True))
    for name, final in checked.items():
        if name not in used:
            found.append(row(live.get(name), final, now, seen))
    found.sort(key=lambda one: (-one["d"], one["id"]))
    _beside_others(found)
    return found


def counts(found: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """Each group apart, for his hours and for all hours. Never one sum."""
    return {
        view: {
            group: sum(
                one["group"] == group
                and one["confirmed"] is not False
                and (view == "all_hours" or one["in_his_hours"])
                for one in found
            )
            for group in GROUPS
        }
        for view in ("his_hours", "all_hours")
    }


# ---- the feed and the rehearsal --------------------------------------------------


def feed(
    health: Mapping[str, Any] | None, off: Sequence[Mapping[str, int]], now: int
) -> dict[str, Any]:
    """``now``: this computer's clock, as ``health["wall_at"]`` is."""
    if health is None:
        return {"state": "NOT_RUNNING", "since": None, "off": list(off), "coins": None}
    old = now - health["wall_at"] > FEED_OLD_MS
    lost = [
        stream["lost_since"]
        for coin in health["coins"].values()
        for stream in coin.values()
        if stream["lost_since"] is not None
    ]
    waiting = health["state"] != "RUNNING"
    return {
        "state": "NOT_RUNNING" if waiting else "LOST" if old or lost else "OK",
        "since": health["updated_at"] if old else min(lost, default=None),
        "waiting_for": health.get("waiting_for"),
        "coins": health["coins"],
        "last_message_at": health["last_message_at"],
        "running_since": health["running_since"],
        "clock_difference_ms": health["clock_difference_ms"],
        "clock_checked_at": health["clock_checked_at"],
        "as_of": health["updated_at"],
        "off": list(off),
    }


def off_times(lines: Iterable[Mapping[str, Any] | None]) -> list[dict[str, int]]:
    return [
        {"from": line["off_since"], "to": line["written_at"]}
        for line in lines
        if line is not None and line["kind"] == "started" and line.get("off_since")
    ]


def rehearsal(
    live: Mapping[str, Live], check: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Counts only: no price, no side, no stop, no result."""
    signals = [one.signal for one in live.values()]
    waits = sorted(
        one.published["published_at"] - one.signal["d"]
        for one in live.values()
        if one.published and one.published.get("published_at") is not None
    )
    parts = Counter(
        (s["strategy"], part["name"], part["state"])
        for s in signals
        for part in s["parts"]
    )
    return {
        "live_signals": [
            {"strategy": strategy, "coin": coin, "hour_utc": hour, "count": count}
            for (strategy, coin, hour), count in sorted(
                Counter(
                    (
                        s["strategy"],
                        s["coin"],
                        datetime.fromtimestamp(s["d"] / 1000, UTC).hour,
                    )
                    for s in signals
                ).items()
            )
        ],
        "parts": [
            {"strategy": strategy, "part": part, "state": state, "count": count}
            for (strategy, part, state), count in sorted(parts.items())
        ],
        "published_after_ms": {
            "count": len(waits),
            "middle": waits[len(waits) // 2] if waits else None,
            "longest": waits[-1] if waits else None,
            "within_30_seconds": sum(w <= PUBLISHED_WITHIN_MS for w in waits),
        },
        "check": (check or {}).get("counts"),
    }
