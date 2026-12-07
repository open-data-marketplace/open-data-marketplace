from datetime import UTC, datetime

import pytest
from sqlalchemy import CheckConstraint, Enum, Text, UniqueConstraint
from sqlalchemy.schema import ColumnDefault, DefaultClause

from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)

MODELS = (SourceSystemConnection, SourceSystemSyncSchedule, SourceSystemSyncRun)
COUNTERS = (
    "assets_discovered",
    "assets_created",
    "assets_updated",
    "assets_unchanged",
    "relationships_created",
    "attributes_updated",
    "assets_marked_missing",
    "databases_discovered",
    "schemas_discovered",
    "tables_discovered",
    "views_discovered",
    "columns_discovered",
)


@pytest.mark.parametrize("model", MODELS)
def test_models_have_restrictive_source_reference_and_shared_timestamps(model) -> None:
    table = model.__table__
    # A pinned policy adds a second source-scoped reference; retain the direct Source System restriction.
    foreign_key = next(
        key
        for key in table.c.source_system_id.foreign_keys
        if key.target_fullname == "source_system.id"
    )
    assert foreign_key.column is SourceSystem.__table__.c.id
    assert foreign_key.ondelete == "RESTRICT"
    assert foreign_key.constraint.name == f"fk_{table.name}_source_system"
    assert not table.c.source_system_id.nullable
    assert model.source_system.property.mapper.class_ is SourceSystem
    before = datetime.now(UTC).replace(tzinfo=None)
    instance = model()
    after = datetime.now(UTC).replace(tzinfo=None)
    assert before <= instance.created_at == instance.updated_at <= after
    assert list(table.columns.keys())[-2:] == ["created_at", "updated_at"]


@pytest.mark.parametrize("model", (SourceSystemConnection, SourceSystemSyncSchedule))
def test_one_configuration_per_source_system(model) -> None:
    table = model.__table__
    assert any(
        isinstance(constraint, UniqueConstraint)
        and constraint.name == f"uq_{table.name}_source_system"
        and tuple(column.name for column in constraint.columns) == ("source_system_id",)
        for constraint in table.constraints
    )
    assert isinstance(table.c.is_enabled.default, ColumnDefault)
    assert isinstance(table.c.is_enabled.server_default, DefaultClause)
    assert table.c.is_enabled.default.arg is False
    assert str(table.c.is_enabled.server_default.arg) == "false"
    assert not table.c.is_enabled.nullable


def test_one_to_one_relationships_do_not_cascade_deletion() -> None:
    for name in ("connection", "sync_schedule"):
        relation = getattr(SourceSystem, name).property
        assert relation.uselist is False
        assert relation.passive_deletes == "all"
        assert "delete" not in relation.cascade
        assert "delete-orphan" not in relation.cascade


def test_connection_only_has_ciphertext_storage_and_credential_presence() -> None:
    table = SourceSystemConnection.__table__
    assert isinstance(table.c.encrypted_password.type, Text)
    assert table.c.encrypted_password.nullable
    assert "password" not in table.c
    assert "connection_url" not in table.c
    assert isinstance(table.c.credential_version.default, ColumnDefault)
    assert isinstance(table.c.credential_version.server_default, DefaultClause)
    assert table.c.credential_version.default.arg == 1
    assert table.c.credential_version.server_default.arg == "1"
    connection = SourceSystemConnection()
    assert not connection.credentials_configured
    connection.encrypted_password = "synthetic-ciphertext"
    assert connection.credentials_configured


def test_schedule_uses_utc_and_schema_level_expression_rules() -> None:
    table = SourceSystemSyncSchedule.__table__
    assert isinstance(table.c.timezone.default, ColumnDefault)
    assert isinstance(table.c.timezone.server_default, DefaultClause)
    assert table.c.timezone.default.arg == table.c.timezone.server_default.arg == "UTC"
    assert not table.c.timezone.nullable
    assert not any(isinstance(item, CheckConstraint) for item in table.constraints)


def test_sync_run_enums_and_counter_defaults() -> None:
    table = SourceSystemSyncRun.__table__
    trigger_type = table.c.trigger_type.type
    status_type = table.c.status.type
    assert isinstance(trigger_type, Enum)
    assert isinstance(status_type, Enum)
    assert trigger_type.enums == ["manual", "scheduled", "api"]
    assert status_type.enums == [
        "queued",
        "running",
        "succeeded",
        "partially_succeeded",
        "failed",
        "cancelled",
    ]
    for column_type in (trigger_type, status_type):
        assert column_type.validate_strings
    for name in ("trigger_type", "status"):
        assert not table.c[name].nullable
    assert isinstance(table.c.status.default, ColumnDefault)
    assert isinstance(table.c.status.server_default, DefaultClause)
    assert table.c.status.default.arg == table.c.status.server_default.arg == "queued"
    for name in COUNTERS:
        column = table.c[name]
        assert isinstance(column.default, ColumnDefault)
        assert isinstance(column.server_default, DefaultClause)
        assert column.default.arg == 0
        assert column.server_default.arg == "0"
        assert not column.nullable


def test_all_requested_indexes_are_named_and_ordered() -> None:
    actual = {
        index.name: tuple(column.name for column in index.columns)
        for model in MODELS
        for index in model.__table__.indexes
    }
    assert actual == {
        "ix_source_system_connection_connector_type": ("connector_type",),
        "ix_source_system_sync_schedule_enabled_next_run": (
            "is_enabled",
            "next_run_at",
        ),
        "ix_source_system_sync_run_source_system_created_at": (
            "source_system_id",
            "created_at",
        ),
        "ix_source_system_sync_run_status": ("status",),
        "ix_sync_run_status_lease": ("status", "lease_expires_at"),
        "ix_sync_source_queue": ("source_system_id", "status", "id"),
        "ix_sync_queued_equivalence": ("source_system_id", "coalescing_digest", "id"),
        "ix_source_system_sync_run_created_at": ("created_at",),
    }
