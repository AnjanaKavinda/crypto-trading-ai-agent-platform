"""Lane R's rule code (``research/flow_paper_*``) as the live program uses it.

The daily check uses the same feed and the same engine. Nothing is decided here: this
only puts the exchange's texts into the engine's own events.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from decimal import Decimal
from typing import Any

from trading_platform_api.order_flow_live.day_files import start_of
from trading_platform_api.order_flow_live.program import RulesOfOneCoin, Run
from trading_platform_api.research.flow_paper_engine import Engine, Settings
from trading_platform_api.research.flow_paper_events import (
    MINUTE,
    TRADES,
    BtcClose,
    Candle4h,
    Clock,
    Event,
    FilledMinute,
    Funding,
    Gap,
    OrderRules,
)
from trading_platform_api.research.flow_paper_feed import Feed, with_candles

# The text the owner approved as rules: order-flow-paper-v1, third issue (#516).
RULES_SHA256 = "fb220cbc55718cc4d2a94fe505028671b33ac3ba549e72f73d265f709b531f8a"  # pragma: allowlist secret
PATIENCE_MS = 5_000


class OneCoin:
    def __init__(self, coin: str, run: Run, state: str | None) -> None:
        if state is None:
            settings = Settings(
                start=start_of(run.first),
                end=start_of(run.until),
                rehearsal=run.mode == "REHEARSAL",
                with_of3=run.of3,
            )
            self.engine = Engine(coin, settings)
        else:
            self.engine = Engine.load(state)
        self.feed = Feed(coin, patience_ms=PATIENCE_MS, resume=self.engine.resume())

    @property
    def fresh(self) -> bool:
        """No minute yet: the lead-in has to come first."""
        return self.engine.clock is None

    @property
    def needs_picture(self) -> bool:
        return self.engine.book.needs_picture

    def message(self, conn: str, msg: Mapping[str, Any]) -> Iterable[Event]:
        return self.feed.message(conn, msg)

    def missed(self, event: Any) -> tuple[int, int] | None:
        if isinstance(event, Gap) and event.stream == TRADES:
            return event.since, event.until
        return None

    def clock_of(self, event: Any) -> int | None:
        return event.at if isinstance(event, Clock) else None

    def refill(
        self, candles: Sequence[Mapping[str, Any]], held: Sequence[Any]
    ) -> Iterable[Event]:
        """The events held back, each lost minute with its candle. Before the very
        first minute of a run the lead-in minutes, which are candles alone."""
        filled = {
            one["start"]: FilledMinute(
                one["start"],
                *(
                    Decimal(one[name])
                    for name in ("high", "low", "close", "quantity", "taker_buy")
                ),
            )
            for one in candles
        }
        if self.fresh:
            first = next(event.at for event in held if isinstance(event, Clock))
            lead = [start for start in sorted(filled) if start < first - MINUTE]
            if lead:  # lost for the engine: only then it takes their candles
                yield Gap(TRADES, lead[0], first - MINUTE - 1, "LEAD_IN")
            for start in lead:
                yield filled[start]
                yield Clock(start + MINUTE)
        yield from with_candles(held, filled)

    def stop(self, at: int) -> None:
        """The owner's stop: the record ends at ``at``. No signal and no entry from
        then on; open trades run on."""
        engine = self.engine
        if at < engine.settings.end:
            engine.settings = replace(engine.settings, end=at)
            engine.rules.end = at

    def take(self, event: Any) -> Iterable[dict[str, Any]]:
        return self.engine.take(event)

    def order_rules(self, day: str, rules: Mapping[str, str]) -> OrderRules:
        """Market orders: of the two lots and smallest quantities the larger one."""
        number = {name: Decimal(value) for name, value in rules.items()}
        return OrderRules(
            day,
            number["tick"],
            max(number["lot"], number["market_lot"]),
            max(number["smallest_quantity"], number["market_smallest_quantity"]),
            number["smallest_order_usdt"],
        )

    def candle_4h(self, candle: Mapping[str, Any]) -> Candle4h:
        high, low, close = (Decimal(candle[name]) for name in ("high", "low", "close"))
        return Candle4h(candle["start"], high, low, close)

    def btc_close(self, day: str, close: str) -> BtcClose:
        return BtcClose(day, Decimal(close))

    def funding(self, payment: Mapping[str, Any]) -> Funding:
        return Funding(
            payment["at"], Decimal(payment["rate"]), Decimal(payment["mark"])
        )

    def wanted(self, now: int) -> Mapping[str, Any]:
        return self.engine.wanted(now)

    def open_trades(self) -> list[dict[str, Any]]:
        return self.engine.open_trades()

    def save(self) -> str:
        return self.engine.save()


class RuleCode:
    sha256 = RULES_SHA256

    def coin(self, coin: str, run: Run, state: str | None) -> RulesOfOneCoin:
        return OneCoin(coin, run, state)
