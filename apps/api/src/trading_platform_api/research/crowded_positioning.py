"""``futures-crowded-positioning-v1``: step 1 (universe, counts) and step 2
(the development run).

Research only; no trading authority. The rules are the owner-approved
pre-registration on #516 (``claude-question:crowded-positioning-prereg``,
issuecomment-7764498689) as fixed by ``owner-answer:crowded-positioning-prereg``
(issuecomment-7764944375): one variant, **CP-F** (funding). The readings of the
points the pre-registration leaves open are in
``claude-analysis:crowded-positioning-step1`` (issuecomment-7765273018).

Step 1 has two parts and nothing else is built until both are posted:

1. **Universe** (``build_universe``): the 20 USDT-margined perpetuals with the
   highest total quote volume in December 2020, from the public archive's
   daily klines, among contracts whose first trading day is on or before
   2020-12-01, index/basket contracts excluded, delisted coins included; with
   each coin's data availability. No funding value is read: funding files are
   opened for their timestamp column only.
2. **Counts** (``count_signals``): on development (2021-01-01..2023-12-31),
   CP-F signals per year, coin and side, and the independent episodes (distinct
   signal dates and distinct ISO weeks, coins pooled), with the go/no-go.

Step 1 computes **no return and no outcome** and reads **no price** beyond the
December 2020 volumes and file timestamps.

Step 2 (``run_development``, further down) is the development run on
2021-01-01..2023-12-31 that ``claude-note:step1-count-checks``
(issuecomment-7770140317) lists: every trade, the book at 1x and 1.5x costs,
the development gate, the tables, both benchmarks and the random-entry
control for information. It runs no holdout test and writes no freeze record.

No stage requests a file dated 2024-01 or later (the holdout), and a 2024+
row stops the run. Public keyless data only.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import re
import time
import zipfile
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import quote

STUDY_ID = "futures-crowded-positioning-v1"
VARIANT = "CP-F"
LABEL = "RESEARCH - step 1 counts only: no returns, no outcomes, not evidence"
PREREG = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7764498689"
)
OWNER_ANSWER = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7764944375"
)
ANALYSIS = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7765273018"
)

ARCHIVE = "https://data.binance.vision/data/futures/um/monthly"
LISTING = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
LISTING_PREFIX = "data/futures/um/monthly"

# ---- the universe rule (pre-registration section 2) -------------------------
UNIVERSE_MONTH = "2020-12"
UNIVERSE_SIZE = 20
LISTED_BY = date(2020, 12, 1)
# Index and basket contracts, by name (analysis point 2). Only DEFIUSDT
# existed in December 2020; the report prints every ranked candidate.
INDEX_CONTRACTS = ("BLUEBIRDUSDT", "BTCDOMUSDT", "DEFIUSDT", "FOOTBALLUSDT")
MAX_UNAVAILABLE = 3
SYMBOL = re.compile(r"[A-Z0-9]+USDT")  # dated delivery contracts carry "_"
# name -> (archive folder, file name), both formatted with symbol and month
DATASETS: dict[str, tuple[str, str]] = {
    "klines_1d": ("klines/{s}/1d", "{s}-1d-{m}.zip"),
    "klines_1h": ("klines/{s}/1h", "{s}-1h-{m}.zip"),
    "mark_1h": ("markPriceKlines/{s}/1h", "{s}-1h-{m}.zip"),
    "funding": ("fundingRate/{s}", "{s}-fundingRate-{m}.zip"),
}

# ---- the CP-F signal (section 3) and the split (section 7) ------------------
DEV_START = date(2021, 1, 1)
DEV_END = date(2023, 12, 31)
FUNDING_FROM_MONTH = "2020-01"
HOLDOUT_MONTH = "2024-01"  # never requested
HOLDOUT_MS = int(datetime(2024, 1, 1, tzinfo=UTC).timestamp() * 1000)
WINDOW_DAYS = 7
F7_DIVISOR = 21
LOOKBACK_DAYS = 365
MIN_HISTORY_DAYS = 180
EXTREME_PERCENT = 95  # short: >= 95 % strictly below; long: >= 95 % strictly above
HOLD_DAYS = 5
DAY_MS = 86_400_000
# A 7-day window is covered when no two settlements around it are more than 8h
# apart; one minute allows for Binance's late stamps.
MAX_GAP_MS = 8 * 3_600_000 + 60_000
SIDES = ("long", "short")

# ---- go/no-go (owner answer, replacing section 8) ---------------------------
YEARS = (2021, 2022, 2023)
MINIMUMS = {"entries": 100, "dates": 40, "weeks": 30}  # a year, 3-year average
MEASURES = ("fresh_signals", "entries_full_hold")

RETRY_DELAYS = (10.0, 60.0, 300.0)

Fetch = Callable[[str], bytes | None]
"""GET a URL: the body, or ``None`` when the archive answers 404."""


class CrowdedError(RuntimeError):
    """Step 1 cannot be stated honestly: fail closed, nothing is written."""


# ---- the public archive -----------------------------------------------------


def http_get(url: str, sleep: Callable[[float], None] = time.sleep) -> bytes | None:
    """Keyless GET with 3 retries (10 s, 60 s, 300 s) on a transient failure."""
    import httpx

    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            response = httpx.get(url, timeout=120.0, follow_redirects=True)
            if response.status_code == 404:
                return None
            if response.status_code < 500:
                response.raise_for_status()
                return response.content
            problem = f"HTTP {response.status_code}"
        except httpx.HTTPStatusError as exc:
            raise CrowdedError(f"{url}: HTTP {exc.response.status_code}") from None
        except httpx.TransportError as exc:
            problem = f"{type(exc).__name__}: {exc}"
        if attempt < len(RETRY_DELAYS):
            sleep(RETRY_DELAYS[attempt])
    raise CrowdedError(f"NETWORK_UNAVAILABLE: {url} ({problem})")


def list_archive(fetch: Fetch, folder: str) -> tuple[list[str], list[str]]:
    """The file keys and the sub-folder names directly under ``folder``."""
    prefix = f"{LISTING_PREFIX}/{folder}/"
    keys: list[str] = []
    folders: list[str] = []
    marker = ""
    while True:
        url = f"{LISTING}?delimiter=/&prefix={prefix}"
        if marker:
            url += f"&marker={quote(marker, safe='/')}"
        body = fetch(url)
        if body is None:
            raise CrowdedError(f"the archive listing for {folder} is missing")
        text = body.decode("utf-8")
        if "<ListBucketResult" not in text:
            raise CrowdedError(f"the archive listing for {folder} is not a listing")
        keys += re.findall(r"<Key>([^<]+)</Key>", text)
        folders += [
            found[len(prefix) :].strip("/")
            for found in re.findall(r"<CommonPrefixes><Prefix>([^<]+)</Prefix>", text)
        ]
        if "<IsTruncated>true</IsTruncated>" not in text:
            return keys, folders
        following = re.search(r"<NextMarker>([^<]+)</NextMarker>", text)
        if following is None:
            raise CrowdedError(f"the archive listing for {folder} cannot be paged")
        marker = following.group(1)


def archive_rows(fetch: Fetch, path: str) -> tuple[list[list[str]], str] | None:
    """The CSV rows of one archive zip and its sha256, checked against its
    ``.CHECKSUM``; ``None`` when the file does not exist. A header is skipped."""
    url = f"{ARCHIVE}/{path}"
    body = fetch(url)
    if body is None:
        return None
    check = fetch(f"{url}.CHECKSUM")
    if check is None:
        raise CrowdedError(f"{path}: no .CHECKSUM")
    digest = hashlib.sha256(body).hexdigest()
    expected = check.decode("utf-8").split()
    if not expected or expected[0].strip().lower() != digest:
        raise CrowdedError(f"{path}: sha256 {digest} does not match its .CHECKSUM")
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            members = [name for name in archive.namelist() if name.endswith(".csv")]
            if len(members) != 1:
                raise CrowdedError(f"{path}: expected one CSV member, got {members}")
            text = archive.read(members[0]).decode("utf-8")
    except zipfile.BadZipFile as exc:
        raise CrowdedError(f"{path}: not a zip file") from exc
    rows = [row for row in csv.reader(io.StringIO(text)) if row]
    if rows and not rows[0][0].strip().isdigit():
        rows = rows[1:]
    return rows, digest


def _months(keys: Sequence[str]) -> list[str]:
    found = (re.search(r"-(\d{4}-\d{2})\.zip$", key) for key in keys)
    return sorted({match.group(1) for match in found if match})


def _moment(row: list[str], path: str) -> int:
    try:
        return int(row[0])
    except (ValueError, IndexError) as exc:
        raise CrowdedError(f"{path}: invalid timestamp") from exc


def _day(milliseconds: int) -> date:
    return datetime.fromtimestamp(milliseconds / 1000, UTC).date()


def _number(value: str, path: str) -> Decimal:
    try:
        number = Decimal(value.strip())
    except InvalidOperation as exc:
        raise CrowdedError(f"{path}: invalid number") from exc
    if not number.is_finite():
        raise CrowdedError(f"{path}: non-finite number")
    return number


def _plain(value: Decimal) -> str:
    return format(value, "f")


# ---- part 1: the universe ---------------------------------------------------


def december_volume(fetch: Fetch, symbol: str) -> dict[str, Any] | None:
    """The symbol's December 2020 daily candles: total quote volume, days and
    first day. ``None`` when it has no December 2020 file."""
    path = "klines/{s}/1d/{s}-1d-{m}.zip".format(s=symbol, m=UNIVERSE_MONTH)
    got = archive_rows(fetch, path)
    if got is None:
        return None
    rows, digest = got
    days: list[date] = []
    total = Decimal(0)
    for row in rows:
        moment = _moment(row, path)
        if len(row) < 8 or moment % DAY_MS:
            raise CrowdedError(f"{path}: not a daily kline row")
        day = _day(moment)
        if day.isoformat()[:7] != UNIVERSE_MONTH or (days and day <= days[-1]):
            raise CrowdedError(f"{path}: days out of order or outside the month")
        days.append(day)
        total += _number(row[7], path)
    if not days:
        raise CrowdedError(f"{path}: empty file")
    return {
        "symbol": symbol,
        "quote_volume_2020_12": _plain(total),
        "days_2020_12": len(days),
        "first_day_2020_12": days[0].isoformat(),
        "zip_sha256": digest,
    }


def _edge_day(fetch: Fetch, path: str, *, last: bool) -> str:
    """The UTC day of a file's first or last row (timestamp column only)."""
    got = archive_rows(fetch, path)
    if got is None or not got[0]:
        raise CrowdedError(f"{path}: listed but missing or empty")
    return _day(_moment(got[0][-1 if last else 0], path)).isoformat()


