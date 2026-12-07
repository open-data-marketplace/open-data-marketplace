"""Asset discovery and grounded lineage use recorded metadata on isolated PostgreSQL 8."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import delete, or_, select, text
from sqlalchemy.orm import Session

from app.agent import service as agent_service
from app.agent import tools as agent_tools
from app.assets import history_service
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.audit.service import set_audit_actor
from app.core.database.session import SessionLocal, engine
from app.data_products.model import DataProduct, DataProductAsset
from app.domains.model import Domain
from app.mcp import service
from app.mcp.schemas import SearchAssetsInput
from app.semantic_index.retrieval.schemas import RetrievalContext
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.agent.test_agent import message, setup_run, state
from tests.agent_fakes import ScriptedModel
from tests.asset_history_fixtures import delete_test_assets

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


@dataclass
class World:
    db: Session
    actor: User
    other: User
    sources: list[SourceSystem]
    products: list[DataProduct]
    assets: list[Asset]
    contains_id: int
    product_name: str


@pytest.fixture
def world():
    # Commit scoped synthetic metadata so native tools and protocol sessions see the same records.
    with SessionLocal() as db:
        key = uuid4().hex
        actor = User(
            username=f"asset-search-{key}",
            firstname="Asset",
            lastname="Owner",
            password="unused",
            email="a@example.test",
        )
        other = User(
            username=f"product-search-{key}",
            firstname="Product",
            lastname="Owner",
            password="unused",
            email="b@example.test",
        )
        db.add_all([actor, other])
        db.flush()
        domain = Domain(
            name=f"search-{key}",
            description="Asset search tests",
            functional_owner_id=actor.id,
        )
        db.add(domain)
        db.flush()
        sources = [
            SourceSystem(
                code=f"search-{key}-{region}",
                name=f"Search source {key} {region}",
                source_type="test",
            )
            for region in ("East", "West")
        ]
        db.add_all(sources)
        product_name = f"Search Product {key}"
        products = [
            DataProduct(
                name=product_name,
                definition=f"Product {index} definition",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=other.id,
                domain_id=domain.id,
                certification_status=False,
            )
            for index in range(2)
        ]
        db.add_all(products)
        db.flush()
        types = dict(
            db.execute(
                select(AssetType.code, AssetType.id).where(
                    AssetType.code.in_(["table", "column", "catalog"])
                )
            ).all()
        )
        relations = dict(
            db.execute(
                select(AssetRelationshipType.code, AssetRelationshipType.id).where(
                    AssetRelationshipType.code.in_(["contains", "data_flow"])
                )
            ).all()
        )
        now = datetime.now(UTC).replace(tzinfo=None)
        assets = [
            Asset(
                asset_type_id=types[code],
                name=name,
                display_name=label,
                description=f"Definition for {label}",
                source_system_id=sources[source_index].id,
                data_owner_id=owner,
                data_owner_since=now if owner else None,
                status="active",
                origin="manual",
                external_qualified_name=f"{key}/{label}",
                metadata_json={"secret": "not-for-model-context"},
            )
            for code, name, label, source_index, owner in [
                ("table", "accounts", "Accounts East", 0, actor.id),
                ("table", "accounts", "Accounts West", 1, other.id),
                ("column", "account_id", "Account identifier", 0, None),
                ("catalog", "literal_%_asset", "Literal wildcard", 0, None),
            ]
        ]
        db.add_all(assets)
        db.flush()
        db.add_all(
            [
                DataProductAsset(
                    data_product_id=products[index].id, asset_id=assets[index].id
                )
                for index in range(2)
            ]
        )
        db.add_all(
            [
                AssetRelationship(
                    source_asset_id=assets[0].id,
                    target_asset_id=assets[2].id,
                    relationship_type_id=relations["contains"],
                ),
                AssetRelationship(
                    source_asset_id=assets[0].id,
                    target_asset_id=assets[1].id,
                    relationship_type_id=relations["data_flow"],
                ),
            ]
        )
        db.commit()
        try:
            yield World(
                db,
                actor,
                other,
                sources,
                products,
                assets,
                relations["contains"],
                product_name,
            )
        finally:
            # Remove only fixture records; other catalogue and integration data remain untouched.
            db.rollback()
            if any(
                product.current_published_version is not None for product in products
            ):
                # Published fixtures require a disposable catalogue, not forbidden history deletion.
                assert (db.get_bind().engine.url.database or "").endswith("_test")
                assert str(db.scalar(text("SELECT current_schema()"))).startswith(
                    "marketplace_fixture_"
                )
            else:
                identifiers = [asset.id for asset in assets]
                db.execute(
                    delete(AssetRelationship).where(
                        or_(
                            AssetRelationship.source_asset_id.in_(identifiers),
                            AssetRelationship.target_asset_id.in_(identifiers),
                        )
                    )
                )
                db.execute(
                    delete(DataProductAsset).where(
                        DataProductAsset.asset_id.in_(identifiers)
                    )
                )
                delete_test_assets(db.connection(), identifiers)
                db.execute(
                    delete(DataProduct).where(
                        DataProduct.id.in_([product.id for product in products])
                    )
                )
                db.execute(
                    delete(SourceSystem).where(
                        SourceSystem.id.in_([source.id for source in sources])
                    )
                )
                db.delete(domain)
                db.flush()
                db.delete(other)
                db.delete(actor)
                db.commit()


def identifiers(response):
    # Compare actual stable Asset identities instead of guessing from display names.
    return {item.id for item in response.items}


@pytest.mark.parametrize(
    "selector",
    [
        "source_system_id",
        "source_system_name",
        "data_product_id",
        "data_product_name",
        "asset_name",
    ],
)
def test_supported_selectors_keep_all_matching_assets(world, selector):
    # Duplicate names stay distinguishable by IDs, product and source context.
    expected = {asset.id for asset in world.assets[:2]}
    value = {
        "source_system_id": world.sources[0].id,
        "source_system_name": world.sources[0].name,
        "data_product_id": world.products[0].id,
        "data_product_name": world.product_name,
        "asset_name": world.assets[0].external_qualified_name,
    }[selector]
    if selector.startswith("source_system"):
        expected = {world.assets[index].id for index in (0, 2, 3)}
    elif selector in {"data_product_id", "asset_name"}:
        expected = {world.assets[0].id}
    result = service.search_assets(
        SearchAssetsInput.model_validate({selector: value}), world.db, world.actor
    )
    assert identifiers(result) == expected
    assert result.pagination.total == len(expected)
    assert result.filters_applied[selector] == value


def test_filters_intersect_pagination_is_stable_and_links_are_direct(world):
    # Product membership never expands to children or overrides another supplied filter.
    result = service.search_assets(
        SearchAssetsInput(data_product_id=world.products[0].id), world.db, world.actor
    )
    assert identifiers(result) == {world.assets[0].id}
    assert not service.search_assets(
        SearchAssetsInput(
            source_system_id=world.sources[1].id, data_product_id=world.products[0].id
        ),
        world.db,
        world.actor,
    ).items
    assert not service.search_assets(
        SearchAssetsInput(
            source_system_id=world.sources[0].id,
            source_system_name=world.sources[1].name,
        ),
        world.db,
        world.actor,
    ).items
    assert not service.search_assets(
        SearchAssetsInput(
            data_product_id=world.products[0].id, data_product_name="nonexistent"
        ),
        world.db,
        world.actor,
    ).items
    pages = [
        service.search_assets(
            SearchAssetsInput(
                data_product_name=world.product_name, limit=1, offset=offset
            ),
            world.db,
            world.actor,
        )
        for offset in (0, 1, 2)
    ]
    assert pages[0].pagination.total == 2 and pages[0].pagination.has_more
    assert identifiers(pages[0]).isdisjoint(identifiers(pages[1]))
    assert not pages[1].pagination.has_more and not pages[2].items
    assert not service.search_assets(
        SearchAssetsInput(source_system_id=2147483647), world.db, world.actor
    ).items


def test_definitions_ownership_and_lineage_levels_are_explicit(world):
    # Technical ownership, product ownership and supported graph levels are different facts.
    result = service.search_assets(
        SearchAssetsInput(source_system_id=world.sources[0].id), world.db, world.actor
    )
    items = {item.id: item for item in result.items}
    table, column, catalog = (items[world.assets[index].id] for index in (0, 2, 3))
    assert table.definition == world.assets[0].description
    assert (
        table.source_system is not None
        and table.source_system.id == world.sources[0].id
    )
    assert (
        table.data_product is not None
        and table.data_product.owner.user_id == world.other.id
    )
    assert (
        table.ownership.effective is not None
        and table.ownership.effective.owner.id == world.actor.id
    )
    assert table.data_owner_id == world.actor.id and table.lineage_levels == [
        "table",
        "column",
    ]
    assert column.data_owner_id is None and column.data_product is None
    assert column.ownership.effective is not None
    assert (
        column.ownership.effective.asset_id == table.id
        and column.lineage_levels == ["column"]
    )
    assert catalog.ownership.effective is None and catalog.ownership.conflicts == []
    assert catalog.lineage_levels == []
    assert table.url.endswith(f"#assets/{table.id}")
    assert "not-for-model-context" not in result.model_dump_json()


def test_literal_wildcards_missing_definitions_and_conflicting_ownership(world):
    # Literal search punctuation and unavailable metadata cannot turn into guessed definitions or owners.
    wildcard = service.search_assets(
        SearchAssetsInput(source_system_id=world.sources[0].id, asset_name="_%"),
        world.db,
        world.actor,
    )
    assert identifiers(wildcard) == {world.assets[3].id}
    set_audit_actor(world.db, world.actor)
    asset = history_service.lock_asset(world.db, world.assets[2].id)
    history_service.stage_existing(world.db, asset)
    asset.description = None
    world.db.add(
        AssetRelationship(
            source_asset_id=world.assets[1].id,
            target_asset_id=world.assets[2].id,
            relationship_type_id=world.contains_id,
        )
    )
    history_service.finalize_history_unit(world.db)
    world.db.commit()
    result = service.search_assets(
        SearchAssetsInput(source_system_id=world.sources[0].id, asset_type="column"),
        world.db,
        world.actor,
    )
    item = result.items[0]
    assert item.definition is None and item.ownership.effective is None
    assert {assignment.owner.id for assignment in item.ownership.conflicts} == {
        world.actor.id,
        world.other.id,
    }


def test_real_agent_searches_source_then_assets_then_recorded_lineage(
    world, monkeypatch
):
    # The SDK follows Source-system evidence to Asset IDs and then recorded lineage.
    async def scenario():
        ctx, turn = state(), message()
        ctx.principal = RetrievalContext(principal_id=world.actor.id)
        writes = setup_run(monkeypatch, ctx, turn)
        monkeypatch.setattr(agent_service, "load_sources", agent_tools.load_sources)
        model = ScriptedModel(
            [
                (
                    "source_system_search",
                    {"input": {"source_system_name": world.sources[0].name}},
                ),
                (
                    "data_asset_search",
                    {
                        "input": {
                            "source_system_id": world.sources[0].id,
                            "asset_type": "table",
                        }
                    },
                ),
                (
                    "data_asset_get_lineage",
                    {
                        "asset_id": world.assets[0].id,
                        "direction": "downstream",
                        "depth": 1,
                        "level": "table",
                    },
                ),
                (
                    "answer",
                    f"Source system {world.sources[0].name} contains Accounts East [source_system:{world.sources[0].id}]. Accounts East contributes to Accounts West [data_asset:{world.assets[0].id}] [data_asset:{world.assets[1].id}].",
                ),
            ]
        )
        events = [
            event async for event in agent_service.stream_message(ctx, turn, model)
        ]
        assert events[-1].type == "message_completed", events
        assert {
            (source.entity_type, source.entity_id) for source in events[-1].sources
        } == {
            ("source_system", world.sources[0].id),
            ("data_asset", world.assets[0].id),
            ("data_asset", world.assets[1].id),
        }
        assert "Definition for Accounts East" in str(model.inputs[2])
        assert "lineage_levels" in str(model.inputs[2]) and "Asset" in str(
            model.inputs[2]
        )
        assert writes[0].status == "completed"

    asyncio.run(scenario())


def test_mcp_http_search_returns_a_real_lineage_root(world):
    # Exercise the protocol, signed session and shared SQL search before following recorded flow.
    import json

    from fastapi.testclient import TestClient

    from app.core.security import create_session_token
    from app.mcp.tools import mcp

    def body(response):
        # Streamable HTTP can carry its JSON-RPC envelope as JSON or an SSE frame.
        assert response.status_code == 200, response.text
        if response.headers.get("content-type", "").startswith("application/json"):
            return response.json()
        return json.loads(
            next(
                line[6:]
                for line in response.text.splitlines()
                if line.startswith("data: ")
            )
        )

    headers = {"Accept": "application/json, text/event-stream"}
    with TestClient(mcp.http_app(path="/"), base_url="http://localhost") as client:
        initialized = client.post(
            "/",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "asset-search-test", "version": "1"},
                },
            },
        )
        body(initialized)
        headers["Mcp-Session-Id"] = initialized.headers["Mcp-Session-Id"]
        client.post(
            "/",
            headers=headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        arguments = {
            "input": {
                "source_system_id": world.sources[0].id,
                "asset_name": "accounts",
                "asset_type": "table",
            }
        }
        denied = body(
            client.post(
                "/",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "data_asset_search", "arguments": arguments},
                },
            )
        )
        assert denied["result"]["isError"] is True
        client.cookies.set(
            "marketplace_session",
            create_session_token(
                world.actor.id, session_version=world.actor.session_version
            ),
        )
        found = body(
            client.post(
                "/",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "data_asset_search", "arguments": arguments},
                },
            )
        )
        assert not found["result"].get("isError"), found
        result = found["result"]["structuredContent"]
        assert result["pagination"]["total"] == 1
        item = result["items"][0]
        assert (
            item["id"] == world.assets[0].id
            and item["definition"] == world.assets[0].description
        )
        assert item["ownership"]["effective"]["owner"]["id"] == world.actor.id
        assert "not-for-model-context" not in json.dumps(result)
        graph = body(
            client.post(
                "/",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "data_asset_get_lineage",
                        "arguments": {
                            "input": {
                                "asset_id": item["id"],
                                "level": item["lineage_levels"][0],
                                "direction": "downstream",
                                "depth": 1,
                            }
                        },
                    },
                },
            )
        )
        assert not graph["result"].get("isError"), graph
        edges = graph["result"]["structuredContent"]["edges"]
        assert [
            (edge["source_asset_id"], edge["target_asset_id"]) for edge in edges
        ] == [(world.assets[0].id, world.assets[1].id)]
