"""``order-flow-paper-v1``: the commands of the paper record (#516).

- ``self-check``: the rules on made-up data, with the example of the text.
- ``band-check``: one recorder day, once: is the 0.10% band known often enough? If
  not, OF3 and its twin do not start. No signal, no result.
- ``rehearsal``: fixes 14 days with counts only. After a technical fault it starts
  again with ``--fault`` and the same yes.
- ``freeze``: everything that is fixed. Opens no market file.
- ``start``: after the owner's yes and before S.
- ``day``: every morning, for each archived day that was not checked yet.
- ``repair``, ``impossible``, ``stop``: as the text allows them.

The folder holds ``band-check.json``, ``freeze.json``, ``start.json``, ``stop.json``,
``check/``, and Lane E's ``live/`` and ``exchange/``. A finished rehearsal is moved to
``rehearsal-N/``. SIMULATED: no order path, no exchange key, no verdict.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trading_platform_api.recorder.summaries import _market_entries, manifest_entries
from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import flow_paper_day as days
from trading_platform_api.research import flow_paper_repair as repairs
from trading_platform_api.research import flow_paper_self_check as own
from trading_platform_api.research.crowded_positioning import http_get
from trading_platform_api.research.flow_paper_book import ASKS, BIDS, LiveBook, View
from trading_platform_api.research.flow_paper_engine import Settings
from trading_platform_api.research.flow_paper_events import (
    BOOK,
    COINS,
    DAY,
    MINUTE,
    Change,
    Clock,
    Gap,
    Picture,
)
from trading_platform_api.research.flow_paper_feed import Feed
from trading_platform_api.research.flow_paper_readings import NEEDS_A_NOTE, READINGS
from trading_platform_api.research.flow_paper_rules import NEEDED
from trading_platform_api.research.long_run import low_priority, only_one, write_whole
from trading_platform_api.research.read_only_report import ReadOnlyError, guarded

STUDY = "order-flow-paper-v1"
LABEL = "Research paper record, unvalidated: simulated, no verdict, no order sent"
MARKER = "<!-- owner-answer:" + STUDY + "-{} -->"
TEXT_SHA = "fb220cbc55718cc4d2a94fe505028671b33ac3ba549e72f73d265f709b531f8a"  # pragma: allowlist secret
TEXTS: dict[str, tuple[str, str]] = {
    "order-flow-paper-v1.md": ("issuecomment-8229277993", TEXT_SHA),
    "order-flow-paper-v1-approval.md": (
        "issuecomment-8229890276",
        "c6dd9b7c70b27b2e033112b221fa5e03e59aa94431389ed24bf28439d0276dea",  # pragma: allowlist secret
    ),
    "order-flow-paper-v1-build-approval.md": (
        "issuecomment-8230016581",
        "2bf373fb98796c798a1e0236f65ccd8462e5960e635101eb9a4187c7a59e5b1d",  # pragma: allowlist secret
    ),
}
# The readings note for points 6, 7 and 10, and its approval, once they exist. Without
# them there is no freeze.
NOTE: tuple[str, ...] = ()

BAND, FREEZE, START, STOP = "band-check.json", "freeze.json", "start.json", "stop.json"
REHEARSAL_DAYS = 14
ENDS_A_DAY = 1440
PUBLIC_WORDS = "daily public files"
REPAIR_WORDS = "repair from public trades"
RULE_FILES = (
    "events",
    "feed",
    "book",
    "rules",
    "trades",
    "engine",
    "accounts",
    "table",
)


def _bytes(body: Mapping[str, Any]) -> bytes:
    return (json.dumps(body, indent=1, sort_keys=True) + "\n").encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def rules_code() -> str:
    """One hash over the files that decide signals, trades, accounts and tables."""
    folder = Path(__file__).parent
    found = hashlib.sha256()
    for name in RULE_FILES:
        text = (folder / f"flow_paper_{name}.py").read_text("utf-8")
        found.update(f"{name}\n{text}\n".encode())
    return found.hexdigest()


# ---- the owner's yes, as saved from #516 ------------------------------------------


@dataclass(frozen=True)
class Yes:
    address: str
    created: int
    body: str

    @property
    def sha256(self) -> str:
        return sha(self.body.encode())


def read_yes(path: Path | None, what: str, *names: str) -> Yes:
    """A comment saved whole with ``gh api``. It begins with this step's marker and
    holds ``names``. That the words are the owner's, a person checks."""
    if path is None or not path.is_file():
        raise ReadOnlyError(f"NEEDS_A_YES: give --yes, the #516 comment for {what}")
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
    for name in names:
        if name not in body:
            raise ReadOnlyError(f"WRONG_APPROVAL: that comment does not name {name}")
    return Yes(address, created, body)


