"""Application discovery scopes before pagination and never infers Product membership from containment."""

from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import RowMapping

from app.assets.model import Asset
from app.authorization.principal import AgentPrincipal, ApplicationPrincipal
from app.core.database.session import get_db
from app.domains.model import Domain
from app.external_agents.model import ExternalAgentToken, ExternalApplication
from app.external_applications import asset_service as service
from app.external_applications.asset_router import router
from app.external_applications.asset_schemas import (
    ApplicationAssetFilters,
    ApplicationAssetPage,
)
from app.external_applications.authentication import get_application_principal
from app.users.model import User


def principal() -> ApplicationPrincipal:
    # Discovery uses an application's own registered domain and read capability, not its token issuer.
    return ApplicationPrincipal(1, 2, "Pipeline", 10, frozenset({"data_product_get"}))


def values(**changes: object) -> dict[str, object]:
    # Deliberately include private fields: response allowlists must never serialize them.
    return {
        "id": 41,
        "name": "application_register",
        "description": "Applications",
        "asset_type": "table",
        "qualified_name": "dap_catalog://dap_it/applications",
        "source_system_id": 3,
        "effective_domain_id": 10,
        "status": "active",
        "scan_eligible": True,
        "first_discovered_at": datetime(2026, 11, 11),
        "last_seen_at": datetime(2026, 11, 11),
        "metadata_updated_at": None,
        "type_active": True,
        "source_active": True,
        "source_deleting": False,
        "family_claimed": False,
        "claimed_family_public_id": None,
        "metadata_json": {"private": "provider payload"},
        "password": "private",
        **changes,
    }


def mapping(**changes: object) -> MagicMock:
    # A row-shaped mock preserves the production RowMapping contract without substituting a database backend.
    record = values(**changes)
    row = MagicMock(spec=RowMapping)
    row.keys.return_value = record.keys()
    row.__getitem__.side_effect = record.__getitem__
    return row


def result_rows(rows: list[dict[str, object]]) -> MagicMock:
    # Controlled query results make batch-query and projection behavior observable.
    result = MagicMock()
    result.mappings.return_value = rows
    return result


def database() -> MagicMock:
    # Unit authorization uses real application-registration checks with in-memory records, never a developer database.
    db = MagicMock()
    application = ExternalApplication(
        id=1,
        name="Pipeline",
        domain_id=10,
        enabled=True,
        permissions=["data_product_get"],
        deleted_at=None,
    )
    credential = ExternalAgentToken(id=2, agent_id=1, revoked_at=None, expires_at=None)
    domain = Domain(id=10, name="Technology")
    db.get.side_effect = lambda model, _id, **_kwargs: {
        ExternalApplication: application,
        ExternalAgentToken: credential,
        Domain: domain,
    }[model]
    return db


def test_query_filters_domain_and_allocations_before_counts_and_page():
    # Counts and usage filters are based on authorized Assets, with claims covering drafts as well as Published entries.
    filters = ApplicationAssetFilters(
        source_system_id=3,
        parent_asset_id=5,
        asset_type="table",
        qualified_name="dap_catalog://dap_it/applications",
        search="app_%",
        product_usage="unassigned",
    )
    statement = service.asset_query(10, filters)
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert 10 in compiled.params.values() and 3 in compiled.params.values()
    assert "effective_data_domain_id" in sql and "scan_eligible" in sql
    assert 'COLLATE "C"' in sql
    assert "product_family_id IS NOT NULL" in sql and "EXISTS" in sql
    assert "data_product_asset" in sql and "contains" in compiled.params.values()
    assert (
        "metadata_json" not in sql and "connection" not in sql and "password" not in sql
    )
    assert "app/_/%" in compiled.params.values()


