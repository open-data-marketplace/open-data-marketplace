"""Independent security events: refused access is recorded even though nothing commits."""

import pytest
from sqlalchemy import select

from app.audit import security
from app.audit.metrics import reset, snapshot
from app.audit.model import AuditRecord
from app.core.database.session import SessionLocal, engine

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database for durable security receipts",
)


def _latest_security_events(reason: str) -> list[AuditRecord]:
    # Reads from a separate session because the recorder commits on its own.
    with SessionLocal() as db:
        return list(
            db.scalars(
                select(AuditRecord)
                .where(
                    AuditRecord.event_category == "security",
                    AuditRecord.description.like(f"%: {reason}"),
                )
                .order_by(AuditRecord.id.desc())
                .limit(5)
            )
        )


def test_security_event_persists_without_actor_or_secrets() -> None:
    reset()
    security.reset_throttle()
    security.record_security_event(
        "authenticate",
        "invalid_credentials",
        outcome="failure",
        metadata={"route": "/api/login"},
    )
    events = _latest_security_events("invalid_credentials")
    assert events
    event = events[0]
    assert event.actor_kind == "anonymous"
    assert event.actor_id is None
    assert event.outcome == "failure"
    assert "password" not in str(event.event_metadata).lower()
    assert snapshot().get("security_events_recorded", 0) >= 1


def test_security_events_are_throttled() -> None:
    reset()
    security.reset_throttle()
    for _ in range(security.THROTTLE_LIMIT + 5):
        security.record_security_event(
            "authenticate", "not_authenticated", outcome="failure"
        )
    assert snapshot().get("security_events_throttled", 0) >= 5
