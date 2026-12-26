import logging
from datetime import timedelta

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import update

from app.api.deps import PlatformAdminDep, TenantContextDep
from app.core.config import DatabaseSettings, Settings
from app.core.db import Database
from app.core.security import TokenClaims, create_access_token
from app.main import create_app
from app.models import Tenant, User
from tests.integration.conftest import PASSWORD, Factory, rendered_logs

JWT_SECRET = "j" * 32


@pytest.fixture
def client(db_settings: DatabaseSettings, db: Database) -> TestClient:
    settings = Settings(
        _env_file=None,
        database_url=db_settings.database_url.get_secret_value(),
        jwt_secret=JWT_SECRET,
        poll_token_secret="p" * 32,
        cors_origins="http://localhost:5173",
    )
    app = create_app(settings, database=db)

    # Probe routes exercise the shared dependencies until M5 adds real routes that use them.
    probe = APIRouter(prefix="/api/probe")

    @probe.get("/tenant")
    def tenant_probe(ctx: TenantContextDep) -> dict[str, str]:
        return {"tenant_id": str(ctx.tenant.id), "user_id": str(ctx.user.id)}

    @probe.get("/platform")
    def platform_probe(admin: PlatformAdminDep) -> dict[str, str]:
        return {"admin_id": str(admin.id)}

    app.include_router(probe)
    # Not a context manager: the lifespan would dispose the session-wide Database.
    return TestClient(app)


def _login(client: TestClient, email: str, password: str = PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _error_code(response) -> str:
    return response.json()["error"]["code"]


def test_tenant_user_login_and_me(client: TestClient, make: Factory) -> None:
    tenant = make.tenant("Acme")
    user = make.user(tenant, "ana@acme.test", role="member")

    response = _login(client, "  Ana@Acme.TEST ")

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"] == {
        "kind": "tenant_user",
        "id": str(user.id),
        "email": "ana@acme.test",
        "name": "Test User",
        "role": "member",
        "tenant": {"id": str(tenant.id), "name": "Acme", "timezone": "UTC"},
    }
    me = client.get("/api/auth/me", headers=_bearer(body["access_token"]))
    assert me.status_code == 200
    assert me.json() == body["user"]


def test_platform_admin_login_and_me(client: TestClient, make: Factory) -> None:
    admin = make.platform_admin("root@platform.test")

    response = _login(client, "root@platform.test")

    assert response.status_code == 200
    assert response.json()["user"] == {
        "kind": "platform_admin",
        "id": str(admin.id),
        "email": "root@platform.test",
    }
    token = response.json()["access_token"]
    assert client.get("/api/auth/me", headers=_bearer(token)).json()["kind"] == "platform_admin"


@pytest.mark.parametrize(
    ("email", "password"),
    [("ana@acme.test", "wrong-password"), ("nobody@acme.test", PASSWORD)],
    ids=["wrong-password", "unknown-email"],
)
def test_bad_credentials_get_one_answer(
    client: TestClient, make: Factory, email: str, password: str
) -> None:
    make.user(make.tenant("Acme"), "ana@acme.test")

    response = _login(client, email, password)

    assert response.status_code == 401
    assert response.json()["error"] == {
        "code": "invalid_credentials",
        "message": "Email or password is incorrect",
        "details": [],
    }


def test_inactive_user_is_told_only_after_the_password_verifies(
    client: TestClient, make: Factory
) -> None:
    make.user(make.tenant("Acme"), "ana@acme.test", is_active=False)

    assert _error_code(_login(client, "ana@acme.test", "wrong-password")) == "invalid_credentials"
    response = _login(client, "ana@acme.test")
    assert response.status_code == 403
    assert _error_code(response) == "user_inactive"


def test_suspended_tenant_is_told_only_after_the_password_verifies(
    client: TestClient, make: Factory
) -> None:
    make.user(make.tenant("Acme", status="suspended"), "ana@acme.test")

    assert _error_code(_login(client, "ana@acme.test", "wrong-password")) == "invalid_credentials"
    response = _login(client, "ana@acme.test")
    assert response.status_code == 403
    assert _error_code(response) == "tenant_suspended"


