"""Responses of the external trigger API (ARCHITECTURE §9.2)."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import RunStatus


class TriggerAccepted(BaseModel):
    """202: async, or a sync call that paused, timed out or found the wait capacity full."""

    run_id: uuid.UUID
    status: RunStatus
    status_url: str = Field(description="Poll with GET and the X-Poll-Token header")
    poll_token: str


class TriggerFinished(BaseModel):
    """200: a sync call whose run ended within SYNC_WAIT_SECONDS."""

    run_id: uuid.UUID
    status: Literal["success", "failed"]
    output: Any = None
    error: dict[str, Any] | None = None


class ExternalRunStatus(BaseModel):
    run_id: uuid.UUID
    status: RunStatus
    output: Any = None
    error: dict[str, Any] | None = None
    created_at: datetime
    finished_at: datetime | None = None
