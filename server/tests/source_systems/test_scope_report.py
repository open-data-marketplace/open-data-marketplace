"""Operation reports preserve hierarchy, committed counts, authorization and historical unknowns."""

import csv
import io
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.progress_model import ScanScopeDisplay
from app.source_systems.scan_history import ensure_scan_operation
from app.source_systems.scan_history_model import ScanScopeHistory
from app.source_systems.scope_report import ScopeReport
from app.users.model import User
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.fixture
def report(world):
    # Direct namespace counters deliberately differ from their complete subtree totals.
    db, _, admin, source, _ = world
    run = SourceSystemSyncRun(
        source_system_id=source.id,
        trigger_type="manual",
        status="succeeded",
        inventory_complete=False,
    )
    db.add(run)
    db.flush()
    operation = ensure_scan_operation(db, run)
    start = datetime(2026, 12, 1, 10)
    root = f"postgresql://{source.code}/bank"
    for locator, parent, kind, name, counts, missing in (
        (root, None, "database", "Bank", (1, 1, 0, 0), None),
        (root + "/public", root, "schema", "public", (12, 2, 3, 7), None),
        (root + "/finance", root, "schema", "finance", (8, 0, 0, 8), 1),
    ):
        db.add(
            ScanScopeHistory(
                run_id=run.id,
                scope_id=locator,
                parent_scope_id=parent,
                kind=kind,
                name=name,
                status="completed",
                started_at=start,
                completed_at=start + timedelta(seconds=10),
                observed=counts[0],
                created=counts[1],
                updated=counts[2],
                unchanged=counts[3],
                marked_missing=missing,
                missing_detection="withheld" if missing is None else "partial",
                missing_reason="incomplete_or_limited_coverage",
                diagnostics={"visibility_unverified": 1} if name == "public" else {},
                milestones={
                    "first_recorded": start.isoformat(),
                    "last_saved": (start + timedelta(seconds=8)).isoformat(),
                },
            )
        )
    db.commit()
    return db, admin, source, operation, run, root


def test_hierarchy_rollups_search_changes_and_csv_use_direct_counts(report):
    # Parents include direct Assets plus child outcomes, but CSV rows are additive direct counts.
    db, admin, source, operation, _, root = report
    page = ScopeReport(db, source.id, operation.id, admin).page()
    assert page.total == 1 and page.items[0].children_count == 2
    parent = page.items[0]
    assert parent.counts.observed == 21 and parent.direct_counts.observed == 1
    assert parent.counts.marked_missing == 1 and parent.missing_partial
    assert parent.duration_seconds == 10
    filtered = ScopeReport(db, source.id, operation.id, admin, search="PUBLIC")
    assert filtered.page().total == 1
    children = filtered.page(parent_scope_id=root)
    assert children.total == 1 and children.items[0].name == "public"
    assert children.items[0].counts.marked_missing is None
    assert children.items[0].information == "Full coverage not verified"
    assert "observed count is valid" in (children.items[0].explanation or "")
    assert "Previously known assets were kept" in (children.items[0].explanation or "")
    assert [phase.key for phase in children.items[0].milestones] == [
        "first_recorded",
        "last_saved",
    ]
    changed = ScopeReport(db, source.id, operation.id, admin, changes_only=True)
    assert changed.page(parent_scope_id=root).total == 2
    exported = list(
        csv.DictReader(
            io.StringIO("".join(ScopeReport(db, source.id, operation.id, admin).csv()))
        )
    )
    assert sum(int(row["observed"]) for row in exported) == 21
    assert all(row["counts_basis"] == "direct" for row in exported)
    assert len(list(csv.DictReader(io.StringIO("".join(filtered.csv()))))) == 1


@pytest.mark.parametrize("storage", ["json", "projection"])
def test_legacy_scope_evidence_has_no_fabricated_missing_or_timeline(world, storage):
    # Both older storage paths preserve genuine counters, but cannot invent per-scope absence assessments.
    db, _, admin, source, _ = world
    locator = f"unity_catalog://{source.code}/catalog/schema"
    payload = {
        "scope_id": locator,
        "catalog_name": "catalog",
        "schema_name": "schema",
        "status": "completed",
        "discovered": 9,
        "created": 2,
        "updated": 1,
        "unchanged": 6,
        "started_at": "2026-12-01T10:00:00Z",
        "completed_at": "2026-12-01T10:00:04Z",
    }
    run = SourceSystemSyncRun(
        source_system_id=source.id,
        trigger_type="manual",
        status="succeeded",
        progress_json={"scope_progress": {locator: payload}}
        if storage == "json"
        else {"scope_projection": {"version": 1, "epoch": 2}},
    )
    db.add(run)
    db.flush()
    if storage == "projection":
        db.add(
            ScanScopeDisplay(
                run_id=run.id,
                epoch=2,
                scope_id=locator,
                catalog_folded="catalog",
                schema_folded="schema",
                started_at=datetime.now(UTC),
                payload=payload,
            )
        )
    operation = ensure_scan_operation(db, run)
    db.commit()
    service = ScopeReport(db, source.id, operation.id, admin)
    root = service.page().items[0]
    assert root.origin == "context" and root.partial
    row = service.page(parent_scope_id=root.scope_id).items[0]
    assert row.counts.observed == 9
    assert row.counts.marked_missing is None and not row.milestones
    assert row.origin == "legacy" and row.missing_detection == "not_assessed"


def test_full_csv_export_unicode_formula_safety_and_source_authorization(report):
    # Export exceeds the visible page and escapes spreadsheet formulas without losing Unicode/newlines.
    db, admin, source, operation, run, root = report
    for number in range(30):
        db.add(
            ScanScopeHistory(
                run_id=run.id,
                scope_id=f"{root}/export{number}",
                parent_scope_id=root,
                kind="schema",
                name=' =SUM(1,2)\n"é"' if number == 0 else f"export{number}",
                started_at=datetime(2026, 12, 1, 10),
                status="completed",
            )
        )
    db.commit()
    service = ScopeReport(db, source.id, operation.id, admin)
    assert len(service.page(parent_scope_id=root, limit=1).items) == 1
    rows = list(csv.DictReader(io.StringIO("".join(service.csv()))))
    assert len(rows) == 33 and any(row["name"] == '\' =SUM(1,2)\n"é"' for row in rows)
    other = SourceSystem(code="other_report", name="Other", source_type="mysql")
    db.add(other)
    db.commit()
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        with TestClient(app) as client:
            path = f"/source-systems/{source.id}/scan-history/{operation.id}/scopes"
            assert client.get(path + "?limit=101").status_code == 422
            assert client.get(path + "?sort=unsupported").status_code == 422
            assert client.get(path + "/export").status_code == 200
            assert (
                client.get(
                    path.replace(
                        f"/{source.id}/scan-history", f"/{other.id}/scan-history"
                    )
                ).status_code
                == 404
            )
            app.dependency_overrides[get_current_user] = lambda: User(
                id=999999, role="guest"
            )
            assert client.get(path).status_code == 403
            assert client.get(path + "/export").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_listing_only_operation_never_reports_metadata_scopes(report):
    # Even a linked listing run must not masquerade as an imported metadata hierarchy.
    db, admin, source, operation, _, _ = report
    operation.operation = "catalog_listing"
    db.commit()
    page = ScopeReport(db, source.id, operation.id, admin).page()
    assert not page.available and page.total == 0 and not page.items
