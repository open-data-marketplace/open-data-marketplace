"""Opt-in diagnostic clones preserve failed public evidence while measuring bounded validation."""

import json
import os
import resource
from hashlib import sha256
from pathlib import Path
from time import perf_counter

import pytest
from sqlalchemy import event, text

from app.unity_catalog.sync import identity_validation as validator
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_identity_validation import input_state

pytestmark = [
    pytestmark,
    pytest.mark.skipif(
        os.getenv("UNITY_IDENTITY_SCALE") != "1",
        reason="explicit opt-in diagnostic clone only",
    ),
]


def signature(db, table, run):
    # Hash compact immutable assertions in index order without collecting the full source inventory in Python.
    digest = sha256()
    count = 0
    rows = db.execute(
        text(
            f"SELECT identity_key,provider_identity,locator_key,locator,parent_locator,parent_identity,object_type,payload_hash FROM {table} WHERE run_id=:run AND epoch=1 ORDER BY identity_key,payload_hash"
        ),
        {"run": run},
        execution_options={"stream_results": True, "yield_per": 1000},
    )
    for row in rows:
        digest.update(json.dumps(list(row), separators=(",", ":")).encode())
        digest.update(b"\n")
        count += 1
    return {"rows": count, "sha256": digest.hexdigest()}


