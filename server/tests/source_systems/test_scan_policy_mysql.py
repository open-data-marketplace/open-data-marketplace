"""Scan policy publication, visibility and reconciliation on isolated PostgreSQL 8."""

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import sessionmaker

from app.assets.model import Asset, AssetType
from app.connectors import ConnectorRegistry
from app.connectors.models import DiscoveredAsset, DiscoveryBatch, DiscoveryScope
from app.connectors.mysql.mapping import MySQLSyncPolicy, qualified_name
from app.core.credentials import encrypt_password
from app.core.database.session import engine
from app.domains.model import Domain
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.source_systems.scan_service import get_policy, preview, publish, save_draft
from app.source_systems.sync_service import run_source_system_sync
from app.users.model import User
from tests.source_systems.test_sync_orchestration_mysql import FakeConnector

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


@pytest.fixture
def world(mysql_catalogue):
    # Each test creates independent sources; only the module-owned schema is discarded.
    isolated, _ = mysql_catalogue
    factory = sessionmaker(isolated, expire_on_commit=False)
    with factory() as db:
        admin = User(username=uuid4().hex, email="", password="unused", role="admin")
        db.add(admin)
        db.flush()
        domains = [
            Domain(
                name=uuid4().hex, description="Governance", functional_owner_id=admin.id
            )
            for _ in range(2)
        ]
        db.add_all(domains)
        db.flush()
        source = SourceSystem(
            code="scan_" + uuid4().hex[:12],
            name=uuid4().hex,
            source_type="mysql",
            data_domain_id=domains[0].id,
        )
        db.add(source)
        db.flush()
        db.add(
            SourceSystemConnection(
                source_system_id=source.id,
                connector_type="mysql",
                host="localhost",
                port=3306,
                username="reader",
                encrypted_password=encrypt_password(SecretStr("fixture")),
                is_enabled=True,
            )
        )
        db.commit()
        yield db, factory, admin, source, domains


