"""Task pause/resume through the API: decisions, versions, double submits, reassignment."""

import threading
import uuid
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import Database, WorkerDatabase
from app.engine.steps import HttpResponse, OutboundRequest
from app.models import AuditLog, Tenant, User, Workflow
from app.worker.loop import process_next_run
from tests.graphs import ticket_graph
from tests.integration.conftest import Factory, bearer, error_code

FEE = {"ticket_id": "T-1", "category": "fee", "student_id": "S-1"}


class Http:
    def __init__(self) -> None:
        self.requests: list[OutboundRequest] = []

    def __call__(self, request: OutboundRequest) -> HttpResponse:
        self.requests.append(request)
        return HttpResponse(200, {"ok": True})


@dataclass
class Org:
    tenant: Tenant
    admin: User
    reviewer: User
    other: User
    workflow: Workflow


@pytest.fixture
def org(make: Factory) -> Org:
    tenant = make.tenant("College")
    admin = make.user(tenant, "admin@college.test", role="admin")
    reviewer = make.user(tenant, "reviewer@college.test", role="member")
    other = make.user(tenant, "other@college.test", role="member")
    task_type = make.task_type(tenant)
    workflow = make.published_workflow(tenant, admin, ticket_graph(task_type.id, reviewer.id))
    return Org(tenant, admin, reviewer, other, workflow)


def drain(worker_db: WorkerDatabase, http: Http) -> None:
    while process_next_run(worker_db, http):
        pass


def paused_task(api: TestClient, org: Org, worker_db: WorkerDatabase) -> tuple[str, str]:
    run_id = api.post(f"/hooks/{org.tenant.id}/{org.workflow.hook_token}", json=FEE).json()[
        "run_id"
    ]
    drain(worker_db, Http())
    tasks = api.get("/api/tasks", headers=bearer(org.reviewer)).json()
    assert len(tasks) == 1
    return run_id, tasks[0]["id"]


def complete(api: TestClient, user: User, task_id: str, decision: str = "complete", **fields):
    return api.post(
        f"/api/tasks/{task_id}/complete",
        json={"decision": decision, "fields": fields},
        headers=bearer(user),
    )


def test_decision_resumes_the_run_on_its_original_version_after_a_worker_restart(
    api: TestClient, org: Org, worker_db: WorkerDatabase, db_settings
) -> None:
    run_id, task_id = paused_task(api, org, worker_db)
    detail = api.get(f"/api/tasks/{task_id}", headers=bearer(org.reviewer)).json()
    assert detail["title"] == "Review T-1"
    assert detail["form_schema"][0]["name"] == "reason"

    # Publish v2 (different finance URL) while the v1 run is paused.
    admin = bearer(org.admin)
    draft = ticket_graph(
        uuid.UUID(detail["task_type_id"]), org.reviewer.id, base_url="http://v2.test"
    )
    api.put(f"/api/workflows/{org.workflow.id}/draft", json={"graph": draft}, headers=admin)
    assert api.post(f"/api/workflows/{org.workflow.id}/publish", headers=admin).status_code == 200

    missing = complete(api, org.reviewer, task_id)
    assert missing.status_code == 422
    assert missing.json()["error"]["details"][0]["field"] == "fields.reason"

    decided = complete(api, org.reviewer, task_id, reason="double charge")
    assert decided.status_code == 200
    assert decided.json() == {
        "task": {"id": task_id, "status": "completed"},
        "run": {"id": run_id, "status": "queued"},
    }

    restarted = WorkerDatabase(db_settings, test=True)
    http = Http()
    try:
        drain(restarted, http)
    finally:
        restarted.dispose()

    run = api.get(f"/api/runs/{run_id}", headers=admin).json()
    assert run["status"] == "success"
    assert run["version_no"] == 1
    assert [s["node_id"] for s in run["steps"]] == ["trigger", "is_fee", "review", "to_finance"]
    assert run["steps"][2]["output"]["fields"] == {"reason": "double charge"}
    assert [r.url for r in http.requests] == ["http://localhost:8000/mock/finance"]


def test_concurrent_decisions_advance_the_run_once(
    api: TestClient, org: Org, worker_db: WorkerDatabase
) -> None:
    _, task_id = paused_task(api, org, worker_db)
    clients = [TestClient(api.app) for _ in range(2)]
    barrier = threading.Barrier(2)
    statuses: list[int] = []

    def submit(client: TestClient) -> None:
        barrier.wait()
        statuses.append(complete(client, org.reviewer, task_id, reason="x").status_code)

    threads = [threading.Thread(target=submit, args=(c,)) for c in clients]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(statuses) == [200, 409]
    again = complete(api, org.reviewer, task_id, reason="x")
    assert (again.status_code, error_code(again)) == (409, "task_closed")


def test_reject_without_an_edge_finishes_the_run_as_success(
    api: TestClient, org: Org, make: Factory, worker_db: WorkerDatabase
) -> None:
    graph = ticket_graph(
        api.get("/api/task-types", headers=bearer(org.admin)).json()[0]["id"], org.reviewer.id
    )
    graph["edges"] = [e for e in graph["edges"] if e["handle"] != "reject"]
    with make.tenant_session(org.tenant.id, org.admin.id) as session, session.begin():
        Factory.publish(session, session.get(Workflow, org.workflow.id), graph, org.admin.id)
    run_id, task_id = paused_task(api, org, worker_db)

    response = complete(api, org.reviewer, task_id, decision="reject")

    assert response.json()["run"] == {"id": run_id, "status": "success"}
    assert response.json()["task"]["status"] == "rejected"


