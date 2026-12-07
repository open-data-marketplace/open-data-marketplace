"""Controlled failure scenarios use real MySQL policies, lifecycle, search and lineage persistence."""

from collections.abc import Mapping
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from pydantic import TypeAdapter
from sqlalchemy import select

from app.assets.lineage_service import read_lineage
from app.assets.model import Asset, AssetRelationship
from app.assets.service import list_assets
from app.connectors import ConnectorRegistry
from app.connectors.errors import (
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorPermissionError,
)
from app.connectors.models import DiscoveryEnumeration, DiscoveryScope
from app.mcp.marketplace_search import SearchMarketplaceInput, keyword_candidates
from app.search.service import search_marketplace
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.source_systems.sync_service import run_source_system_sync
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector
from app.unity_catalog.connector.mapping import UnityCatalogSyncPolicy
from tests.connectors.unity_catalog.test_unity_catalog_views_mysql import configure
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def scan(world, mode="normal", requested=None, catalog_id=None, *, lineage=False):
    # The actual adapter and pagination client consume controlled responses; shared services and MySQL are real.
    db, factory, _, source, _ = world
    db.refresh(source)
    if lineage:
        # Dependencies are requested independently, using the same controlled provider and real worker.
        from app.unity_catalog.lineage.schedule_service import enqueue_lineage

        run = enqueue_lineage(db, world[2], source.id)
    else:
        run = enqueue_source_sync(source, db)
    if requested is not None:
        run.scope_json = {"requested": requested.model_dump(mode="json")}
    db.commit()
    calls = []

    def response(
        path: str, query: Mapping[str, str | int | bool], **_kwargs
    ) -> dict[str, object]:
        calls.append((path, dict(query)))
        if path.endswith("/catalogs"):
            # A complete root inventory can positively establish that an earlier catalog disappeared.
            if mode == "removed_catalog":
                return {"catalogs": []}
            if mode == "ambiguous_catalog":
                # Contradictory parent identity claims must hold the root population out of reconciliation.
                return {
                    "catalogs": [
                        {"name": "main", "catalog_id": catalog_id},
                        {"name": "other", "catalog_id": catalog_id},
                    ]
                }
            return {
                "catalogs": [
                    {
                        "name": "renamed_main"
                        if mode == "renamed_catalog403"
                        else "main",
                        **({"catalog_id": catalog_id} if catalog_id else {}),
                    }
                ]
            }
        if path.endswith("/schemas"):
            if mode in {"catalog403", "renamed_catalog403"}:
                raise ConnectorPermissionError()
            # Absence from a successful parent listing differs from an inaccessible child scope.
            if mode == "removed_schema":
                return {"schemas": [{"name": "accessible"}]}
            return {
                "schemas": [
                    {
                        "name": "renamed_sales"
                        if mode == "renamed_schema403"
                        else "sales",
                        **({"schema_id": "sales-id"} if catalog_id else {}),
                    },
                    {"name": "accessible"},
                ]
            }
        if not path.endswith("/tables"):
            # Standalone lineage reads positive view dependencies; detail loss never erases earlier evidence.
            from urllib.parse import unquote

            if mode != "normal":
                raise ConnectorDiscoveryError()
            catalog, schema, name = unquote(path.rsplit("/", 1)[-1]).split(".")
            return {
                "name": name,
                "table_type": "VIEW" if name == "report" else "EXTERNAL",
                "view_dependencies": {
                    "dependencies": [
                        {"table": {"table_full_name": f"{catalog}.{schema}.anchor"}}
                    ]
                    if name == "report"
                    else []
                },
            }
        schema = str(query["schema_name"])
        if mode == "renamed_schema403" and schema == "renamed_sales":
            # The stable parent moved, but its children remain unreadable rather than known absent.
            raise ConnectorPermissionError()
        if (
            mode in {"page_failure", "schema403", "repeated_token", "bad_object"}
            and schema == "accessible"
        ):
            return {"tables": []}
        if schema == "sales" and mode == "schema403":
            raise ConnectorPermissionError()
        if schema == "sales" and query.get("page_token"):
            if mode == "page_failure":
                raise ConnectorConnectionError()
            return {"tables": [], "next_page_token": "loop"}
        rows: list[dict[str, object]] = [
            {
                "name": "anchor",
                "table_id": schema + "-t",
                "table_type": "EXTERNAL",
                "columns": [{"name": "id", "type_name": "LONG"}],
            },
            {
                "name": "report",
                "table_id": schema + "-v",
                "table_type": "VIEW",
                "columns": [{"name": "id", "type_name": "LONG"}],
                "view_dependencies": {
                    "dependencies": [
                        {"table": {"table_full_name": "main." + schema + ".anchor"}}
                    ]
                },
            },
        ]
        if schema == "sales" and mode in {"page_failure", "repeated_token"}:
            return {"tables": rows[:1], "next_page_token": "loop"}
        if schema == "sales" and mode == "bad_object":
            rows[1]["columns"] = [{"nullable": False}]
        if mode == "detail404":
            if schema == "sales":
                rows[1].pop("view_dependencies")
            else:
                rows.append(
                    {
                        "name": "new_sibling",
                        "table_id": "new",
                        "table_type": "EXTERNAL",
                        "columns": [],
                    }
                )
        return {"tables": rows}

    def create(**kwargs):
        # No production network response is intercepted; only this isolated test adapter is patched.
        actual = UnityCatalogMetadataConnector(**kwargs)
        actual._client._get = response
        # This controlled fixture explicitly returns an unfiltered population; live Databricks never gains this trust.
        actual._client.authoritative_inventory = True
        return actual

    registry = ConnectorRegistry()
    registry.register(
        "unity_catalog", create, sync_policy_factory=UnityCatalogSyncPolicy
    )
    with patch.object(
        UnityCatalogRestClient,
        "_get",
        lambda _client, path, query, **kwargs: response(path, query, **kwargs),
    ):
        result = run_source_system_sync(
            run.id, registry=registry, session_factory=factory
        )
    db.expire_all()
    return result, calls