def scan(world, *, complete=True, table=True, discovery=False):
    # Deterministic source metadata exercises the real worker and identity reconciliation.
    db, factory, _admin, source, _domains = world
    db.refresh(source)
    run = enqueue_source_sync(source, db)
    run.job_kind = "discovery" if discovery else "sync"
    db.commit()

    def batches(scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        yield DiscoveryBatch(
            assets=(
                DiscoveredAsset(
                    asset_type_code="database",
                    name="finance",
                    external_qualified_name=qualified_name(source.code, "finance"),
                ),
            ),
            is_complete=False,
        )
        if table and scope.include_tables:
            yield DiscoveryBatch(
                assets=(
                    DiscoveredAsset(
                        asset_type_code="table",
                        name="customers",
                        external_qualified_name=qualified_name(
                            source.code, "finance", "customers"
                        ),
                        parent_external_qualified_name=qualified_name(
                            source.code, "finance"
                        ),
                    ),
                ),
                is_complete=False,
            )
        if complete:
            yield DiscoveryBatch(is_complete=True)

    registry = ConnectorRegistry()
    registry.register(
        "mysql",
        lambda **_kwargs: FakeConnector(batches),
        sync_policy_factory=MySQLSyncPolicy,
    )
    return run_source_system_sync(run.id, registry=registry, session_factory=factory)


def draft(world, data):
    # Author and source ownership come from authenticated service input.
    db, _factory, admin, source, _domains = world
    if source.source_type in {"unity_catalog", "databricks_unity_catalog"}:
        # Supported catalog mappings have stable logical keys, shared by their scope and ownership rules.
        from uuid import NAMESPACE_URL, uuid5

        def keyed(rule):
            # Preserve explicit mapping identities; fixture-authored mappings remain stable across revisions.
            identity = "|".join(
                str(value)
                for value in (
                    source.code,
                    rule.kind,
                    rule.match,
                    rule.pattern,
                    rule.parent_identity,
                    "exclude"
                    if isinstance(rule, ScopeRuleInput) and rule.action == "exclude"
                    else "include",
                )
            )
            return (
                rule
                if rule.logical_key
                else rule.model_copy(
                    update={"logical_key": str(uuid5(NAMESPACE_URL, identity))}
                )
            )

        scopes = [keyed(rule) for rule in data.scope_rules]
        domains = [keyed(rule) for rule in data.domain_rules]
        for rule in scopes:
            if (
                rule.kind == "catalog"
                and rule.action == "include"
                and not any(
                    domain.logical_key == rule.logical_key for domain in domains
                )
            ):
                # Catalog admission is always paired with an explicit business ownership choice.
                domains.append(
                    DomainRuleInput(
                        name=rule.name,
                        kind="catalog",
                        match=rule.match,
                        pattern=rule.pattern,
                        logical_key=rule.logical_key,
                        action="enterprise_shared",
                    )
                )
        data = PolicyInput.model_validate(
            {**data.model_dump(), "scope_rules": scopes, "domain_rules": domains}
        )
    return save_draft(db, admin, source.id, data)


def apply(world, record):
    # Publication binds the current inventory and Assets through the preview token.
    db, _factory, admin, source, _domains = world
    db.refresh(source)
    stored = get_policy(db, source.id, record.id)
    return publish(
        db, admin, source.id, record.id, preview(db, source, stored).token, False
    )


def test_repeat_scans_incomplete_missing_and_manual_lifecycle(world):
    # Incomplete scans preserve unseen metadata; full eligible scans alone establish missing.
    assert scan(world).status == "succeeded"
    db, _factory, _admin, source, _domains = world
    assets = list(db.scalars(select(Asset).where(Asset.source_system_id == source.id)))
    ids = {a.id for a in assets}
    table = next(a for a in assets if a.asset_type.code == "table")
    table.status = "deprecated"
    db.commit()
    assert scan(world).assets_created == 0
    db.refresh(table)
    assert table.status == "deprecated"
    assert scan(world, complete=False, table=False).assets_marked_missing == 0
    db.refresh(table)
    assert table.status == "deprecated"
    assert scan(world, table=False).assets_marked_missing == 1
    assert scan(world).assets_created == 0
    db.refresh(table)
    assert table.status == "deprecated"
    assert {
        a.id
        for a in db.scalars(select(Asset).where(Asset.source_system_id == source.id))
    } == ids


def test_discovery_does_not_create_assets(world):
    # Source configuration sees container names independently of the Marketplace catalogue.
    result = scan(world, discovery=True)
    assert result.status == "succeeded" and result.assets_created == 0
    db, _factory, _admin, source, _domains = world
    assert (
        db.scalar(select(Asset.id).where(Asset.source_system_id == source.id)) is None
    )
    inventory = db.scalars(
        select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == source.id
        )
    ).one()
    assert inventory.enumeration_complete and inventory.imported_asset_id is None

    # Name inventory already owns connector-qualified identities even before any Assets are imported.
    from app.source_systems.schemas import SourceSystemUpdate
    from app.source_systems.service import update_source_system

    with pytest.raises(HTTPException) as error:
        update_source_system(
            source.id, SourceSystemUpdate(code=source.code + "_renamed"), db, world[2]
        )
    assert error.value.status_code == 409
    db.rollback()


def test_exclusion_hides_assets_and_reinclusion_reuses_identity(world):
    # Policy scope never rewrites a manually chosen lifecycle status or destroys relationships.
    assert scan(world).status == "succeeded"
    db, _factory, _admin, source, _domains = world
    original = list(
        db.scalars(select(Asset).where(Asset.source_system_id == source.id))
    )
    policy = draft(
        world,
        PolicyInput(
            scope_rules=[
                ScopeRuleInput(
                    name="Hold finance",
                    kind="database",
                    pattern="finance",
                    action="exclude",
                )
            ]
        ),
    )
    apply(world, policy)
    db.expire_all()
    assert (
        list(db.scalars(select(Asset).where(Asset.source_system_id == source.id))) == []
    )
    # Public Source counts follow eligibility even though identity protection retains all imported Assets.
    from app.source_systems.service import _count_assets

    assert _count_assets(source.id, db) == 0
    assert _count_assets(source.id, db, include_excluded=True) == len(original)
    assert scan(world, table=False).assets_marked_missing == 0
    receipt = db.scalar(
        select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == source.id,
            DiscoveredContainer.kind == "table",
        )
    )
    assert receipt is not None
    db.refresh(receipt)
    assert not receipt.enumeration_complete
    apply(world, draft(world, PolicyInput()))
    assert scan(world).assets_created == 0
    assert {
        a.id
        for a in db.scalars(select(Asset).where(Asset.source_system_id == source.id))
    } == {a.id for a in original}


