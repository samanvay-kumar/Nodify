"""The tenant catalogue AI Architect may see, read under the caller's RLS scope.

Only what a workflow can reference is loaded: active users (id, name, email, role) and task
types with their field definitions. Nothing else from the tenant (payloads, files, secrets,
other workflows) reaches the model, and RLS makes other tenants' rows unreadable here.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine.graph import TenantCatalogue
from app.models import TaskType, User


@dataclass(frozen=True)
class CatalogueUser:
    id: uuid.UUID
    name: str
    email: str
    role: str


@dataclass(frozen=True)
class CatalogueTaskType:
    id: uuid.UUID
    name: str
    fields: list[dict[str, Any]]


@dataclass(frozen=True)
class AuthoringContext:
    users: list[CatalogueUser]
    task_types: list[CatalogueTaskType]
    catalogue: TenantCatalogue
    current_user_id: uuid.UUID | None = None  # who "me" means in the conversation

    def as_prompt_data(self) -> dict[str, Any]:
        current = next((u for u in self.users if u.id == self.current_user_id), None)
        return {
            "current_user": {"id": str(current.id), "name": current.name} if current else None,
            "users": [
                {"id": str(u.id), "name": u.name, "email": u.email, "role": u.role}
                for u in self.users
            ],
            "task_types": [
                {"id": str(t.id), "name": t.name, "fields": [_field(f) for f in t.fields]}
                for t in self.task_types
            ],
        }


def _field(field: dict[str, Any]) -> dict[str, Any]:
    shown = {key: field.get(key) for key in ("name", "type", "required")}
    if field.get("options"):
        shown["options"] = field["options"]
    return shown


def load_authoring_context(
    session: Session, catalogue: TenantCatalogue, current_user_id: uuid.UUID | None = None
) -> AuthoringContext:
    """``catalogue`` is the one validation uses everywhere (workflow_service.tenant_catalogue)."""
    users = session.execute(
        select(User.id, User.name, User.email, User.role)
        .where(User.is_active.is_(True))
        .order_by(User.name)
    ).all()
    task_types = session.scalars(select(TaskType).order_by(TaskType.name)).all()
    return AuthoringContext(
        users=[CatalogueUser(u.id, u.name, u.email, u.role) for u in users],
        task_types=[CatalogueTaskType(t.id, t.name, list(t.fields)) for t in task_types],
        catalogue=catalogue,
        current_user_id=current_user_id,
    )
