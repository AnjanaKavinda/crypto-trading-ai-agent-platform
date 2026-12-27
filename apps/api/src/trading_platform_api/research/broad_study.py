"""`broad-signal-study-v1`: the screen on the seven design coins before 2025.

Runs every signal of the library through one method (``broad_trades``) and keeps every
row (``broad_table``). It opens no real file unless the study text and both parts of
the library are the approved ones. The pick is made once, after part 2: with part 1 alone the
report holds the table and names no pick.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import IO, Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research.broad_books import Builder, books_of, choose
from trading_platform_api.research.broad_data import Market
from trading_platform_api.research.broad_extra import (
    RULES_FILE,
    SOURCES,
    Extras,
    Folder,
    dates_text,
    load_all,
    read_rules,
)
from trading_platform_api.research.broad_files import REPORT as FILES_REPORT
from trading_platform_api.research.broad_files import STUDY, stamp
from trading_platform_api.research.broad_library import TIMEFRAMES, Signal
from trading_platform_api.research.broad_market import ANY_TIME, X0, Baseline
from trading_platform_api.research.broad_table import (
    Bench,
    Unit,
    any_time_rows,
    compact,
    luck_line,
    market_types,
    pick,
    unit,
)
from trading_platform_api.research.broad_trades import (
    Minimums,
    Said,
    Tools,
    counts_from,
    listen,
)
from trading_platform_api.research.long_run import low_priority
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)

REPORT, TABLE = "broad-signal-report", "broad-signal-table"

# How this program reads the texts where they leave room. Confirmed on #516 before any
# real result, two of them corrected: issuecomment-8114727313, approved by the owner in
# issuecomment-8116745206 (``owner-answer:broad-study-readings``).
READINGS = (
    "Entry: the open of the 15m candle that starts 15 minutes after the signal candle"
    " closes. No candle there: no trade, counted.",
    "The standard stop uses the platform's Wilder ATR over 14 complete 1h candles. It"
    " is measured from the market price at entry and does not move with the cost level.",
    "A stop fills at its price, or at the 15m candle's open if that is worse. Stop and"
    " target in one candle: the stop. A target never fills better than its price.",
    "The condition of an own exit is acted on 15 minutes after the candle that shows"
    " it, like an entry. An own exit at a stated time is at that time's open.",
    "HEDGED TRADES: a stop is measured as the move of the coin against its hedge. The"
    " trade ends when that move reaches the standard distance of the coin (or, for M1"
    " and M2, BTC's move or half the gap). Each leg is half, so the loss at the stop,"
    " and the risk, is half that distance. Read at 15m closes; both legs end at the"
    " next open. The trade belongs to its first coin; BTC is not occupied by it.",
    "M1 and M2 have a stop of their own but no other own exit. Their column 'own exit'"
    " uses that stop and else their default hold: M1 4 hours (8 on 4h), M2 2 days"
    " (corrected, issuecomment-8116745206).",
    "M3 uses XS-28's score as the code has it, which skips the last day: at Monday"
    " 00:00 it compares the close of Sunday 00:00 with the one 28 days before. Its"
    " trades are not hedged pairs: the text does not list it among them.",
    "U4: the 28-day return and the mean daily volumes run up to Monday 14:00, on 1h"
    " candles; a missing hour in them means no word that Monday. The volume condition"
    " is the same for a short.",
    "M1: a candle's return is its close against its own open. Of equals, the first name"
    " is taken.",
    "R2 takes no signal from the day's last candle, as in IF1. Its own exit takes no"
    " trade whose entry would fall on the next day.",
    "R4: yesterday is the day before the day in which the candle opened; the 48 hours"
    " end where the candle starts and must be whole.",
    "Before costs means price alone. After costs adds fee, slippage and funding; 1.5x"
    " applies to fee and slippage. Funding is charged at the 15m open of its time; one"
    " at the moment of entry is not charged, one at the moment of exit is.",
    "One seventh of the starting book per trade, not compounded. A result is booked on"
    " the day the trade ends; a trade belongs to the year of its entry.",
    "No trade is opened that cannot run its whole hold before 2025.",
    "Long, short and both sides are three cells, each with one open trade per coin; the"
    " pick uses both sides.",
    "The owner's hours hold a signal whose candle closes from 03:00 to 17:00 UTC. A 1D"
    " candle closes at 00:00 UTC, so 1D signals and M3 are never in them.",
    "The market type is that of the last complete UTC day before the signal. Calm or"
    " wild compares BTC's daily ATR, as a share of the day's close, with the middle of"
    " its last 365 values (corrected, issuecomment-8116745206);"
    " before those exist it is 'not known'.",
    "Win rate, average win and average loss are at 1x costs. The cost share of the"
    " risk is at 1x, as the platform's own cap is.",
    "4h and 1D candles that lack one of their hours are not built.",
    "A candle without volume is kept as it stands. For a signal that needs volume it"
    " counts as zero: R1 never fires on it and has it in the median, R2 adds nothing to"
    " the VWAP and says nothing until the day has volume, U4 adds zero to the mean. A"
    " trade that starts or ends in one does so at its open, the last known price.",
    "A coin joins a signal only when its files have begun and every input is warm. M1"
    " and M2 compare the coins whose files have begun, M3 those with 30 whole days.",
    "The uncertainty of the score is the standard error under the stationary block"
    " bootstrap with a mean block of 10 days, reckoned exactly, not drawn.",
    "Above the market: the result before costs less the coin's mean 1h move, open to"
    " close, in each hour's own calendar year, on the trade's side, times the hours"
    " open; for a hedged trade half the coin's less half BTC's. No funding in it. A trade"
    " ended by a stop or a target is open to the end of that 15m candle.",
    "X0 is shown long and short, not both together, and is left out of the luck line.",
    "Family books (addendum 3): a book's figures are those of all its members' trades,"
    " each one seventh of the member's equal share. Its row covers both sides; the split"
    " table has it by coin, year, market type and session. The small-account mark uses"
    " that smaller size. The ranking uses trades entered in 2022-2024 and is shown only"
    " with the yes to the pick and the choice of books. A book with a member that is"
    " UNAVAILABLE is UNAVAILABLE itself. Books have a luck line of their own.",
    "For the pick, later: best hold means the highest score on trades that ended before"
    " the test year, and the own exit is one of the choices. A rare unit needs above"
    " zero in 3 of 5 years in place of every test year; the other conditions stay. Not"
    " tradable by hand: its owner's-hours trades sum to zero or less.",
    "The final hold is chosen after the pick, on all trades that ended before 2025, among"
    " the holds whose trades keep to the cost cap in half the cases or more. The largest"
    " fall is that of the stitched unit on 2022-2024, at 1.5x costs, open trades valued"
    " at each day's end.",
)

# The same for part 2 and the addenda. Confirmed in issuecomment-8120727303, P2 and D8
# corrected there; D8, the final hold and the one market measure are approved by the
# owner in issuecomment-8121600598.
READINGS_2 = (
    "M4 and M5 are not hedged pairs (confirmed, issuecomment-8114727313): two coins"
    " long, two short, each a trade of its own. M4 is ranked on the 1h close at Monday"
    " 14:00, without a skipped day.",
    "Long trend: the trade runs until the signal's own exit, at most 90 days, with the"
    " standard stop of 10 days; the row's own stop is not used. No trade is opened that"
    " cannot run its whole hold before 2025, so this column takes no entry after"
    " 2024-10-02: its 2024 holds entries of nine months only.",
    "Moves through a line: from at or on it to beyond it (T2, T3, T5, P3). An own exit"
    " at a line is met by every close beyond it (T5: 50; T2: zero, or on it).",
    "T4: the closes of the higher timeframes' last finished candles make their EMA50;"
    " the signal's own close is compared with all three.",
    "T6, T7, T8, F2 speak at the first moment at which all their inputs exist, if the"
    " rule holds then, and after that when it begins to hold.",
    "B2: the 20th percentile of 120 widths is the 24th smallest. The band is reckoned"
    " with the candle itself. B4: a range equal to the smallest of the seven counts.",
    "P2: a candle touched EMA20 if its low was at or below it (for a short: its high at"
    " or above it). The five candles before must have stayed clear of it (corrected,"
    " issuecomment-8120727303).",
    "R6: the highest volume of 20 days, the day itself among them. U2: the highest"
    " close of 20 candles, the candle itself among them; an equal one counts.",
    "L1 and L3 give one signal a side in each day or week. L4 follows every break for"
    " 12 candles, each with its own level; ATR is that of the retest candle.",
    "L5: inside means on or between VAL and VAH. Only the first pair of closes inside"
    " in the day counts, also when the far edge is then too near.",
    "D2, D4, D5 to D8 are judged on 15m candles and use the 15m holds. D4: the median"
    " needs the same hour on all 20 days before, weekends too; the first close outside"
    " the range decides, also when it comes 15 minutes before the 12 hours end.",
    "Weekdays are Monday to Friday in the city's time. Holidays are not left out.",
    "D8 and its control D8c: the one hour runs from the entry at 08:15 to 09:15 UTC,"
    " with the standard stop of a 1-hour hold. As a rare unit it uses that column"
    " (issuecomment-8121600598).",
    "U5: a share needs volume in both candles. U5c: a spot share of exactly 0.50 is"
    " neither side.",
    "M7: equal values share the mean of their places; equal averages go by name, as in"
    " XS-28. Returns and volumes run to Monday 14:00, the SMAs over finished days.",
    "R7, C1 and C3 use the entry of R4, B1 and R1 alone, not B1's own exit.",
    "Session: that of the entry time. Its 'too few to judge' mark counts days with a"
    " signal, in that row's cell.",
    "Small account: 1,000 USDT, one seventh a trade, half of it on each leg of a pair."
    " The quantity is rounded down to the step at the entry price. A pair is too small"
    " if either leg is. Binance's minimums of the day they were read are used for all"
    " years.",
    "Taker-buy volume is taken from the download only where its prices and its volume"
    " equal the study's own candle. A candle that is missing there or differs gives no"
    " value, so U3, U5 and U5c do not fire on it, nor on a 4h candle that holds it. The"
    " whole set is refused only if over 0.1% of a coin's candles on one timeframe have"
    " other prices, or over 1% are missing (issuecomment-8122349280). The report lists them by date.",
    "Coinciding candles are reported where the related rule is in this library: T6 with"
    " T7, L4 and M6 with B1. The rules behind U3, L5 and F2 are not in it.",
)


def run(
    market: Market,
    signals: Sequence[Signal],
    texts: Path = library.TEXTS_FOLDER,
    say: Callable[[str], None] = lambda text: None,
    *,
    run_approval: str | None = None,
    pick_approval: str | None = None,
    with_pick: bool = False,
    minimums: Mapping[str, Minimums] | None = None,
    splits: SplitTable | None = None,
    books_only: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The whole table, and the figures beside it. With ``splits`` each row's split by
    coin, year, market type and session goes there at once instead of staying in
    memory. ``books_only``: the rows of the family books alone, the same as in a whole
    run; the other rows are neither made nor shown."""
    library.require_for(market, signals, texts, run_approval, pick_approval, with_pick)
    codes = [signal.code for signal in signals]
    if len({*codes, X0.code}) != len(codes) + 1:
        raise ReadOnlyError("LIBRARY: two signals share a code")
    with_books = {signal.part for signal in signals} == library.PARTS
    library_of_books = list(signals)
    if books_only and not with_books:
        raise ReadOnlyError("NEEDS_ALL_PARTS: the books are made of the whole library")
    unavailable = {
        signal.code: "; ".join(
            f"{name}: {market.missing.get(name, 'not in this market')}"
            for name in signal.needs
            if name not in market.has
        )
        for signal in signals
    }
    unavailable = {code: why for code, why in unavailable.items() if why}
    signals = [signal for signal in signals if signal.code not in unavailable]
    tools, types = Tools(market, minimums), market_types(market)
    coincide: dict[str, str | None] = {}
    baseline = Baseline(market)
    rows: list[dict[str, Any]] = []
    daily_series: list[Sequence[int]] = []
    units: list[Unit] = []
    started = time.monotonic()
    x0_rows = () if books_only else any_time_rows(tools, baseline, types)
    for row, _ in x0_rows:
        if splits is not None:
            splits.add(row)
            del row["by"]
        rows.append(row)  # not in the luck line: it is no try of the library
    say(f"X0 {ANY_TIME}: {time.monotonic() - started:.0f} s")
    # The books need the whole library, so a run of part 1 alone has none. A member
    # without its data would quietly change its book: such a book is UNAVAILABLE.
    books = books_of(library_of_books) if with_books else {}
    lost = {key: [c for c in codes if c in unavailable] for key, codes in books.items()}
    for (family, timeframe), codes in lost.items():
        if codes:
            name = f"BOOK {family} {timeframe}"
            unavailable[name] = f"its members {', '.join(codes)} are"
    builder = Builder({k: c for k, c in books.items() if not lost[k]}, tools.slots)
    book_series: list[Sequence[int]] = []
    summaries: list[dict[str, Any]] = []
    for timeframe in TIMEFRAMES:
        ordered = signals
        if with_books:  # family after family, so that few trades stay in memory
            ordered = sorted(signals, key=lambda signal: signal.code[0])
        if books_only:
            ordered = [one for one in ordered if builder.wants(one, timeframe)]
        for group in _groups_of(ordered, timeframe):
            bases = {signal.related_to for signal in group} - {s.code for s in group}
            others = [signal for signal in signals if signal.code in bases]
            heard = listen(market, [*group, *others], timeframe)
            for signal in group:
                base = heard.get(signal.related_to or "")
                if base is not None:
                    name = f"{signal.code} {timeframe} with {signal.related_to}"
                    coincide[name] = _coincide(heard[signal.code], base)
            for signal in group:
                started = time.monotonic()
                bench = Bench(tools, signal, timeframe, heard[signal.code], baseline)
                for row, days in () if books_only else bench.rows(types):
                    if splits is not None:
                        splits.add(row)
                        del row["by"]
                    rows.append(row)
                    daily_series.append(compact(days))
                if book := builder.add(bench):
                    row, days = builder.row(book, types)
                    if splits is not None:
                        splits.add(row)
                        del row["by"]
                    rows.append(row)
                    book_series.append(compact(days))
                    summaries.append(book.summary())
                if with_pick and not books_only:
                    units.append(unit(bench))
                say(f"{signal.code} {timeframe}: {time.monotonic() - started:.0f} s")
    beside: dict[str, Any] = {
        "rows": len(rows),
        "luck": luck_line(daily_series),
        "pick": None,
        "books_only": books_only,
        "books": len(summaries),
        "books_luck": luck_line(book_series),
        "book_ranking": choose(summaries) if with_pick else None,
        "unavailable": unavailable,
        "coincide": coincide,
        "data_from": {
            coin: stamp(data.tapes["15m"].first) for coin, data in market.coins.items()
        },
        "candles_without_volume_15m": {
            coin: sum(
                price > 0 and not volume
                for price, volume in zip(
                    data.tapes["15m"].open, data.tapes["15m"].volume, strict=True
                )
            )
            for coin, data in market.coins.items()
        },
        "counts_from": {
            f"{signal.code} {timeframe}": {
                coin: stamp(at)
                for coin, at in counts_from(market, signal, timeframe).items()
            }
            for signal in signals
            for timeframe in signal.timeframes
        },
    }
    if with_pick and not books_only:
        beside["pick"] = pick(units)[1]
    return rows, beside


