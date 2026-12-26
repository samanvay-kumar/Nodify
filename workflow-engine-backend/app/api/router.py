"""Mounts every app route under /api and documents the shared error response for all of them."""

from fastapi import APIRouter

from app.api import administration, ai, auth, platform, tasks, workflows
from app.schemas.common import ErrorResponse

# Declaring "default" also stops FastAPI from documenting its own 422 schema,
# which the error handlers never return.
api_router = APIRouter(
    prefix="/api",
    responses={"default": {"model": ErrorResponse, "description": "Error"}},
)
# Order matters only for the OpenAPI document, which lists paths in registration order.
for router in (
    auth.router,
    platform.router,
    administration.settings_router,
    administration.users_router,
    tasks.task_types_router,
    workflows.router,
    workflows.runs_router,
    tasks.router,
    tasks.files_router,
    tasks.notifications_router,
    administration.audit_router,
    ai.router,
):
    api_router.include_router(router)
