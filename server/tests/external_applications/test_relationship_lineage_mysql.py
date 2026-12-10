"""Application graph reads filter both endpoints before traversal, counts and graph limits."""

from uuid import uuid4

import pytest
from sqlalchemy import select, update

from app.assets import lineage_service
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.business_terms import service as terms
from app.business_terms.schemas import BusinessTermCreate, WorkingRevisionWrite
from app.external_applications.graph_scope import scoped_application_assets
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from tests.external_applications.test_catalog_reads_mysql import catalogue as catalogue
from tests.external_applications.test_catalog_reads_mysql import (
    pytestmark as pytestmark,
)
from tests.external_applications.test_catalog_reads_mysql import transport as transport
from tests.external_applications.test_catalog_reads_mysql import world as world
from tests.external_applications.test_external_applications_mysql import login


@pytest.fixture
def graphs(world, catalogue):
    # Each graph grant is explicit; publication and basic discovery never imply graph authority.
    product, root, _doc, application, _credential, headers, foreign, glossaries = (
        catalogue
    )
    application.permissions = sorted(
        {
            *application.permissions,
            "asset_relationship_read",
            "glossary_relationship_read",
            "lineage_read",
        }
    )
    kinds = dict(world.db.execute(select(AssetType.code, AssetType.id)).all())
    relation_types = dict(
        world.db.execute(
            select(AssetRelationshipType.code, AssetRelationshipType.id)
        ).all()
    )
    records = {}
    for label, kind, domain, eligible in [
        ("down", "table", product.domain_id, True),
        ("up", "table", product.domain_id, True),
        ("foreign", "table", foreign.id, True),
        ("hidden", "table", product.domain_id, False),
        ("unassigned", "table", None, True),
        ("bridge_only", "table", product.domain_id, True),
        ("private_schema", "schema", foreign.id, True),
        ("foreign_column", "column", foreign.id, True),
        ("own_column", "column", product.domain_id, True),
    ]:
        record = Asset(
            name=f"{label}_{uuid4().hex}",
            asset_type_id=kinds[kind],
            origin="manual",
            data_domain_id=domain,
            scan_eligible=eligible,
        )
        world.db.add(record)
        records[label] = record
    world.db.flush()
    child = world.db.scalar(
        select(Asset)
        .join(AssetRelationship, AssetRelationship.target_asset_id == Asset.id)
        .where(AssetRelationship.source_asset_id == root.id)
    )
    assert child is not None
    records["root"], records["child"] = root, child
    edges = []
    for source, target, code in [
        (root, records["down"], "data_flow"),
        (records["up"], root, "data_flow"),
        (records["down"], root, "data_flow"),
        (root, records["foreign"], "data_flow"),
        (records["foreign"], records["bridge_only"], "data_flow"),
        (root, records["hidden"], "data_flow"),
        (root, records["unassigned"], "data_flow"),
        (records["private_schema"], root, "contains"),
        (root, records["foreign_column"], "contains"),
        (child, records["own_column"], "data_flow"),
        (records["down"], records["own_column"], "contains"),
    ]:
        edge = AssetRelationship(
            source_asset_id=source.id,
            target_asset_id=target.id,
            relationship_type_id=relation_types[code],
            metadata_json={"provider_secret": "never-return-this"},
        )
        world.db.add(edge)
        edges.append(edge)
    world.db.commit()
    # Model retained scan exclusion after creation; the domain resolver initializes new manual Assets as eligible.
    world.db.execute(
        update(Asset)
        .where(Asset.id == records["hidden"].id)
        .values(scan_eligible=False)
    )
    world.db.commit()
    return catalogue, records, edges, relation_types


def test_asset_relationship_counts_paging_and_metadata_exclusion(
    world, transport, graphs
):
    # Foreign and excluded edges cannot inflate counts or consume the visible page.
    catalogue, records, _edges, relation_types = graphs
    headers = catalogue[5]
    root = records["root"]
    result = transport.get(
        f"/application/assets/{root.id}/relationships",
        headers=headers,
        params={
            "direction": "outgoing",
            "relationship_type_code": "data_flow",
            "limit": 1,
        },
    )
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    assert result.json()["total"] == 1
    assert result.json()["items"][0]["target"]["id"] == records["down"].id
    assert (
        "never-return-this" not in result.text
        and "metadata_json" not in result.text
        and "attributes" not in result.text
    )
    incoming = transport.get(
        f"/application/assets/{root.id}/relationships",
        headers=headers,
        params=[
            ("direction", "incoming"),
            ("relationship_type_ids", relation_types["data_flow"]),
        ],
    )
    assert incoming.json()["total"] == 2
    for row in incoming.json()["items"]:
        assert row["target"]["id"] == root.id
    empty = transport.get(
        f"/application/assets/{root.id}/relationships",
        headers=headers,
        params={
            "direction": "outgoing",
            "relationship_type_code": "data_flow",
            "offset": 1,
        },
    )
    assert empty.json()["total"] == 1 and empty.json()["items"] == []


