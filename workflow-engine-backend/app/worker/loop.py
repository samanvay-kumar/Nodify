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


# Embedded mode (RUN_WORKER_IN_API) -----------------------------------------------------------

# A step can be mid webhook call (up to 30 s) when shutdown starts. A step still running after
# this is abandoned uncommitted and recovered once its lease expires.
SHUTDOWN_WAIT_SECONDS = 30.0
_embedded_lock = threading.Lock()
_embedded_active = False


class EmbeddedWorker:
    """The worker loop on a daemon thread inside the API process, with its own wf_worker pool.

    Signals stay with the server: the API's lifespan calls ``start`` and ``stop``. Only one
    embedded worker runs per process, however many apps are created in it.
    """

    def __init__(self, db: WorkerDatabase, http: HttpSender = send_with_httpx) -> None:
        self._db = db
        self._http = http
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        global _embedded_active
        with _embedded_lock:
            if _embedded_active:
                log_event(
                    logger,
                    logging.WARNING,
                    "worker.already_running",
                    action="this process already runs an embedded worker; not starting another",
                )
                return False
            _embedded_active = True
            self._thread = threading.Thread(target=self._loop, name="embedded-worker", daemon=True)
            self._thread.start()
        log_event(
            logger,
            logging.INFO,
            "worker.started",
            mode="embedded",
            idle_poll_s=IDLE_POLL_SECONDS,
            lease_s=LEASE_SECONDS,
        )
        return True

    def stop(self, timeout: float = SHUTDOWN_WAIT_SECONDS) -> None:
        global _embedded_active
        if self._thread is None:
            self._db.dispose()
            return
        self._stop.set()
        self._thread.join(timeout)
        finished = not self._thread.is_alive()
        self._db.dispose()
        with _embedded_lock:
            _embedded_active = False
        self._thread = None
        log_event(
            logger,
            logging.INFO if finished else logging.WARNING,
            "worker.stopped",
            mode="embedded",
            action=None if finished else "step still running; its run is recovered after the lease",
        )

    def _loop(self) -> None:
        # run_worker handles database errors itself; anything else would end the thread silently
        # and leave every run queued, so it is logged and the loop restarts after a pause.
        while not self._stop.is_set():
            try:
                run_worker(self._db, self._stop, self._http)
            except Exception as exc:
                log_event(
                    logger,
                    logging.ERROR,
                    "worker.crashed",
                    error_type=type(exc).__name__,
                    action=f"restarting the loop in {DATABASE_ERROR_BACKOFF_SECONDS:g}s",
                )
                self._stop.wait(DATABASE_ERROR_BACKOFF_SECONDS)
