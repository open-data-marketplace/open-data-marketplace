"""Immutable semantic transitions of retained Assets, separate from audit receipts."""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON, String

# These identities follow AuditContext without cleanup-sensitive principal foreign keys.
_ACTOR_CHECK = """
(actor_kind = 'user' AND user_id IS NOT NULL AND actor_id = user_id::text
 AND agent_id IS NULL AND application_id IS NULL AND on_behalf_of_user_id IS NULL)
OR (actor_kind = 'agent' AND agent_id IS NOT NULL AND actor_id = agent_id::text
 AND user_id IS NULL AND application_id IS NULL AND on_behalf_of_user_id IS NULL)
OR (actor_kind = 'application' AND application_id IS NOT NULL AND actor_id = application_id::text
 AND user_id IS NULL AND agent_id IS NULL AND on_behalf_of_user_id IS NULL)
OR (actor_kind = 'assistant' AND actor_id = 'marketplace-assistant'
 AND on_behalf_of_user_id IS NOT NULL AND on_behalf_of_user_id > 0
 AND user_id IS NULL AND agent_id IS NULL AND application_id IS NULL)
OR (actor_kind = 'system' AND actor_id IN (
 'source-system-scanner', 'scheduled-task', 'background-worker',
 'internal-maintenance', 'issue-automation', 'seed-loader')
 AND user_id IS NULL AND agent_id IS NULL AND application_id IS NULL
 AND on_behalf_of_user_id IS NULL)
OR (actor_kind = 'anonymous' AND actor_id = 'unauthenticated'
 AND user_id IS NULL AND agent_id IS NULL AND application_id IS NULL
 AND on_behalf_of_user_id IS NULL)
"""


class AssetHistory(Base):
    """Revision N preserves the complete state before accepted transition N."""

    __tablename__ = "asset_history"
    __table_args__ = (
        UniqueConstraint(
            "asset_id", "revision_number", name="uq_asset_history_asset_revision"
        ),
        CheckConstraint(
            "revision_number > 0", name="ck_asset_history_revision_positive"
        ),
        CheckConstraint("schema_version > 0", name="ck_asset_history_schema_positive"),
        CheckConstraint(
            "jsonb_typeof(previous_state_json) = 'object'",
            name="ck_asset_history_previous_object",
        ),
        CheckConstraint(
            "(previous_state_json->'schema_version' = to_jsonb(schema_version)) IS TRUE",
            name="ck_asset_history_snapshot_version",
        ),
        CheckConstraint(
            "jsonb_typeof(changed_fields_json) = 'object' AND changed_fields_json <> '{}'::jsonb",
            name="ck_asset_history_changes_nonempty",
        ),
        CheckConstraint(
            "jsonb_typeof(provenance_json) = 'object'",
            name="ck_asset_history_provenance_object",
        ),
        CheckConstraint(
            "change_source IN ('scan', 'user', 'api', 'system', 'publication')",
            name="ck_asset_history_change_source",
        ),
        CheckConstraint(
            "change_category IN ('technical_metadata', 'business_metadata', 'assignment', 'lifecycle', 'mixed')",
            name="ck_asset_history_change_category",
        ),
        CheckConstraint(_ACTOR_CHECK, name="ck_asset_history_actor"),
        CheckConstraint(
            "actor_id ~ '^[A-Za-z0-9._:-]{1,64}$' AND "
            "operation_id ~ '^[A-Za-z0-9._:-]{1,64}$' AND "
            "(request_id IS NULL OR request_id ~ '^[A-Za-z0-9._:-]{1,64}$') AND "
            "(correlation_id IS NULL OR correlation_id ~ '^[A-Za-z0-9._:-]{1,64}$')",
            name="ck_asset_history_identifiers",
        ),
        Index(
            "ix_asset_history_asset_created",
            "asset_id",
            text("created_at DESC"),
            text("id DESC"),
        ),
        Index("ix_asset_history_actor", "actor_kind", "actor_id", "created_at"),
        Index("ix_asset_history_scan_run", "scan_run_id"),
        Index("ix_asset_history_source_created", "change_source", "created_at"),
    )

    # Only the Asset lifetime governs retention; actors and scan runs are durable scalars.
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    asset_id: Mapped[int] = mapped_column(
        ForeignKey("asset.id", name="fk_asset_history_asset", ondelete="RESTRICT"),
        nullable=False,
    )
    revision_number: Mapped[int] = mapped_column(BigInteger, nullable=False)
    schema_version: Mapped[int] = mapped_column(
        nullable=False, default=1, server_default=text("1")
    )
    previous_state_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    changed_fields_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    # Attribution uses exact identifiers and vocabularies, not catalogue search equivalence.
    change_source: Mapped[str] = mapped_column(
        String(24, collation="C"), nullable=False
    )
    change_category: Mapped[str] = mapped_column(
        String(24, collation="C"), nullable=False
    )
    actor_kind: Mapped[str] = mapped_column(String(16, collation="C"), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64, collation="C"), nullable=False)
    user_id: Mapped[int | None] = mapped_column(nullable=True)
    agent_id: Mapped[int | None] = mapped_column(nullable=True)
    application_id: Mapped[int | None] = mapped_column(nullable=True)
    on_behalf_of_user_id: Mapped[int | None] = mapped_column(nullable=True)
    operation_id: Mapped[str] = mapped_column(String(64, collation="C"), nullable=False)
    request_id: Mapped[str | None] = mapped_column(
        String(64, collation="C"), nullable=True
    )
    correlation_id: Mapped[str | None] = mapped_column(
        String(64, collation="C"), nullable=True
    )
    scan_run_id: Mapped[int | None] = mapped_column(nullable=True)
    provenance_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
