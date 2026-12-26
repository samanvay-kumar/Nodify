"""Run context and `{{path}}` templates (ARCHITECTURE §6).

The context is ``{"trigger": {"payload": ...}, "nodes": {<id>: {"output": ...}}}``. Paths are
looked up segment by segment; nothing is ever evaluated, so user input cannot run as code.
"""

import json
import re
from collections.abc import Iterator
from typing import Any

PLACEHOLDER = re.compile(r"\{\{\s*([^{}\s]+)\s*\}\}")
_MISSING = object()

Context = dict[str, Any]


def initial_context(payload: dict[str, Any]) -> Context:
    return {"trigger": {"payload": payload}, "nodes": {}}


def with_node_output(context: Context, node_id: str, output: Any) -> Context:
    """A new context with the node's output added; the input context is left unchanged."""
    nodes = dict(context.get("nodes", {}))
    nodes[node_id] = {"output": output}
    return {**context, "nodes": nodes}


def is_supported_path(path: str) -> bool:
    """Only ``trigger.payload[.…]`` and ``nodes.<id>.output[.…]`` may be referenced."""
    parts = path.split(".")
    if parts[0] == "trigger":
        return len(parts) >= 2 and parts[1] == "payload"
    if parts[0] == "nodes":
        return len(parts) >= 3 and parts[1] != "" and parts[2] == "output"
    return False


def resolve(path: str, context: Context) -> Any:
    """The value at ``path``, or None when the path is unsupported or anything along it is missing.

    Numeric segments index into lists, so ``trigger.payload.items.0.sku`` works.
    """
    if not is_supported_path(path):
        return None
    value: Any = context
    for part in path.split("."):
        value = _child(value, part)
        if value is _MISSING:
            return None
    return value


def _child(value: Any, key: str) -> Any:
    if isinstance(value, dict):
        return value.get(key, _MISSING)
    if isinstance(value, list) and key.isdigit():
        index = int(key)
        return value[index] if index < len(value) else _MISSING
    return _MISSING


def render(value: Any, context: Context) -> Any:
    """Fill templates in strings, dicts and lists.

    A string that is exactly one placeholder becomes the raw resolved value, type kept (None
    when missing). Any other string is interpolated, with missing values as "".
    """
    if isinstance(value, str):
        return _render_string(value, context)
    if isinstance(value, dict):
        return {key: render(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [render(item, context) for item in value]
    return value


def _render_string(text: str, context: Context) -> Any:
    whole = PLACEHOLDER.fullmatch(text)
    if whole:
        return resolve(whole.group(1), context)
    return PLACEHOLDER.sub(lambda match: as_text(resolve(match.group(1), context)), text)


def as_text(value: Any) -> str:
    """How a value reads inside text and in string comparisons: JSON spelling for non-strings."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool | dict | list):
        return json.dumps(value, separators=(",", ":"), sort_keys=True)
    return str(value)


def template_paths(value: Any) -> Iterator[str]:
    """Every placeholder path inside strings, dicts and lists, in document order."""
    if isinstance(value, str):
        for match in PLACEHOLDER.finditer(value):
            yield match.group(1)
    elif isinstance(value, dict):
        for item in value.values():
            yield from template_paths(item)
    elif isinstance(value, list):
        for item in value:
            yield from template_paths(item)


def is_templated(text: str) -> bool:
    return PLACEHOLDER.search(text) is not None
