"""Secured HTTP-facing connector, queue, schedule and history operations."""

import logging
import re
from contextlib import closing
from time import monotonic
from typing import Literal

from fastapi import HTTPException
from pydantic import SecretStr, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.assets.service import _require_role, _utcnow
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.connectors import create_default_registry
from app.connectors.errors import ConnectorConfigurationError, ConnectorError
from app.connectors.models import (
    ConnectionTestResult,
    ConnectionWarehouse,
    DiscoveryScope,
)
from app.core.config import EncryptionConfigurationError
from app.core.credentials import CredentialDecryptionError, decrypt_password
from app.source_systems.access import (
    require_source_creation,
    require_source_management,
    require_source_operation,
)
from app.source_systems.connection_identity import require_fresh_credential
from app.source_systems.connection_service import (
    _load,
    _require_compatible,
    _require_connection,
    _require_native_warehouse,
)
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import (
    MANUAL_SOURCE_TYPE,
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
    SourceSystemSyncStatus,
)
from app.source_systems.scan_logging import emit_scan, scan_identity
from app.source_systems.schedule_service import next_occurrence
from app.source_systems.schemas import (
    MySQLConnectionOptions,
    ScanSubmissionPage,
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
    SourceSystemConnectionTest,
    SourceSystemSyncRunPageResponse,
    SourceSystemSyncRunRead,
    SourceSystemSyncScheduleCreate,
    SourceSystemSyncScheduleRead,
    anonymous_connection,
)
from app.source_systems.service import (
    MANAGE_MESSAGE,
    SOURCE_SYSTEM_MANAGER_ROLES,
    get_source_system,
)
from app.unity_catalog.configuration import (
    UnityCatalogConnectionOptions,
    databricks_host,
)
from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector
from app.users.model import User

logger = logging.getLogger(__name__)


def read_operable_source_system(
    system_id: int, db: Session, user: User
) -> SourceSystem:
    # Source owners may operate only systems inside their owned Application Domain branches.
    source = get_source_system(system_id, db)
    require_source_operation(db, user, source)
    return source


def _commit(db: Session) -> None:
    try:
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        # The translated 503 keeps the public message; the safe log retains driver frames.
        logger.exception("event=source_operation_save_failed")
        raise HTTPException(
            status_code=503, detail="Source operation could not be saved"
        ) from error


def _ready(
    system_id: int, db: Session, user: User, *, lock: bool, for_scan: bool = False
) -> tuple[SourceSystem, SourceSystemConnection, SourceSystemConnectionRead]:
    source, stored = _load(system_id, db, user, for_update=lock, for_scan=for_scan)
    # Give Manual sources a capability error before looking for a connection.
    if source.source_type == MANUAL_SOURCE_TYPE:
        raise HTTPException(
            422, "Manual source systems do not support scanning or connection tests"
        )
    if not source.is_active:
        raise HTTPException(status_code=409, detail="Source system is not active")
    connection = _require_connection(stored)
    _require_compatible(source, connection.connector_type)
    if not connection.is_enabled or (
        not connection.encrypted_password
        and not anonymous_connection(
            SourceSystemConnectionRead.model_validate(connection)
        )
    ):
        raise HTTPException(
            status_code=409, detail="An enabled connection with credentials is required"
        )
    try:
        configuration = SourceSystemConnectionRead.model_validate(connection)
        SourceSystemConnectionCreate.model_validate(
            {
                key: getattr(configuration, key)
                for key in (
                    "connector_type",
                    "host",
                    "port",
                    "database_name",
                    "username",
                    "connection_options_json",
                    "ssl_mode",
                    "is_enabled",
                )
            }
        )
    except ValidationError:
        raise HTTPException(
            status_code=409, detail="Connection configuration is invalid"
        ) from None
    profile = create_default_registry().configuration(configuration.connector_type)
    if configuration.ssl_mode not in (
        {None, *profile.ssl_modes}
        if profile and profile.ssl_modes
        else {
            None,
            "disabled",
            "preferred",
            "required",
            "verify_ca",
            "verify_identity",
        }
    ) or (
        configuration.ssl_mode in {"verify_ca", "verify_identity"}
        and isinstance(configuration.connection_options_json, MySQLConnectionOptions)
        and not configuration.connection_options_json.verify_server_certificate
    ):
        raise HTTPException(
            status_code=409, detail="Connection TLS configuration is invalid"
        )
    return source, connection, configuration


