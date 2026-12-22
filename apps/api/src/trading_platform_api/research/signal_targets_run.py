"""``practice-signal-targets-v1``: the stages and their reports.

``fetch`` -> ``counts`` -> ``development`` -> ``freeze`` -> ``sealed``, each a
separate command, each refusing to start unless the one before it is on disk
and matches (same data, same protocol text; the sealed test also the same code
commit as the freeze, and the sha256 that was posted). Rules and measures are
in ``signal_targets``; this module only orders the work and writes reports.

What each stage may read:

- ``counts`` builds v1's signal list for both windows and keeps, per signal,
  only whether and where it was entered. No exit and no R is kept or reported.
- ``development`` opens no candle from 2025-01-01 on.
- ``sealed`` writes its marker before it reads an outcome, and never starts
  again once that marker exists.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from trading_platform_api.practice_signals import rules
from trading_platform_api.research import signal_targets as st
from trading_platform_api.research.signal_targets import (
    Signal,
    TargetsError,
    Unavailable,
    Walk,
)

PREFIX = "signal-targets"
GAPS_SHOWN = 40  # gaps listed per coin and interval in the .md; all are in the .json
GAP_REASONS = ("CANDLE_MISSING", "GAP_IN_HISTORY")
FAILED_REASONS = ("FAILED_ROW_CANDLE", "FAILED_ROW_IN_HISTORY")
MARKER = f"{PREFIX}-sealed.started"
Say = Callable[[str], None]
Number = Decimal | None


def quiet(_: str) -> None:
    return None


# ---- files --------------------------------------------------------------------------


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, document: Mapping[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, indent=1, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    return hashlib.sha256(text.encode()).hexdigest()


def read_json(path: Path, what: str) -> dict[str, Any]:
    try:
        found = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise TargetsError(f"{what} is not on disk or not readable: {exc}") from None
    if not isinstance(found, dict):
        raise TargetsError(f"{what} is not a JSON object")
    return found


def write_report(out: Path, stage: str, report: dict[str, Any], text: str) -> str:
    digest = write_json(out / f"{PREFIX}-{stage}.json", report)
    (out / f"{PREFIX}-{stage}.md").write_text(text, encoding="utf-8", newline="\n")
    return digest


def header(stage: str, commit: str, manifest: Mapping[str, str]) -> dict[str, Any]:
    return {
        "study": st.STUDY_ID,
        "label": st.LABEL,
        "stage": stage,
        "code_commit": commit,
        "protocol_sha256": st.PROTOCOL_SHA256,
        "pre_registration": st.PREREG,
        "owner_answer": st.OWNER_ANSWER,
        "manifest_sha256": st.manifest_sha256(manifest),
    }


def earlier(out: Path, stage: str, manifest: Mapping[str, str]) -> dict[str, Any]:
    """An earlier stage's report, made from the same data and protocol text."""
    report = read_json(out / f"{PREFIX}-{stage}.json", f"the {stage} report")
    if report.get("protocol_sha256") != st.PROTOCOL_SHA256:
        raise TargetsError(f"the {stage} report was made under another protocol text")
    if report.get("manifest_sha256") != st.manifest_sha256(manifest):
        raise TargetsError(f"the {stage} report was made from other data files")
    if report.get("status") != "OK":
        raise TargetsError(f"the {stage} stage ended {report.get('status')}: stop")
    return report


# ---- numbers as text ----------------------------------------------------------------


def num(value: Number, places: int = 4) -> str | None:
    return None if value is None else format(round(value, places) + 0, "f")


def span(window: str) -> str:
    first, last = st.WINDOWS[window]
    return f"{first} to {last}"


def show(value: str | None, unit: str = "") -> str:
    return "n/a" if value is None else f"{value}{unit}"


def share(hits: int, n: int) -> dict[str, Any]:
    """A share with its 95 % range, in percent."""
    if n == 0:
        return {"n": 0, "percent": None, "range": None}
    low, high = st.wilson(hits, n)
    return {
        "n": n,
        "percent": num(Decimal(100 * hits) / n, 1),
        "range": [num(low, 1), num(high, 1)],
    }


# ---- stage 0: fetch -----------------------------------------------------------------


def fetch_ticks() -> dict[str, Decimal]:
    """Today's price tick per coin, from the keyless exchange-information
    endpoint, through v1's own reader."""
    import asyncio

    from trading_platform_api.practice_signals.engine import BinanceKlines, SourceError

    async def read() -> dict[str, Decimal]:
        source = BinanceKlines()
        return {coin: await source.tick(coin) for coin in st.COINS}

    try:
        return asyncio.run(read())
    except SourceError as exc:
        raise TargetsError(f"the price ticks could not be read: {exc}") from None


def run_fetch(
    data: Path,
    out: Path,
    commit: str,
    fetch: st.Fetch,
    ticks: Callable[[], Mapping[str, Decimal]] = fetch_ticks,
    say: Say = quiet,
) -> dict[str, Any]:
    """Download every month file, then check every candle of every file and
    report every gap (a candle the exchange did not publish), before any
    outcome is read. Gaps follow v1's rules in the later stages. Every 1m row
    that fails v1's candle check is listed and treated as a missing minute
    (never repaired), and the 15m, 1h and 4h candles holding it as missing.
    UNAVAILABLE: a file that is missing or fails its checksum after a second
    download, a row out of place, a 15m, 1h or 4h row failing the check
    itself, or more than 0.01 % of a coin's 1m rows failing."""
    data.mkdir(parents=True, exist_ok=True)
    if not (data / "ticks.json").is_file():
        found = {coin: st._text(tick) for coin, tick in ticks().items()}
        write_json(data / "ticks.json", found)
    problems: list[str] = []
    try:
        st.read_ticks(data)
        for coin in st.COINS:
            say(f"download {coin}")
            st.download(data, fetch, [coin])
    except Unavailable as exc:
        problems.append(str(exc))
    manifest = st.read_manifest(data)
    candles = 0
    gaps: dict[str, dict[str, Any]] = {}
    failed: dict[str, list[dict[str, str]]] = {}
    set_aside: dict[str, dict[str, int]] = {}
    shares: dict[str, dict[str, Any]] = {}
    if not problems:
        for coin in st.COINS:
            archive = st.Archive(data, coin, keep_months=1, failed=[])
            gaps[coin] = {}
            for interval in st.INTERVALS:
                spans: list[list[Any]] = []
                for month in st.months(coin):
                    try:
                        candles += len(archive.month(interval, month))
                    except Unavailable as exc:
                        problems.append(str(exc))
                        continue
                    for start, end in archive.gaps[(interval, month)]:
                        count = (end - start) // rules.STEP[interval]
                        if spans and spans[-1][1] == start.isoformat():
                            spans[-1][1:] = [end.isoformat(), spans[-1][2] + count]
                        else:
                            spans.append([start.isoformat(), end.isoformat(), count])
                gaps[coin][interval] = {
                    "missing": sum(span[2] for span in spans),
                    "spans": spans,
                }
                if interval == "1m":  # known before any other interval is read
                    archive.failed = sorted(
                        datetime.fromisoformat(row["at"]) for row in archive.failed_rows
                    )
            failed[coin] = archive.failed_rows
            set_aside[coin] = {
                i: len(archive.removed.get(i, [])) for i in st.INTERVALS[1:]
            }
            over = (
                Decimal(len(archive.failed_rows)) > st.FAILED_ROW_CAP * archive.rows_1m
            )
            shares[coin] = {
                "failed": len(archive.failed_rows),
                "rows_1m": archive.rows_1m,
                "over_the_cap": over,
            }
            if over:
                problems.append(
                    f"{coin}: {len(archive.failed_rows):,} of {archive.rows_1m:,} 1m rows"
                    " fail the candle check, more than 0.01%"
                )
            say(f"checked {coin}")
        st.write_failed_rows(
            data,
            {
                c: [datetime.fromisoformat(r["at"]) for r in rows]
                for c, rows in failed.items()
            },
        )
    failed_total = sum(len(rows) for rows in failed.values())
    missing = sum(cell["missing"] for per in gaps.values() for cell in per.values())
    report = header("data", commit, manifest) | {
        "status": "UNAVAILABLE" if problems else "OK",
        "problems": problems,
        "files": len(manifest),
        "candles_checked": candles,
        "missing_candles": missing,
        "gaps": gaps,
        "failed_rows": failed,
        "failed_row_cap": "0.01% of a coin's 1m rows",
        "failed_row_shares": shares,
        "candles_treated_as_missing_for_a_failed_row": set_aside,
        "ticks": json.loads((data / "ticks.json").read_text("utf-8")),
        "archive": st.ARCHIVE,
    }
    lines = [
        f"# {st.STUDY_ID}: data check",
        "",
        f"_{st.LABEL}_",
        "",
        f"**Status: {report['status']}.** {len(manifest)} files, "
        f"{candles:,} candles checked (1m, 15m, 1h, 4h; ten coins).",
        "",
    ]
    if problems:
        lines += [
            "The data fails its checks, so the study is UNAVAILABLE and no later "
            "stage will start. Nothing was computed. Problems:",
            "",
            *[f"- {problem}" for problem in problems],
            "",
        ]
    elif not missing and not failed_total:
        lines += ["Every file matches its checksum and no candle is missing.", ""]
    else:
        lines += [
            f"Every file matches its checksum. **{missing:,} candles were not "
            "published by the exchange** (gaps). The study goes on with v1's own "
            "gap rules: a setup whose history has a gap is not evaluated at that "
            "close; an incomplete prior day, week or 48 hours gives no level of "
            "that kind; a missing minute is skipped by the tracker and counted. "
            "No outcome has been read.",
            "",
            *failed_rows_markdown(report),
            "## Missing candles per coin and interval",
            "",
            "| coin | " + " | ".join(st.INTERVALS) + " |",
            "|---" * (len(st.INTERVALS) + 1) + "|",
            *[
                f"| {coin} | "
                + " | ".join(f"{per[i]['missing']:,}" for i in st.INTERVALS)
                + " |"
                for coin, per in gaps.items()
            ],
            "",
            "## Every gap (from, up to but not including, candles)",
            "",
        ]
        for coin, per in gaps.items():
            for interval, cell in per.items():
                shown = cell["spans"][:GAPS_SHOWN]
                lines += [
                    f"- {coin} {interval}: {a} to {b} ({n:,})" for a, b, n in shown
                ]
                if len(cell["spans"]) > len(shown):
                    more = len(cell["spans"]) - len(shown)
                    lines.append(
                        f"- {coin} {interval}: and {more:,} more, in the .json"
                    )
        lines.append("")
    write_report(out, "data", report, "\n".join(lines))
    return report


