"""Growing retained staging must retain indexed, exact evidence selection."""

import pytest
from sqlalchemy import select, text

from app.unity_catalog.sync.comparison_queries import MATCH
from app.unity_catalog.sync.staging_model import StagedObservation, StagedPage
from app.unity_catalog.sync.staging_store import (
    _PAGE_IDENTITY_COUNT,
    _PAGE_PARENT_LOOKUP,
    digest,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def nodes(node):
    # Verify actual access paths, including lateral children.
    yield node
    for child in node.get("Plans", []):
        yield from nodes(child)


@pytest.mark.parametrize("latest", [{"dependencies": ["exact"]}, {}, None])
def test_lineage_exact_epoch_case_and_latest_with_large_history(
    world, monkeypatch, latest
):
    # Later rejected epochs and case-distinct locators cannot replace accepted source evidence.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    db = world[0]
    with provider(world):
        run = scan(world)
        assert run.status == "succeeded", run.error_code
    row = db.scalars(
        select(StagedObservation)
        .where(
            StagedObservation.run_id == run.id, StagedObservation.object_type == "table"
        )
        .order_by(StagedObservation.id)
    ).first()
    assert row is not None
    # Query-plan history is built in a separate mutable diagnostic run, not appended to frozen completed evidence.
    from app.source_systems.model import SourceSystemSyncRun
    from tests.source_systems.test_unity_identity_validation import input_state

    original = row
    diagnostic = input_state(world, [])
    run = db.get_one(SourceSystemSyncRun, diagnostic.run_id)
    page = db.scalar(select(StagedPage).where(StagedPage.run_id == run.id))
    assert page is not None
    row = StagedObservation(
        run_id=run.id,
        source_id=original.source_id,
        epoch=1,
        page_id=page.id,
        identity_key=original.identity_key,
        provider_identity=original.provider_identity,
        locator_key=original.locator_key,
        locator=original.locator,
        parent_locator=original.parent_locator,
        parent_identity=original.parent_identity,
        object_type=original.object_type,
        payload_hash=original.payload_hash,
        payload=original.payload,
        availability=original.availability,
        lineage=original.lineage,
    )
    db.add(row)
    db.commit()
    # Only the fixture-owned schema receives synthetic retained receipts.
    db.execute(
        text("""INSERT INTO source_staged_page
      (run_id,population_id,epoch,ordinal,request_hash,content_hash,observed,replayed,lineage)
      SELECT :run,:population,:epoch,n,md5(n::text),md5(n::text),0,0,
      jsonb_build_object('unrelated/'||n,jsonb_build_object('value',n))
      FROM generate_series(10000,20000) n"""),
        {"run": run.id, "population": page.population_id, "epoch": row.epoch},
    )
    for ordinal, epoch, locator, evidence in [
        (20001, row.epoch, row.locator, latest),
        (20002, row.epoch, row.locator.upper(), {"wrong": "case"}),
        (20003, row.epoch + 1, row.locator, {"wrong": "epoch"}),
    ]:
        db.add(
            StagedPage(
                run_id=run.id,
                population_id=page.population_id,
                epoch=epoch,
                ordinal=ordinal,
                request_hash=digest(ordinal),
                content_hash=digest(ordinal),
                observed=0,
                replayed=0,
                lineage={locator: evidence},
            )
        )
    db.commit()
    db.execute(text("ANALYZE source_staged_page"))
    params = {
        "run": run.id,
        "epoch": row.epoch,
        "source": row.source_id,
        "cursor": 0,
        "limit": 500,
        "kinds": ["table", "view"],
    }
    actual = db.execute(text(MATCH), params).mappings().all()
    assert next(v for v in actual if v["id"] == row.id)["collected_lineage"] == latest
    plan = db.scalar(text("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + MATCH), params)
    assert plan is not None
    paths = list(nodes(plan[0]["Plan"]))
    # A tiny fixture may prefer one sequential pass; never force a planner choice merely to label it indexed.
    assert all(
        n.get("Actual Loops", 1) == 1
        for n in paths
        if n.get("Relation Name") == "source_staged_page"
    )
    assert not any(
        n.get("Relation Name") == "source_staged_page"
        and n.get("Scan Direction") == "Backward"
        for n in paths
    )
    # Missing point keys must not inflate counters; a case-distinct parent stays absent.
    assert (
        db.scalar(
            _PAGE_IDENTITY_COUNT,
            {
                "run": run.id,
                "epoch": row.epoch,
                "identities": [row.identity_key, digest("absent")],
            },
        )
        == 1
    )
    parent_params = {
        "run": run.id,
        "epoch": row.epoch,
        "keys": [row.locator_key, row.locator_key],
        "names": [row.locator, row.locator.upper()],
        "maximum": 3,
    }
    assert db.execute(_PAGE_PARENT_LOOKUP, parent_params).all() == [
        (row.locator, row.provider_identity)
    ]


def test_growing_run_point_probes_do_not_depend_on_fresh_statistics(
    world, monkeypatch, tmp_path
):
    # Real discovery appends pages faster than auto-analyze; stale tiny-run statistics must not amplify each miss.
    import json

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    db = world[0]
    with provider(world):
        run = scan(world)
        assert run.status == "succeeded", run.error_code
    row = db.scalars(
        select(StagedObservation).where(StagedObservation.run_id == run.id)
    ).first()
    assert row is not None
    # Freeze only this disposable schema's small-population statistics, then grow without maintenance or cost overrides.
    db.execute(text("ANALYZE source_staged_observation"))
    from app.source_systems.jobs import enqueue_source_sync
    from app.source_systems.progress import cancel_scan
    from app.unity_catalog.sync.staging_model import StagedDiscovery, StagedPopulation

    # The next run is absent from these statistics, just as a fresh concurrent discovery generation is.
    run = enqueue_source_sync(world[3], db)
    db.commit()
    cancel_scan(world[3].id, run.id, db, world[2])
    db.add(
        StagedDiscovery(
            run_id=run.id,
            source_id=row.source_id,
            input_hash=digest("growth"),
            scope={},
        )
    )
    db.flush()
    population = StagedPopulation(
        run_id=run.id,
        epoch=row.epoch,
        key=digest("growth"),
        operation="tables",
        kinds=["table"],
    )
    db.add(population)
    db.flush()
    receipt = StagedPage(
        run_id=run.id,
        population_id=population.id,
        epoch=row.epoch,
        ordinal=0,
        request_hash=digest("growth"),
        content_hash=digest("growth"),
        observed=100000,
        replayed=0,
        lineage={},
    )
    db.add(receipt)
    db.flush()
    # Large private fixture construction is outside operational point-probe measurements.
    deadline = db.scalar(text("SHOW statement_timeout"))
    db.execute(text("SET LOCAL statement_timeout='180s'"))
    db.execute(
        text("""INSERT INTO source_staged_observation
      (run_id,source_id,epoch,page_id,identity_key,provider_identity,locator_key,locator,object_type,payload_hash,payload,availability,lineage)
      SELECT :growing,source_id,epoch,:page,md5(n::text)||md5(n::text),'synthetic/'||n,
        md5(n::text)||md5(n::text),'synthetic/'||n,'column',payload_hash,payload,availability,lineage
      FROM source_staged_observation CROSS JOIN generate_series(1,100000) n WHERE id=:id"""),
        {"id": row.id, "growing": run.id, "page": receipt.id},
    )
    db.execute(
        text("SELECT set_config('statement_timeout',:deadline,true)"),
        {"deadline": deadline},
    )
    db.commit()
    missing = [digest(f"missing-{n}") for n in range(6)]
    queries = [
        (
            _PAGE_IDENTITY_COUNT,
            {"run": run.id, "epoch": row.epoch, "identities": missing},
        ),
        (
            _PAGE_PARENT_LOOKUP,
            {
                "run": run.id,
                "epoch": row.epoch,
                "keys": missing,
                "names": [f"missing-{n}" for n in range(6)],
                "maximum": 10001,
            },
        ),
    ]
    from sqlalchemy import func

    common = (StagedObservation.run_id == run.id, StagedObservation.epoch == row.epoch)
    old_queries = [
        select(func.count(func.distinct(StagedObservation.identity_key))).where(
            *common, StagedObservation.identity_key.in_(missing)
        ),
        select(
            StagedObservation.locator,
            func.coalesce(
                StagedObservation.provider_identity, StagedObservation.locator
            ),
        )
        .where(
            *common,
            StagedObservation.locator_key.in_(missing),
            StagedObservation.locator.in_([f"missing-{n}" for n in range(6)]),
        )
        .limit(10001),
    ]
    for index, (query, params) in enumerate(queries):
        # Keep original plans as evidence; speed comparisons must account for cache/order effects.
        compiled = old_queries[index].compile(
            dialect=db.get_bind().dialect, compile_kwargs={"render_postcompile": True}
        )
        original = (
            db.connection()
            .exec_driver_sql(
                "EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + str(compiled),
                compiled.params,
            )
            .scalar_one()
        )
        (tmp_path / f"growing-original-{index}.json").write_text(
            json.dumps(original, indent=2)
        )
        plan = db.scalar(
            text("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + query.text), params
        )
        assert plan is not None
        paths = list(nodes(plan[0]["Plan"]))
        scans = [
            n for n in paths if n.get("Relation Name") == "source_staged_observation"
        ]
        assert scans and all("Index" in n["Node Type"] for n in scans)
        assert sum(n.get("Rows Removed by Filter", 0) for n in scans) < 100
        (tmp_path / f"growing-point-{index}.json").write_text(
            json.dumps(plan, indent=2)
        )
