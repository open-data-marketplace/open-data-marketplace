"""Real PostgreSQL coverage for rule-connected groups, editor authority and filter publication."""

from fnmatch import fnmatchcase
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset, AssetType
from app.assets.service import _utcnow
from app.audit.service import set_audit_actor
from app.source_systems import filter_group_service as service
from app.source_systems.execution_lock import source_execution_lock
from app.source_systems.filter_group_model import FilterGroup
from app.source_systems.filter_group_schemas import (
    DelegationSnapshot,
    GroupDraftInput,
    GroupInput,
    GroupMembersInput,
    GroupUpdate,
)
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.users.model import User
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def parent_settings(key, domain, pattern="finance"):
    # One stable logical identity binds source inclusion and domain assignment across versions.
    return PolicyInput(
        scope_rules=[
            ScopeRuleInput(
                name="Finance catalogs",
                kind="catalog",
                pattern=pattern,
                match="glob",
                action="include",
                logical_key=key,
            )
        ],
        domain_rules=[
            DomainRuleInput(
                name="Finance catalogs",
                kind="catalog",
                pattern=pattern,
                match="glob",
                action="domain",
                domain_id=domain,
                logical_key=key,
            )
        ],
    )


def mapping_key(db, source, group):
    # Tests retrieve a mapping separately from the Domain-scoped Filter Group under test.
    from app.source_systems.scan_model import ScanPolicy
    from app.source_systems.scan_service import policy_settings

    policy = policy_settings(
        db, db.get_one(ScanPolicy, source.active_scan_policy_id), compose=False
    )
    return next(
        rule.logical_key
        for rule in policy.settings.domain_rules
        if rule.domain_id == group.domain_id
    )


def discover_catalog(db, source, name):
    # A discovered catalog makes its published destination selectable for a new Domain group.
    identity = f"unity_catalog://{source.code}/{name}"
    if (
        db.scalar(
            select(DiscoveredContainer.id).where(
                DiscoveredContainer.source_system_id == source.id,
                DiscoveredContainer.canonical_identity == identity,
            )
        )
        is not None
    ):
        return
    db.add(
        DiscoveredContainer(
            source_system_id=source.id,
            kind="catalog",
            name=name,
            canonical_identity=identity,
            qualified_name=identity,
            first_seen_at=_utcnow(),
            last_seen_at=_utcnow(),
            enumeration_complete=True,
        )
    )
    db.commit()


@pytest.fixture
def delegation(world, request):
    # Accounts need no technical responsibility: only the explicit administrator-approved member can edit.
    db, factory, admin, source, domains = world
    set_audit_actor(db, admin)
    team = User(username=uuid4().hex, email="", password="unused", role="guest")
    outsider = User(username=uuid4().hex, email="", password="unused", role="guest")
    app = ApplicationDomain(
        name=uuid4().hex,
        description="Ownership confers no group permission",
        application_domain_owner_id=admin.id,
    )
    db.add_all([team, outsider, app])
    db.commit()
    source.source_type = "unity_catalog"
    source.data_domain_id = None
    db.commit()
    key = str(uuid4())
    apply(
        world,
        draft(
            world,
            parent_settings(key, domains[0].id, getattr(request, "param", "finance")),
        ),
    )
    set_audit_actor(db, admin)
    pattern = getattr(request, "param", "finance")
    catalog_name = (
        "finance" if fnmatchcase("finance", pattern) else pattern.replace("*", "sample")
    )
    container = DiscoveredContainer(
        source_system_id=source.id,
        kind="catalog",
        name=catalog_name,
        canonical_identity=f"unity_catalog://{source.code}/{catalog_name}",
        qualified_name=f"unity_catalog://{source.code}/{catalog_name}",
        first_seen_at=_utcnow(),
        last_seen_at=_utcnow(),
        enumeration_complete=True,
    )
    db.add(container)
    db.commit()
    group = service.manage_group(
        db,
        admin,
        source.id,
        GroupInput(name="Finance filters", domain_id=domains[0].id),
    )
    service.set_members(
        db,
        admin,
        source.id,
        group.id,
        GroupMembersInput(revision=group.revision, user_ids=[team.id]),
    )
    return db, factory, admin, source, domains, team, outsider, app, group.id, container


