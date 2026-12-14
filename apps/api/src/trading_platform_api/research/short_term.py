"""``futures-short-term-quality-v1`` (#711): short-term Futures signal quality.

Pre-registration: #516 ``claude-question:short-term-prereg`` (comment
7676986156), approved in ``owner-answer:short-term-prereg``; working rule
``owner-answer:exploration-sandbox``. Research only: nothing here is
actionable, and live trading stays disabled.

This module holds the parts the draft fixes exactly:

- **Base trades:** IF1's I1-1h breakout, unchanged, replayed on BTCUSDT and
  ETHUSDT separately with IF1's own :func:`intraday_futures.replay` (one coin
  and the I1 rule per run). IF1's protocol digest, which is its strategy
  digest, must equal :data:`IF1_PROTOCOL_SHA256`, or nothing runs. A per-coin
  replay differs from the 13-coin IF1 run only where IF1 skipped an entry for
  lack of free margin (``skipped_no_margin``): every trade's net return is per
  USDT of notional, so a capped entry has the same return.
- **Costs:** IF1's major-coin costs, 5 bps taker fee and 3 bps slippage per
  side: 0.16 % a round trip, 0.24 % in the 1.5x run.
- **The frozen lists:** one per cost level, because IF1 replays each level as
  its own book and the fill slippage moves the stop (IF1's own I1-1h counts
  differ: BTCUSDT 713 at 1x, 715 at 1.5x). Each trade: coin, cost level, side,
  signal close, entry and exit time, exit reason and net return, hashed
  (sha256 of canonical JSON). The sandbox screens use the 1x lists.
- **Precision:** every computation runs at IF1's Decimal precision (40
  digits), so a replay reproduces IF1's figures exactly.
"""

from __future__ import annotations

import bisect
import json
import os
import re
from collections import deque
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path
from typing import Any

from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research.carry import digest
from trading_platform_api.research.carry_inputs import (
    MarginSchedule,
    load_margin_schedule,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.provenance import (
    Git,
    ProvenanceError,
    code_commit,
    run_git,
)
from trading_platform_api.research.report import StudyError, _jsonable

D = Decimal
STUDY_ID = "futures-short-term-quality-v1"
PREREGISTRATION = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7676986156"
)
COINS = ("BTCUSDT", "ETHUSDT")
BASE_RULE = "I1"
BASE_INTERVAL = "1h"
# digest(asdict(intraday_futures.PROTOCOL)) at IF1's run commit e879cfa.
IF1_PROTOCOL_SHA256 = "1192c1ecd6974562f0875d6f88c1d167edfe80c43100489bab86632ddef136dd"  # pragma: allowlist secret
SANDBOX_START = "2021-01-01"
SANDBOX_END_EXCLUSIVE = "2024-01-01"
SEALED_START = "2024-01-01"
SEALED_END_EXCLUSIVE = "2026-12-05"  # through 2026-12-04, 1,069 days
PRECISION = 40  # IF1's run_intraday_study context
LEVELS = {"1x": D(1), "1.5x": if1.PROTOCOL.cost_stress}


def _ms(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


def round_trip_cost(multiplier: Decimal = D(1)) -> Decimal:
    """Fees and slippage on both sides for BTCUSDT or ETHUSDT (IF1's majors)."""
    fee, slippage = if1.costs(if1.PROTOCOL, "BTCUSDT", multiplier)
    return 2 * (fee + slippage)


def check_base_rule(protocol: if1.IntradayProtocol = if1.PROTOCOL) -> str:
    """IF1's frozen protocol digest; any change to the rule stops the study."""
    found = digest(asdict(protocol))
    if found != IF1_PROTOCOL_SHA256:
        raise StudyError(
            f"IF1's protocol digest is {found}, not the frozen {IF1_PROTOCOL_SHA256}:"
            " the I1-1h base rule changed, so the base trades cannot be replayed."
        )
    return found


def coin_protocol(
    coin: str, coins: tuple[str, ...] | None = None
) -> if1.IntradayProtocol:
    """IF1's protocol with one coin and the I1 rule; every rule parameter kept.
    ``coins`` is the calling study's coin list (default: this study's)."""
    allowed = COINS if coins is None else coins
    if coin not in allowed or coin not in if1.PROTOCOL.symbols:
        raise StudyError(f"{coin} is not a study coin ({', '.join(allowed)}).")
    return replace(
        if1.PROTOCOL, symbols=(coin,), rules=(BASE_RULE,), timeframes=(BASE_INTERVAL,)
    )


@dataclass(frozen=True)
class BaseTrade:
    coin: str
    cost: str  # "1x" or "1.5x": the book the trade comes from
    side: int  # +1 long, -1 short
    signal_close_ms: int  # close of the bar whose close gave the signal
    entry_ms: int  # the fill: the open of the next available bar
    exit_ms: int
    reason: str
    net: Decimal  # per USDT of notional: fees, slippage and funding included

    def record(self) -> dict[str, Any]:
        return {
            "coin": self.coin,
            "cost": self.cost,
            "side": self.side,
            "signal_close_ms": self.signal_close_ms,
            "entry_ms": self.entry_ms,
            "exit_ms": self.exit_ms,
            "reason": self.reason,
            "net": str(self.net),
        }


def trades_sha256(trades: list[BaseTrade]) -> str:
    text = json.dumps(
        [t.record() for t in trades], sort_keys=True, separators=(",", ":")
    )
    return sha256(text.encode("utf-8")).hexdigest()


def _signal_closes(
    root: Path, coin: str, files: dict[str, if1.FileCheck], end_ms: int
) -> list[int]:
    return [
        bar.open_ms
        for bar in if1.bars(
            if1.kline_path(root, coin, "klines", BASE_INTERVAL),
            files[f"klines_{BASE_INTERVAL}"].sha256,
            end_ms,
        )
    ]


def _signal_close(opens: list[int], coin: str, entry_ms: int) -> int:
    index = bisect.bisect_left(opens, entry_ms) - 1
    if index < 0 or opens[index + 1] != entry_ms:
        raise StudyError(f"{coin}: no signal bar before the fill {entry_ms}.")
    return opens[index] + HOUR_MS


def base_trades(
    root: Path,
    coin: str,
    files: dict[str, if1.FileCheck],
    window: if1.SetWindow,
    margins: MarginSchedule,
    *,
    coins: tuple[str, ...] | None = None,
) -> dict[str, list[BaseTrade]]:
    """I1-1h on one coin over ``window``, one list per cost level (IF1's replay;
    rows at or after the window end are hashed, never parsed)."""
    check_base_rule()
    protocol = coin_protocol(coin, coins)
    checks = {coin: files}
    starts = if1.symbol_starts(checks, window.start_ms, BASE_INTERVAL)
    with localcontext() as context:
        context.prec = PRECISION
        run = if1.replay(root, checks, starts, window, BASE_INTERVAL, margins, protocol)
    opens = _signal_closes(root, coin, files, window.end_ms)
    return {
        level: [
            BaseTrade(
                coin,
                level,
                t.side,
                _signal_close(opens, coin, t.entry_ms),
                t.entry_ms,
                t.exit_ms,
                t.reason,
                t.net_return,
            )
            for t in run["books"][(BASE_RULE, multiplier)].trades
        ]
        for level, multiplier in LEVELS.items()
    }


# --------------------------------------------------------------------------
# Sandbox inputs: copies cut at 2024-01-01 (owner-answer:711-ambiguities 12).

SANDBOX_INPUTS = "sandbox-inputs"
DATASETS = ("klines_1h", "mark_1h", "funding")


def _source_files(root: Path, coin: str) -> dict[str, Path]:
    return {
        "klines_1h": if1.kline_path(root, coin, "klines", BASE_INTERVAL),
        "mark_1h": if1.kline_path(root, coin, "mark", BASE_INTERVAL),
        "funding": if1.funding_path(root, coin),
    }


def cut_copy(source: Path, target: Path, end_ms: int) -> dict[str, Any]:
    """Copy ``source`` up to (not including) the first row at or after
    ``end_ms``. Only each row's timestamp is read; the source is never
    modified. The copy keeps every provenance field and gets its own
    ``content_sha256``; the source file's sha256 is returned for the record."""
    raw = source.read_bytes()
    header, body = raw.decode("utf-8").split("\n", 1)
    prefix = header.rsplit(" content_sha256=", 1)[0]
    columns, _, rows = body.partition("\n")
    kept: list[str] = []
    for line in rows.split("\n"):
        if not line:
            continue
        if int(line.split(",", 1)[0]) >= end_ms:
            break
        kept.append(line)
    new_body = columns + "\n" + "".join(f"{line}\n" for line in kept)
    content = sha256((prefix + "\n" + new_body).encode("utf-8")).hexdigest()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f"{prefix} content_sha256={content}\n{new_body}", encoding="utf-8", newline="\n"
    )
    return {
        "file": target.name,
        "source_sha256": sha256(raw).hexdigest(),
        "copy_sha256": sha256(target.read_bytes()).hexdigest(),
        "rows": len(kept),
    }


