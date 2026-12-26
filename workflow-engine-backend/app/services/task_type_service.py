"""Task types: the per-tenant form definitions that task nodes reference."""

import uuid
from typing import Any

from sqlalchemy import cast, func, select
from sqlalchemy.orm import Session
from sqlalchemy.types import Text

from app.core.errors import AppError
from app.models import Task, TaskType, Workflow, WorkflowVersion


def list_task_types(session: Session) -> list[TaskType]:
    return list(session.scalars(select(TaskType).order_by(TaskType.name)))


def get_task_type(session: Session, task_type_id: uuid.UUID) -> TaskType:
    task_type = session.get(TaskType, task_type_id)
    if task_type is None:
        raise AppError(404, "not_found", "Task type not found")
    return task_type


def create_task_type(
    session: Session, tenant_id: uuid.UUID, name: str, fields: list[dict[str, Any]]
) -> TaskType:
    task_type = TaskType(tenant_id=tenant_id, name=name.strip(), fields=fields)
    session.add(task_type)
    session.commit()
    return task_type


def update_task_type(
    session: Session,
    task_type_id: uuid.UUID,
    *,
    name: str | None,
    fields: list[dict[str, Any]] | None,
) -> TaskType:
    """Open tasks keep their own form snapshot, so editing fields never breaks them."""
    task_type = get_task_type(session, task_type_id)
    if name is not None:
        task_type.name = name.strip()
    if fields is not None:
        task_type.fields = fields
    session.commit()
    return task_type


def delete_task_type(session: Session, task_type_id: uuid.UUID) -> None:
    task_type = get_task_type(session, task_type_id)
    used_by_tasks = session.scalar(
        select(func.count()).select_from(Task).where(Task.task_type_id == task_type.id)
    )
    # Graphs reference task types by id inside JSON, which no foreign key can see.
    used_by_live = session.scalar(
        select(func.count())
        .select_from(WorkflowVersion)
        .join(Workflow, Workflow.live_version_id == WorkflowVersion.id)
        .where(cast(WorkflowVersion.graph, Text).contains(str(task_type.id)))
    )
    if used_by_tasks or used_by_live:
        raise AppError(
            409,
            "task_type_in_use",
            "This task type is used by tasks or a published workflow",
        )
    session.delete(task_type)
    session.commit()
