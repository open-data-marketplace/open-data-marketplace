import asyncio
import math
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.core.http_errors import (
    RequestValidationResponse,
    safe_request_validation_error,
)
from app.search.service import STATUS_VALUES
from app.semantic_index.model import SemanticEmbeddingType as Kind
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.retrieval.errors import Code, RetrievalError
from app.semantic_index.retrieval.evaluation import (
    ExpectedRelevance,
    load_dataset,
    relevance_metrics,
    run_evaluation,
)
from app.semantic_index.retrieval.factory import (
    authenticated_read_context,
    get_retrieval_service,
)
from app.semantic_index.retrieval.fakes import SyntheticEmbedding, synthetic_service
from app.semantic_index.retrieval.fusion import authorized_candidates, merge, rank
from app.semantic_index.retrieval.planning import normalize_query, plan
from app.semantic_index.retrieval.repository import Link, MarketplaceRepository
from app.semantic_index.retrieval.router import router
from app.semantic_index.retrieval.schemas import (
    AuthorizedRetrievalFilters,
    Candidate,
    DomainSummary,
    KeywordEvidence,
    LoadedEntity,
    Mode,
    RelatedEntitiesRequest,
    RelationshipEvidence,
    RetrievalContext,
    RetrievalErrorResponse,
    RetrievalRequest,
    VectorEvidence,
)
from app.semantic_index.retrieval.settings import RetrievalSettings
from app.semantic_index.vector_store.errors import VectorErrorCode, VectorStoreError
from app.users.model import User


def entity(
    kind=Entity.DATA_PRODUCT, identifier=1, name="Customer churn"
) -> LoadedEntity:
    return LoadedEntity(
        entity_type=kind,
        entity_id=identifier,
        name=name,
        description="Customer retention data",
        domain=DomainSummary(id=1, name="Customer"),
        status="active" if kind == Entity.USE_CASE else "published",
    )


def context(**kwargs) -> RetrievalContext:
    return RetrievalContext(principal_id=1, **kwargs)


@pytest.mark.parametrize(
    "values",
    [
        {"query": ""},
        {"query": "x" * 2001},
        {"query": "x", "entity_types": ["unknown"]},
        {"query": "x", "entity_types": ["data_product"] * 4},
        {"query": "x", "domain_ids": list(range(1, 102))},
        {"query": "x", "statuses": ["active"] * 21},
        {"query": "x", "relationship_depth": 2},
        {"query": "x", "limit": 51},
        {"query": "x", "limit": 0},
        {"query": "x", "offset": -1},
        {"query": "x", "offset": 501},
        {"query": "x", "search_mode": "llm"},
        {"query": "x", "minimum_score": float("nan")},
        {"query": "x", "core_weight": 9},
        {"query": "x", "principal_id": 1},
    ],
)
def test_request_rejects_unsafe_inputs(values) -> None:
    with pytest.raises(ValidationError):
        RetrievalRequest.model_validate(values)


@pytest.mark.parametrize(
    "values",
    [
        {"rrf_k": 0},
        {"core_weight": -1},
        {"core_weight": float("inf")},
        {"relationship_depth": 2},
        {"timeout_seconds": 0},
        {"max_limit": 40, "fusion_candidate_limit": 30},
        {"stage_timeout_seconds": 10},
        {"keyword_scan_limit": 10001},
    ],
)
def test_settings_bounds(values) -> None:
    with pytest.raises(ValidationError):
        RetrievalSettings.model_validate(values)


def test_normalization_preserves_language_quotes_and_hash() -> None:
    first = normalize_query('  Één   klant\r\nAPI "active  customer"  ', 2000)
    assert first.normalized == 'Één klant API "active  customer"'
    assert first.query_hash == normalize_query(first.normalized, 2000).query_hash
    assert (
        normalize_query("Welke data voor klantverloop?", 2000).normalized
        == "Welke data voor klantverloop?"
    )
    for query in (" \n ", "\ud800"):
        with pytest.raises(RetrievalError):
            normalize_query(query, 2000)


