"""`broad-signal-study-v1`, step 0: which files are held, and are they whole?

Reads the 15m and 1h candles and the funding file of the 13 coins, in the folder
IF1 uses. It writes nothing there, downloads nothing, and shows dates, counts and
hashes only: no price, volume, rate, signal or result.

**The hash the screen will use** covers the column line and the rows before
2025-01-01 only, with the number of bytes they take. So the screen can later read
exactly those bytes, check them, and never open a row from 2025 on. The first line
is left out because every refresh writes a new time into it.
"""

from __future__ import annotations

import hashlib
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from trading_platform_api.research.candles import CSV_HEADER, CSV_HEADER_TAKER
from trading_platform_api.research.futures_data import (
    HOUR_MS,
    RESEARCH_PERP_SYMBOLS,
    SYMBOLS,
    interval_ms,
)
from trading_platform_api.research.long_run import low_priority
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)

STUDY = "broad-signal-study-v1"
TEXTS = {
    "broad-signal-study-v1-prereg.md": (
        "issuecomment-8112502059",
        "0a0028e3ede8234c889eb24b7d774871e820b6c944a5bce2bb718d17f4e9b877",  # pragma: allowlist secret
    ),
    "broad-signal-study-v1-approval.md": (
        "issuecomment-8112564768",
        "1f5fa1617d50b5c715eaedd92b7335bdd1c21ca18c3945b491984deee536679b",  # pragma: allowlist secret
    ),
}

# Rules v3: ADA is the seventh design coin; the other six are the check coins.
DESIGN_COINS = (*SYMBOLS, "DOGEUSDT", "ADAUSDT")
CHECK_COINS = tuple(coin for coin in RESEARCH_PERP_SYMBOLS if coin not in DESIGN_COINS)
CANDLES = ("15m", "1h")
FUNDING_COLUMNS = ("funding_time_ms", "funding_rate")


