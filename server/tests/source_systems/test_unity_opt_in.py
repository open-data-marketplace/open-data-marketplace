"""Published catalog admission is enforced before real HTTP traversal and persistence."""

from http.server import BaseHTTPRequestHandler
from typing import Literal, cast
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.source_systems.connection_service import update_source_connection
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystemSyncRun, SourceSystemSyncTriggerType
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.source_systems.schemas import SourceSystemConnectionUpdate
from app.source_systems.sync_service import run_source_system_sync
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    extract_lineage,
    item,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import apply
from tests.source_systems.test_scan_policy_mysql import draft as save_draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world

CATALOGS = ("bank_nl", "bank_be", "bank_test_dev", "insurance_nl", "sandbox_dev")


def policy(
    includes: tuple[str, ...] = (), excludes: tuple[str, ...] = (), *, exact=False
):
    choices: tuple[tuple[Literal["include", "exclude"], tuple[str, ...]], ...] = (
        ("include", includes),
        ("exclude", excludes),
    )
    return PolicyInput(
        scope_rules=[
            ScopeRuleInput(
                name=f"{action} {pattern}",
                kind="catalog",
                match="exact" if exact else "glob",
                pattern=pattern,
                action=action,
            )
            for action, expressions in choices
            for pattern in expressions
        ]
    )


def draft(world, settings: PolicyInput):
    # Admission fixtures use a specific Domain unless the test supplies ownership explicitly.
    if not settings.domain_rules:
        settings = settings.model_copy(
            update={
                "domain_rules": [
                    DomainRuleInput(
                        name=rule.name,
                        kind=rule.kind,
                        pattern=rule.pattern,
                        match=rule.match,
                        action="domain",
                        domain_id=world[4][1].id,
                    )
                    for rule in settings.scope_rules
                    if rule.action == "include"
                ]
            }
        )
    return save_draft(world, settings)


def populate(state, catalogs=CATALOGS):
    state["catalogs"] = catalogs
    state["rows"] = [
        item(
            native=catalog + ":table",
            catalog=catalog,
            columns=[dict(name="id", column_id=catalog + ":id", type_name="LONG")],
        )
        for catalog in catalogs
    ]
    state["requests"].clear()


def execute(world, *, trigger: SourceSystemSyncTriggerType = "manual", requested=None):
    db, factory, _, source, _ = world
    db.refresh(source)
    run = enqueue_source_sync(
        source, db, trigger_type=trigger, requested_scope=requested
    )
    db.commit()
    result = run_source_system_sync(run.id, session_factory=factory)
    db.expire_all()
    assert result.status == "succeeded", (result.error_code, result.error_message)
    return result


def requested_catalogs(state):
    return {
        parse_qs(urlsplit(path).query)["catalog_name"][0]
        for path in state["requests"]
        if "/schemas?" in path or "/tables?" in path
    }


def scope_result(result):
    assert result.scope_json is not None
    scope = result.scope_json["catalog_scope"]
    assert isinstance(scope, dict)
    return scope


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_scan_all_catalogs_changes_traversal_without_assigning_unmapped_assets(
    world, monkeypatch, mode
):
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
    db, _, admin, source, domains = world
    with provider(world) as state:
        populate(state)
        settings = policy(("bank_nl", "bank_be"), ("sandbox_dev",), exact=True)
        for rule in settings.scope_rules:
            rule.logical_key = str(uuid4())
        settings.domain_rules = [
            DomainRuleInput(
                **rule.model_dump(exclude={"action"}),
                action="domain" if rule.pattern == "bank_nl" else "unassigned",
                domain_id=domains[1].id if rule.pattern == "bank_nl" else None,
            )
            for rule in settings.scope_rules
            if rule.action == "include"
        ]
        apply(world, draft(world, PolicyInput.model_validate(settings.model_dump())))
        execute(world)
        assert requested_catalogs(state) == {"bank_nl"}

        updated = update_source_connection(
            source.id,
            SourceSystemConnectionUpdate.model_validate(
                {
                    "connection_options_json": {
                        "protocol": "http",
                        "authentication": "none",
                        "scan_all_catalogs": True,
                    }
                }
            ),
            db,
            admin,
        )
        assert updated.connection_options_json is not None
        assert updated.connection_options_json.model_dump()["scan_all_catalogs"] is True
        state["requests"].clear()
        result = execute(world)
        assert requested_catalogs(state) == set(CATALOGS) - {"sandbox_dev"}
        assert scope_result(result)["eligible_count"] == 4
        assert {
            (
                asset.external_qualified_name.split("/")[3],
                asset.resolved_domain_kind,
                asset.effective_data_domain_id,
            )
            for asset in assets(world)
        } == {
            ("bank_nl", "domain", domains[1].id),
            ("bank_be", "unassigned", None),
            ("bank_test_dev", "unassigned", None),
            ("insurance_nl", "unassigned", None),
        }


