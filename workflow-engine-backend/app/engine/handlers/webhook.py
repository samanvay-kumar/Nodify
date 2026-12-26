"""Webhook node: render, validate, sign and send one attempt (ARCHITECTURE §7).

One call makes one attempt. Retries are not slept here: the result says RETRY and the runner
re-queues the run, so a worker never waits out a backoff.
"""

import hashlib
import hmac
import json
from typing import Any

import httpx

from app.core.redaction import redact_headers, redact_url
from app.engine.graph import WebhookNode, method_problem, url_problem
from app.engine.steps import (
    HttpResponse,
    HttpTransportError,
    OutboundRequest,
    StepEnv,
    StepKind,
    StepResult,
)
from app.engine.templates import Context, render

SIGNATURE_HEADER = "X-Webhook-Signature"
IDEMPOTENCY_HEADER = "X-Idempotency-Key"
_RESERVED_HEADERS = {SIGNATURE_HEADER.lower(), IDEMPOTENCY_HEADER.lower()}
_MAX_RESPONSE_BYTES = 64 * 1024


class WebhookConfigError(ValueError):
    """The rendered config cannot be sent. Not retried: another attempt would render the same."""


def run_webhook(node: WebhookNode, context: Context, env: StepEnv) -> StepResult:
    config = node.config
    try:
        request = build_request(node, context, env)
    except WebhookConfigError as exc:
        return StepResult(
            kind=StepKind.FAIL,
            handle="failure",
            output={"status_code": None, "body": None, "attempts": env.attempt},
            error={"message": str(exc)},
            input=_shown_config(config.method, config.url, config.headers, config.body, node),
            attempts=env.attempt,
        )

    sent_body = json.loads(request.content) if request.content else None
    shown = _shown_config(request.method, request.url, request.headers, sent_body, node)
    try:
        response = env.http(request)
    except HttpTransportError as exc:
        status_code, body, message = None, None, str(exc)
    else:
        status_code, body = response.status_code, response.body
        message = f"HTTP {status_code}"

    output = {"status_code": status_code, "body": body, "attempts": env.attempt}
    if status_code is not None and 200 <= status_code < 300:
        return StepResult(
            StepKind.ADVANCE, handle="success", output=output, input=shown, attempts=env.attempt
        )
    error = {"message": message, "status_code": status_code}
    if env.attempt < config.max_attempts:
        return StepResult(
            StepKind.RETRY,
            output=output,
            error=error,
            input=shown,
            attempts=env.attempt,
            retry_in_seconds=config.backoff_seconds,
        )
    return StepResult(
        StepKind.FAIL,
        handle="failure",
        output=output,
        error=error,
        input=shown,
        attempts=env.attempt,
    )


def build_request(node: WebhookNode, context: Context, env: StepEnv) -> OutboundRequest:
    config = node.config
    method = render(config.method, context)
    if not isinstance(method, str) or (problem := method_problem(method)):
        raise WebhookConfigError(f"method {problem or 'must be text'} after rendering")
    method = method.upper()

    url = render(config.url, context)
    if not isinstance(url, str) or (problem := url_problem(url)):
        raise WebhookConfigError(f"url {problem or 'must be text'} after rendering")

    headers: dict[str, str] = {}
    for name, template in config.headers.items():
        value = render(template, context)
        if isinstance(value, int | float) and not isinstance(value, bool):
            value = str(value)
        if not isinstance(value, str):
            raise WebhookConfigError(f'header "{name}" must render to text')
        if name.lower() not in _RESERVED_HEADERS:
            headers[name] = value

    body = render(config.body, context)
    content = None
    if body is not None and method != "GET":
        content = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()
        if not any(name.lower() == "content-type" for name in headers):
            headers["Content-Type"] = "application/json"

    headers[IDEMPOTENCY_HEADER] = f"{env.run_id}:{node.id}"
    headers[SIGNATURE_HEADER] = sign(env.signing_secret, content or b"")
    return OutboundRequest(method, url, headers, content, config.timeout_seconds)


def sign(secret: str, content: bytes) -> str:
    """``sha256=<hex HMAC of the exact body bytes>``, so receivers can verify the sender."""
    digest = hmac.new(secret.encode(), content, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _shown_config(
    method: str, url: str, headers: dict[str, Any], body: Any, node: WebhookNode
) -> dict[str, Any]:
    visible = {name: value for name, value in headers.items() if name != SIGNATURE_HEADER}
    return {
        "method": method,
        "url": redact_url(url),
        "headers": redact_headers(visible),
        "body": body,
        "max_attempts": node.config.max_attempts,
        "timeout_seconds": node.config.timeout_seconds,
    }


def send_with_httpx(request: OutboundRequest) -> HttpResponse:
    """The production sender. Redirects are not followed: the configured URL is the target."""
    try:
        with (
            httpx.Client(timeout=request.timeout_seconds, follow_redirects=False) as client,
            client.stream(
                request.method, request.url, headers=request.headers, content=request.content
            ) as response,
        ):
            raw = bytearray()
            for chunk in response.iter_bytes():
                raw.extend(chunk)
                if len(raw) >= _MAX_RESPONSE_BYTES:
                    break
            return HttpResponse(response.status_code, _parse_body(bytes(raw[:_MAX_RESPONSE_BYTES])))
    except httpx.TimeoutException as exc:
        raise HttpTransportError(f"timed out after {request.timeout_seconds:g}s") from exc
    except httpx.HTTPError as exc:
        raise HttpTransportError(f"request failed ({type(exc).__name__})") from exc


def _parse_body(raw: bytes) -> Any:
    if not raw:
        return None
    text = raw.decode(errors="replace")
    try:
        return json.loads(text)
    except ValueError:
        return text
