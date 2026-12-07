"""Advertise actual worker liveness, including idle externally supervised workers."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.semantic_index.indexing.resources import offload
from app.semantic_index.model import SemanticModelRegistry

from .model import SemanticWorkerHeartbeat

HEARTBEAT_SECONDS = 10
STALE_SECONDS = 45
logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    # Store precise UTC timestamps using the same convention as indexing jobs.
    return datetime.now(UTC).replace(tzinfo=None)


def publish(sessions: sessionmaker[Session], worker_id: str, state: str) -> None:
    # Each heartbeat owns a short transaction rather than retaining a queue connection.
    with sessions() as db, db.begin():
        row = db.scalar(
            select(SemanticWorkerHeartbeat).where(
                SemanticWorkerHeartbeat.worker_id == worker_id
            )
        )
        now = utcnow()
        if row is None:
            db.add(
                SemanticWorkerHeartbeat(
                    worker_id=worker_id, state=state, started_at=now, heartbeat_at=now
                )
            )
        else:
            row.state, row.heartbeat_at = state, now


@asynccontextmanager
async def worker_presence(
    sessions: sessionmaker[Session], worker_id: str
) -> AsyncIterator[None]:
    # Publish only after provider health checks succeed; keep idle workers observable.
    await offload(lambda: publish(sessions, worker_id, "running"))

    async def pulse() -> None:
        # A database outage makes presence stale without silently stopping the worker.
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            try:
                await offload(lambda: publish(sessions, worker_id, "running"))
            except SQLAlchemyError:
                logger.warning(
                    "event=semantic_heartbeat_failed worker_id=%s", worker_id
                )

    task = asyncio.create_task(pulse())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        try:
            await offload(lambda: publish(sessions, worker_id, "stopped"))
        except SQLAlchemyError:
            logger.warning(
                "event=semantic_heartbeat_stop_failed worker_id=%s", worker_id
            )


def reserve_start(sessions: sessionmaker[Session]) -> str | None:
    # Lock the active model to serialize start requests across API processes.
    with sessions() as db, db.begin():
        db.connection(execution_options={"isolation_level": "READ COMMITTED"})
        model = db.scalar(
            select(SemanticModelRegistry)
            .where(SemanticModelRegistry.active_slot == 1)
            .with_for_update()
        )
        if model is None:
            raise HTTPException(
                status_code=409,
                detail="Select and provision an active embedding model before starting indexing.",
            )
        now = utcnow()
        existing = db.scalar(
            select(SemanticWorkerHeartbeat.worker_id)
            .where(
                SemanticWorkerHeartbeat.state.in_(("starting", "running")),
                SemanticWorkerHeartbeat.heartbeat_at
                >= now - timedelta(seconds=STALE_SECONDS),
            )
            .limit(1)
        )
        if existing is not None:
            return None
        worker_id = "settings:" + uuid4().hex
        db.add(
            SemanticWorkerHeartbeat(
                worker_id=worker_id, state="starting", started_at=now, heartbeat_at=now
            )
        )
        return worker_id


def refresh_start(sessions: sessionmaker[Session], worker_id: str) -> bool:
    # Refresh a launch reservation without overwriting the worker's running heartbeat.
    with sessions() as db, db.begin():
        row = db.scalar(
            select(SemanticWorkerHeartbeat).where(
                SemanticWorkerHeartbeat.worker_id == worker_id
            )
        )
        if row is None or row.state != "starting":
            return False
        db.execute(
            update(SemanticWorkerHeartbeat)
            .where(
                SemanticWorkerHeartbeat.worker_id == worker_id,
                SemanticWorkerHeartbeat.state == "starting",
            )
            .values(heartbeat_at=utcnow())
        )
        return True
