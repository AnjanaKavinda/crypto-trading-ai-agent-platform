"""``futures-crowded-positioning-v1``, step 1 only: the universe and the counts.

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

It computes **no return and no outcome**, reads **no price** beyond the
December 2020 volumes and file timestamps, and never requests a funding file
dated 2024-01 or later (the holdout). Public keyless data only.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import time
import zipfile
from bisect import bisect_left
from collections.abc import Callable, Sequence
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
