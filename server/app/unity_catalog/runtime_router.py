"""Source configuration HTTP entry points for the independent runtime lineage check."""

from fastapi import APIRouter

from app.core.dependencies import CurrentUser, DatabaseSession
from app.source_systems.schemas import (
    SourceSystemConnectionCreate,
    SourceSystemConnectionTest,
)
from app.unity_catalog.runtime_schemas import RuntimeLineageTestResult
from app.unity_catalog.runtime_test_service import test_runtime_connection

router = APIRouter(tags=["Source system operations"])


@router.post(
    "/source-systems/connection/runtime-lineage/test",
    response_model=RuntimeLineageTestResult,
)
def draft(
    data: SourceSystemConnectionTest, db: DatabaseSession, current_user: CurrentUser
):
    # A new Source tests only the explicitly supplied write-only draft credential.
    return test_runtime_connection(db, current_user, data)


@router.post(
    "/source-systems/{system_id}/connection/runtime-lineage/test",
    response_model=RuntimeLineageTestResult,
)
def saved(system_id: int, db: DatabaseSession, current_user: CurrentUser):
    # Saved testing never returns the stored PAT or changes REST connection health.
    return test_runtime_connection(db, current_user, None, system_id)


@router.post(
    "/source-systems/{system_id}/connection/runtime-lineage/test-draft",
    response_model=RuntimeLineageTestResult,
)
def edits(
    system_id: int,
    data: SourceSystemConnectionCreate,
    db: DatabaseSession,
    current_user: CurrentUser,
):
    # Draft non-secret settings may reuse the existing credential under Source management authority.
    return test_runtime_connection(db, current_user, data, system_id)
