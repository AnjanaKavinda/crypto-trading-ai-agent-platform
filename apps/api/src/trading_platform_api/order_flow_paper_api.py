"""``order-flow-paper-v1`` for the desk (#516, ``owner-answer:order-flow-paper-v1-build``).

- ``GET  /api/research/order-flow-paper``: the list, the feed's health, live and final
  figures apart, counts for each group, the monthly table of the daily check;
- ``POST /api/research/order-flow-paper/seen``: saves once when he tapped "Seen".

Everything is read from the files of the live program and of the daily check, under
``<Futures research root>/order-flow-paper-v1`` (read-only here). "Seen" goes into the
folder of the owner's notes, the only place of its own this API may write to; it changes
no record. While a paper trade in the coin waits for the owner's note, the running
results of a signal are kept back (``hidden_coins.py``). "Research paper signal,
unvalidated": no order path, no key, no verdict.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import hidden_coins
from trading_platform_api.order_flow_live import desk
from trading_platform_api.order_flow_live.log import HEALTH, LIVE, read_lines, run_name

FOLDER = "order-flow-paper-v1"
START, STOP = "start.json", "stop.json"
SEEN = "order-flow-seen.jsonl"
LABEL = "Research paper signal, unvalidated"
NOTICE = (
    "Research paper, unvalidated. No verdict. No order sent. In earlier tests, none of"
    " 11 order-flow rules passed."
)
BY_HAND = (
    "By hand means an entry 120 seconds after the signal. That is an assumption, not"
    " your measured speed. Results are after costs at 1.5 times."
)
TABLE_NOTE = (
    "Figures only from 100 comparable trades, with at least 40 in each group. Before"
    " that: too few to say."
)
_HEADERS = {"Cache-Control": "no-store"}
_LOCK = threading.Lock()
# One entry a log file: (size, mtime) and its lines. A finished day is read once.
_LINES: dict[Path, tuple[tuple[int, int], list[dict[str, Any] | None]]] = {}


class SeenRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    signal_id: str = Field(strict=True, min_length=1, max_length=100)


def _root() -> Path | None:
    from trading_platform_api.futures_api import ROOT_ENV

    raw = os.environ.get(ROOT_ENV)
    return Path(raw) / FOLDER if raw else None


def _wall() -> int:
    return time.time_ns() // 1_000_000


def _read(path: Path) -> dict[str, Any] | None:
    """A small file that another program replaces whole; None if it is not there."""
    for attempt in range(3):
        try:
            body = json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):  # just being replaced
            if attempt == 2:
                raise
            time.sleep(0.05)
            continue
        if not isinstance(body, dict):
            raise ValueError("not an object")
        return body
    return None


def _log(root: Path) -> list[dict[str, Any] | None]:
    found: list[dict[str, Any] | None] = []
    for path in sorted((root / LIVE).glob("*.jsonl")):
        facts = path.stat()
        key = (facts.st_size, facts.st_mtime_ns)
        held = _LINES.get(path)
        if held is None or held[0] != key:
            held = _LINES[path] = (key, list(read_lines(path)))
        found += held[1]
    return found


# ---- seen ------------------------------------------------------------------------


def read_seen(place: Path | None) -> dict[str, int]:
    path = place / SEEN if place else None
    if path is None or not path.exists():
        return {}
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        raise ValueError("the last line is not whole")
    found: dict[str, int] = {}
    for raw in data.decode("utf-8").splitlines():
        line = json.loads(raw)
        name, at = line["signal_id"], line["seen_at"]
        if not isinstance(name, str) or type(at) is not int or name in found:
            raise ValueError("not a line of this file")
        found[name] = at
    return found


# ---- the answer ------------------------------------------------------------------


def _status(start: Mapping[str, Any] | None, now: int, stopped_at: int | None) -> str:
    if start is None:
        return "NOT_STARTED"
    day = datetime.fromtimestamp(now / 1000, UTC).date().isoformat()
    if day < start["from"]:
        return "WAITING_FOR_THE_START"
    if day >= start["until"] or (stopped_at is not None and now >= stopped_at):
        return "ENDED"
    return "REHEARSAL" if start["mode"] == "REHEARSAL" else "RUNNING"


def answer(root: Path | None, place: Path | None, now: int) -> dict[str, Any]:
    body: dict[str, Any] = {
        "label": LABEL,
        "notice": NOTICE,
        "by_hand": BY_HAND,
        "as_of": now,
        "status": "NOT_STARTED",
        "reason": None,
        "mode": None,
        "from": None,
        "until": None,
        "approval": None,
        "stopped_at": None,  # the owner's stop
        "last_check": None,
        "missing_data": None,
        "parts_ended_for_lost_data": None,
        "payment_interval_not_certain": None,
        "order_rules_not_known": None,
        "repairs_waiting": None,
        "feed": desk.feed(None, [], now),
        "counts": None,
        "signals": [],
        "rehearsal": None,
        "monthly_table": None,
        "table_note": TABLE_NOTE,
        "broken_log_lines": 0,
    }
    if root is None or not root.is_dir():
        return body
    try:
        start = _read(root / START)
        stop = _read(root / STOP)
        body["stopped_at"] = None if stop is None else int(stop["at_ms"])
        body["status"] = _status(start, now, body["stopped_at"])
        if start is None:
            return body
        body |= {name: start[name] for name in ("mode", "from", "until", "approval")}
        lines = _of_this_run(_log(root), start)
        health = _read(root / LIVE / HEALTH)
        check = _read(root / "check" / "now.json")
        body["feed"] = desk.feed(health, desk.off_times(lines), now)
        body["broken_log_lines"] = sum(line is None for line in lines)
        live = desk.live_signals(lines)
        if check is not None and check.get("run") != _run(start):
            check = None  # still the file of a run before this one
        if check is not None:
            body["last_check"] = check["last_check"]
            body["missing_data"] = check["missing_data"]
            ended = check.get("parts_ended_for_lost_data")
            body["parts_ended_for_lost_data"] = ended
            uncertain = check.get("payment_interval_not_certain")
            body["payment_interval_not_certain"] = uncertain
            body["order_rules_not_known"] = check.get("order_rules_not_known")
        if start["mode"] == "REHEARSAL":
            body["rehearsal"] = desk.rehearsal(live, check)
            return body
        body["repairs_waiting"] = (check or {}).get("repairs_waiting")
        running = (health or {}).get("open_trades") or []
        found = desk.rows(live, check, running, read_seen(place))
        body["signals"], body["counts"] = found, desk.counts(found)
        body["monthly_table"] = (check or {}).get("monthly_table")
    except (OSError, ValueError, LookupError, TypeError, ArithmeticError) as exc:
        # Nothing half read is shown. No path and no content in the reason.
        return body | {
            "status": "UNREADABLE",
            "reason": f"A file of this list does not read ({type(exc).__name__}).",
            "signals": [],
            "counts": None,
            "rehearsal": None,
            "monthly_table": None,
        }
    return body


def _of_this_run(
    lines: list[dict[str, Any] | None], start: Mapping[str, Any]
) -> list[dict[str, Any] | None]:
    """Nothing of another run: not of a rehearsal, nor of an earlier try of the same."""
    name = _run(start)
    return [line for line in lines if line is None or line.get("run") == name]


def _run(start: Mapping[str, Any]) -> str:
    return run_name(start["mode"], date.fromisoformat(start["from"]))


def _said(status: int, code: str, detail: str, **more: Any) -> JSONResponse:
    content = {"label": LABEL, "code": code, "detail": detail, **more}
    return JSONResponse(content, status_code=status, headers=_HEADERS)


def _outside(request: Request) -> JSONResponse | None:
    settings = request.app.state.settings
    if settings.mode.value == "research" and (
        settings.environment.value in {"dev", "test"}
    ):
        return None
    return _said(
        403,
        "ORDER_FLOW_PAPER_LOCAL_RESEARCH_REQUIRED",
        "This list is served in local research mode only.",
    )


def save_seen(root: Path | None, place: Path | None, name: str, now: int) -> Any:
    """Once a signal, and only while it can still matter. It changes nothing else."""
    if place is None or not place.is_dir():
        return _said(503, "SEEN_OFF", "Not saved. Saving is not set up here.")
    with _LOCK:
        try:
            held = read_seen(place)
            if name in held:
                return _said(
                    409, "ALREADY_SEEN", "This is saved already.", seen_at=held[name]
                )
            found = answer(root, place, now)
            if found["status"] == "UNREADABLE":
                return _said(503, "NOT_SAVED", "Not saved. The list does not read now.")
            one = next((s for s in found["signals"] if s["id"] == name), None)
            if one is None:
                return _said(404, "UNKNOWN_SIGNAL", "Not saved. No such signal.")
            if not one["can_be_seen"]:
                return _said(
                    409,
                    "TOO_LATE_FOR_SEEN",
                    "Not saved. This signal has ended or was not published in 30"
                    " seconds.",
                )
            published = one["times"]["published"]
            line = {"signal_id": name, "seen_at": now, "published_at": published}
            notes._append(place / SEEN, line)
        except (OSError, ValueError, LookupError, TypeError):
            return _said(503, "NOT_SAVED", "Not saved. The time could not be written.")
    content = {"label": LABEL, "signal_id": name, "seen_at": now}
    return JSONResponse(content, status_code=201, headers=_HEADERS)


async def _asked(request: Request) -> SeenRequest | JSONResponse:
    allowed = request.app.state.allowed_origin
    if allowed is None or request.headers.get("origin") != allowed:
        return _said(403, "ORIGIN_REQUIRED", "This is saved from the app only.")
    kind = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if kind != "application/json":
        return _said(415, "JSON_REQUIRED", "This is sent as JSON.")
    body = bytearray()
    async for part in request.stream():
        body.extend(part)
        if len(body) > 1024:
            return _said(413, "REQUEST_TOO_LARGE", "The request is too large.")
    try:
        return SeenRequest.model_validate(json.loads(bytes(body)))
    except (ValidationError, ValueError):
        return _said(422, "REQUEST_INVALID", "The signal's name is needed.")


def create_order_flow_paper_router() -> APIRouter:
    router = APIRouter(prefix="/api/research", tags=["order-flow-paper"])

    @router.get("/order-flow-paper")
    async def read(request: Request) -> JSONResponse:
        outside = _outside(request)
        if outside is not None:
            return outside

        def served() -> dict[str, Any]:
            body = answer(_root(), notes.folder(), _wall())
            if not body["signals"]:
                return body
            return hidden_coins.flow_closed(
                body, hidden_coins.waits_now(request.app.state)
            )

        content = await asyncio.to_thread(served)
        return JSONResponse(content, headers=_HEADERS)

    @router.post("/order-flow-paper/seen")
    async def seen(request: Request) -> Any:
        outside = _outside(request)
        if outside is not None:
            return outside
        asked = await _asked(request)
        if isinstance(asked, JSONResponse):
            return asked
        return await asyncio.to_thread(
            save_seen, _root(), notes.folder(), asked.signal_id, _wall()
        )

    return router