@pytest.mark.parametrize("mode", ["legacy", "staged"])
@pytest.mark.parametrize(
    "includes,excludes,exact,expected,excluded",
    [
        ((), (), False, set(), set()),
        (("bank_*",), (), False, {"bank_nl", "bank_be", "bank_test_dev"}, set()),
        (("bank_nl",), (), True, {"bank_nl"}, set()),
        ((), ("bank_test_*",), False, set(), {"bank_test_dev"}),
        (
            ("bank_*",),
            ("bank_test_*",),
            False,
            {"bank_nl", "bank_be"},
            {"bank_test_dev"},
        ),
        (
            ("*",),
            ("sandbox_*",),
            False,
            set(CATALOGS) - {"sandbox_dev"},
            {"sandbox_dev"},
        ),
        (
            ("bank_*",),
            ("bank_*",),
            False,
            set(),
            {"bank_nl", "bank_be", "bank_test_dev"},
        ),
        (("absent_*",), (), False, set(), set()),
    ],
)
def test_published_admission_before_asset_http(
    world, monkeypatch, mode, includes, excludes, exact, expected, excluded
):
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
    monkeypatch.setenv("UNITY_STAGING_COMPACT_PROGRESS", "true")
    with provider(world) as state:
        populate(state)
        published = apply(world, draft(world, policy(includes, excludes, exact=exact)))
        state["requests"].clear()
        result = execute(world)
        assert requested_catalogs(state) == expected
        assert all(
            asset.external_qualified_name.split("/")[3] in expected
            for asset in assets(world)
        )
        assert not expected or result.assets_created > 0
        db = world[0]
        inventory = list(
            db.scalars(
                select(DiscoveredContainer).where(
                    DiscoveredContainer.source_system_id == world[3].id,
                    DiscoveredContainer.kind == "catalog",
                )
            )
        )
        assert {row.name for row in inventory} == set(CATALOGS)
        assert all(
            not row.enumeration_complete
            for row in inventory
            if row.name not in expected
        )
        scope = scope_result(result)
        assert result.scan_policy_id == published.id
        assert scope["eligible_count"] == len(expected)
        # Compact staged receipts keep bounded totals; HTTP assertions verify exact selection.
        if mode == "legacy":
            assert scope["selected_catalogs"] == sorted(expected)
        else:
            assert "selected_catalogs" not in scope
        assert scope["excluded_count"] == len(excluded)
        assert scope["unmatched_count"] == len(CATALOGS) - len(expected | excluded)
        assert scope["conflict_count"] == 0
        if not expected:
            assert (
                result.assets_created
                == result.assets_updated
                == result.assets_marked_missing
                == 0
            )
            assert scope["no_op_reason"] == "no_eligible_catalogs"
            message = scope["message"]
            assert isinstance(message, str)
            assert "No catalogs are eligible for asset scanning" in message
            assert not assets(world)


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_incomplete_catalog_inventory_is_not_reported_as_a_successful_no_op(
    world, monkeypatch, mode
):
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
    with provider(world) as state:
        populate(state)
        apply(world, draft(world, policy()))

        def deny_later_catalog_pages(handler: BaseHTTPRequestHandler) -> bool:
            parsed = urlsplit(handler.path)
            if parsed.path.endswith("/catalogs") and parse_qs(parsed.query).get(
                "page_token"
            ):
                handler.send_error(403)
                return True
            return False

        monkeypatch.setitem(state, "respond", deny_later_catalog_pages)
        result = scan(world)
        assert result.status == "partially_succeeded"
        assert result.error_code == "incomplete_discovery"
        scope = scope_result(result)
        assert scope["no_op_reason"] is None
        assert scope["message"] == (
            "Catalog eligibility could not be fully resolved; review scan warnings."
        )
        assert not requested_catalogs(state)
        assert not assets(world)


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_no_active_policy_and_unpublished_include_never_grant_scope(
    world, monkeypatch, mode
):
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
    with provider(world) as state:
        populate(state)
        world[3].active_scan_policy_id = None
        world[0].commit()
        unpublished = draft(world, policy(("*",)))
        world[0].commit()
        result = execute(world, requested={"catalogs": list(CATALOGS)})
        assert result.scan_policy_id != unpublished.id
        assert not requested_catalogs(state)
        assert not assets(world)
        assert scope_result(result)["published_include_rule_count"] == 0


