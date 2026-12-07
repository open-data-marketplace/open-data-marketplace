"""Safe, narrow projections for cross-Source scan management."""

from datetime import datetime

from pydantic import BaseModel

from app.source_systems.model import SourceSystemSyncStatus, SourceSystemSyncTriggerType


class ScanQueueSource(BaseModel):
    # Source identity is sufficient for filtering; connection configuration is never exposed here.
    id: int
    name: str


class ScanQueueSummary(BaseModel):
    # Completion-day counters use an explicit UTC boundary; active counters include older waiting work.
    running: int
    queued: int
    succeeded_today: int
    cancelled_today: int


class ScanQueueItem(BaseModel):
    # This list never carries full scope/progress JSON, policy snapshots, keys or provider payloads.
    id: int
    source_system_id: int
    source_name: str
    source_type: str
    scope_label: str
    trigger_type: SourceSystemSyncTriggerType
    requested_by: str
    status: SourceSystemSyncStatus
    phase: str | None
    waiting_for_id: int | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    can_cancel: bool


class ScanQueuePage(BaseModel):
    items: list[ScanQueueItem]
    total: int
    selected_source: ScanQueueSource | None = None
    summary: ScanQueueSummary
    as_of: datetime
    day_started_at: datetime
