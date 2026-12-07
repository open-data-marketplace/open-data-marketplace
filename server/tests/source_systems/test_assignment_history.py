"""Assignment writers retain complete provenance within their actual transaction."""

import json
import tracemalloc
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from threading import Event
from time import monotonic, sleep
from weakref import ref

import pytest
from fastapi import HTTPException
from sqlalchemy import event, func, select, text

from app.assets import history_service
from app.assets.history_model import AssetHistory
from app.assets.model import Asset, AssetAttributeType, AssetAttributeValue, AssetType
from app.source_systems import (
    filter_group_service,
    scan_service,
    service,
    setup_service,
)
from app.source_systems.filter_group_model import FilterGroup
from app.source_systems.filter_group_schemas import (
    GroupDraftInput,
    GroupMembersInput,
    GroupUpdate,
)
from app.source_systems.scan_model import ScanDomainRule
from app.source_systems.scan_router import assign_asset
from app.source_systems.scan_schemas import (
    AssetAssignmentInput,
    DomainRuleInput,
    PolicyInput,
)
from app.source_systems.schemas import SourceSystemUpdate
from app.source_systems.setup_service import SourceSetupSave
from app.users.model import User
from tests.source_systems.test_filter_groups_mysql import catalog_asset
from tests.source_systems.test_filter_groups_mysql import delegation as delegation
from tests.source_systems.test_filter_groups_mysql import publish as publish_group
from tests.source_systems.test_scan_policy_mysql import apply, draft, scan
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def _assets(db, source_id):
    # Assertions include retained, scan-excluded Assets rather than only catalogue-visible rows.
    return list(
        db.scalars(
            select(Asset)
            .where(Asset.source_system_id == source_id)
            .order_by(Asset.id)
            .execution_options(include_excluded_assets=True, populate_existing=True)
        )
    )


def _history(db, asset_id):
    # Revision order proves each accepted transition preserves its immediate predecessor.
    return list(
        db.scalars(
            select(AssetHistory)
            .where(AssetHistory.asset_id == asset_id)
            .order_by(AssetHistory.revision_number)
        )
    )


def test_direct_assignment_provenance_and_resolution_only_noop(world):
    # Explicit ownership of the same effective domain is meaningful; reevaluation time is not.
    assert scan(world).status == "succeeded"
    db, _, admin, source, domains = world
    asset = _assets(db, source.id)[-1]
    before = len(_history(db, asset.id))
    data = AssetAssignmentInput(mode="domain", domain_id=domains[0].id)
    assign_asset(source.id, asset.id, data, db, admin)
    rows = _history(db, asset.id)
    assert len(rows) == before + 1
    row = rows[-1]
    assert row.change_category == "assignment"
    assert row.change_source == "user" and row.user_id == admin.id
    assert row.previous_state_json["asset"]["data_domain_id"] is None
    assert row.previous_state_json["asset"]["effective_data_domain_id"] == domains[0].id
    assert "/asset/assignment_mode" in row.changed_fields_json
    resolved_at = asset.assignment_resolved_at
    assign_asset(source.id, asset.id, data, db, admin)
    assert asset.assignment_resolved_at >= resolved_at
    assert len(_history(db, asset.id)) == before + 1


def test_policy_and_rule_id_changes_with_unchanged_effective_domain(world):
    # Publishing equivalent rules must not erase the policy/rule identities responsible for an assignment.
    assert scan(world).status == "succeeded"
    db, _, _, source, domains = world
    asset = _assets(db, source.id)[-1]
    before = len(_history(db, asset.id))
    settings = PolicyInput(
        domain_rules=[
            DomainRuleInput(
                name="Finance",
                kind="database",
                pattern="finance",
                action="domain",
                domain_id=domains[0].id,
            )
        ]
    )
    first = apply(world, draft(world, settings))
    db.refresh(asset)
    first_rule = asset.assignment_rule_id
    second = apply(world, draft(world, settings))
    rows = _history(db, asset.id)
    assert len(rows) == before + 2
    assert second.id != first.id
    assert rows[-1].previous_state_json["asset"]["assignment_policy_id"] == first.id
    assert rows[-1].previous_state_json["asset"]["assignment_rule_id"] == first_rule
    assert "/asset/assignment_policy_id" in rows[-1].changed_fields_json
    assert "/asset/assignment_rule_id" in rows[-1].changed_fields_json
    assert "/asset/effective_data_domain_id" not in rows[-1].changed_fields_json