def availability(fetch: Fetch, symbol: str, dataset: str) -> dict[str, Any]:
    """First/last month and missing months from the file listing; the exact
    first and last day from file timestamps, never opening a holdout file."""
    folder, name = DATASETS[dataset]
    keys, _ = list_archive(fetch, folder.format(s=symbol))
    months = _months(keys)
    if not months:
        return {"files": 0}
    first, final = months[0], months[-1]
    listed = set(months)
    missing: list[str] = []
    year, month = int(first[:4]), int(first[5:])
    while f"{year:04d}-{month:02d}" < final:
        label = f"{year:04d}-{month:02d}"
        if label not in listed:
            missing.append(label)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)

    def edge(label: str, *, last: bool) -> str | None:
        if label >= HOLDOUT_MONTH:
            return None  # holdout month: the file is not opened
        path = f"{folder}/{name}".format(s=symbol, m=label)
        return _edge_day(fetch, path, last=last)

    return {
        "files": len(months),
        "first_month": first,
        "last_month": final,
        "missing_months": missing,
        "first_day": edge(first, last=False),
        "last_day": edge(final, last=True),
    }


def build_universe(fetch: Fetch) -> dict[str, Any]:
    """Part 1: the ranked candidates, the 20 universe coins and their data."""
    _, folders = list_archive(fetch, "klines")
    symbols = sorted(name for name in folders if SYMBOL.fullmatch(name))
    if not symbols:
        raise CrowdedError("the archive lists no USDT contracts")
    excluded = [name for name in symbols if name in INDEX_CONTRACTS]
    candidates: list[dict[str, Any]] = []
    listed_late: list[str] = []
    for symbol in symbols:
        if symbol in INDEX_CONTRACTS:
            continue
        found = december_volume(fetch, symbol)
        if found is None:
            continue
        if found["first_day_2020_12"] != LISTED_BY.isoformat():
            listed_late.append(symbol)
            continue
        candidates.append(found)
    candidates.sort(key=lambda c: (-Decimal(c["quote_volume_2020_12"]), c["symbol"]))
    if len(candidates) < UNIVERSE_SIZE:
        raise CrowdedError(
            f"only {len(candidates)} candidates; the rule needs {UNIVERSE_SIZE}"
        )
    for rank, candidate in enumerate(candidates, start=1):
        candidate["rank"] = rank
    universe: list[dict[str, Any]] = []
    for candidate in candidates[:UNIVERSE_SIZE]:
        data = {
            name: availability(fetch, candidate["symbol"], name) for name in DATASETS
        }
        without = [name for name, block in data.items() if not block["files"]]
        universe.append(
            {**candidate, "data": data, "available": not without, "without": without}
        )
    unavailable = [coin["symbol"] for coin in universe if not coin["available"]]
    return {
        "study_id": STUDY_ID,
        "step": "step-1-universe",
        "label": LABEL,
        "sources": {"pre_registration": PREREG, "owner_answer": OWNER_ANSWER},
        "rule": {
            "month": UNIVERSE_MONTH,
            "size": UNIVERSE_SIZE,
            "first_trading_day_on_or_before": LISTED_BY.isoformat(),
            "ranked_by": "sum of daily quote volume, ties by symbol",
            "index_contracts_excluded": list(INDEX_CONTRACTS),
            "holdout_files_opened": False,
            "funding_values_read": False,
        },
        "archive": ARCHIVE,
        "universe": universe,
        "unavailable": unavailable,
        "status": (
            "STOP_RETURN_TO_OWNER" if len(unavailable) > MAX_UNAVAILABLE else "OK"
        ),
        "candidates_ranked": [
            {key: c[key] for key in ("rank", "symbol", "quote_volume_2020_12")}
            for c in candidates
        ],
        "excluded_index_contracts_listed": excluded,
        "listed_after_2020_12_01": listed_late,
    }


