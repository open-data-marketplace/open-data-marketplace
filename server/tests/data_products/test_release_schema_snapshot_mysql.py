"""Complete release promises are captured atomically from the real MySQL catalogue."""

from copy import deepcopy
from dataclasses import dataclass
from typing import TypedDict
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import JsonValue, SecretStr, TypeAdapter
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app import connectors
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.connectors.errors import ConnectorConnectionError
from app.connectors.models import DiscoveredAsset, DiscoveryBatch, DiscoveryEnumeration
from app.connectors.mysql import MySQLMetadataConnector
from app.connectors.mysql.mapping import MySQLSyncPolicy, qualified_name
from app.connectors.mysql.profile import PROFILE
from app.connectors.registry import ConnectorRegistry
from app.core.credentials import encrypt_password
from app.data_products import publication_schema_evidence
from app.data_products import publication_service as publishing
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_products.publication_schemas import (
    ComparedRelease,
    OutputElement,
    PublicationRequest,
    PublishRequest,
    UiPublicationRequest,
)
from app.data_products.release_compatibility import (
    canonical,
    compare_release,
    snapshot_asset_ids,
)
from app.domains.model import Domain
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.sync_service import run_source_system_sync
from app.users.model import User
from tests.conftest import isolated_catalogue
from tests.data_products.test_product_publications_mysql import catalog, publish
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world
from tests.publication_fixture import complete_fixture_output_inventory
from tests.source_systems.test_sync_orchestration_mysql import FakeConnector


@pytest.fixture(autouse=True)
def mysql_metadata_registry(monkeypatch):
    # Publication fixtures need MySQL naming, not imports or connections for unrelated database drivers.
    registry = ConnectorRegistry()
    registry.register(
        "mysql",
        MySQLMetadataConnector,
        sync_policy_factory=MySQLSyncPolicy,
        configuration=PROFILE,
    )
    monkeypatch.setattr(connectors, "create_default_registry", lambda: registry)


class Element(TypedDict):
    asset_id: int
    metadata: dict[str, JsonValue]


class Population(TypedDict):
    state: str
    columns: list[str]


class Snapshot(TypedDict):
    snapshot_version: int
    elements: dict[str, Element]
    column_populations: dict[str, Population]
    asset_identities: dict[str, dict[str, JsonValue]]
    inferred_elements: list[str]


def read_snapshot(value: dict[str, JsonValue]) -> Snapshot:
    # Validate the internal JSON shape before inspecting typed regression evidence.
    return TypeAdapter(Snapshot).validate_python(value)


def table_only(world, *, complete_inventory: bool = True):
    # A table promise includes its schema even when only the table is a Product membership.
    product, table, column, doc = catalog(world, complete_inventory=complete_inventory)
    doc["outputPorts"][0]["customProperties"][0]["value"]["elements"].pop()
    world.db.execute(
        delete(DataProductAsset).where(
            DataProductAsset.data_product_id == product.id,
            DataProductAsset.asset_id == column.id,
        )
    )
    return product, table, column, doc


def add_column(world, table, name="country", *, position=2, nullable=True):
    # Technical children are catalogue facts, never automatically curated memberships.
    kind = world.db.scalar(select(AssetType).where(AssetType.code == "column"))
    contains = world.db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    column = Asset(
        name=name,
        asset_type_id=kind.id,
        source_system_id=table.source_system_id,
        external_qualified_name=table.external_qualified_name + "/" + name,
        metadata_json={
            "native_type": "varchar(40)",
            "nullable": nullable,
            "ordinal_position": position,
            "constraints": [],
        },
    )
    world.db.add(column)
    world.db.flush()
    world.db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=table.id,
            target_asset_id=column.id,
        )
    )
    world.db.flush()
    return column


