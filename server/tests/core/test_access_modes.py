"""Verify deployment defaults and the catalogue's public entry boundary."""

import re

import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient

from app.core.config import access_settings, registration_enabled
from app.core.security import create_session_token
from app.domains.feature_scope import FeatureScopeValues
from app.main import app


@pytest.mark.parametrize(
    ("environment", "default"), [("DEVELOPMENT", "public"), ("PRODUCTION", "private")]
)
@pytest.mark.parametrize("value", [None, "", "  ", "public", "private"])
def test_access_mode_defaults(
    monkeypatch: pytest.MonkeyPatch, value: str | None, environment: str, default: str
):
    # Development supports discovery by default; production operators opt in explicitly.
    monkeypatch.setenv("ENV", environment)
    monkeypatch.delenv("MARKETPLACE_ACCESS_MODE", raising=False)
    if value is not None:
        monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", value)
    assert access_settings().access_mode == ((value or "").strip() or default)


@pytest.mark.parametrize("value", ["PUBLIC", "internal", "pubic", "false"])
def test_invalid_access_mode(monkeypatch: pytest.MonkeyPatch, value: str):
    # Typos must not silently publish catalogue metadata.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", value)
    with pytest.raises(RuntimeError, match="MARKETPLACE_ACCESS_MODE"):
        access_settings()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, True),
        ("", True),
        ("  ", True),
        ("true", True),
        ("FALSE", False),
        (" false ", False),
    ],
)
def test_registration_setting(monkeypatch: pytest.MonkeyPatch, value, expected):
    # Development keeps a convenient local sign-up flow.
    monkeypatch.setenv("ENV", "DEVELOPMENT")
    monkeypatch.delenv("REGISTRATION_ENABLED", raising=False)
    if value is not None:
        monkeypatch.setenv("REGISTRATION_ENABLED", value)
    assert registration_enabled() is expected


def test_production_registration_is_opt_in(monkeypatch: pytest.MonkeyPatch):
    # Production deployments must explicitly allow local account enrolment.
    monkeypatch.setenv("ENV", "PRODUCTION")
    for value in ("", " "):
        monkeypatch.setenv("REGISTRATION_ENABLED", value)
        assert not registration_enabled()
    monkeypatch.delenv("REGISTRATION_ENABLED")
    assert not registration_enabled()
    monkeypatch.setenv("REGISTRATION_ENABLED", "true")
    assert registration_enabled()


@pytest.mark.parametrize("value", ["0", "disabled", "tru"])
def test_invalid_registration_setting(monkeypatch: pytest.MonkeyPatch, value: str):
    # A typo must not silently reopen self-registration.
    monkeypatch.setenv("REGISTRATION_ENABLED", value)
    with pytest.raises(RuntimeError, match="REGISTRATION_ENABLED"):
        registration_enabled()


@pytest.mark.parametrize("mode", ["public", "private"])
def test_public_configuration_and_absent_session(
    monkeypatch: pytest.MonkeyPatch, mode: str
):
    # Configuration and absent-session bootstrap are available before sign-in in either mode.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", mode)
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    client = TestClient(app)
    response = client.get("/api/config/public")
    assert response.json() == {
        "access_mode": mode,
        "authentication_enabled": True,
        "registration_enabled": True,
        "experiences": FeatureScopeValues().model_dump(),
    }
    assert response.headers["cache-control"] == "no-store"
    response = client.get("/api/auth/session")
    assert response.status_code == 200
    assert response.json() is None


@pytest.mark.parametrize("mode", ["public", "private"])
@pytest.mark.parametrize("credential", ["bad-cookie", "expired-cookie", "bearer"])
def test_bad_credentials_do_not_become_anonymous(
    monkeypatch: pytest.MonkeyPatch, mode: str, credential: str
):
    # Explicit rejected credentials remain errors, even where no cookie would allow discovery.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", mode)
    client = TestClient(app)
    if credential == "bearer":
        client.headers["Authorization"] = "Bearer invalid"
    else:
        client.cookies.set(
            "marketplace_session",
            create_session_token(1, now=0)
            if credential == "expired-cookie"
            else "invalid",
        )
    for path in ["/api/auth/session", "/api/public/domains", "/markdown/index.md"]:
        assert client.get(path).status_code == 401


@pytest.mark.parametrize("mode", ["public", "private"])
def test_privileged_endpoints_stay_protected(
    monkeypatch: pytest.MonkeyPatch, mode: str
):
    # Opening discovery must not weaken administrator, personal, AI or write dependencies.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", mode)
    client = TestClient(app)
    for path in [
        "/api/users",
        "/api/admin/users",
        "/api/marketplace-activities/recent",
        "/api/data-products/1",
    ]:
        assert client.get(path).status_code == 401
    for method, path, body in [
        ("POST", "/api/domains", {}),
        ("PUT", "/api/domains/1", {}),
        ("DELETE", "/api/domains/1", None),
        ("POST", "/api/tags", {}),
        ("POST", "/api/data-products", {}),
    ]:
        assert client.request(method, path, json=body).status_code == 401


def test_private_discovery_and_markdown_gate(monkeypatch: pytest.MonkeyPatch):
    # Private mode closes every public entry before it can query catalogue data.
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", " ")
    client = TestClient(app)
    for path in [
        "/api/public/data-products",
        "/api/public/search?q=test",
        "/llms.txt",
        "/markdown/index.md",
        "/markdown/data-products/1.md",
    ]:
        assert client.get(path).status_code == 401
    response = client.get("/api/data-products/1", headers={"Accept": "text/markdown"})
    assert response.status_code == 401


@pytest.mark.parametrize(("mode", "registration"), [("oidc", False), ("hybrid", True)])
def test_configuration_respects_existing_sso_registration(
    monkeypatch, mode, registration
):
    # Discovery changes neither provider configuration nor the local-registration policy.
    monkeypatch.setenv("AUTH_MODE", mode)
    monkeypatch.setenv("OIDC_ENABLED", "true")
    monkeypatch.setenv("OIDC_ISSUER_URL", "https://accounts.google.com")
    monkeypatch.setenv("OIDC_CLIENT_ID", "access-fixture")
    monkeypatch.setenv("OIDC_CLIENT_SECRET", "test-only-client-secret")
    monkeypatch.setenv("OIDC_REDIRECT_URI", "http://localhost/api/auth/oidc/callback")
    monkeypatch.setenv("OIDC_FRONTEND_URL", "http://localhost")
    response = TestClient(app).get("/api/config/public")
    assert response.status_code == 200
    assert response.json()["registration_enabled"] is registration


@pytest.mark.parametrize("prefix", ["", "/api"])
def test_every_public_projection_is_gated_in_private_mode(monkeypatch, prefix):
    # New catalogue reads must not accidentally omit private-mode enforcement when routes are extended.
    from app.discovery.router import router

    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    client = TestClient(app)
    for route in iter_route_contexts(router.routes):
        if not isinstance(route.original_route, APIRoute) or route.path is None:
            continue
        path = re.sub(
            r"\{[^}]+\}",
            "1",
            route.path.replace("{code}", "PUBLIC").replace(
                "{entity_type}", "data_product"
            ),
        )
        for method in route.methods or ():
            response = client.request(method, prefix + path, params={"q": "customer"})
            assert response.status_code == 401, (method, prefix + path, response.text)