def test_email_in_both_tables_with_both_passwords_is_rejected_and_logged(
    client: TestClient, make: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    make.user(make.tenant("Acme"), "twin@acme.test")
    make.platform_admin("twin@acme.test")

    with caplog.at_level(logging.INFO):
        response = _login(client, "twin@acme.test")

    assert response.status_code == 401
    assert _error_code(response) == "invalid_credentials"
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert [r.getMessage().split()[0] for r in warnings] == ["auth.login_ambiguous"]
    assert "twin@acme.test" not in rendered_logs(caplog)


def test_email_in_both_tables_logs_in_whichever_password_matches(
    client: TestClient, make: Factory
) -> None:
    make.user(make.tenant("Acme"), "twin@acme.test", password="user-password")
    make.platform_admin("twin@acme.test", password="admin-password")

    as_user = _login(client, "twin@acme.test", "user-password")
    as_admin = _login(client, "twin@acme.test", "admin-password")

    assert as_user.json()["user"]["kind"] == "tenant_user"
    assert as_admin.json()["user"]["kind"] == "platform_admin"


def test_login_logs_hold_no_email_or_password(
    client: TestClient, make: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    make.user(make.tenant("Acme"), "ana@acme.test")

    with caplog.at_level(logging.DEBUG):
        _login(client, "ana@acme.test")
        _login(client, "ana@acme.test", "Wrong-horse-1")

    events = [r.getMessage().split()[0] for r in caplog.records if r.name.startswith("app.")]
    assert events == ["auth.login_succeeded", "auth.login_rejected"]
    logs = rendered_logs(caplog)
    assert "reason=invalid_credentials" in logs
    for secret in ("ana@acme.test", PASSWORD, "Wrong-horse-1"):
        assert secret not in logs


def test_tenant_context_comes_from_the_token(client: TestClient, make: Factory) -> None:
    tenant = make.tenant("Acme")
    user = make.user(tenant, "ana@acme.test")
    token = _login(client, "ana@acme.test").json()["access_token"]

    response = client.get("/api/probe/tenant", headers=_bearer(token))

    assert response.json() == {"tenant_id": str(tenant.id), "user_id": str(user.id)}


def test_tokens_only_open_their_own_kind_of_route(client: TestClient, make: Factory) -> None:
    make.user(make.tenant("Acme"), "ana@acme.test")
    make.platform_admin("root@platform.test")
    user_token = _login(client, "ana@acme.test").json()["access_token"]
    admin_token = _login(client, "root@platform.test").json()["access_token"]

    assert client.get("/api/probe/platform", headers=_bearer(admin_token)).status_code == 200
    assert client.get("/api/probe/tenant", headers=_bearer(user_token)).status_code == 200
    for path, token in (("/api/probe/tenant", admin_token), ("/api/probe/platform", user_token)):
        response = client.get(path, headers=_bearer(token))
        assert response.status_code == 403
        assert _error_code(response) == "forbidden"


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer not-a-jwt"}, {"Authorization": "Basic abc"}],
    ids=["none", "garbage", "wrong-scheme"],
)
def test_requests_without_a_valid_token_are_unauthorised(
    client: TestClient, headers: dict[str, str]
) -> None:
    response = client.get("/api/auth/me", headers=headers)

    assert response.status_code == 401
    assert _error_code(response) == "unauthorized"


def test_token_for_another_tenant_finds_no_user(client: TestClient, make: Factory) -> None:
    acme_user = make.user(make.tenant("Acme"), "ana@acme.test")
    globex = make.tenant("Globex")
    # A correctly signed token pairing Acme's user with Globex: RLS hides the user.
    forged = create_access_token(
        TokenClaims(acme_user.id, "tenant", globex.id), SecretStr(JWT_SECRET), timedelta(minutes=5)
    )

    response = client.get("/api/probe/tenant", headers=_bearer(forged))

    assert response.status_code == 401


def test_changes_after_login_take_effect_on_the_next_request(
    client: TestClient, make: Factory, db: Database
) -> None:
    tenant = make.tenant("Acme")
    user = make.user(tenant, "ana@acme.test")
    token = _login(client, "ana@acme.test").json()["access_token"]

    with db.platform_session() as session, session.begin():
        session.execute(update(Tenant).where(Tenant.id == tenant.id).values(status="suspended"))
    response = client.get("/api/probe/tenant", headers=_bearer(token))
    assert response.status_code == 403
    assert _error_code(response) == "tenant_suspended"

    with db.platform_session() as session, session.begin():
        session.execute(update(Tenant).where(Tenant.id == tenant.id).values(status="active"))
    with db.tenant_session(tenant.id) as session, session.begin():
        session.execute(update(User).where(User.id == user.id).values(is_active=False))
    response = client.get("/api/probe/tenant", headers=_bearer(token))
    assert response.status_code == 401
