import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class AiStatus(BaseModel):
    available: bool
    provider: str | None = Field(description="The configured provider, when it has an API key")


class AiQuestion(BaseModel):
    field: str
    question: str
    options: list[str] = Field(default_factory=list)


class AiMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    kind: Literal["clarification", "proposal", "unsupported", "invalid"] | None = None
    content: str
    questions: list[AiQuestion] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list, description="Why a reply could not be used")
    created_at: datetime


class AiProposal(BaseModel):
    name: str
    summary: str
    graph: dict[str, Any] = Field(description="Passed validate_graph() when it was stored")


class AiSessionOut(BaseModel):
    id: uuid.UUID
    messages: list[AiMessage]
    proposal: AiProposal | None
    workflow_id: uuid.UUID | None = Field(description="Set once the proposal is accepted")
    created_at: datetime
    updated_at: datetime


class AiMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class AiAccepted(BaseModel):
    workflow_id: uuid.UUID
    created: bool = Field(description="False when an earlier accept already created the draft")
