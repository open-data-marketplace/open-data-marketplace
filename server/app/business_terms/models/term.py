from typing import TYPE_CHECKING, Literal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ColumnElement,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    case,
    func,
    select,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base
from app.core.database.types import String, Text

if TYPE_CHECKING:
    from sqlalchemy.sql._typing import _DMLColumnArgument

    from app.critical_data_elements.model import CriticalDataElement
    from app.data_products.model import DataProductBusinessTerm
    from app.glossaries.model import Glossary
    from app.logical_data_models.model import (
        BusinessAttributeLogicalAttributeMapping,
        BusinessObjectLogicalEntityMapping,
    )


def _required[T](value: T | None) -> T:
    # Missing authoritative content is a broken catalogue invariant, not an empty definition.
    if value is None:
        raise ValueError("Business concept has no authoritative content")
    return value


class BusinessTerm(Base):
    """A glossary-owned concept with a stable id.

    Content lives in immutable ``business_term_revision`` rows. The two pointers
    select the published revision and the separate working draft. ``name``,
    ``definition``, ``status``, ``current`` and ``version`` are read-model
    projections of the revision the pointers serve (published when present,
    otherwise the working draft); they are maintained by the term service only.
    ``archived`` is the authoritative archive flag.
    """

    __tablename__ = "business_term"
    __table_args__ = (
        # Composite keys make a pointer unable to reference another term's revision.
        ForeignKeyConstraint(
            ["id", "published_revision_id"],
            ["business_term_revision.business_term_id", "business_term_revision.id"],
            name="fk_business_term_published_revision",
            ondelete="RESTRICT",
            use_alter=True,
        ),
        ForeignKeyConstraint(
            ["id", "working_revision_id"],
            ["business_term_revision.business_term_id", "business_term_revision.id"],
            name="fk_business_term_working_revision",
            ondelete="RESTRICT",
            use_alter=True,
        ),
        # Target of the composite FK that pins a relationship to its subject's glossary.
        UniqueConstraint("id", "glossary_id", name="uq_business_term_id_glossary"),
        Index("ix_business_term_published_revision_id", "published_revision_id"),
        Index("ix_business_term_working_revision_id", "working_revision_id"),
        Index("ix_business_term_parent_id", "parent_id"),
        Index("ix_business_term_referenced_concept", "referenced_business_concept_id"),
        UniqueConstraint(
            "glossary_id",
            "referenced_business_concept_id",
            name="uq_business_term_collection_reference",
        ),
        CheckConstraint(
            "(referenced_business_concept_id IS NULL AND name IS NOT NULL "
            "AND definition IS NOT NULL AND status IS NOT NULL "
            "AND business_term_owner_id IS NOT NULL AND archived IS NOT NULL "
            "AND current IS NOT NULL AND version IS NOT NULL) OR "
            "(referenced_business_concept_id IS NOT NULL AND name IS NULL "
            "AND definition IS NULL AND status IS NULL "
            "AND business_term_owner_id IS NULL AND archived IS NULL "
            "AND current IS NULL AND version IS NULL AND parent_id IS NULL "
            "AND kind IN ('business_object', 'business_attribute') "
            "AND referenced_business_concept_id <> id)",
            name="ck_business_term_thin_reference",
        ),
        CheckConstraint(
            "reference_definition IS NULL OR referenced_business_concept_id IS NOT NULL",
            name="ck_business_term_reference_definition",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    referenced_business_concept_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "business_term.id",
            name="fk_business_term_referenced_concept",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    glossary_id: Mapped[int] = mapped_column(
        ForeignKey(
            "glossary.id", name="fk_business_term_glossary", ondelete="RESTRICT"
        ),
        nullable=False,
        index=True,
    )
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "business_term.id", name="fk_business_term_parent", ondelete="SET NULL"
        ),
        nullable=True,
    )
    _current: Mapped[bool | None] = mapped_column(
        "current", Boolean, nullable=True, default=True, server_default="1"
    )
    _version: Mapped[int | None] = mapped_column(
        "version", nullable=True, default=1, server_default="1"
    )
    _archived: Mapped[bool | None] = mapped_column(
        "archived", Boolean, nullable=True, default=False, server_default="0"
    )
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
    _name: Mapped[str | None] = mapped_column("name", String(255), nullable=True)
    _definition: Mapped[str | None] = mapped_column("definition", Text, nullable=True)
    reference_definition: Mapped[str | None] = mapped_column(Text, nullable=True)
    _status: Mapped[Literal["draft", "published"] | None] = mapped_column(
        "status",
        Enum("draft", "published", name="business_term_status", validate_strings=True),
        nullable=True,
        default="draft",
        server_default="draft",
    )
    _business_term_owner_id: Mapped[int | None] = mapped_column(
        "business_term_owner_id",
        ForeignKey("users.id", name="fk_business_term_owner", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    published_revision_id: Mapped[int | None] = mapped_column(nullable=True)
    working_revision_id: Mapped[int | None] = mapped_column(nullable=True)
    row_version: Mapped[int] = mapped_column(
        nullable=False, default=1, server_default="1"
    )
    parent: Mapped["BusinessTerm | None"] = relationship(
        "BusinessTerm",
        remote_side="BusinessTerm.id",
        foreign_keys=[parent_id],
        back_populates="children",
        lazy="joined",
    )
    children: Mapped[list["BusinessTerm"]] = relationship(
        "BusinessTerm",
        back_populates="parent",
        foreign_keys=[parent_id],
        passive_deletes=True,
        lazy="raise",
    )
    referenced_concept: Mapped["BusinessTerm | None"] = relationship(
        "BusinessTerm",
        remote_side="BusinessTerm.id",
        foreign_keys=[referenced_business_concept_id],
        lazy="selectin",
        join_depth=1,
    )
    glossary: Mapped["Glossary"] = relationship("Glossary", lazy="selectin")

    @property
    def effective_concept(self) -> "BusinessTerm":
        # A reference owns its local links; only the authoritative record supplies business meaning.
        return (
            _required(self.referenced_concept)
            if self.referenced_business_concept_id is not None
            else self
        )

    @property
    def is_imported(self) -> bool:
        return self.referenced_business_concept_id is not None

    @property
    def source_collection(self) -> "Glossary | None":
        return self.effective_concept.glossary if self.is_imported else None

    @hybrid_property
    def effective_published_revision_id(self) -> int | None:
        return self.effective_concept.published_revision_id

    @effective_published_revision_id.inplace.expression
    @classmethod
    def _effective_published_expression(cls) -> ColumnElement[int]:
        return cls._effective_column(cls, "published_revision_id")

    @staticmethod
    def _effective_column(term: type["BusinessTerm"], name: str):
        # Correlated primary-key lookups preserve filtering, sorting and pagination in every SQL reader.
        authoritative = BusinessTerm.__table__.alias("authoritative_business_concept")
        return case(
            (
                term.referenced_business_concept_id.is_not(None),
                select(authoritative.c[name])
                .where(authoritative.c.id == term.referenced_business_concept_id)
                .correlate_except(authoritative)
                .scalar_subquery(),
            ),
            else_=getattr(
                term, name if name == "published_revision_id" else f"_{name}"
            ),
        )

    @hybrid_property
    def name(self) -> str:
        return _required(self.effective_concept._name)

    @name.inplace.setter
    def _set_name(self, value: str) -> None:
        self._name = value

    @name.inplace.expression
    @classmethod
    def _name_expression(cls) -> ColumnElement[str]:
        return cls._effective_column(cls, "name")

    @name.inplace.update_expression
    @classmethod
    def _name_update(cls, value: object) -> "list[tuple[_DMLColumnArgument, object]]":
        return [(cls._name, value)]

    @hybrid_property
    def definition(self) -> str:
        # A Collection may explain its local use without changing the shared original.
        if self.is_imported and self.reference_definition is not None:
            return self.reference_definition
        return _required(self.effective_concept._definition)

    @definition.inplace.setter
    def _set_definition(self, value: str) -> None:
        self._definition = value

    @definition.inplace.expression
    @classmethod
    def _definition_expression(cls) -> ColumnElement[str]:
        return func.coalesce(
            cls.reference_definition, cls._effective_column(cls, "definition")
        )

    @definition.inplace.update_expression
    @classmethod
    def _definition_update(
        cls, value: object
    ) -> "list[tuple[_DMLColumnArgument, object]]":
        return [(cls._definition, value)]

    @hybrid_property
    def status(self) -> Literal["draft", "published"]:
        return _required(self.effective_concept._status)

    @status.inplace.setter
    def _set_status(self, value: Literal["draft", "published"]) -> None:
        self._status = value

    @status.inplace.expression
    @classmethod
    def _status_expression(cls) -> ColumnElement[Literal["draft", "published"]]:
        return cls._effective_column(cls, "status")

    @status.inplace.update_expression
    @classmethod
    def _status_update(cls, value: object) -> "list[tuple[_DMLColumnArgument, object]]":
        return [(cls._status, value)]

    @hybrid_property
    def business_term_owner_id(self) -> int:
        return _required(self.effective_concept._business_term_owner_id)

    @business_term_owner_id.inplace.setter
    def _set_owner(self, value: int) -> None:
        self._business_term_owner_id = value

    @business_term_owner_id.inplace.expression
    @classmethod
    def _owner_expression(cls) -> ColumnElement[int]:
        return cls._effective_column(cls, "business_term_owner_id")

    @business_term_owner_id.inplace.update_expression
    @classmethod
    def _owner_update(cls, value: object) -> "list[tuple[_DMLColumnArgument, object]]":
        return [(cls._business_term_owner_id, value)]

    @hybrid_property
    def archived(self) -> bool:
        return _required(self.effective_concept._archived)

    @archived.inplace.setter
    def _set_archived(self, value: bool) -> None:
        self._archived = value

    @archived.inplace.expression
    @classmethod
    def _archived_expression(cls) -> ColumnElement[bool]:
        return cls._effective_column(cls, "archived")

    @archived.inplace.update_expression
    @classmethod
    def _archived_update(
        cls, value: object
    ) -> "list[tuple[_DMLColumnArgument, object]]":
        return [(cls._archived, value)]

    @hybrid_property
    def current(self) -> bool:
        return _required(self.effective_concept._current)

    @current.inplace.setter
    def _set_current(self, value: bool) -> None:
        self._current = value

    @current.inplace.expression
    @classmethod
    def _current_expression(cls) -> ColumnElement[bool]:
        return cls._effective_column(cls, "current")

    @current.inplace.update_expression
    @classmethod
    def _current_update(
        cls, value: object
    ) -> "list[tuple[_DMLColumnArgument, object]]":
        return [(cls._current, value)]

    @hybrid_property
    def version(self) -> int:
        return _required(self.effective_concept._version)

    @version.inplace.setter
    def _set_version(self, value: int) -> None:
        self._version = value

    @version.inplace.expression
    @classmethod
    def _version_expression(cls) -> ColumnElement[int]:
        return cls._effective_column(cls, "version")

    @version.inplace.update_expression
    @classmethod
    def _version_update(
        cls, value: object
    ) -> "list[tuple[_DMLColumnArgument, object]]":
        return [(cls._version, value)]

    data_product_links: Mapped[list["DataProductBusinessTerm"]] = relationship(
        "DataProductBusinessTerm",
        back_populates="business_term",
        passive_deletes=True,
    )

    # Designations reference this stable term identity across all content revisions.
    cde_designations: Mapped[list["CriticalDataElement"]] = relationship(
        back_populates="business_term", passive_deletes="all", lazy="raise"
    )
    business_object_mappings: Mapped[list["BusinessObjectLogicalEntityMapping"]] = (
        relationship(
            back_populates="business_term",
            passive_deletes="all",
            lazy="raise",
        )
    )
    business_attribute_mappings: Mapped[
        list["BusinessAttributeLogicalAttributeMapping"]
    ] = relationship(
        back_populates="business_term",
        passive_deletes="all",
        lazy="raise",
    )
