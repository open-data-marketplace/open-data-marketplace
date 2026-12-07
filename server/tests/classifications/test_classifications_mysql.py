"""Exercise direct confidentiality assignments on an isolated PostgreSQL schema."""

from collections.abc import Iterator
from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import delete, inspect, select, text, update
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.orm.exc import StaleDataError

from app.classifications.definitions import CLASSIFICATIONS, ClassificationTargetType
from app.classifications.model import Classification, ClassificationAssignment
from app.classifications.reference_data import initialize_classifications
from app.core.database.session import engine
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL database ending in _test",
)


@pytest.fixture
def db(mysql_catalogue) -> Iterator[Session]:
    # Each case owns an outer rollback; no existing catalogue or reference data is reset.
    engine, _ = mysql_catalogue
    with engine.connect() as connection, connection.begin() as transaction:
        with Session(
            bind=connection, join_transaction_mode="create_savepoint"
        ) as session:
            yield session
        transaction.rollback()


def make_assignment(
    db: Session, target_type: str = "DATA_ASSET", target_id: int = 123
) -> ClassificationAssignment:
    # Only creator and classification are database FKs; future services resolve real targets.
    user = User(
        username="classification-" + uuid4().hex,
        password="unused",
        email="classification@example.test",
    )
    db.add(user)
    db.flush()
    classification = db.scalars(
        select(Classification).where(Classification.code == "INTERNAL")
    ).one()
    assignment = ClassificationAssignment(
        classification_id=classification.id,
        target_type=target_type,
        target_id=target_id,
        created_by=user.id,
    )
    db.add(assignment)
    db.flush()
    return assignment


def test_reference_values_and_idempotency(db: Session) -> None:
    # Repeated production initialization preserves existing descriptive metadata and identities.
    rows = db.scalars(select(Classification).order_by(Classification.rank)).all()
    assert [(row.code, row.name, row.rank) for row in rows] == [
        (item.code, item.name, item.rank) for item in CLASSIFICATIONS
    ]
    db.execute(
        update(Classification)
        .where(Classification.id == rows[0].id)
        .values(description="Existing reference description")
    )
    before = db.execute(select(Classification.__table__)).all()
    assert initialize_classifications(db.connection()) == 0
    assert initialize_classifications(db.connection()) == 0
    assert db.execute(select(Classification.__table__)).all() == before


def test_initialization_restores_missing_values_and_rolls_back(db: Session) -> None:
    # Initialization participates in the caller transaction and does not commit partial work.
    before = db.execute(select(Classification.__table__)).all()
    with pytest.raises(RuntimeError, match="simulated failure"), db.begin_nested():
        db.execute(delete(Classification))
        assert initialize_classifications(db.connection()) == 4
        assert initialize_classifications(db.connection()) == 0
        raise RuntimeError("simulated failure")
    assert db.execute(select(Classification.__table__)).all() == before


@pytest.mark.parametrize(
    "code,name,rank",
    [
        ("PUBLIC", "Public", 1),
        ("OTHER", "Other", 1),
        ("OTHER", "Other", 5),
        ("public", "Public", 1),
        ("PUBLIC ", "Public", 1),
        ("PUBLIC", "Public", 4),
    ],
)
def test_database_rejects_duplicate_or_noncanonical_definitions(
    db: Session, code: str, name: str, rank: int
) -> None:
    # Raw SQL must not create extra levels, duplicate codes/ranks, or reorder definitions.
    with pytest.raises(DatabaseError), db.begin_nested():
        db.connection().execute(
            text(
                "INSERT INTO classifications (code,name,rank) VALUES (:code,:name,:rank)"
            ),
            {"code": code, "name": name, "rank": rank},
        )


@pytest.mark.parametrize("target_type", list(ClassificationTargetType))
def test_assignment_creation_relationships_and_defaults(
    db: Session, target_type: str
) -> None:
    # Every supported target uses the same persistence model and explicit relationship loading.
    row = make_assignment(
        db, target_type, target_id=2**40 if target_type == "TAG" else 123
    )
    db.expire_all()
    loaded = db.scalars(
        select(ClassificationAssignment)
        .where(ClassificationAssignment.id == row.id)
        .options(
            selectinload(ClassificationAssignment.classification),
            selectinload(ClassificationAssignment.creator),
        )
    ).one()
    assert loaded.target_type == target_type and loaded.target_id == (
        2**40 if target_type == "TAG" else 123
    )
    assert loaded.classification.code == "INTERNAL"
    assert loaded.creator.id == loaded.created_by
    assert loaded.created_at is not None and loaded.updated_at is not None
    assert loaded.row_version == 1


