"""V2 validation statistics (#659; ``owner-answer:V2-design`` on #516).

The owner approved the design in ``claude-question:V2-design`` as 1A, 2 OK,
3A, 4A, 5A, with a target Sharpe of 1.0. This module holds the arithmetic
only. It applies to studies pre-registered from F-XS on; every existing
study keeps its own code path (``evaluation.py`` and the study modules are not
touched).

- **Daily net returns:** ``r_d = equity_d / equity_(d-1) - 1`` on every
  calendar day of a set (flat days are 0), after every cost. ``Decimal``.
- **Stationary bootstrap** (Politis–Romano, circular): start at
  ``randrange(T)``; each next day either jumps to ``randrange(T)`` (when
  ``randrange(L) == 0``) or moves to the following day, wrapping. Integer
  draws from ``random.Random(seed)``; the mean of each resample is exact
  ``Decimal``. The one-sided lower bound is the ``int(q x B)``-th sorted
  mean, 0-based (the existing convention of ``evaluation.py``).
- **Deflated Sharpe (5A):** the no-edge benchmark ``SR0 = sqrt(1/(T-1)) x
  E[max of N]`` and ``PSR = Phi((SR - SR0) x sqrt(T-1) / sqrt(1 - skew x SR +
  (kurt-1)/4 x SR^2))``, on daily (not annualised) Sharpe.
- **MDS80:** ``(z_gate + z(0.80)) x sqrt(365 / T)``, the annualised Sharpe
  the gate detects with 80% power. Design numbers only, never results.
- **Verdicts (1A):** ``PASS_TO_FORWARD`` / ``FAIL`` / ``UNDERPOWERED``, in the
  design's order. A data set that fails its checks is not a verdict: the
  caller fails closed before this point.

Normal-distribution steps use ``statistics.NormalDist`` and are rounded to 6
decimals before any comparison. An UNDERPOWERED verdict is never actionable.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from statistics import NormalDist

D = Decimal
SIX = D("0.000001")
EULER_GAMMA = 0.5772156649015329
DAYS_PER_YEAR = 365
PASS_TO_FORWARD = "PASS_TO_FORWARD"
FAIL = "FAIL"
UNDERPOWERED = "UNDERPOWERED"
SAMPLE_MINIMUM_NOT_MET = "SAMPLE_MINIMUM_NOT_MET"
EDGE_GATE_NOT_MET_DESIGN_UNDERPOWERED = "EDGE_GATE_NOT_MET_DESIGN_UNDERPOWERED"
HURDLE_KINDS = ("SAMPLE", "EDGE", "RISK", "RETURN", "OTHER")
_NORMAL = NormalDist()


class StatisticsError(ValueError):
    """The inputs cannot give a defined V2 statistic: fail closed."""


def six(value: float) -> Decimal:
    """A float from the normal-distribution steps, rounded to 6 decimals."""
    if not math.isfinite(value):
        raise StatisticsError("A normal-distribution step is not finite.")
    return D(repr(value)).quantize(SIX, rounding=ROUND_HALF_EVEN)


def z_value(probability: Decimal) -> Decimal:
    """Phi^-1(probability), rounded to 6 decimals."""
    if not D(0) < probability < D(1):
        raise StatisticsError("A probability must lie strictly between 0 and 1.")
    return six(_NORMAL.inv_cdf(float(probability)))


def daily_net_returns(equity: Sequence[Decimal]) -> list[Decimal]:
    """Day-over-day returns of a daily (00:00 UTC) equity series."""
    if len(equity) < 2:
        raise StatisticsError("At least two daily equity values are required.")
    for value in equity:
        if type(value) is not Decimal or not value.is_finite() or value <= 0:
            raise StatisticsError("Equity must be positive finite Decimal values.")
    return [today / yesterday - 1 for yesterday, today in zip(equity, equity[1:])]


def _check_returns(returns: Sequence[Decimal], minimum: int = 2) -> None:
    if len(returns) < minimum:
        raise StatisticsError(f"At least {minimum} daily returns are required.")
    for value in returns:
        if type(value) is not Decimal or not value.is_finite():
            raise StatisticsError("Returns must be finite Decimal values.")


def stationary_bootstrap_means(
    returns: Sequence[Decimal], *, mean_block: int, resamples: int, seed: int
) -> list[Decimal]:
    """The sorted means of ``resamples`` stationary-bootstrap resamples."""
    _check_returns(returns)
    if type(mean_block) is not int or mean_block < 1:
        raise StatisticsError("The mean block length must be a positive integer.")
    if type(resamples) is not int or resamples < 1:
        raise StatisticsError("The resample count must be a positive integer.")
    size = len(returns)
    rng = random.Random(seed)
    means = []
    for _ in range(resamples):
        index = rng.randrange(size)
        total = returns[index]
        for _ in range(size - 1):
            if rng.randrange(mean_block) == 0:
                index = rng.randrange(size)
            else:
                index = (index + 1) % size
            total += returns[index]
        means.append(total / D(size))
    return sorted(means)


def bootstrap_lower_bound(
    returns: Sequence[Decimal],
    *,
    mean_block: int,
    resamples: int,
    seed: int,
    quantile: Decimal,
) -> Decimal:
    """One-sided percentile lower bound on the mean daily return."""
    if type(quantile) is not Decimal or not D(0) < quantile < D(1):
        raise StatisticsError("The quantile must be a Decimal between 0 and 1.")
    means = stationary_bootstrap_means(
        returns, mean_block=mean_block, resamples=resamples, seed=seed
    )
    return means[int(quantile * resamples)]


def excess_returns(
    returns: Sequence[Decimal], benchmark: Sequence[Decimal]
) -> list[Decimal]:
    """Daily excess over a benchmark on the same days (resample this series,
    so both legs use the same resampled days)."""
    if len(returns) != len(benchmark):
        raise StatisticsError("The benchmark must cover exactly the same days.")
    return [mine - theirs for mine, theirs in zip(returns, benchmark)]


def mean_block_length(planned_days: int, *spacings: int) -> int:
    """``max(10, spacing..., ceil(T^(1/3)))`` from the planned design."""
    if planned_days < 2 or any(type(s) is not int or s < 1 for s in spacings):
        raise StatisticsError("Planned days and spacings must be positive.")
    return max(10, *spacings, math.ceil(round(planned_days ** (1 / 3), 9)))


def resample_count(quantile: Decimal) -> int:
    """``max(20,000, ceil(100 / q))``: at least 100 resamples below the bound."""
    if not D(0) < quantile < D(1):
        raise StatisticsError("The quantile must lie between 0 and 1.")
    # 100 / q is rounded to 9 decimals first, so a quantile such as 5%/24
    # (not exact in Decimal) gives 48,000, not 48,001.
    needed = (D(100) / quantile).quantize(D("0.000000001"))
    return max(20_000, int(needed.to_integral_value(rounding="ROUND_CEILING")))


@dataclass(frozen=True, slots=True)
class Moments:
    days: int
    mean: Decimal
    std: Decimal  # sample standard deviation (T - 1)
    skew: Decimal  # m3 / m2^1.5 (population central moments)
    kurtosis: Decimal  # m4 / m2^2, not excess

    @property
    def sharpe(self) -> Decimal:
        """Daily Sharpe ratio (mean / sample standard deviation)."""
        return self.mean / self.std

    @property
    def annualised_sharpe(self) -> Decimal:
        return self.sharpe * D(DAYS_PER_YEAR).sqrt()


def moments(returns: Sequence[Decimal]) -> Moments:
    _check_returns(returns, 3)
    size = D(len(returns))
    mean = sum(returns, D(0)) / size
    deviations = [value - mean for value in returns]
    m2 = sum((d * d for d in deviations), D(0)) / size
    if m2 == 0:
        raise StatisticsError("Returns with no variation have no Sharpe ratio.")
    m3 = sum((d * d * d for d in deviations), D(0)) / size
    m4 = sum((d * d * d * d for d in deviations), D(0)) / size
    std = (m2 * size / (size - 1)).sqrt()
    return Moments(
        days=len(returns),
        mean=mean,
        std=std,
        skew=m3 / (m2 * m2.sqrt()),
        kurtosis=m4 / (m2 * m2),
    )


def expected_max_of_normals(trials: int) -> Decimal:
    """E[max of N standard normals], the approximation used by the deflated
    Sharpe: (1 - gamma) Phi^-1(1 - 1/N) + gamma Phi^-1(1 - 1/(N e)). N = 1 is
    one standard normal, whose expectation is 0."""
    if type(trials) is not int or trials < 1:
        raise StatisticsError("The trial count must be a positive integer.")
    if trials == 1:
        return D(0)
    value = (1 - EULER_GAMMA) * _NORMAL.inv_cdf(1 - 1 / trials) + EULER_GAMMA * (
        _NORMAL.inv_cdf(1 - 1 / (trials * math.e))
    )
    return six(value)


def deflated_sharpe(returns: Sequence[Decimal], trials: int) -> Decimal:
    """PSR of the daily Sharpe against the expected best of ``trials`` no-edge
    trials (variance 1/(T-1), 5A), rounded to 6 decimals."""
    stats = moments(returns)
    root = math.sqrt(stats.days - 1)
    benchmark = float(expected_max_of_normals(trials)) / root
    sharpe = float(stats.sharpe)
    spread = (
        1
        - float(stats.skew) * sharpe
        + (float(stats.kurtosis) - 1) / 4 * (sharpe * sharpe)
    )
    if spread <= 0:
        raise StatisticsError("The deflated Sharpe denominator is not positive.")
    return six(_NORMAL.cdf((sharpe - benchmark) * root / math.sqrt(spread)))


def deflated_sharpe_z_gate(trials: int, confidence: Decimal = D("0.95")) -> Decimal:
    """The critical value of the deflated-Sharpe gate: E[max of N] + z(conf)."""
    return expected_max_of_normals(trials) + z_value(confidence)


def bonferroni_z_gate(trials: int, family_alpha: Decimal = D("0.05")) -> Decimal:
    """The critical value of the global Bonferroni gate (3A): z(1 - 5%/N)."""
    if type(trials) is not int or trials < 1:
        raise StatisticsError("The trial count must be a positive integer.")
    return z_value(1 - family_alpha / trials)


def mds80(z_gate: Decimal, days: int) -> Decimal:
    """Annualised Sharpe the gate detects with 80% power, from design numbers."""
    if type(days) is not int or days < 2:
        raise StatisticsError("The design must plan at least two days.")
    value = (float(z_gate) + float(z_value(D("0.8")))) * math.sqrt(DAYS_PER_YEAR / days)
    return six(value)


@dataclass(frozen=True, slots=True)
class Hurdle:
    name: str
    kind: str
    met: bool

    def __post_init__(self) -> None:
        if self.kind not in HURDLE_KINDS or type(self.met) is not bool:
            raise StatisticsError("Unknown hurdle kind or undefined result.")


@dataclass(frozen=True, slots=True)
class Verdict:
    status: str
    reason: str
    actionable: bool = False


def v2_verdict(
    hurdles: Sequence[Hurdle],
    *,
    mean_net: Decimal,
    mean_net_stressed: Decimal,
    design_mds80: Decimal,
    target_sharpe: Decimal,
    step5: bool,
) -> Verdict:
    """The V2 verdict (1A), checked in the design's order.

    1. Data checks: done by the caller, which fails closed before this.
    2. A sample minimum missed: UNDERPOWERED.
    3. Every hurdle met: PASS_TO_FORWARD.
    4. Mean daily net return <= 0, or <= 0 at the stressed costs, or a risk
       hurdle missed: FAIL.
    5. Only when ``step5`` (studies after F-XS, and F-XS by its Amendment 1):
       only edge (confidence) gates missed and MDS80 > the target Sharpe:
       UNDERPOWERED. Otherwise FAIL.
    """
    if not hurdles:
        raise StatisticsError("A V2 verdict needs its pre-registered hurdles.")
    missed = [item for item in hurdles if not item.met]
    if any(item.kind == "SAMPLE" for item in missed):
        return Verdict(UNDERPOWERED, SAMPLE_MINIMUM_NOT_MET)
    if not missed:
        return Verdict(PASS_TO_FORWARD, "ALL_HURDLES_MET")
    if mean_net <= 0:
        return Verdict(FAIL, "NON_POSITIVE_MEAN_AFTER_COSTS")
    if mean_net_stressed <= 0:
        return Verdict(FAIL, "NON_POSITIVE_MEAN_AT_STRESSED_COSTS")
    if any(item.kind == "RISK" for item in missed):
        return Verdict(FAIL, "RISK_HURDLE_NOT_MET")
    if step5 and all(item.kind == "EDGE" for item in missed):
        if design_mds80 > target_sharpe:
            return Verdict(UNDERPOWERED, EDGE_GATE_NOT_MET_DESIGN_UNDERPOWERED)
        return Verdict(FAIL, "EDGE_GATE_NOT_MET")
    return Verdict(FAIL, "HURDLE_NOT_MET")
