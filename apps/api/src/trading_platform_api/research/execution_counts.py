"""6a, execution counts: how often the practice tracker's fill rules and missing
1m candles could matter (#516).

Part A of ``claude-note:execution-counts-and-cost-measure`` (second issue,
issuecomment-8022975529). BTCUSDT and ETHUSDT only. Counts, shares and two rough
scales; no R of any trade, no average. Read-only: it reads the finished output
of ``practice-signal-targets-v1`` and of the development window of
``futures-orderflow-full-v1``, first proves that both are the posted ones, and
writes its own report only.

The stored signal list is used, not rebuilt. Exits come from that study's own
walker (``signal_targets.walk``), cancels from v1's tracker (``rules.track``).
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from typing import Any

from trading_platform_api.practice_signals import rules
from trading_platform_api.practice_signals.rules import MINUTE, Bar
from trading_platform_api.research import orderflow23 as s23
from trading_platform_api.research import signal_targets as st
from trading_platform_api.research import signal_targets_run as run
from trading_platform_api.research.orderflow0_sources import (
    DATA_ENV,
    file_sha256,
    setting,
)
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)
from trading_platform_api.research.signal_targets import Signal

BUILD_TEXT = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-8022975529"
)
REPORT = "execution-counts"
LABEL = "RESEARCH - counts only; no trade result and no average"
COINS = ("BTCUSDT", "ETHUSDT")

# A1: (created, entered) as posted in issuecomment-7961801691.
POSTED: dict[tuple[str, str], tuple[int, int]] = {
    ("BTCUSDT", "development"): (985, 554),
    ("ETHUSDT", "development"): (1511, 857),
    ("BTCUSDT", "sealed"): (332, 180),
    ("ETHUSDT", "sealed"): (857, 479),
}
# A4: BTC and ETH trades per cell as posted in issuecomment-8002345606.
POSTED_FLOW: dict[str, tuple[int, int]] = {
    "A1 15m": (46, 131),
    "A1 1h": (179, 373),
    "A1 4h": (161, 148),
    "A1 1d": (26, 33),
    "A2 15m": (148, 435),
    "A2 1h": (322, 613),
    "A2 4h": (178, 197),
    "A2 1d": (28, 34),
    "A3 15m": (13, 44),
    "A3 1h": (85, 151),
    "A3 4h": (52, 51),
}
# The two finished runs, as posted (issuecomment-7961801691, -7964369298, -8002345606).
TARGETS_MANIFEST = "71e51cf500b7249dec2d63b0a652232356a01b2a4f3d1ff67325cdc673b9ef09"  # pragma: allowlist secret
TARGETS_FREEZE = "e1a49fddf432badd15a2f8ada44e67c1a2d81e0351951310d8482672f0f3ca59"  # pragma: allowlist secret
FLOW_FREEZE = "287405685cc90b826a2f5d485405fd25679104ce25b2591b0a5ec7e14abebf66"  # pragma: allowlist secret
FLOW_COMMIT = "f7616679a63af8cbf06c46550fc974e5aeb91b9e"  # pragma: allowlist secret

BOOKED_LOSS = Decimal("1.11")  # A5: 1R plus the most a stop's costs can reach, in R
LIMIT = Decimal("0.01")  # A6
WINDOWS = tuple(st.WINDOWS)
SETS = ("1a+1b", "2-v1", "2-C", "3a")


# ---- one signal ---------------------------------------------------------------------


@dataclass(frozen=True)
class Entered:
    """What the text asks about one entered trade. No price and no R is kept."""

    key: tuple[str, ...]
    coin: str
    window: str
    entry_at: datetime
    stop_minute: str | None  # A2: "1a", "1b" or "1c"
    reached: Mapping[str, str | None]  # A3, per target: "below", "open" or None
    past_c: bool  # A3: the entry minute opens at or beyond rule C's target
    stop_and_target: Mapping[str, bool]  # A3: low <= stop and high >= target
    distance: Mapping[str, Decimal]  # planned target distance, in R
    missing: Mapping[str, int]  # A4: minutes missing from the entry to the exit
    waiting_missing: int

    def within(self, name: str) -> bool:
        if name == "1a+1b":
            return self.stop_minute in ("1a", "1b")
        if name == "3a":
            return self.missing["v1"] > 0
        return self.reached[name.removeprefix("2-")] is not None


def signal_minutes(archive: st.Archive, signal: Signal) -> list[Bar]:
    """The published minutes from the start of tracking to the latest exit, and
    the first one after it (as the targets study reads them)."""
    bound = signal.latest_exit()
    minutes = list(archive.minutes_from(signal.closed_at + MINUTE, bound))
    after = next(archive.minutes_from(bound, archive.last), None)
    return minutes if after is None else [*minutes, after]


def entered(signal: Signal, minutes: Sequence[Bar], c_target: Decimal) -> Entered:
    assert signal.entry_at is not None and signal.target is not None
    raw = next((bar for bar in minutes if bar.open_time == signal.entry_at), None)
    if raw is None:
        raise ReadOnlyError(f"{signal.key}: its entry minute is not in the 1m files")
    sign = signal.sign
    bar = raw if sign == 1 else raw.mirrored()
    entry, stop = sign * signal.entry, sign * signal.stop
    if bar.high < entry or signal.fill != sign * max(entry, bar.open):
        raise ReadOnlyError(f"{signal.key}: its entry minute does not show the entry")
    stop_minute = None
    if bar.low <= stop:
        stop_minute = "1a" if bar.open <= stop else "1b" if bar.open < entry else "1c"
    reached: dict[str, str | None] = {}
    both, distance, missing = {}, {}, {}
    for name, target in (("v1", signal.target), ("C", c_target)):
        aim = sign * target
        hit = bar.open < aim and bar.low > stop and bar.high >= aim
        reached[name] = ("below" if bar.open < entry else "open") if hit else None
        both[name] = bar.low <= stop and bar.high >= aim
        distance[name] = (aim - entry) / signal.risk
        missing[name] = st.walk(signal, minutes, target).missing
    return Entered(
        signal.key,
        signal.coin,
        signal.window,
        signal.entry_at,
        stop_minute,
        reached,
        bar.open >= sign * c_target,
        both,
        distance,
        missing,
        st.skipped_before_entry(signal, minutes),
    )


def waiting_missing(signal: Signal, minutes: Sequence[Bar]) -> int:
    """A cancelled signal: minutes not published while it waited."""
    events = rules.track(signal.track_plan(), minutes)
    if len(events) != 1 or (events[0].state, events[0].reason) != (
        "CANCELLED",
        signal.reason,
    ):
        raise ReadOnlyError(f"{signal.key}: v1's tracker does not cancel it as stored")
    start, end = signal.closed_at + MINUTE, events[0].at
    seen = sum(start <= bar.open_time < end for bar in minutes)
    return max((end - start) // MINUTE, 0) - seen


# ---- the practice signals -----------------------------------------------------------


@dataclass
class Practice:
    created: Counter[tuple[str, str]]
    past_target: Counter[tuple[str, str]]  # 1t
    waiting: Counter[tuple[str, str]]  # created signals with a missing waiting minute
    waiting_minutes: Counter[tuple[str, str]]
    trades: list[Entered]


def read_practice(data: Path, out: Path) -> tuple[Practice, dict[str, str]]:
    manifest = st.read_manifest(data)
    if st.manifest_sha256(manifest) != TARGETS_MANIFEST:
        raise ReadOnlyError("the targets data folder is not the posted one")
    counts = run.earlier(out, "counts", manifest)
    freeze = run.earlier(out, "freeze", manifest)
    if run.sha256(out / f"{run.PREFIX}-freeze.json") != TARGETS_FREEZE:
        raise ReadOnlyError("the targets freeze record is not the posted one")
    ticks = st.read_ticks(data)
    found = Practice(Counter(), Counter(), Counter(), Counter(), [])
    lists = {coin: run.load_signals(out, counts, coin) for coin in COINS}
    chosen = {
        coin: [s for s in signals if s.kind == "v1" and s.window]
        for coin, signals in lists.items()
    }
    check_posted(s for signals in chosen.values() for s in signals)
    for coin, signals in chosen.items():
        archive = st.Archive(data, coin)
        for signal in sorted(signals, key=lambda s: s.closed_at):
            cell = (coin, signal.window)
            found.created[cell] += 1
            minutes = signal_minutes(archive, signal)
            if signal.state == "TRIGGERED":
                d = Decimal(freeze["d"][f"{signal.setup} {signal.timeframe}"])
                aim = st.c_target(signal, d, ticks[coin])
                trade = entered(signal, minutes, aim)
                found.trades.append(trade)
                lost = trade.waiting_missing
            else:
                found.past_target[cell] += signal.reason == "OPENED_BEYOND_TARGET"
                lost = waiting_missing(signal, minutes)
            found.waiting[cell] += lost > 0
            found.waiting_minutes[cell] += lost
    inputs = {
        "targets_data_manifest": TARGETS_MANIFEST,
        "targets_freeze": TARGETS_FREEZE,
        **{f"signal_list_{coin}": counts["signal_files"][coin] for coin in COINS},
    }
    return found, inputs


def check_posted(signals: Iterable[Signal]) -> None:
    """A1's first check, before any candle is read."""
    created: Counter[tuple[str, str]] = Counter()
    triggered: Counter[tuple[str, str]] = Counter()
    for s in signals:
        created[(s.coin, s.window)] += 1
        triggered[(s.coin, s.window)] += s.state == "TRIGGERED"
    got = {cell: (created[cell], triggered[cell]) for cell in created}
    if got != POSTED:
        raise ReadOnlyError(f"POSTED_COUNTS_DIFFER: practice signals {got}")