def test_group_policy_and_scope_revocation_retain_provenance(delegation):
    # Equivalent delegated policy versions still change provenance; revoking a scope removes delegation.
    db, _, admin, source, domains, team, _, _, group_id, container = delegation
    first = publish_group(delegation)
    asset = catalog_asset(delegation)
    filter_group_service.reconcile(db, source)
    db.commit()
    before = len(_history(db, asset.id))
    second = filter_group_service.save_policy(
        db, team, source.id, group_id, GroupDraftInput(settings=PolicyInput())
    )
    review = filter_group_service.preview(db, team, source.id, group_id, second.id)
    filter_group_service.publish(db, team, source.id, group_id, second.id, review.token)
    row = _history(db, asset.id)[-1]
    assert len(_history(db, asset.id)) == before + 1
    assert row.previous_state_json["asset"]["mapping_group_policy_id"] == first.id
    assert "/asset/mapping_group_policy_id" in row.changed_fields_json
    assert "/asset/effective_data_domain_id" not in row.changed_fields_json
    # A mapping-removal draft is allowed and changes no retained Assets before publication.
    actual_world = (db, delegation[1], admin, source, domains)
    draft(actual_world, PolicyInput())
    assert len(_history(db, asset.id)) == before + 1
    group = db.get_one(FilterGroup, group_id)
    filter_group_service.delete_group(db, admin, source.id, group.id, group.revision)
    assert (
        "/asset/mapping_group_policy_id"
        in _history(db, asset.id)[-1].changed_fields_json
    )
    after_retirement = len(_history(db, asset.id))
    apply(actual_world, draft(actual_world, PolicyInput()))
    assert len(_history(db, asset.id)) == after_retirement + 1
    row = _history(db, asset.id)[-1]
    assert "/asset/scan_eligible" in row.changed_fields_json
    assert "/asset/mapping_group_policy_id" not in row.changed_fields_json
    assert "/asset/effective_data_domain_id" not in row.changed_fields_json


@pytest.mark.parametrize("operation", ["disable_group", "revoke_member"])
def test_group_lifecycle_and_membership_have_distinct_history_effects(
    delegation, operation
):
    # Editor permissions do not change Asset assignments; suspending an overlay changes its provenance.
    db, _, admin, source, _, _, _, _, group_id, _ = delegation
    publish_group(delegation)
    asset = catalog_asset(delegation)
    filter_group_service.reconcile(db, source)
    db.commit()
    before = len(_history(db, asset.id))
    group = db.get_one(FilterGroup, group_id)
    if operation == "disable_group":
        filter_group_service.manage_group(
            db,
            admin,
            source.id,
            GroupUpdate(
                name=group.name,
                domain_id=group.domain_id,
                active=False,
                revision=group.revision,
            ),
            group_id,
        )
    else:
        filter_group_service.set_members(
            db,
            admin,
            source.id,
            group_id,
            GroupMembersInput(revision=group.revision, user_ids=[]),
        )
    assert len(_history(db, asset.id)) == before + (
        1 if operation == "disable_group" else 0
    )


