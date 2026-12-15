"""Track A: the read-only ``absorption`` diagnostic (descriptive only).

Specified in ``claude-note:orderflow-a-sealed-tests`` (#516 comment
7744164411, section 3) and approved in ``owner-answer:orderflow-a-screen-review``
("3 yes"). Inputs approved by the owner on 2026-12-15: the sandbox events file,
the sandbox base-trades file (net at 1x) and the run's own cut 2021-2023 1h
klines (the signal bar's close). No footprint is read and nothing is
downloaded.

It is **not an idea**: nothing is written to ``screened-ideas.jsonl``, no trial
ledger row, N stays 44, and it cannot affect graduation. No tests, no
p-values, no verdict text: counts are shown beside every rate.

Per event (longs; shorts mirror), as ``orderflow_screen.features`` computes
``absorption``:

- ``progress_raw`` = side x (signal-bar close - L) / ATR14;
- ``progress`` = max(``progress_raw``, 0.1) (the floor);
- ``share`` = ``absorption`` x ``progress``: the signal bar's own-side value in
  the row containing L and every row beyond it / all own-side value. The
  screen stored ``absorption`` = share / progress at 40 significant digits, so
  this ``share`` equals the footprint sum to within that rounding.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path
from typing import Any

from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research import orderflow_screen as ofs
from trading_platform_api.research import short_term as st
from trading_platform_api.research import statistics_v2 as v2
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.provenance import Git, code_commit, run_git
from trading_platform_api.research.report import StudyError

D = Decimal
LABEL = "RESEARCH_SIMULATION_ONLY - descriptive diagnostic, not an idea, no verdict"
SOURCE_NOTE = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7744164411"
)
# The sandbox outputs as recorded on #516 (comment 7743694600, the sandbox run).
EVENTS_SHA256 = "66dc2acfe21ce179e88ec51113437f14158f9248fe1b876e2b78584025fa5dc3"  # pragma: allowlist secret
BASE_TRADES_SHA256 = "94a232b55d297014644781ed57d488d93f574a898a802868b663030ca343b672"  # pragma: allowlist secret
# The graduation record as posted on #516 (comment 7744235736).
GRADUATION_SHA256 = "ae26576ede75be6bf80bfb378010699d3e12e8dc84d65a9730d81b6a4f1e63bc"  # pragma: allowlist secret
CAPITAL = D(1000)
SLEEVE = D(6)  # one sixth of equity per coin
DAY_MS = 24 * HOUR_MS
END_OF_DATA = "END_OF_SET"  # the replay's close of a trade open when the data end
FOLDER = "diagnostics"
NAME = "absorption-diagnostic"
YEARS = tuple(str(y) for y in ofs.YEARS)
G = ("G1", "G2", "G3")
S = ("S1", "S2", "S3")
START_MS = int(
    datetime.fromisoformat(ofs.SANDBOX_START).replace(tzinfo=UTC).timestamp() * 1000
)
END_MS = int(
    datetime.fromisoformat(ofs.SANDBOX_END_EXCLUSIVE).replace(tzinfo=UTC).timestamp()
    * 1000
)

# coin -> {signal-bar open ms: Level}; injectable for tests.
LevelLoader = Callable[[Path, str], dict[int, ofs.Level]]


def _ms(text: str) -> int:
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000)


def _year(ms: int) -> str:
    return str(datetime.fromtimestamp(ms / 1000, UTC).year)


def _cuts(rule: dict[str, Any]) -> dict[str, tuple[Decimal, Decimal]]:
    return {c: (D(a), D(b)) for c, (a, b) in rule["cuts_per_coin"].items()}


def _verified(path: Path, expected: str) -> dict[str, Any]:
    """Read a file only after its sha256 matches the value recorded on #516."""
    raw = path.read_bytes() if path.is_file() else b""
    found = sha256(raw).hexdigest()
    if found != expected:
        raise StudyError(
            f"{path.name}: sha256 {found if raw else '(missing)'} is not the one"
            f" recorded on #516 ({expected}); nothing was read or written"
        )
    document: dict[str, Any] = json.loads(raw.decode("utf-8"))
    return document