@pytest.mark.parametrize("kind", ["table", "view"])
def test_complete_initial_release_retains_yaml_hash_identity_and_only_explicit_memberships(
    world, kind
):
    product, table, column, doc = table_only(world)
    if kind == "view":
        table.asset_type_id = world.db.scalar(
            select(AssetType.id).where(AssetType.code == "view")
        )
        doc["outputPorts"][0]["customProperties"][0]["value"]["elements"][0]["kind"] = (
            "view"
        )
    table.external_id = "stable-provider-object"
    column.external_id = "stable-provider-column"
    column.metadata_json = {**(column.metadata_json or {}), "ordinal_position": 1}
    extra = add_column(world, table)
    world.db.flush()
    world.db.expire(table, ["asset_type"])
    complete_fixture_output_inventory(world.db, table)
    raw = "# Exact submitted evidence\n" + publishing.yaml.safe_dump(doc)
    release = publishing.publish(
        PublishRequest(
            declaration=raw if kind == "table" else doc,
            data_product_id=product.id,
            confirmed=True,
        ),
        world.db,
        world.requester,
        channel="api" if kind == "table" else "steward_ui",
    )
    snapshot = read_snapshot(release.schema_snapshot)
    assert snapshot["snapshot_version"] == 2
    assert table.external_qualified_name is not None
    table_key = (
        "out/" + publishing.qualified_name_key(table.external_qualified_name)
        if kind == "table"
        else "out/table"
    )
    population = snapshot["column_populations"][table_key]
    assert population["state"] == "complete"
    columns = [snapshot["elements"][key] for key in population["columns"]]
    assert [item["asset_id"] for item in columns] == [column.id, extra.id]
    assert columns[0]["metadata"]["native_type"] == "decimal(10,2)"
    assert columns[0]["metadata"]["nullable"] is False
    assert snapshot["asset_identities"][table_key]["external_id"] == table.external_id
    assert all(
        "external_id" not in snapshot["asset_identities"][key]
        for key in population["columns"]
        if snapshot["elements"][key]["asset_id"] == extra.id
    )
    assert release.schema_snapshot_sha256 == publishing.content_hash(
        release.schema_snapshot
    )
    assert release.original_submitted_yaml == (raw if kind == "table" else None)
    assert snapshot_asset_ids(release.schema_snapshot) == {table.id}
    assert set(
        world.db.scalars(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
    ) == {table.id}
    drift = publishing.drift(product.id, "1.0.0", world.db, world.requester)
    assert drift.membership_matches and not drift.changed_logical_elements


def test_explicit_column_projection_does_not_publish_siblings(world):
    product, table, column, doc = catalog(world)
    add_column(world, table)
    doc["outputPorts"][0]["customProperties"][0]["value"]["elements"].pop(0)
    world.db.execute(
        delete(DataProductAsset).where(
            DataProductAsset.data_product_id == product.id,
            DataProductAsset.asset_id == table.id,
        )
    )
    release = publish(world, product, doc)
    assert set(read_snapshot(release.schema_snapshot)["elements"]) == {"out/id"}
    assert release.schema_snapshot["column_populations"] == {}
    assert release.schema_snapshot["inferred_elements"] == []
    assert snapshot_asset_ids(release.schema_snapshot) == {column.id}


def test_explicit_column_overlap_is_stored_once(world):
    product, table, column, doc = catalog(world)
    extra = add_column(world, table)
    release = publish(world, product, doc)
    snapshot = read_snapshot(release.schema_snapshot)
    elements = snapshot["elements"]
    assert [item["asset_id"] for item in elements.values()].count(column.id) == 1
    assert set(snapshot["column_populations"]["out/table"]["columns"]) == {
        "out/id",
        f"out//{table.id}/{extra.id}",
    }
    assert snapshot_asset_ids(release.schema_snapshot) == {table.id, column.id}


def test_later_explicit_column_alias_cannot_add_non_table_membership(world):
    # Inferred release columns remain immutable promises, not permission to add a new Column membership.
    product, table, column, doc = table_only(world)
    first = publish(world, product, doc)
    frozen = canonical(first.schema_snapshot)
    doc["version"] = "1.1.0"
    doc["outputPorts"][0]["customProperties"][0]["value"]["elements"].append(
        {
            "kind": "column",
            "logical_name": "identifier",
            "qualified_name": column.external_qualified_name,
            "parent": "table",
        }
    )
    with pytest.raises(HTTPException) as rejected:
        publish(world, product, doc, expected="1.0.0")
    assert rejected.value.status_code == 422
    assert snapshot_asset_ids(first.schema_snapshot) == {table.id}
    snapshot = read_snapshot(first.schema_snapshot)
    assert any(
        snapshot["elements"][key]["asset_id"] == column.id
        for key in snapshot["inferred_elements"]
    )
    assert set(
        world.db.scalars(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
    ) == {table.id}
    assert canonical(first.schema_snapshot) == frozen


def test_minor_and_patch_release_leave_previous_snapshots_and_hashes_unchanged(world):
    product, table, _column, doc = table_only(world)
    first = publish(world, product, doc)
    frozen, frozen_hash = canonical(first.schema_snapshot), first.schema_snapshot_sha256
    add_column(world, table)
    doc["version"] = "1.1.0"
    second = publish(world, product, doc, expected="1.0.0")
    assert canonical(first.schema_snapshot) == frozen
    assert second.schema_snapshot_sha256 != frozen_hash
    doc["version"] = "1.1.1"
    doc["description"]["purpose"] = "Clarified business purpose"
    third = publish(world, product, doc, expected="1.1.0")
    assert third.schema_snapshot_sha256 == second.schema_snapshot_sha256
    stored = publishing.read_release(product.id, "1.0.0", world.db, world.requester)
    assert canonical(stored.schema_snapshot) == frozen
    assert stored.schema_snapshot_sha256 == frozen_hash
    assert (
        publishing.list_release_history(
            product.id, world.db, world.requester, offset=0, limit=10
        ).total
        == 3
    )


def test_scanner_relationship_provenance_is_stored_but_nullable_addition_is_minor(
    world,
):
    product, table, column, doc = table_only(world)
    ownership = {
        "_source_sync": {
            "source_system_id": table.source_system_id,
            "connector_type": "mysql",
            "properties": {},
        }
    }
    original_edge = world.db.scalar(
        select(AssetRelationship).where(
            AssetRelationship.source_asset_id == table.id,
            AssetRelationship.target_asset_id == column.id,
        )
    )
    original_edge.metadata_json = deepcopy(ownership)
    first = publish(world, product, doc)
    frozen, frozen_hash = canonical(first.schema_snapshot), first.schema_snapshot_sha256
    extra = add_column(world, table)
    new_edge = world.db.scalar(
        select(AssetRelationship).where(
            AssetRelationship.source_asset_id == table.id,
            AssetRelationship.target_asset_id == extra.id,
        )
    )
    new_edge.metadata_json = deepcopy(ownership)
    world.db.flush()
    doc["version"] = "1.1.0"
    second = publish(world, product, doc, expected="1.0.0")
    assert second.comparison is not None
    assert second.comparison.minimum_version_category == "minor"
    assert {(item.code, item.category) for item in second.comparison.changes} >= {
        ("COLUMN_ADDED", "additive"),
        ("RELATIONSHIP_ADDED", "additive"),
    }
    edges = TypeAdapter(list[dict[str, JsonValue]]).validate_python(
        second.schema_snapshot["relationships"]
    )
    assert all(edge["metadata"] == ownership for edge in edges)
    assert new_edge.metadata_json == original_edge.metadata_json == ownership
    stored = publishing.read_release(product.id, "1.0.0", world.db, world.requester)
    assert canonical(stored.schema_snapshot) == frozen
    assert stored.schema_snapshot_sha256 == frozen_hash
    assert second.schema_snapshot_sha256 == publishing.content_hash(
        second.schema_snapshot
    )


def test_new_snapshot_comparison_never_reconstructs_historical_descendants(world):
    product, _table, _column, doc = table_only(world)
    release = publish(world, product, doc)
    original = canonical(release.schema_snapshot)
    elements = release.schema_snapshot["elements"]
    assert isinstance(elements, dict)
    shallow: dict[str, JsonValue] = {
        "elements": {"out/table": deepcopy(elements["out/table"])},
        "relationships": [],
        "inputs": {},
    }
    report = compare_release(
        shallow,
        release.schema_snapshot,
        requested="1.1.0",
        compared=ComparedRelease(id=1, data_product_id=product.id, version="1.0.0"),
    )
    assert not report.permitted
    assert report.minimum_version_category == "unproven"
    assert not any(item.code == "COLUMN_ADDED" for item in report.changes)
    assert any(item.code == "COMPATIBILITY_UNPROVEN" for item in report.blockers)
    assert canonical(release.schema_snapshot) == original
    assert "snapshot_version" not in shallow


def test_stored_shallow_release_remains_readable_retryable_and_unchanged(
    world, monkeypatch
):
    product, _table, _column, doc = table_only(world)
    original = publishing.schema_snapshot

    def historical_snapshot(db, outputs, inputs, **kwargs):
        # Simulate the older publisher only while creating this historical test receipt.
        return original(db, outputs, inputs, **{**kwargs, "expand_columns": False})

    with monkeypatch.context() as legacy:
        legacy.setattr(publishing, "schema_snapshot", historical_snapshot)
        first = publish(world, product, doc)
    frozen, frozen_hash = canonical(first.schema_snapshot), first.schema_snapshot_sha256
    assert "snapshot_version" not in first.schema_snapshot
    assert publish(world, product, doc).id == first.id
    doc["version"] = "1.1.0"
    doc["description"]["purpose"] = "Clarified business purpose"
    second = publish(world, product, doc, expected="1.0.0")
    assert second.schema_snapshot == first.schema_snapshot
    assert second.comparison is not None and second.comparison.permitted
    doc["version"] = "1.2.0"
    with pytest.raises(HTTPException) as error:
        publish(world, product, doc, expected="1.1.0")
    assert (
        TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)["code"]
        == "COMPATIBILITY_UNPROVEN"
    )
    stored = publishing.read_release(product.id, "1.0.0", world.db, world.requester)
    assert canonical(stored.schema_snapshot) == frozen
    assert stored.schema_snapshot_sha256 == frozen_hash
    assert (
        publishing.list_release_history(
            product.id, world.db, world.requester, offset=0, limit=10
        ).total
        == 2
    )


def test_provider_unknowns_do_not_inherit_stale_promoted_key_facts(world):
    product, table, column, doc = table_only(world)
    table.metadata_json = {
        **(table.metadata_json or {}),
        "_source_sync": {
            "connector_type": "unity_catalog",
            "properties": {"table_id": "safe-id"},
        },
    }
    column.metadata_json = {
        "_source_sync": {
            "connector_type": "unity_catalog",
            "properties": {"position": 0},
            "attributes": {"native_type": "BIGINT", "nullable": False},
        }
    }
    world.db.flush()
    release = publish(world, product, doc)
    snapshot = read_snapshot(release.schema_snapshot)
    metadata = snapshot["elements"]["out/table"]["metadata"]
    assert all(
        key not in metadata
        for key in ("primary_key", "foreign_keys", "indexes", "constraints")
    )
    evidence = next(
        item for item in snapshot["elements"].values() if item["asset_id"] == column.id
    )
    assert evidence["metadata"] == {
        "native_type": "BIGINT",
        "nullable": False,
        "ordinal_position": 0,
    }


@dataclass
class ScanWorld:
    db: Session
    requester: User
    products: list[DataProduct]


@pytest.fixture(scope="module")
def scanning_catalogue():
    # Worker commits require independent connections, separate from the rollback-only publication fixtures.
    with isolated_catalogue("_scan_publication_test") as (isolated, _config):
        yield isolated


@pytest.fixture
def scanning_world(scanning_catalogue):
    with Session(scanning_catalogue, expire_on_commit=False) as db:
        actor = User(username=uuid4().hex, email="", password="fixture", role="admin")
        db.add(actor)
        db.flush()
        domain = Domain(name=uuid4().hex, description="", functional_owner_id=actor.id)
        db.add(domain)
        db.flush()
        product = DataProduct(
            name=uuid4().hex,
            definition="Scanned customer interface",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=domain.id,
            data_product_owner_id=actor.id,
            certification_status=False,
            ownership_acknowledged=True,
        )
        db.add(product)
        db.commit()
        yield ScanWorld(db=db, requester=actor, products=[product])


def scan_schema(
    world,
    *,
    kind="table",
    mode="complete",
    include_columns=True,
    discovery=False,
    empty=False,
    warning=False,
    source=None,
):
    # Replay provider observations through the ordinary queue, worker and reconciler, never insert receipts.
    db = world.db
    if source is None:
        source = SourceSystem(
            code="publication_" + uuid4().hex[:12],
            name=uuid4().hex,
            source_type="mysql",
            data_domain_id=world.products[0].domain_id,
        )
        db.add(source)
        db.flush()
        db.add(
            SourceSystemConnection(
                source_system_id=source.id,
                connector_type="mysql",
                host="localhost",
                port=3306,
                username="fixture",
                encrypted_password=encrypt_password(SecretStr("fixture")),
                is_enabled=True,
            )
        )
    run = enqueue_source_sync(source, db)
    run.job_kind = "discovery" if discovery else "sync"
    run.scope_json = {"requested": {"include_columns": include_columns}}
    db.commit()
    root = qualified_name(source.code, "finance")
    name = qualified_name(source.code, "finance", "customers")

    def batches(scope):
        assets = [
            DiscoveredAsset(
                asset_type_code="database",
                name="finance",
                external_qualified_name=root,
            ),
        ]
        if (kind == "table" and scope.include_tables) or (
            kind == "view" and scope.include_views
        ):
            assets.append(
                DiscoveredAsset(
                    asset_type_code=kind,
                    name="customers",
                    external_qualified_name=name,
                    parent_external_qualified_name=root,
                    metadata_json={
                        "primary_key": None,
                        "foreign_keys": [],
                        "indexes": [],
                        "constraints": [],
                    },
                )
            )
        if scope.include_columns and not empty:
            assets.append(
                DiscoveredAsset(
                    asset_type_code="column",
                    name="id",
                    external_qualified_name=name + "/id",
                    parent_external_qualified_name=name,
                    attributes={"native_type": "bigint", "nullable": False},
                    metadata_json={"ordinal_position": 1},
                )
            )
        yield DiscoveryBatch(assets=tuple(assets), is_complete=False)
        if mode == "failure":
            raise ConnectorConnectionError()
        yield DiscoveryBatch(
            enumerations=()
            if mode == "legacy" or discovery
            else (
                DiscoveryEnumeration.model_validate(
                    {
                        "container_identity": name,
                        "asset_type_codes": ("column",) if include_columns else (kind,),
                        "status": mode,
                    }
                ),
            ),
            is_complete=mode in {"complete", "legacy"},
            warnings=("Sibling discovery is unavailable",) if warning else (),
        )

    registry = ConnectorRegistry()
    registry.register(
        "mysql",
        lambda **_kwargs: FakeConnector(batches),
        sync_policy_factory=MySQLSyncPolicy,
    )
    factory = sessionmaker(
        bind=db.get_bind(),
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    result = run_source_system_sync(run.id, registry=registry, session_factory=factory)
    db.expire_all()
    table = db.scalar(
        select(Asset).where(
            Asset.source_system_id == source.id,
            Asset.external_qualified_name == name,
        )
    )
    return result, source, table


def publish_scanned(world, table):
    # Only an actual scanned table is exposed; its columns are captured by publication itself.
    world.requester.role = "admin"
    product = world.products[0]
    product.ownership_acknowledged = True
    world.db.add(DataProductAsset(data_product_id=product.id, asset_id=table.id))
    world.db.flush()
    request = publishing.ui_declaration(
        product.id, UiPublicationRequest(version="1.0.0"), world.db, world.requester
    )
    return publishing.publish(request, world.db, world.requester, channel="steward_ui")


@pytest.mark.parametrize("kind", ["table", "view"])
@pytest.mark.parametrize("mode", ["complete", "legacy"])
def test_regular_scan_inventory_is_publication_evidence(scanning_world, kind, mode):
    world = scanning_world
    result, source, table = scan_schema(world, kind=kind, mode=mode)
    assert result.status == "succeeded", (result.error_code, result.error_message)
    rows = list(
        world.db.scalars(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == source.id
            )
        )
    )
    by_kind = {item.kind: item for item in rows}
    assert set(by_kind) == {"database", kind, "column"}
    namespace, receipt, column = (
        by_kind["database"],
        by_kind[kind],
        by_kind["column"],
    )
    assert receipt.imported_asset_id == table.id
    assert receipt.parent_id == namespace.id and column.parent_id == receipt.id
    assert table.discovery_container_id == namespace.id
    assert all(item.discovery_run_id == result.id for item in rows)
    assert receipt.enumeration_complete and not column.enumeration_complete
    assert world.db.get_one(Asset, column.imported_asset_id).name == "id"
    release = publish_scanned(world, table)
    snapshot = read_snapshot(release.schema_snapshot)
    assert {item["asset_id"] for item in snapshot["elements"].values()} == {
        table.id,
        column.imported_asset_id,
    }
    assert list(snapshot["column_populations"].values())[0]["state"] == "complete"
    assert len(snapshot["elements"]) == 2 and release.version == "1.0.0"


@pytest.mark.parametrize(
    "problem",
    [
        "duplicate",
        "ambiguous",
        "cycle",
        "empty",
        "wrong_parent",
        "missing_parent",
        "duplicate_locator",
        "nested_table",
    ],
)
def test_invalid_populations_fail_without_a_partial_release(world, problem):
    product, table, column, doc = table_only(
        world, complete_inventory=problem != "empty"
    )
    assert table.external_qualified_name is not None
    contains = world.db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    if problem == "duplicate":
        extra = add_column(world, table, "another")
        extra.name = column.name
    elif problem == "ambiguous":
        other = Asset(
            name="other",
            asset_type_id=table.asset_type_id,
            source_system_id=table.source_system_id,
            external_qualified_name=table.external_qualified_name + "_other",
        )
        world.db.add(other)
        world.db.flush()
        world.db.add(
            AssetRelationship(
                relationship_type_id=contains.id,
                source_asset_id=other.id,
                target_asset_id=column.id,
            )
        )
    elif problem == "cycle":
        world.db.add(
            AssetRelationship(
                relationship_type_id=contains.id,
                source_asset_id=column.id,
                target_asset_id=table.id,
            )
        )
    elif problem == "empty":
        world.db.execute(
            delete(AssetRelationship).where(
                AssetRelationship.source_asset_id == table.id
            )
        )
    elif problem == "missing_parent":
        doc["outputPorts"][0]["customProperties"][0]["value"]["elements"] = [
            {
                "kind": "column",
                "logical_name": "id",
                "qualified_name": column.external_qualified_name,
                "parent": "table",
            }
        ]
        world.db.execute(
            delete(AssetRelationship).where(
                AssetRelationship.target_asset_id == column.id
            )
        )
    elif problem == "duplicate_locator":
        extra = add_column(world, table)
        extra.external_id = "another-provider-id"
        extra.external_qualified_name = column.external_qualified_name
    elif problem == "nested_table":
        other = Asset(
            name="nested",
            asset_type_id=table.asset_type_id,
            source_system_id=table.source_system_id,
            external_qualified_name=table.external_qualified_name + "/nested",
        )
        world.db.add(other)
        world.db.flush()
        world.db.add(
            AssetRelationship(
                relationship_type_id=contains.id,
                source_asset_id=table.id,
                target_asset_id=other.id,
            )
        )
    else:
        doc["outputPorts"][0]["customProperties"][0]["value"]["elements"] = [
            {
                "kind": "column",
                "logical_name": "id",
                "qualified_name": column.external_qualified_name,
                "parent": "not_the_parent",
            }
        ]
    world.db.flush()
    with pytest.raises(HTTPException) as error:
        publish(world, product, doc)
    assert error.value.status_code == 422
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 0


@pytest.mark.parametrize(
    "complete,include_columns,status,job_kind,allowed",
    [
        (True, True, "succeeded", "sync", True),
        (True, True, "partially_succeeded", "sync", True),
        (False, True, "partially_succeeded", "sync", False),
        (True, False, "succeeded", "sync", False),
        (True, True, "running", "sync", False),
        (True, True, "failed", "sync", False),
        (True, True, "succeeded", "discovery", False),
    ],
)
def test_discovered_tables_require_terminal_column_inclusive_complete_inventory(
    scanning_world, complete, include_columns, status, job_kind, allowed
):
    world = scanning_world
    result, source, table = scan_schema(
        world,
        mode="complete" if complete else "incomplete",
        include_columns=include_columns,
        discovery=job_kind == "discovery",
        warning=status == "partially_succeeded",
    )
    if job_kind == "discovery":
        assert result.status == "succeeded"
        assert table is None and result.assets_created == 0
        assert set(
            world.db.scalars(
                select(DiscoveredContainer.kind).where(
                    DiscoveredContainer.source_system_id == source.id
                )
            )
        ) == {"database"}
        return
    if status in {"running", "failed"}:
        # A receipt is unusable if its owning run is no longer a completed metadata run.
        world.db.get_one(SourceSystemSyncRun, result.id).status = status
        world.db.flush()
    if allowed:
        assert publish_scanned(world, table).version == "1.0.0"
    else:
        with pytest.raises(HTTPException) as error:
            publish_scanned(world, table)
        assert (
            TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)[
                "code"
            ]
            == "SCHEMA_POPULATION_INCOMPLETE"
        )
        assert (
            world.db.scalar(
                select(func.count())
                .select_from(DataProductRelease)
                .where(DataProductRelease.data_product_id == world.products[0].id)
            )
            == 0
        )


