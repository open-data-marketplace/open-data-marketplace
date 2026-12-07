"""Late lexical matches must survive catalogue size without bypassing visibility."""

import asyncio
from dataclasses import dataclass

import pytest
from sqlalchemy import insert
from sqlalchemy.orm import sessionmaker

from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.retrieval.errors import Code, RetrievalError
from app.semantic_index.retrieval.planning import plan
from app.semantic_index.retrieval.repository import MarketplaceRepository
from app.semantic_index.retrieval.schemas import (
    Mode,
    RetrievalContext,
    RetrievalPlan,
    RetrievalRequest,
)
from app.semantic_index.retrieval.service import HybridRetrievalService
from app.semantic_index.retrieval.settings import RetrievalSettings
from app.use_cases.model import UseCase
from app.users.model import User
from tests.conftest import isolated_catalogue

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL *_test database",
)

NAME = "Late catalogue beacon"
SYNONYM = "Unlisted lexical alias"


@dataclass
class Catalogue:
    repository: MarketplaceRepository
    context: RetrievalContext
    settings: RetrievalSettings


@pytest.fixture(scope="module")
def catalogue():
    # Every retained test record belongs to our unique schema, not the shared public catalogue.
    with isolated_catalogue("_keyword_test") as (isolated, _):
        sessions = sessionmaker(isolated)
        with sessions.begin() as db:
            owner = User(
                username="keyword-owner",
                email="owner@example.test",
                password="fixture",
                role="admin",
            )
            reader = User(
                username="keyword-reader",
                email="reader@example.test",
                password="fixture",
                role="guest",
            )
            db.add_all([owner, reader])
            db.flush()
            allowed = Domain(
                name="Allowed", description="", functional_owner_id=owner.id
            )
            disallowed = Domain(
                name="Disallowed", description="", functional_owner_id=owner.id
            )
            db.add_all([allowed, disallowed])
            db.flush()
            public = Glossary(
                name="Vocabulary",
                description="",
                domain_id=allowed.id,
                glossary_owner_id=owner.id,
                status="public",
            )
            private = Glossary(
                name="Private",
                description="",
                domain_id=allowed.id,
                glossary_owner_id=owner.id,
                status="private",
            )
            other = Glossary(
                name="Other",
                description="",
                domain_id=disallowed.id,
                glossary_owner_id=owner.id,
                status="public",
            )
            db.add_all([public, private, other])
            db.flush()
            # Six thousand eligible earlier identities do NOT match either unique query.
            names = [f"Neutral entry {i:06d}" for i in range(1, 6001)]
            names += [
                NAME,
                "Synonym destination",
                NAME,
                NAME,
                NAME,
                NAME + " continuation",
                NAME + " continuation",
                "Token target",
                "Literal 100%_signal",
            ]
            terms = [
                {
                    "id": i,
                    "glossary_id": private.id
                    if i == 6003
                    else other.id
                    if i == 6005
                    else public.id,
                    "business_term_owner_id": owner.id,
                    "name": name,
                    "definition": "",
                    "archived": i == 6004,
                }
                for i, name in enumerate(names, 1)
            ]
            db.connection().execute(insert(BusinessTerm.__table__), terms)
            db.connection().execute(
                insert(BusinessTermRevision.__table__),
                [
                    {
                        "id": i,
                        "business_term_id": i,
                        "revision_number": 1,
                        "name": name,
                        "definition": "Separated beacon and catalogue evidence"
                        if i == 6008
                        else "",
                        "state": "published",
                        "created_by_id": owner.id,
                    }
                    for i, name in enumerate(names, 1)
                ],
            )
            # The composite revision pointers and immutable properties use the real migrated constraints.
            from sqlalchemy import update

            db.connection().execute(
                update(BusinessTerm.__table__).values(
                    published_revision_id=BusinessTerm.id, status="published"
                )
            )
            db.connection().execute(
                insert(BusinessTermRevisionProperty.__table__),
                [
                    {
                        "revision_id": i,
                        "ordinal": 0,
                        "name": "synonym",
                        "value": SYNONYM,
                    }
                    for i in (6002, 6003, 6004, 6005)
                ],
            )
            # Late Use Cases exercise the indexed superset, including field boundaries and literal punctuation.
            case_names = [f"Neutral entry {i:06d}" for i in range(1, 6001)]
            case_names += [
                NAME,
                "Boundaryword",
                NAME,
                NAME,
                "Café 100%_\\signal",
                NAME + " continuation",
                NAME + " continuation",
                "Token target",
                "No lexical evidence",
            ]
            db.connection().execute(
                insert(UseCase.__table__),
                [
                    {
                        "id": i,
                        "name": name,
                        "description": "Tailword"
                        if i == 6002
                        else "Separated beacon and catalogue evidence"
                        if i == 6008
                        else "",
                        "business_objective": "",
                        "type": "offensive",
                        "use_case_owner_id": owner.id,
                        "domain_id": disallowed.id if i == 6004 else allowed.id,
                        "status": "retired" if i == 6003 else "active",
                    }
                    for i, name in enumerate(case_names, 1)
                ],
            )
            context = RetrievalContext(
                principal_id=reader.id, authorized_domain_ids=frozenset({allowed.id})
            )
        settings = RetrievalSettings(keyword_candidate_limit=3)
        yield Catalogue(MarketplaceRepository(sessions, settings), context, settings)


