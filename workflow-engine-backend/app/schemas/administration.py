"""Tenant administration: users, settings and the audit trail."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

# --- Users -------------------------------------------------------------------------------


Role = Literal["admin", "member"]


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    name: str
    role: Role
    is_active: bool
    created_at: datetime


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=72)
    role: Role = "member"

    @field_validator("email", mode="before")
    @classmethod
    def strip_email(cls, value: object) -> object:
        # Login strips and lower-cases emails, so creation accepts the same spelling.
        return value.strip() if isinstance(value, str) else value


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    role: Role | None = None
    password: str | None = Field(default=None, min_length=8, max_length=72)


# --- Settings ----------------------------------------------------------------------------


class TenantSettings(BaseModel):
    name: str
    timezone: str
    rate_limit_per_min: int
    signing_secret_masked: str = Field(description="Last 4 characters only")
    signing_secret: str | None = Field(
        default=None, description="Present once, in the response that rotated it"
    )


class TenantSettingsUpdate(BaseModel):
    timezone: str | None = None
    rate_limit_per_min: int | None = Field(default=None, ge=1, le=100_000)
    rotate_signing_secret: bool = False


# --- Audit log ---------------------------------------------------------------------------


class AuditEntry(BaseModel):
    id: uuid.UUID
    actor_type: Literal["user", "platform_admin", "trigger", "worker"]
    actor_id: uuid.UUID | None
    action: Literal["create", "update", "delete"]
    entity: str
    entity_id: uuid.UUID | None
    changes: dict[str, Any] | None
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditEntry]
    page: int
    page_size: int
    total: int
