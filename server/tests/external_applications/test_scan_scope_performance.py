"""Persisted scope pagination preserves the single-catalog authority oracle on PostgreSQL."""

from datetime import UTC, datetime
from hashlib import sha256

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select, text

from app.assets.model import Asset
from app.external_applications import scan_service as scans
from app.external_applications.scan_authorization import authorize_catalog
from app.external_applications.scan_schemas import ScanScopeItem, ScanScopePage
from app.source_systems.filter_group_model import FilterGroupPolicy
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.source_systems.scan_service import chain_for_name
from tests.external_applications.test_application_catalog_scans_mysql import (
    scan_world as scan_world,
)
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def oracle(db, actor, offset, limit):
    # The independent live single-catalog authorizer still checks every retained Asset, including hidden/manual rows.
    rows = []
    for catalog in db.scalars(
        select(DiscoveredContainer)
        .where(DiscoveredContainer.kind == "catalog")
        .order_by(DiscoveredContainer.source_system_id, DiscoveredContainer.id)
    ):
        try:
            proof = authorize_catalog(
                db, actor.domain_id, catalog.source_system_id, catalog.id
            )
        except HTTPException as error:
            if error.status_code == 404:
                continue
            raise
        from app.source_systems.scan_evaluator import evaluate

        decision = evaluate(
            proof.evaluation,
            chain_for_name(proof.source, catalog.qualified_name, "catalog"),
            proof.source.data_domain_id,
        )
        rows.append(
            ScanScopeItem(
                source_system_id=proof.source.id,
                source_system_name=proof.source.name,
                catalog_id=catalog.id,
                catalog_name=catalog.name,
                qualified_name=catalog.qualified_name,
                effective_domain_id=actor.domain_id,
                source_policy_id=proof.policy.id,
                source_policy_version=proof.policy.version,
                group_policy_id=decision.group_policy_id,
                group_policy_version=db.get_one(
                    FilterGroupPolicy, decision.group_policy_id
                ).version
                if decision.group_policy_id
                else None,
                scope_revision=proof.revision,
                last_observed_at=catalog.last_seen_at,
            )
        )
    return ScanScopePage(
        domain_id=actor.domain_id,
        items=rows[offset : offset + limit],
        total=len(rows),
        offset=offset,
        limit=limit,
    )


def catalog_row(source, name):
    # Canonical URI encoding keeps separators, case and Unicode as distinct physical names.
    from app.unity_catalog.connector.mapping import qualified_name

    locator = qualified_name(source.code, name)
    now = datetime.now(UTC).replace(tzinfo=None)
    return dict(
        source_system_id=source.id,
        kind="catalog",
        name=name,
        canonical_identity=locator,
        qualified_name=locator,
        external_id="uc:catalog:id:" + sha256(name.encode()).hexdigest(),
        first_seen_at=now,
        last_seen_at=now,
    )


def populate(context, catalogs=240, assets_per_catalog=0):
    # Bounded fixture-only writes create a representative retained population without touching provider or protected databases.
    world = context[0]
    db, _, _, source, _ = world
    rows = [catalog_row(source, f"owned_{i:04}") for i in range(catalogs)]
    for start in range(0, len(rows), 200):
        db.execute(DiscoveredContainer.__table__.insert(), rows[start : start + 200])
    db.commit()
    if assets_per_catalog:
        db.connection().execute(
            text("""INSERT INTO asset (asset_type_id,name,source_system_id,origin,external_id,external_qualified_name)
            SELECT (SELECT id FROM asset_type WHERE code='column'), 'column_'||i, :source, 'discovered', 'scope-fixture:'||c.id||':'||i, c.qualified_name||'/schema/table/column_'||i
            FROM source_discovered_container c CROSS JOIN generate_series(1,:children) i
            WHERE c.source_system_id=:source AND c.name COLLATE "C" LIKE 'owned_%'"""),
            {"source": source.id, "children": assets_per_catalog},
        )
        db.commit()
    return rows


@pytest.mark.parametrize(
    "offset,limit", [(0, 1), (0, 10), (1, 1), (190, 50), (999, 100)]
)
def test_exact_order_fields_revisions_and_pagination(scan_world, offset, limit):
    # More than one keyset window and exact out-of-range totals must agree with the original semantics.
    populate(scan_world)
    db, actor = scan_world[0][0], scan_world[-1]
    assert scans.list_scope(db, actor, offset, limit) == oracle(
        db, actor, offset, limit
    )


