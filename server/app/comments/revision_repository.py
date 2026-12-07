"""Internal history access; callers own authorization and the surrounding transaction."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.comments.models import CommentRevision


def add_revision(db: Session, revision: CommentRevision) -> None:
    # Defer flush to the coordinated comment edit so content and its snapshot succeed together.
    db.add(revision)


def list_revisions(
    db: Session, comment_id: int, offset: int, limit: int
) -> list[CommentRevision]:
    # History is internal-only; ordering reconstructs pre-edit versions even within one second.
    return list(
        db.scalars(
            select(CommentRevision)
            .where(CommentRevision.comment_id == comment_id)
            .order_by(CommentRevision.revision_number, CommentRevision.id)
            .offset(offset)
            .limit(limit)
        )
    )