def saved(path: Path, sha256: str | None = None) -> tuple[dict[str, Any], str]:
    body = days.read_json(path, path.name)
    digest = sha(path.read_bytes())
    if sha256 is not None and digest != sha256:
        raise ReadOnlyError(f"WRONG_RECORD: {path.name} is not the one that was posted")
    if body.get("study") != STUDY:
        raise ReadOnlyError(f"WRONG_RECORD: {path.name}")
    return body, digest


# ---- the band check ------------------------------------------------------------------


def band_day(root: Path) -> int:
    """The latest archived day that is whole and allowed, chosen from the names and
    times in the manifests alone; no market row is opened for it."""
    for manifest in sorted((root / "manifests").glob("20??-??-??.jsonl"), reverse=True):
        day = days.start_of(manifest.stem)
        if days.is_protected(day) or days.is_protected(day - DAY):
            continue
        if manifest.stem.endswith("-01"):
            continue
        entries = _market_entries(manifest_entries(root, manifest.stem), "usdm")
        hours = {entry["file"].rsplit("/", 1)[-1][5:16] for entry in entries}
        before = root / "manifests" / f"{days.name_of(day - DAY)}.jsonl"
        if len(hours) == 24 and before.is_file():
            return day
    raise ReadOnlyError("NO_DAY: no whole day is allowed for the band check")


def band_counts(source: days.Source, day: int) -> dict[str, dict[str, int]]:
    """At how many of the day's 1,440 minute ends, from 00:00 to 23:59, the band was
    known. The last hour of the day before gives the book at 00:00."""
    today, _ = source.files(days.name_of(day), ())
    earlier, _ = source.files(days.name_of(day - DAY), ())
    edge = day - 60 * MINUTE
    needed = [e for e in earlier if days.millis(e["last_recv"]) >= edge]
    feeds = {coin: Feed(coin, patience_ms=None) for coin in COINS}
    books = {coin: LiveBook() for coin in COINS}
    counts = {coin: {"minute_ends": 0, BIDS: 0, ASKS: 0} for coin in COINS}

    def take(coin: str, events: Iterable[Any]) -> None:
        book, count = books[coin], counts[coin]
        for event in events:
            if isinstance(event, Change):
                book.change(event)
            elif isinstance(event, Picture):
                book.picture(event)
            elif isinstance(event, Gap) and event.stream == BOOK:
                book.broken()
            elif isinstance(event, Clock) and day <= event.at < day + DAY:
                count["minute_ends"] += 1
                view = book.before(event.at)
                for side in (BIDS, ASKS):
                    known = isinstance(view, View) and view.band_known(side)
                    count[side] += known

    for conn, msg in source.messages([*needed, *today]):
        for coin, feed in feeds.items():
            take(coin, feed.message(conn, msg))
    for coin, feed in feeds.items():
        take(coin, feed.finish())
    return counts


def band_check(folder: Path, root: Path, yes: Yes, commit: str, now: int) -> str:
    """One try. The day is written down before anything is read, so that a cut-off run
    can only go on with the same day."""
    if (folder / BAND).exists():
        raise ReadOnlyError("CHECKED_BEFORE: the band check is made once")
    chosen = folder / "band-check-day.json"
    if chosen.exists():
        day = days.start_of(saved(chosen)[0]["day"])
    else:
        day = band_day(root)
        write_whole(chosen, _bytes({"study": STUDY, "day": days.name_of(day)}))
    counts = band_counts(days.Source(root), day)
    enough = all(count[s] >= NEEDED for count in counts.values() for s in (BIDS, ASKS))
    body = {
        "study": STUDY,
        "day": days.name_of(day),
        "approval": yes.address,
        "code_commit": commit,
        "rules_code_sha256": rules_code(),
        "written_at_ms": now,
        "needed": NEEDED,
        "of": ENDS_A_DAY,
        "counts": counts,
        "of3_starts": enough,
    }
    write_whole(folder / BAND, _bytes(body))
    word = "OF3 starts" if enough else "OF3 and its twin do NOT start"
    return f"band check on {days.name_of(day)}: {counts}. {word}"


# ---- rehearsal, freeze, start ----------------------------------------------------------


def first_day(created: int, now: int) -> int:
    """The first UTC midnight after the yes whose lead-in days may be opened."""
    start = created - created % DAY + DAY
    while any(days.is_protected(start - k * DAY) for k in range(3)):
        start += DAY
    if now >= start:
        raise ReadOnlyError("NEEDS_A_NEW_YES: that yes's first day has begun already")
    return start


