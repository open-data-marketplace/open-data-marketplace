"""Secret-free standalone lineage schedule contracts."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class LineageScheduleWrite(BaseModel):
    # Administrators choose independent timing; the same worker queue still executes extraction.
    model_config = ConfigDict(extra="forbid")
    is_enabled: bool
    interval_minutes: int = Field(default=60, ge=1, le=10080)


class LineageScheduleRead(LineageScheduleWrite):
    # Unconfigured Sources return a disabled default without creating a processing record on GET.
    model_config = ConfigDict(from_attributes=True)
    source_system_id: int
    next_run_at: datetime | None = None
    last_enqueued_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
