"""The external trigger API end to end against PostgreSQL (ARCHITECTURE §8, §9.2)."""

import logging
import threading
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select, update

from app.core.db import Database, WorkerDatabase
from app.core.security import poll_token
from app.models import AuditLog, Tenant, User, Workflow, WorkflowRun
from app.services.trigger_service import accept_trigger
from app.worker.loop import run_worker
from tests.graphs import ticket_graph
from tests.integration.conftest import POLL_SECRET, Factory, bearer, rendered_logs

PROGRAMME = {"ticket_id": "T-2", "category": "programme", "student_id": "S-2"}
FEE = {"ticket_id": "T-1", "category": "fee", "student_id": "S-1"}


@dataclass
class Hook:
    tenant: Tenant
    user: User
    workflow: Workflow

    @property
    def url(self) -> str:
        return f"/hooks/{self.tenant.id}/{self.workflow.hook_token}"


@pytest.fixture
def hook(make: Factory) -> Hook:
    tenant = make.tenant("College")
    user = make.user(tenant, "reviewer@college.test", role="member")
    task_type = make.task_type(tenant)
    workflow = make.published_workflow(tenant, user, ticket_graph(task_type.id, user.id))
    return Hook(tenant, user, workflow)


@pytest.fixture
def worker(worker_db: WorkerDatabase) -> Iterator[None]:
    """A worker loop in the background whose webhooks always answer 200."""
    from app.engine.steps import HttpResponse

    stop = threading.Event()
    thread = threading.Thread(
        target=run_worker,
        args=(worker_db, stop, lambda request: HttpResponse(200, {"ok": True})),
        daemon=True,
    )
    thread.start()
    yield
    stop.set()
    thread.join(timeout=10)


def run_count(db: Database, hook: Hook) -> int:
    with db.tenant_session(hook.tenant.id) as session:
        return session.scalar(select(func.count()).select_from(WorkflowRun))


def code(response) -> str:
    return response.json()["error"]["code"]


def test_async_trigger_returns_202_and_a_working_poll_token(
    api: TestClient, hook: Hook, make: Factory
) -> None:
    response = api.post(hook.url, json=PROGRAMME)

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    assert body["poll_token"] == poll_token(SecretStr(POLL_SECRET), body["run_id"])
    assert body["status_url"] == f"{hook.url}/runs/{body['run_id']}"

    status = api.get(body["status_url"], headers={"X-Poll-Token": body["poll_token"]})
    assert status.status_code == 200
    assert status.json()["status"] == "queued"
    assert set(status.json()) == {
        "run_id",
        "status",
        "output",
        "error",
        "created_at",
        "finished_at",
    }


def test_status_is_404_for_wrong_missing_or_foreign_tokens(
    api: TestClient, hook: Hook, make: Factory
) -> None:
    body = api.post(hook.url, json=PROGRAMME).json()
    other = make.published_workflow(hook.tenant, hook.user, ticket_graph(), name="Other")
    run_path = f"/runs/{body['run_id']}"
    good = {"X-Poll-Token": body["poll_token"]}

    assert api.get(body["status_url"]).status_code == 404
    assert api.get(body["status_url"], headers={"X-Poll-Token": "x" * 43}).status_code == 404
    other_hook = f"/hooks/{hook.tenant.id}/{other.hook_token}"
    assert api.get(other_hook + run_path, headers=good).status_code == 404


def test_duplicate_key_returns_the_same_run_and_token(
    api: TestClient, hook: Hook, db: Database
) -> None:
    headers = {"Idempotency-Key": "ticket-T-2"}
    first = api.post(hook.url, json=PROGRAMME, headers=headers)
    reordered = dict(reversed(list(PROGRAMME.items())))
    second = api.post(hook.url, json=reordered, headers=headers)

    assert second.status_code == 202
    assert second.json()["run_id"] == first.json()["run_id"]
    assert second.json()["poll_token"] == first.json()["poll_token"]
    assert run_count(db, hook) == 1


def test_reused_key_with_a_different_payload_is_409(
    api: TestClient, hook: Hook, db: Database
) -> None:
    headers = {"Idempotency-Key": "ticket-T-2"}
    api.post(hook.url, json=PROGRAMME, headers=headers)

    response = api.post(hook.url, json={**PROGRAMME, "category": "fee"}, headers=headers)

    assert response.status_code == 409
    assert code(response) == "idempotency_conflict"
    assert run_count(db, hook) == 1


