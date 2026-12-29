"""``l2-free-pilot-v1``: the one read of BTC and ETH, 2025 and 2026 (#516).

Fixed in change 3 (issuecomment-8112555260) and in the text that puts these two years
first (issuecomment-8139475448, approved in issuecomment-8141295645).

It reads what a finished ``l2-pilot-stage1`` run of a fixed plan left behind, and
changes nothing there: no write, no lock, no rename. In order:

1. Timings only: are all coin-days of the read there, and can the tool's own folder be
   written? If not, it refuses and the read
   is not used up. A day that the vendor does not offer, or first 16 days that were not
   complete by the end of 2027-03-01 UTC, give "Insufficient evidence" with no count
   opened.
2. A mark in the user's home folder. From here on the read is used, also after a crash.
3. The counts are copied to the tool's own folder, each checked against the hash that
   the run wrote. The report is built from the copies. The saved mids are never opened.
4. Step 1 of the decision rule (change 2, section 5), with the rule for thin
   coin-years.

A second read is allowed once, on 48 coin-days, and only after "Thin". Information only:
no price move, no trading verdict, no ledger row.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trading_platform_api.research import l2_pilot0 as stage0
from trading_platform_api.research.l2_checks_synthetic import OPENING, sources, write
from trading_platform_api.research.l2_day import FORMAT, process
from trading_platform_api.research.l2_pilot0 import KINDS, STUDY_ID, Listing
from trading_platform_api.research.l2_pilot1 import (
    FIRST_16,
    FIRST_16_CLOSED,
    FIRST_48,
    FIRST_COINS,
    TEXTS,
    CoinDay,
    check_comment,
    check_texts,
    coin_plan,
    fixed_days,
    fixed_order,
    project,
    timed_items,
)
from trading_platform_api.research.l2_report import (
    FLAG_YEARS,
    MIN_USED,
    build_report,
    to_markdown,
)
from trading_platform_api.research.long_run import check_code, write_whole
from trading_platform_api.research.orderflow0_sources import DATA_ENV, data_dir
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded_plain,
    write_pair,
)

FIRST, SECOND = "first", "second"
PLAN_OF = {FIRST: FIRST_16, SECOND: FIRST_48}
MIN_EVENTS = 100  # of detector B's main run, in a required coin-year
CLOSED, THIN, OPEN = "Closed", "Thin", "Open"
INSUFFICIENT = "Insufficient evidence"
NOT_JUDGED = "NOT_JUDGED"
FEW_ORDERS = f"under {MIN_USED:,} used orders"
FEW_EVENTS = f"under {MIN_EVENTS} events"
FOLLOWS = {
    CLOSED: "The round ends. Nothing more is downloaded.",
    THIN: "One extension: the other 32 monthly days of 2025 and 2026. Then a second and"
    " final read on all 48 coin-days.",
    OPEN: "The days for stage 2 may be completed in the fixed order. Stage 2 needs its"
    " own text and its own yes from the owner.",
    INSUFFICIENT: "The round ends without an answer. It is not called a failure.",
}


def read_name(which: str) -> str:
    return f"{STUDY_ID}-{which}-read"


# ---- the rule (issuecomment-8139475448, sections 3 and 4) -------------------------------


def coin_year_result(found: Mapping[str, Any]) -> tuple[str, list[str]]:
    """Detector B in one required coin-year, and what it is short of."""
    b = found["detectors"]["B"]
    short = [
        words
        for words, apply in (
            (FEW_ORDERS, found["trade_check"]["used_orders"] < MIN_USED),
            (FEW_EVENTS, b["main"] < MIN_EVENTS),
        )
        if apply
    ]
    if short:
        return THIN, short
    return (OPEN if b["label"] == "RELIABLE" else CLOSED), []


def result_of(which: str, years: Mapping[str, Any]) -> dict[str, Any]:
    """A coin-year that closes the route closes it, also beside a thin one."""
    rows = []
    for coin in FIRST_COINS:
        for year in FLAG_YEARS:
            found = years[coin][str(year)]
            said, short = coin_year_result(found)
            b = found["detectors"]["B"]
            rows.append(
                {
                    "coin": coin,
                    "year": year,
                    "coin_days": found["coin_days"],
                    "used_orders": found["trade_check"]["used_orders"],
                    "events": b["main"],
                    "label": NOT_JUDGED if short else b["label"],
                    "short_of": short,
                    "result": said,
                }
            )
    results = {row["result"] for row in rows}
    if CLOSED in results:
        result = CLOSED
    elif THIN in results:
        result = THIN if which == FIRST else INSUFFICIENT
    else:
        result = OPEN
    return {"result": result, "what_follows": FOLLOWS[result], "coin_years": rows}


def without_thin_labels(years: Mapping[str, Any]) -> dict[str, Any]:
    """The same figures. A thin required coin-year is called neither RELIABLE nor
    FRAGILE for detector B."""
    found: dict[str, Any] = copy.deepcopy(dict(years))
    for coin in FIRST_COINS:
        for year in FLAG_YEARS:
            _, short = coin_year_result(found[coin][str(year)])
            b = found[coin][str(year)]["detectors"]["B"]
            if short:
                b["label"] = NOT_JUDGED
                b["words"] = [*b["words"], *short]
    return found


# ---- the run's output, only read --------------------------------------------------------


@dataclass(frozen=True)
class Output:
    """One finished run's folder. Files are opened for reading, whole and shortly."""

    folder: Path

    def path(self, item: CoinDay, part: str) -> Path:
        return self.folder / part / f"{item[0]}-{item[1].isoformat()}.json"


