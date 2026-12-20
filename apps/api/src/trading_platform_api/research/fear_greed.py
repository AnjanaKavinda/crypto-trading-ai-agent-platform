"""``practice-signal-feargreed-v1``: do practice signals do better or worse when
the Crypto Fear & Greed Index is at an extreme?

Research only; there is no order path. Implements
``docs/research/practice-signal-feargreed-v1.md`` (the owner-approved
pre-registration and, below it, how the build reads its open points).

**Nothing is simulated here.** The signal list and each signal's R after costs
are v1's, read from the files ``practice-signal-targets-v1`` writes
(``signals/<coin>.json`` for the counts, ``signal-targets-v1-outcomes-*.json``
for the results). This module only labels each signal with the index value
that was known when its setup candle closed, and compares.

Stages, each a separate command, in this order:

- ``poll``       publication time: when each day's value first appears (7 midnights)
- ``history``    the vendor's full history; days with no value
- ``revisions``  the history against independent dated copies
- ``counts``     go/no-go per rule, counts only
- ``development`` the gate (2022-2024), from the targets study's development file
- ``sealed``     the verdict, from the targets study's sealed v1 outcome file
- ``own-record`` the 180-day rule (section 8), whenever our own record is long enough

The first four read no signal outcome. ``development`` and ``sealed`` refuse to
start unless the three checks and the counts are on disk and unchanged.

The index history and the dated copies stay on the operator's disk; reports
hold dates, counts and averages only (section 11).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import signal_targets as st
from trading_platform_api.research import signal_targets_run as targets
from trading_platform_api.research import statistics_v2

STUDY_ID = "practice-signal-feargreed-v1"
LABEL = "RESEARCH - practice signals, not validated; no order path"
PROTOCOL_PATH = Path("docs/research/practice-signal-feargreed-v1.md")
PROTOCOL_SHA256 = "e7e003dabcad8b862f2a1bacbb7222232339ea0d34673d321184846dc91bf269"  # pragma: allowlist secret
PREREG = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7889329810"
)
OWNER_ANSWER = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7889400245"
)
APPROVED_AT = "2026-12-20T15:30:26Z"  # the owner answer, before any sealed read
SOURCE = "alternative.me Crypto Fear & Greed Index"
API = "https://api.alternative.me/fng/"
CDX = (
    "https://web.archive.org/cdx/search/cdx?url=api.alternative.me/fng*"
    "&from=2022&to=2026&output=json&filter=statuscode:200&collapse=timestamp:8"
)
CAPTURE = "https://web.archive.org/web/{stamp}id_/{url}"
PREFIX = "fear-greed"

# ---- every number the approved text marks with a dagger ------------------------------
FEAR_AT_MOST = 25
GREED_AT_LEAST = 75
CUTOVER = timedelta(hours=1)  # a close at 01:00 UTC or later uses the day's value
MIDNIGHTS = 7
COPIES = 2
COMPARED_DAYS = 200
REVISED_SHARE = Decimal("0.01")
MIN_SKIPPED = 50
MIN_SPELLS = 6
SPELL_GAP = 3  # days
SEED = 20261220
TRIALS = 67  # 5 % / 67
MISSING_SHARE = Decimal("0.05")
OWN_DAYS = 180
OWN_MATCH = Decimal("0.99")
BANDS = ((0, 25), (26, 45), (46, 54), (55, 74), (75, 100))
DEARER = Decimal("1.5")

RULES = {
    "F1": "Do not join the crowd: skip longs in extreme greed and shorts in extreme fear",
    "F2": "Do not fight the crowd: skip longs in extreme fear and shorts in extreme greed",
}
SKIPS = {
    "F1": {("LONG", "greed"), ("SHORT", "fear")},
    "F2": {("LONG", "fear"), ("SHORT", "greed")},
}
COINS = tuple(coin for coin in st.COINS if coin != st.XAU)  # the nine crypto coins
YEARS = range(2022, 2027)
FIRST_DAY, LAST_DAY = st.DEVELOPMENT[0], st.SEALED[1]
MINUTE = timedelta(minutes=1)

# The publication check polls once a minute from 23:45 to 01:05 UTC.
POLL_FROM, POLL_UNTIL = timedelta(minutes=-15), timedelta(minutes=65)
POLL_SECONDS = 60
LAST_LOOK = CUTOVER - 2 * MINUTE  # a "late" needs a look this close to 01:00
KNOWN_METHOD_NOTE = (
    "The vendor's page marks its survey part as paused and gives no date "
    "(noted when the pre-registration was written)."
)

Get = Callable[[str], bytes | None]
Say = Callable[[str], None]
Clock = Callable[[], datetime]


class FearGreedError(RuntimeError):
    """The step cannot be done honestly: fail closed, nothing is written."""


def quiet(_: str) -> None:
    return None


def now_utc() -> datetime:
    return datetime.now(UTC)


def check_protocol(repo: Path) -> None:
    try:
        text = (repo / PROTOCOL_PATH).read_bytes().replace(b"\r\n", b"\n")
    except OSError as exc:
        raise FearGreedError(f"the protocol file cannot be read: {exc}") from exc
    if hashlib.sha256(text).hexdigest() != PROTOCOL_SHA256:
        raise FearGreedError("PROTOCOL_CHANGED: not the approved text")


# ---- the index -----------------------------------------------------------------------


def parse_index(body: bytes) -> tuple[dict[date, int], dict[str, Any]]:
    """The API's answer as day -> value. A day is the UTC date of the value's
    timestamp. A day that appears with two different values has no value."""
    try:
        answer = json.loads(body)
        if (answer.get("metadata") or {}).get("error"):
            raise ValueError("the vendor reports an error")
        seen: dict[date, set[int]] = {}
        off_midnight = 0
        for item in answer["data"]:
            stamp, value = int(item["timestamp"]), int(item["value"])
            if not 0 <= value <= 100:
                raise ValueError("a value is outside 0 to 100")
            off_midnight += bool(stamp % 86400)
            day = datetime.fromtimestamp(stamp, UTC).date()
            seen.setdefault(day, set()).add(value)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise FearGreedError(f"not the index's JSON: {exc}") from None
    values = {day: next(iter(found)) for day, found in seen.items() if len(found) == 1}
    notes = {
        "days": len(values),
        "stamps_not_at_midnight_utc": off_midnight,
        "days_with_two_values": sorted(str(d) for d, f in seen.items() if len(f) > 1),
    }
    return values, notes


def parse_copy(path: Path) -> tuple[date, dict[date, int]]:
    """A dated copy: ``<YYYY-MM-DD>-<anything>.json`` in the API's format, or
    ``.csv`` with ``date,value`` rows. The date is the day the copy was made;
    a value stamped after it is not used."""
    try:
        made = date.fromisoformat(path.name[:10])
        if path.suffix.lower() == ".csv":
            values = {}
            for row in csv.reader(io.StringIO(path.read_text("utf-8"))):
                if len(row) >= 2 and row[0][:1].isdigit():
                    values[date.fromisoformat(row[0].strip()[:10])] = int(row[1])
        else:
            values, _ = parse_index(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise FearGreedError(f"{path.name}: not a dated copy ({exc})") from None
    return made, {day: value for day, value in values.items() if day <= made}


def kind_of(value: int | None) -> str | None:
    """Extremes by number, not by the vendor's label."""
    if value is None:
        return None
    if value <= FEAR_AT_MOST:
        return "fear"
    return "greed" if value >= GREED_AT_LEAST else None


