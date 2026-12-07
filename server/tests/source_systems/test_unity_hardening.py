"""Integrated scanner regressions use owned HTTP/PostgreSQL fixtures only."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.source_systems.scan_model import DiscoveredContainer
from app.unity_catalog.connector.mapping import provider_identity, qualified_name
from app.unity_catalog.sync.comparison import _insert
from app.unity_catalog.sync.staging_model import (
    StagedCatalogWork,
    StagedChange,
    StagedDiscovery,
    StagedObservation,
)
from app.unity_catalog.sync.staging_store import cleanup_staging
from scripts.compare_unity_inventory import InventoryRecord, compare
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    item,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def test_retention_bounds_catalog_children_as_well_as_observations(world, monkeypatch):
    # Retention must not hide an unbounded child-work cascade behind a one-row discovery deletion.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    with provider(world):
        run = scan(world)
        assert run.status == "succeeded"
    db, factory, _, source, _ = world
    db.add_all(
        StagedCatalogWork(
            run_id=run.id,
            source_id=source.id,
            epoch=1,
            catalog_key=f"retained-{number}",
            catalog=f"retained-{number}",
            status="complete",
        )
        for number in range(11)
    )
    db.commit()
    before = datetime.now(UTC).replace(tzinfo=None) + timedelta(days=100)
    while db.get(StagedDiscovery, run.id) is not None:
        count = db.scalar(
            select(func.count())
            .select_from(StagedCatalogWork)
            .where(StagedCatalogWork.run_id == run.id)
        )
        db.rollback()
        removed = cleanup_staging(factory, before, limit=3)
        assert 0 < removed <= 3
        db.expire_all()
        after = db.scalar(
            select(func.count())
            .select_from(StagedCatalogWork)
            .where(StagedCatalogWork.run_id == run.id)
        )
        assert count - after <= 3


def test_classification_updates_only_new_receipt_ids_and_replay_does_no_work(
    world, monkeypatch
):
    # One batch must never sweep an unrelated pending unit, even if the planner's statistics are stale.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    with provider(world):
        run = scan(world)
        assert run.status == "succeeded"
    db = world[0]

    def pending(key):
        # Minimal provisional claims are test-owned evidence, not authoritative Asset application instructions.
        return dict(
            run_id=run.id,
            epoch=1,
            key=key,
            locator=key,
            category="pending",
            reason="eligible",
            fingerprint_version=1,
            facts={
                "renamed_or_moved": False,
                "attributes_changed": False,
                "prior_fingerprint_version": None,
            },
            target_state={},
        )

    _insert(db, [pending("owned")])
    unrelated = StagedChange(**pending("unrelated"))
    db.add(unrelated)
    db.commit()
    owned = db.scalar(
        select(StagedChange).where(
            StagedChange.run_id == run.id, StagedChange.key == "owned"
        )
    )
    assert owned is not None and owned.category == "new"
    timestamp = owned.updated_at
    _insert(db, [pending("owned")])
    db.commit()
    db.expire_all()
    assert unrelated.category == "pending"
    assert owned.updated_at == timestamp


def test_initial_unchanged_and_one_percent_metadata_match_source_oracle(
    world, monkeypatch, tmp_path
):
    # Three changed tables among roughly 306 normalized Assets exercise a realistic sparse-change scan.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    db, _, _, source, _ = world
    with provider(world) as state:
        state["rows"] = [item(f"table_{n}", f"native-{n}") for n in range(100)]
        first = scan(world)
        assert first.status == "succeeded"
        identities = {a.external_id: a.id for a in assets(world)}
        second = scan(world)
        assert second.status == "succeeded"
        assert (
            second.assets_updated
            == second.assets_created
            == second.assets_marked_missing
            == 0
        )
        assert second.assets_unchanged == first.assets_created
        for row in state["rows"][:3]:
            row["comment"] = f"Provider description for {row['name']}"
        changed = scan(world)
        assert changed.status == "succeeded"
        assert changed.assets_updated == 3
        assert changed.assets_created == changed.assets_marked_missing == 0
        current = {a.external_id: a for a in assets(world)}
        assert {key: value.id for key, value in current.items()} == identities
        # Expected records come from the HTTP provider rows, not stored fingerprints or count totals.
        expected = sorted(
            [
                InventoryRecord(
                    identity=provider_identity("object", row["table_id"]),
                    kind="table",
                    parents=[provider_identity("schema", "main:sales")],
                    state="active",
                    content={
                        "name": row["name"],
                        "locator": qualified_name(
                            source.code, "main", "sales", row["name"]
                        ),
                        "description": row.get("comment"),
                        # The fixture publishes a sales-schema override before any scan starts.
                        "domain": world[4][1].id,
                    },
                    asset_id=identities[provider_identity("object", row["table_id"])],
                )
                for row in state["rows"]
            ],
            key=lambda row: row.identity,
        )
        parent_rows = db.execute(
            select(AssetRelationship.target_asset_id, Asset.external_id)
            .join(Asset, Asset.id == AssetRelationship.source_asset_id)
            .join(
                AssetRelationshipType,
                AssetRelationshipType.id == AssetRelationship.relationship_type_id,
            )
            .where(
                Asset.source_system_id == source.id,
                AssetRelationshipType.code == "contains",
            )
        ).all()
        actual = [
            InventoryRecord(
                identity=row.identity,
                kind=current[row.identity].asset_type.code,
                parents=[
                    parent
                    for target, parent in parent_rows
                    if target == current[row.identity].id
                ],
                state=current[row.identity].status,
                asset_id=current[row.identity].id,
                content={
                    "name": current[row.identity].name,
                    "locator": current[row.identity].external_qualified_name,
                    "description": current[row.identity].description,
                    "domain": current[row.identity].effective_data_domain_id,
                },
            )
            for row in expected
        ]
        result = compare(expected, actual)
        assert result["passed"], result
        # Accepted observations retain field presence independently of effective Marketplace values and governance.
        accepted = db.scalars(
            select(StagedObservation).where(
                StagedObservation.run_id == changed.id,
                StagedObservation.epoch == 1,
                StagedObservation.object_type == "table",
            )
        ).all()
        expected_observations = [
            row.model_copy(
                update={
                    "asset_id": None,
                    "content": {
                        **{
                            key: value
                            for key, value in row.content.items()
                            if key != "domain"
                        },
                        "description_available": row.content["description"] is not None,
                    },
                }
            )
            for row in expected
        ]
        actual_observations = sorted(
            [
                InventoryRecord(
                    identity=row.provider_identity,
                    kind="table",
                    parents=[row.parent_identity],
                    state="active",
                    content={
                        "name": row.payload["name"],
                        "locator": row.locator,
                        "description": row.payload.get("description"),
                        "description_available": "description" in row.payload,
                    },
                )
                for row in accepted
            ],
            key=lambda row: row.identity,
        )
        observation_result = compare(expected_observations, actual_observations)
        assert observation_result["passed"], observation_result
        destination = Path(os.getenv("UNITY_HARDENING_OUTPUT", str(tmp_path)))
        destination.mkdir(parents=True, exist_ok=True)
        for label, rows in [("expected", expected), ("actual", actual)]:
            (destination / f"sparse-{label}.jsonl").write_text(
                "".join(row.model_dump_json() + "\n" for row in rows)
            )
        (destination / "sparse-validity.json").write_text(json.dumps(result, indent=2))
        (destination / "sparse-accepted-validity.json").write_text(
            json.dumps(observation_result, indent=2)
        )


def test_wide_table_conflicting_native_columns_never_certifies_or_marks_missing(
    world, monkeypatch
):
    # A wide table crosses many application receipts; conflicting descendants cannot certify its full population.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    with provider(world) as state:
        state["rows"] = [
            item(
                columns=[
                    {
                        "name": f"column_{n}",
                        "column_id": f"column-id-{n}",
                        "type_name": "STRING",
                        "position": n,
                    }
                    for n in range(1001)
                ]
            )
        ]
        first = scan(world)
        assert first.status == "succeeded"
        identifiers = {a.external_id: a.id for a in assets(world)}
        table = next(a for a in assets(world) if a.asset_type.code == "table")
        state["rows"][0]["columns"][-1]["column_id"] = "column-id-0"
        conflict = scan(world)
        assert conflict.status == "partially_succeeded", conflict.error_code
        assert conflict.assets_marked_missing == 0
        assert {a.external_id: a.id for a in assets(world)} == identifiers
        assert all(a.status == "active" for a in assets(world))
        inventory = world[0].scalar(
            select(DiscoveredContainer).where(
                DiscoveredContainer.imported_asset_id == table.id
            )
        )
        assert inventory is not None and not inventory.enumeration_complete