def make_sandbox_inputs(
    source_root: Path, out: Path, coins: tuple[str, ...] | None = None
) -> dict[str, Any]:
    """Cut copies of every coin's 1h klines, 1h mark and funding file."""
    end = _ms(SANDBOX_END_EXCLUSIVE)
    folder = out / SANDBOX_INPUTS / "um-futures"
    record: dict[str, Any] = {"end_exclusive": SANDBOX_END_EXCLUSIVE, "files": {}}
    for coin in COINS if coins is None else coins:
        for name, path in _source_files(source_root, coin).items():
            record["files"][f"{coin}:{name}"] = cut_copy(path, folder / path.name, end)
    return record


def load_margins(path: Path) -> MarginSchedule:
    """IF1's margin file, read with IF1's own symbol list (#711).

    The study reuses IF1's file, which holds tiers for all 13 IF1 symbols;
    reading it with only BTCUSDT and ETHUSDT refused the other 11 symbols'
    tiers as invalid. A tier for a symbol outside IF1's list is still
    refused, and BTCUSDT and ETHUSDT coverage over the study's dates is
    checked by the stage's input checks."""
    return load_margin_schedule(path, if1.PROTOCOL.symbols)


def sandbox_checks(
    root: Path,
    margins: MarginSchedule,
    *,
    coins: tuple[str, ...] | None = None,
    taker: bool = True,
) -> dict[str, dict[str, if1.FileCheck]]:
    """Validate the cut copies with IF1's reader; refuse any 2024+ row, a file
    without taker-buy columns (when ``taker``), a short warm-up or uncovered
    margin tiers."""
    end = _ms(SANDBOX_END_EXCLUSIVE)
    checks: dict[str, dict[str, if1.FileCheck]] = {}
    problems: list[str] = []
    coins = COINS if coins is None else coins
    for coin in coins:
        try:
            paths = _source_files(root, coin)
            hours = paths["funding"].stem.rsplit("_", 1)[1]
            files = {
                "funding": if1.check_file(
                    paths["funding"], coin, "funding", "1h", hours
                ),
                "klines_1h": if1.check_file(paths["klines_1h"], coin, "klines", "1h"),
                "mark_1h": if1.check_file(paths["mark_1h"], coin, "mark", "1h"),
            }
        except (StudyError, ValueError, OSError, IndexError) as exc:
            problems.append(f"{coin}: {exc}")
            continue
        for name, check in files.items():
            if check.last_ms >= end:
                problems.append(f"{coin} {name}: holds a row at or after 2024-01-01")
        with paths["klines_1h"].open("r", encoding="utf-8") as handle:
            handle.readline()
            if taker and handle.readline().strip().count(",") != 8:
                problems.append(
                    f"{coin} klines_1h: no taker-buy columns (re-fetch, README #711)"
                )
        start = if1.start_check(
            paths["klines_1h"], files["klines_1h"].first_ms, if1.PROTOCOL
        )
        if start:
            problems.append(f"{coin} klines_1h: {start}")
        problems += if1.settlement_problems(
            root,
            coin,
            files,
            files["klines_1h"].first_ms,
            end,
            coin_protocol(coin, coins),
        )
        try:
            if1._check_margin_coverage(
                margins,
                coin,
                datetime.fromtimestamp(_ms(if1.PROTOCOL.warmup_start) / 1000, UTC),
                datetime.fromtimestamp(end / 1000, UTC),
                if1.PROTOCOL.capital_usdt * 4,
            )
        except StudyError as exc:
            problems.append(str(exc))
        checks[coin] = files
    if problems:
        raise StudyError("sandbox inputs refused: " + "; ".join(problems))
    return checks


# --------------------------------------------------------------------------
# Entry features (pre-registration b; owner-answer:711-ambiguities 11): each
# uses only bars closed at or before the signal bar's close.

FEATURES = {
    "taker_1": "taker",
    "taker_4": "taker",
    "taker_24": "taker",
    "funding": "funding",
    "vol_regime": "volatility",
    "htf_trend": "trend",
    "session": "session",
}
CONTINUOUS = ("taker_1", "taker_4", "taker_24", "funding", "vol_regime")
SESSIONS = ("00-07", "08-15", "16-23")
EXITS = {"base": None, "24h": 24 * HOUR_MS, "48h": 48 * HOUR_MS}
DAY_MS = 24 * HOUR_MS


def _std(values: list[Decimal]) -> Decimal | None:
    if len(values) < 2:
        return None
    mean = sum(values, D(0)) / len(values)
    return (sum(((v - mean) ** 2 for v in values), D(0)) / (len(values) - 1)).sqrt()


