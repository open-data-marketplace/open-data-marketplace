"""Committed semantic transitions, rather than flush attempts, define Asset history."""

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from queue import Queue

import pytest
from fastapi import HTTPException
from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import IntegrityError

from app.assets.history_model import AssetHistory
from app.assets.history_service import (
    HistoryCaptureError,
    finalize_history_unit,
    lock_asset,
    stage_existing,
)
from app.assets.model import Asset, AssetAttributeType, AssetAttributeValue, AssetType
from app.assets.schemas import AssetBusinessMetadataUpdate, AssetUpdate
from app.assets.service import (
    _commit,
    archive_asset,
    read_asset,
    update_asset,
    update_asset_business_metadata,
)
from app.audit.context import AuditContext, bind_audit_context
from app.audit.service import set_audit_actor
from app.source_systems.execution_lease import LeaseLost, fenced_run
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.sync_service import _claim
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.fixture
def asset(world):
    db, _factory, actor, source, _domains = world
    kind = db.scalars(select(AssetType).where(AssetType.code == "table")).one()
    row = Asset(asset_type_id=kind.id, name="original", source_system_id=source.id)
    db.add(row)
    db.commit()
    set_audit_actor(db, actor)
    return row


def history(db, asset_id):
    return list(
        db.scalars(
            select(AssetHistory)
            .where(AssetHistory.asset_id == asset_id)
            .order_by(AssetHistory.revision_number)
        )
    )


def test_creation_and_identical_update_have_no_previous_state(world, asset):
    db, _factory, actor, _source, _domains = world
    assert history(db, asset.id) == []
    update_asset(asset.id, AssetUpdate(name=asset.name), db, actor)
    assert history(db, asset.id) == []


def test_finalization_conflict_preserves_http_error_and_rolls_back(world, asset):
    db = world[0]
    other = Asset(
        asset_type_id=asset.asset_type_id,
        name="Concurrent identity holder",
        source_system_id=asset.source_system_id,
        external_id="already-claimed",
    )
    db.add(other)
    db.commit()
    stage_existing(db, asset)
    asset.external_id = other.external_id
    with pytest.raises(HTTPException) as error:
        _commit(db, asset, "Asset could not be saved")
    assert error.value.status_code == 409
    assert error.value.detail == "Asset could not be saved"
    assert db.get_one(Asset, asset.id).external_id is None
    assert history(db, asset.id) == []


def test_scalar_transition_preserves_complete_previous_state_and_revision(world, asset):
    db, _factory, actor, source, _domains = world
    update_asset(
        asset.id, AssetUpdate(name="renamed", display_name="Friendly"), db, actor
    )
    update_asset(asset.id, AssetUpdate(name="again"), db, actor)
    rows = history(db, asset.id)
    assert [row.revision_number for row in rows] == [1, 2]
    assert rows[0].previous_state_json["asset"]["name"] == "original"
    assert rows[0].previous_state_json["asset"]["source_system_id"] == source.id
    assert rows[1].previous_state_json["asset"]["name"] == "renamed"
    assert set(rows[0].changed_fields_json) == {
        "/asset/name",
        "/asset/display_name",
    }
    assert rows[0].change_category == "mixed"
    assert rows[0].actor_id == str(actor.id)
    assert rows[0].change_source == "user"


def test_history_endpoint_filters_and_limits_disclosure(world, asset):
    # Exercise the authenticated route against real committed changes.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.assets.router import router
    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user

    db, _, actor, _, _ = world
    api = FastAPI()
    api.include_router(router)
    api.dependency_overrides[get_db] = lambda: db
    client = TestClient(api)
    path = f"/assets/{asset.id}/history"
    assert client.get(path).status_code == 401
    api.dependency_overrides[get_current_user] = lambda: actor
    assert client.get(path).json()["items"] == []
    update_asset(asset.id, AssetUpdate(description="Supplier"), db, actor)
    update_asset(asset.id, AssetUpdate(name="renamed"), db, actor)
    rows = client.get(path).json()["items"]
    assert [row["revision"] for row in rows] == [2, 1]
    assert rows[1]["changes"] == [
        {"field": "Definition", "previous": None, "current": "Supplier"}
    ]
    assert "previous_state_json" not in rows[0]
    assert (
        client.get(path + "?field=Definition&days=30&source=user").json()["items"]
        == rows[1:]
    )
    assert client.get(path + "?before=2").json()["items"] == rows[1:]
    assert client.get(path + "?source=scan").json()["items"] == []
    assert client.get(path + "?field=invalid").status_code == 422
    assert client.get("/assets/0/history").status_code == 404


