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


def test_canonical_name_and_case_insensitive_slug_uniqueness(db: Session) -> None:
    # SQL writers cannot create case variants or bypass the lowercase registry.
    tag = make_tag(db)
    for values in (
        {"name": tag.name.upper(), "slug": uuid4().hex},
        {"name": tag.name, "slug": uuid4().hex},
        {"name": uuid4().hex, "slug": tag.slug.upper()},
    ):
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


def test_source_assignments_reconcile_without_touching_manual_or_other_sources(
    db: Session,
) -> None:
    from app.audit.scan_activity import scan_activity
    from app.source_systems.model import SourceSystem
    from app.tags.source_assignments import reconcile_assets

    with scan_activity(db):
        source, other = [
            SourceSystem(
                code=uuid4().hex,
                name=f"Source tags {uuid4().hex}",
                source_type="unity_catalog",
            )
            for _ in range(2)
        ]
        db.add_all([source, other])
        db.flush()
        tag = make_tag(db)
        manual = TagAssignment(tag_id=tag.id, entity_type="data_asset", entity_id=10001)
        db.add(manual)
        db.flush()
        slug, description = tag.slug, tag.description
        reconcile_assets(db, other.id, {10001: {tag.name: "other"}})
        reconcile_assets(
            db,
            source.id,
            {
                10001: {tag.name.upper(): "other-case", tag.name: ""},
                10002: {tag.name.upper(): None},
            },
        )

        def state():
            return {
                (row.source_system_id, row.entity_id): (row.id, row.tag_id, row.value)
                for row in db.scalars(
                    select(TagAssignment)
                    .where(TagAssignment.tag_id == tag.id)
                    .execution_options(populate_existing=True)
                )
            }

        initial = state()
        assert initial[source.id, 10001][1:] == (tag.id, "")
        assert initial[source.id, 10002][1:] == (tag.id, None)
        reconcile_assets(
            db, source.id, {10001: {tag.name: ""}, 10002: {tag.name: None}}
        )
        assert state() == initial
        reconcile_assets(db, source.id, {10001: {tag.name: "updated"}})
        assert state()[source.id, 10001] == (
            initial[source.id, 10001][0],
            tag.id,
            "updated",
        )
        assert state()[source.id, 10002] == initial[source.id, 10002]
        reconcile_assets(db, source.id, {10001: {}, 10002: {}})
        assert state() == {
            identity: row
            for identity, row in initial.items()
            if identity[0] != source.id
        }
        assert (tag.slug, tag.description) == (slug, description)


def test_concurrent_discovery_resolves_one_shared_tag():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.audit.scan_activity import scan_session
    from app.tags.source_assignments import resolve_names

    name = f"concurrent tag {uuid4().hex}"
    start = Barrier(2, timeout=10)

    def resolve():
        with scan_session(lambda: Session(engine)) as db, db.begin():
            db.execute(text("SET LOCAL lock_timeout = '10s'"))
            start.wait()
            return resolve_names(db, {name.upper()}).ids[name]

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = [pool.submit(resolve) for _ in range(2)]
            assert first.result(timeout=15) == second.result(timeout=15)
        with Session(engine) as db:
            assert list(db.scalars(select(Tag.id).where(Tag.name == name))) == [
                first.result()
            ]
    finally:
        with scan_session(lambda: Session(engine)) as db, db.begin():
            db.execute(delete(Tag).where(Tag.name == name))
