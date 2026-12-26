"""Worker process: ``python -m app.worker``. Run one or more; SKIP LOCKED keeps claims apart."""

import logging
import signal
import threading

from app.core.config import get_settings
from app.core.db import WorkerDatabase
from app.core.logging import configure_logging, log_event
from app.engine.runner import LEASE_SECONDS
from app.worker.loop import IDLE_POLL_SECONDS, run_worker

logger = logging.getLogger("app.worker")


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, component="worker")
    db = WorkerDatabase(settings)
    stop = threading.Event()
    # The current step finishes and commits before the loop sees the stop flag.
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())

    log_event(
        logger,
        logging.INFO,
        "worker.started",
        idle_poll_s=IDLE_POLL_SECONDS,
        lease_s=LEASE_SECONDS,
    )
    try:
        run_worker(db, stop)
    finally:
        db.dispose()
        log_event(logger, logging.INFO, "worker.stopped")


if __name__ == "__main__":
    main()
