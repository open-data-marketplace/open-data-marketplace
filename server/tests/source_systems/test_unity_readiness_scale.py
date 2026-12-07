"""Opt-in fresh post-application PostgreSQL verification, never a public database reset."""

import json
import os
import resource
import sys
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import pytest
from sqlalchemy import event, text

from app.source_systems.model import SourceSystemSyncRun
from app.unity_catalog.sync import comparison_units
from app.unity_catalog.sync import readiness as unity_readiness
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_identity_validation import input_state

pytestmark = [
    pytestmark,
    pytest.mark.skipif(
        os.getenv("UNITY_READINESS_SCALE") != "1",
        reason="explicit isolated scale opt-in",
    ),
]


@pytest.mark.parametrize(
    "shape,population",
    [
        ("initial", 605000),
        ("clean", 605000),
        ("unchanged", 605000),
        ("mixed", 605000),
        ("unchanged", 1000000),
    ],
)
def test_fresh_application_verification(world, shape, population):
    # Compact synthetic source-owned metadata reproduces MVCC/index churn; real governance/HTTP/receipts have separate full-path tests.
    db = world[0]
    schema = db.scalar(text("SELECT current_schema()"))
    assert schema.startswith("marketplace_fixture_")
    state = input_state(world, [])
    run = db.get_one(SourceSystemSyncRun, state.run_id)
    source = state.source_id
    params = {
        "run": run.id,
        "source": source,
        "n": population,
        "initial": shape == "initial",
        "mixed": shape == "mixed",
        "withheld": shape != "clean",
    }
    page = db.scalar(
        text("SELECT id FROM source_staged_page WHERE run_id=:run"), params
    )
    params["page"] = page
    db.execute(text("SET LOCAL statement_timeout='180s'"))
    db.execute(
        text("""INSERT INTO source_staged_observation(run_id,source_id,epoch,page_id,identity_key,provider_identity,locator_key,locator,object_type,payload_hash,payload,availability,lineage)
    SELECT :run,:source,1,:page,lpad(n::text,64,'0'),'scale:'||n,lpad(n::text,64,'0'),'unity_catalog://scale/c/s/wide/Col'||n,'column',repeat('a',64),jsonb_build_object('name','Col'||n,'description',repeat('source metadata ',32),'position',n,'nullable',true),'[]'::jsonb,'{}'::jsonb
    FROM generate_series(1,:n) n"""),
        params,
    )
    if shape != "initial":
        db.connection().execute(
            text("""INSERT INTO asset(asset_type_id,source_system_id,origin,name,external_id,external_qualified_name,metadata_json)
        SELECT t.id,:source,'discovered',o.payload->>'name',o.provider_identity,o.locator,jsonb_build_object('source_description',o.payload->>'description','provider_version',0)
        FROM source_staged_observation o CROSS JOIN(SELECT id FROM asset_type WHERE code='column')t WHERE o.run_id=:run AND (:withheld = false OR mod((o.payload->>'position')::int,10000)<>0)"""),
            params,
        )
    # A fixture-owned exact-key map avoids benchmarking stale Asset join estimates during synthetic setup.
    db.execute(
        text(
            'CREATE TEMP TABLE readiness_fixture_targets ON COMMIT PRESERVE ROWS AS SELECT id,external_id COLLATE "C" AS token FROM asset WHERE source_system_id=:source'
        ),
        params,
    )
    db.execute(text("CREATE UNIQUE INDEX ON readiness_fixture_targets(token)"))
    db.connection().execute(
        text("""INSERT INTO source_staged_change(run_id,epoch,key,observation_id,matched_asset_id,locator,category,reason,fingerprint_version,resolved_identity,facts,target_state)
    SELECT :run,1,'o:'||o.id,o.id,a.id,o.locator,CASE WHEN :withheld AND mod((o.payload->>'position')::int,10000)=0 THEN 'withheld' WHEN :initial THEN 'new' WHEN :mixed AND mod((o.payload->>'position')::int,10)=0 THEN 'changed' ELSE 'unchanged' END,
    CASE WHEN :withheld AND mod((o.payload->>'position')::int,10000)=0 THEN 'policy_excluded' ELSE 'fixture' END,1,o.provider_identity,jsonb_build_object('selected_scope_held',false),jsonb_build_object('fixture_n',(o.payload->>'position')::int)
    FROM source_staged_observation o LEFT JOIN readiness_fixture_targets a ON a.token=o.provider_identity COLLATE "C"
    WHERE o.run_id=:run"""),
        params,
    )
    db.execute(text("DROP TABLE readiness_fixture_targets"))
    state.validation = {
        "input_id": "owned-fresh-input",
        "identity_rows": population,
        "complete": True,
    }
    state.phase = "application"
    state.comparison = {
        "mode": "verify",
        "status": "pending",
        "application_mode": "bulk",
    }
    db.commit()
    missing = comparison_units.Missing(
        input_id=comparison_units.input_id(state), epoch=1, done=True
    )
    comparison_units.save(db, state, "missing", missing)
    db.commit()
    while True:
        summary = comparison_units.summary_step(db, state, 500)
        db.commit()
        if summary.done:
            break
    state.comparison = {**state.comparison, "status": "calculated"}
    db.commit()
    assert db.scalar(text("SHOW statement_timeout")) == "5s"
    db.rollback()
    # Each accepted application batch is independently committed at the operational budget, immediately preceding verification.
    cursor = ""
    application_times = []
    while True:
        began = perf_counter()
        selected = db.execute(
            text(
                'SELECT key,id,observation_id,category,matched_asset_id,resolved_identity FROM source_staged_change WHERE run_id=:run AND epoch=1 AND key>:key COLLATE "C" ORDER BY key LIMIT 500'
            ),
            {**params, "key": cursor},
        ).all()
        if not selected:
            db.rollback()
            break
        ids = [row.id for row in selected]
        args = {**params, "ids": ids}
        if shape == "initial":
            created = (
                db.connection()
                .execute(
                    text("""INSERT INTO asset(asset_type_id,source_system_id,origin,name,external_id,external_qualified_name,metadata_json)
                SELECT t.id,:source,'discovered',o.payload->>'name',o.provider_identity,o.locator,jsonb_build_object('source_description',o.payload->>'description','provider_version',1)
                FROM source_staged_change c JOIN source_staged_observation o ON o.id=c.observation_id CROSS JOIN(SELECT id FROM asset_type WHERE code='column')t
                WHERE c.id=ANY(:ids) AND c.category<>'withheld' RETURNING id,external_id"""),
                    args,
                )
                .all()
            )
            by_token = {row.external_id: row.id for row in created}
            pairs = [
                (row.id, by_token[row.resolved_identity])
                for row in selected
                if row.category != "withheld"
            ]
        else:
            pairs = [
                (row.id, row.matched_asset_id)
                for row in selected
                if row.category != "withheld"
            ]
            db.connection().execute(
                text("""UPDATE asset a SET last_seen_at=clock_timestamp(),metadata_json=CASE WHEN wanted.changed THEN jsonb_set(a.metadata_json,'{provider_version}','1'::jsonb) ELSE a.metadata_json END
            FROM unnest(CAST(:assets AS int[]),CAST(:changed AS boolean[]))wanted(id,changed) WHERE a.id=wanted.id"""),
                {
                    "assets": [
                        row.matched_asset_id
                        for row in selected
                        if row.category != "withheld"
                    ],
                    "changed": [
                        row.category == "changed"
                        for row in selected
                        if row.category != "withheld"
                    ],
                },
            )
        db.connection().execute(
            text("""UPDATE source_staged_change c SET applied_asset_id=wanted.asset,verified=true
        FROM unnest(CAST(:changes AS bigint[]),CAST(:assets AS int[]))wanted(id,asset) WHERE c.id=wanted.id"""),
            {
                "changes": [pair[0] for pair in pairs],
                "assets": [pair[1] for pair in pairs],
            },
        )
        db.commit()
        application_times.append(perf_counter() - began)
        cursor = selected[-1].key
    # No sleep, manual statistics refresh or VACUUM occurs between application and the first verification unit.
    statements = []

    def timed(_conn, _cursor, _statement, _parameters, context, _many):
        context._readiness_started = perf_counter()

    def finished(_conn, _cursor, _statement, _parameters, context, _many):
        statements.append(perf_counter() - context._readiness_started)

    bound = db.get_bind()
    event.listen(bound, "before_cursor_execute", timed)
    event.listen(bound, "after_cursor_execute", finished)
    began = perf_counter()
    units = []
    first = True
    try:
        kinds: tuple[unity_readiness.Kind, ...] = ("applied", "missing")
        for kind in kinds:
            while True:
                started = perf_counter()
                # Alternate generic/custom plans; required predicates select immutable keys before mutable status joins.
                db.execute(
                    text(
                        "SET LOCAL plan_cache_mode="
                        + ("force_generic_plan" if first else "force_custom_plan")
                    )
                )
                first = not first
                unit = unity_readiness.step(db, state, run, kind, 500)
                db.commit()
                units.append(perf_counter() - started)
                assert not unit.pending
                if unit.done:
                    break
        unity_readiness.require(db, state, run, "applied")
        unity_readiness.require(db, state, run, "missing")
        db.commit()
    finally:
        event.remove(bound, "before_cursor_execute", timed)
        event.remove(bound, "after_cursor_execute", finished)
    elapsed = perf_counter() - began
    applied = comparison_units.load(
        db, state, "applied_verification", unity_readiness.Verification
    )
    withheld_count = population // 10000 if params["withheld"] else 0
    assert (
        applied
        and applied.observations == population
        and applied.positives == population - withheld_count
        and applied.withheld == withheld_count
        and applied.done
    )
    assert max(statements) < 5 and max(units) < 5
    out = Path(os.environ["UNITY_READINESS_EVIDENCE"])
    out.mkdir(parents=True, exist_ok=True)
    result = {
        "shape": shape,
        "population": population,
        "positives": applied.positives,
        "withheld": applied.withheld,
        "all_exact_input_observations_verified": True,
        "seconds": elapsed,
        "units": len(units),
        "unit_seconds": units,
        "max_unit_seconds": max(units),
        "sql": len(statements),
        "max_statement_seconds": max(statements),
        "application_max_batch_seconds": max(application_times),
        "historical_process_peak_rss_bytes": resource.getrusage(
            resource.RUSAGE_SELF
        ).ru_maxrss
        * (1 if sys.platform == "darwin" else 1024),
        "no_manual_maintenance_or_settling": True,
        "operational_statement_timeout": "5s",
        "isolation": schema,
        "fixture_only_not_full_ingestion": True,
    }
    (out / f"fresh-{shape}-{population}.json").write_text(json.dumps(result, indent=2))
    if os.getenv("UNITY_EVIDENCE_SCALE") == "1":
        verify_evidence_scale(db, state, population, out)
    # Read-only plans are captured after the timed fresh-state pass, so diagnostics cannot warm its first units.
    plans = {}
    for name, query in [
        ("observations", unity_readiness.READY_OBSERVATIONS),
        ("changes", unity_readiness.CHANGES),
        ("missing", unity_readiness.MISSING),
    ]:
        plans[name] = db.scalar(
            text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query),
            {**params, "epoch": 1, "cursor": 0, "key": "", "limit": 500},
        )
    db.rollback()
    (out / f"plans-{shape}-{population}.json").write_text(json.dumps(plans, indent=2))
    if shape == "clean" and os.getenv("UNITY_READINESS_NEGATIVE_SCALE") == "1":
        verify_outstanding_scale(db, state, run, params, out)


