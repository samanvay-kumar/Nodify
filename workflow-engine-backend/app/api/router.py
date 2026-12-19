"""Mounts every app route under /api and documents the shared error response for all of them."""

from fastapi import APIRouter

from app.api import health
from app.schemas.errors import ErrorResponse

# Declaring "default" also stops FastAPI from documenting its own 422 schema,
# which the error handlers never return.
api_router = APIRouter(
    prefix="/api",
    responses={"default": {"model": ErrorResponse, "description": "Error"}},
)
api_router.include_router(health.router)