# ---- the order-flow records ---------------------------------------------------------


@dataclass(frozen=True)
class Flow:
    cell: str
    coin: str
    side: str
    entry_at: datetime
    exit_at: datetime  # the minute the position left in
    missing: int  # entry and exit minute included
    entry_missing: bool
    exit_missing: bool

    @property
    def trade(self) -> tuple[Any, ...]:
        return (self.coin, self.side, self.entry_at, self.exit_at)


IN_MINUTE = ("STOP", "TARGET", "END_OF_WINDOW")  # recorded as out at the minute's end
AT_OPEN = ("STOP_GAP", "TIME")  # recorded as out at the minute's open


def flow_record(cell: str, trade: Mapping[str, Any], market: s23.Market) -> Flow:
    reason = trade["reason"]
    if reason not in IN_MINUTE + AT_OPEN:
        raise ReadOnlyError(f"{cell}: an exit this count does not know: {reason}")
    first = (trade["entry_time"] - market.start) // s23.MINUTE_MS
    last = (trade["exit_time"] - market.start) // s23.MINUTE_MS - (reason in IN_MINUTE)
    if not 0 <= first <= last < len(market.minutes):
        raise ReadOnlyError(f"{cell}: a record lies outside the development window")
    gone = [market.minutes[at] is None for at in range(first, last + 1)]
    return Flow(
        cell,
        trade["coin"],
        trade["side"],
        st.EPOCH + timedelta(milliseconds=market.ms(first)),
        st.EPOCH + timedelta(milliseconds=market.ms(last)),
        sum(gone),
        gone[0],
        gone[-1],
    )


