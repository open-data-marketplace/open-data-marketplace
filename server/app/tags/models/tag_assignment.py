"""Polymorphic links; target existence and authority belong to future services."""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.database.base import Base
from app.core.database.types import CaseInsensitiveString as String
from app.tags.entity_types import SUPPORTED_ENTITY_TYPES, validate_entity_type


class TagAssignment(Base):
    # Target tables cannot share a conventional FK; services must check and clean them up.
    __tablename__ = "tag_assignments"
    __table_args__ = (
        UniqueConstraint(
            "tag_id",
            "entity_type",
            "entity_id",
            "source_system_id",
            name="uq_tag_assignments_target",
            postgresql_nulls_not_distinct=True,
        ),
        Index(
            "ix_tag_assignments_source_entity",
            "source_system_id",
            "entity_id",
            postgresql_where=text("source_system_id IS NOT NULL"),
        ),
        CheckConstraint(
            "source_system_id IS NULL OR (entity_type = 'data_asset' AND assigned_by IS NULL)",
            name="ck_tag_assignments_source_target",
        ),
        Index("ix_tag_assignments_entity", "entity_type", "entity_id"),
        CheckConstraint(
            "entity_type IN ("
            + ", ".join(repr(value) for value in SUPPORTED_ENTITY_TYPES)
            + ")",
            name="ck_tag_assignments_entity_type",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # The unique index begins with tag_id and already supports its FK and lookup needs.
    tag_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tags.id", name="fk_tag_assignments_tag", ondelete="CASCADE"),
        nullable=False,
    )
    entity_type: Mapped[str] = mapped_column(String(50, collation="C"), nullable=False)
    entity_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # User IDs are INTEGER in Marketplace; retain assignments after their author is deleted.
    assigned_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_tag_assignments_user", ondelete="SET NULL"),
        index=True,
    )

    # NULL denotes a manual link, even when its author is later deleted.
    source_system_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "source_system.id", name="fk_tag_assignments_source", ondelete="CASCADE"
        )
    )
    value: Mapped[str | None] = mapped_column(Text)

    @validates("entity_type")
    def validate_type(self, key: str, value: str) -> str:
        # Keep ORM assignments within the centrally supported catalogue vocabulary.
        return validate_entity_type(value)
