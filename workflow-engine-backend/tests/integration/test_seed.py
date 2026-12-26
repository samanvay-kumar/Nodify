"""The demo seed builds valid, runnable data through the production services."""

from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select

from app.core.config import Role
from app.core.db import Database, WorkerDatabase
from app.models import Task, WorkflowRun
from scripts.seed import seed


def test_seed_creates_both_tenants_and_replaces_them_on_rerun(
    db: Database,
    worker_db: WorkerDatabase,
    role_engines: dict[Role, Engine],
    api: TestClient,
) -> None:
    seed(db, worker_db, role_engines["wf_owner"], password="seed-test-pw")
    result = seed(db, worker_db, role_engines["wf_owner"], password="seed-test-pw")

    assert result.runs_executed
    assert {t.name for t in result.tenants} == {"Greenfield College Support", "Acme HR"}
    college, acme = result.tenants
    assert set(college.workflows) == {"Ticket routing", "Refund request"}
    assert set(acme.workflows) == {"Leave approval", "Onboarding"}

    for tenant, expected in (
        (college, {"success": 3, "paused": 1}),
        (acme, {"success": 2, "paused": 1}),
    ):
        with db.tenant_session(tenant.tenant_id) as session:
            statuses = dict(
                session.execute(
                    select(WorkflowRun.status, func.count()).group_by(WorkflowRun.status)
                )
                .tuples()
                .all()
            )
            open_tasks = session.scalar(
                select(func.count()).select_from(Task).where(Task.status == "open")
            )
        assert statuses == expected
        assert open_tasks == 1

    login = api.post(
        "/api/auth/login", json={"email": "reviewer1@greenfield.test", "password": "seed-test-pw"}
    )
    assert login.status_code == 200
