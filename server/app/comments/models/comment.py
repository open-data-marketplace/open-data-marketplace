"""Shared, soft-deletable comments with stable catalogue and parent identities."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    UniqueConstraint,
    event,
    inspect,
    text,
)
from sqlalchemy.orm import Mapped, Mapper, mapped_column, relationship, validates

from app.comments.entity_types import COMMENTABLE_ENTITY_TYPES, validate_entity_type
from app.comments.validation import validate_body, validate_deletion_reason
from app.core.database.base import Base
from app.core.database.types import CaseInsensitiveString as String
from app.core.database.types import CaseInsensitiveText as Text

if TYPE_CHECKING:
    from app.external_agents.model import ExternalAgent
    from app.users.model import User


class Comment(Base):
    # A root and its descendants form a conversation without a separate Threads identity.
    __tablename__ = "comments"
    __table_args__ = (
        Index(
            "ix_comments_entity_thread",
            "entity_type",
            "entity_id",
            "parent_id",
            "created_at",
            "id",
        ),
        CheckConstraint(
            "entity_type IN ("
            + ", ".join(repr(value) for value in COMMENTABLE_ENTITY_TYPES)
            + ")",
            name="ck_comments_entity_type",
        ),
        CheckConstraint(
            "(author_id IS NOT NULL) <> (author_agent_id IS NOT NULL)",
            name="ck_comments_one_author",
        ),
        CheckConstraint(
            "(creation_key_hash IS NULL) = (creation_payload_hash IS NULL)",
            name="ck_comments_creation_hashes",
        ),
        UniqueConstraint(
            "author_id", "creation_key_hash", name="uq_comments_user_request"
        ),
        UniqueConstraint(
            "author_agent_id", "creation_key_hash", name="uq_comments_agent_request"
        ),
        CheckConstraint("row_version > 0", name="ck_comments_row_version"),
        CheckConstraint(
            "(body IS NOT NULL AND CHAR_LENGTH(TRIM(body)) BETWEEN 1 AND 10000) OR (body IS NULL AND deleted_at IS NOT NULL)",
            name="ck_comments_body",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String(50, collation="C"), nullable=False)
    entity_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # RESTRICT protects replies from accidental physical parent deletion; moderation updates the row.
    parent_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("comments.id", name="fk_comments_parent", ondelete="RESTRICT"),
        index=True,
    )
    author_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_comments_author", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    author_agent_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "external_agent.id", name="fk_comments_author_agent", ondelete="RESTRICT"
        ),
        index=True,
    )
    # Private retry fingerprints share the comment transaction and are never exposed as content.
    creation_key_hash: Mapped[str | None] = mapped_column(String(64))
    creation_payload_hash: Mapped[str | None] = mapped_column(String(64))
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, active_history=True)
    deleted_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_comments_deleted_by", ondelete="SET NULL"),
        index=True,
    )
    deletion_reason: Mapped[str | None] = mapped_column(String(255))
    row_version: Mapped[int] = mapped_column(
        nullable=False, default=1, server_default=text("1")
    )
    # Explicit relationships avoid loading entire trees or User responsibility graphs during pagination.
    parent: Mapped["Comment | None"] = relationship(
        remote_side="Comment.id",
        foreign_keys=[parent_id],
        lazy="raise",
        passive_deletes="all",
    )
    author: Mapped["User | None"] = relationship(foreign_keys=[author_id], lazy="raise")

    author_agent: Mapped["ExternalAgent | None"] = relationship(
        foreign_keys=[author_agent_id], lazy="raise"
    )

    @validates("entity_type")
    def validate_type(self, key: str, value: str) -> str:
        # Reuse the established catalogue identity vocabulary while excluding unsupported discussions.
        return validate_entity_type(value)

    @validates("body")
    def validate_content(self, key: str, value: str | None) -> str | None:
        # A NULL body is reserved for erased tombstones; the database rejects NULL active content.
        return validate_body(value) if value is not None else None

    @validates("deletion_reason")
    def validate_reason(self, key: str, value: str | None) -> str | None:
        # Keep optional moderation explanations within the persisted limit.
        return validate_deletion_reason(value)


@event.listens_for(Comment, "before_insert")
@event.listens_for(Comment, "after_insert")
@event.listens_for(Comment, "before_update")
def protect_identity(_mapper: Mapper, _connection: object, comment: Comment) -> None:
    # Check again after insertion once an AUTO_INCREMENT identity is known; failure rolls back the flush.
    if (comment.author_id is None) == (comment.author_agent_id is None):
        raise ValueError("A comment requires exactly one human or agent author")
    if comment.id is not None and comment.parent_id == comment.id:
        raise ValueError("A comment cannot reply to itself")
    state = inspect(comment)
    if state.persistent:
        # Existing discussions cannot be moved or reparented through normal persistence writes.
        if any(
            state.attrs[field].history.has_changes()
            for field in (
                "entity_type",
                "entity_id",
                "parent_id",
                "author_id",
                "author_agent_id",
                "creation_key_hash",
                "creation_payload_hash",
            )
        ):
            raise ValueError("Comment target, parent and author are immutable")
        was_deleted = state.attrs.deleted_at.history.deleted
        if comment.deleted_at is None and any(
            value is not None for value in was_deleted
        ):
            raise ValueError(
                "Deleted comments cannot be restored through normal ORM writes"
            )
        if (
            comment.deleted_at is not None
            or any(value is not None for value in was_deleted)
        ) and state.attrs.body.history.has_changes():
            raise ValueError("Deleted comment content cannot be edited")
