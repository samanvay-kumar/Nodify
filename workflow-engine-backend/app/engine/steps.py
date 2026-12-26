"""What node handlers receive and return, shared by the in-memory simulator and the DB runner.

Handlers never touch the database or the network directly: outbound HTTP goes through
``StepEnv.http`` and user lookups through ``StepEnv.users``, so each runner supplies its own.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol


class StepKind(StrEnum):
    ADVANCE = "advance"
    PAUSE = "pause"
    RETRY = "retry"
    FAIL = "fail"


# The node_runs.status a result leaves behind. A retry keeps the row open for the next attempt.
NODE_RUN_STATUS = {
    StepKind.ADVANCE: "success",
    StepKind.PAUSE: "waiting",
    StepKind.RETRY: "running",
    StepKind.FAIL: "failed",
}


@dataclass(frozen=True)
class TaskRequest:
    task_type_id: uuid.UUID
    assignee_id: uuid.UUID
    title: str
    instructions: str = ""
    context: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class StepResult:
    kind: StepKind
    handle: str | None = None
    output: Any = None
    error: dict[str, Any] | None = None
    # The rendered node config, with credentials redacted, as stored in node_runs.input.
    input: dict[str, Any] = field(default_factory=dict)
    attempts: int = 1
    retry_in_seconds: float | None = None
    task: TaskRequest | None = None

    def run_error(self, node_id: str) -> dict[str, Any]:
        """The run's ``error`` record when this result ends the run as failed (§7)."""
        message = (self.error or {}).get("message", "node failed")
        return {"node_id": node_id, "message": message, "attempts": self.attempts}


@dataclass(frozen=True)
class OutboundRequest:
    method: str
    url: str
    headers: dict[str, str]
    content: bytes | None
    timeout_seconds: float


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    body: Any


class HttpTransportError(Exception):
    """No HTTP response: timeout, refused connection, DNS failure. The message is safe to store."""


HttpSender = Callable[[OutboundRequest], HttpResponse]


class UserDirectory(Protocol):
    def find_active_user(self, reference: str) -> uuid.UUID | None:
        """The id of the active user in this tenant whose id or email is ``reference``."""
        ...


@dataclass(frozen=True)
class StepEnv:
    run_id: uuid.UUID
    signing_secret: str
    http: HttpSender
    users: UserDirectory
    # 1-based attempt number of this visit to the node; only webhooks make more than one.
    attempt: int = 1
