"""The scope access path is additive, model-aligned and safely reversible."""

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.unity_catalog.sync.staging_model import StagedDiscovery, StagedPopulation


def test_scope_lookup_roundtrip_preserves_existing_tables(migration_catalogue):
    # Every DDL/data operation belongs to a disposable schema, never the retained rehearsal inventory.
    isolated, config = migration_catalogue
    command.check(config)
    with Session(isolated) as db:
        source = SourceSystem(
            code="scope_index_fixture", name="Scope index", source_type="unity_catalog"
        )
        db.add(source)
        db.flush()
        run = SourceSystemSyncRun(source_system_id=source.id, trigger_type="manual")
        db.add(run)
        db.flush()
        db.add(
            StagedDiscovery(
                run_id=run.id, source_id=source.id, input_hash="0" * 64, scope={}
            )
        )
        db.flush()
        # Retained incomplete evidence and a long Unicode name must survive index removal and recreation.
        population = StagedPopulation(
            run_id=run.id,
            epoch=1,
            key="a" * 64,
            operation="tables",
            locator="unity_catalog://fixture/" + "顧客" * 1000,
            kinds=["table"],
            status="pending",
        )
        db.add(population)
        db.commit()
        identifier, locator = population.id, population.locator
    query = text(
        "SELECT indexname FROM pg_indexes WHERE schemaname=current_schema() AND indexname='ix_staged_population_locator_lookup'"
    )
    with isolated.connect() as db:
        assert db.scalar(query)
    with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
        command.downgrade(config, "base")
    command.check(config)
    with isolated.connect() as db:
        assert db.scalar(query)
        assert (
            db.scalar(
                text("SELECT locator FROM source_staged_population WHERE id=:id"),
                {"id": identifier},
            )
            == locator
        )