def all_assets(world):
    # History assertions deliberately opt into retained excluded rows rather than weakening normal visibility.
    return list(
        world[0].scalars(
            select(Asset)
            .where(Asset.source_system_id == world[3].id)
            .execution_options(include_excluded_assets=True)
        )
    )


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("page_failure", "unavailable"),
        ("schema403", "forbidden"),
        ("repeated_token", "failed"),
        ("bad_object", "incomplete"),
    ],
)
def test_partial_schema_preserves_unseen_and_evidence_while_empty_sibling_reconciles(
    world, mode, expected
):
    # Healthy empty schemas reconcile independently; failed scopes retain manual lifecycle and all prior evidence.
    configure(world, namespace_exclusions=False)
    initial, _ = scan(world)
    assert initial.status == "succeeded"
    assert scan(world, lineage=True)[0].status == "succeeded"
    db = world[0]
    assets = all_assets(world)
    prior_ids = {a.id for a in assets}
    held = next(
        a
        for a in assets
        if a.name == "report" and "/sales/" in a.external_qualified_name
    )
    held.status = "deprecated"
    manual = Asset(
        asset_type_id=held.asset_type_id,
        source_system_id=world[3].id,
        name="manual",
        origin="manual",
    )
    db.add(manual)
    db.commit()
    evidence = {
        e.id: (e.relationship_id, e.last_run_id)
        for e in db.scalars(select(SourceLineageObservation))
    }
    result, calls = scan(world, mode)
    assert (
        result.status == "partially_succeeded"
        and result.error_code == "incomplete_discovery"
    )
    assert result.assets_marked_missing == 4
    # Metadata failures preserve earlier standalone lineage without invoking another extraction.
    assert result.lineage_result is None
    rows = all_assets(world)
    assert next(a for a in rows if a.id == held.id).status == "deprecated"
    assert next(a for a in rows if a.id == manual.id).status == "active"
    assert prior_ids.issubset({a.id for a in rows})
    assert {
        e.id: (e.relationship_id, e.last_run_id)
        for e in db.scalars(select(SourceLineageObservation))
    } == evidence
    scopes = {
        e.container_identity: e
        for e in TypeAdapter(list[DiscoveryEnumeration]).validate_python(
            (result.scope_json or {}).get("enumerations")
        )
    }
    assert scopes[f"unity_catalog://{world[3].code}/main/sales"].status == expected
    assert (
        scopes[f"unity_catalog://{world[3].code}/main/accessible"].status == "complete"
    )
    inventory = {
        c.name: c
        for c in db.scalars(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == world[3].id,
                DiscoveredContainer.kind.in_(("catalog", "schema")),
            )
        )
    }
    assert (
        not inventory["sales"].enumeration_complete
        and inventory["accessible"].enumeration_complete
    )
    technical = list(
        db.scalars(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == world[3].id,
                DiscoveredContainer.kind.in_(("table", "view")),
            )
        )
    )
    assert technical and all(not row.enumeration_complete for row in technical)
    if mode == "repeated_token":
        assert (
            len(
                [
                    q
                    for path, q in calls
                    if path.endswith("/tables") and q["schema_name"] == "sales"
                ]
            )
            == 2
        )


