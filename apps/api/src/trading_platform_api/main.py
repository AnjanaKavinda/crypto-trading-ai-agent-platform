from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import os
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response
from starlette.types import ASGIApp

from trading_platform_api.all_hours_desk_api import (
    attach_all_hours,
    create_all_hours_record_router,
)
from trading_platform_api.config import AppSettings, load_app_settings
from trading_platform_api.desk_cache import attach_desk_warmer
from trading_platform_api.docker_local import (
    DockerLocalSettings,
    load_docker_local_settings,
)
from trading_platform_api.events_api import create_events_router
from trading_platform_api.fear_greed_record import attach_fear_greed_record
from trading_platform_api.forward_api import ForwardService, create_forward_router
from trading_platform_api.futures_api import create_futures_router
from trading_platform_api.futures_refresh import attach_futures_refresh
from trading_platform_api.gold_api import create_gold_router
from trading_platform_api.gold_freshness import gold_freshness
from trading_platform_api.hand_paper_record_api import create_hand_paper_record_router
from trading_platform_api.hand_paper_record_desk_api import (
    create_hand_paper_record_desk_router,
)
from trading_platform_api.hand_signal_check import attach_hand_signal_check
from trading_platform_api.health import create_router as create_health_router
from trading_platform_api.journal_api import JournalService, create_journal_router
from trading_platform_api.lineage.archive_storage import LocalFilesystemObjectStore
from trading_platform_api.notifications import (
    DispatchStore,
    Notifier,
    TelegramTransport,
    telegram_config,
)
from trading_platform_api.order_flow_paper_api import create_order_flow_paper_router
from trading_platform_api.paper_messages import attach_paper_messages, choices
from trading_platform_api.persistence import (
    create_async_engine_instance,
    create_async_session_factory,
    load_database_settings,
)
from trading_platform_api.practice_alerts import PracticeAlerts, min_stars
from trading_platform_api.practice_signals_api import (
    attach_practice_signals,
    create_practice_signals_router,
    s4_items,
)
from trading_platform_api.problems import (
    ProblemDetail,
    internal_server_problem,
    problem_response,
    request_validation_problem,
)
from trading_platform_api.readiness_api import create_readiness_router
from trading_platform_api.recorder_api import create_recorder_router
from trading_platform_api.results_so_far import (
    attach_results_so_far,
    create_results_so_far_router,
)
from trading_platform_api.signal_engine_api import create_signal_engine_router
from trading_platform_api.signal_link_api import (
    SignalLinkStore,
    create_signal_link_router,
)
from trading_platform_api.signal_outcome_api import (
    SignalOutcomeStore,
    create_signal_outcome_router,
)
from trading_platform_api.signal_scheduler import ENABLE_ENV, CandleCloseScheduler
from trading_platform_api.signal_store import SignalStore
from trading_platform_api.signals_api import create_signals_router
from trading_platform_api.spot_data_refresh import (
    ENABLE_ENV as SPOT_DATA_REFRESH_ENV,
)
from trading_platform_api.spot_data_refresh import SpotDataRefresher
from trading_platform_api.spot_research import (
    SpotResearchError,
    SpotResearchService,
    approved_quality_policy_template,
    create_research_router,
    load_binance_spot_settings,
    validate_local_origin,
)
from trading_platform_api.spot_research_store import SqlAlchemySpotResearchStore
from trading_platform_api.strategy_api import (
    SqlAlchemyStrategySignalApiService,
    StrategySignalApiError,
    StrategySignalApiService,
    UnavailableStrategySignalApiService,
    create_strategy_signal_router,
)
from trading_platform_api.trade_outcome_api import (
    TradeOutcomeService,
    create_trade_outcome_router,
)
from trading_platform_api.vt_paper_record_api import create_vt_paper_record_router

APP_TITLE = "Trading Platform API"
APP_VERSION = "0.1.0"
_CORRELATION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")