def a_year_later(start: int) -> int:
    first = datetime.fromtimestamp(start / 1000, UTC)
    try:
        last = first.replace(year=first.year + 1)
    except ValueError:  # 29 February
        last = first.replace(year=first.year + 1, day=28)
    return int(last.timestamp() * 1000)


def _start_record(
    mode: str, start: int, end: int, yes: Yes, commit: str, now: int, with_of3: bool
) -> dict[str, Any]:
    return {
        "study": STUDY,
        "label": LABEL,
        "mode": mode,
        "from": days.name_of(start),
        "until": days.name_of(end),  # not included
        "of3": with_of3,
        "approval": yes.address,
        "approval_sha256": yes.sha256,
        "rules_sha256": TEXT_SHA,
        "rules_code_sha256": rules_code(),
        "code_commit": commit,
        "written_at_ms": now,
    }


def _put_aside(folder: Path) -> None:
    """A rehearsal that is over keeps all its files, in its own folder."""
    number = 1
    while (folder / f"rehearsal-{number}").exists():
        number += 1
    aside = folder / f"rehearsal-{number}"
    aside.mkdir()
    for name in (days.CHECK, START):
        if (folder / name).exists():
            (folder / name).rename(aside / name)


def rehearse(
    folder: Path, yes: Yes, commit: str, now: int, fault: str | None
) -> dict[str, Any]:
    if (folder / FREEZE).exists():
        raise ReadOnlyError("FROZEN_BEFORE: the rehearsal comes before the freeze")
    band, _ = saved(folder / BAND)
    created = yes.created
    if (folder / START).exists():
        before, _ = saved(folder / START)
        if not fault:
            raise ReadOnlyError("STARTED_BEFORE: a new try needs --fault, what broke")
        if before["approval"] != yes.address:
            raise ReadOnlyError("WRONG_APPROVAL: a new try goes on with the first yes")
        created = now
    start = first_day(created, now)
    end = start + REHEARSAL_DAYS * DAY
    body = _start_record(
        days.REHEARSAL, start, end, yes, commit, now, band["of3_starts"]
    )
    if fault:
        body["technical_fault_of_the_last_try"] = fault
        _put_aside(folder)
    write_whole(folder / START, _bytes(body))
    return body


def freeze(folder: Path, yes: Yes, commit: str, now: int) -> str:
    if (folder / FREEZE).exists():
        raise ReadOnlyError("FROZEN_BEFORE: the record has its freeze record")
    if not NOTE:
        raise ReadOnlyError(
            "NEEDS_THE_READINGS_NOTE: readings "
            + ", ".join(str(n) for n in NEEDS_A_NOTE)
            + " need a note with the owner's yes, pinned in this program"
        )
    band, band_sha = saved(folder / BAND)
    tried, tried_sha = saved(folder / START)
    done = days.day_folders(folder)
    if tried["mode"] != days.REHEARSAL or not done or (
        days.start_of(done[-1].name) + DAY < days.start_of(tried["until"])
    ):  # fmt: skip
        raise ReadOnlyError("NEEDS_THE_REHEARSAL: its 14 days are not all checked")
    if {one["rules_code_sha256"] for one in (tried, band)} != {rules_code()}:
        raise ReadOnlyError("RULES_CHANGED: the rules are not those of the rehearsal")
    body = {
        "study": STUDY,
        "label": LABEL,
        "approval": yes.address,
        "written_at_ms": now,
        "code_commit": commit,
        "rules_code_sha256": rules_code(),
        "texts_sha256": {f"{n} ({at})": sha for n, (at, sha) in TEXTS.items()},
        "band_check_sha256": band_sha,
        "rehearsal_start_sha256": tried_sha,
        "rehearsal_last_manifest_sha256": days.read_manifest(done[-1])[1],
        "of3_starts": band["of3_starts"],
        "coins": list(COINS),
        "start_rule": "S: the first 00:00 UTC after the yes to the start whose lead-in"
        " days may be opened. E: 12 calendar months later, not included",
        "protected_days": [*(list(span) for span in days.PROTECTED), *days.PILOT_DAYS],
        "readings": list(READINGS),
    }
    write_whole(folder / FREEZE, _bytes(body))
    return sha(_bytes(body))