def test_source_connection(
    system_id: int,
    db: Session,
    user: User,
    catalog: str | None = None,
) -> ConnectionTestResult:
    # Keep the administrator attributed when saving the connection test result.
    set_audit_actor(db, user)
    source, connection, configuration = _ready(system_id, db, user, lock=False)
    _require_native_warehouse(source, configuration)
    ciphertext = connection.encrypted_password
    credential_version = connection.credential_version
    source_code = source.code
    # Release the repository transaction before connecting to the remote source.
    db.rollback()
    try:
        password = decrypt_password(ciphertext) if ciphertext else SecretStr("")
    except (EncryptionConfigurationError, CredentialDecryptionError):
        raise HTTPException(
            status_code=503, detail="Source credentials are unavailable"
        ) from None
    result = _test_configuration(configuration, password, source_code, catalog)
    del password
    _, current = _load(system_id, db, user, for_update=True)
    current = _require_connection(current)
    if (
        current.credential_version != credential_version
        or SourceSystemConnectionRead.model_validate(current) != configuration
    ):
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Connection changed during the test; test again"
        )
    current.last_connection_test_at = result.checked_at
    current.last_connection_test_status = "succeeded" if result.success else "failed"
    current.last_connection_test_message = result.sanitized_message
    _commit(db)
    return result


def test_draft_connection(
    data: SourceSystemConnectionTest,
    user: User,
    db: Session | None = None,
    catalog: str | None = None,
    *,
    warehouse_discovery: Literal["optional", "required"] | None = None,
) -> ConnectionTestResult:
    if db is None:
        _require_role(user, SOURCE_SYSTEM_MANAGER_ROLES, MANAGE_MESSAGE)
    else:
        require_source_creation(db, user)
    # Use the existing validated redacted contract without creating a database row.
    configuration = SourceSystemConnectionRead.model_validate(
        {
            **data.model_dump(),
            "id": 0,
            "source_system_id": 0,
            "is_enabled": True,
            "credentials_configured": True,
            "credential_version": 1,
            "last_connection_test_at": None,
            "last_connection_test_status": None,
            "last_connection_test_message": None,
            "created_at": _utcnow(),
            "updated_at": _utcnow(),
        }
    )
    return _test_configuration(
        configuration,
        data.password,
        "connection_test",
        catalog,
        warehouse_discovery=warehouse_discovery,
    )


def test_source_draft_connection(
    system_id: int,
    data: SourceSystemConnectionCreate,
    db: Session,
    user: User,
    catalog: str | None = None,
    *,
    warehouse_discovery: Literal["optional", "required"] | None = None,
) -> ConnectionTestResult:
    # Administrators may test non-secret edits with the existing secret without reading it into the browser.
    source, stored = _load(system_id, db, user)
    stored = _require_connection(stored)
    _require_compatible(source, data.connector_type)
    if warehouse_discovery is not None:
        expected = {
            "unity_catalog": "optional",
            "databricks_unity_catalog": "required",
        }.get(source.source_type)
        if warehouse_discovery != expected:
            raise HTTPException(
                422, "Warehouse discovery must match the Source system type"
            )
    else:
        _require_native_warehouse(source, data)
    current = SourceSystemConnectionRead.model_validate(stored)
    configuration = SourceSystemConnectionRead.model_validate(
        {**current.model_dump(), **data.model_dump(exclude_unset=True)}
    )
    require_fresh_credential(stored, configuration, data.password)
    ciphertext, source_code = stored.encrypted_password, source.code
    db.rollback()
    try:
        password = data.password or (
            decrypt_password(ciphertext) if ciphertext else SecretStr("")
        )
    except (EncryptionConfigurationError, CredentialDecryptionError):
        raise HTTPException(503, "Source credentials are unavailable") from None
    return _test_configuration(
        configuration,
        password,
        source_code,
        catalog,
        warehouse_discovery=warehouse_discovery,
    )