def named(item: CoinDay) -> str:
    return f"{item[0]}-{item[1].isoformat()}"


def items_of(which: str) -> list[CoinDay]:
    return [(coin, day) for day in fixed_days(PLAN_OF[which]) for coin in FIRST_COINS]


def read_timings(output: Output, items: Sequence[CoinDay]) -> dict[CoinDay, bytes]:
    """The timings of the finished coin-days: file facts, no count of an event."""
    return {
        item: output.path(item, "timing").read_bytes()
        for item in items
        if output.path(item, "timing").is_file()
    }


def why_not_opened(
    which: str, timings: Mapping[CoinDay, Mapping[str, Any]], now: datetime
) -> str:
    """The reason for "Insufficient evidence" with no count opened, or nothing. An
    unfinished run before the last date is refused: that read is not used up."""
    items = items_of(which)
    left = [item for item in items if item not in timings]
    if left and not (which == FIRST and now >= FIRST_16_CLOSED):
        raise ReadOnlyError(
            f"NOT_COMPLETE: {len(items) - len(left)} of {len(items)} coin-days are"
            " done. Nothing was opened, and the read is not used up"
        )
    if which == FIRST:
        late = [
            item
            for item, timing in timings.items()
            if datetime.fromisoformat(timing["finished_utc"]) >= FIRST_16_CLOSED
        ]
        if left or late:
            return (
                f"{len(left) + len(late)} of the first 16 coin-days were not complete"
                " by the end of 2027-03-01 UTC"
            )
    missing = [named(item) for item in items if "missing" in timings[item]]
    if missing:
        return f"not offered by the vendor: {', '.join(missing)}"
    return ""


def copy_counts(
    output: Output, items: Sequence[CoinDay], timings: Mapping[CoinDay, bytes], to: Path
) -> tuple[dict[CoinDay, dict[str, Any]], dict[str, str]]:
    """Counts and timings into the tool's own folder; the counts as read back from
    there, and the hash of every copy."""
    counts, hashes = {}, {}
    for item in items:
        name = f"{named(item)}.json"
        write_whole(to / "timing" / name, timings[item])
        hashes[f"timing/{name}"] = hashlib.sha256(timings[item]).hexdigest()
        write_whole(to / "counts" / name, output.path(item, "counts").read_bytes())
        copied = (to / "counts" / name).read_bytes()
        digest = hashlib.sha256(copied).hexdigest()
        if digest != json.loads(timings[item])["counts_sha256"]:
            raise ReadOnlyError(
                f"RESULT_CHANGED: {named(item)} is not what was written"
            )
        hashes[f"counts/{name}"] = digest
        counts[item] = json.loads(copied)
    return counts, hashes


def listing_of(sizes: bytes, items: Sequence[CoinDay]) -> Listing:
    """The sizes of the days of this read alone."""
    files = json.loads(sizes)["files"]
    return {
        coin: {
            kind: {
                day.isoformat(): files[coin][kind][day.isoformat()]
                for day in sorted(d for c, d in items if c == coin)
            }
            for kind in KINDS
        }
        for coin in FIRST_COINS
    }


