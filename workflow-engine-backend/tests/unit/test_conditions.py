from typing import Any

import pytest

from app.engine.conditions import compare, evaluate
from app.engine.templates import initial_context

CONTEXT = initial_context(
    {"category": "fee", "days": "5", "amount": 10, "tags": ["urgent", "fee"], "note": "", "x": None}
)


def rule(left: Any, op: str, right: Any = None) -> dict[str, Any]:
    return {"logic": "AND", "rules": [{"left": left, "op": op, "right": right}]}


@pytest.mark.parametrize(
    ("left", "op", "right", "expected"),
    [
        ("{{trigger.payload.category}}", "==", "fee", True),
        ("{{trigger.payload.category}}", "!=", "fee", False),
        ("{{trigger.payload.days}}", ">", 3, True),
        ("{{trigger.payload.days}}", ">=", "5", True),
        ("{{trigger.payload.amount}}", "<", "9", False),
        ("{{trigger.payload.amount}}", "<=", 10, True),
        ("{{trigger.payload.tags}}", "contains", "urgent", True),
        ("{{trigger.payload.category}}", "starts_with", "fe", True),
        ("{{trigger.payload.note}}", "is_empty", None, True),
    ],
)
def test_every_operator(left: Any, op: str, right: Any, expected: bool) -> None:
    assert evaluate(rule(left, op, right), CONTEXT) is expected


def test_numbers_compare_numerically_when_both_sides_parse() -> None:
    assert compare("10", ">", "9") is True  # as strings "10" < "9"
    assert compare(" 2.50 ", "==", 2.5) is True
    assert compare("1e2", "==", 100) is True


def test_otherwise_strings_compare_as_text() -> None:
    assert compare("apple", "<", "banana") is True
    assert compare("10", ">", "abc") is False  # "10" < "abc" as text
    assert compare(True, "==", "true") is True  # booleans are not numbers
    assert compare("nan", "==", "nan") is True  # not finite, so compared as text


def test_contains_on_strings_and_lists() -> None:
    assert compare("refund requested", "contains", "refund") is True
    assert compare([1, 2, 3], "contains", "2") is True
    assert compare({"a": 1}, "contains", "a") is False


@pytest.mark.parametrize("empty", [None, "", [], {}])
def test_is_empty_values(empty: Any) -> None:
    assert compare(empty, "is_empty", "ignored") is True


@pytest.mark.parametrize("value", [0, False, " ", [0], {"a": None}])
def test_is_empty_false_for_present_values(value: Any) -> None:
    assert compare(value, "is_empty", None) is False


@pytest.mark.parametrize("op", ["==", ">", ">=", "<", "<=", "contains", "starts_with"])
def test_missing_path_is_false_for_everything_but_not_equal(op: str) -> None:
    assert evaluate(rule("{{trigger.payload.missing}}", op, "x"), CONTEXT) is False


def test_missing_path_is_not_equal_and_empty() -> None:
    assert evaluate(rule("{{trigger.payload.missing}}", "!=", "x"), CONTEXT) is True
    assert evaluate(rule("{{trigger.payload.missing}}", "is_empty"), CONTEXT) is True


def test_nested_and_or() -> None:
    # days > 3 AND (category == refund OR tags contains urgent)
    expr = {
        "logic": "AND",
        "rules": [
            {"left": "{{trigger.payload.days}}", "op": ">", "right": 3},
            {
                "logic": "OR",
                "rules": [
                    {"left": "{{trigger.payload.category}}", "op": "==", "right": "refund"},
                    {"left": "{{trigger.payload.tags}}", "op": "contains", "right": "urgent"},
                ],
            },
        ],
    }
    assert evaluate(expr, CONTEXT) is True
    expr["rules"][1]["logic"] = "AND"
    assert evaluate(expr, CONTEXT) is False


def test_both_sides_can_use_templates() -> None:
    context = initial_context({"limit": 5, "requested": 7})
    assert evaluate(
        rule("{{trigger.payload.requested}}", ">", "{{trigger.payload.limit}}"), context
    )
