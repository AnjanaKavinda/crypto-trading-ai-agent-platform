"""R1 forward tracker: C2 ``ema-cross-1d`` v1 on the XAUUSDT perpetual (#633).

Pre-registered in ``claude-question:EX3`` on #516 (owner-approved). R1 is C2
unchanged; its PAXGUSDT forward record (E2v, ``forward.paxg_forward_record``)
is unchanged. This module adds the separate perpetual record:

- XAUUSDT USD-M perpetual, 1d candles, long-only, 1x isolated margin
  (margin = notional). Signal at the 1d close, fill at the next open.
- Costs: 5 bps taker fee and 5 bps slippage per side.
- Funding: each settled rate x notional while the position is open, at the
  interval Binance settles. As in the carry study, a settlement at a bar's
  open is applied before that open's entry or exit (paid at exit, not at
  entry), and its notional is units x that hour's mark open. A settlement
  Binance did not publish is no funding (XAUUSDT funding-gap rule, #629).
- Liquidation: every hour while open, the isolated balance at the hour's mark
  low is checked against Binance's maintenance tier for the notional. A
  liquidation is a total loss of the margin. Without a sourced margin
  schedule the check is UNVERIFIED and the record cannot reach FORWARD_PASS.
- Review after 6 months AND >= 10 closed trades (the E2v forward rules):
  FORWARD_PASS needs expectancy after costs > 0, return/drawdown >= the
  XAUUSDT buy-and-hold over the same dates, max drawdown <= 15% and no
  liquidation.

The report's descriptive XAUUSDT section (funding, basis vs PAXGUSDT, weekend
behaviour) is information only and never judged. SIMULATED research evidence:
no order path, no exchange keys, no qualification/approval/execution authority.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from statistics import median
from typing import Any, Protocol

from trading_platform_api.research.backtest import Trade
from trading_platform_api.research.candles import Candle, CandleSeries
from trading_platform_api.research.evaluation import curve_stats, trade_stats
from trading_platform_api.research.forward import SIMULATED, add_months
from trading_platform_api.research.strategy import EmaCross1d, StrategySignals
from trading_platform_api.research.tournament import _beats_buy_and_hold

XAU_SYMBOL = "XAUUSDT"
# owner-answer:xau-r1-tracker (#516): the first 1d candle after EX3 was
# approved (2026-12-05). Fixed; never moved.
XAU_START = datetime(2026, 12, 6, tzinfo=UTC)
# PAXGUSDT Spot buy-and-hold, information only: the E2v PAXG costs.
PAXG_INFO_FEE = Decimal("0.001")
PAXG_INFO_SLIPPAGE = Decimal("0.0005")
STRATEGY = EmaCross1d()
# Public SHA-256 of the approved C2 rule definition (same as E2v).
APPROVED_DIGEST = "f0f80642028d59e360ed34f26cb287275c7665016524e08b12f3817be44fbfb2"  # pragma: allowlist secret
FEE = Decimal("0.0005")
SLIPPAGE = Decimal("0.0005")
MAX_DRAWDOWN = Decimal("0.15")
REVIEW_MONTHS = 6
REVIEW_TRADES = 10
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
EVIDENCE = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516 (claude-question:EX3, R1 forward stage)"
)
LIMITATIONS = (
    "Paper tracking only: fills are modelled (next open, 5 bps slippage, 5 bps "
    "taker fee per side), not observed exchange fills.",
    "Funding uses each settlement Binance published, at units x that hour's mark "
    "open; a settlement Binance did not publish is counted as no funding and "
    "listed under exchange_events.",
    "The liquidation check uses hourly mark lows against the supplied "
    "maintenance tier; intrahour marks are not observed.",
    "The buy-and-hold benchmark holds the XAUUSDT perpetual long at 1x from the "
    "first forward open with the same costs and funding; it is never liquidated.",
    "XAUUSDT trades 24/7 on Binance while the main gold markets close at "
    "weekends; the descriptive section is information only and never judged.",
    "A result on one instrument never transfers to another; R1 on PAXGUSDT (E2v) "
    "is a separate record.",
)


class MarginLookup(Protocol):
    def maintenance(self, symbol: str, at: datetime, notional: Decimal) -> Decimal: ...


class Rows(Protocol):
    """A validated Futures research dataset (``futures_api.Dataset``)."""

    @property
    def rows(self) -> tuple[tuple[str, ...], ...]: ...
    @property
    def sha256(self) -> str: ...
    @property
    def events(self) -> tuple[str, ...]: ...
    @property
    def interval(self) -> str: ...
    @property
    def fetched_at(self) -> str: ...


@dataclass(frozen=True, slots=True)
class Mark:
    open: Decimal
    low: Decimal


@dataclass(frozen=True, slots=True)
class PerpRun:
    trades: tuple[Trade, ...]
    equity: tuple[Decimal, ...]
    holding: tuple[Decimal, ...]
    liquidated: bool
    liquidation_check: str  # VERIFIED | UNVERIFIED | NOT_NEEDED
    # Hours held without a published mark: the check could not run there.
    unchecked_hours: tuple[datetime, ...] = ()


def history_start(start: datetime = XAU_START) -> datetime:
    """Fixed first candle of every replay: the start minus C2's warm-up days."""
    return start - DAY * STRATEGY.signals(()).first_tradable_index


