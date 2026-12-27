"""``vt-ema-paper-record-v1``: VT-EMA followed on paper, as a record (#516).

Text: ``claude-question:vt-ema-paper-record-v1`` (issuecomment-8112794138),
approved in ``owner-answer:vt-ema-paper-record-v1`` (issuecomment-8113412955).

- The rule is F-VT's VT-EMA version 1 exactly as tested: ``vt_trend.run_set``
  replays it, with the same sizing (50% of the book x min(1, 0.10 / yearly
  volatility) per coin), costs (5 bps fee and 3 bps slippage a side),
  funding as settled and liquidation check. Its rule digest and protocol
  digest are pinned below; a different digest refuses to compute.
- BTCUSDT and ETHUSDT perpetuals, from 2026-12-28 00:00 UTC (fixed in the
  approval). Nothing before the start is filled in; the indicators warm up on
  daily closes from 2019-12-01, as in the study.
- Days whose close came before the tracker first ran are marked "computed
  later from closed candles". A missing or late candle is "data missing":
  the record ends at the last 00:00 UTC every input covers, never guessed.
- Stops (final): a 25% fall from the highest daily value, any liquidation,
  and a stop recorded in ``RECORDED_STOPS`` (the owner's word, or a data
  fault that cannot be repaired). A data fault inside the record stops the
  figures at the day before it until the operator repairs the files.
- Reviews: 12 months after the start and at least 10 direction changes,
  then every 12 months (start anniversaries); the record reports a word,
  never a verdict. VT-EMA stays ``UNDERPOWERED``.

"Paper record — not proven" is in every answer. SIMULATED: no order path, no
exchange keys, no size advice, no verdict, qualification or execution
authority.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any, Protocol

from trading_platform_api.research import vt_trend as vt
from trading_platform_api.research.carry_inputs import MarginSchedule
from trading_platform_api.research.forward import add_months
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.report import StudyError
from trading_platform_api.research.xs_trend import Bar

D = Decimal
DAY_MS = 24 * HOUR_MS
ISSUE = vt.ISSUE
RECORD_ID = "vt-ema-paper-record-v1"
LABEL = "Paper record — not proven"
TEXT = f"{ISSUE}#issuecomment-8112794138"
APPROVAL = f"{ISSUE}#issuecomment-8113412955"
RULE = vt.rule("VT-EMA")
# Trial-ledger row 28 (futures-vt-trend-v1, VT-EMA v1) and the study protocol.
APPROVED_RULE_SHA256 = "eee18b5a695900c5c9ded717d4e27bca98547711741a3e94784bbceeff23620b"  # pragma: allowlist secret
APPROVED_PROTOCOL_SHA256 = "c1beb182065de37b174b2eee6da17aab7ab083775c336eaafe7df406e9a2872d"  # pragma: allowlist secret
VERDICT = "UNDERPOWERED"
SYMBOLS = vt.PROTOCOL.symbols
START = datetime(2026, 12, 28, tzinfo=UTC)
START_MS = int(START.timestamp() * 1000)
# The study's daily file started here; the EMA (SMA seed) depends on it.
HISTORY_START = datetime.fromisoformat(vt.PROTOCOL.daily_start).replace(tzinfo=UTC)
MAX_FALL = D("0.25")
REVIEW_MONTHS = 12
REVIEW_DIRECTION_CHANGES = 10
FOLDER = "vt-ema-paper-record"
MARGIN_FILE = "vt-margin-tiers.json"
FIRST_RUN_FILE = "first-run.json"
# owner-answer:vt-record-margin-dates (#516): the record's own margin file
# carries the same BTCUSDT and ETHUSDT tier-1 values as F-VT's file
# (if1-margin-tiers.json, whose tiers end 2026-12-05), effective over these
# dates (end exclusive). The source file, F-VT and the rule are unchanged.
MARGIN_ANSWER = f"{ISSUE}#issuecomment-8114694998"
MARGIN_FROM = "2026-12-28T00:00:00Z"
MARGIN_UNTIL = "2028-01-01T00:00:00Z"
RECORDED = "recorded by the daily run"
COMPUTED_LATER = "computed later from closed candles"
DATA_MISSING = "data missing"
AFTER_STOP = "after the stop"
# A stop by the owner's word, or for a data fault that cannot be repaired, is
# added here by a reviewed PR: (00:00 UTC ISO date, reason, #516 link). Final.
RECORDED_STOPS: tuple[tuple[str, str, str], ...] = ()
USDT = D("0.01")
SHARE = D("0.000001")
PRICE = D("0.00000001")
LIMITATIONS = (
    "Paper record, not a test: it uses no forward place, no counted trial and "
    "no unseen data, and it never changes VT-EMA's verdict (UNDERPOWERED).",
    "Fills are modelled at the 1h open at 00:00 UTC with 3 bps slippage and a "
    "5 bps fee a side, as in the study; they are not observed exchange fills.",
    "Open result: the open position at the last close, after its entry "
    "slippage, the funding while held and the fee and slippage it would pay "
    "to close. Entry and Monday-resize fees are in the total.",
    "Total result: the book closed at the last close, after every cost and "
    "funding since the start. The benchmark is the study's: both coins held "
    "long at the same volatility, with the same costs and funding.",
    "Figures are computed in Decimal and rounded for display only.",
)


class Rows(Protocol):
    """A validated Futures research dataset (``futures_api.Dataset``)."""

    @property
    def rows(self) -> tuple[tuple[str, ...], ...]: ...
    @property
    def interval(self) -> str: ...
    @property
    def fetched_at(self) -> str: ...


@dataclass(frozen=True)
class CoinData:
    """One coin's validated inputs (daily closes from ``HISTORY_START``)."""

    daily_closes: Mapping[int, Decimal]  # daily open time -> close
    klines: Sequence[Bar]  # 1h perpetual bars from the start
    marks: Sequence[Bar]  # 1h mark bars from the start
    funding: Mapping[int, Decimal]  # settlement time -> settled rate
    funding_hours: int = 8
    fetched_at: str | None = None


