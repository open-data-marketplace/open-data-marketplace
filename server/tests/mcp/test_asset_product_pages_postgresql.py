"""Asset projections page authorized memberships in PostgreSQL, not in Python."""

import json
import tracemalloc
from dataclasses import dataclass, field
from datetime import datetime

import pytest
from fastapi import HTTPException
from sqlalchemy import event, func, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.assets.model import Asset, AssetType
from app.authorization.agent_scope import scoped_agent_session
from app.authorization.principal import AgentPrincipal
from app.core.database.session import engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.data_products import service as products
from app.data_products.model import DataProduct, DataProductAsset, DataProductFamily
from app.domains.model import Domain
from app.external_agents.model import AgentInvocation, ExternalAgent
from app.external_agents.service import issue_credential
from app.mcp import audit, service
from app.mcp.schemas import GetAssetProjectionInput as GetAssetInput
from app.mcp.schemas import SearchAssetsInput
from app.users.model import User
from tests.conftest import isolated_catalogue
from tests.mcp.test_mcp_contract_audit import call, call_envelope, response_body
from tests.mcp.test_mcp_contract_audit import mcp_client as mcp_client

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL *_test database",
)


@dataclass
class AssetWorld:
    sessions: sessionmaker[Session]
    reader_id: int
    domain_id: int
    product_ids: list[int]
    asset_ids: list[int]
    agent_id: int
    bearer: str = field(repr=False)


@pytest.fixture(scope="module")
def asset_world():
    # One family can retain many environment/major entries; membership never implies containment.
    with isolated_catalogue("_asset_product_pages") as (isolated, _):
        sessions = sessionmaker(isolated)
        with sessions.begin() as db:
            reader = User(
                username="membership-reader",
                firstname="Asset",
                lastname="Owner",
                email="reader@example.test",
                password="unused",
                role="guest",
            )
            db.add(reader)
            db.flush()
            domains = [
                Domain(
                    name=f"Membership domain {i}",
                    description="Isolated membership fixture",
                    functional_owner_id=reader.id,
                )
                for i in range(2)
            ]
            owners = [
                User(
                    username=f"membership-owner-{i}",
                    firstname="Ada" if i else "",
                    lastname=f"Owner {i}" if i else "",
                    email=f"owner-{i}@example.test",
                    password="unused",
                )
                for i in range(8)
            ]
            family = DataProductFamily()
            db.add_all([*domains, *owners, family])
            db.flush()
            agent = ExternalAgent(
                name="Membership agent",
                description="Isolated projection test",
                domain_id=domains[0].id,
                domain_role="reader",
                enabled=True,
                permissions=["data_asset_search", "data_asset_get"],
                created_by_id=reader.id,
            )
            db.add(agent)
            db.flush()
            _, bearer = issue_credential(db, reader, agent, None)
            products = [
                DataProduct(
                    name=f"Membership product {999 - i:04d}",
                    definition="\u03a9" * (65_536 if i == 0 else 1_000),
                    type="subject-oriented",
                    update_frequency="daily",
                    certification_status=False,
                    domain_id=domains[i % 2].id,
                    data_product_owner_id=owners[i % len(owners)].id,
                    family=family,
                    environment=f"fixture-{i}",
                )
                for i in range(1_000)
            ]
            db.add_all(products)
            db.flush()
            asset_type = db.scalars(
                select(AssetType).where(AssetType.code == "table")
            ).one()
            assets = [
                Asset(
                    name=f"Membership asset {count:04d}",
                    description="Complete Asset definition",
                    asset_type_id=asset_type.id,
                    data_owner_id=reader.id,
                    data_owner_since=datetime(2026, 11, 15),
                )
                for count in (100, 1_000, 0)
            ]
            db.add_all(assets)
            db.flush()
            db.add_all(
                DataProductAsset(asset_id=asset.id, data_product_id=product.id)
                for asset, count in zip(assets, (100, 1_000, 0), strict=True)
                for product in products[:count]
            )
            reader_id = reader.id
            domain_id = domains[0].id
            product_ids = [product.id for product in products]
            asset_ids = [asset.id for asset in assets]
            agent_id = agent.id
        yield AssetWorld(
            sessions, reader_id, domain_id, product_ids, asset_ids, agent_id, bearer
        )


