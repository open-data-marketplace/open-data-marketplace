"""Atomic logical catalog editing, preview deltas, and full-inventory worklist counts."""

import re
from datetime import UTC, datetime
from time import perf_counter
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

from app import connectors
from app.assets.model import Asset, AssetType
from app.core.dependencies import get_current_user, get_db
from app.main import app
from app.source_systems import catalog_service as service
from app.source_systems.catalog_schemas import (
    CatalogOperation,
    CatalogRuleInput,
    Category,
)
from app.source_systems.scan_model import (
    DiscoveredContainer,
    ScanDomainRule,
    ScanScopeRule,
)
from app.source_systems.scan_schemas import PolicyInput, ScopeRuleInput
from app.source_systems.scan_service import get_policy, preview, publish, save_draft
from app.unity_catalog.connector.mapping import qualified_name
from app.users.model import User
from tests.conftest import isolated_catalogue
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.fixture(scope="module")
def mysql_catalogue():
    # Each validation owns its migrated schema and never resets the development database.
    with isolated_catalogue("_catalog_" + uuid4().hex[:8] + "_test") as catalogue:
        yield catalogue


@pytest.fixture
def catalogs(world):
    db, _factory, actor, source, _domains = world
    source.source_type = "unity_catalog"
    # Catalog mappings govern a domainless connection; assigned connections use Filter Groups.
    source.data_domain_id = None
    now = datetime.now(UTC).replace(tzinfo=None)
    for i in range(205):
        name = f"catalog_{i:03d}"
        db.add(
            DiscoveredContainer(
                source_system_id=source.id,
                kind="catalog",
                name=name,
                canonical_identity=qualified_name(source.code, name),
                qualified_name=qualified_name(source.code, name),
                first_seen_at=now,
                last_seen_at=now,
                enumeration_complete=True,
            )
        )
    db.commit()
    policy = save_draft(
        db,
        actor,
        source.id,
        PolicyInput(catalog_review_enabled=True, default_scan_action="exclude"),
    )
    return policy


def listing(world, policy, category: Category = "needs_review", search="", offset=0):
    db, _, actor, source, _ = world
    return service.worklist(
        db, actor, source.id, policy.id, category, search, offset, 15
    )


def save(world, policy, rule):
    db, _, actor, source, _ = world
    return service.save_operation(
        db,
        actor,
        source.id,
        policy.id,
        CatalogOperation(revision=policy.revision, operation="upsert", rule=rule),
    )


def test_preview_save_delete_undo_and_pagination(world, catalogs):
    db, _, actor, source, _ = world
    assert listing(world, catalogs).counts.needs_review == 205
    rule = CatalogRuleInput(
        name="Archives", action="exclude", match="glob", expression="catalog_0*"
    )
    data = CatalogOperation(revision=catalogs.revision, operation="upsert", rule=rule)
    checked = service.preview_operation(db, actor, source.id, catalogs.id, data, 0, 10)
    assert checked.matching == checked.newly_resolved == 100
    assert checked.blocked == 0
    assert listing(world, catalogs).counts.needs_review == 205
    saved = save(world, catalogs, rule)
    page = listing(world, saved.policy, search="catalog_2", offset=0)
    assert page.counts.all == 205 and page.counts.resolved == 100 and page.total == 5
    assert listing(world, saved.policy, "excluded", offset=15).total == 100
    assert len(listing(world, saved.policy).rules) == 1
    key = listing(world, saved.policy).rules[0].key
    removed = service.save_operation(
        db,
        actor,
        source.id,
        catalogs.id,
        CatalogOperation(revision=saved.policy.revision, operation="delete", key=key),
    )
    assert listing(world, removed.policy).counts.needs_review == 205
    restored = service.save_operation(
        db,
        actor,
        source.id,
        catalogs.id,
        CatalogOperation(
            revision=removed.policy.revision,
            operation="restore",
            restore=removed.previous,
        ),
    )
    assert listing(world, restored.policy).counts.excluded == 100
    with pytest.raises(HTTPException) as error:
        service.save_operation(
            db,
            actor,
            source.id,
            catalogs.id,
            CatalogOperation(
                revision=removed.policy.revision,
                operation="restore",
                restore=saved.previous,
            ),
        )
    assert error.value.status_code == 409


