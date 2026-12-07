"""Scan-request identity survives failed migration reversal in an isolated schema."""

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystem


def test_request_evidence_guards_downgrade(migration_catalogue):
    # Rollback cannot erase the identity used to resolve an uncertain acceptance acknowledgement.
    engine, config = migration_catalogue
    with Session(engine) as db:
        source = SourceSystem(
            code="migration_queue", name="Migration queue", source_type="mysql"
        )
        db.add(source)
        db.flush()
        run = enqueue_source_sync(source, db, request_key="retained-request")
        db.commit()
        identifier = run.id
    with pytest.raises(RuntimeError, match="contains business data"):
        command.downgrade(config, "base")
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT version_num FROM alembic_version"))
            == ScriptDirectory.from_config(config).get_current_head()
        )
        assert (
            db.scalar(
                text("SELECT request_key FROM source_system_sync_run WHERE id=:id"),
                {"id": identifier},
            )
            == "retained-request"
        )
        # A retry still resolves to the same run through the retained submission.
        assert (
            db.scalar(
                text("SELECT count(*) FROM source_scan_submission WHERE run_id=:id"),
                {"id": identifier},
            )
            == 1
        )