# ---- once -------------------------------------------------------------------------------


def register() -> Path:
    """One for the user, not for a folder. It is never deleted or edited by hand."""
    return Path.home() / ".l2-free-pilot-v1-reads"


def as_bytes(found: Mapping[str, Any]) -> bytes:
    return (json.dumps(found, indent=1, sort_keys=True) + "\n").encode()


def check_turn(marks: Path, which: str, first_sha256: str | None) -> dict[str, Any]:
    """Whether this read may begin; the first read's mark for a second one."""
    if (marks / f"{which}.json").exists():
        raise ReadOnlyError(
            f"READ_BEFORE: the {which} read has begun once. It is not repeated, also if"
            " it broke off"
        )
    if which == FIRST:
        return {}
    path = marks / f"{FIRST}.json"
    first = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    if first.get("result") != THIN:
        raise ReadOnlyError(
            'NO_SECOND_READ: it is allowed only after a first read that said "Thin"'
        )
    if first.get("report_sha256") != first_sha256:
        raise ReadOnlyError(
            "WRONG_FIRST_REPORT: --second needs the sha256 of the first read's report"
        )
    found: dict[str, Any] = first
    return found


def check_writable(folder: Path) -> None:
    """Before the mark, so that a bad output folder does not use up the read."""
    test = folder / "write-test.tmp"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        test.write_bytes(b"test\n")
        test.unlink()
    except OSError as exc:
        raise ReadOnlyError(
            f"OUT_NOT_WRITABLE: {type(exc).__name__} in the folder of --out. Nothing"
            " was opened, and the read is not used up"
        ) from None


def begin(marks: Path, which: str, mark: Mapping[str, Any]) -> None:
    """Made new or not at all, so that two starts at one time give one read."""
    marks.mkdir(parents=True, exist_ok=True)
    try:
        with (marks / f"{which}.json").open("xb") as handle:
            handle.write(as_bytes(mark))
    except FileExistsError:
        raise ReadOnlyError(f"READ_BEFORE: the {which} read has begun once") from None


# ---- the read ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Read:
    which: str
    data: Path  # the pilot's data folder
    out: Path
    marks: Path
    commit: str  # of this tool
    run_commit: str
    approval: str  # the owner's yes to this read
    first_sha256: str | None = None
    now: Callable[[], datetime] = lambda: datetime.now(UTC)

    @property
    def own_folder(self) -> Path:
        return self.out / read_name(self.which)


def read_once(read: Read) -> str:
    """The report's text. Everything before ``begin`` leaves the read unused."""
    first = check_turn(read.marks, read.which, read.first_sha256)
    if first and first["run_commit"] != read.run_commit:
        raise ReadOnlyError("OTHER_CODE: the first read was on another commit's output")
    output, items = Output(read.data / "stage1" / read.run_commit), items_of(read.which)
    if not (output.folder / "sizes.json").is_file():
        raise ReadOnlyError("NO_RUN: there is no output of --run-commit in this folder")
    raw = read_timings(output, items)
    timings = {item: json.loads(data) for item, data in raw.items()}
    now = read.now().astimezone(UTC)
    closed_because = why_not_opened(read.which, timings, now)
    if not closed_because:
        lacking = [named(i) for i in items if not output.path(i, "counts").is_file()]
        if lacking:
            raise ReadOnlyError(f"NO_COUNTS: {', '.join(lacking)}")
    check_writable(read.out)
    check_writable(read.own_folder)
    began = now.isoformat(timespec="seconds")
    mark: dict[str, Any] = {
        "study": STUDY_ID,
        "read": read.which,
        "state": "opened",
        "began": began,
        "tool_commit": read.commit,
        "run_commit": read.run_commit,
    }
    begin(read.marks, read.which, mark)
    facts: dict[str, Any] = {
        "report": read_name(read.which),
        "study": STUDY_ID,
        "stage": 1,
        "format": FORMAT,
        "read": {
            "which": read.which,
            "at_utc": began,
            "approval": read.approval,
            "tool_commit": read.commit,
            "first_report_sha256": read.first_sha256,
            "state_of_the_run": f"{len(raw)} of {len(items)} coin-days done",
        },
        "code_commit": read.run_commit,
        "texts_sha256": {path.name: sha for path, sha in TEXTS.items()},
    }
    if closed_because:
        report = facts | {
            "decision": {
                "result": INSUFFICIENT,
                "what_follows": FOLLOWS[INSUFFICIENT],
                "because": closed_because,
                "coin_years": [],
            }
        }
        digest, text = write_pair(
            read.out, read_name(read.which), report, short_markdown
        )
        hashes: dict[str, str] = {}
    else:
        counts, hashes = copy_counts(output, items, raw, read.own_folder)
        changed = [
            name for name, sha in first.get("copies", {}).items() if hashes[name] != sha
        ]
        if changed:
            raise ReadOnlyError(f"RESULT_CHANGED since the first read: {changed[0]}")
        sizes = (output.folder / "sizes.json").read_bytes()
        write_whole(read.own_folder / "sizes.json", sizes)
        report = full_report(
            read.which, listing_of(sizes, items), items, timings, counts, facts
        )
        report["read"]["copies_sha256"] = hashes | {
            "sizes.json": hashlib.sha256(sizes).hexdigest()
        }
        digest, text = write_pair(
            read.out, read_name(read.which), report, full_markdown
        )
    mark |= {
        "state": "read",
        "result": report["decision"]["result"],
        "report_sha256": digest,
        "copies": hashes,
    }
    write_whole(read.marks / f"{read.which}.json", as_bytes(mark))
    return text


