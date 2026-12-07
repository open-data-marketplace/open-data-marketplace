"""Startup protects sessions with valid signing keys and production HTTPS cookies."""

from base64 import urlsafe_b64encode
from unittest.mock import MagicMock

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from starlette.responses import Response

from app import main
from app.core.config import session_cookie_secure
from app.users.model import User
from app.users.oidc_settings import auth_settings
from app.users.router import set_session_cookie


@pytest.fixture(params=["local", "oidc", "hybrid"])
def auth_mode(monkeypatch, request):
    # Supply valid provider settings so each case isolates the shared production cookie requirement.
    mode = request.param
    for name, value in {
        "AUTH_MODE": mode,
        "OIDC_ENABLED": "false" if mode == "local" else "true",
        "OIDC_ISSUER_URL": "https://accounts.google.com",
        "OIDC_CLIENT_ID": "test-client",
        "OIDC_CLIENT_SECRET": "test-secret",
        "OIDC_REDIRECT_URI": "https://marketplace.example/api/auth/oidc/callback",
        "OIDC_FRONTEND_URL": "https://marketplace.example/",
    }.items():
        monkeypatch.setenv(name, value)
    return mode


@pytest.mark.parametrize(
    "secure", [None, "false", "", "0", '"false"', "'0'", "yes", "treu"]
)
def test_insecure_production_aborts_before_database_or_providers(
    monkeypatch, auth_mode, secure
):
    # Missing, disabled and mistyped protection must stop startup with an actionable operator message.
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    if secure is not None:
        monkeypatch.setenv("SESSION_COOKIE_SECURE", secure)
    database = MagicMock()
    providers = MagicMock()
    monkeypatch.setattr(main, "require_current_revision", database)
    monkeypatch.setattr(main, "agent_lifespan", providers)
    with pytest.raises(
        RuntimeError, match="ENV=PRODUCTION requires SESSION_COOKIE_SECURE=true"
    ):
        with TestClient(main.app):
            pytest.fail(f"Insecure production {auth_mode} authentication started")
    database.assert_not_called()
    providers.assert_not_called()


@pytest.mark.parametrize(
    "secure", ["true", "TRUE", '"true"', "'true'", "1", '"1"', "  ' TRUE '  "]
)
def test_production_configuration_issues_secure_session_cookies(
    monkeypatch, auth_mode, secure
):
    # Every supported mode must accept HTTPS protection and use it on the actual session cookie.
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", secure)
    assert auth_settings().auth_mode == auth_mode
    response = Response()
    set_session_cookie(response, User(id=1, username="reader", session_version=0))
    assert "Secure" in response.headers["set-cookie"]
    assert "HttpOnly" in response.headers["set-cookie"]


@pytest.mark.parametrize(
    "secure",
    [None, "", " \t ", '""', "''", "false", "FALSE", '"false"', "'false'", "0", '"0"'],
)
def test_disabled_or_empty_cookie_setting_defaults_to_false(monkeypatch, secure):
    # Local HTTP remains available when the deployment slot is empty or explicitly disabled.
    monkeypatch.setenv("ENV", "DEVELOPMENT")
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    if secure is not None:
        monkeypatch.setenv("SESSION_COOKIE_SECURE", secure)
    assert session_cookie_secure() is False


@pytest.mark.parametrize("secure", ["yes", "treu", "2", '"true', 'true"', '""true""'])
def test_invalid_cookie_setting_is_rejected(monkeypatch, secure):
    # A typo or malformed quoting must not silently change session protection.
    monkeypatch.setenv("ENV", "DEVELOPMENT")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", secure)
    with pytest.raises(RuntimeError, match="Invalid SESSION_COOKIE_SECURE"):
        session_cookie_secure()


@pytest.mark.parametrize("environment", [None, "DEVELOPMENT", "test"])
def test_local_http_development_remains_supported(monkeypatch, environment):
    # Local development and CI retain their existing HTTP defaults without production overrides.
    monkeypatch.delenv("ENV", raising=False)
    if environment is not None:
        monkeypatch.setenv("ENV", environment)
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    assert auth_settings().auth_mode == "local"
    assert session_cookie_secure() is False


@pytest.mark.parametrize("environment", ["DEVELOPMENT", "PRODUCTION"])
@pytest.mark.parametrize(
    "key",
    [
        None,
        "",
        " ",
        "private-invalid-key",
        urlsafe_b64encode(b"short").decode(),
        urlsafe_b64encode(b"x" * 33).decode(),
        urlsafe_b64encode(b"x" * 32).decode() + "\n",
    ],
)
def test_invalid_signing_key_aborts_before_database_or_providers(
    monkeypatch, auth_mode, environment, key
):
    # A deployment must fail before accepting traffic rather than fail after a user signs in.
    monkeypatch.setenv("ENV", environment)
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    if key is not None:
        monkeypatch.setenv("ENCRYPTION_KEY", key)
    database = MagicMock()
    providers = MagicMock()
    monkeypatch.setattr(main, "require_current_revision", database)
    monkeypatch.setattr(main, "agent_lifespan", providers)
    with pytest.raises(RuntimeError, match="Server startup aborted") as error:
        with TestClient(main.app):
            pytest.fail(f"Invalid signing key accepted for {auth_mode}")
    message = str(error.value)
    assert "ENCRYPTION_KEY is missing or invalid" in message
    assert "server/.env or the server environment" in message
    assert "32-byte Fernet key" in message
    assert "restart the server" in message
    assert "restore its original key" in message
    assert "docs/installation.md" in message
    assert error.value.__suppress_context__
    if key and key.strip():
        assert key not in message
    database.assert_not_called()
    providers.assert_not_called()


@pytest.mark.parametrize("environment", ["DEVELOPMENT", "PRODUCTION"])
def test_valid_signing_key_allows_startup_to_reach_database_validation(
    monkeypatch, auth_mode, environment
):
    # A provisioned key permits startup to proceed without replacing it or bypassing migration checks.
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("ENV", environment)
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    monkeypatch.setenv("ENCRYPTION_KEY", key)
    database = MagicMock(side_effect=RuntimeError("revision gate reached"))
    monkeypatch.setattr(main, "require_current_revision", database)
    with pytest.raises(RuntimeError, match="revision gate reached"):
        with TestClient(main.app):
            pytest.fail(f"Migration gate bypassed for {auth_mode}")
    database.assert_called_once_with()
