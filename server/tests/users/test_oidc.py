"""OIDC security contracts, using a local signed provider rather than live accounts."""

import time
from unittest.mock import MagicMock
from uuid import uuid4

import httpx2 as httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey
from pydantic import ValidationError

from app.core.csrf import CsrfMiddleware
from app.core.database.session import get_db
from app.core.dependencies import SESSION_COOKIE
from app.core.frontend import mount_client
from app.core.security import SessionClaims, create_session_token, read_session_claims
from app.users import oidc_service
from app.users.oidc_router import router
from app.users.oidc_settings import AuthSettings

TENANT = "11111111-1111-4111-8111-111111111111"
SUBJECT = "22222222-2222-4222-8222-222222222222"
ISSUER = f"https://login.microsoftonline.com/{TENANT}/v2.0"
CONFIG = {
    "auth_mode": "hybrid",
    "oidc_enabled": True,
    "oidc_issuer_url": ISSUER,
    "oidc_client_id": "test-client",
    "oidc_client_secret": "test-secret",
    "oidc_redirect_uri": "http://localhost:8000/api/auth/oidc/callback",
    "oidc_frontend_url": "http://localhost:8080/",
    "oidc_auto_provision": True,
}


def test_local_configuration_needs_no_provider():
    # Local deployments retain password authentication without enterprise credentials.
    assert AuthSettings().auth_mode == "local"


@pytest.mark.parametrize("mode", ["oidc", "hybrid"])
@pytest.mark.parametrize(
    ("issuer", "provider", "namespace"),
    [
        (ISSUER, "entra", TENANT),
        ("https://accounts.google.com", "google", "accounts.google.com"),
    ],
)
def test_supported_provider_configuration(mode, issuer, provider, namespace):
    # Each supported issuer selects its own stable identity namespace in either SSO mode.
    settings = AuthSettings.model_validate(
        {**CONFIG, "auth_mode": mode, "oidc_issuer_url": issuer}
    )
    assert (settings.identity_provider, settings.tenant_id) == (provider, namespace)


@pytest.mark.parametrize(
    "field", ["oidc_issuer_url", "oidc_client_id", "oidc_client_secret"]
)
def test_missing_credentials_are_rejected_without_disclosing_secrets(field):
    with pytest.raises(ValidationError) as error:
        AuthSettings.model_validate({**CONFIG, field: ""})
    assert "test-secret" not in str(error.value)


@pytest.mark.parametrize(
    "overrides",
    [
        {"auth_mode": "invalid"},
        {"oidc_enabled": False},
        {"oidc_issuer_url": "https://accounts.google.com.evil.test"},
        {"oidc_issuer_url": "https://accounts.google.com/"},
        {"oidc_issuer_url": "https://idp.example.test/oidc"},
        {"oidc_issuer_url": "https://login.microsoftonline.com/common/v2.0"},
        {"oidc_issuer_url": "https://login.microsoftonline.com/organizations/v2.0"},
        {"oidc_redirect_uri": "https://evil.example/callback"},
        {"oidc_frontend_url": "https://evil.example/"},
        {"oidc_scopes": "profile email"},
        {"oidc_default_role": "admin"},
    ],
)
def test_invalid_configuration(overrides):
    with pytest.raises(ValidationError):
        AuthSettings.model_validate({**CONFIG, **overrides})


