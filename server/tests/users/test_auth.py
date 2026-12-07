import hashlib
import hmac
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException, Response
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.config import encryption_key
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.core.security import (
    create_session_token,
    hash_password,
    read_session_token,
    verify_password,
)
from app.domains.model import Domain
from app.main import app
from app.users import service
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from app.users.schemas import RegisterRequest

client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})


def test_managed_user_listing_requires_login() -> None:
    assert client.get("/admin/users").status_code == 401


def test_legacy_user_creation_requires_login() -> None:
    response = client.post(
        "/users",
        json={
            "username": "new-user",
            "password": "Valid-Password9!",
            "email": "user@example.com",
        },
    )
    assert response.status_code == 401


def test_guest_cannot_use_legacy_user_creation(user_update_context) -> None:
    _user, session = user_update_context

    response = client.post(
        "/users",
        json={
            "username": "new-user",
            "password": "Valid-Password9!",
            "email": "user@example.com",
        },
    )

    assert response.status_code == 403
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "role",
    ["guest"],
)
def test_managed_user_listing_is_admin_only(user_update_context, role) -> None:
    _user, session = user_update_context
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role=role)

    response = client.get("/admin/users")

    assert response.status_code == 403
    session.scalars.assert_not_called()


def test_admin_can_list_managed_users(user_update_context) -> None:
    user, session = user_update_context
    app.dependency_overrides[get_current_user] = lambda: User(id=2, role="admin")
    session.scalars.return_value.all.return_value = [user]
    session.scalar.return_value = 1

    response = client.get("/admin/users")

    assert response.status_code == 200
    # Directory entries expose empty responsibility and ownership projections consistently.
    assert response.json()["items"] == [
        {
            "id": 1,
            "username": "alice",
            "firstname": "Alice",
            "lastname": "Example",
            "email": "alice@example.com",
            "role": "guest",
            "is_disabled": False,
            "last_login_at": None,
            "roles_and_responsibilities": [],
            "technical_responsibilities": [],
            "owned_data_product_count": 0,
            "open_issue_count": 0,
        }
    ]
    assert response.json()["total"] == 1
    assert response.json()["limit"] == 25
    session.scalars.assert_called_once()


def test_delete_user_requires_login() -> None:
    assert client.delete("/users/1").status_code == 401


@pytest.mark.parametrize("role", ["guest", "admin"])
def test_user_cannot_delete_self(user_update_context, role) -> None:
    user, session = user_update_context
    user.role = role
    response = client.delete("/users/1")
    assert response.status_code == 403
    assert response.json()["detail"] == "You cannot delete your own account"
    session.delete.assert_not_called()
    session.commit.assert_not_called()


def test_guest_cannot_delete_other_users(user_update_context) -> None:
    _user, session = user_update_context
    assert client.delete("/users/2").status_code == 403
    session.delete.assert_not_called()


def test_admin_can_delete_other_user(user_update_context) -> None:
    user, session = user_update_context
    app.dependency_overrides[get_current_user] = lambda: User(id=2, role="admin")
    response = client.delete("/users/1")
    assert response.status_code == 204
    assert response.content == b""
    session.delete.assert_called_once_with(user)
    session.commit.assert_called_once()


def test_delete_user_reports_missing_user(user_update_context) -> None:
    _user, session = user_update_context
    app.dependency_overrides[get_current_user] = lambda: User(id=2, role="admin")
    session.get.return_value = None
    assert client.delete("/users/999").status_code == 404
    session.commit.assert_not_called()


def test_delete_user_reports_owned_resources(user_update_context) -> None:
    _user, session = user_update_context
    app.dependency_overrides[get_current_user] = lambda: User(id=2, role="admin")
    session.commit.side_effect = IntegrityError(
        "delete", {}, Exception("private details")
    )
    response = client.delete("/users/1")
    assert response.status_code == 409
    assert "owns domains, glossaries or other assets" in response.json()["detail"]
    assert "private details" not in response.text
    session.rollback.assert_called_once()


def test_register_request_accepts_matching_passwords_without_email_format() -> None:
    request = RegisterRequest(
        username="alice",
        firstname="Alice",
        lastname="Example",
        email="not-an-email",
        password="Valid-Password9!",
        password_confirmation="Valid-Password9!",
    )

    assert request.email == "not-an-email"


def test_register_request_rejects_mismatched_passwords() -> None:
    with pytest.raises(ValidationError, match="Passwords do not match"):
        RegisterRequest(
            username="alice",
            firstname="Alice",
            lastname="Example",
            email="",
            password="Valid-Password9!",
            password_confirmation="other",
        )


