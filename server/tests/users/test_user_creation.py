"""Admin-created accounts reject invalid input and report safe username conflicts."""

from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.core.security import verify_password
from app.main import app
from app.users.model import User


@pytest.fixture
def creation_session() -> Generator[MagicMock, None, None]:
    # Exercise account creation with an administrator and isolated persistence.
    session = MagicMock()
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role="admin")
    try:
        yield session
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("path", ["/users", "/api/users"])
def test_duplicate_username_returns_conflict_and_rolls_back(
    creation_session: MagicMock, path: str
) -> None:
    # A failed unique constraint must leave no partial account or driver diagnostics.
    creation_session.commit.side_effect = IntegrityError(
        "INSERT INTO users", {"password": "private-test-value"}, Exception("duplicate")
    )
    response = TestClient(app).post(
        path,
        json={"username": "existing", "password": "Valid-Password9!", "email": ""},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "Username is already taken"}
    creation_session.commit.assert_called_once()
    creation_session.rollback.assert_called_once()
    creation_session.refresh.assert_not_called()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("username", ""),
        ("username", "u" * 256),
        ("password", ""),
        ("email", "e" * 256),
        ("firstname", "f" * 256),
        ("lastname", "l" * 256),
    ],
)
def test_invalid_account_fields_are_rejected_before_writes(
    creation_session: MagicMock, field: str, value: str
) -> None:
    # Invalid account fields should produce validation errors instead of database failures.
    data = {"username": "new-user", "password": "Valid-Password9!", "email": ""}
    data[field] = value
    response = TestClient(app).post("/users", json=data)

    assert response.status_code == 422
    assert any(error["loc"] == ["body", field] for error in response.json()["detail"])
    creation_session.add.assert_not_called()
    creation_session.commit.assert_not_called()


@pytest.mark.parametrize("include_names", [False, True])
def test_admin_can_create_account_at_field_limits(
    creation_session: MagicMock, include_names: bool
) -> None:
    # Preserve optional names and arbitrary email text while accepting storage-sized fields.
    data = {"username": "u" * 255, "password": "Valid-Password9!", "email": "e" * 255}
    if include_names:
        data.update(firstname="f" * 255, lastname="l" * 255)

    def assign_persisted_defaults(user: User) -> None:
        # Simulate only database-generated defaults needed by the public account response.
        user.id = 2
        user.role = "guest"
        user.domain_responsibilities = []

    creation_session.refresh.side_effect = assign_persisted_defaults
    response = TestClient(app).post("/users", json=data)

    assert response.status_code == 201, response.text
    assert response.json() == {
        "id": 2,
        "username": data["username"],
        "firstname": data.get("firstname", ""),
        "lastname": data.get("lastname", ""),
        "email": data["email"],
        "role": "guest",
        "is_disabled": False,
        "last_login_at": None,
        "roles_and_responsibilities": [],
    }
    saved = creation_session.add.call_args.args[0]
    assert saved.password != data["password"]
    assert verify_password(data["password"], saved.password)
    creation_session.commit.assert_called_once()
    creation_session.rollback.assert_not_called()
