"""`broad-signal-study-v1`: the screen on the seven design coins before 2025.

Runs every signal of the library through one method (``broad_trades``) and keeps every
row (``broad_table``). It refuses to open a real file before the library file is
approved and pinned. The pick is made once, after part 2: with part 1 alone the
report holds the table and names no pick.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_library as library
from trading_platform_api.research.broad_data import STEP, Market, load
from trading_platform_api.research.broad_files import REPORT as FILES_REPORT
from trading_platform_api.research.broad_files import STUDY, TEXTS
from trading_platform_api.research.broad_library import Signal
from trading_platform_api.research.broad_table import (
    Bench,
    Unit,
    compact,
    luck_line,
    market_types,
    pick,
    unit,
)
from trading_platform_api.research.broad_trades import Tools, listen
from trading_platform_api.research.long_run import low_priority
from trading_platform_api.research.read_only_report import guarded, write_pair

REPORT, TABLE = "broad-signal-report", "broad-signal-table"
PARTS = {1, 2}

# How this program reads the text where the text leaves room. The library file, or a
# note on #516, may settle any of them before the first real result.
READINGS = (
    "Entry: the open of the 15m candle that starts 15 minutes after the signal candle"
    " closes. No candle there: no trade, counted.",
    "Holds between the stated ends: 1h 4, 8, 24, 48, 120 hours; 4h 8, 24, 48, 120, 240"
    " hours; 1D 1, 2, 3, 5, 10 days.",
    "ATR is the platform's Wilder ATR over 14 complete candles. The stop is measured"
    " from the market price at entry and does not move with the cost level.",
    "A stop fills at its price, or at the 15m candle's open if that is worse. Stop and"
    " target in one candle: the stop. A target never fills better than its price.",
    "The condition of an own exit is acted on 15 minutes after the candle that shows"
    " it, like an entry. An own exit without a stop of its own uses the standard stop"
    " for its longest hold.",
    "A hedged trade ends when the coin has lost, against its hedge, the standard stop"
    " distance of the coin. It is read when a 15m candle is complete and both legs end"
    " at the next open. The trade belongs to its first coin; the hedge does not occupy"
    " its own coin. M3 is not in the text's list of hedged trades.",
    "Before costs means price alone. After costs adds fee, slippage and funding; 1.5x"
    " applies to fee and slippage. Funding is charged at the 15m open of its time; one"
    " at the moment of entry is not charged, one at the moment of exit is.",
    "One seventh of the starting book per trade, not compounded. A result is booked on"
    " the day the trade ends; a trade belongs to the year of its entry.",
    "No trade is opened that cannot run its whole hold before 2025. A trade with no"
    " longest hold ends at the last close.",
    "A signal while the coin has an open trade in the same cell is counted and not"
    " traded. Long, short and both sides are three cells; the pick uses both.",
    "The owner's hours hold a signal whose candle closes from 03:00 to 17:00 UTC. A 1D"
    " candle closes at 00:00 UTC, so 1D signals are never in them.",
    "The market type is that of the last complete UTC day before the signal. Calm or"
    " wild compares BTC's daily ATR in USDT with the middle of its last 365 values;"
    " before those exist it is 'not known'.",
    "Win rate, average win and average loss are at 1x costs. The cost share of the"
    " risk is at 1x, as the platform's own cap is.",
    "4h and 1D candles that lack one of their hours are not built.",
    "The uncertainty of the score is the standard error under the stationary block"
    " bootstrap with a mean block of 10 days, reckoned exactly, not drawn.",
    "Best hold means the highest score on trades that ended before the test year; the"
    " own exit is one of the choices.",
    "A rare unit needs above zero in 3 of 5 years in place of every test year; the"
    " other conditions stay, over 2020-07 to 2024-12.",
    "Not tradable by hand: the unit's owner's-hours trades sum to zero or less.",
)


def run(
    market: Market,
    signals: Sequence[Signal],
    library_file: Path = library.LIBRARY_FILE,
    say: Callable[[str], None] = lambda text: None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The whole table, and the figures beside it."""
    library.require_for(market, signals, library_file)
    codes = [signal.code for signal in signals]
    if len(set(codes)) != len(codes):
        raise library.ReadOnlyError("LIBRARY: two signals share a code")
    whole = {signal.part for signal in signals} >= PARTS
    tools, types = Tools(market), market_types(market)
    rows: list[dict[str, Any]] = []
    daily_series: list[Sequence[int]] = []
    units: list[Unit] = []
    for timeframe in STEP:
        heard = listen(market, signals, timeframe)
        for signal in signals:
            if timeframe not in signal.timeframes:
                continue
            started = time.monotonic()
            bench = Bench(tools, signal, timeframe, heard.pop(signal.code))
            for row, days in bench.rows(types):
                rows.append(row)
                daily_series.append(compact(days))
            if whole:
                units.append(unit(bench))
            say(f"{signal.code} {timeframe}: {time.monotonic() - started:.0f} s")
    beside: dict[str, Any] = {
        "rows": len(rows),
        "luck": luck_line(daily_series),
        "pick": None,
    }
    if whole:
        beside["pick"] = pick(units)[1]
    return rows, beside


COLUMNS = (
    "signal",
    "timeframe",
    "side",
    "hold",
    "stop",
    "hours",
    "comparison",
    "signals",
    "trades",
    "days_with_a_signal",
    "win_rate",
    "average_win",
    "average_loss",
    "before_costs",
    "after_costs_1x",
    "after_costs_1_5x",
    "drawdown_1x",
    "drawdown_1_5x",
    "cost_share_of_risk",
    "trades_within_cost_cap",
    "score_1_5x",
)


