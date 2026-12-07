"""Physical proposal review and migration integrity on isolated PostgreSQL 8."""

import json
from dataclasses import dataclass
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agent.settings import AgentSettings
from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.ai_mapping import jobs as worker
from app.glossaries.model import Glossary
from app.logical_data_models.ai_mapping import jobs, service
from app.logical_data_models.ai_mapping.context import build_context
from app.logical_data_models.ai_mapping.model import (
    PhysicalMappingAnalysis,
    PhysicalMappingSuggestion,
)
from app.logical_data_models.ai_mapping.schemas import PhysicalCandidateBatch
from app.logical_data_models.model import (
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.main import app
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


@dataclass
class World:
    db: Session
    actor: User
    model: LogicalDataModel
    entity: LogicalEntity
    attribute: LogicalAttribute
    assets: list[Asset]
    client: TestClient

    @property
    def root(self) -> str:
        return f"/logical-data-models/{self.model.id}/ai-mapping-analyses"


@pytest.fixture
def world(mysql_catalogue, monkeypatch):
    isolated, _ = mysql_catalogue
    settings = AgentSettings(api_key=SecretStr("test-only"))
    monkeypatch.setattr(service, "agent_settings", lambda: settings)
    monkeypatch.setattr(jobs, "agent_settings", lambda: settings)
    monkeypatch.setattr(worker, "engine", isolated)
    monkeypatch.setattr(
        worker, "SessionLocal", sessionmaker(isolated, expire_on_commit=False)
    )
    with Session(isolated, expire_on_commit=False) as db:
        suffix = uuid4().hex
        actor = User(
            username=suffix,
            email=f"{suffix}@example.test",
            password="unused",
            role="admin",
        )
        db.add(actor)
        db.flush()
        domain = Domain(
            name=suffix,
            description="Customer domain meaning",
            functional_owner_id=actor.id,
        )
        db.add(domain)
        db.flush()
        model = LogicalDataModel(
            name="Customer model",
            code=suffix,
            data_domain_id=domain.id,
            description="Model description",
            status="published",
        )
        db.add(model)
        db.flush()
        entity = LogicalEntity(
            name="Customer",
            code="customer",
            logical_data_model_id=model.id,
            definition="A customer",
            status="published",
        )
        db.add(entity)
        db.flush()
        attribute = LogicalAttribute(
            name="Customer name",
            code="name",
            logical_entity_id=entity.id,
            definition="Customer name meaning",
            data_type="string",
            status="published",
        )
        kinds = {t.code: t.id for t in db.scalars(select(AssetType))}
        assets = [
            Asset(
                name=f"{name}-{suffix}",
                description="Customer meaning",
                asset_type_id=kinds[kind],
                metadata_json={"sample_values": ["SECRET"]},
            )
            for name, kind in [
                ("Database", "database"),
                ("Table", "table"),
                ("Name", "column"),
                ("Outside", "column"),
                ("View", "view"),
            ]
        ]
        db.add_all([attribute, *assets])
        db.flush()
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        db.add_all(
            [
                AssetRelationship(
                    relationship_type_id=contains,
                    source_asset_id=assets[left].id,
                    target_asset_id=assets[right].id,
                )
                for left, right in [(0, 1), (1, 2), (0, 4)]
            ]
        )
        db.commit()
        client = TestClient(app)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: actor
        try:
            yield World(db, actor, model, entity, attribute, assets, client)
        finally:
            app.dependency_overrides.clear()


def test_supervised_worker_consumes_logical_asset_analysis(
    world, mysql_catalogue, supervised_mapping_worker
):
    # Logical-to-physical proposals do not need a separate model-specific worker.
    queued = service.enqueue(world.db, world.model.id, world.assets[0].id, world.actor)
    isolated, _ = mysql_catalogue
    supervised_mapping_worker(isolated, PhysicalMappingAnalysis, queued.id)


def analyze(world: World, monkeypatch, *, scope: int = 0):
    response = world.client.post(world.root, json={"asset_id": world.assets[scope].id})
    assert response.status_code == 202, response.text
    provider = MagicMock()

    def generate(**kwargs):
        data = json.loads(kwargs["input"].split("\n", 1)[1].rsplit("\n", 1)[0])
        assert "SECRET" not in kwargs["input"]
        return PhysicalCandidateBatch.model_validate(
            {
                "suggestions": [
                    {
                        "logical_kind": concept["kind"],
                        "logical_id": concept["id"],
                        "asset_id": asset["id"],
                        "reason": "Matching customer meaning",
                    }
                    for concept in data["eligible_logical_concepts"]
                    for asset in data["eligible_assets"]
                ]
            }
        )

    provider.generate_structured_with_timeout.side_effect = generate
    monkeypatch.setattr(jobs, "generation_provider", lambda _settings: provider)
    assert worker.process_next_mapping()
    world.db.expire_all()
    result = world.client.get(f"{world.root}/{response.json()['id']}").json()
    assert result["status"] == "completed", result
    assert len(result["suggestions"]) == 2, result
    assert not world.db.scalar(
        select(LogicalEntityAssetMapping.id).where(
            LogicalEntityAssetMapping.logical_entity_id == world.entity.id,
            LogicalEntityAssetMapping.status == "active",
        )
    )
    return f"{world.root}/{result['id']}", result


def test_context_and_independent_durable_reviews(world, monkeypatch):
    context = build_context(world.db, world.model.id, world.assets[0].id, world.actor)
    assert context.model["description"] == "Model description"
    assert context.model["domains"] == [
        {
            "id": world.model.data_domain_id,
            "name": world.model.code,
            "description": "Customer domain meaning",
        }
    ]
    assert {a["type"] for a in context.assets.values()} == {"table", "column"}
    assert world.assets[3].id not in context.assets
    root, result = analyze(world, monkeypatch)
    first, second = result["suggestions"]
    accepted = world.client.post(f"{root}/suggestions/{first['id']}/accept")
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"
    assert (
        world.client.post(f"{root}/suggestions/{first['id']}/accept").json()
        == accepted.json()
    )
    assert (
        world.client.post(f"{root}/suggestions/{first['id']}/decline").status_code
        == 409
    )
    assert (
        world.client.post(f"{root}/suggestions/{second['id']}/decline").status_code
        == 200
    )
    assert [s["status"] for s in world.client.get(root).json()["suggestions"]] == [
        "accepted",
        "declined",
    ]
    assert (
        world.db.scalar(
            select(LogicalEntityAssetMapping).where(
                LogicalEntityAssetMapping.logical_entity_id == world.entity.id
            )
        ).asset_id
        == world.assets[1].id
    )
    assert not world.db.scalar(
        select(LogicalAttributeAssetMapping.id).where(
            LogicalAttributeAssetMapping.logical_attribute_id == world.attribute.id
        )
    )
    assert world.client.delete(root).status_code == 204
    assert world.client.get(root).status_code == 404
    assert world.db.scalar(
        select(LogicalEntityAssetMapping.id).where(
            LogicalEntityAssetMapping.logical_entity_id == world.entity.id
        )
    )


def test_attribute_acceptance_and_table_scope(world, monkeypatch):
    root, result = analyze(world, monkeypatch, scope=1)
    suggestion = next(s for s in result["suggestions"] if s["logical_attribute_id"])
    response = world.client.post(f"{root}/suggestions/{suggestion['id']}/accept")
    assert response.status_code == 200, response.text
    mapping = world.db.scalar(
        select(LogicalAttributeAssetMapping).where(
            LogicalAttributeAssetMapping.logical_attribute_id == world.attribute.id
        )
    )
    assert mapping.asset_id == world.assets[2].id


@pytest.mark.parametrize(
    "change", ["kind", "scope", "publication", "occupied", "archived"]
)
def test_accept_revalidates_current_level_scope_publication_and_implementation(
    world, monkeypatch, change
):
    root, result = analyze(world, monkeypatch)
    suggestion = next(s for s in result["suggestions"] if s["logical_attribute_id"])
    if change == "kind":
        world.assets[2].asset_type_id = world.assets[1].asset_type_id
    elif change == "scope":
        edge = world.db.scalar(
            select(AssetRelationship).where(
                AssetRelationship.target_asset_id == world.assets[2].id
            )
        )
        world.db.delete(edge)
    elif change == "publication":
        world.attribute.status = "retired"
    elif change == "archived":
        world.assets[2].status = "archived"
    else:
        world.db.add(
            LogicalAttributeAssetMapping(
                logical_attribute_id=world.attribute.id, asset_id=world.assets[3].id
            )
        )
    world.db.commit()
    response = world.client.post(f"{root}/suggestions/{suggestion['id']}/accept")
    assert response.status_code in {404, 409}, response.text
    world.db.rollback()
    assert world.db.get(PhysicalMappingSuggestion, suggestion["id"]).status == "pending"


def test_approval_preserves_private_ambiguous_business_links_and_imported_properties(
    world, monkeypatch
):
    private_owner = User(
        username=uuid4().hex,
        email=f"{uuid4().hex}@example.test",
        password="unused",
        role="guest",
    )
    world.db.add(private_owner)
    world.db.flush()
    application = ApplicationDomain(
        name="Customer application",
        description="Application context",
        application_domain_owner_id=world.actor.id,
    )
    world.db.add(application)
    world.db.flush()
    world.model.application_domain_id = application.id
    glossary = Glossary(
        name="Private context",
        description="Private business definitions",
        status="private",
        domain_id=world.model.data_domain_id,
        glossary_owner_id=private_owner.id,
        is_collection=True,
    )
    world.db.add(glossary)
    world.db.flush()
    terms = [
        BusinessTerm(
            name=f"Business {i}",
            kind="business_object",
            glossary_id=glossary.id,
            business_term_owner_id=world.actor.id,
            definition="Business meaning",
        )
        for i in range(2)
    ]
    world.db.add_all(terms)
    world.db.flush()
    links = [
        BusinessObjectLogicalEntityMapping(
            business_term_id=term.id,
            logical_entity_id=world.entity.id,
            mapping_type="PARTIAL",
        )
        for term in terms
    ]
    world.entity.external_key = "retained-import-identity"
    world.attribute.data_type = "varchar"
    world.attribute.length = 100
    world.attribute.is_mandatory = True
    world.db.add_all(links)
    world.db.commit()
    original = [(link.id, link.mapping_type, link.status) for link in links]
    # Application-governed model approval does not demand private Business visibility or Asset custody.
    world.actor.role = "guest"
    world.db.commit()
    assert world.client.get(f"/glossaries/{glossary.id}").status_code == 404
    root, result = analyze(world, monkeypatch)
    first = next(s for s in result["suggestions"] if s["logical_entity_id"])
    response = world.client.post(f"{root}/suggestions/{first['id']}/accept")
    assert response.status_code == 200, response.text
    world.db.expire_all()
    assert [(link.id, link.mapping_type, link.status) for link in links] == original
    assert world.entity.external_key == "retained-import-identity"
    assert (
        world.attribute.data_type,
        world.attribute.length,
        world.attribute.is_mandatory,
    ) == ("varchar", 100, True)


def test_approval_reactivates_retained_mapping_without_changing_imported_type(
    world, monkeypatch
):
    retained = LogicalEntityAssetMapping(
        logical_entity_id=world.entity.id,
        asset_id=world.assets[1].id,
        status="retired",
        mapping_type="PARTIAL",
    )
    world.db.add(retained)
    world.db.commit()
    identity = retained.id
    version = world.entity.row_version
    root, result = analyze(world, monkeypatch)
    suggestion = next(s for s in result["suggestions"] if s["logical_entity_id"])
    response = world.client.post(f"{root}/suggestions/{suggestion['id']}/accept")
    assert response.status_code == 200, response.text
    world.db.expire_all()
    mappings = list(
        world.db.scalars(
            select(LogicalEntityAssetMapping).where(
                LogicalEntityAssetMapping.logical_entity_id == world.entity.id
            )
        )
    )
    assert [(row.id, row.status, row.mapping_type) for row in mappings] == [
        (identity, "active", "PARTIAL")
    ]
    assert world.entity.row_version == version + 1


def test_permission_search_scope_and_pending_review_gates(world, monkeypatch):
    assert world.client.get(f"{world.root}/access").json() == {
        "can_read": True,
        "can_manage": True,
    }
    page = world.client.get(
        f"{world.root}/available-assets", params={"search": world.model.code}
    ).json()
    assert page["total"] == 2
    assert {row["id"] for row in page["items"]} == {
        world.assets[0].id,
        world.assets[1].id,
    }
    for index in (2, 4):
        assert (
            world.client.post(
                world.root, json={"asset_id": world.assets[index].id}
            ).status_code
            == 422
        )
    response = world.client.post(world.root, json={"asset_id": world.assets[0].id})
    root = f"{world.root}/{response.json()['id']}"
    assert world.client.post(f"{root}/suggestions/1/accept").status_code == 409
    world.actor.role = "guest"
    world.db.commit()
    assert world.client.get(f"{world.root}/access").json() == {
        "can_read": False,
        "can_manage": False,
    }
    assert world.client.get(root).status_code == 403
    assert (
        world.client.post(world.root, json={"asset_id": world.assets[0].id}).status_code
        == 403
    )
    assert world.client.get(f"{world.root}/available-assets").status_code == 403
    assert world.client.delete(root).status_code == 403
    world.actor.role = "admin"
    world.db.commit()
    assert world.client.delete(root).status_code == 204


def test_worker_failure_is_explicit_and_clearing_running_work_wins(world, monkeypatch):
    response = world.client.post(world.root, json={"asset_id": world.assets[0].id})
    root = f"{world.root}/{response.json()['id']}"
    provider = MagicMock()
    provider.generate_structured_with_timeout.return_value = {
        "suggestions": [{"asset_id": True}]
    }
    monkeypatch.setattr(jobs, "generation_provider", lambda _settings: provider)
    assert worker.process_next_mapping()
    world.db.expire_all()
    result = world.client.get(root).json()
    assert result["status"] == "failed"
    assert result["failure_code"] == "invalid_response"
    assert result["failed_batches"] == 2
    assert world.client.delete(root).status_code == 204
    response = world.client.post(world.root, json={"asset_id": world.assets[0].id})
    root = f"{world.root}/{response.json()['id']}"

    def clear_in_flight(**kwargs):
        assert world.client.delete(root).status_code == 204
        return PhysicalCandidateBatch(suggestions=[])

    provider.generate_structured_with_timeout.side_effect = clear_in_flight
    assert worker.process_next_mapping()
    assert world.client.get(root).status_code == 404


def test_enqueue_replays_active_scope_and_exposes_backpressure(world):
    # The HTTP caller can recover a lost receipt and poll it while another scope is throttled.
    payload = {"asset_id": world.assets[0].id}
    response = world.client.post(world.root, json=payload)
    replay = world.client.post("/api" + world.root, json=payload)
    assert response.status_code == replay.status_code == 202
    identifier = response.json()["id"]
    assert replay.json()["id"] == identifier

    rejected = world.client.post(world.root, json={"asset_id": world.assets[1].id})
    assert rejected.status_code == 429
    assert int(rejected.headers["Retry-After"]) > 0
    assert world.client.get(f"{world.root}/{identifier}").json()["status"] == "queued"
    assert world.client.delete(f"{world.root}/{identifier}").status_code == 204
    next_analysis = world.client.post(world.root, json={"asset_id": world.assets[1].id})
    assert next_analysis.status_code == 202
    assert (
        world.client.delete(f"{world.root}/{next_analysis.json()['id']}").status_code
        == 204
    )
