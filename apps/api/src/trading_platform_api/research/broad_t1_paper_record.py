"""`t1-10-against-30-paper-v1`: the commands of the record.

- ``self-check``: the whole way on synthetic data, recounted.
- ``old-years``: does this program take the same trades as the closed old-years study?
  It says "same" or "not the same" and shows no figure. Needs the owner's own yes.
- ``freeze``: everything that is fixed. Opens no candle file.
- ``start``: after the owner's yes and before S: S, E and the warm-up rows so far.
- ``day``: every day, beside the daily check: fetch, store, replay, one status file.
- ``gone`` and ``discontinue``: enter what a comment on #516 has recorded.
- ``report``: once after 12 months, for information. ``judge``: once, when a daily
  run has found the deciding day.

The record's folder holds ``freeze.json``, ``start.json``, ``runs/`` and
``status.json``. SIMULATED: no order path, no exchange key.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_check_coins as first_check
from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research import broad_t1_ideas_study as old
from trading_platform_api.research import broad_t1_paper as paper
from trading_platform_api.research import broad_t1_paper_archive as payments
from trading_platform_api.research import broad_t1_paper_data as data
from trading_platform_api.research.broad_check_coins import _need
from trading_platform_api.research.broad_data import DAY_MS, QUARTER, load
from trading_platform_api.research.broad_extra import RULES_FILE, read_rules
from trading_platform_api.research.broad_files import REPORT as OLD_FILES
from trading_platform_api.research.broad_files import SCREEN_END, stamp
from trading_platform_api.research.broad_files import STUDY as BROAD
from trading_platform_api.research.broad_sealed import _bytes
from trading_platform_api.research.broad_t1_paper import (
    COINS,
    HOURS,
    STUDY,
    TEN,
    THIRTY,
    WARM_UP,
    State,
)
from trading_platform_api.research.broad_t1_paper_data import Clock, Fetch, Run, Store
from trading_platform_api.research.broad_trades import Minimums, cost_a_side
from trading_platform_api.research.crowded_positioning import http_get
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.long_run import low_priority, only_one, write_whole
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)

D = Decimal
LABEL = "Paper comparison: simulated, nothing passed, no advice"
TEXT, APPROVAL, BUILD, NOTE, NOTE_APPROVAL = (
    f"issuecomment-{n}"
    for n in (8182842079, 8189463505, 8194697071, 8194856068, 8196536046)
)
TEXTS = {
    "broad-signal-t1-paper.md": (
        TEXT,
        "8542fc3f9011727a98a84bfb20c14a69a265c637843c38da1576d784dd345847",  # pragma: allowlist secret
    ),
    "broad-signal-t1-paper-approval.md": (
        APPROVAL,
        "0e7b781343d018c9d333c77fcd68dbafdc844b6edaed6240c3f1e0ffa1447c85",  # pragma: allowlist secret
    ),
    "broad-signal-t1-paper-readings.md": (
        NOTE,
        "7f59df8dd40800f91c77ea0922c2c3ffd81e4e8da0fd3fb7dcaaec9aff4a5810",  # pragma: allowlist secret
    ),
    "broad-signal-t1-paper-readings-approval.md": (
        NOTE_APPROVAL,
        "8979a6fe98dac8b78979239cc503235492e659d2c14164680e90f722007e59ca",  # pragma: allowlist secret
    ),
    "broad-signal-t1-paper-build-approval.md": (
        BUILD,
        "47a65efc9a5b6b39ff975d01998abc565d2b097cde128fa2e8674bdcde827000",  # pragma: allowlist secret
    ),
}
# The owner may choose otherwise before the freeze: the daily line and the status file
# then also give both accounts' results.
MONEY_IN_DAILY_LINE = False
MARKER = "<!-- owner-answer:" + STUDY + "-{} -->"

FREEZE, START, STATUS = "freeze.json", "start.json", "status.json"
REPORT, RESULT = "t1-paper-12-months", "t1-paper-result"
CHECK_AFTER = 30 * DAY_MS
SETTLED = 5 * 60_000  # a candle is asked for when it has been over this long


# ---- the owner's yes, as saved from #516 ------------------------------------------------------------


@dataclass(frozen=True)
class Yes:
    address: str
    created: int
    sha256: str  # of the text


def read_yes(path: Path | None, what: str, *names: str) -> Yes:
    """A comment saved whole with ``gh api``, as json. It must begin with the marker of
    this very step and name ``names``. That the words are the owner's a person checks."""
    if path is None or not path.is_file():
        raise ReadOnlyError(
            f"NEEDS_A_YES: give --yes, the json of the #516 comment for {what}"
        )
    raw = path.read_bytes()
    try:  # Windows PowerShell saves what a command prints as UTF-16
        wide = raw[:2] in (b"\xff\xfe", b"\xfe\xff")
        found = json.loads(raw.decode("utf-16" if wide else "utf-8-sig"))
        address, body = str(found["html_url"]), str(found["body"])
        moment = datetime.fromisoformat(found["created_at"].replace("Z", "+00:00"))
        created = int(moment.timestamp() * 1000)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ReadOnlyError("WRONG_APPROVAL: that file is no saved comment") from None
    library.require_yes(address, what)
    if body.splitlines()[:1] != [MARKER.format(what)]:
        raise ReadOnlyError(f"WRONG_APPROVAL: that comment is not the one for {what}")
    if any(name not in body for name in names):
        raise ReadOnlyError(f"WRONG_APPROVAL: that comment does not name {names[0]}")
    return Yes(address, created, hashlib.sha256(body.encode()).hexdigest())


# ---- freeze and start ----------------------------------------------------------------------------------


