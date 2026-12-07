"""A new search type must have a complete API, query, count and filter registration."""

from typing import TypedDict, cast, get_args

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.search import service
from app.search.registry import SEARCH_REGISTRY, SearchFilter
from app.search.schemas import SearchCounts, SearchEntityType, SearchResultItem
from app.users.model import User


class Refinement(TypedDict, total=False):
    # Each test refinement uses a real named search parameter, so unsupported filters are checked precisely.
    domain_ids: list[int]
    application_domain_ids: list[int]
    source_system_ids: list[int]
    owner_ids: list[int]
    glossary_ids: list[int]
    linked_data_product_ids: list[int]


def test_registered_families_cover_the_api_vocabulary_and_count_contract_exactly():
    # A new API family must never be silently omitted from grouped results or their authoritative counts.
    assert tuple(SEARCH_REGISTRY) == get_args(SearchEntityType)
    count_fields = [entry.count_field for entry in SEARCH_REGISTRY.values()]
    assert len(count_fields) == len(set(count_fields))
    assert set(count_fields) == set(SearchCounts.model_fields)
    assert tuple(service.ENTITY_TYPES) == tuple(SEARCH_REGISTRY)
    assert service.COUNT_FIELDS == {
        kind: entry.count_field for kind, entry in SEARCH_REGISTRY.items()
    }
    assert service.STATUS_VALUES == {
        kind: entry.statuses
        for kind, entry in SEARCH_REGISTRY.items()
        if entry.statuses
    }


@pytest.mark.parametrize("kind", tuple(SEARCH_REGISTRY))
def test_every_registration_produces_the_shared_result_projection(
    kind: SearchEntityType,
):
    # Every reader-facing family supplies the fields required by results, suggestions and faceted discovery.
    query = service._statement(kind, "customer", User(id=17, role="guest"))
    assert query is not None
    assert set(query.selected_columns.keys()) == set(SearchResultItem.model_fields) | {
        "application_domain_id",
        "application_domain_name",
        "relevance",
    }
    # Compilation also catches incomplete joins and unbound builder context before a live search runs.
    assert f"'{kind}' AS entity_type" in str(
        query.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )


@pytest.mark.parametrize("kind", tuple(SEARCH_REGISTRY))
def test_unsupported_filter_dimensions_never_broaden_a_registered_query(
    kind: SearchEntityType,
):
    # Category capabilities drive both the filter gate and facet eligibility, rather than separate type lists.
    registration = SEARCH_REGISTRY[kind]
    refinements: dict[SearchFilter, Refinement] = {
        "domain": {"domain_ids": [4]},
        "application_domain": {"application_domain_ids": [4]},
        "source_system": {"source_system_ids": [4]},
        "owner": {"owner_ids": [4]},
        "glossary": {"glossary_ids": [4]},
        "linked_data_product": {"linked_data_product_ids": [4]},
    }
    for dimension, values in refinements.items():
        if dimension not in registration.filters:
            assert (
                service._statement(
                    kind, "customer", User(id=17, role="guest"), **values
                )
                is None
            )


def test_a_missing_registration_never_falls_through_to_people_search():
    # An accidentally unregistered future API family must fail explicitly rather than returning another family.
    with pytest.raises(HTTPException) as rejected:
        service._statement(
            cast(SearchEntityType, "unregistered_family"),
            "customer",
            User(id=17, role="guest"),
        )
    assert rejected.value.status_code == 422
