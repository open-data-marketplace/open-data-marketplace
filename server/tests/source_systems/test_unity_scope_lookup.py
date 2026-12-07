"""Accepted namespace lookup stays exact and indexed when unrelated populations accumulate."""

import json
import os
from pathlib import Path

from sqlalchemy import select, text

from app.unity_catalog.sync.comparison_queries import MISSING
from app.unity_catalog.sync.staging_model import StagedDiscovery
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_comparison import comparison as comparison
from tests.source_systems.test_unity_comparison_plans import nodes


def test_missing_proof_uses_exact_indexed_population_evidence(world, tmp_path):
    # Real discovery/application creates retained missing identities; extra owned rows isolate lookup scaling.
    with provider(world) as source:
        assert scan(world).status == "succeeded"
        source["rows"][0]["table_id"] = "replacement_scope"
        run = scan(world)
        assert run.status == "succeeded" and run.assets_marked_missing == 3
        db = world[0]
        ids = [a.id for a in assets(world) if a.status == "missing"]
        state = db.get_one(StagedDiscovery, run.id)
        params = {"run": run.id, "epoch": state.epoch}
        # Copy the accepted evidence and its indexes so the planner sees noise without changing frozen input.
        db.execute(
            text(
                "CREATE TEMP TABLE scope_population "
                "(LIKE source_staged_population INCLUDING ALL) ON COMMIT DROP"
            )
        )
        db.execute(
            text(
                "INSERT INTO scope_population SELECT * FROM source_staged_population "
                "WHERE run_id=:run AND epoch=:epoch"
            ),
            params,
        )
        db.execute(
            text("""INSERT INTO scope_population
            (run_id,epoch,key,operation,catalog,schema_name,locator,kinds,status)
            SELECT :run,:epoch,md5('lookup-noise-'||n),'tables','irrelevant','schema'||n,
              'unity_catalog://noise/irrelevant/schema'||n,'["table","view","column"]'::jsonb,'complete'
            FROM generate_series(1,10000) n"""),
            params,
        )
        db.execute(text("ANALYZE scope_population"))
        locator = db.scalar(
            text(
                "SELECT locator FROM scope_population WHERE run_id=:run AND epoch=:epoch AND catalog='main' AND schema_name='sales' ORDER BY id LIMIT 1"
            ),
            params,
        )
        assert locator
        lookup = """SELECT id FROM scope_population WHERE run_id=:run AND epoch=:epoch
           AND status='complete' AND (md5(locator) IS NULL OR md5(locator)=md5(:locator))
           AND (locator IS NULL OR locator=:locator) ORDER BY id"""
        # The exact value remains authoritative and NULL root evidence remains visible, including case-distinct probes.
        for value in (locator, locator.upper()):
            expected = set(
                db.scalars(
                    text(
                        "SELECT id FROM scope_population WHERE run_id=:run AND epoch=:epoch AND status='complete' AND (locator IS NULL OR locator=:locator)"
                    ),
                    {**params, "locator": value},
                )
            )
            assert (
                set(db.scalars(text(lookup), {**params, "locator": value})) == expected
            )
        current = db.execute(
            select(StagedDiscovery).where(StagedDiscovery.run_id == run.id)
        ).scalar_one()
        assert current.finalization["required_complete"]
        # Only the lifecycle eligibility is simulated for this SELECT; no already-missing row is restored or applied twice.
        control = MISSING.replace(
            "source_staged_population", "scope_population"
        ).replace(
            "a.status IN ('active','deprecated')",
            "(a.status IN ('active','deprecated') OR a.id=ANY(:retained))",
        )
        arguments = {
            **params,
            "source": world[3].id,
            "cursor": 0,
            "window_end": 9223372036854775807,
            "limit": 100,
            "started": run.started_at,
            "all_catalogs": True,
            "catalogs": [],
            "all_schemas": True,
            "schemas": [],
            "retained": ids,
        }
        assert {r.id for r in db.execute(text(control), arguments)} == set(ids)
        plan = db.scalar(
            text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + control), arguments
        )
        # PostgreSQL renames copied indexes. The locator and catalogue keys both use md5.
        locator_index = db.execute(
            text(
                "SELECT indexname FROM pg_indexes WHERE tablename = 'scope_population' "
                "AND indexdef LIKE '%md5(locator)%' AND schemaname = "
                "(SELECT nspname FROM pg_namespace WHERE oid = pg_my_temp_schema())"
            )
        ).scalar_one()
        population_visits = sum(
            n.get("Actual Rows", 0) * n.get("Actual Loops", 0)
            for n in nodes(plan[0]["Plan"])
            if n.get("Relation Name") == "scope_population"
        )
        output = {
            "unrelated_populations": 10000,
            "missing_assets": ids,
            "population_visits": population_visits,
            "plan": plan,
        }
        Path(
            os.getenv(
                "UNITY_SCOPE_LOOKUP_PLAN_OUTPUT", str(tmp_path / "scope-lookup.json")
            )
        ).write_text(json.dumps(output, indent=2) + "\n")
        assert any(n.get("Index Name") == locator_index for n in nodes(plan[0]["Plan"]))
        assert population_visits < 100