def band_of(value: int) -> str:
    return next(f"{low}-{high}" for low, high in BANDS if low <= value <= high)


def known_day(closed_at: datetime, on_time: bool) -> date:
    """Section 1: the day whose value a signal uses. ``on_time`` is the
    publication check's result; if it failed, always the day before."""
    closed_at = closed_at.astimezone(UTC)
    midnight = closed_at.replace(hour=0, minute=0, second=0, microsecond=0)
    if on_time and closed_at - midnight >= CUTOVER:
        return midnight.date()
    return midnight.date() - timedelta(days=1)


def spells(values: Mapping[date, int]) -> dict[date, tuple[str, date]]:
    """Each extreme day -> (kind, first day of its spell). A spell is a run of
    extreme days of one kind; two such days with at most 3 other days between
    them belong to the same spell."""
    found: dict[date, tuple[str, date]] = {}
    last: dict[str, tuple[date, date]] = {}  # kind -> (latest day, spell start)
    for day in sorted(values):
        kind = kind_of(values[day])
        if kind is None:
            continue
        start = day
        if kind in last and (day - last[kind][0]).days - 1 <= SPELL_GAP:
            start = last[kind][1]
        last[kind] = (day, start)
        found[day] = (kind, start)
    return found


def skips(rule: str, side: str, kind: str | None) -> bool:
    return (side, kind) in SKIPS[rule]


# ---- files and reports ---------------------------------------------------------------


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path, what: str) -> dict[str, Any]:
    try:
        found = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise FearGreedError(f"{what} is not on disk or not readable: {exc}") from None
    if not isinstance(found, dict):
        raise FearGreedError(f"{what} is not a JSON object")
    return found


def header(stage: str, commit: str) -> dict[str, Any]:
    return {
        "study": STUDY_ID,
        "label": LABEL,
        "stage": stage,
        "code_commit": commit,
        "protocol_sha256": PROTOCOL_SHA256,
        "pre_registration": PREREG,
        "owner_answer": OWNER_ANSWER,
        "source": f"{SOURCE} ({API})",
    }


def write_report(out: Path, stage: str, report: Mapping[str, Any], text: str) -> str:
    digest = targets.write_json(out / f"{PREFIX}-{stage}.json", report)
    (out / f"{PREFIX}-{stage}.md").write_text(text, encoding="utf-8", newline="\n")
    return digest


def earlier(out: Path, stage: str, allowed: Sequence[str] = ("OK",)) -> dict[str, Any]:
    report = read_json(out / f"{PREFIX}-{stage}.json", f"the {stage} report")
    if report.get("protocol_sha256") != PROTOCOL_SHA256:
        raise FearGreedError(f"the {stage} report was made under another protocol text")
    if report.get("status") not in allowed:
        raise FearGreedError(f"the {stage} stage ended {report.get('status')}: stop")
    return report


def title(stage: str) -> list[str]:
    return [f"# {STUDY_ID}: {stage}", "", f"_{LABEL}. Index: {SOURCE}._", ""]


def num(value: Decimal | None, places: int = 4) -> str | None:
    return targets.num(value, places)


def percent(part: int, whole: int) -> str | None:
    return num(Decimal(100 * part) / whole, 1) if whole else None


# ---- check 1: publication time -------------------------------------------------------


def read_polls(data: Path) -> list[dict[str, Any]]:
    path = data / "fng-polls.jsonl"
    if not path.is_file():
        return []
    try:
        return [
            json.loads(line) for line in path.read_text("utf-8").splitlines() if line
        ]
    except ValueError as exc:
        raise FearGreedError(f"the poll log cannot be read: {exc}") from None


