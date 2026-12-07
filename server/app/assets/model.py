from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    UniqueConstraint,
    false,
    func,
    literal_column,
    text,
    true,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import PRECISE_DATETIME, Base
from app.core.database.types import JSON, String, Text
from app.domains.model import Domain
from app.source_systems.model import SourceSystem

if TYPE_CHECKING:
    from app.data_products.model import DataProductAsset
    from app.data_quality.model import DataQualityAssessment, DataQualityCheck
    from app.logical_data_models.model import (
        LogicalAttributeAssetMapping,
        LogicalEntityAssetMapping,
    )

# `missing` means a discovered Asset was no longer reported by its source; it is
# set by synchronization (never deletes) and cleared when the source reports it.
AssetStatus = Literal["active", "deprecated", "archived", "missing"]
# Statuses a person may set; `missing` is reserved for synchronization.
ManualAssetStatus = Literal["active", "deprecated", "archived"]
AssetOrigin = Literal["manual", "discovered"]
AttributeDataType = Literal[
    "string", "text", "integer", "decimal", "boolean", "date", "datetime", "json"
]
ATTRIBUTE_DATA_TYPES: tuple[AttributeDataType, ...] = (
    "string",
    "text",
    "integer",
    "decimal",
    "boolean",
    "date",
    "datetime",
    "json",
)


