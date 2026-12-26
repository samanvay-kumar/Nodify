"""Demo data (ARCHITECTURE §12): two tenants, their users, task types, workflows and runs.

    uv run python -m scripts.seed [--base-url http://localhost:8000] [--password ...]

Everything is created through the production services, so it is validated and audited the
same way as real use. Re-running replaces the two demo tenants. Demo runs execute in this
process with a stand-in for /mock, so the API does not need to be up; if other tenants have
runs waiting, the demo runs are left queued for the worker instead of claiming those.
"""

import argparse
import secrets
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import SecretStr
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from app.core.audit import Actor, ActorType, set_actor
from app.core.config import DatabaseSettings
from app.core.db import Database, WorkerDatabase, create_role_engine
from app.core.security import hash_password
from app.engine.graph import validate_graph
from app.engine.runner import execute_run
from app.engine.steps import HttpResponse, OutboundRequest
from app.models import PlatformAdmin, Task, User, Workflow
from app.schemas.tasks import TaskTypeCreate
from app.services import (
    task_service,
    task_type_service,
    tenant_service,
    trigger_service,
    user_service,
    workflow_service,
)
from app.worker.loop import claim_next_run

PLATFORM_ADMIN_EMAIL = "platform@demo.test"
DEFAULT_PASSWORD = "Workflow-demo-1"  # noqa: S105 - published demo credential
COLLEGE = "Greenfield College Support"
ACME = "Acme HR"
UPLOAD_DIR = Path("uploads")  # Settings.upload_dir default; the API is run from this folder


@dataclass
class SeededTenant:
    tenant_id: uuid.UUID
    name: str
    users: dict[str, User] = field(default_factory=dict)
    task_types: dict[str, uuid.UUID] = field(default_factory=dict)
    workflows: dict[str, Workflow] = field(default_factory=dict)


@dataclass
class SeedResult:
    tenants: list[SeededTenant]
    runs_executed: bool


# --- Graphs --------------------------------------------------------------------------


def _node(node_id: str, kind: str, label: str, x: int, y: int, config: dict) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": kind,
        "label": label,
        "position": {"x": x, "y": y},
        "config": config,
    }


def _webhook(url: str, body: dict, *, attempts: int = 3, backoff: int = 2) -> dict[str, Any]:
    return {
        "method": "POST",
        "url": url,
        "headers": {"Content-Type": "application/json"},
        "body": body,
        "max_attempts": attempts,
        "backoff_seconds": backoff,
        "timeout_seconds": 5,
    }


def _edge(edge_id: str, source: str, target: str, handle: str) -> dict[str, str]:
    return {"id": edge_id, "source": source, "target": target, "handle": handle}


def ticket_routing(base: str, task_type: uuid.UUID, reviewer: uuid.UUID) -> dict[str, Any]:
    """The §6 example: fee tickets go to a reviewer, the rest to programme support."""
    return {
        "nodes": [
            _node("trigger", "trigger", "Ticket raised", 0, 0, {}),
            _node(
                "is_fee",
                "condition",
                "Fee ticket?",
                380,
                0,
                {
                    "logic": "AND",
                    "rules": [{"left": "{{trigger.payload.category}}", "op": "==", "right": "fee"}],
                },
            ),
            _node(
                "review",
                "task",
                "Review fee dispute",
                760,
                -180,
                {
                    "task_type_id": str(task_type),
                    "title": "Review {{trigger.payload.ticket_id}}",
                    "assignee": {"mode": "static", "user_id": str(reviewer)},
                },
            ),
            _node(
                "to_finance",
                "webhook",
                "Send to finance",
                1140,
                -300,
                _webhook(
                    f"{base}/mock/finance",
                    {
                        "ticket": "{{trigger.payload.ticket_id}}",
                        "reason": "{{nodes.review.output.fields.reason}}",
                    },
                ),
            ),
            _node(
                "log_reject",
                "webhook",
                "Log rejection",
                1140,
                -60,
                _webhook(
                    f"{base}/mock/rejections",
                    {
                        "ticket": "{{trigger.payload.ticket_id}}",
                        "by": "{{nodes.review.output.completed_by}}",
                    },
                    attempts=1,
                    backoff=0,
                ),
            ),
            _node(
                "to_support",
                "webhook",
                "Route to programme support",
                760,
                180,
                _webhook(
                    f"{base}/mock/support",
                    {
                        "ticket": "{{trigger.payload.ticket_id}}",
                        "student": "{{trigger.payload.student_id}}",
                    },
                ),
            ),
        ],
        "edges": [
            _edge("e1", "trigger", "is_fee", "next"),
            _edge("e2", "is_fee", "review", "true"),
            _edge("e3", "is_fee", "to_support", "false"),
            _edge("e4", "review", "to_finance", "complete"),
            _edge("e5", "review", "log_reject", "reject"),
        ],
    }


