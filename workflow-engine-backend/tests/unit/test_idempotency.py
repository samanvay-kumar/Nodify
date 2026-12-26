import uuid

from pydantic import SecretStr

from app.core.security import poll_token, verify_poll_token
from app.services.trigger_service import (
    ExistingRun,
    IdempotencyDecision,
    decide_idempotency,
    payload_hash,
)

TENANT = uuid.uuid4()
WORKFLOW = uuid.uuid4()
HASH = payload_hash({"ticket_id": "T-1", "category": "fee"})


def test_no_existing_run_creates() -> None:
    assert decide_idempotency(None, TENANT, WORKFLOW, HASH) is IdempotencyDecision.CREATE


def test_same_payload_returns_the_existing_run() -> None:
    existing = ExistingRun(TENANT, WORKFLOW, HASH)
    assert (
        decide_idempotency(existing, TENANT, WORKFLOW, HASH) is IdempotencyDecision.RETURN_EXISTING
    )


def test_different_payload_conflicts() -> None:
    existing = ExistingRun(TENANT, WORKFLOW, payload_hash({"ticket_id": "T-2"}))
    assert decide_idempotency(existing, TENANT, WORKFLOW, HASH) is IdempotencyDecision.CONFLICT


def test_same_key_on_another_workflow_or_tenant_creates() -> None:
    other_workflow = ExistingRun(TENANT, uuid.uuid4(), HASH)
    other_tenant = ExistingRun(uuid.uuid4(), WORKFLOW, HASH)
    assert decide_idempotency(other_workflow, TENANT, WORKFLOW, HASH) is IdempotencyDecision.CREATE
    assert decide_idempotency(other_tenant, TENANT, WORKFLOW, HASH) is IdempotencyDecision.CREATE


def test_payload_hash_ignores_key_order_and_whitespace() -> None:
    assert payload_hash({"a": 1, "b": {"c": [1, 2]}}) == payload_hash({"b": {"c": [1, 2]}, "a": 1})
    assert payload_hash({"a": "é"}) != payload_hash({"a": "e"})
    assert len(HASH) == 64


def test_poll_token_is_derived_per_run_and_verifiable() -> None:
    secret = SecretStr("p" * 32)
    run_id = uuid.uuid4()
    token = poll_token(secret, run_id)

    assert token == poll_token(secret, run_id)
    assert "=" not in token
    assert len(token) == 43
    assert verify_poll_token(secret, run_id, token)
    assert not verify_poll_token(secret, uuid.uuid4(), token)
    assert not verify_poll_token(SecretStr("q" * 32), run_id, token)
