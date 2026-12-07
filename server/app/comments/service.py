"""Checked discussion workflows built on existing visibility, governance and transaction policies."""

import hashlib
import json
from dataclasses import asdict
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.principal import AgentPrincipal, Principal
from app.business_terms.models.term import BusinessTerm
from app.comments import repository
from app.comments.entity_types import validate_entity_type
from app.comments.models import Comment, CommentRevision
from app.comments.schemas import (
    CommentAuthor,
    CommentCreate,
    CommentPage,
    CommentPatch,
    CommentResponse,
)
from app.core.database.row_version import check_row_version
from app.critical_data_elements.model import CriticalDataElement
from app.data_issues.authorization import DataIssuePermission
from app.data_issues.model import DataIssue
from app.data_issues.service import checked_comment_issue, permissions
from app.external_agents.model import ExternalAgent
from app.external_agents.permissions import require_tool
from app.tags.authorization import authorize_tag_assignment, can_assign_tags
from app.tags.entity_types import TagEntityType
from app.tags.targets import TagTarget
from app.users.model import User


def can_moderate_target(
    db: Session, actor: Principal, entity: TagTarget | DataIssue
) -> bool:
    # Retired designations still need scoped discussion moderation; retiring metadata does not erase that responsibility.
    if isinstance(actor, AgentPrincipal):
        return False
    if isinstance(entity, BusinessTerm):
        # Archival locks catalogue metadata, not the responsibility to moderate retained discussions.
        return policy.can_manage_business_term(db, entity, actor)
    if isinstance(entity, DataIssue):
        return permissions(db, actor, entity)[DataIssuePermission.MANAGE]
    if isinstance(entity, CriticalDataElement):
        from app.critical_data_elements.service import require_manage

        try:
            require_manage(db, actor, entity.data_domain_id)
        except HTTPException as error:
            if error.status_code == 403:
                return False
            raise
        return True
    return can_assign_tags(db, actor, entity)


def target(
    db: Session, actor: Principal, kind: str, identity: int, *, lock: bool = False
):
    # Reuse private-glossary visibility and existing governance/custody policies without introducing RBAC.
    if not isinstance(actor, (User, AgentPrincipal)) or (
        isinstance(actor, User) and (not actor.id or actor.is_disabled)
    ):
        raise HTTPException(401, "An enabled authenticated principal is required")
    if isinstance(actor, AgentPrincipal) and kind != "data_issue":
        raise HTTPException(403, "Independent discussion is limited to Data Issues")
    try:
        validate_entity_type(kind)
    except ValueError:
        raise HTTPException(422, "Unsupported comment entity type") from None
    if kind == "data_issue":
        return checked_comment_issue(db, actor, identity, lock=lock)
    assert isinstance(actor, User)
    entity = authorize_tag_assignment(db, actor, TagEntityType(kind), identity, "read")
    if lock:
        entity = db.get(
            type(entity),
            identity,
            with_for_update={"of": type(entity)},
            populate_existing=True,
        )
        if entity is None:
            raise HTTPException(404, "Entity not found")
    return entity


def checked_comment(
    db: Session, actor: Principal, identity: int, *, lock: bool = False
):
    # Hidden and missing targets use the existing indistinguishable 404 contract, including direct IDs.
    comment = db.get(Comment, identity)
    if comment is None:
        raise HTTPException(404, "Comment not found")
    try:
        entity = target(db, actor, comment.entity_type, comment.entity_id, lock=lock)
    except HTTPException as error:
        if error.status_code == 404:
            raise HTTPException(404, "Comment not found") from None
        raise
    if lock:
        comment = repository.get_for_update(db, identity)
        if comment is None:
            raise HTTPException(404, "Comment not found")
    return comment, entity


def comment_author(row: repository.CommentView) -> CommentAuthor:
    # Broken historical identity must be investigated, never replaced with a fabricated author.
    identity = row.author_agent_id if row.author_agent_id is not None else row.author_id
    if identity is None:
        raise HTTPException(503, "Comment authorship is unavailable")
    return CommentAuthor(
        type="agent" if row.author_agent_id is not None else "user",
        id=identity,
        display_name=row.author_name,
    )


