"""Structures shared across API areas: health, the error shape (ARCHITECTURE §9.2), run status."""

from typing import Literal

from pydantic import BaseModel, Field

RunStatus = Literal["queued", "running", "paused", "success", "failed"]


class HealthResponse(BaseModel):
    status: Literal["ok"]


class ErrorDetail(BaseModel):
    field: str = Field(
        description="Dotted path inside the request, e.g. 'email' or 'fields.reason'"
    )
    message: str


class ErrorBody(BaseModel):
    code: str = Field(description="Stable machine-readable code, e.g. 'not_found'")
    message: str
    details: list[ErrorDetail] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    error: ErrorBody
