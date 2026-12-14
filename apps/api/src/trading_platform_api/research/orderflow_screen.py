"""Track A part 2: sandbox screening for ``futures-orderflow-a-v1``.

Pre-registration ``claude-question:orderflow-a-prereg`` (comment 7698739925 on
#516), approved as written in ``owner-answer:orderflow-a-prereg``; build
answers in ``owner-answer:orderflow-a-build-rows``. Research only: no screen
here is a verdict, nothing is actionable, and there is no order path. The
sealed stage (2024-01-01 on) is not part of this module: every 2024+ row is
refused.

Order of a sandbox run, each step failing closed before the next:

1. the Part 1 consistency gate (:func:`orderflow_reduce.consistency_gate`);
2. a clean code commit; the idea file; the sandbox still open; the trial
   ledger (38 trials outside this study); the 12-idea cap;
3. the identity check: the per-coin I1-1h replay must equal IF1's own
   per-coin trade counts and expectancy (#711's :func:`short_term.identity_check`
   on all six coins, IF1's full validated 1h files, both IF1 windows);
4. cut copies of the six coins' 1h klines, mark and funding at 2024-01-01
   (#711's ``cut_copy``), validated with no 2024+ row;
5. the base trades (IF1's I1-1h rule, per coin, 2021-2023), the 6-hour hold
   label and the six order-flow features from the reduced footprints; GAP
   events excluded and listed;
6. the screens (terciles per coin), the screened-ideas log and its checks.

Definitions (longs; shorts mirror: sell side, below L):

- **L** is the signal bar's breakout level as IF1's I1 rule used it: the
  highest high (long) or lowest low (short) of the 48 bars before the signal
  bar. **ATR14** is the signal bar's Wilder ATR (half the 2xATR stop
  distance). The signal bar is the 1h bar whose close gave the signal.
- **holds_6h:** no low at or below L in the 6 1h bars starting with the entry
  bar (shorts: no high at or above L).
- **Feature window:** the signal bar's 60 minutes and the 1,440 minutes
  before it. Any GAP minute in it excludes the event for every idea.
- ``delta_level``: rows whose whole range lies within L x (1 +- 0.001):
  (buy base - sell base) / (buy base + sell base); undefined with no row.
- ``large_share``: buy value in the size buckets at or above the coin's
  large-trade threshold / all buy value, in the signal bar.
- ``absorption``: (buy value in the row containing L and every row above it /
  all buy value) / max((close - L) / ATR14, 0.1), in the signal bar.
- ``burst``: the largest one-minute (buy - sell) value in the signal bar /
  the median one-minute total value over the 1,440 minutes before it.
- ``sweeps``: buy sweeps - sell sweeps started in the signal bar.
- ``trade_size``: (value / underlying trades) in the signal bar / the same
  over the 1,440 minutes before it.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path
from typing import Any

from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research import orderflow_reduce as of
from trading_platform_api.research import short_term as st
from trading_platform_api.research import short_term_sealed as sts
from trading_platform_api.research import trial_ledger
from trading_platform_api.research.carry_inputs import MarginSchedule
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.provenance import Git, code_commit, run_git
from trading_platform_api.research.report import StudyError

D = Decimal
STUDY_ID = of.STUDY_ID
PREREGISTRATION = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7698739925"
)
COINS = of.COINS
GROUPS = {
    "BTC+ETH": ("BTCUSDT", "ETHUSDT"),
    "others": ("SOLUSDT", "XRPUSDT", "BNBUSDT", "DOGEUSDT"),
}
YEARS = st.YEARS
SANDBOX_START = st.SANDBOX_START
SANDBOX_END_EXCLUSIVE = st.SANDBOX_END_EXCLUSIVE
FEATURES = ("delta_level", "large_share", "absorption", "burst", "sweeps", "trade_size")
EXITS = ("base", "level-1atr")
HOLD_BARS = 6
BAND = D("0.001")
ABSORPTION_FLOOR = D("0.1")
BASELINE_MINUTES = 1440
SIGNAL_MINUTES = 60
MINUTE_MS = 60_000
LEDGER_N_OUTSIDE = 38
MAX_IDEAS = st.MAX_IDEAS
LABEL = "RESEARCH_SIMULATION_ONLY - sandbox screen, no verdict, never actionable"
GRADUATION_NAME = "graduation-record.json"
BASE_TRADES_NAME = "base-trades-2021-2023.json"
EVENTS_NAME = "events-2021-2023.json"
TIERS = ("T1", "T2", "T3")


def group_of(coin: str) -> str:
    for name, members in GROUPS.items():
        if coin in members:
            return name
    raise StudyError(f"{coin} is in no coin group")


def large_buckets(coin: str) -> tuple[int, ...]:
    """Bucket indices at or above the coin's large-trade threshold (an edge
    value is in the upper bucket, so the sum is exact)."""
    threshold = of.LARGE.get(coin, of.LARGE_OTHERS)
    first = of.BUCKETS.index(threshold) + 1
    return tuple(range(first, len(of.BUCKETS) + 1))


def _ms(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


def _day(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).date().isoformat()


def _year(ms: int) -> int:
    return datetime.fromtimestamp(ms / 1000, UTC).year


# --------------------------------------------------------------------------
# The signal bar's level, ATR and the 6-hour label, from the 1h klines.


@dataclass(frozen=True)
class Level:
    high: Decimal | None  # L for a long: highest high of the 48 bars before
    low: Decimal | None  # L for a short: lowest low of the 48 bars before
    atr: Decimal | None  # Wilder ATR14 at the bar (half the stop distance)
    close: Decimal


def hourly(
    root: Path, coin: str, files: dict[str, if1.FileCheck], end_ms: int
) -> tuple[dict[int, Level], list[if1.Bar]]:
    """Per 1h bar (by open time) the breakout levels and ATR14 exactly as
    IF1's ``SymbolSignals`` computes them, and the bars themselves."""
    p = if1.PROTOCOL
    highest = if1.PriorExtreme(p.breakout_bars, highest=True)
    lowest = if1.PriorExtreme(p.breakout_bars, highest=False)
    atr = if1.WilderAtr(p.atr_period)
    levels: dict[int, Level] = {}
    bars: list[if1.Bar] = []
    for bar in if1.bars(
        if1.kline_path(root, coin, "klines", st.BASE_INTERVAL),
        files["klines_1h"].sha256,
        end_ms,
    ):
        value = atr.update(bar.high, bar.low, bar.close)
        levels[bar.open_ms] = Level(
            highest.update(bar.high), lowest.update(bar.low), value, bar.close
        )
        bars.append(bar)
    return levels, bars


