"""Existing Use Case MCP reads expose saved benefits without widening domain access."""

from decimal import Decimal

import pytest

from app.authorization.agent_scope import scoped_agent_session
from app.authorization.principal import AgentPrincipal
from app.business_values.model import BusinessValue
from app.mcp import service
from app.mcp.schemas import SearchUseCasesInput
from tests.business_values import test_business_values_mysql as benefits

pytestmark = benefits.pytestmark
benefit_world = benefits.world


@pytest.fixture
def saved_benefits(benefit_world):
    # Give each parent distinct benefits while allowing duplicate child matches for pagination checks.
    _client, db, admin, reader, cases = benefit_world
    values = [
        BusinessValue(
            use_case_id=cases[0].id,
            name="Portfolio licensing savings",
            value_type="QUANTITATIVE",
            category="COST_REDUCTION",
            estimated_value=Decimal("9999999999999999.99"),
            unit="EUR",
            frequency="RECURRING",
            recurrence_period="YEARLY",
            impact="HIGH",
            description="Consolidate duplicated subscriptions.",
            source="MANUAL",
        ),
        BusinessValue(
            use_case_id=cases[0].id,
            name="Portfolio resilience",
            value_type="QUALITATIVE",
            category="RISK_REDUCTION",
            frequency="ONE_OFF",
            impact="MEDIUM",
            description="Safer application retirement.",
            source="AI_GENERATED",
        ),
        BusinessValue(
            use_case_id=cases[1].id,
            name="Portfolio foreign benefit",
            value_type="QUALITATIVE",
            category="OTHER",
            frequency="ONE_OFF",
            impact="LOW",
            source="MANUAL",
        ),
    ]
    db.add_all(values)
    db.commit()
    return db, admin, reader, cases, values


def test_detail_and_search_preserve_structured_benefits_and_decimal_precision(
    saved_benefits,
):
    # MCP preserves individual measurements and provenance instead of inventing a combined financial total.
    db, _admin, reader, cases, values = saved_benefits
    detail = service.get_use_case(cases[0].id, db)
    body = detail.model_dump(mode="json")
    assert "expected_value" not in body
    assert body["business_values_truncated"] is False
    quantitative, qualitative = body["business_values"]
    assert quantitative["id"] == values[0].id
    assert quantitative["use_case_id"] == cases[0].id
    assert quantitative["estimated_value"] == "9999999999999999.99"
    assert quantitative["unit"] == "EUR"
    assert quantitative["category"] == "COST_REDUCTION"
    assert quantitative["frequency"] == "RECURRING"
    assert quantitative["recurrence_period"] == "YEARLY"
    assert quantitative["impact"] == "HIGH"
    assert quantitative["source"] == "MANUAL"
    assert quantitative["row_version"] == 1
    assert quantitative["created_at"] and quantitative["updated_at"]
    assert qualitative["value_type"] == "QUALITATIVE"
    assert qualitative["estimated_value"] is None and qualitative["unit"] is None
    assert qualitative["frequency"] == "ONE_OFF"
    assert qualitative["recurrence_period"] is None
    assert qualitative["source"] == "AI_GENERATED"
    found = service.search_use_cases(
        SearchUseCasesInput(query="subscriptions"), db, reader
    )
    assert found.pagination.total == 1
    assert found.items[0].business_values == detail.business_values
    # Two matching benefits produce one parent hit and predictable parent pagination.
    found = service.search_use_cases(
        SearchUseCasesInput(query="Portfolio", limit=1), db, reader
    )
    assert found.pagination.total == 2
    assert found.pagination.has_more
    assert len(found.items) == 1
    second = service.search_use_cases(
        SearchUseCasesInput(query="Portfolio", limit=1, offset=1), db, reader
    )
    assert second.items[0].id != found.items[0].id


def test_empty_benefits_and_explicit_truncation(saved_benefits, monkeypatch):
    # A bounded response distinguishes an empty list from a list with undisplayed saved records.
    db, _admin, reader, cases, values = saved_benefits
    monkeypatch.setattr(
        service,
        "settings",
        service.settings.model_copy(update={"max_returned_relationships": 1}),
    )
    detail = service.get_use_case(cases[0].id, db)
    assert [value.id for value in detail.business_values] == [values[0].id]
    assert detail.business_values_truncated
    summary = service.search_use_cases(
        SearchUseCasesInput(query="subscriptions"), db, reader
    ).items[0]
    assert summary.business_values == detail.business_values
    assert summary.business_values_truncated
    db.delete(values[2])
    db.flush()
    empty = service.get_use_case(cases[1].id, db)
    assert empty.business_values == [] and not empty.business_values_truncated


def test_benefit_search_respects_parent_domain_scope(saved_benefits):
    # An independent scoped search cannot discover another domain through its benefit wording.
    db, _admin, _reader, cases, values = saved_benefits
    actor = AgentPrincipal(
        1,
        1,
        "Scoped reader",
        cases[0].domain_id,
        "reader",
        frozenset({"use_case_search"}),
    )
    with scoped_agent_session(db, actor):
        found = service.search_use_cases(
            SearchUseCasesInput(query="Portfolio"), db, actor
        )
        assert found.pagination.total == 1
        assert [item.id for item in found.items] == [cases[0].id]
        assert [value.id for value in found.items[0].business_values] == [
            values[0].id,
            values[1].id,
        ]
        foreign = service.search_use_cases(
            SearchUseCasesInput(query="foreign benefit"), db, actor
        )
        assert foreign.pagination.total == 0 and foreign.items == []
