"""Daily research check through the local API (E2c3, ADR-0032).

Explicitly refreshes the approved Spot pairs on 4h and 1d through the same
local web endpoint the browser uses, then checks data quality, the required
indicators and the journal and strategy-signal reads. For the protocol v2
forward stage it also refreshes any missing historical window back to each
candidate's fixed warm-up start (fixed, aligned windows) and reads each
candidate's forward stage. It separately reads public PAXG daily candles for
the C2 paper tracker. Last it runs the signal engine (SE2), which appends one
SIMULATED C-110 research signal record per strategy, pair and closed candle.
The READY / PROBLEM report records check results and simulated research
evidence. It has no decision, journal or order write path.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from trading_platform_api.research import hand_paper_record as hand_record
from trading_platform_api.research import vt_paper_record as vt_record
from trading_platform_api.research.candles import CandleDataError, parse_candle_csv
from trading_platform_api.research.carry_inputs import load_margin_schedule
from trading_platform_api.research.desk_futures import desk_futures_results
from trading_platform_api.research.fetch import fetch_klines
from trading_platform_api.research.forward import (
    FORWARD_STRATEGIES,
    PAXG_HISTORY_START,
    PAXG_SYMBOL,
    history_start,
    paxg_forward_record,
)
from trading_platform_api.research.futures_data import (
    fetch_futures_data,
    keep_stored_funding,
)
from trading_platform_api.research.read_only_report import ReadOnlyError
from trading_platform_api.research.report import StudyError, _jsonable
from trading_platform_api.research.walk_forward import V2_STRATEGIES
from trading_platform_api.research.xau_forward import (
    XAU_HISTORY_START,
    XAU_START,
    XAU_SYMBOL,
    xau_forward_record,
)

DEFAULT_BASE_URL = "http://127.0.0.1:5173"
INSTRUMENTS = (
    "BTC-USDT-SPOT",
    "ETH-USDT-SPOT",
    "BNB-USDT-SPOT",
    "SOL-USDT-SPOT",
    "XRP-USDT-SPOT",
)
# Candles per explicit refresh: the API bounds one refresh to 501 candles (and
# 90 days below 1d), so both 4h and 1d get 501 and EMA 500 warms up on both.
REFRESH_LIMITS = {"4h": 501, "1d": 501}
TIMEFRAME_SECONDS = {"4h": 14_400, "1d": 86_400}
REQUIRED_INDICATORS = (
    "ema-20",
    "ema-50",
    "ema-500",
    "atr-14",
    "bollinger-bands-20",
    "rsi-14",
)
# Indicators reported but not required, per timeframe (none: a 501-candle
# refresh warms up EMA 500 on 4h and 1d).
NOT_REQUIRED: dict[str, frozenset[str]] = {}
READ_PATHS = (
    ("decision journal read", "/api/research/decision-journal?limit=20"),
    (
        "strategy-signal read",
        "/api/research/strategy-signals?contract_id=C-026&schema_version=2&limit=20",
    ),
)
# The API refuses refreshes started less than one second apart.
REFRESH_PAUSE_SECONDS = 1.5
BUSY_WAIT_SECONDS = 5.0
BUSY_ATTEMPTS = 24
BUSY_CODES = (b"REFRESH_ALREADY_RUNNING", b"REFRESH_RATE_LIMITED")

# (method, url, headers, body) -> (status, response body)
Transport = Callable[[str, str, Mapping[str, str], bytes | None], tuple[int, bytes]]


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    ready: bool
    detail: str
    evidence: dict[str, Any] | None = None


def urllib_transport(
    method: str, url: str, headers: Mapping[str, str], body: bytes | None
) -> tuple[int, bytes]:
    """Plain HTTP to the loopback web server, ignoring any proxy settings."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(url, data=body, method=method)
    for key, value in headers.items():
        request.add_header(key, value)
    try:
        with opener.open(request, timeout=90) as response:
            return int(response.status), bytes(response.read())
    except urllib.error.HTTPError as exc:
        return int(exc.code), bytes(exc.read())


def _headers(*, origin: str | None, json_body: bool) -> dict[str, str]:
    headers = {"Accept": "application/json", "X-Correlation-ID": str(uuid.uuid4())}
    if json_body:
        headers["Content-Type"] = "application/json"
    if origin is not None:
        # Browsers send Origin on POST; same-origin GETs omit it.
        headers["Origin"] = origin
    return headers


def _problem_text(status: int, payload: bytes) -> str:
    try:
        problem = json.loads(payload)
    except ValueError:
        return f"HTTP {status}"
    if not isinstance(problem, dict):
        return f"HTTP {status}"
    parts = [str(problem[key]) for key in ("code", "title") if problem.get(key)]
    return f"HTTP {status}" + (f" ({'; '.join(parts)})" if parts else "")


# Candles per historical backfill window (each refresh is bounded to 501
# candles, and to 90 days below 1d).
BACKFILL_CANDLES = {"4h": 480, "1d": 501}


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def backfill_windows(
    timeframe: str, start: datetime, now: datetime
) -> list[tuple[datetime, datetime]]:
    """Fixed, aligned historical windows from ``start`` that end before the
    current refresh window; identical on every run."""
    step = timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
    width = step * BACKFILL_CANDLES[timeframe]
    end_ts = int(now.astimezone(UTC).timestamp()) // int(step.total_seconds())
    current_start = (
        datetime.fromtimestamp(end_ts * int(step.total_seconds()), UTC)
        - step * REFRESH_LIMITS[timeframe]
    )
    windows = []
    cursor = start
    while cursor < current_start:
        windows.append((cursor, min(cursor + width, current_start)))
        cursor += width
    return [(a, b) for a, b in windows if (b - a) >= step * 2]


def _covered(snapshot: Any, start: datetime, end: datetime) -> bool:
    if not isinstance(snapshot, dict):
        return False
    candles = snapshot.get("candles") or ()
    if (snapshot.get("data_quality") or {}).get("status") != "VALID" or not candles:
        return False
    first = datetime.fromisoformat(str(candles[0]["open_time"]).replace("Z", "+00:00"))
    last = datetime.fromisoformat(str(candles[-1]["close_time"]).replace("Z", "+00:00"))
    return first <= start and last >= end


