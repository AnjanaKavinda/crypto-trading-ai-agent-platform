"""Selectivity tests (section 5 of the selective-trading design; F-VT #679).

A filtered variant is judged against its own unfiltered base with three
tests, fixed before any result:

- **tier test** (unseen data): mean result per trade in the strong tier minus
  the weak tier, its V2 stationary-bootstrap lower bound > 0; each tier needs
  at least 30 trades, otherwise INCONCLUSIVE;
- **paired edge test**: filtered minus base daily net return, on the same
  resampled days, lower bound > 0 at the ledger's level;
- **random-filter control**: 1,000 random filters (fixed seed) dropping the
  same number of the base's trades; the filter must beat at least 95%.

Plus the side-by-side figures (win rate, trades kept, winners kept, losers
avoided, net profit, profit factor, expectancy). Deterministic: Decimal
values and seeded pseudo-random draws only.
"""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from trading_platform_api.research import statistics_v2 as v2

D = Decimal
PASS = "PASS"
FAIL = "FAIL"
INCONCLUSIVE = "INCONCLUSIVE"


def _bootstrap_means(
    values: Sequence[Decimal], *, mean_block: int, resamples: int, seed: int
) -> list[Decimal]:
    """The V2 stationary bootstrap's resample means, in draw order (unsorted),
    so two series can be paired by resample index."""
    size = len(values)
    rng = random.Random(seed)
    means = []
    for _ in range(resamples):
        index = rng.randrange(size)
        total = values[index]
        for _ in range(size - 1):
            if rng.randrange(mean_block) == 0:
                index = rng.randrange(size)
            else:
                index = (index + 1) % size
            total += values[index]
        means.append(total / D(size))
    return means


def tier_test(
    weeks: Sequence[Mapping[str, Any]],
    *,
    minimum: int,
    quantile: Decimal,
    seed: int,
    mean_block: int = 2,
) -> dict[str, Any]:
    """Strong-tier minus weak-tier mean result per trade (``tier`` and
    ``result`` on each trade, in time order)."""
    strong = [D(w["result"]) for w in weeks if w["tier"] == "strong"]
    weak = [D(w["result"]) for w in weeks if w["tier"] == "weak"]
    moderate = [D(w["result"]) for w in weeks if w["tier"] == "moderate"]

    def mean(values: list[Decimal]) -> Decimal | None:
        return sum(values, D(0)) / D(len(values)) if values else None

    out: dict[str, Any] = {
        "trades": {"strong": len(strong), "moderate": len(moderate), "weak": len(weak)},
        "mean_result": {
            "strong": mean(strong),
            "moderate": mean(moderate),
            "weak": mean(weak),
        },
        "minimum_per_tier": minimum,
        "quantile": quantile,
    }
    if len(strong) < minimum or len(weak) < minimum:
        return out | {"status": INCONCLUSIVE, "lower_bound": None}
    resamples = v2.resample_count(quantile)
    a = _bootstrap_means(strong, mean_block=mean_block, resamples=resamples, seed=seed)
    b = _bootstrap_means(
        weak, mean_block=mean_block, resamples=resamples, seed=seed + 1
    )
    differences = sorted(x - y for x, y in zip(a, b))
    lower = differences[int(quantile * resamples)]
    return out | {
        "status": PASS if lower > 0 else FAIL,
        "lower_bound": lower,
        "resamples": resamples,
        "mean_block_trades": mean_block,
    }


def paired_edge_test(
    filtered: Sequence[Decimal],
    base: Sequence[Decimal],
    *,
    mean_block: int,
    quantile: Decimal,
    seed: int,
) -> dict[str, Any]:
    """Filtered minus base daily net return on the same resampled days."""
    excess = v2.excess_returns(filtered, base)
    resamples = v2.resample_count(quantile)
    lower = v2.bootstrap_lower_bound(
        excess, mean_block=mean_block, resamples=resamples, seed=seed, quantile=quantile
    )
    return {
        "status": PASS if lower > 0 else FAIL,
        "mean_daily_difference": sum(excess, D(0)) / D(len(excess)),
        "lower_bound": lower,
        "resamples": resamples,
        "quantile": quantile,
    }


def random_filter_control(
    base_pnl: Sequence[Decimal],
    kept: Sequence[bool],
    *,
    draws: int,
    seed: int,
    beat_share: Decimal,
) -> dict[str, Any]:
    """The filter's kept base trades' net P&L against ``draws`` random filters
    that each drop the same number of the base's trades."""
    if len(base_pnl) != len(kept):
        raise ValueError("Every base trade needs a kept / dropped flag.")
    dropped = sum(1 for flag in kept if not flag)
    filter_net = sum((pnl for pnl, flag in zip(base_pnl, kept) if flag), D(0))
    rng = random.Random(seed)
    indices = list(range(len(base_pnl)))
    beaten = 0
    for _ in range(draws):
        drop = set(rng.sample(indices, dropped))
        net = sum((base_pnl[i] for i in indices if i not in drop), D(0))
        beaten += filter_net > net
    share = D(beaten) / D(draws)
    return {
        "status": PASS if share >= beat_share else FAIL,
        "filter_net_pnl": filter_net,
        "dropped_trades": dropped,
        "draws": draws,
        "seed": seed,
        "beaten": beaten,
        "beaten_share": share,
        "required_share": beat_share,
    }


def trade_figures(weeks: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Win rate, net profit, profit factor and expectancy of coin-weeks."""
    pnl = [D(w["pnl"]) for w in weeks]
    wins = [x for x in pnl if x > 0]
    losses = [x for x in pnl if x < 0]
    gross_loss = -sum(losses, D(0))
    return {
        "trades": len(pnl),
        "win_rate": D(len(wins)) / D(len(pnl)) if pnl else None,
        "net_profit": sum(pnl, D(0)),
        "profit_factor": sum(wins, D(0)) / gross_loss if gross_loss else None,
        "expectancy_per_trade": sum((D(w["result"]) for w in weeks), D(0))
        / D(len(weeks))
        if weeks
        else None,
    }


def kept_and_avoided(
    base: Sequence[Mapping[str, Any]], kept: Sequence[bool]
) -> dict[str, Any]:
    """Share of the base's winning trades kept, and of its losing trades
    dropped (design section 5)."""
    winners = [flag for week, flag in zip(base, kept) if D(week["pnl"]) > 0]
    losers = [flag for week, flag in zip(base, kept) if D(week["pnl"]) < 0]
    return {
        "trades_kept": sum(kept),
        "base_trades": len(base),
        "winners_kept_share": D(sum(winners)) / D(len(winners)) if winners else None,
        "losers_avoided_share": D(sum(1 for f in losers if not f)) / D(len(losers))
        if losers
        else None,
    }
