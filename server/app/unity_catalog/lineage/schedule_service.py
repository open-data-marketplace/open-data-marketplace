"""Authorize and queue standalone lineage using the existing Source worker lifecycle."""

import logging
from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import HTTPException
from pydantic import SecretStr, ValidationError
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.assets.service import _utcnow
from app.audit.context import AuditContext, bind_audit_context
from app.audit.scan_activity import scan_session
from app.audit.service import set_audit_actor
from app.connectors.errors import ConnectorError
from app.core.config import EncryptionConfigurationError
from app.core.credentials import CredentialDecryptionError, decrypt_password
from app.core.database.session import SessionLocal
from app.source_systems.access import require_source_management
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.source_systems.scan_diagnostics import exception_code, guidance
from app.source_systems.scan_logging import emit_scan, scan_identity
from app.source_systems.schemas import (
    SourceSystemConnectionRead,
    SourceSystemSyncRunRead,
    anonymous_connection,
)
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector
from app.unity_catalog.lineage.model import LineageSchedule
from app.unity_catalog.lineage.schemas import LineageScheduleRead, LineageScheduleWrite
from app.unity_catalog.runtime_schemas import RuntimeLineageTestResult
from app.unity_catalog.runtime_test_service import test_runtime_connection
from app.users.model import User

logger = logging.getLogger(__name__)
UNITY_SOURCE_TYPES = {"unity_catalog", "databricks_unity_catalog"}


def managed_source(
    db: Session, actor: User, source_id: int, *, lock: bool = False
) -> SourceSystem:
    # Operational lineage settings are protected just like saved Source connection settings.
    query = select(SourceSystem).where(SourceSystem.id == source_id)
    if lock:
        query = query.with_for_update(of=SourceSystem)
    source = db.scalar(query)
    if source is None:
        raise HTTPException(404, "Source system not found")
    require_source_management(db, actor, source)
    if source.source_type not in UNITY_SOURCE_TYPES:
        raise HTTPException(
            422, "Standalone lineage is available only for Unity Catalog Sources"
        )
    return source


def ready_connection(db: Session, source: SourceSystem) -> SourceSystemConnectionRead:
    # An enabled schedule cannot bypass the configured provider capability or its saved credentials.
    if not source.is_active:
        raise HTTPException(409, "Source system is not active")
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    if (
        connection is None
        or connection.connector_type != "unity_catalog"
        or not connection.is_enabled
    ):
        raise HTTPException(409, "An enabled Unity Catalog connection is required")
    try:
        configuration = SourceSystemConnectionRead.model_validate(connection)
    except ValidationError:
        raise HTTPException(409, "Source connection configuration is invalid") from None
    if not connection.encrypted_password and not anonymous_connection(configuration):
        raise HTTPException(409, "Saved Source credentials are required")
    options = configuration.connection_options_json
    runtime = (
        isinstance(options, UnityCatalogConnectionOptions)
        and options.import_runtime_lineage
    )
    if not source.import_lineage and not runtime:
        raise HTTPException(
            422,
            "Enable declared or runtime lineage in Source settings before extracting or scheduling lineage",
        )
    return configuration


def read_schedule(db: Session, actor: User, source_id: int) -> LineageScheduleRead:
    # Reading an unconfigured schedule returns its defaults without creating a row or a job.
    managed_source(db, actor, source_id)
    schedule = db.get(LineageSchedule, source_id)
    return (
        LineageScheduleRead.model_validate(schedule)
        if schedule
        else LineageScheduleRead(source_system_id=source_id, is_enabled=False)
    )


def write_schedule(
    db: Session, actor: User, source_id: int, data: LineageScheduleWrite
) -> LineageScheduleRead:
    # Source-first locks serialize schedule edits with both scheduler ticks and manual job acceptance.
    set_audit_actor(db, actor)
    source = managed_source(db, actor, source_id, lock=True)
    if data.is_enabled:
        ready_connection(db, source)
    schedule = db.get(LineageSchedule, source_id)
    now = _utcnow()
    if schedule is None:
        schedule = LineageSchedule(
            source_system_id=source_id,
            is_enabled=False,
            interval_minutes=data.interval_minutes,
        )
        db.add(schedule)
    changed = (
        not schedule.is_enabled or schedule.interval_minutes != data.interval_minutes
    )
    schedule.is_enabled = data.is_enabled
    schedule.interval_minutes = data.interval_minutes
    if not data.is_enabled:
        schedule.next_run_at = None
    elif changed or schedule.next_run_at is None:
        schedule.next_run_at = now + timedelta(minutes=data.interval_minutes)
    db.commit()
    db.refresh(schedule)
    return LineageScheduleRead.model_validate(schedule)