@pytest.mark.parametrize(
    "mode,domain",
    [
        ("inherited", None),
        ("inherited", "own"),
        ("inherited", "foreign"),
        ("manual", "own"),
        ("manual", None),
        ("enterprise_shared", "own"),
        ("unassigned", None),
        ("INHERITED", None),
        ("ENTERPRISE_SHARED", "own"),
    ],
)
def test_explicit_override_veto_and_revision_inputs(scan_world, mode, domain):
    # Historical/excluded rows still veto whole-catalog authority; allowed explicit tuples remain in the opaque revision.
    world, _, _, _, _, actor = scan_world
    db = world[0]
    column = db.scalars(
        select(Asset).where(
            Asset.source_system_id == world[3].id, Asset.asset_type.has(code="column")
        )
    ).first()
    assert column is not None
    # Persist inconsistent legacy combinations deliberately in this disposable schema to compare conservative authorization.
    db.connection().execute(
        text(
            "UPDATE asset SET data_domain_id=:domain,assignment_mode=:mode,scan_eligible=false,status='missing' WHERE id=:id"
        ),
        {
            "id": column.id,
            "domain": None
            if domain is None
            else world[4][0 if domain == "own" else 1].id,
            "mode": mode,
        },
    )
    db.commit()
    db.expire_all()
    assert scans.list_scope(db, actor, 0, 100) == oracle(db, actor, 0, 100)


def test_case_unicode_literal_boundaries_and_missing_inventory(scan_world):
    # Case-distinct and percent/underscore/Unicode names retain the old root-comparison and exact descendant semantics.
    world = scan_world[0]
    db, _, _, source, _ = world
    actor = scan_world[-1]
    names = ["Case", "case", "literal_%", "日本語", "a", "ab"]
    db.execute(
        DiscoveredContainer.__table__.insert(),
        [catalog_row(source, name) for name in names],
    )
    db.commit()
    target = db.scalar(
        select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == source.id,
            DiscoveredContainer.name == "Case",
        )
    )
    assert target is not None
    db.connection().execute(
        text(
            "INSERT INTO asset(asset_type_id,name,source_system_id,external_id,external_qualified_name,data_domain_id) VALUES ((SELECT id FROM asset_type WHERE code='catalog'),'foreign',:source,'foreign-root',:locator,:domain)"
        ),
        {
            "source": source.id,
            "locator": target.qualified_name,
            "domain": world[4][1].id,
        },
    )
    db.commit()
    missing = db.scalar(
        select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == source.id,
            DiscoveredContainer.name == "日本語",
        )
    )
    assert missing is not None
    missing.diagnostics = {"state": "missing"}
    db.commit()
    assert scans.list_scope(db, actor, 0, 100) == oracle(db, actor, 0, 100)


