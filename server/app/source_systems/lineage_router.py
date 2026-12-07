"""Source-wide lineage settings follow branch-scoped Source System operation rights."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.assets.history_service import finalize_history_unit
from app.audit.service import set_audit_actor
from app.connectors.lineage import (
    LineageCapability,
)
from app.core.dependencies import CurrentUser, DatabaseSession
from app.source_systems.connection_service import _load
from app.source_systems.lineage_schemas import (
    LineageOutcome,
    SourceLineageRead,
    SourceLineageSettings,
)
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.operations_service import _commit, read_operable_source_system

router = APIRouter(tags=["Source lineage collection"])


def capability(source_type: str) -> LineageCapability:
    # Capability discovery describes the supported adapter surface, not guessed remote endpoints.
    from app.connectors import create_default_registry

    return create_default_registry().lineage_capability(source_type)


@router.get(
    "/source-systems/lineage-capabilities/{source_type}",
    response_model=LineageCapability,
)
def lineage_capability(source_type: str, user: CurrentUser) -> LineageCapability:
    # Public connector metadata carries no source configuration or provider credentials.
    return capability(source_type)


@router.get(
    "/source-systems/{system_id}/lineage-settings", response_model=SourceLineageRead
)
def read_settings(
    system_id: int, db: DatabaseSession, user: CurrentUser
) -> SourceLineageRead:
    # Read lineage settings only for Sources the caller can operate.
    source = read_operable_source_system(system_id, db, user)
    settings = SourceLineageSettings.model_validate(
        {
            **(source.lineage_configuration or {}),
            "import_lineage": bool(source.import_lineage),
        }
    )
    # Native connector support remains distinct from an explicitly selected test-file provider.
    cap = capability(source.source_type)
    latest = db.scalar(
        select(SourceSystemSyncRun)
        .where(
            SourceSystemSyncRun.source_system_id == system_id,
            SourceSystemSyncRun.lineage_result.is_not(None),
            SourceSystemSyncRun.job_kind == "sync",
        )
        .order_by(SourceSystemSyncRun.id.desc())
        .limit(1)
    )
    return SourceLineageRead(
        **settings.model_dump(),
        capability=cap,
        last_outcome=LineageOutcome.model_validate(latest.lineage_result)
        if latest
        else None,
    )


@router.put(
    "/source-systems/{system_id}/lineage-settings", response_model=SourceLineageRead
)
def write_settings(
    system_id: int, data: SourceLineageSettings, db: DatabaseSession, user: CurrentUser
) -> SourceLineageRead:
    # Queueing takes the same Source lock before pinning lineage settings.
    source, _ = _load(system_id, db, user, for_update=True, for_scan=True)
    if (
        data.fixture is not None
        and not capability(source.source_type).fixture_available
    ):
        raise HTTPException(
            422, "This connector does not support an associated lineage file provider"
        )
    if (
        db.scalar(
            select(SourceSystemSyncRun.id)
            .where(
                SourceSystemSyncRun.source_system_id == system_id,
                SourceSystemSyncRun.status.in_(("queued", "running")),
            )
            .limit(1)
        )
        is not None
    ):
        raise HTTPException(
            409, "Finish active source jobs before changing lineage settings"
        )

    # Lineage is Source-wide; Filter Group edits follow their own independent locking rules.
    from app.source_systems.lineage_service import configure_lineage

    set_audit_actor(db, user)
    configure_lineage(db, source, data)
    finalize_history_unit(db)
    _commit(db)
    return read_settings(system_id, db, user)
