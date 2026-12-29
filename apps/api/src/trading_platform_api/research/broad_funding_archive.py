"""`t1-new-years-v1`, readings note 1: a coin's payment times against Binance's archive.

Needed only for a coin that was paid at extra times, as its own file cannot show that
every extra payment is there. The operator gives a folder with the exchange's public
month files (``<COIN>-fundingRate-<YYYY-MM>.zip``); nothing is downloaded here. Only the
times are compared and told, never a rate. It is a second publication of the same
exchange, not an independent source.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from collections.abc import Collection
from itertools import pairwise
from pathlib import Path
from typing import Any

from trading_platform_api.research.broad_files import ms, stamp
from trading_platform_api.research.futures_data import (
    FUNDING_SNAP_TOLERANCE_MS,
    HOUR_MS,
)

TIME = "calc_time"
MANIFEST = "funding-manifest.json"  # of the signal-runners study's own folder
LISTED = 20


class NotUsable(Exception):
    """The archive cannot answer: the coin stays unverified."""


def months(start: int, end: int) -> list[str]:
    found, name = [], stamp(start)[:7]
    while ms(f"{name}-01") < end:
        found.append(name)
        year, month = int(name[:4]), int(name[5:])
        name = f"{year + month // 12:04d}-{month % 12 + 1:02d}"
    return found


def _stated(folder: Path, name: str) -> str | None:
    """Binance's checksum of a file: beside it, or as that study kept it after its own
    comparison with the checksum."""
    beside, kept = folder / f"{name}.CHECKSUM", folder / MANIFEST
    try:
        if beside.is_file():
            words = beside.read_text("utf-8").split()
            return words[0].lower() if words[1:] in ([name], [f"*{name}"]) else None
        if kept.is_file():
            return str(json.loads(kept.read_text("utf-8"))[name])
    except (ValueError, KeyError, TypeError, IndexError):
        pass
    return None


def _month(folder: Path, coin: str, month: str) -> tuple[str, str, list[int]]:
    """A month's file name, sha256 and payment times. A time within one second of a full
    hour is taken at that hour, as the downloader of our own files did."""
    name = f"{coin}-fundingRate-{month}.zip"
    path = folder / name
    if not path.is_file():
        raise NotUsable(f"{name} is missing")
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if (stated := _stated(folder, name)) is None:
        raise NotUsable(f"{name} has no checksum of the exchange")
    if stated != digest:
        raise NotUsable(f"{name} does not match the exchange's checksum")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as packed:
            (inner,) = packed.namelist()
            rows = list(csv.reader(io.StringIO(packed.read(inner).decode("utf-8"))))
        if rows[0][0] != TIME:
            raise ValueError
        times = [int(row[0]) for row in rows[1:]]
    except (zipfile.BadZipFile, ValueError, IndexError):
        raise NotUsable(f"{name} cannot be read as expected") from None
    found = []
    for at in times:
        hour = (at + HOUR_MS // 2) // HOUR_MS * HOUR_MS
        found.append(hour if abs(at - hour) <= FUNDING_SNAP_TOLERANCE_MS else at)
    # A payment stamped just before midnight stands in the old month's file and belongs
    # to the first hour of the new one.
    if not times or any(stamp(at)[:7] != month for at in times):
        raise NotUsable(f"{name} does not hold the payments of its month")
    return name, digest, found


def compare(
    folder: Path, coin: str, ours: Collection[int], start: int, end: int
) -> dict[str, Any]:
    """Every payment time of the window in both. No difference at all is allowed."""
    files: dict[str, str] = {}
    listed: list[int] = []
    for month in months(start, end):
        name, digest, times = _month(folder, coin, month)
        files[name] = digest
        # Before any set is made: a set would hide a payment that is there twice.
        if any(b <= a for a, b in pairwise([*listed[-1:], *times])):
            raise NotUsable(f"{name} has its times out of order or twice")
        listed += times
    theirs = {at for at in listed if start <= at < end}
    lacking, unknown = sorted(theirs - set(ours)), sorted(set(ours) - theirs)
    return {
        "times": len(theirs),
        "only_in_the_archive": len(lacking),
        "only_in_our_file": len(unknown),
        "first_only_in_the_archive": [stamp(at) for at in lacking[:LISTED]],
        "first_only_in_our_file": [stamp(at) for at in unknown[:LISTED]],
        "files_sha256": files,
    }