@pytest.mark.parametrize("explicit", [False, True])
def test_bounded_hydration_and_source_preparation(scan_world, monkeypatch, explicit):
    # Catalog count cannot multiply source preparation or hydrate all ordinary inherited Asset models.
    from app.external_applications import scan_scope

    populate(scan_world, catalogs=220, assets_per_catalog=10)
    db, actor = scan_world[0][0], scan_world[-1]
    if explicit:
        # Also exercise a dense, legitimate own-Domain override population without relying on statistics refresh.
        db.connection().execute(
            text(
                "UPDATE asset SET data_domain_id=:domain_id WHERE source_system_id=:source_id"
            ),
            {"domain_id": actor.domain_id, "source_id": scan_world[0][3].id},
        )
        db.commit()
    original = scan_scope.prepare_catalog_source
    preparations = []
    loaded = []

    def prepare(*args, **kwargs):
        # Observe actual preparation boundaries rather than replacing their authority checks.
        preparations.append(args[1])
        return original(*args, **kwargs)

    def hydrated(session, instance):
        # ORM hydration is measured independently of database rows examined by exact SQL.
        if isinstance(instance, Asset):
            loaded.append(instance.id)

    monkeypatch.setattr(scan_scope, "prepare_catalog_source", prepare)
    db.expunge_all()
    event.listen(db, "loaded_as_persistent", hydrated)
    try:
        result = scans.list_scope(db, actor, 0, 10)
    finally:
        event.remove(db, "loaded_as_persistent", hydrated)
    assert result.total == 222 and len(result.items) == 10
    assert preparations.count(scan_world[0][3].id) == 1
    assert len(preparations) == len(set(preparations))
    assert loaded == []
    # Optional actual plans use only this newly written, disposable population under the normal SQL budget.
    import json
    import os
    from pathlib import Path

    output = os.environ.get("UNITY_SCOPE_DENSE_PLAN_OUTPUT")
    if output:
        path = Path(output).resolve()
        if explicit:
            path = path.with_name(path.stem + "-explicit" + path.suffix)
        assert path.is_relative_to(Path(__file__).resolve().parents[3] / "test-results")
        identifiers = list(
            db.scalars(
                select(DiscoveredContainer.id)
                .where(
                    DiscoveredContainer.source_system_id == scan_world[0][3].id,
                    DiscoveredContainer.kind == "catalog",
                )
                .order_by(DiscoveredContainer.id)
                .limit(200)
            )
        )
        query = scan_scope.veto_statement(
            actor.domain_id, scan_world[0][3].id, identifiers
        )
        compiled = query.compile(
            dialect=db.get_bind().dialect, compile_kwargs={"render_postcompile": True}
        )
        plan = (
            db.connection()
            .exec_driver_sql(
                "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + str(compiled),
                compiled.params,
            )
            .scalar_one()
        )
        path.write_text(json.dumps(plan, indent=2, default=str))
        # Generic prepared plans must retain the same partial/index expressions with unknown runtime parameter values.
        import re

        from psycopg import sql

        connection = db.connection()
        names = list(compiled.params)
        statement = re.sub(
            r"%\(([^)]+)\)s",
            lambda match: "$" + str(names.index(match.group(1)) + 1),
            str(compiled),
        )
        connection.exec_driver_sql("SET LOCAL plan_cache_mode='force_generic_plan'")
        connection.exec_driver_sql("PREPARE scope_veto_probe AS " + statement)
        try:
            arguments = sql.SQL(",").join(
                sql.Literal(compiled.params[name]) for name in names
            )
            execute = sql.SQL(
                "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) EXECUTE scope_veto_probe ({})"
            ).format(arguments)
            generic = connection.exec_driver_sql(
                execute.as_string(connection.connection.driver_connection)
            ).scalar_one()
            path.with_name(path.stem + "-generic.json").write_text(
                json.dumps(generic, indent=2, default=str)
            )
        finally:
            connection.exec_driver_sql("DEALLOCATE scope_veto_probe")
            connection.exec_driver_sql("SET LOCAL plan_cache_mode='auto'")


def test_override_race_fails_instead_of_returning_short_page(scan_world, monkeypatch):
    # A veto discovered after selection is explicit; the next read recomputes the authorized total.
    from app.external_applications import scan_scope

    world = scan_world[0]
    db = world[0]
    original = scan_scope.overrides
    changed = False

    def race(session, context, catalog, domain):
        # Only this disposable fixture gains a foreign root override between the two genuine read boundaries.
        nonlocal changed
        if not changed:
            changed = True
            session.connection().execute(
                text(
                    "UPDATE asset SET data_domain_id=:domain WHERE source_system_id=:source AND external_qualified_name=:locator"
                ),
                {
                    "domain": world[4][1].id,
                    "source": context.source.id,
                    "locator": catalog.qualified_name,
                },
            )
            session.commit()
        return original(session, context, catalog, domain)

    monkeypatch.setattr(scan_scope, "overrides", race)
    with pytest.raises(HTTPException) as error:
        scans.list_scope(db, scan_world[-1], 0, 1)
    assert error.value.status_code == 404
    monkeypatch.setattr(scan_scope, "overrides", original)
    assert scans.list_scope(db, scan_world[-1], 0, 100) == oracle(
        db, scan_world[-1], 0, 100
    )


