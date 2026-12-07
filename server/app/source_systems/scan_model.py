"""Versioned scan policies and lightweight, source-local container inventory."""

from datetime import datetime
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON, String
from app.source_systems.scan_schemas import ContainerKind, NamespaceKind


class ScanPolicy(Base):
    # Published snapshots are retained by every queued and historical scan.
    __tablename__ = "source_scan_policy"
    __table_args__ = (
        UniqueConstraint("source_system_id", "version", name="uq_scan_policy_version"),
        UniqueConstraint("id", "source_system_id", name="uq_scan_policy_source"),
        CheckConstraint(
            "status IN ('draft','published')", name="ck_scan_policy_status"
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="CASCADE")
    )
    version: Mapped[int] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    status: Mapped[Literal["draft", "published"]] = mapped_column(
        String(20), default="draft", server_default="draft"
    )
    catalog_review_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )
    default_scan_action: Mapped[Literal["include", "exclude"]] = mapped_column(
        String(20), default="include", server_default="include"
    )
    unmatched_domain_action: Mapped[Literal["source_default", "unassigned"]] = (
        mapped_column(
            String(20), default="source_default", server_default="source_default"
        )
    )
    author_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime)


class _RuleFields:
    # The same matching contract supports independent scope and assignment decisions.
    id: Mapped[int] = mapped_column(primary_key=True)
    source_system_id: Mapped[int] = mapped_column(Integer)
    policy_id: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[NamespaceKind] = mapped_column(String(20))
    match: Mapped[str] = mapped_column(String(20))
    pattern: Mapped[str] = mapped_column(String(256))
    parent_identity: Mapped[str | None] = mapped_column(String(700, collation="C"))
    logical_key: Mapped[str | None] = mapped_column(String(36), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    action: Mapped[str] = mapped_column(String(30))


class ScanScopeRule(_RuleFields, Base):
    # Exclusions cannot be bypassed by requested job scope or child inclusion rules.
    __tablename__ = "source_scan_scope_rule"
    __table_args__ = (
        ForeignKeyConstraint(
            ["policy_id", "source_system_id"],
            ["source_scan_policy.id", "source_scan_policy.source_system_id"],
            name="fk_scan_scope_policy",
            ondelete="CASCADE",
        ),
    )


class ScanDomainRule(_RuleFields, Base):
    # A real foreign key backs domain actions; shared and unassigned remain explicit.
    __tablename__ = "source_scan_domain_rule"
    __table_args__ = (
        UniqueConstraint(
            "id", "policy_id", "source_system_id", name="uq_scan_domain_policy_source"
        ),
        ForeignKeyConstraint(
            ["policy_id", "source_system_id"],
            ["source_scan_policy.id", "source_scan_policy.source_system_id"],
            name="fk_scan_domain_policy",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "(action = 'domain' AND domain_id IS NOT NULL) OR (action IN ('enterprise_shared','unassigned') AND domain_id IS NULL)",
            name="ck_scan_domain_action",
        ),
    )
    domain_id: Mapped[int | None] = mapped_column(
        ForeignKey("domain.id", ondelete="RESTRICT")
    )


class DiscoveredContainer(Base):
    # Inventory never implies a Marketplace Asset has been imported.
    __tablename__ = "source_discovered_container"
    __table_args__ = (
        # Only namespace/table rows participate in generation coverage, with a source-local keyset cursor.
        Index(
            "ix_discovered_container_finalize",
            "source_system_id",
            "kind",
            "id",
        ),
        Index(
            "ix_discovered_container_source_kind",
            "source_system_id",
            "kind",
        ),
        # Both current inventory and parent resolution use this source-local imported identity.
        Index(
            "ix_discovered_container_source_imported",
            "source_system_id",
            "imported_asset_id",
            postgresql_where=text("imported_asset_id IS NOT NULL"),
        ),
        # PostgreSQL checks child links per deleted container and clears imported links per deleted Asset.
        Index(
            "ix_discovered_container_parent_source",
            "parent_id",
            "source_system_id",
            postgresql_where=text("parent_id IS NOT NULL"),
        ),
        Index(
            "ix_discovered_container_imported_asset",
            "imported_asset_id",
            postgresql_where=text("imported_asset_id IS NOT NULL"),
        ),
        UniqueConstraint(
            "source_system_id",
            "canonical_identity",
            name="uq_discovered_container_identity",
        ),
        UniqueConstraint(
            "id", "source_system_id", name="uq_discovered_container_source"
        ),
        ForeignKeyConstraint(
            ["parent_id", "source_system_id"],
            [
                "source_discovered_container.id",
                "source_discovered_container.source_system_id",
            ],
            name="fk_discovered_container_parent",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["discovery_run_id", "source_system_id"],
            ["source_system_sync_run.id", "source_system_sync_run.source_system_id"],
            name="fk_discovered_container_run",
            ondelete="CASCADE",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="RESTRICT")
    )
    parent_id: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[ContainerKind] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(255))
    canonical_identity: Mapped[str] = mapped_column(String(700, collation="C"))
    external_id: Mapped[str | None] = mapped_column(String(255))
    qualified_name: Mapped[str] = mapped_column(String(700, collation="C"))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime)
    discovery_run_id: Mapped[int | None] = mapped_column(Integer)
    imported_asset_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "asset.id",
            name="fk_discovered_container_asset",
            ondelete="SET NULL",
            use_alter=True,
        ),
        use_existing_column=True,
    )
    enumeration_complete: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )
    diagnostics: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
