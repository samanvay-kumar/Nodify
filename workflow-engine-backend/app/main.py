"""FastAPI application factory. Run with: uvicorn app.main:create_app --factory

There is no module-level ``app``: importing this module reads no settings and no .env file.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, component="api")

    app = FastAPI(title="Workflow Engine API", version="0.1.0")
    register_error_handlers(app)
    # Added last so it is the outermost middleware: error responses also get CORS headers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        allow_credentials=False,
    )
    app.include_router(api_router)
    return app
