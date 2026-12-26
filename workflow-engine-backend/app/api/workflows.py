import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import AdminContextDep, SettingsDep
from app.engine.graph import GraphIssue
from app.models import Workflow
from app.schemas.workflows import (
    DayActivity,
    DraftSaved,
    DraftUpdate,
    GraphIssueOut,
    LastRun,
    ManualRunRequest,
    ManualRunStarted,
    OverviewOut,
    RecentRun,
    RollbackRequest,
    RunCounts,
    RunDetail,
    RunPage,
    RunStep,
    RunSummary,
    ValidationResult,
    VersionOut,
    WorkflowCreate,
    WorkflowDetail,
    WorkflowRename,
    WorkflowSummary,
)
from app.services import trigger_service, workflow_service

router = APIRouter(prefix="/workflows", tags=["workflows"])


def summary(
    workflow: Workflow,
    live_version_no: int | None,
    stats: workflow_service.WorkflowStats | None = None,
) -> WorkflowSummary:
    stats = stats or workflow_service.WorkflowStats()
    last = stats.last_run
    return WorkflowSummary(
        runs=RunCounts(**vars(stats.runs)),
        last_run=LastRun(id=last.id, status=last.status, created_at=last.created_at)  # type: ignore[arg-type]
        if last
        else None,
        id=workflow.id,
        name=workflow.name,
        status=workflow.status,  # type: ignore[arg-type]  # ck_workflows_status
        live_version_id=workflow.live_version_id,
        live_version_no=live_version_no,
        hook_path=workflow_service.hook_path(workflow),
        updated_at=workflow.updated_at,
    )


def detail(session: Session, workflow: Workflow) -> WorkflowDetail:
    base = summary(workflow, workflow_service.live_version_no(session, workflow))
    return WorkflowDetail(**base.model_dump(), draft_graph=workflow.draft_graph)


def issues_out(issues: list[GraphIssue]) -> list[GraphIssueOut]:
    return [GraphIssueOut(field=i.field, message=i.message, node_id=i.node_id) for i in issues]


@router.get("", response_model=list[WorkflowSummary], operation_id="listWorkflows")
def list_workflows(ctx: AdminContextDep) -> list[WorkflowSummary]:
    stats = workflow_service.workflow_stats(ctx.session)
    return [
        summary(w, no, stats.get(w.id)) for w, no in workflow_service.list_workflows(ctx.session)
    ]


@router.post("", response_model=WorkflowDetail, status_code=201, operation_id="createWorkflow")
def create_workflow(body: WorkflowCreate, ctx: AdminContextDep) -> WorkflowDetail:
    workflow = workflow_service.create_workflow(ctx.session, ctx.user, body.name)
    return detail(ctx.session, workflow)


@router.get("/{workflow_id}", response_model=WorkflowDetail, operation_id="getWorkflow")
def get_workflow(workflow_id: uuid.UUID, ctx: AdminContextDep) -> WorkflowDetail:
    return detail(ctx.session, workflow_service.get_workflow(ctx.session, workflow_id))


@router.patch("/{workflow_id}", response_model=WorkflowDetail, operation_id="renameWorkflow")
def rename_workflow(
    workflow_id: uuid.UUID, body: WorkflowRename, ctx: AdminContextDep
) -> WorkflowDetail:
    workflow = workflow_service.rename_workflow(ctx.session, workflow_id, body.name)
    return detail(ctx.session, workflow)


@router.delete("/{workflow_id}", status_code=204, operation_id="deleteWorkflow")
def delete_workflow(workflow_id: uuid.UUID, ctx: AdminContextDep) -> Response:
    workflow_service.delete_workflow(ctx.session, workflow_id)
    return Response(status_code=204)


@router.post(
    "/{workflow_id}/duplicate",
    response_model=WorkflowDetail,
    status_code=201,
    operation_id="duplicateWorkflow",
)
def duplicate_workflow(workflow_id: uuid.UUID, ctx: AdminContextDep) -> WorkflowDetail:
    workflow = workflow_service.duplicate_workflow(ctx.session, ctx.user, workflow_id)
    return detail(ctx.session, workflow)


@router.post(
    "/{workflow_id}/archive", response_model=WorkflowDetail, operation_id="archiveWorkflow"
)
def archive_workflow(workflow_id: uuid.UUID, ctx: AdminContextDep) -> WorkflowDetail:
    return detail(ctx.session, workflow_service.archive_workflow(ctx.session, workflow_id))


@router.post(
    "/{workflow_id}/restore", response_model=WorkflowDetail, operation_id="restoreWorkflow"
)
def restore_workflow(workflow_id: uuid.UUID, ctx: AdminContextDep) -> WorkflowDetail:
    """Undo archive: triggers are accepted again on the existing live version, if any."""
    return detail(ctx.session, workflow_service.restore_workflow(ctx.session, workflow_id))


@router.put("/{workflow_id}/draft", response_model=DraftSaved, operation_id="saveDraft")
def save_draft(workflow_id: uuid.UUID, body: DraftUpdate, ctx: AdminContextDep) -> DraftSaved:
    workflow, issues = workflow_service.save_draft(ctx.session, workflow_id, body.graph)
    return DraftSaved(workflow=detail(ctx.session, workflow), issues=issues_out(issues))


