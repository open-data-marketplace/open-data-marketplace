"""Immediate exclusion saves activate atomically without draft or preview-token state."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event, current_thread
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event, func, select

from app import connectors
from app.assets.history_model import AssetHistory
from app.assets.model import Asset, AssetType
from app.source_systems import filter_group_service as service
from app.source_systems.execution_lock import source_execution_lock
from app.source_systems.filter_group_model import FilterGroup, FilterGroupPolicy
from app.source_systems.filter_group_schemas import GroupInput, GroupSaveInput
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.scan_schemas import FilterGroupPolicyInput, GroupFilterInput
from tests.source_systems.test_filter_groups_mysql import (
    catalog_asset,
    discover_catalog,
    parent_settings,
)
from tests.source_systems.test_filter_groups_mysql import delegation as delegation
from tests.source_systems.test_mapping_filter_preview import inventory as inventory
from tests.source_systems.test_mapping_filter_preview import request
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def payload(db, group_id, rules=None):
    # Each browser save acknowledges the most recently observed group and active filter version.
    group = db.get_one(FilterGroup, group_id)
    return GroupSaveInput(
        settings=FilterGroupPolicyInput(scope_rules=rules or []),
        group_revision=group.revision,
        active_policy_id=group.active_policy_id,
    )


def test_save_and_remove_apply_immediately_without_drafts(inventory):
    # Existing Assets leave and re-enter scan scope in the same transaction as a filter save.
    db, _, _, source, domains, team, _, _, group_id, _ = inventory
    asset = catalog_asset(inventory)
    assert asset.external_qualified_name is not None
    asset.external_qualified_name = (
        asset.external_qualified_name.rsplit("/", 1)[0] + "/tmp_00"
    )
    db.commit()
    retained_assignment = (
        asset.updated_at,
        asset.last_seen_at,
        asset.assignment_origin,
        asset.assignment_policy_id,
        asset.assignment_rule_id,
        asset.assignment_resolved_at,
    )
    first = service.save_filters(
        db, team, source.id, group_id, payload(db, group_id, [request().candidate])
    )
    db.refresh(asset)
    assert first.status == "published" and first.published_at is not None
    assert db.get_one(FilterGroup, group_id).active_policy_id == first.id
    assert not asset.scan_eligible and asset.effective_data_domain_id == domains[0].id
    assert (
        asset.updated_at,
        asset.last_seen_at,
        asset.assignment_origin,
        asset.assignment_policy_id,
        asset.assignment_rule_id,
        asset.assignment_resolved_at,
    ) == retained_assignment
    second = service.save_filters(db, team, source.id, group_id, payload(db, group_id))
    db.refresh(asset)
    assert second.version == first.version + 1
    assert asset.scan_eligible and asset.effective_data_domain_id == domains[0].id
    assert db.get_one(
        FilterGroupPolicy, first.id
    ).settings == first.settings.model_dump(mode="json")
    assert (
        db.scalar(
            select(func.count())
            .select_from(FilterGroupPolicy)
            .where(FilterGroupPolicy.status == "draft")
        )
        == 0
    )


def test_delegate_cannot_add_or_remove_an_inherited_domain_suspension(inventory):
    db, _, admin, source, _, team, _, _, group_id, _ = inventory
    rule = GroupFilterInput(
        name="Exclude production",
        kind="schema",
        pattern="production",
        suspend_inherited_domain=True,
    )
    with pytest.raises(HTTPException, match="Only administrators") as add:
        service.save_filters(
            db, team, source.id, group_id, payload(db, group_id, [rule])
        )
    assert add.value.status_code == 403
    db.rollback()
    published = service.save_filters(
        db, admin, source.id, group_id, payload(db, group_id, [rule])
    )
    with pytest.raises(HTTPException, match="Only administrators") as remove:
        service.save_filters(db, team, source.id, group_id, payload(db, group_id))
    assert remove.value.status_code == 403
    db.rollback()
    assert db.get_one(FilterGroup, group_id).active_policy_id == published.id


def test_filter_changes_only_rewrite_changed_decisions(inventory, monkeypatch):
    # A small exclusion must not rewrite unrelated Assets, even across reconciliation windows.
    db, _, _, source, _, team, _, _, group_id, root = inventory
    kind = db.scalars(select(AssetType).where(AssetType.code == "table")).one()
    assets = [
        Asset(
            name=name,
            asset_type_id=kind.id,
            source_system_id=source.id,
            external_id=uuid4().hex,
            external_qualified_name=root.canonical_identity + f"/production/{name}",
        )
        for name in ["tmp_00", *(f"kept_{index:03}" for index in range(501))]
    ]
    db.add_all(assets)
    db.commit()
    affected, *untouched = [asset.id for asset in assets]
    projection = (
        select(Asset.__table__).where(Asset.id.in_(untouched)).order_by(Asset.id)
    )
    before = db.execute(projection).all()
    captured = []
    original = service.stage_existing_many

    def stage(session, rows):
        captured.extend(asset.id for asset in rows)
        return original(session, rows)

    monkeypatch.setattr(service, "stage_existing_many", stage)
    rules = [request("tmp_*", match="glob").candidate]
    saved_policy = None
    for remaining, expected in ((rules, [affected]), (rules, []), ([], [affected])):
        captured.clear()
        saved = service.save_filters(
            db, team, source.id, group_id, payload(db, group_id, remaining)
        )
        assert captured == expected
        assert db.execute(projection).all() == before
        changed = db.get_one(
            Asset,
            affected,
            execution_options={"include_excluded_assets": True},
            populate_existing=True,
        )
        assert changed.scan_eligible is (not remaining)
        if expected:
            saved_policy = saved.id
        assert changed.filter_group_policy_id == saved_policy
    assert (
        db.scalar(
            select(func.count())
            .select_from(AssetHistory)
            .where(AssetHistory.asset_id.in_(untouched))
        )
        == 0
    )
    history = list(
        db.scalars(
            select(AssetHistory)
            .where(AssetHistory.asset_id == affected)
            .order_by(AssetHistory.revision_number)
        )
    )
    assert len(history) == 2
    assert all(
        "/asset/mapping_group_id" not in row.changed_fields_json for row in history
    )
    assert history[0].changed_fields_json["/asset/scan_eligible"] == {
        "old": True,
        "new": False,
        "old_present": True,
        "new_present": True,
    }
    assert history[1].changed_fields_json["/asset/scan_eligible"] == {
        "old": False,
        "new": True,
        "old_present": True,
        "new_present": True,
    }
    assert history[1].changed_fields_json["/asset/mapping_group_policy_id"] == {
        "old": history[1].previous_state_json["asset"]["mapping_group_policy_id"],
        "new": saved_policy,
        "old_present": True,
        "new_present": True,
    }


@pytest.mark.parametrize("run_status", [None, "queued", "running"])
def test_filters_save_and_remove_while_source_execution_is_owned(inventory, run_status):
    # Filter editing stays available even when maintenance or a pinned scan owns source execution.
    db, factory, _, source, _, team, _, _, group_id, _ = inventory
    run = enqueue_source_sync(source, db) if run_status else None
    if run is not None:
        run.status = run_status
        db.commit()
        pinned = run.mapping_snapshot
    original = payload(db, group_id, [request().candidate])
    with factory() as lock_db, source_execution_lock(lock_db, source.id):
        saved = service.save_filters(db, team, source.id, group_id, original)
        assert db.get_one(FilterGroup, group_id).active_policy_id == saved.id
        removed = service.save_filters(
            db, team, source.id, group_id, payload(db, group_id)
        )
        assert removed.settings.scope_rules == []
        with pytest.raises(HTTPException) as stale:
            service.save_filters(db, team, source.id, group_id, original)
        assert stale.value.status_code == 409
    if run is not None:
        db.refresh(run)
        assert run.status == run_status and run.mapping_snapshot == pinned


def test_invalid_scope_and_stale_saves_leave_active_filters_unchanged(
    inventory,
):
    # Invalid submissions create neither saved history nor partial active state.
    db, _, _, source, _, team, outsider, _, group_id, _ = inventory
    saved_input = payload(db, group_id, [request().candidate])
    first = service.save_filters(db, team, source.id, group_id, saved_input)
    before = db.scalar(select(func.count()).select_from(FilterGroupPolicy))
    outside = [
        GroupFilterInput(
            name="Outside", kind="catalog", match="exact", pattern="banking2_test@"
        )
    ]
    for rules in (outside,):
        with pytest.raises(HTTPException) as error:
            service.save_filters(
                db, team, source.id, group_id, payload(db, group_id, rules)
            )
        assert error.value.status_code == 422
        assert db.get_one(FilterGroup, group_id).active_policy_id == first.id
        assert db.scalar(select(func.count()).select_from(FilterGroupPolicy)) == before
    with pytest.raises(HTTPException) as stale:
        service.save_filters(db, team, source.id, group_id, saved_input)
    assert stale.value.status_code == 409
    with pytest.raises(HTTPException) as denied:
        service.save_filters(db, outsider, source.id, group_id, payload(db, group_id))
    assert denied.value.status_code == 404


def test_overlapping_exclusions_combine_until_the_last_match_is_removed(inventory):
    # Unlike administrator Mapping rules, independent exclusions reinforce each other.
    db, _, _, source, _, team, _, _, group_id, _ = inventory
    asset = catalog_asset(inventory)
    rules = [
        request("pay*", match="glob").candidate,
        request("payments", match="exact").candidate.model_copy(
            update={"name": "Specific payment exclusion"}
        ),
    ]
    for remaining in (rules, rules[1:], []):
        saved = service.save_filters(
            db, team, source.id, group_id, payload(db, group_id, remaining)
        )
        db.refresh(asset)
        assert asset.scan_eligible is (not remaining)
        assert asset.filter_group_policy_id == saved.id
        assert asset.filter_group_rule_index == (
            len(remaining) - 1 if remaining else None
        )


def test_editing_a_matching_filter_updates_its_recorded_provenance(inventory):
    # An Asset that stays excluded must still identify the edited filter responsible for that decision.
    db, _, _, source, _, team, _, _, group_id, _ = inventory
    asset = catalog_asset(inventory)
    first = service.save_filters(
        db,
        team,
        source.id,
        group_id,
        payload(db, group_id, [request("pay*", match="glob").candidate]),
    )
    edited = first.settings.scope_rules[0].model_copy(update={"pattern": "payment*"})
    second = service.save_filters(
        db, team, source.id, group_id, payload(db, group_id, [edited])
    )
    db.refresh(asset)
    assert not asset.scan_eligible
    assert asset.filter_group_policy_id == second.id
    latest = db.scalars(
        select(AssetHistory)
        .where(AssetHistory.asset_id == asset.id)
        .order_by(AssetHistory.revision_number.desc())
    ).first()
    assert latest is not None
    assert (
        latest.changed_fields_json["/asset/mapping_group_policy_id"]["old"] == first.id
    )
    assert (
        latest.changed_fields_json["/asset/mapping_group_policy_id"]["new"] == second.id
    )
    assert "/asset/scan_eligible" not in latest.changed_fields_json


def test_reconciliation_builds_one_connector_registry_for_the_operation(
    inventory, monkeypatch
):
    # Namespace parsing must not rebuild every connector for each retained Asset.
    db, _, _, source, _, _, _, _, _, _ = inventory
    catalog_asset(inventory)
    catalog_asset(inventory)
    factory = connectors.create_default_registry
    calls = 0

    def registry():
        nonlocal calls
        calls += 1
        return factory()

    monkeypatch.setattr(connectors, "create_default_registry", registry)
    service.reconcile(db, source)
    assert calls == 1
    db.rollback()


def test_concurrent_group_saves_preserve_both_exclusions(inventory, monkeypatch):
    # Two teams saving different groups must reconcile against each other's committed configuration.
    db, factory, admin, source, domains, _, _, _, first_id, _ = inventory
    settings = parent_settings(str(uuid4()), domains[0].id)
    second_key = str(uuid4())
    extra = parent_settings(second_key, domains[1].id, pattern="insurance")
    settings.scope_rules.extend(extra.scope_rules)
    settings.domain_rules.extend(extra.domain_rules)
    apply(
        (db, factory, admin, source, domains),
        draft((db, factory, admin, source, domains), settings),
    )
    discover_catalog(db, source, "insurance")
    second = service.manage_group(
        db, admin, source.id, GroupInput(name="Insurance", domain_id=domains[1].id)
    )
    one = catalog_asset(inventory)
    two = Asset(
        name="insurance payments",
        asset_type_id=one.asset_type_id,
        source_system_id=source.id,
        external_id=uuid4().hex,
        external_qualified_name=f"unity_catalog://{source.code}/insurance/production/payments",
    )
    db.add(two)
    db.commit()
    asset_ids, source_id, admin_id, second_id = (
        [one.id, two.id],
        source.id,
        admin.id,
        second.id,
    )
    saves = [
        (
            identifier,
            payload(
                db,
                identifier,
                [
                    GroupFilterInput(
                        name=catalog,
                        kind="catalog",
                        match="exact",
                        pattern=catalog,
                    )
                ],
            ),
        )
        for identifier, catalog in [(first_id, "finance"), (second_id, "insurance")]
    ]
    db.rollback()
    first_snapshot, second_boundary, release_first = Event(), Event(), Event()
    original = service.evaluation

    def evaluation(session, *args, **kwargs):
        policy = original(session, *args, **kwargs)
        if session.info.get("group_save_test") == first_id:
            first_snapshot.set()
            assert release_first.wait(15), "Timed out releasing first save"
        elif session.info.get("group_save_test") == second_id:
            second_boundary.set()
        return policy

    def locking(_connection, _cursor, statement, *_args):
        if (
            current_thread().name.endswith("_1")
            and "pg_advisory_xact_lock" in statement
        ):
            second_boundary.set()

    def save(identifier, data):
        with factory() as session:
            session.info["group_save_test"] = identifier
            actor = session.get_one(service.User, admin_id)
            service.save_filters(session, actor, source_id, identifier, data)

    monkeypatch.setattr(service, "evaluation", evaluation)
    event.listen(factory.kw["bind"], "before_cursor_execute", locking)
    try:
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="group_save") as pool:
            first = pool.submit(save, *saves[0])
            try:
                assert first_snapshot.wait(15), (
                    "First save did not reach reconciliation"
                )
                second_save = pool.submit(save, *saves[1])
                assert second_boundary.wait(15), (
                    "Second save did not reach configuration boundary"
                )
            finally:
                release_first.set()
            first.result(timeout=15)
            second_save.result(timeout=15)
    finally:
        release_first.set()
        event.remove(factory.kw["bind"], "before_cursor_execute", locking)
    db.expire_all()
    assert dict(
        db.execute(
            select(Asset.id, Asset.scan_eligible)
            .where(Asset.id.in_(asset_ids))
            .execution_options(include_excluded_assets=True)
        ).all()
    ) == dict.fromkeys(asset_ids, False)


def test_group_creation_and_source_publication_share_the_configuration_boundary(
    world, monkeypatch
):
    # Concurrent group creation invalidates the previously reviewed mapping snapshot token.
    from app.source_systems import scan_service

    db, factory, admin, source, domains = world
    source.source_type = "unity_catalog"
    source.data_domain_id = None
    db.commit()
    key = str(uuid4())
    apply(world, draft(world, parent_settings(key, domains[0].id)))
    original_policy = source.active_scan_policy_id
    discover_catalog(db, source, "finance")
    empty = draft(world, scan_service.PolicyInput(default_scan_action="exclude"))
    token = scan_service.preview(
        db, source, scan_service.get_policy(db, source.id, empty.id)
    ).token
    source_id, admin_id, policy_id = source.id, admin.id, empty.id
    db.rollback()
    creating, publishing, release = Event(), Event(), Event()
    original_rules = service.source_rules

    def rules(session, current):
        result = original_rules(session, current)
        if current_thread().name.endswith("_0"):
            creating.set()
            assert release.wait(15), "Timed out releasing group creation"
        return result

    def locking(_connection, _cursor, statement, *_args):
        if (
            current_thread().name.endswith("_1")
            and "pg_advisory_xact_lock" in statement
        ):
            publishing.set()

    def create():
        with factory() as session:
            return service.manage_group(
                session,
                session.get_one(service.User, admin_id),
                source_id,
                GroupInput(name="Concurrent group", domain_id=domains[0].id),
            )

    def publish():
        try:
            with factory() as session:
                try:
                    scan_service.publish(
                        session,
                        session.get_one(service.User, admin_id),
                        source_id,
                        policy_id,
                        token,
                        False,
                    )
                    return 200
                except HTTPException as error:
                    return error.status_code
        finally:
            publishing.set()

    monkeypatch.setattr(service, "source_rules", rules)
    event.listen(factory.kw["bind"], "before_cursor_execute", locking)
    try:
        with ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="group_publication"
        ) as pool:
            creator = pool.submit(create)
            try:
                assert creating.wait(15), "Creator did not validate its parent"
                publisher = pool.submit(publish)
                assert publishing.wait(15), (
                    "Publisher did not reach its configuration boundary"
                )
            finally:
                release.set()
            created = creator.result(timeout=15)
            assert publisher.result(timeout=15) == 409
    finally:
        release.set()
        event.remove(factory.kw["bind"], "before_cursor_execute", locking)
    db.refresh(source)
    assert source.active_scan_policy_id == original_policy
    assert created.domain_id == domains[0].id
    assert created.source_rule is not None


def test_overlap_allows_distinct_parents_and_disabled_filters(inventory):
    # The same child name in two exact schemas does not overlap, and disabled entries do not compete.
    db, _, _, source, _, team, _, _, group_id, root = inventory
    one = request("tmp_*", match="glob").candidate
    one.parent_identity = root.canonical_identity + "/production"
    two = one.model_copy(
        update={
            "name": "Other schema",
            "parent_identity": root.canonical_identity + "/test_hidden",
        }
    )
    disabled = one.model_copy(update={"name": "Disabled", "enabled": False})
    saved = service.save_filters(
        db, team, source.id, group_id, payload(db, group_id, [one, two, disabled])
    )
    assert len(saved.settings.scope_rules) == 3
    # Editing the same stable filter replaces its prior version rather than competing with itself.
    settings = saved.settings.model_copy(deep=True)
    settings.scope_rules[0].pattern = "other_*"
    next_input = payload(db, group_id)
    next_input.settings = settings
    edited = service.save_filters(db, team, source.id, group_id, next_input)
    assert edited.settings.scope_rules[0].id == saved.settings.scope_rules[0].id


def test_http_immediate_save_and_validation_contract(inventory):
    # The route validates syntax and concurrency before persisting an active version.
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    db, _, _, source, _, team, _, _, group_id, _ = inventory
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: team
    path = f"/source-systems/{source.id}/filter-groups/{group_id}/filters"
    data = payload(db, group_id, [request().candidate]).model_dump(mode="json")
    try:
        with TestClient(app) as client:
            invalid = {
                **data,
                "settings": {
                    "scope_rules": [
                        {
                            "name": "Invalid regex",
                            "kind": "table",
                            "match": "regex",
                            "pattern": "(a+)+",
                        }
                    ]
                },
            }
            assert client.put(path, json=invalid).status_code == 422
            response = client.put(path, json=data)
            assert (
                response.status_code == 200 and response.json()["status"] == "published"
            )
            assert client.put(path, json=data).status_code == 409
    finally:
        app.dependency_overrides.clear()


def test_failed_reconciliation_cannot_commit_a_partial_save(inventory, monkeypatch):
    # Request rollback restores both active selection and policy history when applying Assets fails.
    db, _, _, source, _, team, _, _, group_id, _ = inventory
    original = payload(db, group_id, [request().candidate])
    before = db.scalar(select(func.count()).select_from(FilterGroupPolicy))

    def fail_reconciliation(*_):
        # Simulate a failure after the version and active pointer have been staged.
        raise RuntimeError("simulated reconciliation failure")

    monkeypatch.setattr(service, "reconcile", fail_reconciliation)
    with pytest.raises(RuntimeError, match="simulated reconciliation failure"):
        service.save_filters(db, team, source.id, group_id, original)
    db.rollback()
    assert (
        db.get_one(FilterGroup, group_id).active_policy_id == original.active_policy_id
    )
    assert db.scalar(select(func.count()).select_from(FilterGroupPolicy)) == before