def features_at(
    root: Path,
    coin: str,
    files: dict[str, if1.FileCheck],
    end_ms: int,
    wanted: dict[int, int],
) -> dict[int, dict[str, Any]]:
    """Features at each signal close in ``wanted`` (signal close -> side)."""
    funding = sorted(
        (int(row[0]), D(row[1]))
        for row in if1.stream_rows(
            root / "um-futures" / files["funding"].path, files["funding"].sha256, end_ms
        )
    )
    funding_times = [at for at, _ in funding]
    taker: deque[tuple[Decimal, Decimal]] = deque(maxlen=24)
    closes: deque[Decimal] = deque(maxlen=721)
    ema20, ema50 = if1.Ema(20), if1.Ema(50)
    day = -1
    day_close: Decimal | None = None
    fast: Decimal | None = None
    slow: Decimal | None = None
    out: dict[int, dict[str, Any]] = {}
    for row in if1.stream_rows(
        if1.kline_path(root, coin, "klines", BASE_INTERVAL),
        files["klines_1h"].sha256,
        end_ms,
    ):
        open_ms = int(row[0])
        close = D(row[4])
        if open_ms // DAY_MS != day:
            if day >= 0 and day_close is not None:
                fast, slow = ema20.update(day_close), ema50.update(day_close)
            day, day_close = open_ms // DAY_MS, None
        day_close = close
        close_ms = open_ms + HOUR_MS
        if close_ms % DAY_MS == 0:  # the day closes with this bar
            fast, slow = ema20.update(close), ema50.update(close)
            day_close = None
        taker.append((D(row[7]), D(row[5])))
        closes.append(close)
        side = wanted.get(close_ms)
        if side is None:
            continue
        values: dict[str, Any] = {}
        for k in (1, 4, 24):
            part = list(taker)[-k:]
            volume = sum((v for _, v in part), D(0))
            values[f"taker_{k}"] = (
                None
                if len(part) < k or volume == 0
                else (sum((b for b, _ in part), D(0)) / volume - D("0.5")) * side
            )
        index = bisect.bisect_right(funding_times, close_ms) - 1
        values["funding"] = None if index < 0 else funding[index][1] * side
        series = list(closes)
        returns = [b / a - 1 for a, b in zip(series, series[1:], strict=False)]
        short, long_ = _std(returns[-24:]), _std(returns[-720:])
        values["vol_regime"] = (
            short / long_
            if len(returns) >= 720 and short is not None and long_
            else None
        )
        values["htf_trend"] = (
            None
            if fast is None or slow is None or fast == slow
            else (1 if (fast > slow) == (side > 0) else -1)
        )
        values["session"] = SESSIONS[((close_ms - HOUR_MS) % DAY_MS) // (8 * HOUR_MS)]
        out[close_ms] = values
    return out


# --------------------------------------------------------------------------
# Time exits (owner-answer:711-ambiguities 2): the base entries with the 2xATR14
# stop kept and an exit at the open 24h or 48h after entry; a base entry that
# overlaps an open position on the same coin is skipped.


def time_exit_trades(
    root: Path,
    coin: str,
    files: dict[str, if1.FileCheck],
    window: if1.SetWindow,
    margins: MarginSchedule,
    base: list[BaseTrade],
    hold_ms: int,
    *,
    coins: tuple[str, ...] | None = None,
) -> list[BaseTrade]:
    """The base list's entries (one cost level) with a fixed time exit."""
    levels = {t.cost for t in base}
    if len(levels) > 1:
        raise StudyError("time exits take one cost level's base list at a time")
    level = levels.pop() if levels else "1x"
    protocol = coin_protocol(coin, coins)
    book = if1.Book(BASE_RULE, LEVELS[level], protocol, margins, protocol.capital_usdt)
    entries = {t.entry_ms: t for t in base}
    funding = {
        int(row[0]): D(row[1])
        for row in if1.stream_rows(
            root / "um-futures" / files["funding"].path,
            files["funding"].sha256,
            window.end_ms,
        )
    }
    marks = if1.bars(
        if1.kline_path(root, coin, "mark", BASE_INTERVAL),
        files["mark_1h"].sha256,
        window.end_ms,
    )
    next_mark = next(marks, None)
    atr = if1.WilderAtr(protocol.atr_period)
    distance: Decimal | None = None  # 2 x ATR14 of the last closed bar
    taken: dict[int, BaseTrade] = {}
    last: if1.Bar | None = None
    with localcontext() as context:
        context.prec = PRECISION
        for bar in if1.bars(
            if1.kline_path(root, coin, "klines", BASE_INTERVAL),
            files["klines_1h"].sha256,
            window.end_ms,
        ):
            while next_mark is not None and next_mark.open_ms < bar.open_ms:
                next_mark = next(marks, None)
            mark = (
                next_mark
                if next_mark is not None and next_mark.open_ms == bar.open_ms
                else None
            )
            position = book.positions.get(coin)
            rate = funding.get(bar.open_ms)
            if rate is not None and position is not None:
                if mark is None:
                    raise StudyError(
                        f"{coin} {if1._iso(bar.open_ms)}: funding settlement without"
                        " a mark price while a position is open"
                    )
                book.settle(coin, bar.open_ms, rate, mark.open)
            if position is not None and bar.open_ms >= position.entry_ms + hold_ms:
                book.close(coin, bar.open, bar.open_ms, "TIME_EXIT")
            trade = entries.get(bar.open_ms)
            if trade is not None and coin not in book.positions and distance:
                book.enter(coin, bar, trade.side, distance)
                if coin in book.positions:
                    taken[bar.open_ms] = trade
            book.intrabar(coin, bar, mark, HOUR_MS)
            held = book.positions.get(coin)
            if held is not None:
                held.bars += 1
                held.mtm = book.value(held, bar.close)
            value = atr.update(bar.high, bar.low, bar.close)
            distance = None if value is None else protocol.breakout_stop_atr * value
            last = bar
        if coin in book.positions and last is not None:
            book.close(coin, last.close, last.open_ms + HOUR_MS, "END_OF_SET")
    return [
        BaseTrade(
            coin,
            level,
            t.side,
            taken[t.entry_ms].signal_close_ms,
            t.entry_ms,
            t.exit_ms,
            t.reason,
            t.net_return,
        )
        for t in book.trades
    ]


# --------------------------------------------------------------------------
# Managed stops (owner-answer:711-exit-ideas; definitions in
# claude-question:711-exit-ideas on #711). The base list's entries, the
# initial stop S0 = E - 2A, the base signal exit (close beyond the prior
# 24-bar extreme, out at the next open), liquidation before stops and gap
# exits at the open are kept; only the stop moves. E is the entry fill, A the
# ATR14 at the signal bar (the base stop distance / 2). Shorts mirror.
#   trail-3atr: for bar t the stop is max(S0, H - 3A), H the highest high from
#     the entry bar through bar t-1 (H = E on the entry bar).
#   be-2atr: once a bar's high >= E + 2A (the entry bar counts), the stop is
#     B = E x 1.0016 from the next bar's open; in the trigger bar only S0.
#   level-1atr (owner-answer:711-levelstop): the stop is max(S0, L - 1A) from
#     the entry bar, L the signal bar's breakout level (IF1's: the highest
#     high of the 48 bars before the signal bar); if the fill is already at or
#     below L - 1A, only S0 applies.
# A stop and a favourable level touched in one bar: the stop is checked first
# (the worse outcome). Costs and fills are IF1's (Book). Entries are the base
# list's; a base entry that overlaps an open position is skipped, as for the
# time exits.

MANAGED_EXITS = {
    "trail-3atr": {"trail_atr": D(3)},
    "be-2atr": {"trigger_atr": D(2), "break_even": D("0.0016")},
    "level-1atr": {"level_atr": D(1)},
}


def new_state(
    fill: Decimal, distance: Decimal, s0: Decimal, level: Decimal | None = None
) -> dict[str, Any]:
    """A managed position at entry: E, A (= the 2 x ATR14 distance / 2), S0
    and the signal bar's breakout level L."""
    atr = distance / if1.PROTOCOL.breakout_stop_atr
    return {
        "fill": fill,
        "atr": atr,
        "s0": s0,
        "extreme": fill,
        "armed": False,
        "level": level,
    }


def managed_stop(side: int, state: dict[str, Any], rule: dict[str, Decimal]) -> Decimal:
    """The stop for the coming bar, from what was known at its open."""
    fill, atr, s0 = state["fill"], state["atr"], state["s0"]
    if "trail_atr" in rule:
        trail = state["extreme"] - side * rule["trail_atr"] * atr
        return max(s0, trail) if side > 0 else min(s0, trail)
    if "level_atr" in rule:
        stop = state["level"] - side * rule["level_atr"] * atr
        if side * (fill - stop) <= 0:
            return s0  # the fill is already at or beyond the level stop
        return max(s0, stop) if side > 0 else min(s0, stop)
    if state["armed"]:
        return fill * (1 + side * rule["break_even"])
    return s0


def after_bar(
    side: int, state: dict[str, Any], rule: dict[str, Decimal], bar: if1.Bar
) -> None:
    """After a bar the position survived: the extreme since entry and the
    break-even trigger (effective from the next bar's open, never this one)."""
    best = bar.high if side > 0 else bar.low
    if side * (best - state["extreme"]) > 0:
        state["extreme"] = best
    if "trigger_atr" in rule:
        level = state["fill"] + side * rule["trigger_atr"] * state["atr"]
        if side * (best - level) >= 0:
            state["armed"] = True


def managed_exit_trades(
    root: Path,
    coin: str,
    files: dict[str, if1.FileCheck],
    window: if1.SetWindow,
    margins: MarginSchedule,
    base: list[BaseTrade],
    exit_name: str,
    *,
    rule: dict[str, Decimal] | None = None,
    coins: tuple[str, ...] | None = None,
) -> list[BaseTrade]:
    """The base list's entries (one cost level) with a managed stop."""
    levels = {t.cost for t in base}
    if len(levels) > 1:
        raise StudyError("managed exits take one cost level's base list at a time")
    if rule is None:
        if exit_name not in MANAGED_EXITS:
            raise StudyError(f"unknown managed exit {exit_name!r}")
        rule = MANAGED_EXITS[exit_name]
    level = levels.pop() if levels else "1x"
    protocol = coin_protocol(coin, coins)
    book = if1.Book(BASE_RULE, LEVELS[level], protocol, margins, protocol.capital_usdt)
    entries = {t.entry_ms: t for t in base}
    funding = {
        int(row[0]): D(row[1])
        for row in if1.stream_rows(
            root / "um-futures" / files["funding"].path,
            files["funding"].sha256,
            window.end_ms,
        )
    }
    marks = if1.bars(
        if1.kline_path(root, coin, "mark", BASE_INTERVAL),
        files["mark_1h"].sha256,
        window.end_ms,
    )
    next_mark = next(marks, None)
    signals = if1.SymbolSignals(protocol, BASE_INTERVAL)
    # The breakout levels as IF1 computes them (SymbolSignals does not expose
    # them): the extreme of the 48 bars before each bar.
    highest = if1.PriorExtreme(protocol.breakout_bars, highest=True)
    lowest = if1.PriorExtreme(protocol.breakout_bars, highest=False)
    breakout: tuple[Decimal | None, Decimal | None] = (None, None)
    distance: Decimal | None = None  # 2 x ATR14 of the last closed bar
    pending_exit = False
    taken: dict[int, BaseTrade] = {}
    # Per open position: E, A, S0, the extreme since entry (through the last
    # closed bar) and whether the break-even trigger has fired.
    state: dict[str, Any] = {}
    last: if1.Bar | None = None
    with localcontext() as context:
        context.prec = PRECISION
        for bar in if1.bars(
            if1.kline_path(root, coin, "klines", BASE_INTERVAL),
            files["klines_1h"].sha256,
            window.end_ms,
        ):
            while next_mark is not None and next_mark.open_ms < bar.open_ms:
                next_mark = next(marks, None)
            mark = (
                next_mark
                if next_mark is not None and next_mark.open_ms == bar.open_ms
                else None
            )
            position = book.positions.get(coin)
            rate = funding.get(bar.open_ms)
            if rate is not None and position is not None:
                if mark is None:
                    raise StudyError(
                        f"{coin} {if1._iso(bar.open_ms)}: funding settlement without"
                        " a mark price while a position is open"
                    )
                book.settle(coin, bar.open_ms, rate, mark.open)
            if pending_exit and position is not None:
                book.close(coin, bar.open, bar.open_ms, "SIGNAL_EXIT")
            pending_exit = False
            trade = entries.get(bar.open_ms)
            if trade is not None and coin not in book.positions and distance:
                book.enter(coin, bar, trade.side, distance)
                if coin in book.positions:
                    taken[bar.open_ms] = trade
                    opened = book.positions[coin]
                    edge = breakout[0] if opened.side > 0 else breakout[1]
                    if "level_atr" in rule and edge is None:
                        raise StudyError(
                            f"{coin} {if1._iso(bar.open_ms)}: no breakout level"
                        )
                    state = new_state(opened.fill, distance, opened.stop, edge)
            held = book.positions.get(coin)
            if held is not None:
                held.stop = managed_stop(held.side, state, rule)
            book.intrabar(coin, bar, mark, HOUR_MS)
            held = book.positions.get(coin)
            if held is not None:
                after_bar(held.side, state, rule, bar)
                held.bars += 1
                held.mtm = book.value(held, bar.close)
            signal = signals.update(bar, None, own=True)
            breakout = (highest.update(bar.high), lowest.update(bar.low))
            if held is not None:
                exits = signal.exit_long if held.side > 0 else signal.exit_short
                pending_exit = exits[BASE_RULE]
            distance = signal.stop_distance[BASE_RULE]
            last = bar
        if coin in book.positions and last is not None:
            book.close(coin, last.close, last.open_ms + HOUR_MS, "END_OF_SET")
    return [
        BaseTrade(
            coin,
            level,
            t.side,
            taken[t.entry_ms].signal_close_ms,
            t.entry_ms,
            t.exit_ms,
            t.reason,
            t.net_return,
        )
        for t in book.trades
    ]


def exit_trades(
    root: Path,
    coin: str,
    files: dict[str, if1.FileCheck],
    window: if1.SetWindow,
    margins: MarginSchedule,
    base: list[BaseTrade],
    exit_name: str,
    *,
    coins: tuple[str, ...] | None = None,
) -> list[BaseTrade]:
    """One cost level's trade list at ``exit_name`` (base, time or managed)."""
    if exit_name in MANAGED_EXITS:
        return managed_exit_trades(
            root, coin, files, window, margins, base, exit_name, coins=coins
        )
    hold = EXITS[exit_name]
    if hold is None:
        return base
    return time_exit_trades(root, coin, files, window, margins, base, hold, coins=coins)


# --------------------------------------------------------------------------
# Screens: tiers per feature on the 2021-2023 trades, by year and coin.

YEARS = (2021, 2022, 2023)
FAMILIES = sorted(set(FEATURES.values()))


def _year(ms: int) -> int:
    return datetime.fromtimestamp(ms / 1000, UTC).year


def tercile_cuts(values: list[Decimal]) -> tuple[Decimal, Decimal]:
    """Cut values pooled across both coins: the sorted values at floor(n/3)
    and floor(2n/3); T1 < cut1 <= T2 < cut2 <= T3."""
    ordered = sorted(values)
    if len(ordered) < 3:
        raise StudyError("fewer than three feature values: no terciles")
    return ordered[len(ordered) // 3], ordered[2 * len(ordered) // 3]


def raw_tier(
    feature: str, value: Any, cuts: tuple[Decimal, Decimal] | None
) -> str | None:
    """T1/T2/T3 for a continuous feature; with/against; or the session."""
    if value is None:
        return None
    if feature in CONTINUOUS:
        assert cuts is not None
        return "T1" if value < cuts[0] else "T2" if value < cuts[1] else "T3"
    if feature == "htf_trend":
        return "with" if value > 0 else "against"
    return str(value)


def _cell() -> dict[str, Any]:
    return {"trades": 0, "net_sum": D(0), "wins": 0}


def _add(cell: dict[str, Any], net: Decimal) -> None:
    cell["trades"] += 1
    cell["net_sum"] += net
    cell["wins"] += int(net > 0)


def _mean(cell: dict[str, Any]) -> Decimal | None:
    return cell["net_sum"] / cell["trades"] if cell["trades"] else None


def screen(
    feature: str, trades: list[BaseTrade], values: dict[tuple[str, int], dict[str, Any]]
) -> dict[str, Any]:
    """One idea's table: per tier and in all, overall, per year, per coin and
    per year x coin: trades, net return per trade (1x), win rate. No verdict."""
    known = [values[(t.coin, t.signal_close_ms)][feature] for t in trades]
    cuts = (
        tercile_cuts([v for v in known if v is not None])
        if feature in CONTINUOUS
        else None
    )
    groups: dict[str, dict[str, dict[str, Any]]] = {}
    missing = 0
    for trade, value in zip(trades, known, strict=True):
        tier = raw_tier(feature, value, cuts)
        if tier is None:
            missing += 1
        year = str(_year(trade.entry_ms))
        for name in ("ALL", tier):
            if name is None:
                continue
            table = groups.setdefault(name, {})
            for key in ("all", year, trade.coin, f"{year}:{trade.coin}"):
                _add(table.setdefault(key, _cell()), trade.net)
    return {
        "feature": feature,
        "family": FEATURES[feature],
        "cuts": None if cuts is None else [str(c) for c in cuts],
        "trades": len(trades),
        "feature_missing": missing,
        "groups": groups,
    }


def _jsonable_screen(result: dict[str, Any]) -> dict[str, Any]:
    out = dict(result)
    out["groups"] = {
        name: {
            key: {
                "trades": cell["trades"],
                "net_sum": str(cell["net_sum"]),
                "net_per_trade": None if not cell["trades"] else str(_mean(cell)),
                "win_rate": None
                if not cell["trades"]
                else str(D(cell["wins"]) / cell["trades"]),
            }
            for key, cell in sorted(table.items())
        }
        for name, table in sorted(result["groups"].items())
    }
    return out


# --------------------------------------------------------------------------
# Ideas: a named idea file, and the append-only screened-ideas log capped at 12
# distinct ideas (owner-answer:711-ambiguities 1).

MAX_IDEAS = 12
LOG_NAME = "screened-ideas.jsonl"
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")


@dataclass(frozen=True)
class Idea:
    name: str
    feature: str
    exit: str
    description: str

    @property
    def key(self) -> str:
        return f"{self.feature}@{self.exit}"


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
        if not NAME.fullmatch(idea.name):
            raise StudyError(f"idea name {idea.name!r}: lowercase letters, digits, '-'")
        if idea.feature not in FEATURES:
            raise StudyError(f"idea {idea.name}: unknown feature {idea.feature!r}")
        if idea.exit not in EXITS and idea.exit not in MANAGED_EXITS:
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


def read_log(out: Path) -> list[dict[str, Any]]:
    path = out / LOG_NAME
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]
    previous = "0" * 64
    for row in rows:
        if row.get("prev_sha256") != previous:
            raise StudyError(
                f"{path}: the screened-ideas log was edited (chain broken)"
            )
        previous = sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
    return rows


def check_cap(log: list[dict[str, Any]], ideas: list[Idea], commit: str) -> None:
    """Refuse before screening anything when the log would pass 12 distinct
    ideas or a name would be reused for a different feature+exit. A logged
    idea re-screened at another code commit is checked after screening, before
    anything is written (``check_rescreens``)."""
    named = {row["name"]: row["key"] for row in log}
    for idea in ideas:
        if named.get(idea.name, idea.key) != idea.key:
            raise StudyError(
                f"idea name {idea.name} was screened as {named[idea.name]}; a changed"
                " variant is a new idea and needs a new name"
            )
    keys = {row["key"] for row in log} | {idea.key for idea in ideas}
    if len(keys) > MAX_IDEAS:
        raise StudyError(
            f"the sandbox cap is {MAX_IDEAS} distinct ideas; this run would make"
            f" {len(keys)} ({len({row['key'] for row in log})} already screened)."
            " Nothing was screened."
        )


def content_sha256(text: str) -> str:
    """A screen file's sha256 without its ``code_commit`` field: the screen
    file names the commit it was made at, so two screens at different commits
    are compared on everything else, byte for byte (canonical JSON)."""
    body = json.loads(text)
    body.pop("code_commit", None)
    return sha256(_dump(body).encode("utf-8")).hexdigest()


def check_rescreens(
    out: Path, log: list[dict[str, Any]], screens: list[tuple[Idea, str]], commit: str
) -> dict[str, dict[str, str]]:
    """A logged idea may be re-screened at a NEW commit only if its new screen
    is identical (all but the commit) to its latest logged screen; then it is
    not a new idea. Any difference refuses the whole run before anything is
    written: a changed variant is a new idea (owner, #711 exit types).

    Returns, per re-screened idea name, the logged screen it reproduces."""
    latest = {row["key"]: row for row in log}
    found: dict[str, dict[str, str]] = {}
    for idea, text in screens:
        row = latest.get(idea.key)
        if row is None or row.get("code_commit") == commit:
            continue
        logged_text = (out / row["screen_file"]).read_text("utf-8")
        if sha256(logged_text.encode("utf-8")).hexdigest() != row["screen_sha256"]:
            raise StudyError(f"{row['screen_file']}: changed after it was logged")
        logged = content_sha256(logged_text)
        if content_sha256(text) != logged:
            raise StudyError(
                f"idea {idea.name} ({idea.key}) was screened at commit"
                f" {row.get('code_commit')}; its screen at {commit} differs, and a"
                " changed variant is a new idea (needs a new name). Nothing was"
                " written."
            )
        found[idea.name] = {
            "code_commit": str(row.get("code_commit")),
            "screen_file": row["screen_file"],
            "screen_sha256": row["screen_sha256"],
            "content_sha256": logged,
        }
    return found


def append_log(out: Path, entry: dict[str, Any]) -> None:
    rows = read_log(out)
    previous = (
        "0" * 64
        if not rows
        else sha256(json.dumps(rows[-1], sort_keys=True).encode()).hexdigest()
    )
    line = json.dumps({**entry, "prev_sha256": previous}, sort_keys=True)
    with (out / LOG_NAME).open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
        handle.flush()
        os.fsync(handle.fileno())


# --------------------------------------------------------------------------
# Selection (pre-registration d; owner-answer:711-ambiguities 3-6).


def _groups(result: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    return {
        name: {
            key: {"trades": cell["trades"], "net_sum": D(cell["net_sum"])}
            for key, cell in table.items()
        }
        for name, table in result["groups"].items()
    }


def _pooled(groups: dict[str, Any], name: str, key: str = "all") -> Decimal | None:
    cell = groups.get(name, {}).get(key)
    if not cell or not cell["trades"]:
        return None
    return cell["net_sum"] / cell["trades"]


def tier_names(result: dict[str, Any]) -> list[str]:
    feature = result["feature"]
    if feature in CONTINUOUS:
        return ["T1", "T2", "T3"]
    if feature == "htf_trend":
        return ["with", "against"]
    return list(SESSIONS)


def strong_and_weak(result: dict[str, Any]) -> tuple[str, str, list[str]] | None:
    """Continuous: the better end (T1 or T3, chosen on 2021-2023) is strong;
    htf_trend: with is always strong; sessions ranked by net return per trade."""
    groups = _groups(result)
    names = [n for n in tier_names(result) if _pooled(groups, n) is not None]
    feature = result["feature"]
    if feature in CONTINUOUS:
        ends: list[str] = [n for n in ("T1", "T3") if n in names]
        if len(ends) < 2:
            return None
        top = sorted(ends, key=lambda n: (_pooled(groups, n), n), reverse=True)
        return top[0], top[1], [top[0], "T2", top[1]]
    if len(names) < 2:
        return None
    if feature == "htf_trend":
        # Fixed in advance (owner-answer:711-ambiguities 4): with is strong.
        return "with", "against", ["with", "against"]
    ordered = sorted(names, key=lambda n: (_pooled(groups, n), n), reverse=True)
    return ordered[0], ordered[-1], ordered


def score_candidate(result: dict[str, Any]) -> dict[str, Any] | None:
    """Strong minus weak per year x coin cell: all six must be > 0."""
    found = strong_and_weak(result)
    if found is None:
        return None
    strong, weak, order = found
    groups = _groups(result)
    cells = {}
    for year in YEARS:
        for coin in COINS:
            key = f"{year}:{coin}"
            a, b = _pooled(groups, strong, key), _pooled(groups, weak, key)
            cells[key] = None if a is None or b is None else a - b
    pooled_strong, pooled_weak = _pooled(groups, strong), _pooled(groups, weak)
    assert pooled_strong is not None and pooled_weak is not None
    return {
        "strong": strong,
        "weak": weak,
        "order_strong_to_weak": order,
        "cells": cells,
        "difference": pooled_strong - pooled_weak,
        "qualifies": all(v is not None and v > 0 for v in cells.values()),
    }


def filter_candidate(result: dict[str, Any]) -> dict[str, Any] | None:
    """Dropping the worst tier must raise net return per trade in each year
    (coins pooled, all 2021-2023 trades at this exit)."""
    groups = _groups(result)
    names = [n for n in tier_names(result) if _pooled(groups, n) is not None]
    if len(names) < 2:
        return None
    worst = min(names, key=lambda n: (_pooled(groups, n), n))
    years: dict[str, Decimal | None] = {}
    for key in [str(y) for y in YEARS] + ["all"]:
        everything = groups["ALL"].get(key)
        dropped = groups[worst].get(key, {"trades": 0, "net_sum": D(0)})
        kept_n = (everything or {"trades": 0})["trades"] - dropped["trades"]
        if not everything or not everything["trades"] or kept_n <= 0:
            years[key] = None
            continue
        kept = (everything["net_sum"] - dropped["net_sum"]) / kept_n
        years[key] = kept - everything["net_sum"] / everything["trades"]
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
        return {"graduates": False, "reason": "NO_FEATURE_QUALIFIES", "scored": scored}
    best = sorted(qualifying, key=lambda pair: (-pair[0], pair[1]))[0][1]
    chosen = screens[best]
    filters = {}
    for name, result in sorted(screens.items()):
        if (
            name == best
            or result["exit"] != chosen["exit"]
            or result["family"] == chosen["family"]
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
    # At most one filter per feature family (claude-review:712): the best of
    # each family, then the top two of those.
    best_per_family: list[tuple[Decimal, str]] = []
    seen: set[str] = set()
    for improvement, name in eligible:
        family = screens[name]["family"]
        if family not in seen:
            seen.add(family)
            best_per_family.append((improvement, name))
    return {
        "graduates": True,
        "score": best,
        "filters": [name for _improvement, name in best_per_family[:2]],
        "scored": scored,
        "filter_candidates": filters,
    }


# --------------------------------------------------------------------------
# Identity check (owner-answer:711-ambiguities 10): part of the sealed stage's
# preflight, before any claim and before any 2024+ feature or score. It
# compares the per-coin replay with IF1's own per-symbol I1-1h figures, which
# IF1 has already reported (claude-note:711-if1-identity-figures).

IF1_REPORT_SHA256 = "473227ba707e8907e7c7e943c930e9006f2cabd67ff8d4b2e109fd161304e004"  # pragma: allowlist secret
IF1_TEST = f"{BASE_RULE}-{BASE_INTERVAL}"


def identity_check(
    root: Path,
    checks: dict[str, dict[str, if1.FileCheck]],
    margins: MarginSchedule,
    report_path: Path,
    *,
    expected_sha256: str = IF1_REPORT_SHA256,
    coins: tuple[str, ...] = COINS,
    p: if1.IntradayProtocol = if1.PROTOCOL,
) -> list[dict[str, Any]]:
    """Trade count and expectancy per coin, stage and cost level must equal
    IF1's report exactly (IF1 skipped no I1-1h entry for margin). Returns the
    comparison rows; raises with counts and totals only on any mismatch."""
    raw = report_path.read_bytes()
    if sha256(raw).hexdigest() != expected_sha256:
        raise StudyError(
            "identity check refused: the IF1 report is not the recorded one"
            f" (sha256 {expected_sha256})"
        )
    report = json.loads(raw)
    windows = {
        "development": if1.SetWindow(
            "development",
            if1._ms(p.development_start),
            if1._ms(p.development_end_exclusive),
        ),
        "holdout": if1.SetWindow(
            "holdout", if1._ms(p.holdout_start), if1._ms(p.holdout_end_exclusive)
        ),
    }
    rows: list[dict[str, Any]] = []
    for stage, window in windows.items():
        test = report[stage]["tests"][IF1_TEST]
        for coin in coins:
            replayed = base_trades(
                root, coin, checks[coin], window, margins, coins=coins
            )
            for level, trades in replayed.items():
                summary = test[f"costs_{level}"]
                if summary.get("skipped_no_margin") != 0:
                    raise StudyError(
                        f"identity check refused: IF1 skipped entries for margin"
                        f" ({stage} {level}), so a per-coin replay cannot match it"
                    )
                theirs = summary["by_symbol"][coin]
                with localcontext() as context:
                    context.prec = PRECISION
                    mine = (
                        sum((t.net for t in trades), D(0)) / D(len(trades))
                        if trades
                        else None
                    )
                rows.append(
                    {
                        "stage": stage,
                        "coin": coin,
                        "cost": level,
                        "trades": len(trades),
                        "if1_trades": theirs["trades"],
                        "expectancy": None if mine is None else str(mine),
                        "if1_expectancy": theirs["expectancy"],
                        "match": len(trades) == theirs["trades"]
                        and mine is not None
                        and theirs["expectancy"] is not None
                        and mine == D(theirs["expectancy"]),
                    }
                )
    bad = [r for r in rows if not r["match"]]
    if bad:
        raise StudyError(
            "identity check failed (no claim, no sealed run): "
            + "; ".join(
                f"{r['stage']} {r['coin']} {r['cost']}: {r['trades']} trades,"
                f" expectancy {r['expectancy']} vs IF1 {r['if1_trades']},"
                f" {r['if1_expectancy']}"
                for r in bad
            )
        )
    return rows


# --------------------------------------------------------------------------
# The sandbox and graduate stages (operator commands in the README).

LABEL = "RESEARCH_SIMULATION_ONLY - sandbox screen, no verdict, never actionable"
GRADUATION_NAME = "graduation-record.json"
BASE_TRADES_NAME = "base-trades-2021-2023.json"


def _repo(repo: Path) -> Path:
    here = Path(__file__).resolve()
    root = repo.resolve()
    if root not in here.parents:
        raise ProvenanceError(
            "The study module is not running from the given repository checkout;"
            " run it from an editable install of that checkout."
        )
    return root


def _dump(value: Any) -> str:
    return json.dumps(_jsonable(value), sort_keys=True, indent=2) + "\n"


def sandbox_window() -> if1.SetWindow:
    return if1.SetWindow("sandbox", _ms(SANDBOX_START), _ms(SANDBOX_END_EXCLUSIVE))


def run_sandbox(
    data: Path,
    out: Path,
    margin_path: Path,
    ideas_path: Path,
    *,
    repo: Path,
    git: Git | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Screen the named ideas on 2021-2023 only; append each to the log."""
    commit = code_commit(git or run_git(_repo(repo)))
    ideas = load_ideas(ideas_path)
    out.mkdir(parents=True, exist_ok=True)
    if (out / GRADUATION_NAME).exists():
        raise StudyError("The graduation record exists: the sandbox is closed.")
    check_cap(read_log(out), ideas, commit)  # before anything is read or computed
    margins = load_margins(margin_path)
    inputs = make_sandbox_inputs(data, out)
    root = out / SANDBOX_INPUTS
    # One provenance fingerprint for this run: every input (source and cut
    # copy sha256) and the margin file; graduate requires it to be shared.
    inputs["margin_file_sha256"] = sha256(margin_path.read_bytes()).hexdigest()
    inputs_sha256 = sha256(
        json.dumps(inputs, sort_keys=True).encode("utf-8")
    ).hexdigest()
    checks = sandbox_checks(root, margins)
    window = sandbox_window()
    with localcontext() as context:
        context.prec = PRECISION
        base = {c: base_trades(root, c, checks[c], window, margins) for c in COINS}
        values: dict[tuple[str, int], dict[str, Any]] = {}
        for coin in COINS:
            wanted = {t.signal_close_ms: t.side for t in base[coin]["1x"]}
            for at, row in features_at(
                root, coin, checks[coin], window.end_ms, wanted
            ).items():
                values[(coin, at)] = row
        # Volatility-regime tercile cuts on every 2021-2023 base trade (1x),
        # for the sealed report's descriptive results by regime (711-sealed 5).
        regime = [
            row["vol_regime"]
            for row in values.values()
            if row["vol_regime"] is not None
        ]
        regime_cuts = (
            [str(c) for c in tercile_cuts(regime)] if len(regime) >= 3 else None
        )
        lists: dict[str, dict[str, list[BaseTrade]]] = {
            "base": {c: base[c]["1x"] for c in COINS}
        }
        for name in sorted({idea.exit for idea in ideas} - {"base"}):
            lists[name] = {
                c: exit_trades(root, c, checks[c], window, margins, base[c]["1x"], name)
                for c in COINS
            }
        digests = {
            "base_trades": {
                f"{c}:{level}": trades_sha256(base[c][level])
                for c in COINS
                for level in LEVELS
            },
            "exit_lists_1x": {
                f"{name}:{c}": trades_sha256(found[c])
                for name, found in lists.items()
                for c in COINS
            },
        }
        texts: list[tuple[Idea, int, str]] = []
        for idea in ideas:
            trades = [t for c in COINS for t in lists[idea.exit][c]]
            result = _jsonable_screen(screen(idea.feature, trades, values))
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
                "trade_lists_sha256": {
                    c: digests["exit_lists_1x"][f"{idea.exit}:{c}"] for c in COINS
                },
                "inputs": inputs,
                **result,
            }
            texts.append((idea, len(trades), _dump(body)))
        rescreens = check_rescreens(
            out, read_log(out), [(idea, text) for idea, _n, text in texts], commit
        )
        (out / BASE_TRADES_NAME).write_text(
            _dump(
                {
                    "label": LABEL,
                    "study": STUDY_ID,
                    "code_commit": commit,
                    "inputs_sha256": inputs_sha256,
                    "regime_cuts": {"vol_regime": regime_cuts},
                    "window": {
                        "start": SANDBOX_START,
                        "end_exclusive": SANDBOX_END_EXCLUSIVE,
                    },
                    "if1_protocol_sha256": IF1_PROTOCOL_SHA256,
                    "digests": digests["base_trades"],
                    "trades": {
                        f"{c}:{level}": [t.record() for t in base[c][level]]
                        for c in COINS
                        for level in LEVELS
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
            path, text_sha = write_screen(folder, idea.name, text)
            entry: dict[str, Any] = {
                "name": idea.name,
                "key": idea.key,
                "feature": idea.feature,
                "family": FEATURES[idea.feature],
                "exit": idea.exit,
                "description": idea.description,
                "screened_at": stamp,
                "code_commit": commit,
                "screen_file": f"screens/{path.name}",
                "screen_sha256": text_sha,
                "inputs_sha256": inputs_sha256,
            }
            if idea.name in rescreens:
                # Not a new idea: the same screen at a new commit (both logged).
                entry["rescreen_of"] = rescreens[idea.name]
            append_log(out, entry)
            done.append({"name": idea.name, "key": idea.key, "trades": count})
    log = read_log(out)
    return {
        "screened": done,
        "distinct_ideas": len({row["key"] for row in log}),
        "cap": MAX_IDEAS,
        "digests": digests,
    }


def write_screen(folder: Path, name: str, text: str) -> tuple[Path, str]:
    """Immutable per screening: the file name carries the content's sha256, so a
    re-screen never overwrites an earlier logged screen (Codex #712)."""
    digest_ = sha256(text.encode("utf-8")).hexdigest()
    path = folder / f"{name}-{digest_[:16]}.json"
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except FileExistsError:
        if path.read_text("utf-8") != text:
            raise StudyError(f"{path} exists with other content") from None
    return path, digest_


def _latest_screens(
    out: Path,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    log = read_log(out)
    if not log:
        raise StudyError("No idea has been screened; nothing can graduate.")
    latest = {row["key"]: row for row in log}
    screens = {}
    for row in latest.values():
        path = out / row["screen_file"]
        text = path.read_text("utf-8")
        if sha256(text.encode("utf-8")).hexdigest() != row["screen_sha256"]:
            raise StudyError(f"{row['screen_file']}: changed after it was logged")
        screens[row["name"]] = json.loads(text)
    return screens, log


def _rule(result: dict[str, Any], tiers: list[str]) -> dict[str, Any]:
    feature = result["feature"]
    return {
        "feature": feature,
        "family": result["family"],
        "exit": result["exit"],
        "tiers": tiers,
        "cuts": result["cuts"],
        "definition": (
            "T1: value < cut1; T2: cut1 <= value < cut2; T3: value >= cut2"
            if feature in CONTINUOUS
            else "with: daily EMA20 vs EMA50 agrees with the trade; against: it does not"
            if feature == "htf_trend"
            else "UTC session of the signal bar's open hour"
        ),
    }


def run_graduate(
    out: Path,
    *,
    repo: Path,
    git: Git | None = None,
    now: datetime | None = None,
) -> tuple[dict[str, Any], str]:
    """Apply the selection rule once; write the graduation record (or that
    nothing graduates). Its sha256 goes on #516 before any 2024+ row is read."""
    commit = code_commit(git or run_git(_repo(repo)))
    screens, log = _latest_screens(out)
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
    with localcontext() as context:
        context.prec = PRECISION
        choice = select(screens)
    record: dict[str, Any] = {
        "label": "RESEARCH - graduation record, never actionable",
        "study": STUDY_ID,
        "preregistration": PREREGISTRATION,
        "if1_protocol_sha256": IF1_PROTOCOL_SHA256,
        "code_commit": commit,
        "written_at": (now or datetime.now(UTC)).astimezone(UTC).isoformat(),
        "sandbox": {"start": SANDBOX_START, "end_exclusive": SANDBOX_END_EXCLUSIVE},
        "ideas_screened": len({row["key"] for row in log}),
        "screened_ideas_log_sha256": sha256((out / LOG_NAME).read_bytes()).hexdigest(),
        "base_trades_sha256": sha256((out / BASE_TRADES_NAME).read_bytes()).hexdigest(),
        "inputs_sha256": base_file["inputs_sha256"],
        "regime_cuts": base_file.get("regime_cuts"),
        "ideas": [
            {k: row[k] for k in ("name", "key", "description", "screen_sha256")}
            for row in {r["key"]: r for r in log}.values()
        ],
        "selection": choice,
        "graduates": choice["graduates"],
    }
    if choice["graduates"]:
        score = screens[choice["score"]]
        scored = choice["scored"][choice["score"]]
        record["score"] = {
            "idea": choice["score"],
            **_rule(score, scored["order_strong_to_weak"]),
            "strong": scored["strong"],
            "weak": scored["weak"],
        }
        record["filters"] = [
            {
                "idea": name,
                **_rule(screens[name], tier_names(screens[name])),
                "drop": choice["filter_candidates"][name]["worst"],
            }
            for name in choice["filters"]
        ]
        record["tested_strategy"] = (
            "Trade only base trades (at the score's exit) whose score is in the strong"
            " tier and that are in no filter's dropped tier; 1x isolated; sealed"
            " 2024-01-01 -> 2026-12-04, run once (part 2)."
        )
    text = _dump(record)
    path = out / GRADUATION_NAME
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except FileExistsError:
        raise StudyError("The graduation record is written once; it exists.") from None
    return record, sha256(text.encode("utf-8")).hexdigest()
