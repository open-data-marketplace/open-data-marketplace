"""Opt-in synthetic PostgreSQL inventories measure missing-query and completion bounds without provider mutation."""

import json
import os
import resource
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

import pytest
from sqlalchemy import event, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.unity_catalog.sync.comparison_queries import (
    MISSING,
    MISSING_FRONTIER,
    MISSING_WINDOW,
)
from app.unity_catalog.sync.comparison_units import (
    Missing,
    input_id,
    save,
    summary_step,
)
from app.unity_catalog.sync.staging_model import StagedChange
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_identity_validation import input_state
from tests.source_systems.test_unity_missing_comparison import OLD

pytestmark = [
    pytestmark,
    pytest.mark.skipif(
        os.getenv("UNITY_MISSING_SCALE") != "1", reason="explicit isolated-scale opt-in"
    ),
]


def stage_inventory(
    db: Session, values: dict[str, int], shape: str, population: int
) -> set[int]:
    # Model 10 Catalogs, 80 Schemas per Catalog and five Tables per Schema.
    # The 604,810 case has exactly 150 Columns per Table. Wider cases use the same parents.
    params = {**values, "size": population, "removed": shape == "removed"}
    db.execute(text("SET LOCAL statement_timeout='180s'"))
    db.execute(
        text("""
        CREATE TEMP TABLE scale_inventory ON COMMIT DROP AS
        WITH objects AS (
            SELECT 'catalog' kind, n catalog_no, NULL::int schema_no, NULL::int table_no,
                   NULL::int column_no FROM generate_series(0,9) n
            UNION ALL
            SELECT 'schema', n/80, n, NULL, NULL FROM generate_series(0,799) n
            UNION ALL
            SELECT 'table', n/400, n/5, n, NULL FROM generate_series(0,3999) n
            UNION ALL
            SELECT 'column', (n%4000)/400, (n%4000)/5, n%4000, n+1
            FROM generate_series(0,:size-4811) n
        )
        SELECT row_number() OVER () AS sequence_no, kind, 'C'||catalog_no catalog, 'S'||schema_no schema_name,
               concat_ws('/', 'unity_catalog://scale', 'C'||catalog_no, 'S'||schema_no,
                         'T'||table_no, 'Col'||column_no) COLLATE "C" locator,
               ('scale:'||kind||':'||coalesce(column_no,table_no,schema_no,catalog_no)) COLLATE "C" token,
               coalesce(column_no,table_no,schema_no,catalog_no) ordinal,
               (:removed AND column_no IS NOT NULL AND mod(column_no,101)=0) omitted
        FROM objects
        """),
        params,
    )
    # Each parent certifies the complete child listing, including Tables with removed Columns.
    db.execute(
        text("""
        INSERT INTO source_staged_population
            (run_id,epoch,key,operation,catalog,schema_name,locator,kinds,status)
        SELECT :run,1,encode(sha256(convert_to(locator,'UTF8')),'hex'),
               CASE kind WHEN 'catalog' THEN 'schemas' WHEN 'schema' THEN 'tables' ELSE 'columns' END,
               catalog,schema_name,locator,
               CASE kind WHEN 'catalog' THEN '["schema"]' WHEN 'schema' THEN '["table"]'
                         ELSE '["column"]' END::jsonb,'complete'
        FROM scale_inventory WHERE kind<>'column'
        """),
        params,
    )
    # Store every existing Asset before applying the omission rule to the fresh observation set.
    db.execute(
        text(
            'CREATE TEMP TABLE scale_targets (id int, token text COLLATE "C") ON COMMIT DROP'
        )
    )
    # Limit each setup statement to a fraction of the inventory, including its foreign key checks.
    batch_size = 100_000
    batches = [
        {**params, "start": start, "stop": start + batch_size}
        for start in range(0, population, batch_size)
    ]
    if shape != "empty":
        for batch in batches:
            db.connection().execute(
                text("""
                WITH retained AS (
                    INSERT INTO asset(asset_type_id,source_system_id,origin,name,external_id,
                                      external_qualified_name,metadata_json,created_at,updated_at,last_seen_at)
                    SELECT t.id,:source,'discovered',i.kind||i.ordinal,i.token,i.locator,
                           jsonb_build_object('_source_sync',jsonb_build_object('connector_type','unity_catalog',
                               'properties',jsonb_build_object('position',i.ordinal,'nullable',true))),
                           now()-interval '1 day',now()-interval '1 day',now()-interval '1 day'
                    FROM scale_inventory i JOIN asset_type t ON t.code COLLATE "C"=i.kind COLLATE "C"
                    WHERE i.sequence_no > :start AND i.sequence_no <= :stop
                    RETURNING id,external_id
                )
                INSERT INTO scale_targets SELECT id,external_id FROM retained
                """),
                batch,
            )
    assert db.scalar(text("SELECT count(*) FROM scale_targets")) == (
        0 if shape == "empty" else population
    )
    # The independent expected set comes from retained keys, never from either comparison query.
    omitted = set(
        db.scalars(
            text("""
        SELECT id FROM scale_targets WHERE :removed AND token LIKE 'scale:column:%'
          AND mod(split_part(token,':',3)::int,101)=0
    """),
            params,
        )
    )
    assert len(omitted) == ((population - 4810) // 101 if shape == "removed" else 0)

    # Pair observations with historical targets by provider identity. New scans have no targets.
    for batch in batches:
        db.execute(
            text("""
            WITH observed AS (
                INSERT INTO source_staged_observation
                    (run_id,source_id,epoch,page_id,identity_key,provider_identity,locator_key,
                     locator,parent_locator,object_type,payload_hash,payload,availability,lineage)
                SELECT :run,:source,1,:page,encode(sha256(convert_to(token,'UTF8')),'hex'),token,
                       encode(sha256(convert_to(locator,'UTF8')),'hex'),locator,
                       regexp_replace(locator,'/[^/]+$',''),kind,repeat('a',64),
                       jsonb_build_object('name',kind||ordinal,'position',ordinal,'nullable',true),
                       '[]'::jsonb,'{}'::jsonb
                FROM scale_inventory WHERE NOT omitted AND sequence_no > :start AND sequence_no <= :stop
                RETURNING id,provider_identity,locator
            )
            INSERT INTO source_staged_change
                (run_id,epoch,key,observation_id,matched_asset_id,locator,category,reason,
                 fingerprint_version,facts,target_state,resolved_identity)
            SELECT :run,1,'o:'||o.id,o.id,t.id,o.locator,
                   CASE WHEN t.id IS NULL THEN 'new' ELSE 'unchanged' END,'fixture',1,
                   jsonb_build_object('selected_scope_held',false),'{}'::jsonb,o.provider_identity
            FROM observed o LEFT JOIN scale_targets t ON t.token=o.provider_identity
        """),
            batch,
        )
    db.execute(
        text("UPDATE source_staged_page SET observed=:count WHERE id=:page"),
        {**params, "count": population - len(omitted)},
    )
    db.commit()
    return omitted


@pytest.mark.parametrize(
    "shape,population",
    [
        ("empty", 604810),
        ("unchanged", 604810),
        ("removed", 604810),
        ("unchanged", 1000000),
    ],
)
def test_missing_and_summary_scale(world, mysql_catalogue, shape, population):
    # Real commits and the rolled-back index control stay inside the module's disposable schema.
    db = world[0]
    engine = db.get_bind()
    schema = db.scalar(text("SELECT current_schema()"))
    assert schema.startswith("marketplace_fixture_")
    root = Path(os.environ["UNITY_MISSING_EVIDENCE"])
    root.mkdir(parents=True, exist_ok=True)
    state = input_state(world, [])
    page = db.scalar(
        text("SELECT id FROM source_staged_page WHERE run_id=:run"),
        {"run": state.run_id},
    )
    values = {"run": state.run_id, "source": state.source_id, "page": page}
    omitted = stage_inventory(db, values, shape, population)
    params = {
        **values,
        "epoch": 1,
        "cursor": 0,
        "limit": 500,
        "started": datetime.now(UTC).replace(tzinfo=None),
        "all_catalogs": True,
        "catalogs": [],
        "all_schemas": True,
        "schemas": [],
    }
    # The legacy control omits the newer comparison indexes inside a rolled-back fixture transaction.
    old_plan = None
    if shape == "empty":
        control = db.begin_nested()
        for name in (
            "ix_asset_absence_window",
            "ix_staged_change_accepted_targets",
            "ix_staged_change_unapplied",
            "ix_staged_change_unverified",
            "ix_staged_change_missing",
            "ix_staged_change_withheld",
            "ix_staged_missing_asset",
            "uq_staged_observation_claim",
            "ix_staged_missing_claim_key",
            "ix_asset_eligible_name_id",
        ):
            db.execute(text(f'DROP INDEX "{name}"'))
        db.execute(text("SET LOCAL statement_timeout='60s'"))
        old_plan = db.scalar(
            text("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + OLD), params
        )
        control.rollback()
        db.commit()
    # Legacy candidate-set control is isolated and budgeted; no long query is executed against public evidence.
    db.execute(text("SET LOCAL statement_timeout='60s'"))
    expected = set()
    legacy_status = "completed"
    try:
        while True:
            rows = db.execute(text(OLD), params).mappings().all()
            if not rows:
                break
            expected.update(row["id"] for row in rows)
            params["cursor"] = rows[-1]["id"]
        db.commit()
    except DBAPIError as error:
        # A legacy timeout is failed reference execution, not permission to change fixture expectations.
        if shape != "removed" or getattr(error.orig, "sqlstate", None) != "57014":
            raise
        db.rollback()
        legacy_status = "timed_out_isolated_60s"
        # Even if the old query times out, require every deliberately omitted Column.
        expected = omitted
    assert expected == omitted
    params["cursor"] = 0
    assert db.scalar(text("SHOW statement_timeout")) == "5s"
    plans = {
        "frontier": db.scalar(
            text("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + MISSING_FRONTIER), params
        )
    }
    upper = db.scalar(text(MISSING_FRONTIER), params) or 0
    db.commit()
    checkpoint = Missing(input_id=input_id(state), epoch=1, upper=upper, done=not upper)
    save(db, state, "missing", checkpoint)
    db.commit()
    counts = {"sql": 0}
    durations = []
    actual = set()

    def executed(*_args):
        counts["sql"] += 1

    event.listen(engine, "after_cursor_execute", executed)
    started = perf_counter()
    while not checkpoint.done:
        began = perf_counter()
        args = {**params, "cursor": checkpoint.cursor, "upper": upper}
        ids = db.scalars(text(MISSING_WINDOW), args).all()
        if not ids:
            checkpoint.done = True
        else:
            args["window_end"] = ids[-1]
            rows = db.execute(text(MISSING), args).mappings().all()
            if "missing" not in plans:
                plans["missing"] = db.scalar(
                    text("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + MISSING), args
                )
            records = [
                {
                    "run_id": state.run_id,
                    "epoch": 1,
                    "key": "a:" + str(row["id"]),
                    "matched_asset_id": row["id"],
                    "locator": row["target"]["external_qualified_name"],
                    "category": "potentially_missing",
                    "reason": "complete_population_absence",
                    "fingerprint_version": 1,
                    "facts": {},
                    "target_state": {},
                }
                for row in rows
            ]
            if records:
                db.execute(insert(StagedChange).values(records))
            actual.update(row["id"] for row in rows)
            checkpoint.classified += len(rows)
            checkpoint.checked += len(ids)
            checkpoint.cursor = ids[-1]
        checkpoint.sequence += 1
        save(db, state, "missing", checkpoint)
        db.commit()
        durations.append(perf_counter() - began)
    missing_seconds = perf_counter() - started
    assert actual == expected
    assert checkpoint.checked == (0 if shape == "empty" else population)
    summary_times = []
    began = perf_counter()
    while True:
        unit_started = perf_counter()
        summary = summary_step(db, state, 500)
        db.commit()
        summary_times.append(perf_counter() - unit_started)
        if summary.done:
            break
    summary_seconds = perf_counter() - began
    event.remove(engine, "after_cursor_execute", executed)
    assert max([*durations, *summary_times]) < 5
    assert summary.missing == len(expected)
    assert summary.observations == population - len(omitted)
    result = {
        "shape": shape,
        "existing_assets": 0 if shape == "empty" else population,
        "staged_observations": summary.observations,
        "missing_expected": len(expected),
        "missing_actual": len(actual),
        "exact_candidate_sets_equal": True,
        "missing_seconds": missing_seconds,
        "missing_unit_seconds": durations,
        "summary_seconds": summary_seconds,
        "summary_unit_seconds": summary_times,
        "maximum_unit_seconds": max([*durations, *summary_times]),
        "sql": counts["sql"],
        "plans": plans,
        "legacy_empty_plan_before_migration": old_plan,
        "process_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "operational_budget_seconds": 5,
        "legacy_control_budget_seconds": 60,
        "legacy_control_status": legacy_status,
        "expected_source": "independent omitted-Column construction plan"
        if legacy_status != "completed"
        else "exact legacy query",
        "statistics": "No explicit refresh before primary measurement; synthetic input is absent/stale in per-run statistics. Existing automatic maintenance not disabled.",
        "isolation": schema,
        "not_asset_ingestion": True,
    }
    (root / f"scale-{shape}-{population}.json").write_text(
        json.dumps(result, indent=2, default=str)
    )
