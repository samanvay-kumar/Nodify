"""AI Architect's conversation agent: one LangGraph state graph, compiled once.

    load_context -> generate_response -> validate_proposal -> store_proposal
                                            |      ^
                                            v      |
                                         repair_proposal   (at most once)

Routing is deterministic: a reply that parses and, for a proposal, passes ``validate_graph()``
goes to ``store_proposal``; otherwise one repair call gets the exact problems (field paths in
the reply's own shape), and a second failure is stored as an "invalid" turn that keeps the
previous proposal. An ordinary turn makes one model call and never more than two; the
provider adds no retries of its own (FallbackChain moves to another model only when one is
unreachable, so it never repeats a call that returned an answer).

The agent holds no database session. ``load`` and ``store`` come from the service through the
LangGraph runtime context, so the model call happens with no transaction open. Provider
failures other than a malformed reply propagate as ``ProviderError`` and nothing is stored.
"""

import json
import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.ai import prompts
from app.ai.context import AuthoringContext
from app.ai.providers import ChatMessage, Completion, Provider, ProviderError
from app.core.logging import log_event
from app.engine.conditions import OPERATORS
from app.engine.graph import ALLOWED_METHODS, HANDLES, validate_graph

logger = logging.getLogger(__name__)

MAX_GENERATIONS = 2
HISTORY_LIMIT = 24
MAX_QUESTIONS = 6

TurnKind = Literal["clarification", "proposal", "unsupported", "invalid"]


# --- Model reply ------------------------------------------------------------------------
# The model-facing shape. It is closed (every object lists all its keys) so Groq's strict
# mode can constrain decoding to it: no free-form maps, no recursion. Each node carries one
# config section for its type; to_graph() converts it deterministically into the canonical
# Graph, which validate_graph() then checks, so the engine's rules live in one place only.
# Defaults here only make parsing tolerant; reply_schema() marks every key required.


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReplyQuestion(_Closed):
    field: str = Field(description="Short key for what is being asked, e.g. assignee")
    question: str
    options: list[str] = Field(default_factory=list, description="Choices; empty for free text")


class ReplyRule(_Closed):
    left: str = Field(description="A template, e.g. {{trigger.payload.amount}}")
    op: Literal[OPERATORS]  # type: ignore[valid-type]
    right: str = Field(default="", description="Value to compare with; empty for is_empty")


class ReplyRuleGroup(_Closed):
    logic: Literal["AND", "OR"]
    rules: list[ReplyRule]


class ReplyCondition(_Closed):
    logic: Literal["AND", "OR"]
    rules: list[ReplyRule] = Field(default_factory=list)
    groups: list[ReplyRuleGroup] = Field(
        default_factory=list, description="Nested groups combined with the rules by logic"
    )


class ReplyPair(_Closed):
    name: str
    value: str


class ReplyWebhook(_Closed):
    method: Literal[ALLOWED_METHODS]  # type: ignore[valid-type]
    url: str
    headers: list[ReplyPair] = Field(default_factory=list)
    body: list[ReplyPair] = Field(
        default_factory=list, description="JSON body fields; values may use templates"
    )
    max_attempts: int = 3
    backoff_seconds: float = 2
    timeout_seconds: float = 10


class ReplyAssignee(_Closed):
    mode: Literal["static", "dynamic"]
    user_id: str | None = Field(default=None, description="A user id from the data block")
    template: str | None = Field(default=None, description="Dynamic only; resolves to a user")


class ReplyContextField(_Closed):
    label: str
    value: str = Field(description="Text with templates")


class ReplyTask(_Closed):
    task_type_id: str = Field(description="A task form id from the data block")
    title: str
    assignee: ReplyAssignee
    instructions: str = ""
    context: list[ReplyContextField] = Field(default_factory=list)


class ReplyNode(_Closed):
    id: str
    type: Literal["trigger", "condition", "webhook", "task"]
    label: str = ""
    condition: ReplyCondition | None = None
    webhook: ReplyWebhook | None = None
    task: ReplyTask | None = None


