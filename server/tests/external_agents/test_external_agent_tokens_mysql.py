"""Exercise the credential lifecycle and MCP actions against isolated PostgreSQL."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, inspect, select

from app.authorization.principal import AgentPrincipal, Principal
from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.external_agents import service
from app.external_agents.model import ExternalAgent, ExternalAgentToken
from app.external_agents.schemas import ExternalAgentTokenCreate, ExternalAgentTokenRead
from app.mcp import service as mcp_service
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL database ending in _test",
)


def principal_identity(principal: Principal) -> int:
    # Agent credentials must never turn into a human requester identity.
    assert isinstance(principal, AgentPrincipal)
    return principal.agent_id


@pytest.fixture
def agent_domain():
    # Each lifecycle test owns its domain and identity records without resetting another catalogue.
    with SessionLocal() as db:
        owner = User(
            username=f"agent-domain-{uuid4().hex}",
            password="unused",
            email="owner@example.test",
            role="admin",
        )
        db.add(owner)
        db.flush()
        domain = Domain(
            name=f"Agent domain {uuid4().hex}",
            description="Agent scope tests",
            functional_owner_id=owner.id,
        )
        db.add(domain)
        db.commit()
        try:
            yield domain.id
        finally:
            db.rollback()
            ids = list(
                db.scalars(
                    select(ExternalAgent.id).where(ExternalAgent.domain_id == domain.id)
                )
            )
            db.execute(
                delete(ExternalAgentToken).where(ExternalAgentToken.agent_id.in_(ids))
            )
            db.execute(delete(ExternalAgent).where(ExternalAgent.id.in_(ids)))
            db.delete(domain)
            db.flush()
            db.delete(owner)
            db.commit()


def test_agent_lifecycle_and_governed_write(agent_domain):
    # Credentials resolve an independently scoped principal and cannot inherit administrator writes.
    with SessionLocal() as db:
        actor = User(
            username=f"agent-{uuid4().hex}",
            email="agent@example.test",
            password="unused",
            role="admin",
        )
        db.add(actor)
        db.commit()
        try:
            record, token = service.create_token(
                db,
                actor,
                ExternalAgentTokenCreate(
                    name="Catalogue agent",
                    description="Read metadata",
                    domain_id=agent_domain,
                ),
            )
            principal = service.authenticate_token(db, f"Bearer {token}")
            assert isinstance(principal, AgentPrincipal)
            assert principal.agent_id == record.agent_id and not principal.permissions
            assert (
                "token_hash"
                not in ExternalAgentTokenRead.model_validate(record).model_dump()
            )
            with pytest.raises(HTTPException) as denied:
                mcp_service.run_authenticated(
                    None,
                    lambda *_: pytest.fail("unauthorized write"),
                    f"Bearer {token}",
                    tool_name="data_product_execute_access_request",
                    action="submit",
                )
            assert denied.value.status_code == 403
            actor.role = "guest"
            db.commit()
            assert (
                service.authenticate_token(db, f"Bearer {token}").agent_id
                == record.agent_id
            )
            actor.role = "admin"
            db.commit()
            service.revoke_token(db, actor, record.id)
            with pytest.raises(HTTPException):
                service.authenticate_token(db, f"Bearer {token}")
        finally:
            db.rollback()
            db.delete(actor)
            db.commit()


def test_migration_columns_align_with_model():
    # Confirm MySQL preserves timestamp ordering, digest uniqueness and issuer cascade.
    schema = inspect(engine)
    columns = schema.get_columns("external_agent_token")
    assert [column["name"] for column in columns][-2:] == ["created_at", "updated_at"]
    assert all(not column["nullable"] for column in columns[-2:])
    assert any(
        constraint["column_names"] == ["token_hash"]
        for constraint in schema.get_unique_constraints("external_agent_token")
    )
    assert any(
        fk["constrained_columns"] == ["created_by_id"]
        and fk.get("options", {}).get("ondelete") == "CASCADE"
        for fk in schema.get_foreign_keys("external_agent_token")
    )


def test_administrator_api_round_trip(agent_domain):
    # The browser receives the secret once, then manages only safe inventory metadata.
    from fastapi.testclient import TestClient

    from app.core.dependencies import get_current_user
    from app.main import app

    previous = app.dependency_overrides.copy()
    with SessionLocal() as db:
        actor = User(
            username=f"api-agent-{uuid4().hex}",
            email="agent@example.test",
            password="unused",
            role="admin",
        )
        db.add(actor)
        db.commit()
        app.dependency_overrides[get_current_user] = lambda: actor
        try:
            client = TestClient(app)
            response = client.post(
                "/admin/external-agent-tokens",
                json={
                    "name": "API agent",
                    "description": "Catalogue discovery",
                    "domain_id": agent_domain,
                },
            )
            assert response.status_code == 201
            assert response.headers["cache-control"] == "no-store"
            created = response.json()
            assert created["token"].startswith("mkt_")
            inventory = client.get("/admin/external-agent-tokens")
            assert inventory.status_code == 200
            assert created["token"] not in inventory.text
            assert "token_hash" not in inventory.text
            assert (
                client.delete(
                    f"/admin/external-agent-tokens/{created['id']}"
                ).status_code
                == 204
            )
            assert (
                client.delete(
                    f"/admin/external-agent-tokens/{created['id']}"
                ).status_code
                == 204
            )
            assert client.delete("/admin/external-agent-tokens/0").status_code == 404
            assert (
                client.post(
                    "/admin/external-agent-tokens",
                    json={
                        "name": "Agent",
                        "description": "Test",
                        "expires_at": "2000-01-01T00:00:00Z",
                    },
                ).status_code
                == 422
            )
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous)
            db.rollback()
            db.delete(actor)
            db.commit()


def test_lifecycle_management_api_and_cleanup(agent_domain):
    # Administrators can manage lifetimes and remove old entries without deleting active access.
    from fastapi.testclient import TestClient

    from app.core.dependencies import get_current_user
    from app.main import app

    previous = app.dependency_overrides.copy()
    with SessionLocal() as db:
        actor = User(
            username=f"lifecycle-{uuid4().hex}",
            email="agent@example.test",
            password="unused",
            role="admin",
        )
        db.add(actor)
        db.commit()
        app.dependency_overrides[get_current_user] = lambda: actor
        try:
            client = TestClient(app)
            path = "/admin/external-agent-tokens"

            def create(name: str):
                # Issue distinct secrets for the lifecycle paths exercised below.
                response = client.post(
                    path,
                    json={
                        "name": name,
                        "description": "Lifecycle test",
                        "domain_id": agent_domain,
                        "permissions": ["data_product_search"],
                    },
                )
                assert response.status_code == 201
                return response.json()

            permanent = create("Permanent survivor")
            temporary = create("Temporary survivor")
            revoked = create("Revoked entry")
            expired = create("Expired entry")
            deleted = create("Active entry to delete")
            future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
            response = client.patch(
                f"{path}/{temporary['id']}", json={"expires_at": future}
            )
            assert response.status_code == 200 and response.json()["expires_at"]
            assert "token_hash" not in response.text and '"token"' not in response.text
            assert (
                client.patch(
                    f"{path}/{temporary['id']}", json={"expires_at": None}
                ).json()["expires_at"]
                is None
            )
            assert (
                client.patch(
                    f"{path}/{temporary['id']}", json={"expires_at": future}
                ).status_code
                == 200
            )
            # Validation prevents accidental past lifetimes, naive dates and missing decisions.
            for invalid in (
                {},
                {"expires_at": "2000-01-01T00:00:00Z"},
                {"expires_at": "2099-01-01T00:00:00"},
            ):
                assert (
                    client.patch(f"{path}/{temporary['id']}", json=invalid).status_code
                    == 422
                )
            first_expiry = client.post(f"{path}/{expired['id']}/expire")
            assert first_expiry.status_code == 200
            assert (
                client.post(f"{path}/{expired['id']}/expire").json()["expires_at"]
                == first_expiry.json()["expires_at"]
            )
            assert client.delete(f"{path}/{revoked['id']}").status_code == 204
            # Expired and revoked credentials cannot be reactivated by changing their lifetime.
            for credential in (expired, revoked):
                assert (
                    client.patch(
                        f"{path}/{credential['id']}", json={"expires_at": None}
                    ).status_code
                    == 409
                )
                with pytest.raises(HTTPException) as denied:
                    mcp_service.run_authenticated(
                        None,
                        lambda _db, principal: principal_identity(principal),
                        f"Bearer {credential['token']}",
                        tool_name="data_product_search",
                    )
                assert denied.value.status_code == 401
            assert client.delete(f"{path}/{deleted['id']}/entry").status_code == 204
            with pytest.raises(HTTPException):
                mcp_service.run_authenticated(
                    None,
                    lambda _db, principal: principal_identity(principal),
                    f"Bearer {deleted['token']}",
                )
            remaining = client.delete(f"{path}/inactive")
            assert (
                remaining.status_code == 200
                and remaining.headers["cache-control"] == "no-store"
            )
            ids = {entry["id"] for entry in remaining.json()}
            assert {permanent["id"], temporary["id"]} <= ids
            assert not ({expired["id"], revoked["id"], deleted["id"]} & ids)
            assert client.delete(f"{path}/inactive").status_code == 200
            for credential in (permanent, temporary):
                assert (
                    mcp_service.run_authenticated(
                        None,
                        lambda _db, principal: principal_identity(principal),
                        f"Bearer {credential['token']}",
                        tool_name="data_product_search",
                    )
                    == credential["agent_id"]
                )
            # Missing entries consistently return 404 for each individual lifecycle action.
            assert (
                client.patch(f"{path}/0", json={"expires_at": None}).status_code == 404
            )
            assert client.post(f"{path}/0/expire").status_code == 404
            assert client.delete(f"{path}/0/entry").status_code == 404
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous)
            db.rollback()
            db.delete(actor)
            db.commit()


def test_saved_current_grants_retain_exact_action_scope(agent_domain):
    # Authenticate stored current grants through the normal credential service without expanding action scope.
    from app.external_agents.permissions import granted_tool_names, require_tool

    with SessionLocal() as db:
        domain = db.get(Domain, agent_domain)
        assert domain is not None
        owner = db.get(User, domain.functional_owner_id)
        assert owner is not None
        record, secret = service.create_token(
            db,
            owner,
            ExternalAgentTokenCreate(
                name="Current naming fixture",
                description="Exact grant authority",
                domain_id=agent_domain,
            ),
        )
        assert record.agent is not None
        permissions = [
            "data_product_search",
            "data_product_execute_access_request.prepare",
        ]
        record.agent.permissions = permissions
        db.commit()
        principal = service.authenticate_token(db, "Bearer " + secret)
        assert granted_tool_names(principal) == {
            "data_product_search",
            "data_product_execute_access_request",
        }
        require_tool(principal, "data_product_search", None)
        require_tool(principal, "data_product_execute_access_request", "prepare")
        with pytest.raises(HTTPException):
            require_tool(principal, "data_product_execute_access_request", "submit")
        db.refresh(record.agent)
        assert record.agent.permissions == permissions
        assert set(ExternalAgentTokenRead.model_validate(record).permissions) == set(
            principal.permissions
        )