AT_ONCE = 5  # signals heard in one pass: what they say has to stay in memory


def _groups_of(signals: Sequence[Signal], timeframe: str) -> Iterable[Sequence[Signal]]:
    chosen = [signal for signal in signals if timeframe in signal.timeframes]
    for first in range(0, len(chosen), AT_ONCE):
        yield chosen[first : first + AT_ONCE]


def _coincide(one: Said, base: Said) -> str | None:
    """The share of a related signal's candles on which the other one says the same.
    No outcome is in it."""
    other = {(now, enter.coin, enter.side) for now, enter in base.enters}
    mine = [(now, enter.coin, enter.side) in other for now, enter in one.enters]
    return f"{sum(mine) / len(mine):.3f}" if mine else None


COLUMNS = (
    "signal",
    "timeframe",
    "side",
    "hold",
    "stop",
    "hours",
    "comparison",
    "control",
    "remark",
    "signals",
    "trades",
    "days_with_a_signal",
    "win_rate",
    "average_win",
    "average_loss",
    "before_costs",
    "above_the_market",
    "after_costs_1x",
    "after_costs_1_5x",
    "drawdown_1x",
    "drawdown_1_5x",
    "cost_share_of_risk",
    "trades_within_cost_cap",
    "too_small_share",
    "small_account",
    "score_1_5x",
)