@router.post(
    "/{workflow_id}/validate", response_model=ValidationResult, operation_id="validateWorkflow"
)
def validate_workflow(workflow_id: uuid.UUID, ctx: AdminContextDep) -> ValidationResult:
    issues = workflow_service.validate_draft(ctx.session, workflow_id)
    return ValidationResult(valid=not issues, issues=issues_out(issues))


@router.post("/{workflow_id}/publish", response_model=VersionOut, operation_id="publishWorkflow")
def publish_workflow(workflow_id: uuid.UUID, ctx: AdminContextDep) -> VersionOut:
    version = workflow_service.publish(ctx.session, ctx.user, workflow_id)
    return VersionOut(
        id=version.id,
        version_no=version.version_no,
        published_by=version.published_by,
        published_at=version.published_at,
        is_live=True,
        graph=version.graph,
    )


@router.get("/{workflow_id}/versions", response_model=list[VersionOut], operation_id="listVersions")
def list_versions(workflow_id: uuid.UUID, ctx: AdminContextDep) -> list[VersionOut]:
    workflow, versions = workflow_service.list_versions(ctx.session, workflow_id)
    return [
        VersionOut(
            id=v.id,
            version_no=v.version_no,
            published_by=v.published_by,
            published_at=v.published_at,
            is_live=v.id == workflow.live_version_id,
            graph=v.graph,
        )
        for v in versions
    ]


@router.post(
    "/{workflow_id}/rollback", response_model=WorkflowDetail, operation_id="rollbackWorkflow"
)
def rollback_workflow(
    workflow_id: uuid.UUID, body: RollbackRequest, ctx: AdminContextDep
) -> WorkflowDetail:
    workflow_service.rollback(ctx.session, workflow_id, body.version_id)
    return detail(ctx.session, workflow_service.get_workflow(ctx.session, workflow_id))


# --- Run history -------------------------------------------------------------------------


runs_router = APIRouter(tags=["runs"])


@runs_router.get("/workflows/{workflow_id}/runs", response_model=RunPage, operation_id="listRuns")
def list_runs(
    workflow_id: uuid.UUID,
    ctx: AdminContextDep,
    status: Literal["queued", "running", "paused", "success", "failed"] | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
) -> RunPage:
    rows, total = workflow_service.list_runs(ctx.session, workflow_id, status, page)
    items = [
        RunSummary(
            id=run.id,
            status=run.status,  # type: ignore[arg-type]
            mode=run.mode,  # type: ignore[arg-type]
            source=source,  # type: ignore[arg-type]
            version_no=version_no,
            created_at=run.created_at,
            finished_at=run.finished_at,
        )
        for run, version_no, source in rows
    ]
    return RunPage(items=items, page=page, page_size=workflow_service.RUN_PAGE_SIZE, total=total)


@runs_router.post(
    "/workflows/{workflow_id}/runs",
    response_model=ManualRunStarted,
    status_code=202,
    operation_id="startRun",
)
def start_run(
    workflow_id: uuid.UUID,
    body: ManualRunRequest,
    ctx: AdminContextDep,
    settings: SettingsDep,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=255)
    ] = None,
) -> ManualRunStarted:
    """Run the live version now, through the same checks, limits and queue as a hook call."""
    run = trigger_service.start_manual_run(
        ctx.session,
        settings.poll_token_secret,
        ctx.tenant,
        ctx.user.id,
        workflow_id,
        body.payload,
        idempotency_key,
    )
    return ManualRunStarted(
        run_id=run.run_id,
        status=run.status,  # type: ignore[arg-type]  # a RunStatus read from the database
        version_no=run.version_no,
        created=run.created,
    )


@runs_router.get("/runs/{run_id}", response_model=RunDetail, operation_id="getRun")
def get_run(run_id: uuid.UUID, ctx: AdminContextDep) -> RunDetail:
    run, version_no, source, steps = workflow_service.get_run(ctx.session, run_id)
    return RunDetail(
        id=run.id,
        workflow_id=run.workflow_id,
        version_no=version_no,
        source=source,  # type: ignore[arg-type]
        status=run.status,  # type: ignore[arg-type]
        input_payload=run.input_payload,
        output=run.output,
        error=run.error,
        created_at=run.created_at,
        finished_at=run.finished_at,
        steps=[RunStep.model_validate(step, from_attributes=True) for step in steps],
    )


@runs_router.get("/overview", response_model=OverviewOut, operation_id="getOverview")
def get_overview(ctx: AdminContextDep) -> OverviewOut:
    """Read-only organisation totals for the admin landing page."""
    o = workflow_service.overview(ctx.session, ctx.tenant)
    return OverviewOut(
        workflows_total=o.workflows_total,
        workflows_published=o.workflows_published,
        workflows_archived=o.workflows_archived,
        runs=RunCounts(**vars(o.runs)),
        open_tasks=o.open_tasks,
        tasks_needing_reassignment=o.tasks_needing_reassignment,
        activity=[DayActivity(**vars(day)) for day in o.activity],
        recent_runs=[
            RecentRun(**vars(run))  # type: ignore[arg-type]  # status is a RunStatus
            for run in o.recent_runs
        ],
    )
