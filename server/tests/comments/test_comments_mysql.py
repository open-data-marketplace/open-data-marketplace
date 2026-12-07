"""Real MySQL persistence, immutable history, tombstones and optimistic concurrency."""

from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, event, select, text, update
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.audit.model import AuditRecord
from app.audit.service import set_audit_actor
from app.comments import repository as repo
from app.comments.entity_types import COMMENTABLE_ENTITY_TYPES
from app.comments.models import Comment, CommentRevision
from app.comments.revision_repository import list_revisions
from app.core.database.session import engine
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL database ending in _test; run sequentially",
)


@pytest.fixture(scope="module", autouse=True)
def migrate() -> None:
    # Only opt-in isolated database runs may apply schema migrations.
    command.upgrade(
        Config(str(Path(__file__).resolve().parents[2] / "alembic.ini")), "head"
    )


@pytest.fixture
def db() -> Iterator[Session]:
    # Every scenario rolls back its own data without resetting the shared isolated catalogue.
    with engine.connect() as connection, connection.begin() as transaction:
        with Session(
            bind=connection, join_transaction_mode="create_savepoint"
        ) as session:
            yield session
        transaction.rollback()


@pytest.fixture
def author(db: Session) -> User:
    # Stable attribution is mandatory even though public Comment APIs are not implemented yet.
    user = User(
        username=uuid4().hex,
        password="unused",
        email="comments@example.test",
        firstname="Avery",
        lastname="Example",
    )
    db.add(user)
    db.flush()
    return user


def comment(
    db: Session,
    author: User,
    parent: Comment | None = None,
    kind: str = "data_product",
    entity_id: int = 1,
    body: str = "Initial discussion",
) -> Comment:
    # Persistence fixtures deliberately use polymorphic IDs without inventing target services.
    row = Comment(
        entity_type=kind,
        entity_id=entity_id,
        parent_id=parent.id if parent else None,
        author_id=author.id,
        body=body,
    )
    repo.insert_comment(db, row)
    return row


def test_root_replies_nested_relationships_and_counts(
    db: Session, author: User
) -> None:
    # Unlimited storage depth uses successive parent identities without another Threads table.
    root = comment(db, author)
    reply = comment(db, author, root)
    nested = comment(db, author, reply)
    db.expire_all()
    roots, total = repo.list_comments(db, "data_product", 1)
    assert total == 1 and roots[0].id == root.id and roots[0].reply_count == 1
    assert roots[0].author_name == "Avery Example"
    assert repo.list_comments(db, "data_product", 1, root.id)[0][0].id == reply.id
    assert repo.list_comments(db, "data_product", 1, reply.id)[0][0].id == nested.id
    assert repo.count_comments(db, "data_product", 1) == 3
    assert repo.count_replies(db, [root.id, reply.id, nested.id]) == {
        root.id: 1,
        reply.id: 1,
        nested.id: 0,
    }
    assert repo.count_replies(db, []) == {}
    db.refresh(nested, ["parent"])
    assert nested.parent is reply
    db.refresh(root, ["author"])
    assert root.author is author


@pytest.mark.parametrize("kind", COMMENTABLE_ENTITY_TYPES)
def test_separate_entity_conversations(db: Session, author: User, kind: str) -> None:
    # Identical numeric IDs on different catalogue types must never combine discussions.
    root = comment(db, author, kind=kind)
    comment(db, author, kind=kind, entity_id=2)
    rows, total = repo.list_comments(db, kind, 1)
    assert total == 1 and rows[0].id == root.id