def test_lineage_stops_at_hidden_bridges_and_masks_parent_context(
    world, transport, graphs, monkeypatch
):
    # Scoping is part of traversal, not a final output filter that might traverse hidden bridges.
    catalogue, records, _edges, _types = graphs

    def no_provider(*_args, **_kwargs):
        # Application reads cannot execute provider lineage even when the shared reader supports it.
        raise AssertionError("Live provider called")

    monkeypatch.setattr(lineage_service, "_read_databricks_lineage", no_provider)
    response = transport.get(
        f"/application/assets/{records['root'].id}/lineage",
        headers=catalogue[5],
        params={"depth": 5},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert (
        body["scope_limited"] is True
        and body["scope_domain_id"] == catalogue[0].domain_id
    )
    assert {node["id"] for node in body["nodes"]} == {
        records[key].id for key in ["root", "up", "down"]
    }
    assert len(body["edges"]) == 3 and not body["truncated"]
    for edge in body["edges"]:
        assert set(edge) == {
            "id",
            "source_asset_id",
            "target_asset_id",
            "relationship_type",
        }
    assert records["private_schema"].name not in response.text
    assert (
        "never-return-this" not in response.text
        and 'source_system"' not in response.text
    )
    # A reduced budget counts authorized nodes, so the hidden neighbors do not shorten an otherwise complete graph.
    monkeypatch.setattr(lineage_service, "MAX_LINEAGE_NODES", 3)
    limited = transport.get(
        f"/application/assets/{records['root'].id}/lineage", headers=catalogue[5]
    )
    assert limited.status_code == 200 and not limited.json()["truncated"]
    monkeypatch.setattr(lineage_service, "MAX_LINEAGE_NODES", 2)
    shortened = transport.get(
        f"/application/assets/{records['root'].id}/lineage", headers=catalogue[5]
    )
    assert shortened.status_code == 200 and shortened.json()["truncated"]
    assert len(shortened.json()["nodes"]) == 2
    included = {node["id"] for node in shortened.json()["nodes"]}
    assert all(
        edge["source_asset_id"] in included and edge["target_asset_id"] in included
        for edge in shortened.json()["edges"]
    )


def test_column_lineage_seeds_only_readable_columns(world, transport, graphs):
    # Table containment selects the authorized column roots; foreign contained columns do not become graph nodes.
    catalogue, records, _edges, _types = graphs
    response = transport.get(
        f"/application/assets/{records['root'].id}/lineage",
        headers=catalogue[5],
        params={"level": "column"},
    )
    assert response.status_code == 200, response.text
    assert {node["id"] for node in response.json()["nodes"]} == {
        records["child"].id,
        records["own_column"].id,
    }
    assert len(response.json()["edges"]) == 1


def test_scope_is_removed_and_cached_foreign_roots_cannot_bypass_authority(
    world, transport, graphs
):
    # Cached identity-map objects never substitute for explicit root SQL checks; restrictions remain request-local.
    catalogue, records, _edges, _types = graphs
    for label in ["foreign", "hidden", "unassigned"]:
        assert world.db.get_one(Asset, records[label].id) is records[label]
        for suffix in ["lineage", "relationships"]:
            response = transport.get(
                f"/application/assets/{records[label].id}/{suffix}",
                headers=catalogue[5],
            )
            assert response.status_code == 404
    for domain_id, expected in [
        (catalogue[0].domain_id, records["root"].id),
        (catalogue[6].id, records["foreign"].id),
    ]:
        with scoped_application_assets(world.db, domain_id):
            ids = set(world.db.scalars(select(Asset.id)))
            assert expected in ids
            assert (
                records["foreign"].id
                if domain_id == catalogue[0].domain_id
                else records["root"].id
            ) not in ids
    assert (
        world.db.scalar(select(Asset.id).where(Asset.id == records["foreign"].id))
        == records["foreign"].id
    )

    rejected = transport.get(
        f"/application/assets/{records['child'].id}/lineage",
        headers=catalogue[5],
        params={"level": "table"},
    )
    assert rejected.status_code == 422
    assert (
        world.db.scalar(select(Asset.id).where(Asset.id == records["foreign"].id))
        == records["foreign"].id
    )


def test_graph_grants_are_independent_and_revocation_applies(world, transport, graphs):
    # Basic reads and administrator cookies cannot authorize any graph operation or no-longer-selected grant.
    catalogue, records, _edges, _types = graphs
    application, headers = catalogue[3], catalogue[5]
    login(transport, world.requester)
    for permission, suffix in [
        ("lineage_read", "lineage"),
        ("asset_relationship_read", "relationships"),
    ]:
        application.permissions = [
            grant for grant in application.permissions if grant != permission
        ]
        world.db.commit()
        path = f"/application/assets/{records['root'].id}/{suffix}"
        assert transport.get(path, headers=headers).status_code == 403
        assert transport.get(path).status_code == 401
    application.enabled = False
    world.db.commit()
    assert (
        transport.get(
            f"/application/assets/{records['root'].id}/lineage", headers=headers
        ).status_code
        == 401
    )


@pytest.fixture
def meanings(world, graphs):
    # Actual published and working revisions establish which endpoint labels a relationship may disclose.
    catalogue = graphs[0]
    containers = catalogue[7]
    created = []
    for glossary, name, state in [
        (containers[0], "Root", "published"),
        (containers[1], "Visible", "published"),
        (containers[2], "Private", "published"),
        (containers[3], "Foreign", "published"),
        (containers[0], "Draft", "draft"),
        (containers[0], "Retired relation target", "published"),
    ]:
        created.append(
            terms.create_term(
                world.db,
                BusinessTermCreate(
                    glossary_id=glossary.id,
                    name=name,
                    definition=name,
                    business_term_owner_id=world.requester.id,
                    status="published" if state == "published" else "draft",
                ),
                world.requester,
            )
        )
    kind = RelationshipType(
        glossary_id=containers[0].id,
        key="related",
        label="Related",
        description="Literal 10%_needle type",
        created_by_id=world.requester.id,
        updated_by_id=world.requester.id,
    )
    world.db.add(kind)
    world.db.add(
        RelationshipType(
            glossary_id=containers[0].id,
            key="retired_type",
            label="Historical",
            description="Historical vocabulary",
            state="retired",
            created_by_id=world.requester.id,
            updated_by_id=world.requester.id,
        )
    )
    world.db.flush()
    for index, target in enumerate(created[1:], 1):
        world.db.add(
            BusinessTermRelationship(
                subject_term_id=created[0].id,
                object_term_id=target.id,
                relationship_type_id=kind.id,
                owning_glossary_id=containers[0].id,
                state="retired"
                if index == 5
                else "draft"
                if index == 4
                else "published",
                created_by_id=world.requester.id,
                updated_by_id=world.requester.id,
            )
        )
    world.db.commit()
    terms.save_working_revision(
        world.db,
        created[1].id,
        WorkingRevisionWrite(
            name="Hidden working label", definition="Hidden", properties=[]
        ),
        world.requester,
        created[1].row_version,
    )
    return catalogue, created, kind


def test_published_term_relationships_use_scoped_canonical_meaning(
    world, transport, meanings
):
    # Private, foreign, draft and retired assertions disappear before counts and canonical names are projected.
    catalogue, created, kind = meanings
    path = f"/application/business-terms/{created[0].id}/relationships"
    response = transport.get(path, headers=catalogue[5], params={"limit": 1})
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["object_name"] == "Visible"
    assert (
        "Hidden working label" not in response.text
        and "created_by" not in response.text
    )
    assert (
        transport.get(
            path, headers=catalogue[5], params={"direction": "incoming"}
        ).json()["total"]
        == 0
    )
    assert (
        transport.get(
            path, headers=catalogue[5], params={"relationship_type_ids": kind.id}
        ).json()["total"]
        == 1
    )
    for term in created[2:5]:
        assert (
            transport.get(
                f"/application/business-terms/{term.id}/relationships",
                headers=catalogue[5],
            ).status_code
            == 404
        )
    catalogue[3].permissions = [
        grant
        for grant in catalogue[3].permissions
        if grant != "glossary_relationship_read"
    ]
    world.db.commit()
    assert transport.get(path, headers=catalogue[5]).status_code == 403


def test_relationship_type_search_and_scope(world, transport, meanings):
    # Vocabulary reads preserve literal search and stable filtered pagination without actor-account details.
    catalogue, _created, kind = meanings
    path = f"/application/glossaries/{kind.glossary_id}/relationship-types"
    response = transport.get(
        path, headers=catalogue[5], params={"search": "10%_NEEDLE", "limit": 1}
    )
    assert response.status_code == 200, response.text
    assert (
        response.json()["total"] == 1 and response.json()["items"][0]["id"] == kind.id
    )
    assert "created_by_id" not in response.text
    assert transport.get(path, headers=catalogue[5]).json()["total"] == 1
    assert (
        transport.get(
            path, headers=catalogue[5], params={"include_retired": True}
        ).json()["total"]
        == 2
    )

    assert (
        transport.get(
            path, headers=catalogue[5], params={"search": "10ZZneedle"}
        ).json()["total"]
        == 0
    )
    for glossary in catalogue[7][2:]:
        assert (
            transport.get(
                f"/application/glossaries/{glossary.id}/relationship-types",
                headers=catalogue[5],
            ).status_code
            == 404
        )


@pytest.mark.parametrize(
    "suffix,params",
    [
        ("lineage", {"depth": 6}),
        ("lineage", {"provider": "databricks"}),
        ("lineage", {"domain_id": 1}),
        ("lineage", {"level": "schema"}),
        ("relationships", {"limit": 101}),
        ("relationships", {"relationship_type_ids": [1] * 51}),
        ("relationships", {"offset": -1}),
    ],
)
def test_graph_query_contracts_are_bounded(transport, graphs, suffix, params):
    # Caller-selected scope, live providers and unbounded graphs are not accepted by application reads.
    catalogue, records, _edges, _types = graphs
    response = transport.get(
        f"/application/assets/{records['root'].id}/{suffix}",
        headers=catalogue[5],
        params=params,
    )
    assert response.status_code == 422, response.text
