from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts import international_domain_fixtures as fixtures


def test_seed_creates_owner_and_domain_scoped_steward_assignments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    domain = SimpleNamespace(id=7, functional_owner_id=1)
    db = MagicMock()
    db.scalars.side_effect = [
        SimpleNamespace(all=lambda: [domain]),
        SimpleNamespace(all=list),
    ]
    created: list[object] = []
    db.add_all.side_effect = lambda records: created.extend(records)
    db.flush.side_effect = lambda: [
        setattr(record, "id", index + 1)
        for index, record in enumerate(created)
        if getattr(record, "id", None) is None
    ]
    monkeypatch.setattr(fixtures, "hash_password", lambda _password: "hashed")

    assert fixtures.seed(db)

    users = [record for record in created if isinstance(record, User)]
    assignments = [
        record for record in created if isinstance(record, UserDomainResponsibility)
    ]
    assert len(users) == 5
    owner = next(user for user in users if user.username == "demo_international_owner")
    assert owner.role == "guest"
    assert domain.functional_owner_id == owner.id
    assert [(assignment.role, assignment.domain_id) for assignment in assignments] == [
        ("data_domain_owner", 7),
        ("lead_data_steward", 7),
        ("lead_data_steward", 7),
        ("steward", 7),
        ("steward", 7),
    ]
    assert all(user.role == "guest" for user in users if user is not owner)
    assert db.commit.call_count == 1


def test_seed_refuses_partial_fixture_without_writing() -> None:
    domain = SimpleNamespace(id=7, functional_owner_id=1)
    existing_user = SimpleNamespace(username="demo_international_owner")
    db = MagicMock()
    db.scalars.side_effect = [
        SimpleNamespace(all=lambda: [domain]),
        SimpleNamespace(all=lambda: [existing_user]),
    ]

    with pytest.raises(RuntimeError, match="fixture is incomplete"):
        fixtures.seed(db)

    db.add_all.assert_not_called()
    db.commit.assert_not_called()


def test_main_refuses_non_development_database_before_opening_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        fixtures, "engine", SimpleNamespace(url=SimpleNamespace(database="marketplace"))
    )
    monkeypatch.setattr("sys.argv", ["international_domain_fixtures", "--confirm"])
    session_factory = MagicMock()
    monkeypatch.setattr(fixtures, "SessionLocal", session_factory)

    with pytest.raises(SystemExit, match="must end in _dev/_test"):
        fixtures.main()

    session_factory.assert_not_called()
