"""Sequential integration tests on a migrated, isolated PostgreSQL 8 *_test database."""
# ruff: noqa: F811

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy import delete, event, text

from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import SessionLocal, engine
from app.data_products import service as products
from app.data_products.model import DataProduct
from app.data_products.schemas import DataProductUpdate
from app.glossaries.model import Glossary
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.semantic_index.indexing.settings import WorkerSettings
from app.semantic_index.model import SemanticEmbeddingType as Kind
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.representations.builder import MarketplaceRepresentationBuilder
from app.semantic_index.retrieval.errors import Code, RetrievalError
from app.semantic_index.retrieval.fakes import SyntheticEmbedding, SyntheticVectorStore
from app.semantic_index.retrieval.planning import plan
from app.semantic_index.retrieval.repository import MarketplaceRepository
from app.semantic_index.retrieval.schemas import (
    Mode,
    RelatedEntitiesRequest,
    RetrievalContext,
    RetrievalRequest,
)
from app.semantic_index.retrieval.service import HybridRetrievalService
from app.semantic_index.retrieval.settings import RetrievalSettings
from app.semantic_index.vector_store.factory import specification_from_embedding
from app.semantic_index.vector_store.identity import point_id
from app.semantic_index.vector_store.schemas import VectorRecord
from app.use_cases.model import UseCaseBusinessTerm
from app.users.model import User
from tests.semantic_index.indexing.test_semantic_worker_mysql import World, world  # noqa: F401

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL 8 database ending in _test",
)


@pytest.fixture
def reader() -> Iterator[int]:
    with SessionLocal() as db, db.begin():
        user = User(
            username=f"retrieval-{uuid4().hex}",
            password="not-a-login-hash",
            email="reader@example.test",
            role="guest",
        )
        db.add(user)
        db.flush()
        identifier = user.id
    try:
        yield identifier
    finally:
        with SessionLocal() as db, db.begin():
            db.execute(delete(User).where(User.id == identifier))


async def records_for_world(
    world: World, embedding: SyntheticEmbedding
) -> tuple[VectorRecord, ...]:
    builder = MarketplaceRepresentationBuilder(WorkerSettings())
    with SessionLocal() as db:
        snapshots = [
            builder.build(db, kind, identifier, set(Kind))
            for kind, identifier in world.entities
        ]
    records = []
    for snapshot in snapshots:
        for item in snapshot.representations:
            encoded = await embedding.embed_query(item.text)
            records.append(
                VectorRecord(
                    point_id=point_id(
                        item.entity_type,
                        item.entity_id,
                        item.embedding_type,
                        encoded.model_id,
                        encoded.model_revision,
                        encoded.preprocessing_version,
                    ),
                    entity_type=item.entity_type,
                    entity_id=item.entity_id,
                    embedding_type=item.embedding_type,
                    model_id=encoded.model_id,
                    model_revision=encoded.model_revision,
                    dimensions=encoded.dimensions,
                    preprocessing_version=encoded.preprocessing_version,
                    builder_id="marketplace",
                    builder_version="v1",
                    content_hash=item.content_hash,
                    source_updated_at=item.source_updated_at,
                    indexed_at=datetime.now(UTC),
                    metadata=item.payload,
                    vector=encoded.vector,
                )
            )
    embedding.query_calls.clear()
    return tuple(records)


async def configured(world: World, reader: int):
    # Give relationship expansion statistics for the fresh, tiny graph before timed searches.
    with SessionLocal() as db, db.begin():
        db.execute(
            text(
                "ANALYZE domain, glossary, business_term, business_term_revision, "
                "data_product, use_case, data_product_use_case, data_product_business_term, "
                "use_case_business_term, business_term_relationship, relationship_type"
            )
        )
    settings = RetrievalSettings()
    repository = MarketplaceRepository(SessionLocal, settings)
    embedding = SyntheticEmbedding()
    store = SyntheticVectorStore(
        specification_from_embedding(embedding.info, "test_retrieval")
    )
    await store.upsert(await records_for_world(world, embedding))
    context = RetrievalContext(
        principal_id=reader,
        authorized_domain_ids=frozenset({world.domain}),
        is_administrator=False,
    )
    return (
        HybridRetrievalService(settings, repository, embedding, store),
        context,
        repository,
    )


@pytest.mark.parametrize(
    ("query", "kind", "match"),
    [
        ("Customer 360", Entity.DATA_PRODUCT, "exact_name"),
        ("Verzekeringnemer", Entity.BUSINESS_TERM, "exact_synonym"),
        ("Customer Ret", Entity.USE_CASE, "prefix"),
        ("Behoud klanten", Entity.USE_CASE, "phrase"),
        ("persoon polis", Entity.BUSINESS_TERM, "token_overlap"),
    ],
)
def test_mysql_keyword_approved_fields_synonyms_and_bounds(
    world: World, reader: int, query, kind, match
) -> None:
    settings = RetrievalSettings()
    repository = MarketplaceRepository(SessionLocal, settings)
    context = RetrievalContext(
        principal_id=reader, authorized_domain_ids=frozenset({world.domain})
    )
    selected = plan(
        RetrievalRequest(query=query, entity_types=(kind,)), context, settings
    )
    started = monotonic()
    found = repository.keyword(query, selected.filters, context, 1)
    assert len(found) == 1 and found[0].entity_type == kind
    assert found[0].keyword_matches[0].match_type == match
    assert monotonic() >= started
    assert not repository.keyword("%'zzzz_zzzz", selected.filters, context, 5)
    assert not repository.keyword("Draft private", selected.filters, context, 5)
    other = selected.filters.model_copy(update={"domain_ids": (2147483647,)})
    assert not repository.keyword(query, other, context, 5)


