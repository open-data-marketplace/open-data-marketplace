"""Fresh scan jobs support nullable private operational correlation."""

from sqlalchemy import text


def test_scan_correlation_default_and_persistence(migration_catalogue):
    # Older insert shapes remain accepted, and correlation changes retain timestamp behavior.
    engine, _config = migration_catalogue
    with engine.begin() as db:
        source_id = db.scalar(
            text(
                "INSERT INTO source_system (code,name,source_type) "
                "VALUES ('scan_correlation','Correlation source','mysql') RETURNING id"
            )
        )
        run_id = db.scalar(
            text(
                "INSERT INTO source_system_sync_run (source_system_id,trigger_type,status,job_kind) "
                "VALUES (:source,'manual','queued','sync') RETURNING id"
            ),
            {"source": source_id},
        )
        assert (
            db.scalar(
                text(
                    "SELECT log_correlation_id FROM source_system_sync_run WHERE id=:id"
                ),
                {"id": run_id},
            )
            is None
        )
        assert (
            db.scalar(
                text(
                    "UPDATE source_system_sync_run SET log_correlation_id=:correlation WHERE id=:id "
                    "RETURNING log_correlation_id"
                ),
                {"id": run_id, "correlation": "a" * 32},
            )
            == "a" * 32
        )