def begin(
    folder: Path, yes: Yes, commit: str, freeze_sha256: str, now: int
) -> tuple[dict[str, Any], str]:
    frozen, _ = saved(folder / FREEZE, freeze_sha256)
    same_code(frozen, commit)
    if (folder / START).exists() and saved(folder / START)[0]["mode"] == days.RECORD:
        raise ReadOnlyError("STARTED_BEFORE: the record has its start record")
    if yes.created <= frozen["written_at_ms"]:
        raise ReadOnlyError("WRONG_APPROVAL: that yes is older than the freeze record")
    start = first_day(yes.created, now)
    end = a_year_later(start)
    of3 = frozen["of3_starts"]
    body = _start_record(days.RECORD, start, end, yes, commit, now, of3)
    body |= {
        "freeze_sha256": freeze_sha256,
        "repairs_approved": REPAIR_WORDS in yes.body,
    }
    _put_aside(folder)
    write_whole(folder / START, _bytes(body))
    return body, sha(_bytes(body))


def same_code(record: Mapping[str, Any], commit: str) -> None:
    if record["code_commit"] != commit:
        raise ReadOnlyError(
            "OTHER_CODE: this runs from its own checkout at the recorded commit"
        )


# ---- the daily step ----------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    settings: Settings
    record: dict[str, Any]
    sha256: str


def plan_of(folder: Path, start_sha256: str | None, commit: str) -> Plan:
    if not start_sha256:
        raise ReadOnlyError("NEEDS_THE_START: give --start-sha256")
    record, digest = saved(folder / START, start_sha256)
    same_code(record, commit)
    if record["mode"] == days.RECORD:
        frozen, _ = saved(folder / FREEZE, record["freeze_sha256"])
        same_code(frozen, commit)
    end = days.start_of(record["until"])
    if (folder / STOP).exists():
        end = min(end, saved(folder / STOP)[0]["at_ms"])
    settings = Settings(
        days.start_of(record["from"]),
        end,
        rehearsal=record["mode"] == days.REHEARSAL,
        with_of3=record["of3"],
    )
    return Plan(settings, record, digest)


def check_days(
    folder: Path,
    root: Path,
    plan: Plan,
    commit: str,
    lost: Sequence[str],
    say: Callable[[str], None],
) -> list[str]:
    """Every archived day that was not checked yet, in order."""
    source = days.Source(root)
    done: list[str] = []
    while True:
        day = days.next_day(folder, plan.settings)
        name = days.name_of(day)
        if plan.settings.rehearsal and day >= plan.settings.end:
            break
        if not (root / "manifests" / f"{name}.jsonl").is_file():
            break
        try:
            days.check_day(
                folder, source, plan.settings, commit, plan.sha256, lost, say
            )
        except ReadOnlyError as problem:
            if str(problem).startswith("RECORD_OVER"):
                break
            if done:  # what was finished stays, and the desk shows it
                days.write_now(folder, source, plan.settings)
            raise
        done.append(name)
    if done:
        days.write_now(folder, source, plan.settings)
    return done


def repair_all(
    folder: Path,
    root: Path,
    plan: Plan,
    commit: str,
    yes_file: Path | None,
    get: Callable[[str], bytes | None],
) -> list[str]:
    """Each lost stretch that is closed on both sides. The download needs the words in
    the yes to the start, or an own yes that names the coin and the first number."""
    source, said = days.Source(root), []
    seen: set[repairs.Stretch] = set()
    while True:
        found, facts = repairs.open_holes(folder)
        left = [one for one in found if one not in seen]
        if not left:
            break
        stretch = min(left, key=lambda one: (one.since, one.coin))
        seen.add(stretch)
        name = f"{stretch.coin} {stretch.after + 1}"
        approval = plan.record["approval"]
        if not plan.record.get("repairs_approved"):
            approval = read_yes(yes_file, "repair", name).address
        rows = repairs.fetch(stretch, get)
        more = {
            "code_commit": commit,
            "start_sha256": plan.sha256,
            "approval": approval,
        }
        keys = found[stretch]
        repairs.repair(folder, source, stretch, keys, facts, rows, more)
        said.append(f"{name} to {stretch.before - 1}: {len(keys)} trades replayed")
    if said:
        days.write_now(folder, source, plan.settings)
    return said


def stop(folder: Path, plan: Plan, yes: Yes) -> int:
    """No signal and no entry from the owner's word on. What a check has settled
    before stays."""
    if (folder / STOP).exists():
        raise ReadOnlyError("STOPPED_BEFORE: the record has its stop")
    done = days.day_folders(folder)
    checked = 0
    if done:
        engines = days.carried_from(done[-1]).engines.values()
        checked = max((engine.clock or 0) for engine in engines) + MINUTE
    at = max(yes.created, checked, plan.settings.start + 1)
    body = {
        "study": STUDY,
        "at_ms": at,
        "approval": yes.address,
        "approval_sha256": yes.sha256,
        "start_sha256": plan.sha256,
    }
    write_whole(folder / STOP, _bytes(body))
    return at


