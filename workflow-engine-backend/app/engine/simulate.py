"""Runs a whole graph in memory with the production handlers and transitions. For tests.

Retries are taken immediately instead of after the backoff, and a task pauses the run unless
a decision for that node is supplied up front.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from app.engine.graph import Graph, parse_graph
from app.engine.handlers import execute_node
from app.engine.handlers.task import Decision, task_output
from app.engine.steps import HttpResponse, HttpSender, OutboundRequest, StepEnv, TaskRequest
from app.engine.templates import Context, initial_context, with_node_output
from app.engine.traversal import RunOutcome, after_decision, decide_transition


@dataclass(frozen=True)
class TaskDecision:
    decision: Decision
    fields: dict[str, Any] = field(default_factory=dict)
    completed_by: uuid.UUID = field(default_factory=uuid.uuid4)


@dataclass(frozen=True)
class InMemoryUsers:
    """Users by id with (email, is_active)."""

    users: Mapping[uuid.UUID, tuple[str, bool]] = field(default_factory=dict)

    def find_active_user(self, reference: str) -> uuid.UUID | None:
        for user_id, (email, active) in self.users.items():
            if active and reference.lower() in (str(user_id), email.lower()):
                return user_id
        return None


@dataclass
class SimulationResult:
    status: str  # success, failed or paused
    visited: list[str]
    context: Context
    output: Any = None
    error: dict[str, Any] | None = None
    attempts: dict[str, int] = field(default_factory=dict)
    tasks: list[TaskRequest] = field(default_factory=list)
    requests: list[OutboundRequest] = field(default_factory=list)
    failure_branches: list[str] = field(default_factory=list)


def _always_ok(request: OutboundRequest) -> HttpResponse:
    return HttpResponse(200, {"ok": True})


def simulate(
    graph: Mapping[str, Any] | Graph,
    payload: dict[str, Any],
    task_decisions: Mapping[str, TaskDecision] | None = None,
    http_stub: HttpSender = _always_ok,
    users: InMemoryUsers | None = None,
    *,
    signing_secret: str = "simulation-secret",  # noqa: S107 - not a credential
    max_steps: int = 1000,
) -> SimulationResult:
    parsed = parse_graph(graph)
    trigger = parsed.trigger()
    if trigger is None:
        raise ValueError("graph has no trigger")
    decisions = task_decisions or {}
    result = SimulationResult(status="running", visited=[], context=initial_context(payload))

    def recording_sender(request: OutboundRequest) -> HttpResponse:
        result.requests.append(request)
        return http_stub(request)

    run_id = uuid.uuid4()
    current, attempt = trigger.id, 1
    for _ in range(max_steps):
        node = parsed.node(current)
        if node is None:
            raise ValueError(f"edge points to unknown node {current!r}")
        if attempt == 1:
            result.visited.append(current)
        env = StepEnv(run_id, signing_secret, recording_sender, users or InMemoryUsers(), attempt)
        step = execute_node(node, result.context, env)
        transition = decide_transition(parsed, current, step)
        result.attempts[current] = step.attempts

        if transition.outcome is RunOutcome.RETRY:
            attempt += 1
            continue
        output = step.output
        if transition.outcome is RunOutcome.PAUSED:
            if step.task is not None:
                result.tasks.append(step.task)
            decision = decisions.get(current)
            if decision is None:
                result.status = "paused"
                return result
            output = task_output(decision.decision, decision.fields, decision.completed_by)
            transition = after_decision(parsed, current, decision.decision)

        result.context = with_node_output(result.context, current, output)
        if transition.failure_branch:
            result.failure_branches.append(current)
        if transition.outcome is RunOutcome.SUCCEEDED:
            result.status, result.output = "success", output
            return result
        if transition.outcome is RunOutcome.FAILED:
            result.status, result.output = "failed", output
            result.error = step.run_error(current)
            return result
        assert transition.node_id is not None  # noqa: S101 - CONTINUE always names a node
        current, attempt = transition.node_id, 1
    raise RuntimeError(f"simulation exceeded {max_steps} steps")
