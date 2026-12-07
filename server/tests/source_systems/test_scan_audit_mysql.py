"""Scans retain operational evidence without creating audit history."""

import pytest
from sqlalchemy import func, select, update

from app.assets.model import Asset
from app.audit.model import AuditRecord, AuditRecordSubject
from app.audit.scan_activity import scan_activity
from app.unity_catalog.catalog_discovery import discover_catalogs
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    item,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def audit_counts(db):
    # Count both receipts and their subject links, rather than filtering away unexpected scan events.
    return tuple(
        db.scalar(select(func.count()).select_from(model))
        for model in (AuditRecord, AuditRecordSubject)
    )


def test_initial_unchanged_changed_missing_and_discovery_scans_create_no_audit(world):
    # The actual HTTP provider, queue, worker, leases and importer run against an owned PostgreSQL schema.
    db, _, admin, source, _ = world
    with provider(world) as state:
        before = audit_counts(db)
        initial = scan(world)
        assert initial.status == "succeeded" and initial.assets_created > 0
        assert audit_counts(db) == before
        identities = {asset.external_id: asset.id for asset in assets(world)}
        repeated = scan(world)
        assert repeated.assets_created == repeated.assets_updated == 0
        assert repeated.assets_unchanged == initial.assets_created
        assert audit_counts(db) == before
        state["rows"][0]["columns"][0]["comment"] = "Changed provider description"
        changed = scan(world)
        assert changed.status == "succeeded" and changed.assets_updated == 1
        assert {asset.external_id: asset.id for asset in assets(world)} == identities
        assert audit_counts(db) == before
        state["rows"] = [item("report", "B", "VIEW")]
        missing = scan(world)
        assert missing.status == "succeeded" and missing.assets_marked_missing == 3
        assert audit_counts(db) == before
        discovered = discover_catalogs(source.id, db, admin)
        assert (
            discovered.status == "succeeded" and discovered.containers_discovered == 2
        )
        assert audit_counts(db) == before

        # A manual edit after scan execution still produces the usual governance receipt.
        asset = assets(world)[0]
        asset.description = "Manually curated description"
        db.commit()
        assert audit_counts(db)[0] == before[0] + 1


def test_scan_scope_restores_ordinary_orm_and_bulk_auditing(world):
    # A shared request session must not carry its scan exclusion into later manual changes.
    db = world[0]
    before = audit_counts(db)
    with scan_activity(db):
        asset = Asset(asset_type_id=5, name="Scan-owned observation")
        db.add(asset)
    db.commit()
    assert audit_counts(db) == before
    with scan_activity(db):
        db.execute(
            update(Asset).where(Asset.id == asset.id).values(description="Scan update")
        )
    db.commit()
    assert audit_counts(db) == before
    db.execute(
        update(Asset).where(Asset.id == asset.id).values(description="Manual update")
    )
    db.commit()
    assert audit_counts(db)[0] == before[0] + 1


def test_failed_scan_scope_rolls_back_and_preserves_manual_auditing(world):
    # A failed scan cannot leak either pending observations or its exclusion into later manual work.
    db = world[0]
    before = audit_counts(db)
    with pytest.raises(RuntimeError, match="scan failed"):
        with scan_activity(db):
            db.add(Asset(asset_type_id=5, name="Rolled back scan observation"))
            db.flush()
            raise RuntimeError("scan failed")
    assert audit_counts(db) == before
    assert (
        db.scalar(select(Asset.id).where(Asset.name == "Rolled back scan observation"))
        is None
    )
    db.add(Asset(asset_type_id=5, name="Manual observation after failure"))
    db.commit()
    assert audit_counts(db)[0] == before[0] + 1


def test_scan_scope_preserves_pending_manual_audit(world):
    # A scan started in a shared session must not swallow a manual edit waiting to be flushed.
    db = world[0]
    before = audit_counts(db)
    manual = Asset(asset_type_id=5, name="Pending manual observation")
    db.add(manual)
    with scan_activity(db):
        db.add(Asset(asset_type_id=5, name="Operational observation"))
    db.commit()
    assert audit_counts(db)[0] == before[0] + 1
    assert db.scalar(
        select(AuditRecord.object_id).order_by(AuditRecord.id.desc()).limit(1)
    ) == str(manual.id)


@pytest.mark.parametrize("bulk", [False, True])
def test_scan_exclusion_does_not_allow_audit_tampering(world, bulk):
    # Excluding scan observations never grants permission to rewrite protected history.
    db = world[0]
    db.add(Asset(asset_type_id=5, name="Audited manual observation"))
    db.commit()
    receipt = db.scalar(select(AuditRecord).order_by(AuditRecord.id.desc()).limit(1))
    original = receipt.description
    with pytest.raises(ValueError, match="cannot be updated or deleted"):
        with scan_activity(db):
            if bulk:
                db.execute(
                    update(AuditRecord)
                    .where(AuditRecord.id == receipt.id)
                    .values(description="Tampered")
                )
            else:
                receipt.description = "Tampered"
    db.refresh(receipt)
    assert receipt.description == original
