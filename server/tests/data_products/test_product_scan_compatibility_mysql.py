"""Actual scans break and recover exact published interfaces without changing lifecycle."""

import re
from copy import deepcopy
from datetime import datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import JsonValue, SecretStr
from sqlalchemy import event, func, select
from sqlalchemy.orm import sessionmaker

from app.assets.model import Asset
from app.authorization.authentication import get_current_principal
from app.connectors import ConnectorRegistry
from app.connectors.models import DiscoveredAsset, DiscoveryBatch, DiscoveryEnumeration
from app.connectors.mysql.mapping import MySQLSyncPolicy, qualified_name
from app.core.credentials import encrypt_password
from app.core.database.session import get_db
from app.data_products import publication_service as publishing
from app.data_products.compatibility_model import ProductCompatibilityAssessment
from app.data_products.compatibility_service import read_compatibility
from app.data_products.model import DataProduct
from app.data_products.publication_schemas import PublishRequest, UiPublicationRequest
from app.main import app
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.source_systems.sync_service import run_source_system_sync
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_release_schema_snapshot_mysql import (
    publish_scanned,
)
from tests.data_products.test_release_schema_snapshot_mysql import (
    scanning_catalogue as scanning_catalogue,
)
from tests.data_products.test_release_schema_snapshot_mysql import (
    scanning_world as scanning_world,
)
from tests.source_systems.test_sync_orchestration_mysql import FakeConnector


