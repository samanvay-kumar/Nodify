"""Tenant audit trail (ARCHITECTURE §4): one audit_logs row per business write, same transaction.

ORM writes are captured by an ``after_flush`` hook: the audit rows are added once the entity
rows exist (a new tenant must be inserted before its first audit row), and ``commit()``
flushes again until the session is clean, so they commit in the same transaction. Direct SQL
that changes a business entity calls ``audit()`` itself. Every session that writes an audited
entity must name its actor with ``set_actor``; a write without one raises rather than leaving
an unattributed change.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session, UOWTransaction

from app.core.redaction import MASK, redact_graph
from app.models import AuditLog, Base, Tenant

ACTOR_KEY = "audit_actor"

# Table -> entity name. Bookkeeping (rate_counters, notifications, ai_sessions) and the audit
# log itself are not business writes.
AUDITED_ENTITIES = {
    "tenants": "tenant",
    "users": "user",
    "task_types": "task_type",
    "workflows": "workflow",
    "workflow_versions": "workflow_version",
    "workflow_runs": "workflow_run",
    "node_runs": "node_run",
    "tasks": "task",
    "files": "file",
}
# Claim and lease bookkeeping changes on every worker step; recording it would bury the history.
_UNAUDITED_COLUMNS = {"locked_until", "lease_token", "next_attempt_at"}
_REDACTED_COLUMNS = {"password_hash", "signing_secret"}
_GRAPH_COLUMNS = {"draft_graph", "graph"}
# Large run data is already kept on the row itself; the audit entry only notes that it changed.
_SUMMARISED_COLUMNS = {"context", "input_payload", "input", "output", "form_schema"}
_SUMMARY = "<updated>"


class ActorType(StrEnum):
    USER = "user"
    PLATFORM_ADMIN = "platform_admin"
    TRIGGER = "trigger"
    WORKER = "worker"


@dataclass(frozen=True)
class Actor:
    type: ActorType
    id: uuid.UUID | None = None


class MissingActorError(RuntimeError):
    """An audited entity was written by a session that never called ``set_actor``."""


def set_actor(session: Session, actor: Actor) -> None:
    session.info[ACTOR_KEY] = actor


def audit(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    action: str,
    entity: str,
    entity_id: uuid.UUID | None,
    changes: dict[str, Any] | None,
) -> None:
    """Record a write made with direct SQL, which the flush hook cannot see."""
    actor = _actor(session)
    session.add(
        AuditLog(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            actor_type=actor.type.value,
            actor_id=actor.id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            changes=audit_changes(changes) if changes is not None else None,
        )
    )


def audit_changes(changes: dict[str, Any]) -> dict[str, Any]:
    return {
        column: _shown_value(column, value)
        for column, value in changes.items()
        if column not in _UNAUDITED_COLUMNS
    }


def _actor(session: Session) -> Actor:
    actor = session.info.get(ACTOR_KEY)
    if not isinstance(actor, Actor):
        raise MissingActorError("audited write without an actor; call set_actor first")
    return actor


@event.listens_for(Session, "after_flush")
def _record_orm_writes(session: Session, flush_context: UOWTransaction) -> None:
    # In after_flush, new/dirty/deleted and attribute history still describe this flush.
    for obj in list(session.new):
        if _entity(obj):
            _audit_object(session, obj, "create", _column_values(obj))
    for obj in list(session.dirty):
        if _entity(obj) and session.is_modified(obj, include_collections=False):
            changes = _changed_values(obj)
            if changes:
                _audit_object(session, obj, "update", changes)
    for obj in list(session.deleted):
        if _entity(obj):
            _audit_object(session, obj, "delete", None)


def _entity(obj: object) -> str | None:
    if not isinstance(obj, Base):
        return None
    return AUDITED_ENTITIES.get(obj.__table__.name)  # type: ignore[attr-defined]


def _audit_object(session: Session, obj: Any, action: str, changes: dict[str, Any] | None) -> None:
    tenant_id = obj.id if isinstance(obj, Tenant) else obj.tenant_id
    audit(
        session,
        tenant_id=tenant_id,
        action=action,
        entity=_entity(obj) or "",
        entity_id=obj.id,
        changes=changes,
    )


def _column_values(obj: Any) -> dict[str, Any]:
    """The columns set on a new object; server defaults are not fetched back."""
    state = inspect(obj)
    columns = {attr.key for attr in state.mapper.column_attrs}
    return {key: value for key, value in state.dict.items() if key in columns and value is not None}


def _changed_values(obj: Any) -> dict[str, Any]:
    state = inspect(obj)
    changes = {}
    for attr in state.mapper.column_attrs:
        history = state.attrs[attr.key].history
        if history.has_changes():
            changes[attr.key] = history.added[0] if history.added else None
    return changes


def _shown_value(column: str, value: Any) -> Any:
    if column in _REDACTED_COLUMNS:
        return MASK
    if column in _SUMMARISED_COLUMNS:
        return _SUMMARY
    if column in _GRAPH_COLUMNS:
        return _jsonable(redact_graph(value))
    return _jsonable(value)


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, uuid.UUID | datetime | date | Decimal):
        return str(value)
    return value
