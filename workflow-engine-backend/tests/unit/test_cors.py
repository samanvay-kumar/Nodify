from fastapi.testclient import TestClient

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
    response = preflight(client, FRONTEND_ORIGIN, "authorization,content-type")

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
