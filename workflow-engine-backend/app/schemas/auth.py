import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class TenantSummary(BaseModel):
    id: uuid.UUID
    name: str
    timezone: str


class TenantUserPrincipal(BaseModel):
    kind: Literal["tenant_user"] = "tenant_user"
    id: uuid.UUID
    email: str
    name: str
    role: Literal["admin", "member"]
    tenant: TenantSummary


class PlatformAdminPrincipal(BaseModel):
    kind: Literal["platform_admin"] = "platform_admin"
    id: uuid.UUID
    email: str


Principal = Annotated[TenantUserPrincipal | PlatformAdminPrincipal, Field(discriminator="kind")]


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - OAuth token type, not a secret
    user: Principal
