"""Where a run goes after a node: follow the labelled edge, never canvas position (§6)."""

from dataclasses import dataclass
from enum import StrEnum

from app.engine.graph import Graph
from app.engine.handlers.task import Decision
from app.engine.steps import StepKind, StepResult


class RunOutcome(StrEnum):
    CONTINUE = "continue"
    RETRY = "retry"
    PAUSED = "paused"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True)
class Transition:
    outcome: RunOutcome
    # CONTINUE: the next node. RETRY and PAUSED stay on the current node. None when the run ends.
    node_id: str | None = None
    # True when a webhook failure was handled by its failure edge.
    failure_branch: bool = False


def next_node(graph: Graph, node_id: str, handle: str) -> str | None:
    edge = next(
        (e for e in graph.edges if e.source == node_id and e.handle == handle),
        None,
    )
    return edge.target if edge else None


def decide_transition(graph: Graph, node_id: str, result: StepResult) -> Transition:
    """A taken handle without an edge ends the run as success, except a failure (§6)."""
    match result.kind:
        case StepKind.RETRY:
            return Transition(RunOutcome.RETRY, node_id)
        case StepKind.PAUSE:
            return Transition(RunOutcome.PAUSED, node_id)
        case StepKind.ADVANCE:
            target = next_node(graph, node_id, result.handle) if result.handle else None
            if target is None:
                return Transition(RunOutcome.SUCCEEDED)
            return Transition(RunOutcome.CONTINUE, target)
        case StepKind.FAIL:
            target = next_node(graph, node_id, result.handle) if result.handle else None
            if target is None:
                return Transition(RunOutcome.FAILED)
            return Transition(RunOutcome.CONTINUE, target, failure_branch=True)
    raise ValueError(f"unknown step kind {result.kind!r}")


def after_decision(graph: Graph, node_id: str, decision: Decision) -> Transition:
    """A task decision follows its handle; with no edge the run ends as success, even a reject."""
    target = next_node(graph, node_id, decision)
    if target is None:
        return Transition(RunOutcome.SUCCEEDED)
    return Transition(RunOutcome.CONTINUE, target)