def test_disappeared_detail_keeps_metadata_siblings_and_existing_lineage(world):
    # Optional lineage detail failure happens after metadata commit and never retires previous supporting evidence.
    configure(world, namespace_exclusions=False)
    scan(world)
    assert scan(world, lineage=True)[0].status == "succeeded"
    db = world[0]
    evidence = set(db.scalars(select(SourceLineageObservation.id)))
    assert evidence
    result, _ = scan(world, "detail404")
    assert result.status == "partially_succeeded" and result.assets_created == 1
    assert result.assets_marked_missing == 0
    assert result.lineage_result is None
    failed_lineage, _ = scan(world, "detail404", lineage=True)
    assert (
        failed_lineage.lineage_result
        and failed_lineage.lineage_result.status == "unavailable"
    )
    assert set(db.scalars(select(SourceLineageObservation.id))) == evidence
    assert any(a.name == "new_sibling" for a in all_assets(world))


def test_excluded_schema_not_traversed_or_disclosed_and_reinclusion_reuses_ids(world):
    # Exclusion wins over explicit domains and requested scopes on every normal catalogue surface.
    configure(world, namespace_exclusions=False)
    scan(world)
    db, factory, admin, source, domains = world
    before = all_assets(world)
    view = next(
        a
        for a in before
        if a.name == "report" and "/sales/" in a.external_qualified_name
    )
    kept_ids = {a.id for a in before}
    edge_ids = set(db.scalars(select(AssetRelationship.id)))
    source_id, admin_id, view_id = source.id, admin.id, view.id
    identity = f"unity_catalog://{source.code}/main/sales"
    from uuid import uuid4

    from app.source_systems import filter_group_service
    from app.source_systems.filter_group_schemas import GroupInput, GroupSaveInput
    from app.source_systems.scan_schemas import FilterGroupPolicyInput, GroupFilterInput
    from tests.source_systems.test_filter_groups_mysql import parent_settings

    key = str(uuid4())
    apply(world, draft(world, parent_settings(key, domains[1].id, pattern="main")))
    group = filter_group_service.manage_group(
        db,
        admin,
        source.id,
        GroupInput(
            name="Sales exclusions",
            domain_id=domains[1].id,
        ),
    )
    filter_group_service.save_filters(
        db,
        admin,
        source.id,
        group.id,
        GroupSaveInput(
            group_revision=group.revision,
            active_policy_id=group.active_policy_id,
            settings=FilterGroupPolicyInput(
                scope_rules=[
                    GroupFilterInput(
                        name="Locked sales",
                        kind="schema",
                        pattern="sales",
                        match="exact",
                        action="exclude",
                    )
                ]
            ),
        ),
    )
    result, calls = scan(
        world, requested=DiscoveryScope(catalogs=("main",), schemas=("sales",))
    )
    assert (
        result.status == "succeeded"
        and result.assets_created == 0
        and result.assets_marked_missing == 0
    )
    assert not any(path.endswith("/tables") for path, _ in calls)
    assert {a.id for a in all_assets(world)} == kept_ids
    assert (
        set(
            db.scalars(
                select(AssetRelationship.id).execution_options(
                    include_excluded_assets=True
                )
            )
        )
        == edge_ids
    )
    with factory() as fresh:
        # Fresh ordinary sessions match HTTP/MCP requests instead of returning cached administration objects.
        actor = fresh.get(type(admin), admin_id)
        listed = list_assets(
            fresh,
            asset_type_ids=None,
            statuses=None,
            source_system_ids=[source_id],
            search="report",
            offset=0,
            limit=100,
        )
        assert view_id not in {a.id for a in listed.items}
        searched = search_marketplace(
            fresh,
            actor,
            "report",
            entity_type="data_asset",
            source_system_ids=[source_id],
        )
        assert view_id not in {a.id for a in searched.results}
        with pytest.raises(HTTPException) as error:
            read_lineage(view_id, fresh, direction="both", depth=2, level="table")
        assert error.value.status_code == 404
        # Exclusion hides discovery results, not an authorized existing Asset reference.
        from app.assets.service import read_asset

        assert read_asset(view_id, fresh).id == view_id
        visible = fresh.scalar(
            select(Asset).where(
                Asset.source_system_id == source_id, Asset.name == "report"
            )
        )
        assert visible is not None
        assert all(
            e.source_asset_id != view_id and e.target_asset_id != view_id
            for e in fresh.scalars(select(AssetRelationship))
        )
    with patch("app.mcp.marketplace_search.SessionLocal", factory):
        matches, _ = keyword_candidates(
            SearchMarketplaceInput(query="report"), admin, ["data_asset"]
        )
        assert view_id not in {a.id for a in matches}
    assert identity in {
        e.container_identity
        for e in TypeAdapter(list[DiscoveryEnumeration]).validate_python(
            (result.scope_json or {}).get("enumerations")
        )
        if e.status == "excluded"
    }
    from app.source_systems.filter_group_model import FilterGroup

    stored_group = db.get_one(FilterGroup, group.id)
    db.refresh(stored_group)
    filter_group_service.save_filters(
        db,
        admin,
        source.id,
        group.id,
        GroupSaveInput(
            group_revision=stored_group.revision,
            active_policy_id=stored_group.active_policy_id,
            settings=FilterGroupPolicyInput(),
        ),
    )
    restored, _ = scan(world)
    assert restored.assets_created == 0
    assert {a.id for a in all_assets(world)} == kept_ids
    assert set(db.scalars(select(AssetRelationship.id))) == edge_ids


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_filter_exclusion_records_reason_without_importing_schema(
    world, monkeypatch, mode
):
    from uuid import uuid4

    from app.source_systems import filter_group_service
    from app.source_systems.filter_group_model import FilterGroup
    from app.source_systems.filter_group_schemas import GroupInput, GroupSaveInput
    from app.source_systems.scan_schemas import FilterGroupPolicyInput, GroupFilterInput
    from tests.source_systems.test_filter_groups_mysql import parent_settings

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
    configure(world, namespace_exclusions=False)
    db, _, admin, source, domains = world
    key = str(uuid4())
    apply(world, draft(world, parent_settings(key, domains[0].id, pattern="main")))
    from tests.source_systems.test_filter_groups_mysql import discover_catalog

    discover_catalog(db, source, "main")
    group = filter_group_service.manage_group(
        db, admin, source.id, GroupInput(name="Sales filters", domain_id=domains[0].id)
    )
    saved = filter_group_service.save_filters(
        db,
        admin,
        source.id,
        group.id,
        GroupSaveInput(
            group_revision=group.revision,
            active_policy_id=group.active_policy_id,
            settings=FilterGroupPolicyInput(
                scope_rules=[
                    GroupFilterInput(
                        name="Exclude sales",
                        kind="schema",
                        match="exact",
                        pattern="sales",
                    )
                ]
            ),
        ),
    )

    # Coverage explains intentional narrowing without creating an Asset or visiting its children.
    result, calls = scan(world)
    assert result.status == "succeeded"
    assert not any(
        path.endswith("/tables") and query.get("schema_name") == "sales"
        for path, query in calls
    )
    identity = f"unity_catalog://{source.code}/main/sales"
    container = db.scalars(
        select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == source.id,
            DiscoveredContainer.canonical_identity == identity,
        )
    ).one()
    container_id = container.id
    assert container.imported_asset_id is None and not container.enumeration_complete
    assert container.diagnostics is not None
    assert container.diagnostics["state"] == "excluded"
    assert container.diagnostics["run_id"] == result.id
    assert container.diagnostics["filter_group_id"] == group.id
    assert container.diagnostics["filter_group_policy_id"] == saved.id
    assert container.diagnostics["filter_group_rule_index"] == 0
    assert (
        "Excluded by Filter Group filter: Exclude sales"
        in container.diagnostics["explanation"]
    )
    assert not any(
        identity in (asset.external_qualified_name or "") for asset in all_assets(world)
    )

    # Reopening scope replaces obsolete exclusion evidence with successful observed coverage.
    filter_group_service.delete_group(
        db, admin, source.id, group.id, db.get_one(FilterGroup, group.id).revision
    )
    restored, _ = scan(world)
    db.refresh(container)
    assert restored.status == "succeeded"
    assert container.id == container_id and container.imported_asset_id is not None
    assert container.enumeration_complete and container.diagnostics is None