def test_one_direct_assignment_per_target_but_distinct_targets_allowed(
    db: Session,
) -> None:
    # The same numeric identity in different entity tables is a different target.
    row = make_assignment(db)
    public_id = db.scalars(
        select(Classification.id).where(Classification.code == "PUBLIC")
    ).one()
    for target_type, target_id in (
        ("TAG", row.target_id),
        (row.target_type, row.target_id + 1),
    ):
        db.add(
            ClassificationAssignment(
                classification_id=public_id,
                target_type=target_type,
                target_id=target_id,
                created_by=row.created_by,
            )
        )
    db.flush()
    with pytest.raises(DatabaseError), db.begin_nested():
        public_id = db.scalar(
            select(Classification.id).where(Classification.code == "PUBLIC")
        )
        db.add(
            ClassificationAssignment(
                classification_id=public_id,
                target_type=row.target_type,
                target_id=row.target_id,
                created_by=row.created_by,
            )
        )
        db.flush()


@pytest.mark.parametrize(
    "field,value",
    [
        ("classification_id", 2147483647),
        ("created_by", 2147483647),
        ("target_type", "data_asset"),
        ("target_type", "DATA_ASSET "),
        ("target_type", "BUSINESS_TERM"),
        ("target_id", 0),
        ("row_version", 0),
    ],
)
def test_database_rejects_invalid_assignment_writes(
    db: Session, field: str, value: str | int
) -> None:
    # Bulk writers remain subject to foreign keys and the closed target/version contract.
    row = make_assignment(db)
    with pytest.raises(DatabaseError), db.begin_nested():
        db.execute(
            update(ClassificationAssignment)
            .where(ClassificationAssignment.id == row.id)
            .values(**{field: value})
        )


@pytest.mark.parametrize("table", ["classifications", "users"])
def test_referenced_records_cannot_be_deleted(db: Session, table: str) -> None:
    # Reference and creator attribution survive accidental physical deletion attempts.
    row = make_assignment(db)
    identity = row.classification_id if table == "classifications" else row.created_by
    with pytest.raises(DatabaseError), db.begin_nested():
        db.connection().execute(
            text(f"DELETE FROM {table} WHERE id=:id"), {"id": identity}
        )


def test_fixed_definitions_cannot_be_changed_or_removed_through_orm(
    db: Session,
) -> None:
    # Ordinary domain writes cannot rename, reorder or remove enterprise definitions.
    with pytest.raises(ValueError, match="immutable"), db.begin_nested():
        row = db.scalars(
            select(Classification).where(Classification.code == "PUBLIC")
        ).one()
        row.name = "Renamed"
        db.flush()
    with pytest.raises(ValueError, match="cannot be deleted"), db.begin_nested():
        db.delete(
            db.scalars(
                select(Classification).where(Classification.code == "PUBLIC")
            ).one()
        )
        db.flush()
    with pytest.raises(ValueError, match="four fixed"), db.begin_nested():
        db.add(Classification(code="SECRET", name="Secret", rank=5))
        db.flush()


def test_optimistic_concurrency_and_timestamp_refresh(db: Session) -> None:
    # A stale ORM writer must not overwrite another administrator's newer direct decision.
    row = make_assignment(db)
    old = datetime(2000, 1, 1)
    db.execute(
        update(ClassificationAssignment)
        .where(ClassificationAssignment.id == row.id)
        .values(updated_at=old)
    )
    with Session(
        bind=db.connection(), join_transaction_mode="create_savepoint"
    ) as stale:
        previous = stale.get(ClassificationAssignment, row.id)
        assert previous is not None
        row.classification_id = db.scalars(
            select(Classification.id).where(Classification.code == "PUBLIC")
        ).one()
        db.flush()
        db.refresh(row)
        assert row.row_version == 2 and row.updated_at > old
        previous.classification_id = db.scalars(
            select(Classification.id).where(Classification.code == "CONFIDENTIAL")
        ).one()
        with pytest.raises(StaleDataError):
            stale.flush()
        stale.rollback()


def test_lookup_indexes_and_foreign_keys(db: Session) -> None:
    # The target unique key doubles as the target lookup index; other FKs have lookup indexes.
    inspector = inspect(db.get_bind())
    assert {
        tuple(item["column_names"])
        for item in inspector.get_unique_constraints("classifications")
    } == {("code",), ("rank",)}
    assert {
        tuple(item["column_names"])
        for item in inspector.get_unique_constraints("classification_assignments")
    } == {("target_type", "target_id")}
    assert {
        tuple(item["column_names"])
        for item in inspector.get_indexes("classification_assignments")
    } >= {("classification_id",), ("created_by",)}
    assert {
        item["referred_table"]
        for item in inspector.get_foreign_keys("classification_assignments")
    } == {"classifications", "users"}
