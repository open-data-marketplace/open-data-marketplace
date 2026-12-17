"""Controlled Databricks populations exercise the public queue and committed reconciliation."""

import json
import os
import time
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
)
from app.authorization.authentication import get_current_principal
from app.connectors.errors import ConnectorDiscoveryError, ConnectorPermissionError
from app.core.config import JobSettings
from app.core.credentials import encrypt_password
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.main import app
from app.source_systems import filter_group_service
from app.source_systems.filter_group_schemas import GroupDraftInput, GroupInput
from app.source_systems.jobs import process_next_sync
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.source_systems.scan_schemas import FilterGroupPolicyInput, GroupFilterInput
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.sql_warehouse.metadata import NativeMetadataReader
from app.users.model import User
from tests.conftest import application_catalogue_routing, isolated_catalogue
from tests.connectors.unity_catalog.test_unity_catalog_views_mysql import configure
from tests.connectors.unity_catalog.test_unity_identity_mysql import item
from tests.data_products.test_release_schema_snapshot_mysql import publish_scanned


class FixtureWorld(SimpleNamespace):
    def __repr__(self):
        # Failure output must not walk the complete cyclic Product/Asset graph.
        return "ReconciliationWorld"


EVIDENCE = (
    Path(__file__).resolve().parents[3]
    / "test-results"
    / os.environ.get(
        "UNITY_RECONCILIATION_EVIDENCE_DIRECTORY", "unity-inventory-reconciliation"
    )
)


@pytest.fixture(scope="module")
def catalogue():
    # Only this Alembic-managed PostgreSQL test catalogue is created and discarded.
    with isolated_catalogue("_unity_reconciliation_test") as owned:
        with application_catalogue_routing(owned):
            yield owned[0]


@pytest.fixture
def world(catalogue, monkeypatch):
    # The scanner actor, Source and Product start independently for every matrix row.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_SECONDS", "1")
    from app.source_systems import jobs, sync_service

    factory = sessionmaker(catalogue, expire_on_commit=False)
    monkeypatch.setattr(jobs, "SessionLocal", factory)
    monkeypatch.setattr(sync_service, "SessionLocal", factory)
    with Session(catalogue, expire_on_commit=False) as db:
        actor = User(username=uuid4().hex, email="", password="fixture", role="admin")
        db.add(actor)
        db.flush()
        domain = Domain(
            name=uuid4().hex, description="Fixture", functional_owner_id=actor.id
        )
        db.add(domain)
        db.flush()
        source = SourceSystem(
            code="reconcile_" + uuid4().hex[:12],
            name="Reconciliation " + uuid4().hex,
            source_type="mysql",
            data_domain_id=domain.id,
        )
        db.add(source)
        db.flush()
        connection = SourceSystemConnection(
            source_system_id=source.id,
            connector_type="mysql",
            host="localhost",
            port=3306,
            username="fixture",
            encrypted_password=encrypt_password(SecretStr("fixture")),
            is_enabled=True,
        )
        db.add(connection)
        db.commit()
        w = FixtureWorld(db=db, requester=actor, source=source, products=[], key=None)
        configure(
            (db, None, actor, source, [domain, domain]), namespace_exclusions=False
        )
        source.import_lineage = False
        connection.host, connection.port = "fixture.cloud.databricks.com", 443
        connection.ssl_mode = "required"
        connection.connection_options_json = {
            "protocol": "https",
            "authentication": "bearer",
            "sql_warehouse_id": "fixture",
            "sql_structural_metadata": False,
            "sql_constraints": False,
            "sql_tags": False,
            "sql_privileges": False,
            "sql_table_lineage": False,
            "sql_column_lineage": False,
        }
        connection.encrypted_password = encrypt_password(SecretStr("fixture"))
        db.commit()
        # Only Marketplace authentication is fixture-bound; scan authorization and HTTP routing still execute.
        previous = dict(app.dependency_overrides)
        app.dependency_overrides[get_current_principal] = lambda: actor
        app.dependency_overrides[get_current_user] = lambda: actor
        app.dependency_overrides[get_db] = lambda: db
        try:
            yield w
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous)


