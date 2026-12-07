"""Real PostgreSQL evidence readers retain exact input across bounded restart/replay."""

import gzip
import hashlib
import json

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from scripts import unity_assurance as assurance


@pytest.fixture
def inventory(migration_catalogue, monkeypatch):
    # Miniature data lives only in a fixture-owned migrated schema, never the accepted catalogue.
    engine, _ = migration_catalogue
    with engine.begin() as db:
        db.execute(
            text(
                "CREATE TABLE assurance_item(id bigint PRIMARY KEY,source_system_id bigint NOT NULL,value text NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now())"
            )
        )
        db.execute(
            text(
                "INSERT INTO assurance_item SELECT n,CASE WHEN n<=5 THEN 13 ELSE 99 END,n::text,now(),now() FROM generate_series(1,3000)n"
            )
        )
    monkeypatch.setitem(
        assurance.SPECS,
        "items",
        assurance.Evidence("assurance_item", "t.value", "t.source_system_id=:source"),
    )
    return engine


def test_sparse_tail_and_resume_keep_exact_snapshot(inventory, tmp_path):
    # New target edits do not leak into a resumed proof; a new snapshot cannot adopt old receipts.
    with assurance.pinned_snapshot(inventory) as snapshot:
        first = assurance.capture_table(
            inventory,
            tmp_path,
            "items",
            snapshot,
            source=13,
            run=-1,
            epoch=-1,
            batch=100,
        )
        with inventory.begin() as db:
            db.execute(
                text("UPDATE assurance_item SET value='steward edit' WHERE id=1")
            )
        assert (
            assurance.capture_table(
                inventory,
                tmp_path,
                "items",
                snapshot,
                source=13,
                run=-1,
                epoch=-1,
                batch=100,
            )
            == first
        )
    assert first == {
        "rows": 5,
        "sha256": hashlib.sha256(b"1\n2\n3\n4\n5\n").hexdigest(),
    }
    assert len(list((tmp_path / "items").glob("*.json"))) == 32
    with (
        assurance.pinned_snapshot(inventory) as newer,
        pytest.raises(ValueError, match="input changed"),
    ):
        assurance.capture_table(
            inventory, tmp_path, "items", newer, source=13, run=-1, epoch=-1, batch=100
        )


def test_crash_between_chunk_and_receipt_replays_without_duplicates(
    inventory, tmp_path, monkeypatch
):
    # A lost acknowledgement reuses the same pinned input and does not skip the incomplete unit.
    write = assurance.write_once
    failed = False

    def interrupt(path, value):
        # Interrupt only the second data receipt, leaving an uncommitted chunk as real crash evidence.
        nonlocal failed
        if path.name == "00000001.json" and not failed:
            failed = True
            raise OSError("injected crash")
        write(path, value)

    monkeypatch.setattr(assurance, "write_once", interrupt)
    with assurance.pinned_snapshot(inventory) as snapshot:
        with pytest.raises(OSError, match="injected crash"):
            assurance.capture_table(
                inventory,
                tmp_path,
                "items",
                snapshot,
                source=99,
                run=-1,
                epoch=-1,
                batch=500,
            )
        result = assurance.capture_table(
            inventory,
            tmp_path,
            "items",
            snapshot,
            source=99,
            run=-1,
            epoch=-1,
            batch=500,
        )
    assert result["rows"] == 2995
    assert (
        result["sha256"]
        == hashlib.sha256(
            "".join(f"{n}\n" for n in range(6, 3001)).encode()
        ).hexdigest()
    )


def test_expired_keeper_and_corruption_fail_closed(inventory, tmp_path):
    # Prefix receipts alone never prove mutable target state after the exporting transaction is lost.
    with assurance.pinned_snapshot(inventory) as snapshot:
        assurance.capture_table(
            inventory, tmp_path, "items", snapshot, source=13, run=-1, epoch=-1
        )
    with pytest.raises(DBAPIError):
        assurance.capture_table(
            inventory, tmp_path, "items", snapshot, source=13, run=-1, epoch=-1
        )
    with assurance.pinned_snapshot(inventory) as current:
        target = tmp_path / "new"
        assurance.capture_table(
            inventory, target, "items", current, source=13, run=-1, epoch=-1
        )
        with gzip.open(target / "items/00000000.jsonl.gz", "wt") as stream:
            stream.write("changed\n")
        with pytest.raises(ValueError, match="chunk changed"):
            assurance.capture_table(
                inventory, target, "items", current, source=13, run=-1, epoch=-1
            )


def test_plan_selects_candidate_window_before_filter(inventory):
    # Empty source tails cannot turn LIMIT into an unbounded negative-result search.
    with inventory.connect() as db:
        plan = db.scalar(
            text(
                "EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) "
                + assurance.sql_for(assurance.SPECS["items"])
            ),
            {"cursor": 5, "source": 13, "limit": 100},
        )
    nodes = []

    def visit(node):
        # Inspect actual plan node rows, rather than treating an index name as a boundedness proof.
        nodes.append(node)
        for child in node.get("Plans", []):
            visit(child)

    visit(plan[0]["Plan"])
    assert any(
        node["Node Type"] == "Limit" and node["Actual Rows"] <= 100 for node in nodes
    )
    assert plan[0]["Plan"]["Actual Rows"] == 0
    assert json.dumps(plan)
