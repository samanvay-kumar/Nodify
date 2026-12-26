"""External triggers: accept a run, wait for a sync result, report status (ARCHITECTURE §8).

Scope comes from the tenant in the URL; the hook token is then looked up inside that scope, so
another tenant's token finds nothing. The run is committed before any response or wait.
"""

import hashlib
import json
import logging
import math
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Literal

from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.audit import Actor, ActorType, audit, set_actor
from app.core.db import Database
from app.core.errors import AppError
from app.core.logging import log_event
from app.core.security import poll_token, verify_poll_token
from app.engine.graph import parse_graph
from app.engine.templates import initial_context
from app.models import RateCounter, Tenant, Workflow, WorkflowRun, WorkflowVersion

logger = logging.getLogger(__name__)

RunMode = Literal["async", "sync"]
TERMINAL_STATUSES = frozenset({"success", "failed"})
SYNC_POLL_SECONDS = 0.2


class IdempotencyDecision(StrEnum):
    CREATE = "create"
    RETURN_EXISTING = "return_existing"
    CONFLICT = "conflict"


@dataclass(frozen=True)
class ExistingRun:
    tenant_id: uuid.UUID
    workflow_id: uuid.UUID
    payload_hash: str


@dataclass(frozen=True)
class AcceptedTrigger:
    run_id: uuid.UUID
    status: str
    poll_token: str
    created: bool


@dataclass(frozen=True)
class RunState:
    run_id: uuid.UUID
    status: str
    output: Any
    error: dict[str, Any] | None
    created_at: datetime
    finished_at: datetime | None