def test_description_normalization_and_owner_date(world, asset):
    db, _factory, actor, _source, _domains = world
    update_asset(asset.id, AssetUpdate(description=" a\r\nb "), db, actor)
    update_asset(asset.id, AssetUpdate(description="a\nb"), db, actor)
    assert len(history(db, asset.id)) == 1
    update_asset_business_metadata(
        asset.id, AssetBusinessMetadataUpdate(data_owner_id=actor.id), db, actor
    )
    since = asset.data_owner_since
    update_asset_business_metadata(
        asset.id, AssetBusinessMetadataUpdate(data_owner_id=actor.id), db, actor
    )
    assert asset.data_owner_since == since
    assert len(history(db, asset.id)) == 2
    update_asset_business_metadata(
        asset.id,
        AssetBusinessMetadataUpdate(data_owner_id=None, description="net  income"),
        db,
        actor,
    )
    last = history(db, asset.id)[-1]
    assert last.change_category == "business_metadata"
    assert last.previous_state_json["asset"]["data_owner_id"] == actor.id
    assert last.previous_state_json["context"]["data_owner_since"] is not None


def test_inactive_json_value_is_retained_without_a_definition_fanout(world, asset):
    db = world[0]
    definition = AssetAttributeType(
        asset_type_id=asset.asset_type_id,
        code="legacy_payload",
        name="Legacy payload",
        data_type="json",
        is_active=True,
    )
    db.add(definition)
    db.flush()
    db.add(
        AssetAttributeValue(
            asset_id=asset.id,
            asset_type_id=asset.asset_type_id,
            attribute_type_id=definition.id,
            data_type="json",
            position=0,
            value_json={"nested": None, "values": [False, 1]},
        )
    )
    db.commit()
    definition.is_active = False
    db.commit()
    assert history(db, asset.id) == []
    update_asset(asset.id, AssetUpdate(name="documented"), db, world[2])
    snapshot = history(db, asset.id)[0].previous_state_json
    assert snapshot["attributes"]["legacy_payload"] == {
        "nested": None,
        "values": [False, 1],
    }
    assert snapshot["attribute_definitions"]["legacy_payload"] == {
        "data_type": "json",
        "is_multi_value": False,
    }


@pytest.mark.parametrize("return_to_original", [False, True])
def test_multiple_flushes_record_only_net_transition(world, asset, return_to_original):
    db = world[0]
    stage_existing(db, asset)
    asset.name = "intermediate"
    db.flush()
    stage_existing(db, asset)
    asset.name = "original" if return_to_original else "final"
    db.flush()
    finalize_history_unit(db)
    db.commit()
    rows = history(db, asset.id)
    assert len(rows) == (0 if return_to_original else 1)
    if rows:
        assert rows[0].previous_state_json["asset"]["name"] == "original"
        assert rows[0].changed_fields_json["/asset/name"]["new"] == "final"


@pytest.mark.parametrize("release", [False, True])
def test_savepoint_preserves_parent_earliest_state(world, asset, release):
    db = world[0]
    stage_existing(db, asset)
    asset.name = "parent"
    db.flush()
    nested = db.begin_nested()
    stage_existing(db, asset)
    asset.name = "child"
    db.flush()
    if release:
        nested.commit()
    else:
        nested.rollback()
    assert history(db, asset.id) == []
    finalize_history_unit(db)
    db.commit()
    rows = history(db, asset.id)
    assert len(rows) == 1
    assert rows[0].previous_state_json["asset"]["name"] == "original"
    assert rows[0].changed_fields_json["/asset/name"]["new"] == (
        "child" if release else "parent"
    )


def test_child_only_rollback_and_session_reuse(world, asset):
    db = world[0]
    nested = db.begin_nested()
    stage_existing(db, asset)
    asset.name = "rolled back"
    db.flush()
    nested.rollback()
    finalize_history_unit(db)
    db.commit()
    assert history(db, asset.id) == []
    stage_existing(db, asset)
    asset.name = "next transaction"
    finalize_history_unit(db)
    db.commit()
    assert [row.revision_number for row in history(db, asset.id)] == [1]


