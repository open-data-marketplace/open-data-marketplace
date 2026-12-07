"""View scans use real MySQL identity, containment, scope, lineage and lifecycle services."""

from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import select

from app.assets import source_sync_service as sync
from app.assets.lineage_service import read_lineage
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.connectors import ConnectorRegistry
from app.source_systems import filter_group_service
from app.source_systems.filter_group_schemas import GroupDraftInput, GroupInput
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import SourceSystemConnection
from app.source_systems.scan_schemas import (
    DomainRuleInput,
    FilterGroupPolicyInput,
    GroupFilterInput,
    PolicyInput,
    ScopeRuleInput,
)
from app.source_systems.sync_service import run_source_system_sync
from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector
from app.unity_catalog.connector.mapping import UnityCatalogSyncPolicy
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def configure(world, *, namespace_exclusions=True):
    # Isolated sources use the real Unity connector contract without changing development registrations.
    db, _, _, source, _ = world
    source.source_type = "unity_catalog"
    source.data_domain_id = None
    source.import_lineage = True
    source.lineage_configuration = {"provider": "native", "fixture": None}
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    assert connection
    connection.connector_type = "unity_catalog"
    connection.connection_options_json = {"protocol": "http", "authentication": "none"}
    connection.database_name = None
    connection.ssl_mode = "disabled"
    connection.encrypted_password = None
    db.commit()
    key = str(uuid4())
    record = draft(
        world,
        PolicyInput(
            scope_rules=[
                ScopeRuleInput(
                    name="Fixture catalog admission",
                    kind="catalog",
                    match="glob",
                    pattern="*",
                    action="include",
                    logical_key=key,
                ),
            ],
            domain_rules=[
                DomainRuleInput(
                    name="Fixture catalog admission",
                    kind="catalog",
                    match="glob",
                    pattern="*",
                    logical_key=key,
                    action="domain",
                    domain_id=world[4][1].id,
                )
            ],
        ),
    )
    apply(world, record)
    if not namespace_exclusions:
        # HTTP provider fixtures expose only included namespaces and need no exclusion group.
        return
    from tests.source_systems.test_filter_groups_mysql import discover_catalog

    discover_catalog(db, source, "main")
    # Schema exclusions now belong to a Filter Group attached to the current catalog mapping.
    group = filter_group_service.manage_group(
        db,
        world[2],
        source.id,
        GroupInput(name="Fixture exclusions", domain_id=world[4][1].id),
    )
    filters = filter_group_service.save_policy(
        db,
        world[2],
        source.id,
        group.id,
        GroupDraftInput(
            settings=FilterGroupPolicyInput(
                scope_rules=[
                    GroupFilterInput(
                        name="Locked", kind="schema", pattern="held", match="exact"
                    )
                ]
            )
        ),
    )
    review = filter_group_service.preview(db, world[2], source.id, group.id, filters.id)
    filter_group_service.publish(
        db, world[2], source.id, group.id, filters.id, review.token
    )


def scan(world, *, renamed=False, changed_kind=False, absent_columns=False):
    # Controlled provider payloads pass through real mapping and shared execution; no graph persistence is mocked.
    db, factory, _, source, _ = world
    db.refresh(source)
    queued = enqueue_source_sync(source, db)
    db.commit()
    first = "renamed" if renamed else "first"

    def item(name, native, kind, dependencies):
        return {
            "name": name,
            "table_id": native,
            "table_type": kind,
            "columns": None
            if absent_columns and name == first
            else [{"name": "id", "type_name": "LONG", "nullable": False}],
            "view_dependencies": {
                "dependencies": [
                    {"table": {"table_full_name": "main.sales." + n}}
                    for n in dependencies
                ]
            },
        }

    payloads = [
        item("physical", "t", "EXTERNAL", ["second"]),
        item(first, "v1", "VIEW", ["physical", "physical", "not_present"]),
        item("second", "v2", "EXTERNAL" if changed_kind else "VIEW", [first]),
    ]

    def factory_connector(**kwargs):
        with patch(
            "app.unity_catalog.connector.connector.UnityCatalogRestClient"
        ) as client_type:
            actual = UnityCatalogMetadataConnector(**kwargs)
        fake = client_type.return_value
        fake.list_catalogs.side_effect = lambda **_kw: iter([{"name": "main"}])
        fake.list_schemas.side_effect = lambda *_a, **_kw: iter(
            [{"name": "sales"}, {"name": "held"}]
        )

        def tables(_catalog, schema, **_kw):
            assert schema != "held", "Excluded parents must never be traversed"
            return iter(payloads)

        fake.list_tables.side_effect = tables

        def page(operation, *, catalog=None, schema=None, **_kw):
            # Both execution paths consume the same provider fixture through their page contract.
            if operation == "catalogs":
                return list(fake.list_catalogs()), None
            if operation == "schemas":
                return list(fake.list_schemas(catalog)), None
            return list(fake.list_tables(catalog, schema)), None

        fake.read_page.side_effect = page
        return actual

    registry = ConnectorRegistry()
    registry.register(
        "unity_catalog", factory_connector, sync_policy_factory=UnityCatalogSyncPolicy
    )
    result = run_source_system_sync(
        queued.id, registry=registry, session_factory=factory
    )
    db.expire_all()
    return result