def scan(
    world,
    *,
    source=None,
    table_name="customers",
    columns=("id",),
    data_type="bigint",
    mode="complete",
    nullable=True,
    omit_type=False,
    unsupported_constraints=False,
):
    # Exercise the ordinary metadata worker with authoritative table and column observations.
    db = world.db
    if source is None:
        source = SourceSystem(
            code="compat_" + uuid4().hex[:12],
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
    db.commit()
    root = qualified_name(source.code, "finance")
    table = root + "/" + table_name

    def batches(_scope):
        # Missing columns are certified only by complete enumeration, never by an empty response alone.
        assets = [
            DiscoveredAsset(
                asset_type_code="database", name="finance", external_qualified_name=root
            ),
            DiscoveredAsset(
                asset_type_code="table",
                name=table_name,
                external_qualified_name=table,
                parent_external_qualified_name=root,
                metadata_json={}
                if unsupported_constraints
                else {
                    "primary_key": None,
                    "foreign_keys": [],
                    "indexes": [],
                    "constraints": [],
                },
            ),
        ]
        for position, name in enumerate(columns):
            attributes: dict[str, JsonValue] = {
                "nullable": False if name == "id" else nullable
            }
            if not omit_type:
                attributes["native_type"] = data_type
            assets.append(
                DiscoveredAsset(
                    asset_type_code="column",
                    name=name,
                    external_qualified_name=table + "/" + name,
                    parent_external_qualified_name=table,
                    attributes=attributes,
                    metadata_json={
                        "ordinal_position": position + 1,
                        **({} if unsupported_constraints else {"constraints": []}),
                        "column_key": "",
                        "column_default": None,
                    },
                )
            )
        yield DiscoveryBatch(assets=tuple(assets), is_complete=False)
        yield DiscoveryBatch(
            enumerations=(
                DiscoveryEnumeration(
                    container_identity=root,
                    asset_type_codes=("table", "column"),
                    status="complete",
                ),
                DiscoveryEnumeration.model_validate(
                    {
                        "container_identity": table,
                        "asset_type_codes": ("column",),
                        "status": mode,
                    }
                ),
            ),
            is_complete=mode == "complete",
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
    assert result.status in {"succeeded", "partially_succeeded"}, (
        result.error_code,
        result.error_message,
    )
    return (
        result,
        source,
        db.scalar(
            select(Asset).where(
                Asset.source_system_id == source.id,
                Asset.external_qualified_name == table,
            )
        ),
    )


@pytest.mark.parametrize(
    "change", ["remove_column", "rename_table", "rename_column", "type"]
)
@pytest.mark.parametrize("unsupported_constraints", [False, True])
def test_scan_breaks_and_recovers_without_changing_published_status(
    scanning_world, change, unsupported_constraints
):
    # Demonstrated damage is retained, and a subsequent restored scan verifies recovery.
    world = scanning_world
    _, source, table = scan(world, unsupported_constraints=unsupported_constraints)
    release = publish_scanned(world, table)
    product = world.products[0]
    frozen = deepcopy(release.schema_snapshot)
    # A scan must not make the Product appear revised, even when its health changes.
    product.last_updated = datetime(2026, 1, 1)
    world.db.flush()
    published_fields = {
        field: getattr(product, field)
        for field in (
            "name",
            "definition",
            "type",
            "update_frequency",
            "data_product_owner_id",
            "ownership_acknowledged",
            "domain_id",
            "certification_status",
            "status",
            "family_id",
            "major_version",
            "environment",
            "current_published_version",
            "last_updated",
        )
    }
    stored = publishing.read_release(
        product.id, release.version, world.db, world.requester
    )
    frozen_release = {
        column.key: deepcopy(getattr(stored, column.key))
        for column in stored.__table__.columns
    }
    scan(world, source=source, unsupported_constraints=unsupported_constraints)
    assert product.compatibility_status == "compatible"
    assert {
        field: getattr(product, field) for field in published_fields
    } == published_fields
    broken, _, _ = scan(
        world,
        source=source,
        columns=()
        if change == "remove_column"
        else ("renamed_id",)
        if change == "rename_column"
        else ("id",),
        table_name="renamed" if change == "rename_table" else "customers",
        data_type="varchar(20)" if change == "type" else "bigint",
        unsupported_constraints=unsupported_constraints,
    )
    response = read_compatibility(product.id, world.db, world.requester)
    assert response.status == "broken" and product.status == "published"
    assert response.version == "1.0.0" and response.sources[0].scan_run_id == broken.id
    assert any(item.category == "breaking" for item in response.sources[0].findings)
    assert {
        field: getattr(product, field) for field in published_fields
    } == published_fields
    scan(world, source=source, unsupported_constraints=unsupported_constraints)
    assert (
        product.compatibility_status == "compatible" and product.status == "published"
    )
    assessments = list(
        world.db.scalars(
            select(ProductCompatibilityAssessment)
            .where(ProductCompatibilityAssessment.release_id == release.id)
            .order_by(ProductCompatibilityAssessment.id)
        )
    )
    assert [item.status for item in assessments] == [
        "compatible",
        "broken",
        "compatible",
    ]
    assert release.schema_snapshot == frozen
    # Re-read persisted evidence so an unchanged response object cannot hide a baseline/YAML rewrite.
    stored = publishing.read_release(
        product.id, release.version, world.db, world.requester
    )
    assert {
        column.key: getattr(stored, column.key) for column in stored.__table__.columns
    } == frozen_release
    assert {
        field: getattr(product, field) for field in published_fields
    } == published_fields


def test_partial_scan_cannot_clear_break_and_omitted_facts_are_unknown(scanning_world):
    # Retained provider metadata cannot impersonate a fresh observation or verified repair.
    world = scanning_world
    _, source, table = scan(world)
    publish_scanned(world, table)
    product = world.products[0]
    scan(world, source=source, omit_type=True)
    assert product.compatibility_status == "unknown"
    scan(world, source=source, data_type="varchar(20)")
    assert product.compatibility_status == "broken"
    scan(world, source=source, mode="incomplete")
    assert product.compatibility_status == "broken"
    scan(world, source=source)
    assert product.compatibility_status == "compatible"


def test_latest_published_version_becomes_the_scan_baseline(scanning_world):
    # A newly released column must be protected even though the original release never promised it.
    world = scanning_world
    _, source, table = scan(world)
    first = publish_scanned(world, table)
    product = world.products[0]
    scan(world, source=source, columns=("id", "country"))
    assert product.compatibility_status == "compatible"
    request = publishing.ui_declaration(
        product.id,
        UiPublicationRequest(version="1.1.0", expected_current_version="1.0.0"),
        world.db,
        world.requester,
    )
    second = publishing.publish(
        request, world.db, world.requester, channel="steward_ui"
    )
    assert product.compatibility_status == "not_assessed"
    scan(world, source=source)
    response = read_compatibility(product.id, world.db, world.requester)
    assert response.status == "broken" and response.version == "1.1.0"
    assert response.sources[0].findings
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(ProductCompatibilityAssessment)
            .where(ProductCompatibilityAssessment.release_id == second.id)
        )
        == 1
    )
    first_elements = first.schema_snapshot["elements"]
    assert isinstance(first_elements, dict) and len(first_elements) == 2
    scan(world, source=source, columns=("id", "country"))
    assert product.compatibility_status == "compatible"