def representations(
    db: Session,
    actor: Principal,
    rows: list[repository.CommentView],
    can_moderate: bool,
) -> list[CommentResponse]:
    # Batch edited-state lookup; authors and immediate-child counts already came from one masked query.
    edited = (
        set(
            db.scalars(
                select(CommentRevision.comment_id)
                .where(CommentRevision.comment_id.in_([row.id for row in rows]))
                .distinct()
            )
        )
        if rows
        else set()
    )
    return [
        CommentResponse(
            **asdict(row),
            edited=row.id in edited,
            author=comment_author(row),
            can_edit=isinstance(actor, User)
            and row.author_id == actor.id
            and row.deleted_at is None,
            can_reply=row.deleted_at is None,
            can_delete=can_moderate and row.deleted_at is None,
        )
        for row in rows
    ]


def read_comment(
    db: Session, actor: Principal, identity: int, *, current: bool = False
) -> CommentResponse:
    # Single reads support conflict recovery without revealing private retained bodies.
    comment, entity = checked_comment(db, actor, identity, lock=current)
    row = repository.get_view(db, comment.id, current=current)
    if row is None:
        raise HTTPException(404, "Comment not found")
    return representations(db, actor, [row], can_moderate_target(db, actor, entity))[0]


def list_comments(
    db: Session,
    actor: User,
    kind: str,
    identity: int,
    parent_id: int | None,
    offset: int,
    limit: int,
) -> CommentPage:
    # Authorize before counts/pagination; deleted parents remain readable to preserve their existing replies.
    entity = target(db, actor, kind, identity)
    rows, total = repository.list_comments(
        db,
        kind,
        identity,
        parent_id,
        offset=offset,
        limit=limit,
        newest_first=parent_id is None,
    )
    name = (
        f"{actor.firstname} {actor.lastname}".strip()
        or actor.display_name
        or actor.username
    )
    return CommentPage(
        items=representations(db, actor, rows, can_moderate_target(db, actor, entity)),
        total=total,
        comment_count=repository.count_comments(db, kind, identity),
        can_post=True,
        viewer_id=actor.id,
        viewer_name=name,
    )


def commit(db: Session) -> None:
    # Audit, snapshots and discussion changes commit together and return sanitized conflict errors.
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "The discussion changed. Reload it and try again."
        ) from None


