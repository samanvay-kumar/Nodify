"""The worker's claim loop: claim a run, recover expired claims, hand execution to the engine."""

import logging
import threading

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.db import WorkerDatabase
from app.core.logging import log_event
from app.engine.handlers.webhook import send_with_httpx
from app.engine.runner import LEASE_SECONDS, Claim, execute_run
from app.engine.steps import HttpSender

logger = logging.getLogger(__name__)

# One second keeps idle Neon compute low; a claimed run is executed straight away.
IDLE_POLL_SECONDS = 1.0
DATABASE_ERROR_BACKOFF_SECONDS = 5.0


def claim_next_run(db: WorkerDatabase) -> Claim | None:
    """Claim one due or expired run. The claim commits on its own before any node runs."""
    with db.claim_session() as session, session.begin():
        row = session.execute(
            text("SELECT run_id, tenant_id, lease_token, recovered FROM claim_next_run(:lease)"),
            {"lease": LEASE_SECONDS},
        ).first()
    if row is None:
        return None
    return Claim(
        run_id=row.run_id,
        tenant_id=row.tenant_id,
        lease_token=row.lease_token,
        recovered=row.recovered,
    )


def process_next_run(db: WorkerDatabase, http: HttpSender = send_with_httpx) -> bool:
    """Claim and execute one run; False when nothing was due."""
    claim = claim_next_run(db)
    if claim is None:
        return False
    if claim.recovered:
        log_event(
            logger,
            logging.WARNING,
            "worker.claim_recovered",
            tenant_id=claim.tenant_id,
            run_id=claim.run_id,
            action="previous lease expired; resuming from the last committed node",
        )
    try:
        execute_run(db, claim, http)
    except SQLAlchemyError as exc:
        log_event(
            logger,
            logging.ERROR,
            "worker.run_interrupted",
            tenant_id=claim.tenant_id,
            run_id=claim.run_id,
            error_type=type(exc).__name__,
            action=f"run is reclaimed when its lease expires (within {LEASE_SECONDS}s)",
        )
    return True


def run_worker(
    db: WorkerDatabase, stop: threading.Event, http: HttpSender = send_with_httpx
) -> None:
    """Loop until ``stop`` is set. Idle polls are not logged."""
    while not stop.is_set():
        try:
            busy = process_next_run(db, http)
        except SQLAlchemyError as exc:
            log_event(
                logger,
                logging.ERROR,
                "worker.claim_failed",
                error_type=type(exc).__name__,
                action=f"retrying in {DATABASE_ERROR_BACKOFF_SECONDS:g}s",
            )
            stop.wait(DATABASE_ERROR_BACKOFF_SECONDS)
            continue
        if not busy:
            stop.wait(IDLE_POLL_SECONDS)