def test_plan_intersection_and_fail_closed() -> None:
    settings = RetrievalSettings()
    selected = plan(
        RetrievalRequest(
            query="x",
            domain_ids=(1, 2),
            entity_types=(Entity.DATA_PRODUCT, Entity.BUSINESS_TERM),
        ),
        context(
            authorized_domain_ids=frozenset({2, 3}),
            allowed_entity_types=frozenset({Entity.DATA_PRODUCT}),
        ),
        settings,
    )
    assert selected.filters.domain_ids == (2,)
    assert selected.filters.entity_types == (Entity.DATA_PRODUCT,)
    assert selected.vector_candidate_limit == 50
    assert (
        plan(
            RetrievalRequest(query="x", entity_types=()), context(), settings
        ).filters.entity_types
        == ()
    )
    assert (
        plan(
            RetrievalRequest(query="x"),
            context(authorized_domain_ids=frozenset()),
            settings,
        ).filters.domain_ids
        == ()
    )
    assert (
        plan(
            RetrievalRequest(query="x", relationship_depth=0), context(), settings
        ).relationship_seed_limit
        == 0
    )
    for request in (
        RetrievalRequest(query="x", classifications=("secret",)),
        RetrievalRequest(query="x", statuses=("unknown",)),
    ):
        with pytest.raises(RetrievalError):
            plan(request, context(), settings)
    assert (
        settings.policy_version
        != settings.model_copy(update={"core_weight": 2}).policy_version
    )


def test_keyword_bounds_follow_matching_and_global_ties(monkeypatch) -> None:
    # Each domain contributes bounded ranked matches; the caller receives one globally bounded list.
    db = MagicMock()
    db.__enter__.return_value = db
    db.execute.side_effect = [
        [SimpleNamespace(id=i, name="Same name", score=1000, match="exact_name")]
        for i in (100001, 100002, 100003)
    ]
    repository = MarketplaceRepository(
        lambda: db, RetrievalSettings(keyword_scan_limit=1)
    )
    monkeypatch.setattr(
        repository, "read_principal", lambda *_: User(id=1, role="guest")
    )
    filters = AuthorizedRetrievalFilters(
        entity_types=(Entity.BUSINESS_TERM, Entity.DATA_PRODUCT, Entity.USE_CASE)
    )
    candidates = repository.keyword("Same name", filters, context(), 2)
    assert [(c.entity_type, c.entity_id) for c in candidates] == [
        (Entity.BUSINESS_TERM, 100001),
        (Entity.DATA_PRODUCT, 100002),
    ]
    assert [c.keyword_matches[0].rank for c in candidates] == [1, 2]
    for call in db.execute.call_args_list:
        query = call.args[0]
        base = query.get_final_froms()[0].element
        assert base._limit_clause is None
        assert base._order_by_clauses == ()
        assert query._limit_clause.value == 1
        assert list(query.selected_columns.keys()) == ["id", "name", "score", "match"]


@pytest.mark.parametrize(
    "kind",
    (Entity.DATA_PRODUCT, Entity.USE_CASE),
)
def test_draft_and_archived_projection_statuses_match_entity_enum(kind) -> None:
    repository = MarketplaceRepository(lambda: Session(), RetrievalSettings())
    query = repository.projection(
        kind,
        AuthorizedRetrievalFilters(
            entity_types=(kind,), include_drafts=True, include_archived=True
        ),
        User(id=1, role="guest"),
    )
    parameters = query.compile(dialect=postgresql.dialect()).params.values()
    parameter_values = {
        value
        for parameter in parameters
        for value in (
            parameter if isinstance(parameter, (tuple, list)) else (parameter,)
        )
        if isinstance(value, str)
    }
    status_values = parameter_values & set(
        (
            "published",
            "active",
            "draft",
            "archived",
            "ideation",
            "design",
            "build",
            "proposed",
            "retired",
            "contained",
        )
    )
    assert status_values == set(STATUS_VALUES[kind.value])


