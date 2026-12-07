"""Leaf write batching keeps Mapping ownership, receipt recovery and inventory identity intact."""

from copy import deepcopy

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.source_systems.model import SourceSystemSyncRun
from tests.unity_catalog.test_inventory_reconciliation import (
    catalogue as catalogue,
)
from tests.unity_catalog.test_inventory_reconciliation import (
    controlled_provider,
    scan,
    snapshot,
)
from tests.unity_catalog.test_inventory_reconciliation import (
    world as world,
)


@pytest.mark.parametrize("mode", ["rest", "native_serial", "native_concurrent"])
@pytest.mark.parametrize("defer", [False, True])
def test_column_batch_mapping_and_replay(world, monkeypatch, mode, defer):
    # Many typed columns expose accidental per-Asset policy reloads while retaining real PostgreSQL hooks.
    state = controlled_provider(monkeypatch)
    monkeypatch.setenv(
        "UNITY_STAGING_DEFER_COLUMN_WRITES", "true" if defer else "false"
    )
    monkeypatch.setenv(
        "UNITY_STAGING_CONCURRENT_CATALOGS",
        "true" if mode == "native_concurrent" else "false",
    )
    if mode != "rest":
        world.source.source_type = "databricks_unity_catalog"
        world.db.commit()
    for row in state["rows"]:
        row["columns"] = [
            {
                **deepcopy(row["columns"][0]),
                "name": f"column_{i}",
                "column_id": f"C{i}",
                "position": i,
            }
            for i in range(40)
        ]
    active = [False]
    policy_reads = []

    def before_flush(db, *_):
        # Observe only the Asset assignment hook inside the bounded Unity application unit.
        active[0] = db.info.get("unity_application") is not None

    def after_flush(*_):
        # Other queue and authority reads remain deliberately outside this cost assertion.
        active[0] = False

    def statement(_connection, _cursor, sql, *_):
        # Mapping must still be evaluated, but its immutable policy should not be reloaded for every Asset.
        if (
            active[0]
            and "source_scan_policy" in sql
            and sql.lstrip().startswith("SELECT")
        ):
            policy_reads.append(sql)

    engine = world.db.get_bind()
    event.listen(Session, "before_flush", before_flush, insert=True)
    event.listen(Session, "after_flush", after_flush)
    event.listen(engine, "before_cursor_execute", statement)
    try:
        first = scan(world)
        before = snapshot(world)
        second = scan(world)
        after = snapshot(world)
        assert len(before["assets"]) == 168
        assert (
            world.db.get_one(SourceSystemSyncRun, first["run_id"]).domain_changes == 0
        )
        assert first["marked_missing"] == second["marked_missing"] == 0
        assert after == before
        assert len(policy_reads) < 10
    finally:
        event.remove(Session, "before_flush", before_flush)
        event.remove(Session, "after_flush", after_flush)
        event.remove(engine, "before_cursor_execute", statement)


@pytest.mark.parametrize("mode", ["rest", "native_serial", "native_concurrent"])
def test_reserved_column_rollback_preserves_committed_inventory(
    world, monkeypatch, mode
):
    # A failed receipt after column INSERT must leave existing Assets and their typed values untouched.
    from app.unity_catalog.sync.application import UnityApplication

    state = controlled_provider(monkeypatch)
    state["rows"] = state["rows"][:1]
    monkeypatch.setenv("UNITY_STAGING_DEFER_COLUMN_WRITES", "true")
    monkeypatch.setenv(
        "UNITY_STAGING_CONCURRENT_CATALOGS",
        "true" if mode == "native_concurrent" else "false",
    )
    if mode != "rest":
        world.source.source_type = "databricks_unity_catalog"
        world.db.commit()
    scan(world)
    before = snapshot(world)
    state["rows"][0]["columns"].append(
        {
            **deepcopy(state["rows"][0]["columns"][0]),
            "name": "added",
            "column_id": "new",
            "position": 2,
        }
    )
    original = UnityApplication.flush_column_creations
    failed = [False]

    def interrupted(self, db):
        # Inject failure after the real INSERT and before the inventory/attribute receipt can commit.
        pending = bool(self.pending_inventory)
        original(self, db)
        if pending and not failed[0]:
            failed[0] = True
            raise RuntimeError("Controlled interruption after leaf insertion")

    monkeypatch.setattr(UnityApplication, "flush_column_creations", interrupted)
    with pytest.raises(AssertionError, match="sync_failed"):
        scan(world)
    assert failed[0]
    assert snapshot(world) == before
    scan(world)
    after = snapshot(world)
    assert len(after["assets"]) == len(before["assets"]) + 1
    assert all(
        after["assets"][name]["id"] == row["id"]
        for name, row in before["assets"].items()
    )
    scan(world)
    assert snapshot(world) == after