def verify_outstanding_scale(db, state, run, params, output):
    # Fault injection stays in this owned schema; real worker authority is tested separately through the public scanner fixtures.
    cases = []
    for field in ["applied_asset_id", "verified"]:
        for position in [1, params["n"] // 2, params["n"]]:
            row = db.execute(
                text(
                    "SELECT c.id,c.applied_asset_id FROM source_staged_observation o JOIN source_staged_change c ON c.run_id=o.run_id AND c.epoch=o.epoch AND c.key=('o:'||o.id) COLLATE \"C\" WHERE o.run_id::bigint=:run AND o.epoch=1 AND o.identity_key=lpad(CAST(:position AS text),64,'0')"
                ),
                {**params, "position": position},
            ).one()
            db.connection().execute(
                text(
                    f"UPDATE source_staged_change SET {field}=NULL WHERE id=:id"
                    if field == "applied_asset_id"
                    else "UPDATE source_staged_change SET verified=false WHERE id=:id"
                ),
                {"id": row.id},
            )
            run.lease_token = str(uuid4())
            db.commit()
            began = perf_counter()
            durations = []
            while True:
                started = perf_counter()
                unit = unity_readiness.step(db, state, run, "applied", 500)
                db.commit()
                durations.append(perf_counter() - started)
                assert not unit.done
                if unit.pending:
                    break
            assert unit.observations == ((position - 1) // 500) * 500
            assert unit.blocked_claim_id == row.id
            assert max(durations) < 5
            cases.append(
                {
                    "field": field,
                    "position": position,
                    "blocked_claim": row.id,
                    "checked_prefix": unit.observations,
                    "pending": unit.pending,
                    "seconds": perf_counter() - began,
                    "units": len(durations),
                    "max_unit_seconds": max(durations),
                }
            )
            # Repair only the injected fault, then use a fresh attempt; no proof/cursor is manually advanced or cleared.
            db.connection().execute(
                text(f"UPDATE source_staged_change SET {field}=:value WHERE id=:id"),
                {
                    "id": row.id,
                    "value": row.applied_asset_id
                    if field == "applied_asset_id"
                    else True,
                },
            )
            db.commit()
    run.lease_token = str(uuid4())
    db.commit()
    for kind in ("applied", "missing"):
        while True:
            unit = unity_readiness.step(db, state, run, kind, 500)
            db.commit()
            assert not unit.pending
            if unit.done:
                break
    unity_readiness.require(db, state, run, "applied")
    unity_readiness.require(db, state, run, "missing")
    db.commit()
    (output / "negative-clean-605000.json").write_text(
        json.dumps(
            {
                "passed": True,
                "population": params["n"],
                "cases": cases,
                "all_faults_blocked_without_advancing_unchecked_prefix": True,
                "new_attempt_recovery_passed": True,
                "fixture_only_not_real_owner_takeover": True,
            },
            indent=2,
        )
    )


def verify_evidence_scale(db, state, population, output):
    # Validate the independent evidence reader against exact generated payloads without collecting the full inventory.
    from scripts.unity_evidence_queries import OBSERVATION_CLAIMS

    args = {
        "run": state.run_id,
        "epoch": state.epoch,
        "key": "",
        "cursor": 0,
        "limit": 500,
    }
    count = sql = 0
    durations = []
    began = perf_counter()
    while True:
        started = perf_counter()
        rows = db.execute(text(OBSERVATION_CLAIMS), args).mappings().all()
        durations.append(perf_counter() - started)
        sql += 1
        db.rollback()
        if not rows:
            break
        assert len(rows) <= 500
        for row in rows:
            count += 1
            assert row["change_id"] is not None
            assert row["identity_key"] == str(count).zfill(64)
            assert row["provider_identity"] == "scale:" + str(count)
            assert row["payload"] == {
                "name": "Col" + str(count),
                "description": "source metadata " * 32,
                "position": count,
                "nullable": True,
            }
            if row["category"] != "withheld":
                assert row["applied_asset_id"] is not None and row["verified"] is True
            else:
                assert row["applied_asset_id"] is None
        args.update(key=rows[-1]["identity_key"], cursor=rows[-1]["id"])
    assert count == population and max(durations) < 5
    (output / f"evidence-points-{population}.json").write_text(
        json.dumps(
            {
                "passed": True,
                "population": count,
                "exact_generated_metadata_and_identity_order": True,
                "seconds": perf_counter() - began,
                "statements": sql,
                "maximum_statement_seconds": max(durations),
                "maximum_rows_per_read": 500,
                "operational_statement_timeout": "5s",
                "fixture_only": True,
            },
            indent=2,
        )
    )
