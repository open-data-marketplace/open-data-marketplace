"""Application-owned retry receipts reference the existing durable scan queue."""

from datetime import datetime
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON, String

MetadataOutcome = Literal[
    "queued", "running", "complete", "partial", "failed", "cancelled"
]


class ApplicationCatalogScanRequest(Base):
    # Historical references survive source and credential cleanup without resurrecting consumed requests.
    __tablename__ = "application_catalog_scan_request"
    __table_args__ = (
        UniqueConstraint(
            "application_id", "key_sha256", name="uq_application_scan_key"
        ),
        Index("ix_application_scan_owner", "application_id", "original_domain_id"),
        Index("ix_application_scan_source", "source_system_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(String(36), unique=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("external_agent.id", ondelete="RESTRICT")
    )
    original_domain_id: Mapped[int]
    credential_id: Mapped[int]
    source_system_id: Mapped[int]
    catalog_id: Mapped[int]
    catalog_name: Mapped[str] = mapped_column(String(255))
    qualified_name: Mapped[str] = mapped_column(String(700, collation="C"))
    provider_identity: Mapped[str] = mapped_column(String(255))
    scope_revision: Mapped[str] = mapped_column(String(64))
    authorization_inputs: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
    key_sha256: Mapped[str] = mapped_column(String(64))
    request_sha256: Mapped[str] = mapped_column(String(64))
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("source_system_sync_run.id", ondelete="SET NULL"), unique=True
    )
    metadata_outcome: Mapped[MetadataOutcome] = mapped_column(
        String(20), default="queued", server_default="queued"
    )
    target_observed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )
    metadata_complete: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )
    assessed_at: Mapped[datetime | None] = mapped_column(DateTime)
    terminal_receipt: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