def test_weighted_rrf_exact_boost_and_type_identity() -> None:
    first = entity()
    other = entity(Entity.BUSINESS_TERM, name="Different")
    candidate = Candidate(
        entity_type=first.entity_type,
        entity_id=first.entity_id,
        vector_matches=(
            VectorEvidence(
                embedding_type=Kind.CORE,
                rank=1,
                score=-0.2,
                point_id="a",
                content_hash="a" * 64,
            ),
            VectorEvidence(
                embedding_type=Kind.CONTEXT,
                rank=2,
                score=0.9,
                point_id="b",
                content_hash="b" * 64,
            ),
        ),
        keyword_matches=(
            KeywordEvidence(
                rank=3, score=9000, match_type="exact_name", matched_fields=("name",)
            ),
        ),
    )
    other_candidate = Candidate(
        entity_type=other.entity_type, entity_id=other.entity_id
    )
    candidates = merge((candidate, candidate, other_candidate))
    assert (
        len(candidates) == 2 and len(candidates[candidate.identity].vector_matches) == 2
    )
    result = rank(
        candidates,
        {candidate.identity: first, other_candidate.identity: other},
        "Customer churn",
        (1,),
        RetrievalSettings(),
        diagnostics=True,
    )[0]
    expected = 1 / 61 + 1 / 62 + 1 / 63 + 0.3 + 0.1
    assert math.isclose(result.score, expected)
    breakdown = result.score_breakdown
    assert breakdown and math.isclose(
        sum(
            breakdown.model_dump(
                exclude={"final_score", "scoring_policy_version"}
            ).values()
        ),
        result.score,
    )
    changed = candidate.model_copy(
        update={
            "vector_matches": tuple(
                item.model_copy(update={"score": 0.01})
                for item in candidate.vector_matches
            )
        }
    )
    assert (
        rank(
            merge((changed,)),
            {candidate.identity: first},
            "Customer churn",
            (1,),
            RetrievalSettings(),
            diagnostics=True,
        )[0].score
        == result.score
    )
    assert len(result.explanation.summary_reasons) <= 6


def test_hidden_rank_does_not_affect_authorized_score() -> None:
    visible, hidden = entity(), entity(identifier=99)
    candidates = merge(
        Candidate(
            entity_type=item.entity_type,
            entity_id=item.entity_id,
            vector_matches=(
                VectorEvidence(
                    embedding_type=Kind.CORE,
                    rank=rank,
                    score=0.5,
                    point_id=str(item.entity_id),
                    content_hash="a" * 64,
                ),
            ),
        )
        for rank, item in enumerate((hidden, visible), 1)
    )
    kept = authorized_candidates(
        candidates, {(visible.entity_type, visible.entity_id): visible}
    )
    assert len(kept) == 1 and next(iter(kept.values())).vector_matches[0].rank == 1


@pytest.mark.parametrize("mode", list(Mode))
def test_end_to_end_modes_and_determinism(mode: Mode) -> None:
    async def scenario():
        service = await synthetic_service(
            (entity(), entity(Entity.USE_CASE, name="Retention"))
        )
        request = RetrievalRequest(query="Customer churn", search_mode=mode)
        first = await service.search(request, context(is_administrator=True))
        second = await service.search(request, context(is_administrator=True))
        assert first.results == second.results
        assert first.results[0].name == "Customer churn"
        assert all(item.score_breakdown is not None for item in first.results)
        assert isinstance(service.vector.embedding, SyntheticEmbedding)
        if mode == Mode.KEYWORD:
            assert service.vector.embedding and not service.vector.embedding.query_calls
        else:
            assert (
                service.vector.embedding
                and service.vector.embedding.query_calls == ["Customer churn"] * 2
            )
            assert first.results[0].matched_embedding_types == tuple(sorted(Kind))

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("failure", "transient", "degraded"),
    [
        (Code.VECTOR, True, True),
        (Code.KEYWORD, True, True),
        (Code.CONFIGURATION, False, False),
        (Code.AUTHORIZATION, False, False),
    ],
)
def test_hybrid_degradation_policy(failure, transient, degraded, monkeypatch) -> None:
    async def scenario():
        service = await synthetic_service((entity(),))
        error = RetrievalError(failure, transient=transient)
        if failure == Code.KEYWORD:

            def fail(*args):
                raise error

            monkeypatch.setattr(service.repository, "keyword", fail)
        else:
            monkeypatch.setattr(
                service.vector, "retrieve", AsyncMock(side_effect=error)
            )
        if degraded:
            response = await service.search(
                RetrievalRequest(query="Customer"), context()
            )
            assert (
                response.degraded and len(response.warnings) == 1 and response.results
            )
        else:
            with pytest.raises(RetrievalError):
                await service.search(RetrievalRequest(query="Customer"), context())

    asyncio.run(scenario())


