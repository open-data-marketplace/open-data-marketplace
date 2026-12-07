"""Collection reviews, canonical links and migration integrity on isolated PostgreSQL."""

import json
from dataclasses import dataclass
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agent.settings import AgentSettings
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.ai_mapping import jobs as worker
from app.glossaries.collection_mapping import jobs, service
from app.glossaries.collection_mapping.context import build_context
from app.glossaries.collection_mapping.model import (
    CollectionMappingAnalysis,
    CollectionMappingSuggestion,
)
from app.glossaries.collection_mapping.schemas import LogicalCandidateBatch
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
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
    glossary: Glossary
    model: LogicalDataModel
    entity: LogicalEntity
    attribute: LogicalAttribute
    terms: list[BusinessTerm]
    client: TestClient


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
            description="Customer domain context",
            functional_owner_id=actor.id,
        )
        db.add(domain)
        db.flush()
        glossary = Glossary(
            name="Customers",
            description="Collection context",
            domain_id=domain.id,
            glossary_owner_id=actor.id,
            is_collection=True,
        )
        model = LogicalDataModel(
            name="Customers model",
            code=suffix,
            data_domain_id=domain.id,
            status="published",
        )
        db.add_all([glossary, model])
        db.flush()
        entity = LogicalEntity(
            name="Customer",
            code="customer",
            logical_data_model_id=model.id,
            status="published",
            definition="A customer",
        )
        db.add(entity)
        db.flush()
        attribute = LogicalAttribute(
            name="Customer name",
            code="name",
            logical_entity_id=entity.id,
            status="published",
            definition="The customer's name",
            data_type="string",
        )
        terms = [
            BusinessTerm(
                name=kind,
                definition="Business meaning",
                kind=kind,
                glossary_id=glossary.id,
                business_term_owner_id=actor.id,
                status="published",
            )
            for kind in ("business_object", "business_attribute", "business_term")
        ]
        db.add_all([attribute, *terms])
        db.flush()
        terms[1].parent_id = terms[0].id
        db.commit()
        client = TestClient(app)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: actor
        try:
            yield World(db, actor, glossary, model, entity, attribute, terms, client)
        finally:
            app.dependency_overrides.clear()


def test_supervised_worker_consumes_collection_analysis(
    world, mysql_catalogue, supervised_mapping_worker
):
    # Business Layer proposals use the same automatically supervised queue consumer.
    queued = service.enqueue(world.db, world.glossary.id, world.model.id, world.actor)
    isolated, _ = mysql_catalogue
    supervised_mapping_worker(isolated, CollectionMappingAnalysis, queued.id)


def analyze(world: World, monkeypatch):
    root = f"/collections/{world.glossary.id}/ai-mapping-analyses"
    response = world.client.post(root, json={"logical_model_id": world.model.id})
    assert response.status_code == 202, response.text
    provider = MagicMock()

    def generate(**kwargs):
        data = json.loads(kwargs["input"].split("\n", 1)[1].rsplit("\n", 1)[0])
        return LogicalCandidateBatch.model_validate(
            {
                "suggestions": [
                    {
                        "business_term_id": term["id"],
                        "logical_kind": target["kind"],
                        "logical_id": target["id"],
                        "reason": "Matching customer meaning",
                    }
                    for term in data["eligible_business_concepts"]
                    for target in data["eligible_logical_concepts"]
                ]
            }
        )

    provider.generate_structured_with_timeout.side_effect = generate
    monkeypatch.setattr(jobs, "generation_provider", lambda _settings: provider)
    assert worker.process_next_mapping()
    world.db.expire_all()
    result = world.client.get(f"{root}/{response.json()['id']}").json()
    assert result["status"] == "completed", result
    assert len(result["suggestions"]) == 2
    assert not world.db.scalar(
        select(BusinessObjectLogicalEntityMapping.id).where(
            BusinessObjectLogicalEntityMapping.business_term_id == world.terms[0].id
        )
    )
    return root, result


