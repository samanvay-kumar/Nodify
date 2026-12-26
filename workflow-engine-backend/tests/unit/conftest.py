"""Shared fixtures for unit tests.

Every Settings object here is built from explicit values with ``_env_file=None``,
so the tests never read a developer's ``.env`` file.
"""

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

FRONTEND_ORIGIN = "http://localhost:5173"
TEST_ADMIN_URL = (
    "postgresql://neondb_owner:admin-pw@ep-test-1.eu.aws.neon.tech/neondb?sslmode=require"
)


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": TEST_ADMIN_URL,
        "jwt_secret": "x" * 32,
        "poll_token_secret": "p" * 32,
        "cors_origins": [FRONTEND_ORIGIN],
        "log_level": "INFO",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture
def app() -> FastAPI:
    return create_app(make_settings())


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)
