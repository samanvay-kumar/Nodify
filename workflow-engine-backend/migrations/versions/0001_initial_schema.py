"""Initial schema: tables, forced RLS, role-targeted policies, grants and claim_next_run().

Revision ID: 0001
Revises:
Create Date: 2026-12-19

Runs as wf_owner, which owns everything created here. No role has BYPASSRLS: cross-tenant
access exists only through the role-targeted policies below (ARCHITECTURE §4).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_SCOPED_TABLES = (
    "users",
    "task_types",
    "workflows",
    "workflow_versions",
    "workflow_runs",
    "node_runs",
    "tasks",
    "notifications",
    "audit_logs",
    "files",
    "ai_sessions",
    "rate_counters",
)
SCOPE = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def _id() -> sa.Column:
    return sa.Column("id", sa.Uuid(), nullable=False, server_default=sa.text("gen_random_uuid()"))


def _tenant_id() -> sa.Column:
    return sa.Column("tenant_id", sa.Uuid(), nullable=False)


def _timestamp(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )


def _jsonb(name: str, default: str) -> sa.Column:
    return sa.Column(name, JSONB(), nullable=False, server_default=sa.text(f"'{default}'::jsonb"))


def _tenant_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id"], ["tenants.id"], name=f"fk_{table}_tenant", ondelete="CASCADE"
    )


def _users_fk(table: str, column: str, name: str, ondelete: str | None = None):
    return sa.ForeignKeyConstraint(
        ["tenant_id", column], ["users.tenant_id", "users.id"], name=name, ondelete=ondelete
    )


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    _create_tables()
    _enable_rls()
    _grant_privileges()
    _create_claim_function()


def _create_tables() -> None:
    op.create_table(
        "tenants",
        _id(),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column("timezone", sa.Text(), nullable=False, server_default="UTC"),
        sa.Column("signing_secret", sa.Text(), nullable=False),
        sa.Column("rate_limit_per_min", sa.Integer(), nullable=False, server_default="60"),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_tenants"),
        sa.CheckConstraint(_one_of("status", ("active", "suspended")), name="ck_tenants_status"),
        sa.CheckConstraint("rate_limit_per_min > 0", name="ck_tenants_rate_limit"),
    )
    op.create_table(
        "platform_admins",
        _id(),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_platform_admins"),
        sa.UniqueConstraint("email", name="uq_platform_admins_email"),
        sa.CheckConstraint(
            "email = lower(btrim(email))", name="ck_platform_admins_email_normalised"
        ),
    )
    op.create_table(
        "users",
        _id(),
        _tenant_id(),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        _tenant_fk("users"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_users_tenant_id_id"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.CheckConstraint("email = lower(btrim(email))", name="ck_users_email_normalised"),
        sa.CheckConstraint(_one_of("role", ("admin", "member")), name="ck_users_role"),
    )
    op.create_table(
        "task_types",
        _id(),
        _tenant_id(),
        sa.Column("name", sa.Text(), nullable=False),
        _jsonb("fields", "[]"),
        sa.PrimaryKeyConstraint("id", name="pk_task_types"),
        _tenant_fk("task_types"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_task_types_tenant_id_id"),
    )
    op.create_table(
        "workflows",
        _id(),
        _tenant_id(),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column("hook_token", sa.Text(), nullable=False),
        _jsonb("draft_graph", "{}"),
        sa.Column("live_version_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_workflows"),
        _tenant_fk("workflows"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_workflows_tenant_id_id"),
        sa.UniqueConstraint("hook_token", name="uq_workflows_hook_token"),
        sa.CheckConstraint(_one_of("status", ("active", "archived")), name="ck_workflows_status"),
        _users_fk("workflows", "created_by", "fk_workflows_created_by"),
    )
    op.create_table(
        "workflow_versions",
        _id(),
        _tenant_id(),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        _jsonb("graph", "{}"),
        sa.Column("published_by", sa.Uuid(), nullable=False),
        _timestamp("published_at"),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_versions"),
        _tenant_fk("workflow_versions"),
        sa.UniqueConstraint(
            "tenant_id", "workflow_id", "id", name="uq_workflow_versions_tenant_id_workflow_id_id"
        ),
        sa.UniqueConstraint("workflow_id", "version_no", name="uq_workflow_versions_version_no"),
        sa.CheckConstraint("version_no > 0", name="ck_workflow_versions_version_no"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflows.tenant_id", "workflows.id"],
            name="fk_workflow_versions_workflow",
            ondelete="CASCADE",
        ),
        _users_fk("workflow_versions", "published_by", "fk_workflow_versions_published_by"),
    )
    op.create_foreign_key(
        "fk_workflows_live_version",
        "workflows",
        "workflow_versions",
        ["tenant_id", "id", "live_version_id"],
        ["tenant_id", "workflow_id", "id"],
    )
    op.create_table(
        "workflow_runs",
        _id(),
        _tenant_id(),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("payload_hash", sa.Text(), nullable=False),
        _jsonb("input_payload", "{}"),
        _jsonb("context", "{}"),
        sa.Column("current_node_id", sa.Text(), nullable=False),
        sa.Column("output", JSONB(), nullable=True),
        sa.Column("error", JSONB(), nullable=True),
        sa.Column("poll_token_hash", sa.Text(), nullable=False),
        _timestamp("next_attempt_at"),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_token", sa.Uuid(), nullable=True),
        _timestamp("created_at"),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_runs"),
        _tenant_fk("workflow_runs"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_workflow_runs_tenant_id_id"),
        sa.CheckConstraint(
            _one_of("status", ("queued", "running", "paused", "success", "failed")),
            name="ck_workflow_runs_status",
        ),
        sa.CheckConstraint(_one_of("mode", ("sync", "async")), name="ck_workflow_runs_mode"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflows.tenant_id", "workflows.id"],
            name="fk_workflow_runs_workflow",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "workflow_id", "version_id"],
            [
                "workflow_versions.tenant_id",
                "workflow_versions.workflow_id",
                "workflow_versions.id",
            ],
            name="fk_workflow_runs_version",
        ),
    )
    op.create_index(
        "ix_workflow_runs_history",
        "workflow_runs",
        ["tenant_id", "workflow_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "uq_workflow_runs_idempotency_key",
        "workflow_runs",
        ["tenant_id", "workflow_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "ix_workflow_runs_queued",
        "workflow_runs",
        ["next_attempt_at"],
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.create_index(
        "ix_workflow_runs_lease",
        "workflow_runs",
        ["locked_until"],
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_table(
        "node_runs",
        _id(),
        _tenant_id(),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("node_id", sa.Text(), nullable=False),
        sa.Column("node_type", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        _jsonb("input", "{}"),
        sa.Column("output", JSONB(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", JSONB(), nullable=True),
        _timestamp("started_at"),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_node_runs"),
        _tenant_fk("node_runs"),
        sa.CheckConstraint(
            _one_of("status", ("running", "success", "failed", "waiting")),
            name="ck_node_runs_status",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["workflow_runs.tenant_id", "workflow_runs.id"],
            name="fk_node_runs_run",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_node_runs_run_seq", "node_runs", ["tenant_id", "run_id", "seq"])
    op.create_table(
        "tasks",
        _id(),
        _tenant_id(),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("node_id", sa.Text(), nullable=False),
        sa.Column("task_type_id", sa.Uuid(), nullable=False),
        sa.Column("assignee_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="open"),
        _jsonb("form_schema", "[]"),
        sa.Column("form_data", JSONB(), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        _timestamp("created_at"),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_tasks"),
        _tenant_fk("tasks"),
        sa.CheckConstraint(
            _one_of("status", ("open", "completed", "rejected")), name="ck_tasks_status"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["workflow_runs.tenant_id", "workflow_runs.id"],
            name="fk_tasks_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "task_type_id"],
            ["task_types.tenant_id", "task_types.id"],
            name="fk_tasks_task_type",
        ),
        _users_fk("tasks", "assignee_id", "fk_tasks_assignee"),
        _users_fk("tasks", "decided_by", "fk_tasks_decided_by"),
    )
    op.create_index("ix_tasks_inbox", "tasks", ["tenant_id", "assignee_id", "status"])
    op.create_table(
        "notifications",
        _id(),
        _tenant_id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("link", sa.Text(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_notifications"),
        _tenant_fk("notifications"),
        _users_fk("notifications", "user_id", "fk_notifications_user", ondelete="CASCADE"),
    )
    op.create_table(
        "audit_logs",
        _id(),
        _tenant_id(),
        sa.Column("actor_type", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("entity", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column("changes", JSONB(), nullable=True),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
        _tenant_fk("audit_logs"),
        sa.CheckConstraint(
            _one_of("actor_type", ("user", "platform_admin", "trigger", "worker")),
            name="ck_audit_logs_actor_type",
        ),
        sa.CheckConstraint(
            _one_of("action", ("create", "update", "delete")), name="ck_audit_logs_action"
        ),
    )
    op.create_index("ix_audit_logs_recent", "audit_logs", ["tenant_id", sa.text("created_at DESC")])
    op.create_index("ix_audit_logs_entity", "audit_logs", ["tenant_id", "entity", "entity_id"])
    op.create_table(
        "files",
        _id(),
        _tenant_id(),
        sa.Column("uploaded_by", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_files"),
        _tenant_fk("files"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_files_tenant_id_id"),
        _users_fk("files", "uploaded_by", "fk_files_uploaded_by"),
    )
    op.create_table(
        "ai_sessions",
        _id(),
        _tenant_id(),
        sa.Column("workflow_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        _jsonb("messages", "[]"),
        sa.Column("last_proposal", JSONB(), nullable=True),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_ai_sessions"),
        _tenant_fk("ai_sessions"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflows.tenant_id", "workflows.id"],
            name="fk_ai_sessions_workflow",
            ondelete="CASCADE",
        ),
        _users_fk("ai_sessions", "created_by", "fk_ai_sessions_created_by"),
    )
    op.create_table(
        "rate_counters",
        _tenant_id(),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
        sa.PrimaryKeyConstraint("tenant_id", "window_start", name="pk_rate_counters"),
        _tenant_fk("rate_counters"),
    )


def _enable_rls() -> None:
    # FORCE makes the policies apply to wf_owner too, so the table owner is not a bypass.
    for table in ("tenants", *TENANT_SCOPED_TABLES):
        column = "id" if table == "tenants" else "tenant_id"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING ({column} = {SCOPE}) WITH CHECK ({column} = {SCOPE})"
        )

    # Permissive policies are OR-ed with tenant_isolation, so these widen access for one role
    # and one command only. There is deliberately no DELETE policy for either role.
    for table, command, role in (
        ("tenants", "SELECT", "wf_platform"),
        ("tenants", "INSERT", "wf_platform"),
        ("tenants", "UPDATE", "wf_platform"),
        ("users", "SELECT", "wf_platform"),
        ("users", "INSERT", "wf_platform"),
        ("audit_logs", "INSERT", "wf_platform"),
        ("tenants", "SELECT", "wf_owner"),
        ("workflow_runs", "SELECT", "wf_owner"),
        ("workflow_runs", "UPDATE", "wf_owner"),
    ):
        using = "" if command == "INSERT" else " USING (true)"
        check = " WITH CHECK (true)" if command in ("INSERT", "UPDATE") else ""
        op.execute(
            f"CREATE POLICY {role}_{command.lower()} ON {table} "
            f"FOR {command} TO {role}{using}{check}"
        )


def _grant_privileges() -> None:
    for role in ("wf_app", "wf_worker"):
        for table in TENANT_SCOPED_TABLES:
            privileges = (
                "SELECT, INSERT" if table == "audit_logs" else "SELECT, INSERT, UPDATE, DELETE"
            )
            op.execute(f"GRANT {privileges} ON {table} TO {role}")
        # No INSERT: only the platform creates tenants. DELETE is for the tenant-deletion step.
        op.execute(f"GRANT SELECT, UPDATE, DELETE ON tenants TO {role}")
    op.execute("GRANT SELECT, INSERT, UPDATE ON tenants TO wf_platform")
    op.execute("GRANT SELECT, INSERT ON users TO wf_platform")
    op.execute("GRANT INSERT ON audit_logs TO wf_platform")
    op.execute("GRANT SELECT ON platform_admins TO wf_platform")


def _create_claim_function() -> None:
    # SECURITY DEFINER runs as the owner (wf_owner), so it sees every tenant's runs through the
    # wf_owner_* policies above and nothing else. The search_path is pinned against hijacking.
    op.execute(
        """
        CREATE FUNCTION public.claim_next_run(lease_seconds int)
        RETURNS TABLE (run_id uuid, tenant_id uuid, lease_token uuid)
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
          UPDATE public.workflow_runs r
             SET status = 'running',
                 locked_until = now() + make_interval(secs => lease_seconds),
                 lease_token = gen_random_uuid()
           WHERE r.id = (
             SELECT wr.id FROM public.workflow_runs wr
               JOIN public.tenants t ON t.id = wr.tenant_id AND t.status = 'active'
              WHERE (wr.status = 'queued'  AND wr.next_attempt_at <= now())
                 OR (wr.status = 'running' AND wr.locked_until   <  now())
              ORDER BY wr.next_attempt_at
              FOR UPDATE OF wr SKIP LOCKED
              LIMIT 1)
          RETURNING r.id, r.tenant_id, r.lease_token;
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION public.claim_next_run(int) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.claim_next_run(int) TO wf_worker")


def downgrade() -> None:
    op.execute("DROP FUNCTION public.claim_next_run(int)")
    op.drop_constraint("fk_workflows_live_version", "workflows", type_="foreignkey")
    for table in (
        "rate_counters",
        "ai_sessions",
        "files",
        "audit_logs",
        "notifications",
        "tasks",
        "node_runs",
        "workflow_runs",
        "workflow_versions",
        "workflows",
        "task_types",
        "users",
        "platform_admins",
        "tenants",
    ):
        op.drop_table(table)