def snapshot(world):
    # Fresh reads verify committed identities, containment, lifecycle and compatibility rather than scan counters.
    db = world.db
    db.rollback()
    db.expire_all()
    assets = list(
        db.scalars(
            select(Asset)
            .where(Asset.source_system_id == world.source.id)
            .execution_options(include_excluded_assets=True)
        )
    )
    assert len(assets) == len({a.external_qualified_name for a in assets})
    assert len(assets) == len({a.external_id for a in assets})
    ids = {a.id for a in assets}
    edges = list(
        db.execute(
            select(AssetRelationship.source_asset_id, AssetRelationship.target_asset_id)
            .join(AssetRelationshipType)
            .where(
                AssetRelationshipType.code == "contains",
                AssetRelationship.source_asset_id.in_(ids),
            )
            .execution_options(include_excluded_assets=True)
        )
    )
    typed = {}
    for value, code in db.execute(
        select(AssetAttributeValue, AssetAttributeType.code)
        .join(
            AssetAttributeType,
            AssetAttributeType.id == AssetAttributeValue.attribute_type_id,
        )
        .where(AssetAttributeValue.asset_id.in_(ids))
        .execution_options(include_excluded_assets=True)
    ):
        typed.setdefault(value.asset_id, {})[code] = {
            "id": value.id,
            "value": next(
                getattr(value, c.name)
                for c in value.__table__.columns
                if c.name.startswith("value_") and getattr(value, c.name) is not None
            ),
        }
    return {
        "assets": {
            a.external_qualified_name: {
                "id": a.id,
                "status": a.status,
                "eligible": a.scan_eligible,
                "external_id": a.external_id,
                "kind": a.asset_type.code,
                "typed": typed.get(a.id, {}),
                "facts": (
                    (a.metadata_json or {})
                    .get("_source_sync", {})
                    .get("schema_observation", {})
                    .get("facts", {})
                ),
            }
            for a in assets
        },
        "parents": sorted([list(e) for e in edges]),
        "products": {
            str(p.id): {"status": p.status, "compatibility": p.compatibility_status}
            for p in world.products
        },
    }