@pytest.mark.parametrize("mode", ["legacy", "staged"])
@pytest.mark.parametrize("trigger", ["manual", "scheduled"])
def test_future_names_and_rule_order_share_manual_scheduled_scope(
    world, monkeypatch, mode, trigger
):
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
    with provider(world) as state:
        populate(state)
        # Explicit exclusions still narrow future matching names in manual and scheduled scans.
        settings = policy(("bank_*",), ("bank_test_*",))
        settings.scope_rules.reverse()
        apply(world, draft(world, settings))
        execute(world, trigger=trigger)
        populate(state, (*CATALOGS, "bank_de", "bank_test_qa"))
        result = execute(world, trigger=trigger)
        assert requested_catalogs(state) == {"bank_nl", "bank_be", "bank_de"}
        assert scope_result(result)["excluded_count"] == 2


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_zero_scope_preserves_retained_asset_history_and_relationships(
    world, monkeypatch, mode
):
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
    with provider(world) as state:
        populate(state)
        execute(world)
        apply(world, draft(world, policy()))
        before = {
            asset.id: (
                asset.status,
                asset.last_seen_at,
                asset.updated_at,
                asset.metadata_json,
            )
            for asset in assets(world)
        }
        edges = set(
            world[0].scalars(
                select(AssetRelationship.id).execution_options(
                    include_excluded_assets=True
                )
            )
        )
        assert before and edges
        state["requests"].clear()
        result = execute(world)
        assert not requested_catalogs(state)
        assert result.assets_marked_missing == result.assets_updated == 0
        assert {
            asset.id: (
                asset.status,
                asset.last_seen_at,
                asset.updated_at,
                asset.metadata_json,
            )
            for asset in assets(world)
        } == before
        assert (
            set(
                world[0].scalars(
                    select(AssetRelationship.id).execution_options(
                        include_excluded_assets=True
                    )
                )
            )
            == edges
        )


