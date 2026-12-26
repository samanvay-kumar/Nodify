"""Login and resolution of the caller behind an access token."""

import logging
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.db import Database
from app.core.errors import AppError
from app.core.logging import log_event
from app.core.security import (
    TokenClaims,
    burn_password_check,
    create_access_token,
    verify_password,
)
from app.models import PlatformAdmin, Tenant, User

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LoginResult:
    access_token: str
    user: User | None = None
    tenant: Tenant | None = None
    admin: PlatformAdmin | None = None


def normalise_email(email: str) -> str:
    return email.strip().lower()


def invalid_credentials() -> AppError:
    return AppError(401, "invalid_credentials", "Email or password is incorrect")


def session_expired() -> AppError:
    return AppError(401, "unauthorized", "Your session is no longer valid; sign in again")


def tenant_suspended() -> AppError:
    return AppError(403, "tenant_suspended", "This organisation is suspended")


def login(db: Database, settings: Settings, email: str, password: str) -> LoginResult:
    """One endpoint for tenant users and platform admins (ARCHITECTURE §9.1).

    Account state (inactive user, suspended tenant) is revealed only after the password
    verifies, so the response never tells a stranger whether an email exists.
    """
    email = normalise_email(email)
    with db.platform_session() as session:
        user_row = session.execute(
            select(User, Tenant)
            .join(Tenant, Tenant.id == User.tenant_id)
            .where(User.email == email)
        ).first()
        admin = session.scalar(select(PlatformAdmin).where(PlatformAdmin.email == email))

    if user_row is None and admin is None:
        burn_password_check(password)
        _log_rejected("invalid_credentials")
        raise invalid_credentials()

    user, tenant = user_row if user_row is not None else (None, None)
    user_ok = user is not None and verify_password(password, user.password_hash)
    admin_ok = admin is not None and verify_password(password, admin.password_hash)

    if user_ok and admin_ok:
        # The same email and password in both tables cannot be resolved safely. User creation
        # blocks this overlap (M5); until then refuse and leave a trail for the operator.
        log_event(
            logger,
            logging.WARNING,
            "auth.login_ambiguous",
            user_id=user.id if user else None,
            platform_admin_id=admin.id if admin else None,
            action="rejected; remove the duplicate email",
        )
        raise invalid_credentials()
    if admin_ok and admin is not None:
        token = _issue(settings, TokenClaims(admin.id, "platform", None))
        log_event(logger, logging.INFO, "auth.login_succeeded", kind="platform", user_id=admin.id)
        return LoginResult(access_token=token, admin=admin)
    if not user_ok or user is None or tenant is None:
        _log_rejected("invalid_credentials")
        raise invalid_credentials()

    if not user.is_active:
        _log_rejected("user_inactive", tenant_id=tenant.id, user_id=user.id)
        raise AppError(403, "user_inactive", "This account has been deactivated")
    if tenant.status != "active":
        _log_rejected("tenant_suspended", tenant_id=tenant.id, user_id=user.id)
        raise tenant_suspended()
    token = _issue(settings, TokenClaims(user.id, "tenant", tenant.id))
    log_event(
        logger,
        logging.INFO,
        "auth.login_succeeded",
        kind="tenant",
        tenant_id=tenant.id,
        user_id=user.id,
    )
    return LoginResult(access_token=token, user=user, tenant=tenant)


def load_tenant_user(session: Session, claims: TokenClaims) -> tuple[User, Tenant]:
    """Reload the token's user and tenant under the session's RLS scope and check both are usable.

    The session must be scoped to ``claims.tenant_id``; a user from another tenant is invisible.
    """
    user = session.get(User, claims.subject)
    tenant = session.get(Tenant, claims.tenant_id) if claims.tenant_id else None
    if user is None or tenant is None or not user.is_active:
        raise session_expired()
    if tenant.status != "active":
        raise tenant_suspended()
    return user, tenant


def load_platform_admin(db: Database, claims: TokenClaims) -> PlatformAdmin:
    with db.platform_session() as session:
        admin = session.get(PlatformAdmin, claims.subject)
    if admin is None:
        raise session_expired()
    return admin


def _issue(settings: Settings, claims: TokenClaims) -> str:
    lifetime = timedelta(minutes=settings.jwt_expire_minutes)
    return create_access_token(claims, settings.jwt_secret, lifetime)


def _log_rejected(reason: str, **fields: object) -> None:
    log_event(logger, logging.INFO, "auth.login_rejected", reason=reason, **fields)
