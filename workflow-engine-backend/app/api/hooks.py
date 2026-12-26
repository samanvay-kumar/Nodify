"""External trigger routes. Not under /api: callers are other systems, not the frontend."""

import logging
import threading
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Header, Request
from fastapi.responses import JSONResponse

from app.api.deps import DatabaseDep, SettingsDep
from app.core.errors import AppError
from app.core.logging import log_event
from app.schemas.common import ErrorResponse
from app.schemas.hooks import ExternalRunStatus, TriggerAccepted, TriggerFinished
from app.services import trigger_service
from app.services.trigger_service import TERMINAL_STATUSES

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/hooks",
    tags=["hooks"],
    responses={"default": {"model": ErrorResponse, "description": "Error"}},
)


def _tenant_uuid(tenant_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(tenant_id)
    except ValueError:
        raise trigger_service.unknown_hook() from None


def _status_url(tenant_id: uuid.UUID, hook_token: str, run_id: uuid.UUID) -> str:
    return f"/hooks/{tenant_id}/{hook_token}/runs/{run_id}"


@router.post(
    "/{tenant_id}/{hook_token}",
    operation_id="triggerWorkflow",
    status_code=202,
    response_model=TriggerAccepted,
    responses={200: {"model": TriggerFinished, "description": "Sync run finished"}},
)
def trigger_workflow(
    tenant_id: str,
    hook_token: str,
    payload: Annotated[dict[str, Any], Body(description="Any JSON object")],
    request: Request,
    db: DatabaseDep,
    settings: SettingsDep,
    mode: Literal["async", "sync"] = "async",
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=255)
    ] = None,
) -> JSONResponse:
    tid = _tenant_uuid(tenant_id)
    accepted = trigger_service.accept_trigger(
        db, settings.poll_token_secret, tid, hook_token, payload, idempotency_key, mode
    )
    status = accepted.status

    if mode == "sync":
        waits: threading.BoundedSemaphore = request.app.state.sync_waits
        # Each wait holds a threadpool thread; when the cap is reached, answer 202 at once.
        if waits.acquire(blocking=False):
            try:
                state = trigger_service.wait_for_run(
                    db, tid, accepted.run_id, settings.sync_wait_seconds
                )
            finally:
                waits.release()
            if state.status in TERMINAL_STATUSES:
                finished = TriggerFinished(
                    run_id=state.run_id,
                    status=state.status,  # type: ignore[arg-type]  # checked just above
                    output=state.output,
                    error=state.error,
                )
                return JSONResponse(finished.model_dump(mode="json"), status_code=200)
            status = state.status
        else:
            log_event(
                logger,
                logging.WARNING,
                "trigger.sync_wait_skipped",
                tenant_id=tid,
                run_id=accepted.run_id,
                limit=settings.sync_max_concurrent,
                action="returned 202; caller polls status_url",
            )

    body = TriggerAccepted(
        run_id=accepted.run_id,
        status=status,  # type: ignore[arg-type]  # a RunStatus read from the database
        status_url=_status_url(tid, hook_token, accepted.run_id),
        poll_token=accepted.poll_token,
    )
    return JSONResponse(body.model_dump(mode="json"), status_code=202)


@router.get(
    "/{tenant_id}/{hook_token}/runs/{run_id}",
    operation_id="getTriggeredRunStatus",
    response_model=ExternalRunStatus,
)
def get_run_status(
    tenant_id: str,
    hook_token: str,
    run_id: str,
    db: DatabaseDep,
    settings: SettingsDep,
    poll_token: Annotated[str | None, Header(alias="X-Poll-Token", max_length=128)] = None,
) -> ExternalRunStatus:
    try:
        run_uuid = uuid.UUID(run_id)
    except ValueError:
        raise AppError(404, "not_found", "Run not found") from None
    state = trigger_service.external_run_status(
        db, settings.poll_token_secret, _tenant_uuid(tenant_id), hook_token, run_uuid, poll_token
    )
    return ExternalRunStatus(
        run_id=state.run_id,
        status=state.status,  # type: ignore[arg-type]
        output=state.output,
        error=state.error,
        created_at=state.created_at,
        finished_at=state.finished_at,
    )