def test_register_endpoint_rejects_mismatched_passwords() -> None:
    response = client.post(
        "/auth/register",
        json={
            "username": "alice",
            "firstname": "Alice",
            "lastname": "Example",
            "email": "",
            "password": "Valid-Password9!",
            "password_confirmation": "other",
        },
    )

    assert response.status_code == 422


def test_registration_service_rejects_disabled_self_registration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The account-creation rule also protects callers that bypass the HTTP route.
    monkeypatch.setenv("REGISTRATION_ENABLED", "false")
    session = MagicMock()
    data = RegisterRequest(
        username="new-user",
        firstname="New",
        lastname="User",
        email="new@example.com",
        password="Valid-Password9!",
        password_confirmation="Valid-Password9!",
    )
    with pytest.raises(HTTPException) as error:
        service.register(data, session)
    assert error.value.status_code == 403
    session.assert_not_called()
    assert session.mock_calls == []


@pytest.mark.parametrize("prefix", ["", "/api"])
def test_disabled_registration_preserves_local_sign_in(
    monkeypatch: pytest.MonkeyPatch, prefix: str
) -> None:
    # Both public API paths reject account creation, while existing users still sign in.
    from app.core import public_config

    # This account-policy fixture has no application settings; use the enabled default.
    monkeypatch.setattr(public_config, "application_scope", lambda _db: None)
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    monkeypatch.setenv("REGISTRATION_ENABLED", "false")
    session = MagicMock()
    app.dependency_overrides[get_db] = lambda: session
    user = User(
        id=1,
        username="alice",
        firstname="Alice",
        lastname="Example",
        email="alice@example.com",
        password="stored-hash",
        role="guest",
    )
    login = MagicMock(return_value=user)
    monkeypatch.setattr(service, "login", login)
    try:
        assert (
            client.get(f"{prefix}/config/public").json()["registration_enabled"]
            is False
        )
        response = client.post(
            f"{prefix}/auth/register",
            json={
                "username": "new-user",
                "firstname": "New",
                "lastname": "User",
                "email": "new@example.com",
                "password": "Valid-Password9!",
                "password_confirmation": "Valid-Password9!",
            },
        )
        assert response.status_code == 403
        assert response.json() == {"detail": "Registration is disabled"}
        session.scalar.assert_not_called()
        session.add.assert_not_called()
        session.commit.assert_not_called()

        response = client.post(
            f"{prefix}/auth/login",
            json={"username": "alice", "password": "existing-password"},
        )
        assert response.status_code == 200
        assert response.json()["username"] == "alice"
        login.assert_called_once()
    finally:
        app.dependency_overrides.clear()


def test_session_token_round_trip() -> None:
    assert read_session_token(create_session_token(42)) == 42


def test_session_token_rejects_tampering_and_expiry() -> None:
    token = create_session_token(42, now=1_000)
    _user_id, expires_at, version, signature = token.split(".")

    assert (
        read_session_token(f"43.{expires_at}.{version}.{signature}", now=1_000) is None
    )
    assert read_session_token(token, now=int(expires_at) + 1) is None
    assert read_session_token("garbage") is None


def test_session_has_a_one_day_absolute_expiry() -> None:
    # Browsing cannot extend an account's authority beyond one day after sign-in.
    issued_at = 1_000
    token = create_session_token(42, now=issued_at)
    assert int(token.split(".")[1]) == issued_at + 86_400
    assert read_session_token(token, now=issued_at + 86_399) == 42
    assert read_session_token(token, now=issued_at + 86_400) is None
    assert read_session_token(token, now=issued_at + 86_401) is None


def test_previously_issued_seven_day_cookies_are_rejected() -> None:
    # Existing cookies must not retain seven-day access after the shorter policy is deployed.
    payload = f"42.{1_000 + 7 * 86_400}.0"
    signature = hmac.new(
        encryption_key().get_secret_value().encode(), payload.encode(), hashlib.sha256
    ).hexdigest()
    assert read_session_token(f"{payload}.{signature}", now=1_000) is None


def test_browser_cookie_lifetime_matches_server_expiry() -> None:
    # Both local sign-in and OIDC use this shared browser-cookie policy.
    from app.users.router import set_session_cookie

    response = Response()
    set_session_cookie(response, User(id=42, session_version=0))
    assert "Max-Age=86400" in response.headers["set-cookie"]


def test_current_user_requires_session() -> None:
    assert client.get("/auth/me").status_code == 401


@pytest.fixture
def user_update_context():
    user = User(
        id=1,
        username="alice",
        firstname="Alice",
        lastname="Example",
        email="alice@example.com",
        password="original-hash",
        session_version=0,
        role="guest",
    )
    session = MagicMock()
    session.get.return_value = user
    # Account-management locks see the separate enabled administrator.
    session.scalars.return_value.all.return_value = [2]
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: user
    yield user, session
    app.dependency_overrides.clear()


