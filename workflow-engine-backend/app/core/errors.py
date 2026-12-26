"""Turns every failure into the shared error shape (ARCHITECTURE §9.2).

Services raise ``AppError`` for expected failures. Framework errors (unknown route,
wrong method, request validation) and unexpected exceptions are mapped here, so no
response ever uses FastAPI's default ``{"detail": ...}`` body.
"""

import logging
import traceback
from collections.abc import Awaitable, Callable, Sequence
from http import HTTPStatus
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import log_event
from app.core.redaction import mask_hook_token
from app.schemas.common import ErrorBody, ErrorDetail, ErrorResponse

logger = logging.getLogger(__name__)

_HTTP_ERROR_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    423: "locked",
    429: "rate_limited",
}
# FastAPI prefixes validation locations with where the value came from; clients only need the field.
_LOCATION_PREFIXES = {"body", "query", "path", "header", "cookie"}


class AppError(Exception):
    """An expected failure with an HTTP status, a stable code and a user-facing message."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Sequence[ErrorDetail] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = list(details or [])
        self.headers = headers


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: Sequence[ErrorDetail] = (),
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, details=list(details)))
    return JSONResponse(status_code=status_code, content=body.model_dump(), headers=headers)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    # Exception handlers registered for ``Exception`` run in Starlette's ServerErrorMiddleware,
    # which re-raises and lets uvicorn log the full exception text. A middleware that returns
    # the response itself keeps the cause out of the logs and the response.
    app.middleware("http")(_catch_unhandled_errors)


def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    return error_response(exc.status_code, exc.code, exc.message, exc.details, exc.headers)


def _handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = _HTTP_ERROR_CODES.get(exc.status_code, "http_error")
    message = exc.detail if isinstance(exc.detail, str) else HTTPStatus(exc.status_code).phrase
    return error_response(exc.status_code, code, message, headers=exc.headers)


def _handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    details = [
        ErrorDetail(field=_field_path(error.get("loc", ())), message=error.get("msg", "Invalid"))
        for error in exc.errors()
    ]
    return error_response(422, "validation_error", "Request validation failed", details)


def _field_path(location: Sequence[object]) -> str:
    # A malformed JSON body is reported at a character offset, not a field.
    if len(location) == 2 and location[0] == "body" and isinstance(location[1], int):
        return "body"
    parts = [str(part) for part in location]
    if len(parts) > 1 and parts[0] in _LOCATION_PREFIXES:
        parts = parts[1:]
    return ".".join(parts)


async def _catch_unhandled_errors(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    try:
        return await call_next(request)
    except Exception as exc:
        # The exception message may contain request data, so only its type and location are
        # logged. The full traceback is added when LOG_LEVEL=DEBUG.
        log_event(
            logger,
            logging.ERROR,
            "request.unhandled_error",
            method=request.method,
            path=mask_hook_token(request.url.path),
            error_type=type(exc).__name__,
            where=_raise_location(exc),
            outcome="responded_500",
        )
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug("request.unhandled_error.traceback", exc_info=exc)
        return error_response(500, "internal_error", "Internal server error")


def _raise_location(exc: BaseException) -> str:
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return "unknown"
    frame = frames[-1]
    path = Path(frame.filename)
    try:
        path = path.relative_to(Path.cwd())
    except ValueError:
        pass
    return f"{path}:{frame.lineno}:{frame.name}"
