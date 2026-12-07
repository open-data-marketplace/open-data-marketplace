"""Retain compatibility findings separately from immutable release evidence."""

from typing import Literal

from pydantic import JsonValue
from sqlalchemy import ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON, String

CompatibilityStatus = Literal["not_assessed", "compatible", "broken", "unknown"]


class ProductCompatibilityAssessment(Base):
    """Findings from a scan or Source removal for one exact release."""

    __tablename__ = "product_compatibility_assessment"
    __table_args__ = (
        UniqueConstraint(
            "release_id", "scan_run_id", name="uq_product_compatibility_scan"
        ),
        Index(
            "ix_product_compatibility_source", "release_id", "source_system_id", "id"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    release_id: Mapped[int] = mapped_column(
        ForeignKey("data_product_release.id", ondelete="RESTRICT"), nullable=False
    )
    # Historical Source/scan identities survive ordinary operational history deletion.
    source_system_id: Mapped[int] = mapped_column(nullable=False)
    scan_run_id: Mapped[int | None] = mapped_column(nullable=True)
    status: Mapped[CompatibilityStatus] = mapped_column(String(20), nullable=False)
    findings: Mapped[list[JsonValue]] = mapped_column(JSON, nullable=False)
    warnings: Mapped[list[JsonValue]] = mapped_column(JSON, nullable=False)