def _bars(dataset: Rows) -> tuple[Bar, ...]:
    if dataset.interval != "1h":
        raise StudyError("The record needs 1h klines and marks.")
    return tuple(
        Bar(int(r[0]), D(r[1]), D(r[2]), D(r[3]), D(r[4])) for r in dataset.rows
    )


def coin_from(daily: Rows, klines: Rows, marks: Rows, funding: Rows) -> CoinData:
    if daily.interval != "1d":
        raise StudyError("The record needs 1d klines for its signals.")
    return CoinData(
        {int(r[0]): D(r[4]) for r in daily.rows},
        _bars(klines),
        _bars(marks),
        {int(r[0]): D(r[1]) for r in funding.rows},
        int(funding.interval.removesuffix("h")),
        min(item.fetched_at for item in (daily, klines, marks, funding)),
    )


def record_margin_document(source_path: Path) -> str:
    """The record's margin file built from F-VT's margin file.

    Each record symbol's tier-1 row (notional floor 0; the one in force last,
    if the source has several) is copied with its values unchanged and the
    dates of ``owner-answer:vt-record-margin-dates``. A missing file, symbol
    or tier-1 row raises: nothing is guessed. The caller re-reads the written
    file with ``load_margin_schedule`` (``load_inputs``).
    """
    from trading_platform_api.research.carry_inputs import load_margin_schedule
    from trading_platform_api.research.vt_study import MARGIN_FILE_SYMBOLS

    if not source_path.is_file():
        raise StudyError(
            f"The margin source file {source_path} is missing; the record's "
            "margin file is not written (nothing is guessed)."
        )
    raw = source_path.read_bytes()
    source = load_margin_schedule(source_path, MARGIN_FILE_SYMBOLS)
    body = json.loads(raw)
    rows, source_tiers = [], {}
    for symbol in SYMBOLS:
        tier_1 = [t for t in source.tiers if t.symbol == symbol and t.floor == 0]
        if not tier_1:
            raise StudyError(
                f"{source_path.name} has no tier-1 row for {symbol}; the "
                "record's margin file is not written (nothing is guessed)."
            )
        last = max(tier_1, key=lambda t: t.end)
        source_tiers[symbol] = {
            "effective_from": last.start.isoformat().replace("+00:00", "Z"),
            "effective_until": last.end.isoformat().replace("+00:00", "Z"),
        }
        rows.append(
            {
                "symbol": symbol,
                "effective_from": MARGIN_FROM,
                "effective_until": MARGIN_UNTIL,
                "notional_floor": str(last.floor),
                "notional_cap": str(last.cap),
                "maintenance_rate": str(last.rate),
                "maintenance_amount": str(last.amount),
            }
        )
    document = {
        "source": source.source,
        "retrieved_at": body["retrieved_at"],
        "provenance": {
            "rule": "the same BTCUSDT and ETHUSDT tier-1 values as the source "
            f"file, effective {MARGIN_FROM} to {MARGIN_UNTIL} (end exclusive); "
            "the source file is unchanged",
            "recorded_in": f"owner-answer:vt-record-margin-dates ({MARGIN_ANSWER})",
            "source_file": source_path.name,
            "source_file_sha256": sha256(raw).hexdigest(),
            "source_tier_1_dates": source_tiers,
            "source_provenance": body.get("provenance"),
        },
        "tiers": rows,
    }
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def read_first_run(folder: Path) -> datetime | None:
    """When the daily run first stored the record's files (None before)."""
    path = folder / FIRST_RUN_FILE
    if not path.is_file():
        return None
    moment = datetime.fromisoformat(json.loads(path.read_text("utf-8"))["first_run_at"])
    if moment.tzinfo is None:
        raise ValueError("first-run.json needs a UTC time")
    return moment.astimezone(UTC)


