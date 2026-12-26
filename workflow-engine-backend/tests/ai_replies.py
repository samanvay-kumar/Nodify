"""Scripted model replies for AI Architect tests: only the provider call is faked."""

import copy
import uuid
from collections.abc import Sequence
from typing import Any

from app.ai.agent import from_graph
from app.ai.providers import ChatMessage, Completion, ProviderError
from tests.graphs import ticket_graph


class ScriptedProvider:
    """Returns the queued replies in order; a queued ProviderError is raised instead."""

    name = "scripted"
    model = "test-model"

    def __init__(self, *replies: dict[str, Any] | ProviderError) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    def queue(self, *replies: dict[str, Any] | ProviderError) -> None:
        self.replies.extend(replies)

    def complete(
        self, system: str, messages: Sequence[ChatMessage], schema: dict[str, Any]
    ) -> Completion:
        self.calls.append({"system": system, "messages": list(messages), "schema": schema})
        reply = self.replies.pop(0)
        if isinstance(reply, ProviderError):
            raise reply
        return Completion(copy.deepcopy(reply), "stop", 100, 50)


def clarification(*questions: str, options: Sequence[str] = ()) -> dict[str, Any]:
    return {
        "type": "clarification",
        "message": "I need a few details before creating this workflow.",
        "questions": [
            {"field": f"q{i}", "question": q, "options": list(options)}
            for i, q in enumerate(questions)
        ],
    }


def unsupported(message: str = "Scheduled runs are not supported.") -> dict[str, Any]:
    return {"type": "unsupported", "message": message}


def rich_graph(task_type_id: uuid.UUID, reviewer_id: uuid.UUID) -> dict[str, Any]:
    """Every node type: nested AND/OR rules, a reviewed task with context, retrying webhooks."""
    graph = ticket_graph(task_type_id, reviewer_id)
    for node in graph["nodes"]:
        node.pop("position", None)
        if node["id"] == "is_fee":
            node["config"] = {
                "logic": "OR",
                "rules": [
                    {"left": "{{trigger.payload.category}}", "op": "==", "right": "fee"},
                    {
                        "logic": "AND",
                        "rules": [
                            {"left": "{{trigger.payload.amount}}", "op": ">=", "right": "100"},
                            {"left": "{{trigger.payload.note}}", "op": "is_empty"},
                        ],
                    },
                ],
            }
        if node["id"] == "review":
            node["config"]["instructions"] = "Check the fee against the policy."
            node["config"]["context"] = [{"label": "Amount", "value": "{{trigger.payload.amount}}"}]
    return graph


def proposal(graph: dict[str, Any], name: str = "Fee dispute routing") -> dict[str, Any]:
    """A proposal reply; ``graph`` is canonical and is sent in the model-facing shape."""
    return {
        "type": "proposal",
        "message": "Here is a workflow that routes fee disputes for review.",
        "name": name,
        "summary": "Fee tickets go to a reviewer; others go to programme support.",
        "graph": from_graph(graph),
    }
