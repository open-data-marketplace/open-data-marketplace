from typing import Literal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base

RELATIONSHIP_STATES = ("draft", "published", "retired")


class BusinessTermRelationship(Base):
    """A directed subject - predicate - object assertion between stable term ids.

    Endpoints are ``business_term.id`` values, never names or revision rows.
    The assertion is owned by the subject's glossary and is part of the
    subject's reviewed content:

    * ``draft``: proposed in the subject's working revision; invisible to readers.
    * ``published``: visible to readers. ``pending_retirement`` marks a removal
      proposed in the working revision; it takes effect on publication.
    * ``retired``: removed by publication; kept as history.

    ``introduced_revision_id`` / ``retired_revision_id`` name the exact subject
    revisions whose publication changed the assertion set.
    """

    __tablename__ = "business_term_relationship"
    __table_args__ = (
        CheckConstraint(
            "(created_by_id IS NOT NULL) <> (creator_application_id IS NOT NULL)",
            name="ck_relationship_creator_actor",
        ),
        CheckConstraint(
            "(updated_by_id IS NOT NULL) <> (updater_application_id IS NOT NULL)",
            name="ck_relationship_updater_actor",
        ),
        ForeignKeyConstraint(
            ["subject_term_id", "owning_glossary_id"],
            ["business_term.id", "business_term.glossary_id"],
            name="fk_relationship_subject_glossary",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["owning_glossary_id", "relationship_type_id"],
            ["relationship_type.glossary_id", "relationship_type.id"],
            name="fk_relationship_type_scope",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["subject_term_id", "introduced_revision_id"],
            ["business_term_revision.business_term_id", "business_term_revision.id"],
            name="fk_relationship_introduced_revision",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["subject_term_id", "retired_revision_id"],
            ["business_term_revision.business_term_id", "business_term_revision.id"],
            name="fk_relationship_retired_revision",
            ondelete="RESTRICT",
        ),
        # A reviewed replacement reserves the triple while the original awaits retirement.
        UniqueConstraint(
            "subject_term_id",
            "relationship_type_id",
            "object_term_id",
            "active_marker",
            name="uq_relationship_active_triple",
        ),
        UniqueConstraint(
            "replaces_relationship_id", name="uq_relationship_replacement"
        ),
        Index(
            "ix_relationship_outgoing",
            "subject_term_id",
            "relationship_type_id",
            "state",
            "object_term_id",
        ),
        Index(
            "ix_relationship_incoming",
            "object_term_id",
            "relationship_type_id",
            "state",
            "subject_term_id",
        ),
        Index("ix_relationship_glossary_state", "owning_glossary_id", "state"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    subject_term_id: Mapped[int] = mapped_column(
        ForeignKey(
            "business_term.id", name="fk_relationship_subject", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    relationship_type_id: Mapped[int] = mapped_column(nullable=False)
    object_term_id: Mapped[int] = mapped_column(
        ForeignKey(
            "business_term.id", name="fk_relationship_object", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    owning_glossary_id: Mapped[int] = mapped_column(
        ForeignKey(
            "glossary.id", name="fk_relationship_owning_glossary", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    # Criticality belongs to this source-to-target context, independently of CDE designations.
    is_critical: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    replaces_relationship_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "business_term_relationship.id",
            name="fk_relationship_replaces",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    state: Mapped[Literal["draft", "published", "retired"]] = mapped_column(
        Enum(*RELATIONSHIP_STATES, name="relationship_state", validate_strings=True),
        nullable=False,
        default="draft",
        server_default="draft",
    )
    pending_retirement: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # A pending retirement releases the triple for its reviewed replacement draft.
    active_marker: Mapped[int | None] = mapped_column(
        SmallInteger,
        Computed(
            "CASE WHEN state = 'retired' OR pending_retirement THEN NULL ELSE 1 END",
            persisted=True,
        ),
        nullable=True,
    )
    introduced_revision_id: Mapped[int | None] = mapped_column(nullable=True)
    retired_revision_id: Mapped[int | None] = mapped_column(nullable=True)
    creator_application_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "external_agent.id",
            name="fk_relationship_creator_application",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    updater_application_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "external_agent.id",
            name="fk_relationship_updater_application",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_relationship_created_by", ondelete="RESTRICT"),
        nullable=True,
    )
    updated_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_relationship_updated_by", ondelete="RESTRICT"),
        nullable=True,
    )
    row_version: Mapped[int] = mapped_column(
        nullable=False, default=1, server_default=text("1")
    )