def _test_sql_configuration(
    configuration: SourceSystemConnectionRead,
    password: SecretStr,
) -> ConnectionTestResult | None:
    # SQL-enabled Unity setup proves warehouse execution before a draft can be saved; long extraction stays queued.
    from app.unity_catalog.runtime_sql import RuntimeQueryError
    from app.unity_catalog.sql_warehouse.client import (
        DatabricksSqlClient,
        DatabricksSqlError,
    )
    from app.unity_catalog.sql_warehouse.connector import (
        DatabricksSqlWarehouseConnector,
    )

    options = configuration.connection_options_json
    if (
        configuration.connector_type != "unity_catalog"
        or not isinstance(options, UnityCatalogConnectionOptions)
        or not options.sql_enrichment_enabled
    ):
        return None
    try:
        with closing(
            DatabricksSqlWarehouseConnector(
                client=DatabricksSqlClient(
                    configuration.host,
                    configuration.port,
                    password,
                    options,
                    timeout_seconds=30,
                ),
                timeout_seconds=30,
            )
        ) as sql:
            return sql.test_connection()
    except (RuntimeQueryError, DatabricksSqlError) as error:
        # Map SQL-specific failures onto established sanitized Source test categories and operator guidance.
        from app.connectors.errors import ConnectorErrorCode

        category: ConnectorErrorCode
        if error.code == "authentication_failed":
            category, message = (
                "authentication_failed",
                "Databricks SQL Warehouse rejected the credential. Update the token and test again.",
            )
        elif error.code == "permission_denied":
            category, message = (
                "permission_denied",
                "Databricks SQL Warehouse access was denied. Check CAN USE permission for this warehouse.",
            )
        elif error.code == "warehouse_error":
            category, message = (
                "invalid_configuration",
                "The SQL warehouse could not execute the connection test. Verify the warehouse ID, availability and CAN USE permission.",
            )
        elif error.code == "timeout":
            category, message = (
                "request_timeout",
                "The SQL warehouse connection test timed out. Check warehouse availability and retry.",
            )
        elif error.code == "cancelled":
            category, message = (
                "request_interrupted",
                "The SQL warehouse connection test was cancelled. Retry when the warehouse is available.",
            )
        else:
            category, message = (
                "test_failed",
                "The SQL warehouse connection test failed. Verify SQL access and retry.",
            )
        return ConnectionTestResult(
            success=False,
            checked_at=_utcnow(),
            error_code=category,
            sanitized_message=message,
        )