def test_concurrent_triggers_with_one_key_create_exactly_one_run(hook: Hook, db: Database) -> None:
    barrier = threading.Barrier(6)
    results: list = []

    def fire() -> None:
        barrier.wait()
        results.append(
            accept_trigger(
                db,
                SecretStr(POLL_SECRET),
                hook.tenant.id,
                hook.workflow.hook_token,
                PROGRAMME,
                "same-key",
                "async",
            )
        )

    threads = [threading.Thread(target=fire) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(results) == 6
    assert len({r.run_id for r in results}) == 1
    assert sum(r.created for r in results) == 1
    assert run_count(db, hook) == 1


def test_unknown_or_foreign_hooks_are_404(api: TestClient, hook: Hook, make: Factory) -> None:
    other_tenant = make.tenant("Globex")
    other_user = make.user(other_tenant)
    foreign = make.published_workflow(other_tenant, other_user, ticket_graph())

    # Another tenant's real token under this tenant's id finds nothing.
    assert api.post(f"/hooks/{hook.tenant.id}/{foreign.hook_token}", json={}).status_code == 404
    assert api.post(f"/hooks/{hook.tenant.id}/nope", json={}).status_code == 404
    assert api.post(f"/hooks/not-a-uuid/{hook.workflow.hook_token}", json={}).status_code == 404


def test_locked_states_are_423(api: TestClient, hook: Hook, make: Factory) -> None:
    unpublished = make.published_workflow(hook.tenant, hook.user, ticket_graph())
    with make.tenant_session(hook.tenant.id, hook.user.id) as session, session.begin():
        session.get(Workflow, unpublished.id).live_version_id = None
    response = api.post(f"/hooks/{hook.tenant.id}/{unpublished.hook_token}", json={})
    assert (response.status_code, code(response)) == (423, "workflow_unpublished")

    with make.tenant_session(hook.tenant.id, hook.user.id) as session, session.begin():
        session.get(Workflow, hook.workflow.id).status = "archived"
    response = api.post(hook.url, json={})
    assert (response.status_code, code(response)) == (423, "workflow_archived")

    with make.platform_session() as session, session.begin():
        session.execute(
            update(Tenant).where(Tenant.id == hook.tenant.id).values(status="suspended")
        )
    response = api.post(hook.url, json={})
    assert (response.status_code, code(response)) == (423, "tenant_suspended")


def test_rate_limit_returns_429_with_retry_after(
    api: TestClient, hook: Hook, make: Factory, db: Database
) -> None:
    with make.platform_session() as session, session.begin():
        session.execute(
            update(Tenant).where(Tenant.id == hook.tenant.id).values(rate_limit_per_min=2)
        )

    statuses = [api.post(hook.url, json=PROGRAMME).status_code for _ in range(2)]
    limited = api.post(hook.url, json=PROGRAMME)

    assert statuses == [202, 202]
    assert (limited.status_code, code(limited)) == (429, "rate_limited")
    assert 1 <= int(limited.headers["Retry-After"]) <= 60
    assert run_count(db, hook) == 2


@pytest.mark.parametrize("body", [[1, 2], "text", 3])
def test_body_must_be_a_json_object(api: TestClient, hook: Hook, body) -> None:
    response = api.post(hook.url, json=body)
    assert (response.status_code, code(response)) == (422, "validation_error")


def test_sync_returns_the_final_result(api: TestClient, hook: Hook, worker: None) -> None:
    response = api.post(hook.url, params={"mode": "sync"}, json=PROGRAMME)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert body["output"] == {"status_code": 200, "body": {"ok": True}, "attempts": 1}
    assert body["error"] is None


def test_sync_run_that_pauses_returns_202(api: TestClient, hook: Hook, worker: None) -> None:
    response = api.post(hook.url, params={"mode": "sync"}, json=FEE)

    assert response.status_code == 202
    assert response.json()["status"] == "paused"


def test_sync_without_a_worker_times_out_to_202(api: TestClient, hook: Hook, app_settings) -> None:
    app_settings.sync_wait_seconds = 0.5
    started = time.monotonic()

    response = api.post(hook.url, params={"mode": "sync"}, json=PROGRAMME)

    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    assert time.monotonic() - started < 3


def test_sync_waits_are_capped(
    api: TestClient, hook: Hook, caplog: pytest.LogCaptureFixture
) -> None:
    api.app.state.sync_waits = threading.BoundedSemaphore(1)
    api.app.state.sync_waits.acquire()  # another sync caller holds the only slot
    started = time.monotonic()

    with caplog.at_level(logging.INFO):
        response = api.post(hook.url, params={"mode": "sync"}, json=PROGRAMME)

    assert response.status_code == 202
    assert time.monotonic() - started < 2
    assert "trigger.sync_wait_skipped" in rendered_logs(caplog)


def test_trigger_is_audited_and_logged_without_secrets(
    api: TestClient, hook: Hook, db: Database, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        run_id = api.post(hook.url, json={"ticket_id": "T-9", "card": "4111-pan"}).json()["run_id"]

    with db.tenant_session(hook.tenant.id) as session:
        entry = session.scalars(select(AuditLog).where(AuditLog.entity == "workflow_run")).one()
    assert (entry.actor_type, entry.actor_id, str(entry.entity_id)) == (
        "trigger",
        hook.workflow.id,
        run_id,
    )
    assert entry.changes["input_payload"] == "<updated>"
    logs = rendered_logs(caplog)
    assert f"trigger.accepted tenant_id={hook.tenant.id} run_id={run_id}" in logs
    assert hook.workflow.hook_token not in logs
    assert "4111-pan" not in logs


# --- Manual runs from the app (POST /api/workflows/{id}/runs) ------------------------------


def start_url(workflow: Workflow) -> str:
    return f"/api/workflows/{workflow.id}/runs"


def wait_for_status(api: TestClient, admin: User, run_id: str, wanted: str) -> dict:
    deadline = time.monotonic() + 10
    while True:
        run = api.get(f"/api/runs/{run_id}", headers=bearer(admin)).json()
        if run["status"] == wanted or time.monotonic() > deadline:
            return run
        time.sleep(0.1)


def test_manual_run_pauses_at_the_task_and_resumes(
    api: TestClient, hook: Hook, make: Factory, db: Database, worker: None
) -> None:
    admin = make.user(hook.tenant, "admin@college.test")
    response = api.post(start_url(hook.workflow), json={"payload": FEE}, headers=bearer(admin))

    assert response.status_code == 202
    body = response.json()
    assert (body["status"], body["version_no"], body["created"]) == ("queued", 1, True)
    assert "poll_token" not in body
    assert wait_for_status(api, admin, body["run_id"], "paused")["status"] == "paused"

    task = api.get("/api/tasks?status=open", headers=bearer(hook.user)).json()[0]
    decided = api.post(
        f"/api/tasks/{task['id']}/complete",
        json={"decision": "complete", "fields": {"reason": "Charged twice"}},
        headers=bearer(hook.user),
    )
    assert decided.status_code == 200
    run = wait_for_status(api, admin, body["run_id"], "success")
    assert run["status"] == "success"
    assert run["input_payload"] == FEE

    with db.tenant_session(hook.tenant.id) as session:
        entry = session.scalars(select(AuditLog).where(AuditLog.entity == "workflow_run")).first()
    assert entry is not None
    assert (entry.actor_type, entry.actor_id, str(entry.entity_id)) == (
        "user",
        admin.id,
        body["run_id"],
    )


def test_manual_run_uses_the_live_version_not_the_draft(
    api: TestClient, hook: Hook, make: Factory, db: Database
) -> None:
    admin = make.user(hook.tenant, "admin@college.test")
    api.put(
        f"/api/workflows/{hook.workflow.id}/draft",
        json={"graph": {"nodes": [], "edges": []}},
        headers=bearer(admin),
    )
    body = api.post(start_url(hook.workflow), json={"payload": PROGRAMME}, headers=bearer(admin))

    assert body.status_code == 202
    with db.tenant_session(hook.tenant.id) as session:
        run = session.get(WorkflowRun, uuid.UUID(body.json()["run_id"]))
    assert run is not None
    assert run.version_id == hook.workflow.live_version_id


def test_unpublished_workflow_cannot_run(api: TestClient, hook: Hook, make: Factory) -> None:
    admin = make.user(hook.tenant, "admin@college.test")
    created = api.post("/api/workflows", json={"name": "Draft only"}, headers=bearer(admin)).json()

    response = api.post(f"/api/workflows/{created['id']}/runs", json={}, headers=bearer(admin))
    assert (response.status_code, code(response)) == (423, "workflow_unpublished")


def test_manual_run_is_for_this_tenants_admins_only(
    api: TestClient, hook: Hook, make: Factory, db: Database
) -> None:
    other_tenant = make.tenant("Other")
    other_admin = make.user(other_tenant, "admin@other.test")

    member = api.post(start_url(hook.workflow), json={}, headers=bearer(hook.user))
    foreign = api.post(start_url(hook.workflow), json={}, headers=bearer(other_admin))
    anonymous = api.post(start_url(hook.workflow), json={})

    assert (member.status_code, code(member)) == (403, "forbidden")
    assert (foreign.status_code, code(foreign)) == (404, "not_found")
    assert anonymous.status_code == 401
    assert run_count(db, hook) == 0


def test_manual_run_idempotency_and_rate_limit(
    api: TestClient, hook: Hook, make: Factory, db: Database
) -> None:
    admin = make.user(hook.tenant, "admin@college.test")
    key = {**bearer(admin), "Idempotency-Key": "manual-1"}
    first = api.post(start_url(hook.workflow), json={"payload": PROGRAMME}, headers=key)
    retry = api.post(start_url(hook.workflow), json={"payload": PROGRAMME}, headers=key)
    changed = api.post(start_url(hook.workflow), json={"payload": FEE}, headers=key)

    assert retry.json()["run_id"] == first.json()["run_id"]
    assert retry.json()["created"] is False
    assert (changed.status_code, code(changed)) == (409, "idempotency_conflict")

    with make.platform_session() as session, session.begin():
        session.execute(
            update(Tenant).where(Tenant.id == hook.tenant.id).values(rate_limit_per_min=3)
        )
    allowed = api.post(start_url(hook.workflow), json={}, headers=bearer(admin))
    limited = api.post(start_url(hook.workflow), json={}, headers=bearer(admin))

    assert allowed.status_code == 202
    assert (limited.status_code, code(limited)) == (429, "rate_limited")
    assert "Retry-After" in limited.headers
    assert run_count(db, hook) == 2
