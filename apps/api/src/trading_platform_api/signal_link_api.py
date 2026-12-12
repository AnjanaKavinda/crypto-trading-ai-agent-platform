"""Local-only C-112 decision–signal links (LM1c, #650; owner-answer:LM1c).

``POST /api/research/decision-journal/{entry_id}/signal-links`` links one
stored C-107 decision to the C-110 signal it considered. The server reads
both records, classifies the decision against the signal by the owner's table
(``learning/signal_link.py``) and appends a C-112 link. A repeat of the same
decision and signal returns the stored link; a correction names the link it
supersedes. A signal created after the decision was recorded is refused (no
hindsight links). ``GET`` on the same path lists the decision's current links.

The scoreboard (LM1b) compares followed / skipped / acted against with each
signal's C-111 outcome. Research only: no order path, no authority, and a
link never makes a signal actionable.

LM1d (#676): every served link carries ``linked_after_outcome`` (recorded at or
after its signal's outcome became known; computed on read from the stored
C-111, nothing stored is rewritten) and ``outcome_known_at``.
``GET .../signal-candidates`` lists the signals the POST would accept.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trading_platform_api.contracts.serialization import canonical_json_dumps
from trading_platform_api.learning.decision_journal import (
    FuturesDecisionJournalEntry,
    ResearchDecisionJournalEntry,
    SnapshotDecisionJournalEntry,
)
from trading_platform_api.learning.signal_link import DecisionSignalLink, link_action
from trading_platform_api.lineage.codec import LineageError, LineageKey
from trading_platform_api.lineage.store import SqlAlchemyLineageStore
from trading_platform_api.lineage.tables import records
from trading_platform_api.research.signal_outcome import SignalOutcomeRecord
from trading_platform_api.research.signal_record import SignalRecord
from trading_platform_api.research.signal_scoreboard import (
    linked_after_outcome,
    outcome_known_at,
)
from trading_platform_api.spot_symbols import BY_INSTRUMENT
from trading_platform_api.strategy.contracts import VersionReference
from trading_platform_api.strategy_api import StrategySignalApiError

LABEL = "RESEARCH — NOT PROVEN (owner decision vs research signal; never actionable)"
MAX_BODY = 8192
# Candidate list (LM1d): at most this many signals are served, newest first,
# from at most CANDIDATE_SCAN signals created before the decision.
MAX_CANDIDATES = 200
CANDIDATE_SCAN = 2000
Decision = (
    ResearchDecisionJournalEntry
    | SnapshotDecisionJournalEntry
    | FuturesDecisionJournalEntry
)


def error(status: int, code: str) -> StrategySignalApiError:
    return StrategySignalApiError(
        status=status,
        code=code,
        title="Decision–signal link rejected",
        detail="Nothing was recorded.",
    )


def view(
    link: DecisionSignalLink, outcome: SignalOutcomeRecord | None = None
) -> dict[str, Any]:
    served: dict[str, Any] = json.loads(canonical_json_dumps(link))
    # LM1d: computed on read from the stored C-111 (None while none is stored).
    served["linked_after_outcome"] = linked_after_outcome(link, outcome)
    served["outcome_known_at"] = (
        None if outcome is None else outcome_known_at(outcome).isoformat()
    )
    return served


def decision_match(decision: Decision) -> tuple[str, str | None, str] | None:
    """(market, symbol, timeframe) of a C-107v2 or v3 decision; None for C-107v1,
    which records no instrument. An unknown instrument matches no signal."""
    if isinstance(decision, FuturesDecisionJournalEntry):
        observed_futures = decision.futures_observation
        return ("usdm", observed_futures.symbol, observed_futures.interval)
    if not isinstance(decision, SnapshotDecisionJournalEntry):
        return None
    observed = decision.snapshot_observation
    listing = BY_INSTRUMENT.get(observed.instrument_id)
    return ("spot", listing.symbol if listing else None, observed.timeframe)


def current(links: Iterable[DecisionSignalLink]) -> list[DecisionSignalLink]:
    """The links no other link supersedes."""
    items = list(links)
    replaced = {str(item.supersedes.artifact_id) for item in items if item.supersedes}
    return [item for item in items if str(item.link_id) not in replaced]


class LinkBody(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    signal_id: UUID
    note: str = Field(default="", max_length=2000, strict=True)
    supersedes_link_id: UUID | None = None
    correction_reason: str | None = Field(default=None, max_length=2000, strict=True)


class SignalLinkStore:
    """Append-only C-112 store, serialised per decision."""

    def __init__(
        self,
        session_factory: Callable[[], AsyncSession],
        *,
        clock: Callable[[], datetime] | None = None,
    ):
        self.sessions = session_factory
        self.clock = clock or (lambda: datetime.now(UTC))

    @staticmethod
    async def _ids(session: AsyncSession, contract: str, record_id: str) -> list[str]:
        rows = await session.execute(
            select(records.c.version).where(
                records.c.contract_id == contract, records.c.record_id == record_id
            )
        )
        found: list[object] = list(rows.scalars().all())
        return [str(item) for item in found]

    @staticmethod
    async def _links(session: AsyncSession) -> list[DecisionSignalLink]:
        ids: list[object] = list(
            (
                await session.execute(
                    select(records.c.record_id).where(
                        records.c.contract_id == "C-112", records.c.version == "1"
                    )
                )
            )
            .scalars()
            .all()
        )
        store = SqlAlchemyLineageStore(session)
        found: list[DecisionSignalLink] = []
        for item in ids:
            record = await store.get(LineageKey("C-112", str(item), "1"))
            if type(record) is not DecisionSignalLink:
                raise LineageError("Not a decision–signal link.")
            found.append(record)
        return found

    async def _decision(
        self, session: AsyncSession, store: SqlAlchemyLineageStore, entry_id: UUID
    ) -> Decision:
        versions = [
            v
            for v in await self._ids(session, "C-107", str(entry_id))
            if v in ("1", "2", "3")
        ]
        if len(versions) != 1:
            raise error(404, "JOURNAL_ENTRY_NOT_FOUND")
        decision = await store.get(LineageKey("C-107", str(entry_id), versions[0]))
        if not isinstance(
            decision,
            (
                ResearchDecisionJournalEntry,
                SnapshotDecisionJournalEntry,
                FuturesDecisionJournalEntry,
            ),
        ):
            raise LineageError("Not a journal entry.")
        return decision

    async def candidates(
        self, entry_id: UUID, limit: int
    ) -> tuple[Decision, list[SignalRecord], list[DecisionSignalLink]]:
        """The signals the link POST would accept for this decision, newest
        first: created at or before the decision was recorded, on the
        decision's instrument and timeframe (C-107v2), and not a signal whose
        link was corrected away (the POST refuses those). Bounded: at most
        ``limit`` of the newest ``CANDIDATE_SCAN`` signals before the decision.
        Also the decision's current links."""
        async with self.sessions() as session:
            store = SqlAlchemyLineageStore(session)
            decision = await self._decision(session, store, entry_id)
            match = decision_match(decision)
            history = [
                item
                for item in await self._links(session)
                if item.decision.artifact_id == entry_id
            ]
            mine = current(history)
            live = {item.signal.artifact_id for item in mine}
            refused = {item.signal.artifact_id for item in history} - live
            ids: list[object] = list(
                (
                    await session.execute(
                        select(records.c.record_id)
                        .where(
                            records.c.contract_id == "C-110",
                            records.c.version == "1",
                            records.c.occurred_at <= decision.recorded_at,
                        )
                        .order_by(records.c.occurred_at.desc(), records.c.record_id)
                        .limit(CANDIDATE_SCAN)
                    )
                )
                .scalars()
                .all()
            )
            found: list[SignalRecord] = []
            for item in ids:
                signal = await store.get(LineageKey("C-110", str(item), "1"))
                if not isinstance(signal, SignalRecord):
                    raise LineageError("Not a signal record.")
                if (
                    signal.created_at > decision.recorded_at
                    or signal.signal_id in refused
                    or (
                        match is not None
                        and (signal.market, signal.symbol, signal.timeframe) != match
                    )
                ):
                    continue
                found.append(signal)
                if len(found) >= limit:
                    break
        return decision, found, mine

    async def all(self) -> list[DecisionSignalLink]:
        async with self.sessions() as session:
            return await self._links(session)

    async def for_decision(self, entry_id: UUID) -> list[DecisionSignalLink]:
        return [
            item for item in await self.all() if item.decision.artifact_id == entry_id
        ]

    async def link(
        self, entry_id: UUID, body: LinkBody
    ) -> tuple[DecisionSignalLink, bool]:
        async with self.sessions() as session:
            async with session.begin():
                await session.execute(
                    select(
                        func.pg_advisory_xact_lock(
                            func.hashtextextended("C-112:" + str(entry_id), 0)
                        )
                    )
                )
                store = SqlAlchemyLineageStore(session)
                decision = await self._decision(session, store, entry_id)
                if await self._ids(session, "C-110", str(body.signal_id)) != ["1"]:
                    raise error(404, "SIGNAL_NOT_FOUND")
                signal = await store.get(LineageKey("C-110", str(body.signal_id), "1"))
                if not isinstance(signal, SignalRecord):
                    raise LineageError("Not a signal record.")
                if signal.created_at > decision.recorded_at:
                    raise error(422, "SIGNAL_AFTER_DECISION")
                # #673 (Codex on #682): a directional Futures decision is
                # compared only with a signal on its own market, symbol and
                # interval. v1/v2 links keep their unchanged rules.
                if isinstance(decision, FuturesDecisionJournalEntry) and (
                    signal.market,
                    signal.symbol,
                    signal.timeframe,
                ) != decision_match(decision):
                    raise error(422, "SIGNAL_SCOPE_MISMATCH")
                history = [
                    item
                    for item in await self._links(session)
                    if item.decision.artifact_id == entry_id
                ]
                mine = current(history)
                same = [
                    item for item in mine if item.signal.artifact_id == signal.signal_id
                ]
                parent: DecisionSignalLink | None = None
                if body.supersedes_link_id is None:
                    if body.correction_reason is not None:
                        raise error(422, "SIGNAL_LINK_REQUEST_INVALID")
                    if same:
                        return same[0], False
                    # A link to this signal was corrected away: a delayed retry
                    # must not bring it back as a second current link.
                    if any(
                        item.signal.artifact_id == signal.signal_id for item in history
                    ):
                        raise error(409, "SIGNAL_LINK_SUPERSEDED")
                else:
                    matches = [
                        item for item in mine if item.link_id == body.supersedes_link_id
                    ]
                    if not matches:
                        raise error(409, "SIGNAL_LINK_NOT_CURRENT")
                    parent = matches[0]
                    if same and same[0] is not parent:
                        raise error(409, "SIGNAL_LINK_EXISTS")
                link = DecisionSignalLink(
                    decision=VersionReference(
                        "C-107",
                        decision.entry_id,
                        decision.schema_version,
                        decision.content_sha256,
                    ),
                    signal=VersionReference(
                        "C-110", signal.signal_id, "1", signal.content_sha256
                    ),
                    declared_action=link_action(
                        decision.declared_action,
                        getattr(decision, "direction", None),
                    ),
                    signal_side=signal.side,
                    decision_recorded_at=decision.recorded_at,
                    signal_created_at=signal.created_at,
                    recorded_at=self.clock(),
                    note=body.note,
                    supersedes=(
                        VersionReference(
                            "C-112", parent.link_id, "1", parent.content_sha256
                        )
                        if parent
                        else None
                    ),
                    correction_reason=body.correction_reason if parent else None,
                )
                await store.append(link)
                if await store.get(LineageKey("C-112", str(link.link_id), "1")) != link:
                    raise LineageError("Link transaction readback failed.")
        return link, True


