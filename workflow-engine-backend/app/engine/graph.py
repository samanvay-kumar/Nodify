"""Workflow graph schema and the one validator used by the builder, the AI and publishing.

``validate_graph`` runs four layers (ARCHITECTURE §10): schema (a discriminated union on the
node type), structure, references (catalogue ids and template paths that dominate their node)
and config. It is pure apart from the tenant catalogue the caller passes in.
"""

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.engine.conditions import OPERATORS
from app.engine.templates import PLACEHOLDER, is_supported_path, is_templated, template_paths

HANDLES: dict[str, tuple[str, ...]] = {
    "trigger": ("next",),
    "condition": ("true", "false"),
    "webhook": ("success", "failure"),
    "task": ("complete", "reject"),
}
ALLOWED_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

NodeId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")]
Operator = Literal[OPERATORS]  # type: ignore[valid-type]  # one list, owned by conditions


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Position(_Strict):
    x: float = 0
    y: float = 0


class Rule(_Strict):
    left: Any = None
    op: Operator
    right: Any = None


class RuleGroup(_Strict):
    logic: Literal["AND", "OR"]
    rules: list["Rule | RuleGroup"] = Field(min_length=1)


class TriggerConfig(_Strict):
    pass


class WebhookConfig(_Strict):
    method: str = "POST"
    url: str = Field(min_length=1)
    headers: dict[str, str] = Field(default_factory=dict)
    body: Any = None
    max_attempts: int = Field(default=3, ge=1, le=5)
    backoff_seconds: float = Field(default=2, ge=0, le=3600)
    timeout_seconds: float = Field(default=10, ge=1, le=30)


class StaticAssignee(_Strict):
    mode: Literal["static"]
    user_id: uuid.UUID


class DynamicAssignee(_Strict):
    mode: Literal["dynamic"]
    template: str = Field(min_length=1, description="Resolves to a user id or email")


class ContextField(_Strict):
    """A labelled value shown to the reviewer, rendered once when the task opens."""

    label: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, description="Text with {{...}} templates")


class TaskConfig(_Strict):
    task_type_id: uuid.UUID
    title: str = Field(min_length=1)
    assignee: Annotated[StaticAssignee | DynamicAssignee, Field(discriminator="mode")]
    instructions: str = Field(
        default="", max_length=4000, description="What the reviewer should check; templates allowed"
    )
    # Only these values reach the reviewer: never the whole payload or other steps' outputs.
    context: list[ContextField] = Field(default_factory=list, max_length=20)


class _NodeBase(_Strict):
    id: NodeId
    label: str = ""
    position: Position = Field(default_factory=Position)


class TriggerNode(_NodeBase):
    type: Literal["trigger"]
    config: TriggerConfig = Field(default_factory=TriggerConfig)


class ConditionNode(_NodeBase):
    type: Literal["condition"]
    config: RuleGroup


class WebhookNode(_NodeBase):
    type: Literal["webhook"]
    config: WebhookConfig


class TaskNode(_NodeBase):
    type: Literal["task"]
    config: TaskConfig


Node = Annotated[TriggerNode | ConditionNode | WebhookNode | TaskNode, Field(discriminator="type")]


class Edge(_Strict):
    id: str = Field(min_length=1)
    source: str
    target: str
    handle: str


class Graph(_Strict):
    nodes: list[Node] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)

    def node(self, node_id: str) -> Node | None:
        return next((node for node in self.nodes if node.id == node_id), None)

    def trigger(self) -> TriggerNode | None:
        return next((node for node in self.nodes if isinstance(node, TriggerNode)), None)


@dataclass(frozen=True)
class TenantCatalogue:
    """What a graph may reference: this tenant's task types and users (id -> is_active)."""

    task_type_ids: frozenset[uuid.UUID] = frozenset()
    users: Mapping[uuid.UUID, bool] = field(default_factory=dict)


@dataclass(frozen=True)
class GraphIssue:
    field: str
    message: str
    node_id: str | None = None


def parse_graph(raw: Mapping[str, Any] | Graph) -> Graph:
    """Parse without the structural checks; raises pydantic.ValidationError on bad shape."""
    return raw if isinstance(raw, Graph) else Graph.model_validate(raw)


def validate_graph(raw: Mapping[str, Any] | Graph, catalogue: TenantCatalogue) -> list[GraphIssue]:
    """Every reason the graph cannot be published; an empty list means it is valid."""
    try:
        graph = parse_graph(raw)
    except ValidationError as exc:
        return _schema_issues(raw, exc)
    issues = _structure_issues(graph)
    issues += _reference_issues(graph, catalogue)
    issues += _config_issues(graph)
    return issues


