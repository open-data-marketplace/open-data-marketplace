"""Discussion storage primitives; future services provide visibility, authority and commits."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, aliased
from sqlalchemy.orm.exc import StaleDataError

from app.comments.entity_types import validate_entity_type
from app.comments.models import Comment, CommentRevision
from app.comments.revision_repository import add_revision
from app.comments.validation import validate_body, validate_deletion_reason
from app.external_agents.model import ExternalAgent
from app.users.model import User


@dataclass(frozen=True)
class CommentView:
    # Public-facing persistence projections never contain deleted body or private moderation reasons.
    id: int
    entity_type: str
    entity_id: int
    parent_id: int | None
    author_id: int | None
    author_name: str
    body: str | None
    deleted_at: datetime | None
    row_version: int
    created_at: datetime
    updated_at: datetime
    reply_count: int
    author_agent_id: int | None = None


def insert_comment(db: Session, comment: Comment) -> None:
    # Parent existence is protected by FK; service-level target/cycle checks are still required before insertion.
    db.add(comment)
    db.flush()


def get_for_update(db: Session, comment_id: int) -> Comment | None:
    # Mutation callers need current private content under a lock, after checking their authority.
    return db.scalar(
        select(Comment)
        .where(Comment.id == comment_id)
        .with_for_update(of=Comment)
        .execution_options(populate_existing=True)
    )


def _editable(db: Session, comment_id: int, expected_version: int) -> Comment:
    # Use the existing explicit row_version convention without coupling persistence to HTTP errors.
    comment = get_for_update(db, comment_id)
    if comment is None:
        raise LookupError("Comment not found")
    if comment.row_version != expected_version:
        raise StaleDataError("Comment was changed by someone else")
    if comment.deleted_at is not None:
        raise ValueError("Deleted comments cannot be edited or deleted again")
    return comment


def edit_comment(
    db: Session, comment_id: int, body: str, edited_by: int, expected_version: int
) -> Comment:
    # Preserve each previous body in the same caller-owned transaction as the replacement.
    body = validate_body(body)
    comment = _editable(db, comment_id, expected_version)
    if body == comment.body:
        return comment
    if comment.body is None:
        raise ValueError("Active comment has no body")
    add_revision(
        db,
        CommentRevision(
            comment_id=comment.id,
            revision_number=comment.row_version,
            body=comment.body,
            edited_by=edited_by,
        ),
    )
    comment.body = body
    comment.row_version += 1
    db.flush()
    return comment


def soft_delete_comment(
    db: Session,
    comment_id: int,
    deleted_by: int,
    expected_version: int,
    reason: str | None = None,
) -> Comment:
    # Moderation retains identity and replies; readers receive a tombstone rather than stored content.
    reason = validate_deletion_reason(reason)
    comment = _editable(db, comment_id, expected_version)
    comment.deleted_at = datetime.now(UTC).replace(tzinfo=None)
    comment.deleted_by = deleted_by
    comment.deletion_reason = reason
    comment.row_version += 1
    db.flush()
    return comment


def list_comments(
    db: Session,
    entity_type: str,
    entity_id: int,
    parent_id: int | None = None,
    *,
    offset: int = 0,
    limit: int = 25,
    newest_first: bool = False,
) -> tuple[list[CommentView], int]:
    # One count and one joined page fetch authors and immediate reply counts, including deleted parents.
    entity_type = validate_entity_type(entity_type)
    if offset < 0 or not 1 <= limit <= 100:
        raise ValueError(
            "Comment pagination requires offset >= 0 and limit between 1 and 100"
        )
    conditions = (
        Comment.entity_type == entity_type,
        Comment.entity_id == entity_id,
        Comment.parent_id == parent_id,
    )
    total = db.scalar(select(func.count()).select_from(Comment).where(*conditions)) or 0
    ordering = (
        (Comment.created_at.desc(), Comment.id.desc())
        if newest_first
        else (Comment.created_at, Comment.id)
    )
    statement = (
        _view_statement()
        .where(*conditions)
        .order_by(*ordering)
        .offset(offset)
        .limit(limit)
    )
    rows = db.execute(statement).mappings()
    return [CommentView(**dict(row)) for row in rows], total


def get_view(
    db: Session, comment_id: int, *, current: bool = False
) -> CommentView | None:
    # Reuse the masked projection for mutation responses and conflict recovery.
    statement = _view_statement().where(Comment.id == comment_id)
    # Mutation retries need the committed winner even if authentication opened an older read snapshot.
    row = (
        db.execute(statement.with_for_update(of=Comment) if current else statement)
        .mappings()
        .first()
    )
    return CommentView(**dict(row)) if row is not None else None


def _view_statement():
    # Author metadata and child counts remain one SQL projection for single and paginated reads.
    child = aliased(Comment)
    replies = (
        select(func.count())
        .where(
            child.parent_id == Comment.id,
            child.entity_type == Comment.entity_type,
            child.entity_id == Comment.entity_id,
        )
        .correlate(Comment)
        .scalar_subquery()
    )
    # The SQL projection masks content before materializing rows and does not load User secrets.
    human_name = func.coalesce(
        func.nullif(
            func.trim(
                func.concat(
                    func.coalesce(User.firstname, ""),
                    " ",
                    func.coalesce(User.lastname, ""),
                )
            ),
            "",
        ),
        func.nullif(User.display_name, ""),
        User.username,
    )
    author_name = case(
        (
            Comment.author_agent_id.is_not(None),
            func.coalesce(
                func.nullif(func.trim(ExternalAgent.name), ""), "External Agent"
            ),
        ),
        else_=human_name,
    )
    statement = (
        select(
            Comment.id,
            Comment.entity_type,
            Comment.entity_id,
            Comment.parent_id,
            Comment.author_id,
            Comment.author_agent_id,
            author_name.label("author_name"),
            case((Comment.deleted_at.is_(None), Comment.body), else_=None).label(
                "body"
            ),
            Comment.deleted_at,
            Comment.row_version,
            Comment.created_at,
            Comment.updated_at,
            replies.label("reply_count"),
        )
        .outerjoin(User, User.id == Comment.author_id)
        .outerjoin(ExternalAgent, ExternalAgent.id == Comment.author_agent_id)
    )
    return statement


def count_comments(
    db: Session, entity_type: str, entity_id: int, *, include_deleted: bool = False
) -> int:
    # Counts include all nesting levels; callers decide whether tombstones belong in their headline count.
    conditions = [
        Comment.entity_type == validate_entity_type(entity_type),
        Comment.entity_id == entity_id,
    ]
    if not include_deleted:
        conditions.append(Comment.deleted_at.is_(None))
    return db.scalar(select(func.count()).select_from(Comment).where(*conditions)) or 0


def count_replies(db: Session, comment_ids: list[int]) -> dict[int, int]:
    # Batch immediate-child counts avoid one lookup per row when building a discussion outline.
    if not comment_ids:
        return {}
    counts = dict.fromkeys(comment_ids, 0)
    for parent_id, count in db.execute(
        select(Comment.parent_id, func.count())
        .where(Comment.parent_id.in_(comment_ids))
        .group_by(Comment.parent_id)
    ):
        if parent_id is not None:
            counts[parent_id] = count
    return counts
