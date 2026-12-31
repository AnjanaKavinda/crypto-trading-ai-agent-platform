"""Order-flow paper record: the monthly comparison and the file the desk reads.

The comparison was fixed before the start (section 6 of the text): for each strategy,
view, stop and delay the trades with the flag "yes" against those with the flag "no",
from the signal list, in USDT a trade and in multiples of the planned loss. Under 100
comparable trades, or under 40 in either group, there is no figure. Nothing is summed
over strategies, delays, cost levels or stops, and there is no word of success.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from trading_platform_api.research.flow_paper_accounts import (
    ALL,
    HIS,
    STRATEGIES,
    Book,
    settle,
)
from trading_platform_api.research.flow_paper_events import SECOND
from trading_platform_api.research.flow_paper_rules import (
    NO,
    OF1,
    OF2,
    OF3,
    UNKNOWN,
    YES,
    day_of,
)
from trading_platform_api.research.flow_paper_trades import (
    DELAYS,
    ENTERED,
    FLOORS,
    OPEN,
    PLAIN,
    UNRESOLVED,
    WAITING,
    in_his_hours,
)

D = Decimal
Fact = Mapping[str, Any]
LEAST, LEAST_EACH = 100, 40
TOO_FEW = "too few to say"
STILL_OPEN = "still open"
FINE = D("0.0001")
REPAIRED_MARK = "repaired from public trades"


def in_view(signal: Fact, delay: int, view: str) -> bool:
    """His hours: D and the planned entry, on one day."""
    if view == ALL:
        return True
    d = int(signal["d"])
    due = d + delay * SECOND
    return in_his_hours(d) and in_his_hours(due) and day_of(d) == day_of(due)


def outcome(book: Book, signal: str, stop: str) -> tuple[str, Fact | None]:
    """What one trade of the signal list came to: a word, and its end."""
    entry = book.entries.get(signal)
    if entry is None:
        return WAITING, None
    if entry["state"] != ENTERED:
        return str(entry["state"]), None
    leg = entry["stops"][stop]
    if leg["state"] != OPEN:
        return str(leg["state"]), None
    key = (signal, stop, PLAIN)
    end = book.ends.get(key)
    if end is not None:
        return "ended", end
    return (UNRESOLVED if key in book.lost else STILL_OPEN), None


def _group(ends: Sequence[Fact], with_figures: bool) -> dict[str, Any]:
    found: dict[str, Any] = {"trades": len(ends)}
    if with_figures and ends:
        for name, key in (
            ("usdt_a_trade_1_5x", "result_1_5x"),
            ("usdt_a_trade_1x", "result_1x"),
            ("planned_losses_a_trade", "planned_multiple"),
        ):
            mean = sum((D(end[key]) for end in ends), D(0)) / len(ends)
            found[name] = str(mean.quantize(FINE))
        found["winners"] = sum(1 for end in ends if D(end["result_1_5x"]) > 0)
    return found


def _compare(yes: Sequence[Fact], no: Sequence[Fact]) -> dict[str, Any]:
    enough = len(yes) + len(no) >= LEAST and min(len(yes), len(no)) >= LEAST_EACH
    return {
        "word": None if enough else TOO_FEW,
        "yes": _group(yes, enough),
        "no": _group(no, enough),
    }


def _state(signal: Fact, part: str) -> str:
    return next(p["state"] for p in signal["parts"] if p["name"] == part)


def comparison(
    facts: Sequence[Fact], until: int, start: int, with_of3: bool, whole_month: bool
) -> dict[str, Any]:
    """Everything known strictly before ``until``."""
    known = [fact for fact in facts if fact["at"] < until]
    rows = []
    for delay in DELAYS:
        book = settle(known, delay)
        for strategy in STRATEGIES if with_of3 else (OF1, OF2):
            for view in (HIS, ALL):
                for stop in FLOORS:
                    rows.append(_row(book, strategy, view, stop, delay))
    return {
        "from": start,
        "until": until,
        "part_month": not whole_month,
        "needed": {"comparable": LEAST, "in_each_group": LEAST_EACH},
        "rows": rows,
    }


def _row(book: Book, strategy: str, view: str, stop: str, delay: int) -> dict[str, Any]:
    ends: dict[str, list[tuple[Fact, Fact]]] = {YES: [], NO: []}
    aside: Counter[str] = Counter()
    signals = 0
    for signal in book.signals.values():
        if signal["strategy"] != strategy or not in_view(signal, delay, view):
            continue
        if signal.get("ended_for_lost_data"):
            aside["after the end for lost data"] += 1
            continue
        signals += 1
        word, end = outcome(book, signal["id"], stop)
        if end is None:
            aside[word] += 1
        elif signal["flag"] == UNKNOWN:
            aside["order flow not known"] += 1
        else:
            ends[signal["flag"]].append((signal, end))

    def of(test: Callable[[Fact], bool]) -> list[Fact]:
        return [end for group in ends.values() for signal, end in group if test(signal)]

    row = {
        "strategy": strategy,
        "view": view,
        "stop": stop,
        "delay": delay,
        "signals": signals,
        "not_compared": dict(sorted(aside.items())),
        **_compare([e for _, e in ends[YES]], [e for _, e in ends[NO]]),
    }
    if strategy == OF2:
        row["each_test_apart"] = {
            part: _compare(
                of(lambda s, p=part: _state(s, p) == YES),  # type: ignore[misc]
                of(lambda s, p=part: _state(s, p) == NO),  # type: ignore[misc]
            )
            for part in ("heavy_a", "heavy_b")
        }
    if strategy == OF3:
        row["four_combinations"] = [
            {
                "heavy": heavy,
                "thin": thin,
                **_group(
                    found := of(
                        lambda s, h=heavy, t=thin: (  # type: ignore[misc]
                            _state(s, "heavy") == h and _state(s, "thin") == t
                        )
                    ),
                    row["word"] is None and len(found) >= LEAST_EACH,
                ),
            }
            for heavy in (YES, NO)
            for thin in (YES, NO)
        ]
    return row


# ---- the desk's file ---------------------------------------------------------------


def desk_signals(
    facts: Sequence[Fact], gone: Callable[[int], bool] = lambda _: False
) -> list[dict[str, Any]]:
    """Each signal with its alert, its four entries and what each stop came to.
    ``gone``: whether the raw files of that day are no longer held."""
    books = {delay: settle(facts, delay) for delay in DELAYS}
    alerts = {f["id"]: f for f in facts if f["kind"] == "alert"}
    found = []
    for name, signal in books[DELAYS[0]].signals.items():
        said = alerts[name]
        marks = set()
        if signal.get("ended_for_lost_data"):
            marks.add("after the end for lost data")
        if said["live_provisional"]:
            marks.add("provisional")
        if signal.get("replacement_candles"):
            marks.add("used a replacement 4h candle")
        if gone(day_of(signal["d"])):
            marks.add("raw files no longer held")
        entries = []
        for delay, book in books.items():
            entry = book.entries.get(name)
            if entry is None:
                continue
            stops = {}
            for stop, leg in entry["stops"].items():
                word, end = outcome(book, name, stop)
                stops[stop] = {**leg, "result": end}
                if word == UNRESOLVED:
                    stops[stop]["result"] = UNRESOLVED
                if end is not None and end.get("repaired"):
                    marks.add(REPAIRED_MARK)
                if end is not None and end["exit_cost_assumed"]:
                    marks.add("exit cost assumed")
            entries.append({**entry, "stops": stops})
        found.append(
            {
                **signal,
                "alert": said["state"],
                "published_at": said["published_at"],
                "live_flag": said["live_flag"],
                "book_part_differed": said["book_part_differed"],
                "live_had_replacement_candles": said["live_had_replacement_candles"],
                "entries": entries,
                "marks": sorted(marks),
            }
        )
    return found


def rehearsal_counts(facts: Iterable[Fact]) -> dict[str, Any]:
    """How often, never which way and never what it came to."""
    facts = list(facts)
    signals = [fact for fact in facts if fact["kind"] == "signal"]
    hours = Counter(
        (s["strategy"], s["coin"], datetime.fromtimestamp(s["d"] / 1000, UTC).hour)
        for s in signals
    )
    parts = Counter(
        (s["strategy"], part["name"], part["state"])
        for s in signals
        for part in s["parts"]
    )
    flags = Counter((s["strategy"], s["flag"]) for s in signals)
    lost = Counter((f["strategy"], f["reason"]) for f in facts if f["kind"] == "lost")
    alerts = Counter(f["state"] for f in facts if f["kind"] == "alert")
    return {
        "signals": len(signals),
        "by_hour_utc": [
            {"strategy": s, "coin": c, "hour": h, "count": n}
            for (s, c, h), n in sorted(hours.items())
        ],
        "parts": [
            {"strategy": s, "part": p, "state": state, "count": n}
            for (s, p, state), n in sorted(parts.items())
        ],
        "flags": [
            {"strategy": s, "flag": flag, "count": n}
            for (s, flag), n in sorted(flags.items())
        ],
        "no_pattern_for_lost_data": [
            {"strategy": s, "reason": why, "count": n}
            for (s, why), n in sorted(lost.items())
        ],
        "live_against_check": dict(sorted(alerts.items()))
        | {"live only": sum(1 for f in facts if f["kind"] == "live_only")},
    }