def freeze_facts(
    commit: str,
    minimums: Mapping[str, Minimums],
    rules_sha256: str,
    read_on: str,
    yes: Yes,
    now: int,
) -> dict[str, Any]:
    if not set(COINS) <= set(minimums):
        raise ReadOnlyError("WRONG_RULES: a coin is missing")
    pinned = library.TEXTS | library.HAND_TEXTS | library.T1_TEXTS | TEXTS
    return {
        "study": STUDY,
        "label": LABEL,
        "text": TEXT,
        "texts_sha256": {f"{n} ({at})": sha for n, (at, sha) in pinned.items()},
        "code_commit": commit,
        "approval_of_the_freeze": yes.address,
        "written_at_ms": now,
        "written_at": stamp(now),
        "start_rule": "S: the first 00:00 UTC after the comment with the yes to the start,"
        " not before 2027-01-01. E: S plus 24 calendar months, outside.",
        "coins": list(COINS),
        "limit_in_hours": dict(HOURS),
        "last_entry_rule": "entry plus 720 hours before E, in both accounts",
        "warm_up_days": WARM_UP // DAY_MS,
        "judged_at_costs": "1.5x fee and slippage, funding as settled",
        "sources": {
            "candles": "Binance USD-M perpetuals, /fapi/v1/klines, 15m and 1h",
            "funding": "Binance /fapi/v1/fundingRate; where payments are missing or in"
            " between, the times of data.binance.vision's monthly fundingRate files",
            "whole_list_of_payments": "asked again after"
            f" {data.LIST_AGAIN // DAY_MS} days, daily while a stop waits for its check,"
            " and on every checking day",
            "checks": "each row by futures_data.RowValidator; a missing row is listed,"
            " anything else that is wrong refuses the fetch of that coin",
            "warm_up": "copied once from the running paper record's folder",
        },
        "missing_steps_allowed": data.MOST_STEPS,
        "check": "the UTC date of a day plus 30 days, with the rows received by its end"
        " and its own answers",
        "order_minimums": {
            coin: [
                str(getattr(minimums[coin], name))
                for name in ("notional", "step", "quantity")
            ]
            for coin in COINS
        },
        "order_minimums_sha256": rules_sha256,
        "order_minimums_read_on": read_on,
        "money_in_the_daily_line": MONEY_IN_DAILY_LINE,
        "readings": list(paper.READINGS),
    }


@dataclass(frozen=True)
class Plan:
    """What the two records fix."""

    start: int
    end: int
    minimums: Mapping[str, Minimums]
    record: str  # the sha256 of the start record
    commit: str
    money: bool = MONEY_IN_DAILY_LINE
    synthetic: bool = False

    @property
    def first(self) -> int:
        return self.start - WARM_UP


def _json(path: Path, sha256: str | None = None) -> tuple[dict[str, Any], str]:
    if not path.is_file():
        raise ReadOnlyError(f"NO_RECORD: {path.name} is not here")
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if sha256 is not None and digest != sha256:
        raise ReadOnlyError(f"WRONG_RECORD: {path.name} is not the one that was posted")
    try:
        found = json.loads(raw)
        if found["study"] != STUDY:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ReadOnlyError(f"WRONG_RECORD: {path.name}") from None
    return found, digest


def start_of(yes: Yes, frozen: Mapping[str, Any], now: int) -> int:
    """Section 4 and reading 11."""
    if yes.created <= frozen["written_at_ms"]:
        raise ReadOnlyError("WRONG_APPROVAL: that yes is older than the freeze record")
    start = max(yes.created - yes.created % DAY_MS + DAY_MS, paper.NOT_BEFORE)
    if now >= start:
        raise ReadOnlyError(
            "NEEDS_A_NEW_YES: the day that this yes would have started has begun"
        )
    return start


def begin(
    folder: Path,
    yes: Yes,
    commit: str,
    freeze_sha256: str,
    now: int,
    warm: Callable[[], Mapping[str, Any]],
    clock: Clock | None = None,
) -> tuple[str, int, int]:
    """Before S: the start record, and the warm-up rows that exist so far."""
    frozen, _ = _json(folder / FREEZE, freeze_sha256)
    same_code(frozen, commit)
    if (folder / START).exists() or (folder / data.RUNS).exists():
        raise ReadOnlyError("STARTED_BEFORE: the record has its start record")
    start = start_of(yes, frozen, now)
    store, run = Store(), Run(now)
    data.warm_up(store, run, warm(), start - WARM_UP, min(now, start))
    store.add(
        {
            "ran_at_ms": now,
            "rows": {f"{c} {k}": rows for (c, k), rows in run.rows.items()},
            "asked": {},
            "changed": [],
            "events": [],
            "archive": [],
            "number": 0,
        }
    )
    until = now - now % HOUR_MS
    empty = [c for c in COINS if not all(store.rows[c, k] for k in data.CANDLES)]
    lacking = empty or paper.not_set_up(
        paper.market_of(store.all_rows(), start, until), until
    )
    if lacking:
        raise ReadOnlyError(
            f"NOT_SET_UP: too few warm-up candles for {', '.join(lacking)}"
        )
    end = paper.end_of(start)
    start_of(yes, frozen, run.tick(clock))  # the copy took time: is it still before S?
    record = _bytes(
        {
            "study": STUDY,
            "freeze_sha256": freeze_sha256,
            "approval_of_the_start": yes.address,
            "approval_created_at": stamp(yes.created),
            "approval_text_sha256": yes.sha256,
            "start_ms": start,
            "start": stamp(start),
            "end_ms": end,
            "end": stamp(end),
            "warm_up_from": stamp(start - WARM_UP),
            "written_at": stamp(run.at),
            "code_commit": commit,
        }
    )
    digest = hashlib.sha256(record).hexdigest()
    write_whole(folder / START, record)
    data.save(folder, Store(), run, digest)
    return digest, start, end


def same_code(frozen: Mapping[str, Any], commit: str) -> None:
    if frozen["code_commit"] != commit:
        raise ReadOnlyError(
            "OTHER_CODE: this record runs from its own checkout at the frozen commit"
        )


def plan_of(folder: Path, start_sha256: str, commit: str) -> Plan:
    started, digest = _json(folder / START, start_sha256)
    frozen, _ = _json(folder / FREEZE, started["freeze_sha256"])
    same_code(frozen, commit)
    minimums = {
        coin: Minimums(*(D(x) for x in values))
        for coin, values in frozen["order_minimums"].items()
    }
    return Plan(
        started["start_ms"],
        started["end_ms"],
        minimums,
        digest,
        commit,
        frozen["money_in_the_daily_line"],
    )


# ---- the daily step --------------------------------------------------------------------------------------


def state_at(plan: Plan, store: Store, end: int) -> State:
    return paper.state_of(
        store.all_rows(), plan.minimums, plan.start, plan.end, end, store.gone,
        plan.synthetic,
    )  # fmt: skip


def check_of(end: int) -> int:
    """00:00 UTC of the date on which the day that ends at ``end`` is checked."""
    return end - DAY_MS + CHECK_AFTER


STOP, EARLIER, LAST_DAY = "a stop", "a stop on an earlier day", "the last day before E"


@dataclass(frozen=True)
class Decision:
    """The end of the record, for good."""

    date: int  # of the check
    limit: int  # the end of the day that was checked
    how: str


def decision(store: Store) -> Decision | None:
    for one in store.events:
        if one["what"] == "decided":
            return Decision(one["date_ms"], one["limit_ms"], one["how"])
    return None


