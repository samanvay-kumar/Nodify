"""AI Architect conversations: ownership, turn persistence and accepting a proposal as a draft.

A session belongs to one tenant (RLS) and one user (checked here). A turn ends the request's
transaction before the agent calls the model, then stores the result in a new short
transaction, and only if the session's ``revision`` is unchanged, so concurrent messages
cannot interleave. Accepting revalidates against the current catalogue with the same
validator as publishing and creates exactly one workflow draft; it never publishes.
"""

import logging
import math
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.agent import AgentDeps, Conversation, TurnResult, run_turn
from app.ai.context import load_authoring_context
from app.ai.providers import ChatMessage, Provider, ProviderError
from app.core.errors import AppError
from app.core.logging import log_event
from app.engine.graph import validate_graph
from app.models import AiSession, User, Workflow
from app.schemas.common import ErrorDetail
from app.services import workflow_service

logger = logging.getLogger(__name__)

_PROVIDER_ERRORS = {
    "timeout": (504, "ai_timeout", "AI Architect's models took too long to answer."),
    "rate_limited": (429, "ai_rate_limited", "AI Architect's models are busy right now."),
    "unavailable": (503, "ai_unavailable", "AI Architect's model providers are unavailable."),
    "rejected": (503, "ai_unavailable", "AI Architect's provider rejected the server's API key."),
    "malformed": (502, "ai_bad_reply", "AI Architect returned an unreadable reply. Try again."),
}


def unavailable() -> AppError:
    return AppError(
        503,
        "ai_not_configured",
        "AI Architect is not configured on this server. Set AI_PROVIDER and its API key.",
    )


def create_session(session: Session, user: User) -> AiSession:
    ai_session = AiSession(tenant_id=user.tenant_id, created_by=user.id)
    session.add(ai_session)
    session.commit()
    return ai_session


def get_session(
    session: Session, user: User, session_id: uuid.UUID, *, for_update: bool = False
) -> AiSession:
    # RLS hides other tenants' sessions; the owner check hides colleagues' conversations.
    statement = select(AiSession).where(AiSession.id == session_id, AiSession.created_by == user.id)
    if for_update:
        statement = statement.with_for_update()
    ai_session = session.scalar(statement)
    if ai_session is None:
        raise AppError(404, "not_found", "Conversation not found")
    return ai_session


def discard(session: Session, user: User, session_id: uuid.UUID) -> None:
    """Drops the conversation and its proposal; any workflow already created is kept."""
    session.delete(get_session(session, user, session_id, for_update=True))
    session.commit()


def _accepted_conflict() -> AppError:
    return AppError(
        409, "already_accepted", "This proposal was already saved as a draft. Start a new one."
    )


def _history(messages: list[dict[str, Any]]) -> list[ChatMessage]:
    history = []
    for message in messages:
        content = message.get("content", "")
        if message.get("role") == "assistant" and message.get("questions"):
            asked = "\n".join(f"- {q.get('question')}" for q in message["questions"])
            content = f"{content}\n{asked}"
        role = "assistant" if message.get("role") == "assistant" else "user"
        history.append(ChatMessage(role, content))
    return history


def _now() -> datetime:
    return datetime.now(UTC)


def send_message(
    session: Session,
    user: User,
    provider: Provider | None,
    session_id: uuid.UUID,
    text: str,
) -> AiSession:
    if provider is None:
        raise unavailable()
    loaded_revision: int | None = None

    def load() -> Conversation:
        nonlocal loaded_revision
        ai_session = get_session(session, user, session_id)
        if ai_session.workflow_id is not None:
            raise _accepted_conflict()
        loaded_revision = ai_session.revision
        context = load_authoring_context(
            session, workflow_service.tenant_catalogue(session), user.id
        )
        conversation = Conversation(
            history=_history(ai_session.messages),
            previous=ai_session.last_proposal,
            context=context,
        )
        session.commit()  # no transaction stays open while the model answers
        return conversation

    def store(result: TurnResult) -> None:
        ai_session = get_session(session, user, session_id, for_update=True)
        if ai_session.revision != loaded_revision or ai_session.workflow_id is not None:
            session.rollback()
            raise AppError(
                409,
                "conversation_changed",
                "Another message was handled at the same time. Reload the conversation.",
            )
        now = _now().isoformat()
        assistant: dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "role": "assistant",
            "kind": result.kind,
            "content": result.message,
            "created_at": now,
        }
        if result.questions:
            assistant["questions"] = result.questions
        if result.issues:
            assistant["issues"] = result.issues
        user_message = {"id": str(uuid.uuid4()), "role": "user", "content": text, "created_at": now}
        ai_session.messages = [*ai_session.messages, user_message, assistant]
        if result.proposal is not None:
            ai_session.last_proposal = result.proposal
        ai_session.revision += 1
        ai_session.updated_at = _now()
        session.commit()

    try:
        run_turn(session_id, text, AgentDeps(provider=provider, load=load, store=store))
    except ProviderError as exc:
        status, code, message = _PROVIDER_ERRORS[exc.code]
        if exc.code in ("rate_limited", "unavailable", "timeout"):
            # Nothing was stored, so the conversation is intact and the message can be resent.
            wait = f" in about {math.ceil(exc.retry_after)} seconds" if exc.retry_after else ""
            message = f"{message} Your conversation is saved; send your message again{wait}."
        raise AppError(status, code, message) from exc
    return get_session(session, user, session_id)


def accept(session: Session, user: User, session_id: uuid.UUID) -> tuple[Workflow, bool]:
    """The draft created from the proposal, and whether this call created it.

    The session row lock makes a repeated or concurrent accept return the same workflow.
    """
    ai_session = get_session(session, user, session_id, for_update=True)
    if ai_session.workflow_id is not None:
        workflow = workflow_service.get_workflow(session, ai_session.workflow_id)
        session.commit()
        return workflow, False
    proposal = ai_session.last_proposal
    if not proposal:
        raise AppError(409, "no_proposal", "There is no proposal to accept yet")
    # Users and task types may have changed since the preview: check the current catalogue.
    issues = validate_graph(proposal["graph"], workflow_service.tenant_catalogue(session))
    if issues:
        raise AppError(
            422,
            "invalid_graph",
            "The proposal no longer passes validation. Ask AI Architect to update it.",
            [ErrorDetail(field=issue.field, message=issue.message) for issue in issues],
        )
    workflow = workflow_service.add_workflow(session, user, proposal["name"], proposal["graph"])
    ai_session.workflow_id = workflow.id
    ai_session.updated_at = _now()
    session.commit()
    log_event(
        logger,
        logging.INFO,
        "ai.proposal_accepted",
        tenant_id=user.tenant_id,
        session_id=ai_session.id,
        workflow_id=workflow.id,
    )
    return workflow, True
