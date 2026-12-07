"""Verify HTTP lifecycle correlation at the application and ASGI boundaries."""

import asyncio
import json
import logging
from uuid import UUID

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from starlette.responses import StreamingResponse
from structlog.contextvars import get_contextvars

from app import main
from app.audit.request_scope import current_scope
from app.core.logging import configure_logging
from app.core.request_logging import (
    REQUEST_ID,
    RequestLoggingMiddleware,
    request_error_response,
)
from tests.core.logging_test_helpers import production_tls_environment
from tests.core.test_structured_logging import _run_script


@pytest.fixture(autouse=True)
def configured_logging(caplog):
    # Use the production processors without changing the suite's default capture level.
    with caplog.at_level(logging.INFO):
        configure_logging()
        yield


@pytest.fixture
def boundary():
    # Use the production error handler and receipt middleware with controlled routes.
    app = FastAPI()
    app.add_exception_handler(500, request_error_response)
    app.add_middleware(RequestLoggingMiddleware)
    return app


def receipts(caplog):
    # Structlog attaches event dictionaries to stdlib records before formatting.
    return [
        record.msg
        for record in caplog.records
        if isinstance(record.msg, dict)
        and record.msg.get("event") == "http.request_completed"
    ]


@pytest.mark.parametrize(
    "status",
    [200, 201, 202, 301, 302, 307, 308, 400, 401, 403, 404, 409, 422, 429, 503],
)
def test_receipt_preserves_status_and_contract(boundary, caplog, status):
    # All explicit response statuses receive a single INFO receipt, including handled 503s.
    from starlette.responses import JSONResponse

    @boundary.get("/items/{item_id}")
    async def item(item_id: int):
        return JSONResponse(
            {"id": item_id},
            status_code=status,
            headers={
                "X-Request-ID": "replace-me",
                "WWW-Authenticate": "Bearer",
                "Retry-After": "4",
            },
        )

    response = TestClient(boundary).get(
        "/items/42?probe=private", headers={"X-Request-ID": "untrusted"}
    )
    assert response.status_code == status and response.json() == {"id": 42}
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["retry-after"] == "4"
    [request_id] = response.headers.get_list("x-request-id")
    assert UUID(hex=request_id).version == 4
    [row] = receipts(caplog)
    assert row["correlation_id"] == request_id
    assert row["route"] == "/items/{item_id}" and row["status_code"] == status
    assert row["method"] == "GET" and row["duration_ms"] >= 0
    assert not any(
        record.exc_info or record.levelno >= logging.ERROR for record in caplog.records
    )


def test_marketplace_audit_scope_and_early_denials(caplog, monkeypatch):
    # A synchronous audit write sees the same ID while a rejected origin never reaches it.
    audited = []

    def record(*_args, **_kwargs):
        scope = current_scope()
        assert scope is not None
        audited.append((scope.request_id, get_contextvars()["correlation_id"]))

    monkeypatch.setattr(main, "record_security_event", record)
    client = TestClient(main.app)
    denied = client.get("/api/admin/audit-log")
    blocked = client.post(
        "/api/auth/login", headers={"Origin": "https://private.invalid"}
    )
    mcp = client.get("/mcp", headers={"Origin": "https://private.invalid"})
    assert denied.status_code == 401
    assert blocked.status_code == mcp.status_code == 403
    assert audited == [(denied.headers["x-request-id"], denied.headers["x-request-id"])]
    rows = {row["correlation_id"]: row for row in receipts(caplog)}
    for response in (blocked, mcp):
        assert rows[response.headers["x-request-id"]]["route"] == "early_denial"


def test_concurrent_requests_and_sync_dependencies(boundary, caplog):
    # Force overlap so a context leak would give both responses the same request ID.
    received: list[str] = []
    ready = asyncio.Event()

    def dependency():
        return get_contextvars()["correlation_id"]

    @boundary.get("/parallel")
    async def parallel(inherited=Depends(dependency)):
        received.append(inherited)
        if len(received) == 2:
            ready.set()
        await ready.wait()
        return {"id": get_contextvars()["correlation_id"], "thread": inherited}

    async def scenario():
        async with AsyncClient(
            transport=ASGITransport(app=boundary), base_url="http://test"
        ) as client:
            results = await asyncio.wait_for(
                asyncio.gather(*(client.get("/parallel") for _ in range(2))), timeout=5
            )
        ids = {result.headers["x-request-id"] for result in results}
        assert len(ids) == 2
        for result in results:
            assert result.json() == dict.fromkeys(
                ("id", "thread"), result.headers["x-request-id"]
            )
        assert ids == {row["correlation_id"] for row in receipts(caplog)}
        assert "correlation_id" not in get_contextvars()

    asyncio.run(scenario())