def refund_request(base: str, task_type: uuid.UUID, reviewer: uuid.UUID) -> dict[str, Any]:
    """3 attempts at the refund API; success notifies, exhaustion opens a manual review."""
    return {
        "nodes": [
            _node("trigger", "trigger", "Refund requested", 0, 0, {}),
            _node(
                "refund",
                "webhook",
                "Issue refund",
                380,
                0,
                _webhook(
                    f"{base}/mock/refund?fail_first={{{{trigger.payload.fail_first}}}}",
                    {
                        "student": "{{trigger.payload.student_id}}",
                        "amount": "{{trigger.payload.amount}}",
                    },
                ),
            ),
            _node(
                "notify",
                "webhook",
                "Notify student",
                760,
                -120,
                _webhook(
                    f"{base}/mock/refund-notify",
                    {
                        "student": "{{trigger.payload.student_id}}",
                        "attempts": "{{nodes.refund.output.attempts}}",
                    },
                ),
            ),
            _node(
                "manual_review",
                "task",
                "Manual refund review",
                760,
                120,
                {
                    "task_type_id": str(task_type),
                    "title": "Refund for {{trigger.payload.student_id}} failed after "
                    "{{nodes.refund.output.attempts}} attempts",
                    "assignee": {"mode": "static", "user_id": str(reviewer)},
                },
            ),
        ],
        "edges": [
            _edge("e1", "trigger", "refund", "next"),
            _edge("e2", "refund", "notify", "success"),
            _edge("e3", "refund", "manual_review", "failure"),
        ],
    }


def leave_approval(base: str, task_type: uuid.UUID, manager: uuid.UUID) -> dict[str, Any]:
    """Long non-sick leave needs a manager; everything else is approved automatically."""
    return {
        "nodes": [
            _node("trigger", "trigger", "Leave requested", 0, 0, {}),
            _node(
                "needs_manager",
                "condition",
                "More than 3 days, not sick?",
                380,
                0,
                {
                    "logic": "AND",
                    "rules": [
                        {"left": "{{trigger.payload.days}}", "op": ">", "right": 3},
                        {"left": "{{trigger.payload.type}}", "op": "!=", "right": "sick"},
                    ],
                },
            ),
            _node(
                "manager_review",
                "task",
                "Manager approval",
                760,
                -150,
                {
                    "task_type_id": str(task_type),
                    "title": "{{trigger.payload.employee}}: {{trigger.payload.days}} days "
                    "{{trigger.payload.type}} leave",
                    "assignee": {"mode": "static", "user_id": str(manager)},
                },
            ),
            _node(
                "approved",
                "webhook",
                "Record approval",
                1140,
                -150,
                _webhook(
                    f"{base}/mock/hr-leave",
                    {
                        "employee": "{{trigger.payload.employee}}",
                        "approved_by": "{{nodes.manager_review.output.completed_by}}",
                    },
                ),
            ),
            _node(
                "auto_approve",
                "webhook",
                "Auto-approve",
                760,
                150,
                _webhook(
                    f"{base}/mock/hr-leave",
                    {"employee": "{{trigger.payload.employee}}", "approved_by": "policy"},
                ),
            ),
        ],
        "edges": [
            _edge("e1", "trigger", "needs_manager", "next"),
            _edge("e2", "needs_manager", "manager_review", "true"),
            _edge("e3", "needs_manager", "auto_approve", "false"),
            _edge("e4", "manager_review", "approved", "complete"),
        ],
    }