class ReplyEdge(_Closed):
    id: str
    source: str
    target: str
    handle: str


class ReplyGraph(_Closed):
    nodes: list[ReplyNode]
    edges: list[ReplyEdge] = Field(default_factory=list)


class ModelReply(_Closed):
    type: Literal["clarification", "proposal", "unsupported"]
    message: str = Field(min_length=1)
    questions: list[ReplyQuestion] = Field(default_factory=list)
    name: str = ""
    summary: str = ""
    graph: ReplyGraph | None = None

    @field_validator("questions")
    @classmethod
    def at_most_six_questions(cls, questions: list[ReplyQuestion]) -> list[ReplyQuestion]:
        # A display limit, not a workflow rule: keeping the first six costs nothing, while
        # rejecting the reply would spend a whole repair call (and often hit the rate limit).
        return questions[:MAX_QUESTIONS]


# Keywords strict mode does not need; Pydantic still enforces the limits after parsing.
_DROPPED = {"title", "default", "maxItems", "minItems", "minLength", "maxLength"}


def reply_schema(context: AuthoringContext | None = None) -> dict[str, Any]:
    """ModelReply as a strict-mode JSON Schema: $defs inlined, every object closed with all
    keys required. With a context, task form and user ids are enums of this tenant's ids, so
    constrained decoding cannot produce an invented id (validation still checks them)."""
    schema = ModelReply.model_json_schema()
    definitions = schema.pop("$defs", {})

    def inline(node: Any, names: bool = False) -> Any:
        # ``names``: the keys are property names (a "title" field), not schema keywords.
        if isinstance(node, dict):
            if "$ref" in node:
                return inline(definitions[node["$ref"].rsplit("/", 1)[-1]])
            node = {
                key: inline(value, key == "properties" and not names)
                if names
                else inline(value, key == "properties")
                for key, value in node.items()
                if names or key not in _DROPPED
            }
            if node.get("type") == "object" and "properties" in node:
                node["required"] = list(node["properties"])
                node["additionalProperties"] = False
            return node
        if isinstance(node, list):
            return [inline(item) for item in node]
        return node

    result = inline(schema)
    if context is not None:
        task = _variant(result, "graph", "nodes", "task")
        if context.task_types:
            task["properties"]["task_type_id"]["enum"] = [str(t.id) for t in context.task_types]
        user_ids = [str(u.id) for u in context.users]
        if user_ids:
            user = task["properties"]["assignee"]["properties"]["user_id"]
            next(o for o in user["anyOf"] if o.get("type") == "string")["enum"] = user_ids
    return result


def _variant(schema: dict[str, Any], *path: str) -> dict[str, Any]:
    """Walks properties, list items and the object member of nullable unions."""
    node = schema
    for key in path:
        node = node["properties"][key]
        if "anyOf" in node:
            node = next(o for o in node["anyOf"] if o.get("type") == "object")
        if node.get("type") == "array":
            node = node["items"]
    return node


REPLY_SCHEMA = reply_schema()


# --- Layout -----------------------------------------------------------------------------

# Same spacing as the builder's auto-placement, so branch labels fit between 240px-wide nodes.
COLUMN_GAP = 340
ROW_GAP = 190
_HANDLE_RANK = {handle: rank for handles in HANDLES.values() for rank, handle in enumerate(handles)}