XAU_HISTORY_START = history_start()


def paxg_buy_and_hold(
    paxg_1d: CandleSeries, start: datetime, completed_through: datetime
) -> dict[str, Any] | None:
    """PAXGUSDT Spot held from the first forward open; information only."""
    candles = [c for c in paxg_1d.candles if start <= c.open_time < completed_through]
    if not candles or candles[0].open_time != start:
        return None
    units = (1 - PAXG_INFO_FEE) / (candles[0].open * (1 + PAXG_INFO_SLIPPAGE))
    curve = curve_stats(
        [
            c.close * units * (1 - PAXG_INFO_SLIPPAGE) * (1 - PAXG_INFO_FEE)
            for c in candles
        ]
    )
    return {
        "status": "INFORMATION_ONLY_NEVER_JUDGED",
        "costs": "PAXGUSDT Spot: 10 bps fee and 5 bps slippage per side (E2v)",
        "curve": curve,
    }


def _utc(ms: str) -> datetime:
    return datetime.fromtimestamp(int(ms) / 1000, UTC)


def candles_from(dataset: Rows) -> tuple[Candle, ...]:
    return tuple(
        Candle(
            _utc(row[0]),
            Decimal(row[1]),
            Decimal(row[2]),
            Decimal(row[3]),
            Decimal(row[4]),
            Decimal(row[5]),
        )
        for row in dataset.rows
    )


def marks_from(dataset: Rows) -> dict[datetime, Mark]:
    if dataset.interval != "1h":
        raise ValueError("XAUUSDT liquidation and funding need 1h mark candles.")
    return {_utc(r[0]): Mark(Decimal(r[1]), Decimal(r[3])) for r in dataset.rows}


def settlements_from(dataset: Rows) -> dict[datetime, Decimal]:
    return {_utc(r[0]): Decimal(r[1]) for r in dataset.rows}


