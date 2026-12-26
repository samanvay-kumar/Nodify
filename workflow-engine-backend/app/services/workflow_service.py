"""Workflow authoring (drafts, validation, publishing, rollback) and run history (§7, §10).

Drafts may be saved incomplete; publishing runs the same ``validate_graph`` as the AI path and
freezes the graph in a new immutable version. Publishing and rollback only move the live
pointer, so runs already started stay on their own version.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.logging import log_event
from app.engine.graph import GraphIssue, TenantCatalogue, validate_graph
from app.models import (
    AuditLog,
    NodeRun,
    Task,
    TaskType,
    Tenant,
    User,
    Workflow,
    WorkflowRun,
    WorkflowVersion,
)
from app.schemas.common import ErrorDetail

logger = logging.getLogger(__name__)

ACTIVE_RUN_STATUSES = ("queued", "running", "paused")


def new_draft() -> dict[str, Any]:
    trigger = {
        "id": "trigger",
        "type": "trigger",
        "label": "Trigger",
        "position": {"x": 0, "y": 0},
        "config": {},
    }
    return {"nodes": [trigger], "edges": []}


def hook_path(workflow: Workflow) -> str:
    return f"/hooks/{workflow.tenant_id}/{workflow.hook_token}"


def tenant_catalogue(session: Session) -> TenantCatalogue:
    """What graphs in this tenant may reference, read under the session's RLS scope."""
    task_type_ids = frozenset(session.scalars(select(TaskType.id)))
    users = {
        user_id: active for user_id, active in session.execute(select(User.id, User.is_active))
    }
    return TenantCatalogue(task_type_ids=task_type_ids, users=users)


@dataclass(frozen=True)
class RunCounts:
    total: int = 0
    success: int = 0
    failed: int = 0
    paused: int = 0
    active: int = 0  # queued or running


@dataclass(frozen=True)
class LastRun:
    id: uuid.UUID
    status: str
    created_at: datetime


@dataclass(frozen=True)
class WorkflowStats:
    runs: RunCounts = field(default_factory=RunCounts)
    last_run: LastRun | None = None


def _count_columns() -> list[Any]:
    def by(*statuses: str) -> Any:
        return func.count().filter(WorkflowRun.status.in_(statuses))

    return [
        func.count(),
        by("success"),
        by("failed"),
        by("paused"),
        by("queued", "running"),
    ]


def workflow_stats(session: Session) -> dict[uuid.UUID, WorkflowStats]:
    """Run counts and the latest run of every workflow, aggregated by PostgreSQL in two queries."""
    counts = {
        row[0]: RunCounts(*row[1:])
        for row in session.execute(
            select(WorkflowRun.workflow_id, *_count_columns()).group_by(WorkflowRun.workflow_id)
        )
    }
    latest = session.execute(
        select(WorkflowRun.workflow_id, WorkflowRun.id, WorkflowRun.status, WorkflowRun.created_at)
        .distinct(WorkflowRun.workflow_id)
        .order_by(WorkflowRun.workflow_id, WorkflowRun.created_at.desc())
    )
    last = {row[0]: LastRun(row[1], row[2], row[3]) for row in latest}
    return {wid: WorkflowStats(counts[wid], last.get(wid)) for wid in counts}


def list_workflows(session: Session) -> list[tuple[Workflow, int | None]]:
    rows = session.execute(
        select(Workflow, WorkflowVersion.version_no)
        .outerjoin(WorkflowVersion, WorkflowVersion.id == Workflow.live_version_id)
        .order_by(Workflow.name)
    ).tuples()
    return list(rows)


def get_workflow(session: Session, workflow_id: uuid.UUID, *, for_update: bool = False) -> Workflow:
    statement = select(Workflow).where(Workflow.id == workflow_id)
    if for_update:
        statement = statement.with_for_update()
    workflow = session.scalar(statement)
    if workflow is None:
        raise AppError(404, "not_found", "Workflow not found")
    return workflow