@pytest.mark.parametrize(("mode", "extra_assets"), [("legacy", 0), ("staged", 501)])
def test_catalog_rules_apply_to_retained_assets_on_the_next_scan(
    world, monkeypatch, mode, extra_assets
):
    # Publishing changes only the rules; scanning later hides excluded Assets without losing their metadata.
    from app.assets import history_service
    from app.assets.history_model import AssetHistory

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
    db, _, _, source, _ = world
    with provider(world) as state:
        populate(state, ("bank_nl",))
        included = policy(("bank_nl",), exact=True)
        included.catalog_review_enabled = True
        included.default_scan_action = "exclude"
        key = str(uuid4())
        included.scope_rules[0].logical_key = key
        included.domain_rules = [
            DomainRuleInput(
                name=included.scope_rules[0].name,
                kind="catalog",
                pattern="bank_nl",
                action="domain",
                domain_id=world[4][1].id,
                logical_key=key,
            )
        ]
        apply(world, draft(world, included))
        execute(world)
        kind = db.scalars(select(AssetType).where(AssetType.code == "table")).one()
        db.add_all(
            Asset(
                asset_type_id=kind.id,
                source_system_id=source.id,
                name=f"retained_{index}",
                description="Retained business context",
                status="deprecated",
                external_qualified_name=(
                    f"unity_catalog://{source.code}/bank_nl/schema/retained_{index}"
                ),
            )
            for index in range(extra_assets)
        )
        db.commit()
        before = {
            asset.id: (
                asset.status,
                asset.description,
                asset.last_seen_at,
                asset.scan_eligible,
                asset.updated_at,
            )
            for asset in assets(world)
        }
        assert before and all(values[3] for values in before.values())
        assignments = {
            asset.id: (
                asset.data_domain_id,
                asset.effective_data_domain_id,
                asset.assignment_mode,
                asset.resolved_domain_kind,
                asset.assignment_origin,
                asset.assignment_policy_id,
                asset.assignment_rule_id,
                asset.assignment_resolved_at,
            )
            for asset in assets(world)
        }
        excluded = policy()
        excluded.catalog_review_enabled = True
        excluded.default_scan_action = "exclude"
        apply(world, draft(world, excluded))
        assert {
            asset.id: (
                asset.status,
                asset.description,
                asset.last_seen_at,
                asset.scan_eligible,
                asset.updated_at,
            )
            for asset in assets(world)
        } == before

        # Scan-owned history and disjoint windows preserve provenance even when no catalogs are admitted.
        windows = []
        original_capture = history_service.stage_existing_many

        def capture(session, retained, **kwargs):
            if session.info.get("scan_commit_purpose") == "mapping_assignments":
                windows.append([asset.id for asset in retained])
            return original_capture(session, retained, **kwargs)

        monkeypatch.setattr(history_service, "stage_existing_many", capture)
        state["requests"].clear()
        result = execute(world)
        retained = assets(world)
        assert not requested_catalogs(state)
        assert {asset.id for asset in retained} == set(before)
        assert all(
            not asset.scan_eligible
            and (asset.status, asset.description, asset.last_seen_at, asset.updated_at)
            == (*before[asset.id][:3], before[asset.id][4])
            for asset in retained
        )
        # Narrowing scan scope must not hand retained metadata to a different Data Domain.
        assert {
            asset.id: (
                asset.data_domain_id,
                asset.effective_data_domain_id,
                asset.assignment_mode,
                asset.resolved_domain_kind,
                asset.assignment_origin,
                asset.assignment_policy_id,
                asset.assignment_rule_id,
                asset.assignment_resolved_at,
            )
            for asset in retained
        } == assignments
        captured = [identifier for window in windows for identifier in window]
        assert len(captured) == len(set(captured)) == len(before)
        assert max(map(len, windows)) <= 500
        assert set(captured) == set(before)
        changes = list(
            db.scalars(
                select(AssetHistory).where(AssetHistory.scan_run_id == result.id)
            )
        )
        assert {change.asset_id for change in changes} == set(before)
        assert all(change.change_source == "scan" for change in changes)