def test_domain_override_conflict_and_stale_preview(world):
    # Explicit Asset overrides survive rule changes, while ambiguous inherited assignments are held out.
    assert scan(world).status == "succeeded"
    db, _factory, admin, source, domains = world
    table = db.scalars(
        select(Asset)
        .join(AssetType)
        .where(Asset.source_system_id == source.id, AssetType.code == "table")
    ).one()
    table.data_domain_id = domains[1].id
    db.commit()
    record = draft(
        world,
        PolicyInput(
            domain_rules=[
                DomainRuleInput(
                    name="Shared",
                    kind="database",
                    pattern="finance",
                    action="enterprise_shared",
                )
            ]
        ),
    )
    stale = preview(db, source, get_policy(db, source.id, record.id)).token
    table.description = "Changed after preview"
    db.commit()
    with pytest.raises(HTTPException) as error:
        publish(db, admin, source.id, record.id, stale, False)
    assert error.value.status_code == 409
    db.rollback()
    apply(world, record)
    db.refresh(table)
    assert (
        table.effective_domain_id == domains[1].id
        and table.assignment_origin == "explicit"
    )
    record = draft(
        world,
        PolicyInput(
            domain_rules=[
                DomainRuleInput(
                    name="First",
                    kind="database",
                    match="glob",
                    pattern="f*",
                    action="domain",
                    domain_id=domains[0].id,
                ),
                DomainRuleInput(
                    name="Second",
                    kind="database",
                    match="glob",
                    pattern="*e",
                    action="domain",
                    domain_id=domains[1].id,
                ),
            ]
        ),
    )
    assert preview(db, source, get_policy(db, source.id, record.id)).conflicts == 1
    apply(world, record)
    assert (
        db.scalar(select(Asset.id).where(Asset.source_system_id == source.id)) is None
    )

    # A domain conflict holds import out without pretending the namespace enumeration failed.
    result = scan(world)
    assert result.status == "partially_succeeded" and result.domain_conflicts == 1
    container = db.scalars(
        select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == source.id,
            DiscoveredContainer.kind == "database",
        )
    ).one()
    db.refresh(container)
    assert container.enumeration_complete


def test_published_immutability_source_consistency_and_authorization(world):
    # SQL guards and FK constraints back the same invariants exposed by authorized APIs.
    db, _factory, admin, source, domains = world
    record = apply(world, draft(world, PolicyInput()))
    with pytest.raises(DBAPIError), db.begin_nested():
        db.connection().execute(
            text(
                "UPDATE source_scan_policy SET default_scan_action='exclude' WHERE id=:id"
            ),
            {"id": record.id},
        )
    other = SourceSystem(
        code=uuid4().hex,
        name=uuid4().hex,
        source_type="mysql",
        active_scan_policy_id=record.id,
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(other)
        db.flush()
    guest = User(username=uuid4().hex, email="", password="unused", role="guest")
    db.add(guest)
    db.commit()
    with pytest.raises(HTTPException) as error:
        save_draft(db, guest, source.id, PolicyInput())
    assert error.value.status_code == 403
    db.rollback()

    # A queued scan pins both its policy and the platform identity before the first batch is imported.
    from app.source_systems.schemas import SourceSystemUpdate
    from app.source_systems.service import update_source_system

    run = enqueue_source_sync(source, db)
    db.commit()
    assert run.scan_policy_id == record.id
    with pytest.raises(HTTPException) as error:
        update_source_system(
            source.id, SourceSystemUpdate(code=source.code + "_renamed"), db, admin
        )
    assert error.value.status_code == 409
    db.rollback()


@pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_UNITY_CATALOG_TEST") != "1",
    reason="requires the explicitly configured local Unity Catalog fixture",
)
def test_local_unity_catalog_metadata_import_and_repeat(world):
    # Real REST metadata imports do not need bearer credentials, SQL endpoints or access to data files.
    db, factory, _admin, source, _domains = world
    source.source_type = "unity_catalog"
    connection = db.scalars(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    ).one()
    connection.connector_type = "unity_catalog"
    connection.host = "localhost"
    connection.port = 8081
    connection.encrypted_password = None
    connection.connection_options_json = {"protocol": "http", "authentication": "none"}
    db.commit()
    for index in range(2):
        run = enqueue_source_sync(source, db)
        run.scope_json = {"catalogs": ["unity"]}
        db.commit()
        result = run_source_system_sync(run.id, session_factory=factory)
        assert result.status == "succeeded"
        assert result.tables_discovered > 0 and result.columns_discovered > 0
        if index:
            assert result.assets_created == 0