class SplitTable:
    """Each row again by coin, year, market type and session, written as it comes."""

    NAME = f"{TABLE}-by-coin-year-market-session.csv"

    def __init__(self, out: IO[bytes]) -> None:
        self.out, self.sha = out, hashlib.sha256()
        self._put([dict(zip(self.FIELDS, self.FIELDS, strict=True))])

    FIELDS = ("by", "mark", *COLUMNS[:-1])

    def _put(self, lines: Iterable[Mapping[str, Any]]) -> None:
        text = io.StringIO(newline="")
        table = csv.DictWriter(
            text, self.FIELDS, extrasaction="ignore", lineterminator="\n"
        )
        table.writerows(lines)
        data = text.getvalue().encode()
        self.sha.update(data)
        self.out.write(data)

    def add(self, row: Mapping[str, Any]) -> None:
        same = {name: row[name] for name in COLUMNS[:9]}
        self._put({"by": name} | same | one for name, one in row["by"].items())


def table_file(rows: Sequence[Mapping[str, Any]]) -> bytes:
    text = io.StringIO(newline="")
    table = csv.DictWriter(text, COLUMNS, extrasaction="ignore", lineterminator="\n")
    table.writeheader()
    table.writerows(rows)
    return text.getvalue().encode()


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    luck = report["luck"]
    lines = [
        f"# `{STUDY}`: every result, seven design coins, 2020-07 to 2024-12",
        "",
        f"_{report['label']}_",
        "",
        f"- **Rows:** {report['rows']:,}, good and bad, in `{TABLE}.csv`.",
    ]
    if report["books_only"]:
        lines += ["- **Family books only.** The other rows are in the whole run."]
    else:
        lines += [
            "- **The best of them by luck alone:** if no row were worth anything, the"
            f" best score of {luck['rows']:,} rows would be about"
            f" {luck.get('best_score_by_luck_median', 'n/a')}, and"
            f" {luck.get('best_score_by_luck_1_in_20', 'n/a')} or more one time in 20.",
        ]
    lines += [
        "",
    ]
    if report["pick"] is None:
        lines += ["**No pick.** It is made once, over the whole library.", ""]
    else:
        lines += [
            "| Signal | Timeframe | Score | Rare | Holds | Trades | Picked | Why not |",
            "|---|---|---:|---|---|---:|---|---|",
        ]
        for one in report["pick"]:
            holds = ", ".join(f"{y}: {h}" for y, h in one["holds"].items())
            picked = "**yes**" if one["picked"] else "no"
            if one["picked"] and one["by_hand"] != "yes":
                picked += f", {one['by_hand']}"
            for mark in (one["market_mark"], one["fall_mark"]):
                if one["picked"] and mark:
                    picked += f", {mark}"
            if one["remark"]:
                holds += f" ({one['remark']})"
            lines.append(
                f"| {one['signal']} | {one['timeframe']} | {one['score'] or '-'} | "
                f"{'yes' if one['rare'] else 'no'} | {holds} | {one['trades']:,} | "
                f"{picked} | {'; '.join(one['why_not']) or '-'} |"
            )
        lines.append("")
        for one in report["pick"]:
            if not one["picked"] or not one["final_hold"]:
                continue
            final = one["final_hold"]
            years = final["for_information"]["by_year"].items()
            lines += [
                f"- {one['signal']} {one['timeframe']}: final hold **{final['hold']}**."
                " For information, not a test: "
                + ", ".join(f"{y} {v}" for y, v in years)
                + f", score {final['for_information']['score_2022_2024']}."
            ]
        lines.append("")
    if report["books"]:
        best = report["books_luck"]
        lines += [
            f"**Family books:** {report['books']}, each with its row in the table"
            f" (`BOOK`). By luck alone the best score of {best['rows']} books would be"
            f" about {best.get('best_score_by_luck_median', 'n/a')}, and"
            f" {best.get('best_score_by_luck_1_in_20', 'n/a')} or more one time in 20.",
            "",
        ]
    if report["book_ranking"] is not None:
        lines += [
            "| Book | Timeframe | Members | Score 2022-2024 | Chosen | Why not |",
            "|---|---|---|---:|---|---|",
        ]
        lines += [
            f"| {one['book']} | {one['timeframe']} | {' '.join(one['members'])} | "
            f"{one['score_2022_2024'] or '-'} | {'**yes**' if one['chosen'] else 'no'}"
            f" | {'; '.join(one['why_not']) or '-'} |"
            for one in report["book_ranking"]
        ]
        lines.append("")
    if report["unavailable"]:
        lines += ["**UNAVAILABLE,** and not in the table:", ""]
        lines += [f"- {code}: {why}" for code, why in report["unavailable"].items()]
        lines.append("")
    if report["coincide"]:
        lines += ["**Related signals:** share of their candles on which both speak", ""]
        lines += [f"- {k}: {v or 'no signal'}" for k, v in report["coincide"].items()]
        lines.append("")
    if report["extra_data"]:
        lines += ["**Candles without a taker-buy value**, by date:", ""]
        for coin, parts in report["extra_data"].items():
            for name, counts in parts.items():
                left = {k: v for k, v in counts.items() if isinstance(v, dict) and v}
                said = "; ".join(
                    f"{k.replace('_', ' ')} {dates_text(v)}" for k, v in left.items()
                )
                if said:
                    lines.append(f"- {coin} {name}: {said}")
        lines.append("")
    rules = report["minimums_read_on"]
    lines += [
        "**Small account** (1,000 USDT): "
        + (
            f"Binance's minimums as read on {rules}."
            if rules
            else "not known, no rules"
        ),
        "",
        "**Long trend:** no entry after 2024-10-02, so its 2024 holds nine months of"
        " entries only.",
        "",
    ]
    coins = list(report["data_from"])
    lines += [
        "**From when each coin counts** (UTC): its files have begun and every input of"
        " the signal is warm. Not before 2020-07-01.",
        "",
        "| | " + " | ".join(coin.removesuffix("USDT") for coin in coins) + " |",
        "|---|" + "---|" * len(coins),
        "| *files begin* | " + " | ".join(report["data_from"].values()) + " |",
    ]
    for name, times in report["counts_from"].items():
        cells = (times[coin].removesuffix(" 00:00") for coin in coins)
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    empty = report["candles_without_volume_15m"]
    lines += [
        "",
        "15m candles without volume: "
        + ", ".join(f"{coin} {count}" for coin, count in empty.items())
        + ".",
        "",
        "**How the text was read:**",
        "",
    ]
    lines += [f"- {reading}" for reading in report["readings"]]
    lines += ["", "**Hashes (sha256):**", ""]
    lines += [f"- `{name}`: `{sha}`" for name, sha in report["tables"].items()]
    lines += [
        *(f"- `{name}`: `{t['sha256']}`" for name, t in report["texts"].items()),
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
    *,
    minimums_read_on: str | None = None,
    approvals: Mapping[str, str | None] | None = None,
    extra: Mapping[str, Any] | None = None,
    splits_sha256: str,
) -> str:
    """The table, then the report that names its hash and that of the splits."""
    table = table_file(rows)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{TABLE}.csv").write_bytes(table)
    report = {
        "study": STUDY,
        "label": "SYNTHETIC DATA: no result about any market"
        if market.synthetic
        else "Screened data. Nothing here is called good: only the unseen test says"
        " anything",
        "texts": {
            name: {"at": at, "sha256": sha} for name, (at, sha) in library.TEXTS.items()
        },
        "signals": {
            signal.code: {
                "name": signal.name,
                "part": signal.part,
                "comparison": signal.comparison,
                "control": signal.control,
                "seen": signal.seen,
            }
            for signal in signals
        },
        "code_commit": commit,
        "approvals": dict(approvals or {}),
        "minimums_read_on": minimums_read_on,
        "extra_data": dict(extra or {}),
        "files": dict(market.files),
        "tables": {
            f"{TABLE}.csv": hashlib.sha256(table).hexdigest(),
            SplitTable.NAME: splits_sha256,
        },
        "readings": READINGS
        + (READINGS_2 if any(signal.part > 1 for signal in signals) else ()),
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
        " Refuses unless the approved texts are the pinned ones.",
    )
    command.add_argument("--data", type=Path, default=Path("research-data/futures"))
    out = Path(f"research-output/{STUDY}")
    command.add_argument("--files", type=Path, default=out / f"{FILES_REPORT}.json")
    command.add_argument(
        "--files-sha256", required=True, help="Of the file check's json, as posted"
    )
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    command.add_argument("--out", type=Path, default=out)
    command.add_argument(
        "--parts",
        choices=("1", "all"),
        default="1",
        help="all: with part 2 and addendum 1. Needs --run-approval",
    )
    command.add_argument(
        "--books-only",
        action="store_true",
        help="Only the rows of the family books. Needs --parts all",
    )
    command.add_argument("--run-approval", help="Address of the owner's yes on #516")
    command.add_argument(
        "--pick-approval", help="Address of the owner's yes to the pick; makes it"
    )
    for source in SOURCES.values():
        command.add_argument(f"--{source.name}", type=Path, default=source.folder)
        command.add_argument(
            f"--{source.name}-sha256",
            help="Of its manifest.json. Without it, signals that need it are UNAVAILABLE",
        )
    command.add_argument("--rules", type=Path, default=out / RULES_FILE)
    command.add_argument("--rules-sha256", help="Of Binance's order minimums as stored")


