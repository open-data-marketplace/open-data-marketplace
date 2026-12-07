"""Technical lineage API behavior against an isolated PostgreSQL 8 database."""

from collections.abc import Generator
from dataclasses import dataclass, field
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.assets import lineage_service
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.core.database.session import SessionLocal, engine
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.asset_history_fixtures import delete_test_assets

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)

client = TestClient(app)


@dataclass
class LineageWorld:
    db: Session
    asset_type_ids: dict[str, int]
    data_flow_type_id: int
    contains_type_id: int
    asset_ids: list[int] = field(default_factory=list)
    source_system_ids: list[int] = field(default_factory=list)

    def asset(
        self,
        asset_type: str,
        name: str,
        *,
        source_system_id: int | None = None,
        external_qualified_name: str | None = None,
    ) -> int:
        record = Asset(
            asset_type_id=self.asset_type_ids[asset_type],
            name=name,
            display_name=name,
            status="active",
            origin="manual",
            source_system_id=source_system_id,
            external_qualified_name=external_qualified_name,
        )
        self.db.add(record)
        self.db.commit()
        self.asset_ids.append(record.id)
        return record.id

    def source_system(self) -> int:
        suffix = uuid4().hex
        record = SourceSystem(
            code=f"lineage_{suffix}",
            name=f"Lineage test {suffix}",
            source_type="lineage_test",
            is_active=True,
        )
        self.db.add(record)
        self.db.commit()
        self.source_system_ids.append(record.id)
        return record.id

    def edge(
        self,
        source_id: int,
        target_id: int,
        *,
        containment: bool = False,
        metadata: dict | None = None,
    ) -> int:
        record = AssetRelationship(
            relationship_type_id=(
                self.contains_type_id if containment else self.data_flow_type_id
            ),
            source_asset_id=source_id,
            target_asset_id=target_id,
            metadata_json=metadata,
        )
        self.db.add(record)
        self.db.commit()
        return record.id


@pytest.fixture
def lineage_world() -> Generator[LineageWorld, None, None]:
    db = SessionLocal()
    user = User(id=1, role="guest")
    asset_type_ids = dict(
        db.execute(
            select(AssetType.code, AssetType.id).where(
                AssetType.code.in_(
                    ("catalog", "schema", "table", "column", "dashboard")
                )
            )
        ).all()
    )
    relationship_type_ids = dict(
        db.execute(
            select(AssetRelationshipType.code, AssetRelationshipType.id).where(
                AssetRelationshipType.code.in_(("contains", "data_flow"))
            )
        ).all()
    )
    app.dependency_overrides[get_current_user] = lambda: user
    world = LineageWorld(
        db=db,
        asset_type_ids=asset_type_ids,
        data_flow_type_id=relationship_type_ids["data_flow"],
        contains_type_id=relationship_type_ids["contains"],
    )
    try:
        yield world
    finally:
        app.dependency_overrides.clear()
        if world.asset_ids:
            with SessionLocal() as cleanup:
                cleanup.execute(
                    delete(AssetRelationship).where(
                        or_(
                            AssetRelationship.source_asset_id.in_(world.asset_ids),
                            AssetRelationship.target_asset_id.in_(world.asset_ids),
                        )
                    )
                )
                delete_test_assets(cleanup.connection(), world.asset_ids)
                if world.source_system_ids:
                    cleanup.execute(
                        delete(SourceSystem).where(
                            SourceSystem.id.in_(world.source_system_ids)
                        )
                    )
                cleanup.commit()
        elif world.source_system_ids:
            with SessionLocal() as cleanup:
                cleanup.execute(
                    delete(SourceSystem).where(
                        SourceSystem.id.in_(world.source_system_ids)
                    )
                )
                cleanup.commit()
        db.close()


def lineage(
    root_id: int,
    *,
    direction: str = "both",
    depth: int = 2,
    level: str = "table",
    provider: str = "persisted",
):
    return client.get(
        f"/assets/{root_id}/lineage",
        params={
            "direction": direction,
            "depth": depth,
            "level": level,
            "provider": provider,
        },
    )


def node_by_id(body: dict, asset_id: int) -> dict:
    return next(node for node in body["nodes"] if node["id"] == asset_id)


