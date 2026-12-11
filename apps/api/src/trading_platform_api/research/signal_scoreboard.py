"""LM1b: the research-signal scoreboard over C-111 outcomes (#650).

``claude-correction:learning-module`` on #516. Per strategy version x market x
instrument x timeframe, from the stored C-111 outcomes only (nothing is
recomputed or estimated):

- **signals**: every outcome in the group, by side;
- **trades** (BUY and SELL outcomes; SELL only on Futures), all after the signal's costs and funding:
  count, wins, win rate, average win, average loss, expectancy (mean net
  return per trade), profit factor (sum of wins / |sum of losses|) and the
  max drawdown of the trades compounded in exit order;
- **by regime**: the same trade figures split by the BTC 200-day trend and by
  the instrument's volatility tercile;
- **no-trade horizons** (NO_TRADE / EXIT): the mean of what the next 1, 5 and
  20 bars did, for information;
- **date range**: first and last signal close;
- **owner decisions** (LM1c, ``owner-answer:LM1c``): the current C-112 links
  to the group's signals, by classification (FOLLOWED / SKIPPED /
  ACTED_AGAINST), each with the count and the mean outcome of the signals
  concerned: net return for trades, 1/5/20-bar returns for horizons.
  DIRECTION_NOT_RECORDED is counted, never compared.

Every group is labelled "research — not proven" unless its most recent
outcome's signal was at FORWARD_PASS. A scoreboard is for learning and for
proposing pre-registered studies; it never makes a signal actionable.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

from trading_platform_api.learning.signal_link import (
    CLASSIFICATIONS,
    DecisionSignalLink,
)
from trading_platform_api.research.signal_outcome import (
    BTC_TRENDS,
    VOLATILITY_TERCILES,
    SignalOutcomeRecord,
)

NOT_PROVEN = "research — not proven"
FORWARD_PASS = "forward pass — owner decides; never automatic"
D = Decimal


def _mean(values: Sequence[Decimal]) -> Decimal | None:
    return sum(values, D(0)) / D(len(values)) if values else None


def trade_stats(trades: Sequence[SignalOutcomeRecord]) -> dict[str, Any]:
    """Figures for TRADE outcomes in exit order (all after costs and funding)."""
    ordered = sorted(trades, key=lambda t: (t.exit_time, t.outcome_id))
    returns = [t.net_return for t in ordered if t.net_return is not None]
    wins = [r for r in returns if r > 0]
    losses = [r for r in returns if r <= 0]
    gross_loss = -sum(losses, D(0))
    equity = peak = D(1)
    drawdown = D(0)
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak)
    return {
        "trades": len(returns),
        "wins": len(wins),
        "win_rate": D(len(wins)) / D(len(returns)) if returns else None,
        "average_win": _mean(wins),
        "average_loss": _mean(losses),
        "expectancy": _mean(returns),
        "profit_factor": (sum(wins, D(0)) / gross_loss) if gross_loss > 0 else None,
        "max_drawdown": drawdown if returns else None,
    }


def _horizons(items: Sequence[SignalOutcomeRecord]) -> dict[str, Any]:
    return {
        "signals": len(items),
        "mean_return_1": _mean([i.return_1 for i in items if i.return_1 is not None]),
        "mean_return_5": _mean([i.return_5 for i in items if i.return_5 is not None]),
        "mean_return_20": _mean(
            [i.return_20 for i in items if i.return_20 is not None]
        ),
    }


def owner_decisions(
    links: Sequence[DecisionSignalLink],
    outcomes: dict[UUID, SignalOutcomeRecord],
) -> dict[str, Any]:
    """Each classification with the outcomes of the signals it concerns."""
    result: dict[str, Any] = {}
    for tag in CLASSIFICATIONS:
        chosen = [
            outcomes[link.signal.artifact_id]
            for link in links
            if link.classification == tag and link.signal.artifact_id in outcomes
        ]
        if tag == "DIRECTION_NOT_RECORDED":
            result[tag] = {"decisions": len(chosen), "compared": False}
            continue
        trades = [
            item.net_return
            for item in chosen
            if item.kind == "TRADE" and item.net_return is not None
        ]
        result[tag] = {
            "decisions": len(chosen),
            "compared": True,
            "signal_trades": len(trades),
            "mean_signal_net_return": _mean(trades),
            "signal_horizons": _horizons([i for i in chosen if i.kind == "HORIZON"]),
        }
    return result


def scoreboard(
    outcomes: Iterable[SignalOutcomeRecord],
    links: Sequence[DecisionSignalLink] | None = None,
) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str, str, str], list[SignalOutcomeRecord]] = {}
    for item in outcomes:
        key = (
            item.strategy_id,
            item.strategy_version,
            item.market,
            item.symbol,
            item.timeframe,
        )
        groups.setdefault(key, []).append(item)
    rows = []
    for key in sorted(groups):
        items = sorted(groups[key], key=lambda i: (i.signal_close_time, i.outcome_id))
        trades = [i for i in items if i.kind == "TRADE"]
        latest = items[-1]
        proven = latest.validation_stage == "FORWARD_PASS"
        rows.append(
            {
                "strategy_id": key[0],
                "strategy_version": key[1],
                "strategy_sha256": latest.strategy_sha256,
                "market": key[2],
                "symbol": key[3],
                "timeframe": key[4],
                "label": FORWARD_PASS if proven else NOT_PROVEN,
                "latest_validation_stage": latest.validation_stage,
                "first_signal_close": items[0].signal_close_time,
                "last_signal_close": latest.signal_close_time,
                "signals": len(items),
                "signals_by_side": {
                    side: sum(1 for i in items if i.side == side)
                    for side in ("BUY", "SELL", "EXIT", "NO_TRADE")
                },
                "trades": trade_stats(trades),
                "by_btc_trend": {
                    tag: trade_stats([t for t in trades if t.regime_btc_trend == tag])
                    for tag in sorted(BTC_TRENDS)
                },
                "by_volatility": {
                    tag: trade_stats([t for t in trades if t.regime_volatility == tag])
                    for tag in sorted(VOLATILITY_TERCILES)
                },
                "no_trade_horizons": _horizons(
                    [i for i in items if i.kind == "HORIZON"]
                ),
                "owner_decisions": (
                    None
                    if links is None
                    else owner_decisions(links, {i.signal_id: i for i in items})
                ),
            }
        )
    return rows
