"""Production callback access logs must never retain authorization codes or state."""

import asyncio
import io
import logging
import os
import socket
import subprocess
import sys
from unittest.mock import MagicMock

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.core.config import application_environment
from app.core.logging import OidcCallbackAccessFilter, configure_callback_logging
from tests.core.logging_test_helpers import production_tls_environment


@pytest.fixture(autouse=True)
def restore_access_logger():
    # Logging is process-global; restore the runner's configuration after each scenario.
    logger = logging.getLogger("uvicorn.access")
    previous = (logger.filters[:], logger.handlers[:], logger.level, logger.propagate)
    yield
    logger.filters, logger.handlers, logger.level, logger.propagate = previous


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, "DEVELOPMENT"),
        ("", "DEVELOPMENT"),
        ("  ", "DEVELOPMENT"),
        ("DEVELOPMENT", "DEVELOPMENT"),
        ("production", "PRODUCTION"),
        (" PRODUCTION ", "PRODUCTION"),
        ("test", "DEVELOPMENT"),
    ],
)
def test_environment_defaults_and_normalization(monkeypatch, value, expected):
    # Preserve existing CI settings while making the documented production selection case-insensitive.
    monkeypatch.delenv("ENV", raising=False)
    if value is not None:
        monkeypatch.setenv("ENV", value)
    assert application_environment() == expected


@pytest.mark.parametrize("value", ["PRODCUTION", "staging"])
def test_unknown_environment_is_rejected(monkeypatch, value):
    # A misspelled production setting must abort startup instead of silently leaving callback logging on.
    monkeypatch.setenv("ENV", value)
    with pytest.raises(RuntimeError, match="use DEVELOPMENT or PRODUCTION"):
        configure_callback_logging()


def access_output():
    # Capture the same emitting logger used by Uvicorn, independent of its configured handlers.
    output = io.StringIO()
    logger = logging.getLogger("uvicorn.access")
    logger.handlers = [logging.StreamHandler(output)]
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger, output


@pytest.mark.parametrize(
    "path",
    [
        "/auth/oidc/callback",
        "/api/auth/oidc/callback",
        "/api/auth/oidc/callback/",
    ],
)
@pytest.mark.parametrize("status", [200, 303, 400, 500])
def test_production_suppresses_callback_access_receipts(monkeypatch, path, status):
    # Redirects and failures must not leak secrets any more than successful callbacks do.
    monkeypatch.setenv("ENV", "PRODUCTION")
    configure_callback_logging()
    logger, output = access_output()
    logger.info(
        '%s - "%s %s HTTP/%s" %d',
        "client",
        "GET",
        path + "?code=private-code&state=private-state",
        "1.1",
        status,
    )
    assert output.getvalue() == ""


def test_noncallback_logs_cannot_be_hidden_by_query_contents(monkeypatch):
    # An attacker must not suppress another endpoint's access receipt by placing a callback URL in its query.
    monkeypatch.setenv("ENV", "PRODUCTION")
    configure_callback_logging()
    logger, output = access_output()
    logger.info(
        '%s - "%s %s HTTP/%s" %d',
        "client",
        "GET",
        "/search?query=/auth/oidc/callback",
        "1.1",
        200,
    )
    assert "/search?query=" in output.getvalue()


def test_development_retains_access_logging(monkeypatch):
    # Production suppression is explicit; local development keeps its existing access diagnostics.
    monkeypatch.setenv("ENV", "PRODUCTION")
    configure_callback_logging()
    monkeypatch.setenv("ENV", "DEVELOPMENT")
    configure_callback_logging()
    logger, output = access_output()
    logger.info('client - "GET /api/auth/oidc/callback?code=synthetic HTTP/1.1" 303')
    assert "code=synthetic" in output.getvalue()


def test_configuration_is_idempotent_and_preserves_other_filters(monkeypatch):
    # Startup and reload may configure logging repeatedly without weakening existing operator filters.
    monkeypatch.setenv("ENV", "PRODUCTION")
    logger = logging.getLogger("uvicorn.access")
    other = logging.Filter()
    logger.addFilter(other)
    configure_callback_logging()
    configure_callback_logging()
    assert (
        sum(isinstance(entry, OidcCallbackAccessFilter) for entry in logger.filters)
        == 1
    )
    assert other in logger.filters