def refresh_body(timeframe: str, now: datetime) -> dict[str, Any]:
    seconds = TIMEFRAME_SECONDS[timeframe]
    limit = REFRESH_LIMITS[timeframe]
    end_ts = int(now.astimezone(UTC).timestamp()) // seconds * seconds
    end = datetime.fromtimestamp(end_ts, UTC)
    start = end - timedelta(seconds=seconds * limit)
    return {
        "timeframe": timeframe,
        "coverage_start": start.isoformat().replace("+00:00", "Z"),
        "coverage_end": end.isoformat().replace("+00:00", "Z"),
        "limit": limit,
    }


def _snapshot_checks(
    label: str, timeframe: str, snapshot: Mapping[str, Any]
) -> list[CheckResult]:
    quality = snapshot.get("data_quality") or {}
    status = quality.get("status")
    context = snapshot.get("temporal_context")
    ready = status == "VALID" and context == "CURRENT"
    results = [
        CheckResult(
            f"{label} quality",
            ready,
            f"quality {status}, {context}, as of {snapshot.get('as_of')}, "
            f"snapshot {snapshot.get('snapshot_id')}",
        )
    ]
    indicators = snapshot.get("indicators") or {}
    missing = []
    notes = []
    for indicator in REQUIRED_INDICATORS:
        entry = indicators.get(indicator) or {}
        state = entry.get("status", "MISSING")
        if state == "AVAILABLE":
            continue
        reason = entry.get("reason_code")
        text = f"{indicator} {state}" + (f" ({reason})" if reason else "")
        if indicator in NOT_REQUIRED.get(timeframe, frozenset()):
            notes.append(f"{text}, not required on {timeframe}")
        else:
            missing.append(text)
    detail = "all required available" if not missing else "; ".join(missing)
    if notes:
        detail = f"{detail}; {'; '.join(notes)}"
    results.append(CheckResult(f"{label} indicators", not missing, detail))
    return results