def live_version_no(session: Session, workflow: Workflow) -> int | None:
    if workflow.live_version_id is None:
        return None
    return session.scalar(
        select(WorkflowVersion.version_no).where(WorkflowVersion.id == workflow.live_version_id)
    )


def add_workflow(session: Session, user: User, name: str, draft: dict[str, Any]) -> Workflow:
    """Adds an unpublished workflow to the caller's transaction (flushed, not committed)."""
    workflow = Workflow(
        tenant_id=user.tenant_id, name=name.strip(), created_by=user.id, draft_graph=draft
    )
    session.add(workflow)
    session.flush()
    return workflow


def create_workflow(
    session: Session, user: User, name: str, draft: dict[str, Any] | None = None
) -> Workflow:
    workflow = add_workflow(session, user, name, draft if draft is not None else new_draft())
    session.commit()
    return workflow


def rename_workflow(session: Session, workflow_id: uuid.UUID, name: str) -> Workflow:
    workflow = get_workflow(session, workflow_id)
    workflow.name = name.strip()
    workflow.updated_at = datetime.now(UTC)
    session.commit()
    return workflow


def duplicate_workflow(session: Session, user: User, workflow_id: uuid.UUID) -> Workflow:
    """A new workflow with the source's draft, no versions and its own hook token."""
    source = get_workflow(session, workflow_id)
    return create_workflow(session, user, f"Copy of {source.name}", dict(source.draft_graph))


def archive_workflow(session: Session, workflow_id: uuid.UUID) -> Workflow:
    """New triggers get 423; queued and paused runs still finish."""
    workflow = get_workflow(session, workflow_id)
    workflow.status = "archived"
    workflow.updated_at = datetime.now(UTC)
    session.commit()
    return workflow


def restore_workflow(session: Session, workflow_id: uuid.UUID) -> Workflow:
    """Accept triggers again, on the live version it had; an unpublished workflow stays so."""
    workflow = get_workflow(session, workflow_id, for_update=True)
    if workflow.status == "active":
        return workflow
    workflow.status = "active"
    workflow.updated_at = datetime.now(UTC)
    session.commit()
    log_event(
        logger,
        logging.INFO,
        "workflow.restored",
        tenant_id=workflow.tenant_id,
        workflow_id=workflow.id,
        version_id=workflow.live_version_id,
    )
    return workflow


def delete_workflow(session: Session, workflow_id: uuid.UUID) -> None:
    """Refused while a run is queued, running or paused; otherwise cascades to its history."""
    workflow = get_workflow(session, workflow_id, for_update=True)
    active = session.scalar(
        select(func.count())
        .select_from(WorkflowRun)
        .where(WorkflowRun.workflow_id == workflow.id, WorkflowRun.status.in_(ACTIVE_RUN_STATUSES))
    )
    if active:
        raise AppError(409, "workflow_busy", f"{active} run(s) are still queued, running or paused")
    session.delete(workflow)
    session.commit()
    log_event(
        logger,
        logging.INFO,
        "workflow.deleted",
        tenant_id=workflow.tenant_id,
        workflow_id=workflow.id,
    )


def save_draft(
    session: Session, workflow_id: uuid.UUID, graph: dict[str, Any]
) -> tuple[Workflow, list[GraphIssue]]:
    """Saved even when invalid; the issues tell the builder what still blocks publishing."""
    workflow = get_workflow(session, workflow_id)
    workflow.draft_graph = graph
    workflow.updated_at = datetime.now(UTC)
    session.commit()
    return workflow, validate_graph(graph, tenant_catalogue(session))


def validate_draft(session: Session, workflow_id: uuid.UUID) -> list[GraphIssue]:
    workflow = get_workflow(session, workflow_id)
    return validate_graph(workflow.draft_graph, tenant_catalogue(session))


