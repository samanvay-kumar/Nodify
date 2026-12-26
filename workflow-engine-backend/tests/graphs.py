"""Workflow graphs shared by unit and integration tests."""

import uuid
from typing import Any

from app.engine.graph import TenantCatalogue

REVIEWER_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")
REVIEW_TASK_TYPE_ID = uuid.UUID("00000000-0000-4000-8000-0000000000aa")


def ticket_graph(
    task_type_id: uuid.UUID = REVIEW_TASK_TYPE_ID,
    reviewer_id: uuid.UUID = REVIEWER_ID,
    base_url: str = "http://localhost:8000",
) -> dict[str, Any]:
    """The seed tenant's ticket-routing workflow from ARCHITECTURE §6."""
    return {
        "nodes": [
            {"id": "trigger", "type": "trigger", "label": "Ticket raised", "config": {}},
            {
                "id": "is_fee",
                "type": "condition",
                "config": {
                    "logic": "AND",
                    "rules": [{"left": "{{trigger.payload.category}}", "op": "==", "right": "fee"}],
                },
            },
            {
                "id": "review",
                "type": "task",
                "config": {
                    "task_type_id": str(task_type_id),
                    "title": "Review {{trigger.payload.ticket_id}}",
                    "assignee": {"mode": "static", "user_id": str(reviewer_id)},
                },
            },
            _webhook(
                "to_finance",
                f"{base_url}/mock/finance",
                {
                    "ticket": "{{trigger.payload.ticket_id}}",
                    "reason": "{{nodes.review.output.fields.reason}}",
                },
            ),
            _webhook(
                "log_reject",
                f"{base_url}/mock/rejections",
                {
                    "ticket": "{{trigger.payload.ticket_id}}",
                    "by": "{{nodes.review.output.completed_by}}",
                },
                max_attempts=1,
            ),
            _webhook(
                "to_support",
                f"{base_url}/mock/support",
                {
                    "ticket": "{{trigger.payload.ticket_id}}",
                    "student": "{{trigger.payload.student_id}}",
                },
            ),
        ],
        "edges": [
            {"id": "e1", "source": "trigger", "target": "is_fee", "handle": "next"},
            {"id": "e2", "source": "is_fee", "target": "review", "handle": "true"},
            {"id": "e3", "source": "is_fee", "target": "to_support", "handle": "false"},
            {"id": "e4", "source": "review", "target": "to_finance", "handle": "complete"},
            {"id": "e5", "source": "review", "target": "log_reject", "handle": "reject"},
        ],
    }


def _webhook(
    node_id: str, url: str, body: dict[str, Any], *, max_attempts: int = 3
) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": "webhook",
        "config": {
            "method": "POST",
            "url": url,
            "headers": {"Content-Type": "application/json"},
            "body": body,
            "max_attempts": max_attempts,
            "backoff_seconds": 2,
            "timeout_seconds": 5,
        },
    }


def ticket_catalogue() -> TenantCatalogue:
    return TenantCatalogue(
        task_type_ids=frozenset({REVIEW_TASK_TYPE_ID}), users={REVIEWER_ID: True}
    )


def refund_graph(
    *,
    with_failure_edge: bool,
    task_type_id: uuid.UUID = REVIEW_TASK_TYPE_ID,
    reviewer_id: uuid.UUID = REVIEWER_ID,
) -> dict[str, Any]:
    """A webhook with 3 attempts; success notifies, failure opens a manual-review task."""
    graph = {
        "nodes": [
            {"id": "trigger", "type": "trigger"},
            {
                "id": "refund",
                "type": "webhook",
                "config": {
                    "url": "http://localhost:8000/mock/refund",
                    "max_attempts": 3,
                    "backoff_seconds": 2,
                },
            },
            {"id": "notify", "type": "webhook", "config": {"url": "http://localhost:8000/mock/n"}},
            {
                "id": "manual",
                "type": "task",
                "config": {
                    "task_type_id": str(task_type_id),
                    "title": "Refund failed after {{nodes.refund.output.attempts}} attempts",
                    "assignee": {"mode": "static", "user_id": str(reviewer_id)},
                },
            },
        ],
        "edges": [
            {"id": "e1", "source": "trigger", "target": "refund", "handle": "next"},
            {"id": "e2", "source": "refund", "target": "notify", "handle": "success"},
        ],
    }
    if with_failure_edge:
        graph["edges"].append(
            {"id": "e3", "source": "refund", "target": "manual", "handle": "failure"}
        )
    return graph
