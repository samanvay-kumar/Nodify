"""Tenant admin APIs: users, settings, task types, files and the audit trail."""

from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from app.models import Tenant, User
from app.services import file_service
from tests.graphs import ticket_graph
from tests.integration.conftest import PASSWORD, Factory, bearer, error_code


@dataclass
class Org:
    tenant: Tenant
    admin: User
    member: User


@pytest.fixture
def org(make: Factory) -> Org:
    tenant = make.tenant("College")
    return Org(
        tenant,
        make.user(tenant, "admin@college.test", role="admin"),
        make.user(tenant, "member@college.test", role="member"),
    )


def test_user_management(api: TestClient, org: Org, make: Factory) -> None:
    admin = bearer(org.admin)
    created = api.post(
        "/api/users",
        json={
            "email": " New@College.test ",
            "name": "Nia",
            "password": "long-enough",
            "role": "member",
        },
        headers=admin,
    )
    assert created.status_code == 201
    assert created.json()["email"] == "new@college.test"

    duplicate = api.post(
        "/api/users",
        json={"email": "new@college.test", "name": "x", "password": "long-enough"},
        headers=admin,
    )
    assert (duplicate.status_code, error_code(duplicate)) == (409, "email_taken")
    make.platform_admin("root@platform.test")
    clash = api.post(
        "/api/users",
        json={"email": "root@platform.test", "name": "x", "password": "long-enough"},
        headers=admin,
    )
    assert clash.status_code == 409

    listed = api.get("/api/users", headers=bearer(org.member)).json()
    assert {u["email"] for u in listed} == {
        "admin@college.test",
        "member@college.test",
        "new@college.test",
    }
    forbidden = api.post(
        "/api/users",
        json={"email": "y@college.test", "name": "y", "password": "long-enough"},
        headers=bearer(org.member),
    )
    assert forbidden.status_code == 403

    user_id = created.json()["id"]
    patched = api.patch(f"/api/users/{user_id}", json={"role": "admin"}, headers=admin)
    assert patched.json()["role"] == "admin"
    assert (
        api.patch(f"/api/users/{org.admin.id}", json={"role": "member"}, headers=admin).status_code
        == 409
    )
    assert api.post(f"/api/users/{org.admin.id}/deactivate", headers=admin).status_code == 409

    assert (
        api.post(f"/api/users/{org.member.id}/deactivate", headers=admin).json()["is_active"]
        is False
    )
    login = api.post("/api/auth/login", json={"email": "member@college.test", "password": PASSWORD})
    assert (login.status_code, error_code(login)) == (403, "user_inactive")


def test_settings_show_the_signing_secret_only_once(api: TestClient, org: Org) -> None:
    admin = bearer(org.admin)
    before = api.get("/api/settings", headers=admin).json()
    assert before["signing_secret"] is None
    assert before["signing_secret_masked"].startswith("…")

    rotated = api.patch(
        "/api/settings",
        json={"rotate_signing_secret": True, "timezone": "Asia/Kolkata", "rate_limit_per_min": 5},
        headers=admin,
    ).json()
    assert len(rotated["signing_secret"]) == 64
    assert rotated["signing_secret_masked"] == f"…{rotated['signing_secret'][-4:]}"
    assert (rotated["timezone"], rotated["rate_limit_per_min"]) == ("Asia/Kolkata", 5)
    assert api.get("/api/settings", headers=admin).json()["signing_secret"] is None

    bad = api.patch("/api/settings", json={"timezone": "Mars/Base"}, headers=admin)
    assert (bad.status_code, bad.json()["error"]["details"][0]["field"]) == (422, "timezone")
    assert api.get("/api/settings", headers=bearer(org.member)).status_code == 403

    audit = api.get("/api/audit-logs?entity=tenant", headers=admin).json()["items"]
    secret_changes = [e["changes"] for e in audit if "signing_secret" in (e["changes"] or {})]
    assert secret_changes
    assert all(change["signing_secret"] == "***" for change in secret_changes)
    assert rotated["signing_secret"] not in str(audit)


