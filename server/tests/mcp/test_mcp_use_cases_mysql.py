"""Authenticated Use Case writes persist human ownership and independent-agent audit on MySQL."""

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select

from app.audit.model import AuditRecord
from app.core.database.session import engine
from app.external_agents import service as credentials
from app.external_agents.model import AgentInvocation
from app.external_agents.schemas import AgentConfiguration
from app.mcp import service
from app.use_cases.model import UseCase
from app.use_cases.schemas import UseCaseWrite
from tests.agent.test_agent_authority_mysql import identity as identity
from tests.mcp.test_asset_search_mysql import world as world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL test database",
)


@pytest.mark.parametrize("role", ["steward", "lead_data_steward"])
def test_authenticated_agent_creation_persists_and_audits(world, identity, role):
    # The real authentication boundary, scoped session and creation transaction work together.
    token, secret, config = identity
    credentials.configure_agent(
        world.db,
        world.actor,
        token.id,
        AgentConfiguration(
            **config.model_dump(exclude={"expires_at", "domain_role", "permissions"}),
            domain_role=role,
            permissions=["use_case_create"],
        ),
    )
    data = UseCaseWrite(
        name=f"Use case {world.product_name}",
        description="Detect customer needs.",
        business_objective="Improve retention.",
        type="offensive",
        domain_id=world.products[0].domain_id,
        use_case_owner_id=world.other.id,
    )
    try:
        saved = service.run_authenticated(
            None,
            lambda db, actor: service.create_use_case(data, db, actor),
            f"Bearer {secret}",
            tool_name="use_case_create",
            correlation_id="use-case-creation-test",
        )
        # Start a new MySQL read snapshot after the independent MCP session commits.
        world.db.rollback()
        record = world.db.get(UseCase, saved.id)
        assert record is not None and record.use_case_owner_id == world.other.id
        assert record.name == data.name and record.status == "proposed"
        assert record.created_at is not None and record.updated_at is not None
        audit = world.db.scalar(
            select(AuditRecord).where(
                AuditRecord.object_type == "use_case",
                AuditRecord.object_id == str(saved.id),
                AuditRecord.operation == "create",
            )
        )
        assert audit is not None and audit.actor_kind == "agent"
        assert audit.agent_id == token.agent_id and audit.user_id is None
        receipt = world.db.scalar(
            select(AgentInvocation).where(
                AgentInvocation.agent_id == token.agent_id,
                AgentInvocation.tool_name == "use_case_create",
            )
        )
        assert receipt is not None and receipt.status_code == 200
        # Stewardship cannot cross into the other assigned product's domain, even with a valid grant.
        with pytest.raises(HTTPException) as denied:
            service.run_authenticated(
                None,
                lambda db, actor: service.create_use_case(
                    data.model_copy(update={"domain_id": world.products[1].domain_id}),
                    db,
                    actor,
                ),
                f"Bearer {secret}",
                tool_name="use_case_create",
            )
        assert denied.value.status_code == 403
    finally:
        # Clean only this fixture's new Use Case, including a write committed before a response failure.
        world.db.rollback()
        world.db.execute(
            delete(UseCase).where(
                UseCase.name == data.name, UseCase.domain_id == data.domain_id
            )
        )
        world.db.commit()
