import hashlib
import hmac
import uuid

from app.engine.graph import WebhookNode
from app.engine.handlers.webhook import run_webhook
from app.engine.simulate import InMemoryUsers
from app.engine.steps import HttpResponse, OutboundRequest, StepEnv, StepKind
from app.engine.templates import initial_context

RUN_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
SECRET = "tenant-signing-secret"


def webhook(**config) -> WebhookNode:
    return WebhookNode.model_validate(
        {"id": "hook", "type": "webhook", "config": {"url": "https://example.test/x", **config}}
    )


def env(sent: list[OutboundRequest], status: int = 200, attempt: int = 1) -> StepEnv:
    def sender(request: OutboundRequest) -> HttpResponse:
        sent.append(request)
        return HttpResponse(status, {"received": True})

    return StepEnv(RUN_ID, SECRET, sender, InMemoryUsers(), attempt)


def test_request_is_rendered_signed_and_keyed() -> None:
    sent: list[OutboundRequest] = []
    node = webhook(
        method="{{trigger.payload.verb}}",
        url="https://example.test/t/{{trigger.payload.id}}",
        headers={"X-Count": "{{trigger.payload.n}}"},
        body={"id": "{{trigger.payload.id}}"},
    )
    context = initial_context({"verb": "put", "id": "A1", "n": 3})

    result = run_webhook(node, context, env(sent))

    assert result.kind is StepKind.ADVANCE
    request = sent[0]
    assert (request.method, request.url) == ("PUT", "https://example.test/t/A1")
    assert request.content == b'{"id":"A1"}'
    assert request.headers["X-Count"] == "3"
    assert request.headers["X-Idempotency-Key"] == f"{RUN_ID}:hook"
    expected = hmac.new(SECRET.encode(), request.content, hashlib.sha256).hexdigest()
    assert request.headers["X-Webhook-Signature"] == f"sha256={expected}"


def test_stored_input_redacts_credentials_and_omits_the_signature() -> None:
    sent: list[OutboundRequest] = []
    node = webhook(
        url="https://user:pw@example.test/x?api_key=abc&page=2",
        headers={"Authorization": "Bearer s3cret", "X-Api-Token": "t", "Accept": "text/plain"},
    )

    result = run_webhook(node, initial_context({}), env(sent))

    headers = result.input["headers"]
    assert headers["Authorization"] == "***"
    assert headers["X-Api-Token"] == "***"
    assert headers["Accept"] == "text/plain"
    assert "X-Webhook-Signature" not in headers
    assert result.input["url"] == "https://user:***@example.test/x?api_key=***&page=2"
    assert "s3cret" not in str(result.input)


def test_caller_cannot_override_signature_headers() -> None:
    sent: list[OutboundRequest] = []
    node = webhook(headers={"X-Webhook-Signature": "forged", "x-idempotency-key": "mine"})

    run_webhook(node, initial_context({}), env(sent))

    assert sent[0].headers["X-Webhook-Signature"].startswith("sha256=")
    assert "x-idempotency-key" not in sent[0].headers


def test_rendering_errors_fail_without_retry_or_request() -> None:
    sent: list[OutboundRequest] = []
    for node in (
        webhook(url="{{trigger.payload.missing}}"),
        webhook(method="{{trigger.payload.verb}}"),
        webhook(headers={"X-Obj": "{{trigger.payload.obj}}"}),
    ):
        result = run_webhook(node, initial_context({"verb": "TRACE", "obj": {}}), env(sent))
        assert result.kind is StepKind.FAIL
        assert result.handle == "failure"
    assert sent == []


def test_non_2xx_retries_until_the_last_attempt() -> None:
    node = webhook(max_attempts=2, backoff_seconds=4)

    first = run_webhook(node, initial_context({}), env([], status=500, attempt=1))
    last = run_webhook(node, initial_context({}), env([], status=500, attempt=2))

    assert (first.kind, first.retry_in_seconds, first.attempts) == (StepKind.RETRY, 4, 1)
    assert (last.kind, last.handle, last.attempts) == (StepKind.FAIL, "failure", 2)
    assert last.error == {"message": "HTTP 500", "status_code": 500}


def test_get_sends_no_body() -> None:
    sent: list[OutboundRequest] = []
    run_webhook(webhook(method="GET", body={"a": 1}), initial_context({}), env(sent))
    assert sent[0].content is None