def test_task_types(api: TestClient, org: Org, make: Factory) -> None:
    admin = bearer(org.admin)
    invalid = api.post(
        "/api/task-types",
        json={"name": "Bad", "fields": [{"name": "level", "type": "single_select"}]},
        headers=admin,
    )
    assert invalid.status_code == 422

    fields = [
        {"name": "reason", "type": "text", "required": True},
        {"name": "priority", "type": "single_select", "options": ["low", "high"]},
    ]
    created = api.post("/api/task-types", json={"name": "Review", "fields": fields}, headers=admin)
    assert created.status_code == 201
    type_id = created.json()["id"]

    updated = api.patch(f"/api/task-types/{type_id}", json={"name": "Fee review"}, headers=admin)
    assert updated.json()["name"] == "Fee review"
    assert updated.json()["fields"][1]["options"] == ["low", "high"]

    make.published_workflow(org.tenant, org.admin, ticket_graph(type_id, org.member.id))
    in_use = api.delete(f"/api/task-types/{type_id}", headers=admin)
    assert (in_use.status_code, error_code(in_use)) == (409, "task_type_in_use")

    spare = api.post("/api/task-types", json={"name": "Spare"}, headers=admin).json()
    assert api.delete(f"/api/task-types/{spare['id']}", headers=admin).status_code == 204


def test_files_are_stored_per_tenant(
    api: TestClient, org: Org, make: Factory, app_settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload = api.post(
        "/api/files",
        files={"file": ("../../etc/receipt.txt", b"paid in full", "text/plain")},
        headers=bearer(org.member),
    )
    assert upload.status_code == 201, upload.text
    record = upload.json()
    assert record["filename"] == "receipt.txt"
    assert record["size_bytes"] == 12
    stored = app_settings.upload_dir / str(org.tenant.id) / record["id"]
    assert stored.read_bytes() == b"paid in full"

    download = api.get(f"/api/files/{record['id']}", headers=bearer(org.admin))
    assert download.content == b"paid in full"

    stranger = make.user(make.tenant("Globex"))
    assert api.get(f"/api/files/{record['id']}", headers=bearer(stranger)).status_code == 404

    not_multipart = api.post("/api/files", content=b"x", headers=bearer(org.member))
    assert not_multipart.status_code == 422

    monkeypatch.setattr(file_service, "MAX_UPLOAD_BYTES", 4)
    too_big = api.post(
        "/api/files", files={"file": ("big.txt", b"12345")}, headers=bearer(org.member)
    )
    assert (too_big.status_code, error_code(too_big)) == (413, "payload_too_large")
    missing = api.post("/api/files", files={"other": ("a.txt", b"x")}, headers=bearer(org.member))
    assert missing.status_code == 422


def test_audit_log_filters_and_is_admin_only(api: TestClient, org: Org) -> None:
    admin = bearer(org.admin)
    api.post(
        "/api/users",
        json={"email": "z@college.test", "name": "Z", "password": "long-enough"},
        headers=admin,
    )

    by_actor = api.get(f"/api/audit-logs?actor_id={org.admin.id}", headers=admin).json()
    assert by_actor["total"] == 1
    entry = by_actor["items"][0]
    assert (entry["entity"], entry["action"], entry["actor_type"]) == ("user", "create", "user")
    assert entry["changes"]["password_hash"] == "***"

    platform = api.get("/api/audit-logs?actor_type=platform_admin", headers=admin).json()
    assert platform["total"] >= 3  # tenant and both users were created by the platform
    future = api.get("/api/audit-logs?from=2999-01-01T00:00:00Z", headers=admin).json()
    assert future["total"] == 0
    assert api.get("/api/audit-logs", headers=bearer(org.member)).status_code == 403