def failed_rows_markdown(report: Mapping[str, Any]) -> list[str]:
    """Every 1m row that fails v1's candle check, as published."""
    rows = [
        (coin, row) for coin, found in report["failed_rows"].items() for row in found
    ]
    lines = [
        "## 1m rows that fail the candle check (treated as missing; never repaired)",
        "",
    ]
    if not rows:
        return [*lines, "None.", ""]
    aside = report["candles_treated_as_missing_for_a_failed_row"]
    lines += [
        f"**{len(rows):,} row(s).** Each is treated as a missing minute, and the 15m, "
        "1h and 4h candle that holds it as missing too (clarification of 2026-12-22). "
        "The study stops only if more than 0.01% of a coin's 1m rows fail.",
        "",
        "| coin | minute (UTC) | file | check failed | open | high | low | close | "
        "volume | taker-buy volume |",
        "|---|---|---|---|---|---|---|---|---|---|",
        *[
            f"| {coin} | {row['at'][:16].replace('T', ' ')} | {row['file']} | "
            f"{row['check']} | {row['open']} | {row['high']} | {row['low']} | "
            f"{row['close']} | {row['volume']} | {row['taker_buy_volume']} |"
            for coin, row in rows
        ],
        "",
        "| coin | failed 1m rows | of 1m rows | 15m, 1h, 4h candles treated as missing |",
        "|---|---|---|---|",
        *[
            f"| {coin} | {share['failed']:,} | {share['rows_1m']:,} | "
            + ", ".join(str(aside[coin][i]) for i in st.INTERVALS[1:])
            + " |"
            for coin, share in report["failed_row_shares"].items()
            if share["failed"]
        ],
        "",
    ]
    return lines


# ---- stage 1: counts ----------------------------------------------------------------

GROUPS = ("setup", "timeframe", "coin", "year")


def group_of(signal: Signal, by: str) -> str:
    if by == "year":
        return str(signal.closed_at.year)
    return str(getattr(signal, by))


def load_signals(out: Path, counts: Mapping[str, Any], coin: str) -> list[Signal]:
    path = out / "signals" / f"{coin}.json"
    if not path.is_file() or sha256(path) != counts["signal_files"].get(coin):
        raise TargetsError(f"{coin}: not the signal list the counts stage wrote")
    return [Signal.from_json(item) for item in read_json(path, coin)["signals"]]


def count_table(signals: Iterable[Signal]) -> dict[str, Any]:
    table: dict[str, Any] = {
        window: {"created": 0, "triggered": 0, "by": {by: {} for by in GROUPS}}
        for window in st.WINDOWS
    }
    for signal in signals:
        if signal.kind != "v1" or not signal.window:
            continue
        entered = int(signal.state == "TRIGGERED")
        cell = table[signal.window]
        cell["created"] += 1
        cell["triggered"] += entered
        for by in GROUPS:
            row = cell["by"][by].setdefault(
                group_of(signal, by), {"created": 0, "triggered": 0}
            )
            row["created"] += 1
            row["triggered"] += entered
    return table


def run_counts(data: Path, out: Path, commit: str, say: Say = quiet) -> dict[str, Any]:
    """Step 1: v1's signal list for both windows; created and triggered
    counts; the 300 / 300 go/no-go. No outcome is computed or kept."""
    manifest = st.read_manifest(data)
    checked = earlier(out, "data", manifest)
    if "failed_rows" not in checked:
        raise TargetsError("the data report is from an older version: run fetch again")
    ticks = st.read_ticks(data)
    stamp = header("signals", commit, manifest)
    files: dict[str, str] = {}
    skipped: dict[str, dict[str, int]] = {}
    signals: list[Signal] = []
    for coin in st.COINS:
        path = out / "signals" / f"{coin}.json"
        stored = read_json(path, coin) if path.is_file() else {}
        if {k: stored.get(k) for k in stamp} != stamp:  # resume: redo only if stale
            say(f"signals {coin}")
            found, not_made = st.coin_signals(st.Archive(data, coin), ticks[coin], say)
            stored = stamp | {
                "coin": coin,
                "tick": st._text(ticks[coin]),
                "not_made": dict(sorted(not_made.items())),
                "signals": [signal.to_json() for signal in found],
            }
            write_json(path, stored)
        files[coin] = sha256(path)
        skipped[coin] = stored["not_made"]
        signals += [Signal.from_json(item) for item in stored["signals"]]
    table = count_table(signals)
    go = all(table[w]["triggered"] >= st.MIN_TRIGGERED for w in st.WINDOWS)
    report = header("counts", commit, manifest) | {
        "status": "OK" if go else "UNDERPOWERED",
        "minimum_triggered": st.MIN_TRIGGERED,
        "windows": table,
        "not_made": skipped,
        "closes_not_evaluated_for_gaps": {
            coin: sum(per.get(reason, 0) for reason in GAP_REASONS)
            for coin, per in skipped.items()
        },
        "failed_rows": checked["failed_rows"],
        "closes_not_evaluated_for_failed_rows": {
            coin: {reason: per.get(reason, 0) for reason in FAILED_REASONS}
            for coin, per in skipped.items()
            if any(per.get(reason, 0) for reason in FAILED_REASONS)
        },
        "no_target_signals": sum(s.kind == "no_target" for s in signals),
        "in_no_window": sum(s.kind == "v1" and not s.window for s in signals),
        "signal_files": files,
    }
    write_report(out, "counts", report, counts_markdown(report))
    return report