def simulate(
    candles: tuple[Candle, ...],
    *,
    start: int,
    marks: Mapping[datetime, Mark],
    funding: Mapping[datetime, Decimal],
    margins: MarginLookup | None,
    signals: StrategySignals | None = None,
) -> PerpRun:
    """Replay C2 on the perpetual from candle ``start`` to the last closed day.

    ``signals`` is for tests only; the tracker always uses C2's own signals.
    """
    signals = signals or STRATEGY.signals(candles)
    if not signals.first_tradable_index <= start < len(candles):
        raise ValueError("XAUUSDT forward start is not warmed up or not reached.")
    end = len(candles)
    cash = Decimal(1)
    units = Decimal(0)
    entry_fill = Decimal(0)
    entry_index = -1
    paid = Decimal(0)  # funding of the open trade (negative = paid)
    liquidated = False
    held = False
    unchecked: list[datetime] = []
    trades: list[Trade] = []
    equity: list[Decimal] = []
    pending_entry = False
    pending_exit = False

    def settle(at: datetime, quantity: Decimal) -> Decimal:
        rate = funding.get(at)
        if rate is None:
            return Decimal(0)
        mark = marks.get(at)
        if mark is None:
            raise ValueError(f"XAUUSDT has no mark price at the {at} settlement.")
        return -rate * quantity * mark.open

    def close(index: int, price: Decimal, reason: str) -> None:
        nonlocal cash, units, entry_index, paid
        fill = price * (1 - SLIPPAGE)
        proceeds = (
            Decimal(0) if reason == "LIQUIDATION" else units * fill * (1 - FEE) + paid
        )
        trades.append(
            Trade(
                entry_time=candles[entry_index].open_time,
                entry_price=entry_fill,
                stop_price=Decimal(0),
                exit_time=candles[index].open_time,
                exit_price=fill,
                exit_reason=reason,
                gross_return=price / candles[entry_index].open - 1,
                net_return=proceeds / cash - 1,
                r_multiple=Decimal(0),
                bars_held=index - entry_index + 1,
            )
        )
        cash, units, entry_index, paid = proceeds, Decimal(0), -1, Decimal(0)

    for index in range(start, end):
        bar = candles[index]
        if entry_index >= 0:  # the settlement at the open precedes its actions
            paid += settle(bar.open_time, units)
        if pending_exit and entry_index >= 0:
            close(index, bar.open, "SIGNAL_EXIT")
        elif pending_entry and entry_index < 0 and cash > 0:
            entry_fill = bar.open * (1 + SLIPPAGE)
            units = cash * (1 - FEE) / entry_fill
            entry_index, paid, held = index, Decimal(0), True
        pending_entry = pending_exit = False
        if entry_index >= 0:
            for hour in range(24):
                at = bar.open_time + HOUR * hour
                if hour:
                    paid += settle(at, units)
                mark = marks.get(at)
                if mark is None:
                    unchecked.append(at)  # no mark: cannot rule out liquidation
                    continue
                if margins is None:
                    continue
                maintenance = margins.maintenance(XAU_SYMBOL, at, units * mark.low)
                balance = units * entry_fill + paid + units * (mark.low - entry_fill)
                if balance <= maintenance:
                    liquidated = True
                    close(index, mark.low, "LIQUIDATION")
                    break
        if entry_index >= 0:
            equity.append(units * bar.close * (1 - SLIPPAGE) * (1 - FEE) + paid)
        else:
            equity.append(cash)
        if index + 1 < end and not liquidated:
            if entry_index < 0 and signals.enter_long[index]:
                pending_entry = True
            elif entry_index >= 0 and signals.exit_long[index]:
                pending_exit = True
    if entry_index >= 0:
        close(end - 1, candles[end - 1].close, "END_OF_SEGMENT")
        equity[-1] = cash
    # Each trade's funding is inside its net return and the equity curve.
    return PerpRun(
        tuple(trades),
        tuple(equity),
        _buy_and_hold(candles, start, marks, funding),
        liquidated,
        "NOT_NEEDED"
        if not held
        else ("UNVERIFIED" if margins is None or unchecked else "VERIFIED"),
        tuple(unchecked),
    )


def _buy_and_hold(
    candles: tuple[Candle, ...],
    start: int,
    marks: Mapping[datetime, Mark],
    funding: Mapping[datetime, Decimal],
) -> tuple[Decimal, ...]:
    """Long 1x from the first forward open, same costs and funding."""
    fill = candles[start].open * (1 + SLIPPAGE)
    units = (1 - FEE) / fill
    paid = Decimal(0)
    curve: list[Decimal] = []
    for index in range(start, len(candles)):
        bar = candles[index]
        for hour in range(24):
            at = bar.open_time + HOUR * hour
            if index == start and hour == 0:
                continue  # entered at this open, after its settlement
            rate = funding.get(at)
            if rate is not None:
                mark = marks.get(at)
                if mark is None:
                    raise ValueError(
                        f"XAUUSDT has no mark price at the {at} settlement."
                    )
                paid -= rate * units * mark.open
        curve.append(units * bar.close * (1 - SLIPPAGE) * (1 - FEE) + paid)
    return tuple(curve)


def _stats(values: Sequence[Decimal]) -> dict[str, Any] | None:
    if not values:
        return None
    return {
        "count": len(values),
        "mean": sum(values, Decimal(0)) / Decimal(len(values)),
        "median": median(values),
        "min": min(values),
        "max": max(values),
    }