def first_stop(plan: Plan, store: Store, limit: int) -> int | None:
    """The end of the first stop day up to ``limit``. A coin of which nothing had been
    received yet leaves nothing to calculate."""
    if not all(store.rows[c, k] for c in COINS for k in data.CANDLES):
        return None
    state = state_at(plan, store, limit)
    return state.end if state.stops else None


def answer(plan: Plan, limit: int, stop: int | None) -> str | None:
    """Part A3: what one date says. ``None``: nothing is decided."""
    if stop is not None and stop <= limit:
        return STOP if stop == limit else EARLIER
    return LAST_DAY if limit == plan.end else None


def questions(
    plan: Plan, store: Store, now: int, end: int, state: State | None
) -> list[dict[str, Any]]:
    """Every date that is over and was not asked yet, in order. ``state`` is the record
    on all rows, valued to ``end``; it answers for a date whose data are the same."""
    asked = [e["date_ms"] for e in store.events if e["what"] == "asked"]
    date = max(asked) + DAY_MS if asked else check_of(plan.start + DAY_MS)
    until = min(now - now % DAY_MS - DAY_MS, check_of(plan.end))
    found: list[dict[str, Any]] = []
    # Dates between which nothing came in share their rows: by the last time before
    # their end at which a row or a coin's end was received.
    known: dict[int, int | None] = {}
    stores: dict[int, Store] = {}
    moments = sorted(store.moments)

    def rows_by(day: int) -> int:
        return bisect_left(moments, day + DAY_MS)

    while date <= until:
        limit = date - CHECK_AFTER + DAY_MS
        held = rows_by(date)
        if held not in stores:
            stores[held] = store.as_of(date + DAY_MS)
        then = data.rows_as_of(store, plan.first, limit, date, stores[held])
        if then.same and end >= limit:
            stop = state.end if state is not None and state.stops else None
        else:
            if held not in known:
                # What a day shows does not hang on later days, so one replay answers
                # for all of them.
                last = max(
                    d for d in range(date, until + 1, DAY_MS) if rows_by(d) == held
                )
                known[held] = first_stop(plan, then.store, last - CHECK_AFTER + DAY_MS)
            stop = known[held]
        found.append({"what": "asked", "date_ms": date})
        if (how := answer(plan, limit, stop)) is not None:
            found.append(
                {"what": "decided", "date_ms": date, "limit_ms": limit, "how": how}
            )
            break
        date += DAY_MS
    return found


def discontinued(store: Store) -> bool:
    return any(e["what"] == "discontinued" for e in store.events)


def _valued(plan: Plan, store: Store, until: int) -> tuple[int, State | None]:
    end = data.complete_to(store, plan.first, plan.start, until)
    return end, state_at(plan, store, end) if end > plan.start else None


def _no_files(address: str) -> bytes | None:
    raise OSError("no archive is given")


def due_today(
    plan: Plan, store: Store, now: int, end: int, state: State | None
) -> int | None:
    """If this date is a checking day by all that is stored now: the end of the day that
    is checked. ``state`` is the record valued to ``end``."""
    limit = now - now % DAY_MS - CHECK_AFTER + DAY_MS
    if not plan.start < limit <= plan.end:
        return None
    if end >= limit and state is not None:
        stop = state.end if state.stops else None
    else:
        stop = first_stop(plan, store, limit)
    return None if answer(plan, limit, stop) is None else limit


def lists_due(
    plan: Plan, store: Store, now: int, state: State | None, check: int | None
) -> list[str]:
    """The coins whose whole list of payments is asked for again today: on a checking
    day, while a stop waits for its check, and otherwise every four weeks."""
    today = now - now % DAY_MS
    since, until = today + DAY_MS - data.LIST_AGAIN, 0
    if check is not None:
        since, until = today, check
    elif state is not None and state.stops and today < check_of(state.end):
        since, until = today, state.end
    until = until or min(since, plan.end)
    return [
        coin
        for coin in COINS
        if (at := data.last_list(store, coin, plan.first, until, now + 1)) is None
        or at < since
    ]


