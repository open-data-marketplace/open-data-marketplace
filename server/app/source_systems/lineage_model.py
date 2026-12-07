"""Independent provider evidence supporting the shared visible Data Flow edge."""

from datetime import datetime

from pydantic import JsonValue
from sqlalchemy import DateTime, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON, String


class SourceLineageObservation(Base):
    __tablename__ = "source_lineage_observation"
    __table_args__ = (
        # Completion pages inspect only evidence refreshed by this run, rather than all retained provider history.
        Index("ix_lineage_observation_finalize", "last_run_id", "id"),
        UniqueConstraint(
            "source_system_id",
            "provider",
            "observation_key",
            name="uq_source_lineage_observation",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="RESTRICT"), index=True
    )
    provider: Mapped[str] = mapped_column(String(100))
    observation_key: Mapped[str] = mapped_column(String(64))
    relationship_id: Mapped[int] = mapped_column(
        ForeignKey("asset_relationship.id", ondelete="RESTRICT"), index=True
    )
    upstream_asset_id: Mapped[int] = mapped_column(
        ForeignKey("asset.id", ondelete="RESTRICT")
    )
    downstream_asset_id: Mapped[int] = mapped_column(
        ForeignKey("asset.id", ondelete="RESTRICT")
    )
    first_seen_at: Mapped[datetime] = mapped_column(DateTime)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime)
    first_run_id: Mapped[int] = mapped_column(
        ForeignKey("source_system_sync_run.id", ondelete="RESTRICT")
    )
    last_run_id: Mapped[int] = mapped_column(
        ForeignKey("source_system_sync_run.id", ondelete="RESTRICT")
    )
    scan_policy_id: Mapped[int | None] = mapped_column(
        ForeignKey("source_scan_policy.id", ondelete="RESTRICT")
    )
    policy_snapshot: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    evidence: Mapped[str | None] = mapped_column(String(500))
    coverage: Mapped[str] = mapped_column(String(20), default="partial")
