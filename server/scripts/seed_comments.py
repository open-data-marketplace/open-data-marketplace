"""Add source-defined conversations after reference, Product and Unity Catalog demo seeds."""

import argparse
from dataclasses import dataclass
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from typing import cast

from app.audit.service import set_audit_actor
from app.comments import repository, revision_repository, service
from app.comments.entity_types import COMMENTABLE_ENTITY_TYPES
from app.comments.models import Comment, CommentRevision
from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.tags.authorization import can_assign_tags
from app.tags.entity_types import TagEntityType
from app.tags.targets import TagTarget
from app.users.model import User
from scripts.reference_comments import (
    Conversation,
    conversations,
    validate_conversations,
)
from scripts.seed_tags import resolve_target

BUSINESS_TYPES = tuple(
    TagEntityType(kind)
    for kind in COMMENTABLE_ENTITY_TYPES
    if kind not in {TagEntityType.DATA_ASSET, "data_issue"}
)


@dataclass(frozen=True)
class CommentSeedResult:
    # Counts describe additions in this execution; reruns legitimately report no changes.
    comments: int = 0
    revisions: int = 0
    deleted: int = 0


def _dependencies(
    db: Session, plan: tuple[Conversation, ...]
) -> tuple[dict[str, int], dict[tuple[str, int], User]]:
    # Source definitions declare the exact users and scoped entity keys; no database inventory is used.
    from scripts.seed_reference_data import DOMAINS, username

    definitions = {domain.key: domain for domain in DOMAINS}
    domains: dict[str, int] = {}
    people: dict[tuple[str, int], User] = {}
    for key in sorted({item.author_domain for item in plan}):
        definition = definitions[key]
        matches = list(
            db.scalars(select(Domain.id).where(Domain.name == definition.name))
        )
        if len(matches) != 1:
            raise RuntimeError(
                f"Comments seed expected one Data Domain {definition.name!r}; run scripts.seed_reference_data first."
            )
        domains[key] = matches[0]
        slots = {
            message.author
            for item in plan
            if item.author_domain == key
            for message in item.messages
        }
        slots.update(
            message.moderator
            for item in plan
            if item.author_domain == key
            for message in item.messages
            if message.moderator is not None
        )
        for slot in sorted(slots):
            name = username(definition, slot)
            users = list(db.scalars(select(User).where(User.username == name)))
            if len(users) != 1:
                raise RuntimeError(
                    f"Comments seed requires reference user {name!r}; run scripts.seed_reference_data first."
                )
            people[(key, slot)] = users[0]
    targets: dict[str, int] = {}
    # Lock in a stable target order so concurrent seed runs cannot duplicate timestamp anchors.
    for item in sorted(
        plan, key=lambda item: (item.entity_type, item.scope, item.name, item.key)
    ):
        identity = resolve_target(db, item.entity_type, item.scope, item.name, domains)
        try:
            for slot in sorted({message.author for message in item.messages}):
                # Existing attribution survives suspension; disabled participants cannot create new discussion.
                if people[(item.author_domain, slot)].is_disabled:
                    continue
                service.target(
                    db,
                    people[(item.author_domain, slot)],
                    item.entity_type.value,
                    identity,
                    lock=True,
                )
            for message in item.messages:
                if message.moderator is not None:
                    actor = people[(item.author_domain, message.moderator)]
                    if actor.is_disabled:
                        continue
                    entity = service.target(db, actor, item.entity_type.value, identity)
                    if not can_assign_tags(db, actor, cast(TagTarget, entity)):
                        raise RuntimeError(
                            f"Comments seed moderator {actor.username!r} has no governance authority for {item.key}."
                        )
        except HTTPException as error:
            raise RuntimeError(
                f"Comments seed participant cannot read {item.key}; restore the declared reference permissions."
            ) from error
        targets[item.key] = identity
    return targets, people


