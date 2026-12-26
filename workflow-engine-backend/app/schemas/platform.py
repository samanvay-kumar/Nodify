import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.administration import UserOut


class FirstAdmin(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=72)


class TenantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    timezone: str = "UTC"
    admin: FirstAdmin


class TenantOut(BaseModel):
    id: uuid.UUID
    name: str
    status: Literal["active", "suspended"]
    timezone: str
    rate_limit_per_min: int
    created_at: datetime


class TenantCreated(BaseModel):
    tenant: TenantOut
    admin: UserOut