def publish(session: Session, user: User, workflow_id: uuid.UUID) -> WorkflowVersion:
    # The row lock serialises concurrent publishes, so version numbers never collide.
    workflow = get_workflow(session, workflow_id, for_update=True)
    issues = validate_graph(workflow.draft_graph, tenant_catalogue(session))
    if issues:
        raise AppError(
            422,
            "invalid_graph",
            "The draft cannot be published until these problems are fixed",
            [ErrorDetail(field=issue.field, message=issue.message) for issue in issues],
        )
    latest = session.scalar(
        select(func.max(WorkflowVersion.version_no)).where(
            WorkflowVersion.workflow_id == workflow.id
        )
    )
    version = WorkflowVersion(
        tenant_id=workflow.tenant_id,
        workflow_id=workflow.id,
        version_no=(latest or 0) + 1,
        graph=workflow.draft_graph,
        published_by=user.id,
    )
    session.add(version)
    session.flush()
    workflow.live_version_id = version.id
    workflow.updated_at = datetime.now(UTC)
    session.commit()
    log_event(
        logger,
        logging.INFO,
        "workflow.published",
        tenant_id=workflow.tenant_id,
        workflow_id=workflow.id,
        version_id=version.id,
        version_no=version.version_no,
    )
    return version


def list_versions(
    session: Session, workflow_id: uuid.UUID
) -> tuple[Workflow, list[WorkflowVersion]]:
    workflow = get_workflow(session, workflow_id)
    versions = session.scalars(
        select(WorkflowVersion)
        .where(WorkflowVersion.workflow_id == workflow.id)
        .order_by(WorkflowVersion.version_no.desc())
    )
    return workflow, list(versions)


def rollback(session: Session, workflow_id: uuid.UUID, version_id: uuid.UUID) -> WorkflowVersion:
    workflow = get_workflow(session, workflow_id, for_update=True)
    version = session.scalar(
        select(WorkflowVersion).where(
            WorkflowVersion.id == version_id, WorkflowVersion.workflow_id == workflow.id
        )
    )
    if version is None:
        raise AppError(404, "not_found", "Version not found for this workflow")
    workflow.live_version_id = version.id
    workflow.updated_at = datetime.now(UTC)
    session.commit()
    log_event(
        logger,
        logging.INFO,
        "workflow.rolled_back",
        tenant_id=workflow.tenant_id,
        workflow_id=workflow.id,
        version_id=version.id,
        version_no=version.version_no,
    )
    return version


# --- Run history -------------------------------------------------------------------------


RUN_PAGE_SIZE = 20


def _run_source() -> Any:
    """How a run started, from its creation audit entry: a signed-in user or an HTTP trigger."""
    return (
        select(AuditLog.actor_type)
        .where(
            AuditLog.entity == "workflow_run",
            AuditLog.action == "create",
            AuditLog.entity_id == WorkflowRun.id,
        )
        .limit(1)
        .scalar_subquery()
    )


def run_source(actor_type: str | None) -> str | None:
    return {"user": "manual", "trigger": "http"}.get(actor_type or "")


def list_runs(
    session: Session, workflow_id: uuid.UUID, status: str | None, page: int
) -> tuple[list[tuple[WorkflowRun, int, str | None]], int]:
    get_workflow(session, workflow_id)
    filters = [WorkflowRun.workflow_id == workflow_id]
    if status:
        filters.append(WorkflowRun.status == status)
    total = session.scalar(select(func.count()).select_from(WorkflowRun).where(*filters)) or 0
    rows = session.execute(
        select(WorkflowRun, WorkflowVersion.version_no, _run_source())
        .join(WorkflowVersion, WorkflowVersion.id == WorkflowRun.version_id)
        .where(*filters)
        .order_by(WorkflowRun.created_at.desc())
        .limit(RUN_PAGE_SIZE)
        .offset((page - 1) * RUN_PAGE_SIZE)
    ).tuples()
    return [(run, version_no, run_source(actor)) for run, version_no, actor in rows], total


