"""Tenant lifecycle run by the platform super admin, and the settings a tenant admin manages."""

import logging
import secrets
import shutil
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import Actor, ActorType, set_actor
from app.core.db import Database
from app.core.errors import AppError
from app.core.logging import log_event
from app.core.security import hash_password
from app.models import Tenant, User
from app.schemas.common import ErrorDetail
from app.services.auth_service import normalise_email
from app.services.user_service import email_taken, ensure_email_available

logger = logging.getLogger(__name__)


def validate_timezone(timezone: str) -> str:
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise AppError(
            422,
            "validation_error",
            "Unknown timezone",
            [ErrorDetail(field="timezone", message="must be an IANA name such as Asia/Kolkata")],
        ) from None
    return timezone


def list_tenants(db: Database) -> list[Tenant]:
    with db.platform_session() as session:
        return list(session.scalars(select(Tenant).order_by(Tenant.created_at)))


def create_tenant(
    db: Database,
    platform_admin_id: uuid.UUID,
    *,
    name: str,
    timezone: str,
    admin_email: str,
    admin_name: str,
    admin_password: str,
) -> tuple[Tenant, User]:
    """Create a tenant and its first admin in one transaction, audited in the new tenant's log."""
    timezone = validate_timezone(timezone)
    email = normalise_email(admin_email)
    ensure_email_available(db, email)
    try:
        with db.platform_session() as session, session.begin():
            set_actor(session, Actor(ActorType.PLATFORM_ADMIN, platform_admin_id))
            tenant = Tenant(id=uuid.uuid4(), name=name.strip(), timezone=timezone)
            session.add(tenant)
            session.flush()
            admin = User(
                id=uuid.uuid4(),
                tenant_id=tenant.id,
                email=email,
                name=admin_name.strip(),
                password_hash=hash_password(admin_password),
                role="admin",
            )
            session.add(admin)
    except IntegrityError as exc:
        if "uq_users_email" in str(exc.orig):
            raise email_taken() from exc
        raise
    log_event(
        logger,
        logging.INFO,
        "tenant.created",
        tenant_id=tenant.id,
        platform_admin_id=platform_admin_id,
        admin_user_id=admin.id,
    )
    return tenant, admin


def set_tenant_status(
    db: Database, platform_admin_id: uuid.UUID, tenant_id: uuid.UUID, status: str
) -> Tenant:
    """Suspend or reactivate. A suspended tenant's runs are not claimed until reactivated."""
    with db.platform_session() as session, session.begin():
        set_actor(session, Actor(ActorType.PLATFORM_ADMIN, platform_admin_id))
        tenant = session.get(Tenant, tenant_id)
        if tenant is None:
            raise AppError(404, "not_found", "Tenant not found")
        changed = tenant.status != status
        tenant.status = status
    if changed:
        event = "tenant.suspended" if status == "suspended" else "tenant.activated"
        log_event(
            logger, logging.INFO, event, tenant_id=tenant_id, platform_admin_id=platform_admin_id
        )
    return tenant


def update_settings(
    session: Session,
    tenant: Tenant,
    *,
    timezone: str | None,
    rate_limit_per_min: int | None,
    rotate_signing_secret: bool,
) -> str | None:
    """Apply a tenant admin's settings change; returns the new signing secret when rotated."""
    new_secret = None
    if timezone is not None:
        tenant.timezone = validate_timezone(timezone)
    if rate_limit_per_min is not None:
        tenant.rate_limit_per_min = rate_limit_per_min
    if rotate_signing_secret:
        new_secret = secrets.token_hex(32)
        tenant.signing_secret = new_secret
    session.commit()
    return new_secret


def delete_tenant(
    db: Database, tenant_id: uuid.UUID, upload_dir: Path, *, deleted_by: uuid.UUID
) -> None:
    """Delete one tenant and everything it owns (ARCHITECTURE §4).

    Runs as wf_app scoped to the target, never as wf_platform: even an unfiltered DELETE here
    could only reach the target's rows. ON DELETE CASCADE removes the rest. Files go only after
    the commit, so a rollback never leaves rows pointing at deleted files.
    """
    with db.tenant_session(tenant_id) as session, session.begin():
        deleted = session.execute(delete(Tenant).where(Tenant.id == tenant_id)).rowcount
        if deleted == 0:
            raise AppError(404, "not_found", "Tenant not found")
        if deleted != 1:
            raise RuntimeError(f"tenant delete matched {deleted} rows; rolled back")

    # The tenant's audit trail went with its data (the brief requires it), so the runtime log
    # is the only record of who deleted it.
    log_event(
        logger, logging.INFO, "tenant.deleted", tenant_id=tenant_id, platform_admin_id=deleted_by
    )
    tenant_files = upload_dir / str(tenant_id)
    try:
        shutil.rmtree(tenant_files)
    except FileNotFoundError:
        pass
    except OSError as exc:
        log_event(
            logger,
            logging.ERROR,
            "tenant.files_cleanup_failed",
            tenant_id=tenant_id,
            error_type=type(exc).__name__,
            action=f"remove {tenant_files} by hand",
        )
