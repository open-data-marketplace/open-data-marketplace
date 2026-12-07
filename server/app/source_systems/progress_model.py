"""Disposable per-scope display projection; staging receipts alone certify coverage."""

from datetime import datetime

from pydantic import JsonValue
from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON


class ScanScopeDisplay(Base):
    # A single scope snapshot replaces growing run-wide display documents atomically with application.
    __tablename__ = "source_scan_scope_display"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_system_sync_run.id", ondelete="CASCADE")
    )
    epoch: Mapped[int] = mapped_column(Integer)
    scope_id: Mapped[str] = mapped_column(String(700, collation="C"))
    catalog_folded: Mapped[str] = mapped_column(Text(collation="C"))
    schema_folded: Mapped[str] = mapped_column(Text(collation="C"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
    __table_args__ = (
        UniqueConstraint("run_id", "epoch", "scope_id", name="uq_scan_scope_display"),
        Index(
            "ix_scan_scope_display_page", "run_id", "epoch", "started_at", "scope_id"
        ),
    )
