"""Platform super admin routes. Run as wf_platform, except delete (wf_app, scoped to the target)."""

import uuid

from fastapi import APIRouter, Response

from app.api.deps import DatabaseDep, PlatformAdminDep, SettingsDep
from app.models import Tenant
from app.schemas.administration import UserOut
from app.schemas.platform import TenantCreate, TenantCreated, TenantOut
from app.services import tenant_service

router = APIRouter(prefix="/platform/tenants", tags=["platform"])


def tenant_out(tenant: Tenant) -> TenantOut:
    return TenantOut.model_validate(tenant, from_attributes=True)


@router.get("", response_model=list[TenantOut], operation_id="listTenants")
def list_tenants(admin: PlatformAdminDep, db: DatabaseDep) -> list[TenantOut]:
    return [tenant_out(tenant) for tenant in tenant_service.list_tenants(db)]


@router.post("", response_model=TenantCreated, status_code=201, operation_id="createTenant")
def create_tenant(body: TenantCreate, admin: PlatformAdminDep, db: DatabaseDep) -> TenantCreated:
    tenant, first_admin = tenant_service.create_tenant(
        db,
        admin.id,
        name=body.name,
        timezone=body.timezone,
        admin_email=body.admin.email,
        admin_name=body.admin.name,
        admin_password=body.admin.password,
    )
    return TenantCreated(
        tenant=tenant_out(tenant),
        admin=UserOut.model_validate(first_admin, from_attributes=True),
    )


@router.post("/{tenant_id}/suspend", response_model=TenantOut, operation_id="suspendTenant")
def suspend_tenant(tenant_id: uuid.UUID, admin: PlatformAdminDep, db: DatabaseDep) -> TenantOut:
    return tenant_out(tenant_service.set_tenant_status(db, admin.id, tenant_id, "suspended"))


@router.post("/{tenant_id}/activate", response_model=TenantOut, operation_id="activateTenant")
def activate_tenant(tenant_id: uuid.UUID, admin: PlatformAdminDep, db: DatabaseDep) -> TenantOut:
    return tenant_out(tenant_service.set_tenant_status(db, admin.id, tenant_id, "active"))


@router.delete("/{tenant_id}", status_code=204, operation_id="deleteTenant")
def delete_tenant(
    tenant_id: uuid.UUID, admin: PlatformAdminDep, db: DatabaseDep, settings: SettingsDep
) -> Response:
    tenant_service.delete_tenant(db, tenant_id, settings.upload_dir, deleted_by=admin.id)
    return Response(status_code=204)