@pytest.mark.parametrize("mode", ["incomplete", "unavailable", "failure"])
def test_incomplete_rescan_preserves_columns_but_invalidates_population(
    scanning_world, mode
):
    world = scanning_world
    _initial, source, table = scan_schema(world)
    column = world.db.scalar(
        select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == source.id,
            DiscoveredContainer.kind == "column",
        )
    )
    column_asset_id = column.imported_asset_id
    result, _source, table = scan_schema(world, source=source, mode=mode, empty=True)
    assert result.status == ("failed" if mode == "failure" else "partially_succeeded")
    receipt = world.db.scalar(
        select(DiscoveredContainer).where(
            DiscoveredContainer.imported_asset_id == table.id
        )
    )
    assert receipt.discovery_run_id == result.id and not receipt.enumeration_complete
    assert world.db.get_one(Asset, column_asset_id).status != "missing"
    with pytest.raises(HTTPException) as error:
        publish_scanned(world, table)
    assert (
        TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)["code"]
        == "SCHEMA_POPULATION_INCOMPLETE"
    )


def test_successfully_empty_columns_are_complete_without_fabricated_children(
    scanning_world,
):
    world = scanning_world
    _result, _source, table = scan_schema(world, empty=True)
    snapshot = read_snapshot(publish_scanned(world, table).schema_snapshot)
    assert len(snapshot["elements"]) == 1
    assert list(snapshot["column_populations"].values()) == [
        {"state": "complete", "columns": []}
    ]


