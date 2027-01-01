"""Practice signals: real outcomes per setup and per star level.

Every win share comes with its 95% range. Both, and average R, are withheld below 30
closed signals ("too few to judge"); the plain counts of wins, losses and zeros are not. Each rules version has its own record: the caller passes the signals
of one version only.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import Decimal, localcontext
from typing import Any

from trading_platform_api.practice_signals.document import rounded
from trading_platform_api.practice_signals.rules import LABEL, SETUPS, T
from trading_platform_api.practice_signals.store import Stored

JUDGE_FROM = int(T["judge_from"])
Z = Decimal("1.96")
NOTES = (
    "Thirty signals is the least needed to show a number, not enough to trust it.",
    "With several rows, one or two will look good by chance.",
    "A row that looks good is a reason to pre-register a forward test of that one"
    " row from that day on. The signals before that day are the reason for the test,"
    " not its evidence.",
)


def win_range(wins: int, n: int) -> tuple[Decimal, Decimal]:
    """The 95% Wilson range of a win share, as percentages."""
    with localcontext() as context:
        context.prec = 34
        share, square = Decimal(wins) / n, Z * Z
        centre = share + square / (2 * n)
        half = Z * (share * (1 - share) / n + square / (4 * n * n)).sqrt()
        whole = 1 + square / n
        low, high = (centre - half) / whole, (centre + half) / whole
        return max(low, Decimal(0)) * 100, min(high, Decimal(1)) * 100


def row(results: Sequence[Decimal]) -> dict[str, Any]:
    n = len(results)
    enough = n >= JUDGE_FROM
    wins = sum(value > 0 for value in results)
    return {
        "n": n,
        "wins": wins,
        "losses": sum(value < 0 for value in results),
        "zeros": sum(value == 0 for value in results),
        "needed": JUDGE_FROM,
        "judgement": "judgeable" if enough else "too few to judge",
        "win_percent": rounded(Decimal(wins) * 100 / n, 1) if enough else None,
        "win_percent_range": [rounded(v, 1) for v in win_range(wins, n)]
        if enough
        else None,
        "average_r_after_costs": rounded(sum(results, Decimal(0)) / n, 2)
        if enough
        else None,
    }


def _counts(items: Sequence[Stored]) -> dict[str, Any]:
    ended = [item for item in items if item.ended is not None]
    results = [
        Decimal(item.ended["net_r"])
        for item in ended
        if item.ended is not None and item.ended["state"] == "CLOSED"
    ]
    return {
        **row(results),
        "signals": len(items),
        "cancelled": len(ended) - len(results),
        "open": len(items) - len(ended),
    }


def track_record(items: Iterable[Stored]) -> dict[str, Any]:
    every = list(items)
    return {
        "by_setup": [
            {
                "setup": setup,
                "setup_name": name,
                "label": LABEL,
                **_counts([i for i in every if i.document["setup"] == setup]),
            }
            for setup, name in SETUPS.items()
        ],
        "by_stars": [
            {
                "stars": level,
                "label": LABEL,
                **_counts(
                    [i for i in every if i.document["strength"]["stars"] == level]
                ),
            }
            for level in range(5, 0, -1)
        ],
        "range_meaning": "95% range of the win share (Wilson)",
        "notes": list(NOTES),
    }