def kline_levels(root: Path, coin: str) -> dict[int, ofs.Level]:
    """The signal-bar levels from the run's cut 1h klines (sandbox-inputs),
    validated with IF1's reader; any 2024+ row refuses."""
    path = if1.kline_path(root, coin, "klines", st.BASE_INTERVAL)
    check = if1.check_file(path, coin, "klines", st.BASE_INTERVAL)
    if check.last_ms >= END_MS:
        raise StudyError(f"{coin} klines_1h: holds a row at or after 2024-01-01")
    levels, _bars = ofs.hourly(root, coin, {"klines_1h": check}, END_MS)
    return levels


def _exit_inside(trade: dict[str, Any]) -> bool:
    """An exit inside 2021-2023, or the replay's end-of-data close of a trade
    still open when the cut data end (exit time exactly 2024-01-01 00:00 UTC,
    reason END_OF_SET); any later exit refuses."""
    leave = int(trade["exit_ms"])
    if START_MS <= leave < END_MS:
        return True
    return leave == END_MS and trade.get("reason") == END_OF_DATA


def _cell() -> dict[str, Any]:
    return {"trades": 0, "holds": 0, "net_sum": D(0)}


def _add(cell: dict[str, Any], row: dict[str, Any]) -> None:
    cell["trades"] += 1
    cell["holds"] += int(row["holds"])
    cell["net_sum"] += row["net"]


def _show(cell: dict[str, Any]) -> dict[str, Any]:
    n = cell["trades"]
    return {
        "trades": n,
        "holds": cell["holds"],
        "hold_rate": None if not n else D(cell["holds"]) / D(n),
        "net_sum": cell["net_sum"],
        "net_per_trade": None if not n else cell["net_sum"] / D(n),
    }


def _bucket(
    value: Decimal, cuts: tuple[Decimal, Decimal], names: tuple[str, ...]
) -> str:
    return names[0] if value < cuts[0] else names[1] if value < cuts[1] else names[2]


def _by_year(
    rows: list[dict[str, Any]], key: str, names: tuple[str, ...]
) -> dict[str, Any]:
    """Per tercile: all years pooled and each year."""
    table: dict[str, dict[str, dict[str, Any]]] = {
        n: {k: _cell() for k in ("all", *YEARS)} for n in names
    }
    for row in rows:
        _add(table[row[key]]["all"], row)
        _add(table[row[key]][row["year"]], row)
    return {n: {k: _show(c) for k, c in v.items()} for n, v in table.items()}


