"""Append-only store for C-110 signal-engine records (SE1).

Signals are kept in the existing lineage store. One record per natural key
(strategy, version, market, symbol, timeframe, candle close): the first stored
evaluation wins and a repeat evaluation of the same candle returns it
unchanged. A repeat that disagrees on the strategy digest, the side or the
dataset digest means the evidence changed under the same identity and fails
closed (reported as a conflict, never a silent no-op).

Research evidence only: no order path and no execution authority.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from datetime import datetime

from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from trading_platform_api.desk_cache import VerifiedRecords
from trading_platform_api.lineage.codec import LineageError, LineageKey
from trading_platform_api.lineage.store import SqlAlchemyLineageStore
from trading_platform_api.lineage.tables import records
from trading_platform_api.research.signal_record import SignalRecord


class SignalConflictError(LineageError):
    """A repeat evaluation contradicts the stored signal for the same candle."""


def signal_key(signal_id: str) -> LineageKey:
    return LineageKey("C-110", signal_id, "1")


class SignalStore:
    def __init__(self, session_factory: Callable[[], AsyncSession]):
        self.sessions = session_factory
        self.verified: VerifiedRecords[SignalRecord] = VerifiedRecords("C-110", "1")

    async def _read(
        self, store: SqlAlchemyLineageStore, signal_id: str
    ) -> SignalRecord:
        record = await store.get(signal_key(signal_id))
        if type(record) is not SignalRecord:
            raise LineageError("Not a signal record.")
        return record

    async def append(self, record: SignalRecord) -> tuple[SignalRecord, bool]:
        """Store ``record`` unless its candle is already recorded.

        Returns the stored record and whether this call created it.
        """
        if type(record) is not SignalRecord:
            raise LineageError("Only C-110 signal records can be stored here.")
        signal_id = str(record.signal_id)
        async with self.sessions() as session:
            async with session.begin():
                await session.execute(
                    select(
                        func.pg_advisory_xact_lock(
                            func.hashtextextended("C-110:" + signal_id, 0)
                        )
                    )
                )
                store = SqlAlchemyLineageStore(session)
                exists = (
                    await session.execute(
                        select(records.c.record_id).where(
                            records.c.contract_id == "C-110",
                            records.c.record_id == signal_id,
                            records.c.version == "1",
                        )
                    )
                ).scalar_one_or_none()
                if exists is not None:
                    saved = await self._read(store, signal_id)
                    if (
                        saved.strategy_sha256,
                        saved.side,
                        saved.dataset_sha256,
                    ) != (record.strategy_sha256, record.side, record.dataset_sha256):
                        raise SignalConflictError(
                            "A different signal is already recorded for this candle."
                        )
                    return saved, False
                await store.append(record)
                if await self._read(store, signal_id) != record:
                    raise LineageError("Signal transaction readback failed.")
        return record, True

    async def get(self, signal_id: str) -> SignalRecord:
        async with self.sessions() as session:
            return await self._read(SqlAlchemyLineageStore(session), signal_id)

    async def find(self, signal_id: str) -> SignalRecord | None:
        """The stored signal, or None when no C-110 record has this id."""
        async with self.sessions() as session:
            exists = (
                await session.execute(
                    select(records.c.record_id).where(
                        records.c.contract_id == "C-110",
                        records.c.record_id == signal_id,
                        records.c.version == "1",
                    )
                )
            ).scalar_one_or_none()
            if exists is None:
                return None
            return await self._read(SqlAlchemyLineageStore(session), signal_id)

    async def created_since(self, since: datetime, limit: int) -> list[SignalRecord]:
        """Up to ``limit`` signals created at or after ``since``, oldest first
        (LM1d: the stored EXITs after a page of outcomes)."""
        async with self.sessions() as session:
            ids: list[str] = list(
                (
                    await session.execute(
                        select(records.c.record_id)
                        .where(
                            records.c.contract_id == "C-110",
                            records.c.version == "1",
                            records.c.occurred_at >= since,
                        )
                        .order_by(records.c.occurred_at, records.c.record_id)
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
            store = SqlAlchemyLineageStore(session)
            return [await self._read(store, str(value)) for value in ids]

    async def recent(self, limit: int) -> list[SignalRecord]:
        """The ``limit`` most recently created signals, newest first.

        E3 (#516): a signal verified before is reused while PostgreSQL still
        computes the same hash for its stored document.
        """
        async with self.sessions() as session:
            ids: list[str] = list(
                (
                    await session.execute(
                        select(records.c.record_id)
                        .where(
                            records.c.contract_id == "C-110", records.c.version == "1"
                        )
                        .order_by(records.c.occurred_at.desc(), records.c.record_id)
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
            store = SqlAlchemyLineageStore(session)
            return await self.verified.read(
                session, ids, lambda value: self._read(store, value)
            )

    async def recent_matching(
        self, limit: int, wanted: Mapping[str, Collection[str]]
    ) -> list[SignalRecord]:
        """Those of ``recent(limit)`` whose named text fields have one of the
        wanted values, in the same order.

        The database picks them by the stored document, so only the matching
        records are read and verified, not every signal in the window.
        """
        window = (
            select(records.c.record_id, records.c.occurred_at, records.c.document)
            .where(records.c.contract_id == "C-110", records.c.version == "1")
            .order_by(records.c.occurred_at.desc(), records.c.record_id)
            .limit(limit)
            .subquery()
        )
        payload = cast(window.c.document, JSONB)["payload"]
        query = (
            select(window.c.record_id)
            .where(
                *(payload[name].astext.in_(values) for name, values in wanted.items())
            )
            .order_by(window.c.occurred_at.desc(), window.c.record_id)
        )
        async with self.sessions() as session:
            ids: list[str] = list((await session.execute(query)).scalars().all())
            store = SqlAlchemyLineageStore(session)
            return [await self._read(store, str(value)) for value in ids]

    async def latest_matching(
        self, wanted: Mapping[str, Collection[str]]
    ) -> SignalRecord | None:
        """The most recently created signal whose named text fields have one of
        the wanted values, however old; None when there is none. One record is
        read and verified."""
        payload = cast(records.c.document, JSONB)["payload"]
        query = (
            select(records.c.record_id)
            .where(
                records.c.contract_id == "C-110",
                records.c.version == "1",
                *(payload[name].astext.in_(values) for name, values in wanted.items()),
            )
            .order_by(records.c.occurred_at.desc(), records.c.record_id)
            .limit(1)
        )
        async with self.sessions() as session:
            found = (await session.execute(query)).scalar_one_or_none()
            if found is None:
                return None
            return await self._read(SqlAlchemyLineageStore(session), str(found))
