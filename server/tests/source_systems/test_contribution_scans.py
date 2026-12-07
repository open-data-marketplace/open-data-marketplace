"""Scan batches require the resolved Asset domains to allow catalogue contributions."""

from sqlalchemy import select

from app.assets.model import Asset
from app.connectors import ConnectorRegistry
from app.connectors.models import DiscoveryBatch, DiscoveryScope
from app.connectors.mysql.mapping import MySQLSyncPolicy, qualified_name
from app.domains.feature_scope import DomainFeatureScope
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.sync_service import run_source_system_sync
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import scan
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_sync_orchestration_mysql import Context, FakeConnector


def test_disabled_catalogue_blocks_materialization_and_reset_restores_default(world):
    db, _factory, _actor, source, domains = world
    setting = DomainFeatureScope(
        domain_id=domains[0].id, catalogue_foundation_enabled=False
    )
    db.add(setting)
    db.commit()
    denied = scan(world)
    assert denied.status == "failed"
    assert denied.error_code == "domain_contribution_disabled"
    assert not list(
        db.scalars(select(Asset).where(Asset.source_system_id == source.id))
    )
    # Removing configuration enables this exact domain again without changing the Source or its scan policy.
    db.delete(setting)
    db.commit()
    allowed = scan(world)
    assert allowed.status == "succeeded"
    assert list(db.scalars(select(Asset).where(Asset.source_system_id == source.id)))


def test_pause_between_batches_preserves_history_and_rolls_back_current_batch(world):
    db, factory, _actor, source, domains = world
    context = Context(source.id, source.code)
    run = SourceSystemSyncRun(source_system_id=source.id, trigger_type="manual")
    db.add(run)
    db.commit()

    def batches(_scope: DiscoveryScope):
        # The first batch has committed before the connector produces the next one.
        yield DiscoveryBatch(
            assets=(context.item("database", "one"),), is_complete=False
        )
        db.add(
            DomainFeatureScope(
                domain_id=domains[0].id, catalogue_foundation_enabled=False
            )
        )
        db.commit()
        yield DiscoveryBatch(
            assets=(context.item("table", "one", "blocked"),), is_complete=False
        )
        yield DiscoveryBatch(is_complete=True)

    registry = ConnectorRegistry()
    registry.register(
        "mysql",
        lambda **_kwargs: FakeConnector(batches),
        sync_policy_factory=MySQLSyncPolicy,
    )
    result = run_source_system_sync(run.id, registry=registry, session_factory=factory)
    assert result.status == "failed"
    assert result.error_code == "domain_contribution_disabled"
    retained = list(
        db.scalars(select(Asset).where(Asset.source_system_id == source.id))
    )
    assert len(retained) == 1
    assert retained[0].external_qualified_name == qualified_name(source.code, "one")
    assert retained[0].status == "active"


def test_discovery_and_cancellation_remain_operational_when_contributions_pause(world):
    # Discovery inventory is operational read evidence; cancelling queued work never materializes catalogue content.
    from app.source_systems.progress import cancel_scan

    db, _factory, actor, source, domains = world
    db.add(
        DomainFeatureScope(domain_id=domains[0].id, catalogue_foundation_enabled=False)
    )
    db.commit()
    discovered = scan(world, discovery=True)
    assert discovered.status == "succeeded"
    assert not list(
        db.scalars(select(Asset).where(Asset.source_system_id == source.id))
    )
    queued = SourceSystemSyncRun(source_system_id=source.id, trigger_type="manual")
    db.add(queued)
    db.commit()
    cancelled = cancel_scan(source.id, queued.id, db, actor)
    assert cancelled.status == "cancelled"


def test_private_buffer_discard_is_allowed_but_shared_policy_discard_is_restricted(
    world,
):
    # Pausing contributions preserves private entered work and executable policy history independently.
    import pytest
    from fastapi import HTTPException

    from app.source_systems import catalog_editor_service as editor
    from app.source_systems.catalog_schemas import (
        CatalogEditorContent,
        CatalogEditorUpdate,
    )
    from app.source_systems.scan_schemas import PolicyInput
    from app.source_systems.scan_service import discard_draft, save_draft

    db, _factory, actor, source, domains = world
    policy = save_draft(db, actor, source.id, PolicyInput())
    content = CatalogEditorContent(
        name="Unsaved proposal", expression="customer_*", domain=""
    )
    saved = editor.save(
        db,
        actor,
        source.id,
        policy.id,
        CatalogEditorUpdate(
            revision=0, base_policy_revision=policy.revision, content=content
        ),
    )
    db.add(
        DomainFeatureScope(domain_id=domains[0].id, catalogue_foundation_enabled=False)
    )
    db.commit()
    with pytest.raises(HTTPException) as denial:
        editor.save(
            db,
            actor,
            source.id,
            policy.id,
            CatalogEditorUpdate(
                revision=saved.revision,
                base_policy_revision=policy.revision,
                content=content.model_copy(update={"name": "Changed"}),
            ),
        )
    assert denial.value.status_code == 403
    db.rollback()
    assert editor.get(db, actor, source.id, policy.id).content == content
    cleared = editor.save(
        db,
        actor,
        source.id,
        policy.id,
        CatalogEditorUpdate(
            revision=saved.revision, base_policy_revision=policy.revision, content=None
        ),
    )
    assert cleared.content is None
    with pytest.raises(HTTPException) as denial:
        discard_draft(db, actor, source.id, policy.id, policy.revision)
    assert denial.value.status_code == 403
    db.rollback()
