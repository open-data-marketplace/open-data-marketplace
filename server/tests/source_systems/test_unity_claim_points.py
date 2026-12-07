"""Canonical claim links stay unique indexed points when current-run statistics are absent."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.unity_catalog.sync.comparison_units import OBSERVATIONS
from app.unity_catalog.sync.readiness import READY_OBSERVATIONS
from scripts.unity_evidence_queries import OBSERVATION_CLAIMS
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_identity_validation import input_state


def populate(db, state, count):
    # Synthetic claims belong only to this disposable schema and need no provider or Marketplace Asset writes.
    page = db.scalar(
        text("SELECT id FROM source_staged_page WHERE run_id=:run"),
        {"run": state.run_id},
    )
    args = {
        "run": state.run_id,
        "source": state.source_id,
        "page": page,
        "count": count,
    }
    db.connection().execute(
        text("""INSERT INTO source_staged_observation(run_id,source_id,epoch,page_id,identity_key,locator_key,locator,object_type,payload_hash,payload,availability,lineage)
    SELECT :run,:source,1,:page,lpad(n::text,64,'0'),lpad(n::text,64,'0'),'unity_catalog://planner/'||n,'table',repeat('a',64),'{}','[]','{}' FROM generate_series(1,:count)n"""),
        args,
    )
    db.connection().execute(
        text("""INSERT INTO source_staged_change(run_id,epoch,key,observation_id,locator,category,reason,fingerprint_version,facts,target_state)
    SELECT :run,1,'o:'||id,id,locator,'withheld','policy_excluded',1,'{}','{}' FROM source_staged_observation WHERE run_id=:run"""),
        args,
    )
    db.commit()


def nodes(value):
    # Plans are trees; inspect every child rather than relying on a top-level node name.
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from nodes(child)


@pytest.mark.parametrize(
    "query", [OBSERVATIONS, READY_OBSERVATIONS, OBSERVATION_CLAIMS]
)
@pytest.mark.parametrize("mode", ["force_custom_plan", "force_generic_plan"])
def test_stale_run_statistics_cannot_choose_run_wide_claim_probes(world, query, mode):
    # Analyze only the old fixture, then introduce a new run; maintenance is deliberately unavailable for its fresh claims.
    db = world[0]
    old = input_state(world, [])
    populate(db, old, 20000)
    db.execute(text("ANALYZE source_staged_change"))
    db.execute(text("ANALYZE source_staged_observation"))
    db.commit()
    current = input_state(world, [])
    populate(db, current, 2)
    prepared = query
    for name, slot in [
        (":run", "$1"),
        (":epoch", "$2"),
        (":key", "$3"),
        (":cursor", "$4"),
        (":limit", "$5"),
    ]:
        prepared = prepared.replace(name, slot)
    db.execute(text("SET LOCAL plan_cache_mode=" + mode))
    db.execute(
        text("PREPARE claim_point(bigint,integer,text,bigint,integer) AS " + prepared)
    )
    try:
        plan = db.scalar(
            text(
                f"EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) EXECUTE claim_point({int(current.run_id)},1,'',0,2)"
            )
        )
    finally:
        db.execute(text("DEALLOCATE claim_point"))
    points = [
        node
        for node in nodes(plan)
        if node.get("Index Name") == "uq_staged_observation_claim"
    ]
    assert points and all(node["Actual Rows"] <= 1 for node in points)
    assert plan[0]["Plan"]["Actual Rows"] == 2
    assert plan[0]["Execution Time"] < 5000


def test_canonical_claim_cannot_be_duplicated_in_another_run(world):
    # An observation ID owns one canonical assertion globally; malformed foreign-run links cannot hide duplicate membership.
    db = world[0]
    first = input_state(world, [])
    populate(db, first, 1)
    second = input_state(world, [])
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.connection().execute(
                text("""INSERT INTO source_staged_change(run_id,epoch,key,observation_id,locator,category,reason,fingerprint_version,facts,target_state)
            SELECT :other,epoch,key,observation_id,locator,category,reason,fingerprint_version,facts,target_state FROM source_staged_change WHERE run_id=:run"""),
                {"other": second.run_id, "run": first.run_id},
            )
    assert db.scalar(text("SELECT 1")) == 1


@pytest.mark.parametrize("foreign_scope", [False, True])
def test_point_links_equal_previous_query_without_adopting_foreign_claims(
    world, foreign_scope
):
    # Preserve the previous lookup as a tiny read-only oracle; neither query applies Assets.
    previous = """WITH chosen AS MATERIALIZED (
      SELECT id,identity_key FROM source_staged_observation WHERE run_id::bigint=:run AND epoch=:epoch
       AND (identity_key,id)>(:key COLLATE "C",:cursor) ORDER BY identity_key,id LIMIT :limit)
      SELECT o.id observation_id,o.identity_key,ch.* FROM chosen o LEFT JOIN LATERAL (
       SELECT id change_id,key,observation_id linked_observation,category,facts,matched_asset_id
       FROM source_staged_change WHERE run_id=:run AND epoch=:epoch
        AND key=('o:'||o.id::text) COLLATE "C" AND observation_id=o.id LIMIT 1
      )ch ON true ORDER BY o.identity_key,o.id,ch.change_id"""
    db = world[0]
    other = input_state(world, [])
    current = input_state(world, [])
    populate(db, current, 5)
    if foreign_scope:
        # A malformed row can exist only before the completion freeze; both lookups must reject its ownership.
        db.connection().execute(
            text("UPDATE source_staged_change SET run_id=:other WHERE run_id=:run"),
            {"other": other.run_id, "run": current.run_id},
        )
        db.commit()
    args = {"run": current.run_id, "epoch": 1, "key": "", "cursor": 0, "limit": 2}
    fields = [
        "observation_id",
        "identity_key",
        "change_id",
        "key",
        "linked_observation",
        "category",
        "facts",
        "matched_asset_id",
    ]
    for query in [OBSERVATIONS, READY_OBSERVATIONS]:
        actual = [
            {field: row[field] for field in fields}
            for row in db.execute(text(query), args).mappings()
        ]
        expected = [dict(row) for row in db.execute(text(previous), args).mappings()]
        assert actual == expected
        assert all((row["change_id"] is None) is foreign_scope for row in actual)


@pytest.mark.parametrize("mode", ["force_custom_plan", "force_generic_plan"])
def test_missing_range_is_ordered_before_live_target_checks_with_stale_statistics(
    world, mode
):
    # Missing candidates use a separate immutable namespace and ordered index; pending lifecycle is never a selection filter.
    from app.unity_catalog.sync.readiness import MISSING

    db = world[0]
    old = input_state(world, [])
    insert = """INSERT INTO source_staged_change(run_id,epoch,key,matched_asset_id,locator,category,reason,fingerprint_version,facts,target_state)
      SELECT :run,1,'a:'||n,n,'unity_catalog://planner/missing/'||n,'potentially_missing','fixture',1,'{}','{}' FROM generate_series(1,:n)n"""
    db.connection().execute(text(insert), {"run": old.run_id, "n": 20000})
    db.commit()
    db.execute(text("ANALYZE source_staged_change"))
    db.commit()
    current = input_state(world, [])
    db.connection().execute(text(insert), {"run": current.run_id, "n": 5})
    db.commit()
    prepared = MISSING
    for name, slot in [
        (":run", "$1"),
        (":epoch", "$2"),
        (":key", "$3"),
        (":limit", "$4"),
    ]:
        prepared = prepared.replace(name, slot)
    db.execute(text("SET LOCAL plan_cache_mode=" + mode))
    db.execute(
        text("PREPARE missing_point(bigint,integer,text,integer) AS " + prepared)
    )
    try:
        plan = db.scalar(
            text(
                f"EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) EXECUTE missing_point({int(current.run_id)},1,'',2)"
            )
        )
    finally:
        db.execute(text("DEALLOCATE missing_point"))
    ranges = [
        node
        for node in nodes(plan)
        if node.get("Index Name") == "ix_staged_missing_claim_key"
    ]
    assert ranges and all(node["Actual Rows"] <= 2 for node in ranges)
    assert plan[0]["Plan"]["Actual Rows"] == 2


def test_evidence_points_match_old_query_and_expose_missing_claims(world):
    # Independent expected metadata is unchanged; the verifier must retain missing links rather than silently skip observations.
    db = world[0]
    state = input_state(world, [])
    populate(db, state, 3)
    params = {"run": state.run_id, "epoch": 1, "key": "", "cursor": 0, "limit": 10}
    old = (
        db.execute(
            text("""SELECT o.id,o.locator,o.provider_identity,o.object_type,o.parent_locator,o.parent_identity,o.payload,o.payload_hash,c.category,c.reason,c.matched_asset_id,c.applied_asset_id,c.verified
        FROM source_staged_observation o JOIN source_staged_change c ON c.observation_id=o.id AND c.key=('o:'||o.id::text) COLLATE "C" AND c.run_id=:run AND c.epoch=:epoch
        WHERE o.run_id=:run AND o.epoch=:epoch ORDER BY o.identity_key,o.id"""),
            params,
        )
        .mappings()
        .all()
    )
    current = db.execute(text(OBSERVATION_CLAIMS), params).mappings().all()
    assert [dict(row) for row in old] == [
        {key: row[key] for key in old[0]} for row in current
    ]
    missing = current[1]["id"]
    db.connection().execute(
        text("DELETE FROM source_staged_change WHERE observation_id=:id"),
        {"id": missing},
    )
    rows = db.execute(text(OBSERVATION_CLAIMS), params).mappings().all()
    assert len(rows) == 3
    assert [row["id"] for row in rows if row["change_id"] is None] == [missing]


@pytest.mark.parametrize("foreign", [False, True])
def test_evidence_points_reject_foreign_scope(world, foreign):
    # Global observation points cannot authorize a claim from another run or abandoned epoch.
    db = world[0]
    state = input_state(world, [])
    populate(db, state, 1)
    other = input_state(world, [])
    db.connection().execute(
        text(
            "UPDATE source_staged_change SET run_id=:owner,epoch=:epoch WHERE run_id=:run"
        ),
        {
            "owner": other.run_id if foreign else state.run_id,
            "epoch": 1 if foreign else 2,
            "run": state.run_id,
        },
    )
    rows = (
        db.execute(
            text(OBSERVATION_CLAIMS),
            {"run": state.run_id, "epoch": 1, "key": "", "cursor": 0, "limit": 10},
        )
        .mappings()
        .all()
    )
    assert len(rows) == 1 and rows[0]["change_id"] is None


@pytest.mark.parametrize("mode", ["force_custom_plan", "force_generic_plan"])
def test_clock_evidence_uses_committed_target_points(world, mode):
    # Operational clock checks must not repeatedly scan a new run or count uncommitted provisional matches.
    from scripts.unity_evidence_queries import OBSERVED_TARGETS

    db = world[0]
    old = input_state(world, [])
    populate(db, old, 20000)
    db.execute(text("ANALYZE source_staged_change"))
    db.commit()
    state = input_state(world, [])
    populate(db, state, 2)
    from app.assets.model import Asset

    target = Asset(
        asset_type_id=db.scalar(text("SELECT id FROM asset_type WHERE code='table'")),
        source_system_id=state.source_id,
        origin="discovered",
        name="Clock evidence",
        external_id="clock-evidence",
    )
    db.add(target)
    db.flush()
    asset = target.id
    claim = db.scalar(
        text("SELECT min(id) FROM source_staged_change WHERE run_id=:run"),
        {"run": state.run_id},
    )
    db.connection().execute(
        text(
            "UPDATE source_staged_change SET category='unchanged',matched_asset_id=:asset WHERE id=:claim"
        ),
        {"asset": asset, "claim": claim},
    )
    args = {
        "source": state.source_id,
        "run": state.run_id,
        "epoch": 1,
        "cursor": 0,
        "limit": 1000,
    }
    assert (
        db.execute(text(OBSERVED_TARGETS), args).mappings().one()["observed"] is False
    )
    db.connection().execute(
        text("UPDATE source_staged_change SET applied_asset_id=:asset WHERE id=:claim"),
        {"asset": asset, "claim": claim},
    )
    db.commit()
    prepared = OBSERVED_TARGETS
    for name, slot in [
        (":source", "$1"),
        (":run", "$2"),
        (":epoch", "$3"),
        (":cursor", "$4"),
        (":limit", "$5"),
    ]:
        prepared = prepared.replace(name, slot)
    db.execute(text("SET LOCAL plan_cache_mode=" + mode))
    db.execute(
        text(
            "PREPARE clock_point(integer,bigint,integer,bigint,integer) AS " + prepared
        )
    )
    try:
        plan = db.scalar(
            text(
                f"EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) EXECUTE clock_point({state.source_id},{state.run_id},1,0,1000)"
            )
        )
        assert (
            db.execute(text(OBSERVED_TARGETS), args).mappings().one()["observed"]
            is True
        )
    finally:
        db.execute(text("DEALLOCATE clock_point"))
    assert any(n.get("Index Name") == "ix_staged_change_history" for n in nodes(plan))
    assert plan[0]["Execution Time"] < 5000


def test_replica_reader_bounds_candidates_and_preserves_case(world):
    # Reader-only synthetic rows span two windows; production Asset creation has separate domain-path coverage.
    from scripts.unity_evidence_queries import replica_inventory

    db = world[0]
    assert db.scalar(text("SELECT current_schema()")).startswith("marketplace_fixture_")
    state = input_state(world, [])
    db.connection().execute(
        text("""INSERT INTO asset(asset_type_id,source_system_id,origin,name,external_id,external_qualified_name)
    SELECT t.id,:source,'discovered','Object'||n,'reader:'||n,'unity_catalog://reader/c_'||CASE WHEN mod(n,2)=0 THEN 'scale01' ELSE 'Scale01' END||'/s/T'||n
    FROM generate_series(1,1200)n CROSS JOIN(SELECT id FROM asset_type WHERE code='table')t"""),
        {"source": state.source_id},
    )
    db.commit()
    assets, attrs, relations = replica_inventory(
        db.connection(), state.source_id, "_scale01"
    )
    expected = db.scalars(
        text(
            "SELECT id FROM asset WHERE source_system_id=:source AND split_part(external_qualified_name COLLATE \"C\",'/',4) COLLATE \"C\" LIKE '%\\_scale01' ORDER BY id"
        ),
        {"source": state.source_id},
    ).all()
    assert [row["id"] for row in assets] == expected and len(assets) == 600
    assert not attrs and not relations
