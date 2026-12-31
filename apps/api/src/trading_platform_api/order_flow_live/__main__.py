"""``python -m trading_platform_api.order_flow_live``: the container's own command.

Without ``TRADING_PLATFORM_ORDER_FLOW_LIVE=enabled`` and the owner's recorded start it
only waits and says so in ``live/health.json``. It connects to nothing before that.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from trading_platform_api.order_flow_live.clock import ExchangeClock, steady, wall
from trading_platform_api.order_flow_live.feed import PublicRequests, RequestFailed
from trading_platform_api.order_flow_live.log import LiveLog
from trading_platform_api.order_flow_live.program import Program, Rules, read_run

LOGGER = logging.getLogger(__name__)
ENABLE_ENV = "TRADING_PLATFORM_ORDER_FLOW_LIVE"
ROOT = Path("/order-flow-paper-v1")
WAIT_SECONDS = 5


def waiting(log: LiveLog, reason: str, now: int) -> None:
    log.health(
        {
            "state": "WAITING",
            "waiting_for": reason,
            "wall_at": now,
            "updated_at": now,
            "running_since": None,
            "last_message_at": None,
            "clock_difference_ms": None,
            "clock_checked_at": None,
            "coins": {},
            "open_trades": [],
        }
    )


async def serve(
    root: Path,
    rules: Rules,
    *,
    enabled: Callable[[], bool] = lambda: os.environ.get(ENABLE_ENV) == "enabled",
    make_requests: Callable[[], PublicRequests] = PublicRequests,
    connect: Any = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    now: Callable[[], int] = wall,
    running: Callable[[], int] = steady,
) -> None:
    """For ever: wait for a run that is allowed, do it, wait again."""
    done: str | None = None
    fault = 0
    while True:
        run, reason = read_run(root, rules.sha256, now())
        if not enabled():
            run, reason = None, "the switch in the settings"
        if run is not None and run.name == done:
            run, reason = None, "nothing: this run has ended"
        if run is None:
            waiting(LiveLog(root, now), reason, now())
            await sleep(WAIT_SECONDS)
            continue
        requests = make_requests()
        clock = ExchangeClock(requests.server_time, wall=now, steady=running)
        try:
            await clock.check()
            if not clock.known:
                raise RequestFailed("the time is not known")
            await Program(
                root,
                rules,
                run,
                clock=clock,
                requests=requests,
                connect=connect,
                sleep=sleep,
            ).go()
            done, fault = run.name, 0
        except RequestFailed:
            fault += 1
        except Exception as exc:  # noqa: BLE001 - named, then started again
            LOGGER.exception("order_flow_live_failed")
            fault += 1
            log = LiveLog(root, clock.now)
            log.run = run.name
            log.write("failed", reason=type(exc).__name__)
        finally:
            await requests.client.aclose()
        if fault:
            await sleep(min(5 * 2 ** min(fault, 6), 300))


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    from trading_platform_api.order_flow_live.rule_code import RuleCode

    asyncio.run(serve(ROOT, RuleCode()))


if __name__ == "__main__":
    main()