def test_preformatted_access_receipts_are_suppressed(monkeypatch):
    # Custom access formatters must not recover the sensitive callback query from an unfiltered record.
    monkeypatch.setenv("ENV", "PRODUCTION")
    configure_callback_logging()
    logger, output = access_output()
    logger.info('client - "GET /api/auth/oidc/callback?code=synthetic HTTP/1.1" 303')
    logger.info('client - "GET /auth/providers HTTP/1.1" 200')
    assert "synthetic" not in output.getvalue()
    assert "/auth/providers" in output.getvalue()


def test_invalid_mode_aborts_assembled_application(monkeypatch):
    # Fail before database or provider initialization when the production policy cannot be selected safely.
    from app import main

    monkeypatch.setenv("ENV", "PRODCUTION")
    check_database = MagicMock()
    monkeypatch.setattr(main, "require_current_revision", check_database)
    with (
        pytest.raises(RuntimeError, match="Invalid ENV configuration"),
        TestClient(main.app),
    ):
        pytest.fail("Application started with an invalid environment")
    check_database.assert_not_called()


def test_production_startup_installs_protection_automatically(monkeypatch):
    # The API must enforce production policy even if a supervisor replaced logging configuration after import.
    from app import main

    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    logger, output = access_output()
    logger.filters = [
        entry
        for entry in logger.filters
        if not isinstance(entry, OidcCallbackAccessFilter)
    ]
    with TestClient(main.app):
        assert any(
            isinstance(entry, OidcCallbackAccessFilter) for entry in logger.filters
        )
        logger.info(
            'client - "GET /auth/oidc/callback?code=startup-marker HTTP/1.1" 303'
        )
    assert "startup-marker" not in output.getvalue()


def test_import_enforces_policy_without_asgi_startup():
    # Supervisors using --lifespan off still import the application and must install the same filter.
    source = """
import logging
import app.main
from app.core.logging import OidcCallbackAccessFilter
logger = logging.getLogger('uvicorn.access')
assert any(isinstance(entry, OidcCallbackAccessFilter) for entry in logger.filters)
print('production-filter-installed')
"""
    result = subprocess.run(
        [sys.executable, "-c", source],
        env={
            **os.environ,
            "ENV": "PRODUCTION",
            **production_tls_environment(),
            "MCP_ALLOWED_HOSTS": '["localhost"]',
            "MCP_ALLOWED_ORIGINS": '["http://localhost"]',
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    assert "production-filter-installed" in result.stdout


def test_real_uvicorn_logs_hide_callbacks_without_changing_the_request(monkeypatch):
    # Exercise actual HTTP access logging while confirming the callback still receives its code and state.
    monkeypatch.setenv("ENV", "PRODUCTION")
    configure_callback_logging()
    _, output = access_output()

    async def application(scope, receive, send):
        # A synthetic callback echoes only test markers; no real identity provider is contacted.
        request = Request(scope)
        response = JSONResponse(
            {
                "code": request.query_params.get("code"),
                "state": request.query_params.get("state"),
            }
        )
        await response(scope, receive, send)

    async def exercise():
        # Bind only loopback with an operating-system-selected port and always stop the test server.
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(
                application, log_config=None, lifespan="off", access_log=True
            )
        )
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if task.done():
                        await task
                    await asyncio.sleep(0.01)
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}", timeout=5
            ) as client:
                response = await client.get(
                    "/api/auth/oidc/callback?code=private-code&state=private-state"
                )
                assert response.json() == {
                    "code": "private-code",
                    "state": "private-state",
                }
                assert (await client.get("/auth/providers")).status_code == 200
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=5)
            listener.close()

    asyncio.run(exercise())
    assert "private-code" not in output.getvalue()
    assert "private-state" not in output.getvalue()
    assert "callback" not in output.getvalue()
    assert "/auth/providers" in output.getvalue()
