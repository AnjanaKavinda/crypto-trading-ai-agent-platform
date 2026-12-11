"""Local-only C-111 signal-outcome job and read API (LM1a, #650).

``POST /api/research/signal-outcomes/run`` computes the outcome of every
stored C-110 signal that has none yet, once the candles that decide it have
closed (``research/signal_outcome.py``), and appends it to the lineage store.
The daily check calls it after the signal-engine run. A signal whose candles
are still open stays pending and is tried again on the next run; one whose
inputs contradict it is reported and nothing is appended. One outcome per
signal, first stored wins: an outcome is never edited.

``GET /api/research/signal-outcomes`` lists stored outcomes (newest signal
first, optional strategy / symbol / timeframe filters) and ``GET
/api/research/signal-outcomes/{signal_id}`` returns one. Every item is
labelled "research — not proven": a C-111 outcome never makes a signal
actionable (only a pre-registered forward pass does).

Research evidence only: no order path, no exchange keys, no authority.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trading_platform_api.contracts.serialization import canonical_json_dumps
from trading_platform_api.forward_api import research_candles, stitched_history
from trading_platform_api.lineage.codec import LineageError, LineageKey
from trading_platform_api.lineage.store import SqlAlchemyLineageStore
from trading_platform_api.lineage.tables import records
from trading_platform_api.research.candles import TIMEFRAME_SECONDS, Candle
from trading_platform_api.research.engine_registry import (
    ENGINE_REGISTRY,
    XAU_INSTRUMENT,
)
from trading_platform_api.research.report import _jsonable
from trading_platform_api.research.signal_engine import EngineStrategy
from trading_platform_api.research.signal_outcome import (
    OutcomePending,
    OutcomeUnresolvable,
    SignalOutcomeRecord,
    horizon_outcome,
    regime,
    trade_outcome,
)
from trading_platform_api.research.signal_record import SignalRecord
from trading_platform_api.research.signal_scoreboard import (
    linked_after_outcome,
    scoreboard,
)
from trading_platform_api.signal_link_api import current
from trading_platform_api.signal_store import SignalStore
from trading_platform_api.spot_research import SpotResearchError
from trading_platform_api.spot_research_store import MAX_READ_CANDLES
from trading_platform_api.spot_symbols import BY_SYMBOL
from trading_platform_api.strategy_api import StrategySignalApiError

LABEL = "RESEARCH — NOT PROVEN (simulated outcome; never makes a signal actionable)"
MAX_PER_RUN = 5000
# LM1d (#676): bounded reads for the outcomes list's extras.
EXIT_SCAN = 5000
PENDING_SCAN = 2000
BTC_SYMBOL = "BTCUSDT"
# The regime tag's daily history: 20 + 365 days of volatility, and the 200-day
# BTC average, plus the signal day itself.
REGIME_HISTORY_DAYS = 386


def error(status: int, code: str) -> StrategySignalApiError:
    return StrategySignalApiError(
        status=status,
        code=code,
        title="Signal outcome request rejected",
        detail="Nothing was recorded.",
    )


def outcome_key(signal_id: str) -> LineageKey:
    return LineageKey("C-111", signal_id, "1")


class SignalOutcomeStore:
    """Append-only C-111 store: one outcome per signal, first stored wins."""

    def __init__(self, session_factory: Callable[[], AsyncSession]):
        self.sessions = session_factory

    async def _read(
        self, store: SqlAlchemyLineageStore, signal_id: str
    ) -> SignalOutcomeRecord:
        record = await store.get(outcome_key(signal_id))
        if type(record) is not SignalOutcomeRecord:
            raise LineageError("Not a signal outcome record.")
        return record

    async def append(
        self, record: SignalOutcomeRecord
    ) -> tuple[SignalOutcomeRecord, bool]:
        if type(record) is not SignalOutcomeRecord:
            raise LineageError("Only C-111 outcome records can be stored here.")
        signal_id = record.outcome_id
        async with self.sessions() as session:
            async with session.begin():
                await session.execute(
                    select(
                        func.pg_advisory_xact_lock(
                            func.hashtextextended("C-111:" + signal_id, 0)
                        )
                    )
                )
                store = SqlAlchemyLineageStore(session)
                exists = (
                    await session.execute(
                        select(records.c.record_id).where(
                            records.c.contract_id == "C-111",
                            records.c.record_id == signal_id,
                        )
                    )
                ).scalar_one_or_none()
                if exists is not None:
                    return await self._read(store, signal_id), False
                await store.append(record)
                if await self._read(store, signal_id) != record:
                    raise LineageError("Outcome transaction readback failed.")
        return record, True

    async def find(self, signal_id: str) -> SignalOutcomeRecord | None:
        async with self.sessions() as session:
            exists = (
                await session.execute(
                    select(records.c.record_id).where(
                        records.c.contract_id == "C-111",
                        records.c.record_id == signal_id,
                    )
                )
            ).scalar_one_or_none()
            if exists is None:
                return None
            return await self._read(SqlAlchemyLineageStore(session), signal_id)

    async def pending_signal_ids(
        self, limit: int, *, newest_first: bool = False
    ) -> list[str]:
        """C-110 signals without a C-111 outcome, oldest first (or newest
        first: LM1d's outcomes list shows the newest pending signals)."""
        outcome = records.alias("outcome")
        async with self.sessions() as session:
            rows = await session.execute(
                select(records.c.record_id)
                .where(
                    records.c.contract_id == "C-110",
                    records.c.version == "1",
                    ~select(outcome.c.record_id)
                    .where(
                        outcome.c.contract_id == "C-111",
                        outcome.c.record_id == records.c.record_id,
                    )
                    .exists(),
                )
                .order_by(
                    *(
                        (records.c.occurred_at.desc(), records.c.record_id)
                        if newest_first
                        else (records.c.occurred_at, records.c.record_id)
                    )
                )
                .limit(limit)
            )
            found: list[str] = list(rows.scalars().all())
            return [str(item) for item in found]

    async def all(self) -> list[SignalOutcomeRecord]:
        async with self.sessions() as session:
            ids: list[str] = list(
                (
                    await session.execute(
                        select(records.c.record_id).where(
                            records.c.contract_id == "C-111", records.c.version == "1"
                        )
                    )
                )
                .scalars()
                .all()
            )
            store = SqlAlchemyLineageStore(session)
            return [await self._read(store, str(item)) for item in ids]


def _strategies() -> dict[tuple[str, str], EngineStrategy]:
    return {
        (entry.strategy.strategy_id, str(entry.strategy.version)): entry.strategy
        for entry in ENGINE_REGISTRY
    }


class _Inputs:
    """Candles read once per run, shared by every signal that needs them."""

    def __init__(
        self,
        spot: Any,
        correlation_id: str | None,
        needed_from: dict[tuple[str, str, str], datetime] | None = None,
    ):
        self.spot = spot
        self.correlation_id = correlation_id
        # Earliest open each series must reach back to for this run's
        # signals (Codex on #653): older history is stitched from the
        # persisted snapshots, as the forward trackers do.
        self.needed_from = needed_from or {}
        self.cache: dict[tuple[str, str, str], tuple[Candle, ...] | str] = {}
        self.xau_funding: (
            tuple[dict[datetime, Decimal], dict[datetime, Decimal]] | None
        ) = None
        self.regimes: dict[tuple[str, str, int], tuple[str, str, str]] = {}

    async def candles(
        self, market: str, symbol: str, timeframe: str
    ) -> tuple[Candle, ...]:
        key = (market, symbol, timeframe)
        cached = self.cache.get(key)
        if cached is None:
            cached = await self._load(market, symbol, timeframe)
            self.cache[key] = cached
        if isinstance(cached, str):
            raise OutcomePending(cached)
        return cached

    async def _load(
        self, market: str, symbol: str, timeframe: str
    ) -> tuple[Candle, ...] | str:
        if market == "usdm":
            from trading_platform_api.signal_engine_api import xau_series

            if symbol != XAU_INSTRUMENT or timeframe != "1d":
                return "NO_VALIDATED_SERIES"
            try:
                return xau_series()[1]
            except SpotResearchError:
                return "XAU_FORWARD_DATA_UNAVAILABLE"
        listing = BY_SYMBOL.get(symbol)
        if listing is None or self.spot is None:
            return "NO_VALIDATED_SERIES"
        try:
            served = await self.spot.read(
                instrument_id=listing.instrument_id,
                timeframe=timeframe,
                as_of=None,
                limit=MAX_READ_CANDLES,
                correlation_id=self.correlation_id,
            )
        except SpotResearchError as exc:
            return exc.code
        if str(served["data_quality"]["status"]) != "VALID":
            return "DATA_NOT_VALID"
        candles = research_candles(served)
        start = self.needed_from.get(("spot", symbol, timeframe))
        if candles and start is not None and candles[0].open_time > start:
            try:
                _, candles = await stitched_history(
                    self.spot,
                    listing.instrument_id,
                    timeframe,
                    start=start,
                    step=timedelta(seconds=TIMEFRAME_SECONDS[timeframe]),
                    correlation_id=self.correlation_id,
                )
            except (StrategySignalApiError, SpotResearchError):
                # Older snapshots do not cover it: use what the latest window
                # has. A signal it cannot decide stays pending (never guessed),
                # and a short daily history gives an UNAVAILABLE regime tag.
                pass
        return candles

    def funding(self) -> tuple[dict[datetime, Decimal], dict[datetime, Decimal]]:
        """XAUUSDT settlements and the mark open at each (validated files)."""
        if self.xau_funding is None:
            from trading_platform_api.futures_api import load_dataset
            from trading_platform_api.signal_engine_api import xau_root

            root = xau_root()
            if root is None:
                raise OutcomePending("FUNDING_UNAVAILABLE")
            try:
                rates = load_dataset(root, XAU_INSTRUMENT, "funding")
                marks = load_dataset(root, XAU_INSTRUMENT, "mark", "1h")
            except (OSError, ValueError, KeyError, IndexError) as exc:
                raise OutcomePending("FUNDING_UNAVAILABLE") from exc

            def at(ms: str) -> datetime:
                return datetime.fromtimestamp(int(ms) / 1000, UTC)

            self.xau_funding = (
                {at(row[0]): Decimal(row[1]) for row in rates.rows},
                {at(row[0]): Decimal(row[1]) for row in marks.rows},
            )
        return self.xau_funding


def _floor(at: datetime, step: timedelta) -> datetime:
    seconds = int(step.total_seconds())
    return datetime.fromtimestamp(int(at.timestamp()) // seconds * seconds, UTC)


def history_starts(
    signals: list[SignalRecord],
) -> dict[tuple[str, str, str], datetime]:
    """How far back each series must reach for these signals.

    The signal's own series: for a BUY, ``MAX_READ_CANDLES`` candles before
    it (the window the engine evaluated); otherwise its own candle. The daily
    series (BTC and the instrument's own) for the regime tag: 200 and 385
    days, so 386.
    """
    needed: dict[tuple[str, str, str], datetime] = {}

    def need(key: tuple[str, str, str], at: datetime) -> None:
        if key not in needed or at < needed[key]:
            needed[key] = at

    day = timedelta(days=1)
    for signal in signals:
        step = timedelta(seconds=TIMEFRAME_SECONDS[signal.timeframe])
        close = signal.candle_close_time
        # A trade replays the rule, so it needs the warm-up the engine had; a
        # horizon needs only the signal candle onward.
        back = MAX_READ_CANDLES if signal.side == "BUY" else 1
        need(
            (signal.market, signal.symbol, signal.timeframe),
            _floor(close - step * back, step),
        )
        daily = _floor(close - day * REGIME_HISTORY_DAYS, day)
        need(("spot", BTC_SYMBOL, "1d"), daily)
        need((signal.market, signal.symbol, "1d"), daily)
    return needed


async def outcome_for(
    signal: SignalRecord,
    inputs: _Inputs,
    strategies: dict[tuple[str, str], EngineStrategy],
    *,
    now: datetime,
) -> SignalOutcomeRecord:
    """Raises OutcomePending or OutcomeUnresolvable when not decidable."""
    candles = await inputs.candles(signal.market, signal.symbol, signal.timeframe)
    btc = await inputs.candles("spot", BTC_SYMBOL, "1d")
    own = (
        candles
        if signal.timeframe == "1d"
        else await inputs.candles(signal.market, signal.symbol, "1d")
    )
    # The tag depends only on the daily candles closed by the signal: one
    # computation per instrument and UTC day.
    day = int(signal.candle_close_time.timestamp()) // 86_400
    key = (signal.market, signal.symbol, day)
    tag = inputs.regimes.get(key)
    if tag is None:
        tag = regime(signal.candle_close_time, btc, own)
        inputs.regimes[key] = tag
    if signal.side in {"NO_TRADE", "EXIT"}:
        return horizon_outcome(signal, candles, tag, now=now)
    strategy = strategies.get((signal.strategy_id, signal.strategy_version))
    if strategy is None:
        raise OutcomeUnresolvable("STRATEGY_NOT_REGISTERED")
    funding = marks = None
    if signal.market == "usdm":
        funding, marks = inputs.funding()
    return trade_outcome(
        signal, strategy, candles, tag, now=now, funding=funding, marks=marks
    )


async def run_signal_outcomes(
    spot: Any,
    signals: SignalStore,
    outcomes: SignalOutcomeStore,
    *,
    now: datetime,
    correlation_id: str | None = None,
    limit: int = MAX_PER_RUN,
) -> dict[str, Any]:
    pending = await outcomes.pending_signal_ids(limit)
    loaded = [await signals.get(signal_id) for signal_id in pending]
    inputs = _Inputs(spot, correlation_id, history_starts(loaded))
    strategies = _strategies()
    counts = {"STORED": 0, "PENDING": 0, "UNRESOLVABLE": 0}
    reasons: dict[str, int] = {}
    unresolvable: list[dict[str, str]] = []
    for signal_id, signal in zip(pending, loaded, strict=True):
        try:
            record = await outcome_for(signal, inputs, strategies, now=now)
        except OutcomePending as exc:
            counts["PENDING"] += 1
            reasons[str(exc)] = reasons.get(str(exc), 0) + 1
            continue
        except OutcomeUnresolvable as exc:
            counts["UNRESOLVABLE"] += 1
            reasons[str(exc)] = reasons.get(str(exc), 0) + 1
            if len(unresolvable) < 50:
                unresolvable.append({"signal_id": signal_id, "reason": str(exc)})
            continue
        _, created = await outcomes.append(record)
        counts["STORED"] += created
    return {
        "label": LABEL,
        "computed_at": now.astimezone(UTC).isoformat(),
        "examined": len(pending),
        "counts": counts,
        "reasons": dict(sorted(reasons.items())),
        "unresolvable": unresolvable,
        "authority": {
            "qualification_authorized": False,
            "approval_authorized": False,
            "execution_authorized": False,
        },
    }


def view(record: SignalOutcomeRecord) -> dict[str, Any]:
    import json

    served: dict[str, Any] = json.loads(canonical_json_dumps(record))
    served["label"] = LABEL
    return served


def stored_exits(
    signals: list[SignalRecord],
) -> dict[tuple[str, str, str, str, str], list[datetime]]:
    """Stored EXIT signal closes per strategy version x market x symbol x
    timeframe, oldest first."""
    found: dict[tuple[str, str, str, str, str], list[datetime]] = {}
    for item in signals:
        if item.side == "EXIT":
            found.setdefault(item.natural_key()[:5], []).append(item.candle_close_time)
    for closes in found.values():
        closes.sort()
    return found


def replay_exit(
    record: SignalOutcomeRecord,
    exits: dict[tuple[str, str, str, str, str], list[datetime]],
    *,
    complete: bool = True,
) -> dict[str, Any]:
    """LM1d: for a BUY/SELL outcome, whether the replayed exit differs from
    the first stored EXIT signal after the entry signal. An open exit fills at
    the open that follows the EXIT signal's close, so they agree when that
    close equals the replayed ``exit_time``. ``stored_exit_lookup`` says why
    the flag is None: NOT_APPLICABLE (a horizon), NONE_STORED, or NOT_SCANNED
    when the bounded scan of later signals stopped before finding one."""
    if record.kind != "TRADE":
        return {
            "replay_exit_differs": None,
            "stored_exit_time": None,
            "stored_exit_lookup": "NOT_APPLICABLE",
        }
    key = (
        record.strategy_id,
        record.strategy_version,
        record.market,
        record.symbol,
        record.timeframe,
    )
    later = [at for at in exits.get(key, []) if at > record.signal_close_time]
    if not later:
        return {
            "replay_exit_differs": None,
            "stored_exit_time": None,
            "stored_exit_lookup": "NONE_STORED" if complete else "NOT_SCANNED",
        }
    return {
        "replay_exit_differs": later[0] != record.exit_time,
        "stored_exit_time": later[0].isoformat(),
        "stored_exit_lookup": "FOUND",
    }


def pending_view(signal: SignalRecord) -> dict[str, Any]:
    """LM1d: a signal with no stored outcome yet."""
    return {
        "label": LABEL,
        "status": "pending",
        "signal_id": str(signal.signal_id),
        "strategy_id": signal.strategy_id,
        "strategy_version": signal.strategy_version,
        "market": signal.market,
        "symbol": signal.symbol,
        "timeframe": signal.timeframe,
        "side": signal.side,
        "signal_close_time": signal.candle_close_time.isoformat(),
        "signal_created_at": signal.created_at.isoformat(),
    }


def create_signal_outcome_router(
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> APIRouter:
    router = APIRouter(prefix="/api/research/signal-outcomes", tags=["signal-outcomes"])

    def local(request: Request) -> None:
        settings = request.app.state.settings
        if settings.mode.value != "research" or settings.environment.value not in {
            "dev",
            "test",
        }:
            raise error(403, "SIGNAL_OUTCOMES_LOCAL_RESEARCH_REQUIRED")

    def stores(request: Request) -> tuple[SignalStore, SignalOutcomeStore]:
        signals = getattr(request.app.state, "signal_store", None)
        outcomes = getattr(request.app.state, "signal_outcome_store", None)
        if signals is None or outcomes is None:
            raise error(503, "SIGNAL_OUTCOMES_STORAGE_UNAVAILABLE")
        return signals, outcomes

    @router.post("/run")
    async def run(request: Request) -> JSONResponse:
        local(request)
        allowed = request.app.state.allowed_origin
        if allowed is None or request.headers.get("origin") != allowed:
            raise error(403, "SIGNAL_OUTCOMES_ORIGIN_REQUIRED")
        signals, outcomes = stores(request)
        spot = getattr(request.app.state, "spot_research_service", None)
        try:
            content = await run_signal_outcomes(
                spot,
                signals,
                outcomes,
                now=clock(),
                correlation_id=request.state.correlation_id,
            )
        except StrategySignalApiError:
            raise
        except (LineageError, ValueError, TypeError, ArithmeticError) as exc:
            raise error(422, "SIGNAL_OUTCOMES_EVIDENCE_INVALID") from exc
        except Exception as exc:
            raise error(503, "SIGNAL_OUTCOMES_STORAGE_UNCONFIRMED") from exc
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    @router.get("")
    async def list_outcomes(
        request: Request,
        strategy_id: str | None = Query(default=None, max_length=128),
        symbol: str | None = Query(default=None, max_length=20),
        timeframe: str | None = Query(default=None, max_length=8),
        limit: int = Query(default=200, ge=1, le=2000),
        include_pending: bool = Query(default=False),
    ) -> JSONResponse:
        local(request)
        signals, outcomes = stores(request)

        def wanted(item: SignalOutcomeRecord | SignalRecord) -> bool:
            return (
                (strategy_id is None or item.strategy_id == strategy_id)
                and (symbol is None or item.symbol == symbol)
                and (timeframe is None or item.timeframe == timeframe)
            )

        try:
            items = await outcomes.all()
            chosen = [item for item in items if wanted(item)]
            chosen.sort(
                key=lambda item: (item.signal_close_time, item.outcome_id),
                reverse=True,
            )
            page = chosen[:limit]
            trades = [item for item in page if item.kind == "TRADE"]
            exits: dict[tuple[str, str, str, str, str], list[datetime]] = {}
            complete = True
            if trades:
                # Only signals created after the page's oldest trade signal can
                # be its EXIT; oldest first, so each trade's first EXIT comes
                # before a capped scan stops.
                later = await signals.created_since(
                    min(item.signal_close_time for item in trades), EXIT_SCAN
                )
                exits = stored_exits(later)
                complete = len(later) < EXIT_SCAN
            pending: list[SignalRecord] = []
            scanned: list[str] = []
            if include_pending:
                scanned = await outcomes.pending_signal_ids(
                    PENDING_SCAN, newest_first=True
                )
                for signal_id in scanned:
                    signal = await signals.get(signal_id)
                    if wanted(signal):
                        pending.append(signal)
                pending.sort(
                    key=lambda item: (item.candle_close_time, str(item.signal_id)),
                    reverse=True,
                )
        except LineageError as exc:
            raise error(422, "SIGNAL_OUTCOMES_EVIDENCE_INVALID") from exc
        content: dict[str, Any] = {
            "label": LABEL,
            "total": len(chosen),
            "items": [
                {**view(item), **replay_exit(item, exits, complete=complete)}
                for item in page
            ],
        }
        if include_pending:
            # The newest PENDING_SCAN signals without an outcome are scanned;
            # pending_total counts the matches among them.
            content["pending_scan_complete"] = len(scanned) < PENDING_SCAN
            content["pending_total"] = len(pending)
            content["pending"] = [pending_view(item) for item in pending[:limit]]
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    @router.get("/scoreboard")
    async def read_scoreboard(
        request: Request,
        strategy_id: str | None = Query(default=None, max_length=128),
        symbol: str | None = Query(default=None, max_length=20),
        timeframe: str | None = Query(default=None, max_length=8),
    ) -> JSONResponse:
        """LM1b (#650): per strategy x instrument x timeframe, from C-111."""
        local(request)
        _, outcomes = stores(request)
        link_store = getattr(request.app.state, "signal_link_store", None)
        try:
            items = await outcomes.all()
            # LM1c: the owner's current decision links (None when not stored).
            links = current(await link_store.all()) if link_store else None
        except LineageError as exc:
            raise error(422, "SIGNAL_OUTCOMES_EVIDENCE_INVALID") from exc
        by_signal = {item.signal_id: item for item in items}
        with_outcome = set(by_signal)
        chosen = [
            item
            for item in items
            if (strategy_id is None or item.strategy_id == strategy_id)
            and (symbol is None or item.symbol == symbol)
            and (timeframe is None or item.timeframe == timeframe)
        ]
        return JSONResponse(
            _jsonable(
                {
                    "label": LABEL,
                    "rule": (
                        "A scoreboard is for learning and for proposing "
                        "pre-registered studies; it never makes a signal "
                        "actionable. Only a pre-registered forward pass does."
                    ),
                    "outcomes": len(chosen),
                    "decision_links": (
                        None
                        if links is None
                        else {
                            "current": len(links),
                            "pending_outcome": sum(
                                1
                                for link in links
                                if link.signal.artifact_id not in with_outcome
                            ),
                            # LM1d: left out of every owner-decision comparison.
                            "excluded_after_outcome": sum(
                                1
                                for link in links
                                if linked_after_outcome(
                                    link, by_signal.get(link.signal.artifact_id)
                                )
                            ),
                        }
                    ),
                    "groups": scoreboard(chosen, links),
                }
            ),
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/{signal_id}")
    async def read_outcome(signal_id: str, request: Request) -> JSONResponse:
        local(request)
        _, outcomes = stores(request)
        try:
            UUID(signal_id)
        except ValueError as exc:
            raise error(404, "SIGNAL_OUTCOME_NOT_FOUND") from exc
        try:
            found = await outcomes.find(signal_id)
        except LineageError as exc:
            raise error(422, "SIGNAL_OUTCOMES_EVIDENCE_INVALID") from exc
        if found is None:
            raise error(404, "SIGNAL_OUTCOME_NOT_FOUND")
        return JSONResponse(view(found), headers={"Cache-Control": "no-store"})

    return router
