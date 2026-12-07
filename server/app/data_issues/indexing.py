"""Keeps the semantic index of Data Issues current whenever issue records change."""

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.data_issues.model import DataIssue, DataIssueSubject
from app.semantic_index.indexing import catalogue
from app.semantic_index.model import SemanticEntityType as Entity

_CHANGED = "data_issue_semantic_changed"
_DELETED = "data_issue_semantic_deleted"


def _collect(session: Session, _context: object) -> None:
    # Remember which issues were touched, including issues whose subjects changed.
    changed: set[int] = session.info.setdefault(_CHANGED, set())
    deleted: set[int] = session.info.setdefault(_DELETED, set())
    for obj in (*session.new, *session.dirty):
        if isinstance(obj, DataIssue) and obj.id is not None:
            changed.add(obj.id)
        elif isinstance(obj, DataIssueSubject):
            changed.add(obj.issue_id)
    for obj in session.deleted:
        if isinstance(obj, DataIssue):
            deleted.add(obj.id)
        elif isinstance(obj, DataIssueSubject):
            changed.add(obj.issue_id)


def _queue(session: Session) -> None:
    # Commit normally flushes later; collect pending issue and subject changes before draining them.
    session.flush()
    # Queue rebuilds in the same transaction so the index never misses a committed issue change.
    changed: set[int] = session.info.pop(_CHANGED, set())
    deleted: set[int] = session.info.pop(_DELETED, set())
    changed -= deleted
    if changed:
        catalogue.entities_changed(session, [(Entity.DATA_ISSUE, i) for i in changed])
    if deleted:
        catalogue.entities_changed(
            session, [(Entity.DATA_ISSUE, i) for i in deleted], deleted=True
        )


def _discard(session: Session, *_args: object) -> None:
    # A rolled-back change must not trigger indexing.
    session.info.pop(_CHANGED, None)
    session.info.pop(_DELETED, None)


def register() -> None:
    """Attach the listeners once for every database session."""
    if not event.contains(Session, "after_flush", _collect):
        event.listen(Session, "after_flush", _collect)
        event.listen(Session, "before_commit", _queue)
        event.listen(Session, "after_rollback", _discard)
