"""Focused policy, authorization, query-contract, and route tests."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.authorization.capabilities import effective_capabilities
from app.authorization.principal import AgentPrincipal
from app.data_management_maturity import analysis
from app.data_management_maturity.definitions import (
    DEFINITIONS,
    DEFINITIONS_BY_KEY,
    KPI_KEYS,
)
from app.data_management_maturity.queries import (
    asset_population,
    cde_query,
    meaningful_business_value,
    products_query,
    use_case_query,
)
from app.data_management_maturity.router import get_maturity_reader
from app.data_management_maturity.schemas import (
    AttributionScope,
    EntitySummary,
    EvaluationMetadata,
    EvidencePagination,
    GovernanceContext,
    RecordExplanation,
)
from app.data_management_maturity.service import (
    _percentage,
    _resolve_scope,
    get_overview,
)
from app.main import app
from app.users.model import User


def test_registry_has_six_versioned_measurements() -> None:
    """Keep the initial KPI names and semantic versions stable for clients."""
    assert tuple(definition.key for definition in DEFINITIONS) == KPI_KEYS
    # Asset measurements now use effective assignments and scan eligibility; other definitions remain stable.
    for definition in DEFINITIONS:
        expected = (
            "2.0.0"
            if definition.key
            in {
                "data_assets_without_description",
                "data_assets_without_effective_data_owner",
            }
            else "1.0.0"
        )
        assert definition.definition_version == expected


@pytest.mark.parametrize(
    ("numerator", "denominator", "expected"),
    [(1, 16, 6.3), (0, 0, None), (3, 4, 75.0)],
)
def test_percentage_uses_half_up_rounding_and_explicit_empty_status(
    numerator: int, denominator: int, expected: float | None
) -> None:
    """Count ratios use decimal half-up rounding and represent empty scope clearly."""
    percentage, status = _percentage(numerator, denominator)
    assert percentage == expected
    assert status == ("not_applicable" if denominator == 0 else "available")


def test_nonadministrator_service_calls_stop_before_database_queries() -> None:
    """Direct service entry points enforce the same boundary as HTTP routes."""
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        get_overview(db, User(id=7, role="guest"))
    assert error.value.status_code == 403
    db.execute.assert_not_called()
    db.scalar.assert_not_called()


def test_disabled_administrator_service_call_is_unauthenticated() -> None:
    """A disabled User object cannot bypass the session authentication policy."""
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        get_overview(db, User(id=7, role="admin", is_disabled=True))
    assert error.value.status_code == 401
    db.execute.assert_not_called()


def test_explicit_central_steward_can_read_but_not_mutate() -> None:
    """The central platform role grants only the dedicated analytical read capability."""
    steward = User(id=17, role="central_data_steward")

    assert len(analysis.service.list_definitions(steward)) == 6
    capabilities = effective_capabilities(
        MagicMock(), steward, "data_management_maturity"
    )
    assert capabilities.read is True
    assert capabilities.edit is False
    assert capabilities.create is False
    assert capabilities.delete is False


def test_disabled_central_steward_is_denied_before_service_queries() -> None:
    """Suspension removes the analytical grant even when the platform role remains."""
    db = MagicMock()
    steward = User(id=17, role="central_data_steward", is_disabled=True)

    with pytest.raises(HTTPException) as error:
        analysis.get_governance_context(db, steward, "use_case", 1)

    assert error.value.status_code == 401
    db.execute.assert_not_called()


def test_agent_requires_the_explicit_enterprise_maturity_permission() -> None:
    """Domain-scoped agent identity alone does not grant enterprise maturity reads."""
    authorized = AgentPrincipal(
        agent_id=11,
        credential_id=12,
        name="analysis agent",
        domain_id=13,
        domain_role="reader",
        permissions=frozenset({"data_management_maturity:read"}),
    )
    unauthorized = AgentPrincipal(
        agent_id=11,
        credential_id=12,
        name="analysis agent",
        domain_id=13,
        domain_role="steward",
        permissions=frozenset(),
    )

    assert len(analysis.service.list_definitions(authorized)) == 6
    with pytest.raises(HTTPException) as error:
        analysis.service.list_definitions(unauthorized)
    assert error.value.status_code == 403


def test_agent_service_call_is_denied_before_database_queries() -> None:
    """Independent agents never inherit an administrator's maturity authority."""
    db = MagicMock()
    agent = AgentPrincipal(
        agent_id=11,
        credential_id=12,
        name="analysis agent",
        domain_id=13,
        domain_role="reader",
        permissions=frozenset(),
    )
    with pytest.raises(HTTPException) as error:
        get_overview(db, agent)
    assert error.value.status_code == 403
    db.execute.assert_not_called()