@pytest.mark.parametrize("usage", ["all", "assigned", "unassigned"])
def test_usage_filter_does_not_infer_membership_from_ancestors(usage):
    # The only allocation predicate is the Asset's own claim or direct membership, not its parent's Product.
    compiled = service.asset_query(
        10, ApplicationAssetFilters(product_usage=usage)
    ).compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert "data_product_asset.asset_id = asset.id" in sql
    assert "asset_relationship" not in sql


def test_catalog_filter_uses_retained_inventory_and_cycle_safe_containment():
    # A catalog ID is a retained DiscoveredContainer identity, not a string-prefix guess or live provider request.
    compiled = service.asset_query(10, ApplicationAssetFilters(catalog_id=7)).compile(
        dialect=postgresql.dialect()
    )
    sql = str(compiled)
    assert "WITH RECURSIVE" in sql and "UNION" in sql and "UNION ALL" not in sql
    assert "discovery_container_id" in sql and "imported_asset_id" in sql
    assert "source_discovered_container.parent_id" in sql
    assert "application_catalog_assets.source_system_id" in sql
    assert 7 in compiled.params.values()
    assert "catalog" in compiled.params.values()


@pytest.mark.parametrize(
    "changes,ambiguous,eligible",
    [
        ({}, False, True),
        ({"asset_type": "database"}, False, False),
        ({"asset_type": "schema"}, False, False),
        ({"asset_type": "view"}, False, False),
        ({"asset_type": "column"}, False, False),
        ({"status": "missing"}, False, False),
        ({"type_active": False}, False, False),
        ({"source_active": False}, False, False),
        ({"source_system_id": None, "source_active": None}, False, False),
        ({"source_deleting": True}, False, False),
        ({"qualified_name": None}, False, False),
        ({}, True, False),
    ],
)
def test_selection_eligibility_is_distinct_from_discovery(changes, ambiguous, eligible):
    # Discoverable non-table or unavailable Assets give actionable publication blockers instead of disappearing.
    item = service.asset_result(mapping(**changes), ambiguous)
    assert item.programmatic_publication_eligible is eligible
    assert item.available_for_new_product is eligible
    assert bool(item.publication_blockers) is not eligible
    text = item.model_dump_json()
    assert "password" not in text and "provider payload" not in text
    assert "metadata_json" not in text


def test_claim_prevents_new_family_without_preventing_same_family_selection():
    # Same-family reuse is a separate publication decision, not a reason to report a claimed table as free.
    item = service.asset_result(
        mapping(family_claimed=True, claimed_family_public_id="family"), False
    )
    assert item.programmatic_publication_eligible and not item.available_for_new_product
    assert item.family_claimed and item.claimed_family_public_id == "family"


def test_list_batches_direct_products_and_readable_parents():
    # Two Assets get contextual metadata with a fixed number of queries; an unlinked column stays unassigned.
    db = database()
    db.scalar.return_value = 2
    db.scalars.return_value = []
    product = {
        "asset_id": 41,
        "id": 21,
        "family_public_id": "family",
        "name": "Same name",
        "major_version": 1,
        "environment": "catalog",
        "status": "build",
        "current_published_version": None,
        "total": 25,
        "position": 1,
    }
    db.execute.side_effect = [
        result_rows([values(family_claimed=True), values(id=42, asset_type="column")]),
        result_rows([product]),
        result_rows(
            [
                {
                    "child_id": 42,
                    "id": 41,
                    "name": "application_register",
                    "asset_type": "table",
                    "qualified_name": "dap_catalog://dap_it/applications",
                    "total": 1,
                    "position": 1,
                }
            ]
        ),
    ]
    page = service.list_assets(db, principal(), ApplicationAssetFilters(limit=2))
    assert page.total == 2 and page.domain_id == 10 and len(page.items) == 2
    table, column = page.items
    assert table.products_total == 25 and table.products[0].status == "build"
    assert not table.available_for_new_product
    assert column.products_total == 0 and not column.products
    assert column.parents[0].id == 41 and column.parents_total == 1
    assert not column.family_claimed
    assert db.execute.call_count == 3 and db.scalars.call_count == 1
    membership_sql = (
        db.execute.call_args_list[1].args[0].compile(dialect=postgresql.dialect())
    )
    assert "row_number() OVER" in str(membership_sql) and "count(*) OVER" in str(
        membership_sql
    )
    assert 10 in membership_sql.params.values() and 20 in membership_sql.params.values()
    page_sql = str(
        db.execute.call_args_list[0].args[0].compile(dialect=postgresql.dialect())
    )
    assert "ORDER BY asset.id" in page_sql and "LIMIT" in page_sql
    assert "LIMIT" not in str(db.scalar.call_args.args[0])
    db.commit.assert_not_called()
    db.add.assert_not_called()


