"""New local credentials are complex without retroactively invalidating existing passwords."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.core.security import hash_password
from app.main import app
from app.users import service
from app.users.model import User
from app.users.schemas import DBModel, LoginRequest, RegisterRequest, UserUpdate


def password_payload(schema, password):
    # Each account-writing contract must apply the same rules to the actual password field.
    data = {"username": "reader", "email": "reader@example.test", "password": password}
    if schema is RegisterRequest:
        data.update(firstname="Test", lastname="Reader", password_confirmation=password)
    return data


@pytest.mark.parametrize("schema", [DBModel, RegisterRequest, UserUpdate])
@pytest.mark.parametrize(
    "password",
    [
        "a",
        "Aa1!short",
        "lowercasepass9!",
        "UPPERCASEPASS9!",
        "MixedCasePass!",
        "MixedCasePass99",
        "MixedCasePass9 ",
        "MixedCasePass9\x00",
        "A" * 126 + "a1!",
    ],
)
def test_weak_or_oversized_new_passwords_are_rejected(schema, password):
    # Length, character categories and a real symbol are required on creation and replacement.
    with pytest.raises(ValidationError) as error:
        schema.model_validate(password_payload(schema, password))
    assert any(issue["loc"] == ("password",) for issue in error.value.errors())


@pytest.mark.parametrize("schema", [DBModel, RegisterRequest, UserUpdate])
@pytest.mark.parametrize(
    "password", ["Abcdefghij1!", "A" * 125 + "a1!", " Äbcdefghij1! "]
)
def test_valid_passwords_preserve_exact_characters(schema, password):
    # Never trim or normalize a secret; supported Unicode and spaces remain part of its value.
    assert (
        schema.model_validate(password_payload(schema, password)).password == password
    )


@pytest.mark.parametrize("environment", ["DEVELOPMENT", "PRODUCTION"])
@pytest.mark.parametrize(
    "method,path,schema",
    [
        ("POST", "/auth/register", RegisterRequest),
        ("POST", "/users", DBModel),
        ("PUT", "/users/2", UserUpdate),
        ("POST", "/api/auth/register", RegisterRequest),
        ("POST", "/api/users", DBModel),
        ("PUT", "/api/users/2", UserUpdate),
    ],
)
def test_api_rejects_weak_passwords_before_saving(
    monkeypatch, environment, method, path, schema
):
    # Both public registration and administrator writes must fail before hashing or changing an account.
    monkeypatch.setenv("ENV", environment)
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    session = MagicMock()
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role="admin")
    try:
        response = TestClient(app).request(
            method, path, json=password_payload(schema, "a")
        )
        assert response.status_code == 422
        session.add.assert_not_called()
        session.commit.assert_not_called()
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_existing_short_password_still_authenticates():
    # Existing active accounts must not be forced through the new-password policy at sign-in.
    user = User(username="legacy", password=hash_password("a"), is_disabled=False)
    session = MagicMock()
    session.scalar.return_value = user
    assert service.login(LoginRequest(username="legacy", password="a"), session) is user
    assert user.last_login_at is not None
    session.commit.assert_called_once()


@pytest.mark.parametrize("include_null", [False, True])
def test_profile_edits_need_no_new_password(include_null):
    # Omission or null retains the existing hash and never schedules a forced credential change.
    data: dict[str, str | None] = {"username": "legacy", "email": "reader@example.test"}
    if include_null:
        data["password"] = None
    assert UserUpdate.model_validate(data).password is None


def test_openapi_describes_password_policy_without_restricting_legacy_login():
    # API consumers see the creation limits while sign-in stays compatible with existing passwords.
    schemas = app.openapi()["components"]["schemas"]
    for name in ("DBModel", "RegisterRequest"):
        password = schemas[name]["properties"]["password"]
        assert password["minLength"] == 12 and password["maxLength"] == 128
        assert (
            "uppercase" in password["description"]
            and "symbol" in password["description"]
        )
    assert "minLength" not in schemas["LoginRequest"]["properties"]["password"]


def test_ineligible_login_still_verifies_one_hash(monkeypatch):
    # A matching dummy verification cannot authenticate a missing or ineligible account.
    from app.core import security

    checks = []

    def verify(password, encoded):
        checks.append((password, encoded))
        return True

    monkeypatch.setattr(security, "verify_password", verify)
    assert not security.verify_login_password("fixture", None)
    assert len(checks) == 1
    assert checks[0][1].startswith("$argon2")
