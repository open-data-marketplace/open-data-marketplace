"""Browse actual shared MCP receipts using an isolated, migrated MySQL database."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.database.session import SessionLocal, engine
from app.external_agents.model import AgentInvocation
from app.mcp.log_query import list_mcp_invocations
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL database ending in _test",
)


@pytest.fixture
def history():
    # Roll back the whole fixture to avoid resetting or permanently appending retained receipts.
    with SessionLocal() as db:
        key = uuid4().hex
        records = [
            AgentInvocation(
                created_at=datetime(2026, 10, 22, 10, 30),
                caller_kind="user",
                username=f"alex_%_{key}",
                email=f"alex+{key}@example.test",
                tool_name="data_management_search",
                correlation_id=key,
                outcome=["succeeded", "denied", "failed"][index % 3],
                status_code=[200, 403, 500][index % 3],
                duration_ms=25,
            )
            for index in range(105)
        ]
        records.append(
            AgentInvocation(
                created_at=datetime(2026, 10, 22, 10, 30) + timedelta(seconds=1),
                caller_kind="agent",
                agent_id=2147483000,
                agent_name=f"Harvester_%_{key}",
                tool_name="data_product_get",
                action="read",
                correlation_id=key,
                outcome="succeeded",
                status_code=200,
                duration_ms=40,
            )
        )
        db.add_all(records)
        db.flush()
        try:
            yield db, key, User(id=1, role="admin"), records
        finally:
            db.rollback()


def test_bounded_pages_include_humans_and_deleted_agent_snapshots(history):
    # Historical snapshots require no live actor join; timestamp ties use receipt IDs.
    db, key, actor, records = history
    before = db.scalar(select(func.count()).select_from(AgentInvocation))
    first = list_mcp_invocations(db, actor, actor_search=key)
    second = list_mcp_invocations(db, actor, actor_search=key, offset=100)
    assert first.total == second.total == 106
    assert len(first.items) == 100 and len(second.items) == 6
    assert [item.id for item in first.items + second.items] == [
        row.id for row in reversed(records)
    ]
    assert first.items[0].agent_id == 2147483000
    assert first.items[0].agent_name == f"Harvester_%_{key}"
    assert first.items[0].timestamp.utcoffset() == timedelta(0)
    assert db.scalar(select(func.count()).select_from(AgentInvocation)) == before
    assert "credential" not in first.model_dump_json()


def test_filters_count_before_paging_and_treat_search_text_literally(history):
    # Combined outcome, caller, identity and tool criteria constrain both totals and rows.
    db, key, actor, _records = history
    filtered = list_mcp_invocations(
        db,
        actor,
        actor_search=f"ALEX_%_{key.upper()}",
        caller_kind="user",
        outcome="denied",
        tool_search="DATA_MANAGEMENT_SEARCH",
        limit=10,
    )
    assert filtered.total == 35 and len(filtered.items) == 10
    assert all(
        row.outcome == "denied" and row.caller_kind == "user" for row in filtered.items
    )
    assert (
        list_mcp_invocations(db, actor, actor_search=f"alex+{key}@example.test").total
        == 105
    )
    assert (
        list_mcp_invocations(
            db, actor, actor_search="2147483000", caller_kind="agent"
        ).total
        == 1
    )
    assert (
        list_mcp_invocations(
            db, actor, actor_search=key, tool_search="data_product%get"
        ).total
        == 0
    )
    assert (
        list_mcp_invocations(
            db, actor, actor_search=key, caller_kind="agent", outcome="failed"
        ).total
        == 0
    )
