"""Source-authorized independent lineage tests, extraction and scheduling."""

from fastapi import APIRouter

from app.core.dependencies import CurrentUser, DatabaseSession
from app.source_systems.schemas import SourceSystemSyncRunRead
from app.unity_catalog.lineage import schedule_service
from app.unity_catalog.lineage.schemas import LineageScheduleRead, LineageScheduleWrite
from app.unity_catalog.runtime_schemas import RuntimeLineageTestResult

router = APIRouter(
    prefix="/source-systems/{system_id}/lineage", tags=["Source system operations"]
)


@router.get("/schedule", response_model=LineageScheduleRead)
def read_schedule(
    system_id: int, db: DatabaseSession, current_user: CurrentUser
) -> LineageScheduleRead:
    # Independent lineage timing is visible only to Source administrators.
    return schedule_service.read_schedule(db, current_user, system_id)


@router.put("/schedule", response_model=LineageScheduleRead)
def write_schedule(
    system_id: int,
    data: LineageScheduleWrite,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> LineageScheduleRead:
    # Saving lineage timing does not change metadata schedules or enqueue an immediate scan.
    return schedule_service.write_schedule(db, current_user, system_id, data)


@router.post("/extract", response_model=SourceSystemSyncRunRead, status_code=202)
def extract(
    system_id: int, db: DatabaseSession, current_user: CurrentUser
) -> SourceSystemSyncRunRead:
    # The API accepts a normal durable Source job; workers perform provider I/O afterward.
    return schedule_service.enqueue_lineage(db, current_user, system_id)


@router.post("/test", response_model=RuntimeLineageTestResult)
def test_connection(
    system_id: int, db: DatabaseSession, current_user: CurrentUser
) -> RuntimeLineageTestResult:
    # Test outcomes explicitly separate transport access from actual declared dependency availability.
    return schedule_service.test_lineage(db, current_user, system_id)