def midnights(polls: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Each midnight the polls looked at, and what they saw between 00:00 and
    01:00 UTC. ON_TIME: the day's value was seen by 01:00. LATE: looks up to
    the last two minutes of the hour still showed the older value.
    NOT_OBSERVED otherwise (nobody was looking; it proves nothing)."""
    looks: dict[date, list[tuple[datetime, date]]] = {}
    for poll in polls:
        if poll.get("error") or not poll.get("latest_day"):
            continue
        at = datetime.fromisoformat(poll["fetched_at"])
        day = (at + timedelta(hours=12)).date()  # the midnight nearest the look
        start = datetime(day.year, day.month, day.day, tzinfo=UTC)
        if start <= at <= start + CUTOVER:
            looks.setdefault(day, []).append(
                (at, date.fromisoformat(poll["latest_day"]))
            )
    found: dict[str, dict[str, Any]] = {}
    for day, seen in sorted(looks.items()):
        seen.sort()
        start = datetime(day.year, day.month, day.day, tzinfo=UTC)
        new = [at for at, latest in seen if latest >= day]
        old = [at for at, latest in seen if latest < day and (not new or at < new[0])]
        if new:
            state = "ON_TIME"
        elif seen[-1][0] >= start + LAST_LOOK:
            state = "LATE"
        else:
            state = "NOT_OBSERVED"
        found[str(day)] = {
            "state": state,
            "first_seen": new[0].isoformat() if new else None,
            "last_look_with_older_value": old[-1].isoformat() if old else None,
            "looks": len(seen),
        }
    return found


def publication_report(data: Path, commit: str) -> dict[str, Any]:
    polls = read_polls(data)
    found = midnights(polls)
    on_time = sum(m["state"] == "ON_TIME" for m in found.values())
    late = sum(m["state"] == "LATE" for m in found.values())
    status = "FAIL" if late else "PASS" if on_time >= MIDNIGHTS else "INCOMPLETE"
    drift = [
        abs(
            (
                datetime.fromisoformat(p["fetched_at"])
                - datetime.fromisoformat(p["server_date"])
            ).total_seconds()
        )
        for p in polls
        if p.get("server_date")
    ]
    return header("publication", commit) | {
        "status": status,
        "value_rule": "PREVIOUS_DAY" if late else "DAY_FROM_0100_UTC",
        "midnights_needed": MIDNIGHTS,
        "on_time": on_time,
        "late": late,
        "midnights": found,
        "polls": len(polls),
        "failed_polls": sum(bool(p.get("error")) for p in polls),
        "largest_clock_difference_seconds": int(max(drift)) if drift else None,
    }


def publication_markdown(report: Mapping[str, Any]) -> str:
    words = {
        "PASS": f"**PASS.** On {report['on_time']} midnights the new value was there "
        "by 01:00 UTC, and never later. A signal whose setup candle closes at 01:00 "
        "UTC or later uses that day's value; an earlier one uses the day before's.",
        "FAIL": f"**FAIL.** On {report['late']} midnight(s) the new value was not "
        "there by 01:00 UTC. As pre-registered, every signal now uses the value of "
        "the day before. This is fixed before any result is read.",
        "INCOMPLETE": f"**Not finished.** {report['on_time']} of "
        f"{report['midnights_needed']} midnights seen so far. Keep the poll running. "
        "No later stage starts until this check is finished.",
    }[report["status"]]
    lines = [
        *title("check 1, when the day's value is published"),
        "## In plain words",
        "",
        f"- {words}",
        "- Times are the operator PC's clock (UTC). Largest difference from the "
        f"server's own clock: {report['largest_clock_difference_seconds']} seconds.",
        "- No signal and no result is involved in this check.",
        "",
        "| midnight (UTC) | result | new value first seen | last look still showing "
        "the older value | looks 00:00 to 01:00 |",
        "|---|---|---|---|---|",
        *[
            f"| {day} | {m['state']} | {m['first_seen'] or ''} | "
            f"{m['last_look_with_older_value'] or ''} | {m['looks']} |"
            for day, m in report["midnights"].items()
        ],
        "",
        f"{report['polls']:,} polls, {report['failed_polls']:,} failed. "
        f"Code `{report['code_commit']}`.",
        "",
    ]
    return "\n".join(lines)


def http_poll(url: str) -> tuple[bytes, str | None]:  # pragma: no cover - network
    from email.utils import parsedate_to_datetime

    import httpx

    response = httpx.get(url, timeout=30.0, follow_redirects=True)
    response.raise_for_status()
    stamp = response.headers.get("date")
    server = parsedate_to_datetime(stamp).astimezone(UTC).isoformat() if stamp else None
    return response.content, server


def run_poll(
    data: Path,
    out: Path,
    commit: str,
    poll: Callable[[str], tuple[bytes, str | None]] = http_poll,
    clock: Clock = now_utc,
    sleep: Callable[[float], None] = time.sleep,
    say: Say = quiet,
) -> dict[str, Any]:
    """Look at the API once a minute from 23:45 to 01:05 UTC, every night,
    until 7 midnights have been seen (or one was late). Each look is appended
    to ``fng-polls.jsonl`` with the time it was made, so the command can be
    stopped and started again. Returns the finished report."""
    data.mkdir(parents=True, exist_ok=True)
    written: dict[str, Any] | None = None
    while True:
        report = publication_report(data, commit)
        if report != written:
            write_report(out, "publication", report, publication_markdown(report))
            written = report
            say(f"publication check: {report['status']}, {report['on_time']} on time")
        now = clock()
        day = (now + timedelta(hours=12)).date()
        start = datetime(day.year, day.month, day.day, tzinfo=UTC)
        if start + POLL_FROM <= now <= start + POLL_UNTIL:
            line: dict[str, Any] = {"fetched_at": now.isoformat()}
            try:
                body, server = poll(f"{API}?limit=2")
                values, _ = parse_index(body)
                latest = max(values)
                line |= {
                    "server_date": server,
                    "latest_day": str(latest),
                    "value": values[latest],
                }
            except Exception as exc:  # a failed look is recorded, never guessed
                line["error"] = f"{type(exc).__name__}: {exc}"[:200]
            with (data / "fng-polls.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(line, sort_keys=True) + "\n")
            sleep(POLL_SECONDS)
            continue
        if report["status"] != "INCOMPLETE":
            return report  # decided, and tonight's looks are complete
        wait = (start + POLL_FROM - now).total_seconds()
        if wait < 0:
            wait += 86400
        sleep(min(max(wait, 1.0), 600.0))


# ---- check 2: the history, its gaps and method changes ---------------------------------


def load_history(data: Path) -> tuple[dict[date, int], dict[str, Any]]:
    try:
        body = (data / "fng-history.json").read_bytes()
    except OSError:
        raise FearGreedError(
            "the index history is not on disk: run --stage history"
        ) from None
    return parse_index(body)


def days_between(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def run_history(
    data: Path, out: Path, commit: str, get: Get, clock: Clock = now_utc
) -> dict[str, Any]:
    """Download the vendor's full history once (kept as downloaded; a second
    run reads the stored file), and report days with no value and the method
    changes the operator recorded. UNAVAILABLE: it cannot be downloaded or
    read, or a window has more than 5 % of its days missing."""
    data.mkdir(parents=True, exist_ok=True)
    path, stamp = data / "fng-history.json", data / "fng-history.fetched_at"
    problem = ""
    if not path.is_file():
        try:
            body = get(f"{API}?limit=0&format=json")
            if body is None:
                raise FearGreedError("the vendor answered 'not found'")
            parse_index(body)
            path.write_bytes(body)
            stamp.write_text(clock().isoformat(), encoding="utf-8")
        except (FearGreedError, RuntimeError, OSError) as exc:
            problem = f"the history could not be downloaded: {exc}"
    values: dict[date, int] = {}
    notes: dict[str, Any] = {}
    if not problem:
        values, notes = load_history(data)
    windows: dict[str, Any] = {}
    for name, (first, last) in st.WINDOWS.items():
        days = days_between(first, last)
        missing = [str(day) for day in days if day not in values]
        windows[name] = {
            "days": len(days),
            "missing": len(missing),
            "missing_percent": percent(len(missing), len(days)),
            "missing_days": missing if not problem else [],
            "too_many": Decimal(len(missing)) > MISSING_SHARE * len(days),
        }
    changes: list[dict[str, Any]] = []
    if (data / "method-changes.json").is_file():
        try:
            changes = list(
                json.loads((data / "method-changes.json").read_text("utf-8"))
            )
            if not all(isinstance(change, dict) for change in changes):
                raise ValueError("each change must be an object")
        except (ValueError, TypeError) as exc:
            raise FearGreedError(f"method-changes.json cannot be read: {exc}") from None
    unavailable = bool(problem) or any(w["too_many"] for w in windows.values())
    report = header("history", commit) | {
        "status": "UNAVAILABLE" if unavailable else "OK",
        "problem": problem,
        "history_sha256": sha256(path) if path.is_file() else None,
        "fetched_at": stamp.read_text("utf-8") if stamp.is_file() else None,
        "first_day": str(min(values)) if values else None,
        "last_day": str(max(values)) if values else None,
        "notes": notes,
        "windows": windows,
        "method_changes": changes,
        "method_note": KNOWN_METHOD_NOTE,
    }
    lines = [
        *title("check 2, the index history and its gaps"),
        "## In plain words",
        "",
        f"- **{report['status']}.** "
        + (
            problem
            or f"The history runs from {report['first_day']} to {report['last_day']}."
        ),
        *[
            f"- {name.capitalize()} window: {w['missing']} of {w['days']:,} days have no "
            f"value ({w['missing_percent']}%). Signals that would use such a day are "
            "left out of the comparison and counted."
            + (" **More than 5%: UNAVAILABLE.**" if w["too_many"] else "")
            for name, w in windows.items()
        ],
        "- No signal and no result is involved in this check.",
        "",
        "## Days with no value",
        "",
        *[
            f"- {name}: {', '.join(w['missing_days']) or 'none'}"
            for name, w in windows.items()
        ],
        "",
        "## Method changes the vendor or its archived pages state",
        "",
        f"- {KNOWN_METHOD_NOTE}",
        *[
            f"- {c.get('date', 'no date')}: {c.get('change', '')} ({c.get('source', '')})"
            for c in changes
        ],
        "",
        "Add dated changes to `method-changes.json` in the data folder (a list of "
        "`date`, `change`, `source`) and run this stage again before the counts.",
        "",
        f"History file sha256 `{report['history_sha256']}`, fetched "
        f"{report['fetched_at']}. Code `{commit}`.",
        "",
    ]
    write_report(out, "history", report, "\n".join(lines))
    return report


# ---- check 3: revisions --------------------------------------------------------------


def fetch_archive_copies(
    data: Path, get: Get, sleep: Callable[[float], None], say: Say
) -> dict[str, Any]:
    """Web-archive captures of the API, one per capture day, saved as dated
    copies. Captures already on disk are not fetched again. A failure here is
    reported, not fatal: copies put in the folder by hand still count."""
    folder = data / "copies"
    folder.mkdir(parents=True, exist_ok=True)
    saved = skipped = 0
    try:
        listing = get(CDX)
        rows = json.loads(listing or b"[]")
        names = rows[0] if rows else []
        at, url = names.index("timestamp"), names.index("original")
        for row in rows[1:]:
            stamp = str(row[at])
            made = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"
            path = folder / f"{made}-webarchive-{stamp}.json"
            if path.is_file():
                continue
            body = get(CAPTURE.format(stamp=stamp, url=row[url]))
            try:
                parse_index(body or b"")
            except FearGreedError:
                skipped += 1
                continue
            path.write_bytes(body or b"")
            saved += 1
            say(f"web archive: capture of {made}")
            sleep(1.0)
    except (RuntimeError, ValueError, IndexError, TypeError, OSError) as exc:
        return {"read": False, "problem": f"{type(exc).__name__}: {exc}"[:300]}
    return {"read": True, "saved": saved, "captures_not_the_index": skipped}


def compare_copies(
    history: Mapping[date, int], copies: Sequence[tuple[date, Mapping[date, int]]]
) -> dict[str, Any]:
    """Section 2's revision check. A compared day is a day from 2022-01-01 to
    2026-11-30 that the history and at least one copy both hold; it differs if
    any copy's value is not the history's."""
    compared: dict[date, bool] = {}
    used = set()
    for made, values in copies:
        for day, value in values.items():
            if FIRST_DAY <= day <= LAST_DAY and day in history:
                compared[day] = compared.get(day, False) or value != history[day]
                used.add(made)
    by_year = {str(y): sum(d.year == y for d in compared) for y in YEARS}
    differ = sorted(str(day) for day, changed in compared.items() if changed)
    enough = (
        len(used) >= COPIES and len(compared) >= COMPARED_DAYS and all(by_year.values())
    )
    revised = Decimal(len(differ)) > REVISED_SHARE * len(compared)
    return {
        "status": "NOT_ESTABLISHED" if not enough else "REVISED" if revised else "PASS",
        "copies_used": len(used),
        "copies_needed": COPIES,
        "compared_days": len(compared),
        "compared_days_needed": COMPARED_DAYS,
        "compared_days_by_year": by_year,
        "differing_days": len(differ),
        "differing_percent": percent(len(differ), len(compared)),
        "differing_dates": differ,
    }


def run_revisions(
    data: Path,
    out: Path,
    commit: str,
    get: Get | None,
    sleep: Callable[[float], None] = time.sleep,
    say: Say = quiet,
) -> dict[str, Any]:
    """Compare the stored history with every dated copy in ``copies/``. With
    ``get``, web-archive captures are fetched into that folder first."""
    history_report = earlier(out, "history")
    history, _ = load_history(data)
    archive = fetch_archive_copies(data, get, sleep, say) if get else {"read": None}
    folder = data / "copies"
    files = sorted(p for p in folder.glob("*") if p.suffix.lower() in (".json", ".csv"))
    copies, unread = [], []
    for path in files:
        try:
            copies.append(parse_copy(path))
        except FearGreedError as exc:
            unread.append(str(exc))
    found = compare_copies(history, copies)
    report = (
        header("revisions", commit)
        | found
        | {
            "history_sha256": history_report["history_sha256"],
            "copy_files": len(files),
            "copy_files_not_read": unread,
            "web_archive": archive,
        }
    )
    meaning = {
        "PASS": "**PASS.** The history matches the dated copies. A HELPS can be "
        "recorded as HELPS.",
        "REVISED": "**REVISED.** More than 1% of the compared days differ from the "
        "dated copies, so the history is treated as revised. A HELPS would be "
        "recorded as HELPS_ON_VENDOR_HISTORY and change nothing (section 8).",
        "NOT_ESTABLISHED": "**NOT ESTABLISHED.** There are not enough independent "
        "dated copies to rule revisions out. The study still runs, but a HELPS "
        "would be recorded as HELPS_ON_VENDOR_HISTORY and change nothing until our "
        "own stored daily values cover 180 days and match on 99% of them (section 8).",
    }[found["status"]]
    lines = [
        *title("check 3, were past values changed?"),
        "## In plain words",
        "",
        f"- {meaning}",
        f"- {found['copies_used']} dated copies (at least {COPIES} needed) cover "
        f"{found['compared_days']:,} days (at least {COMPARED_DAYS} needed, with some "
        f"in every year 2022 to 2026); {found['differing_days']} of them differ "
        f"({found['differing_percent']}%; at most 1% allowed).",
        "- No signal and no result is involved in this check.",
        "",
        "| year | days compared |",
        "|---|---|",
        *[f"| {year} | {n:,} |" for year, n in found["compared_days_by_year"].items()],
        "",
        f"Days that differ: {', '.join(found['differing_dates']) or 'none'}.",
        "",
        f"Web archive: {json.dumps(archive)}. Copy files: {len(files):,}"
        f" ({len(unread)} not readable). Copies are files in the data folder's "
        "`copies/`, named `<YYYY-MM-DD>-<anything>.json` (the API's format) or "
        "`.csv` (`date,value`), the date being the day the copy was made.",
        "",
        f"History file sha256 `{report['history_sha256']}`. Code `{commit}`.",
        "",
    ]
    write_report(out, "revisions", report, "\n".join(lines))
    return report


# ---- labelled signals ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Seen:
    """One v1 signal with the index value that was known at its close."""

    coin: str
    timeframe: str
    setup: str
    side: str
    closed_at: datetime
    month: tuple[int, int]  # of the entry minute; of the close for a count
    value: int | None
    spell: tuple[str, date] | None
    r: Decimal = Decimal(0)
    r_dearer: Decimal = Decimal(0)

    @property
    def kind(self) -> str | None:
        return kind_of(self.value)


class Index:
    def __init__(self, data: Path, out: Path) -> None:
        self.checks = {
            "publication": earlier(out, "publication", ("PASS", "FAIL")),
            "history": earlier(out, "history"),
            "revisions": earlier(
                out, "revisions", ("PASS", "REVISED", "NOT_ESTABLISHED")
            ),
        }
        self.values, _ = load_history(data)
        digest = sha256(data / "fng-history.json")
        for name in ("history", "revisions"):
            if self.checks[name]["history_sha256"] != digest:
                raise FearGreedError(
                    f"the {name} check was made on another history file"
                )
        self.on_time = self.checks["publication"]["status"] == "PASS"
        self.spells = spells(self.values)
        self.shas = {
            name: sha256(out / f"{PREFIX}-{name}.json") for name in self.checks
        }

    def see(self, item: Mapping[str, Any], **more: Any) -> Seen:
        closed = datetime.fromisoformat(item["closed_at"])
        entered = item.get("entry_at")
        at = datetime.fromisoformat(entered) if entered else closed
        day = known_day(closed, self.on_time)
        return Seen(
            item["coin"],
            item["timeframe"],
            item["setup"],
            item["side"],
            closed,
            (at.year, at.month),
            self.values.get(day),
            self.spells.get(day),
            **more,
        )


def unchanged(index: Index, report: Mapping[str, Any]) -> None:
    if report.get("check_reports_sha256") != index.shas:
        raise FearGreedError(
            "a check report changed after the counts stage: run the counts stage again"
        )


# ---- stage: counts (go/no-go, no outcome) ----------------------------------------------


def targets_report(folder: Path, stage: str) -> dict[str, Any]:
    name = f"{targets.PREFIX}-{stage}.json"
    report = read_json(folder / name, f"the targets study's {stage} report")
    if report.get("study") != st.STUDY_ID:
        raise FearGreedError(f"{name} is not the targets study's report")
    return report


def run_counts(data: Path, out: Path, targets_out: Path, commit: str) -> dict[str, Any]:
    """Per rule, in the sealed window: triggered signals the rule would skip,
    and the separate spells that hold one. Counts only: the signal list is the
    targets study's, which keeps no result."""
    index = Index(data, out)
    upstream = targets_report(targets_out, "counts")
    stopped = upstream.get("status") != "OK"
    rules: dict[str, Any] = {}
    windows: dict[str, Any] = {}
    seen: list[tuple[str, Seen]] = []
    if not stopped:
        for coin in COINS:
            for signal in targets.load_signals(targets_out, upstream, coin):
                if (
                    signal.kind == "v1"
                    and signal.window
                    and signal.state == "TRIGGERED"
                ):
                    seen.append((signal.window, index.see(signal.to_json())))
    for window in st.WINDOWS:
        rows = [s for w, s in seen if w == window]
        windows[window] = {
            "triggered": len(rows),
            "left_out_no_value": sum(s.value is None for s in rows),
            "in_extreme_fear": sum(s.kind == "fear" for s in rows),
            "in_extreme_greed": sum(s.kind == "greed" for s in rows),
            "rules": {
                rule: {
                    "skipped": sum(skips(rule, s.side, s.kind) for s in rows),
                    "spells": len(
                        {s.spell for s in rows if skips(rule, s.side, s.kind)}
                    ),
                }
                for rule in RULES
            },
        }
    for rule in RULES:
        found = windows["sealed"]["rules"][rule]
        go = found["skipped"] >= MIN_SKIPPED and found["spells"] >= MIN_SPELLS
        rules[rule] = found | {"result": "GO" if go and not stopped else "UNDERPOWERED"}
    report = header("counts", commit) | {
        "status": "STOPPED" if stopped else "OK",
        "targets_study_counts": upstream.get("status"),
        "targets_counts_sha256": sha256(targets_out / f"{targets.PREFIX}-counts.json"),
        "check_reports_sha256": index.shas,
        "value_rule": index.checks["publication"]["value_rule"],
        "revisions": index.checks["revisions"]["status"],
        "minimum_skipped": MIN_SKIPPED,
        "minimum_spells": MIN_SPELLS,
        "windows": windows,
        "rules": rules,
        "coins": list(COINS),
    }
    lines = [
        *title("go/no-go, counts only"),
        "## In plain words",
        "",
        *(
            [
                "- **The targets study stopped for too few signals, so this study "
                "stops too.** Both rules are UNDERPOWERED."
            ]
            if stopped
            else []
        ),
        *[
            f"- **Rule {rule}: {found['result']}.** In the sealed window it would skip "
            f"{found['skipped']:,} entered signals (at least {MIN_SKIPPED} needed) from "
            f"{found['spells']} separate spells (at least {MIN_SPELLS} needed)."
            + ("" if found["result"] == "GO" else " It is not run.")
            for rule, found in rules.items()
        ],
        "- No result of any trade was read in this step. Gold (XAUUSDT) is not in "
        "these counts.",
        "",
        "| window | entered signals | left out (no index value) | in extreme fear | "
        "in extreme greed | F1 would skip (spells) | F2 would skip (spells) |",
        "|---|---|---|---|---|---|---|",
        *[
            f"| {name} | {w['triggered']:,} | {w['left_out_no_value']:,} | "
            f"{w['in_extreme_fear']:,} | {w['in_extreme_greed']:,} | "
            + " | ".join(
                f"{w['rules'][r]['skipped']:,} ({w['rules'][r]['spells']})"
                for r in RULES
            )
            + " |"
            for name, w in windows.items()
        ],
        "",
        f"Value rule: {report['value_rule']}. Revision check: {report['revisions']}. "
        f"Code `{commit}`.",
        "",
    ]
    write_report(out, "counts", report, "\n".join(lines))
    return report