def test_ordering_pagination_and_bounded_query_count(db: Session, author: User) -> None:
    # Equal second-resolution timestamps still produce stable pages ordered by the generated ID.
    roots = [comment(db, author) for _ in range(5)]
    for root in roots:
        root.created_at = datetime(2000, 1, 1)
        comment(db, author, root)
    db.flush()
    queries = []

    def observe(*args: object) -> None:
        # Count round-trips rather than relying on the number of objects in a Session cache.
        queries.append(args)

    event.listen(engine, "before_cursor_execute", observe)
    try:
        page, total = repo.list_comments(db, "data_product", 1, offset=2, limit=2)
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert total == 5 and [row.id for row in page] == [row.id for row in roots[2:4]]
    assert all(row.reply_count == 1 for row in page)
    assert len(queries) == 2
    with pytest.raises(ValueError):
        repo.list_comments(db, "data_product", 1, limit=101)


@pytest.mark.parametrize(
    "field,value",
    [
        ("parent_id", -1),
        ("author_id", -1),
        ("deleted_by", -1),
        ("entity_type", "glossary"),
        ("entity_type", "DATA_ASSET"),
        ("body", ""),
        ("body", None),
        ("body", "x" * 10001),
        ("row_version", 0),
    ],
)
def test_database_integrity_for_raw_writers(
    db: Session, author: User, field: str, value: object
) -> None:
    # Whitelisted raw statements prove database constraints without relying on ORM validators.
    row = comment(db, author)
    with pytest.raises(DatabaseError), db.begin_nested():
        db.connection().execute(
            text(f"UPDATE comments SET {field}=:value WHERE id=:id"),
            {"value": value, "id": row.id},
        )


def test_self_parent_and_identity_changes_are_rejected(
    db: Session, author: User
) -> None:
    # Existing parents, targets and authors remain fixed; full ancestry checks belong to future services.
    root = comment(db, author)
    for field, value in (
        ("parent_id", root.id),
        ("entity_id", 2),
        ("entity_type", "data_asset"),
        ("author_id", -1),
    ):
        with pytest.raises(ValueError), db.begin_nested():
            setattr(root, field, value)
            db.flush()
        db.refresh(root)
    with pytest.raises(ValueError), db.begin_nested():
        repo.insert_comment(
            db,
            Comment(
                id=900000000000,
                parent_id=900000000000,
                entity_type="use_case",
                entity_id=1,
                author_id=author.id,
                body="Self",
            ),
        )


def test_revisions_edits_and_soft_deleted_parent(db: Session, author: User) -> None:
    # Every real edit snapshots the preceding body/version while soft deletion keeps replies reachable.
    root = comment(db, author)
    child = comment(db, author, root)
    repo.edit_comment(db, root.id, "Second version", author.id, 1)
    repo.edit_comment(db, root.id, "Third version", author.id, 2)
    revisions = list_revisions(db, root.id, 0, 100)
    assert [(row.revision_number, row.body, row.edited_by) for row in revisions] == [
        (1, "Initial discussion", author.id),
        (2, "Second version", author.id),
    ]
    assert root.row_version == 3
    repo.soft_delete_comment(db, root.id, author.id, 3, "  resolved  ")
    assert (
        root.deleted_at
        and root.deleted_by == author.id
        and root.deletion_reason == "resolved"
    )
    assert root.row_version == 4
    assert root.body == "Third version"
    row = repo.list_comments(db, "data_product", 1)[0][0]
    assert row.body is None and row.reply_count == 1 and row.deleted_at
    assert repo.list_comments(db, "data_product", 1, root.id)[0][0].id == child.id
    assert repo.count_comments(db, "data_product", 1) == 1
    assert repo.count_comments(db, "data_product", 1, include_deleted=True) == 2
    with pytest.raises(ValueError):
        repo.edit_comment(db, root.id, "Forbidden", author.id, 4)
    with pytest.raises(ValueError), db.begin_nested():
        root.body = "Bypass"
        db.flush()