def test_catalog_publication_uses_rules_only_and_leaves_assets_unchanged(
    world, catalogs, monkeypatch, record_property
):
    # Rule validation and publication must not read Assets, change their history, or rediscover Unity metadata.
    db, factory, actor, source, domains = world
    kind = db.scalars(select(AssetType).where(AssetType.code == "table")).one()
    assets = [
        Asset(
            asset_type_id=kind.id,
            source_system_id=source.id,
            name=f"retained_{index}",
            description="Retained business context",
            status="deprecated",
            external_qualified_name=qualified_name(
                source.code, "catalog_001", "schema", f"retained_{index}"
            ),
            assignment_mode="inherited",
            resolved_domain_kind="domain",
            effective_data_domain_id=domains[0].id,
        )
        for index in range(32)
    ]
    db.add_all(assets)
    db.commit()
    # Establish both retained eligibility states independently of domainless import defaults.
    for index, asset in enumerate(assets):
        asset.scan_eligible = index % 2 == 0
    db.commit()
    registry = Mock(wraps=connectors.create_default_registry)
    monkeypatch.setattr(connectors, "create_default_registry", registry)

    def reject_remote_request(*args, **kwargs):
        raise AssertionError("Publishing must use stored metadata, not Unity HTTP")

    monkeypatch.setattr(httpx.Client, "request", reject_remote_request)
    asset_edit_in_progress = False

    def reject_asset_sql(_connection, _cursor, statement, _parameters, _context, _many):
        if asset_edit_in_progress:
            return
        assert not re.search(
            r'\b(?:from|join|update|into)\s+(?:\w+\.)?"?asset(?:_history|_type|_attribute_value)?\b',
            statement,
            re.IGNORECASE,
        ), "Catalog rule publication must not query or update Assets"

    event.listen(factory.kw["bind"], "before_cursor_execute", reject_asset_sql)
    try:
        policy = save(
            world,
            catalogs,
            CatalogRuleInput(
                name="Excluded catalogs",
                action="exclude",
                match="glob",
                expression="catalog_0*",
            ),
        ).policy
        started = perf_counter()
        checked = preview(db, source, get_policy(db, source.id, policy.id))
        record_property("preview_seconds", perf_counter() - started)
        assert checked.existing_assets is checked.excluded_assets is None
        assert (
            checked.domain_changes
            is checked.ownership_exceptions
            is checked.leaving_assets
            is None
        )
        assert checked.validation == []
        # An independent Asset edit cannot invalidate a token that reviews only Mapping rules.
        asset_edit_in_progress = True
        assets[0].description = "Concurrent business update"
        db.commit()
        asset_edit_in_progress = False
        assert (
            preview(db, source, get_policy(db, source.id, policy.id)).token
            == checked.token
        )
        started = perf_counter()
        published = publish(db, actor, source.id, policy.id, checked.token, False)
        record_property("publish_seconds", perf_counter() - started)
        assert published.status == "published"
        assert source.active_scan_policy_id == policy.id
        assert (
            publish(db, actor, source.id, policy.id, checked.token, False) == published
        )
    finally:
        event.remove(factory.kw["bind"], "before_cursor_execute", reject_asset_sql)
    # Publication leaves all retained scan eligibility and lifecycle decisions for the next scan.
    assert all(
        asset.scan_eligible == (index % 2 == 0)
        and asset.status == "deprecated"
        and asset.description
        == ("Concurrent business update" if index == 0 else "Retained business context")
        for index, asset in enumerate(assets)
    )
    assert registry.call_count <= 8


def test_bulk_include_pairs_domain_unassigned_and_is_atomic(world, catalogs):
    db, _, actor, source, domains = world
    ids = [item.id for item in listing(world, catalogs).items[:3]]
    saved = save(
        world,
        catalogs,
        CatalogRuleInput(
            name="Three exact catalogs",
            action="include",
            match="exact",
            container_ids=ids,
            domain_kind="unassigned",
        ),
    )
    page = listing(world, saved.policy)
    assert (
        page.counts.included == 3
        and page.counts.needs_review == 202
        and len(page.rules) == 1
    )
    assert (
        db.scalar(
            select(func.count(ScanScopeRule.id)).where(
                ScanScopeRule.policy_id == catalogs.id
            )
        )
        == 3
    )
    assert (
        db.scalar(
            select(func.count(ScanDomainRule.id)).where(
                ScanDomainRule.policy_id == catalogs.id
            )
        )
        == 3
    )
    with pytest.raises(HTTPException):
        save(
            world,
            saved.policy,
            CatalogRuleInput(
                name="Invalid whole selection",
                action="exclude",
                container_ids=[ids[0], 999999],
            ),
        )
    db.rollback()
    assert listing(world, saved.policy).counts.included == 3
    with pytest.raises(HTTPException):
        save(
            world,
            saved.policy,
            CatalogRuleInput(
                name="Invalid domain",
                action="include",
                expression="catalog_005",
                domain_kind="domain",
                domain_id=999999,
            ),
        )
    db.rollback()
    assert listing(world, saved.policy).policy.revision == saved.policy.revision


