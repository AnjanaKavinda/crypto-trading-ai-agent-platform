"""What the full signal pages need beside the paper records and gold (#516, the approved
``signal-details-rules``). Read only: every value comes from the code the records and the
practice signals use themselves, and no record, rule or file is changed by it.

- ``at_signals``: for each signal of ``hand-paper-record-v1`` the rule's own values, the
  trend-and-volume mark, costs, levels, event risk and signal strength, from what was known at the
  signal. For a signal that was not taken also the entry and stop "for information";
  never a result.
- ``averages``: EMA20 and EMA50 of a daily series and the next daily close at which they
  would be equal.
- ``finished_positions``: the closed positions of ``vt-ema-paper-record-v1``.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

from trading_platform_api.practice_signals import rules
from trading_platform_api.practice_signals.document import loss_at_stop, number, rounded
from trading_platform_api.research import broad_trades as engine
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import vt_paper_record as vt_record
from trading_platform_api.research.broad_data import (
    PRICE_DIGITS,
    QUARTER,
    Candle,
    Market,
)
from trading_platform_api.research.broad_hand import TRADED, HandTrade, Member, Outcome
from trading_platform_api.research.broad_library import Enter, Say, Signal
from trading_platform_api.research.carry_inputs import MarginSchedule
from trading_platform_api.research.event_calendar import (
    Calendars,
    EventCalendar,
    calendar_at,
)
from trading_platform_api.research.report import StudyError

D = Decimal
DAY = timedelta(days=1)
PRICE_PLACES, VALUE_PLACES, PERCENT_PLACES = 8, 4, 2
FROM_1M = ("prior_day_poc", "prior_day_vah", "prior_day_val")
HOURS = int(rules.T["event_hours"])


# ---- costs and event risk ----------------------------------------------------------------


def costs_a_side(rate: Decimal) -> dict[str, Any]:
    """Fee and slippage as a percent of the position, for in and out."""
    percent = rounded(rate * 100, VALUE_PLACES)
    return {
        "in_percent": percent,
        "out_percent": percent,
        "round_trip_percent": rounded(2 * rate * 100, VALUE_PLACES),
        "funding_included": False,
    }


def event_risk(calendar: EventCalendar | None, at: datetime) -> dict[str, Any]:
    """High-impact events in the 12 hours from ``at``, as practice signals see them."""
    window = timedelta(hours=HOURS)
    found: dict[str, Any] = {
        "status": "NOT_KNOWN",
        "high_impact_ahead": None,
        "hours": HOURS,
        "event": None,
        "reason": "NOT_COVERED",
    }
    if calendar is None:
        return found
    if not calendar.covers(at) or at + window > calendar.coverage_end:
        return found
    events = calendar.high_impact_within(at, window)
    first = events[0] if events else None
    return found | {
        "status": "KNOWN",
        "high_impact_ahead": bool(events),
        "event": first
        and {
            "name": first.name,
            "at": first.scheduled_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "reason": None,
    }


def event_risk_at(calendars: Calendars, at: datetime) -> dict[str, Any]:
    """The same for a past moment, by the calendar that counted then."""
    calendar = calendar_at(calendars, at)
    found = event_risk(calendar, at)
    if calendar is None and calendars:
        found["reason"] = "CALENDAR_NEWER_THAN_SIGNAL"
    return found


# ---- signal strength: the three practice points that fit (form B) --------------------------

NO_LEVEL = "Does not count here: this rule starts at no price level"
NO_FLOW = "Does not count here: the two points are made for S1, S2 and S3 only"
# VT-EMA and gold: no stop, so no risk to compare the costs with, and no level.
NOT_SCORED: dict[str, Any] = {
    "status": "NOT_SCORED",
    "points": None,
    "out_of": None,
    "stars": None,
    "parts": None,
}


def _point(name: str, given: Mapping[str, Any] | None, reason: str) -> dict[str, Any]:
    """``given``: the practice function's own answer. None: not known, so no point."""
    points = 0 if given is None else given["points"]
    state = "NOT_KNOWN" if given is None else "YES" if points else "NO"
    most = rules.MAX_POINTS[name]
    return {"points": points, "max": most, "state": state, "reason": reason}