def test_source_defaults_use_disjoint_bounded_windows_without_extra_commits(
    world, monkeypatch
):
    # A source transition exceeds one window and includes retained, excluded Assets atomically.
    assert scan(world).status == "succeeded"
    db, _, admin, source, domains = world
    template = _assets(db, source.id)[-1]
    db.add_all(
        Asset(
            asset_type_id=template.asset_type_id,
            source_system_id=source.id,
            name=f"window_{index}",
            external_qualified_name=f"mysql://{source.code}/finance/window_{index}",
            assignment_mode="inherited",
            assignment_origin="source_default",
            resolved_domain_kind="domain",
            effective_data_domain_id=domains[0].id,
            scan_eligible=False,
        )
        for index in range(501)
    )
    db.commit()
    identifiers = [asset.id for asset in _assets(db, source.id)]
    before = {identifier: len(_history(db, identifier)) for identifier in identifiers}
    windows = []
    commits = []
    original = service.stage_existing_many

    def capture(session, assets, **kwargs):
        # Observe real capture rather than replacing persistence or history comparison.
        windows.append([asset.id for asset in assets])
        return original(session, assets, **kwargs)

    monkeypatch.setattr(service, "stage_existing_many", capture)
    event.listen(db, "after_commit", lambda session: commits.append(True))
    service.update_source_system(
        source.id, SourceSystemUpdate(data_domain_id=domains[1].id), db, admin
    )
    assert [identifier for window in windows for identifier in window] == identifiers
    assert len(windows) == 2 and max(map(len, windows)) <= 500
    assert len(commits) == 1
    for asset in _assets(db, source.id):
        rows = _history(db, asset.id)
        assert len(rows) == before[asset.id] + 1
        assert (
            rows[-1].previous_state_json["asset"]["effective_data_domain_id"]
            == domains[0].id
        )
        assert asset.effective_data_domain_id == domains[1].id