def test_table_chain_directions_depth_and_persisted_edge_orientation(
    lineage_world: LineageWorld,
) -> None:
    a, b, c, d = [lineage_world.asset("table", name) for name in ("A", "B", "C", "D")]
    ab = lineage_world.edge(a, b)
    bc = lineage_world.edge(b, c)
    cd = lineage_world.edge(c, d)

    upstream_one = lineage(b, direction="upstream", depth=1).json()
    upstream_two = lineage(b, direction="upstream", depth=2).json()
    downstream_one = lineage(b, direction="downstream", depth=1).json()
    downstream_two = lineage(b, direction="downstream", depth=2).json()
    both = lineage(b, depth=1).json()

    assert {node["id"] for node in upstream_one["nodes"]} == {a, b}
    assert {edge["id"] for edge in upstream_one["edges"]} == {ab}
    assert {node["id"] for node in upstream_two["nodes"]} == {a, b}
    assert {node["id"] for node in downstream_one["nodes"]} == {b, c}
    assert {edge["id"] for edge in downstream_one["edges"]} == {bc}
    assert {node["id"] for node in downstream_two["nodes"]} == {b, c, d}
    assert {edge["id"] for edge in downstream_two["edges"]} == {bc, cd}
    assert {node["id"] for node in both["nodes"]} == {a, b, c}
    assert {edge["id"] for edge in both["edges"]} == {ab, bc}
    assert {
        edge["id"]: (edge["source_asset_id"], edge["target_asset_id"])
        for edge in both["edges"]
    } == {
        ab: (a, b),
        bc: (b, c),
    }
    assert node_by_id(both, a)["direction"] == "upstream"
    assert node_by_id(both, c)["direction"] == "downstream"
    assert node_by_id(both, b)["direction"] == "root"


def test_branching_and_multiple_paths_keep_all_edges_and_deduplicate_nodes(
    lineage_world: LineageWorld,
) -> None:
    a, b, c, d, e = [
        lineage_world.asset("table", name) for name in ("A", "B", "C", "D", "E")
    ]
    ac = lineage_world.edge(a, c)
    bc = lineage_world.edge(b, c)
    cd = lineage_world.edge(c, d)
    ce = lineage_world.edge(c, e)
    branch = lineage(c, depth=1).json()
    assert {node["id"] for node in branch["nodes"]} == {a, b, c, d, e}
    assert {edge["id"] for edge in branch["edges"]} == {ac, bc, cd, ce}

    ab = lineage_world.edge(a, b)
    bd = lineage_world.edge(b, d)
    deduplicated = lineage(a, depth=2).json()
    ids = [node["id"] for node in deduplicated["nodes"]]
    # Multiple paths retain each recorded edge while displaying each Asset only once.
    assert set(ids) == {a, b, c, d, e}
    assert len(ids) == 5
    assert node_by_id(deduplicated, c)["distance"] == 1
    assert node_by_id(deduplicated, d)["distance"] == 2
    assert {edge["id"] for edge in deduplicated["edges"]} == {
        ab,
        ac,
        bc,
        bd,
        cd,
        ce,
    }


def test_cycles_terminate_and_nodes_reached_from_both_sides_are_truthful(
    lineage_world: LineageWorld,
) -> None:
    a, b, c = [
        lineage_world.asset("table", name) for name in ("cycle-A", "cycle-B", "cycle-C")
    ]
    ab = lineage_world.edge(a, b)
    bc = lineage_world.edge(b, c)
    ca = lineage_world.edge(c, a)
    ba = lineage_world.edge(b, a)

    response = lineage(a, depth=4)

    assert response.status_code == 200, response.text
    body = response.json()
    assert {node["id"] for node in body["nodes"]} == {a, b, c}
    assert {edge["id"] for edge in body["edges"]} == {ab, bc, ca, ba}
    assert node_by_id(body, a)["direction"] == "root"
    assert node_by_id(body, b)["direction"] == "both"