def _uncounted(name: str, reason: str) -> dict[str, Any]:
    most = rules.MAX_POINTS[name]
    return {"points": 0, "max": most, "state": "DOES_NOT_COUNT", "reason": reason}


def cost_point(coin: str, stop_share: Decimal | None) -> dict[str, Any]:
    """``stop_share``: from the signal's close to the stop, as a part of the close."""
    if stop_share is None:
        return _point("costs", None, "Not known: the stop's distance is not known")
    share = rules.round_trip(coin) / stop_share
    plan = SimpleNamespace(cost_share=share, stop_share=stop_share)
    limit = share > rules.T["cost_share_max"]
    return _point(
        "costs",
        rules.cost_part(cast(rules.Plan, plan)),
        f"Stop {stop_share * 100:.1f}% away: costs {share * 100:.1f}% of the risk"
        " (point: at most 5%)" + (". Practice signals stop at 10%" if limit else ""),
    )


def trend_word(market: Market, coin: str, timeframe: str, now: int) -> str | None:
    """The practice signals' trend from the last closed candles at ``now``, up to 500,
    built from the record's 1h candles. None: one of them is missing."""
    tape = market.tape(coin, timeframe)
    last = tape.index(now)  # the candle that is still open
    places = range(max(0, last - int(rules.T["trend_candles"])), last)
    if not all(tape.held(i) for i in places):
        return None
    zero = D(0)
    bars = []
    for c in map(tape.candle, places):
        at = datetime.fromtimestamp(c.open_ms / 1000, UTC)
        bars.append(rules.Bar(at, c.open, c.high, c.low, c.close, c.volume, zero))
    return rules.trend(bars)


def trend_point(side: int, four_hour: str | None, daily: str | None) -> dict[str, Any]:
    if four_hour is None or daily is None:
        return _point("trend", None, "Not known: a candle is missing")
    if "UNKNOWN" in (four_hour, daily):
        return _point("trend", None, "Not known: too little history")
    given = rules.trend_part("LONG" if side > 0 else "SHORT", four_hour, daily)
    return _point("trend", given, given["reason"])


def event_point(calendars: Calendars, at: datetime) -> dict[str, Any]:
    known = event_risk_at(calendars, at)
    if known["status"] != "KNOWN":
        older = known["reason"] == "CALENDAR_NEWER_THAN_SIGNAL"
        why = (
            "the signal is older than the event calendar"
            if older
            else "the event calendar does not cover these hours"
        )
        return _point("event_risk", None, f"Not known: {why}")
    given = rules.event_part(calendar_at(calendars, at), at)
    return _point("event_risk", given, given["reason"])


def strength(
    costs: dict[str, Any], trend: dict[str, Any], events: dict[str, Any]
) -> dict[str, Any]:
    """A display count of three practice points, each by the practice rule itself. It is
    part of no rule and of no practice star or count."""
    counted = {"costs": costs, "trend": trend, "event_risk": events}
    return {
        "status": "SCORED",
        "points": sum(part["points"] for part in counted.values()),
        "out_of": sum(part["max"] for part in counted.values()),
        "stars": None,
        "parts": {
            "costs": costs,
            "level": _uncounted("level", NO_LEVEL),
            "trend": trend,
            "event_risk": events,
            "order_flow": _uncounted("order_flow", NO_FLOW),
        },
    }


# ---- the paper record's signals ----------------------------------------------------------


def _text(value: Decimal | None, places: int = PRICE_PLACES) -> str | None:
    return None if value is None else rounded(value, places)


def _t1(formula: Any, close: Decimal, before: Decimal | None) -> dict[str, Any]:
    return {
        "ema20": _text(formula.fast.value),
        "ema50": _text(formula.slow.value),
        "atr": _text(formula.atr),
    }


def _r2(formula: Any, close: Decimal, before: Decimal | None) -> dict[str, Any]:
    average = formula.value / formula.volume
    return {
        "day_average": _text(average),
        "atr": _text(formula.atr),
        "distance_in_atr": _text((close - average) / formula.atr, VALUE_PLACES),
        "ema200_slope": _text(formula.slope),
    }


