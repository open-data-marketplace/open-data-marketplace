"""Owned synthetic inventory/evidence measure finalization cursors without touching the benchmark."""

import json
import os
from pathlib import Path

from sqlalchemy import text

from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    extract_lineage,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_comparison import comparison as comparison
from tests.source_systems.test_unity_comparison_plans import nodes


def test_source_local_finalization_cursor_plans(world, tmp_path):
    # Retained unrelated columns/history must not force finalization to scan their full populations per unit.
    with provider(world):
        run = scan(world)
        assert extract_lineage(world).status == "succeeded"
        assert run.status == "succeeded"
        db = world[0]
        # Retained unrelated sources/runs make the generic-plan selectivity representative of a shared catalogue.
        others = [
            SourceSystem(
                code=f"cursor_other_{n}",
                name=f"Cursor other {n}",
                source_type="unity_catalog",
            )
            for n in range(10)
        ]
        histories = [
            SourceSystemSyncRun(
                source_system_id=world[3].id, trigger_type="manual", status="failed"
            )
            for _ in range(10)
        ]
        db.add_all([*others, *histories])
        db.flush()
        params = {
            "source": world[3].id,
            "run": run.id,
            "sources": [world[3].id, *[s.id for s in others]],
            "runs": [run.id, *[r.id for r in histories]],
        }
        db.execute(
            text("""INSERT INTO source_discovered_container
            (source_system_id,kind,name,canonical_identity,qualified_name,first_seen_at,last_seen_at,discovery_run_id)
            SELECT (CAST(:sources AS int[]))[n % 11 + 1],CASE WHEN n<=10000 THEN 'column' ELSE 'table' END,
              'probe'||n,'finalization-probe-'||n,'finalization-probe-'||n,now(),now(),NULL
            FROM generate_series(1,20000) n"""),
            params,
        )
        db.execute(
            text("""INSERT INTO source_staged_finalization_receipt(run_id,epoch,stage,key,done)
            SELECT :run,1,'compatibility','probe'||n,(n % 10 <> 0) FROM generate_series(1,10000) n"""),
            params,
        )
        # This synthetic plan-only population uses the fixture connection; no business mutation service or shared data is involved.
        db.connection().execute(
            text("""INSERT INTO source_lineage_observation
          (source_system_id,provider,observation_key,relationship_id,upstream_asset_id,downstream_asset_id,
           first_seen_at,last_seen_at,first_run_id,last_run_id,coverage)
          SELECT :source,'cursor_probe','probe'||n,t.relationship_id,t.upstream_asset_id,t.downstream_asset_id,
            now(),now(),:run,(CAST(:runs AS int[]))[n % 11 + 1],'partial'
          FROM (SELECT * FROM source_lineage_observation WHERE source_system_id=:source LIMIT 1) t
          CROSS JOIN generate_series(1,10000) n"""),
            params,
        )
        db.execute(
            text(
                "ANALYZE source_discovered_container, source_staged_finalization_receipt, source_lineage_observation"
            )
        )
        db.execute(text("SET LOCAL plan_cache_mode=force_generic_plan"))
        queries = {
            "coverage": (
                "SELECT id FROM source_discovered_container WHERE source_system_id=$1 AND kind::text IN ('catalog','schema','table','view') AND (kind,id)>($2,$3) ORDER BY kind,id LIMIT $4",
                world[3].id,
                "ix_discovered_container_finalize",
            ),
            "lineage": (
                "SELECT id FROM source_lineage_observation WHERE last_run_id=$1 AND id>$2 ORDER BY id LIMIT $3",
                run.id,
                "ix_lineage_observation_finalize",
            ),
            "compatibility": (
                "SELECT id FROM source_staged_finalization_receipt WHERE run_id=$1 AND epoch=1 AND stage='compatibility' AND done=false AND id>$2 ORDER BY id LIMIT $3",
                run.id,
                "ix_staged_finalization_pending",
            ),
        }
        output = {}
        for name, (query, identifier, expected) in queries.items():
            # Fixed internal identifiers and integer fixture keys keep generic-plan verification independent of input text.
            types = "int,varchar,bigint,int" if name == "coverage" else "int,bigint,int"
            values = (
                f"{int(identifier)},'',0,100"
                if name == "coverage"
                else f"{int(identifier)},0,100"
            )
            db.execute(text(f"PREPARE finalization_{name}({types}) AS {query}"))
            try:
                plan = db.scalar(
                    text(
                        f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) EXECUTE finalization_{name}({values})"
                    )
                )
            finally:
                db.execute(text(f"DEALLOCATE finalization_{name}"))
            assert plan[0]["Plan"]["Actual Rows"] == 100
            selected = {node.get("Index Name") for node in nodes(plan[0]["Plan"])}
            # PostgreSQL can prefer a clustered primary-key walk for moderately selective retained evidence.
            alternatives = (
                {expected}
                if name == "coverage"
                else {
                    expected,
                    "source_lineage_observation_pkey",
                    "source_staged_finalization_receipt_pkey",
                }
            )
            assert selected & alternatives, (name, selected)
            assert (
                sum(
                    node.get("Rows Removed by Filter", 0)
                    for node in nodes(plan[0]["Plan"])
                )
                < 2000
            )
            output[name] = plan
        output["relation_bytes"] = {
            name: db.scalar(
                text("SELECT pg_total_relation_size(:name)"), {"name": name}
            )
            for name in (
                "source_discovered_container",
                "source_staged_finalization_receipt",
                "source_lineage_observation",
            )
        }
        output["index_bytes"] = {
            index: db.scalar(text("SELECT pg_relation_size(:index)"), {"index": index})
            for index in (
                "ix_discovered_container_finalize",
                "ix_lineage_observation_finalize",
                "ix_staged_finalization_pending",
            )
        }
        Path(
            os.getenv(
                "UNITY_FINALIZATION_CURSOR_PLAN_OUTPUT", str(tmp_path / "cursors.json")
            )
        ).write_text(json.dumps(output, indent=2) + "\n")
        db.rollback()
