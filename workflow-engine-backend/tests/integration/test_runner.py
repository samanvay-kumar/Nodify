"""The DB runner and worker loop against PostgreSQL, with outbound HTTP stubbed."""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import Engine, select, text, update

from app.core.audit import Actor, ActorType, set_actor
from app.core.config import Role
from app.core.db import Database, WorkerDatabase
from app.engine.runner import execute_run
from app.engine.steps import HttpResponse, OutboundRequest
from app.models import (
    AuditLog,
    NodeRun,
    Notification,
    Task,
    TaskType,
    Tenant,
    User,
    Workflow,
    WorkflowRun,
)
from app.worker.loop import claim_next_run, process_next_run
from tests.graphs import refund_graph, ticket_graph
from tests.integration.conftest import Factory, rendered_logs

FEE = {"ticket_id": "T-1", "category": "fee", "student_id": "S-1"}
PROGRAMME = {"ticket_id": "T-2", "category": "programme", "student_id": "S-2"}


@dataclass
class Setup:
    tenant: Tenant
    reviewer: User
    task_type: TaskType


class Http:
    """Answers with the queued status codes, then 200; records every request."""

    def __init__(self, *statuses: int) -> None:
        self.statuses = list(statuses)
        self.requests: list[OutboundRequest] = []

    def __call__(self, request: OutboundRequest) -> HttpResponse:
        self.requests.append(request)
        status = self.statuses.pop(0) if self.statuses else 200
        return HttpResponse(status, {"status": status})


@pytest.fixture
def setup(make: Factory) -> Setup:
    tenant = make.tenant("College")
    reviewer = make.user(tenant, "reviewer@college.test", role="member")
    return Setup(tenant, reviewer, make.task_type(tenant))


def publish(make: Factory, setup: Setup, graph: dict[str, Any]) -> Workflow:
    return make.published_workflow(setup.tenant, setup.reviewer, graph)


def start_run(db: Database, workflow: Workflow, payload: dict[str, Any]) -> uuid.UUID:
    with db.tenant_session(workflow.tenant_id) as session, session.begin():
        set_actor(session, Actor(ActorType.TRIGGER, workflow.id))
        live = session.scalar(select(Workflow.live_version_id).where(Workflow.id == workflow.id))
        run = WorkflowRun(
            tenant_id=workflow.tenant_id,
            workflow_id=workflow.id,
            version_id=live,
            mode="async",
            payload_hash="h",
            input_payload=payload,
            context={"trigger": {"payload": payload}, "nodes": {}},
            current_node_id="trigger",
        )
        session.add(run)
    return run.id


def drain(worker_db: WorkerDatabase, http: Callable) -> None:
    while process_next_run(worker_db, http):
        pass


def run_row(db: Database, tenant_id: uuid.UUID, run_id: uuid.UUID) -> WorkflowRun:
    with db.tenant_session(tenant_id) as session:
        return session.get(WorkflowRun, run_id)


def steps(db: Database, tenant_id: uuid.UUID, run_id: uuid.UUID) -> list[tuple[str, str, int]]:
    with db.tenant_session(tenant_id) as session:
        rows = session.scalars(
            select(NodeRun).where(NodeRun.run_id == run_id).order_by(NodeRun.seq)
        ).all()
    return [(row.node_id, row.status, row.attempts) for row in rows]


def owner_update(owner: Engine, run_id: uuid.UUID, assignments: str) -> None:
    """wf_owner may update any run (its claim policy): stands in for time passing."""
    with owner.begin() as conn:
        conn.execute(
            text(f"UPDATE workflow_runs SET {assignments} WHERE id = :id"),  # noqa: S608
            {"id": run_id},
        )


def test_programme_ticket_runs_to_success(
    make: Factory, setup: Setup, db: Database, worker_db: WorkerDatabase
) -> None:
    workflow = publish(make, setup, ticket_graph(setup.task_type.id, setup.reviewer.id))
    run_id = start_run(db, workflow, PROGRAMME)
    http = Http()

    drain(worker_db, http)

    run = run_row(db, setup.tenant.id, run_id)
    assert run.status == "success"
    assert run.output == {"status_code": 200, "body": {"status": 200}, "attempts": 1}
    assert run.finished_at is not None
    assert (run.lease_token, run.locked_until) == (None, None)
    assert steps(db, setup.tenant.id, run_id) == [
        ("trigger", "success", 1),
        ("is_fee", "success", 1),
        ("to_support", "success", 1),
    ]
    assert http.requests[0].headers["X-Idempotency-Key"] == f"{run_id}:to_support"
    with db.tenant_session(setup.tenant.id) as session:
        worker_entries = session.scalars(
            select(AuditLog.entity).where(AuditLog.actor_type == "worker")
        ).all()
    assert {"workflow_run", "node_run"} <= set(worker_entries)