def test_stale_edits_and_deletion_do_not_create_revisions(
    db: Session, author: User
) -> None:
    # A stale review cannot overwrite a saved edit or moderate a newer version.
    row = comment(db, author)
    repo.edit_comment(db, row.id, "Accepted edit", author.id, 1)
    for operation in (
        lambda: repo.edit_comment(db, row.id, "Lost edit", author.id, 1),
        lambda: repo.soft_delete_comment(db, row.id, author.id, 1),
    ):
        with pytest.raises(StaleDataError):
            operation()
    assert row.body == "Accepted edit" and row.row_version == 2
    assert len(list_revisions(db, row.id, 0, 100)) == 1
    repo.edit_comment(db, row.id, "Accepted edit", author.id, 2)
    assert row.row_version == 2  # Re-saving identical content is a no-op, not an edit.


def test_revision_update_rolls_back_atomically(db: Session, author: User) -> None:
    # An invalid editor FK fails after coordinated writes and restores both content and history.
    row = comment(db, author)
    with pytest.raises(DatabaseError), db.begin_nested():
        repo.edit_comment(db, row.id, "Will roll back", -1, 1)
    db.refresh(row)
    assert row.body == "Initial discussion" and row.row_version == 1
    assert list_revisions(db, row.id, 0, 100) == []
    with db.begin_nested() as savepoint:
        repo.edit_comment(db, row.id, "Explicit rollback", author.id, 1)
        savepoint.rollback()
    db.refresh(row)
    assert row.body == "Initial discussion" and row.row_version == 1
    assert list_revisions(db, row.id, 0, 100) == []


def test_revision_immutability_for_orm_and_bulk(db: Session, author: User) -> None:
    # Neither instance mutation nor bulk ORM commands may rewrite retained discussion history.
    row = comment(db, author)
    repo.edit_comment(db, row.id, "Edited", author.id, 1)
    revision = list_revisions(db, row.id, 0, 100)[0]
    for mutate in (
        lambda: setattr(revision, "body", "Rewritten"),
        lambda: db.delete(revision),
    ):
        with pytest.raises(ValueError), db.begin_nested():
            mutate()
            db.flush()
        db.refresh(revision)
    for statement in (
        update(CommentRevision).values(body="Rewritten"),
        delete(CommentRevision),
    ):
        with pytest.raises(ValueError):
            db.execute(statement)


def test_foreign_key_delete_lifecycle(db: Session, author: User) -> None:
    # Parents and authors cannot cascade conversations away; removed moderators only lose attribution.
    root = comment(db, author)
    comment(db, author, root)
    for statement in (
        delete(Comment).where(Comment.id == root.id),
        delete(User).where(User.id == author.id),
    ):
        with pytest.raises(DatabaseError), db.begin_nested():
            db.execute(statement)
    moderator = User(
        username=uuid4().hex, password="unused", email="moderator@example.test"
    )
    db.add(moderator)
    db.flush()
    repo.soft_delete_comment(db, root.id, moderator.id, 1)
    db.execute(delete(User).where(User.id == moderator.id))
    db.refresh(root)
    assert root.deleted_by is None and root.deleted_at is not None
    assert repo.count_comments(db, "data_product", 1, include_deleted=True) == 2


def test_audit_is_content_free_and_atomic(db: Session, author: User) -> None:
    # Reuse existing audit hooks without retaining discussion text or private moderation reasons there.
    set_audit_actor(db, author)
    row = comment(db, author, body="private original body")
    repo.edit_comment(db, row.id, "private replacement body", author.id, 1)
    repo.soft_delete_comment(db, row.id, author.id, 2, "private reason")
    receipts = list(
        db.scalars(select(AuditRecord).where(AuditRecord.user_id == author.id))
    )
    assert {receipt.object_type for receipt in receipts} >= {
        "comments",
        "comment_revisions",
    }
    assert any('"comment_id":' in receipt.description for receipt in receipts)
    assert all("private" not in receipt.description for receipt in receipts)


def test_service_invariants_are_explicitly_deferred(db: Session, author: User) -> None:
    # The polymorphic FK cannot enforce target existence or matching parent entity; later services must do so.
    root = comment(db, author)
    cross_entity = comment(db, author, root, kind="use_case", entity_id=999999999)
    assert cross_entity.parent_id == root.id
    assert repo.list_comments(db, "data_product", 1)[0][0].reply_count == 0


