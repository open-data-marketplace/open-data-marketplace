"""Append-only ODCS evidence, independent of the complete contract's status."""

from datetime import datetime
from typing import Literal, get_args

from pydantic import JsonValue
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import Mapped, Mapper, mapped_column, relationship

from app.core.database.base import Base
from app.core.database.types import JSON, String, Text

RevisionType = Literal["requested", "addendum", "approval", "amendment", "rejection"]
RevisionStatus = Literal["draft", "committed", "approved", "superseded"]


class DataUseContractRevision(Base):
    """Every persisted snapshot is immutable, including any saved draft snapshot."""

    __tablename__ = "data_use_contract_revision"
    __table_args__ = (
        UniqueConstraint(
            "data_use_contract_id", "revision_number", name="uq_duc_revision_number"
        ),
        UniqueConstraint(
            "data_use_contract_id", "id", name="uq_duc_revision_contract_id"
        ),
        ForeignKeyConstraint(
            ["data_use_contract_id", "parent_revision_id"],
            [
                "data_use_contract_revision.data_use_contract_id",
                "data_use_contract_revision.id",
            ],
            name="fk_duc_revision_parent",
            ondelete="RESTRICT",
        ),
        CheckConstraint("revision_number > 0", name="ck_duc_revision_positive_number"),
        CheckConstraint(
            "(created_by_user_id IS NOT NULL) <> (created_by_agent_id IS NOT NULL)",
            name="ck_duc_revision_author",
        ),
        Index("ix_duc_revision_parent", "data_use_contract_id", "parent_revision_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    data_use_contract_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_use_contract.id", name="fk_duc_revision_contract", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    revision_number: Mapped[int] = mapped_column(nullable=False)
    parent_revision_id: Mapped[int | None] = mapped_column()
    revision_type: Mapped[RevisionType] = mapped_column(
        Enum(*get_args(RevisionType), name="duc_revision_type", validate_strings=True),
        nullable=False,
    )
    revision_status: Mapped[RevisionStatus] = mapped_column(
        Enum(
            *get_args(RevisionStatus), name="duc_revision_status", validate_strings=True
        ),
        nullable=False,
    )
    odcs_api_version: Mapped[str] = mapped_column(String(32), nullable=False)
    # Serialize each declaration once, alongside its immutable policy and approval evidence.
    odcs_yaml: Mapped[str | None] = mapped_column(Text(), nullable=True)
    odcs_document: Mapped[dict[str, JsonValue]] = mapped_column(JSON, nullable=False)
    addendums: Mapped[dict[str, JsonValue]] = mapped_column(JSON, nullable=False)
    # Preserve consumer intent even if legacy editable contract fields later change.
    request_context: Mapped[dict[str, JsonValue]] = mapped_column(JSON, nullable=False)
    change_summary: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_duc_revision_user", ondelete="RESTRICT"),
        index=True,
    )
    created_by_agent_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "external_agent.id", name="fk_duc_revision_agent", ondelete="RESTRICT"
        ),
        index=True,
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    # Read relationships follow the same composite identity used by database constraints.
    parent_revision: Mapped["DataUseContractRevision | None"] = relationship(
        foreign_keys=[data_use_contract_id, parent_revision_id],
        remote_side=[data_use_contract_id, id],
        viewonly=True,
    )


def _reject_mutation(
    _mapper: Mapper, _connection: object, _target: DataUseContractRevision
) -> None:
    # The original request and every subsequent event remain permanent evidence.
    raise ValueError("Data Use Contract revisions are immutable")


event.listen(DataUseContractRevision, "before_update", _reject_mutation)
event.listen(DataUseContractRevision, "before_delete", _reject_mutation)