def descriptive(
    funding: Rows, perp_1h: Rows | None, paxg_1h: CandleSeries | None
) -> dict[str, Any]:
    """XAUUSDT funding, basis vs PAXGUSDT and weekend behaviour; never judged."""
    rates = [Decimal(row[1]) for row in funding.rows]
    missing = sum("missing funding settlement" in e for e in funding.events)
    hours = int(funding.interval.removesuffix("h"))
    section: dict[str, Any] = {
        "status": "INFORMATIONAL_NEVER_JUDGED",
        "funding_interval": funding.interval,
        "funding_rate": _stats(rates),
        "funding_missing_settlements": missing,
        "funding_share_positive": (
            Decimal(sum(r > 0 for r in rates)) / Decimal(len(rates)) if rates else None
        ),
        # A missing settlement is no funding: it counts as a zero slot.
        "funding_mean_annualised": (
            sum(rates, Decimal(0))
            / Decimal(len(rates) + missing)
            * Decimal(365 * 24 // hours)
            if rates
            else None
        ),
    }
    if perp_1h is None or paxg_1h is None:
        section["basis"] = "UNAVAILABLE: XAUUSDT or PAXGUSDT 1h candles not supplied"
        return section
    paxg = {c.open_time: c.close for c in paxg_1h.candles}
    basis: list[tuple[datetime, Decimal]] = []
    moves: list[tuple[datetime, Decimal]] = []
    for row in perp_1h.rows:
        at = _utc(row[0])
        opening, close = Decimal(row[1]), Decimal(row[4])
        moves.append((at, abs(close / opening - 1)))
        if at in paxg:
            basis.append((at, close / paxg[at] - 1))

    def weekend(at: datetime) -> bool:
        return at.weekday() >= 5

    section.update(
        basis_vs_paxg_close=_stats([b for _, b in basis]),
        basis_weekend=_stats([b for at, b in basis if weekend(at)]),
        basis_weekday=_stats([b for at, b in basis if not weekend(at)]),
        abs_hourly_move_weekend=_stats([m for at, m in moves if weekend(at)]),
        abs_hourly_move_weekday=_stats([m for at, m in moves if not weekend(at)]),
    )
    return section


def xau_forward_record(
    klines_1d: Rows,
    mark_1h: Rows,
    funding: Rows,
    *,
    start: datetime,
    as_of: datetime,
    margins: MarginLookup | None,
    margin_source: Mapping[str, str] | None = None,
    perp_1h: Rows | None = None,
    paxg_1h: CandleSeries | None = None,
    paxg_1d: CandleSeries | None = None,
) -> dict[str, Any]:
    """Evaluate the pre-registered R1 paper record on the XAUUSDT perpetual."""
    if STRATEGY.content_sha256 != APPROVED_DIGEST:
        raise ValueError("XAUUSDT forward strategy digest differs from approved C2 v1.")
    if klines_1d.interval != "1d":
        raise ValueError("XAUUSDT forward tracking requires 1d perpetual candles.")
    completed_through = as_of.astimezone(UTC).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    candles = tuple(
        c for c in candles_from(klines_1d) if c.open_time < completed_through
    )
    if (
        not candles
        or candles[0].open_time != history_start(start)
        or candles[-1].open_time + DAY != completed_through
        or any(b.open_time - a.open_time != DAY for a, b in zip(candles, candles[1:]))
    ):
        raise ValueError(
            "XAUUSDT forward history must cover the fixed warm-up through the "
            "latest closed day."
        )
    for name, data in (("mark", mark_1h), ("funding", funding)):
        fetched = datetime.fromisoformat(data.fetched_at.replace("Z", "+00:00"))
        if fetched < completed_through:
            # An older file would turn recent settlements into "no funding".
            raise ValueError(
                f"XAUUSDT {name} data was fetched before the latest closed day."
            )
    index = next((i for i, c in enumerate(candles) if c.open_time >= start), None)
    settled = {
        at: rate
        for at, rate in settlements_from(funding).items()
        if at < completed_through
    }
    events = [
        *(e for e in funding.events if XAU_SYMBOL in e),
        *klines_1d.events,
        *mark_1h.events,
    ]
    record: dict[str, Any] = {
        "label": SIMULATED,
        "symbol": XAU_SYMBOL,
        "market": "usdm",
        "timeframe": "1d",
        "strategy": {**STRATEGY.describe(), "content_sha256": APPROVED_DIGEST},
        "reference": "R1 (C2 unchanged, GOLD_PASS in the tournament)",
        "evidence": EVIDENCE,
        "prospective_start": start,
        "completed_through": completed_through,
        "costs": {
            "taker_fee_per_side": FEE,
            "slippage_per_side": SLIPPAGE,
            "funding": "as settled, units x hourly mark open",
            "leverage": "1x isolated",
        },
        "dataset": {
            "klines_1d_sha256": klines_1d.sha256,
            "mark_1h_sha256": mark_1h.sha256,
            "funding_sha256": funding.sha256,
            "funding_interval": funding.interval,
        },
        "margin_schedule": dict(margin_source) if margin_source else None,
        "exchange_events": events,
        "limitations": list(LIMITATIONS),
        "descriptive": descriptive(funding, perp_1h, paxg_1h),
        "authority": {
            "qualification_authorized": False,
            "approval_authorized": False,
            "execution_authorized": False,
        },
    }
    review_date = add_months(start, REVIEW_MONTHS)
    if index is None:
        return {
            **record,
            "stage": "FORWARD_TESTING",
            "reason": "PROSPECTIVE_START_NOT_REACHED",
            "review_point": {"date": review_date, "closed_trades": REVIEW_TRADES},
            "closed_trades": 0,
        }
    run = simulate(
        candles,
        start=index,
        marks=marks_from(mark_1h),
        funding=settled,
        margins=margins,
    )
    closed = [t for t in run.trades if t.exit_reason != "END_OF_SEGMENT"]
    stats = trade_stats(closed)
    strategy_curve = curve_stats(run.equity)
    holding_curve = curve_stats(run.holding)
    reached = completed_through >= review_date and stats.trades >= REVIEW_TRADES
    stage, reason = "FORWARD_TESTING", "REVIEW_POINT_NOT_REACHED"
    if run.liquidated:
        stage, reason = "FAIL", "LIQUIDATED"
    elif reached:
        if stats.expectancy is None or stats.expectancy <= 0:
            stage, reason = "FAIL", "FORWARD_EXPECTANCY_NOT_POSITIVE"
        elif not _beats_buy_and_hold(strategy_curve, holding_curve):
            stage, reason = "FAIL", "DOES_NOT_BEAT_BUY_AND_HOLD_RISK_ADJUSTED"
        elif strategy_curve.max_drawdown > MAX_DRAWDOWN:
            stage, reason = "FAIL", "FORWARD_DRAWDOWN_ABOVE_15_PERCENT"
        elif run.liquidation_check == "UNVERIFIED":
            reason = "LIQUIDATION_CHECK_UNVERIFIED"
        else:
            stage, reason = "FORWARD_PASS", "PREREGISTERED_FORWARD_CRITERIA_MET"
    return {
        **record,
        "stage": stage,
        "reason": reason,
        "review_point": {
            "date": review_date,
            "closed_trades": REVIEW_TRADES,
            "reached": reached,
        },
        "liquidation_check": run.liquidation_check,
        "liquidation_unchecked_hours": list(run.unchecked_hours),
        "liquidated": run.liquidated,
        "closed_trades": stats.trades,
        "expectancy": stats.expectancy,
        "strategy_curve": strategy_curve,
        "buy_and_hold_curve": holding_curve,
        "paxg_buy_and_hold_information_only": (
            None
            if paxg_1d is None
            else paxg_buy_and_hold(paxg_1d, start, completed_through)
        ),
        "trades": [
            {
                "entry_time": t.entry_time,
                "simulated_entry_fill": t.entry_price,
                "exit_time": t.exit_time,
                "simulated_exit_fill": t.exit_price,
                "exit_reason": "OPEN"
                if t.exit_reason == "END_OF_SEGMENT"
                else t.exit_reason,
                "simulated_net_return": t.net_return,
            }
            for t in run.trades
        ],
    }