def counts_markdown(report: Mapping[str, Any]) -> str:
    table = report["windows"]
    dev, sealed = table["development"], table["sealed"]
    go = report["status"] == "OK"
    lines = [
        f"# {st.STUDY_ID}: step 1, counts",
        "",
        f"_{st.LABEL}_",
        "",
        "## In plain words",
        "",
        f"- v1 would have made **{dev['created']:,}** signals in the development "
        f"window ({span('development')}), of which **{dev['triggered']:,}** were "
        f"entered, and **{sealed['created']:,}** in the sealed window "
        f"({span('sealed')}), of which **{sealed['triggered']:,}** were entered.",
        f"- The study needs at least {report['minimum_triggered']} entered signals in "
        "each period. "
        + (
            "**Both have enough, so the study goes on** to the development step."
            if go
            else "**That is not met, so the study stops here as UNDERPOWERED.** "
            "Nothing else is run."
        ),
        f"- {sum(report['closes_not_evaluated_for_gaps'].values()):,} candle closes "
        "were not evaluated because a candle was missing (v1's gap rule).",
        f"- {sum(len(rows) for rows in report['failed_rows'].values()):,} 1m row(s) "
        "fail the candle check and are treated as missing; "
        f"{sum(n for per in report['closes_not_evaluated_for_failed_rows'].values() for n in per.values()):,} "
        "candle closes were not evaluated because of them.",
        "- No result of any trade was computed or kept in this step.",
        "",
    ]
    for window in st.WINDOWS:
        title = span(window)
        for by in GROUPS:
            rows = table[window]["by"][by]
            lines += [
                f"## {window.capitalize()} window ({title}), by {by}",
                "",
                f"| {by} | created | entered |",
                "|---|---|---|",
                *[
                    f"| {name} | {row['created']:,} | {row['triggered']:,} |"
                    for name, row in sorted(rows.items())
                ],
                "",
            ]
    lines += [
        "## Setups that did not become a signal (all coins, both windows and between)",
        "",
        "| reason | count |",
        "|---|---|",
    ]
    totals: dict[str, int] = {}
    for per_coin in report["not_made"].values():
        for reason, count in per_coin.items():
            totals[reason] = totals.get(reason, 0) + count
    lines += [f"| {reason} | {count:,} |" for reason, count in sorted(totals.items())]
    lines += [
        "",
        "FAILED_ROW_CANDLE: the close's own candle holds a 1m row that fails the "
        "candle check. FAILED_ROW_IN_HISTORY: such a candle is in the 200 before it. "
        "Per coin: "
        + (
            ", ".join(
                f"{coin} {sum(per.values()):,}"
                for coin, per in report["closes_not_evaluated_for_failed_rows"].items()
            )
            or "none"
        )
        + ".",
        "",
        "CANDLE_MISSING: the close's own candle was not published. GAP_IN_HISTORY: "
        "a candle is missing in the 200 before it. Per coin: "
        + ", ".join(
            f"{coin} {count:,}"
            for coin, count in report["closes_not_evaluated_for_gaps"].items()
        )
        + ".",
        "",
        f"Signals in neither window (too close to a window's end): "
        f"{report['in_no_window']:,}. Setups v1 skipped for want of a 1.5R to 5R "
        f"level, kept for information: {report['no_target_signals']:,}.",
        "",
        *failed_rows_list(report),
        f"Code `{report['code_commit']}`; data manifest `{report['manifest_sha256']}`.",
        "",
    ]
    return "\n".join(lines)


def failed_rows_list(report: Mapping[str, Any]) -> list[str]:
    rows = [
        (coin, row) for coin, found in report["failed_rows"].items() for row in found
    ]
    return [
        "1m rows that fail the candle check: "
        + (
            "; ".join(
                f"{coin} {row['at'][:16].replace('T', ' ')} UTC ({row['check']})"
                for coin, row in rows
            )
            or "none"
        )
        + ".",
        "",
    ]


# ---- outcomes -----------------------------------------------------------------------

Targets = Mapping[str, tuple[Decimal | None, Decimal | None]]


@dataclass(frozen=True, slots=True)
class Maker:
    """Addendum 1: a triggered signal under the limit-order model."""

    status: str  # FILLED, RAN_WITHOUT_US, CANCELLED or EXPIRED
    signal: Signal | None = None  # the signal as filled by the limit
    walks: Mapping[str, Walk] | None = None

    def r(self, rule: str) -> Decimal:
        assert self.signal is not None and self.walks is not None
        return self.walks[rule].r_maker(self.signal)


@dataclass(frozen=True, slots=True)
class Row:
    signal: Signal
    walks: Mapping[str, Walk]
    skipped: int = 0  # minutes not published while the signal was tracked
    past: frozenset[str] = frozenset()  # rules whose target the fill was beyond
    failed: int = 0  # of the skipped minutes, those that fail the candle check
    maker: Maker | None = None  # addendum 1: the same signal with limit orders

    def r(self, rule: str, times: Decimal = Decimal(1)) -> Decimal:
        return self.walks[rule].r_after_costs(self.signal, times)


def write_v1_outcomes(
    out: Path, stage: str, head: Mapping[str, Any], rows: Sequence[Row]
) -> str:
    """Each signal's v1 result, as v1's tracker gave it, for studies that
    compare other things on the same signals (``practice-signal-feargreed-v1``
    reads it and simulates nothing). Returns the file's sha256."""
    document = dict(head) | {
        "stage": f"v1-outcomes-{stage}",
        "window": stage,
        "signals": [
            {
                "coin": row.signal.coin,
                "timeframe": row.signal.timeframe,
                "setup": row.signal.setup,
                "side": row.signal.side,
                "closed_at": row.signal.closed_at.isoformat(),
                "entry_at": row.signal.entry_at and row.signal.entry_at.isoformat(),
                "r": st._text(row.r("v1")),
                "r_1_5x": st._text(row.r("v1", st.COST_RUNS["x1_5"])),
                "skipped_minutes": row.skipped,
            }
            for row in rows
        ],
    }
    return write_json(out / f"{PREFIX}-v1-outcomes-{stage}.json", document)


def order(rows: Iterable[Row]) -> list[Row]:
    """Entry order; ties by coin, timeframe, setup, side."""

    def key(row: Row) -> tuple[Any, ...]:
        s = row.signal
        return (s.entry_at, s.coin, s.timeframe, s.setup, s.side)

    return sorted(rows, key=key)


def row_for(
    archive: st.Archive, signal: Signal, targets: Targets, tick: Decimal | None = None
) -> Row:
    """The signal's exits under each named target, from its published 1m
    candles. For a v1 signal (and a band signal, which is a v1 plan), v1's
    own tracker is run first and the exit walker must agree. Also: how many
    minutes were skipped, and for which rules the fill was already beyond the
    target (reading 8). With ``tick``, the same targets under addendum 1's
    limit-order model as well."""
    start, bound = signal.closed_at + rules.MINUTE, signal.latest_exit()
    minutes = list(archive.minutes_from(start, bound))
    # If the minutes around the latest time exit were not published, the exit
    # is at the next one that was (v1: "the first minute at or after").
    after = next(archive.minutes_from(bound, archive.last), None)
    if after is not None:
        minutes.append(after)
    if signal.kind != "no_target":
        st.v1_outcome(signal, minutes)
    walks = {
        name: st.walk(signal, minutes, target, first)
        for name, (target, first) in targets.items()
    }
    past = frozenset(
        name
        for name, (target, first) in targets.items()
        if st.beyond_target(signal, target if first is None else first)
    )
    skipped = st.skipped_before_entry(signal, minutes) + max(
        (walk.missing for walk in walks.values()), default=0
    )
    until = max((walk.exit_at for walk in walks.values()), default=start)
    failed = sum(start <= at <= until for at in getattr(archive, "failed", ()))
    maker = None
    if tick is not None:
        status, at = st.maker_entry(signal, minutes, tick)
        maker = Maker(status)
        if status == "FILLED":
            filled = replace(signal, fill=signal.entry, entry_at=at)
            through = st.THROUGH_TICKS * tick
            maker = Maker(
                status,
                filled,
                {
                    name: st.walk(filled, minutes, target, first, through)
                    for name, (target, first) in targets.items()
                },
            )
    return Row(signal, walks, skipped, past, failed, maker)


def walks_for(archive: st.Archive, signal: Signal, targets: Targets) -> dict[str, Walk]:
    return dict(row_for(archive, signal, targets).walks)


def brief(rows: Sequence[Row], name: str) -> dict[str, Any]:
    """Every main figure of section 5 for one rule on some rows (in entry
    order), and the average difference from v1 with its plain 95 % range."""
    found = measures(rows, name)
    if rows and name != "v1" and "v1" in rows[0].walks:
        ds = [row.r(name) - row.r("v1") for row in rows]
        spread = st.plain_range(ds)
        found["average_d"] = num(st.mean(ds))
        found["average_d_range"] = spread and [num(spread[0]), num(spread[1])]
    return found


def side_notes(rows: Sequence[Row], names: Sequence[str]) -> dict[str, Any]:
    """Information only: signals with skipped minutes, and entries that were
    already beyond a rule's target, each with the main figures without them.
    The verdict is always on every signal."""
    clean = [row for row in rows if not row.skipped]
    return {
        "signals_with_skipped_minutes": len(rows) - len(clean),
        "signals_with_a_failed_row_minute": sum(bool(row.failed) for row in rows),
        "without_skipped_minutes": {name: brief(clean, name) for name in names},
        "entry_past_target": {
            name: {
                "signals": sum(name in row.past for row in rows),
                "without_them": brief([r for r in rows if name not in r.past], name),
            }
            for name in names
            if name != "v1"
        },
    }