def load_inputs(folder: Path) -> tuple[dict[str, CoinData], MarginSchedule]:
    """The record's validated inputs (raises on anything missing or invalid)."""
    from trading_platform_api.futures_api import load_dataset
    from trading_platform_api.research.carry_inputs import load_margin_schedule

    coins = {
        symbol: coin_from(
            load_dataset(folder, symbol, "klines", "1d"),
            load_dataset(folder, symbol, "klines", "1h"),
            load_dataset(folder, symbol, "mark", "1h"),
            load_dataset(folder, symbol, "funding"),
        )
        for symbol in SYMBOLS
    }
    if not (folder / MARGIN_FILE).is_file():
        raise StudyError(
            f"{MARGIN_FILE} is missing: the daily check builds it from F-VT's "
            "margin file (nothing is guessed)."
        )
    return coins, load_margin_schedule(folder / MARGIN_FILE, SYMBOLS)


def iso(value: int) -> str:
    return vt.iso(value)


def _floor_day(value: int) -> int:
    return value - value % DAY_MS


def available_end(coin: CoinData) -> int:
    """The last 00:00 UTC every input of this coin covers (else the start)."""
    if not (coin.daily_closes and coin.klines and coin.marks and coin.funding):
        return START_MS
    return min(
        max(coin.daily_closes) + DAY_MS,
        _floor_day(coin.klines[-1].open_ms + HOUR_MS),
        _floor_day(coin.marks[-1].open_ms + HOUR_MS),
        _floor_day(max(coin.funding) + coin.funding_hours * HOUR_MS),
    )


def _feeds(coins: Mapping[str, CoinData], end: int) -> dict[str, vt.Feed]:
    return {
        symbol: vt.Feed(
            {t: c for t, c in coin.daily_closes.items() if t + DAY_MS <= end},
            iter([b for b in coin.klines if START_MS <= b.open_ms < end]),
            iter([b for b in coin.marks if START_MS <= b.open_ms < end]),
            {t: r for t, r in coin.funding.items() if START_MS <= t < end},
        )
        for symbol, coin in sorted(coins.items())
    }


def replay(
    coins: Mapping[str, CoinData],
    margins: MarginSchedule,
    end: int,
    *,
    benchmark: bool = False,
) -> vt.VtResult:
    """The study's own book from the start to ``end`` (closed at ``end``)."""
    return vt.run_set(
        _feeds(coins, end),
        margins,
        START_MS,
        end,
        rule=None if benchmark else RULE,
    )


def _fault(
    coins: Mapping[str, CoinData], margins: MarginSchedule, end: int
) -> str | None:
    try:
        result = replay(coins, margins, end)
    except StudyError as exc:
        return str(exc)
    if result.unchecked_bars:
        return f"{result.unchecked_bars} held hour(s) without a mark candle"
    return None


def _first_end(days: Sequence[int], failing: Any) -> int:
    """The first end in ``days`` (ascending) where ``failing`` holds; it holds
    at the last one and stays true once true."""
    low, high = 0, len(days) - 1
    while low < high:
        middle = (low + high) // 2
        if failing(days[middle]):
            high = middle
        else:
            low = middle + 1
    return days[low]


