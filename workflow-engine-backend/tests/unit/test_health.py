from fastapi.testclient import TestClient


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_lists_health_and_error_schema(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()

    assert "/api/health" in spec["paths"]
    schemas = spec["components"]["schemas"]
    assert {"ErrorResponse", "ErrorBody", "ErrorDetail", "HealthResponse"} <= schemas.keys()
    health_responses = spec["paths"]["/api/health"]["get"]["responses"]
    assert health_responses["default"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorResponse"
    }
