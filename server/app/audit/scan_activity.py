"""Keep scan observations in operational history rather than the audit log."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session

_SCAN_ACTIVITY = "source_scan_activity"


def is_scan_activity(db: Session) -> bool:
    # Only trusted scan entry points mark their sessions; request input cannot opt out of auditing.
    return db.info.get(_SCAN_ACTIVITY) is True


def scan_session(factory: Callable[[], Session]) -> Session:
    # Worker sessions belong entirely to one scan, including heartbeat and finalization transactions.
    db = factory()
    db.info[_SCAN_ACTIVITY] = True
    return db


@contextmanager
def scan_activity(db: Session) -> Iterator[None]:
    # Finish any caller's pending changes before excluding only this scan operation.
    db.flush()
    previous = db.info.get(_SCAN_ACTIVITY)
    db.info[_SCAN_ACTIVITY] = True
    try:
        yield
        # Queue callers commit later; capture the scan's changes while the scope is still active.
        db.flush()
    except BaseException:
        # Failed scan writes must not escape into a later, ordinarily audited caller transaction.
        db.rollback()
        raise
    finally:
        if previous is None:
            db.info.pop(_SCAN_ACTIVITY, None)
        else:
            db.info[_SCAN_ACTIVITY] = previous