def publish(delegation, settings=None):
    # A preview token is required even for the first empty, inheriting filter policy.
    db, _, _, source, _, team, _, _, group_id, _ = delegation
    row = service.save_policy(
        db,
        team,
        source.id,
        group_id,
        GroupDraftInput(settings=settings or PolicyInput()),
    )
    review = service.preview(db, team, source.id, group_id, row.id)
    return service.publish(db, team, source.id, group_id, row.id, review.token)


def test_group_creation_succeeds_while_source_row_is_locked(world):
    # Mapping creation should not need a source row lock; a separate transaction may hold it without blocking this API.
    db, factory, admin, source, domains = world
    source.source_type = "unity_catalog"
    source.data_domain_id = None
    db.commit()
    key = str(uuid4())
    apply(world, draft(world, parent_settings(key, domains[0].id)))
    container = DiscoveredContainer(
        source_system_id=source.id,
        kind="catalog",
        name="finance",
        canonical_identity=f"unity_catalog://{source.code}/finance",
        qualified_name=f"unity_catalog://{source.code}/finance",
        first_seen_at=_utcnow(),
        last_seen_at=_utcnow(),
        enumeration_complete=True,
    )
    db.add(container)
    db.commit()

    with factory() as lock_db:
        lock_db.execute(
            select(source.__class__)
            .where(source.__class__.id == source.id)
            .with_for_update(of=source.__class__, key_share=True)
        )
        lock_db.flush()

        # An ordinary source-update lock still permits required foreign-key checks;
        # an unnecessary explicit FOR UPDATE lookup would block group creation.
        with factory() as creator:
            created = service.manage_group(
                creator,
                admin,
                source.id,
                GroupInput(name="Finance filters", domain_id=domains[0].id),
            )
            assert created.name == domains[0].name


@pytest.mark.parametrize("active", [True, False])
def test_empty_group_creation_leaves_retained_assets_untouched(
    world, monkeypatch, active
):
    # Empty delegation must not rewrite source assignments or eagerly backfill group provenance.
    db, _, admin, source, domains = world
    source.source_type = "unity_catalog"
    source.data_domain_id = None
    db.commit()
    key = str(uuid4())
    apply(world, draft(world, parent_settings(key, domains[0].id)))
    discover_catalog(db, source, "finance")
    asset_type = db.scalars(select(AssetType).where(AssetType.code == "table")).one()
    asset = Asset(
        name="payments",
        asset_type_id=asset_type.id,
        source_system_id=source.id,
        external_id=uuid4().hex,
        external_qualified_name=f"unity_catalog://{source.code}/finance/production/payments",
    )
    db.add(asset)
    db.commit()
    service.reconcile(db, source)
    db.commit()
    before = db.execute(select(Asset.__table__).where(Asset.id == asset.id)).one()
    reconcile = Mock(wraps=service.reconcile)
    monkeypatch.setattr(service, "reconcile", reconcile)

    created = service.manage_group(
        db,
        admin,
        source.id,
        GroupInput(name="Finance filters", domain_id=domains[0].id, active=active),
    )

    reconcile.assert_not_called()
    assert created.active_policy_id is None and created.active == active
    assert (
        db.execute(select(Asset.__table__).where(Asset.id == asset.id)).one() == before
    )
    assert service.snapshot(db, source).groups[0].group_id == created.id
    db.refresh(asset)
    assert asset.scan_eligible and asset.effective_data_domain_id == domains[0].id
    assert asset.filter_group_id is None


def catalog_asset(delegation):
    # Seed one retained table to verify policy-only changes through the real Asset history writer.
    db, _, admin, source, _, _, _, _, _, container = delegation
    set_audit_actor(db, admin)
    asset_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
    asset = Asset(
        name="payments",
        asset_type_id=asset_type.id,
        source_system_id=source.id,
        external_id=uuid4().hex,
        external_qualified_name=container.canonical_identity + "/production/payments",
    )
    db.add(asset)
    db.commit()
    return asset


def test_default_inheritance_without_group_policy(delegation):
    # Creating a group does not create a second inclusion or hold its catalogs pending review.
    db, _, admin, source, domains, team, _, _, group_id, _ = delegation
    group = service.read_group(db, team, source, db.get_one(FilterGroup, group_id))
    assert group.active_policy_id is None and group.scope_count == 1
    assert group.source_rule is not None
    assert group.source_rule.domain_id == domains[0].id
    page = service.decisions(db, team, source.id, group_id, None, 0, 30)
    assert page.total == 1 and page.items[0].decision.eligible
    assert page.items[0].decision.domain_id == domains[0].id


