"""Filter and paginate actual append-only change receipts on isolated PostgreSQL."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.audit.model import AuditRecord
from app.audit.query import list_audit_records
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.external_agents.model import ExternalAgent
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL database ending in _test",
)


@pytest.fixture
def history():
    # Rollback restores prior history and removes this scenario's accounts and receipts together.
    with SessionLocal() as db:
        db.connection().execute(AuditRecord.__table__.delete())
        # Numeric identity searches must not accidentally match digits in random profile labels.
        key = uuid4().hex.translate(str.maketrans("0123456789", "ghijklmnop"))
        alice = User(
            username=f"audit_alice_%_{key}",
            email=f"alice+{key}@example.test",
            password="private",
            role="admin",
        )
        bob = User(
            username=f"auditXaliceXotherX{key}",
            email=f"bob+{key}@example.test",
            password="private",
            role="guest",
        )
        db.add_all([alice, bob])
        db.flush()
        agent = ExternalAgent(
            name=f"Harvester {key}",
            description="Private configuration",
            created_by_id=alice.id,
            domain_role="reader",
            enabled=True,
            permissions=[],
        )
        db.add(agent)
        db.flush()
        stamp = datetime(2026, 10, 22, 10, 30)
        records = [
            AuditRecord(
                timestamp=stamp,
                actor_kind="user",
                user_id=alice.id,
                operation=["create", "update", "delete"][number % 3],
                object_type="domain",
                object_id=str(number),
                description="Changed field names only",
            )
            for number in range(105)
        ]
        records.extend(
            [
                AuditRecord(
                    timestamp=stamp + timedelta(seconds=1),
                    actor_kind="user",
                    user_id=bob.id,
                    operation="create",
                    object_type="use_case",
                    object_id="2",
                    description="create use_case [2]",
                ),
                AuditRecord(
                    timestamp=stamp + timedelta(seconds=2),
                    actor_kind="agent",
                    agent_id=agent.id,
                    operation="update",
                    object_type="data_product",
                    object_id="3",
                    description="update data_product [3]",
                ),
            ]
        )
        db.add_all(records)
        db.flush()
        try:
            yield db, key, alice, bob, agent, records
        finally:
            db.rollback()


def test_newest_first_bounded_pages_and_timestamp_ties(history):
    # More than 100 matches must be paged in SQL, with deterministic ordering on equal instants.
    db, key, alice, _bob, _agent, records = history
    first = list_audit_records(db, alice, actor_search=key)
    second = list_audit_records(db, alice, actor_search=key, offset=100)
    assert first.total == second.total == 107
    assert len(first.items) == 100 and len(second.items) == 7
    expected = sorted(records, key=lambda row: (row.timestamp, row.id), reverse=True)
    assert [row.id for row in first.items + second.items] == [
        row.id for row in expected
    ]
    assert len({row.id for row in first.items + second.items}) == 107
    assert first.items[0].actor_kind == "agent"
    assert first.items[0].agent_name is not None
    assert first.items[1].username is not None
    assert first.items[0].timestamp.utcoffset() == timedelta(0)


def test_filters_apply_before_totals_and_escape_search_wildcards(history):
    # User, email and independent agent searches combine with actor/action filters on the whole history.
    db, key, alice, _bob, agent, _records = history
    filtered = list_audit_records(
        db, alice, actor_search=key, actor_kind="user", operation="delete", limit=5
    )
    assert filtered.total == 35 and len(filtered.items) == 5
    assert all(
        row.actor_kind == "user" and row.operation == "delete" for row in filtered.items
    )
    assert (
        list_audit_records(db, alice, actor_search=alice.username.upper()).total == 105
    )
    assert (
        list_audit_records(db, alice, actor_search=f"alice+{key}@example.test").total
        == 105
    )
    assert (
        list_audit_records(db, alice, actor_search=f"audit_alice_%_{key}").total == 105
    )
    assert (
        list_audit_records(db, alice, actor_search=agent.name, actor_kind="agent").total
        == 1
    )
    assert (
        list_audit_records(
            db, alice, actor_search=key, actor_kind="agent", operation="delete"
        ).total
        == 0
    )
    payload = filtered.model_dump_json()
    assert "private" not in payload.lower() and "token_hash" not in payload


def test_deleted_actors_remain_visible_and_reads_do_not_append_receipts(history):
    # Identity labels disappear with profiles, while immutable IDs and change receipts remain readable.
    db, key, alice, bob, agent, _records = history
    agent_id, bob_id = agent.id, bob.id
    db.delete(agent)
    db.delete(bob)
    db.flush()
    # The deletions are themselves audited; only the reads below must add nothing.
    before = db.scalar(select(func.count()).select_from(AuditRecord))
    retained = list_audit_records(
        db, alice, actor_search=str(agent_id), actor_kind="agent"
    )
    assert retained.total == 1
    assert (
        retained.items[0].agent_id == agent_id and retained.items[0].agent_name is None
    )
    retained_user = list_audit_records(
        db, alice, actor_search=str(bob_id), actor_kind="user"
    )
    assert retained_user.total == 1
    assert (
        retained_user.items[0].username is None and retained_user.items[0].email is None
    )
    assert db.scalar(select(func.count()).select_from(AuditRecord)) == before
    assert list_audit_records(db, alice, actor_search=key).total == 105
