"""AI Architect: conversations that propose workflows. Admin only, like the rest of authoring.

No route here publishes or runs a workflow; accepting only creates a draft.
"""

import uuid

from fastapi import APIRouter, Request, Response

from app.ai.providers import Provider
from app.api.deps import AdminContextDep
from app.models import AiSession
from app.schemas.ai import AiAccepted, AiMessageCreate, AiSessionOut, AiStatus
from app.services import ai_service

router = APIRouter(prefix="/ai", tags=["ai"])


def _provider(request: Request) -> Provider | None:
    return request.app.state.ai_provider


def _out(ai_session: AiSession) -> AiSessionOut:
    return AiSessionOut.model_validate(
        {
            "id": ai_session.id,
            "messages": ai_session.messages,
            "proposal": ai_session.last_proposal,
            "workflow_id": ai_session.workflow_id,
            "created_at": ai_session.created_at,
            "updated_at": ai_session.updated_at,
        }
    )


@router.get("/status", operation_id="getAiStatus")
def get_status(request: Request, _: AdminContextDep) -> AiStatus:
    provider = _provider(request)
    return AiStatus(available=provider is not None, provider=provider.name if provider else None)


@router.post("/sessions", status_code=201, operation_id="createAiSession")
def create_session(ctx: AdminContextDep) -> AiSessionOut:
    return _out(ai_service.create_session(ctx.session, ctx.user))


@router.get("/sessions/{session_id}", operation_id="getAiSession")
def get_session(session_id: uuid.UUID, ctx: AdminContextDep) -> AiSessionOut:
    return _out(ai_service.get_session(ctx.session, ctx.user, session_id))


@router.post("/sessions/{session_id}/messages", operation_id="sendAiMessage")
def send_message(
    session_id: uuid.UUID, body: AiMessageCreate, request: Request, ctx: AdminContextDep
) -> AiSessionOut:
    ai_session = ai_service.send_message(
        ctx.session, ctx.user, _provider(request), session_id, body.content.strip()
    )
    return _out(ai_session)


@router.post("/sessions/{session_id}/accept", operation_id="acceptAiProposal")
def accept(session_id: uuid.UUID, ctx: AdminContextDep) -> AiAccepted:
    workflow, created = ai_service.accept(ctx.session, ctx.user, session_id)
    return AiAccepted(workflow_id=workflow.id, created=created)


@router.delete("/sessions/{session_id}", status_code=204, operation_id="discardAiSession")
def discard(session_id: uuid.UUID, ctx: AdminContextDep) -> Response:
    ai_service.discard(ctx.session, ctx.user, session_id)
    return Response(status_code=204)