def test_update_requires_login() -> None:
    response = client.put("/users/1", json={"username": "alice", "email": ""})
    assert response.status_code == 401


def test_update_preserves_password_and_role(user_update_context) -> None:
    user, session = user_update_context
    response = client.put(
        "/users/1", json={"username": "renamed", "email": "not-an-email"}
    )
    assert response.status_code == 200
    assert response.json()["username"] == "renamed"
    assert response.json()["role"] == "guest"
    assert "password" not in response.json()
    assert user.password == "original-hash"
    session.commit.assert_called_once()


def test_admin_can_assign_domain_responsibility_and_update_names(
    user_update_context,
) -> None:
    user, session = user_update_context
    # This user starts without domain responsibilities.
    session.scalars.return_value.all.return_value = []
    domain = Domain(
        id=10, name="Finance", description="Finance data", functional_owner_id=2
    )
    session.get.side_effect = lambda model, identifier: (
        domain
        if model is Domain and identifier == 10
        else user
        if model is User and identifier == 1
        else None
    )
    app.dependency_overrides[get_current_user] = lambda: User(id=2, role="admin")

    response = client.put(
        "/users/1",
        json={
            "username": "alice",
            "firstname": "Alicia",
            "lastname": "Example",
            "email": "alice@example.com",
            "roles_and_responsibilities": [{"domain_id": 10, "role": "steward"}],
        },
    )

    assert response.status_code == 200
    assert user.firstname == "Alicia"
    assert user.lastname == "Example"
    assignment = session.add.call_args.args[0]
    assert isinstance(assignment, UserDomainResponsibility)
    assert assignment.user_id == user.id
    assert assignment.domain_id == domain.id
    assert assignment.role == "steward"
    session.commit.assert_called_once()