def join(
    events: dict[str, Any],
    base: dict[str, Any],
    levels: dict[str, dict[int, ofs.Level]],
) -> list[dict[str, Any]]:
    """One row per event: coin, year, side, holds, net (1x, base exit), the
    stored absorption, progress_raw, progress and share. Refuses any 2024+
    row, a missing base trade, or a level/ATR that differs from the event's."""
    trades: dict[tuple[str, int], dict[str, Any]] = {}
    wider: dict[tuple[str, int], dict[str, Any]] = {}
    for key, items in (base.get("trades") or {}).items():
        coin, _, cost = key.partition(":")
        found = trades if cost == "1x" else wider if cost == "1.5x" else None
        if found is None:
            continue
        for item in items:
            found[(coin, int(item["signal_close_ms"]))] = item
    rows = []
    problems: list[str] = []
    for event in events.get("events") or []:
        coin, close_ms = event["coin"], _ms(event["signal_close"])
        where = f"{coin} {event['signal_close']}"
        trade = trades.get((coin, close_ms))
        if trade is None:
            problems.append(f"{where}: no 1x base trade")
            continue
        entry, leave = int(trade["entry_ms"]), int(trade["exit_ms"])
        other = wider.get((coin, close_ms))
        if not (
            START_MS <= close_ms < END_MS
            and START_MS <= entry < END_MS
            and all(
                _exit_inside(item)
                for item in (trade, *(() if other is None else (other,)))
            )
        ):
            raise StudyError(f"{where}: outside 2021-2023 (sealed rows are refused)")
        level = levels[coin].get(close_ms - HOUR_MS)
        side = int(event["side"])
        edge = None if level is None else level.high if side > 0 else level.low
        atr = None if event.get("atr14") is None else D(event["atr14"])
        if level is None or edge != D(event["level"]) or level.atr != atr:
            problems.append(f"{where}: the klines' level or ATR14 is not the event's")
            continue
        assert edge is not None
        raw = None if atr is None or atr <= 0 else side * (level.close - edge) / atr
        progress = None if raw is None else max(raw, ofs.ABSORPTION_FLOOR)
        absorption = None if event.get("absorption") is None else D(event["absorption"])
        share = (
            None if absorption is None or progress is None else absorption * progress
        )
        rows.append(
            {
                "coin": coin,
                "year": _year(entry),
                "side": side,
                "holds": bool(event["holds_6h"]),
                "net": D(trade["net"]),
                "net_1_5x": None if other is None else D(other["net"]),
                "entry_ms": entry,
                "exit_ms": leave,
                # An end-of-data close at 2024-01-01 00:00 is realised on 2023-12-31.
                "exit_day_ms": (leave - 1 if leave == END_MS else leave)
                - (leave - 1 if leave == END_MS else leave) % DAY_MS,
                "end_of_data_1x": trade.get("reason") == END_OF_DATA,
                "end_of_data_1_5x": other is not None
                and other.get("reason") == END_OF_DATA,
                "values": {
                    f: None if event.get(f) is None else D(event[f])
                    for f in ofs.FEATURES
                },
                "absorption": absorption,
                "progress_raw": raw,
                "progress": progress,
                "share": share,
            }
        )
    if problems:
        raise StudyError(
            f"{len(problems)} event(s) do not match the sandbox files: "
            + "; ".join(problems[:10])
        )
    return rows


