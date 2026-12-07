"""Discover exact logical concepts and latest Business Rules without hidden history."""

from collections.abc import Iterator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.main import app
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL ending in _test; run sequentially",
)


@dataclass
class World:
    # Search scenarios only need catalogue readers and explicit governance ownership.
    db: Session
    client: TestClient
    actor: User
    users: dict[str, User]
    domains: list[Domain]


@pytest.fixture
def world() -> Iterator[World]:
    # All writes remain inside a rollback transaction on the configured isolated test database.
    with engine.connect() as connection, connection.begin() as transaction:
        with Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db:
            marker = uuid4().hex
            users = {
                role: User(
                    username=f"search-{role}-{marker}",
                    email=f"{role}-{marker}@example.test",
                    password="unused",
                    role="admin" if role == "admin" else "guest",
                )
                for role in ("admin", "reader", "owner")
            }
            db.add_all(users.values())
            db.flush()
            domains = [
                Domain(
                    name=f"Search domain {marker} {index}",
                    description="Search regression governance",
                    functional_owner_id=users["owner"].id,
                )
                for index in range(2)
            ]
            db.add_all(domains)
            db.flush()
            # Exercise search HTTP contracts; application startup has its own migration tests.
            client = TestClient(app)
            value = World(db, client, users["admin"], users, domains)
            previous = app.dependency_overrides.copy()
            app.dependency_overrides[get_db] = lambda: db
            app.dependency_overrides[get_current_user] = lambda: value.actor
            try:
                yield value
            finally:
                app.dependency_overrides.clear()
                app.dependency_overrides.update(previous)
                client.close()
            transaction.rollback()


@pytest.fixture
def logical_content(world: World):
    # Child visibility must depend on every parent, including Models without a governance domain.
    marker = uuid4().hex
    models = [
        LogicalDataModel(
            name=f"Party model {marker} {index}",
            code=f"MODEL-{marker}-{index}",
            description=f"Model definition {marker}",
            data_domain_id=world.domains[0].id
            if index == 0
            else world.domains[1].id
            if index == 2
            else None,
            status="draft" if index == 2 else "published",
        )
        for index in range(3)
    ]
    entities = [
        LogicalEntity(
            logical_data_model=model,
            name=f"Customer {marker}",
            code=f"ENTITY-{marker}",
            definition=f"Entity definition {marker}",
            status="published",
        )
        for model in models
    ]
    entities.append(
        LogicalEntity(
            logical_data_model=models[0],
            name=f"Hidden {marker}",
            code="HIDDEN",
            status="draft",
        )
    )
    attributes = [
        LogicalAttribute(
            logical_entity=entity,
            name=f"Customer identifier {marker}",
            code=f"ATTR-{marker}",
            definition=f"Attribute definition {marker}",
            status="published",
        )
        for entity in entities
    ]
    attributes.append(
        LogicalAttribute(
            logical_entity=entities[0],
            name=f"Hidden {marker}",
            code="HIDDEN",
            status="draft",
        )
    )
    world.db.add_all([*models, *entities, *attributes])
    world.db.commit()
    world.actor = world.users["reader"]
    return marker, models, entities, attributes


def test_logical_search_matches_each_level_and_preserves_exact_parent_context(
    world, logical_content
):
    # Every supported field finds the same exact identity, with no requirement for a Data Domain.
    marker, models, entities, attributes = logical_content
    for kind, expected, phrases in (
        (
            "logical_data_model",
            models[:2],
            ["Party model", "MODEL-", "Model definition"],
        ),
        ("logical_entity", entities[:2], ["Customer", "ENTITY-", "Entity definition"]),
        (
            "logical_attribute",
            attributes[:2],
            ["Customer identifier", "ATTR-", "Attribute definition"],
        ),
    ):
        for phrase in phrases:
            # Codes have no separating space before the unique fixture identity.
            query = f"{phrase}{'' if phrase.endswith('-') else ' '}{marker}"
            response = world.client.get(
                "/api/search", params={"q": query, "entity_type": kind}
            )
            assert response.status_code == 200, response.text
            result = response.json()
            assert result["total"] == 2
            assert {row["id"] for row in result["results"]} == {
                row.id for row in expected
            }
            assert {row["logical_model_id"] for row in result["results"]} == {
                row.id for row in models[:2]
            }
    attribute_page = world.client.get(
        "/api/search",
        params={
            "q": marker,
            "entity_type": "logical_attribute",
            "domain_ids": world.domains[0].id,
        },
    ).json()
    assert attribute_page["total"] == 1
    row = attribute_page["results"][0]
    assert (
        row["subtitle"]
        == f"{attributes[0].code} · {entities[0].name} → {models[0].name}"
    )
    suggestions = world.client.get(
        "/api/search/suggestions",
        params={
            "q": attributes[0].code,
            "entity_type": "logical_attribute",
        },
    )
    assert suggestions.status_code == 200, suggestions.text
    assert suggestions.json()[0]["logical_model_id"] in {
        model.id for model in models[:2]
    }
    assert " → " in suggestions.json()[0]["subtitle"]