def onboarding(base: str, task_type: uuid.UUID, it_owner: uuid.UUID) -> dict[str, Any]:
    return {
        "nodes": [
            _node("trigger", "trigger", "New hire", 0, 0, {}),
            _node(
                "create_account",
                "webhook",
                "Create account",
                380,
                0,
                _webhook(
                    f"{base}/mock/create-account",
                    {"employee": "{{trigger.payload.employee}}"},
                ),
            ),
            _node(
                "it_checklist",
                "task",
                "IT checklist",
                760,
                0,
                {
                    "task_type_id": str(task_type),
                    "title": "IT checklist for {{trigger.payload.employee}}",
                    "assignee": {"mode": "static", "user_id": str(it_owner)},
                },
            ),
            _node(
                "welcome",
                "webhook",
                "Send welcome pack",
                1140,
                0,
                _webhook(
                    f"{base}/mock/welcome",
                    {
                        "employee": "{{trigger.payload.employee}}",
                        "buddy": "{{nodes.it_checklist.output.fields.buddy}}",
                        "laptop": "{{nodes.it_checklist.output.fields.laptop_serial}}",
                    },
                ),
            ),
        ],
        "edges": [
            _edge("e1", "trigger", "create_account", "next"),
            _edge("e2", "create_account", "it_checklist", "success"),
            _edge("e3", "it_checklist", "welcome", "complete"),
        ],
    }


# --- Seeding ------------------------------------------------------------------------


def seed(
    db: Database,
    worker_db: WorkerDatabase,
    owner: Engine,
    *,
    base_url: str = "http://localhost:8000",
    password: str = DEFAULT_PASSWORD,
) -> SeedResult:
    base_url = base_url.rstrip("/")
    platform_admin_id = _upsert_platform_admin(owner, password)
    _remove_demo_tenants(db, platform_admin_id)

    college = _tenant(
        db,
        platform_admin_id,
        COLLEGE,
        "Asia/Kolkata",
        password,
        admin=("admin@greenfield.test", "Grace Admin"),
        members=[
            ("reviewer1", "reviewer1@greenfield.test", "Ravi Reviewer"),
            ("reviewer2", "reviewer2@greenfield.test", "Rhea Reviewer"),
        ],
        task_types={
            "fee_review": TaskTypeCreate(
                name="Fee dispute review",
                fields=[
                    {"name": "reason", "type": "text", "required": True},
                    {"name": "refund_amount", "type": "number"},
                ],
            ),
            "refund_review": TaskTypeCreate(
                name="Manual refund review",
                fields=[
                    {"name": "notes", "type": "text", "required": True},
                    {
                        "name": "resolution",
                        "type": "single_select",
                        "options": ["refund_manually", "deny"],
                    },
                ],
            ),
        },
    )
    reviewer = college.users["reviewer1"].id
    _publish(
        db,
        college,
        "Ticket routing",
        ticket_routing(base_url, college.task_types["fee_review"], reviewer),
    )
    _publish(
        db,
        college,
        "Refund request",
        refund_request(base_url, college.task_types["refund_review"], reviewer),
    )

    acme = _tenant(
        db,
        platform_admin_id,
        ACME,
        "Europe/London",
        password,
        admin=("admin@acme.test", "Ada Admin"),
        members=[
            ("manager1", "manager1@acme.test", "Mo Manager"),
            ("manager2", "manager2@acme.test", "Mia Manager"),
        ],
        task_types={
            "leave": TaskTypeCreate(
                name="Leave approval", fields=[{"name": "comment", "type": "text"}]
            ),
            "it_checklist": TaskTypeCreate(
                name="IT checklist",
                fields=[
                    {"name": "laptop_serial", "type": "text", "required": True},
                    {"name": "evidence", "type": "file"},
                    {"name": "buddy", "type": "user", "required": True},
                ],
            ),
        },
    )
    _publish(
        db,
        acme,
        "Leave approval",
        leave_approval(base_url, acme.task_types["leave"], acme.users["manager1"].id),
    )
    _publish(
        db,
        acme,
        "Onboarding",
        onboarding(base_url, acme.task_types["it_checklist"], acme.users["manager2"].id),
    )

    runs_executed = _demo_runs(db, worker_db, owner, college, acme)
    return SeedResult([college, acme], runs_executed)