def test_empty_page_does_not_query_context():
    # Empty and offset-past-end pages preserve the authorized total and avoid unnecessary lookups.
    db = database()
    db.scalar.return_value = 12
    db.execute.return_value = result_rows([])
    page = service.list_assets(db, principal(), ApplicationAssetFilters(offset=100))
    assert page.total == 12 and page.items == []
    db.execute.assert_called_once()
    db.scalars.assert_not_called()


def test_duplicate_qualified_names_block_selection_without_exposing_other_assets():
    # Publication resolves exact Qualified Names globally; discovery exposes no conflicting Asset IDs or domains.
    db = database()
    db.scalars.return_value = ["dap_catalog://dap_it/applications"]
    db.execute.side_effect = [result_rows([]), result_rows([])]
    item = service.project_assets([mapping()], db, 10)[0]
    assert not item.programmatic_publication_eligible
    assert item.publication_blockers == [
        "Publication requires a unique, nonempty exact Qualified Name."
    ]
    assert item.products == []


def test_detail_reuses_domain_scope_and_batch_projection(monkeypatch):
    # Detail can return only the scoped row; metadata values are not copied from an unrestricted ORM Asset.
    db = database()
    db.execute.return_value.mappings.return_value.one_or_none.return_value = values()
    projection = MagicMock(return_value=[service.asset_result(mapping(), False)])
    monkeypatch.setattr(service, "project_assets", projection)
    item = service.read_asset(41, db, principal())
    assert item.id == 41
    compiled = db.execute.call_args.args[0].compile(dialect=postgresql.dialect())
    assert 10 in compiled.params.values() and 41 in compiled.params.values()
    projection.assert_called_once()
    db.commit.assert_not_called()


def test_missing_foreign_or_excluded_detail_is_404():
    # A guessed ID provides no existence signal about another domain or excluded inventory.
    db = database()
    db.execute.return_value.mappings.return_value.one_or_none.return_value = None
    with pytest.raises(HTTPException) as error:
        service.read_asset(41, db, principal())
    assert error.value.status_code == 404


@pytest.mark.parametrize(
    "failure,status",
    [
        ("disabled", 401),
        ("deleted", 401),
        ("foreign", 401),
        ("revoked", 401),
        ("expired", 401),
        ("no-permission", 403),
    ],
)
def test_service_rechecks_current_application_and_credential(failure, status):
    # Changes after HTTP authentication cannot preserve obsolete registration, credential or capability authority.
    db = database()
    application = db.get(ExternalApplication, 1)
    credential = db.get(ExternalAgentToken, 2)
    if failure == "disabled":
        application.enabled = False
    elif failure == "deleted":
        application.deleted_at = datetime(2026, 1, 1)
    elif failure == "foreign":
        application.domain_id = 20
    elif failure == "revoked":
        credential.revoked_at = datetime(2026, 1, 1)
    elif failure == "expired":
        credential.expires_at = datetime(2020, 1, 1)
    else:
        application.permissions = []
    with pytest.raises(HTTPException) as error:
        service.list_assets(db, principal(), ApplicationAssetFilters())
    assert error.value.status_code == status
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    "actor", [User(id=1), AgentPrincipal(1, 2, "Agent", 10, "reader", frozenset())]
)
def test_service_does_not_accept_humans_or_agents(actor):
    # Supported application reads do not widen MCP or human-session authentication.
    with pytest.raises(HTTPException) as error:
        service.require_reader(database(), actor)
    assert error.value.status_code == 403