@pytest.mark.parametrize("fail", [False, True])
def test_sse_preserves_response_and_actual_sent_status(boundary, caplog, fail):
    # Once headers are sent, a generator failure cannot turn an SSE receipt into a 500.
    @boundary.get("/events")
    async def events():
        async def stream():
            yield b"data: ready\n\n"
            if fail:
                raise RuntimeError("private-stream-failure")

        return StreamingResponse(stream(), media_type="text/event-stream")

    response = TestClient(boundary, raise_server_exceptions=False).get("/events")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    if not fail:
        assert response.content == b"data: ready\n\n"
    [row] = receipts(caplog)
    assert row["status_code"] == 200
    assert row["outcome"] == ("interrupted" if fail else "success")


@pytest.mark.parametrize("kind", ["disconnect", "cancel", "websocket"])
def test_transport_passthrough_and_context_reset(caplog, kind):
    # Drive ASGI directly so disconnect and cancellation are deterministic.

    async def receive():
        return {"type": "http.disconnect"}

    async def send(_message):
        pytest.fail("No response is sent by this fixture")

    async def app(scope, app_receive, app_send):
        if kind == "websocket":
            assert app_receive is receive and app_send is send
            assert REQUEST_ID not in scope
        elif kind == "cancel":
            raise asyncio.CancelledError
        else:
            assert (await app_receive())["type"] == "http.disconnect"

    async def scenario():
        middleware = RequestLoggingMiddleware(app)
        scope = {
            "type": "websocket" if kind == "websocket" else "http",
            "method": "GET",
        }
        if kind == "cancel":
            with pytest.raises(asyncio.CancelledError):
                await middleware(scope, receive, send)
        else:
            await middleware(scope, receive, send)
        assert "correlation_id" not in get_contextvars()

    asyncio.run(scenario())
    if kind == "websocket":
        assert receipts(caplog) == []
    else:
        [row] = receipts(caplog)
        assert row["outcome"] == "interrupted" and row["status_code"] is None
        assert not any(record.levelno >= logging.ERROR for record in caplog.records)


def test_request_failure_before_logging_is_configured_preserves_original_error():
    # Direct ASGI callers can skip startup and must still receive the original failure.
    result = _run_script(
        """
import structlog
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.core.request_logging import RequestLoggingMiddleware

assert not structlog.is_configured()
app = FastAPI()
app.add_middleware(RequestLoggingMiddleware)
original = RuntimeError("private-startup-free-probe")

@app.get("/probe")
def probe():
    raise original

try:
    TestClient(app).get("/probe")
except RuntimeError as error:
    assert error is original
else:
    raise AssertionError("Original request failure did not propagate")
"""
    )
    assert "private-startup-free-probe" not in result.stdout + result.stderr


@pytest.mark.parametrize("environment", ["PRODUCTION", "DEVELOPMENT"])
def test_rendered_request_errors_and_private_inputs(environment):
    # Verify the real formatter for both logging APIs and the public 500 contract.
    result = _run_script(
        """
import logging
import structlog
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from app.core.logging import configure_logging
from app.core.request_logging import RequestLoggingMiddleware, request_error_response

configure_logging()
app = FastAPI()
app.add_exception_handler(500, request_error_response)
app.add_middleware(RequestLoggingMiddleware)

class Body(BaseModel):
    probe: str

@app.post("/probe/{item_id}")
def probe(item_id: int, body: Body):
    structlog.get_logger("app.probe").info("probe.started")
    logging.getLogger("app.probe").info("event=probe_legacy")
    if item_id == 2:
        try:
            raise ValueError("private-inner")
        except ValueError as exc:
            raise RuntimeError("private-outer") from exc
    return {"ok": True}

client = TestClient(app, raise_server_exceptions=False)
for path, expected in [("/probe/1", 200), ("/probe/wrong", 422), ("/probe/2", 500), ("/private-path", 404)]:
    response = client.post(
        path + "?q=private-query", json={"probe": "private-body"},
        headers={"Authorization": "Bearer private-token", "Cookie": "id=private-cookie"},
    )
    assert response.status_code == expected
    if expected == 500:
        assert response.text == "Internal Server Error"
    print("response_id=" + response.headers["x-request-id"])
""",
        environment=environment,
    )
    assert "private-" not in result.stdout + result.stderr
    assert result.stdout.count("http.request_completed") == 4
    assert result.stdout.count("http.request_failed") == 1
    assert result.stdout.count("exception_chain") == 1
    assert "RuntimeError" in result.stdout and "ValueError" in result.stdout
    for line in result.stdout.splitlines():
        if line.startswith("response_id="):
            assert result.stdout.count(line.removeprefix("response_id=")) >= 2


