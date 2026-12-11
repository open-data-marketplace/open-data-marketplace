"""Request admission bounds memory before ordinary JSON authentication runs."""

import asyncio

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse

from app.core.request_body import RequestBodyLimitMiddleware


def guarded():
    # Use small budgets to exercise refusal without generating oversized test traffic.
    app = FastAPI()
    app.add_middleware(RequestBodyLimitMiddleware, max_body_bytes=64, max_concurrent=1)

    @app.post("/protected")
    async def protected(request: Request):
        # A normal route consumes the body through the same stream FastAPI uses for JSON.
        await request.body()
        return {"ok": True}

    return TestClient(app)


def test_known_oversize_is_rejected_before_body_read():
    # Declared over-limit input must be refused even when the caller provides no payload bytes.
    response = guarded().post("/protected", headers={"Content-Length": "65"})
    assert response.status_code == 413


def test_chunked_body_is_counted_and_capacity_recovers():
    # Missing Content-Length does not bypass the limit or permanently consume capacity.
    client = guarded()
    response = client.post("/protected", content=iter([b"x" * 40, b"y" * 40]))
    assert response.status_code == 413
    assert client.post("/protected", json={"small": True}).status_code == 200


def test_concurrent_body_is_rejected_and_body_free_reads_continue():
    # One admitted writer cannot force other writers to buffer while ordinary navigation remains available.
    async def scenario():
        entered, finish = asyncio.Event(), asyncio.Event()
        responses = []

        async def application(scope, receive, send):
            # Hold one write at its application boundary to prove the shared admission count.
            if scope["method"] == "POST":
                await receive()
                entered.set()
                await finish.wait()
            await JSONResponse({"ok": True})(scope, receive, send)

        async def receive():
            # No real network or large payload is needed to exercise aggregate admission.
            return {"type": "http.request", "body": b"x" * 64, "more_body": False}

        async def send(message):
            # Observe public status codes rather than internal counters.
            if message["type"] == "http.response.start":
                responses.append(message["status"])

        app = RequestBodyLimitMiddleware(
            application, max_body_bytes=64, max_concurrent=1
        )
        scope = {"type": "http", "method": "POST", "headers": []}
        task = asyncio.create_task(app(scope, receive, send))
        await entered.wait()
        await app(scope, receive, send)
        await app({**scope, "method": "GET"}, receive, send)
        finish.set()
        await task
        assert responses == [429, 200, 200]

    asyncio.run(scenario())


def test_assembled_application_rejects_chunked_oversize_before_authentication():
    # The complete middleware stack must preserve a deliberate 413 even before a protected JSON route authenticates.
    from app.main import app

    client = TestClient(RequestBodyLimitMiddleware(app, max_body_bytes=64))
    response = client.put(
        "/users/1",
        content=iter([b" " * 40, b" " * 40]),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413


def test_unrelated_application_failure_is_preserved_and_capacity_recovers():
    # Body admission must not hide application bugs or strand a slot after a failed request.
    calls = []

    async def application(scope, receive, send):
        # Fail one ordinary request, then let the next valid request demonstrate recovery.
        calls.append(True)
        if len(calls) == 1:
            raise RuntimeError("application failure")
        await JSONResponse({"ok": True})(scope, receive, send)

    client = TestClient(RequestBodyLimitMiddleware(application, max_concurrent=1))
    with pytest.raises(RuntimeError, match="application failure"):
        client.post("/protected", json={})
    assert client.post("/protected", json={}).status_code == 200