def _t3(formula: Any, close: Decimal, before: Decimal | None) -> dict[str, Any]:
    wide, plus, minus = formula.adx.sums
    return {
        "adx_before": _text(before, VALUE_PLACES),
        "adx": _text(formula.adx.value, VALUE_PLACES),
        "plus_di": _text(100 * plus / wide, VALUE_PLACES),
        "minus_di": _text(100 * minus / wide, VALUE_PLACES),
    }


_VALUES = {"T1": _t1, "R2": _r2, "T3": _t3}
_Seen = dict[tuple[str, int], tuple[Decimal, dict[str, Any]]]


def _watched(signal: Signal, seen: _Seen) -> Signal:
    """The same rule, whose own state is written down at each entry it asks for."""
    formula = cast(Any, signal.formula)
    values = _VALUES[signal.code]

    def candle(self: Any, c: Candle) -> Iterable[Say]:
        adx = getattr(self, "adx", None)
        before = None if adx is None else adx.value
        said = list(formula.candle(self, c) or ())
        if any(isinstance(say, Enter) for say in said):
            seen[self.coin, c.close_ms] = (c.close, values(self, c.close, before))
        return said

    made = type(f"Watched{signal.code}", (formula,), {"candle": candle})
    return replace(signal, formula=made)


class _Bars:
    """The record's stored 15m candles of one coin, by time."""

    def __init__(self, rows: rec.CoinRows) -> None:
        self.rows = rows.quarters
        self.times = [int(row[0]) for row in self.rows]
        self.kept: dict[tuple[datetime, datetime], rules.Profile | None] = {}

    def between(self, start: datetime, end: datetime) -> list[rules.Bar] | None:
        """None unless every candle is there."""
        first, last = rec._ms(start), rec._ms(end)
        rows = self.rows[bisect_left(self.times, first) : bisect_left(self.times, last)]
        if [int(row[0]) for row in rows] != list(range(first, last, QUARTER)):
            return None
        return [
            rules.Bar(
                datetime.fromtimestamp(int(row[0]) / 1000, UTC),
                D(row[1]),
                D(row[2]),
                D(row[3]),
                D(row[4]),
                D(row[5]),
                D(0),  # taker buys: no level uses them
            )
            for row in rows
        ]

    def profile(self, start: datetime, end: datetime) -> rules.Profile | None:
        if (start, end) not in self.kept:
            bars = self.between(start, end)
            try:
                found = None if bars is None else rules.volume_profile(bars)
            except rules.PracticeDataError:
                found = None
            self.kept[start, end] = found
        return self.kept[start, end]


def levels_at(bars: _Bars, now: datetime) -> dict[str, Any]:
    """The practice signals' levels from what was complete at ``now``. Practice makes
    yesterday's profile from 1m candles, which the record does not keep: its high and
    low are the same from 15m candles, the other three are not known."""
    day, week = rules.prior_day(now), rules.prior_week(now)
    found = rules.levels_from(
        bars.profile(day, day + DAY),
        bars.profile(week, week + 7 * DAY),
        bars.between(now - timedelta(hours=48), now),
    )
    values = {k: number(v) for k, v in found.items() if k not in FROM_1M}
    return {
        "values": values,
        "not_known": {
            name: "NEEDS_1M_CANDLES" if name in FROM_1M else "CANDLES_MISSING"
            for name in rules.LEVEL_NAMES
            if name not in values
        },
    }


def _costs(coin: str, distance: Decimal | None) -> dict[str, Any]:
    """Percent of the position, and of ``distance``, the part of it lost at the stop."""
    trip = 2 * engine.cost_a_side(coin)
    counted = engine.STRESS * trip

    def share(cost: Decimal) -> str | None:
        return None if not distance else rounded(cost / distance * 100, PERCENT_PLACES)

    return {
        "round_trip_percent": rounded(trip * 100, VALUE_PLACES),
        "share_of_risk_percent": share(trip),
        "counted_round_trip_percent": rounded(counted * 100, VALUE_PLACES),
        "counted_share_of_risk_percent": share(counted),
        "funding_included": False,
    }


def _costs_usdt(trade: HandTrade | None) -> dict[str, Any] | None:
    """Fee and slippage of a trade that was taken. While it is open the way out is taken
    at the entry price: from the last price it would show how the trade is doing."""
    if trade is None:
        return None
    cost_out = trade.cost_in if trade.is_open else trade.cost_out
    trip = trade.cost_in + cost_out
    return {
        "in": rounded(trade.cost_in, VALUE_PLACES),
        "out": rounded(cost_out, VALUE_PLACES),
        "out_is_about": trade.is_open,
        "round_trip": rounded(trip, VALUE_PLACES),
        "counted_round_trip": rounded(engine.STRESS * trip, VALUE_PLACES),
        "funding_included": False,
    }


