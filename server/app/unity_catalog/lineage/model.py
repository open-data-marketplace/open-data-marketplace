"""Independent timing for read-only lineage extraction on an existing Source."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base


class LineageSchedule(Base):
    # Separate timing never changes the Source's metadata scan schedule or its Asset inventory.
    __tablename__ = "unity_lineage_schedule"
    __table_args__ = (
        CheckConstraint(
            "interval_minutes BETWEEN 1 AND 10080", name="ck_unity_lineage_interval"
        ),
        Index("ix_unity_lineage_schedule_due", "is_enabled", "next_run_at"),
    )
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="CASCADE"), primary_key=True
    )
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    interval_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=60, server_default="60"
    )
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_enqueued_at: Mapped[datetime | None] = mapped_column(DateTime)