@pytest.mark.parametrize("mode", ["legacy", "staged", "staged_parallel"])
@pytest.mark.parametrize("change", ["add", "save", "remove"])
def test_saved_filter_revision_stops_outdated_scan_at_safe_boundary(
    world, monkeypatch, mode, change
):
    from app.source_systems import filter_group_service
    from app.source_systems.filter_group_model import FilterGroup
    from app.source_systems.filter_group_schemas import GroupInput, GroupSaveInput
    from app.source_systems.scan_schemas import FilterGroupPolicyInput, GroupFilterInput
    from app.users.model import User
    from tests.source_systems.test_filter_groups_mysql import parent_settings

    monkeypatch.setenv(
        "SYNC_UNITY_DISCOVERY_MODE", "legacy" if mode == "legacy" else "staged"
    )
    monkeypatch.setenv(
        "UNITY_STAGING_CONCURRENT_CATALOGS", str(mode == "staged_parallel").lower()
    )
    db, factory, admin, source, domains = world
    with provider(world) as state:
        populate(state, ("bank_nl",))
        key = str(uuid4())
        apply(
            world, draft(world, parent_settings(key, domains[0].id, pattern="bank_nl"))
        )
        from tests.source_systems.test_filter_groups_mysql import discover_catalog

        discover_catalog(db, source, "bank_nl")
        source_id, admin_id = source.id, admin.id
        group_id = None
        if change != "add":
            group_id = filter_group_service.manage_group(
                db,
                admin,
                source_id,
                GroupInput(name="Bank filters", domain_id=domains[0].id),
            ).id
        if change == "remove":
            group = db.get_one(FilterGroup, group_id)
            filter_group_service.save_filters(
                db,
                admin,
                source_id,
                group.id,
                GroupSaveInput(
                    group_revision=group.revision,
                    active_policy_id=group.active_policy_id,
                    settings=FilterGroupPolicyInput(
                        scope_rules=[
                            GroupFilterInput(
                                name="Future schema", kind="schema", pattern="future"
                            )
                        ]
                    ),
                ),
            )
        queued = enqueue_source_sync(source, db)
        db.commit()
        changed = []

        def save_while_fetching(path):
            # The real HTTP fixture saves from another transaction while the scanner holds no database locks.
            if "/tables?" not in path or changed:
                return
            with factory() as editor:
                actor = editor.get_one(User, admin_id)
                identifier = group_id
                if identifier is None:
                    identifier = filter_group_service.manage_group(
                        editor,
                        actor,
                        source_id,
                        GroupInput(name="Bank filters", domain_id=domains[0].id),
                    ).id
                current = editor.get_one(FilterGroup, identifier)
                saved = filter_group_service.save_filters(
                    editor,
                    actor,
                    source_id,
                    identifier,
                    GroupSaveInput(
                        group_revision=current.revision,
                        active_policy_id=current.active_policy_id,
                        settings=FilterGroupPolicyInput(
                            scope_rules=[]
                            if change == "remove"
                            else [
                                GroupFilterInput(
                                    name="Exclude sales", kind="schema", pattern="sales"
                                )
                            ]
                        ),
                    ),
                )
                changed.append(saved.id)

        provider_state = cast(dict[str, object], state)
        provider_state["before_request"] = save_while_fetching
        if mode == "staged_parallel":
            from tests.source_systems.test_unity_concurrency import workers

            processes = workers(world, queued.id, 1)
            try:
                assert processes[0].wait(timeout=60) == 0
            finally:
                if processes[0].poll() is None:
                    processes[0].kill()
                processes[0].wait()
            db.expire_all()
            result = db.get_one(SourceSystemSyncRun, queued.id)
        else:
            result = run_source_system_sync(queued.id, session_factory=factory)
            db.expire_all()
        assert changed
        assert (
            result.status == "failed"
            and result.error_code == "filter_configuration_changed"
        )
        assert result.assets_marked_missing == 0
        assert not any(
            asset.asset_type.code in {"table", "column"} for asset in assets(world)
        )

        # A fresh scan uses the saved revision; removal resumes scope without expanding the failed attempt.
        del provider_state["before_request"]
        monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
        restored = execute(world)
        tables = [asset for asset in assets(world) if asset.asset_type.code == "table"]
        assert len(tables) == (1 if change == "remove" else 0)
        assert restored.assets_marked_missing == 0


def test_queued_version_is_stable_when_another_policy_publishes(world, monkeypatch):
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
    with provider(world) as state:
        populate(state)
        old = apply(world, draft(world, policy(("bank_nl",), exact=True)))
        db, factory, _, source, _ = world
        queued = enqueue_source_sync(source, db)
        db.commit()
        next_draft = draft(world, policy(("insurance_nl",), exact=True))
        with pytest.raises(HTTPException) as blocked:
            apply(world, next_draft)
        assert blocked.value.status_code == 409
        db.rollback()
        state["requests"].clear()
        result = run_source_system_sync(queued.id, session_factory=factory)
        assert result.status == "succeeded", result.error_code
        assert result.scan_policy_id == old.id
        assert requested_catalogs(state) == {"bank_nl"}
        apply(world, next_draft)
        state["requests"].clear()
        execute(world)
        assert requested_catalogs(state) == {"insurance_nl"}