@pytest.mark.parametrize(
    ("query", "identifier", "match"),
    [(NAME, 6001, "exact_name"), (SYNONYM, 6002, "exact_synonym")],
)
@pytest.mark.parametrize("mode", [Mode.KEYWORD, Mode.HYBRID])
def test_late_unique_matches_and_vector_unavailable_fallback(
    catalogue: Catalogue, query: str, identifier: int, match: str, mode: Mode
) -> None:
    service = HybridRetrievalService(
        catalogue.settings, catalogue.repository, None, None
    )

    async def unavailable(query: str, plan: RetrievalPlan):
        raise RetrievalError(Code.VECTOR, transient=True)

    service.vector.retrieve = unavailable
    response = asyncio.run(
        service.search(
            RetrievalRequest(
                query=query,
                entity_types=(Entity.BUSINESS_TERM,),
                search_mode=mode,
                limit=1,
                include_relationship_expansion=False,
            ),
            catalogue.context,
        )
    )
    assert response.returned_count == 1
    assert response.results[0].entity_id == identifier
    assert response.results[0].explanation.exact_match_fields == (
        "name" if match == "exact_name" else "synonym",
    )
    assert response.degraded is (mode == Mode.HYBRID)
    if mode == Mode.HYBRID:
        assert response.warnings == ("retrieval_vector_temporarily_unavailable",)


def test_ranked_bounds_ties_and_explicit_ids(catalogue: Catalogue) -> None:
    filters = plan(
        RetrievalRequest(query=NAME, entity_types=(Entity.BUSINESS_TERM,)),
        catalogue.context,
        catalogue.settings,
    ).filters
    candidates = catalogue.repository.keyword(NAME, filters, catalogue.context, 3)
    assert [c.entity_id for c in candidates] == [6001, 6006, 6007]
    assert [c.keyword_matches[0].score for c in candidates] == [1000, 800, 800]
    assert [c.keyword_matches[0].rank for c in candidates] == [1, 2, 3]
    assert candidates == catalogue.repository.keyword(
        NAME, filters, catalogue.context, 3
    )
    assert not catalogue.repository.keyword(
        NAME,
        filters.model_copy(update={"entity_ids": (6002, 6003, 6004, 6005)}),
        catalogue.context,
        3,
    )
    for query, identifier, match in [
        (SYNONYM, 6002, "exact_synonym"),
        ("catalogue beacon", 6008, "token_overlap"),
        ("100%_", 6009, "phrase"),
        ("Literal 100%_", 6009, "prefix"),
    ]:
        selected = filters.model_copy(update={"entity_ids": (identifier,)})
        (candidate,) = catalogue.repository.keyword(
            query, selected, catalogue.context, 1
        )
        assert candidate.entity_id == identifier
        assert candidate.keyword_matches[0].match_type == match
    assert not catalogue.repository.keyword(
        "%'zzzz_zzzz", filters, catalogue.context, 3
    )


def test_use_case_prefilter_preserves_lexical_evidence_and_visibility(
    catalogue: Catalogue,
) -> None:
    filters = plan(
        RetrievalRequest(query=NAME, entity_types=(Entity.USE_CASE,)),
        catalogue.context,
        catalogue.settings,
    ).filters
    candidates = catalogue.repository.keyword(NAME, filters, catalogue.context, 3)
    assert [c.entity_id for c in candidates] == [6001, 6006, 6007]
    assert [c.keyword_matches[0].score for c in candidates] == [1000, 800, 800]
    assert not catalogue.repository.keyword(
        NAME,
        filters.model_copy(update={"entity_ids": (6003, 6004, 6009)}),
        catalogue.context,
        3,
    )
    for query, identifier, match, score in [
        ("Late catalogue", 6001, "prefix", 800),
        ("catalogue beacon", 6001, "phrase", 700),
        ("beacon Late", 6001, "token_overlap", 2),
        ("Boundaryword Tailword", 6002, "token_overlap", 2),
        ("CAFE", 6005, "prefix", 800),
        ("100%_\\signal", 6005, "phrase", 700),
        ("catalogue beacon", 6008, "token_overlap", 2),
    ]:
        selected = filters.model_copy(update={"entity_ids": (identifier,)})
        (candidate,) = catalogue.repository.keyword(
            query, selected, catalogue.context, 1
        )
        evidence = candidate.keyword_matches[0]
        assert candidate.entity_id == identifier
        assert (evidence.match_type, evidence.score) == (match, score)
    capped = MarketplaceRepository(
        catalogue.repository.sessions, RetrievalSettings(keyword_scan_limit=1)
    )
    (candidate,) = capped.keyword(NAME, filters, catalogue.context, 3)
    assert candidate.entity_id == 6001
