"""FastAPI application factory. Run with: uvicorn app.main:create_app --factory

There is no module-level ``app``: importing this module reads no settings and no .env file.
"""

import asyncio
import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ai.providers import build_provider
from app.api import hooks, mock
from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.db import Database, WorkerDatabase
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging, log_event
from app.schemas.common import ErrorResponse, HealthResponse
from app.worker.loop import EmbeddedWorker

logger = logging.getLogger(__name__)


def get_health() -> HealthResponse:
    """Static application check: the API process is up. It does not touch the database."""
    return HealthResponse(status="ok")


def create_app(settings: Settings | None = None, database: Database | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, component="api")
    if settings.pooler_host_replaced:
        log_event(
            logger,
            logging.WARNING,
            "config.pooler_host_replaced",
            action="connecting to the direct host instead",
        )

    database = database or Database(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        worker = EmbeddedWorker(WorkerDatabase(settings)) if settings.run_worker_in_api else None
        app.state.worker = worker
        if worker is not None:
            worker.start()
        try:
            yield
        finally:
            if worker is not None:
                # Off the event loop: the current step may need a while to commit.
                await asyncio.to_thread(worker.stop)
            database.dispose()

    app = FastAPI(title="Nodify API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.database = database
    app.state.ai_provider = build_provider(settings)
    app.state.sync_waits = threading.BoundedSemaphore(settings.sync_max_concurrent)
    register_error_handlers(app)
    # Added last so it is the outermost middleware: error responses also get CORS headers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        # Idempotency-Key: the app sends one with each manual run (POST /api/workflows/{id}/runs).
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        # Lets the browser read the original filename of a download.
        expose_headers=["Content-Disposition"],
        allow_credentials=False,
    )
    app.add_api_route(
        "/api/health",
        get_health,
        methods=["GET"],
        response_model=HealthResponse,
        operation_id="getHealth",
        tags=["health"],
        responses={"default": {"model": ErrorResponse, "description": "Error"}},
    )
    app.include_router(api_router)
    app.include_router(hooks.router)
    app.include_router(mock.router)
    return app