def notes_markdown(notes: Mapping[str, Any]) -> list[str]:
    def line(name: str, found: Mapping[str, Any], lead: str = "") -> str:
        d = ""
        if "average_d" in found:
            low, high = found["average_d_range"] or (None, None)
            d = f"{found['average_d']}R ({show(low)} to {show(high)})"
        return f"{lead}{rule_line(name, found)} {d} |"

    head = f"{RULE_HEAD} average D against v1 (95% range) |"
    past = notes["entry_past_target"]
    return [
        "## Gaps and entries past a target (for information; no verdict uses these)",
        "",
        f"Signals with one or more skipped minutes (not published by the exchange): "
        f"**{notes['signals_with_skipped_minutes']:,}**. Of these, signals whose "
        "skipped minutes include a 1m row that fails the candle check: "
        f"**{notes['signals_with_a_failed_row_minute']:,}**.",
        "",
        "### Every main figure again, without the signals with skipped minutes",
        "",
        head,
        "|---" * 11 + "|",
        *[
            line(name, found)
            for name, found in notes["without_skipped_minutes"].items()
        ],
        "",
        "### Entries already past a rule's target, and every main figure without them",
        "",
        'An entry "past the target" was filled at or beyond the rule\'s target (for '
        "A, its first target); the target is then filled later at the target, never "
        "better, which is a loss. v1 has none by rule (it cancels such a signal).",
        "",
        f"| entries past the target {head}",
        "|---" * 12 + "|",
        *[
            line(name, found["without_them"], f"| {found['signals']:,} ")
            for name, found in past.items()
        ],
        "",
    ]


def b_name(k: Decimal) -> str:
    return f"B k={k}"


def c_name(percent: int) -> str:
    return f"C p{percent}"


def measures(rows: Sequence[Row], rule: str, times: Decimal = Decimal(1)) -> dict:
    """Section 5, for one rule on rows in entry order."""
    n = len(rows)
    if n == 0:
        return {"n": 0}
    values = [row.r(rule, times) for row in rows]
    walks = [row.walks[rule] for row in rows]
    spread = st.plain_range(values)
    return {
        "n": n,
        "average_r": num(st.mean(values)),
        "average_r_range": spread and [num(spread[0]), num(spread[1])],
        "win": share(sum(v > 0 for v in values), n),
        "ended_by": {
            reason.lower(): num(
                Decimal(100 * sum(w.reason == reason for w in walks)) / n, 1
            )
            for reason in ("TARGET", "STOP", "TIME_EXIT")
        },
        "half_closed_percent": num(
            Decimal(100 * sum(w.half_closed for w in walks)) / n, 1
        ),
        "median_minutes": int(
            median(
                w.minutes_in_trade(r.signal) for w, r in zip(walks, rows, strict=True)
            )
        ),
        "deepest_run_down_r": num(st.run_down(values)),
        "longest_losing_run": st.losing_run(values),
    }


def by_group(rows: Sequence[Row], names: Sequence[str], minimum: int = 0) -> dict:
    """Section 5's tables: each rule by setup, timeframe, coin and year."""
    table: dict[str, Any] = {}
    for by in GROUPS:
        groups: dict[str, list[Row]] = {}
        for row in rows:
            groups.setdefault(group_of(row.signal, by), []).append(row)
        table[by] = {
            group: (
                {"n": len(found), "too_few": True}
                if by == "setup" and len(found) < minimum
                else {name: measures(found, name) for name in names}
            )
            for group, found in sorted(groups.items())
        }
    return table


# ---- addendum 1: limit orders and cost bands (information only) -----------------------

ADDENDUM_NOTE = (
    "Addendum 1 is information only: no verdict, no choice of k or percentile, no "
    "v2 decision and no ledger row uses it. The limit-order figures are a floor "
    "(a touch alone never fills), and the limit entry is a different trade: a "
    "retest after the breakout."
)
ADDENDUM_RULES = ("v1", *st.RULES)


def rule_targets(
    signal: Signal, k: Decimal, d: Decimal, tick: Decimal
) -> dict[str, tuple[Decimal | None, Decimal | None]]:
    """v1, A, B and C for one signal, with the frozen ``k`` and ``d``."""
    return {
        "v1": (signal.target, None),
        "A": (signal.target, st.first_target(signal, tick)),
        "B": (st.b_target(signal, k, tick), None),
        "C": (st.c_target(signal, d, tick), None),
    }


