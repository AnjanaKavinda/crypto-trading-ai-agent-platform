"""Practice signals v1: the stored document and its plain words.

A stored document is complete on its own: the rules version, the plan, the five
strength parts with reasons, the words, and the inputs every number came from.
Numbers are exact decimal text.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Any
from uuid import UUID, uuid5

from trading_platform_api.practice_signals import rules, rules_v2
from trading_platform_api.practice_signals.rules import (
    LABEL,
    LEVEL_NAMES,
    MINUTE,
    STEP,
    Bar,
    Found,
    Plan,
    T,
    Track,
    real_name,
)

NAMESPACE = UUID("0b8c2f3e-6f0d-5d0a-9a53-52b7c1d6e4a1")


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def parse(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


def number(value: Decimal) -> str:
    return format(value.normalize() + 0, "f")


def rounded(value: Decimal, places: int = 4) -> str:
    return number(round(value, places))


CENT = Decimal("0.01")
COSTS_COUNTED = Decimal("1.5")  # as the paper record counts them


def loss_at_stop(
    size: Decimal, stop_share: Decimal, side: int, rate: Decimal, *, about: bool
) -> dict[str, Any]:
    """What is lost if the stop is hit, in USDT: ``quantity x |entry - stop|`` and 1.5
    times fee and slippage (``rate``: of one side) on the value going in and on the value
    coming out at the stop. Funding and a price jump past the stop are not in it.

    ``size``: the value at the entry. ``stop_share``: the way from entry to stop as a part
    of the entry. ``about``: the entry is not the exact one. The planned loss is rounded
    and the costs are rounded up; the total is the sum of these two."""
    planned = (size * stop_share).quantize(CENT)
    costs = COSTS_COUNTED * rate * size * (2 - side * stop_share)
    # First to 8 places: the last digit of a division must not add a cent.
    costs = round(costs, 8).quantize(CENT, rounding=ROUND_CEILING)
    return {
        "planned": str(planned),
        "costs": str(costs),
        "total": str(planned + costs),
        "cost_multiple": str(COSTS_COUNTED),
        "about_entry": about,
        "funding_included": False,
    }


def digest(document: Mapping[str, Any]) -> str:
    text = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def signal_id(
    setup: str,
    coin: str,
    timeframe: str,
    side: str,
    closed_at: datetime,
    version: str = rules.RULES_VERSION,
) -> str:
    key = "|".join((version, setup, coin, timeframe, side, iso(closed_at)))
    return str(uuid5(NAMESPACE, key))


# The rules versions a stored signal may carry, and each one's sha256.
VERSIONS = {
    rules.RULES_VERSION: rules.RULES_SHA256,
    rules_v2.VERSION: rules_v2.RULES_SHA256,
}


def duration(candles: int, timeframe: str) -> str:
    total = candles * STEP[timeframe]
    hours = int(total / timedelta(hours=1))
    if hours % 24 == 0:
        days = hours // 24
        return f"{days} day" + ("s" if days > 1 else "")
    return f"{hours} hour" + ("s" if hours > 1 else "")


def _happened(found: Found, long: bool, level: str) -> str:
    """What the setup is, in the words of its real direction."""
    crowd, other = ("sellers", "buyers") if long else ("buyers", "sellers")
    fell, lower = ("fell", "lower") if long else ("rose", "higher")
    below, back = ("below", "above") if long else ("above", "below")
    if found.setup == "S1":
        return (
            f"Price {fell} into {level}. {crowd.capitalize()} pushed hard there, but"
            f" the next candle did not go {lower}: {other} took over and price closed"
            f" back {back} the level. The {crowd} who were late are now on the wrong"
            " side."
        )
    if found.setup == "S2":
        return (
            f"Price went {below} {level}, where many stops usually sit, and closed back"
            f" {back} it in the same candle. The move {below} the level did not hold."
        )
    return (
        f"Price {fell} to {level} on heavy volume, mostly from {crowd}, yet the candle"
        f" stayed small and held the level. Someone absorbed what the {crowd} sent."
    )


def words(
    found: Found,
    plan: Plan,
    timeframe: str,
    parts: Mapping[str, Mapping[str, Any]],
    unavailable: Sequence[str] = (),
) -> dict[str, Any]:
    long = plan.side == "LONG"
    level = LEVEL_NAMES[real_name(found.level_name, plan.side)]
    wait = duration(int(T["entry_candles"]), timeframe)
    hold = duration(int(T["hold_candles"]), timeframe)
    above, under = ("above", "below") if long else ("below", "above")
    extreme = "low" if long else "high"
    if plan.target_name == rules_v2.TARGET_NAME:
        target_text = (
            f"{number(plan.target)}, rule C: {plan.reward_to_risk:.2f} times the risk"
            " (how far past signals of this setup and timeframe usually went),"
            " before costs"
        )
    else:
        target = LEVEL_NAMES[real_name(plan.target_name, plan.side)]
        target_text = (
            f"{number(plan.target)}, {target}"
            f" ({plan.reward_to_risk:.1f} times the risk, before costs)"
        )
    return {
        "what_is_happening": _happened(found, long, level),
        "entry": f"Only if price reaches {number(plan.entry)}, {above} the setup",
        "stop": f"{number(plan.stop)}, {under} the setup's {extreme}"
        f" ({plan.stop_share * 100:.1f}% away)",
        "target": target_text,
        "cancelled_if": f"a {timeframe} candle closes {under}"
        f" {number(plan.cancel_price)} before entry, price touches the stop first,"
        f" or {wait} pass without entry",
        "time_exit": f"closed after {hold} if neither stop nor target is reached",
        "levels_not_available": [
            f"{LEVEL_NAMES[name]} could not be computed, so it was not considered"
            for name in unavailable
        ],
        "not_full_marks": [
            part["reason"] for part in parts.values() if part["points"] < part["max"]
        ],
    }


def _bar(bar: Bar) -> dict[str, str]:
    raw = asdict(bar)
    return {
        "open_time": iso(raw.pop("open_time")),
        **{name: number(value) for name, value in raw.items()},
        "delta": number(bar.delta),
        "delta_share": rounded(bar.delta_share),
    }


def build(
    *,
    coin: str,
    timeframe: str,
    closed_at: datetime,
    created_at: datetime,
    found: Found,
    plan: Plan,
    parts: Mapping[str, Mapping[str, Any]],
    bars: Sequence[Bar],
    levels: Mapping[str, Decimal],
    trends: Mapping[str, str],
    tick: Decimal,
    sources: Mapping[str, Any],
    rules_version: str = rules.RULES_VERSION,
) -> dict[str, Any]:
    """``bars`` and ``levels`` in real prices; ``found`` may be mirrored.
    A v1 document is exactly as before; a v2 one also carries its target rule
    and the two notes."""
    sign = 1 if plan.side == "LONG" else -1
    first_minute = created_at.replace(second=0, microsecond=0)
    if first_minute < created_at:
        first_minute += MINUTE
    move = abs(plan.target - plan.entry) / plan.entry
    by_rule_c = plan.target_name == rules_v2.TARGET_NAME
    if by_rule_c != (rules_version == rules_v2.VERSION):
        raise ValueError("the plan's target does not match the rules version")
    made: dict[str, Any] = {
        "signal_id": signal_id(
            found.setup, coin, timeframe, plan.side, closed_at, rules_version
        ),
        "label": LABEL,
        "rules_version": rules_version,
        "rules_sha256": VERSIONS[rules_version],
        "setup": found.setup,
        "setup_name": rules.SETUPS[found.setup],
        "coin": coin,
        "market": "usdm",
        "timeframe": timeframe,
        "side": plan.side,
        "candle_close_time": iso(closed_at),
        "created_at": iso(created_at),
        "track_from": iso(first_minute),
        "expires_at": iso(closed_at + int(T["entry_candles"]) * STEP[timeframe]),
        "level": {
            "name": real_name(found.level_name, plan.side),
            "price": number(sign * found.level),
        },
        "plan": {
            "entry": number(plan.entry),
            "stop": number(plan.stop),
            "target": number(plan.target),
            "target_level": plan.target_name
            if by_rule_c
            else real_name(plan.target_name, plan.side),
            "reward_to_risk": rounded(plan.reward_to_risk, 2),
            "stop_percent": rounded(plan.stop_share * 100),
            "target_percent": rounded(move * 100),
            "levels_in_the_way": [
                {"name": real_name(name, plan.side), "price": number(price)}
                for name, price in plan.in_the_way
            ],
            "cancel_price": number(plan.cancel_price),
            "entry_candles": int(T["entry_candles"]),
            "hold_candles": int(T["hold_candles"]),
        },
        "costs": {
            "round_trip_percent": rounded(plan.round_trip * 100),
            "share_of_risk_percent": rounded(plan.cost_share * 100, 2),
            "limit_percent": rounded(T["cost_share_max"] * 100),
            "assumed": coin == "XAUUSDT",
            "funding_included": False,
        },
        "strength": rules.strength(parts),
        "levels_not_available": rules.absent(levels),
        "words": words(found, plan, timeframe, parts, rules.absent(levels)),
        "inputs": {
            "candles": [_bar(bar) for bar in bars],
            "atr": number(found.atr),
            "base_volume": number(found.base_volume),
            "levels": {name: number(price) for name, price in sorted(levels.items())},
            "trends": dict(trends),
            "price_tick": number(tick),
            **sources,
        },
    }
    if by_rule_c:
        made["target_note"] = rules_v2.COMFORT_NOTE
        made["break_even_note"] = rules_v2.BREAK_EVEN_NOTE
        made["plan"]["target_rule"] = {
            "rule": "C",
            "d": rules_v2.D_TEXT[f"{found.setup} {timeframe}"],
            "percentile": rules_v2.RULES["target_percentile"],
            "targets_freeze_sha256": rules_v2.TARGETS_FREEZE_SHA256,
        }
    return made


def track_plan(document: Mapping[str, Any]) -> Track:
    plan = document["plan"]
    return Track(
        document["side"],
        document["timeframe"],
        parse(document["candle_close_time"]),
        parse(document["track_from"]),
        Decimal(plan["entry"]),
        Decimal(plan["stop"]),
        Decimal(plan["target"]),
        Decimal(plan["cancel_price"]),
        Decimal(document["costs"]["round_trip_percent"]) / 100,
    )


def sizing(document: Mapping[str, Any], account: Decimal, risk: Decimal) -> dict:
    """``size = risk amount / (stop % + round-trip cost %)``."""
    plan, costs = document["plan"], document["costs"]
    entry = Decimal(plan["entry"])
    stop = abs(entry - Decimal(plan["stop"])) / entry
    gain = abs(Decimal(plan["target"]) - entry) / entry
    cost = Decimal(costs["round_trip_percent"]) / 100
    amount = account * risk / 100
    size = amount / (stop + cost)
    return {
        "formula": "position size = risk amount / (stop % + round-trip cost %)",
        "stop_percent": rounded(stop * 100),
        "round_trip_cost_percent": rounded(cost * 100),
        "target_percent": rounded(gain * 100),
        "account_size": number(account),
        "risk_percent": number(risk),
        "risk_amount": rounded(amount, 2),
        "position_size_usdt": rounded(size, 2),
        "position_size_coin": rounded(size / entry, 8),
        "loss_if_stopped": rounded(-size * (stop + cost), 2),
        "win_if_target": rounded(size * (gain - cost), 2),
        "position_to_account": rounded(size / account, 2),
        # Always from the planned entry: the real one can be a little worse.
        "loss_at_stop_usdt": loss_at_stop(
            size, stop, 1 if document["side"] == "LONG" else -1, cost / 2, about=True
        ),
        "left_out": ["funding while held", "a price gap through the stop"],
        "note": "The platform never places orders.",
    }