def marked_daily(result: vt.VtResult) -> list[tuple[int, Decimal]]:
    """Daily 00:00 equity at marks; the end too (before the end close)."""
    end, cash = result.daily_equity[-1]
    last = cash if result.equity_before_close is None else result.equity_before_close
    return [*result.daily_equity[:-1], (end, last)]


def largest_fall(daily: Sequence[tuple[int, Decimal]]) -> Decimal:
    peak, worst = D(0), D(0)
    for _, equity in daily:
        peak = max(peak, equity)
        if peak > 0:
            worst = max(worst, (peak - equity) / peak)
    return worst


def fall_stop(daily: Sequence[tuple[int, Decimal]]) -> int | None:
    """The first daily 00:00 at which the fall from the highest value is 25%."""
    peak = D(0)
    for at, equity in daily:
        peak = max(peak, equity)
        if peak > 0 and (peak - equity) / peak >= MAX_FALL:
            return at
    return None


def _check_rule() -> None:
    if RULE.content_sha256 != APPROVED_RULE_SHA256:
        raise StudyError("VT-EMA's rule digest is not the tested one (refused).")
    if vt.PROTOCOL.content_sha256 != APPROVED_PROTOCOL_SHA256:
        raise StudyError("F-VT's protocol digest is not the tested one (refused).")


def _r(value: Decimal | None, step: Decimal) -> str | None:
    return None if value is None else str(value.quantize(step))


def _side(direction: int) -> str:
    return "long" if direction > 0 else "short" if direction < 0 else "flat"


def direction_now(
    coin: CoinData, signal_at: int, in_figures: str | None
) -> dict[str, Any] | None:
    """The rule's direction in force since the last 00:00 UTC (``signal_at``),
    from the study's own ``signals`` on closed daily candles; never guessed.

    The direction and target follow ``run_set``: a value exactly at the
    threshold keeps the current direction; the target share is set at the
    start, at every Monday reset and on a direction change, and kept between.
    """
    if signal_at < START_MS:
        return None
    base: dict[str, Any] = {
        "signal_at": iso(signal_at),
        "basis": "the study's signals() on closed daily candles (VT-EMA)",
        "status": "AVAILABLE",
        "direction": None,
        "applies_from": None,
        "differs_from_figures": None,
        "target_share_of_book": None,
    }
    if signal_at - DAY_MS not in coin.daily_closes:
        return base | {
            "status": DATA_MISSING,
            "reason": f"No daily close for {iso(signal_at - DAY_MS)[:10]} yet.",
        }
    p = vt.PROTOCOL
    try:
        sigs = vt.signals(
            {t: c for t, c in coin.daily_closes.items() if t + DAY_MS <= signal_at}
        )
        direction, target, since = 0, D(0), START_MS
        for at in range(START_MS, signal_at + DAY_MS, DAY_MS):
            signal = sigs.get(at)
            value = None if signal is None else signal.direction(RULE)
            if signal is None or value is None:
                raise StudyError(f"no rule input at {iso(at)}")
            wanted = value if value != 0 else direction
            changed = at != START_MS and wanted != direction
            if at == START_MS or changed:
                since = at
            reset = at == START_MS or vt._is_monday(at)
            if reset or changed:
                target = D(0) if wanted == 0 else D(wanted) * signal.fraction(p)
            direction = wanted
    except StudyError as exc:
        return base | {"status": DATA_MISSING, "reason": str(exc)}
    side = _side(direction)
    return base | {
        "direction": side,
        "applies_from": iso(since),
        "differs_from_figures": None if in_figures is None else side != in_figures,
        "target_share_of_book": _r(abs(target), SHARE),
    }


