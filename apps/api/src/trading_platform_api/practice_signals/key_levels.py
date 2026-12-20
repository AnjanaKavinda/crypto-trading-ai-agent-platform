"""The engine's key levels, for the desk's chart (#516, display only).

``owner-answer:key-levels-overlay``. Nothing is computed or fetched here: the
twelve levels are the ones the practice engine got from its own ``_levels`` after
the last 15m close, kept in memory. Today's forming high, low and POC use the same
``rules.volume_profile`` on today's candles so far; no signal ever reads them.

Fails closed: levels that are not of the current UTC day, or older than two 15m
closes, are not served at all, and a period with missing data gives a reason
instead of a price.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from trading_platform_api.practice_signals import rules
from trading_platform_api.practice_signals.document import iso, number
from trading_platform_api.practice_signals.engine import PracticeEngine

LABEL = "Key levels (signal engine)"
NOTE = (
    "The levels a setup candle that opens at as_of uses. A signal uses those of its"
    " own setup candle's open, so its 48-hour high or low can be an earlier one."
)
FORMING_LABEL = "still forming — information only, never used by signals"
STALE_AFTER = timedelta(minutes=30)  # two 15m closes
BOTH = ("LONG", "SHORT")
PARTS = {
    "high": "high",
    "low": "low",
    "poc": "POC (busiest price)",
    "vah": "VAH (top of the value area)",
    "val": "VAL (bottom of the value area)",
}
GROUPS = {"prior_day": "Prior-day", "hours48": "48-hour", "prior_week": "Prior-week"}
CANDLES = {
    "prior_day": "the 1,440 one-minute candles of the previous UTC day",
    "hours48": "the 192 closed 15-minute candles before as_of",
    "prior_week": "the 672 15-minute candles of the previous UTC week (Monday to"
    " Sunday)",
    "today": "today's one-minute candles up to as_of",
}
HOW = {
    "high": "The highest price of {}.",
    "low": "The lowest price of {}.",
    "poc": "The middle of the price row with the most volume, from {}.",
    "vah": "The top of the price rows around the POC that hold 70% of the volume,"
    " from {}.",
    "val": "The bottom of the price rows around the POC that hold 70% of the volume,"
    " from {}.",
}


def _split(name: str) -> tuple[str, str]:
    group, _, part = name.rpartition("_")
    return group, part


def uses(name: str) -> dict[str, list[dict[str, Any]]]:
    """Which setups use a level, and how (``practice-signals-v1.md`` sections 4 to
    6). A test holds this against the rules themselves."""

    def setups(*names: str, sides: tuple[str, ...] = BOTH) -> list[dict[str, Any]]:
        return [{"setup": setup, "sides": list(sides)} for setup in names]

    trigger = setups("S1", "S3") if name in rules.DAY_LEVELS else []
    if name in ("prior_day_low", "hours48_low"):
        trigger += setups("S2", sides=("LONG",))
    if name in ("prior_day_high", "hours48_high"):
        trigger += setups("S2", sides=("SHORT",))
    return {
        "trigger": sorted(trigger, key=lambda use: use["setup"]),
        "second_level": setups(*rules.SETUPS) if name.startswith("prior_week") else [],
        "target": setups(*rules.SETUPS),
    }


def _periods(as_of: datetime) -> dict[str, tuple[datetime, datetime]]:
    day, week = rules.prior_day(as_of), rules.prior_week(as_of)
    return {
        "prior_day": (day, day + timedelta(days=1)),
        "hours48": (as_of - timedelta(hours=48), as_of),
        "prior_week": (week, week + timedelta(days=7)),
        "today": (day + timedelta(days=1), as_of),
    }


def _about(group: str, part: str, as_of: datetime) -> dict[str, Any]:
    start, end = _periods(as_of)[group]
    return {
        "name": f"{group}_{part}",
        "group": "today_forming" if group == "today" else group,
        "label": f"{GROUPS.get(group, 'Today')} {PARTS[part]}",
        "calculation": HOW[part].format(CANDLES[group]),
        "period": {"start": iso(start), "end": iso(end)},
    }


def _stale(as_of: datetime | None, now: datetime) -> str | None:
    if as_of is None:
        return "NOT_COMPUTED_YET: the engine has not finished a run since it started"
    if rules.prior_day(as_of) != rules.prior_day(now):
        return f"STALE: computed at {iso(as_of)}, before the current UTC day"
    if now - as_of > STALE_AFTER:
        return f"STALE: computed at {iso(as_of)}, more than two 15m closes ago"
    return None


def _forming(engine: PracticeEngine, coin: str, off: str | None) -> dict[str, Any]:
    found = engine.forming
    as_of = None if found is None else found["as_of"]
    reason = off or _stale(as_of, engine.clock())
    profile = None
    if found is not None and reason is None:
        profile = found["coins"].get(coin)
        if profile is None:
            reason = f"MISSING_DATA: {found['failed'].get(coin, 'not read')}"
    levels = []
    if profile is not None and as_of is not None:
        levels = [
            {**_about("today", part, as_of), "price": number(getattr(profile, part))}
            for part in ("high", "low", "poc")
        ]
    return {
        "label": FORMING_LABEL,
        "used_by_signals": False,
        "status": "FORMING" if levels else "UNAVAILABLE",
        "reason": reason,
        "as_of": as_of and iso(as_of),
        "levels": levels,
    }


def _coin(engine: PracticeEngine, coin: str, off: str | None) -> dict[str, Any]:
    found = engine.key_levels
    as_of = None if found is None else found["as_of"]
    reason = off or _stale(as_of, engine.clock())
    known = None
    if found is not None and reason is None:
        known = found["coins"].get(coin)
        if known is None:
            reason = f"MISSING_DATA: {found['failed'].get(coin, 'not read')}"
    levels, left_out = [], []
    if known is not None and as_of is not None:
        for name in rules.LEVEL_NAMES:
            group, part = _split(name)
            about = _about(group, part, as_of)
            if name in known["levels"]:
                levels.append(
                    {
                        **about,
                        "price": number(known["levels"][name]),
                        "used_by": uses(name),
                        "inputs_sha256": known["digests"][f"{group}_sha256"],
                    }
                )
            else:
                why = known["why"].get(group, "not complete")
                left_out.append({**about, "reason": f"MISSING_DATA: {why}"})
    if known is not None and not levels:
        reason = "MISSING_DATA: no period is complete"
    return {
        "coin": coin,
        "status": "CURRENT" if levels else "UNAVAILABLE",
        "reason": reason,
        "levels": levels,
        "left_out": left_out,
        "today_forming": _forming(engine, coin, off),
    }


def key_levels_view(
    engine: PracticeEngine, disabled_reason: str | None, coin: str | None = None
) -> dict[str, Any]:
    found = engine.key_levels
    off = disabled_reason and f"ENGINE_OFF: {disabled_reason}"
    return {
        "label": LABEL,
        "note": NOTE,
        "rules_version": rules.RULES_VERSION,
        "rules_sha256": rules.RULES_SHA256,
        "as_of": found and iso(found["as_of"]),
        "items": [
            _coin(engine, name, off) for name in engine.coins if coin in (None, name)
        ],
    }
