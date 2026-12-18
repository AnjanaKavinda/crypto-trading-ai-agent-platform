"""Practice signals v1: every threshold and the pure rules (no I/O).

Implements ``docs/research/practice-signals-v1.md``; a test compares its
threshold table with ``RULES``. Setups are written once, for a long: a short is
evaluated on the mirrored prices (``Bar.mirrored``), so both sides follow the
same rules exactly.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_FLOOR, Decimal
from typing import Any

from trading_platform_api.recorder.symbols import decimal_row
from trading_platform_api.research.event_calendar import EventCalendar
from trading_platform_api.research.indicators import ema

RULES_VERSION = "practice-signals-v1"
RULES: dict[str, str] = {
    "timeframes": "15m, 1h, 4h",
    "late_minutes": "10",
    "atr_candles": "14",
    "volume_candles": "20",
    "history_candles": "200",
    "trend_candles": "500",
    "row_fraction": "0.0002",
    "value_area": "0.70",
    "hours48_candles": "192",
    "touch_atr": "0.10",
    "pierce_atr": "0.5",
    "s1_delta_share": "0.20",
    "s1_volume": "1.5",
    "s2_depth_atr": "1.0",
    "s3_volume": "2.0",
    "s3_delta_share": "0.10",
    "s3_range_atr": "0.75",
    "stop_buffer_atr": "0.10",
    "cancel_atr": "0.10",
    "target_min_r": "1.5",
    "target_max_r": "5",
    "entry_candles": "4",
    "hold_candles": "24",
    "cost_share_max": "0.10",
    "cost_share_point": "0.05",
    "fee_side": "0.0005",
    "slippage_side_major": "0.0003",
    "slippage_side_other": "0.0005",
    "confluence_atr": "0.25",
    "s1_strong_delta_share": "0.30",
    "s1_strong_volume": "2.0",
    "s1_flip_delta_share": "0.10",
    "s2_strong_volume": "1.5",
    "s2_strong_delta_share": "0.05",
    "s3_strong_volume": "3.0",
    "s3_strong_delta_share": "0.20",
    "ema_fast": "20",
    "ema_slow": "50",
    "event_hours": "12",
    "stars_by_points": "7:5, 6:4, 5:3, 4:2",
    "judge_from": "30",
    "watch_atr_1h": "1.0",
    "watch_per_coin": "2",
}
RULES_SHA256 = hashlib.sha256(
    json.dumps(RULES, sort_keys=True, separators=(",", ":")).encode()
).hexdigest()
_TEXT = {"timeframes", "stars_by_points"}
T = {name: Decimal(value) for name, value in RULES.items() if name not in _TEXT}
TIMEFRAMES = tuple(RULES["timeframes"].split(", "))
STARS = {
    int(points): int(stars)
    for points, stars in (p.split(":") for p in RULES["stars_by_points"].split(", "))
}
MAX_POINTS = {"level": 2, "order_flow": 2, "trend": 1, "costs": 1, "event_risk": 1}

MAJORS = ("BTCUSDT", "ETHUSDT")
COINS = (
    *MAJORS,
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "DOGEUSDT",
    "ADAUSDT",
    "LINKUSDT",
    "AVAXUSDT",
    "XAUUSDT",
)
SETUPS = {
    "S1": "Failed selling/buying at a level",
    "S2": "Sweep and reclaim",
    "S3": "Absorption (from candle volume)",
}
LABEL = "Practice — not validated"

MINUTE = timedelta(minutes=1)
STEP = {
    "1m": MINUTE,
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
    "4h": timedelta(hours=4),
    "1d": timedelta(days=1),
}
DAY_LEVELS = (
    "prior_day_poc",
    "prior_day_val",
    "prior_day_vah",
    "prior_day_low",
    "prior_day_high",
)
# The levels that can trigger a setup, and so the ones the watching list shows.
WATCHED_LEVELS = (*DAY_LEVELS, "hours48_high", "hours48_low")
LEVEL_NAMES = {
    "prior_day_high": "yesterday's high",
    "prior_day_low": "yesterday's low",
    "prior_day_poc": "yesterday's busiest price (POC)",
    "prior_day_vah": "the top of yesterday's value area (VAH)",
    "prior_day_val": "the bottom of yesterday's value area (VAL)",
    "hours48_high": "the 48-hour high",
    "hours48_low": "the 48-hour low",
    "prior_week_high": "last week's high",
    "prior_week_low": "last week's low",
    "prior_week_poc": "last week's busiest price (POC)",
    "prior_week_vah": "the top of last week's value area (VAH)",
    "prior_week_val": "the bottom of last week's value area (VAL)",
}


class PracticeDataError(ValueError):
    """The inputs cannot be used: the coin and timeframe is not evaluated."""


@dataclass(frozen=True, slots=True)
class Bar:
    """One closed candle. ``delta`` = taker buys minus taker sells."""

    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    taker_buy: Decimal

    @property
    def delta(self) -> Decimal:
        return 2 * self.taker_buy - self.volume

    @property
    def delta_share(self) -> Decimal:
        return self.delta / self.volume if self.volume else Decimal(0)

    def mirrored(self) -> Bar:
        """Upside down: highs become lows and buying becomes selling."""
        return Bar(
            self.open_time,
            -self.open,
            -self.low,
            -self.high,
            -self.close,
            self.volume,
            self.volume - self.taker_buy,
        )


def check_bars(bars: Sequence[Bar], timeframe: str) -> None:
    """Complete, in order and possible; otherwise refused."""
    step = STEP[timeframe]
    for index, bar in enumerate(bars):
        if index and bar.open_time - bars[index - 1].open_time != step:
            raise PracticeDataError(f"{timeframe} candles have a gap")
        if (
            not 0 < bar.low <= min(bar.open, bar.close)
            or not max(bar.open, bar.close) <= bar.high
            or not 0 <= bar.taker_buy <= bar.volume
        ):
            raise PracticeDataError(f"a {timeframe} candle is not possible")


# ---- levels ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Profile:
    high: Decimal
    low: Decimal
    poc: Decimal
    vah: Decimal
    val: Decimal


def volume_profile(bars: Sequence[Bar]) -> Profile:
    """High, low, POC and the 70 % value area of a whole period."""
    if not bars:
        raise PracticeDataError("no candles for a volume profile")
    row = decimal_row(bars[-1].close)
    volumes: dict[int, Decimal] = {}
    for bar in bars:
        first, last = int(bar.low // row), int(bar.high // row)
        part = bar.volume / (last - first + 1)
        for index in range(first, last + 1):
            volumes[index] = volumes.get(index, Decimal(0)) + part
    total = sum(volumes.values(), Decimal(0))
    if total <= 0:
        raise PracticeDataError("no volume in the profile period")
    poc = min(volumes, key=lambda index: (-volumes[index], index))
    bottom = top = poc
    held = volumes[poc]
    lowest, highest = min(volumes), max(volumes)
    while held < T["value_area"] * total and (bottom > lowest or top < highest):
        below = volumes.get(bottom - 1, Decimal(0)) if bottom > lowest else None
        above = volumes.get(top + 1, Decimal(0)) if top < highest else None
        if below is None or (above is not None and above >= below):
            top += 1
            held += above or Decimal(0)
        else:
            bottom -= 1
            held += below
    return Profile(
        max(bar.high for bar in bars),
        min(bar.low for bar in bars),
        (poc + Decimal("0.5")) * row,
        (top + 1) * row,
        bottom * row,
    )


def levels_from(
    day: Profile | None, week: Profile | None, hours48: Sequence[Bar] | None
) -> dict[str, Decimal]:
    """Every level that can be computed. One that cannot is simply absent: it is
    then no trigger, no second level and no target."""
    named = {}
    for prefix, profile in (("prior_day", day), ("prior_week", week)):
        for part in ("high", "low", "poc", "vah", "val"):
            if profile is not None:
                named[f"{prefix}_{part}"] = getattr(profile, part)
    if hours48 is not None:
        if len(hours48) != T["hours48_candles"]:
            raise PracticeDataError("the 48-hour window is not complete")
        named["hours48_high"] = max(bar.high for bar in hours48)
        named["hours48_low"] = min(bar.low for bar in hours48)
    return named


def absent(levels: Mapping[str, Decimal]) -> list[str]:
    return [name for name in LEVEL_NAMES if name not in levels]


def prior_day(moment: datetime) -> datetime:
    start = moment.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return start - timedelta(days=1)


def prior_week(moment: datetime) -> datetime:
    """The Monday 00:00 UTC that starts the week before ``moment``'s."""
    today = prior_day(moment) + timedelta(days=1)
    return today - timedelta(days=today.weekday() + 7)