def read_flow(root: Path) -> tuple[list[Flow], dict[str, str]]:
    """The development records only; no sealed-window file is opened."""
    s23.check()
    records: list[Flow] = []
    inputs = {"orderflow_freeze": FLOW_FREEZE, "orderflow_code_commit": FLOW_COMMIT}
    results = {}
    for coin in COINS:
        path = s23.coin_path(root, coin)
        if not path.is_file():
            raise ReadOnlyError(f"the order-flow result of {coin} is not on disk")
        result = json.loads(path.read_text("utf-8"))
        if (result["freeze_sha256"], result["code_commit"]) != (
            FLOW_FREEZE,
            FLOW_COMMIT,
        ):
            raise ReadOnlyError(
                f"the order-flow result of {coin} is not the posted one"
            )
        results[coin] = result
        inputs[f"orderflow_result_{coin}"] = file_sha256(path)
    got = {
        cell: tuple(len(results[c]["cells"][cell]["trades"]) for c in COINS)
        for cell in s23.TRADING_CELLS
    }
    if got != POSTED_FLOW:
        raise ReadOnlyError(f"POSTED_COUNTS_DIFFER: order flow {got}")
    for coin in COINS:
        market = s23.load_market(root, coin, [])
        for cell in s23.TRADING_CELLS:
            records += [
                flow_record(cell, trade, market)
                for trade in results[coin]["cells"][cell]["trades"]
            ]
    return records, inputs


# ---- counting -----------------------------------------------------------------------


def share(count: int, of: int) -> dict[str, Any]:
    percent = None if not of else format(round(Decimal(100 * count) / of, 3), "f")
    return {"count": count, "of": of, "percent": percent}


