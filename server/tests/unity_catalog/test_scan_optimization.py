"""Inventory evidence and recovery remain exact when small Unity batches are combined."""

from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.connectors.models import (
    DiscoveredAsset,
    DiscoveryBatch,
    DiscoveryEnumeration,
    ScanWorkProgress,
)
from app.core.config import JobSettings
from app.source_systems.jobs import fail_stale_syncs
from app.source_systems.model import SourceSystemConnection, SourceSystemSyncRun
from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    native,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_durable_staging import CrashedWorker


def test_coalescing_preserves_inventory_evidence_and_completion():
    # Combining safe units must preserve every observation and the final completion barrier.
    connector = object.__new__(UnityCatalogMetadataConnector)
    connector._batch_size = 3
    observed = [
        DiscoveredAsset(
            asset_type_code=kind,
            name=name,
            external_qualified_name=locator,
            parent_external_qualified_name=parent,
        )
        for kind, name, locator, parent in (
            ("catalog", "main", "unity_catalog://fixture/main", None),
            (
                "schema",
                "sales",
                "unity_catalog://fixture/main/sales",
                "unity_catalog://fixture/main",
            ),
            (
                "table",
                "first",
                "unity_catalog://fixture/main/sales/first",
                "unity_catalog://fixture/main/sales",
            ),
            (
                "column",
                "id",
                "unity_catalog://fixture/main/sales/first/id",
                "unity_catalog://fixture/main/sales/first",
            ),
        )
    ]
    evidence = DiscoveryEnumeration(
        container_identity=None,
        asset_type_codes=("catalog",),
        status="limited",
        diagnostic="visibility_unverified",
    )
    original = [
        connector._batch(observed[:1]),
        DiscoveryBatch(
            enumerations=(evidence,),
            warnings=("Limited visibility",),
            is_complete=False,
        ),
        connector._batch(observed[1:2]),
        connector._batch(observed[2:3]),
        connector._batch(observed[3:]),
        DiscoveryBatch(is_complete=True),
    ]
    result = list(connector._coalesce(iter(original)))
    assert [asset for batch in result for asset in batch.assets] == observed
    assert [edge for batch in result for edge in batch.relationships] == [
        edge for batch in original for edge in batch.relationships
    ]
    assert [entry for batch in result for entry in batch.enumerations] == [evidence]
    assert [warning for batch in result for warning in batch.warnings] == [
        "Limited visibility"
    ]
    assert len(result) == 2
    assert all(len(batch.assets) <= 3 for batch in result)
    assert [batch.is_complete for batch in result] == [False, True]


def test_work_progress_remains_a_barrier_and_partial_stream_stays_partial():
    # Progress announcements retain their ordering, and exhaustion never invents success.
    connector = object.__new__(UnityCatalogMetadataConnector)
    connector._batch_size = 3
    work = DiscoveryBatch(
        work=ScanWorkProgress(unit="tables", total=2, completed=0), is_complete=False
    )
    evidence = DiscoveryBatch(
        enumerations=(
            DiscoveryEnumeration(
                container_identity=None,
                asset_type_codes=("catalog",),
                status="forbidden",
                diagnostic="permission_denied",
            ),
        ),
        is_complete=False,
    )
    result = list(connector._coalesce(iter([evidence, work, evidence])))
    assert result == [evidence, work, evidence]
    assert not any(batch.is_complete for batch in result)
    limited = DiscoveryBatch(
        enumerations=(
            DiscoveryEnumeration(
                container_identity=None,
                asset_type_codes=("catalog",),
                status="limited",
                diagnostic="visibility_unverified",
            ),
        ),
        is_complete=False,
    )
    bounded = list(connector._coalesce(iter([limited] * 7)))
    assert [len(batch.enumerations) for batch in bounded] == [3, 3, 1]