def plain_stat(values: Sequence[Decimal]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    spread = st.plain_range(values)
    return {
        "n": len(values),
        "average_r": num(st.mean(values)),
        "average_r_range": spread and [num(spread[0]), num(spread[1])],
        "win_percent": num(Decimal(100 * sum(v > 0 for v in values)) / len(values), 1),
    }


def model_figures(rows: Sequence[Row], created: int | None = None) -> dict[str, Any]:
    """Addendum 1's figures for one list of triggered signals: the taker
    model (the study's own) beside the limit-order model, per rule; how many
    limits never filled and why; and what the missed trades earned under the
    taker model, beside the filled ones."""
    n = len(rows)
    makers = [row.maker for row in rows]
    if any(maker is None for maker in makers):
        raise TargetsError("the limit-order model was not run on these signals")
    filled = [row for row in rows if row.maker and row.maker.status == "FILLED"]
    missed = [row for row in rows if row.maker and row.maker.status != "FILLED"]

    def share(count: int, whole: int = n) -> str | None:
        return num(Decimal(100 * count) / whole, 1) if whole else None

    def reached(found: Sequence[Row]) -> str | None:
        hit = sum(row.walks["v1"].reason == "TARGET" for row in found)
        return share(hit, len(found))

    rules_out: dict[str, Any] = {}
    for rule in ADDENDUM_RULES:
        taker = [row.r(rule) for row in rows]
        maker = [row.maker.r(rule) for row in filled if row.maker]
        cost = [row.walks[rule].cost_share(row.signal) for row in rows]
        maker_cost = [
            row.maker.walks[rule].cost_share(row.maker.signal, maker=True)
            for row in filled
            if row.maker and row.maker.walks and row.maker.signal
        ]
        rules_out[rule] = {
            "taker": plain_stat(taker)
            | {
                "average_cost_percent_of_risk": num(100 * st.mean(cost), 1)
                if cost
                else None
            },
            "maker": plain_stat(maker)
            | {
                "average_r_per_signal_unfilled_as_zero": (
                    num(sum(maker, Decimal(0)) / n) if n else None
                ),
                "average_cost_percent_of_risk": (
                    num(100 * st.mean(maker_cost), 1) if maker_cost else None
                ),
            },
            "missed_under_taker": plain_stat([row.r(rule) for row in missed]),
            "filled_under_taker": plain_stat([row.r(rule) for row in filled]),
        }
    found: dict[str, Any] = {
        "triggered": n,
        "filled": len(filled),
        "not_filled_percent": share(len(missed)),
        "not_filled": {
            status.lower(): share(
                sum(row.maker.status == status for row in missed if row.maker)
            )
            for status in st.NOT_FILLED
        },
        "reached_v1_target_under_taker_percent": {
            "missed": reached(missed),
            "filled": reached(filled),
        },
        "rules": rules_out,
    }
    if created is not None:
        found = {"signals": created, "triggered_percent": share(n, created)} | found
    return found


def band_figures(rows: Sequence[Row], created: Sequence[Signal]) -> dict[str, Any]:
    """One cost band in one window: counts, both models, and each setup and
    timeframe that has at least 30 signals."""
    cells: dict[str, Any] = {}
    for setup in rules.SETUPS:
        for timeframe in rules.TIMEFRAMES:
            inside = [
                row
                for row in rows
                if (row.signal.setup, row.signal.timeframe) == (setup, timeframe)
            ]
            cells[f"{setup} {timeframe}"] = (
                {"n": len(inside), "too_few": True}
                if len(inside) < st.BAND_CELL_MIN
                else model_figures(inside)
            )
    return model_figures(rows, len(created)) | {"by_setup_and_timeframe": cells}


def band_signals(out: Path, coin: str, window: str) -> list[Signal]:
    """The band signals the bands stage wrote for one coin, checked against
    that stage's report."""
    report = read_json(out / f"{PREFIX}-bands.json", "the bands report")
    path = out / "signals" / "bands" / f"{coin}.json"
    if not path.is_file() or sha256(path) != report["signal_files"].get(coin):
        raise TargetsError(f"{coin}: not the band signals the bands stage wrote")
    found = [Signal.from_json(item) for item in read_json(path, coin)["signals"]]
    return [s for s in found if s.window == window]


def run_bands(data: Path, out: Path, commit: str, say: Say = quiet) -> dict[str, Any]:
    """Addendum 1, section 2: the signals of the two cost bands, for both
    windows, kept in files of their own. Like the counts stage, it keeps per
    signal only whether and where it was entered: no exit and no R. The
    study's own list and the counts report are not touched."""
    manifest = st.read_manifest(data)
    checked = earlier(out, "data", manifest)
    if "failed_rows" not in checked:
        raise TargetsError("the data report is from an older version: run fetch again")
    earlier(out, "counts", manifest)
    ticks = st.read_ticks(data)
    stamp = header("band-signals", commit, manifest)
    files: dict[str, str] = {}
    not_made: dict[str, dict[str, int]] = {}
    signals: list[Signal] = []
    for coin in st.COINS:
        path = out / "signals" / "bands" / f"{coin}.json"
        stored = read_json(path, coin) if path.is_file() else {}
        if {k: stored.get(k) for k in stamp} != stamp:  # resume: redo only if stale
            say(f"band signals {coin}")
            found, skipped = st.coin_signals(
                st.Archive(data, coin), ticks[coin], say, bands=True
            )
            stored = stamp | {
                "coin": coin,
                "tick": st._text(ticks[coin]),
                "not_made": dict(sorted(skipped.items())),
                "signals": [signal.to_json() for signal in found],
            }
            write_json(path, stored)
        files[coin] = sha256(path)
        not_made[coin] = stored["not_made"]
        signals += [Signal.from_json(item) for item in stored["signals"]]
    bands: dict[str, Any] = {}
    for name, above, up_to in st.BANDS:
        inside = [s for s in signals if s.kind == f"band {name}"]
        table = count_table([replace(s, kind="v1") for s in inside])
        bands[name] = {
            "costs_above_percent_of_risk": st._text(100 * above),
            "costs_up_to_percent_of_risk": st._text(100 * up_to),
            "windows": table,
            "in_no_window": sum(not s.window for s in inside),
        }
    report = header("bands", commit, manifest) | {
        "status": "OK",
        "addendum_1": st.ADDENDUM_1,
        "addendum_1_sha256": st.ADDENDUM_1_SHA256,
        "note": ADDENDUM_NOTE,
        "bands": bands,
        "not_made": not_made,
        "signal_files": files,
    }
    lines = [
        f"# {st.STUDY_ID}: addendum 1, the cost-band signals (counts only)",
        "",
        f"_{st.LABEL}_",
        "",
        "## In plain words",
        "",
        "- These are setups v1 skips because costs are above 10% of the risk. "
        "Every other v1 rule is unchanged. They are kept apart from the study's "
        "list and never affect it.",
        *[
            f"- **Costs above {b['costs_above_percent_of_risk']}% and up to "
            f"{b['costs_up_to_percent_of_risk']}% of risk:** "
            f"{b['windows']['development']['created']:,} signals in the development "
            f"window ({b['windows']['development']['triggered']:,} entered) and "
            f"{b['windows']['sealed']['created']:,} in the sealed window "
            f"({b['windows']['sealed']['triggered']:,} entered)."
            for b in bands.values()
        ],
        "- No result of any trade was computed or kept in this step. " + ADDENDUM_NOTE,
        "",
    ]
    for name, b in bands.items():
        for window in st.WINDOWS:
            for by in ("setup", "timeframe", "coin"):
                found_rows = b["windows"][window]["by"][by]
                lines += [
                    f"## Band {name}%, {window} window, by {by}",
                    "",
                    f"| {by} | created | entered |",
                    "|---|---|---|",
                    *[
                        f"| {key} | {row['created']:,} | {row['triggered']:,} |"
                        for key, row in sorted(found_rows.items())
                    ],
                    "",
                ]
    lines += [
        f"Code `{commit}`; data manifest `{report['manifest_sha256']}`; addendum 1 "
        f"sha256 `{st.ADDENDUM_1_SHA256}`.",
        "",
    ]
    write_report(out, "bands", report, "\n".join(lines))
    return report


def addendum(
    data: Path,
    out: Path,
    window: str,
    coins: Sequence[str],
    main: Mapping[str, Sequence[Signal]],
    created: int,
    k: Decimal,
    d: Mapping[str, str],
    ticks: Mapping[str, Decimal],
    limit: Any,
    say: Say,
) -> dict[str, Any]:
    """Addendum 1 for one window: the study's triggered signals under both
    cost models, and each cost band's signals under both. Run after ``k`` and
    the percentile are fixed; nothing here feeds back into them."""
    rows: list[Row] = []
    bands: dict[str, list[Row]] = {name: [] for name, _, _ in st.BANDS}
    made: dict[str, list[Signal]] = {name: [] for name, _, _ in st.BANDS}
    for coin in coins:
        say(f"{window} {coin}: addendum 1 (limit orders, cost bands)")
        archive, tick = st.Archive(data, coin, last=limit), ticks[coin]

        def both(signal: Signal) -> Row:
            distance = Decimal(d[f"{signal.setup} {signal.timeframe}"])
            return row_for(
                archive, signal, rule_targets(signal, k, distance, tick), tick
            )

        rows += [both(signal) for signal in main[coin]]
        for signal in band_signals(out, coin, window):
            name = signal.kind.removeprefix("band ")
            made[name].append(signal)
            if signal.state == "TRIGGERED":
                bands[name].append(both(signal))
    return {
        "note": ADDENDUM_NOTE,
        "approved": st.ADDENDUM_1,
        "sha256": st.ADDENDUM_1_SHA256,
        "maker_fee_percent_per_side": st._text(100 * st.MAKER_FEE),
        "trade_through_ticks": st.THROUGH_TICKS,
        "k": str(k),
        "study_list": model_figures(order(rows), created),
        "bands": {
            name: band_figures(order(bands[name]), made[name])
            for name, _, _ in st.BANDS
        },
    }


def addendum_markdown(found: Mapping[str, Any]) -> list[str]:
    def spread(stat: Mapping[str, Any]) -> str:
        if not stat.get("n"):
            return "none"
        low, high = stat["average_r_range"] or (None, None)
        return f"{stat['average_r']}R ({show(low)} to {show(high)})"

    def model_table(figures: Mapping[str, Any]) -> list[str]:
        return [
            "| rule | market orders: average R after costs (95% range) | wins | costs, "
            "% of risk | limit orders: average R per filled trade (95% range) | per "
            "signal, unfilled as zero | wins | costs, % of risk | filled |",
            "|---" * 9 + "|",
            *[
                f"| {rule} | {spread(f['taker'])} | {show(f['taker'].get('win_percent'), '%')} | "
                f"{show(f['taker']['average_cost_percent_of_risk'], '%')} | {spread(f['maker'])} | "
                f"{show(f['maker']['average_r_per_signal_unfilled_as_zero'], 'R')} | "
                f"{show(f['maker'].get('win_percent'), '%')} | "
                f"{show(f['maker']['average_cost_percent_of_risk'], '%')} | {f['maker']['n']:,} |"
                for rule, f in figures["rules"].items()
            ],
            "",
        ]

    def fills(figures: Mapping[str, Any]) -> str:
        why = figures["not_filled"]
        return (
            f"{figures['triggered']:,} entered under market orders; the limit filled "
            f"in {figures['filled']:,}. Not filled: {show(figures['not_filled_percent'], '%')} "
            f"(ran without us {show(why['ran_without_us'], '%')}, cancelled "
            f"{show(why['cancelled'], '%')}, expired {show(why['expired'], '%')})."
        )

    main = found["study_list"]
    reach = main["reached_v1_target_under_taker_percent"]
    lines = [
        "## Addendum 1: limit orders and wider cost bands (information only)",
        "",
        f"{found['note']} Limit fills need a trade-through of {found['trade_through_ticks']} "
        f"tick; maker fee {found['maker_fee_percent_per_side']}% a side (an assumption). "
        "B and C use the k and percentile chosen under the approved market-order model.",
        "",
        "### (a) The study's signals with limit orders",
        "",
        f"{main['signals']:,} signals, {show(main['triggered_percent'], '%')} triggered. "
        + fills(main),
        "",
        *model_table(main),
        "**Were the missed trades the winners?** What the trades the limit missed "
        "earned with market orders, beside the ones it filled:",
        "",
        "| rule | missed: average R with market orders (95% range) | wins | filled: "
        "average R with market orders (95% range) | wins |",
        "|---|---|---|---|---|",
        *[
            f"| {rule} | {spread(f['missed_under_taker'])} | "
            f"{show(f['missed_under_taker'].get('win_percent'), '%')} | "
            f"{spread(f['filled_under_taker'])} | "
            f"{show(f['filled_under_taker'].get('win_percent'), '%')} |"
            for rule, f in main["rules"].items()
        ],
        "",
        f"Reached the v1 target with market orders: {show(reach['missed'], '%')} of the "
        f"missed trades, {show(reach['filled'], '%')} of the filled ones.",
        "",
        "### (b) Signals v1 skips for cost, by band (kept apart from the study's list)",
        "",
        "Live, signals of all bands would compete for the one open slot; this does "
        "not model that. Band signals have small stops, so one-minute noise weighs more.",
        "",
    ]
    for name, band in found["bands"].items():
        lines += [
            f"#### Costs {name}% of risk",
            "",
            f"{band['signals']:,} signals. " + fills(band),
            "",
            *model_table(band),
            "| setup and timeframe | rule | signals | market orders: average R (95% "
            "range) | limit orders: average R per filled trade (95% range) | filled |",
            "|---|---|---|---|---|---|",
        ]
        for where, cell in band["by_setup_and_timeframe"].items():
            if cell.get("too_few"):
                lines.append(f"| {where} | all | too few (n={cell['n']}) | | | |")
                continue
            lines += [
                f"| {where} | {rule} | {cell['triggered']:,} | {spread(f['taker'])} | "
                f"{spread(f['maker'])} | {f['maker']['n']:,} |"
                for rule, f in cell["rules"].items()
            ]
        lines.append("")
    return lines


# ---- stage 2: development -----------------------------------------------------------


def choose(options: Sequence[tuple[str, Decimal]]) -> str:
    """The fixed recipe: the highest average R after costs; a tie goes to the
    nearer target, which is the earlier option."""
    best = max(value for _, value in options)
    return next(name for name, value in options if value == best)


def bucket(distance: Decimal) -> str | None:
    edges = st.REACH_BUCKETS
    for low, high in zip(edges, edges[1:], strict=False):
        if low <= distance < high or (high == edges[-1] and distance == high):
            return f"{low}-{high}R"
    return None


def reach_table(rows: Sequence[Row]) -> dict[str, Any]:
    """Section 9: how often price reached a level before the stop and the
    time exit, with no target in place. Development signals only."""
    cells: dict[tuple[str, str, str], list[int]] = {}
    for row in rows:
        signal, free = row.signal, row.walks["free"]
        levels = [("in the way", n, p) for n, p in signal.in_the_way]
        if signal.target is not None:
            levels.append(("v1 target", signal.target_name, signal.target))
        for role, name, price in levels:
            reached = free.best is not None and signal.sign * (free.best - price) >= 0
            distance = signal.sign * (price - signal.entry) / signal.risk
            where = f"{signal.setup} {signal.timeframe}"
            for column in ("all", bucket(distance)):
                if column is not None:
                    cell = cells.setdefault((where, f"{name} ({role})", column), [0, 0])
                    cell[0] += 1
                    cell[1] += int(reached)
    table: dict[str, Any] = {}
    for (where, level, column), (n, hits) in sorted(cells.items()):
        entry = {"n": n, "too_few": True} if n < st.REACH_MIN else share(hits, n)
        table.setdefault(where, {}).setdefault(level, {})[column] = entry
    return table


def run_development(
    data: Path, out: Path, commit: str, say: Say = quiet
) -> dict[str, Any]:
    """Step 2: v1, A, the five B and the five C options on development signals
    only; ``k`` and the percentile by the fixed recipe; the reach table."""
    manifest = st.read_manifest(data)
    earlier(out, "data", manifest)
    counts = earlier(out, "counts", manifest)
    bands = earlier(out, "bands", manifest)  # addendum 1: before any outcome is read
    if bands.get("addendum_1_sha256") != st.ADDENDUM_1_SHA256:
        raise TargetsError("the bands report was made under another addendum text")
    ticks = st.read_ticks(data)
    limit = st.utc(st.SEALED[0])
    coins = [coin for coin in st.COINS if coin != st.XAU]
    chosen: dict[str, list[Signal]] = {}
    for coin in coins:
        chosen[coin] = [
            s
            for s in load_signals(out, counts, coin)
            if s.kind == "v1" and s.window == "development" and s.state == "TRIGGERED"
        ]
    rows: list[Row] = []
    for coin in coins:
        say(f"development {coin}: v1, A, B")
        archive, tick = st.Archive(data, coin, last=limit), ticks[coin]
        for signal in chosen[coin]:
            targets: dict[str, tuple[Decimal | None, Decimal | None]] = {
                "v1": (signal.target, None),
                "free": (None, None),
                "A": (signal.target, st.first_target(signal, tick)),
            }
            for k in st.B_OPTIONS:
                targets[b_name(k)] = (st.b_target(signal, k, tick), None)
            rows.append(row_for(archive, signal, targets))
    moves: dict[tuple[str, str], list[Decimal]] = {}
    for row in rows:
        cell = (row.signal.setup, row.signal.timeframe)
        moves.setdefault(cell, []).append(
            st.favourable_move(row.signal, row.walks["free"])
        )
    tables = {percent: st.distances(moves, percent) for percent in st.C_OPTIONS}
    with_c: list[Row] = []
    at = 0
    for coin in coins:
        say(f"development {coin}: C")
        archive, tick = st.Archive(data, coin, last=limit), ticks[coin]
        for signal in chosen[coin]:
            where = f"{signal.setup} {signal.timeframe}"
            targets = {
                c_name(p): (
                    st.c_target(signal, Decimal(tables[p][where]["d"]), tick),
                    None,
                )
                for p in st.C_OPTIONS
            }
            first, more = rows[at], row_for(archive, signal, targets)
            walks = dict(first.walks) | dict(more.walks)
            with_c.append(
                Row(
                    signal,
                    walks,
                    max(first.skipped, more.skipped),
                    first.past | more.past,
                    max(first.failed, more.failed),
                )
            )
            at += 1
    rows = order(with_c)
    b_names = [b_name(k) for k in st.B_OPTIONS]
    c_names = [c_name(p) for p in st.C_OPTIONS]
    names = ["v1", "A", *b_names, *c_names]
    pooled = {name: measures(rows, name) for name in names}
    best_b = choose([(n, st.mean([r.r(n) for r in rows])) for n in b_names])
    best_c = choose([(n, st.mean([r.r(n) for r in rows])) for n in c_names])
    k = st.B_OPTIONS[b_names.index(best_b)]
    percent = st.C_OPTIONS[c_names.index(best_c)]
    # Addendum 1, after the choice and with no part in it.
    extra = addendum(
        data,
        out,
        "development",
        coins,
        chosen,
        sum(
            s.kind == "v1" and s.window == "development"
            for coin in coins
            for s in load_signals(out, counts, coin)
        ),
        k,
        {where: cell["d"] for where, cell in tables[percent].items()},
        ticks,
        limit,
        say,
    )
    head = header("development", commit, manifest)
    report = head | {
        "status": "OK",
        "v1_outcomes_sha256": write_v1_outcomes(out, "development", head, rows),
        "window": [str(day) for day in st.DEVELOPMENT],
        "signals": len(rows),
        "rules": pooled,
        "chosen": {"k": str(k), "percentile": percent, "d": tables[percent]},
        "d_by_percentile": {str(p): tables[p] for p in st.C_OPTIONS},
        "tables": by_group(rows, ["v1", "A", best_b, best_c]),
        "reach": reach_table(rows),
        "gaps_and_entries_past_target": side_notes(rows, names),
        "reach_note": "Descriptions of the development window ('in past data'); not a forecast.",
        "bands_report_sha256": sha256(out / f"{PREFIX}-bands.json"),
        "addendum_1": extra,
    }
    write_report(out, "development", report, development_markdown(report))
    return report


RULE_HEAD = (
    "| rule | signals | average R after costs (95% range) | wins | by target | "
    "by stop | by time | median time in trade | deepest run-down | longest losing run |"
)


def rule_line(name: str, m: Mapping[str, Any]) -> str:
    if not m.get("n"):
        return f"| {name} | 0 | | | | | | | | |"
    low, high = m["average_r_range"] or (None, None)
    ended = m["ended_by"]
    spent = m["median_minutes"]
    time = f"{spent} min" if spent < 120 else f"{num(Decimal(spent) / 60, 1)} h"
    return (
        f"| {name} | {m['n']:,} | {m['average_r']}R ({show(low)} to {show(high)}) | "
        f"{m['win']['percent']}% | {ended['target']}% | {ended['stop']}% | "
        f"{ended['time_exit']}% | {time} | {m['deepest_run_down_r']}R | "
        f"{m['longest_losing_run']} |"
    )


def group_tables(tables: Mapping[str, Any], names: Sequence[str]) -> list[str]:
    lines: list[str] = []
    for by in GROUPS:
        lines += [f"### By {by}", "", f"| {by} {RULE_HEAD}", "|---" * 11 + "|"]
        for group, found in tables[by].items():
            if found.get("too_few"):
                lines.append(
                    f"| {group} | all | too few to judge (n={found['n']}) |" + " |" * 8
                )
                continue
            for name in names:
                lines.append(f"| {group} {rule_line(name, found[name])}")
        lines.append("")
    return lines


def reach_cell(cell: Mapping[str, Any] | None) -> str:
    if cell is None:
        return ""
    if cell.get("too_few"):
        return f"too few (n={cell['n']})"
    low, high = cell["range"]
    return f"{cell['percent']}% ({low} to {high}), n={cell['n']}"


def development_markdown(report: Mapping[str, Any]) -> str:
    chosen, pooled = report["chosen"], report["rules"]
    b, c = f"B k={chosen['k']}", f"C p{chosen['percentile']}"
    lines = [
        f"# {st.STUDY_ID}: step 2, development ({span('development')})",
        "",
        f"_{st.LABEL}_",
        "",
        "## In plain words",
        "",
        f"- {report['signals']:,} entered v1 signals from the development window "
        "(nine coins; gold has no data in these years) were replayed under each "
        "target rule.",
        f"- By the fixed recipe, rule B uses **k = {chosen['k']}** × ATR and rule C "
        f"uses the **{chosen['percentile']}th percentile** of how far price went.",
        f"- Average result per trade after costs in these years: v1 "
        f"{pooled['v1']['average_r']}R, A {pooled['A']['average_r']}R, "
        f"B {pooled[b]['average_r']}R, C {pooled[c]['average_r']}R.",
        "- **This is not a verdict.** These years were used to choose k and the "
        "percentile, so they flatter the chosen options. Only the sealed test counts.",
        "- Next: the freeze (step 3), then the sealed test (step 4), read once.",
        "",
        "## Every rule and option, all development signals together",
        "",
        RULE_HEAD,
        "|---" * 10 + "|",
        *[rule_line(name, m) for name, m in pooled.items()],
        "",
        "## Rule C: the distance `d` (in R) for each setup and timeframe",
        "",
        "| setup and timeframe | development signals | taken from | d |",
        "|---|---|---|---|",
        *[
            f"| {where} | {cell['signals']} | {cell['from']} | {cell['d']} |"
            for where, cell in chosen["d"].items()
        ],
        "",
        "## v1, A and the chosen B and C",
        "",
        *group_tables(report["tables"], ["v1", "A", b, c]),
        *notes_markdown(report["gaps_and_entries_past_target"]),
        *addendum_markdown(report["addendum_1"]),
        f"## Reach table (in past data, {span('development')}; not a forecast)",
        "",
        "Share of entered signals where price reached the level before the stop and "
        "before the time exit, with its 95% range. A cell with fewer than "
        f'{st.REACH_MIN} signals reads "too few".',
        "",
    ]
    columns = [
        "all",
        *[
            f"{a}-{b}R"
            for a, b in zip(st.REACH_BUCKETS, st.REACH_BUCKETS[1:], strict=False)
        ],
    ]
    for where, levels in report["reach"].items():
        lines += [
            f"### {where}",
            "",
            "| level (role) | any distance | " + " | ".join(columns[1:]) + " |",
            "|---" * (len(columns) + 1) + "|",
            *[
                f"| {level} | "
                + " | ".join(reach_cell(cells.get(c)) for c in columns)
                + " |"
                for level, cells in levels.items()
            ],
            "",
        ]
    lines += [
        f"Code `{report['code_commit']}`; data manifest `{report['manifest_sha256']}`.",
        "",
    ]
    return "\n".join(lines)


# ---- stage 3: freeze ----------------------------------------------------------------


def run_freeze(data: Path, out: Path, commit: str) -> tuple[dict[str, Any], str]:
    """Step 3: the choices, the code commit and the protocol text's hash, in
    one file whose sha256 is posted before the sealed test."""
    manifest = st.read_manifest(data)
    development = earlier(out, "development", manifest)
    if (out / MARKER).exists():
        raise TargetsError("the sealed test has already been started")
    record = header("freeze", commit, manifest) | {
        "status": "OK",
        "k": development["chosen"]["k"],
        "percentile": development["chosen"]["percentile"],
        "d": {where: cell["d"] for where, cell in development["chosen"]["d"].items()},
        "development_report_sha256": sha256(out / f"{PREFIX}-development.json"),
        "counts_report_sha256": sha256(out / f"{PREFIX}-counts.json"),
        "seed": st.SEED,
        "addendum_1_sha256": st.ADDENDUM_1_SHA256,
    }
    path = out / f"{PREFIX}-freeze.json"
    if path.is_file() and read_json(path, "the freeze record") != record:
        raise TargetsError("a different freeze record is already on disk: stop")
    return record, write_json(path, record)


# ---- stage 4: the sealed test -------------------------------------------------------


def judge(rows: Sequence[Row], rule: str) -> dict[str, Any]:
    """Section 7 for one rule: the matched difference D against v1."""
    weeks: dict[tuple[int, int], list[Decimal]] = {}
    differences = []
    for row in rows:
        assert row.signal.entry_at is not None
        d = row.r(rule) - row.r("v1")
        differences.append(d)
        weeks.setdefault(st.week_of(row.signal.entry_at), []).append(d)
    dearer = st.mean(
        [
            row.r(rule, st.COST_RUNS["x1_5"]) - row.r("v1", st.COST_RUNS["x1_5"])
            for row in rows
        ]
    )
    lower_better = st.week_lower_bound(weeks, Decimal("0.05") / st.BETTER_TRIALS)
    lower_not_worse = st.week_lower_bound(weeks, Decimal("0.05") / st.NOT_WORSE_TRIALS)
    rule_down = st.run_down([row.r(rule) for row in rows])
    v1_down = st.run_down([row.r("v1") for row in rows])
    found = st.verdict(
        lower_better=lower_better,
        lower_not_worse=lower_not_worse,
        mean_d_dearer=dearer,
        run_down_rule=rule_down,
        run_down_v1=v1_down,
    )
    spread = st.plain_range(differences)
    return found | {
        "signals": len(rows),
        "weeks": len(weeks),
        "average_d": num(st.mean(differences)),
        "average_d_range": spread and [num(spread[0]), num(spread[1])],
        "lower_bound_5pct_over_65": num(lower_better),
        "lower_bound_5pct_over_3": num(lower_not_worse),
        "average_d_at_1_5x_costs": num(dearer),
        "deepest_run_down_r": num(rule_down),
        "v1_deepest_run_down_r": num(v1_down),
    }


def setup_statements(rows: Sequence[Row]) -> dict[str, Any]:
    """Average D per setup, where the setup has at least 100 sealed signals."""
    table: dict[str, Any] = {}
    for setup in rules.SETUPS:
        found = [row for row in rows if row.signal.setup == setup]
        if len(found) < st.SETUP_MIN:
            table[setup] = {"n": len(found), "too_few": True}
            continue
        table[setup] = {"n": len(found)}
        for rule in st.RULES:
            ds = [row.r(rule) - row.r("v1") for row in found]
            spread = st.plain_range(ds)
            table[setup][rule] = {
                "average_d": num(st.mean(ds)),
                "range": spread and [num(spread[0]), num(spread[1])],
            }
    return table


def v2_statement(verdicts: Mapping[str, Mapping[str, Any]]) -> str:
    """Section 8, as a statement; this study changes nothing itself."""
    better = [r for r in st.RULES if verdicts[r]["verdict"] == "BETTER"]
    fine = [r for r in st.RULES if verdicts[r]["verdict"] == "NOT_WORSE"]
    if better:
        top = max(better, key=lambda r: Decimal(verdicts[r]["average_d"]))
        return f"Rule {top} is BETTER with the largest average D: by section 8 it becomes practice signals v2."
    if fine:
        return (
            f"No rule is BETTER. NOT_WORSE: {', '.join(fine)}. No automatic change; "
            'the owner may adopt one for comfort, and its card then says "Target '
            'rule chosen for comfort. Not shown to earn more than v1."'
        )
    return "No rule is BETTER or NOT_WORSE: no change. v1 stays."


def run_sealed(
    data: Path, out: Path, commit: str, posted_sha256: str, say: Say = quiet
) -> dict[str, Any]:
    """Step 4: v1, A, B and C on the sealed window, once."""
    manifest = st.read_manifest(data)
    earlier(out, "data", manifest)
    counts = earlier(out, "counts", manifest)
    path = out / f"{PREFIX}-freeze.json"
    freeze = earlier(out, "freeze", manifest)
    if sha256(path) != posted_sha256.strip().lower():
        raise TargetsError("the freeze record is not the one whose sha256 was posted")
    if freeze["code_commit"] != commit:
        raise TargetsError("the code is not the commit that was frozen")
    if freeze["counts_report_sha256"] != sha256(out / f"{PREFIX}-counts.json"):
        raise TargetsError("the counts report changed after the freeze")
    if freeze.get("addendum_1_sha256") != st.ADDENDUM_1_SHA256:
        raise TargetsError("the freeze record does not carry addendum 1's hash")
    development = earlier(out, "development", manifest)
    if freeze["development_report_sha256"] != sha256(
        out / f"{PREFIX}-development.json"
    ):
        raise TargetsError("the development report changed after the freeze")
    if development["bands_report_sha256"] != sha256(out / f"{PREFIX}-bands.json"):
        raise TargetsError("the bands report changed after the development stage")
    marker = out / MARKER
    try:
        with marker.open("x", encoding="utf-8") as handle:
            handle.write(f"sealed test started; freeze sha256 {posted_sha256}\n")
    except FileExistsError:
        raise TargetsError(
            "the sealed test was already started; it is read once. Do not delete "
            f"{MARKER}: report on #516"
        ) from None
    ticks = st.read_ticks(data)
    k, percent = Decimal(freeze["k"]), int(freeze["percentile"])
    rows: list[Row] = []
    extra: list[Row] = []
    mine: dict[str, list[Signal]] = {}
    created = 0
    for coin in st.COINS:
        say(f"sealed {coin}")
        archive, tick = st.Archive(data, coin), ticks[coin]
        mine[coin] = []
        for signal in load_signals(out, counts, coin):
            created += signal.kind == "v1" and signal.window == "sealed"
            if signal.window != "sealed" or signal.state != "TRIGGERED":
                continue
            if signal.kind == "v1":
                mine[coin].append(signal)
            d = Decimal(freeze["d"][f"{signal.setup} {signal.timeframe}"])
            targets: dict[str, tuple[Decimal | None, Decimal | None]] = {
                "B": (st.b_target(signal, k, tick), None),
                "C": (st.c_target(signal, d, tick), None),
            }
            if signal.kind == "v1":
                targets["v1"] = (signal.target, None)
                targets["A"] = (signal.target, st.first_target(signal, tick))
            row = row_for(archive, signal, targets)
            (rows if signal.kind == "v1" else extra).append(row)
    rows, extra = order(rows), order(extra)
    if len(rows) < st.MIN_TRIGGERED:
        raise TargetsError("fewer sealed signals than the counts stage reported")
    names = ["v1", *st.RULES]
    verdicts = {rule: judge(rows, rule) for rule in st.RULES}
    # Addendum 1, in the same single read; no verdict uses it.
    more = addendum(
        data, out, "sealed", st.COINS, mine, created, k, freeze["d"], ticks, None, say
    )
    gold = [row for row in rows if row.signal.coin == st.XAU]
    head = header("sealed", commit, manifest)
    report = head | {
        "status": "OK",
        "v1_outcomes_sha256": write_v1_outcomes(out, "sealed", head, rows),
        "window": [str(day) for day in st.SEALED],
        "freeze_sha256": sha256(path),
        "k": freeze["k"],
        "percentile": percent,
        "signals": len(rows),
        "verdicts": verdicts,
        "v2": v2_statement(verdicts),
        "rules": {name: measures(rows, name) for name in names},
        "rules_at_1_5x_costs": {
            name: measures(rows, name, st.COST_RUNS["x1_5"]) for name in names
        },
        "per_setup_d": setup_statements(rows),
        "tables": by_group(rows, names, st.SETUP_MIN),
        "xauusdt": {name: measures(gold, name) for name in names},
        "gaps_and_entries_past_target": side_notes(rows, names),
        "no_target_information_only": {
            name: measures(extra, name) for name in ("B", "C")
        },
        "ledger_note": "Not changed by this run. Rows A, B, C are added in a separate PR.",
        "addendum_1": more,
    }
    write_report(out, "sealed", report, sealed_markdown(report))
    return report


WORDS = {
    "BETTER": "BETTER: it earned more per trade than v1 on unseen data, at the full bar",
    "NOT_WORSE": "NOT WORSE: no proof it earns more, but shown not to earn meaningfully less",
    "NOT_SHOWN": "NOT SHOWN: neither better nor shown to be no worse",
}


def sealed_markdown(report: Mapping[str, Any]) -> str:
    verdicts, pooled = report["verdicts"], report["rules"]
    names = ["v1", *st.RULES]
    lines = [
        f"# {st.STUDY_ID}: step 4, the sealed test ({span('sealed')})",
        "",
        f"_{st.LABEL}_",
        "",
        "## In plain words",
        "",
        f"- {report['signals']:,} entered v1 signals from the unseen period were "
        f"replayed under each rule (B with k = {report['k']}, C with the "
        f"{report['percentile']}th percentile, both fixed beforehand).",
        *[
            f"- **Rule {rule}: {WORDS[verdicts[rule]['verdict']]}.** Average "
            f"difference from v1: {verdicts[rule]['average_d']}R a trade."
            for rule in st.RULES
        ],
        f"- v1 itself averaged {pooled['v1']['average_r']}R a trade after costs and "
        f"won {pooled['v1']['win']['percent']}% of the time. This study does not say "
        "whether the setups make money.",
        f"- **What follows (section 8):** {report['v2']}",
        '- The signals stay "Practice — not validated". v1\'s live track record is '
        "separate and unchanged.",
        "",
        "## Verdict per rule",
        "",
        "| rule | verdict | signals | weeks | average D (plain 95% range) | lower bound "
        "at 5%/65 | lower bound at 5%/3 | average D at 1.5× costs | deepest run-down "
        "(v1's) |",
        "|---" * 9 + "|",
    ]
    for rule in st.RULES:
        v = verdicts[rule]
        low, high = v["average_d_range"] or (None, None)
        lines.append(
            f"| {rule} | **{v['verdict']}** | {v['signals']:,} | {v['weeks']} | "
            f"{v['average_d']}R ({show(low)} to {show(high)}) | "
            f"{v['lower_bound_5pct_over_65']}R | {v['lower_bound_5pct_over_3']}R | "
            f"{v['average_d_at_1_5x_costs']}R | {v['deepest_run_down_r']}R "
            f"({v['v1_deepest_run_down_r']}R) |"
        )
    lines += ["", "Each condition, yes or no:", ""]
    for rule in st.RULES:
        for part in ("better", "not_worse"):
            for text, met in verdicts[rule][part].items():
                lines.append(
                    f"- {rule}, {part.replace('_', ' ')}: {text}: {'yes' if met else 'no'}"
                )
    lines += [
        "",
        "## Every rule, all sealed signals together",
        "",
        RULE_HEAD,
        "|---" * 10 + "|",
        *[rule_line(name, pooled[name]) for name in names],
        "",
        "At 1.5× costs:",
        "",
        RULE_HEAD,
        "|---" * 10 + "|",
        *[rule_line(name, report["rules_at_1_5x_costs"][name]) for name in names],
        "",
        "## Average D per setup (needs 100 sealed signals)",
        "",
        "| setup | signals | A | B | C |",
        "|---|---|---|---|---|",
    ]
    for setup, found in report["per_setup_d"].items():
        if found.get("too_few"):
            lines.append(f"| {setup} | {found['n']} | too few to judge | | |")
            continue
        cells = []
        for rule in st.RULES:
            low, high = found[rule]["range"] or (None, None)
            cells.append(f"{found[rule]['average_d']}R ({show(low)} to {show(high)})")
        lines.append(f"| {setup} | {found['n']} | " + " | ".join(cells) + " |")
    lines += ["", *notes_markdown(report["gaps_and_entries_past_target"])]
    lines += addendum_markdown(report["addendum_1"])
    lines += ["## For information", "", *group_tables(report["tables"], names)]
    lines += [
        "### XAUUSDT alone (no development data; tested with the other coins' choices)",
        "",
        RULE_HEAD,
        "|---" * 10 + "|",
        *[rule_line(name, report["xauusdt"][name]) for name in names],
        "",
        "### Setups v1 skips for want of a 1.5R to 5R level (B and C only; not in any verdict)",
        "",
        RULE_HEAD,
        "|---" * 10 + "|",
        *[rule_line(n, m) for n, m in report["no_target_information_only"].items()],
        "",
        "Rule A's result is a floor: after its stop moves to the entry, any minute "
        "that dips to the entry counts as stopped out (section 11.1).",
        "",
        f"Code `{report['code_commit']}`; freeze `{report['freeze_sha256']}`; data "
        f"manifest `{report['manifest_sha256']}`. {report['ledger_note']}",
        "",
    ]
    return "\n".join(lines)