def measured_read(world: AssetWorld, index: int, bounded: bool):
    # Exclude actor lookup/setup/receipts, count actual returned SQL rows, and measure fresh identity maps.
    with world.sessions() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout = '5s'"))
        actor = db.get(User, world.reader_id)
        assert actor is not None
        statements: list[tuple[str, int]] = []

        def capture(_conn, cursor, statement, _params, _ctx, _many):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append((statement, cursor.rowcount))

        connection = db.connection()
        event.listen(connection, "after_cursor_execute", capture)
        tracemalloc.start()
        try:
            data = SearchAssetsInput.model_validate(
                {
                    "asset_name": f"Membership asset {(100, 1_000)[index]:04d}",
                    "limit": 1,
                    **({"product_relationships": {"limit": 10}} if bounded else {}),
                }
            )
            result = service.search_assets(data, db, actor)
            serialized = result.model_dump_json().encode()
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
            event.remove(connection, "after_cursor_execute", capture)
        measurement = {
            "memberships": (100, 1_000)[index],
            "bounded": bounded,
            "selects": len(statements),
            "sql_rows": sum(rows for _, rows in statements),
            "model_bytes": len(serialized),
            "python_peak_bytes": peak,
        }
        print("M03_MEASUREMENT " + json.dumps(measurement, sort_keys=True))
        return result, statements, measurement


@pytest.mark.parametrize("index", [0, 1])
def test_default_projection_is_bounded(asset_world, index):
    # Omitted controls use the current bounded contract even for Assets with many Products.
    result, _, _ = measured_read(asset_world, index, False)
    item = result.items[0]
    assert len(item.data_products) == 25
    assert item.data_product == item.data_products[0]
    assert item.data_products_meta is not None
    assert item.data_products_meta.total == (100, 1_000)[index]
    assert item.data_products_meta.next_offset == 25
    assert item.product_projection == "bounded-v1"
    assert all(product.definition is None for product in item.data_products)


@pytest.mark.parametrize("index", [0, 1])
def test_bounded_projection_selects_only_relationship_page(asset_world, index):
    # Cardinality changes neither the fetched relationship-page size nor copied definition bytes.
    result, statements, measurement = measured_read(asset_world, index, True)
    item = result.items[0]
    assert [product.id for product in item.data_products] == asset_world.product_ids[
        :10
    ]
    assert item.data_product == item.data_products[0]
    assert item.data_products_meta is not None
    assert item.product_projection == "bounded-v1"
    assert item.data_products_meta.total == (100, 1_000)[index]
    assert item.data_products_meta.next_offset == 10
    assert item.data_products_meta.complete is False
    assert all(
        product.definition is None and not product.definition_included
        for product in item.data_products
    )
    assert measurement["sql_rows"] <= 20
    assert measurement["selects"] <= 6
    assert measurement["model_bytes"] < 10_000
    assert max(rows for _, rows in statements) <= 10
    assert all(
        "data_product.definition" not in statement for statement, _ in statements
    )


def test_continuation_keeps_first_product_and_visits_every_membership(asset_world):
    # Offsets are live positions, not authority; unchanged data has no gaps or duplicate identities.
    seen: list[int] = []
    offset = 0
    while True:
        with asset_world.sessions() as db:
            data = GetAssetInput.model_validate(
                {
                    "asset_id": asset_world.asset_ids[1],
                    "product_relationships": {"offset": offset, "limit": 50},
                }
            )
            item = service.get_asset(
                data.asset_id, db, product_relationships=data.product_relationships
            )
            assert item.data_product is not None
            assert item.data_products_meta is not None
            assert item.data_product.id == asset_world.product_ids[0]
            assert item.data_products_meta.total == 1_000
            seen.extend(product.id for product in item.data_products)
            if not item.data_products_meta.has_more:
                assert item.data_products_meta.next_offset is None
                assert item.data_products_meta.complete is False
                break
            assert item.data_products_meta.next_offset is not None
            offset = item.data_products_meta.next_offset
    assert seen == asset_world.product_ids