def test_member_responses_hide_memberships_and_history(delegation):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.source_systems.filter_group_router import router

    db, _, admin, source, _, team, outsider, _, group_id, _ = delegation
    first = publish(delegation)
    active = publish(delegation)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: team
    base = f"/source-systems/{source.id}/filter-groups"
    with TestClient(app) as client:
        detail = client.get(f"{base}/{group_id}")
        assert detail.status_code == 200
        assert detail.json()["members"] == []
        assert detail.json()["capabilities"]["edit_policy"]
        assert [
            row["id"] for row in client.get(f"{base}/{group_id}/policies").json()
        ] == [active.id]
        for suffix in ("activity", "runs", "member-options"):
            assert client.get(f"{base}/{group_id}/{suffix}").status_code == 403
        for suffix in (
            f"decisions?policy_id={first.id}",
            f"policies/{first.id}/containers",
            f"policies/{first.id}/rule-test?category=scope&index=0",
        ):
            assert client.get(f"{base}/{group_id}/{suffix}").status_code == 404
        app.dependency_overrides[get_current_user] = lambda: outsider
        assert client.get(base).status_code == 403
        assert client.get(f"{base}/{group_id}").status_code == 404
        app.dependency_overrides[get_current_user] = lambda: admin
        assert (
            client.get(f"{base}/{group_id}").json()["members"][0]["user_id"] == team.id
        )
        assert len(client.get(f"{base}/{group_id}/policies").json()) == 2
        for suffix in ("activity", "runs", "member-options"):
            assert client.get(f"{base}/{group_id}/{suffix}").status_code == 200


