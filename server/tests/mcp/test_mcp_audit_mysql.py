"""Actual MCP and frontend calls persist caller snapshots in isolated PostgreSQL."""

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select

from app.agent import tools
from app.core.database.session import engine
from app.core.security import create_session_token
from app.external_agents.model import AgentInvocation
from app.mcp import service
from app.mcp.schemas import SearchAssetsInput
from app.semantic_index.retrieval.schemas import RetrievalContext

# Bind the asset catalogue locally so unrelated suites cannot replace its caller fixture.
from tests.mcp.test_asset_search_mysql import world as world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL test database",
)


def test_browser_and_native_mcp_usage_is_logged(world):
    # Both entry points capture verified profile values and preserve records after profile changes.
    actor, db = world.actor, world.db
    email, username = actor.email, actor.username
    cookie = create_session_token(actor.id, session_version=actor.session_version)
    correlation = str(uuid4())
    try:
        service.run_authenticated(
            cookie,
            lambda session, caller: service.search_assets(
                SearchAssetsInput(source_system_id=world.sources[0].id, limit=1),
                session,
                caller,
            ),
            tool_name="data_asset_search",
            correlation_id=correlation,
        )
        tools.asset_search(
            SearchAssetsInput(source_system_id=world.sources[0].id, limit=1),
            RetrievalContext(principal_id=actor.id),
        )
        with pytest.raises(HTTPException):
            service.run_authenticated(
                cookie,
                lambda *_: (_ for _ in ()).throw(HTTPException(403, "Denied")),
                tool_name="data_asset_get_lineage",
                correlation_id=correlation,
            )
        logs = list(
            db.scalars(
                select(AgentInvocation)
                .where(AgentInvocation.username == username)
                .order_by(AgentInvocation.id)
            )
        )
        assert [log.tool_name for log in logs] == [
            "data_asset_search",
            "data_asset_search",
            "data_asset_get_lineage",
        ]
        assert [log.status_code for log in logs] == [200, 200, 403]
        assert all(
            log.caller_kind == "user"
            and log.email == email
            and log.agent_id is None
            and log.created_at
            for log in logs
        )
        actor.email = "changed@example.test"
        db.commit()
        assert all(log.email == email for log in logs)
    finally:
        db.rollback()
        actor.email = email
        db.execute(delete(AgentInvocation).where(AgentInvocation.username == username))
        db.commit()


def test_failed_operation_does_not_commit_pending_user_changes(world):
    # A durable failure receipt must never persist unrelated writes left by the failed operation.
    from app.users.model import User

    actor, db = world.actor, world.db
    pending_name = f"uncommitted-{uuid4().hex}"
    cookie = create_session_token(actor.id, session_version=actor.session_version)
    correlation = str(uuid4())

    def fail(session, _caller):
        # Simulate a business operation that fails after changing its own transaction.
        session.add(
            User(username=pending_name, email="pending@example.test", password="unused")
        )
        session.flush()
        raise RuntimeError("Failed operation")

    try:
        with pytest.raises(RuntimeError, match="Failed operation"):
            service.run_authenticated(
                cookie, fail, tool_name="data_product_get", correlation_id=correlation
            )
        assert db.scalar(select(User).where(User.username == pending_name)) is None
        receipt = db.scalar(
            select(AgentInvocation).where(AgentInvocation.correlation_id == correlation)
        )
        assert (
            receipt is not None
            and receipt.outcome == "failed"
            and receipt.status_code == 500
        )
    finally:
        db.rollback()
        db.execute(
            delete(AgentInvocation).where(AgentInvocation.correlation_id == correlation)
        )
        db.commit()