def _test_configuration(
    configuration: SourceSystemConnectionRead,
    password: SecretStr,
    source_code: str,
    catalog: str | None = None,
    *,
    warehouse_discovery: Literal["optional", "required"] | None = None,
) -> ConnectionTestResult:
    started = monotonic()
    warehouses: tuple[ConnectionWarehouse, ...] | None = None
    selected_warehouse_id: str | None = None
    warehouse_required = warehouse_discovery == "required"
    try:
        # Warehouse discovery accepts only the native connector's workspace and authentication mode.
        options = configuration.connection_options_json
        if warehouse_discovery and (
            configuration.connector_type != "unity_catalog"
            or not isinstance(options, UnityCatalogConnectionOptions)
            or options.protocol != "https"
            or options.authentication != "bearer"
            or not databricks_host(configuration.host)
        ):
            raise ConnectorConfigurationError()
        connector = create_default_registry().create(
            configuration.connector_type,
            configuration=configuration,
            password=password,
            source_system_code=source_code,
        )
        try:
            result = (
                connector.test_connection(catalog)
                if isinstance(connector, UnityCatalogMetadataConnector)
                else connector.test_connection()
            )
            if (
                warehouse_discovery
                and result.success
                and isinstance(connector, UnityCatalogMetadataConnector)
            ):
                try:
                    warehouses = connector.list_sql_warehouses()
                except ConnectorError:
                    # An optional SQL inventory failure must not invalidate working REST metadata access.
                    if warehouse_required:
                        raise
                    warehouses = ()
        finally:
            connector.close()
            del connector
        if warehouses is not None:
            assert isinstance(options, UnityCatalogConnectionOptions)
            if not warehouses and warehouse_required:
                return ConnectionTestResult(
                    success=False,
                    checked_at=_utcnow(),
                    warehouses=warehouses,
                    sanitized_message="No SQL warehouses are visible to the configured identity",
                )
            if warehouses:
                # Preserve a visible choice or default to the first warehouse returned by Databricks.
                selected_warehouse_id = next(
                    (
                        warehouse.id
                        for warehouse in warehouses
                        if warehouse.id == options.sql_warehouse_id
                    ),
                    warehouses[0].id,
                )
                configuration = configuration.model_copy(
                    update={
                        "connection_options_json": options.model_copy(
                            update={
                                "sql_warehouse_id": selected_warehouse_id,
                                "sql_enrichment_enabled": warehouse_required
                                or options.sql_enrichment_enabled,
                            }
                        )
                    }
                )
            elif options.sql_enrichment_enabled or options.import_runtime_lineage:
                # Keep an explicit SQL configuration when its warehouse cannot be listed.
                selected_warehouse_id = options.sql_warehouse_id
        sql_result: ConnectionTestResult | None = None
        if result.success:
            sql_result = _test_sql_configuration(configuration, password)
            if sql_result is not None and not sql_result.success:
                return sql_result.model_copy(
                    update={
                        "warehouses": warehouses,
                        "selected_warehouse_id": selected_warehouse_id,
                    }
                )
        # Do not persist arbitrary connector messages/version text.
        result = ConnectionTestResult(
            success=result.success,
            checked_at=sql_result.checked_at
            if sql_result is not None
            else result.checked_at,
            server_version=result.server_version
            if result.server_version
            and re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+){0,3}", result.server_version)
            else None,
            latency_ms=(monotonic() - started) * 1000
            if sql_result is not None
            else result.latency_ms,
            warehouses=warehouses,
            selected_warehouse_id=selected_warehouse_id,
            catalogs_visible=result.catalogs_visible,
            metadata_samples=result.metadata_samples,
            sanitized_message="Connection test succeeded"
            if result.success
            else "Connection test failed",
        )
    except ConnectorError as error:
        result = ConnectionTestResult(
            success=False,
            checked_at=_utcnow(),
            sanitized_message=error.user_message,
            error_code=error.error_code,
        )
    except Exception:  # noqa: BLE001 -- external operation must not expose driver details
        logger.error("Connection test failed")
        result = ConnectionTestResult(
            success=False,
            checked_at=_utcnow(),
            sanitized_message="Connection test failed",
        )
    return result


def request_manual_sync(
    system_id: int,
    db: Session,
    user: User,
    *,
    scope: DiscoveryScope | None = None,
    idempotency_key: str | None = None,
    trigger_type: Literal["manual", "api"] = "manual",
) -> SourceSystemSyncRunRead:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, user)
    # Owners can start the administrator-configured scan, but cannot override its discovery scope.
    if scope is not None and not policy.is_admin(user):
        raise HTTPException(403, "Only administrators can override scan configuration")
    source, _, configuration = _ready(system_id, db, user, lock=True, for_scan=True)
    quality = configuration.connector_type == "soda"
    if quality:
        policy.require_admin(user)
        if scope is not None:
            raise HTTPException(
                422, "Soda quality scans use saved catalog selections only"
            )
        from app.soda.scan_service import eligible_catalogs

        eligible_catalogs(configuration, db, required=True)
    try:
        run = enqueue_source_sync(
            source,
            db,
            trigger_type=trigger_type,
            requested_by_id=user.id,
            request_key=f"user:{user.id}:{idempotency_key}"
            if idempotency_key
            else None,
            requested_scope=scope.model_dump(mode="json")
            if scope is not None
            else None,
            job_kind="quality" if quality else "sync",
        )
        identity = scan_identity(run)
        _commit(db)
    except SQLAlchemyError as error:
        db.rollback()
        # The translated 503 keeps the public message; the safe log retains driver frames.
        logger.exception("event=source_sync_enqueue_failed")
        raise HTTPException(
            status_code=503, detail="Sync run could not be queued"
        ) from error
    emit_scan("scan.queued", status="queued", **identity)
    return SourceSystemSyncRunRead.model_validate(run)