def test_hidden_parents_never_contribute_to_grouped_counts_facets_or_suggestions(
    world, logical_content
):
    # All result surfaces exclude unpublished Attributes, Entities and Models before aggregation.
    marker, models, entities, attributes = logical_content
    response = world.client.get("/api/search", params={"q": marker})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["counts"]["logical_data_models"] == 2
    assert body["counts"]["logical_entities"] == 2
    assert body["counts"]["logical_attributes"] == 2
    assert {row["id"] for row in body["facets"]["domains"]} == {world.domains[0].id}
    first = world.client.get(
        "/api/search",
        params={"q": marker, "entity_type": "logical_attribute", "limit": 1},
    ).json()
    second = world.client.get(
        "/api/search",
        params={
            "q": marker,
            "entity_type": "logical_attribute",
            "limit": 1,
            "offset": 1,
        },
    ).json()
    assert first["total"] == second["total"] == 2
    assert first["results"][0]["id"] != second["results"][0]["id"]
    for query in (models[2].code, "Hidden " + marker):
        found = world.client.get("/api/search/suggestions", params={"q": query}).json()
        assert found == []
    invalid = world.client.get(
        "/api/search",
        params={"q": marker, "entity_type": "logical_entity", "statuses": "draft"},
    )
    assert invalid.status_code == 422
    # Literal wildcard characters must not broaden search to unrelated content.
    assert (
        world.client.get(
            "/api/search", params={"q": "%_", "entity_type": "logical_attribute"}
        ).json()["total"]
        == 0
    )


def test_business_rule_search_selects_latest_before_matching_or_filtering(world):
    # A newer draft replaces an older published result; old names/statuses never revive history.
    marker = uuid4().hex
    response = world.client.post(
        "/api/business-rules",
        json={
            "rule_key": f"KEY-{marker}",
            "name": f"Historical {marker}",
            "code": f"OLD-{marker}",
            "description": f"Historical definition {marker}",
            "rule_type": "VALIDATION",
            "data_domain_id": world.domains[0].id,
            "status": "published",
        },
    )
    assert response.status_code == 201, response.text
    first = response.json()
    response = world.client.post(
        f"/api/business-rules/{first['id']}/versions",
        json={
            "name": f"Current {marker}",
            "code": f"RULE-{marker}",
            "description": f"Current definition {marker}",
            "status": "draft",
            "owner_id": world.users["owner"].id,
        },
    )
    assert response.status_code == 201, response.text
    latest = response.json()
    world.actor = world.users["reader"]
    for query in (
        latest["name"],
        latest["code"],
        latest["rule_key"],
        latest["description"],
    ):
        response = world.client.get(
            "/api/search", params={"q": query, "entity_type": "business_rule"}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == 1
        row = body["results"][0]
        assert row["id"] == latest["id"] and row["status"] == "draft"
        assert row["subtitle"] == f"{latest['code']} · Version 2"
        assert row["domain_id"] == world.domains[0].id
    for params in (
        {"q": first["name"]},
        {"q": marker, "statuses": "published"},
        {"q": marker, "domain_ids": world.domains[1].id},
    ):
        assert (
            world.client.get(
                "/api/search", params={"entity_type": "business_rule", **params}
            ).json()["total"]
            == 0
        )
    body = world.client.get(
        "/api/search",
        params={
            "q": marker,
            "entity_type": "business_rule",
            "owner_ids": world.users["owner"].id,
        },
    ).json()
    assert body["total"] == 1
    assert {row["value"] for row in body["facets"]["statuses"]} == {"draft"}
    suggestions = world.client.get(
        "/api/search/suggestions", params={"q": marker, "entity_type": "business_rule"}
    ).json()
    assert [row["id"] for row in suggestions] == [latest["id"]]
    assert "Version 2" in suggestions[0]["subtitle"]
    # Retirement keeps one discoverable latest Rule without restoring its previously published version.
    world.actor = world.users["admin"]
    retired = world.client.post(
        f"/api/business-rules/{latest['id']}/versions",
        json={"status": "retired", "owner_id": None},
    )
    assert retired.status_code == 201, retired.text
    world.actor = world.users["reader"]
    result = world.client.get(
        "/api/search",
        params={"q": marker, "entity_type": "business_rule", "statuses": "retired"},
    ).json()
    assert result["total"] == 1 and result["results"][0]["id"] == retired.json()["id"]
    assert result["results"][0]["owner_id"] is None
    assert "Version 3" in result["results"][0]["subtitle"]
