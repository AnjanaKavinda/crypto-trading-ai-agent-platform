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
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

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
FIRST_DAYS = {"DOTUSDT": "2020-08-22", "AVAXUSDT": "2020-09-23"}
OTHERS_FROM = "2020-06-01"
REPORT = "t1-new-years-files"
# The file check that both old reads of T1 used: only its hashes of the rows before 2025
# are taken from it.
OLD_CHECK = "6aad24169a4293a8a6bf5568bb374c659e20effd8c1e71d310da3b01fe891d00"  # pragma: allowlist secret
FUNDING_STEP = 8 * HOUR_MS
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
    gaps: list[tuple[int, int]] = []
    slots: set[int] = set()  # the 8-hour steps of the window with a funding row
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
                slots.add(at // FUNDING_STEP)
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
            if last >= 0 and at - last > step and at >= SCREEN_END:
                gaps.append((last, at - last))
            first, last = (at if first < 0 else first), at
    if not early or rows == early:
        return [*faults, "EMPTY: no row before 2025, or none after it"], {}
    if content.hexdigest() != meta.get("content_sha256"):
        faults.append("CHANGED: its text does not match the hash in its header")
    if bad:
        faults.append(f"BAD_ROWS: {bad:,}")
    if candles and stamp(first)[:10] != FIRST_DAYS.get(coin, OTHERS_FROM):
        faults.append(f"WRONG_START: {stamp(first)}")
    if last + step < UNSEEN_END:
        faults.append(f"TOO_SHORT: ends {stamp(last)}")
    if candles and rows - early < LEAST_SHARE * ((UNSEEN_END - SCREEN_END) // step):
        faults.append("TOO_FEW: over 1% of the window's candles are missing")
    steps = (UNSEEN_END - SCREEN_END) // FUNDING_STEP
    if not candles and len(slots) < LEAST_SHARE * steps:
        faults.append("TOO_FEW: over 1% of the window's 8-hour steps have no funding")
    if (
        old is None
        or old.get("sha256_rows_before_2025") != before.hexdigest()
        or old.get("bytes_before_2025") != len(names) + early_bytes
    ):
        faults.append("NOT_THE_OLD_ROWS: before 2025 it differs from the old reads")
    longest = sorted(gaps, key=lambda gap: (-gap[1], gap[0]))[:LISTED_GAPS]
    empty = None if candles else steps - len(slots)
    return faults, {
        "first": stamp(first),
        "last": stamp(last),
        "rows_before_2025": early,
        "rows_window": rows - early,
        "gaps_window": len(gaps),
        "missing_candles_window": sum(long // step - 1 for _, long in gaps)
        if candles
        else None,
        "steps_without_funding_window": empty,
        "longest_gaps": [
            f"after {stamp(at)}: "
            + (f"{long // step - 1} candles" if candles else f"{long // HOUR_MS} hours")
            for at, long in longest
        ],
        "begin": len(top) + len(names),
        "bytes": size,
        "sha256": whole.hexdigest(),
        "sha256_rows_before_2025": before.hexdigest(),
    }


def check(data: Path, old_files: Path, commit: str, approval: str) -> dict[str, Any]:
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
        if hours[:-1].isdigit() and int(hours[:-1]):
            wanted.append(("funding", names[0], "funding", hours))
        else:
            problems.append(f"{coin} funding: {len(names)} usable files, one needed")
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
    return {
        "study": STUDY,
        "report": REPORT,
        "label": "Names, dates, rows, gaps and hashes only: no price, no signal, no"
        " result",
        "window": [stamp(SCREEN_END), stamp(UNSEEN_END)],
        "ready": not problems,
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
        f"**Ready: {'yes' if report['ready'] else 'NO'}.** Ready means: every file is"
        " whole and matches the hash in its own header, at least 99% of the window's candles"
        " and funding steps are there, the rows before 2025 are those of the two old reads, every formula and"
        " both BTC labels are known on the first day of 2025, and every trade that may"
        " be opened has a price for its end inside the window.",
        "",
        *(f"- {problem}" for problem in problems),
        *([""] if problems else []),
        "| Coin | File | First | Last | Rows before 2025 | Window rows | Gaps in the"
        " window | Missing there: candles, or 8-hour steps of funding | sha256 of all these rows |",
        "|---|---|---|---|---:|---:|---:|---:|---|",
    ]
    for coin, held in report["coins"].items():
        for file in held["files"].values():
            start = f"| {coin} | `{file['name']}` | "
            if "rows_window" not in file:
                lines.append(start + "- | - | - | - | - | - | - |")
                continue
            missing = file["missing_candles_window"]
            if missing is None:
                missing = file["steps_without_funding_window"]
            lines.append(
                start + f"{file['first']} | {file['last']} |"
                f" {file['rows_before_2025']:,} | {file['rows_window']:,} |"
                f" {file['gaps_window']:,} |"
                f" {missing:,} |"
                f" `{file['sha256']}` |"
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


def missing_rows(report: Mapping[str, Any]) -> dict[str, int]:
    """File name -> its missing candles, or 8-hour steps without funding, in the window."""
    return {
        file["name"]: file["steps_without_funding_window"]
        if kind == "funding"
        else file["missing_candles_window"]
        for held in report["coins"].values()
        for kind, file in held["files"].items()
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
