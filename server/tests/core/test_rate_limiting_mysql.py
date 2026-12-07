"""Real cookie authentication must retain its user budget when ignored headers change."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core import rate_limiting as rate
from app.core.database.session import SessionLocal, engine
from app.core.security import create_session_token
from app.main import app
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database at Alembic head",
)


@pytest.mark.parametrize(
    "headers",
    [
        (None, None, None),
        ("Bearer ignored-1", "Bearer ignored-2", "Bearer ignored-3"),
        (None, "Bearer ignored", None),
    ],
)
def test_generation_user_budget_cannot_be_reset_by_ignored_headers(
    monkeypatch, headers
):
    # Use actual session verification and nonexistent conversations to avoid provider work or stored messages.
    with SessionLocal() as db:
        actor = User(
            username=f"rate-{uuid4().hex}", password="unused", email="rate@example.test"
        )
        db.add(actor)
        db.commit()
        identifier = actor.id
        cookie = create_session_token(identifier, session_version=actor.session_version)
    limiter = rate.RequestThrottle(
        rate.RateLimitSettings(
            expensive_requests_per_minute=2, global_requests_per_minute=100
        )
    )
    monkeypatch.setattr(rate, "request_throttle", lambda: limiter)
    statuses = []
    try:
        for number, authorization in enumerate(headers):
            client = TestClient(app, client=(f"network-{number}", 1234))
            client.cookies.set("marketplace_session", cookie)
            request_headers = {"X-Marketplace-CSRF": "1"}
            if authorization is not None:
                request_headers["Authorization"] = authorization
            try:
                prefix = "" if number % 2 == 0 else "/api"
                response = client.post(
                    f"{prefix}/agent/conversations/{uuid4()}/messages",
                    headers=request_headers,
                    json={"message": "Find data", "request_id": str(uuid4())},
                )
                statuses.append(response.status_code)
            finally:
                client.close()
        assert statuses == [404, 404, 429]
        assert not any(":token:" in key for key in limiter.buckets)
    finally:
        # Remove only the new account; this read-only scenario creates no application content.
        with SessionLocal() as db, db.begin():
            db.execute(delete(User).where(User.id == identifier))