def test_fee_ticket_pauses_with_task_and_notification(
    make: Factory, setup: Setup, db: Database, worker_db: WorkerDatabase
) -> None:
    workflow = publish(make, setup, ticket_graph(setup.task_type.id, setup.reviewer.id))
    run_id = start_run(db, workflow, FEE)
    http = Http()

    drain(worker_db, http)

    assert run_row(db, setup.tenant.id, run_id).status == "paused"
    assert http.requests == []
    assert steps(db, setup.tenant.id, run_id)[-1] == ("review", "waiting", 1)
    with db.tenant_session(setup.tenant.id) as session:
        task = session.scalars(select(Task)).one()
        notification = session.scalars(select(Notification)).one()
    assert (task.status, task.assignee_id, task.title) == ("open", setup.reviewer.id, "Review T-1")
    assert task.form_schema == setup.task_type.fields
    assert (notification.user_id, notification.link) == (setup.reviewer.id, f"/tasks/{task.id}")


def test_retry_requeues_then_recovers_on_the_same_node_run(
    make: Factory,
    setup: Setup,
    db: Database,
    worker_db: WorkerDatabase,
    role_engines: dict[Role, Engine],
) -> None:
    graph = refund_graph(
        with_failure_edge=True, task_type_id=setup.task_type.id, reviewer_id=setup.reviewer.id
    )
    run_id = start_run(db, publish(make, setup, graph), {})
    http = Http(503, 503)

    drain(worker_db, http)

    run = run_row(db, setup.tenant.id, run_id)
    assert run.status == "queued"
    assert run.lease_token is None
    assert run.next_attempt_at > run.created_at
    assert steps(db, setup.tenant.id, run_id)[-1] == ("refund", "running", 1)

    for _ in range(2):
        owner_update(role_engines["wf_owner"], run_id, "next_attempt_at = now()")
        drain(worker_db, http)

    assert run_row(db, setup.tenant.id, run_id).status == "success"
    assert steps(db, setup.tenant.id, run_id) == [
        ("trigger", "success", 1),
        ("refund", "success", 3),
        ("notify", "success", 1),
    ]


def test_exhausted_webhook_without_failure_edge_fails_the_run(
    make: Factory,
    setup: Setup,
    db: Database,
    worker_db: WorkerDatabase,
    role_engines: dict[Role, Engine],
) -> None:
    graph = refund_graph(
        with_failure_edge=False, task_type_id=setup.task_type.id, reviewer_id=setup.reviewer.id
    )
    run_id = start_run(db, publish(make, setup, graph), {})
    http = Http(500, 500, 500)

    drain(worker_db, http)
    for _ in range(2):
        owner_update(role_engines["wf_owner"], run_id, "next_attempt_at = now()")
        drain(worker_db, http)

    run = run_row(db, setup.tenant.id, run_id)
    assert run.status == "failed"
    assert run.error == {"node_id": "refund", "message": "HTTP 500", "attempts": 3}
    assert steps(db, setup.tenant.id, run_id)[-1] == ("refund", "failed", 3)


def test_stale_worker_commits_nothing_after_losing_its_lease(
    make: Factory,
    setup: Setup,
    db: Database,
    worker_db: WorkerDatabase,
    role_engines: dict[Role, Engine],
) -> None:
    workflow = publish(make, setup, ticket_graph(setup.task_type.id, setup.reviewer.id))
    run_id = start_run(db, workflow, PROGRAMME)
    stale = claim_next_run(worker_db)
    assert stale is not None
    # The lease expired and another worker reclaimed the run with a new token.
    owner_update(role_engines["wf_owner"], run_id, "lease_token = gen_random_uuid()")

    assert execute_run(worker_db, stale, Http()) is None

    assert steps(db, setup.tenant.id, run_id) == []
    assert run_row(db, setup.tenant.id, run_id).current_node_id == "trigger"


