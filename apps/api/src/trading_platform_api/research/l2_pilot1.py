"""``l2-free-pilot-v1``, stage 1: the counting run over every offered day (#516).

Fixed texts, each pinned by hash: the approved text (issuecomment-7993440803)
and clarifications 1 (issuecomment-8030445432), 2 (issuecomment-8031859485) and 3
(issuecomment-8036144905); changes 1 (issuecomment-8099721376) and 2
(issuecomment-8100367243) to its checks, with their approvals.

The run takes days on the owner's PC. BTCUSDT on 2026-10-01 is processed twice and
must give the same files; then ETHUSDT on that day; then only the timings and the
projection are printed, and over 10 days the run stops for the owner. After that BTC
and ETH go first, then the other coins. Until every coin-day is done, progress is all
that is printed: no count, on screen or in a log. The mids saved for stage 2 are
written once and never read.

Information only: no price move, ranking, verdict or ledger row.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import shutil
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

from trading_platform_api.research import l2_pilot0 as stage0
from trading_platform_api.research.l2_book import Source, StageStop
from trading_platform_api.research.l2_checks_synthetic import check_the_checks
from trading_platform_api.research.l2_day import FORMAT, SizeLog, process
from trading_platform_api.research.l2_pilot0 import (
    BOOK,
    COINS,
    DAYS,
    KINDS,
    STUDY_ID,
    SUBSET_MONTHS,
    TRADES,
    Listing,
    NoAnswer,
    NotOffered,
    Status,
    Vendor,
    fetch,
    peak_memory,
    read_sizes,
    sized,
)
from trading_platform_api.research.l2_report import (
    MAX_FAR,
    MIN_MATCH,
    MIN_USED,
    Share,
    build_report,
    to_markdown,
    trade_figures,
)
from trading_platform_api.research.l2_size_check import compare
from trading_platform_api.research.l2_trade_check import SHIFTS, Measure, TradeFile
from trading_platform_api.research.long_run import (
    StopRequested,
    check_code,
    is_running,
    low_priority,
    only_one,
    write_whole,
)
from trading_platform_api.research.orderflow0_rules import Step0Error
from trading_platform_api.research.orderflow0_sources import (
    DATA_ENV,
    FLOOR_BYTES,
    append_manifest,
    check_space,
    data_dir,
    write_json,
)
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded_plain,
    write_pair,
)

REPORT = f"{STUDY_ID}-stage1"
TEXTS = {
    stage0.PREREG_PATH: stage0.PREREG_SHA256,
    Path(
        "docs/research/data/l2-free-pilot-v1-clarification-1.md"
    ): "7efec7cb18339e65464453603c9dd143b52884a8d65f1c17d34de79b62676fcf",  # pragma: allowlist secret
    Path(
        "docs/research/data/l2-free-pilot-v1-clarification-2.md"
    ): "cd7a8dfea484966ea0fbc704f9b04899f5a4c2457cbf0d10cc25e9d6dc16ce0a",  # pragma: allowlist secret
    Path(
        "docs/research/data/l2-free-pilot-v1-clarification-3.md"
    ): "bf0abe0aea88dc6678004862dda5d670e808b496e464e5a857101babe33905d8",  # pragma: allowlist secret
    # Changes 1 and 2 and their approvals, and the text that change 1 takes its words
    # from. These are pinned as GitHub serves them.
    Path(
        "docs/research/data/l2-free-pilot-v1-trade-check.md"
    ): "a0f62bb86ca6a71be1ef9e180634588a5a0608de1886d4b808a9e72102c3208d",  # pragma: allowlist secret
    Path(
        "docs/research/data/l2-free-pilot-v1-change-1.md"
    ): "d483b565707362832a13ac304d5c51680d7fdd3454fde877ce1f50e09e18be85",  # pragma: allowlist secret
    Path(
        "docs/research/data/l2-free-pilot-v1-change-1-approval.md"
    ): "3700e9b592a2b9f0472450f6dcf39174615b22a43e76aa8cb6621178a8d4a5f6",  # pragma: allowlist secret
    Path(
        "docs/research/data/l2-free-pilot-v1-change-2.md"
    ): "f7da738926cf99e22690d0cf060dcc8b168cbaca4dfff622d0adb322cdbd75c8",  # pragma: allowlist secret
    Path(
        "docs/research/data/l2-free-pilot-v1-change-2-approval.md"
    ): "8cbde5b1ab796c4b0447ee720301c5291362839ceefbb6453ce3a21e10bc494a",  # pragma: allowlist secret
}
TIMED_DAY = date(2026, 10, 1)
FIRST_COINS = ("BTCUSDT", "ETHUSDT")
MAX_DAYS = stage0.MAX_WALL_DAYS
PLANS = ("all", "quarterly")
OUTAGE_WAIT, OUTAGE_TRIES = 600, 36  # six hours without the vendor, then stop
NOTE_EVERY = 10  # seconds between two notes of how far the present file is
PACE_FROM = 0.05  # of the first file; before that the pace says too little
PACE_LIMIT = 2 * MAX_DAYS
GOOD_DAY = Decimal("0.95")  # check 3
ANY_DAY = Decimal("0.50")  # checks 4 and 5
BEST_USED, BEST_USED_SHARE = 50_000, Decimal("0.10")  # check 3: used orders
# Change 2, section 2: the diagnostic's own figures must come out again.
KNOWN: Mapping[str, tuple[str, ...]] = {
    "BTCUSDT-2026-10-01": (
        "all rows 55.85%",
        "W 99.15%",
        "M 98.81%",
        "used orders 424,118",
    )
}
UNRESOLVED = "price alignment unresolved"
MAX_PEAK_MS, MAX_OTHER_SIDE = 20, Decimal("0.05")  # to go on after it

CoinDay = tuple[str, date]
Say = Callable[[str], None]


def check_texts(repo: Path, texts: Mapping[Path, str] = TEXTS) -> None:
    for path, wanted in texts.items():
        text = (repo / path).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(text).hexdigest() != wanted:
            raise ReadOnlyError(f"PROTOCOL_CHANGED: {path.name} is not the fixed text")


def check_comment(address: str | None, name: str, why: str) -> str:
    if not address or not stage0.TERMS_COMMENT.fullmatch(address):
        raise ReadOnlyError(f"NOT_APPROVED: {name} needs the #516 comment {why}")
    return address


# ---- the plan (clarification 1, B1 and B3) --------------------------------------------


@dataclass(frozen=True)
class CoinPlan:
    first_day: date | None
    days: tuple[date, ...]
    not_offered: tuple[tuple[date, Status], ...]


def coin_plan(files: Mapping[str, Mapping[str, Sequence[Any]]]) -> CoinPlan:
    """From the coin's first day, the earliest with both files. An earlier day with
    a client error (4xx, not 429) is not offered; every other day is in the plan."""

    def at(kind: str, day: date) -> Sequence[Any]:
        return files[kind][day.isoformat()]

    first = next((d for d in DAYS if all(sized(at(k, d)) for k in KINDS)), None)
    gone: list[tuple[date, Status]] = []
    for day in DAYS:
        if first is not None and day >= first:
            break
        for kind in KINDS:
            status = at(kind, day)[0]
            if isinstance(status, int) and 400 <= status < 500 and status != 429:
                gone.append((day, status))
                break
    out = {day for day, _ in gone}
    return CoinPlan(first, tuple(d for d in DAYS if d not in out), tuple(gone))


def timed_items() -> list[CoinDay]:
    return [(coin, TIMED_DAY) for coin in FIRST_COINS]


def order_of(listing: Listing, plan: str) -> list[CoinDay]:
    """The two timed coin-days, then BTC and ETH, then the other coins."""
    timed = timed_items()
    coins = [*FIRST_COINS, *(coin for coin in COINS if coin not in FIRST_COINS)]
    rest = [
        (coin, day)
        for coin in coins
        for day in coin_plan(listing[coin]).days
        if (plan == "all" or day.month in SUBSET_MONTHS) and (coin, day) not in timed
    ]
    return [*timed, *rest]


# ---- the projection (clarification 1, B2) ---------------------------------------------


def project(
    listing: Listing, plan: str, timings: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """The whole stage from its two timed coin-days, each figure the slower one."""

    def of(timing: Mapping[str, Any], name: str) -> Decimal:
        return Decimal(str(timing[name]))

    rate = max(of(t, "processing_seconds") / t["uncompressed_bytes"] for t in timings)
    ratio = max(
        Decimal(t["uncompressed_bytes"]) / t["compressed_bytes"] for t in timings
    )
    fetching = max(of(t, "download_seconds") / t["compressed_bytes"] for t in timings)
    filler = {kind: max(t["bytes"][kind] for t in timings) for kind in KINDS}
    rest = order_of(listing, plan)[len(FIRST_COINS) :]
    size = unsized = 0
    for coin, day in rest:
        for kind in KINDS:
            file = listing[coin][kind][day.isoformat()]
            unsized += not sized(file)
            size += file[1] if sized(file) else filler[kind]
    done = sum(of(t, "processing_seconds") + of(t, "download_seconds") for t in timings)
    total = (done + size * ratio * rate + size * fetching) / 86_400
    return {
        "plan": plan,
        "coin_days": len(rest) + len(timings),
        "remaining_compressed_bytes": size,
        "files_without_a_size": unsized,
        "processing_seconds_per_uncompressed_gb": f"{rate * 10**9:.1f}",
        "uncompressed_to_compressed": f"{ratio:.2f}",
        "download_days": f"{size * fetching / 86_400:.2f}",
        "processing_days": f"{size * ratio * rate / 86_400:.2f}",
        "total_days": f"{total:.2f}",
        "over_10_days": total > MAX_DAYS,
    }


def too_slow(run: Run, fetched: Mapping[str, Any], seconds: float, share: float) -> str:
    """During the first timed coin-day: why the whole plan cannot stay within the
    limit, or nothing. Uses times and file sizes only.

    Certain: the time already spent on this file is, by its size, over the limit for
    the plan, even if the rest of the file took no time at all. Or, from 5% of the
    file on, its pace means more than twice the limit."""

    def days(whole: float) -> Decimal:
        timing = {
            "processing_seconds": round(whole, 2),
            "uncompressed_bytes": fetched["compressed_bytes"],  # it cancels out
        }
        found = project(run.listing, run.plan, [{**fetched, **timing}])
        return Decimal(found["total_days"])

    if (least := days(seconds)) > MAX_DAYS:
        return f"at least {least} days"
    if share >= PACE_FROM and (pace := days(seconds / share)) > PACE_LIMIT:
        return f"about {pace:.0f} days at this pace"
    return ""


# ---- one coin-day ---------------------------------------------------------------------


@dataclass
class Run:
    root: Path  # the pilot's data folder
    commit: str
    vendor: Vendor
    say: Say
    accepted: frozenset[str] = frozenset()  # days a person looked at (checks 4, 5)
    aligned: frozenset[str] = frozenset()  # the owner goes on after a pause (check 3)
    alignment_choice: str | None = None  # where the owner said so
    listing: Listing = field(default_factory=dict)
    plan: str = "all"
    # The coin-day during which a plan over the limit already ends the run.
    watched: CoinDay | None = None
    noted: float | None = None

    @property
    def folder(self) -> Path:
        return self.root / "stage1" / self.commit

    @property
    def stop_file(self) -> Path:
        return self.root / "stage1.stop"

    def name(self, item: CoinDay) -> str:
        return f"{item[0]}-{item[1].isoformat()}"

    def path(self, item: CoinDay, part: str) -> Path:
        return self.folder / part / f"{self.name(item)}.json"

    def done(self, item: CoinDay) -> bool:
        """The timing file is written last, so it stands for the whole coin-day."""
        return self.path(item, "timing").is_file()

    def read(self, item: CoinDay, part: str) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(self.path(item, part).read_text("utf-8"))
        return found

    def check_stop(self) -> None:
        if self.stop_file.is_file():
            raise StopRequested

    @property
    def now_file(self) -> Path:
        return self.folder / "now.json"

    def note(self, found: Mapping[str, Any]) -> None:
        """For --progress. A note that cannot be written costs nothing else."""
        with contextlib.suppress(OSError):
            self.now_file.parent.mkdir(parents=True, exist_ok=True)
            self.now_file.write_text(json.dumps(found), "utf-8")

    def pause(self, seconds: float) -> None:
        """Wait in short steps, so that a stop is noticed."""
        while seconds > 0:
            self.check_stop()
            step = min(seconds, 10.0)
            self.vendor.sleep(step)
            seconds -= step


class OverTheLimit(Exception):
    """The first timed coin-day already shows that the plan takes too long."""


def watch(
    run: Run,
    item: CoinDay,
    source: Source,
    fetched: Mapping[str, Any],
    number: int,
    passes: int,
) -> Callable[[], None]:
    """What is looked at every few seconds of a pass: the stop request, the note for
    --progress, and the limit. Timings only, never a count."""
    started = run.vendor.clock()
    run.noted = None

    def look() -> None:
        run.check_stop()
        now = run.vendor.clock()
        if run.noted is not None and now - run.noted < NOTE_EVERY:
            return
        run.noted = now
        seconds, share = now - started, source.share_read
        run.note(
            {
                "coin_day": run.name(item),
                "pass": number,
                "passes": passes,
                "share_read": round(share, 4),
                "seconds": round(seconds),
            }
        )
        if item == run.watched and number == 1:
            why = too_slow(run, fetched, seconds, share)
            if why:
                raise OverTheLimit(
                    f"{run.name(item)}: {share:.1%} of the book file read in"
                    f" {clock_text(seconds)}. The whole plan would take {why};"
                    f" the limit is {MAX_DAYS}"
                )

    return look


class AlignmentPause(Exception):
    """A timed coin-day fails only the exact match: the owner looks (change 2)."""


def check_quality(run: Run, item: CoinDay, counts: Mapping[str, Any]) -> bool:
    """Checks 3, 4 and 5: they stop the run before anything is written. True when a
    timed coin-day fails check 3 by its exact match alone."""
    found, name = counts["integrity"], run.name(item)
    seconds = Share(found["seconds_good"], found["seconds"])
    trades = trade_figures([counts])
    if name in KNOWN:
        seen = (
            f"all rows {trades.all_rows}",
            f"W {trades.window}",
            f"M {trades.match}",
            f"used orders {trades.used.part:,}",
        )
        if seen != KNOWN[name]:
            raise StageStop(
                "3 the diagnostic's figures must come out again",
                name,
                f"{', '.join(seen)}; wanted {', '.join(KNOWN[name])}",
            )
    alone = False
    if item[1] == TIMED_DAY and item[0] in FIRST_COINS:
        failed = [
            shown
            for shown, met in (
                (f"good seconds {seconds}, under 95%", seconds.at_least(GOOD_DAY)),
                (f"W {trades.window}, under 95%", trades.window.at_least(GOOD_DAY)),
                (
                    f"F at 100 ms {trades.far_100ms}, above 5%",
                    trades.far_100ms.at_most(MAX_FAR),
                ),
                (
                    f"used orders {trades.used.part:,} ({trades.used} of all orders),"
                    " under 50,000 or under 10%",
                    trades.used.part >= BEST_USED
                    and trades.used.at_least(BEST_USED_SHARE),
                ),
            )
            if not met
        ]
        alone = not failed and not trades.match.at_least(MIN_MATCH)
        if failed:
            if not trades.match.at_least(MIN_MATCH):
                failed.append(f"M {trades.match}, under 90%")
            raise StageStop("3 the best days must be good", name, "; ".join(failed))
    if name not in run.accepted:
        if not seconds.at_least(ANY_DAY):
            raise StageStop("4 integrity", name, f"good seconds {seconds}")
        if trades.used.part >= MIN_USED and not trades.window.at_least(ANY_DAY):
            raise StageStop("5 integrity", name, f"W {trades.window}")
    return alone


# ---- a timed coin-day that fails only the exact match (change 2, section 2) -------------


def measure_alignment(
    run: Run,
    item: CoinDay,
    files: Mapping[str, Path],
    fetched: Mapping[str, Any],
    counts: Mapping[str, Any],
) -> dict[str, Any]:
    """What the owner looks at, measured while the raw files are still there. Shares
    about trades and best prices, and facts about the files: no event, no price."""
    coin, day = item
    found = Measure(
        Source(files[BOOK], BOOK, coin, day),
        TradeFile(files[TRADES], TRADES, coin, day),
    ).run(run.check_stop)
    return {
        "coin_day": run.name(item),
        "files": [
            {"file": files[k].name, "bytes": fetched["bytes"][k], "sha256": sha}
            for k, sha in fetched["sha256"].items()
        ],
        "figures": trade_figures([counts]).as_dict(),
        "match_at_ms": {
            str(shift): [tally.matched, tally.orders]
            for shift, tally in zip(SHIFTS, found.used, strict=True)
        },
        "other_side": [found.other_used, found.used[SHIFTS.index(0)].orders],
        "snapshots_after_the_first": counts["snapshots"]["count"] - 1,
        "seconds_not_known": counts["seconds_not_known"],
        "rows_going_back": counts["rows_going_back"],
        "size_check": "pass",
    }


def peak_of(record: Mapping[str, Any]) -> int | None:
    """The shift with the highest match; a tie goes to the one nearest zero."""
    match = {
        int(shift): Fraction(*share)
        for shift, share in record["match_at_ms"].items()
        if share[1]
    }
    return min(match, key=lambda s: (-match[s], abs(s))) if match else None


def refusals(record: Mapping[str, Any]) -> list[str]:
    """Why the owner may not let this coin-day go on."""
    peak, other = peak_of(record), Share(*record["other_side"])
    reasons = []
    if peak is None or abs(peak) > MAX_PEAK_MS:
        reasons.append(f"the match is highest at {peak} ms, beyond 20 ms")
    if not other.whole or other.part >= MAX_OTHER_SIDE * other.whole:
        reasons.append(f"the other side's share is {other}, not under 5%")
    return reasons


def alignment_text(record: Mapping[str, Any]) -> str:
    f, back = record["figures"], record["rows_going_back"]
    why = refusals(record)
    known = ", ".join(
        f"{reason.replace('_', ' ')} {n:,}"
        for reason, n in record["seconds_not_known"].items()
    )
    lines = [
        f"PAUSED on {record['coin_day']}: {UNRESOLVED}",
        f"W {f['W']}; M {f['M']}, under 90%; M against the quote before"
        f" {f['M_against_the_quote_before']}; F at 100 ms {f['F_100ms']};"
        f" used orders {f['used_orders']:,} ({f['used_orders_of_all']} of all orders)",
        f"used orders at the other side's best price: {Share(*record['other_side'])}",
        "match of used orders by shift:",
        *(
            f"  {int(shift):+6d} ms  {Share(*share)}"
            for shift, share in record["match_at_ms"].items()
        ),
        f"highest at {peak_of(record)} ms",
        f"size check: {record['size_check']}; snapshots after the first:"
        f" {record['snapshots_after_the_first']:,}; seconds not known: {known};"
        f" rows out of time order: book {back[BOOK]:,}, trades {back[TRADES]:,}",
        *(
            f"{e['file']}: {e['bytes']:,} bytes, sha256 {e['sha256']}"
            for e in record["files"]
        ),
        "going on is refused: " + "; ".join(why)
        if why
        else "the owner may let it go on: --continue-alignment and --alignment-choice",
    ]
    return "\n".join(lines)


def may_go_on(run: Run, item: CoinDay, sha256: Mapping[str, str]) -> bool:
    """Named by the owner, paused before on this commit, the same files, and both
    conditions met."""
    path = run.path(item, "alignment")
    if run.name(item) not in run.aligned or not path.is_file():
        return False
    record = run.read(item, "alignment")
    same = [e["sha256"] for e in record["files"]] == list(sha256.values())
    return same and not refusals(record)


def check_alignment(run: Run, order: Sequence[CoinDay]) -> None:
    """Before anything is downloaded: is there a pause, and may it be left?"""
    for item in order[: len(FIRST_COINS)]:
        if not run.path(item, "alignment").is_file() or run.done(item):
            continue
        record = run.read(item, "alignment")
        if run.name(item) not in run.aligned:
            raise AlignmentPause(alignment_text(record))
        if why := refusals(record):
            raise ReadOnlyError(f"FULL_STOP on {run.name(item)}: {'; '.join(why)}")
    paused = {
        run.name(item)
        for item in order[: len(FIRST_COINS)]
        if run.path(item, "alignment").is_file()
    }
    if run.aligned - paused:
        raise ReadOnlyError(
            "NOTHING_TO_CONTINUE: --continue-alignment is for a coin-day that this"
            f" commit paused on with the words: {UNRESOLVED}"
        )


def compute(
    run: Run,
    item: CoinDay,
    files: Mapping[str, Path],
    fetched: Mapping[str, Any],
    passes: int = 1,
) -> tuple[bytes, bytes, dict[str, Any]]:
    """The two result files' bytes, and the first pass's own timing."""
    coin, day = item
    first: tuple[bytes, bytes, dict[str, Any]] | None = None
    for number in range(1, passes + 1):
        book = Source(files[BOOK], BOOK, coin, day)
        look = watch(run, item, book, fetched, number, passes)
        started = run.vendor.clock()
        # The sizes of a timed coin-day are read a second time, on its first pass.
        log = SizeLog() if number == 1 and item in timed_items() else None
        found = process(book, Source(files[TRADES], TRADES, coin, day), look, log)
        seconds = round(run.vendor.clock() - started, 2)
        if log is not None:
            run.say(f"{run.name(item)}: reading the sizes a second time")
            answer = compare(files[BOOK], files[TRADES], log.stretches)
            if answer != "pass":
                raise StageStop("10 sizes, read a second time", run.name(item), answer)
            run.say(f"{run.name(item)}: size check: pass")
            run.check_stop()
        unresolved = check_quality(run, item, found.counts)
        if unresolved and not may_go_on(run, item, fetched["sha256"]):
            run.say(f"{run.name(item)}: {UNRESOLVED}; measuring the match by shift")
            record = measure_alignment(run, item, files, fetched, found.counts)
            write_whole(
                run.path(item, "alignment"),
                (json.dumps(record, indent=1) + "\n").encode(),
            )
            raise AlignmentPause(alignment_text(record))
        counts = (json.dumps(found.counts, sort_keys=True, indent=1) + "\n").encode()
        mids = found.mids_file
        if first is None:
            first = counts, mids, {"processing_seconds": seconds} | found.facts
            if unresolved:
                first[2]["alignment_choice"] = run.alignment_choice
        elif first[:2] != (counts, mids):
            raise StageStop(
                "2 the same answer twice", run.name(item), "the two passes differ"
            )
        else:
            first[2]["second_pass_seconds"] = seconds
    assert first is not None
    return first


def coin_day(run: Run, item: CoinDay, passes: int = 1) -> None:
    """Download both files, process, write, delete. Nothing is kept of a coin-day
    that did not finish."""
    coin, day = item
    tmp = run.root / "tmp" / "stage1"
    shutil.rmtree(tmp, ignore_errors=True)  # an unfinished coin-day's raw files
    tmp.mkdir(parents=True)
    needed = sum(run.listing[coin][k][day.isoformat()][1] or 0 for k in KINDS)
    try:
        check_space(run.root, FLOOR_BYTES + needed)
        entries: dict[str, dict[str, Any]] = {}
        try:
            for kind in KINDS:
                entries[kind] = fetch(run.vendor, tmp, kind, coin, day)
        except NotOffered as exc:
            write_whole(
                run.path(item, "timing"),
                (json.dumps({"missing": exc.status}) + "\n").encode(),
            )
            return
        except NoAnswer:
            raise
        except ReadOnlyError as exc:
            raise StageStop("1 files", run.name(item), str(exc)) from None
        run.check_stop()
        files = {kind: tmp / entry["file"] for kind, entry in entries.items()}
        fetched = {
            "download_seconds": round(
                sum(e["download_seconds"] for e in entries.values()), 2
            ),
            "bytes": {kind: entry["bytes"] for kind, entry in entries.items()},
            "compressed_bytes": sum(e["bytes"] for e in entries.values()),
            "sha256": {kind: entry["sha256"] for kind, entry in entries.items()},
        }
        counts, mids, timing = compute(run, item, files, fetched, passes)
        write_whole(run.path(item, "mids"), mids)
        write_whole(run.path(item, "counts"), counts)
        for kind, entry in entries.items():
            append_manifest(
                run.root,
                coin,
                {"stage": 1, "day": day.isoformat(), "kind": kind}
                | {k: entry[k] for k in ("file", "bytes", "sha256")}
                | {"rows": timing["rows"][kind], "code_commit": run.commit},
            )
        timing |= fetched
        timing |= {
            "process_peak_memory_bytes": peak_memory(),
            "mids_sha256": hashlib.sha256(mids).hexdigest(),
            "counts_sha256": hashlib.sha256(counts).hexdigest(),
        }
        write_whole(
            run.path(item, "timing"),
            (json.dumps(timing, sort_keys=True, indent=1) + "\n").encode(),
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        with contextlib.suppress(OSError):
            run.now_file.unlink(missing_ok=True)
    if tmp.exists():
        raise ReadOnlyError("TEMP_NOT_DELETED: a raw file is still in the tmp folder")


def patient(run: Run, work: Callable[[], None]) -> None:
    """Hours without the network do not end a run of days."""
    for attempt in range(OUTAGE_TRIES + 1):
        try:
            return work()
        except NoAnswer as exc:
            if attempt == OUTAGE_TRIES:
                raise
            run.say(f"no answer from the vendor ({exc.status}); trying again in 10 min")
            run.pause(OUTAGE_WAIT)


# ---- the run --------------------------------------------------------------------------


def clock_text(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600:02d}:{whole % 3600 // 60:02d}:{whole % 60:02d}"


@dataclass(frozen=True)
class Choice:
    plan: str
    run_approval: str
    owner_choice: str | None  # needed for a plan over 10 days, and for the subset


def load_listing(run: Run) -> Listing:
    path = run.folder / "sizes.json"
    if not path.is_file():
        run.say("reading the size of every file (headers only)")
        write_json(path, {"files": read_sizes(run.vendor, run.say)})
    found: Listing = json.loads(path.read_text("utf-8"))["files"]
    return found


def run_stage1(
    run: Run, choice: Choice, recheck: Callable[[], None] = lambda: None
) -> dict[str, Any] | None:
    """The report, or None when the projection sends it back to the owner."""
    run.listing = load_listing(run)
    order = order_of(run.listing, choice.plan)
    run.plan = choice.plan
    check_alignment(run, order)
    run.watched = None if choice.owner_choice else order[0]
    for item in order[: len(FIRST_COINS)]:
        if not run.done(item):
            recheck()
            passes = 2 if item[0] == FIRST_COINS[0] else 1
            run.say(f"{run.name(item)}: timing this coin-day")
            try:
                patient(run, lambda item=item, n=passes: coin_day(run, item, n))  # type: ignore[misc]
            except OverTheLimit as exc:
                run.say(str(exc))
                return None
    timings = [run.read(item, "timing") for item in order[: len(FIRST_COINS)]]
    if any("missing" in timing for timing in timings):
        raise ReadOnlyError("NOT_OFFERED: a timed coin-day is not offered")
    projection = project(run.listing, choice.plan, timings)
    for item, timing in zip(order, timings, strict=False):
        run.say(
            f"{run.name(item)}: download {timing['download_seconds']} s, processing "
            f"{timing['processing_seconds']} s, "
            f"{timing['uncompressed_bytes'] / 1e9:.1f} GB uncompressed, peak memory "
            f"{(timing['process_peak_memory_bytes'] or 0) / 1e6:.0f} MB"
        )
    run.say(
        f"projection for {projection['coin_days']} coin-days: "
        f"{projection['total_days']} days (download {projection['download_days']}, "
        f"processing {projection['processing_days']}); the limit is {MAX_DAYS}"
    )
    if projection["over_10_days"] and not choice.owner_choice:
        return None
    left = [item for item in order if not run.done(item)]
    if left:
        run.say(f"{len(order) - len(left)} coin-days done, {len(left)} left")
    started, finished = run.vendor.clock(), 0
    remaining = sum(size_of(run, item) for item in left)
    total = remaining
    for item in left:
        run.check_stop()
        recheck()
        before = run.vendor.clock()
        patient(run, lambda item=item: coin_day(run, item))  # type: ignore[misc]
        finished += 1
        remaining -= size_of(run, item)
        spent = run.vendor.clock() - started
        share_done = total - remaining
        days = spent * remaining / share_done / 86_400 if share_done else 0.0
        run.say(
            f"{run.name(item)}: done in {clock_text(run.vendor.clock() - before)}; "
            f"{len(left) - finished} left, about {days:.1f} days"
        )
    return build_report(
        [
            (coin, day, run.read((coin, day), "timing"), load_counts(run, (coin, day)))
            for coin, day in order
        ],
        {coin: coin_plan(run.listing[coin]) for coin in COINS},
        projection,
        {
            "report": REPORT,
            "study": STUDY_ID,
            "stage": 1,
            "format": FORMAT,
            "texts_sha256": {path.name: sha for path, sha in TEXTS.items()},
            "terms_comment": f"{stage0.ISSUE}#issuecomment-8028948521",
            "run_approval": choice.run_approval,
            "plan": choice.plan,
            "owner_choice": choice.owner_choice,
            "accepted_days": sorted(run.accepted),
            "alignment_accepted": [
                {"coin_day": run.name(item), "choice": timing["alignment_choice"]}
                for item, timing in zip(order, timings, strict=False)
                if "alignment_choice" in timing
            ],
            "code_commit": run.commit,
        },
    )


def size_of(run: Run, item: CoinDay) -> int:
    files = [run.listing[item[0]][kind][item[1].isoformat()] for kind in KINDS]
    return sum(file[1] or 0 for file in files)


def load_counts(run: Run, item: CoinDay) -> dict[str, Any] | None:
    path = run.path(item, "counts")
    if not path.is_file():
        return None
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != run.read(item, "timing")["counts_sha256"]:
        raise ReadOnlyError(f"RESULT_CHANGED: {run.name(item)} is not what was written")
    found: dict[str, Any] = json.loads(data)
    return found


# ---- the command ----------------------------------------------------------------------


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "l2-pilot-stage1",
        help="l2-free-pilot-v1 stage 1 (#516): the counting run over every offered"
        " day. Takes days; needs its own checkout and the owner's yes to the run.",
    )
    command.add_argument("--checkout", type=Path, help="the run's own checkout")
    command.add_argument("--commit", default="", help="its full 40-character commit")
    command.add_argument(
        "--run-approval", help="address of the #516 comment with the owner's yes"
    )
    command.add_argument("--plan", choices=PLANS, default="all")
    command.add_argument(
        "--owner-choice",
        help="address of the #516 comment with the owner's choice after the 10-day stop",
    )
    command.add_argument(
        "--accept-day",
        action="append",
        default=[],
        help="COIN-YYYY-MM-DD: a day whose data a person looked at after check 4 or 5",
    )
    command.add_argument(
        "--continue-alignment",
        action="append",
        default=[],
        help="COIN-YYYY-MM-DD: go on with a timed day that this commit paused on with"
        f" '{UNRESOLVED}'. Refused if the match is highest beyond 20 ms or the other"
        " side's share is 5%% or more",
    )
    command.add_argument(
        "--alignment-choice",
        help="address of the #516 comment with the owner's choice to go on",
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
        help="check code, texts, lock and priority, and end. Contacts nobody, reads"
        " no data and needs no approval",
    )
    command.add_argument(
        "--progress",
        action="store_true",
        help="show how many coin-days of --commit are done and how far the present"
        " file is. No counts",
    )
    command.add_argument(
        "--stop",
        action="store_true",
        help="ask a run to stop now; its unfinished coin-day is done again later",
    )


def self_check(commit: str) -> None:
    """After the code and text checks: the parts that depend on the system. The lock
    is tried on a file of its own, so a run is neither needed nor disturbed."""
    print(f"code: this checkout, clean, at {commit}")
    print(f"texts: {len(TEXTS)} fixed texts, each as pinned")
    with tempfile.TemporaryDirectory() as folder:
        lock = Path(folder) / "self-check.lock"
        with only_one(lock):
            if not is_running(lock):
                raise ReadOnlyError("LOCK_FAILED: a second holder was let in")
        if is_running(lock):
            raise ReadOnlyError("LOCK_FAILED: it was not released")
        for what in check_the_checks(Path(folder)):
            print(f"SYNTHETIC, {what}")
    print("lock: taken, refused to a second holder, released")
    print(f"priority: {low_priority()}")
    peak = peak_memory()
    print(f"memory reading: {'unavailable' if peak is None else f'{peak // 10**6} MB'}")
    print("self-check passed. Nothing was downloaded, read or started")


def now_text(path: Path) -> str:
    """The coin-day in work, as the run last noted it, at most seconds ago."""
    try:
        now = json.loads(path.read_text("utf-8"))
        when = time.strftime("%H:%M:%S", time.localtime(path.stat().st_mtime))
        return (
            f"now: {now['coin_day']}, pass {now['pass']} of {now['passes']}:"
            f" {now['share_read']:.1%} of the book file read in"
            f" {clock_text(now['seconds'])} (noted at {when})"
        )
    except (OSError, ValueError, KeyError):  # none, or being written
        return "now: between two files, or downloading"


def show_progress(root: Path, commit: str, plan: str) -> None:
    """How far a run is, from file names and dates alone."""
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ReadOnlyError("--progress needs --commit, the run's full commit")
    running = is_running(root / "stage1.lock")
    state = "running" if running else "not running"
    listing = root / "stage1" / commit / "sizes.json"
    if not listing.is_file():
        print(f"{state}; no coin-day done yet")
        return
    files = json.loads(listing.read_text("utf-8"))["files"]
    names = {f"{coin}-{day.isoformat()}" for coin, day in order_of(files, plan)}
    done = [
        path
        for path in (root / "stage1" / commit / "timing").glob("*.json")
        if path.stem in names
    ]
    print(f"{state}; {len(done)} of {len(names)} coin-days done")
    if done:
        latest = max(done, key=lambda path: path.stat().st_mtime)
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(latest.stat().st_mtime))
        print(f"last finished: {latest.stem} at {when}")
    if running:
        print(now_text(root / "stage1" / commit / "now.json"))


def run_command(args: Any, vendor: Vendor | None = None) -> int:
    """Exit 0: complete, the report is written; 1: over 10 days, back to the owner;
    2: refused, or an automatic stop; 3: stopped on request; 4: paused, only the exact
    match of a timed coin-day is low."""
    outcome = 0

    def say(text: str) -> None:
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}", flush=True)

    def folder() -> Path:
        root = data_dir(args.data, args.env_file)
        if args.data is None:
            root = root / STUDY_ID
            root.mkdir(exist_ok=True)
        return root

    if args.stop:  # from any checkout: it leaves a request and nothing else
        try:
            write_whole(folder() / "stage1.stop", b"stop\n")
        except (OSError, Step0Error) as exc:
            print(f"refused (fail closed): {type(exc).__name__}")
            return 2
        print("stop requested: the run ends within a few minutes")
        return 0

    if args.progress:
        return guarded_plain(
            lambda: show_progress(folder(), args.commit, args.plan), (args.data,)
        )

    def work() -> None:
        nonlocal outcome
        if args.checkout is None:
            raise ReadOnlyError("WRONG_CODE: give the run's own checkout: --checkout")

        def recheck() -> None:
            check_code(args.checkout, args.commit)

        recheck()
        check_texts(args.checkout)
        if args.self_check:
            self_check(args.commit)
            return
        root = folder()
        approval = check_comment(args.run_approval, "--run-approval", "with the yes")
        if args.owner_choice or args.plan != "all":
            check_comment(args.owner_choice, "--owner-choice", "with the choice")
        for day in (*args.accept_day, *args.continue_alignment):
            if not re.fullmatch(r"[A-Z]+-\d{4}-\d{2}-\d{2}", day):
                raise ReadOnlyError(
                    "--accept-day and --continue-alignment need COIN-YYYY-MM-DD"
                )
        if args.continue_alignment:
            check_comment(
                args.alignment_choice, "--alignment-choice", "with the choice"
            )
        run = Run(
            root,
            args.commit,
            vendor or Vendor(),
            say,
            frozenset(args.accept_day),
            frozenset(args.continue_alignment),
            args.alignment_choice,
        )
        with only_one(root / "stage1.lock"):
            run.stop_file.unlink(missing_ok=True)
            say(f"code {args.commit}; priority {low_priority()}")
            choice = Choice(args.plan, approval, args.owner_choice)
            try:
                report = run_stage1(run, choice, recheck)
            except (StopRequested, KeyboardInterrupt):
                run.stop_file.unlink(missing_ok=True)
                say("stopped on request. The same command goes on from here")
                outcome = 3
                return
            except AlignmentPause as exc:
                print(exc)
                say("paused: back to the owner. Both raw files are deleted")
                outcome = 4
                return
        if report is None:
            say("STOP: over 10 days. Back to the owner; no count is shown")
            outcome = 1
            return
        _, text = write_pair(args.out, REPORT, report, to_markdown)
        print(text)
        print(f"wrote {REPORT}.json and {REPORT}.md in the output folder")

    code = guarded_plain(work, (args.data, args.out, args.checkout))
    return outcome if code == 0 else code