def concentration(rows: Sequence[Entered | Flow]) -> dict[str, Any]:
    """A7: by coin, by calendar year, and the largest calendar month (UTC, by
    the entry minute)."""
    months = Counter(f"{row.entry_at:%Y-%m}" for row in rows)
    top = min(months, key=lambda m: (-months[m], m)) if months else None
    return {
        "count": len(rows),
        "by_coin": {coin: sum(r.coin == coin for r in rows) for coin in COINS},
        "by_year": dict(sorted(Counter(str(r.entry_at.year) for r in rows).items())),
        "largest_month": None
        if top is None
        else {"month": top, **share(months[top], len(rows))},
    }


def scale(trades: Sequence[Entered], name: str) -> str | None:
    """A5: rough scales in R per entered trade. Not a bound, not an effect."""
    if not trades:
        return None
    rows = [t for t in trades if t.within(name)]
    if name == "1a+1b":
        total = BOOKED_LOSS * len(rows)
    else:
        rule = name.removeprefix("2-")
        total = sum((BOOKED_LOSS + t.distance[rule] for t in rows), Decimal(0))
    return format(round(total / len(trades), 5), "f")


def practice_cell(found: Practice, coins: Sequence[str], windows: Sequence[str]) -> Any:
    cells = [(c, w) for c in coins for w in windows]
    trades = [t for t in found.trades if (t.coin, t.window) in cells]
    created, n = sum(found.created[c] for c in cells), len(trades)

    def total(counter: Counter[tuple[str, str]]) -> int:
        return sum(counter[c] for c in cells)

    def reached(rule: str) -> dict[str, Any]:
        both = sum(t.stop_and_target[rule] for t in trades)
        return {
            "judged": share(sum(t.within(f"2-{rule}") for t in trades), n),
            "opened_below_entry": sum(t.reached[rule] == "below" for t in trades),
            "opened_from_entry_to_target": sum(
                t.reached[rule] == "open" for t in trades
            ),
            "stop_and_target_order_unknown": both,
        }

    kinds = Counter(t.stop_minute for t in trades)
    return {
        "created": created,
        "entered": n,
        "count_1": {
            **{kind: kinds[kind] for kind in ("1a", "1b", "1c")},
            "judged": share(kinds["1a"] + kinds["1b"], n),
            "1t": total(found.past_target),
        },
        "count_2_v1": reached("v1"),
        "count_2_C": reached("C") | {"2-C-past": sum(t.past_c for t in trades)},
        "count_3a": {
            "judged": share(sum(t.missing["v1"] > 0 for t in trades), n),
            "rule_C_walk": share(sum(t.missing["C"] > 0 for t in trades), n),
            "missing_while_waiting": share(total(found.waiting), created),
            "missing_minutes": {
                "v1_walk": sum(t.missing["v1"] for t in trades),
                "rule_C_walk": sum(t.missing["C"] for t in trades),
                "waiting": total(found.waiting_minutes),
            },
        },
        "scales_r_per_entered_trade": {
            name: scale(trades, name) for name in SETS if name != "3a"
        },
    }


def flow_cell(rows: Sequence[Flow]) -> dict[str, Any]:
    return {
        "judged": share(sum(r.missing > 0 for r in rows), len(rows)),
        "exit_minute_missing": sum(r.exit_missing for r in rows),
        "entry_minute_missing": sum(r.entry_missing for r in rows),
    }


def build(
    found: Practice, records: Sequence[Flow], inputs: Mapping[str, str], commit: str
) -> dict[str, Any]:
    trades = found.trades
    practice = {
        f"{'+'.join(c[:3] for c in coins)} {'+'.join(windows)}": practice_cell(
            found, coins, windows
        )
        for coins in (*((c,) for c in COINS), COINS)
        for windows in (*((w,) for w in WINDOWS), WINDOWS)
    }
    everything = practice["BTC+ETH development+sealed"]
    members = {name: {t.key for t in trades if t.within(name)} for name in SETS}
    gaps = [r for r in records if r.missing]
    in_cell = {c: {r.trade for r in gaps if r.cell == c} for c in s23.TRADING_CELLS}
    judged = {
        "1a+1b": everything["count_1"]["judged"],
        "2-v1": everything["count_2_v1"]["judged"],
        "2-C": everything["count_2_C"]["judged"],
        "3a": everything["count_3a"]["judged"],
        "3b": flow_cell(records)["judged"],
    }
    over = [k for k, v in judged.items() if Decimal(v["count"]) >= LIMIT * v["of"]]
    return {
        "report": REPORT,
        "label": LABEL,
        "build_text": BUILD_TEXT,
        "windows": {w: [d.isoformat() for d in st.WINDOWS[w]] for w in WINDOWS},
        "posted_counts_reproduced": True,
        "judged": judged,
        "at_or_over_1_percent": over,
        "conclusion": (
            f"at or over 1%: {', '.join(over)}; a new tracker version needs its own"
            " owner approval before any new study uses the tracker"
            if over
            else "infrequent; financial effect unresolved"
        ),
        "practice": practice,
        "practice_distinct": {
            "trades_in_at_least_one": len(set().union(*members.values())),
            "overlaps": {
                f"{a} and {b}": len(members[a] & members[b])
                for a, b in combinations(SETS, 2)
            },
            "concentration": {
                name: concentration([t for t in trades if t.within(name)])
                for name in SETS
            },
        },
        "orderflow": {
            "all": flow_cell(records),
            "by_coin": {
                c: flow_cell([r for r in records if r.coin == c]) for c in COINS
            },
            "by_cell": {
                c: flow_cell([r for r in records if r.cell == c])
                | {"concentration": concentration([r for r in gaps if r.cell == c])}
                for c in s23.TRADING_CELLS
            },
            "concentration": concentration(gaps),
            "distinct_trades": len({r.trade for r in gaps}),
            "overlaps": {
                f"{a} and {b}": len(in_cell[a] & in_cell[b])
                for a, b in combinations(s23.TRADING_CELLS, 2)
                if in_cell[a] & in_cell[b]
            },
        },
        "inputs_sha256": dict(inputs),
        "code_commit": commit,
    }


