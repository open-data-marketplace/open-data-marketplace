"""Durable queue and score history for submitted Product revisions."""

from datetime import datetime
from decimal import Decimal

from pydantic import JsonValue
from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base


class DataProductReview(Base):
    """Keep each score and its evidence with the submission that prompted it."""

    __tablename__ = "data_product_review"
    __table_args__ = (
        UniqueConstraint(
            "data_product_id", "product_revision", name="uq_product_review_revision"
        ),
        Index("ix_product_review_queue", "status", "id"),
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="ck_product_review_status",
        ),
        CheckConstraint(
            "average_score BETWEEN 1 AND 10", name="ck_product_review_score"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    data_product_id: Mapped[int] = mapped_column(
        ForeignKey("data_product.id", ondelete="CASCADE")
    )
    submitted_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_product_review_submitter", ondelete="SET NULL"),
        index=True,
    )
    product_revision: Mapped[datetime]
    product_status: Mapped[str] = mapped_column(String(20))
    published_version: Mapped[str | None] = mapped_column(String(64))
    rubric_version: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(20))
    evidence: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
    results: Mapped[list[JsonValue]] = mapped_column(JSON)
    average_score: Mapped[Decimal | None] = mapped_column(Numeric(3, 1))
    completed_at: Mapped[datetime | None]
    error_code: Mapped[str | None] = mapped_column(String(40))