def test_context_and_review_both_levels_keep_decisions(world, monkeypatch):
    c = build_context(world.db, world.glossary.id, world.model.id, world.actor)
    assert set(c.terms) == {term.id for term in world.terms[:2]}
    assert c.collection["description"] == "Collection context"
    assert "Customer domain context" in str(c.collection)
    business_parent = c.terms[world.terms[1].id]["parent"]
    logical_parent = c.concepts[("logical_attribute", world.attribute.id)]["parent"]
    assert (
        isinstance(business_parent, dict) and business_parent["id"] == world.terms[0].id
    )
    assert isinstance(logical_parent, dict) and logical_parent["id"] == world.entity.id
    root, run = analyze(world, monkeypatch)
    for row in run["suggestions"]:
        route = f"{root}/{run['id']}/suggestions/{row['id']}"
        accepted = world.client.post(route + "/accept")
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["status"] == "accepted"
        assert world.client.post(route + "/accept").json() == accepted.json()
        assert world.client.post(route + "/decline").status_code == 409
    assert world.db.scalar(
        select(BusinessAttributeLogicalAttributeMapping.id).where(
            BusinessAttributeLogicalAttributeMapping.business_term_id
            == world.terms[1].id
        )
    )
    assert (
        build_context(world.db, world.glossary.id, world.model.id, world.actor).terms
        == {}
    )
    assert world.client.delete(f"{root}/{run['id']}").status_code == 204
    assert world.client.get(f"{root}/{run['id']}").status_code == 404
    assert world.db.scalar(
        select(BusinessObjectLogicalEntityMapping.id).where(
            BusinessObjectLogicalEntityMapping.business_term_id == world.terms[0].id
        )
    )


@pytest.mark.parametrize(
    "change", ["kind", "model", "publication", "occupied", "represented", "collection"]
)
def test_stale_proposals_cannot_create_invalid_or_replace_links(
    world, monkeypatch, change
):
    root, run = analyze(world, monkeypatch)
    row = next(row for row in run["suggestions"] if row["logical_entity_id"])
    if change == "kind":
        world.terms[0].kind = "business_attribute"
    elif change == "publication":
        world.entity.status = "retired"
    elif change in {"model", "represented"}:
        other = LogicalDataModel(
            name="Other",
            code=uuid4().hex,
            status="published",
            data_domain_id=world.model.data_domain_id,
        )
        world.db.add(other)
        world.db.flush()
        if change == "model":
            world.entity.logical_data_model_id = other.id
        else:
            target = LogicalEntity(
                name="Other",
                code="other",
                logical_data_model_id=other.id,
                status="published",
            )
            world.db.add(target)
            world.db.flush()
            world.db.add(
                BusinessObjectLogicalEntityMapping(
                    business_term_id=world.terms[0].id, logical_entity_id=target.id
                )
            )
    elif change == "occupied":
        world.db.add(
            BusinessObjectLogicalEntityMapping(
                business_term_id=world.terms[2].id, logical_entity_id=world.entity.id
            )
        )
    else:
        other = Glossary(
            name="Other",
            description="",
            domain_id=world.glossary.domain_id,
            glossary_owner_id=world.actor.id,
        )
        world.db.add(other)
        world.db.flush()
        world.terms[0].glossary_id = other.id
    world.db.commit()
    response = world.client.post(f"{root}/{run['id']}/suggestions/{row['id']}/accept")
    assert response.status_code in {409, 422}, response.text
    world.db.rollback()
    assert world.db.get(CollectionMappingSuggestion, row["id"]).status == "pending"


def test_decline_permissions_and_invalid_scope(world, monkeypatch):
    root, run = analyze(world, monkeypatch)
    row = run["suggestions"][0]
    response = world.client.post(f"{root}/{run['id']}/suggestions/{row['id']}/decline")
    assert response.status_code == 200 and response.json()["status"] == "declined"
    assert (
        world.client.post(root, json={"logical_model_id": 99999999}).status_code == 422
    )
    assert (
        world.client.get(
            root + "/available-models", params={"search": world.model.code}
        ).json()[0]["id"]
        == world.model.id
    )
    world.actor.is_disabled = True
    world.db.commit()
    with pytest.raises(HTTPException) as error:
        service.read(world.db, world.glossary.id, run["id"], world.actor)
    assert error.value.status_code == 403