def test_omitted_empty_and_out_of_range_are_distinguishable(asset_world):
    # Omission hides totals; an empty included expansion can establish authorized absence.
    with asset_world.sessions() as db:
        omitted = service.get_asset(
            asset_world.asset_ids[0],
            db,
            product_relationships=GetAssetInput.model_validate(
                {"asset_id": 1, "product_relationships": {"included": False}}
            ).product_relationships,
        )
        assert omitted.data_products == []
        assert omitted.data_products_meta is not None
        assert omitted.data_product is not None
        assert omitted.data_products_meta.included is False
        assert omitted.data_products_meta.total is None
        assert omitted.data_products_meta.complete is None
        assert omitted.data_product.id == asset_world.product_ids[0]
        empty = service.get_asset(
            asset_world.asset_ids[2],
            db,
            product_relationships=GetAssetInput.model_validate(
                {"asset_id": 1, "product_relationships": {}}
            ).product_relationships,
        )
        assert empty.data_products == [] and empty.data_product is None
        assert empty.data_products_meta is not None
        assert empty.data_products_meta.total == 0
        assert empty.data_products_meta.complete is True
        beyond = service.get_asset(
            asset_world.asset_ids[0],
            db,
            product_relationships=GetAssetInput.model_validate(
                {"asset_id": 1, "product_relationships": {"offset": 100}}
            ).product_relationships,
        )
        assert beyond.data_products == []
        assert beyond.data_product is not None
        assert beyond.data_products_meta is not None
        assert beyond.data_product.id == asset_world.product_ids[0]
        assert beyond.data_products_meta.total == 100
        assert beyond.data_products_meta.complete is False
        assert beyond.data_products_meta.has_more is False


def test_scoped_search_counts_and_pages_only_permitted_products(asset_world):
    # Search grants remain exact-domain; public identities/counts cannot expose other Domains.
    actor = AgentPrincipal(
        agent_id=1,
        credential_id=1,
        name="Membership reader",
        domain_id=asset_world.domain_id,
        domain_role="reader",
        permissions=frozenset({"data_asset_search"}),
    )
    seen: list[int] = []
    with asset_world.sessions() as db, scoped_agent_session(db, actor):
        for offset in range(0, 50, 11):
            result = service.search_assets(
                SearchAssetsInput.model_validate(
                    {
                        "asset_name": "Membership asset 0100",
                        "product_relationships": {"offset": offset, "limit": 11},
                    }
                ),
                db,
                actor,
            )
            item = result.items[0]
            assert item.data_products_meta is not None
            assert item.data_products_meta.total == 50
            assert item.data_products_meta.authorization_filtered is True
            assert item.data_products_meta.inaccessible_records == "not_disclosed"
            seen.extend(product.id for product in item.data_products)
    assert seen == asset_world.product_ids[:100:2]


def test_search_batches_multiple_asset_pages_without_loading_relationships(asset_world):
    # Each selected Asset gets its own bounded SQL page, including its legacy first reference.
    with asset_world.sessions() as db:
        actor = db.get(User, asset_world.reader_id)
        assert actor is not None
        result = service.search_assets(
            SearchAssetsInput.model_validate(
                {
                    "asset_name": "Membership asset",
                    "product_relationships": {"offset": 10, "limit": 3},
                }
            ),
            db,
            actor,
        )
        assert result.pagination.total == 3
        assert [len(item.data_products) for item in result.items] == [0, 3, 3]
        assert all(
            "data_product_associations" in inspect(entity).unloaded
            for entity in db.identity_map.values()
            if isinstance(entity, Asset)
        )
        assert all(
            "definition" in inspect(entity).unloaded
            and "asset_associations" in inspect(entity).unloaded
            for entity in db.identity_map.values()
            if isinstance(entity, DataProduct)
        )


