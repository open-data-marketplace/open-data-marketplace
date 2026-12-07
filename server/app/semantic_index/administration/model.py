"""Worker presence is independent of whether the indexing queue has work."""

from datetime import datetime

from sqlalchemy import Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import PRECISE_DATETIME, Base
from app.core.database.types import String


class SemanticWorkerHeartbeat(Base):
    # Each process reports its own presence; expired heartbeats never imply a live worker.
    __tablename__ = "semantic_worker_heartbeat"
    __table_args__ = (
        UniqueConstraint("worker_id", name="uq_semantic_worker_heartbeat_worker"),
        Index("ix_semantic_worker_heartbeat_liveness", "state", "heartbeat_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    worker_id: Mapped[str] = mapped_column(String(255), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime] = mapped_column(PRECISE_DATETIME, nullable=False)
    heartbeat_at: Mapped[datetime] = mapped_column(PRECISE_DATETIME, nullable=False)
