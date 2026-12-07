"""Actual demo seeds, histories and permissions on isolated PostgreSQL with rollback fixtures."""

from collections import Counter
from dataclasses import replace
from datetime import timedelta
from typing import cast
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.comments import repository, service
from app.comments.models import Comment, CommentRevision
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.tags.authorization import can_assign_tags
from app.tags.targets import TagTarget
from app.users.model import User
from scripts.reference_comments import Message, conversations
from scripts.seed_comments import BUSINESS_TYPES, seed_comments
from scripts.seed_reference_data import DOMAINS, username
from scripts.seed_reference_data import seed as seed_reference
from tests.scripts.test_tag_seeds_mysql import db as seed_db
from tests.scripts.test_tag_seeds_mysql import prepare

# Reuse the authoritative seed test transaction rather than establishing another reset mechanism.
db = seed_db
pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires a fresh isolated PostgreSQL database ending in _test",
)


def snapshot(db: Session) -> tuple:
    # Identity, content, versions and timestamps must all survive reruns unchanged.
    rows = tuple(
        db.execute(
            select(
                Comment.id,
                Comment.parent_id,
                Comment.body,
                Comment.row_version,
                Comment.created_at,
                Comment.updated_at,
                Comment.deleted_at,
                Comment.deleted_by,
            ).order_by(Comment.id)
        ).all()
    )
    revisions = tuple(
        db.execute(
            select(
                CommentRevision.id,
                CommentRevision.comment_id,
                CommentRevision.body,
                CommentRevision.revision_number,
                CommentRevision.created_at,
            ).order_by(CommentRevision.id)
        ).all()
    )
    return rows, revisions


def test_complete_plan_rerun_threads_histories_and_public_placeholders(
    db: Session,
) -> None:
    # Product integration creates business discussions; the final phase adds only declared technical targets.
    prepare(db)
    with db.begin():
        assert seed_comments(db).comments == 100
    with db.begin():
        rows = list(db.scalars(select(Comment)))
        revisions = list(db.scalars(select(CommentRevision)))
        assert len(rows) == 241 and len(revisions) == 18
        assert Counter(row.entity_type for row in rows) == dict(
            data_product=27, use_case=34, business_term=80, data_asset=100
        )
        assert sum(row.parent_id is None for row in rows) == 148
        by_id = {row.id: row for row in rows}
        for row in rows:
            author = db.get(User, row.author_id)
            assert author is not None
            entity = service.target(db, author, row.entity_type, row.entity_id)
            if row.parent_id:
                parent = by_id[row.parent_id]
                assert (parent.entity_type, parent.entity_id) == (
                    row.entity_type,
                    row.entity_id,
                )
                assert parent.created_at < row.created_at
            if row.deleted_at:
                moderator = db.get(User, row.deleted_by)
                assert moderator is not None and can_assign_tags(
                    db, moderator, cast(TagTarget, entity)
                )
                assert row.row_version == 2 and row.deleted_at == row.updated_at
                public = service.read_comment(db, author, row.id)
                assert (
                    public.body is None
                    and public.reply_count == 1
                    and not public.can_edit
                )
            else:
                assert row.body
        for revision in revisions:
            row = by_id[revision.comment_id]
            assert revision.revision_number == 1 and row.row_version == 2
            assert row.author_id == revision.edited_by
            assert revision.created_at == row.updated_at > row.created_at
            assert revision.body != row.body
        before = snapshot(db)
    with db.begin():
        assert seed_comments(db).comments == 0
        assert snapshot(db) == before
    # Exercise the public HTTP serializer as well as the underlying masked projection.
    with db.begin():
        deleted = next(row for row in rows if row.deleted_at)
        actor = db.get(User, deleted.author_id)
        assert actor is not None
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: actor
        try:
            with TestClient(app) as client:
                response = client.get(
                    f"/api/comments/entities/{deleted.entity_type}/{deleted.entity_id}"
                )
                assert response.status_code == 200, response.text
                public = next(
                    item
                    for item in response.json()["items"]
                    if item["id"] == deleted.id
                )
                assert deleted.body is not None
                assert public["body"] is None and deleted.body not in response.text
                replies = client.get(f"/api/comments/{deleted.id}/replies")
                assert replies.status_code == 200 and len(replies.json()["items"]) == 1
        finally:
            app.dependency_overrides.clear()