# ---- setups ------------------------------------------------------------------------


def atr_before(bars: Sequence[Bar], end: int) -> Decimal:
    """Wilder's ATR of the candles before index ``end``."""
    period = int(T["atr_candles"])
    if end < period + 1:
        raise PracticeDataError("too little history for the ATR")
    ranges = [
        max(
            bar.high - bar.low,
            abs(bar.high - previous.close),
            abs(bar.low - previous.close),
        )
        for previous, bar in zip(bars[: end - 1], bars[1:end], strict=True)
    ]
    value = sum(ranges[:period], Decimal(0)) / period
    for item in ranges[period:]:
        value = (value * (period - 1) + item) / period
    return value


@dataclass(frozen=True, slots=True)
class Found:
    """A setup that fits, in the (possibly mirrored) long view."""

    setup: str
    level_name: str
    level: Decimal
    high: Decimal
    low: Decimal
    atr: Decimal
    base_volume: Decimal
    bars: tuple[Bar, ...]
    flow: tuple[tuple[bool, str], tuple[bool, str]]


def _share(value: Decimal) -> str:
    return f"{value * 100:.0f}%"


def _times(value: Decimal, base: Decimal) -> str:
    return f"{value / base:.1f}x"


def setup_start(setup: str, count: int) -> int:
    """Index of the setup candle (S1: the aggression candle)."""
    return count - (2 if setup == "S1" else 1)