def tables(rows: list[dict[str, Any]], record: dict[str, Any]) -> dict[str, Any]:
    """Tables 1-5 of the spec, on events with a defined ``absorption``; the
    absorption tiers use the graduation record's frozen cuts."""
    frozen = _cuts(record["score"])
    used = [r for r in rows if r["absorption"] is not None]
    coins = sorted({r["coin"] for r in used})
    if set(coins) - set(frozen):
        raise StudyError("the graduation record has no absorption cuts for some coin")
    cuts: dict[str, dict[str, Any]] = {}
    for coin in coins:
        mine = [r for r in used if r["coin"] == coin]
        if len(mine) < 9:
            raise StudyError(f"{coin}: fewer than nine events, no nine cells")
        found = {
            name: st.tercile_cuts([r[name] for r in mine])
            for name in ("absorption", "progress", "share")
        }
        cuts[coin] = {
            "tier_frozen": frozen[coin],
            "tier_recomputed_matches_record": found["absorption"] == frozen[coin],
            "G": found["progress"],
            "S": found["share"],
        }
        for r in mine:
            r["tier"] = _bucket(r["absorption"], frozen[coin], ofs.TIERS)
            r["G"] = _bucket(r["progress"], found["progress"], G)
            r["S"] = _bucket(r["share"], found["share"], S)
        for g in G:
            inner = [r for r in mine if r["G"] == g]
            if len(inner) < 3:
                raise StudyError(
                    f"{coin} {g}: fewer than three events, no share terciles"
                )
            within = st.tercile_cuts([r["share"] for r in inner])
            cuts[coin][f"S_within_{g}"] = within
            for r in inner:
                r["S_in_G"] = _bucket(r["share"], within, S)
    nine: dict[str, Any] = {}
    gaps: dict[str, Any] = {}
    for scope in ("all", *YEARS):
        part = [r for r in used if scope == "all" or r["year"] == scope]
        grid = {g: {s: _cell() for s in S} for g in G}
        for r in part:
            _add(grid[r["G"]][r["S_in_G"]], r)
        shown = {g: {s: _show(c) for s, c in v.items()} for g, v in grid.items()}
        nine[scope] = shown
        gaps[scope] = {}
        for g in G:
            low, high = shown[g]["S1"], shown[g]["S3"]
            gaps[scope][g] = {
                "hold_rate_S1_minus_S3": None
                if low["hold_rate"] is None or high["hold_rate"] is None
                else low["hold_rate"] - high["hold_rate"],
                "net_per_trade_S1_minus_S3": None
                if low["net_per_trade"] is None or high["net_per_trade"] is None
                else low["net_per_trade"] - high["net_per_trade"],
            }
    overlap = {t: {g: 0 for g in G} for t in ofs.TIERS}
    for r in used:
        overlap[r["tier"]][r["G"]] += 1
    floored = [
        r
        for r in rows
        if r["progress_raw"] is not None and r["progress_raw"] < ofs.ABSORPTION_FLOOR
    ]
    by_coin_year: dict[str, dict[str, int]] = {}
    for r in floored:
        cell = by_coin_year.setdefault(r["coin"], {})
        cell[r["year"]] = cell.get(r["year"], 0) + 1
    by_tier = {t: 0 for t in (*ofs.TIERS, "no_absorption")}
    for r in floored:
        by_tier[r.get("tier", "no_absorption")] += 1
    return {
        "events": len(rows),
        "events_used": len(used),
        "events_without_absorption": len(rows) - len(used),
        "events_without_progress": sum(r["progress"] is None for r in rows),
        "cuts_per_coin": {
            c: {k: list(v) if isinstance(v, tuple) else v for k, v in cuts[c].items()}
            for c in coins
        },
        "table_1_progress": _by_year(used, "G", G),
        "table_2_share": _by_year(used, "S", S),
        "table_3_share_within_progress": {"cells": nine, "S1_minus_S3": gaps},
        "table_4_overlap_tier_by_progress": overlap,
        "table_5_floor": {
            "events_floored": len(floored),
            "by_coin_and_year": {
                c: dict(sorted(v.items())) for c, v in sorted(by_coin_year.items())
            },
            "by_absorption_tier": by_tier,
        },
    }


