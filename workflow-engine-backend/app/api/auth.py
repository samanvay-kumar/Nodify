from fastapi import APIRouter

from app.api.deps import ClaimsDep, DatabaseDep, SettingsDep
from app.models import PlatformAdmin, Tenant, User
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    PlatformAdminPrincipal,
    Principal,
    TenantSummary,
    TenantUserPrincipal,
)
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse, operation_id="login")
def login(body: LoginRequest, db: DatabaseDep, settings: SettingsDep) -> LoginResponse:
    result = auth_service.login(db, settings, body.email, body.password)
    if result.admin is not None:
        principal: Principal = _admin_principal(result.admin)
    elif result.user is not None and result.tenant is not None:
        principal = _user_principal(result.user, result.tenant)
    else:
        raise RuntimeError("login returned no principal")
    return LoginResponse(access_token=result.access_token, user=principal)


@router.get("/me", response_model=Principal, operation_id="getMe")
def me(claims: ClaimsDep, db: DatabaseDep) -> Principal:
    """Works for both token types, so the client can route by ``kind`` after a reload."""
    if claims.kind == "platform":
        return _admin_principal(auth_service.load_platform_admin(db, claims))
    if claims.tenant_id is None:
        raise auth_service.session_expired()
    with db.tenant_session(claims.tenant_id) as session:
        user, tenant = auth_service.load_tenant_user(session, claims)
        return _user_principal(user, tenant)


def _user_principal(user: User, tenant: Tenant) -> TenantUserPrincipal:
    return TenantUserPrincipal(
        id=user.id,
        email=user.email,
        name=user.name,
        role=user.role,  # type: ignore[arg-type]  # constrained by ck_users_role
        tenant=TenantSummary(id=tenant.id, name=tenant.name, timezone=tenant.timezone),
    )


def _admin_principal(admin: PlatformAdmin) -> PlatformAdminPrincipal:
    return PlatformAdminPrincipal(id=admin.id, email=admin.email)