def test_source_deletion_removes_extended_inventory(scanning_world):
    world = scanning_world
    from app.source_systems.deletion_service import delete_source_system

    _result, source, _table = scan_schema(world)
    source_id = source.id
    world.requester.role = "admin"
    delete_source_system(source_id, world.db, world.requester)
    assert (
        world.db.scalar(
            select(DiscoveredContainer.id).where(
                DiscoveredContainer.source_system_id == source_id
            )
        )
        is None
    )
    assert (
        world.db.scalar(select(Asset.id).where(Asset.source_system_id == source_id))
        is None
    )


def test_discovered_table_without_inventory_is_not_assumed_complete(world):
    product, table, _column, doc = table_only(world, complete_inventory=False)
    table.origin = "discovered"
    world.db.flush()
    with pytest.raises(HTTPException) as error:
        publish(world, product, doc)
    assert (
        TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)["code"]
        == "SCHEMA_POPULATION_INCOMPLETE"
    )


def test_expansion_bounds_and_unavailable_columns(world, monkeypatch):
    product, table, _column, doc = table_only(world)
    assert table.external_qualified_name is not None
    extra = add_column(world, table)
    extra.status = "missing"
    world.db.flush()
    snapshot = publishing.schema_snapshot(
        world.db,
        {
            "out/table": (
                OutputElement(
                    logical_name="table",
                    kind="table",
                    qualified_name=table.external_qualified_name,
                ),
                table,
            )
        },
        {},
    )
    assert extra.id not in {
        item["asset_id"] for item in read_snapshot(snapshot)["elements"].values()
    }
    extra.status = "active"
    world.db.flush()
    monkeypatch.setattr(publication_schema_evidence, "MAX_SCHEMA_COLUMNS", 1)
    with pytest.raises(HTTPException) as error:
        publish(world, product, doc)
    assert (
        TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)["code"]
        == "SCHEMA_LIMIT"
    )