def create_signal_link_router() -> APIRouter:
    router = APIRouter(
        prefix="/api/research/decision-journal", tags=["research-journal"]
    )

    def service(request: Request) -> SignalLinkStore:
        settings = request.app.state.settings
        if settings.mode.value != "research" or settings.environment.value not in {
            "dev",
            "test",
        }:
            raise error(403, "SIGNAL_LINK_LOCAL_RESEARCH_REQUIRED")
        store = getattr(request.app.state, "signal_link_store", None)
        if store is None:
            raise error(503, "SIGNAL_LINK_STORAGE_UNAVAILABLE")
        return store

    async def outcomes_of(
        request: Request, links: Iterable[UUID]
    ) -> dict[UUID, SignalOutcomeRecord | None]:
        """The stored C-111 per signal (None: none stored, or no store)."""
        store = getattr(request.app.state, "signal_outcome_store", None)
        found: dict[UUID, SignalOutcomeRecord | None] = {}
        for signal_id in links:
            if signal_id not in found:
                found[signal_id] = (
                    None if store is None else await store.find(str(signal_id))
                )
        return found

    @router.post("/{entry_id}/signal-links")
    async def link(entry_id: UUID, request: Request) -> JSONResponse:
        store = service(request)
        allowed = request.app.state.allowed_origin
        if allowed is None or request.headers.get("origin") != allowed:
            raise error(403, "SIGNAL_LINK_ORIGIN_REQUIRED")
        if (
            request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "application/json"
        ):
            raise error(415, "SIGNAL_LINK_JSON_REQUIRED")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_BODY:
                raise error(413, "SIGNAL_LINK_REQUEST_TOO_LARGE")
            raw.extend(chunk)
        try:
            body = LinkBody.model_validate_json(bytes(raw))
        except ValueError as exc:
            raise error(422, "SIGNAL_LINK_REQUEST_INVALID") from exc
        if (body.supersedes_link_id is None) != (body.correction_reason is None) or (
            body.correction_reason is not None and not body.correction_reason.strip()
        ):
            raise error(422, "SIGNAL_LINK_REQUEST_INVALID")
        try:
            saved, created = await store.link(entry_id, body)
        except StrategySignalApiError:
            raise
        except (LineageError, ValueError, TypeError) as exc:
            raise error(422, "SIGNAL_LINK_EVIDENCE_INVALID") from exc
        except Exception as exc:
            raise error(503, "SIGNAL_LINK_STORAGE_UNCONFIRMED") from exc
        try:
            outcome = (await outcomes_of(request, [saved.signal.artifact_id]))[
                saved.signal.artifact_id
            ]
        except Exception:  # noqa: BLE001 - best effort after the link is stored
            # The link is stored; any failure to read its outcome serves the
            # mark as undetermined (None) rather than a stored link as failed.
            outcome = None
        return JSONResponse(
            {"label": LABEL, "created": created, "link": view(saved, outcome)},
            status_code=201 if created else 200,
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/{entry_id}/signal-links")
    async def read_links(entry_id: UUID, request: Request) -> JSONResponse:
        store = service(request)
        try:
            links = await store.for_decision(entry_id)
            live = current(links)
            outcomes = await outcomes_of(
                request, [item.signal.artifact_id for item in live]
            )
        except (LineageError, ValueError, TypeError) as exc:
            raise error(422, "SIGNAL_LINK_EVIDENCE_INVALID") from exc
        return JSONResponse(
            {
                "label": LABEL,
                "items": [
                    view(item, outcomes[item.signal.artifact_id]) for item in live
                ],
                "superseded": len(links) - len(live),
            },
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/{entry_id}/signal-candidates")
    async def read_candidates(
        entry_id: UUID,
        request: Request,
        limit: int = Query(default=50, ge=1, le=MAX_CANDIDATES),
    ) -> JSONResponse:
        """LM1d (#676): the C-110 signals the link POST would accept."""
        store = service(request)
        now = store.clock()
        try:
            decision, found, mine = await store.candidates(entry_id, limit)
            outcomes = await outcomes_of(request, [item.signal_id for item in found])
        except StrategySignalApiError:
            raise
        except (LineageError, ValueError, TypeError) as exc:
            raise error(422, "SIGNAL_LINK_EVIDENCE_INVALID") from exc
        linked = {item.signal.artifact_id for item in mine}
        match = decision_match(decision)
        items = []
        for signal in found:
            outcome = outcomes[signal.signal_id]
            known = None if outcome is None else outcome_known_at(outcome)
            items.append(
                {
                    "signal_id": str(signal.signal_id),
                    "strategy_id": signal.strategy_id,
                    "strategy_version": signal.strategy_version,
                    "market": signal.market,
                    "symbol": signal.symbol,
                    "timeframe": signal.timeframe,
                    "side": signal.side,
                    "candle_close_time": signal.candle_close_time.isoformat(),
                    "created_at": signal.created_at.isoformat(),
                    # settled: an outcome is stored; open: a BUY/SELL whose
                    # simulated trade has no stored outcome yet; pending: a
                    # NO_TRADE/EXIT whose horizon has no stored outcome yet.
                    "outcome_status": (
                        "settled"
                        if outcome is not None
                        else "open"
                        if signal.side in {"BUY", "SELL"}
                        else "pending"
                    ),
                    "outcome_known_at": None if known is None else known.isoformat(),
                    # Whether a link recorded now would be linked_after_outcome
                    # (None while no outcome is stored).
                    "linked_after_outcome_if_linked_now": (
                        None if known is None else now >= known
                    ),
                    "already_linked": signal.signal_id in linked,
                }
            )
        return JSONResponse(
            {
                "label": LABEL,
                "decision_recorded_at": decision.recorded_at.isoformat(),
                "match": (
                    None
                    if match is None
                    else {"market": match[0], "symbol": match[1], "timeframe": match[2]}
                ),
                "limit": limit,
                "items": items,
            },
            headers={"Cache-Control": "no-store"},
        )

    return router
