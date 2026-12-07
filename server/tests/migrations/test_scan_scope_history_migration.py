"""Retained scope receipts evolve independently of existing scan results."""

from alembic import command
from sqlalchemy import inspect, text


def test_scope_history_storage_and_model_alignment(migration_catalogue):
    # Scope receipts use database timestamps and follow their parent run on deletion.
    engine, config = migration_catalogue
    with engine.begin() as db:
        source = db.scalar(
            text(
                "INSERT INTO source_system(code,name,source_type) VALUES ('scope_history','Scope history','mysql') RETURNING id"
            )
        )
        run = db.scalar(
            text(
                "INSERT INTO source_system_sync_run(source_system_id,trigger_type,status) VALUES (:source,'manual','succeeded') RETURNING id"
            ),
            {"source": source},
        )
    command.check(config)
    with engine.begin() as db:
        assert db.scalar(text("SELECT count(*) FROM source_scan_scope_history")) == 0
        columns = inspect(db).get_columns("source_scan_scope_history")
        assert [column["name"] for column in columns][-2:] == [
            "created_at",
            "updated_at",
        ]
        row = db.execute(
            text(
                "INSERT INTO source_scan_scope_history(run_id,scope_id,kind,name,started_at) VALUES (:run,'mysql://fixture/db','database','db',clock_timestamp()) RETURNING id,created_at,updated_at"
            ),
            {"run": run},
        ).one()
        db.execute(text("SELECT pg_sleep(0.002)"))
        updated = db.scalar(
            text(
                "UPDATE source_scan_scope_history SET observed=1 WHERE id=:id RETURNING updated_at"
            ),
            {"id": row.id},
        )
        assert updated > row.updated_at
        db.execute(
            text("DELETE FROM source_system_sync_run WHERE id=:run"), {"run": run}
        )
        assert db.scalar(text("SELECT count(*) FROM source_scan_scope_history")) == 0
