"""Exercise canonical Table quality inventory against fixture-owned PostgreSQL."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetRelationshipTypeConstraint,
    AssetType,
)
from app.core.database.session import engine, get_db
from app.data_quality import datasets
from app.data_quality.model import DataQualityExecution, DataQualityResult
from app.domains.model import Domain
from app.main import app
from app.source_systems.model import (
    SourceSystem,
    SourceSystemSyncRun,
    SourceSystemSyncStatus,
)
from app.unity_catalog.connector.mapping import qualified_name
from app.users.model import User
from tests.access_modes_fixture import PASSWORD
from tests.core.test_access_modes_mysql import catalogue as catalogue
from tests.data_quality.test_data_quality_hierarchy_mysql import NOW, check

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database",
)


@pytest.fixture
def inventory(catalogue, monkeypatch):
    # Reuse rollback-owned catalogue identities and the real physical metamodel.
    client, ids = catalogue
    db: Session = app.dependency_overrides[get_db]()
    types = {
        row.code: row
        for row in db.scalars(
            select(AssetType).where(AssetType.code.in_(("table", "column", "view")))
        )
    }
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert contains is not None
    assets = {
        name: Asset(name=f"Inventory {name}", asset_type_id=types[kind].id)
        for name, kind in (
            ("table", "table"),
            ("table2", "table"),
            ("table3", "table"),
            ("table4", "table"),
            ("column", "column"),
            ("column2", "column"),
            ("column3", "column"),
            ("view", "view"),
        )
    }
    db.add_all(assets.values())
    db.flush()
    for parent, child in (
        ("table", "column"),
        ("table", "column2"),
        ("table2", "column3"),
    ):
        db.add(
            AssetRelationship(
                source_asset_id=assets[parent].id,
                target_asset_id=assets[child].id,
                relationship_type_id=contains.id,
            )
        )
    db.flush()

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            # Freshness assertions use the shared scoring regression clock.
            return NOW.replace(tzinfo=tz)

    monkeypatch.setattr(datasets, "datetime", FixedDateTime)
    return client, db, assets, ids, types, contains


def test_direct_column_checks_history_deduplication_and_no_n_plus_one(inventory):
    # Checks on distinct columns contribute once; archived results never inflate totals.
    _, db, assets, _, _, _ = inventory
    row = check(db, assets["table"], "pass")
    row.provider = "local-provider"
    check(db, assets["column"], "warn")
    check(db, assets["column"], "fail")
    check(db, assets["column2"], "pass")
    check(db, assets["view"], "fail")
    check(db, assets["table"], "fail", status="inactive")
    check(db, assets["table2"], "pass")
    current = db.scalar(
        select(DataQualityResult).where(DataQualityResult.current_check_id == row.id)
    )
    old_execution = DataQualityExecution(
        execution_status="completed", started_at=NOW - timedelta(days=1)
    )
    db.add(old_execution)
    db.flush()
    db.add(
        DataQualityResult(
            check_id=row.id,
            execution_id=old_execution.id,
            record_status="archived",
            outcome="fail",
            executed_at=NOW - timedelta(days=1),
        )
    )
    assert current is not None
    db.flush()
    statements = []

    def capture(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        page = datasets.list_datasets(db)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert len(statements) == 2
    assert page.total == 2
    table = next(item for item in page.items if item.id == assets["table"].id)
    assert (
        table.total_checks,
        table.passed_checks,
        table.warned_checks,
        table.failed_checks,
        table.quality_status,
    ) == (4, 2, 1, 1, "critical")
    assert table.last_scan_at == NOW.replace(tzinfo=UTC)
    assert table.last_scan_status == "completed"
    assert page.summary.model_dump() == {
        "datasets_with_checks": 2,
        "healthy": 1,
        "needs_attention": 0,
        "critical": 1,
        "not_assessed": 0,
    }


@pytest.mark.parametrize(
    "outcomes,expected",
    [
        (["pass", "pass"], "healthy"),
        (["warn", None], "needs_attention"),
        (["fail", "warn", "error", None], "critical"),
        (["pass", "error"], "not_assessed"),
        (["pass", None], "not_assessed"),
    ],
)
def test_worst_outcome_precedence_and_complete_evidence(inventory, outcomes, expected):
    # A complete fresh pass is required for Healthy, without altering Asset scoring.
    _, db, assets, _, _, _ = inventory
    for outcome in outcomes:
        check(db, assets["table"], outcome)
    page = datasets.list_datasets(db)
    assert page.items[0].quality_status == expected
    assert page.items[0].total_checks == len(outcomes)


def test_freshness_failed_execution_and_missing_metadata(inventory):
    # Failed/cancelled execution is error; running and stale evidence are missing.
    _, db, assets, _, _, _ = inventory
    check(db, assets["table"], "pass", run_status="failed")
    check(db, assets["table"], "pass", run_status="cancelled")
    check(db, assets["column"], "pass", run_status="running")
    check(db, assets["column2"], "fail", age=25)
    check(db, assets["table2"], None)
    page = datasets.list_datasets(db)
    first = next(item for item in page.items if item.id == assets["table"].id)
    missing = next(item for item in page.items if item.id == assets["table2"].id)
    assert (first.error_checks, first.missing_checks) == (2, 2)
    assert first.quality_status == "not_assessed"
    assert missing.last_scan_at is None and missing.last_scan_status is None
    assert missing.owner_id is None and missing.owner_name is None
    assert missing.source_system_id is None and missing.source_system_name is None
    assert missing.data_domain_id is None and missing.data_domain_name is None


@pytest.mark.parametrize(
    "scope_kind",
    [
        "manual",
        "matching",
        "other_catalog",
        "other_source",
        "other_target",
        "other_datasource",
    ],
)
def test_newer_failed_collection_uses_exact_provenance(inventory, scope_kind):
    # Collection attempts supersede observations only for their proven physical scope.
    _, db, assets, _, _, _ = inventory
    source = SourceSystem(
        name="Quality source", code="inventory-soda", source_type="soda"
    )
    other = SourceSystem(
        name="Other source", code="inventory-other", source_type="soda"
    )
    db.add_all([source, other])
    db.flush()
    ingestion = SourceSystemSyncRun(
        source_system_id=source.id,
        trigger_type="manual",
        job_kind="quality",
        status="succeeded",
        started_at=NOW,
        completed_at=NOW,
    )
    db.add(ingestion)
    db.flush()
    row = check(db, assets["table"], "pass")
    result = db.scalar(
        select(DataQualityResult).where(DataQualityResult.current_check_id == row.id)
    )
    assert result is not None
    result.ingestion_run_id = ingestion.id
    result.mapping_snapshot_json = {
        "catalog_asset_id": 41,
        "target_source_system_id": 42,
        "datasource_id": "dataset-source",
        "asset_id": assets["table"].id,
    }
    scope = (
        None
        if scope_kind == "manual"
        else {
            "kind": "application_quality",
            "catalog_asset_id": 999 if scope_kind == "other_catalog" else 41,
            "target_source_system_id": 999 if scope_kind == "other_target" else 42,
            "datasource_id": "another-source"
            if scope_kind == "other_datasource"
            else "dataset-source",
        }
    )
    failed = SourceSystemSyncRun(
        source_system_id=other.id if scope_kind == "other_source" else source.id,
        trigger_type="api",
        job_kind="quality",
        status="failed",
        started_at=NOW + timedelta(minutes=5),
        scope_json=scope,
    )
    db.add(failed)
    db.flush()
    item = datasets.list_datasets(db).items[0]
    applicable = scope_kind in {"manual", "matching"}
    assert item.quality_status == ("not_assessed" if applicable else "healthy")
    assert item.last_scan_status == ("failed" if applicable else "completed")
    assert item.error_checks == int(applicable)
    expected_at = failed.started_at if applicable else ingestion.started_at
    assert expected_at is not None
    assert item.last_scan_at == expected_at.replace(tzinfo=UTC)
    # A running or cancelled attempt also cannot present an older pass as current.
    if applicable:
        states: list[tuple[SourceSystemSyncStatus, int, int]] = [
            ("running", 1, 0),
            ("queued", 1, 0),
            ("partially_succeeded", 1, 0),
            ("cancelled", 0, 1),
        ]
        for status, missing, errors in states:
            failed.status = status
            db.flush()
            item = datasets.list_datasets(db).items[0]
            assert item.quality_status == "not_assessed"
            assert (item.missing_checks, item.error_checks) == (missing, errors)
        # Recollecting a fresh observation updates the collection clock, not the definition count.
        failed.status = "succeeded"
        db.flush()
        item = datasets.list_datasets(db).items[0]
        assert item.quality_status == "healthy"
        assert item.last_scan_at == expected_at.replace(tzinfo=UTC)
        assert item.last_scan_status == "completed" and item.total_checks == 1


def test_canonical_filters_owners_duplicate_names_and_full_summary(inventory):
    # Domain, source and ownership belong to the Table, not to its quality Columns.
    _, db, assets, ids, _, _ = inventory
    owner = db.get(User, ids["user"])
    assert owner is not None
    owner.display_name = "Inventory Owner"
    domain = Domain(
        name="Inventory domain",
        description="Canonical Table governance",
        functional_owner_id=owner.id,
    )
    db.add(domain)
    db.flush()
    source = SourceSystem(
        name="Inventory source",
        code="inventory-physical",
        source_type="unity_catalog",
        data_domain_id=domain.id,
    )
    db.add(source)
    db.flush()
    assets["table"].source_system_id = source.id
    assets["table"].data_owner_id = owner.id
    assets["table"].name = "Inventory customers"
    assets["table"].external_qualified_name = qualified_name(
        source.code, "main", "PRIVATE_PATH", "customers"
    )
    assets["column"].data_owner_id = owner.id
    assets["table2"].name = assets["table"].name
    check(db, assets["column"], "pass")
    check(db, assets["table2"], "warn", age=1)
    check(db, assets["table3"], "fail", age=2)
    check(db, assets["table4"], None)
    db.flush()
    first = datasets.list_datasets(db, limit=1)
    explicit = datasets.list_datasets(
        db, sort_by="last_scan_at", sort_direction="desc", limit=1
    )
    assert [item.id for item in first.items] == [item.id for item in explicit.items]
    assert first.total == 4 and len(first.items) == 1
    assert first.summary.model_dump() == {
        "datasets_with_checks": 4,
        "healthy": 1,
        "needs_attention": 1,
        "critical": 1,
        "not_assessed": 1,
    }
    for found in (
        datasets.list_datasets(db, source_system_id=source.id),
        datasets.list_datasets(db, data_domain_id=domain.id),
        datasets.list_datasets(db, owner_id=owner.id),
        datasets.list_datasets(db, search="private_path"),
    ):
        assert [row.id for row in found.items] == [assets["table"].id]
    assert (
        datasets.list_datasets(
            db, search="PRIVATE_PATH", include_qualified_name=False
        ).total
        == 0
    )
    assert datasets.list_datasets(db, search=assets["table"].name).total == 2
    critical = datasets.list_datasets(db, quality_status="critical", offset=100)
    assert not critical.items and critical.total == critical.summary.critical == 1
    for sort in ("name", "last_scan_at"):
        for direction in ("asc", "desc"):
            full = datasets.list_datasets(db, sort_by=sort, sort_direction=direction)
            paged = [
                item.id
                for offset in range(4)
                for item in datasets.list_datasets(
                    db, sort_by=sort, sort_direction=direction, offset=offset, limit=1
                ).items
            ]
            assert paged == [item.id for item in full.items]
            if sort == "last_scan_at":
                assert paged[-1] == assets["table4"].id
    owners = datasets.list_owners(db, search="inventory", limit=1)
    assert owners.total == 1
    assert owners.items[0].model_dump() == {"id": owner.id, "name": "Inventory Owner"}
    assert datasets.list_owners(db, owner_id=owner.id).total == 1
    assert datasets.list_owners(db, offset=10).items == []
    assets["table"].data_owner_id = None
    db.flush()
    assert datasets.list_owners(db).total == 0


def test_bounded_owner_search_hydration_and_safe_identity(inventory):
    # Large owner lists remain paginated and never expose account-only fields.
    client, db, assets, _, types, _ = inventory
    people = []
    for index in range(27):
        person = User(
            username=f"inventory-owner-{index}",
            email=f"private-{index}@example.invalid",
            password="not-a-login-secret",
            firstname="Dataset",
            lastname=f"Owner {index:02d}",
        )
        db.add(person)
        db.flush()
        table = Asset(
            name=f"Owned dataset {index}",
            asset_type_id=types["table"].id,
            data_owner_id=person.id,
        )
        db.add(table)
        db.flush()
        check(db, table, None)
        people.append(person)
    # Owning only a Column does not make someone a Dataset owner.
    assets["column"].data_owner_id = db.scalar(select(User.id))
    check(db, assets["column"], None)
    db.flush()
    first = datasets.list_owners(db)
    last = datasets.list_owners(db, offset=25)
    assert first.total == last.total == 27
    assert len(first.items) == 25 and len(last.items) == 2
    assert len({item.id for item in first.items + last.items}) == 27
    selected = datasets.list_owners(db, owner_id=people[-1].id)
    assert selected.items[0].name == "Dataset Owner 26"
    assert datasets.list_owners(db, search="owner 26").total == 1
    response = client.get("/api/public/data-quality/datasets/owners")
    assert response.status_code == 200
    assert all(set(item) == {"id", "name"} for item in response.json()["items"])
    assert "private-" not in response.text and "not-a-login-secret" not in response.text


def test_eligibility_type_constraints_and_public_private_contract(
    inventory, monkeypatch
):
    # Catalogue access gates and no-store/path redaction apply to both route families.
    client, db, assets, ids, types, contains = inventory
    check(db, assets["table"], "pass")
    check(db, assets["column"], "fail")
    check(db, assets["table2"], "pass")
    assets["table"].external_qualified_name = "PRIVATE_PATH/quality"
    assets["column"].scan_eligible = False
    assets["table2"].scan_eligible = False
    db.flush()
    assert datasets.list_datasets(db).items[0].total_checks == 1
    assets["column"].scan_eligible = True
    # Removing the configured Table/Column pair makes the retained edge invalid.
    constraints = list(
        db.scalars(
            select(AssetRelationshipTypeConstraint).where(
                AssetRelationshipTypeConstraint.relationship_type_id == contains.id,
                AssetRelationshipTypeConstraint.source_asset_type_id
                == types["table"].id,
                AssetRelationshipTypeConstraint.target_asset_type_id
                == types["column"].id,
            )
        )
    )
    for constraint in constraints:
        db.delete(constraint)
    db.flush()
    assert datasets.list_datasets(db).items[0].total_checks == 1
    for prefix in ("/api", "/api/public"):
        response = client.get(f"{prefix}/data-quality/datasets")
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["items"][0]["qualified_name"] is None
        assert "PRIVATE_PATH" not in response.text
        assert (
            client.get(
                f"{prefix}/data-quality/datasets", params={"search": "PRIVATE_PATH"}
            ).json()["total"]
            == 0
        )
        owner_response = client.get(f"{prefix}/data-quality/datasets/owners")
        assert owner_response.status_code == 200
        assert owner_response.headers["cache-control"] == "no-store"
        for params in ({"offset": -1}, {"limit": 101}, {"sort_by": "unknown"}):
            assert (
                client.get(f"{prefix}/data-quality/datasets", params=params).status_code
                == 422
            )
    login = client.post(
        "/api/auth/login", json={"username": ids["username"], "password": PASSWORD}
    )
    assert login.status_code == 200, login.text
    private = client.get(
        "/api/data-quality/datasets", params={"search": "PRIVATE_PATH"}
    )
    assert private.json()["items"][0]["qualified_name"] == "PRIVATE_PATH/quality"
    default = client.get("/api/data-quality/datasets").json()
    explicit = client.get(
        "/api/data-quality/datasets",
        params={"sort_by": "last_scan_at", "sort_direction": "desc"},
    ).json()
    assert default == explicit
    client.cookies.clear()
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    for prefix in ("/api", "/api/public"):
        for path in ("/datasets", "/datasets/owners"):
            assert client.get(f"{prefix}/data-quality{path}").status_code == 401


def test_multi_domain_catalogue_scope_matches_exact_ids_in_all_quality_reads(inventory):
    # Parent and child Domains are separate scopes; selecting both combines them before counting and paging.
    client, db, assets, ids, _, _ = inventory
    parent = Domain(
        name="Quality parent", description="Scope", functional_owner_id=ids["user"]
    )
    db.add(parent)
    db.flush()
    child = Domain(
        name="Quality child",
        description="Scope",
        functional_owner_id=ids["user"],
        parent_domain_id=parent.id,
    )
    db.add_all([parent, child])
    db.flush()
    for index, (domain, key) in enumerate(((parent, "table"), (child, "table2"))):
        source = SourceSystem(
            name=f"Multi Domain {index}",
            code=f"multi-domain-{index}",
            source_type="unity_catalog",
            data_domain_id=domain.id,
        )
        db.add(source)
        db.flush()
        assets[key].source_system_id = source.id
        # Connection-owned Unity catalogs need exact source-qualified inventory identities.
        assets[key].external_qualified_name = qualified_name(
            source.code, "main", "default", key
        )
        check(db, assets[key], "pass")
    db.flush()
    for prefix in ("/api", "/api/public"):
        for endpoint in ("datasets", "overview", "checks"):
            path = f"{prefix}/data-quality/{endpoint}"
            exact = client.get(path, params={"data_domain_ids": [parent.id]})
            assert exact.status_code == 200, exact.text
            assert exact.json()["total"] == 1
            both = client.get(
                path, params={"data_domain_ids": [parent.id, child.id], "limit": 1}
            )
            assert both.status_code == 200, both.text
            assert both.json()["total"] == 2
            assert len(both.json()["items"]) == 1
            assert client.get(path, params={"data_domain_ids": [0]}).status_code == 422
        trend = client.get(
            f"{prefix}/data-quality/trend",
            params={"data_domain_ids": [parent.id, child.id]},
        )
        assert trend.status_code == 200, trend.text


def test_overview_combines_selected_domains_and_truly_unassigned_assets(inventory):
    # Nullable direct assignments must not mistake inherited Source ownership for no Domain.
    client, db, assets, ids, _, _ = inventory
    domain = Domain(
        name="Asset filter Domain", description="Scope", functional_owner_id=ids["user"]
    )
    db.add(domain)
    db.flush()
    source = SourceSystem(
        name="Asset filter Source",
        code="asset-filter-source",
        source_type="unity_catalog",
        data_domain_id=domain.id,
    )
    db.add(source)
    db.flush()
    chosen = [assets[key] for key in ("table", "table2", "table3", "table4")]
    for index, asset in enumerate(chosen):
        asset.name = f"Domain-filter-probe-{index}"
    chosen[0].data_domain_id = domain.id
    chosen[1].source_system_id = source.id
    # A resolved unassigned policy deliberately overrides the Source's default Domain.
    chosen[3].source_system_id = source.id
    for asset in (chosen[1], chosen[3]):
        # Keep these scope probes eligible before testing their distinct Domain assignments.
        asset.external_qualified_name = qualified_name(
            source.code, "main", "default", asset.name
        )
    db.flush()
    chosen[3].assignment_resolved_at = NOW
    chosen[3].effective_data_domain_id = None
    chosen[3].resolved_domain_kind = "unassigned"
    db.flush()
    for prefix in ("/api", "/api/public"):
        path = f"{prefix}/data-quality/overview"
        params = {
            "search": "Domain-filter-probe-",
            "include_unassigned_domains": "true",
        }
        unassigned = client.get(path, params=params)
        assert unassigned.status_code == 200, unassigned.text
        assert {item["asset_record"]["id"] for item in unassigned.json()["items"]} == {
            chosen[2].id,
            chosen[3].id,
        }
        assert unassigned.json()["summary"]["total_assets"] == 2
        assigned = client.get(
            path,
            params={"search": "Domain-filter-probe-", "data_domain_ids": [domain.id]},
        )
        assert assigned.status_code == 200, assigned.text
        assert {item["asset_record"]["id"] for item in assigned.json()["items"]} == {
            chosen[0].id,
            chosen[1].id,
        }
        combined = client.get(
            path,
            params={**params, "data_domain_ids": [domain.id], "limit": 1, "offset": 1},
        )
        assert combined.status_code == 200, combined.text
        assert combined.json()["total"] == 4
        assert combined.json()["summary"]["total_assets"] == 4
        assert len(combined.json()["items"]) == 1
        assert (
            client.get(
                path, params={"include_unassigned_domains": "invalid"}
            ).status_code
            == 422
        )
