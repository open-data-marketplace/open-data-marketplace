"""Declared demo metadata establishes inventory evidence without pretending to scan a server."""

from collections.abc import Iterator
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.default_metamodel import seed_default_metamodel
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.connectors.models import (
    DiscoveredAsset,
    DiscoveryEnumeration,
    complete_column_population,
)
from app.domains.model import Domain
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.scan_model import DiscoveredContainer
from app.users.model import User
from scripts.seed_dap_technical_assets import (
    DOMAIN_ASSETS,
    SEED_KEY,
    _inventory_chain,
    _qualified_name,
    _seed_domain,
)


def test_synthetic_inventory_namespace_chain_uses_declared_containment() -> None:
    # Connector identities retain the declared Catalog and Schema containment.
    chains = {}
    for kind, name, identity, parent in (
        ("catalog", "catalog", "unity_catalog://source/catalog", None),
        (
            "schema",
            "schema",
            "unity_catalog://source/catalog/schema",
            "unity_catalog://source/catalog",
        ),
        (
            "table",
            "table",
            "unity_catalog://source/catalog/schema/table",
            "unity_catalog://source/catalog/schema",
        ),
        (
            "column",
            "id",
            "unity_catalog://source/catalog/schema/table/id",
            "unity_catalog://source/catalog/schema/table",
        ),
    ):
        item = DiscoveredAsset(
            asset_type_code=kind,
            name=name,
            external_qualified_name=identity,
            parent_external_qualified_name=parent,
        )
        chains[identity] = _inventory_chain(item, chains)
    chain = chains["unity_catalog://source/catalog/schema/table/id"]
    assert [item.kind for item in chain] == ["catalog", "schema"]
    assert chain[1].parent_identity == chain[0].canonical_identity


def test_synthetic_inventory_rejects_missing_parent_before_receipts() -> None:
    # Incomplete declarations cannot silently acquire a fabricated namespace chain.
    item = DiscoveredAsset(
        asset_type_code="column",
        name="id",
        external_qualified_name="unity_catalog://source/catalog/schema/table/id",
        parent_external_qualified_name="unity_catalog://source/catalog/schema/table",
    )
    with pytest.raises(RuntimeError, match="parent before its child"):
        _inventory_chain(item, {})


@pytest.fixture
def inventory_world(
    mysql_catalogue,
) -> Iterator[
    tuple[Session, Domain, SourceSystem, dict[str, AssetType], AssetRelationshipType]
]:
    # Parent runs these integration cases sequentially in its existing isolated PostgreSQL schema fixture.
    isolated, _config = mysql_catalogue
    with Session(bind=isolated, expire_on_commit=False, autoflush=False) as db:
        seed_default_metamodel(db.connection())
        suffix = uuid4().hex
        owner = User(username=suffix, password="unused", email=f"{suffix}@example.test")
        db.add(owner)
        db.flush()
        domain = Domain(
            name=suffix,
            description="Synthetic inventory test.",
            functional_owner_id=owner.id,
        )
        db.add(domain)
        db.flush()
        source = SourceSystem(
            code=suffix,
            name=suffix,
            source_type="databricks_unity_catalog",
            data_domain_id=domain.id,
        )
        db.add(source)
        db.flush()
        types = {row.code: row for row in db.scalars(select(AssetType))}
        contains = db.scalars(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "contains"
            )
        ).one()
        try:
            yield db, domain, source, types, contains
        finally:
            db.rollback()


def test_declared_inventory_supports_publication_and_preserves_rerun_identity(
    inventory_world,
) -> None:
    # Reference Products and the main inventory share connector-correct Schema containment.
    db, domain, source, types, contains = inventory_world
    definition = replace(
        DOMAIN_ASSETS[0],
        tables=DOMAIN_ASSETS[0].tables[:1],
        table_owner_indices=(),
        column_description_rate=0.0,
    )
    _seed_domain(
        db,
        definition,
        domain,
        source,
        [],
        types,
        contains,
    )
    receipts = list(
        db.scalars(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == source.id
            )
        )
    )
    original = {row.imported_asset_id: row.id for row in receipts}
    table = next(row for row in receipts if row.kind == "table")
    run = db.get_one(SourceSystemSyncRun, table.discovery_run_id)
    assert table.enumeration_complete
    assert run.status == "succeeded" and run.job_kind == "sync"
    assert run.scope_json["effective"]["include_columns"] is True
    provenance = run.scope_json["seed_provenance"]
    assert provenance["key"] == SEED_KEY and provenance["remote_scan"] is False
    assert provenance["observation_kind"] == "declared_synthetic_metadata"
    enumerations = [
        DiscoveryEnumeration.model_validate(value)
        for value in run.scope_json["enumerations"]
    ]
    assert complete_column_population(table.qualified_name, enumerations)
    expected_parent = next(
        row
        for row in receipts
        if row.kind == "schema"
        and row.name == definition.schemas[definition.tables[0].schema_index]
    )
    assert table.parent_id == expected_parent.id
    columns = [row for row in receipts if row.kind == "column"]
    assert columns and all(row.parent_id == table.id for row in columns)
    assert run.columns_discovered == len(columns)
    # Replay existing Assets, receipts and the same synthetic declaration record, rather than fabricating a new scan.
    _seed_domain(
        db,
        definition,
        domain,
        source,
        [],
        types,
        contains,
    )
    refreshed = list(
        db.scalars(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == source.id
            )
        )
    )
    assert {row.imported_asset_id: row.id for row in refreshed} == original
    assert all(row.discovery_run_id == run.id for row in refreshed)


def test_declared_inventory_rejects_undeclared_retained_columns(
    inventory_world,
) -> None:
    # Adding a local column must invalidate the seed's claim of a fully declared population.
    db, domain, source, types, contains = inventory_world
    definition = replace(
        DOMAIN_ASSETS[0],
        tables=DOMAIN_ASSETS[0].tables[:1],
        table_owner_indices=(),
        column_description_rate=0.0,
    )
    _seed_domain(db, definition, domain, source, [], types, contains)
    table = db.scalars(
        select(Asset).where(
            Asset.source_system_id == source.id,
            Asset.asset_type_id == types["table"].id,
        )
    ).one()
    extra = Asset(
        name="undeclared",
        asset_type_id=types["column"].id,
        source_system_id=source.id,
        external_qualified_name=_qualified_name(source.code, "undeclared"),
    )
    db.add(extra)
    db.flush()
    db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=table.id,
            target_asset_id=extra.id,
        )
    )
    db.flush()
    with pytest.raises(RuntimeError, match="differs from its full declaration"):
        _seed_domain(
            db,
            definition,
            domain,
            source,
            [],
            types,
            contains,
        )
