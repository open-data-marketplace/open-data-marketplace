"""Create disposable UI Products through the same approval and publication services."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.connectors.models import DiscoveredAsset, DiscoveryEnumeration
from app.core.config import application_environment
from app.data_products import publication_service, service
from app.data_products.model import DataProduct
from app.data_products.schemas import DataProductCreate, DataProductUpdate
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.scan_service import upsert_discovered_container
from app.users.model import User


def _create_fixture_output(data: DataProductCreate, db: Session, owner: User) -> Asset:
    # A disposable Product needs an actual typed schema governed by its own Data Domain.
    types = {
        row.code: row
        for row in db.scalars(
            select(AssetType).where(AssetType.code.in_(("table", "column")))
        )
    }
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    if set(types) != {"table", "column"} or contains is None:
        raise RuntimeError("Apply catalog migrations before preparing UI Products")
    source = SourceSystem(
        code=f"ui-fixture-{uuid4().hex}",
        name=f"{data.name} fixture Source",
        source_type="mysql",
        data_domain_id=data.domain_id,
    )
    db.add(source)
    db.flush()
    qualified_name = f"mysql://ui-fixture/{uuid4().hex}/output"
    provenance = {
        "key": "ui-product-fixture",
        "observation_kind": "declared_synthetic_metadata",
        "remote_scan": False,
    }
    table = Asset(
        name=f"{data.name} output",
        asset_type_id=types["table"].id,
        data_owner_id=owner.id,
        source_system_id=source.id,
        origin="manual",
        external_qualified_name=qualified_name,
        metadata_json={
            "primary_key": None,
            "foreign_keys": [],
            "indexes": [],
            "constraints": [],
            "fixture_provenance": provenance,
        },
    )
    column = Asset(
        name="id",
        asset_type_id=types["column"].id,
        data_owner_id=owner.id,
        source_system_id=source.id,
        origin="manual",
        external_qualified_name=f"{qualified_name}/id",
        metadata_json={
            "native_type": "integer",
            "data_type": "integer",
            "nullable": False,
            "ordinal_position": 1,
            "constraints": [],
            "fixture_provenance": provenance,
        },
    )
    db.add_all([table, column])
    db.flush()
    db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=table.id,
            target_asset_id=column.id,
        )
    )
    db.flush()

    # Evidence describes the fully persisted local declaration, never an invented remote scan.
    now = datetime.now(UTC).replace(tzinfo=None)
    enumeration = DiscoveryEnumeration(
        container_identity=qualified_name,
        asset_type_codes=("column",),
        status="complete",
    )
    run = SourceSystemSyncRun(
        source_system_id=source.id,
        trigger_type="manual",
        job_kind="sync",
        status="succeeded",
        started_at=now,
        completed_at=now,
        assets_discovered=2,
        tables_discovered=1,
        columns_discovered=1,
        scope_json={
            "requested": {"include_tables": True, "include_columns": True},
            "effective": {"include_tables": True, "include_columns": True},
            "enumerations": [enumeration.model_dump(mode="json")],
            "fixture_provenance": {
                **provenance,
                "column_asset_ids": [column.id],
            },
        },
    )
    db.add(run)
    db.flush()
    receipt = upsert_discovered_container(
        db,
        source.id,
        run.id,
        now,
        DiscoveredAsset(
            asset_type_code="table",
            name=table.name,
            external_qualified_name=qualified_name,
            metadata_json=table.metadata_json,
        ),
        [],
        asset=table,
    )
    upsert_discovered_container(
        db,
        source.id,
        run.id,
        now,
        DiscoveredAsset(
            asset_type_code="column",
            name=column.name,
            external_qualified_name=f"{qualified_name}/id",
            parent_external_qualified_name=qualified_name,
            metadata_json=column.metadata_json,
        ),
        [],
        asset=column,
        parent=table,
    )
    receipt.enumeration_complete = True
    db.flush()
    return table


def create_ui_product(
    data: DataProductCreate, db: Session, owner: User, publisher: User
) -> DataProduct:
    if application_environment() == "PRODUCTION" or not (
        db.get_bind().engine.url.database or ""
    ).endswith("_test"):
        raise RuntimeError("UI Product fixtures require an isolated *_test database")
    if data.data_product_owner_id != owner.id:
        raise RuntimeError("The fixture Owner must explicitly create their own Product")
    with publication_service.publication_operation(db):
        outputs = data.exposed_asset_ids
        if data.status == "published" and outputs is None:
            asset = _create_fixture_output(data, db, owner)
            outputs = [asset.id]
        working = DataProductCreate.model_validate(
            {
                **data.model_dump(),
                "status": "build" if data.status == "published" else data.status,
                "certification_status": False,
                "exposed_asset_ids": outputs,
            }
        )
        product = service.create_data_product(working, db, owner, commit=False)
        return service.update_data_product(
            product.id,
            DataProductUpdate(
                status=data.status, certification_status=data.certification_status
            ),
            db,
            publisher,
            commit=False,
        )
