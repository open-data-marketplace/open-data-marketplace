"""Operational cost evidence survives worker restarts without changing scan authority."""

from pydantic import JsonValue
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON


class ScanTelemetryRecord(Base):
    # One cumulative row per worker incarnation avoids per-Asset writes and replayed metric increments.
    __tablename__ = "source_scan_telemetry"
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_system_sync_run.id", ondelete="CASCADE"), primary_key=True
    )
    producer: Mapped[str] = mapped_column(String(36, collation="C"), primary_key=True)
    summary: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
