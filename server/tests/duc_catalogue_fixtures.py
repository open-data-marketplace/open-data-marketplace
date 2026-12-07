"""Small real catalogue fixtures shared by submission and existing DUC regression tests."""

from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.attribute_values import make_rows
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.connectors.mysql.mapping import qualified_name as mysql_name
from app.data_products.model import DataProduct, DataProductAsset
from app.source_systems.model import SourceSystem
from app.unity_catalog.connector.mapping import qualified_name as unity_name


@dataclass
class Catalogue:
    # Test expectations retain stable identities instead of inferring relationships from array positions.
    sources: list[SourceSystem]
    tables: list[Asset]
    columns: list[list[Asset]]
    namespaces: list[Asset]


def ensure_product_metadata(db: Session, products: list[DataProduct]) -> None:
    # Legacy success scenarios now need real physical metadata, while read-only historical fixtures remain unchanged.
    missing = [
        product
        for product in products
        if db.scalar(
            select(DataProductAsset.id)
            .where(DataProductAsset.data_product_id == product.id)
            .limit(1)
        )
        is None
    ]
    if missing:
        populate_products(db, missing)


def populate_products(
    db: Session,
    products: list[DataProduct],
    *,
    representative: bool = False,
    all_unity: bool = False,
) -> Catalogue:
    # Existing submission tests now provide actual requestable metadata; historical contracts can still be built without it.
    key = uuid4().hex
    types = {kind.code: kind for kind in db.scalars(select(AssetType))}
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert contains is not None
    native = db.scalar(
        select(AssetAttributeType).where(
            AssetAttributeType.asset_type_id == types["column"].id,
            AssetAttributeType.code == "native_type",
        )
    )
    nullable = db.scalar(
        select(AssetAttributeType).where(
            AssetAttributeType.asset_type_id == types["column"].id,
            AssetAttributeType.code == "nullable",
        )
    )
    if native is None:
        native = AssetAttributeType(
            asset_type_id=types["column"].id,
            code="native_type",
            name="Physical type",
            data_type="text",
        )
        db.add(native)
    if nullable is None:
        nullable = AssetAttributeType(
            asset_type_id=types["column"].id,
            code="nullable",
            name="Nullable",
            data_type="boolean",
        )
        db.add(nullable)
    db.flush()
    sources, tables, columns, namespaces = [], [], [], []
    for product_index, product in enumerate(products):
        unity = representative and (product_index == 0 or all_unity)
        source = SourceSystem(
            code=f"odcs-{key}-{product_index}",
            name=f"ODCS source {key}-{product_index}",
            source_type="databricks_unity_catalog" if unity else "mysql",
            environment="prod" if product_index == 0 else "test",
            data_domain_id=product.domain_id,
        )
        db.add(source)
        db.flush()
        sources.append(source)
        count = (3 if product_index == 0 else 2) if representative else 1
        for table_index in range(count):
            table_name = "customer_profile" if table_index < 2 else "transactions"
            catalog = "prod" if table_index != 1 else "finance"
            namespace_names = (catalog, "customer") if unity else (f"db_{table_index}",)
            qualified = unity_name if unity else mysql_name
            previous = None
            for index, name in enumerate(namespace_names):
                uri = qualified(source.code, *namespace_names[: index + 1])
                parent = next(
                    (
                        asset
                        for asset in namespaces
                        if asset.external_qualified_name == uri
                    ),
                    None,
                )
                if parent is None:
                    parent = Asset(
                        name=name,
                        asset_type=types[
                            "catalog"
                            if unity and index == 0
                            else "schema"
                            if unity
                            else "database"
                        ],
                        source_system_id=source.id,
                        external_qualified_name=uri,
                    )
                    db.add(parent)
                    db.flush()
                    namespaces.append(parent)
                    if previous is not None:
                        db.add(
                            AssetRelationship(
                                source_asset_id=previous.id,
                                target_asset_id=parent.id,
                                relationship_type_id=contains.id,
                            )
                        )
                previous = parent
            table = Asset(
                name=table_name,
                display_name="Customer profile",
                description="Actual requested table",
                asset_type=types[
                    "view"
                    if representative and product_index == 1 and table_index == 1
                    else "table"
                ],
                source_system_id=source.id,
                external_qualified_name=qualified(
                    source.code, *namespace_names, table_name
                ),
                metadata_json={
                    "cloud": "azure",
                    "workspace_id": "workspace-a",
                    "metastore_id": "metastore-a",
                }
                if unity
                else {},
            )
            db.add(table)
            db.flush()
            assert previous is not None
            db.add(
                AssetRelationship(
                    source_asset_id=previous.id,
                    target_asset_id=table.id,
                    relationship_type_id=contains.id,
                )
            )
            db.add(DataProductAsset(data_product_id=product.id, asset_id=table.id))
            table_columns = []
            for column_index, native_type in enumerate(
                (
                    "BIGINT",
                    "VARCHAR(40)",
                    "DECIMAL(12,2)",
                    "BOOLEAN",
                    "DATE",
                    "TIMESTAMP",
                    "DOUBLE",
                    "INT",
                )[: 8 if representative else 2]
            ):
                column = Asset(
                    name=f"column_{column_index}",
                    description="Discovered source column",
                    asset_type=types["column"],
                    source_system_id=source.id,
                    external_qualified_name=qualified(
                        source.code,
                        *namespace_names,
                        table_name,
                        f"column_{column_index}",
                    ),
                )
                db.add(column)
                db.flush()
                table_columns.append(column)
                db.add(
                    AssetRelationship(
                        source_asset_id=table.id,
                        target_asset_id=column.id,
                        relationship_type_id=contains.id,
                    )
                )
                # The existing classification engine propagates Product membership directly to mapped view columns.
                if table.asset_type.code == "view":
                    db.add(
                        DataProductAsset(data_product_id=product.id, asset_id=column.id)
                    )
                # Write each physical value to the storage column declared by its metamodel definition.
                for definition, value in (
                    (native, native_type),
                    (nullable, bool(column_index % 2)),
                ):
                    for row in make_rows(
                        definition.id,
                        column.asset_type_id,
                        definition.data_type,
                        [value],
                    ):
                        row.asset_id = column.id
                        db.add(row)
            tables.append(table)
            columns.append(table_columns)
    db.flush()
    return Catalogue(sources, tables, columns, namespaces)
