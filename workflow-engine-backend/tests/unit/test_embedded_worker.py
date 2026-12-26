"""The worker loop embedded in the API (RUN_WORKER_IN_API) and the standalone worker process.

The worker database and loop are replaced, so nothing here connects to PostgreSQL.
"""

import logging
import threading
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.main
import app.worker.__main__ as standalone
from app.main import create_app
from app.worker import loop
from app.worker.loop import EmbeddedWorker
from tests.unit.conftest import make_settings


class FakeWorkerDatabase:
    def __init__(self, *_: Any, **__: Any) -> None:
        self.disposed = False

    def dispose(self) -> None:
        self.disposed = True


class FakeLoop:
    """Stands in for run_worker: records each call and idles until told to stop."""

    def __init__(self, failures: int = 0) -> None:
        self.calls = 0
        self.failures = failures
        self.started = threading.Event()

    def __call__(self, db: Any, stop: threading.Event, http: Any = None) -> None:
        self.calls += 1
        self.started.set()
        if self.calls <= self.failures:
            raise RuntimeError("boom")
        stop.wait()


@pytest.fixture
def fake_loop(monkeypatch: pytest.MonkeyPatch) -> FakeLoop:
    fake = FakeLoop()
    monkeypatch.setattr(loop, "run_worker", fake)
    monkeypatch.setattr(app.main, "WorkerDatabase", FakeWorkerDatabase)
    return fake


def test_worker_is_not_embedded_by_default(fake_loop: FakeLoop) -> None:
    api = create_app(make_settings())

    with TestClient(api):
        assert api.state.worker is None
    assert fake_loop.calls == 0


def test_embedded_worker_runs_for_the_app_lifetime(fake_loop: FakeLoop) -> None:
    api = create_app(make_settings(run_worker_in_api=True))

    with TestClient(api):
        worker = api.state.worker
        assert fake_loop.started.wait(2)
        assert worker.running

    assert not worker.running
    assert worker._db.disposed
    assert fake_loop.calls == 1


def test_only_one_embedded_worker_starts_per_process(fake_loop: FakeLoop) -> None:
    first = EmbeddedWorker(FakeWorkerDatabase())
    second = EmbeddedWorker(FakeWorkerDatabase())
    try:
        assert first.start()
        assert not second.start()
        assert not second.running
    finally:
        first.stop()
        second.stop()
    # Once stopped, a new one may start (for example after an app restart in the same process).
    third = EmbeddedWorker(FakeWorkerDatabase())
    assert third.start()
    third.stop()


def test_unexpected_error_is_logged_and_the_loop_restarts(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeLoop(failures=1)
    monkeypatch.setattr(loop, "run_worker", fake)
    monkeypatch.setattr(loop, "DATABASE_ERROR_BACKOFF_SECONDS", 0)
    worker = EmbeddedWorker(FakeWorkerDatabase())

    with caplog.at_level(logging.ERROR, logger="app.worker.loop"):
        worker.start()
        deadline = time.monotonic() + 2
        while fake.calls < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        worker.stop()

    assert fake.calls == 2
    assert any("worker.crashed" in record.getMessage() for record in caplog.records)


def test_standalone_worker_keeps_its_own_process_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    handlers: list[int] = []
    monkeypatch.setattr(standalone, "get_settings", lambda: make_settings())
    monkeypatch.setattr(standalone, "configure_logging", lambda *_, **__: None)
    monkeypatch.setattr(standalone, "WorkerDatabase", FakeWorkerDatabase)
    monkeypatch.setattr(standalone.signal, "signal", lambda signum, _: handlers.append(signum))

    def fake_run_worker(db: FakeWorkerDatabase, stop: threading.Event) -> None:
        seen["db"], seen["stop"] = db, stop

    monkeypatch.setattr(standalone, "run_worker", fake_run_worker)

    standalone.main()

    assert isinstance(seen["db"], FakeWorkerDatabase)
    assert seen["db"].disposed
    assert isinstance(seen["stop"], threading.Event)
    assert set(handlers) == {standalone.signal.SIGINT, standalone.signal.SIGTERM}