def test_update_rejects_nonexistent_responsibility_domain(user_update_context) -> None:
    _user, session = user_update_context
    session.get.side_effect = lambda model, _identifier: (
        None if model is Domain else _user
    )

    app.dependency_overrides[get_current_user] = lambda: User(id=2, role="admin")
    response = client.put(
        "/users/1",
        json={
            "username": "alice",
            "email": "alice@example.com",
            "roles_and_responsibilities": [{"domain_id": 999, "role": "steward"}],
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Domain must be an existing domain"
    session.commit.assert_not_called()


def test_update_hashes_new_password(user_update_context) -> None:
    user, _session = user_update_context
    # A valid session must also prove the existing credential before replacing it.
    user.password = hash_password("Old-Password9!")
    response = client.put(
        "/users/1",
        json={
            "username": "alice",
            "email": "",
            "password": "Valid-Password9!",
            "current_password": "Old-Password9!",
        },
    )
    assert response.status_code == 200
    assert verify_password("Valid-Password9!", user.password)


@pytest.mark.parametrize("prefix", ["", "/api"])
@pytest.mark.parametrize("role", ["guest", "central_data_steward"])
@pytest.mark.parametrize("proof", [None, "", "incorrect"])
def test_session_alone_cannot_replace_password(
    user_update_context, prefix, role, proof
):
    # Rejection must preserve profile details, password and session generation together.
    user, session = user_update_context
    original = hash_password("Old-Password9!")
    user.role = role
    user.password = original
    response = client.put(
        f"{prefix}/users/1",
        json={
            "username": "changed",
            "email": "changed@example.test",
            "password": "Valid-Password9!",
            "current_password": proof,
        },
    )
    assert response.status_code == 403
    assert "set-cookie" not in response.headers
    assert user.username == "alice" and user.password == original
    assert user.session_version == 0
    session.commit.assert_not_called()


@pytest.mark.parametrize("proof", [None, "", "incorrect"])
@pytest.mark.parametrize("self_reset", [False, True])
def test_administrator_reset_does_not_require_current_password(
    user_update_context, proof, self_reset
):
    # Enabled administrators can recover an account without either current password.
    user, session = user_update_context
    user.password = hash_password("Target-Password9!")
    admin = User(
        id=2,
        role="admin",
        password=hash_password("Admin-Password9!"),
        is_disabled=False,
    )
    session.get.side_effect = lambda _model, identifier, **_kw: (
        admin if identifier == 2 else user
    )
    if self_reset:
        # Administrators can recover their own local credential through the same account editor.
        user.role = "admin"
        session.scalars.return_value.all.return_value = [1, 2]
        admin = user
    app.dependency_overrides[get_current_user] = lambda: admin
    response = client.put(
        "/users/1",
        json={
            "username": "alice",
            "email": "",
            "password": "Valid-Password9!",
            "current_password": proof,
        },
    )
    assert response.status_code == 200
    assert ("set-cookie" in response.headers) == self_reset
    assert verify_password(
        "Valid-Password9!",
        user.password,
    )


@pytest.mark.parametrize("disabled", [False, True])
def test_removed_administrator_cannot_reset_password(user_update_context, disabled):
    # Previously issued administrator sessions lose reset authority after access removal.
    user, session = user_update_context
    admin = User(id=2, role="admin", is_disabled=disabled)
    session.scalars.return_value.all.return_value = [3]
    app.dependency_overrides[get_current_user] = lambda: admin
    response = client.put(
        "/users/1",
        json={"username": "alice", "email": "", "password": "Valid-Password9!"},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "An enabled administrator is required"
    session.commit.assert_not_called()


def test_requested_promotion_does_not_bypass_password_proof(user_update_context):
    # Sending an administrator role cannot grant its reset privileges to the caller.
    _user, session = user_update_context
    response = client.put(
        "/users/1",
        json={
            "username": "alice",
            "email": "",
            "role": "admin",
            "password": "Valid-Password9!",
        },
    )
    assert response.status_code == 403
    session.commit.assert_not_called()


@pytest.mark.parametrize("sso_actor", [False, True])
def test_sso_accounts_remain_provider_managed_but_admins_can_reset_local_accounts(
    user_update_context, sso_actor
):
    # Provider-managed credentials cannot become a local password through the profile API.
    user, session = user_update_context
    user.password = hash_password("Old-Password9!")
    if sso_actor:
        actor = User(
            id=2, role="admin", identity_provider="google", password=user.password
        )
        session.get.side_effect = lambda _model, identifier, **_kw: (
            actor if identifier == 2 else user
        )
        app.dependency_overrides[get_current_user] = lambda: actor
    else:
        user.identity_provider = "google"
    response = client.put(
        "/users/1",
        json={
            "username": "alice",
            "email": "",
            "password": "Valid-Password9!",
            "current_password": "Old-Password9!",
        },
    )
    assert response.status_code == (200 if sso_actor else 403)
    if not sso_actor:
        session.commit.assert_not_called()


def test_guest_cannot_edit_another_user(user_update_context) -> None:
    _user, session = user_update_context
    response = client.put("/users/2", json={"username": "bob", "email": ""})
    assert response.status_code == 403
    session.commit.assert_not_called()


def test_admin_can_edit_another_user(user_update_context) -> None:
    user, session = user_update_context
    app.dependency_overrides[get_current_user] = lambda: User(id=2, role="admin")
    response = client.put("/users/1", json={"username": "renamed", "email": ""})
    assert response.status_code == 200
    assert user.role == "guest"
    session.commit.assert_called_once()


def test_update_rejects_role_assignment(user_update_context) -> None:
    _user, session = user_update_context
    response = client.put(
        "/users/1", json={"username": "alice", "email": "", "role": "admin"}
    )
    assert response.status_code == 403
    assert _user.role == "guest"
    session.commit.assert_not_called()


@pytest.mark.parametrize("role", ["guest", "admin"])
def test_admin_can_assign_platform_role(user_update_context, role) -> None:
    user, session = user_update_context
    app.dependency_overrides[get_current_user] = lambda: User(id=2, role="admin")
    response = client.put(
        "/users/1", json={"username": "alice", "email": "", "role": role}
    )
    assert response.status_code == 200
    assert user.role == role
    assert response.json()["role"] == role
    session.commit.assert_called_once()


def test_update_rejects_unknown_role(user_update_context) -> None:
    _user, session = user_update_context
    response = client.put(
        "/users/1", json={"username": "alice", "email": "", "role": "owner"}
    )
    assert response.status_code == 422
    session.commit.assert_not_called()


def test_guest_can_submit_unchanged_role(user_update_context) -> None:
    _user, session = user_update_context
    response = client.put(
        "/users/1", json={"username": "alice", "email": "", "role": "guest"}
    )
    assert response.status_code == 200
    session.commit.assert_called_once()


def test_update_reports_duplicate_username(user_update_context) -> None:
    _user, session = user_update_context
    session.commit.side_effect = IntegrityError("update", {}, Exception("duplicate"))
    response = client.put("/users/1", json={"username": "taken", "email": ""})
    assert response.status_code == 409
    session.rollback.assert_called_once()


def test_update_reports_missing_user(user_update_context) -> None:
    _user, session = user_update_context
    session.get.return_value = None
    response = client.put("/users/1", json={"username": "alice", "email": ""})
    assert response.status_code == 404