def universe_markdown(report: dict[str, Any]) -> str:
    def span(block: dict[str, Any]) -> str:
        if not block["files"]:
            return "none"
        last = block["last_day"] or f"{block['last_month']} (month, file not opened)"
        gaps = f"; {len(block['missing_months'])} months missing"
        return f"{block['first_day']} → {last}{gaps if block['missing_months'] else ''}"

    lines = [
        f"**`{STUDY_ID}` step 1, universe** ({LABEL})",
        "",
        f"Status: **{report['status']}**; unavailable: "
        f"{', '.join(report['unavailable']) or 'none'}. Code `{report['code_commit']}`.",
        "",
        "| # | Coin | Quote volume Dec 2020 (USDT) | 1d klines | 1h klines "
        "| 1h mark | Funding | Available |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for coin in report["universe"]:
        data = coin["data"]
        lines.append(
            f"| {coin['rank']} | {coin['symbol']} | {coin['quote_volume_2020_12']} | "
            + " | ".join(span(data[name]) for name in DATASETS)
            + f" | {'yes' if coin['available'] else 'NO'} |"
        )
    after = report["candidates_ranked"][UNIVERSE_SIZE : UNIVERSE_SIZE + 10]
    lines += [
        "",
        "Next ranked, not in the universe: "
        + (", ".join(c["symbol"] for c in after) or "none")
        + ".",
        "Index/basket contracts excluded: "
        + (", ".join(report["excluded_index_contracts_listed"]) or "none listed")
        + ".",
        "No funding value and no file dated 2024-01 or later was read.",
        "",
    ]
    return "\n".join(lines)


# ---- part 2: the counts -----------------------------------------------------


def load_funding(
    fetch: Fetch, symbol: str
) -> tuple[list[int], list[Decimal], dict[str, str]]:
    """The coin's settlements from 2020-01 to 2023-12 (times, rates) and each
    file's sha256. A 2024+ file is never requested; a 2024+ row stops the run."""
    folder, name = DATASETS["funding"]
    keys, _ = list_archive(fetch, folder.format(s=symbol))
    times: list[int] = []
    rates: list[Decimal] = []
    files: dict[str, str] = {}
    for month in _months(keys):
        if not FUNDING_FROM_MONTH <= month < HOLDOUT_MONTH:
            continue
        path = f"{folder}/{name}".format(s=symbol, m=month)
        got = archive_rows(fetch, path)
        if got is None:
            raise CrowdedError(f"{path}: listed but missing")
        rows, files[month] = got
        for row in rows:
            moment = _moment(row, path)
            if len(row) != 3:
                raise CrowdedError(f"{path}: expected 3 columns, got {len(row)}")
            if moment >= HOLDOUT_MS:
                raise CrowdedError(f"{path}: a holdout row (2024+) is in the file")
            if times and moment <= times[-1]:
                raise CrowdedError(f"{path}: settlements out of order")
            times.append(moment)
            rates.append(_number(row[2], path))
    return times, rates, files


def _calendar(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def _midnight_ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp() * 1000)


def daily_f7(
    times: Sequence[int], rates: Sequence[Decimal], days: Sequence[date]
) -> list[Decimal | None]:
    """``f7`` at 00:00 UTC of each day: the sum of the settlements in the 7
    days strictly before it, divided by 21. ``None`` when that window is not
    fully covered by the coin's settlements."""
    sums = [Decimal(0)]
    for rate in rates:
        sums.append(sums[-1] + rate)
    values: list[Decimal | None] = []
    for day in days:
        end = _midnight_ms(day)
        start = end - WINDOW_DAYS * DAY_MS
        low, high = bisect_left(times, start), bisect_left(times, end)
        # The settlement before the window (or, for the coin's first one, the
        # window start itself, within a minute) must be at most 8h back.
        if high == low:
            covered = False
        elif low == 0:
            covered = times[0] - start <= MAX_GAP_MS - 8 * 3_600_000
        else:
            covered = True
        if covered:
            edges = [*times[max(low - 1, 0) : high], end]
            covered = all(
                later - earlier <= MAX_GAP_MS
                for earlier, later in zip(edges, edges[1:], strict=False)
            )
        values.append((sums[high] - sums[low]) / F7_DIVISOR if covered else None)
    return values


def conditions(values: Sequence[Decimal | None]) -> list[str | None]:
    """Per consecutive day: ``"short"``, ``"long"``, ``""`` (evaluated, no
    condition) or ``None`` (not evaluated: no ``f7`` or under 180 days of
    history). Today is compared with the previous 365 days only; ties do not
    count towards an extreme."""
    states: list[str | None] = []
    for index, value in enumerate(values):
        history = [
            past
            for past in values[max(0, index - LOOKBACK_DAYS) : index]
            if past is not None
        ]
        if value is None or len(history) < MIN_HISTORY_DAYS:
            states.append(None)
            continue
        needed = EXTREME_PERCENT * len(history)
        if value > 0 and 100 * sum(past < value for past in history) >= needed:
            states.append("short")
        elif value < 0 and 100 * sum(past > value for past in history) >= needed:
            states.append("long")
        else:
            states.append("")
    return states


def coin_signals(
    days: Sequence[date], states: Sequence[str | None]
) -> list[tuple[date, str, bool]]:
    """Development-period fresh signals as (day, side, entry_if_full_hold).

    Fresh: the side's condition holds today and yesterday was evaluated
    without it. ``entry_if_full_hold`` also requires no position from an
    earlier entry, every position being held the full 5 days (the coin is
    blocked from its entry day D to D+5 inclusive; a stop exit, which needs
    prices, could only free it earlier)."""
    found: list[tuple[date, str, bool]] = []
    blocked_to: date | None = None
    for index, day in enumerate(days):
        state = states[index]
        if index == 0 or not DEV_START <= day <= DEV_END or not state:
            continue
        previous = states[index - 1]
        if previous is None or previous == state:
            continue
        entry = blocked_to is None or day > blocked_to
        if entry:
            blocked_to = day + timedelta(days=HOLD_DAYS)
        found.append((day, state, entry))
    return found


def _pooled(
    signals: Sequence[tuple[date, str]],
) -> dict[str, dict[str, dict[str, int]]]:
    """Coins pooled: entries, distinct dates and distinct ISO weeks, per year
    (by the entry date's calendar year) and in total, by side and for both."""
    table: dict[str, dict[str, dict[str, int]]] = {}
    for period in (*YEARS, "total"):
        table[str(period)] = {}
        for side in (*SIDES, "both"):
            chosen = [
                day
                for day, signal_side in signals
                if side in (signal_side, "both") and period in (day.year, "total")
            ]
            table[str(period)][side] = {
                "entries": len(chosen),
                "dates": len(set(chosen)),
                "weeks": len({day.isocalendar()[:2] for day in chosen}),
            }
    return table


def go_no_go(pooled: dict[str, dict[str, dict[str, int]]]) -> dict[str, Any]:
    """The owner answer's rule on both sides pooled: the 3-year average at
    least 100 entries, 40 dates and 30 weeks a year (total / 3, so a week
    across New Year counts once), and no single year below half of any."""
    checks: dict[str, Any] = {}
    passed = True
    for name, minimum in MINIMUMS.items():
        total = pooled["total"]["both"][name]
        years = {str(year): pooled[str(year)]["both"][name] for year in YEARS}
        average_ok = total >= minimum * len(YEARS)
        years_ok = all(2 * count >= minimum for count in years.values())
        checks[name] = {
            "minimum_a_year": minimum,
            "total": total,
            "by_year": years,
            "average_met": average_ok,
            "no_year_below_half": years_ok,
        }
        passed = passed and average_ok and years_ok
    return {"status": "GO" if passed else "UNDERPOWERED_BY_DESIGN", "checks": checks}


def count_signals(fetch: Fetch, universe: dict[str, Any]) -> dict[str, Any]:
    """Part 2: CP-F counts on development for the universe's available coins."""
    if (
        universe.get("study_id") != STUDY_ID
        or universe.get("step") != "step-1-universe"
    ):
        raise CrowdedError("not this study's universe file")
    if universe.get("status") != "OK":
        raise CrowdedError(f"the universe status is {universe.get('status')}; stop")
    coins = [coin["symbol"] for coin in universe["universe"] if coin["available"]]
    if not coins or any(not SYMBOL.fullmatch(symbol) for symbol in coins):
        raise CrowdedError("the universe file lists no valid available coin")
    days = _calendar(date(2020, 1, 1) + timedelta(days=WINDOW_DAYS), DEV_END)
    pooled: dict[str, list[tuple[date, str]]] = {name: [] for name in MEASURES}
    per_coin: dict[str, Any] = {}
    inputs: dict[str, dict[str, str]] = {}
    for symbol in coins:
        times, rates, inputs[symbol] = load_funding(fetch, symbol)
        states = conditions(daily_f7(times, rates, days))
        signals = coin_signals(days, states)
        evaluated = sum(
            state is not None
            for day, state in zip(days, states, strict=True)
            if day >= DEV_START
        )
        by_year: dict[str, Any] = {}
        for year in YEARS:
            by_year[str(year)] = {
                side: {
                    "fresh_signals": sum(
                        1 for d, s, _ in signals if d.year == year and s == side
                    ),
                    "entries_full_hold": sum(
                        1 for d, s, e in signals if d.year == year and s == side and e
                    ),
                }
                for side in SIDES
            }
        per_coin[symbol] = {
            "settlements": len(times),
            "first_settlement_day": _day(times[0]).isoformat() if times else None,
            "last_settlement_day": _day(times[-1]).isoformat() if times else None,
            "development_days_evaluated": evaluated,
            "by_year": by_year,
        }
        pooled["fresh_signals"] += [(d, s) for d, s, _ in signals]
        pooled["entries_full_hold"] += [(d, s) for d, s, e in signals if e]
    tables = {name: _pooled(found) for name, found in pooled.items()}
    decisions = {name: go_no_go(table) for name, table in tables.items()}
    statuses = {decision["status"] for decision in decisions.values()}
    return {
        "study_id": STUDY_ID,
        "variant": VARIANT,
        "step": "step-1-counts",
        "label": LABEL,
        "sources": {
            "pre_registration": PREREG,
            "owner_answer": OWNER_ANSWER,
            "analysis": ANALYSIS,
        },
        "development": [DEV_START.isoformat(), DEV_END.isoformat()],
        "funding_read": [FUNDING_FROM_MONTH, "2023-12"],
        "returns_computed": False,
        "holdout_read": False,
        "coins": coins,
        "coins_unavailable": universe.get("unavailable", []),
        "measures": {
            "fresh_signals": "condition true today, evaluated and false yesterday "
            "(upper bound on entries)",
            "entries_full_hold": "fresh signals with no earlier position, each "
            "position held the full 5 days (lower bound on entries)",
        },
        "pooled": tables,
        "go_no_go": {
            "status": statuses.pop() if len(statuses) == 1 else "OWNER_DECISION",
            **decisions,
        },
        "per_coin": per_coin,
        "funding_zip_sha256": inputs,
    }


def counts_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"**`{STUDY_ID}` {VARIANT} step 1, counts on development "
        f"{report['development'][0]}..{report['development'][1]}** ({LABEL})",
        "",
        f"Go/no-go: **{report['go_no_go']['status']}** "
        + ", ".join(
            f"{name}: {report['go_no_go'][name]['status']}" for name in MEASURES
        )
        + f". Coins: {len(report['coins'])}. Code `{report['code_commit']}`, "
        f"universe sha256 `{report['universe_sha256']}`.",
    ]
    for name in MEASURES:
        lines += [
            "",
            f"**{name}** ({report['measures'][name]}), coins pooled: "
            "entries / distinct dates / distinct ISO weeks",
            "",
            "| Period | Long | Short | Both |",
            "|---|---|---|---|",
        ]
        for period, row in report["pooled"][name].items():
            cells = " | ".join(
                "{entries} / {dates} / {weeks}".format(**row[side])
                for side in (*SIDES, "both")
            )
            lines.append(f"| {period} | {cells} |")
    lines += [
        "",
        "Per coin: fresh signals (entries at full hold), long then short",
        "",
        "| Coin | " + " | ".join(str(year) for year in YEARS) + " | Days evaluated |",
        "|---|" + "---|" * (len(YEARS) + 1),
    ]
    for symbol, coin in report["per_coin"].items():
        cells = " | ".join(
            ", ".join(
                "{side[0]} {fresh_signals} ({entries_full_hold})".format(
                    side=side.upper(), **coin["by_year"][str(year)][side]
                )
                for side in SIDES
            )
            for year in YEARS
        )
        lines.append(f"| {symbol} | {cells} | {coin['development_days_evaluated']} |")
    lines += ["", "No return or outcome was computed; no 2024+ data was read.", ""]
    return "\n".join(lines)


# ---- commands ---------------------------------------------------------------


def _write(out: Path, stem: str, report: dict[str, Any], markdown: str) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{stem}.json"
    target.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out / f"{stem}.md").write_text(markdown, encoding="utf-8")
    return target


def run_universe(
    out: Path, code_commit: str, fetch: Fetch = http_get
) -> dict[str, Any]:
    report = {**build_universe(fetch), "code_commit": code_commit}
    _write(out, "crowded-positioning-universe", report, universe_markdown(report))
    return report


def run_counts(
    universe_path: Path, out: Path, code_commit: str, fetch: Fetch = http_get
) -> dict[str, Any]:
    try:
        raw = universe_path.read_bytes()
        universe = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise CrowdedError(f"the universe file cannot be read: {exc}") from exc
    if not isinstance(universe, dict):
        raise CrowdedError("the universe file is not a JSON object")
    report = {
        **count_signals(fetch, universe),
        "code_commit": code_commit,
        "universe_sha256": hashlib.sha256(raw).hexdigest(),
    }
    _write(out, "crowded-positioning-counts", report, counts_markdown(report))
    return report


