"""Build genuine immutable publications for disposable catalogue test records."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.connectors.models import DiscoveredAsset, DiscoveryEnumeration
from app.data_products import publication_service
from app.data_products.model import DataProduct, DataProductAsset
from app.data_products.publication_schemas import (
    PublicationRequest,
    PublicationValidation,
    ReleaseResponse,
)
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_service import upsert_discovered_container
from app.users.model import User


def validate_fixture_publication(
    request: PublicationRequest, db: Session, actor: User
) -> PublicationValidation:
    # Human fixture declarations may include existing Columns, matching the steward UI publication route.
    return publication_service.validate_publication(
        request, db, actor, programmatic=False
    )


def complete_fixture_output_inventory(
    db: Session, table: Asset, *, allow_empty: bool = False
) -> None:
    # Fixture publications declare a real typed schema, never treat an unknown population as empty.
    assert (db.get_bind().engine.url.database or "").endswith("_test")
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
    assert contains is not None and column_type is not None
    columns = list(
        db.scalars(
            select(Asset)
            .join(AssetRelationship, AssetRelationship.target_asset_id == Asset.id)
            .where(
                AssetRelationship.source_asset_id == table.id,
                AssetRelationship.relationship_type_id == contains.id,
            )
            .order_by(Asset.id)
        )
    )
    if not columns and not allow_empty:
        column = Asset(
            name="id",
            asset_type_id=column_type.id,
            source_system_id=table.source_system_id,
            origin="manual",
            external_qualified_name=f"{table.external_qualified_name}/id",
            metadata_json={
                "native_type": "integer",
                "data_type": "integer",
                "nullable": False,
                "ordinal_position": 1,
                "constraints": [],
            },
        )
        db.add(column)
        db.flush()
        db.add(
            AssetRelationship(
                relationship_type_id=contains.id,
                source_asset_id=table.id,
                target_asset_id=column.id,
            )
        )
        db.flush()
        columns = [column]
    for column in columns:
        # Existing fixture columns must already have publication-grade metadata; do not repair unknown schemas.
        assert column.asset_type.code == "column"
        assert column.source_system_id == table.source_system_id
        metadata = column.metadata_json or {}
        assert isinstance(metadata.get("native_type"), str)
        assert isinstance(metadata.get("nullable"), bool)
    assert table.source_system_id is not None and table.external_qualified_name
    # Moving a fixture output cannot leave a second inventory identity pointing at the same Asset.
    by_id = {asset.id: asset for asset in (table, *columns)}
    obsolete = []
    for previous in db.scalars(
        select(DiscoveredContainer).where(
            DiscoveredContainer.imported_asset_id.in_(by_id)
        )
    ):
        assert previous.imported_asset_id is not None
        asset = by_id[previous.imported_asset_id]
        if (
            previous.source_system_id == asset.source_system_id
            and previous.qualified_name == asset.external_qualified_name
        ):
            continue
        previous_run = db.get(SourceSystemSyncRun, previous.discovery_run_id)
        assert previous_run is not None
        provenance = (previous_run.scope_json or {}).get("fixture_provenance")
        assert isinstance(provenance, dict)
        assert provenance.get("key") == "publication-test-fixture"
        obsolete.append(previous)
    # Inventory containment is restrictive, so retire children before their old Table receipt.
    for previous in sorted(obsolete, key=lambda item: item.kind != "column"):
        db.delete(previous)
        db.flush()
    now = datetime.now(UTC).replace(tzinfo=None)
    enumeration = DiscoveryEnumeration(
        container_identity=table.external_qualified_name,
        asset_type_codes=("column",),
        status="complete",
    )
    run = SourceSystemSyncRun(
        source_system_id=table.source_system_id,
        job_kind="sync",
        trigger_type="manual",
        status="succeeded",
        started_at=now,
        completed_at=now,
        scope_json={
            "effective": {"include_tables": True, "include_columns": True},
            "enumerations": [enumeration.model_dump(mode="json")],
            "fixture_provenance": {
                "key": "publication-test-fixture",
                "observation_kind": "declared_synthetic_metadata",
                "remote_scan": False,
                "column_asset_ids": [column.id for column in columns],
            },
        },
    )
    db.add(run)
    db.flush()
    receipt = upsert_discovered_container(
        db,
        table.source_system_id,
        run.id,
        now,
        DiscoveredAsset(
            name=table.name,
            asset_type_code="view" if table.asset_type.code == "view" else "table",
            external_qualified_name=table.external_qualified_name,
            external_id=table.external_id,
            metadata_json=table.metadata_json,
        ),
        [],
        asset=table,
    )
    for column in columns:
        assert column.external_qualified_name
        upsert_discovered_container(
            db,
            table.source_system_id,
            run.id,
            now,
            DiscoveredAsset(
                name=column.name,
                asset_type_code="column",
                external_qualified_name=column.external_qualified_name,
                external_id=column.external_id,
                parent_external_qualified_name=table.external_qualified_name,
                metadata_json=column.metadata_json,
            ),
            [],
            asset=column,
            parent=table,
        )
    receipt.enumeration_complete = True
    db.flush()


def reassign_fixture_output_source(
    db: Session, output: Asset, source: SourceSystem
) -> None:
    # A fixture source move includes its actual contained Columns and fresh source-scoped inventory.
    output.source_system_id = source.id
    contains = db.scalar(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == "contains")
    )
    for child in db.scalars(
        select(Asset)
        .join(AssetRelationship, AssetRelationship.target_asset_id == Asset.id)
        .where(
            AssetRelationship.source_asset_id == output.id,
            AssetRelationship.relationship_type_id == contains,
        )
    ):
        child.source_system_id = source.id
    db.flush()
    complete_fixture_output_inventory(db, output)


def publish_fixture(
    db: Session, product: DataProduct, *, actor: User | None = None
) -> ReleaseResponse:
    assert (db.get_bind().engine.url.database or "").endswith("_test")
    if actor is None:
        key = uuid4().hex
        actor = User(
            username=f"publisher-{key}",
            password="test",
            email=f"publisher-{key}@example.test",
            role="admin",
        )
        db.add(actor)
    product.ownership_acknowledged = True
    db.flush()
    if (
        db.scalar(
            select(DataProductAsset.id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
        is None
    ):
        table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        assert table_type is not None
        # A valid published output inherits the Product's exact domain from its Source System.
        source_key = uuid4().hex
        source = SourceSystem(
            code=f"publication-fixture-{source_key}",
            name=f"Publication fixture {source_key}",
            source_type="mysql",
            data_domain_id=product.domain_id,
        )
        db.add(source)
        db.flush()
        asset = Asset(
            name=f"Contract output {product.id}",
            asset_type_id=table_type.id,
            source_system_id=source.id,
            external_qualified_name=f"mysql://fixture/{uuid4().hex}/output",
            metadata_json={
                "primary_key": None,
                "foreign_keys": [],
                "indexes": [],
                "constraints": [],
            },
        )
        db.add(asset)
        db.flush()
        db.add(DataProductAsset(data_product_id=product.id, asset_id=asset.id))
        db.flush()
    outputs = list(
        db.scalars(
            select(Asset)
            .join(DataProductAsset)
            .join(AssetType)
            .where(
                DataProductAsset.data_product_id == product.id,
                AssetType.code.in_(("table", "view")),
            )
        )
    )
    for output in outputs:
        complete_fixture_output_inventory(db, output)
    return publication_service.publish_product_state(product, db, actor)