def _coin_view(
    symbol: str,
    coin: CoinData,
    result: vt.VtResult,
    stopped: bool,
    end: int,
    signal_at: int,
) -> dict[str, Any]:
    p = vt.PROTOCOL
    pos = result.open_positions.get(symbol) if not stopped else None
    since_start = result.ledger.pnl.get(symbol, D(0))
    present: dict[str, Any] = {
        "close_at": iso(end),
        "note": "at the last daily close covered, before the rule's signal at "
        "that close is applied (see direction_now)",
        "position": "flat",
        "size_coin_units": None,
        "size_notional_usdt": None,
        "share_of_book": None,
        "entry_date": None,
        "entry_price": None,
        "average_entry_price": None,
        "last_close": None,
        "open_result_usdt": None,
        "open_result_pct": None,
        "funding_while_open_usdt": None,
    }
    if pos is not None:
        side = 1 if pos.qty > 0 else -1
        close = result.last_closes[symbol]
        exit_fill = close * (1 - side * p.slippage_majors)
        notional = abs(pos.qty) * close
        open_result = (
            pos.qty * (exit_fill - pos.entry)
            - abs(pos.qty) * exit_fill * p.taker_fee
            + pos.funding
        )
        entry_bar = next((b for b in coin.klines if b.open_ms == pos.opened_ms), None)
        equity = result.equity_before_close or D(0)  # None only without positions
        present.update(
            position="long" if side > 0 else "short",
            size_coin_units=_r(abs(pos.qty), PRICE),
            size_notional_usdt=_r(notional, USDT),
            share_of_book=_r(notional / equity, SHARE) if equity > 0 else None,
            entry_date=iso(pos.opened_ms),
            entry_price=None
            if entry_bar is None
            else _r(entry_bar.open * (1 + side * p.slippage_majors), PRICE),
            average_entry_price=_r(pos.entry, PRICE),
            last_close=str(close),
            open_result_usdt=_r(open_result, USDT),
            open_result_pct=_r(open_result / (abs(pos.qty) * pos.entry) * 100, USDT),
            funding_while_open_usdt=_r(pos.funding, USDT),
        )
    now = direction_now(coin, signal_at, present["position"])
    if now is not None and stopped:
        now = now | {"differs_from_figures": None, "followed": False}
    return {
        "symbol": symbol,
        "at_last_daily_close": present,
        "result_since_start_usdt": _r(since_start, USDT),
        "direction_now": now,
    }


def _review(as_of: datetime, changes: int, word: str, stopped: bool) -> dict:
    first = add_months(START, REVIEW_MONTHS)
    passed = [
        add_months(START, REVIEW_MONTHS * k)
        for k in range(1, 100)
        if add_months(START, REVIEW_MONTHS * k) <= as_of
    ]
    upcoming = next(
        add_months(START, REVIEW_MONTHS * k)
        for k in range(1, 100)
        if add_months(START, REVIEW_MONTHS * k) > as_of
    )
    enough = changes >= REVIEW_DIRECTION_CHANGES
    if stopped:
        next_date, waiting = None, None
    elif passed and not enough:
        next_date, waiting = None, "the 10th direction change"
    else:
        next_date, waiting = upcoming.date().isoformat(), None
    return {
        "rule": "12 months after the start and at least 10 direction changes, "
        "whichever is later; then every 12 months (start anniversaries)",
        "first_review_not_before": first.date().isoformat(),
        "next_review_date": next_date,
        "next_review_waits_for": waiting,
        "direction_changes_so_far": changes,
        "direction_changes_needed": REVIEW_DIRECTION_CHANGES,
        "review_due": bool(passed) and enough and not stopped,
        "word_now": word,
        "words": ["CONSISTENT", "NOT_CONSISTENT", "STOPPED"],
        "verdict_unchanged": VERDICT,
    }


