"""Persisted Filter Group history, safe details and server-side category pagination."""

from datetime import timedelta

import pytest
from fastapi import HTTPException

from app.assets.service import _utcnow
from app.audit.model import AuditRecord
from app.source_systems import filter_group_service as service
from app.source_systems.filter_group_history import filter_changes, group_activity
from app.source_systems.filter_group_model import FilterGroupPolicy
from app.source_systems.filter_group_schemas import GroupDraftInput
from app.source_systems.scan_schemas import FilterGroupPolicyInput, GroupFilterInput
from tests.source_systems.test_filter_groups_mysql import delegation as delegation
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def cell(value):
    # Test states mirror the audit writer's retained values, including empty and missing distinctions.
    return {"present": True, "value": value}


def change(before, after):
    # Before/after values are seeded independently of the current mutable policy row.
    return {"before": cell(before), "after": cell(after)}


def audit(
    delegation,
    kind="source_filter_group",
    object_id=None,
    changes=None,
    timestamp=None,
    description="Recorded legacy summary",
    operation="update",
):
    # Only test-owned audit rows are created, in an isolated PostgreSQL catalogue.
    db, _, _, source, _, team, _, _, group_id, _ = delegation
    row = AuditRecord(
        timestamp=timestamp or _utcnow(),
        actor_kind="user",
        user_id=team.id,
        actor_id=str(team.id),
        operation=operation,
        object_type=kind,
        object_id=str(object_id if object_id is not None else group_id),
        description=description,
        subject_type="data_asset",
        subject_id=f"source_system:{source.id}",
        changes=changes,
    )
    db.add(row)
    db.commit()
    return row


@pytest.mark.parametrize(
    ("kind", "category"),
    [
        ("source_filter_group", "filter_group"),
        ("source_filter_group_member", "authorized_users"),
        ("source_filter_group_policy", "filter_policies"),
    ],
)
def test_current_audit_receipts_remain_visible_after_subject_deletion(
    delegation, kind, category
):
    # Deleted memberships and policies retain their original receipt and source/group linkage.
    db, _, admin, source, _, _, _, _, group_id, _ = delegation
    receipt = audit(
        delegation,
        kind=kind,
        changes={
            "group_id": change(group_id, group_id),
            "name": change("Earlier name", "Retained name"),
        },
    )
    events = group_activity(db, admin, source.id, group_id, 0, 50, category)
    event = next(item for item in events if item.id == receipt.id)
    assert event.category == category
    db.refresh(receipt)
    assert receipt.object_type == kind


@pytest.mark.parametrize(
    "kind",
    ["source_mapping_group", "source_mapping_group_member", "source_group_policy"],
)
def test_retired_audit_object_names_are_not_in_current_group_history(delegation, kind):
    # Removed object-name aliases cannot enter a current Filter Group's activity stream.
    db, _, admin, source, _, _, _, _, group_id, _ = delegation
    receipt = audit(
        delegation, kind=kind, changes={"group_id": change(group_id, group_id)}
    )
    events = group_activity(db, admin, source.id, group_id, 0, 50)
    assert receipt.id not in {event.id for event in events}


def test_filter_diff_uses_recorded_ids_and_handles_omitted_legacy_values():
    # Renamed stable IDs are edits, while genuinely removed and added exclusions stay distinct.
    old = [
        {
            "id": "one",
            "name": "Temporary",
            "kind": "table",
            "match": "regex",
            "pattern": "^tmp_.*",
            "enabled": True,
        },
        {
            "id": "two",
            "name": "Old",
            "kind": "schema",
            "match": "exact",
            "pattern": "old",
        },
    ]
    new = [
        {**old[0], "name": "Scratch", "pattern": "^scratch_.*"},
        {
            "id": "three",
            "name": "New",
            "kind": "catalog",
            "match": "glob",
            "pattern": "banking_test*",
        },
    ]
    details = filter_changes(
        {"settings": change({"scope_rules": old}, {"scope_rules": new})}
    )
    assert [item.kind for item in details] == ["edited", "removed", "added"]
    assert details[0].before_filter is not None and details[0].after_filter is not None
    assert (
        details[0].before_filter.expression == "^tmp_.*"
        and details[0].after_filter.expression == "^scratch_.*"
    )
    unknown = filter_changes(
        {
            "settings": {
                "before": {"present": False, "reason": "omitted_too_large"},
                "after": cell({"scope_rules": new}),
            }
        }
    )
    assert all(item.kind == "recorded" for item in unknown)
    assert unknown[0].before_filter is None
    assert filter_changes({}) == []