def test_single_source_and_both_source_failures_do_not_degrade(monkeypatch) -> None:
    async def scenario():
        service = await synthetic_service((entity(),))
        monkeypatch.setattr(
            service.vector,
            "retrieve",
            AsyncMock(side_effect=RetrievalError(Code.VECTOR, transient=True)),
        )
        with pytest.raises(RetrievalError):
            await service.search(
                RetrievalRequest(query="Customer", search_mode=Mode.VECTOR), context()
            )

        def fail(*args):
            raise RetrievalError(Code.KEYWORD, transient=True)

        monkeypatch.setattr(service.repository, "keyword", fail)
        for mode in (Mode.KEYWORD, Mode.HYBRID):
            with pytest.raises(RetrievalError):
                await service.search(
                    RetrievalRequest(query="Customer", search_mode=mode), context()
                )

    asyncio.run(scenario())


def test_unauthorized_hits_and_hidden_paths_are_absent(monkeypatch, caplog) -> None:
    async def scenario():
        visible, secret = (
            entity(name="Visible"),
            entity(Entity.BUSINESS_TERM, 99, "Private exact name"),
        )
        link = Link(
            (visible.entity_type, visible.entity_id),
            RelationshipEvidence(
                source_entity_type=secret.entity_type,
                source_entity_id=secret.entity_id,
                relationship_type="data_product_business_term",
                direction="incoming",
                seed_rank=1,
                weight=1,
            ),
        )
        service = await synthetic_service(
            (visible, secret),
            (link,),
            hidden=frozenset({(secret.entity_type, secret.entity_id)}),
        )
        response = await service.search(
            RetrievalRequest(query="Private exact name"), context()
        )
        serialized = response.model_dump_json()
        assert "Private exact name" not in serialized.replace(response.query, "")
        assert all(item.entity_id != 99 for item in response.results)
        assert all(
            not item.explanation.matched_relationships for item in response.results
        )
        assert (
            response.total_candidates_considered is None
            and not response.stage_elapsed_ms
        )
        assert all(item.score_breakdown is None for item in response.results)
        with pytest.raises(RetrievalError):
            await service.find_related(
                RelatedEntitiesRequest(entity_type=secret.entity_type, entity_id=99),
                context(),
            )
        assert "Private exact name" not in caplog.text

    asyncio.run(scenario())


def test_relationship_only_and_current_metadata(monkeypatch) -> None:
    async def scenario():
        source, target = entity(name="Seed"), entity(Entity.USE_CASE, name="Fresh name")
        link = Link(
            (target.entity_type, target.entity_id),
            RelationshipEvidence(
                source_entity_type=source.entity_type,
                source_entity_id=1,
                relationship_type="data_product_use_case",
                direction="outgoing",
                seed_rank=1,
                weight=1,
            ),
        )
        service = await synthetic_service((source, target), (link,))
        response = await service.search(
            RetrievalRequest(query="Seed", search_mode=Mode.KEYWORD), context()
        )
        assert {item.name for item in response.results} == {"Seed", "Fresh name"}
        related = next(item for item in response.results if item.name == "Fresh name")
        assert (
            related.relationship_only
            and related.explanation.matched_relationships[0].path_length == 1
        )
        direct = await service.find_related(
            RelatedEntitiesRequest(
                entity_type=source.entity_type,
                entity_id=1,
                target_entity_types=(Entity.USE_CASE,),
            ),
            context(),
        )
        assert direct.returned_count == 1
        assert direct.results[0].name == "Fresh name"

    asyncio.run(scenario())


