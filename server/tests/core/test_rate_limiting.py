"""Sensitive APIs share bounded, configurable budgets before executing application work."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse, StreamingResponse

from app.core import rate_limiting as rate
from app.core.security import create_session_token


@pytest.mark.parametrize("value", ["0", "-1", "nonsense", "60001"])
def test_invalid_rate_configuration_is_rejected(monkeypatch, value):
    # Invalid operator settings must never accidentally disable protection.
    monkeypatch.setenv("RATE_LIMIT_REQUESTS_PER_MINUTE", value)
    with pytest.raises(RuntimeError, match="rate-limit configuration"):
        rate.rate_limit_settings()


def test_defaults_and_environment_overrides(monkeypatch):
    # Defaults protect sign-in more tightly, while a base override can tighten every category.
    for name in (
        "RATE_LIMIT_REQUESTS_PER_MINUTE",
        "AUTH_RATE_LIMIT_REQUESTS_PER_MINUTE",
        "EXPENSIVE_RATE_LIMIT_REQUESTS_PER_MINUTE",
        "GLOBAL_RATE_LIMIT_REQUESTS_PER_MINUTE",
    ):
        monkeypatch.delenv(name, raising=False)
    defaults = rate.rate_limit_settings()
    assert (
        defaults.requests_per_minute,
        defaults.auth_requests_per_minute,
        defaults.expensive_requests_per_minute,
        defaults.global_requests_per_minute,
    ) == (60, 10, 20, 600)
    monkeypatch.setenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "3")
    assert rate.rate_limit_settings().auth_requests_per_minute == 3
    assert rate.rate_limit_settings().expensive_requests_per_minute == 3
    monkeypatch.setenv("AUTH_RATE_LIMIT_REQUESTS_PER_MINUTE", "7")
    monkeypatch.setenv("EXPENSIVE_RATE_LIMIT_REQUESTS_PER_MINUTE", "8")
    monkeypatch.setenv("GLOBAL_RATE_LIMIT_REQUESTS_PER_MINUTE", "90")
    settings = rate.rate_limit_settings()
    assert (
        settings.auth_requests_per_minute,
        settings.expensive_requests_per_minute,
        settings.global_requests_per_minute,
    ) == (7, 8, 90)


def test_sliding_window_recovers_without_boundary_bursts():
    # Requests remain charged for a full minute, rather than resetting at a wall-clock boundary.
    now = [0.0]
    limiter = rate.RequestThrottle(rate.RateLimitSettings(), clock=lambda: now[0])
    assert limiter.admit([("reader", 2)]) == 0
    now[0] = 59
    assert limiter.admit([("reader", 2)]) == 0
    assert limiter.admit([("reader", 2)]) == 1
    now[0] = 60
    assert limiter.admit([("reader", 2)]) == 0
    assert limiter.admit([("reader", 2)]) == 59


def test_concurrent_reservations_do_not_exceed_allowance():
    # Parallel application threads must not all observe the same unconsumed allowance.
    limiter = rate.RequestThrottle(rate.RateLimitSettings())
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(lambda _: limiter.admit([("shared", 5)]), range(40)))
    assert results.count(0) == 5


def test_tracking_capacity_fails_closed_and_recovers():
    # New identities cannot evict live counters and obtain an unlimited fresh allowance.
    now = [0.0]
    limiter = rate.RequestThrottle(
        rate.RateLimitSettings(), clock=lambda: now[0], max_buckets=2
    )
    assert limiter.admit([("global", 10), ("first", 1)]) == 0
    assert limiter.admit([("global", 10), ("second", 1)]) == 60
    assert limiter.admit([("global", 10), ("first", 1)]) == 60
    now[0] = 60
    assert limiter.admit([("global", 10), ("second", 1)]) == 0
    assert len(limiter.buckets) == 2


@pytest.fixture
def guarded(monkeypatch):
    # A lightweight downstream app proves rejection happens before business work or body parsing.
    limiter = rate.RequestThrottle(
        rate.RateLimitSettings(
            requests_per_minute=2,
            auth_requests_per_minute=2,
            expensive_requests_per_minute=2,
            global_requests_per_minute=100,
        )
    )
    calls = []

    async def application(scope, receive, send):
        # Include streaming output to protect the chat transport contract.
        calls.append(scope["path"])
        response = (
            StreamingResponse(iter(["first", "second"]))
            if scope["path"] == "/stream"
            else JSONResponse({"ok": True})
        )
        await response(scope, receive, send)

    monkeypatch.setattr(rate, "request_throttle", lambda: limiter)
    return rate.RateLimitMiddleware(application, mcp_path="/custom-mcp"), limiter, calls


def test_auth_aliases_share_quota_and_return_retry_instructions(guarded):
    # Switching login, registration, OIDC, or /api URLs does not bypass the authentication budget.
    application, _, calls = guarded
    client = TestClient(application)
    assert client.post("/auth/login").status_code == 200
    assert client.post("/api/auth/register").status_code == 200
    response = client.get("/api/auth/oidc/login")
    assert response.status_code == 429
    assert 1 <= int(response.headers["Retry-After"]) <= 60
    assert response.headers["Cache-Control"] == "no-store"
    assert len(calls) == 2


def test_proxy_prefix_and_public_search_share_sensitive_budgets(guarded):
    # A legitimate proxy prefix and a catalogue visibility change must not create new allowances.
    application, _, calls = guarded
    client = TestClient(application, root_path="/gateway")
    assert client.post("/gateway/auth/login").status_code == 200
    assert client.post("/gateway/api/auth/register").status_code == 200
    assert client.get("/gateway/api/auth/oidc/login").status_code == 429
    assert client.get("/gateway/api/public/search").status_code == 200
    assert client.get("/gateway/search").status_code == 200
    assert client.get("/gateway/public/search").status_code == 429
    assert [client.post("/gateway/custom-mcp").status_code for _ in range(3)] == [
        200,
        200,
        429,
    ]
    assert len(calls) == 6


@pytest.mark.parametrize(
    "path",
    [
        "/semantic-search",
        "/agent/conversations/a/messages",
        "/data-issues/7/suggest-actions",
        "/api/data-issues/7/suggest-actions",
        "/source-systems/4/sync",
        "/source-systems/4/connection/test",
        "/custom-mcp",
        "/api/custom-mcp/",
        "/admin/branding/assets/logo",
        "/api/admin/branding/assets/hero/",
    ],
)
def test_expensive_and_mounted_mcp_requests_are_bounded(guarded, path):
    # FastAPI and configurable MCP mounts are covered before their respective handlers execute.
    application, _, calls = guarded
    client = TestClient(application)
    assert [client.post(path).status_code for _ in range(3)] == [200, 200, 429]
    assert len(calls) == 2


@pytest.mark.parametrize(
    "mount",
    ["/mcp", "/custom-mcp/", "/api/partner-mcp", "/api/partners/mcp/", "/api/api/mcp"],
)
def test_configured_mcp_mount_is_bounded(guarded, monkeypatch, mount):
    # Every accepted mount uses the configured MCP allowance, including mounts below /api.
    from app.mcp.config import load_mcp_settings

    application, _, calls = guarded
    monkeypatch.setenv("MCP_PATH", mount)
    settings = load_mcp_settings()
    middleware = rate.RateLimitMiddleware(application.app, mcp_path=settings.path)
    client = TestClient(middleware)
    responses = [client.post(mount) for _ in range(3)]
    assert [response.status_code for response in responses] == [200, 200, 429]
    assert "Retry-After" in responses[-1].headers
    assert len(calls) == 2


@pytest.mark.parametrize("mount", ["/mcp", "/api/partner-mcp/", "/api/api/mcp"])
def test_configured_mcp_aliases_and_children_share_budget(guarded, mount):
    # Mount spelling, trailing slashes and child routes cannot each grant a fresh allowance.
    application, limiter, calls = guarded
    middleware = rate.RateLimitMiddleware(application.app, mcp_path=mount)
    direct = mount.rstrip("/")
    alias = direct[4:] if direct.startswith("/api/") else "/api" + direct
    client = TestClient(middleware)
    assert client.post(direct + "-unrelated").status_code == 200
    responses = [
        client.post(path)
        for path in (direct + "/", alias + "/messages", "/api" + direct)
    ]
    assert [response.status_code for response in responses] == [200, 200, 429]
    assert len(calls) == 3
    assert len(limiter.buckets["mcp:ip:testclient"]) == 2


def test_forwarded_headers_do_not_supply_a_new_identity(guarded):
    # Untrusted forwarded-address headers cannot reset the actual peer's allowance.
    application, _, _ = guarded
    client = TestClient(application)
    responses = [
        client.post("/auth/login", headers={"X-Forwarded-For": str(i)})
        for i in range(3)
    ]
    assert [response.status_code for response in responses] == [200, 200, 429]


def test_verified_user_budget_spans_addresses_and_conversations(guarded):
    # A signed account identity cannot multiply its allowance by changing networks or conversations.
    application, _, _ = guarded
    cookie = create_session_token(123)
    statuses = []
    for number in range(3):
        client = TestClient(application, client=(f"client-{number}", 1234))
        client.cookies.set("marketplace_session", cookie)
        statuses.append(
            client.post(f"/agent/conversations/{number}/messages").status_code
        )
    assert statuses == [200, 200, 429]


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/search"),
        ("POST", "/semantic-search"),
        ("POST", "/agent/conversations/a/messages"),
        ("POST", "/source-systems/4/sync"),
        ("POST", "/source-systems/4/connection/test"),
    ],
)
def test_ignored_authorization_does_not_replace_cookie_budget(guarded, method, path):
    # Rotating ignored headers and peer addresses must not multiply a cookie user's allowance.
    application, limiter, calls = guarded
    statuses = []
    for number in range(3):
        client = TestClient(application, client=(f"client-{number}", 1234))
        client.cookies.set("marketplace_session", create_session_token(123))
        statuses.append(
            client.request(
                method,
                path if number % 2 == 0 else "/api" + path,
                headers={"Authorization": f"Bearer ignored-{number}"},
            ).status_code
        )
    assert statuses == [200, 200, 429]
    assert len(calls) == 2
    assert "expensive:user:123" in limiter.buckets
    assert not any(":token:" in key for key in limiter.buckets)


def test_mcp_bearer_budget_spans_addresses_cookies_and_scheme_case(guarded):
    # MCP authenticates the explicit credential, independently of any accompanying browser account.
    application, limiter, _ = guarded
    statuses = []
    for number, scheme in enumerate(("Bearer", "bearer", "BEARER")):
        client = TestClient(application, client=(f"client-{number}", 1234))
        client.cookies.set("marketplace_session", create_session_token(123 + number))
        statuses.append(
            client.post(
                "/custom-mcp" if number % 2 == 0 else "/api/custom-mcp/",
                headers={"Authorization": f"{scheme} secret-value"},
            ).status_code
        )
    assert statuses == [200, 200, 429]
    assert not any(":user:" in key for key in limiter.buckets)


def test_mcp_cookie_budget_applies_without_an_authorization_header(guarded):
    # Browser MCP calls without explicit credentials still share a signed user allowance across networks.
    application, _, _ = guarded
    statuses = []
    for number in range(3):
        client = TestClient(application, client=(f"client-{number}", 1234))
        client.cookies.set("marketplace_session", create_session_token(123))
        statuses.append(client.post("/custom-mcp").status_code)
    assert statuses == [200, 200, 429]


@pytest.mark.parametrize("authorization", ["", "Bearer invalid"])
def test_explicit_invalid_mcp_header_does_not_charge_cookie_user(
    guarded, authorization
):
    # MCP rejects explicit invalid credentials instead of falling back to the browser session.
    application, limiter, _ = guarded
    client = TestClient(application)
    client.cookies.set("marketplace_session", create_session_token(123))
    client.post("/custom-mcp", headers={"Authorization": authorization})
    assert not any(":user:" in key for key in limiter.buckets)
    assert any(":token:" in key for key in limiter.buckets)


def test_global_budget_limits_distinct_clients(guarded):
    # Rotating identities must still respect the process-wide protection budget.
    application, limiter, _ = guarded
    limiter.settings = limiter.settings.model_copy(
        update={"global_requests_per_minute": 2}
    )
    statuses = [
        TestClient(application, client=(str(i), 1)).post("/auth/login").status_code
        for i in range(3)
    ]
    assert statuses == [200, 200, 429]


def test_credentials_are_not_stored_in_tracking_keys(guarded):
    # Bearer credentials may identify a caller only through their digest.
    application, limiter, _ = guarded
    TestClient(application).post(
        "/custom-mcp", headers={"Authorization": "Bearer secret-value"}
    )
    assert all("secret-value" not in key for key in limiter.buckets)


def test_recovery_and_ordinary_streaming_routes_stay_available(guarded):
    # Hitting an auth limit must not prevent sign-out, provider callbacks, browsing or normal streaming.
    application, _, _ = guarded
    client = TestClient(application)
    for _ in range(3):
        client.post("/auth/login")
    assert client.post("/auth/logout").status_code == 200
    assert client.get("/auth/oidc/callback").status_code == 200
    assert client.get("/users").status_code == 200
    assert client.get("/stream").text == "firstsecond"


def test_assembled_application_enforces_limits(monkeypatch):
    # Exercise real middleware ordering and the /api alias without connecting to a database.
    from app.main import app

    monkeypatch.setenv("AUTH_RATE_LIMIT_REQUESTS_PER_MINUTE", "1")
    client = TestClient(app)
    assert client.post("/auth/login", json={}).status_code == 422
    assert client.post("/api/auth/login", json={}).status_code == 429


def test_mapping_enqueue_aliases_share_expensive_budget_and_polling_stays_available(
    guarded,
):
    # The same signed curator cannot reset the limit by switching networks, paths or mapping types.
    application, limiter, calls = guarded
    token = create_session_token(123)
    paths = [
        "/glossaries/1/ai-mapping-analyses",
        "/api/collections/2/ai-mapping-analyses/",
        "/api/logical-data-models/3/ai-mapping-analyses",
    ]
    statuses = []
    for address, route in enumerate(paths):
        client = TestClient(application, client=(f"peer-{address}", 1234))
        client.cookies.set("marketplace_session", token)
        try:
            statuses.append(client.post(route).status_code)
            assert client.get(route.rstrip("/") + "/42").status_code == 200
        finally:
            client.close()
    assert statuses == [200, 200, 429]
    assert len(limiter.buckets["expensive:user:123"]) == 2
    assert paths[-1] not in calls


def test_branding_aliases_share_the_existing_expensive_budget(guarded):
    # Changing asset kind or the API prefix does not reserve a separate upload allowance.
    application, _, calls = guarded
    client = TestClient(application)
    assert client.post("/admin/branding/assets/logo").status_code == 200
    assert client.post("/api/admin/branding/assets/hero").status_code == 200
    response = client.post("/api/admin/branding/assets/favicon/")
    assert response.status_code == 429
    assert "Retry-After" in response.headers
    assert len(calls) == 2


@pytest.mark.parametrize(
    "path",
    [
        "/search/suggestions",
        "/public/search/suggestions",
        "/markdown/index.md",
        "/api/markdown/data-products.md",
    ],
)
def test_catalogue_projections_share_expensive_budget(guarded, path):
    # Anonymous projections consume the same bounded database allowance as full catalogue search.
    application, _, calls = guarded
    client = TestClient(application)
    assert [client.get(path).status_code for _ in range(3)] == [200, 200, 429]
    assert len(calls) == 2


def test_global_budget_covers_uncategorized_routes(guarded):
    # Choosing an ordinary URL cannot evade the process-wide request ceiling.
    application, limiter, _ = guarded
    limiter.settings = limiter.settings.model_copy(
        update={"global_requests_per_minute": 2}
    )
    statuses = [
        TestClient(application, client=(str(i), 1)).get("/users").status_code
        for i in range(3)
    ]
    assert statuses == [200, 200, 429]


def test_negotiated_markdown_uses_the_document_budget(guarded):
    # Accept negotiation cannot obtain an unmetered alternate spelling of a Markdown document.
    application, _, _ = guarded
    client = TestClient(application)
    assert [
        client.get("/data-products/1", headers={"Accept": "text/markdown"}).status_code
        for _ in range(3)
    ] == [200, 200, 429]


def test_markdown_accept_does_not_replace_authentication_budget(guarded):
    # Content negotiation cannot move an OIDC login into the more permissive catalogue allowance.
    application, limiter, _ = guarded
    limiter.settings = limiter.settings.model_copy(
        update={"expensive_requests_per_minute": 10}
    )
    client = TestClient(application)
    assert [
        client.get("/auth/oidc/login", headers={"Accept": "text/markdown"}).status_code
        for _ in range(3)
    ] == [200, 200, 429]