def full_report(
    which: str,
    listing: Listing,
    items: Sequence[CoinDay],
    timings: Mapping[CoinDay, Mapping[str, Any]],
    counts: Mapping[CoinDay, Mapping[str, Any]],
    facts: Mapping[str, Any],
) -> dict[str, Any]:
    plan = PLAN_OF[which]
    runs = [timings[item]["run"] for item in items]

    def said(name: str) -> str | None:
        return ", ".join(sorted({run[name] for run in runs if run[name]})) or None

    report = build_report(
        [(*item, timings[item], counts[item]) for item in fixed_order(listing, plan)],
        {coin: coin_plan(listing[coin]) for coin in FIRST_COINS},
        project(listing, plan, [timings[item] for item in timed_items()]),
        {
            **facts,
            "terms_comment": f"{stage0.ISSUE}#issuecomment-8028948521",
            "plan": plan,
            "run_approval": said("run_approval"),
            "owner_choice": said("owner_choice"),
            "vendor_permission": said("vendor_permission"),
            "download_again": said("download_again"),
            "raw_files_of_the_two_finished_days": {
                named(item): timings[item]["raw_files"] for item in timed_items()
            },
            "accepted_days": sorted(
                named(item) for item in items if timings[item]["accepted_by_hand"]
            ),
            "alignment_accepted": [
                {"coin_day": named(item), "choice": timings[item]["alignment_choice"]}
                for item in timed_items()
                if "alignment_choice" in timings[item]
            ],
        },
    )
    decision = result_of(which, report["coins"])
    flags = report["flags"]
    decision["open_flags"] = len(flags["days"]) + len(flags["coin_years"])
    return report | {
        "decision": decision,
        "coins": without_thin_labels(report["coins"]),
    }


def head_lines(report: Mapping[str, Any]) -> list[str]:
    read, decision = report["read"], report["decision"]
    lines = [
        f"# {report['study']}: the {read['which']} read of BTC and ETH, 2025 and 2026",
        "",
        f"**Result: {decision['result']}.** {decision['what_follows']}",
        "",
    ]
    if decision.get("because"):
        lines += [f"Because: {decision['because']}. No count was opened.", ""]
    for row in decision["coin_years"]:
        why = f" ({'; '.join(row['short_of'])})" if row["short_of"] else ""
        lines.append(
            f"- {row['coin']} {row['year']}, detector B, {row['coin_days']} days:"
            f" {row['label']}, {row['events']:,} events, {row['used_orders']:,} used"
            f" orders: {row['result']}{why}"
        )
    if decision.get("open_flags"):
        lines += [
            "",
            f"**{decision['open_flags']} flags are not explained yet** (below). Until"
            " they are, there is no positive decision, whatever the result says.",
        ]
    return [
        *lines,
        "",
        f"Read at {read['at_utc']}, once, with the owner's yes: {read['approval']}. The"
        f" run then: {read['state_of_the_run']}. Tool commit `{read['tool_commit']}`,"
        f" run commit `{report['code_commit']}`. The saved mids were not opened.",
        "",
    ]


