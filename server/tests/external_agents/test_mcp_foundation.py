"""Registration and catalogue evolution never imply new independent-agent authority."""

import asyncio

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.responses import Response

from app.core.database.session import SessionLocal
from app.domains.model import Domain
from app.external_agents import service
from app.external_agents.catalogue import permission_options, reference
from app.external_agents.model import ExternalAgent, ExternalApplication
from app.external_agents.permissions import READ_TOOLS, SUPPORTED_PERMISSIONS
from app.external_agents.registration_router import (
    archive_registration,
    create_registration,
    issue_registered_credential,
    list_registrations,
    registered_agent,
    update_registration,
)
from app.external_agents.schemas import (
    AgentConfiguration,
    ExternalAgentCredentialCreate,
    ExternalAgentRead,
)
from app.mcp.schemas import SearchDataProductsResponse
from app.mcp.tools import mcp
from app.mcp.tools.data_quality_create_check import QualityCheckRegistration
from app.users.model import User
from tests.external_agents.test_external_agent_tokens_mysql import (
    agent_domain as agent_domain,
)


def test_full_catalogue_fits_configuration_but_defaults_stay_empty():
    # Enlarging the catalogue limit changes input capacity, never the default selected authority.
    for role in ("reader", "steward", "lead_data_steward"):
        assert (
            AgentConfiguration(
                name="Agent", description="Review", domain_id=1, domain_role=role
            ).permissions
            == []
        )
    assert len(
        AgentConfiguration(
            name="Agent",
            description="Review",
            domain_id=1,
            permissions=list(SUPPORTED_PERMISSIONS),
        ).permissions
    ) == len(SUPPORTED_PERMISSIONS)
    assert len(READ_TOOLS) > 30
    with pytest.raises(ValidationError):
        AgentConfiguration(
            name="Agent",
            description="Review",
            domain_id=1,
            permissions=["future_grant"],
        )


def test_registry_schemas_and_access_facts_supply_the_reference():
    # Reference fields retain the real registered signatures and exact prerequisite grants.
    registry = asyncio.run(mcp.get_tools())
    document = reference(registry)
    assert {tool.name for tool in document.tools} == set(registry)
    for tool in document.tools:
        assert tool.input_schema == registry[tool.name].parameters
        assert tool.output_schema == registry[tool.name].output_schema
    permissions = {
        permission.name: permission
        for group in document.groups
        for permission in group.permissions
    }
    assert {name for name, row in permissions.items() if row.available} == set(
        SUPPORTED_PERMISSIONS
    )
    draft = permissions["data_product_create_publication_draft"]
    assert set(draft.required_permissions) == {
        draft.name,
        "data_product_publish",
        "data_product_publish.nominate_owner",
    }
    assert permissions["data_product_publish"].action == "publish"
    assert permissions["data_quality.ingest"].action == "publish"
    assert permissions["data_quality.ingest"].transport == "http"
    assert (
        permissions["data_product_publish.nominate_owner"].label
        == "Nominate publication owner"
    )
    assert permissions["data_asset_get"].scope == "all_domains"
    assert permissions["data_asset_get_lineage"].scope == "assigned_domain"
    assert next(
        tool for tool in document.tools if tool.name == "data_issue_get"
    ).supported_callers == ["human"]
    # A missing adapter remains documented and denied, including the creation-label compatibility case.
    missing = {row.name: row for row in permission_options({})}
    assert missing["use_case_create"].available is False


def test_reference_publishes_valid_response_examples():
    # Worked examples are attached to the real output contracts and use their field names.
    document = reference(asyncio.run(mcp.get_tools()))
    tools = {tool.name: tool for tool in document.tools}
    for name, response in (
        ("data_product_search", SearchDataProductsResponse),
        ("data_quality_create_check", QualityCheckRegistration),
    ):
        output = tools[name].output_schema
        assert output is not None
        examples = output.get("examples")
        assert isinstance(examples, list) and examples
        for example in examples:
            assert response.model_validate(example).model_dump(mode="json") == example


def admin(db: Session, domain_id: int) -> User:
    # Reuse the fixture's real accountable administrator rather than fabricating issuer authority.
    return db.get_one(User, db.get_one(Domain, domain_id).functional_owner_id)


