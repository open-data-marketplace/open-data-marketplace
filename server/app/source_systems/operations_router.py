"""Administrator-only connection, queue, history and schedule routes."""

import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.assets.model import AssetStatus
from app.connectors.models import ConnectionTestResult, DiscoveryScope
from app.core.database.session import SessionLocal
from app.core.dependencies import SESSION_COOKIE, CurrentUser, DatabaseSession
from app.core.security import read_session_claims
from app.source_systems import (
    browser_service,
    connection_service,
    operations_service,
    progress,
)
from app.source_systems.browser_schemas import (
    SourceAssetPage,
    SourceContainerRead,
    SourceRelationshipPage,
    TechnicalAssetCode,
)
from app.source_systems.model import SourceSystemSyncStatus
from app.source_systems.progress import ScanProgressRead
from app.source_systems.schemas import (
    ScanSubmissionPage,
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
    SourceSystemConnectionUpdate,
    SourceSystemPasswordReplace,
    SourceSystemRead,
    SourceSystemSyncRunPageResponse,
    SourceSystemSyncRunRead,
    SourceSystemSyncScheduleCreate,
    SourceSystemSyncScheduleRead,
)
from app.source_systems.setup_service import SourceSetupSave, save_setup
from app.unity_catalog.reconciliation import (
    UnityReconciliationRead,
    read_reconciliation,
)
from app.unity_catalog.reconciliation_decisions import (
    ReconciliationDecision,
    ReconciliationImpact,
    decide_reconciliation,
    preview_reconciliation,
)
from app.unity_catalog.sync.scope_progress import (
    ScanScopeProgressPage,
    ScopeStatus,
    read_scopes,
)
from app.users.model import User

router = APIRouter(
    prefix="/source-systems/{system_id}", tags=["Source system operations"]
)


