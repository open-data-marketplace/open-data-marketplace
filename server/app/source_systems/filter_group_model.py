"""Delegation reservations and immutable team-owned scan configuration."""

from datetime import datetime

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


class FilterGroup(Base):
    # Unity Catalog groups follow a Data Domain; other connectors retain their source inclusion.
    __tablename__ = "source_filter_group"
    __table_args__ = (
        UniqueConstraint("id", "source_system_id", name="uq_filter_group_source"),
        Index(
            "uq_filter_group_name",
            "source_system_id",
            "name",
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND domain_id IS NULL"),
        ),
        Index(
            "uq_filter_group_rule",
            "source_system_id",
            "source_rule_key",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_filter_group_domain",
            "source_system_id",
            "domain_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        ForeignKeyConstraint(
            ["active_policy_id", "id", "source_system_id"],
            [
                "source_filter_group_policy.id",
                "source_filter_group_policy.group_id",
                "source_filter_group_policy.source_system_id",
            ],
            name="fk_filter_group_active_policy",
            use_alter=True,
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="RESTRICT")
    )
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(
        String(2000), default="", server_default=""
    )
    source_rule_key: Mapped[str | None] = mapped_column(String(36))
    domain_id: Mapped[int | None] = mapped_column(
        ForeignKey("domain.id", ondelete="RESTRICT")
    )
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    active_policy_id: Mapped[int | None] = mapped_column(Integer)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    # Removal retires delegation while preserving immutable policy and scan history.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)


class FilterGroupMember(Base):
    # Explicit administrator-approved membership grants filter editing, never source configuration.
    __tablename__ = "source_filter_group_member"
    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_filter_group_member"),
        ForeignKeyConstraint(
            ["group_id", "source_system_id"],
            ["source_filter_group.id", "source_filter_group.source_system_id"],
            name="fk_filter_group_member_group",
            ondelete="CASCADE",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_system_id: Mapped[int] = mapped_column(Integer)
    group_id: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))


class FilterGroupPolicy(Base):
    # Reuse the existing validated rule contract; the published JSON is the complete immutable rule set.
    __tablename__ = "source_filter_group_policy"
    __table_args__ = (
        UniqueConstraint("group_id", "version", name="uq_filter_group_policy_version"),
        UniqueConstraint(
            "id", "group_id", "source_system_id", name="uq_filter_group_policy_source"
        ),
        ForeignKeyConstraint(
            ["group_id", "source_system_id"],
            ["source_filter_group.id", "source_filter_group.source_system_id"],
            name="fk_policy_filter_group",
        ),
        CheckConstraint(
            "status IN ('draft','published')", name="ck_filter_group_policy_status"
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_system_id: Mapped[int] = mapped_column(Integer)
    group_id: Mapped[int] = mapped_column(Integer)
    version: Mapped[int] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    group_revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft"
    )
    settings: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
