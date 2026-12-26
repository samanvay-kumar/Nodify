"""FastAPI dependencies shared by every router: settings, database and the authenticated caller."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.audit import Actor, ActorType, set_actor
from app.core.config import Settings
from app.core.db import Database
from app.core.errors import AppError
from app.core.security import InvalidTokenError, TokenClaims, decode_access_token
from app.models import PlatformAdmin, Tenant, User
from app.services import auth_service

_bearer = HTTPBearer(auto_error=False)


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_database(request: Request) -> Database:
    return request.app.state.database


SettingsDep = Annotated[Settings, Depends(get_settings)]
DatabaseDep = Annotated[Database, Depends(get_database)]


def get_token_claims(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: SettingsDep,
) -> TokenClaims:
    if credentials is None:
        raise AppError(401, "unauthorized", "Sign in to continue")
    try:
        return decode_access_token(credentials.credentials, settings.jwt_secret)
    except InvalidTokenError as exc:
        raise auth_service.session_expired() from exc


ClaimsDep = Annotated[TokenClaims, Depends(get_token_claims)]


@dataclass(frozen=True)
class TenantContext:
    """A session scoped to the caller's tenant, plus the verified user and tenant rows."""

    session: Session
    user: User
    tenant: Tenant


def get_tenant_context(claims: ClaimsDep, db: DatabaseDep) -> Iterator[TenantContext]:
    """Tenant scope comes only from the verified token, never from the request body or query."""
    if claims.kind != "tenant" or claims.tenant_id is None:
        raise AppError(403, "forbidden", "This action is for organisation users")
    with db.tenant_session(claims.tenant_id) as session:
        user, tenant = auth_service.load_tenant_user(session, claims)
        set_actor(session, Actor(ActorType.USER, user.id))
        yield TenantContext(session=session, user=user, tenant=tenant)


TenantContextDep = Annotated[TenantContext, Depends(get_tenant_context)]


def get_admin_context(ctx: TenantContextDep) -> TenantContext:
    if ctx.user.role != "admin":
        raise AppError(403, "forbidden", "Only organisation admins can do this")
    return ctx


def get_platform_admin(claims: ClaimsDep, db: DatabaseDep) -> PlatformAdmin:
    if claims.kind != "platform":
        raise AppError(403, "forbidden", "This action is for platform administrators")
    return auth_service.load_platform_admin(db, claims)


AdminContextDep = Annotated[TenantContext, Depends(get_admin_context)]
PlatformAdminDep = Annotated[PlatformAdmin, Depends(get_platform_admin)]