def scan(world):
    # The public endpoint queues work; ordinary queue selection executes serial or catalog-child paths.
    client = TestClient(app)
    response = client.post(
        f"/api/source-systems/{world.source.id}/sync",
        json=getattr(world, "scope", None),
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["id"]
    world.db.rollback()
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        process_next_sync(settings=JobSettings(unity_discovery_mode="staged"))
        world.db.expire_all()
        run = world.db.get_one(SourceSystemSyncRun, run_id)
        if run.status not in {"queued", "running"}:
            assert run.status in {"succeeded", "partially_succeeded"}, (
                run.error_code,
                run.error_message,
            )
            result = {
                "run_id": run.id,
                "status": run.status,
                "error_code": run.error_code,
                "message": run.error_message,
                "marked_missing": run.assets_marked_missing,
                "inventory_complete": run.inventory_complete,
                "scope": deepcopy(run.scope_json),
                "snapshot": snapshot(world),
            }
            from app.unity_catalog.sync.enumeration_evidence import for_locators

            result["enumerations"] = [
                v.model_dump(mode="json")
                for v in for_locators(world.db, run, result["snapshot"]["assets"])
            ]
            return result
        world.db.rollback()
        time.sleep(0.01)
    raise AssertionError("Controlled scan did not finish")


def publish(world, locator):
    # Real immutable publication captures the scanned table and its observed typed Columns.
    table = world.db.scalar(
        select(Asset).where(
            Asset.source_system_id == world.source.id,
            Asset.external_qualified_name.endswith(locator),
        )
    )
    assert table is not None
    product = DataProduct(
        name=uuid4().hex,
        definition="Reconciliation compatibility counterexample",
        type="subject-oriented",
        update_frequency="daily",
        # Published Products belong to the Table's mapped Domain, independent of connection ownership.
        domain_id=table.effective_domain_id,
        data_product_owner_id=world.requester.id,
        certification_status=False,
        ownership_acknowledged=True,
    )
    world.db.add(product)
    world.db.commit()
    previous = world.products
    world.products = [product]
    release = publish_scanned(world, table)
    world.db.commit()
    world.products = [*previous, product]
    return product, release


def controlled_provider(monkeypatch):
    # The only injected authority is explicitly simulated; live Databricks never receives this capability.
    state = {
        "authoritative": True,
        "hidden": False,
        "failure": None,
        "removed": set(),
        "rows": [
            item("hidden", "H"),
            item("deleted", "D"),
            item("excluded", "E"),
            item("healthy", "S", catalog="secondary"),
        ],
    }
    for row in state["rows"]:
        row["metastore_id"] = "fixture-metastore"
        for position, column in enumerate(row["columns"]):
            column.update(
                type_text="BIGINT" if column["type_name"] == "LONG" else "STRING",
                nullable=position != 0,
                position=position,
            )
    original = UnityCatalogRestClient.__init__

    def initialize(self, *args, **kwargs):
        # Authority is a fixture-only capability, never inferred from successful Databricks pagination.
        original(self, *args, **kwargs)
        self.authoritative_inventory = state["authoritative"]

    monkeypatch.setattr(UnityCatalogRestClient, "__init__", initialize)

    def rows(catalog, schema):
        # Denied metadata preserves its population while independent healthy siblings remain discoverable.
        if catalog == "main" and schema == "sales" and state["failure"]:
            raise (
                ConnectorPermissionError()
                if state["failure"] == "forbidden"
                else ConnectorDiscoveryError()
            )
        return [
            r
            for r in state["rows"]
            if r["catalog_name"] == catalog
            and r["schema_name"] == schema
            and r["name"] not in state["removed"]
            and not (state["hidden"] and r["name"] == "hidden")
        ]

    def get(self, path, query, **_kwargs):
        # Raw REST objects retain opaque identities without bypassing staging or reconciliation.
        if "/entity-tag-assignments/" in path:
            return {"tag_assignments": []}
        operation = path.rsplit("/", 1)[-1]
        if operation == "catalogs":
            return {
                "catalogs": [
                    {"name": c, "id": c + "-id"} for c in ["main", "secondary"]
                ]
            }
        if operation == "schemas":
            return {
                "schemas": [
                    {"name": "sales", "id": str(query["catalog_name"]) + "-sales"}
                ]
            }
        if operation == "tables":
            return {"tables": rows(query["catalog_name"], query["schema_name"])}
        value = unquote(operation)
        for r in state["rows"]:
            if value == ".".join([r["catalog_name"], r["schema_name"], r["name"]]):
                return deepcopy(r)
        raise ConnectorDiscoveryError()

    monkeypatch.setattr(UnityCatalogRestClient, "_get", get)

    def query(self, statement, parameters):
        # Native SQL responses are injected before SQL-to-metadata normalization, not as prebuilt Assets.
        if "AS entity_path" in statement:
            return []
        params = {p["name"]: p["value"] for p in parameters}
        if "information_schema.catalogs" in statement:
            return [{"catalog_name": c} for c in ["main", "secondary"]]
        if "information_schema.schemata" in statement:
            return [{"schema_name": "sales"}]
        items = rows(params["catalog"], params["schema"])
        if "information_schema.tables" in statement:
            return [
                {"table_name": r["name"], "table_type": r["table_type"]} for r in items
            ]
        if "information_schema.columns" in statement:
            return [
                {
                    "table_name": r["name"],
                    "column_name": c["name"],
                    "data_type": c["type_name"],
                    "full_data_type": c["type_text"],
                    "is_nullable": "YES" if c["nullable"] else "NO",
                    "ordinal_position": str(i + 1),
                }
                for r in items
                for i, c in enumerate(r["columns"])
            ]
        raise AssertionError("Unexpected controlled SQL view")

    monkeypatch.setattr(NativeMetadataReader, "query", query)
    return state


@pytest.mark.parametrize("mode", ["rest", "native_serial", "native_concurrent"])
@pytest.mark.parametrize(
    "case",
    ["hidden", "forbidden", "incomplete", "deletion", "ambiguous_deletion", "excluded"],
)
def test_safe_reconciliation_matrix(world, monkeypatch, mode, case):
    # Every visibility-loss case has an authoritative deletion counterexample on the same adapter path.
    state = controlled_provider(monkeypatch)
    monkeypatch.setenv(
        "UNITY_STAGING_CONCURRENT_CATALOGS",
        "true" if mode == "native_concurrent" else "false",
    )
    if mode != "rest":
        world.source.source_type = "databricks_unity_catalog"
        world.db.commit()
    evidence = {
        "mode": mode,
        "case": case,
        "provider": "controlled raw REST/SQL responses; simulated authority",
        "schema": world.db.get_bind().url.query.get("options"),
        "source_id": world.source.id,
        "runs": [],
    }
    evidence["runs"].append(scan(world))
    target = "deleted" if "deletion" in case else "hidden"
    product, release = publish(world, "/main/sales/" + target)
    sibling, _ = publish(world, "/secondary/sales/healthy")
    evidence["runs"].append(scan(world))
    before = snapshot(world)
    from app.data_products.compatibility_service import read_compatibility

    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / (mode + "-" + case + "-initial-compatibility.json")).write_text(
        read_compatibility(product.id, world.db, world.requester).model_dump_json(
            indent=2
        )
    )
    assert product.compatibility_status == "compatible"
    frozen = deepcopy(release.schema_snapshot)
    if case == "hidden":
        state.update(hidden=True, authoritative=False)
    elif case in ["forbidden", "incomplete"]:
        state["failure"] = case
        state["removed"].add("healthy")
    elif "deletion" in case:
        state["removed"].add("deleted")
        state["authoritative"] = case == "deletion"
    else:
        group = filter_group_service.manage_group(
            world.db,
            world.requester,
            world.source.id,
            GroupInput(name="Exclude existing table", domain_id=product.domain_id),
        )
        saved = filter_group_service.save_policy(
            world.db,
            world.requester,
            world.source.id,
            group.id,
            GroupDraftInput(
                settings=FilterGroupPolicyInput(
                    scope_rules=[
                        GroupFilterInput(
                            name="Exclude hidden",
                            kind="table",
                            pattern="hidden",
                            match="exact",
                        )
                    ]
                )
            ),
        )
        review = filter_group_service.preview(
            world.db, world.requester, world.source.id, group.id, saved.id
        )
        filter_group_service.publish(
            world.db, world.requester, world.source.id, group.id, saved.id, review.token
        )
        world.db.commit()
    changed = scan(world)
    evidence["runs"].append(changed)
    after = changed["snapshot"]
    root = next(k for k in before["assets"] if k.endswith("/main/sales/" + target))
    siblings = next(
        k for k in before["assets"] if k.endswith("/secondary/sales/healthy")
    )
    if case == "deletion":
        assert (
            after["assets"][root]["status"] == "missing"
            and product.compatibility_status == "broken"
        )
    else:
        assert (
            after["assets"][root]["status"] == "active"
            and product.compatibility_status != "broken"
        )
    if case in ["forbidden", "incomplete"]:
        assert (
            after["assets"][siblings]["status"] == "missing"
            and sibling.compatibility_status == "broken"
        )
    # Exact transition sets guard unseen descendants as well as their linked Table.
    absent_root = (
        root
        if case == "deletion"
        else siblings
        if case in {"forbidden", "incomplete"}
        else None
    )
    expected_missing = {
        name
        for name in before["assets"]
        if absent_root and (name == absent_root or name.startswith(absent_root + "/"))
    }
    actual_missing = {
        name for name, value in after["assets"].items() if value["status"] == "missing"
    }
    assert actual_missing == expected_missing
    assert changed["marked_missing"] == len(expected_missing)
    if case == "excluded":
        excluded = {
            name
            for name in before["assets"]
            if name == root or name.startswith(root + "/")
        }
        assert all(not after["assets"][name]["eligible"] for name in excluded)
        assert all(
            after["assets"][name]["status"] == before["assets"][name]["status"]
            for name in excluded
        )
    assert after["parents"] == before["parents"]
    assert {k: v["id"] for k, v in after["assets"].items()} == {
        k: v["id"] for k, v in before["assets"].items()
    }
    if case == "hidden":
        state.update(hidden=False, authoritative=True)
        evidence["runs"].append(scan(world))
        evidence["runs"].append(scan(world))
        assert snapshot(world) == before
    assert release.schema_snapshot == frozen and product.status == "published"
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / (mode + "-" + case + ".json")).write_text(
        json.dumps(evidence, indent=2, default=str)
    )
