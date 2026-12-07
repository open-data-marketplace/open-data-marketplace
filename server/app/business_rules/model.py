"""Complete Business Rule snapshots and their version-specific applicability."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from sqlalchemy import CheckConstraint, Enum, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base
from app.core.database.types import String, Text

if TYPE_CHECKING:
    from app.data_quality.model import DataQualityCheck
    from app.domains.model import Domain
    from app.logical_data_models.model import LogicalAttribute, LogicalEntity
    from app.users.model import User

BusinessRuleType = Literal[
    "VALIDATION",
    "DERIVATION",
    "CALCULATION",
    "CLASSIFICATION",
    "RELATIONSHIP",
    "CONSTRAINT",
    "ELIGIBILITY",
    "RECONCILIATION",
    "TRANSFORMATION",
    "OTHER",
]
BusinessRuleStatus = Literal["draft", "published", "retired"]
BusinessRuleSeverity = Literal["low", "medium", "high", "critical"]


class BusinessRule(Base):
    """One complete governed requirement version, not an executable quality check.

    Services normalize names, preserve the stable rule_key and insert complete
    snapshots rather than update historical content, Domain or accountability.
    Only the latest version may be extended, atomically, with a same-rule immediate
    predecessor; conflicts must not branch history. Lifecycle changes, including
    retirement, insert a new version, deliberately copying or revising the links.
    The database guarantees positive, unique versions and restrictive references,
    not these service invariants. The inverse predecessor collection reflects
    database cardinality without silently displacing an existing successor.

    Latest reads use rule_key ordered by version descending; latest-published
    reads additionally filter status='published'. The unique pair serves that
    lookup without a redundant index. Functional version is not a row_version.
    """

    __tablename__ = "business_rule"
    __table_args__ = (
        UniqueConstraint("rule_key", "version", name="uq_business_rule_key_version"),
        CheckConstraint("version >= 1", name="ck_business_rule_version"),
        Index("ix_business_rule_code", "code"),
        Index("ix_business_rule_status", "status"),
        Index("ix_business_rule_type", "rule_type"),
        Index("ix_business_rule_severity", "severity"),
        Index("ix_business_rule_domain", "data_domain_id"),
        Index("ix_business_rule_owner", "owner_id"),
        Index("ix_business_rule_steward", "steward_id"),
        Index("ix_business_rule_previous_version", "previous_version_id"),
        Index("ix_business_rule_creator", "created_by_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    rule_key: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[int] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    rule_type: Mapped[BusinessRuleType] = mapped_column(
        Enum(
            "VALIDATION",
            "DERIVATION",
            "CALCULATION",
            "CLASSIFICATION",
            "RELATIONSHIP",
            "CONSTRAINT",
            "ELIGIBILITY",
            "RECONCILIATION",
            "TRANSFORMATION",
            "OTHER",
            name="business_rule_type",
            validate_strings=True,
        ),
        nullable=False,
    )
    expression: Mapped[str | None] = mapped_column(Text)
    expression_language: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[BusinessRuleStatus] = mapped_column(
        Enum(
            "draft",
            "published",
            "retired",
            name="business_rule_status",
            validate_strings=True,
        ),
        nullable=False,
        default="draft",
        server_default="draft",
    )
    severity: Mapped[BusinessRuleSeverity] = mapped_column(
        Enum(
            "low",
            "medium",
            "high",
            "critical",
            name="business_rule_severity",
            validate_strings=True,
        ),
        nullable=False,
        default="medium",
        server_default="medium",
    )
    # Ownership is an explicit historical assignment, never inferred from applicability.
    data_domain_id: Mapped[int] = mapped_column(
        ForeignKey("domain.id", name="fk_business_rule_domain", ondelete="RESTRICT"),
        nullable=False,
    )
    owner_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_business_rule_owner", ondelete="RESTRICT"),
    )
    steward_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_business_rule_steward", ondelete="RESTRICT"),
    )
    previous_version_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "business_rule.id",
            name="fk_business_rule_previous_version",
            ondelete="RESTRICT",
        ),
    )
    change_reason: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="fk_business_rule_creator", ondelete="RESTRICT"),
        nullable=False,
    )

    previous_version: Mapped[BusinessRule | None] = relationship(
        back_populates="next_versions",
        foreign_keys=[previous_version_id],
        remote_side="BusinessRule.id",
        lazy="raise",
    )
    next_versions: Mapped[list[BusinessRule]] = relationship(
        back_populates="previous_version",
        foreign_keys=[previous_version_id],
        passive_deletes="all",
        lazy="raise",
    )
    data_domain: Mapped[Domain] = relationship(
        back_populates="business_rules", lazy="raise"
    )
    owner: Mapped[User | None] = relationship(
        back_populates="owned_business_rules",
        foreign_keys=[owner_id],
        lazy="raise",
    )
    steward: Mapped[User | None] = relationship(
        back_populates="stewarded_business_rules",
        foreign_keys=[steward_id],
        lazy="raise",
    )
    created_by: Mapped[User] = relationship(
        back_populates="created_business_rules",
        foreign_keys=[created_by_id],
        lazy="raise",
    )
    logical_entity_links: Mapped[list[BusinessRuleLogicalEntity]] = relationship(
        back_populates="business_rule",
        passive_deletes="all",
        lazy="raise",
    )
    logical_attribute_links: Mapped[list[BusinessRuleLogicalAttribute]] = relationship(
        back_populates="business_rule",
        passive_deletes="all",
        lazy="raise",
    )
    data_quality_check_links: Mapped[list[BusinessRuleDataQualityCheck]] = relationship(
        back_populates="business_rule",
        passive_deletes="all",
        lazy="raise",
    )


class BusinessRuleLogicalEntity(Base):
    """Applicability of one specific Rule version to a Logical Entity."""

    __tablename__ = "business_rule_logical_entity"
    __table_args__ = (
        UniqueConstraint(
            "business_rule_id",
            "logical_entity_id",
            name="uq_business_rule_logical_entity_pair",
        ),
        Index("ix_business_rule_logical_entity_entity", "logical_entity_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    business_rule_id: Mapped[int] = mapped_column(
        ForeignKey(
            "business_rule.id",
            name="fk_business_rule_logical_entity_rule",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    logical_entity_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_entity.id",
            name="fk_business_rule_logical_entity_entity",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    business_rule: Mapped[BusinessRule] = relationship(
        back_populates="logical_entity_links", lazy="raise"
    )
    logical_entity: Mapped[LogicalEntity] = relationship(
        back_populates="business_rule_links", lazy="raise"
    )


class BusinessRuleLogicalAttribute(Base):
    """Applicability of one specific Rule version to a Logical Attribute."""

    __tablename__ = "business_rule_logical_attribute"
    __table_args__ = (
        UniqueConstraint(
            "business_rule_id",
            "logical_attribute_id",
            name="uq_business_rule_logical_attribute_pair",
        ),
        Index("ix_business_rule_logical_attribute_attribute", "logical_attribute_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    business_rule_id: Mapped[int] = mapped_column(
        ForeignKey(
            "business_rule.id",
            name="fk_business_rule_logical_attribute_rule",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    logical_attribute_id: Mapped[int] = mapped_column(
        ForeignKey(
            "logical_attribute.id",
            name="fk_business_rule_logical_attribute_attribute",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    business_rule: Mapped[BusinessRule] = relationship(
        back_populates="logical_attribute_links", lazy="raise"
    )
    logical_attribute: Mapped[LogicalAttribute] = relationship(
        back_populates="business_rule_links", lazy="raise"
    )


class BusinessRuleDataQualityCheck(Base):
    """Physical Check implementing or evidencing one specific Rule version."""

    __tablename__ = "business_rule_data_quality_check"
    __table_args__ = (
        UniqueConstraint(
            "business_rule_id",
            "data_quality_check_id",
            name="uq_business_rule_data_quality_check_pair",
        ),
        Index("ix_business_rule_data_quality_check_check", "data_quality_check_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    business_rule_id: Mapped[int] = mapped_column(
        ForeignKey(
            "business_rule.id",
            name="fk_business_rule_data_quality_check_rule",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    data_quality_check_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_quality_check.id",
            name="fk_business_rule_data_quality_check_check",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    business_rule: Mapped[BusinessRule] = relationship(
        back_populates="data_quality_check_links", lazy="raise"
    )
    data_quality_check: Mapped[DataQualityCheck] = relationship(
        back_populates="business_rule_links", lazy="raise"
    )