def short_markdown(report: Mapping[str, Any], digest: str) -> str:
    return "\n".join([*head_lines(report), f"Report json sha256: `{digest}`", ""])


def full_markdown(report: Mapping[str, Any], digest: str) -> str:
    """The result first, then stage 1's report in its own layout."""
    copies = report["read"]["copies_sha256"]
    return "\n".join(
        [
            *head_lines(report),
            f"{len(copies)} files were copied and read; the hash of each is in the"
            " json.",
            "",
            to_markdown(report, digest),
        ]
    )


# ---- the self-check, on synthetic output ------------------------------------------------


def synthetic_counts(folder: Path) -> dict[str, Any]:
    """The counts of one small SYNTHETIC day, for their form."""
    paths = write(folder, "day", OPENING, [(50, "buy", "101", "1")])
    found: dict[str, Any] = process(*sources(paths), lambda: None).counts
    return found


# (coin, year) -> events of detector B's main run a day, used orders a day, reliable
Made = Mapping[tuple[str, int], tuple[int, int, bool]]
GOOD = (50, 5_000, True)


def synthetic_output(
    folder: Path, form: Mapping[str, Any], which: str, made: Made
) -> None:
    """A finished run's folder, SYNTHETIC, with no mids in it."""
    files: dict[str, Any] = {c: {k: {} for k in KINDS} for c in FIRST_COINS}
    output = Output(folder)
    for item in items_of(which):
        coin, day = item
        events, orders, reliable = made.get((coin, day.year), GOOD)
        counts = json.loads(json.dumps(form))
        counts["integrity"] = {
            "seconds": 100,
            "seconds_good": 100,
            "trades": orders,
            "trades_good": orders,
        }
        counts["trade_check"] = dict.fromkeys(counts["trade_check"], orders) | {
            "far_100ms": 0,
            "far_1000ms": 0,
        }
        counts["update_gaps_us"] = {"40000": 100}
        for run, times in (
            ("main", 1),
            ("plus_100ms", 1 if reliable else 2),
            ("minus_100ms", 1),
        ):
            counts["events"]["B"][run] = {"ask": events * times, "bid": 0}
        data = as_bytes(counts)
        timing = {
            "processing_seconds": 1.0,
            "download_seconds": 1.0,
            "uncompressed_bytes": 10,
            "compressed_bytes": 2,
            "bytes": dict.fromkeys(KINDS, 1),
            "rows": dict.fromkeys(KINDS, 1),
            "process_peak_memory_bytes": 1,
            "mids_sha256": "0" * 64,
            "counts_sha256": hashlib.sha256(data).hexdigest(),
            "finished_utc": "2027-02-01T00:00:00+00:00",
            "raw_files": "downloaded",
            "accepted_by_hand": False,
            "run": dict.fromkeys(
                ("run_approval", "owner_choice", "vendor_permission", "download_again")
            )
            | {"run_approval": "SYNTHETIC"},
        }
        write_whole(output.path(item, "counts"), data)
        write_whole(output.path(item, "timing"), as_bytes(timing))
        for kind in KINDS:
            files[coin][kind][day.isoformat()] = [200, 1]
    write_whole(folder / "sizes.json", as_bytes({"files": files}))


