"""Bound the three durable AI mapping queues before admitting provider work."""

from fastapi import HTTPException
from sqlalchemy import func, select, union_all
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from app.audit.service import set_audit_actor
from app.core.database.locks import lock_transaction
from app.glossaries.ai_mapping.timeouts import (
    ANALYSIS_MODELS,
    EXECUTION_SECONDS,
    QUEUE_WAIT_SECONDS,
    Analysis,
)
from app.users.model import User

ACTIVE_STATUSES = ("queued", "running")
# One shared worker must have time to reach queued work before its waiting deadline.
MAX_ACTIVE_ANALYSES = QUEUE_WAIT_SECONDS // EXECUTION_SECONDS


def enqueue_analysis[T: Analysis](
    db: Session, actor: User, analysis: T, *scope: ColumnElement[bool]
) -> T:
    # Serialize the replay lookup, capacity check and insert across API instances.
    lock_transaction(db.connection(), "marketplace-ai-mapping-admission")
    model = type(analysis)
    existing = db.scalar(
        select(model)
        .where(
            model.requester_id == actor.id,
            model.status.in_(ACTIVE_STATUSES),
            *scope,
        )
        .order_by(model.created_at, model.id)
        .limit(1)
    )
    if existing is not None:
        # A retry returns the requester's original receipt without additional work or audit writes.
        db.commit()
        return existing

    # Count both waiting and running work from the same database snapshot across all mapper types.
    active = union_all(
        *(
            select(item.requester_id).where(item.status.in_(ACTIVE_STATUSES))
            for item in ANALYSIS_MODELS
        )
    ).subquery()
    total, requested = db.execute(
        select(
            func.count(), func.count().filter(active.c.requester_id == actor.id)
        ).select_from(active)
    ).one()
    if requested or total >= MAX_ACTIVE_ANALYSES:
        db.rollback()
        raise HTTPException(
            429,
            "You already have an AI mapping analysis queued or running."
            if requested
            else "AI mapping capacity is full. Try again shortly.",
            headers={
                "Retry-After": str(EXECUTION_SECONDS),
                "Cache-Control": "no-store",
            },
        )

    # Hold the admission lock until the accepted analysis is durable.
    set_audit_actor(db, actor)
    db.add(analysis)
    db.commit()
    return analysis
