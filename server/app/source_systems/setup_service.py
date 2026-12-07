"""Resume source setup without leaving old jobs able to apply obsolete configuration."""

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.assets.history_service import finalize_history_unit
from app.audit.service import set_audit_actor
from app.source_systems.connection_service import _load, upsert_source_connection
from app.source_systems.execution_lease import database_now
from app.source_systems.execution_lock import source_execution_lock
from app.source_systems.lineage_schemas import SourceLineageSettings
from app.source_systems.lineage_service import configure_lineage
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.operations_service import set_schedule
from app.source_systems.progress import record_activity
from app.source_systems.schemas import (
    SourceSystemConnectionCreate,
    SourceSystemRead,
    SourceSystemSyncScheduleCreate,
    SourceSystemUpdate,
)
from app.source_systems.service import (
    apply_source_default_assignments,
    update_source_system,
)
from app.users.model import User


class SourceSetupSave(BaseModel):
    """Reuse existing field and credential contracts for the complete setup save."""

    model_config = ConfigDict(extra="forbid")
    source: SourceSystemUpdate
    connection: SourceSystemConnectionCreate | None = None
    schedule: SourceSystemSyncScheduleCreate | None = None
    lineage: SourceLineageSettings | None = None


def cancel_source_jobs(db: Session, source: SourceSystem) -> int:
    """Caller holds the source row; fence old writers before changing any configuration."""
    source.execution_generation += 1
    now = database_now(db)
    runs = list(
        db.scalars(
            select(SourceSystemSyncRun)
            .where(
                SourceSystemSyncRun.source_system_id == source.id,
                SourceSystemSyncRun.status.in_(("queued", "running")),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    for run in runs:
        # Already committed Assets/history survive; stale workers cannot write or reconcile afterward.
        from app.unity_catalog.sync.concurrency import revoke_children

        revoke_children(db, run.id)
        run.status = "cancelled"
        run.inventory_complete = False
        run.lease_token = run.lease_expires_at = None
        run.completed_at = run.heartbeat_at = now
        from app.source_systems.scan_history import (
            add_diagnostic,
            ensure_scan_operation,
        )

        add_diagnostic(
            db, ensure_scan_operation(db, run), "execution", "warning", "setup_changed"
        )
        run.error_code = "setup_changed"
        run.error_message = "Source job cancelled to resume source configuration"
        from app.external_applications.scan_service import finish_receipt

        finish_receipt(db, run)
        record_activity(
            run,
            "cancelled",
            "Cancelled to resume source configuration.",
            level="warning",
        )
    db.flush()
    return len(runs)


def save_setup(
    system_id: int, data: SourceSetupSave, db: Session, actor: User
) -> SourceSystemRead:
    """Cancellation and all configuration changes succeed or roll back as one authorized operation."""
    set_audit_actor(db, actor)
    try:
        source, _ = _load(system_id, db, actor, for_update=True)
        previous_domain_id = source.data_domain_id
        cancel_source_jobs(db, source)
        result = update_source_system(system_id, data.source, db, actor, commit=False)
        if data.connection is not None:
            upsert_source_connection(
                system_id, data.connection, db, actor, commit=False
            )
        if data.schedule is not None:
            set_schedule(system_id, data.schedule, db, actor, commit=False)
        if data.lineage is not None:
            configure_lineage(db, source, data.lineage)
        if source.data_domain_id != previous_domain_id:
            with source_execution_lock(db, system_id):
                apply_source_default_assignments(db, source)
                finalize_history_unit(db)
                db.commit()
        else:
            finalize_history_unit(db)
            db.commit()
        return result
    except HTTPException:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(503, "Source setup could not be saved") from None