def power_check(rows: list[dict[str, Any]], record: dict[str, Any]) -> dict[str, Any]:
    """The frozen book's trades on the 2021-2023 sandbox: score in the strong
    tier and in no filter's dropped tier (the record's cuts per coin).

    The daily series is an APPROXIMATION of the part-3 book, from the
    base-trades file only: each selected trade's 1x net (fees, slippage and
    funding included) is realised on its exit day (UTC) on one sixth of the
    equity at the start of that day; no intra-trade mark-to-market and no
    liquidation check. Calendar days 2021-01-01 .. 2023-12-31."""
    score, filters = record["score"], record.get("filters") or []
    score_cuts = _cuts(score)
    filter_cuts = [(item, _cuts(item)) for item in filters]
    selected = []
    for r in rows:
        if (
            ofs.tier_of(r["values"][score["feature"]], score_cuts[r["coin"]])
            != score["strong"]
        ):
            continue
        if any(
            ofs.tier_of(r["values"][item["feature"]], cuts[r["coin"]]) == item["drop"]
            for item, cuts in filter_cuts
        ):
            continue
        selected.append(r)
    per_year: dict[str, Any] = {}
    for scope in ("all", *YEARS):
        part = [r for r in selected if scope == "all" or r["year"] == scope]
        wide = [r["net_1_5x"] for r in part if r["net_1_5x"] is not None]
        per_year[scope] = {
            "trades": len(part),
            "net_sum_1x": sum((r["net"] for r in part), D(0)),
            "net_per_trade_1x": None
            if not part
            else sum((r["net"] for r in part), D(0)) / D(len(part)),
            "trades_1_5x": len(wide),
            "net_per_trade_1_5x": None if not wide else sum(wide, D(0)) / D(len(wide)),
        }
    by_day: dict[int, Decimal] = {}
    for r in selected:
        day = r["exit_day_ms"]
        by_day[day] = by_day.get(day, D(0)) + r["net"] / SLEEVE
    equity = [CAPITAL]
    for day in range(START_MS, END_MS, DAY_MS):
        equity.append(equity[-1] * (1 + by_day.get(day, D(0))))
    returns = v2.daily_net_returns(equity)
    peak, worst = D(0), D(0)
    for value in equity:
        peak = max(peak, value)
        worst = max(worst, (peak - value) / peak)
    try:
        sharpe: Decimal | None = v2.moments(returns).annualised_sharpe
    except v2.StatisticsError:
        sharpe = None
    held = {
        day
        for r in selected
        for day in range(
            r["entry_ms"] - r["entry_ms"] % DAY_MS, r["exit_day_ms"] + 1, DAY_MS
        )
    }
    return {
        "selection": {
            "score": f"{score['feature']} in {score['strong']} (strong end)",
            "filters": [f"{i['feature']}: drop {i['drop']}" for i in filters],
            "cuts": "the graduation record's cuts_per_coin",
        },
        "trades": per_year,
        "book_1x_approximation": {
            "method": "realised on the exit day, one sixth of start-of-day equity"
            " per trade, 1,000 USDT; no mark-to-market, no liquidation check",
            "daily_observations": len(returns),
            "days_with_a_selected_position": len(held),
            "days_with_an_exit": len(by_day),
            "mean_daily_net_return": sum(returns, D(0)) / D(len(returns)),
            "annualised_sharpe": sharpe,
            "max_drawdown": worst,
            "final_equity_usdt": equity[-1],
        },
        "preregistered_minimums_for_reference": {
            "strong_tier_trades": 300,
            "daily_observations": 500,
            "sealed_window": "2024-01-01 -> 2026-12-04",
        },
    }


def _pct(value: Any) -> str:
    return "—" if value is None else f"{D(value) * 100:.2f}%"