def test_only_the_assignee_decides_and_other_tenants_see_nothing(
    api: TestClient, org: Org, make: Factory, worker_db: WorkerDatabase
) -> None:
    _, task_id = paused_task(api, org, worker_db)
    stranger_tenant = make.tenant("Globex")
    stranger = make.user(stranger_tenant, "x@globex.test", role="admin")

    by_admin = complete(api, org.admin, task_id, reason="x")
    assert (by_admin.status_code, error_code(by_admin)) == (403, "not_assignee")
    assert complete(api, stranger, task_id, reason="x").status_code == 404
    assert api.get(f"/api/tasks/{task_id}", headers=bearer(stranger)).status_code == 404
    assert api.get(f"/api/tasks/{task_id}", headers=bearer(org.other)).status_code == 403
    assert api.get("/api/tasks?mine=false", headers=bearer(org.other)).status_code == 403


def test_deactivated_assignee_needs_reassignment(
    api: TestClient, org: Org, worker_db: WorkerDatabase
) -> None:
    run_id, task_id = paused_task(api, org, worker_db)
    admin = bearer(org.admin)

    assert api.post(f"/api/users/{org.reviewer.id}/deactivate", headers=admin).status_code == 200
    waiting = api.get("/api/tasks/needs-reassignment", headers=admin).json()
    assert [t["id"] for t in waiting] == [task_id]

    reassigned = api.post(
        f"/api/tasks/{task_id}/reassign", json={"assignee_id": str(org.other.id)}, headers=admin
    )
    assert reassigned.json()["assignee_id"] == str(org.other.id)
    assert api.get("/api/tasks/needs-reassignment", headers=admin).json() == []
    notes = api.get("/api/notifications", headers=bearer(org.other)).json()
    assert notes["items"][0]["link"] == f"/tasks/{task_id}"

    assert complete(api, org.other, task_id, reason="covered").json()["run"]["status"] == "queued"


def test_notifications_are_private_and_can_be_marked_read(
    api: TestClient, org: Org, worker_db: WorkerDatabase
) -> None:
    _, task_id = paused_task(api, org, worker_db)
    mine = api.get("/api/notifications", headers=bearer(org.reviewer)).json()
    assert mine["unread"] == 1
    note = mine["items"][0]
    assert (note["message"], note["link"]) == ("New task: Review T-1", f"/tasks/{task_id}")

    path = f"/api/notifications/{note['id']}/read"
    assert api.post(path, headers=bearer(org.other)).status_code == 404
    assert api.post(path, headers=bearer(org.reviewer)).json()["read_at"] is not None
    assert api.get("/api/notifications", headers=bearer(org.reviewer)).json()["unread"] == 0


def test_decision_is_audited_with_the_assignee_as_actor(
    api: TestClient, org: Org, worker_db: WorkerDatabase, db: Database
) -> None:
    _, task_id = paused_task(api, org, worker_db)
    complete(api, org.reviewer, task_id, reason="ok")

    with db.tenant_session(org.tenant.id) as session:
        entries = session.execute(
            select(AuditLog.entity, AuditLog.actor_type).where(AuditLog.actor_id == org.reviewer.id)
        ).all()
    assert {("task", "user"), ("workflow_run", "user"), ("node_run", "user")} <= set(entries)


def test_reviewer_sees_instructions_context_and_real_next_steps(
    api: TestClient, org: Org, worker_db: WorkerDatabase, make: Factory
) -> None:
    graph = ticket_graph(make.task_type(org.tenant, "Context review").id, org.reviewer.id)
    review = next(n for n in graph["nodes"] if n["id"] == "review")
    review["label"] = "Review fee dispute"
    review["config"].update(
        instructions="Confirm ticket {{trigger.payload.ticket_id}}",
        context=[{"label": "Student", "value": "{{trigger.payload.student_id}}"}],
    )
    next(n for n in graph["nodes"] if n["id"] == "to_finance")["label"] = "Send to finance"
    workflow = make.published_workflow(org.tenant, org.admin, graph, name="With context")
    api.post(f"/hooks/{org.tenant.id}/{workflow.hook_token}", json={**FEE, "card": "4111"})
    drain(worker_db, Http())

    inbox = api.get("/api/tasks", headers=bearer(org.reviewer)).json()
    assert [(t["workflow_name"], t["context"]) for t in inbox] == [
        ("With context", [{"label": "Student", "value": FEE["student_id"]}])
    ]
    task = api.get(f"/api/tasks/{inbox[0]['id']}", headers=bearer(org.reviewer)).json()
    assert task["instructions"] == f"Confirm ticket {FEE['ticket_id']}"
    assert task["outcomes"] == [
        {"decision": "complete", "next_step": "Send to finance"},
        {"decision": "reject", "next_step": "log_reject"},
    ]
    assert "4111" not in str(task)  # only the selected values reach the reviewer

    complete(api, org.reviewer, task["id"], reason="ok")
    done = api.get(f"/api/tasks/{task['id']}", headers=bearer(org.reviewer)).json()
    assert (done["status"], done["decided_by_name"]) == ("completed", org.reviewer.name)


def test_tasks_created_before_context_existed_still_load(
    api: TestClient, org: Org, worker_db: WorkerDatabase
) -> None:
    _, task_id = paused_task(api, org, worker_db)
    task = api.get(f"/api/tasks/{task_id}", headers=bearer(org.reviewer)).json()
    assert (task["instructions"], task["context"]) == ("", [])
    assert task["workflow_name"] == org.workflow.name