def test_new_required_column_is_breaking_and_all_published_majors_are_checked(
    scanning_world,
):
    # Shared physical Assets are independently checked against each major's current promises.
    world = scanning_world
    _, source, table = scan(world)
    first = publish_scanned(world, table)
    product = world.products[0]
    document = deepcopy(first.declaration)
    document["version"] = "2.0.0"
    second = publishing.publish(
        PublishRequest(
            declaration=document,
            family_id=product.family_id,
            predecessor_id=product.id,
            confirmed=True,
        ),
        world.db,
        world.requester,
        channel="api",
    )
    scan(world, source=source, columns=("id", "required"), nullable=False)
    successor = world.db.get_one(DataProduct, second.data_product_id)
    assert product.compatibility_status == successor.compatibility_status == "broken"
    assert product.status == successor.status == "published"


def test_multiple_sources_require_independent_complete_results(scanning_world):
    # Repairing one source cannot erase another source's break or missing assessment.
    world = scanning_world
    _, one, table_one = scan(world)
    _, two, table_two = scan(world)
    first = publish_scanned(world, table_one)
    product = world.products[0]
    request = publishing.ui_declaration(
        product.id,
        UiPublicationRequest(
            version="1.1.0",
            expected_current_version=first.version,
            exposed_asset_ids=[table_one.id, table_two.id],
        ),
        world.db,
        world.requester,
    )
    publishing.publish(request, world.db, world.requester, channel="steward_ui")
    scan(world, source=one)
    assert product.compatibility_status == "unknown"
    scan(world, source=two, columns=())
    assert product.compatibility_status == "broken"
    scan(world, source=one)
    assert product.compatibility_status == "broken"
    scan(world, source=two)
    assert product.compatibility_status == "compatible"


def test_current_compatibility_endpoint_reports_evidence_and_enforces_auth(
    scanning_world,
):
    # Product readers can inspect current findings without altering release history.
    world = scanning_world
    _, source, table = scan(world)
    publish_scanned(world, table)
    scan(world, source=source, columns=())
    product = world.products[0]
    app.dependency_overrides[get_db] = lambda: world.db
    app.dependency_overrides[get_current_principal] = lambda: world.requester
    try:
        with TestClient(app) as client:
            response = client.get(f"/data-products/{product.id}/compatibility")
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "broken"
        assert response.json()["sources"][0]["findings"]
        world.requester.is_disabled = True
        with pytest.raises(HTTPException) as denied:
            read_compatibility(product.id, world.db, world.requester)
        assert denied.value.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_only_affected_current_products_are_locked(scanning_world):
    # A source completion cannot block unrelated published Products just to discover that they are unrelated.
    world = scanning_world
    _, affected_source, affected_table = scan(world)
    affected = world.products[0]
    first_release = publish_scanned(world, affected_table)
    unrelated = DataProduct(
        name=uuid4().hex,
        definition="Independent source interface",
        type="subject-oriented",
        update_frequency="daily",
        domain_id=affected.domain_id,
        data_product_owner_id=world.requester.id,
        certification_status=False,
        ownership_acknowledged=True,
    )
    world.db.add(unrelated)
    world.db.commit()
    world.products.insert(0, unrelated)
    _, unrelated_source, unrelated_table = scan(world)
    publish_scanned(world, unrelated_table)
    world.products.pop(0)
    world.db.commit()
    locked = []

    def capture(connection, cursor, statement, parameters, context, executemany):
        # Capture only Product row-lock identifiers; provider content and SQL payloads are never persisted.
        normalized = " ".join(statement.split())
        if (
            re.search(r'\bFROM (?:\S+\.)?"?data_product"?(?:\s|$)', normalized)
            and "FOR UPDATE" in normalized
        ):
            locked.extend(
                parameters.values() if isinstance(parameters, dict) else parameters
            )

    bind = world.db.get_bind()
    event.listen(bind, "before_cursor_execute", capture)
    try:
        scan(world, source=affected_source)
    finally:
        event.remove(bind, "before_cursor_execute", capture)
    assert affected.compatibility_status == "compatible"
    assert affected.id in locked and unrelated.id not in locked
    assert unrelated.compatibility_status == "not_assessed"
    assert affected.compatibility_version == first_release.version
    from app.data_products.compatibility_service import _references_source

    legacy = deepcopy(first_release.schema_snapshot)
    legacy.pop("asset_identities", None)
    assert _references_source(legacy, affected_source.id, world.db)
    assert not _references_source(legacy, unrelated_source.id, world.db)