def markdown(body: dict[str, Any], digest: str) -> str:
    t = body["tables"]
    lines = [
        "# Track A: absorption diagnostic (descriptive only)",
        "",
        f"{LABEL}. Not an idea: N stays 44; no tests, no p-values, no verdict.",
        "",
        f"- JSON sha256 `{digest}`; code commit `{body['code_commit']}`",
        f"- events file sha256 `{body['inputs']['events_sha256']}`;"
        f" base trades sha256 `{body['inputs']['base_trades_sha256']}`",
        f"- events {t['events']}, used {t['events_used']} (absorption defined);"
        f" floor applied to {t['table_5_floor']['events_floored']}",
        "- trades closed at the end of the 2021-2023 data (END_OF_SET, kept as in"
        f" the screens): 1x {body['inputs']['closed_at_end_of_data']['1x']},"
        f" 1.5x {body['inputs']['closed_at_end_of_data']['1.5x']}",
        "",
    ]

    def block(title: str, table: dict[str, Any], names: tuple[str, ...]) -> None:
        lines.extend(
            [
                f"## {title}",
                "",
                "| Tercile | Trades | Hold rate | Net/trade 1x |",
                "|---|---:|---:|---:|",
            ]
        )
        for n in names:
            c = table[n]["all"]
            lines.append(
                f"| {n} | {c['trades']} | {_pct(c['hold_rate'])} | {_pct(c['net_per_trade'])} |"
            )
        lines.append("")

    block("1. Progress alone (G1 low → G3 high, per coin)", t["table_1_progress"], G)
    block("2. Share alone (S1 low → S3 high, per coin)", t["table_2_share"], S)
    lines.extend(
        [
            "## 3. Share within progress (pooled)",
            "",
            "| G | S | Trades | Hold rate | Net/trade 1x |",
            "|---|---|---:|---:|---:|",
        ]
    )
    cells = t["table_3_share_within_progress"]["cells"]["all"]
    for g in G:
        for s in S:
            c = cells[g][s]
            lines.append(
                f"| {g} | {s} | {c['trades']} | {_pct(c['hold_rate'])} | {_pct(c['net_per_trade'])} |"
            )
    lines.extend(
        [
            "",
            "S1 minus S3 (hold rate / net per trade):",
            "",
            "| Scope | G1 | G2 | G3 |",
            "|---|---|---|---|",
        ]
    )
    for scope, by_g in t["table_3_share_within_progress"]["S1_minus_S3"].items():
        parts = [
            f"{_pct(by_g[g]['hold_rate_S1_minus_S3'])} / {_pct(by_g[g]['net_per_trade_S1_minus_S3'])}"
            for g in G
        ]
        lines.append(f"| {scope} | " + " | ".join(parts) + " |")
    lines.extend(
        [
            "",
            "## 4. Absorption tier × progress tercile (events)",
            "",
            "| Tier | G1 | G2 | G3 |",
            "|---|---:|---:|---:|",
        ]
    )
    for tier, row in t["table_4_overlap_tier_by_progress"].items():
        lines.append(f"| {tier} | " + " | ".join(str(row[g]) for g in G) + " |")
    floor = t["table_5_floor"]
    lines.extend(
        [
            "",
            "## 5. The 0.1 floor",
            "",
            f"Events with progress_raw < 0.1: {floor['events_floored']}; by tier: "
            + ", ".join(f"{k} {v}" for k, v in floor["by_absorption_tier"].items()),
            "",
        ]
    )
    for coin, years in floor["by_coin_and_year"].items():
        lines.append(f"- {coin}: " + ", ".join(f"{y} {n}" for y, n in years.items()))
    p = body["power_check"]
    lines.extend(
        [
            "",
            "## 6. Power check: the frozen book on 2021-2023 (descriptive)",
            "",
            f"Selection: {p['selection']['score']}; filters "
            + "; ".join(p["selection"]["filters"])
            + " (the record's cuts).",
            "",
            "| Scope | Trades | Net/trade 1x | Net/trade 1.5x |",
            "|---|---:|---:|---:|",
        ]
    )
    for scope, c in p["trades"].items():
        lines.append(
            f"| {scope} | {c['trades']} | {_pct(c['net_per_trade_1x'])} |"
            f" {_pct(c['net_per_trade_1_5x'])} |"
        )
    b = p["book_1x_approximation"]
    sharpe = (
        "—" if b["annualised_sharpe"] is None else f"{D(b['annualised_sharpe']):.2f}"
    )
    lines.extend(
        [
            "",
            f"One book at 1x (approximation: {b['method']}):"
            f" daily observations {b['daily_observations']}"
            f" ({b['days_with_a_selected_position']} with a position);"
            f" mean daily net {_pct(b['mean_daily_net_return'])};"
            f" annualised Sharpe {sharpe}; max drawdown {_pct(b['max_drawdown'])}.",
            "",
            "Pre-registered sealed minimums, for reference: at least 300 strong-tier"
            " trades and 500 daily observations (2024-01-01 -> 2026-12-04).",
            "",
            "Per-year tables and cuts are in the JSON.",
            "",
        ]
    )
    return "\n".join(lines)