def run_command(args: Any) -> int:
    def work(commit: str) -> None:
        library.require(args.texts)  # before any data file is touched
        signals = [
            one for one in library.LIBRARY if args.parts == "all" or one.part == 1
        ]
        if args.parts == "all":
            library.require_yes(args.run_approval, "the run of part 2 and addendum 1")
        if args.books_only and args.parts != "all":
            raise ReadOnlyError("NEEDS_ALL_PARTS: --books-only goes with --parts all")
        if args.pick_approval is not None:
            library.require_yes(args.pick_approval, "the pick")
            if args.parts != "all":
                raise ReadOnlyError("PICK_TOO_EARLY: the pick is made over all parts")
        low_priority()
        started = time.monotonic()
        rules, read_on = None, None
        if args.rules_sha256:
            rules, read_on = read_rules(args.rules, args.rules_sha256)
        folders = {
            name: Folder(source, getattr(args, name), sha)
            for name, source in SOURCES.items()
            if args.parts == "all" and (sha := getattr(args, f"{name}_sha256"))
        }
        extras = Extras(folders.get("perp"), folders.get("spot"))
        market, extra = load_all(args.data, args.files, args.files_sha256, extras)
        print(f"files read: {time.monotonic() - started:.0f} s", flush=True)

        def say(text: str) -> None:
            print(text, flush=True)

        args.out.mkdir(parents=True, exist_ok=True)
        part = args.out / f"{SplitTable.NAME}.part"
        with part.open("wb") as handle:
            splits = SplitTable(handle)
            rows, beside = run(
                market,
                signals,
                args.texts,
                say,
                run_approval=args.run_approval,
                pick_approval=args.pick_approval,
                with_pick=args.pick_approval is not None,
                minimums=rules,
                splits=splits,
                books_only=args.books_only,
            )
        os.replace(part, args.out / SplitTable.NAME)
        write(
            args.out,
            market,
            signals,
            rows,
            beside,
            commit,
            minimums_read_on=read_on,
            approvals={"run": args.run_approval, "pick": args.pick_approval},
            extra=extra,
            splits_sha256=splits.sha.hexdigest(),
        )
        sys.stdout.write(
            f"{len(rows):,} rows in {time.monotonic() - started:.0f} s. Wrote"
            f" {REPORT}.md, {REPORT}.json and two tables in the output folder.\n"
        )

    folders = (args.data, args.files, args.texts, args.out, args.perp, args.spot)
    return guarded(work, (*folders, args.rules))