def day(
    folder: Path,
    plan: Plan,
    now: int,
    fetch: Fetch,
    clock: Clock | None = None,
    files: payments.Files = _no_files,
) -> dict[str, Any]:
    """One run: ask for what is missing, store it, and replay both accounts. ``clock``
    gives the time at which each answer is received.
    ``files`` gives a file of the exchange's archive, asked only about open payments."""
    store = data.read(folder, plan.record)
    if now < store.last_ran_at:
        raise ReadOnlyError("CLOCK: this computer's time is before the last run")
    if now < plan.start:
        return _status(folder, plan, store, now, "WAITING_FOR_START", None, None, {})
    if discontinued(store):
        return _status(folder, plan, store, now, "DISCONTINUED", None, None, {})
    if decision(store) is not None:
        return _status(folder, plan, store, now, "DECIDED", None, None, {})
    until = min((now - SETTLED) // HOUR_MS * HOUR_MS, plan.end)
    run = Run(now)
    data.ask(store, run, data.all_missing(store, plan.first, until), fetch, clock)
    run.tick(clock)
    data.save(folder, store, run, plan.record)
    end, state = _valued(plan, store, until - until % DAY_MS)
    check = due_today(plan, store, run.at, end, state)
    # A run of its own: if it fails, the answers above still count. What it finds can
    # move a stop, and it can go on over midnight: then it is looked at once more.
    lists = Run(run.at)
    tried: set[tuple[int, str]] = set()
    while coins := [
        coin
        for coin in lists_due(plan, store, lists.at, state, check)
        if (lists.at - lists.at % DAY_MS, coin) not in tried
    ]:
        tried |= {(lists.at - lists.at % DAY_MS, coin) for coin in coins}
        lists = Run(lists.at)
        data.ask_lists(
            store, lists, coins, plan.first, until - until % DAY_MS, fetch, clock
        )
        lists.tick(clock)
        data.save(folder, store, lists, plan.record)
        if lists.rows:
            end, state = _valued(plan, store, until - until % DAY_MS)
        check = due_today(plan, store, lists.at, end, state)
    run.at = lists.at
    today = run.at - run.at % DAY_MS
    refused: Mapping[str, str] = {}
    if wanted := payments.wanted(store, plan.first, until, run.at, check):
        run_2 = Run(run.at)
        payments.ask(run_2, wanted, files, clock)
        refused = run_2.failed
        run_2.tick(clock)
        data.save(folder, store, run_2, plan.record)
    if answers := questions(plan, store, store.last_ran_at, end, state):
        data.save(folder, store, Run(store.last_ran_at, events=answers), plan.record)
    if decision(store) is not None:
        said = "DECIDED"
    elif state is not None and state.stops:
        said = "STOPPED_PROVISIONAL"
    elif end == plan.end:
        said = "ENDED"
    elif end < min(now - now % DAY_MS, plan.end):
        said = "BEHIND"
    else:
        said = "RECORDING"
    open_payments = payments.shown(
        store,
        plan.first,
        check or until,
        today if check else 0,
        store.last_ran_at + 1,
    )
    return _status(
        folder,
        plan,
        store,
        run.at,
        said,
        end,
        state,
        run.failed,
        open_payments,
        refused,
        lists.failed,
    )


# Part A4, word for word, and what reading 19 adds.
NOTICE = (
    "On this UTC date the computer must run, if any exchange gap lies between S and the"
    " stop day."
)
LAST_NOTICE = (
    "On this UTC date the computer must run, if any exchange gap lies between S and the"
    " last day before E."
)
ALSO = "The same holds for a gap in the warm-up or a payment between the regular times."


def notices(days: Sequence[str], stopped: bool) -> str:
    """For ``checking_days``: with a stop, the first is that of the stop."""
    return " ".join(
        f"{day}: {NOTICE if stopped and n == 0 else LAST_NOTICE} {ALSO}"
        for n, day in enumerate(days)
    )


def checking_days(plan: Plan, state: State | None) -> list[str]:
    """Part A4: that of a stop that is shown, and the last one."""
    ends = [plan.end] if state is None or not state.stops else [state.end, plan.end]
    return [_iso(check_of(end))[:10] for end in dict.fromkeys(ends)]


def _status(
    folder: Path,
    plan: Plan,
    store: Store,
    now: int,
    said: str,
    end: int | None,
    state: State | None,
    failed: Mapping[str, str],
    open_payments: Sequence[Mapping[str, Any]] = (),
    refused: Mapping[str, str] | None = None,
    no_list: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The file that the daily check may read. Its fields are listed in the README."""
    gaps = data.gaps_shown(store, plan.first, end) if end is not None else []
    status: dict[str, Any] = {
        "record_id": STUDY,
        "label": LABEL,
        "status": said,
        "ran_at": _iso(now),
        "start": _iso(plan.start),
        "end": _iso(plan.end),
        "complete_to": None if end is None else _iso(end),
        "fetch_failed": sorted(failed),
        "missing_rows": sum(one["rows"] for one in gaps),
        "payments_not_verified": list(open_payments),
        "archive_refused": dict(refused or {}),
        "payment_list_failed": sorted(no_list or {}),
        "changed_rows": len(store.changed),
        "coins_gone": sorted(store.gone),
        "open_trades": None if state is None else state.open_trades,
        "safety_stop": None
        if state is None or not state.stops
        else {
            "day": _iso(state.end - DAY_MS)[:10],
            "accounts": sorted(state.stops),
            "checked_on": _iso(check_of(state.end))[:10],
        },
        "checking_days": checking_days(plan, state),
        "decided": None
        if (last := decision(store)) is None
        else {"day": _iso(last.limit - DAY_MS)[:10], "by": last.how},
    }
    if plan.money and state is not None:
        status["result_usdt"] = {
            key: hs._show(book.total, 2) for key, book in state.books.items()
        }
    write_whole(folder / STATUS, _bytes(status))
    return status


def _iso(at: int) -> str:
    return datetime.fromtimestamp(at / 1000, UTC).isoformat().replace("+00:00", "Z")


def line_of(status: Mapping[str, Any]) -> str:
    parts = [f"{STUDY}: {status['status']}"]
    if status["complete_to"]:
        parts.append(f"complete to {status['complete_to']}")
    if status["open_trades"] is not None:
        parts.append(
            "open trades "
            + ", ".join(f"{k}: {n}" for k, n in status["open_trades"].items())
        )
    if status["fetch_failed"]:
        parts.append(f"fetch failed for {', '.join(status['fetch_failed'])}")
    for name in ("missing_rows", "changed_rows"):
        if status[name]:
            parts.append(f"{name.replace('_', ' ')} {status[name]}")
    if status["payments_not_verified"]:
        parts.append(
            "payments not settled before the check, so a stop is not excluded: "
            + ", ".join(
                f"{one['coin']} (archive: {one['archive']})"
                for one in status["payments_not_verified"]
            )
        )
    for name, why in status["archive_refused"].items():
        parts.append(f"no answer for {name}: {why}")
    if status["payment_list_failed"]:
        parts.append(
            "no complete new list of payments could be had for "
            + ", ".join(status["payment_list_failed"])
        )
    if stop := status["safety_stop"]:
        parts.append(
            f"safety stop of {' and '.join(stop['accounts'])} on {stop['day']}, to be"
            f" checked with the rows received by the end of {stop['checked_on']}"
        )
    if status["status"] not in ("DECIDED", "DISCONTINUED"):
        said = notices(status["checking_days"], status["safety_stop"] is not None)
        parts.append(said.removesuffix("."))
    if last := status["decided"]:
        parts.append(f"deciding day {last['day']}; the judgement can be made")
    if "result_usdt" in status:
        parts.append(
            "result "
            + ", ".join(f"{k}: {v} USDT" for k, v in status["result_usdt"].items())
        )
    return "; ".join(parts) + f" ({LABEL})"


# ---- a coin that ended, and a record that ended ----------------------------------------------------------------


def _still_open(plan: Plan, store: Store, now: int) -> None:
    if now < store.last_ran_at:
        raise ReadOnlyError("CLOCK: this computer's time is before the last run")
    if discontinued(store):
        raise ReadOnlyError("DISCONTINUED: the record has ended")
    if decision(store) is not None:
        raise ReadOnlyError("DECIDED: nothing that is entered later counts")


def coin_gone(
    folder: Path,
    plan: Plan,
    coin: str,
    ended: int,
    yes: Yes,
    now: int,
    fetch: Fetch,
    clock: Clock | None = None,
) -> int:
    """Reading 6. ``ended``: when the contract ended, as the exchange's notice says.
    Returns the close of its last candle."""
    store = data.read(folder, plan.record)
    _still_open(plan, store, now)
    if coin not in COINS or coin in store.gone or not store.rows[coin, "15m"]:
        raise ReadOnlyError(f"WRONG_COIN: {coin}")
    until = (now - SETTLED) // HOUR_MS * HOUR_MS
    run = Run(now)
    wanted = data.all_missing(store, plan.first, until)
    mine = {k: v for k, v in wanted.items() if k[0] == coin}
    data.ask(store, run, mine, fetch, clock)
    # A refusal is no "not there". It does no harm if every row up to the end is held:
    # then nothing is left to verify, and a missing one is found as an open gap below.
    if run.failed.get(coin, data.REFUSED) != data.REFUSED:
        raise ReadOnlyError("NOT_ASKED: the exchange could not be asked")
    run.tick(clock)
    data.save(folder, store, run, plan.record)
    end = max(store.rows[coin, "15m"]) + QUARTER
    if end - QUARTER >= ended or until - ended < DAY_MS:
        raise ReadOnlyError(f"NOT_GONE: {coin} has a candle after {stamp(ended)}")
    left = [kind for (c, kind) in data.open_gaps(store, plan.first, ended) if c == coin]
    if left:
        raise ReadOnlyError(
            f"OPEN_GAP: {coin} {', '.join(left)}: a gap before {stamp(ended)} is not"
            " settled. Two answers 24 hours apart are needed"
        )
    event = {"what": "gone", "coin": coin, "end_ms": end, "evidence": yes.address}
    entered = Run(run.at, events=[event])
    entered.tick(clock)
    data.save(folder, store, entered, plan.record)
    return end


def discontinue(folder: Path, plan: Plan, yes: Yes, now: int) -> None:
    store = data.read(folder, plan.record)
    _still_open(plan, store, now)
    run = Run(now)
    run.events = [{"what": "discontinued", "evidence": yes.address}]
    data.save(folder, store, run, plan.record)
    _status(folder, plan, store, now, "DISCONTINUED", None, None, {})


# ---- the report after 12 months, and the judgement ---------------------------------------------------------------


def _common(plan: Plan, store: Store, state: State) -> dict[str, Any]:
    return {
        "study": STUDY,
        "label": "SYNTHETIC DATA: no result about any market"
        if plan.synthetic
        else LABEL,
        "start": stamp(plan.start),
        "end": stamp(plan.end),
        "valued_to": stamp(state.end),
        "start_record_sha256": plan.record,
        "code_commit": plan.commit,
        "last_run_sha256": store.last_sha256,
        "runs": store.count,
        "gaps": data.gaps_shown(store, plan.first, state.end),
        "changed_rows": store.changed,
        "events": store.events,
        "beside": paper.beside(state),
        "readings": list(paper.READINGS),
    }


def tables(state: State) -> dict[str, bytes]:
    """Every trade, signal and day of both accounts, before a safety stop's closings."""
    lists = state.accounts
    return {
        f"t1-paper-{name}.csv.gz": lines.data()
        for name, lines in (
            ("trades", lists.trades),
            ("signals", lists.signals),
            ("days", lists.days),
        )
    }


def after_12_months(plan: Plan, store: Store, now: int) -> tuple[dict[str, Any], State]:
    """For information only: does the record run, and is it complete?"""
    at = paper.after_months(plan.start, paper.FIRST_REPORT)
    if now < at:
        raise ReadOnlyError(f"TOO_EARLY: the report is for {stamp(at)[:10]}")
    if discontinued(store):
        raise ReadOnlyError("DISCONTINUED: the record has ended, without any word")
    if data.complete_to(store, plan.first, plan.start, at) < at:
        raise ReadOnlyError("BEHIND: the first 12 months are not complete yet")
    state = state_at(plan, store, at)
    return _common(plan, store, state) | {
        "report": "After 12 months, for information only. It changes nothing",
        "days_in_the_record": (state.end - plan.start) // DAY_MS,
        "stopped": {k: stamp(v - DAY_MS)[:10] for k, v in state.stops.items()},
        "checking_days": checking_days(plan, state),
        "tables": _hashes(tables(state)),
    }, state


def judge(plan: Plan, store: Store) -> tuple[dict[str, Any], State]:
    """Section 5, once, from the rows and answers of the checking day."""
    if discontinued(store):
        raise ReadOnlyError("DISCONTINUED: the record has ended, without any word")
    last = decision(store)
    if last is None:
        raise ReadOnlyError("TOO_EARLY: no check has decided the record yet")
    then = data.rows_as_of(store, plan.first, last.limit, last.date)
    state = state_at(plan, then.store, last.limit)
    stop = state.end if state.stops else None
    if last.how != answer(plan, last.limit, stop):
        raise ReadOnlyError("NOT_AS_DECIDED: the stored rows give another answer")
    faults = data.unanswered(then)
    faults += payments.unresolved(then.store, plan.first, last.limit, last.date)
    if last.how == EARLIER:
        faults.append(
            f"a stop on {stamp(state.end - DAY_MS)[:10]} that the rows of its own check"
            " did not show"
        )
    if lacking := paper.not_set_up(state.accounts.market, plan.start):
        faults.append(f"no indicators at S: {', '.join(lacking)}")
    held = [t for book in state.as_held.values() for t in book.trades]
    steps = data.missing_steps(then.store, held, plan.start, state.end)
    if len(steps) > data.MOST_STEPS:
        faults.append(
            f"{len(steps)} missing 15m steps with an open trade, more than"
            f" {data.MOST_STEPS}"
        )
    # After a stop only the account that stopped has to be closed.
    if any(
        t.is_open for k in state.stops or state.books for t in state.books[k].trades
    ):
        faults.append("a trade has no price for its exit before E")
    lines = [] if state.stops else paper.lines_of(state)
    lists = {
        coin: data.last_list(store, coin, plan.first, last.limit, last.date + DAY_MS)
        for coin in COINS
    }
    return _common(plan, store, state) | {
        "word": paper.word_of(not faults, state.stops, lines),
        "data_not_good_enough": faults,
        "lines": [
            {"line": o.number, "what": o.what, "found": o.found, "met": o.met}
            for o in lines
        ],
        "first_stop": {k: stamp(v - DAY_MS)[:10] for k, v in state.stops.items()},
        "closed_by_the_safety_stop": [
            {
                "account": key,
                "coin": t.coin,
                "side": t.side,
                "signal_time": stamp(t.now),
                "exit_time": stamp(t.out),
                "price_out": hs._show(t.legs[0].price_out, 9),
                "after_costs_1_5x": hs._show(t.net(), 9),
            }
            for key, book in state.books.items()
            for t in book.trades
            if t.why == paper.SAFETY
        ],
        "deciding_day": stamp(last.limit - DAY_MS)[:10],
        "decided_by": last.how,
        "checking_day": stamp(last.date)[:10],
        "missing_steps_with_a_trade": [
            {"time": stamp(when), "coins": coins} for when, coins in steps
        ],
        "funding_archive": [
            {k: one[k] for k in ("coin", "month", "file_sha256")}
            for one in store.archive
            if last.date <= one["at_ms"] < last.date + DAY_MS
        ],
        "payment_lists": [
            {
                "coin": coin,
                "last_whole_list": None if at is None else stamp(at),
                "asked_on_the_checking_day": at is not None and at >= last.date,
                "asked_after_the_deciding_day": at is not None and at >= last.limit,
            }
            for coin, at in lists.items()
        ],
        "tables": _hashes(tables(state)),
    }, state


def _hashes(made: Mapping[str, bytes]) -> dict[str, str]:
    return {name: hashlib.sha256(raw).hexdigest() for name, raw in made.items()}


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    return "\n".join(_text(report, digest)) + "\n"


def _text(report: Mapping[str, Any], digest: str) -> Iterator[str]:
    side = report["beside"]
    yield f"# `{STUDY}`: T1 with a 10-day against a 30-day limit"
    yield f"\n_{report['label']}_\n"
    if "word" in report:
        yield f"**Word: `{report['word']}`**\n"
        yield (
            f"Deciding day {report['deciding_day']} ({report['decided_by']}), checked"
            f" with the rows received by the end of {report['checking_day']} UTC and the"
            " answers of that date.\n"
        )
        for fault in report["data_not_good_enough"]:
            yield f"- Data not good enough: {fault}"
        for one in report["payment_lists"]:
            if one["asked_on_the_checking_day"]:
                continue
            yield (
                f"- {one['coin']}: no complete list of the exchange's payments could be"
                " shown from the answers received on the checking day; last one that can be shown:"
                f" {one['last_whole_list'] or 'none'}"
                + (
                    ""
                    if one["asked_after_the_deciding_day"]
                    else ". NONE CAN BE SHOWN AFTER THE DECIDING DAY"
                )
                + ". By itself this changes no word (part A4), but a payment between the"
                " regular times that was published late may be missing here"
            )
        for key, when in report["first_stop"].items():
            yield f"- First safety stop: {key}, on {when}. The lines are not judged"
        if report["lines"]:
            yield "\n| Line | Found | |\n|---|---|---|"
            for one in report["lines"]:
                met = "holds" if one["met"] else "FAILS"
                yield f"| {one['line']}. {one['what']} | {one['found']} | {met} |"
    else:
        yield f"**{report['report']}.** {report['days_in_the_record']} days.\n"
        for key, when in report["stopped"].items():
            yield f"- Safety stop by the rows stored so far: {key}, on {when}"
        said = notices(report["checking_days"], bool(report["stopped"]))
        yield f"\nChecking days, until the record is decided. {said}"
    yield "\nUSDT after 1.5x costs and funding, on two separate accounts of 1,000.\n"
    yield f"| | {TEN} | {THIRTY} |\n|---|---:|---:|"
    a, b = (side["accounts"][key] for key in (TEN, THIRTY))
    for name in a:
        if not isinstance(a[name], dict):
            yield f"| {name.replace('_', ' ')} | {a[name]} | {b[name]} |"
    for name in ("years", "coins", "buys", "sells", "exits", "signals_without_a_trade"):
        for title, x, y in _cells(name, a[name], b[name]):
            yield f"| {title} | {x} | {y} |"
    yield (
        f"\nLead of the 30-day account: {side['lead']}. Its largest improvements and"
        " parts are shown, never judged:\n"
    )
    for one in side["five_largest_improvements"]:
        yield f"- {one['coin']} {one['side']}, {one['signal_time']}: {one['usdt']}"
    yield f"- Lead without these improvements: {side['lead_without_them']}"
    for name, value in side["lead_in_parts"].items():
        yield f"- Part of the lead, {name}: {value}"
    yield f"- Score with 30-day blocks: {side['score_with_30_day_blocks']}"
    reached = side["trades_that_reached_day_10"]
    yield f"\n## Trades that reached day 10: {len(reached)}\n"
    yield f"| Coin | Side | Signal | {TEN} | {THIRTY} |\n|---|---|---|---|---|"
    for one in reached:
        x, y = (
            v if isinstance(v, str) else f"{v['usdt']} ({v['exit']})"
            for v in (one[TEN], one[THIRTY])
        )
        yield f"| {one['coin']} | {one['side']} | {one['signal_time']} | {x} | {y} |"
    yield "\n## Missing data\n"
    yield "Rows by coin: those up to the valued day that were still missing when this report was made.\n"
    if "missing_steps_with_a_trade" in report:
        steps = report["missing_steps_with_a_trade"]
        yield (
            f"15m steps with an open trade and no candle: {len(steps)}, allowed"
            f" {data.MOST_STEPS}."
        )
        for one in steps:
            yield f"- {one['time']}: {', '.join(one['coins'])}"
    for one in report["gaps"]:
        yield f"- {one['coin']} {one['kind']} from {one['from']}: {one['rows']} rows"
    for one in report["changed_rows"]:
        yield (
            f"- Changed later by the exchange, not used: {one['coin']} {one['kind']}"
            f" {one['time']}: stored `{one['stored']}`, now `{one['now']}`"
        )
    yield "\n## Readings\n"
    yield from (f"- {one}" for one in report["readings"])
    yield (
        f"\nStart record `{report['start_record_sha256']}`, code"
        f" `{report['code_commit']}`, {report['runs']} runs, the last"
        f" `{report['last_run_sha256']}`. {RESULT if 'word' in report else REPORT}.json:"
        f" sha256 `{digest}`."
    )


def _cells(name: str, a: Any, b: Any) -> Iterator[tuple[str, str, str]]:
    def shown(value: Any) -> str:
        if isinstance(value, dict):
            return f"{value['usdt']} ({value['trades']})"
        return "-" if value is None else str(value)

    if name in ("buys", "sells"):
        yield name, shown(a), shown(b)
        return
    for key in [*a, *(k for k in b if k not in a)]:
        yield f"{name.replace('_', ' ')}: {key}", shown(a.get(key)), shown(b.get(key))


# ---- the check on the old years --------------------------------------------------------------------------------------


OLD_RESULT = "959ff62e2d656b88b4485b2134490e3b022528737eb43c7f3b9d6a42b58ff5c3"  # pragma: allowlist secret
OLD_ROWS = {TEN: old.CUT, THIRTY: "2a"}
SAME = "same"


def first_difference(
    accounts: paper.Accounts, folder: Path, result_sha256: str = OLD_RESULT
) -> str:
    """Both accounts against the saved lists of the closed study, every line and every
    column. Says ``SAME`` or where the first difference is, and never a value."""
    raw = (folder / f"{old.REPORT}.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != result_sha256:
        raise ReadOnlyError("WRONG_LISTS: not the posted result of the old study")
    hashes = json.loads(raw)["tables"]
    ours = {
        "trades": accounts.trades, "signals": accounts.signals, "days": accounts.days
    }  # fmt: skip
    for name, key in old.LISTS.items():
        file = f"t1-ideas-{old.SEVEN}-{name}.csv.gz"
        theirs = (folder / file).read_bytes()
        if hashlib.sha256(theirs).hexdigest() != hashes[file]:
            raise ReadOnlyError(f"WRONG_LISTS: {file} is not the list of its report")
        for account, row in OLD_ROWS.items():
            here, there = (
                [(tuple(one[k] for k in key), one) for one in lines]
                for lines in (
                    old._lines(ours[name].data(), account, hs.AS_IS),
                    old._lines(theirs, row, old.SAID[row]),
                )
            )
            where = f"not the same: {account}, {name}"
            if not there:
                raise ReadOnlyError(f"WRONG_LISTS: {file} has no line of {row}")
            for (at, mine), (at_2, other) in zip(here, there, strict=False):
                if at != at_2:
                    return f"{where}, line {' '.join(min(at, at_2))}: only in one"
                for column in sorted(mine.keys() | other.keys()):
                    if mine.get(column) != other.get(column):
                        return f"{where}, line {' '.join(at)}: {column}"
            if len(here) != len(there):
                return f"{where}: {len(here)} lines against {len(there)}"
    return SAME


# ---- the self-check, on synthetic data --------------------------------------------------------------------------------------


SYNTHETIC_MINIMUMS = {c: Minimums(D(5), D("0.0001"), D("0.0001")) for c in COINS}


class Exchange:
    """SYNTHETIC: made-up rows that answer like the project's own fetch."""

    def __init__(self, start: int, days: int) -> None:
        from trading_platform_api.research.broad_files import ms

        rows = first_check.synthetic_rows(days, stamp(start)[:10])
        assert ms(stamp(start)[:10]) == start
        self.quarters, self.hours, self.funding = (
            {
                coin: {int(r[0]): tuple(str(x) for x in r) for r in one[k]}
                for coin, one in zip(COINS, reversed(rows.values()), strict=True)
            }
            for k in range(3)
        )
        self.asked: list[tuple[str, str, int, int]] = []

    def __call__(self, **given: Any) -> dict[str, str]:
        coin, frame = given["symbol"], given["interval"]
        a, b = (int(given[k].timestamp() * 1000) for k in ("start", "now"))
        self.asked.append((coin, frame, a, b))
        step, at = data.GRID.get(frame, DAY_MS), given["clock"]()
        held = {"15m": self.quarters, "1h": self.hours}.get(frame, {}).get(coin, {})
        there = [time for time in range(a, b, step) if time in held]
        lines = [",".join((*held[t][:6], str(t + step - 1))) for t in there]
        payments = self.funding[coin]
        due = sorted(time for time in payments if a <= time < b)
        paid = [",".join(payments[time]) for time in due]
        for kind, times in ((frame, there), (data.FUNDING, due)):
            given["pages"].append(data.Page(kind, a, b, at, frozenset(times)))
        return {"klines": _document(lines), "funding": _document(paid)}


def _document(lines: Sequence[str]) -> str:
    return "# SYNTHETIC\nheader\n" + "".join(f"{line}\n" for line in lines)


def recount(
    made: Mapping[str, bytes], rows: Mapping[str, paper.Rows]
) -> dict[str, Any]:
    """Results from the written lists and the raw rows, not from the engine."""
    opens = {c: {int(r[0]): D(r[1]) for r in one.quarters} for c, one in rows.items()}
    totals: dict[str, Decimal] = defaultdict(Decimal)
    days: dict[str, Decimal] = defaultdict(Decimal)
    count = 0
    for one in first_check._lines_of(made["t1-paper-trades.csv.gz"]):
        entry, out = (first_check._at(one[k]) for k in ("entry_time", "exit_time"))
        paid, got, size = (D(one[k]) for k in ("price_in", "price_out", "quantity"))
        _need(paid == opens[one["coin"]][entry], "an entry's price")
        limit = HOURS[one["row"]] * HOUR_MS
        _need(out <= entry + limit + DAY_MS, "a trade beyond its limit")
        rate = D("1.5") * cost_a_side(one["coin"])
        value = int(one["side"]) * size * (got - paid) + D(one["funding"])
        value -= rate * size * paid
        if one["exit"] != "open":
            value -= rate * size * got
        _need(abs(value - D(one["after_costs_1_5x"])) < D("1e-5"), "a result")
        totals[one["row"]] += value
        count += 1
    for one in first_check._lines_of(made["t1-paper-days.csv.gz"]):
        if one["costs"] == "1.5x":
            days[one["row"]] += D(one["usdt"])
    return {"totals": totals, "days": days, "trades": count}


def self_check() -> str:
    """The whole way on synthetic data: warm-up, daily steps with a missed week and a
    gap, the check, the judgement, and a recount from the written lists."""
    start, length = paper.NOT_BEFORE, 200 * DAY_MS
    exchange = Exchange(start - WARM_UP, 150 + 200)
    lost = start + 40 * DAY_MS + 9 * HOUR_MS
    for coin in COINS:  # an hour in which the made-up exchange stood still
        del exchange.hours[coin][lost]
        for k in range(4):
            del exchange.quarters[coin][lost + k * QUARTER]
    plan = Plan(start, start + length, SYNTHETIC_MINIMUMS, "", "", synthetic=True)
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        moments = [start + n * DAY_MS + 130 * 60_000 for n in (41, 42, 90)]
        moments += [check_of(plan.end) + k * DAY_MS for k in (0, 1)]
        said = [day(folder, plan, now, exchange)["status"] for now in moments]
        _need(said[-1] == "DECIDED" and "DECIDED" not in said[:-1], f"the days: {said}")
        store = data.read(folder, plan.record)
        report, state = judge(plan, store)
        whole = paper.state_of(
            store.all_rows(), plan.minimums, start, plan.end, state.end, synthetic=True
        )
        made = tables(state)
        _need(made == tables(whole), "one run and many")
        again = recount(made, store.all_rows())
        _need(again["trades"] >= 60, "too few trades to check")
        for key, book in state.as_held.items():
            for total in (again["totals"][key], again["days"][key]):
                _need(abs(total - book.total) < D("0.001"), f"the total of {key}")
        _need(report["missing_steps_with_a_trade"] != [], "the gap was not seen")
        _, text = write_pair(folder, RESULT, report, to_markdown)
        _need("SYNTHETIC" in text and report["word"] in text, "the report")
    return (
        f"self-check on synthetic data passed: {again['trades']} trades of two accounts"
        " recounted"
    )


# ---- the command --------------------------------------------------------------------------------------------------------------


STAGES = (
    "self-check", "old-years", "freeze", "start", "day", "gone", "discontinue",
    "report", "judge",
)  # fmt: skip


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "t1-paper",
        help=f"{STUDY} (#516): T1 with a 10-day against a 30-day limit on paper, on new"
        " days only. The freeze, the start and the check on the old years each need the"
        " owner's own yes.",
    )
    broad = Path(f"research-output/{BROAD}")
    command.add_argument("--stage", choices=STAGES, required=True)
    command.add_argument(
        "--folder", type=Path, default=Path("research-data/t1-10-against-30-paper")
    )
    command.add_argument("--out", type=Path, default=Path(f"research-output/{STUDY}"))
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    command.add_argument(
        "--yes", type=Path, help="The json of the #516 comment for this very stage"
    )
    command.add_argument("--freeze-sha256", help="For start: as posted on #516")
    command.add_argument("--start-sha256", help="After the start: as posted on #516")
    command.add_argument("--rules", type=Path, default=broad / RULES_FILE)
    command.add_argument("--rules-sha256", help="Of Binance's order minimums as stored")
    command.add_argument(
        "--warm-up",
        type=Path,
        default=Path("research-data/hand-paper-record"),
        help="For start: the running paper record's folder, only read",
    )
    command.add_argument("--coin", help="For gone: as in the comment, e.g. ADAUSDT")
    command.add_argument(
        "--ended", help='For gone: when it ended, as in the comment, "2027-05-04 09:00"'
    )
    command.add_argument("--data", type=Path, default=Path("research-data/futures"))
    command.add_argument("--files", type=Path, default=broad / f"{OLD_FILES}.json")
    command.add_argument("--files-sha256", help="For old-years: of the old file check")
    command.add_argument(
        "--old-lists",
        type=Path,
        default=Path(f"research-output/{old.STUDY}"),
        help="For old-years: the output folder of the closed study, only read",
    )


def _clock() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


def _old_years(args: Any) -> None:
    if not args.files_sha256 or not args.rules_sha256:
        raise ReadOnlyError("NEEDS_HASHES: give --files-sha256 and --rules-sha256")
    read_yes(args.yes, "old-years", OLD_RESULT)
    minimums, _ = read_rules(args.rules, args.rules_sha256)
    market = load(args.data, args.files, args.files_sha256)
    said = first_difference(
        paper.Accounts(market, minimums, SCREEN_END), args.old_lists
    )
    print(
        f"The trades, signals and days of both accounts on 2020-07 to 2024-12: {said}"
    )
    if said != SAME:
        raise ReadOnlyError("NOT_THE_SAME: this program does not count as the old one")


def _freeze(args: Any, commit: str, now: int) -> None:
    if (args.folder / FREEZE).exists():
        raise ReadOnlyError("FROZEN_BEFORE: the record has its freeze record")
    if not args.rules_sha256:
        raise ReadOnlyError("NEEDS_HASHES: give --rules-sha256")
    yes = read_yes(args.yes, "freeze", STUDY)
    minimums, read_on = read_rules(args.rules, args.rules_sha256)
    raw = _bytes(freeze_facts(commit, minimums, args.rules_sha256, read_on, yes, now))
    write_whole(args.folder / FREEZE, raw)
    print(f"wrote {FREEZE}, sha256 {hashlib.sha256(raw).hexdigest()}")
    print("Post this sha256 on #516. No price was opened.")


def _start(args: Any, commit: str, now: int) -> None:
    from trading_platform_api.research.hand_paper_record import load_inputs

    if not args.freeze_sha256:
        raise ReadOnlyError("NEEDS_THE_FREEZE: give --freeze-sha256")
    yes = read_yes(args.yes, "start", args.freeze_sha256)
    digest, start, end = begin(
        args.folder, yes, commit, args.freeze_sha256, now,
        lambda: load_inputs(args.warm_up), _clock,
    )  # fmt: skip
    print(f"S {stamp(start)} UTC, E {stamp(end)} UTC")
    print(f"wrote {START}, sha256 {digest}")
    print("Post both and this sha256 on #516 BEFORE S. If not, there is no start.")


def _write(args: Any, name: str, report: Mapping[str, Any], state: State) -> None:
    if (args.out / f"{name}.json").exists():
        raise ReadOnlyError(f"MADE_BEFORE: {name} exists; it is made once")
    for file, raw in tables(state).items():
        write_whole(args.out / f"{name}-{file.removeprefix('t1-paper-')}", raw)
    digest, _ = write_pair(args.out, name, report, to_markdown)
    print(f"wrote {name}.md, {name}.json (sha256 {digest}) and three lists")


def run_command(args: Any) -> int:
    def work(commit: str) -> None:
        library.require(args.texts)
        pinned = library.HAND_TEXTS | library.T1_TEXTS | TEXTS
        library.require(args.texts, pinned)
        low_priority()
        if args.stage != "day":
            print(self_check(), flush=True)
        now = _clock()
        if args.stage == "self-check":
            return
        if args.stage == "old-years":
            _old_years(args)
            return
        with only_one(args.folder / "record.lock"):
            if args.stage == "freeze":
                _freeze(args, commit, now)
                return
            if args.stage == "start":
                _start(args, commit, now)
                return
            if not args.start_sha256:
                raise ReadOnlyError("NEEDS_THE_START: give --start-sha256")
            plan = plan_of(args.folder, args.start_sha256, commit)
            if args.stage == "day":
                said = day(args.folder, plan, now, data.fetch_rows, _clock, http_get)
                print(line_of(said))
            elif args.stage == "gone":
                yes = read_yes(args.yes, "gone", str(args.coin), str(args.ended))
                try:
                    ended = first_check._at(args.ended)
                except ValueError:
                    raise ReadOnlyError("WRONG_TIME: give --ended") from None
                at = coin_gone(
                    args.folder, plan, args.coin, ended, yes, now, data.fetch_rows,
                    _clock,
                )  # fmt: skip
                print(f"{args.coin}: the last candle closed at {stamp(at)} UTC")
            elif args.stage == "discontinue":
                yes = read_yes(args.yes, "discontinue", args.start_sha256)
                discontinue(args.folder, plan, yes, now)
                print("The record is discontinued, without any word in its favour")
            else:
                read_yes(args.yes, args.stage, args.start_sha256)
                store = data.read(args.folder, plan.record)
                if args.stage == "report":
                    _write(args, REPORT, *after_12_months(plan, store, now))
                else:
                    report, state = judge(plan, store)
                    _write(args, RESULT, report, state)
                    sys.stdout.write(f"Word: {report['word']}\n")

    folders = (
        args.folder, args.out, args.texts, args.yes, args.rules, args.warm_up,
        args.data, args.files, args.old_lists,
    )  # fmt: skip
    return guarded(work, folders)