def payload_hash(payload: dict[str, Any]) -> str:
    """SHA-256 of canonical JSON, so key order and whitespace never cause a false 409."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def decide_idempotency(
    existing: ExistingRun | None,
    tenant_id: uuid.UUID,
    workflow_id: uuid.UUID,
    request_hash: str,
) -> IdempotencyDecision:
    """Keys are scoped by tenant and workflow: a run of another workflow never matches."""
    if existing is None or (existing.tenant_id, existing.workflow_id) != (tenant_id, workflow_id):
        return IdempotencyDecision.CREATE
    if existing.payload_hash == request_hash:
        return IdempotencyDecision.RETURN_EXISTING
    return IdempotencyDecision.CONFLICT


def unknown_hook() -> AppError:
    return AppError(404, "not_found", "Unknown hook")


def accept_trigger(
    db: Database,
    poll_secret: SecretStr,
    tenant_id: uuid.UUID,
    hook_token: str,
    payload: dict[str, Any],
    idempotency_key: str | None,
    mode: RunMode,
) -> AcceptedTrigger:
    try:
        with db.tenant_session(tenant_id) as session, session.begin():
            accepted, workflow, version_id = _store_run(
                session, poll_secret, tenant_id, hook_token, payload, idempotency_key, mode
            )
    except AppError as exc:
        log_event(
            logger,
            logging.INFO,
            "trigger.rejected",
            tenant_id=tenant_id,
            reason=exc.code,
            http_status=exc.status_code,
        )
        raise
    log_event(
        logger,
        logging.INFO,
        "trigger.accepted" if accepted.created else "trigger.deduplicated",
        tenant_id=tenant_id,
        run_id=accepted.run_id,
        workflow_id=workflow.id,
        version_id=version_id,
        mode=mode,
        status=None if accepted.created else accepted.status,
    )
    return accepted


def _store_run(
    session: Session,
    poll_secret: SecretStr,
    tenant_id: uuid.UUID,
    hook_token: str,
    payload: dict[str, Any],
    idempotency_key: str | None,
    mode: RunMode,
) -> tuple[AcceptedTrigger, Workflow, uuid.UUID]:
    tenant = session.get(Tenant, tenant_id)
    workflow = _hook_workflow(session, hook_token)
    if tenant is None or workflow is None:
        raise unknown_hook()
    set_actor(session, Actor(ActorType.TRIGGER, workflow.id))
    accepted, version_id = _enqueue_run(
        session, poll_secret, tenant, workflow, payload, idempotency_key, mode
    )
    return accepted, workflow, version_id


def _enqueue_run(
    session: Session,
    poll_secret: SecretStr,
    tenant: Tenant,
    workflow: Workflow,
    payload: dict[str, Any],
    idempotency_key: str | None,
    mode: RunMode,
) -> tuple[AcceptedTrigger, uuid.UUID]:
    """Eligibility, rate limit, idempotency and the queued run: shared by hooks and manual runs.

    The caller has set the audit actor and commits the session.
    """
    tenant_id = tenant.id
    if tenant.status != "active":
        raise AppError(423, "tenant_suspended", "This organisation is suspended")
    if workflow.status != "active":
        raise AppError(423, "workflow_archived", "This workflow is archived")
    if workflow.live_version_id is None:
        raise AppError(423, "workflow_unpublished", "This workflow has no published version")

    consume_trigger_slot(session, tenant)

    version = session.get(WorkflowVersion, workflow.live_version_id)
    trigger = parse_graph(version.graph).trigger() if version else None
    if version is None or trigger is None:
        raise RuntimeError("live version has no trigger; publishing should have prevented this")

    request_hash = payload_hash(payload)
    values = {
        "id": uuid.uuid4(),
        "tenant_id": tenant_id,
        "workflow_id": workflow.id,
        "version_id": version.id,
        "status": "queued",
        "mode": mode,
        "idempotency_key": idempotency_key,
        "payload_hash": request_hash,
        "input_payload": payload,
        "context": initial_context(payload),
        "current_node_id": trigger.id,
    }
    inserted = session.execute(
        insert(WorkflowRun)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[
                WorkflowRun.tenant_id,
                WorkflowRun.workflow_id,
                WorkflowRun.idempotency_key,
            ],
            index_where=WorkflowRun.idempotency_key.is_not(None),
        )
        .returning(WorkflowRun.id)
    ).scalar_one_or_none()

    if inserted is not None:
        audit(
            session,
            tenant_id=tenant_id,
            action="create",
            entity="workflow_run",
            entity_id=inserted,
            changes=values,
        )
        token = poll_token(poll_secret, inserted)
        return AcceptedTrigger(inserted, "queued", token, created=True), version.id

    # The key was taken; the unique index made the insert a no-op even under concurrency.
    existing = session.execute(
        select(WorkflowRun).where(
            WorkflowRun.workflow_id == workflow.id,
            WorkflowRun.idempotency_key == idempotency_key,
        )
    ).scalar_one()
    decision = decide_idempotency(
        ExistingRun(existing.tenant_id, existing.workflow_id, existing.payload_hash),
        tenant_id,
        workflow.id,
        request_hash,
    )
    if decision is IdempotencyDecision.CONFLICT:
        raise AppError(
            409,
            "idempotency_conflict",
            "This Idempotency-Key was already used with a different payload",
        )
    token = poll_token(poll_secret, existing.id)
    accepted = AcceptedTrigger(existing.id, existing.status, token, created=False)
    return accepted, existing.version_id


@dataclass(frozen=True)
class ManualRun:
    run_id: uuid.UUID
    status: str
    version_no: int
    created: bool


def start_manual_run(
    session: Session,
    poll_secret: SecretStr,
    tenant: Tenant,
    user_id: uuid.UUID,
    workflow_id: uuid.UUID,
    payload: dict[str, Any],
    idempotency_key: str | None,
) -> ManualRun:
    """An admin starts the live version from the app: the same path as an external trigger.

    ``session`` is the caller's tenant-scoped session, whose audit actor is that user. It is
    committed here, before the run id is returned, so a worker can already claim the run.
    """
    workflow = session.scalar(select(Workflow).where(Workflow.id == workflow_id))
    if workflow is None:
        raise AppError(404, "not_found", "Workflow not found")
    try:
        accepted, version_id = _enqueue_run(
            session, poll_secret, tenant, workflow, payload, idempotency_key, "async"
        )
        version_no = session.execute(
            select(WorkflowVersion.version_no).where(WorkflowVersion.id == version_id)
        ).scalar_one()
        session.commit()
    except AppError as exc:
        session.rollback()
        log_event(
            logger,
            logging.INFO,
            "trigger.rejected",
            tenant_id=tenant.id,
            workflow_id=workflow_id,
            source="manual",
            reason=exc.code,
            http_status=exc.status_code,
        )
        raise
    log_event(
        logger,
        logging.INFO,
        "trigger.accepted" if accepted.created else "trigger.deduplicated",
        tenant_id=tenant.id,
        run_id=accepted.run_id,
        workflow_id=workflow.id,
        version_id=version_id,
        mode="async",
        source="manual",
        user_id=user_id,
        status=None if accepted.created else accepted.status,
    )
    return ManualRun(accepted.run_id, accepted.status, version_no, accepted.created)


def _hook_workflow(session: Session, hook_token: str) -> Workflow | None:
    # RLS limits this to the URL's tenant, so another tenant's token matches nothing.
    return session.scalar(select(Workflow).where(Workflow.hook_token == hook_token))


def wait_for_run(
    db: Database, tenant_id: uuid.UUID, run_id: uuid.UUID, timeout_seconds: float
) -> RunState:
    """Poll in fresh short transactions until the run ends, pauses or the time is up."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        state = _read_state(db, tenant_id, run_id)
        if state.status in TERMINAL_STATUSES or state.status == "paused":
            return state
        if time.monotonic() >= deadline:
            return state
        time.sleep(SYNC_POLL_SECONDS)


