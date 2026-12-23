"""Practice signals: three append-only tables of their own (migration 0024).

Signals, state events and decisions are only ever inserted (the database
refuses anything else). Nothing here reads or writes the research-signal
records, the decision journal or any other existing table.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import uuid4

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    func,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from trading_platform_api.practice_signals.document import digest, parse
from trading_platform_api.practice_signals.rules import Event

metadata = MetaData()
signals = Table(
    "practice_signals",
    metadata,
    Column("signal_id", String(36), primary_key=True),
    Column("rules_version", String(64), nullable=False),
    Column("setup", String(8), nullable=False),
    Column("coin", String(20), nullable=False),
    Column("timeframe", String(8), nullable=False),
    Column("side", String(8), nullable=False),
    Column("candle_close_time", DateTime(timezone=True), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("stars", Integer, nullable=False),
    Column("document", JSONB, nullable=False),
    Column("document_sha256", String(64), nullable=False),
)
events = Table(
    "practice_signal_events",
    metadata,
    Column("signal_id", String(36), primary_key=True),
    Column("state", String(16), primary_key=True),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Column("detail", JSONB, nullable=False),
)
decisions = Table(
    "practice_signal_decisions",
    metadata,
    Column("decision_id", String(36), primary_key=True),
    Column("signal_id", String(36), nullable=False),
    Column("choice", String(16), nullable=False),
    Column("reason", Text, nullable=False),
    Column("state", String(16), nullable=False),
    Column("decided_at", DateTime(timezone=True), nullable=False),
)
ENDED = ("CANCELLED", "CLOSED")
# What ``add_signal`` did.
STORED, ALREADY_OPEN, ALREADY_STORED = "STORED", "ALREADY_OPEN", "ALREADY_STORED"
CHOICES = ("FOLLOW", "PAPER_ONLY", "SKIP")


class PracticeStoreError(ValueError):
    """Stored data that does not verify: nothing is served from it."""


class OutcomeKnown(RuntimeError):
    """The signal has already ended: no decision is recorded."""


@dataclass
class Stored:
    document: dict[str, Any]
    events: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)

    @property
    def status(self) -> str:
        states = {event["state"] for event in self.events}
        for state in ("CLOSED", "CANCELLED", "TRIGGERED"):
            if state in states:
                return state
        return "ACTIVE"

    @property
    def ended(self) -> dict[str, Any] | None:
        return next((e for e in self.events if e["state"] in ENDED), None)


def event_detail(event: Event) -> dict[str, Any]:
    def text(value: Decimal | None, places: int | None = None) -> str | None:
        if value is None:
            return None
        return format(round(value, places) if places else value, "f")

    return {
        "reason": event.reason,
        "price": text(event.price),
        "gross_r": text(event.gross_r, 4),
        "net_r": text(event.net_r, 4),
        "missing_minutes": event.missing_minutes,
    }


class Store(Protocol):
    async def add_signal(self, document: dict[str, Any]) -> str: ...
    async def add_events(
        self, signal_id: str, found: Sequence[Event], now: datetime
    ) -> int: ...
    async def add_decision(
        self, signal_id: str, choice: str, reason: str, now: datetime
    ) -> dict[str, Any]: ...
    async def get(self, signal_id: str) -> Stored | None: ...
    async def unfinished(self) -> list[Stored]: ...
    async def newest(
        self,
        limit: int | None,
        *,
        rules_version: str | None = None,
        coin: str | None = None,
        timeframe: str | None = None,
        setup: str | None = None,
        min_stars: int | None = None,
    ) -> list[Stored]: ...


class PracticeStore:
    def __init__(self, session_factory: Callable[[], AsyncSession]):
        self.sessions = session_factory

    @staticmethod
    async def _lock(session: AsyncSession, key: str) -> None:
        await session.execute(
            select(
                func.pg_advisory_xact_lock(
                    func.hashtextextended(f"practice-signals:{key}", 0)
                )
            )
        )

    async def _load(self, session: AsyncSession, rows: Sequence[Any]) -> list[Stored]:
        found: dict[str, Stored] = {}
        for row in rows:
            document = dict(row.document)
            if (
                digest(document) != row.document_sha256
                or document.get("signal_id") != row.signal_id
            ):
                raise PracticeStoreError("a stored practice signal does not verify")
            found[row.signal_id] = Stored(document)
        if not found:
            return []
        ids = list(found)
        for event in await session.execute(
            select(events)
            .where(events.c.signal_id.in_(ids))
            .order_by(events.c.occurred_at, events.c.state.desc())
        ):
            found[event.signal_id].events.append(
                {
                    "state": event.state,
                    "occurred_at": event.occurred_at,
                    "recorded_at": event.recorded_at,
                    **event.detail,
                }
            )
        for row in await session.execute(
            select(decisions)
            .where(decisions.c.signal_id.in_(ids))
            .order_by(decisions.c.decided_at, decisions.c.decision_id)
        ):
            found[row.signal_id].decisions.append(
                {
                    "decision_id": row.decision_id,
                    "choice": row.choice,
                    "reason": row.reason,
                    "state": row.state,
                    "decided_at": row.decided_at,
                }
            )
        return list(found.values())

    async def add_signal(self, document: dict[str, Any]) -> str:
        """One open signal per coin, timeframe and direction, across S1 to S3
        and across rules versions (a v1 signal still open blocks a v2 one, as it
        would block a v1 one): the first stands and a later one is not created."""
        same = {name: document[name] for name in ("coin", "timeframe", "side")}
        async with self.sessions() as session, session.begin():
            await self._lock(session, "|".join(same.values()))
            known = await session.execute(
                select(signals.c.signal_id).where(
                    signals.c.signal_id == document["signal_id"]
                )
            )
            if known.first() is not None:
                return ALREADY_STORED
            open_one = await session.execute(
                select(signals.c.signal_id)
                .where(
                    *(signals.c[name] == value for name, value in same.items()),
                    ~select(events.c.signal_id)
                    .where(
                        events.c.signal_id == signals.c.signal_id,
                        events.c.state.in_(ENDED),
                    )
                    .exists(),
                )
                .limit(1)
            )
            if open_one.first() is not None:
                return ALREADY_OPEN
            added = await session.execute(
                pg_insert(signals)
                .values(
                    signal_id=document["signal_id"],
                    rules_version=document["rules_version"],
                    **same,
                    setup=document["setup"],
                    candle_close_time=parse(document["candle_close_time"]),
                    created_at=parse(document["created_at"]),
                    stars=document["strength"]["stars"],
                    document=document,
                    document_sha256=digest(document),
                )
                .on_conflict_do_nothing()
                .returning(signals.c.signal_id)
            )
            return STORED if added.first() is not None else ALREADY_STORED

    async def add_events(
        self, signal_id: str, found: Sequence[Event], now: datetime
    ) -> int:
        """New state changes only; nothing after the signal has ended."""
        count = 0
        async with self.sessions() as session, session.begin():
            await self._lock(session, signal_id)
            if await self._ended(session, signal_id):
                return 0
            for event in found:
                added = await session.execute(
                    pg_insert(events)
                    .values(
                        signal_id=signal_id,
                        state=event.state,
                        occurred_at=event.at,
                        recorded_at=now,
                        detail=event_detail(event),
                    )
                    .on_conflict_do_nothing()
                    .returning(events.c.state)
                )
                count += added.first() is not None
        return count

    @staticmethod
    async def _ended(session: AsyncSession, signal_id: str) -> bool:
        row = await session.execute(
            select(events.c.state).where(
                events.c.signal_id == signal_id, events.c.state.in_(ENDED)
            )
        )
        return row.first() is not None

    async def add_decision(
        self, signal_id: str, choice: str, reason: str, now: datetime
    ) -> dict[str, Any]:
        async with self.sessions() as session, session.begin():
            await self._lock(session, signal_id)
            if await self._ended(session, signal_id):
                raise OutcomeKnown(signal_id)
            states = await session.execute(
                select(events.c.state).where(events.c.signal_id == signal_id)
            )
            row = {
                "decision_id": str(uuid4()),
                "choice": choice,
                "reason": reason,
                "state": "TRIGGERED" if states.first() else "ACTIVE",
                "decided_at": now,
            }
            await session.execute(decisions.insert().values(signal_id=signal_id, **row))
            return row

    async def get(self, signal_id: str) -> Stored | None:
        async with self.sessions() as session:
            rows = await session.execute(
                select(signals).where(signals.c.signal_id == signal_id)
            )
            found = await self._load(session, rows.all())
        return found[0] if found else None

    async def unfinished(self) -> list[Stored]:
        async with self.sessions() as session:
            rows = await session.execute(
                select(signals)
                .where(
                    ~select(events.c.signal_id)
                    .where(
                        events.c.signal_id == signals.c.signal_id,
                        events.c.state.in_(ENDED),
                    )
                    .exists()
                )
                .order_by(signals.c.created_at)
            )
            return await self._load(session, rows.all())

    async def changed_since(self, since: datetime) -> list[Stored]:
        """Signals created, or with an event recorded, at or after ``since``."""
        async with self.sessions() as session:
            rows = await session.execute(
                select(signals)
                .where(
                    (signals.c.created_at >= since)
                    | signals.c.signal_id.in_(
                        select(events.c.signal_id).where(events.c.recorded_at >= since)
                    )
                )
                .order_by(signals.c.created_at, signals.c.signal_id)
            )
            return await self._load(session, rows.all())

    async def newest(
        self,
        limit: int | None,
        *,
        rules_version: str | None = None,
        coin: str | None = None,
        timeframe: str | None = None,
        setup: str | None = None,
        min_stars: int | None = None,
    ) -> list[Stored]:
        query = select(signals).order_by(
            signals.c.candle_close_time.desc(), signals.c.signal_id
        )
        wanted = {
            "rules_version": rules_version,
            "coin": coin,
            "timeframe": timeframe,
            "setup": setup,
        }
        for name, value in wanted.items():
            if value is not None:
                query = query.where(signals.c[name] == value)
        if min_stars is not None:
            query = query.where(signals.c.stars >= min_stars)
        if limit is not None:
            query = query.limit(limit)
        async with self.sessions() as session:
            rows = await session.execute(query)
            return await self._load(session, rows.all())