def test_unity_catalog_rejects_retired_advanced_rules(world, catalogs):
    # Catalog mappings are now the only supported way to create Unity Catalog rules.
    db, _, actor, source, _ = world
    with pytest.raises(HTTPException, match="catalog mappings") as error:
        save_draft(
            db,
            actor,
            source.id,
            PolicyInput(
                scope_rules=[
                    ScopeRuleInput(
                        name="Retired rule",
                        kind="catalog",
                        pattern="catalog_001",
                        action="exclude",
                    )
                ]
            ),
            catalogs.id,
            catalogs.revision,
        )
    assert error.value.status_code == 422
    assert (
        db.scalar(
            select(func.count())
            .select_from(ScanScopeRule)
            .where(ScanScopeRule.policy_id == catalogs.id)
        )
        == 0
    )


def test_catalog_endpoints_reject_guessed_source_and_policy_identifiers(
    world, catalogs
):
    # Ordinary viewers cannot inspect or mutate administrator drafts by guessing their IDs.
    from app.users.model import User

    db, _, actor, source, _ = world
    viewer = User(username=uuid4().hex, password="unused", email="", role="guest")
    db.add(viewer)
    db.commit()
    operation = CatalogOperation(revision=catalogs.revision, operation="convert")
    for execute in (
        lambda: service.worklist(db, viewer, source.id, catalogs.id, "all", "", 0, 15),
        lambda: service.preview_operation(
            db, viewer, source.id, catalogs.id, operation, 0, 10
        ),
        lambda: service.save_operation(db, viewer, source.id, catalogs.id, operation),
    ):
        with pytest.raises(HTTPException) as denied:
            execute()
        assert denied.value.status_code == 403
    with pytest.raises(HTTPException) as mismatch:
        service.worklist(db, actor, source.id, catalogs.id + 100000, "all", "", 0, 15)
    assert mismatch.value.status_code == 404
    assert listing(world, catalogs).counts.needs_review == 205