@pytest.mark.parametrize("discovery_mode", ["legacy", "staged"])
@pytest.mark.parametrize("narrow", [False, True])
def test_stale_child_inventory_coverage_invalidated_only_in_requested_scope(
    world, narrow, discovery_mode, monkeypatch
):
    # An inaccessible parent invalidates old child proofs; narrow requests preserve unrelated inventory evidence.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", discovery_mode)
    configure(world, namespace_exclusions=False)
    assert scan(world)[0].status == "succeeded"
    db = world[0]
    requested = DiscoveryScope(schemas=("sales",)) if narrow else None
    result, _ = scan(
        world, "schema403" if narrow else "catalog403", requested=requested
    )
    assert result.status == "partially_succeeded" and result.assets_marked_missing == 0
    inventory = {
        c.name: c
        for c in db.scalars(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == world[3].id,
                DiscoveredContainer.kind.in_(("catalog", "schema")),
            )
        )
    }
    assert not inventory["sales"].enumeration_complete
    assert inventory["accessible"].enumeration_complete is narrow
    # A failed parent clears its retained relation proofs and keeps unaffected sibling proofs.
    relations = list(
        db.scalars(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == world[3].id,
                DiscoveredContainer.kind.in_(("table", "view")),
            )
        )
    )
    assert len(relations) == 4
    for relation in relations:
        assert relation.enumeration_complete is (
            narrow and "/accessible/" in relation.qualified_name
        )