def test_application_owner_cannot_assign_unmanaged_domain(world):
    # Application ownership never grants source configuration or Data Domain assignment rights.
    from app.application_domains.model import ApplicationDomain

    db, _factory, _admin, source, domains = world
    owner = User(username=uuid4().hex, email="", password="unused", role="guest")
    db.add(owner)
    db.flush()
    application = ApplicationDomain(
        name=uuid4().hex, description="Custody", application_domain_owner_id=owner.id
    )
    db.add(application)
    db.flush()
    source.application_domain_id = application.id
    db.commit()
    with pytest.raises(HTTPException) as denied:
        save_draft(db, owner, source.id, PolicyInput())
    assert denied.value.status_code == 403
    with pytest.raises(HTTPException) as error:
        save_draft(
            db,
            owner,
            source.id,
            PolicyInput(
                domain_rules=[
                    DomainRuleInput(
                        name="Unauthorized",
                        kind="database",
                        pattern="finance",
                        action="domain",
                        domain_id=domains[0].id,
                    )
                ]
            ),
        )
    assert error.value.status_code == 403
    db.rollback()

    # The platform default cannot be used as an alternate path around mapping-rule authority.
    from app.source_systems.schemas import SourceSystemUpdate
    from app.source_systems.service import update_source_system

    with pytest.raises(HTTPException) as error:
        update_source_system(
            source.id, SourceSystemUpdate(data_domain_id=domains[1].id), db, owner
        )
    assert error.value.status_code == 403
    db.rollback()


def test_policy_http_contract_and_stale_draft(world):
    # The public OpenAPI routes enforce versioned edits and expose explainable decisions.
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    db, _factory, admin, source, _domains = world
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: admin
    client = TestClient(app)
    try:
        base = f"/source-systems/{source.id}/scan-policies"
        response = client.post(base, json={"unmatched_domain_action": "unassigned"})
        assert response.status_code == 201
        record = response.json()
        path = f"{base}/{record['id']}"
        tested = client.post(
            path + "/test",
            json={
                "ancestors": [
                    {
                        "kind": "database",
                        "name": "finance",
                        "canonical_identity": qualified_name(source.code, "finance"),
                    }
                ]
            },
        )
        assert (
            tested.status_code == 200 and tested.json()["domain_kind"] == "unassigned"
        )
        assert client.get(path + "/containers?limit=1").json() == {
            "items": [],
            "total": 0,
            "summary": {
                "included": 0,
                "excluded": 0,
                "pending": 0,
                "conflicting": 0,
                "unmapped": 0,
                "newly_discovered": 0,
            },
            "domain_summary": [],
        }
        review = client.post(path + "/preview").json()
        assert (
            client.put(path, json={"revision": record["revision"] + 1}).status_code
            == 409
        )
        published = client.post(
            path + "/publish", json={"preview_token": review["token"]}
        )
        assert (
            published.status_code == 200 and published.json()["status"] == "published"
        )
        assert (
            client.put(path, json={"revision": record["revision"]}).status_code == 409
        )
    finally:
        app.dependency_overrides.clear()


