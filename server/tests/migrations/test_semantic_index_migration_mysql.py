"""Exercise the semantic-index revision on an isolated PostgreSQL test database."""

from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.dialects import postgresql

from app.core.database.session import engine

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test; run sequentially",
)


def test_current_schema_preserves_optional_vector_scope(migration_catalogue) -> None:
    engine, config = migration_catalogue
    command.upgrade(config, "head")
    marker = f"migration/{uuid4().hex}"
    try:
        # Optional scope metadata remains unset until a record is indexed.
        with engine.begin() as db:
            db.execute(
                text(
                    "INSERT INTO semantic_index_record "
                    "(entity_type, entity_id, embedding_type, model_id, model_revision, "
                    "embedding_dimensions, content_hash, embedded_text, source_updated_at, "
                    "status, created_at, updated_at) VALUES "
                    "('data_product', 2147483647, 'core', :marker, 'v1', 8, :hash, "
                    "'Preserved metadata', CURRENT_TIMESTAMP(6), 'pending', CURRENT_TIMESTAMP(6), CURRENT_TIMESTAMP(6))"
                ),
                {"marker": marker, "hash": "a" * 64},
            )
        command.upgrade(config, "head")
        with engine.connect() as db:
            row = db.execute(
                text(
                    "SELECT embedded_text, vector_collection, preprocessing_version "
                    "FROM semantic_index_record WHERE model_id = :marker"
                ),
                {"marker": marker},
            ).one()
            assert tuple(row) == ("Preserved metadata", None, None)
        columns = {
            column["name"]: column
            for column in inspect(engine).get_columns("semantic_index_record")
        }
        assert columns["vector_collection"]["nullable"]
        assert columns["preprocessing_version"]["nullable"]
    finally:
        command.upgrade(config, "head")
        with engine.begin() as db:
            db.execute(
                text("DELETE FROM semantic_index_record WHERE model_id = :marker"),
                {"marker": marker},
            )


def test_current_semantic_schema_matches_deployed_contract(migration_catalogue) -> None:
    engine, config = migration_catalogue
    command.upgrade(config, "head")
    tables = (
        "semantic_model_registry",
        "semantic_index_record",
        "semantic_index_job",
    )
    try:
        # Inspect deployed tables without dropping shared catalogue or receipt history.
        inspector = inspect(engine)
        assert set(tables).issubset(inspector.get_table_names())

        record_columns = {
            column["name"]: column
            for column in inspector.get_columns("semantic_index_record")
        }
        assert not record_columns["entity_id"]["nullable"]
        assert record_columns["embedded_text"]["type"].__class__.__name__ == "TEXT"
        assert record_columns["indexed_at"]["nullable"]
        assert not record_columns["created_at"]["nullable"]
        assert not record_columns["updated_at"]["nullable"]
        record_datetime = record_columns["source_updated_at"]["type"]
        record_status = record_columns["status"]["type"]
        assert isinstance(record_datetime, postgresql.TIMESTAMP)
        assert not record_datetime.timezone
        # PostgreSQL's implicit precision reflects as None; inspect the effective storage contract.
        with engine.connect() as connection:
            precisions = {
                (table, column): precision
                for table, column, precision in connection.execute(
                    text(
                        "SELECT table_name, column_name, datetime_precision "
                        "FROM information_schema.columns WHERE table_schema=current_schema() "
                        "AND (table_name, column_name) IN "
                        "(('semantic_index_record', 'source_updated_at'), "
                        "('semantic_index_job', 'available_at'))"
                    )
                )
            }
        assert precisions["semantic_index_record", "source_updated_at"] == 6
        assert isinstance(record_status, postgresql.ENUM)
        assert record_status.enums == [
            "pending",
            "indexed",
            "failed",
            "stale",
            "deleted",
        ]

        record_indexes = {
            index["name"]: tuple(index["column_names"])
            for index in inspector.get_indexes("semantic_index_record")
        }
        assert record_indexes["ix_semantic_index_record_model_revision"] == (
            "model_id",
            "model_revision",
        )
        assert record_indexes["ix_semantic_index_record_status"] == ("status",)
        record_uniques = {
            constraint["name"]: tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints("semantic_index_record")
        }
        assert record_uniques["uq_semantic_index_record_representation"] == (
            "entity_type",
            "entity_id",
            "embedding_type",
            "model_id",
            "model_revision",
        )
        assert {
            "ix_semantic_index_record_content_hash",
            "ix_semantic_index_record_vector_point_id",
        }.issubset(record_indexes)

        registry_columns = {
            column["name"]: column
            for column in inspector.get_columns("semantic_model_registry")
        }
        assert isinstance(
            registry_columns["configuration_json"]["type"], postgresql.JSONB
        )
        active_slot_computed = registry_columns["active_slot"].get("computed")
        assert active_slot_computed is not None
        assert active_slot_computed.get("persisted") is True
        registry_uniques = {
            constraint["name"]: tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints(
                "semantic_model_registry"
            )
        }
        assert registry_uniques["uq_semantic_model_registry_revision"] == (
            "model_id",
            "model_revision",
        )
        assert registry_uniques["uq_semantic_model_registry_active_slot"] == (
            "active_slot",
        )

        job_indexes = {
            index["name"]: tuple(index["column_names"])
            for index in inspector.get_indexes("semantic_index_job")
        }
        assert job_indexes["ix_semantic_index_job_claiming"] == (
            "status",
            "available_at",
            "priority",
            "created_at",
        )
        job_columns = {
            column["name"]: column
            for column in inspector.get_columns("semantic_index_job")
        }
        assert isinstance(
            job_columns["requested_embedding_types"]["type"], postgresql.JSONB
        )
        available_at_type = job_columns["available_at"]["type"]
        job_reason_type = job_columns["reason"]["type"]
        assert isinstance(available_at_type, postgresql.TIMESTAMP)
        assert not available_at_type.timezone
        assert precisions["semantic_index_job", "available_at"] == 6
        assert isinstance(job_reason_type, postgresql.ENUM)
        assert job_reason_type.enums == [
            "entity_created",
            "entity_updated",
            "relationship_changed",
            "manual_reindex",
            "model_changed",
            "delete_entity",
        ]
        assert {
            "ix_semantic_index_job_entity",
            "ix_semantic_index_job_correlation_id",
            "ix_semantic_index_job_claimed_by",
        }.issubset(job_indexes)
    finally:
        command.upgrade(config, "head")