class AssetType(Base):
    __tablename__ = "asset_type"
    __table_args__ = (
        UniqueConstraint("code", name="uq_asset_type_code"),
        Index("ix_asset_type_is_active_sort_order", "is_active", "sort_order"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    icon: Mapped[str | None] = mapped_column(String(100), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    is_system_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    assets: Mapped[list["Asset"]] = relationship(back_populates="asset_type")


class Asset(Base):
    def __init__(self, **kwargs: object) -> None:
        # Unsaved metadata has explicit, readable resolution defaults before its first managed flush.
        for key, value in {
            "assignment_mode": "inherited",
            "resolved_domain_kind": "unassigned",
            "assignment_origin": "source_default",
            "scan_eligible": True,
        }.items():
            kwargs.setdefault(key, value)
        super().__init__(**kwargs)

    __tablename__ = "asset"
    __table_args__ = (
        ForeignKeyConstraint(
            ["filter_group_id", "source_system_id"],
            ["source_filter_group.id", "source_filter_group.source_system_id"],
            name="fk_asset_filter_group",
        ),
        ForeignKeyConstraint(
            ["filter_group_policy_id", "filter_group_id", "source_system_id"],
            [
                "source_filter_group_policy.id",
                "source_filter_group_policy.group_id",
                "source_filter_group_policy.source_system_id",
            ],
            name="fk_asset_filter_group_policy",
        ),
        UniqueConstraint("id", "source_system_id", name="uq_asset_id_source"),
        ForeignKeyConstraint(
            ["assignment_policy_id", "source_system_id"],
            ["source_scan_policy.id", "source_scan_policy.source_system_id"],
            name="fk_asset_assignment_policy",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["assignment_rule_id", "assignment_policy_id", "source_system_id"],
            [
                "source_scan_domain_rule.id",
                "source_scan_domain_rule.policy_id",
                "source_scan_domain_rule.source_system_id",
            ],
            name="fk_asset_assignment_rule",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["discovery_container_id", "source_system_id"],
            [
                "source_discovered_container.id",
                "source_discovered_container.source_system_id",
            ],
            name="fk_asset_discovery_container",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "source_system_id", "external_id", name="uq_asset_source_external_id"
        ),
        Index("ix_asset_type_status_name", "asset_type_id", "status", "name"),
        Index("ix_asset_source_system_status", "source_system_id", "status"),
        # Discovery removal checks for Assets that still reference each container.
        Index(
            "ix_asset_discovery_container_source",
            "discovery_container_id",
            "source_system_id",
            postgresql_where=text("discovery_container_id IS NOT NULL"),
        ),
        # Source-family inventory counts can stay index-only instead of scanning wide metadata rows.
        Index("ix_asset_eligible_source", "scan_eligible", "source_system_id"),
        Index("ix_asset_name", "name"),
        # Eligible inventory pages need both name and ID order before loading wide metadata.
        # A name-only index still visits every equal-name Column before it can return ten rows.
        Index(
            "ix_asset_eligible_name_id",
            "name",
            "id",
            postgresql_where=text("scan_eligible IS TRUE"),
        ),
        # Inventory substring filters fold the same four fields before literal matching.
        Index(
            "ix_asset_inventory_search",
            *(
                func.marketplace_search_key(
                    literal_column(
                        column if column == "description" else column + "::text"
                    ).collate("C")
                ).label(column)
                for column in (
                    "name",
                    "display_name",
                    "description",
                    "external_qualified_name",
                )
            ),
            postgresql_using="gin",
            postgresql_ops={
                column: "public.gin_trgm_ops"
                for column in (
                    "name",
                    "display_name",
                    "description",
                    "external_qualified_name",
                )
            },
        ),
        Index(
            "ix_asset_source_qualified_name",
            "source_system_id",
            "external_qualified_name",
        ),
        UniqueConstraint(
            "source_system_id",
            "identity_qualified_name",
            name="uq_asset_source_identity_qualified_name",
        ),
        UniqueConstraint("id", "asset_type_id", name="uq_asset_id_asset_type"),
        UniqueConstraint("id", "product_family_id", name="uq_asset_product_family"),
        Index(
            "ix_asset_origin_source_last_seen",
            "origin",
            "source_system_id",
            "last_seen_at",
        ),
        # Exact source locators use C collation independently of the database installation locale.
        Index(
            "ix_asset_source_locator_c",
            "source_system_id",
            text('external_qualified_name COLLATE "C"'),
        ),
        # Legacy provider aliases require exact-case identity matching after a canonical-token miss.
        Index(
            "ix_asset_source_external_id_c",
            "source_system_id",
            text('external_id COLLATE "C"'),
        ),
        # Missing comparison traverses only eligible discovered source IDs, even when most retained rows are manual/missing.
        Index(
            "ix_asset_absence_window",
            "source_system_id",
            "id",
            postgresql_where=text(
                "origin='discovered' AND status IN ('active','deprecated') AND scan_eligible"
            ),
        ),
        # Scope discovery proves uniform authority from explicit overrides, not every inherited descendant.
        Index(
            "ix_asset_scope_override_root",
            "external_qualified_name",
            text("source_system_id + 0"),
            "id",
            postgresql_where=text(
                "data_domain_id IS NOT NULL OR assignment_mode COLLATE \"C\" <> 'inherited'"
            ),
        ),
        Index(
            "ix_asset_scope_override_desc",
            text('external_qualified_name COLLATE "C"'),
            text("source_system_id - 0"),
            "id",
            postgresql_where=text(
                "data_domain_id IS NOT NULL OR assignment_mode COLLATE \"C\" <> 'inherited'"
            ),
        ),
        Index("ix_asset_updated_at", "updated_at"),
        CheckConstraint(
            "origin = 'manual' OR (source_system_id IS NOT NULL AND "
            "(external_id IS NOT NULL OR external_qualified_name IS NOT NULL))",
            name="ck_asset_discovered_has_source_identity",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    product_family_id: Mapped[int | None] = mapped_column(
        ForeignKey("data_product_family.id", ondelete="RESTRICT"), nullable=True
    )
    asset_type_id: Mapped[int] = mapped_column(
        ForeignKey("asset_type.id", name="fk_asset_asset_type", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[AssetStatus] = mapped_column(
        Enum(
            "active",
            "deprecated",
            "archived",
            "missing",
            name="asset_status",
            validate_strings=True,
        ),
        nullable=False,
        default="active",
        server_default="active",
    )
    origin: Mapped[AssetOrigin] = mapped_column(
        Enum("manual", "discovered", name="asset_origin", validate_strings=True),
        nullable=False,
        default="manual",
        server_default="manual",
    )
    source_system_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "source_system.id", name="fk_asset_source_system", ondelete="RESTRICT"
        ),
        nullable=True,
    )
    # Reserve an explicit Asset domain assignment for platforms hosting multiple Data Domains.
    # Group provenance points to the immutable delegated policy and its stable rule position.
    filter_group_id: Mapped[int | None] = mapped_column(Integer)
    filter_group_policy_id: Mapped[int | None] = mapped_column(Integer)
    filter_group_rule_index: Mapped[int | None] = mapped_column(Integer)

    # Explicit assignment stays in data_domain_id; policy resolution is service-managed.
    assignment_mode: Mapped[str] = mapped_column(
        String(30), default="inherited", server_default="inherited"
    )
    resolved_domain_kind: Mapped[str] = mapped_column(
        String(30), default="enterprise_shared", server_default="enterprise_shared"
    )
    effective_data_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey("domain.id", name="fk_asset_effective_domain", ondelete="RESTRICT"),
        index=True,
    )
    effective_data_domain: Mapped[Domain | None] = relationship(
        foreign_keys=[effective_data_domain_id], lazy="joined"
    )
    assignment_origin: Mapped[str] = mapped_column(
        String(30), default="source_default", server_default="source_default"
    )
    assignment_policy_id: Mapped[int | None] = mapped_column(Integer)
    assignment_rule_id: Mapped[int | None] = mapped_column(Integer)
    assignment_resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    discovery_container_id: Mapped[int | None] = mapped_column(Integer)
    scan_eligible: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="1", index=True
    )
    # Marketplace retirement is independent of provider visibility and scan policy.
    marketplace_retired_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME)
    data_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey("domain.id", name="fk_asset_data_domain", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    def resolve_domain_id(self, source: SourceSystem | None = None) -> int | None:
        # Trusted locked Source rows can supply defaults before the first managed resolution.
        if self.data_domain_id is not None:
            return self.data_domain_id
        if self.assignment_resolved_at is None and self.assignment_mode == "inherited":
            source = source if source is not None else self.source_system
            return source.data_domain_id if source else None
        return self.effective_data_domain_id

    @hybrid_property
    def effective_domain_id(self) -> int | None:
        # Python permissions and SQL filters both give explicit overrides precedence.
        return self.resolve_domain_id()

    @effective_domain_id.inplace.expression
    @classmethod
    def _effective_domain_expression(cls):
        # SQL filtering and Python permission checks use the same explicit-override precedence.
        from sqlalchemy import case, select

        source_default = (
            select(SourceSystem.data_domain_id)
            .where(SourceSystem.id == cls.source_system_id)
            .correlate_except(SourceSystem)
            .scalar_subquery()
        )
        return case(
            (cls.data_domain_id.is_not(None), cls.data_domain_id),
            (
                (cls.assignment_resolved_at.is_(None))
                & (cls.assignment_mode == "inherited"),
                source_default,
            ),
            else_=cls.effective_data_domain_id,
        )

    data_owner_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_asset_data_owner", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    data_owner_since: Mapped[datetime | None] = mapped_column(
        PRECISE_DATETIME, nullable=True
    )
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    external_qualified_name: Mapped[str | None] = mapped_column(
        String(700), nullable=True
    )
    external_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # Derived, internal: the qualified name only for Assets without an
    # external_id, so sources lacking stable IDs get a database-level identity
    # while a renamed object that has an external_id never collides.
    identity_qualified_name: Mapped[str | None] = mapped_column(
        String(700),
        Computed(
            "(CASE WHEN external_id IS NULL THEN external_qualified_name END)",
            persisted=True,
        ),
        nullable=True,
    )
    first_discovered_at: Mapped[datetime | None] = mapped_column(
        PRECISE_DATETIME, nullable=True
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(
        PRECISE_DATETIME, nullable=True
    )
    metadata_updated_at: Mapped[datetime | None] = mapped_column(
        PRECISE_DATETIME, nullable=True
    )

    asset_type: Mapped[AssetType] = relationship(back_populates="assets")
    source_system: Mapped[SourceSystem | None] = relationship()
    data_product_associations: Mapped[list["DataProductAsset"]] = relationship(
        back_populates="asset",
        passive_deletes="all",
        foreign_keys="DataProductAsset.asset_id",
        order_by="DataProductAsset.data_product_id",
    )
    data_quality_checks: Mapped[list["DataQualityCheck"]] = relationship(
        back_populates="asset", passive_deletes="all"
    )
    data_quality_assessments: Mapped[list["DataQualityAssessment"]] = relationship(
        back_populates="asset", passive_deletes="all"
    )
    logical_entity_mappings: Mapped[list["LogicalEntityAssetMapping"]] = relationship(
        back_populates="asset",
        passive_deletes="all",
        lazy="raise",
    )
    logical_attribute_mappings: Mapped[list["LogicalAttributeAssetMapping"]] = (
        relationship(
            back_populates="asset",
            passive_deletes="all",
            lazy="raise",
        )
    )


class AssetRelationshipType(Base):
    """The semantics of a typed edge between two Assets (for example "contains").

    Allowed source/target asset type pairs live in `constraints`. A type without
    constraints is unrestricted.
    """

    __tablename__ = "asset_relationship_type"
    __table_args__ = (
        UniqueConstraint("code", name="uq_asset_relationship_type_code"),
        Index("ix_asset_relationship_type_is_active", "is_active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    allow_self: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    is_system_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    constraints: Mapped[list["AssetRelationshipTypeConstraint"]] = relationship(
        back_populates="relationship_type",
        cascade="all, delete-orphan",
        order_by="AssetRelationshipTypeConstraint.id",
        lazy="selectin",
    )


class AssetRelationshipTypeConstraint(Base):
    """One allowed source/target AssetType pair for an AssetRelationshipType."""

    __tablename__ = "asset_relationship_type_constraint"
    __table_args__ = (
        UniqueConstraint(
            "relationship_type_id",
            "source_asset_type_id",
            "target_asset_type_id",
            name="uq_asset_relationship_type_constraint_pair",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    relationship_type_id: Mapped[int] = mapped_column(
        ForeignKey(
            "asset_relationship_type.id",
            name="fk_asset_relationship_type_constraint_type",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    source_asset_type_id: Mapped[int] = mapped_column(
        ForeignKey(
            "asset_type.id",
            name="fk_asset_relationship_type_constraint_source",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    target_asset_type_id: Mapped[int] = mapped_column(
        ForeignKey(
            "asset_type.id",
            name="fk_asset_relationship_type_constraint_target",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )

    relationship_type: Mapped[AssetRelationshipType] = relationship(
        back_populates="constraints"
    )


class AssetRelationship(Base):
    __tablename__ = "asset_relationship"
    __table_args__ = (
        UniqueConstraint(
            "relationship_type_id",
            "source_asset_id",
            "target_asset_id",
            name="uq_asset_relationship_identity",
        ),
        Index(
            "ix_asset_relationship_source", "source_asset_id", "relationship_type_id"
        ),
        Index(
            "ix_asset_relationship_target", "target_asset_id", "relationship_type_id"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    relationship_type_id: Mapped[int] = mapped_column(
        ForeignKey(
            "asset_relationship_type.id",
            name="fk_asset_relationship_type",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    source_asset_id: Mapped[int] = mapped_column(
        ForeignKey("asset.id", name="fk_asset_relationship_source", ondelete="CASCADE"),
        nullable=False,
    )
    target_asset_id: Mapped[int] = mapped_column(
        ForeignKey("asset.id", name="fk_asset_relationship_target", ondelete="CASCADE"),
        nullable=False,
    )
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    relationship_type: Mapped[AssetRelationshipType] = relationship()
    source_asset: Mapped[Asset] = relationship(foreign_keys=[source_asset_id])
    target_asset: Mapped[Asset] = relationship(foreign_keys=[target_asset_id])


class AssetAttributeType(Base):
    """A configurable metadata property available on assets of one AssetType."""

    __tablename__ = "asset_attribute_type"
    __table_args__ = (
        UniqueConstraint(
            "asset_type_id", "code", name="uq_asset_attribute_type_asset_type_code"
        ),
        UniqueConstraint(
            "id", "asset_type_id", "data_type", name="uq_asset_attribute_type_identity"
        ),
        Index(
            "ix_asset_attribute_type_asset_type_active_sort",
            "asset_type_id",
            "is_active",
            "sort_order",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    asset_type_id: Mapped[int] = mapped_column(
        ForeignKey(
            "asset_type.id",
            name="fk_asset_attribute_type_asset_type",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_type: Mapped[AttributeDataType] = mapped_column(
        Enum(
            *ATTRIBUTE_DATA_TYPES,
            name="asset_attribute_data_type",
            validate_strings=True,
        ),
        nullable=False,
    )
    is_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    is_multi_value: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # JSON-encoded default, applied to new assets of this type; SQL NULL means none.
    default_value: Mapped[Any | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )


class AssetAttributeValue(Base):
    """One typed value; exactly one value_* column is set, chosen by data_type.

    Multi-value attributes use one row per value, ordered by `position`.
    """

    __tablename__ = "asset_attribute_value"
    __table_args__ = (
        UniqueConstraint(
            "asset_id",
            "attribute_type_id",
            "position",
            name="uq_asset_attribute_value_position",
        ),
        Index("ix_asset_attribute_value_attribute_type", "attribute_type_id"),
        ForeignKeyConstraint(
            ["asset_id", "asset_type_id"],
            ["asset.id", "asset.asset_type_id"],
            name="fk_asset_attribute_value_asset_type",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["attribute_type_id", "asset_type_id", "data_type"],
            [
                "asset_attribute_type.id",
                "asset_attribute_type.asset_type_id",
                "asset_attribute_type.data_type",
            ],
            name="fk_asset_attribute_value_definition",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "((value_string IS NOT NULL)::integer) + ((value_text IS NOT NULL)::integer) + ((value_integer IS NOT NULL)::integer) + ((value_decimal IS NOT NULL)::integer) + ((value_boolean IS NOT NULL)::integer) + ((value_date IS NOT NULL)::integer) + ((value_datetime IS NOT NULL)::integer) + ((value_json IS NOT NULL)::integer) = 1",
            name="ck_asset_attribute_value_single_value",
        ),
        CheckConstraint(
            "(data_type = 'string' AND value_string IS NOT NULL) OR "
            "(data_type = 'text' AND value_text IS NOT NULL) OR "
            "(data_type = 'integer' AND value_integer IS NOT NULL) OR "
            "(data_type = 'decimal' AND value_decimal IS NOT NULL) OR "
            "(data_type = 'boolean' AND value_boolean IS NOT NULL) OR "
            "(data_type = 'date' AND value_date IS NOT NULL) OR "
            "(data_type = 'datetime' AND value_datetime IS NOT NULL) OR "
            "(data_type = 'json' AND value_json IS NOT NULL)",
            name="ck_asset_attribute_value_data_type",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    asset_id: Mapped[int] = mapped_column(
        ForeignKey(
            "asset.id", name="fk_asset_attribute_value_asset", ondelete="CASCADE"
        ),
        nullable=False,
    )
    asset_type_id: Mapped[int] = mapped_column(nullable=False)
    attribute_type_id: Mapped[int] = mapped_column(
        ForeignKey(
            "asset_attribute_type.id",
            name="fk_asset_attribute_value_attribute_type",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    data_type: Mapped[AttributeDataType] = mapped_column(
        Enum(
            *ATTRIBUTE_DATA_TYPES,
            name="asset_attribute_data_type",
            validate_strings=True,
        ),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    value_string: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_integer: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    value_decimal: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 10), nullable=True
    )
    value_boolean: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    value_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    value_datetime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    value_json: Mapped[Any | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )

    asset: Mapped[Asset] = relationship(foreign_keys=[asset_id])
    attribute_type: Mapped[AssetAttributeType] = relationship(
        foreign_keys=[attribute_type_id]
    )