def find(
    setup: str, bars: Sequence[Bar], levels: Mapping[str, Decimal]
) -> Found | None:
    """The long version of ``setup`` ending on the last bar, or None."""
    at = setup_start(setup, len(bars))
    volumes = int(T["volume_candles"])
    if at < volumes + 1:
        raise PracticeDataError("too little history for the base volume")
    atr = atr_before(bars, at)
    base = sum((b.volume for b in bars[at - volumes : at]), Decimal(0)) / volumes
    if atr <= 0 or base <= 0:
        raise PracticeDataError("no range or volume in the history")
    before, bar = bars[at - 1], bars[at]
    names = ("prior_day_low", "hours48_low") if setup == "S2" else DAY_LEVELS
    fitting = [
        name
        for name in names
        if name in levels
        and before.close > levels[name]
        and _fits(setup, bars, at, levels[name], atr)
    ]
    if not fitting or not _volume_and_delta(setup, bar, base):
        return None
    name = min(fitting, key=lambda n: (abs(levels[n] - bar.low), names.index(n)))
    used = tuple(bars[at:])
    return Found(
        setup,
        name,
        levels[name],
        max(b.high for b in used),
        min(b.low for b in used),
        atr,
        base,
        used,
        _flow(setup, used, base),
    )


def _fits(
    setup: str, bars: Sequence[Bar], at: int, level: Decimal, atr: Decimal
) -> bool:
    bar = bars[at]
    if setup == "S2":
        return (
            bar.low < level < bar.close and level - bar.low <= T["s2_depth_atr"] * atr
        )
    touched = level - T["pierce_atr"] * atr <= bar.low <= level + T["touch_atr"] * atr
    if setup == "S3":
        small = bar.high - bar.low <= T["s3_range_atr"] * atr
        return touched and small and bar.close >= level
    after = bars[at + 1]
    return (
        touched
        and after.low >= bar.low
        and after.close > level
        and 2 * after.close > bar.high + bar.low
        and after.delta > 0
    ) and bar.volume > 0


def _volume_and_delta(setup: str, bar: Bar, base: Decimal) -> bool:
    if setup == "S1":
        return (
            bar.delta_share <= -T["s1_delta_share"]
            and bar.volume >= T["s1_volume"] * base
        )
    if setup == "S3":
        return (
            bar.delta_share <= -T["s3_delta_share"]
            and bar.volume >= T["s3_volume"] * base
        )
    return True