def layout(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Left-to-right positions: column = longest path from the trigger, rows from a DFS.

    Branches are ordered by handle (true before false, complete before reject), each subtree
    gets its own band of rows and a parent sits at the middle of its children, so nodes never
    overlap and branch labels stay visible. The same graph always gets the same layout.
    """
    ids = [node["id"] for node in nodes]
    known = set(ids)
    children: dict[str, list[str]] = {node_id: [] for node_id in ids}
    for edge in sorted(edges, key=lambda e: _HANDLE_RANK.get(e.get("handle"), 9)):
        source, target = edge.get("source"), edge.get("target")
        if source in known and target in known and target not in children[source]:
            children[source].append(target)
    start = next((n["id"] for n in nodes if n.get("type") == "trigger"), ids[0] if ids else None)
    if start is None:
        return {}

    depth = {start: 0}
    for _ in range(len(ids)):  # longest-path relaxation; bounded, so a cycle cannot loop
        changed = False
        for source, targets in children.items():
            if source not in depth:
                continue
            for target in targets:
                if depth.get(target, -1) < depth[source] + 1 <= len(ids):
                    depth[target] = depth[source] + 1
                    changed = True
        if not changed:
            break

    row: dict[str, float] = {}
    next_row = 0

    def place(node_id: str) -> float:
        nonlocal next_row
        row[node_id] = -1  # visiting
        owned = [place(child) for child in children[node_id] if child not in row]
        if owned:
            row[node_id] = (owned[0] + owned[-1]) / 2
        else:
            row[node_id] = next_row
            next_row += 1
        return row[node_id]

    place(start)
    for node_id in ids:  # unreachable nodes go on their own rows below
        if node_id not in row:
            depth.setdefault(node_id, 0)
            place(node_id)
    return {
        node_id: {"x": float(depth[node_id] * COLUMN_GAP), "y": float(row[node_id] * ROW_GAP)}
        for node_id in ids
    }


def to_graph(reply_graph: ReplyGraph) -> tuple[dict[str, Any], list[str]]:
    """The canonical graph (laid out) plus problems the conversion itself found."""
    nodes, problems = [], []
    for index, node in enumerate(reply_graph.nodes):
        config: dict[str, Any] = {}
        if node.type != "trigger":
            section = getattr(node, node.type)
            if section is None:
                problems.append(f"graph.nodes.{index}.{node.type}: required for a {node.type} node")
            else:
                config = _config(section)
        nodes.append({"id": node.id, "type": node.type, "label": node.label, "config": config})
    edges = [edge.model_dump() for edge in reply_graph.edges]
    positions = layout(nodes, edges)
    for node in nodes:
        node["position"] = positions[node["id"]]
    return {"nodes": nodes, "edges": edges}, problems


def _config(section: ReplyCondition | ReplyWebhook | ReplyTask) -> dict[str, Any]:
    if isinstance(section, ReplyCondition):
        groups = [
            {"logic": g.logic, "rules": [r.model_dump() for r in g.rules]} for g in section.groups
        ]
        return {"logic": section.logic, "rules": [r.model_dump() for r in section.rules] + groups}
    if isinstance(section, ReplyWebhook):
        config = section.model_dump(exclude={"headers", "body"})
        config["headers"] = {pair.name: pair.value for pair in section.headers}
        config["body"] = {pair.name: pair.value for pair in section.body} or None
        return config
    assignee = section.assignee
    config = section.model_dump(exclude={"assignee"})
    config["assignee"] = (
        {"mode": "static", "user_id": assignee.user_id}
        if assignee.mode == "static"
        else {"mode": "dynamic", "template": assignee.template}
    )
    return config


def from_graph(graph: dict[str, Any]) -> dict[str, Any]:
    """A stored proposal in the model-facing shape, so the model edits what it writes."""
    nodes = []
    for node in graph.get("nodes", []):
        config, kind = node.get("config") or {}, node.get("type")
        shown: dict[str, Any] = {"id": node.get("id"), "type": kind, "label": node.get("label", "")}
        if kind == "condition":
            rules = config.get("rules", [])
            shown["condition"] = {
                "logic": config.get("logic"),
                "rules": [r for r in rules if "logic" not in r],
                "groups": [g for g in rules if "logic" in g],
            }
        elif kind == "webhook":
            body = config.get("body")
            shown["webhook"] = {
                **{k: v for k, v in config.items() if k not in ("headers", "body")},
                "headers": [
                    {"name": k, "value": v} for k, v in (config.get("headers") or {}).items()
                ],
                "body": [
                    {"name": k, "value": v if isinstance(v, str) else json.dumps(v)}
                    for k, v in (body.items() if isinstance(body, dict) else [])
                ],
            }
        elif kind == "task":
            assignee = config.get("assignee") or {}
            shown["task"] = {
                **config,
                "assignee": {
                    "mode": assignee.get("mode"),
                    "user_id": assignee.get("user_id"),
                    "template": assignee.get("template"),
                },
            }
        nodes.append(shown)
    return {"nodes": nodes, "edges": graph.get("edges", [])}


_CONFIG_PATH = re.compile(r"^nodes\.(\d+)\.config\b")


def _reply_path(field: str, nodes: list[dict[str, Any]]) -> str:
    """A validator field path in the model-facing shape: nodes.2.config.x -> graph.nodes.2.task.x"""
    match = _CONFIG_PATH.match(field)
    if match and int(match.group(1)) < len(nodes):
        kind = nodes[int(match.group(1))]["type"]
        return f"graph.nodes.{match.group(1)}.{kind}{field[match.end() :]}"
    return f"graph.{field}"


# --- Agent graph --------------------------------------------------------------------------


@dataclass(frozen=True)
class Conversation:
    history: list[ChatMessage]
    previous: dict[str, Any] | None
    context: AuthoringContext


@dataclass(frozen=True)
class TurnResult:
    kind: TurnKind
    message: str
    questions: list[dict[str, Any]] = field(default_factory=list)
    proposal: dict[str, Any] | None = None  # set only when validate_graph() found no issues
    issues: list[str] = field(default_factory=list)
    generations: int = 0


@dataclass(frozen=True)
class AgentDeps:
    provider: Provider
    load: Callable[[], Conversation]
    store: Callable[[TurnResult], None]
    session_id: uuid.UUID | None = None  # set by run_turn, for log lines


class TurnState(TypedDict, total=False):
    """One turn's working state. LangGraph merges each node's returned keys into it (no
    reducers: every key is simply overwritten); nothing here outlives the turn."""

    request: str
    conversation: Conversation
    schema: dict[str, Any]
    raw: dict[str, Any] | None
    failure: ProviderError | None  # the last call's unusable reply, if any
    reply: ModelReply | None
    proposal: dict[str, Any] | None
    issues: list[str]
    generations: int
    input_tokens: int
    output_tokens: int
    finish_reason: str | None
    provider_code: str | None  # set when the last reply came back as a provider error
    answered_by: tuple[str, str] | None  # provider and model of the last answer (failover)
    result: TurnResult


def _load_context(state: TurnState, runtime: Runtime[AgentDeps]) -> TurnState:
    conversation = runtime.context.load()
    return {
        "conversation": conversation,
        "schema": reply_schema(conversation.context),
        "generations": 0,
        "issues": [],
        "input_tokens": 0,
        "output_tokens": 0,
    }


def _call_model(
    state: TurnState, runtime: Runtime[AgentDeps], extra: list[ChatMessage]
) -> TurnState:
    conversation = state["conversation"]
    previous = conversation.previous
    system = prompts.system_prompt(
        conversation.context.as_prompt_data(),
        {"name": previous.get("name"), "graph": from_graph(previous.get("graph") or {})}
        if previous
        else None,
    )
    messages = [
        *conversation.history[-HISTORY_LIMIT:],
        ChatMessage("user", state["request"]),
        *extra,
    ]
    update: TurnState = {"generations": state.get("generations", 0) + 1}
    try:
        completion: Completion = runtime.context.provider.complete(
            system, messages, state["schema"]
        )
    except ProviderError as exc:
        if exc.code != "malformed":
            raise
        update.update(
            raw=exc.generation,  # a schema-rejected object is still validated for exact paths
            failure=exc,
            issues=[] if exc.generation else [f"reply: {exc.reason}"],
            finish_reason=exc.finish_reason,
            provider_code=exc.detail,
            output_tokens=state.get("output_tokens", 0) + (exc.output_tokens or 0),
        )
        return update
    update.update(
        raw=completion.data,
        failure=None,
        issues=[],
        finish_reason=completion.finish_reason,
        provider_code=None,
        answered_by=(completion.provider, completion.model) if completion.provider else None,
        input_tokens=state.get("input_tokens", 0) + (completion.input_tokens or 0),
        output_tokens=state.get("output_tokens", 0) + (completion.output_tokens or 0),
    )
    return update


def _generate_response(state: TurnState, runtime: Runtime[AgentDeps]) -> TurnState:
    return _call_model(state, runtime, [])


def _repair_proposal(state: TurnState, runtime: Runtime[AgentDeps]) -> TurnState:
    """One more call with the same conversation, the rejected reply and what was wrong with
    it, so the model fixes those points instead of starting over. Business requirements are
    still in the history, and the tenant data in the system prompt."""
    raw, failure = state.get("raw"), state.get("failure")
    extra = [ChatMessage("assistant", json.dumps(raw))] if raw else []
    kind = failure.kind if failure is not None and raw is None else None
    extra.append(ChatMessage("user", prompts.repair_instructions(state.get("issues") or [], kind)))
    return _call_model(state, runtime, extra)


def _validate_proposal(state: TurnState, runtime: Runtime[AgentDeps]) -> TurnState:
    raw = state.get("raw")
    if raw is None:  # unusable reply; the reason is already in issues
        update: TurnState = {"reply": None, "proposal": None}
        _log_failure(state, runtime, _diagnosis(state["failure"]), len(state.get("issues") or []))
        return update
    try:
        reply = ModelReply.model_validate(raw)
    except ValidationError as exc:
        errors = exc.errors()
        problems = [
            f"{'.'.join(str(p) for p in error['loc']) or 'reply'}: {error['msg']}"
            for error in errors[:8]
        ]
        first = errors[0]
        _log_failure(
            state,
            runtime,
            {
                "stage": "response_schema",
                "field": ".".join(str(p) for p in first["loc"]) or "reply",
                "error_type": first["type"],
                "actual_type": type(first.get("input")).__name__,
            },
            len(errors),
        )
        return {"reply": None, "proposal": None, "issues": problems}
    if reply.type != "proposal":
        return {"reply": reply, "proposal": None, "issues": []}
    if reply.graph is None:
        issue = "graph: a proposal must include a graph"
        _log_failure(
            state,
            runtime,
            {"stage": "response_schema", "field": "graph", "error_type": "missing"},
            1,
        )
        return {"reply": reply, "proposal": None, "issues": [issue]}
    graph, issues = to_graph(reply.graph)
    stage = "graph_conversion" if issues else "graph_validation"
    found = validate_graph(graph, state["conversation"].context.catalogue)
    issues += [f"{_reply_path(i.field, graph['nodes'])}: {i.message}" for i in found]
    if not any(node["type"] != "trigger" for node in graph["nodes"]):
        issues.append("graph: a workflow needs at least one step after the trigger")
    if issues:
        field_path = issues[0].split(":", 1)[0]
        _log_failure(state, runtime, {"stage": stage, "field": field_path}, len(issues))
        return {"reply": reply, "proposal": None, "issues": issues}
    proposal = {
        "name": (reply.name.strip() or "Untitled workflow")[:200],
        "summary": reply.summary.strip()[:4000],
        "graph": graph,
    }
    return {"reply": reply, "proposal": proposal, "issues": []}


def _diagnosis(failure: ProviderError | None) -> dict[str, Any]:
    if failure is None:
        return {"stage": "provider_output"}
    return {
        "stage": "provider_output",
        "error_type": failure.kind,
        "provider_code": failure.detail,
        "finish_reason": failure.finish_reason,
    }


def _log_failure(
    state: TurnState, runtime: Runtime[AgentDeps], details: dict[str, Any], count: int
) -> None:
    """One line per rejected generation: where it failed, never what the reply contained."""
    provider = runtime.context.provider
    generation = state.get("generations", 0)
    log_event(
        logger,
        logging.WARNING,
        "ai.validation_failed",
        session_id=runtime.context.session_id,
        provider=provider.name,
        model=provider.model,
        attempt=generation,
        issues=count,
        repair_scheduled=generation < MAX_GENERATIONS,
        **{key: value for key, value in details.items() if value is not None},
    )


def _after_validation(state: TurnState) -> str:
    if not state.get("issues"):
        return "store_proposal"
    if state.get("generations", 0) < MAX_GENERATIONS:
        return "repair_proposal"
    return "store_proposal"


def _store_proposal(state: TurnState, runtime: Runtime[AgentDeps]) -> TurnState:
    reply, issues = state.get("reply"), state.get("issues") or []
    generations = state.get("generations", 0)
    if issues or reply is None:
        has_previous = bool(state["conversation"].previous)
        result = TurnResult(
            kind="invalid",
            message=_INVALID_WITH_PREVIOUS if has_previous else _INVALID_FIRST,
            issues=issues[:10],
            generations=generations,
        )
    else:
        result = TurnResult(
            kind=reply.type,
            message=reply.message,
            questions=[q.model_dump() for q in reply.questions]
            if reply.type == "clarification"
            else [],
            proposal=state.get("proposal"),
            generations=generations,
        )
    runtime.context.store(result)
    return {"result": result}


# Shown in the chat; the technical issues stay on the message for diagnosis, not on screen.
_INVALID_FIRST = (
    "I couldn't generate a valid workflow this time. Your answers are saved, so you can try "
    "again without retyping anything."
)
_INVALID_WITH_PREVIOUS = (
    "I couldn't produce a valid update this time, so the current proposal is unchanged. "
    "Try again, or describe the change differently."
)


def _build() -> Any:
    graph = StateGraph(TurnState, context_schema=AgentDeps)
    graph.add_node("load_context", _load_context)
    graph.add_node("generate_response", _generate_response)
    graph.add_node("validate_proposal", _validate_proposal)
    graph.add_node("repair_proposal", _repair_proposal)
    graph.add_node("store_proposal", _store_proposal)
    graph.add_edge(START, "load_context")
    graph.add_edge("load_context", "generate_response")
    graph.add_edge("generate_response", "validate_proposal")
    graph.add_conditional_edges(
        "validate_proposal", _after_validation, ["repair_proposal", "store_proposal"]
    )
    graph.add_edge("repair_proposal", "validate_proposal")
    graph.add_edge("store_proposal", END)
    return graph.compile()


AGENT = _build()


def run_turn(session_id: uuid.UUID, request: str, deps: AgentDeps) -> TurnResult:
    started = time.monotonic()
    deps = replace(deps, session_id=session_id)
    try:
        state = AGENT.invoke({"request": request}, context=deps)
    except ProviderError as exc:
        log_event(
            logger,
            logging.WARNING,
            "ai.generation_failed",
            session_id=session_id,
            provider=deps.provider.name,
            model=deps.provider.model,
            reason=exc.code,
            detail=exc.detail,
            duration_ms=round((time.monotonic() - started) * 1000),
        )
        raise
    result: TurnResult = state["result"]
    provider, model = state.get("answered_by") or (deps.provider.name, deps.provider.model)
    log_event(
        logger,
        logging.INFO if result.kind != "invalid" else logging.WARNING,
        "ai.turn_completed",
        session_id=session_id,
        provider=provider,
        model=model,
        outcome=result.kind,
        generations=result.generations,
        repairs=max(result.generations - 1, 0),
        issues=len(result.issues) or None,
        finish_reason=state.get("finish_reason"),
        # json_validate_failed on a stored proposal: Groq rejected an object that passed our
        # own schema and graph validation, which are authoritative.
        provider_code=state.get("provider_code"),
        input_tokens=state.get("input_tokens") or None,
        output_tokens=state.get("output_tokens") or None,
        duration_ms=round((time.monotonic() - started) * 1000),
    )
    return result
