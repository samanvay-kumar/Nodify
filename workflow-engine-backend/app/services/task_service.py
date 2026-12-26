"""Human tasks: inbox, decisions, reassignment and the notifications they raise (ARCHITECTURE §7).

A decision closes the task, records the node output and either queues the successor or
finishes the run, all in one transaction. The task row is locked first, so a repeated or
concurrent decision finds the task closed and gets 409 instead of advancing the run twice.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.logging import log_event
from app.engine.graph import parse_graph
from app.engine.handlers.task import Decision, task_output
from app.engine.templates import with_node_output
from app.engine.traversal import RunOutcome, after_decision, next_node
from app.models import (
    File,
    NodeRun,
    Notification,
    Task,
    User,
    Workflow,
    WorkflowRun,
    WorkflowVersion,
)
from app.schemas.common import ErrorDetail
from app.services.task_forms import FormLookups, validate_form

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TaskRow:
    """A task with what the inbox shows beside it: its assignee and its workflow."""

    task: Task
    assignee: User
    workflow_id: uuid.UUID
    workflow_name: str


@dataclass(frozen=True)
class Outcome:
    """Where a decision leads in the run's pinned version: a step's label, or None for the end."""

    decision: Decision
    next_step: str | None


def _rows() -> Select[Any]:
    # One query for the whole inbox: the assignee and workflow come from joins, not per task.
    return (
        select(Task, User, Workflow.id, Workflow.name)
        .join(User, User.id == Task.assignee_id)
        .join(WorkflowRun, WorkflowRun.id == Task.run_id)
        .join(Workflow, Workflow.id == WorkflowRun.workflow_id)
    )


def list_tasks(session: Session, user: User, *, mine: bool, status: str | None) -> list[TaskRow]:
    if not mine and user.role != "admin":
        raise AppError(403, "forbidden", "Only organisation admins can see everyone's tasks")
    statement = _rows()
    if mine:
        statement = statement.where(Task.assignee_id == user.id)
    if status:
        statement = statement.where(Task.status == status)
    rows = session.execute(statement.order_by(Task.created_at.desc())).tuples()
    return [TaskRow(*row) for row in rows]


def needs_reassignment(session: Session) -> list[TaskRow]:
    """Open tasks whose assignee was deactivated; their runs wait until an admin reassigns."""
    statement = (
        _rows().where(Task.status == "open", User.is_active.is_(False)).order_by(Task.created_at)
    )
    return [TaskRow(*row) for row in session.execute(statement).tuples()]


def get_task(session: Session, user: User, task_id: uuid.UUID) -> TaskRow:
    row = session.execute(_rows().where(Task.id == task_id)).tuples().first()
    if row is None:
        raise AppError(404, "not_found", "Task not found")
    found = TaskRow(*row)
    if found.task.assignee_id != user.id and user.role != "admin":
        raise AppError(403, "forbidden", "This task is assigned to someone else")
    return found


def outcomes(session: Session, task: Task) -> list[Outcome]:
    """Read from the version the run is pinned to, so the reviewer sees the real branches."""
    graph = parse_graph(
        session.execute(
            select(WorkflowVersion.graph)
            .join(WorkflowRun, WorkflowRun.version_id == WorkflowVersion.id)
            .where(WorkflowRun.id == task.run_id)
        ).scalar_one()
    )
    found = []
    for decision in ("complete", "reject"):
        target = graph.node(next_node(graph, task.node_id, decision) or "")
        found.append(Outcome(decision, (target.label or target.id) if target else None))
    return found


def decided_by_name(session: Session, task: Task) -> str | None:
    return session.get(User, task.decided_by).name if task.decided_by else None


def complete_task(
    session: Session,
    user: User,
    task_id: uuid.UUID,
    decision: Decision,
    fields: dict,
) -> tuple[Task, WorkflowRun]:
    task = _lock(session, select(Task).where(Task.id == task_id))
    if task is None:
        raise AppError(404, "not_found", "Task not found")
    if task.assignee_id != user.id:
        raise AppError(403, "not_assignee", "Only the assignee can decide this task")
    if task.status != "open":
        raise AppError(409, "task_closed", f"This task is already {task.status}")
    cleaned = validate_form(
        task.form_schema, fields, _lookups(session), enforce_required=decision == "complete"
    )

    run = _lock(session, select(WorkflowRun).where(WorkflowRun.id == task.run_id))
    if run is None or run.status != "paused" or run.current_node_id != task.node_id:
        raise AppError(409, "run_not_waiting", "The run is not waiting for this task")
    version = session.get(WorkflowVersion, run.version_id)
    if version is None:
        raise RuntimeError("run's version is missing; the foreign key should prevent this")
    transition = after_decision(parse_graph(version.graph), task.node_id, decision)

    now: datetime = session.execute(select(func.now())).scalar_one()
    output = task_output(decision, cleaned, user.id)
    task.status = "completed" if decision == "complete" else "rejected"
    task.form_data = cleaned
    task.decided_by = user.id
    task.decided_at = now

    waiting = session.scalar(
        select(NodeRun)
        .where(
            NodeRun.run_id == run.id,
            NodeRun.node_id == task.node_id,
            NodeRun.status == "waiting",
        )
        .order_by(NodeRun.seq.desc())
        .limit(1)
    )
    if waiting is not None:
        waiting.status = "success"
        waiting.output = output
        waiting.finished_at = now

    # The run stays on its pinned version: only the next node changes.
    run.context = with_node_output(run.context, task.node_id, output)
    if transition.outcome is RunOutcome.CONTINUE:
        run.status = "queued"
        run.current_node_id = transition.node_id
        run.next_attempt_at = now
    else:
        run.status = "success"
        run.output = output
        run.finished_at = now
    session.commit()

    fields_logged = {
        "tenant_id": task.tenant_id,
        "run_id": run.id,
        "task_id": task.id,
        "node_id": task.node_id,
        "branch": decision,
    }
    if run.status == "queued":
        log_event(
            logger, logging.INFO, "run.resumed", **fields_logged, next_node_id=run.current_node_id
        )
    else:
        log_event(logger, logging.INFO, "run.succeeded", **fields_logged)
    return task, run


def reassign_task(
    session: Session, admin: User, task_id: uuid.UUID, assignee_id: uuid.UUID
) -> TaskRow:
    task = _lock(session, select(Task).where(Task.id == task_id))
    if task is None:
        raise AppError(404, "not_found", "Task not found")
    if task.status != "open":
        raise AppError(409, "task_closed", f"This task is already {task.status}")
    assignee = session.get(User, assignee_id)
    if assignee is None or not assignee.is_active:
        raise AppError(
            422,
            "validation_error",
            "Choose an active user in this organisation",
            [ErrorDetail(field="assignee_id", message="not an active user")],
        )
    task.assignee_id = assignee.id
    session.add(
        Notification(
            tenant_id=task.tenant_id,
            user_id=assignee.id,
            message=f"Task reassigned to you: {task.title}",
            link=f"/tasks/{task.id}",
        )
    )
    session.commit()
    log_event(
        logger,
        logging.INFO,
        "task.reassigned",
        tenant_id=task.tenant_id,
        task_id=task.id,
        run_id=task.run_id,
        assignee_id=assignee.id,
        actor_id=admin.id,
    )
    return get_task(session, admin, task.id)


def _lock(session: Session, statement: Select[Any]) -> Any:
    """The row, locked until commit and re-read even if this session already loaded it."""
    return session.scalar(statement.with_for_update().execution_options(populate_existing=True))


def _lookups(session: Session) -> FormLookups:
    return FormLookups(
        file_exists=lambda file_id: session.get(File, file_id) is not None,
        user_is_active=lambda user_id: bool(
            session.scalar(select(User.is_active).where(User.id == user_id))
        ),
    )


# --- Notifications -----------------------------------------------------------------------


NOTIFICATION_LIMIT = 50


def list_notifications(session: Session, user_id: uuid.UUID) -> tuple[list[Notification], int]:
    items = session.scalars(
        select(Notification)
        .where(Notification.user_id == user_id)
        .order_by(Notification.created_at.desc())
        .limit(NOTIFICATION_LIMIT)
    )
    unread = session.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
    )
    return list(items), unread or 0


def mark_notification_read(
    session: Session, user_id: uuid.UUID, notification_id: uuid.UUID
) -> Notification:
    notification = session.scalar(
        select(Notification).where(
            Notification.id == notification_id, Notification.user_id == user_id
        )
    )
    if notification is None:
        raise AppError(404, "not_found", "Notification not found")
    if notification.read_at is None:
        notification.read_at = datetime.now(UTC)
        session.commit()
    return notification