def _waits_its_turn(transport: Transport, sleep: Callable[[float], None]) -> Transport:
    """The API runs one Spot refresh at a time and now refreshes 15m/1h data
    itself (E2, #516): a refresh it is too busy for is asked for again."""

    def call(
        method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> tuple[int, bytes]:
        status, payload = transport(method, url, headers, body)
        for _ in range(BUSY_ATTEMPTS):
            if (
                status != 429
                or not url.endswith("/refresh")
                or not any(code in payload for code in BUSY_CODES)
            ):
                break
            sleep(BUSY_WAIT_SECONDS)
            status, payload = transport(method, url, headers, body)
        return status, payload

    return call


def run_daily_check(
    *,
    base_url: str = DEFAULT_BASE_URL,
    transport: Transport = urllib_transport,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
    paxg_fetch: Callable[..., str] = fetch_klines,
    xau_data: Path | None = None,
    xau_margin_tiers: Path | None = None,
    futures_fetch: Callable[..., dict[str, str]] = fetch_futures_data,
    desk_futures: Path | None = None,
    recorder_pull: Callable[[], CheckResult] | None = None,
    recorder_archive: Callable[[], CheckResult] | None = None,
    events_data: Path | None = None,
    events_fetch: Callable[[str, dict[str, str | int]], bytes] | None = None,
    announcements_read: Callable[[], list[Any]] | None = None,
    vt_record_data: Path | None = None,
    vt_margin_tiers: Path | None = None,
    hand_record_data: Path | None = None,
    t1_paper_data: Path | None = None,
    order_flow_data: Path | None = None,
    all_hours_data: Path | None = None,
    backup: Callable[[], CheckResult] | None = None,
    record_files: Callable[[], CheckResult] | None = None,
) -> list[CheckResult]:
    transport = _waits_its_turn(transport, sleep)
    base = base_url.rstrip("/")
    parts = urlsplit(base)
    origin = f"{parts.scheme}://{parts.netloc}"
    results: list[CheckResult] = []
    first = True
    for timeframe in ("4h", "1d"):
        for instrument in INSTRUMENTS:
            label = f"{instrument} {timeframe}"
            if not first:
                sleep(REFRESH_PAUSE_SECONDS)
            first = False
            body = json.dumps(refresh_body(timeframe, now())).encode("utf-8")
            try:
                status, payload = transport(
                    "POST",
                    f"{base}/api/research/spot/{instrument}/refresh",
                    _headers(origin=origin, json_body=True),
                    body,
                )
            except OSError as exc:
                results.append(
                    CheckResult(f"{label} refresh", False, f"unreachable: {exc}")
                )
                continue
            if status != 200:
                results.append(
                    CheckResult(
                        f"{label} refresh", False, _problem_text(status, payload)
                    )
                )
                continue
            try:
                snapshot = json.loads(payload)
            except ValueError:
                snapshot = None
            if not isinstance(snapshot, dict):
                results.append(
                    CheckResult(f"{label} refresh", False, "unreadable response")
                )
                continue
            results.append(
                CheckResult(
                    f"{label} refresh",
                    True,
                    f"HTTP 200, {len(snapshot.get('candles') or ())} candles",
                )
            )
            results.extend(_snapshot_checks(label, timeframe, snapshot))
    for name, path in READ_PATHS:
        try:
            status, payload = transport(
                "GET", f"{base}{path}", _headers(origin=None, json_body=False), None
            )
        except OSError as exc:
            results.append(CheckResult(name, False, f"unreachable: {exc}"))
            continue
        detail = "HTTP 200" if status == 200 else _problem_text(status, payload)
        results.append(CheckResult(name, status == 200, detail))
    as_of = now()
    results.extend(_forward_checks(base, origin, transport, as_of, sleep))
    results.append(_paxg_forward_check(as_of, paxg_fetch))
    if xau_data is not None:
        results.append(
            _xau_forward_check(
                as_of, xau_data, xau_margin_tiers, futures_fetch, paxg_fetch
            )
        )
    if vt_record_data is not None:
        # vt-ema-paper-record-v1 (#516): VT-EMA on paper, BTC and ETH perps.
        results.append(
            vt_record_check(as_of, vt_record_data, vt_margin_tiers, futures_fetch)
        )
    if (
        hand_record_data is not None
        and (hand_record_data / hand_record.FREEZE_FILE).is_file()
    ):
        # hand-paper-record-v1 (#516): only once its freeze record exists.
        results.append(hand_record_check(as_of, hand_record_data, futures_fetch))
    if t1_paper_data is not None:
        results.append(t1_paper_check(as_of, t1_paper_data))
    if order_flow_data is not None and (order_flow_data / "start.json").is_file():
        # order-flow-paper-v1 (#516): only once the owner's start is recorded.
        results.append(order_flow_check(as_of, order_flow_data))
    if all_hours_data is not None and (all_hours_data / "start.json").is_file():
        # all-hours-paper-record-v1 (#516): the same.
        results.append(all_hours_check(as_of, all_hours_data))
    if desk_futures is not None:
        # #675: the desk's Futures research data, once a day, per symbol.
        results.extend(
            CheckResult(*item)
            for item in desk_futures_results(desk_futures, as_of, futures_fetch)
        )
    if events_data is not None:
        # #516 event calendar PR 3: announcement capture + forward reactions.
        results.extend(
            event_reaction_checks(
                events_data, as_of, announcements_read, events_fetch, sleep
            )
        )
    if recorder_pull is not None:
        # #699: copy new OF5 recorder summaries, when the pull is configured.
        results.append(recorder_pull())
    if recorder_archive is not None:
        # owner-answer:recorder-fields 1: archive finished raw days locally.
        results.append(recorder_archive())
    if backup is not None:
        # #516: is the nightly database backup there, recent and not too big?
        results.append(backup())
    if record_files is not None:
        results.append(record_files())  # its own line, folder and log
    results.extend(signal_engine_checks(base, origin, transport))
    results.append(signal_outcome_check(base, origin, transport))
    return results


def _read_announcements_live() -> list[Any]:
    import asyncio

    from trading_platform_api.research.announcements import (
        TIMEOUT_SECONDS,
        fetch_announcements,
    )

    async def read() -> list[Any]:
        async with httpx.AsyncClient(
            timeout=TIMEOUT_SECONDS, follow_redirects=False
        ) as client:
            return await fetch_announcements(client)

    return asyncio.run(read())


def event_reaction_checks(
    root: Path,
    now: datetime,
    read: Callable[[], list[Any]] | None,
    fetch: Callable[[str, dict[str, str | int]], bytes] | None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[CheckResult]:
    """Two report lines: announcement capture (best-effort) and reactions.

    Descriptive only (owner-answer:event-impact-analysis): nothing here is a
    trading rule or feeds the signal engine. An unavailable announcement
    reader is reported but never a PROBLEM (best-effort, never blocking).
    """
    from trading_platform_api.research import event_reactions
    from trading_platform_api.research.event_calendar import (
        EventCalendarError,
        load_calendar,
    )

    capture_name = "binance announcements capture (best-effort, news — not evidence)"
    reactions_name = "event reactions (descriptive — not evidence)"
    results: list[CheckResult] = []
    try:
        run = event_reactions.capture_announcements(
            root, read or _read_announcements_live, now
        )
    except (OSError, ValueError) as exc:
        results.append(
            CheckResult(
                capture_name, False, f"capture failed ({type(exc).__name__}: {exc})"
            )
        )
    else:
        if run["status"] == "AVAILABLE":
            detail = f"read {run['read']}, new {run['new']}"
        else:
            detail = (
                f"announcements unavailable — {run['reason']}: {run['detail']} "
                "(best-effort; recorded, nothing invented)"
            )
        results.append(CheckResult(capture_name, True, detail))
    try:
        calendar = load_calendar()
        if fetch is None:
            with httpx.Client(timeout=20.0, follow_redirects=False) as client:
                counts = event_reactions.run_reactions(
                    root, calendar, event_reactions.httpx_fetch(client, sleep), now
                )
        else:
            counts = event_reactions.run_reactions(root, calendar, fetch, now)
    except (OSError, ValueError, KeyError, TypeError, EventCalendarError) as exc:
        results.append(
            CheckResult(reactions_name, False, f"not run ({type(exc).__name__}: {exc})")
        )
        return results
    detail = (
        f"done {counts['done_total']} (new {len(counts['measured'])}), "
        f"pending {counts['pending']}, incomplete {len(counts['incomplete'])}, "
        f"failed {len(counts['failed'])}"
        + (f", deferred to next run {counts['deferred']}" if counts["deferred"] else "")
        + (f"; failed: {'; '.join(counts['failed'])}" if counts["failed"] else "")
    )
    results.append(CheckResult(reactions_name, not counts["failed"], detail))
    return results


def _xau_forward_check(
    now: datetime,
    root: Path,
    margin_path: Path | None,
    futures_fetch: Callable[..., dict[str, str]],
    paxg_fetch: Callable[..., str],
) -> CheckResult:
    """R1 on the XAUUSDT perpetual (#633): fetch, validate, store, evaluate.

    Every dataset is fetched and validated before any file is written, so a
    failed run never leaves a mix of old and new files. The files go to
    ``root/um-futures`` (owner-answer:xau-r1-engine), where the OF2 loader
    re-validates them on every read.
    """
    from trading_platform_api.futures_api import load_dataset

    name = "forward stage XAUUSDT ema-cross-1d v1 (R1, perpetual, research only)"
    try:
        documents: dict[str, str] = {}
        for interval, mark in (("1d", False), ("1h", True)):
            fetched = futures_fetch(
                symbol=XAU_SYMBOL,
                start=XAU_HISTORY_START,
                now=now,
                include_mark=mark,
                interval=interval,
            )
            for dataset, document in fetched.items():
                stated = document.split(" interval=", 1)[1].split()[0]
                documents[f"{XAU_SYMBOL}_{dataset}_{stated}.csv"] = document
        paxg_1h = parse_candle_csv(
            paxg_fetch(
                symbol=PAXG_SYMBOL,
                timeframe="1h",
                start=XAU_HISTORY_START,
                research_only=True,
                allow_exchange_short=True,
                now=now,
            ),
            research_only=True,
            allow_exchange_short=True,
        )
        paxg_1d = parse_candle_csv(
            paxg_fetch(
                symbol=PAXG_SYMBOL,
                timeframe="1d",
                start=XAU_START,
                research_only=True,
                now=now,
            ),
            research_only=True,
        )
        margins = (
            None
            if margin_path is None
            else load_margin_schedule(margin_path, (XAU_SYMBOL,))
        )
        folder = root / "um-futures"
        # #671: a stored funding file is never rewritten shorter (decided
        # before any file is written; a conflict fails the check closed).
        kept = {
            filename
            for filename, document in documents.items()
            if "_funding_" in filename
            and keep_stored_funding(folder / filename, document)
        }
        folder.mkdir(parents=True, exist_ok=True)
        for filename, document in sorted(documents.items()):
            if filename not in kept:
                (folder / filename).write_text(document, encoding="utf-8", newline="\n")
        if margin_path is not None:
            # The engine (API) reads the same tier file next to the data (#633).
            (root / "xau-margin-tiers.json").write_bytes(margin_path.read_bytes())
        record = xau_forward_record(
            load_dataset(root, XAU_SYMBOL, "klines", "1d"),
            load_dataset(root, XAU_SYMBOL, "mark", "1h"),
            load_dataset(root, XAU_SYMBOL, "funding"),
            start=XAU_START,
            as_of=now,
            margins=margins,
            margin_source=None
            if margins is None
            else {
                "source": margins.source,
                "retrieved_at": margins.retrieved_at.isoformat(),
                "content_sha256": margins.content_sha256,
            },
            perp_1h=load_dataset(root, XAU_SYMBOL, "klines", "1h"),
            paxg_1h=paxg_1h,
            paxg_1d=paxg_1d,
        )
    except (
        httpx.HTTPError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        ArithmeticError,
        CandleDataError,
        StudyError,
    ) as exc:
        return CheckResult(
            name,
            False,
            f"XAUUSDT research data unavailable ({type(exc).__name__}: {exc})",
        )
    detail = (
        f"{record['stage']} ({record['reason']}), "
        f"{record['closed_trades']} closed SIMULATED trades, "
        f"liquidation check {record.get('liquidation_check', 'NOT_NEEDED')}"
    )
    return CheckResult(name, True, detail, record)


def _without_a_figure(record: Mapping[str, Any]) -> str | None:
    """A paper record's words while no day is worked out; None once one is. A missing
    or faulty first day is named as such, never as a plain "No result yet"."""
    if record["computed_through"] is not None:
        return None
    if record["status"] == "WAITING_FOR_FIRST_DAY":
        return "WAITING_FOR_FIRST_DAY: No result yet"
    return (
        f"{record['status']}: no result, because no day could be worked out. "
        f"{record['status_reason']}"
    )


def vt_record_check(
    now: datetime,
    root: Path,
    margin_path: Path | None,
    futures_fetch: Callable[..., dict[str, str]],
) -> CheckResult:
    """``vt-ema-paper-record-v1`` (#516): fetch, validate, store, compute.

    BTCUSDT and ETHUSDT perpetuals: 1d klines from the study's warm-up start
    (2019-12-01) for the signals; 1h klines, 1h marks and funding from the
    record's start (2026-12-28). Everything is fetched and validated before any
    file is written. The files go to ``root/um-futures``, where the API's
    loader re-validates them on every read; the margin tiers are copied next
    to them, and ``first-run.json`` is written once, on the first stored run.
    The margin file is the record's own copy of F-VT's tier-1 values with the
    dates of ``owner-answer:vt-record-margin-dates`` (2026-12-28 to 2028-01-01).
    """
    name = f"{vt_record.RECORD_ID} (VT-EMA on paper, BTCUSDT and ETHUSDT perps)"
    if now < vt_record.START + timedelta(hours=1):
        return CheckResult(
            name,
            True,
            f"waiting for the start {vt_record.START.isoformat()}; nothing fetched",
        )
    try:
        if margin_path is None:
            raise FileNotFoundError("no margin tier file given (--vt-margin-tiers)")
        # owner-answer:vt-record-margin-dates: the record's own copy, built
        # before any file is written (a missing source or row fails closed).
        margin_document = vt_record.record_margin_document(margin_path)
        documents: dict[str, str] = {}
        for symbol in vt_record.SYMBOLS:
            for interval, start, keep in (
                ("1d", vt_record.HISTORY_START, ("klines",)),
                ("1h", vt_record.START, ("klines", "mark", "funding")),
            ):
                fetched = futures_fetch(
                    symbol=symbol,
                    start=start,
                    now=now,
                    include_mark=interval == "1h",
                    interval=interval,
                    perp_only=True,
                    no_premium=True,
                )
                for dataset in keep:
                    document = fetched[dataset]
                    stated = document.split(" interval=", 1)[1].split()[0]
                    documents[f"{symbol}_{dataset}_{stated}.csv"] = document
        folder = root / "um-futures"
        kept = {
            filename
            for filename, document in documents.items()
            if "_funding_" in filename
            and keep_stored_funding(folder / filename, document)
        }
        folder.mkdir(parents=True, exist_ok=True)
        for filename, document in sorted(documents.items()):
            if filename not in kept:
                (folder / filename).write_text(document, encoding="utf-8", newline="\n")
        (root / vt_record.MARGIN_FILE).write_text(
            margin_document, encoding="utf-8", newline="\n"
        )
        first = root / vt_record.FIRST_RUN_FILE
        if not first.exists():
            first.write_text(
                json.dumps({"first_run_at": now.astimezone(UTC).isoformat()}, indent=2)
                + "\n",
                encoding="utf-8",
            )
        coins, margins = vt_record.load_inputs(root)
        record = vt_record.paper_record(
            coins, margins, as_of=now, first_run=vt_record.read_first_run(root)
        )
    except (
        httpx.HTTPError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        ArithmeticError,
        CandleDataError,
        StudyError,
    ) as exc:
        return CheckResult(
            name,
            False,
            f"record data unavailable ({type(exc).__name__}: {exc})",
        )
    book = record.get("book") or {}
    detail = _without_a_figure(record) or (
        f"{record['status']} through {record['computed_through']}: total "
        f"{book.get('total_return_after_costs_pct')}% after costs"
    )
    detail += f" ({vt_record.LABEL})"
    ready = record["status"] in {"RECORDING", "STOPPED", "WAITING_FOR_FIRST_DAY"}
    return CheckResult(name, ready, detail, record)


def t1_paper_check(now: datetime, folder: Path) -> CheckResult:
    """The status line of ``t1-10-against-30-paper-v1``. The record runs by itself, from
    its own checkout at its frozen commit: this only reads the status file it leaves,
    and says when its daily step did not run. Nothing is fetched, reckoned or written."""
    from trading_platform_api.research import broad_t1_paper_record as t1_paper

    name = f"{t1_paper.STUDY} (paper record, simulated)"
    try:
        if not (folder / t1_paper.FREEZE).is_file():
            return CheckResult(name, False, "no freeze record in the folder given")
        if not (folder / t1_paper.START).is_file():
            return CheckResult(name, True, "frozen, not started")
        if not (folder / t1_paper.STATUS).is_file():
            return CheckResult(name, False, "started, but its daily step never ran")
        status = json.loads((folder / t1_paper.STATUS).read_bytes())
        if status["record_id"] != t1_paper.STUDY:
            return CheckResult(name, False, "the status file is of another record")
        said = t1_paper.line_of(status).removeprefix(f"{t1_paper.STUDY}: ")
        old = now - datetime.fromisoformat(status["ran_at"])
        state = status["status"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        # An OSError's own text names the folder.
        return CheckResult(name, False, f"not readable ({type(exc).__name__})")
    problems = []
    if state not in ("DECIDED", "DISCONTINUED"):
        if old > T1_PAPER_MAX_AGE:
            hours = old / timedelta(hours=1)
            problems.append(f"its daily step last ran {hours:.0f} hours ago")
        if old < -timedelta(minutes=5):
            problems.append("its last run is dated in the future")
        if state == "BEHIND":
            problems.append("an open gap or a failed fetch holds it up")
    return CheckResult(name, not problems, "; ".join([*problems, said]))


def hand_record_check(
    now: datetime, root: Path, futures_fetch: Callable[..., dict[str, str]]
) -> CheckResult:
    """``hand-paper-record-v1`` (#516): fetch, validate, store, compute.

    The seven design coins' perpetuals: 15m and 1h klines and funding, from the warm-up
    (150 days before the start named in ``freeze.json``). Everything is fetched and
    validated before any file is written; the API's loader re-validates the files on
    every read. Each run adds one line to ``runs.jsonl`` (days without one are shown as
    "not running"). The warm-up candles are stored as candles only: no result of them is
    computed, stored or shown.
    """
    name = f"{hand_record.RECORD_ID} ({hand_record.LABEL})"
    try:
        frozen = hand_record.read_freeze((root / hand_record.FREEZE_FILE).read_bytes())
        start = datetime.fromtimestamp(frozen.start / 1000, UTC)
        if now < start + timedelta(hours=1):
            return CheckResult(
                name,
                True,
                f"waiting for the start {start.isoformat()}; nothing fetched",
            )
        warm = datetime.fromtimestamp(frozen.warm_up_from / 1000, UTC)
        documents: dict[str, str] = {}
        for symbol in hand_record.COINS:
            for interval, keep in (("15m", ("klines",)), ("1h", ("klines", "funding"))):
                fetched = futures_fetch(
                    symbol=symbol,
                    start=warm,
                    now=now,
                    include_mark=False,
                    interval=interval,
                    perp_only=True,
                    no_premium=True,
                )
                for dataset in keep:
                    document = fetched[dataset]
                    stated = document.split(" interval=", 1)[1].split()[0]
                    documents[f"{symbol}_{dataset}_{stated}.csv"] = document
        folder = root / "um-futures"
        kept = {
            filename
            for filename, document in documents.items()
            if "_funding_" in filename
            and keep_stored_funding(folder / filename, document)
        }
        folder.mkdir(parents=True, exist_ok=True)
        for filename, document in sorted(documents.items()):
            if filename not in kept:
                (folder / filename).write_text(document, encoding="utf-8", newline="\n")
        with (root / hand_record.RUNS_FILE).open(
            "a", encoding="utf-8", newline="\n"
        ) as log:
            log.write(json.dumps({"ran_at": now.astimezone(UTC).isoformat()}) + "\n")
        record = hand_record.paper_record(
            hand_record.load_inputs(root),
            frozen,
            as_of=now,
            runs=hand_record.read_runs(root),
        )
    except (
        httpx.HTTPError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        ArithmeticError,
        CandleDataError,
        StudyError,
        ReadOnlyError,
    ) as exc:
        # Only messages about fetching and this record's files: an engine message may
        # name a candle of the warm-up.
        said = f": {exc}" if isinstance(exc, StudyError | CandleDataError) else ""
        return CheckResult(
            name, False, f"record data unavailable ({type(exc).__name__}{said})"
        )
    # The main result is the hand view (hand-paper-record-v1, all-weather-plan-v2).
    group = (record.get("main_result") or {}).get("group") or {}
    detail = _without_a_figure(record) or (
        f"{record['status']} through {record['computed_through']}: group "
        f"{group.get('result_after_costs_1_5x_usdt')} USDT "
        f"({group.get('result_after_costs_1_5x_pct')}%) after 1.5x costs, hand view"
    )
    ready = record["status"] in {"RECORDING", "STOPPED", "WAITING_FOR_FIRST_DAY"}
    return CheckResult(name, ready, detail, record)


SIGNAL_ENGINE_PATH = "/api/research/signal-engine/run"
_RECORDED = {"STORED", "ALREADY_RECORDED"}


def order_flow_check(now: datetime, root: Path) -> CheckResult:
    """One line on ``order-flow-paper-v1`` (#516): is the live program there, and has the
    daily check followed? From its own files only; nothing is fetched or judged. The
    check of a day runs after this one, so it may be one day behind."""
    name = "order-flow-paper-v1 (live order-flow signals on paper)"
    try:
        start = json.loads((root / "start.json").read_text("utf-8"))
        first = date.fromisoformat(start["from"])
        until = date.fromisoformat(start["until"])
        word = {"REHEARSAL": "rehearsal", "RECORD": "record"}[start["mode"]]
        problems: list[str] = []
        said = [f"{word} from {first} up to, not including, {until}"]
        if (root / "stop.json").is_file():
            at = json.loads((root / "stop.json").read_text("utf-8"))["at_ms"]
            stopped = datetime.fromtimestamp(at / 1000, UTC)
            until = min(until, stopped.date() + timedelta(days=1))
            said.append(f"stopped by the owner at {stopped:%Y-%m-%d %H:%M} UTC")
        if now.date() < until:
            health = root / "live" / "health.json"
            state = json.loads(health.read_text("utf-8")) if health.is_file() else {}
            updated = state.get("updated_at")
            lead_in = root / "exchange" / f"lead-in-{first}.json"
            if now.date() >= first and not lead_in.is_file():
                why = state.get("lead_in_problem") or state.get("waiting_for")
                why = why or "not written yet"
                problems.append(f"the lead-in file is still missing: {why}")
            if updated is None:
                problems.append("the live program has not run yet")
            else:
                seen = datetime.fromtimestamp(updated / 1000, UTC)
                said.append(f"live program last seen {seen:%Y-%m-%d %H:%M} UTC")
                if now - seen > timedelta(minutes=5):
                    problems.append("the live program is not running")
        due = min(now.date() - timedelta(days=2), until - timedelta(days=1))
        if due >= first:
            checked = root / "check" / "now.json"
            last = (
                date.fromisoformat(json.loads(checked.read_text("utf-8"))["last_check"])
                if checked.is_file()
                else None
            )
            said.append(f"last day checked: {last or 'none'}")
            if last is None or last < due:
                problems.append(f"the daily check is behind, it should have {due}")
    except (OSError, ValueError, LookupError, TypeError, OverflowError) as exc:
        return CheckResult(name, False, f"its files do not read ({type(exc).__name__})")
    return CheckResult(name, not problems, "; ".join([*said, *problems]))


def all_hours_check(now: datetime, root: Path) -> CheckResult:
    """One line on ``all-hours-paper-record-v1`` (#516): does its program run, and has it
    every price? From ``status.json`` alone, which holds no result and no number of
    trades. A program that refuses to run leaves the file as it was, so its age counts."""
    name = "all-hours-paper-record-v1 (T1, R2 and T3 on paper at all hours)"
    try:
        path = root / "status.json"
        if not path.is_file():
            return CheckResult(name, False, "started, but its program has not run yet")
        said = json.loads(path.read_text("utf-8"))
        status, ran_at = str(said["status"]), datetime.fromisoformat(said["ran_at"])
        parts = [f"{status}, last run {ran_at:%Y-%m-%d %H:%M} UTC"]
        if said.get("last_round"):
            parts.append(f"counted to {said['last_round']}")
        if status in ("ENDED", "STOPPED"):
            return CheckResult(name, True, "; ".join(parts))
        problems = []
        if status.startswith(("REFUSED", "ROUND_FAILED")):
            problems.append("its program does not go on")
        if now - ran_at > timedelta(minutes=45):
            problems.append("its program is not running")
        if said.get("last_round"):
            behind = now - datetime.fromisoformat(said["last_round"])
            if behind > timedelta(minutes=75):
                problems.append("its last round is too old")
        if said.get("fetch_failed"):
            problems.append(f"not fetched: {', '.join(said['fetch_failed'])}")
        waiting = said.get("not_in_yet") or {}
        if waiting:
            each = ", ".join(f"{what}: {count}" for what, count in waiting.items())
            parts.append(f"prices or payments not in yet: {each}")
        if said.get("provisional_from"):
            parts.append(f"provisional from {said['provisional_from']}")
        if abs(said.get("clock_ahead_ms") or 0) > 60_000:
            problems.append("this computer's clock is more than 60 seconds off")
    except (OSError, ValueError, LookupError, TypeError) as exc:
        return CheckResult(name, False, f"its files do not read ({type(exc).__name__})")
    return CheckResult(name, not problems, "; ".join([*parts, *problems]))


def signal_engine_checks(
    base: str, origin: str, transport: Transport
) -> list[CheckResult]:
    """Run the signal engine once; one check per strategy x pair evaluation.

    NO_TRADE is a normal, READY outcome. UNAVAILABLE and CONFLICT are PROBLEMs.
    """
    name = "signal engine run"
    try:
        status, payload = transport(
            "POST",
            f"{base}{SIGNAL_ENGINE_PATH}",
            _headers(origin=origin, json_body=False),
            None,
        )
    except OSError as exc:
        return [CheckResult(name, False, f"unreachable: {exc}")]
    if status != 200:
        return [CheckResult(name, False, _problem_text(status, payload))]
    try:
        items = json.loads(payload)["items"]
        results = []
        for item in items:
            reasons = ", ".join(item.get("reason_codes") or ()) or "none"
            label = (
                f"signal {item['strategy_id']} v{item['version']} "
                f"{item['instrument_id']} {item['timeframe']}"
            )
            if item["status"] in _RECORDED:
                detail = (
                    f"{item['status']}: {item['side']} at "
                    f"{item['candle_close_time']}, stage {item['validation_stage']}, "
                    f"actionable {str(item['actionable']).lower()}; reasons {reasons}"
                )
            else:
                detail = f"{item['status']}; reasons {reasons}"
            results.append(CheckResult(label, item["status"] in _RECORDED, detail))
    except (ValueError, KeyError, TypeError):
        return [CheckResult(name, False, "unreadable response")]
    return results or [CheckResult(name, False, "no evaluations returned")]


SIGNAL_OUTCOMES_PATH = "/api/research/signal-outcomes/run"


def signal_outcome_check(base: str, origin: str, transport: Transport) -> CheckResult:
    """LM1a (#650): append the outcome of every signal whose candles closed.

    Pending outcomes (open trades, horizons not reached) are normal. An
    unresolvable signal (inputs contradict it) is a PROBLEM to look at.
    """
    name = "signal outcomes (research - not proven)"
    try:
        status, payload = transport(
            "POST",
            f"{base}{SIGNAL_OUTCOMES_PATH}",
            _headers(origin=origin, json_body=False),
            None,
        )
    except OSError as exc:
        return CheckResult(name, False, f"unreachable: {exc}")
    if status != 200:
        return CheckResult(name, False, _problem_text(status, payload))
    try:
        body = json.loads(payload)
        counts = body["counts"]
        reasons = ", ".join(f"{k} {v}" for k, v in body["reasons"].items()) or "none"
        detail = (
            f"{counts['STORED']} stored, {counts['PENDING']} pending, "
            f"{counts['UNRESOLVABLE']} unresolvable of {body['examined']} "
            f"signals; reasons {reasons}"
        )
        return CheckResult(name, counts["UNRESOLVABLE"] == 0, detail, body)
    except (ValueError, KeyError, TypeError):
        return CheckResult(name, False, "unreadable response")


def _paxg_forward_check(now: datetime, fetch: Callable[..., str]) -> CheckResult:
    name = "forward stage PAXGUSDT ema-cross-1d v1 (research only)"
    try:
        document = fetch(
            symbol=PAXG_SYMBOL,
            timeframe="1d",
            start=PAXG_HISTORY_START,
            research_only=True,
            now=now,
        )
        record = paxg_forward_record(parse_candle_csv(document, research_only=True))
    except (
        httpx.HTTPError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        ArithmeticError,
    ) as exc:
        return CheckResult(
            name, False, f"PAXG research data unavailable ({type(exc).__name__})"
        )
    detail = (
        f"{record['stage']} ({record['reason']}), "
        f"{record['closed_trades']} closed SIMULATED trades"
    )
    return CheckResult(name, True, detail, record)


def _forward_checks(
    base: str,
    origin: str,
    transport: Transport,
    now: datetime,
    sleep: Callable[[float], None],
) -> list[CheckResult]:
    results: list[CheckResult] = []
    for strategy_id, strategy in FORWARD_STRATEGIES.items():
        timeframe = V2_STRATEGIES[strategy_id][0]
        start = history_start(strategy)
        for instrument in INSTRUMENTS:
            for low, high in backfill_windows(timeframe, start, now):
                label = f"{instrument} {timeframe} history {_iso(low)[:10]}"
                query = f"timeframe={timeframe}&limit=501&as_of={quote(_iso(high))}"
                try:
                    status, payload = transport(
                        "GET",
                        f"{base}/api/research/spot/{instrument}/candles?{query}",
                        _headers(origin=None, json_body=False),
                        None,
                    )
                    snapshot = json.loads(payload) if status == 200 else None
                except (OSError, ValueError):
                    snapshot = None
                if _covered(snapshot, low, high):
                    continue
                sleep(REFRESH_PAUSE_SECONDS)
                body = {
                    "timeframe": timeframe,
                    "coverage_start": _iso(low),
                    "coverage_end": _iso(high),
                    "limit": int((high - low).total_seconds())
                    // TIMEFRAME_SECONDS[timeframe],
                }
                try:
                    status, payload = transport(
                        "POST",
                        f"{base}/api/research/spot/{instrument}/refresh",
                        _headers(origin=origin, json_body=True),
                        json.dumps(body).encode("utf-8"),
                    )
                except OSError as exc:
                    results.append(CheckResult(label, False, f"unreachable: {exc}"))
                    continue
                detail = (
                    "backfilled (HTTP 200)"
                    if status == 200
                    else _problem_text(status, payload)
                )
                results.append(CheckResult(label, status == 200, detail))
        name = f"forward stage {strategy_id} v{strategy.version}"
        try:
            status, payload = transport(
                "GET",
                f"{base}/api/research/forward/{strategy_id}?version={strategy.version}",
                _headers(origin=None, json_body=False),
                None,
            )
        except OSError as exc:
            results.append(CheckResult(name, False, f"unreachable: {exc}"))
            continue
        if status != 200:
            results.append(CheckResult(name, False, _problem_text(status, payload)))
            continue
        try:
            record = json.loads(payload)
            detail = (
                f"{record['stage']} ({record['reason']}), "
                f"{record['forward']['closed_trades']} closed SIMULATED trades"
            )
        except (ValueError, KeyError, TypeError):
            results.append(CheckResult(name, False, "unreadable response"))
            continue
        results.append(CheckResult(name, True, detail))
    return results


def to_markdown(
    results: list[CheckResult], *, generated_at: datetime, base_url: str
) -> str:
    overall = "READY" if all(item.ready for item in results) else "PROBLEM"
    problems = sum(1 for item in results if not item.ready)
    lines = [
        f"# Daily research check {generated_at.astimezone(UTC):%Y-%m-%d}",
        "",
        f"- Overall: **{overall}** ({problems} problem(s), {len(results)} checks)",
        f"- Run at: {generated_at.astimezone(UTC).isoformat()}",
        f"- Local API: {base_url}",
        "- Scope: explicit refresh and reads, plus SIMULATED research signal "
        "records from the signal engine; no decision, journal entry, outcome "
        "or order was recorded.",
        "",
        "| Check | Result | Detail |",
        "|---|---|---|",
    ]
    for item in results:
        result = "READY" if item.ready else "PROBLEM"
        detail = item.detail.replace("|", "\\|")
        lines.append(f"| {item.name} | {result} | {detail} |")
    for item in results:
        if item.evidence is not None:
            lines.extend(
                [
                    "",
                    f"## {item.name} evidence",
                    "",
                    "```json",
                    json.dumps(_jsonable(item.evidence), indent=2, sort_keys=True),
                    "```",
                ]
            )
    return "\n".join(lines) + "\n"


def write_report(
    results: list[CheckResult],
    *,
    out: Path,
    generated_at: datetime,
    base_url: str,
) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"daily-check-{generated_at.astimezone(UTC):%Y-%m-%d}.md"
    path.write_text(
        to_markdown(results, generated_at=generated_at, base_url=base_url),
        encoding="utf-8",
    )
    return path


T1_PAPER_MAX_AGE = timedelta(hours=26)  # its step runs once a day
BACKUP_MAX_AGE = timedelta(hours=24)
# The backup program refuses a file above 1 GiB; warn well before that.
BACKUP_WARN_BYTES = 800 * 10**6
RECORDS_WARN_BYTES = 100 * 10**6
_BACKUP_STAMP = r"-(\d{8}T\d{6})Z\.zip"
_BACKUP_FIELD = re.compile(r"(?<!\S)(status|exit|drive)=([\w-]+)", re.IGNORECASE)


def _known(word: str) -> str:
    """Only the agreed words reach the report, never other text from the log."""
    return word if word in ("OK", "FAILED") else "unknown"


def _backup_log(log: Path) -> tuple[str | None, str | None]:
    """The last attempt (None: it was OK) and the last Drive copy, from the log.

    One line per attempt, ``status=OK exit=0`` when good. Other fields are not
    read, and SKIP lines are no attempt. ``drive=`` counts only from the last
    good backup on, so an older copy never stands in for a missing one.
    ``status=WARNING`` is a record file that was made, but needs a look."""
    raw = log.read_bytes()
    # Windows PowerShell can mix UTF-16 and UTF-8 lines in one file. The fields are
    # ASCII, so without zero bytes and byte-order marks all of it reads as UTF-8.
    for mark in (b"\0", b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff"):
        raw = raw.replace(mark, b"")
    attempt: str | None = "no attempt in the log"
    drive: str | None = None
    for line in raw.decode("utf-8", "replace").splitlines():
        fields = {k.lower(): v.upper() for k, v in _BACKUP_FIELD.findall(line)}
        status = fields.get("status", "SKIP")
        if not status.startswith("SKIP"):
            code = fields.get("exit", "0")
            attempt = None
            if status == "WARNING" or (status == "OK" and code == "0"):
                drive = None
            if status == "WARNING":
                attempt = "the last attempt made a file with warnings: see its output"
            elif status != "OK" or code != "0":
                if not re.fullmatch(r"-?\d{1,10}", code):
                    code = "unknown"
                attempt = (
                    f"the last attempt failed (status={_known(status)} exit={code})"
                )
        if not fields.get("drive", "SKIP").startswith("SKIP"):
            drive = _known(fields["drive"])
    return attempt, drive


def backup_check(folder: Path | None, log: Path | None, now: datetime) -> CheckResult:
    """One line on the nightly database backup, from names, sizes and its log.

    Opens no backup and needs no database or key. The line never names a folder."""
    name = "database backup"
    if folder is None and log is None:
        return CheckResult(
            name, True, "NOT CHECKED: --backup-dir and --backup-log are not set"
        )
    if folder is None or log is None:
        return CheckResult(
            name, False, "not checked: --backup-dir and --backup-log go together"
        )
    return _backup_line(
        name,
        folder,
        "daily/*/*/*/",
        "daily",
        log,
        now,
        BACKUP_WARN_BYTES,
        "above 1 GiB none is made",
    )


def record_files_check(
    folder: Path | None, log: Path | None, now: datetime
) -> CheckResult:
    """The same line for the nightly file of the small records, which has a folder
    and a log of its own: neither backup can stand in for, or blame, the other."""
    name = "record files backup"
    if log is None:
        return CheckResult(name, True, "NOT CHECKED: --records-log is not set")
    if folder is None:
        return CheckResult(
            name, False, "not checked: --records-log needs --backup-dir too"
        )
    return _backup_line(
        name,
        folder,
        "record-files/*/*/*/",
        "records",
        log,
        now,
        RECORDS_WARN_BYTES,
        "far more than the records need",
    )


def _backup_line(
    name: str,
    folder: Path,
    days: str,
    prefix: str,
    log: Path,
    now: datetime,
    warn_bytes: int,
    why: str,
) -> CheckResult:
    problems: list[str] = []
    parts: list[str] = []
    try:
        if not folder.is_dir():
            problems.append("the backup folder is not there")
        else:
            found = [
                (match[1], path)
                for path in folder.glob(f"{days}{prefix}-*.zip")
                if (match := re.fullmatch(prefix + _BACKUP_STAMP, path.name))
            ]
            if not found:
                problems.append("no backup file found")
            else:
                stamp, newest = max(found)
                made = datetime.strptime(stamp, "%Y%m%dT%H%M%S").replace(tzinfo=UTC)
                size = newest.stat().st_size
                hours = (now - made) / timedelta(hours=1)
                parts.append(
                    f"last backup {made:%Y-%m-%d %H:%M} UTC, {hours:.1f} hours old, "
                    f"{size / 10**6:.0f} MB"
                )
                if now - made > BACKUP_MAX_AGE:
                    problems.append("the last backup is over 24 hours old")
                if made > now + timedelta(minutes=5):
                    problems.append("the last backup is dated in the future")
                if size == 0:
                    problems.append("the last backup is empty")
                if size > warn_bytes:
                    problems.append(
                        f"the last backup is above {warn_bytes // 10**6} MB ({why})"
                    )
    except (OSError, ValueError) as exc:
        # An OSError's own text names the folder.
        problems.append(f"the backup files could not be read ({type(exc).__name__})")
    try:
        attempt, drive = _backup_log(log)
    except OSError as exc:
        problems.append(f"the backup log could not be read ({type(exc).__name__})")
    else:
        if attempt is not None:
            problems.append(attempt)
        else:
            parts.append("last attempt OK")
        if drive is not None and drive != "OK":
            problems.append(f"the last Google Drive copy failed (drive={drive})")
        else:
            parts.append(f"Google Drive copy {drive or 'not in the log'}")
    return CheckResult(name, not problems, "; ".join(problems + parts))


def recorder_archive_check(
    root: Path, transport: Any, now: datetime | None = None
) -> CheckResult:
    """One daily-check line for the raw-day archive (never names the server).

    PROBLEM when free space is under the 20 GB floor, a day was refused or
    rejected, or a finished server day older than 5 days is not archived."""
    from trading_platform_api.recorder.archive import FLOOR_BYTES, STALE_DAYS, archive
    from trading_platform_api.recorder.pull import PullError

    name = "recorder raw archive (OF5 raw days, recorded — not evidence)"
    try:
        status = archive(transport, root, now or datetime.now(UTC))
    except (PullError, OSError) as exc:
        return CheckResult(name, False, f"archive failed (nothing deleted): {exc}")
    results = status["results"]
    done = [r["day"] for r in results if r["status"] == "ARCHIVED"]
    failed = [r for r in results if r["status"] in ("REFUSED", "REJECTED")]
    days = status["archived_days"]
    span = f" ({days[0]} .. {days[-1]})" if days else ""
    parts = [
        f"archived {len(done)} day(s) this run"
        + (f" ({', '.join(done)})" if done else ""),
        f"{len(days)} day(s) in the archive{span}",
        f"free {status['free_bytes'] / 10**9:.1f} GB (floor {FLOOR_BYTES // 10**9} GB)",
    ]
    problems = [
        f"{r['day']} {r['status']} {r.get('detail', '')}".strip() for r in failed
    ]
    if status["below_floor"]:
        problems.append(f"FREE SPACE BELOW THE {FLOOR_BYTES // 10**9} GB FLOOR")
    if status["stale_unarchived"]:
        problems.append(
            f"not archived, older than {STALE_DAYS} days: "
            + ", ".join(status["stale_unarchived"])
        )
    return CheckResult(name, not problems, "; ".join(problems + parts))


def recorder_pull_check(dest: Path, transport: Any) -> CheckResult:
    """#699: one daily-check line for ``recorder-pull`` (never names the server)."""
    from trading_platform_api.recorder.pull import PullError, pull

    name = "recorder pull (OF5 summaries, recorded — not evidence)"
    try:
        results = pull(transport, dest)
    except PullError as exc:
        return CheckResult(name, False, str(exc))
    rejected = [r for r in results if r["status"] == "REJECTED"]
    pulled = [r["day"] for r in results if r["status"] == "PULLED"]
    if rejected:
        detail = "; ".join(f"{r['day']} REJECTED {r.get('detail')}" for r in rejected)
        return CheckResult(name, False, detail)
    held = sum(1 for r in results if r["status"] == "ALREADY_VERIFIED")
    upgraded = [r["day"] for r in results if r["status"] == "UPGRADED"]
    days = f" ({', '.join(pulled)})" if pulled else ""
    more = (
        f"; {len(upgraded)} upgraded to v3 with liquidations ({', '.join(upgraded)})"
        if upgraded
        else ""
    )
    return CheckResult(
        name, True, f"pulled {len(pulled)} day(s){days}; {held} already verified{more}"
    )
