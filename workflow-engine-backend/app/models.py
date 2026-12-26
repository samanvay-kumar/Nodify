"""SQLAlchemy models for every table (ARCHITECTURE §5).

Tenant-owned parents carry UNIQUE (tenant_id, id) and children reference (tenant_id, parent_id),
because foreign-key checks bypass RLS: a composite key is what stops a row pointing at another
tenant's data. Constraint names are explicit so migrations/versions mirror them exactly.
References to users use NO ACTION (checked at the end of the statement), so one cascading
tenant delete can remove users and the rows that point at them together.
"""

import secrets
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    PrimaryKeyConstraint,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

TENANT_STATUSES = ("active", "suspended")
USER_ROLES = ("admin", "member")
WORKFLOW_STATUSES = ("active", "archived")
RUN_STATUSES = ("queued", "running", "paused", "success", "failed")
RUN_MODES = ("sync", "async")
NODE_RUN_STATUSES = ("running", "success", "failed", "waiting")
TASK_STATUSES = ("open", "completed", "rejected")
ACTOR_TYPES = ("user", "platform_admin", "trigger", "worker")
AUDIT_ACTIONS = ("create", "update", "delete")


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    # Fetch server defaults (created_at, status) with RETURNING, so API responses built after
    # the session closes can read them. AuditLog opts out: wf_platform cannot read it back.
    __mapper_args__ = {"eager_defaults": True}


def _id() -> Mapped[uuid.UUID]:
    # Generated client-side so inserts never need RETURNING: wf_platform may insert into
    # audit_logs but has no SELECT policy there, and Postgres checks RETURNING rows against it.
    return mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )


def _tenant_id() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, nullable=False)


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


def _jsonb(default: str) -> Any:
    return mapped_column(JSONB, nullable=False, server_default=text(f"'{default}'::jsonb"))


def _tenant_fk(table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["tenant_id"], ["tenants.id"], name=f"fk_{table}_tenant", ondelete="CASCADE"
    )


class Tenant(Base):
    __tablename__ = "tenants"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_tenants"),
        CheckConstraint(_one_of("status", TENANT_STATUSES), name="ck_tenants_status"),
        CheckConstraint("rate_limit_per_min > 0", name="ck_tenants_rate_limit"),
    )

    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    timezone: Mapped[str] = mapped_column(Text, nullable=False, server_default="UTC")
    signing_secret: Mapped[str] = mapped_column(
        Text, nullable=False, default=lambda: secrets.token_hex(32)
    )
    rate_limit_per_min: Mapped[int] = mapped_column(Integer, nullable=False, server_default="60")
    created_at: Mapped[datetime] = _created_at()


