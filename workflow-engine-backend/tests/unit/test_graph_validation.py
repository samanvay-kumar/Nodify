import copy
import uuid
from typing import Any

import pytest

from app.engine.graph import GraphIssue, TenantCatalogue, dominators, parse_graph, validate_graph
from tests.graphs import REVIEWER_ID, ticket_catalogue, ticket_graph


def messages(issues: list[GraphIssue]) -> str:
    return "\n".join(issue.message for issue in issues)


def node(graph: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(n for n in graph["nodes"] if n["id"] == node_id)


def test_the_example_ticket_graph_is_valid() -> None:
    assert validate_graph(ticket_graph(), ticket_catalogue()) == []


def test_missing_false_edge() -> None:
    graph = ticket_graph()
    graph["edges"] = [e for e in graph["edges"] if e["id"] != "e3"]
    issues = validate_graph(graph, ticket_catalogue())
    assert 'condition "is_fee" needs a "false" edge' in messages(issues)
    assert 'webhook "to_support" cannot be reached from the trigger' in messages(issues)


def test_second_trigger() -> None:
    graph = ticket_graph()
    graph["nodes"].append({"id": "trigger2", "type": "trigger", "config": {}})
    assert "exactly one trigger, found 2" in messages(validate_graph(graph, ticket_catalogue()))


def test_cycle() -> None:
    graph = ticket_graph()
    graph["edges"].append(
        {"id": "loop", "source": "to_support", "target": "is_fee", "handle": "success"}
    )
    assert "cycle: is_fee -> to_support -> is_fee" in messages(
        validate_graph(graph, ticket_catalogue())
    )


def test_dangling_edge() -> None:
    graph = ticket_graph()
    graph["edges"].append(
        {"id": "e9", "source": "to_support", "target": "ghost", "handle": "success"}
    )
    assert 'edge "e9" points to unknown node' in messages(validate_graph(graph, ticket_catalogue()))


def test_fan_out_and_wrong_handle() -> None:
    graph = ticket_graph()
    graph["edges"] += [
        {"id": "e6", "source": "is_fee", "target": "to_finance", "handle": "true"},
        {"id": "e7", "source": "trigger", "target": "to_support", "handle": "success"},
    ]
    text = messages(validate_graph(graph, ticket_catalogue()))
    assert 'handle "true" has more than one edge' in text
    assert 'trigger "trigger" has no handle "success"' in text


def test_assignee_from_another_tenant_or_deactivated() -> None:
    other_tenant_user = uuid.uuid4()
    graph = ticket_graph()
    node(graph, "review")["config"]["assignee"]["user_id"] = str(other_tenant_user)
    assert "assignee is not a user in this organisation" in messages(
        validate_graph(graph, ticket_catalogue())
    )

    inactive = TenantCatalogue(ticket_catalogue().task_type_ids, {REVIEWER_ID: False})
    assert "assignee is deactivated" in messages(validate_graph(ticket_graph(), inactive))


def test_unknown_task_type() -> None:
    catalogue = TenantCatalogue(frozenset(), {REVIEWER_ID: True})
    assert "task type is not defined" in messages(validate_graph(ticket_graph(), catalogue))


def test_reference_to_a_node_that_does_not_dominate() -> None:
    # to_support runs on the false branch, where review never ran.
    graph = ticket_graph()
    node(graph, "to_support")["config"]["body"]["reason"] = "{{nodes.review.output.fields.reason}}"
    assert 'refers to "review", which is not on every path' in messages(
        validate_graph(graph, ticket_catalogue())
    )


def test_converging_branches_only_allow_common_dominators() -> None:
    # Both branches converge on "notify"; only is_fee and trigger dominate it.
    graph = ticket_graph()
    graph["nodes"].append(
        {
            "id": "notify",
            "type": "webhook",
            "config": {
                "url": "https://example.test/notify",
                "body": {
                    "fee": "{{nodes.is_fee.output.result}}",
                    "reason": "{{nodes.review.output.fields.reason}}",
                },
            },
        }
    )
    graph["edges"] += [
        {"id": "c1", "source": "to_finance", "target": "notify", "handle": "success"},
        {"id": "c2", "source": "to_support", "target": "notify", "handle": "success"},
    ]
    issues = validate_graph(graph, ticket_catalogue())
    assert len(issues) == 1
    assert 'refers to "review"' in issues[0].message
    dom = dominators(parse_graph(graph), "trigger")
    assert dom["notify"] == {"trigger", "is_fee", "notify"}


@pytest.mark.parametrize(
    ("template", "problem"),
    [
        ("{{payload.ticket_id}}", "is not a supported path"),
        ("{{nodes.ghost.output.x}}", 'refers to unknown node "ghost"'),
        ("{{nodes.to_support.output.status_code}}", "own output"),
    ],
)
def test_bad_template_paths(template: str, problem: str) -> None:
    graph = ticket_graph()
    node(graph, "to_support")["config"]["body"]["x"] = template
    assert problem in messages(validate_graph(graph, ticket_catalogue()))


def test_schema_errors_name_the_node_and_field() -> None:
    graph = ticket_graph()
    node(graph, "to_finance")["config"]["timeout_seconds"] = 60
    node(graph, "is_fee")["config"]["rules"][0]["op"] = "~="
    graph["nodes"].append({"id": "x", "type": "email", "config": {}})
    issues = validate_graph(graph, ticket_catalogue())
    text = messages(issues)
    assert 'webhook "to_finance": config.timeout_seconds:' in text
    assert 'condition "is_fee": config.rules.0' in text
    assert "email" in text
    timeout_issue = next(i for i in issues if "timeout_seconds" in i.field)
    assert timeout_issue.node_id == "to_finance"
    assert timeout_issue.field == "nodes.3.config.timeout_seconds"


@pytest.mark.parametrize(
    ("field", "value", "problem"),
    [
        ("url", "ftp://example.test/x", "url must be an absolute http(s) URL"),
        ("url", "/relative/path", "url must be an absolute http(s) URL"),
        ("method", "TRACE", "method must be one of"),
    ],
)
def test_webhook_config(field: str, value: str, problem: str) -> None:
    graph = ticket_graph()
    node(graph, "to_support")["config"][field] = value
    assert problem in messages(validate_graph(graph, ticket_catalogue()))


def test_templated_url_and_method_are_checked_later() -> None:
    graph = ticket_graph()
    config = node(graph, "to_support")["config"]
    config["url"] = "{{trigger.payload.callback}}"
    config["method"] = "{{trigger.payload.method}}"
    assert validate_graph(graph, ticket_catalogue()) == []
    config["url"] = "http://localhost:8000/mock/refund?fail_first={{trigger.payload.fail_first}}"
    assert validate_graph(graph, ticket_catalogue()) == []


def test_validator_does_not_mutate_input() -> None:
    graph = ticket_graph()
    snapshot = copy.deepcopy(graph)
    validate_graph(graph, ticket_catalogue())
    assert graph == snapshot


@pytest.mark.parametrize(
    ("rule", "problem"),
    [
        ({"left": "", "op": "==", "right": "fee"}, "a rule has no field to check"),
        ({"left": "   ", "op": "==", "right": "fee"}, "a rule has no field to check"),
        (
            {"left": "{{trigger.payload.category}}", "op": "=="},
            "a rule has no value to compare with",
        ),
    ],
)
def test_incomplete_condition_cannot_be_published(rule: dict[str, Any], problem: str) -> None:
    graph = ticket_graph()
    node(graph, "is_fee")["config"]["rules"] = [{"logic": "AND", "rules": [rule]}]
    issues = validate_graph(graph, ticket_catalogue())
    assert f'condition "is_fee": {problem}' in messages(issues)
    assert issues[0].node_id == "is_fee"


def test_is_empty_needs_no_value() -> None:
    graph = ticket_graph()
    node(graph, "is_fee")["config"]["rules"] = [
        {"left": "{{trigger.payload.note}}", "op": "is_empty"}
    ]
    assert validate_graph(graph, ticket_catalogue()) == []


def test_task_context_templates_are_checked_like_any_other() -> None:
    graph = ticket_graph()
    node(graph, "review")["config"].update(
        instructions="Check {{trigger.payload.ticket_id}}",
        context=[
            {"label": "Student", "value": "{{trigger.payload.student_id}}"},
            {"label": "Bad", "value": "{{secrets.key}}"},
        ],
    )
    text = messages(validate_graph(graph, ticket_catalogue()))
    assert "{{secrets.key}} is not a supported path" in text
    assert "student_id" not in text
