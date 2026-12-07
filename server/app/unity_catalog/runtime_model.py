"""Window receipts separate optional runtime coverage from metadata and declared lineage."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import String


class RuntimeLineageCheckpoint(Base):
    # Scope and connection revisions each advance independently; narrow scans cannot skip broad history.
    __tablename__ = "unity_runtime_lineage_checkpoint"
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="CASCADE"), primary_key=True
    )
    scope_key: Mapped[str] = mapped_column(String(64, collation="C"), primary_key=True)
    completed_through: Mapped[datetime] = mapped_column(DateTime)


class RuntimeLineageWindow(Base):
    # Pin one bounded query interval to a run so a recovered worker retries the identical window.
    __tablename__ = "unity_runtime_lineage_window"
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_system_sync_run.id", ondelete="CASCADE"), primary_key=True
    )
    scope_key: Mapped[str] = mapped_column(String(64, collation="C"))
    window_start: Mapped[datetime] = mapped_column(DateTime)
    window_end: Mapped[datetime] = mapped_column(DateTime)
    complete: Mapped[bool] = mapped_column(default=False)
