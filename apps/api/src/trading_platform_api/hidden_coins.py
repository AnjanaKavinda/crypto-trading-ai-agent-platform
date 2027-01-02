"""In which coins no list may show how an open position is doing now (#516,
``owner-answer:common-signal-card-build``, section 3 of the rules' addition 1).

While an entered trade of the paper record has no note of the owner, the running result
of VT-EMA or of order flow in the same coin would tell how that trade is going. So their
two answers keep it back: the figures are null, ``running_after_note_on`` names the trade
to mark, and ``running_hidden`` says why:

- ``AFTER_YOUR_NOTE``: such a trade is there. Notes that are off or damaged count as not
  saved.
- ``NOT_SHOWN_NOW``: it is not known whether one is there: the paper record's files do not
  read, or no check of it has finished since the API started. A check that is only old
  closes nothing.

What a list says about a position that has ended stays, and so do entry, size, stop, target
and turning price. The records themselves and their files are not changed.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import hand_paper_record_desk_api as paper
from trading_platform_api.all_hours_desk_api import read_notes

LOGGER = logging.getLogger(__name__)
Json = dict[str, Any]
Waits = Mapping[str, str] | None  # by coin, the trade to mark; None: not known
CENT = Decimal("0.01")
AFTER, NOT_NOW = notes.AFTER, "NOT_SHOWN_NOW"
# Of VT-EMA's open position. Its value and its part of the book are counted at the last
# close: beside the entry they give the result. Its size in coin units stays.
VT_RUNNING = (
    *("open_result_usdt", "open_result_pct", "funding_while_open_usdt"),
    *("last_close", "size_notional_usdt", "share_of_book"),
)


def waits(now: datetime, checker: Any) -> Waits:
    answer = paper.before_notes(now, checker, None)
    if answer["reason_code"] == "NO_FREEZE_RECORD":  # no paper record is set up
        return {}
    if answer["record"]["status"] == "STOPPED":  # every trade has ended
        return {}
    last = None if checker is None else checker.last
    unread = answer["reason_code"] == "FILES_UNREADABLE" or answer["trades_problem"]
    if unread or last is None:
        return None
    return notes.coins_waiting(answer, last, read_notes(notes.folder()) or {}, now)


def waits_now(state: Any) -> Waits:
    """Closed also if this itself fails: an error never opens a figure."""
    try:
        return waits(datetime.now(UTC), getattr(state, "hand_signal_checker", None))
    except Exception as exc:  # noqa: BLE001 - said as "not shown now"
        LOGGER.warning("hidden_coins_not_known %s", type(exc).__name__)
        return None


def _why(coin: str, found: Waits, running: bool) -> Json:
    """The two fields on a row; both null when nothing is kept back."""
    name = None if found is None else found.get(coin)
    hidden = None if not running else NOT_NOW if found is None else name and AFTER
    return {
        "running_after_note_on": name if running else None,
        "running_hidden": hidden,
    }


def _size_at_entry(held: Json | None) -> str | None:
    """The position's size in USDT at its average entry price: no price of now in it."""
    if held is None or held["size_coin_units"] is None:
        return None
    size = Decimal(held["size_coin_units"]) * Decimal(held["average_entry_price"])
    return str(size.quantize(CENT))


def vt_closed(answer: Json, found: Waits) -> Json:
    """Also lays ``size_at_entry_usdt`` beside each coin, closed or not."""

    def coin(one: Json) -> Json:
        size = _size_at_entry(one["at_last_daily_close"])
        return closed(one | {"size_at_entry_usdt": size})

    def closed(one: Json) -> Json:
        held = one["at_last_daily_close"]
        running = held is not None and held["position"] != "flat"
        why = _why(one["symbol"], found, running)
        if why["running_hidden"] is None:
            return one | why
        return (
            one
            | why
            | {
                "at_last_daily_close": held | dict.fromkeys(VT_RUNNING),
                "result_since_start_usdt": None,
                "page": one["page"] | {"last_close": None},
            }
        )

    return answer | {"coins": [coin(one) for one in answer["coins"]]}


def flow_closed(answer: Json, found: Waits) -> Json:
    def signal(one: Json) -> Json:
        running = any(t["state"] == "OPEN" for t in one["trades"])
        why = _why(one["coin"], found, running)
        if why["running_hidden"] is None:
            return one | why
        trades = [
            t | {"about": None} if t["state"] == "OPEN" else t for t in one["trades"]
        ]
        return one | why | {"trades": trades}

    return answer | {"signals": [signal(one) for one in answer["signals"]]}