def paper_record(
    coins: Mapping[str, CoinData] | None,
    margins: MarginSchedule | None,
    *,
    as_of: datetime,
    first_run: datetime | None,
    problem: str | None = None,
) -> dict[str, Any]:
    """The record as of ``as_of``; ``problem`` names inputs that could not be
    read (the record then shows data missing). Raises only on a changed rule."""
    _check_rule()
    as_of_ms = int(as_of.timestamp() * 1000)
    expected_end = _floor_day(as_of_ms)
    body: dict[str, Any] = {
        "label": LABEL,
        "record_id": RECORD_ID,
        "text": TEXT,
        "approval": APPROVAL,
        "simulated": True,
        "strategy": {
            "candidate_id": RULE.candidate_id,
            "strategy_id": RULE.strategy_id,
            "version": RULE.version,
            "rule": RULE.describe(),
            "rule_sha256": APPROVED_RULE_SHA256,
            "protocol": "futures-vt-trend-v1",
            "protocol_sha256": APPROVED_PROTOCOL_SHA256,
            "verdict": VERDICT,
            "verdict_note": "This record never changes the verdict.",
        },
        "symbols": list(SYMBOLS),
        "start": iso(START_MS),
        "as_of": as_of.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "paper_capital_usdt": str(vt.PROTOCOL.capital_usdt),
        "authority": {
            "order_path": False,
            "size_advice": False,
            "qualification_authorized": False,
            "approval_authorized": False,
            "execution_authorized": False,
        },
        "limitations": list(LIMITATIONS),
    }
    recorded = [
        (int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000), r, e)
        for day, r, e in RECORDED_STOPS
    ]
    if expected_end <= START_MS:
        return body | _empty(
            "WAITING_FOR_FIRST_DAY",
            f"The first day closes at {iso(START_MS + DAY_MS)}.",
            as_of,
            changes=0,
            coins=None if problem is not None else coins,
            signal_at=expected_end,
        )
    if coins is None or margins is None or problem is not None:
        reason = problem or "The record's files or margin tiers are missing."
        return (
            body
            | _empty("DATA_MISSING", reason, as_of, changes=0, signal_at=expected_end)
            | {
                "days": _days(expected_end, START_MS, None, None, first_run, None),
            }
        )
    data_end = min([expected_end, *(available_end(c) for c in coins.values())])
    end = data_end
    stop: tuple[int, str] | None = None
    for at, reason, evidence in sorted(recorded):
        if at <= end:
            end, stop = at, (at, f"{reason} ({evidence})")
            break
    fault: str | None = None
    if end > START_MS:
        fault = _fault(coins, margins, end)
        if fault is not None:
            days = list(range(START_MS + DAY_MS, end + DAY_MS, DAY_MS))
            bad = _first_end(days, lambda e: _fault(coins, margins, e) is not None)
            fault = f"{_fault(coins, margins, bad)} (first in the day to {iso(bad)})"
            end = bad - DAY_MS
            stop = None if stop is not None and stop[0] > end else stop
    if end <= START_MS:
        reason = fault or f"No input covers the first day ({iso(START_MS)})."
        status = "DATA_FAULT" if fault else "DATA_MISSING"
        return (
            body
            | _empty(status, reason, as_of, changes=0)
            | {
                "days": _days(expected_end, START_MS, None, None, first_run, None),
            }
        )
    result = replay(coins, margins, end)
    auto: list[tuple[int, str]] = []
    if result.liquidations:
        days = list(range(START_MS + DAY_MS, end + DAY_MS, DAY_MS))
        auto.append(
            (
                _first_end(days, lambda e: replay(coins, margins, e).liquidations > 0),
                "LIQUIDATION",
            )
        )
    fell = fall_stop(marked_daily(result))
    if fell is not None:
        auto.append((fell, "FALL_25_PERCENT"))
    if auto:
        first = min(auto, key=lambda item: item[0])  # a liquidation first
        if stop is None or first[0] < stop[0]:
            stop = first
    if stop is not None and stop[0] < end:
        end = stop[0]
        result = replay(coins, margins, end)
    stopped = stop is not None
    try:
        bench: vt.VtResult | None = replay(coins, margins, end, benchmark=True)
    except StudyError:
        bench = None
    daily = marked_daily(result)
    bench_daily = None if bench is None else marked_daily(bench)
    capital = vt.PROTOCOL.capital_usdt
    total = result.daily_equity[-1][1] / capital - 1
    if stopped:
        status, reason = "STOPPED", stop[1] if stop else ""
    elif fault:
        status, reason = (
            "DATA_FAULT",
            f"{fault}; the operator repairs the files, "
            "or the owner records a final stop",
        )
    elif end < expected_end:
        status, reason = (
            "DATA_MISSING",
            f"Inputs cover the record to {iso(end)} "
            f"only; the days after are not filled in.",
        )
    else:
        status, reason = "RECORDING", "Up to date."
    views = [
        _coin_view(s, coins[s], result, stopped, end, expected_end)
        for s in sorted(coins)
    ]
    turns = [
        f"{v['symbol']} {v['direction_now']['direction']}"
        for v in views
        if v["direction_now"] and v["direction_now"]["differs_from_figures"]
    ]
    if turns and status == "RECORDING":
        reason = (
            f"Figures at the daily close {iso(end)}; the rule's signal then turned "
            f"{', '.join(turns)} (filled at that 00:00 UTC 1h open): the figures "
            "show it after the next daily close."
        )
    word = (
        "STOPPED"
        if stopped
        else "CONSISTENT"
        if total > 0 and not fault
        else "NOT_CONSISTENT"
    )
    last_update = min(
        (c.fetched_at for c in coins.values() if c.fetched_at), default=None
    )
    ledger = result.ledger
    return body | {
        "status": status,
        "status_reason": reason,
        "last_update": last_update,
        "computed_through": iso(end),
        "coins": views,
        "book": {
            "equity_marked_usdt": _r(daily[-1][1], USDT),
            "total_return_after_costs_pct": _r(total * 100, USDT),
            "largest_fall_pct": _r(largest_fall(daily) * 100, USDT),
            "fees_usdt": _r(sum(ledger.fees.values(), D(0)), USDT),
            "funding_usdt": _r(sum(ledger.funding.values(), D(0)), USDT),
            "direction_changes": result.direction_periods,
            "liquidations": result.liquidations,
        },
        "benchmark": {
            "name": "both coins held long at the same volatility (the study's "
            "benchmark), same costs and funding",
            "total_return_after_costs_pct": None
            if bench is None
            else _r((bench.daily_equity[-1][1] / capital - 1) * 100, USDT),
            "largest_fall_pct": None
            if bench_daily is None
            else _r(largest_fall(bench_daily) * 100, USDT),
        },
        "review": _review(as_of, result.direction_periods, word, stopped),
        "stops": {
            "fall_limit_pct": str(MAX_FALL * 100),
            "stopped": None
            if stop is None
            else {"at": iso(stop[0]), "reason": stop[1], "final": True},
            "fault": fault,
            "recorded_stops": [
                {"at": d, "reason": r, "evidence": e} for d, r, e in RECORDED_STOPS
            ],
        },
        "days": _days(expected_end, end, daily, bench_daily, first_run, stop),
    }


