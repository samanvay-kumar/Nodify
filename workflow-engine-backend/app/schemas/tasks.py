"""Tasks and their decisions, task types (form definitions), notifications and attachments."""

import uuid
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import RunStatus

# --- Task types --------------------------------------------------------------------------


FieldType = Literal["text", "number", "date", "single_select", "multi_select", "file", "user"]


class TaskField(BaseModel):
    """One form field of a task type (ARCHITECTURE §6)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
    type: FieldType
    required: bool = False
    default: Any = None
    options: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def options_match_type(self) -> Self:
        if self.type in ("single_select", "multi_select") and not self.options:
            raise ValueError("select fields need at least one option")
        if self.type not in ("single_select", "multi_select") and self.options:
            raise ValueError("only select fields take options")
        return self


def _unique_names(fields: list[TaskField]) -> list[TaskField]:
    names = [field.name for field in fields]
    if len(names) != len(set(names)):
        raise ValueError("field names must be unique")
    return fields


class TaskTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    fields: list[TaskField] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def unique(self) -> Self:
        _unique_names(self.fields)
        return self


class TaskTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    fields: list[TaskField] | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def unique(self) -> Self:
        if self.fields is not None:
            _unique_names(self.fields)
        return self


class TaskTypeOut(BaseModel):
    id: uuid.UUID
    name: str
    fields: list[TaskField]


# --- Tasks -------------------------------------------------------------------------------


TaskStatus = Literal["open", "completed", "rejected"]


class TaskContextValue(BaseModel):
    """A labelled value the workflow chose to show the reviewer, resolved when the task opened."""

    label: str
    value: Any = None


class TaskSummary(BaseModel):
    id: uuid.UUID
    title: str
    status: TaskStatus
    run_id: uuid.UUID
    node_id: str
    workflow_id: uuid.UUID
    workflow_name: str
    assignee_id: uuid.UUID
    assignee_name: str
    assignee_active: bool
    context: list[TaskContextValue] = Field(default_factory=list)
    created_at: datetime
    decided_at: datetime | None


class TaskOutcome(BaseModel):
    decision: Literal["complete", "reject"]
    next_step: str | None = Field(description="Label of the step that runs next; null ends the run")


class TaskDetail(TaskSummary):
    task_type_id: uuid.UUID
    instructions: str = ""
    form_schema: list[TaskField]
    form_data: dict[str, Any] | None
    decided_by: uuid.UUID | None
    decided_by_name: str | None = None
    outcomes: list[TaskOutcome]


class TaskDecision(BaseModel):
    decision: Literal["complete", "reject"]
    fields: dict[str, Any] = Field(default_factory=dict)


class TaskRef(BaseModel):
    id: uuid.UUID
    status: TaskStatus


class RunRef(BaseModel):
    id: uuid.UUID
    status: RunStatus


class TaskDecisionResult(BaseModel):
    task: TaskRef
    run: RunRef


class ReassignRequest(BaseModel):
    assignee_id: uuid.UUID


# --- Notifications -----------------------------------------------------------------------


class NotificationOut(BaseModel):
    id: uuid.UUID
    message: str
    link: str
    read_at: datetime | None
    created_at: datetime


class NotificationList(BaseModel):
    items: list[NotificationOut]
    unread: int


# --- Attachments -------------------------------------------------------------------------


class FileOut(BaseModel):
    id: uuid.UUID
    filename: str
    size_bytes: int
    created_at: datetime