def ms(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


def stamp(at: int) -> str:
    return datetime.fromtimestamp(at / 1000, UTC).strftime("%Y-%m-%d %H:%M")


WARM_UP_FROM = ms("2020-06-01")
SCREEN_END = ms("2025-01-01")  # the screen opens no row from here on
UNSEEN_END = ms("2026-12-01")
# A design coin must have candles before 2021, so that a year of them comes before the
# first test year, and nearly every row from its first one to the end of 2024.
LATEST_START = ms("2021-01-01")
LEAST_SHARE = Decimal("0.99")
REPORT = "broad-signal-files"
LISTED_GAPS = 20


@dataclass
class Held:
    """What one file holds. ``faults`` stop its use; ``notes`` do not."""

    name: str
    faults: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    times: list[int] = field(default_factory=list)


def _header(line: bytes) -> dict[str, str]:
    parts = line.decode("utf-8").removeprefix("# ").split()
    return dict(part.split("=", 1) for part in parts if "=" in part)


def too_few(first: int, rows: int, step: int) -> str | None:
    """Why a design coin's file cannot carry the screen: it asks what lies before
    2025, not how long the file is."""
    if not rows:
        return "NOTHING_BEFORE_2025"
    if first >= LATEST_START:
        return f"TOO_FEW_BEFORE_2025: {rows:,} rows, the first at {stamp(first)}"
    if rows < LEAST_SHARE * ((SCREEN_END - first) // step):
        return f"TOO_FEW_BEFORE_2025: {rows:,} rows, over 1% are missing"
    return None


def _bad_candle(row: list[str]) -> bool:
    """Not a usable candle. The numbers are only tested, never shown."""
    opened, high, low, close, volume = (Decimal(value) for value in row[1:6])
    taker = [Decimal(value) for value in row[7:]]
    return not (
        all(value.is_finite() for value in (opened, high, low, close, volume, *taker))
        and 0 < low <= min(opened, close)
        and high >= max(opened, close)
        and volume >= 0
        and all(value >= 0 for value in taker)
        and (not taker or taker[0] <= volume)
    )


def read_file(path: Path, coin: str, dataset: str, interval: str) -> Held:
    """One pass, one line in memory at a time."""
    held = Held(path.name)
    if not path.is_file():
        held.faults.append("MISSING")
        return held
    candles = dataset == "klines"
    step = interval_ms(interval) if candles else int(interval[:-1]) * HOUR_MS
    whole, content, screen = hashlib.sha256(), hashlib.sha256(), hashlib.sha256()
    rows = screen_rows = screen_bytes = bad = zero = early = unordered = 0
    gaps: list[tuple[int, int]] = []
    first = last = -1
    with path.open("rb") as handle:
        top, columns_line = handle.readline(), handle.readline()
        whole.update(top + columns_line)
        try:
            meta = _header(top)
            columns = tuple(columns_line.decode("utf-8").rstrip("\n").split(","))
        except UnicodeDecodeError:
            meta, columns = {}, ()
        stated = {
            "venue": "BINANCE-USDM",
            "symbol": coin,
            "dataset": dataset,
            "interval": interval,
        }
        if any(meta.get(key) != value for key, value in stated.items()):
            held.faults.append("WRONG_HEADER: not the file its name says")
        if columns not in (
            (CSV_HEADER, CSV_HEADER_TAKER) if candles else (FUNDING_COLUMNS,)
        ):
            held.faults.append("WRONG_COLUMNS")
            return held
        content.update(top.rsplit(b" content_sha256=", 1)[0] + b"\n" + columns_line)
        screen.update(columns_line)
        screen_bytes += len(columns_line)
        for line in handle:
            whole.update(line)
            content.update(line)
            rows += 1
            row = line.decode("utf-8", "replace").rstrip("\n").split(",")
            try:
                at = int(row[0])
                if len(row) != len(columns):
                    raise ValueError
                if candles:
                    early += int(row[6]) < at + step - 1
                    zero += Decimal(row[5]) == 0
                    bad += _bad_candle(row) or int(row[6]) > at + step - 1
                else:
                    bad += not Decimal(row[1]).is_finite()
            except (ValueError, InvalidOperation):
                bad += 1
                continue
            if at <= last:
                unordered += 1
                continue
            if candles:
                if at % step:
                    bad += 1
                elif last >= 0 and at > last + step:
                    gaps.append((last + step, (at - last) // step - 1))
            elif last >= 0 and at - last > step:
                gaps.append((last, at - last))
            first, last = (at if first < 0 else first), at
            held.times.append(at)
            if at < SCREEN_END:
                screen.update(line)
                screen_bytes += len(line)
                screen_rows += 1
    if not held.times:
        held.faults.append("EMPTY")
        return held
    if content.hexdigest() != meta.get("content_sha256"):
        held.faults.append("CHANGED: its text does not match the hash in its header")
    if bad:
        held.faults.append(f"BAD_ROWS: {bad:,}")
    if unordered:
        held.faults.append(f"OUT_OF_ORDER: {unordered:,} rows")
    if last + step < SCREEN_END:
        held.faults.append(f"TOO_SHORT: ends {stamp(last)}, before 2025")
    elif last + step < UNSEEN_END:
        held.notes.append(f"ends {stamp(last)}, before the end of the unseen window")
    if coin in DESIGN_COINS and (few := too_few(first, screen_rows, step)):
        held.faults.append(few)
    if first > WARM_UP_FROM + (0 if candles else step):
        held.notes.append(f"starts {stamp(first)}, after 2020-06-01")
    if zero:
        held.notes.append(f"{zero:,} candles without volume")
    if early:
        held.notes.append(f"{early:,} candles closed early by the exchange")
    if candles and columns == CSV_HEADER:
        held.notes.append("no taker-buy column")
    held.facts = {
        "interval": interval,
        "first": stamp(first),
        "last": stamp(last),
        "rows": rows,
        "rows_before_2025": screen_rows,
        "taker_buy": columns == CSV_HEADER_TAKER if candles else None,
        "gaps_before_2025": _gaps(gaps, candles, before=True),
        "gaps_from_2025": _gaps(gaps, candles, before=False),
        "sha256": whole.hexdigest(),
        "sha256_rows_before_2025": screen.hexdigest(),
        "bytes_before_2025": screen_bytes,
    }
    return held


def _gaps(
    gaps: list[tuple[int, int]], candles: bool, *, before: bool
) -> dict[str, Any]:
    chosen = [(at, size) for at, size in gaps if (at < SCREEN_END) is before]
    unit = "missing candles" if candles else "hours between two settlements"
    return {
        "count": len(chosen),
        "missing_candles": sum(size for _, size in chosen) if candles else None,
        "longest_first": [
            f"{stamp(at)}: {size if candles else size // HOUR_MS} {unit}"
            for at, size in sorted(chosen, key=lambda gap: (-gap[1], gap[0]))
        ][:LISTED_GAPS],
    }


def read_coin(folder: Path, coin: str) -> dict[str, Held]:
    found = {
        f"candles_{interval}": read_file(
            folder / f"{coin}_klines_{interval}.csv", coin, "klines", interval
        )
        for interval in CANDLES
    }
    names = sorted(folder.glob(f"{coin}_funding_*h.csv"))
    if len(names) == 1:
        hours = names[0].stem.rsplit("_", 1)[1]
        if hours[:-1].isdigit() and int(hours[:-1]):
            found["funding"] = read_file(names[0], coin, "funding", hours)
        else:
            found["funding"] = Held(names[0].name, ["WRONG_NAME"])
    else:
        found["funding"] = Held(
            f"{coin}_funding_<N>h.csv",
            [f"SEVERAL: {len(names)} funding files"] if names else ["MISSING"],
        )
    funding, quarter = found["funding"], found["candles_15m"]
    if funding.times and quarter.times:
        # Funding is charged at the price of the 15m candle that opens then.
        held = set(quarter.times)
        without = [at for at in funding.times if at >= quarter.times[0]]
        without = [at for at in without if at not in held and at < SCREEN_END]
        if without:
            funding.notes.append(
                f"{len(without):,} settlements before 2025 without a 15m candle,"
                f" the first {stamp(without[0])}"
            )
    for file in found.values():
        file.times = []  # not needed again: keeps the memory small
    return found


def check(data: Path, commit: str) -> dict[str, Any]:
    folder = data / "um-futures"
    if not folder.is_dir():
        raise ReadOnlyError("NO_FOLDER: --data holds no um-futures folder")
    coins: dict[str, Any] = {}
    problems: list[str] = []
    for coin in (*DESIGN_COINS, *CHECK_COINS):
        role = "design" if coin in DESIGN_COINS else "check"
        print(f"{coin} ({role} coin)", flush=True)
        files = read_coin(folder, coin)
        coins[coin] = {
            "role": role,
            "files": {
                kind: {"name": file.name, "faults": file.faults, "notes": file.notes}
                | file.facts
                for kind, file in files.items()
            },
        }
        problems += [
            f"{role} coin, {file.name}: {fault}"
            for file in files.values()
            for fault in file.faults
        ]
    return {
        "study": STUDY,
        "label": "Files only: dates, counts and hashes. No price, signal or result.",
        "texts": {name: {"at": at, "sha256": sha} for name, (at, sha) in TEXTS.items()},
        "code_commit": commit,
        "coins": coins,
        "missing_or_faulty": problems,
        "part_1_files_ready": not any(p.startswith("design") for p in problems),
    }


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    problems = report["missing_or_faulty"]
    ready = "yes" if report["part_1_files_ready"] else "NO"
    lines = [
        f"# `{STUDY}`: the files held",
        "",
        f"_{report['label']}_",
        "",
        f"**All files of the seven design coins present, whole, and with enough rows"
        f" before 2025: {ready}.**",
        "",
        "**Missing or faulty, all 13 coins:**" + ("" if problems else " none."),
        "",
        *(f"- {problem}" for problem in problems),
        "",
        "| Coin | Role | File | First | Last | Rows | Before 2025 | Taker-buy | "
        "Gaps before 2025 | Gaps from 2025 | Notes |",
        "|---|---|---|---|---|---:|---:|---|---:|---:|---|",
    ]
    for coin, held in report["coins"].items():
        for file in held["files"].values():
            start = f"| {coin} | {held['role']} | `{file['name']}` | "
            notes = "; ".join([*file["faults"], *file["notes"]]) or "-"
            if "rows" not in file:
                lines.append(start + f"- | - | - | - | - | - | - | {notes} |")
                continue
            taker = {True: "yes", False: "NO", None: "-"}[file["taker_buy"]]
            lines.append(
                start + f"{file['first']} | {file['last']} | {file['rows']:,} | "
                f"{file['rows_before_2025']:,} | {taker} | "
                f"{_cell(file['gaps_before_2025'])} | {_cell(file['gaps_from_2025'])} | "
                f"{notes} |"
            )
    lines += [
        "",
        "Times are UTC. Gaps: number of gaps, and candles missing in all of them. "
        f"The json lists the {LISTED_GAPS} longest of each file, and every hash.",
        "",
        f"- Code commit: `{report['code_commit']}`",
        f"- Report json sha256: `{digest}`",
        "",
    ]
    return "\n".join(lines)


def _cell(gaps: Mapping[str, Any]) -> str:
    missing = gaps["missing_candles"]
    return f"{gaps['count']:,}" + (f" ({missing:,})" if missing else "")


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "broad-files",
        help=f"{STUDY} (#516): which candle and funding files are held, with dates,"
        " gaps and hashes. Reads only; shows no price.",
    )
    command.add_argument("--data", type=Path, default=Path("research-data/futures"))
    command.add_argument("--out", type=Path, default=Path(f"research-output/{STUDY}"))


def run_command(args: Any) -> int:
    """Exit 0: every file is there and whole. 1: see the list. 2: refused."""
    problems: list[str] = []

    def work(commit: str) -> None:
        low_priority()
        report = check(args.data, commit)
        problems.extend(report["missing_or_faulty"])
        _, text = write_pair(args.out, REPORT, report, to_markdown)
        # A Windows console may not know every character of the table.
        sys.stdout.write(text.encode("ascii", "replace").decode() + "\n")
        print(f"wrote {REPORT}.json and {REPORT}.md in the output folder")

    return guarded(work, (args.data, args.out)) or int(bool(problems))
