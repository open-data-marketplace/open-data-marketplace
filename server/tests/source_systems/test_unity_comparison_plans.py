"""Owned synthetic populations measure comparison; the shared reference workload is untouched."""

import cProfile
import json
import os
import resource
import sys
import tracemalloc
from pathlib import Path
from time import perf_counter

import pytest
from sqlalchemy import func, select, text

from app.unity_catalog.sync import comparison as module
from app.unity_catalog.sync.comparison_queries import MATCH, MISSING
from app.unity_catalog.sync.staging_model import StagedChange, StagedObservation
from app.unity_catalog.sync.staging_store import StagingStore, digest
from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_durable_staging import CrashedWorker

SEED = r"""
WITH template AS (
 SELECT a.*, o.page_id,o.parent_locator,o.parent_identity,o.payload,o.availability,o.lineage,
   o.provider_identity old_token
 FROM asset a JOIN source_staged_observation o ON o.provider_identity=a.external_id COLLATE "C"
 WHERE o.run_id=:run AND o.epoch=:epoch AND o.object_type='column' AND o.payload #>> '{metadata_json,column_id}' IS NOT NULL
 ORDER BY o.id LIMIT 1
), prepared AS (
 SELECT template.*, n,
  'Probe'||n new_name, parent_locator||'/Probe'||n new_locator,
  'uc:column:name:'||encode(sha256(convert_to(parent_identity,'UTF8')||decode('00','hex')||convert_to('Probe'||n,'UTF8')),'hex') token
 FROM template CROSS JOIN generate_series(1,:population) n
), staged AS (
 INSERT INTO source_staged_observation
 (run_id,source_id,epoch,page_id,identity_key,provider_identity,locator_key,locator,parent_locator,parent_identity,object_type,payload_hash,payload,availability,lineage)
 SELECT :run,:source,:epoch,page_id,
  encode(sha256(convert_to(to_jsonb(token)::text,'UTF8')),'hex'),token,
  encode(sha256(convert_to(to_jsonb(new_locator)::text,'UTF8')),'hex'),new_locator,parent_locator,parent_identity,'column',
  encode(sha256(convert_to(to_jsonb(new_locator)::text,'UTF8')),'hex'),
  payload||jsonb_build_object('name',new_name,'external_id',token,'external_qualified_name',new_locator,
    'metadata_json',(payload->'metadata_json')||jsonb_build_object('column_id',NULL::text)),availability,lineage
 FROM prepared RETURNING id
)
INSERT INTO asset (asset_type_id,source_system_id,origin,name,external_id,external_qualified_name,metadata_json,first_discovered_at,last_seen_at)
SELECT asset_type_id,:source,'discovered',new_name,token,new_locator,
 jsonb_set(jsonb_set(metadata_json,'{_source_sync,identity_base}',to_jsonb(token)),
  '{_source_sync,properties,column_id}','null'::jsonb),first_discovered_at,last_seen_at
FROM prepared WHERE n<=:matched
"""


def nodes(node):
    # Plans are inspected recursively, including lateral, bitmap and anti-join children.
    yield node
    for child in node.get("Plans", []):
        yield from nodes(child)


class PlanAssertion(BaseException):
    # Assertions from this measurement must escape the scanner's intentional exception sanitization.
    pass


