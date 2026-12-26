"""Runs one node and reports the outcome as a StepResult; the caller decides what happens next."""

from app.engine.graph import ConditionNode, Node, TaskNode, TriggerNode, WebhookNode
from app.engine.handlers.condition import run_condition
from app.engine.handlers.task import run_task
from app.engine.handlers.webhook import run_webhook
from app.engine.steps import StepEnv, StepKind, StepResult
from app.engine.templates import Context


def execute_node(node: Node, context: Context, env: StepEnv) -> StepResult:
    match node:
        case TriggerNode():
            # The payload already sits at trigger.payload; the trigger only starts the path.
            return StepResult(StepKind.ADVANCE, handle="next", output={})
        case ConditionNode():
            return run_condition(node, context)
        case WebhookNode():
            return run_webhook(node, context, env)
        case TaskNode():
            return run_task(node, context, env)
    raise TypeError(f"no handler for node type {type(node).__name__}")