@pytest.fixture(params=["entra", "google"])
def mock_flow(monkeypatch, request):
    # Exercise the real Authlib integration, including signature/JWKS and claim validation.
    issuer = "https://accounts.google.com" if request.param == "google" else ISSUER
    for name, value in {**CONFIG, "oidc_issuer_url": issuer}.items():
        monkeypatch.setenv(
            name.upper(), str(value).lower() if isinstance(value, bool) else str(value)
        )
    key = RSAKey.generate_key(2048)
    key.ensure_kid()
    saved = {}
    behavior = {"claims": {}, "token_error": False, "unavailable": False}
    original_provider = oidc_service.provider
    nonce = ""
    exchanges = []

    def transport(request):
        if behavior["unavailable"]:
            return httpx.Response(503)
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(
                200,
                json={
                    "issuer": issuer,
                    "authorization_endpoint": issuer + "/authorize",
                    "token_endpoint": issuer + "/token",
                    "jwks_uri": issuer + "/keys",
                    "id_token_signing_alg_values_supported": ["RS256"],
                },
            )
        if request.url.path.endswith("/keys"):
            return httpx.Response(200, json={"keys": [key.as_dict(private=False)]})
        if request.url.path.endswith("/token"):
            exchanges.append(request.content.decode())
            if behavior["token_error"]:
                return httpx.Response(
                    400,
                    json={
                        "error": "invalid_grant",
                        "error_description": "private provider detail",
                    },
                )
            claims = {
                "iss": issuer,
                "sub": "app-subject",
                "aud": "test-client",
                "exp": int(time.time()) + 300,
                "iat": int(time.time()),
                "nonce": nonce,
                "tid": TENANT,
                "oid": SUBJECT,
                "email": "alice@example.test",
                "email_verified": True,
                **behavior["claims"],
            }
            if claims.get("nonce") is None:
                claims.pop("nonce")
            signing_key = (
                RSAKey.generate_key(2048) if behavior.get("invalid_signature") else key
            )
            encoded = jwt.encode({"alg": "RS256", "kid": key.kid}, claims, signing_key)
            if behavior.get("missing_id_token"):
                # Unverified profile data in an OAuth response must never provision a User.
                return httpx.Response(
                    200,
                    json={
                        "access_token": "provider-access-token",
                        "token_type": "Bearer",
                        "userinfo": claims,
                    },
                )
            return httpx.Response(
                200,
                json={
                    "access_token": "provider-access-token",
                    "token_type": "Bearer",
                    "id_token": encoded,
                },
            )
        raise AssertionError("Unexpected provider request")

    def make_provider(configuration):
        remote = original_provider(configuration)
        remote.client_kwargs["transport"] = httpx.MockTransport(transport)
        return remote

    def save(db, token, data):
        saved[token] = data

    def consume(db, token):
        from fastapi import HTTPException

        if token not in saved:
            raise HTTPException(400)
        return saved.pop(token)

    monkeypatch.setattr(oidc_service, "provider", make_provider)
    monkeypatch.setattr(oidc_service, "save_flow", save)
    monkeypatch.setattr(oidc_service, "consume_flow", consume)
    user = MagicMock(id=12, session_version=0)
    provision = MagicMock(return_value=user)
    monkeypatch.setattr(oidc_service, "provision_user", provision)
    app = FastAPI()
    app.include_router(router)
    mount_client(app, None)
    app.dependency_overrides[get_db] = lambda: MagicMock()
    client = TestClient(app)

    def begin():
        nonlocal nonce
        response = client.get("/auth/oidc/login", follow_redirects=False)
        if response.status_code == 302:
            params = httpx.URL(response.headers["location"]).params
            nonce = params["nonce"]
            return params
        return response

    yield client, begin, behavior, provision, exchanges


def test_authorization_redirect_and_successful_callback(mock_flow):
    client, begin, _, provision, exchanges = mock_flow
    # A browser switching users must receive a cookie for the verified SSO account.
    client.cookies.set(
        SESSION_COOKIE, create_session_token(99), domain="testserver.local"
    )
    params = begin()
    assert params["client_id"] == "test-client"
    assert params["redirect_uri"] == CONFIG["oidc_redirect_uri"]
    assert params["response_type"] == "code"
    assert params["code_challenge_method"] == "S256"
    assert params["code_challenge"] and params["state"] and params["nonce"]
    assert set(params["scope"].split()) == {"openid", "profile", "email"}
    response = client.get(
        "/api/auth/oidc/callback",
        params={"code": "test-code", "state": params["state"]},
        follow_redirects=False,
    )
    assert (
        response.headers["location"]
        == CONFIG["oidc_frontend_url"] + "?auth_success=sso"
    )
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "marketplace_session" in cookie
    assert "Max-Age=86400" in cookie
    assert "provider-access-token" not in cookie
    assert response.headers["cache-control"] == "no-store"
    assert read_session_claims(client.cookies[SESSION_COOKIE]) == SessionClaims(12, 0)
    assert "code_verifier=" in exchanges[0]
    provision.assert_called_once()
    # Replaying the same code and browser token cannot establish another session.
    replay = client.get(
        "/auth/oidc/callback",
        params={"code": "test-code", "state": params["state"]},
        follow_redirects=False,
    )
    assert "auth_error=sso" in replay.headers["location"]
    assert provision.call_count == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"nonce": "wrong"},
        {"nonce": None},
        {"exp": 1},
        {"iss": "https://evil.example"},
        {"aud": "another-client"},
    ],
)
def test_invalid_id_tokens_never_provision(mock_flow, changes):
    client, begin, behavior, provision, _ = mock_flow
    params = begin()
    behavior["claims"] = changes
    response = client.get(
        "/auth/oidc/callback",
        params={"code": "test-code", "state": params["state"]},
        follow_redirects=False,
    )
    assert "auth_error=sso" in response.headers["location"]
    assert "marketplace_session" not in response.headers["set-cookie"]
    provision.assert_not_called()