class PlatformAdmin(Base):
    __tablename__ = "platform_admins"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_platform_admins"),
        UniqueConstraint("email", name="uq_platform_admins_email"),
        CheckConstraint("email = lower(btrim(email))", name="ck_platform_admins_email_normalised"),
    )

    id: Mapped[uuid.UUID] = _id()
    email: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_users"),
        _tenant_fk("users"),
        UniqueConstraint("tenant_id", "id", name="uq_users_tenant_id_id"),
        # Login has no tenant input, so an email identifies one user across all tenants.
        UniqueConstraint("email", name="uq_users_email"),
        CheckConstraint("email = lower(btrim(email))", name="ck_users_email_normalised"),
        CheckConstraint(_one_of("role", USER_ROLES), name="ck_users_role"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant_id()
    email: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = _created_at()


class TaskType(Base):
    __tablename__ = "task_types"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_task_types"),
        _tenant_fk("task_types"),
        UniqueConstraint("tenant_id", "id", name="uq_task_types_tenant_id_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant_id()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    fields: Mapped[list[dict[str, Any]]] = _jsonb("[]")


class Workflow(Base):
    __tablename__ = "workflows"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_workflows"),
        _tenant_fk("workflows"),
        UniqueConstraint("tenant_id", "id", name="uq_workflows_tenant_id_id"),
        UniqueConstraint("hook_token", name="uq_workflows_hook_token"),
        CheckConstraint(_one_of("status", WORKFLOW_STATUSES), name="ck_workflows_status"),
        ForeignKeyConstraint(
            ["tenant_id", "created_by"],
            ["users.tenant_id", "users.id"],
            name="fk_workflows_created_by",
        ),
        # The live pointer must name a version of this same workflow. Added after
        # workflow_versions exists because the two tables reference each other.
        ForeignKeyConstraint(
            ["tenant_id", "id", "live_version_id"],
            [
                "workflow_versions.tenant_id",
                "workflow_versions.workflow_id",
                "workflow_versions.id",
            ],
            name="fk_workflows_live_version",
            use_alter=True,
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant_id()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    hook_token: Mapped[str] = mapped_column(
        Text, nullable=False, default=lambda: secrets.token_urlsafe(32)
    )
    draft_graph: Mapped[dict[str, Any]] = _jsonb("{}")
    live_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    updated_at: Mapped[datetime] = _created_at()


class WorkflowVersion(Base):
    __tablename__ = "workflow_versions"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_workflow_versions"),
        _tenant_fk("workflow_versions"),
        UniqueConstraint(
            "tenant_id", "workflow_id", "id", name="uq_workflow_versions_tenant_id_workflow_id_id"
        ),
        UniqueConstraint("workflow_id", "version_no", name="uq_workflow_versions_version_no"),
        CheckConstraint("version_no > 0", name="ck_workflow_versions_version_no"),
        ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflows.tenant_id", "workflows.id"],
            name="fk_workflow_versions_workflow",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "published_by"],
            ["users.tenant_id", "users.id"],
            name="fk_workflow_versions_published_by",
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant_id()
    workflow_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    graph: Mapped[dict[str, Any]] = _jsonb("{}")
    published_by: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    published_at: Mapped[datetime] = _created_at()


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_workflow_runs"),
        _tenant_fk("workflow_runs"),
        UniqueConstraint("tenant_id", "id", name="uq_workflow_runs_tenant_id_id"),
        CheckConstraint(_one_of("status", RUN_STATUSES), name="ck_workflow_runs_status"),
        CheckConstraint(_one_of("mode", RUN_MODES), name="ck_workflow_runs_mode"),
        ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflows.tenant_id", "workflows.id"],
            name="fk_workflow_runs_workflow",
            ondelete="CASCADE",
        ),
        # A run's version must belong to the run's workflow.
        ForeignKeyConstraint(
            ["tenant_id", "workflow_id", "version_id"],
            [
                "workflow_versions.tenant_id",
                "workflow_versions.workflow_id",
                "workflow_versions.id",
            ],
            name="fk_workflow_runs_version",
        ),
        Index("ix_workflow_runs_history", "tenant_id", "workflow_id", text("created_at DESC")),
        Index(
            "uq_workflow_runs_idempotency_key",
            "tenant_id",
            "workflow_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index(
            "ix_workflow_runs_queued",
            "next_attempt_at",
            postgresql_where=text("status = 'queued'"),
        ),
        Index(
            "ix_workflow_runs_lease",
            "locked_until",
            postgresql_where=text("status = 'running'"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant_id()
    workflow_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    version_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="queued")
    mode: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    payload_hash: Mapped[str] = mapped_column(Text, nullable=False)
    input_payload: Mapped[dict[str, Any]] = _jsonb("{}")
    context: Mapped[dict[str, Any]] = _jsonb("{}")
    current_node_id: Mapped[str] = mapped_column(Text, nullable=False)
    output: Mapped[Any | None] = mapped_column(JSONB)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    next_attempt_at: Mapped[datetime] = _created_at()
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = _created_at()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NodeRun(Base):
    __tablename__ = "node_runs"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_node_runs"),
        _tenant_fk("node_runs"),
        CheckConstraint(_one_of("status", NODE_RUN_STATUSES), name="ck_node_runs_status"),
        ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["workflow_runs.tenant_id", "workflow_runs.id"],
            name="fk_node_runs_run",
            ondelete="CASCADE",
        ),
        Index("ix_node_runs_run_seq", "tenant_id", "run_id", "seq"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant_id()
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    node_id: Mapped[str] = mapped_column(Text, nullable=False)
    node_type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    input: Mapped[dict[str, Any]] = _jsonb("{}")
    output: Mapped[Any | None] = mapped_column(JSONB)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    started_at: Mapped[datetime] = _created_at()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_tasks"),
        _tenant_fk("tasks"),
        CheckConstraint(_one_of("status", TASK_STATUSES), name="ck_tasks_status"),
        ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["workflow_runs.tenant_id", "workflow_runs.id"],
            name="fk_tasks_run",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "task_type_id"],
            ["task_types.tenant_id", "task_types.id"],
            name="fk_tasks_task_type",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "assignee_id"],
            ["users.tenant_id", "users.id"],
            name="fk_tasks_assignee",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "decided_by"],
            ["users.tenant_id", "users.id"],
            name="fk_tasks_decided_by",
        ),
        Index("ix_tasks_inbox", "tenant_id", "assignee_id", "status"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant_id()
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    node_id: Mapped[str] = mapped_column(Text, nullable=False)
    task_type_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    assignee_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    form_schema: Mapped[list[dict[str, Any]]] = _jsonb("[]")
    # Rendered when the task opened, like the title: what the reviewer checks and sees.
    instructions: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    context: Mapped[list[dict[str, Any]]] = _jsonb("[]")
    form_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = _created_at()
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_notifications"),
        _tenant_fk("notifications"),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_notifications_user",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant_id()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    link: Mapped[str] = mapped_column(Text, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_audit_logs"),
        _tenant_fk("audit_logs"),
        CheckConstraint(_one_of("actor_type", ACTOR_TYPES), name="ck_audit_logs_actor_type"),
        CheckConstraint(_one_of("action", AUDIT_ACTIONS), name="ck_audit_logs_action"),
        Index("ix_audit_logs_recent", "tenant_id", text("created_at DESC")),
        Index("ix_audit_logs_entity", "tenant_id", "entity", "entity_id"),
    )
    # wf_platform can insert audit rows but not read them, so never fetch server defaults back.
    __mapper_args__ = {"eager_defaults": False}

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant_id()
    actor_type: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    entity: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    changes: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created_at()


