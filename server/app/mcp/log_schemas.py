"""Safe administrator browsing contracts for shared MCP invocation receipts."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

McpCallerKind = Literal["user", "agent"]
McpOutcome = Literal["succeeded", "denied", "failed"]


class McpLogEntry(BaseModel):
    # Show recorded caller snapshots and execution metadata, never arguments or returned content.
    id: int
    timestamp: datetime
    caller_kind: McpCallerKind
    agent_id: int | None
    agent_name: str | None
    username: str | None
    email: str | None
    domain_id: int | None
    tool_name: str
    action: str | None
    correlation_id: str
    outcome: McpOutcome
    status_code: int
    duration_ms: int

    @field_validator("timestamp")
    @classmethod
    def timestamp_in_utc(cls, value: datetime) -> datetime:
        # Stored MySQL UTC instants need an explicit offset for correct browser-local display.
        return (
            value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        )


class McpLogPage(BaseModel):
    # The filtered total allows bounded browsing of the retained invocation history.
    items: list[McpLogEntry]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
