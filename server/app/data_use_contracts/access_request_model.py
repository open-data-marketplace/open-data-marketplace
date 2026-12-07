"""Durable reviews bind an access request to one eventual Data Use Contract."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON, String


class AccessRequestReview(Base):
    __tablename__ = "access_request_review"
    __table_args__ = (
        UniqueConstraint(
            "requester_id", "request_key", name="uq_access_request_review_key"
        ),
        UniqueConstraint(
            "requester_agent_id", "request_key", name="uq_access_review_agent_key"
        ),
        CheckConstraint(
            "(requester_id IS NOT NULL) <> (requester_agent_id IS NOT NULL)",
            name="ck_access_review_requester_identity",
        ),
    )

    # The review belongs to its requester; catalogue roles do not reveal another user's intent.
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    requester_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    requester_agent_id: Mapped[int | None] = mapped_column(
        ForeignKey("external_agent.id", ondelete="CASCADE"), index=True
    )
    request_key: Mapped[str] = mapped_column(String(36), nullable=False)
    information: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    summary: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    contract_id: Mapped[int | None] = mapped_column(
        ForeignKey("data_use_contract.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
    )
    # A removed contract must never turn an already submitted review into a new request.
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
