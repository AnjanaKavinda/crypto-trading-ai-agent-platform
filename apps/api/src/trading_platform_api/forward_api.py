"""Local-only forward (prospective) stage API for protocol v2 candidates (E2f2).

- ``POST /api/research/forward/verdicts`` imports one owner study report as a
  C-109v1/v2 verdict plus its C-109v3 hurdle rows (digests checked,
  append-only; a re-import of the same bytes returns the stored verdict and
  attaches its hurdles once; a different file for a stored study/candidate is
  refused).
- ``GET /api/research/forward/verdicts`` lists the imported verdicts: protocol
  v2 study verdicts (C-109v1) under ``items`` and carry / gold study verdicts
  (C-109v2, RV1 #621) under ``protocol_verdicts``; each with ``hurdles`` or
  ``hurdles_unavailable`` (FW1 item 3, #638).
- ``GET /api/research/forward/{strategy_id}?version=1`` replays the frozen
  candidate over the persisted Spot snapshots from the prospective start and
  returns its SIMULATED signals, forward stats and stage status.

Research evidence only: no order path, no qualification/approval/execution
authority.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trading_platform_api.contracts.serialization import canonical_json_dumps
from trading_platform_api.desk_cache import VerifiedRecords, cached_spot
from trading_platform_api.lineage.codec import LineageError, LineageKey
from trading_platform_api.lineage.policy import PERSONAL_SPOT_INSTRUMENTS
from trading_platform_api.lineage.store import SqlAlchemyLineageStore
from trading_platform_api.lineage.tables import records
from trading_platform_api.research.candles import TIMEFRAME_SECONDS, Candle
from trading_platform_api.research.evaluation import WalkForwardProtocol
from trading_platform_api.research.forward import (
    FORWARD_STRATEGIES,
    ForwardStrategy,
    _day,
    forward_card,
    forward_record,
    history_start,
)
from trading_platform_api.research.forward_history import (
    covering_snapshots,
    merge_windows,
)
from trading_platform_api.research.protocol_verdict import (
    CODE_COMMIT_NOT_RECORDED,
    INTRADAY_FUTURES,
    SPOT_TREND_HOLDOUT,
    ProtocolStudyVerdictRecord,
    protocol_verdict_from_report,
    report_kind,
    served_scope,
)
from trading_platform_api.research.report import _jsonable
from trading_platform_api.research.study_verdict import (
    StudyVerdictRecord,
    verdict_record_from_report,
)
from trading_platform_api.research.v2_verdict_record import (
    V2StudyVerdictRecord,
    is_v2_report,
    v2_verdict_from_report,
)
from trading_platform_api.research.verdict_hurdles import (
    UNAVAILABLE_TEXT,
    VerdictHurdlesRecord,
    hurdles_record,
)
from trading_platform_api.research.walk_forward import V2_STRATEGIES
from trading_platform_api.spot_research import SpotResearchError
from trading_platform_api.spot_research_store import MAX_READ_CANDLES
from trading_platform_api.strategy_api import StrategySignalApiError

PROFILE = "PERSONAL_SPOT_RESEARCH"
MAX_REPORT_BYTES = 4 * 1024 * 1024
MAX_VERDICTS = 1000


def error(status: int, code: str, detail: str | None = None) -> StrategySignalApiError:
    return StrategySignalApiError(
        status=status,
        code=code,
        title="Forward research request rejected",
        detail=detail
        or "The forward research evidence could not be verified; nothing is shown.",
    )


Verdict = StudyVerdictRecord | ProtocolStudyVerdictRecord | V2StudyVerdictRecord


def view(record: Verdict) -> dict[str, Any]:
    served: dict[str, Any] = json.loads(canonical_json_dumps(record))
    if isinstance(record, ProtocolStudyVerdictRecord):
        served.update(served_scope(record))  # FW1 item 6 (#638)
        if record.report_kind == SPOT_TREND_HOLDOUT:
            # FW1 item 8: the report records no commit; none is inferred.
            served["code_commit"] = None
            served["code_commit_note"] = "not recorded in report"
        if record.report_kind == INTRADAY_FUTURES:
            # #674: the commit the report carries, else none is inferred.
            stated = [
                reason.removeprefix("code_commit: ")
                for reason in record.candidates[0].reasons
                if reason.startswith("code_commit: ")
                and reason != CODE_COMMIT_NOT_RECORDED
            ]
            served["code_commit"] = stated[0] if stated else None
            served["code_commit_note"] = None if stated else "not recorded in report"
    return served


def verdict_view(
    record: Verdict, hurdles: VerdictHurdlesRecord | None
) -> dict[str, Any]:
    """FW1 item 3 (#638): the verdict with its report's hurdle rows, or the
    reason they are missing (a verdict imported before C-109v3)."""
    served = view(record)
    if hurdles is None or hurdles.verdict_id != record.verdict_id:
        served["hurdles"] = None
        served["hurdles_unavailable"] = UNAVAILABLE_TEXT
    else:
        served["hurdles"] = json.loads(canonical_json_dumps(hurdles.rows))
        served["hurdles_unavailable"] = None
    return served


class ForwardService:
    def __init__(
        self,
        session_factory: Callable[[], AsyncSession],
        *,
        clock: Callable[[], datetime] | None = None,
    ):
        self.sessions = session_factory
        self.clock = clock or (lambda: datetime.now(UTC))
        # E3 (#516): for the lists only; ``latest_verdict`` reads as before.
        self.verified_hurdles: VerifiedRecords[VerdictHurdlesRecord]
        self.verified_hurdles = VerifiedRecords("C-109", "3")
        self.verified: dict[str, VerifiedRecords[Any]] = {
            version: VerifiedRecords("C-109", version) for version in ("1", "2", "4")
        }

    async def _read(
        self, store: SqlAlchemyLineageStore, record_id: str
    ) -> StudyVerdictRecord:
        key = LineageKey("C-109", record_id, "1")
        record = (await store.resolve((key,)))[key]
        if type(record) is not StudyVerdictRecord:
            raise LineageError("Not a study verdict.")
        return record

    async def _read_v2(
        self, store: SqlAlchemyLineageStore, record_id: str
    ) -> ProtocolStudyVerdictRecord:
        key = LineageKey("C-109", record_id, "2")
        record = (await store.resolve((key,)))[key]
        if type(record) is not ProtocolStudyVerdictRecord:
            raise LineageError("Not a protocol study verdict.")
        return record

    async def _read_v3(
        self, store: SqlAlchemyLineageStore, record_id: str
    ) -> VerdictHurdlesRecord:
        key = LineageKey("C-109", record_id, "3")
        record = (await store.resolve((key,)))[key]
        if type(record) is not VerdictHurdlesRecord:
            raise LineageError("Not a verdict hurdles record.")
        return record

    async def _read_v4(
        self, store: SqlAlchemyLineageStore, record_id: str
    ) -> V2StudyVerdictRecord:
        key = LineageKey("C-109", record_id, "4")
        record = (await store.resolve((key,)))[key]
        if type(record) is not V2StudyVerdictRecord:
            raise LineageError("Not a V2 study verdict.")
        return record

    async def _read_verdict(
        self, store: SqlAlchemyLineageStore, version: str, record_id: str
    ) -> Verdict:
        if version == "1":
            return await self._read(store, record_id)
        if version == "4":
            return await self._read_v4(store, record_id)
        return await self._read_v2(store, record_id)

    async def _ids(self, session: AsyncSession, version: str = "1") -> list[str]:
        ids: list[str] = list(
            (
                await session.execute(
                    select(records.c.record_id)
                    .where(
                        records.c.contract_id == "C-109", records.c.version == version
                    )
                    .order_by(records.c.occurred_at, records.c.record_id)
                    .limit(MAX_VERDICTS + 1)
                )
            )
            .scalars()
            .all()
        )
        if len(ids) > MAX_VERDICTS:
            raise ValueError("Too many study verdicts.")
        return ids

    async def import_report(self, body: bytes) -> tuple[Verdict, VerdictHurdlesRecord]:
        """Store the verdict and its hurdles (C-109v3) of one report.

        FW1 item 3 (owner decision on #638): keyed by the report SHA-256. A
        re-import of the same bytes attaches the hurdles to the existing
        verdict once and creates no second verdict; a different file for a
        study and candidate that already has a verdict is refused.
        """
        report_sha256 = sha256(body).hexdigest()
        try:
            report = json.loads(body)
        except ValueError as exc:
            raise error(422, "FORWARD_REPORT_NOT_JSON") from exc
        if type(report) is not dict:
            raise error(422, "FORWARD_REPORT_NOT_JSON")
        recorded_at = self.clock()
        record: Verdict
        try:
            if is_v2_report(report):
                # #662: a V2 study (F-XS) is stored as C-109 schema 4.
                record = v2_verdict_from_report(
                    report, report_sha256=report_sha256, recorded_at=recorded_at
                )
            elif report_kind(report) is not None:
                record = protocol_verdict_from_report(
                    report, report_sha256=report_sha256, recorded_at=recorded_at
                )
            elif report.get("report_type") == "LEAN_SPOT_WALK_FORWARD_STUDY":
                record = verdict_record_from_report(
                    report, report_sha256=report_sha256, recorded_at=recorded_at
                )
            else:
                raise error(
                    422,
                    "FORWARD_REPORT_UNKNOWN_TYPE",
                    "Not a recognised study report: accepted are protocol v2 "
                    "walk-forward studies, spot-trend-holdout v1 "
                    "(ema-trend-atr-stop v1), funding-carry-8h v1, gold-study v1, "
                    "spot-candidate-tournament v1, intraday-futures-v1 (holdout "
                    "stage), futures-xs-trend v1 and futures-vt-trend v1.",
                )
            hurdles = hurdles_record(report, record, recorded_at=recorded_at)
        except ValueError as exc:
            raise error(422, "FORWARD_REPORT_REJECTED", str(exc)) from exc
        return await self._store(record, hurdles)

    async def _same_study(
        self, session: AsyncSession, store: SqlAlchemyLineageStore, record: Verdict
    ) -> None:
        """Refuse a different file for a study and candidate already stored."""
        version = record.schema_version
        for value in await self._ids(session, version):
            saved = await self._read_verdict(store, version, value)
            if saved.report_sha256 == record.report_sha256:
                continue
            clash: list[str] = []
            if type(saved) is StudyVerdictRecord and type(record) is StudyVerdictRecord:
                if (
                    saved.protocol_id,
                    saved.protocol_version,
                    saved.strategy_id,
                    saved.strategy_version,
                ) == (
                    record.protocol_id,
                    record.protocol_version,
                    record.strategy_id,
                    record.strategy_version,
                ):
                    clash.append(f"{record.strategy_id} v{record.strategy_version}")
            elif (
                type(saved) is type(record)
                and type(record) in (ProtocolStudyVerdictRecord, V2StudyVerdictRecord)
                and isinstance(
                    saved, (ProtocolStudyVerdictRecord, V2StudyVerdictRecord)
                )
                and isinstance(
                    record, (ProtocolStudyVerdictRecord, V2StudyVerdictRecord)
                )
                and (saved.protocol_id, saved.protocol_version)
                == (record.protocol_id, record.protocol_version)
            ):
                stored = {item.candidate_id for item in saved.candidates}
                clash = [
                    item.candidate_id
                    for item in record.candidates
                    if item.candidate_id in stored
                ]
            if clash:
                raise error(
                    422,
                    "FORWARD_REPORT_DIFFERENT_FILE_FOR_SAME_STUDY",
                    f"{record.protocol_id} v{record.protocol_version} "
                    f"({', '.join(clash)}) already has a verdict from report "
                    f"sha256 {saved.report_sha256}; this file "
                    f"({record.report_sha256}) is a different report for the "
                    "same study and candidate and is refused. Re-import that "
                    "exact file to attach its hurdles.",
                )

    async def _store(
        self, record: Verdict, hurdles: VerdictHurdlesRecord
    ) -> tuple[Verdict, VerdictHurdlesRecord]:
        version = record.schema_version
        async with self.sessions() as session:
            async with session.begin():
                # One lock for every C-109 import: the same-study check reads
                # all stored verdicts, so imports are serialised.
                await session.execute(
                    select(
                        func.pg_advisory_xact_lock(
                            func.hashtextextended("C-109:" + PROFILE + ":import", 0)
                        )
                    )
                )
                store = SqlAlchemyLineageStore(session)
                verdict_id = str(record.verdict_id)
                if verdict_id in await self._ids(session, version):
                    saved = await self._read_verdict(store, version, verdict_id)
                    if saved.report_sha256 != record.report_sha256:
                        raise LineageError("Corrupt study verdict identity.")
                else:
                    await self._same_study(session, store, record)
                    await store.append(record)
                    saved = await self._read_verdict(store, version, verdict_id)
                    if saved != record:
                        raise LineageError("Study verdict transaction readback failed.")
                hurdles_id = str(hurdles.hurdles_id)
                if hurdles_id in await self._ids(session, "3"):
                    attached = await self._read_v3(store, hurdles_id)
                    if (
                        attached.report_sha256 != saved.report_sha256
                        or attached.verdict_id != saved.verdict_id
                    ):
                        raise LineageError("Corrupt verdict hurdles identity.")
                else:
                    await store.append(hurdles)
                    attached = await self._read_v3(store, hurdles_id)
                    if attached != hurdles:
                        raise LineageError("Hurdles transaction readback failed.")
            return saved, attached

    async def hurdles(self) -> dict[UUID, VerdictHurdlesRecord]:
        """The C-109v3 hurdle rows by the verdict id they attach to."""
        async with self.sessions() as session:
            store = SqlAlchemyLineageStore(session)
            found = await self.verified_hurdles.read(
                session,
                await self._ids(session, "3"),
                lambda value: self._read_v3(store, value),
            )
            return {item.verdict_id: item for item in found}

    async def protocol_verdicts(self) -> list[ProtocolStudyVerdictRecord]:
        async with self.sessions() as session:
            store = SqlAlchemyLineageStore(session)
            return await self.verified["2"].read(
                session,
                await self._ids(session, "2"),
                lambda value: self._read_v2(store, value),
            )

    async def v2_verdicts(self) -> list[V2StudyVerdictRecord]:
        """#662: C-109 schema 4 verdicts (V2 studies such as F-XS)."""
        async with self.sessions() as session:
            store = SqlAlchemyLineageStore(session)
            return await self.verified["4"].read(
                session,
                await self._ids(session, "4"),
                lambda value: self._read_v4(store, value),
            )

    async def verdicts(self) -> list[StudyVerdictRecord]:
        async with self.sessions() as session:
            store = SqlAlchemyLineageStore(session)
            return await self.verified["1"].read(
                session,
                await self._ids(session),
                lambda value: self._read(store, value),
            )

    async def latest_verdict(self, strategy_sha256: str) -> StudyVerdictRecord | None:
        async with self.sessions() as session:
            store = SqlAlchemyLineageStore(session)
            stored = [
                await self._read(store, value) for value in await self._ids(session)
            ]
        matching = [item for item in stored if item.strategy_sha256 == strategy_sha256]
        return max(matching, key=lambda item: item.recorded_at, default=None)


def research_candles(served: dict[str, Any]) -> tuple[Candle, ...]:
    return tuple(
        Candle(
            open_time=datetime.fromisoformat(item["open_time"].replace("Z", "+00:00")),
            open=Decimal(item["metrics"]["open"]["value"]),
            high=Decimal(item["metrics"]["high"]["value"]),
            low=Decimal(item["metrics"]["low"]["value"]),
            close=Decimal(item["metrics"]["close"]["value"]),
            volume=Decimal(item["metrics"]["volume"]["value"]),
        )
        for item in served["candles"]
    )


async def _valid_read(
    spot: Any,
    instrument: str,
    timeframe: str,
    as_of: datetime | None,
    correlation_id: str | None,
) -> dict[str, Any]:
    label = f"{instrument} {timeframe}" + ("" if as_of is None else f" at {as_of}")
    try:
        served: dict[str, Any] = await spot.read(
            instrument_id=instrument,
            timeframe=timeframe,
            as_of=as_of,
            limit=MAX_READ_CANDLES,
            correlation_id=correlation_id,
        )
    except SpotResearchError as exc:
        raise error(
            422, "FORWARD_SNAPSHOT_UNAVAILABLE", f"{label}: {exc.code}"
        ) from exc
    status = served["data_quality"]["status"]
    if status != "VALID":
        raise error(
            422, "FORWARD_SNAPSHOT_NOT_VALID", f"{label}: data quality {status}"
        )
    return served


async def stitched_history(
    spot: Any,
    instrument: str,
    timeframe: str,
    *,
    start: datetime,
    step: timedelta,
    correlation_id: str | None,
) -> tuple[str, tuple[Candle, ...]]:
    """Contiguous persisted candles from the fixed warm-up ``start`` onward."""
    latest = await _valid_read(spot, instrument, timeframe, None, correlation_id)
    windows = [research_candles(latest)]
    if not windows[0]:
        raise error(422, "FORWARD_HISTORY_INSUFFICIENT", f"{instrument}: no candles")
    try:
        if windows[0][0].open_time > start:
            if spot.repository is None:
                raise error(503, "FORWARD_SNAPSHOTS_UNAVAILABLE")
            available = await spot.repository.snapshot_windows(
                instrument_id=instrument, timeframe=timeframe, since=start
            )
            for as_of in covering_snapshots(
                available,
                covered_from=windows[0][0].open_time,
                start=start,
                step=step,
            ):
                older = await _valid_read(
                    spot, instrument, timeframe, as_of, correlation_id
                )
                windows.append(research_candles(older))
        candles = merge_windows(windows, start=start, step=step)
    except ValueError as exc:
        raise error(
            422, "FORWARD_HISTORY_INSUFFICIENT", f"{instrument} {timeframe}: {exc}"
        ) from exc
    return str(latest["symbol"]), candles


C2_STRATEGY_ID = "ema-cross-1d"


async def c2_records(
    spot: Any, *, now: datetime, correlation_id: str | None
) -> dict[str, Any]:
    """FW1 (#638): C2 ema-cross-1d v1's forward records, one per instrument.

    PAXGUSDT is the E2v record on the persisted PAXG 1d snapshots; XAUUSDT is
    the R1 perpetual record on the daily check's validated files (#633). Each
    fails closed on its own with a reason; nothing is estimated in its place.
    """
    from trading_platform_api.signal_engine_api import (
        XauForwardUnavailable,
        paxg_record,
        xau_record,
    )

    records: list[dict[str, Any]] = []

    def card(record: dict[str, Any]) -> dict[str, Any]:
        review = record["review_point"]
        curve = record.get("strategy_curve")
        return forward_card(
            prospective_start=record["prospective_start"],
            completed_through=record["completed_through"],
            closed_trades=int(record["closed_trades"]),
            required_trades=int(review["closed_trades"]),
            review_date=review["date"],
            rule="ALL",
            net_return=None if curve is None else curve.total_return,
            max_drawdown=None if curve is None else curve.max_drawdown,
        )

    try:
        if spot is None:
            raise error(503, "FORWARD_SNAPSHOTS_UNAVAILABLE")
        paxg = await paxg_record(spot, now=now, correlation_id=correlation_id)
        records.append(
            {"instrument": "PAXGUSDT", "market": "spot", **paxg, "card": card(paxg)}
        )
    except (StrategySignalApiError, ValueError) as exc:
        code = (
            exc.code
            if isinstance(exc, StrategySignalApiError)
            else "FORWARD_STAGE_UNVERIFIED"
        )
        records.append(
            {
                "instrument": "PAXGUSDT",
                "market": "spot",
                "status": "UNAVAILABLE",
                "reason": code,
            }
        )
    try:
        xau = xau_record(now=now)
        if "strategy_curve" not in xau:  # prospective start not reached yet
            raise XauForwardUnavailable(str(xau["reason"]))
        records.append(
            {"instrument": "XAUUSDT", "market": "usdm", **xau, "card": card(xau)}
        )
    except XauForwardUnavailable as exc:
        records.append(
            {
                "instrument": "XAUUSDT",
                "market": "usdm",
                "status": "UNAVAILABLE",
                "reason": str(exc),
            }
        )
    result: dict[str, Any] = _jsonable(
        {
            "label": "SIMULATED RESEARCH EVIDENCE - NOT AN ORDER",
            "strategy": {"strategy_id": C2_STRATEGY_ID, "version": 1},
            "records": records,
            "authority": {
                "qualification_authorized": False,
                "approval_authorized": False,
                "execution_authorized": False,
            },
        }
    )
    return result


async def verdict_lists(forward: ForwardService) -> dict[str, Any]:
    hurdles = await forward.hurdles()
    return {
        "items": [
            verdict_view(item, hurdles.get(item.verdict_id))
            for item in await forward.verdicts()
        ],
        "protocol_verdicts": [
            verdict_view(item, hurdles.get(item.verdict_id))
            for item in await forward.protocol_verdicts()
        ],
        # #662: V2 studies (C-109 schema 4); old lists are unchanged.
        "v2_verdicts": [
            verdict_view(item, hurdles.get(item.verdict_id))
            for item in await forward.v2_verdicts()
        ],
    }


async def strategy_record(
    strategy: ForwardStrategy,
    spot: Any,
    forward: ForwardService,
    *,
    correlation_id: str | None,
) -> dict[str, Any]:
    """The forward record of one registered candidate, with its card."""
    timeframe = V2_STRATEGIES[strategy.strategy_id][0]
    series: dict[str, tuple[Candle, ...]] = {}
    start = history_start(strategy)
    step = timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
    for instrument in sorted(PERSONAL_SPOT_INSTRUMENTS):
        symbol, candles = await stitched_history(
            spot,
            instrument,
            timeframe,
            start=start,
            step=step,
            correlation_id=correlation_id,
        )
        series[symbol] = candles
    verdict = await forward.latest_verdict(strategy.content_sha256)
    try:
        record = forward_record(
            strategy,
            series,
            historical=None if verdict is None else verdict.historical(),
            as_of=forward.clock(),
        )
    except ValueError as exc:
        raise error(422, "FORWARD_HISTORY_INSUFFICIENT", str(exc)) from exc
    record["historical_verdict"] = None if verdict is None else view(verdict)
    summary = record["forward"]
    review = summary["review_point"]
    last_open = min(candles[-1].open_time for candles in series.values())
    record["card"] = forward_card(
        prospective_start=_day(WalkForwardProtocol().prospective_start),
        completed_through=last_open + step,
        closed_trades=summary["closed_trades"],
        required_trades=review["trades"],
        review_date=datetime.fromisoformat(review["date"].replace("Z", "+00:00")),
        rule="ANY",
        net_return=summary.get("net_return"),
        max_drawdown=summary.get("max_drawdown"),
    )
    result: dict[str, Any] = _jsonable(record)
    return result


def create_forward_router() -> APIRouter:
    router = APIRouter(prefix="/api/research/forward", tags=["forward-research"])

    def service(request: Request) -> ForwardService:
        settings = request.app.state.settings
        if settings.mode.value != "research" or settings.environment.value not in {
            "dev",
            "test",
        }:
            raise error(403, "FORWARD_LOCAL_RESEARCH_REQUIRED")
        result = getattr(request.app.state, "forward_service", None)
        if result is None:
            raise error(503, "FORWARD_STORAGE_UNAVAILABLE")
        return result

    async def respond(operation: Any) -> JSONResponse:
        try:
            content = await operation
            return JSONResponse(content, headers={"Cache-Control": "no-store"})
        except StrategySignalApiError:
            raise
        except (LineageError, ValueError, TypeError, ArithmeticError) as exc:
            raise error(422, "FORWARD_EVIDENCE_INVALID") from exc
        except Exception as exc:
            raise error(503, "FORWARD_STORAGE_UNCONFIRMED") from exc

    @router.post("/verdicts")
    async def import_verdict(request: Request) -> JSONResponse:
        allowed = request.app.state.allowed_origin
        if allowed is None or request.headers.get("origin") != allowed:
            raise error(403, "FORWARD_ORIGIN_REQUIRED")
        if (
            request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "application/json"
        ):
            raise error(415, "FORWARD_JSON_REQUIRED")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_REPORT_BYTES:
                raise error(413, "FORWARD_REPORT_TOO_LARGE")
            body.extend(chunk)
        forward = service(request)

        async def run() -> dict[str, Any]:
            return verdict_view(*await forward.import_report(bytes(body)))

        return await respond(run())

    @router.get("/verdicts")
    async def list_verdicts(request: Request) -> JSONResponse:
        forward = service(request)

        return await respond(verdict_lists(forward))

    @router.get("/{strategy_id}")
    async def read_forward(
        strategy_id: str,
        request: Request,
        version: int = Query(default=1, ge=1),
    ) -> JSONResponse:
        if strategy_id == C2_STRATEGY_ID and version == 1:
            service(request)  # same local-research gate as the other records
            return await respond(
                c2_records(
                    cached_spot(request.app.state),
                    now=datetime.now(UTC),
                    correlation_id=request.state.correlation_id,
                )
            )
        strategy = FORWARD_STRATEGIES.get(strategy_id)
        if strategy is None or strategy.version != version:
            raise error(404, "FORWARD_STRATEGY_NOT_REGISTERED")
        forward = service(request)
        spot = cached_spot(request.app.state)
        if spot is None:
            raise error(503, "FORWARD_SNAPSHOTS_UNAVAILABLE")
        return await respond(
            strategy_record(
                strategy, spot, forward, correlation_id=request.state.correlation_id
            )
        )

    return router