@pytest.mark.parametrize("mode", list(Mode))
def test_mysql_hybrid_current_metadata_and_evidence(
    world: World, reader: int, mode
) -> None:
    async def scenario():
        service, context, _ = await configured(world, reader)
        request = RetrievalRequest(query="Customer 360", search_mode=mode)
        response = await service.search(request, context)
        assert response.results and response.results[0].entity_id == world.product
        assert response.results[0].name == "Customer 360"
        if mode != Mode.KEYWORD:
            assert len(response.results[0].matched_embedding_types) == 2
        second = await service.search(request, context)
        assert second.results == response.results
        with SessionLocal() as db, db.begin():
            products.update_data_product(
                world.product,
                DataProductUpdate(name="Current renamed product"),
                db,
                db.get_one(User, world.user),
                commit=False,
            )
        current = await service.search(
            RetrievalRequest(query="Customer 360", search_mode=Mode.VECTOR), context
        )
        item = next(
            item for item in current.results if item.entity_type == Entity.DATA_PRODUCT
        )
        assert (
            item.name == "Current renamed product"
            and not item.explanation.exact_match_fields
        )
        with SessionLocal() as db, db.begin():
            db.get_one(DataProduct, world.product).status = "retired"
        retired = await service.search(
            RetrievalRequest(query="Customer 360", search_mode=Mode.VECTOR), context
        )
        assert all(item.entity_type != Entity.DATA_PRODUCT for item in retired.results)

    asyncio.run(scenario())


def test_mysql_private_glossary_is_hidden_from_unassigned_reader(
    world: World, reader: int
) -> None:
    async def scenario():
        service, context, _ = await configured(world, reader)
        with SessionLocal() as db, db.begin():
            db.get_one(Glossary, world.glossary).status = "private"
        for mode in Mode:
            response = await service.search(
                RetrievalRequest(
                    query="Policyholder",
                    search_mode=mode,
                    entity_types=(Entity.BUSINESS_TERM,),
                ),
                context,
            )
            assert world.term not in [item.entity_id for item in response.results]
        # Keyword and related-entity paths enforce the same privacy as vector hydration.
        response = await service.search(
            RetrievalRequest(query="Policyholder", search_mode=Mode.KEYWORD), context
        )
        assert world.term not in [item.entity_id for item in response.results]
        with pytest.raises(RetrievalError) as denied:
            await service.find_related(
                RelatedEntitiesRequest(
                    entity_type=Entity.BUSINESS_TERM, entity_id=world.term
                ),
                context,
            )
        assert denied.value.code == Code.AUTHORIZATION

    asyncio.run(scenario())


def test_mysql_relationships_direction_target_scope_and_current_edges(
    world: World, reader: int
) -> None:
    async def scenario():
        service, context, _ = await configured(world, reader)
        response = await service.find_related(
            RelatedEntitiesRequest(
                entity_type=Entity.USE_CASE,
                entity_id=world.use_case,
                target_entity_types=(Entity.BUSINESS_TERM,),
            ),
            context,
        )
        assert response.returned_count == 1
        evidence = response.results[0].explanation.matched_relationships[0]
        assert (
            evidence.direction == "outgoing"
            and evidence.relationship_type == "use_case_business_term"
        )
        assert response.results[0].name == "Policyholder"
        empty = await service.find_related(
            RelatedEntitiesRequest(
                entity_type=Entity.USE_CASE,
                entity_id=world.use_case,
                relationship_types=(),
            ),
            context,
        )
        assert not empty.results
        expanded = await service.search(
            RetrievalRequest(query="Policyholder", search_mode=Mode.KEYWORD), context
        )
        assert any(item.relationship_only for item in expanded.results)

    asyncio.run(scenario())


def test_mysql_batch_loading_has_constant_query_count_and_window_bound(
    world: World, reader: int
) -> None:
    settings = RetrievalSettings(keyword_scan_limit=1)
    repository = MarketplaceRepository(SessionLocal, settings)
    context = RetrievalContext(
        principal_id=reader, authorized_domain_ids=frozenset({world.domain})
    )
    filters = plan(RetrievalRequest(query="Customer"), context, settings).filters
    statements: list[str] = []
    budgets: list[int | None] = []

    def capture(connection, cursor, statement, parameters, context, executemany):
        statements.append(statement)
        budgets.append(
            context.execution_options.get("marketplace_statement_timeout_ms")
        )

    test_engine = SessionLocal.kw["bind"]
    event.listen(test_engine, "before_cursor_execute", capture)
    try:
        entities = repository.load(world.entities, filters, context)
        assert len(entities) == 3
        assert len(statements) <= 6
        assert (
            sum(
                "business_term_revision_property" in statement
                for statement in statements
            )
            == 1
        )
        assert all(
            budget is not None and budget > 0
            for statement, budget in zip(statements, budgets, strict=True)
            if "users" not in statement
            and "user_domain_responsibility" not in statement
        )
        found = repository.keyword("Customer", filters, context, 1)
        assert len(found) <= 1
        statements.clear()
        repository.keyword("x%' OR 1=1 --", filters, context, 1)
        assert statements and all(
            "x%' OR 1=1 --" not in statement for statement in statements
        )
    finally:
        event.remove(test_engine, "before_cursor_execute", capture)