def test_static_and_mounted_routes_use_fixed_labels(tmp_path, caplog):
    # Mounted routing supplies identities, so neither a static filename nor a protocol URI is needed.
    from starlette.responses import JSONResponse

    from app.core.frontend import ClientBuild

    async def protocol(scope, receive, send):
        await JSONResponse({"protocol": "unchanged"})(scope, receive, send)

    app = FastAPI()
    app.mount("/protocol", protocol)
    app.mount("/", ClientBuild(directory=tmp_path))
    app.add_middleware(RequestLoggingMiddleware, mcp_app=protocol)
    (tmp_path / "script.js").write_text("console.log(1)")
    client = TestClient(app)
    assert client.get("/protocol/endpoint").json() == {"protocol": "unchanged"}
    static = client.get("/script.js")
    assert static.text == "console.log(1)"
    assert static.headers["cache-control"] == "no-cache"
    assert [row["route"] for row in receipts(caplog)] == ["mcp", "static"]


def test_rate_limit_retains_retry_and_cache_headers(caplog, monkeypatch):
    # Reject at the real middleware boundary before audit or route authorization runs.
    from unittest.mock import Mock

    from app.core import rate_limiting

    limiter = Mock()
    limiter.admit.return_value = 7
    monkeypatch.setattr(rate_limiting, "request_throttle", lambda: limiter)
    response = TestClient(main.app).post("/api/auth/login")
    assert response.status_code == 429
    assert response.headers["retry-after"] == "7"
    assert response.headers["cache-control"] == "no-store"
    [row] = receipts(caplog)
    assert row["correlation_id"] == response.headers["x-request-id"]
    assert row["route"] == "early_denial"