def test_new_major_owns_complete_evidence_without_rewriting_predecessor(world):
    product, table, _column, doc = table_only(world)
    assert table.external_qualified_name is not None
    first = publish(world, product, doc)
    frozen = canonical(first.schema_snapshot)
    replacement = Asset(
        name="replacement",
        asset_type_id=table.asset_type_id,
        source_system_id=table.source_system_id,
        external_qualified_name=table.external_qualified_name + "_v2",
        metadata_json=deepcopy(table.metadata_json),
    )
    world.db.add(replacement)
    world.db.flush()
    new_column = add_column(world, replacement, "id", nullable=False)
    doc["version"] = "2.0.0"
    doc["outputPorts"][0]["customProperties"][0]["value"]["elements"][0][
        "qualified_name"
    ] = replacement.external_qualified_name
    second = publishing.publish(
        PublishRequest(
            declaration=doc,
            family_id=product.family_id,
            predecessor_id=product.id,
            confirmed=True,
        ),
        world.db,
        world.requester,
        channel="api",
    )
    assert second.version == "2.0.0" and second.data_product_id != product.id
    assert snapshot_asset_ids(second.schema_snapshot) == {replacement.id}
    assert new_column.id in {
        element["asset_id"]
        for element in read_snapshot(second.schema_snapshot)["elements"].values()
    }
    assert (
        canonical(
            publishing.read_release(
                product.id, "1.0.0", world.db, world.requester
            ).schema_snapshot
        )
        == frozen
    )