# ---- step 2: the development run (2021-01-01..2023-12-31) -------------------
#
# What claude-note:step1-count-checks (issuecomment-7770140317) lists for CP-F,
# under the pre-registration's sections 5, 6 and 9. Development data only: no
# file dated 2024-01 or later is requested and a 2024+ row stops the run. No
# holdout test, no freeze record, no ledger row. Readings of the points the
# pre-registration leaves open (the stricter one where there is a choice):
#
# - A position is open at a 00:00 decision unless it left in a bar that opened
#   before that 00:00 (so a 5-day time exit blocks that day's entry, as in
#   step 1's lower bound).
# - Funding: a settlement at time t is paid or received when entry < t <= the
#   open of the exit bar, at the 1h mark open (settlement times within one
#   second of an hour are that hour).
# - A position still open when development ends is closed at the last
#   development 1h close ("end of development"); 2024 is not read for an exit.
# - "Net per trade above zero" needs both the mean net return on notional and
#   the mean net USDT in the book to be above zero.
# - A 1h kline or mark hour missing while a position is held makes the gate
#   UNAVAILABLE (section 11.1); the run still reports everything it computed.
# - The path of a trade (stop, liquidation) is fixed at 1x costs; the 1.5x run
#   re-prices the same trades and re-sizes them from its own equity.

STAGE_DEVELOPMENT = "step-2-development"
DEV_LABEL = (
    "RESEARCH - development run only (2021-2023): not a verdict, not evidence "
    "of an edge; the holdout is unread"
)
STEP1_NOTE = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7770140317"
)
HOUR_MS = 3_600_000
DEV_START_MS = int(datetime(2021, 1, 1, tzinfo=UTC).timestamp() * 1000)
PRICE_FROM_MONTH = "2021-01"  # 1h klines and 1h mark
CAPITAL = Decimal(1000)
SLOTS = 20
VOL_TARGET = Decimal("0.60")
VOL_DAYS = 30
ATR_DAYS = 14
STOP_ATR = Decimal("2.5")
TAKER_FEE = Decimal("0.0005")
SLIPPAGE_MAJORS = Decimal("0.0003")  # BTC, ETH (as IF1)
SLIPPAGE_OTHERS = Decimal("0.0005")
MAJORS = ("BTCUSDT", "ETHUSDT")
COST_RUNS = {"x1": Decimal(1), "x1_5": Decimal("1.5")}
DEFAULT_MAINTENANCE = Decimal("0.025")  # coins without a recorded tier
FUNDING_SNAP_MS = 1_000
GATE_MIN_TRADES = 250
GATE_MAX_DRAWDOWN = Decimal("0.25")
SMALL_CELL = 30
DOMINANT_PERCENT = 80  # a side with at least this share of a year's trades
CONTROL_VERSIONS = 1000
CONTROL_SEED = 20261216

Bar = tuple[Decimal, Decimal, Decimal, Decimal]  # open, high, low, close
Bars = dict[int, Bar]


def _iso(milliseconds: int) -> str:
    return datetime.fromtimestamp(milliseconds / 1000, UTC).strftime("%Y-%m-%dT%H:%MZ")


def slippage(symbol: str) -> Decimal:
    return SLIPPAGE_MAJORS if symbol in MAJORS else SLIPPAGE_OTHERS


def load_bars(
    fetch: Fetch, symbol: str, dataset: str, first_month: str
) -> tuple[Bars, dict[str, str]]:
    """The coin's bars from ``first_month`` to 2023-12 and each file's sha256.
    A 2024+ file is never requested; a 2024+ row stops the run."""
    folder, name = DATASETS[dataset]
    step = DAY_MS if dataset.endswith("1d") else HOUR_MS
    keys, _ = list_archive(fetch, folder.format(s=symbol))
    bars: Bars = {}
    files: dict[str, str] = {}
    last = -1
    for month in _months(keys):
        if not first_month <= month < HOLDOUT_MONTH:
            continue
        path = f"{folder}/{name}".format(s=symbol, m=month)
        got = archive_rows(fetch, path)
        if got is None:
            raise CrowdedError(f"{path}: listed but missing")
        rows, files[month] = got
        for row in rows:
            moment = _moment(row, path)
            if len(row) < 5 or moment % step:
                raise CrowdedError(f"{path}: not a {dataset} row")
            if moment >= HOLDOUT_MS:
                raise CrowdedError(f"{path}: a holdout row (2024+) is in the file")
            if moment <= last:
                raise CrowdedError(f"{path}: bars out of order")
            last = moment
            o, h, low, c = (_number(cell, path) for cell in row[1:5])
            if low <= 0 or h < max(o, c) or low > min(o, c):
                raise CrowdedError(f"{path}: an impossible bar at {_iso(moment)}")
            bars[moment] = (o, h, low, c)
    return bars, files


def daily_inputs(daily: Bars) -> dict[int, tuple[Decimal, Decimal]]:
    """For a decision at 00:00 of day D: (ATR14, 30-day realised volatility)
    from the daily bars through D-1. ATR is Wilder's; the volatility is the
    sample stdev of the last 30 daily log returns x sqrt(365). A day is absent
    when the 31 daily bars before it are not consecutive."""
    from trading_platform_api.research.indicators import realised_volatility

    times = sorted(daily)
    if len(times) <= VOL_DAYS:
        return {}
    bars = [daily[t] for t in times]
    volatility = realised_volatility([bar[3] for bar in bars], VOL_DAYS, 365)
    ranges = [
        max(
            bar[1] - bar[2],
            abs(bar[1] - bars[index - 1][3]),
            abs(bar[2] - bars[index - 1][3]),
        )
        for index, bar in enumerate(bars)
        if index > 0
    ]
    out: dict[int, tuple[Decimal, Decimal]] = {}
    atr = sum(ranges[:ATR_DAYS], Decimal(0)) / ATR_DAYS
    for index in range(ATR_DAYS, len(bars)):
        if index > ATR_DAYS:
            atr = (atr * (ATR_DAYS - 1) + ranges[index - 1]) / ATR_DAYS
        vol = volatility[index]
        if (
            vol is not None
            and times[index] - times[index - VOL_DAYS] == VOL_DAYS * DAY_MS
        ):
            out[times[index] + DAY_MS] = (atr, vol)
    return out


