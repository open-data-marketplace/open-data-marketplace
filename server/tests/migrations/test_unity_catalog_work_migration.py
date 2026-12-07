"""Catalog scheduling is additive to retained phase 2A–2D evidence."""

import pytest
from alembic import command
from sqlalchemy import text


def test_catalog_work_roundtrip_and_retention_guard(migration_catalogue):
    # All DDL is confined to the owned PostgreSQL fixture, preserving the user's populated benchmark.
    isolated, config = migration_catalogue
    command.check(config)
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
    with isolated.begin() as db:
        source = db.scalar(
            text(
                "INSERT INTO source_system(code,name,source_type) VALUES ('catalog-work','Catalog work','unity_catalog') RETURNING id"
            )
        )
        run = db.scalar(
            text(
                "INSERT INTO source_system_sync_run(source_system_id,trigger_type) VALUES (:source,'manual') RETURNING id"
            ),
            {"source": source},
        )
        db.execute(
            text(
                "INSERT INTO source_staged_discovery(run_id,source_id,input_hash,scope,dispatch) VALUES (:run,:source,:hash,'{}',jsonb_build_object('enabled',true))"
            ),
            {"run": run, "source": source, "hash": "a" * 64},
        )
    with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
        command.downgrade(config, "base")
    with isolated.connect() as db:
        assert (
            db.scalar(
                text("SELECT count(*) FROM source_staged_discovery WHERE run_id=:run"),
                {"run": run},
            )
            == 1
        )
