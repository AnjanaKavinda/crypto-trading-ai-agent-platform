"""`t1-10-against-30-paper-v1`: was there no payment, or is one missing?

A regular payment without a row is "no payment" only if the exchange's list and its
public archive both lack it, and extra payments count as complete only if the archive
shows exactly the same times (section 6 of the text). The archive is monthly
(``<COIN>-fundingRate-<YYYY-MM>.zip``), published in the first days of the next month.

The daily step asks for the files of these coins alone: once when a month is over, to
show it, and again on a checking day, whose own answers alone count for the word. A run
keeps the times and the file's sha256. No rate is looked at or kept.
"""

from __future__ import annotations

import tempfile
from collections import Counter
from collections.abc import Callable, Mapping
from itertools import pairwise
from pathlib import Path
from typing import Any

import httpx

from trading_platform_api.research import broad_funding_archive as archive
from trading_platform_api.research.broad_data import DAY_MS
from trading_platform_api.research.broad_files import ms, stamp
from trading_platform_api.research.broad_t1_paper import COINS
from trading_platform_api.research.broad_t1_paper_data import (
    FUNDING,
    Clock,
    Run,
    Store,
    grid,
    missing,
)
from trading_platform_api.research.crowded_positioning import CrowdedError
from trading_platform_api.research.futures_data import HOUR_MS

HOST = "https://data.binance.vision"
FOLDER = f"{HOST}/data/futures/um/monthly/fundingRate"
Files = Callable[[str], bytes | None]  # an address -> the file; None: not published
Wanted = list[tuple[str, str]]  # coin, month


def month_of(at: int) -> str:
    return stamp(at)[:7]


def _held(store: Store, coin: str, first: int, end: int) -> set[int]:
    until = min(end, store.gone.get(coin, end))
    return {at for at in store.rows[coin, FUNDING] if first <= at < until}


def months_needed(store: Store, coin: str, first: int, end: int) -> list[str]:
    """None if every payment is a regular one and is there. All months if there are
    payments in between; otherwise those of the missing ones."""
    place = (coin, FUNDING)
    if _held(store, coin, first, end) - set(grid(store, place, first, end)):
        return archive.months(first, min(end, store.gone.get(coin, end)))
    found: set[str] = set()
    for at in missing(store, place, first, end):
        found.add(month_of(at))
        # One of 00:00 on the first can stand in the old month's file, a moment before.
        found.add(month_of(at - HOUR_MS))
    return sorted(found)


def unverified(store: Store, first: int, end: int) -> list[str]:
    return [coin for coin in COINS if months_needed(store, coin, first, end)]


def answers(store: Store, coin: str, since: int, until: int) -> dict[str, Any]:
    """The last answer of each month that was received in this time."""
    return {
        one["month"]: one
        for one in store.archive
        if one["coin"] == coin and since <= one["at_ms"] < until
    }


def wanted(store: Store, first: int, end: int, now: int, check: int | None) -> Wanted:
    """Months that are over and not answered yet; and on a checking day, all of those
    before ``check``, unless this very date has its answer."""
    today = now - now % DAY_MS
    found: dict[tuple[str, str], None] = {}
    for coin in COINS:
        old = answers(store, coin, 0, now + 1)
        for month in months_needed(store, coin, first, end):
            if month not in old and month < month_of(now):
                found[coin, month] = None
        if check is not None:
            new = answers(store, coin, today, now + 1)
            for month in months_needed(store, coin, first, check):
                if month not in new and month < month_of(now):
                    found[coin, month] = None
    return list(found)


def ask(run: Run, wanted: Wanted, files: Files, clock: Clock | None = None) -> None:
    """One file and its checksum for each. Without a whole, right file there is no
    answer. Each has its own time: when the second of the two was received."""
    for coin, month in wanted:
        name = f"{coin}-fundingRate-{month}.zip"
        try:
            with tempfile.TemporaryDirectory() as folder:
                for one in (name, f"{name}.CHECKSUM"):
                    if (raw := files(f"{FOLDER}/{coin}/{one}")) is None:
                        raise archive.NotUsable(f"{one} is not published")
                    at = run.tick(clock)
                    (Path(folder) / one).write_bytes(raw)
                _, digest, times = archive._month(Path(folder), coin, month)
                if any(b <= a for a, b in pairwise(times)):
                    raise archive.NotUsable(f"{name}: its times are not in order")
        except archive.NotUsable as exc:
            run.failed[f"{coin} archive {month}"] = str(exc)
            continue
        except (httpx.HTTPError, OSError, CrowdedError) as exc:
            # The archive cannot be reached: a later run asks again. The kind alone: the
            # text can hold a folder of this computer.
            run.failed[f"{coin} archive {month}"] = (
                f"the archive could not be asked ({type(exc).__name__})"
            )
            return
        run.archive.append(
            {
                "coin": coin,
                "month": month,
                "file_sha256": digest,
                "times": times,
                "at_ms": at,
            }
        )


def differences(
    store: Store, coin: str, first: int, end: int, said: Mapping[str, Any]
) -> tuple[list[str], list[int]]:
    """Months without an answer, and payment times that only one of the two has."""
    needed = months_needed(store, coin, first, end)
    ours = _held(store, coin, first, end)
    until = min(end, store.gone.get(coin, end))
    listed = [at for month in needed if month in said for at in said[month]["times"]]
    twice = {at for at, times in Counter(listed).items() if times > 1}
    theirs = {at for at in listed if first <= at < until}
    lacking = {
        at
        for at in ours - theirs
        if month_of(at) in said
        and month_of(at) in needed
        and (month_of(at - HOUR_MS) in said or at != ms(f"{month_of(at)}-01"))
    }
    return (
        [month for month in needed if month not in said],
        sorted((theirs - ours) | lacking | twice),
    )


def shown(
    store: Store, first: int, end: int, since: int, until: int
) -> list[dict[str, Any]]:
    """How each coin's open payments stand by the answers of this time. It decides
    nothing."""
    found = []
    for coin in unverified(store, first, end):
        open_months, times = differences(
            store, coin, first, end, answers(store, coin, since, until)
        )
        found.append(
            {
                "coin": coin,
                "payments_missing": len(missing(store, (coin, FUNDING), first, end)),
                "archive": "other times"
                if times
                else "months without an answer"
                if open_months
                else "the same times",
            }
        )
    return found


def unresolved(store: Store, first: int, end: int, date: int) -> list[str]:
    """For the word: by the answers of the checking day ``date`` alone."""
    found = []
    for coin in unverified(store, first, end):
        open_months, times = differences(
            store, coin, first, end, answers(store, coin, date, date + DAY_MS)
        )
        if open_months:
            found.append(
                f"{coin} funding: no answer of the archive on the checking day for"
                f" {', '.join(open_months)}"
            )
        if times:
            found.append(
                f"{coin} funding: {len(times)} payment times differ from the archive,"
                f" the first {stamp(times[0])}"
            )
    return found
