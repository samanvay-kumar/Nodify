"""The shared error response shape (ARCHITECTURE §9.2), published in OpenAPI as ErrorResponse."""

from pydantic import BaseModel, Field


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