def _read_state(db: Database, tenant_id: uuid.UUID, run_id: uuid.UUID) -> RunState:
    with db.tenant_session(tenant_id) as session:
        run = session.get(WorkflowRun, run_id)
        if run is None:
            raise unknown_hook()
        return _state(run)


def external_run_status(
    db: Database,
    poll_secret: SecretStr,
    tenant_id: uuid.UUID,
    hook_token: str,
    run_id: uuid.UUID,
    token: str | None,
) -> RunState:
    """404 for a missing, other-tenant, other-workflow or wrong-token run: never reveal which."""
    not_found = AppError(404, "not_found", "Run not found")
    if not token or not verify_poll_token(poll_secret, run_id, token):
        raise not_found
    with db.tenant_session(tenant_id) as session:
        workflow = _hook_workflow(session, hook_token)
        if workflow is None:
            raise not_found
        run = session.scalar(
            select(WorkflowRun).where(
                WorkflowRun.id == run_id, WorkflowRun.workflow_id == workflow.id
            )
        )
        if run is None:
            raise not_found
        return _state(run)


def _state(run: WorkflowRun) -> RunState:
    return RunState(run.id, run.status, run.output, run.error, run.created_at, run.finished_at)


# --- Rate limit (one counter row per tenant per minute) ----------------------------------


_RATE_WINDOW = timedelta(minutes=1)


def consume_trigger_slot(session: Session, tenant: Tenant) -> None:
    """Count one trigger in the current minute, or raise 429 with Retry-After above the limit.

    The upsert holds the counter row's lock until the caller's transaction ends, so concurrent
    triggers for one tenant are counted exactly. Raising rolls the increment back.
    """
    statement = (
        insert(RateCounter)
        .values(tenant_id=tenant.id, window_start=func.date_trunc("minute", func.now()), count=1)
        .on_conflict_do_update(
            index_elements=[RateCounter.tenant_id, RateCounter.window_start],
            set_={"count": RateCounter.count + 1},
        )
        .returning(RateCounter.count, RateCounter.window_start)
    )
    count, window_start = session.execute(statement).one()
    if count <= tenant.rate_limit_per_min:
        return
    now: datetime = session.execute(select(func.now())).scalar_one()
    retry_after = max(1, math.ceil((window_start + _RATE_WINDOW - now).total_seconds()))
    raise AppError(
        429,
        "rate_limited",
        f"Trigger limit of {tenant.rate_limit_per_min} per minute reached",
        headers={"Retry-After": str(retry_after)},
    )
