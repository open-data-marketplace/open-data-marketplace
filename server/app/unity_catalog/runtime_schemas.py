"""Public, secret-free outcomes for the optional Databricks system-table query."""

from typing import Literal

from pydantic import BaseModel

from app.source_systems.lineage_schemas import LineageOutcome


class RuntimeLineageTestResult(BaseModel):
    # Empty metadata queries are successful without implying that runtime events exist.
    success: bool
    code: Literal[
        "success",
        "empty",
        "authentication_failed",
        "permission_denied",
        "warehouse_error",
        "query_failed",
        "incomplete_results",
        "timeout",
        "cancelled",
    ]
    message: str
    action: str
    rows: int = 0


class RuntimeLineageOutcome(LineageOutcome):
    # History can explain runtime collection without overwriting declared dependency evidence.
    window_start: str | None = None
    window_end: str | None = None