def test_explanation_and_context_services_authorize_before_database_reads() -> None:
    """Direct service consumers cannot bypass the HTTP authorization dependency."""
    db = MagicMock()
    guest = User(id=21, role="guest")

    with pytest.raises(HTTPException) as explanation_error:
        analysis.explain_record(
            db, guest, "use_cases_without_meaningful_business_value", 1
        )
    with pytest.raises(HTTPException) as context_error:
        analysis.get_governance_context(db, guest, "use_case", 1)

    assert explanation_error.value.status_code == 403
    assert context_error.value.status_code == 403
    db.execute.assert_not_called()
    db.scalar.assert_not_called()


def test_explanation_and_context_routes_share_alias_and_no_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both read surfaces keep the canonical and /api routes on one handler."""
    now = datetime.now(UTC)
    evaluation = EvaluationMetadata(
        evaluation_started_at=now,
        evaluation_completed_at=now,
        effective_contract_date=now.date(),
    )
    scope = AttributionScope(
        kind="domain",
        domain_id=1,
        domain_name="Customer",
        resolved_domain_ids=[1],
        include_enterprise_shared=False,
        include_unassigned=False,
        domain_scope="direct",
    )
    entity = EntitySummary(
        entity_type="use_case",
        entity_id=5,
        name="Customer insights",
        status="active",
        canonical_url="/use-cases/5",
    )
    explanation = RecordExplanation(
        definition=DEFINITIONS_BY_KEY["use_cases_without_meaningful_business_value"],
        entity=entity,
        authorization_scope="enterprise",
        applied_scope=scope,
        evaluation=evaluation,
        eligible=True,
        matches_numerator=False,
        reasons=[],
        evidence=[],
        evidence_pagination=EvidencePagination(
            offset=0, limit=25, returned=0, total=0, has_more=False, complete=True
        ),
        caveats=[],
    )
    context = GovernanceContext(
        entity=entity,
        authorization_scope="enterprise",
        applied_scope=scope,
        evaluation=evaluation,
        sections=[],
    )
    monkeypatch.setattr(analysis, "explain_record", lambda *args, **kwargs: explanation)
    monkeypatch.setattr(
        analysis,
        "get_governance_context",
        lambda *args, **kwargs: context,
    )
    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_maturity_reader] = lambda: User(
        id=1, role="central_data_steward"
    )
    try:
        client = TestClient(app)
        paths = (
            "/data-management-maturity/kpis/use_cases_without_meaningful_business_value/records/5/explanation",
            "/api/data-management-maturity/kpis/use_cases_without_meaningful_business_value/records/5/explanation",
            "/data-management-maturity/entities/use_case/5/context",
            "/api/data-management-maturity/entities/use_case/5/context",
        )
        responses = [client.get(path) for path in paths]
        assert all(response.status_code == 200 for response in responses)
        assert responses[0].json() == responses[1].json()
        assert responses[2].json() == responses[3].json()
        assert all(
            response.headers["cache-control"] == "no-store" for response in responses
        )
    finally:
        app.dependency_overrides = original_overrides


def test_context_rejects_sections_outside_entity_allowlist_before_queries() -> None:
    """Explicit context selection cannot turn into arbitrary graph traversal."""
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        analysis.get_governance_context(
            db,
            User(id=1, role="admin"),
            "use_case",
            1,
            sections=["assets"],
        )

    assert error.value.status_code == 422
    db.execute.assert_not_called()


def test_domain_scope_expands_descendants_without_rollup() -> None:
    """Selected descendants remain individual scope rows rather than parent totals."""
    db = MagicMock()
    db.execute.return_value.all.return_value = [
        SimpleNamespace(id=1, name="Parent", parent_domain_id=None),
        SimpleNamespace(id=2, name="Child", parent_domain_id=1),
        SimpleNamespace(id=3, name="Grandchild", parent_domain_id=2),
        SimpleNamespace(id=4, name="Other", parent_domain_id=None),
    ]
    scope, domains = _resolve_scope(db, [1], "descendants", False, False)
    assert scope.domain_ids == (1, 2, 3)
    assert scope.include_enterprise_shared is False
    assert scope.include_unassigned is False
    assert domains[4].parent_id is None


def test_invalid_empty_descendant_scope_is_rejected_before_queries() -> None:
    """A descendant filter cannot silently mean all Domains."""
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        _resolve_scope(db, None, "descendants", None, None)
    assert error.value.status_code == 422
    db.execute.assert_not_called()


def _postgresql_sql(statement) -> str:
    """Compile maturity policies against the supported PostgreSQL dialect."""
    return str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    ).upper()


def test_business_value_query_contains_deterministic_text_and_shape_rules() -> None:
    """The SQL policy handles placeholders, migrated names, units, and recurrence."""
    sql = _postgresql_sql(use_case_query())
    predicate = _postgresql_sql(meaningful_business_value())
    assert "REGEXP_REPLACE" in predicate
    assert "REGEXP" in predicate
    assert "EXPECTED BUSINESS VALUE" in predicate
    assert "RECURRING" in predicate
    assert "QUANTITATIVE" in predicate
    assert "TBD" in predicate and "UNKNOWN" in predicate
    assert "USE_CASE.STATUS = 'ACTIVE'" in sql
    assert "EXPECTED_VALUE" not in predicate


def test_other_population_builders_match_requested_contract_paths() -> None:
    """Generated SQL uses current contracts, direct term links, and designation counts."""
    product_sql = _postgresql_sql(products_query(date(2026, 10, 27)))
    asset_sql = _postgresql_sql(asset_population(include_ownership=False))
    cde_sql = _postgresql_sql(cde_query())
    assert "DATA_USE_CONTRACT_DATA_PRODUCT" in product_sql
    assert "DATA_USE_CONTRACT.STATUS IN ('APPROVED', 'IMPLEMENTED')" in product_sql
    assert "DATA_PRODUCT_USE_CASE" not in product_sql
    assert "DATA_PRODUCT_BUSINESS_TERM" in product_sql
    assert '(ASSET.DESCRIPTION COLLATE "C") ~' in asset_sql
    assert "'ARCHIVED'" not in asset_sql
    assert "CRITICAL_DATA_ELEMENTS.ID" in cde_sql
    assert "BUSINESS_TERM.PUBLISHED_REVISION_ID" not in cde_sql


def test_explanation_contract_projection_uses_contract_and_cross_domain_evidence() -> (
    None
):
    """Contract explanations project association and consumer scope without discovery joins."""
    sql = _postgresql_sql(analysis._contract_query(42, date(2026, 10, 27)))

    assert "DATA_USE_CONTRACT_DATA_PRODUCT.ID AS ASSOCIATION_ID" in sql
    assert "DATA_PRODUCT.DOMAIN_ID AS PRODUCT_DOMAIN_ID" in sql
    assert "USE_CASE.DOMAIN_ID AS USE_CASE_DOMAIN_ID" in sql
    assert "DATA_PRODUCT_USE_CASE" not in sql
    consumers_sql = _postgresql_sql(
        analysis._contract_consumers_query(42, date(2026, 10, 27))
    )
    assert "BOOL_OR(" in consumers_sql
    assert "GROUP BY" in consumers_sql


def test_administrator_routes_and_aliases_preserve_policy_and_no_store() -> None:
    """Canonical routes and the standard /api mount share administrator policy."""
    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_maturity_reader] = lambda: User(id=1, role="admin")
    try:
        client = TestClient(app)
        canonical = client.get("/data-management-maturity/kpis")
        alias = client.get("/api/data-management-maturity/kpis")
        assert canonical.status_code == alias.status_code == 200
        assert canonical.json() == alias.json()
        assert canonical.headers["cache-control"] == "no-store"
        assert len(canonical.json()) == 6
    finally:
        app.dependency_overrides = original_overrides


def test_guest_is_denied_on_both_route_forms_with_no_store() -> None:
    """A public-catalogue-independent administrator route remains private."""
    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_maturity_reader] = lambda: User(id=1, role="guest")
    try:
        client = TestClient(app)
        for path in (
            "/data-management-maturity/kpis",
            "/api/data-management-maturity/kpis",
        ):
            response = client.get(path)
            assert response.status_code == 403
            assert response.headers["cache-control"] == "no-store"
    finally:
        app.dependency_overrides = original_overrides


def test_anonymous_route_is_401_and_never_cacheable() -> None:
    """Anonymous access stays denied regardless of the catalogue's public mode."""
    client = TestClient(app)
    for path in (
        "/data-management-maturity/kpis",
        "/api/data-management-maturity/kpis",
    ):
        response = client.get(path)
        assert response.status_code == 401
        assert response.headers["cache-control"] == "no-store"


def test_unknown_query_parameter_is_rejected() -> None:
    """Unrecognized filters cannot be mistaken for supported current-state options."""
    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_maturity_reader] = lambda: User(id=1, role="admin")
    try:
        response = TestClient(app).get(
            "/data-management-maturity/overview?as_of=2020-01-01"
        )
        assert response.status_code == 422
        assert response.headers["cache-control"] == "no-store"
    finally:
        app.dependency_overrides = original_overrides


def test_unknown_kpi_path_key_returns_not_found_without_measurement_query() -> None:
    """A made-up URL key is a missing resource rather than an invalid KPI filter."""
    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_maturity_reader] = lambda: User(id=1, role="admin")
    try:
        response = TestClient(app).get(
            "/data-management-maturity/kpis/not-a-kpi/records"
        )
        assert response.status_code == 404
        assert response.headers["cache-control"] == "no-store"
    finally:
        app.dependency_overrides = original_overrides
