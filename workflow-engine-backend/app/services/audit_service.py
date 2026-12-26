"""The tenant audit trail for admins, filtered by entity, actor and date range."""

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog

PAGE_SIZE = 50


def list_audit_logs(
    session: Session,
    *,
    entity: str | None,
    entity_id: uuid.UUID | None,
    actor_type: str | None,
    actor_id: uuid.UUID | None,
    since: datetime | None,
    until: datetime | None,
    page: int,
) -> tuple[list[AuditLog], int]:
    filters = []
    if entity:
        filters.append(AuditLog.entity == entity)
    if entity_id:
        filters.append(AuditLog.entity_id == entity_id)
    if actor_type:
        filters.append(AuditLog.actor_type == actor_type)
    if actor_id:
        filters.append(AuditLog.actor_id == actor_id)
    if since:
        filters.append(AuditLog.created_at >= since)
    if until:
        filters.append(AuditLog.created_at < until)
    total = session.scalar(select(func.count()).select_from(AuditLog).where(*filters)) or 0
    items = session.scalars(
        select(AuditLog)
        .where(*filters)
        .order_by(AuditLog.created_at.desc(), AuditLog.id)
        .limit(PAGE_SIZE)
        .offset((page - 1) * PAGE_SIZE)
    )
    return list(items), total
