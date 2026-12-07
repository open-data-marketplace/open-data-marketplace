"""Published interfaces retain dependencies across every shared membership mutation path."""

import asyncio
from copy import deepcopy

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from fastmcp.tools import FunctionTool
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError

from app.assets import service as asset_service
from app.assets.model import Asset
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_products import publication_service as publishing
from app.data_products import service
from app.data_products.membership import (
    REMOVAL_FORBIDDEN_CODE,
    require_asset_removal_allowed,
    stage_memberships,
)
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_products.publication_schemas import PublishRequest, UiPublicationRequest
from app.data_products.schemas import (
    DataProductOwnershipAcknowledgement,
    DataProductUpdate,
)
from app.main import app
from app.mcp import runtime
from tests.data_products.test_product_detail_mysql import stage
from tests.data_products.test_product_publications_mysql import catalog, publish
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world
from tests.publication_fixture import complete_fixture_output_inventory


def memberships(world, product):
    # Observe live membership independently of immutable release snapshots.
    return set(
        world.db.scalars(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
    )


def test_never_published_owner_can_unlink(world):
    # Working Products retain their existing authorized curation workflow.
    product, table, column, _doc = catalog(world)
    service.unlink_asset(product.id, column.id, world.db, world.requester)
    assert memberships(world, product) == {table.id}
    assert world.db.get(Asset, column.id) is not None


@pytest.mark.parametrize("lifecycle", ["published", "contained", "retired"])
@pytest.mark.parametrize("channel", ["steward_ui", "api", "mcp"])
def test_published_unlink_rejected_regardless_of_lifecycle_or_channel(
    world, lifecycle, channel
):
    # Neither publication route, consumer references nor a later status permits removing dependencies.
    product, table, column, doc = catalog(world, expose_columns=channel == "steward_ui")
    publish(world, product, doc, channel=channel)
    if lifecycle != "published":
        service.update_data_product(
            product.id, DataProductUpdate(status=lifecycle), world.db, world.requester
        )
    with pytest.raises(HTTPException) as rejected:
        service.unlink_asset(
            product.id,
            column.id if channel == "steward_ui" else table.id,
            world.db,
            world.requester,
        )
    assert rejected.value.status_code == 409
    assert (
        TypeAdapter(dict[str, JsonValue]).validate_python(rejected.value.detail)["code"]
        == REMOVAL_FORBIDDEN_CODE
    )
    assert memberships(world, product) == (
        {table.id, column.id} if channel == "steward_ui" else {table.id}
    )


def test_replacement_and_publication_removal_fail_before_additions(world):
    # Import-style replacement and declaration replacement must reject without partially claiming outputs.
    product, table, column, doc = catalog(world)
    original = publish(world, product, doc)
    assert table.external_qualified_name is not None
    extra = Asset(
        name="New output",
        asset_type_id=table.asset_type_id,
        # Membership changes keep the original publication’s governed Source.
        source_system_id=table.source_system_id,
        external_qualified_name=table.external_qualified_name + "/extra",
    )
    world.db.add(extra)
    complete_fixture_output_inventory(world.db, extra)
    world.db.commit()
    with pytest.raises(HTTPException) as rejected:
        stage_memberships(world.db, product, [table.id, extra.id], replace=True)
    assert (
        TypeAdapter(dict[str, JsonValue]).validate_python(rejected.value.detail)["code"]
        == REMOVAL_FORBIDDEN_CODE
    )
    assert extra.product_family_id is None
    assert memberships(world, product) == {table.id, column.id}
    for operation in [publishing.validate_ui_publication, publishing.publish_ui]:
        with pytest.raises(HTTPException) as rejected:
            operation(
                product.id,
                UiPublicationRequest(
                    version="1.1.0",
                    expected_current_version="1.0.0",
                    exposed_asset_ids=[table.id, extra.id],
                    confirmed=True,
                    expected_revision="0" * 64,
                ),
                world.db,
                world.requester,
            )
        assert (
            TypeAdapter(dict[str, JsonValue]).validate_python(rejected.value.detail)[
                "code"
            ]
            == REMOVAL_FORBIDDEN_CODE
        )
    assert product.current_published_version == original.version
    assert list(
        world.db.scalars(
            select(DataProductRelease.id).where(
                DataProductRelease.data_product_id == product.id
            )
        )
    ) == [original.id]


def test_rest_and_mcp_cannot_replace_published_memberships(world, monkeypatch):
    # A direct endpoint, unsupported replacement body and registered MCP adapter share the same boundary.
    product, table, column, doc = catalog(world)
    publish(world, product, doc)
    app.dependency_overrides[get_db] = lambda: world.db
    app.dependency_overrides[get_current_user] = lambda: world.requester
    try:
        with TestClient(app) as client:
            response = client.delete(f"/data-products/{product.id}/assets/{column.id}")
            assert response.status_code == 409
            assert response.json()["detail"]["code"] == REMOVAL_FORBIDDEN_CODE
            response = client.put(
                f"/data-products/{product.id}", json={"exposed_asset_ids": [table.id]}
            )
            assert response.status_code == 422
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
    replacement = deepcopy(doc)
    replacement["version"] = "1.1.0"
    replacement["outputPorts"][0]["customProperties"][0]["value"]["elements"].pop()

    async def authenticated(_name, _request, operation):
        # Supply the fixture's real publisher while retaining declaration and membership validation.
        return operation(world.db, world.requester)

    monkeypatch.setattr(runtime, "_execute", authenticated)
    tool = asyncio.run(runtime.mcp.get_tools())["data_product_publish"]
    assert isinstance(tool, FunctionTool)
    with pytest.raises(HTTPException) as rejected:
        asyncio.run(
            tool.fn(
                input=PublishRequest(
                    declaration=replacement,
                    data_product_id=product.id,
                    expected_current_version="1.0.0",
                    confirmed=True,
                )
            )
        )
    assert (
        TypeAdapter(dict[str, JsonValue]).validate_python(rejected.value.detail)["code"]
        == REMOVAL_FORBIDDEN_CODE
    )
    assert memberships(world, product) == {table.id, column.id}


@pytest.mark.parametrize("target", ["membership", "asset", "product"])
def test_database_bulk_and_cascade_deletions_cannot_erase_published_links(
    world, target
):
    # Administrative SQL and Asset cascades cannot bypass the application-level retention rule.
    product, table, column, doc = catalog(world)
    publish(world, product, doc)
    statement = {
        "membership": delete(DataProductAsset).where(
            DataProductAsset.data_product_id == product.id
        ),
        "asset": delete(Asset).where(Asset.id == column.id),
        "product": delete(DataProduct).where(DataProduct.id == product.id),
    }[target]
    with (
        pytest.raises(DBAPIError, match=REMOVAL_FORBIDDEN_CODE),
        world.db.begin_nested(),
    ):
        world.db.execute(statement)
    assert memberships(world, product) == {table.id, column.id}
    # The supported Asset deletion route archives without removing interface evidence.
    asset_service.archive_asset(column.id, world.db, world.requester)
    assert memberships(world, product) == {table.id, column.id}


def test_addition_creates_minor_release_and_new_major_subset_preserves_predecessor(
    world,
):
    # Compatible additions advance a release; a new major owns its subset without shrinking the predecessor.
    product, table, column, doc = catalog(world)
    first = publish(world, product, doc)
    assert table.external_qualified_name is not None
    extra = Asset(
        name="Additional table",
        asset_type_id=table.asset_type_id,
        # Membership changes keep the original publication’s governed Source.
        source_system_id=table.source_system_id,
        external_qualified_name=table.external_qualified_name + "/extra",
        metadata_json=deepcopy(table.metadata_json),
    )
    world.db.add(extra)
    complete_fixture_output_inventory(world.db, extra)
    world.db.commit()
    request = UiPublicationRequest(
        version="1.1.0",
        expected_current_version="1.0.0",
        exposed_asset_ids=[table.id, column.id, extra.id],
    )
    plan = publishing.validate_ui_publication(
        product.id, request, world.db, world.requester
    )
    result = publishing.publish_ui(
        product.id,
        request.model_copy(
            update={"confirmed": True, "expected_revision": plan.expected_revision}
        ),
        world.db,
        world.requester,
    )
    assert result.version == "1.1.0"
    assert (
        publishing.read_release(
            product.id, "1.0.0", world.db, world.requester
        ).declaration
        == first.declaration
    )
    proposal = stage(world, product, [table.id])
    successor = world.db.get(DataProduct, proposal.id)
    assert memberships(world, successor) == {table.id}
    assert memberships(world, product) == {table.id, column.id, extra.id}
    service.acknowledge_ownership(
        successor.id,
        DataProductOwnershipAcknowledgement(motivation="Accept this new interface"),
        world.db,
        world.owner,
    )
    initial = UiPublicationRequest(version="2.0.0")
    preview = publishing.validate_ui_publication(
        successor.id, initial, world.db, world.requester
    )
    publishing.publish_ui(
        successor.id,
        initial.model_copy(
            update={"confirmed": True, "expected_revision": preview.expected_revision}
        ),
        world.db,
        world.requester,
    )
    with pytest.raises(HTTPException):
        require_asset_removal_allowed(world.db, successor)
    assert memberships(world, product) == {table.id, column.id, extra.id}