def copy_rehearsal(context, reference):
    # Read the retained rehearsal through an explicitly read-only connection and copy only catalogs into an owned schema.
    import json
    from pathlib import Path

    from sqlalchemy import create_engine

    from app.core.database.session import engine

    world = context[0]
    db, _, admin, base, domains = world
    settings = json.loads(Path(reference).read_text())
    assert (
        settings["schema"].startswith("marketplace_fixture_")
        and len(settings["schema"]) == 52
    )
    assert engine.url.database == "marketplace_perf03_test"
    retained = create_engine(
        engine.url.update_query_dict({"options": settings["options"]})
    )
    copies = []
    with retained.connect() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        connection.execute(text("SET LOCAL statement_timeout='5s'"))
        assert connection.scalar(text("select current_schema()")) == settings["schema"]
        for source_id in settings["source_ids"]:
            original = (
                connection.execute(
                    text(
                        "SELECT id,code,name,source_type,data_domain_id,active_scan_policy_id FROM source_system WHERE id=:id"
                    ),
                    {"id": source_id},
                )
                .mappings()
                .one()
            )
            source = SourceSystem(
                code=original["code"],
                name=original["name"],
                source_type=original["source_type"],
                data_domain_id=domains[0].id,
            )
            db.add(source)
            db.flush()
            db.add(
                SourceSystemConnection(
                    source_system_id=source.id,
                    connector_type="unity_catalog",
                    host="127.0.0.1",
                    port=8081,
                    username="metadata_reader",
                    ssl_mode="disabled",
                    connection_options_json={
                        "protocol": "http",
                        "authentication": "none",
                    },
                    is_enabled=True,
                )
            )
            db.commit()
            policy = (
                connection.execute(
                    text(
                        "select catalog_review_enabled,default_scan_action,unmatched_domain_action from source_scan_policy where id=:id"
                    ),
                    {"id": original["active_scan_policy_id"]},
                )
                .mappings()
                .one()
            )
            scopes = [
                ScopeRuleInput.model_validate(
                    {
                        key: value
                        for key, value in row.items()
                        if key in ScopeRuleInput.model_fields
                    }
                )
                for row in connection.execute(
                    text(
                        "select * from source_scan_scope_rule where policy_id=:id order by id"
                    ),
                    {"id": original["active_scan_policy_id"]},
                ).mappings()
            ]
            assignments = []
            for raw in connection.execute(
                text(
                    "select * from source_scan_domain_rule where policy_id=:id order by id"
                ),
                {"id": original["active_scan_policy_id"]},
            ).mappings():
                rule = dict(raw)
                if rule["domain_id"] is not None:
                    rule["domain_id"] = domains[
                        0 if rule["domain_id"] == original["data_domain_id"] else 1
                    ].id
                assignments.append(
                    DomainRuleInput.model_validate(
                        {
                            key: value
                            for key, value in rule.items()
                            if key in DomainRuleInput.model_fields
                        }
                    )
                )
            owned = (db, world[1], admin, source, domains)
            apply(
                owned,
                draft(
                    owned,
                    PolicyInput(
                        **dict(policy), scope_rules=scopes, domain_rules=assignments
                    ),
                ),
            )
            cursor, count = 0, 0
            while rows := list(
                connection.execute(
                    text(
                        "SELECT id,kind,name,canonical_identity,external_id,qualified_name,first_seen_at,last_seen_at,diagnostics FROM source_discovered_container WHERE source_system_id=:source AND kind='catalog' AND id>:cursor ORDER BY id LIMIT 200"
                    ),
                    {"source": source_id, "cursor": cursor},
                ).mappings()
            ):
                cursor = rows[-1]["id"]
                count += len(rows)
                db.execute(
                    DiscoveredContainer.__table__.insert(),
                    [
                        {
                            **{k: v for k, v in row.items() if k != "id"},
                            "source_system_id": source.id,
                        }
                        for row in rows
                    ],
                )
                db.commit()
            copies.append(
                {"source": source.id, "catalogs": count, "source_reference": source_id}
            )
        connection.rollback()
    retained.dispose()
    base.is_active = False
    db.commit()
    return copies


