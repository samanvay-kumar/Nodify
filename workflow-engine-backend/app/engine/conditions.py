"""Condition evaluation over structured JSON rules (ARCHITECTURE §6). Pure; never parses text."""

import math
from collections.abc import Mapping
from typing import Any

from app.engine.templates import Context, as_text, render

OPERATORS = ("==", "!=", ">", ">=", "<", "<=", "contains", "starts_with", "is_empty")


def evaluate(expr: Mapping[str, Any], context: Context) -> bool:
    """``{"logic": "AND"|"OR", "rules": [rule | group]}``; a group has the same shape.

    The graph validator guarantees the shape before publish, so a malformed expression here is
    a programming error and raises.
    """
    logic = expr["logic"]
    results = (_evaluate_item(item, context) for item in expr["rules"])
    if logic == "AND":
        return all(results)
    if logic == "OR":
        return any(results)
    raise ValueError(f"unknown logic {logic!r}")


def _evaluate_item(item: Mapping[str, Any], context: Context) -> bool:
    if "rules" in item:
        return evaluate(item, context)
    left = render(item.get("left"), context)
    right = render(item.get("right"), context)
    return compare(left, item["op"], right)


def compare(left: Any, op: str, right: Any) -> bool:
    if op == "is_empty":
        return left is None or left in ("", [], {})
    if op not in OPERATORS:
        raise ValueError(f"unknown operator {op!r}")
    if left is None or right is None:
        return op == "!="
    if op == "contains":
        return _contains(left, right)
    if op == "starts_with":
        return isinstance(left, str) and left.startswith(as_text(right))

    left_number, right_number = _as_number(left), _as_number(right)
    if left_number is not None and right_number is not None:
        return _ordered(left_number, op, right_number)
    return _ordered(as_text(left), op, as_text(right))


def _contains(left: Any, right: Any) -> bool:
    if isinstance(left, str):
        return as_text(right) in left
    if isinstance(left, list):
        return any(compare(item, "==", right) for item in left)
    return False


def _ordered(left: Any, op: str, right: Any) -> bool:
    match op:
        case "==":
            return left == right
        case "!=":
            return left != right
        case ">":
            return left > right
        case ">=":
            return left >= right
        case "<":
            return left < right
        case "<=":
            return left <= right
    raise ValueError(f"operator {op!r} is not an ordering")


def _as_number(value: Any) -> float | None:
    # bool is an int subclass, but true/false are not numbers to a workflow author.
    if isinstance(value, bool):
        return None
    if not isinstance(value, int | float | str):
        return None
    try:
        number = float(value.strip() if isinstance(value, str) else value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def explain(recorded: Mapping[str, Any], result: bool) -> dict[str, Any] | None:
    """Per-rule outcomes for a condition step, from the expression as recorded with its values.

    ``recorded`` is the step input: the rule tree after template resolution, so each side holds the
    value the run actually compared. Rules are compared again with the same ``compare`` and in the
    same short-circuit order as ``evaluate``; rules the evaluator never reached are ``None``. The
    values are never rendered again, so text in a payload cannot act as a template here. Returns
    None when the tree cannot be read or does not reproduce the recorded result.
    """
    try:
        tree = _explain_group(recorded)
    except (KeyError, TypeError, ValueError):
        return None
    return tree if tree["result"] is result else None


def _explain_group(group: Mapping[str, Any]) -> dict[str, Any]:
    logic = group["logic"]
    if logic not in ("AND", "OR"):
        raise ValueError(f"unknown logic {logic!r}")
    outcome: bool | None = None
    items = []
    for item in group["rules"]:
        if outcome is not None:
            items.append(_unevaluated(item))
            continue
        explained = _explain_group(item) if "rules" in item else _explain_rule(item)
        items.append(explained)
        if explained["result"] is (logic == "OR"):
            outcome = explained["result"]
    return {
        "logic": logic,
        "result": outcome if outcome is not None else logic == "AND",
        "rules": items,
    }


def _explain_rule(rule: Mapping[str, Any]) -> dict[str, Any]:
    left, right = rule.get("left"), rule.get("right")
    return {
        "left": left,
        "op": rule["op"],
        "right": right,
        "result": compare(left, rule["op"], right),
    }


def _unevaluated(item: Mapping[str, Any]) -> dict[str, Any]:
    if "rules" in item:
        return {
            "logic": item["logic"],
            "result": None,
            "rules": [_unevaluated(i) for i in item["rules"]],
        }
    return {"left": item.get("left"), "op": item["op"], "right": item.get("right"), "result": None}