def run_diagnose(
    out: Path,
    *,
    repo: Path,
    git: Git | None = None,
    loader: LevelLoader = kline_levels,
    events_sha256: str = EVENTS_SHA256,
    base_trades_sha256: str = BASE_TRADES_SHA256,
    graduation_sha256: str = GRADUATION_SHA256,
) -> tuple[Path, Path, str]:
    """Verify, read, tabulate; write one JSON and one Markdown file whose names
    carry the JSON's sha256. Never overwrites (an identical rerun is a no-op)."""
    commit = code_commit(git or run_git(st._repo(repo)))
    events = _verified(out / ofs.EVENTS_NAME, events_sha256)
    base = _verified(out / ofs.BASE_TRADES_NAME, base_trades_sha256)
    record = _verified(out / ofs.GRADUATION_NAME, graduation_sha256)
    if base.get("events_sha256") != events_sha256:
        raise StudyError(
            "the base-trades file names another events file; nothing was written"
        )
    if (
        record.get("graduates") is not True
        or record.get("events_sha256") != events_sha256
        or record.get("base_trades_sha256") != base_trades_sha256
        or record.get("score", {}).get("feature") != "absorption"
        or record.get("score", {}).get("exit") != "base"
        or any(item.get("exit") != "base" for item in record.get("filters") or [])
    ):
        raise StudyError(
            "the graduation record does not name these sandbox files or an"
            " absorption@base score; nothing was written"
        )
    for name, document in (
        ("events", events),
        ("base trades", base),
        ("graduation", record),
    ):
        if document.get("study") != ofs.STUDY_ID:
            raise StudyError(f"the {name} file is not {ofs.STUDY_ID}")
    coins = sorted({e["coin"] for e in events.get("events") or []})
    with localcontext() as context:
        context.prec = st.PRECISION
        root = out / st.SANDBOX_INPUTS
        levels = {coin: loader(root, coin) for coin in coins}
        rows = join(events, base, levels)
        result = tables(rows, record)
        power = power_check(rows, record)
    body = {
        "label": LABEL,
        "study": ofs.STUDY_ID,
        "specification": SOURCE_NOTE,
        "not_an_idea": "no screened-ideas entry, no ledger row, N unchanged; no tests, no verdict",
        "code_commit": commit,
        "inputs": {
            "events_file": ofs.EVENTS_NAME,
            "events_sha256": events_sha256,
            "base_trades_file": ofs.BASE_TRADES_NAME,
            "base_trades_sha256": base_trades_sha256,
            "graduation_record_file": ofs.GRADUATION_NAME,
            "graduation_record_sha256": graduation_sha256,
            "klines": f"{st.SANDBOX_INPUTS}/ (cut 2021-2023 1h; level and ATR14 checked per event)",
            "excluded_events_in_file": len(events.get("excluded") or []),
            "events_read": len(rows),
            "closed_at_end_of_data": {
                "1x": sum(r["end_of_data_1x"] for r in rows),
                "1.5x": sum(r["end_of_data_1_5x"] for r in rows),
                "rule": "a trade still open when the cut 2021-2023 data end is closed"
                " by the replay at 2024-01-01 00:00 UTC (END_OF_SET), as in the"
                " screens; it is kept and realised on 2023-12-31",
            },
        },
        "definitions": {
            "progress_raw": "side x (signal-bar close - L) / ATR14",
            "progress": "max(progress_raw, 0.1)",
            "share": "absorption x progress (= own-side value in the L row and beyond / all"
            " own-side value, to the screen's 40-digit rounding)",
            "terciles": "per coin, st.tercile_cuts (as the screen's tiers); table 3"
            " splits share inside each coin x G tercile",
            "net": "1x base-exit net per USDT of notional, from the base-trades file",
            "year": "the trade's entry year",
        },
        "tables": result,
        "power_check": power,
    }
    text = st._dump(body)
    digest = sha256(text.encode("utf-8")).hexdigest()
    folder = out / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{NAME}-{digest[:16]}"
    written = []
    for path, content in (
        (folder / f"{stem}.json", text),
        (folder / f"{stem}.md", markdown(body, digest)),
    ):
        try:
            with path.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
        except FileExistsError:
            if path.read_text("utf-8") != content:
                raise StudyError(f"{path} exists with other content") from None
        written.append(path)
    return written[0], written[1], digest
