"""Secret-free settings and per-phase extraction outcomes."""

from typing import Literal

from pydantic import BaseModel, Field


class SqlPhaseOutcome(BaseModel):
    # Each optional phase reports availability separately from an empty successful result.
    phase: str
    status: Literal[
        "succeeded", "permission_denied", "unavailable", "failed", "limited", "disabled"
    ]
    records: int = 0
    matched: int = 0
    unresolved: int = 0
    errors: int = 0
    message: str | None = None
    duration_seconds: float = 0
    context: dict[str, str | None] | None = None


class SqlWarehouseOutcome(BaseModel):
    # This enrichment result never claims authoritative structural inventory completeness.
    connector: Literal["databricks_sql_warehouse"] = "databricks_sql_warehouse"
    phases: list[SqlPhaseOutcome] = Field(default_factory=list)


class SqlWarehouseTestResult(BaseModel):
    # Identity strings stay provider-side; callers receive only accessibility and safe guidance.
    success: bool
    code: str
    message: str