@pytest.fixture
def api():
    # Exercise FastAPI's actual filter validation, dependency and response contract.
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_application_principal] = principal
    with TestClient(app) as client:
        yield app, client


@pytest.mark.parametrize(
    "query",
    [
        "offset=-1",
        "limit=0",
        "limit=101",
        "catalog_id=0",
        "source_system_id=-1",
        "parent_asset_id=0",
        "product_usage=published",
        "domain_id=20",
        "asset_type=",
        "qualified_name=",
    ],
)
def test_list_rejects_bad_filters_before_service(api, monkeypatch, query):
    # Domain cannot be selected by the request, and invalid bounds are errors rather than silent defaults.
    _app, client = api
    lookup = MagicMock()
    monkeypatch.setattr(service, "list_assets", lookup)
    assert client.get(f"/application/assets?{query}").status_code == 422
    lookup.assert_not_called()


def test_routes_expose_compact_usage_and_no_store(api, monkeypatch):
    # List includes the same safe Asset shape as detail, enabling bulk allocation checks without additional requests.
    _app, client = api
    item = service.asset_result(mapping(), False)
    monkeypatch.setattr(
        service,
        "list_assets",
        MagicMock(
            return_value=ApplicationAssetPage(
                domain_id=10,
                items=[item],
                total=1,
                offset=0,
                limit=50,
            )
        ),
    )
    monkeypatch.setattr(service, "read_asset", MagicMock(return_value=item))
    for path in ["/application/assets", "/application/assets/41"]:
        response = client.get(path)
        assert (
            response.status_code == 200
            and response.headers["cache-control"] == "no-store"
        )
        body = response.json()
        asset = body["items"][0] if "items" in body else body
        assert asset["products"] == [] and asset["products_total"] == 0
        assert asset["qualified_name"] == "dap_catalog://dap_it/applications"
        assert "metadata_json" not in asset
    assert client.get("/application/assets/0").status_code == 422


def test_real_dependency_requires_explicit_application_bearer():
    # A browser cookie is never used as fallback for these application-only endpoints.
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = database
    with TestClient(app) as client:
        client.cookies.set("session", "human")
        for path in ["/application/assets", "/application/assets/41"]:
            assert client.get(path).status_code == 401


def test_openapi_documents_filters_and_allocation_contract(api):
    # OpenAPI remains the single source for downstream generated clients.
    app, _client = api
    schema = app.openapi()
    operation = schema["paths"]["/application/assets"]["get"]
    parameters = {parameter["name"] for parameter in operation["parameters"]}
    assert {
        "catalog_id",
        "source_system_id",
        "parent_asset_id",
        "qualified_name",
        "product_usage",
        "asset_type",
        "offset",
        "limit",
    } <= parameters
    fields = schema["components"]["schemas"]["ApplicationAsset"]["properties"]
    assert {
        "products",
        "products_total",
        "family_claimed",
        "claimed_family_public_id",
        "available_for_new_product",
    } <= fields.keys()
    assert "metadata_json" not in fields


def test_product_claim_projection_is_correlated_to_authorized_domain():
    # The family UUID lookup must not disclose a claim whose Product entries all belong to another domain.
    sql = str(
        service.asset_query(10, ApplicationAssetFilters()).compile(
            dialect=postgresql.dialect()
        )
    )
    assert "data_product.domain_id" in sql
    assert "data_product.family_id = data_product_family.id" in sql
    assert "data_product_family.id = asset.product_family_id" in sql
    assert "asset.scan_eligible" in str(
        select(Asset.id).where(Asset.scan_eligible.is_(True))
    )
