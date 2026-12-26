import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, computed_field

from app.engine.conditions import explain
from app.engine.graph import Graph
from app.schemas.common import RunStatus


class GraphIssueOut(BaseModel):
    field: str
    message: str
    node_id: str | None = None


class WorkflowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class WorkflowRename(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class DraftUpdate(BaseModel):
    graph: dict[str, Any] = Field(description="Saved as-is; drafts may be incomplete")


class RollbackRequest(BaseModel):
    version_id: uuid.UUID


class RunCounts(BaseModel):
    total: int = 0
    success: int = 0
    failed: int = 0
    paused: int = 0
    active: int = Field(default=0, description="Queued or running")


class LastRun(BaseModel):
    id: uuid.UUID
    status: RunStatus
    created_at: datetime


class WorkflowSummary(BaseModel):
    id: uuid.UUID
    name: str
    status: Literal["active", "archived"]
    live_version_id: uuid.UUID | None
    live_version_no: int | None
    hook_path: str = Field(description="POST target for external triggers; keep it secret")
    updated_at: datetime
    runs: RunCounts = Field(default_factory=RunCounts)
    last_run: LastRun | None = None


class WorkflowDetail(WorkflowSummary):
    draft_graph: dict[str, Any]


class DraftSaved(BaseModel):
    workflow: WorkflowDetail
    issues: list[GraphIssueOut] = Field(description="Problems that would block publishing")


class ValidationResult(BaseModel):
    valid: bool
    issues: list[GraphIssueOut]


class VersionOut(BaseModel):
    id: uuid.UUID
    version_no: int
    published_by: uuid.UUID
    published_at: datetime
    is_live: bool
    # Published graphs passed validate_graph, so the engine's model types them for clients.
    # Drafts stay dict[str, Any]: an incomplete draft must still be saveable.
    graph: Graph


# --- Runs and execution history ----------------------------------------------------------


RunSource = Literal["manual", "http"]


class RunSummary(BaseModel):
    id: uuid.UUID
    status: RunStatus
    mode: Literal["sync", "async"]
    source: RunSource | None = Field(
        default=None, description="manual: Run button; http: external trigger"
    )
    version_no: int
    created_at: datetime
    finished_at: datetime | None


class RunPage(BaseModel):
    items: list[RunSummary]
    page: int
    page_size: int
    total: int


class RunStep(BaseModel):
    seq: int
    node_id: str
    node_type: str
    status: Literal["running", "success", "failed", "waiting"]
    input: dict[str, Any]
    output: Any = None
    attempts: int
    error: dict[str, Any] | None = None
    started_at: datetime
    finished_at: datetime | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def explanation(self) -> dict[str, Any] | None:
        """A finished condition step's rules with their recorded values and outcomes, as authored.

        A rule's ``result`` is null when short-circuit evaluation never reached it.
        """
        finished = self.node_type == "condition" and self.status == "success"
        if not finished or not isinstance(self.output, dict):
            return None
        result = self.output.get("result")
        return explain(self.input, result) if isinstance(result, bool) else None


class ManualRunRequest(BaseModel):
    payload: dict[str, Any] = Field(
        default_factory=dict, description="Becomes trigger.payload, as in an external trigger"
    )


class ManualRunStarted(BaseModel):
    """The run of the live version, queued and committed; follow it with getRun."""

    run_id: uuid.UUID
    status: RunStatus
    version_no: int
    created: bool = Field(description="False when the Idempotency-Key matched an earlier run")


class RunDetail(BaseModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    version_no: int
    source: RunSource | None = None
    status: RunStatus
    input_payload: dict[str, Any]
    output: Any = None
    error: dict[str, Any] | None = None
    created_at: datetime
    finished_at: datetime | None
    steps: list[RunStep]


# --- Organisation overview -----------------------------------------------------------------


class DayActivity(BaseModel):
    day: date
    success: int
    failed: int
    other: int = Field(description="Runs still queued, running or paused")


class RecentRun(BaseModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    workflow_name: str
    status: RunStatus
    version_no: int
    created_at: datetime
    finished_at: datetime | None


class OverviewOut(BaseModel):
    workflows_total: int
    workflows_published: int
    workflows_archived: int
    runs: RunCounts
    open_tasks: int
    tasks_needing_reassignment: int
    activity: list[DayActivity] = Field(
        description="The last 7 days in the organisation's time zone"
    )
    recent_runs: list[RecentRun]
