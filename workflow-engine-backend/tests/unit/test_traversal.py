"""Node traversal through ``simulate``, which uses the production handlers and transitions."""

import json
import uuid
from typing import Any

import pytest

from app.engine.graph import parse_graph
from app.engine.simulate import InMemoryUsers, TaskDecision, simulate
from app.engine.steps import HttpResponse, HttpTransportError, OutboundRequest
from app.engine.traversal import next_node
from tests.graphs import REVIEWER_ID, refund_graph, ticket_graph

FEE = {"ticket_id": "T-7", "category": "fee", "student_id": "S-1"}
PROGRAMME = {"ticket_id": "T-8", "category": "programme", "student_id": "S-2"}


def sent_json(request: OutboundRequest) -> Any:
    return json.loads(request.content or b"null")


def test_fee_ticket_pauses_at_the_review_task() -> None:
    result = simulate(ticket_graph(), FEE)

    assert result.status == "paused"
    assert result.visited == ["trigger", "is_fee", "review"]
    assert result.requests == []
    assert [(t.assignee_id, t.title) for t in result.tasks] == [(REVIEWER_ID, "Review T-7")]


def test_task_instructions_and_context_are_rendered_when_the_task_opens() -> None:
    graph = ticket_graph()
    review = next(n for n in graph["nodes"] if n["id"] == "review")
    review["config"].update(
        instructions="Check ticket {{trigger.payload.ticket_id}}",
        context=[
            {"label": "Student", "value": "{{trigger.payload.student_id}}"},
            {"label": "Missing", "value": "{{trigger.payload.nothing}}"},
        ],
    )
    task = simulate(graph, {**FEE, "card": "4111"}).tasks[0]

    assert task.instructions == "Check ticket T-7"
    assert task.context == (
        {"label": "Student", "value": "S-1"},
        {"label": "Missing", "value": None},
    )


def test_completed_review_sends_to_finance() -> None:
    decision = TaskDecision("complete", {"reason": "double charge"}, REVIEWER_ID)
    result = simulate(ticket_graph(), FEE, {"review": decision})

    assert result.status == "success"
    assert result.visited == ["trigger", "is_fee", "review", "to_finance"]
    assert [sent_json(r) for r in result.requests] == [{"ticket": "T-7", "reason": "double charge"}]
    assert result.output == {"status_code": 200, "body": {"ok": True}, "attempts": 1}


def test_rejected_review_logs_the_rejection() -> None:
    result = simulate(ticket_graph(), FEE, {"review": TaskDecision("reject", {}, REVIEWER_ID)})

    assert result.status == "success"
    assert result.visited == ["trigger", "is_fee", "review", "log_reject"]
    assert [sent_json(r) for r in result.requests] == [{"ticket": "T-7", "by": str(REVIEWER_ID)}]


def test_programme_ticket_goes_to_support_without_a_task() -> None:
    result = simulate(ticket_graph(), PROGRAMME)

    assert result.status == "success"
    assert result.visited == ["trigger", "is_fee", "to_support"]
    assert result.tasks == []
    assert [sent_json(r) for r in result.requests] == [{"ticket": "T-8", "student": "S-2"}]


def test_edges_not_positions_decide_the_path() -> None:
    graph = ticket_graph()
    for index, node in enumerate(reversed(graph["nodes"])):
        node["position"] = {"x": index * -300, "y": index * 50}
    graph["edges"].reverse()

    assert simulate(graph, PROGRAMME).visited == ["trigger", "is_fee", "to_support"]


def test_reject_without_an_edge_ends_the_run_as_success() -> None:
    graph = ticket_graph()
    graph["edges"] = [e for e in graph["edges"] if e["handle"] != "reject"]
    result = simulate(graph, FEE, {"review": TaskDecision("reject", {}, REVIEWER_ID)})

    assert result.status == "success"
    assert result.visited == ["trigger", "is_fee", "review"]
    assert result.output["decision"] == "reject"


def failing_then_ok(failures: int):
    calls = {"n": 0}

    def stub(request: OutboundRequest) -> HttpResponse:
        calls["n"] += 1
        return HttpResponse(503, "busy") if calls["n"] <= failures else HttpResponse(200, {"ok": 1})

    return stub


def test_webhook_recovers_within_its_attempts() -> None:
    result = simulate(refund_graph(with_failure_edge=True), {}, http_stub=failing_then_ok(2))

    assert result.status == "success"
    assert result.visited == ["trigger", "refund", "notify"]
    assert result.attempts["refund"] == 3
    assert len(result.requests) == 4  # 3 refund attempts + notify


def test_webhook_failure_takes_the_failure_branch() -> None:
    result = simulate(refund_graph(with_failure_edge=True), {}, http_stub=failing_then_ok(9))

    assert result.status == "paused"
    assert result.visited == ["trigger", "refund", "manual"]
    assert result.attempts["refund"] == 3
    assert result.failure_branches == ["refund"]
    assert result.context["nodes"]["refund"]["output"]["status_code"] == 503
    assert result.tasks[0].title == "Refund failed after 3 attempts"


def test_webhook_failure_without_a_failure_edge_fails_the_run() -> None:
    result = simulate(refund_graph(with_failure_edge=False), {}, http_stub=failing_then_ok(9))

    assert result.status == "failed"
    assert result.visited == ["trigger", "refund"]
    assert result.error == {"node_id": "refund", "message": "HTTP 503", "attempts": 3}


def test_timeouts_count_as_failed_attempts() -> None:
    def timeout(request: OutboundRequest) -> HttpResponse:
        raise HttpTransportError("timed out after 5s")

    result = simulate(refund_graph(with_failure_edge=False), {}, http_stub=timeout)

    assert result.error == {"node_id": "refund", "message": "timed out after 5s", "attempts": 3}


@pytest.mark.parametrize(
    ("reference", "status"),
    [("reviewer@college.test", "paused"), (str(REVIEWER_ID), "paused"), ("gone@x.test", "failed")],
)
def test_dynamic_assignee_must_be_an_active_user(reference: str, status: str) -> None:
    graph = ticket_graph()
    review = next(n for n in graph["nodes"] if n["id"] == "review")
    review["config"]["assignee"] = {"mode": "dynamic", "template": "{{trigger.payload.owner}}"}
    users = InMemoryUsers(
        {REVIEWER_ID: ("reviewer@college.test", True), uuid.uuid4(): ("gone@x.test", False)}
    )

    result = simulate(graph, {**FEE, "owner": reference}, users=users)

    assert result.status == status
    if status == "failed":
        assert result.error["node_id"] == "review"


def test_next_node_follows_the_handle() -> None:
    graph = parse_graph(ticket_graph())
    assert next_node(graph, "is_fee", "true") == "review"
    assert next_node(graph, "is_fee", "false") == "to_support"
    assert next_node(graph, "to_support", "success") is None