def test_policy_provenance_windows_bound_history_buffers_and_queries(
    world, monkeypatch
):
    # Repeated real publications cross multiple full windows without retaining earlier normalized documents.
    db, factory, admin, source, domains = world
    population, window_limit = 1001, 500
    kind = db.scalars(select(AssetType).where(AssetType.code == "table")).one()
    definition = AssetAttributeType(
        asset_type_id=kind.id,
        code=f"assignment_evidence_{source.id}",
        name="Retained assignment evidence",
        data_type="json",
    )
    db.add(definition)
    db.flush()
    excluded_body = "SELECT synthetic_source_definition " + "x" * 8192
    assets = [
        Asset(
            asset_type_id=kind.id,
            source_system_id=source.id,
            name=f"history_window_{index:04}",
            display_name=f"Window evidence {index}",
            description=f"Business meaning {index}\r\n"
            + "retained " * (index % 13 + 8),
            external_qualified_name=(
                f"mysql://{source.code}/finance/history_window_{index:04}"
            ),
            assignment_mode="inherited",
            assignment_origin="source_default",
            resolved_domain_kind="domain",
            effective_data_domain_id=domains[0].id,
            metadata_json={
                "data_type": "decimal(18,2)",
                "nullable": False,
                "view_definition": excluded_body,
            },
        )
        for index in range(population)
    ]
    db.add_all(assets)
    db.flush()
    db.add_all(
        AssetAttributeValue(
            asset_id=asset.id,
            asset_type_id=kind.id,
            attribute_type_id=definition.id,
            data_type="json",
            position=0,
            value_json={"path": ["finance", index], "approved": True},
        )
        for index, asset in enumerate(assets)
    )
    db.commit()
    definition.is_active = False
    db.commit()
    identifiers = [asset.id for asset in assets]
    index_by_id = {identifier: index for index, identifier in enumerate(identifiers)}
    del assets
    assert (
        db.scalar(
            select(func.count(AssetHistory.id)).where(
                AssetHistory.asset_id.in_(identifiers)
            )
        )
        == 0
    )
    assert "asset_history_coordinator" not in db.info
    settings = PolicyInput(
        domain_rules=[
            DomainRuleInput(
                name="Equivalent Finance provenance",
                kind="database",
                pattern="finance",
                action="domain",
                domain_id=domains[0].id,
            )
        ]
    )
    measurements = []
    previous_policy_id = previous_rule_id = None
    original_snapshot = history_service.build_snapshot
    original_capture = scan_service.stage_existing_many
    original_finalize = scan_service.finalize_history_unit

    def measure_publication(record, review, revision):
        # Isolate callbacks for each owner so instrumentation cannot leak into a later Session transaction.
        windows, staged_bytes, released_bytes, revision_sizes = [], [], [], []
        snapshot_sizes, snapshot_refs, coordinator_refs = [], [], []
        frontier_sizes, sealed_sizes, retained_history_rows = [], [], []
        counters: Counter[str] = Counter()
        phase: str | None = None
        live_bytes = live_count = peak_live_bytes = peak_live_count = 0

        def pending_bytes(session):
            # Only canonical preimages count as retained history buffers, not ordinary preview/ORM allocations.
            coordinator = session.info.get("asset_history_coordinator")
            return (
                sum(
                    len(entry.before.document_json.encode("utf-8"))
                    for frame in coordinator.frames.values()
                    for entry in frame.entries.values()
                )
                if coordinator is not None
                else 0
            )

        def snapshot(*args, **kwargs):
            # Weak references and integer byte counts observe lifetime without keeping any full document alive.
            nonlocal live_bytes, live_count, peak_live_bytes, peak_live_count
            state = original_snapshot(*args, **kwargs)
            size = len(state.document_json.encode("utf-8"))
            snapshot_sizes.append(size)
            live_bytes += size
            live_count += 1
            peak_live_bytes = max(peak_live_bytes, live_bytes)
            peak_live_count = max(peak_live_count, live_count)

            def released(_reference):
                # Releasing each window must release both its preimages and temporary after-state snapshots.
                nonlocal live_bytes, live_count
                live_bytes -= size
                live_count -= 1

            snapshot_refs.append(ref(state, released))
            return state

        def capture(session, candidates, **kwargs):
            # A new window cannot inherit full documents, per-Asset seals or pending candidates from an earlier one.
            nonlocal phase
            assert pending_bytes(session) == live_count == 0
            windows.append([asset.id for asset in candidates])
            phase = "capture"
            try:
                original_capture(session, candidates, **kwargs)
            finally:
                phase = None
            coordinator = session.info["asset_history_coordinator"]
            coordinator_refs.append(ref(coordinator))
            staged_bytes.append(pending_bytes(session))
            assert sum(
                len(frame.entries) for frame in coordinator.frames.values()
            ) == len(candidates)
            assert all(
                not isinstance(value, (dict, list))
                for frame in coordinator.frames.values()
                for entry in frame.entries.values()
                for value in vars(entry.before).values()
            )

        def finalize(session, **kwargs):
            # Inspect each real owner's completed window after history has settled and discarded its buffers.
            nonlocal phase
            phase = "finalize"
            try:
                original_finalize(session, **kwargs)
            finally:
                phase = None
            assert pending_bytes(session) == live_bytes == live_count == 0
            if kwargs.get("asset_ids") is not None:
                coordinator = session.info["asset_history_coordinator"]
                released_bytes.append(pending_bytes(session))
                frontier_sizes.append(len(coordinator.frontiers))
                sealed_sizes.append(len(coordinator.sealed))
                retained_history_rows.append(
                    sum(
                        isinstance(row, AssetHistory)
                        for row in session.identity_map.values()
                    )
                )
                assert coordinator.frontiers == {source.id: kwargs["asset_ids"][-1]}

        def statement(_connection, _cursor, sql, parameters, _context, _executemany):
            # Scope history SQL to capture/finalize so preview, authority and audit queries remain distinguishable.
            operation = sql.lstrip().split(None, 1)[0].upper()
            counters["owner_sql_executions"] += 1
            if operation == "SELECT":
                counters["owner_select_executions"] += 1
            if phase is None:
                return
            counters["history_sql_executions"] += 1
            if operation == "SELECT":
                counters["history_select_executions"] += 1
                counters[f"{phase}_select_executions"] += 1
            if "unnest(" in sql.lower():
                counters["revision_select_executions"] += 1
                revision_sizes.append(len(parameters["asset_ids"]))
            if sql.lstrip().lower().startswith("insert into asset_history "):
                counters["history_insert_executions"] += 1

        def committed(session):
            # Streaming finalization must still preserve the publication owner's single atomic commit.
            counters["owner_commits"] += 1

        with monkeypatch.context() as scoped:
            scoped.setattr(history_service, "build_snapshot", snapshot)
            scoped.setattr(scan_service, "stage_existing_many", capture)
            scoped.setattr(scan_service, "finalize_history_unit", finalize)
            event.listen(factory.kw["bind"], "before_cursor_execute", statement)
            event.listen(db, "after_commit", committed)
            tracemalloc.start()
            try:
                scan_service.publish(
                    db, admin, source.id, record.id, review.token, False
                )
                _current, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
                event.remove(factory.kw["bind"], "before_cursor_execute", statement)
                event.remove(db, "after_commit", committed)

        assert [
            identifier for window in windows for identifier in window
        ] == identifiers
        assert [len(window) for window in windows] == [window_limit, window_limit, 1]
        assert revision_sizes == [len(window) for window in windows]
        assert counters["owner_commits"] == 1
        assert counters["capture_select_executions"] <= len(windows)
        assert counters["finalize_select_executions"] <= 3 * len(windows)
        assert counters["revision_select_executions"] == len(windows)
        assert counters["history_select_executions"] <= 4 * len(windows)
        assert 0 < counters["history_insert_executions"] <= len(windows)
        assert counters["history_sql_executions"] <= 5 * len(windows)
        assert len(snapshot_sizes) == population * 2
        assert max(staged_bytes) <= window_limit * max(snapshot_sizes)
        assert peak_live_count <= window_limit + 2
        assert peak_live_bytes <= max(staged_bytes) + 2 * max(snapshot_sizes)
        assert (
            released_bytes
            == sealed_sizes
            == retained_history_rows
            == [0] * len(windows)
        )
        assert frontier_sizes == [1] * len(windows)
        assert "asset_history_coordinator" not in db.info
        assert all(
            reference() is None for reference in snapshot_refs + coordinator_refs
        )
        ordered = sorted(snapshot_sizes)
        return {
            "revision": revision,
            "window_sizes": [len(window) for window in windows],
            **counters,
            "revision_query_candidate_counts": revision_sizes,
            "snapshot_serializations": len(snapshot_sizes),
            "snapshot_bytes_p50": median(snapshot_sizes),
            "snapshot_bytes_p95": ordered[(len(ordered) * 95 + 99) // 100 - 1],
            "snapshot_bytes_max": max(snapshot_sizes),
            "normalized_document_buffer_bytes_by_window": staged_bytes,
            "normalized_document_buffer_peak_bytes": max(staged_bytes),
            "normalized_document_buffer_bytes_after_windows": released_bytes,
            "live_snapshot_peak_bytes": peak_live_bytes,
            "live_snapshot_peak_count": peak_live_count,
            "source_frontier_counts": frontier_sizes,
            "per_asset_seal_counts": sealed_sizes,
            "retained_history_orm_rows_after_windows": retained_history_rows,
            "coordinator_released_at_owner_end": True,
            "snapshots_released_at_owner_end": True,
            "normalized_document_buffer_bytes_at_owner_end": pending_bytes(db),
            "live_snapshot_bytes_at_owner_end": live_bytes,
            "tracemalloc_peak_bytes": peak,
        }

    for revision in (1, 2):
        # Equivalent policies change provenance, not effective domains; the same Session owns both commits.
        assert "asset_history_coordinator" not in db.info
        record = draft(world, settings)
        review = scan_service.preview(
            db, source, scan_service.get_policy(db, source.id, record.id)
        )
        measurement = measure_publication(record, review, revision)
        current_rule_id = db.scalars(
            select(ScanDomainRule.id).where(ScanDomainRule.policy_id == record.id)
        ).one()
        # Stream persisted evidence independently: the instrumentation retains metrics, never reference snapshots.
        seen = 0
        for row in db.scalars(
            select(AssetHistory)
            .where(
                AssetHistory.asset_id.in_(identifiers),
                AssetHistory.revision_number == revision,
            )
            .order_by(AssetHistory.asset_id)
            .execution_options(yield_per=window_limit)
        ):
            index = index_by_id[row.asset_id]
            state = row.previous_state_json
            asset_state = state["asset"]
            assert asset_state["name"] == f"history_window_{index:04}"
            assert asset_state["display_name"] == f"Window evidence {index}"
            assert (
                asset_state["description"]
                == (
                    f"Business meaning {index}\n" + "retained " * (index % 13 + 8)
                ).strip()
            )
            assert asset_state["source_system_id"] == source.id
            assert asset_state["effective_data_domain_id"] == domains[0].id
            assert asset_state["assignment_policy_id"] == previous_policy_id
            assert asset_state["assignment_rule_id"] == previous_rule_id
            assert asset_state["metadata_json"] == {
                "data_type": "decimal(18,2)",
                "nullable": False,
            }
            assert state["attributes"] == {
                definition.code: {"path": ["finance", index], "approved": True}
            }
            assert state["attribute_definitions"] == {
                definition.code: {"data_type": "json", "is_multi_value": False}
            }
            expected_changes = {
                "/asset/assignment_policy_id",
                "/asset/assignment_rule_id",
            }
            if revision == 1:
                expected_changes.add("/asset/assignment_origin")
            assert set(row.changed_fields_json) == expected_changes
            assert (
                row.changed_fields_json["/asset/assignment_policy_id"]["new"]
                == record.id
            )
            assert (
                row.changed_fields_json["/asset/assignment_rule_id"]["new"]
                == current_rule_id
            )
            assert row.change_category == "assignment"
            assert row.change_source == "user" and row.user_id == admin.id
            seen += 1
        assert seen == population
        previous_policy_id = record.id
        previous_rule_id = current_rule_id
        measurement["verified_semantic_history_rows"] = seen
        measurements.append(measurement)
        del row, state, asset_state
        assert "asset_history_coordinator" not in db.info

    assert db.scalar(
        select(func.count(AssetHistory.id)).where(
            AssetHistory.asset_id.in_(identifiers)
        )
    ) == population * len(measurements)
    output = (
        Path(__file__).resolve().parents[3] / "test-results" / "asset-history-phase2"
    )
    output.mkdir(parents=True, exist_ok=True)
    (output / "assignment-provenance-windows.json").write_text(
        json.dumps(
            {
                "owner": "scan_service.publish",
                "source_population": population,
                "default_window_limit": window_limit,
                "same_session_reused": True,
                "coordinator_released_on_session_reuse": True,
                "equivalent_effective_domain": domains[0].id,
                "transitions": measurements,
                "measurement_scope": (
                    "Real publication owners; normalized UTF-8 snapshot bytes exclude "
                    "ordinary preview/ORM buffers. tracemalloc includes the entire "
                    "publication's Python allocations, without a runtime/peak threshold."
                ),
            },
            indent=2,
        )
        + "\n"
    )


def test_setup_defers_asset_writes_until_all_composed_settings_succeed(
    world, monkeypatch
):
    # Late setup validation cannot leave an early finalized default-domain transition behind.
    assert scan(world).status == "succeeded"
    db, _, admin, source, domains = world
    asset = _assets(db, source.id)[-1]
    before = len(_history(db, asset.id))
    calls = []

    def invalid_lineage(session, configured_source, settings):
        # The Source update participates, but the root has not begun its final Asset windows.
        assert configured_source.data_domain_id == domains[1].id
        assert asset.effective_data_domain_id == domains[0].id
        assert len(_history(session, asset.id)) == before
        calls.append(True)
        raise HTTPException(422, "Invalid lineage settings")

    monkeypatch.setattr(setup_service, "configure_lineage", invalid_lineage)
    data = SourceSetupSave.model_validate(
        {
            "source": {"data_domain_id": domains[1].id},
            "lineage": {"import_lineage": False},
        }
    )
    with pytest.raises(HTTPException, match="Invalid lineage settings"):
        setup_service.save_setup(source.id, data, db, admin)
    assert calls == [True]
    db.refresh(source)
    db.refresh(asset)
    assert source.data_domain_id == domains[0].id
    assert asset.effective_data_domain_id == domains[0].id
    assert len(_history(db, asset.id)) == before
    setup_service.save_setup(
        source.id,
        SourceSetupSave(source=SourceSystemUpdate(data_domain_id=domains[1].id)),
        db,
        admin,
    )
    assert len(_history(db, asset.id)) == before + 1


def test_source_only_edit_has_no_asset_history_queries(world):
    # Source prose changes are not Asset transitions and must not load or allocate Asset snapshots.
    db, _, admin, source, _ = world
    statements = []

    def observe(connection, cursor, statement, parameters, context, executemany):
        # Statement inspection measures history overhead without hiding real SQL.
        if "asset_history" in statement.lower():
            statements.append(statement)

    event.listen(db.get_bind(), "before_cursor_execute", observe)
    try:
        service.update_source_system(
            source.id, SourceSystemUpdate(description="Source prose"), db, admin
        )
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", observe)
    assert statements == []


def test_concurrent_default_and_direct_assignment_refresh_locked_preimage(
    world, monkeypatch
):
    # A stale identity-map row must refresh after waiting behind a source-wide assignment writer.
    assert scan(world).status == "succeeded"
    db, factory, admin, source, domains = world
    asset = _assets(db, source.id)[-1]
    asset_id, source_id, admin_id = asset.id, source.id, admin.id
    old_domain, new_domain = domains[0].id, domains[1].id
    before = len(_history(db, asset_id))
    db.rollback()
    captured, release, loaded = Event(), Event(), Event()
    assignment_pid = []
    original = service.stage_existing_many

    def pause_capture(session, assets, **kwargs):
        # Hold authoritative source/Asset locks long enough to prove the second session waits.
        result = original(session, assets, **kwargs)
        captured.set()
        assert release.wait(10)
        return result

    def update_default():
        # Each worker owns a real PostgreSQL transaction and authenticated actor.
        assert loaded.wait(10)
        with factory() as session:
            actor = session.get_one(User, admin_id)
            service.update_source_system(
                source_id,
                SourceSystemUpdate(data_domain_id=new_domain),
                session,
                actor,
            )

    def update_assignment():
        # Preload the old row before the competing writer commits, reproducing stale cached state.
        with factory() as session:
            stale = session.get_one(Asset, asset_id)
            actor = session.get_one(User, admin_id)
            assignment_pid.append(session.scalar(text("select pg_backend_pid()")))
            loaded.set()
            assert captured.wait(10)
            assign_asset(
                source_id,
                stale.id,
                AssetAssignmentInput(mode="domain", domain_id=old_domain),
                session,
                actor,
            )

    monkeypatch.setattr(service, "stage_existing_many", pause_capture)
    with ThreadPoolExecutor(max_workers=2) as workers:
        default = workers.submit(update_default)
        explicit = workers.submit(update_assignment)
        try:
            assert captured.wait(10)
            deadline = monotonic() + 5
            with factory() as observer:
                while monotonic() < deadline:
                    if observer.scalar(
                        text("select cardinality(pg_blocking_pids(:pid)) > 0"),
                        {"pid": assignment_pid[0]},
                    ):
                        break
                    sleep(0.01)
                else:
                    pytest.fail("The assignment did not wait for the Source lock")
        finally:
            release.set()
        default.result(timeout=10)
        explicit.result(timeout=10)
    rows = _history(db, asset_id)
    assert len(rows) == before + 2
    assert (
        rows[-2].previous_state_json["asset"]["effective_data_domain_id"] == old_domain
    )
    assert (
        rows[-1].previous_state_json["asset"]["effective_data_domain_id"] == new_domain
    )
    db.refresh(asset)
    assert asset.assignment_mode == "explicit"
    assert asset.effective_data_domain_id == old_domain
