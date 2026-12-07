"""Private non-executable editor buffers and atomic mutation retry receipts."""

from pydantic import JsonValue
from sqlalchemy import ForeignKey, ForeignKeyConstraint, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON, String


class CatalogEditorDraft(Base):
    # A source-policy ID is its own namespace: group-policy IDs cannot address this private buffer.
    __tablename__ = "source_catalog_editor_draft"
    __table_args__ = (
        ForeignKeyConstraint(
            ["policy_id", "source_system_id"],
            ["source_scan_policy.id", "source_scan_policy.source_system_id"],
            name="fk_catalog_editor_policy",
            ondelete="CASCADE",
        ),
        UniqueConstraint("policy_id", "user_id", name="uq_catalog_editor_user_policy"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_system_id: Mapped[int] = mapped_column(Integer)
    policy_id: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    revision: Mapped[int] = mapped_column(Integer, default=1)
    base_policy_revision: Mapped[int] = mapped_column(Integer)
    content: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON, nullable=True)


class CatalogMutationReceipt(Base):
    # The receipt and the complete executable mutation commit in one transaction.
    __tablename__ = "source_catalog_mutation_receipt"
    __table_args__ = (
        ForeignKeyConstraint(
            ["policy_id", "source_system_id"],
            ["source_scan_policy.id", "source_scan_policy.source_system_id"],
            name="fk_catalog_receipt_policy",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "policy_id", "user_id", "request_id", name="uq_catalog_receipt_request"
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_system_id: Mapped[int] = mapped_column(Integer)
    policy_id: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    request_id: Mapped[str] = mapped_column(String(64))
    request_hash: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