def test_new_inventory_uses_published_patterns_and_holds_unmatched_names(
    world, catalogs
):
    # Future discovery reuses the immutable published evaluator, without changing the policy version.
    db, _, actor, source, domains = world
    saved = save(
        world,
        catalogs,
        CatalogRuleInput(
            name="Future finance catalogs",
            action="include",
            match="glob",
            expression="catalog_2*",
            domain_kind="domain",
            domain_id=domains[0].id,
        ),
    )
    record = get_policy(db, source.id, saved.policy.id)
    published = publish(
        db, actor, source.id, record.id, preview(db, source, record).token, False
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    for name in ("catalog_299", "unmatched_new_catalog"):
        db.add(
            DiscoveredContainer(
                source_system_id=source.id,
                kind="catalog",
                name=name,
                canonical_identity=qualified_name(source.code, name),
                qualified_name=qualified_name(source.code, name),
                first_seen_at=now,
                last_seen_at=now,
                enumeration_complete=True,
            )
        )
    db.commit()
    included = listing(world, published, "included", "catalog_299")
    pending = listing(world, published, "needs_review", "unmatched_new_catalog")
    assert included.total == 1 and included.items[0].decision.domain_id == domains[0].id
    assert pending.total == 1 and not pending.items[0].decision.eligible
    assert included.policy.status == "published" and included.policy.id == published.id


def test_complete_snapshot_and_candidate_are_catalog_only_and_read_only(
    world, catalogs
):
    db, _, actor, source, _ = world
    snapshot = service.worklist(db, actor, source.id, catalogs.id, "all", "", 0, None)
    assert len(snapshot.items) == snapshot.total == snapshot.counts.all == 205
    candidate = PolicyInput(
        catalog_review_enabled=True,
        default_scan_action="exclude",
        scope_rules=[
            ScopeRuleInput(
                name="Archives",
                kind="catalog",
                match="glob",
                pattern="catalog_0*",
                logical_key=str(uuid4()),
                action="exclude",
            )
        ],
    )
    checked = service.worklist(
        db,
        actor,
        source.id,
        catalogs.id,
        "all",
        "",
        0,
        None,
        proposal=CatalogOperation(
            revision=catalogs.revision, operation="restore", restore=candidate
        ),
    )
    assert checked.counts.excluded == 100
    assert len(checked.items) == 205
    assert listing(world, catalogs).counts.needs_review == 205
    assert get_policy(db, source.id, catalogs.id).revision == catalogs.revision
    with pytest.raises(HTTPException) as error:
        service.worklist(
            db,
            actor,
            source.id,
            catalogs.id,
            "all",
            "",
            0,
            None,
            proposal=CatalogOperation(
                revision=catalogs.revision + 1, operation="restore", restore=candidate
            ),
        )
    assert error.value.status_code == 409


def test_batch_review_retries_and_publication_recovery(world, catalogs):
    db, _, actor, source, _ = world
    data = CatalogOperation(
        revision=catalogs.revision,
        operation="restore",
        request_id=uuid4(),
        restore=PolicyInput(
            catalog_review_enabled=True,
            default_scan_action="exclude",
            scope_rules=[
                ScopeRuleInput(
                    name="Archives",
                    kind="catalog",
                    match="glob",
                    pattern="catalog_0*",
                    logical_key=str(uuid4()),
                    action="exclude",
                )
            ],
        ),
    )
    saved = service.save_operation(db, actor, source.id, catalogs.id, data)
    repeated = service.save_operation(db, actor, source.id, catalogs.id, data)
    assert saved.policy.revision == repeated.policy.revision == catalogs.revision + 1
    record = get_policy(db, source.id, catalogs.id)
    token = preview(db, source, record).token
    published = publish(db, actor, source.id, catalogs.id, token, False)
    recovered = publish(db, actor, source.id, catalogs.id, token, False)
    assert recovered == published
    with pytest.raises(HTTPException) as error:
        publish(db, actor, source.id, catalogs.id, token, True)
    assert error.value.status_code == 409


def test_snapshot_http_contract_and_source_authority(world, catalogs, monkeypatch):
    db, _, actor, source, _ = world
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: actor)
    path = f"/source-systems/{source.id}/scan-policies/{catalogs.id}/catalog-review/snapshot"
    # Real HTTP validation protects the same full candidate contract used by the local editor.
    with TestClient(app) as client:
        response = client.get(path)
        assert response.status_code == 200
        assert len(response.json()["items"]) == 205
        assert response.json()["delegated_rule_keys"] == []
        # Old clients cannot restore or save the deleted advanced-rule representation.
        retired = {
            "scope_rules": [
                {
                    "name": "Retired",
                    "kind": "catalog",
                    "pattern": "catalog_001",
                    "action": "exclude",
                }
            ]
        }
        assert (
            client.post(
                f"/source-systems/{source.id}/scan-policies", json=retired
            ).status_code
            == 422
        )
        assert (
            client.post(
                path,
                json={
                    "revision": catalogs.revision,
                    "operation": "restore",
                    "restore": retired,
                },
            ).status_code
            == 422
        )

        response = client.post(
            path,
            json={
                "revision": catalogs.revision,
                "operation": "restore",
                "restore": {
                    "catalog_review_enabled": True,
                    "default_scan_action": "exclude",
                    "scope_rules": [
                        {
                            "name": "Archives",
                            "kind": "catalog",
                            "match": "glob",
                            "pattern": "catalog_0*",
                            "logical_key": str(uuid4()),
                            "action": "exclude",
                        }
                    ],
                },
            },
        )
        assert response.status_code == 200
        assert response.json()["counts"]["excluded"] == 100
        assert listing(world, catalogs).counts.excluded == 0
        assert (
            client.post(
                path,
                json={
                    "revision": catalogs.revision + 1,
                    "operation": "restore",
                    "restore": {
                        "catalog_review_enabled": True,
                        "default_scan_action": "exclude",
                    },
                },
            ).status_code
            == 409
        )
        assert (
            client.post(
                path,
                json={
                    "revision": catalogs.revision,
                    "operation": "delete",
                },
            ).status_code
            == 422
        )
        monkeypatch.setitem(
            app.dependency_overrides,
            get_current_user,
            lambda: User(id=actor.id, username="read-only", role="guest"),
        )
        assert client.get(path).status_code == 403
