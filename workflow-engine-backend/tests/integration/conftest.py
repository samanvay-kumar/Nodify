"""Integration tests run against workflow_engine_test, with URLs derived from DATABASE_URL.

They downgrade, re-migrate and truncate that database, so they refuse to start unless every
role URL points at a database whose name ends in "_test".
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import Engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.audit import Actor, ActorType, set_actor
from app.core.config import ROLES, DatabaseSettings, Role, Settings
from app.core.db import Database, WorkerDatabase, create_role_engine
from app.core.logging import KeyValueFormatter
from app.core.security import TokenClaims, create_access_token, hash_password
from app.main import create_app
from app.models import (
    AiSession,
    AuditLog,
    File,
    NodeRun,
    Notification,
    PlatformAdmin,
    RateCounter,
    Task,
    TaskType,
    Tenant,
    User,
    Workflow,
    WorkflowRun,
    WorkflowVersion,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "Correct-horse-1"
JWT_SECRET = "j" * 32
POLL_SECRET = "p" * 32


@pytest.fixture(scope="session")
def db_settings() -> DatabaseSettings:
    try:
        settings = DatabaseSettings()
    except ValidationError as exc:
        reasons = "; ".join(error["msg"] for error in exc.errors())
        pytest.exit(f"integration tests need DATABASE_URL in .env ({reasons})", returncode=1)
    for role in ROLES:
        database = make_url(settings.role_url(role, test=True).get_secret_value()).database or ""
        if not database.endswith("_test"):
            pytest.exit(f"refusing to run: {role} test URL targets {database!r}", returncode=1)
    return settings


@pytest.fixture(scope="session")
def role_engines(db_settings: DatabaseSettings) -> Iterator[dict[Role, Engine]]:
    engines = {role: create_role_engine(db_settings, role, test=True) for role in ROLES}
    yield engines
    for engine in engines.values():
        engine.dispose()


@pytest.fixture(scope="session")
def alembic_config(db_settings: DatabaseSettings) -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.attributes["database_url"] = db_settings.role_url(
        "wf_owner", test=True
    ).get_secret_value()
    config.attributes["configure_logging"] = False
    return config


@pytest.fixture(scope="session", autouse=True)
def migrated(alembic_config: Config) -> None:
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")


@pytest.fixture(autouse=True)
def empty_tables(role_engines: dict[Role, Engine]) -> None:
    # TRUNCATE is not subject to RLS; CASCADE follows every FK from tenants.
    with role_engines["wf_owner"].begin() as conn:
        conn.execute(text("TRUNCATE tenants, platform_admins CASCADE"))


@pytest.fixture(scope="session")
def db(db_settings: DatabaseSettings) -> Iterator[Database]:
    database = Database(db_settings, test=True)
    yield database
    database.dispose()


@pytest.fixture(scope="session")
def worker_db(db_settings: DatabaseSettings) -> Iterator[WorkerDatabase]:
    database = WorkerDatabase(db_settings, test=True)
    yield database
    database.dispose()


PLATFORM_ACTOR = Actor(ActorType.PLATFORM_ADMIN)


class Factory:
    """Creates rows the way the application will: tenants and users through wf_platform,
    tenant data through a wf_app session scoped to that tenant."""

    def __init__(self, db: Database, owner: Engine) -> None:
        self.db = db
        self.owner = owner

    def platform_session(self) -> Session:
        session = self.db.platform_session()
        set_actor(session, PLATFORM_ACTOR)
        return session

    def tenant_session(self, tenant_id: uuid.UUID, actor_id: uuid.UUID | None = None) -> Session:
        session = self.db.tenant_session(tenant_id)
        set_actor(session, Actor(ActorType.USER, actor_id))
        return session

    def tenant(self, name: str = "Acme", status: str = "active") -> Tenant:
        with self.platform_session() as session, session.begin():
            tenant = Tenant(name=name, status=status)
            session.add(tenant)
        return tenant

    def user(
        self,
        tenant: Tenant,
        email: str | None = None,
        *,
        password: str = PASSWORD,
        role: str = "admin",
        is_active: bool = True,
    ) -> User:
        with self.platform_session() as session, session.begin():
            user = User(
                tenant_id=tenant.id,
                email=email or f"{uuid.uuid4().hex[:8]}@{tenant.name.lower()}.test",
                name="Test User",
                password_hash=hash_password(password, rounds=4),
                role=role,
                is_active=is_active,
            )
            session.add(user)
        return user

    def platform_admin(self, email: str, password: str = PASSWORD) -> PlatformAdmin:
        # wf_platform may only read platform_admins; seeding them is an owner task.
        with Session(self.owner, expire_on_commit=False) as session, session.begin():
            admin = PlatformAdmin(email=email, password_hash=hash_password(password, rounds=4))
            session.add(admin)
        return admin

    def workflow_run(self, tenant: Tenant, user: User, *, status: str = "queued") -> WorkflowRun:
        with self.tenant_session(tenant.id, user.id) as session, session.begin():
            workflow = Workflow(tenant_id=tenant.id, name="Ticket routing", created_by=user.id)
            session.add(workflow)
            session.flush()
            version = WorkflowVersion(
                tenant_id=tenant.id, workflow_id=workflow.id, version_no=1, published_by=user.id
            )
            session.add(version)
            session.flush()
            workflow.live_version_id = version.id
            run = WorkflowRun(
                tenant_id=tenant.id,
                workflow_id=workflow.id,
                version_id=version.id,
                status=status,
                mode="async",
                payload_hash="h",
                current_node_id="trigger",
            )
            session.add(run)
        return run

    def task_type(self, tenant: Tenant, name: str = "Fee review", fields=None) -> TaskType:
        with self.tenant_session(tenant.id) as session, session.begin():
            task_type = TaskType(
                tenant_id=tenant.id,
                name=name,
                fields=fields or [{"name": "reason", "type": "text", "required": True}],
            )
            session.add(task_type)
        return task_type

    def published_workflow(
        self, tenant: Tenant, user: User, graph: dict, name: str = "Workflow"
    ) -> Workflow:
        with self.tenant_session(tenant.id, user.id) as session, session.begin():
            workflow = Workflow(tenant_id=tenant.id, name=name, created_by=user.id)
            session.add(workflow)
            session.flush()
            self.publish(session, workflow, graph, user.id)
        return workflow

    @staticmethod
    def publish(session: Session, workflow: Workflow, graph: dict, user_id: uuid.UUID) -> None:
        """Add the next version and make it live, as publishing does."""
        latest = session.scalar(
            select(func.max(WorkflowVersion.version_no)).where(
                WorkflowVersion.workflow_id == workflow.id
            )
        )
        version = WorkflowVersion(
            tenant_id=workflow.tenant_id,
            workflow_id=workflow.id,
            version_no=(latest or 0) + 1,
            graph=graph,
            published_by=user_id,
        )
        session.add(version)
        session.flush()
        workflow.live_version_id = version.id

    def full_tenant(self, name: str, upload_dir: Path) -> Tenant:
        """A tenant with a row in every tenant-scoped table and a file on disk."""
        tenant = self.tenant(name)
        user = self.user(tenant)
        run = self.workflow_run(tenant, user)
        with self.tenant_session(tenant.id, user.id) as session, session.begin():
            task_type = TaskType(tenant_id=tenant.id, name="Review")
            session.add(task_type)
            session.flush()
            file_path = upload_dir / str(tenant.id) / "evidence.txt"
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(name)
            session.add_all(
                [
                    NodeRun(
                        tenant_id=tenant.id,
                        run_id=run.id,
                        seq=1,
                        node_id="trigger",
                        node_type="trigger",
                        status="success",
                    ),
                    Task(
                        tenant_id=tenant.id,
                        run_id=run.id,
                        node_id="review",
                        task_type_id=task_type.id,
                        assignee_id=user.id,
                        title="Review",
                    ),
                    Notification(tenant_id=tenant.id, user_id=user.id, message="m", link="/"),
                    AuditLog(
                        tenant_id=tenant.id,
                        actor_type="user",
                        actor_id=user.id,
                        action="create",
                        entity="workflow",
                    ),
                    File(
                        tenant_id=tenant.id,
                        uploaded_by=user.id,
                        filename="evidence.txt",
                        path=str(file_path),
                        size_bytes=len(name),
                    ),
                    AiSession(tenant_id=tenant.id, workflow_id=run.workflow_id, created_by=user.id),
                    RateCounter(tenant_id=tenant.id, window_start=datetime.now(UTC), count=1),
                ]
            )
        return tenant


def rendered_logs(caplog: pytest.LogCaptureFixture) -> str:
    """The captured records as the production formatter writes them, fields included."""
    formatter = KeyValueFormatter("test")
    return "\n".join(formatter.format(record) for record in caplog.records)


@pytest.fixture
def make(db: Database, role_engines: dict[Role, Engine]) -> Factory:
    return Factory(db, role_engines["wf_owner"])


@pytest.fixture
def app_settings(db_settings: DatabaseSettings, tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        database_url=db_settings.database_url.get_secret_value(),
        jwt_secret=JWT_SECRET,
        poll_token_secret=POLL_SECRET,
        cors_origins="http://localhost:5173",
        sync_wait_seconds=5,
        upload_dir=tmp_path / "uploads",
    )


@pytest.fixture
def api(app_settings: Settings, db: Database) -> TestClient:
    # Not a context manager: the lifespan would dispose the session-wide Database.
    return TestClient(create_app(app_settings, database=db))


def bearer(user: User | PlatformAdmin) -> dict[str, str]:
    """Headers for a signed-in tenant user or platform admin, without a bcrypt login."""
    if isinstance(user, User):
        claims = TokenClaims(user.id, "tenant", user.tenant_id)
    else:
        claims = TokenClaims(user.id, "platform", None)
    token = create_access_token(claims, SecretStr(JWT_SECRET), timedelta(minutes=5))
    return {"Authorization": f"Bearer {token}"}


def error_code(response) -> str:
    return response.json()["error"]["code"]
