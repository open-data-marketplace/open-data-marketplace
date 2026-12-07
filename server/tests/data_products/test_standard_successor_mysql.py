"""Standard creation uses the existing validated, family-locked major proposal workflow."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_products import detail_service, service, successor_service
from app.data_products import publication_service as publishing
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_products.publication_schemas import UiPublicationRequest
from app.data_products.schemas import (
    DataProductCreate,
    DataProductOwnershipAcknowledgement,
    DataProductUpdate,
)
from app.main import app
from app.users.model import User
from tests.data_products.test_product_publications_mysql import catalog, publish
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world
from tests.data_products.test_published_membership_guards_mysql import race_catalogue


def payload(product, **changes):
    # Clients supply authored fields and a major entry ID, never family or calculated version.
    return {
        "name": "A separately authored successor",
        "definition": "A new business purpose",
        "type": product.type,
        "update_frequency": product.update_frequency,
        "domain_id": product.domain_id,
        "data_product_owner_id": product.data_product_owner_id,
        "certification_status": False,
        "predecessor_id": product.id,
        **changes,
    }


def create(world, product, **changes):
    # The same application entry point serves trusted UI and REST creation adapters.
    return service.create_data_product(
        DataProductCreate(**payload(product, **changes)),
        world.db,
        world.requester,
        channel="api",
    )


@pytest.mark.parametrize(
    "path,method",
    [("/data-products", "programmatic"), ("/data-products/ui-creations", "steward_ui")],
)
def test_standard_create_stages_fresh_major_without_mutating_predecessor(
    world, path, method
):
    # A new major gets its own unpublished identity and explicit subset; predecessor consumers stay put.
    product, table, column, doc = catalog(world)
    first = publish(world, product, doc)
    original_contract_products = [
        link.data_product_id for link in world.contract.data_products
    ]
    app.dependency_overrides[get_db] = lambda: world.db
    app.dependency_overrides[get_current_user] = lambda: world.requester
    try:
        with TestClient(app) as client:
            response = client.post(
                path, json=payload(product, exposed_asset_ids=[table.id])
            )
            assert response.status_code == 201, response.text
            data = response.json()
            assert data["id"] != product.id
            assert data["predecessor_id"] == product.id
            assert data["family_id"] == product.family_id
            assert data["major_version"] == 2
            assert data["proposed_version"] == "2.0.0"
            assert data["current_published_version"] is None
            assert data["status"] == "build"
            assert data["publication_method"] == method
            assert (
                not data["ownership_acknowledged"] and not data["certification_status"]
            )
            conflict = client.post(path, json=payload(product))
            assert conflict.status_code == 409
            assert conflict.json()["detail"]["code"] == "SUCCESSOR_EXISTS"
            assert conflict.json()["detail"]["existing_successor"]["id"] == data["id"]
    finally:
        app.dependency_overrides.clear()
    assert set(
        world.db.scalars(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == data["id"]
            )
        )
    ) == {table.id}
    assert set(
        world.db.scalars(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
    ) == {table.id, column.id}
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataProductRelease)
            .where(DataProductRelease.data_product_id == data["id"])
        )
        == 0
    )
    assert [
        link.data_product_id for link in world.contract.data_products
    ] == original_contract_products
    assert world.db.get(DataProductRelease, first.id).version == "1.0.0"


def test_patch_minor_predecessor_still_proposes_next_major_and_requires_fresh_ack(
    world,
):
    # Published minor/patch history never causes a successor to skip the immediate next major.
    product, table, _column, doc = catalog(world)
    publish(world, product, doc)
    for version, previous in [
        ("1.1.0", "1.0.0"),
        ("1.2.0", "1.1.0"),
        ("1.3.0", "1.2.0"),
        ("1.3.1", "1.3.0"),
        ("1.3.2", "1.3.1"),
    ]:
        later = deepcopy(doc)
        later["version"] = version
        later["description"]["purpose"] = version
        publish(world, product, later, expected=previous)
    successor = create(world, product, exposed_asset_ids=[table.id])
    assert successor.proposed_version == "2.0.0"
    request = UiPublicationRequest(version="2.0.0")
    blocked = publishing.validate_ui_publication(
        successor.id, request, world.db, world.requester
    )
    assert not blocked.ready_to_publish
    assert any(issue.code == "OWNER_ACKNOWLEDGEMENT" for issue in blocked.warnings)
    service.acknowledge_ownership(
        successor.id,
        DataProductOwnershipAcknowledgement(
            motivation="Accept responsibility for this new major."
        ),
        world.db,
        world.owner,
    )
    preview = publishing.validate_ui_publication(
        successor.id, request, world.db, world.requester
    )
    release = publishing.publish_ui(
        successor.id,
        request.model_copy(
            update={"confirmed": True, "expected_revision": preview.expected_revision}
        ),
        world.db,
        world.requester,
    )
    assert release.version == "2.0.0"
    stored = world.db.get(DataProductRelease, release.id)
    assert stored is not None and stored.declaration["version"] == "2.0.0"
    viewed = detail_service.release_yaml(
        successor.id, "2.0.0", world.db, world.requester
    )
    assert viewed.generated and viewed.yaml_text and "2.0.0" in viewed.yaml_text
    world.db.refresh(successor)
    assert successor.proposed_version is None
    assert successor.publication_method == "programmatic"
    third = create(world, successor, exposed_asset_ids=[table.id])
    assert third.major_version == 3 and third.proposed_version == "3.0.0"
    assert third.predecessor_id == successor.id
    assert product.current_published_version == "1.3.2"


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"status": "published"}, "SUCCESSOR_PROPOSAL_REQUIRED"),
        ({"certification_status": True}, "SUCCESSOR_PROPOSAL_REQUIRED"),
        ({"domain_id": 999999}, "TARGET_IDENTITY"),
        ({"data_product_owner_id": 999999}, "TARGET_IDENTITY"),
    ],
)
def test_invalid_successor_leaves_no_partial_entry(world, changes, code):
    # Failed identity/approval validation cannot create a release, membership or orphan major.
    product, _table, _column, doc = catalog(world)
    publish(world, product, doc)
    with pytest.raises(HTTPException) as rejected:
        create(world, product, **changes)
    assert (
        TypeAdapter(dict[str, JsonValue]).validate_python(rejected.value.detail)["code"]
        == code
    )
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataProduct)
            .where(DataProduct.predecessor_id == product.id)
        )
        == 0
    )


def test_predecessor_eligibility_search_and_authority(world):
    # Picker filtering occurs before pagination and uses real releases and publishing responsibility.
    product, table, _column, doc = catalog(world)
    assert (
        successor_service.list_predecessors(
            world.db, world.requester, search=product.name, offset=0, limit=1
        ).total
        == 0
    )
    world.db.commit()
    with pytest.raises(HTTPException) as rejected:
        create(world, product)
    assert (
        TypeAdapter(dict[str, JsonValue]).validate_python(rejected.value.detail)["code"]
        == "PREDECESSOR_NOT_PUBLISHED"
    )
    publish(world, product, doc)
    found = successor_service.list_predecessors(
        world.db, world.requester, search=product.name, offset=0, limit=1
    )
    assert found.total == 1 and found.items[0].proposed_version == "2.0.0"
    assert found.items[0].current_published_version == "1.0.0"
    assert (
        successor_service.list_predecessors(
            world.db, world.requester, search=product.name, offset=1, limit=1
        ).items
        == []
    )
    world.requester.role = "guest"
    world.db.commit()
    assert (
        successor_service.list_predecessors(
            world.db, world.requester, search=product.name, offset=0, limit=1
        ).total
        == 0
    )
    with pytest.raises(HTTPException) as unauthorized:
        create(world, product)
    assert unauthorized.value.status_code == 403
    world.requester.role = "admin"
    # A new major selects Table outputs rather than copying legacy Column memberships.
    create(world, product, exposed_asset_ids=[table.id])
    assert (
        successor_service.list_predecessors(
            world.db, world.requester, search=product.name, offset=0, limit=1
        ).total
        == 0
    )


def test_unrelated_family_asset_does_not_create_partial_successor(world):
    # Family-exclusive outputs are enforced through the shared declaration resolver.
    product, table, _column, doc = catalog(world)
    publish(world, product, doc)
    other = world.products[1]
    assert table.external_qualified_name is not None
    foreign = Asset(
        name="Foreign output",
        asset_type_id=table.asset_type_id,
        external_qualified_name=table.external_qualified_name + "/foreign",
    )
    world.db.add(foreign)
    world.db.flush()
    world.db.add(DataProductAsset(data_product_id=other.id, asset_id=foreign.id))
    world.db.commit()
    with pytest.raises(HTTPException) as rejected:
        create(world, product, exposed_asset_ids=[foreign.id])
    assert rejected.value.status_code in (409, 422)
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataProduct)
            .where(DataProduct.predecessor_id == product.id)
        )
        == 0
    )


def test_concurrent_standard_creates_share_one_family_lock(mysql_catalogue):
    # Two independent sessions cannot create duplicate proposals or silently jump to a later major.
    isolated, _config = mysql_catalogue
    with Session(isolated, expire_on_commit=False) as db:
        product_id, table_id, _column_id, actor_id = race_catalogue(db)
        product = db.get(DataProduct, product_id)
        actor = db.get(User, actor_id)
        assert product is not None and actor is not None

        service.update_data_product(
            product_id, DataProductUpdate(status="published"), db, actor
        )
        # Both competing proposals declare the same eligible Table subset.
        data = DataProductCreate(**payload(product, exposed_asset_ids=[table_id]))
    barrier = Barrier(2)

    def attempt():
        # Both requests start with the same user selection before contending on the family.
        with Session(isolated, expire_on_commit=False) as db:
            actor = db.get(User, actor_id)
            assert actor is not None
            barrier.wait(timeout=10)
            try:
                return service.create_data_product(data, db, actor, channel="api").id
            except HTTPException as error:
                db.rollback()
                return TypeAdapter(dict[str, JsonValue]).validate_python(error.detail)[
                    "code"
                ]

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: attempt(), range(2)))
    assert results.count("SUCCESSOR_EXISTS") == 1
    with Session(isolated) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(DataProduct)
                .where(DataProduct.predecessor_id == product_id)
            )
            == 1
        )