def tree(folder: Path) -> dict[str, tuple[int, str]]:
    return {
        path.relative_to(folder).as_posix(): (
            path.stat().st_mtime_ns,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in folder.rglob("*")
        if path.is_file()
    }


BTC, ETH = FIRST_COINS
# What it is, what is made, the first read's result, and the final read's after "Thin".
CASES: tuple[tuple[str, Made, str, str | None], ...] = (
    ("all four coin-years are good", {}, OPEN, None),
    ("one label is not RELIABLE", {(ETH, 2025): (50, 5_000, False)}, CLOSED, None),
    ("too few orders", {(BTC, 2026): (50, 249, True)}, THIN, OPEN),
    ("too few events", {(BTC, 2026): (24, 5_000, True)}, THIN, OPEN),
    ("far too few events", {(BTC, 2026): (8, 5_000, True)}, THIN, INSUFFICIENT),
    (
        "closed beside thin",
        {(BTC, 2025): (0, 5_000, True), (ETH, 2026): (50, 5_000, False)},
        CLOSED,
        None,
    ),
)


def self_check(say: Callable[[str], None]) -> None:
    """On SYNTHETIC output in a folder of its own: every result, the source left as it
    was, the second start refused, and the final read."""
    commit = "0" * 40
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        form = synthetic_counts(folder)

        def attempt(number: int, which: str, made: Made, sha: str | None) -> Read:
            root = folder / str(number)
            synthetic_output(root / "stage1" / commit, form, which, made)
            return Read(
                which,
                root,
                root / f"out-{which}",
                root / "marks",
                commit,
                commit,
                "SYNTHETIC",
                sha,
                lambda: datetime(2027, 2, 2, tzinfo=UTC),
            )

        def check(what: str, read: Read, wanted: str) -> str:
            source = read.data / "stage1"
            before = tree(source)
            read_once(read)
            mark = json.loads((read.marks / f"{read.which}.json").read_text("utf-8"))
            if mark["result"] != wanted or tree(source) != before:
                raise ReadOnlyError(f"SELF_CHECK_FAILED: {what}: {mark['result']}")
            try:
                read_once(read)
            except ReadOnlyError as exc:
                if "READ_BEFORE" in str(exc):
                    say(f"SYNTHETIC, {what}: {wanted}; a second start is refused")
                    sha: str = mark["report_sha256"]
                    return sha
            raise ReadOnlyError(f"SELF_CHECK_FAILED: {what}: it was read twice")

        for number, (what, made, wanted, final) in enumerate(CASES):
            sha = check(what, attempt(number, FIRST, made, None), wanted)
            if final:  # the same days, with the other days of both years beside them
                check(f"{what}, final read", attempt(number, SECOND, made, sha), final)


# ---- the command ------------------------------------------------------------------------


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "l2-pilot-read",
        help="l2-free-pilot-v1 (#516): the ONE read of BTC and ETH, 2025 and 2026, from"
        " a finished l2-pilot-stage1 run. Needs the owner's yes to the read.",
    )
    command.add_argument("--checkout", type=Path, required=True)
    command.add_argument("--commit", required=True, help="its full 40-character commit")
    command.add_argument(
        "--run-commit", help="the commit of the run that is read (default: --commit)"
    )
    command.add_argument(
        "--read-approval",
        help="address of the #516 comment with the owner's yes to this read",
    )
    command.add_argument(
        "--second",
        metavar="SHA256",
        help="the second and final read, on 48 coin-days, after a first one that said"
        ' "Thin": the sha256 of that first report',
    )
    command.add_argument(
        "--data",
        type=Path,
        help=f"Full path (default: {STUDY_ID} inside {DATA_ENV}, or --env-file)",
    )
    command.add_argument("--env-file", type=Path, default=Path(".env"))
    command.add_argument(
        "--out", type=Path, default=Path(f"research-output/{STUDY_ID}")
    )
    command.add_argument(
        "--self-check",
        action="store_true",
        help="check the code, the texts and the tool on SYNTHETIC output; read nothing",
    )


def check_own_folder(out: Path, others: Sequence[Path]) -> None:
    """The copies and the report never go into the run's checkout or output."""
    for other in others:
        if out.resolve().is_relative_to(other.resolve()):
            raise ReadOnlyError(
                "WRONG_OUT: --out lies inside the run's checkout or data folder"
            )


def run_command(args: Any) -> int:
    """Exit 0: read, the report is printed and written; 2: refused."""

    def work() -> None:
        check_code(args.checkout, args.commit)
        check_texts(args.checkout)
        if args.self_check:
            self_check(print)
            print("self-check passed. Nothing real was opened")
            return
        approval = check_comment(args.read_approval, "--read-approval", "with the yes")
        run_commit = args.run_commit or args.commit
        if not re.fullmatch(r"[0-9a-f]{40}", run_commit):
            raise ReadOnlyError("--run-commit needs the full 40-character commit")
        data = data_dir(args.data, args.env_file)
        if args.data is None:
            data = data / STUDY_ID
        check_own_folder(args.out, (args.checkout, data))
        self_check(lambda _: None)  # before the read is used up
        read = Read(
            SECOND if args.second else FIRST,
            data,
            args.out,
            register(),
            args.commit,
            run_commit,
            approval,
            args.second,
        )
        print(read_once(read))

    return guarded_plain(work, (args.data, args.out, args.checkout, register()))