@pytest.mark.parametrize("conflict", [False, True])
def test_pending_or_conflicting_schema_never_traversed_or_reconciled(world, conflict):
    # Domain assignment cannot grant scope, and ambiguous domain mappings cannot import or delete descendants.
    configure(world, namespace_exclusions=False)
    assert scan(world)[0].status == "succeeded"
    db, _, _, source, domains = world
    ids = {a.id for a in all_assets(world)}
    rules = [
        DomainRuleInput(
            name="First",
            kind="schema",
            pattern="sales",
            action="domain",
            domain_id=domains[0].id,
        )
    ]
    if conflict:
        rules.append(
            DomainRuleInput(
                name="Conflicting",
                kind="schema",
                pattern="sales",
                action="domain",
                domain_id=domains[1].id,
            )
        )
    from pydantic import ValidationError

    # Retired schema ownership rules are rejected before publication and cannot alter the accepted inventory.
    with pytest.raises(ValidationError, match="Catalog rules require catalog targets"):
        draft(world, PolicyInput(domain_rules=rules))
    assert {a.id for a in all_assets(world)} == ids


@pytest.mark.parametrize("mode", ["removed_schema", "removed_catalog"])
@pytest.mark.parametrize("discovery_mode", ["legacy", "staged"])
def test_confirmed_parent_absence_reconciles_only_eligible_discovered_descendants(
    world, monkeypatch, mode, discovery_mode
):
    # Confirmed parent absence must reconcile children while retaining governance, archived intent and evidence.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", discovery_mode)
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
    configure(world, namespace_exclusions=False)
    assert scan(world)[0].status == "succeeded"
    db = world[0]
    rows = all_assets(world)
    prefix = f"unity_catalog://{world[3].code}/main"
    if mode == "removed_schema":
        prefix += "/sales"
    deprecated = next(
        a for a in rows if a.name == "anchor" and "/sales/" in a.external_qualified_name
    )
    deprecated.status = "deprecated"
    archived = next(
        a
        for a in rows
        if a.name == "anchor" and "/accessible/" in a.external_qualified_name
    )
    archived.status = "archived"
    manual = Asset(
        asset_type_id=deprecated.asset_type_id,
        source_system_id=world[3].id,
        name="manual retained",
        origin="manual",
        external_qualified_name=prefix + "/manual-retained",
    )
    db.add(manual)
    db.commit()
    expected = {
        a.id
        for a in rows
        if a.status in {"active", "deprecated"}
        and (
            a.external_qualified_name == prefix
            or a.external_qualified_name.startswith(prefix + "/")
        )
    }
    evidence = {
        (e.id, e.relationship_id, e.upstream_asset_id, e.downstream_asset_id)
        for e in db.scalars(select(SourceLineageObservation))
    }
    result, _ = scan(world, mode)
    assert result.assets_marked_missing == len(expected)
    assert {a.id for a in all_assets(world) if a.status == "missing"} == expected
    assert db.get_one(Asset, archived.id).status == "archived"
    assert db.get_one(Asset, manual.id).status == "active"
    assert (
        db.get_one(Asset, deprecated.id).metadata_json["_lifecycle_before_missing"]
        == "deprecated"
    )
    assert evidence == {
        (e.id, e.relationship_id, e.upstream_asset_id, e.downstream_asset_id)
        for e in db.scalars(select(SourceLineageObservation))
    }


