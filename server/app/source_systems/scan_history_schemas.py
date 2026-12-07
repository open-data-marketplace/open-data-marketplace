"""Source-authorized operational history contracts for future technical tooling."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, JsonValue

from app.source_systems.lineage_schemas import LineageOutcome
from app.source_systems.model import SourceSystemSyncStatus
from app.source_systems.scan_diagnostics import Severity, Stage
from app.unity_catalog.runtime_schemas import RuntimeLineageOutcome
from app.unity_catalog.sql_warehouse.schemas import SqlWarehouseOutcome

OperationKind = Literal[
    "metadata_scan", "catalog_listing", "quality_scan", "lineage_extraction"
]


class ScanDiagnosticRead(BaseModel):
    # Only grouped categories and controlled explanations cross this contract.
    stage: Stage
    severity: Severity
    code: str
    occurrences: int
    message: str
    action: str


class ScanHistoryRead(BaseModel):
    # Execution and submission identities remain separate when several callers share one scan.
    id: int
    source_system_id: int
    run_id: int | None
    operation: OperationKind
    origin: str
    requested_by_id: int | None
    requester_label: str | None = None
    correlation_id: str | None
    connector_type: str
    configuration_revision: str | None
    application_revision: str | None
    context: dict[str, JsonValue]
    status: SourceSystemSyncStatus
    requested_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    queue_seconds: float | None
    execution_seconds: float | None
    inventory_complete: bool | None
    counts: dict[str, int]
    effective_scope: dict[str, JsonValue] | None
    no_op_reason: str | None
    error_code: str | None
    message: str | None
    action: str | None
    errors: int | None
    warnings: int | None
    runtime_lineage_result: RuntimeLineageOutcome | None = None
    lineage_result: LineageOutcome | None = None
    sql_warehouse_result: SqlWarehouseOutcome | None = None
    diagnostics: list[ScanDiagnosticRead]


class ScanHistoryPage(BaseModel):
    # Stable pagination supports SQL-like investigation without a new UI.
    items: list[ScanHistoryRead]
    total: int