@pytest.mark.parametrize("population", [608242, 1000000])
def test_preserved_scale_and_million_observations(world, population):
    # The only cross-schema access is SELECT from failed run 31; writes stay in a newly owned disposable schema.
    db = world[0]
    schema = db.scalar(text("SELECT current_schema()"))
    assert schema.startswith("marketplace_fixture_")
    root = Path(os.environ["UNITY_IDENTITY_EVIDENCE"])
    root.mkdir(parents=True, exist_ok=True)
    state = input_state(world, [])
    page = db.scalar(
        text("SELECT id FROM source_staged_page WHERE run_id=:run"),
        {"run": state.run_id},
    )
    assert (
        db.scalar(text("SELECT status FROM public.source_system_sync_run WHERE id=31"))
        == "failed"
    )
    old_state = (
        db.execute(
            text(
                "SELECT epoch,phase,input_hash,dispatch FROM public.source_staged_discovery WHERE run_id=31"
            )
        )
        .mappings()
        .one()
    )
    before = signature(db, "public.source_staged_observation", 31)
    assert before["rows"] == 608242
    # Diagnostic construction is explicitly outside timing and may use a larger session-local operator budget.
    db.execute(text("SET LOCAL statement_timeout='180s'"))
    db.execute(
        text("""INSERT INTO source_staged_observation
      (run_id,source_id,epoch,page_id,identity_key,provider_identity,locator_key,locator,parent_locator,parent_identity,object_type,payload_hash,payload,availability,lineage)
      SELECT :run,:source,epoch,:page,identity_key,provider_identity,locator_key,locator,parent_locator,parent_identity,object_type,payload_hash,payload,availability,lineage
      FROM public.source_staged_observation WHERE run_id=31 AND epoch=1"""),
        {"run": state.run_id, "source": state.source_id, "page": page},
    )
    db.commit()
    cloned = signature(db, "source_staged_observation", state.run_id)
    assert cloned == before
    if population > 608242:
        db.execute(text("SET LOCAL statement_timeout='180s'"))
        db.execute(
            text("""WITH tokens AS (SELECT 'diagnostic:'||n token,'diagnostic/catalog/schema/table/column'||n locator FROM generate_series(1,:extra) n)
          INSERT INTO source_staged_observation
          (run_id,source_id,epoch,page_id,identity_key,provider_identity,locator_key,locator,object_type,payload_hash,payload,availability,lineage)
          SELECT :run,:source,1,:page,encode(sha256(convert_to(to_jsonb(token)::text,'UTF8')),'hex'),token,
          encode(sha256(convert_to(to_jsonb(locator)::text,'UTF8')),'hex'),locator,'column',md5(token),'{}'::jsonb,'[]'::jsonb,'{}'::jsonb FROM tokens"""),
            {
                "run": state.run_id,
                "source": state.source_id,
                "page": page,
                "extra": population - 608242,
            },
        )
        db.commit()
    # Diagnostic statistics setup is outside validation timing and avoids sampling full provider payloads.
    db.execute(text("SET LOCAL statement_timeout='180s'"))
    db.execute(
        text(
            "ANALYZE source_staged_observation (run_id,epoch,id,identity_key,locator_key,locator,provider_identity,payload_hash)"
        )
    )
    db.commit()
    original = Path(os.environ["UNITY_IDENTITY_ORIGINAL_SQL"]).read_text()
    # ANALYZE of the mutating legacy statement is permitted only against this disposable diagnostic clone.
    assert "source_staged_observation" in original and "public." not in original
    db.execute(text("SET LOCAL statement_timeout='60s'"))
    started = perf_counter()
    old_plan = db.scalar(
        text("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + original),
        {"run": state.run_id, "epoch": 1},
    )
    old_seconds = perf_counter() - started
    db.commit()
    assert (
        db.scalar(
            text("SELECT count(*) FROM source_staged_conflict WHERE run_id=:run"),
            {"run": state.run_id},
        )
        == 0
    )
    state.dispatch = {"enabled": True, "observation_versions": population}
    db.commit()
    counts = {"sql": 0}
    durations = []

    def executed(*_args):
        # Bounded statement count includes checkpoint and receipt persistence, excluding diagnostic setup and observers.
        counts["sql"] += 1

    event.listen(db.get_bind(), "after_cursor_execute", executed)
    started = perf_counter()
    validator.freeze(db, state)
    db.commit()
    for _ in range(3000):
        began = perf_counter()
        assert db.scalar(text("SHOW statement_timeout")) in {"5s", "5000ms"}
        v, _ = validator.step(db, state)
        db.commit()
        durations.append(perf_counter() - began)
        if v.complete:
            break
    else:
        pytest.fail("bounded validation failed to converge")
    seconds = perf_counter() - started
    event.remove(db.get_bind(), "after_cursor_execute", executed)
    assert v.identity_rows == v.locator_rows == population
    assert v.complete and v.conflicts == 0
    assert max(durations) < 5
    # Capture representative access paths at both stream starts, retaining buffers and any temporary I/O.
    plans = {}
    for column in ["identity_key", "locator_key"]:
        plans[column] = db.scalar(
            text(
                f"""EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) SELECT id,source_id,{column},provider_identity,locator FROM source_staged_observation WHERE run_id::bigint=:run AND epoch=1 AND id<=:watermark AND ({column},id)>('' COLLATE "C",0) ORDER BY {column},id LIMIT 1000"""
            ),
            {"run": state.run_id, "watermark": v.watermark},
        )
    after = signature(db, "public.source_staged_observation", 31)
    assert after == before
    result = {
        "population": population,
        "input_id": v.input_id,
        "version": v.version,
        "public_31_before": before,
        "public_31_after": after,
        "clone_before": cloned,
        "original_state": dict(old_state),
        "old_seconds": old_seconds,
        "old_plan": old_plan,
        "new_seconds": seconds,
        "units": v.units,
        "sql": counts["sql"],
        "maximum_unit_seconds": max(durations),
        "unit_seconds": durations,
        "peak_process_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "plans": plans,
        "statement_budget_seconds": 5,
        "old_diagnostic_session_budget_seconds": 60,
        "expected_conflicts": 0,
        "actual_conflicts": v.conflicts,
        "identity_rows": v.identity_rows,
        "locator_rows": v.locator_rows,
        "payloads_cloned": True,
        "isolated_schema": schema,
    }
    (root / f"scale-{population}.json").write_text(
        json.dumps(result, indent=2, default=str)
    )
