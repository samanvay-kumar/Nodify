"""App factory behaviour: health, OpenAPI and CORS."""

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


FRONTEND_ORIGIN = "http://localhost:5173"  # the origin the conftest app allows


def preflight(client: TestClient, origin: str, request_headers: str = "authorization"):
    return client.options(
        "/api/health",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": request_headers,
        },
    )


def test_cors_allows_configured_origin(client: TestClient) -> None:
    response = preflight(client, FRONTEND_ORIGIN, "authorization,content-type,idempotency-key")

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == FRONTEND_ORIGIN
    assert "access-control-allow-credentials" not in response.headers


def test_cors_rejects_other_origin(client: TestClient) -> None:
    response = preflight(client, "http://evil.test")

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_cors_rejects_unlisted_request_header(client: TestClient) -> None:
    response = preflight(client, FRONTEND_ORIGIN, "x-custom")

    assert response.status_code == 400


def test_simple_request_from_other_origin_gets_no_cors_header(client: TestClient) -> None:
    response = client.get("/api/health", headers={"Origin": "http://evil.test"})

    assert "access-control-allow-origin" not in response.headers


def test_cors_exposes_content_disposition_for_downloads(client: TestClient) -> None:
    response = client.get("/api/health", headers={"Origin": FRONTEND_ORIGIN})

    assert response.headers["access-control-expose-headers"] == "Content-Disposition"
