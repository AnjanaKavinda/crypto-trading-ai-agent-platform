"""``futures-level-failed-aggression-v1``, step 1 only: counts.

Research only; there is no order path. The rules are the approved text of
``claude-question:level-failed-aggression-prereg`` (comment 7775103326 on
#516) with ``owner-answer:level-failed-aggression-prereg`` (comment
7775417004): the baseline of section 4 step 2 is the owner's, with the two
marked clarifications (a minute with no trade counts as zero; a weekday is
Monday to Friday in UTC, holidays included). This module builds section 10
and the descriptive counts of section 14. It computes **no return, no
outcome and no cost**, and adds no trial-ledger row.

**Data (already on the owner's PC, nothing is fetched).** BTCUSDT and ETHUSDT:
the validated 1m klines of the sweep study (``sweep-fetch``) and the Track A
per-minute footprints. Development is 2022-01-01..2023-12-31; footprints from
2021-12-21 are read for levels and the baseline only. **No footprint or kline
dated 2024-01-01 or later is read** (``footprint_day`` refuses, as does the
footprint reader and the kline loader).

**Levels (section 2), per coin and UTC day D, from D-1 and earlier.**
- Profile: D-1's traded base volume (footprint rows, buys + sells) in price
  bins; bin width = the largest 1, 2 or 5 x 10^k <= 0.05 % of D-1's close.
- POC: the midpoint of the bin with the most volume (the lower on a tie).
- Value area: from the POC bin, add the larger neighbouring bin (the upper on
  a tie) until >= 70 % of the volume is inside; VAH / VAL are its edges.
- Naked prior POC: among the POCs of D-2..D-10, those no 1m bar has touched
  (low <= POC <= high) from the day after their own through D-1; the one
  nearest D's open (the more recent day on a tie). At most one.
- PDH / PDL: D-1's highest high and lowest low (1m klines).
- Merging: in the order PDH, PDL, VAH, VAL, POC, naked POC, a level within
  0.1 % of one already kept is dropped (the kept one keeps its type).

**Window (section 3).** 13:30-16:30 UTC, Monday to Friday. The touch bar and
the entry bar must both open inside it.

**Trigger (section 4; short at L from below, longs mirror).** OHLC comes from
the 1m klines; value, delta and price rows from the footprint minute.
1. Touch: bar m opens below L and its high is >= L (only the first touch of
   each level per day; see "Two readings" below).
2. Aggression: bar m's buy value >= 3 x baseline and (buy - sell) / total
   >= +0.30. Baseline: the median one-minute total value of the window of the
   previous 5 weekdays (900 bars; an empty minute is zero).
3. P*: the row of bar m with the largest buy volume (the higher on a tie).
   The close must be beyond the whole row: below its lower edge (short),
   above its upper edge (long, largest sell volume, the lower row on a tie).
4. Failure: the first bar c of m+1..m+3 that closes beyond P* with its own
   delta against the aggression; void if a bar from m+1 to c trades more than
   0.05 % beyond bar m's extreme.
Entry would be the open of bar c+1.

**Section 5, only as far as an entry needs it.** Stop = the extreme of bars
m..c plus 0.1 x ATR14 (1h), never closer to the entry than 0.5 x ATR14; that
distance is R. A trade needs a level of the day's set beyond the entry, in
the trade's direction, between 1R and 4R away; otherwise there is no trade.
One open position per coin; at most 2 trades per coin per day. A position's
length is an outcome, so two bounds are counted with none: ``entries_max``
(only the 2-a-day limit) and ``entries`` (the lower bound: every position
held the full 6 hours). The go/no-go uses ``entries``.

**B0 (section 7), events only.** The same touch, then a bar of m+1..m+3 that
closes beyond bar m's open; no volume or delta.

**Two readings of "the first touch of each level per day".** The primary one
is the literal one: the first touch since 00:00 UTC, counted only if it falls
in the window (a level touched earlier in the day is used up). The report
also gives the counts when only window bars are looked at, for information,
and says whether the two agree on the go/no-go.

**Fail closed.** A day is skipped (and counted) when D-1's footprint has a
GAP minute or no volume, or when a baseline minute is a GAP. A GAP footprint
minute in a trigger makes that touch unknown (counted, never an entry).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from trading_platform_api.research import sweep_reclaim as sw

STUDY_ID = "futures-level-failed-aggression-v1"
STEP = "count-check (step 1): counts only, no returns, no outcomes"
LABEL = "RESEARCH - event counts only (step 1); no returns, no outcomes, no costs"
PREREG = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7775103326"
)
OWNER_ANSWER = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7775417004"
)
COINS = ("BTCUSDT", "ETHUSDT")
FOOTPRINTS_FROM = date(2021, 12, 21)
DEV_START = date(2022, 1, 1)
DEV_END = date(2023, 12, 31)
SEALED_FROM = date(2024, 1, 1)
YEARS = ("2022", "2023")
SCALE = sw.SCALE  # prices as integer units of 1e-8
MINUTE_MS = 60_000
DAY_MINUTES = 1440

BIN_FRACTION = Decimal("0.0005")  # 0.05 % of D-1's close
VALUE_AREA_PERCENT = 70
NAKED_DAYS = range(2, 11)  # D-2 .. D-10
MERGE_PER_MILLE = 1  # 0.1 %
LEVEL_TYPES = ("PDH", "PDL", "VAH", "VAL", "POC", "NPOC")  # the merging order
WINDOW = range(13 * 60 + 30, 16 * 60 + 30)  # minutes of the day, 13:30-16:30
BASELINE_WEEKDAYS = 5
AGGRESSION_MULTIPLE = 3
DELTA_PERCENT = 30
FAILURE_BARS = 3
CONTINUATION_BPS = 5  # void: more than 0.05 % beyond bar m's extreme
STOP_BUFFER_ATR = Decimal("0.1")
MIN_STOP_ATR = Decimal("0.5")
TARGET_R = (Decimal(1), Decimal(4))
HOLD_MINUTES = 6 * 60
MAX_TRADES_A_DAY = 2
IMBALANCE_FILL_MINUTES = 30
MIN_ENTRIES_A_YEAR = 100
MIN_DATES_A_YEAR = 60
SIDES = ("long", "short")
READINGS = ("first_touch_of_day", "first_touch_in_window")
STAGES = (
    "touches",
    "footprint_gap",
    "aggression_bars",
    "failures",
    "entry_after_window",
    "no_atr",
    "no_target",
    "candidates",
    "entries_max",
    "entries",
    "b0_events",
    "b0_candidates",
    "b0_entries",
)


class LfaError(RuntimeError):
    """The counts cannot be stated honestly: fail closed, nothing is written."""


class Prints(Protocol):
    """The Track A footprint reader (``sweep_reclaim.Footprints``)."""

    def day(
        self, symbol: str, moment: int
    ) -> tuple[Decimal, dict[int, dict[str, Any]]]: ...


def _ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp() * 1000)


def footprint_day(
    prints: Prints, symbol: str, day: date
) -> tuple[int, list[dict[str, Any]]]:
    """One day's footprint: the row size (scaled) and its 1440 minute lines.
    The guard: a day from 2024-01-01 on, or before 2021-12-21, is refused
    before anything is opened."""
    if day >= SEALED_FROM:
        raise LfaError(f"{day} is in the holdout (2024-01-01 on): no footprint is read")
    if day < FOOTPRINTS_FROM:
        raise LfaError(f"{day} is before {FOOTPRINTS_FROM}: not part of this study")
    start = _ms(day)
    row, lines = prints.day(symbol, start)
    try:
        ordered = [lines[start + i * MINUTE_MS] for i in range(DAY_MINUTES)]
    except KeyError:
        raise LfaError(f"{symbol} {day}: the footprint has a missing minute") from None
    return _scaled(row), ordered


def _scaled(value: Decimal | str) -> int:
    scaled = Decimal(value) * SCALE
    if scaled != scaled.to_integral_value():
        raise LfaError(f"{value} has more than 8 decimals")
    return int(scaled)


# ---- section 2: levels ------------------------------------------------------


def bin_width(close: int) -> int:
    """The largest 1, 2 or 5 x 10^k that is <= 0.05 % of ``close`` (scaled)."""
    limit = Decimal(close) * BIN_FRACTION
    best = 0
    power = 1
    while power <= limit:
        for digit in (1, 2, 5):
            if digit * power <= limit:
                best = digit * power
        power *= 10
    if best == 0:
        raise LfaError("the close is too small for a price bin")
    return best


def value_area(volumes: dict[int, Decimal]) -> tuple[int, int, int]:
    """(POC bin, lowest bin, highest bin of the 70 % value area) from volume
    by bin index. POC: the most volume, the lower bin on a tie. The area grows
    by the larger neighbouring bin, the upper on a tie; an empty bin between
    traded ones is a neighbour with no volume."""
    if not volumes or any(volume < 0 for volume in volumes.values()):
        raise LfaError("a profile needs volume")
    total = sum(volumes.values(), Decimal(0))
    if total <= 0:
        raise LfaError("a profile needs volume")
    poc = min(volumes, key=lambda index: (-volumes[index], index))
    bottom, top = min(volumes), max(volumes)
    low = high = poc
    inside = volumes[poc]
    while 100 * inside < VALUE_AREA_PERCENT * total and (low > bottom or high < top):
        above = volumes.get(high + 1, Decimal(0)) if high < top else None
        below = volumes.get(low - 1, Decimal(0)) if low > bottom else None
        if below is None or (above is not None and above >= below):
            assert above is not None
            high += 1
            inside += above
        else:
            low -= 1
            inside += below
    return poc, low, high


@dataclass(frozen=True)
class Profile:
    """A day's profile levels as scaled prices."""

    poc: int
    vah: int
    val: int
    width: int


