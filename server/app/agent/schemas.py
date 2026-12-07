"""The chat contract also supplies generated TypeScript types for the browser."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.investigations.contracts import AssistantPageContext
from app.semantic_index.model import SemanticEntityType
from app.semantic_index.retrieval.schemas import (
    Contract,
    DomainSummary,
    RetrievalServiceInfo,
)

ChatEntityType = (
    SemanticEntityType
    | Literal[
        "data_asset", "access_request", "source_system", "data_domain", "data_issue"
    ]
)
ChatScope = Literal["marketplace", "use_case_inspiration"]


class IssueSourceProvenance(Contract):
    """A conversation-owned receipt, never an access grant or a linked-subject grant."""

    evidence_id: str
    source_capability: Literal["data_issue"] = "data_issue"
    observed_at: datetime = Field(
        description="UTC observation time of the checked receipt."
    )
    expires_at: datetime = Field(
        description="UTC expiry; current permission is still required."
    )
    resource_version: int = Field(gt=0)
    updated_at: datetime


class ChatSource(Contract):
    # Missing versions in persisted JSON identify legacy narratives without issue grounding guarantees.
    evidence_contract_version: Literal[1] | None = 1
    entity_type: ChatEntityType
    entity_id: int = Field(gt=0, le=2**31 - 1)
    name: str
    description: str | None = None
    domain: DomainSummary | None = None
    status: str
    url: str
    evidence: tuple[str, ...] = ()
    provenance: IssueSourceProvenance | None = None


class ChatRequest(Contract):
    message: str = Field(min_length=1, max_length=4000)
    request_id: UUID
    scope: ChatScope = "marketplace"
    page_context: AssistantPageContext | None = None

    @field_validator("message")
    @classmethod
    def meaningful_message(cls, value: str) -> str:
        # A blank message cannot start a discovery turn.
        if not value.strip():
            raise ValueError("Enter a question")
        return value.strip()


class ChatTurn(Contract):
    id: str
    request_id: str | None = None
    prompt: str
    answer: str
    status: Literal["running", "completed", "partial", "failed", "cancelled"]
    sources: list[ChatSource]
    evidence_refs: list[str] = Field(default_factory=list)
    degraded: bool
    created_at: datetime


class ChatConversation(Contract):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    turns: list[ChatTurn] = Field(default_factory=list)


class ChatEvent(Contract):
    type: Literal[
        "message_started",
        "tool_started",
        "tool_completed",
        "answer_delta",
        "sources_updated",
        "message_completed",
        "message_failed",
    ]
    conversation_id: str
    message_id: str
    sequence: int
    text: str = ""
    tool: str | None = None
    sources: list[ChatSource] = Field(default_factory=list)
    degraded: bool = False
    partial: bool = False


class AgentReadiness(Contract):
    ready: bool
    reason: Literal["ready", "disabled", "missing_credentials"]


class AgentDiagnostics(Contract):
    provider_configured: bool
    model: str
    agent_registered: bool
    registered_tools: list[str]
    retrieval: RetrievalServiceInfo
    embedding_ready: bool
    vector_ready: bool