def test_timeout_and_cancellation_cleanup(monkeypatch) -> None:
    async def scenario():
        service = await synthetic_service(
            (entity(),),
            settings=RetrievalSettings(
                timeout_seconds=0.03, stage_timeout_seconds=0.02
            ),
        )
        finished = asyncio.Event()

        async def slow(*args):
            try:
                await asyncio.sleep(5)
            finally:
                finished.set()

        monkeypatch.setattr(service.vector, "retrieve", slow)
        response = await service.search(RetrievalRequest(query="Customer"), context())
        assert response.degraded and finished.is_set()
        finished.clear()
        task = asyncio.create_task(
            service.search(
                RetrievalRequest(query="Customer", search_mode=Mode.VECTOR), context()
            )
        )
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert finished.is_set()

    asyncio.run(scenario())


def test_incompatible_vector_results_do_not_degrade(monkeypatch) -> None:
    async def scenario():
        service = await synthetic_service((entity(),))
        assert service.vector.store
        monkeypatch.setattr(
            service.vector.store,
            "search",
            AsyncMock(side_effect=VectorStoreError(VectorErrorCode.INCOMPATIBLE)),
        )
        with pytest.raises(RetrievalError) as error:
            await service.search(RetrievalRequest(query="Customer"), context())
        assert error.value.code == Code.CONFIGURATION

    asyncio.run(scenario())


def test_api_auth_contract_and_error_mapping() -> None:
    service = asyncio.run(synthetic_service((entity(),)))
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_retrieval_service] = lambda: service
    with TestClient(app) as client:
        assert (
            client.post("/semantic-search", json={"query": "Customer"}).status_code
            == 401
        )
        app.dependency_overrides[authenticated_read_context] = lambda: context()
        response = client.post("/semantic-search", json={"query": "Customer"})
        assert response.status_code == 200
        body = response.json()
        assert (
            body["returned_count"] == 1
            and body["results"][0]["score_breakdown"] is None
        )
        assert (
            "query_vector" not in response.text
            and "vector_matches" not in response.text
        )
        assert (
            client.post(
                "/semantic-search", json={"query": "x", "is_administrator": True}
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/semantic-search", json={"query": "x", "classifications": ["secret"]}
            ).status_code
            == 404
        )
        assert client.get("/entities/data_product/1/related").status_code == 200
        assert client.get("/entities/data_product/999/related").status_code == 404
        assert "/semantic-search" in app.openapi()["paths"]


@pytest.mark.parametrize(
    "method,path,payload",
    [
        ("POST", "/semantic-search", {"query": "Customer"}),
        ("GET", "/entities/data_product/1/related", None),
    ],
)
@pytest.mark.parametrize("code", tuple(Code))
def test_documented_retrieval_errors_preserve_exact_public_bodies(
    method, path, payload, code
):
    # Every public code retains its existing status and never includes the private failure cause.
    error = RetrievalError(code)
    error.__cause__ = RuntimeError("private provider credential")
    service = SimpleNamespace(
        search=AsyncMock(side_effect=error), find_related=AsyncMock(side_effect=error)
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_retrieval_service] = lambda: service
    app.dependency_overrides[authenticated_read_context] = lambda: context()
    with TestClient(app) as client:
        response = client.request(method, path, json=payload)
    status = {Code.INPUT: 422, Code.AUTHORIZATION: 404, Code.TIMEOUT: 504}.get(
        code, 503
    )
    assert response.status_code == status
    assert response.json() == {"detail": {"code": code.value}}
    RetrievalErrorResponse.model_validate(response.json())
    operation = app.openapi()["paths"][
        path if method == "POST" else "/entities/{entity_type}/{entity_id}/related"
    ][method.lower()]
    assert code.value in operation["responses"][str(status)]["description"]