def test_expired_claim_is_recovered_on_the_original_version(
    make: Factory,
    setup: Setup,
    db: Database,
    worker_db: WorkerDatabase,
    role_engines: dict[Role, Engine],
) -> None:
    v1 = ticket_graph(setup.task_type.id, setup.reviewer.id)
    workflow = publish(make, setup, v1)
    run_id = start_run(db, workflow, PROGRAMME)
    crashed = claim_next_run(worker_db)
    assert crashed is not None
    assert not crashed.recovered

    # v2 sends programme tickets somewhere else; the running run must stay on v1.
    v2 = ticket_graph(setup.task_type.id, setup.reviewer.id, base_url="http://v2.test")
    with make.tenant_session(setup.tenant.id, setup.reviewer.id) as session, session.begin():
        Factory.publish(session, session.get(Workflow, workflow.id), v2, setup.reviewer.id)
    owner_update(role_engines["wf_owner"], run_id, "locked_until = now() - interval '1 second'")

    recovered = claim_next_run(worker_db)
    assert recovered is not None
    assert (recovered.run_id, recovered.recovered) == (run_id, True)
    assert recovered.lease_token != crashed.lease_token
    http = Http()
    execute_run(worker_db, recovered, http)

    assert run_row(db, setup.tenant.id, run_id).status == "success"
    assert http.requests[0].url == "http://localhost:8000/mock/support"


def test_suspended_tenant_run_is_handed_back_and_resumes_on_reactivation(
    make: Factory, setup: Setup, db: Database, worker_db: WorkerDatabase
) -> None:
    workflow = publish(make, setup, ticket_graph(setup.task_type.id, setup.reviewer.id))
    run_id = start_run(db, workflow, PROGRAMME)
    claim = claim_next_run(worker_db)
    assert claim is not None

    def set_status(status: str) -> None:
        with make.platform_session() as session, session.begin():
            session.execute(
                update(Tenant).where(Tenant.id == setup.tenant.id).values(status=status)
            )

    set_status("suspended")
    assert execute_run(worker_db, claim, Http()) is None
    assert run_row(db, setup.tenant.id, run_id).status == "queued"
    assert claim_next_run(worker_db) is None

    set_status("active")
    drain(worker_db, Http())
    assert run_row(db, setup.tenant.id, run_id).status == "success"


def test_two_workers_never_claim_the_same_run(
    make: Factory, setup: Setup, db: Database, worker_db: WorkerDatabase
) -> None:
    workflow = publish(make, setup, ticket_graph(setup.task_type.id, setup.reviewer.id))
    run_ids = {start_run(db, workflow, PROGRAMME) for _ in range(3)}

    claims = [claim_next_run(worker_db) for _ in range(4)]

    claimed = [c.run_id for c in claims if c is not None]
    assert sorted(claimed) == sorted(run_ids)
    assert claims[-1] is None


def test_run_trace_shows_retries_and_keeps_idle_polls_and_payloads_out(
    make: Factory,
    setup: Setup,
    db: Database,
    worker_db: WorkerDatabase,
    role_engines: dict[Role, Engine],
    caplog: pytest.LogCaptureFixture,
) -> None:
    graph = refund_graph(
        with_failure_edge=True, task_type_id=setup.task_type.id, reviewer_id=setup.reviewer.id
    )
    run_id = start_run(db, publish(make, setup, graph), {"card": "4111-secret-pan"})
    http = Http(503)

    with caplog.at_level(logging.DEBUG, logger="app"):
        drain(worker_db, http)
        owner_update(role_engines["wf_owner"], run_id, "next_attempt_at = now()")
        drain(worker_db, http)
        idle_before = len(caplog.records)
        assert process_next_run(worker_db, http) is False
        assert len(caplog.records) == idle_before

    logs = rendered_logs(caplog)
    assert (
        f"WARNING test webhook.retry_scheduled tenant_id={setup.tenant.id} run_id={run_id}" in logs
    )
    assert "node_id=refund http_status=503 attempt=1 max_attempts=3 retry_in_ms=2000" in logs
    assert "run.succeeded" in logs
    assert "node_id=notify http_status=200 attempt=1" in logs
    assert "4111-secret-pan" not in logs
