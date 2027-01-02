"""Local-only API for practice signals v1 (#516, beginner-signals design).

- ``GET  /api/research/practice-signals``: the list (filters: coin, timeframe,
  min_stars, status, setup), with S4 alongside;
- ``GET  /api/research/practice-signals/{id}``: one signal with its strength
  parts, plain words, plan, cancel condition and sizing;
- ``POST /api/research/practice-signals/{id}/decisions``: Follow, Paper only or
  Skip, accepted only before the outcome is known;
- ``GET  /api/research/practice-signals/track-record``: per setup and star level,
  for one rules version (``rules_version``, default the current one; each
  version has its own record);
- ``GET  /api/research/practice-signals/watching``: levels near the price. Display
  only: not signals, not stored, never in the track record;
- ``GET  /api/research/practice-signals/levels``: the engine's key levels per coin
  (``practice_signals/key_levels.py``). Display only, from memory.

S1 to S3 are "Practice — not validated". S4 is the existing ``ema-cross-1d``
XAUUSDT research signal, read from its own store and never changed here. When
the daily check has not run (``gold_freshness.py``), S4 says OUT_OF_DATE with
the day gold was last evaluated. ``page`` on an S4 item is what its full page needs
(``gold_signal_page.py``). These routes never place, size or suggest an
order on any account.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from trading_platform_api.gold_freshness import gold_freshness
from trading_platform_api.gold_signal_page import with_pages
from trading_platform_api.practice_signals import rules, rules_v2
from trading_platform_api.practice_signals.document import (
    VERSIONS,
    iso,
    number,
    parse,
    rounded,
    sizing,
)
from trading_platform_api.practice_signals.engine import (
    CURRENT,
    ENABLE_ENV,
    BinanceKlines,
    PracticeEngine,
    SourceError,
)
from trading_platform_api.practice_signals.key_levels import key_levels_view
from trading_platform_api.practice_signals.rules import PracticeDataError
from trading_platform_api.practice_signals.store import (
    OutcomeKnown,
    PracticeStore,
    PracticeStoreError,
    Stored,
)
from trading_platform_api.practice_signals.track_record import row, track_record
from trading_platform_api.research.signal_outcome import SignalOutcomeRecord
from trading_platform_api.research.signal_record import SignalRecord
from trading_platform_api.signals_api import SCAN_LIMIT
from trading_platform_api.strategy_api import StrategySignalApiError

PREFIX = "/api/research/practice-signals"
STATUSES = ("ACTIVE", "TRIGGERED", "CANCELLED", "CLOSED")
LIST_SCAN = 1000
MAX_BODY = 8192
NOTICE = (
    "Practice signals are rule-defined setups being tracked live. They are not"
    " proven. The platform never places orders."
)
AUTHORITY = {
    "qualification_authorized": False,
    "approval_authorized": False,
    "execution_authorized": False,
}
S4 = {
    "setup": "S4",
    "setup_name": "EMA cross (gold)",
    "label": "Forward testing",
    "strategy_id": "ema-cross-1d",
    "coin": "XAUUSDT",
    "market": "usdm",
    "stage": "FORWARD_TESTING",
}


def error(status: int, code: str, detail: str) -> StrategySignalApiError:
    return StrategySignalApiError(
        status=status,
        code=code,
        title="Practice signal request rejected",
        detail=detail,
    )


# ---- wiring ------------------------------------------------------------------------


def attach_practice_signals(
    app: FastAPI, session_factory: Callable[[], AsyncSession] | None
) -> None:
    """Sets ``app.state.practice_engine`` and whether its loop may run."""
    settings = app.state.settings
    app.state.practice_engine = None
    app.state.practice_loop = None
    if session_factory is None:
        app.state.practice_disabled_reason = "STORAGE_UNAVAILABLE"
        return
    engine = PracticeEngine(PracticeStore(session_factory), BinanceKlines())
    app.state.practice_engine = engine
    if os.environ.get(ENABLE_ENV) != "enabled":
        app.state.practice_disabled_reason = "PRACTICE_SIGNALS_NOT_ENABLED"
    elif settings.mode.value != "research" or settings.environment.value != "dev":
        app.state.practice_disabled_reason = "LOCAL_RESEARCH_REQUIRED"
    else:
        app.state.practice_disabled_reason = None
        app.state.practice_loop = engine


# ---- views -------------------------------------------------------------------------


def _times(item: dict[str, Any]) -> dict[str, Any]:
    return {k: iso(v) if isinstance(v, datetime) else v for k, v in item.items()}


def _decisions(stored: Stored) -> list[dict[str, Any]]:
    """Marked when made in or after the minute that decided the outcome."""
    ended = stored.ended
    return [
        {
            **_times(item),
            "before_outcome": ended is None
            or item["decided_at"] < ended["occurred_at"],
        }
        for item in stored.decisions
    ]


def _outcome(stored: Stored) -> dict[str, Any] | None:
    ended = stored.ended
    if ended is None:
        return None
    return {
        "result": ended["state"],
        "reason": ended["reason"],
        "at": iso(ended["occurred_at"]),
        "price": ended["price"],
        "r_after_costs": ended["net_r"],
        "r_before_costs": ended["gross_r"],
        "missing_minutes": ended["missing_minutes"],
    }


def _latest_exit(stored: Stored) -> str | None:
    """The time limit of a signal that has not ended: counted from its entry, and before
    the entry from the last moment at which it can still enter."""
    if stored.ended is not None:
        return None
    document = stored.document
    entered = next(
        (e["occurred_at"] for e in stored.events if e["state"] == "TRIGGERED"), None
    )
    hold = document["plan"]["hold_candles"] * rules.STEP[document["timeframe"]]
    return iso((entered or parse(document["expires_at"])) + hold)


def summary(
    stored: Stored, account_and_risk: tuple[Decimal, Decimal] | None = None
) -> dict[str, Any]:
    """With his account and risk, a signal also has its size (``size_usdt``) and, until
    it has ended, its loss at the stop (``loss_at_stop_usdt``), as on its page."""
    document = stored.document
    made = _decisions(stored)
    counted = [item for item in made if item["before_outcome"]]
    names = (
        "signal_id",
        "label",
        "rules_version",
        "setup",
        "setup_name",
        "coin",
        "market",
        "timeframe",
        "side",
        "candle_close_time",
        "created_at",
        "expires_at",
        "level",
        "plan",
        "costs",
        "levels_not_available",
    )
    notes: dict[str, Any] = {
        name: document[name]
        for name in ("target_note", "break_even_note")
        if name in document
    }
    if account_and_risk is not None:
        sized = sizing(document, *account_and_risk)
        notes["size_usdt"] = sized["position_size_usdt"]
        if stored.ended is None:
            notes["loss_at_stop_usdt"] = sized["loss_at_stop_usdt"]
    return {
        **{name: document[name] for name in names},
        **notes,
        "stars": document["strength"]["stars"],
        "points": document["strength"]["points"],
        "max_points": document["strength"]["max_points"],
        "status": stored.status,
        "latest_exit_at": _latest_exit(stored),
        "outcome": _outcome(stored),
        "decision": counted[-1] if counted else None,
        "decision_allowed": stored.ended is None,
    }


def detail(stored: Stored, account: Decimal, risk: Decimal) -> dict[str, Any]:
    document = stored.document
    return {
        **summary(stored),
        "strength": document["strength"],
        "words": document["words"],
        "sizing": sizing(document, account, risk),
        "history": [_times(event) for event in stored.events],
        "decisions": _decisions(stored),
        "rules_sha256": document["rules_sha256"],
        "inputs": document["inputs"],
    }


# ---- S4: read-only reuse of the research signal ---------------------------------------


S4_FIELDS: dict[str, tuple[str, ...]] = {
    "strategy_id": (S4["strategy_id"],),
    "symbol": (S4["coin"],),
    "market": (S4["market"],),
    "validation_stage": (S4["stage"],),
    "side": ("BUY", "SELL"),
}


def is_s4(record: SignalRecord) -> bool:
    return all(getattr(record, name) in values for name, values in S4_FIELDS.items())


def s4_view(record: SignalRecord, outcome: SignalOutcomeRecord | None) -> dict:
    cost = 2 * (record.fee_bps + record.slippage_bps) / 100
    entry, stop = record.simulated_entry, record.simulated_stop
    return {
        "signal_id": str(record.signal_id),
        "label": S4["label"],
        "rules_version": f"{record.strategy_id} v{record.strategy_version}",
        "setup": S4["setup"],
        "setup_name": S4["setup_name"],
        "coin": record.symbol,
        "market": record.market,
        "timeframe": record.timeframe,
        "side": "LONG" if record.side == "BUY" else "SHORT",
        "candle_close_time": iso(record.candle_close_time),
        "created_at": iso(record.created_at),
        "expires_at": None,
        "level": None,
        "plan": {
            "entry": None if entry is None else number(entry),
            "stop": None if stop is None else number(stop),
            "target": None,
            "target_text": "exit by rule",
            "reward_to_risk": None,
        },
        "costs": {
            "round_trip_percent": rounded(cost),
            "share_of_risk_percent": None,
            "funding_included": True,
        },
        "stars": None,
        "points": None,
        "max_points": None,
        "stars_note": "Not scored: this strategy has no level or order-flow part.",
        "status": "TRIGGERED" if outcome is None else "CLOSED",
        "outcome": None
        if outcome is None
        else {
            "result": "CLOSED",
            "reason": outcome.exit_reason,
            "at": outcome.exit_time and iso(outcome.exit_time),
            "price": None if outcome.exit_fill is None else number(outcome.exit_fill),
            "net_return_percent": None
            if outcome.net_return is None
            else rounded(outcome.net_return * 100),
            "r_after_costs": None,
        },
        "decision": None,
        "decision_allowed": False,
        "decision_note": "Use the existing Record my decision for this signal.",
        "research_signal": f"/api/signals/{record.signal_id}",
    }


async def s4_items(state: Any) -> tuple[str, list[dict[str, Any]]]:
    """(status, items). A failure leaves S4 out and says so; nothing is guessed."""
    signals = getattr(state, "signal_store", None)
    outcomes = getattr(state, "signal_outcome_store", None)
    if signals is None or outcomes is None:
        return "UNAVAILABLE", []
    try:
        # Reading and verifying all SCAN_LIMIT signals for a few of them took
        # seconds per request; the database picks the few.
        found = await signals.recent_matching(SCAN_LIMIT, S4_FIELDS)
        records = [r for r in found if is_s4(r)]
        items = [
            s4_view(record, await outcomes.find(str(record.signal_id)))
            for record in records
        ]
    except Exception:  # noqa: BLE001 - S4 is an addition: the list still serves
        return "UNAVAILABLE", []
    return "AVAILABLE", items


async def s4_checked(
    state: Any, now: datetime
) -> tuple[str, list[dict[str, Any]], dict[str, Any] | None]:
    """(status, items, freshness): S4 as ``s4_items``, then OUT_OF_DATE, with
    the day gold was last evaluated in each label, when the daily check has
    not run (``gold_freshness.py``). Nothing stored is changed."""
    status, items = await s4_items(state)
    if status != "AVAILABLE":
        return status, items, None
    try:
        fresh = await gold_freshness(state.signal_store, now)
    except Exception:  # noqa: BLE001 - not confirmed current: left out, as above
        return "UNAVAILABLE", [], None
    view = fresh.view()
    if not fresh.stale:
        return status, items, view
    return "OUT_OF_DATE", [{**item, "label": view["label"]} for item in items], view


def s4_record(
    status: str, items: list[dict[str, Any]], freshness: dict[str, Any] | None = None
) -> dict[str, Any]:
    closed = [item for item in items if item["status"] == "CLOSED"]
    returns = [
        Decimal(item["outcome"]["net_return_percent"])
        for item in closed
        if item["outcome"]["net_return_percent"] is not None
    ]
    counts = row(returns)
    average = counts.pop("average_r_after_costs")
    return {
        "setup": S4["setup"],
        "setup_name": S4["setup_name"],
        "label": (freshness or {}).get("label") or S4["label"],
        "status": status,
        "freshness": freshness,
        **counts,
        "average_r_after_costs": None,
        "average_net_return_percent": average,
        "note": "No fixed stop, so no R. Returns are after costs and funding.",
        "signals": len(items),
        "cancelled": 0,
        "open": len(items) - len(closed),
    }


# ---- watching list: display only --------------------------------------------------------

WATCH_LABEL = "Watching: no trigger yet. Not a signal."
WATCH_NOTE = "Most watched levels never become a signal, because of the cost rule."
WATCH_STALE = timedelta(minutes=30)  # two 15m closes


async def watching_view(engine: PracticeEngine) -> dict[str, Any]:
    """The nearest levels per coin, without those that already have a signal."""
    found = engine.watching
    base = {"label": WATCH_LABEL, "note": WATCH_NOTE}
    if found is None:
        return {**base, "as_of": None, "stale": True, "items": [], "unavailable": {}}
    taken = {
        (item.document["coin"], Decimal(item.document["level"]["price"]))
        for item in await engine.store.unfinished()
    }
    items = []
    for coin, near in found["near"].items():
        free = [level for level in near if (coin, level.level) not in taken]
        for level in free[: int(rules.T["watch_per_coin"])]:
            above = level.price > level.level
            at = level.price == level.level
            items.append(
                {
                    "coin": coin,
                    "level_name": level.level_name,
                    "level_text": rules.LEVEL_NAMES[level.level_name],
                    "level_price": number(level.level),
                    "price": number(level.price),
                    "distance_percent": rounded(level.distance * 100 / level.price),
                    "distance_atr_1h": rounded(level.distance / level.atr, 2),
                    "price_is": "AT" if at else "ABOVE" if above else "BELOW",
                    "could_set_up": None if at else "LONG" if above else "SHORT",
                }
            )
    return {
        **base,
        "as_of": iso(found["as_of"]),
        "stale": engine.clock() - found["as_of"] > WATCH_STALE,
        "items": items,
        "unavailable": found["failed"],
    }


# ---- routes ------------------------------------------------------------------------


class DecisionBody(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    choice: Literal["FOLLOW", "PAPER_ONLY", "SKIP"]
    reason: str = Field(default="", max_length=2000, strict=True)


def _positive(name: str, text: str, limit: Decimal) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = Decimal(0)
    if not value.is_finite() or not 0 < value <= limit:
        raise error(422, "PRACTICE_SIZING_INVALID", f"{name} is not usable.")
    return value


def _account_and_risk(account_size: str, risk_percent: str) -> tuple[Decimal, Decimal]:
    return (
        _positive("account_size", account_size, Decimal(10) ** 12),
        _positive("risk_percent", risk_percent, Decimal(100)),
    )


def _one_of(name: str, value: str | None, allowed: tuple[str, ...]) -> None:
    if value is not None and value not in allowed:
        raise error(
            422, "PRACTICE_FILTER_INVALID", f"{name} must be one of {list(allowed)}."
        )


def _identity(signal_id: str) -> str:
    try:
        canonical = str(UUID(signal_id))
    except ValueError:
        canonical = ""
    if canonical != signal_id:
        raise error(422, "PRACTICE_SIGNAL_ID_INVALID", "Not a signal id.")
    return canonical


def create_practice_signals_router() -> APIRouter:
    router = APIRouter(prefix=PREFIX, tags=["practice-signals"])

    def engine(request: Request) -> PracticeEngine:
        settings = request.app.state.settings
        if settings.mode.value != "research" or settings.environment.value not in {
            "dev",
            "test",
        }:
            raise error(
                403,
                "PRACTICE_LOCAL_RESEARCH_REQUIRED",
                "Practice signals are served in local research mode only.",
            )
        found = getattr(request.app.state, "practice_engine", None)
        if found is None:
            raise error(
                503, "PRACTICE_STORAGE_UNAVAILABLE", "No practice-signal storage."
            )
        return found

    async def respond(work: Any, status: int = 200) -> JSONResponse:
        try:
            content = await work
        except StrategySignalApiError:
            raise
        except PracticeStoreError as exc:
            raise error(
                422, "PRACTICE_EVIDENCE_INVALID", "Stored data does not verify."
            ) from exc
        except Exception as exc:
            raise error(
                503, "PRACTICE_STORAGE_UNCONFIRMED", "The storage did not answer."
            ) from exc
        return JSONResponse(
            {"notice": NOTICE, "authority": AUTHORITY, **content},
            status_code=status,
            headers={"Cache-Control": "no-store"},
        )

    @router.get("")
    async def list_signals(
        request: Request,
        coin: str | None = Query(default=None),
        timeframe: str | None = Query(default=None),
        setup: str | None = Query(default=None),
        status: str | None = Query(default=None),
        min_stars: int | None = Query(default=None, ge=1, le=5),
        limit: int = Query(default=100, ge=1, le=500),
        account_size: str | None = Query(default=None, max_length=32),
        risk_percent: str | None = Query(default=None, max_length=16),
    ) -> JSONResponse:
        _one_of("coin", coin, rules.COINS)
        _one_of("timeframe", timeframe, (*rules.TIMEFRAMES, "1d"))
        _one_of("setup", setup, (*rules.SETUPS, "S4"))
        _one_of("status", status, STATUSES)
        own = None
        if account_size is not None and risk_percent is not None:
            own = _account_and_risk(account_size, risk_percent)
        elif account_size is not None or risk_percent is not None:
            raise error(
                422,
                "PRACTICE_SIZING_INVALID",
                "account_size and risk_percent go together.",
            )
        found = engine(request)

        async def run() -> dict[str, Any]:
            rows = await found.store.newest(
                LIST_SCAN,
                coin=coin,
                timeframe=timeframe,
                setup=setup,
                min_stars=min_stars,
            )
            s4_status, extra, freshness = await s4_checked(
                request.app.state, found.clock()
            )
            extra = await asyncio.to_thread(with_pages, extra, found.clock())
            items = [summary(item, own) for item in rows]
            # S4 has no stars, so the star filter does not apply to it.
            items += [
                item
                for item in extra
                if coin in (None, item["coin"])
                and timeframe in (None, item["timeframe"])
                and setup in (None, "S4")
            ]
            if status is not None:
                items = [item for item in items if item["status"] == status]
            items.sort(
                key=lambda item: (item["candle_close_time"], item["signal_id"]),
                reverse=True,
            )
            reason = getattr(request.app.state, "practice_disabled_reason", None)
            return {
                "rules_version": CURRENT,
                "rules_sha256": VERSIONS[CURRENT],
                "coins": list(rules.COINS),
                "engine": {"disabled_reason": reason, **found.status()},
                "s4_status": s4_status,
                "s4_freshness": freshness,
                "complete": len(rows) < LIST_SCAN and len(items) <= limit,
                "items": items[:limit],
            }

        return await respond(run())

    @router.get("/track-record")
    async def read_track_record(
        request: Request,
        coin: str | None = Query(default=None),
        timeframe: str | None = Query(default=None),
        rules_version: str = Query(default=CURRENT),
    ) -> JSONResponse:
        _one_of("coin", coin, rules.COINS)
        _one_of("timeframe", timeframe, (*rules.TIMEFRAMES, "1d"))
        _one_of("rules_version", rules_version, tuple(VERSIONS))
        found = engine(request)

        async def run() -> dict[str, Any]:
            rows = await found.store.newest(
                None,
                rules_version=rules_version,
                coin=coin,
                timeframe=timeframe,
            )
            record = track_record(rows)
            s4_status, extra, freshness = await s4_checked(
                request.app.state, found.clock()
            )
            extra = [
                item
                for item in extra
                if coin in (None, item["coin"])
                and timeframe in (None, item["timeframe"])
            ]
            record["by_setup"].append(s4_record(s4_status, extra, freshness))
            return {
                "rules_version": rules_version,
                "current_rules_version": CURRENT,
                "rules_versions": sorted(VERSIONS, reverse=True),
                **(
                    {
                        "target_note": rules_v2.COMFORT_NOTE,
                        "break_even_note": rules_v2.BREAK_EVEN_NOTE,
                    }
                    if rules_version == rules_v2.VERSION
                    else {}
                ),
                **record,
            }

        return await respond(run())

    @router.get("/watching")
    async def read_watching(request: Request) -> JSONResponse:
        found = engine(request)
        return await respond(watching_view(found))

    @router.get("/levels")
    async def read_levels(
        request: Request, coin: str | None = Query(default=None)
    ) -> JSONResponse:
        _one_of("coin", coin, rules.COINS)
        found = engine(request)

        async def run() -> dict[str, Any]:
            reason = getattr(request.app.state, "practice_disabled_reason", None)
            return key_levels_view(found, reason, coin)

        return await respond(run())

    @router.get("/{signal_id}")
    async def read_signal(
        signal_id: str,
        request: Request,
        account_size: str = Query(default="1000", max_length=32),
        risk_percent: str = Query(default="1", max_length=16),
    ) -> JSONResponse:
        canonical = _identity(signal_id)
        account, risk = _account_and_risk(account_size, risk_percent)
        found = engine(request)

        async def run() -> dict[str, Any]:
            stored = await found.store.get(canonical)
            if stored is not None:
                return {"signal": detail(stored, account, risk)}
            _, extra, _ = await s4_checked(request.app.state, found.clock())
            for item in extra:
                if item["signal_id"] == canonical:
                    (item,) = await asyncio.to_thread(with_pages, [item], found.clock())
                    return {"signal": item}
            raise error(404, "PRACTICE_SIGNAL_NOT_FOUND", "No signal has this id.")

        return await respond(run())

    @router.post("/{signal_id}/decisions")
    async def decide(signal_id: str, request: Request) -> JSONResponse:
        canonical = _identity(signal_id)
        found = engine(request)
        raw = await request.body()
        if len(raw) > MAX_BODY:
            raise error(413, "PRACTICE_DECISION_TOO_LARGE", "Nothing was recorded.")
        try:
            body = DecisionBody.model_validate(json.loads(raw))
        except (ValueError, ValidationError):
            raise error(
                422,
                "PRACTICE_DECISION_INVALID",
                "choice must be FOLLOW, PAPER_ONLY or SKIP. Nothing was recorded.",
            ) from None

        async def run() -> dict[str, Any]:
            try:
                made = await found.decide(canonical, body.choice, body.reason)
            except KeyError:
                _, extra = await s4_items(request.app.state)
                if any(item["signal_id"] == canonical for item in extra):
                    raise error(
                        409,
                        "USE_RECORD_MY_DECISION",
                        "Record this research signal's decision in the existing"
                        " decision journal. Nothing was recorded here.",
                    ) from None
                raise error(
                    404, "PRACTICE_SIGNAL_NOT_FOUND", "No signal has this id."
                ) from None
            except OutcomeKnown:
                raise error(
                    409,
                    "PRACTICE_OUTCOME_KNOWN",
                    "This signal has already ended. Nothing was recorded.",
                ) from None
            except (SourceError, PracticeDataError):
                raise error(
                    503,
                    "PRACTICE_OUTCOME_UNCONFIRMED",
                    "The signal could not be brought up to date, so it may already"
                    " have ended. Nothing was recorded; try again.",
                ) from None
            return {"signal_id": canonical, "decision": _times(made)}

        return await respond(run(), status=201)

    return router