@pytest.mark.parametrize("mock_flow", ["google"], indirect=True)
def test_google_accepts_legacy_issuer_in_signed_token(mock_flow):
    # The legacy token claim is accepted only with the configured HTTPS Google discovery issuer.
    client, begin, behavior, provision, _ = mock_flow
    params = begin()
    behavior["claims"] = {"iss": "accounts.google.com"}
    response = client.get(
        "/auth/oidc/callback",
        params={"code": "test-code", "state": params["state"]},
        follow_redirects=False,
    )
    assert (
        response.headers["location"]
        == CONFIG["oidc_frontend_url"] + "?auth_success=sso"
    )
    provision.assert_called_once()


def test_failed_session_creation_does_not_signal_success(mock_flow, monkeypatch):
    # A verified provider identity alone is insufficient to resume the requested page.
    client, begin, _, _, _ = mock_flow
    params = begin()
    monkeypatch.setattr(
        "app.users.oidc_router.set_session_cookie", MagicMock(side_effect=ValueError)
    )
    response = client.get(
        "/auth/oidc/callback",
        params={"code": "test-code", "state": params["state"]},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert (
        response.headers["location"] == CONFIG["oidc_frontend_url"] + "?auth_error=sso"
    )
    assert SESSION_COOKIE not in response.cookies


@pytest.mark.parametrize(
    "failure",
    [
        "state",
        "code",
        "cancelled",
        "token_error",
        "invalid_signature",
        "missing_id_token",
    ],
)
def test_failed_authorization_is_sanitized(mock_flow, failure, caplog):
    client, begin, behavior, provision, exchanges = mock_flow
    params = begin()
    query = {"code": "test-code", "state": params["state"]}
    if failure == "state":
        query["state"] = "wrong"
    elif failure == "code":
        query.pop("code")
    elif failure == "cancelled":
        query = {"error": "access_denied", "state": params["state"]}
    else:
        behavior[failure] = True
    response = client.get("/auth/oidc/callback", params=query, follow_redirects=False)
    assert (
        response.headers["location"] == CONFIG["oidc_frontend_url"] + "?auth_error=sso"
    )
    provision.assert_not_called()
    # Read the OIDC diagnostic rather than pytest's raw capture of its HTTP client.
    diagnostics = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name == "app.users.oidc_router"
    )
    assert "event=oidc_callback_failed" in diagnostics
    for private_value in (
        "test-code",
        "private provider detail",
        "provider-access-token",
    ):
        assert private_value not in diagnostics
    if failure in {"state", "code", "cancelled"}:
        assert not exchanges


def test_callback_requires_the_original_browser_cookie(mock_flow, caplog):
    # A callback opened in a different browser cannot claim the original login attempt.
    client, begin, _, provision, exchanges = mock_flow
    params = begin()
    client.cookies.clear()
    response = client.get(
        "/auth/oidc/callback",
        params={"code": "private-authorization-code", "state": params["state"]},
        follow_redirects=False,
    )
    assert "auth_error=sso" in response.headers["location"]
    # Read the application diagnostic before asserting that it omits the callback values.
    diagnostics = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name == "app.users.oidc_router"
    )
    assert "stage=flow" in diagnostics
    assert "flow_cookie_present=False" in diagnostics
    assert "private-authorization-code" not in diagnostics
    provision.assert_not_called()
    assert not exchanges


def test_provider_unavailable_and_redirect_destination(mock_flow):
    client, begin, behavior, _, _ = mock_flow
    response = client.get(
        "/auth/oidc/login?next=https://evil.example", follow_redirects=False
    )
    assert (
        httpx.URL(response.headers["location"]).params["redirect_uri"]
        == CONFIG["oidc_redirect_uri"]
    )
    behavior["unavailable"] = True
    assert begin().status_code == 503


