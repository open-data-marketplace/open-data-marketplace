"""Governance checks use real MySQL inheritance, private metadata, counts and HTTP authorization."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.assets import history_service
from app.assets.model import Asset, AssetRelationship
from app.audit.service import set_audit_actor
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.domains.model import Domain
from app.external_agents import service as credentials
from app.external_agents.schemas import AgentConfiguration
from app.glossaries.model import Glossary
from app.mcp.governance_gaps import FindGovernanceGapsInput, find_governance_gaps
from app.mcp.tools import mcp
from app.use_cases.model import UseCase
from tests.asset_history_fixtures import delete_test_assets

# Governance discovery needs this catalogue and its derived fixture, not globally registered worlds.
from tests.mcp.test_asset_search_mysql import world as world
from tests.mcp.test_marketplace_mcp_search_mysql import body
from tests.mcp.test_marketplace_mcp_search_mysql import (
    discovery_world as discovery_world,
)

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL test database",
)


def test_real_governance_gaps_http_counts_filters_and_cross_domain_access(
    discovery_world,
):
    # Empty stored fields in seven metadata types produce exact, deduplicated counts across domains.
    world, key, token, secret, foreign = discovery_world
    db = world.db
    glossary = db.scalar(select(Glossary).where(Glossary.name == f"Private {key}"))
    term = db.scalar(select(BusinessTerm).where(BusinessTerm.name == f"Term {key}"))
    case = db.scalar(select(UseCase).where(UseCase.name == f"Case {key}"))
    domain = db.get(Domain, world.products[0].domain_id)
    # This fixture transition owns its Asset preimages and finalizes before publishing gaps.
    set_audit_actor(db, world.actor)
    history_service.stage_existing_many(
        db,
        [
            history_service.lock_asset(db, asset.id)
            for asset in sorted(world.assets, key=lambda asset: asset.id)
        ],
    )
    domain.description = "\n\t "
    glossary.description = ""
    term.definition = "\t"
    case.description = "  "
    world.products[0].definition = "\n "
    for index, asset in enumerate(world.assets):
        asset.display_name = f"Gap {key} {index}"
    world.assets[2].description = None
    world.assets[3].description = None
    history_service.finalize_history_unit(db)
    db.commit()
    original_updated = world.products[0].updated_at
    with TestClient(mcp.http_app(path="/"), base_url="http://localhost") as client:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {secret}",
        }
        response = client.post(
            "/",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "gap-test", "version": "1"},
                },
            },
        )
        body(response)
        headers["Mcp-Session-Id"] = response.headers["Mcp-Session-Id"]
        client.post(
            "/",
            headers=headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )

        def call(input, *, envelope=False):
            # The HTTP boundary, not a caller-controlled field, selects the global governance policy.
            result = body(
                client.post(
                    "/",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "data_management_list_governance_gaps",
                            "arguments": {"input": input},
                        },
                    },
                )
            )
            return result if envelope else result["result"]

        assert call({"query": key}, envelope=True)["error"]["code"] == -32602
        credentials.configure_agent(
            db,
            world.actor,
            token.id,
            AgentConfiguration(
                name=token.name,
                description=token.description,
                domain_id=token.domain_id,
                permissions=["data_management_list_governance_gaps"],
            ),
        )
        found = call({"query": key, "limit": 50})
        assert not found.get("isError"), found
        report = found["structuredContent"]
        assert report["scope"] == "all_domains" and report["pagination"]["total"] == 9
        assert len(report["items"]) == 9
        by_key = {(item["entity_type"], item["id"]): item for item in report["items"]}
        assert by_key["glossary", glossary.id]["domain_id"] == foreign
        assert {
            gap["code"] for gap in by_key["data_asset", world.assets[3].id]["gaps"]
        } == {"missing_description", "missing_owner"}
        assert [
            gap["code"] for gap in by_key["data_asset", world.assets[2].id]["gaps"]
        ] == ["missing_description"]
        owners = call(
            {
                "query": key,
                "gap_types": ["missing_owner"],
                "entity_types": ["data_asset"],
            }
        )["structuredContent"]
        assert (
            owners["pagination"]["total"] == 1
            and owners["items"][0]["id"] == world.assets[3].id
        )
        assert (
            call(
                {
                    "query": key,
                    "gap_types": ["missing_owner"],
                    "entity_types": ["data_product"],
                }
            )["structuredContent"]["pagination"]["total"]
            == 0
        )
        first = call({"query": key, "limit": 1})["structuredContent"]
        second = call({"query": key, "limit": 1, "offset": 1})["structuredContent"]
        assert first["pagination"]["has_more"] and (
            first["items"][0]["entity_type"],
            first["items"][0]["id"],
        ) != (second["items"][0]["entity_type"], second["items"][0]["id"])
        assert call({"query": key, "offset": 9})["structuredContent"]["items"] == []
        headers.pop("Authorization")
        client.cookies.set(
            SESSION_COOKIE,
            create_session_token(
                world.other.id, session_version=world.other.session_version
            ),
        )
        assert (
            call({"query": key, "limit": 50})["structuredContent"]["pagination"][
                "total"
            ]
            == 9
        )
    db.refresh(world.products[0])
    assert (
        world.products[0].updated_at == original_updated
        and world.products[0].definition == "\n "
    )
    # Remove the ordinary User's receipts before the shared fixture deletes that identity.
    from app.external_agents.model import AgentInvocation

    db.execute(
        delete(AgentInvocation).where(AgentInvocation.username == world.other.username)
    )
    db.commit()


def test_ownerless_cycles_and_conflicts_are_not_mislabeled_as_inherited_owner_gaps(
    discovery_world,
):
    # Ownerless containment cycles terminate, while a nearest-level ownership conflict is not absence.
    world, key, _token, _secret, _foreign = discovery_world
    db = world.db
    assets = [
        Asset(
            asset_type_id=world.assets[0].asset_type_id,
            name=f"Cycle {key} {index}",
            description="Present",
            status="active",
            origin="manual",
        )
        for index in range(2)
    ]
    db.add_all(assets)
    db.flush()
    edges = [
        AssetRelationship(
            source_asset_id=assets[0].id,
            target_asset_id=assets[1].id,
            relationship_type_id=world.contains_id,
        ),
        AssetRelationship(
            source_asset_id=assets[1].id,
            target_asset_id=assets[0].id,
            relationship_type_id=world.contains_id,
        ),
        AssetRelationship(
            source_asset_id=world.assets[1].id,
            target_asset_id=world.assets[2].id,
            relationship_type_id=world.contains_id,
        ),
    ]
    db.add_all(edges)
    db.commit()
    try:
        # Restrict the query for cycle identities to avoid depending on the broader test catalogue size.
        cycles = find_governance_gaps(
            FindGovernanceGapsInput(
                entity_types=["data_asset"], gap_types=["missing_owner"], query=key
            ),
            db,
        )
        assert {item.id for item in cycles.items} == {asset.id for asset in assets}
        conflict = find_governance_gaps(
            FindGovernanceGapsInput(
                entity_types=["data_asset"],
                gap_types=["missing_owner"],
                query=world.assets[2].display_name,
            ),
            db,
        )
        assert world.assets[2].id not in {item.id for item in conflict.items}
    finally:
        db.rollback()
        db.execute(
            delete(AssetRelationship).where(
                AssetRelationship.id.in_([edge.id for edge in edges])
            )
        )
        delete_test_assets(db.connection(), [asset.id for asset in assets])
        db.commit()