def _empty(
    status: str,
    reason: str,
    as_of: datetime,
    *,
    changes: int,
    coins: Mapping[str, CoinData] | None = None,
    signal_at: int = 0,
) -> dict:
    return {
        "status": status,
        "status_reason": reason,
        "last_update": None
        if not coins
        else min((c.fetched_at for c in coins.values() if c.fetched_at), default=None),
        "computed_through": None,
        "coins": [
            {
                "symbol": s,
                "at_last_daily_close": None,
                "result_since_start_usdt": None,
                "direction_now": None
                if not coins or s not in coins
                else direction_now(coins[s], signal_at, None),
            }
            for s in SYMBOLS
        ],
        "book": None,
        "benchmark": None,
        "review": _review(as_of, changes, "NOT_CONSISTENT", False),
        "stops": {
            "fall_limit_pct": str(MAX_FALL * 100),
            "stopped": None,
            "fault": reason if status == "DATA_FAULT" else None,
            "recorded_stops": [],
        },
        "days": [],
    }


def _days(
    expected_end: int,
    end: int,
    daily: Sequence[tuple[int, Decimal]] | None,
    bench: Sequence[tuple[int, Decimal]] | None,
    first_run: datetime | None,
    stop: tuple[int, str] | None,
) -> list[dict[str, Any]]:
    """One row per UTC day from the start; the value is at that day's close."""
    values = dict(daily or ())
    bench_values = dict(bench or ())
    ran = None if first_run is None else _floor_day(int(first_run.timestamp() * 1000))
    rows = []
    for close in range(START_MS + DAY_MS, expected_end + DAY_MS, DAY_MS):
        if close <= end:
            source = COMPUTED_LATER if ran is None or close < ran else RECORDED
        elif stop is not None and close > stop[0]:
            source = AFTER_STOP
        else:
            source = DATA_MISSING
        equity = values.get(close) if close <= end else None
        rows.append(
            {
                "date": iso(close - DAY_MS)[:10],
                "close_at": iso(close),
                "equity_usdt": _r(equity, USDT),
                "benchmark_equity_usdt": _r(bench_values.get(close), USDT)
                if close <= end
                else None,
                "source": source,
            }
        )
    return rows


__all__ = [
    "LABEL",
    "RECORD_ID",
    "START",
    "CoinData",
    "available_end",
    "coin_from",
    "fall_stop",
    "load_inputs",
    "paper_record",
    "read_first_run",
    "replay",
]
