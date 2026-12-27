"""Is gold (R1: ``ema-cross-1d`` on the XAUUSDT perpetual) evaluated up to date?

Only the daily check evaluates gold: the candle-close scheduler refreshes Spot
pairs only, and the R1 entry reads the daily check's validated files (#633).
So gold's latest stored evaluation says when the daily check last ran. When it
is more than 26 hours behind the last daily close (00:00 UTC), the daily check
has not run, and gold and the signal outcomes are not being updated (#516,
found on 2026-12-27: no run since 2026-12-15 and no warning).

Read-only: nothing is evaluated, stored or filled in here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

GOLD_FIELDS: dict[str, tuple[str, ...]] = {
    "strategy_id": ("ema-cross-1d",),
    "symbol": ("XAUUSDT",),
    "market": ("usdm",),
    "timeframe": ("1d",),
}
STALE_AFTER = timedelta(hours=26)
RULE = (
    "Out of date when gold's latest stored evaluation is more than 26 hours "
    "behind the last daily close (00:00 UTC): the daily check has not run."
)


def last_daily_close(now: datetime) -> datetime:
    """The latest 00:00 UTC at or before ``now``."""
    return now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


@dataclass(frozen=True)
class GoldFreshness:
    last_close: datetime | None  # candle close of the latest stored evaluation
    daily_close: datetime  # the last daily close

    @property
    def stale(self) -> bool:
        return (
            self.last_close is None or self.daily_close - self.last_close > STALE_AFTER
        )

    @property
    def last_date(self) -> str:
        """The day the latest evaluation was for, e.g. "2026-12-15"."""
        if self.last_close is None:
            return "never"
        return (self.last_close.astimezone(UTC) - timedelta(days=1)).date().isoformat()

    def label(self) -> str:
        return f"Out of date — gold last evaluated {self.last_date}"

    def text(self) -> str:
        if not self.stale:
            return f"Up to date: gold evaluated for the close of {self.last_date}."
        if self.last_close is None:
            return (
                "Out of date: no stored gold evaluation was found. The daily "
                "check has not run, so S4 is not being tracked."
            )
        return (
            f"Out of date: gold was last evaluated for the day {self.last_date} "
            f"(close {_utc(self.last_close)}). The daily check has not run "
            "since, so S4 and its outcomes are not being updated."
        )

    def view(self) -> dict[str, Any]:
        behind = (
            None
            if self.last_close is None
            else int((self.daily_close - self.last_close).total_seconds() // 3600)
        )
        return {
            "status": "OUT_OF_DATE" if self.stale else "CURRENT",
            "label": self.label() if self.stale else None,
            "last_evaluated_day": None if self.last_close is None else self.last_date,
            "last_evaluated_candle_close": None
            if self.last_close is None
            else self.last_close.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "last_daily_close": self.daily_close.isoformat().replace("+00:00", "Z"),
            "hours_behind": behind,
            "text": self.text(),
            "rule": RULE,
        }

    def alert_detail(self) -> str:
        if self.last_close is None:
            seen = "No stored gold evaluation (XAUUSDT, R1) was found"
        else:
            seen = (
                f"Gold (XAUUSDT, R1) was last evaluated for {self.last_date} "
                f"(close {_utc(self.last_close)})"
            )
        return (
            f"{seen}; the last daily close was {_utc(self.daily_close)}. The "
            "daily check is probably not running: gold and the signal outcomes "
            "are not being updated. Run the daily check on the PC."
        )


async def gold_freshness(signals: Any, now: datetime) -> GoldFreshness:
    """From the signal store's latest gold record (raises if it cannot be read)."""
    record = await signals.latest_matching(GOLD_FIELDS)
    return GoldFreshness(
        None if record is None else record.candle_close_time, last_daily_close(now)
    )
