"""`broad-signal-study-v1`, the sealed read: its files and its candles.

The window is 2025-01-01 to 2026-11-30, for all 13 coins, with one month before it to
warm up. The file check shows names, dates, rows, gaps and hashes, never a price. The
loader reads exactly the bytes that the check hashed. It is called by ``broad_sealed``
alone, after the freeze record; the screen keeps its own limits (``broad_data.SCREEN``).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Mapping
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from trading_platform_api.research.broad_data import Limits, Market, coin_data
from trading_platform_api.research.broad_files import (
    CANDLES,
    CHECK_COINS,
    DESIGN_COINS,
    FUNDING_COLUMNS,
    LEAST_SHARE,
    LISTED_GAPS,
    SCREEN_END,
    STUDY,
    UNSEEN_END,
    _bad_candle,
    _header,
    ms,
    stamp,
)
from trading_platform_api.research.candles import CSV_HEADER, CSV_HEADER_TAKER
from trading_platform_api.research.futures_data import HOUR_MS, interval_ms
from trading_platform_api.research.read_only_report import ReadOnlyError

COINS = (*DESIGN_COINS, *CHECK_COINS)
WINDOW = Limits(COINS, SCREEN_END, UNSEEN_END)
WARM_UP = ms("2024-12-01")  # the first row that is opened, for every coin
REPORT = "broad-sealed-files"


def window_file(
    path: Path, coin: str, dataset: str, interval: str
) -> tuple[list[str], dict[str, Any]]:
    """One file's rows from ``WARM_UP`` to the window's end: what is wrong with them,
    and where they stand. Of any other row only the time is looked at."""
    if not path.is_file():
        return ["MISSING"], {}
    candles = dataset == "klines"
    step = interval_ms(interval) if candles else int(interval[:-1]) * HOUR_MS
    faults: list[str] = []
    part = hashlib.sha256()
    begin = size = rows = warm = bad = 0
    first = last = -1
    gaps: list[tuple[int, int]] = []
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
        begin = len(top) + len(names)
        for line in handle:
            try:
                at = int(line.split(b",", 1)[0])
            except ValueError:
                return [*faults, "BAD_ROWS: a row without a time"], {}
            if at < WARM_UP:
                if size:
                    return [*faults, "OUT_OF_ORDER"], {}
                begin += len(line)
                continue
            if at >= UNSEEN_END:
                break
            part.update(line)
            size += len(line)
            rows += 1
            warm += at < SCREEN_END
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
            if at <= last:
                return [*faults, "OUT_OF_ORDER"], {}
            if last >= 0 and at - last > step:
                gaps.append((last, at - last))
            first, last = (at if first < 0 else first), at
    if not rows:
        return [*faults, "EMPTY: no row in the window"], {}
    if bad:
        faults.append(f"BAD_ROWS: {bad:,}")
    # A settlement may stand up to one step after the start and before the end.
    if first > WARM_UP + (0 if candles else step):
        faults.append(f"STARTS_LATE: {stamp(first)}")
    if last + step < UNSEEN_END:
        faults.append(f"TOO_SHORT: ends {stamp(last)}")
    if candles and rows < LEAST_SHARE * ((UNSEEN_END - WARM_UP) // step):
        faults.append("TOO_FEW: over 1% of the candles are missing")
    longest = sorted(gaps, key=lambda gap: (-gap[1], gap[0]))[:LISTED_GAPS]
    return faults, {
        "columns": len(columns),
        "first": stamp(first),
        "last": stamp(last),
        "rows_warm_up": warm,
        "rows_window": rows - warm,
        "gaps": len(gaps),
        "missing_candles": sum(long // step - 1 for _, long in gaps)
        if candles
        else None,
        "longest_gaps": [
            f"after {stamp(at)}: {long // HOUR_MS} hours"
            if not candles
            else f"after {stamp(at)}: {long // step - 1} candles"
            for at, long in longest
        ],
        "begin": begin,
        "bytes": size,
        "sha256": part.hexdigest(),
    }


def check(data: Path, commit: str) -> dict[str, Any]:
    folder = data / "um-futures"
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
            faults, facts = window_file(folder / name, coin, dataset, interval)
            files[kind] = {"name": name, "faults": faults} | facts
            problems += [f"{name}: {fault}" for fault in faults]
        coins[coin] = {
            "role": "design" if coin in DESIGN_COINS else "check",
            "files": files,
        }
    return {
        "study": STUDY,
        "report": REPORT,
        "label": "Names, dates, rows, gaps and hashes only: no price, no result",
        "warm_up_from": stamp(WARM_UP),
        "window": [stamp(SCREEN_END), stamp(UNSEEN_END)],
        "ready": not problems,
        "missing_or_faulty": problems,
        "coins": coins,
        "code_commit": commit,
    }


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    problems = report["missing_or_faulty"]
    lines = [
        f"# `{STUDY}`: the files of the sealed read",
        "",
        f"_{report['label']}._ Warm-up from {report['warm_up_from']}, window"
        f" {report['window'][0]} to {report['window'][1]} (UTC, end not included).",
        "",
        f"**Ready: {'yes' if report['ready'] else 'NO'}.**",
        "",
        *(f"- {problem}" for problem in problems),
        *([""] if problems else []),
        "| Coin | Role | File | First | Last | Warm-up rows | Window rows | Gaps |"
        " Missing candles | sha256 of these rows |",
        "|---|---|---|---|---|---:|---:|---:|---:|---|",
    ]
    for coin, held in report["coins"].items():
        for file in held["files"].values():
            start = f"| {coin} | {held['role']} | `{file['name']}` | "
            if "rows_window" not in file:
                lines.append(start + "- | - | - | - | - | - | - |")
                continue
            missing = file["missing_candles"]
            lines.append(
                start + f"{file['first']} | {file['last']} | {file['rows_warm_up']:,} |"
                f" {file['rows_window']:,} | {file['gaps']:,} |"
                f" {'-' if missing is None else format(missing, ',')} |"
                f" `{file['sha256']}` |"
            )
    lines += [
        "",
        f"- Code commit: `{report['code_commit']}`",
        f"- Report json sha256: `{digest}`",
        "",
    ]
    return "\n".join(lines)


def read_check(path: Path, sha256: str) -> dict[str, Any]:
    """The file check whose hash was given, if it found every file ready."""
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ReadOnlyError("WRONG_FILE_CHECK: not the report whose sha256 was given")
    report: dict[str, Any] = json.loads(raw)
    if (
        report.get("report") != REPORT
        or not report.get("ready")
        or set(report["coins"]) != set(COINS)
        or report["warm_up_from"] != stamp(WARM_UP)
        or report["window"] != [stamp(SCREEN_END), stamp(UNSEEN_END)]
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


def _rows(path: Path, facts: Mapping[str, Any]) -> Iterator[list[str]]:
    """Exactly the bytes the file check hashed, and no byte after them."""
    with path.open("rb") as handle:
        handle.seek(facts["begin"])
        part = handle.read(facts["bytes"])
    if hashlib.sha256(part).hexdigest() != facts["sha256"]:
        raise ReadOnlyError(f"CHANGED: {path.name} is not the file that was checked")
    start = 0
    while start < len(part):
        end = part.index(b"\n", start)
        yield part[start:end].decode().split(",")
        start = end + 1


def load(data: Path, report: Mapping[str, Any]) -> Market:
    """The 13 coins. Only ``broad_sealed`` calls it, after the freeze record."""
    coins = {}
    for coin in COINS:
        rows = {
            kind: _rows(data / "um-futures" / file["name"], file)
            for kind, file in report["coins"][coin]["files"].items()
        }
        coins[coin] = coin_data(
            coin,
            rows["candles_15m"],
            rows["candles_1h"],
            ((int(at), Decimal(rate)) for at, rate in rows["funding"]),
            limits=WINDOW,
        )
    return Market(coins, False, file_hashes(report), limits=WINDOW)
