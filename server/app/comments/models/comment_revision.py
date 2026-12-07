"""Immutable snapshots of the content that preceded a Comment edit."""

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, UniqueConstraint, event
from sqlalchemy.orm import Mapped, ORMExecuteState, Session, mapped_column, validates

from app.comments.validation import validate_body
from app.core.database.base import Base
from app.core.database.types import CaseInsensitiveText as Text


class CommentRevision(Base):
    # The revision number identifies the pre-edit row version, independently of timestamp precision.
    __tablename__ = "comment_revisions"
    __table_args__ = (
        UniqueConstraint(
            "comment_id", "revision_number", name="uq_comment_revisions_version"
        ),
        CheckConstraint("revision_number > 0", name="ck_comment_revisions_version"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(body)) BETWEEN 1 AND 10000",
            name="ck_comment_revisions_body",
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    comment_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(
            "comments.id", name="fk_comment_revisions_comment", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    revision_number: Mapped[int] = mapped_column(nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    edited_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="fk_comment_revisions_editor", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    @validates("body")
    def validate_content(self, key: str, value: str) -> str:
        # Historical bodies obey the same content contract as the current discussion.
        return validate_body(value)


@event.listens_for(Session, "before_flush")
def protect_revisions(db: Session, _context: object, _instances: object) -> None:
    # Match existing immutable Business Term history: normal sessions cannot rewrite or delete snapshots.
    if any(isinstance(row, CommentRevision) for row in db.dirty | db.deleted):
        raise ValueError("Comment revision history is immutable")


@event.listens_for(Session, "do_orm_execute")
def protect_bulk_revisions(state: ORMExecuteState) -> None:
    # Bulk ORM operations must not provide an alternate way to modify retained discussion history.
    if (state.is_update or state.is_delete) and getattr(
        getattr(state.statement, "table", None), "name", None
    ) == "comment_revisions":
        raise ValueError("Comment revision history is immutable")
