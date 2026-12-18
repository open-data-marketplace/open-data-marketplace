"""Small logged-table loader comparison; deliberately separate from the user's full benchmark."""

import json
import os
from pathlib import Path
from statistics import median
from time import perf_counter

from psycopg.types.json import Jsonb
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from app.connectors import create_default_registry
from app.core.config import JobSettings, UnityStagingSettings
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.sync_service import _claim, prepare_scan
from app.unity_catalog.sync.staging_model import StagedObservation
from app.unity_catalog.sync.staging_store import StagingStore, digest
from tests.connectors.unity_catalog.test_unity_catalog_views_mysql import configure
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def test_small_copy_and_batched_insert_comparison(world):
    # All loader writes and scratch DDL belong to an isolated PostgreSQL schema and are rolled back.
    configure(world)
    db, factory, _, source, _ = world
    queued = enqueue_source_sync(source, db)
    db.commit()
    settings = JobSettings(unity_discovery_mode="staged")
    lease = _claim(queued.id, factory, settings)
    context, connector = prepare_scan(
        queued.id,
        lease=lease,
        session_factory=factory,
        registry=create_default_registry(),
        settings=settings,
    )
    store = StagingStore(context, factory, UnityStagingSettings())
    try:
        store.initialize()
        checkpoint = store.next_population()
        assert checkpoint is not None
        store.commit_page(checkpoint, [], [], None)
        with factory() as session:
            from app.unity_catalog.sync.staging_model import StagedPage

            page = session.scalar(
                select(StagedPage.id).where(StagedPage.run_id == queued.id)
            )
        assert page is not None
        rows = [
            dict(
                run_id=queued.id,
                source_id=source.id,
                epoch=1,
                page_id=page,
                identity_key=digest(index),
                provider_identity=f"benchmark-{index}",
                locator_key=digest(f"locator-{index}"),
                locator=f"unity_catalog://isolated/catalog/schema/item_{index}",
                parent_locator="unity_catalog://isolated/catalog/schema",
                parent_identity="schema-fixture",
                object_type="table",
                payload_hash=digest([index, "payload"]),
                payload={
                    "name": f"item_{index}",
                    "description": "Synthetic loader comparison",
                    "attributes": {"table_type": "EXTERNAL"},
                },
                availability=["name", "description", "attributes"],
                lineage={},
            )
            for index in range(1000)
        ]
        columns = list(rows[0])
        names = ",".join(columns)
        values = [
            tuple(
                Jsonb(row[key])
                if key in {"payload", "availability", "lineage"}
                else row[key]
                for key in columns
            )
            for row in rows
        ]
        measurements = {
            "batched_insert": [],
            "copy_direct": [],
            "copy_landing_merge": [],
        }
        with factory.kw["bind"].connect() as connection, connection.begin():
            # The optional COPY landing candidate is logged, bounded and never an authoritative Asset table.
            connection.exec_driver_sql(
                f"CREATE TABLE unity_staging_loader_landing AS SELECT {names} FROM source_staged_observation WITH NO DATA"
            )
            for repeat in range(3):
                for method in list(measurements)[repeat:] + list(measurements)[:repeat]:
                    with connection.begin_nested() as rollback:
                        started = perf_counter()
                        if method == "batched_insert":
                            for offset in range(0, len(rows), 500):
                                identifiers = connection.execute(
                                    insert(StagedObservation.__table__)
                                    .on_conflict_do_nothing(
                                        constraint="uq_staged_observation_version"
                                    )
                                    .returning(StagedObservation.id),
                                    rows[offset : offset + 500],
                                ).all()
                                assert len(identifiers) == 500
                        else:
                            driver = connection.connection.driver_connection
                            assert driver is not None
                            target = (
                                "source_staged_observation"
                                if method == "copy_direct"
                                else "unity_staging_loader_landing"
                            )
                            with (
                                driver.cursor() as cursor,
                                cursor.copy(
                                    f"COPY {target} ({names}) FROM STDIN"
                                ) as stream,
                            ):
                                for row in values:
                                    stream.write_row(row)
                            if method == "copy_landing_merge":
                                # Insert-only merge recognizes exact replay and never overwrites a conflicting version.
                                inserted = connection.exec_driver_sql(
                                    f"INSERT INTO source_staged_observation ({names}) SELECT {names} FROM unity_staging_loader_landing ON CONFLICT (run_id,epoch,identity_key,payload_hash) DO NOTHING RETURNING id"
                                ).all()
                                assert len(inserted) == len(rows)
                                connection.exec_driver_sql(
                                    "DELETE FROM unity_staging_loader_landing"
                                )
                        measurements[method].append(perf_counter() - started)
                        assert connection.scalar(
                            text(
                                "SELECT count(*) FROM source_staged_observation WHERE run_id=:run"
                            ),
                            {"run": queued.id},
                        ) == len(rows)
                        rollback.rollback()
            # Roll back the helper table as well; it is not a deployed staging dependency.
            connection.rollback()
        report = {
            "scope": "isolated 1000-row transport comparison, not a Source System benchmark",
            "rows": len(rows),
            "repetitions": 3,
            "seconds": measurements,
            "median_seconds": {
                name: median(values) for name, values in measurements.items()
            },
            "chosen": "batched_insert",
            "batch_rows": 500,
            "reason": "Direct bounded insert-only canonicalization supports conflict receipts without a second logged buffer lifecycle; COPY is retained as a measured future optimization.",
        }
        destination = os.getenv("UNITY_STAGING_LOAD_REPORT")
        if destination:
            Path(destination).write_text(json.dumps(report, indent=2) + "\n")
    finally:
        connector.close()
