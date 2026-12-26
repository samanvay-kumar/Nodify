"""Masks credentials before values reach run history, audit records or logs."""

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MASK = "***"
_SENSITIVE_HEADERS = {"authorization", "proxy-authorization", "cookie", "set-cookie"}
_SENSITIVE_PARTS = ("token", "key", "secret", "password")
# /hooks/{tenant_id}/{hook_token}[/...]: the hook token authenticates the caller.
_HOOK_PATH = re.compile(r"^(/hooks/[^/?]+/)[^/?]+")


def is_sensitive_name(name: str) -> bool:
    lowered = name.lower()
    return lowered in _SENSITIVE_HEADERS or any(part in lowered for part in _SENSITIVE_PARTS)


def redact_headers(headers: Mapping[str, Any]) -> dict[str, Any]:
    return {name: MASK if is_sensitive_name(name) else value for name, value in headers.items()}


def redact_url(url: str) -> str:
    """Mask the password and any query value whose name looks like a credential."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return MASK
    netloc = parts.netloc
    if parts.password is not None:
        netloc = netloc.replace(f":{parts.password}@", f":{MASK}@", 1)
    query = urlencode(
        [
            (name, MASK if is_sensitive_name(name) else value)
            for name, value in parse_qsl(parts.query, keep_blank_values=True)
        ],
        safe="*{}",
    )
    return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))


def mask_hook_token(path: str) -> str:
    return _HOOK_PATH.sub(rf"\g<1>{MASK}", path)


def redact_graph(graph: Any) -> Any:
    """A copy of a workflow graph with sensitive webhook header values masked."""
    if not isinstance(graph, Mapping) or not isinstance(graph.get("nodes"), list):
        return graph
    nodes = []
    for node in graph["nodes"]:
        config = node.get("config") if isinstance(node, Mapping) else None
        if isinstance(config, Mapping) and isinstance(config.get("headers"), Mapping):
            node = {**node, "config": {**config, "headers": redact_headers(config["headers"])}}
        nodes.append(node)
    return {**graph, "nodes": nodes}
