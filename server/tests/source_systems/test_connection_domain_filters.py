"""Direct connection ownership supplies one filter group without catalog mapping rules."""

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.source_systems import filter_group_service as groups
from app.source_systems.filter_group_model import FilterGroup
from app.source_systems.filter_group_schemas import (
    GroupInput,
    GroupMembersInput,
    GroupSaveInput,
    GroupUpdate,
)
from app.source_systems.scan_evaluator import evaluate
from app.source_systems.scan_schemas import (
    FilterGroupPolicyInput,
    GroupFilterInput,
    PolicyInput,
)
from app.source_systems.scan_service import policy_settings, read_policy, save_draft
from app.source_systems.schemas import SourceSystemUpdate
from app.source_systems.service import update_source_system
from app.users.model import User
from tests.source_systems.test_filter_groups import chain
from tests.source_systems.test_filter_groups_mysql import (
    discover_catalog,
    parent_settings,
)
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.fixture
def owned(world):
    # The source has a governance Domain but no published mappings or cached catalog inventory.
    db, _, _, source, _ = world
    source.source_type = "unity_catalog"
    db.commit()
    return world


def test_opening_owned_group_is_idempotent_and_does_not_require_catalog_discovery(
    owned,
):
    db, _, admin, source, domains = owned
    first = groups.ensure_connection_group(db, admin, source.id)
    second = groups.ensure_connection_group(db, admin, source.id)
    assert first.id == second.id
    assert first.active and first.name == domains[0].name
    assert first.domain_id == domains[0].id and first.scope_count == 0
    assert first.capabilities.edit_policy
    assert (
        db.scalar(
            select(func.count())
            .select_from(FilterGroup)
            .where(FilterGroup.source_system_id == source.id)
        )
        == 1
    )
    assert source.active_scan_policy_id is None
    assert groups.snapshot(db, source).groups[0].group_id == first.id
    with pytest.raises(HTTPException) as other:
        groups.manage_group(db, admin, source.id, GroupInput(domain_id=domains[1].id))
    assert other.value.status_code == 422
    with pytest.raises(HTTPException) as removed:
        groups.delete_group(db, admin, source.id, first.id, first.revision)
    assert removed.value.status_code == 409
    disabled = groups.manage_group(
        db,
        admin,
        source.id,
        GroupUpdate(domain_id=domains[0].id, active=False, revision=first.revision),
        first.id,
    )
    assert not disabled.active
    assert not groups.ensure_connection_group(db, admin, source.id).active


def test_connection_group_keeps_explicit_membership_authorization(owned):
    # Inheriting a connection Domain never grants a stranger permission to create or read filters.
    db, _, admin, source, _ = owned
    visitor = User(username=uuid4().hex, password="unused", email="", role="guest")
    db.add(visitor)
    db.commit()
    with pytest.raises(HTTPException) as creation:
        groups.ensure_connection_group(db, visitor, source.id)
    assert creation.value.status_code == 403
    group = groups.ensure_connection_group(db, admin, source.id)
    with pytest.raises(HTTPException) as access:
        groups.ensure_connection_group(db, visitor, source.id)
    assert access.value.status_code == 404
    groups.set_members(
        db,
        admin,
        source.id,
        group.id,
        GroupMembersInput(revision=group.revision, user_ids=[visitor.id]),
    )
    assert groups.ensure_connection_group(
        db, visitor, source.id
    ).capabilities.edit_policy


def test_owned_workspace_initializes_explicitly_and_reads_without_creating(owned):
    # Opening the tab posts initialization; GET remains a read-only workspace contract.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.source_systems.filter_group_router import router

    db, _, admin, source, domains = owned
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: admin
    base = f"/source-systems/{source.id}/filter-groups"
    with TestClient(app) as client:
        before = client.get(f"{base}/workspace/summary")
        assert before.status_code == 200 and before.json()["groups"] == []
        response = client.post(f"{base}/workspace/connection-domain")
        assert response.status_code == 200
        assert response.json()["domain_id"] == domains[0].id
        assert response.json()["active"]
        workspace = client.get(f"{base}/workspace/summary").json()
        assert len(workspace["groups"]) == 1
        assert not workspace["can_create"] and not workspace["can_view_platform_policy"]
        assert (
            client.post(f"{base}/workspace/connection-domain").json()["id"]
            == response.json()["id"]
        )


