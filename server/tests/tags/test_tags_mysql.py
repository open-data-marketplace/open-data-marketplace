"""Exercise Tag integrity and assignment storage on isolated PostgreSQL."""

from collections.abc import Iterator
from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session

from app.core.database.session import engine
from app.tags import assignment_repository, repository
from app.tags.entity_types import SUPPORTED_ENTITY_TYPES
from app.tags.models import Tag, TagAssignment
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL database ending in _test",
)


@pytest.fixture
def db() -> Iterator[Session]:
    # Roll back each scenario, including all its savepoints, without resetting catalogue tables.
    with engine.connect() as connection, connection.begin() as transaction:
        with Session(
            bind=connection, join_transaction_mode="create_savepoint"
        ) as session:
            yield session
        transaction.rollback()


def make_tag(db: Session) -> Tag:
    # Unique labels let persistence tests coexist with other isolated test fixtures.
    value = uuid4().hex
    tag = Tag(name=value, slug=value, color="#AB12cd", description="Reusable metadata")
    repository.insert_tag(db, tag)
    return tag


def test_creation_lookup_defaults_and_timestamps(db: Session) -> None:
    # Persist and reload the label, then verify automatic timestamp maintenance.
    tag = make_tag(db)
    identity = tag.id
    db.expire_all()
    assert repository.get_tag(db, identity) is tag
    assert repository.get_tag_by_slug(db, tag.slug.upper()) is tag
    assert tag.is_active is True and tag.color == "#ab12cd"
    old = datetime(2000, 1, 1)
    db.connection().execute(
        text("UPDATE tags SET updated_at=:old WHERE id=:id"),
        {"old": old, "id": identity},
    )
    db.expire_all()
    tag.description = "Updated metadata"
    db.flush()
    db.refresh(tag)
    assert tag.updated_at > old


@pytest.mark.parametrize("field", ["name", "slug"])
def test_case_insensitive_uniqueness_for_all_writers(db: Session, field: str) -> None:
    # Raw SQL bypasses normalization, proving case protection resides in MySQL too.
    tag = make_tag(db)
    values = {"name": uuid4().hex, "slug": uuid4().hex}
    values[field] = getattr(tag, field).upper()
    with pytest.raises(DatabaseError), db.begin_nested():
        db.connection().execute(
            text("INSERT INTO tags (name, slug) VALUES (:name, :slug)"), values
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("name", " "),
        ("slug", "UPPER"),
        ("slug", "bad/slug"),
        ("slug", ""),
        ("color", "#12zz99"),
        ("color", "red"),
    ],
)
def test_database_checks_reject_invalid_metadata(
    db: Session, field: str, value: str
) -> None:
    # Invalid bulk writes must not bypass the persisted metadata contract.
    tag = make_tag(db)
    statements = {
        "name": "UPDATE tags SET name=:value WHERE id=:id",
        "slug": "UPDATE tags SET slug=:value WHERE id=:id",
        "color": "UPDATE tags SET color=:value WHERE id=:id",
    }
    with pytest.raises(DatabaseError), db.begin_nested():
        db.connection().execute(text(statements[field]), {"value": value, "id": tag.id})


def test_many_tags_many_types_uniqueness_and_cleanup(db: Session) -> None:
    # Numeric IDs can repeat across target types; each entity can have multiple Tags.
    first, second = make_tag(db), make_tag(db)
    for entity_type in SUPPORTED_ENTITY_TYPES:
        assignment_repository.insert_assignment(
            db,
            TagAssignment(
                tag_id=first.id,
                entity_type=entity_type,
                entity_id=42,
            ),
        )
    assignment_repository.insert_assignment(
        db,
        TagAssignment(
            tag_id=second.id,
            entity_type="business_term",
            entity_id=42,
        ),
    )
    assert len(assignment_repository.list_for_entity(db, "business_term", 42)) == 2
    with pytest.raises(DatabaseError), db.begin_nested():
        assignment_repository.insert_assignment(
            db,
            TagAssignment(
                tag_id=first.id,
                entity_type="business_term",
                entity_id=42,
            ),
        )
    assignment_repository.delete_for_entity(db, "business_term", 42)
    assert assignment_repository.list_for_entity(db, "business_term", 42) == []
    assert len(assignment_repository.list_for_entity(db, "glossary", 42)) == 1
    db.execute(delete(Tag).where(Tag.id == first.id))
    assert (
        db.scalar(select(TagAssignment).where(TagAssignment.tag_id == first.id)) is None
    )


@pytest.mark.parametrize("entity_type", ["unknown", "USE_CASE", "asset"])
def test_database_rejects_unsupported_types(db: Session, entity_type: str) -> None:
    # Direct writers cannot expand the central vocabulary or change its casing.
    tag = make_tag(db)
    with pytest.raises(DatabaseError), db.begin_nested():
        db.connection().execute(
            text(
                "INSERT INTO tag_assignments (tag_id, entity_type, entity_id) VALUES (:tag, :type, 1)"
            ),
            {"tag": tag.id, "type": entity_type},
        )


def test_assignment_foreign_keys_and_user_deletion(db: Session) -> None:
    # User deletion preserves attribution-free assignments; invalid FK identities fail.
    tag = make_tag(db)
    name = uuid4().hex
    user = User(username=name, password="unused", email=f"{name}@example.test")
    db.add(user)
    db.flush()
    assignment = TagAssignment(
        tag_id=tag.id, entity_type="data_asset", entity_id=987, assigned_by=user.id
    )
    assignment_repository.insert_assignment(db, assignment)
    db.execute(delete(User).where(User.id == user.id))
    db.refresh(assignment)
    assert assignment.assigned_by is None
    for values in [(9223372036854775807, None), (tag.id, 2147483647)]:
        with pytest.raises(DatabaseError), db.begin_nested():
            assignment_repository.insert_assignment(
                db,
                TagAssignment(
                    tag_id=values[0],
                    entity_type="data_product",
                    entity_id=42,
                    assigned_by=values[1],
                ),
            )


def test_repository_flush_does_not_commit(db: Session) -> None:
    # Rolling back the coordinating transaction removes labels and assignments together.
    with db.begin_nested() as transaction:
        tag = make_tag(db)
        identity = tag.id
        assignment_repository.insert_assignment(
            db, TagAssignment(tag_id=identity, entity_type="glossary", entity_id=1)
        )
        transaction.rollback()
    assert repository.get_tag(db, identity) is None
    assert assignment_repository.list_for_entity(db, "glossary", 1) == []