def read_sync_run(
    system_id: int,
    run_id: int,
    db: Session,
    user: User,
) -> SourceSystemSyncRunRead:
    read_operable_source_system(system_id, db, user)
    run = db.scalar(
        select(SourceSystemSyncRun).where(
            SourceSystemSyncRun.id == run_id,
            SourceSystemSyncRun.source_system_id == system_id,
        )
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Sync run not found")
    return SourceSystemSyncRunRead.model_validate(run)


def list_sync_runs(
    system_id: int,
    db: Session,
    user: User,
    *,
    offset: int,
    limit: int,
    status: SourceSystemSyncStatus | None,
) -> SourceSystemSyncRunPageResponse:
    read_operable_source_system(system_id, db, user)
    conditions = [SourceSystemSyncRun.source_system_id == system_id]
    if status is not None:
        conditions.append(SourceSystemSyncRun.status == status)
    total = (
        db.scalar(
            select(func.count()).select_from(SourceSystemSyncRun).where(*conditions)
        )
        or 0
    )
    runs = db.scalars(
        select(SourceSystemSyncRun)
        .where(*conditions)
        .order_by(
            SourceSystemSyncRun.created_at.desc(),
            SourceSystemSyncRun.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return SourceSystemSyncRunPageResponse(
        items=[SourceSystemSyncRunRead.model_validate(run) for run in runs],
        total=total,
    )


def read_schedule(
    system_id: int,
    db: Session,
    user: User,
) -> SourceSystemSyncScheduleRead:
    require_source_management(db, user, get_source_system(system_id, db))
    schedule = db.scalar(
        select(SourceSystemSyncSchedule).where(
            SourceSystemSyncSchedule.source_system_id == system_id,
        )
    )
    if schedule is None:
        raise HTTPException(status_code=404, detail="Sync schedule not found")
    return SourceSystemSyncScheduleRead.model_validate(schedule)


def set_schedule(
    system_id: int,
    data: SourceSystemSyncScheduleCreate,
    db: Session,
    user: User,
    *,
    commit: bool = True,
) -> SourceSystemSyncScheduleRead:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, user)
    source, _ = _load(system_id, db, user, for_update=True)
    # Manual maintenance never creates a scheduled scan.
    if source.source_type == MANUAL_SOURCE_TYPE:
        raise HTTPException(422, "Manual source systems do not support scan schedules")
    schedule = db.scalar(
        select(SourceSystemSyncSchedule).where(
            SourceSystemSyncSchedule.source_system_id == system_id,
        )
    )
    if schedule is None:
        schedule = SourceSystemSyncSchedule(source_system_id=system_id)
        db.add(schedule)
    for key, value in data.model_dump().items():
        setattr(schedule, key, value)
    schedule.next_run_at = (
        next_occurrence(
            after=_utcnow(),
            interval_minutes=data.interval_minutes,
            cron_expression=data.cron_expression,
            timezone=data.timezone,
        )
        if data.is_enabled
        else None
    )
    if commit:
        _commit(db)
    else:
        db.flush()
    return SourceSystemSyncScheduleRead.model_validate(schedule)


def disable_schedule(
    system_id: int,
    db: Session,
    user: User,
) -> SourceSystemSyncScheduleRead:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, user)
    _load(system_id, db, user, for_update=True)
    schedule = db.scalar(
        select(SourceSystemSyncSchedule).where(
            SourceSystemSyncSchedule.source_system_id == system_id,
        )
    )
    if schedule is None:
        raise HTTPException(status_code=404, detail="Sync schedule not found")
    schedule.is_enabled = False
    schedule.next_run_at = None
    _commit(db)
    return SourceSystemSyncScheduleRead.model_validate(schedule)


def read_scan_submissions(
    system_id: int,
    run_id: int,
    db: Session,
    user: User,
    *,
    after_id: int,
    limit: int,
) -> ScanSubmissionPage:
    # Reuse protected run-history authorization before disclosing any caller's attribution.
    from app.source_systems.model import SourceScanSubmission
    from app.source_systems.schemas import ScanSubmissionRead

    read_sync_run(system_id, run_id, db, user)
    rows = list(
        db.scalars(
            select(SourceScanSubmission)
            .where(
                SourceScanSubmission.source_system_id == system_id,
                SourceScanSubmission.run_id == run_id,
                SourceScanSubmission.id > after_id,
            )
            .order_by(SourceScanSubmission.id)
            .limit(limit + 1)
        )
    )
    return ScanSubmissionPage(
        items=[ScanSubmissionRead.model_validate(row) for row in rows[:limit]],
        next_after_id=rows[limit - 1].id if len(rows) > limit else None,
    )
