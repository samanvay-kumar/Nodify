"""Tenant isolation under the restricted roles (ARCHITECTURE §4, CLAUDE.md "Verification")."""

import uuid

import pytest
from sqlalchemy import Engine, delete, func, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

from app.core.config import ROLES, Role
from app.core.db import Database
from app.models import (
    TENANT_SCOPED_TABLES,
    AuditLog,
    Task,
    Tenant,
    User,
    Workflow,
    WorkflowRun,
)
from tests.integration.conftest import Factory


@pytest.fixture
def two_tenants(make: Factory, tmp_path) -> tuple[Tenant, Tenant]:
    return make.full_tenant("Acme", tmp_path), make.full_tenant("Globex", tmp_path)


def _count(engine: Engine, table: str, tenant_id: uuid.UUID | None, where: str = "true") -> int:
    with engine.begin() as conn:
        if tenant_id is not None:
            conn.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": str(tenant_id)}
            )
        return conn.execute(
            text(f"SELECT count(*) FROM {table} WHERE {where}"),  # noqa: S608
            {"tid": tenant_id},
        ).scalar_one()


@pytest.mark.parametrize("table", ["tenants", *TENANT_SCOPED_TABLES])
@pytest.mark.parametrize("role", ["wf_app", "wf_worker"])
def test_unfiltered_query_sees_only_the_scoped_tenant(
    role: Role, table: str, two_tenants: tuple[Tenant, Tenant], role_engines: dict[Role, Engine]
) -> None:
    acme, globex = two_tenants
    engine = role_engines[role]
    column = "id" if table == "tenants" else "tenant_id"
    foreign = f"{column} <> :tid"

    for tenant in (acme, globex):
        assert _count(engine, table, tenant.id) >= 1
        assert _count(engine, table, tenant.id, where=foreign) == 0
    assert _count(engine, table, None) == 0


def test_scope_is_reapplied_on_every_transaction(db: Database, two_tenants) -> None:
    acme, _ = two_tenants
    with db.tenant_session(acme.id) as session:
        first = session.scalars(select(User.tenant_id)).all()
        session.commit()  # set_config(..., true) ends with the transaction
        second = session.scalars(select(User.tenant_id)).all()

    assert first == second == [acme.id]


def test_scoped_session_cannot_touch_another_tenant(db: Database, two_tenants) -> None:
    acme, globex = two_tenants
    with db.tenant_session(acme.id) as session, session.begin():
        updated = session.execute(update(Workflow).values(name="renamed")).rowcount
        deleted = session.execute(delete(Task)).rowcount

    assert updated == 1
    assert deleted == 1
    with db.tenant_session(globex.id) as session:
        assert session.scalar(select(Workflow.name)) == "Ticket routing"
        assert session.scalar(select(func.count()).select_from(Task)) == 1


def test_insert_for_another_tenant_is_rejected(db: Database, two_tenants) -> None:
    acme, globex = two_tenants
    with pytest.raises(ProgrammingError, match="row-level security"):
        with db.tenant_session(acme.id) as session, session.begin():
            session.add(
                AuditLog(tenant_id=globex.id, actor_type="user", action="create", entity="x")
            )


def test_composite_foreign_key_blocks_cross_tenant_reference(
    db: Database, make: Factory, two_tenants
) -> None:
    acme, globex = two_tenants
    with db.tenant_session(globex.id) as session:
        globex_user_id = session.scalar(select(User.id))

    # Even knowing another tenant's user id, a row cannot point at it.
    with pytest.raises(IntegrityError, match="fk_workflows_created_by"):
        with make.tenant_session(acme.id) as session, session.begin():
            session.add(Workflow(tenant_id=acme.id, name="x", created_by=globex_user_id))


def test_wf_app_cannot_create_tenants(make: Factory) -> None:
    tenant_id = uuid.uuid4()
    with pytest.raises(ProgrammingError, match="permission denied"):
        with make.tenant_session(tenant_id) as session, session.begin():
            session.add(Tenant(id=tenant_id, name="Rogue"))


def test_platform_reads_tenants_and_users_across_tenants(db: Database, two_tenants) -> None:
    with db.platform_session() as session:
        assert session.scalar(select(func.count()).select_from(Tenant)) == 2
        assert session.scalar(select(func.count()).select_from(User)) == 2


