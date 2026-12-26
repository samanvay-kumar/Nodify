"""Platform super admin API: create, suspend, activate and delete tenants."""

import logging

import pytest
from fastapi.testclient import TestClient

from app.models import PlatformAdmin
from tests.graphs import ticket_graph
from tests.integration.conftest import Factory, bearer, error_code, rendered_logs

NEW_TENANT = {
    "name": "Acme HR",
    "timezone": "Asia/Kolkata",
    "admin": {"email": "Hana@Acme.test", "name": "Hana", "password": "first-admin-pw"},
}


@pytest.fixture
def root(make: Factory) -> PlatformAdmin:
    return make.platform_admin("root@platform.test")


def test_create_tenant_with_first_admin(api: TestClient, root: PlatformAdmin) -> None:
    created = api.post("/api/platform/tenants", json=NEW_TENANT, headers=bearer(root))

    assert created.status_code == 201
    body = created.json()
    assert (body["tenant"]["name"], body["tenant"]["status"]) == ("Acme HR", "active")
    assert (body["admin"]["email"], body["admin"]["role"]) == ("hana@acme.test", "admin")

    login = api.post(
        "/api/auth/login", json={"email": "hana@acme.test", "password": "first-admin-pw"}
    )
    assert login.status_code == 200
    token = {"Authorization": f"Bearer {login.json()['access_token']}"}
    audit = api.get("/api/audit-logs?actor_type=platform_admin", headers=token).json()
    assert {(e["entity"], e["actor_id"]) for e in audit["items"]} == {
        ("tenant", str(root.id)),
        ("user", str(root.id)),
    }

    again = api.post("/api/platform/tenants", json=NEW_TENANT, headers=bearer(root))
    assert (again.status_code, error_code(again)) == (409, "email_taken")
    listed = api.get("/api/platform/tenants", headers=bearer(root)).json()
    assert [t["name"] for t in listed] == ["Acme HR"]


def test_platform_routes_reject_tenant_tokens(api: TestClient, make: Factory) -> None:
    tenant = make.tenant("Acme")
    admin = make.user(tenant, role="admin")

    assert api.get("/api/platform/tenants", headers=bearer(admin)).status_code == 403


def test_suspend_blocks_logins_and_triggers_until_activated(
    api: TestClient, root: PlatformAdmin, make: Factory
) -> None:
    tenant = make.tenant("Acme")
    user = make.user(tenant, "ana@acme.test")
    workflow = make.published_workflow(tenant, user, ticket_graph())
    hook = f"/hooks/{tenant.id}/{workflow.hook_token}"

    suspended = api.post(f"/api/platform/tenants/{tenant.id}/suspend", headers=bearer(root))
    assert suspended.json()["status"] == "suspended"
    assert api.post(hook, json={}).status_code == 423
    assert api.get("/api/users", headers=bearer(user)).status_code == 403

    api.post(f"/api/platform/tenants/{tenant.id}/activate", headers=bearer(root))
    assert api.post(hook, json={}).status_code == 202
    missing = api.post(
        "/api/platform/tenants/00000000-0000-4000-8000-000000000000/suspend",
        headers=bearer(root),
    )
    assert missing.status_code == 404


def test_delete_removes_the_tenant_and_logs_who_did_it(
    api: TestClient, root: PlatformAdmin, make: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    tenant = make.tenant("Acme")
    user = make.user(tenant)
    survivor = make.tenant("Globex")

    with caplog.at_level(logging.INFO):
        deleted = api.delete(f"/api/platform/tenants/{tenant.id}", headers=bearer(root))

    assert deleted.status_code == 204
    assert [t["id"] for t in api.get("/api/platform/tenants", headers=bearer(root)).json()] == [
        str(survivor.id)
    ]
    assert api.get("/api/users", headers=bearer(user)).status_code == 401
    assert f"tenant.deleted tenant_id={tenant.id} platform_admin_id={root.id}" in rendered_logs(
        caplog
    )
    assert api.delete(f"/api/platform/tenants/{tenant.id}", headers=bearer(root)).status_code == 404