def url_problem(url: str) -> str | None:
    """Why ``url`` is not an absolute http(s) URL, or None. Used at publish and after rendering."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "must be a valid URL"
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "must be an absolute http(s) URL"
    return None


def method_problem(method: str) -> str | None:
    if method.upper() not in ALLOWED_METHODS:
        return f"must be one of {', '.join(ALLOWED_METHODS)}"
    return None


def reachable_from(graph: Graph, start: str) -> set[str]:
    successors = _successors(graph)
    seen: set[str] = set()
    pending = [start]
    while pending:
        node_id = pending.pop()
        if node_id in seen:
            continue
        seen.add(node_id)
        pending.extend(successors.get(node_id, ()))
    return seen


def dominators(graph: Graph, start: str) -> dict[str, set[str]]:
    """For each node reachable from ``start``, the nodes on every path from ``start`` to it.

    The standard iterative fixpoint; graphs are small, so its quadratic cost is irrelevant.
    """
    reachable = reachable_from(graph, start)
    predecessors: dict[str, set[str]] = {node_id: set() for node_id in reachable}
    for edge in graph.edges:
        if edge.source in reachable and edge.target in reachable:
            predecessors[edge.target].add(edge.source)

    dom = {node_id: set(reachable) for node_id in reachable}
    dom[start] = {start}
    changed = True
    while changed:
        changed = False
        for node_id in reachable - {start}:
            incoming = [dom[p] for p in predecessors[node_id]]
            new = set.intersection(*incoming) if incoming else set()
            new.add(node_id)
            if new != dom[node_id]:
                dom[node_id] = new
                changed = True
    return dom


def _successors(graph: Graph) -> dict[str, list[str]]:
    successors: dict[str, list[str]] = {}
    for edge in graph.edges:
        successors.setdefault(edge.source, []).append(edge.target)
    return successors


def _schema_issues(raw: Any, exc: ValidationError) -> list[GraphIssue]:
    raw_nodes = raw.get("nodes") if isinstance(raw, Mapping) else None
    issues = []
    for error in exc.errors():
        location = list(error["loc"])
        node_id = None
        prefix = ""
        if (
            len(location) >= 2
            and location[0] == "nodes"
            and isinstance(location[1], int)
            and isinstance(raw_nodes, list)
            and location[1] < len(raw_nodes)
            and isinstance(raw_nodes[location[1]], Mapping)
        ):
            raw_node = raw_nodes[location[1]]
            node_type = raw_node.get("type")
            node_id = raw_node.get("id") if isinstance(raw_node.get("id"), str) else None
            # Drop the discriminator tag pydantic inserts after the list index.
            if len(location) > 2 and location[2] == node_type:
                del location[2]
            prefix = f'{node_type or "node"} "{node_id or location[1]}": '
        path = ".".join(str(part) for part in location)
        inner = ".".join(str(part) for part in location[2:]) if prefix else path
        message = f"{prefix}{inner + ': ' if inner else ''}{error['msg']}"
        issues.append(GraphIssue(field=path, message=message, node_id=node_id))
    return issues


def _structure_issues(graph: Graph) -> list[GraphIssue]:
    issues: list[GraphIssue] = []
    node_ids = [node.id for node in graph.nodes]
    nodes = {node.id: node for node in graph.nodes}

    for duplicate in sorted({nid for nid in node_ids if node_ids.count(nid) > 1}):
        issues.append(GraphIssue("nodes", f'node id "{duplicate}" is used more than once'))
    triggers = [node.id for node in graph.nodes if node.type == "trigger"]
    if len(triggers) != 1:
        issues.append(
            GraphIssue("nodes", f"a workflow needs exactly one trigger, found {len(triggers)}")
        )

    edge_ids = [edge.id for edge in graph.edges]
    for duplicate in sorted({eid for eid in edge_ids if edge_ids.count(eid) > 1}):
        issues.append(GraphIssue("edges", f'edge id "{duplicate}" is used more than once'))

    used_handles: set[tuple[str, str]] = set()
    for index, edge in enumerate(graph.edges):
        where = f"edges.{index}"
        source, target = nodes.get(edge.source), nodes.get(edge.target)
        if source is None:
            issues.append(GraphIssue(where, f'edge "{edge.id}" starts at unknown node'))
        if target is None:
            issues.append(GraphIssue(where, f'edge "{edge.id}" points to unknown node'))
        if source is None or target is None:
            continue
        if edge.handle not in HANDLES[source.type]:
            allowed = ", ".join(HANDLES[source.type])
            issues.append(
                GraphIssue(
                    where,
                    f'edge "{edge.id}": {source.type} "{source.id}" has no handle '
                    f'"{edge.handle}" (use {allowed})',
                    source.id,
                )
            )
            continue
        if (edge.source, edge.handle) in used_handles:
            issues.append(
                GraphIssue(
                    where,
                    f'{source.type} "{source.id}": handle "{edge.handle}" has more than one '
                    "edge; parallel branches are not supported",
                    source.id,
                )
            )
        used_handles.add((edge.source, edge.handle))

    cycle = _find_cycle(graph, set(nodes))
    if cycle:
        issues.append(GraphIssue("edges", f"the graph has a cycle: {' -> '.join(cycle)}"))

    if len(triggers) == 1:
        reachable = reachable_from(graph, triggers[0])
        for node in graph.nodes:
            if node.id not in reachable:
                issues.append(
                    GraphIssue(
                        "nodes",
                        f'{node.type} "{node.id}" cannot be reached from the trigger',
                        node.id,
                    )
                )

    for node in graph.nodes:
        if node.type != "condition":
            continue
        for handle in ("true", "false"):
            if (node.id, handle) not in used_handles:
                issues.append(
                    GraphIssue("edges", f'condition "{node.id}" needs a "{handle}" edge', node.id)
                )
    return issues


def _find_cycle(graph: Graph, node_ids: set[str]) -> list[str] | None:
    successors = _successors(graph)
    state: dict[str, int] = {}  # 1 = on the current path, 2 = finished
    path: list[str] = []

    def visit(node_id: str) -> list[str] | None:
        state[node_id] = 1
        path.append(node_id)
        for target in successors.get(node_id, ()):
            if target not in node_ids:
                continue
            if state.get(target) == 1:
                return [*path[path.index(target) :], target]
            if target not in state and (found := visit(target)):
                return found
        path.pop()
        state[node_id] = 2
        return None

    for node_id in sorted(node_ids):
        if node_id not in state and (found := visit(node_id)):
            return found
    return None


def _reference_issues(graph: Graph, catalogue: TenantCatalogue) -> list[GraphIssue]:
    issues: list[GraphIssue] = []
    node_ids = {node.id for node in graph.nodes}
    trigger = graph.trigger()
    dom = dominators(graph, trigger.id) if trigger else {}

    for index, node in enumerate(graph.nodes):
        where = f"nodes.{index}.config"
        label = f'{node.type} "{node.id}"'
        if isinstance(node, TaskNode):
            issues += _task_catalogue_issues(node, where, label, catalogue)
        for path in _unique(template_paths(node.config.model_dump(mode="json"))):
            problem = _path_problem(path, node.id, node_ids, dom)
            if problem:
                issues.append(GraphIssue(where, f"{label}: {{{{{path}}}}} {problem}", node.id))
    return issues


def _task_catalogue_issues(
    node: TaskNode, where: str, label: str, catalogue: TenantCatalogue
) -> list[GraphIssue]:
    issues = []
    if node.config.task_type_id not in catalogue.task_type_ids:
        issues.append(
            GraphIssue(
                f"{where}.task_type_id",
                f"{label}: task type is not defined in this organisation",
                node.id,
            )
        )
    assignee = node.config.assignee
    if isinstance(assignee, StaticAssignee):
        active = catalogue.users.get(assignee.user_id)
        if active is None:
            issues.append(
                GraphIssue(
                    f"{where}.assignee.user_id",
                    f"{label}: assignee is not a user in this organisation",
                    node.id,
                )
            )
        elif not active:
            issues.append(
                GraphIssue(
                    f"{where}.assignee.user_id", f"{label}: assignee is deactivated", node.id
                )
            )
    return issues


def _path_problem(
    path: str, node_id: str, node_ids: set[str], dom: dict[str, set[str]]
) -> str | None:
    if not is_supported_path(path):
        return "is not a supported path (use trigger.payload.… or nodes.<id>.output.…)"
    if not path.startswith("nodes."):
        return None
    ref = path.split(".")[1]
    if ref not in node_ids:
        return f'refers to unknown node "{ref}"'
    if ref == node_id:
        return "refers to the node's own output, which does not exist yet"
    # An unreachable node is already reported; its references cannot be judged.
    if node_id in dom and ref not in dom[node_id]:
        return f'refers to "{ref}", which is not on every path from the trigger to this node'
    return None


def _rule_issues(group: RuleGroup, where: str, label: str, node_id: str) -> list[GraphIssue]:
    """Rules the schema accepts but that cannot mean anything: no field, or no value to compare."""
    issues = []
    for index, rule in enumerate(group.rules):
        path = f"{where}.rules.{index}"
        if isinstance(rule, RuleGroup):
            issues += _rule_issues(rule, path, label, node_id)
            continue
        if rule.left is None or (isinstance(rule.left, str) and not rule.left.strip()):
            issues.append(
                GraphIssue(f"{path}.left", f"{label}: a rule has no field to check", node_id)
            )
        if rule.op != "is_empty" and rule.right is None:
            issues.append(
                GraphIssue(
                    f"{path}.right", f"{label}: a rule has no value to compare with", node_id
                )
            )
    return issues


def _config_issues(graph: Graph) -> list[GraphIssue]:
    issues = []
    for index, node in enumerate(graph.nodes):
        if isinstance(node, ConditionNode):
            issues += _rule_issues(
                node.config, f"nodes.{index}.config", f'condition "{node.id}"', node.id
            )
        if not isinstance(node, WebhookNode):
            continue
        where = f"nodes.{index}.config"
        label = f'webhook "{node.id}"'
        method = node.config.method
        if not is_templated(method) and (problem := method_problem(method)):
            issues.append(GraphIssue(f"{where}.method", f"{label}: method {problem}", node.id))
        problem = _static_url_problem(node.config.url)
        if problem:
            issues.append(GraphIssue(f"{where}.url", f"{label}: url {problem}", node.id))
    return issues


def _static_url_problem(url: str) -> str | None:
    """Check what is fixed at publish time; a URL that starts with a template is checked later."""
    if PLACEHOLDER.match(url.strip()):
        return None
    return url_problem(PLACEHOLDER.sub("x", url))


def _unique(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(values))