def create_comment(
    db: Session,
    actor: Principal,
    kind: str,
    identity: int,
    data: CommentCreate,
    *,
    request_key: UUID | None = None,
) -> CommentResponse:
    """Use the same checked, atomic discussion operation for human and MCP comments."""
    if not isinstance(actor, (User, AgentPrincipal)):
        raise HTTPException(401, "An authenticated principal is required")
    data = CommentCreate.model_validate(data.model_dump())
    key = (
        hashlib.sha256(str(request_key).encode()).hexdigest()
        if request_key is not None
        else None
    )
    payload = (
        hashlib.sha256(
            json.dumps(
                [kind, identity, data.model_dump()],
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        if key
        else None
    )
    try:
        # Stable caller locks reuse the issue mutation retry convention across tokens and workers.
        if isinstance(actor, AgentPrincipal):
            require_tool(actor, "data_issue_add_comment", None)
        if request_key is not None or isinstance(actor, AgentPrincipal):
            model = ExternalAgent if isinstance(actor, AgentPrincipal) else User
            principal_id = (
                actor.agent_id if isinstance(actor, AgentPrincipal) else actor.id
            )
            current = db.scalar(
                select(model)
                .where(model.id == principal_id)
                .with_for_update(of=model)
                .execution_options(populate_existing=True)
            )
            if current is None or (isinstance(current, User) and current.is_disabled):
                raise HTTPException(401, "Caller is unavailable")
            if isinstance(actor, AgentPrincipal):
                assert isinstance(current, ExternalAgent)
                if (
                    not current.enabled
                    or current.domain_id != actor.domain_id
                    or current.domain_role != actor.domain_role
                    or "data_issue_add_comment" not in current.permissions
                ):
                    raise HTTPException(403, "Caller authority changed")
        target(db, actor, kind, identity, lock=True)
        if key is not None:
            ownership = (
                Comment.author_agent_id == actor.agent_id
                if isinstance(actor, AgentPrincipal)
                else Comment.author_id == actor.id
            )
            saved = db.scalar(
                select(Comment)
                .where(ownership, Comment.creation_key_hash == key)
                .with_for_update(of=Comment)
                .execution_options(populate_existing=True)
            )
            if saved is not None:
                if saved.creation_payload_hash != payload:
                    raise HTTPException(
                        409, "Request key conflicts with the saved comment"
                    )
                result = read_comment(db, actor, saved.id, current=True)
                commit(db)
                return result
        parent_id = data.parent_id
        visited: set[int] = set()
        while parent_id is not None:
            # Validate ancestors iteratively so malformed imported chains cannot introduce cyclic discussions.
            if parent_id in visited:
                raise HTTPException(409, "This conversation cannot accept replies")
            visited.add(parent_id)
            parent = repository.get_for_update(db, parent_id)
            if (
                parent is None
                or parent.entity_type != kind
                or parent.entity_id != identity
            ):
                raise HTTPException(404, "Parent comment not found")
            if parent_id == data.parent_id and parent.deleted_at is not None:
                raise HTTPException(409, "Replies cannot be added to deleted comments")
            parent_id = parent.parent_id
        set_audit_actor(db, actor)
        comment = Comment(
            entity_type=kind,
            entity_id=identity,
            parent_id=data.parent_id,
            author_id=actor.id if isinstance(actor, User) else None,
            author_agent_id=actor.agent_id
            if isinstance(actor, AgentPrincipal)
            else None,
            body=data.body,
            creation_key_hash=key,
            creation_payload_hash=payload,
        )
        repository.insert_comment(db, comment)
        result = read_comment(db, actor, comment.id, current=True)
        commit(db)
        return result
    except Exception:
        # Validation, projection, flush and audit failures must never leave a partial posted comment.
        db.rollback()
        raise


def version(current: int, expected: int | None) -> None:
    # Keep shared precondition validation, adapting stale edits to this discussion API's 409 contract.
    try:
        check_row_version(current, expected, "comment")
    except HTTPException as error:
        if error.status_code == 412:
            raise HTTPException(
                409,
                "This comment changed. Reload the saved version before editing again.",
            ) from None
        raise


def update_comment(
    db: Session, actor: User, identity: int, body: str, expected: int | None
) -> CommentResponse:
    # Governance roles may moderate others' words but can never rewrite them.
    comment, _entity = checked_comment(db, actor, identity, lock=True)
    if comment.author_id != actor.id:
        raise HTTPException(403, "Only the author can edit this comment")
    version(comment.row_version, expected)
    if comment.deleted_at is not None:
        raise HTTPException(409, "Deleted comments cannot be edited")
    try:
        body = CommentPatch(body=body).body
    except ValidationError:
        raise HTTPException(
            422, "Comment text must be valid and no longer than 5000 characters"
        ) from None
    set_audit_actor(db, actor)
    try:
        repository.edit_comment(db, identity, body, actor.id, comment.row_version)
        commit(db)
    except (IntegrityError, StaleDataError):
        db.rollback()
        raise HTTPException(
            409, "The comment changed. Reload it and try again."
        ) from None
    return read_comment(db, actor, identity)


def delete_comment(
    db: Session, actor: User, identity: int, reason: str | None, expected: int | None
) -> CommentResponse:
    # Reuse exact Data Domain governance and inherited Application Domain custody for moderation.
    comment, entity = checked_comment(db, actor, identity, lock=True)
    if not can_moderate_target(db, actor, entity):
        raise HTTPException(403, "You cannot moderate this discussion")
    version(comment.row_version, expected)
    if comment.deleted_at is not None:
        raise HTTPException(409, "This comment was already deleted")
    set_audit_actor(db, actor)
    try:
        repository.soft_delete_comment(
            db, identity, actor.id, comment.row_version, reason
        )
        commit(db)
    except (IntegrityError, StaleDataError):
        db.rollback()
        raise HTTPException(
            409, "The comment changed. Reload it and try again."
        ) from None
    return read_comment(db, actor, identity)
