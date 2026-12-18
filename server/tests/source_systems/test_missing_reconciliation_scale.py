"""Opt-in PostgreSQL baseline for non-staged scan completion, with no external provider."""

import os
from collections.abc import Callable
from threading import get_ident
from time import perf_counter

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.orm import Session

from app.assets import source_sync_service
from app.assets.history_model import AssetHistory
from app.assets.history_service import WINDOW_SIZE
from app.assets.model import Asset
from app.core.database.session import SessionLocal, engine
from app.source_systems import sync_service
from app.source_systems.scan_context import RunContext
from tests.source_systems.test_sync_orchestration_mysql import create_context
from tests.source_systems.test_sync_orchestration_mysql import (
    pytestmark as database_required,
)

pytestmark = [
    database_required,
    pytest.mark.skipif(
        os.getenv("ODM_MISSING_SCALE") != "1",
        reason="requires explicit opt-in to a large disposable PostgreSQL inventory",
    ),
]


def populate_columns(
    template_id: int, run: RunContext, population: int, missing: int
) -> None:
    # Copy real connector ownership into a disposable schema. The original database,
    # table and template column have already been observed by this scan.
    with engine.begin() as connection:
        schema = connection.scalar(text("SELECT current_schema()"))
        assert isinstance(schema, str) and schema.startswith("marketplace_fixture_")
        connection.execute(text("SET LOCAL statement_timeout = '600s'"))
        connection.execute(
            text("""
            INSERT INTO asset (
                name, asset_type_id, origin, status, source_system_id,
                external_qualified_name, metadata_json, assignment_mode,
                resolved_domain_kind, assignment_origin, assignment_resolved_at,
                scan_eligible, first_discovered_at, last_seen_at, metadata_updated_at,
                created_at, updated_at
            )
            SELECT 'field_' || i, asset_type_id, origin, status, source_system_id,
                   external_qualified_name || i, metadata_json, assignment_mode,
                   resolved_domain_kind, assignment_origin, assignment_resolved_at,
                   scan_eligible, first_discovered_at,
                   CASE WHEN i <= :missing THEN NULL ELSE :started END,
                   metadata_updated_at, created_at, updated_at
            FROM asset CROSS JOIN generate_series(1, :extra) i
            WHERE id = :template AND source_system_id = :source
        """),
            dict(
                template=template_id,
                source=run.source_id,
                extra=population - 3,
                missing=missing,
                started=run.started_at,
            ),
        )
        connection.execute(text("ANALYZE asset"))


@pytest.mark.parametrize(
    "population,missing",
    [
        (10_000, 0),
        (10_000, 1_001),
        (100_000, 1_001),
        (1_000_000, 1_001),
        (10_000, 9_997),
        (1_000_000, 9_997),
        (100_000, 99_997),
    ],
)
def test_non_staged_reconciliation(
    population: int,
    missing: int,
    migration_catalogue,
    catalogue_routing,
    record_property: Callable[[str, object], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Each case owns a migrated catalogue so prior populations cannot affect plans or counters.
    with catalogue_routing(migration_catalogue):
        context = create_context()
        assert context.run().status == "succeeded"
        template = next(
            asset for asset in context.assets().values() if asset.name == "id"
        )
        finish = sync_service._finish
        worker = get_ident()
        statements = source_reads = peak_assets = 0
        mark = source_sync_service.mark_assets_missing

        def observe_window(db: Session, assets: list[Asset]) -> int:
            # A bounded write alone could conceal a fully materialized candidate list.
            nonlocal peak_assets
            peak_assets = max(
                peak_assets,
                sum(isinstance(item, Asset) for item in db.identity_map.values()),
            )
            return mark(db, assets)

        monkeypatch.setattr(source_sync_service, "mark_assets_missing", observe_window)

        def count(
            _connection: object, _cursor: object, statement: str, *_args: object
        ) -> None:
            # Exclude heartbeat and peer recovery queries on other threads.
            nonlocal statements, source_reads
            if get_ident() == worker:
                statements += 1
                if " from source_system " in " ".join(statement.lower().split()):
                    source_reads += 1

        def measure(run: RunContext, *args, **kwargs) -> None:
            # Start after fixture loading and include the actual history writes and fenced commit.
            populate_columns(template.id, run, population, missing)
            event.listen(engine, "before_cursor_execute", count)
            try:
                start = perf_counter()
                finish(run, *args, **kwargs)
                record_property("completion_seconds", perf_counter() - start)
                record_property("completion_sql", statements)
                record_property("source_reads", source_reads)
                record_property("peak_managed_assets_at_write", peak_assets)
            finally:
                event.remove(engine, "before_cursor_execute", count)

        monkeypatch.setattr(sync_service, "_finish", measure)
        result = context.run()
        assert result.status == "succeeded" and statements > 0
        assert result.assets_marked_missing == missing
        # The source read and lease checks are fixed costs, independent of disappearance count.
        assert 0 < source_reads <= 5
        assert peak_assets <= 2 * WINDOW_SIZE
        assert bool(peak_assets) == bool(missing)
        # Independently match every affected identity against exactly one historical transition.
        with SessionLocal() as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(Asset)
                    .where(Asset.source_system_id == context.source_id)
                )
                == population
            )
            rows = db.execute(
                select(Asset.id, Asset.name).where(
                    Asset.source_system_id == context.source_id,
                    Asset.status == "missing",
                )
            )
            removed = {identity: name for identity, name in rows}
            assert set(removed.values()) == {
                f"field_{i}" for i in range(1, missing + 1)
            }
            history = db.scalars(
                select(AssetHistory.asset_id)
                .where(
                    AssetHistory.scan_run_id == result.id,
                    AssetHistory.provenance_json["stage"].as_string() == "missing",
                )
                .order_by(AssetHistory.asset_id)
            )
            assert list(history) == sorted(removed)