def test_connection_ownership_replaces_old_mappings_and_hides_other_domain_groups(
    owned,
):
    # Switching from shared ownership retains old definitions but they cannot alter the connection's Domain.
    from app.source_systems.filter_group_router import list_groups
    from app.source_systems.scan_model import ScanPolicy

    db, _, admin, source, domains = owned
    source.data_domain_id = None
    db.commit()
    apply(owned, draft(owned, parent_settings(str(uuid4()), domains[1].id, "finance")))
    discover_catalog(db, source, "finance")
    old_group = groups.manage_group(
        db, admin, source.id, GroupInput(domain_id=domains[1].id)
    )
    old_policy_id = source.active_scan_policy_id
    update_source_system(
        source.id, SourceSystemUpdate(data_domain_id=domains[0].id), db, admin
    )
    group = groups.ensure_connection_group(db, admin, source.id)
    assert [row.id for row in list_groups(source.id, db, admin)] == [group.id]
    assert [row.group_id for row in groups.snapshot(db, source).groups] == [group.id]
    with pytest.raises(HTTPException) as stale:
        groups.group_for(db, admin, source.id, old_group.id)
    assert stale.value.status_code == 404
    policy = groups.evaluation(db, source)
    for catalog in ("finance", "unmapped_future_catalog"):
        decision = evaluate(policy, chain(catalog, "public"), source.data_domain_id)
        assert decision.eligible and decision.domain_id == domains[0].id
        assert decision.filter_group_id == group.id
    historical = read_policy(db, db.get_one(ScanPolicy, old_policy_id))
    assert historical.scope_rules[0].pattern == "finance"
    assert historical.domain_rules[0].domain_id == domains[1].id
    with pytest.raises(HTTPException) as mapping:
        save_draft(db, admin, source.id, PolicyInput())
    assert mapping.value.status_code == 409


@pytest.mark.parametrize("source_type", ["unity_catalog", "databricks_unity_catalog"])
def test_domain_filters_apply_to_all_catalogs_without_published_policy(
    owned, source_type
):
    # All current and future catalog names inherit ownership; exclusions never change their Domain.
    db, _, admin, source, domains = owned
    source.source_type = source_type
    db.commit()
    group = groups.ensure_connection_group(db, admin, source.id)
    groups.save_filters(
        db,
        admin,
        source.id,
        group.id,
        GroupSaveInput(
            group_revision=group.revision,
            active_policy_id=None,
            settings=FilterGroupPolicyInput(
                scope_rules=[
                    GroupFilterInput(
                        name="Temporary schemas",
                        kind="schema",
                        pattern="tmp_*",
                        match="glob",
                    )
                ]
            ),
        ),
    )
    policy = policy_settings(db, None, source=source)
    for catalog in ("banking", "insurance", "future"):
        included = evaluate(policy, chain(catalog, "production"), source.data_domain_id)
        excluded = evaluate(policy, chain(catalog, "tmp_test"), source.data_domain_id)
        assert included.eligible and included.domain_id == domains[0].id
        assert not excluded.eligible and excluded.domain_id == domains[0].id
        assert excluded.filter_group_id == group.id


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_domain_owned_scan_filters_tables_without_catalog_mappings(
    world, monkeypatch, mode
):
    # The real HTTP provider and worker share the same ownership and exclusion evaluator as the UI.
    from tests.connectors.unity_catalog.test_unity_identity_mysql import (
        assets,
        item,
        provider,
        scan,
    )

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    db, _, admin, source, domains = world
    with provider(world) as state:
        update_source_system(
            source.id, SourceSystemUpdate(data_domain_id=domains[0].id), db, admin
        )
        state["rows"] = [
            item(name="kept", native="K"),
            item(name="blocked", native="B"),
        ]
        group = groups.ensure_connection_group(db, admin, source.id)
        groups.save_filters(
            db,
            admin,
            source.id,
            group.id,
            GroupSaveInput(
                group_revision=group.revision,
                active_policy_id=None,
                settings=FilterGroupPolicyInput(
                    scope_rules=[
                        GroupFilterInput(
                            name="Blocked tables", kind="table", pattern="blocked"
                        )
                    ]
                ),
            ),
        )
        result = scan(world)
        assert result.status == "succeeded", result.error_message
        tables = {
            asset.name: asset
            for asset in assets(world)
            if asset.asset_type.code == "table"
        }
        assert "kept" in tables and "blocked" not in tables
        assert tables["kept"].effective_data_domain_id == domains[0].id
        assert tables["kept"].filter_group_id == group.id