def _flow(
    setup: str, used: Sequence[Bar], base: Decimal
) -> tuple[tuple[bool, str], tuple[bool, str]]:
    """The two order-flow points: (given, the measured facts)."""
    bar, size = used[0], _times(used[0].volume, base)
    share = bar.delta_share
    if setup == "S1":
        flip = used[1].delta_share
        return (
            (
                share <= -T["s1_strong_delta_share"]
                and bar.volume >= T["s1_strong_volume"] * base,
                f"aggression {_share(abs(share))} one-sided on {size} normal volume",
            ),
            (
                flip >= T["s1_flip_delta_share"],
                f"next candle turned {_share(flip)} the other way",
            ),
        )
    if setup == "S2":
        return (
            (
                bar.volume >= T["s2_strong_volume"] * base,
                f"sweep candle on {size} normal volume",
            ),
            (
                share >= T["s2_strong_delta_share"],
                f"order flow in the candle {_share(share)} in the signal's direction",
            ),
        )
    return (
        (
            bar.volume >= T["s3_strong_volume"] * base,
            f"absorbed on {size} normal volume",
        ),
        (
            share <= -T["s3_strong_delta_share"],
            f"{_share(abs(share))} one-sided pressure did not move price",
        ),
    )


# ---- plan and costs ------------------------------------------------------------------


def round_trip(coin: str) -> Decimal:
    slippage = "slippage_side_major" if coin in MAJORS else "slippage_side_other"
    return 2 * (T["fee_side"] + T[slippage])


@dataclass(frozen=True, slots=True)
class Plan:
    side: str  # LONG or SHORT
    entry: Decimal
    stop: Decimal
    target: Decimal
    target_name: str
    in_the_way: tuple[tuple[str, Decimal], ...]
    cancel_price: Decimal
    reward_to_risk: Decimal
    stop_share: Decimal  # of the entry price
    round_trip: Decimal
    cost_share: Decimal  # of the risk


def make_plan(
    coin: str,
    side: str,
    found: Found,
    levels: Mapping[str, Decimal],
    tick: Decimal,
) -> Plan | str:
    """The plan, or why there is no signal. ``levels`` in the same view as ``found``."""
    sign = 1 if side == "LONG" else -1
    entry = found.high

    def down(price: Decimal) -> Decimal:
        """Away from entry, to a tick."""
        return (price / tick).to_integral_value(ROUND_FLOOR) * tick

    stop = down(found.low - T["stop_buffer_atr"] * found.atr)
    cancel = down(found.level - T["cancel_atr"] * found.atr)
    risk = entry - stop
    if tick <= 0 or risk <= 0 or sign * stop <= 0:
        raise PracticeDataError("the stop is not below the entry")
    cost = round_trip(coin)
    stop_share = risk / abs(entry)
    if cost > T["cost_share_max"] * stop_share:
        return "COST_OVER_LIMIT"
    above = sorted(
        (price, name)
        for name, price in levels.items()
        if price > entry and sign * price > 0
    )
    near = [(p, n) for p, n in above if p - entry < T["target_min_r"] * risk]
    far = [
        (p, n)
        for p, n in above
        if T["target_min_r"] * risk <= p - entry <= T["target_max_r"] * risk
    ]
    if not far:
        return "NO_TARGET_LEVEL"
    target, target_name = far[0]
    # A target is never placed beyond its level.
    target = down(target)
    if target - entry < T["target_min_r"] * risk:
        return "NO_TARGET_LEVEL"
    return Plan(
        side,
        sign * entry,
        sign * stop,
        sign * target,
        target_name,
        tuple((name, sign * price) for price, name in near),
        sign * cancel,
        (target - entry) / risk,
        stop_share,
        cost,
        cost / stop_share,
    )


def mirror_levels(levels: Mapping[str, Decimal]) -> dict[str, Decimal]:
    """Prices turned upside down, each high swapped with its low."""
    swap = {"high": "low", "low": "high", "vah": "val", "val": "vah", "poc": "poc"}
    result = {}
    for name, price in levels.items():
        prefix, _, part = name.rpartition("_")
        result[f"{prefix}_{swap[part]}"] = -price
    return result


def real_name(name: str, side: str) -> str:
    """A mirrored level's own name."""
    if side == "LONG":
        return name
    return next(iter(mirror_levels({name: Decimal(1)})))


# ---- watching list (display only) --------------------------------------------------