def test_multiple_memberships_scope_collections_and_direct_requests(delegation, world):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.authorization.router import router as authorization_router
    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.source_systems.filter_group_router import router
    from app.source_systems.router import router as source_router

    db, _, admin, source, domains, team, _, _, group_id, _ = delegation
    settings = parent_settings(
        mapping_key(db, source, db.get_one(FilterGroup, group_id)), domains[0].id
    )
    from app.domains.model import Domain

    domains.append(
        Domain(name=uuid4().hex, description="Governance", functional_owner_id=admin.id)
    )
    db.add(domains[2])
    db.commit()
    keys = [str(uuid4()), str(uuid4())]
    for index, (key, name) in enumerate(
        zip(keys, ("mortgages", "payments"), strict=True)
    ):
        extra = parent_settings(key, domains[index + 1].id, name)
        settings.scope_rules.extend(extra.scope_rules)
        settings.domain_rules.extend(extra.domain_rules)
    apply(world, draft(world, settings))
    for name in ("mortgages", "payments"):
        identity = f"unity_catalog://{source.code}/{name}"
        db.add(
            DiscoveredContainer(
                source_system_id=source.id,
                kind="catalog",
                name=name,
                canonical_identity=identity,
                qualified_name=identity,
                first_seen_at=_utcnow(),
                last_seen_at=_utcnow(),
                enumeration_complete=True,
            )
        )
    db.commit()
    other, hidden = [
        service.manage_group(
            db, admin, source.id, GroupInput(name=name, domain_id=domains[index + 1].id)
        )
        for index, name in enumerate(("Mortgages", "Payments"))
    ]
    service.set_members(
        db,
        admin,
        source.id,
        other.id,
        GroupMembersInput(revision=other.revision, user_ids=[team.id]),
    )
    app = FastAPI()
    app.include_router(router)
    app.include_router(source_router)
    app.include_router(authorization_router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: team
    base = f"/source-systems/{source.id}/filter-groups"
    with TestClient(app) as client:
        capability_path = "/authorization/capabilities?resource_type=source_system"
        assert client.get(capability_path).json()["access_filter_groups"]
        caps = client.get(f"{capability_path}&resource_id={source.id}").json()
        assert caps["access_filter_groups"]
        assert not any(
            caps[key] for key in ("edit", "scan", "create", "edit_description")
        )
        managed = client.get("/source-systems?managed=true").json()
        assert managed["total"] == 1
        assert [item["id"] for item in managed["items"]] == [source.id]
        assert [row["id"] for row in client.get(base).json()] == [group_id, other.id]
        summary = client.get(f"{base}/workspace/summary").json()
        assert [row["id"] for row in summary["groups"]] == [group_id, other.id]
        assert not summary["can_create"] and summary["inclusion_rules"] == []
        assert "Payments" not in str(summary)
        candidate = {
            "name": "Exclude scratch",
            "kind": "schema",
            "match": "glob",
            "pattern": "scratch_*",
            "action": "exclude",
        }
        for identity in (group_id, other.id):
            preview = client.post(
                f"{base}/{identity}/filter-preview", json={"candidate": candidate}
            )
            assert preview.status_code == 200
            current = db.get_one(FilterGroup, identity)
            saved = client.put(
                f"{base}/{identity}/filters",
                json={
                    "settings": {"scope_rules": [candidate]},
                    "group_revision": current.revision,
                    "active_policy_id": current.active_policy_id,
                },
            )
            assert saved.status_code == 200
            page = client.get(f"{base}/{identity}/decisions?context=true").json()
            assert page["total"] == 1
            assert all(
                item["decision"]["filter_group_id"] == identity
                for item in page["items"]
            )
        for suffix in (
            "",
            "/decisions?context=true",
            "/policies",
            "/activity",
            "/runs",
            "/member-options",
        ):
            response = client.get(f"{base}/{hidden.id}{suffix}")
            assert response.status_code == 404
            assert "Payments" not in response.text
        assert (
            client.post(
                f"{base}/{hidden.id}/filter-preview", json={"candidate": candidate}
            ).status_code
            == 404
        )
        assert (
            client.put(
                f"{base}/{hidden.id}/filters",
                json={
                    "settings": {"scope_rules": [candidate]},
                    "group_revision": hidden.revision,
                    "active_policy_id": None,
                },
            ).status_code
            == 404
        )
        service.set_members(
            db,
            admin,
            source.id,
            group_id,
            GroupMembersInput(
                revision=db.get_one(FilterGroup, group_id).revision,
                user_ids=[],
            ),
        )
        service.set_members(
            db,
            admin,
            source.id,
            other.id,
            GroupMembersInput(
                revision=db.get_one(FilterGroup, other.id).revision,
                user_ids=[],
            ),
        )
        assert not client.get(capability_path).json()["access_filter_groups"]
        assert not client.get(f"{capability_path}&resource_id={source.id}").json()[
            "access_filter_groups"
        ]
        assert client.get("/source-systems?managed=true").json()["total"] == 0
        assert client.get(f"{base}/workspace/summary").status_code == 403


def test_explicit_editors_and_source_configuration_are_separate(delegation):
    # Membership permits filter editing only, never membership management or source connection configuration.
    db, _, _, source, _, team, outsider, _, group_id, _ = delegation
    assert publish(delegation).status == "published"
    for operation in (
        lambda: service.group_for(db, outsider, source.id, group_id),
        lambda: service.set_members(
            db,
            team,
            source.id,
            group_id,
            GroupMembersInput(revision=2, user_ids=[outsider.id]),
        ),
    ):
        with pytest.raises(HTTPException) as denied:
            operation()
        assert denied.value.status_code in (403, 404)
        db.rollback()
    with pytest.raises(HTTPException):
        service.group_for(db, team, source.id + 999, group_id)


def test_membership_revocation_is_live_and_stales_drafts(delegation):
    # Revoked users cannot publish an already prepared filter draft.
    db, _, admin, source, _, team, _, _, group_id, _ = delegation
    row = service.save_policy(
        db, team, source.id, group_id, GroupDraftInput(settings=PolicyInput())
    )
    review = service.preview(db, team, source.id, group_id, row.id)
    group = db.get_one(FilterGroup, group_id)
    service.set_members(
        db,
        admin,
        source.id,
        group_id,
        GroupMembersInput(revision=group.revision, user_ids=[]),
    )
    with pytest.raises(HTTPException):
        service.publish(db, team, source.id, group_id, row.id, review.token)
    db.rollback()
    with pytest.raises(HTTPException) as stale:
        service.publish(db, admin, source.id, group_id, row.id, review.token)
    assert stale.value.status_code == 409


@pytest.mark.parametrize(
    "settings",
    [
        PolicyInput(default_scan_action="exclude"),
        PolicyInput(unmatched_domain_action="unassigned"),
        PolicyInput(
            scope_rules=[
                ScopeRuleInput(
                    name="Broaden", kind="catalog", pattern="*", action="include"
                )
            ]
        ),
        PolicyInput(
            domain_rules=[
                DomainRuleInput(
                    name="Reassign",
                    kind="catalog",
                    pattern="finance",
                    action="unassigned",
                )
            ]
        ),
    ],
)
def test_groups_cannot_expand_scope_or_reassign_domain(delegation, settings):
    # Rejected full-draft API writes cannot bypass the filtering-only UI.
    db, _, _, source, _, team, _, _, group_id, _ = delegation
    with pytest.raises(HTTPException) as denied:
        service.save_policy(
            db, team, source.id, group_id, GroupDraftInput(settings=settings)
        )
    assert denied.value.status_code == 422


def test_filters_preserve_assignment_and_discard_restores_inheritance(delegation):
    # Exclusions change eligibility while retaining Asset identity and the inherited business domain.
    db, _, _, source, domains, team, _, _, group_id, _ = delegation
    asset = catalog_asset(delegation)
    policy = publish(
        delegation,
        PolicyInput(
            scope_rules=[
                ScopeRuleInput(
                    name="Exclude sandbox",
                    kind="schema",
                    pattern="production",
                    action="exclude",
                )
            ]
        ),
    )
    db.refresh(asset)
    assert not asset.scan_eligible and asset.effective_data_domain_id == domains[0].id
    assert (
        asset.filter_group_id == group_id and asset.filter_group_policy_id == policy.id
    )
    publish(delegation)
    db.refresh(asset)
    assert asset.scan_eligible and asset.effective_data_domain_id == domains[0].id


def test_toggling_group_reconciles_existing_exclusions(delegation):
    # Disabling restores source eligibility; reactivation reapplies the saved exclusions.
    db, _, admin, source, domains, _, _, _, group_id, _ = delegation
    asset = catalog_asset(delegation)
    policy = publish(
        delegation,
        PolicyInput(
            scope_rules=[
                ScopeRuleInput(
                    name="Exclude finance",
                    kind="catalog",
                    pattern="finance",
                    action="exclude",
                )
            ]
        ),
    )
    for active in (False, True):
        group = db.get_one(FilterGroup, group_id)
        changed = service.manage_group(
            db,
            admin,
            source.id,
            GroupUpdate(
                name=group.name,
                domain_id=group.domain_id,
                revision=group.revision,
                active=active,
            ),
            group_id,
        )
        db.refresh(asset)
        assert changed.active_policy_id == policy.id
        assert asset.scan_eligible is not active
        assert asset.effective_data_domain_id == domains[0].id
        assert asset.filter_group_id == group_id
        assert asset.filter_group_policy_id == (policy.id if active else None)


@pytest.mark.parametrize("delegation", ["finance*"], indirect=True)
def test_same_rule_identity_survives_source_publication_and_new_names(
    delegation, world
):
    # Newly discovered names follow the already-approved pattern without changing group authority.
    db, _, admin, source, domains, team, _, _, group_id, container = delegation
    group = db.get_one(FilterGroup, group_id)
    apply(
        world,
        draft(
            world,
            parent_settings(mapping_key(db, source, group), domains[0].id, "finance*"),
        ),
    )
    set_audit_actor(db, admin)
    db.add(
        DiscoveredContainer(
            source_system_id=source.id,
            kind="catalog",
            name="finance_new",
            canonical_identity=container.canonical_identity + "_new",
            qualified_name=container.canonical_identity + "_new",
            first_seen_at=_utcnow(),
            last_seen_at=_utcnow(),
            enumeration_complete=True,
        )
    )
    db.commit()
    assert service.read_group(db, team, source, group).scope_count == 2
    assert service.decisions(db, team, source.id, group_id, None, 0, 30).total == 2


def test_removing_mappings_suspends_domain_group(delegation, world):
    # Administrators may unmap catalogs without reconnecting or deleting the Domain's group.
    db, _, admin, source, _, team, _, _, group_id, _ = delegation
    apply(world, draft(world, PolicyInput(default_scan_action="exclude")))
    group = db.get_one(FilterGroup, group_id)
    result = service.read_group(db, admin, source, group)
    assert result.source_rule is None
    assert not result.capabilities.edit_policy
    assert service.decisions(db, team, source.id, group_id, None, 0, 30).total == 0


@pytest.mark.parametrize("change", ["remove", "broaden", "reassign", "disable"])
def test_generic_source_policy_updates_domain_group_scope(delegation, world, change):
    # Legacy whole-policy endpoints must honor the same connection boundary as the catalog editor.
    db, _, _, source, domains, _, _, _, group_id, _ = delegation
    group = db.get_one(FilterGroup, group_id)
    original = source.active_scan_policy_id
    settings = parent_settings(mapping_key(db, source, group), domains[0].id)
    if change == "remove":
        settings = PolicyInput(default_scan_action="exclude")
    elif change == "broaden":
        settings.scope_rules[0].pattern = settings.domain_rules[0].pattern = "*"
    elif change == "reassign":
        settings.domain_rules[0].domain_id = domains[1].id
    else:
        settings.scope_rules[0].enabled = settings.domain_rules[0].enabled = False
    apply(world, draft(world, settings))
    db.refresh(source)
    assert source.active_scan_policy_id != original
    group_read = service.read_group(
        db, db.get_one(User, group.author_id), source, group
    )
    assert group_read.scope_count == (1 if change == "broaden" else 0)


def test_queue_pins_filters_across_membership_changes(delegation):
    # Editor changes do not rewrite the immutable filters already captured by a queued scan.
    db, _, admin, source, _, _, _, _, group_id, _ = delegation
    policy = publish(delegation)
    run = enqueue_source_sync(source, db)
    db.commit()
    pinned = DelegationSnapshot.model_validate(run.mapping_snapshot)
    assert pinned.groups[0].domain_id == db.get_one(FilterGroup, group_id).domain_id
    assert pinned.groups[0].policy_id == policy.id
    changed = service.set_members(
        db,
        admin,
        source.id,
        group_id,
        GroupMembersInput(
            revision=db.get_one(FilterGroup, group_id).revision, user_ids=[]
        ),
    )
    assert changed.members == []
    db.refresh(run)
    assert DelegationSnapshot.model_validate(run.mapping_snapshot) == pinned


def test_multiple_mapping_groups_share_one_domain_filter_group(delegation, world):
    # A second mapping to the same Domain expands the existing group instead of reserving a new one.
    db, _, admin, source, domains, team, _, _, group_id, _ = delegation
    group = db.get_one(FilterGroup, group_id)
    settings = parent_settings(mapping_key(db, source, group), domains[0].id)
    second = parent_settings(str(uuid4()), domains[0].id, "insurance*")
    settings.scope_rules.extend(second.scope_rules)
    settings.domain_rules.extend(second.domain_rules)
    apply(world, draft(world, settings))
    discover_catalog(db, source, "insurance_new")
    assert service.read_group(db, team, source, group).scope_count == 2
    with pytest.raises(HTTPException) as duplicate:
        service.manage_group(
            db, admin, source.id, GroupInput(name="Duplicate", domain_id=domains[0].id)
        )
    assert duplicate.value.status_code == 409


def test_parent_scope_and_disabled_accounts_are_checked_at_service_boundary(delegation):
    # A schema parent cannot escape to another source; disabling an editor removes authority immediately.
    db, _, admin, source, _, team, _, _, group_id, _ = delegation
    settings = PolicyInput(
        scope_rules=[
            ScopeRuleInput(
                name="Outside parent",
                kind="schema",
                pattern="test_*",
                match="glob",
                parent_identity="unity_catalog://another/finance",
                action="exclude",
            )
        ]
    )
    with pytest.raises(HTTPException) as denied:
        service.save_policy(
            db, team, source.id, group_id, GroupDraftInput(settings=settings)
        )
    assert denied.value.status_code == 403
    db.rollback()
    set_audit_actor(db, admin)
    team.is_disabled = True
    db.commit()
    with pytest.raises(HTTPException) as disabled:
        service.save_policy(
            db, team, source.id, group_id, GroupDraftInput(settings=PolicyInput())
        )
    assert disabled.value.status_code == 403


def test_delete_group_restores_source_scope_and_retains_history(delegation):
    # Removing an exclusion overlay restores the source assignment without deleting Assets or published receipts.
    from app.source_systems.filter_group_model import (
        FilterGroupMember,
        FilterGroupPolicy,
    )
    from app.source_systems.filter_group_router import list_groups
    from app.source_systems.scan_router import published_source_rules

    db, _, admin, source, domains, team, _, _, group_id, _ = delegation
    asset = catalog_asset(delegation)
    policy = publish(
        delegation,
        PolicyInput(
            scope_rules=[
                ScopeRuleInput(
                    name="Exclude finance",
                    kind="catalog",
                    pattern="finance",
                    action="exclude",
                )
            ]
        ),
    )
    db.refresh(asset)
    assert not asset.scan_eligible
    group = db.get_one(FilterGroup, group_id)
    name, revision = group.name, group.revision
    service.delete_group(db, admin, source.id, group_id, revision)
    db.refresh(asset)
    assert asset.scan_eligible and asset.effective_data_domain_id == domains[0].id
    assert asset.filter_group_id is None and asset.filter_group_policy_id is None
    assert db.get_one(FilterGroupPolicy, policy.id).status == "published"
    assert db.get_one(FilterGroup, group_id).deleted_at is not None
    assert not list(
        db.scalars(
            select(FilterGroupMember).where(FilterGroupMember.group_id == group_id)
        )
    )
    assert not service.snapshot(db, source).groups
    assert list_groups(source.id, db, admin) == []
    assert not service.can_read_source_system_filter_groups(db, team, source)
    assert all(
        not rule.filter_groups
        for rule in published_source_rules(source.id, db, admin).rules
    )
    with pytest.raises(HTTPException) as gone:
        service.group_for(db, admin, source.id, group_id)
    assert gone.value.status_code == 404
    # The same inclusion may be delegated again without changing or overwriting historical policies.
    replacement = service.manage_group(
        db, admin, source.id, GroupInput(name=name, domain_id=domains[0].id)
    )
    assert replacement.id != group_id
    assert db.get_one(FilterGroupPolicy, policy.id).group_id == group_id


def test_delete_group_requires_admin_and_current_revision(delegation):
    # Guessed IDs, explicit membership and stale reviews never authorize removal.
    db, _, admin, source, _, team, outsider, _, group_id, _ = delegation
    revision = db.get_one(FilterGroup, group_id).revision
    for actor, source_id, acknowledged, expected in (
        (team, source.id, revision, 403),
        (outsider, source.id, revision, 404),
        (admin, source.id + 999, revision, 404),
        (admin, source.id, revision + 1, 409),
    ):
        with pytest.raises(HTTPException) as denied:
            service.delete_group(db, actor, source_id, group_id, acknowledged)
        assert denied.value.status_code == expected
        db.rollback()
    assert db.get_one(FilterGroup, group_id).deleted_at is None


@pytest.mark.parametrize("run_status", [None, "queued", "running"])
def test_group_configuration_changes_while_source_execution_is_owned(
    delegation, run_status
):
    # Group configuration remains editable without changing a worker's ownership or pinned filters.
    db, factory, admin, source, _, team, _, _, group_id, _ = delegation
    group = db.get_one(FilterGroup, group_id)
    run = enqueue_source_sync(source, db) if run_status else None
    if run is not None:
        run.status = run_status
    db.commit()
    pinned = run.mapping_snapshot if run is not None else None
    with (
        factory() as lock_db,
        source_execution_lock(lock_db, source.id) as require_owner,
    ):
        changed = service.manage_group(
            db,
            admin,
            source.id,
            GroupUpdate(
                name="Updated filters",
                description="Editable while scanning",
                domain_id=group.domain_id,
                revision=group.revision,
            ),
            group_id,
        )
        assert changed.description == "Editable while scanning"
        members = service.set_members(
            db,
            admin,
            source.id,
            group_id,
            GroupMembersInput(revision=changed.revision, user_ids=[team.id]),
        )
        assert [member.user_id for member in members.members] == [team.id]
        saved = publish(delegation)
        assert saved.status == "published"
        service.delete_group(
            db, admin, source.id, group_id, db.get_one(FilterGroup, group_id).revision
        )
        replacement = service.manage_group(
            db,
            admin,
            source.id,
            GroupInput(name="Replacement filters", domain_id=group.domain_id),
        )
        assert replacement.id != group_id
        require_owner()
    if run is not None:
        db.refresh(run)
        assert run.status == run_status and run.mapping_snapshot == pinned


def test_delete_group_http_contract(delegation):
    # The public endpoint validates revision input and returns an empty successful response exactly once.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.source_systems.filter_group_router import router

    db, factory, admin, source, _, team, _, _, group_id, _ = delegation
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: admin
    with TestClient(app) as client:
        path = f"/source-systems/{source.id}/filter-groups/{group_id}"
        assert client.delete(path).status_code == 422
        assert client.delete(path + "?revision=0").status_code == 422
        app.dependency_overrides[get_current_user] = lambda: team
        assert client.delete(path + "?revision=2").status_code == 403
        db.rollback()
        app.dependency_overrides[get_current_user] = lambda: admin
        with factory() as lock_db, source_execution_lock(lock_db, source.id):
            response = client.delete(path + "?revision=2")
        assert response.status_code == 204 and response.content == b""
        assert client.delete(path + "?revision=2").status_code == 404


def test_member_search_includes_distinct_direct_domain_context(delegation):
    # Multiple roles produce one domain badge; application responsibility remains separate from group authority.
    from app.application_domains.responsibility import (
        UserApplicationDomainResponsibility,
    )
    from app.users.domain_responsibility import UserDomainResponsibility

    db, _, admin, source, domains, team, _, application, group_id, _ = delegation
    db.add_all(
        [
            UserDomainResponsibility(
                user_id=team.id, domain_id=domains[0].id, role="steward"
            ),
            UserDomainResponsibility(
                user_id=team.id, domain_id=domains[0].id, role="lead_data_steward"
            ),
            UserApplicationDomainResponsibility(
                user_id=team.id,
                application_domain_id=application.id,
                role="data_engineer",
            ),
        ]
    )
    db.commit()
    options = service.member_options(db, admin, source.id, group_id, team.username, 20)
    assert options.total == 1 and len(options.items) == 1
    contexts = {(item.kind, item.id) for item in options.items[0].domains}
    assert contexts == {("data", domains[0].id), ("application", application.id)}
    group = service.read_group(db, admin, source, db.get_one(FilterGroup, group_id))
    assert {(item.kind, item.id) for item in group.members[0].domains} == contexts
    # Disabled accounts cannot be re-added, and editors cannot browse this administrator-only directory.
    team.is_disabled = True
    db.commit()
    assert (
        service.member_options(db, admin, source.id, group_id, team.username, 20).items
        == []
    )
    with pytest.raises(HTTPException) as denied:
        service.member_options(db, team, source.id, group_id, "", 20)
    assert denied.value.status_code == 403


def test_member_search_authorization_bounds_and_ownership_labels(delegation):
    # Domain owners are represented even when no stewardship/engineering row duplicates that ownership.
    db, _, admin, source, domains, team, outsider, application, group_id, _ = delegation
    contexts = service.member_domains(db, [admin.id])
    assert ("data", domains[0].id) in {
        (item.kind, item.id) for item in contexts[admin.id]
    }
    assert ("application", application.id) in {
        (item.kind, item.id) for item in contexts[admin.id]
    }
    assert len(service.member_options(db, admin, source.id, group_id, "", 1).items) <= 1
    for actor in (team, outsider):
        with pytest.raises(HTTPException) as denied:
            service.member_options(db, actor, source.id, group_id, "", 20)
        assert denied.value.status_code in (403, 404)


def test_member_search_http_contract(delegation):
    # HTTP validation bounds directory reads, and explicit editors cannot use the administrator picker endpoint.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.source_systems.filter_group_router import router

    db, _, admin, source, _, team, _, _, group_id, _ = delegation
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: admin
    with TestClient(app) as client:
        path = f"/source-systems/{source.id}/filter-groups/{group_id}/member-options"
        response = client.get(path, params={"search": team.username})
        assert response.status_code == 200
        person = response.json()["items"][0]
        assert person["user_id"] == team.id and person["domains"] == []
        assert "email" not in person and "password" not in person
        assert client.get(path, params={"limit": 51}).status_code == 422
        assert client.get(path, params={"search": "x" * 256}).status_code == 422
        app.dependency_overrides[get_current_user] = lambda: team
        assert client.get(path).status_code == 403


def test_filter_rules_use_explicit_group_membership_even_for_branch_owners(delegation):
    # Source operation authority does not transfer administrator or delegated filter rights.
    from app.source_systems.access import can_operate_source_system

    db, _, admin, source, _, team, outsider, app_domain, group_id, _ = delegation
    app_domain.application_domain_owner_id = outsider.id
    source.application_domain_id = app_domain.id
    db.commit()

    group = db.get_one(FilterGroup, group_id)
    assert can_operate_source_system(db, outsider, source)
    assert not service.can_read_source_system_filter_groups(db, outsider, source)
    assert not service.can_edit_source_system_filter_rules(db, outsider, source, group)
    assert service.can_read_source_system_filter_groups(db, team, source)
    assert service.can_edit_source_system_filter_rules(db, team, source, group)
    assert service.can_edit_source_system_filter_rules(db, admin, source, group)