def enqueue_lineage(
    db: Session, actor: User, source_id: int
) -> SourceSystemSyncRunRead:
    # This accepts a read-only lineage job; it never invokes structural metadata discovery in the request.
    set_audit_actor(db, actor)
    source = managed_source(db, actor, source_id, lock=True)
    ready_connection(db, source)
    run = enqueue_source_sync(source, db, requested_by_id=actor.id, job_kind="lineage")
    db.commit()
    db.refresh(run)
    emit_scan("scan.queued", status="queued", **scan_identity(run))
    return SourceSystemSyncRunRead.model_validate(run)


def test_lineage(db: Session, actor: User, source_id: int) -> RuntimeLineageTestResult:
    # Runtime tests verify the actual system-table query; REST transport checks disclose their dependency-visibility limitation.
    source = managed_source(db, actor, source_id)
    configuration = ready_connection(db, source)
    options = configuration.connection_options_json
    if (
        isinstance(options, UnityCatalogConnectionOptions)
        and options.import_runtime_lineage
    ):
        return test_runtime_connection(db, actor, None, source_id)
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source_id
        )
    )
    assert connection is not None
    ciphertext, code = connection.encrypted_password, source.code
    db.rollback()
    try:
        password = decrypt_password(ciphertext) if ciphertext else SecretStr("")
        with closing(
            UnityCatalogMetadataConnector(
                configuration, password, code, connection_timeout=10
            )
        ) as connector:
            result = connector.test_connection()
    except (EncryptionConfigurationError, CredentialDecryptionError):
        raise HTTPException(503, "Source credentials are unavailable") from None
    except ConnectorError as error:
        category = exception_code(error)
        explanation = guidance(category)
        public_code: Literal[
            "authentication_failed",
            "permission_denied",
            "timeout",
            "cancelled",
            "query_failed",
        ] = "query_failed"
        if category == "authentication_failed":
            public_code = "authentication_failed"
        elif category == "permission_denied":
            public_code = "permission_denied"
        elif category == "timeout":
            public_code = "timeout"
        elif category == "cancelled":
            public_code = "cancelled"
        return RuntimeLineageTestResult(
            success=False,
            code=public_code,
            message=explanation.message,
            action=explanation.action,
        )
    return RuntimeLineageTestResult(
        success=result.success,
        code="empty" if result.catalogs_visible is False else "success",
        message="REST transport is accessible; declared dependency visibility has not been verified.",
        action="Run lineage extraction for eligible existing Assets to verify the provider's declared dependency evidence.",
        rows=0,
    )


def schedule_due_lineage(*, now: datetime | None = None, limit: int = 100) -> int:
    # Each tick accepts durable due requests through the existing queue; no second worker or scheduler is created.
    now = now or _utcnow()
    if now.tzinfo is not None:
        now = now.astimezone(UTC).replace(tzinfo=None)
    with SessionLocal() as db:
        source_ids = list(
            db.scalars(
                select(LineageSchedule.source_system_id)
                .where(
                    LineageSchedule.is_enabled.is_(True),
                    or_(
                        LineageSchedule.next_run_at.is_(None),
                        LineageSchedule.next_run_at <= now,
                    ),
                )
                .order_by(LineageSchedule.next_run_at, LineageSchedule.source_system_id)
                .limit(limit)
            )
        )
    enqueued = 0
    for source_id in source_ids:
        with scan_session(SessionLocal) as db, db.begin():
            # Scheduled acceptance is attributed to the same system actor as metadata scheduling.
            bind_audit_context(db, AuditContext.for_system("scheduled-task"))
            source = db.scalar(
                select(SourceSystem)
                .where(SourceSystem.id == source_id)
                .with_for_update(skip_locked=True, of=SourceSystem)
            )
            if source is None:
                continue
            schedule = db.scalar(
                select(LineageSchedule)
                .where(LineageSchedule.source_system_id == source_id)
                .with_for_update()
            )
            if (
                schedule is None
                or not schedule.is_enabled
                or (schedule.next_run_at is not None and schedule.next_run_at > now)
            ):
                continue
            was_initialized = schedule.next_run_at is not None
            schedule.next_run_at = now + timedelta(minutes=schedule.interval_minutes)
            if not was_initialized:
                continue
            try:
                if source.source_type not in UNITY_SOURCE_TYPES:
                    raise HTTPException(422, "Unity Catalog Source required")
                ready_connection(db, source)
            except HTTPException:
                # An unavailable Source does not accumulate missed jobs or alter metadata schedule timing.
                logger.info(
                    "event=lineage_schedule_unavailable source_id=%s", source_id
                )
                continue
            run = enqueue_source_sync(
                source,
                db,
                trigger_type="scheduled",
                job_kind="lineage",
                request_key=f"lineage-schedule:{source_id}:{now.isoformat()}",
            )
            schedule.last_enqueued_at = now
            enqueued += 1
            identity = scan_identity(run)
        emit_scan("scan.queued", status="queued", **identity)
    return enqueued