def loss_at_stop_usdt(trade: HandTrade, *, about: bool = False) -> dict[str, Any]:
    """From the trade's entry, stop and size and the fixed cost rate alone, so it is the
    same from the entry on and shows nothing of how the trade is doing."""
    rate = engine.cost_a_side(trade.coin)
    share = trade.risk / trade.size
    return loss_at_stop(trade.size, share, trade.side, rate, about=about)


def _stop_distance(
    run: rec.HandRun, member: Member, said: Outcome, close: Decimal
) -> Decimal | None:
    """From the entry to the stop, by the engine's own rule, with ``close`` as entry."""
    atr = run.study.tools.hourly_atr(said.enter.coin, said.now)
    if not atr:
        return None
    entry = cast(engine._Leg, SimpleNamespace(price=close.scaleb(PRICE_DIGITS)))
    found = engine._distance(said.enter, member.column, entry, atr)
    return found.scaleb(-PRICE_DIGITS) if found > 0 else None


def at_signals(
    run: rec.HandRun,
    rows: Mapping[str, rec.CoinRows],
    wanted: Mapping[str, tuple[str, Outcome]],
    calendars: Calendars,
    taken: Iterable[HandTrade],
) -> dict[str, dict[str, Any]]:
    """``page`` of each wanted signal: its name -> (member key, signal). ``taken``: the
    trades as the record shows them, also those that its own stop closed."""
    asked = wanted.values()
    seen: dict[str, _Seen] = {}
    for key in sorted({key for key, _ in asked}):
        member = run.members[key]
        seen[key] = {}
        watched = _watched(member.signal, seen[key])
        engine.listen(run.market, [watched], member.timeframe)
    bars = {coin: _Bars(rows[coin]) for coin in {one.enter.coin for _, one in asked}}
    trades = {(t.member, t.now, t.coin, t.side): t for t in taken}
    trends: dict[tuple[str, int], tuple[str | None, str | None]] = {}
    pages = {}
    for name, (key, one) in wanted.items():
        coin, side = one.enter.coin, one.enter.side
        member, moment = run.members[key], datetime.fromtimestamp(one.now / 1000, UTC)
        close, values = seen[key][coin, one.now]
        trade = trades.get((one.member, one.now, coin, side))
        distance = _stop_distance(run, member, one, close)
        part = None if distance is None else distance / close
        mark = run.marks.get((coin, one.now, side)) if key != "r2-1h" else None
        if (coin, one.now) not in trends:
            trends[coin, one.now] = (
                trend_word(run.market, coin, "4h", one.now),
                trend_word(run.market, coin, "1d", one.now),
            )
        pages[name] = {
            "status": "SHOWN",
            "known_at": rec._iso_ms(one.now),
            "signal_close": number(close),
            "values": values,
            "trend_and_volume": mark
            and {"trend": mark.trend, "volume": mark.volume, "b": mark.b},
            "costs": _costs(coin, part if trade is None else trade.risk / trade.size),
            "costs_usdt": _costs_usdt(trade),
            "levels": levels_at(bars[coin], moment),
            "event_risk": event_risk_at(calendars, moment),
            "strength": strength(
                cost_point(coin, part),
                trend_point(side, *trends[coin, one.now]),
                event_point(calendars, moment),
            ),
            "for_information": None
            if one.what == TRADED
            else {
                "entry_price": number(close),
                "stop_price": None
                if distance is None
                else _text(close - side * distance),
                "stop_distance_percent": None
                if part is None
                else rounded(part * 100, PERCENT_PLACES),
                "entry_basis": "SIGNAL_CLOSE",
            },
        }
    return pages


# ---- the daily averages: VT-EMA and gold --------------------------------------------------