# ---- the command ----------------------------------------------------------------------------

STAGES = (
    "self-check", "band-check", "rehearsal", "freeze", "start", "day", "repair",
    "impossible", "stop",
)  # fmt: skip


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "order-flow-paper",
        help=f"{STUDY} (#516): three order-flow strategies on paper, without a verdict."
        " The band check, the rehearsal, the freeze and the start each need the owner's"
        " own yes.",
    )
    command.add_argument("--stage", choices=STAGES, required=True)
    command.add_argument("--folder", type=Path, default=Path(f"research-data/{STUDY}"))
    command.add_argument("--raw", type=Path, help="The local copy of the raw days")
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    command.add_argument("--yes", type=Path, help="The json of this stage's comment")
    command.add_argument("--fault", help="For a new rehearsal: what broke, in words")
    command.add_argument("--freeze-sha256", help="For start: as posted on #516")
    command.add_argument("--start-sha256", help="After a start: as it was printed")
    command.add_argument("--signal", help="For impossible: the signal's name")
    command.add_argument(
        "--lost", action="append", default=[],
        help="For day: a raw file that is lost for good, as the refusal names it",
    )  # fmt: skip


def _clock() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


def run_command(args: Any) -> int:
    def raw() -> Path:
        if args.raw is None:
            raise ReadOnlyError("NEEDS_THE_RAW_COPY: give --raw")
        return Path(args.raw)

    def work(commit: str) -> None:
        library.require(args.texts, TEXTS)
        low_priority()
        if args.stage != "day":
            print(own.self_check(), flush=True)
        if args.stage == "self-check":
            return
        with only_one(args.folder / "record.lock"):
            _stage(args, commit, _clock(), raw)

    return guarded(work, (args.folder, args.raw, args.texts, args.yes))


def _stage(args: Any, commit: str, now: int, raw: Callable[[], Path]) -> None:
    folder, stage = args.folder, args.stage
    if stage == "band-check":
        yes = read_yes(args.yes, stage)
        print(band_check(folder, raw(), yes, commit, now))
        return
    if stage == "rehearsal":
        yes = read_yes(args.yes, stage)
        body = rehearse(folder, yes, commit, now, args.fault)
        digest = sha((folder / START).read_bytes())
        print(f"rehearsal {body['from']} until {body['until']} (not included)")
        print(f"wrote {START}, sha256 {digest}")
        return
    if stage == "freeze":
        yes = read_yes(args.yes, stage, STUDY)
        print(f"wrote {FREEZE}, sha256 {freeze(folder, yes, commit, now)}")
        print("Post this sha256 on #516. No market file was opened.")
        return
    if stage == "start":
        if not args.freeze_sha256:
            raise ReadOnlyError("NEEDS_THE_FREEZE: give --freeze-sha256")
        yes = read_yes(args.yes, stage, args.freeze_sha256, PUBLIC_WORDS)
        body, digest = begin(folder, yes, commit, args.freeze_sha256, now)
        print(f"S {body['from']}, E {body['until']} (not included), 00:00 UTC")
        covered = "are" if body["repairs_approved"] else "are NOT"
        print(f"repairs from public trades {covered} covered by this yes")
        print(f"wrote {START}, sha256 {digest}")
        print("Post both and this sha256 on #516 BEFORE S. If not, there is no start.")
        return
    plan = plan_of(folder, args.start_sha256, commit)
    if stage == "day":
        done = check_days(
            folder, raw(), plan, commit, args.lost, lambda s: print(s, flush=True)
        )
        waits = days.name_of(days.next_day(folder, plan.settings))
        print(f"checked: {', '.join(done) or 'no new day'}; next day: {waits}")
        return
    if plan.settings.rehearsal:
        raise ReadOnlyError("NOT_IN_A_REHEARSAL: it has no trades")
    if stage == "repair":
        said = repair_all(folder, raw(), plan, commit, args.yes, http_get)
        print("\n".join(said) or "no lost stretch can be repaired now")
    elif stage == "impossible":
        yes = read_yes(args.yes, stage, str(args.signal))
        more = {"approval": yes.address, "start_sha256": plan.sha256}
        repairs.impossible(folder, args.signal, more | {"code_commit": commit})
        days.write_now(folder, days.Source(raw()), plan.settings)
        print(f"{args.signal}: no repair; its accounts end at the lost stretch")
    else:
        at = stop(folder, plan, read_yes(args.yes, stage, plan.sha256))
        print(f"stopped at {datetime.fromtimestamp(at / 1000, UTC):%Y-%m-%d %H:%M:%S}")
        print("Open trades run to their own end; go on with the daily step until then")
