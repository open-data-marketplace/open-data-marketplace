"""Stewardship survives real HTTP Unity observations and isolated PostgreSQL commits."""

import pytest
from sqlalchemy import func, select

from app.assets.attribute_service import read_asset_attributes
from app.assets.history_model import AssetHistory
from app.assets.history_service import finalize_history_unit
from app.assets.schemas import AssetUpdate
from app.assets.service import _utcnow, stage_asset_description, update_asset
from app.audit.model import AuditRecord
from app.audit.query import list_audit_records
from app.source_systems.model import SourceSystemConnection
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    item,
    provider,
    scan,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    pytestmark as pytestmark,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import world as world


def read_attribute_values(asset_id, db):
    # Compare stored values, separating unavailable definitions from explicit null clears.
    return {
        row.attribute_type.code: row.value
        for row in read_asset_attributes(asset_id, db).items
        if row.value is not None
    }


def table(world):
    # Assertions resolve the same provider identity, never a display-name match.
    return next(a for a in assets(world) if a.name == "first")


def test_steward_fields_survive_technical_and_domain_refresh(world):
    # Real editor/publication service writes own descriptive and governance fields independently of source metadata.
    db, _, admin, source, domains = world
    with provider(world) as state:
        # Connection ownership supplies the initial inherited Domain for this catalog.
        source.data_domain_id = domains[0].id
        db.commit()
        state["rows"][0]["comment"] = "Source description"
        assert scan(world).status == "succeeded"
        asset = table(world)
        update_asset(
            asset.id,
            AssetUpdate(
                description="Steward definition",
                display_name="Steward label",
                data_owner_id=admin.id,
            ),
            db,
            admin,
        )
        asset.data_domain_id = domains[0].id
        db.commit()
        owner_since = asset.data_owner_since
        state["rows"][0]["comment"] = "Changed upstream"
        state["rows"][0]["columns"][0]["type_name"] = "STRING"
        # A connection's new Domain refreshes inherited assignments while preserving explicit stewardship.
        source.data_domain_id = domains[1].id
        db.commit()
        assert scan(world).status == "succeeded"
        asset = table(world)
        assert (
            asset.description,
            asset.display_name,
            asset.data_owner_id,
            asset.data_owner_since,
            asset.effective_data_domain_id,
        ) == (
            "Steward definition",
            "Steward label",
            admin.id,
            owner_since,
            domains[0].id,
        )
        automatic = next(a for a in assets(world) if a.name == "report")
        assert automatic.effective_data_domain_id == domains[1].id
        assert automatic.resolved_domain_kind == "domain"
        assert (
            asset.data_domain_id == domains[0].id
            and asset.assignment_mode == "explicit"
        )
        column = next(
            a for a in assets(world) if a.external_qualified_name.endswith("/first/id")
        )
        assert read_attribute_values(column.id, db)["data_type"] == "STRING"
        assert (
            asset.metadata_json["_source_sync"]["source_description"]
            == "Changed upstream"
        )


@pytest.mark.parametrize("value", [None, "", "  ", "Changed source"])
def test_source_description_presence_and_steward_clear(world, value):
    # Omitted comments preserve; present null/empty/whitespace retain their distinct Unity contract values.
    db, _, admin, _, _ = world
    with provider(world) as state:
        state["rows"][0]["comment"] = "Original"
        scan(world)
        state["rows"][0].pop("comment")
        scan(world)
        assert table(world).description == "Original"
        state["rows"][0]["comment"] = value
        scan(world)
        assert table(world).description == value
        update_asset(table(world).id, AssetUpdate(description=None), db, admin)
        # If already null, make an actual edit then clear, preserving the publication no-op contract.
        if value is None:
            update_asset(
                table(world).id, AssetUpdate(description="Temporary"), db, admin
            )
            update_asset(table(world).id, AssetUpdate(description=None), db, admin)
        state["rows"][0]["comment"] = "Must not replace an explicit clear"
        scan(world)
        assert table(world).description is None


def test_omitted_technical_fields_and_definition_retention(world):
    # Disabled definitions cause no dedicated definition request and retain earlier collected SQL without refreshing it.
    db, _, _, source, _ = world
    with provider(world) as state:
        connection = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == source.id
            )
        )
        connection.connection_options_json = {
            **connection.connection_options_json,
            "include_view_definitions": True,
        }
        source.import_lineage = False
        db.commit()
        state["rows"][1]["view_definition"] = "SELECT restricted_value FROM first"
        scan(world)
        column = next(
            a for a in assets(world) if a.external_qualified_name.endswith("/first/id")
        )
        old = read_attribute_values(column.id, db)
        connection = db.get_one(SourceSystemConnection, connection.id)
        connection.connection_options_json = {
            **connection.connection_options_json,
            "include_view_definitions": False,
        }
        db.commit()
        state["requests"].clear()
        state["rows"][0]["columns"][0] = {"name": "id", "column_id": "C"}
        state["rows"][1]["view_definition"] = "Changed restricted SQL"
        scan(world)
        assert read_attribute_values(column.id, db) == old
        view = next(a for a in assets(world) if a.name == "report")
        assert (
            view.metadata_json["_source_sync"]["properties"]["view_definition"]
            == "SELECT restricted_value FROM first"
        )
        assert not any("/tables/" in path for path in state["requests"])
        state["rows"][0]["columns"][0]["type_name"] = None
        scan(world)
        # A redacted type is unavailable evidence, never authority to erase the last observed type.
        assert read_attribute_values(column.id, db) == old


