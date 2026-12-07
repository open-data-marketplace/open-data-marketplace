"""Logged staging, timestamps, model alignment and guarded reversal on owned PostgreSQL schemas."""

from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.audit.context import AuditContext, bind_audit_context
from app.core.database.session import engine
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.unity_catalog.sync.staging_model import StagedDiscovery, StagedPopulation

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


def test_logged_staging_alignment_timestamps_and_safe_downgrade(migration_catalogue):
    # The fixture owns the entire schema; no benchmark or development database is migrated or reset.
    isolated, config = migration_catalogue
    command.check(config)
    tables = {
        "source_staged_discovery",
        "source_staged_population",
        "source_staged_page",
        "source_staged_observation",
        "source_staged_conflict",
        "source_staged_change",
        # This test checks the current head, including the later finalization and catalog-work phases.
        "source_staged_finalization_receipt",
        "source_staged_catalog_work",
    }
    with isolated.connect() as connection:
        persistence = dict(
            connection.execute(
                text(
                    "SELECT c.relname,c.relpersistence FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=current_schema() AND c.relname LIKE 'source_staged_%' AND c.relkind='r'"
                )
            ).all()
        )
        assert set(persistence) == tables
        assert set(persistence.values()) == {"p"}
    for table in tables:
        columns = inspect(isolated).get_columns(table)
        if table != "source_staged_discovery":
            # Additive columns on existing PostgreSQL tables do not justify a physical table rewrite for column order.
            assert [column["name"] for column in columns][-2:] == [
                "created_at",
                "updated_at",
            ]
        timestamps = [
            column
            for column in columns
            if column["name"] in {"created_at", "updated_at"}
        ]
        assert len(timestamps) == 2
        assert all(
            not column["nullable"] and column["default"] for column in timestamps
        )
    with Session(isolated, expire_on_commit=False) as db:
        bind_audit_context(db, AuditContext.for_system("internal-maintenance"))
        source = SourceSystem(
            code="stage_" + uuid4().hex[:12],
            name=uuid4().hex,
            source_type="unity_catalog",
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
        pop = StagedPopulation(
            run_id=run.id,
            epoch=1,
            key="0" * 64,
            operation="catalogs",
            kinds=["catalog"],
        )
        db.add(pop)
        db.commit()
        identifier = pop.id
        before = pop.updated_at
    with isolated.begin() as connection:
        updated = connection.scalar(
            text(
                "UPDATE source_staged_population SET status='complete' WHERE id=:id RETURNING updated_at"
            ),
            {"id": identifier},
        )
        assert updated > before
    with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
        command.downgrade(config, "base")
    assert tables.issubset(set(inspect(isolated).get_table_names()))
    command.check(config)
