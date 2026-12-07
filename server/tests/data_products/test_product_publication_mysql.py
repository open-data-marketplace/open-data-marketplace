"""Publication prerequisites are checked against the isolated PostgreSQL catalogue."""

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.assets.model import Asset, AssetType
from app.data_products import service
from app.data_products.model import DataProductAsset
from app.data_products.review_model import DataProductReview
from app.data_products.review_read import read_reviews
from app.data_products.schemas import (
    DataProductOwnershipAcknowledgement,
    DataProductUpdate,
)
from app.source_systems.model import SourceSystem
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence_tests
from tests.publication_fixture import complete_fixture_output_inventory

world = persistence_tests.world
pytestmark = persistence_tests.pytestmark


def test_publication_requires_persisted_asset_and_current_owner_acknowledgment(world):
    # Keep this workflow inside the fixture's isolated test transaction.
    world.requester.role = "admin"
    product = world.products[0]
    product.status = "build"
    product.ownership_acknowledged = False
    world.db.commit()
    data = DataProductUpdate(
        name=product.name,
        definition=product.definition,
        type=product.type,
        status="published",
        update_frequency=product.update_frequency,
        data_product_owner_id=product.data_product_owner_id,
        domain_id=product.domain_id,
        certification_status=product.certification_status,
    )
    with pytest.raises(HTTPException) as blocked:
        service.update_data_product(product.id, data, world.db, world.requester)
    assert blocked.value.status_code == 422
    assert "Link at least one data asset" in blocked.value.detail
    assert "acknowledge ownership" in blocked.value.detail
    assert product.status == "build"

    # Linking an Asset satisfies only the data requirement, not ownership acceptance.
    asset_type = world.db.scalar(select(AssetType).where(AssetType.code == "table"))
    assert asset_type is not None
    # A publishable output inherits the Product’s exact Data Domain through its Source.
    source = SourceSystem(
        code=uuid4().hex,
        name="Publication test Source",
        source_type="mysql",
        data_domain_id=product.domain_id,
    )
    world.db.add(source)
    world.db.flush()
    asset = Asset(
        source_system_id=source.id,
        asset_type_id=asset_type.id,
        name="Publication test asset",
        external_qualified_name=f"mysql://publication/{uuid4().hex}/table",
        metadata_json={
            "primary_key": None,
            "foreign_keys": [],
            "indexes": [],
            "constraints": [],
        },
    )
    world.db.add(asset)
    world.db.flush()
    world.db.add(DataProductAsset(data_product_id=product.id, asset_id=asset.id))
    # Ownership is the only remaining prerequisite once the declared physical schema is complete.
    complete_fixture_output_inventory(world.db, asset)
    world.db.commit()
    with pytest.raises(HTTPException) as pending_owner:
        service.update_data_product(product.id, data, world.db, world.requester)
    assert "Link at least one data asset" not in pending_owner.value.detail
    assert "acknowledge ownership" in pending_owner.value.detail

    # The assigned owner's recorded acceptance completes publication readiness.
    service.acknowledge_ownership(
        product.id,
        DataProductOwnershipAcknowledgement(motivation="I own this data."),
        world.db,
        world.owner,
    )
    saved = service.update_data_product(product.id, data, world.db, world.requester)
    assert saved.status == "published"
    assert saved.current_published_version == "1.0.0"
    # Only the accepted publication queues this revision and its retained output schema.
    job = world.db.scalars(
        select(DataProductReview).where(DataProductReview.data_product_id == saved.id)
    ).one()
    assert (job.product_revision, job.published_version, job.status) == (
        saved.last_updated,
        "1.0.0",
        "queued",
    )
    tracked = read_reviews(
        world.db,
        saved,
        offset=0,
        limit=1,
        review_id=None,
        summary_only=True,
        published_version="1.0.0",
    )
    assert tracked.selected is not None and tracked.selected.id == job.id
    assert job.evidence["linked_assets"]
    schema = job.evidence["physical_asset_structure"]
    assert isinstance(schema, dict) and isinstance(schema["schema"], list)
    assert any(
        isinstance(item, dict) and item["type"] == "column" for item in schema["schema"]
    )
    world.db.expire_all()
    assert service.get_data_product_or_404(product.id, world.db).status == "published"
