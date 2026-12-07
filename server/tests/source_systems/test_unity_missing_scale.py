"""Opt-in owned PostgreSQL copies measure missing-query and completion bounds without provider mutation."""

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
    # Public failed32 is read-only reference input; every created Asset/change/index belongs to the disposable schema.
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
    db.execute(text("SET LOCAL statement_timeout='180s'"))
    # Preserve observation IDs only inside this empty disposable schema, avoiding a whole-retained-history identity join.
    assert (
        db.scalar(
            text("SELECT count(*) FROM source_staged_observation WHERE run_id=:run"),
            values,
        )
        == 0
    )
    values["offset"] = db.scalar(
        text("SELECT coalesce(max(id),0)+1 FROM source_staged_observation")
    )
    # Removal fixture omits real eligible Column assertions; their retained Assets are created independently below.
    condition = (
        "AND NOT (o.object_type='column' AND c.category='new' AND mod(o.id,101)=0)"
        if shape == "removed"
        else ""
    )
    db.execute(
        text(f"""INSERT INTO source_staged_observation
      (id,run_id,source_id,epoch,page_id,identity_key,provider_identity,locator_key,locator,parent_locator,parent_identity,object_type,payload_hash,payload,availability,lineage)
      SELECT o.id+:offset,:run,:source,1,:page,o.identity_key,o.provider_identity,o.locator_key,o.locator,o.parent_locator,o.parent_identity,o.object_type,o.payload_hash,o.payload,o.availability,o.lineage
      FROM public.source_staged_observation o JOIN public.source_staged_change c ON c.observation_id=o.id AND c.run_id=32 WHERE o.run_id=32 {condition}"""),
        values,
    )
    db.execute(
        text("""INSERT INTO source_staged_change
      (run_id,epoch,key,observation_id,locator,category,reason,fingerprint_version,facts,target_state,resolved_identity,source_fingerprint,application_before,application_after)
      SELECT :run,1,'o:'||n.id,n.id,c.locator,c.category,c.reason,c.fingerprint_version,c.facts||jsonb_build_object('selected_scope_held',false),c.target_state,c.resolved_identity,c.source_fingerprint,c.application_before,c.application_after
      FROM public.source_staged_change c JOIN source_staged_observation n ON n.id=c.observation_id+:offset AND n.run_id=:run AND n.epoch=1
      WHERE c.run_id=32"""),
        values,
    )
    db.execute(
        text("""INSERT INTO source_staged_population(run_id,epoch,key,operation,catalog,schema_name,locator,kinds,status,diagnostic)
      SELECT :run,epoch,key,operation,catalog,schema_name,locator,kinds,status,diagnostic FROM public.source_staged_population WHERE run_id=32"""),
        values,
    )
    db.commit()
    if shape != "empty":
        # This existing fixture pattern constructs synthetic retained rows only; production listeners/audit are tested by full scans.
        db.execute(text("SET LOCAL statement_timeout='180s'"))
        db.connection().execute(
            text("""INSERT INTO asset(asset_type_id,source_system_id,origin,name,external_id,external_qualified_name,metadata_json,created_at,updated_at,last_seen_at)
          SELECT t.id,:source,'discovered',o.payload->>'name',o.provider_identity,o.locator,jsonb_build_object('_source_sync',jsonb_build_object('connector_type','unity_catalog','properties',o.payload->'metadata_json','diagnostic_provider_payload',o.payload)),
          current_timestamp-interval '1 day',current_timestamp-interval '1 day',current_timestamp-interval '1 day'
          FROM public.source_staged_observation o JOIN public.source_staged_change c ON c.observation_id=o.id AND c.run_id=32 JOIN asset_type t ON t.code COLLATE "C"=o.object_type COLLATE "C"
          WHERE o.run_id=32 AND c.category='new' """),
            values,
        )
        db.commit()
        if population > 604810:
            db.execute(text("SET LOCAL statement_timeout='180s'"))
            db.execute(
                text("""WITH template AS (SELECT * FROM source_staged_observation WHERE run_id=:run AND object_type='column' ORDER BY id LIMIT 1),
              data AS (SELECT 'uc:column:name:'||encode(sha256(convert_to('diagnostic-parent','UTF8')||decode('00','hex')||convert_to('Probe'||n,'UTF8')),'hex') token,'unity_catalog://diagnostic/catalog/schema/table/Probe'||n locator,n FROM generate_series(1,:extra) n)
              INSERT INTO source_staged_observation(run_id,source_id,epoch,page_id,identity_key,provider_identity,locator_key,locator,object_type,payload_hash,payload,availability,lineage)
              SELECT :run,:source,1,:page,encode(sha256(convert_to(to_jsonb(token)::text,'UTF8')),'hex'),token,encode(sha256(convert_to(to_jsonb(locator)::text,'UTF8')),'hex'),locator,'column',repeat('a',64),'{}'::jsonb,'[]'::jsonb,'{}'::jsonb FROM data"""),
                {**values, "extra": population - 604810},
            )
            db.connection().execute(
                text("""INSERT INTO asset(asset_type_id,source_system_id,origin,name,external_id,external_qualified_name,metadata_json,created_at,updated_at,last_seen_at)
              SELECT t.id,:source,'discovered','Probe'||o.id,o.provider_identity,o.locator,'{"_source_sync":{"connector_type":"unity_catalog"}}'::jsonb,current_timestamp-interval '1 day',current_timestamp-interval '1 day',current_timestamp-interval '1 day'
              FROM source_staged_observation o CROSS JOIN (SELECT id FROM asset_type WHERE code='column') t WHERE o.run_id=:run AND o.payload_hash=repeat('a',64)"""),
                values,
            )
            db.execute(
                text("""INSERT INTO source_staged_change(run_id,epoch,key,observation_id,locator,category,reason,fingerprint_version,facts,target_state)
              SELECT :run,1,'o:'||id,id,locator,'unchanged','diagnostic_matching',1,jsonb_build_object('selected_scope_held',false),'{}'::jsonb FROM source_staged_observation WHERE run_id=:run AND payload_hash=repeat('a',64)"""),
                values,
            )
            db.commit()
        db.execute(text("SET LOCAL statement_timeout='180s'"))
        db.connection().execute(
            text("""UPDATE source_staged_change c SET matched_asset_id=a.id,category='unchanged'
          FROM source_staged_observation o JOIN asset a ON a.source_system_id=:source AND a.external_id COLLATE "C"=o.provider_identity
          WHERE c.run_id=:run AND c.observation_id=o.id AND c.category<>'withheld' """),
            values,
        )
        db.commit()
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
        # The independent construction plan identifies omitted eligible Columns; no result from the new query is used here.
        expected = set()
        for after in range(0, 7000000, 1000):
            omitted = db.scalars(
                text(
                    "SELECT provider_identity FROM public.source_staged_observation WHERE run_id=32 AND object_type='column' AND mod(id,101)=0 AND id>:after AND id<=:before"
                ),
                {"after": after, "before": after + 1000},
            ).all()
            if omitted:
                expected.update(
                    db.scalars(
                        text(
                            'SELECT id FROM asset WHERE source_system_id=:source AND external_id COLLATE "C"=ANY(:tokens)'
                        ),
                        {"source": state.source_id, "tokens": omitted},
                    )
                )
        assert expected, (
            "The independent removal plan must contain retained missing candidates"
        )
        db.commit()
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
        "statistics": "No explicit refresh before primary measurement; copied input is absent/stale in per-run statistics. Existing automatic maintenance not disabled.",
        "isolation": schema,
        "not_asset_ingestion": True,
    }
    (root / f"scale-{shape}-{population}.json").write_text(
        json.dumps(result, indent=2, default=str)
    )
