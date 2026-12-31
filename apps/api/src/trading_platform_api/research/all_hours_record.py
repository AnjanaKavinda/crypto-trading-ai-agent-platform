"""`all-hours-paper-record-v1`: freeze, start and stop, each with the owner's own yes, and
the program that runs all day.

- ``freeze``: everything that is fixed. Opens no price: of the running record's folder
  only its freeze record, which is copied.
- ``start``: after the yes and before S: S, E, and the copy of the 150 days before S.
- ``stop``: the owner ends the record early; the moment is written down (section 4).
- ``serve`` (this module as a program): two rounds an hour, for ever. It does nothing
  unless ``TRADING_PLATFORM_ALL_HOURS_PAPER=enabled`` **and** the folder holds the start
  record, and it refuses to run other code than the frozen one.

The record's folder: ``freeze.json``, ``hand-freeze.json``, ``start.json``,
``warm-up.json.gz``, ``days/``, ``status.json``, ``counted.json.gz`` and perhaps ``stop.json``. SIMULATED: no
order path, no exchange key, no advice.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api.research import all_hours_counted as counted
from trading_platform_api.research import all_hours_data as data
from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.all_hours_rounds import (
    HALF,
    Program,
    Saved,
    Terms,
)
from trading_platform_api.research.broad_data import DAY_MS, QUARTER, Limits, Market
from trading_platform_api.research.broad_t1_paper import end_of
from trading_platform_api.research.broad_trades import counts_from
from trading_platform_api.research.event_calendar import calendars_in_use
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.hand_record_desk import closed_by
from trading_platform_api.research.long_run import only_one, write_whole
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    guarded_plain,
)

LABEL = "Paper only, no verdict: nothing passed, no order, no advice"
FREEZE, HAND, START = "freeze.json", "hand-freeze.json", "start.json"
WARM_UP, STATUS, STOP = "warm-up.json.gz", "status.json", "stop.json"
MARKER = "<!-- owner-answer:" + ah.RECORD_ID + "-{} -->"
ENABLE_ENV = "TRADING_PLATFORM_ALL_HOURS_PAPER"
SERVICE_FOLDER = Path("/all-hours-paper-record-v1")
WAIT_SECONDS = 30.0  # short, so that a computer that slept goes on at once
ROUND_AFTER = 60_000  # a round begins this long after the full or half hour
AGAIN_AFTER = 60_000  # after a round that failed
# Word for word from addition 1, section 3. They stand in the freeze record, and no
# message or screen may say anything else about old years.
ABOVE = (
    "All figures are his hours, seven coins, 1,000 USDT, costs at 1.5 times. At all hours"
    " these strategies were counted once on old years with an older sizing (section 1 of"
    " addition 1); that is a look, not a test, and it does not show what the night adds."
)
SENTENCES = {
    "T1": "T1 on old years (2020 to 2024, his hours, seven coins): +1,163.45 USDT on 759"
    " trades, largest fall 236.63. On 2025-2026 it was not shown: −292.45 USDT on 687"
    " trades, 13 coins. All hours: looked at on old years, never tested. Not proven.",
    "R2": "R2 on old years (2020 to 2024, his hours, seven coins): +78.99 USDT on 329"
    " trades, largest fall 31.30. Never tested on new years. All hours: looked at on old"
    " years, never tested. Not proven.",
    "T3": "T3 on old years (2020 to 2024, his hours, seven coins): +53.35 USDT on 680"
    " trades, largest fall 73.05. Never tested on new years. All hours: looked at on old"
    " years, never tested. Not proven.",
    "C": "T1 at all hours: looked at on old years, never tested. In his hours on old"
    " years, last entry 1 December 2024: +1,182.74 USDT on 749 trades. Not proven.",
    "D": "T1 with 30 days at all hours was never counted. In his hours on old years, last"
    " entry 1 December 2024: +2,578.08 USDT on 716 trades, against +1,182.74 on 749 with"
    " 10 days; a figure picked after it was seen; it failed one fixed line. Not proven.",
}


def _bytes(body: Mapping[str, Any]) -> bytes:
    return (json.dumps(body, indent=1, sort_keys=True) + "\n").encode()


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


# What the program also uses from outside the research package.
BESIDE = (
    "practice_signals/document.py",
    "practice_signals/rules.py",
    "practice_signals/rules_v2.py",
    "recorder/symbols.py",
    "timeframes.py",
)


def code_sha256() -> str:
    """One hash over every program file of the research package and those of ``BESIDE``,
    whatever their line ends. The service's image holds no git, so it proves its code
    with this."""
    found, here = hashlib.sha256(), Path(__file__).parent
    for path in (*sorted(here.glob("*.py")), *(here.parent / one for one in BESIDE)):
        found.update(f"{path.name}\n{path.read_text('utf-8')}\n".encode())
    return found.hexdigest()


# ---- the owner's yes, as saved from #516 --------------------------------------------------------


@dataclass(frozen=True)
class Yes:
    address: str
    created: int
    sha256: str  # of the text


def read_yes(path: Path | None, what: str, name: str) -> Yes:
    """A comment saved whole with ``gh api``. It begins with this step's marker and holds
    ``name``. That the words are the owner's a person checks."""
    if path is None or not path.is_file():
        raise ReadOnlyError(f"NEEDS_A_YES: give --yes, the #516 comment for {what}")
    raw = path.read_bytes()
    try:  # Windows PowerShell saves what a command prints as UTF-16
        wide = raw[:2] in (b"\xff\xfe", b"\xfe\xff")
        found = json.loads(raw.decode("utf-16" if wide else "utf-8-sig"))
        address, body = str(found["html_url"]), str(found["body"])
        created = rec._parse(found["created_at"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ReadOnlyError("WRONG_APPROVAL: that file is no saved comment") from None
    library.require_yes(address, what)
    if body.splitlines()[:1] != [MARKER.format(what)]:
        raise ReadOnlyError(f"WRONG_APPROVAL: that comment is not the one for {what}")
    if name not in body:
        raise ReadOnlyError(f"WRONG_APPROVAL: that comment does not name {name}")
    return Yes(address, created, sha(body.encode()))


# ---- freeze ----------------------------------------------------------------------------------------


def _hand(raw: bytes) -> rec.Frozen:
    try:
        frozen = rec.read_freeze(raw)
    except (ValueError, KeyError, TypeError):
        raise ReadOnlyError(
            "WRONG_RECORD: no freeze record of the running one"
        ) from None
    if set(frozen.started) != {one.key for one in rec.MEMBERS}:
        raise ReadOnlyError("WRONG_MEMBERS: the record needs T1, R2 and T3")
    return frozen


def freeze(folder: Path, hand: bytes, commit: str, yes: Yes, now: int) -> str:
    """Writes the freeze record. Returns its sha256."""
    if (folder / FREEZE).exists():
        raise ReadOnlyError("FROZEN_BEFORE: the record has its freeze record")
    frozen = _hand(hand)
    facts = {
        "record_id": ah.RECORD_ID,
        "label": LABEL,
        "texts_sha256": {f"{n} ({at})": one for n, (at, one) in ah.TEXTS.items()},
        "approval_of_the_freeze": yes.address,
        "code_commit": commit,
        "code_sha256": code_sha256(),
        "written_at_ms": now,
        "written_at": rec._iso_ms(now),
        "running_record": {
            "record_id": rec.RECORD_ID,
            "freeze_sha256": frozen.sha256,
            "holds": {one.key: frozen.columns[one.key] for one in rec.MEMBERS},
            "order_minimums": frozen.facts["order_minimums"],
            "order_minimums_read_on": frozen.facts.get("order_minimums_read_on"),
        },
        "coins": list(rec.COINS),
        "accounts": {
            "A": "T1, R2 and T3 as one group, all hours",
            "B": "the same, his hours",
            "C": f"T1 alone, {ah.TEN} hours, all hours",
            "D": f"T1 alone, {ah.THIRTY} hours, all hours",
        },
        "start_rule": "S: the first 00:00 UTC after the comment with the yes to the start."
        " E: S plus 24 calendar months, outside.",
        "warm_up_days": rec.WARM_UP_DAYS,
        "sources": "Binance USD-M perpetuals, public: klines 15m and 1h, fundingRate,"
        " fundingInfo, time."
        " The days before S: copied once from the running record's folder",
        "round": "begins one minute after each full and half hour",
        "clock_limit_ms": data.CLOCK_LIMIT,
        "missing_candle_asked_for_days": data.ASKED_FOR // DAY_MS,
        "above_the_sentences": ABOVE,
        "sentences_on_old_years": SENTENCES,
        "readings": list(ah.READINGS),
    }
    raw = _bytes(facts)
    write_whole(folder / HAND, hand)
    write_whole(folder / FREEZE, raw)
    return sha(raw)


def _record(path: Path, sha256: str | None = None) -> tuple[dict[str, Any], str]:
    if not path.is_file():
        raise ReadOnlyError(f"NO_RECORD: {path.name} is not here")
    raw = path.read_bytes()
    if sha256 is not None and sha(raw) != sha256:
        raise ReadOnlyError(f"WRONG_RECORD: {path.name} is not the one that was posted")
    try:
        found: dict[str, Any] = json.loads(raw)
        if found["record_id"] != ah.RECORD_ID:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ReadOnlyError(f"WRONG_RECORD: {path.name}") from None
    return found, sha(raw)


def _frozen(folder: Path, sha256: str) -> tuple[dict[str, Any], rec.Frozen]:
    """The freeze record, for this very code, and the running record's beside it."""
    facts, _ = _record(folder / FREEZE, sha256)
    if facts["code_sha256"] != code_sha256():
        raise ReadOnlyError("OTHER_CODE: this record runs with the frozen code alone")
    path = folder / HAND
    raw = path.read_bytes() if path.is_file() else b""
    if sha(raw) != facts["running_record"]["freeze_sha256"]:
        raise ReadOnlyError(f"WRONG_RECORD: {HAND} is not the one that was frozen")
    return facts, _hand(raw)


# ---- start -----------------------------------------------------------------------------------------


def start_of(yes: Yes, facts: Mapping[str, Any], now: int) -> int:
    """Section 4: the first midnight UTC strictly after the yes."""
    if yes.created <= facts["written_at_ms"]:
        raise ReadOnlyError("WRONG_APPROVAL: that yes is older than the freeze record")
    start = yes.created - yes.created % DAY_MS + DAY_MS
    if now >= start:
        raise ReadOnlyError(
            "NEEDS_A_NEW_YES: the day that this yes would have started has begun"
        )
    return start


def _copy(rows: Mapping[str, rec.CoinRows], first: int, until: int) -> dict[str, Any]:
    """The closed candles and payments of these days."""
    found: dict[str, Any] = {}
    for coin in rec.COINS:
        one = rows[coin]
        for kind, part in (("15m", one.quarters), ("1h", one.hours)):
            found[f"{coin} {kind}"] = [
                list(row[:6])
                for row in part
                if first <= int(row[0]) <= until - data.STEPS[kind]
            ]
        found[f"{coin} {data.FUNDING}"] = [
            [str(at), str(rate)] for at, rate in one.funding if first <= at <= until
        ]
    return found


def _set_up(store: data.Store, frozen: rec.Frozen, start: int, until: int) -> None:
    """Every rule of every coin must be warm by the last hour that was copied."""
    if empty := sorted({c for (c, _), rows in store.rows.items() if not rows}):
        raise ReadOnlyError(f"NOT_SET_UP: no rows for {', '.join(empty)}")
    until -= until % HOUR_MS
    tools, members = ah.heard_by(
        {c: closed_by(one, until) for c, one in store.coins().items()},
        frozen, start, until,
    )  # fmt: skip
    # Asked as if the record began long before: when would each coin count?
    early = Market(
        tools.market.coins, False, {},
        limits=Limits(rec.COINS, start - rec.WARM_UP_DAYS * DAY_MS, until),
    )  # fmt: skip
    lacking = {
        coin
        for member in members.values()
        for coin, at in counts_from(early, member.signal, member.timeframe).items()
        if at >= until
    }
    if lacking:
        raise ReadOnlyError(
            f"NOT_SET_UP: too few rows for {', '.join(sorted(lacking))}"
        )


def begin(
    folder: Path,
    yes: Yes,
    freeze_sha256: str,
    clock: data.Clock,
    rows: Callable[[], Mapping[str, rec.CoinRows]],
) -> tuple[str, int, int]:
    """Before S. Returns the start record's sha256, S and E."""
    facts, frozen = _frozen(folder, freeze_sha256)
    if (folder / START).exists() or (folder / data.DAYS).exists():
        raise ReadOnlyError("STARTED_BEFORE: the record has its start record")
    now = clock()
    start = start_of(yes, facts, now)
    copied = _copy(rows(), start - rec.WARM_UP_DAYS * DAY_MS, now)
    store = data.Store()
    store.warm_up(copied)
    _set_up(store, frozen, start, now)
    raw = gzip.compress(json.dumps(copied).encode(), 6, mtime=0)
    write_whole(folder / WARM_UP, raw)
    end = end_of(start)
    now = clock()
    start_of(yes, facts, now)  # the copy took time: is it still before S?
    record = _bytes(
        {
            "record_id": ah.RECORD_ID,
            "freeze_sha256": freeze_sha256,
            "approval_of_the_start": yes.address,
            "approval_created_at": rec._iso_ms(yes.created),
            "approval_text_sha256": yes.sha256,
            "start_ms": start,
            "start": rec._iso_ms(start),
            "end_ms": end,
            "end": rec._iso_ms(end),
            "warm_up_sha256": sha(raw),
            "written_at": rec._iso_ms(now),
        }
    )
    write_whole(folder / START, record)
    return sha(record), start, end


def stop(folder: Path, yes: Yes, now: int) -> int:
    """The owner ends the record early. Returns the moment: the last quarter that is
    over. Everything taken before it stays."""
    started, digest = _record(folder / START)
    if (folder / STOP).exists():
        raise ReadOnlyError("STOPPED_BEFORE: the moment is written down already")
    at: int = now - now % QUARTER
    if not started["start_ms"] < at < started["end_ms"]:
        raise ReadOnlyError("NOT_RUNNING: a stop lies after S and before E")
    body = {
        "record_id": ah.RECORD_ID,
        "start_sha256": digest,
        "approval_of_the_stop": yes.address,
        "stopped_at_ms": at,
        "stopped_at": rec._iso_ms(at),
    }
    write_whole(folder / STOP, _bytes(body))
    return at


# ---- the program that runs all day --------------------------------------------------------------------


def _stopped(folder: Path, record: str) -> int | None:
    if not (folder / STOP).exists():
        return None
    found, _ = _record(folder / STOP)
    if found["start_sha256"] != record:
        raise ReadOnlyError(f"WRONG_RECORD: {STOP} belongs to another start")
    at: int = found["stopped_at_ms"]
    return at


def program_of(folder: Path, clock: data.Clock) -> Program:
    """Everything that is on disk, checked and read."""
    started, digest = _record(folder / START)
    fixed, frozen = _frozen(folder, started["freeze_sha256"])
    raw = (folder / WARM_UP).read_bytes()
    if sha(raw) != started["warm_up_sha256"]:
        raise ReadOnlyError(f"WRONG_RECORD: {WARM_UP} is not the copy of the start")
    store = data.Store()
    store.warm_up(json.loads(gzip.decompress(raw)))
    made = Program(
        Terms(frozen, started["start_ms"], started["end_ms"], _stopped(folder, digest)),
        data.Journal(folder, digest),
        Saved(store),
        clock,
        calendars_in_use(),
    )
    stopped = made.terms.stopped
    facts = {
        "record_id": ah.RECORD_ID,
        "label": LABEL,
        "start": started["start"],
        "end": started["end"],
        "stopped_at": None if stopped is None else rec._iso_ms(stopped),
        "order_minimums_read_on": fixed["running_record"]["order_minimums_read_on"],
        "above_the_sentences": fixed["above_the_sentences"],
        "sentences_on_old_years": fixed["sentences_on_old_years"],
    }
    made.publish = lambda program: counted.write(folder, facts, program)
    made.load()
    return made


def _say(folder: Path, last: Mapping[str, Any], said: str, now: int) -> None:
    """The status file when no round was possible; the last one's facts stay in it."""
    body = {
        **last,
        "record_id": ah.RECORD_ID,
        "status": said,
        "ran_at": rec._iso_ms(now),
    }
    write_whole(folder / STATUS, _bytes(body))


def serve(
    folder: Path,
    clock: data.Clock,
    client: Callable[[], httpx.Client],
    pause: Callable[[float], None] = time.sleep,
    go_on: Callable[[], bool] = lambda: True,
) -> None:
    """Two rounds an hour. One that fails is tried again after a minute; when the exchange
    asks for fewer questions none is put for as long as it says. A refusal ends the
    program; the status then says REFUSED."""
    while go_on() and not (folder / START).is_file():
        pause(WAIT_SECONDS)  # frozen perhaps, but not started
    if not go_on():
        return
    with only_one(folder / "record.lock"):
        status: dict[str, Any] = {}
        try:
            _rounds(folder, clock, client, pause, go_on, status)
        except ReadOnlyError as exc:
            _say(folder, status, f"REFUSED: {str(exc).split(':')[0]}", clock())
            raise


def _rounds(
    folder: Path,
    clock: data.Clock,
    client: Callable[[], httpx.Client],
    pause: Callable[[float], None],
    go_on: Callable[[], bool],
    status: dict[str, Any],
) -> None:
    program = program_of(folder, clock)
    done, close, not_before = 0, 0, 0
    while go_on():
        now = clock()
        due = (now - ROUND_AFTER) // HALF * HALF
        stopped = _stopped(folder, program.journal.record)
        if stopped != program.terms.stopped:
            program = program_of(folder, clock)
            done = close = 0
        # A clock that was set back must not keep the record waiting.
        waits = now < not_before <= now + DAY_MS
        if due == done or waits or status.get("status") in ("ENDED", "STOPPED"):
            pause(WAIT_SECONDS)
            continue
        try:
            with client() as http:
                found = program.run(data.Exchange(http, clock, pause), pause, close)
            if found is not None:
                status.update(found)
                close = rec._parse(found["last_round"])
                write_whole(folder / STATUS, _bytes(status))
            if close >= due:
                done = due
            else:  # this clock is ahead: ask for the exchange's again soon
                not_before = clock() + AGAIN_AFTER
        except data.Throttled as exc:
            not_before = clock() + exc.seconds * 1000
            _say(folder, status, "ASKED_TO_WAIT", clock())
        except data.FAILURES as exc:
            not_before = clock() + AGAIN_AFTER
            _say(folder, status, f"ROUND_FAILED: {type(exc).__name__}", clock())


def _clock() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


def main() -> int:
    if os.environ.get(ENABLE_ENV) != "enabled":
        print(f"{ah.RECORD_ID}: off ({ENABLE_ENV} is not enabled)", flush=True)
        while True:  # an end would only make Docker start it again
            time.sleep(3600)

    def work() -> None:
        print(f"{ah.RECORD_ID}: {LABEL}", flush=True)
        serve(SERVICE_FOLDER, _clock, lambda: httpx.Client(timeout=20.0))

    return guarded_plain(work, [SERVICE_FOLDER])


# ---- the command ----------------------------------------------------------------------------------------


STAGES = ("freeze", "start", "stop")


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "all-hours-paper",
        help=f"{ah.RECORD_ID} (#516): T1, R2 and T3 on paper at every hour, a record"
        " without a verdict. Freeze, start and stop each need the owner's own yes.",
    )
    command.add_argument("--stage", choices=STAGES, required=True)
    command.add_argument(
        "--folder", type=Path, default=Path(f"research-data/{ah.RECORD_ID}")
    )
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    command.add_argument(
        "--yes", type=Path, help="The json of the #516 comment for this very stage"
    )
    command.add_argument(
        "--hand",
        type=Path,
        default=Path("research-data") / rec.FOLDER,
        help="The running paper record's folder, only read",
    )
    command.add_argument("--hand-freeze-sha256", help="For freeze: as posted on #516")
    command.add_argument("--freeze-sha256", help="For start: as posted on #516")
    command.add_argument("--start-sha256", help="For stop: as posted on #516")


def _need(value: str | None, name: str) -> str:
    if not value:
        raise ReadOnlyError(f"NEEDS_A_HASH: give --{name}")
    return value


def run_command(args: Any) -> int:
    def work(commit: str) -> None:
        library.require(args.texts, ah.TEXTS)
        if args.stage == "freeze":
            wanted = _need(args.hand_freeze_sha256, "hand-freeze-sha256")
            yes = read_yes(args.yes, "freeze", wanted)
            hand = (args.hand / rec.FREEZE_FILE).read_bytes()
            if sha(hand) != wanted:
                raise ReadOnlyError(
                    "WRONG_RECORD: not the running record's freeze record"
                )
            digest = freeze(args.folder, hand, commit, yes, _clock())
            print(f"wrote {FREEZE}, sha256 {digest}")
            print("Post this sha256 on #516. No price was opened.")
        elif args.stage == "start":
            wanted = _need(args.freeze_sha256, "freeze-sha256")
            yes = read_yes(args.yes, "start", wanted)
            digest, start, end = begin(
                args.folder, yes, wanted, _clock, lambda: rec.load_inputs(args.hand)
            )
            print(f"S {rec._iso_ms(start)}, E {rec._iso_ms(end)}")
            print(f"wrote {START}, sha256 {digest}")
            print("Post all three on #516 BEFORE S.")
        else:
            wanted = _need(args.start_sha256, "start-sha256")
            yes = read_yes(args.yes, "stop", wanted)
            _record(args.folder / START, wanted)
            at = stop(args.folder, yes, _clock())
            print(f"The record ends at {rec._iso_ms(at)}. What was taken stays.")

    return guarded(work, (args.folder, args.texts, args.yes, args.hand))


if __name__ == "__main__":
    raise SystemExit(main())
