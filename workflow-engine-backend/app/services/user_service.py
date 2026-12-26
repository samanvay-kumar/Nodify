"""Tenant users: create, update and deactivate, under the caller's tenant scope."""

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import Database
from app.core.errors import AppError
from app.core.logging import log_event
from app.core.security import hash_password
from app.models import PlatformAdmin, User
from app.schemas.common import ErrorDetail
from app.services.auth_service import normalise_email

logger = logging.getLogger(__name__)


def email_taken() -> AppError:
    return AppError(
        409,
        "email_taken",
        "This email is already in use",
        [ErrorDetail(field="email", message="already in use")],
    )


def ensure_email_available(db: Database, email: str) -> None:
    """Emails are unique across all tenants and platform admins, because login has no tenant.

    Runs as wf_platform, which may read users and platform_admins by email.
    """
    with db.platform_session() as session:
        taken = session.scalar(select(func.count()).select_from(User).where(User.email == email))
        admin = session.scalar(
            select(func.count()).select_from(PlatformAdmin).where(PlatformAdmin.email == email)
        )
    if taken or admin:
        raise email_taken()


def list_users(session: Session) -> list[User]:
    return list(session.scalars(select(User).order_by(User.name, User.email)))


def create_user(
    db: Database,
    session: Session,
    tenant_id: uuid.UUID,
    *,
    email: str,
    name: str,
    password: str,
    role: str,
) -> User:
    email = normalise_email(email)
    ensure_email_available(db, email)
    user = User(
        tenant_id=tenant_id,
        email=email,
        name=name.strip(),
        password_hash=hash_password(password),
        role=role,
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if "uq_users_email" in str(exc.orig):
            raise email_taken() from exc
        raise
    log_event(logger, logging.INFO, "user.created", tenant_id=tenant_id, user_id=user.id)
    return user


def get_user(session: Session, user_id: uuid.UUID) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise AppError(404, "not_found", "User not found")
    return user


def update_user(
    session: Session,
    actor: User,
    user_id: uuid.UUID,
    *,
    name: str | None,
    role: str | None,
    password: str | None,
) -> User:
    user = get_user(session, user_id)
    if role is not None and role != user.role and user.id == actor.id:
        raise AppError(409, "self_lockout", "You cannot change your own role")
    if name is not None:
        user.name = name.strip()
    if role is not None:
        user.role = role
    if password is not None:
        user.password_hash = hash_password(password)
    session.commit()
    return user


def deactivate_user(session: Session, actor: User, user_id: uuid.UUID) -> User:
    """Their open tasks then appear in the admin's needs-reassignment list."""
    user = get_user(session, user_id)
    if user.id == actor.id:
        raise AppError(409, "self_lockout", "You cannot deactivate yourself")
    user.is_active = False
    session.commit()
    log_event(
        logger,
        logging.INFO,
        "user.deactivated",
        tenant_id=user.tenant_id,
        user_id=user.id,
        actor_id=actor.id,
    )
    return user