@dataclass(frozen=True, slots=True)
class Watched:
    """A level near the price that has not triggered anything. Not a signal."""

    level_name: str
    level: Decimal
    price: Decimal
    atr: Decimal

    @property
    def distance(self) -> Decimal:
        return abs(self.price - self.level)


def near_levels(
    price: Decimal, atr: Decimal, levels: Mapping[str, Decimal]
) -> list[Watched]:
    """Trigger levels within 1.0 x the 1h ATR of ``price``, nearest first."""
    if atr <= 0:
        raise PracticeDataError("no range in the 1h history")
    found = [
        Watched(name, levels[name], price, atr)
        for name in WATCHED_LEVELS
        if name in levels and abs(price - levels[name]) <= T["watch_atr_1h"] * atr
    ]
    return sorted(found, key=lambda w: (w.distance, WATCHED_LEVELS.index(w.level_name)))


# ---- strength ------------------------------------------------------------------------


def trend(bars: Sequence[Bar]) -> str:
    """UP, DOWN, FLAT or UNKNOWN from EMA20, EMA50 and the last close."""
    closes = [bar.close for bar in bars]
    fast = ema(closes, int(T["ema_fast"]))[-1] if closes else None
    slow = ema(closes, int(T["ema_slow"]))[-1] if closes else None
    if fast is None or slow is None:
        return "UNKNOWN"
    if closes[-1] > slow and fast > slow:
        return "UP"
    if closes[-1] < slow and fast < slow:
        return "DOWN"
    return "FLAT"


def _part(points: int, name: str, reason: str) -> dict[str, Any]:
    return {"points": points, "max": MAX_POINTS[name], "reason": reason}


def level_part(
    found: Found, side: str, levels: Mapping[str, Decimal]
) -> dict[str, Any]:
    near = [
        name
        for name, price in levels.items()
        if name.startswith("prior_week_")
        and price != found.level
        and abs(price - found.level) <= T["confluence_atr"] * found.atr
    ]
    own = LEVEL_NAMES[real_name(found.level_name, side)]
    if not near:
        return _part(1, "level", f"At {own}; no weekly level close by")
    second = min(near, key=lambda name: (abs(levels[name] - found.level), name))
    also = LEVEL_NAMES[real_name(second, side)]
    return _part(2, "level", f"At {own}, also {also}")


def trend_part(side: str, four_hour: str, daily: str) -> dict[str, Any]:
    with_it, against = ("UP", "DOWN") if side == "LONG" else ("DOWN", "UP")
    words = f"4h trend {four_hour.lower()}, 1D trend {daily.lower()}"
    if "UNKNOWN" in (four_hour, daily):
        return _part(0, "trend", f"{words}: too little history")
    if four_hour != with_it:
        ending = (
            "trading against it" if four_hour == against else "no 4h trend to follow"
        )
        return _part(0, "trend", f"{words}: {ending}")
    if daily == against:
        return _part(0, "trend", f"{words}: the daily trend points the other way")
    return _part(1, "trend", f"{words}: in the signal's direction")


def cost_part(plan: Plan) -> dict[str, Any]:
    return _part(
        int(plan.cost_share <= T["cost_share_point"]),
        "costs",
        f"Stop {plan.stop_share * 100:.1f}% away: costs {plan.cost_share * 100:.1f}%"
        " of the risk (point: at most 5%; no signal above 10%)",
    )


def event_part(calendar: EventCalendar | None, at: datetime) -> dict[str, Any]:
    window = timedelta(hours=int(T["event_hours"]))
    if (
        calendar is None
        or not calendar.covers(at)
        or at + window > calendar.coverage_end
    ):
        return _part(0, "event_risk", "The event calendar does not cover these hours")
    events = calendar.high_impact_within(at, window)
    if events:
        first = events[0]
        when = first.scheduled_utc.strftime("%Y-%m-%d %H:%M UTC")
        return _part(0, "event_risk", f"High-impact event ahead: {first.name}, {when}")
    return _part(1, "event_risk", "No high-impact event in the next 12 h")


def flow_part(found: Found) -> dict[str, Any]:
    points = sum(given for given, _ in found.flow)
    facts = "; ".join(text for _, text in found.flow)
    return _part(points, "order_flow", facts[0].upper() + facts[1:])


def stars(points: int) -> int:
    return STARS.get(points, 1 if points < min(STARS) else max(STARS.values()))


