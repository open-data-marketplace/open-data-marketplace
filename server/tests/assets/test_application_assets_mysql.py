"""Verify domain-scoped Asset discovery, exact identity and allocation on isolated PostgreSQL."""

from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from app.assets.model import Asset, AssetRelationship
from app.data_products.model import DataProduct, DataProductAsset
from app.domains.model import Domain
from app.source_systems.model import SourceSystem
from app.source_systems.scan_model import DiscoveredContainer
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world
from tests.external_applications.test_external_applications_mysql import login, setup
from tests.external_applications.test_external_applications_mysql import (
    transport as transport,
)


@pytest.fixture
def inventory(world):
    # Real registered application tokens browse the same retained records used by programmatic publication.
    product, table, _document, application, _record, token = setup(world)
    # Asset discovery is explicitly selected independently of the publishing fixture's grants.
    application.permissions = sorted({*application.permissions, "asset_read"})
    world.db.commit()
    column = world.db.scalar(
        select(Asset)
        .join(AssetRelationship, AssetRelationship.target_asset_id == Asset.id)
        .where(AssetRelationship.source_asset_id == table.id)
    )
    assert column is not None
    return product, table, column, application, {"Authorization": f"Bearer {token}"}


def test_list_and_detail_show_direct_draft_usage_not_inherited_column_membership(
    world, transport, inventory
):
    # A draft reserves its table; the child column has parent context but no direct Product allocation.
    product, table, column, _application, headers = inventory
    response = transport.get(
        "/application/assets",
        headers=headers,
        params={"source_system_id": table.source_system_id},
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    records = {item["id"]: item for item in response.json()["items"]}
    assert set(records) == {table.id, column.id}
    assert records[table.id]["products"][0]["id"] == product.id
    assert records[table.id]["products"][0]["status"] == product.status
    assert (
        records[table.id]["family_claimed"]
        and not records[table.id]["available_for_new_product"]
    )
    assert records[table.id]["claimed_family_public_id"] == product.family_public_id
    assert records[table.id]["programmatic_publication_eligible"]
    assert (
        not records[column.id]["products"] and not records[column.id]["family_claimed"]
    )
    assert records[column.id]["parents"][0]["id"] == table.id
    assert not records[column.id]["programmatic_publication_eligible"]
    detail = transport.get(f"/application/assets/{table.id}", headers=headers)
    assert detail.status_code == 200 and detail.json() == records[table.id]
    assert "metadata_json" not in detail.json()
    assert "password" not in response.text and "native_type" not in response.text
    for usage, expected in [("assigned", [table.id]), ("unassigned", [column.id])]:
        listed = transport.get(
            "/application/assets",
            headers=headers,
            params={
                "source_system_id": table.source_system_id,
                "product_usage": usage,
            },
        )
        assert listed.status_code == 200, listed.text
        assert [item["id"] for item in listed.json()["items"]] == expected


def test_binary_qualified_name_type_parent_and_page_filters(
    world, transport, inventory
):
    # Exact lookup must not silently match MySQL's usual case-insensitive or trailing-space-insensitive collation.
    _product, table, column, _application, headers = inventory
    qname = table.external_qualified_name
    assert qname is not None
    for value, expected in [(qname, 1), (qname.upper(), 0), (qname + " ", 0)]:
        response = transport.get(
            "/application/assets", headers=headers, params={"qualified_name": value}
        )
        assert response.status_code == 200, response.text
        assert response.json()["total"] == expected
    children = transport.get(
        "/application/assets",
        headers=headers,
        params={"parent_asset_id": table.id, "asset_type": "column"},
    )
    assert children.status_code == 200, children.text
    assert [item["id"] for item in children.json()["items"]] == [column.id]
    page = transport.get(
        "/application/assets",
        headers=headers,
        params={"source_system_id": table.source_system_id, "offset": 1, "limit": 1},
    )
    assert page.status_code == 200 and page.json()["total"] == 2
    assert len(page.json()["items"]) == 1
    beyond = transport.get(
        "/application/assets",
        headers=headers,
        params={"source_system_id": table.source_system_id, "offset": 2},
    )
    assert beyond.json()["total"] == 2 and beyond.json()["items"] == []


def test_effective_domain_overrides_source_default_and_excluded_assets_stay_hidden(
    world, transport, inventory
):
    # Per-Asset governance, not a shared Source default, determines what names, counts and details are readable.
    _product, table, column, _application, headers = inventory
    other = Domain(
        name=uuid4().hex, description="", functional_owner_id=world.requester.id
    )
    world.db.add(other)
    world.db.flush()
    column.data_domain_id = other.id
    world.db.commit()
    response = transport.get(
        "/application/assets",
        headers=headers,
        params={"source_system_id": table.source_system_id},
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert (
        transport.get(f"/application/assets/{column.id}", headers=headers).status_code
        == 404
    )
    assert (
        transport.get(f"/application/assets/{2**31 - 1}", headers=headers).status_code
        == 404
    )
    world.db.execute(
        update(Asset).where(Asset.id == table.id).values(scan_eligible=False)
    )
    world.db.commit()
    assert (
        transport.get(f"/application/assets/{table.id}", headers=headers).status_code
        == 404
    )
    assert (
        transport.get(
            "/application/assets",
            headers=headers,
            params={"source_system_id": table.source_system_id},
        ).json()["total"]
        == 0
    )


def test_catalog_inventory_filter_includes_imported_tables_and_their_children(
    world, transport, inventory
):
    # The catalog ID returned by scan-scope reaches retained descendants without relying on names or URI syntax.
    _product, table, column, _application, headers = inventory
    now = datetime.now()
    root = DiscoveredContainer(
        source_system_id=table.source_system_id,
        kind="catalog",
        name="Catalog",
        canonical_identity=uuid4().hex,
        qualified_name="catalog://example",
        first_seen_at=now,
        last_seen_at=now,
        enumeration_complete=True,
    )
    world.db.add(root)
    world.db.flush()
    schema = DiscoveredContainer(
        source_system_id=table.source_system_id,
        parent_id=root.id,
        kind="schema",
        name="Schema",
        canonical_identity=uuid4().hex,
        qualified_name="catalog://example/schema",
        first_seen_at=now,
        last_seen_at=now,
        enumeration_complete=True,
    )
    world.db.add(schema)
    world.db.flush()
    imported = DiscoveredContainer(
        source_system_id=table.source_system_id,
        parent_id=schema.id,
        kind="table",
        name=table.name,
        canonical_identity=uuid4().hex,
        qualified_name=table.external_qualified_name,
        imported_asset_id=table.id,
        first_seen_at=now,
        last_seen_at=now,
        enumeration_complete=True,
    )
    world.db.add(imported)
    world.db.commit()
    response = transport.get(
        "/application/assets", headers=headers, params={"catalog_id": root.id}
    )
    assert response.status_code == 200, response.text
    assert {item["id"] for item in response.json()["items"]} == {table.id, column.id}
    assert (
        transport.get(
            "/application/assets", headers=headers, params={"catalog_id": 2**31 - 1}
        ).json()["total"]
        == 0
    )
    # Schema inventory alone is not imported catalog metadata and therefore not an Asset result.
    assert all(item["asset_type"] != "schema" for item in response.json()["items"])


def test_product_usage_is_bounded_and_duplicate_labels_remain_distinct(
    world, transport, inventory
):
    # A heavily reused family cannot make a single Asset response unbounded; totals reveal omitted authorized context.
    product, table, _column, _application, headers = inventory
    for index in range(22):
        entry = DataProduct(
            family_id=product.family_id,
            environment=f"environment-{index}",
            major_version=1,
            name=product.name,
            definition=product.definition,
            type=product.type,
            update_frequency=product.update_frequency,
            domain_id=product.domain_id,
            data_product_owner_id=product.data_product_owner_id,
            certification_status=False,
            status="build",
        )
        world.db.add(entry)
        world.db.flush()
        world.db.add(DataProductAsset(data_product_id=entry.id, asset_id=table.id))
    world.db.commit()
    response = transport.get(f"/application/assets/{table.id}", headers=headers)
    assert response.status_code == 200, response.text
    item = response.json()
    assert item["products_total"] == 23 and len(item["products"]) == 20
    assert len({entry["id"] for entry in item["products"]}) == 20
    assert {entry["name"] for entry in item["products"]} == {product.name}


def test_unavailable_assets_remain_discoverable_with_explicit_publication_blockers(
    world, transport, inventory
):
    # A completed scan can retain missing records; discovery must not falsely label them ready for publication.
    _product, table, _column, _application, headers = inventory
    table.status = "missing"
    world.db.commit()
    response = transport.get(f"/application/assets/{table.id}", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "missing"
    assert not response.json()["programmatic_publication_eligible"]
    assert response.json()["publication_blockers"]


def test_foreign_product_usage_and_family_identity_are_not_disclosed(
    world, transport, inventory
):
    # Governance drift must not expose another domain's Product metadata, even while the retained claim still reserves the table.
    product, table, _column, _application, headers = inventory
    other = Domain(
        name=uuid4().hex, description="", functional_owner_id=world.requester.id
    )
    world.db.add(other)
    world.db.flush()
    product.domain_id = other.id
    world.db.commit()
    response = transport.get(f"/application/assets/{table.id}", headers=headers)
    assert response.status_code == 200, response.text
    item = response.json()
    assert item["family_claimed"] and not item["available_for_new_product"]
    assert item["products"] == [] and item["products_total"] == 0
    assert item["claimed_family_public_id"] is None
    assert (
        product.family_public_id not in response.text
        and product.name not in response.text
    )


def test_cross_source_qualified_name_ambiguity_blocks_publication_selection(
    world, transport, inventory
):
    # Publication matches globally by exact Qualified Name, so a second Source identity must not be reported as ready.
    _product, table, _column, _application, headers = inventory
    source = SourceSystem(
        code=uuid4().hex,
        name="Another Source",
        source_type="mysql",
        data_domain_id=table.effective_domain_id,
        is_active=True,
    )
    world.db.add(source)
    world.db.flush()
    duplicate = Asset(
        name="Duplicate identifier",
        asset_type_id=table.asset_type_id,
        status="active",
        source_system_id=source.id,
        external_qualified_name=table.external_qualified_name,
    )
    world.db.add(duplicate)
    world.db.commit()
    response = transport.get(f"/application/assets/{table.id}", headers=headers)
    assert response.status_code == 200, response.text
    assert not response.json()["programmatic_publication_eligible"]
    assert response.json()["publication_blockers"] == [
        "Publication requires a unique, nonempty exact Qualified Name."
    ]
    assert duplicate.name not in response.text


def test_real_application_authentication_does_not_fall_back_to_owner_cookie(
    world, transport, inventory
):
    # A human UI session never acquires the application's metadata access and a bad bearer never falls back to it.
    _product, table, _column, application, headers = inventory
    login(transport, world.requester)
    assert transport.get("/application/assets").status_code == 401
    assert (
        transport.get(
            "/application/assets", headers={"Authorization": "Bearer invalid"}
        ).status_code
        == 401
    )
    application.enabled = False
    world.db.commit()
    assert (
        transport.get(f"/application/assets/{table.id}", headers=headers).status_code
        == 401
    )
