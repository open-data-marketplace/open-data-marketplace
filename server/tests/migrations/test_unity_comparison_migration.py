"""Comparison evidence is logged, timestamped, model-aligned and protected against accidental reversal."""

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.core.database.session import engine
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.unity_catalog.sync.staging_model import StagedChange, StagedDiscovery

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


def test_comparison_schema_roundtrip_and_retained_work_guard(migration_catalogue):
    # All DDL/data changes belong to this fixture's disposable schema, never the benchmark or development catalogue.
    isolated, config = migration_catalogue
    command.check(config)
    with Session(isolated, expire_on_commit=False) as db:
        source = SourceSystem(
            code="comparison_fixture",
            name="Comparison fixture",
            source_type="unity_catalog",
        )
        db.add(source)
        db.flush()
        run = SourceSystemSyncRun(source_system_id=source.id, trigger_type="manual")
        db.add(run)
        db.flush()
        state = StagedDiscovery(
            run_id=run.id,
            source_id=source.id,
            input_hash="0" * 64,
            scope={},
            comparison={"mode": "verify", "version": 1},
        )
        db.add(state)
        db.commit()
        identifier = run.id
    with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
        command.downgrade(config, "base")
    command.check(config)
    with Session(isolated) as db:
        state = db.get_one(StagedDiscovery, identifier)
        state.comparison = {"mode": "off"}
        row = StagedChange(
            run_id=identifier,
            epoch=1,
            key="a:retained",
            matched_asset_id=42,
            locator="unity_catalog://fixture/catalog",
            category="potentially_missing",
            reason="complete_population_absence",
            fingerprint_version=1,
            facts={},
            target_state={},
        )
        db.add(row)
        db.commit()
        row_id, timestamp = row.id, row.updated_at
    columns = inspect(isolated).get_columns("source_staged_change")
    assert [c["name"] for c in columns][-2:] == ["created_at", "updated_at"]
    assert all(not c["nullable"] and c["default"] for c in columns[-2:])
    with isolated.begin() as connection:
        assert (
            connection.scalar(
                text(
                    "SELECT relpersistence FROM pg_class WHERE oid='source_staged_change'::regclass"
                )
            )
            == "p"
        )
        changed = connection.scalar(
            text(
                "UPDATE source_staged_change SET reason='still_provisional' WHERE id=:id RETURNING updated_at"
            ),
            {"id": row_id},
        )
        assert changed > timestamp
    with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
        command.downgrade(config, "base")
    command.check(config)
    command.check(config)
