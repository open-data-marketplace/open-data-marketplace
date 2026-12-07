from datetime import UTC, datetime

import pytest
from sqlalchemy import CheckConstraint, Enum, Text, UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import ColumnDefault, Computed, DefaultClause

from app.core.database.model_registry import __all__ as registered_models
from app.semantic_index.model import (
    EmbeddingTypesJSON,
    NonSecretConfigurationJSON,
    SemanticEmbeddingType,
    SemanticEntityType,
    SemanticIndexJob,
    SemanticIndexJobReason,
    SemanticIndexJobStatus,
    SemanticIndexRecord,
    SemanticIndexRecordStatus,
    SemanticModelRegistry,
    SHA256Hash,
)

MODELS = (SemanticModelRegistry, SemanticIndexRecord, SemanticIndexJob)


def test_semantic_models_are_discovered_and_use_shared_timestamps() -> None:
    assert {model.__name__ for model in MODELS}.issubset(registered_models)
    for model in MODELS:
        table = model.__table__
        assert list(table.columns.keys())[-2:] == ["created_at", "updated_at"]
        assert not table.c.created_at.nullable
        assert not table.c.updated_at.nullable
        timestamp = model()
        assert timestamp.created_at == timestamp.updated_at


def test_enum_columns_persist_lowercase_values() -> None:
    expected = {
        SemanticIndexRecord.__table__.c.entity_type: [
            "data_product",
            "business_term",
            "use_case",
            "data_issue",
        ],
        SemanticIndexRecord.__table__.c.embedding_type: ["core", "context"],
        SemanticIndexRecord.__table__.c.status: [
            "pending",
            "indexed",
            "failed",
            "stale",
            "deleted",
        ],
        SemanticIndexJob.__table__.c.status: [
            "pending",
            "processing",
            "completed",
            "failed",
            "superseded",
            "cancelled",
        ],
        SemanticIndexJob.__table__.c.reason: [
            "entity_created",
            "entity_updated",
            "relationship_changed",
            "manual_reindex",
            "model_changed",
            "delete_entity",
        ],
        SemanticModelRegistry.__table__.c.distance_metric: ["cosine"],
    }
    for column, values in expected.items():
        assert isinstance(column.type, Enum)
        assert column.type.enums == values
        assert column.type.validate_strings


