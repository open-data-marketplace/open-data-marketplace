"""Keep logical proposals independent of canonical representation links."""

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import PRECISE_DATETIME, Base
from app.core.database.types import JSON, String, Text


class CollectionMappingAnalysis(Base):
    __tablename__ = "collection_mapping_analysis"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    requester_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    glossary_id: Mapped[int] = mapped_column(
        ForeignKey("glossary.id", ondelete="RESTRICT"), index=True
    )
    logical_model_id: Mapped[int] = mapped_column(
        ForeignKey("logical_data_model.id", ondelete="RESTRICT")
    )
    scope_context: Mapped[dict[str, object]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    prompt_version: Mapped[str] = mapped_column(String(64))
    model_identifier: Mapped[str] = mapped_column(String(128))
    provider: Mapped[str] = mapped_column(String(32))
    term_count: Mapped[int] = mapped_column(default=0)
    concept_count: Mapped[int] = mapped_column(default=0)
    total_batches: Mapped[int] = mapped_column(default=0)
    completed_batches: Mapped[int] = mapped_column(default=0)
    failed_batches: Mapped[int] = mapped_column(default=0)
    failure_code: Mapped[str | None] = mapped_column(String(64))
    completed_at: Mapped[datetime | None] = mapped_column()
    started_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME)


class CollectionMappingSuggestion(Base):
    __tablename__ = "collection_mapping_suggestion"
    __table_args__ = (
        CheckConstraint(
            "((logical_entity_id IS NOT NULL)::integer) + ((logical_attribute_id IS NOT NULL)::integer) = 1",
            name="ck_collection_mapping_target",
        ),
        UniqueConstraint(
            "analysis_id",
            "business_term_id",
            "logical_entity_id",
            name="uq_collection_mapping_entity",
        ),
        UniqueConstraint(
            "analysis_id",
            "business_term_id",
            "logical_attribute_id",
            name="uq_collection_mapping_attribute",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("collection_mapping_analysis.id", ondelete="CASCADE"), index=True
    )
    glossary_id: Mapped[int] = mapped_column(
        ForeignKey("glossary.id", ondelete="RESTRICT")
    )
    business_term_id: Mapped[int] = mapped_column(
        ForeignKey("business_term.id", ondelete="RESTRICT")
    )
    logical_entity_id: Mapped[int | None] = mapped_column(
        ForeignKey("logical_entity.id", ondelete="RESTRICT")
    )
    logical_attribute_id: Mapped[int | None] = mapped_column(
        ForeignKey("logical_attribute.id", ondelete="RESTRICT")
    )
    reason: Mapped[str] = mapped_column(Text)
    term_context: Mapped[dict[str, object]] = mapped_column(JSON)
    logical_context: Mapped[dict[str, object]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    reviewer_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    decided_at: Mapped[datetime | None] = mapped_column()