@pytest.mark.parametrize(
    "claims",
    [
        {"tid": str(uuid4()), "oid": SUBJECT},
        {"tid": TENANT},
        {"tid": TENANT, "oid": "invalid"},
    ],
)
def test_untrusted_or_incomplete_identity_rejected(claims):
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        oidc_service.identity_claims(claims, AuthSettings.model_validate(CONFIG))


def test_profile_email_and_missing_attributes():
    assert (
        oidc_service.profile_email({"preferred_username": "alice@example.test"})
        == "alice@example.test"
    )
    assert oidc_service.profile_email({"email": "invalid"}) is None
    assert oidc_service.profile_value({"name": ""}, "name") is None


def test_csrf_protection(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    app = FastAPI()
    app.add_middleware(CsrfMiddleware)
    app.post("/write")(lambda: {"ok": True})
    client = TestClient(app)
    client.cookies.set("marketplace_session", "signed-session")
    assert client.post("/write").status_code == 403
    assert client.post("/write", headers={"X-Marketplace-CSRF": "1"}).status_code == 200
    assert (
        client.post("/write", headers={"Origin": "http://testserver"}).status_code
        == 200
    )
    assert (
        client.post(
            "/write",
            headers={"Origin": "https://evil.example", "X-Marketplace-CSRF": "1"},
        ).status_code
        == 403
    )
    assert (
        client.post("/write", headers={"Sec-Fetch-Site": "cross-site"}).status_code
        == 403
    )


def test_https_requires_secure_cookies(monkeypatch):
    # Refuse an HTTPS deployment that could leak its session cookie over cleartext.
    from app.users.oidc_settings import auth_settings

    for name, value in CONFIG.items():
        monkeypatch.setenv(
            name.upper(), str(value).lower() if isinstance(value, bool) else str(value)
        )
    monkeypatch.setenv(
        "OIDC_REDIRECT_URI", "https://marketplace.example/api/auth/oidc/callback"
    )
    monkeypatch.setenv("OIDC_FRONTEND_URL", "https://marketplace.example/")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    with pytest.raises(RuntimeError, match="Invalid authentication configuration"):
        auth_settings()
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    assert auth_settings().oidc_enabled


def test_oidc_mode_rejects_password_login_and_registration(mock_flow, monkeypatch):
    # Mode enforcement lives on the server, independently of the visible form.
    from app.main import app

    monkeypatch.setenv("AUTH_MODE", "oidc")
    client = TestClient(app)
    assert (
        client.post(
            "/auth/login", json={"username": "alice", "password": "password"}
        ).status_code
        == 403
    )
    response = client.post(
        "/auth/register",
        json={
            "username": "alice",
            "firstname": "Alice",
            "lastname": "Example",
            "email": "alice@example.test",
            "password": "Valid-Password9!",
            "password_confirmation": "Valid-Password9!",
        },
    )
    assert response.status_code == 403
    from app.users.oidc_settings import auth_settings

    google = auth_settings().identity_provider == "google"
    assert client.get("/auth/providers").json() == {
        "local": False,
        "microsoft": not google,
        "google": google,
    }


def test_google_identity_policy():
    # Google uses its verified subject, not Entra claims or mutable email, as identity.
    settings = AuthSettings.model_validate(
        {**CONFIG, "oidc_issuer_url": "https://accounts.google.com"}
    )
    assert settings.identity_provider == "google"
    assert oidc_service.identity_claims({"sub": "google-subject"}, settings) == (
        "accounts.google.com",
        "google-subject",
    )
    from fastapi import HTTPException

    for subject in (None, "", "a" * 256, "invalid subject"):
        with pytest.raises(HTTPException):
            oidc_service.identity_claims({"sub": subject}, settings)
    for verified in (False, None, "true"):
        assert (
            oidc_service.profile_email(
                {"email": "alice@example.test", "email_verified": verified},
                identity_provider="google",
            )
            is None
        )
    assert (
        oidc_service.profile_email(
            {"email": "alice@example.test", "email_verified": True},
            identity_provider="google",
        )
        == "alice@example.test"
    )


def test_external_account_cannot_use_password_login():
    # Even an assigned local password must not become an alternate identity-linking path.
    from fastapi import HTTPException

    from app.users.model import User
    from app.users.schemas import LoginRequest
    from app.users.service import login

    db = MagicMock()
    db.scalar.return_value = User(identity_provider="entra", is_disabled=False)
    with pytest.raises(HTTPException, match="401"):
        login(LoginRequest(username="alice", password="password"), db)
