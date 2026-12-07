"""Unity history follows accepted identity and receipt transactions, not provider reads."""

import json

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.assets.history_model import AssetHistory
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover


@pytest.fixture(autouse=True)
def staged(monkeypatch):
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")


def revisions(world, identifier):
    return list(
        world[0].scalars(
            select(AssetHistory)
            .where(AssetHistory.asset_id == identifier)
            .order_by(AssetHistory.revision_number)
        )
    )


@pytest.mark.parametrize("mode", ["streaming", "legacy", "bulk"])
def test_identity_type_missing_and_restoration_share_true_previous_state(
    world, monkeypatch, mode
):
    monkeypatch.setenv(
        "UNITY_STAGING_APPLICATION_MODE", "legacy" if mode == "streaming" else mode
    )
    if mode == "streaming":
        monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "legacy")
    with provider(world) as upstream:
        upstream["rows"] = upstream["rows"][:1]
        assert scan(world).status == "succeeded"
        original = next(row for row in assets(world) if row.name == "first")
        identifier, original_type, original_token = (
            original.id,
            original.asset_type_id,
            original.external_id,
        )
        assert revisions(world, identifier) == []
        assert scan(world).status == "succeeded"
        assert revisions(world, identifier) == []

        # A stable provider identity can change locator, metamodel type and attributes together.
        changed = upstream["rows"][0]
        changed["name"], changed["table_type"] = "renamed", "VIEW"
        changed["comment"] = "Changed source meaning"
        changed["columns"][0]["type_name"] = "STRING"
        changed["view_definition"] = "SELECT do_not_retain_definition"
        applied = scan(world)
        assert applied.status == "succeeded", applied.error_code
        # The accepted type change also persists the newly reported View attributes.
        from app.assets.attribute_service import read_asset_attributes

        attributes = read_asset_attributes(identifier, world[0])
        assert {item.attribute_type.code: item.value for item in attributes.items}[
            "view_type"
        ] == "VIEW"
        first = revisions(world, identifier)
        assert len(first) == 1
        before = first[0].previous_state_json["asset"]
        assert before["name"] == "first"
        assert before["asset_type_id"] == original_type
        assert before["external_id"] == original_token
        assert "/asset/asset_type_id" in first[0].changed_fields_json
        assert "do_not_retain_definition" not in json.dumps(
            first[0].previous_state_json
        )

        # Repeated absence is observational; reappearance captures the accepted missing state once.
        upstream["rows"] = []
        missing = scan(world)
        assert missing.status == "succeeded", missing.error_code
        assert scan(world).status == "succeeded"
        assert len(revisions(world, identifier)) == 2
        upstream["rows"] = [changed]
        restored = scan(world)
        assert restored.status == "succeeded", restored.error_code
        rows = revisions(world, identifier)
        assert [row.revision_number for row in rows] == [1, 2, 3]
        assert [row.scan_run_id for row in rows] == [
            applied.id,
            missing.id,
            restored.id,
        ]
        assert rows[1].previous_state_json["asset"]["name"] == "renamed"
        assert rows[2].previous_state_json["asset"]["status"] == "missing"
        assert all(row.actor_kind == "system" for row in rows)
        assert all(row.change_source == "scan" for row in rows)
        assert all(row.operation_id for row in rows)
        assert all("lease_token" not in row.provenance_json for row in rows)
        assert rows[1].provenance_json["stage"] == "missing"


@pytest.mark.parametrize("after_commit", [False, True])
def test_application_history_and_receipt_recover_together(
    world, monkeypatch, after_commit
):
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    interrupted = False

    def remember_history(db, _context, _instances):
        if any(isinstance(row, AssetHistory) for row in db.new):
            db.info["history_commit_test"] = True

    def interrupt(db):
        nonlocal interrupted
        if not interrupted and db.info.get("history_commit_test"):
            interrupted = True
            raise CrashedWorker()

    with provider(world) as upstream:
        upstream["rows"] = upstream["rows"][:1]
        assert scan(world).status == "succeeded"
        identifier = next(row.id for row in assets(world) if row.name == "first")
        upstream["rows"][0]["comment"] = "Committed changed meaning"
        boundary = "after_commit" if after_commit else "before_commit"
        event.listen(Session, "before_flush", remember_history)
        event.listen(Session, boundary, interrupt)
        try:
            with pytest.raises(CrashedWorker):
                scan(world)
        finally:
            event.remove(Session, "before_flush", remember_history)
            event.remove(Session, boundary, interrupt)
        world[0].rollback()
        assert len(revisions(world, identifier)) == int(after_commit)
        resumed = recover(world)
        assert resumed.status == "succeeded", resumed.error_code
        world[0].expire_all()
        rows = revisions(world, identifier)
        assert len(rows) == 1 and rows[0].revision_number == 1
        assert rows[0].scan_run_id == resumed.id
        assert rows[0].previous_state_json["asset"]["description"] is None