def test_product_filter_selects_assets_not_relationship_page_contents(asset_world):
    # A Product filter chooses Assets, but does not redefine their canonical membership population.
    with asset_world.sessions() as db:
        actor = db.get(User, asset_world.reader_id)
        result = service.search_assets(
            SearchAssetsInput.model_validate(
                {
                    "data_product_id": asset_world.product_ids[-1],
                    "product_relationships": {"limit": 10},
                }
            ),
            db,
            actor,
        )
    assert [item.id for item in result.items] == [asset_world.asset_ids[1]]
    assert result.items[0].data_products_meta is not None
    assert result.items[0].data_products_meta.total == 1_000
    assert [
        product.id for product in result.items[0].data_products
    ] == asset_world.product_ids[:10]


def test_scoped_high_membership_measurement_separates_scope_setup(asset_world):
    # Existing grant-scope materialization is measured separately from the bounded relationship read.
    actor = AgentPrincipal(
        agent_id=asset_world.agent_id,
        credential_id=1,
        name="Membership agent",
        domain_id=asset_world.domain_id,
        domain_role="reader",
        permissions=frozenset({"data_asset_search"}),
    )
    with asset_world.sessions() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout = '5s'"))
        rows: list[int] = []

        def capture(_conn, cursor, statement, _params, _ctx, _many):
            if statement.lstrip().upper().startswith("SELECT"):
                rows.append(cursor.rowcount)

        connection = db.connection()
        event.listen(connection, "after_cursor_execute", capture)
        tracemalloc.start()
        try:
            with scoped_agent_session(db, actor):
                scope_queries = len(rows)
                result = service.search_assets(
                    SearchAssetsInput.model_validate(
                        {
                            "asset_name": "Membership asset 1000",
                            "product_relationships": {"limit": 10},
                        }
                    ),
                    db,
                    actor,
                )
                serialized = result.model_dump_json().encode()
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
            event.remove(connection, "after_cursor_execute", capture)
    assert len(result.items[0].data_products) == 10
    assert result.items[0].data_products_meta is not None
    assert result.items[0].data_products_meta.total == 500
    # Unlike the human measurement, the Agent has no preloaded Asset owner/responsibilities.
    assert len(rows[scope_queries:]) <= 5
    assert max(rows[scope_queries:]) <= 10
    print(
        "M03_AGENT_MEASUREMENT "
        + json.dumps(
            {
                "scope_selects": scope_queries,
                "scope_rows": sum(rows[:scope_queries]),
                "search_selects": len(rows) - scope_queries,
                "search_rows": sum(rows[scope_queries:]),
                "model_bytes": len(serialized),
                "python_peak_bytes": peak,
            },
            sort_keys=True,
        )
    )


@pytest.mark.parametrize("bounded", [False, True])
def test_http_representations_and_required_human_receipt(
    asset_world, mcp_client, monkeypatch, bounded
):
    # Real session authentication and transport preserve default and explicitly selected bounded pages and one content-free receipt.
    monkeypatch.setattr(service, "SessionLocal", asset_world.sessions)
    monkeypatch.setattr(audit, "SessionLocal", asset_world.sessions)
    mcp_client.cookies.set(SESSION_COOKIE, create_session_token(asset_world.reader_id))
    with asset_world.sessions() as db:
        before = db.scalar(select(func.count()).select_from(AgentInvocation))
    payload = {
        "asset_id": asset_world.asset_ids[1],
        **({"product_relationships": {"limit": 10}} if bounded else {}),
    }
    tracemalloc.start()
    try:
        reply = mcp_client.post(
            "/",
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "data_asset_get", "arguments": {"input": payload}},
            },
        )
        result = response_body(reply)["result"]
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert not result.get("isError")
    structured = result["structuredContent"]
    assert json.loads(result["content"][0]["text"]) == structured
    assert len(structured["data_products"]) == (10 if bounded else 25)
    assert len(reply.content) < 40_000
    print(
        "M03_HTTP_MEASUREMENT "
        + json.dumps(
            {
                "bounded": bounded,
                "memberships": 1_000,
                "http_bytes": len(reply.content),
                "python_peak_bytes": peak,
                "content_type": reply.headers["content-type"],
            },
            sort_keys=True,
        )
    )
    with asset_world.sessions() as db:
        assert (
            db.scalar(select(func.count()).select_from(AgentInvocation)) == before + 1
        )
        receipt = db.scalars(
            select(AgentInvocation).order_by(AgentInvocation.id.desc()).limit(1)
        ).one()
        assert (receipt.caller_kind, receipt.tool_name, receipt.outcome) == (
            "user",
            "data_asset_get",
            "succeeded",
        )
        assert receipt.username == "membership-reader"


