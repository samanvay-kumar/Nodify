import uuid

from fastapi.testclient import TestClient


def test_fail_first_fails_per_idempotency_key_then_succeeds(client: TestClient) -> None:
    key = {"X-Idempotency-Key": f"{uuid.uuid4()}:refund"}
    other = {"X-Idempotency-Key": f"{uuid.uuid4()}:refund"}

    statuses = [
        client.post("/mock/refund?fail_first=2", json={"a": 1}, headers=key).status_code
        for _ in range(3)
    ]

    assert statuses == [503, 503, 200]
    assert client.post("/mock/refund?fail_first=2", json={}, headers=other).status_code == 503


def test_echoes_the_body(client: TestClient) -> None:
    response = client.post(
        "/mock/finance", json={"ticket": "T-1"}, headers={"X-Webhook-Signature": "sha256=x"}
    )

    assert response.status_code == 200
    assert response.json()["received"] == {"ticket": "T-1"}
    assert response.json()["signed"] is True