def seed_comments(
    db: Session,
    entity_types: tuple[TagEntityType, ...] = tuple(
        TagEntityType(kind) for kind in COMMENTABLE_ENTITY_TYPES if kind != "data_issue"
    ),
) -> CommentSeedResult:
    # The caller owns commit/rollback; preflight permissions and dependencies before staging any discussions.
    validate_conversations()
    plan = tuple(item for item in conversations() if item.entity_type in entity_types)
    targets, people = _dependencies(db, plan)
    created = revisions = deleted = 0
    for item in plan:
        parents: dict[str, Comment] = {}
        fresh: dict[str, Comment] = {}
        for message in item.messages:
            actor = people[(item.author_domain, message.author)]
            parent = parents[message.parent] if message.parent else None
            original = message.previous_body or message.body
            matches = list(
                db.scalars(
                    select(Comment)
                    .where(
                        Comment.entity_type == item.entity_type.value,
                        Comment.entity_id == targets[item.key],
                        Comment.author_id == actor.id,
                        Comment.parent_id == (parent.id if parent else None),
                        Comment.created_at == item.created_at(message),
                    )
                    .with_for_update(of=Comment)
                )
            )
            if len(matches) > 1:
                raise RuntimeError(
                    f"Ambiguous Comments seed anchor: {item.key}/{message.key}; no discussions were overwritten."
                )
            if matches:
                row = matches[0]
                history = db.scalar(
                    select(CommentRevision.id)
                    .where(
                        CommentRevision.comment_id == row.id,
                        CommentRevision.body == original,
                    )
                    .limit(1)
                )
                if (
                    row.body != original
                    and row.body != message.body
                    and history is None
                ):
                    raise RuntimeError(
                        f"Unrecognised Comments seed anchor: {item.key}/{message.key}; retain the existing discussion and resolve the collision explicitly."
                    )
            else:
                participants = [actor]
                if message.moderator is not None:
                    participants.append(people[(item.author_domain, message.moderator)])
                disabled = next(
                    (person for person in participants if person.is_disabled), None
                )
                if disabled is not None:
                    raise RuntimeError(
                        f"Comments seed requires enabled reference user {disabled.username!r} "
                        f"for new discussion {item.key}/{message.key}; existing history was preserved."
                    )
                if parent is not None and parent.deleted_at is not None:
                    raise RuntimeError(
                        f"Comments seed cannot add a new reply to a deleted parent: {item.key}/{message.key}."
                    )
                set_audit_actor(db, actor)
                row = Comment(
                    entity_type=item.entity_type.value,
                    entity_id=targets[item.key],
                    author_id=actor.id,
                    parent_id=parent.id if parent else None,
                    body=original,
                    created_at=item.created_at(message),
                    updated_at=item.created_at(message),
                )
                repository.insert_comment(db, row)
                fresh[message.key] = row
                created += 1
            parents[message.key] = row
        # Demonstrate history and moderation only on newly inserted rows; never replay changes over manual edits.
        for message in item.messages:
            row = fresh.get(message.key)
            if row is None:
                continue
            if message.previous_body is not None:
                actor = people[(item.author_domain, message.author)]
                edited_at = item.created_at(message) + timedelta(hours=2)
                set_audit_actor(db, actor)
                revision_repository.add_revision(
                    db,
                    CommentRevision(
                        comment_id=row.id,
                        revision_number=row.row_version,
                        body=message.previous_body,
                        edited_by=actor.id,
                        created_at=edited_at,
                        updated_at=edited_at,
                    ),
                )
                row.body = message.body
                row.row_version += 1
                row.updated_at = edited_at
                db.flush()
                revisions += 1
            if message.moderator is not None:
                moderator = people[(item.author_domain, message.moderator)]
                set_audit_actor(db, moderator)
                deleted_at = item.created_at(message) + timedelta(hours=4)
                row.deleted_at = deleted_at
                row.deleted_by = moderator.id
                row.deletion_reason = (
                    "Superseded demo guidance; retain the corrected reply for context."
                )
                row.updated_at = deleted_at
                row.row_version += 1
                db.flush()
                deleted += 1
    return CommentSeedResult(created, revisions, deleted)


def main() -> None:
    # Match the existing explicit development-database acknowledgement before any connection or mutation.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development-database", required=True)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if args.development_database != engine.url.database:
        raise SystemExit("Development database acknowledgement does not match DB_NAME.")
    if not args.confirm:
        raise SystemExit("Re-run with --confirm to add demo conversations.")
    with SessionLocal() as db, db.begin():
        result = seed_comments(db)
    print(
        f"Created {result.comments} Comments, {result.revisions} revisions and {result.deleted} soft-deletion examples."
    )


if __name__ == "__main__":
    main()
