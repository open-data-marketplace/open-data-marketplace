from datetime import datetime
from typing import TYPE_CHECKING, Literal, get_args
from uuid import uuid4

from pydantic import JsonValue
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    UniqueConstraint,
    func,
    select,
    text,
)
from sqlalchemy import String as SQLString
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from app.core.database.base import Base
from app.core.database.types import JSON, String, Text
from app.data_products.compatibility_model import CompatibilityStatus
from app.data_products.status import DataProductStatus
from app.data_use_contracts.models import DataUseContractDataProduct

if TYPE_CHECKING:
    from app.assets.model import Asset
    from app.business_terms.models.term import BusinessTerm


class DataProductFamily(Base):
    __tablename__ = "data_product_family"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    public_id: Mapped[str] = mapped_column(
        String(36), nullable=False, unique=True, default=lambda: str(uuid4())
    )


class DataProduct(Base):
    __tablename__ = "data_product"
    __table_args__ = (
        UniqueConstraint(
            "family_id",
            "environment",
            "major_version",
            name="uq_product_family_environment_major",
        ),
        UniqueConstraint("id", "family_id", name="uq_product_id_family"),
        UniqueConstraint(
            "id", "family_id", "environment", name="uq_product_id_family_environment"
        ),
        ForeignKeyConstraint(
            ["predecessor_id", "family_id", "environment"],
            ["data_product.id", "data_product.family_id", "data_product.environment"],
            name="fk_product_predecessor_family",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["id", "current_published_version"],
            ["data_product_release.data_product_id", "data_product_release.version"],
            name="fk_product_current_release",
            use_alter=True,
        ),
        CheckConstraint(
            "data_format IN ('structured', 'unstructured')",
            name="ck_product_data_format",
        ),
        CheckConstraint("major_version > 0", name="ck_product_positive_major"),
        CheckConstraint(
            "status <> 'published' OR current_published_version IS NOT NULL",
            name="ck_product_published_release",
        ),
        CheckConstraint(
            "CHAR_LENGTH(environment) BETWEEN 1 AND 64",
            name="ck_product_environment_length",
        ),
    )

    def __init__(self, **kwargs: object) -> None:
        # Every independent catalog entry starts its own family, including legacy import callers.
        if "family_id" not in kwargs and "family" not in kwargs:
            kwargs["family"] = DataProductFamily()
        kwargs.setdefault("major_version", 1)
        kwargs.setdefault("environment", "catalog")
        kwargs.setdefault("publication_method", "steward_ui")
        kwargs.setdefault("creation_method_known", True)
        kwargs.setdefault("legacy_baseline", False)
        kwargs.setdefault("pending_owner_acknowledged", False)
        kwargs.setdefault("compatibility_status", "not_assessed")
        super().__init__(**kwargs)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    family_id: Mapped[int] = mapped_column(
        ForeignKey("data_product_family.id", ondelete="RESTRICT"), nullable=False
    )
    family: Mapped[DataProductFamily] = relationship(foreign_keys=[family_id])
    family_public_id: Mapped[str] = column_property(
        select(DataProductFamily.public_id)
        .where(DataProductFamily.id == family_id)
        .scalar_subquery()
    )
    major_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    environment: Mapped[str] = mapped_column(
        String(64, collation="C"),
        nullable=False,
        default="catalog",
        server_default="catalog",
    )
    predecessor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    publication_method: Mapped[Literal["steward_ui", "programmatic"]] = mapped_column(
        Enum("steward_ui", "programmatic", name="product_publication_method"),
        nullable=False,
        default="steward_ui",
    )
    current_published_version: Mapped[str | None] = mapped_column(String(64))
    # Scan health never replaces the Product's publication lifecycle or immutable release report.
    compatibility_status: Mapped[CompatibilityStatus] = mapped_column(
        String(20),
        nullable=False,
        default="not_assessed",
        server_default="not_assessed",
    )
    compatibility_version: Mapped[str | None] = mapped_column(String(64))
    compatibility_checked_at: Mapped[datetime | None] = mapped_column(DateTime)
    # A nominee cannot displace the published owner until acceptance and a valid minor release.
    pending_data_product_owner_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_product_pending_owner", ondelete="RESTRICT"),
        nullable=True,
    )
    pending_owner_acknowledged: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    # Ownership proposals retain explicit programmatic intent without creating a formal release.
    publication_proposal: Mapped[dict[str, JsonValue] | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )

    @property
    def proposed_version(self) -> str | None:
        # A working successor has a proposed major version, never a fabricated published release.
        if self.predecessor_id is not None and self.current_published_version is None:
            return f"{self.major_version}.0.0"
        return None

    creation_method_known: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("false")
    )
    legacy_baseline: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    current_published_release: Mapped["DataProductRelease | None"] = relationship(
        "DataProductRelease",
        primaryjoin=lambda: (
            (DataProduct.id == DataProductRelease.data_product_id)
            & (DataProduct.current_published_version == DataProductRelease.version)
        ),
        foreign_keys=[id, current_published_version],
        viewonly=True,
        uselist=False,
    )
    data_format: Mapped[Literal["structured", "unstructured"]] = mapped_column(
        SQLString(16), nullable=False, default="structured", server_default="structured"
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    definition: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[
        Literal[
            "source-system aligned",
            "subject-oriented",
            "use case-specific",
        ]
    ] = mapped_column(
        Enum(
            "source-system aligned",
            "subject-oriented",
            "use case-specific",
            name="data_product_type",
            validate_strings=True,
        ),
        nullable=False,
    )
    update_frequency: Mapped[
        Literal["real-time", "hourly", "daily", "weekly", "monthly", "one-off extract"]
    ] = mapped_column(
        Enum(
            "real-time",
            "hourly",
            "daily",
            "weekly",
            "monthly",
            "one-off extract",
            name="data_product_update_frequency",
            validate_strings=True,
        ),
        nullable=False,
    )
    # The edit precondition advances at write time, including after waiting for another editor.
    last_updated: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=text("(clock_timestamp() AT TIME ZONE 'UTC')"),
        onupdate=func.timezone("UTC", func.clock_timestamp()),
    )
    data_product_owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="fk_data_product_owner", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # Ownership assigned by someone else must be accepted by the proposed owner.
    ownership_acknowledged: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # The owner's own explanation of why they accept responsibility; empty until acknowledged.
    ownership_acknowledgement_motivation: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    domain_id: Mapped[int] = mapped_column(
        ForeignKey("domain.id", name="fk_data_product_domain", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    certification_status: Mapped[bool] = mapped_column(Boolean, nullable=False)
    icon: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="database"
    )
    status: Mapped[DataProductStatus] = mapped_column(
        Enum(
            *get_args(DataProductStatus),
            name="data_product_status",
            validate_strings=True,
        ),
        nullable=False,
        default="ideation",
        server_default="ideation",
    )
    asset_associations: Mapped[list["DataProductAsset"]] = relationship(
        back_populates="data_product",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="DataProductAsset.data_product_id",
    )
    business_term_links: Mapped[list["DataProductBusinessTerm"]] = relationship(
        back_populates="data_product",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    contract_associations: Mapped[list["DataUseContractDataProduct"]] = relationship(
        back_populates="data_product",
        passive_deletes="all",
    )


class ApplicationProductCreation(Base):
    """Durable application-scoped creation receipts survive publication and draft deletion."""

    __tablename__ = "application_product_creation"
    __table_args__ = (
        UniqueConstraint(
            "application_id", "key_sha256", name="uq_application_product_creation_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("external_agent.id", ondelete="RESTRICT"), nullable=False
    )
    key_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    declaration_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    data_product_id: Mapped[int | None] = mapped_column(
        ForeignKey("data_product.id", ondelete="SET NULL"), nullable=True
    )


class DataProductOwnershipTask(Base):
    __tablename__ = "data_product_ownership_task"
    __table_args__ = (
        Index(
            "ix_product_ownership_task_owner_status",
            "data_product_owner_id",
            "status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    data_product_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_product.id",
            name="fk_product_ownership_task_product",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )
    data_product_owner_id: Mapped[int] = mapped_column(
        ForeignKey(
            "users.id",
            name="fk_product_ownership_task_owner",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    status: Mapped[Literal["pending", "completed", "superseded"]] = mapped_column(
        Enum(
            "pending",
            "completed",
            "superseded",
            name="data_product_ownership_task_status",
            validate_strings=True,
        ),
        nullable=False,
        default="pending",
        server_default="pending",
    )
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    motivation: Mapped[str | None] = mapped_column(Text, nullable=True)


class DataProductAsset(Base):
    __tablename__ = "data_product_asset"
    __table_args__ = (
        UniqueConstraint(
            "data_product_id", "asset_id", name="uq_data_product_asset_pair"
        ),
        Index("ix_data_product_asset_data_product_id", "data_product_id"),
        Index("ix_product_asset_asset", "asset_id", "family_id"),
        ForeignKeyConstraint(
            ["data_product_id", "family_id"],
            ["data_product.id", "data_product.family_id"],
            name="fk_product_asset_family",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["asset_id", "family_id"],
            ["asset.id", "asset.product_family_id"],
            name="fk_product_asset_claim",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    data_product_id: Mapped[int] = mapped_column(Integer, nullable=False)
    asset_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # The database insert trigger supplies this for older import/seed callers.
    family_id: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    data_product: Mapped[DataProduct] = relationship(
        back_populates="asset_associations", foreign_keys=[data_product_id]
    )
    asset: Mapped["Asset"] = relationship(
        back_populates="data_product_associations", foreign_keys=[asset_id]
    )


class DataProductRelease(Base):
    __tablename__ = "data_product_release"
    __table_args__ = (
        UniqueConstraint(
            "data_product_id", "version", name="uq_product_release_version"
        ),
        UniqueConstraint(
            "id", "family_id", "environment", name="uq_release_id_family_environment"
        ),
        ForeignKeyConstraint(
            ["data_product_id", "family_id", "environment"],
            ["data_product.id", "data_product.family_id", "data_product.environment"],
            name="fk_release_product_family_environment",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["predecessor_release_id", "family_id", "environment"],
            [
                "data_product_release.id",
                "data_product_release.family_id",
                "data_product_release.environment",
            ],
            name="fk_release_predecessor_environment",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "((actor_user_id IS NOT NULL)::integer) + ((actor_agent_id IS NOT NULL)::integer) + ((actor_application_id IS NOT NULL)::integer) = 1",
            name="ck_product_release_one_actor",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    data_product_id: Mapped[int] = mapped_column(nullable=False)
    family_id: Mapped[int] = mapped_column(nullable=False)
    environment: Mapped[str] = mapped_column(String(64, collation="C"), nullable=False)
    predecessor_release_id: Mapped[int | None] = mapped_column(nullable=True)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    declaration_source: Mapped[
        Literal["submitted_yaml", "submitted_json", "generated_ui"]
    ] = mapped_column(
        Enum(
            "submitted_yaml",
            "submitted_json",
            "generated_ui",
            name="product_declaration_source",
        ),
        nullable=False,
    )
    original_submitted_yaml: Mapped[str | None] = mapped_column(Text(), nullable=True)
    # Store the actual artifact once; later renderer/dependency changes cannot alter historical YAML.
    declaration_yaml: Mapped[str | None] = mapped_column(Text(), nullable=True)
    declaration: Mapped[dict[str, JsonValue]] = mapped_column(JSON, nullable=False)
    declaration_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_snapshot: Mapped[dict[str, JsonValue]] = mapped_column(JSON, nullable=False)
    schema_snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    standard_version: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_version: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    resolved_references: Mapped[dict[str, JsonValue]] = mapped_column(
        JSON, nullable=False
    )
    validation_report: Mapped[dict[str, JsonValue]] = mapped_column(
        JSON, nullable=False
    )
    actor_snapshot: Mapped[dict[str, JsonValue]] = mapped_column(JSON, nullable=False)
    source_repository: Mapped[str | None] = mapped_column(String(2048))
    source_commit: Mapped[str | None] = mapped_column(String(128))
    source_pipeline: Mapped[str | None] = mapped_column(String(512))
    source_run: Mapped[str | None] = mapped_column(String(512))
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    actor_application_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "external_agent.id",
            name="fk_product_release_application",
            ondelete="RESTRICT",
        )
    )
    actor_agent_id: Mapped[int | None] = mapped_column(
        ForeignKey("external_agent.id", ondelete="RESTRICT")
    )


class DataProductUseCase(Base):
    __tablename__ = "data_product_use_case"
    __table_args__ = (
        UniqueConstraint(
            "data_product_id", "use_case_id", name="uq_data_product_use_case_pair"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    data_product_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_product.id", name="fk_product_use_case_product", ondelete="CASCADE"
        ),
        nullable=False,
        index=True,
    )
    use_case_id: Mapped[int] = mapped_column(
        ForeignKey(
            "use_case.id", name="fk_product_use_case_use_case", ondelete="CASCADE"
        ),
        nullable=False,
        index=True,
    )


class DataProductBusinessTerm(Base):
    """A Data Product link to a stable Business Term identity.

    Link changes are proposals in the Business Term's working revision.
    """

    __tablename__ = "data_product_business_term"
    __table_args__ = (
        UniqueConstraint(
            "data_product_id",
            "business_term_id",
            name="uq_data_product_business_term_pair",
        ),
        Index(
            "ix_data_product_business_term_term_state",
            "business_term_id",
            "state",
        ),
        ForeignKeyConstraint(
            ["business_term_id", "introduced_revision_id"],
            ["business_term_revision.business_term_id", "business_term_revision.id"],
            name="fk_data_product_business_term_introduced_revision",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["business_term_id", "retired_revision_id"],
            ["business_term_revision.business_term_id", "business_term_revision.id"],
            name="fk_data_product_business_term_retired_revision",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    data_product_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_product.id",
            name="fk_data_product_business_term_data_product",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    business_term_id: Mapped[int] = mapped_column(
        ForeignKey(
            "business_term.id",
            name="fk_data_product_business_term_business_term",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    state: Mapped[Literal["draft", "published", "retired"]] = mapped_column(
        Enum("draft", "published", "retired", name="data_product_business_term_state"),
        nullable=False,
        default="draft",
        server_default="draft",
    )
    pending_retirement: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    introduced_revision_id: Mapped[int | None] = mapped_column(nullable=True)
    retired_revision_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_user_id: Mapped[int] = mapped_column(
        ForeignKey(
            "users.id",
            name="fk_data_product_business_term_created_by",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    updated_by_user_id: Mapped[int] = mapped_column(
        ForeignKey(
            "users.id",
            name="fk_data_product_business_term_updated_by",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    row_version: Mapped[int] = mapped_column(
        nullable=False, default=1, server_default=text("1")
    )

    data_product: Mapped[DataProduct] = relationship(
        back_populates="business_term_links"
    )
    business_term: Mapped["BusinessTerm"] = relationship(
        "BusinessTerm", back_populates="data_product_links"
    )