def test_preview_rejects_new_column_added_before_apply(
    world,
):
    product, table, column, doc = table_only(world)
    preview = publishing.validate_publication(
        PublicationRequest(declaration=doc, data_product_id=product.id),
        world.db,
        world.requester,
    )
    add_column(world, table)
    with pytest.raises(HTTPException) as error:
        publishing.publish(
            PublishRequest(
                declaration=doc,
                data_product_id=product.id,
                confirmed=True,
                expected_revision=preview.expected_revision,
            ),
            world.db,
            world.requester,
            channel="api",
        )
    assert error.value.status_code == 409


def test_exact_retry_uses_frozen_receipt_after_schema_changes(world):
    # An already published version returns its exact immutable evidence instead of today's catalogue.
    product, _table, column, doc = table_only(world)
    release = publish(world, product, doc)
    column.metadata_json = {
        **(column.metadata_json or {}),
        "native_type": "varchar(200)",
    }
    world.db.flush()
    retry = publish(world, product, doc)
    assert retry.id == release.id
    assert retry.schema_snapshot_sha256 == release.schema_snapshot_sha256


def test_snapshot_order_and_hash_are_independent_of_mapping_iteration(world):
    _product, table, column, _doc = catalog(world)
    assert table.external_qualified_name is not None
    assert column.external_qualified_name is not None
    extra = add_column(world, table, position=0)
    column.metadata_json = {**(column.metadata_json or {}), "ordinal_position": 1}
    indexes = [{"name": "z", "columns": ["b", "a"]}, {"name": "a", "columns": ["a"]}]
    table.metadata_json = {**(table.metadata_json or {}), "indexes": indexes}
    world.db.flush()

    mappings = {
        "out/table": (
            OutputElement(
                logical_name="table",
                kind="table",
                qualified_name=table.external_qualified_name,
            ),
            table,
        ),
        "out/id": (
            OutputElement(
                logical_name="id",
                kind="column",
                qualified_name=column.external_qualified_name,
                parent="table",
            ),
            column,
        ),
    }
    first = publishing.schema_snapshot(world.db, mappings, {})
    table.metadata_json = {
        **(table.metadata_json or {}),
        "indexes": list(reversed(indexes)),
    }
    world.db.flush()
    second = publishing.schema_snapshot(
        world.db, dict(reversed(list(mappings.items()))), {}
    )
    assert canonical(first) == canonical(second)
    assert publishing.content_hash(first) == publishing.content_hash(second)
    assert (
        read_snapshot(first)["column_populations"]["out/table"]["columns"][0]
        == f"out//{table.id}/{extra.id}"
    )


