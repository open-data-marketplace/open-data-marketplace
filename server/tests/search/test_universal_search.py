from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.search import service
from app.users.model import User

client = TestClient(app)


@pytest.fixture
def search_context() -> Generator[tuple[MagicMock, User], None, None]:
    db = MagicMock()
    result = MagicMock()
    result.mappings.return_value = []
    result.all.return_value = []
    db.scalar.return_value = 0
    db.execute.return_value = result
    user = User(id=17, role="guest")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield db, user
    finally:
        app.dependency_overrides.clear()


def test_search_rejects_whitespace_query(search_context) -> None:
    response = client.get("/search", params={"q": "   "})

    assert response.status_code == 422
    assert response.json()["detail"] == "Search query cannot be empty"


def test_status_filter_requires_a_status_bearing_content_tab(search_context) -> None:
    response = client.get("/search", params={"q": "customer", "statuses": "active"})

    assert response.status_code == 422
    assert "require a content type" in response.json()["detail"]


def test_search_response_uses_authoritative_counts_and_query(search_context) -> None:
    response = client.get("/search", params={"q": " customer "})

    assert response.status_code == 200
    assert response.json() == {
        "query": "customer",
        "total": 0,
        "counts": {
            "logical_data_models": 0,
            "logical_entities": 0,
            "logical_attributes": 0,
            "business_rules": 0,
            "data_assets": 0,
            "data_products": 0,
            "business_terms": 0,
            "critical_data_elements": 0,
            "domains": 0,
            "use_cases": 0,
            "glossaries": 0,
            "users": 0,
        },
        "results": [],
        "facets": {
            "application_domains": [],
            "domains": [],
            "source_systems": [],
            "owners": [],
            "statuses": [],
        },
    }


def test_business_term_search_enforces_glossary_privacy_and_keeps_archive_rules() -> (
    None
):
    user = User(id=17, role="guest")
    statement = service._statement("business_term", "customer", user)
    assert statement is not None
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )

    assert "SELECT authoritative_business_concept.archived" in sql
    assert "ELSE business_term.archived END IS false" in sql
    # Public draft terms remain searchable; private terms require ownership or exact-domain governance.
    assert "glossary.status = 'public'" in sql
    assert "user_domain_responsibility.domain_id = glossary.domain_id" in sql
    assert "business_term.definition" in sql
    assert "business_term.name" in sql


@pytest.mark.parametrize("kind", ["data_asset", "data_product", "use_case"])
def test_draft_term_status_excludes_incompatible_content_tabs(kind) -> None:
    # Selecting draft terms must not send an unsupported status into other catalogue enum columns.
    assert (
        service._statement(
            kind, "customer", User(id=17, role="guest"), statuses=["draft"]
        )
        is None
    )


def test_shared_statuses_keep_only_values_supported_by_each_content_tab() -> None:
    # Cross-tab counts may share Published, but Draft is specific to Business Terms.
    statement = service._statement(
        "data_product",
        "customer",
        User(id=17, role="guest"),
        statuses=["draft", "published"],
    )
    assert statement is not None
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "data_product.status IN ('published')" in sql