def test_manual_edits_and_additional_discussions_are_preserved(db: Session) -> None:
    # Existing history proves seeded origin after a normal author edit; unrelated discussions remain untouched.
    prepare(db)
    with db.begin():
        seed_comments(db)
        row = db.scalar(
            select(Comment).where(Comment.deleted_at.is_(None)).order_by(Comment.id)
        )
        assert row is not None and row.author_id is not None
        repository.edit_comment(
            db,
            row.id,
            "Consumer clarification retained by a human editor.",
            row.author_id,
            row.row_version,
        )
        manual = Comment(
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            author_id=row.author_id,
            body="A separately created onboarding discussion.",
            created_at=row.created_at + timedelta(seconds=13),
        )
        repository.insert_comment(db, manual)
        before = snapshot(db)
    with db.begin():
        result = seed_comments(db)
        assert result.comments == result.revisions == result.deleted == 0
        assert snapshot(db) == before


def test_missing_dependencies_and_denied_moderator_fail_clearly(db: Session) -> None:
    # Preflight refuses absent reference data and never grants moderation merely to populate an example.
    with pytest.raises(RuntimeError, match="Data Domain"), db.begin():
        seed_comments(db)
    prepare(db)
    with patch("scripts.seed_comments.can_assign_tags", return_value=False):
        with pytest.raises(RuntimeError, match="governance authority"), db.begin():
            seed_comments(db)
    with db.begin():
        assert db.scalar(select(func.count()).select_from(Comment)) == 141
        # Business discussion already exists; suspend an author whose technical discussion is still missing.
        technical = next(
            item for item in conversations() if item.entity_type.value == "data_asset"
        )
        author = db.scalar(
            select(User).where(
                User.username
                == username(
                    next(
                        domain
                        for domain in DOMAINS
                        if domain.key == technical.author_domain
                    ),
                    technical.messages[0].author,
                )
            )
        )
        assert author is not None
        author.is_disabled = True
    with pytest.raises(RuntimeError, match="enabled reference user"), db.begin():
        seed_comments(db)


def test_suspended_participants_do_not_invalidate_existing_discussions(
    db: Session,
) -> None:
    # Historical authorship and moderation remain intact after fictional accounts are suspended.
    prepare(db)
    with db.begin():
        seed_comments(db)
        before = snapshot(db)
        for user in db.scalars(select(User).where(User.role == "guest")):
            user.is_disabled = True
    with db.begin():
        result = seed_comments(db)
        assert result.comments == result.revisions == result.deleted == 0
        assert snapshot(db) == before


def test_late_failure_rolls_back_discussions_and_histories(db: Session) -> None:
    # The surrounding seed transaction rolls back early inserts too, while earlier committed seed phases survive.
    prepare(db)
    original = repository.insert_comment
    calls = 0

    def fail_late(session: Session, comment: Comment) -> None:
        # Fail after a complete asset conversation already staged its history.
        nonlocal calls
        calls += 1
        if calls == 8:
            raise RuntimeError("injected late failure")
        original(session, comment)

    with patch(
        "scripts.seed_comments.repository.insert_comment", side_effect=fail_late
    ):
        with pytest.raises(RuntimeError, match="late failure"), db.begin():
            seed_comments(db)
    with db.begin():
        assert db.scalar(select(func.count()).select_from(Comment)) == 141
        assert db.scalar(select(func.count()).select_from(CommentRevision)) == 13
        assert seed_comments(db).comments == 100


def test_missing_business_entity_fails_clearly(
    db: Session,
) -> None:
    # Missing Product definitions are diagnosed before any partial discussion can be written.
    seed_reference(db)
    with pytest.raises(RuntimeError, match="Demo seed expected one"), db.begin():
        seed_comments(db, BUSINESS_TYPES)


def test_anchor_collision_and_deleted_parent_never_overwrite_discussions(
    db: Session,
) -> None:
    # Timestamp anchors are not permission to adopt unrelated content, nor to reply to moderated parents.
    prepare(db)
    with db.begin():
        row = db.scalar(select(Comment).where(Comment.parent_id.is_(None)))
        assert row is not None
        collision = Comment(
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            author_id=row.author_id,
            parent_id=None,
            body="An unrelated comment in the same timestamp slot.",
            created_at=row.created_at,
            updated_at=row.created_at,
        )
        repository.insert_comment(db, collision)
        before = snapshot(db)
    with (
        pytest.raises(RuntimeError, match="Ambiguous Comments seed anchor"),
        db.begin(),
    ):
        seed_comments(db)
    with db.begin():
        assert snapshot(db) == before
    # Restrict the plan to a different, moderated conversation without removing any existing rows.
    item = next(
        item for item in conversations() if item.key == "case:country-withdrawn-note"
    )
    extended = replace(
        item,
        messages=(
            *item.messages,
            Message(
                "later-reply",
                2,
                "A new reply must not be added to a removed parent.",
                "old-note",
                30,
            ),
        ),
    )
    with patch("scripts.seed_comments.conversations", return_value=(extended,)):
        with pytest.raises(RuntimeError, match="deleted parent"), db.begin():
            seed_comments(db)
    with db.begin():
        assert snapshot(db) == before