@pytest.mark.parametrize(
    "population",
    [
        int(value)
        for value in os.getenv("UNITY_COMPARISON_POPULATIONS", "20000").split(",")
    ],
)
def test_indexed_matching_and_bounded_comparison_memory(
    world, monkeypatch, tmp_path, population
):
    # Only owned schemas receive synthetic SQL fixtures; no source registrations or benchmark data are changed.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_BATCH_SIZE", "500")
    # Larger runs are explicitly opted into disposable schemas; production evidence quotas are not changed.
    assert population in {20000, 250000, 1000000}
    matched = population // 2 if population == 20000 else population
    monkeypatch.setenv("UNITY_STAGING_MAX_OBSERVATIONS", str(population + 1000))
    monkeypatch.setenv("UNITY_STAGING_MAX_RUN_BYTES", str(16 * 1024**3))
    monkeypatch.setenv("UNITY_STAGING_MAX_TOTAL_BYTES", str(32 * 1024**3))
    real_calculate, real_insert = module.calculate, module._insert
    batches = []

    def bounded_insert(db, records):
        # Record the actual write chunk bound without replacing SQL execution.
        batches.append(len(records))
        return real_insert(db, records)

    monkeypatch.setattr(module, "_insert", bounded_insert)
    output = {"synthetic_observations": population, "synthetic_assets": matched}

    real_barrier = StagingStore._validate_keys

    def prepare(store, db, state):
        # Synthetic diagnostic growth belongs before the real freeze, never in already accepted input.
        assert db.scalar(text("SELECT current_schema()")).startswith(
            "marketplace_fixture_"
        )
        # Fixture construction is not a scanner unit; restore the normal statement deadline before validation.
        deadline = db.scalar(text("SHOW statement_timeout"))
        db.execute(text("SET LOCAL statement_timeout='180s'"))
        params = {
            "run": state.run_id,
            "epoch": state.epoch,
            "source": store.context.source_id,
            "population": population,
            "matched": matched,
        }
        template_id = db.scalar(
            text(
                "SELECT a.id FROM asset a JOIN source_staged_observation o ON o.provider_identity=a.external_id COLLATE \"C\" WHERE o.run_id=:run AND o.object_type='column' AND o.payload #>> '{metadata_json,column_id}' IS NOT NULL ORDER BY o.id LIMIT 1"
            ),
            params,
        )
        db.connection().execute(text(SEED), params)
        # Bulk fixture growth must invalidate tiny-table FK lookup plans before copying its typed values.
        db.execute(text("ANALYZE asset"))
        db.connection().execute(
            text("""INSERT INTO asset_attribute_value
         (asset_id,attribute_type_id,asset_type_id,data_type,position,value_string,value_text,value_integer,value_decimal,value_boolean,value_date,value_datetime,value_json)
         SELECT a.id,v.attribute_type_id,v.asset_type_id,v.data_type,v.position,v.value_string,v.value_text,v.value_integer,v.value_decimal,v.value_boolean,v.value_date,v.value_datetime,v.value_json
         FROM asset a CROSS JOIN asset_attribute_value v WHERE a.source_system_id=:source AND a.name COLLATE "C" LIKE 'Probe%' AND v.asset_id=:template"""),
            {"source": store.context.source_id, "template": template_id},
        )
        if population > 20000:
            # Large target populations include real containment rows, not just bare Asset identifiers.
            db.connection().execute(
                text("""INSERT INTO asset_relationship
            (relationship_type_id,source_asset_id,target_asset_id,metadata_json)
            SELECT r.relationship_type_id,r.source_asset_id,a.id,r.metadata_json
            FROM asset a CROSS JOIN (SELECT * FROM asset_relationship WHERE target_asset_id=:template LIMIT 1) r
            WHERE a.source_system_id=:source AND a.name COLLATE "C" LIKE 'Probe%'"""),
                {"source": store.context.source_id, "template": template_id},
            )
        logical_bytes = db.scalar(
            text(
                "SELECT coalesce(sum(octet_length(to_jsonb(o)::text)+512),0) FROM source_staged_observation o WHERE run_id=:run AND epoch=:epoch AND payload->>'name' LIKE 'Probe%'"
            ),
            params,
        )
        store._reserve(db, state, int(logical_bytes), population, pages=0)
        db.execute(
            text("SELECT set_config('statement_timeout',:deadline,true)"),
            {"deadline": deadline},
        )
        barrier_started = perf_counter()
        real_barrier(store, db, state)
        output["identity_freeze_seconds"] = perf_counter() - barrier_started
        # Representative owned fixture statistics, not planner-cost overrides or developer catalogue maintenance.
        db.execute(
            text(
                "ANALYZE asset,asset_attribute_value,source_staged_observation,source_staged_change"
            )
        )
        # Compare the former parent predicate with the exact indexed predicate on the same populated fixture.
        parent = db.scalar(
            text(
                "SELECT locator FROM source_staged_observation WHERE run_id=:run AND object_type='table' ORDER BY id LIMIT 1"
            ),
            params,
        )
        parent_sql = "SELECT locator,coalesce(provider_identity,locator) FROM source_staged_observation WHERE run_id=:run AND epoch=:epoch AND locator IN (:parent) LIMIT 10001"
        parent_params = {**params, "parent": parent, "key": digest(parent)}
        indexed_sql = parent_sql.replace(
            "AND locator IN", "AND locator_key=:key AND locator IN"
        )
        output["parent_lookup_before"] = db.scalar(
            text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + parent_sql),
            parent_params,
        )
        output["parent_lookup_after"] = db.scalar(
            text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + indexed_sql),
            parent_params,
        )
        assert (
            db.execute(text(parent_sql), parent_params).all()
            == db.execute(text(indexed_sql), parent_params).all()
        )
        assert any(
            n.get("Index Name") == "ix_staged_observation_locator"
            for n in nodes(output["parent_lookup_after"][0]["Plan"])
        )

    def measured(store):
        # Actual comparison starts only after the newly constructed input passes the global validator.
        tracemalloc.start()
        started = perf_counter()
        usage = resource.getrusage(resource.RUSAGE_SELF)
        measurement = module.current_scan.get()
        sql_before = dict(measurement.database) if measurement is not None else {}
        # Profiling is an explicit isolated diagnostic and must never be confused with benchmark latency.
        profile = cProfile.Profile() if os.getenv("UNITY_COMPARISON_PROFILE") else None
        if profile is not None:
            profile.enable()
        try:
            real_calculate(store)
            output.update(
                seconds=perf_counter() - started,
                python_peak_bytes=tracemalloc.get_traced_memory()[1],
                process_peak_rss_bytes=resource.getrusage(
                    resource.RUSAGE_SELF
                ).ru_maxrss
                * (1 if sys.platform == "darwin" else 1024),
                comparison_cpu_seconds=(
                    resource.getrusage(resource.RUSAGE_SELF).ru_utime
                    - usage.ru_utime
                    + resource.getrusage(resource.RUSAGE_SELF).ru_stime
                    - usage.ru_stime
                ),
                comparison_database={
                    key: value - sql_before.get(key, 0)
                    for key, value in measurement.database.items()
                }
                if measurement is not None
                else {},
            )
        finally:
            if profile is not None:
                profile.disable()
                profile.dump_stats(os.environ["UNITY_COMPARISON_PROFILE"])
            tracemalloc.stop()
        with store.transaction() as (db, run):
            from app.unity_catalog.sync.staging_model import StagedDiscovery

            state = db.get_one(StagedDiscovery, run.id)
            params = {
                "run": run.id,
                "epoch": state.epoch,
                "source": store.context.source_id,
                "cursor": 0,
                "window_end": 9223372036854775807,
                "limit": 500,
                "kinds": ["column"],
                "started": store.context.started_at,
                "all_catalogs": True,
                "catalogs": [],
                "all_schemas": True,
                "schemas": [],
            }
            output["matching"] = db.scalar(
                text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + MATCH), params
            )
            first_new = db.scalar(
                text(
                    "SELECT id FROM source_staged_observation WHERE run_id=:run AND epoch=:epoch AND payload->>'name'=:probe"
                ),
                {**params, "probe": f"Probe{min(matched + 1, population)}"},
            )
            output["new_matching"] = db.scalar(
                text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + MATCH),
                {**params, "cursor": first_new - 1},
            )
            output["missing"] = db.scalar(
                text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + MISSING), params
            )
            output["observation_retention"] = db.scalar(
                text(
                    "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT id FROM source_staged_change WHERE observation_id=:id"
                ),
                {"id": first_new},
            )
            # Classification must resolve only this inserted unit, never repeatedly scan all prior change rows.
            ids = list(
                db.scalars(
                    text(
                        "SELECT id FROM source_staged_change WHERE run_id=:run AND epoch=:epoch ORDER BY id DESC LIMIT 500"
                    ),
                    params,
                )
            )
            output["classification_selection_before"] = db.scalar(
                text(
                    "EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) SELECT id FROM source_staged_change WHERE run_id=:run AND epoch=:epoch AND category='pending'"
                ),
                params,
            )
            output["classification_selection_after"] = db.scalar(
                text("""EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON)
            WITH batch AS MATERIALIZED (SELECT id FROM source_staged_change WHERE id=ANY(:ids))
            SELECT ch.id FROM source_staged_change ch JOIN batch proof ON ch.id=proof.id"""),
                {"ids": ids},
            )
            assert output["classification_selection_after"][0]["Plan"][
                "Actual Rows"
            ] == len(ids)
            assert all(
                n["Node Type"] != "Seq Scan"
                for n in nodes(output["classification_selection_after"][0]["Plan"])
                if n.get("Relation Name") == "source_staged_change"
            )
            output["summary"] = state.comparison
            output["change_table_bytes"] = db.scalar(
                text("SELECT pg_total_relation_size('source_staged_change')")
            )
            output["observation_table_bytes"] = db.scalar(
                text("SELECT pg_total_relation_size('source_staged_observation')")
            )
            output["relation_bytes"] = {
                name: db.scalar(
                    text("SELECT pg_total_relation_size(:name)"), {"name": name}
                )
                for name in (
                    "asset",
                    "asset_attribute_value",
                    "asset_relationship",
                    "source_staged_observation",
                    "source_staged_change",
                )
            }
            output["max_chunk"] = max(batches)
            output["matched_assets"] = db.scalar(
                select(func.count())
                .select_from(StagedChange)
                .where(
                    StagedChange.run_id == run.id,
                    StagedChange.matched_asset_id.is_not(None),
                )
            )
            assert output["matched_assets"] == matched + first.assets_discovered
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(StagedObservation)
                    .where(StagedObservation.run_id == run.id)
                )
                == population + first.assets_discovered
            )
        destination = Path(
            os.getenv("UNITY_COMPARISON_PLAN_OUTPUT", str(tmp_path / "plans.json"))
        )
        destination.write_text(json.dumps(output, indent=2, default=str) + "\n")
        assert output["max_chunk"] <= 500
        assert output["python_peak_bytes"] < 64 * 1024 * 1024
        asset_nodes = [
            n
            for n in nodes(output["matching"][0]["Plan"])
            if n.get("Relation Name") == "asset"
        ]
        assert asset_nodes and all(n["Node Type"] != "Seq Scan" for n in asset_nodes)
        selected = {n.get("Index Name") for n in nodes(output["matching"][0]["Plan"])}
        assert "uq_asset_source_external_id" in selected
        assert "ix_asset_source_locator_c" in selected
        assert "ix_asset_source_external_id_c" in selected
        assert any(
            n.get("Index Name") == "ix_staged_change_observation"
            for n in nodes(output["observation_retention"][0]["Plan"])
        )
        negative = [
            n
            for n in nodes(output["new_matching"][0]["Plan"])
            if n.get("Relation Name") == "asset"
        ]
        assert negative and all(n["Node Type"] != "Seq Scan" for n in negative)
        # Positive matches are subtracted once before absence authority; a one-run fixture may correctly prefer one sequential pass.
        absence_matches = [
            n
            for n in nodes(output["missing"][0]["Plan"])
            if n.get("Relation Name") == "source_staged_change"
        ]
        assert absence_matches and all(
            n.get("Actual Loops", 0) <= 500 for n in absence_matches
        )
        # Parameterized target probes remain within the selected window; no run-wide EXCEPT/materialization is permitted.
        assert not any(
            n["Node Type"] == "SetOp" for n in nodes(output["missing"][0]["Plan"])
        )
        assert any(
            n.get("Index Name") == "ix_staged_change_accepted_targets"
            for n in absence_matches
        )
        legacy_nodes = [
            n
            for n in nodes(output["new_matching"][0]["Plan"])
            if n.get("Index Name") == "ix_asset_source_external_id_c"
        ]
        assert population != 20000 or (
            legacy_nodes
            and legacy_nodes[0]["Actual Loops"] > 0
            and legacy_nodes[0]["Shared Hit Blocks"] > 0
        )
        output["postgresql"] = db.bind.dialect.server_version_info
        destination = Path(
            os.getenv("UNITY_COMPARISON_PLAN_OUTPUT", str(tmp_path / "plans.json"))
        )
        destination.write_text(json.dumps(output, indent=2, default=str) + "\n")
        raise CrashedWorker()

    def checked_measurement(store):
        # Preserve full fixture failures without turning a failed assertion into a sanitized scan result.
        try:
            measured(store)
        except Exception as error:
            raise PlanAssertion() from error

    with provider(world):
        first = scan(world)
        assert first.status == "succeeded"
        batches.clear()
        monkeypatch.setattr(StagingStore, "_validate_keys", prepare)
        monkeypatch.setattr(module, "calculate", checked_measurement)
        with pytest.raises(CrashedWorker):
            from app.source_systems.sync_service import run_source_system_sync

            # Bounded validation can yield; resume the existing parent rather than creating another scan.
            result = scan(world)
            for _ in range(3000):
                if result.status != "queued":
                    break
                result = run_source_system_sync(result.id, session_factory=world[1])
            else:
                raise AssertionError("validation did not converge")
