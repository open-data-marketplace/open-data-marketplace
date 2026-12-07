"""Authenticated chat APIs use server-owned identity and SSE over streamed POST."""

from contextlib import aclosing
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse

from app.authorization import policy
from app.core.database.session import SessionLocal
from app.core.dependencies import CurrentUser
from app.data_management_maturity.metric_measurement import SharedMetricRecordPage
from app.investigations import service as investigations
from app.investigations.contracts import (
    ContinuationPage,
    EvidenceEnvelope,
    InvestigationView,
    SelectedEntity,
)
from app.semantic_index.indexing.resources import offload
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.retrieval.factory import (
    IndependentContextDependency,
    RetrievalContextDependency,
    RetrievalServiceDependency,
    StreamingContextDependency,
)

from . import conversations
from .admission import GenerationAdmissionDependency
from .schemas import (
    AgentDiagnostics,
    AgentReadiness,
    ChatConversation,
    ChatEvent,
    ChatRequest,
)
from .service import authorized_history, stream_message
from .settings import agent_settings
from .tools import AgentContext, load_sources, tool_registry

router = APIRouter(prefix="/agent", tags=["Marketplace agent"])


@router.get("/readiness", response_model=AgentReadiness)
def readiness(user: CurrentUser) -> AgentReadiness:
    # Report configuration readiness without making a billable provider call.
    settings = agent_settings()
    return AgentReadiness(
        ready=settings.ready,
        reason="ready"
        if settings.ready
        else "disabled"
        if not settings.enabled
        else "missing_credentials",
    )


@router.post("/conversations", response_model=ChatConversation, status_code=201)
def create_conversation(user: CurrentUser) -> ChatConversation:
    # Identity comes exclusively from the authenticated cookie dependency.
    return conversations.create(user.id)


@router.get("/conversations", response_model=list[ChatConversation])
def list_conversations(user: CurrentUser) -> list[ChatConversation]:
    # Titles are owner-scoped and messages are fetched only on selection.
    return conversations.listing(user.id)


@router.delete("/conversations", status_code=204)
def delete_all_conversations(user: CurrentUser) -> Response:
    # Clean all applies only to the authenticated owner's chats and their stored messages.
    conversations.remove_all(user.id)
    return Response(status_code=204)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: UUID, user: CurrentUser) -> Response:
    # Ownership is checked in the same transaction that removes messages and sources.
    conversations.remove(str(conversation_id), user.id)
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}", response_model=ChatConversation)
async def get_conversation(
    conversation_id: UUID,
    context: IndependentContextDependency,
    retrieval: RetrievalServiceDependency,
) -> ChatConversation:
    # Refresh both visibility and current names before restoring source cards.
    principal_id = context.principal_id
    conversation = await offload(
        lambda: conversations.read(str(conversation_id), principal_id)
    )
    state = AgentContext(
        context, str(conversation_id), uuid4().hex, retrieval, agent_settings()
    )
    return await authorized_history(conversation, state)


@router.get(
    "/conversations/{conversation_id}/investigation", response_model=InvestigationView
)
def read_investigation(conversation_id: UUID, user: CurrentUser) -> InvestigationView:
    """Restore shared metric selectors without replaying model transcripts."""
    return investigations.read_context("general", str(conversation_id), user.id)


@router.get(
    "/conversations/{conversation_id}/evidence/{evidence_id}",
    response_model=EvidenceEnvelope,
)
def read_evidence(
    conversation_id: UUID,
    evidence_id: UUID,
    user: CurrentUser,
    context: RetrievalContextDependency,
) -> EvidenceEnvelope:
    """Recheck conversation ownership and the receipt's resource-specific read policy."""
    receipt = investigations.evidence(
        "general", str(conversation_id), str(evidence_id), user.id
    )
    if receipt.source_capability == "shared_metric_records":
        page = SharedMetricRecordPage.model_validate(receipt.payload["block"])
        kind = (
            Entity.DATA_PRODUCT
            if page.metric_id == "data_product.registered_reuse_pct"
            else Entity.USE_CASE
        )
        current = load_sources(
            [(kind, record.entity_id) for record in page.records], context
        )
        if len(current) != len(page.records):
            raise HTTPException(403, "Some records are no longer accessible")
    return receipt