@pytest.mark.parametrize(
    ("protocol", "environment", "lifespan"),
    [
        ("h11", "PRODUCTION", "on"),
        ("h11", "DEVELOPMENT", "on"),
        ("h11", "PRODUCTION", "off"),
        ("httptools", "PRODUCTION", "on"),
    ],
)
def test_native_uvicorn_request_acceptance(protocol, environment, lifespan, tmp_path):
    # Exercise the actual exception identity across both supported HTTP protocol implementations.
    import os
    import subprocess
    import sys

    from app.core.database.session import engine
    from tests.conftest import isolated_catalogue

    if engine.url.host not in {"127.0.0.1", "localhost", "::1"} or not (
        engine.url.database or ""
    ).endswith("_test"):
        pytest.skip("native acceptance requires a local PostgreSQL _test database")
    if protocol == "httptools":
        pytest.importorskip("httptools")

    script = """
import asyncio
import json
import logging
import os
import socket
import sys
import httpx
import uvicorn
from sqlalchemy.exc import OperationalError
from unittest.mock import Mock

from tests.core.logging_test_helpers import use_loopback_test_database

use_loopback_test_database()

async def run():
    # A normal Uvicorn config enables access output by default. Marketplace takes over on import.
    config = uvicorn.Config("app.main:app", http=sys.argv[1], lifespan=sys.argv[2], access_log=True)
    config.load()
    from app.main import app
    from app.source_systems.operations_service import _commit
    from starlette.routing import Mount

    @app.get("/logging-probe/{item}")
    async def probe(item: int):
        logging.getLogger("app.logging_probe").info("event=probe_started")
        if item == 2:
            try:
                raise LookupError("private-unrelated")
            except LookupError:
                logging.getLogger("uvicorn.error").exception("Unrelated protocol diagnostic")
            raise RuntimeError("private-runtime")
        if item == 3:
            db = Mock()
            db.commit.side_effect = OperationalError("SELECT private-sql", {"input": "private-bind"}, ValueError("private-driver"))
            try:
                _commit(db)
            finally:
                db.rollback.assert_called_once()
        return {"ok": True}

    # A local build may register a catch-all before the controlled fixture route.
    fixture = app.routes.pop()
    position = next(i for i, route in enumerate(app.routes) if isinstance(route, Mount) and route.name == "api")
    app.routes.insert(position, fixture)
    server = uvicorn.Server(config)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        await task
                        raise AssertionError("Server did not start")
                    await asyncio.sleep(.01)
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
                for method, uri, status in [
                    ("GET", "/api/health", 200),
                    ("GET", "/logging-probe/1", 200),
                    ("GET", "/logging-probe/nope", 422),
                    ("POST", "/api/auth/login", 403),
                    ("GET", "/logging-probe/2", 500),
                    ("GET", "/logging-probe/3", 503),
                ]:
                    response = await client.request(method, uri + "?test=private-query",
                                                    headers={"Origin": "https://private-web.invalid"})
                    assert response.status_code == status, response.status_code
                    if status == 500:
                        assert response.text == "Internal Server Error"
                    if status == 503:
                        assert response.json() == {"detail": "Source operation could not be saved"}
                    print("response_id=" + response.headers["x-request-id"])
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=10)

asyncio.run(run())
"""
    # Keep captures in pytest's configured artifact directory rather than in application packages.
    with isolated_catalogue("_http_logging_test") as (isolated, _):
        result = subprocess.run(
            [sys.executable, "-c", script, protocol, lifespan],
            env={
                **os.environ,
                "PGOPTIONS": str(isolated.url.query["options"]),
                "ENV": environment,
                **production_tls_environment(),
                "SESSION_COOKIE_SECURE": "true",
                "MCP_ALLOWED_HOSTS": '["127.0.0.1"]',
                "MCP_ALLOWED_ORIGINS": '["http://127.0.0.1"]',
                "SYNC_WORKER_AUTOSTART": "false",
                "AI_MAPPING_WORKER_AUTOSTART": "false",
                "EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP": "false",
                "EMBEDDING_MODEL_LOAD_ON_STARTUP": "false",
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=45,
        )
    (tmp_path / f"{protocol}.stdout.log").write_text(result.stdout)
    (tmp_path / f"{protocol}.stderr.log").write_text(result.stderr)
    assert result.returncode == 0, result.stderr
    output = result.stdout
    assert "private-" not in output + result.stderr
    assert "server.started" in output and "server.stopped" in output
    assert ("server.startup_completed" in output) == (lifespan == "on")
    assert ("server.shutdown_completed" in output) == (lifespan == "on")
    assert output.count("http.request_completed") == 6
    assert output.count("http.request_failed") == 1
    assert output.count("source_operation_save_failed") == 1
    assert output.count("exception_chain") == 3
    assert all(
        name in output for name in ("LookupError", "OperationalError", "RuntimeError")
    )
    assert "server.asgi_failed" not in output and "server.access" not in output
    ids = [
        line.removeprefix("response_id=")
        for line in output.splitlines()
        if line.startswith("response_id=")
    ]
    assert len(set(ids)) == 6
    assert all(output.count(request_id) >= 2 for request_id in ids)
    if environment == "PRODUCTION":
        rows = [
            json.loads(line) for line in output.splitlines() if line.startswith("{")
        ]
        # Later requests can finish while previous responses are unwinding middleware.
        by_id = {
            row["correlation_id"]: row
            for row in rows
            if row["event"] == "http.request_completed"
        }
        assert set(by_id) == set(ids)
        completed = [by_id[request_id] for request_id in ids]
        assert [row["status_code"] for row in completed] == [
            200,
            200,
            422,
            403,
            500,
            503,
        ]
        assert [row["route"] for row in completed] == [
            "/health",
            "/logging-probe/{item}",
            "/logging-probe/{item}",
            "early_denial",
            "/logging-probe/{item}",
            "/logging-probe/{item}",
        ]
        assert (
            next(row for row in rows if row["event"] == "http.request_failed")[
                "correlation_id"
            ]
            == ids[4]
        )
        assert (
            next(row for row in rows if row["event"] == "source_operation_save_failed")[
                "correlation_id"
            ]
            == ids[5]
        )