@pytest.mark.parametrize("table", ["workflows", "workflow_runs", "tasks", "platform_admins"])
def test_platform_cannot_write_outside_its_policies(
    table: str, two_tenants, role_engines: dict[Role, Engine]
) -> None:
    with pytest.raises(ProgrammingError, match="permission denied"):
        with role_engines["wf_platform"].begin() as conn:
            conn.execute(text(f"DELETE FROM {table}"))  # noqa: S608


@pytest.mark.parametrize(
    ("table", "column"), [("tenants", "id"), ("users", "tenant_id"), ("audit_logs", "tenant_id")]
)
def test_platform_has_no_delete(
    table: str, column: str, two_tenants, role_engines: dict[Role, Engine]
) -> None:
    acme, _ = two_tenants
    with pytest.raises(ProgrammingError, match="permission denied"):
        with role_engines["wf_platform"].begin() as conn:
            conn.execute(text(f"DELETE FROM {table} WHERE {column} = :t"), {"t": acme.id})  # noqa: S608


def test_platform_writes_audit_logs_but_cannot_read_them(
    db: Database, two_tenants, role_engines: dict[Role, Engine]
) -> None:
    acme, _ = two_tenants
    before = _count(role_engines["wf_app"], "audit_logs", acme.id)
    with db.platform_session() as session, session.begin():
        session.add(
            AuditLog(
                tenant_id=acme.id, actor_type="platform_admin", action="update", entity="tenant"
            )
        )

    with pytest.raises(ProgrammingError, match="permission denied"):
        with role_engines["wf_platform"].begin() as conn:
            conn.execute(text("SELECT count(*) FROM audit_logs"))
    assert _count(role_engines["wf_app"], "audit_logs", acme.id) == before + 1


def test_owner_is_bound_by_rls_outside_its_targeted_policies(
    two_tenants, role_engines: dict[Role, Engine]
) -> None:
    # FORCE ROW LEVEL SECURITY applies to the table owner; only tenants and workflow_runs open up.
    owner = role_engines["wf_owner"]
    assert _count(owner, "users", None) == 0
    assert _count(owner, "tasks", None) == 0
    assert _count(owner, "workflow_runs", None) == 2


def test_no_role_bypasses_rls(role_engines: dict[Role, Engine]) -> None:
    with role_engines["wf_owner"].connect() as conn:
        rows = conn.execute(
            text("SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = ANY(:r)"),
            {"r": list(ROLES)},
        ).all()

    assert sorted(name for name, *_ in rows) == sorted(ROLES)
    assert all(not superuser and not bypass for _, superuser, bypass in rows)


def _claim(engine: Engine) -> list:
    with engine.begin() as conn:
        return conn.execute(text("SELECT * FROM claim_next_run(30)")).all()


def test_claim_next_run_is_executable_only_by_the_worker(
    make: Factory, role_engines: dict[Role, Engine], two_tenants
) -> None:
    for role in ("wf_app", "wf_platform"):
        with pytest.raises(ProgrammingError, match="permission denied"):
            _claim(role_engines[role])

    claimed = _claim(role_engines["wf_worker"])

    assert len(claimed) == 1
    run_id, tenant_id, lease_token, recovered = claimed[0]
    assert tenant_id in {t.id for t in two_tenants}
    assert lease_token is not None
    assert recovered is False


def test_claim_next_run_claims_each_run_once_and_skips_suspended_tenants(
    make: Factory, db: Database, role_engines: dict[Role, Engine], two_tenants
) -> None:
    acme, globex = two_tenants
    with db.platform_session() as session, session.begin():
        session.execute(update(Tenant).where(Tenant.id == globex.id).values(status="suspended"))

    worker = role_engines["wf_worker"]
    first, second = _claim(worker), _claim(worker)

    assert [row.tenant_id for row in first] == [acme.id]
    assert second == []
    with db.tenant_session(acme.id) as session:
        assert session.scalar(select(WorkflowRun.status)) == "running"


def test_missing_tenant_context_rejects_writes(
    two_tenants, role_engines: dict[Role, Engine]
) -> None:
    acme, _ = two_tenants
    with pytest.raises(DBAPIError, match="row-level security"):
        with role_engines["wf_app"].begin() as conn:
            conn.execute(
                text("INSERT INTO task_types (tenant_id, name) VALUES (:t, 'x')"), {"t": acme.id}
            )
