"""Finalization receipts survive crashes and cannot be silently discarded by downgrade."""

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.core.database.session import engine
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.unity_catalog.sync.staging_model import (
    StagedDiscovery,
    StagedFinalizationReceipt,
)

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


def test_finalization_schema_guard_and_timestamp(migration_catalogue):
    # Migration fixtures own a disposable schema; the retained benchmark catalogue is never touched.
    isolated, config = migration_catalogue
    command.check(config)
    with Session(isolated) as db:
        source = SourceSystem(
            code="finalization_fixture",
            name="Finalization fixture",
            source_type="unity_catalog",
        )
        db.add(source)
        db.flush()
        run = SourceSystemSyncRun(source_system_id=source.id, trigger_type="manual")
        db.add(run)
        db.flush()
        state = StagedDiscovery(
            run_id=run.id, source_id=source.id, input_hash="0" * 64, scope={}
        )
        db.add(state)
        db.flush()
        row = StagedFinalizationReceipt(
            run_id=run.id,
            epoch=1,
            stage="missing",
            key="1",
            payload={"transitions": 1},
            done=True,
        )
        db.add(row)
        db.commit()
        identifier, timestamp = row.id, row.updated_at
    columns = inspect(isolated).get_columns("source_staged_finalization_receipt")
    assert [c["name"] for c in columns][-2:] == ["created_at", "updated_at"]
    assert all(not c["nullable"] and c["default"] for c in columns[-2:])
    with isolated.begin() as connection:
        changed = connection.scalar(
            text(
                "UPDATE source_staged_finalization_receipt SET payload='{}'::jsonb WHERE id=:id RETURNING updated_at"
            ),
            {"id": identifier},
        )
        assert changed > timestamp
    with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
        command.downgrade(config, "base")
    with isolated.begin() as connection:
        connection.execute(text("DELETE FROM source_staged_finalization_receipt"))
        connection.execute(
            text(
                "UPDATE source_staged_discovery SET finalization=CAST(:payload AS jsonb)"
            ),
            {"payload": '{"version":1}'},
        )
    with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
        command.downgrade(config, "base")
    with isolated.begin() as connection:
        connection.execute(
            text("UPDATE source_staged_discovery SET finalization='{}'::jsonb")
        )
    command.check(config)