@pytest.mark.parametrize("status", ["deprecated", "archived"])
def test_manual_lifecycle_and_synchronization_missing_receipts(world, status):
    # A stable-ID reappearance preserves deliberate lifecycle choices; only a recorded synchronization absence is reversible.
    db, _, admin, _, _ = world
    with provider(world) as state:
        scan(world)
        asset = table(world)
        update_asset(asset.id, AssetUpdate(status=status), db, admin)
        scan(world)
        assert table(world).status == status
        state["rows"] = state["rows"][1:]
        scan(world)
        db.refresh(asset)
        assert asset.status == ("missing" if status == "deprecated" else "archived")
        state["rows"].insert(0, item())
        scan(world)
        assert table(world).id == asset.id and table(world).status == status


def test_unknown_provenance_and_unowned_missing_are_conservative(world):
    # The data migration never identifies provider authorship by comparing text or guessing from a lifecycle label.
    db, _, _, _, _ = world
    with provider(world) as state:
        scan(world)
        asset = table(world)
        asset.description = "Legacy human definition with unknown authorship"
        db.commit()
        asset.metadata_json = {
            "_source_sync": {
                **asset.metadata_json["_source_sync"],
                "field_ownership": {},
            }
        }
        db.commit()
        before = asset.description
        state["rows"][0]["comment"] = "Unknown authorship must survive"
        scan(world)
        assert table(world).description == before
        asset.status = "missing"
        db.commit()
        scan(world)
        assert table(world).status == "missing"


def test_unchanged_scan_has_no_asset_metadata_audit_or_definition_leak(world):
    # Run observation counters may advance, but repeated source observations are not edits to stewarded Assets.
    db, _, admin, _, _ = world
    with provider(world) as state:
        connection = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == world[3].id
            )
        )
        connection.connection_options_json = {
            **connection.connection_options_json,
            "include_view_definitions": True,
        }
        db.commit()
        state["rows"][1]["view_definition"] = "SELECT restricted_value FROM first"
        scan(world)
        asset = table(world)
        stage_asset_description(asset, "Publication-maintained", db, admin)
        finalize_history_unit(db)
        db.commit()
        scan(world)
        stamp, seen = asset.metadata_updated_at, asset.last_seen_at
        cutoff = db.scalar(select(func.max(AuditRecord.id))) or 0
        result = scan(world)
        db.refresh(asset)
        assert result.assets_updated == 0
        assert asset.metadata_updated_at == stamp and asset.last_seen_at >= seen
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditRecord)
                .where(AuditRecord.id > cutoff, AuditRecord.object_type == "asset")
            )
            == 0
        )
        records = list(
            db.scalars(select(AuditRecord).where(AuditRecord.object_type == "asset"))
        )
        assert all("restricted_value" not in str(row.changes) for row in records)
        history = list(
            db.scalars(select(AssetHistory).where(AssetHistory.asset_id == asset.id))
        )
        assert len(history) == 1
        assert history[0].change_source == "publication"
        assert history[0].actor_id == str(admin.id)
        assert history[0].previous_state_json["asset"]["description"] is None


def test_legacy_definition_audit_is_redacted_on_read_without_rewriting_history(world):
    # Historical receipts stay append-only while current readers apply today's restricted-definition policy.
    db, _, admin, _, _ = world
    legacy = AuditRecord(
        timestamp=_utcnow(),
        actor_kind="user",
        user_id=admin.id,
        operation="update",
        object_type="asset",
        object_id="legacy-fixture",
        description="Historical fixture",
        changes={
            "metadata_json": {
                "after": {"value": {"view_definition": "restricted legacy SQL"}}
            }
        },
    )
    db.add(legacy)
    db.commit()
    result = list_audit_records(db, admin)
    entry = next(row for row in result.items if row.id == legacy.id)
    assert entry.changes is not None
    change = entry.changes["metadata_json"]
    assert isinstance(change, dict) and change["value_policy"] == "redacted"
    assert "restricted legacy SQL" not in str(entry.changes)
    db.refresh(legacy)
    assert "restricted legacy SQL" in str(legacy.changes)