def _upsert_platform_admin(owner: Engine, password: str) -> uuid.UUID:
    # platform_admins is outside tenancy and only wf_owner may write it.
    with Session(owner) as session, session.begin():
        admin = session.scalar(
            select(PlatformAdmin).where(PlatformAdmin.email == PLATFORM_ADMIN_EMAIL)
        )
        if admin is None:
            admin = PlatformAdmin(id=uuid.uuid4(), email=PLATFORM_ADMIN_EMAIL, password_hash="")
            session.add(admin)
        admin.password_hash = hash_password(password)
        return admin.id


def _remove_demo_tenants(db: Database, platform_admin_id: uuid.UUID) -> None:
    for tenant in tenant_service.list_tenants(db):
        if tenant.name in (COLLEGE, ACME):
            tenant_service.delete_tenant(db, tenant.id, UPLOAD_DIR, deleted_by=platform_admin_id)


def _tenant(
    db: Database,
    platform_admin_id: uuid.UUID,
    name: str,
    timezone: str,
    password: str,
    *,
    admin: tuple[str, str],
    members: list[tuple[str, str, str]],
    task_types: dict[str, TaskTypeCreate],
) -> SeededTenant:
    tenant, first_admin = tenant_service.create_tenant(
        db,
        platform_admin_id,
        name=name,
        timezone=timezone,
        admin_email=admin[0],
        admin_name=admin[1],
        admin_password=password,
    )
    seeded = SeededTenant(tenant.id, name, users={"admin": first_admin})
    with _session_as(db, first_admin) as session:
        for key, email, full_name in members:
            seeded.users[key] = user_service.create_user(
                db,
                session,
                tenant.id,
                email=email,
                name=full_name,
                password=password,
                role="member",
            )
        for key, definition in task_types.items():
            fields = [f.model_dump(mode="json") for f in definition.fields]
            created = task_type_service.create_task_type(
                session, tenant.id, definition.name, fields
            )
            seeded.task_types[key] = created.id
    return seeded


def _publish(db: Database, tenant: SeededTenant, name: str, graph: dict[str, Any]) -> None:
    admin = tenant.users["admin"]
    with _session_as(db, admin) as session:
        issues = validate_graph(graph, workflow_service.tenant_catalogue(session))
        if issues:
            problems = "; ".join(issue.message for issue in issues)
            raise RuntimeError(f"seed graph {name!r} is invalid: {problems}")
        workflow = workflow_service.create_workflow(session, admin, name, graph)
        workflow_service.publish(session, admin, workflow.id)
        tenant.workflows[name] = workflow


def _session_as(db: Database, user: User) -> Session:
    session = db.tenant_session(user.tenant_id)
    set_actor(session, Actor(ActorType.USER, user.id))
    return session