# ---- figures -------------------------------------------------------------------------


def load_outcomes(
    index: Index, targets_out: Path, stage: str
) -> tuple[list[Seen], str]:
    """The targets study's v1 result per signal, exactly as it wrote them."""
    report = targets_report(targets_out, stage)
    path = targets_out / f"{targets.PREFIX}-v1-outcomes-{stage}.json"
    if report.get("status") != "OK" or not path.is_file():
        raise FearGreedError(f"the targets study's {stage} v1 results do not exist yet")
    digest = sha256(path)
    if report.get("v1_outcomes_sha256") != digest:
        raise FearGreedError(
            f"not the v1 results the targets study's {stage} stage wrote"
        )
    document = read_json(path, "the v1 results")
    rows = [
        index.see(item, r=Decimal(item["r"]), r_dearer=Decimal(item["r_1_5x"]))
        for item in document["signals"]
    ]
    return rows, digest


def stat(values: Sequence[Decimal]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    spread = st.plain_range(values)
    return {
        "n": len(values),
        "average_r": num(st.mean(values)),
        "average_r_range": spread and [num(spread[0]), num(spread[1])],
        "win_percent": percent(sum(v > 0 for v in values), len(values)),
    }


def split(rows: Sequence[Seen], rule: str, dearer: bool = False) -> dict[str, Any]:
    """Kept and skipped under one rule, and the primary measure: the average
    R of the kept minus the average R of the skipped."""
    kept: list[Decimal] = []
    skipped: list[Decimal] = []
    for s in rows:
        (skipped if skips(rule, s.side, s.kind) else kept).append(
            s.r_dearer if dearer else s.r
        )
    both = kept and skipped
    return {
        "kept": stat(kept),
        "skipped": stat(skipped),
        "kept_minus_skipped": num(st.mean(kept) - st.mean(skipped)) if both else None,
        "spells_with_a_skipped_signal": len(
            {s.spell for s in rows if skips(rule, s.side, s.kind)}
        ),
    }


def month_lower_bound(
    rows: Sequence[Seen], rule: str, quantile: Decimal, dearer: bool = False
) -> dict[str, Any]:
    """Section 6: the one-sided lower bound of kept-minus-skipped, bootstrapped
    over calendar months (a month's signals stay together), seed 20261220. A
    resample with no kept or no skipped signal has no value; it is counted as
    worse than any value, so too few independent months cannot pass."""
    months: dict[tuple[int, int], list[Any]] = {}
    for s in rows:
        cell = months.setdefault(s.month, [Decimal(0), 0, Decimal(0), 0])
        at = 2 if skips(rule, s.side, s.kind) else 0
        cell[at] += s.r_dearer if dearer else s.r
        cell[at + 1] += 1
    cells = [tuple(cell) for _, cell in sorted(months.items())]
    resamples = statistics_v2.resample_count(quantile)
    position = int(quantile * resamples)
    if not cells:
        return {"lower_bound": None, "months": 0, "resamples": resamples}
    generator, size = random.Random(SEED), len(cells)
    values, empty = [], 0
    for _ in range(resamples):
        kept, kept_n, skipped, skipped_n = Decimal(0), 0, Decimal(0), 0
        for _ in range(size):
            a, b, c, d = cells[generator.randrange(size)]
            kept, kept_n, skipped, skipped_n = (
                kept + a,
                kept_n + b,
                skipped + c,
                skipped_n + d,
            )
        if kept_n and skipped_n:
            values.append(kept / kept_n - skipped / skipped_n)
        else:
            empty += 1
    values.sort()
    bound = values[position - empty] if position >= empty else None
    return {
        "lower_bound": num(bound),
        "months": size,
        "resamples": resamples,
        "resamples_without_a_value": empty,
    }


GROUPS = ("setup", "timeframe", "side", "coin", "year")


def group_of(seen: Seen, by: str) -> str:
    return str(seen.closed_at.year) if by == "year" else str(getattr(seen, by))


def information(rows: Sequence[Seen], run: Sequence[str]) -> dict[str, Any]:
    """For information only (section 7): v1's results by index band and by
    setup, timeframe, side, coin and year. What a rule would skip is split
    out only for the rules in ``run``: a rule that was not run in this window
    has no figure of its own computed from it."""
    valued = [s for s in rows if s.value is not None]
    bands: dict[str, Any] = {}
    for low, high in BANDS:
        inside = [s for s in valued if low <= (s.value or 0) <= high]
        bands[f"{low}-{high}"] = {
            "all": stat([s.r for s in inside]),
            "long": stat([s.r for s in inside if s.side == "LONG"]),
            "short": stat([s.r for s in inside if s.side == "SHORT"]),
        }
    groups: dict[str, Any] = {}
    for by in GROUPS:
        names = sorted({group_of(s, by) for s in valued})
        groups[by] = {
            name: {"all": stat([s.r for s in valued if group_of(s, by) == name])}
            | {
                rule: split([s for s in valued if group_of(s, by) == name], rule)
                for rule in run
            }
            for name in names
        }
    kinds = {kind for kind, _ in {s.spell for s in valued if s.spell}}
    return {
        "signals": len(rows),
        "left_out_no_value": len(rows) - len(valued),
        "rules_split": list(run),
        "bands": bands,
        "groups": groups,
        "spells": {
            kind: len({s.spell for s in valued if s.spell and s.spell[0] == kind})
            for kind in sorted(kinds | {"fear", "greed"})
        },
    }


def crypto(rows: Sequence[Seen]) -> list[Seen]:
    """The compared signals: the nine crypto coins, with an index value."""
    return [s for s in rows if s.coin in COINS and s.value is not None]


def cell(found: Mapping[str, Any]) -> str:
    if not found.get("n"):
        return "none"
    low, high = found["average_r_range"] or (None, None)
    spread = f" ({low} to {high})" if low is not None else ""
    return (
        f"{found['average_r']}R{spread}, n={found['n']:,}, wins {found['win_percent']}%"
    )


def information_markdown(info: Mapping[str, Any]) -> list[str]:
    lines = [
        "## For information only (cannot be promoted to a rule)",
        "",
        f"{info['signals']:,} entered signals; {info['left_out_no_value']:,} left out "
        f"for want of an index value. Spells with a signal: extreme fear "
        f"{info['spells']['fear']}, extreme greed {info['spells']['greed']}.",
        "",
        "### v1's average R after costs by index band",
        "",
        "| index value | all | longs | shorts |",
        "|---|---|---|---|",
        *[
            f"| {band} | {cell(b['all'])} | {cell(b['long'])} | {cell(b['short'])} |"
            for band, b in info["bands"].items()
        ],
        "",
    ]
    run = info["rules_split"]
    for by, names in info["groups"].items():
        lines += [
            f"### By {by}",
            "",
            f"| {by} | all |"
            + "".join(f" {r} skipped | {r} kept minus skipped |" for r in run),
            "|---" * (2 + 2 * len(run)) + "|",
            *[
                f"| {name} | {cell(g['all'])} |"
                + "".join(
                    f" {cell(g[r]['skipped'])} | {g[r]['kept_minus_skipped'] or 'n/a'} |"
                    for r in run
                )
                for name, g in names.items()
            ],
            "",
        ]
    return lines


# ---- stage: development (the gate) ---------------------------------------------------


def run_development(
    data: Path, out: Path, targets_out: Path, commit: str
) -> dict[str, Any]:
    """Nothing is tuned: a first look and a gate. A rule that is GO goes on
    to the sealed test only if kept-minus-skipped is above zero here."""
    index = Index(data, out)
    counts = earlier(out, "counts")
    unchanged(index, counts)
    rows, digest = load_outcomes(index, targets_out, "development")
    compared = crypto(rows)
    rules: dict[str, Any] = {}
    for rule in RULES:
        if counts["rules"][rule]["result"] != "GO":
            rules[rule] = {"result": "UNDERPOWERED", "note": "not run (count step)"}
            continue
        found = split(compared, rule)
        estimate = found["kept_minus_skipped"]
        passed = estimate is not None and Decimal(estimate) > 0
        rules[rule] = found | {"result": "GO" if passed else "NO_EFFECT_SHOWN"}
    report = header("development", commit) | {
        "status": "OK",
        "window": [str(day) for day in st.DEVELOPMENT],
        "v1_outcomes_sha256": digest,
        "counts_report_sha256": sha256(out / f"{PREFIX}-counts.json"),
        "check_reports_sha256": index.shas,
        "value_rule": counts["value_rule"],
        "rules": rules,
        "information": information(
            [s for s in rows if s.coin in COINS],
            [r for r in RULES if "kept" in rules[r]],
        ),
    }
    words = {
        "GO": "kept-minus-skipped is above zero, so it goes on to the sealed test",
        "NO_EFFECT_SHOWN": "kept-minus-skipped is not above zero: NO_EFFECT_SHOWN on "
        "development. The sealed window is not read for this rule",
        "UNDERPOWERED": "too few sealed cases at the count step: not run",
    }
    lines = [
        *title("development look and gate (2022 to 2024)"),
        "## In plain words",
        "",
        *[
            f"- **Rule {rule}** ({RULES[rule]}): {words[found['result']]}."
            + (
                f" The signals kept averaged {found['kept'].get('average_r')}R, the "
                f"{found['skipped']['n']:,} skipped {found['skipped'].get('average_r')}R."
                if "kept" in found
                else ""
            )
            for rule, found in rules.items()
        ],
        "- **This is not a verdict.** Nothing was tuned; only the sealed test counts.",
        "- The v1 results are the targets study's, unchanged. Nothing was simulated.",
        "",
        *information_markdown(report["information"]),
        f"Value rule: {report['value_rule']}. Code `{commit}`.",
        "",
    ]
    write_report(out, "development", report, "\n".join(lines))
    return report


# ---- stage: the sealed test ----------------------------------------------------------

WORDS = {
    "HELPS": "HELPS: on unseen data the rule skipped the worse trades, at the full bar",
    "HELPS_ON_VENDOR_HISTORY": "HELPS ON VENDOR HISTORY: it passed, but past index "
    "values cannot be shown unchanged, so this changes nothing yet (section 8)",
    "NO_EFFECT_SHOWN": "NO EFFECT SHOWN",
    "UNDERPOWERED": "TOO LITTLE DATA (not run)",
}


def judge(rows: Sequence[Seen], rule: str, vendor_history_only: bool) -> dict[str, Any]:
    quantile = Decimal("0.05") / TRIALS
    found = split(rows, rule)
    plain = month_lower_bound(rows, rule, quantile)
    dearer = month_lower_bound(rows, rule, quantile, dearer=True)
    skipped_average = found["skipped"].get("average_r")
    conditions = {
        "lower bound of kept-minus-skipped above zero at 5% / 67": (
            plain["lower_bound"] is not None and Decimal(plain["lower_bound"]) > 0
        ),
        "also above zero at 1.5x costs": (
            dearer["lower_bound"] is not None and Decimal(dearer["lower_bound"]) > 0
        ),
        "the skipped signals' average R is at or below zero": (
            skipped_average is not None and Decimal(skipped_average) <= 0
        ),
    }
    helps = all(conditions.values())
    name = "HELPS_ON_VENDOR_HISTORY" if vendor_history_only else "HELPS"
    return found | {
        "result": name if helps else "NO_EFFECT_SHOWN",
        "conditions": conditions,
        "bootstrap": plain,
        "bootstrap_at_1_5x_costs": dearer,
        "at_1_5x_costs": split(rows, rule, dearer=True),
    }


def run_sealed(data: Path, out: Path, targets_out: Path, commit: str) -> dict[str, Any]:
    """The verdict per rule, from the targets study's sealed v1 outcome file.
    Only after that study's freeze record exists. A rule that was
    UNDERPOWERED, or stopped at the development gate, is not run."""
    index = Index(data, out)
    counts = earlier(out, "counts")
    unchanged(index, counts)
    development = earlier(out, "development")
    if development["counts_report_sha256"] != sha256(out / f"{PREFIX}-counts.json"):
        raise FearGreedError("the counts report changed after the development look")
    if not (targets_out / f"{targets.PREFIX}-freeze.json").is_file():
        raise FearGreedError("the targets study's freeze record does not exist yet")
    rows, digest = load_outcomes(index, targets_out, "sealed")
    compared = crypto(rows)
    revisions = index.checks["revisions"]["status"]
    rules: dict[str, Any] = {}
    pooled: list[Seen] = []
    for rule in RULES:
        gate = development["rules"][rule]["result"]
        if gate != "GO":
            where = (
                "the count step" if gate == "UNDERPOWERED" else "the development gate"
            )
            rules[rule] = {
                "result": gate,
                "note": f"decided at {where}; sealed not read",
            }
            continue
        rules[rule] = judge(compared, rule, revisions != "PASS")
        if not pooled:
            earlier_rows, _ = load_outcomes(index, targets_out, "development")
            pooled = [*crypto(earlier_rows), *compared]
        rules[rule]["pooled_2022_2026"] = split(pooled, rule)
    gold = [s for s in rows if s.coin == st.XAU and s.value is not None]
    changes = [
        c
        for c in index.checks["history"]["method_changes"]
        if str(st.DEVELOPMENT[0]) <= str(c.get("date", "")) <= str(st.SEALED[1])
    ]
    report = header("sealed", commit) | {
        "status": "OK",
        "window": [str(day) for day in st.SEALED],
        "v1_outcomes_sha256": digest,
        "check_reports_sha256": index.shas,
        "value_rule": counts["value_rule"],
        "revisions": revisions,
        "level": f"5% / {TRIALS}",
        "approved_at": APPROVED_AT,
        "approval_note": "The pre-registration was approved before the targets "
        "study read its sealed window.",
        "rules": rules,
        "information": information(
            [s for s in rows if s.coin in COINS],
            [r for r in RULES if "kept" in rules[r]],
        ),
        "xauusdt_shown_separately": {
            "all": stat([s.r for s in gold]),
            **{rule: split(gold, rule) for rule in RULES if "kept" in rules[rule]},
        },
        "method_changes_inside_the_windows": changes,
        "method_note": KNOWN_METHOD_NOTE,
        "ledger_note": "Not changed by this run. Rows F1 and F2 are added in a separate PR.",
    }
    write_report(out, "sealed", report, sealed_markdown(report))
    return report


def sealed_markdown(report: Mapping[str, Any]) -> str:
    rules = report["rules"]
    lines = [
        *title("the sealed test (2025 to November 2026)"),
        "## In plain words",
        "",
        *[
            f"- **Rule {rule}** ({RULES[rule]}): **{WORDS[found['result']]}.**"
            + (
                f" Kept {found['kept'].get('average_r')}R a trade, skipped "
                f"{found['skipped'].get('average_r')}R ({found['skipped']['n']:,} "
                f"signals from {found['spells_with_a_skipped_signal']} spells)."
                if "kept" in found
                else f" {found['note']}."
            )
            for rule, found in rules.items()
        ],
        "- **What a result changes:** only a HELPS lets the owner add that skip rule, "
        "or a warning on the card, in a later version with its own track record. "
        "Anything else changes no rule. v1 is untouched.",
        "- The index is Bitcoin's; using it for the other eight coins assumes they "
        "share Bitcoin's mood. A HELPS would not show that sentiment is the cause.",
        '- The signals stay "Practice — not validated". The v1 results are the '
        "targets study's, unchanged; nothing was simulated here.",
        f"- {report['approval_note']} (approved {report['approved_at']}).",
        "",
        "## Verdict per rule",
        "",
        "| rule | result | kept | skipped | kept minus skipped | lower bound at "
        f"{report['level']} | lower bound at 1.5× costs | months | spells |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for rule, found in rules.items():
        if "kept" not in found:
            lines.append(
                f"| {rule} | **{found['result']}** | {found['note']} |" + " |" * 6
            )
            continue
        lines.append(
            f"| {rule} | **{found['result']}** | {cell(found['kept'])} | "
            f"{cell(found['skipped'])} | {found['kept_minus_skipped'] or 'n/a'}R | "
            f"{found['bootstrap']['lower_bound'] or 'none'} | "
            f"{found['bootstrap_at_1_5x_costs']['lower_bound'] or 'none'} | "
            f"{found['bootstrap']['months']} | {found['spells_with_a_skipped_signal']} |"
        )
    lines += ["", "Each condition, yes or no:", ""]
    for rule, found in rules.items():
        for text, met in found.get("conditions", {}).items():
            lines.append(f"- {rule}: {text}: {'yes' if met else 'no'}")
        if "pooled_2022_2026" in found:
            both = found["pooled_2022_2026"]
            lines.append(
                f"- {rule}, 2022 to 2026 pooled (information): kept "
                f"{cell(both['kept'])}; skipped {cell(both['skipped'])}; kept minus "
                f"skipped {both['kept_minus_skipped'] or 'n/a'}R."
            )
        if "bootstrap" in found:
            lines.append(
                f"- {rule}: {found['bootstrap'].get('resamples_without_a_value', 0):,} of "
                f"{found['bootstrap']['resamples']:,} resamples had no skipped or no "
                "kept signal and count against the rule."
            )
    gold = report["xauusdt_shown_separately"]
    lines += [
        "",
        "## Gold (XAUUSDT), shown separately; not in any verdict",
        "",
        f"All: {cell(gold['all'])}. "
        + " ".join(
            f"{rule}: kept {cell(gold[rule]['kept'])}; skipped "
            f"{cell(gold[rule]['skipped'])}."
            for rule in RULES
            if rule in gold
        ),
        "",
        "## Method changes inside the test windows",
        "",
        f"- {report['method_note']}",
        *[
            f"- {c.get('date')}: {c.get('change', '')} ({c.get('source', '')})"
            for c in report["method_changes_inside_the_windows"]
        ],
        "",
        *information_markdown(report["information"]),
        f"Value rule: {report['value_rule']}. Revision check: {report['revisions']}. "
        f"Code `{report['code_commit']}`. {report['ledger_note']}",
        "",
    ]
    return "\n".join(lines)


# ---- section 8: the 180-day rule -----------------------------------------------------


def own_record(polls: Iterable[Mapping[str, Any]]) -> dict[date, int]:
    """Our own point-in-time record: for each day, the value we stored on that
    same day, the first time we saw it."""
    found: dict[date, tuple[str, int]] = {}
    for poll in polls:
        if poll.get("error") or not poll.get("latest_day"):
            continue
        day = date.fromisoformat(poll["latest_day"])
        fetched = poll["fetched_at"]
        if datetime.fromisoformat(fetched).astimezone(UTC).date() != day:
            continue
        if day not in found or fetched < found[day][0]:
            found[day] = (fetched, int(poll["value"]))
    return {day: value for day, (_, value) in found.items()}


def own_record_check(
    own: Mapping[date, int], history: Mapping[date, int]
) -> dict[str, Any]:
    matches = sum(history.get(day) == value for day, value in own.items())
    usable = len(own) >= OWN_DAYS and Decimal(matches) >= OWN_MATCH * len(own)
    return {
        "status": "USABLE" if usable else "NOT_YET",
        "days_stored": len(own),
        "days_needed": OWN_DAYS,
        "days_matching": matches,
        "matching_percent": percent(matches, len(own)),
        "matching_percent_needed": "99.0",
    }


def run_own_record(data: Path, out: Path, commit: str, get: Get) -> dict[str, Any]:
    """Compare the values we stored day by day (``fng-polls.jsonl`` and any
    ``own-record/*.jsonl`` in the same format) with the vendor's history as it
    is today. The pinned history file of the study is not touched."""
    polls = read_polls(data)
    for path in sorted((data / "own-record").glob("*.jsonl")):
        polls += [
            json.loads(line) for line in path.read_text("utf-8").splitlines() if line
        ]
    body = get(f"{API}?limit=0&format=json")
    if body is None:
        raise FearGreedError("the vendor's history could not be downloaded")
    history, _ = parse_index(body)
    found = own_record_check(own_record(polls), history)
    report = header("own-record", commit) | found
    lines = [
        *title("section 8, our own record against the vendor's history"),
        "## In plain words",
        "",
        f"- **{found['status']}.** We have stored {found['days_stored']} days of our "
        f"own (at least {OWN_DAYS} needed); {found['days_matching']} match the "
        f"vendor's history today ({found['matching_percent']}%; at least 99% needed).",
        "- A HELPS_ON_VENDOR_HISTORY becomes usable only when this reads USABLE.",
        "",
    ]
    write_report(out, "own-record", report, "\n".join(lines))
    return report