@pytest.mark.parametrize("after_commit", [False, True])
def test_legacy_recovery_preserves_committed_identity(world, monkeypatch, after_commit):
    # A lost legacy worker preserves committed units; a replacement scan must complete without duplicates.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "legacy")
    db, factory, _, source, _ = world
    with provider(world) as remote:
        connection = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == source.id
            )
        )
        monkeypatch.setenv(
            "UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT", str(connection.port)
        )
        source.import_lineage = False
        db.commit()
        remote["rows"][0]["columns"] = [
            dict(
                name=f"c{i}",
                column_id=f"column-{i}",
                type_name="LONG",
                type_text="bigint",
                nullable=False,
                position=i,
            )
            for i in range(220)
        ]
        crashed = False

        def interrupt(session):
            # Interrupt only an application safe unit, on either side of its real database commit.
            nonlocal crashed
            if (
                not crashed
                and not session.in_nested_transaction()
                and session.info.get("scan_commit_purpose") == "application"
            ):
                crashed = True
                raise CrashedWorker()

        boundary = "after_commit" if after_commit else "before_commit"
        event.listen(Session, boundary, interrupt)
        try:
            with pytest.raises(CrashedWorker):
                scan(world)
        finally:
            event.remove(Session, boundary, interrupt)
        assert crashed
        partial = {asset.external_id: asset.id for asset in assets(world)}
        assert bool(partial) is after_commit
        with factory() as recovery, recovery.begin():
            run = recovery.scalar(
                select(SourceSystemSyncRun)
                .where(SourceSystemSyncRun.source_system_id == source.id)
                .order_by(SourceSystemSyncRun.id.desc())
            )
            assert run is not None and run.status == "running"
            run.lease_expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(
                seconds=120
            )
        assert (
            fail_stale_syncs(JobSettings(stale_run_seconds=60), session_factory=factory)
            == 1
        )
        complete = scan(world)
        assert complete.status == "succeeded", complete.error_code
        retained = {asset.external_id: asset.id for asset in assets(world)}
        assert partial.items() <= retained.items()
        assert len(retained) == len(assets(world))
        repeated = scan(world)
        assert (
            repeated.assets_created
            == repeated.assets_updated
            == repeated.assets_marked_missing
            == 0
        )
        assert retained == {asset.external_id: asset.id for asset in assets(world)}
        # A provider rename still preserves opaque identity after the changed batch boundary.
        before = native(world, "A").id
        remote["rows"][0]["name"] = "renamed_records"
        renamed = scan(world)
        assert renamed.status == "succeeded"
        assert native(world, "A").id == before
        assert retained == {asset.external_id: asset.id for asset in assets(world)}


def test_unverified_absence_never_marks_retained_inventory_missing(world, monkeypatch):
    # An unattested visible listing cannot turn hidden tables into deletion evidence.
    with provider(world) as remote:
        monkeypatch.delenv("UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT", raising=False)
        initial = scan(world)
        # Selective visibility is informational; absence remains unverified even when extraction succeeds.
        assert initial.status == "succeeded"
        assert initial.inventory_complete is False
        retained = {asset.external_id: asset.id for asset in assets(world)}
        remote["rows"] = []
        hidden = scan(world)
        assert hidden.status == "succeeded"
        assert hidden.inventory_complete is False
        assert hidden.assets_marked_missing == 0
        assert retained == {asset.external_id: asset.id for asset in assets(world)}
        assert all(asset.status != "missing" for asset in assets(world))


def test_failed_partition_does_not_break_published_product(world, monkeypatch):
    # A provider permission failure must preserve a published Product's retained schema promise.
    from copy import deepcopy

    from app.data_products.model import DataProduct, DataProductRelease
    from tests.data_products.test_release_schema_snapshot_mysql import (
        ScanWorld,
        publish_scanned,
    )

    db, _, admin, source, domains = world
    with provider(world) as remote:
        connection = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == source.id
            )
        )
        monkeypatch.setenv(
            "UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT", str(connection.port)
        )
        source.import_lineage = False
        db.commit()
        for index, column in enumerate(remote["rows"][0]["columns"]):
            column.update(
                nullable=index != 0,
                position=index,
                type_text="bigint" if index == 0 else "string",
            )
        assert scan(world).status == "succeeded"
        table = native(world, "A")
        product = DataProduct(
            name="Published scan regression",
            definition="Retained source schema",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=domains[1].id,
            data_product_owner_id=admin.id,
            certification_status=False,
            ownership_acknowledged=True,
        )
        db.add(product)
        db.commit()
        release = publish_scanned(ScanWorld(db, admin, [product]), table)
        db.commit()
        baseline = deepcopy(db.get_one(DataProductRelease, release.id).schema_snapshot)

        def deny(handler):
            # Only the promised table's partition loses visibility; siblings remain healthy.
            if (
                "/tables?" in handler.path
                and "catalog_name=main" in handler.path
                and "schema_name=sales" in handler.path
            ):
                handler.send_error(403)
                return True
            return False

        cast(dict[str, object], remote)["respond"] = deny
        partial = scan(world)
        assert partial.status == "partially_succeeded"
        assert partial.assets_marked_missing == 0
        db.refresh(product)
        assert product.status == "published"
        assert product.compatibility_status != "broken"
        assert db.get_one(DataProductRelease, release.id).schema_snapshot == baseline
