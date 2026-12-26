"""Workflow authoring API: drafts, validation, publish, versions, rollback, lifecycle."""

from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import Database
from app.models import AuditLog, TaskType, Tenant, User
from tests.graphs import ticket_graph
from tests.integration.conftest import Factory, bearer, error_code

PROGRAMME = {"ticket_id": "T-2", "category": "programme"}
FEE = {"ticket_id": "T-1", "category": "fee"}


@dataclass
class Org:
    tenant: Tenant
    admin: User
    member: User
    task_type: TaskType

    @property
    def headers(self) -> dict[str, str]:
        return bearer(self.admin)

    def graph(self, **kwargs) -> dict:
        return ticket_graph(self.task_type.id, self.member.id, **kwargs)


@pytest.fixture
def org(make: Factory) -> Org:
    tenant = make.tenant("College")
    return Org(
        tenant,
        make.user(tenant, "admin@college.test", role="admin"),
        make.user(tenant, "member@college.test", role="member"),
        make.task_type(tenant),
    )


def create(api: TestClient, org: Org, name: str = "Ticket routing") -> dict:
    response = api.post("/api/workflows", json={"name": name}, headers=org.headers)
    assert response.status_code == 201
    return response.json()


def publish_graph(api: TestClient, org: Org, workflow_id: str, graph: dict) -> dict:
    api.put(f"/api/workflows/{workflow_id}/draft", json={"graph": graph}, headers=org.headers)
    response = api.post(f"/api/workflows/{workflow_id}/publish", headers=org.headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_draft_validate_publish_and_rollback(api: TestClient, org: Org) -> None:
    workflow = create(api, org)
    wid = workflow["id"]
    assert [n["type"] for n in workflow["draft_graph"]["nodes"]] == ["trigger"]
    assert workflow["live_version_id"] is None

    broken = org.graph()
    broken["edges"] = [e for e in broken["edges"] if e["id"] != "e3"]
    saved = api.put(f"/api/workflows/{wid}/draft", json={"graph": broken}, headers=org.headers)
    assert saved.status_code == 200
    assert any('needs a "false" edge' in i["message"] for i in saved.json()["issues"])
    assert saved.json()["workflow"]["draft_graph"] == broken

    validation = api.post(f"/api/workflows/{wid}/validate", headers=org.headers).json()
    assert validation["valid"] is False
    refused = api.post(f"/api/workflows/{wid}/publish", headers=org.headers)
    assert (refused.status_code, error_code(refused)) == (422, "invalid_graph")
    assert refused.json()["error"]["details"]

    v1 = publish_graph(api, org, wid, org.graph())
    v2 = publish_graph(api, org, wid, org.graph(base_url="http://v2.test"))
    assert (v1["version_no"], v2["version_no"]) == (1, 2)

    versions = api.get(f"/api/workflows/{wid}/versions", headers=org.headers).json()
    assert [(v["version_no"], v["is_live"]) for v in versions] == [(2, True), (1, False)]
    webhook = next(n for n in versions[0]["graph"]["nodes"] if n["id"] == "to_finance")
    assert webhook["config"]["url"].startswith("http://v2.test")

    rolled = api.post(
        f"/api/workflows/{wid}/rollback", json={"version_id": v1["id"]}, headers=org.headers
    ).json()
    assert (rolled["live_version_id"], rolled["live_version_no"]) == (v1["id"], 1)


def test_rollback_to_another_workflows_version_is_404(api: TestClient, org: Org) -> None:
    first, second = create(api, org, "A"), create(api, org, "B")
    other_version = publish_graph(api, org, second["id"], org.graph())

    response = api.post(
        f"/api/workflows/{first['id']}/rollback",
        json={"version_id": other_version["id"]},
        headers=org.headers,
    )
    assert response.status_code == 404


def test_publish_rejects_another_tenants_assignee(api: TestClient, org: Org, make: Factory) -> None:
    stranger = make.user(make.tenant("Globex"))
    workflow = create(api, org)
    graph = ticket_graph(org.task_type.id, stranger.id)
    api.put(f"/api/workflows/{workflow['id']}/draft", json={"graph": graph}, headers=org.headers)

    refused = api.post(f"/api/workflows/{workflow['id']}/publish", headers=org.headers)

    assert refused.status_code == 422
    assert "not a user in this organisation" in str(refused.json())


def test_rename_duplicate_archive_and_delete(api: TestClient, org: Org) -> None:
    workflow = create(api, org)
    wid = workflow["id"]
    publish_graph(api, org, wid, org.graph())
    hook = workflow["hook_path"]

    renamed = api.patch(f"/api/workflows/{wid}", json={"name": "Tickets"}, headers=org.headers)
    assert renamed.json()["name"] == "Tickets"

    copy = api.post(f"/api/workflows/{wid}/duplicate", headers=org.headers).json()
    assert copy["name"] == "Copy of Tickets"
    assert copy["live_version_id"] is None
    assert copy["hook_path"] != hook
    assert copy["draft_graph"] == org.graph()

    paused = api.post(hook, json=FEE)
    assert paused.status_code == 202
    busy = api.delete(f"/api/workflows/{wid}", headers=org.headers)
    assert (busy.status_code, error_code(busy)) == (409, "workflow_busy")

    archived = api.post(f"/api/workflows/{wid}/archive", headers=org.headers).json()
    assert archived["status"] == "archived"
    assert api.post(hook, json=PROGRAMME).status_code == 423

    assert api.delete(f"/api/workflows/{copy['id']}", headers=org.headers).status_code == 204
    assert api.get(f"/api/workflows/{copy['id']}", headers=org.headers).status_code == 404
    names = [w["name"] for w in api.get("/api/workflows", headers=org.headers).json()]
    assert names == ["Tickets"]


def test_run_history_pages_and_filters(api: TestClient, org: Org) -> None:
    workflow = create(api, org)
    publish_graph(api, org, workflow["id"], org.graph())
    for _ in range(3):
        api.post(workflow["hook_path"], json=PROGRAMME)

    page = api.get(f"/api/workflows/{workflow['id']}/runs", headers=org.headers).json()
    assert page["total"] == 3
    assert {r["status"] for r in page["items"]} == {"queued"}
    assert page["items"][0]["version_no"] == 1

    none = api.get(
        f"/api/workflows/{workflow['id']}/runs?status=success", headers=org.headers
    ).json()
    assert none["total"] == 0

    run = api.get(f"/api/runs/{page['items'][0]['id']}", headers=org.headers).json()
    assert run["input_payload"] == PROGRAMME
    assert run["steps"] == []


def test_members_cannot_author_workflows(api: TestClient, org: Org) -> None:
    member = bearer(org.member)
    assert api.get("/api/workflows", headers=member).status_code == 403
    assert api.post("/api/workflows", json={"name": "x"}, headers=member).status_code == 403


def test_other_tenants_workflows_are_invisible(api: TestClient, org: Org, make: Factory) -> None:
    workflow = create(api, org)
    tenant = make.tenant("Globex")
    stranger = make.user(tenant, "admin@globex.test", role="admin")

    assert api.get(f"/api/workflows/{workflow['id']}", headers=bearer(stranger)).status_code == 404
    assert api.get("/api/workflows", headers=bearer(stranger)).json() == []


def test_authoring_is_audited(api: TestClient, org: Org) -> None:
    workflow = create(api, org)
    publish_graph(api, org, workflow["id"], org.graph())

    entries = api.get(
        f"/api/audit-logs?entity=workflow&entity_id={workflow['id']}", headers=org.headers
    ).json()["items"]
    assert {e["action"] for e in entries} == {"create", "update"}
    assert all(e["actor_id"] == str(org.admin.id) for e in entries)
    assert any("live_version_id" in (e["changes"] or {}) for e in entries)
    versions = api.get(
        "/api/audit-logs?entity=workflow_version&actor_type=user", headers=org.headers
    ).json()
    assert versions["total"] == 1


# --- Restore, list statistics and the overview --------------------------------------------


def test_restore_reopens_triggers_on_the_same_live_version(
    api: TestClient, org: Org, make: Factory, db: Database
) -> None:
    workflow = make.published_workflow(org.tenant, org.admin, ticket_graph(), name="Restorable")
    hook = f"/hooks/{org.tenant.id}/{workflow.hook_token}"
    admin = bearer(org.admin)
    api.post(f"/api/workflows/{workflow.id}/archive", headers=admin)

    archived = api.post(hook, json={"ticket_id": "T-1", "category": "programme"})
    manual = api.post(f"/api/workflows/{workflow.id}/runs", json={}, headers=admin)
    assert (archived.status_code, error_code(archived)) == (423, "workflow_archived")
    assert (manual.status_code, error_code(manual)) == (423, "workflow_archived")

    restored = api.post(f"/api/workflows/{workflow.id}/restore", headers=admin)
    assert restored.status_code == 200
    body = restored.json()
    assert (body["status"], body["live_version_id"]) == ("active", str(workflow.live_version_id))
    assert api.post(hook, json={"ticket_id": "T-2", "category": "programme"}).status_code == 202

    with db.tenant_session(org.tenant.id) as session:
        entries = session.scalars(
            select(AuditLog).where(AuditLog.entity == "workflow", AuditLog.entity_id == workflow.id)
        ).all()
    assert any(e.changes.get("status") == "active" and e.actor_id == org.admin.id for e in entries)


def test_restore_keeps_an_unpublished_workflow_unpublished(api: TestClient, org: Org) -> None:
    created = create(api, org, "Never published")
    api.post(f"/api/workflows/{created['id']}/archive", headers=bearer(org.admin))
    body = api.post(f"/api/workflows/{created['id']}/restore", headers=bearer(org.admin)).json()
    assert (body["status"], body["live_version_id"]) == ("active", None)
    run = api.post(f"/api/workflows/{created['id']}/runs", json={}, headers=bearer(org.admin))
    assert error_code(run) == "workflow_unpublished"


def test_restore_is_for_this_tenants_admins_only(api: TestClient, org: Org, make: Factory) -> None:
    created = create(api, org)
    api.post(f"/api/workflows/{created['id']}/archive", headers=bearer(org.admin))
    other_admin = make.user(make.tenant("Other"), "admin@other.test")

    foreign = api.post(f"/api/workflows/{created['id']}/restore", headers=bearer(other_admin))
    member = api.post(f"/api/workflows/{created['id']}/restore", headers=bearer(org.member))
    assert foreign.status_code == 404
    assert member.status_code == 403
    still = api.get(f"/api/workflows/{created['id']}", headers=bearer(org.admin)).json()
    assert still["status"] == "archived"


def test_list_and_overview_aggregate_this_tenants_runs_only(
    api: TestClient, org: Org, make: Factory
) -> None:
    workflow = make.published_workflow(org.tenant, org.admin, ticket_graph(), name="Counted")
    make.workflow_run(org.tenant, org.admin, status="success")  # another workflow's run
    for _ in range(2):
        api.post(f"/api/workflows/{workflow.id}/runs", json={}, headers=bearer(org.admin))
    other = make.tenant("Other")
    make.workflow_run(other, make.user(other, "admin@other.test"), status="failed")

    listed = {w["name"]: w for w in api.get("/api/workflows", headers=bearer(org.admin)).json()}
    assert listed["Counted"]["runs"] == {
        "total": 2,
        "success": 0,
        "failed": 0,
        "paused": 0,
        "active": 2,
    }
    assert listed["Counted"]["last_run"]["status"] == "queued"

    overview = api.get("/api/overview", headers=bearer(org.admin)).json()
    assert overview["runs"]["total"] == 3
    assert overview["runs"]["failed"] == 0
    assert len(overview["activity"]) == 7
    assert sum(d["success"] + d["failed"] + d["other"] for d in overview["activity"]) == 3
    assert {r["workflow_name"] for r in overview["recent_runs"]} >= {"Counted"}
    assert api.get("/api/overview", headers=bearer(org.member)).status_code == 403

    runs = api.get(f"/api/workflows/{workflow.id}/runs", headers=bearer(org.admin)).json()
    assert {r["source"] for r in runs["items"]} == {"manual"}
