from datetime import datetime
from typing import Literal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import String, Text

RELATIONSHIP_TYPE_STATES = ("active", "retired")


class RelationshipType(Base):
    """A predicate vocabulary entry owned by exactly one glossary.

    Types are never shared between glossaries and never deleted: a retired type
    keeps the assertions that already use it but accepts no new ones.
    """

    __tablename__ = "relationship_type"
    __table_args__ = (
        CheckConstraint(
            "(created_by_id IS NOT NULL) <> (creator_application_id IS NOT NULL)",
            name="ck_relationship_type_creator_actor",
        ),
        CheckConstraint(
            "(updated_by_id IS NOT NULL) <> (updater_application_id IS NOT NULL)",
            name="ck_relationship_type_updater_actor",
        ),
        UniqueConstraint("glossary_id", "key", name="uq_relationship_type_key"),
        # Target of the composite FK that ties an assertion to its type's glossary.
        UniqueConstraint("glossary_id", "id", name="uq_relationship_type_glossary_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    glossary_id: Mapped[int] = mapped_column(
        ForeignKey(
            "glossary.id", name="fk_relationship_type_glossary", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    inverse_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    hierarchical: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    acyclic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    allow_self: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    state: Mapped[Literal["active", "retired"]] = mapped_column(
        Enum(
            *RELATIONSHIP_TYPE_STATES,
            name="relationship_type_state",
            validate_strings=True,
        ),
        nullable=False,
        default="active",
        server_default="active",
    )
    retired_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    retired_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_relationship_type_retired_by", ondelete="RESTRICT"
        ),
        nullable=True,
    )
    creator_application_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "external_agent.id",
            name="fk_relationship_type_creator_application",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    updater_application_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "external_agent.id",
            name="fk_relationship_type_updater_application",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_relationship_type_created_by", ondelete="RESTRICT"
        ),
        nullable=True,
    )
    updated_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_relationship_type_updated_by", ondelete="RESTRICT"
        ),
        nullable=True,
    )
    row_version: Mapped[int] = mapped_column(
        nullable=False, default=1, server_default=text("1")
    )


Index(
    "ix_relationship_type_glossary_state",
    RelationshipType.glossary_id,
    RelationshipType.state,
)