@pytest.mark.parametrize("change", ["remove", "type", "name", "nullable"])
def test_implicit_column_breaking_changes_use_existing_release_policy(world, change):
    product, table, column, doc = table_only(world)
    assert table.external_qualified_name is not None
    add_column(world, table)
    release = publish(world, product, doc)
    before = canonical(release.schema_snapshot)
    if change == "remove":
        column.status = "missing"
    elif change == "name":
        column.name = "renamed"
    else:
        column.metadata_json = {
            **(column.metadata_json or {}),
            **(
                {"native_type": "varchar(80)"}
                if change == "type"
                else {"nullable": True}
            ),
        }
    world.db.flush()
    current = publishing.schema_snapshot(
        world.db,
        {
            "out/table": (
                OutputElement(
                    logical_name="table",
                    kind="table",
                    qualified_name=table.external_qualified_name,
                ),
                table,
            )
        },
        {},
    )
    report = compare_release(
        release.schema_snapshot,
        current,
        requested="1.1.0",
        compared=ComparedRelease(
            id=release.id, data_product_id=product.id, version="1.0.0"
        ),
    )
    assert not report.permitted and report.minimum_version_category == "major"
    assert any(item.category == "breaking" for item in report.changes)
    assert canonical(release.schema_snapshot) == before