def _problem(
    request: Request,
    *,
    status: int,
    code: str,
    title: str,
    detail: str,
) -> JSONResponse:
    correlation_id = getattr(request.state, "correlation_id", str(uuid4()))
    safe_code = re.sub(r"[^A-Z0-9_]", "_", code.upper())[:64]
    problem = ProblemDetail(
        type=f"urn:trading-platform:problem:{safe_code.lower().replace('_', '-')}",
        title=title,
        status=status,
        detail=detail,
        instance=f"urn:trading-platform:problem-instance:{correlation_id}",
        code=safe_code,
        correlation_id=correlation_id,
        timestamp=datetime.now(UTC),
    )
    return problem_response(problem)


class LocalRequestGuard(BaseHTTPMiddleware):
    def __init__(
        self,
        app: ASGIApp,
        *,
        allowed_origin: str | None,
        allow_test_host: bool,
        docker_local: DockerLocalSettings | None = None,
    ) -> None:
        super().__init__(app)
        self.allowed_origin = allowed_origin
        self.allow_test_host = allow_test_host
        self.docker_local = docker_local

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        host_header = request.headers.get("host", "")
        try:
            hostname = urlsplit(f"//{host_header}").hostname
        except ValueError:
            hostname = None
        peer_host = request.client.host if request.client is not None else None
        loopback_peer = peer_host is not None and (
            _is_loopback_host(peer_host)
            or (self.allow_test_host and peer_host == "testclient")
        )
        local_request = (
            loopback_peer
            and hostname is not None
            and (
                hostname.lower() == "localhost"
                or _is_loopback_host(hostname)
                or (self.allow_test_host and hostname == "testserver")
            )
        )
        accepted = (
            self.docker_local.accepts(request)
            if self.docker_local is not None
            else local_request
        )
        if not accepted:
            response: Response = _problem(
                request,
                status=421,
                code="LOCAL_HOST_REQUIRED",
                title="Local access required",
                detail="The research API accepts requests addressed to a loopback host only.",
            )
            response.headers["Cache-Control"] = "no-store"
            return response
        origin = request.headers.get("origin")
        if origin is not None and origin != self.allowed_origin:
            response = _problem(
                request,
                status=403,
                code="ORIGIN_NOT_ALLOWED",
                title="Origin not allowed",
                detail="The request origin does not match the configured local frontend.",
            )
            response.headers["Cache-Control"] = "no-store"
            return response
        supplied = request.headers.get("x-correlation-id", "")
        request.state.correlation_id = (
            supplied if _CORRELATION_ID.fullmatch(supplied) else str(uuid4())
        )
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = request.state.correlation_id
        response.headers["Cache-Control"] = "no-store"
        return response


def _is_loopback_host(hostname: str) -> bool:
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _make_default_research_service(
    *,
    engine_holder: dict[str, AsyncEngine | None],
    session_factory_holder: dict[str, async_sessionmaker[AsyncSession] | None],
) -> SpotResearchService:
    provider_settings = load_binance_spot_settings()
    raw_database_url = os.environ.get("DATABASE_URL")
    repository = None
    if raw_database_url is not None:
        database_settings = load_database_settings()
        engine = create_async_engine_instance(database_settings)
        engine_holder["engine"] = engine
        session_factory = create_async_session_factory(engine)
        session_factory_holder["factory"] = session_factory
        archive_root = os.environ.get("TRADING_PLATFORM_LOCAL_MARKET_ARCHIVE_ROOT")
        archive_store = (
            LocalFilesystemObjectStore(Path(archive_root)) if archive_root else None
        )
        repository = SqlAlchemySpotResearchStore(
            session_factory, archive_store=archive_store
        )
    return SpotResearchService(
        provider_settings=provider_settings,
        quality_policy=approved_quality_policy_template(),
        repository=repository,
    )