def test_semantic_record_has_required_shape_and_constraints() -> None:
    table = SemanticIndexRecord.__table__
    for name in (
        "entity_type",
        "entity_id",
        "embedding_type",
        "model_id",
        "model_revision",
        "embedding_dimensions",
        "content_hash",
        "embedded_text",
        "source_updated_at",
        "status",
    ):
        assert not table.c[name].nullable
    assert table.c.indexed_at.nullable
    assert table.c.vector_store.nullable
    assert table.c.vector_point_id.nullable
    assert isinstance(table.c.embedded_text.type, Text)
    assert isinstance(table.c.error_message.type, Text)
    assert any(
        isinstance(constraint, UniqueConstraint)
        and constraint.name == "uq_semantic_index_record_representation"
        and tuple(column.name for column in constraint.columns)
        == (
            "entity_type",
            "entity_id",
            "embedding_type",
            "model_id",
            "model_revision",
        )
        for constraint in table.constraints
    )
    check_names = {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert check_names == {
        "ck_semantic_index_record_dimensions_positive",
        "ck_semantic_index_record_hash_length",
        "ck_semantic_index_record_indexed_has_vector",
    }
    indexes = {
        index.name: tuple(column.name for column in index.columns)
        for index in table.indexes
    }
    assert indexes == {
        "ix_semantic_index_record_status": ("status",),
        "ix_semantic_index_record_model_revision": ("model_id", "model_revision"),
        "ix_semantic_index_record_content_hash": ("content_hash",),
        "ix_semantic_index_record_vector_point_id": ("vector_point_id",),
    }


def test_job_constraints_and_priority_order_are_explicit() -> None:
    table = SemanticIndexJob.__table__
    for name in ("priority", "attempt_count"):
        column_default = table.c[name].default
        server_default = table.c[name].server_default
        assert isinstance(column_default, ColumnDefault)
        assert isinstance(server_default, DefaultClause)
        assert column_default.arg == 0
        assert server_default.arg == "0"
    checks = {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert checks == {
        "ck_semantic_index_job_attempt_nonnegative",
        "ck_semantic_index_job_max_attempts_positive",
    }
    indexes = {
        index.name: tuple(column.name for column in index.columns)
        for index in table.indexes
    }
    assert indexes == {
        "ix_semantic_index_job_claiming": (
            "status",
            "available_at",
            "priority",
            "created_at",
        ),
        "ix_semantic_index_job_entity": ("entity_type", "entity_id"),
        "ix_semantic_index_job_correlation_id": ("correlation_id",),
        "ix_semantic_index_job_claimed_by": ("claimed_by",),
    }


def test_requested_embedding_types_are_validated_as_a_json_array() -> None:
    column_type = SemanticIndexJob.__table__.c.requested_embedding_types.type
    assert isinstance(column_type, EmbeddingTypesJSON)
    assert column_type.process_bind_param(
        [SemanticEmbeddingType.CORE, SemanticEmbeddingType.CONTEXT],
        postgresql.dialect(),
    ) == ["core", "context"]
    assert column_type.process_result_value(["core"], postgresql.dialect()) == [
        SemanticEmbeddingType.CORE
    ]
    for invalid in ([], ["schema"], ["core", "core"]):
        with pytest.raises(ValueError):
            column_type.process_bind_param(invalid, postgresql.dialect())


def test_content_hash_requires_lowercase_sha256_hex() -> None:
    column_type = SemanticIndexRecord.__table__.c.content_hash.type
    assert isinstance(column_type, SHA256Hash)
    assert column_type.process_bind_param("a" * 64, postgresql.dialect()) == "a" * 64
    for invalid in ("A" * 64, "g" * 64, "short"):
        with pytest.raises(ValueError):
            column_type.process_bind_param(invalid, postgresql.dialect())


def test_model_configuration_rejects_secret_fields_but_allows_tokenizer_metadata() -> (
    None
):
    column_type = SemanticModelRegistry.__table__.c.configuration_json.type
    assert isinstance(column_type, NonSecretConfigurationJSON)
    assert column_type.process_bind_param(
        {"tokenizer_configuration_version": "v1"}, postgresql.dialect()
    ) == {"tokenizer_configuration_version": "v1"}
    for configuration in (
        {"access_token": "not-stored"},
        {"nested": {"apiKey": "not-stored"}},
    ):
        with pytest.raises(ValueError):
            column_type.process_bind_param(configuration, postgresql.dialect())


def test_record_lifecycle_requires_external_vector_identifiers() -> None:
    record = SemanticIndexRecord(
        entity_type=SemanticEntityType.DATA_PRODUCT,
        entity_id=42,
        embedding_type=SemanticEmbeddingType.CORE,
        model_id="example/model",
        model_revision="pinned-revision",
        embedding_dimensions=768,
        content_hash="0" * 64,
        embedded_text="normalized representation",
        source_updated_at=datetime(2026, 1, 1),
        status=SemanticIndexRecordStatus.PENDING,
    )
    with pytest.raises(ValueError):
        record.mark_indexed(vector_store="", vector_point_id="point")
    indexed_at = datetime(2026, 1, 2, tzinfo=UTC)
    record.mark_indexed(
        vector_store="qdrant", vector_point_id="point", indexed_at=indexed_at
    )
    assert record.status == SemanticIndexRecordStatus.INDEXED
    assert record.indexed_at == indexed_at.replace(tzinfo=None)
    record.mark_stale()
    assert record.status == SemanticIndexRecordStatus.STALE
    assert record.vector_point_id == "point"
    record.mark_deleted()
    with pytest.raises(ValueError):
        record.mark_pending()


def test_job_lifecycle_retries_and_stops_at_maximum_attempts() -> None:
    job = SemanticIndexJob(
        entity_type=SemanticEntityType.USE_CASE,
        entity_id=7,
        requested_embedding_types=[SemanticEmbeddingType.CORE],
        reason=SemanticIndexJobReason.MANUAL_REINDEX,
        status=SemanticIndexJobStatus.PENDING,
        priority=0,
        attempt_count=0,
        max_attempts=2,
        available_at=datetime(2026, 1, 1),
    )
    claimed_at = datetime(2026, 1, 2, tzinfo=UTC)
    job.claim(worker_id="worker-1", claimed_at=claimed_at)
    assert job.status == SemanticIndexJobStatus.PROCESSING
    assert job.attempt_count == 1
    assert job.started_at == claimed_at.replace(tzinfo=None)
    assert job.reschedule(
        available_at=datetime(2026, 1, 3), sanitized_error="retryable"
    )
    assert job.status == SemanticIndexJobStatus.PENDING
    assert job.claimed_by is None
    job.claim(worker_id="worker-2", claimed_at=datetime(2026, 1, 3))
    assert not job.reschedule(
        available_at=datetime(2026, 1, 4), sanitized_error="terminal"
    )
    assert job.status == SemanticIndexJobStatus.FAILED


def test_registry_has_postgresql_compatible_active_slot_constraint() -> None:
    table = SemanticModelRegistry.__table__
    assert isinstance(table.c.active_slot.computed, Computed)
    assert (
        "CASE WHEN is_active IS TRUE THEN 1 ELSE NULL END"
        in table.c.active_slot.computed.sqltext.text
    )
    assert any(
        isinstance(constraint, UniqueConstraint)
        and constraint.name == "uq_semantic_model_registry_active_slot"
        and tuple(column.name for column in constraint.columns) == ("active_slot",)
        for constraint in table.constraints
    )
    assert isinstance(table.c.configuration_json.default, ColumnDefault)
    assert table.c.configuration_json.default.is_callable
