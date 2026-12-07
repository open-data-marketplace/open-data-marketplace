"""Short-lived staged workbook data; term identities and revisions remain in their existing tables."""

from datetime import datetime
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    UniqueConstraint,
    event,
    inspect,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON, String


class ExcelImport(Base):
    # A durable session serializes remediation/commit across workers and makes retries idempotent.
    __tablename__ = "glossary_excel_import"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ready', 'invalid', 'committed')", name="ck_excel_import_status"
        ),
        Index("ix_excel_import_expiry", "expires_at"),
        Index("ix_excel_import_owner", "glossary_id", "uploaded_by"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    glossary_id: Mapped[int] = mapped_column(
        ForeignKey("glossary.id", ondelete="CASCADE"), nullable=False
    )
    uploaded_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[Literal["ready", "invalid", "committed"]] = mapped_column(
        String(16), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    committed_at: Mapped[datetime | None]
    summary: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False, default=dict)
    result: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    row_version: Mapped[int] = mapped_column(
        nullable=False, default=1, server_default="1"
    )
    __mapper_args__ = {"version_id_col": row_version}


class ExcelImportRow(Base):
    # Original values never change during remediation; drafts and results contain no workbook executable content.
    __tablename__ = "glossary_excel_import_row"
    __table_args__ = (
        UniqueConstraint("import_id", "row_number", name="uq_excel_import_row_number"),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    import_id: Mapped[str] = mapped_column(
        ForeignKey("glossary_excel_import.id", ondelete="CASCADE"), nullable=False
    )
    row_number: Mapped[int] = mapped_column(nullable=False)
    original: Mapped[dict[str, str | None]] = mapped_column(JSON, nullable=False)
    values: Mapped[dict[str, str | None]] = mapped_column(JSON, nullable=False)
    validation: Mapped[dict[str, JsonValue]] = mapped_column(
        JSON, nullable=False, default=dict
    )


@event.listens_for(ExcelImportRow, "before_update")
def retain_original(_mapper, _connection, row: ExcelImportRow) -> None:
    # Remediation changes values and diagnostics only; the uploaded evidence and its row identity remain immutable.
    if any(
        inspect(row).attrs[key].history.has_changes()
        for key in ("original", "import_id", "row_number")
    ):
        raise ValueError("Original Excel row values and identity are immutable")
