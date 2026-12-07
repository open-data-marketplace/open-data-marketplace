"""Scope summaries share committed outcomes, not unreliable free-form activity."""

import pytest

from app.connectors.models import DiscoveryBatch, DiscoveryEnumeration
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.progress import record_activity
from app.unity_catalog.connector.mapping import qualified_name, table_asset
from app.unity_catalog.sync.scope_progress import (
    ScopeProgressJournal,
    ScopeTracker,
    scope_activity_suffix,
)


def test_activity_names_decode_and_deduplicate_scopes_without_table_details():
    # Table and Column milestones identify their common schema, even when provider names contain separators.
    assert (
        scope_activity_suffix(
            [
                qualified_name("source", "finance/prod", "customer", "first"),
                qualified_name("source", "finance/prod", "customer", "first", "id"),
                qualified_name("source", "finance/prod", "customer"),
            ]
        )
        == ' (catalog "finance/prod", schema "customer")'
    )
    assert (
        scope_activity_suffix([qualified_name("source", "finance"), None])
        == ' (catalog "finance")'
    )
    assert scope_activity_suffix([None, "mysql://source/database/table"]) == ""


def test_activity_reports_multiple_scopes_and_bounds_escaped_names():
    # Cross-schema batches must not pretend to belong to a single schema, and names cannot inject log lines.
    assert (
        scope_activity_suffix(
            [
                qualified_name("source", "finance", "sales"),
                qualified_name("source", "finance", 'customer\n"private"'),
            ]
        )
        == ' (catalog "finance", schema "customer\\n\\"private\\""; catalog "finance", schema "sales")'
    )
    assert "+1 more scopes" in scope_activity_suffix(
        qualified_name("source", "finance", str(number)) for number in range(4)
    )
    suffix = scope_activity_suffix([qualified_name("source", "x" * 255, "y" * 255)])
    assert len(suffix) <= 303
    assert suffix.endswith("...)")


@pytest.mark.parametrize("status", ["complete", "limited"])
def test_batches_update_one_encoded_scope_and_journal_does_not_evict_it(status):
    # Provider names containing slashes remain separate canonical identifiers, never split display labels.
    run = SourceSystemSyncRun(source_system_id=1, trigger_type="manual")
    for category in ("assets_created", "assets_updated", "assets_unchanged"):
        tracker = ScopeTracker(run)
        tracker.asset(
            table_asset(
                "source",
                "finance/prod",
                "customer",
                {"name": "first", "table_type": "EXTERNAL"},
                include_relationships=False,
            ),
            category,
        )
        tracker.finish(DiscoveryBatch(is_complete=False))
    for number in range(110):
        record_activity(run, "saving", f"Technical batch {number}")
    journal = ScopeProgressJournal.model_validate(run.progress_json)
    assert len(journal.scope_progress) == 1
    scope = next(iter(journal.scope_progress.values()))
    assert scope.catalog_name == "finance/prod"
    assert (scope.discovered, scope.created, scope.updated, scope.unchanged) == (
        3,
        1,
        1,
        1,
    )
    assert scope.status == "processing"
    tracker = ScopeTracker(run)
    tracker.finish(
        DiscoveryBatch(
            enumerations=(
                DiscoveryEnumeration(
                    container_identity=qualified_name(
                        "source", "finance/prod", "customer"
                    ),
                    asset_type_codes=("table", "view", "column"),
                    status=status,
                ),
            ),
            is_complete=False,
        )
    )
    journal = ScopeProgressJournal.model_validate(run.progress_json)
    scope = next(iter(journal.scope_progress.values()))
    assert scope.status == "completed"
    assert scope.duration_ms is not None and scope.duration_ms >= 0
    assert journal.current_scope is None


def test_table_enumeration_cannot_complete_schema_and_warning_is_not_erased():
    # A completed table is not proof of schema completion; a failed child cannot be hidden by its parent.
    run = SourceSystemSyncRun(source_system_id=1, trigger_type="manual")
    tracker = ScopeTracker(run)
    tracker.asset(
        table_asset(
            "source",
            "finance",
            "customer",
            {"name": "first", "table_type": "EXTERNAL"},
            include_relationships=False,
        ),
        "assets_unchanged",
    )
    tracker.finish(
        DiscoveryBatch(
            enumerations=(
                DiscoveryEnumeration(
                    container_identity=qualified_name(
                        "source", "finance", "customer", "first"
                    ),
                    asset_type_codes=("column",),
                    status="complete",
                ),
            ),
            is_complete=False,
        )
    )
    journal = ScopeProgressJournal.model_validate(run.progress_json)
    assert next(iter(journal.scope_progress.values())).status == "processing"
    for state in ("failed", "limited", "complete"):
        tracker = ScopeTracker(run)
        tracker.finish(
            DiscoveryBatch(
                enumerations=(
                    DiscoveryEnumeration(
                        container_identity=qualified_name(
                            "source", "finance", "customer"
                        ),
                        asset_type_codes=("table",),
                        status=state,
                    ),
                ),
                is_complete=False,
            )
        )
    journal = ScopeProgressJournal.model_validate(run.progress_json)
    assert next(iter(journal.scope_progress.values())).status == "failed"
