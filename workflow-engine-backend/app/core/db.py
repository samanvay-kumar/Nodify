"""Database engines and sessions (ARCHITECTURE §4).

Tenant scope lives in ``session.info["tenant_id"]`` and is applied to every transaction by the
``after_begin`` hook, because ``set_config(..., true)`` is transaction-local and disappears at
commit. A session without a tenant gets no scope, so RLS shows it no tenant rows at all.
"""

import uuid

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

# Imported for its after_flush hook: every session's ORM writes are audited.
import app.core.audit  # noqa: F401
from app.core.config import DatabaseSettings, Role

TENANT_SCOPE_KEY = "tenant_id"


@event.listens_for(Session, "after_begin")
def _apply_tenant_scope(
    session: Session, transaction: SessionTransaction, connection: Connection
) -> None:
    tenant_id = session.info.get(TENANT_SCOPE_KEY)
    if tenant_id is not None:
        connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )


def create_role_engine(settings: DatabaseSettings, role: Role, *, test: bool = False) -> Engine:
    return create_engine(
        settings.role_url(role, test=test).get_secret_value(),
        # Neon closes idle connections; check before reuse instead of failing a request.
        pool_pre_ping=True,
        # Keeps bound values (password hashes, payloads) out of exception messages and logs.
        hide_parameters=True,
        connect_args={"connect_timeout": 10},
    )


class Database:
    """The API's engines: wf_app for tenant routes, wf_platform for platform routes and login."""

    def __init__(self, settings: DatabaseSettings, *, test: bool = False) -> None:
        self.app_engine = create_role_engine(settings, "wf_app", test=test)
        self.platform_engine = create_role_engine(settings, "wf_platform", test=test)
        self._app_sessions = sessionmaker(self.app_engine, expire_on_commit=False)
        self._platform_sessions = sessionmaker(self.platform_engine, expire_on_commit=False)

    def tenant_session(self, tenant_id: uuid.UUID) -> Session:
        session = self._app_sessions()
        session.info[TENANT_SCOPE_KEY] = tenant_id
        return session

    def platform_session(self) -> Session:
        """Cross-tenant only where wf_platform's policies allow; name the target in every query."""
        return self._platform_sessions()

    def dispose(self) -> None:
        self.app_engine.dispose()
        self.platform_engine.dispose()


class WorkerDatabase:
    """The worker's engine: wf_worker, the only role that may call claim_next_run()."""

    def __init__(self, settings: DatabaseSettings, *, test: bool = False) -> None:
        self.engine = create_role_engine(settings, "wf_worker", test=test)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    def claim_session(self) -> Session:
        """Unscoped: it can see no tenant rows, only call the claim function."""
        return self._sessions()

    def tenant_session(self, tenant_id: uuid.UUID) -> Session:
        session = self._sessions()
        session.info[TENANT_SCOPE_KEY] = tenant_id
        return session

    def dispose(self) -> None:
        self.engine.dispose()
