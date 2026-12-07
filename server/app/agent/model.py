"""Owner-isolated conversations and atomic question/answer turns."""

from datetime import datetime
from typing import Literal

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON, String, Text


class AgentConversation(Base):
    __tablename__ = "agent_conversation"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(255))


class AgentMessage(Base):
    __tablename__ = "agent_message"
    __table_args__ = (
        UniqueConstraint(
            "conversation_id", "request_id", name="uq_agent_message_request"
        ),
        UniqueConstraint(
            "conversation_id", "position", name="uq_agent_message_position"
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("agent_conversation.id", ondelete="CASCADE"), index=True
    )
    request_id: Mapped[str] = mapped_column(String(36))
    position: Mapped[int] = mapped_column(nullable=False)
    prompt: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[
        Literal["running", "completed", "partial", "failed", "cancelled"]
    ] = mapped_column(String(16), default="running")
    sources: Mapped[list[dict[str, object]]] = mapped_column(JSON, default=list)
    evidence_refs: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    degraded: Mapped[bool] = mapped_column(default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class AgentGenerationCapacity(Base):
    # A single seeded row serializes admissions across all API workers.
    __tablename__ = "agent_generation_capacity"
    id: Mapped[int] = mapped_column(primary_key=True)


class AgentGenerationLease(Base):
    # Independent leases keep active work counted even if its user or conversation is deleted.
    __tablename__ = "agent_generation_lease"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    principal_id: Mapped[int] = mapped_column(index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