def test_final_snapshot_removes_relationship_deleted_during_expansion(
    world: World, reader: int, monkeypatch
) -> None:
    async def scenario():
        service, context, repository = await configured(world, reader)
        original = repository.relationships

        def change_after_read(*args, **kwargs):
            links = original(*args, **kwargs)
            with SessionLocal() as db, db.begin():
                db.execute(
                    delete(UseCaseBusinessTerm).where(
                        UseCaseBusinessTerm.use_case_id == world.use_case,
                        UseCaseBusinessTerm.business_term_id == world.term,
                    )
                )
            return links

        monkeypatch.setattr(repository, "relationships", change_after_read)
        response = await service.search(
            RetrievalRequest(
                query="Customer Retention Analysis",
                search_mode=Mode.KEYWORD,
                entity_types=(Entity.USE_CASE, Entity.BUSINESS_TERM),
            ),
            context,
        )
        assert response.results and all(
            item.entity_type != Entity.BUSINESS_TERM for item in response.results
        )

    asyncio.run(scenario())


def test_curated_term_predicates_preserve_direction_and_require_publication(
    world: World, reader: int
) -> None:
    with SessionLocal() as db, db.begin():
        term = BusinessTerm(
            name="Risk category",
            definition="Working draft",
            status="draft",
            glossary_id=world.glossary,
            business_term_owner_id=world.user,
        )
        db.add(term)
        db.flush()
        revision = BusinessTermRevision(
            business_term_id=term.id,
            revision_number=1,
            name="Risk category",
            definition="Approved risk meaning",
            state="published",
            created_by_id=world.user,
            published_by_id=world.user,
            published_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db.add(revision)
        db.flush()
        term.published_revision_id = revision.id
        predicate = RelationshipType(
            glossary_id=world.glossary,
            key="related_to",
            label="Related to",
            allow_self=True,
            state="active",
            created_by_id=world.user,
            updated_by_id=world.user,
        )
        db.add(predicate)
        db.flush()
        for target in (term.id, world.term):
            db.add(
                BusinessTermRelationship(
                    subject_term_id=world.term,
                    object_term_id=target,
                    relationship_type_id=predicate.id,
                    owning_glossary_id=world.glossary,
                    state="published",
                    introduced_revision_id=world.revision,
                    created_by_id=world.user,
                    updated_by_id=world.user,
                )
            )
        term_id, revision_id, predicate_id = term.id, revision.id, predicate.id
    try:

        async def scenario():
            service, context, _ = await configured(world, reader)
            outgoing = await service.find_related(
                RelatedEntitiesRequest(
                    entity_type=Entity.BUSINESS_TERM,
                    entity_id=world.term,
                    target_entity_types=(Entity.BUSINESS_TERM,),
                    relationship_types=("business_term:related_to",),
                ),
                context,
            )
            assert outgoing.returned_count == 1
            assert outgoing.results[0].entity_id == term_id
            assert (
                outgoing.results[0].explanation.matched_relationships[0].direction
                == "outgoing"
            )
            incoming = await service.find_related(
                RelatedEntitiesRequest(
                    entity_type=Entity.BUSINESS_TERM,
                    entity_id=term_id,
                    target_entity_types=(Entity.BUSINESS_TERM,),
                ),
                context,
            )
            assert (
                incoming.results[0].explanation.matched_relationships[0].direction
                == "incoming"
            )
            with SessionLocal() as db, db.begin():
                db.get_one(RelationshipType, predicate_id).state = "retired"
            retired = await service.find_related(
                RelatedEntitiesRequest(
                    entity_type=Entity.BUSINESS_TERM,
                    entity_id=world.term,
                    target_entity_types=(Entity.BUSINESS_TERM,),
                ),
                context,
            )
            assert not retired.results

        asyncio.run(scenario())
    finally:
        with SessionLocal() as db, db.begin():
            db.execute(
                delete(BusinessTermRelationship).where(
                    BusinessTermRelationship.relationship_type_id == predicate_id
                )
            )
            db.execute(
                delete(RelationshipType).where(RelationshipType.id == predicate_id)
            )
            db.get_one(BusinessTerm, term_id).published_revision_id = None
            db.flush()
            db.execute(
                delete(BusinessTermRevision).where(
                    BusinessTermRevision.id == revision_id
                )
            )
            db.execute(delete(BusinessTerm).where(BusinessTerm.id == term_id))
