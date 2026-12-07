"""Persist physical proposals without creating implementation assertions."""

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import PRECISE_DATETIME, Base
from app.core.database.types import JSON, String, Text


class PhysicalMappingAnalysis(Base):
    __tablename__ = "physical_mapping_analysis"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    requester_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    logical_model_id: Mapped[int] = mapped_column(
        ForeignKey("logical_data_model.id", ondelete="RESTRICT"), index=True
    )
    asset_id: Mapped[int] = mapped_column(ForeignKey("asset.id", ondelete="RESTRICT"))
    scope_context: Mapped[dict[str, object]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    prompt_version: Mapped[str] = mapped_column(String(64))
    model_identifier: Mapped[str] = mapped_column(String(128))
    provider: Mapped[str] = mapped_column(String(32))
    concept_count: Mapped[int] = mapped_column(default=0)
    asset_count: Mapped[int] = mapped_column(default=0)
    total_batches: Mapped[int] = mapped_column(default=0)
    completed_batches: Mapped[int] = mapped_column(default=0)
    failed_batches: Mapped[int] = mapped_column(default=0)
    failure_code: Mapped[str | None] = mapped_column(String(64))
    completed_at: Mapped[datetime | None] = mapped_column()
    started_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME)


class PhysicalMappingSuggestion(Base):
    __tablename__ = "physical_mapping_suggestion"
    __table_args__ = (
        CheckConstraint(
            "((logical_entity_id IS NOT NULL)::integer) + ((logical_attribute_id IS NOT NULL)::integer) = 1",
            name="ck_physical_mapping_concept",
        ),
        UniqueConstraint(
            "analysis_id",
            "logical_entity_id",
            "asset_id",
            name="uq_physical_mapping_entity",
        ),
        UniqueConstraint(
            "analysis_id",
            "logical_attribute_id",
            "asset_id",
            name="uq_physical_mapping_attribute",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("physical_mapping_analysis.id", ondelete="CASCADE"), index=True
    )
    logical_entity_id: Mapped[int | None] = mapped_column(
        ForeignKey("logical_entity.id", ondelete="RESTRICT")
    )
    logical_attribute_id: Mapped[int | None] = mapped_column(
        ForeignKey("logical_attribute.id", ondelete="RESTRICT")
    )
    asset_id: Mapped[int] = mapped_column(ForeignKey("asset.id", ondelete="RESTRICT"))
    reason: Mapped[str] = mapped_column(Text)
    logical_context: Mapped[dict[str, object]] = mapped_column(JSON)
    asset_context: Mapped[dict[str, object]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    reviewer_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    decided_at: Mapped[datetime | None] = mapped_column()