def test_released_child_then_outer_rollback_has_no_durable_history(world, asset):
    db = world[0]
    nested = db.begin_nested()
    stage_existing(db, asset)
    asset.name = "released child"
    db.flush()
    nested.commit()
    finalize_history_unit(db)
    db.rollback()
    assert history(db, asset.id) == []
    assert db.get_one(Asset, asset.id).name == "original"


def test_creation_after_insert_flush_stays_excluded(world, asset):
    db = world[0]
    created = Asset(asset_type_id=asset.asset_type_id, name="initial")
    db.add(created)
    db.flush()
    stage_existing(db, created)
    created.name = "initialized"
    finalize_history_unit(db)
    db.commit()
    assert history(db, created.id) == []


def test_missing_finalization_and_late_semantic_writes_fail_closed(world, asset):
    db = world[0]
    stage_existing(db, asset)
    asset.name = "not finalized"
    with pytest.raises(HistoryCaptureError, match="not finalized"):
        db.commit()
    db.rollback()
    set_audit_actor(db, world[2])
    stage_existing(db, asset)
    asset.name = "sealed"
    finalize_history_unit(db)
    asset.name = "too late"
    with pytest.raises(HistoryCaptureError, match="no open history"):
        db.commit()
    db.rollback()
    assert history(db, asset.id) == []


def test_application_session_requires_explicit_capture(world, asset):
    db = world[0]
    db.info["asset_history_required"] = True
    asset.name = "unregistered writer"
    try:
        with pytest.raises(HistoryCaptureError, match="no open history"):
            db.flush()
        db.rollback()
    finally:
        db.info.pop("asset_history_required", None)
    assert history(db, asset.id) == []


def test_application_session_rejects_physical_deletion_without_history(world, asset):
    db = world[0]
    identifier = asset.id
    db.info["asset_history_required"] = True
    try:
        db.delete(asset)
        with pytest.raises(HistoryCaptureError, match="Physical Asset deletion"):
            db.flush()
        db.rollback()
    finally:
        db.info.pop("asset_history_required", None)
    assert db.get_one(Asset, identifier).name == "original"


@pytest.mark.parametrize(
    "mutation", ["asset_update", "asset_insert", "attribute_insert"]
)
def test_application_session_rejects_unregistered_bulk_mutation(world, asset, mutation):
    db = world[0]
    if mutation == "asset_update":
        statement = (
            update(Asset).where(Asset.id == asset.id).values(name="unregistered")
        )
    elif mutation == "asset_insert":
        statement = insert(Asset).values(
            asset_type_id=asset.asset_type_id, name="untracked creation"
        )
    else:
        statement = insert(AssetAttributeValue).values(asset_id=asset.id)
    db.info["asset_history_required"] = True
    try:
        with pytest.raises(HistoryCaptureError, match="Bulk Asset mutation"):
            db.execute(statement)
        db.rollback()
    finally:
        db.info.pop("asset_history_required", None)
    assert history(db, asset.id) == []


def test_failed_child_flush_and_released_grandchild_do_not_leak_preimages(world, asset):
    db = world[0]
    child = db.begin_nested()
    grandchild = db.begin_nested()
    stage_existing(db, asset)
    asset.name = "released grandchild"
    db.flush()
    grandchild.commit()
    child.rollback()
    failed = db.begin_nested()
    stage_existing(db, asset)
    asset.name = None
    with pytest.raises(IntegrityError):
        db.flush()
    failed.rollback()
    stage_existing(db, asset)
    asset.name = "accepted"
    finalize_history_unit(db)
    db.commit()
    rows = history(db, asset.id)
    assert len(rows) == 1
    assert rows[0].previous_state_json["asset"]["name"] == "original"
    assert rows[0].changed_fields_json["/asset/name"]["new"] == "accepted"


