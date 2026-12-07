import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.domains.model import Domain
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User


def test_activity_ownership_and_lifecycle(migration_catalogue: tuple[Engine, Config]):
    engine, config = migration_catalogue
    with Session(engine) as db:
        # Seed a Use Case and two possible Owners so inheritance can follow a handover.
        first = User(username="first", email="first@example.test", password="unused")
        second = User(username="second", email="second@example.test", password="unused")
        db.add_all([first, second])
        db.flush()
        domain = Domain(
            name="Finance", description="Finance", functional_owner_id=first.id
        )
        db.add(domain)
        db.flush()
        case = UseCase(
            name="Reporting",
            description="Regulated reporting",
            business_objective="Meet obligations",
            type="defensive",
            use_case_owner_id=first.id,
            domain_id=domain.id,
        )
        inherited = UseCaseActivity(
            use_case=case, name="Gather data", description="Collect balances"
        )
        explicit = UseCaseActivity(
            use_case=case,
            name="Check data",
            description="Review balances",
            activity_type="manual",
            owner_override_id=first.id,
        )
        db.add_all([inherited, explicit])
        db.flush()
        assert inherited.owner_id == first.id
        assert inherited.activity_type is None
        assert explicit.activity_type == "manual"
        case.use_case_owner_id = second.id
        assert inherited.owner_id == second.id
        assert explicit.owner_id == first.id
        activity_id, case_id = inherited.id, case.id
        created_at, updated_at = inherited.created_at, inherited.updated_at
        db.commit()

    with engine.begin() as connection:
        # PostgreSQL refreshes the timestamp even for a write outside the ORM.
        timestamps = connection.execute(
            text(
                "UPDATE use_case_activity SET name = 'Collect data' WHERE id = :id "
                "RETURNING created_at, updated_at"
            ),
            {"id": activity_id},
        ).one()
        assert timestamps.updated_at > updated_at
        assert timestamps.created_at == created_at

        # Invalid raw writes must fail even without request validation.
        for assignment in (
            "name = '  '",
            "description = NULL",
            "activity_type = 'unknown'",
            "use_case_id = -1",
            "owner_override_id = -1",
        ):
            with pytest.raises((DataError, IntegrityError)), connection.begin_nested():
                connection.execute(
                    text(f"UPDATE use_case_activity SET {assignment} WHERE id = :id"),
                    {"id": activity_id},
                )

    # The baseline must refuse rollback while the catalogue retains business evidence.
    with pytest.raises(RuntimeError, match="contains business data"):
        command.downgrade(config, "base")
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM use_case WHERE id = :id"), {"id": case_id})
        assert connection.scalar(text("SELECT count(*) FROM use_case_activity")) == 0
    command.check(config)
