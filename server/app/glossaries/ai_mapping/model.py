"""Durable analysis progress and independent review decisions."""

from datetime import datetime

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import PRECISE_DATETIME, Base
from app.core.database.types import JSON, String, Text


class MappingAnalysis(Base):
    """A queued metadata analysis, never an implicit approval of its proposals."""

    __tablename__ = "ai_mapping_analysis"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    requester_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    glossary_id: Mapped[int] = mapped_column(
        ForeignKey("glossary.id", ondelete="RESTRICT"), index=True
    )
    asset_id: Mapped[int] = mapped_column(ForeignKey("asset.id", ondelete="RESTRICT"))
    scope_context: Mapped[dict[str, object]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    prompt_version: Mapped[str] = mapped_column(String(64))
    model_identifier: Mapped[str] = mapped_column(String(128))
    provider: Mapped[str] = mapped_column(String(32))
    term_count: Mapped[int] = mapped_column(default=0)
    asset_count: Mapped[int] = mapped_column(default=0)
    total_batches: Mapped[int] = mapped_column(default=0)
    completed_batches: Mapped[int] = mapped_column(default=0)
    failed_batches: Mapped[int] = mapped_column(default=0)
    failure_code: Mapped[str | None] = mapped_column(String(64))
    completed_at: Mapped[datetime | None] = mapped_column()
    started_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME)


class MappingSuggestion(Base):
    """One durable proposal whose decision never clears neighboring proposals."""

    __tablename__ = "ai_mapping_suggestion"
    __table_args__ = (
        UniqueConstraint(
            "analysis_id",
            "business_term_id",
            "asset_id",
            name="uq_ai_mapping_suggestion_pair",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("ai_mapping_analysis.id", ondelete="CASCADE"), index=True
    )
    glossary_id: Mapped[int] = mapped_column(
        ForeignKey("glossary.id", ondelete="RESTRICT")
    )
    business_term_id: Mapped[int] = mapped_column(
        ForeignKey("business_term.id", ondelete="RESTRICT")
    )
    asset_id: Mapped[int] = mapped_column(ForeignKey("asset.id", ondelete="RESTRICT"))
    reason: Mapped[str] = mapped_column(Text)
    # Display snapshots keep review lists useful when catalogue metadata subsequently changes.
    term_context: Mapped[dict[str, object]] = mapped_column(JSON)
    asset_context: Mapped[dict[str, object]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    reviewer_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    decided_at: Mapped[datetime | None] = mapped_column()