def turning_price(
    fast: Decimal, slow: Decimal, fast_days: int, slow_days: int
) -> Decimal | None:
    """The next daily close at which both averages would be equal, from how
    ``indicators.ema`` takes a new close in. None: no price above zero does it."""
    a, b = D(2) / (fast_days + 1), D(2) / (slow_days + 1)
    price = (slow * (1 - b) - fast * (1 - a)) / (a - b)
    return price if price > 0 else None


NO_AVERAGES: dict[str, Any] = {
    "close_at": None,
    "last_close": None,
    "ema20": None,
    "ema50": None,
    "turning_price": None,
    "turns_when_close_is": None,
}


def averages(
    close_at: datetime,
    close: Decimal,
    fast: Decimal,
    slow: Decimal,
    days: tuple[int, int] = (20, 50),
) -> dict[str, Any]:
    turning = turning_price(fast, slow, *days)
    side = "below" if fast > slow else "above" if fast < slow else None
    return {
        "close_at": close_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "last_close": number(close),
        "ema20": _text(fast),
        "ema50": _text(slow),
        "turning_price": _text(turning) if side else None,
        "turns_when_close_is": side if turning is not None else None,
    }


# ---- VT-EMA -------------------------------------------------------------------------------


def finished_positions(
    coins: Mapping[str, vt_record.CoinData],
    margins: MarginSchedule,
    end: int,
    stopped: bool,
) -> dict[str, list[dict[str, Any]]]:
    """Each coin's closed positions up to ``end``, newest first, from the study's own
    book replayed to the days around each close. A position's result is what the coin
    had made when it was closed, less what it had made when it was opened."""
    p = vt_record.vt.PROTOCOL
    first = vt_record.START_MS
    replays: dict[int, vt_record.vt.VtResult] = {}

    def at(day_end: int) -> vt_record.vt.VtResult:
        if day_end not in replays:
            replays[day_end] = vt_record.replay(coins, margins, day_end)
        return replays[day_end]

    def before_opening(symbol: str, opened: int) -> Decimal:
        """What the coin had made before the position opened at ``opened``: its result
        at that day's end less the new position's own part of it."""
        result = at(vt_record._floor_day(opened) + vt_record.DAY_MS)
        total = result.ledger.pnl.get(symbol, D(0))
        pos = result.open_positions.get(symbol)
        if pos is None or pos.opened_ms != opened:
            raise StudyError("A position closed on the day it was opened.")
        side = 1 if pos.qty > 0 else -1
        out = result.last_closes[symbol] * (1 - side * p.slippage_majors)
        fees = abs(pos.qty) * (out + pos.entry) * p.taker_fee
        return total - (pos.qty * (out - pos.entry) + pos.funding - fees)

    found: dict[str, list[dict[str, Any]]] = {}
    for symbol in coins:
        rows: list[dict[str, Any]] = []
        last = at(end)
        pos = last.open_positions.get(symbol)
        made = last.ledger.pnl.get(symbol, D(0))
        closed_at, price, how = end, last.last_closes.get(symbol), "RECORD_STOPPED"
        if pos is None:
            # ``run_set`` leaves a coin without a position only after a liquidation.
            step = end
            while pos is None and step > first + vt_record.DAY_MS:
                step -= vt_record.DAY_MS
                pos = at(step).open_positions.get(symbol)
            closed_at, price, how = step + vt_record.DAY_MS, None, "LIQUIDATION"
        elif price is not None:
            price *= 1 - (1 if pos.qty > 0 else -1) * p.slippage_majors
        is_open = how == "RECORD_STOPPED" and not stopped
        while pos is not None:
            opened = pos.opened_ms
            base = before_opening(symbol, opened)
            if not is_open:
                rows.append(
                    {
                        "side": "long" if pos.qty > 0 else "short",
                        "opened_at": vt_record.iso(opened),
                        "average_entry_price": _text(pos.entry),
                        "closed_at": vt_record.iso(closed_at),
                        "exit_price": _text(price),
                        "result_usdt": str((made - base).quantize(vt_record.USDT)),
                        "closed_by": how,
                    }
                )
            day = vt_record._floor_day(opened)
            if day <= first:
                break
            entered = at(day + vt_record.DAY_MS).open_positions[symbol]
            is_open, made, closed_at = False, base, opened
            price, how = entered.entry, "DIRECTION_CHANGE"
            pos = at(day).open_positions.get(symbol)
        found[symbol] = rows
    return found