@pytest.mark.parametrize("owned_connection", [False, True])
def test_excluded_schema_loses_inherited_domain_and_recovers_it(
    world, monkeypatch, owned_connection
):
    from tests.connectors.unity_catalog.test_unity_identity_mysql import (
        assets,
        item,
        provider,
        scan,
    )

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    db, _, admin, source, domains = world
    with provider(world) as state:
        state["rows"] = [
            item(name="retained", native="A"),
            item(name="sibling", native="B", schema="moved"),
        ]
        update_source_system(
            source.id,
            SourceSystemUpdate(
                data_domain_id=domains[0].id if owned_connection else None
            ),
            db,
            admin,
        )
        if not owned_connection:
            apply(
                world,
                draft(world, parent_settings(str(uuid4()), domains[0].id, "main")),
            )
        assert scan(world).status == "succeeded"
        by_name = {asset.name: asset for asset in assets(world)}
        schema, table, sibling = (
            by_name[name] for name in ("sales", "retained", "sibling")
        )
        schema_id, table_id = schema.id, table.id
        last_observed = schema.updated_at, schema.last_seen_at
        assert schema.scan_eligible and schema.effective_data_domain_id == domains[0].id
        group = (
            groups.ensure_connection_group(db, admin, source.id)
            if owned_connection
            else groups.manage_group(
                db, admin, source.id, GroupInput(domain_id=domains[0].id)
            )
        )
        policy = groups.save_filters(
            db,
            admin,
            source.id,
            group.id,
            GroupSaveInput(
                group_revision=group.revision,
                active_policy_id=None,
                settings=FilterGroupPolicyInput(
                    scope_rules=[
                        GroupFilterInput(
                            name="Exclude sales",
                            kind="schema",
                            pattern="sales",
                            suspend_inherited_domain=True,
                        )
                    ]
                ),
            ),
        )
        # The retained schema and its descendants should leave the effective Domain without a new observation.
        assert scan(world).status == "succeeded"
        assert schema.id == schema_id and table.id == table_id
        assert not schema.scan_eligible and schema.effective_data_domain_id is None
        assert not table.scan_eligible and table.effective_data_domain_id is None
        assert schema.resolved_domain_kind == "unassigned"
        assert schema.filter_group_policy_id == policy.id
        assert (schema.updated_at, schema.last_seen_at) == last_observed
        assert (
            sibling.scan_eligible and sibling.effective_data_domain_id == domains[0].id
        )
        group = (
            groups.ensure_connection_group(db, admin, source.id)
            if owned_connection
            else groups.read_group(db, admin, source, db.get_one(FilterGroup, group.id))
        )
        groups.save_filters(
            db,
            admin,
            source.id,
            group.id,
            GroupSaveInput(
                group_revision=group.revision,
                active_policy_id=policy.id,
                settings=FilterGroupPolicyInput(),
            ),
        )
        db.refresh(schema)
        assert schema.scan_eligible and schema.effective_data_domain_id == domains[0].id


def test_legacy_queued_scan_retains_mapping_ownership(world, monkeypatch):
    # A queue entry created before automatic connection ownership keeps its published mapping interpretation.
    from app.source_systems.filter_group_schemas import DelegationSnapshot
    from tests.connectors.unity_catalog.test_unity_identity_mysql import (
        assets,
        provider,
        scan,
    )

    assert not DelegationSnapshot.model_validate(
        {"source_policy_id": None, "source_domain_id": 1, "groups": []}
    ).connection_domain_owned
    db, _, admin, source, domains = world
    with provider(world):
        update_source_system(
            source.id, SourceSystemUpdate(data_domain_id=domains[0].id), db, admin
        )
        original = groups.snapshot

        def legacy_snapshot(*args, **kwargs):
            # Simulate the enqueue-time contract of the previous application version.
            return original(*args, **kwargs).model_copy(
                update={"connection_domain_owned": False}
            )

        with monkeypatch.context() as legacy:
            legacy.setattr(groups, "snapshot", legacy_snapshot)
            result = scan(world)
        assert result.status == "succeeded", result.error_message
        tables = [asset for asset in assets(world) if asset.asset_type.code == "table"]
        assert tables and all(
            asset.effective_data_domain_id == domains[1].id for asset in tables
        )