def test_registration_credentials_and_legacy_grants_share_one_identity(agent_domain):
    # A token-free registration has no ability to invoke tools; issuance is a separate transaction.
    with SessionLocal() as db:
        actor = admin(db, agent_domain)
        original = AgentConfiguration(
            name="Stable integration",
            description="Metadata",
            domain_id=agent_domain,
            permissions=["data_asset_get"],
        )
        saved = create_registration(original, db, actor, Response())
        identity = saved.id
        assert ExternalAgentRead.model_validate(saved).tokens == []
        token = issue_registered_credential(
            identity, ExternalAgentCredentialCreate(), db, actor, Response()
        )
        principal = service.authenticate_token(db, f"Bearer {token.token}")
        assert principal.agent_id == identity
        assert principal.permissions == frozenset({"data_asset_get"})
        changed = original.model_copy(
            update={
                "name": "Renamed integration",
                "permissions": ["data_product_create_publication_draft"],
                "domain_role": "lead_data_steward",
            }
        )
        updated = update_registration(identity, changed, db, actor, Response())
        assert updated.permissions == ["data_product_create_publication_draft"]
        assert updated.tokens[0].name == "Renamed integration"
        db.expire_all()
        assert service.authenticate_token(
            db, f"Bearer {token.token}"
        ).permissions == frozenset(updated.permissions)
        assert any(
            row.id == identity for row in list_registrations(db, actor, Response())
        )
        archive_registration(identity, db, actor)
        db.expire_all()
        with pytest.raises(HTTPException):
            service.authenticate_token(db, f"Bearer {token.token}")
        assert db.get_one(ExternalAgent, identity).permissions == [
            "data_product_create_publication_draft"
        ]


def test_registration_never_accepts_an_application_identity_or_non_admin(agent_domain):
    # Shared credential storage does not make applications and agents interchangeable.
    with SessionLocal() as db:
        actor = admin(db, agent_domain)
        application = ExternalApplication(
            name="Application",
            description="HTTP only",
            domain_id=agent_domain,
            permissions=[],
            enabled=True,
            created_by_id=actor.id,
        )
        db.add(application)
        db.commit()
        try:
            with pytest.raises(HTTPException) as error:
                registered_agent(db, actor, application.id)
            assert error.value.status_code == 404
            with pytest.raises(HTTPException) as error:
                list_registrations(db, User(id=9, role="guest"), Response())
            assert error.value.status_code == 403
        finally:
            db.delete(application)
            db.commit()


def test_registration_http_contract_and_public_reference(agent_domain):
    # Real HTTP serialization must hide secrets in inventory and retain the same credential identity.
    from fastapi.testclient import TestClient

    from app.core.dependencies import get_current_user
    from app.main import app

    previous = app.dependency_overrides.copy()
    with SessionLocal() as db:
        actor = admin(db, agent_domain)
        app.dependency_overrides[get_current_user] = lambda: actor
        try:
            client = TestClient(app)
            payload = {
                "name": "Registered over HTTP",
                "description": "Explicit configuration",
                "domain_id": agent_domain,
                "permissions": ["data_asset_get"],
            }
            created = client.post("/admin/external-agents", json=payload)
            assert created.status_code == 201
            assert created.headers["cache-control"] == "no-store"
            identity = created.json()["id"]
            assert created.json()["tokens"] == []
            issued = client.post(f"/admin/external-agents/{identity}/tokens", json={})
            assert issued.status_code == 201
            assert issued.headers["cache-control"] == "no-store"
            credential = issued.json()
            assert credential["agent_id"] == identity
            inventory = client.get("/admin/external-agents")
            assert inventory.status_code == 200
            assert credential["token"] not in inventory.text
            assert "token_hash" not in inventory.text
            # Existing credential endpoints remain usable for the new registration flow.
            assert (
                client.delete(
                    f"/admin/external-agent-tokens/{credential['id']}"
                ).status_code
                == 204
            )
            assert (
                client.put(
                    f"/admin/external-agents/{identity}",
                    json={**payload, "permissions": []},
                ).json()["permissions"]
                == []
            )
            assert (
                client.delete(f"/admin/external-agents/{identity}").status_code == 204
            )
            assert (
                client.post(
                    f"/admin/external-agents/{identity}/tokens", json={}
                ).status_code
                == 404
            )
            app.dependency_overrides[get_current_user] = lambda: User(
                id=9, role="guest"
            )
            assert client.get("/admin/external-agents").status_code == 403
            # Documentation requires no browser session and cannot execute any tool.
            app.dependency_overrides.pop(get_current_user)
            document = client.get("/developer/mcp-reference")
            assert document.status_code == 200
            assert document.json()["endpoint"] == "/mcp/"
            assert len(document.json()["tools"]) == len(asyncio.run(mcp.get_tools()))
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous)
