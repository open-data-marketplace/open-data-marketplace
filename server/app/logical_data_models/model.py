"""Persist published logical structures and their explicit catalogue mappings."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base
from app.core.database.types import JSON, String, Text

if TYPE_CHECKING:
    from app.assets.model import Asset
    from app.business_rules.model import (
        BusinessRuleLogicalAttribute,
        BusinessRuleLogicalEntity,
    )
    from app.business_terms.models.term import BusinessTerm

LogicalObjectStatus = Literal["draft", "published", "retired"]
LogicalAssociationStatus = Literal["active", "retired"]
LogicalRelationshipCardinality = Literal[
    "ZERO_OR_ONE",
    "EXACTLY_ONE",
    "ZERO_OR_MANY",
    "ONE_OR_MANY",
    "MANY",
    "UNSPECIFIED",
]
LogicalModelRelationshipType = Literal[
    "RELATED_TO", "EXTENDS", "SPECIALIZES", "DEPENDS_ON", "SUPERSEDES"
]
LogicalMappingType = Literal[
    "EXACT", "PARTIAL", "SPECIALIZATION", "GENERALIZATION", "DERIVED", "UNSPECIFIED"
]

_LOGICAL_OBJECT_STATUS = Enum(
    "draft",
    "published",
    "retired",
    name="logical_object_status",
    validate_strings=True,
)
_LOGICAL_ASSOCIATION_STATUS = Enum(
    "active", "retired", name="logical_association_status", validate_strings=True
)
_LOGICAL_MAPPING_TYPE = Enum(
    "EXACT",
    "PARTIAL",
    "SPECIALIZATION",
    "GENERALIZATION",
    "DERIVED",
    "UNSPECIFIED",
    name="logical_mapping_type",
    validate_strings=True,
)


class LogicalDataModel(Base):
    """A published model container with source version separate from row_version."""

    __tablename__ = "logical_data_model"
    __table_args__ = (
        UniqueConstraint("code", name="uq_logical_data_model_code"),
        UniqueConstraint(
            "external_source",
            "external_key",
            name="uq_logical_data_model_external_identity",
        ),
        CheckConstraint("row_version > 0", name="ck_logical_data_model_row_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # A Logical Data Model belongs to a governance Data Domain, independently of its data types.
    data_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "domain.id", name="fk_logical_data_model_domain", ondelete="RESTRICT"
        ),
        index=True,
    )
    # Application context is optional independently; imports require at least one domain link.
    application_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "application_domain.id",
            name="fk_logical_data_model_application_domain",
            ondelete="RESTRICT",
        ),
        index=True,
    )
    version: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[LogicalObjectStatus] = mapped_column(
        _LOGICAL_OBJECT_STATUS,
        nullable=False,
        default="draft",
        server_default="draft",
    )
    external_source: Mapped[str | None] = mapped_column(String(100))
    external_key: Mapped[str | None] = mapped_column(String(255))
    row_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    __mapper_args__ = {"version_id_col": row_version}

    entities: Mapped[list[LogicalEntity]] = relationship(
        back_populates="logical_data_model",
        passive_deletes="all",
        lazy="raise",
    )
    logical_data_types: Mapped[list[LogicalDataType]] = relationship(
        back_populates="logical_data_model",
        passive_deletes="all",
        lazy="raise",
    )
    owned_relationships: Mapped[list[LogicalRelationship]] = relationship(
        back_populates="logical_data_model",
        passive_deletes="all",
        foreign_keys="LogicalRelationship.logical_data_model_id",
        lazy="raise",
    )
    outgoing_model_relationships: Mapped[list[LogicalDataModelRelationship]] = (
        relationship(
            back_populates="source_model",
            passive_deletes="all",
            foreign_keys="LogicalDataModelRelationship.source_model_id",
            lazy="raise",
        )
    )
    incoming_model_relationships: Mapped[list[LogicalDataModelRelationship]] = (
        relationship(
            back_populates="target_model",
            passive_deletes="all",
            foreign_keys="LogicalDataModelRelationship.target_model_id",
            lazy="raise",
        )
    )


class LogicalEntity(Base):
    """A model-owned concept; its physical implementation remains a separate Asset."""

    __tablename__ = "logical_entity"
    __table_args__ = (
        UniqueConstraint(
            "logical_data_model_id", "code", name="uq_logical_entity_model_code"
        ),
        UniqueConstraint(
            "logical_data_model_id",
            "external_key",
            name="uq_logical_entity_model_external_key",
        ),
        CheckConstraint(
            "ordinal IS NULL OR ordinal >= 0", name="ck_logical_entity_ordinal"
        ),
        CheckConstraint("row_version > 0", name="ck_logical_entity_row_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    logical_data_model_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_data_model.id",
            name="fk_logical_entity_model",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    definition: Mapped[str | None] = mapped_column(Text)
    status: Mapped[LogicalObjectStatus] = mapped_column(
        _LOGICAL_OBJECT_STATUS,
        nullable=False,
        default="draft",
        server_default="draft",
    )
    external_key: Mapped[str | None] = mapped_column(String(255))
    ordinal: Mapped[int | None] = mapped_column(Integer)
    row_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    __mapper_args__ = {"version_id_col": row_version}

    logical_data_model: Mapped[LogicalDataModel] = relationship(
        back_populates="entities", lazy="raise"
    )
    attributes: Mapped[list[LogicalAttribute]] = relationship(
        back_populates="logical_entity",
        passive_deletes="all",
        lazy="raise",
    )
    outgoing_relationships: Mapped[list[LogicalRelationship]] = relationship(
        back_populates="source_entity",
        passive_deletes="all",
        foreign_keys="LogicalRelationship.source_entity_id",
        lazy="raise",
    )
    incoming_relationships: Mapped[list[LogicalRelationship]] = relationship(
        back_populates="target_entity",
        passive_deletes="all",
        foreign_keys="LogicalRelationship.target_entity_id",
        lazy="raise",
    )
    business_object_mappings: Mapped[list[BusinessObjectLogicalEntityMapping]] = (
        relationship(
            back_populates="logical_entity",
            passive_deletes="all",
            lazy="raise",
        )
    )
    data_asset_mappings: Mapped[list[LogicalEntityAssetMapping]] = relationship(
        back_populates="logical_entity",
        passive_deletes="all",
        lazy="raise",
    )
    # Applicability belongs to specific governed Rule versions, independently of physical mappings.
    business_rule_links: Mapped[list[BusinessRuleLogicalEntity]] = relationship(
        back_populates="logical_entity",
        passive_deletes="all",
        lazy="raise",
    )


class LogicalAttribute(Base):
    """An entity-owned property with normalized type details and explicit mappings.

    The referenced data type must belong to the same model as its Entity; a future
    service must check this because the normalized schema does not duplicate model ids.
    """

    __tablename__ = "logical_attribute"
    __table_args__ = (
        UniqueConstraint(
            "logical_entity_id", "code", name="uq_logical_attribute_entity_code"
        ),
        UniqueConstraint(
            "logical_entity_id",
            "external_key",
            name="uq_logical_attribute_entity_external_key",
        ),
        UniqueConstraint(
            "id", "logical_entity_id", name="uq_logical_attribute_id_entity"
        ),
        Index("ix_logical_attribute_data_type", "logical_data_type_id"),
        CheckConstraint(
            "ordinal IS NULL OR ordinal >= 0", name="ck_logical_attribute_ordinal"
        ),
        CheckConstraint(
            "length IS NULL OR length >= 0", name="ck_logical_attribute_length"
        ),
        CheckConstraint(
            "precision IS NULL OR precision >= 0",
            name="ck_logical_attribute_precision",
        ),
        CheckConstraint(
            "scale IS NULL OR (precision IS NOT NULL AND scale >= 0 AND scale <= precision)",
            name="ck_logical_attribute_scale",
        ),
        CheckConstraint("row_version > 0", name="ck_logical_attribute_row_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    logical_entity_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_entity.id",
            name="fk_logical_attribute_entity",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    logical_data_type_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "logical_data_type.id",
            name="fk_logical_attribute_data_type",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    definition: Mapped[str | None] = mapped_column(Text)
    ordinal: Mapped[int | None] = mapped_column(Integer)
    data_type: Mapped[str | None] = mapped_column(String(255))
    length: Mapped[int | None] = mapped_column(Integer)
    precision: Mapped[int | None] = mapped_column(Integer)
    scale: Mapped[int | None] = mapped_column(Integer)
    is_primary_identifier: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    is_foreign_identifier: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    is_mandatory: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    is_functionally_mandatory: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    is_personal_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    gdpr_rating: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[LogicalObjectStatus] = mapped_column(
        _LOGICAL_OBJECT_STATUS,
        nullable=False,
        default="draft",
        server_default="draft",
    )
    external_key: Mapped[str | None] = mapped_column(String(255))
    row_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    __mapper_args__ = {"version_id_col": row_version}

    logical_entity: Mapped[LogicalEntity] = relationship(
        back_populates="attributes", lazy="raise"
    )
    logical_data_type: Mapped[LogicalDataType | None] = relationship(
        back_populates="attributes", lazy="raise"
    )
    business_attribute_mappings: Mapped[
        list[BusinessAttributeLogicalAttributeMapping]
    ] = relationship(
        back_populates="logical_attribute",
        passive_deletes="all",
        lazy="raise",
    )
    physical_asset_mappings: Mapped[list[LogicalAttributeAssetMapping]] = relationship(
        back_populates="logical_attribute",
        passive_deletes="all",
        lazy="raise",
    )
    business_rule_links: Mapped[list[BusinessRuleLogicalAttribute]] = relationship(
        back_populates="logical_attribute",
        passive_deletes="all",
        lazy="raise",
    )


class LogicalDataType(Base):
    """A model-scoped attribute datatype, distinct from a governance Data Domain."""

    __tablename__ = "logical_data_type"
    __table_args__ = (
        UniqueConstraint(
            "logical_data_model_id", "code", name="uq_logical_data_type_model_code"
        ),
        UniqueConstraint(
            "logical_data_model_id",
            "external_key",
            name="uq_logical_data_type_model_external_key",
        ),
        CheckConstraint(
            "default_length IS NULL OR default_length >= 0",
            name="ck_logical_data_type_default_length",
        ),
        CheckConstraint(
            "default_precision IS NULL OR default_precision >= 0",
            name="ck_logical_data_type_default_precision",
        ),
        CheckConstraint(
            "default_scale IS NULL OR (default_precision IS NOT NULL AND default_scale >= 0 AND default_scale <= default_precision)",
            name="ck_logical_data_type_default_scale",
        ),
        CheckConstraint("row_version > 0", name="ck_logical_data_type_row_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    logical_data_model_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_data_model.id",
            name="fk_logical_data_type_model",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    base_data_type: Mapped[str | None] = mapped_column(String(100))
    default_length: Mapped[int | None] = mapped_column(Integer)
    default_precision: Mapped[int | None] = mapped_column(Integer)
    default_scale: Mapped[int | None] = mapped_column(Integer)
    format_pattern: Mapped[str | None] = mapped_column(String(500))
    allowed_values: Mapped[list[str] | None] = mapped_column(JSON)
    status: Mapped[LogicalObjectStatus] = mapped_column(
        _LOGICAL_OBJECT_STATUS,
        nullable=False,
        default="draft",
        server_default="draft",
    )
    external_key: Mapped[str | None] = mapped_column(String(255))
    row_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    __mapper_args__ = {"version_id_col": row_version}

    logical_data_model: Mapped[LogicalDataModel] = relationship(
        back_populates="logical_data_types", lazy="raise"
    )
    attributes: Mapped[list[LogicalAttribute]] = relationship(
        back_populates="logical_data_type",
        passive_deletes="all",
        lazy="raise",
    )


class LogicalRelationship(Base):
    """A directed link across Entities; ownership normally follows its source Entity.

    A future service must verify the owner model matches the source Entity's model.
    """

    __tablename__ = "logical_relationship"
    __table_args__ = (
        UniqueConstraint(
            "logical_data_model_id",
            "source_entity_id",
            "target_entity_id",
            "name",
            name="uq_logical_relationship_identity",
        ),
        UniqueConstraint(
            "logical_data_model_id",
            "external_key",
            name="uq_logical_relationship_model_external_key",
        ),
        UniqueConstraint(
            "id",
            "source_entity_id",
            "target_entity_id",
            name="uq_logical_relationship_id_endpoints",
        ),
        Index("ix_logical_relationship_source", "source_entity_id"),
        Index("ix_logical_relationship_target", "target_entity_id"),
        CheckConstraint("row_version > 0", name="ck_logical_relationship_row_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    logical_data_model_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_data_model.id",
            name="fk_logical_relationship_model",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    source_entity_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_entity.id",
            name="fk_logical_relationship_source_entity",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    target_entity_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_entity.id",
            name="fk_logical_relationship_target_entity",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    inverse_name: Mapped[str | None] = mapped_column(String(255))
    definition: Mapped[str | None] = mapped_column(Text)
    source_cardinality: Mapped[LogicalRelationshipCardinality] = mapped_column(
        Enum(
            "ZERO_OR_ONE",
            "EXACTLY_ONE",
            "ZERO_OR_MANY",
            "ONE_OR_MANY",
            "MANY",
            "UNSPECIFIED",
            name="logical_relationship_cardinality",
            validate_strings=True,
        ),
        nullable=False,
        default="UNSPECIFIED",
        server_default="UNSPECIFIED",
    )
    target_cardinality: Mapped[LogicalRelationshipCardinality] = mapped_column(
        Enum(
            "ZERO_OR_ONE",
            "EXACTLY_ONE",
            "ZERO_OR_MANY",
            "ONE_OR_MANY",
            "MANY",
            "UNSPECIFIED",
            name="logical_relationship_cardinality",
            validate_strings=True,
        ),
        nullable=False,
        default="UNSPECIFIED",
        server_default="UNSPECIFIED",
    )
    is_identifying: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    status: Mapped[LogicalObjectStatus] = mapped_column(
        _LOGICAL_OBJECT_STATUS,
        nullable=False,
        default="draft",
        server_default="draft",
    )
    external_key: Mapped[str | None] = mapped_column(String(255))
    row_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    __mapper_args__ = {"version_id_col": row_version}

    logical_data_model: Mapped[LogicalDataModel] = relationship(
        back_populates="owned_relationships",
        foreign_keys=[logical_data_model_id],
        lazy="raise",
    )
    source_entity: Mapped[LogicalEntity] = relationship(
        back_populates="outgoing_relationships",
        foreign_keys=[source_entity_id],
        lazy="raise",
    )
    target_entity: Mapped[LogicalEntity] = relationship(
        back_populates="incoming_relationships",
        foreign_keys=[target_entity_id],
        lazy="raise",
    )


class LogicalRelationshipAttributePair(Base):
    """Map one relationship across an ordered pair of endpoint attributes."""

    __tablename__ = "logical_relationship_attribute_pair"
    __table_args__ = (
        UniqueConstraint(
            "relationship_id",
            "ordinal",
            name="uq_logical_relationship_attribute_pair_ordinal",
        ),
        UniqueConstraint(
            "relationship_id",
            "source_attribute_id",
            "target_attribute_id",
            name="uq_logical_relationship_attribute_pair_identity",
        ),
        Index(
            "ix_logical_relationship_attribute_pair_relationship",
            "relationship_id",
            "source_entity_id",
            "target_entity_id",
        ),
        Index(
            "ix_logical_relationship_attribute_pair_source",
            "source_attribute_id",
            "source_entity_id",
        ),
        Index(
            "ix_logical_relationship_attribute_pair_target",
            "target_attribute_id",
            "target_entity_id",
        ),
        CheckConstraint(
            "ordinal IS NULL OR ordinal >= 0",
            name="ck_logical_relationship_attribute_pair_ordinal",
        ),
        ForeignKeyConstraint(
            ["relationship_id", "source_entity_id", "target_entity_id"],
            [
                "logical_relationship.id",
                "logical_relationship.source_entity_id",
                "logical_relationship.target_entity_id",
            ],
            name="fk_logical_relationship_attribute_pair_relationship",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["source_attribute_id", "source_entity_id"],
            ["logical_attribute.id", "logical_attribute.logical_entity_id"],
            name="fk_logical_relationship_attribute_pair_source",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["target_attribute_id", "target_entity_id"],
            ["logical_attribute.id", "logical_attribute.logical_entity_id"],
            name="fk_logical_relationship_attribute_pair_target",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    relationship_id: Mapped[int] = mapped_column(nullable=False)
    source_entity_id: Mapped[int] = mapped_column(nullable=False)
    target_entity_id: Mapped[int] = mapped_column(nullable=False)
    source_attribute_id: Mapped[int] = mapped_column(nullable=False)
    target_attribute_id: Mapped[int] = mapped_column(nullable=False)
    ordinal: Mapped[int | None] = mapped_column(Integer)


class LogicalDataModelRelationship(Base):
    """A directed organizational link between model containers, not entities."""

    __tablename__ = "logical_data_model_relationship"
    __table_args__ = (
        UniqueConstraint(
            "source_model_id",
            "target_model_id",
            "relationship_type",
            name="uq_logical_data_model_relationship_identity",
        ),
        Index("ix_logical_data_model_relationship_target", "target_model_id"),
        CheckConstraint(
            "source_model_id <> target_model_id",
            name="ck_logical_data_model_relationship_not_self",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_model_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_data_model.id",
            name="fk_logical_data_model_relationship_source",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    target_model_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_data_model.id",
            name="fk_logical_data_model_relationship_target",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    relationship_type: Mapped[LogicalModelRelationshipType] = mapped_column(
        Enum(
            "RELATED_TO",
            "EXTENDS",
            "SPECIALIZES",
            "DEPENDS_ON",
            "SUPERSEDES",
            name="logical_data_model_relationship_type",
            validate_strings=True,
        ),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[LogicalAssociationStatus] = mapped_column(
        _LOGICAL_ASSOCIATION_STATUS,
        nullable=False,
        default="active",
        server_default="active",
    )

    source_model: Mapped[LogicalDataModel] = relationship(
        back_populates="outgoing_model_relationships",
        foreign_keys=[source_model_id],
        lazy="raise",
    )
    target_model: Mapped[LogicalDataModel] = relationship(
        back_populates="incoming_model_relationships",
        foreign_keys=[target_model_id],
        lazy="raise",
    )


class BusinessObjectLogicalEntityMapping(Base):
    """Map a Business Object to an Entity; services must enforce the term kind."""

    __tablename__ = "business_object_logical_entity_mapping"
    __table_args__ = (
        UniqueConstraint(
            "business_term_id",
            "logical_entity_id",
            name="uq_business_object_logical_entity_mapping_pair",
        ),
        Index("ix_business_object_logical_entity_mapping_entity", "logical_entity_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    business_term_id: Mapped[int] = mapped_column(
        ForeignKey(
            "business_term.id",
            name="fk_business_object_logical_entity_term",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    logical_entity_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_entity.id",
            name="fk_business_object_logical_entity_entity",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    mapping_type: Mapped[LogicalMappingType] = mapped_column(
        _LOGICAL_MAPPING_TYPE,
        nullable=False,
        default="UNSPECIFIED",
        server_default="UNSPECIFIED",
    )
    status: Mapped[LogicalAssociationStatus] = mapped_column(
        _LOGICAL_ASSOCIATION_STATUS,
        nullable=False,
        default="active",
        server_default="active",
    )

    business_term: Mapped[BusinessTerm] = relationship(
        back_populates="business_object_mappings", lazy="raise"
    )
    logical_entity: Mapped[LogicalEntity] = relationship(
        back_populates="business_object_mappings", lazy="raise"
    )


class BusinessAttributeLogicalAttributeMapping(Base):
    """Map a Business Attribute to an Attribute; services must enforce the term kind."""

    __tablename__ = "business_attribute_logical_attribute_mapping"
    __table_args__ = (
        UniqueConstraint(
            "business_term_id",
            "logical_attribute_id",
            name="uq_business_attribute_logical_attribute_mapping_pair",
        ),
        Index(
            "ix_business_attribute_logical_attribute_mapping_attribute",
            "logical_attribute_id",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    business_term_id: Mapped[int] = mapped_column(
        ForeignKey(
            "business_term.id",
            name="fk_business_attribute_logical_attribute_term",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    logical_attribute_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_attribute.id",
            name="fk_business_attribute_logical_attribute_attribute",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    mapping_type: Mapped[LogicalMappingType] = mapped_column(
        _LOGICAL_MAPPING_TYPE,
        nullable=False,
        default="UNSPECIFIED",
        server_default="UNSPECIFIED",
    )
    status: Mapped[LogicalAssociationStatus] = mapped_column(
        _LOGICAL_ASSOCIATION_STATUS,
        nullable=False,
        default="active",
        server_default="active",
    )

    business_term: Mapped[BusinessTerm] = relationship(
        back_populates="business_attribute_mappings", lazy="raise"
    )
    logical_attribute: Mapped[LogicalAttribute] = relationship(
        back_populates="business_attribute_mappings", lazy="raise"
    )


class LogicalEntityAssetMapping(Base):
    """Map a Logical Entity to an entity-level Asset; services must validate subtype."""

    __tablename__ = "logical_entity_asset_mapping"
    __table_args__ = (
        UniqueConstraint(
            "logical_entity_id", "asset_id", name="uq_logical_entity_asset_mapping_pair"
        ),
        Index("ix_logical_entity_asset_mapping_asset", "asset_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    logical_entity_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_entity.id",
            name="fk_logical_entity_asset_mapping_entity",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    asset_id: Mapped[int] = mapped_column(
        ForeignKey(
            "asset.id",
            name="fk_logical_entity_asset_mapping_asset",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    mapping_type: Mapped[LogicalMappingType] = mapped_column(
        _LOGICAL_MAPPING_TYPE,
        nullable=False,
        default="UNSPECIFIED",
        server_default="UNSPECIFIED",
    )
    status: Mapped[LogicalAssociationStatus] = mapped_column(
        _LOGICAL_ASSOCIATION_STATUS,
        nullable=False,
        default="active",
        server_default="active",
    )

    logical_entity: Mapped[LogicalEntity] = relationship(
        back_populates="data_asset_mappings", lazy="raise"
    )
    asset: Mapped[Asset] = relationship(
        back_populates="logical_entity_mappings", lazy="raise"
    )


class LogicalAttributeAssetMapping(Base):
    """Map a Logical Attribute to a column Asset; services must validate subtype."""

    __tablename__ = "logical_attribute_asset_mapping"
    __table_args__ = (
        UniqueConstraint(
            "logical_attribute_id",
            "asset_id",
            name="uq_logical_attribute_asset_mapping_pair",
        ),
        Index("ix_logical_attribute_asset_mapping_asset", "asset_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    logical_attribute_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_attribute.id",
            name="fk_logical_attribute_asset_mapping_attribute",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    asset_id: Mapped[int] = mapped_column(
        ForeignKey(
            "asset.id",
            name="fk_logical_attribute_asset_mapping_asset",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    mapping_type: Mapped[LogicalMappingType] = mapped_column(
        _LOGICAL_MAPPING_TYPE,
        nullable=False,
        default="UNSPECIFIED",
        server_default="UNSPECIFIED",
    )
    status: Mapped[LogicalAssociationStatus] = mapped_column(
        _LOGICAL_ASSOCIATION_STATUS,
        nullable=False,
        default="active",
        server_default="active",
    )

    logical_attribute: Mapped[LogicalAttribute] = relationship(
        back_populates="physical_asset_mappings", lazy="raise"
    )
    asset: Mapped[Asset] = relationship(
        back_populates="logical_attribute_mappings", lazy="raise"
    )
