"""Typed navigation, authorized relationship completeness and exact metric populations."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy.dialects import postgresql

from app.authorization.principal import AgentPrincipal
from app.business_terms import asset_mapping_service as mappings
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.data_management_maturity import metric_measurement as metrics
from app.data_management_maturity.metric_catalogue import BY_ID
from app.data_products import service as products
from app.data_products.model import DataProduct
from app.mcp import runtime, schemas, service, tools
from app.users.model import User
from tests.mcp.test_mcp_contract_audit import call
from tests.mcp.test_mcp_contract_audit import mcp_client as mcp_client


def admin() -> User:
    """Synthetic central readers exercise calculations without weakening their permission boundary."""
    return User(id=7, role="admin", is_disabled=False)


@pytest.fixture
def product_world(monkeypatch):
    """Replace only paged persistence reads; retain response assembly and completeness logic."""
    data = {"cases": [], "terms": [], "assets": []}
    product = DataProduct(
        id=1,
        name="Product",
        definition="Definition",
        domain_id=1,
        data_product_owner_id=7,
        status="published",
        type="subject-oriented",
        update_frequency="daily",
        certification_status=False,
    )
    monkeypatch.setattr(products, "get_data_product_or_404", lambda *_: product)

    def reference(kind, identity, name, description, _db, domain_id=None):
        return schemas.EntityReference(
            id=identity,
            entity_type=kind,
            name=name,
            description=description,
            domain_id=domain_id,
            url=service.marketplace_url(kind, identity),
        )

    monkeypatch.setattr(service, "_reference", reference)
    monkeypatch.setattr(
        service,
        "_term_reference",
        lambda identity, *_: reference(
            "business_term", identity, "Duplicate name", "Definition", None
        ),
    )
    data["cases_read"] = MagicMock(
        side_effect=lambda *_args, offset, limit: (
            data["cases"][offset : offset + limit],
            len(data["cases"]),
        )
    )
    data["terms_read"] = MagicMock(
        side_effect=lambda *_args, offset, limit, **_kwargs: (
            data["terms"][offset : offset + limit],
            len(data["terms"]),
        )
    )
    data["assets_read"] = MagicMock(
        side_effect=lambda *_args, offset, limit, **_kwargs: SimpleNamespace(
            items=data["assets"][offset : offset + limit], total=len(data["assets"])
        )
    )
    monkeypatch.setattr(products, "list_use_case_page", data["cases_read"])
    monkeypatch.setattr(products, "list_business_term_link_page", data["terms_read"])
    monkeypatch.setattr(products, "list_linked_assets", data["assets_read"])
    return data


def populate(world, count):
    """Stable identities deliberately share labels so pagination cannot join by name."""
    world["cases"] = [
        SimpleNamespace(id=i, name="Same", description="", domain_id=1)
        for i in range(1, count + 1)
    ]
    world["terms"] = [SimpleNamespace(business_term_id=i) for i in range(1, count + 1)]
    world["assets"] = [
        SimpleNamespace(
            asset=SimpleNamespace(id=i, name="Same", display_name=None, description="")
        )
        for i in range(1, count + 1)
    ]


def read_product(**kwargs):
    """Use the legacy positional service signature plus optional additive page selectors."""
    return service.get_data_product(
        1, 3, True, False, True, True, MagicMock(), admin(), **kwargs
    )


@pytest.mark.parametrize("count", [0, 2, 3, 4])
def test_product_relationship_boundaries(product_world, count):
    """Zero, N-1, N and N+1 links disclose inclusion and authorized completeness separately."""
    populate(product_world, count)
    result = read_product()
    for field in ("linked_use_cases", "linked_business_terms", "linked_data_assets"):
        items, meta = getattr(result, field), getattr(result, field + "_meta")
        assert len(items) == min(count, 3)
        assert meta.included and meta.total == count and meta.returned == len(items)
        assert meta.complete == (count <= 3)
        assert meta.has_more == (count > 3)
        assert meta.next_offset == (3 if count > 3 else None)


def test_product_disabled_relationships_are_not_empty_results(product_world):
    """Disabled inclusion must not execute a query or claim an empty complete relationship."""
    result = service.get_data_product(
        1, 3, False, False, False, False, MagicMock(), admin()
    )
    for field in ("linked_use_cases", "linked_business_terms", "linked_data_assets"):
        assert getattr(result, field) == []
        meta = getattr(result, field + "_meta")
        assert meta.included is False
        assert meta.complete is meta.total is meta.has_more is meta.next_offset is None
    for field in ("cases_read", "terms_read", "assets_read"):
        product_world[field].assert_not_called()


@pytest.mark.parametrize("disabled", ["cases", "terms", "assets"])
def test_product_inclusion_flags_remain_independent(product_world, disabled):
    """The legacy include_relationships flag controls Use Cases only, not all three arrays."""
    populate(product_world, 3)
    included = [name != disabled for name in ("cases", "terms", "assets")]
    result = service.get_data_product(
        1, 3, included[0], False, included[1], included[2], MagicMock(), admin()
    )
    for name, field in zip(
        ("cases", "terms", "assets"),
        ("linked_use_cases", "linked_business_terms", "linked_data_assets"),
        strict=True,
    ):
        assert getattr(result, field + "_meta").included == (name != disabled)
        assert len(getattr(result, field)) == (0 if name == disabled else 3)


def test_product_pages_are_stable_and_legacy_arrays_remain_compatible(product_world):
    """All three independent offsets preserve IDs and the original response arrays."""
    populate(product_world, 6)
    first = read_product()
    last = read_product(
        use_cases_offset=3, business_terms_offset=3, data_assets_offset=3
    )

    class LegacyLists(BaseModel):
        linked_use_cases: list[schemas.EntityReference]
        linked_business_terms: list[schemas.EntityReference]
        linked_data_assets: list[schemas.EntityReference]

    legacy = LegacyLists.model_validate(first.model_dump())
    assert legacy.linked_business_terms == first.linked_business_terms
    for field in LegacyLists.model_fields:
        assert [
            item.id for item in getattr(first, field) + getattr(last, field)
        ] == list(range(1, 7))
        assert getattr(last, field + "_meta").complete is False
        assert getattr(last, field + "_meta").has_more is False


def test_authorization_metadata_does_not_disclose_hidden_existence(product_world):
    """Filtering metadata is policy-based, not a hidden-record count or presence flag."""
    populate(product_world, 2)
    reader = User(id=8, role="guest", is_disabled=False)
    result = service.get_data_product(
        1, 3, True, False, True, True, MagicMock(), reader
    )
    meta = result.linked_business_terms_meta
    assert meta is not None and meta.total == 2 and meta.complete
    assert meta.authorization_filtered and meta.inaccessible_records == "not_disclosed"
    assert meta.completeness_scope == "authorized_population"


def test_term_privacy_and_lifecycle_are_applied_before_paging():
    """Inspect the actual query, not a mocked assumption that names establish visibility."""
    db = MagicMock()
    db.scalar.return_value = 0
    db.scalars.return_value = []
    products.list_business_term_link_page(
        1, db, User(id=8, role="guest"), offset=3, limit=3
    )
    count_sql = str(
        db.scalar.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    page_sql = str(
        db.scalars.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert (
        "glossary.status = 'public'" in count_sql
        and "user_domain_responsibility" in count_sql
    )
    assert "SELECT authoritative_business_concept.archived" in count_sql
    assert "ELSE business_term.archived END IS false" in count_sql
    assert "'published'" in count_sql and "'draft'" in count_sql
    assert "'retired'" not in count_sql
    assert "LIMIT 3 OFFSET 3" in page_sql
    assert "ORDER BY data_product_business_term.id" in page_sql


def test_cross_domain_agent_relationships_are_filtered_before_counting():
    """A Product link does not make a foreign Use Case or private Term readable."""
    db = MagicMock()
    db.scalar.return_value = 0
    db.scalars.return_value = []
    actor = AgentPrincipal(1, 2, "Agent", 3, "reader", frozenset())
    products.list_use_case_page(1, db, actor, offset=0, limit=3)
    sql = str(
        db.scalar.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "use_case.domain_id = 3" in sql
    products.list_business_term_link_page(1, db, actor, offset=0, limit=3)
    sql = str(
        db.scalar.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "glossary.domain_id = 3" in sql and "glossary.status = 'public'" in sql


@pytest.mark.parametrize("status", list(CDEStatus))
def test_cde_search_keeps_duplicate_names_and_typed_term_ids(monkeypatch, status):
    """Lifecycle search results keep their authoritative Term identities even when names match."""
    db = MagicMock()
    db.execute.return_value.all.return_value = [(11, 101), (12, 202)]
    rows = [
        SimpleNamespace(
            id=i,
            title="Customer",
            entity_subtype=Criticality.HIGH,
            status=status,
            domain_id=1,
            domain_name="Claims",
            description="",
            owner_id=None,
            updated_at=datetime.now(UTC),
        )
        for i in (11, 12)
    ]
    search = MagicMock(
        return_value=SimpleNamespace(query="Customer", results=rows, total=2)
    )
    monkeypatch.setattr(service.search_service, "search_marketplace", search)
    result = service.search_critical_data_elements(
        schemas.SearchCriticalDataElementsInput(query="Customer", statuses=[status]),
        db,
        admin(),
    )
    assert [item.business_term_name for item in result.items] == [
        "Customer",
        "Customer",
    ]
    assert [item.business_term_id for item in result.items] == [101, 202]
    assert all(item.status == status for item in result.items)
    assert search.call_args.kwargs["statuses"] == [status]


def test_cde_visibility_change_does_not_emit_stale_term_name(monkeypatch):
    """A stale discovery row cannot bypass the independent authorized ID projection."""
    db = MagicMock()
    db.execute.return_value.all.return_value = []
    monkeypatch.setattr(
        service.search_service,
        "search_marketplace",
        lambda *_a, **_k: SimpleNamespace(
            query="Customer", results=[SimpleNamespace(id=11)], total=1
        ),
    )
    with pytest.raises(HTTPException) as changed:
        service.search_critical_data_elements(
            schemas.SearchCriticalDataElementsInput(query="Customer"), db, admin()
        )
    assert changed.value.status_code == 409
    assert "11" not in changed.value.detail


def test_explicit_mapping_page_uses_checked_term_and_direct_check_predicate(
    monkeypatch,
):
    """Mapping detail and headline share one query basis; archived and parent checks never qualify."""
    checked_term = MagicMock()
    monkeypatch.setattr(service.business_term_service, "readable_term", checked_term)
    db = MagicMock()
    db.scalar.side_effect = [3, 1]
    db.execute.return_value = [
        SimpleNamespace(
            id=10, name="Asset", display_name=None, status="active", checked=True
        )
    ]
    result = mappings.list_mapping_page(db, admin(), 101, offset=0, limit=1)
    checked_term.assert_called_once()
    assert result.total == 3 and result.with_active_checks == 1
    assert result.items[0].asset_id == 10 and result.items[0].has_active_check
    sql = str(
        mappings.eligible_mapping_pairs().compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert (
        "asset.status != 'archived'" in sql
        and "data_quality_check.status = 'active'" in sql
    )
    assert "data_quality_check.asset_id = business_term_asset_mapping.asset_id" in sql
    assert "data_product" not in sql and "asset_relationship" not in sql


def test_mapping_expansion_rechecks_private_term_and_asset_capability(monkeypatch):
    """A global Term detail grant does not automatically grant mapping expansion."""
    checked = MagicMock(side_effect=HTTPException(404, "Business term not found"))
    monkeypatch.setattr(service.business_term_service, "readable_term", checked)
    db = MagicMock()
    with pytest.raises(HTTPException):
        mappings.list_mapping_page(db, admin(), 101, offset=0, limit=5)
    db.execute.assert_not_called()
    checked.side_effect = None
    actor = AgentPrincipal(1, 2, "Agent", 3, "reader", frozenset({"business_term_get"}))
    with pytest.raises(HTTPException) as denied:
        mappings.list_mapping_page(db, actor, 101, offset=0, limit=5)
    assert denied.value.status_code == 403
    db.execute.assert_not_called()


def measurement():
    """One partial-coverage CDE qualifies; the unmapped approved CDE remains in the denominator."""
    return metrics.SharedMetricResult(
        metric_id="cde.configured_quality_coverage_pct",
        evaluated_at=datetime.now(UTC),
        requested_domain_ids=[1],
        resolved_domain_ids=[1],
        include_enterprise_shared=False,
        include_unassigned=False,
        lifecycle_filters=["APPROVED"],
        numerator=1,
        denominator=2,
        percentage=Decimal("50.0"),
        measurement_status="measured",
        completeness="complete",
        breakdowns={"partial_coverage": 1, "unmapped": 1},
    )


@pytest.mark.parametrize(
    "population, offset, count, expected_more",
    [
        ("denominator", 0, 2, False),
        ("denominator", 0, 1, True),
        ("denominator", 1, 1, False),
        ("numerator", 0, 1, False),
    ],
)
def test_exact_metric_population_preserves_denominators_and_ids(
    population, offset, count, expected_more
):
    """Exact records come from the measurement predicate, not legacy Product-derived coverage."""
    db = MagicMock()
    db.scalar.return_value = 2 if population == "denominator" else 1
    db.execute.return_value.all.return_value = [
        SimpleNamespace(
            entity_id=i,
            name="Same",
            classification="partial_coverage" if i == 1 else "unmapped",
            qualifies=i == 1,
            _mapping={"business_term_id": 100 + i},
        )
        for i in range(offset + 1, offset + 1 + count)
    ]
    result = metrics.list_metric_population(
        db, admin(), measurement(), population=population, offset=offset, limit=count
    )
    assert result.total == (2 if population == "denominator" else 1)
    assert result.has_more is expected_more
    assert result.records[0].business_term_id == 101 + offset
    query = str(
        db.execute.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "business_term_asset_mapping" in query and "'APPROVED'" in query
    assert (
        "data_product_asset" not in query and "data_product_business_term" not in query
    )
    assert result.completeness == ("partial" if offset or expected_more else "complete")


def test_population_count_drift_rejects_an_inconsistent_page():
    """A page cannot silently disagree with the authoritative measured denominator."""
    db = MagicMock()
    db.scalar.return_value = 3
    with pytest.raises(HTTPException) as changed:
        metrics.list_metric_population(
            db, admin(), measurement(), population="denominator"
        )
    assert changed.value.status_code == 409
    db.execute.assert_not_called()


def test_metric_detail_permission_is_independent_of_aggregate_permission():
    """Central maturity readers cannot use a headline grant to enumerate private Term identities."""
    db = MagicMock()
    db.scalar.return_value = 0
    db.execute.return_value.all.return_value = []
    result = metrics.list_metric_population(
        db,
        User(id=8, role="central_data_steward", is_disabled=False),
        measurement(),
        population="denominator",
    )
    assert result.total == 0 and result.records == []
    assert result.authorization_filtered and result.metric_population_complete is None
    assert result.completeness_scope == "authorized_population"
    sql = str(
        db.scalar.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert (
        "glossary.status = 'public'" in sql and "glossary.glossary_owner_id = 8" in sql
    )


def test_optional_metric_navigation_keeps_legacy_measurement_shape(monkeypatch):
    """The registered tool returns the same headline definition/counts with optional exact IDs."""
    import importlib

    module = importlib.import_module("app.mcp.tools.get_shared_metric")
    original = measurement()
    monkeypatch.setattr(module, "measure_shared_metric", lambda *_a, **_k: original)

    async def execute(_name, _request, operation, *, scope):
        assert scope == runtime._MATURITY_TOOL_SCOPE
        return operation(MagicMock(), admin())

    monkeypatch.setattr(runtime, "_execute", execute)
    result = asyncio.run(
        tools.get_shared_metric.fn(
            schemas.GetSharedMetricInput(metric_id=original.metric_id), MagicMock()
        )
    )
    assert metrics.SharedMetricResult.model_validate(result.model_dump()) == original
    assert result.definition == BY_ID[original.metric_id]
    assert result.records_page is None


@pytest.mark.parametrize(
    "field", ["actor_id", "role", "scope", "history", "maximum_score"]
)
def test_shared_metric_inputs_reject_unsupported_fields_without_echo(
    mcp_client, field, monkeypatch
):
    """Advertised extra-field rejection is enforced through real MCP transport with sanitized errors."""
    value = {
        "metric_id": "cde.configured_quality_coverage_pct",
        field: "credential-marker-do-not-echo",
    }
    with pytest.raises(ValidationError):
        metrics.SharedMetricInput.model_validate(value)
    with pytest.raises(ValidationError):
        schemas.GetSharedMetricInput.model_validate(value)
    execute = AsyncMock()
    monkeypatch.setattr(runtime, "_execute", execute)
    result = call(mcp_client, "data_management_get_metric", value)
    assert result["isError"] is True
    assert "credential-marker-do-not-echo" not in str(result)
    assert "invalid" in result["content"][0]["text"]
    execute.assert_not_called()
    assert (
        tools.get_shared_metric.parameters["properties"]["input"][
            "additionalProperties"
        ]
        is False
    )