def _demo_runs(
    db: Database,
    worker_db: WorkerDatabase,
    owner: Engine,
    college: SeededTenant,
    acme: SeededTenant,
) -> bool:
    """A few finished runs and one paused run per tenant, made by the production code paths."""

    def trigger(tenant: SeededTenant, workflow: str, payload: dict[str, Any]) -> uuid.UUID:
        hook = tenant.workflows[workflow]
        # Poll tokens are returned to the caller only; the seed discards them.
        accepted = trigger_service.accept_trigger(
            db,
            SecretStr(secrets.token_hex(32)),
            tenant.tenant_id,
            hook.hook_token,
            payload,
            None,
            "async",
        )
        return accepted.run_id

    trigger(
        college,
        "Ticket routing",
        {"ticket_id": "T-100", "category": "programme", "student_id": "S-10"},
    )
    decided_fee = trigger(
        college, "Ticket routing", {"ticket_id": "T-101", "category": "fee", "student_id": "S-11"}
    )
    trigger(
        college, "Ticket routing", {"ticket_id": "T-102", "category": "fee", "student_id": "S-12"}
    )
    trigger(college, "Refund request", {"student_id": "S-13", "amount": 120, "fail_first": 0})
    trigger(acme, "Leave approval", {"employee": "Sam", "days": 2, "type": "annual"})
    decided_leave = trigger(
        acme, "Leave approval", {"employee": "Kim", "days": 5, "type": "annual"}
    )
    trigger(acme, "Onboarding", {"employee": "Lee"})

    if _other_runs_waiting(owner, [college.tenant_id, acme.tenant_id]):
        return False
    _drain(worker_db)
    _decide(db, college, decided_fee, "reviewer1", {"reason": "Charged twice for term 2"})
    _decide(db, acme, decided_leave, "manager1", {"comment": "Enjoy the break"})
    _drain(worker_db)
    return True


def _other_runs_waiting(owner: Engine, tenant_ids: list[uuid.UUID]) -> bool:
    # wf_owner's claim policy lets it see every tenant's runs, and nothing else.
    with owner.connect() as conn:
        count = conn.execute(
            text(
                "SELECT count(*) FROM workflow_runs "
                "WHERE status IN ('queued', 'running') AND NOT (tenant_id = ANY(:ids))"
            ),
            {"ids": tenant_ids},
        ).scalar_one()
    return count > 0


def _mock_receiver(request: OutboundRequest) -> HttpResponse:
    """Answers like /mock with fail_first=0, so seeding does not need the API running."""
    return HttpResponse(200, {"mock": request.url.rsplit("/", 1)[-1], "seeded": True})


def _drain(worker_db: WorkerDatabase) -> None:
    while (claim := claim_next_run(worker_db)) is not None:
        execute_run(worker_db, claim, _mock_receiver)


def _decide(
    db: Database, tenant: SeededTenant, run_id: uuid.UUID, user_key: str, fields: dict
) -> None:
    user = tenant.users[user_key]
    with _session_as(db, user) as session:
        task_id = session.scalar(select(Task.id).where(Task.run_id == run_id))
        task_service.complete_task(session, user, task_id, "complete", fields)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--base-url",
        default="http://localhost:8000",
        help="Where the API (and its /mock receiver) runs; used in webhook URLs",
    )
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help="Password for every user")
    args = parser.parse_args()

    settings = DatabaseSettings()
    db, worker_db = Database(settings), WorkerDatabase(settings)
    owner = create_role_engine(settings, "wf_owner")
    try:
        result = seed(db, worker_db, owner, base_url=args.base_url, password=args.password)
    finally:
        db.dispose()
        worker_db.dispose()
        owner.dispose()

    print(f"Platform admin: {PLATFORM_ADMIN_EMAIL}")
    for tenant in result.tenants:
        print(f"\n{tenant.name} ({tenant.tenant_id})")
        print("  Users: " + ", ".join(user.email for user in tenant.users.values()))
        for name, workflow in tenant.workflows.items():
            print(
                f"  {name}: POST {args.base_url.rstrip('/')}{workflow_service.hook_path(workflow)}"
            )
    print(f"\nAll seeded accounts share one password (--password, default {DEFAULT_PASSWORD!r}).")
    if not result.runs_executed:
        print("Other tenants have runs waiting, so the demo runs were left queued for the worker.")


if __name__ == "__main__":
    main()