def snap_settlements(times: Sequence[int]) -> list[int]:
    """Settlement times, moved to the hour when within one second of it."""
    snapped: list[int] = []
    for moment in times:
        nearest = (moment + HOUR_MS // 2) // HOUR_MS * HOUR_MS
        snapped.append(nearest if abs(moment - nearest) <= FUNDING_SNAP_MS else moment)
    return snapped


@dataclass(frozen=True)
class Unit:
    """One position per unit of quantity (every figure scales with size)."""

    symbol: str
    side: str
    entry_ms: int
    entry: Decimal  # the 00:00 1h open, before slippage
    atr: Decimal
    volatility: Decimal
    factor: Decimal  # min(1, 0.60 / volatility)
    stop: Decimal
    exit_bar_ms: int  # the bar the position left in
    booked_ms: int  # when the exit is in the book
    exit_price: Decimal  # before slippage
    exit_type: str
    funding: tuple[tuple[int, Decimal], ...]  # (time, received per unit; < 0 paid)
    marks: tuple[tuple[int, Decimal], ...]  # the 00:00 opens while it was open
    kline_gaps: int
    mark_gaps: int

    @property
    def sign(self) -> int:
        return 1 if self.side == "long" else -1

    def result(self, multiplier: Decimal) -> dict[str, Decimal]:
        """Per unit of quantity at a cost multiplier: price move, funding,
        costs (slippage and fees) and net. A liquidation loses the whole
        margin, funding included."""
        slip = slippage(self.symbol) * multiplier
        fee = TAKER_FEE * multiplier
        fill_in = self.entry * (1 + self.sign * slip)
        if self.exit_type == "liquidation":
            net = -fill_in * (1 + fee)
            return {
                "price": -self.entry,
                "funding": Decimal(0),
                "costs": -net - self.entry,
                "net": net,
            }
        fill_out = self.exit_price * (1 - self.sign * slip)
        price = self.sign * (self.exit_price - self.entry)
        costs = slip * (self.entry + self.exit_price) + fee * (fill_in + fill_out)
        funding = sum((amount for _, amount in self.funding), Decimal(0))
        return {
            "price": price,
            "funding": funding,
            "costs": costs,
            "net": price + funding - costs,
        }


def simulate(
    symbol: str,
    side: str,
    day_ms: int,
    hours: Bars,
    marks: Bars,
    settlements: Sequence[int],
    rates: Sequence[Decimal],
    atr: Decimal,
    volatility: Decimal,
    maintenance: Decimal,
) -> Unit | None:
    """One trade from the 00:00 1h open of ``day_ms``; ``None`` without that
    bar. Each hour, in order: funding settled at the hour; the 5-day time exit
    at the open; liquidation on the mark (1x isolated: margin = entry
    notional); a bar opening beyond the stop exits at the open ("gap"); a bar
    touching the stop exits at the stop. When the bars end the position is
    closed at the last 1h close."""
    first = hours.get(day_ms)
    if first is None:
        return None
    sign = 1 if side == "long" else -1
    entry = first[0]
    fill = entry * (1 + sign * slippage(symbol))
    stop = entry - sign * STOP_ATR * atr
    time_exit = day_ms + HOLD_DAYS * DAY_MS
    last_bar = max(hours)
    received: list[tuple[int, Decimal]] = []
    balance = Decimal(0)
    daily: list[tuple[int, Decimal]] = []
    kline_gaps = 0
    missing_marks: set[int] = set()
    last_close = entry
    index = bisect_right(settlements, day_ms)
    hour = day_ms
    while True:
        if hour >= HOLDOUT_MS or hour > last_bar:
            kind = "end of development" if hour >= HOLDOUT_MS else "delisting close"
            leave = (hour - HOUR_MS, hour, last_close, kind)
            break
        bar, mark = hours.get(hour), marks.get(hour)
        while index < len(settlements) and settlements[index] <= hour:
            if mark is None:
                missing_marks.add(hour)
            price = mark[0] if mark else bar[0] if bar else last_close
            amount = -sign * rates[index] * price
            received.append((settlements[index], amount))
            balance += amount
            index += 1
        if bar is None:
            kline_gaps += 1
            if mark is None:
                missing_marks.add(hour)
            if hour % DAY_MS == 0:
                daily.append((hour, last_close))
            hour += HOUR_MS
            continue
        if hour >= time_exit:
            leave = (hour, hour, bar[0], "time exit")
            break
        if hour > day_ms and hour % DAY_MS == 0:
            daily.append((hour, bar[0]))
        if mark is None:
            missing_marks.add(hour)
        else:
            worst = mark[2] if sign > 0 else mark[1]
            if fill + sign * (worst - fill) + balance <= maintenance * worst:
                leave = (hour, hour + HOUR_MS, worst, "liquidation")
                break
        if sign * (bar[0] - stop) <= 0:
            leave = (hour, hour, bar[0], "gap")
            break
        if sign * ((bar[2] if sign > 0 else bar[1]) - stop) <= 0:
            leave = (hour, hour + HOUR_MS, stop, "stop")
            break
        last_close = bar[3]
        hour += HOUR_MS
    return Unit(
        symbol=symbol,
        side=side,
        entry_ms=day_ms,
        entry=entry,
        atr=atr,
        volatility=volatility,
        factor=min(Decimal(1), VOL_TARGET / volatility)
        if volatility > 0
        else Decimal(1),
        stop=stop,
        exit_bar_ms=leave[0],
        booked_ms=leave[1],
        exit_price=leave[2],
        exit_type=leave[3],
        funding=tuple(received),
        marks=tuple(daily),
        kline_gaps=kline_gaps,
        mark_gaps=len(missing_marks),
    )


def coin_development(fetch: Fetch, symbol: str, maintenance: Decimal) -> dict[str, Any]:
    """One coin: its trades, every eligible day's outcome (for the control),
    its benchmark inputs and its input checksums. Bars are dropped on return."""
    times, rates, funding_files = load_funding(fetch, symbol)
    daily, daily_files = load_bars(fetch, symbol, "klines_1d", FUNDING_FROM_MONTH)
    hours, hour_files = load_bars(fetch, symbol, "klines_1h", PRICE_FROM_MONTH)
    marks, mark_files = load_bars(fetch, symbol, "mark_1h", PRICE_FROM_MONTH)
    days = _calendar(date(2020, 1, 1) + timedelta(days=WINDOW_DAYS), DEV_END)
    values = daily_f7(times, rates, days)
    states = conditions(values)
    position = {day: index for index, day in enumerate(days)}
    inputs = daily_inputs(daily)
    settled = snap_settlements(times)

    def unit(day_ms: int, side: str) -> Unit | None:
        if day_ms not in inputs:
            return None
        atr, vol = inputs[day_ms]
        return simulate(
            symbol, side, day_ms, hours, marks, settled, rates, atr, vol, maintenance
        )

    trades: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    fresh = {year: {side: 0 for side in SIDES} for year in YEARS}
    open_to = -1
    for day, side, _ in coin_signals(days, states):
        fresh[day.year][side] += 1
        day_ms = _midnight_ms(day)
        note = {"symbol": symbol, "side": side, "signal_date": day.isoformat()}
        if open_to >= day_ms:
            skipped.append({**note, "reason": "a position in this coin is open"})
            continue
        found = unit(day_ms, side)
        if found is None:
            why = "no ATR or volatility" if day_ms not in inputs else "no 1h bar"
            skipped.append({**note, "reason": f"{why} at the entry"})
            continue
        open_to = found.exit_bar_ms
        index = position[day]
        value = values[index]
        history = [
            past
            for past in values[max(0, index - LOOKBACK_DAYS) : index]
            if past is not None
        ]
        assert value is not None
        beyond = sum(
            past < value if side == "short" else past > value for past in history
        )
        trades.append(
            {
                "unit": found,
                "f7": value,
                "extreme_percent": Decimal(100 * beyond) / len(history),
            }
        )
    eligible: dict[tuple[int, str], tuple[Decimal, Decimal, int, int]] = {}
    bench: dict[int, tuple[Decimal, Decimal, Decimal | None]] = {}
    price = None
    for day in _calendar(DEV_START, DEV_END):
        day_ms = _midnight_ms(day)
        for side in SIDES:
            found = unit(day_ms, side)
            if found is not None:
                eligible[(day_ms, side)] = (
                    found.result(COST_RUNS["x1"])["net"] / found.entry,
                    found.factor,
                    found.exit_bar_ms,
                    found.booked_ms,
                )
        bar = hours.get(day_ms)
        price = bar[0] if bar else price
        if price is None:
            continue
        low, high = (
            bisect_right(settled, day_ms),
            bisect_right(settled, day_ms + DAY_MS),
        )
        flow = Decimal(0)
        for index in range(low, high):
            mark = marks.get(settled[index]) or hours.get(settled[index])
            if mark is not None:
                flow -= rates[index] * mark[0]
        factor = None
        if day_ms in inputs:
            vol = inputs[day_ms][1]
            factor = min(Decimal(1), VOL_TARGET / vol) if vol > 0 else Decimal(1)
        bench[day_ms] = (price, flow, factor)
    final = hours[max(hours)][3] if hours else None
    return {
        "symbol": symbol,
        "trades": trades,
        "skipped": skipped,
        "fresh": fresh,
        "eligible": eligible,
        "bench": bench,
        "final_price": final,
        "stopped_trading": bool(hours) and max(hours) < HOLDOUT_MS - HOUR_MS,
        "first_hour": _iso(min(hours)) if hours else None,
        "last_hour": _iso(max(hours)) if hours else None,
        "files": {
            "funding": funding_files,
            "klines_1d": daily_files,
            "klines_1h": hour_files,
            "mark_1h": mark_files,
        },
    }


def _instants() -> list[int]:
    """00:00 UTC of every development day, then the end of development."""
    return [_midnight_ms(day) for day in _calendar(DEV_START, DEV_END)] + [HOLDOUT_MS]


def run_book(
    units: Sequence[Unit], multiplier: Decimal
) -> tuple[dict[int, dict[str, Decimal]], list[Decimal]]:
    """The 1,000 USDT book at a cost multiplier. At each 00:00: funding and
    exits up to then are booked, equity is marked at the 1h opens, then that
    day's entries are sized: slot = equity / 20, notional = slot x volatility
    factor, quantity = notional / entry open. Returns each trade's figures (by
    its place in ``units``) and the daily equity."""
    fee = TAKER_FEE * multiplier
    order = sorted(
        range(len(units)), key=lambda i: (units[i].entry_ms, units[i].symbol)
    )
    cash = CAPITAL
    held: list[dict[str, Any]] = []
    rows: dict[int, dict[str, Decimal]] = {}
    equity: list[Decimal] = []
    cursor = 0

    def fills(unit: Unit) -> tuple[Decimal, Decimal]:
        slip = slippage(unit.symbol) * multiplier
        return (
            unit.entry * (1 + unit.sign * slip),
            unit.exit_price * (1 - unit.sign * slip),
        )

    def marked(at: int) -> Decimal:
        total = cash
        for item in held:
            unit: Unit = item["unit"]
            price = dict(unit.marks).get(at, unit.entry)
            total += unit.sign * item["qty"] * (price - fills(unit)[0])
        return total

    for at in _instants():
        still: list[dict[str, Any]] = []
        for item in held:
            unit = item["unit"]
            while (
                item["next"] < len(unit.funding) and unit.funding[item["next"]][0] <= at
            ):
                amount = item["qty"] * unit.funding[item["next"]][1]
                cash += amount
                item["funding"] += amount
                item["next"] += 1
            if unit.booked_ms > at:
                still.append(item)
                continue
            qty = item["qty"]
            fill_in, fill_out = fills(unit)
            if unit.exit_type == "liquidation":
                cash -= qty * fill_in + item["funding"]
            else:
                cash += unit.sign * qty * (fill_out - fill_in) - fee * qty * fill_out
            scaled = {
                key: qty * value for key, value in unit.result(multiplier).items()
            }
            rows[item["index"]] = {
                "slot_usdt": item["slot"],
                "notional_usdt": qty * unit.entry,
                "quantity": qty,
                **{f"{key}_usdt": value for key, value in scaled.items()},
                "net_return": unit.result(multiplier)["net"] / unit.entry,
            }
        held = still
        before = marked(at)
        while cursor < len(order) and units[order[cursor]].entry_ms == at:
            unit = units[order[cursor]]
            slot = before / SLOTS
            qty = slot * unit.factor / unit.entry
            cash -= fee * qty * fills(unit)[0]
            held.append(
                {
                    "unit": unit,
                    "index": order[cursor],
                    "qty": qty,
                    "slot": slot,
                    "next": 0,
                    "funding": Decimal(0),
                }
            )
            cursor += 1
        equity.append(marked(at))
    if held or cursor != len(order):
        raise CrowdedError("the book did not close every trade inside development")
    return rows, equity


def max_drawdown(equity: Sequence[Decimal]) -> Decimal:
    peak = worst = Decimal(0)
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


def run_benchmark(coins: Sequence[dict[str, Any]]) -> list[Decimal]:
    """Volatility-matched buy-and-hold: always long every coin at slot x
    volatility factor, reset each Monday 00:00, with 1x costs on what is
    traded and funding as settled. Daily equity, for information."""
    cash = CAPITAL
    qty = {coin["symbol"]: Decimal(0) for coin in coins}
    basis = {coin["symbol"]: Decimal(0) for coin in coins}
    last = {coin["symbol"]: Decimal(0) for coin in coins}
    equity: list[Decimal] = []
    for at in _instants():
        for coin in coins:
            symbol = coin["symbol"]
            earlier = coin["bench"].get(at - DAY_MS)
            if earlier is not None:
                cash += qty[symbol] * earlier[1]
            today = coin["bench"].get(at)
            if today is not None:
                last[symbol] = today[0]
            elif at == HOLDOUT_MS and coin["final_price"] is not None:
                last[symbol] = coin["final_price"]

        def total() -> Decimal:
            return cash + sum((qty[s] * (last[s] - basis[s]) for s in qty), Decimal(0))

        monday = at < HOLDOUT_MS and _day(at).weekday() == 0
        if monday:
            worth = total()
            for coin in coins:
                symbol = coin["symbol"]
                today = coin["bench"].get(at)
                if today is None or today[2] is None:
                    continue
                price = today[0]
                target = worth / SLOTS * today[2] / price
                cash += qty[symbol] * (price - basis[symbol])
                cash -= (
                    abs(target - qty[symbol]) * price * (TAKER_FEE + slippage(symbol))
                )
                qty[symbol], basis[symbol] = target, price
        equity.append(total())
    return equity


def _realised_net(entries: Sequence[tuple[int, int, Decimal, Decimal]]) -> Decimal:
    """Net USDT of (entry, booked, factor, net return on notional) entries
    sized from realised equity: slot = (1,000 + the net of trades already
    out) / 20. The control and the rule are compared on this same footing."""
    pending: list[tuple[int, Decimal]] = []
    equity = CAPITAL
    for entry_ms, booked_ms, factor, net_return in sorted(entries):
        out = [item for item in pending if item[0] <= entry_ms]
        pending = [item for item in pending if item[0] > entry_ms]
        equity += sum((item[1] for item in out), Decimal(0))
        pending.append((booked_ms, equity / SLOTS * factor * net_return))
    return equity + sum((item[1] for item in pending), Decimal(0)) - CAPITAL


def random_control(
    coins: Sequence[dict[str, Any]], versions: int = CONTROL_VERSIONS
) -> dict[str, Any]:
    """The random-entry control, for information on development: each version
    gives every coin the same number of long and short entries as the rule, on
    random eligible days in the same calendar quarter that do not overlap the
    coin's other random positions, with the same exit, stop, sizing and 1x
    costs. Seed 20261216; the generator is Python's Mersenne Twister."""

    def quarter(day_ms: int) -> tuple[int, int]:
        day = _day(day_ms)
        return day.year, (day.month - 1) // 3

    real = [
        (
            item["unit"].entry_ms,
            item["unit"].booked_ms,
            item["unit"].factor,
            item["unit"].result(COST_RUNS["x1"])["net"] / item["unit"].entry,
        )
        for coin in coins
        for item in coin["trades"]
    ]
    rule = _realised_net(real)
    pools: list[
        tuple[dict[str, Any], dict[tuple[tuple[int, int], str], list[int]]]
    ] = []
    for coin in sorted(coins, key=lambda c: c["symbol"]):
        pool: dict[tuple[tuple[int, int], str], list[int]] = {}
        for day_ms, side in sorted(coin["eligible"]):
            pool.setdefault((quarter(day_ms), side), []).append(day_ms)
        pools.append((coin, pool))
    generator = random.Random(CONTROL_SEED)
    results: list[Decimal] = []
    dropped = 0
    for _ in range(versions):
        chosen: list[tuple[int, int, Decimal, Decimal]] = []
        for coin, pool in pools:
            windows: list[tuple[int, int]] = []
            for item in coin["trades"]:
                unit: Unit = item["unit"]
                free = [
                    day_ms
                    for day_ms in pool.get((quarter(unit.entry_ms), unit.side), [])
                    if all(
                        coin["eligible"][(day_ms, unit.side)][2] < start or day_ms > end
                        for start, end in windows
                    )
                ]
                if not free:
                    dropped += 1
                    continue
                day_ms = free[generator.randrange(len(free))]
                net_return, factor, exit_bar, booked = coin["eligible"][
                    (day_ms, unit.side)
                ]
                windows.append((day_ms, exit_bar))
                chosen.append((day_ms, booked, factor, net_return))
        results.append(_realised_net(chosen))
    ordered = sorted(results)

    def at_percent(percent: int) -> str | None:
        if not ordered:
            return None
        return _money(ordered[min(len(ordered) - 1, percent * len(ordered) // 100)])

    beaten = sum(rule > value for value in results)
    return {
        "information_only": True,
        "decisive_on": "the holdout only",
        "versions": versions,
        "seed": CONTROL_SEED,
        "sizing": "realised equity (the net of trades already out), rule and "
        "control alike; so the rule's figure here differs slightly from the book's",
        "rule_net_usdt": _money(rule),
        "random_net_usdt": {
            "p5": at_percent(5),
            "p50": at_percent(50),
            "p95": at_percent(95),
        },
        "rule_beats_percent": _percent(Decimal(beaten) / versions)
        if versions
        else None,
        "entries_not_placed": dropped,
    }


def _money(value: Decimal) -> str:
    return _plain(value.quantize(Decimal("0.0001")) + Decimal(0))  # no "-0.0000"


def _percent(value: Decimal) -> str:
    return _plain((100 * value).quantize(Decimal("0.0001")) + Decimal(0))


def _week(day: str) -> str:
    year, week, _ = date.fromisoformat(day).isocalendar()
    return f"{year}-W{week:02d}"


def cell(trades: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """One table cell. Net per trade is the mean net return on notional (%)
    and the mean net USDT in the book, at 1x and 1.5x; profit factor is gross
    USDT won / lost at 1x. ``small`` flags fewer than 30 trades."""
    count = len(trades)
    out: dict[str, Any] = {
        "trades": count,
        "small": count < SMALL_CELL,
        "dates": len({t["signal_date"] for t in trades}),
        "weeks": len({_week(t["signal_date"]) for t in trades}),
        "stop_outs": sum(t["exit_type"] in ("stop", "gap") for t in trades),
        "liquidations": sum(t["exit_type"] == "liquidation" for t in trades),
    }
    for run in COST_RUNS:
        nets = [Decimal(t[run]["net_usdt"]) for t in trades]
        returns = [Decimal(t[run]["net_return_percent"]) for t in trades]
        out[run] = {
            "net_usdt": _money(sum(nets, Decimal(0))),
            "net_per_trade_usdt": _money(sum(nets, Decimal(0)) / count)
            if count
            else None,
            "net_per_trade_percent": (
                _plain((sum(returns, Decimal(0)) / count).quantize(Decimal("0.0001")))
                if count
                else None
            ),
        }
    wins = [Decimal(t["x1"]["net_usdt"]) for t in trades]
    won = sum((value for value in wins if value > 0), Decimal(0))
    lost = -sum((value for value in wins if value < 0), Decimal(0))
    out["win_rate_percent"] = (
        _percent(Decimal(sum(value > 0 for value in wins)) / count) if count else None
    )
    out["profit_factor"] = (
        _plain((won / lost).quantize(Decimal("0.01"))) if lost else None
    )
    for part in ("price", "funding", "costs"):
        out[f"{part}_usdt"] = _money(
            sum((Decimal(t["x1"][f"{part}_usdt"]) for t in trades), Decimal(0))
        )
    return out


def _by_side(trades: Sequence[dict[str, Any]]) -> dict[str, Any]:
    return {
        side: cell([t for t in trades if side in (t["side"], "both")])
        for side in (*SIDES, "both")
    }


def _above_zero(block: dict[str, Any]) -> bool:
    return (
        block["net_per_trade_percent"] is not None
        and Decimal(block["net_per_trade_percent"]) > 0
        and Decimal(block["net_per_trade_usdt"]) > 0
    )


def development_gate(
    by_year: dict[str, Any],
    total: dict[str, Any],
    drawdown: Decimal,
    gaps: dict[str, int],
) -> dict[str, Any]:
    """Section 9, in its order. UNAVAILABLE (section 11.1) comes first when a
    kline or mark hour was missing while a position was held."""
    both = total["both"]
    conditions_met = [
        (
            f"at least {GATE_MIN_TRADES} trades",
            both["trades"] >= GATE_MIN_TRADES,
            str(both["trades"]),
        ),
        *(
            (
                f"net per trade at 1x above zero in {year}",
                _above_zero(by_year[year]["both"]["x1"]),
                "{net_per_trade_percent} % of notional, {net_per_trade_usdt} USDT".format(
                    **by_year[year]["both"]["x1"]
                ),
            )
            for year in ("2022", "2023")
        ),
        (
            "pooled net above zero at 1.5x",
            _above_zero(both["x1_5"]) and Decimal(both["x1_5"]["net_usdt"]) > 0,
            "{net_per_trade_percent} % of notional a trade, {net_usdt} USDT".format(
                **both["x1_5"]
            ),
        ),
        (
            "max drawdown at most 25 % on daily equity (1x)",
            drawdown <= GATE_MAX_DRAWDOWN,
            f"{_percent(drawdown)} %",
        ),
        ("no liquidation", both["liquidations"] == 0, str(both["liquidations"])),
    ]
    listed = [
        {"condition": name, "met": met, "value": value}
        for name, met, value in conditions_met
    ]
    missed = [item["condition"] for item in listed if not item["met"]]
    if gaps["kline_hours"] or gaps["mark_hours"]:
        status, deciding = (
            "UNAVAILABLE",
            (
                f"{gaps['kline_hours']} 1h kline and {gaps['mark_hours']} 1h mark hours "
                "were missing while a position was held"
            ),
        )
    elif missed:
        status, deciding = "FAIL", missed[0]
    else:
        status, deciding = "PASS", "all six conditions met"
    return {
        "status": status,
        "deciding_condition": deciding,
        "conditions": listed,
        "conditions_missed": missed,
        "note": "2021 is reported but cannot carry the gate; this is the "
        "development gate only, not a verdict",
    }


def side_statements(by_year: dict[str, Any]) -> list[str]:
    """Says so when one side has at least 80 % of a year's trades."""
    out: list[str] = []
    for year in (str(y) for y in YEARS):
        cells = by_year[year]
        total = cells["both"]["trades"]
        for side, other in (("long", "short"), ("short", "long")):
            count = cells[side]["trades"]
            if total and 100 * count >= DOMINANT_PERCENT * total:
                out.append(
                    f"{year}: {count} of {total} trades are {side}s, so the year's "
                    f"result is in effect the {side} side's ({cells[side]['x1']['net_usdt']}"
                    f" of {cells['both']['x1']['net_usdt']} USDT net at 1x); the "
                    f"{other} cell ({cells[other]['trades']} trades) is description only."
                )
    return out


def _year_figures(equity: Sequence[Decimal]) -> dict[str, Any]:
    """Return and max drawdown of a daily equity series, in total and by year."""
    stamps = _instants()
    out: dict[str, Any] = {
        "final_equity_usdt": _money(equity[-1]),
        "return_percent": _percent(equity[-1] / CAPITAL - 1),
        "max_drawdown_percent": _percent(max_drawdown(equity)),
        "by_year": {},
    }
    for year in YEARS:
        start = stamps.index(_midnight_ms(date(year, 1, 1)))
        end = stamps.index(_midnight_ms(date(year + 1, 1, 1)))
        part = equity[start : end + 1]
        out["by_year"][str(year)] = {
            "return_percent": _percent(part[-1] / part[0] - 1),
            "max_drawdown_percent": _percent(max_drawdown(part)),
        }
    return out


def development_report(
    coins: Sequence[dict[str, Any]], versions: int = CONTROL_VERSIONS
) -> dict[str, Any]:
    """Books, trades, tables, gate, benchmarks and control from the per-coin
    results. Pure: no data is read here."""
    found = [(coin, item) for coin in coins for item in coin["trades"]]
    found.sort(key=lambda pair: (pair[1]["unit"].entry_ms, pair[0]["symbol"]))
    units = [item["unit"] for _, item in found]
    books = {run: run_book(units, multiplier) for run, multiplier in COST_RUNS.items()}
    trades: list[dict[str, Any]] = []
    for index, (_, item) in enumerate(found):
        unit: Unit = item["unit"]
        row: dict[str, Any] = {
            "symbol": unit.symbol,
            "side": unit.side,
            "signal_date": _day(unit.entry_ms).isoformat(),
            "f7": _plain(item["f7"]),
            "extreme_percent": _plain(
                item["extreme_percent"].quantize(Decimal("0.01"))
            ),
            "entry_time": _iso(unit.entry_ms),
            "entry_price": _plain(unit.entry),
            "atr14": _plain(unit.atr),
            "volatility_30d": _plain(unit.volatility.quantize(Decimal("0.000001"))),
            "volatility_factor": _plain(unit.factor.quantize(Decimal("0.000001"))),
            "stop_price": _plain(unit.stop),
            "exit_time": _iso(unit.exit_bar_ms),
            "exit_price": _plain(unit.exit_price),
            "exit_type": unit.exit_type,
            "funding_settlements": len(unit.funding),
            "kline_gap_hours": unit.kline_gaps,
            "mark_gap_hours": unit.mark_gaps,
        }
        for run in COST_RUNS:
            figures = books[run][0][index]
            row[run] = {
                **{
                    key: _money(figures[key])
                    for key in ("slot_usdt", "notional_usdt", "price_usdt")
                },
                "quantity": _plain(figures["quantity"].quantize(Decimal("0.00000001"))),
                "funding_usdt": _money(figures["funding_usdt"]),
                "costs_usdt": _money(figures["costs_usdt"]),
                "net_usdt": _money(figures["net_usdt"]),
                "net_return_percent": _percent(figures["net_return"]),
            }
        trades.append(row)
    by_year = {
        str(year): _by_side([t for t in trades if t["signal_date"][:4] == str(year)])
        for year in YEARS
    }
    total = _by_side(trades)
    weeks: dict[str, list[dict[str, Any]]] = {}
    for trade in trades:
        weeks.setdefault(_week(trade["signal_date"]), []).append(trade)
    by_week = [
        {
            "week": week,
            "trades": len(items),
            "longs": sum(t["side"] == "long" for t in items),
            "shorts": sum(t["side"] == "short" for t in items),
            "net_usdt_x1": _money(
                sum((Decimal(t["x1"]["net_usdt"]) for t in items), Decimal(0))
            ),
            "net_usdt_x1_5": _money(
                sum((Decimal(t["x1_5"]["net_usdt"]) for t in items), Decimal(0))
            ),
        }
        for week, items in sorted(weeks.items())
    ]
    positive = sum(Decimal(week["net_usdt_x1"]) > 0 for week in by_week)
    gaps = {
        "kline_hours": sum(unit.kline_gaps for unit in units),
        "mark_hours": sum(unit.mark_gaps for unit in units),
    }
    equity = {run: books[run][1] for run in COST_RUNS}
    labels = [_day(at).isoformat() for at in _instants()]
    labels[-1] = "end of development"
    benchmark = run_benchmark(coins)
    exits: dict[str, int] = {}
    for trade in trades:
        exits[trade["exit_type"]] = exits.get(trade["exit_type"], 0) + 1
    return {
        "study_id": STUDY_ID,
        "variant": VARIANT,
        "step": STAGE_DEVELOPMENT,
        "label": DEV_LABEL,
        "sources": {
            "pre_registration": PREREG,
            "owner_answer": OWNER_ANSWER,
            "analysis": ANALYSIS,
            "step_1_note": STEP1_NOTE,
        },
        "development": [DEV_START.isoformat(), DEV_END.isoformat()],
        "holdout_read": False,
        "holdout_tests_run": False,
        "rules": {
            "capital_usdt": _plain(CAPITAL),
            "slot": f"equity / {SLOTS}",
            "sizing": f"slot x min(1, {VOL_TARGET} / 30-day realised volatility)",
            "margin": "1x isolated; no leverage",
            "exit": f"{HOLD_DAYS}-day time exit at the 00:00 open, or the stop",
            "stop": f"{STOP_ATR} x ATR{ATR_DAYS} (daily) from the entry open, on 1h bars",
            "taker_fee_per_side": _plain(TAKER_FEE),
            "slippage_per_side": {
                "BTCUSDT, ETHUSDT": _plain(SLIPPAGE_MAJORS),
                "others": _plain(SLIPPAGE_OTHERS),
            },
            "cost_runs": {run: _plain(value) for run, value in COST_RUNS.items()},
            "funding": "as settled, at the 1h mark open; entry < settlement <= exit bar",
            "small_cell_below": SMALL_CELL,
        },
        "gate": development_gate(by_year, total, max_drawdown(equity["x1"]), gaps),
        "side_statements": side_statements(by_year),
        "by_year": by_year,
        "total": total,
        "book": {run: _year_figures(equity[run]) for run in COST_RUNS},
        "exits_by_type": dict(sorted(exits.items())),
        "by_week": by_week,
        "weeks": {
            "count": len(by_week),
            "positive": positive,
            "positive_percent": (
                _percent(Decimal(positive) / len(by_week)) if by_week else None
            ),
        },
        "by_coin": {
            coin["symbol"]: {
                "stopped_trading": coin["stopped_trading"],
                "first_1h_bar": coin["first_hour"],
                "last_1h_bar": coin["last_hour"],
                **_by_side([t for t in trades if t["symbol"] == coin["symbol"]]),
            }
            for coin in coins
        },
        "benchmarks": {
            "cash": {"return_percent": "0.0000", "final_equity_usdt": _money(CAPITAL)},
            "volatility_matched_buy_and_hold": {
                "information_only": True,
                "rule": "always long the universe at slot x volatility factor, reset "
                "each Monday 00:00; 1x costs on what is traded; funding as settled",
                **_year_figures(benchmark),
            },
        },
        "random_entry_control": random_control(coins, versions),
        "gaps_while_held": gaps,
        "signals_not_traded": [note for coin in coins for note in coin["skipped"]],
        "fresh_signals": {
            coin["symbol"]: {str(year): sides for year, sides in coin["fresh"].items()}
            for coin in coins
        },
        "trades": trades,
        "daily_equity": [
            {
                "day": label,
                "x1": _money(equity["x1"][index]),
                "x1_5": _money(equity["x1_5"][index]),
                "buy_and_hold": _money(benchmark[index]),
            }
            for index, label in enumerate(labels)
        ],
        "input_zip_sha256": {coin["symbol"]: coin["files"] for coin in coins},
    }


def development_markdown(report: dict[str, Any]) -> str:
    def show(value: Any) -> str:
        return "–" if value is None else str(value)

    def flagged(block: dict[str, Any]) -> str:
        return f"{block['trades']}{' ⚠' if block['small'] else ''}"

    def table(rows: dict[str, Any]) -> list[str]:
        lines = [
            "| | Side | Trades | Dates / weeks | Win % | Net/trade 1× (% / USDT) "
            "| Net/trade 1.5× (% / USDT) | Net USDT 1× | Profit factor | Stop-outs "
            "| Price | Funding | Costs |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for name, cells in rows.items():
            for side in (*SIDES, "both"):
                c = cells[side]
                lines.append(
                    f"| {name} | {side} | {flagged(c)} | {c['dates']} / {c['weeks']} "
                    f"| {show(c['win_rate_percent'])} "
                    f"| {show(c['x1']['net_per_trade_percent'])} / "
                    f"{show(c['x1']['net_per_trade_usdt'])} "
                    f"| {show(c['x1_5']['net_per_trade_percent'])} / "
                    f"{show(c['x1_5']['net_per_trade_usdt'])} | {c['x1']['net_usdt']} "
                    f"| {show(c['profit_factor'])} | {c['stop_outs']} | {c['price_usdt']} "
                    f"| {c['funding_usdt']} | {c['costs_usdt']} |"
                )
        return lines

    gate = report["gate"]
    book, hold = report["book"], report["benchmarks"]["volatility_matched_buy_and_hold"]
    control = report["random_entry_control"]
    lines = [
        f"**`{STUDY_ID}` {VARIANT} step 2, development run "
        f"{report['development'][0]}..{report['development'][1]}** ({DEV_LABEL})",
        "",
        f"Code `{report['code_commit']}` (dirty: false). Universe sha256 "
        f"`{report['universe_sha256']}`, step-1 counts sha256 `{report['counts_sha256']}`, "
        f"ledger sha256 `{report['ledger_sha256']}` (N = {report['ledger_n']}; this "
        "study's row is not in it yet).",
        "",
        f"**Development gate: {gate['status']}.** Deciding condition: "
        f"{gate['deciding_condition']}.",
        "",
        "| Condition | Met | Value |",
        "|---|---|---|",
        *(
            f"| {item['condition']} | {'yes' if item['met'] else 'NO'} | {item['value']} |"
            for item in gate["conditions"]
        ),
        "",
        *(f"- {line}" for line in report["side_statements"]),
        "",
        "**By year** (⚠ = fewer than 30 trades: too small to read; price, funding "
        "and costs in USDT at 1×)",
        "",
        *table({**report["by_year"], "total": report["total"]}),
        "",
        "**Book** (1,000 USDT, daily equity)",
        "",
        "| | Final equity | Return % | Max drawdown % | "
        + " | ".join(f"{y} return % / drawdown %" for y in YEARS)
        + " |",
        "|---|---|---|---|" + "---|" * len(YEARS),
    ]
    for name, block in (
        ("1× costs", book["x1"]),
        ("1.5× costs", book["x1_5"]),
        ("Buy-and-hold (information)", hold),
    ):
        years = " | ".join(
            "{return_percent} / {max_drawdown_percent}".format(
                **block["by_year"][str(y)]
            )
            for y in YEARS
        )
        lines.append(
            f"| {name} | {block['final_equity_usdt']} | {block['return_percent']} "
            f"| {block['max_drawdown_percent']} | {years} |"
        )
    lines += [
        "| Cash | 1000.0000 | 0.0000 | 0.0000 | "
        + " | ".join("0 / 0" for _ in YEARS)
        + " |",
        "",
        "Exits: "
        + ", ".join(f"{k} {v}" for k, v in report["exits_by_type"].items())
        + ".",
        f"Signal weeks: {report['weeks']['count']}, positive at 1× "
        f"{report['weeks']['positive']} ({report['weeks']['positive_percent']} %).",
        f"Signals not traded: {len(report['signals_not_traded'])}.",
        "",
        f"**Random-entry control (information only; decisive on the holdout):** "
        f"{control['versions']} versions, seed {control['seed']}. Rule net "
        f"{control['rule_net_usdt']} USDT against random 5 % / 50 % / 95 %: "
        f"{control['random_net_usdt']['p5']} / {control['random_net_usdt']['p50']} / "
        f"{control['random_net_usdt']['p95']}; the rule beats "
        f"{control['rule_beats_percent']} % of them. Sizing here: {control['sizing']}.",
        "",
        "**By coin** († = stopped trading before the end of development)",
        "",
        *table(
            {
                f"{symbol}{' †' if block['stopped_trading'] else ''}": block
                for symbol, block in report["by_coin"].items()
            }
        ),
        "",
        "**By signal week** (net USDT at 1× / 1.5×)",
        "",
        "| Week | Trades (L / S) | Net 1× | Net 1.5× |",
        "|---|---|---|---|",
        *(
            f"| {w['week']} | {w['trades']} ({w['longs']} / {w['shorts']}) "
            f"| {w['net_usdt_x1']} | {w['net_usdt_x1_5']} |"
            for w in report["by_week"]
        ),
        "",
        "Every trade is in `crowded-positioning-development-trades.csv`; the daily "
        "equity is in `crowded-positioning-development-equity.csv`.",
        "No holdout test was run and no 2024+ data was read. The freeze record is "
        "a later step.",
        "",
    ]
    return "\n".join(lines)


def load_maintenance(path: Path) -> tuple[dict[str, Decimal], str]:
    """Recorded tier-1 maintenance rates by symbol, and the file's sha256."""
    try:
        raw = path.read_bytes()
        rows = json.loads(raw)["tier_1"]
        rates = {
            str(row["symbol"]): Decimal(str(row["maintenance_rate"])) for row in rows
        }
    except (OSError, ValueError, KeyError, TypeError, InvalidOperation) as exc:
        raise CrowdedError(f"the maintenance tier file cannot be read: {exc}") from exc
    if any(not Decimal(0) < rate < Decimal(1) for rate in rates.values()):
        raise CrowdedError("the maintenance tier file has an invalid rate")
    return rates, hashlib.sha256(raw).hexdigest()


def _json_file(path: Path, what: str) -> tuple[dict[str, Any], str]:
    try:
        raw = path.read_bytes()
        body = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise CrowdedError(f"the {what} file cannot be read: {exc}") from exc
    if not isinstance(body, dict):
        raise CrowdedError(f"the {what} file is not a JSON object")
    return body, hashlib.sha256(raw).hexdigest()


def run_development(
    universe_path: Path,
    counts_path: Path,
    maintenance_path: Path,
    out: Path,
    code_commit: str,
    fetch: Fetch = http_get,
    versions: int = CONTROL_VERSIONS,
) -> dict[str, Any]:
    """Step 2. Bound to the step-1 universe and counts files: the counts must
    be a GO for that universe, and this run's fresh signals must equal them."""
    from trading_platform_api.research import trial_ledger

    universe, universe_sha = _json_file(universe_path, "universe")
    counts, counts_sha = _json_file(counts_path, "step-1 counts")
    if universe.get("study_id") != STUDY_ID or universe.get("status") != "OK":
        raise CrowdedError("not this study's universe file, or its status is not OK")
    if (
        counts.get("study_id") != STUDY_ID
        or counts.get("step") != "step-1-counts"
        or counts.get("universe_sha256") != universe_sha
    ):
        raise CrowdedError("the step-1 counts file is not for this universe file")
    if counts.get("go_no_go", {}).get("status") != "GO":
        raise CrowdedError("the step-1 counts are not a GO; step 2 does not run")
    symbols = [coin["symbol"] for coin in universe["universe"] if coin["available"]]
    if symbols != counts.get("coins") or any(not SYMBOL.fullmatch(s) for s in symbols):
        raise CrowdedError("the universe and the step-1 counts list different coins")
    recorded, maintenance_sha = load_maintenance(maintenance_path)
    rows, ledger_sha = trial_ledger.load()
    coins: list[dict[str, Any]] = []
    for symbol in symbols:
        coin = coin_development(
            fetch, symbol, recorded.get(symbol, DEFAULT_MAINTENANCE)
        )
        for year in YEARS:
            for side in SIDES:
                before = counts["per_coin"][symbol]["by_year"][str(year)][side]
                if before["fresh_signals"] != coin["fresh"][year][side]:
                    raise CrowdedError(
                        f"{symbol} {year} {side}: {coin['fresh'][year][side]} fresh "
                        f"signals, but step 1 counted {before['fresh_signals']}"
                    )
        coins.append(coin)
    report = {
        **development_report(coins, versions),
        "code_commit": code_commit,
        "dirty": False,
        "universe_sha256": universe_sha,
        "counts_sha256": counts_sha,
        "ledger_sha256": ledger_sha,
        "ledger_n": trial_ledger.trial_count(rows),
        "maintenance": {
            "file_sha256": maintenance_sha,
            "default_rate": _plain(DEFAULT_MAINTENANCE),
            "rates": {
                symbol: _plain(recorded.get(symbol, DEFAULT_MAINTENANCE))
                for symbol in symbols
            },
            "recorded": sorted(symbol for symbol in symbols if symbol in recorded),
        },
    }
    stem = "crowded-positioning-development"
    _write(out, stem, report, development_markdown(report))
    with (out / f"{stem}-trades.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        plain = (
            [key for key, value in report["trades"][0].items() if key not in COST_RUNS]
            if report["trades"]
            else []
        )
        inner = list(report["trades"][0]["x1"]) if report["trades"] else []
        writer.writerow(
            [*plain, *(f"{run}_{key}" for run in COST_RUNS for key in inner)]
        )
        for trade in report["trades"]:
            writer.writerow(
                [
                    *(trade[key] for key in plain),
                    *(trade[run][key] for run in COST_RUNS for key in inner),
                ]
            )
    with (out / f"{stem}-equity.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["day", "x1", "x1_5", "buy_and_hold"])
        for point in report["daily_equity"]:
            writer.writerow(
                [point[key] for key in ("day", "x1", "x1_5", "buy_and_hold")]
            )
    return report
