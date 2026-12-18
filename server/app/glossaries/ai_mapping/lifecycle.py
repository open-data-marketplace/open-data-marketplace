"""Worker transactions shared by all three AI mapping analyses.

Use a dedicated worker Session with expire_on_commit=False so reading the
remaining budget cannot reopen a transaction before provider I/O. These
operations can commit or roll back all pending work. Do not wrap them in a
caller-owned transaction. Workers check requester and scope authorization
before generation and again before storing proposals.
The dispatcher retains its advisory lock and commit guard across these steps.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.glossaries.ai_mapping.timeouts import Analysis, expire_if_due, timeout_code


def lock_analysis(db: Session, row: Analysis) -> bool:
    """Refresh and lock a queued or running analysis before a worker step.

    True leaves the transaction and row lock with the caller. False ends the
    transaction and stops this worker. Expiry is committed so reviewers can see
    the timeout. A cleared or already terminal analysis causes a rollback.
    """
    exists = db.scalar(
        select(type(row))
        .where(type(row).id == row.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if exists is None:
        db.rollback()
        return False
    if expire_if_due(row):
        db.commit()
        return False
    if row.status not in {"queued", "running"}:
        db.rollback()
        return False
    return True


def finish_analysis(db: Session, row: Analysis, code: str | None = None) -> None:
    """Recheck the locked analysis and commit the final outcome for an active analysis.

    A failed batch or failure code means incomplete if prior batches succeeded,
    failed otherwise. A cleared, expired or terminal run keeps the outcome of
    lock_analysis. No transaction remains open on normal return.
    """
    if not lock_analysis(db, row):
        return
    if code:
        row.failure_code = code
    row.status = (
        ("incomplete" if row.completed_batches else "failed")
        if row.failure_code or row.failed_batches
        else "completed"
    )
    row.completed_at = datetime.now(UTC).replace(tzinfo=None)
    db.commit()


def commit_progress(db: Session, row: Analysis) -> bool:
    """Commit a locked worker step and return True while still within budget.

    Scope construction and validation count against the deadline. On timeout,
    roll back the entire pending batch before re-locking to record failure, then
    return False. Earlier committed suggestions survive. Both paths end the
    transaction before any further provider call.
    """
    if timeout_code(row) is not None:
        db.rollback()
        finish_analysis(db, row, "execution_timeout")
        return False
    db.commit()
    return True
