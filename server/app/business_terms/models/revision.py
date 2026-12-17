from datetime import datetime
from typing import Literal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ColumnElement,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    case,
    event,
    select,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, Mapper, mapped_column, relationship

from app.business_terms.models.term import BusinessTerm, _required
from app.core.database.base import Base
from app.core.database.types import String, Text

REVISION_STATES = ("draft", "published", "superseded", "discarded")
# Content columns that can never change once a revision row exists.
IMMUTABLE_REVISION_COLUMNS = (
    "business_term_id",
    "revision_number",
    "parent_revision_id",
    "_name",
    "_definition",
    "is_context_only",
    "kind",
    "change_reason",
    "created_by_id",
    "creator_application_id",
    "creator_agent_id",
)
IMMUTABLE_PROPERTY_COLUMNS = ("revision_id", "ordinal", "name", "value")


class BusinessTermRevision(Base):
    """Immutable content snapshot of a business term.

    Content columns never change after insert; only the lifecycle columns
    (state, published_by_id, published_at) are updated.
    """

    __tablename__ = "business_term_revision"
    __table_args__ = (
        UniqueConstraint(
            "business_term_id", "revision_number", name="uq_term_revision_number"
        ),
        UniqueConstraint("business_term_id", "id", name="uq_term_revision_term_id"),
        ForeignKeyConstraint(
            ["business_term_id", "parent_revision_id"],
            ["business_term_revision.business_term_id", "business_term_revision.id"],
            name="fk_term_revision_parent",
            ondelete="RESTRICT",
        ),
        Index("ix_term_revision_term_state", "business_term_id", "state"),
        CheckConstraint(
            "num_nonnulls(created_by_id, creator_application_id, creator_agent_id) = 1",
            name="ck_term_revision_creator_actor",
        ),
        CheckConstraint(
            "(is_context_only AND name IS NULL AND definition IS NULL) OR "
            "(NOT is_context_only AND name IS NOT NULL AND definition IS NOT NULL)",
            name="ck_term_revision_content_scope",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    business_term_id: Mapped[int] = mapped_column(
        ForeignKey(
            "business_term.id", name="fk_term_revision_term", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    revision_number: Mapped[int] = mapped_column(nullable=False)
    parent_revision_id: Mapped[int | None] = mapped_column(nullable=True)
    # Kind belongs to the reviewed definition and cannot change on an existing snapshot.
    kind: Mapped[Literal["business_term", "business_object", "business_attribute"]] = (
        mapped_column(
            Enum(
                "business_term",
                "business_object",
                "business_attribute",
                name="business_term_kind",
                validate_strings=True,
            ),
            nullable=False,
            default="business_term",
            server_default="business_term",
        )
    )
    is_context_only: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    _name: Mapped[str | None] = mapped_column("name", String(255), nullable=True)
    _definition: Mapped[str | None] = mapped_column("definition", Text, nullable=True)
    change_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    state: Mapped[Literal["draft", "published", "superseded", "discarded"]] = (
        mapped_column(
            Enum(
                *REVISION_STATES,
                name="business_term_revision_state",
                validate_strings=True,
            ),
            nullable=False,
            default="draft",
            server_default="draft",
        )
    )
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_term_revision_created_by", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    creator_application_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "external_agent.id",
            name="fk_term_revision_creator_application",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    # Independent agent authors remain distinct from applications and accountable human owners.
    creator_agent_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "external_agent.id",
            name="fk_term_revision_creator_agent",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    publisher_application_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "external_agent.id",
            name="fk_term_revision_publisher_application",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    # Publisher provenance is independent of the immutable content author.
    publisher_agent_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "external_agent.id",
            name="fk_term_revision_publisher_agent",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    published_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_term_revision_published_by", ondelete="RESTRICT"
        ),
        nullable=True,
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    _context_term: Mapped[BusinessTerm] = relationship(foreign_keys=[business_term_id])

    @hybrid_property
    def name(self) -> str:
        # A local review package displays current shared meaning, never a copied semantic snapshot.
        return (
            self._context_term.name if self.is_context_only else _required(self._name)
        )

    @name.inplace.setter
    def _set_name(self, value: str) -> None:
        self._name = value

    @name.inplace.expression
    @classmethod
    def _name_expression(cls) -> ColumnElement[str]:
        return case(
            (
                cls.is_context_only,
                select(BusinessTerm.name)
                .where(BusinessTerm.id == cls.business_term_id)
                .correlate_except(BusinessTerm)
                .scalar_subquery(),
            ),
            else_=cls._name,
        )

    @hybrid_property
    def definition(self) -> str:
        return (
            self._context_term.definition
            if self.is_context_only
            else _required(self._definition)
        )

    @definition.inplace.setter
    def _set_definition(self, value: str) -> None:
        self._definition = value

    @definition.inplace.expression
    @classmethod
    def _definition_expression(cls) -> ColumnElement[str]:
        return case(
            (
                cls.is_context_only,
                select(BusinessTerm.definition)
                .where(BusinessTerm.id == cls.business_term_id)
                .correlate_except(BusinessTerm)
                .scalar_subquery(),
            ),
            else_=cls._definition,
        )


class BusinessTermRevisionProperty(Base):
    """One repeatable name/value pair belonging to a revision snapshot."""

    __tablename__ = "business_term_revision_property"
    __table_args__ = (
        UniqueConstraint("revision_id", "ordinal", name="uq_revision_property_ordinal"),
        Index("ix_revision_property_name", "name", "revision_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    revision_id: Mapped[int] = mapped_column(
        ForeignKey(
            "business_term_revision.id",
            name="fk_revision_property_revision",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    ordinal: Mapped[int] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)


def _reject_changes(columns: tuple[str, ...]):
    def guard(_mapper: Mapper, _connection: object, target: Base) -> None:
        from sqlalchemy import inspect

        state = inspect(target)
        changed = [c for c in columns if state.attrs[c].history.has_changes()]
        if changed:
            raise ValueError(f"Revision content is immutable: {', '.join(changed)}")

    return guard


def _reject_delete(_mapper: Mapper, _connection: object, _target: Base) -> None:
    raise ValueError("Revision history cannot be deleted")


for _model, _columns in (
    (BusinessTermRevision, IMMUTABLE_REVISION_COLUMNS),
    (BusinessTermRevisionProperty, IMMUTABLE_PROPERTY_COLUMNS),
):
    event.listen(_model, "before_update", _reject_changes(_columns))
    event.listen(_model, "before_delete", _reject_delete)
