"""Search respects publication, glossary privacy and distinct domain assignments before aggregation."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

from app.application_domains.model import ApplicationDomain
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.critical_data_elements.enums import Criticality
from app.critical_data_elements.model import CriticalDataElement
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from tests.logical_data_models.test_logical_rule_search_mysql import World
from tests.logical_data_models.test_logical_rule_search_mysql import world as world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL ending in _test; run sequentially",
)


@pytest.fixture(autouse=True)
def search_matrix_budget(monkeypatch):
    # Authorization matrices exercise search and suggestions together; dedicated throttle tests verify refusal behavior.
    from app.core.rate_limiting import request_throttle

    monkeypatch.setenv("EXPENSIVE_RATE_LIMIT_REQUESTS_PER_MINUTE", "100")
    request_throttle.cache_clear()
    yield
    request_throttle.cache_clear()


@pytest.fixture
def domain_models(world: World):
    # Equal numeric IDs deliberately identify different records in the two domain families.
    identity = (
        max(
            world.db.scalar(select(func.max(Domain.id))) or 0,
            world.db.scalar(select(func.max(ApplicationDomain.id))) or 0,
        )
        + 100
    )
    marker = uuid4().hex
    domains = [
        Domain(
            id=identity + index,
            name=f"Governance {index}",
            description="Search read scope",
            functional_owner_id=world.users["admin"].id,
        )
        for index in range(3)
    ]
    applications = [
        ApplicationDomain(
            id=identity + index,
            name=f"Application {index}",
            description="Independent application context",
            application_domain_owner_id=world.users["admin"].id,
        )
        for index in range(3)
    ]
    world.db.add_all([*domains, *applications])
    world.db.flush()
    models = [
        LogicalDataModel(
            name=f"Model {marker} {index}",
            code=f"MODEL-{marker}-{index}",
            description=marker,
            data_domain_id=data,
            application_domain_id=application,
            status="draft" if index == 4 else "published",
        )
        for index, (data, application) in enumerate(
            [
                (identity, identity + 1),
                (identity + 1, identity),
                (None, identity),
                (identity, None),
                (identity + 2, identity + 2),
            ]
        )
    ]
    entities = [
        LogicalEntity(
            logical_data_model=model,
            name=f"Entity {marker} {index}",
            code=f"E{index}",
            definition=marker,
            status="published",
        )
        for index, model in enumerate(models)
    ]
    attributes = [
        LogicalAttribute(
            logical_entity=entity,
            name=f"Attribute {marker} {index}",
            code=f"A{index}",
            definition=marker,
            status="published",
        )
        for index, entity in enumerate(entities)
    ]
    world.db.add_all([*models, *entities, *attributes])
    world.db.flush()
    world.actor = world.users["reader"]
    return marker, domains, applications, models, entities, attributes


def test_collection_identity_survives_search_and_suggestions(world, monkeypatch):
    # Shared containers must open their Business layer contents, not an empty Terms view.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    marker = uuid4().hex
    records = [
        Glossary(
            name=f"{marker} {label}",
            description="Search container identity",
            domain_id=world.domains[0].id,
            glossary_owner_id=world.users["owner"].id,
            status=status,
            is_collection=collection,
        )
        for label, collection, status in (
            ("AMLR", True, "public"),
            ("Vocabulary", False, "public"),
            ("Private adoption", True, "private"),
        )
    ]
    world.db.add_all(records)
    world.db.flush()
    world.actor = world.users["reader"]
    for prefix in ("/api", "/api/public"):
        for endpoint in ("/search", "/search/suggestions"):
            response = world.client.get(
                f"{prefix}{endpoint}",
                params={"q": marker, "entity_type": "glossary"},
            )
            assert response.status_code == 200, response.text
            body = response.json()
            rows = body if endpoint.endswith("suggestions") else body["results"]
            assert {row["id"]: row.get("entity_subtype") for row in rows} == {
                records[0].id: "collection",
                records[1].id: None,
            }, f"{prefix}{endpoint}: {response.text}"
            if not endpoint.endswith("suggestions"):
                assert body["total"] == body["counts"]["glossaries"] == 2


def test_equal_domain_ids_do_not_cross_filter_and_suggestions_keep_the_same_scope(
    world, domain_models
):
    # Data Domain and Application Domain selections combine with AND, never aliases or inferred mappings.
    marker, domains, applications, models, _entities, _attributes = domain_models
    for kind in ("logical_data_model", "logical_entity", "logical_attribute"):
        for filters, expected in [
            ({"domain_ids": domains[0].id}, {models[0].id, models[3].id}),
            (
                {"application_domain_ids": applications[0].id},
                {models[1].id, models[2].id},
            ),
            (
                {
                    "domain_ids": domains[0].id,
                    "application_domain_ids": applications[0].id,
                },
                set(),
            ),
            (
                {
                    "domain_ids": domains[1].id,
                    "application_domain_ids": applications[0].id,
                },
                {models[1].id},
            ),
        ]:
            params = {"q": marker, "entity_type": kind, **filters}
            response = world.client.get("/api/search", params=params)
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["total"] == len(expected)
            assert {row["logical_model_id"] for row in body["results"]} == expected
            suggestions = world.client.get("/api/search/suggestions", params=params)
            assert suggestions.status_code == 200, suggestions.text
            assert {row["logical_model_id"] for row in suggestions.json()} == expected
    # Application-only Models remain discoverable and never acquire a guessed governance assignment.
    body = world.client.get(
        "/api/search",
        params={"q": marker, "application_domain_ids": applications[0].id},
    ).json()
    assert (
        body["counts"]["logical_data_models"]
        == body["counts"]["logical_entities"]
        == body["counts"]["logical_attributes"]
        == 2
    )
    assert {row["id"] for row in body["facets"]["domains"]} == {domains[1].id}
    assert {row["id"] for row in body["facets"]["application_domains"]} == {
        row.id for row in applications[:2]
    }
    assert all(
        row["domain_id"] is None
        for row in body["results"]
        if row["logical_model_id"] == models[2].id
    )
    # Business Rules have explicit governance ownership, not an Application Domain inferred through applicability.
    assert (
        world.client.get(
            "/api/search",
            params={
                "q": marker,
                "entity_type": "business_rule",
                "application_domain_ids": applications[0].id,
            },
        ).json()["total"]
        == 0
    )


@pytest.mark.parametrize("level", ["model", "entity", "attribute"])
@pytest.mark.parametrize("status", ["draft", "retired"])
def test_publication_gates_precede_counts_facets_suggestions_and_details(
    world, level, status
):
    # Unpublishing any ancestor hides the exact Attribute consistently on every discovery surface.
    marker = uuid4().hex
    application = ApplicationDomain(
        name="Hidden logical context",
        description="Publication test",
        application_domain_owner_id=world.users["admin"].id,
    )
    world.db.add(application)
    world.db.flush()
    model = LogicalDataModel(
        name=marker,
        code=marker,
        data_domain_id=world.domains[0].id,
        application_domain_id=application.id,
        status="published",
    )
    entity = LogicalEntity(
        logical_data_model=model, name=marker, code=marker, status="published"
    )
    attribute = LogicalAttribute(
        logical_entity=entity, name=marker, code=marker, status="published"
    )
    world.db.add_all([model, entity, attribute])
    world.db.flush()
    world.actor = world.users["reader"]
    target = {"model": model, "entity": entity, "attribute": attribute}[level]
    target.status = status
    world.db.flush()
    body = world.client.get("/api/search", params={"q": marker}).json()
    expected = {"model": (0, 0, 0), "entity": (1, 0, 0), "attribute": (1, 1, 0)}[level]
    assert (
        tuple(
            body["counts"][key]
            for key in ("logical_data_models", "logical_entities", "logical_attributes")
        )
        == expected
    )
    if level == "model":
        assert body["facets"]["domains"] == body["facets"]["application_domains"] == []
    else:
        assert body["facets"]["application_domains"] == [
            {"id": application.id, "label": application.name, "count": sum(expected)}
        ]
    assert (
        world.client.get(
            "/api/search/suggestions",
            params={"q": marker, "entity_type": "logical_attribute"},
        ).json()
        == []
    )
    assert (
        world.client.get(
            f"/api/logical-data-models/{model.id}/attributes/{attribute.id}"
        ).status_code
        == 404
    )


def test_private_glossary_and_its_cde_never_leak_through_search_aggregates(world):
    # A signed-in Guest can read shared logical content, but not another team's private vocabulary.
    marker = uuid4().hex
    glossary = Glossary(
        name=f"Private {marker}",
        description=marker,
        domain_id=world.domains[1].id,
        glossary_owner_id=world.users["admin"].id,
        status="private",
    )
    world.db.add(glossary)
    world.db.flush()
    term = BusinessTerm(
        name=marker,
        definition=marker,
        glossary_id=glossary.id,
        business_term_owner_id=world.users["admin"].id,
        status="draft",
    )
    world.db.add(term)
    world.db.flush()
    cde = CriticalDataElement(
        business_term_id=term.id,
        data_domain_id=world.domains[1].id,
        criticality=Criticality.HIGH,
        justification=marker,
        owner_id=world.users["admin"].id,
        created_by=world.users["admin"].id,
    )
    world.db.add(cde)
    world.db.flush()
    world.actor = world.users["reader"]
    body = world.client.get("/api/search", params={"q": marker}).json()
    assert body["total"] == 0
    assert body["facets"] == {
        "domains": [],
        "application_domains": [],
        "source_systems": [],
        "owners": [],
        "statuses": [],
    }
    assert (
        world.client.get("/api/search/suggestions", params={"q": marker}).json() == []
    )
    world.actor = world.users["admin"]
    visible = world.client.get("/api/search", params={"q": marker}).json()
    assert (
        visible["counts"]["business_terms"]
        == visible["counts"]["glossaries"]
        == visible["counts"]["critical_data_elements"]
        == 1
    )


def test_asset_application_scope_uses_its_source_without_reassigning_a_mapped_model(
    world, domain_models
):
    # A physical implementation may belong to a different Application Domain than its logical Model.
    from app.assets.model import Asset, AssetType
    from app.logical_data_models.model import LogicalEntityAssetMapping
    from app.source_systems.model import SourceSystem

    marker, _domains, applications, models, entities, _attributes = domain_models
    table = world.db.scalar(select(AssetType).where(AssetType.code == "table"))
    assert table is not None
    source = SourceSystem(
        code=marker,
        name=marker,
        source_type="test",
        application_domain_id=applications[1].id,
    )
    world.db.add(source)
    world.db.flush()
    asset = Asset(
        name=marker, asset_type_id=table.id, source_system_id=source.id, origin="manual"
    )
    world.db.add(asset)
    world.db.flush()
    world.db.add(
        LogicalEntityAssetMapping(logical_entity_id=entities[1].id, asset_id=asset.id)
    )
    world.db.flush()
    params = {
        "q": marker,
        "entity_type": "data_asset",
        "application_domain_ids": applications[1].id,
    }
    body = world.client.get("/api/search", params=params).json()
    assert body["total"] == 1 and body["results"][0]["id"] == asset.id
    assert (
        world.client.get(
            "/api/search",
            params={**params, "application_domain_ids": applications[0].id},
        ).json()["total"]
        == 0
    )
    logical = world.client.get(
        "/api/search", params={**params, "entity_type": "logical_entity"}
    ).json()
    assert {row["logical_model_id"] for row in logical["results"]} == {models[0].id}


def test_ranked_asset_pages_keep_visibility_and_stable_order(world):
    # Equal-ranked Assets must stay in ID order across pages, even with a hidden exact match.
    from app.assets.model import Asset, AssetType

    marker = uuid4().hex
    table = world.db.scalar(select(AssetType).where(AssetType.code == "table"))
    assert table is not None
    hidden, first, second, description_match = [
        Asset(name=marker, asset_type_id=table.id),
        Asset(name=f"{marker}_table", asset_type_id=table.id),
        Asset(name=f"{marker}_table", asset_type_id=table.id),
        Asset(name="Other table", description=marker, asset_type_id=table.id),
    ]
    world.db.add_all([hidden, first, second, description_match])
    world.db.flush()
    world.db.execute(
        update(Asset).where(Asset.id == hidden.id).values(scan_eligible=False)
    )

    # Scoped pages and the global preview use the same rank and visibility boundary.
    for offset, expected in [(0, [first.id, second.id]), (2, [description_match.id])]:
        params = {
            "q": marker,
            "entity_type": "data_asset",
            "offset": offset,
            "limit": 2,
        }
        response = world.client.get(
            "/api/search",
            params=params,
        )
        assert response.status_code == 200
        assert response.json()["total"] == 3
        assert [row["id"] for row in response.json()["results"]] == expected
        # The progressive representation sends the same rows first and exact totals second.
        streamed = world.client.get(
            "/api/search", params=params, headers={"Accept": "application/x-ndjson"}
        )
        assert streamed.status_code == 200
        assert streamed.headers["content-type"] == "application/x-ndjson"
        page, summary = map(json.loads, streamed.text.splitlines())
        assert set(page) == {"query", "results"}
        assert {**page, **summary} == response.json()
    preview = world.client.get("/api/search", params={"q": marker})
    assert preview.status_code == 200
    assert [
        row["id"]
        for row in preview.json()["results"]
        if row["entity_type"] == "data_asset"
    ] == [first.id, second.id, description_match.id]