def test_retained_rehearsal_scope_benchmark(scan_world, monkeypatch):
    # A controlled same-dataset API comparison keeps the original module copies as an independent before implementation.
    import importlib.util
    import json
    import os
    import shutil
    import sys
    from pathlib import Path
    from time import perf_counter

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.external_applications import scan_scope
    from app.external_applications.scan_router import router

    output = os.environ.get("UNITY_SCOPE_BENCHMARK_OUTPUT")
    reference = os.environ.get("UNITY_SCOPE_REFERENCE")
    if not output or not reference:
        pytest.skip(
            "Set scope benchmark output and retained rehearsal reference under test-results"
        )
    target = Path(output).resolve()
    assert target.is_relative_to(Path(__file__).resolve().parents[3] / "test-results")
    assert shutil.disk_usage(target.parent).free > 20 * 1024**3
    copies = copy_rehearsal(scan_world, reference)
    db = scan_world[0][0]
    actor = scan_world[-1]
    legacy = {}
    for label, filename in [
        ("auth", "before-scan-authorization.py"),
        ("service", "before-scan-service.py"),
    ]:
        name = "app.external_applications._scope_reference_" + label
        spec = importlib.util.spec_from_file_location(name, target.parent / filename)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        legacy[label] = module
    legacy["service"].authorize_catalog = legacy["auth"].authorize_catalog
    current = scans.list_scope
    expected = current(db, actor, 0, 50).model_dump(mode="json")
    assert expected["total"] == 2
    api = FastAPI()
    api.include_router(router)
    api.dependency_overrides[get_db] = lambda: db
    trials = []
    with TestClient(api) as client:
        for repetition, order in enumerate(
            [("old", "new"), ("new", "old"), ("old", "new")], 1
        ):
            for mode in order:
                assert shutil.disk_usage(target.parent).free > 20 * 1024**3
                db.rollback()
                db.expunge_all()
                monkeypatch.setattr(
                    scans,
                    "list_scope",
                    legacy["service"].list_scope if mode == "old" else current,
                )
                metrics = {"sql": 0, "database_seconds": 0.0, "asset_models": 0}
                bind = db.get_bind()

                def before(
                    conn, cursor, statement, params, execution, many, *, metrics=metrics
                ):
                    # No SQL parameters or authentication values are retained.
                    conn.info["scope_timer"] = perf_counter()
                    metrics["sql"] += 1

                def after(
                    conn, cursor, statement, params, execution, many, *, metrics=metrics
                ):
                    # Driver time is distinct from endpoint/ORM processing time.
                    metrics["database_seconds"] += perf_counter() - conn.info.pop(
                        "scope_timer"
                    )

                def loaded(session, instance, *, metrics=metrics):
                    # Record actual ORM hydration rather than infer memory work from LIMIT.
                    metrics["asset_models"] += isinstance(instance, Asset)

                event.listen(bind, "before_cursor_execute", before)
                event.listen(bind, "after_cursor_execute", after)
                event.listen(db, "loaded_as_persistent", loaded)
                started = perf_counter()
                try:
                    response = client.get(
                        "/application/scan-scope?offset=0&limit=50",
                        headers={"Authorization": "Bearer " + scan_world[4]},
                    )
                finally:
                    elapsed = perf_counter() - started
                    event.remove(bind, "before_cursor_execute", before)
                    event.remove(bind, "after_cursor_execute", after)
                    event.remove(db, "loaded_as_persistent", loaded)
                assert response.status_code == 200, response.text
                assert response.json() == expected
                trials.append(
                    {
                        "repetition": repetition,
                        "mode": mode,
                        "elapsed_seconds": elapsed,
                        "measurements": metrics,
                        "exact": True,
                        "status": response.status_code,
                    }
                )
                target.write_text(
                    json.dumps(
                        {"copies": copies, "trials": trials, "expected": expected},
                        indent=2,
                        default=str,
                    )
                )
        monkeypatch.setattr(scans, "list_scope", current)
    api.dependency_overrides.clear()
    # Inspect actual bounded catalog and veto shapes on this isolated population without changing statistics.
    catalog = db.scalar(
        select(DiscoveredContainer).where(
            DiscoveredContainer.name == expected["items"][0]["catalog_name"]
        )
    )
    assert catalog is not None
    query = scan_scope.veto_statement(
        actor.domain_id, catalog.source_system_id, [catalog.id]
    )
    compiled = query.compile(
        dialect=db.get_bind().dialect, compile_kwargs={"render_postcompile": True}
    )
    connection = db.connection()
    plan = connection.exec_driver_sql(
        "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + str(compiled), compiled.params
    ).scalar_one()
    target.with_suffix(".plans.json").write_text(
        json.dumps(plan, indent=2, default=str)
    )


def test_connection_domain_change_hides_former_application_scope(scan_world):
    # A connection's explicit Domain supersedes its older catalog assignment for machine authority.
    world = scan_world[0]
    source = world[3]
    source.data_domain_id = world[4][1].id
    world[0].commit()
    actual = scans.list_scope(world[0], scan_world[-1], 0, 100)
    assert actual.items == []
    assert actual == oracle(world[0], scan_world[-1], 0, 100)