def test_optimistic_concurrency_across_sessions() -> None:
    # A browser's stale version must be rejected after a separate writer commits an accepted edit.
    with Session(engine) as first:
        user = User(
            username=uuid4().hex, password="unused", email="concurrency@example.test"
        )
        first.add(user)
        first.flush()
        row = comment(first, user)
        identity, author_id = row.id, user.id
        first.commit()
    try:
        with Session(engine) as writer, Session(engine) as stale:
            old = stale.get(Comment, identity)
            assert old is not None and old.row_version == 1
            repo.edit_comment(writer, identity, "Committed elsewhere", author_id, 1)
            writer.commit()
            with pytest.raises(StaleDataError):
                repo.edit_comment(stale, identity, "Stale draft", author_id, 1)
            stale.rollback()
            current = stale.get(Comment, identity)
            assert current is not None and current.body == "Committed elsewhere"
            assert len(list_revisions(stale, identity, 0, 100)) == 1
    finally:
        # Test-fixture maintenance uses a connection explicitly; normal application history remains immutable.
        with engine.begin() as connection:
            connection.execute(
                delete(CommentRevision).where(CommentRevision.comment_id == identity)
            )
            connection.execute(delete(Comment).where(Comment.id == identity))
            connection.execute(delete(User).where(User.id == author_id))


def test_revision_foreign_keys_and_unique_version(db: Session, author: User) -> None:
    # Snapshots always refer to an existing discussion/editor and uniquely identify the preceding version.
    row = comment(db, author)
    repo.edit_comment(db, row.id, "Edited", author.id, 1)
    for comment_id, edited_by in ((-1, author.id), (row.id, -1), (row.id, author.id)):
        with pytest.raises(DatabaseError), db.begin_nested():
            db.add(
                CommentRevision(
                    comment_id=comment_id,
                    edited_by=edited_by,
                    revision_number=1,
                    body="Snapshot",
                )
            )
            db.flush()
    with pytest.raises(DatabaseError), db.begin_nested():
        db.execute(delete(Comment).where(Comment.id == row.id))


def test_null_body_is_reserved_for_deleted_tombstones(
    db: Session, author: User
) -> None:
    # Approved maintenance can erase retained content without changing thread identities or adding public APIs.
    root = comment(db, author)
    child = comment(db, author, root)
    repo.soft_delete_comment(db, root.id, author.id, 1)
    db.connection().execute(
        text("UPDATE comments SET body=NULL WHERE id=:id"), {"id": root.id}
    )
    row = repo.list_comments(db, "data_product", 1)[0][0]
    assert row.body is None and row.reply_count == 1
    assert repo.list_comments(db, "data_product", 1, root.id)[0][0].id == child.id


def test_deleted_comment_cannot_be_restored(db: Session, author: User) -> None:
    # Expired ORM state cannot bypass the normal tombstone's non-restorable lifecycle.
    row = comment(db, author)
    repo.soft_delete_comment(db, row.id, author.id, 1)
    db.expire(row)
    with pytest.raises(ValueError), db.begin_nested():
        row.deleted_at = None
        db.flush()
    assert repo.list_comments(db, "data_product", 1)[0][0].body is None


def test_timestamps_refresh_on_edit(db: Session, author: User) -> None:
    # Comments and their snapshots retain the standard timestamp tail and update behavior.
    row = comment(db, author)
    old = datetime(2000, 1, 1)
    db.connection().execute(
        text("UPDATE comments SET updated_at=:old WHERE id=:id"),
        {"old": old, "id": row.id},
    )
    repo.edit_comment(db, row.id, "Recent content", author.id, 1)
    db.refresh(row)
    assert row.created_at is not None and row.updated_at > old
    snapshot = list_revisions(db, row.id, 0, 100)[0]
    assert snapshot.created_at is not None and snapshot.updated_at is not None