@router.post(
    "/conversations/{conversation_id}/continuations/{reference}",
    response_model=ContinuationPage,
)
def continue_investigation(
    conversation_id: UUID,
    reference: UUID,
    user: CurrentUser,
    context: RetrievalContextDependency,
) -> ContinuationPage:
    """Advance an owner-bound checked page and recheck current record visibility."""
    page = investigations.continue_records(
        str(conversation_id), str(reference), user.id, kind="general"
    )
    if isinstance(page.page, SharedMetricRecordPage):
        kind = (
            Entity.DATA_PRODUCT
            if page.page.metric_id == "data_product.registered_reuse_pct"
            else Entity.USE_CASE
        )
        sources = load_sources(
            [(kind, record.entity_id) for record in page.page.records], context
        )
        if len(sources) != len(page.page.records):
            raise HTTPException(403, "Some records are no longer accessible")
        evidence_id, next_ref = investigations.capture_shared_metric_records(
            str(conversation_id), user.id, page.page
        )
        page = page.model_copy(
            update={"evidence_id": evidence_id, "continuation_ref": next_ref}
        )
    else:
        from .read_tools import sources as checked_sources

        # Maturity pages use the same disclosure checks and receipt store as native record reads.
        with SessionLocal() as db:
            checked_sources(
                context,
                db,
                [
                    (page.page.definition.entity_type, row.id)
                    for row in page.page.records
                ],
            )
        evidence_id, next_ref = investigations.capture_records(
            "general", str(conversation_id), user.id, page.page
        )
        page = page.model_copy(
            update={"evidence_id": evidence_id, "continuation_ref": next_ref}
        )
    return page


@router.post(
    "/conversations/{conversation_id}/evidence/{evidence_id}/select/{entity_id}",
    response_model=SelectedEntity,
)
def select_checked_record(
    conversation_id: UUID,
    evidence_id: UUID,
    entity_id: int,
    user: CurrentUser,
    context: RetrievalContextDependency,
) -> SelectedEntity:
    """Select only a record on an authorized checked page, never a browser-supplied identity alone."""
    read_evidence(conversation_id, evidence_id, user, context)
    return investigations.select_from_evidence(
        str(conversation_id), user.id, str(evidence_id), entity_id
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=ChatEvent,
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def post_message(
    conversation_id: UUID,
    body: ChatRequest,
    request: Request,
    context: StreamingContextDependency,
    retrieval: RetrievalServiceDependency,
    admission: GenerationAdmissionDependency,
) -> StreamingResponse:
    # Authentication is already closed; only a plain identity snapshot reaches generation.
    principal_id = context.principal_id
    # Resolve ownership before provider readiness to preserve isolation on all paths.
    await offload(lambda: conversations.read(str(conversation_id), principal_id))
    settings = agent_settings()
    model = getattr(request.app.state, "agent_model", None)
    if not settings.ready or model is None:
        raise HTTPException(
            503,
            "Marketplace AI is unavailable; ask an administrator to configure the server provider",
        )
    # Reserve aggregate capacity before creating a running turn or invoking the provider.
    await admission.acquire(principal_id, settings)
    message = await offload(
        lambda: conversations.begin(str(conversation_id), principal_id, body, settings)
    )
    state = AgentContext(
        context,
        str(conversation_id),
        uuid4().hex,
        retrieval,
        settings,
    )

    async def events():
        # StreamingResponse cancels this iterator on disconnect; the service stops the SDK.
        state.settings = settings.model_copy(
            update={"timeout_seconds": admission.remaining_seconds()}
        )
        async with aclosing(
            stream_message(state, message, model, body.scope, body.page_context)
        ) as stream:
            async for event in stream:
                yield f"event: {event.type}\ndata: {event.model_dump_json()}\n\n"

    iterator = events()
    admission.close_generation = iterator.aclose
    return StreamingResponse(
        iterator,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get("/diagnostics", response_model=AgentDiagnostics)
async def diagnostics(
    request: Request, user: CurrentUser, retrieval: RetrievalServiceDependency
) -> AgentDiagnostics:
    # Only administrators may inspect model, tool registration and dependency readiness.
    if not policy.is_admin(user):
        raise HTTPException(403, "Administrator access required")
    settings = agent_settings()
    info = await retrieval.get_info()
    embedding = getattr(request.app.state, "embedding_service", None)
    return AgentDiagnostics(
        provider_configured=settings.ready,
        model=settings.model,
        agent_registered=getattr(request.app.state, "agent_model", None) is not None,
        registered_tools=[tool.name for tool in tool_registry()],
        retrieval=info,
        embedding_ready=bool(embedding and await embedding.is_ready()),
        vector_ready=info.vector_available,
    )
