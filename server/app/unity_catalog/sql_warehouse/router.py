"""Authorized SQL tests and existing-worker extraction entry points for saved Unity Sources."""

from contextlib import closing
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, JsonValue
from sqlalchemy import select

from app.core.config import EncryptionConfigurationError
from app.core.credentials import CredentialDecryptionError, decrypt_password
from app.core.dependencies import CurrentUser, DatabaseSession
from app.source_systems.access import (
    require_source_management,
    require_source_operation,
)
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.source_systems.schemas import (
    SourceSystemConnectionRead,
    SourceSystemSyncRunRead,
)
from app.unity_catalog.configuration import (
    UnityCatalogConnectionOptions,
    validate_runtime_host,
)
from app.unity_catalog.runtime_sql import RuntimeQueryError
from app.unity_catalog.sql_warehouse.client import (
    DatabricksSqlClient,
    DatabricksSqlError,
)
from app.unity_catalog.sql_warehouse.connector import DatabricksSqlWarehouseConnector
from app.unity_catalog.sql_warehouse.model import DatabricksAuditEvent
from app.unity_catalog.sql_warehouse.schemas import SqlWarehouseTestResult

router = APIRouter(
    prefix="/source-systems/{system_id}/sql-warehouse",
    tags=["Source system operations"],
)


class ProviderAuditRead(BaseModel):
    # Raw provider request/response data is never exposed by the admin-only provider-audit API.
    event_time: datetime
    run_id: int
    context: dict[str, JsonValue]


def load(system_id, db, actor):
    # Configuration and extracted provider audit remain administrator-controlled Source settings.
    source = db.get(SourceSystem, system_id)
    if source is None:
        raise HTTPException(404, "Source system not found")
    require_source_management(db, actor, source)
    stored = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == system_id,
            SourceSystemConnection.is_enabled.is_(True),
        )
    )
    if (
        stored is None
        or stored.connector_type != "unity_catalog"
        or not stored.encrypted_password
    ):
        raise HTTPException(
            422, "An enabled Databricks Unity Catalog connection is required"
        )
    configuration = SourceSystemConnectionRead.model_validate(stored)
    options = configuration.connection_options_json
    if (
        not isinstance(options, UnityCatalogConnectionOptions)
        or not options.sql_enrichment_enabled
    ):
        raise HTTPException(422, "Enable SQL Warehouse enrichment in Source settings")
    try:
        validate_runtime_host(stored.host, options)
    except ValueError:
        raise HTTPException(
            422, "SQL enrichment requires a Databricks HTTPS workspace"
        ) from None
    return source, stored, options


@router.post("/test", response_model=SqlWarehouseTestResult)
def test_connection(system_id: int, db: DatabaseSession, current_user: CurrentUser):
    # This bounded connectivity test runs only context functions; long extraction always queues a worker.
    _, stored, options = load(system_id, db, current_user)
    host, port, ciphertext = stored.host, stored.port, stored.encrypted_password
    db.rollback()
    try:
        with closing(
            DatabricksSqlWarehouseConnector(
                client=DatabricksSqlClient(
                    host,
                    port,
                    decrypt_password(ciphertext or ""),
                    options,
                    timeout_seconds=30,
                ),
                timeout_seconds=30,
            )
        ) as connector:
            result = connector.test_connection()
        return SqlWarehouseTestResult(
            success=result.success,
            code="success",
            message="SQL warehouse connection successful.",
        )
    except (EncryptionConfigurationError, CredentialDecryptionError):
        raise HTTPException(
            503,
            "Source credentials are unavailable. Check Marketplace encryption configuration.",
        ) from None
    except (RuntimeQueryError, DatabricksSqlError) as error:
        return SqlWarehouseTestResult(
            success=False,
            code=error.code,
            message="SQL warehouse test failed: "
            + error.code
            + ". Check the warehouse ID, availability and CAN USE permission.",
        )


@router.post("/extract", response_model=SourceSystemSyncRunRead, status_code=202)
def extract(system_id: int, db: DatabaseSession, current_user: CurrentUser):
    # Reuse durable Source jobs, pinned mappings, idempotent phase receipts and the existing worker supervisor.
    source, _, _ = load(system_id, db, current_user)
    require_source_operation(db, current_user, source)
    run = enqueue_source_sync(
        source, db, requested_by_id=current_user.id, job_kind="sql_enrichment"
    )
    db.commit()
    db.refresh(run)
    return SourceSystemSyncRunRead.model_validate(run)


@router.get("/audit", response_model=list[ProviderAuditRead])
def audit_events(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    offset: int = 0,
    limit: int = 100,
):
    # Provider event context may contain operational identities, so only Source administrators may inspect it.
    source = db.get(SourceSystem, system_id)
    if source is None:
        raise HTTPException(404, "Source system not found")
    require_source_management(db, current_user, source)
    if offset < 0 or not 1 <= limit <= 100:
        raise HTTPException(422, "Invalid pagination")
    return [
        ProviderAuditRead(
            event_time=row.event_time, run_id=row.run_id, context=row.context
        )
        for row in db.scalars(
            select(DatabricksAuditEvent)
            .where(DatabricksAuditEvent.source_system_id == system_id)
            .order_by(
                DatabricksAuditEvent.event_time.desc(), DatabricksAuditEvent.fingerprint
            )
            .offset(offset)
            .limit(limit)
        )
    ]