def test_included_catalog_permits_complete_schema_missing_detection(world):
    # Unity reconciliation requires published catalog admission, independently of child selections.
    from app.unity_catalog.connector.mapping import (
        UnityCatalogSyncPolicy,
        catalog_asset,
        schema_asset,
        table_asset,
    )

    db, factory, _admin, source, _domains = world
    source.source_type = "unity_catalog"
    source.data_domain_id = None
    connection = db.scalars(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    ).one()
    connection.connector_type = "unity_catalog"
    connection.connection_options_json = {"protocol": "http", "authentication": "none"}
    db.commit()
    key = str(uuid4())
    record = draft(
        world,
        PolicyInput(
            default_scan_action="exclude",
            scope_rules=[
                ScopeRuleInput(
                    name="Selected Catalog",
                    kind="catalog",
                    pattern="main",
                    action="include",
                    logical_key=key,
                )
            ],
            domain_rules=[
                DomainRuleInput(
                    name="Selected Catalog",
                    kind="catalog",
                    pattern="main",
                    action="domain",
                    domain_id=_domains[0].id,
                    logical_key=key,
                )
            ],
        ),
    )
    apply(world, record)

    class FixtureConnector(FakeConnector):
        @property
        def connector_type(self):
            # This fixture exercises the real Unity Catalog identity and scope reconciliation.
            return "unity_catalog"

    for include_table in (True, False):

        def batches(
            _scope: DiscoveryScope, selected_table: bool = include_table
        ) -> Iterator[DiscoveryBatch]:
            # Both observations completely enumerate the same selected Schema; only the Table disappears.
            # Use the adapter's normalized identities rather than legacy identity-free fixture DTOs.
            items = [
                catalog_asset(source.code, {"name": "main"}),
                schema_asset(
                    source.code,
                    "main",
                    {"name": "selected"},
                    include_relationships=False,
                ),
            ]
            if selected_table:
                items.append(
                    table_asset(
                        source.code,
                        "main",
                        "selected",
                        {"name": "customers", "table_type": "MANAGED"},
                        include_relationships=False,
                    )
                )
            yield DiscoveryBatch(assets=tuple(items), is_complete=True)

        registry = ConnectorRegistry()
        registry.register(
            "unity_catalog",
            lambda **_kwargs: FixtureConnector(batches),
            sync_policy_factory=UnityCatalogSyncPolicy,
        )
        db.refresh(source)
        run = enqueue_source_sync(source, db)
        db.commit()
        result = run_source_system_sync(
            run.id, registry=registry, session_factory=factory
        )
        assert result.status == "succeeded"
        assert result.assets_discovered == (3 if include_table else 2)
        assert result.assets_marked_missing == (0 if include_table else 1)
    assert (
        db.scalar(
            select(Asset.id)
            .join(AssetType)
            .where(Asset.source_system_id == source.id, AssetType.code == "catalog")
        )
        is not None
    )


def test_source_reporting_filters_effective_domains_without_splitting_platform(world):
    # Cross-domain Assets participate in domain reports while their platform remains one Source System.
    from app.data_management_maturity.advanced import (
        summarize_maturity_by_source_system,
    )
    from app.data_management_maturity.advanced_schemas import SourcesRequest

    db, _factory, admin, source, domains = world
    table_type = db.scalar(select(AssetType.id).where(AssetType.code == "table"))
    for domain in domains:
        db.add(
            Asset(
                asset_type_id=table_type,
                name=uuid4().hex,
                source_system_id=source.id,
                data_domain_id=domain.id,
                status="active",
            )
        )
    db.commit()
    selected = summarize_maturity_by_source_system(
        db,
        admin,
        SourcesRequest(
            domain_ids=[domains[1].id],
            source_system_ids=[source.id],
            kpi_keys=["data_assets_without_description"],
        ),
    )
    assert selected.source_total == 1 and selected.totals.eligible_total == 1
    assert selected.rows[0].source_system_id == source.id
    combined = summarize_maturity_by_source_system(
        db,
        admin,
        SourcesRequest(
            source_system_ids=[source.id], kpi_keys=["data_assets_without_description"]
        ),
    )
    assert combined.source_total == 1 and combined.totals.eligible_total == 2