# ---- the report ---------------------------------------------------------------------


def table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    return [
        "| " + " | ".join(head) + " |",
        "|---" * len(head) + "|",
        *("| " + " | ".join(str(cell) for cell in row) + " |" for row in rows),
        "",
    ]


def shown(cell: Mapping[str, Any]) -> str:
    if cell["percent"] is None:
        return f"{cell['count']} of 0"
    return f"{cell['count']:,} of {cell['of']:,} ({cell['percent']}%)"


def spread_out(name: str, c: Mapping[str, Any]) -> list[Any]:
    top = c["largest_month"]
    return [
        name,
        c["count"],
        ", ".join(f"{coin[:3]} {n}" for coin, n in c["by_coin"].items()),
        ", ".join(f"{year}: {n}" for year, n in c["by_year"].items()) or "none",
        "none" if top is None else f"{top['month']}: {shown(top)}",
    ]


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    cells, flow = report["practice"], report["orderflow"]
    distinct = report["practice_distinct"]
    month_head = ("Count", "Trades", "By coin", "By year", "Largest calendar month")
    lines = [
        "# 6a: execution counts",
        "",
        f"_{report['label']}_",
        "",
        f"**Result: {report['conclusion']}.**",
        "",
        "The posted counts were reproduced first (practice signals per coin and "
        "window; order-flow trades per cell). BTCUSDT and ETHUSDT only.",
        "",
        "## Judged figures (the line is 1%)",
        "",
        *table(
            ("Figure", "Count and share"),
            [(name, shown(v)) for name, v in report["judged"].items()],
        ),
        "A candle that touches a price shows the price was reached, not that an "
        "order would have been filled there.",
        "",
        "## Count 1: stop and entry in the same waiting minute",
        "",
        *table(
            (
                "Coin and window",
                "Entered",
                "1a",
                "1b",
                "1c",
                "1a+1b",
                "1t (not judged)",
            ),
            [
                (
                    name,
                    f"{c['entered']:,}",
                    *(c["count_1"][k] for k in ("1a", "1b", "1c")),
                    shown(c["count_1"]["judged"]),
                    c["count_1"]["1t"],
                )
                for name, c in cells.items()
            ],
        ),
        "1a opened at or beyond the stop; 1b between stop and entry; 1c at or beyond "
        "the entry. 1t: waiting minutes that open at or beyond the target "
        "(cancelled, never booked).",
        "",
        "## Count 2: target reached in the entry minute",
        "",
    ]
    for name, key in (("v1's target", "count_2_v1"), ("rule C's target", "count_2_C")):
        lines += [
            f"### {name}",
            "",
            *table(
                (
                    "Coin and window",
                    "Judged",
                    "Opened below the entry",
                    "Opened from entry to target",
                    "Stop and target, order unknown (not judged)",
                    "Opened past the target (not judged)",
                ),
                [
                    (
                        where,
                        shown(c[key]["judged"]),
                        c[key]["opened_below_entry"],
                        c[key]["opened_from_entry_to_target"],
                        c[key]["stop_and_target_order_unknown"],
                        c[key].get("2-C-past", "none by rule"),
                    )
                    for where, c in cells.items()
                ],
            ),
        ]
    lines += [
        "## Count 3a: missing 1m candles, practice signals",
        "",
        *table(
            (
                "Coin and window",
                "v1's walk (judged)",
                "Rule C's walk",
                "Created signals, while waiting",
                "Missing minutes: v1, C, waiting",
            ),
            [
                (
                    where,
                    shown(c["count_3a"]["judged"]),
                    shown(c["count_3a"]["rule_C_walk"]),
                    shown(c["count_3a"]["missing_while_waiting"]),
                    ", ".join(
                        f"{n:,}" for n in c["count_3a"]["missing_minutes"].values()
                    ),
                )
                for where, c in cells.items()
            ],
        ),
        "## Count 3b: missing 1m klines, order flow (development window only)",
        "",
        *table(
            ("Cell", "Judged", "Exit minute missing", "Entry minute missing"),
            [
                (
                    name,
                    shown(c["judged"]),
                    c["exit_minute_missing"],
                    c["entry_minute_missing"],
                )
                for name, c in (
                    ("all", flow["all"]),
                    *flow["by_coin"].items(),
                    *flow["by_cell"].items(),
                )
            ],
        ),
        "## Rough scales (R per entered trade): not bounds, not the effect of a fix",
        "",
        *table(
            ("Coin and window", "Scale 1 (1a+1b)", "Scale 2, v1", "Scale 2, rule C"),
            [
                (where, *c["scales_r_per_entered_trade"].values())
                for where, c in cells.items()
            ],
        ),
        "Both hold everything else fixed. Removing a false entry changes the number "
        "of trades and can free a place for another signal. A trade later stopped "
        "through a price jump was booked at more than 1R of loss.",
        "",
        "## Distinct trades, overlaps and concentration",
        "",
        f"Entered trades in at least one of {', '.join(SETS)}: "
        f"**{distinct['trades_in_at_least_one']}**.",
        "",
        *table(("In both", "Trades"), distinct["overlaps"].items()),
        *table(
            month_head,
            [spread_out(k, c) for k, c in distinct["concentration"].items()],
        ),
        f"3b: {flow['distinct_trades']} distinct trades (same coin, side, entry and "
        "exit minute count once across cells).",
        "",
        *table(("In both cells", "Trades"), flow["overlaps"].items() or [("none", 0)]),
        *table(
            month_head,
            [
                spread_out("3b, all cells", flow["concentration"]),
                *(
                    spread_out(k, c["concentration"])
                    for k, c in flow["by_cell"].items()
                ),
            ],
        ),
        "Years and months are UTC, by the entry minute.",
        "",
        f"- Build text: {report['build_text']}",
        f"- Code commit: `{report['code_commit']}`",
        f"- Report json sha256: `{digest}`",
        *(f"- {name}: `{v}`" for name, v in report["inputs_sha256"].items()),
        "",
    ]
    return "\n".join(lines)


