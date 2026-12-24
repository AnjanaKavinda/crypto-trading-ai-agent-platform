"""Practice signals v2: v1 with rule C targets, adopted for comfort (no I/O).

Implements ``docs/research/practice-signals-v2.md``. v2 is v1 in everything
(setups, levels, entry, stop, cancel rules, time limit, costs, cost cap, stars,
and which signals exist) except the target: entry + ``d`` x risk, ``d`` per
setup and timeframe exactly as frozen by ``practice-signal-targets-v1``
(30th percentile; freeze record sha256 ``e1a49fdd...``). Owner answers on #516:
``owner-answer:targets-followups-and-runners-study`` and
``owner-answer:runners-study-and-v2``. The rule was NOT_WORSE, not BETTER: it
is not shown to earn more than v1.

Before entry, a v2 signal is cancelled (``OPENED_BEYOND_TARGET``) when a candle
opens at or beyond its v2 target (``owner-answer:practice-v2-cancel-beyond-target``).
That is v1's own tracking rule applied to the v2 target stored in the plan, so
tracking needs no change.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import replace
from decimal import ROUND_FLOOR, Decimal

from trading_platform_api.practice_signals import rules
from trading_platform_api.practice_signals.rules import Found, Plan

VERSION = "practice-signals-v2"
TARGET_NAME = "rule_c"
COMFORT_NOTE = (
    "Experimental: lost money on average in past data. Target rule chosen for"
    " comfort. Not shown to earn more than v1."
)
BREAK_EVEN_NOTE = (
    "A target about 0.4R away needs roughly three wins in four to break even after"
    " costs; rule C won 69.8% in the 2025–2026 test."
)
# ``d`` from the targets study's freeze record, exact text, per setup and timeframe.
D_TEXT: dict[str, str] = {
    "S1 15m": "0.4238618524332810047095761381",
    "S1 1h": "0.4238618524332810047095761381",
    "S1 4h": "0.4238618524332810047095761381",
    "S2 15m": "0.382080078125",
    "S2 1h": "0.4312238493723849372384937238",
    "S2 4h": "0.4408602150537634408602150538",
    "S3 15m": "0.4238618524332810047095761381",
    "S3 1h": "0.4238618524332810047095761381",
    "S3 4h": "0.4238618524332810047095761381",
}
TARGETS_FREEZE_SHA256 = (
    "e1a49fddf432badd15a2f8ada44e67c1a2d81e0351951310d8482672f0f3ca59"
)
RULES: dict[str, str] = {
    **rules.RULES,
    "based_on": rules.RULES_VERSION,
    "target_rule": "C: entry + d x risk, rounded to the tick towards the entry",
    "target_percentile": "30",
    "targets_freeze_sha256": TARGETS_FREEZE_SHA256,
    **{f"d {cell}": value for cell, value in D_TEXT.items()},
}
RULES_SHA256 = hashlib.sha256(
    json.dumps(RULES, sort_keys=True, separators=(",", ":")).encode()
).hexdigest()
D = {cell: Decimal(value) for cell, value in D_TEXT.items()}


def make_plan(
    coin: str,
    side: str,
    found: Found,
    levels: Mapping[str, Decimal],
    tick: Decimal,
    timeframe: str,
) -> Plan | str:
    """v1's plan with the rule C target, or v1's reason for no signal."""
    plan = rules.make_plan(coin, side, found, levels, tick)
    if isinstance(plan, str):
        return plan
    sign = 1 if side == "LONG" else -1
    entry, stop = sign * plan.entry, sign * plan.stop  # the long view
    risk = entry - stop
    aim = entry + D[f"{found.setup} {timeframe}"] * risk
    target = (aim / tick).to_integral_value(ROUND_FLOOR) * tick  # towards entry
    if target <= entry:
        raise rules.PracticeDataError("the rule C target is not beyond the entry")
    return replace(
        plan,
        target=sign * target,
        target_name=TARGET_NAME,
        reward_to_risk=(target - entry) / risk,
    )