def test_rolled_back_creation_marker_cannot_hide_a_concurrently_adopted_asset(
    world, asset
):
    db, factory, actor, source, _domains = world
    child = db.begin_nested()
    attempted = Asset(
        asset_type_id=asset.asset_type_id, source_system_id=source.id, name="attempted"
    )
    db.add(attempted)
    db.flush()
    identifier = attempted.id
    child.rollback()
    with factory() as concurrent:
        set_audit_actor(concurrent, actor)
        concurrent.add(
            Asset(
                id=identifier,
                asset_type_id=asset.asset_type_id,
                source_system_id=source.id,
                name="concurrently created",
            )
        )
        concurrent.commit()
    adopted = db.get_one(Asset, identifier)
    stage_existing(db, adopted)
    adopted.name = "accepted edit"
    finalize_history_unit(db)
    db.commit()
    rows = history(db, identifier)
    assert len(rows) == 1
    assert rows[0].previous_state_json["asset"]["name"] == "concurrently created"


def test_two_writers_rebase_previous_state_and_allocate_sequential_revisions(
    world, asset
):
    db, factory, actor, _source, _domains = world
    identifier = asset.id
    first = lock_asset(db, identifier)
    stage_existing(db, first)
    first.name = "first committed state"
    db.flush()
    started = Queue()

    def edit():
        with factory() as second:
            set_audit_actor(second, actor)
            # Deliberately retain a stale identity-map object before the first transaction commits.
            second.get_one(Asset, identifier)
            started.put(second.scalar(text("SELECT pg_backend_pid()")))
            update_asset(
                identifier, AssetUpdate(name="second committed state"), second, actor
            )

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(edit)
        try:
            pid = started.get(timeout=5)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                waiting = db.scalar(
                    text("SELECT wait_event_type FROM pg_stat_activity WHERE pid=:pid"),
                    {"pid": pid},
                )
                if waiting == "Lock":
                    break
                if future.done():
                    future.result()
                    pytest.fail("A concurrent writer bypassed the held Asset fence")
                time.sleep(0.02)
            else:
                pytest.fail("Concurrent writer never reached the database lock")
            finalize_history_unit(db)
            db.commit()
            future.result(timeout=5)
        finally:
            db.rollback()
    rows = history(db, identifier)
    assert [row.revision_number for row in rows] == [1, 2]
    assert [row.previous_state_json["asset"]["name"] for row in rows] == [
        "original",
        "first committed state",
    ]


def test_stale_scan_fence_rolls_back_history_without_erasing_earlier_revisions(
    world, asset
):
    db, factory, actor, source, _domains = world
    update_asset(asset.id, AssetUpdate(name="accepted state"), db, actor)
    run = enqueue_source_sync(source, db)
    db.commit()
    lease = _claim(run.id, factory)
    with factory() as worker:
        bind_audit_context(worker, AuditContext.for_system("source-system-scanner"))
        fenced_run(worker, lease)
        current = lock_asset(worker, asset.id)
        stage_existing(worker, current)
        current.name = "unaccepted stale worker"
        finalize_history_unit(worker)
        assert len(history(worker, asset.id)) == 2
        # A former execution may already have flushed; the real commit fence must reject its entire unit.
        worker.info["scan_lease"] = replace(lease, generation=lease.generation - 1)
        with pytest.raises(LeaseLost):
            worker.commit()
        worker.rollback()
    db.expire_all()
    assert db.get_one(Asset, asset.id).name == "accepted state"
    assert [row.revision_number for row in history(db, asset.id)] == [1]


@pytest.mark.parametrize("operation", ["locked_read", "update", "business", "archive"])
def test_history_locking_preserves_excluded_asset_visibility(world, asset, operation):
    db, _factory, actor, _source, _domains = world
    identifier = asset.id
    stage_existing(db, asset)
    asset.scan_eligible = False
    finalize_history_unit(db)
    db.commit()
    with pytest.raises(HTTPException) as error:
        if operation == "locked_read":
            read_asset(identifier, db, lock=True)
        elif operation == "update":
            update_asset(identifier, AssetUpdate(name="not visible"), db, actor)
        elif operation == "business":
            update_asset_business_metadata(
                identifier,
                AssetBusinessMetadataUpdate(description="not visible"),
                db,
                actor,
            )
        else:
            archive_asset(identifier, db, actor)
    assert error.value.status_code == 404
    db.rollback()
    retained = db.get_one(
        Asset, identifier, execution_options={"include_excluded_assets": True}
    )
    assert retained.name == "original" and retained.status == "active"
    assert len(history(db, identifier)) == 1
