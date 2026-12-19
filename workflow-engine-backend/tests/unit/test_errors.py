import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import AppError
from app.schemas.errors import ErrorDetail


class SignupBody(BaseModel):
    email: str


@pytest.fixture
def app_with_test_routes(app: FastAPI) -> FastAPI:
    @app.post("/test/validate")
    def validate(body: SignupBody) -> dict[str, str]:
        return {"email": body.email}

    @app.get("/test/conflict")
    def conflict() -> None:
        raise AppError(
            409, "conflict", "Already exists", [ErrorDetail(field="name", message="taken")]
        )

    @app.get("/test/crash")
    def crash() -> None:
        raise RuntimeError("secret-value-in-message")

    return app


@pytest.fixture
def test_client(app_with_test_routes: FastAPI) -> TestClient:
    return TestClient(app_with_test_routes, raise_server_exceptions=False)


def test_unknown_route_uses_error_shape(client: TestClient) -> None:
    response = client.get("/api/does-not-exist")

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Not Found", "details": []}
    }


def test_wrong_method_uses_error_shape(client: TestClient) -> None:
    response = client.post("/api/health")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
    assert response.headers["allow"] == "GET"


def test_validation_error_maps_to_field_details(test_client: TestClient) -> None:
    response = test_client.post("/test/validate", json={})

    assert response.status_code == 422
    assert response.json() == {
        "error": {
            "code": "validation_error",
            "message": "Request validation failed",
            "details": [{"field": "email", "message": "Field required"}],
        }
    }


def test_malformed_json_body_is_a_validation_error(test_client: TestClient) -> None:
    response = test_client.post(
        "/test/validate", content=b"{not json", headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["field"] == "body"


def test_app_error_passes_through(test_client: TestClient) -> None:
    response = test_client.get("/test/conflict")

    assert response.status_code == 409
    assert response.json() == {
        "error": {
            "code": "conflict",
            "message": "Already exists",
            "details": [{"field": "name", "message": "taken"}],
        }
    }


def test_unhandled_exception_hides_cause(
    test_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        response = test_client.get("/test/crash")

    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "internal_error", "message": "Internal server error", "details": []}
    }
    assert "secret-value-in-message" not in response.text
    assert "secret-value-in-message" not in caplog.text
    [record] = [r for r in caplog.records if r.getMessage() == "request.unhandled_error"]
    assert record.levelno == logging.ERROR
    assert record.event_fields["error_type"] == "RuntimeError"
    assert record.event_fields["path"] == "/test/crash"
    assert record.event_fields["where"].endswith(":crash")


def test_unhandled_exception_response_keeps_cors_header(test_client: TestClient) -> None:
    response = test_client.get("/test/crash", headers={"Origin": "http://localhost:5173"})

    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