def test_forbidden_parent_inventory_does_not_prove_descendant_absence(world):
    # A successful catalog listing does not permit reconciliation under a forbidden schema listing.
    configure(world, namespace_exclusions=False)
    assert scan(world)[0].status == "succeeded"
    prior = {a.id: a.status for a in all_assets(world)}
    result, _ = scan(world, "catalog403")
    assert result.status == "partially_succeeded" and result.assets_marked_missing == 0
    assert {a.id: a.status for a in all_assets(world)} == prior


@pytest.mark.parametrize("mode", ["renamed_catalog403", "renamed_schema403"])
def test_parent_rename_followed_by_forbidden_children_preserves_unseen_inventory(
    world, mode
):
    # Seeing the same parent identity at a new locator is not evidence that its old child paths disappeared.
    configure(world, namespace_exclusions=False)
    assert scan(world, catalog_id="stable-catalog")[0].status == "succeeded"
    prior = {a.id: a.status for a in all_assets(world)}
    result, _ = scan(world, mode, catalog_id="stable-catalog")
    assert result.status == "partially_succeeded" and result.assets_marked_missing == 0
    assert {a.id: a.status for a in all_assets(world)} == prior


@pytest.mark.parametrize("mode", ["removed_schema", "removed_catalog"])
def test_confirmed_parent_absence_never_overrides_exclusions(world, mode):
    # Explicit exclusions hold history even when a complete listing proves the physical container is gone.
    configure(world, namespace_exclusions=False)
    assert scan(world)[0].status == "succeeded"
    rule = ScopeRuleInput(
        name="Keep excluded history", kind="catalog", pattern="main", action="exclude"
    )
    apply(world, draft(world, PolicyInput(scope_rules=[rule])))
    prior = {a.id: a.status for a in all_assets(world)}
    result, _ = scan(world, mode)
    assert result.assets_marked_missing == 0
    assert {a.id: a.status for a in all_assets(world)} == prior


def test_complete_root_inventory_cannot_expand_an_explicit_requested_scope(world):
    # A narrowed scan cannot reconcile historical roots which the caller did not request.
    configure(world, namespace_exclusions=False)
    assert scan(world)[0].status == "succeeded"
    prior = {a.id: a.status for a in all_assets(world)}
    result, _ = scan(world, requested=DiscoveryScope(catalogs=("another_catalog",)))
    assert result.assets_marked_missing == 0
    assert {a.id: a.status for a in all_assets(world)} == prior


def test_ambiguous_parent_inventory_cannot_authorize_missing(world):
    # An ambiguous root is neither a reliable observed parent nor proof that its retained descendants disappeared.
    configure(world, namespace_exclusions=False)
    assert scan(world, catalog_id="stable-catalog")[0].status == "succeeded"
    prior = {a.id: a.status for a in all_assets(world)}
    result, _ = scan(world, "ambiguous_catalog", catalog_id="stable-catalog")
    assert result.status == "partially_succeeded" and result.assets_marked_missing == 0
    assert {a.id: a.status for a in all_assets(world)} == prior