def test_real_agent_search_scope_global_detail_and_revocation(
    asset_world, mcp_client, monkeypatch
):
    # Search remains scoped; the explicitly global direct-read grant still permits cross-Domain metadata.
    monkeypatch.setattr(service, "SessionLocal", asset_world.sessions)
    monkeypatch.setattr(audit, "SessionLocal", asset_world.sessions)
    mcp_client.headers["Authorization"] = f"Bearer {asset_world.bearer}"
    searched = call(
        mcp_client,
        "data_asset_search",
        {"asset_name": "Membership asset 0100", "product_relationships": {"limit": 50}},
    )
    assert not searched.get("isError")
    item = searched["structuredContent"]["items"][0]
    assert item["data_products_meta"]["total"] == 50
    assert [
        product["id"] for product in item["data_products"]
    ] == asset_world.product_ids[:100:2]
    payload = {"asset_id": asset_world.asset_ids[0], "product_relationships": {}}
    detailed = call(mcp_client, "data_asset_get", payload)
    assert not detailed.get("isError")
    assert detailed["structuredContent"]["data_products_meta"]["total"] == 100
    assert (
        detailed["structuredContent"]["data_products_meta"]["authorization_filtered"]
        is False
    )
    try:
        with asset_world.sessions.begin() as db:
            db.get_one(ExternalAgent, asset_world.agent_id).permissions = [
                "data_asset_search"
            ]
        denied = call_envelope(mcp_client, "data_asset_get", payload)
        assert denied["error"] == {
            "code": -32602,
            "message": "Tool not found or not available.",
        }
        assert "result" not in denied
        with asset_world.sessions() as db:
            receipts = list(
                db.scalars(
                    select(AgentInvocation)
                    .where(AgentInvocation.agent_id == asset_world.agent_id)
                    .order_by(AgentInvocation.id)
                )
            )
        assert [(row.tool_name, row.status_code, row.outcome) for row in receipts] == [
            ("data_asset_search", 200, "succeeded"),
            ("data_asset_get", 200, "succeeded"),
            ("data_asset_get", 403, "denied"),
        ]
    finally:
        with asset_world.sessions.begin() as db:
            db.get_one(ExternalAgent, asset_world.agent_id).permissions = [
                "data_asset_search",
                "data_asset_get",
            ]


def test_missing_asset_is_not_a_successful_empty_expansion(asset_world):
    # Opt-in paging cannot turn canonical not-found into a fabricated empty association list.
    with asset_world.sessions() as db:
        data = GetAssetInput.model_validate(
            {"asset_id": 2**31 - 1, "product_relationships": {}}
        )
        with pytest.raises(HTTPException) as unavailable:
            service.get_asset(
                data.asset_id, db, product_relationships=data.product_relationships
            )
        assert unavailable.value.status_code == 404


def test_empty_root_page_does_not_query_memberships(asset_world, monkeypatch):
    # A missing search page must not scan unrelated Product memberships.
    original = products.read_asset_product_pages

    def empty_page(ids, db, **options):
        assert ids == []
        return original(ids, db, **options)

    monkeypatch.setattr(products, "read_asset_product_pages", empty_page)
    with asset_world.sessions() as db:
        actor = db.get(User, asset_world.reader_id)
        result = service.search_assets(
            SearchAssetsInput.model_validate(
                {"asset_name": "No such fixture", "product_relationships": {}}
            ),
            db,
            actor,
        )
    assert result.items == [] and result.pagination.total == 0
