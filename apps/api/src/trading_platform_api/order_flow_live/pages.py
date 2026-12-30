"""``page`` of one signal for the full signal page (#516): the levels and the event risk
that were known at the signal.

The levels are the practice signals' own, by their own rules, from the exchange's public
candles of whole periods that ended at or before the signal: yesterday (1m), last week
and the 48 hours before the signal's quarter of an hour (15m). Such candles never change,
so asking a little later gives what was known at the signal. No rule of the record reads
them, and the alert does not wait for them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from trading_platform_api.order_flow_live import day_files
from trading_platform_api.order_flow_live.feed import PublicRequests, RequestFailed
from trading_platform_api.practice_signals import rules
from trading_platform_api.practice_signals.document import number
from trading_platform_api.research.event_calendar import calendar_or_none
from trading_platform_api.research.signal_page_fields import event_risk

QUARTER_MS = 900_000
DAY = timedelta(days=1)
NOT_THERE = "CANDLES_MISSING"
Period = tuple[str, str, datetime, datetime]  # coin, interval, from, to


def _ms(moment: datetime) -> int:
    return int(moment.timestamp()) * 1000


def _bars(candles: Sequence[Mapping[str, Any]]) -> list[rules.Bar]:
    names = ("open", "high", "low", "close", "quantity", "taker_buy")
    return [
        rules.Bar(
            datetime.fromtimestamp(one["start"] / 1000, UTC),
            *(Decimal(one[name]) for name in names),
        )
        for one in candles
    ]


def risk(d: int) -> dict[str, Any]:
    moment = datetime.fromtimestamp(d / 1000, UTC)
    return event_risk(calendar_or_none(), moment, looking_back=True)


def page(found: Mapping[str, Decimal], d: int) -> dict[str, Any]:
    return {
        "levels": {
            "values": {name: number(value) for name, value in found.items()},
            "not_known": {
                name: NOT_THERE for name in rules.LEVEL_NAMES if name not in found
            },
        },
        "event_risk": risk(d),
    }


class Levels:
    """Asks for the candles, each whole period once."""

    def __init__(self, requests: PublicRequests) -> None:
        self.requests = requests
        self.held: dict[Period, rules.Profile] = {}

    async def _candles(self, period: Period) -> list[rules.Bar]:
        coin, interval, since, until = period
        step = day_files.MINUTE_MS if interval == "1m" else QUARTER_MS
        return _bars(
            await day_files.candles(
                self.requests, coin, interval, step, _ms(since), _ms(until)
            )
        )

    async def _profile(self, period: Period) -> rules.Profile | None:
        if period not in self.held:
            bars = await self._candles(period)
            try:
                found = rules.volume_profile(bars)  # some milliseconds
            except rules.PracticeDataError:
                return None
            old = period[2] - 2 * timedelta(days=7)
            self.held = {k: v for k, v in self.held.items() if k[2] > old}
            self.held[period] = found
        return self.held[period]

    async def at(self, coin: str, d: int) -> tuple[dict[str, Decimal], bool]:
        """What could be worked out, and whether every candle came."""
        moment = datetime.fromtimestamp((d - d % QUARTER_MS) / 1000, UTC)
        day, week = rules.prior_day(moment), rules.prior_week(moment)
        whole = True
        found: dict[str, Decimal] = {}
        try:
            found |= rules.levels_from(
                await self._profile((coin, "1m", day, day + DAY)), None, None
            )
        except RequestFailed:
            whole = False
        try:
            found |= rules.levels_from(
                None, await self._profile((coin, "15m", week, week + 7 * DAY)), None
            )
        except RequestFailed:
            whole = False
        try:
            hours = (coin, "15m", moment - timedelta(hours=48), moment)
            found |= rules.levels_from(None, None, await self._candles(hours))
        except RequestFailed:
            whole = False
        return found, whole