def test_table_hierarchy_and_column_nodes_include_source_context(
    lineage_world: LineageWorld,
) -> None:
    source_system_id = lineage_world.source_system()
    catalog = lineage_world.asset("catalog", "raw")
    schema = lineage_world.asset("schema", "crm")
    table = lineage_world.asset(
        "table",
        "customer",
        source_system_id=source_system_id,
        external_qualified_name="raw.crm.customer",
    )
    column = lineage_world.asset("column", "customer_id")
    target_table = lineage_world.asset("table", "dim_customer")
    target_column = lineage_world.asset("column", "customer_id")
    lineage_world.edge(catalog, schema, containment=True)
    lineage_world.edge(schema, table, containment=True)
    lineage_world.edge(table, column, containment=True)
    lineage_world.edge(target_table, target_column, containment=True)
    column_edge = lineage_world.edge(
        column, target_column, metadata={"confidence": "reported"}
    )

    table_body = lineage(table, level="table").json()
    table_node = node_by_id(table_body, table)
    assert table_node["catalog"]["id"] == catalog
    assert table_node["schema"]["id"] == schema
    assert table_node["table"] is None
    assert table_node["source_system"]["id"] == source_system_id
    assert table_node["external_qualified_name"] == "raw.crm.customer"

    column_body = lineage(column, level="column").json()
    column_node = node_by_id(column_body, column)
    assert column_node["catalog"]["id"] == catalog
    assert column_node["schema"]["id"] == schema
    assert column_node["table"]["id"] == table
    assert column_body["edges"][0]["id"] == column_edge
    assert column_body["edges"][0]["metadata"] == {"confidence": "reported"}