def test_scoped_search_compiles_source_status_and_owner_filters() -> None:
    user = User(id=17, role="guest")
    asset_statement = service._statement(
        "data_asset",
        "customer",
        user,
        source_system_ids=[8],
    )
    product_statement = service._statement(
        "data_product",
        "customer",
        user,
        domain_ids=[4],
        statuses=["published"],
        owner_ids=[12],
    )
    assert asset_statement is not None
    assert product_statement is not None
    asset_sql = str(
        asset_statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    product_sql = str(
        product_statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )

    assert "asset.source_system_id IN (8)" in asset_sql
    assert "data_product.domain_id IN (4)" in product_sql
    assert "data_product.status IN ('published')" in product_sql
    assert "data_product.data_product_owner_id IN (12)" in product_sql
    assert "CASE" in product_sql


def test_people_are_searchable_by_unassigned_guests() -> None:
    statement = service._statement(
        "user",
        "customer",
        User(id=17, role="guest"),
    )

    # Profile discovery requires sign-in, not account-administration permission.
    assert statement is not None


def test_cde_search_compiles_canonical_term_privacy_and_optional_owner() -> None:
    # Designations inherit Term visibility even when discovered through non-name metadata.
    statement = service._statement(
        "critical_data_element", "privacy", User(id=17, role="guest")
    )
    assert statement is not None
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "critical_data_elements.justification" in sql
    assert "critical_data_elements.business_impact" in sql
    assert "business_term.definition" in sql
    assert "SELECT authoritative_business_concept.archived" in sql
    assert "ELSE business_term.archived END IS false" in sql
    assert "glossary.status = 'public'" in sql
    assert "LEFT OUTER JOIN users" in sql
    assert "Enterprise CDE" in sql


def test_suggestions_are_bounded_and_reuse_global_relevance(search_context) -> None:
    # One SQL result budget applies across entity types, unlike the grouped search overview previews.
    db, _ = search_context
    result = client.get("/search/suggestions", params={"q": " customer ", "limit": 4})
    assert result.status_code == 200
    assert result.json() == []
    statement = db.execute.call_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "UNION ALL" in sql
    assert "relevance" in sql
    assert sql.endswith("LIMIT 4")
    assert "LIMIT 3" not in sql


def test_suggestions_validate_scope_limit_and_short_queries(search_context) -> None:
    # Invalid caller parameters must not widen visibility or retrieve larger result pages.
    for params in [
        {"q": "c"},
        {"q": "customer", "limit": 5},
        {"q": "customer", "entity_type": "made-up"},
    ]:
        assert client.get("/search/suggestions", params=params).status_code == 422
    assert client.get("/search/suggestions", params={"q": "  "}).json() == []
    db, _ = search_context
    db.reset_mock()
    assert (
        client.get(
            "/search/suggestions",
            params={"q": "customer", "entity_type": "data_product"},
        ).status_code
        == 200
    )
    sql = str(
        db.execute.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "UNION ALL" not in sql
    assert "data_product" in sql


@pytest.mark.parametrize("reader", [User(id=17, is_disabled=True), User(role="guest")])
@pytest.mark.parametrize(
    "operation", [service.search_marketplace, service.search_suggestions]
)
def test_service_read_gate_precedes_queries_and_aggregate_work(reader, operation):
    # Disabled and unsaved human identities cannot bypass the HTTP sign-in gate through service calls.
    from fastapi import HTTPException

    db = MagicMock()
    with pytest.raises(HTTPException) as rejected:
        operation(db, reader, "customer")
    assert rejected.value.status_code == 403
    db.execute.assert_not_called()
    db.scalar.assert_not_called()


def test_anonymous_application_scope_fails_closed_instead_of_reinterpreting_a_data_domain():
    # Public projections do not expose Application-domain filter context; supplied IDs cannot broaden results.
    from app.discovery.catalogue import PublicCatalogue

    db = MagicMock()
    db.scalar.return_value = 0
    db.execute.return_value.all.return_value = []
    db.execute.return_value.mappings.return_value = []
    body = PublicCatalogue(db).search("customer", application_domain_ids=[7])
    assert body.total == 0 and body.facets.application_domains == []
    sql = str(
        db.execute.call_args_list[0]
        .args[0]
        .compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    )
    assert "WHERE false" in sql


def test_global_agent_discovery_does_not_bypass_logical_publication():
    # A global discovery grant changes domain reach, never the published-parent read contract.
    from app.authorization.principal import AgentPrincipal

    actor = AgentPrincipal(
        1, 2, "Search", 3, "reader", frozenset({"data_management_search"})
    )
    query = service._statement(
        "logical_attribute", "customer", actor, global_discovery=True
    )
    assert query is not None
    sql = str(
        query.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    for model in ("logical_data_model", "logical_entity", "logical_attribute"):
        assert f"{model}.status = 'published'" in sql