def day_profile(
    row: int, lines: Sequence[dict[str, Any]], close: int
) -> Profile | None:
    """The day's POC and value area from its footprint, or ``None`` when a
    minute is a GAP or nothing traded (the day's levels are then unknown)."""
    width = bin_width(close)
    if width % row:
        raise LfaError(f"the bin width {width} is not a multiple of the row {row}")
    volumes: dict[int, Decimal] = {}
    for line in lines:
        if line["status"] != "OK":
            return None
        for price, buy, sell, *_rest in line["rows"]:
            index = _scaled(price) // width
            volumes[index] = (
                volumes.get(index, Decimal(0)) + Decimal(buy) + Decimal(sell)
            )
    if not volumes or sum(volumes.values(), Decimal(0)) <= 0:
        return None
    poc, low, high = value_area(volumes)
    return Profile(poc * width + width // 2, (high + 1) * width, low * width, width)


def naked_poc(
    pocs: Sequence[tuple[int, int]],
    minutes: sw.Minutes,
    day_index: int,
    day_open: int,
) -> int | None:
    """The naked prior POC for the day that starts at minute ``day_index``.
    ``pocs`` holds (days back, POC) for D-2..D-10. A POC is naked when no 1m
    bar from the day after its own through D-1 has low <= POC <= high."""
    best: tuple[int, int, int] | None = None
    for back, poc in pocs:
        start = day_index - (back - 1) * DAY_MINUTES
        if start < 0:
            continue
        touched = any(
            minutes.low[i] <= poc <= minutes.high[i] for i in range(start, day_index)
        )
        key = (abs(poc - day_open), back, poc)
        if not touched and (best is None or key < best):
            best = key
    return None if best is None else best[2]


def merge_levels(levels: Sequence[tuple[str, int]]) -> list[tuple[str, int]]:
    """Keep levels in the given order; drop one within 0.1 % of a kept one."""
    kept: list[tuple[str, int]] = []
    for kind, price in levels:
        if all(
            1000 * abs(price - other) > MERGE_PER_MILLE * other for _, other in kept
        ):
            kept.append((kind, price))
    return kept


# ---- sections 3 and 4: window, baseline, trigger ----------------------------


def is_window_day(day: date) -> bool:
    """Monday to Friday in UTC; holidays are not excluded."""
    return day.weekday() < 5


def flow(line: dict[str, Any]) -> tuple[Decimal, Decimal] | None:
    """(buy value, sell value) of a footprint minute; ``None`` for a GAP."""
    if line["status"] != "OK":
        return None
    return Decimal(line["buy"]["quote"]), Decimal(line["sell"]["quote"])


def window_totals(lines: Sequence[dict[str, Any]]) -> list[Decimal] | None:
    """The 180 one-minute total values of a day's window (an empty minute is
    zero); ``None`` when a window minute is a GAP."""
    totals: list[Decimal] = []
    for minute in WINDOW:
        values = flow(lines[minute])
        if values is None:
            return None
        totals.append(values[0] + values[1])
    return totals


def baseline(previous: Sequence[list[Decimal] | None]) -> Decimal | None:
    """The median of the 900 window minutes of the previous 5 weekdays;
    ``None`` unless all five are there without a GAP."""
    if len(previous) != BASELINE_WEEKDAYS or any(day is None for day in previous):
        return None
    values = sorted(value for day in previous if day is not None for value in day)
    middle = len(values) // 2
    return (values[middle - 1] + values[middle]) / 2


def first_touches(
    minutes: sw.Minutes,
    day_index: int,
    levels: Sequence[tuple[str, int]],
    *,
    whole_day: bool,
) -> list[tuple[int, str, int, str]]:
    """Per level, its first touch as (minute index, level type, price, side),
    in time order, kept only when the touch bar is in the window. A touch
    from below (open < L <= high) is a short setup, from above (open > L >=
    low) a long one. ``whole_day``: look from 00:00 (a level touched before
    the window is used up); otherwise only at window bars."""
    assert minutes.open is not None
    first = 0 if whole_day else WINDOW.start
    found: list[tuple[int, str, int, str]] = []
    for kind, price in levels:
        for minute in range(first, WINDOW.stop):
            i = day_index + minute
            opened = minutes.open[i]
            if opened < price <= minutes.high[i]:
                side = "short"
            elif opened > price >= minutes.low[i]:
                side = "long"
            else:
                continue
            if minute in WINDOW:
                found.append((i, kind, price, side))
            break
    return sorted(found)


def big_trade_price(line: dict[str, Any], row: int, side: str) -> int | None:
    """P* as the price the close must be beyond: short, the lower edge of the
    row with the largest buy volume (the higher row on a tie); long, the upper
    edge of the row with the largest sell volume (the lower row on a tie)."""
    best: tuple[Decimal, int] | None = None
    for price, buy, sell, *_rest in line["rows"]:
        scaled = _scaled(price)
        key = (Decimal(buy), scaled) if side == "short" else (Decimal(sell), -scaled)
        if key[0] > 0 and (best is None or key > best):
            best = key
    if best is None:
        return None
    return best[1] if side == "short" else -best[1] + row


def has_target(
    side: str,
    entry: int,
    extreme: int,
    atr: Decimal,
    levels: Sequence[tuple[str, int]],
) -> bool:
    """Section 5's "a target between 1R and 4R exists". ``extreme`` is the
    highest high (short) or lowest low (long) of bars m..c; ``atr`` is ATR14
    (1h) in price units. R = the stop's distance from the entry."""
    buffer = STOP_BUFFER_ATR * atr * SCALE
    floor = MIN_STOP_ATR * atr * SCALE
    if side == "short":
        risk = max(Decimal(extreme) + buffer, Decimal(entry) + floor) - entry
        distances = [entry - price for _, price in levels if price < entry]
    else:
        risk = entry - min(Decimal(extreme) - buffer, Decimal(entry) - floor)
        distances = [price - entry for _, price in levels if price > entry]
    if risk <= 0:
        return False
    return any(
        TARGET_R[0] * risk <= distance <= TARGET_R[1] * risk for distance in distances
    )


def idea_trigger(
    minutes: sw.Minutes,
    lines: Sequence[dict[str, Any]],
    day_index: int,
    m: int,
    side: str,
    base: Decimal,
    row: int,
) -> tuple[str, int | None]:
    """Steps 2-4 for a touch at minute index ``m``. Returns the stage reached
    ("footprint_gap", "touch" = no aggression, "aggression" = no failure,
    "failure") and, for a failure, the index of bar c."""
    values = flow(lines[m - day_index])
    if values is None:
        return "footprint_gap", None
    buy, sell = values
    total = buy + sell
    signed = buy - sell if side == "short" else sell - buy
    into = buy if side == "short" else sell
    if (
        total <= 0
        or into < AGGRESSION_MULTIPLE * base
        or 100 * signed < DELTA_PERCENT * total
    ):
        return "touch", None
    p_star = big_trade_price(lines[m - day_index], row, side)
    if p_star is None:
        return "touch", None
    for c in range(m + 1, m + 1 + FAILURE_BARS):
        if c - day_index >= DAY_MINUTES:
            break
        if side == "short":
            void = minutes.high[c] * 10_000 > minutes.high[m] * (
                10_000 + CONTINUATION_BPS
            )
            beyond = minutes.close[c] < p_star
        else:
            void = minutes.low[c] * 10_000 < minutes.low[m] * (
                10_000 - CONTINUATION_BPS
            )
            beyond = minutes.close[c] > p_star
        if void:
            break
        own = flow(lines[c - day_index])
        if own is None:
            return "footprint_gap", None
        flipped = own[0] < own[1] if side == "short" else own[0] > own[1]
        if beyond and flipped:
            return "failure", c
    return "aggression", None


def b0_trigger(minutes: sw.Minutes, day_index: int, m: int, side: str) -> int | None:
    """B0: the first bar of m+1..m+3 that closes beyond bar m's open."""
    assert minutes.open is not None
    for c in range(m + 1, m + 1 + FAILURE_BARS):
        if c - day_index >= DAY_MINUTES:
            return None
        if side == "short" and minutes.close[c] < minutes.open[m]:
            return c
        if side == "long" and minutes.close[c] > minutes.open[m]:
            return c
    return None


def apply_limits(candidates: Sequence[int], *, hold: bool) -> list[int]:
    """Entry minute indexes taken, per coin, in time order: at most 2 a day
    and, with ``hold``, none while an earlier position is open, every
    position held the full 6 hours (the lower bound)."""
    taken: list[int] = []
    free_at = -1
    for index in sorted(candidates):
        today = sum(
            1 for other in taken if other // DAY_MINUTES == index // DAY_MINUTES
        )
        if today >= MAX_TRADES_A_DAY or (hold and index < free_at):
            continue
        taken.append(index)
        free_at = index + HOLD_MINUTES
    return taken


# ---- section 14: imbalances (descriptive) -----------------------------------


def imbalances(minutes: sw.Minutes, day_index: int) -> list[tuple[str, bool]]:
    """(direction, filled) for each three-bar imbalance wholly inside the
    window: up when bar 3's low is above bar 1's high; filled when a bar in
    the 30 minutes after bar 3 trades back to bar 1's high. Down mirrors."""
    found: list[tuple[str, bool]] = []
    for minute in range(WINDOW.start, WINDOW.stop - 2):
        one, three = day_index + minute, day_index + minute + 2
        later = range(three + 1, min(three + 1 + IMBALANCE_FILL_MINUTES, len(minutes)))
        if minutes.low[three] > minutes.high[one]:
            edge = minutes.high[one]
            found.append(("up", any(minutes.low[i] <= edge for i in later)))
        elif minutes.high[three] < minutes.low[one]:
            edge = minutes.low[one]
            found.append(("down", any(minutes.high[i] >= edge for i in later)))
    return found


# ---- section 10: the counter ------------------------------------------------


def _cells() -> dict[str, Any]:
    return {
        side: {
            kind: {**dict.fromkeys(STAGES, 0), "dates": set()} for kind in LEVEL_TYPES
        }
        for side in SIDES
    }


def count_coin(
    symbol: str,
    minutes: sw.Minutes,
    prints: Prints,
    first_day: date = FOOTPRINTS_FROM,
    last_day: date = DEV_END,
) -> dict[str, Any]:
    """One coin's counts for both readings, one pass over its days."""
    if minutes.open is None:
        raise LfaError("the 1m klines carry no open price")
    if last_day >= SEALED_FROM or first_day < FOOTPRINTS_FROM:
        raise LfaError("the days asked for are outside 2021-12-21..2023-12-31")
    atrs = sw.hourly_atr(minutes)
    years = {str(year) for year in range(first_day.year, last_day.year + 1)} | set(
        YEARS
    )
    table = {r: {year: _cells() for year in sorted(years)} for r in READINGS}
    levels_marked = {year: dict.fromkeys(LEVEL_TYPES, 0) for year in sorted(years)}
    days = {
        year: {"window_days": 0, "skipped_profile_gap": 0, "skipped_baseline_gap": 0}
        for year in sorted(years)
    }
    gaps = {year: {"up": [0, 0], "down": [0, 0]} for year in sorted(years)}
    entry_dates: dict[str, dict[str, set[str]]] = {
        r: {year: set() for year in sorted(years)} for r in READINGS
    }
    profiles: dict[date, Profile | None] = {}
    totals: list[list[Decimal] | None] = []  # the window days so far, in order
    pending: dict[str, dict[str, list[tuple[int, str, str, str]]]] = {
        r: {"idea": [], "b0": []} for r in READINGS
    }
    day = first_day
    while day <= last_day:
        index = (_ms(day) - minutes.start) // MINUTE_MS
        if index < 0 or index + DAY_MINUTES > len(minutes):
            raise LfaError(f"{symbol} {day}: the 1m klines do not cover the day")
        row, lines = footprint_day(prints, symbol, day)
        year = str(day.year)
        counted = day >= DEV_START and is_window_day(day)
        previous = profiles.get(day - timedelta(days=1))
        base = baseline(totals[-BASELINE_WEEKDAYS:])
        if counted:
            days[year]["window_days"] += 1
            for direction, filled in imbalances(minutes, index):
                gaps[year][direction][0] += 1
                gaps[year][direction][1] += filled
        if counted and (index < DAY_MINUTES or previous is None):
            days[year]["skipped_profile_gap"] += 1
        elif counted and base is None:
            days[year]["skipped_baseline_gap"] += 1
        elif counted:
            assert previous is not None and base is not None
            before = range(index - DAY_MINUTES, index)
            pocs = [
                (back, found.poc)
                for back in NAKED_DAYS
                if (found := profiles.get(day - timedelta(days=back))) is not None
            ]
            naked = naked_poc(pocs, minutes, index, minutes.open[index])
            levels = merge_levels(
                [
                    ("PDH", max(minutes.high[i] for i in before)),
                    ("PDL", min(minutes.low[i] for i in before)),
                    ("VAH", previous.vah),
                    ("VAL", previous.val),
                    ("POC", previous.poc),
                    *([("NPOC", naked)] if naked is not None else []),
                ]
            )
            for kind, _price in levels:
                levels_marked[year][kind] += 1
            for reading in READINGS:
                touches = first_touches(
                    minutes, index, levels, whole_day=reading == READINGS[0]
                )
                for m, kind, _price, side in touches:
                    cell = table[reading][year][side][kind]
                    cell["touches"] += 1

                    def tradeable(
                        c: int,
                        prefix: str,
                        m: int = m,
                        side: str = side,
                        cell: dict[str, Any] = cell,
                    ) -> bool:
                        entry = c + 1
                        if entry - index not in WINDOW:
                            cell["entry_after_window"] += prefix == ""
                            return False
                        atr = sw.atr_at(atrs, minutes, minutes.time(entry))
                        if atr is None:
                            cell["no_atr"] += prefix == ""
                            return False
                        span = range(m, c + 1)
                        extreme = (
                            max(minutes.high[i] for i in span)
                            if side == "short"
                            else min(minutes.low[i] for i in span)
                        )
                        assert minutes.open is not None
                        if not has_target(
                            side, minutes.open[entry], extreme, atr, levels
                        ):
                            cell["no_target"] += prefix == ""
                            return False
                        return True

                    stage, c = idea_trigger(minutes, lines, index, m, side, base, row)
                    if stage == "footprint_gap":
                        cell["footprint_gap"] += 1
                    if stage in ("aggression", "failure"):
                        cell["aggression_bars"] += 1
                    if stage == "failure" and c is not None:
                        cell["failures"] += 1
                        if tradeable(c, ""):
                            cell["candidates"] += 1
                            pending[reading]["idea"].append((c + 1, year, side, kind))
                    c0 = b0_trigger(minutes, index, m, side)
                    if c0 is not None and c0 + 1 - index in WINDOW:
                        cell["b0_events"] += 1
                        if tradeable(c0, "b0"):
                            cell["b0_candidates"] += 1
                            pending[reading]["b0"].append((c0 + 1, year, side, kind))
        profiles[day] = day_profile(row, lines, minutes.close[index + DAY_MINUTES - 1])
        profiles.pop(day - timedelta(days=NAKED_DAYS.stop), None)
        if is_window_day(day):
            totals.append(window_totals(lines))
            del totals[:-BASELINE_WEEKDAYS]
        day += timedelta(days=1)
    for reading in READINGS:
        for name, items in pending[reading].items():
            where = {entry: (year, side, kind) for entry, year, side, kind in items}
            for hold, stage in ((False, "entries_max"), (True, "entries")):
                if name == "b0" and not hold:
                    continue
                for entry in apply_limits(list(where), hold=hold):
                    year, side, kind = where[entry]
                    cell = table[reading][year][side][kind]
                    cell[stage if name == "idea" else "b0_entries"] += 1
                    if name == "idea" and hold:
                        stamp = datetime.fromtimestamp(minutes.time(entry) / 1000, UTC)
                        cell["dates"].add(stamp.date().isoformat())
                        entry_dates[reading][year].add(stamp.date().isoformat())
    return {
        "table": table,
        "levels_marked": levels_marked,
        "days": days,
        "imbalances": gaps,
        "entry_dates": entry_dates,
    }


def go_no_go(coins: dict[str, dict[str, Any]], reading: str) -> dict[str, Any]:
    """At least 100 entries (the lower bound) in each of 2022 and 2023, both
    coins together, and at least 60 distinct entry dates in each year."""
    by_year: dict[str, Any] = {}
    for year in YEARS:
        entries = sum(
            cell["entries"]
            for coin in coins.values()
            for sides in coin["table"][reading][year].values()
            for cell in sides.values()
        )
        dates = set().union(
            *(coin["entry_dates"][reading][year] for coin in coins.values())
        )
        by_year[year] = {
            "entries": entries,
            "distinct_entry_dates": len(dates),
            "met": entries >= MIN_ENTRIES_A_YEAR and len(dates) >= MIN_DATES_A_YEAR,
        }
    go = all(block["met"] for block in by_year.values())
    return {"status": "GO" if go else "UNDERPOWERED", "by_year": by_year}


def count(
    minutes: dict[str, sw.Minutes],
    prints: Prints,
    first_day: date = FOOTPRINTS_FROM,
    last_day: date = DEV_END,
) -> dict[str, Any]:
    """The step-1 counts document (without provenance)."""
    coins = {
        symbol: count_coin(symbol, data, prints, first_day, last_day)
        for symbol, data in minutes.items()
    }
    decisions = {reading: go_no_go(coins, reading) for reading in READINGS}
    for coin in coins.values():
        for reading in READINGS:
            for year, sides in coin["table"][reading].items():
                coin["entry_dates"][reading][year] = len(
                    coin["entry_dates"][reading][year]
                )
                for cells in sides.values():
                    for cell in cells.values():
                        cell["distinct_entry_dates"] = len(cell.pop("dates"))
        for block in coin["imbalances"].values():
            for direction, (found, filled) in list(block.items()):
                block[direction] = {
                    "count": found,
                    "filled": filled,
                    "fill_rate_percent": (
                        str((Decimal(100 * filled) / found).quantize(Decimal("0.01")))
                        if found
                        else None
                    ),
                }
    primary = decisions[READINGS[0]]
    return {
        "label": LABEL,
        "study": STUDY_ID,
        "step": STEP,
        "evidence": False,
        "returns_computed": False,
        "holdout_read": False,
        "sources": {"pre_registration": PREREG, "owner_answer": OWNER_ANSWER},
        "development": [DEV_START.isoformat(), DEV_END.isoformat()],
        "footprints_from": FOOTPRINTS_FROM.isoformat(),
        "go_no_go": {
            "status": primary["status"],
            "judged_on": f"{READINGS[0]}, entries = the lower bound (6-hour hold)",
            "readings_agree": primary["status"] == decisions[READINGS[1]]["status"],
            **decisions,
        },
        "parameters": {
            "bin_fraction": str(BIN_FRACTION),
            "value_area_percent": VALUE_AREA_PERCENT,
            "naked_poc_days_back": [NAKED_DAYS.start, NAKED_DAYS.stop - 1],
            "merge_within_percent": "0.1",
            "window_utc": "13:30-16:30, Monday to Friday",
            "baseline": "median total value of the window minutes of the previous "
            "5 weekdays (900 bars; an empty minute is zero)",
            "aggression_multiple": AGGRESSION_MULTIPLE,
            "delta_percent": DELTA_PERCENT,
            "failure_bars": FAILURE_BARS,
            "continuation_void_percent": "0.05",
            "stop": "extreme of bars m..c + 0.1 x ATR14(1h), at least 0.5 x ATR14",
            "target_r": [str(TARGET_R[0]), str(TARGET_R[1])],
            "lower_bound_hold_minutes": HOLD_MINUTES,
            "max_trades_a_day": MAX_TRADES_A_DAY,
            "min_entries_a_year": MIN_ENTRIES_A_YEAR,
            "min_entry_dates_a_year": MIN_DATES_A_YEAR,
        },
        "coins": coins,
    }


def _sum(
    coins: dict[str, Any],
    reading: str,
    year: str,
    stage: str,
    side: str | None = None,
    kind: str | None = None,
    coin: str | None = None,
) -> int:
    return sum(
        cell[stage]
        for symbol, data in coins.items()
        if coin in (None, symbol)
        for s, cells in data["table"][reading][year].items()
        if side in (None, s)
        for k, cell in cells.items()
        if kind in (None, k)
    )


def markdown(document: dict[str, Any], digest: str) -> str:
    coins = document["coins"]
    decision = document["go_no_go"]
    shown = (
        "touches",
        "footprint_gap",
        "aggression_bars",
        "failures",
        "no_target",
        "entries_max",
        "entries",
        "b0_events",
        "b0_entries",
    )
    lines = [
        f"# {STUDY_ID}: {STEP}",
        "",
        f"{LABEL}. JSON sha256 `{digest}`, code commit `{document['code_commit']}`.",
        "",
        f"**Go/no-go: {decision['status']}** (at least {MIN_ENTRIES_A_YEAR} entries and "
        f"{MIN_DATES_A_YEAR} distinct entry dates in each of 2022 and 2023, both coins; "
        "entries = the lower bound, every position held the full 6 hours).",
        "",
        '| Reading of "first touch per day" | Year | Entries | Distinct entry dates | Met |',
        "|---|---|---:|---:|---|",
    ]
    for reading in READINGS:
        for year, block in decision[reading]["by_year"].items():
            lines.append(
                f"| {reading} | {year} | {block['entries']} | "
                f"{block['distinct_entry_dates']} | {'yes' if block['met'] else 'NO'} |"
            )
    lines += [
        "",
        f"Judged on `{READINGS[0]}` (the first touch since 00:00 UTC). The other "
        "reading looks only at window bars and is shown for information; the two "
        + (
            "agree."
            if decision["readings_agree"]
            else "**disagree: the owner decides.**"
        ),
    ]
    header = "| Coin | Year | Side | Level | " + " | ".join(shown) + " | entry dates |"
    rule = "|---|---|---|---|" + "---:|" * (len(shown) + 1)
    for reading in READINGS:
        lines += ["", f"**Counts, {reading}**", "", header, rule]
        for symbol, data in coins.items():
            for year in YEARS:
                for side in SIDES:
                    for kind in LEVEL_TYPES:
                        cell = data["table"][reading][year][side][kind]
                        if not any(cell[stage] for stage in STAGES):
                            continue
                        lines.append(
                            f"| {symbol} | {year} | {side} | {kind} | "
                            + " | ".join(str(cell[stage]) for stage in shown)
                            + f" | {cell['distinct_entry_dates']} |"
                        )
        for year in YEARS:
            lines.append(
                f"| both | {year} | both | all | "
                + " | ".join(str(_sum(coins, reading, year, stage)) for stage in shown)
                + f" | {decision[reading]['by_year'][year]['distinct_entry_dates']} |"
            )
    lines += [
        "",
        "`entries_max` = only the 2-a-day limit; `entries` = also no entry while a "
        "position could still be open (6 hours). `no_target` = no level between 1R "
        "and 4R, so no trade. `footprint_gap` = a GAP minute in the trigger (unknown).",
        "",
        "**Levels marked** (after merging; window days only)",
        "",
        "| Coin | Year | Window days | Skipped (profile GAP / baseline GAP) | "
        + " | ".join(LEVEL_TYPES)
        + " |",
        "|---|---|---:|---|" + "---:|" * len(LEVEL_TYPES),
    ]
    for symbol, data in coins.items():
        for year in YEARS:
            info = data["days"][year]
            lines.append(
                f"| {symbol} | {year} | {info['window_days']} | "
                f"{info['skipped_profile_gap']} / {info['skipped_baseline_gap']} | "
                + " | ".join(
                    str(data["levels_marked"][year][kind]) for kind in LEVEL_TYPES
                )
                + " |"
            )
    lines += [
        "",
        "**Imbalance-fill rate (section 14, descriptive only; no trade uses it)**",
        "",
        "| Coin | Year | Direction | Imbalances | Filled within 30 min | Fill rate % |",
        "|---|---|---|---:|---:|---:|",
    ]
    for symbol, data in coins.items():
        for year in YEARS:
            for direction, block in data["imbalances"][year].items():
                lines.append(
                    f"| {symbol} | {year} | {direction} | {block['count']} | "
                    f"{block['filled']} | {block['fill_rate_percent'] or '–'} |"
                )
    lines += [
        "",
        "No return, outcome or cost was computed; no 2024+ data was read.",
        "",
    ]
    return "\n".join(lines)


def write_counts(
    out: Path,
    document: dict[str, Any],
    *,
    code_commit: str,
    klines_manifest_sha256: str,
    footprint_manifest_sha256: str,
) -> tuple[Path, str]:
    document = {
        **document,
        "code_commit": code_commit,
        "inputs": {
            "klines_manifest_sha256": klines_manifest_sha256,
            "footprint_manifest_sha256": footprint_manifest_sha256,
        },
    }
    text = json.dumps(document, indent=2, sort_keys=True) + "\n"
    digest = hashlib.sha256(text.encode()).hexdigest()
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"lfa-counts-{digest[:16]}.json"
    path.write_text(text, encoding="utf-8", newline="\n")
    path.with_suffix(".md").write_text(
        markdown(document, digest), encoding="utf-8", newline="\n"
    )
    return path, digest