def test_databricks_provider_attempts_live_lookup_then_falls_back(
    lineage_world: LineageWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = lineage_world.asset("table", "customer")
    calls = {"count": 0}

    def fake_live_reader(*args, **kwargs):
        calls["count"] += 1
        return None

    monkeypatch.setattr(lineage_service, "_read_databricks_lineage", fake_live_reader)

    response = lineage(root, provider="databricks")
    assert response.status_code == 200, response.text
    body = response.json()
    assert calls["count"] == 1
    assert body["root_asset_id"] == root
    assert body["edges"] == []


def test_table_root_column_view_uses_only_explicit_column_edges(
    lineage_world: LineageWorld,
) -> None:
    source_table = lineage_world.asset("table", "source_customer")
    target_table = lineage_world.asset("table", "target_customer")
    first_name = lineage_world.asset("column", "first_name")
    last_name = lineage_world.asset("column", "last_name")
    full_name = lineage_world.asset("column", "full_name")
    same_name = lineage_world.asset("column", "first_name")
    lineage_world.edge(source_table, first_name, containment=True)
    lineage_world.edge(source_table, last_name, containment=True)
    lineage_world.edge(target_table, full_name, containment=True)
    lineage_world.edge(target_table, same_name, containment=True)
    first_edge = lineage_world.edge(first_name, full_name)
    last_edge = lineage_world.edge(last_name, full_name)
    table_edge = lineage_world.edge(source_table, target_table)

    response = lineage(source_table, level="column", direction="downstream", depth=1)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["root_asset_id"] == source_table
    assert body["root_asset_type"] == "table"
    assert body["root_asset"]["id"] == source_table
    assert body["level"] == "column"
    # Only the source table's roots and explicitly connected target columns are reachable.
    assert {node["id"] for node in body["nodes"]} == {
        first_name,
        last_name,
        full_name,
    }
    assert node_by_id(body, first_name)["distance"] == 0
    assert node_by_id(body, first_name)["direction"] == "root"
    assert node_by_id(body, full_name)["distance"] == 1
    assert {edge["id"] for edge in body["edges"]} == {first_edge, last_edge}
    assert table_edge not in {edge["id"] for edge in body["edges"]}

    # A target table retains both its roots and the columns connected by explicit upstream edges.
    upstream = lineage(target_table, level="column", direction="upstream", depth=1)
    assert upstream.status_code == 200, upstream.text
    assert {node["id"] for node in upstream.json()["nodes"]} == {
        first_name,
        last_name,
        full_name,
        same_name,
    }
    assert {edge["id"] for edge in upstream.json()["edges"]} == {first_edge, last_edge}

    # A matching name and a parent table connection do not give an unmapped column any lineage.
    empty_column_view = lineage(same_name, level="column", direction="both")
    assert empty_column_view.status_code == 200
    assert empty_column_view.json()["edges"] == []
    assert {node["id"] for node in empty_column_view.json()["nodes"]} == {
        same_name,
    }


def test_column_root_with_incomplete_hierarchy_and_empty_lineage_is_valid(
    lineage_world: LineageWorld,
) -> None:
    column = lineage_world.asset("column", "unmapped")
    response = lineage(column, level="column")
    assert response.status_code == 200
    body = response.json()
    assert len(body["nodes"]) == 1
    node = body["nodes"][0]
    assert node["id"] == column
    assert node["name"] == "unmapped"
    assert node["table"] is node["schema"] is node["catalog"] is None
    assert node["distance"] == 0
    assert node["direction"] == "root"
    assert body["edges"] == []
    assert not body["truncated"]


def test_missing_unsupported_and_invalid_lineage_requests(
    lineage_world: LineageWorld,
) -> None:
    table = lineage_world.asset("table", "valid")
    column = lineage_world.asset("column", "valid-column")
    schema = lineage_world.asset("schema", "unsupported-schema")
    catalog = lineage_world.asset("catalog", "unsupported-catalog")
    dashboard = lineage_world.asset("dashboard", "unsupported-dashboard")

    assert lineage(999999).status_code == 404
    assert lineage(schema).status_code == 422
    assert lineage(catalog).status_code == 422
    assert lineage(dashboard).status_code == 422
    assert lineage(column, level="table").status_code == 422
    assert lineage(table, direction="sideways").status_code == 422
    assert lineage(table, level="catalog").status_code == 422
    assert lineage(table, depth=0).status_code == 422
    assert lineage(table, depth=6).status_code == 422


def test_lineage_requires_authentication() -> None:
    app.dependency_overrides.clear()
    assert client.get("/assets/1/lineage").status_code == 401


def test_node_limit_truncates_without_returning_dangling_edges(
    lineage_world: LineageWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.assets import lineage_service

    monkeypatch.setattr(lineage_service, "MAX_LINEAGE_NODES", 3)
    root = lineage_world.asset("table", "limited-root")
    neighbors = [lineage_world.asset("table", f"limited-{index}") for index in range(4)]
    for neighbor in neighbors:
        lineage_world.edge(root, neighbor)

    response = lineage(root, direction="downstream", depth=1)
    assert response.status_code == 200, response.text
    body = response.json()
    node_ids = {node["id"] for node in body["nodes"]}
    assert len(node_ids) == 3
    assert root in node_ids
    assert body["truncated"]
    assert all(
        edge["source_asset_id"] in node_ids and edge["target_asset_id"] in node_ids
        for edge in body["edges"]
    )


def test_edge_limit_truncates_deterministically(
    lineage_world: LineageWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.assets import lineage_service

    monkeypatch.setattr(lineage_service, "MAX_LINEAGE_EDGES", 2)
    root = lineage_world.asset("table", "edge-limited-root")
    targets = [
        lineage_world.asset("table", f"edge-limited-{index}") for index in range(3)
    ]
    edge_ids = [lineage_world.edge(root, target) for target in targets]

    response = lineage(root, direction="downstream", depth=1)
    assert response.status_code == 200, response.text
    body = response.json()
    assert [edge["id"] for edge in body["edges"]] == edge_ids[:2]
    assert body["truncated"]


def test_mcp_and_native_agent_share_persisted_lineage(
    lineage_world: LineageWorld,
) -> None:
    # Both assistant entry points must retain the REST graph's persisted direction and level.
    from app.agent.tools import lineage as agent_lineage
    from app.mcp.schemas import GetLineageInput
    from app.mcp.service import get_lineage
    from app.semantic_index.retrieval.schemas import RetrievalContext

    world = lineage_world
    source, target = [
        world.asset("table", name) for name in ("Tool source", "Tool target")
    ]
    world.edge(source, target)
    actor = User(
        username=f"lineage_tool_{uuid4().hex}",
        email="lineage@example.test",
        password="unusable-test-password",
        role="guest",
    )
    world.db.add(actor)
    world.db.commit()
    try:
        data = GetLineageInput(asset_id=target, direction="upstream", depth=1)
        expected = lineage(target, direction="upstream", depth=1).json()
        actual = get_lineage(data, world.db, actor)
        assert actual.model_dump(mode="json", by_alias=True) == expected
        sources, native = agent_lineage(data, RetrievalContext(principal_id=actor.id))
        assert native == actual
        assert {item.entity_id for item in sources} == {source, target}
        assert all(item.entity_type == "data_asset" for item in sources)
        assert native.edges[0].source_asset_id == source
        assert native.edges[0].target_asset_id == target
    finally:
        # Remove only the temporary actor in the isolated test catalogue.
        world.db.delete(actor)
        world.db.commit()