def breakout_level(trade: st.BaseTrade, levels: dict[int, Level]) -> Level:
    """The signal bar's level; refuses when the I1 rule could not have fired
    on it (the level would not be the one the rule used)."""
    level = levels.get(trade.signal_close_ms - HOUR_MS)
    edge = None if level is None else level.high if trade.side > 0 else level.low
    if level is None or edge is None or trade.side * (level.close - edge) <= 0:
        raise StudyError(
            f"{trade.coin} {if1._iso(trade.signal_close_ms)}: the signal bar's"
            " close is not beyond its 48-bar level; the base trades and the"
            " klines disagree"
        )
    return level


def holds_6h(bars: list[if1.Bar], start: int, side: int, level: Decimal) -> bool | None:
    """The label on bars[start:start+6] (the entry bar first); None when fewer
    than six bars remain in the window."""
    window = bars[start : start + HOLD_BARS]
    if len(window) < HOLD_BARS:
        return None
    if side > 0:
        return all(bar.low > level for bar in window)
    return all(bar.high < level for bar in window)


# --------------------------------------------------------------------------
# The reduced footprints (Part 1 output), read and checked.


class Footprints:
    """The manifest and the day files, each verified against its sha256.

    A day-boundary aggregate-trade id jump (the next day's first id is not the
    previous day's last + 1) marks GAP from the last minute with trades before
    midnight through the first minute with trades after it."""

    def __init__(self, root: Path, cache: int = 4) -> None:
        self.root = root
        self.manifest = of.reduced(root)
        problems = []
        for (coin, day), entry in sorted(self.manifest.items()):
            if date.fromisoformat(day) >= of.SEALED_FROM:
                problems.append(f"{coin} {day}: a 2024+ footprint (sealed period)")
            elif (
                entry.get("study") != STUDY_ID
                or entry.get("reducer") != of.REDUCER_VERSION
            ):
                problems.append(f"{coin} {day}: not {of.REDUCER_VERSION} output")
        if problems:
            raise StudyError("footprints refused: " + "; ".join(problems))
        self.size = cache
        self.cache: dict[tuple[str, str], list[dict[str, Any]]] = {}

    def manifest_sha256(self) -> str:
        path = of.manifest_path(self.root)
        return sha256(path.read_bytes()).hexdigest() if path.exists() else ""

    def missing(self, needed: Iterable[tuple[str, str]]) -> list[str]:
        return [
            f"{c} {d}" for c, d in sorted(set(needed)) if (c, d) not in self.manifest
        ]

    def row(self, coin: str, day: str) -> Decimal:
        return D(str(self.manifest[(coin, day)]["row"]))

    def _boundary_jump(self, coin: str, before: str, after: str) -> bool:
        a, b = self.manifest.get((coin, before)), self.manifest.get((coin, after))
        if a is None or b is None:
            return False  # cannot be checked: no neighbouring day reduced
        last, first = a.get("last_agg_id"), b.get("first_agg_id")
        return last is not None and first is not None and first != last + 1

    def day(self, coin: str, day: str) -> list[dict[str, Any]]:
        key = (coin, day)
        if key in self.cache:
            return self.cache[key]
        entry = self.manifest.get(key)
        if entry is None:
            raise StudyError(f"{coin} {day}: not reduced (run orderflow-reduce)")
        path = self.root / entry["output"]
        raw = path.read_bytes() if path.is_file() else b""
        if hashlib.sha256(raw).hexdigest() != entry["output_sha256"]:
            raise StudyError(f"{entry['output']}: missing or changed after reduction")
        minutes = [
            json.loads(line)
            for line in gzip.decompress(raw).decode("utf-8").splitlines()
        ]
        start = _ms(day)
        if len(minutes) != 1440 or any(
            m.get("t") != start + i * MINUTE_MS for i, m in enumerate(minutes)
        ):
            raise StudyError(f"{entry['output']}: not 1,440 minutes of {day}")
        traded = [
            i
            for i, m in enumerate(minutes)
            if m.get("status") == "OK" and m.get("rows")
        ]
        previous = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        following = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
        marks: list[int] = []
        if self._boundary_jump(coin, previous, day):
            marks += range(0, (traded[0] if traded else 1439) + 1)
        if self._boundary_jump(coin, day, following):
            marks += range(traded[-1] if traded else 0, 1440)
        for i in marks:
            if minutes[i].get("status") == "OK":
                minutes[i] = {
                    "t": minutes[i]["t"],
                    "status": "GAP",
                    "reason": "DAY_BOUNDARY_ID_GAP",
                }
        if len(self.cache) >= self.size:
            self.cache.pop(next(iter(self.cache)))
        self.cache[key] = minutes
        return minutes

    def window(self, coin: str, start_ms: int, end_ms: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        at = start_ms
        while at < end_ms:
            day = _day(at)
            minutes = self.day(coin, day)
            first = (at - _ms(day)) // MINUTE_MS
            last = min(1440, first + (end_ms - at) // MINUTE_MS)
            out += minutes[first:last]
            at = _ms(day) + last * MINUTE_MS
        return out


def window_days(signal_open_ms: int) -> list[str]:
    start = signal_open_ms - BASELINE_MINUTES * MINUTE_MS
    end = signal_open_ms + SIGNAL_MINUTES * MINUTE_MS - 1
    days, at = [], date.fromisoformat(_day(start))
    while at <= date.fromisoformat(_day(end)):
        days.append(at.isoformat())
        at += timedelta(days=1)
    return days


# --------------------------------------------------------------------------
# The six features (exact Decimal sums over the reduced rows).


def _side(minute: dict[str, Any], name: str) -> dict[str, Any]:
    return minute.get(name) or {}


def _quote(minute: dict[str, Any], name: str) -> Decimal:
    return D(str(_side(minute, name).get("quote", "0")))


def _median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    n = len(ordered)
    middle = n // 2
    return ordered[middle] if n % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def features(
    signal: list[dict[str, Any]],
    prior: list[dict[str, Any]],
    *,
    coin: str,
    side: int,
    level: Decimal,
    atr: Decimal | None,
    close: Decimal,
    row: Decimal,
) -> dict[str, Decimal | None]:
    """The six features for one event: ``signal`` holds the signal bar's 60
    OK minutes, ``prior`` the 1,440 OK minutes before it."""
    own, other = ("buy", "sell") if side > 0 else ("sell", "buy")
    own_base_i, other_base_i = (1, 2) if side > 0 else (2, 1)
    own_quote_i = 3 if side > 0 else 4
    low_band, high_band = level * (1 - BAND), level * (1 + BAND)
    band_own = band_other = D(0)
    band_rows = 0
    beyond = D(0)
    for minute in signal:
        for item in minute.get("rows") or []:
            price = D(str(item[0]))
            if price >= low_band and price + row <= high_band:
                band_rows += 1
                band_own += D(str(item[own_base_i]))
                band_other += D(str(item[other_base_i]))
            beyond_l = price + row > level if side > 0 else price <= level
            if beyond_l:
                beyond += D(str(item[own_quote_i]))
    total_band = band_own + band_other
    delta_level = (
        None
        if not band_rows or total_band == 0
        else (band_own - band_other) / total_band
    )
    own_value = sum((_quote(m, own) for m in signal), D(0))
    large = sum(
        (
            D(str(_side(m, own)["buckets"][i]))
            for m in signal
            if _side(m, own)
            for i in large_buckets(coin)
        ),
        D(0),
    )
    large_share = None if own_value == 0 else large / own_value
    divisor = None
    if atr is not None and atr > 0:
        divisor = max(side * (close - level) / atr, ABSORPTION_FLOOR)
    absorption = (
        None if own_value == 0 or divisor is None else beyond / own_value / divisor
    )
    totals = [_quote(m, "buy") + _quote(m, "sell") for m in prior]
    median = _median(totals) if totals else D(0)
    largest = max((_quote(m, own) - _quote(m, other) for m in signal), default=None)
    burst = None if largest is None or median <= 0 else largest / median
    sweeps = sum(
        int(_side(m, own).get("sweeps", 0)) - int(_side(m, other).get("sweeps", 0))
        for m in signal
    )

    def ratio(minutes: list[dict[str, Any]]) -> Decimal | None:
        value = sum((_quote(m, "buy") + _quote(m, "sell") for m in minutes), D(0))
        count = sum(
            int(_side(m, "buy").get("trades", 0))
            + int(_side(m, "sell").get("trades", 0))
            for m in minutes
        )
        return None if count == 0 or value == 0 else value / D(count)

    bar_ratio, base_ratio = ratio(signal), ratio(prior)
    trade_size = (
        None if bar_ratio is None or base_ratio is None else bar_ratio / base_ratio
    )
    return {
        "delta_level": delta_level,
        "large_share": large_share,
        "absorption": absorption,
        "burst": burst,
        "sweeps": D(sweeps),
        "trade_size": trade_size,
    }


# --------------------------------------------------------------------------
# Events: one per base trade (base exit, 1x), common to every idea.


@dataclass(frozen=True)
class Event:
    coin: str
    side: int
    signal_close_ms: int
    level: Decimal
    atr: Decimal | None
    holds: bool
    values: dict[str, Decimal | None]


def build_events(
    flow: Footprints,
    base: dict[str, list[st.BaseTrade]],
    hours: dict[str, tuple[dict[int, Level], list[if1.Bar]]],
) -> tuple[dict[tuple[str, int], Event], list[dict[str, Any]]]:
    """Label and features per base trade; GAP or label-incomplete events are
    excluded (and listed). A day a window needs that is not reduced refuses
    the run, listing every such day."""
    needed = [
        (coin, day)
        for coin, trades in base.items()
        for t in trades
        for day in window_days(t.signal_close_ms - HOUR_MS)
    ]
    missing = flow.missing(needed)
    if missing:
        raise StudyError(
            "footprints missing for the sandbox events (nothing screened): "
            + ", ".join(missing)
        )
    events: dict[tuple[str, int], Event] = {}
    excluded: list[dict[str, Any]] = []
    for coin, trades in base.items():
        levels, bars = hours[coin]
        index = {bar.open_ms: i for i, bar in enumerate(bars)}
        for trade in sorted(trades, key=lambda t: t.signal_close_ms):
            level = breakout_level(trade, levels)
            edge = level.high if trade.side > 0 else level.low
            assert edge is not None
            item = {
                "coin": coin,
                "side": trade.side,
                "signal_close": if1._iso(trade.signal_close_ms),
                "year": _year(trade.entry_ms),
            }
            label = holds_6h(bars, index[trade.entry_ms], trade.side, edge)
            if label is None:
                excluded.append({**item, "reason": "LABEL_INCOMPLETE"})
                continue
            opened = trade.signal_close_ms - HOUR_MS
            minutes = flow.window(
                coin, opened - BASELINE_MINUTES * MINUTE_MS, trade.signal_close_ms
            )
            gaps = [m["t"] for m in minutes if m.get("status") != "OK"]
            if gaps:
                excluded.append(
                    {
                        **item,
                        "reason": "GAP",
                        "gap_minutes": len(gaps),
                        "first_gap": if1._iso(gaps[0]),
                    }
                )
                continue
            values = features(
                minutes[BASELINE_MINUTES:],
                minutes[:BASELINE_MINUTES],
                coin=coin,
                side=trade.side,
                level=edge,
                atr=level.atr,
                close=level.close,
                row=flow.row(coin, _day(opened)),
            )
            events[(coin, trade.signal_close_ms)] = Event(
                coin, trade.side, trade.signal_close_ms, edge, level.atr, label, values
            )
    return events, excluded


def exclusion_counts(excluded: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for item in excluded:
        cell = out.setdefault(item["coin"], {})
        key = f"{item['year']}:{item['reason']}"
        cell[key] = cell.get(key, 0) + 1
    return out


# --------------------------------------------------------------------------
# Screens: terciles per coin, by tier, year and coin group.


Idea = st.Idea  # name, feature, exit, description; key = feature@exit


def load_ideas(path: Path) -> list[Idea]:
    try:
        document = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise StudyError(f"{path}: unreadable idea file ({exc})") from None
    if not isinstance(document, dict) or document.get("study") != STUDY_ID:
        raise StudyError(f"{path}: not an idea file for {STUDY_ID}")
    ideas = []
    for item in document.get("ideas") or []:
        idea = Idea(
            str(item.get("name", "")),
            str(item.get("feature", "")),
            str(item.get("exit", "")),
            str(item.get("description", "")).strip(),
        )
        if not st.NAME.fullmatch(idea.name):
            raise StudyError(f"idea name {idea.name!r}: lowercase letters, digits, '-'")
        if idea.feature not in FEATURES:
            raise StudyError(f"idea {idea.name}: unknown feature {idea.feature!r}")
        if idea.exit not in EXITS:
            raise StudyError(f"idea {idea.name}: unknown exit {idea.exit!r}")
        if not idea.description or "\n" in idea.description:
            raise StudyError(f"idea {idea.name}: needs a one-line description")
        ideas.append(idea)
    if not ideas:
        raise StudyError(f"{path}: no ideas")
    if len({i.name for i in ideas}) != len(ideas) or len({i.key for i in ideas}) != len(
        ideas
    ):
        raise StudyError(f"{path}: a name or a feature+exit appears twice")
    return ideas


def _cell() -> dict[str, Any]:
    return {"trades": 0, "holds": 0, "net_sum": D(0), "wins": 0}


def tier_of(value: Decimal | None, cuts: tuple[Decimal, Decimal]) -> str | None:
    if value is None:
        return None
    return "T1" if value < cuts[0] else "T2" if value < cuts[1] else "T3"


def screen(
    feature: str,
    trades: list[st.BaseTrade],
    events: dict[tuple[str, int], Event],
) -> dict[str, Any]:
    """One idea's table: per tier and in all; overall, per year, per coin
    group, per year x group and per coin: trades, holds, hold rate, net per
    trade (1x), win rate. Tercile cuts per coin. No verdict."""
    kept = [t for t in trades if (t.coin, t.signal_close_ms) in events]
    cuts: dict[str, tuple[Decimal, Decimal]] = {}
    for coin in sorted({t.coin for t in kept}):
        values = [
            events[(t.coin, t.signal_close_ms)].values[feature]
            for t in kept
            if t.coin == coin
        ]
        known = [v for v in values if v is not None]
        if len(known) < 3:
            raise StudyError(f"{feature} {coin}: fewer than three values, no terciles")
        cuts[coin] = st.tercile_cuts(known)
    groups: dict[str, dict[str, dict[str, Any]]] = {}
    missing: dict[str, int] = {}
    for trade in kept:
        event = events[(trade.coin, trade.signal_close_ms)]
        tier = tier_of(event.values[feature], cuts[trade.coin])
        if tier is None:
            missing[trade.coin] = missing.get(trade.coin, 0) + 1
        year, group = str(_year(trade.entry_ms)), group_of(trade.coin)
        for name in ("ALL", tier):
            if name is None:
                continue
            table = groups.setdefault(name, {})
            for key in ("all", year, group, f"{year}:{group}", trade.coin):
                cell = table.setdefault(key, _cell())
                cell["trades"] += 1
                cell["holds"] += int(event.holds)
                cell["net_sum"] += trade.net
                cell["wins"] += int(trade.net > 0)
    return {
        "feature": feature,
        "cuts": {coin: [str(c) for c in pair] for coin, pair in sorted(cuts.items())},
        "trades": len(kept),
        "trades_without_event": len(trades) - len(kept),
        "feature_missing": dict(sorted(missing.items())),
        "groups": {
            name: {
                key: {
                    "trades": c["trades"],
                    "holds": c["holds"],
                    "hold_rate": str(D(c["holds"]) / c["trades"]),
                    "net_sum": str(c["net_sum"]),
                    "net_per_trade": str(c["net_sum"] / c["trades"]),
                    "win_rate": str(D(c["wins"]) / c["trades"]),
                }
                for key, c in sorted(table.items())
            }
            for name, table in sorted(groups.items())
        },
    }


# --------------------------------------------------------------------------
# Selection (pre-registration section 6).


def _get(result: dict[str, Any], tier: str, key: str = "all") -> dict[str, Any] | None:
    cell = result["groups"].get(tier, {}).get(key)
    return cell if cell and cell["trades"] else None


def _hold_rate(result: dict[str, Any], tier: str, key: str = "all") -> Decimal | None:
    cell = _get(result, tier, key)
    return None if cell is None else D(cell["holds"]) / D(cell["trades"])


def _net(result: dict[str, Any], tier: str, key: str = "all") -> Decimal | None:
    cell = _get(result, tier, key)
    return None if cell is None else D(cell["net_sum"]) / D(cell["trades"])


def cells() -> list[str]:
    return [f"{year}:{group}" for year in YEARS for group in GROUPS]


def score_candidate(result: dict[str, Any]) -> dict[str, Any] | None:
    """The strong end is the end (T1 or T3) with the higher pooled hold rate on
    the sandbox; it qualifies when strong minus weak hold rate has the pooled
    difference's sign (> 0) in all six year x group cells and the strong
    tier's pooled net per trade at 1x is above zero."""
    t1, t3 = _hold_rate(result, "T1"), _hold_rate(result, "T3")
    if t1 is None or t3 is None or t1 == t3:
        return None
    strong, weak = ("T3", "T1") if t3 > t1 else ("T1", "T3")
    by_cell: dict[str, Decimal | None] = {}
    for key in cells():
        a, b = _hold_rate(result, strong, key), _hold_rate(result, weak, key)
        by_cell[key] = None if a is None or b is None else a - b
    strong_net = _net(result, strong)
    difference = abs(t3 - t1)
    return {
        "strong": strong,
        "weak": weak,
        "order_strong_to_weak": [strong, "T2", weak],
        "cells": by_cell,
        "difference": difference,
        "strong_net_per_trade": strong_net,
        "same_sign_all_cells": all(v is not None and v > 0 for v in by_cell.values()),
        "qualifies": all(v is not None and v > 0 for v in by_cell.values())
        and strong_net is not None
        and strong_net > 0,
    }


def filter_candidate(result: dict[str, Any]) -> dict[str, Any] | None:
    """Dropping the worst tier (lowest pooled net per trade) must raise net
    per trade in each of 2021-2023, coins pooled, on all trades at the exit."""
    names = [n for n in TIERS if _net(result, n) is not None]
    if len(names) < 2:
        return None
    worst = min(names, key=lambda n: (_net(result, n), n))
    years: dict[str, Decimal | None] = {}
    for key in [str(y) for y in YEARS] + ["all"]:
        everything = _get(result, "ALL", key)
        dropped = _get(result, worst, key) or {"trades": 0, "net_sum": "0"}
        if everything is None or everything["trades"] - dropped["trades"] <= 0:
            years[key] = None
            continue
        kept = (D(everything["net_sum"]) - D(dropped["net_sum"])) / D(
            everything["trades"] - dropped["trades"]
        )
        years[key] = kept - D(everything["net_sum"]) / D(everything["trades"])
    return {
        "worst": worst,
        "improvement_by_year": {k: v for k, v in years.items() if k != "all"},
        "improvement": years["all"],
        "qualifies": all((years[str(y)] or D(0)) > 0 for y in YEARS),
    }


def select(screens: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The pre-registered choice over every screened idea (name -> screen)."""
    scored = {name: score_candidate(s) for name, s in sorted(screens.items())}
    qualifying = [
        (item["difference"], name)
        for name, item in scored.items()
        if item is not None and item["qualifies"]
    ]
    if not qualifying:
        return {"graduates": False, "reason": "NO_IDEA_QUALIFIES", "scored": scored}
    best = sorted(qualifying, key=lambda pair: (-pair[0], pair[1]))[0][1]
    chosen = screens[best]
    filters = {}
    for name, result in sorted(screens.items()):
        if (
            name == best
            or result["exit"] != chosen["exit"]
            or result["feature"] == chosen["feature"]
        ):
            continue
        item = filter_candidate(result)
        if item is not None:
            filters[name] = item
    eligible = sorted(
        (
            (item["improvement"], name)
            for name, item in filters.items()
            if item["qualifies"] and item["improvement"] is not None
        ),
        key=lambda pair: (-pair[0], pair[1]),
    )
    return {
        "graduates": True,
        "score": best,
        "filters": [name for _improvement, name in eligible[:2]],
        "scored": scored,
        "filter_candidates": filters,
    }


# --------------------------------------------------------------------------
# Preflight pieces.


def trials_outside(ledger_path: Path = trial_ledger.LEDGER_PATH) -> int:
    """The trial ledger must hold exactly 38 trials outside this study and no
    row of it (rows are added by a pull request after graduation)."""
    rows, _digest = trial_ledger.load(ledger_path)
    own = [r for r in rows if r.protocol_id == STUDY_ID]
    others = trial_ledger.trial_count([r for r in rows if r.protocol_id != STUDY_ID])
    if own or others != LEDGER_N_OUTSIDE:
        raise StudyError(
            f"the trial ledger holds {others} trials outside this study and"
            f" {len(own)} of it; the pre-registration needs {LEDGER_N_OUTSIDE} and"
            " none. Nothing was screened."
        )
    return others


def identity(
    data: Path,
    margins: MarginSchedule,
    report: Path,
    *,
    expected_sha256: str = st.IF1_REPORT_SHA256,
) -> list[dict[str, Any]]:
    """#711's identity check on the six coins, on IF1's own validated 1h files
    (both IF1 windows, both cost levels). The report's sha256 is checked
    before any file is read. Only trade counts and expectancies, which IF1's
    report already holds, come out of it."""
    if not report.is_file() or sha256(report.read_bytes()).hexdigest() != (
        expected_sha256
    ):
        raise StudyError(
            "identity check refused: the IF1 report is not the recorded one"
            f" (sha256 {expected_sha256}); nothing was screened"
        )
    checks = sts.sealed_checks(data, margins, coins=COINS, taker=False)
    with localcontext() as context:
        context.prec = st.PRECISION
        return st.identity_check(
            data, checks, margins, report, expected_sha256=expected_sha256, coins=COINS
        )


def _dump(value: Any) -> str:
    return st._dump(value)


# --------------------------------------------------------------------------
# The sandbox and graduate stages (operator commands in the README).

Gate = Callable[[Path], dict[str, Any]]


def _default_gate(root: Path) -> dict[str, Any]:
    return of.consistency_gate(root)


def run_sandbox(
    data: Path,
    out: Path,
    margin_path: Path,
    ideas_path: Path,
    if1_report: Path,
    flow_root: Path,
    *,
    repo: Path,
    git: Git | None = None,
    now: datetime | None = None,
    gate: Gate = _default_gate,
    ledger_path: Path = trial_ledger.LEDGER_PATH,
    if1_report_sha256: str = st.IF1_REPORT_SHA256,
) -> dict[str, Any]:
    """Screen the named ideas on 2021-2023 only; append each to the log."""
    try:
        gate_result = gate(flow_root)  # first: the owner's requirement
    except of.ReduceError as exc:
        raise StudyError(
            f"consistency gate refused; nothing was screened: {exc}"
        ) from None
    commit = code_commit(git or run_git(st._repo(repo)))
    ideas = load_ideas(ideas_path)
    if (out / GRADUATION_NAME).exists():
        raise StudyError("The graduation record exists: the sandbox is closed.")
    trials = trials_outside(ledger_path)
    st.check_cap(st.read_log(out), ideas, commit)
    margins = st.load_margins(margin_path)
    identity_rows = identity(
        data, margins, if1_report, expected_sha256=if1_report_sha256
    )
    flow = Footprints(flow_root)
    out.mkdir(parents=True, exist_ok=True)
    inputs = st.make_sandbox_inputs(data, out, COINS)
    root = out / st.SANDBOX_INPUTS
    inputs["margin_file_sha256"] = sha256(margin_path.read_bytes()).hexdigest()
    inputs["footprints_manifest_sha256"] = flow.manifest_sha256()
    inputs["if1_report_sha256"] = if1_report_sha256
    inputs_sha256 = sha256(
        json.dumps(inputs, sort_keys=True).encode("utf-8")
    ).hexdigest()
    checks = st.sandbox_checks(root, margins, coins=COINS, taker=False)
    window = st.sandbox_window()
    with localcontext() as context:
        context.prec = st.PRECISION
        base = {
            c: st.base_trades(root, c, checks[c], window, margins, coins=COINS)
            for c in COINS
        }
        hours = {c: hourly(root, c, checks[c], window.end_ms) for c in COINS}
        events, excluded = build_events(flow, {c: base[c]["1x"] for c in COINS}, hours)
        lists: dict[str, dict[str, list[st.BaseTrade]]] = {
            "base": {c: base[c]["1x"] for c in COINS}
        }
        for name in sorted({idea.exit for idea in ideas} - {"base"}):
            lists[name] = {
                c: st.exit_trades(
                    root,
                    c,
                    checks[c],
                    window,
                    margins,
                    base[c]["1x"],
                    name,
                    coins=COINS,
                )
                for c in COINS
            }
        digests = {
            "base_trades": {
                f"{c}:{level}": st.trades_sha256(base[c][level])
                for c in COINS
                for level in st.LEVELS
            },
            "exit_lists_1x": {
                f"{name}:{c}": st.trades_sha256(found[c])
                for name, found in lists.items()
                for c in COINS
            },
        }
        event_rows = [
            {
                "coin": e.coin,
                "side": e.side,
                "signal_close": if1._iso(e.signal_close_ms),
                "level": e.level,
                "atr14": e.atr,
                "holds_6h": e.holds,
                **e.values,
            }
            for e in sorted(events.values(), key=lambda e: (e.coin, e.signal_close_ms))
        ]
        events_text = _dump(
            {
                "label": LABEL,
                "study": STUDY_ID,
                "code_commit": commit,
                "events": event_rows,
                "excluded": excluded,
            }
        )
        events_sha256 = sha256(events_text.encode("utf-8")).hexdigest()
        exclusions = {
            "events": len(events) + len(excluded),
            "excluded": len(excluded),
            "by_coin_and_year": exclusion_counts(excluded),
            "list": excluded,
        }
        texts: list[tuple[Idea, int, str]] = []
        for idea in ideas:
            trades = [t for c in COINS for t in lists[idea.exit][c]]
            result = screen(idea.feature, trades, events)
            body = {
                "label": LABEL,
                "study": STUDY_ID,
                "idea": asdict(idea),
                "exit": idea.exit,
                "code_commit": commit,
                "window": {
                    "start": SANDBOX_START,
                    "end_exclusive": SANDBOX_END_EXCLUSIVE,
                },
                "trials_outside_study": trials,
                "trade_lists_sha256": {
                    c: digests["exit_lists_1x"][f"{idea.exit}:{c}"] for c in COINS
                },
                "events_sha256": events_sha256,
                "exclusions": exclusions,
                "inputs": inputs,
                **result,
            }
            texts.append((idea, result["trades"], _dump(body)))
        rescreens = st.check_rescreens(
            out,
            st.read_log(out),
            [(idea, text) for idea, _n, text in texts],
            commit,
        )
        (out / EVENTS_NAME).write_text(events_text, encoding="utf-8", newline="\n")
        (out / BASE_TRADES_NAME).write_text(
            _dump(
                {
                    "label": LABEL,
                    "study": STUDY_ID,
                    "code_commit": commit,
                    "inputs_sha256": inputs_sha256,
                    "consistency_gate": gate_result,
                    "identity_check": identity_rows,
                    "events_sha256": events_sha256,
                    "window": {
                        "start": SANDBOX_START,
                        "end_exclusive": SANDBOX_END_EXCLUSIVE,
                    },
                    "if1_protocol_sha256": st.IF1_PROTOCOL_SHA256,
                    "digests": digests["base_trades"],
                    "trades": {
                        f"{c}:{level}": [t.record() for t in base[c][level]]
                        for c in COINS
                        for level in st.LEVELS
                    },
                }
            ),
            encoding="utf-8",
            newline="\n",
        )
        folder = out / "screens"
        folder.mkdir(exist_ok=True)
        stamp = (now or datetime.now(UTC)).astimezone(UTC).isoformat()
        done = []
        for idea, count, text in texts:
            path, text_sha = st.write_screen(folder, idea.name, text)
            entry: dict[str, Any] = {
                "name": idea.name,
                "key": idea.key,
                "feature": idea.feature,
                "exit": idea.exit,
                "description": idea.description,
                "screened_at": stamp,
                "code_commit": commit,
                "screen_file": f"screens/{path.name}",
                "screen_sha256": text_sha,
                "inputs_sha256": inputs_sha256,
            }
            if idea.name in rescreens:
                entry["rescreen_of"] = rescreens[idea.name]
            st.append_log(out, entry)
            done.append({"name": idea.name, "key": idea.key, "trades": count})
    log = st.read_log(out)
    distinct = len({row["key"] for row in log})
    return {
        "screened": done,
        "distinct_ideas": distinct,
        "cap": MAX_IDEAS,
        "trials_n": trials + distinct,
        "events": len(events),
        "excluded": len(excluded),
        "digests": digests,
    }


def _rule(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "feature": result["feature"],
        "exit": result["exit"],
        "cuts_per_coin": result["cuts"],
        "definition": "per coin: T1 value < cut1; T2 cut1 <= value < cut2;"
        " T3 value >= cut2",
    }


def run_graduate(
    out: Path,
    *,
    repo: Path,
    git: Git | None = None,
    now: datetime | None = None,
) -> tuple[dict[str, Any], str]:
    """Apply the selection rule once; write the graduation record (or that
    nothing graduates). Its sha256 is posted on #516 before any 2024+ file is
    downloaded (Part 1's ``check_sealed`` requires a graduating record)."""
    commit = code_commit(git or run_git(st._repo(repo)))
    screens, log = st._latest_screens(out)
    latest = {row["key"]: row for row in log}
    try:
        base_file = json.loads((out / BASE_TRADES_NAME).read_text("utf-8"))
    except (OSError, ValueError):
        base_file = {}
    for field, what in (("code_commit", "code commits"), ("inputs_sha256", "inputs")):
        found = {row.get(field) for row in latest.values()} | {base_file.get(field)}
        if len(found) != 1 or None in found:
            raise StudyError(
                "graduate refused: the screens and the base trades come from"
                f" different {what} ({', '.join(sorted(str(c) for c in found))});"
                " nothing was written"
            )
    for name, body in screens.items():
        if body.get("study") != STUDY_ID:
            raise StudyError(f"graduate refused: screen {name} is not {STUDY_ID}")
    with localcontext() as context:
        context.prec = st.PRECISION
        choice = select(screens)
    ideas_screened = len({row["key"] for row in log})
    record: dict[str, Any] = {
        "label": "RESEARCH - graduation record, never actionable",
        "study": STUDY_ID,
        "preregistration": PREREGISTRATION,
        "if1_protocol_sha256": st.IF1_PROTOCOL_SHA256,
        "code_commit": commit,
        "written_at": (now or datetime.now(UTC)).astimezone(UTC).isoformat(),
        "sandbox": {"start": SANDBOX_START, "end_exclusive": SANDBOX_END_EXCLUSIVE},
        "ideas_screened": ideas_screened,
        "trials_n": LEDGER_N_OUTSIDE + ideas_screened,
        "screened_ideas_log_sha256": sha256(
            (out / st.LOG_NAME).read_bytes()
        ).hexdigest(),
        "base_trades_sha256": sha256((out / BASE_TRADES_NAME).read_bytes()).hexdigest(),
        "events_sha256": base_file.get("events_sha256"),
        "inputs_sha256": base_file["inputs_sha256"],
        "ideas": [
            {k: row[k] for k in ("name", "key", "description", "screen_sha256")}
            for row in latest.values()
        ],
        "selection": choice,
        "graduates": choice["graduates"],
    }
    if choice["graduates"]:
        score = screens[choice["score"]]
        scored = choice["scored"][choice["score"]]
        record["score"] = {
            "idea": choice["score"],
            **_rule(score),
            "tiers": scored["order_strong_to_weak"],
            "strong": scored["strong"],
            "weak": scored["weak"],
        }
        record["filters"] = [
            {
                "idea": name,
                **_rule(screens[name]),
                "drop": choice["filter_candidates"][name]["worst"],
            }
            for name in choice["filters"]
        ]
        record["tested_strategy"] = (
            "Test 1: strong minus weak tier hold rate on all sealed base trades by"
            " score tier, unfiltered. Test 2: base trades at the score's exit whose"
            " score is in the strong tier and in no filter's dropped tier, one book;"
            " sealed 2024-01-01 -> 2026-12-04, run once (part 3)."
        )
    text = _dump(record)
    path = out / GRADUATION_NAME
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except FileExistsError:
        raise StudyError("The graduation record is written once; it exists.") from None
    return record, sha256(text.encode("utf-8")).hexdigest()
