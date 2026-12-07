"""Bounded scheduler tick; all state changes and enqueueing share a transaction."""

import logging
from datetime import UTC, datetime

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import or_, select

from app.assets.service import _utcnow
from app.audit.context import AuditContext, bind_audit_context
from app.audit.scan_activity import scan_session
from app.core.database.session import SessionLocal
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncSchedule,
)
from app.source_systems.scan_logging import emit_scan, scan_identity
from app.source_systems.schedule_service import next_occurrence
from app.source_systems.schemas import (
    SourceSystemConnectionRead,
    SourceSystemSyncScheduleCreate,
    anonymous_connection,
)

logger = logging.getLogger(__name__)


def schedule_due_syncs(*, now: datetime | None = None, limit: int = 100) -> int:
    now = now or _utcnow()
    if now.tzinfo is not None:
        now = now.astimezone(UTC).replace(tzinfo=None)
    with SessionLocal() as db:
        source_ids = list(
            db.scalars(
                select(SourceSystemSyncSchedule.source_system_id)
                .where(
                    SourceSystemSyncSchedule.is_enabled.is_(True),
                    or_(
                        SourceSystemSyncSchedule.next_run_at.is_(None),
                        SourceSystemSyncSchedule.next_run_at <= now,
                    ),
                )
                .order_by(
                    SourceSystemSyncSchedule.next_run_at, SourceSystemSyncSchedule.id
                )
                .limit(limit)
            )
        )
    enqueued = 0
    for source_id in source_ids:
        with scan_session(SessionLocal) as db, db.begin():
            # Due-sync enqueueing is a scheduled task with no human initiator.
            bind_audit_context(db, AuditContext.for_system("scheduled-task"))
            # Same parent-first lock ordering as manual enqueue and worker claim.
            source = db.scalar(
                select(SourceSystem)
                .where(
                    SourceSystem.id == source_id,
                )
                .with_for_update(skip_locked=True, of=SourceSystem)
            )
            if source is None:
                continue
            schedule = db.scalar(
                select(SourceSystemSyncSchedule)
                .where(
                    SourceSystemSyncSchedule.source_system_id == source_id,
                )
                .with_for_update()
            )
            if (
                schedule is None
                or not schedule.is_enabled
                or (schedule.next_run_at is not None and schedule.next_run_at > now)
            ):
                continue
            try:
                configured = SourceSystemSyncScheduleCreate.model_validate(schedule)
                following = next_occurrence(
                    after=now,
                    interval_minutes=configured.interval_minutes,
                    cron_expression=configured.cron_expression,
                    timezone=configured.timezone,
                )
            except (ValidationError, ValueError, OverflowError):
                schedule.is_enabled = False
                schedule.next_run_at = None
                logger.error(
                    "event=schedule_invalid source_id=%s schedule_id=%s",
                    source_id,
                    schedule.id,
                )
                continue
            was_initialized = schedule.next_run_at is not None
            schedule.next_run_at = following
            if not was_initialized:
                logger.info("event=schedule_initialized source_id=%s", source_id)
                continue
            connection = db.scalar(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == source_id,
                    SourceSystemConnection.is_enabled.is_(True),
                )
            )
            if (
                not source.is_active
                or connection is None
                or (
                    connection.encrypted_password is None
                    and not anonymous_connection(
                        SourceSystemConnectionRead.model_validate(connection)
                    )
                )
            ):
                logger.info("event=schedule_unavailable source_id=%s", source_id)
                continue
            quality = source.source_type == "soda"
            if quality:
                from app.soda.scan_service import eligible_catalogs

                # A scheduled Soda import uses saved, eligible mappings and creates no discovery work.
                try:
                    eligible_catalogs(
                        SourceSystemConnectionRead.model_validate(connection),
                        db,
                        required=True,
                    )
                except HTTPException:
                    logger.info("event=schedule_unmapped source_id=%s", source_id)
                    continue
            # Each due occurrence is a durable request, even when an earlier scan owns this Source.
            run = enqueue_source_sync(
                source,
                db,
                trigger_type="scheduled",
                job_kind="quality" if quality else "sync",
                request_key=f"schedule:{schedule.id}:{now.isoformat()}",
            )
            schedule.last_enqueued_at = now
            enqueued += 1
            identity = scan_identity(run)
        emit_scan("scan.queued", status="queued", **identity)
    return enqueued