def test_actual_policy_receipts_and_snapshot_details_remain_historical(delegation):
    db, _, admin, source, _, team, _, _, group_id, _ = delegation
    row = service.save_policy(
        db,
        team,
        source.id,
        group_id,
        GroupDraftInput(
            settings=FilterGroupPolicyInput(
                scope_rules=[
                    GroupFilterInput(
                        name="Temporary", kind="table", pattern="tmp_*", match="glob"
                    )
                ]
            )
        ),
    )
    events = group_activity(db, admin, source.id, group_id, 0, 30, "filter_policies")
    assert (
        events
        and events[0].policy_version == row.version
        and events[0].actor == team.username
    )
    assert events[0].details[0].after_filter is not None
    assert events[0].details[0].after_filter.expression == "tmp_*"
    stored = db.get_one(FilterGroupPolicy, row.id)
    stored.settings = FilterGroupPolicyInput().model_dump(mode="json")
    db.commit()
    original = next(
        event
        for event in group_activity(db, admin, source.id, group_id, 0, 50)
        if event.id == events[0].id
    )
    assert original.details[0].after_filter is not None
    assert original.details[0].after_filter.expression == "tmp_*"


def test_category_filter_and_timestamp_ties_precede_pagination(delegation):
    db, _, admin, source, _, team, outsider, _, group_id, _ = delegation
    now = _utcnow()
    seeded = [
        audit(
            delegation, changes={"name": change("Old", f"Name {index}")}, timestamp=now
        )
        for index in range(24)
    ]
    older = audit(
        delegation,
        kind="source_filter_group_policy",
        object_id=999999,
        timestamp=now - timedelta(days=1),
        changes={
            "group_id": change(None, group_id),
            "version": change(None, 8),
            "settings": change(None, {"scope_rules": []}),
        },
    )
    first = group_activity(db, admin, source.id, group_id, 0, 20)
    assert [item.id for item in first] == [item.id for item in reversed(seeded)][0:20]
    second = group_activity(db, admin, source.id, group_id, 20, 20)
    assert not {item.id for item in first} & {item.id for item in second}
    filtered = group_activity(db, admin, source.id, group_id, 0, 20, "filter_policies")
    assert [item.id for item in filtered] == [older.id] and filtered[
        0
    ].policy_version == 8
    # Same-source receipts referring to another group never leak through JSON association matching.
    leaked = audit(
        delegation,
        kind="source_filter_group_policy",
        object_id=999998,
        changes={"group_id": change(None, group_id + 500)},
    )
    assert leaked.id not in {
        item.id for item in group_activity(db, admin, source.id, group_id, 0, 100)
    }
    with pytest.raises(HTTPException) as denied:
        group_activity(db, team, source.id, group_id, 0, 20)
    assert denied.value.status_code == 403
    with pytest.raises(HTTPException) as denied:
        group_activity(db, outsider, source.id, group_id, 0, 20)
    assert denied.value.status_code == 404


def test_legacy_summaries_and_whitelisted_membership_details(delegation):
    _, _, admin, source, _, team, _, _, group_id, _ = delegation
    old = audit(delegation, description="Legacy authorization changed")
    member = audit(
        delegation,
        kind="source_filter_group_member",
        object_id=999997,
        operation="create",
        changes={
            "group_id": change(None, group_id),
            "user_id": change(None, team.id),
            "private_token": change(None, "must never be returned"),
        },
    )
    events = group_activity(delegation[0], admin, source.id, group_id, 0, 30)
    legacy = next(item for item in events if item.id == old.id)
    assert (
        legacy.summary == "Legacy authorization changed"
        and legacy.label is None
        and not legacy.details
    )
    added = next(item for item in events if item.id == member.id)
    assert (
        added.label == "Added an authorized user"
        and team.username in added.details[0].after_text
    )
    assert "must never be returned" not in added.model_dump_json()


def test_activity_api_preserves_list_contract_filters_and_authorization(
    delegation, monkeypatch
):
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    db, _, admin, source, _, team, outsider, _, group_id, _ = delegation
    audit(delegation, changes={"active": change(True, False)})
    # This test owns its overrides; later API requests must not inherit its selected editor.
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: admin)
    path = f"/source-systems/{source.id}/filter-groups/{group_id}/activity"
    with TestClient(app) as client:
        response = client.get(path + "?category=filter_group&limit=1")
        assert response.status_code == 200 and isinstance(response.json(), list)
        assert {
            "id",
            "actor",
            "timestamp",
            "summary",
            "label",
            "details",
        } <= response.json()[0].keys()
        assert response.json()[0]["label"] == "Changed group access or status"
        assert client.get(path + "?category=unsupported").status_code == 422
        app.dependency_overrides[get_current_user] = lambda: team
        assert client.get(path).status_code == 403
        app.dependency_overrides[get_current_user] = lambda: outsider
        assert client.get(path).status_code == 404


def test_shared_legacy_keys_do_not_invent_edits_for_bulk_exclusions():
    # Distinct filters sharing an old bulk key must retain exact unchanged rows before finding additions/removals.
    first = {
        "logical_key": "legacy",
        "name": "Bulk exclusions",
        "kind": "catalog",
        "match": "exact",
        "pattern": "banking_a",
    }
    kept = {**first, "pattern": "banking_b"}
    added = {**first, "pattern": "banking_c"}
    result = filter_changes(
        {
            "settings": change(
                {"scope_rules": [first, kept]}, {"scope_rules": [kept, added]}
            )
        }
    )
    assert [detail.kind for detail in result] == ["removed", "added"]