@router.put("/setup", response_model=SourceSystemRead)
def save_source_setup(
    system_id: int,
    data: SourceSetupSave,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SourceSystemRead:
    """Explicit setup saves revoke obsolete jobs and commit the complete configuration together."""
    return save_setup(system_id, data, db, current_user)


@router.post("/sync-runs/{run_id}/cancel", response_model=ScanProgressRead)
def cancel_scan(
    system_id: int, run_id: int, db: DatabaseSession, current_user: CurrentUser
) -> ScanProgressRead:
    # Only a currently authorized administrator can revoke parent and catalog attempts.
    return progress.cancel_scan(system_id, run_id, db, current_user)


@router.get("/sync-runs/{run_id}/progress", response_model=ScanProgressRead)
def read_progress(
    system_id: int, run_id: int, db: DatabaseSession, current_user: CurrentUser
) -> ScanProgressRead:
    """Replay the bounded, committed history without starting or claiming work."""
    return progress.read_progress(system_id, run_id, db, current_user)


@router.get(
    "/sync-runs/{run_id}/scopes",
    response_model=ScanScopeProgressPage,
)
def read_scan_scopes(
    system_id: int,
    run_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    scope_status: ScopeStatus | None = None,
    changes_only: bool = False,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> ScanScopeProgressPage:
    # Bounded scope snapshots keep large scans out of the one-second activity stream.
    return read_scopes(
        system_id,
        run_id,
        db,
        current_user,
        search=search,
        status=scope_status,
        changes_only=changes_only,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/sync-runs/{run_id}/events",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def stream_progress(
    system_id: int,
    run_id: int,
    request: Request,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> StreamingResponse:
    """Observe shared PostgreSQL state; short independent reads never hold a worker transaction."""
    user_id, session_version = current_user.id, current_user.session_version
    session_token = request.cookies.get(SESSION_COOKIE)
    initial = await run_in_threadpool(
        progress.read_progress, system_id, run_id, db, current_user
    )
    # Release the authentication/read transaction before the potentially long-lived stream.
    await run_in_threadpool(db.rollback)

    def snapshot() -> ScanProgressRead:
        # Current ownership, enabled state and session revocation apply to every observation.
        with SessionLocal() as session:
            if session_token is not None and read_session_claims(session_token) is None:
                raise HTTPException(401, "Not authenticated")
            actor = session.get(User, user_id)
            if (
                actor is None
                or actor.is_disabled
                or actor.session_version != session_version
            ):
                raise HTTPException(401, "Not authenticated")
            return progress.read_progress(system_id, run_id, session, actor)

    async def events():
        # Each connection starts with a snapshot; sequence-keyed activities are replay-safe.
        current, previous = initial, ""
        while not await request.is_disconnected():
            payload = current.model_dump_json()
            if payload != previous:
                yield f"id: {current.sequence}\nevent: progress\ndata: {payload}\n\n"
                previous = payload
            else:
                yield ": keepalive\n\n"
            if current.status not in progress.ACTIVE_STATUSES:
                return
            await asyncio.sleep(1)
            try:
                current = await run_in_threadpool(snapshot)
            except HTTPException:
                # End observation without leaking data after permissions/session access changes.
                yield "event: access_lost\ndata: {}\n\n"
                return

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get("/asset-containers", response_model=list[SourceContainerRead])
def list_source_containers(
    system_id: int, db: DatabaseSession, current_user: CurrentUser
) -> list[SourceContainerRead]:
    """Return top-level browse containers, never table/column payloads."""
    return browser_service.list_source_containers(system_id, db)


@router.get("/assets", response_model=SourceAssetPage)
def list_source_assets(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    asset_type_codes: Annotated[list[TechnicalAssetCode] | None, Query()] = None,
    container_id: Annotated[int | None, Query(gt=0)] = None,
    search: Annotated[str, Query(max_length=255)] = "",
    status: AssetStatus | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> SourceAssetPage:
    """Browse persisted Assets with grouped containment counts; no remote discovery."""
    return browser_service.list_source_assets(
        system_id,
        db,
        asset_type_codes=asset_type_codes,
        container_id=container_id,
        search=search,
        status=status,
        offset=offset,
        limit=limit,
    )


@router.get("/reconciliation", response_model=UnityReconciliationRead)
def read_unity_reconciliation(
    system_id: int, db: DatabaseSession, current_user: CurrentUser
) -> UnityReconciliationRead:
    """Read retained Unity reconciliation findings without starting a scan."""
    return read_reconciliation(db, system_id, current_user)


@router.get("/reconciliation/{asset_id}/impact")
def read_reconciliation_impact(
    system_id: int, asset_id: int, db: DatabaseSession, current_user: CurrentUser
) -> ReconciliationImpact:
    """Preview the exact Asset branch and current published Product impact."""
    return preview_reconciliation(db, current_user, system_id, asset_id)


@router.post("/reconciliation/{asset_id}/decision", status_code=204)
def record_reconciliation_decision(
    system_id: int,
    asset_id: int,
    data: ReconciliationDecision,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> None:
    """Commit an administrator's reviewed reconciliation decision."""
    decide_reconciliation(db, current_user, system_id, asset_id, data)


@router.get("/relationships", response_model=SourceRelationshipPage)
def list_source_relationships(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> SourceRelationshipPage:
    return browser_service.list_source_relationships(
        system_id,
        db,
        current_user,
        search=search,
        offset=offset,
        limit=limit,
    )


@router.get("/connection", response_model=SourceSystemConnectionRead)
def read_connection(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SourceSystemConnectionRead:
    """Read redacted connector settings for an authorized administrator."""
    return connection_service.read_source_connection(system_id, db, current_user)


@router.put("/connection", response_model=SourceSystemConnectionRead)
def set_connection(
    system_id: int,
    data: SourceSystemConnectionCreate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SourceSystemConnectionRead:
    """Set connector settings; omit password to preserve the existing credential."""
    return connection_service.upsert_source_connection(
        system_id, data, db, current_user
    )


@router.patch("/connection", response_model=SourceSystemConnectionRead)
def update_connection(
    system_id: int,
    data: SourceSystemConnectionUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SourceSystemConnectionRead:
    return connection_service.update_source_connection(
        system_id, data, db, current_user
    )


@router.delete("/connection", response_model=SourceSystemConnectionRead)
def disable_connection(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SourceSystemConnectionRead:
    """Disable the connection without deleting credentials or discovered Assets."""
    return connection_service.delete_or_disable_source_connection(
        system_id, db, current_user
    )


@router.put("/connection/password", response_model=SourceSystemConnectionRead)
def replace_password(
    system_id: int,
    data: SourceSystemPasswordReplace,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SourceSystemConnectionRead:
    return connection_service.replace_source_password(system_id, data, db, current_user)


@router.post("/connection/test-draft", response_model=ConnectionTestResult)
def test_connection_edits(
    system_id: int,
    data: SourceSystemConnectionCreate,
    db: DatabaseSession,
    current_user: CurrentUser,
    catalog: Annotated[str | None, Query(min_length=1, max_length=255)] = None,
    warehouse_discovery: Literal["optional", "required"] | None = None,
) -> ConnectionTestResult:
    # Testing an authorized edit never persists configuration or marks the stored connection as tested.
    return operations_service.test_source_draft_connection(
        system_id,
        data,
        db,
        current_user,
        catalog,
        warehouse_discovery=warehouse_discovery,
    )


@router.post("/connection/test", response_model=ConnectionTestResult)
def test_connection(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    catalog: Annotated[str | None, Query(min_length=1, max_length=255)] = None,
) -> ConnectionTestResult:
    """Test connectivity only, never discover or synchronize metadata."""
    return operations_service.test_source_connection(
        system_id, db, current_user, catalog
    )


@router.post(
    "/sync",
    response_model=SourceSystemSyncRunRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_sync(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    scope: DiscoveryScope | None = None,
    trigger: Literal["manual", "api"] = "manual",
    idempotency_key: Annotated[
        str | None, Header(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")
    ] = None,
) -> SourceSystemSyncRunRead:
    """Durably queue a manual scan for the separately running sync worker."""
    return operations_service.request_manual_sync(
        system_id,
        db,
        current_user,
        scope=scope,
        idempotency_key=idempotency_key,
        trigger_type=trigger,
    )


@router.get("/sync-runs", response_model=SourceSystemSyncRunPageResponse)
def list_runs(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    status: SourceSystemSyncStatus | None = None,
) -> SourceSystemSyncRunPageResponse:
    return operations_service.list_sync_runs(
        system_id,
        db,
        current_user,
        offset=offset,
        limit=limit,
        status=status,
    )


@router.get("/sync-runs/{run_id}", response_model=SourceSystemSyncRunRead)
def read_run(
    system_id: int, run_id: int, db: DatabaseSession, current_user: CurrentUser
) -> SourceSystemSyncRunRead:
    return operations_service.read_sync_run(system_id, run_id, db, current_user)


@router.get("/schedule", response_model=SourceSystemSyncScheduleRead)
def read_schedule(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SourceSystemSyncScheduleRead:
    return operations_service.read_schedule(system_id, db, current_user)


@router.put("/schedule", response_model=SourceSystemSyncScheduleRead)
def set_schedule(
    system_id: int,
    data: SourceSystemSyncScheduleCreate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SourceSystemSyncScheduleRead:
    """Configure next execution for the separately supervised scheduler."""
    return operations_service.set_schedule(system_id, data, db, current_user)


@router.delete("/schedule", response_model=SourceSystemSyncScheduleRead)
def disable_schedule(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SourceSystemSyncScheduleRead:
    return operations_service.disable_schedule(system_id, db, current_user)


@router.get("/sync-runs/{run_id}/submissions", response_model=ScanSubmissionPage)
def read_scan_submissions(
    system_id: int,
    run_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    after_id: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> ScanSubmissionPage:
    # Separate logical intentions remain inspectable without duplicating scan history or loading every receipt.
    return operations_service.read_scan_submissions(
        system_id,
        run_id,
        db,
        current_user,
        after_id=after_id,
        limit=limit,
    )
