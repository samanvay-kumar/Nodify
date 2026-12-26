"""Tasks and decisions, task types, notifications and attachments."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, File, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from app.api.deps import AdminContextDep, SettingsDep, TenantContextDep
from app.models import TaskType
from app.schemas.tasks import (
    FileOut,
    NotificationList,
    NotificationOut,
    ReassignRequest,
    RunRef,
    TaskContextValue,
    TaskDecision,
    TaskDecisionResult,
    TaskDetail,
    TaskOutcome,
    TaskRef,
    TaskSummary,
    TaskTypeCreate,
    TaskTypeOut,
    TaskTypeUpdate,
)
from app.services import file_service, task_service, task_type_service
from app.services.task_service import TaskRow

# --- Tasks -------------------------------------------------------------------------------


router = APIRouter(prefix="/tasks", tags=["tasks"])


def task_summary(row: TaskRow) -> TaskSummary:
    task, assignee = row.task, row.assignee
    return TaskSummary(
        id=task.id,
        title=task.title,
        status=task.status,  # type: ignore[arg-type]
        run_id=task.run_id,
        node_id=task.node_id,
        workflow_id=row.workflow_id,
        workflow_name=row.workflow_name,
        assignee_id=task.assignee_id,
        assignee_name=assignee.name,
        assignee_active=assignee.is_active,
        context=[TaskContextValue.model_validate(item) for item in task.context],
        created_at=task.created_at,
        decided_at=task.decided_at,
    )


@router.get("", response_model=list[TaskSummary], operation_id="listTasks")
def list_tasks(
    ctx: TenantContextDep,
    mine: bool = True,
    status: Literal["open", "completed", "rejected"] | None = None,
) -> list[TaskSummary]:
    rows = task_service.list_tasks(ctx.session, ctx.user, mine=mine, status=status)
    return [task_summary(row) for row in rows]


# Declared before /{task_id} so "needs-reassignment" is not parsed as an id.
@router.get(
    "/needs-reassignment",
    response_model=list[TaskSummary],
    operation_id="listTasksNeedingReassignment",
)
def needs_reassignment(ctx: AdminContextDep) -> list[TaskSummary]:
    return [task_summary(row) for row in task_service.needs_reassignment(ctx.session)]


@router.get("/{task_id}", response_model=TaskDetail, operation_id="getTask")
def get_task(task_id: uuid.UUID, ctx: TenantContextDep) -> TaskDetail:
    row = task_service.get_task(ctx.session, ctx.user, task_id)
    task = row.task
    return TaskDetail(
        **task_summary(row).model_dump(),
        task_type_id=task.task_type_id,
        instructions=task.instructions,
        form_schema=task.form_schema,
        form_data=task.form_data,
        decided_by=task.decided_by,
        decided_by_name=task_service.decided_by_name(ctx.session, task),
        outcomes=[
            TaskOutcome(decision=o.decision, next_step=o.next_step)
            for o in task_service.outcomes(ctx.session, task)
        ],
    )


@router.post("/{task_id}/complete", response_model=TaskDecisionResult, operation_id="completeTask")
def complete_task(
    task_id: uuid.UUID, body: TaskDecision, ctx: TenantContextDep
) -> TaskDecisionResult:
    task, run = task_service.complete_task(
        ctx.session, ctx.user, task_id, body.decision, body.fields
    )
    return TaskDecisionResult(
        task=TaskRef(id=task.id, status=task.status),  # type: ignore[arg-type]
        run=RunRef(id=run.id, status=run.status),  # type: ignore[arg-type]
    )


@router.post("/{task_id}/reassign", response_model=TaskSummary, operation_id="reassignTask")
def reassign_task(task_id: uuid.UUID, body: ReassignRequest, ctx: AdminContextDep) -> TaskSummary:
    return task_summary(
        task_service.reassign_task(ctx.session, ctx.user, task_id, body.assignee_id)
    )


# --- Task types --------------------------------------------------------------------------


task_types_router = APIRouter(prefix="/task-types", tags=["task-types"])


def task_type_out(task_type: TaskType) -> TaskTypeOut:
    return TaskTypeOut.model_validate(task_type, from_attributes=True)


@task_types_router.get("", response_model=list[TaskTypeOut], operation_id="listTaskTypes")
def list_task_types(ctx: AdminContextDep) -> list[TaskTypeOut]:
    return [task_type_out(t) for t in task_type_service.list_task_types(ctx.session)]


@task_types_router.post(
    "", response_model=TaskTypeOut, status_code=201, operation_id="createTaskType"
)
def create_task_type(body: TaskTypeCreate, ctx: AdminContextDep) -> TaskTypeOut:
    fields = [field.model_dump(mode="json") for field in body.fields]
    return task_type_out(
        task_type_service.create_task_type(ctx.session, ctx.tenant.id, body.name, fields)
    )


@task_types_router.patch(
    "/{task_type_id}", response_model=TaskTypeOut, operation_id="updateTaskType"
)
def update_task_type(
    task_type_id: uuid.UUID, body: TaskTypeUpdate, ctx: AdminContextDep
) -> TaskTypeOut:
    fields = (
        [field.model_dump(mode="json") for field in body.fields]
        if body.fields is not None
        else None
    )
    task_type = task_type_service.update_task_type(
        ctx.session, task_type_id, name=body.name, fields=fields
    )
    return task_type_out(task_type)


@task_types_router.delete("/{task_type_id}", status_code=204, operation_id="deleteTaskType")
def delete_task_type(task_type_id: uuid.UUID, ctx: AdminContextDep) -> Response:
    task_type_service.delete_task_type(ctx.session, task_type_id)
    return Response(status_code=204)


# --- Notifications -----------------------------------------------------------------------


notifications_router = APIRouter(prefix="/notifications", tags=["notifications"])


@notifications_router.get("", response_model=NotificationList, operation_id="listNotifications")
def list_notifications(ctx: TenantContextDep) -> NotificationList:
    items, unread = task_service.list_notifications(ctx.session, ctx.user.id)
    return NotificationList(
        items=[NotificationOut.model_validate(n, from_attributes=True) for n in items],
        unread=unread,
    )


@notifications_router.post(
    "/{notification_id}/read", response_model=NotificationOut, operation_id="markNotificationRead"
)
def mark_read(notification_id: uuid.UUID, ctx: TenantContextDep) -> NotificationOut:
    notification = task_service.mark_notification_read(ctx.session, ctx.user.id, notification_id)
    return NotificationOut.model_validate(notification, from_attributes=True)


# --- Attachments -------------------------------------------------------------------------


files_router = APIRouter(prefix="/files", tags=["files"])


@files_router.post("", response_model=FileOut, status_code=201, operation_id="uploadFile")
async def upload_file(
    file: Annotated[UploadFile, File()], ctx: TenantContextDep, settings: SettingsDep
) -> FileOut:
    # Starlette spools the part to a temporary file, so the cap is checked before reading it.
    if file.size is None or file.size > file_service.MAX_UPLOAD_BYTES:
        raise file_service.too_large()
    upload = file_service.Upload(
        file_service.safe_filename(file.filename or "upload"), await file.read()
    )
    record = await run_in_threadpool(
        file_service.save_file, ctx.session, settings.upload_dir, ctx.user, upload
    )
    return FileOut.model_validate(record, from_attributes=True)


@files_router.get(
    "/{file_id}",
    response_class=FileResponse,
    operation_id="downloadFile",
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def download_file(file_id: uuid.UUID, ctx: TenantContextDep) -> FileResponse:
    record = file_service.get_file(ctx.session, file_id)
    return FileResponse(record.path, filename=record.filename)
