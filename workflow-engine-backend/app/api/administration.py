"""Tenant administration: users, settings and the audit trail."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import AdminContextDep, DatabaseDep, TenantContextDep
from app.models import Tenant, User
from app.schemas.administration import (
    AuditEntry,
    AuditPage,
    TenantSettings,
    TenantSettingsUpdate,
    UserCreate,
    UserOut,
    UserUpdate,
)
from app.services import audit_service, tenant_service, user_service

# --- Users -------------------------------------------------------------------------------


users_router = APIRouter(prefix="/users", tags=["users"])


def user_out(user: User) -> UserOut:
    return UserOut.model_validate(user, from_attributes=True)


@users_router.get("", response_model=list[UserOut], operation_id="listUsers")
def list_users(ctx: TenantContextDep) -> list[UserOut]:
    """Readable by every member: task forms have user pickers."""
    return [user_out(user) for user in user_service.list_users(ctx.session)]


@users_router.post("", response_model=UserOut, status_code=201, operation_id="createUser")
def create_user(body: UserCreate, ctx: AdminContextDep, db: DatabaseDep) -> UserOut:
    user = user_service.create_user(
        db,
        ctx.session,
        ctx.tenant.id,
        email=body.email,
        name=body.name,
        password=body.password,
        role=body.role,
    )
    return user_out(user)


@users_router.patch("/{user_id}", response_model=UserOut, operation_id="updateUser")
def update_user(user_id: uuid.UUID, body: UserUpdate, ctx: AdminContextDep) -> UserOut:
    user = user_service.update_user(
        ctx.session,
        ctx.user,
        user_id,
        name=body.name,
        role=body.role,
        password=body.password,
    )
    return user_out(user)


@users_router.post("/{user_id}/deactivate", response_model=UserOut, operation_id="deactivateUser")
def deactivate_user(user_id: uuid.UUID, ctx: AdminContextDep) -> UserOut:
    return user_out(user_service.deactivate_user(ctx.session, ctx.user, user_id))


# --- Settings ----------------------------------------------------------------------------


settings_router = APIRouter(prefix="/settings", tags=["settings"])


def settings_out(tenant: Tenant, new_secret: str | None = None) -> TenantSettings:
    return TenantSettings(
        name=tenant.name,
        timezone=tenant.timezone,
        rate_limit_per_min=tenant.rate_limit_per_min,
        signing_secret_masked=f"…{tenant.signing_secret[-4:]}",
        signing_secret=new_secret,
    )


@settings_router.get("", response_model=TenantSettings, operation_id="getSettings")
def get_settings(ctx: AdminContextDep) -> TenantSettings:
    return settings_out(ctx.tenant)


@settings_router.patch("", response_model=TenantSettings, operation_id="updateSettings")
def update_settings(body: TenantSettingsUpdate, ctx: AdminContextDep) -> TenantSettings:
    new_secret = tenant_service.update_settings(
        ctx.session,
        ctx.tenant,
        timezone=body.timezone,
        rate_limit_per_min=body.rate_limit_per_min,
        rotate_signing_secret=body.rotate_signing_secret,
    )
    return settings_out(ctx.tenant, new_secret)


# --- Audit log ---------------------------------------------------------------------------


audit_router = APIRouter(prefix="/audit-logs", tags=["audit"])


@audit_router.get("", response_model=AuditPage, operation_id="listAuditLogs")
def list_audit_logs(
    ctx: AdminContextDep,
    entity: str | None = None,
    entity_id: uuid.UUID | None = None,
    actor_type: Literal["user", "platform_admin", "trigger", "worker"] | None = None,
    actor_id: uuid.UUID | None = None,
    from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: datetime | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
) -> AuditPage:
    items, total = audit_service.list_audit_logs(
        ctx.session,
        entity=entity,
        entity_id=entity_id,
        actor_type=actor_type,
        actor_id=actor_id,
        since=from_,
        until=to,
        page=page,
    )
    return AuditPage(
        items=[AuditEntry.model_validate(item, from_attributes=True) for item in items],
        page=page,
        page_size=audit_service.PAGE_SIZE,
        total=total,
    )