# ---- the command --------------------------------------------------------------------


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "execution-counts",
        help="6a (#516): counts of the tracker's same-minute cases and of missing"
        " 1m candles, BTC and ETH. Read-only.",
    )
    command.add_argument(
        "--data", type=Path, default=Path("research-data/signal-targets")
    )
    command.add_argument(
        "--targets-out", type=Path, default=Path("research-output/signal-targets")
    )
    command.add_argument(
        "--orderflow-data", type=Path, help=f"Default: {DATA_ENV} (or .env)"
    )
    command.add_argument("--env-file", type=Path, default=Path(".env"))
    command.add_argument(
        "--out", type=Path, default=Path("research-output/execution-counts")
    )


def run_command(args: Any) -> int:
    given = args.orderflow_data or setting(DATA_ENV, args.env_file)
    root = Path(given) if given else None

    def work(commit: str) -> None:
        if root is None or not root.is_dir():  # never created here
            raise ReadOnlyError(f"the order-flow data folder is not set: {DATA_ENV}")
        records, flow_inputs = read_flow(root)
        print("order-flow counts reproduced", flush=True)
        found, inputs = read_practice(args.data, args.targets_out)
        print("practice-signal counts reproduced", flush=True)
        report = build(found, records, inputs | flow_inputs, commit)
        _, text = write_pair(args.out, REPORT, report, to_markdown)
        print(text)
        print(f"wrote {REPORT}.json and {REPORT}.md in the output folder")

    return guarded(work, (args.data, args.targets_out, args.out, root))