def strength(parts: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    if set(parts) != set(MAX_POINTS):
        raise PracticeDataError("strength needs its five parts")
    points = sum(int(part["points"]) for part in parts.values())
    return {
        "stars": stars(points),
        "points": points,
        "max_points": sum(MAX_POINTS.values()),
        "parts": {name: dict(parts[name]) for name in MAX_POINTS},
        "meaning": "Stars count quality checks. They are not a win chance.",
    }


# ---- outcome -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Event:
    """A state change at a minute's open time."""

    state: str  # TRIGGERED, CANCELLED or CLOSED
    at: datetime
    reason: str
    price: Decimal | None = None
    gross_r: Decimal | None = None
    net_r: Decimal | None = None
    missing_minutes: int = 0


@dataclass(frozen=True, slots=True)
class Track:
    """What tracking needs from a stored signal."""

    side: str
    timeframe: str
    closed_at: datetime  # the signal candle's close
    track_from: datetime
    entry: Decimal
    stop: Decimal
    target: Decimal
    cancel_price: Decimal
    round_trip: Decimal


def track(plan: Track, minutes: Iterable[Bar]) -> list[Event]:
    """Every state change the closed 1m candles prove, in order.

    Worse case assumed: a minute touching stop and target is a stop, and in the
    entry minute only the stop can be hit."""
    sign = 1 if plan.side == "LONG" else -1
    step = STEP[plan.timeframe]
    entry, stop, target = sign * plan.entry, sign * plan.stop, sign * plan.target
    cancel, risk = sign * plan.cancel_price, sign * (plan.entry - plan.stop)
    expires = plan.closed_at + int(T["entry_candles"]) * step
    events: list[Event] = []
    fill: Decimal | None = None
    leave_at: datetime | None = None
    expected = plan.track_from
    missing = 0
    last: Bar | None = None

    def closed(at: datetime, reason: str, price: Decimal) -> list[Event]:
        assert fill is not None
        gross = price - fill
        cost = plan.round_trip / 2 * (abs(fill) + abs(price))
        done = Event(
            "CLOSED",
            at,
            reason,
            sign * price,
            gross / risk,
            (gross - cost) / risk,
            missing,
        )
        return [*events, done]

    def through_level(bar: Bar) -> bool:
        return sign * bar.close < cancel

    def candle_of(moment: datetime) -> int:
        return (moment - plan.closed_at) // step

    for raw in minutes:
        if raw.open_time < plan.track_from:
            continue
        if raw.open_time < expected:
            raise PracticeDataError("1m candles are out of order")
        missing += (raw.open_time - expected) // MINUTE
        expected = raw.open_time + MINUTE
        bar = raw if sign == 1 else raw.mirrored()
        at = raw.open_time
        if fill is None:
            # The timeframe candle that ended before this minute (its last
            # minute may not have been published).
            if (
                last is not None
                and candle_of(last.open_time) != candle_of(at)
                and through_level(last)
            ):
                end = plan.closed_at + (candle_of(last.open_time) + 1) * step
                return [Event("CANCELLED", end, "CLOSED_THROUGH_LEVEL")]
            if at >= expires:
                return [Event("CANCELLED", expires, "NOT_ENTERED_IN_TIME")]
            if bar.high >= entry:
                if bar.open >= target:
                    return [Event("CANCELLED", at, "OPENED_BEYOND_TARGET")]
                fill = max(entry, bar.open)
                leave_at = at + int(T["hold_candles"]) * step
                events = [Event("TRIGGERED", at, "ENTRY_REACHED", sign * fill)]
                if bar.low <= stop:
                    return closed(at, "STOP", stop)
            elif bar.low <= stop:
                return [Event("CANCELLED", at, "STOP_TOUCHED_FIRST")]
            last = raw
            continue
        assert leave_at is not None
        if at >= leave_at:
            return closed(at, "TIME_EXIT", bar.open)
        if bar.low <= stop:
            return closed(at, "STOP", min(stop, bar.open))
        if bar.high >= target:
            return closed(at, "TARGET", target)
    if fill is None and last is not None:
        ends = last.open_time + MINUTE
        if (ends - plan.closed_at) % step == timedelta(0) and through_level(last):
            return [Event("CANCELLED", ends, "CLOSED_THROUGH_LEVEL")]
    return events
