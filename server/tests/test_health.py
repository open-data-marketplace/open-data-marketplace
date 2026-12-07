import pytest
from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

from app.core.request_logging import request_error_response
from app.core.security_headers import BrowserSecurityHeadersMiddleware
from app.main import app


@pytest.mark.parametrize("access_mode", ["public", "private"])
@pytest.mark.parametrize("path", ["/health", "/api/health"])
def test_health_is_available_without_authentication(
    monkeypatch: pytest.MonkeyPatch, access_mode: str, path: str
) -> None:
    # Azure probes must work in either access mode without a user session.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", access_mode)
    response = TestClient(app).get(path, follow_redirects=False)
    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}
    assert response.headers["content-type"] == "application/json"
    assert response.headers["cache-control"] == "no-store"


def test_health_is_not_in_openapi() -> None:
    # Operational probes are not part of the generated client API contract.
    schema = TestClient(app).get("/openapi.json").json()
    assert "/health" not in schema["paths"]
    assert "/api/health" not in schema["paths"]


def test_health_and_origin_rejections_have_security_headers() -> None:
    # Browser policy is consistent on ordinary application output and middleware denials.
    client = TestClient(app, base_url="https://odm.example.test")
    health = client.get("/api/health")
    rejection = client.post(
        "/api/auth/logout", headers={"Origin": "https://other.example.test"}
    )
    assert (health.status_code, rejection.status_code) == (200, 403)
    for response in (health, rejection):
        assert response.headers.get_list("x-content-type-options") == ["nosniff"]
        assert response.headers.get_list("referrer-policy") == [
            "strict-origin-when-cross-origin"
        ]
        assert response.headers["content-security-policy"] == "frame-ancestors 'none'"
        assert response.headers["x-frame-options"] == "DENY"
        assert "strict-transport-security" not in response.headers


def test_response_security_headers_preserve_route_policy_and_cover_unhandled_errors():
    # Callback-specific policy survives and a safe 500 carries the same browser defaults.
    application = FastAPI()
    application.add_middleware(BrowserSecurityHeadersMiddleware)
    application.add_exception_handler(500, request_error_response)

    @application.get("/callback")
    def callback() -> Response:
        # Keep callback URL parameters out of downstream referrers.
        return Response(headers={"Referrer-Policy": "no-referrer"})

    @application.get("/failure")
    def failure() -> None:
        # Exercise Starlette's error response outside the normal middleware stack.
        raise RuntimeError("sensitive exception")

    client = TestClient(application, raise_server_exceptions=False)
    assert client.get("/callback").headers.get_list("referrer-policy") == [
        "no-referrer"
    ]
    response = client.get("/failure")
    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