class File(Base):
    __tablename__ = "files"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_files"),
        _tenant_fk("files"),
        UniqueConstraint("tenant_id", "id", name="uq_files_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "uploaded_by"],
            ["users.tenant_id", "users.id"],
            name="fk_files_uploaded_by",
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant_id()
    uploaded_by: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class AiSession(Base):
    __tablename__ = "ai_sessions"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_ai_sessions"),
        _tenant_fk("ai_sessions"),
        ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflows.tenant_id", "workflows.id"],
            name="fk_ai_sessions_workflow",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "created_by"],
            ["users.tenant_id", "users.id"],
            name="fk_ai_sessions_created_by",
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant_id()
    workflow_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    messages: Mapped[list[dict[str, Any]]] = _jsonb("[]")
    last_proposal: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _created_at()


class RateCounter(Base):
    __tablename__ = "rate_counters"
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "window_start", name="pk_rate_counters"),
        _tenant_fk("rate_counters"),
    )

    tenant_id: Mapped[uuid.UUID] = _tenant_id()
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


# Tables with a tenant_id column: RLS is enabled, forced and scoped by tenant_isolation.
# tenants itself is scoped on id; platform_admins sits outside tenancy.
TENANT_SCOPED_TABLES = tuple(
    table.name
    for table in Base.metadata.sorted_tables
    if "tenant_id" in table.c and table.name != "tenants"
)