@pytest.mark.parametrize(
    "method,path,payload,structured",
    [
        ("POST", "/semantic-search", {}, False),
        (
            "POST",
            "/semantic-search",
            {"query": "x", "domain_ids": ["private invalid input"]},
            False,
        ),
        ("GET", "/entities/unknown/1/related", None, False),
        ("GET", "/entities/data_product/1/related?limit=0", None, False),
        ("GET", "/entities/data_product/0/related", None, True),
        ("GET", "/entities/data_product/2147483648/related", None, True),
    ],
)
def test_openapi_422_union_covers_actual_safe_validation_and_retrieval_input(
    method, path, payload, structured
):
    # Request validation and semantic input failures intentionally have different detail shapes.
    app = FastAPI()
    app.add_exception_handler(RequestValidationError, safe_request_validation_error)
    app.include_router(router)
    app.dependency_overrides[get_retrieval_service] = lambda: SimpleNamespace()
    app.dependency_overrides[authenticated_read_context] = lambda: context()
    with TestClient(app) as client:
        response = client.request(method, path, json=payload)
    assert response.status_code == 422
    TypeAdapter(RequestValidationResponse | RetrievalErrorResponse).validate_python(
        response.json()
    )
    assert isinstance(response.json()["detail"], dict if structured else list)
    assert "private invalid input" not in response.text
    for route, operations in app.openapi()["paths"].items():
        operation = operations["post" if route == "/semantic-search" else "get"]
        schemas = operation["responses"]["422"]["content"]["application/json"][
            "schema"
        ]["anyOf"]
        assert {schema["$ref"].rsplit("/", 1)[-1] for schema in schemas} == {
            "RequestValidationResponse",
            "RetrievalErrorResponse",
        }


def test_related_missing_and_inaccessible_entities_have_identical_documented_errors():
    # A known out-of-scope record must not be distinguishable from a nonexistent identity.
    hidden = entity(identifier=2).model_copy(
        update={"domain": DomainSummary(id=2, name="Private")}
    )
    service = asyncio.run(synthetic_service((entity(), hidden)))
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_retrieval_service] = lambda: service
    app.dependency_overrides[authenticated_read_context] = lambda: context(
        authorized_domain_ids=frozenset({1})
    )
    with TestClient(app) as client:
        responses = [
            client.get(f"/entities/data_product/{identifier}/related")
            for identifier in (2, 999)
        ]
    assert all(response.status_code == 404 for response in responses)
    assert (
        responses[0].json()
        == responses[1].json()
        == {"detail": {"code": Code.AUTHORIZATION.value}}
    )


def test_evaluation_exact_metrics_and_no_leakage() -> None:
    expected = (
        ExpectedRelevance(entity_type=Entity.DATA_PRODUCT, entity_id=1, grade=3),
        ExpectedRelevance(entity_type=Entity.DATA_PRODUCT, entity_id=2, grade=1),
    )
    actual = ((Entity.DATA_PRODUCT, 2), (Entity.DATA_PRODUCT, 1))
    metrics = relevance_metrics(actual, expected)
    assert metrics["recall_at_10"] == 1 and metrics["mrr"] == 1
    assert metrics["ndcg_at_10"] is not None
    assert math.isclose(
        metrics["ndcg_at_10"], (1 + 7 / math.log2(3)) / (7 + 1 / math.log2(3))
    )
    report = asyncio.run(run_evaluation(load_dataset()))
    assert report["case_count"] == 7
    comparisons = report["comparisons"]
    assert isinstance(comparisons, dict)
    assert all(item["unauthorized_leakage_count"] == 0 for item in comparisons.values())