def get_run(
    session: Session, run_id: uuid.UUID
) -> tuple[WorkflowRun, int, str | None, list[NodeRun]]:
    row = session.execute(
        select(WorkflowRun, WorkflowVersion.version_no, _run_source())
        .join(WorkflowVersion, WorkflowVersion.id == WorkflowRun.version_id)
        .where(WorkflowRun.id == run_id)
    ).first()
    if row is None:
        raise AppError(404, "not_found", "Run not found")
    run, version_no, actor_type = row
    steps = session.scalars(select(NodeRun).where(NodeRun.run_id == run.id).order_by(NodeRun.seq))
    return run, version_no, run_source(actor_type), list(steps)


# --- Organisation overview -----------------------------------------------------------------


ACTIVITY_DAYS = 7
RECENT_RUNS = 8


@dataclass(frozen=True)
class DayActivity:
    day: date
    success: int
    failed: int
    other: int


@dataclass(frozen=True)
class RecentRun:
    id: uuid.UUID
    workflow_id: uuid.UUID
    workflow_name: str
    status: str
    version_no: int
    created_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True)
class Overview:
    workflows_total: int
    workflows_published: int
    workflows_archived: int
    runs: RunCounts
    open_tasks: int
    tasks_needing_reassignment: int
    activity: list[DayActivity]
    recent_runs: list[RecentRun]


def overview(session: Session, tenant: Tenant) -> Overview:
    """Totals for the admin landing page. Every number is a database aggregate under RLS."""
    workflows = session.execute(
        select(
            func.count(),
            func.count().filter(Workflow.live_version_id.is_not(None)),
            func.count().filter(Workflow.status == "archived"),
        ).select_from(Workflow)
    ).one()
    runs = RunCounts(*session.execute(select(*_count_columns()).select_from(WorkflowRun)).one())
    open_tasks, orphaned = session.execute(
        select(
            func.count().filter(Task.status == "open"),
            func.count().filter(Task.status == "open", User.is_active.is_(False)),
        )
        .select_from(Task)
        .join(User, User.id == Task.assignee_id)
    ).one()

    # Days are counted in the organisation's own time zone (§4 tenant settings).
    local_day = cast(func.timezone(tenant.timezone, WorkflowRun.created_at), Date)
    today: date = session.execute(
        select(cast(func.timezone(tenant.timezone, func.now()), Date))
    ).scalar_one()
    first = today - timedelta(days=ACTIVITY_DAYS - 1)
    per_day = {
        row[0]: row[1:]
        for row in session.execute(
            select(
                local_day,
                func.count().filter(WorkflowRun.status == "success"),
                func.count().filter(WorkflowRun.status == "failed"),
                func.count().filter(WorkflowRun.status.not_in(("success", "failed"))),
            )
            .where(local_day >= first)
            .group_by(local_day)
        )
    }
    activity = [
        DayActivity(day, *per_day.get(day, (0, 0, 0)))
        for day in (first + timedelta(days=offset) for offset in range(ACTIVITY_DAYS))
    ]

    recent = session.execute(
        select(WorkflowRun, Workflow.name, WorkflowVersion.version_no)
        .join(Workflow, Workflow.id == WorkflowRun.workflow_id)
        .join(WorkflowVersion, WorkflowVersion.id == WorkflowRun.version_id)
        .order_by(WorkflowRun.created_at.desc())
        .limit(RECENT_RUNS)
    ).tuples()
    return Overview(
        workflows_total=workflows[0],
        workflows_published=workflows[1],
        workflows_archived=workflows[2],
        runs=runs,
        open_tasks=open_tasks,
        tasks_needing_reassignment=orphaned,
        activity=activity,
        recent_runs=[
            RecentRun(
                run.id, run.workflow_id, name, run.status, no, run.created_at, run.finished_at
            )
            for run, name, no in recent
        ],
    )