def table_files(rows: Sequence[Mapping[str, Any]]) -> dict[str, bytes]:
    """The rows alone, and each row again by coin, year and market type."""
    main, split = io.StringIO(newline=""), io.StringIO(newline="")
    one = csv.DictWriter(main, COLUMNS, extrasaction="ignore", lineterminator="\n")
    two = csv.DictWriter(
        split, ("by", *COLUMNS[:-1]), extrasaction="ignore", lineterminator="\n"
    )
    one.writeheader()
    two.writeheader()
    for row in rows:
        one.writerow(row)
        same = {name: row[name] for name in COLUMNS[:7]}
        for name, figures in row["by"].items():
            two.writerow({"by": name} | same | figures)
    return {
        f"{TABLE}.csv": main.getvalue().encode(),
        f"{TABLE}-by-coin-year-market.csv": split.getvalue().encode(),
    }


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    luck = report["luck"]
    lines = [
        f"# `{STUDY}`: every result, seven design coins, 2020-07 to 2024-12",
        "",
        f"_{report['label']}_",
        "",
        f"- **Rows:** {report['rows']:,}, good and bad, in `{TABLE}.csv`.",
        "- **The best of them by luck alone:** if no row were worth anything, the best"
        f" score of {luck['rows']:,} rows would be about"
        f" {luck.get('best_score_by_luck_median', 'n/a')}, and"
        f" {luck.get('best_score_by_luck_1_in_20', 'n/a')} or more one time in 20.",
        "",
    ]
    if report["pick"] is None:
        lines += ["**No pick.** It is made once, after part 2.", ""]
    else:
        lines += [
            "| Signal | Timeframe | Score | Rare | Holds | Trades | Picked | Why not |",
            "|---|---|---:|---|---|---:|---|---|",
        ]
        for one in report["pick"]:
            holds = ", ".join(f"{y}: {h}" for y, h in one["holds"].items())
            picked = "**yes**" if one["picked"] else "no"
            if one["picked"] and not one["tradable_by_hand"]:
                picked += ", not tradable by hand"
            lines.append(
                f"| {one['signal']} | {one['timeframe']} | {one['score'] or '-'} | "
                f"{'yes' if one['rare'] else 'no'} | {holds} | {one['trades']:,} | "
                f"{picked} | {'; '.join(one['why_not']) or '-'} |"
            )
        lines.append("")
    lines += ["**How the text was read:**", ""]
    lines += [f"- {reading}" for reading in report["readings"]]
    lines += ["", "**Hashes (sha256):**", ""]
    lines += [f"- `{name}`: `{sha}`" for name, sha in report["tables"].items()]
    lines += [
        f"- Library file: `{report['library_sha256']}`",
        f"- Report json: `{digest}`",
        f"- Code commit: `{report['code_commit']}`",
        "",
    ]
    return "\n".join(lines)


def write(
    out: Path,
    market: Market,
    signals: Sequence[Signal],
    rows: Sequence[Mapping[str, Any]],
    beside: Mapping[str, Any],
    commit: str,
) -> str:
    """The tables, then the report that names their hashes."""
    tables = table_files(rows)
    out.mkdir(parents=True, exist_ok=True)
    for name, data in tables.items():
        (out / name).write_bytes(data)
    report = {
        "study": STUDY,
        "label": "SYNTHETIC DATA: no result about any market"
        if market.synthetic
        else "Screened data. Nothing here is called good: only the unseen test says"
        " anything",
        "texts": {name: {"at": at, "sha256": sha} for name, (at, sha) in TEXTS.items()},
        "library_sha256": library.LIBRARY_SHA256,
        "signals": {
            signal.code: {
                "name": signal.name,
                "part": signal.part,
                "comparison": signal.comparison,
                "seen": signal.seen,
            }
            for signal in signals
        },
        "code_commit": commit,
        "files": dict(market.files),
        "tables": {name: hashlib.sha256(b).hexdigest() for name, b in tables.items()},
        "readings": READINGS,
        "not_traded": [
            {name: row[name] for name in COLUMNS[:6]} | {"why": row["not_traded"]}
            for row in rows
        ],
        **beside,
    }
    return write_pair(out, REPORT, json.loads(json.dumps(report)), to_markdown)[1]


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "broad-study",
        help=f"{STUDY} (#516): the screen on the seven design coins before 2025."
        " Refuses until the library file is approved and pinned.",
    )
    command.add_argument("--data", type=Path, default=Path("research-data/futures"))
    out = Path(f"research-output/{STUDY}")
    command.add_argument("--files", type=Path, default=out / f"{FILES_REPORT}.json")
    command.add_argument(
        "--files-sha256", required=True, help="Of the file check's json, as posted"
    )
    command.add_argument("--library", type=Path, default=library.LIBRARY_FILE)
    command.add_argument("--out", type=Path, default=out)


def run_command(args: Any) -> int:
    def work(commit: str) -> None:
        library.require(args.library)  # before any data file is touched
        low_priority()
        started = time.monotonic()
        market = load(args.data, args.files, args.files_sha256)
        print(f"files read: {time.monotonic() - started:.0f} s", flush=True)

        def say(text: str) -> None:
            print(text, flush=True)

        rows, beside = run(market, library.LIBRARY, args.library, say)
        write(args.out, market, library.LIBRARY, rows, beside, commit)
        sys.stdout.write(
            f"{len(rows):,} rows in {time.monotonic() - started:.0f} s. Wrote"
            f" {REPORT}.md, {REPORT}.json and two tables in the output folder.\n"
        )

    return guarded(work, (args.data, args.files, args.library, args.out))
