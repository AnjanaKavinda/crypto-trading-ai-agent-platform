"""`t1-new-years-v1`: the files of the one read of T1 on 2025-01 to 2026-11.

The read works every coin's files through from their first row, as the two old reads of
T1 did, up to 2026-11-30. The file check shows names, dates, rows, gaps and hashes, never
a price. It asks three things beyond the sealed read's check (``broad_window``):

- the rows before 2025 are the very ones of the two old reads;
- on the first day of 2025 every formula and both BTC labels are known;
- on the last day every trade that may be opened has a price to be closed at.

So a fault that can be known beforehand stops the way here, before the read has begun.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_funding_archive as second
from trading_platform_api.research import broad_window as window
from trading_platform_api.research.broad_check_coins import BTC, CheckMarket
from trading_platform_api.research.broad_data import (
    DAY_MS,
    QUARTER,
    STEP,
    CoinData,
    Limits,
    Market,
    coin_data,
)
from trading_platform_api.research.broad_files import (
    CANDLES,
    CHECK_COINS,
    DESIGN_COINS,
    FUNDING_COLUMNS,
    LEAST_SHARE,
    LISTED_GAPS,
    SCREEN_END,
    UNSEEN_END,
    _bad_candle,
    _header,
    stamp,
)
from trading_platform_api.research.broad_signals import T1
from trading_platform_api.research.broad_t1_check import FRAME, LONGEST
from trading_platform_api.research.broad_table import market_types
from trading_platform_api.research.broad_trades import (
    ENTRY_DELAY,
    Tools,
    in_owner_hours,
)
from trading_platform_api.research.candles import CSV_HEADER, CSV_HEADER_TAKER
from trading_platform_api.research.futures_data import HOUR_MS, interval_ms
from trading_platform_api.research.read_only_report import ReadOnlyError

STUDY = "t1-new-years-v1"
SEVEN, SIX = "seven", "six"
ACCOUNTS = {SEVEN: DESIGN_COINS, SIX: CHECK_COINS}
COINS = (*DESIGN_COINS, *CHECK_COINS)
# The first days of the files as the owner's data approval of 2026-12-27 lists them
# (broad-signal-study-v1-data-approval.md, from the old file check).
FIRST_DAYS = {
    "DOGEUSDT": "2020-07-10",
    "DOTUSDT": "2020-08-22",
    "AVAXUSDT": "2020-09-23",
    "SOLUSDT": "2020-10-01",
}
OTHERS_FROM = "2020-06-01"
REPORT = "t1-new-years-files"
# The file check that both old reads of T1 used: only its hashes of the rows before 2025
# are taken from it.
OLD_CHECK = "6aad24169a4293a8a6bf5568bb374c659e20effd8c1e71d310da3b01fe891d00"  # pragma: allowlist secret
FUNDING_STEP = 8 * HOUR_MS
FUNDING_HOURS = ("1h", "2h", "4h", "8h")  # what the downloader takes
FUNDING_SOURCE = "binance-usdm-rest-fundingRate"
VERIFIED, UNVERIFIED = "FUNDING_VERIFIED", "FUNDING_COVERAGE_UNVERIFIED"
MATCHES, REFUSED = "FUNDING_MATCHES_THE_ARCHIVE", "FUNDING_REFUSED"
D = Decimal
Markets = dict[str, Market]


def limits_of(key: str) -> Limits:
    return Limits(ACCOUNTS[key], SCREEN_END, UNSEEN_END)


# ---- the file check ------------------------------------------------------------------------


def old_facts(path: Path) -> dict[str, dict[str, Any]]:
    """File name -> what the old file check says of it."""
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != OLD_CHECK:
        raise ReadOnlyError(
            "WRONG_FILE_CHECK: --old-files is not that of the old reads"
        )
    report = json.loads(raw)
    return {
        facts["name"]: facts
        for coin in COINS
        for facts in report["coins"][coin]["files"].values()
    }


def _gap(before: int, at: int, step: int) -> list[tuple[int, int]]:
    """The steps without a row between two rows."""
    count = -((before - at) // step) - 1
    return [(before + step, count)] if count > 0 else []


def _longest(gaps: list[tuple[int, int]], unit: str) -> list[str]:
    ranked = sorted(gaps, key=lambda gap: (-gap[1], gap[0]))[:LISTED_GAPS]
    return [
        f"from {stamp(at)}: {count} {unit}{'' if count == 1 else 's'}"
        for at, count in ranked
    ]


def _candle_facts(
    gaps: list[tuple[int, int]], expected: int, present: int
) -> dict[str, Any]:
    return {
        "expected_window": expected,
        "present_window": present,
        "missing_window": expected - present,
        "longest_gaps": _longest(gaps, "candle"),
        "rows_in_between": None,
        "stretches_in_between": [],
    }


def _funding_facts(times: list[int], step: int) -> tuple[dict[str, Any], list[str]]:
    """Every payment time of the window against the steps of the file's own interval,
    and the rows in between: times alone, never a rate."""
    faults, held = [], set(times)
    regular = range(SCREEN_END + -SCREEN_END % step, UNSEEN_END, step)
    present = [at for at in regular if at in held]
    gaps: list[tuple[int, int]] = []
    last = regular.start - step
    for at in (*present, regular.start + len(regular) * step):
        gaps += _gap(last, at, step)
        last = at
    if off := sum(at % HOUR_MS != 0 for at in times):
        faults.append(f"OFF_THE_HOUR: {off:,} payments")
    if missing := len(regular) - len(present):
        faults.append(f"FUNDING_MISSING: {missing:,} of {len(regular):,} regular times")
    between = [at for at in times if at % step]
    stretches: list[list[int]] = []
    for at in between:
        if stretches and at - stretches[-1][-1] <= step:
            stretches[-1].append(at)
        else:
            stretches.append([at])
    told = []
    for one in stretches:
        # The regular payments around it belong to its spacing.
        around = [at for at in times if one[0] - step <= at <= one[-1] + step]
        apart = sorted({b - a for a, b in zip(around, around[1:], strict=False)})
        hours = " and ".join(f"{D(gap) / HOUR_MS:f}" for gap in apart)
        told.append(
            f"{stamp(one[0])} to {stamp(one[-1])}: {len(one)} in between, payments"
            f" {hours} hours apart"
        )
    return {
        "expected_window": len(regular),
        "present_window": len(present),
        "missing_window": missing,
        "longest_gaps": _longest(gaps, "payment"),
        "rows_in_between": len(between),
        "stretches_in_between": told,
    }, faults


def one_file(
    path: Path, coin: str, dataset: str, interval: str, old: Mapping[str, Any] | None
) -> tuple[list[str], dict[str, Any]]:
    """What is wrong with a file's rows up to the window's end, and where they stand. Of
    the first row after them only the time is looked at. The rest only goes into the
    hash that the file's own header states."""
    if not path.is_file():
        return ["MISSING"], {}
    candles = dataset == "klines"
    step = interval_ms(interval) if candles else int(interval[:-1]) * HOUR_MS
    faults: list[str] = []
    whole, before = hashlib.sha256(), hashlib.sha256()
    size = rows = early = early_bytes = bad = 0
    first = last = -1
    # The gaps of the window alone: the first step without a row, and how many.
    gaps: list[tuple[int, int]] = []
    times: list[int] = []  # of the window's rows, for the funding alone
    with path.open("rb") as handle:
        top, names = handle.readline(), handle.readline()
        try:
            meta = _header(top)
            columns = tuple(names.decode("utf-8").rstrip("\n").split(","))
        except UnicodeDecodeError:
            meta, columns = {}, ()
        stated = {"symbol": coin, "dataset": dataset, "interval": interval}
        if any(
            meta.get(key) != value
            for key, value in (stated | {"venue": "BINANCE-USDM"}).items()
        ):
            faults.append("WRONG_HEADER: not the file its name says")
        if not candles and meta.get("source") != FUNDING_SOURCE:
            faults.append("WRONG_SOURCE: not written by the project's downloader")
        if columns not in (
            (CSV_HEADER, CSV_HEADER_TAKER) if candles else (FUNDING_COLUMNS,)
        ):
            return [*faults, "WRONG_COLUMNS"], {}
        before.update(names)
        content = hashlib.sha256(top.rsplit(b" content_sha256=", 1)[0] + b"\n" + names)
        for line in handle:
            content.update(line)
            try:
                at = int(line.split(b",", 1)[0])
            except ValueError:
                return [*faults, "BAD_ROWS: a row without a time"], {}
            if at >= UNSEEN_END:
                while part := handle.read(1 << 20):
                    content.update(part)
                break
            if at <= last:
                return [*faults, "OUT_OF_ORDER"], {}
            whole.update(line)
            size += len(line)
            rows += 1
            if at >= SCREEN_END:
                if not candles:
                    times.append(at)
            else:
                before.update(line)
                early += 1
                early_bytes += len(line)
            row = line.decode("utf-8", "replace").rstrip("\n").split(",")
            try:
                if len(row) != len(columns) or not line.endswith(b"\n"):
                    bad += 1
                elif candles:
                    bad += _bad_candle(row) or at % step != 0
                else:
                    bad += not Decimal(row[1]).is_finite()
            except InvalidOperation:
                bad += 1
            if at >= SCREEN_END:
                gaps += _gap(max(last, SCREEN_END - step), at, step)
            first, last = (at if first < 0 else first), at
    if not early or rows == early:
        return [*faults, "EMPTY: no row before 2025, or none after it"], {}
    gaps += _gap(last, UNSEEN_END, step)
    if content.hexdigest() != meta.get("content_sha256"):
        faults.append("CHANGED: its text does not match the hash in its header")
    if bad:
        faults.append(f"BAD_ROWS: {bad:,}")
    if candles and stamp(first)[:10] != FIRST_DAYS.get(coin, OTHERS_FROM):
        faults.append(f"WRONG_START: {stamp(first)}")
    if last + step < UNSEEN_END:
        faults.append(f"TOO_SHORT: ends {stamp(last)}")
    expected = (UNSEEN_END - SCREEN_END) // step
    if candles and rows - early < LEAST_SHARE * expected:
        faults.append("TOO_FEW: over 1% of the window's candles are missing")
    steps = (UNSEEN_END - SCREEN_END) // FUNDING_STEP
    blocks = {at // FUNDING_STEP for at in times}
    if not candles and len(blocks) < LEAST_SHARE * steps:
        faults.append("TOO_FEW: over 1% of the window's 8-hour steps have no funding")
    if (
        old is None
        or old.get("sha256_rows_before_2025") != before.hexdigest()
        or old.get("bytes_before_2025") != len(names) + early_bytes
    ):
        faults.append("NOT_THE_OLD_ROWS: before 2025 it differs from the old reads")
    facts = _candle_facts(gaps, expected, rows - early)
    if not candles:
        facts, more = _funding_facts(times, step)
        faults += more
    return faults, {
        "first": stamp(first),
        "last": stamp(last),
        "rows_before_2025": early,
        "rows_window": rows - early,
        **facts,
        "begin": len(top) + len(names),
        "bytes": size,
        "sha256": whole.hexdigest(),
        "sha256_rows_before_2025": before.hexdigest(),
    }


def _funding(
    folder: Path, coins: Mapping[str, Any], archive: Path | None
) -> tuple[str, dict[str, Any], list[str]]:
    """The word for the funding of all coins, what the archive says of the coins with
    payments in between, and what stops the way."""
    held = {coin: one["files"].get("funding", {}) for coin, one in coins.items()}
    if any(not file or file["faults"] for file in held.values()):
        return REFUSED, {}, []
    word, compared, problems = VERIFIED, {}, []
    for coin, file in held.items():
        if not file["rows_in_between"]:
            continue
        why = "the file cannot show that every one is there"
        if archive is not None:
            rows = window._rows(folder / file["name"], file)
            ours = [at for at in (int(row[0]) for row in rows) if at >= SCREEN_END]
            try:
                one = second.compare(archive, coin, ours, SCREEN_END, UNSEEN_END)
            except second.NotUsable as exc:
                why = f"the archive cannot be used: {exc}"
            else:
                compared[coin] = one
                more, less = one["only_in_the_archive"], one["only_in_our_file"]
                if not more and not less:
                    word = MATCHES if word == VERIFIED else word
                    continue
                why = (
                    f"{more:,} payments only in the archive, {less:,} only in our file"
                )
        word = UNVERIFIED
        problems.append(
            f"{file['name']}: {UNVERIFIED}: {file['rows_in_between']:,} payments in"
            f" between; {why}"
        )
    return word, compared, problems


def scope(word: str, compared: Collection[str]) -> list[str]:
    """What the word for the funding says, and what it does not."""
    lines = []
    if word in (VERIFIED, MATCHES):
        lines.append(
            f"{word} means that all required payment times were present. The comparison"
            " with the exchange's archive was made only for the coins listed below. The"
            " amounts of the payments were not verified independently."
        )
    others = [coin for coin in COINS if coin not in compared]
    for name, coins in (("Compared", compared), ("Not compared", others)):
        lines.append(f"{name} with the archive: {', '.join(coins) or 'none'}.")
    return lines


def check(
    data: Path,
    old_files: Path,
    commit: str,
    approval: str,
    archive: Path | None = None,
) -> dict[str, Any]:
    """Every file, and then, if each is whole, whether the read could begin and end."""
    folder, old = data / "um-futures", old_facts(old_files)
    if not folder.is_dir():
        raise ReadOnlyError("NO_FOLDER: --data holds no um-futures folder")
    coins: dict[str, Any] = {}
    problems: list[str] = []
    for coin in COINS:
        print(coin, flush=True)
        files: dict[str, Any] = {}
        wanted = [
            (f"candles_{frame}", f"{coin}_klines_{frame}.csv", "klines", frame)
            for frame in CANDLES
        ]
        names = sorted(path.name for path in folder.glob(f"{coin}_funding_*h.csv"))
        hours = names[0][:-4].rsplit("_", 1)[1] if len(names) == 1 else ""
        if hours in FUNDING_HOURS:
            wanted.append(("funding", names[0], "funding", hours))
        else:
            problems.append(
                f"{coin} funding: {len(names)} files, one of 1, 2, 4 or 8 hours needed"
            )
        for kind, name, dataset, interval in wanted:
            faults, facts = one_file(
                folder / name, coin, dataset, interval, old.get(name)
            )
            files[kind] = {"name": name, "faults": faults} | facts
            problems += [f"{name}: {fault}" for fault in faults]
        coins[coin] = {"files": files}
    if not problems:  # every row is loaded once as the read will load it
        for market in load(data, {"coins": coins}).values():
            problems += not_ready(market)
    funding, compared, more = _funding(folder, coins, archive)
    problems += more
    return {
        "study": STUDY,
        "report": REPORT,
        "label": "Names, dates, rows, gaps and hashes only: no price, no signal, no"
        " result",
        "window": [stamp(SCREEN_END), stamp(UNSEEN_END)],
        "ready": not problems,
        "funding": funding,
        "funding_archive": compared,
        "missing_or_faulty": problems,
        "coins": coins,
        "old_file_check_sha256": OLD_CHECK,
        "approval": approval,
        "code_commit": commit,
    }


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    problems = report["missing_or_faulty"]
    lines = [
        f"# `{STUDY}`: the files of the read",
        "",
        f"_{report['label']}._ Rows from each file's first one; the window is"
        f" {report['window'][0]} to {report['window'][1]} (UTC, end not included).",
        "",
        f"**Ready: {'yes' if report['ready'] else 'NO'}. {report['funding']}.** Ready"
        " means: every file is whole and matches the hash in its own header, at least 99%"
        " of the window's candles are there, every regular funding time has its payment"
        " and none lies in between that was not found in the archive too, the rows before"
        " 2025 are those of the two old reads, every formula and both BTC labels are"
        " known on the first day of 2025, and every trade that may be opened has a price"
        " for its end inside the window.",
        "",
        *(f"- {problem}" for problem in problems),
        *([""] if problems else []),
        *scope(report["funding"], report["funding_archive"]),
        "",
        "Of the window: expected are all candles, or all regular payment times of the"
        " file's own interval.",
        "",
        "| Coin | File | First | Last | Rows before 2025 | Expected | Present | Missing |"
        " Longest gap | Payments in between | sha256 of all these rows |",
        "|---|---|---|---|---:|---:|---:|---:|---|---:|---|",
    ]
    stretches = []
    for coin, held in report["coins"].items():
        for file in held["files"].values():
            start = f"| {coin} | `{file['name']}` | "
            if "rows_window" not in file:
                lines.append(start + "- | " * 9)
                continue
            between = file["rows_in_between"]
            lines.append(
                start + f"{file['first']} | {file['last']} |"
                f" {file['rows_before_2025']:,} | {file['expected_window']:,} |"
                f" {file['present_window']:,} | {file['missing_window']:,} |"
                f" {(file['longest_gaps'] or ['none'])[0]} |"
                f" {'-' if between is None else format(between, ',')} |"
                f" `{file['sha256']}` |"
            )
            stretches += [f"- {coin}: {one}" for one in file["stretches_in_between"]]
    if stretches:
        lines += ["", "**Payments in between the regular times**", "", *stretches]
    if report["funding_archive"]:
        lines += ["", "**Against the exchange's archive (times only)**", ""]
        for coin, one in report["funding_archive"].items():
            some = one["first_only_in_the_archive"] + one["first_only_in_our_file"]
            lines.append(
                f"- {coin}: {one['times']:,} payments in {len(one['files_sha256'])}"
                f" month files; {one['only_in_the_archive']:,} only there,"
                f" {one['only_in_our_file']:,} only in our file"
                + (f" (the first: {', '.join(some)})" if some else "")
            )
    lines += [
        "",
        f"- Approval: {report['approval']}",
        f"- Code commit: `{report['code_commit']}`",
        f"- Report json sha256: `{digest}`",
        "",
    ]
    return "\n".join(lines)


def read_check(path: Path, sha256: str) -> dict[str, Any]:
    """The file check whose hash was given, if it found everything ready."""
    if not path.is_file():
        raise ReadOnlyError("NO_FILE_CHECK: --stage files comes first")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ReadOnlyError("WRONG_FILE_CHECK: not the report whose sha256 was given")
    report: dict[str, Any] = json.loads(raw)
    if (
        report.get("report") != REPORT
        or report.get("ready") is not True
        or report.get("funding") not in (VERIFIED, MATCHES)
        or set(report["coins"]) != set(COINS)
        or report["window"] != [stamp(SCREEN_END), stamp(UNSEEN_END)]
        or report["old_file_check_sha256"] != OLD_CHECK
    ):
        raise ReadOnlyError("FILES_NOT_READY: not a whole file check of this window")
    for coin, held in report["coins"].items():
        if set(held["files"]) != {
            *(f"candles_{frame}" for frame in CANDLES),
            "funding",
        }:
            raise ReadOnlyError(f"WRONG_FILE_CHECK: {coin} lacks a file")
        for file in held["files"].values():
            name = file["name"]
            if not name.startswith(f"{coin}_") or Path(name).name != name:
                raise ReadOnlyError("WRONG_FILE_CHECK: a file name of another coin")
    return report


def file_hashes(report: Mapping[str, Any]) -> dict[str, str]:
    return {
        file["name"]: file["sha256"]
        for held in report["coins"].values()
        for file in held["files"].values()
    }


def counts(report: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """File name -> the window's candles, or regular payment times: expected, present and
    missing, with the longest gap; and the payments in between."""
    return {
        file["name"]: {
            "expected": file["expected_window"],
            "present": file["present_window"],
            "missing": file["missing_window"],
            "longest_gap": (file["longest_gaps"] or ["none"])[0],
            "rows_in_between": file["rows_in_between"],
        }
        for held in report["coins"].values()
        for file in held["files"].values()
    }


def still_whole(data: Path, report: Mapping[str, Any]) -> None:
    """Before the read begins: every file is there and is the one that was checked."""
    for held in report["coins"].values():
        for file in held["files"].values():
            path = data / "um-futures" / file["name"]
            if not path.is_file():
                raise ReadOnlyError(f"MISSING: {file['name']}")
            with path.open("rb") as handle:
                handle.seek(file["begin"])
                part = handle.read(file["bytes"])
            if hashlib.sha256(part).hexdigest() != file["sha256"]:
                raise ReadOnlyError(
                    f"CHANGED: {file['name']} is not the file that was checked"
                )


# ---- the two markets -------------------------------------------------------------------------


def markets_of(
    seven: Mapping[str, CoinData],
    six: Mapping[str, CoinData],
    synthetic: bool,
    **more: Any,
) -> Markets:
    """The seven design coins, and the six check coins with BTC's days for the labels."""
    if tuple(seven) != DESIGN_COINS or tuple(six) != CHECK_COINS:
        raise ReadOnlyError("NOT_THE_COINS: seven and six coins, in the text's order")
    files = more.get("files", {})
    limits = more.get("limits") or {key: limits_of(key) for key in ACCOUNTS}
    return {
        SEVEN: Market(seven, synthetic, files, limits=limits[SEVEN]),
        SIX: CheckMarket(
            six,
            synthetic,
            files,
            limits=limits[SIX],
            btc_days=seven[BTC].tapes["1d"],
        ),
    }


def load(data: Path, report: Mapping[str, Any]) -> Markets:
    """Exactly the bytes that the file check hashed."""
    made: dict[str, dict[str, CoinData]] = {}
    for key, coins in ACCOUNTS.items():
        made[key] = {}
        for coin in coins:
            rows = {
                kind: window._rows(data / "um-futures" / file["name"], file)
                for kind, file in report["coins"][coin]["files"].items()
            }
            made[key][coin] = coin_data(
                coin,
                rows["candles_15m"],
                rows["candles_1h"],
                ((int(at), Decimal(rate)) for at, rate in rows["funding"]),
                limits=limits_of(key),
            )
    return markets_of(made[SEVEN], made[SIX], False, files=file_hashes(report))


# ---- can the read begin and end? ---------------------------------------------------------------


def last_due(end: int) -> int:
    """When the last trade that the entry time admits ends by its 10-day limit."""
    now = end - end % STEP[FRAME]
    while True:
        now -= STEP[FRAME]
        entry = now + ENTRY_DELAY
        if entry + LONGEST * HOUR_MS < end and all(map(in_owner_hours, (now, entry))):
            return entry + LONGEST * HOUR_MS


def not_ready(market: Market) -> list[str]:
    """What the formulas lack on the window's first day, from rows before it alone, and
    which coin has no price for the end of its last possible trade. No value is told."""
    start, end, found = market.limits.start, market.limits.end, []
    tools = Tools(market)
    if tools.end != end:
        found.append("the candles do not reach the end of the window")
    known = market_types(market).get(start // DAY_MS - 1, ("not known",) * 2)
    for name, label in zip(("28-day direction", "wild or calm"), known, strict=True):
        if label == "not known":
            found.append(f"BTC: {name} is not known on the first day")
    for coin in market.coins:
        formula, tape = T1(coin, FRAME), market.tape(coin, FRAME)
        for index in range(min(tape.index(start), len(tape))):
            if tape.held(index):
                list(formula.candle(tape.candle(index)))
        if formula.gap is None or not formula.atr or not tools.hourly_atr(coin, start):
            found.append(f"{coin}: EMA20, EMA50 or ATR is not known on the first day")
        quarters = market.tape(coin, "15m")
        if not any(
            in_owner_hours(at) and quarters.held(quarters.index(at))
            for at in range(last_due(end), end, QUARTER)
        ):
            found.append(f"{coin}: no price to end the last possible trade")
    return found
