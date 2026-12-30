"""The computer's clock against the exchange's public time.

The exchange's time is asked every ten minutes. Its difference to the computer's clock
(the middle of the question's journey) corrects every time the program writes. If no
good answer is recent, or the computer's clock has jumped, the time is "not known" until
the next answer: a published signal is then never called timely.

Both clocks of the computer can stand still while it sleeps. That shows only afterwards:
an event of the exchange lies ahead of the time here, or the next answer differs. Then
the time was wrong at some moment since the last good answer, and nothing that rests on
that answer counts as timely (``Program.clock_wrong``).
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

EVERY_MS = 600_000
STALE_MS = 3_600_000  # as the daily check reads it
SLOW_MS = 2_000  # an answer that took longer says too little
JUMP_MS = 1_000


def wall() -> int:
    return time.time_ns() // 1_000_000


def steady() -> int:
    return time.monotonic_ns() // 1_000_000


class ExchangeClock:
    def __init__(
        self,
        ask: Callable[[], Awaitable[int]],
        *,
        wall: Callable[[], int] = wall,
        steady: Callable[[], int] = steady,
    ) -> None:
        self.ask, self.wall, self.steady = ask, wall, steady
        self.offset: int | None = None
        self.journey: int | None = None
        self.checked: tuple[int, int] | None = None  # wall, steady

    def now(self) -> int:
        """Exchange time in ms, as well as it is known."""
        return self.wall() + (self.offset or 0)

    @property
    def checked_at(self) -> int | None:
        """The last good answer, in exchange time."""
        if self.checked is None or self.offset is None:
            return None
        return self.checked[0] + self.offset

    @property
    def jumped(self) -> bool:
        if self.checked is None:
            return False
        at, base = self.checked
        return abs((self.wall() - at) - (self.steady() - base)) > JUMP_MS

    @property
    def known(self) -> bool:
        if self.offset is None or self.checked is None or self.jumped:
            return False
        return self.steady() - self.checked[1] <= STALE_MS

    @property
    def due(self) -> bool:
        if self.checked is None or self.jumped:
            return True
        return self.steady() - self.checked[1] >= EVERY_MS

    def ahead(self, at: int) -> bool:
        """An event of the exchange that lies ahead of the time here."""
        return at - self.now() > JUMP_MS

    def doubt(self) -> int | None:
        """The time is wrong: not known until the next answer. Returns the moment of
        the answer it rested on, or None if it was not known anyway."""
        rested = self.checked_at if self.known else None
        self.checked = None
        return rested

    async def check(self) -> dict[str, Any]:
        """One question. A failed or slow one changes nothing, and neither does one
        during which the computer's clock was set."""
        sent, base = self.wall(), self.steady()
        server = await self.ask()
        journey = self.steady() - base
        if journey > SLOW_MS:
            return {"ok": False, "journey_ms": journey}
        if abs(self.wall() - sent - journey) > JUMP_MS:
            return {"ok": False, "journey_ms": journey, "clock_was_set": True}
        self.offset = server - (sent + journey // 2)
        self.journey = journey
        self.checked = (self.wall(), self.steady())
        return {"ok": True, "journey_ms": journey, "difference_ms": self.offset}