@pytest.mark.parametrize("failure", ["count", "model", "preprocessing", "dimension"])
def test_untrusted_vector_contracts_fail_without_degradation(
    failure, monkeypatch
) -> None:
    async def scenario():
        service = await synthetic_service((entity(),))
        assert service.vector.store
        original = service.vector.store.search
        if failure in {"count", "model"}:

            async def invalid(request):
                result = await original(request)
                return result.model_copy(
                    update={"count": 999}
                    if failure == "count"
                    else {"model_revision": "wrong"}
                )

            monkeypatch.setattr(service.vector.store, "search", invalid)
        else:
            assert service.vector.embedding
            encode = service.vector.embedding.embed_query

            async def invalid_embedding(text):
                result = await encode(text)
                return result.model_copy(
                    update={"preprocessing_version": "wrong"}
                    if failure == "preprocessing"
                    else {"dimensions": 7}
                )

            monkeypatch.setattr(
                service.vector.embedding, "embed_query", invalid_embedding
            )
        with pytest.raises(RetrievalError):
            await service.search(RetrievalRequest(query="Customer"), context())

    asyncio.run(scenario())


def test_authoritative_load_failure_never_degrades(monkeypatch) -> None:
    async def scenario():
        service = await synthetic_service((entity(),))

        def fail(*args):
            raise RetrievalError(Code.AUTHORIZATION)

        monkeypatch.setattr(service.repository, "load", fail)
        with pytest.raises(RetrievalError) as error:
            await service.search(RetrievalRequest(query="Customer"), context())
        assert error.value.code == Code.AUTHORIZATION

    asyncio.run(scenario())


def test_fusion_benchmark_is_bounded_without_timing_thresholds() -> None:
    from time import monotonic

    settings = RetrievalSettings(fusion_candidate_limit=200)
    entities = {
        (Entity.DATA_PRODUCT, identifier): entity(
            identifier=identifier, name=f"Product {identifier}"
        )
        for identifier in range(1, 201)
    }
    candidates = merge(
        Candidate(
            entity_type=kind,
            entity_id=identifier,
            keyword_matches=(
                KeywordEvidence(
                    rank=identifier,
                    score=1,
                    match_type="token_overlap",
                    matched_fields=("name",),
                ),
            ),
        )
        for kind, identifier in entities
    )
    start = monotonic()
    first = rank(candidates, entities, "Product", None, settings, diagnostics=False)
    elapsed = (monotonic() - start) * 1000
    assert len(first) == 200
    assert first == rank(
        dict(reversed(tuple(candidates.items()))),
        entities,
        "Product",
        None,
        settings,
        diagnostics=False,
    )
    print(f"fusion_candidates=200 elapsed_ms={elapsed:.3f}")


def test_readiness_checks_recipe_without_embedding(monkeypatch) -> None:
    async def scenario():
        service = await synthetic_service((entity(),))
        assert isinstance(service.vector.embedding, SyntheticEmbedding)
        assert (await service.get_info()).ready
        assert not service.vector.embedding.query_calls
        assert service.vector.store
        original = service.vector.store.get_info

        async def incompatible():
            return (await original()).model_copy(update={"model_revision": "other"})

        monkeypatch.setattr(service.vector.store, "get_info", incompatible)
        assert not await service.is_ready()
        assert not service.vector.embedding.query_calls

    asyncio.run(scenario())


def test_api_configuration_failures_are_sanitized(monkeypatch) -> None:
    from app.semantic_index.retrieval import factory

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[authenticated_read_context] = lambda: context()

    def invalid():
        raise RetrievalError(Code.CONFIGURATION) from ValueError(
            "private deployment detail"
        )

    monkeypatch.setattr(factory, "retrieval_settings", invalid)
    with TestClient(app) as client:
        response = client.post("/semantic-search", json={"query": "private query"})
        assert response.status_code == 503
        assert response.json() == {"detail": {"code": Code.CONFIGURATION}}
        assert "private" not in response.text