def create_app(
    settings: AppSettings | None = None,
    *,
    research_service: SpotResearchService | None = None,
    strategy_signal_service: StrategySignalApiService | None = None,
    allowed_origin: str | None = None,
    _docker_local: bool = False,
) -> FastAPI:
    app_settings = settings if settings is not None else load_app_settings()
    docker_settings = (
        load_docker_local_settings(app_settings) if _docker_local else None
    )
    engine_holder: dict[str, AsyncEngine | None] = {"engine": None}
    session_factory_holder: dict[str, async_sessionmaker[AsyncSession] | None] = {
        "factory": None
    }

    @asynccontextmanager
    async def lifespan(started: FastAPI):
        scheduler = getattr(started.state, "signal_scheduler", None)
        notifier = getattr(started.state, "notifier", None)
        results = getattr(started.state, "results_so_far", None)
        tasks = [
            asyncio.create_task(service.run_forever())
            for service in (
                notifier,
                scheduler,
                getattr(started.state, "practice_loop", None),
                getattr(started.state, "futures_refresher", None),
                getattr(started.state, "desk_warmer", None),
                getattr(started.state, "fear_greed_recorder", None),
                getattr(started.state, "hand_signal_checker", None),
                getattr(started.state, "night_watch", None),
                results if results is not None and results.source else None,
                getattr(started.state, "list_marks", None),
                getattr(started.state, "paper_messages", None),
            )
            if service is not None
        ]
        yield
        for task in tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        engine = engine_holder["engine"]
        if engine is not None:
            await engine.dispose()

    app = FastAPI(
        title=APP_TITLE,
        version=APP_VERSION,
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.state.spot_research_service = (
        research_service
        if research_service is not None
        else _make_default_research_service(
            engine_holder=engine_holder,
            session_factory_holder=session_factory_holder,
        )
    )
    default_strategy_service: StrategySignalApiService = (
        UnavailableStrategySignalApiService()
    )
    session_factory = session_factory_holder["factory"]
    if session_factory is not None:
        default_strategy_service = SqlAlchemyStrategySignalApiService(
            session_factory,
            environment=app_settings.environment,
            mode=app_settings.mode,
        )
    app.state.strategy_signal_service = (
        strategy_signal_service
        if strategy_signal_service is not None
        else default_strategy_service
    )
    app.state.journal_service = (
        JournalService(session_factory, research=app.state.spot_research_service)
        if session_factory is not None
        else None
    )
    app.state.trade_outcome_service = (
        TradeOutcomeService(session_factory) if session_factory is not None else None
    )
    app.state.forward_service = (
        ForwardService(session_factory) if session_factory is not None else None
    )
    app.state.signal_outcome_store = (
        SignalOutcomeStore(session_factory) if session_factory is not None else None
    )
    app.state.signal_link_store = (
        SignalLinkStore(session_factory) if session_factory is not None else None
    )
    app.state.signal_store = (
        SignalStore(session_factory) if session_factory is not None else None
    )
    attach_practice_signals(app, session_factory)
    attach_futures_refresh(app)
    attach_desk_warmer(app)
    attach_fear_greed_record(app)
    attach_hand_signal_check(app)
    app.state.signal_scheduler = None
    if os.environ.get(ENABLE_ENV) != "enabled":
        app.state.signal_scheduler_disabled_reason = "SCHEDULER_NOT_ENABLED"
    elif (
        app_settings.mode.value != "research" or app_settings.environment.value != "dev"
    ):
        app.state.signal_scheduler_disabled_reason = "LOCAL_RESEARCH_REQUIRED"
    elif app.state.forward_service is None or app.state.signal_store is None:
        app.state.signal_scheduler_disabled_reason = "STORAGE_UNAVAILABLE"
    else:
        app.state.signal_scheduler = CandleCloseScheduler(
            app.state.spot_research_service,
            app.state.forward_service,
            app.state.signal_store,
        )
        if os.environ.get(SPOT_DATA_REFRESH_ENV, "enabled") == "enabled":
            app.state.signal_scheduler.data_refresh = SpotDataRefresher(
                app.state.spot_research_service
            )
    if docker_settings is not None:
        allowed_origin = docker_settings.origin
    elif allowed_origin is None:
        allowed_origin = os.environ.get("TRADING_PLATFORM_FRONTEND_ORIGIN")
    allowed_origin = validate_local_origin(allowed_origin)
    app.state.allowed_origin = allowed_origin
    # #690: one-way Telegram notifications, off by default; they ride on the
    # candle-close scheduler and never change what the API does without them.
    app.state.notifier = None
    app.state.dispatch_store = (
        DispatchStore(session_factory) if session_factory is not None else None
    )
    chosen = choices(os.environ)
    telegram, app.state.notifications_disabled_reason = telegram_config(os.environ)
    if telegram is not None:
        if app.state.signal_scheduler is None or session_factory is None:
            app.state.notifications_disabled_reason = "SCHEDULER_NOT_RUNNING"
        else:
            stars, practice_off = min_stars(os.environ)
            loop = app.state.practice_loop
            if loop is None and stars is not None:
                practice_off = app.state.practice_disabled_reason
            app.state.notifier = Notifier(
                telegram,
                TelegramTransport(telegram),
                app.state.dispatch_store,
                app.state.signal_store,
                origin=allowed_origin,
                scheduler=app.state.signal_scheduler,
                practice=None
                if loop is None or stars is None
                else PracticeAlerts(loop.store, stars, lambda: s4_items(app.state)),
                practice_off=practice_off,
                gold=lambda now: gold_freshness(app.state.signal_store, now),
                quiet=None if chosen.quiet is None else chosen.is_quiet,
            )
            app.state.signal_scheduler.notifier = app.state.notifier
            if loop is not None:
                loop.notifier = app.state.notifier
    attach_all_hours(app)
    attach_results_so_far(app)
    attach_paper_messages(app, chosen)
    if allowed_origin is not None:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[allowed_origin],
            allow_methods=["GET", "POST"],
            allow_headers=["content-type", "x-correlation-id"],
            allow_credentials=False,
            max_age=300,
        )
    app.add_middleware(
        LocalRequestGuard,
        allowed_origin=allowed_origin,
        allow_test_host=app_settings.environment.value == "test",
        docker_local=docker_settings,
    )
    app.include_router(create_health_router())
    app.include_router(create_research_router())
    app.include_router(create_strategy_signal_router())
    app.include_router(create_journal_router())
    app.include_router(create_trade_outcome_router())
    app.include_router(create_forward_router())
    app.include_router(create_signal_engine_router())
    app.include_router(create_signals_router())
    app.include_router(create_signal_outcome_router())
    app.include_router(create_signal_link_router())
    app.include_router(create_readiness_router())
    app.include_router(create_futures_router())
    app.include_router(create_gold_router())
    app.include_router(create_recorder_router())
    app.include_router(create_events_router())
    app.include_router(create_practice_signals_router())
    app.include_router(create_vt_paper_record_router())
    app.include_router(create_hand_paper_record_router())
    app.include_router(create_hand_paper_record_desk_router())
    app.include_router(create_order_flow_paper_router())
    app.include_router(create_all_hours_record_router())
    app.include_router(create_results_so_far_router())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exception: RequestValidationError
    ) -> JSONResponse:
        return problem_response(
            request_validation_problem(
                exception.errors(),
                correlation_id=request.state.correlation_id,
                occurred_at=datetime.now(UTC),
            )
        )

    @app.exception_handler(StrategySignalApiError)
    async def handle_strategy_signal_error(
        request: Request, exception: StrategySignalApiError
    ) -> JSONResponse:
        return _problem(
            request,
            status=exception.status,
            code=exception.code,
            title=exception.title,
            detail=exception.detail,
        )

    @app.exception_handler(SpotResearchError)
    async def handle_research_error(
        request: Request, exception: SpotResearchError
    ) -> JSONResponse:
        return _problem(
            request,
            status=exception.status,
            code=exception.code,
            title=exception.title,
            detail=exception.detail,
        )

    @app.exception_handler(HTTPException)
    async def handle_http_error(
        request: Request, exception: HTTPException
    ) -> JSONResponse:
        status = exception.status_code
        return _problem(
            request,
            status=status if 400 <= status <= 599 else 500,
            code="HTTP_ERROR",
            title="Request could not be completed",
            detail="The requested resource or operation is unavailable.",
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, _: Exception) -> JSONResponse:
        return problem_response(
            internal_server_problem(
                correlation_id=request.state.correlation_id,
                occurred_at=datetime.now(UTC),
            )
        )

    return app


app = create_app()
