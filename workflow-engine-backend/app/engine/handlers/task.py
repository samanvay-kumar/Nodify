"""Task node: render the title and resolve the assignee, then ask the runner to pause."""

import uuid
from typing import Any, Literal

from app.engine.graph import StaticAssignee, TaskNode
from app.engine.steps import StepEnv, StepKind, StepResult, TaskRequest
from app.engine.templates import Context, as_text, render

Decision = Literal["complete", "reject"]
_MAX_TITLE_LENGTH = 300
_MAX_CONTEXT_TEXT = 2000


def run_task(node: TaskNode, context: Context, env: StepEnv) -> StepResult:
    config = node.config
    title = (
        as_text(render(config.title, context)).strip()[:_MAX_TITLE_LENGTH] or node.label or node.id
    )

    if isinstance(config.assignee, StaticAssignee):
        # A static assignee was checked at publish. If deactivated since, the task is still
        # created and shows up in the admin's "Needs reassignment" list.
        assignee_id: uuid.UUID | None = config.assignee.user_id
    else:
        reference = as_text(render(config.assignee.template, context)).strip()
        assignee_id = env.users.find_active_user(reference) if reference else None
        if assignee_id is None:
            return StepResult(
                StepKind.FAIL,
                error={"message": "assignee does not resolve to an active user"},
                input={"task_type_id": str(config.task_type_id), "title": title},
            )

    shown = {
        "task_type_id": str(config.task_type_id),
        "assignee_id": str(assignee_id),
        "title": title,
    }
    task = TaskRequest(
        task_type_id=config.task_type_id,
        assignee_id=assignee_id,
        title=title,
        instructions=as_text(render(config.instructions, context)).strip()[:_MAX_CONTEXT_TEXT],
        context=tuple(
            {"label": item.label, "value": _context_value(render(item.value, context))}
            for item in config.context
        ),
    )
    return StepResult(StepKind.PAUSE, input=shown, task=task)


def _context_value(value: Any) -> Any:
    """Keep numbers, booleans and short structures as resolved; cap long text."""
    if isinstance(value, str):
        return value[:_MAX_CONTEXT_TEXT]
    return value


def task_output(
    decision: Decision, fields: dict[str, Any], completed_by: uuid.UUID
) -> dict[str, Any]:
    """The node output a decision records, read downstream as ``nodes.<id>.output.*``."""
    return {"decision": decision, "fields": fields, "completed_by": str(completed_by)}