@pytest.mark.parametrize("includes", [(), ("bank_*",)])
def test_catalog_workers_receive_only_published_admitted_work(
    world, monkeypatch, includes
):
    from app.unity_catalog.sync.staging_model import StagedCatalogWork
    from tests.source_systems.test_unity_concurrency import run_workers

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "true")
    with provider(world) as state:
        populate(state)
        published = apply(world, draft(world, policy(includes, ("bank_test_*",))))
        state["requests"].clear()
        result, _ = run_workers(world, 2)
        expected = {"bank_nl", "bank_be"} if includes else set()
        assert requested_catalogs(state) == expected
        assert result.scan_policy_id == published.id
        assert (
            set(
                world[0].scalars(
                    select(StagedCatalogWork.catalog).where(
                        StagedCatalogWork.run_id == result.id
                    )
                )
            )
            == expected
        )


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_explicit_empty_requested_catalogs_cannot_revert_to_unrestricted(
    world, monkeypatch, mode
):
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
    with provider(world) as state:
        populate(state)
        result = execute(world, requested={"catalogs": []})
        assert not requested_catalogs(state) and not assets(world)
        assert scope_result(result)["eligible_count"] == 0


def test_resumed_catalog_workers_ignore_a_broader_unpublished_draft(world, monkeypatch):
    from app.unity_catalog.sync.staging_model import StagedCatalogWork
    from tests.source_systems.test_unity_concurrency import workers

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "true")
    with provider(world) as state:
        populate(state)
        published = apply(world, draft(world, policy(("bank_nl",), exact=True)))
        db, factory, _, source, _ = world
        queued = enqueue_source_sync(source, db)
        db.commit()
        for _ in range(10):
            run_source_system_sync(queued.id, session_factory=factory)
            db.expire_all()
            if db.scalar(
                select(StagedCatalogWork.id).where(
                    StagedCatalogWork.run_id == queued.id
                )
            ):
                break
        else:
            pytest.fail("No resumable catalog work was created")
        # A saved draft is real shared configuration, but has no authority over this queued version.
        draft(world, policy(("*",)))
        processes = workers(world, queued.id, 2)
        try:
            for process in processes:
                assert process.wait(timeout=45) == 0, (
                    process.stderr.read().decode() if process.stderr else ""
                )
        finally:
            for process in processes:
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=10)
        db.expire_all()
        result = db.get_one(SourceSystemSyncRun, queued.id)
        assert result.status == "succeeded", result.error_code
        assert result.scan_policy_id == published.id
        assert requested_catalogs(state) == {"bank_nl"}


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_lineage_requires_both_published_endpoints(world, monkeypatch, mode):
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "false")
    with provider(world) as state:
        populate(state)
        # Retain previously imported identities so absence alone cannot mask an eligibility bug.
        execute(world)
        apply(world, draft(world, policy(("bank_nl", "bank_be"), exact=True)))
        state["rows"].append(
            item(
                "report",
                "included-view",
                "VIEW",
                catalog="bank_nl",
                columns=[dict(name="id", type_name="LONG", nullable=False)],
                dependencies=(
                    "bank_be.sales.first",
                    "bank_test_dev.sales.first",
                    "insurance_nl.sales.first",
                ),
            )
        )
        state["requests"].clear()
        metadata = execute(world)
        assert metadata.lineage_result is None
        result = extract_lineage(world)
        assert result.lineage_result is not None
        assert result.lineage_result.relationships_created == 1
        db = world[0]
        data_flow = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "data_flow"
            )
        )
        edges = list(
            db.scalars(
                select(AssetRelationship).where(
                    AssetRelationship.relationship_type_id == data_flow,
                    AssetRelationship.source_asset_id.in_(
                        select(Asset.id).where(Asset.source_system_id == world[3].id)
                    ),
                )
            )
        )
        assert len(edges) == 1
        assert "/bank_be/" in edges[0].source_asset.external_qualified_name
        assert "/bank_nl/" in edges[0].target_asset.external_qualified_name
        assert requested_catalogs(state) == {"bank_nl", "bank_be"}
