"""Real MySQL scan integration: immutable input, eligibility, graph and independent evidence."""

from collections.abc import Iterator

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.assets.lineage_service import read_lineage
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.assets.relationship_service import delete_relationship
from app.connectors import ConnectorRegistry
from app.connectors.lineage import FileLineageProvider, LineageFile
from app.connectors.models import DiscoveredAsset, DiscoveryBatch, DiscoveryScope
from app.connectors.mysql.mapping import MySQLSyncPolicy, qualified_name
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.source_systems.sync_service import run_source_system_sync
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_sync_orchestration_mysql import FakeConnector


def document(source, *, complete=True, extras=()):
    # Explicit observations are assertions by a provider, never inferred from table names.
    row = {
        "upstream": {
            "qualified_name": qualified_name(source.code, "finance", "customers")
        },
        "downstream": {
            "qualified_name": qualified_name(source.code, "sales", "ledger")
        },
    }
    return LineageFile.model_validate(
        {
            "version": 1,
            "provider_id": "integration",
            "complete": complete,
            "observations": [row, *extras],
        }
    )


def run(world, data=None, *, enabled=True, complete=True, provider_override=None):
    # Use the real queue, transactions, policy evaluator and generic collector with an isolated deterministic adapter.
    db, factory, _, source, _ = world
    source.import_lineage = enabled
    source.lineage_configuration = {
        "provider": "fixture_file",
        "fixture": (data or document(source)).model_dump(mode="json"),
    }
    db.commit()
    queued = enqueue_source_sync(source, db)
    db.commit()

    def batches(scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # Metadata creates both identities before the separate lineage phase runs.
        for root, table in (("finance", "customers"), ("sales", "ledger")):
            yield DiscoveryBatch(
                is_complete=False,
                assets=(
                    DiscoveredAsset(
                        asset_type_code="database",
                        name=root,
                        external_qualified_name=qualified_name(source.code, root),
                    ),
                ),
            )
            yield DiscoveryBatch(
                is_complete=False,
                assets=(
                    DiscoveredAsset(
                        asset_type_code="table",
                        name=table,
                        external_qualified_name=qualified_name(
                            source.code, root, table
                        ),
                        parent_external_qualified_name=qualified_name(
                            source.code, root
                        ),
                    ),
                ),
            )
        if complete:
            yield DiscoveryBatch(is_complete=True)

    class ProviderConnector(FakeConnector):
        def lineage_provider(self, fixture=None):
            # Adapter-local test data exercises the same normalized provider contract as the actual Unity file adapter.
            if provider_override is not None:
                return provider_override
            assert fixture is not None
            return FileLineageProvider(fixture)

    registry = ConnectorRegistry()
    registry.register(
        "mysql",
        lambda **kwargs: ProviderConnector(batches),
        sync_policy_factory=MySQLSyncPolicy,
    )
    result = run_source_system_sync(
        queued.id, registry=registry, session_factory=factory
    )
    db.expire_all()
    return result


def flow_for_source(db, source_id):
    # A schema shared by the module can retain edges from other Sources.
    observations = select(SourceLineageObservation.relationship_id).where(
        SourceLineageObservation.source_system_id == source_id
    )
    return db.scalars(
        select(AssetRelationship)
        .join(AssetRelationshipType)
        .where(
            AssetRelationshipType.code == "data_flow",
            AssetRelationship.id.in_(observations),
        )
    ).one()


def test_direction_scope_identity_deduplication_and_idempotency(world):
    db, _, _, source, _ = world
    first = document(source)
    base = first.observations[0].model_dump()
    extra = [
        base,
        {**base, "observation_id": "second-support"},
        {
            "upstream": base["upstream"],
            "downstream": {
                "qualified_name": qualified_name(source.code, "sales", "missing")
            },
        },
        {
            "upstream": base["upstream"],
            "downstream": {
                "qualified_name": qualified_name(source.code, "archive", "hidden_name")
            },
        },
        {
            "upstream": base["upstream"],
            "downstream": {"qualified_name": "mysql://external_source/finance/table"},
        },
    ]
    policy = draft(
        world,
        PolicyInput(
            scope_rules=[
                ScopeRuleInput(
                    name="mandatory archive",
                    kind="database",
                    pattern="archive",
                    action="exclude",
                )
            ]
        ),
    )
    apply(world, policy)
    data = document(source, extras=extra)
    result = run(world, data)
    assert result.lineage_result is not None
    assert result.lineage_result.relationships_created == 1
    assert result.lineage_result.observations_deduplicated == 1
    assert result.lineage_result.unresolved_endpoints == 1
    assert result.lineage_result.excluded_endpoints == 1
    assert result.lineage_result.external_endpoints == 1
    assert "hidden_name" not in result.lineage_result.model_dump_json()
    edge = flow_for_source(db, source.id)
    assert db.get_one(Asset, edge.source_asset_id).name == "customers"
    assert db.get_one(Asset, edge.target_asset_id).name == "ledger"
    evidence = list(
        db.scalars(
            select(SourceLineageObservation).where(
                SourceLineageObservation.source_system_id == source.id
            )
        )
    )
    assert len(evidence) == 2 and len({e.relationship_id for e in evidence}) == 1
    second = run(world, data)
    assert second.assets_created == 0
    assert (
        second.lineage_result
        and second.lineage_result.relationships_created == 0
        and second.lineage_result.relationships_refreshed == 1
    )
    assert (
        len(
            list(
                db.scalars(
                    select(SourceLineageObservation).where(
                        SourceLineageObservation.source_system_id == source.id
                    )
                )
            )
        )
        == 2
    )
    snapshot = db.get_one(SourceSystemSyncRun, result.id).lineage_snapshot
    assert snapshot and snapshot["import_lineage"] is True


def test_disabled_partial_and_incomplete_preserve_manual_and_provider_evidence(world):
    db, _, admin, source, _ = world
    run(world, enabled=False)
    assets = {
        a.name: a
        for a in db.scalars(select(Asset).where(Asset.source_system_id == source.id))
    }
    edge_type = db.scalar(
        select(AssetRelationshipType.id).where(
            AssetRelationshipType.code == "data_flow"
        )
    )
    edge = AssetRelationship(
        relationship_type_id=edge_type,
        source_asset_id=assets["customers"].id,
        target_asset_id=assets["ledger"].id,
        metadata_json={
            "origin": "manual",
            "description": "independent human assertion",
        },
    )
    db.add(edge)
    db.commit()
    imported = run(world)
    assert (
        imported.lineage_result and imported.lineage_result.relationships_refreshed == 1
    )
    db.refresh(edge)
    assert edge.metadata_json == {
        "origin": "manual",
        "description": "independent human assertion",
    }
    partial = run(
        world,
        LineageFile(
            version=1, provider_id="integration", observations=[], complete=False
        ),
    )
    assert (
        partial.status == "partially_succeeded"
        and partial.lineage_result
        and partial.lineage_result.status == "partial"
    )
    incomplete = run(world, complete=False)
    assert incomplete.lineage_result and incomplete.lineage_result.status == "partial"
    assert incomplete.lineage_result.observations_fetched == 0
    disabled = run(world, enabled=False)
    assert disabled.lineage_result and disabled.lineage_result.status == "disabled"
    assert db.get(AssetRelationship, edge.id)
    assert db.scalar(
        select(SourceLineageObservation.id).where(
            SourceLineageObservation.relationship_id == edge.id
        )
    )
    with pytest.raises(HTTPException) as error:
        delete_relationship(edge.id, db, admin)
    assert error.value.status_code == 409
    db.rollback()


def test_source_domain_boundary_is_not_an_exclusion(world):
    # Source assignments can differ across a lineage edge; explicit source exclusions hide retained endpoints.
    db, _, _, source, domains = world
    settings = PolicyInput(
        domain_rules=[
            DomainRuleInput(
                name=root,
                kind="database",
                pattern=root,
                action="domain",
                domain_id=domain.id,
            )
            for root, domain in zip(("finance", "sales"), domains, strict=True)
        ]
    )
    apply(world, draft(world, settings))
    result = run(world)
    assert result.lineage_result and result.lineage_result.relationships_created == 1
    edge = flow_for_source(db, source.id)
    upstream, downstream = (
        db.get_one(Asset, edge.source_asset_id),
        db.get_one(Asset, edge.target_asset_id),
    )
    assert upstream.effective_data_domain_id != downstream.effective_data_domain_id
    graph = read_lineage(
        upstream.id, db, level="table", direction="downstream", depth=1
    )
    assert any(item.id == edge.id for item in graph.edges)
    settings.scope_rules.append(
        ScopeRuleInput(
            name="Exclude sales", kind="database", pattern="sales", action="exclude"
        )
    )
    apply(world, draft(world, settings))
    db.expire_all()
    graph = read_lineage(
        upstream.id, db, level="table", direction="downstream", depth=1
    )
    assert not graph.edges and all(node.id != downstream.id for node in graph.nodes)
    assert db.scalar(
        select(SourceLineageObservation.id).where(
            SourceLineageObservation.relationship_id == edge.id
        )
    )


def test_configuration_permissions_and_immutable_queue_input(world):
    # A group editor remains unable to change source-wide collection, even through guessed direct routes.
    from uuid import uuid4

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.exc import DBAPIError

    from app.application_domains.model import ApplicationDomain
    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.source_systems.filter_group_model import FilterGroup, FilterGroupMember
    from app.source_systems.lineage_router import router
    from app.users.model import User

    db, _, admin, source, _ = world
    team = User(
        username=source.code + "_editor", password="unused", email="", role="guest"
    )
    db.add(team)
    db.flush()
    application = ApplicationDomain(
        name=source.code + "_app", description="", application_domain_owner_id=team.id
    )
    db.add(application)
    db.flush()
    db.add(
        FilterGroup(
            source_system_id=source.id,
            name="Delegated team",
            description="",
            source_rule_key=str(uuid4()),
            active=True,
            revision=1,
            author_id=admin.id,
        )
    )
    db.flush()
    configured = db.scalar(
        select(FilterGroup).where(FilterGroup.source_system_id == source.id)
    )
    db.add(
        FilterGroupMember(
            source_system_id=source.id,
            group_id=configured.id,
            user_id=team.id,
            author_id=admin.id,
        )
    )
    db.commit()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: team
    client = TestClient(app)
    url = f"/source-systems/{source.id}/lineage-settings"
    assert client.get(url).status_code == 403
    assert client.put(url, json={"import_lineage": True}).status_code == 403
    # Canonical branch ownership, unlike Filter Group membership, grants Source operation.
    source.application_domain_id = application.id
    db.commit()
    assert client.get(url).status_code == 200
    assert client.put(url, json={"import_lineage": False}).status_code == 200
    app.dependency_overrides[get_current_user] = lambda: admin
    assert client.get(url).json()["import_lineage"] is False
    assert client.put(url, json={"import_lineage": True}).status_code == 200
    queued = enqueue_source_sync(source, db)
    db.commit()
    assert queued.lineage_snapshot and queued.lineage_snapshot["import_lineage"] is True
    # A queued scan retains both its pinned input and the committed source settings.
    assert client.put(url, json={"import_lineage": False}).status_code == 409
    db.rollback()
    assert client.get(url).json()["import_lineage"] is True
    with pytest.raises(DBAPIError):
        queued.lineage_snapshot = {}
        db.flush()
    db.rollback()
    db.refresh(queued)
    assert queued.lineage_snapshot and queued.lineage_snapshot["import_lineage"] is True
    app.dependency_overrides.clear()


def test_unsupported_permission_denied_and_provider_failure_preserve_metadata(world):
    # Provider failures have separate outcomes; committed metadata and earlier valid lineage pages survive.
    from app.connectors.lineage import LineagePage, UnsupportedLineageProvider

    db, _, _, source, _ = world
    unsupported = run(world, provider_override=UnsupportedLineageProvider())
    assert unsupported.assets_created == 4
    assert unsupported.status == "partially_succeeded"
    assert (
        unsupported.lineage_result
        and unsupported.lineage_result.unsupported_capability == 1
    )

    class Denied(FileLineageProvider):
        def fetch(self, identities, *, is_cancelled, timeout_seconds):
            # A permission failure is distinct from unsupported and successful empty collection.
            yield LineagePage(status="permission_denied")

    denied = run(world, provider_override=Denied(document(source)))
    assert denied.lineage_result and denied.lineage_result.status == "permission_denied"
    assert denied.assets_created == 0 and denied.status == "partially_succeeded"

    class FailedAfterPage(FileLineageProvider):
        def fetch(self, identities, *, is_cancelled, timeout_seconds):
            # Complete prior transactions cannot be lost when a later provider page fails.
            yield LineagePage(
                observations=[self.document.observations[0]], next_cursor="more"
            )
            raise RuntimeError("private-provider-error-and-hidden-name")

    failed = run(world, provider_override=FailedAfterPage(document(source)))
    assert failed.status == "partially_succeeded"
    assert failed.lineage_result and failed.lineage_result.status == "error"
    assert failed.lineage_result.relationships_created == 1
    assert failed.lineage_result.errors == 1
    assert "private-provider" not in failed.lineage_result.model_dump_json()
    assert db.scalar(
        select(SourceLineageObservation.id).where(
            SourceLineageObservation.source_system_id == source.id
        )
    )


def test_existing_view_endpoint_uses_the_shared_directional_graph(world):
    # A lineage reference cannot create a View; an already registered eligible View can participate.
    from app.assets.model import AssetType

    db, _, _, source, _ = world
    run(world, enabled=False)
    view_type = db.scalar(select(AssetType.id).where(AssetType.code == "view"))
    assert view_type
    view = Asset(
        asset_type_id=view_type,
        source_system_id=source.id,
        name="registered_view",
        external_qualified_name=qualified_name(
            source.code, "finance", "registered_view"
        ),
        origin="manual",
        status="active",
    )
    db.add(view)
    db.commit()
    data = document(source)
    data.observations[0] = data.observations[0].model_copy(
        update={
            "downstream": data.observations[0].downstream.model_copy(
                update={"qualified_name": view.external_qualified_name}
            )
        }
    )
    result = run(world, data)
    assert result.lineage_result and result.lineage_result.relationships_created == 1
    graph = read_lineage(view.id, db, level="table", direction="upstream", depth=1)
    assert graph.root_asset_type == "view" and graph.edges


def test_legacy_asset_with_another_connector_identity_cannot_enter_lineage(world):
    # Matching a Source ID alone is insufficient when an older manual registration uses another connector's URI.
    from app.assets.model import AssetType

    db, _, _, source, _ = world
    run(world, enabled=False)
    table_type = db.scalar(select(AssetType.id).where(AssetType.code == "table"))
    assert table_type
    legacy = Asset(
        asset_type_id=table_type,
        source_system_id=source.id,
        name="wrong_connector_identity",
        external_qualified_name=f"unity_catalog://{source.code}/finance/wrong_connector_identity",
        origin="manual",
        status="active",
    )
    db.add(legacy)
    db.commit()
    data = document(source)
    data.observations[0] = data.observations[0].model_copy(
        update={
            "downstream": data.observations[0].downstream.model_copy(
                update={"qualified_name": legacy.external_qualified_name}
            )
        }
    )
    result = run(world, data)
    assert result.assets_created == 0
    assert result.lineage_result and result.lineage_result.relationships_created == 0
    assert result.lineage_result.excluded_endpoints == 1