def persisted(world):
    # Compare database identities rather than DTO counts alone.
    db, _, _, source, _ = world
    assets = list(db.scalars(select(Asset).where(Asset.source_system_id == source.id)))
    ids = [a.id for a in assets]
    relationships = list(
        db.scalars(
            select(AssetRelationship).where(AssetRelationship.source_asset_id.in_(ids))
        )
    )
    return assets, relationships


def test_mixed_views_rename_idempotency_domain_and_native_cycle(world):
    # Structural scans reuse Assets and containment; independent lineage extraction is covered by its worker tests.
    configure(world)
    first = scan(world)
    assert first.status == "succeeded"
    assert (
        first.tables_discovered,
        first.views_discovered,
        first.columns_discovered,
    ) == (1, 2, 3)
    assert first.lineage_result is None
    assert not world[0].scalar(select(SourceLineageObservation.id).limit(1))
    assets, relationships = persisted(world)
    ids = {a.id for a in assets}
    edge_ids = {r.id for r in relationships}
    views = [a for a in assets if a.asset_type.code == "view"]
    assert len(views) == 2
    assert all(a.effective_data_domain_id == world[4][1].id for a in views)
    first_view = next(a for a in views if a.name == "first")
    # View columns retain their actual view container in graph and generic source-browser contexts.
    column_graph = read_lineage(
        first_view.id, world[0], level="column", direction="both", depth=1
    )
    assert len(column_graph.nodes) == 1
    column = column_graph.nodes[0]
    assert column.table and column.table.id == first_view.id
    # Column roots deliberately retain column-level navigation while naming their view container.
    child_graph = read_lineage(
        column.id, world[0], level="column", direction="both", depth=1
    )
    assert child_graph.root_asset_type == "column"
    assert child_graph.nodes[0].table and child_graph.nodes[0].table.id == first_view.id
    first_view.description = "Curated description"
    world[0].commit()
    second = scan(world)
    assert second.status == "succeeded" and second.assets_created == 0
    assert second.lineage_result is None
    renamed = scan(world, renamed=True)
    assert renamed.status == "succeeded" and renamed.assets_created == 0
    assets, relationships = persisted(world)
    assert {a.id for a in assets} == ids and {r.id for r in relationships} == edge_ids
    updated = next(a for a in assets if a.id == first_view.id)
    assert updated.name == "renamed" and updated.description == "Curated description"


def test_supported_type_change_preserves_identity_and_edges(world):
    # A provider changing kind cannot violate type-bound metadata or silently recreate an Asset.
    configure(world)
    scan(world)
    assets, edges = persisted(world)
    before = {a.id: a.asset_type_id for a in assets}
    result = scan(world, changed_kind=True)
    assert result.status == "succeeded"
    assets, after = persisted(world)
    assert {a.id for a in assets} == set(before)
    assert {r.id for r in after} == {r.id for r in edges}


def test_incomplete_columns_preserve_manual_lineage_and_preclude_missing(world):
    # Partial metadata cannot remove an existing column or reconcile away independently authored lineage.
    configure(world)
    scan(world)
    db = world[0]
    assets, _ = persisted(world)
    table = next(a for a in assets if a.name == "physical")
    view = next(a for a in assets if a.name == "second")
    edge_type = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "data_flow")
    )
    assert edge_type
    edge = sync.upsert_asset_relationship(
        db,
        relationship_type=edge_type,
        source=table,
        target=view,
        metadata_json={"manual_test": "preserve"},
    ).relationship
    db.commit()
    evidence_ids = set(db.scalars(select(SourceLineageObservation.id)))
    result = scan(world, absent_columns=True)
    assert result.status == "partially_succeeded" and result.assets_marked_missing == 0
    assert result.lineage_result is None
    db.refresh(edge)
    assert edge.metadata_json == {"manual_test": "preserve"}
    assert set(db.scalars(select(SourceLineageObservation.id))) == evidence_ids
